# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Per-person income ledger.

Tracks a person's income for the current simulated year as a list of typed entries, keeping the
two tax bases separate:

* **Ordinary taxable income** — the income tax base. Includes wages, pre-tax retirement
  distributions (401k/IRA withdrawals and RMDs), interest, and other ordinary income.
* **FICA wages** — the payroll tax base. Earned income only; the full gross salary including
  pre-tax 401k deferrals, but not retirement distributions or other unearned income.

Income producers append typed entries via :meth:`IncomeLedger.add`; nothing writes a raw scalar.
The tax computation reads ``ordinary_taxable`` (income tax base) and ``fica_wages`` (payroll tax
base) off the ledger, so income tax and payroll tax each see the correct base.

:class:`IncomeType` is the vocabulary every country shares. How the U.S. groups it
(``PREFERENTIAL_TYPES``, ``NON_TAXABLE_TYPES``, ``NET_INVESTMENT_TYPES``, the state Treasury-interest
exemption) is U.S. law and lives in :mod:`life_model.countries.us.income_rules`; the names stay
importable from here. The ledger properties that apply those groupings delegate to the U.S. rules; the raw
:attr:`IncomeLedger.entries` and :meth:`IncomeLedger.totals_by_type` are the neutral API.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any


class IncomeType(Enum):
    """Category of an income entry, which determines how it is taxed."""

    WAGES = "wages"  # Earned income: subject to both income tax and FICA.
    PRETAX_DISTRIBUTION = "pretax_distribution"  # 401k/IRA withdrawals & RMDs: ordinary income, no FICA.
    # Public pension benefits (Social Security and every other country's programs). An entry's ``gross`` is
    # the benefit received, what every tax system reads (``IncomeEntry.received``); its ``amount`` is the U.S.
    # return's taxable portion (IRC §86), which the U.S. filing unit sets from the unit's provisional income.
    SS_BENEFIT = "ss_benefit"
    PENSION = "pension"  # Defined-benefit pension income: ordinary, no FICA (retirees pay no payroll tax).
    INTEREST = "interest"  # Interest income (bank accounts, corporate bonds): ordinary, no FICA.
    # US Treasury interest: federally taxable ordinary income, but exempt from state income tax
    # (31 U.S.C. §3124), so every state pack excludes it.
    TREASURY_INTEREST = "treasury_interest"
    # Tax-exempt (municipal bond) interest: excluded from federal ordinary income and the §1411
    # base, but counted in Social Security provisional income (IRC §86(b)(2)(B)). Treated as exempt
    # from state tax too (in-state bonds).
    TAX_EXEMPT_INTEREST = "tax_exempt_interest"
    ORDINARY = "ordinary"  # Generic ordinary income: no FICA.
    # Gains on assets held one year or less are taxed at ordinary rates; the separate member exists
    # so reporting and loss-character tracking can tell them apart from other ordinary income.
    SHORT_TERM_CAPITAL_GAIN = "short_term_capital_gain"
    LONG_TERM_CAPITAL_GAIN = "long_term_capital_gain"  # Held over a year: preferential 0/15/20% rates.
    QUALIFIED_DIVIDEND = "qualified_dividend"  # Taxed at the same preferential rates as long-term gains.
    # Schedule C net profit of a sole proprietorship: ordinary income, not FICA wages; the tax unit taxes
    # it on Schedule SE (self-employment tax) and it is qualified business income (§199A).
    SELF_EMPLOYMENT = "self_employment"


#: The currency the U.S. return is figured in: every total of :class:`IncomeLedger` is in it.
US_TAX_CURRENCY = "USD"


@dataclass
class IncomeEntry:
    """A single income event for the year."""

    #: The category of income.
    income_type: IncomeType
    #: The ordinary-taxable portion this entry contributes (income tax base).
    amount: float
    #: The FICA-subject wages this entry contributes (payroll tax base). Non-zero only for
    #: :attr:`IncomeType.WAGES`; it can differ from ``amount`` because pre-tax 401k deferrals
    #: reduce ordinary income but are still FICA wages.
    fica_wages: float = 0.0
    #: The gross amount received, for entries whose taxable ``amount`` is a derived share of it
    #: (Social Security benefits). 0.0 for every other entry.
    gross: float = 0.0
    #: What produced the entry (e.g. ``"rmd"``, ``"annuity"``, ``"hsa_deduction"``,
    #: ``"capital_loss_deduction"``). Tax computations ignore it; the year's tax return uses it to put
    #: each entry on the right line (adjustments vs. other income, pensions vs. annuities, ...).
    source: str | None = None
    #: The month (1-12) the entry was booked in, when the ledger has a clock: a part-year return allocates
    #: income to the state of residence that month.
    month: int | None = None
    #: ISO 4217 code of the currency ``amount``, ``fica_wages`` and ``gross`` are in: the producing agent's
    #: None for an entry recorded without one, read as the tax system's currency.
    currency: str | None = None
    #: Where the income arises (the producing agent's jurisdiction country), when it comes from one.
    source_country: str | None = None
    #: The year the entry was booked in, stamped on an entry in another currency than the U.S. return's, so
    #: :meth:`amount_in` converts it at its own month.
    year: int | None = None
    #: The producer's own description of the income, for the tax systems that read it (None: none):
    #: ``{"payment": "periodic"}`` or ``{"payment": "lump_sum"}`` for a pension or plan payment; for a paycheck, its
    #: gross pay and pre-tax items in the entry's currency (``{"gross": 5000.0, "deferral:401k": 500.0}``).
    attributes: "Mapping[str, Any] | None" = None
    #: The agent that produced the entry (a job, an account, a public pension claim), when it was booked with one:
    #: a system tells income apart by it (a claim's ``program``). Not compared and not serialized.
    origin: Any = field(default=None, compare=False, repr=False)

    @property
    def received(self) -> float:
        """The amount received: the ``gross`` of an entry booked at its gross (a public pension benefit, whose
        ``amount`` is the U.S. return's taxable share), else ``amount``. The neutral measure a tax system other
        than the U.S. reads (``amount_in(currency, fx, field="received")``)."""
        return self.gross if self.gross else self.amount

    def amount_in(self, currency: str, fx=None, *, field: str = "amount") -> float:
        """``field`` (``"amount"``, ``"fica_wages"``, ``"gross"`` or ``"received"``) in ``currency``, converted by ``fx`` (an
        :class:`~life_model.fx.FxService`) at the rate of the entry's month. The identity for an entry in
        ``currency`` (or recorded without one). The U.S. tax path converts entries with it (:func:`entry_in_usd`).
        """
        value = getattr(self, field)
        if self.currency is None or self.currency == currency:
            return value
        if fx is None:
            raise ValueError(f"converting a {self.currency} income entry to {currency} needs the model's fx")
        when = None if self.year is None or self.month is None else (self.year, self.month)
        return fx.convert(value, self.currency, currency, when=when)


def entry_in_usd(entry: IncomeEntry, fx) -> IncomeEntry:
    """``entry`` with its amounts in the U.S. return's currency, converted by :meth:`IncomeEntry.amount_in`
    at the entry's month: the entry itself when it already is."""
    if entry.currency is None or entry.currency == US_TAX_CURRENCY:
        return entry
    return replace(
        entry,
        amount=entry.amount_in(US_TAX_CURRENCY, fx),
        fica_wages=entry.amount_in(US_TAX_CURRENCY, fx, field="fica_wages"),
        gross=entry.amount_in(US_TAX_CURRENCY, fx, field="gross"),
        currency=US_TAX_CURRENCY,
    )


class IncomeLedger:
    """Accumulates a person's income entries for the current simulated year.

    Entries are recorded in the producing agent's currency (``origin=``, or ``currency=``); the totals below
    are the U.S. return's, in :data:`US_TAX_CURRENCY`, read through :meth:`IncomeEntry.amount_in`.
    """

    def __init__(self, clock=None, *, year_clock=None, fx=None):
        #: A callable returning the current month (1-12), stamped on each entry (None: unstamped).
        self.clock = clock
        #: A callable returning the current year, stamped on an entry in another currency (None: unstamped).
        self.year_clock = year_clock
        # A callable returning the model's FxService (read only to convert an entry in another currency).
        self._fx_source = fx
        # Whether an entry in another currency than the U.S. return's was added this year.
        self._foreign = False
        self.entries: list[IncomeEntry] = []
        # Additional federal tax from early-withdrawal / non-qualified-distribution penalties (e.g.
        # 10% on early pre-tax distributions, 20% on non-medical HSA distributions), by source.
        # Settled as federal tax with the year's return.
        self.penalties_by_source: dict[str, float] = {}
        # Alternative minimum tax adjustments (Form 6251 Part I) by source, e.g. ``"iso"`` for the bargain
        # element of incentive stock options exercised and held (a deferral item). Not income.
        self.amt_adjustments: dict[str, float] = {}
        # Dependent care benefits (a dependent-care FSA, W-2 box 10) left out of wages this year; the
        # tax unit adds back any part over the Form 2441 exclusion at settlement.
        self.dependent_care_benefits = 0.0
        #: What the U.S. return sees of the entries, when a person's year crosses a border
        #: (:class:`~life_model.countries.us.cross_border.USIncomeView`): called on the entries (in dollars) by
        #: :meth:`usd_entries`, with a ``keeps(entry)`` test. None: every entry, unchanged.
        self.view = None
        # The U.S. return's taxable share of each public pension entry (``id(entry) -> (entry, share)``), in dollars,
        # while :attr:`view` is set: in a model with more than one country the shared entries keep only their gross,
        # and :meth:`usd_entries` gives the U.S. return copies carrying its share.
        self._us_taxable_shares: dict[int, tuple[IncomeEntry, float]] = {}
        #: Bumped by every change to the ledger's contents (an entry, a penalty, an AMT adjustment, a clear; not
        #: the taxable share of Social Security a tax computation records), so a cached tax answer can tell
        #: the ledger moved (``TaxCoordinator.marginal_cost``). Code that edits ``entries`` directly calls
        #: :meth:`touch`.
        self.version = 0

    def touch(self) -> None:
        """Record that ``entries`` changed outside :meth:`append` (bumps :attr:`version`)."""
        self.version += 1

    def add_amt_adjustment(self, amount: float, *, source: str = "iso") -> None:
        """Record an AMT adjustment (positive increases alternative minimum taxable income)."""
        if amount:
            self.amt_adjustments[source] = self.amt_adjustments.get(source, 0.0) + amount
            self.version += 1

    @property
    def penalties(self) -> float:
        """Total additional federal tax (penalties) recorded this year."""
        return sum(self.penalties_by_source.values())

    def add(
        self,
        income_type: IncomeType,
        amount: float,
        fica_wages: float = 0.0,
        *,
        source: str | None = None,
        origin=None,
        currency: str | None = None,
        source_country: str | None = None,
        attributes: "Mapping[str, Any] | None" = None,
    ) -> None:
        """Append an income entry (``source`` labels it for the tax return; keyword-only).

        ``origin`` is the agent that produced it: the entry takes its ``currency`` and its jurisdiction's
        country as ``source_country`` (or, for an origin with ``income_source()``, a job, the source country and
        attributes that gives: where the work is performed). ``currency`` / ``source_country`` set them directly (an
        amount the U.S. return figures itself, such as a deduction, is in :data:`US_TAX_CURRENCY`).
        ``attributes`` is the producer's description of the income (:attr:`IncomeEntry.attributes`).
        """
        entry = self._entry(income_type, amount, fica_wages, 0.0, source, origin, currency, source_country)
        if attributes is not None:
            entry.attributes = {**(entry.attributes or {}), **attributes}
        self.append(entry)

    def _entry(self, income_type, amount, fica_wages, gross, source, origin, currency, source_country) -> IncomeEntry:
        attributes = None
        if origin is not None:
            currency = origin.currency if currency is None else currency
            if source_country is None:
                sourcing = getattr(origin, "income_source", None)
                if sourcing is not None:
                    source_country, attributes = sourcing()
                else:
                    place = getattr(origin, "jurisdiction", None)
                    source_country = None if place is None else place.country
        year = None
        if currency is not None and currency != US_TAX_CURRENCY and self.year_clock is not None:
            year = self.year_clock()
        return IncomeEntry(
            income_type,
            amount,
            fica_wages,
            gross,
            source=source,
            month=self._month(),
            currency=currency,
            source_country=source_country,
            year=year,
            origin=origin,
            attributes=attributes,
        )

    def _month(self) -> int | None:
        return self.clock() if self.clock is not None else None

    @property
    def fx(self):
        """The model's :class:`~life_model.fx.FxService` (None for a ledger without one)."""
        return self._fx_source() if self._fx_source is not None else None

    def append(self, entry: IncomeEntry) -> None:
        """Append a ready-made entry."""
        if entry.currency is not None and entry.currency != US_TAX_CURRENCY:
            self._foreign = True
        self.entries.append(entry)
        self.version += 1

    def usd_entries(self) -> "list[IncomeEntry]":
        """The entries with their amounts in the U.S. return's currency (:func:`entry_in_usd`): the entries
        themselves until one in another currency arrives, so a one-currency ledger pays nothing for it. With a
        :attr:`view`, the entries it lets the U.S. return see."""
        if not self._foreign:
            entries = self.entries
        else:
            fx = self.fx
            entries = [entry_in_usd(entry, fx) for entry in self.entries]
        if self.view is None:
            return entries
        shares = self._us_taxable_shares
        if shares:
            entries = [
                replace(copy, amount=shares[id(raw)][1]) if shares.get(id(raw), (None,))[0] is raw else copy
                for raw, copy in zip(self.entries, entries, strict=True)
            ]
        return self.view(entries)

    def add_social_security(
        self,
        gross: float,
        *,
        origin=None,
        currency: str | None = None,
        source_country: str | None = None,
        source: str = "social_security",
    ) -> None:
        """Record a public pension benefit received (``gross``), from ``origin`` (the claim) under ``source`` (the
        program's name: ``"social_security"``, ``"ca_oas"``). Its ``amount``, the U.S. return's taxable portion,
        depends on the whole return's provisional income, so it starts at 0 and the U.S. filing unit sets it
        (:meth:`set_taxable_social_security`); every other system reads the gross (:attr:`IncomeEntry.received`)."""
        if gross > 0:
            self.append(self._entry(IncomeType.SS_BENEFIT, 0.0, 0.0, gross, source, origin, currency, source_country))

    @property
    def social_security_benefits(self) -> float:
        """Gross Social Security benefits received this year."""
        return sum(e.gross for e in self.usd_entries() if e.income_type == IncomeType.SS_BENEFIT)

    @property
    def taxable_social_security(self) -> float:
        """The currently recorded taxable portion of this year's Social Security benefits."""
        return sum(e.amount for e in self.usd_entries() if e.income_type == IncomeType.SS_BENEFIT)

    def set_taxable_social_security(self, taxable: float) -> None:
        """Set the U.S. return's taxable portion of this year's benefits, spread over the benefit entries in
        proportion to their gross (entries without a gross, e.g. ones added directly with an
        amount, are left alone). With a :attr:`view` (a model with more than one country, whose other systems read
        the same entries) the portion is kept for the U.S. return's copies and the shared entries are untouched;
        otherwise it is each entry's ``amount``."""
        benefit_entries = [
            e
            for e in self.entries
            if e.income_type == IncomeType.SS_BENEFIT and e.gross > 0 and (self.view is None or self.view.keeps(e))
        ]
        gross = sum(e.gross for e in benefit_entries)
        for entry in benefit_entries:
            share = taxable * entry.gross / gross if gross > 0 else 0.0
            if self.view is None:
                entry.amount = share
            else:
                self._us_taxable_shares[id(entry)] = (entry, share)

    def add_wages(self, ordinary_amount: float, fica_wages: float, *, source: str = "wages", origin=None) -> None:
        """Append earned income.

        Args:
            ordinary_amount: Wages included in ordinary taxable income (gross minus pre-tax deferrals).
            fica_wages: Wages subject to FICA (the full gross, including pre-tax deferrals).
            origin: The paying agent (a job or stock plan): the entry's currency and source country.
        """
        self.add(IncomeType.WAGES, ordinary_amount, fica_wages, source=source, origin=origin)

    def add_deduction(self, amount: float, *, source: str = "adjustment") -> None:
        """Record an above-the-line deduction (e.g. a deductible IRA or HSA contribution).

        Modeled as negative ordinary income, the same way the student-loan interest deduction is,
        so it reduces the income-tax base (and AGI) without touching FICA wages. ``source`` names
        the adjustment on the tax return (``"ira_deduction"``, ``"hsa_deduction"``, ...).
        """
        if amount > 0:
            self.add(IncomeType.ORDINARY, -amount, source=source, currency=US_TAX_CURRENCY)

    def add_penalty(self, amount: float, *, source: str = "early_withdrawal") -> None:
        """Record an additional federal tax (10% early withdrawal, 20% HSA non-medical) by source."""
        if amount > 0:
            self.penalties_by_source[source] = self.penalties_by_source.get(source, 0.0) + amount
            self.version += 1

    def absorb(self, other: "IncomeLedger") -> None:
        """Move every entry and penalty of ``other`` onto this ledger (``other`` is left empty)."""
        self.entries.extend(other.entries)
        self._us_taxable_shares.update(other._us_taxable_shares)
        self._foreign = self._foreign or other._foreign
        for source, amount in other.penalties_by_source.items():
            self.penalties_by_source[source] = self.penalties_by_source.get(source, 0.0) + amount
        self.version += 1
        other.clear()

    def clear(self) -> None:
        """Empty the ledger for the next year: entries, penalties, AMT adjustments and excluded dependent care."""
        self.entries.clear()
        self._us_taxable_shares = {}
        self._foreign = False
        self.penalties_by_source = {}
        self.amt_adjustments = {}
        self.dependent_care_benefits = 0.0
        self.version += 1

    @property
    def ordinary_taxable(self) -> float:
        """Total ordinary taxable income (the ordinary-rate tax base).

        Preferential income (long-term gains, qualified dividends) is excluded — it is taxed on its
        own rate schedule and is reported by :attr:`preferential_income`. Callers that want the full
        income tax base must add the two together. A U.S. grouping
        (:func:`life_model.countries.us.income_rules.ordinary_taxable`).
        """
        return _us_rules.ordinary_taxable(self.usd_entries())

    @property
    def preferential_income(self) -> float:
        """Net long-term capital gains plus qualified dividends (the preferential-rate base).

        May be negative in a net capital-loss year; loss netting and the $3,000 ordinary offset are
        applied at settlement, so this is a raw figure rather than a clamped one. A U.S. grouping
        (:func:`life_model.countries.us.income_rules.preferential_income`).
        """
        return _us_rules.preferential_income(self.usd_entries())

    @property
    def net_investment_income(self) -> float:
        """Net investment income for the §1411 surtax base (never negative; a U.S. grouping,
        :func:`life_model.countries.us.income_rules.net_investment_income`)."""
        return _us_rules.net_investment_income(self.usd_entries())

    @property
    def tax_exempt_interest(self) -> float:
        """Tax-exempt (municipal) interest received this year (outside both tax bases)."""
        return sum(e.amount for e in self.usd_entries() if e.income_type == IncomeType.TAX_EXEMPT_INTEREST)

    @property
    def fica_wages(self) -> float:
        """Total FICA-subject wages (the U.S. payroll tax base, :func:`life_model.countries.us.income_rules.fica_wages`)."""
        return _us_rules.fica_wages(self.usd_entries())

    @property
    def self_employment_income(self) -> float:
        """Schedule C net profit recorded this year (the Schedule SE base)."""
        return sum(e.amount for e in self.usd_entries() if e.income_type == IncomeType.SELF_EMPLOYMENT)

    @property
    def retirement_income(self) -> float:
        """Pre-tax retirement distributions and pensions this year (a state's retirement exclusion base; a U.S.
        grouping, :func:`life_model.countries.us.income_rules.retirement_income`)."""
        return _us_rules.retirement_income(self.usd_entries())

    @property
    def wages(self) -> float:
        """W-2 box 1 wages (ordinary wage entries, net of pre-tax deferrals and excluded benefits)."""
        return sum(e.amount for e in self.usd_entries() if e.income_type == IncomeType.WAGES)

    def totals_by_type_and_month(self) -> "dict[int | None, dict[IncomeType, float]]":
        """:meth:`totals_by_type` split by the month each entry was booked in (for part-year state returns)."""
        out: dict[int | None, dict[IncomeType, float]] = {}
        for entry in self.usd_entries():
            totals = out.setdefault(entry.month, {income_type: 0.0 for income_type in IncomeType})
            totals[entry.income_type] += entry.amount
        return out

    def totals_by_type(self, currency: str | None = None) -> "dict[IncomeType, float]":
        """Taxable amount contributed by each income type, preferential types included: the neutral total every
        tax system can read.

        ``currency`` is the currency to total in, each entry converted at the rate of its own month
        (:meth:`IncomeEntry.amount_in`); None is the U.S. return's, :data:`US_TAX_CURRENCY`.

        Every :class:`IncomeType` is present in the result (0.0 when absent) so callers can index
        any type unconditionally. Used by the state tax base to subtract categories a state exempts
        (pre-tax distributions, Social Security) from total income. Capital gains are *not* split
        out by default because the large majority of states tax them as ordinary income; states
        that exempt them set ``capital_gains_taxable: false`` on their pack.
        """
        totals: dict[IncomeType, float] = {income_type: 0.0 for income_type in IncomeType}
        if currency is not None and currency != US_TAX_CURRENCY:
            fx = self.fx
            for entry in self.entries:
                totals[entry.income_type] += entry.amount_in(currency, fx)
            return totals
        for entry in self.usd_entries():
            totals[entry.income_type] += entry.amount
        return totals


# The U.S. groupings of the vocabulary live in the U.S. pack; the names stay importable from here.
# Imported last: the U.S. rules module reads ``IncomeType`` from this one.
from ..countries.us import income_rules as _us_rules
from ..countries.us.income_rules import (  # noqa: F401
    NET_INVESTMENT_TYPES,
    NON_TAXABLE_TYPES,
    PREFERENTIAL_TYPES,
)
