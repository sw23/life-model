# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's income in earlier years, as the U.S. programs that look back at it read it.

Medicare's surcharges, the marketplace's estimate of the premium tax credit, the Repayment Assistance Plan and the
education credit's income limit all ask what a year's adjusted gross income was. The filed returns answer
(``USProfile.agi_history``), with two exceptions in a run's first years:

* **A return for part of a year.** A run that starts mid-year files its first return on fewer than twelve months. The
  programs read a full year's income for it (``USProfile.full_year_agi``, recorded with the return).
* **No return yet.** Before the first one is filed, they read a year's income at the current rate
  (:func:`estimated_agi`).

The Repayment Assistance Plan also asks whose return it was, and how many dependents it claimed
(:func:`last_household`).
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from ...tax_system import ReturnHousehold
from .profile import us_profile

if TYPE_CHECKING:
    from ...people.person import Person
    from .filing_unit import USFilingUnit

__all__ = ["agi_by_year", "estimated_agi", "household_of", "last_agi", "last_household"]


def agi_by_year(person: "Person") -> dict[int, float]:
    """A full year's AGI for each year the person filed a return: the return's own, or, for a return on part of a year,
    the year's."""
    record = us_profile(person)
    return {**record.agi_history, **record.full_year_agi}


def _last_filed(person: "Person", year: int) -> int | None:
    """The last year before ``year`` with an AGI on record."""
    return max((filed for filed in agi_by_year(person) if filed < year), default=None)


def last_agi(person: "Person", year: int) -> float:
    """The AGI of the last year before ``year`` the person filed a return for, else :func:`estimated_agi`."""
    filed = _last_filed(person, year)
    return estimated_agi(person) if filed is None else agi_by_year(person)[filed]


def household_of(unit: "USFilingUnit") -> ReturnHousehold:
    """The members and dependents (IRC §152) of ``unit``'s return this year."""
    from .tax.household import dependent_counts

    counts = dependent_counts(unit)
    return ReturnHousehold(tuple(unit.members), counts["ctc"] + counts["other"])


def last_household(person: "Person", year: int) -> ReturnHousehold:
    """The filers and dependents of the return :func:`last_agi` reads, and any child born to the filers since: a birth is
    a reason to have a student loan payment figured again (34 CFR 685.209(l)(6)). Without a return on record (none is
    filed yet, or its AGI was entered by hand), those of the return the person will be on this year."""
    filed = _last_filed(person, year)
    household = None if filed is None else us_profile(person).return_households.get(filed)
    if filed is None or household is None:
        unit = _current_unit(person)
        return ReturnHousehold((person,)) if unit is None else household_of(unit)
    born = sum(filed < child.birth_year <= year for filer in household.filers for child in filer.children)
    return replace(household, dependents=household.dependents + born)


def _current_unit(person: "Person") -> "USFilingUnit | None":
    """The filing unit of the return the person will be on this year (None: no U.S. return)."""
    from ...people.payment_unit import PaymentUnit

    units = PaymentUnit.for_member(person).coordinator.filing_units("US")
    return next((unit.state for unit in units if person in unit.members), None)


def estimated_agi(person: "Person") -> float:
    """A year's AGI at this month's rate of income (:meth:`USFilingUnit.annual_agi
    <life_model.countries.us.filing_unit.USFilingUnit.annual_agi>`), on the return the person will be on: their spouse's
    income is in it when they file jointly.

    While the model runs it is figured once a year, the first time a program asks, so what happens later in the year does
    not change it."""
    from .person_rules import agi

    model = person.model
    record = us_profile(person)
    if record.agi_estimate is not None and record.agi_estimate[0] == model.year:
        return record.agi_estimate[1]
    unit = _current_unit(person)
    amount = agi(person) if unit is None else unit.annual_agi()
    if model.current_stage is not None:
        record.agi_estimate = (model.year, amount)
    return amount
