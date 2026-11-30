# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the stub tax systems share: months of residence, connection segments, the year's entries of a member in
a system's currency, a payer's amount in a system's currency, the contributions a system deducts and the detail
lines of a return."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from ...currency import format_money
from ...tax.income import IncomeEntry
from ...tax_system import FilingUnit, Segment, TaxInputs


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
    ``conversion`` (a :class:`~life_model.cross_border.FxConversion`) when given."""
    yield from booked_entries(member, member.income.entries, currency, conversion)
    yield from booked_entries(
        member, (entry for who, entry in inputs.hypothetical if who is member), currency, conversion
    )


def booked_entries(
    member: Any, entries: "Iterable[IncomeEntry]", currency: str, conversion: Any = None
) -> Iterator[Booked]:
    """``entries`` of ``member`` as :func:`booked` gives them: each converted into ``currency`` at the rate of its own
    month (one without a month at the current month's), or by ``conversion`` when given."""
    model = member.model
    fx = model.fx
    year = model.year
    for entry in entries:
        month = entry.month if entry.month is not None else model.month
        if conversion is None:
            amount = entry.amount_in(currency, fx)
        else:
            amount = conversion.amount(entry, currency, fx, year)
        yield Booked(entry, month, amount)
