# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the stub tax systems share: months of residence, connection segments, and the year's entries of a member in
a system's currency."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from ...tax.income import IncomeEntry
from ...tax_system import FilingUnit, Segment, TaxInputs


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


def booked(member: Any, unit: FilingUnit, inputs: TaxInputs, currency: str) -> Iterator[Booked]:
    """``member``'s entries for the year so far, then their hypothetical additions in ``inputs``, each converted into
    ``currency`` at the rate of its own month (a hypothetical one, without a month, at the current month's)."""
    model = member.model
    fx = model.fx
    for entry in member.income.entries:
        month = entry.month if entry.month is not None else model.month
        yield Booked(entry, month, entry.amount_in(currency, fx))
    for who, entry in inputs.hypothetical:
        if who is member:
            month = entry.month if entry.month is not None else model.month
            yield Booked(entry, month, entry.amount_in(currency, fx))
