# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import html
from enum import Enum

from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..parts import PartAttribute
from ..people.person import Person
from .base import Debt
from .interest import MonthlyInterest
from .repayment import PaymentStrategy, Revolving


class CreditCardType(Enum):
    """Types of credit cards"""

    VISA = "Visa"
    MASTERCARD = "MasterCard"
    AMERICAN_EXPRESS = "American Express"
    DISCOVER = "Discover"
    STORE_CARD = "Store Card"


class RevolvingDebt(Debt):
    """Open-ended revolving debt (e.g. a credit card).

    Unlike an amortizing :class:`~life_model.base_classes.Loan`, revolving debt has no fixed term:
    it carries a ``balance`` that compounds monthly and is paid down according to a
    :class:`~life_model.debt.repayment.PaymentStrategy` (:class:`~life_model.debt.repayment.Revolving`). The minimum
    payment is recomputed from the current balance every month (a percentage of balance, floored at a dollar amount),
    so it tracks the balance instead of being frozen at construction.
    """

    #: The registry (``model.registries.<name>``) the debt is listed in.
    REGISTRY = "credit_cards"

    interest: MonthlyInterest
    repayment: Revolving

    payment_strategy = PartAttribute("repayment", "strategy")
    fixed_payment = PartAttribute("repayment")
    minimum_payment_percent = PartAttribute("repayment")
    minimum_payment_floor = PartAttribute("repayment")

    def __init__(
        self,
        owner: Person,
        *,
        name: str,
        credit_limit: float,
        balance: float = 0,
        rate_pct: float | None = None,
        minimum_payment_pct: float | None = None,
        minimum_payment_floor: float | None = None,
        payment_strategy: "PaymentStrategy" = PaymentStrategy.MINIMUM,
        payment_monthly: float = 0.0,
        spending_charge_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Revolving debt.

        Every argument after the owner is keyword-only.

        Args:
            owner: The person who owns this debt.
            name: Name of the account / issuer.
            credit_limit: Credit limit.
            balance: Current balance owed.
            rate_pct: APR, percent (defaults from config).
            minimum_payment_pct: Minimum payment as a percentage of balance (defaults from config).
            minimum_payment_floor: Dollar floor on the minimum payment (defaults from config).
            payment_strategy: How the balance is paid down each month.
            payment_monthly: Monthly payment when ``payment_strategy`` is ``FIXED``.
            spending_charge_pct: Percent of the owner's monthly living spending charged to this debt
                (up to the available credit) instead of paid from the bank. The card then
                pays it down under ``payment_strategy``: ``FULL_BALANCE`` pays the month's charges with
                no interest; ``MINIMUM`` carries a balance. Defaults to 0 (no charges).
        """
        super().__init__(owner, jurisdiction=jurisdiction, currency=currency)
        if not 0 <= spending_charge_pct <= 100:
            raise ValueError("spending_charge_pct must be between 0 and 100")
        config = self.model.base_config.debt.credit_card
        if rate_pct is None:
            rate_pct = config.default_interest_rate
        if minimum_payment_pct is None:
            minimum_payment_pct = config.default_minimum_payment_percent
        if minimum_payment_floor is None:
            minimum_payment_floor = config.default_minimum_payment_floor

        self.name = name
        self.credit_limit = credit_limit
        self.principal = balance
        self.interest = MonthlyInterest(rate_pct)
        self.repayment = Revolving(
            strategy=payment_strategy,
            fixed_payment=payment_monthly,
            minimum_payment_percent=minimum_payment_pct,
            minimum_payment_floor=minimum_payment_floor,
        ).attach(self)
        self.spending_charge_pct = float(spending_charge_pct)
        #: Charged to the debt so far this year.
        self.charges_this_year = 0.0
        # This month's purchases, which accrue no interest until billed.
        self._unbilled = 0.0

        getattr(self.model.registries, self.REGISTRY).register(owner, self)
        self.model.ledger.post_opening(self, self.principal, liability=True)

    @property
    def balance(self) -> float:
        """The balance owed (:attr:`principal`, by the name a statement uses)."""
        return self.principal

    @balance.setter
    def balance(self, value: float) -> None:
        self.principal = value

    def get_available_credit(self) -> float:
        """Get available credit remaining"""
        return max(0, self.credit_limit - self.balance)

    def charge(self, amount: float, *, sink: str = "card purchase", post: bool = True, grace: bool = False) -> bool:
        """Charge amount to the card. Returns success status.

        ``post=False`` leaves the ledger to the caller (settlement posts charged bills by line).
        ``grace=True`` (the monthly spending charges) accrues no interest on the charge until it is
        billed, with the month's payment.
        """
        if amount < 0:
            raise ValueError("Cannot charge negative amounts")
        if amount == 0:
            return True  # No-op for zero charges
        if amount <= self.get_available_credit() + 1e-9:
            self.balance += amount
            self.charges_this_year += amount
            if grace:
                # The month's purchases accrue no interest until billed (paid with this month's
                # payment under FULL_BALANCE; carried into next month otherwise).
                self._unbilled += amount
            if post:
                self.model.ledger.post(amount, FlowKind.SPENDING, from_account=self, sink=sink, agent=self.person)
            return True
        return False

    def spending_charge(self, month_spending: float) -> float:
        """The part of a month's living spending charged to this debt (``spending_charge_pct``, up to
        the available credit)."""
        if self.spending_charge_pct <= 0 or month_spending <= 0:
            return 0.0
        return min(month_spending * self.spending_charge_pct / 100, self.get_available_credit())

    @property
    def interest_bearing_balance(self) -> float:
        """The balance less this month's new charges, which accrue no interest until billed."""
        return max(0.0, self.principal - self._unbilled)

    def get_minimum_payment(self) -> float:
        """Minimum payment required this month, recomputed from the current balance."""
        return self.repayment.minimum_payment()

    def service_month(self) -> float:
        paid = super().service_month()
        self._unbilled = 0.0  # billed with this month's payment
        return paid

    def on_year_start(self):
        super().on_year_start()
        self.charges_this_year = 0.0

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Card: {html.escape(self.name)}</li>"
        desc += f"<li>Credit Limit: ${self.credit_limit:,.2f}</li>"
        desc += f"<li>Current Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Available Credit: ${self.get_available_credit():,.2f}</li>"
        desc += f"<li>Interest Rate: {self.yearly_interest_rate}%</li>"
        desc += f"<li>Minimum Payment: ${self.get_minimum_payment():,.2f}</li>"
        desc += "</ul>"
        return desc


class CreditCard(RevolvingDebt):
    """A credit card: revolving debt with a card name and (optional) network type."""

    def __init__(
        self,
        owner: Person,
        *,
        name: str,
        credit_limit: float,
        balance: float = 0,
        rate_pct: float | None = None,
        minimum_payment_pct: float | None = None,
        card_type: CreditCardType | None = None,
        payment_strategy: "PaymentStrategy" = PaymentStrategy.MINIMUM,
        payment_monthly: float = 0.0,
        spending_charge_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Models a credit card for a person.

        Every argument after the owner is keyword-only.

        Args:
            owner: The person who owns this credit card.
            name: Card issuing company.
            credit_limit: Credit limit on the card.
            balance: Current balance owed.
            rate_pct: APR, percent.
            minimum_payment_pct: Minimum payment as percentage of balance.
            card_type: Card network (Visa, MasterCard, ...).
            payment_strategy: How the balance is paid down each month.
            payment_monthly: Monthly payment when ``payment_strategy`` is ``FIXED``.
            spending_charge_pct: Percent of the owner's monthly living spending charged to the card
                (see :class:`RevolvingDebt`). Defaults to 0.
        """
        super().__init__(
            owner,
            name=name,
            credit_limit=credit_limit,
            balance=balance,
            rate_pct=rate_pct,
            minimum_payment_pct=minimum_payment_pct,
            payment_strategy=payment_strategy,
            payment_monthly=payment_monthly,
            spending_charge_pct=spending_charge_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.card_name = name
        self.card_type = card_type
