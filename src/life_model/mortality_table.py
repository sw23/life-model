# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The mortality-table hook (Plan 38-D4): each country's table of annual death probabilities.

A person's chance of death in a month comes from the table of the country they live in that month (Plan 35 D3:
the mortality table belongs to the country of residence), ``Country.mortality_table``. A table answers
:meth:`MortalityTable.annual_probability`, the probability ``q`` of dying within a year at an age; the person turns
it into a monthly hazard (:func:`monthly_hazard`). A country without a table has no mortality model: its residents'
``q`` is 0 (the validator warns ``no_mortality_table``), and the month's draw is still taken, so the random stream
does not depend on where anyone lives.

:class:`PeriodLifeTable` is a period life table by age and sex, the form the U.S. pack's SSA table
(:mod:`life_model.countries.us.mortality`) and the stub packs use.
"""

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from .people.types import GenderAtBirth

__all__ = ["MortalityTable", "PeriodLifeTable", "monthly_hazard", "mortality_table_for"]


def monthly_hazard(annual_probability: float) -> float:
    """The monthly probability of death equivalent to an annual one: ``1 - (1 - q)^(1/12)``, so twelve
    independent monthly draws die with probability ``q`` over the year."""
    return 1.0 - (1.0 - min(max(annual_probability, 0.0), 1.0)) ** (1 / 12)


@runtime_checkable
class MortalityTable(Protocol):
    """A country's mortality table."""

    #: A short name for the table (``"SSA period life table 2023"``).
    name: str

    def annual_probability(self, age: int, gender: GenderAtBirth) -> float:
        """The probability of dying within a year at ``age`` (whole years) for ``gender``; ``OTHER`` blends."""
        ...


class PeriodLifeTable:
    """A period life table: ``rows`` of ``[age, male q, female q]`` for consecutive ages from 0.

    An age below 0 reads age 0 and an age past the last row reads the last row (close the table at 1.0 so nobody
    outlives it). ``OTHER`` is the average of the male and female rates, so mortality does not silently default to
    one sex.
    """

    def __init__(self, name: str, rows: Sequence[Sequence[float]]):
        self.name = name
        #: The table as given (``[age, male, female]`` rows).
        self.rows = rows
        self._last = len(rows) - 1

    def rate(self, age: int, gender: GenderAtBirth) -> float:
        """The table's ``q`` at ``age`` for ``MALE`` or ``FEMALE`` (anything else reads the female column)."""
        age = 0 if age < 0 else min(age, self._last)
        column = 1 if gender == GenderAtBirth.MALE else 2
        entry = next((x for x in self.rows if x[0] == age), self.rows[-1])
        return entry[column]

    def annual_probability(self, age: int, gender: GenderAtBirth) -> float:
        if gender == GenderAtBirth.OTHER:
            return (self.rate(age, GenderAtBirth.MALE) + self.rate(age, GenderAtBirth.FEMALE)) / 2
        return self.rate(age, gender)

    def __repr__(self) -> str:
        return f"PeriodLifeTable({self.name!r})"


def mortality_table_for(country: str) -> "Any | None":
    """``country``'s mortality table (``Country.mortality_table``), or None for a country without one."""
    from .countries import get_country

    return get_country(country).mortality_table
