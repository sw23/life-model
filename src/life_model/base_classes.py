# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar, Optional

from ._aliases import warn_moved_name
from .debt.base import Debt
from .debt.interest import MonthlyInterest
from .debt.lien import same_amounts
from .debt.repayment import Amortizing
from .economy import annual_to_monthly
from .ledger import FlowKind
from .markets import ASSET_CLASS_RATES, market_annual_rate, market_monthly_rate, resolve_asset_class
from .model import LifeModelAgent, snap_money
from .parts import PartAttribute
from .situs import assign_situs

#: Two amounts closer than this are the same.
_SAME_AMOUNT = 1e-6

if TYPE_CHECKING:
    from .jurisdiction import Jurisdiction
    from .people.person import Person

#: The U.S. account bases this module re-exports under their legacy import path.
_US_BASES = ("RetirementAccount", "TaxAdvantagedAccount")


def __getattr__(name: str):
    """The U.S. account bases (``TaxAdvantagedAccount``, ``RetirementAccount``), imported from the U.S. pack
    (:mod:`life_model.countries.us.agents.base`) on first use."""
    if name in _US_BASES:
        from .countries.us.agents import base

        warn_moved_name(__name__, name, "life_model.countries.us.agents.base")
        return getattr(base, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class FinancialAccount(LifeModelAgent, ABC):
    """Abstract base class for all financial accounts with balances.

    Provides uniform balance storage, deposit/withdraw validation, and balance-history tracking so
    subclasses don't reimplement these. Subclasses with a *derived* balance (e.g. the 401k, whose
    balance is pretax + roth) override the ``balance`` property; the setter must either work or
    raise — it must never silently discard a write.

    ``beneficiary`` is an optional per-account designation: at the owner's death the account is
    routed to that (surviving) beneficiary instead of the residual estate — the way real
    retirement accounts and payable-on-death accounts pass by designation, not by will. A
    predeceased beneficiary falls back to the residual-estate path. Designation changes *who*
    receives the account, not the estate-tax base (see ``Person._transfer_estate``). Subclasses
    that don't expose the keyword can have ``account.beneficiary`` assigned directly.
    """

    #: Whether the balance is the household's (counted in net worth and the conservation check).
    #: False for a donor-advised fund, whose money has been given away.
    IN_NET_WORTH: ClassVar[bool] = True
    #: The model stat (``LifeModel.EXTRA_STATS`` name) that reports this account's year-end balance.
    BALANCE_STAT: ClassVar[str | None] = None

    def collect_stats(self):
        """Report the year-end balance in :attr:`BALANCE_STAT`, when the account type has one."""
        if self.BALANCE_STAT is not None:
            setattr(self, self.BALANCE_STAT, self.balance)

    def __init__(
        self,
        person: "Person",
        balance: float = 0,
        *,
        beneficiary: Optional["Person"] = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        super().__init__(person.model)
        self.person = person
        #: The account's situs and currency, from the owner's residence unless given (fixed).
        assign_situs(self, person, jurisdiction=jurisdiction, currency=currency)
        self._balance = float(balance)
        self.beneficiary = beneficiary
        #: The co-owner of a joint account (a spouse), or None. Bank and brokerage accounts take it
        #: (``joint_owner=``); see :meth:`income_owners` and ``Person.die``.
        self.joint_owner: Person | None = None
        self.stat_balance_history = []
        if self.IN_NET_WORTH:
            self.model.ledger.post_opening(self, self._balance)

    @property
    def owner(self) -> "Person":
        """The account's owner (the same person as ``person``)."""
        return self.person

    @owner.setter
    def owner(self, value: "Person") -> None:
        self.person = value

    @property
    def stated_rate_pct(self) -> float | None:
        """The yearly return the account was given, percent; None when it has none or follows the economy."""
        return None

    def income_owners(self) -> "list[tuple[Person, float]]":
        """Who reports this account's income, with their shares: the owner, or both owners half and half
        for a joint account while both are alive (it matters on separate returns)."""
        joint = self.joint_owner
        if joint is not None and not joint.is_deceased and not self.person.is_deceased:
            return [(self.person, 0.5), (joint, 0.5)]
        return [(self.person, 1.0)]

    def add_income(self, income_type, amount: float, *, source: str) -> None:
        """Book ``amount`` of this account's income on its owners' ledgers (split for a joint account)."""
        for person, share in self.income_owners():
            person.income.add(income_type, amount * share, source=source, origin=self)

    @property
    def balance(self) -> float:
        """Current account balance."""
        return self._balance

    @balance.setter
    def balance(self, value: float) -> None:
        # Monthly flows add twelfths; drop the floating-point residue (see ``snap_money``).
        self._balance = snap_money(value)

    def get_balance(self) -> float:
        """Get current account balance"""
        return self.balance

    def deposit(self, amount: float) -> bool:
        """Deposit amount into account. Returns success status.

        Negative amounts raise ``ValueError``; zero is a no-op that succeeds.
        """
        if amount < 0:
            raise ValueError("Deposit amount cannot be negative")
        self.balance += amount
        return True

    def withdraw(self, amount: float) -> float:
        """Withdraw amount from account. Returns actual amount withdrawn.

        Non-positive amounts withdraw nothing; a request larger than the balance withdraws the
        whole balance.
        """
        if amount <= 0:
            return 0.0
        amount_withdrawn = min(self.balance, amount)
        self.balance -= amount_withdrawn
        return amount_withdrawn

    def record_balance_history(self) -> None:
        """Append the year-end balance to ``stat_balance_history`` (one entry per simulated year)."""
        self.stat_balance_history.append(self.balance)

    def on_year_end(self):
        """Track the year-end balance."""
        self.record_balance_history()


class Loan(Debt, ABC):
    """Abstract base class for amortizing loans: a :class:`~life_model.debt.base.Debt` charged
    :class:`~life_model.debt.interest.MonthlyInterest` and repaid on an
    :class:`~life_model.debt.repayment.Amortizing` schedule.

    :meth:`make_payment` applies a single **monthly** payment (loans
    compound and amortize monthly) with all the clamps — interest is charged on the current
    principal, principal never goes negative, and extra principal that exceeds the balance simply
    pays the loan off. The tax unit services each loan once a month (:meth:`service_month`) with the
    month's bills; ``interest_paid_this_year`` accumulates the year's interest (reset at each year
    start) for the interest deductions and stats. :meth:`make_yearly_payment` (twelve payments at
    once) is for direct callers. Concrete subclasses supply only rate/term/identification and
    register themselves; they do not re-implement payment math.

    Terms are in months: ``term_months`` is canonical and ``term_years`` is sugar for
    ``term_months / 12`` (the ``length_years`` attribute). A loan already in progress is entered the way
    its statement shows it — an ``origination`` month (or ``payments_made``), the ``remaining_months``,
    the ``current_balance`` and the payment — and :func:`~life_model.debt.terms.resolve_loan_terms` fills in
    the rest and rejects inputs that contradict each other. ``extra_principal_monthly`` is paid with
    every scheduled payment. ``schedule="statement"`` trusts a current balance above the original schedule
    (a loan behind on its payments) and amortizes from it.

    A loan made in a month counts as made at the end of it: its first payment, with one month's interest, is the month
    after (:attr:`payment_due`). That is a loan whose ``origination`` is the current month, a mortgage that buys a home,
    and a new loan (one with none of the inputs of a loan in progress) constructed during a run. One constructed before
    the run starts without an origination is owed already, and pays from the first month.
    """

    interest: MonthlyInterest
    repayment: Amortizing

    loan_amount = PartAttribute("repayment")
    term_months = PartAttribute("repayment")
    payments_made = PartAttribute("repayment")
    remaining_months = PartAttribute("repayment")
    origination = PartAttribute("repayment")
    extra_principal_monthly = PartAttribute("repayment")
    schedule = PartAttribute("repayment")
    payment_due = PartAttribute("repayment")

    def __init__(
        self,
        owner: "Person",
        *,
        original_amount: float | None = None,
        rate_pct: float | None = None,
        term_years: float | None = None,
        current_balance: float | None = None,
        payment_monthly: float | None = None,
        term_months: int | None = None,
        origination=None,
        payments_made: int | None = None,
        remaining_months: int | None = None,
        extra_principal_monthly: float = 0.0,
        schedule: str = "contract",
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        super().__init__(owner, jurisdiction=jurisdiction, currency=currency)
        as_of = (self.model.year, self.model.month)
        in_progress = (current_balance, origination, payments_made, remaining_months)
        if self._run_started and all(given is None for given in in_progress):
            origination = as_of
        self._set_terms(
            schedule=schedule,
            as_of=as_of,
            loan_amount=original_amount,
            interest=None if rate_pct is None else MonthlyInterest(rate_pct),
            length_years=term_years,
            principal=current_balance,
            monthly_payment=payment_monthly,
            term_months=term_months,
            origination=origination,
            payments_made=payments_made,
            remaining_months=remaining_months,
            extra_principal_monthly=extra_principal_monthly,
        )

        # A loan taken out mid-run financed something outside the balance sheet (a car, tuition).
        self.model.ledger.post_opening(self, self.principal, liability=True)

    def _open_books(self) -> None:
        super()._open_books()
        # The payment histories have one entry per payment; these have one per simulated year (convenient for plotting
        # against the yearly simulation timeline).
        self.stat_yearly_principal_payment_history: list[float] = []
        self.stat_yearly_interest_payment_history: list[float] = []
        # The year's principal repaid: by the payments, at once (a payoff), and by the month the debt was borrowed.
        self._principal_paid_this_year = 0.0
        self._paid_off_this_year = 0.0
        self._repaid_this_year: dict[tuple[int, int] | None, float] = {}

    @property
    def _run_started(self) -> bool:
        """Whether the model has begun its first month (a loan constructed since is taken out during the run)."""
        return self.model.current_stage is not None or self.model.period > 0

    #: How resolution errors name the arguments (the constructor's names).
    TERM_NAMES: ClassVar[dict[str, str]] = {"monthly_payment": "payment_monthly"}

    def _set_terms(
        self,
        *,
        as_of: tuple[int, int] | None,
        loan_amount: float | None,
        interest: MonthlyInterest | None,
        length_years: float | None,
        principal: float | None,
        monthly_payment: float | None,
        term_months: int | None,
        origination,
        payments_made: int | None,
        remaining_months: int | None,
        extra_principal_monthly: float = 0.0,
        schedule: str = "contract",
    ) -> None:
        """Resolve and store the loan's terms (see :func:`~life_model.debt.terms.resolve_loan_terms`;
        ``schedule="statement"`` trusts the statement's balance over the original schedule)."""
        from .debt.terms import resolve_loan_terms

        if interest is None:
            raise TypeError(f"{type(self).__name__} needs an interest rate")
        if term_months is None and length_years is not None:
            term_months = round(length_years * 12)
        elif term_months is not None and length_years is not None and round(length_years * 12) != term_months:
            raise ValueError(f"length_years={length_years} and term_months={term_months} disagree")
        if extra_principal_monthly < 0:
            raise ValueError("extra_principal_monthly must not be negative")
        terms = resolve_loan_terms(
            rate_pct=interest.rate_pct,
            as_of=as_of,
            original_amount=loan_amount,
            term_months=term_months,
            origination=origination,
            payments_made=payments_made,
            remaining_months=remaining_months,
            current_balance=principal,
            monthly_payment=monthly_payment,
            names=self.TERM_NAMES,
            schedule=schedule,
            currency=getattr(self, "currency", None),
        )
        self.interest = interest
        self.principal = terms.current_balance
        self.repayment = Amortizing(
            loan_amount=terms.original_amount,
            term_months=terms.term_months,
            monthly_payment=terms.monthly_payment,
            payments_made=terms.payments_made,
            origination=terms.origination,
            made_in=as_of if terms.is_new(as_of) else None,
            extra_principal_monthly=float(extra_principal_monthly),
            schedule=schedule,
        ).attach(self)

    @property
    def length_years(self) -> float:
        """The term in years (``term_months / 12``; an int for a whole number of years)."""
        years = self.term_months / 12
        return int(years) if years == int(years) else years

    @length_years.setter
    def length_years(self, value: float) -> None:
        self.term_months = round(value * 12)

    def refinance(
        self,
        rate_pct: float,
        *,
        term_months: int | None = None,
        term_years: float | None = None,
        costs: float = 0.0,
        finance_costs: bool = False,
        cash_out: float = 0.0,
    ) -> float:
        """Refinance: a new loan at ``rate_pct`` for the current balance (plus ``cash_out``,
        and ``costs`` when ``finance_costs``), amortized over the new term from this month.

        Closing ``costs`` not financed are paid now through the household waterfall; ``cash_out`` is
        paid to the owner. Returns the new principal.
        """
        return self._refinance(
            MonthlyInterest(rate_pct),
            term_months=term_months,
            term_years=term_years,
            costs=costs,
            finance_costs=finance_costs,
            cash_out=cash_out,
        )

    def _refinance(
        self,
        interest: MonthlyInterest,
        *,
        term_months: int | None,
        term_years: float | None,
        costs: float,
        finance_costs: bool,
        cash_out: float,
    ) -> float:
        """:meth:`refinance` at ``interest``."""
        from .ledger import FlowKind
        from .model import Event, EventKind

        if term_months is None:
            if term_years is None:
                raise ValueError("refinance needs term_months or term_years")
            term_months = round(term_years * 12)
        if costs < 0 or cash_out < 0:
            raise ValueError("refinance costs and cash_out must not be negative")
        name = getattr(self, "name", None) or type(self).__name__
        cause = f"refinance of {name}"
        ledger = self.model.ledger
        old_principal = self.principal
        if cash_out > 0:
            self._pay_cash_out(cash_out, cause)
        if costs > 0:
            if finance_costs:
                ledger.post(
                    costs,
                    FlowKind.DEBT_SERVICE,
                    from_account=self,
                    sink="refinance closing costs",
                    cause=cause,
                    agent=self.person,
                )
            else:
                from .people.payment_unit import PaymentUnit

                unpaid = PaymentUnit.for_member(self.person).pay_bills(
                    costs, kind=FlowKind.DEBT_SERVICE, sink="refinance closing costs", cause=cause
                )
                self.person.add_debt(unpaid, kind=FlowKind.DEBT_SERVICE, sink="refinance closing costs", cause=cause)
        new_principal = old_principal + cash_out + (costs if finance_costs else 0.0)
        self._record_payoff(old_principal)  # the new loan repays the old one
        self._on_refinance(old_principal, new_principal)
        self._restart(new_principal, interest, term_months, origination=(self.model.year, self.model.month))
        self.model.event_log.add(
            Event(
                EventKind.REFINANCED,
                person=self.person,
                amount=new_principal,
                account=self,
                cause=cause,
                message=f"{self.person.name} refinanced {name}: {self.model.format_money(new_principal)} at "
                f"{interest.quoted_rate_pct:g}% for "
                f"{term_months} months ({self.model.format_money(self.monthly_payment, cents=True)}/month)",
            )
        )
        return new_principal

    def _restart(
        self,
        principal: float,
        interest: MonthlyInterest,
        term_months: int,
        *,
        origination: tuple[int, int] | None = None,
    ) -> None:
        """Start a new schedule for ``principal`` at ``interest``."""
        self.principal = principal
        self.interest = interest
        self.repayment.restart(principal, term_months, origination)

    def _on_refinance(self, old_principal: float, new_principal: float) -> None:
        """Hook for subclasses (a mortgage keeps its grandfathered acquisition debt)."""

    def _pay_cash_out(self, amount: float, cause: str) -> None:
        """Pay a refinance's cash-out to the owner (borrowed from this loan)."""
        from .ledger import FlowKind

        self.person.receive_cash(amount, source=cause, kind=FlowKind.BORROW, from_account=self, cause=cause)

    def calculate_monthly_payment(self) -> float:
        """The fully-amortizing monthly payment on the loan amount over the term (at any rate, 0% included)."""
        return self.repayment.level_payment()

    def make_yearly_payment(self, monthly_payment: float | None = None, extra_to_principal: float = 0) -> float:
        """Amortize one simulated year as twelve monthly payments.

        ``extra_to_principal`` is applied once (in the first month). Payments stop early once the
        loan is paid off. ``interest_paid_this_year`` is updated to the interest charged across the
        year.

        Returns:
            float: Total cash paid across the year.
        """
        if monthly_payment is None:
            monthly_payment = self.monthly_payment
        total_paid = 0.0
        interest_this_year = 0.0
        principal_this_year = 0.0
        for month in range(12):
            if self.principal <= 0:
                break
            extra = extra_to_principal if month == 0 else 0.0
            total_paid += self.make_payment(monthly_payment, extra)
            interest_this_year += self.stat_interest_payment_history[-1]
            principal_this_year += self.stat_principal_payment_history[-1]
        self.interest_paid_this_year = interest_this_year
        self.stat_yearly_principal_payment_history.append(principal_this_year)
        self.stat_yearly_interest_payment_history.append(interest_this_year)
        return total_paid

    def service_month(self) -> float:
        """Make this month's payment, once the first is due (:attr:`payment_due`)."""
        return self._service_due_month() if self.payment_due else 0.0

    def _service_due_month(self) -> float:
        """:meth:`service_month` in a month with a payment due."""
        return super().service_month()

    def service_year(self) -> float:
        """Service this loan for one simulated year at its scheduled payment (twelve payments)."""
        return self.make_yearly_payment(self.monthly_payment)

    def _record_month(self, principal: float, interest: float) -> None:
        super()._record_month(principal, interest)
        self._principal_paid_this_year += principal
        self._book_repayment(principal)

    def _record_payoff(self, principal: float) -> None:
        """Add principal repaid at once outside the payments (a payoff out of a sale's price, or the old loan's
        balance at a refinance) to the year's principal repaid. The yearly payment stats leave it out."""
        self._paid_off_this_year += principal
        self._book_repayment(principal)

    def close(self, paid: float) -> None:
        self._record_payoff(paid)
        super().close(paid)

    @property
    def borrowed(self) -> "tuple[int, int] | None":
        """``(year, month)`` the outstanding debt was borrowed (None: unknown): the origination, or the month of the
        refinance that replaced the original loan. A renewal reprices the loan without borrowing, so it keeps it."""
        return self.origination

    def _book_repayment(self, principal: float) -> None:
        borrowed = self.borrowed
        self._repaid_this_year[borrowed] = self._repaid_this_year.get(borrowed, 0.0) + principal

    @property
    def principal_paid_this_year(self) -> float:
        """The principal repaid so far this year: scheduled and extra payments, and a payoff at a sale or of the old
        loan at a refinance."""
        return self._principal_paid_this_year + self._paid_off_this_year

    def scheduled_payment(self) -> float | None:
        """What is paid each month, extra principal included; None for a loan whose payment does not go by a schedule."""
        return self.monthly_payment + self.extra_principal_monthly

    def scheduled_so_far(self) -> "tuple[float, dict[int, float]]":
        """The interest of the months of a year under way before this one, and the balance at the start of each, when the loan
        was paid as its schedule goes: figured back from today's balance."""
        model, payment, rate = self.model, self.scheduled_payment(), self.monthly_interest_rate
        first = model.first_month_of_year
        if self.origination is not None and self.origination[0] == model.year:
            first = max(first, self.origination[1] + 1)  # nothing is due in the month it was made
        owed, interest = self.principal, 0.0
        balances: dict[int, float] = {}
        for month in reversed(range(first, model.month) if payment is not None and owed > 0 else ()):
            before = (owed + payment) / (1 + rate)  # type: ignore[operator]
            interest += before * rate
            balances[month] = owed = before
        return interest, balances

    def year_so_far(self) -> dict:
        """The year's payments, unless they went as the loan's schedule does (:meth:`scheduled_so_far`)."""
        figures = super().year_so_far()
        interest, balances = self.scheduled_so_far()
        paid = figures.pop("interest_paid", 0.0)
        by_month = figures.pop("balances", {})
        as_scheduled = abs(paid - interest) <= _SAME_AMOUNT and (self.lien is None or same_amounts(by_month, balances))
        if as_scheduled:
            return figures
        return {"interest_paid": paid, **({} if self.lien is None else {"balances": by_month}), **figures}

    def resume_year(self, figures) -> None:
        """Take over the year's payments: those given, or as the loan's schedule goes (:meth:`scheduled_so_far`)."""
        interest, balances = self.scheduled_so_far()
        given = {"interest_paid": interest, **figures}
        if self.lien is not None:
            given = {"balances": balances, **given}
            balances = given["balances"]
        super().resume_year(given)
        if balances:
            self._principal_paid_this_year = max(0.0, balances[min(balances)] - self.principal)
            self._repaid_this_year = {self.borrowed: self._principal_paid_this_year}

    @property
    def principal_repaid_by_origination(self) -> "dict[tuple[int, int] | None, float]":
        """The principal repaid so far this year by the month the debt was borrowed (:attr:`borrowed`, None when
        unknown): a refinance's repayment of the old loan, and the old loan's payments before it, under the old
        loan's month."""
        return dict(self._repaid_this_year)

    def on_year_start(self):
        super().on_year_start()
        self._principal_paid_this_year = 0.0
        self._paid_off_this_year = 0.0
        self._repaid_this_year = {}

    def on_year_end(self):
        """Track the year's payments and the year-end balance."""
        self.stat_yearly_principal_payment_history.append(self._principal_paid_this_year)
        self.stat_yearly_interest_payment_history.append(self.interest_paid_this_year)
        super().on_year_end()


class Investment(FinancialAccount, ABC):
    """Abstract base class for investment accounts with growth.

    Growth is applied **monthly** at the month's rate: the economy's monthly return for the
    account's asset class, or, with an explicit annual ``growth_rate`` (an APY), its monthly
    equivalent ``(1 + rate)^(1/12) - 1``. Twelve months at a constant rate therefore compound to
    exactly the annual rate, and every ``Investment`` subclass grows identically given the same
    rate. Money that arrives mid-year grows only from its month on. Subclasses that need a
    different growth model override :meth:`calculate_monthly_growth`.

    An asset class is in the home market of the account's currency unless it names a market
    (``"equity:US"``); a market in another currency adds the month's exchange-rate move
    (:mod:`life_model.markets`).
    """

    # Apply growth before the month's bills are paid (0) so withdrawals see the grown balance.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"step": -10}

    # Maps an account's asset class to the economy rate that drives its return. An asset-class key may also
    # name a market ("equity:US"; see life_model.markets), whose class part is a key of this table.
    _ASSET_CLASS_RATES: ClassVar[dict[str, str]] = ASSET_CLASS_RATES

    def __init__(
        self,
        person: "Person",
        balance: float = 0,
        growth_rate: float | None = None,
        asset_class: str = "equity",
        *,
        beneficiary: Optional["Person"] = None,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        super().__init__(person, balance, beneficiary=beneficiary, jurisdiction=jurisdiction, currency=currency)
        # An explicit growth_rate overrides the economy; None defers to the economy's
        # return for this account's asset class, re-read each year so path/stochastic economies flow
        # through to account growth.
        self._growth_rate_override = growth_rate
        # Asset-class key -> (economy rate name, market currency), resolved once per key.
        self._markets: dict[str, tuple[str, str]] = {}
        try:
            self._market(asset_class)
        except ValueError:
            raise ValueError(
                f"Unknown asset_class {asset_class!r}; expected one of {list(self._ASSET_CLASS_RATES)}, optionally "
                "with a market country ('equity:US')"
            ) from None
        #: "equity", "bond" or "cash" in the account currency's home market, or "<class>:<country>" for that
        #: class in a country's market ("equity:US").
        self.asset_class = asset_class
        #: Target allocation as fractions by asset class, or None (one ``asset_class``).
        self.allocation: dict[str, float] | None = None
        # The allocation's current (drifted) weights; reset to the target at each year end.
        self._weights: dict[str, float] = {}
        self.set_allocation(allocation)
        if expense_ratio_pct < 0:
            raise ValueError("expense_ratio_pct must be non-negative")
        #: Annual fund expense ratio (percent), netted out of the return a twelfth a month.
        self.expense_ratio_pct = float(expense_ratio_pct)
        self.stat_growth_history = []

    def set_allocation(self, allocation: "dict[str, float] | None") -> None:
        """Set the target asset allocation (percent by asset class, e.g. ``{"equity": 70, "bond": 30}``;
        must sum to 100). The account then grows at the blend of the economy's returns for those classes,
        drifting with them during the year and rebalanced to the target at each year end. None reverts to
        the single ``asset_class``.

        A key may name a market: ``"equity"`` is equity in the account currency's home market, and
        ``"equity:US"`` or ``"bond:CA"`` the class in that country's market, which grows at its currency's
        return with the exchange-rate move (:func:`~life_model.markets.market_monthly_rate`)."""
        if allocation is None:
            self.allocation = None
            self._weights = {}
            return
        unknown = []
        for key in allocation:
            try:
                self._market(key)
            except ValueError:
                unknown.append(key)
        if unknown:
            raise ValueError(
                f"Unknown asset classes {sorted(unknown)}; expected {list(self._ASSET_CLASS_RATES)}, optionally with "
                "a market country ('equity:US')"
            )
        if any(value < 0 for value in allocation.values()):
            raise ValueError("allocation percentages must be non-negative")
        total = sum(allocation.values())
        if abs(total - 100.0) > 1e-6:
            raise ValueError(f"allocation must sum to 100 percent, got {total:g}")
        self.allocation = {name: value / 100 for name, value in allocation.items() if value > 0}
        self._weights = dict(self.allocation)

    def invest_as(self, other: "Investment") -> None:
        """Hold what ``other`` holds now: its return, its allocation with the weights it has drifted to, and its expense
        ratio."""
        self._growth_rate_override = other._growth_rate_override
        self.asset_class = other.asset_class
        self.allocation = None if other.allocation is None else dict(other.allocation)
        self._weights = dict(other._weights)
        self.expense_ratio_pct = other.expense_ratio_pct

    @property
    def allocation_pct(self) -> "dict[str, float] | None":
        """The target allocation in percent (None without one)."""
        return None if self.allocation is None else {k: v * 100 for k, v in self.allocation.items()}

    @property
    def stated_rate_pct(self) -> float | None:
        """The yearly return the account was given, net of the expense ratio; None when it follows the economy."""
        return None if self._growth_rate_override is None else self._growth_rate_override - self.expense_ratio_pct

    @property
    def growth_rate(self) -> float:
        """Annual growth rate (percent): the explicit override if set, else the economy's return (the
        target allocation's blend), net of the expense ratio."""
        if self._growth_rate_override is not None:
            return self._growth_rate_override - self.expense_ratio_pct
        if self.allocation is not None:
            gross = sum(w * self._market_annual_rate(c) for c, w in self.allocation.items())
        else:
            gross = self._market_annual_rate(self.asset_class)
        return gross - self.expense_ratio_pct

    @growth_rate.setter
    def growth_rate(self, value: float | None) -> None:
        self._growth_rate_override = value

    @property
    def monthly_growth_rate(self) -> float:
        """This month's growth rate (percent): the monthly equivalent of the explicit annual override,
        else the economy's monthly return for the asset class (or the allocation's current blend), less a
        twelfth of the expense ratio."""
        fee = self.expense_ratio_pct / 12
        if self._growth_rate_override is not None:
            return annual_to_monthly(self._growth_rate_override) - fee
        if self._weights:
            return sum(w * self._market_monthly_rate(c) for c, w in self._weights.items()) - fee
        return self._market_monthly_rate(self.asset_class) - fee

    def _market(self, key: str) -> tuple[str, str]:
        """``(economy rate name, market currency)`` of an asset-class key, resolved once
        (:func:`~life_model.markets.resolve_asset_class`)."""
        resolved = self._markets.get(key)
        if resolved is None:
            resolved = self._markets[key] = resolve_asset_class(key, self.currency)
        return resolved

    def _market_monthly_rate(self, key: str) -> float:
        """This month's return (percent, in the account's currency) of one asset-class key."""
        rate_name, market = self._market(key)
        return market_monthly_rate(self.model, rate_name, market, self.currency)

    def _market_annual_rate(self, key: str) -> float:
        """This year's return (percent, in the account's currency) of one asset-class key."""
        rate_name, market = self._market(key)
        return market_annual_rate(self.model, rate_name, market, self.currency, self.model.year)

    def _drift_allocation(self) -> None:
        """Let the allocation's weights drift with this month's class returns (call once a month, after
        the growth is applied). A no-op without an allocation or with an explicit growth rate."""
        if not self._weights or self._growth_rate_override is not None:
            return
        grown = {c: w * (1 + self._market_monthly_rate(c) / 100) for c, w in self._weights.items()}
        total = sum(grown.values())
        if total > 0:
            self._weights = {c: v / total for c, v in grown.items()}

    def rebalance(self) -> None:
        """Rebalance to the target allocation (done at each year end)."""
        if self.allocation is not None:
            self._weights = dict(self.allocation)

    def calculate_growth(self) -> float:
        """A year of growth on the current balance at the annual rate (``balance * rate``): an
        estimate for display; the engine grows the balance monthly (:meth:`calculate_monthly_growth`)."""
        return self.balance * (self.growth_rate / 100)

    def calculate_monthly_growth(self) -> float:
        """This month's growth on the current balance."""
        return self.balance * (self.monthly_growth_rate / 100)

    def apply_growth(self):
        """Apply this month's growth to the balance."""
        growth = self.calculate_monthly_growth()
        self.balance += growth
        self.stat_growth_history.append(growth)
        self._post_growth(growth)
        self._drift_allocation()
        return growth

    def _post_growth(self, growth: float) -> None:
        """Post a month's market growth of this account to the ledger."""
        if self.IN_NET_WORTH:
            self.model.ledger.post(growth, FlowKind.GROWTH, to_account=self, source="market", agent=self.person)

    def step(self):
        """Apply the month's growth."""
        self.apply_growth()

    def on_year_end(self):
        """Track the year-end balance and rebalance to the target allocation."""
        super().on_year_end()
        self.rebalance()


class Benefit(LifeModelAgent, ABC):
    """Abstract base class for benefits that provide periodic payments"""

    def __init__(
        self,
        person: "Person",
        company: str,
        *,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        super().__init__(person.model)
        self.person = person
        assign_situs(self, person, jurisdiction=jurisdiction, currency=currency)
        self.company = company

    @abstractmethod
    def get_annual_benefit(self) -> float:
        """Calculate annual benefit amount"""

    @abstractmethod
    def is_eligible(self) -> bool:
        """Check if person is eligible to receive benefits"""
