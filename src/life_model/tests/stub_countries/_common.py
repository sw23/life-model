# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the stub tax systems share: months of residence, connection segments, the year's entries of a member in
a system's currency, a payer's amount in a system's currency, the contributions a system deducts, the detail
lines of a return, and the cost levels (:data:`STUB_COST_LEVELS`, through :class:`StubConfigModel`)."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from ...config.models import CostLevels, CountryConfigModel
from ...cross_border import entries_for
from ...currency import format_money
from ...tax.income import IncomeEntry
from ...tax_system import FilingUnit, Segment, TaxInputs

#: The stub countries' cost levels, in each one's currency: the packaged U.S. numbers (childcare 12,000, school
#: age 8,000 and college 28,000 a year; long-term care 114,975 a year; a funeral 8,300 and a final-year medical
#: multiplier of 2), so a stub child or death costs, in the stub's currency, what a U.S. one costs in dollars.
STUB_COST_LEVELS = CostLevels.model_validate(
    {
        "children": {
            "childcare_annual_cost": 12000,
            "school_age_annual_cost": 8000,
            "college_annual_cost": 28000,
            "college_start_age": 18,
            "college_years": 4,
            "adult_age": 18,
        },
        "long_term_care": {
            "start_age": 65,
            "hazard_bands": [
                {"max_age": 74, "annual_hazard": 0.01},
                {"max_age": 84, "annual_hazard": 0.04},
                {"max_age": 200, "annual_hazard": 0.12},
            ],
            "annual_cost": 114975,
            "mean_duration_years": 1.33,
            "settings": [
                {"name": "home_care", "annual_cost": 80080, "entry_share": 0.29, "mortality_multiplier": 1.0},
                {
                    "name": "assisted_living",
                    "annual_cost": 74400,
                    "entry_share": 0.28,
                    "mortality_multiplier": 1.0,
                    "spending_offset_pct": 55.1,
                },
                {"name": "nursing_home", "entry_share": 0.43, "mortality_multiplier": 2.5, "spending_offset_pct": 70.5},
            ],
        },
        "end_of_life": {"funeral_cost": 8300, "final_year_medical_multiplier": 2.0},
    }
)


class StubConfigModel(CountryConfigModel):
    """A stub country's config: no sections of its own, only its cost levels (:data:`STUB_COST_LEVELS`)."""

    def cost_levels(self) -> CostLevels:
        return STUB_COST_LEVELS


def deductible_contributions(member: Any, system: Any, year: int) -> float:
    """The year's contributions to ``member``'s registered accounts of the kinds ``system`` deducts (its treatment's
    ``contribution_deductible``), in the system's currency at this month's rate."""
    total = 0.0
    fx = member.model.fx
    for account in member.registered_accounts:
        if not account.contributions_ytd:
            continue
        treatment = system.treatment(account.kind, member, year)
        if treatment is None or not treatment.contribution_deductible:
            continue
        amount = account.contributions_ytd
        if account.currency != system.currency:
            amount = fx.convert(amount, account.currency, system.currency)
        total += amount
    return total


def in_system_currency(system: Any, payer: Any, amount: float) -> float:
    """``amount`` in ``payer``'s currency (a job's pay, an account's, a pension's) in ``system``'s currency at this
    month's rate (a payer without a currency pays in the system's)."""
    currency = getattr(payer, "currency", None) or system.currency
    if currency == system.currency:
        return amount
    return payer.model.fx.convert(amount, currency, system.currency)


def money_lines(currency: str, items: "list[tuple[str, float]]") -> list[str]:
    """``explain()`` detail lines, ``- <label>: <amount>``, for the items that are not zero."""
    return [f"- {label}: {format_money(amount, currency)}" for label, amount in items if abs(amount) >= 0.005]


def resident_months(person: Any, year: int, country: str) -> frozenset[int]:
    """The months of ``year`` ``person`` lives in ``country``."""
    return frozenset(m for m in range(1, 13) if person.residence_at(year, m).country == country)


def segments(kinds: "list[Any]") -> list[Segment]:
    """Twelve monthly connection kinds (None: not connected) as segments of consecutive equal kinds."""
    found = []
    start = 1
    for month in range(2, 14):
        if month == 13 or kinds[month - 1] is not kinds[start - 1]:
            if kinds[start - 1] is not None:
                found.append(Segment(kinds[start - 1], start, month - 1))
            start = month
    return found


@dataclass(frozen=True)
class Booked:
    """One income entry of a member as a stub system sees it: the month it belongs to and its amount in the system's
    currency."""

    entry: IncomeEntry
    month: int
    amount: float


def booked(member: Any, unit: FilingUnit, inputs: TaxInputs, currency: str, conversion: Any = None) -> Iterator[Booked]:
    """``member``'s entries for the year so far, then their hypothetical additions in ``inputs``, each converted into
    ``currency`` at the rate of its own month (a hypothetical one, without a month, at the current month's), or by
    ``conversion`` (a :class:`~life_model.cross_border.FxConversion`) when given; each is what ``unit``'s system
    taxes of it (:meth:`~life_model.tax.income.IncomeEntry.taxable_for`)."""
    yield from booked_entries(
        member, entries_for(unit.system, member.income.entries, member.model), currency, conversion, unit.system
    )
    yield from booked_entries(
        member, (entry for who, entry in inputs.hypothetical if who is member), currency, conversion, unit.system
    )


def booked_entries(
    member: Any,
    entries: "Iterable[IncomeEntry]",
    currency: str,
    conversion: Any = None,
    country: "str | None" = None,
) -> Iterator[Booked]:
    """``entries`` of ``member`` as :func:`booked` gives them: each converted into ``currency`` at the rate of its own
    month (one without a month at the current month's), or by ``conversion`` when given. With ``country``, an entry
    each system excludes its own part of (a pension recovering its basis) is what that country's system taxes of it:
    its gross less that system's part."""
    model = member.model
    fx = model.fx
    year = model.year
    for entry in entries:
        month = entry.month if entry.month is not None else model.month
        excluded = country is not None and entry.attributes is not None and "excluded" in entry.attributes
        field = "gross" if excluded else "amount"
        if conversion is None:
            amount = entry.amount_in(currency, fx, field=field)
        else:
            amount = conversion.amount(entry, currency, fx, year, field=field)
        if excluded and entry.gross:
            amount *= entry.taxable_for(country) / entry.gross
        yield Booked(entry, month, amount)
