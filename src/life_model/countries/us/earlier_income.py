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
"""

from typing import TYPE_CHECKING

from .profile import us_profile

if TYPE_CHECKING:
    from ...people.person import Person

__all__ = ["agi_by_year", "estimated_agi", "last_agi"]


def agi_by_year(person: "Person") -> dict[int, float]:
    """A full year's AGI for each year the person filed a return: the return's own, or, for a return on part of a year,
    the year's."""
    record = us_profile(person)
    return {**record.agi_history, **record.full_year_agi}


def last_agi(person: "Person", year: int) -> float:
    """The AGI of the last year before ``year`` the person filed a return for, else :func:`estimated_agi`."""
    history = {filed: amount for filed, amount in agi_by_year(person).items() if filed < year}
    return history[max(history)] if history else estimated_agi(person)


def estimated_agi(person: "Person") -> float:
    """A year's AGI at this month's rate of income (:meth:`USFilingUnit.annual_agi
    <life_model.countries.us.filing_unit.USFilingUnit.annual_agi>`), on the return the person will be on: their spouse's
    income is in it when they file jointly.

    While the model runs it is figured once a year, the first time a program asks, so what happens later in the year does
    not change it."""
    from ...people.payment_unit import PaymentUnit
    from .person_rules import agi

    model = person.model
    record = us_profile(person)
    if record.agi_estimate is not None and record.agi_estimate[0] == model.year:
        return record.agi_estimate[1]
    amount = next(
        (
            unit.state.annual_agi()
            for unit in PaymentUnit.for_member(person).coordinator.filing_units("US")
            if person in unit.members
        ),
        None,
    )
    if amount is None:
        amount = agi(person)
    if model.current_stage is not None:
        record.agi_estimate = (model.year, amount)
    return amount
