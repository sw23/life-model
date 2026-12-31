# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. validator's checks of what a household says of the time before its start: a person's year so far
(``people[].year_to_date.us`` and what their IRAs, HSAs and 401(k)s took in), their earlier returns (``tax_history``) and the
state of their Social Security benefit."""

from typing import Any

from ...currency import format_money

__all__ = ["check_before_the_start"]

USD = "USD"
CENT = 0.01


def check_before_the_start(checker: Any) -> None:
    """Each person's year so far, earlier returns and Social Security benefit (the ``run:countries`` check point)."""
    from ...spec.year_to_date import blocks_of

    under_way = blocks_of(checker.spec)
    late = [final.person for final in checker.spec.relationships.final_returns or ()]
    people = [(f"people[{i}]", person) for i, person in enumerate(checker.spec.people)]
    people += [(f"relationships.final_returns[{i}].person", person) for i, person in enumerate(late)]
    for path, person in people:
        if under_way:
            _check_taxes_paid(checker, path, person)
            _check_limits(checker, path, person)
            _check_withdrawals(checker, path, person)
        _check_history(checker, path, person)
    for k, late in enumerate(checker.spec.relationships.widowed or ()):
        if late.us is not None:
            _check_benefit(checker, f"relationships.widowed[{k}].us", late.us)
    for path, person in people:
        for k, entry in enumerate(person.public_pensions):
            if entry.program == "social_security":
                _check_benefit(checker, f"{path}.public_pensions[{k}]", entry)


def _money(amount: float) -> str:
    return format_money(amount, USD, cents=True)


# --- the year so far -----------------------------------------------------------------------------


def _check_taxes_paid(checker: Any, path: str, person: Any) -> None:
    """Taxes are withheld from wages, by an employer there is, and estimates are paid when they are due."""
    from .tax.payments import ESTIMATED_TAX_MONTHS

    block = getattr(person.year_to_date, "us", None)
    if block is None:
        return
    where = f"{path}.year_to_date.us"
    income = person.year_to_date.income or ()
    paid = {job.company: job for _, job in person.wage_jobs if getattr(job.year_to_date, "gross_pay", None)}
    withheld = {one.employer: one for one in block.withheld or ()}
    if len(withheld) < len(block.withheld or ()):
        checker.error(f"{where}.withheld", "an employer is there twice.", "add its amounts up.", "duplicate_entry")
    if withheld and not paid and not any(entry.type == "wages" for entry in income):
        checker.error(
            f"{where}.withheld",
            f"taxes were withheld from {person.name}'s pay, and there is no pay this year: all of it would be refunded.",
            "give the pay: jobs[].year_to_date.gross_pay, or for a job that has ended an entry of type wages in "
            "year_to_date.income.",
            "withheld_without_wages",
        )
    companies = {job.company for _, job in person.wage_jobs}
    unknown = [name for name in withheld if name not in companies]
    for company, job in paid.items():
        withholds = job.payroll is not None and job.payroll.withholding is not None
        if withholds and company not in withheld and unknown:
            checker.error(
                f"{where}.withheld",
                f"{company} withholds taxes and has none withheld this year, while {', '.join(unknown)} has and is not the "
                "company of a job.",
                f"spell the employer as jobs[].company does ({company!r}); a job that has ended may have its own entry beside it.",
                "withheld_by_unknown_employer",
            )
    medicare = sum(one.medicare or 0.0 for one in block.withheld or ())
    if (block.additional_medicare_withheld or 0.0) > medicare + CENT:
        checker.error(
            f"{where}.additional_medicare_withheld",
            f"{_money(block.additional_medicare_withheld)} is more than the Medicare tax withheld, {_money(medicare)}, which it "
            "is a part of.",
            "leave it out: it follows from the pay.",
            "additional_over_medicare",
        )
    for number in sorted(block.estimated_payments or {}):
        due = ESTIMATED_TAX_MONTHS[number - 1]
        if number == 4 or due >= checker.start_month:
            checker.error(
                f"{where}.estimated_payments",
                f"installment {number} is due in month {due}"
                + (" of the next year" if number == 4 else "")
                + f", and the run starts in {checker.start}-{checker.start_month:02d}: the run pays it.",
                "give the installments paid before the start; estimated_payments of the household has those to come.",
                "estimate_after_the_start",
            )


def _is_heir_of_the_year(checker: Any, person: Any) -> bool:
    """Whether the person has what somebody who died this year had."""
    return any(final.settled_by == person.id for final in checker.spec.relationships.final_returns or ())


def _check_limits(checker: Any, path: str, person: Any) -> None:
    """What went into plans, IRAs and HSAs is within the year's limits, and the deferrals are at least the pay stubs'."""
    from ...spec.year_to_date import total_of
    from .accounts import IRA_CATCH_UP_AGE

    figures = getattr(person.year_to_date, "us", None)
    stubs = [job.year_to_date.items or {} for _, job in person.wage_jobs if job.year_to_date is not None]
    on_stubs = sum(items.get("pretax", 0.0) + items.get("roth", 0.0) for items in stubs)
    given = None if figures is None else figures.elective_deferrals
    if given is not None and given < on_stubs - CENT:
        checker.error(
            f"{path}.year_to_date.us.elective_deferrals",
            f"{_money(given)} is less than what the person's pay stubs have, {_money(on_stubs)}.",
            "leave it out, or add the deferrals of a job that has ended to those.",
            "deferrals_below_pay_stubs",
        )
    into: dict[str, float] = {}
    family = False
    for account in person.accounts:
        block = getattr(account, "year_to_date", None)
        group = {"traditional_ira": "IRAs", "roth_ira": "IRAs", "hsa": "HSAs"}.get(account.kind)
        if group is not None and block is not None:
            into[group] = into.get(group, 0.0) + total_of(block.contributed)
        family = family or (account.kind == "hsa" and account.coverage == "family")
    if _is_heir_of_the_year(checker, person):
        into = {}  # (some of it is what somebody who died this year had put in)
    deferrals = max(on_stubs, given or 0.0)
    published = checker.config.model.published_years()
    if (not deferrals and not any(into.values())) or checker.start > published[-1]:
        return  # (the limits of a later year go by the run's inflation)
    birth = int(person.birth[:4]) if person.birth is not None else checker.start - int(person.age)
    age, config = checker.start - birth, checker.config.for_year(checker.start)
    limits = checker.config.tax_year(checker.start)
    ira = limits.limit_ira + (limits.limit_ira_catch_up if age >= IRA_CATCH_UP_AGE else 0)
    hsa = config.accounts.hsa
    of_hsa = (hsa.contribution_limit_family if family else hsa.contribution_limit) + (
        hsa.catch_up_amount if age >= hsa.catch_up_age else 0
    )
    for what, amount, limit in (
        ("elective deferrals", deferrals, config.get_job_401k_contrib_limit(age)),
        ("contributions to IRAs", into.get("IRAs", 0.0), ira),
        ("contributions to HSAs", into.get("HSAs", 0.0), of_hsa),
    ):
        if amount > limit + CENT:
            checker.warn(
                f"{path}.year_to_date",
                f"{person.name}'s {what} this year, {_money(amount)}, are over the limit of {checker.start}, {_money(limit)}: "
                "none are made in the rest of the year, and the tax on an excess is not figured.",
                "check the figures; what was put in for the year before counts for that year.",
                "contributed_over_limit",
            )


def _check_withdrawals(checker: Any, path: str, person: Any) -> None:
    """A withdrawal that met a required minimum is income of the year."""
    income = (None if person.year_to_date is None else person.year_to_date.income) or ()
    named = {entry.item for entry in income}
    if _is_heir_of_the_year(checker, person):
        return  # (somebody who died this year had it, and the income)
    for k, account in enumerate(person.accounts):
        if account.kind not in ("traditional_ira", "401k"):
            continue
        if getattr(account.year_to_date, "minimum_paid", None) and account.id not in named:
            checker.warn(
                f"{path}.accounts[{k}].year_to_date.minimum_paid",
                f"{_money(account.year_to_date.minimum_paid)} was distributed this year, and {person.name}'s income has no "
                "withdrawal from the account: it would not be taxed.",
                "add an entry to year_to_date.income: {type: pretax_distribution, source: rmd, amount: ..., item: the "
                "account's id}; minimum_paid then follows from it.",
                "withdrawal_without_income",
            )


# --- earlier returns and benefits ----------------------------------------------------------------


def _check_history(checker: Any, path: str, person: Any) -> None:
    history = person.tax_history
    if history is None:
        return
    where, seen = f"{path}.tax_history", set()
    for k, filed in enumerate(history.returns or ()):
        if filed.year >= checker.start:
            _after(checker, f"{where}.returns[{k}].year", str(filed.year), "years before the start year")
        if filed.year in seen:
            checker.error(f"{where}.returns[{k}].year", f"{filed.year} is there twice.", "keep one.", "duplicate_entry")
        seen.add(filed.year)
    for k, gift in enumerate(history.charitable_gifts or ()):
        if gift.year >= checker.start:
            _after(checker, f"{where}.charitable_gifts[{k}].year", str(gift.year), "years before the start year")
    for year in history.unrecovered_annuity_basis or {}:
        if year < checker.start:
            checker.error(
                f"{where}.unrecovered_annuity_basis",
                f"{year} is before the start year: that year's return has deducted it.",
                "leave it out.",
                "before_the_start",
            )
    sold = history.last_excluded_home_sale
    if sold is not None and (int(sold[:4]), int(sold[5:])) > (checker.start, checker.start_month):
        _after(checker, f"{where}.last_excluded_home_sale", sold, "a month by the start")
    if history.january_estimate and checker.start_month != 1:
        checker.warn(
            f"{where}.january_estimate",
            f"it is paid in January, and the run starts in {checker.start}-{checker.start_month:02d}: nothing reads it.",
            "leave it out.",
            "january_estimate_after_january",
        )


def _check_benefit(checker: Any, path: str, entry: Any) -> None:
    now = (checker.start, checker.start_month)
    start = getattr(entry, "benefit_start", None)
    if start is not None and (int(start[:4]), int(start[5:])) > now:
        _after(checker, f"{path}.benefit_start", start, "the first month of a benefit already in payment")
    if entry.grace_year is not None and entry.grace_year > checker.start:
        _after(checker, f"{path}.grace_year", str(entry.grace_year), "the year it was used in")
    for name in ("months_charged", "spousal_months_charged"):
        for year, months in (getattr(entry, name, None) or {}).items():
            if months and (year, max(months)) >= now:
                _after(checker, f"{path}.{name}", f"{year}-{max(months):02d}", "months before the start")


def _after(checker: Any, path: str, given: str, wanted: str) -> None:
    from ...spec.validate_year import _after as after

    after(checker, path, given, wanted)
