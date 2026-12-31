# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The model's append-only cash-flow ledger and the household balance sheet it reconciles with.

Every movement of money the simulation makes is posted once, as a :class:`LedgerEntry` on
``model.ledger`` (a :class:`CashFlowLedger`), at the point where the economic event happens (a
paycheck, a sale, a bill, a tax payment), not at the account primitives (``deposit``/``withdraw``),
which are building blocks of those events.

**Endpoints.** An entry moves ``amount`` *from* one endpoint *to* another. An endpoint inside the
household balance sheet is an *account label* (``from_account`` / ``to_account``): an agent label
such as ``"BankAccount:12"`` (see :func:`account_label`), or a person's pseudo-accounts
``"Cash:<id>"`` (cash held with no bank account) and ``"Debt:<id>"`` (unpaid bills carried as
debt). An endpoint outside it is a free-text counterparty (``source`` / ``sink``: ``"Acme"``,
``"IRS"``, ``"market"``). So an entry is

* an **inflow** (external ``source`` → household account): raises net worth by ``amount``;
* an **outflow** (household account → external ``sink``): lowers net worth by ``amount``;
* a **transfer** (household account → household account): no effect on net worth.

For a liability account (a loan, ``Debt:<id>``), money *to* it pays it down and money *from* it is
new borrowing, so the same rules hold. Amounts are normally positive; a correction (a payroll
true-up after a pay cut) may be negative.

**Conservation.** Because external flows are posted where they happen and balances are measured
independently (:func:`household_balance_sheet`), the year's change in net worth must equal the
year's net external flow. :mod:`life_model.checks` asserts it; any difference is money the
simulation created or destroyed without saying so.

**Time.** Entries carry the ``year`` and ``month`` they were posted in and the ``stage`` that posted
them.

**Currency.** Every entry has a ``currency``: its endpoints' (an entry never mixes two).
:meth:`CashFlowLedger.post_transfer` is the one way to move money between two household accounts. Between
accounts in different currencies it posts the ``kind`` leg out of the source into that currency's FX
clearing pseudo-account ``FX:<code>``, an :attr:`FlowKind.FX_CONVERSION` pair (an outflow in the source
currency and an inflow in the destination currency, so each currency conserves on its own), the spread as
:attr:`FlowKind.FX_COST` (``economy.fx.cost_pct``) and the ``kind`` leg into the destination. A bill paid to an external
``sink`` from an account in another currency is one outflow in that currency, and its spread another. Once a model holds
a second currency, each month starts with an :attr:`FlowKind.FX_REVALUATION` entry per foreign-currency
balance (in the reporting currency: the balance times the change in its rate), so net worth in the
reporting currency conserves too. A one-currency model posts none of these and serializes no ``currency``.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from enum import Enum
from typing import TYPE_CHECKING, Any

from .currency import _default_currency_code

if TYPE_CHECKING:
    import pandas as pd

    from .model import LifeModel


class FlowKind(str, Enum):
    """What a ledger entry is: the kind of economic event that moved the money (one-line meanings in
    :data:`FLOW_KIND_DOCS`)."""

    WAGE = "wage"  #: Salary paid by an employer.
    BONUS = "bonus"  #: Bonus paid by an employer.
    VEST = "vest"  #: Stock compensation vesting (to cash or a brokerage account).
    BUSINESS_INCOME = "business_income"  #: Self-employment net profit (Schedule C) paid to the owner.
    INTEREST = "interest"  #: Interest earned (bank accounts).
    DIVIDEND = "dividend"  #: Dividends paid into an account.
    GROWTH = "growth"  #: Market growth of an account or asset (negative in a down year).
    CONTRIBUTION = "contribution"  #: Money put into a savings account (from pay, the bank, or an employer).
    MATCH = "match"  #: Employer 401k match (negative when forfeited).
    WITHDRAWAL = "withdrawal"  #: Money taken out of a savings account into cash.
    RMD = "rmd"  #: A required minimum distribution.
    SALE = "sale"  #: A taxable sale (brokerage holdings, a home).
    TAX = "tax"  #: Income, payroll and estate taxes (negative for a refund).
    PENALTY = "penalty"  #: Additional taxes (early-withdrawal penalties).
    SPENDING = "spending"  #: Living expenses and one-time expenses.
    HOUSING = "housing"  #: Rent, mortgage payments, property tax, insurance, upkeep, purchase costs.
    DEBT_SERVICE = "debt_service"  #: Loan payments and the interest charged on debt.
    PREMIUM = "premium"  #: Insurance premiums (and whole-life cash value credited), an annuity exchanged for income.
    BENEFIT = "benefit"  #: Social Security, pensions, insurance payouts, debt relief.
    BENEFIT_REPAID = "benefit_repaid"  #: Benefits paid back to their program, by the estate of somebody overpaid.
    TRANSFER = "transfer"  #: Money moved between household accounts.
    GIFT = "gift"  #: Charity, trust funding, and gifts received.
    INHERITANCE = "inheritance"  #: Assets passing at a death.
    BORROW = "borrow"  #: New debt: unpaid bills carried forward, policy loans.
    FORFEIT = "forfeit"  #: Value surrendered to a counterparty (unvested match, annuity reserve at death).
    OPENING_BALANCE = "opening_balance"  #: An account or asset that enters the simulation mid-run.
    OTHER = "other"  #: Unclassified external flows (e.g. ``receive_cash`` from user code).
    FX_CONVERSION = "fx_conversion"  #: One currency's side of a conversion between two household accounts.
    FX_COST = "fx_cost"  #: The spread a currency conversion costs.
    FX_REVALUATION = "fx_revaluation"  #: Change in a foreign-currency balance's value in the reporting currency.


#: Where the assets go, and where the relief from the debts comes from, at a death with no one to inherit.
DISSOLVED_ESTATE = "dissolved estate"
DISCHARGED_DEBTS = "debts discharged with the estate"

#: One-line meaning of every :class:`FlowKind` (rendered into docs/outputs.md).
FLOW_KIND_DOCS: dict[str, str] = {
    "wage": "Salary paid by an employer.",
    "bonus": "Bonus paid by an employer.",
    "vest": "Stock compensation vesting (to cash or a brokerage account), and the spread of exercised stock options.",
    "business_income": "Self-employment net profit (Schedule C) paid to the owner.",
    "interest": "Interest earned (bank accounts).",
    "dividend": "Dividends paid into an account.",
    "growth": "Market growth of an account or asset (negative in a down year).",
    "contribution": "Money put into a savings account (from pay, the bank, or an employer).",
    "match": "Employer 401k match (negative when forfeited).",
    "withdrawal": "Money taken out of a savings account into cash.",
    "rmd": "A required minimum distribution.",
    "sale": "A taxable sale (brokerage holdings, a home).",
    "tax": "Income, payroll and estate taxes (negative for a refund).",
    "penalty": "Additional taxes (early-withdrawal penalties).",
    "spending": "Living expenses and one-time expenses.",
    "housing": "Rent, mortgage payments, property tax, insurance, upkeep, purchase costs.",
    "debt_service": "Loan payments and the interest charged on debt.",
    "premium": "Insurance premiums (and whole-life cash value credited from them), and an annuity's value when it is "
    "annuitized for life.",
    "benefit": "Social Security, pensions, insurance payouts, debt relief.",
    "benefit_repaid": "Benefits paid back to their program: what somebody who died had been overpaid, from the estate.",
    "transfer": "Money moved between household accounts.",
    "gift": "Charity, trust funding, and gifts received.",
    "inheritance": "Assets passing at a death.",
    "borrow": "New debt: unpaid bills carried forward, policy loans.",
    "forfeit": "Value surrendered to a counterparty (unvested match, annuity reserve at death).",
    "opening_balance": "An account or asset that enters the simulation mid-run.",
    "other": "Unclassified external flows (e.g. ``receive_cash`` from user code).",
    "fx_conversion": "One currency's side of a transfer between household accounts in different currencies: an "
    "outflow in the source currency and an inflow in the destination currency (only in a model with more than "
    "one currency).",
    "fx_cost": "The spread a currency conversion costs (``economy.fx.cost_pct`` of the amount converted).",
    "fx_revaluation": "The month's change, in the reporting currency, of a balance held in another currency (the "
    "balance times the change in its exchange rate; posted only in a model with more than one currency).",
}

#: Kinds that exist only in a model with more than one currency.
FX_KINDS = frozenset({"fx_conversion", "fx_cost", "fx_revaluation"})


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """One posted movement of money (see the module docstring for the endpoint rules)."""

    #: Position in the ledger (0-based, strictly increasing).
    seq: int
    year: int
    #: Month within the year (1-12) the entry was posted in.
    month: int | None
    #: The model stage that posted it (``pre_step``, ``events``, ``step``, ``post_step``), or None.
    stage: str | None
    #: A :class:`FlowKind` value.
    kind: str
    amount: float
    #: Household account the money left (None when it came from outside: see ``source``).
    from_account: str | None
    #: Household account the money went to (None when it left the household: see ``sink``).
    to_account: str | None
    #: External counterparty the money came from (inflows).
    source: str | None
    #: External counterparty the money went to (outflows).
    sink: str | None
    #: Why it happened, in words (``"fund 2031 bills + taxes"``, ``"estate of Bob"``).
    cause: str | None
    #: The person the flow belongs to (agent ``unique_id``), when there is one.
    agent_id: int | None
    #: ISO 4217 code of ``amount``: its accounts' currency (serialized only by a model with more than one). The
    #: ledger always gives it; unset, it is the default country's currency.
    currency: str = field(default_factory=_default_currency_code)

    @property
    def is_inflow(self) -> bool:
        return self.from_account is None and self.to_account is not None

    @property
    def is_outflow(self) -> bool:
        return self.from_account is not None and self.to_account is None

    @property
    def is_transfer(self) -> bool:
        return self.from_account is not None and self.to_account is not None

    @property
    def net_worth_effect(self) -> float:
        """How much this entry changes household net worth (0 for a transfer)."""
        if self.is_inflow:
            return self.amount
        if self.is_outflow:
            return -self.amount
        return 0.0


_ENTRY_FIELDS = tuple(field.name for field in fields(LedgerEntry) if field.name != "currency")

#: Column order of :meth:`CashFlowLedger.to_frame`.
LEDGER_COLUMNS = (
    "seq",
    "year",
    "month",
    "stage",
    "kind",
    "amount",
    "from_account",
    "to_account",
    "source",
    "sink",
    "cause",
    "agent_id",
    "from_name",
    "to_name",
)

#: Column order of :meth:`CashFlowLedger.to_frame` in a model with more than one currency.
LEDGER_CURRENCY_COLUMNS = (*LEDGER_COLUMNS[:6], "currency", *LEDGER_COLUMNS[6:])


def fx_label(currency: str) -> str:
    """Label of the FX clearing pseudo-account of ``currency`` (its balance is always zero)."""
    return f"FX:{currency}"


#: Prefixes of a person's own pseudo-account labels (``<prefix>:<person id>``).
_PERSON_LABELS = frozenset({"Cash", "Debt", "TaxDue", "TaxRefund"})


def account_label(account: Any) -> str | None:
    """The ledger label of a household account: an agent becomes ``"<Class>:<unique_id>"``; a
    string is already a label; None stays None."""
    if account is None or isinstance(account, str):
        return account
    return f"{type(account).__name__}:{account.unique_id}"


def cash_label(person: Any) -> str:
    """Label of the cash a person holds outside any bank account (``person.cash``)."""
    return f"Cash:{person.unique_id}"


def debt_label(person: Any) -> str:
    """Label of a person's unpaid-bills debt (``person.debt``), a liability."""
    return f"Debt:{person.unique_id}"


def describe_account(account: Any) -> str:
    """A readable name for an account agent: ``"John's BankAccount (Chase)"``."""
    owner = getattr(account, "person", None) or getattr(account, "owner", None) or getattr(account, "grantor", None)
    owner_name = getattr(owner, "name", None)
    detail = (
        getattr(account, "company", None)
        or getattr(account, "name", None)
        or getattr(account, "fund_name", None)
        or getattr(account, "card_name", None)
        or getattr(account, "school_name", None)
    )
    text = getattr(account, "described_as", None) or type(account).__name__
    if detail:
        text += f" ({detail})"
    return f"{owner_name}'s {text}" if owner_name else text


class CashFlowLedger:
    """Append-only record of every money movement in a model (``model.ledger``)."""

    def __init__(self, model: "LifeModel"):
        self.model = model
        self.entries: list[LedgerEntry] = []
        #: Readable names of the account labels seen (``label -> "John's BankAccount (Chase)"``).
        self.names: dict[str, str] = {}
        # The earlier names of the accounts whose name changed, each with the first entry it no longer holds for.
        self._former_names: dict[str, list[tuple[int, str]]] = {}
        self._causes: list[str] = []
        self._suppress_opening = 0
        # label -> currency of the agent seen under it (filled as labels are first posted).
        self._label_currencies: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Posting
    # ------------------------------------------------------------------

    def _label(self, account: Any) -> str | None:
        label = account_label(account)
        if label is not None and label not in self.names and not isinstance(account, str):
            self.names[label] = describe_account(account)
            currency = getattr(account, "currency", None)
            if currency is not None:
                self._label_currencies[label] = currency
        elif getattr(account, "described_as", None) is not None:
            # An account named by its kind can become another kind's, and pass to somebody else.
            name = describe_account(account)
            if name != self.names[label]:
                self._former_names.setdefault(label, []).append((len(self.entries), self.names[label]))
                self.names[label] = name
        return label

    def _name_at(self, label: str | None, seq: int) -> str | None:
        """The readable name ``label`` had when entry ``seq`` was posted."""
        if not label:
            return None
        former = self._former_names.get(label, ())
        return next((name for until, name in former if seq < until), self.names.get(label))

    def currency_of(self, account: Any) -> str | None:
        """The currency of an account agent or label: the agent's, a person's own pseudo-accounts' (``Cash:``,
        ``Debt:``, ``TaxDue:``, ``TaxRefund:``), an FX clearing account's; None when unknown."""
        if account is None:
            return None
        if not isinstance(account, str):
            return getattr(account, "currency", None)
        found = self._label_currencies.get(account)
        if found is not None:
            return found
        prefix, _, rest = account.partition(":")
        if prefix == "FX":
            return rest
        from .people.person import Person

        for agent in self.model.agents:
            if account_label(agent) == account or (
                isinstance(agent, Person) and prefix in _PERSON_LABELS and rest == str(agent.unique_id)
            ):
                found = getattr(agent, "currency", None)
                break
        if found is not None:
            self._label_currencies[account] = found
        return found

    def name_label(self, label: str, name: str, *, currency: str | None = None) -> None:
        """Give a pseudo-account label (``Cash:``/``Debt:``) a readable name, and with ``currency`` the currency
        its amounts are in (a tax system's balance labels, ``TaxDue:<id>:<cc>``)."""
        self.names.setdefault(label, name)
        if currency is not None:
            self._label_currencies[label] = currency

    def label_currency(self, label: str) -> str | None:
        """The currency a label was named or first posted with (None when it has none recorded yet)."""
        return self._label_currencies.get(label)

    def post(
        self,
        amount: float,
        kind: "FlowKind | str",
        *,
        from_account: Any = None,
        to_account: Any = None,
        source: str | None = None,
        sink: str | None = None,
        cause: str | None = None,
        agent: Any = None,
        currency: str | None = None,
    ) -> LedgerEntry | None:
        """Append an entry. ``from_account``/``to_account`` take an account agent or label; leave the
        external side None and name the counterparty in ``source``/``sink``. Zero amounts are not
        recorded. Returns the entry (or None).

        ``currency`` defaults to the accounts' (the source's, else the destination's, else the person's, else
        the reporting currency). A movement between two household accounts goes through :meth:`post_transfer`.
        """
        if amount == 0:
            return None
        from_label = self._label(from_account)
        to_label = self._label(to_account)
        if from_label is None and to_label is None:
            raise ValueError("A ledger entry needs at least one household account (from_account or to_account)")
        model = self.model
        if currency is None:
            if model.multi_currency:
                currency = (
                    self.currency_of(from_account if from_account is not None else to_account)
                    or getattr(agent, "currency", None)
                    or model.reporting_currency
                )
            else:
                currency = model.reporting_currency
        if cause is None and self._causes:
            cause = self._causes[-1]
        agent_id = getattr(agent, "unique_id", agent)
        entry = LedgerEntry(
            seq=len(self.entries),
            year=self.model.year,
            month=getattr(self.model, "month", None),
            stage=getattr(self.model, "current_stage", None),
            kind=kind.value if isinstance(kind, FlowKind) else str(kind),
            amount=float(amount),
            from_account=from_label,
            to_account=to_label,
            source=None if from_label is not None else (source or "external"),
            sink=None if to_label is not None else (sink or "external"),
            cause=cause,
            agent_id=agent_id,
            currency=currency,
        )
        self.entries.append(entry)
        return entry

    def post_transfer(
        self,
        amount: float,
        from_account: Any,
        to_account: Any,
        kind: "FlowKind | str",
        *,
        source: str | None = None,
        sink: str | None = None,
        cause: str | None = None,
        agent: Any = None,
        fx_cost: float = 0.0,
    ) -> float:
        """Post ``amount`` (in the source account's currency) moved from ``from_account`` to ``to_account``,
        the one way to post a movement between two household accounts. Returns what reaches the destination,
        in its currency: the caller deposits that.

        Between accounts in one currency it posts the single ``kind`` transfer it always has. Between two
        currencies it posts the legs described in the module docstring, converting at this month's rate (net
        of ``economy.fx.cost_pct``). With either account None it is a one-sided :meth:`post` (an inflow from
        ``source`` or an outflow to ``sink``), so callers whose destination is optional can use it too. An outflow that
        pays a bill in another currency says in ``fx_cost`` how much of ``amount`` its conversion cost: that part is
        posted as the spread it is, not as the bill.
        """
        post = self.post
        if fx_cost and to_account is None:
            post(amount - fx_cost, kind, from_account=from_account, sink=sink, cause=cause, agent=agent)
            post(fx_cost, FlowKind.FX_COST, from_account=from_account, sink="fx spread", cause=cause, agent=agent)
            return amount
        if from_account is None or to_account is None or not self.model.multi_currency:
            post(
                amount,
                kind,
                from_account=from_account,
                to_account=to_account,
                source=source,
                sink=sink,
                cause=cause,
                agent=agent,
            )
            return amount
        base = self.currency_of(from_account) or self.model.reporting_currency
        quote = self.currency_of(to_account) or self.model.reporting_currency
        if base == quote:
            post(
                amount, kind, from_account=from_account, to_account=to_account, cause=cause, agent=agent, currency=base
            )
            return amount
        if amount == 0:
            return 0.0
        fx = self.model.fx
        cost = amount * fx.cost_pct / 100
        converted = fx.convert(amount - cost, base, quote)
        out_clearing, in_clearing = fx_label(base), fx_label(quote)
        self.name_label(out_clearing, f"{base} conversion")
        self.name_label(in_clearing, f"{quote} conversion")
        market = f"fx {base}/{quote}"
        post(amount, kind, from_account=from_account, to_account=out_clearing, cause=cause, agent=agent, currency=base)
        post(
            amount - cost,
            FlowKind.FX_CONVERSION,
            from_account=out_clearing,
            sink=market,
            cause=cause,
            agent=agent,
            currency=base,
        )
        post(
            converted,
            FlowKind.FX_CONVERSION,
            to_account=in_clearing,
            source=market,
            cause=cause,
            agent=agent,
            currency=quote,
        )
        post(
            cost, FlowKind.FX_COST, from_account=out_clearing, sink="fx spread", cause=cause, agent=agent, currency=base
        )
        post(converted, kind, from_account=in_clearing, to_account=to_account, cause=cause, agent=agent, currency=quote)
        return converted

    def converts(self, from_account: Any, to_account: Any) -> bool:
        """Whether :meth:`post_transfer` between the two accounts converts (a multi-currency model, both accounts
        known, in different currencies)."""
        if not self.model.multi_currency or from_account is None or to_account is None:
            return False
        reporting = self.model.reporting_currency
        return (self.currency_of(from_account) or reporting) != (self.currency_of(to_account) or reporting)

    def source_amount_for(self, amount: float, from_account: Any, to_account: Any) -> float:
        """The amount of ``from_account``'s currency that :meth:`post_transfer` turns into ``amount`` of
        ``to_account``'s (grossed up for ``economy.fx.cost_pct``); ``amount`` itself when nothing converts."""
        if not self.converts(from_account, to_account):
            return amount
        reporting = self.model.reporting_currency
        base = self.currency_of(from_account) or reporting
        quote = self.currency_of(to_account) or reporting
        fx = self.model.fx
        return fx.convert(amount, quote, base) / (1 - fx.cost_pct / 100)

    def received_for(self, amount: float, from_account: Any, to_account: Any) -> float:
        """What :meth:`post_transfer` of ``amount`` from ``from_account`` delivers to ``to_account``, in its
        currency, without posting (``amount`` itself when nothing converts)."""
        if not self.converts(from_account, to_account):
            return amount
        reporting = self.model.reporting_currency
        base = self.currency_of(from_account) or reporting
        quote = self.currency_of(to_account) or reporting
        fx = self.model.fx
        return fx.convert(amount - amount * fx.cost_pct / 100, base, quote)

    def post_inflow(
        self,
        amount: float,
        currency: str | None,
        to_account: Any,
        kind: "FlowKind | str",
        *,
        source: str | None = None,
        cause: str | None = None,
        agent: Any = None,
    ) -> float:
        """Post ``amount`` of outside money in ``currency`` (income, a benefit) arriving in ``to_account``; return
        what arrives, in the account's currency: the caller deposits that.

        In the account's own currency (or a one-currency model, or with ``currency`` None) it is the one inflow
        :meth:`post` always posted. In another currency the inflow lands in the ``FX:<currency>`` clearing account
        and is converted into the account through the legs of :meth:`post_transfer`."""
        quote = self.currency_of(to_account) or self.model.reporting_currency
        if currency is None or not self.model.multi_currency or currency == quote:
            self.post(amount, kind, to_account=to_account, source=source, cause=cause, agent=agent)
            return amount
        if amount == 0:
            return 0.0
        fx = self.model.fx
        cost = amount * fx.cost_pct / 100
        converted = fx.convert(amount - cost, currency, quote)
        out_clearing, in_clearing = fx_label(currency), fx_label(quote)
        self.name_label(out_clearing, f"{currency} conversion")
        self.name_label(in_clearing, f"{quote} conversion")
        market = f"fx {currency}/{quote}"
        post = self.post
        post(amount, kind, to_account=out_clearing, source=source, cause=cause, agent=agent, currency=currency)
        post(
            amount - cost,
            FlowKind.FX_CONVERSION,
            from_account=out_clearing,
            sink=market,
            cause=cause,
            agent=agent,
            currency=currency,
        )
        post(
            converted,
            FlowKind.FX_CONVERSION,
            to_account=in_clearing,
            source=market,
            cause=cause,
            agent=agent,
            currency=quote,
        )
        post(
            cost,
            FlowKind.FX_COST,
            from_account=out_clearing,
            sink="fx spread",
            cause=cause,
            agent=agent,
            currency=currency,
        )
        post(converted, kind, from_account=in_clearing, to_account=to_account, cause=cause, agent=agent, currency=quote)
        return converted

    def post_revaluation(self, marks: "dict[str, tuple[str, float, int, int, int | None]]") -> None:
        """Post the month's :attr:`FlowKind.FX_REVALUATION` entries: for each foreign-currency balance-sheet line
        marked at the previous month end (``label -> (currency, value, year, month, owner id)``), its value times
        the change in its rate to the reporting currency since then. In the reporting currency."""
        model = self.model
        reporting = model.reporting_currency
        fx = model.fx
        for label, (currency, value, year, month, owner) in marks.items():
            change = fx.rate(currency, reporting) - fx.rate(currency, reporting, year, month)
            self.post(
                value * change,
                FlowKind.FX_REVALUATION,
                to_account=label,
                source="exchange rate",
                cause=f"{currency}/{reporting} revaluation",
                agent=owner,
                currency=reporting,
            )

    @property
    def current_cause(self) -> str | None:
        """The innermost :meth:`caused_by` cause, if any."""
        return self._causes[-1] if self._causes else None

    def describe(self, label: str) -> str:
        """A readable name for ``label`` (looked up among the model's agents if never posted)."""
        if label in self.names:
            return self.names[label]
        for agent in self.model.agents:
            if account_label(agent) == label:
                return describe_account(agent)
        return label

    @contextmanager
    def caused_by(self, cause: str) -> Iterator[None]:
        """Entries posted inside the block without their own ``cause`` get this one."""
        self._causes.append(cause)
        try:
            yield
        finally:
            self._causes.pop()

    @contextmanager
    def moving_balances(self) -> Iterator[None]:
        """Accounts constructed inside the block are funded by money the caller moves (and posts)
        itself, so their opening balance is not posted as new money."""
        self._suppress_opening += 1
        try:
            yield
        finally:
            self._suppress_opening -= 1

    def post_opening(self, account: Any, value: float, *, liability: bool = False, cause: str | None = None) -> None:
        """Post the opening balance of an account, asset or liability created while the model is
        running (by a life event, say). Accounts set up before a run, or inside
        :meth:`moving_balances`, post nothing. A liability's opening balance is an outflow (a
        purchase financed by the new debt)."""
        if value == 0 or self._suppress_opening or getattr(self.model, "current_stage", None) is None:
            return
        owner = getattr(account, "person", None) or getattr(account, "owner", None) or getattr(account, "grantor", None)
        if liability:
            self.post(
                value,
                FlowKind.OPENING_BALANCE,
                from_account=account,
                sink="purchase financed by new debt",
                cause=cause or f"{describe_account(account)} opened",
                agent=owner,
            )
        else:
            self.post(
                value,
                FlowKind.OPENING_BALANCE,
                to_account=account,
                source="opening balance",
                cause=cause or f"{describe_account(account)} opened",
                agent=owner,
            )

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self) -> Iterator[LedgerEntry]:
        return iter(self.entries)

    def between(self, start: int, end: int | None = None) -> list[LedgerEntry]:
        """Entries with ``start <= seq < end``."""
        return self.entries[start:end]

    def for_year(self, year: int) -> list[LedgerEntry]:
        return [entry for entry in self.entries if entry.year == year]

    @staticmethod
    def net_flow(entries: "list[LedgerEntry]") -> float:
        """Net external flow (inflows minus outflows) of ``entries``."""
        return sum(entry.net_worth_effect for entry in entries)

    def to_records(self, start: int = 0, end: int | None = None) -> list[dict[str, Any]]:
        """Entries ``[start, end)`` as dicts (with the accounts' readable names, and ``currency`` in a model
        with more than one currency)."""
        records = []
        names = (*_ENTRY_FIELDS, "currency") if self.model.multi_currency else _ENTRY_FIELDS
        for entry in self.entries[start:end]:
            record = {name: getattr(entry, name) for name in names}
            record["from_name"] = self._name_at(entry.from_account, entry.seq)
            record["to_name"] = self._name_at(entry.to_account, entry.seq)
            records.append(record)
        return records

    def to_frame(self) -> "pd.DataFrame":
        """The ledger as a tidy DataFrame, one row per entry (columns: :data:`LEDGER_COLUMNS`)."""
        import pandas as pd

        columns = LEDGER_CURRENCY_COLUMNS if self.model.multi_currency else LEDGER_COLUMNS
        return pd.DataFrame(self.to_records(), columns=list(columns))


# ----------------------------------------------------------------------
# Balance sheet
# ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PositionIdentity:
    """Account and owner details as of the balance sheet's date.

    ``account_spec_id`` is the household spec ``id`` of the line's item (a mortgage reports its
    home's ``id``), or None for an item written without one and for a person's own lines. The joint
    owner is the spouse on a joint bank or brokerage account.
    """

    account_name: str
    account_spec_id: str | None
    owner_name: str
    owner_spec_id: str | None
    joint_owner_name: str | None = None
    joint_owner_spec_id: str | None = None


@dataclass(frozen=True)
class BalanceSheet:
    """Household assets and liabilities at one moment.

    ``lines`` maps account labels to signed values (assets positive, liabilities negative);
    ``owners`` maps each label to its owner's ``unique_id``. When requested,
    ``position_details`` maps the same labels to their account and owner identities.
    """

    lines: dict[str, float]
    owners: dict[str, int]
    position_details: dict[str, PositionIdentity] | None = None
    #: The currency of every line, in a model with more than one currency (None: every line is in
    #: :attr:`currency`). ``lines`` stay in their own currencies; the totals below are in :attr:`currency`.
    currencies: dict[str, str] | None = None
    #: The currency of the totals (the model's reporting currency; unset, the default country's currency).
    currency: str = field(default_factory=_default_currency_code)
    #: Each line currency's rate to :attr:`currency` when the sheet was taken (with ``currencies``).
    rates: dict[str, float] | None = None

    def _value(self, label: str, value: float) -> float:
        currencies = self.currencies
        if currencies is None:
            return value
        return value * self.rates[currencies[label]]

    @property
    def net_worth(self) -> float:
        if self.currencies is None:
            return sum(self.lines.values())
        return sum(self._value(label, value) for label, value in self.lines.items())

    @property
    def assets(self) -> float:
        return sum(self._value(label, value) for label, value in self.lines.items() if value > 0)

    @property
    def liabilities(self) -> float:
        return -sum(self._value(label, value) for label, value in self.lines.items() if value < 0)

    def owner_total(self, owner_id: int) -> float:
        return sum(
            self._value(label, value) for label, value in self.lines.items() if self.owners.get(label) == owner_id
        )

    def by_currency(self) -> "dict[str, BalanceSheet]":
        """One sheet per currency, each with only that currency's lines (totals in that currency)."""
        if self.currencies is None:
            return {self.currency: self}
        out: dict[str, BalanceSheet] = {}
        for code in dict.fromkeys(self.currencies.values()):
            labels = [label for label in self.lines if self.currencies[label] == code]
            out[code] = BalanceSheet(
                lines={label: self.lines[label] for label in labels},
                owners={label: self.owners[label] for label in labels if label in self.owners},
                position_details=None
                if self.position_details is None
                else {label: self.position_details[label] for label in labels if label in self.position_details},
                currency=code,
            )
        return out


_SHEET_TYPES: tuple | None = None


def _sheet_types() -> tuple:
    """The agent classes the balance sheet reads (imported once: they import this module)."""
    global _SHEET_TYPES
    if _SHEET_TYPES is None:
        from .base_classes import FinancialAccount
        from .debt.base import Debt
        from .estate.trust import Trust, TrustType
        from .housing.home import Home
        from .insurance.annuity import Annuity
        from .insurance.life_insurance import LifeInsurance
        from .people.person import Person

        _SHEET_TYPES = (Person, FinancialAccount, Debt, Home, Annuity, Trust, TrustType, LifeInsurance)
    return _SHEET_TYPES


def balance_sheet_lines(agent: Any) -> list[tuple[str, float, Any]]:
    """``(label, signed value, owner)`` for each household balance-sheet line ``agent`` carries.

    Included: bank, brokerage, 401k, IRAs, HSAs, 529 plans, inherited IRAs, annuities (the accumulation
    balance, or a lump-sum contract's reserve, while active), revocable trusts, homes (unsold), whole-life cash
    value net of policy loans (active policies), cash held outside banks, a tax refund due in April;
    liabilities: mortgages, car/student loans, credit cards, unpaid-bills debt, a balance due in April.
    Excluded: donor-advised funds and irrevocable trusts (given away: not the household's), unvested
    stock, pensions, Social Security and annuities paying for life (income streams, not balances).
    """
    Person, FinancialAccount, Debt, Home, Annuity, Trust, TrustType, LifeInsurance = _sheet_types()

    if isinstance(agent, Person):
        from .people.payment_unit import tax_balance

        lines = [
            (cash_label(agent), agent.cash, agent),
            (debt_label(agent), -agent.debt, agent),
        ]
        # A filed return's balance due (a liability) or refund (an asset) until April.
        owed = tax_balance(agent, f"TaxDue:{agent.unique_id}")
        if owed:
            lines.append((f"TaxDue:{agent.unique_id}", -owed, agent))
        refund = tax_balance(agent, f"TaxRefund:{agent.unique_id}")
        if refund:
            lines.append((f"TaxRefund:{agent.unique_id}", refund, agent))
        # Other tax systems' balances (``TaxDue:<id>:<cc>`` liabilities, ``TaxRefund:<id>:<cc>`` assets).
        for label, amount in getattr(agent, "tax_balances", {}).items():
            if amount:
                lines.append((label, -amount if label.startswith("TaxDue:") else amount, agent))
        return lines
    if isinstance(agent, FinancialAccount):
        if not agent.IN_NET_WORTH:
            return []
        return [(account_label(agent), agent.balance, agent.person)]
    if isinstance(agent, Debt):
        return [(account_label(agent), -agent.principal, agent.person)]
    if isinstance(agent, Home):
        return [(account_label(agent), 0.0 if agent.sold else agent.home_value, agent.person)]
    if isinstance(agent, Annuity):
        value = agent.balance + agent.annuitized_reserve if agent.is_active else 0.0
        return [(account_label(agent), value, agent.person)]
    if isinstance(agent, Trust):
        if agent.trust_type != TrustType.REVOCABLE:
            return []
        return [(account_label(agent), agent.balance, agent.grantor)]
    if isinstance(agent, LifeInsurance):
        value = agent.cash_value - agent.outstanding_loan_balance if agent.is_active else 0.0
        return [(account_label(agent), value, agent.person)]
    return []


def _position_spec_id(agent: Any) -> str | None:
    """The spec ``id`` a balance-sheet line reports: the agent's own, or, for a home's mortgage
    (written inside its home in a spec), the home's."""
    explicit = getattr(agent, "spec_id", None)
    if explicit is not None:
        return explicit
    home = getattr(agent, "home", None)
    if home is not None and getattr(home, "mortgage", None) is agent:
        return getattr(home, "spec_id", None)
    return None


def household_balance_sheet(
    model: "LifeModel", *, include_positions: bool = False, by_currency: bool = False
) -> "BalanceSheet | dict[str, BalanceSheet]":
    """Every living person's assets and liabilities (see :func:`balance_sheet_lines`).

    A line counts only while its owner is a living person still in the model, so whatever a
    decedent leaves behind un-inherited drops out (and must be posted as leaving).
    ``include_positions`` adds identities captured at the same moment as the balances.

    In a model with more than one currency every line keeps its own currency (``currencies``), and the
    sheet's totals are in the reporting currency at this month's rates. ``by_currency=True`` returns
    :meth:`BalanceSheet.by_currency` instead: ``{currency: sheet of that currency's lines}``.
    """
    person_type = _sheet_types()[0]
    living = {agent.unique_id for agent in model.agents if isinstance(agent, person_type) and not agent.is_deceased}
    lines: dict[str, float] = {}
    owners: dict[str, int] = {}
    details: dict[str, PositionIdentity] | None = {} if include_positions else None
    reporting = model.reporting_currency
    currencies: dict[str, str] | None = {} if model.multi_currency else None
    for agent in model.agents:
        for label, value, owner in balance_sheet_lines(agent):
            owner_id = getattr(owner, "unique_id", None)
            if owner_id not in living:
                continue
            lines[label] = lines.get(label, 0.0) + value
            owners[label] = owner_id
            if currencies is not None:
                currencies[label] = model.ledger.label_currency(label) or getattr(agent, "currency", None) or reporting
            if details is not None:
                joint = None if agent is owner else getattr(agent, "joint_owner", None)
                details[label] = PositionIdentity(
                    account_name=label.partition(":")[0] if agent is owner else describe_account(agent),
                    account_spec_id=None if agent is owner else _position_spec_id(agent),
                    owner_name=owner.name,
                    owner_spec_id=getattr(owner, "spec_id", None),
                    joint_owner_name=None if joint is None else joint.name,
                    joint_owner_spec_id=None if joint is None else getattr(joint, "spec_id", None),
                )
    rates = None
    if currencies is not None:
        fx = model.fx
        rates = {code: fx.rate(code, reporting) for code in dict.fromkeys(currencies.values())}
    sheet = BalanceSheet(
        lines=lines, owners=owners, position_details=details, currencies=currencies, currency=reporting, rates=rates
    )
    return sheet.by_currency() if by_currency else sheet


def foreign_marks(model: "LifeModel", sheet: "BalanceSheet | None" = None) -> "dict[str, tuple]":
    """The balance-sheet lines held in another currency than the reporting one, marked now for next month's
    :meth:`CashFlowLedger.post_revaluation`: ``label -> (currency, value, year, month, owner id)``."""
    if sheet is None or sheet.currencies is None:
        sheet = household_balance_sheet(model)
    reporting = model.reporting_currency
    when = (model.year, model.month)
    return {
        label: (code, sheet.lines[label], *when, sheet.owners.get(label))
        for label, code in (sheet.currencies or {}).items()
        if code != reporting and sheet.lines[label] != 0
    }


def owned_lines(model: "LifeModel", owner: Any) -> list[tuple[str, float, Any]]:
    """The balance-sheet lines ``owner`` holds right now (alive or not)."""
    return [
        (label, value, agent)
        for agent in model.agents
        for label, value, line_owner in balance_sheet_lines(agent)
        if line_owner is owner and value != 0
    ]
