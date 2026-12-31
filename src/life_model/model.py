# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import functools
import hashlib
import random
from collections.abc import Callable, Mapping
from datetime import datetime
from enum import Enum
from math import e as const_e
from operator import attrgetter
from typing import TYPE_CHECKING, Any, ClassVar

import mesa
import pandas as pd
from pandas.io.formats.style import Styler

from .config.config_set import ConfigSet
from .config.financial_config import FinancialConfig
from .config.models import CostLevels, MissingCostLevelsError
from .countries import default_country as registry_default_country
from .countries import get_country
from .currency import format_money, get_currency
from .frame_columns import StatList
from .ledger import LEDGER_COLUMNS, CashFlowLedger
from .people.country_profile import accepts_aliases
from .registry import ModelRegistries

if TYPE_CHECKING:
    from .config.models import BaseFinancialConfigModel
    from .fx import FxService
    from .results import RunResult


def compound_interest(principal: float, rate: float, num_times_applied: int = 1, elapsed_time_periods: int = 1):
    return principal * pow(1 + ((rate / 100) / num_times_applied), num_times_applied * elapsed_time_periods) - principal


def continous_interest(principal: float, rate: float, elapsed_time_periods: int = 1):
    return principal * pow(const_e, (rate / 100) * elapsed_time_periods) - principal


#: The format of a :class:`MoneyStat` column: :func:`~life_model.currency.format_money` (whole units). The
#: model's styled tables show it in the model's reporting currency.
FMT_MONEY = format_money


def round_money(amount: float) -> float:
    """Round a monetary amount to whole cents to avoid float residue accumulating in balances."""
    return round(amount, 2)


def snap_money(amount: float) -> float:
    """``amount`` with floating-point residue removed: a value within a millionth of a cent of a whole
    cent becomes that cent (``99999.99999999999`` -> ``100000.0``); any other value is returned
    unchanged. Twelve monthly twelfths of a salary then add back to the salary."""
    cents = round(amount, 2)
    return cents if abs(amount - cents) < 1e-8 else amount


def parse_year_month(text: str) -> tuple[int, int]:
    """``"YYYY-MM"`` (or ``"YYYY-MM-DD"``, whose day is ignored: events fire in their month) as
    ``(year, month)``."""
    parts = str(text).split("-")
    try:
        year, month = int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        raise ValueError(f"Expected a 'YYYY-MM' date, got {text!r}") from None
    if not 1 <= month <= 12:
        raise ValueError(f"Month must be 1-12 in {text!r}")
    return year, month


def month_index(year: int, month: int) -> int:
    """An absolute month number (``year * 12 + month - 1``): differences are months apart."""
    return year * 12 + month - 1


class Stat:
    def __init__(
        self,
        name: str,
        title: str | None = None,
        fmt: str | Callable[[float], str] | None = None,
        aggregator: Callable | None = None,
        *,
        description: str = "",
        default=0,
        flow: bool = False,
        country: str | None = None,
    ):
        """Stat

        Args:
            name (str): Name of stat.
            title (str, optional): Title of stat.
            fmt (str | Callable, optional): Format string (or formatter callable) for printing.
            aggregator (Callable, optional): Function to aggregate stat values. Default is sum().
            description (str, optional): What the stat measures (rendered into docs/outputs.md).
            default (optional): Model-level value when no agent owns the stat (an aggregator such as
                ``max`` has no value for an empty sequence).
            flow (bool, optional): A flow over the year (income, taxes, spending) rather than a balance
                read at year end. Flow stats accumulate month by month and are reset to 0 after each
                year's row is collected (keyword-only).
            country (str, optional): The country whose column this is (``"US"`` for the U.S. columns),
                None for a neutral column (keyword-only; see :mod:`life_model.frame_columns`).
        """
        self.name = name
        self.title = title or name
        self.fmt = fmt
        self.aggregator = aggregator or sum
        self.description = description
        self.default = default
        self.flow = flow
        self.country = country

    def model_reporter(self, model: "LifeModel"):
        """Aggregate the stat over the agents whose class declares it in ``STATS_OWNED``.

        Only owners are counted, so a stat can never be double counted by an agent type that
        merely inherited a zero, and a write to an undeclared agent cannot leak into the total. A flow
        stat also counts what agents removed earlier in the year (a decedent, a closed account)
        accumulated before they left.
        """
        values = [getattr(agent, self.name) for agent in model.agents if self.name in agent.STATS_OWNED]
        departed = getattr(model, "_departed_flows", {}).get(self.name) if self.flow else None
        if departed:
            values.append(departed)
        if not values:
            return self.default
        return self.aggregator(values)


class MoneyStat(Stat):
    def __init__(
        self,
        name: str,
        title: str | None = None,
        description: str = "",
        *,
        flow: bool = False,
        country: str | None = None,
    ):
        super().__init__(name, title, FMT_MONEY, description=description, flow=flow, country=country)

    def model_reporter(self, model: "LifeModel"):
        """The stat's sum, as :meth:`Stat.model_reporter`; in a model that holds more than one currency, each owner's
        value is first converted from its currency (:meth:`LifeModel.stat_currency`) into the reporting currency: a flow
        at the year's average rate, a balance at the current month's rate. A one-currency model adds
        the raw values."""
        if not model.multi_currency:
            return super().model_reporter(model)
        name, reporting = self.name, model.reporting_currency
        fx, year, month = model.fx, model.year, model.month
        rates: dict[str, float] = {}
        values = []
        for agent in model.agents:
            if name not in agent.STATS_OWNED:
                continue
            value = getattr(agent, name)
            currency = model.stat_currency(agent)
            if currency != reporting and value:
                rate = rates.get(currency)
                if rate is None:
                    rate = rates[currency] = (
                        fx.annual_average(currency, reporting, year)
                        if self.flow
                        else fx.rate(currency, reporting, year, month)
                    )
                value = value * rate
            values.append(value)
        departed = model._departed_flows.get(name) if self.flow else None
        if departed:
            values.append(departed)
        if not values:
            return self.default
        return self.aggregator(values)


class EventKind(str, Enum):
    """What an :class:`Event` records. Detail kinds (:attr:`is_detail`) are the year-by-year mechanics
    (every RMD, forced sale, solver withdrawal, penalty and shortfall); they are kept on the log and in
    ``RunResult.events``/``explain`` but left out of the event log's notebook table, which shows the
    life story."""

    NOTE = "note"  #: Free-text event (what ``Event(message)`` creates).
    LIFE_EVENT_FIRED = "life_event_fired"
    RETIRED = "retired"
    RETIREMENT_AGE = "retirement_age"
    MARRIED = "married"
    DIED = "died"
    HOME_BOUGHT = "home_bought"
    HOME_SOLD = "home_sold"
    POLICY_LAPSED = "policy_lapsed"
    ANNUITIZED = "annuitized"
    INHERITANCE = "inheritance"
    FORCED_SALE = "forced_sale"
    PRETAX_WITHDRAWAL = "pretax_withdrawal"
    WITHDRAWAL = "withdrawal"
    RMD = "rmd"
    PENALTY = "penalty"
    SHORTFALL_DEBT = "shortfall_debt"
    REFINANCED = "refinanced"
    MORTGAGE_RENEWED = "mortgage_renewed"
    MORTGAGE_PAID_AT_MATURITY = "mortgage_paid_at_maturity"
    MORTGAGE_PREPAYMENT = "mortgage_prepayment"
    CASH_RESERVED = "cash_reserved"
    CLOSING_SHORTFALL = "closing_shortfall"
    # A move between countries, in the order Person.move posts them.
    MOVED_COUNTRY = "moved_country"
    EMIGRATED = "emigrated"
    IMMIGRATED = "immigrated"
    CONTRIBUTION_STOPPED = "contribution_stopped"
    HEALTH_SYSTEM_SWITCHED = "health_system_switched"
    MORTALITY_TABLE_SWITCHED = "mortality_table_switched"
    SPENDING_CONVERTED = "spending_converted"
    SPENDING_REPLACED = "spending_replaced"
    SPENDING_INHERITED = "spending_inherited"
    JOB_ENDED_BY_MOVE = "job_ended_by_move"
    JOB_KEPT_REMOTE = "job_kept_remote"
    ACCOUNT_CONVERTED = "account_converted"

    @property
    def is_detail(self) -> bool:
        return self in _DETAIL_KINDS


#: One-line meaning of every :class:`EventKind` (rendered into docs/outputs.md).
EVENT_KIND_DOCS: dict[str, str] = {
    "note": "Free-text event (what Event(message) creates); the engine's untyped messages.",
    "life_event_fired": "A scheduled LifeEvent fired (details: stage, and scheduled_day when the event has a day; "
    "the record also has name, scheduled_year and scheduled_month).",
    "retired": "A job ended (retirement, a layoff, death).",
    "retirement_age": "A person reached the federal retirement age (59.5).",
    "married": "Two people married (details: spouse).",
    "died": "A person died.",
    "home_bought": "A home was bought (amount: price; cause: the purchase).",
    "home_sold": "A home was sold (amount: price; details: net_proceeds, taxable_gain).",
    "policy_lapsed": "A life insurance policy lapsed (cause: non-payment, or a loan above the cash value).",
    "annuitized": "An annuity converted to income payments (amount: the value converted; details: monthly_payout).",
    "inheritance": "Assets passed at a death (estate, designated account, trust payout, inherited IRA done).",
    "forced_sale": "Detail: the payment waterfall sold brokerage holdings (amount, account, cause; details: surplus "
    "when the sale had to leave cash in the bank, as for pretax_withdrawal).",
    "pretax_withdrawal": "Detail: the waterfall withdrew pre-tax money (amount; details: target = the solver's size, "
    "and surplus when the draw had to leave cash in the bank: any smaller draw would have raised the tax by more than "
    "it saved, as when crossing the income threshold of a credit lost below it).",
    "withdrawal": "Detail: the waterfall drew Roth money.",
    "rmd": "Detail: a required minimum distribution (amount, account).",
    "penalty": "Detail: an additional tax settled with the year's return (amount; cause: its source).",
    "shortfall_debt": "Detail: bills the household could not pay, carried as debt (amount, cause).",
    "refinanced": "A loan was refinanced (amount: the new principal; cause: the refinance).",
    "mortgage_renewed": "A mortgage's outstanding principal was repriced (amount: unchanged principal; details: date, "
    "rate_pct, rate_compounding, amortization_months, monthly_payment).",
    "mortgage_paid_at_maturity": "A mortgage was paid off (amount: principal plus final interest; "
    "details: date, principal, interest_due, cash_floor, shortfall_debt, bridge_draw when a bridge is supplied).",
    "mortgage_prepayment": "Month-end cash was applied to mortgage principal (amount: principal paid; "
    "details: date, cash_before, cash_floor, tax_holdback, cash_fraction, requested, limit_remaining when capped).",
    "cash_reserved": "Bank cash was earmarked until a release date (amount: cash earmarked, which is less than "
    "requested when the funding bank's cash after the year's unpaid tax falls short; details: date, requested, "
    "available, tax_holdback, release_on).",
    "closing_shortfall": "A cash-funded closing lacked the bank cash its terms require, so the purchase closed on the "
    "required down payment through the payment waterfall (amount: the bank cash missing; details: required, "
    "available).",
    "moved_country": "A person moved to another country (details: from_country, to_country, residence); the move's "
    "steps follow as the typed events below, in this order.",
    "emigrated": "The old country's tax system ran its departure rules (on_emigrate; details: country).",
    "immigrated": "The new country's tax system ran its arrival rules (on_immigrate; details: country).",
    "contribution_stopped": "A move made the owner ineligible for an account kind, so its planned contribution was "
    "closed (account; cause: the eligibility rule's reason; details: account_kind).",
    "health_system_switched": "The person's public health system became the new country's (details: from_country, "
    "to_country).",
    "mortality_table_switched": "The person's mortality table became the new country's (details: from_country, "
    "to_country, table: None for a country without one).",
    "spending_converted": "The spending budget was converted into the new country's currency at the month's rate and "
    "grows with that currency's inflation (amount: the new base; details: from_currency, to_currency, rate, "
    "old_base).",
    "spending_replaced": "The move's new_spending replaced the spending budget (base, growth, lines and schedule), in "
    "the new country's currency (amount: the new base; details: from_currency, to_currency, rate, old_base).",
    "spending_inherited": "At a death, the deceased's spending.survivor_pct share of their living budget joined the "
    "surviving spouse's (person: the survivor; amount: the base added a year, in the survivor's spending currency; "
    "details: survivor_pct, from_base, survivor_base_before, lines: the categorized amounts added by name, and "
    "from_currency, to_currency, rate when the budgets' currencies differ).",
    "job_ended_by_move": "A job in the old country ended because its owner moved to a country it is not remote_from "
    "(cause: the company; details: country).",
    "job_kept_remote": "A job in the old country continues after the move because it is remote_from the new country; "
    "its pay is converted into the payee's bank currency (cause: the company; details: country).",
    "account_converted": "An account became another kind of its country at the age its rules force it to (an RRSP "
    "becoming a RRIF; account; details: from_kind, to_kind).",
}

_DETAIL_KINDS = frozenset(
    {
        EventKind.FORCED_SALE,
        EventKind.PRETAX_WITHDRAWAL,
        EventKind.WITHDRAWAL,
        EventKind.RMD,
        EventKind.PENALTY,
        EventKind.SHORTFALL_DEBT,
    }
)


class Event:
    def __init__(
        self,
        kind: "EventKind | str | None" = None,
        year: int | None = None,
        person=None,
        amount: float | None = None,
        account=None,
        cause: str | None = None,
        message: str | None = None,
        **details,
    ):
        """Event

        ``Event("free text")`` (a plain string first argument) is a :attr:`EventKind.NOTE` with that
        message. A typed event passes an :class:`EventKind` first, plus
        what it is about; its message is generated when not given.

        Args:
            kind (EventKind | str): The event's kind, or a free-text message (a ``NOTE``).
            year (int, optional): Year; stamped by :meth:`EventLog.add` when None.
            person (Person | str, optional): Who it is about (stored as name and agent id).
            amount (float, optional): Dollar amount involved.
            account (agent | str, optional): Account involved (stored as its ledger label and name).
            cause (str, optional): Why it happened.
            message (str, optional): Display text (generated from the fields when None).
            **details: Extra kind-specific fields (e.g. ``target`` on a pre-tax withdrawal).
        """
        if isinstance(kind, EventKind):
            self.kind = kind
        elif kind is None:
            self.kind = EventKind.NOTE
        else:
            # Event("free text"): a note.
            self.kind = EventKind.NOTE
            message = kind if message is None else message
        self.year = year
        #: Month (1-12) it was logged in (stamped by :meth:`EventLog.add`).
        self.month: int | None = None
        self.person_name: str | None = getattr(person, "name", person)
        self.person_id: int | None = getattr(person, "unique_id", None)
        #: The currency of :attr:`amount` in the generated message (the person's model's reporting currency).
        self._currency: str | None = getattr(getattr(person, "model", None), "reporting_currency", None)
        self.amount = amount
        from .ledger import account_label, describe_account

        self.account: str | None = account_label(account)
        self.account_name: str | None = (
            None if account is None else account if isinstance(account, str) else describe_account(account)
        )
        self.cause = cause
        self.details = details
        self.message = message if message is not None else self._auto_message()

    def _auto_message(self) -> str:
        who = self.person_name or "Someone"
        amount = format_money(self.amount, self._currency) if self.amount is not None else ""
        account = self.account_name or "an account"
        because = f" to {self.cause}" if self.cause else ""
        target = self.details.get("target")
        if self.kind == EventKind.FORCED_SALE:
            return f"{who} sold {amount} of {account}{because}"
        if self.kind == EventKind.PRETAX_WITHDRAWAL:
            sized = f" (solver target {format_money(target, self._currency)})" if target is not None else ""
            return f"{who} withdrew {amount} pre-tax from {account}{sized}{because}"
        if self.kind == EventKind.WITHDRAWAL:
            return f"{who} withdrew {amount} from {account}{because}"
        if self.kind == EventKind.RMD:
            return f"{who} took a {amount} required minimum distribution from {account}"
        if self.kind == EventKind.PENALTY:
            return f"{who} owes {amount} of additional tax ({self.cause})"
        if self.kind == EventKind.SHORTFALL_DEBT:
            return f"{who} carried {amount} of unpaid bills as debt ({self.cause})"
        parts = [self.kind.value.replace("_", " "), who]
        if amount:
            parts.append(amount)
        if self.cause:
            parts.append(f"({self.cause})")
        return " ".join(parts)

    @property
    def is_detail(self) -> bool:
        """Whether this is a detail event (hidden from :meth:`EventLog._repr_html_`)."""
        return self.kind.is_detail

    def to_dict(self) -> dict:
        """The event as a flat dict (``details`` are serialized as a JSON string)."""
        import json

        return {
            "year": self.year,
            "month": self.month,
            "kind": self.kind.value,
            "person": self.person_name,
            "person_id": self.person_id,
            "amount": self.amount,
            "account": self.account,
            "account_name": self.account_name,
            "cause": self.cause,
            "message": self.message,
            "details": json.dumps(self.details, default=str) if self.details else None,
        }

    def _repr_html_(self):
        return f"<tr><td>{self.year}</td><td>{self.message}</td></tr>\n"


#: Columns of :meth:`EventLog.to_frame` (and ``RunResult.events``).
EVENT_COLUMNS = (
    "year",
    "month",
    "kind",
    "person",
    "person_id",
    "amount",
    "account",
    "account_name",
    "cause",
    "message",
    "details",
)


class EventLog:
    def __init__(self, model: "LifeModel"):
        """Event Log

        Args:
            model (LifeModel): LifeModel.
        """
        self.model = model
        self.list = []

    def _repr_html_(self):
        # The life story: detail events (RMDs, forced sales, ...) are omitted. Use :meth:`to_frame`
        # for everything.
        table = "<table>"
        table += "<tr><th>Year:</th><th>Event:</th></tr>\n"
        table += "".join(x._repr_html_() for x in self.list if not x.is_detail)
        table += "</table>"
        return table

    def add(self, event: Event):
        if event.year is None or event.kind == EventKind.NOTE:
            # Stamped with the year it was logged (a free-text note always is).
            event.year = self.model.year
        if event.month is None and event.year == self.model.year:
            event.month = self.model.month
        self.list.append(event)

    def of_kind(self, *kinds: "EventKind | str") -> list[Event]:
        """The logged events of the given kinds."""
        wanted = {EventKind(k) for k in kinds}
        return [event for event in self.list if event.kind in wanted]

    def for_year(self, year: int) -> list[Event]:
        return [event for event in self.list if event.year == year]

    def to_frame(self) -> "pd.DataFrame":
        """Every logged event (detail kinds included), one row each (columns: :data:`EVENT_COLUMNS`)."""
        return pd.DataFrame([event.to_dict() for event in self.list], columns=list(EVENT_COLUMNS))


def _optional_attribute(name: str) -> Callable:
    """Agent reporter returning ``agent.<name>``, or None for agents without it.

    Agents carry only the stats they own (``STATS_OWNED``). Mesa's string attribute reporters
    return None for a missing attribute in 3.3 but raise from 3.5, so an explicit default keeps
    per-agent collection working across the supported versions.
    """

    def reporter(agent):
        return getattr(agent, name, None)

    return reporter


def _pre_post_attribute(name: str) -> Callable:
    """Agent reporter returning the value ``agent.<name>`` had before this year's ``post_step``
    escalators ran (see ``LifeModel.add_agent_stat(..., pre_post=True)``), else None."""

    def reporter(agent):
        values = getattr(agent, "pre_post_values", None)
        if values is not None and name in values:
            return values[name]
        return None

    return reporter


def agent_name(agent) -> str | None:
    """The agent's own name for the agent frame's ``Name`` column: a person's or child's name, a
    home's, a job's or account's company, a fund's or card's name; None when it has none."""
    for attr in ("name", "company", "fund_name", "card_name", "charity_name", "school_name"):
        value = getattr(agent, attr, None)
        if isinstance(value, str):
            return value
    return None


def agent_owner_name(agent) -> str | None:
    """The name of the person an agent belongs to (``Owner`` column); a person's own name."""
    for attr in ("person", "owner", "grantor"):
        owner = getattr(agent, attr, None)
        name = getattr(owner, "name", None)
        if isinstance(name, str):
            return name
    if type(agent).__name__ == "Person":
        return agent.name
    return None


class LifeModelDataCollector(mesa.DataCollector):
    """DataCollector with a public way to add an agent-level reporter after construction.

    Mesa exposes this only through the private ``_new_agent_reporter`` (the method its own
    constructor uses); keeping the call here confines the dependency to one place, covered by
    ``test_collect_data``.
    """

    def add_agent_reporter(self, name: str, reporter) -> None:
        """Collect ``reporter`` (an attribute name or a callable on the agent) as column ``name``."""
        self._new_agent_reporter(name, reporter)

    def collect(self, model):
        """Collect a row, numbering agent records by collection (1, 2, ...) rather than Mesa's
        ``model.time``, which counts months: the agent frame's ``Step`` is the n-th collected row."""
        self._collections = getattr(self, "_collections", 0) + 1
        super().collect(model)
        for records in (self._agent_records, self._agenttype_records):
            if model.time in records and model.time != self._collections:
                records[self._collections] = records.pop(model.time)

    def _record_agents(self, model):
        number = self._collections
        return ((number, *record[1:]) for record in super()._record_agents(model))


class LifeModel(mesa.Model):
    #: The core model-frame columns that are ``get_yearly_stat_df``'s defaults (neutral; a country's own columns
    #: are its pack's ``Country.frame_columns``, see :mod:`life_model.frame_columns`).
    CORE_STATS: ClassVar[list[Stat]] = [
        MoneyStat(
            "stat_gross_income", "Income", "Gross income made in the year (salary, bonus, RSU vests).", flow=True
        ),
        MoneyStat(
            "stat_bank_balance",
            "Bank Balance",
            "Bank account balances at year end, after December's bills and the taxes.",
        ),
        MoneyStat("stat_brokerage_balance", "Brokerage Balance", "Taxable brokerage balances at year end."),
        MoneyStat("stat_debt", "Debt", "Unpaid-bills debt plus outstanding loan and mortgage balances."),
        MoneyStat(
            "stat_money_spent", "Spending", "Living expenses plus one-time expenses charged in the year.", flow=True
        ),
        MoneyStat("stat_required_min_distrib", "RMDs", "Required minimum distributions taken in the year.", flow=True),
        MoneyStat(
            "stat_housing_costs", "Housing", "Mortgage payments, home expenses and rent paid in the year.", flow=True
        ),
        MoneyStat(
            "stat_interest_paid", "Interest Paid", "Interest charged on mortgages, loans and carried debt.", flow=True
        ),
        MoneyStat(
            "stat_charitable_donations",
            "Charity",
            "Charitable donations (direct and DAF grants) in the year.",
            flow=True,
        ),
    ]

    #: The other core model-frame columns.
    CORE_EXTRA_STATS: ClassVar[list[Stat]] = [
        MoneyStat("stat_premium_payments", "Life Ins Premiums", "Life insurance premiums paid in the year.", flow=True),
        MoneyStat("stat_cash_value", "Life Ins Cash Value", "Whole-life cash value."),
        MoneyStat("stat_death_benefit_paid", "Death Benefits", "Life insurance death benefits paid out.", flow=True),
        MoneyStat("stat_medical_costs", "Medical Costs", "Healthcare, Medicare and long-term-care costs.", flow=True),
        MoneyStat(
            "stat_dependent_costs", "Dependent Costs", "Child and dependent costs charged in the year.", flow=True
        ),
        MoneyStat("stat_pension_income", "Pension Income", "Defined-benefit pension income received.", flow=True),
        MoneyStat("stat_capital_gains", "Capital Gains", "Net capital gains realized (after loss netting).", flow=True),
        MoneyStat("stat_stock_vested", "Stock Vested", "Value of stock compensation vesting in the year.", flow=True),
        MoneyStat("stat_stock_unvested", "Stock Unvested", "Value of unvested stock grants at year end."),
        MoneyStat(
            "stat_net_worth",
            "Net Worth",
            "Assets minus liabilities at year end (the household balance sheet the conservation check uses).",
        ),
        MoneyStat(
            "stat_fixed_income_balance",
            "Fixed Income Balance",
            "CDs, Treasuries, I bonds and bond funds (fixed-income holdings) at year end.",
        ),
        MoneyStat(
            "stat_cash_reserve_balance",
            "Cash Reserve Balance",
            "Earmarked cash held until its release date (counted in net worth, not in Bank Balance).",
        ),
        MoneyStat(
            "stat_annuity_balance",
            "Annuity Balance",
            "Annuity accumulation balances, plus the reserves of annuities paid over a fixed time (one paying for life has none).",
        ),
        MoneyStat("stat_daf_balance", "DAF Balance", "Donor-advised fund balances (not counted in net worth)."),
        MoneyStat("stat_trust_balance", "Trust Balance", "Trust balances (only revocable trusts count in net worth)."),
        MoneyStat("stat_home_value", "Home Value", "Market value of homes owned at year end."),
        MoneyStat("stat_home_equity", "Home Equity", "Home value minus the mortgage balance."),
        MoneyStat("stat_mortgage_principal", "Mortgage Principal", "Mortgage balances at year end."),
        MoneyStat(
            "stat_forced_sales",
            "Forced Sales",
            "Brokerage holdings the payment waterfall sold to pay bills and taxes.",
            flow=True,
        ),
    ]

    #: The default columns: :attr:`CORE_STATS` with the countries' columns in their places. On the class, every
    #: registered country's (what the data collector collects); on a model, those of the countries it involves
    #: (:class:`~life_model.frame_columns.StatList`).
    STATS = StatList(extra=False)
    #: :attr:`CORE_EXTRA_STATS` with the countries' columns in their places, like :attr:`STATS`.
    EXTRA_STATS = StatList(extra=True)

    #: The ordered stages one ``step()`` (one simulated **month**) runs over every agent:
    #:
    #: * ``pre_step``: the month starts — mortality, wages and benefits arrive, RMDs.
    #: * ``events``: scheduled life events fire (``LifeEvents`` is the only default participant),
    #:   after the month's income has arrived and before its bills are paid, so an event's expense,
    #:   purchase, marriage, state or salary change applies from *this* month.
    #: * ``step``: payroll true-up, account growth and interest, then the tax units pay the month's
    #:   bills through the household waterfall.
    #: * ``post_step``: end-of-month bookkeeping.
    #:
    #: Within a stage agents run by ``STEP_PRIORITY`` (ascending), then construction order. Every
    #: ``LifeModelAgent`` has a no-op method per stage, so a new stage only needs a default method on
    #: the base class.
    STAGES: ClassVar[tuple[str, ...]] = ("pre_step", "events", "step", "post_step")
    #: Stages run once per simulated year, before the first month's ``pre_step`` (January, or the
    #: start month of a part-year first year): per-year setup such as the year's RMD amount.
    YEAR_START_STAGES: ClassVar[tuple[str, ...]] = ("on_year_start",)
    #: Stages run once per simulated year, after December's ``post_step``: tax settlement,
    #: escalators, contribution-limit resets. Data is collected after them.
    YEAR_END_STAGES: ClassVar[tuple[str, ...]] = ("on_year_end",)

    def __init__(
        self,
        end_year: int | None = None,
        start_year: int | None = None,
        seed: int | None = None,
        config: FinancialConfig | None = None,
        scenario: str | None = None,
        *,
        collect_data: bool = True,
        start: str | None = None,
        start_month: int | None = None,
        collect: str = "year",
        checks: str = "off",
        collect_positions: bool = False,
        reporting_currency: str | None = None,
        default_country: str | None = None,
    ):
        """LifeModel Helper Class

        The model steps one calendar **month** at a time (``step()``); a simulated year is a reporting
        cadence (``step_year()``, data collected at each year end). ``end_year`` is the last
        simulated December.

        Args:
            end_year (int, optional): Last simulated year (its December is the last month). Defaults
                to ``start_year + 50``.
            start_year (int, optional): First simulated year. Defaults to the current year.
            seed (int, optional): Random seed. Defaults to None.
            config (FinancialConfig, optional): Per-model financial configuration.
                Defaults to a fresh copy of the packaged defaults so that separate
                models can run different scenarios in the same process.
            scenario (str, optional): Name of a packaged scenario to apply. Defaults to None.
            collect_data (bool, optional): When False, skip DataCollector construction and
                per-year collection entirely (``self.datacollector`` is ``None``). Simulation
                behavior is unchanged; only the yearly stat frames are unavailable, so the
                reporting helpers (``get_yearly_stat_df``, ``add_agent_stat``) cannot be used.
                Intended for code that simulates many lifetimes and never reads the collected
                frames. Defaults to True (keyword-only).
            start (str, optional): First simulated month as ``"YYYY-MM"`` (keyword-only); sets
                ``start_year`` and ``start_month``. A model started in October simulates three months
                of its first year.
            start_month (int, optional): First simulated month (1-12) of ``start_year``
                (keyword-only). Defaults to January.
            collect (str, optional): ``"year"`` (default) collects one row per simulated year;
                ``"month"`` also collects a row per month (see :meth:`monthly_frame`). Keyword-only.
            collect_positions (bool, optional): Capture the identity of each month-end
                balance-sheet line for ``RunResult.monthly_positions``. Defaults to False and
                works independently of aggregate stats collection. Keyword-only.
            checks (str, optional): Run the invariant checker (:mod:`life_model.invariants`) at the
                end of every simulated year: ``"strict"`` raises ``InvariantError`` on a violation,
                ``"warn"`` emits ``InvariantWarning``, ``"off"`` (default) skips it. Violations are
                kept on ``invariant_violations``. Keyword-only.
            reporting_currency (str, optional): ISO 4217 code of the currency the model reports in
                (``"USD"``). Defaults to the default country's currency. An unknown code raises
                :class:`~life_model.currency.UnknownCurrencyError`. Keyword-only.
            default_country (str, optional): ISO 3166-1 alpha-2 code of the model's default country: the country of
                a residence given without one, and of the reporting currency when none is given. Defaults to the
                registry's (:func:`~life_model.countries.default_country`). An unknown code raises
                :class:`~life_model.countries.UnknownCountryError`. Keyword-only.
        """
        # Mesa 3.5 deprecates ``seed=`` in favor of ``rng=``; both seed ``self.random`` identically.
        super().__init__(rng=seed)
        #: The seed this model was built with (None when unseeded; see ``RunResult.seed``).
        self.initial_seed = seed
        # Child generators by series name (see ``rng_for``), created on first use.
        self._child_rngs: dict[str, random.Random] = {}
        if start is not None:
            start_year_from, start_month_from = parse_year_month(start)
            if start_year is not None and start_year != start_year_from:
                raise ValueError(f"start={start!r} conflicts with start_year={start_year}")
            if start_month is not None and start_month != start_month_from:
                raise ValueError(f"start={start!r} conflicts with start_month={start_month}")
            start_year, start_month = start_year_from, start_month_from
        if start_year is None:
            start_year = datetime.now().astimezone().year
        if start_month is None:
            start_month = 1
        if not 1 <= int(start_month) <= 12:
            raise ValueError(f"start_month must be 1-12, got {start_month}")
        if collect not in ("year", "month"):
            raise ValueError(f"collect must be 'year' or 'month', got {collect!r}")

        # Resolve per-model financial configuration.
        if config is None:
            config = FinancialConfig(scenario=scenario)
        elif scenario is not None:
            from .config.scenarios import get_scenario

            config.apply_scenario(scenario, get_scenario(scenario))
        #: The model's :class:`~life_model.config.financial_config.FinancialConfig`: the neutral base
        #: (:attr:`base_config`), the scenario's country configs, and the tree of the country whose config model extends
        #: the base (loaded when read). Replacing it replaces :attr:`config_set`.
        self.financial_config: FinancialConfig = config
        self._config_set: ConfigSet | None = None  # built on first use (see ``config_set``)

        # Initialize registries
        self.registries = ModelRegistries()
        if end_year is None:
            end_year = start_year + 50
        self.start_year = start_year
        self.end_year = end_year
        #: First simulated month (1-12) of ``start_year``.
        self.start_month = int(start_month)
        #: For a run that goes on with a year already under way (:meth:`resume_year`): the first month of the start year whose
        #: figures it is given, January (1) for a whole year. None: the start year begins with the run.
        self.year_known_from: int | None = None
        #: The calendar year being (or about to be) simulated.
        self.year = start_year
        #: The calendar month (1-12) being (or about to be) simulated.
        self.month = self.start_month
        #: Months simulated so far (0-based index of the current month since the start).
        self.period = 0
        #: ``"year"`` or ``"month"`` (see the ``collect`` argument).
        self.collect = collect
        self.collect_positions = collect_positions
        #: The model's default country: the country of a residence given without one, and of the default reporting
        #: currency.
        self.default_country: str = get_country(
            registry_default_country() if default_country is None else default_country
        ).code
        tree = ConfigSet.tree_country()
        if tree is not None and tree.code == self.default_country:
            # The default country's residents read its tree from the first agent on: load it now, so the neutral
            # sections (``base_config``) are the tree's own objects throughout. Any other model loads it only if
            # something reads it.
            config.model  # noqa: B018
        if reporting_currency is None:
            reporting_currency = get_country(self.default_country).currency.code
        #: ISO 4217 code of the currency the model reports in (the default country's unless set).
        self.reporting_currency: str = get_currency(reporting_currency).code
        #: The currencies the model holds money in, in first-use order (the reporting currency first). Agents
        #: add theirs at construction (:func:`~life_model.situs.assign_situs`).
        self.currencies: dict[str, None] = {self.reporting_currency: None}
        #: True once the model holds a currency besides the reporting one: the ledger then posts FX legs and
        #: revaluation, and outputs gain their ``currency`` fields (the output-shape rule).
        self.multi_currency = False
        #: The countries the model involves (residences, citizenships, agents' jurisdictions), in first-use order.
        self.countries: dict[str, None] = {}
        #: True once the model involves more than one country: with :attr:`multi_currency`, the model frame then
        #: gains the neutral columns (:mod:`life_model.frame_columns`).
        self.multi_country = False
        # What the neutral frame columns are figured from, captured at each year end (see frame_columns).
        self.neutral_marks: dict = {}
        # Payroll contributions withheld for systems that do not settle them on the return, by year, in the
        # reporting currency (the neutral "Payroll Contributions" column).
        self.payroll_withheld: dict[int, float] = {}
        #: Benefits the tax systems pay through their returns, by the ``(year, month)`` they are paid in: ``(system,
        #: ScheduledPayment, recipient)`` (:meth:`schedule_benefit`; paid with the recipient's month's bills).
        self.scheduled_benefits: dict[tuple[int, int], list] = {}
        self.event_log = EventLog(self)
        #: Every settled return, keyed ``(system, year, unit_id)``, and ``(year, unit_id)`` for the system with the
        #: two-part keys; ``tax_returns[year]`` works when the year has one such return (see
        #: :class:`~life_model.tax_returns.TaxReturns`).
        from .tax_returns import TaxReturns

        self.tax_returns = TaxReturns()
        #: Append-only record of every money movement (see :mod:`life_model.ledger`).
        self.ledger = CashFlowLedger(self)
        #: Balance sheets around each simulated year and the ledger range posted during it, keyed by
        #: year (recorded when collecting data; read by :mod:`life_model.checks`).
        self.balance_sheets: dict = {}
        #: The same around each simulated month, keyed ``(year, month)``.
        self.month_balance_sheets: dict = {}
        self.simulated_years = []
        # Invariant checker: mode, the violations found, and per-year start snapshots.
        from .invariants import validate_mode

        self.checks = validate_mode(checks)
        self.invariant_violations: list = []
        self._invariant_snapshots: dict = {}
        self._stages = list(self.STAGES)
        self._year_opening = None
        self._year_ledger_start = 0
        #: Model-level rows collected each month when ``collect="month"`` (see :meth:`monthly_frame`).
        self._monthly_rows: list[dict] = []
        # This year's flow stats of agents removed during it (see LifeModelAgent.remove).
        self._departed_flows: dict[str, float] = {}
        #: The people who have died, in order: a death takes them out of :attr:`agents`.
        self.deceased_people: list = []
        # Attributes snapshotted before post_step (see add_agent_stat(..., pre_post=True)).
        self._pre_post_attrs: set[str] = {"base_salary", "base_spending"}
        self._closing_sheet = None
        # Foreign-currency balance-sheet lines at the last month end, revalued when the next month starts.
        self._fx_marks: dict = {}
        #: Agent ``unique_id`` -> its own currency, for one that has one.
        self.agent_currencies: dict[int, str] = {}
        #: Year -> agent ``unique_id`` -> :meth:`stat_currency` at the year end: the agent frame's ``Currency`` column.
        #: Only the years since the model holds more than one currency.
        self.row_currencies: dict[int, dict[int, str]] = {}
        #: The stage currently executing (one of ``STAGES``, ``YEAR_START_STAGES`` or
        #: ``YEAR_END_STAGES``), or None outside ``step()`` (model setup, between months). Agents
        #: record it at construction (``created_in_stage``).
        self.current_stage: str | None = None

        # The economy provides the year's rates (inflation, returns, wage growth) to every other
        # agent. It is created first and steps first so its rates are cached before any consumer
        # reads them.
        from .economy import EconomyModel

        self.economy = EconomyModel(self)
        self.datacollector: LifeModelDataCollector | None = None
        if collect_data:
            self.datacollector = LifeModelDataCollector(
                model_reporters={
                    "Year": "year",
                    **{x.title: lambda model, x=x: x.model_reporter(model) for x in type(self).STATS},
                    **{x.title: lambda model, x=x: x.model_reporter(model) for x in type(self).EXTRA_STATS},
                },
                agent_reporters={
                    "Name": agent_name,
                    "Type": lambda agent: type(agent).__name__,
                    "Owner": agent_owner_name,
                    **{x.title: _optional_attribute(x.name) for x in type(self).STATS},
                    **{x.title: _optional_attribute(x.name) for x in type(self).EXTRA_STATS},
                    # This year's salary and base spending, before the year-end escalators.
                    "Salary": _pre_post_attribute("base_salary"),
                    "Spending Base": _pre_post_attribute("base_spending"),
                },
                tables={"Ledger": list(LEDGER_COLUMNS)},
            )

    @classmethod
    def stat_names(cls) -> frozenset[str]:
        """Attribute names of every model-level stat (``STATS`` and ``EXTRA_STATS``)."""
        return frozenset(stat.name for stat in (*cls.STATS, *cls.EXTRA_STATS))

    @classmethod
    def get_stat_by_name(cls, stat_name: str) -> Stat | None:
        """Returns a stat by name.

        Args:
            stat_name (str): Name of stat.

        Returns:
            Optional[Stat]: Stat.
        """
        for stat in cls.STATS:
            if stat.name == stat_name:
                return stat
        for stat in cls.EXTRA_STATS:
            if stat.name == stat_name:
                return stat
        return None

    @classmethod
    def get_stat_by_title(cls, stat_title: str) -> Stat | None:
        """Returns a stat by title.

        Args:
            stat_title (str): Title of stat.

        Returns:
            Optional[Stat]: Stat.
        """
        for stat in cls.STATS:
            if stat.title == stat_title:
                return stat
        for stat in cls.EXTRA_STATS:
            if stat.title == stat_title:
                return stat
        return None

    # ------------------------------------------------------------------
    # Time
    # ------------------------------------------------------------------

    @property
    def is_year_end(self) -> bool:
        """Whether the current month is December (the year-end stages run after it)."""
        return self.month == 12

    @property
    def is_year_start(self) -> bool:
        """Whether the current month is the one the year's business starts in: January, or the start month of a
        part-year first year (but not of a :attr:`year_in_progress`)."""
        return self.month == 1 or (self.period == 0 and not self.year_in_progress)

    @property
    def month_index(self) -> int:
        """The current month as an absolute month number (see :func:`month_index`)."""
        return month_index(self.year, self.month)

    def months_in_year(self, year: int | None = None) -> int:
        """How many months of ``year`` (default: the current year) the model knows: 12, or fewer
        for a part-year first year."""
        year = self.year if year is None else year
        return 13 - self.first_month_in(year)

    def simulated_months_in(self, year: int) -> int:
        """How many months of ``year`` the model simulates: 12, or fewer in a first year that starts later."""
        return 13 - self.start_month if year == self.start_year else 12

    def first_month_in(self, year: int) -> int:
        """The first month of ``year`` that the model knows: ``start_month`` in the first year (January when what happened
        before it is given, :attr:`year_in_progress`), else 1."""
        if year != self.start_year:
            return 1
        return self.start_month if self.year_known_from is None else self.year_known_from

    @property
    def first_month_of_year(self) -> int:
        """The first month of the current year that the model knows (:meth:`first_month_in`)."""
        return self.first_month_in(self.year)

    @property
    def year_in_progress(self) -> bool:
        """Whether the start year was under way before the run, and is known (:meth:`resume_year`)."""
        return self.year_known_from is not None

    def resume_year(self, known_from: int = 1) -> None:
        """Go on with the start year as one under way: what each agent did in its months before ``start_month`` is given to
        the agents (:meth:`LifeModelAgent.resume_year`), before the first :meth:`step`. The year is then a whole one (from
        the month ``known_from`` on): its January business (a yearly premium, a gift) is done, its return covers all of it,
        and so do its limits."""
        if self.period or not 1 <= known_from < self.start_month:
            raise ValueError("resume_year is for months of the start year before the run, before its first step")
        self.year_known_from = known_from

    @property
    def is_finished(self) -> bool:
        """Whether every month through ``end_year``'s December has been simulated."""
        return self.year > self.end_year

    def step(self):
        """Execute one step of the model: one simulated **month**.

        Monthly sequence (see ``STAGES``, and LifeModelAgent.STEP_PRIORITY for ordering within a
        stage):

        * year start (first month of a year only): flow stats reset to 0, then every agent's
          ``on_year_start``
        * ``pre_step``: mortality, wages and benefits deposited, RMDs
        * ``events``: scheduled life events fire (before the month's bills are paid)
        * ``step``: payroll true-up, account growth and interest, then the month's bills
        * ``post_step``: end-of-month bookkeeping
        * year end (December only): every agent's ``on_year_end`` (tax settlement, escalators,
          resets), then every agent's ``collect_stats`` and data collection

        The DataCollector row for year Y is collected at Y's year end (while ``self.year`` still
        equals Y), so the row for year Y contains year-Y flows and end-of-year-Y balances.

        Once the final December has been simulated ``self.running`` is cleared and further calls are
        no-ops. This lets a driver that steps while ``self.running`` stop at ``end_year``.
        """
        # Don't step past the configured final year.
        if self.is_finished:
            self.running = False
            return

        if self.period == 0:
            self._put_like_accounts_in_order()
        checking = self.checks != "off"
        track = self.datacollector is not None or checking or self.collect_positions
        if self._fx_marks:
            # Last month end's foreign-currency balances, revalued to this month's rates. Posted
            # before the month opens, so it falls between months (and between years in January).
            self.ledger.post_revaluation(self._fx_marks)
            self._fx_marks = {}
        if self.month == 1 or self.period == 0:
            if self.period > 0:
                self._reset_flow_stats()
            self.simulated_years.append(self.year)
            if track:
                from .ledger import household_balance_sheet

                self._year_opening = household_balance_sheet(self)
                self._year_ledger_start = len(self.ledger)
            if checking:
                from .invariants import year_start

                year_start(self)
            if self.is_year_start:
                self._run_stages(self.YEAR_START_STAGES)
        if track:
            from .ledger import household_balance_sheet

            month_opening = household_balance_sheet(self)
            month_ledger_start = len(self.ledger)

        year_end = self.is_year_end
        self._run_stages(self.STAGES, year_end=year_end)
        if year_end:
            self._run_stages(self.YEAR_END_STAGES)
            self._collect_year_end_stats()
        elif self.datacollector is not None and self.collect == "month":
            self._collect_month_end_stats()

        if track:
            from .checks import MonthBalances, YearBalances
            from .ledger import household_balance_sheet

            closing = (
                self._closing_sheet
                if year_end
                else household_balance_sheet(self, include_positions=self.collect_positions)
            )
            self.month_balance_sheets[(self.year, self.month)] = MonthBalances(
                year=self.year,
                month=self.month,
                opening=month_opening,
                closing=closing,
                ledger_start=month_ledger_start,
                ledger_end=len(self.ledger),
            )
            if self.collect == "month" and self.datacollector is not None:
                self._monthly_rows.append(self._monthly_row())
            if year_end:
                self.balance_sheets[self.year] = YearBalances(
                    year=self.year,
                    opening=self._year_opening,
                    closing=closing,
                    ledger_start=self._year_ledger_start,
                    ledger_end=len(self.ledger),
                )
                # Collect after the stages so row Year=Y holds year-Y flows and balances.
                if self.datacollector is not None:
                    from .frame_columns import capture_year_end

                    capture_year_end(self)
                    for record in self.ledger.to_records(self._year_ledger_start):
                        self.datacollector.add_table_row("Ledger", record)
                    self.datacollector.collect(self)
                    if self.multi_currency:
                        self.row_currencies[self.year] = {a.unique_id: self.stat_currency(a) for a in self.agents}
        if year_end and checking:
            from .invariants import run_year_checks

            run_year_checks(self, self.year)
        if self.multi_currency:
            from .ledger import foreign_marks

            self._fx_marks = foreign_marks(self, closing if track else None)

        self._advance_month()
        self.running = not self.is_finished

    def step_year(self):
        """Simulate through the next year end: the rest of the current year's months (12, or fewer
        for a part-year first year). A no-op (that clears ``running``) once the run is finished."""
        if self.is_finished:
            self.step()
            return
        year = self.year
        while not self.is_finished and self.year == year:
            self.step()

    def _advance_month(self) -> None:
        self.period += 1
        if self.month == 12:
            self.month = 1
            self.year += 1
        else:
            self.month += 1

    def _put_like_accounts_in_order(self) -> None:
        """Before the first month, put each person's like accounts and debts in the order they are drawn or charged in
        (:meth:`ModelRegistries.put_in_order <life_model.registry.ModelRegistries.put_in_order>`), and have them act in that
        order within each stage too."""
        places = self.registries.put_in_order()
        if places:
            turns = {agent: turn for turn, agent in enumerate(self.agents)}
            # An account removed before the first month is still its owner's, but takes no turn.
            self.agents.sort(
                lambda agent: turns.get(places.get(agent, agent), turns[agent]), ascending=True, inplace=True
            )

    def _run_stages(self, stages, *, year_end: bool = False) -> None:
        """Run ``stages`` over every agent in priority order.

        The agent list is snapshotted per stage: an agent created during a stage first runs in the
        next stage, and an agent removed during a stage (a decedent's pension, say) does not run the
        rest of it.
        """
        for stage in stages:
            self.current_stage = stage
            if stage == "post_step" and year_end:
                # Escalators run at year end; snapshot what they change so reporters can show the
                # year's value (e.g. this year's salary, not next year's).
                self._snapshot_pre_post()
            agents = self.agents
            for agent in sorted(agents, key=lambda a: a.STEP_PRIORITY.get(stage, 0)):
                if agent in agents:
                    getattr(agent, stage)()
        self.current_stage = None

    def _collect_year_end_stats(self) -> None:
        """Run every agent's :meth:`LifeModelAgent.collect_stats` and set each person's net worth from
        the household balance sheet."""
        from .ledger import household_balance_sheet
        from .people.person import Person

        flows = self._flow_stat_names()
        for agent in list(self.agents):
            agent.collect_stats()
            for name in flows & agent.STATS_OWNED:
                value = getattr(agent, name)
                if isinstance(value, float):
                    setattr(agent, name, snap_money(value))
        sheet = household_balance_sheet(self, include_positions=self.collect_positions and self.is_year_end)
        for agent in self.agents:
            if isinstance(agent, Person) and not agent.is_deceased:
                agent.stat_net_worth = sheet.owner_total(agent.unique_id)
        self._closing_sheet = sheet

    def _collect_month_end_stats(self) -> None:
        """Month-end balance stats for ``collect="month"`` (the year-end hook, mid-year)."""
        self._collect_year_end_stats()

    def _monthly_row(self) -> dict:
        row = {"Year": self.year, "Month": self.month}
        for stat in (*type(self).STATS, *type(self).EXTRA_STATS):
            row[stat.title] = stat.model_reporter(self)
        return row

    def monthly_frame(self) -> pd.DataFrame:
        """Model-level stats at each month end (``collect="month"`` only): ``Year`` and ``Month``
        columns, balances at the month end and flows year to date (they reset after each year end)."""
        if self.collect != "month":
            raise ModelSetupException("Monthly rows are collected only with LifeModel(collect='month')")
        return pd.DataFrame(self._monthly_rows)

    def _reset_flow_stats(self) -> None:
        """Start the new year's flow stats (income, spending, taxes, ...) at zero, before its first
        month runs (so after ``step_year()`` an agent's flow stats still hold the year just
        simulated). Balance stats are left as they are (they are re-read at each year end)."""
        flows = self._flow_stat_names()
        for agent in self.agents:
            for name in flows & agent.STATS_OWNED:
                setattr(agent, name, 0)
        self._departed_flows = {}

    @classmethod
    def _flow_stat_names(cls) -> frozenset[str]:
        return frozenset(stat.name for stat in (*cls.STATS, *cls.EXTRA_STATS) if stat.flow)

    def _snapshot_pre_post(self) -> None:
        """Copy the attributes registered with ``add_agent_stat(..., pre_post=True)`` (and the
        built-in ``Salary``/``Spending Base`` columns) before the year-end escalators run."""
        attrs = self._pre_post_attrs
        for agent in self.agents:
            values = {attr: getattr(agent, attr) for attr in attrs if hasattr(agent, attr)}
            if values:
                agent.pre_post_values = values

    def register_currency(self, code: str, agent: Any = None) -> None:
        """Record that the model holds money in ``code`` (called by
        :func:`~life_model.situs.assign_situs`), for ``agent`` when given; a second currency sets
        :attr:`multi_currency`."""
        if agent is not None:
            self.agent_currencies[agent.unique_id] = code
        if code not in self.currencies:
            self.currencies[code] = None
            self.multi_currency = True

    def stat_currency(self, agent: Any) -> str:
        """The currency of ``agent``'s money stats: the reporting currency for one that keeps them in it, else its own
        (:attr:`agent_currencies`), or, for an agent without one (a salary, a stock plan, a gift), its job's or its
        person's. The reporting currency for an agent with none of them, which has no money of its own to report."""
        return self._own_stat_currency(agent) or self.reporting_currency

    def _own_stat_currency(self, agent: Any) -> str | None:
        """:meth:`stat_currency`, or None for an agent that has nothing to take it from."""
        if agent.STATS_IN_REPORTING_CURRENCY:
            return self.reporting_currency
        code = self.agent_currencies.get(agent.unique_id)
        for name in ("job", "person"):
            code = code or getattr(getattr(agent, name, None), "currency", None)
        return code

    def register_country(self, code: str) -> None:
        """Record that the model involves country ``code`` (called when a person connects to a country and when an
        agent gets its jurisdiction); a second country sets :attr:`multi_country`."""
        if code not in self.countries:
            self.countries[code] = None
            if len(self.countries) > 1:
                self.multi_country = True

    def schedule_benefit(self, system: Any, payment: Any, recipient: Any) -> None:
        """Pay ``payment`` (a :class:`~life_model.tax_system.ScheduledPayment` of ``system``, in its currency) to
        ``recipient`` in the payment's month (:attr:`scheduled_benefits`)."""
        self.scheduled_benefits.setdefault(tuple(payment.when), []).append((system, payment, recipient))

    def format_money(self, value: float, *, cents: bool = False, signed: bool = False) -> str:
        """``value`` formatted by :func:`~life_model.currency.format_money` in the model's reporting currency."""
        return format_money(value, self.reporting_currency, cents=cents, signed=signed)

    def get_year_range(self) -> range:
        """Get the inclusive range of simulated years ``[start_year, end_year]``."""
        return range(self.start_year, self.end_year + 1)

    def inflation_factor_for(self, code: str, year: int) -> float:
        """The factor country ``code``'s year config for ``year`` is projected with (:meth:`year_config_for`): the
        cumulative realized inflation of the country's currency from the last year its config's table publishes to
        ``year``; 1.0 for a published or earlier year, a config without a table, or one that freezes unpublished
        years."""
        config = self.config_set.country_model(code)
        published = config.published_years()
        last_published = published[-1] if published else year
        if year <= last_published or not config.indexes_unpublished_years():
            return 1.0
        return self._inflation_since(last_published, year, get_country(code).currency.code)

    def _inflation_since(self, start: int, year: int, currency: str | None = None) -> float:
        """Cumulative realized inflation from ``start`` to ``year`` in ``currency``'s CPI (the reporting
        currency's when None)."""
        factor = 1.0
        for y in range(start, year):
            factor *= 1 + self.economy.inflation(y, currency=currency) / 100
        return factor

    def rng_for(self, name: str) -> random.Random:
        """The child random generator of the stochastic series ``name`` (``"fx:USD/CAD"``).

        Each series draws from its own generator, seeded from the model seed and the name, so adding a
        series never changes the draws of the main stream (``self.random``) or of another series. The
        generator is created on first use and kept, so a series the model never uses draws nothing.
        """
        rng = self._child_rngs.get(name)
        if rng is None:
            digest = hashlib.sha256(f"{int(self._seed)}:{name}".encode()).digest()
            rng = self._child_rngs[name] = random.Random(int.from_bytes(digest[:8], "big"))
        return rng

    def country_state(self, code: str) -> dict:
        """The state country ``code``'s pack keeps for this model's run (created empty on first use).

        A pack's registered parts (its tax system, programs, hooks) are process-wide singletons shared by every model,
        so state that belongs to one run (a tax system's own basis record, its deemed dispositions) lives here, or in
        the person's ``CountryProfile`` when it is a person's; never on the singleton, where it would carry into the
        next run (Monte Carlo trials, ``compare``, a second ``run`` in one process)."""
        states = self.__dict__.setdefault("_country_states", {})
        found = states.get(code)
        if found is None:
            found = states[code] = {}
        return found

    @property
    def fx(self) -> "FxService":
        """The exchange-rate service (:class:`~life_model.fx.FxService`), owned by the economy."""
        return self.economy.fx

    @property
    def base_config(self) -> "BaseFinancialConfigModel":
        """The neutral config sections (:class:`~life_model.config.models.BaseFinancialConfigModel`): the economy,
        the bank and brokerage sections, the insurance products, credit cards and unpaid bills, the neutral housing
        keys, stock compensation, payroll timing and medical inflation.

        Reading it never loads a country's tree: it is :attr:`financial_config`'s base
        (:attr:`FinancialConfig.base <life_model.config.financial_config.FinancialConfig.base>`), the tree's own
        model once that tree is loaded and a standalone base until then.
        """
        return self.financial_config.base

    @property
    def config_set(self) -> ConfigSet:
        """The base config plus one config per country (:class:`~life_model.config.config_set.ConfigSet`).

        Built on first use around :attr:`financial_config` (and rebuilt if it is replaced); it caches each country's
        year configs.
        """
        configs = self._config_set
        if configs is None or configs.us is not self.financial_config:
            configs = self._config_set = ConfigSet(self.financial_config)
        return configs

    def country_config(self, code: str):
        """Country ``code``'s config: :attr:`financial_config` for the country whose config model is its tree, else
        the pack's config model.

        Raises :class:`~life_model.countries.UnknownCountryError` for an unregistered code.
        """
        return self.config_set.country(code)

    def cost_levels(self, person: Any) -> CostLevels:
        """The cost levels of ``person``'s residence country this month (:class:`~life_model.config.models.CostLevels`,
        in that country's currency); every part None for a country that publishes none."""
        levels = self.config_set.cost_levels(person.residence.country)
        return CostLevels() if levels is None else levels

    def cost_level(self, person: Any, part: str) -> Any:
        """One part of :meth:`cost_levels` (``"children"``, ``"long_term_care"`` or ``"end_of_life"``); raises
        :class:`~life_model.config.models.MissingCostLevelsError` naming the country and the part when the country
        does not publish it."""
        found = getattr(self.cost_levels(person), part)
        if found is None:
            raise MissingCostLevelsError(person.residence.country, part)
        return found

    def year_config_for(self, code: str, year: int):
        """Country ``code``'s config with ``year``'s table in effect, cached per year.

        Each country projects its own year table (``for_year`` of its config): past its last published year,
        indexed by the cumulative inflation of its own currency (:meth:`inflation_factor_for`) unless its config
        freezes unpublished years, and rounded by its own rules. The tree's country gets a view of
        :attr:`financial_config` (``FinancialConfig.for_year``), any other country its config model's year.
        """
        configs = self._config_set
        if configs is None or configs.us is not self.financial_config:
            configs = self.config_set
        found = configs.recent_year(code, year)
        if found is None:
            found = configs.for_year(code, year, lambda: self.inflation_factor_for(code, year))
        return found

    def run(self, *, spec=None) -> "RunResult":
        """Run the simulation over every remaining month through ``end_year``'s December.

        The number of simulated years is ``end_year - start_year + 1`` (the first may be a part
        year; see ``start``).

        Returns:
            RunResult: the run's frames, tax returns, ledger, events and seed (see
            :mod:`life_model.results`). Callers that ignore it lose nothing: the frames are built
            from the model only when read. ``spec`` (keyword-only) is recorded on the result.
        """
        while not self.is_finished:
            self.step()
        self.running = False
        return self.result(spec=spec)

    def result(self, *, spec=None) -> "RunResult":
        """The :class:`~life_model.results.RunResult` of what has been simulated so far.

        ``spec`` defaults to the household spec the model was built from (``model.household.spec``,
        set by :func:`life_model.spec.build_model`), if any.
        """
        from .results import RunResult

        if spec is None:
            spec = getattr(getattr(self, "household", None), "spec", None)
        return RunResult.from_model(self, spec=spec)

    def validate(self) -> list:
        """Check the constructed household before running it.

        Runs the household validator (:func:`life_model.spec.validate.validate_model`): errors such
        as a person without a bank account, an unknown state code or a life event dated before
        ``start_year``, and warnings such as two unmarried adults in one family, 0% spending growth
        or a percent entered as a fraction.

        Returns:
            list[Finding]: The findings (empty when nothing is wrong).
        """
        from .spec.validate import validate_model

        return validate_model(self)

    def _require_datacollector(self) -> LifeModelDataCollector:
        """Return the DataCollector, or raise clearly when built with ``collect_data=False``."""
        if self.datacollector is None:
            raise ModelSetupException(
                "This LifeModel was created with collect_data=False, so no stats were collected. "
                "Construct the model with collect_data=True (the default) to use reporting helpers."
            )
        return self.datacollector

    def add_agent_stat(self, title: str, attr_name: str, *, pre_post: bool = False):
        """Add an agent stat to the model

        Args:
            title (str): Title of the stat
            attr_name (str): Name of the attribute
            pre_post (bool, optional): Report the value the attribute had *before* the year's
                ``post_step`` (where escalators such as salary raises run), i.e. this year's value
                rather than next year's. Keyword-only; defaults to False (the value at collection).
        """
        # Agents without the attribute report None for it.
        if pre_post:
            self._pre_post_attrs.add(attr_name)
            reporter = _pre_post_attribute(attr_name)
        else:
            reporter = _optional_attribute(attr_name)
        self._require_datacollector().add_agent_reporter(title, reporter)

    def get_yearly_stat_df(
        self,
        columns: list[str] | None = None,
        extra_columns: list[str] | None = None,
        aggregate: dict[str, Callable] | None = None,
        column_formats: dict[str, str] | None = None,
        real_dollars: bool = False,
        styled: bool = True,
    ) -> "Styler | pd.DataFrame":
        """Get a DataFrame of the yearly stats

        Args:
            columns (List[str], optional): Optional list of columns to include. Defaults to None.
            extra_columns (List[str], optional): Optional list of extra columns to include. Defaults to None.
            aggregate (Dict[str, Callable], optional): Dictionary of aggregators to use. Defaults to None.
            column_formats (Dict[str, str], optional): Dictionary of column formats to use. Defaults to None.
            real_dollars (bool, optional): When True, every money column is deflated by the economy's
                cumulative inflation so values are expressed in start-year dollars. Defaults to False
                (nominal dollars).
            styled (bool, optional): Return a formatted ``Styler`` (default) or, when False, the plain
                DataFrame.

        Returns:
            Styler | pd.DataFrame: The yearly stats. ``columns`` and ``extra_columns`` are not modified.
        """
        # Get the list of columns to use (a copy: the caller's list is never mutated)
        columns = ["Year"] + [x.title for x in self.STATS] if columns is None else list(columns)
        if extra_columns is not None:
            for i, column in enumerate(extra_columns):
                columns.insert(i + 1, column)
        # Get the list of stats to use (columns are the datacollector's title-keyed names)
        stats = []
        for column_name in columns:
            stat = self.get_stat_by_title(column_name)
            if stat is not None:
                stats.append(stat)
        # Create a dataframe from the data
        df = self._require_datacollector().get_model_vars_dataframe()
        # Only keep certain columns in the data frame
        df = df[columns]
        if real_dollars:
            df = self._to_real_dollars(df)
        if aggregate is not None:
            # Aggregate the data if desired
            aggregators = {"Year": "max", **aggregate, **{x.title: x.aggregator.__name__ for x in stats}}
            df = df.aggregate(aggregators).reset_index().transpose()
            df.columns = df.iloc[0]
            df = df.drop(df.index[0])
        if not styled:
            return df
        formats = self._stat_formats(stats)
        if column_formats is not None:
            formats.update(column_formats)
        return df.style.format(precision=0, na_rep="MISSING", formatter=formats).hide()

    def _to_real_dollars(self, df: pd.DataFrame) -> pd.DataFrame:
        """Deflate every money column of ``df`` into start-year dollars.

        Each row's money values are divided by the economy's cumulative inflation for that row's
        year (taken from the ``Year`` column when present, otherwise inferred from the simulated
        year range). Non-money columns (e.g. ``Year``) are left untouched.
        """
        df = df.copy()
        money_titles = {s.title for s in (self.STATS + self.EXTRA_STATS) if isinstance(s, MoneyStat)}
        if "Year" in df.columns:
            years = [int(y) for y in df["Year"].tolist()]
        else:
            years = list(self.get_year_range())[: len(df)]
        deflators = [self.economy.cumulative_inflation(y) for y in years]
        for col in df.columns:
            if col in money_titles:
                df[col] = [value / deflators[i] for i, value in enumerate(df[col].tolist())]
        return df

    def _stat_formats(self, stats: list[Stat]) -> dict[str, "str | Callable[[float], str]"]:
        """The Styler formatter of each stat column (money in the model's reporting currency)."""
        money = functools.partial(format_money, currency=self.reporting_currency)
        return {x.title: money if x.fmt is FMT_MONEY else x.fmt for x in stats if x.fmt is not None}

    def format_dataframe(self, df: pd.DataFrame, extra_formats: dict[str, str] | None = None) -> Styler:
        """Format a dataframe

        Args:
            df (pd.DataFrame): DataFrame to format
            extra_formats (Dict[str, str], optional): Dictionary of formats to use. Defaults to None.

        Returns:
            Styler: Formatted DataFrame
        """
        stats = [self.get_stat_by_title(str(x)) for x in df.columns]
        stats = [x for x in stats if x is not None]
        formats = self._stat_formats(stats)
        formats = {**formats, **extra_formats} if extra_formats is not None else formats
        return df.style.format(precision=0, na_rep="MISSING", formatter=formats).hide()

    def aggregate_dataframe(self, df: pd.DataFrame, aggregate: dict[str, Callable] | None = None) -> pd.DataFrame:
        """Aggregate a dataframe

        Args:
            df (pd.DataFrame): DataFrame to aggregate
            aggregate (Dict[str, Callable], optional): Dictionary of aggregators to use. Defaults to None.

        Returns:
            pd.DataFrame: Aggregated DataFrame
        """
        # Aggregate the data
        stats = [self.get_stat_by_title(str(x)) for x in df.columns]
        stats = [x for x in stats if x is not None]
        aggregators = {"Year": "max", **{x.title: x.aggregator.__name__ for x in stats}}
        df = df.aggregate(aggregators).reset_index().transpose()
        df.columns = df.iloc[0]
        return df.drop(df.index[0])


class LifeModelAgent(mesa.Agent):
    # Per-stage execution priority. Within a stage, agents run in ascending priority order
    # (lower runs first); ties preserve construction order. Priorities order the agents whose
    # effects depend on each other, so the monthly sequence does not depend on construction order
    # (see LifeModel.step docstring and the shuffled-construction test):
    #   pre_step:    economy (-100), pre_step life events (-15), RMDs (-10), wages and benefits (-1),
    #                premiums, whose income tests read them (0), mortality (1), stock vests (5), cash consumers such as premiums and donations (10)
    #   events:      LifeEvents (0), a bridge line's maturity (5)
    #   step:        payroll true-up (-30), account growth and bank interest (-10), the month's bills (0)
    #   post_step:   post_step life events (10)
    #   on_year_start: the year's RMD and the like (0), the policy runner's plan refresh (5), the
    #                sweep into tax-advantaged accounts (10)
    #   on_year_end: LTC claims, life-insurance updates and Roth conversions (-5), tax settlement (0),
    #                pension service and COLA (5), escalators (10), the sweep into taxable accounts (15),
    #                the yearly resets of the person's ledger and the accounts' contribution counters (20)
    # A subclass's STEP_PRIORITY is merged over its bases' (per stage), so declaring one stage's
    # priority keeps the inherited ones.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {}

    #: Model-level stats (``LifeModel.STATS`` / ``EXTRA_STATS`` names) this agent type reports.
    #: Declared per class and merged down the inheritance chain by ``__init_subclass__``, so a
    #: subclass lists only the stats it adds. Owned stats start at 0; model reporters sum only
    #: over owners.
    STATS_OWNED: ClassVar[frozenset[str]] = frozenset()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        declared = frozenset(cls.__dict__.get("STATS_OWNED", frozenset()))
        inherited = frozenset().union(*(getattr(base, "STATS_OWNED", frozenset()) for base in cls.__bases__))
        cls.STATS_OWNED = inherited | declared
        priorities: dict[str, int] = {}
        for base in reversed(cls.__bases__):
            priorities.update(getattr(base, "STEP_PRIORITY", {}))
        priorities.update(cls.__dict__.get("STEP_PRIORITY", {}))
        cls.STEP_PRIORITY = priorities

    @classmethod
    def _check_stats_owned(cls) -> None:
        """Raise TypeError when ``STATS_OWNED`` names a stat no core list or registered country defines."""
        unknown = cls.STATS_OWNED - LifeModel.stat_names()
        if unknown:
            raise TypeError(f"{cls.__name__}.STATS_OWNED names unknown model stats: {sorted(unknown)}")
        cls._stats_owned_checked = True

    def __repr__(self) -> str:
        """``<Class id=N>``, plus the agent's ``name`` when it has one.

        Agents link to each other in cycles (a person to its family, an account to its owner), so a
        repr built from every attribute would recurse without end.
        """
        name = getattr(self, "name", None)
        suffix = f" name={name!r}" if isinstance(name, str) else ""
        return f"<{type(self).__name__} id={self.unique_id}{suffix}>"

    def __init__(self, model: LifeModel):
        """LifeModelAgent

        Args:
            model (LifeModel): LifeModel.
        """
        super().__init__(model)  # Mesa assigns unique_id

        #: The model period (``LifeModel.period``, months since the start) when this agent was built.
        self.created_period: int = getattr(model, "period", 0)
        #: The model year when this agent was constructed.
        self.created_year: int = model.year
        #: The stage running when this agent was constructed (e.g. ``"events"`` for an agent built
        #: by a life event), or None when it was built outside ``LifeModel.step`` (model setup, or
        #: between years). See :attr:`created_during_this_year`.
        self.created_in_stage: str | None = getattr(model, "current_stage", None)

        # Initialize the stats this agent type owns (checked once per class: a country's stats are known once its
        # pack is registered, which can be after the class is defined).
        if "_stats_owned_checked" not in type(self).__dict__:
            type(self)._check_stats_owned()
        for name in self.STATS_OWNED:
            setattr(self, name, 0)

    @property
    def created_during_this_year(self) -> bool:
        """True when this agent was built *during* the current simulated year (by a life event or
        another agent mid-year), as opposed to at setup or between months.

        Agents built in the ``pre_step`` or ``events`` stage are consumed from their creation month
        (the month's bills pay their costs, ``Job.step`` books a new job's paycheck), so they escalate
        at that year end like setup agents do; ``created_period`` says which month that was.
        """
        return self.created_in_stage is not None and self.created_year == self.model.year

    def pre_step(self):
        """Pre-step phase. Called for all agents before the events phase."""

    def events(self):
        """Events phase. Called for all agents after pre-step and before step (see ``LifeModel.STAGES``)."""

    def step(self):
        """Step phase. Called for all agents after the events phase."""

    def post_step(self):
        """Post-step phase. Called for all agents after the step phase."""

    #: What the agent counts over a year: the name of each figure, and the path of the attribute that holds it. A household
    #: loaded part-way through a year sets them (:meth:`resume_year`).
    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {}

    def year_so_far(self) -> dict[str, Any]:
        """The year's figures so far, by name (:attr:`YEAR_FIGURES`), those that are not empty."""
        figures = {name: attrgetter(path)(self) for name, path in self.YEAR_FIGURES.items()}
        return {name: value for name, value in figures.items() if value}

    def resume_year(self, figures: "Mapping[str, Any]") -> None:
        """Take over the year from the ``figures`` of the months before the run (:meth:`year_so_far`'s names)."""
        for name, value in figures.items():
            *owner, attribute = self.YEAR_FIGURES[name].split(".")
            setattr(attrgetter(".".join(owner))(self) if owner else self, attribute, value)

    #: True when the agent's stats are already in the reporting currency (a person's), so model sums do not convert
    #: them from the agent's currency.
    STATS_IN_REPORTING_CURRENCY: ClassVar[bool] = False

    def remove(self):
        """Remove the agent from the model, keeping this year's flow stats (income, spending, taxes,
        ...) it accumulated in the year's model totals."""
        model = self.model
        departed = getattr(model, "_departed_flows", None)
        if departed is not None:
            rate = None
            for name in model._flow_stat_names() & self.STATS_OWNED:
                value = getattr(self, name, 0) or 0
                if value:
                    if model.multi_currency and not self.STATS_IN_REPORTING_CURRENCY:
                        # Kept in the reporting currency, at the year's average rate (as MoneyStat sums flows).
                        if rate is None:
                            currency = model.stat_currency(self)
                            rate = model.fx.annual_average(currency, model.reporting_currency, model.year)
                        value = value * rate
                    departed[name] = departed.get(name, 0.0) + value
        super().remove()

    def on_year_start(self):
        """Year-start phase: once per simulated year, before the first month's ``pre_step``."""

    def on_year_end(self):
        """Year-end phase: once per simulated year, after December's ``post_step`` (tax settlement,
        escalators, annual resets)."""

    def collect_stats(self):
        """Year-end hook: record end-of-year balance stats. Called for every agent after the
        year-end stages and before data collection (and at each month end with ``collect="month"``)."""


class ModelSetupException(Exception):
    """Exception raised when there is an error setting up the model."""


accepts_aliases(LifeModel)
