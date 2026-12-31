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
Each tax system reads the entries by its own rules, so income tax and payroll tax each see the correct base.

:class:`IncomeType` is the vocabulary every country shares. How the U.S. groups it
(``PREFERENTIAL_TYPES``, ``NON_TAXABLE_TYPES``, ``NET_INVESTMENT_TYPES``, the state Treasury-interest
exemption) is U.S. law and lives in :mod:`life_model.countries.us.income_rules`. The raw
:attr:`IncomeLedger.entries` and :meth:`IncomeLedger.totals_by_type` are the neutral API. The ledger properties
named after the U.S. groupings (``ordinary_taxable``, ``fica_wages``, ...) are the U.S. pack's aliases
(:mod:`life_model.people.country_profile`'s alias tables), and the grouping names stay importable from here.

**The legacy currency.** The system whose returns answer to the two-part ``tax_returns`` keys (the U.S.) reads the
ledger in its own currency (:attr:`IncomeLedger.legacy_currency`, dollars): :meth:`IncomeLedger.legacy_entries` are the
entries converted into it, as that system's view lets it see them.
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

from .._aliases import warn_moved_name
from ..people.country_profile import accepts_aliases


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


#: The memo (:meth:`IncomeLedger.add_memo`) of what pensions and annuities paid out that no income entry shows: the
#: after-tax money coming back in an annuity's payments or a pension's lump sum, and a lump sum rolled over. A tax return
#: that reports the whole payment beside its taxable part reads it (the U.S.: line 5a of Form 1040).
UNTAXED_PENSION_PAYMENTS = "untaxed_pension_payments"


def legacy_currency() -> str | None:
    """The currency of the registered system whose returns answer to the two-part ``tax_returns`` keys
    (:func:`~life_model.tax_returns.legacy_return_system`: the U.S. dollar), or None without one."""
    from ..countries import get_country
    from ..tax_returns import legacy_return_system

    code = legacy_return_system()
    return None if code is None else get_country(code).currency.code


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
    #: The year the entry was booked in, stamped on an entry in another currency than the ledger's
    #: :attr:`~IncomeLedger.legacy_currency`, so :meth:`amount_in` converts it at its own month.
    year: int | None = None
    #: The producer's own description of the income, for the tax systems that read it (None: none):
    #: ``{"payment": "periodic"}`` or ``{"payment": "lump_sum"}`` for a pension or plan payment; for a paycheck, its
    #: gross pay, the bonus in it and pre-tax items in the entry's currency (``{"gross": 5000.0, "bonus": 1000.0,
    #: "deferral:401k": 500.0}``; ``"bonus"`` only when there is one, on business profit too); for a
    #: payment each tax system excludes a part of by its own rule (a pension recovering its basis), the parts by
    #: country code in the entry's currency (``{"excluded": {"US": 285.71}}``, :meth:`taxable_for`).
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

    def taxable_for(self, country: str) -> float:
        """What the tax system of ``country`` taxes of the entry, in the entry's currency, when it is not the system
        with the two-part return keys (which reads :attr:`amount`): for an entry booked with each system's excluded
        part (``attributes["excluded"]``, :meth:`IncomeLedger.add_excluding`), its :attr:`gross` less that system's
        part; for any other entry, its :attr:`amount`."""
        parts = self.attributes.get("excluded") if self.attributes else None
        if parts is None:
            return self.amount
        return self.gross - parts.get(country, 0.0)

    def amount_in(self, currency: str, fx=None, *, field: str = "amount") -> float:
        """``field`` (``"amount"``, ``"fica_wages"``, ``"gross"`` or ``"received"``) in ``currency``, converted by ``fx`` (an
        :class:`~life_model.fx.FxService`) at the rate of the entry's month. The identity for an entry in
        ``currency`` (or recorded without one). :func:`entry_in` converts a whole entry with it.
        """
        value = getattr(self, field)
        if self.currency is None or self.currency == currency:
            return value
        if fx is None:
            raise ValueError(f"converting a {self.currency} income entry to {currency} needs the model's fx")
        when = None if self.year is None or self.month is None else (self.year, self.month)
        return fx.convert(value, self.currency, currency, when=when)


def entry_in(entry: IncomeEntry, currency: str, fx) -> IncomeEntry:
    """``entry`` with its amounts in ``currency``, converted by :meth:`IncomeEntry.amount_in` at the entry's month: the
    entry itself when it already is (or was recorded without a currency)."""
    if entry.currency is None or entry.currency == currency:
        return entry
    return replace(
        entry,
        amount=entry.amount_in(currency, fx),
        fica_wages=entry.amount_in(currency, fx, field="fica_wages"),
        gross=entry.amount_in(currency, fx, field="gross"),
        currency=currency,
    )


class IncomeLedger:
    """Accumulates a person's income entries for the current simulated year.

    Entries are recorded in the producing agent's currency (``origin=``, or ``currency=``) and read through
    :meth:`IncomeEntry.amount_in` in whatever currency a tax system figures its return in.
    """

    def __init__(self, clock=None, *, year_clock=None, fx=None):
        #: A callable returning the current month (1-12), stamped on each entry (None: unstamped).
        self.clock = clock
        #: A callable returning the current year, stamped on an entry in another currency (None: unstamped).
        self.year_clock = year_clock
        # A callable returning the model's FxService (read only to convert an entry in another currency).
        self._fx_source = fx
        #: The currency of the system with the legacy return keys (:func:`legacy_currency`), read when the ledger is
        #: made: an entry in another currency gets its booking year and :meth:`legacy_entries` converts it.
        self.legacy_currency = legacy_currency()
        # Whether an entry in another currency than the legacy one was added this year.
        self._foreign = False
        self.entries: list[IncomeEntry] = []
        # Additional tax from early-withdrawal / non-qualified-distribution penalties a producer books (the U.S.: 10%
        # on early pre-tax distributions, 20% on non-medical HSA distributions), by source. Settled with the year's
        # return.
        self.penalties_by_source: dict[str, float] = {}
        #: This year's amounts that are not income but that a tax system's return may read, by name (:meth:`add_memo`):
        #: ``"iso_spread"``, the bargain element of incentive stock options exercised and held (a U.S. minimum tax
        #: adjustment), ``"dependent_care_benefits"``, benefits left out of wages (W-2 box 10; the U.S. return adds
        #: back any part over the Form 2441 exclusion), and ``"untaxed_retirement_distributions"``, the untaxed part of
        #: what IRAs paid out (the U.S. saver's credit counts it), and :data:`UNTAXED_PENSION_PAYMENTS`.
        self.memos: dict[str, float] = {}
        #: What the legacy system's return sees of the entries, when a person's year crosses a border
        #: (:class:`~life_model.countries.us.cross_border.USIncomeView`): called on the entries (in the legacy
        #: currency) by :meth:`legacy_entries`, with a ``keeps(entry)`` test. None: every entry, unchanged.
        self.view = None
        # The legacy system's taxable share of each public pension entry (``id(entry) -> (entry, share)``), while
        # :attr:`view` is set: in a model with more than one country the shared entries keep only their gross, and
        # :meth:`legacy_entries` gives that system copies carrying its share.
        self._us_taxable_shares: dict[int, tuple[IncomeEntry, float]] = {}
        #: Bumped by every change to the ledger's contents (an entry, a penalty, a memo, a clear; not
        #: the taxable share of Social Security a tax computation records), so a cached tax answer can tell
        #: the ledger moved (``TaxCoordinator.marginal_cost``). Code that edits ``entries`` directly calls
        #: :meth:`touch`.
        self.version = 0

    def touch(self) -> None:
        """Record that ``entries`` changed outside :meth:`append` (bumps :attr:`version`)."""
        self.version += 1

    def add_memo(self, name: str, amount: float, *, currency: str | None = None) -> None:
        """Add ``amount`` to this year's memo ``name`` (:attr:`memos`), converted from ``currency`` (None: as it is) to
        the :attr:`legacy_currency` at this month's rate."""
        if amount:
            if currency is not None and self.legacy_currency not in (None, currency) and self.fx is not None:
                amount = self.fx.convert(amount, currency, self.legacy_currency)
            self.memos[name] = self.memos.get(name, 0.0) + amount
            self.version += 1

    @property
    def penalties(self) -> float:
        """Total additional tax (penalties) recorded this year."""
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
        month: int | None = None,
    ) -> None:
        """Append an income entry (``source`` labels it for the tax return; keyword-only).

        ``origin`` is the agent that produced it: the entry takes its ``currency`` and its jurisdiction's
        country as ``source_country`` (or, for an origin with ``income_source()``, a job, the source country and
        attributes that gives: where the work is performed). ``currency`` / ``source_country`` set them directly (an
        amount a tax system figures itself, such as a deduction, is in that system's currency).
        ``attributes`` is the producer's description of the income (:attr:`IncomeEntry.attributes`).
        ``month`` is the month it was paid in, for income from before a run that goes on with a year (default: now).
        """
        entry = self._entry(income_type, amount, fica_wages, 0.0, source, origin, currency, source_country)
        if attributes is not None:
            entry.attributes = {**(entry.attributes or {}), **attributes}
        if month is not None:
            entry.month = month
        self.append(entry)

    def add_excluding(
        self,
        income_type: IncomeType,
        gross: float,
        excluded: "Mapping[str, float]",
        *,
        source: str | None = None,
        origin=None,
        attributes: "Mapping[str, Any] | None" = None,
    ) -> None:
        """Append an entry for ``gross`` received, of which each tax system excludes its own part (``excluded``: by
        country code, in the entry's currency; a pension recovering its basis under each system's rule). The entry
        keeps the gross (:attr:`IncomeEntry.gross`, which :attr:`~IncomeEntry.received` reads) and the parts
        (``attributes["excluded"]``, which :meth:`IncomeEntry.taxable_for` subtracts); its ``amount``, which the system
        with the two-part return keys reads, is the gross less that system's part. Without a part, :meth:`add` of the
        gross."""
        if not excluded:
            self.add(income_type, gross, source=source, origin=origin, attributes=attributes)
            return
        from ..tax_returns import legacy_return_system

        amount = gross - excluded.get(legacy_return_system(), 0.0)
        entry = self._entry(income_type, amount, 0.0, gross, source, origin, None, None)
        entry.attributes = {**(entry.attributes or {}), **(attributes or {}), "excluded": dict(excluded)}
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
        if currency is not None and currency != self.legacy_currency and self.year_clock is not None:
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
        if entry.currency is not None and entry.currency != self.legacy_currency:
            self._foreign = True
        self.entries.append(entry)
        self.version += 1

    def legacy_entries(self) -> "list[IncomeEntry]":
        """The entries with their amounts in the :attr:`legacy_currency` (:func:`entry_in`): the entries themselves
        until one in another currency arrives, so a one-currency ledger pays nothing for it (and the entries as they
        are without a legacy system). With a :attr:`view`, the entries it lets the legacy system's return see."""
        currency = self.legacy_currency
        if not self._foreign or currency is None:
            entries = self.entries
        else:
            fx = self.fx
            entries = [entry_in(entry, currency, fx) for entry in self.entries]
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

    def repay_social_security(
        self,
        amount: float,
        *,
        origin=None,
        currency: str | None = None,
        source_country: str | None = None,
        source: str = "social_security",
    ) -> None:
        """Record public pension benefits paid back (``amount``): an entry of a negative gross, so the year's benefits
        are those received less those repaid, and so is the taxable portion."""
        if amount > 0:
            self.append(self._entry(IncomeType.SS_BENEFIT, 0.0, 0.0, -amount, source, origin, currency, source_country))

    def add_wages(self, ordinary_amount: float, fica_wages: float, *, source: str = "wages", origin=None) -> None:
        """Append earned income.

        Args:
            ordinary_amount: Wages included in ordinary taxable income (gross minus pre-tax deferrals).
            fica_wages: Wages subject to FICA (the full gross, including pre-tax deferrals).
            origin: The paying agent (a job or stock plan): the entry's currency and source country.
        """
        self.add(IncomeType.WAGES, ordinary_amount, fica_wages, source=source, origin=origin)

    def add_penalty(self, amount: float, *, source: str = "early_withdrawal") -> None:
        """Record an additional tax by source (the U.S.: 10% early withdrawal, 20% HSA non-medical)."""
        if amount > 0:
            self.penalties_by_source[source] = self.penalties_by_source.get(source, 0.0) + amount
            self.version += 1

    def so_far(self) -> "list[IncomeEntry]":
        """The year's entries with those of one kind, month and payer added up (:func:`added`), for a household saved during
        the year."""
        alike: dict[tuple, list[IncomeEntry]] = {}
        for entry in self.entries:
            alike.setdefault((entry.month, *like(entry)), []).append(entry)
        merged = [added(entries) for entries in alike.values()]
        return [e for e in merged if any(abs(x) >= _NOTHING for x in (e.amount, e.fica_wages, e.gross))]

    def through(self, month: int) -> "IncomeLedger":
        """A ledger of the entries booked by ``month``, to read."""
        earlier = copy(self)
        earlier.entries = [entry for entry in self.entries if entry.month is None or entry.month <= month]
        return earlier

    def clear(self) -> None:
        """Empty the ledger for the next year: entries, penalties and memos."""
        self.entries.clear()
        self._us_taxable_shares = {}
        self._foreign = False
        self.penalties_by_source = {}
        self.memos = {}
        self.version += 1

    def snapshot(self) -> "IncomeLedgerSnapshot":
        """The ledger as it is now, for :meth:`restore`: its entries (and each entry's fields, which a tax
        computation may rewrite in place: the U.S. return records the taxable share of public pension benefits as
        their ``amount``), penalties, memos, the legacy system's recorded shares
        and :attr:`version`."""
        return IncomeLedgerSnapshot(
            entries=tuple((entry, dict(vars(entry))) for entry in self.entries),
            penalties_by_source=dict(self.penalties_by_source),
            memos=dict(self.memos),
            us_taxable_shares=dict(self._us_taxable_shares),
            foreign=self._foreign,
            version=self.version,
        )

    def restore(self, snapshot: "IncomeLedgerSnapshot") -> None:
        """Put the ledger back exactly as :meth:`snapshot` found it: the same entry objects in the same order with
        their fields, and the same :attr:`version` (so a cache keyed on it stays valid)."""
        self.entries[:] = [entry for entry, _ in snapshot.entries]
        for entry, fields in snapshot.entries:
            vars(entry).update(fields)
        self.penalties_by_source = dict(snapshot.penalties_by_source)
        self.memos = dict(snapshot.memos)
        self._us_taxable_shares = dict(snapshot.us_taxable_shares)
        self._foreign = snapshot.foreign
        self.version = snapshot.version

    def totals_by_type(self, currency: str | None = None) -> "dict[IncomeType, float]":
        """Taxable amount contributed by each income type, preferential types included: the neutral total every
        tax system can read.

        ``currency`` is the currency to total in, each entry converted at the rate of its own month
        (:meth:`IncomeEntry.amount_in`); None, or the :attr:`legacy_currency`, totals :meth:`legacy_entries` (the
        legacy system's view; the entries' own amounts when there is no legacy system).

        Every :class:`IncomeType` is present in the result (0.0 when absent) so callers can index
        any type unconditionally. Used by the state tax base to subtract categories a state exempts
        (pre-tax distributions, Social Security) from total income. Capital gains are *not* split
        out by default because the large majority of states tax them as ordinary income; states
        that exempt them set ``capital_gains_taxable: false`` on their pack.
        """
        totals: dict[IncomeType, float] = {income_type: 0.0 for income_type in IncomeType}
        if currency is not None and currency != self.legacy_currency:
            fx = self.fx
            for entry in self.entries:
                totals[entry.income_type] += entry.amount_in(currency, fx)
            return totals
        for entry in self.legacy_entries():
            totals[entry.income_type] += entry.amount
        return totals


#: Less than any amount.
_NOTHING = 1e-9
#: Two amounts closer than this are the same.
_RESIDUE = 1e-6


def like(entry: IncomeEntry) -> tuple:
    """What two entries have in common when they are the same payer's income of the same kind, whatever the month."""
    attributes = entry.attributes or {}
    terms = tuple(sorted((k, v) for k, v in attributes.items() if isinstance(v, str | bool)))
    payer = (entry.source, id(entry.origin), entry.currency, entry.source_country)
    return entry.income_type, *payer, terms, "excluded" in attributes


def added(entries: "Sequence[IncomeEntry]") -> IncomeEntry:
    """``entries`` of one kind (:func:`like`) as one, their amounts added up. A public pension benefit has only what was
    received: each return figures how much of it is taxable."""
    total = replace(entries[0], attributes=dict(entries[0].attributes or {}))
    for entry in entries[1:]:
        total.amount += entry.amount
        total.fica_wages += entry.fica_wages
        total.gross += entry.gross
        total.attributes = _added(total.attributes or {}, entry.attributes or {})
    if total.income_type is IncomeType.SS_BENEFIT:
        total.amount = 0.0
    return total


def same(entry: IncomeEntry, total: IncomeEntry, months: int) -> bool:
    """Whether each amount of ``entry`` is the ``months``-th part of ``total``'s."""

    def amounts(one: IncomeEntry) -> dict[Any, float]:
        found: dict[Any, float] = {"amount": one.amount, "wages": one.fica_wages, "gross": one.gross}
        for name, value in (one.attributes or {}).items():
            for part, number in value.items() if isinstance(value, Mapping) else (("", value),):
                if not isinstance(number, str | bool):
                    found[name, part] = number
        return found

    part, whole = amounts(entry), amounts(total)
    return all(abs(part.get(name, 0.0) - amount / months) <= _RESIDUE for name, amount in whole.items())


def _added(first: "Mapping[str, Any]", second: "Mapping[str, Any]") -> dict[str, Any]:
    """Two entries' attributes with their amounts added up, those by country within."""
    total = dict(first)
    for name, value in second.items():
        if isinstance(value, Mapping):
            total[name] = _added(total.get(name, {}), value)
        elif not isinstance(value, str | bool):
            total[name] = total.get(name, 0.0) + value
    return total


@dataclass(frozen=True)
class IncomeLedgerSnapshot:
    """An :class:`IncomeLedger`'s contents at one moment (:meth:`IncomeLedger.snapshot`)."""

    entries: "tuple[tuple[IncomeEntry, dict[str, Any]], ...]"
    penalties_by_source: dict[str, float]
    memos: dict[str, float]
    us_taxable_shares: "dict[int, tuple[IncomeEntry, float]]"
    foreign: bool
    version: int


@contextmanager
def preserved_income(people: "Iterable[Any]") -> Iterator[None]:
    """Run the block, then put every one of ``people``'s income ledgers back as it was (:meth:`IncomeLedger.restore`),
    however the block ends. A projection asked between months (the year's unpaid tax, the cash left after it) runs
    tax computations, which record what they figure on the ledgers; under this the projection is a pure read."""
    ledgers = {}
    for person in people:
        ledger = getattr(person, "income", None)
        if ledger is not None:
            ledgers.setdefault(id(ledger), ledger)
    saved = [(ledger, ledger.snapshot()) for ledger in ledgers.values()]
    try:
        yield
    finally:
        for ledger, snapshot in saved:
            ledger.restore(snapshot)


#: The U.S. pack's income-rule names importable from here too (read lazily, so this module imports no pack).
_LEGACY_NAMES = frozenset(
    {"NET_INVESTMENT_TYPES", "NON_TAXABLE_TYPES", "PREFERENTIAL_TYPES", "US_TAX_CURRENCY", "entry_in_usd"}
)


def __getattr__(name: str) -> Any:
    """The U.S. groupings and dollar helpers under their legacy import path
    (:mod:`life_model.countries.us.income_rules`)."""
    if name in _LEGACY_NAMES:
        from ..countries.us import income_rules

        warn_moved_name(__name__, name, "life_model.countries.us.income_rules")
        return getattr(income_rules, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# A pack's legacy spellings on IncomeLedger (the U.S. ``ordinary_taxable``, ``fica_wages``, ...): its alias table.
accepts_aliases(IncomeLedger)
