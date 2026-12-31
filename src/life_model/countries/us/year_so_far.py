# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's U.S. year under way, saved and taken over (``people[].year_to_date.us``).

A pay stub and an account's statement say most of what the year's return and limits need, so that much is figured from them
(:func:`follows`) and need not be given: the deduction of contributions to a traditional IRA or an HSA, the deferrals that
count toward the 402(g) limit, the Additional Medicare Tax within the Medicare tax withheld, and the benefits that a W-2
reports beside the wages. :func:`resume` takes over what a household gives and figures the rest, and :func:`year_to_date`
writes what does not follow."""

from dataclasses import dataclass, field
from typing import Any

from .agents.base import contributions_by_month
from .income_rules import EMPLOYER_HSA_MEMO, US_TAX_CURRENCY

__all__ = ["YearSoFar", "follows", "resume", "year_to_date"]

#: Two amounts closer than this are the same.
_SAME = 1e-6

#: The benefits a W-2 reports in box 10.
DEPENDENT_CARE_MEMO = "dependent_care_benefits"

#: The deductions that contributions bring.
IRA_DEDUCTION, HSA_DEDUCTION = "ira_deduction", "hsa_deduction"


@dataclass
class YearSoFar:
    """What a person's jobs and accounts say of their U.S. year so far (:func:`follows`), in dollars."""

    #: The pre-tax and Roth deferrals of their jobs.
    elective_deferrals: float = 0.0
    #: The Additional Medicare Tax their jobs have withheld.
    additional_medicare: float = 0.0
    #: The deduction for contributions, by the income entries' ``source`` and month.
    deductions: dict[str, dict[int, float]] = field(default_factory=dict)
    #: The ledger's memos (``IncomeLedger.memos``).
    memos: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class PaidLoan:
    """What the last return of somebody who died before the run reads of their student loans."""

    borrower: Any
    interest_paid_this_year: float


def follows(person: Any) -> YearSoFar:
    """What the year so far of ``person``'s jobs, IRAs and HSAs says of their U.S. year."""
    from .tax.returned_contributions import moved_so_far

    model, found = person.model, YearSoFar()
    items: dict[str, float] = {}
    paid = {}
    for job in person.jobs:
        if job.retired or job.jurisdiction.country != "US" or job.currency != US_TAX_CURRENCY:
            continue
        for name, amount in job.year_to_date.items.items():
            items[name] = items.get(name, 0.0) + amount
        if job.withholding is not None:
            paid[id(job.employer_pay)] = job.employer_pay.before().payroll_wages
    found.elective_deferrals = items.get("pretax", 0.0) + items.get("roth", 0.0)
    config = model.year_config
    withholding = config.tax.federal.withholding
    threshold = withholding.additional_medicare_threshold if withholding else 200000
    rate = config.tax.fica.medicare_additional_rate / 100
    found.additional_medicare = sum(max(0.0, wages - threshold) for wages in paid.values()) * rate

    ira: dict[int, float] = {}
    for account in person.traditional_iras:
        _add(ira, moved_so_far(account).get("contributed"))
    hsa: dict[int, float] = {}
    for account in person.hsas:
        _add(hsa, account.contributed_by.get(person.unique_id))
    through_pay = items.get("hsa", 0.0) + items.get("hsa_employer", 0.0)
    if hsa:
        _add(hsa, contributions_by_month(model, through_pay), -1)
    by_employer = hsa.pop(0, 0.0)
    found.deductions = {
        source: months
        for source, contributed in ((IRA_DEDUCTION, ira), (HSA_DEDUCTION, hsa))
        if (months := {month: amount for month, amount in contributed.items() if amount > _SAME})
    }
    memos = {
        DEPENDENT_CARE_MEMO: items.get("fsa", 0.0),
        EMPLOYER_HSA_MEMO: items.get("hsa_employer", 0.0) + by_employer,
    }
    found.memos = {name: amount for name, amount in memos.items() if amount > _SAME}
    return found


def _add(months: dict[int, float], others: "dict[int, float] | None", sign: int = 1) -> None:
    for month, amount in (others or {}).items():
        months[month] = months.get(month, 0.0) + sign * amount


def resume(context: Any) -> None:
    """The U.S. part of the person's ``year_to_date`` (the ``year_to_date`` build stage): the taxes paid so far, and what
    counts toward the year's limits, with what follows from their jobs and accounts."""
    from .income_rules import add_deduction
    from .profile import student_record, us_profile, us_record
    from .tax.payments import payments_for

    person, model = context.person, context.model
    block = getattr(context.spec.year_to_date, "us", None)
    given = {} if block is None else block.figures()
    claim = person.social_security
    if claim is not None and claim.is_survivor_only:  # (one with an entry of their own takes over the year with it)
        late = [one for one in context.builder.spec.relationships.widowed or () if one.person == context.spec.id]
        benefits = [one.us.benefits for one in late if one.us is not None and one.us.benefits]
        claim.resume_year({"benefits": benefits[-1]} if benefits else {})
    record = us_profile(person) if given else us_record(person)
    if record is None:
        return
    known = follows(person)
    figures = {"elective_deferrals": known.elective_deferrals, **given}
    for name, attribute in record.YEAR_FIGURES.items():
        setattr(record, attribute, figures.get(name, 0.0))
    said = {entry.source for entry in person.income.entries}
    for source, months in known.deductions.items():
        for month, amount in months.items() if source not in said else ():
            add_deduction(person.income, amount, source=source, month=month)
    other_amounts = getattr(context.spec.year_to_date, "other_amounts", None) or {}
    for name, amount in known.memos.items():
        if name not in other_amounts:
            person.income.add_memo(name, amount)
    if figures.get("workplace_plan"):
        record.workplace_plan_year = model.year
    if "estimated_agi" in figures:
        record.agi_estimate = (model.year, figures["estimated_agi"])
    items = context.builder.built.items
    record.main_homes_sold += [(items[one], model.year) for one in figures.get("main_homes_sold", ())]
    for child in person.children:
        if child.name in figures.get("education_kept_for_credit", {}):
            student_record(child).aotc_reserve = (model.year, figures["education_kept_for_credit"][child.name])
    if interest := figures.get("student_loan_interest"):
        person.paid_in_last_year.student_loans.append(PaidLoan(person, interest))
    if not any(name in figures for name in ("withheld", "estimated_payments")):
        return
    paid = payments_for(person, model.year)
    for one in figures.get("withheld", ()):
        federal = one.federal or 0.0
        paid.add_withholding(
            one.employer,
            federal=federal,
            federal_on_regular=federal if one.federal_on_regular is None else one.federal_on_regular,
            ss=one.social_security or 0.0,
            medicare=one.medicare or 0.0,
            state=one.state or 0.0,
        )
    additional = min(known.additional_medicare, paid.medicare_withheld)
    paid.additional_medicare_withheld = figures.get("additional_medicare_withheld", additional)
    paid.estimated += [(number - 1, amount) for number, amount in sorted(figures.get("estimated_payments", {}).items())]


def year_to_date(context: Any) -> dict[str, Any]:
    """The ``us`` block of the person's ``year_to_date`` (the ``year_to_date`` extraction stage), when the year has anything
    for it. What follows from their jobs and accounts is taken out of the income and the other amounts written so far
    (``context.item``)."""
    from .profile import us_record

    record = us_record(context.person)
    if record is None:
        return {}
    known = follows(context.person)
    _leave_out_what_follows(context, known)
    figures = {name: value for name, value in _figures(context, record, known).items() if value is not None}
    return {"us": figures} if figures else {}


def _leave_out_what_follows(context: Any, known: YearSoFar) -> None:
    income, others = context.item["income"], context.item["other_amounts"]
    entries = context.person.income.legacy_entries()
    for source in (IRA_DEDUCTION, HSA_DEDUCTION):
        booked: dict[int, float] = {}
        for entry in entries:
            if entry.source == source:
                _add(booked, {entry.month: -entry.amount})
        months = known.deductions.get(source, {})
        if all(abs(booked.get(month, 0.0) - months.get(month, 0.0)) <= _SAME for month in booked.keys() | months):
            income[:] = [entry for entry in income if entry["source"] != source]
        elif not booked:
            income.append({"type": "ordinary", "source": source})  # none, whatever was contributed
    for name in (DEPENDENT_CARE_MEMO, EMPLOYER_HSA_MEMO):
        amount = known.memos.get(name, 0.0)
        if abs(others.get(name, 0.0) - amount) <= _SAME:
            others.pop(name, None)
        elif name not in others:
            others[name] = 0.0


def _figures(context: Any, record: Any, known: YearSoFar) -> dict[str, Any]:
    """The ``us`` block's figures: the taxes withheld by employer and the estimated tax paid this year, and what counts toward
    the year's limits."""
    from .tax.household import active_participant
    from .tax.payments import payments_of

    person, start = context.person, context.extractor.start
    figures = {name: getattr(record, attribute) or None for name, attribute in record.YEAR_FIGURES.items()}
    if abs(record.elective_deferrals_ytd - known.elective_deferrals) <= _SAME:
        figures["elective_deferrals"] = None
    elif not record.elective_deferrals_ytd:
        figures["elective_deferrals"] = 0.0
    if active_participant(person) and not active_participant(person, by_ended_jobs=False):
        figures["workplace_plan"] = True
    if person.is_deceased:
        paid_off = (loan for loan in person.paid_in_last_year.student_loans if loan.borrower is person)
        figures["student_loan_interest"] = sum(loan.interest_paid_this_year for loan in paid_off) or None
    estimate = record.agi_estimate
    if estimate is not None and estimate[0] == start:
        figures["estimated_agi"] = estimate[1]
    sold = [home for home, year in record.main_homes_sold if year == start]
    figures["main_homes_sold"] = [one for home in sold if (one := context.item_id(home)) is not None] or None
    students = {child.name: child.country_records.get("US") for child in person.children}
    figures["education_kept_for_credit"] = {
        name: student.aotc_reserve[1]
        for name, student in students.items()
        if student is not None and student.aotc_reserve[0] == start and student.aotc_reserve[1]
    } or None
    paid = payments_of(person, start)
    books = {
        "federal": paid.federal_by_employer,
        "social_security": paid.ss_by_employer,
        "medicare": paid.medicare_by_employer,
        "state": paid.state_by_employer,
    }
    employers = dict.fromkeys(employer for book in books.values() for employer in book)
    withheld = [
        {"employer": employer, **{name: book.get(employer) for name, book in books.items()}} for employer in employers
    ]
    for one in withheld:
        if one["federal"] and not paid.federal_on_regular_by_employer.get(one["employer"]):
            one["federal_on_regular"] = 0.0
    figures["withheld"] = withheld or None
    additional = paid.additional_medicare_withheld
    if abs(additional - min(known.additional_medicare, paid.medicare_withheld)) > _SAME:
        figures["additional_medicare_withheld"] = additional
    estimated: dict[int, float] = {}
    for installment, amount in paid.estimated:
        estimated[installment + 1] = estimated.get(installment + 1, 0.0) + amount
    figures["estimated_payments"] = estimated or None
    return figures
