# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whether an IRA may take a contribution: its owner's compensation of the year (IRC §219(b)(1)(B) and (c), §408A(c)(2)).

A contribution comes before the year is over, so it is let in while there can be compensation for it
(:func:`may_have_compensation`), and the year end takes out what is over the year's
(:mod:`~life_model.countries.us.tax.household`).

A run that starts within a year does not know what was paid before it, so that year's contributions are not held to the
compensation (:func:`compensation_known`): neither here, nor on the return, nor by the ``contribution_limits`` check.
"""

from .income_rules import ledger_self_employment_income, ledger_wages
from .profile import us_profile

__all__ = ["compensation_known", "may_have_compensation"]


def compensation_known(model, year: "int | None" = None) -> bool:
    """Whether ``model`` simulates all of ``year`` (default: the current one), so that the pay it knows is the year's."""
    return model.months_in_year(year) == 12


def may_have_compensation(person) -> bool:
    """Whether ``person`` has had compensation this year, or a job still to pay some, or the spouse of a joint return has.
    Without any, an IRA takes nothing. True in a year whose compensation is not known (:func:`compensation_known`)."""
    from .tax.federal import FilingStatus

    if not compensation_known(person.model):
        return True
    couple = [person]
    if us_profile(person).filing_status == FilingStatus.MARRIED_FILING_JOINTLY:
        spouse = person.spouse or getattr(person, "deceased_spouse_this_year", None)
        if spouse is not None:
            couple.append(spouse)
    return any(
        ledger_wages(p.income) > 0
        or ledger_self_employment_income(p.income) > 0
        or any(job.pay_months_left() for job in p.jobs)
        for p in couple
    )
