# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What is paid on a debt, and when: the repayment part of a :class:`~life_model.debt.base.Debt`.

* :class:`Amortizing`: a level payment that retires the loan over its term.
* :class:`Revolving`: a payment figured from the balance each month (:class:`PaymentStrategy`), with no term.
* :class:`DatedRepayment`: nothing is scheduled; the principal is repaid on a date, or when its home is sold.
"""

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar

from .interest import to_cents
from .terms import amortizing_payment

if TYPE_CHECKING:
    from typing import Self

__all__ = ["Amortizing", "DatedRepayment", "PaymentStrategy", "Repayment", "Revolving"]


class PaymentStrategy(Enum):
    """How a revolving-debt balance is paid down each month."""

    MINIMUM = "minimum"  # Pay only the required minimum (max of a % of balance and a dollar floor).
    FULL_BALANCE = "full_balance"  # Pay the whole balance every month (carries no interest after month 1).
    FIXED = "fixed"  # Pay a fixed dollar amount each month.
    INTEREST_ONLY = "interest_only"  # Pay the month's interest (a HELOC's draw period).


class Repayment:
    """How one debt is repaid (see the module docstring)."""

    #: The debt repaid this way (any :class:`~life_model.debt.base.Debt`).
    debt: Any

    #: This month's payment, before any extra principal.
    monthly_payment: Any
    #: Extra principal paid with each month's payment.
    extra_principal_monthly: float = 0.0

    def attach(self, debt: Any) -> "Self":
        """Make this how ``debt`` is repaid (a repayment belongs to one debt)."""
        self.debt = debt
        return self

    def pay_month(self) -> float:
        """Make the month's payment. Returns the cash paid."""
        debt = self.debt
        if debt.principal <= 0:
            return 0.0
        paid = self.apply(self.monthly_payment, self.extra_principal_monthly)
        debt._record_month(debt.stat_principal_payment_history[-1], debt.stat_interest_payment_history[-1])
        return paid

    def apply(self, payment_amount: float, extra_to_principal: float = 0) -> float:
        """Apply one monthly payment.

        The month's interest comes first; the rest, plus any ``extra_to_principal``, reduces the balance. The balance
        never goes below zero (paying more than is owed simply pays the debt off), and interest the payment doesn't cover
        is added to it (negative amortization).

        Returns:
            float: The cash actually paid (interest and principal).
        """
        if payment_amount < 0:
            raise ValueError("Payment amount cannot be negative")
        if extra_to_principal < 0:
            raise ValueError("Extra principal payment cannot be negative")
        debt = self.debt
        before = debt.principal
        interest_due = debt.get_interest_amount("month")
        interest = min(payment_amount, interest_due)
        principal = min(payment_amount - interest + extra_to_principal, before)
        debt.principal = max(0.0, before - principal + (interest_due - interest))
        principal += self._payment_made()
        if debt.lien is not None:
            debt.lien.principal_repaid(before)
        debt.stat_principal_payment_history.append(principal)
        debt.stat_interest_payment_history.append(interest)
        return interest + principal

    def _payment_made(self) -> float:
        """Note that a payment was applied. Returns any balance the payment retires beyond its principal."""
        return 0.0

    def start_year(self) -> None:
        """A new year begins."""


@dataclass(eq=False)
class Amortizing(Repayment):
    """A level payment that retires a loan over its term.

    What is owed at maturity is due then, so the last scheduled payment settles the loan: it also takes what is left when
    that is less than another payment (a payment rounded to the cent, or a balance a little above the schedule). A loan
    further behind goes on at the same payment."""

    #: The amount the schedule starts from.
    loan_amount: float
    term_months: int
    #: Principal and interest per month.
    monthly_payment: float
    #: Scheduled payments made so far (counts on with every payment in the run).
    payments_made: int = 0
    #: Origination ``(year, month)`` when known (None: unknown).
    origination: tuple[int, int] | None = None
    #: The month of the run ``(year, month)`` the loan was made in, at its end: nothing is due until the month after
    #: (None: it was made before the run). A refinance or renewal keeps it, since a payment is due that month as ever.
    made_in: tuple[int, int] | None = None
    #: Extra principal paid with every scheduled payment.
    extra_principal_monthly: float = 0.0
    #: Which inputs define the schedule: ``"contract"`` (the original terms) or ``"statement"``.
    schedule: str = "contract"

    @property
    def remaining_months(self) -> int:
        """Scheduled payments left to maturity (a prepaid loan pays off sooner)."""
        return max(0, self.term_months - self.payments_made)

    @property
    def payment_due(self) -> bool:
        """Whether a payment, with a month's interest, is due this month: not yet in the month the loan is made."""
        model = self.debt.model
        return self.made_in is None or (model.year, model.month) > self.made_in

    def level_payment(self) -> float:
        """The payment that retires the loan amount over the whole term (at any rate, 0% included)."""
        return amortizing_payment(self.loan_amount, self.debt.yearly_interest_rate, self.term_months)

    def restart(self, loan_amount: float, term_months: int, origination: tuple[int, int] | None) -> None:
        """Start a new schedule for ``loan_amount`` at the debt's rate (extra principal carries on)."""
        self.loan_amount = loan_amount
        self.term_months = int(term_months)
        self.payments_made = 0
        self.origination = origination
        self.monthly_payment = self.level_payment()

    def apply(self, payment_amount: float, extra_to_principal: float = 0) -> float:
        if self.remaining_months == 1 and payment_amount >= self.monthly_payment:
            debt = self.debt
            left = debt.principal + debt.get_interest_amount("month") - payment_amount - extra_to_principal
            if 0.005 <= left < self.monthly_payment:
                payment_amount += left
        return super().apply(payment_amount, extra_to_principal)

    def _payment_made(self) -> float:
        self.payments_made += 1
        residue = self.debt.principal
        if residue >= 0.005:
            return 0.0
        # The last scheduled payment leaves only floating-point residue: the loan is paid off.
        self.debt.principal = 0.0
        return residue


@dataclass(eq=False)
class Revolving(Repayment):
    """A payment figured from the balance each month, for a debt with no term."""

    strategy: PaymentStrategy
    #: Monthly payment under ``FIXED``.
    fixed_payment: float
    #: Minimum payment, percent of the balance.
    minimum_payment_percent: float
    #: The least the minimum payment can be.
    minimum_payment_floor: float

    def minimum_payment(self) -> float:
        """The minimum due on the current balance."""
        balance = self.debt.principal
        if balance <= 0:
            return 0.0
        return max(self.minimum_payment_floor, balance * (self.minimum_payment_percent / 100))

    @property
    def monthly_payment(self) -> float:
        """The payment the strategy makes on the current balance."""
        balance = self.debt.principal
        if balance <= 0:
            return 0.0
        if self.strategy is PaymentStrategy.FULL_BALANCE:
            # Enough to clear the balance plus this month's interest.
            return balance + self.debt.get_interest_amount("month")
        if self.strategy is PaymentStrategy.FIXED:
            return self.fixed_payment
        if self.strategy is PaymentStrategy.INTEREST_ONLY:
            return self.debt.get_interest_amount("month")
        return self.minimum_payment()


class DatedRepayment(Repayment):
    """Repaid on a date. Only the interest can be due monthly, when the debt's
    :class:`~life_model.debt.interest.ActualDaysInterest` bills it."""

    def __init__(self, maturity: date | None = None):
        """DatedRepayment

        Args:
            maturity: The date everything owed is due (None: whenever it is repaid).
        """
        self.maturity = maturity

    #: What a caller that pays monthly is told.
    NOT_MONTHLY: ClassVar[str] = "This debt is repaid on a date: use its dated repayment"

    @property
    def monthly_payment(self) -> float:
        """About a month's interest when it is billed monthly (what is billed counts the actual days), else nothing."""
        interest, principal = self.debt.interest, self.debt.drawn_principal
        if interest.mode != "monthly_interest" or not principal:
            return 0.0
        return float(to_cents(principal * interest.monthly_fraction))

    def pay_month(self) -> float:
        """Pay the interest through the month's end when it is billed monthly; otherwise it waits for the repayment."""
        debt = self.debt
        interest = debt.interest
        if interest.mode != "monthly_interest" or not debt.drawn_principal or debt.person.is_deceased:
            return 0.0
        added = interest.accrue(debt.drawn_principal, debt.next_month())
        billed = interest.collect()
        debt.principal = float(debt.drawn_principal)
        debt._record_month(0.0, float(added))
        if billed > 0:
            debt.stat_interest_payment_history.append(float(billed))
        return float(billed)

    def apply(self, payment_amount: float, extra_to_principal: float = 0) -> float:
        raise ValueError(self.NOT_MONTHLY)
