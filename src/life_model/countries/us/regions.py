# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. region packs: state income tax behind the U.S. tax system.

A U.S. state is a region pack of the U.S. tax system. The packs keep their format
(:class:`~life_model.countries.us.config.StateTaxPack`, year-keyed in ``countries/us/data/financial_defaults.yaml``) and
their computation (:mod:`life_model.tax.state`); this module is the U.S. pack's side of them:

* :data:`STATE_STATUS_KEYS` / :func:`status_keys`: which of a pack's filing-status tables a U.S. federal
  filing status reads (a pack's tables are keyed by federal status, with fallbacks);
* :func:`region_packs`: the state packs that apply to a U.S. return this year (the head's states of
  residence, with their months), which :meth:`USTaxSystem.region_packs
  <life_model.countries.us.tax_system.USTaxSystem.region_packs>` answers the neutral layer with;
* :func:`state_tax_detail`: a return's state tax, a full-year return or the part-year returns of a year with
  more than one state of residence (:func:`state_allocations`);
* :func:`warn_if_mixed_states`: the warning when spouses who pay together declare different states (the whole
  return files in the head's state).

There is no general region-pack format: another country's regional tax (a Canadian province's ON428) is its own
code behind its own tax system, which answers :meth:`~life_model.tax_system.TaxSystem.region_packs` its own way.
"""

import warnings
from typing import TYPE_CHECKING

from ...tax.income import IncomeType

if TYPE_CHECKING:
    from ...tax.federal import FilingStatus
    from ...tax.state import StateHousehold, StateTaxDetail
    from ...tax_system import RegionPack
    from .filing_unit import USFilingUnit

__all__ = [
    "STATE_STATUS_KEYS",
    "region_packs",
    "state_allocations",
    "state_tax_detail",
    "status_keys",
    "warn_if_mixed_states",
]

#: State-pack filing-status key of each federal status, with the fallbacks tried in order.
STATE_STATUS_KEYS = {
    "SINGLE": ("single",),
    "MARRIED_FILING_JOINTLY": ("married_filing_jointly", "single"),
    "HEAD_OF_HOUSEHOLD": ("head_of_household", "single"),
    "MARRIED_FILING_SEPARATELY": ("married_filing_separately", "single"),
    # A qualifying surviving spouse files with the joint schedule where a state has one.
    "QUALIFYING_SURVIVING_SPOUSE": ("married_filing_jointly", "single"),
}


def status_keys(filing_status: "FilingStatus") -> tuple[str, ...]:
    """The pack table keys ``filing_status`` reads, in the order tried (``single`` for an unknown status)."""
    return STATE_STATUS_KEYS.get(filing_status.name, ("single",))


# The pack computation. Imported as a module (its names are read when called): ``tax.state`` reads the status keys
# above, so either module may be imported first.
from ...tax import state as _state_tax


def _states_in_year(unit: "USFilingUnit", year: int) -> "list[str | None]":
    head = unit.members[0]
    return head.states_in_year(year) if hasattr(head, "states_in_year") else [unit.state]


def region_packs(unit: "USFilingUnit", year: int) -> "list[RegionPack]":
    """The state packs that apply to ``unit``'s return for ``year``: one per state the head lived in, in the order
    lived in, with the months lived there (a return files in the head's state, part-year when the head moves).
    Each record's ``pack`` is the resolved :class:`~life_model.countries.us.config.StateTaxPack`."""
    from ...tax_system import RegionPack

    head = unit.members[0]
    states = unit.config.tax.state
    codes = _states_in_year(unit, year)
    if len(set(codes)) <= 1:
        months = {unit.state: tuple(range(1, 13))}
    else:
        months: dict = {}
        for month in range(1, 13):
            months.setdefault(head.state_at(year, month), []).append(month)
    return [
        RegionPack("US", states.resolve_state_code(code), tuple(lived), states.get_pack(code, year))
        for code, lived in months.items()
    ]


def state_allocations(
    unit: "USFilingUnit", year: int, states: "list[str | None]", additional_income: float
) -> "dict[str | None, dict[IncomeType, float]]":
    """The members' income by the head's state of residence in the month it was booked (a part-year year)."""
    head = unit.members[0]
    allocations: dict[str | None, dict[IncomeType, float]] = {}
    for code in states:
        allocations.setdefault(code, {income_type: 0.0 for income_type in IncomeType})
    allocations.setdefault(unit.state, {income_type: 0.0 for income_type in IncomeType})
    for member in unit.members:
        for month, totals in member.income.totals_by_type_and_month().items():
            code = head.state_at(year, month) if month is not None else unit.state
            bucket = allocations.setdefault(code, {income_type: 0.0 for income_type in IncomeType})
            for income_type, amount in totals.items():
                bucket[income_type] += amount
    allocations[unit.state][IncomeType.PRETAX_DISTRIBUTION] += additional_income
    return allocations


def state_tax_detail(
    unit: "USFilingUnit",
    year: int,
    totals: "dict[IncomeType, float]",
    legacy_agi: float,
    household: "StateHousehold",
    *,
    additional_income: float = 0.0,
    additional_preferential: float = 0.0,
    additional_short_term: float = 0.0,
) -> "StateTaxDetail":
    """``unit``'s state tax for ``year`` from the return's income ``totals`` (prospective amounts included) and
    the federal figures the packs read (``legacy_agi``, the ``DEFAULT`` flat-rate base; ``household``).

    A year in which the head lived in more than one state files part-year returns: each income entry belongs to
    the head's state in the month it was booked, and each state taxes its share by the income-ratio method
    (:func:`~life_model.tax.state.part_year_state_tax_detail`). Prospective amounts being sized (a December
    draw) belong to the December state.
    """
    states = _states_in_year(unit, year)
    head = unit.members[0]
    if head.model.multi_country and any(not _lives_in_the_us(head, year, month) for month in range(1, 13)):
        prospective = (additional_income, additional_preferential, additional_short_term)
        return _abroad_state_tax_detail(unit, year, states, legacy_agi, household, prospective)
    if len(set(states)) > 1:
        allocations = state_allocations(unit, year, states, additional_income)
        allocations[unit.state][IncomeType.LONG_TERM_CAPITAL_GAIN] += additional_preferential
        allocations[unit.state][IncomeType.SHORT_TERM_CAPITAL_GAIN] += additional_short_term
        return _state_tax.part_year_state_tax_detail(
            allocations,
            unit.filing_status,
            legacy_agi,
            unit.config,
            household=household,
            final_state=unit.config.tax.state.resolve_state_code(unit.state),
        )
    return _state_tax.state_income_tax_detail(
        totals, unit.filing_status, unit.state, legacy_agi, unit.config, household=household
    )


#: The allocation key of the months lived outside the U.S. (a U.S. month without a state is keyed None, the default
#: state's).
_ABROAD = "abroad"


def _lives_in_the_us(person, year: int, month: int) -> bool:
    """Whether ``person``'s residence in ``year``-``month`` is in the U.S. (with a state or without one)."""
    return person.residence_at(year, month).country == "US"


def _region_key(person, year: int, month: int) -> "str | None":
    """The allocation key of ``month``: the state lived in (None: the U.S. without a state), or :data:`_ABROAD`."""
    return person.state_at(year, month) if _lives_in_the_us(person, year, month) else _ABROAD


def _abroad_state_tax_detail(unit, year, states, legacy_agi, household, prospective) -> "StateTaxDetail":
    """The state tax of a year the head lived outside the U.S. in some months: no state taxes the income of those
    months; each state the head lived in taxes its share by the part-year method; none at all for a year lived
    wholly abroad. Prospective amounts belong to the current month's state.

    The states do not take the foreign earned income exclusion (as California does not), so its adjustment is left
    out. The income the U.S. return adds at the year's end for a U.S. person (a foreign fund's mark-to-market
    inclusion, a foreign account's growth, an exchange gain) accrued over the year: a twelfth belongs to each month's
    state."""
    from .cross_border import EXCLUSION_SOURCE, YEAR_END_SOURCES

    if not states:
        return _state_tax.StateTaxDetail(
            state="", method="abroad", income=0.0, subtractions=0.0, deduction=0.0, taxable_income=0.0,
            flat_rate=None, brackets=(), tax=0.0,
        )  # fmt: skip
    head = unit.members[0]
    allocations: dict = {code: {income_type: 0.0 for income_type in IncomeType} for code in states}
    allocations.setdefault(_ABROAD, {income_type: 0.0 for income_type in IncomeType})

    def add(month: int, income_type: IncomeType, amount: float) -> None:
        bucket = allocations.setdefault(_region_key(head, year, month), {t: 0.0 for t in IncomeType})
        bucket[income_type] += amount

    for member in unit.members:
        for entry in member.income.legacy_entries():
            if entry.source == EXCLUSION_SOURCE:
                continue
            if entry.source in YEAR_END_SOURCES:
                for month in range(1, 13):
                    add(month, entry.income_type, entry.amount / 12)
                continue
            add(entry.month if entry.month is not None else head.model.month, entry.income_type, entry.amount)
    now = allocations.setdefault(_region_key(head, year, head.model.month), {t: 0.0 for t in IncomeType})
    for income_type, amount in zip(
        (IncomeType.PRETAX_DISTRIBUTION, IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN),
        prospective,
        strict=True,
    ):
        now[income_type] += amount
    return _state_tax.part_year_state_tax_detail(
        allocations,
        unit.filing_status,
        legacy_agi,
        unit.config,
        household=household,
        final_state=unit.config.tax.state.resolve_state_code(states[-1]),
        untaxed=(_ABROAD,),
    )


def warn_if_mixed_states(members) -> None:
    """Warn once (per head, per run) when ``members`` (a payment unit's) declare differing U.S. states.

    The unit taxes the whole combined income in the head's state, and which spouse is the head depends on
    construction order — make that visible instead of silently varying. Only U.S. regions are compared:
    ``Person.state`` is None while a member lives outside the U.S. (spouses in different countries are a
    validator error, not a mixed-state unit). Called from the payment unit's constructor (through
    :meth:`USTaxSystem.on_payment_unit <life_model.countries.us.tax_system.USTaxSystem.on_payment_unit>`), whose
    caller the warning points at.
    """
    head = members[0]
    declared = {m.state for m in members if m.state is not None}
    if len(declared) > 1 and not getattr(head, "_warned_mixed_state_unit", False):
        head._warned_mixed_state_unit = True
        warnings.warn(
            f"TaxUnit members declare different states ({sorted(declared)}); the whole unit is "
            f"taxed in the head's state '{head.state}'. Which member is the head follows "
            "construction order — multi-state filing is not modeled.",
            UserWarning,
            stacklevel=4,
        )
