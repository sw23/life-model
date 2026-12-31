# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whether an IRA may take a contribution: its owner's compensation of the year (IRC §219(b)(1)(B) and (c), §408A(c)(2)).

A contribution comes before the year is over, so it is let in while there can be compensation for it
(:func:`may_have_compensation`), and the year end takes out what is over the year's
(:mod:`~life_model.countries.us.tax.household`). While it is there on the strength of an event that does not say what it
does (:func:`hopes_for_compensation`), bills that the cash does not cover take it back before any other retirement money
(:func:`~life_model.countries.us.tax.returned_contributions.take_back_traditional`).

A run that starts within a year does not know what was paid before it, so that year's contributions are not held to the
compensation (:func:`compensation_known`): neither here, nor on the return, nor by the ``contribution_limits`` check.
"""

from .income_rules import ledger_self_employment_income, ledger_wages
from .profile import us_profile

__all__ = ["compensation_known", "hopes_for_compensation", "may_have_compensation"]


def compensation_known(model, year: "int | None" = None) -> bool:
    """Whether ``model`` simulates all of ``year`` (default: the current one), so that the pay it knows is the year's."""
    return model.months_in_year(year) == 12


def may_have_compensation(person) -> bool:
    """Whether ``person``, or the spouse of a joint return, has had compensation this year, has a job still to pay some, or
    may get some from an event scheduled for later in it (:func:`_event_may_bring_pay`). Without any, an IRA takes nothing.
    True in a year whose compensation is not known (:func:`compensation_known`)."""
    model = person.model
    if not compensation_known(model):
        return True
    couple = _on_the_return(person)
    return any(_has_pay(p) for p in couple) or _event_may_bring_pay(couple)


def hopes_for_compensation(person) -> bool:
    """Whether the only compensation there can be for ``person``'s IRA contributions this year is from an event that does not
    say what it does (:func:`_event_may_bring_pay`): there has been no pay, and nothing else is to bring some."""
    if not compensation_known(person.model):
        return False
    couple = _on_the_return(person)
    return not any(_has_pay(p) for p in couple) and not _event_may_bring_pay(couple, unexplained=False)


def _on_the_return(person) -> list:
    """``person``, and the spouse of a joint return."""
    from .tax.federal import FilingStatus

    couple = [person]
    if us_profile(person).filing_status == FilingStatus.MARRIED_FILING_JOINTLY:
        spouse = person.spouse or getattr(person, "deceased_spouse_this_year", None)
        if spouse is not None:
            couple.append(spouse)
    return couple


def _has_pay(person) -> bool:
    """Whether the U.S. taxes pay or business profit ``person`` has had this year, or will have from a job of theirs."""
    if person.model.multi_country:
        from .cross_border import install_views

        install_views([person])
    if ledger_wages(person.income) > 0 or ledger_self_employment_income(person.income) > 0:
        return True
    return any(_taxed_pay(person, job.work_country, month) for job in person.jobs for month in job.pay_months_left())


def _taxed_pay(person, work_country: str, month: int) -> bool:
    """Whether pay for work in ``work_country`` in ``month`` is in the gross income of ``person``: a non-resident alien's
    is only for work in the U.S. (IRC §861(a)(3), §872(a))."""
    if not person.model.multi_country:
        return True
    from ...tax_system import NONRESIDENT
    from .cross_border import US, us_kinds

    return work_country == US or us_kinds(person, person.model.year)[month - 1] is not NONRESIDENT


def _event_may_bring_pay(couple: list, *, unexplained: bool = True) -> bool:
    """Whether an event scheduled for later this year may bring compensation to one of ``couple``: a new job or a severance,
    or a marriage to somebody with pay. An event that does not say what it does (a Python callable) may, for somebody the
    U.S. taxes as a resident or citizen in some month; it is left out without ``unexplained``."""
    from ...account.cash_reserve import CashReserve
    from ...lifeevents import LifeEvents
    from ...people.person import Person

    model = couple[0].model
    partners = []
    for schedule in model.agents:
        if not isinstance(schedule, LifeEvents):
            continue
        for event in schedule.life_events:
            if event.year != model.year or isinstance(getattr(event.event, "__self__", None), CashReserve):
                continue
            source = getattr(event, "spec_source", None)
            people = [arg for arg in event.event_args if isinstance(arg, Person)]
            if source is None:
                if unexplained and any(_taxed_pay(p, "", month) for p in couple for month in range(1, 13)):
                    return True
            elif getattr(source, "action", None) == "change_job":
                if any(p in couple for p in people) and _job_event_pays(source, people[0]):
                    return True
            elif getattr(source, "action", "marry") == "marry" and any(p in couple for p in people):
                # A ``marry`` event, or a marriage of a later year in the spec's ``relationships``.
                partners += [p for p in people if p not in couple]
    if any(_has_pay(p) for p in partners):
        return True
    return bool(partners) and _event_may_bring_pay([*couple, *partners], unexplained=unexplained)


def _job_event_pays(source, person) -> bool:
    """Whether the spec's ``change_job`` event ``source`` pays ``person`` something this year."""
    if source.severance > 0:
        return True
    job = source.new_job
    if job is None:
        return False
    model = person.model
    start = getattr(job, "start_year", None)  # a business has none
    if start is not None and int(str(start)[:4]) > model.year:
        return False
    country = getattr(job, "country", None) or person.residence.country
    return any(_taxed_pay(person, country, month) for month in range(model.month, 13))
