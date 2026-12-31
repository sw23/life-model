# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A debt, and the parts that make one kind differ from another.

A :class:`Debt` is the same thing whatever was borrowed: a borrower, a balance and payments that go to interest first and
then to the balance. What differs by kind is held in its **parts**, which the debt asks:

* :attr:`Debt.interest` (:mod:`~life_model.debt.interest`): what the balance costs. :class:`~.interest.MonthlyInterest`
  or :class:`~.interest.ActualDaysInterest`.
* :attr:`Debt.repayment` (:mod:`~life_model.debt.repayment`): what is paid, and when. :class:`~.repayment.Amortizing`,
  :class:`~.repayment.Revolving` or :class:`~.repayment.DatedRepayment`.
* :attr:`Debt.lien` (:mod:`~life_model.debt.lien`): the claim on a home that secures it, or None.

The classes people build (``Mortgage``, ``CarLoan``, ``StudentLoan``, ``CreditCard``, ``HomeEquityLine``,
``DatedBridgeLine``) choose the parts and add what only they do. A new way to charge interest or to repay is a new part.
"""

import copy
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING, ClassVar

from ..death import PaidThrough
from ..model import LifeModelAgent
from ..parts import PartAttribute
from ..situs import assign_situs

if TYPE_CHECKING:
    from collections.abc import Container
    from datetime import date
    from typing import Self

    from ..jurisdiction import Jurisdiction
    from ..people.person import Person
    from .interest import Interest
    from .lien import HomeLien
    from .repayment import Repayment

__all__ = ["Debt"]


class Debt(LifeModelAgent):
    """Money a person owes (see the module docstring). A subclass's constructor sets ``principal`` and the parts."""

    #: The borrower.
    person: "Person"
    #: Everything owed today.
    principal: float
    #: What the balance costs.
    interest: "Interest"
    #: What is paid, and when.
    repayment: "Repayment"
    #: The claim on the home that secures the debt (None: unsecured, or secured by something else).
    lien: "HomeLien | None" = None

    #: Annual interest rate, percent (on a monthly basis, for a debt charged monthly).
    yearly_interest_rate = PartAttribute("interest", "rate_pct")
    #: This month's payment.
    monthly_payment = PartAttribute("repayment")

    def __init__(
        self,
        owner: "Person",
        *,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Debt

        Args:
            owner: The borrower.
            jurisdiction: Where the debt is (the owner's by default).
            currency: The currency it is owed in (its jurisdiction's by default).
        """
        super().__init__(owner.model)
        self.person = owner
        assign_situs(self, owner, jurisdiction=jurisdiction, currency=currency)
        self._open_books()

    def _open_books(self) -> None:
        """Start the running totals and histories."""
        # Interest actually charged over the current year, captured payment by payment, so the interest deductions and
        # stats aren't understated by reading the balance after the payments.
        self.interest_paid_this_year = 0.0
        #: Mortgage insurance premiums paid with this year's payments so far.
        self.insurance_paid_this_year = 0.0
        #: How far the year's payments had come when it left each owner of this year.
        self.paid_through: list[PaidThrough] = []
        # One entry per payment, and the balance at each year end.
        self.stat_principal_payment_history: list[float] = []
        self.stat_interest_payment_history: list[float] = []
        self.stat_balance_history: list[float] = []

    @property
    def stated_rate_pct(self) -> float:
        """The yearly interest rate, percent."""
        return self.yearly_interest_rate

    @property
    def monthly_interest_rate(self) -> float:
        """Per-month interest rate as a fraction (6% a year is 0.005)."""
        return self.yearly_interest_rate / (100 * 12)

    @property
    def interest_bearing_balance(self) -> float:
        """The part of the balance that is charged interest this month."""
        return self.principal

    @property
    def owed(self) -> float:
        """The balance, with any interest accrued on it so far that joins it later."""
        return self.principal

    def get_interest_amount(self, period: str = "month") -> float:
        """Interest on the balance for one period: ``"month"`` (what a payment covers first) or ``"year"`` (a year's
        simple interest)."""
        return self.interest.on(self.interest_bearing_balance, period)

    def make_payment(self, payment_amount: float, extra_to_principal: float = 0) -> float:
        """Apply one payment to the month's interest and then to the balance
        (:meth:`~life_model.debt.repayment.Repayment.apply`). Returns the cash paid."""
        return self.repayment.apply(payment_amount, extra_to_principal)

    def service_month(self) -> float:
        """Make this month's payment (called with the month's bills). Returns the cash paid; the interest in it is added
        to ``interest_paid_this_year``."""
        if self.lien is not None:
            self.lien.start_month()
        return self.repayment.pay_month()

    def service_year(self) -> float:
        """Make a year of payments at once (twelve :meth:`service_month`). For direct callers; the engine services a
        debt monthly. ``interest_paid_this_year`` is then the year's interest."""
        self.interest_paid_this_year = 0.0
        return sum(self.service_month() for _ in range(12))

    def _record_month(self, principal: float, interest: float) -> None:
        """Add a month's payment to the year's running totals."""
        self.interest_paid_this_year += interest

    def pass_on(self) -> "Self":
        """The debt is leaving its owner, who died or is repaying it by selling the home: return it as it stands, with
        what the owner paid this year, and note here how far that came."""
        as_it_stood = self._as_it_stands()
        months = 0 if self.lien is None else len(self.lien.month_starts)
        paid = PaidThrough(self.person, self.interest_paid_this_year, months, self.insurance_paid_this_year)
        self.paid_through.append(paid)
        return as_it_stood

    def paid_since(self, start: "PaidThrough | None") -> "Self":
        """This debt with only the payments of the year made after ``start`` (None: all of them, the debt itself)."""
        if start is None:
            return self
        part = self._as_it_stands()
        part.interest_paid_this_year -= start.amount
        part.insurance_paid_this_year -= start.insurance
        if part.lien is not None:
            del part.lien.month_starts[: start.months]
        return part

    def paid_in(self, months: "Container[int]") -> "Self":
        """This debt, secured by a home, with only the payments of the year made in ``months``: the interest and the
        insurance are divided by the balances they were charged on."""
        part = self._as_it_stands()
        lien = part.lien
        if lien is None:
            return part
        year = math.fsum(start.balance for start in lien.month_starts)
        lien.month_starts = [start for start in lien.month_starts if start.month in months]
        kept = math.fsum(start.balance for start in lien.month_starts)
        share = kept / year if year > 0 else 0.0
        part.interest_paid_this_year *= share
        part.insurance_paid_this_year *= share
        return part

    def _as_it_stands(self) -> "Self":
        """A copy to read, which the model does not step: later payments do not change it."""
        seen = copy.copy(self)
        seen.paid_through = list(self.paid_through)
        if self.lien is not None:
            seen.lien = copy.copy(self.lien).attach(seen)
            seen.lien.month_starts = list(self.lien.month_starts)
        return seen

    def bring_current(self, when: "date") -> None:
        """Charge the interest due through ``when``, for a debt that charges it by the day."""

    def payoff_amount(self, when: "date") -> float:
        """What it takes to pay the debt off on ``when``."""
        return self.principal

    def close(self, paid: float) -> None:
        """Clear the balance: ``paid`` just repaid all of it at once (a home's sale)."""
        self.principal = 0.0

    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {
        "interest_paid": "interest_paid_this_year",
        "insurance_paid": "insurance_paid_this_year",
    }

    def year_so_far(self) -> dict:
        """The year's payments, and for a debt secured by a home what its interest deduction goes by
        (:meth:`HomeLien.so_far <life_model.debt.lien.HomeLien.so_far>`)."""
        return {**super().year_so_far(), **({} if self.lien is None else self.lien.so_far())}

    def resume_year(self, figures) -> None:
        figures = dict(figures)
        balances, home_debt = figures.pop("balances", {}), figures.pop("home_debt", None)
        if self.lien is not None:
            self.lien.resume(balances, home_debt)
        super().resume_year({"interest_paid": 0.0, "insurance_paid": 0.0, **figures})

    def on_year_start(self):
        # The year's interest accumulates from zero (the deduction and stats read it at year end).
        self.interest_paid_this_year = 0.0
        self.insurance_paid_this_year = 0.0
        self.paid_through = []
        self.repayment.start_year()
        if self.lien is not None:
            self.lien.start_year()

    def on_year_end(self):
        """Track the year-end balance."""
        self.stat_balance_history.append(self.principal)
