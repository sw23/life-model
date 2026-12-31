# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. validator checks that run among the neutral ones (the U.S. fragment's ``SpecFragment.check_points``).

Each runs at the check point where its findings belong (:data:`~life_model.spec.fragments.CHECK_POINTS`) and reads
the U.S. config only when the spec gives it something to check:

* ``run:countries``: every state named (``meta.default_state``, a residency entry or a move in the
  U.S.) needs a state tax pack (``unknown_state``);
* ``person:retirement_age``: the Social Security claim age is not below the earliest (``ss_claim_too_early``);
* ``person:policies``: the standing Roth conversion names a traditional IRA or 401(k) and a Roth IRA of the person, and a
  bracket that exists; an IRA's plan, sweep or dated contribution has a year with compensation; contributions deducted
  since 70½ are of somebody of that age;
  payroll HSA money needs an HSA, employer HSA money is given once, and a health FSA over the year's limit is cut
  to it; the pay-stub items of a job (``payroll``) are of one in the U.S., and its withholding of somebody the U.S. can withhold from
  (``us_payroll_abroad``); a standing Roth conversion is of somebody who can have a U.S. account to convert (``no_us_account``);
* ``person:pensions``: a pension's after-tax contributions with a start before December 1996; Social Security's earnings record (no year before 1978), birth-year full retirement age and
  the spousal benefit;
* ``event``: a ``convert_to_roth`` event's day and accounts; a Social Security claim's person and age; a new job's pay-stub items; an
  ``expatriate`` event is refused (``expatriation_not_modeled``);
* ``run:growth``: the filed records (``actuals``: their lines and references, and withholding or estimated payments
  they show but the spec lacks), a dependent-care FSA with no child under 13 and a child's investment income over
  the Form 8814 limit;
* ``run:children``: a U.S.-connected worker retiring before Medicare without health coverage or Medicare, and an
  SSA statement estimate that assumes work until full retirement age;
* ``model_person:start``, ``model_person:retirement_age``, ``model_job:salary``: a built model's state packs, claim
  ages and 401(k) match and percents.
"""

import math
from collections.abc import Iterable
from typing import Any

from .config import DEFAULT_STATE_KEY

__all__ = ["CHECK_POINTS", "WARNING_CODES"]

US = "US"
SOCIAL_SECURITY = "social_security"
#: The codes of the U.S. warnings, of this module and of :mod:`~life_model.countries.us.validate`, that the neutral validator
#: does not have too (``SpecFragment.warning_codes``).
WARNING_CODES = (
    "actuals_line_table",
    "actuals_outside_run",
    "child_files_own_return",
    "deprecated_match",
    "election_after_revocation",
    "election_without_marriage",
    "estimated_payments_suggested",
    "fbar_fatca_reporting",
    "fsa_over_limit",
    "fsa_without_care",
    "ira_without_compensation",
    "lot_figures_unused",
    "medicare_part_b_gap",
    "no_health_coverage",
    "no_spousal_benefit",
    "pfic_simplified",
    "safe_harbor_without_return",
    "ss_earnings_over_wage_base",
    "ss_estimate_assumes_work",
    "withholding_suggested",
)


def _min_claim_age(checker: Any) -> int:
    """The earliest Social Security claim age (read when a claim is checked)."""
    return checker.config.social_security.min_early_retirement_age


def _ss_path(p: Any, path: str) -> str:
    """The path of the Social Security entry of the spec person ``p`` at ``path``."""
    from ...spec.validate import pension_path

    return pension_path(p, path, SOCIAL_SECURITY)


def _claims_social_security(event: Any) -> bool:
    from ...spec.validate import _claims_social_security as claims

    return claims(event)


# --- run:countries -------------------------------------------------------------------------------


def check_states(checker: Any) -> None:
    """Every state named needs a state tax pack."""
    from ...spec import schema as s

    packs: set[str] = set()

    def check(code: str | None, path: str) -> None:
        if code is None or code == DEFAULT_STATE_KEY:
            return
        if not packs:  # read when a state is named, so a spec without one never loads the U.S. config
            packs.update(checker.config.tax.state.packs)
        if code not in packs:
            checker.error(
                path,
                f"no state tax pack for {code!r}; the engine refuses a state it has no tax pack for.",
                f"use one of {sorted(c for c in packs if c != DEFAULT_STATE_KEY)}, or 'DEFAULT' (a flat "
                "rate on the federal-style base) deliberately.",
                "unknown_state",
            )

    check(checker.spec.meta.default_state, "meta.default_state")
    for i, p in enumerate(checker.spec.people):
        for k, entry in enumerate(p.residency or ()):
            if entry.country in (None, US):  # another country's 'state' is a region-field error (check_residence)
                check(entry.state, f"people[{i}].residency[{k}].state")
    for i, event in enumerate(checker.spec.events):
        if isinstance(event, s.MoveEvent) and event.country in (None, US):
            check(event.state, f"events[{i}].state")


# --- person:retirement_age -----------------------------------------------------------------------


def check_claim_age(checker: Any, index: int, p: Any, path: str) -> None:
    """The Social Security claim age (or the retirement age it defaults to) is not below the earliest; a claim
    by event is checked with the event."""
    ss = p.public_pension(SOCIAL_SECURITY)
    if ss is None:
        return
    claim = ss.claim_age
    source = f"{_ss_path(p, path)}.claim_age"
    if any(_claims_social_security(e) and e.person == p.id for e in checker.spec.events):
        claim = None  # the event's age is checked with the event
    elif claim is None:
        claim, source = p.retirement_age, f"{path}.retirement_age"
    if claim is not None and claim < _min_claim_age(checker):
        earliest = _min_claim_age(checker)
        checker.error(
            source,
            f"Social Security claim age {claim:g} is below {earliest} (core raises).",
            f"set its claim_age to {earliest} or later.",
            "ss_claim_too_early",
        )


# --- person:policies -----------------------------------------------------------------------------


def check_conversion_refs(checker: Any, accounts: dict, source: Any, target: Any, path: str) -> None:
    """A Roth conversion's ``source`` is a traditional IRA or 401(k) and its ``target`` a Roth IRA of the person."""
    if source is not None:
        account = accounts.get(source)
        if account is None or account.kind not in ("traditional_ira", "401k"):
            checker.error(
                f"{path}.source",
                f"{source!r} is not a traditional_ira or 401k of the person",
                code="unknown_reference",
            )
    if target is not None:
        account = accounts.get(target)
        if account is None or account.kind != "roth_ira":
            checker.error(f"{path}.target", f"{target!r} is not a roth_ira of the person", code="unknown_reference")


def check_bracket(checker: Any, p: Any, rate_pct: float | None, path: str, years: "Iterable[int]") -> None:
    """A conversion of ``p`` in each of ``years`` fills one of the brackets of their federal return (``unknown_bracket``), which
    has a top: not the highest. A scenario can give the filing statuses brackets of different rates."""
    if rate_pct is None:
        return
    from .tax.federal import FilingStatus

    def table(year: int, status: Any) -> dict[float, bool]:
        """Each bracket's rate, and whether the bracket has a top."""
        rows = checker.config.for_year(year).get_federal_tax_brackets(status)
        return {float(rate): math.isfinite(high) for _, high, rate in rows}

    def has(rates: dict[float, bool], filled: bool = True) -> bool:
        return any(abs(rate - rate_pct) < 1e-9 for rate, top in rates.items() if top or not filled)

    if all(has(table(year, status)) for year in (checker.start, checker.end) for status in FilingStatus):
        return
    for year in years:
        tables = {status: table(year, status) for status in sorted(_statuses(checker, p, year), key=lambda s: s.value)}
        if any(has(rates) for rates in tables.values()):
            continue
        rates = ", ".join(
            f"{rate:g}" for rate in sorted({r for rates in tables.values() for r, top in rates.items() if top})
        )
        if any(has(rates, filled=False) for rates in tables.values()):
            message = f"{rate_pct:g}% is the top bracket, which has no top to fill to."
        else:
            message = f"there is no {rate_pct:g}% bracket to fill in {year}: the federal ones with a top are {rates}"
            alone = "" if len(tables) > 1 else next(iter(tables)).name.lower().replace("_", " ")
            message += f" (filing status: {alone})." if alone else "."
        fix = f"name one that has a top ({rates}), or convert a yearly amount."
        checker.error(f"{path}.fill_bracket_pct", message, fix, "unknown_bracket")
        return


def _statuses(checker: Any, p: Any, year: int) -> set:
    """The filing statuses the spec person ``p`` can have in ``year``, as far as the spec tells (one too many rather than one
    too few): a joint or separate return while married, and else what the return's own rule
    (:func:`~life_model.countries.us.filing_unit.status_alone`) gives for the children, dependents and deaths there can be."""
    from ...spec import schema as s
    from .filing_unit import status_alone
    from .tax.federal import FilingStatus

    spec = checker.spec
    partners = _spouse_ids(checker, p)
    couple = [checker.people[i] for i in (p.id, *partners) if i in checker.people]
    abroad = any(checker.lived_in(one) != [US] for one in couple)
    found = set()
    if partners:
        joint = bool(_joint_partners(checker, p))
        if joint:
            found.add(FilingStatus.MARRIED_FILING_JOINTLY)
        if abroad or spec.tax_elections or not joint:
            found.add(FilingStatus.MARRIED_FILING_SEPARATELY)
        changes = any(isinstance(event, s.DieEvent | s.DivorceEvent | s.MarryEvent) for event in spec.events)
        if not changes and not abroad and all(one.mortality == "immortal" for one in couple):
            return found
    if abroad:
        found.add(FilingStatus.SINGLE)
    # A spouse's children and dependents can pass to ``p``, and ``p``'s own to a spouse.
    ages = [year - child.birth_year for one in couple for child in one.children if child.birth_year <= year]
    children = {any(age < 24 for age in ages), any(age < 18 for age in ages) and not partners}
    relatives = {False, any(one.dependents for one in couple)}
    deaths = {widowed.year for widowed in spec.relationships.widowed or () if widowed.person == p.id} or {None}
    if partners:
        deaths |= {None, *range(max(checker.start, year - 2), year)}
    return found | {
        status_alone(year, child=child, relative=relative, spouse_death_year=died)
        for child in children
        for relative in relatives
        for died in deaths
    }


def _conversion_years(checker: Any, p: Any) -> range:
    """The years in which the standing Roth conversion of ``p`` converts: up to its ``until_age`` and their death."""
    last = checker.end
    if p.roth_conversion.until_age is not None:
        last = min(last, checker._year_at(p, p.roth_conversion.until_age) - 1)
    if p.mortality == "fixed_age" and p.death_age is not None:
        last = min(last, checker._year_at(p, p.death_age))
    by_id = _events_by_id(checker)
    for event in checker.spec.events:
        if event.action == "die" and event.person == p.id:
            last = min(last, checker.resolve(event.at, event.person, by_id) or last)
    return range(checker.start, last + 1)


def check_policies(checker: Any, index: int, p: Any, path: str) -> None:
    """The standing Roth conversion's accounts, IRA contributions without compensation (:func:`check_ira_compensation`),
    then the payroll checks (:func:`check_payroll`)."""
    rc = p.roth_conversion
    if rc is not None:
        check_converter(checker, p, f"{path}.roth_conversion")
        accounts = checker._person_accounts(p)
        check_conversion_refs(checker, accounts, rc.source, rc.target, f"{path}.roth_conversion")
        check_bracket(checker, p, rc.fill_bracket_pct, f"{path}.roth_conversion", _conversion_years(checker, p))
    check_business_plan(checker, p, path)
    check_deferrals(checker, p, path)
    check_ira_compensation(checker, p, path)
    check_deducted_after_70_half(checker, p, path)
    check_past_returns(checker, p, path)
    check_payroll(checker, p, path)


def check_deducted_after_70_half(checker: Any, p: Any, path: str) -> None:
    """IRA contributions deducted since the age of 70½ (``tax_history.us.ira_deducted_after_70_half``) need somebody of that
    age."""
    from .ira_year import QCD_AGE

    history = None if p.tax_history is None else p.tax_history.us
    if history is None or not history.ira_deducted_after_70_half:
        return
    attained = checker._month(*checker._birth(p)) + round(QCD_AGE * 12)
    if attained // 12 > checker.start:
        checker.error(
            f"{path}.tax_history.us.ira_deducted_after_70_half",
            f"{p.name} is not {QCD_AGE:g} by the end of {checker.start}, so no contribution was deducted at that age.",
            "remove it: contributions deducted before that age do not count.",
            "deducted_before_70_half",
        )


def _past_returns(p: Any) -> list:
    """The spec person's U.S. returns from before the run (``tax_history.us.returns``)."""
    from .spec_builders import past_returns

    return past_returns(p)


def check_past_returns(checker: Any, p: Any, path: str) -> None:
    """The returns from before the run (``tax_history.us.returns``) are of years before it, one a year."""
    seen: set[int] = set()
    for k, filed in enumerate(_past_returns(p)):
        where = f"{path}.tax_history.us.returns[{k}].year"
        if filed.year >= checker.start:
            checker.error(
                where,
                f"{p.name}'s {filed.year} return is of a year of the run, which starts in {checker.start}: the run files it.",
                f"use {checker.start - 1} or an earlier year, or leave it out.",
                "after_the_start",
            )
        elif filed.year in seen:
            checker.error(where, f"{p.name}'s {filed.year} return is there twice.", "keep one.", "duplicate_entry")
        seen.add(filed.year)


#: The kinds that take no more than the year's compensation (IRC §219(b)(1)(B), §408A(c)(2)).
_IRA_KINDS = ("traditional_ira", "roth_ira")


def _year_of(value: Any, default: int) -> int:
    """The year of a year or a ``YYYY-MM`` month; ``default`` when unset."""
    return default if value is None else int(str(value)[:4])


def _work_spans(checker: Any, p: Any) -> "list[tuple[int, int]]":
    """The years, first and last, in which ``p`` can have pay from each job or business: up to the retirement, and from an
    event that starts one on (to the end of the run when it starts after the retirement, which ends only the jobs of the
    time). A job that an event stops counts to its own end."""
    from ...spec import schema as s

    birth_year, birth_month = checker._birth(p)
    retirement = checker._month(birth_year, birth_month) + round(p.retirement_age * 12)
    last = retirement // 12  # the month the retirement age is reached is still paid

    def span(job: Any, first: int, latest: int) -> tuple[int, int]:
        # A business has no first and last month of its own.
        start = _year_of(getattr(job, "start_year", None), first)
        return max(first, start), min(latest, _year_of(getattr(job, "end_year", None), latest))

    spans = [span(job, checker.start, last) for job in p.jobs]
    by_id = _events_by_id(checker)
    for event in checker.spec.events:
        if isinstance(event, s.ChangeJobEvent) and event.person == p.id and event.new_job is not None:
            starts = checker._event_index(event, by_id)
            if starts is not None:
                spans.append(span(event.new_job, starts // 12, checker.end if starts > retirement else last))
    return spans


def _events_by_id(checker: Any) -> dict:
    return {event.id: event for event in checker.spec.events if event.id is not None}


def _joint_partners(checker: Any, p: Any) -> list:
    """Everyone ``p`` is or gets married to, unless the couple files separately for the whole run."""
    spec = checker.spec
    pairs = [tuple(m.spouses) for m in spec.relationships.marriages]
    pairs += [(e.person, e.spouse) for e in spec.events if e.action == "marry"]
    ids = {other for pair in pairs if p.id in pair for other in pair} - {p.id}
    for item in spec.tax_elections or ():
        if item.election == "married_filing_separately" and item.from_ is None and item.until is None:
            if item.person == p.id:
                return []
            ids.discard(item.person)
    return [checker.people[i] for i in ids if i in checker.people]


def check_ira_compensation(checker: Any, p: Any, path: str) -> None:
    """Warn of a contribution plan, a savings sweep or a dated contribution into an IRA that would put nothing in: neither
    the person nor a spouse on a joint return has compensation in any of its years. The year a run starts within is not held
    to the compensation (:mod:`~life_model.countries.us.compensation`), so there the years after it count."""
    from ...spec import schema as s

    accounts = checker._person_accounts(p)

    def is_ira(account_id: Any) -> bool:
        account = accounts.get(account_id)
        return account is not None and account.kind in _IRA_KINDS

    found: list[tuple[str, str, int, int]] = []
    for k, plan in enumerate(p.contribution_plans or ()):
        if plan.profit_pct is None and is_ira(plan.account):
            last = _year_of(plan.end, checker.end)
            if plan.until_age is not None:
                last = min(last, checker._year_at(p, plan.until_age))
            found.append((f"{path}.contribution_plans[{k}]", "the plan", _year_of(plan.start, checker.start), last))
    if p.savings_policy is not None and is_ira(p.savings_policy.sweep_to):
        found.append((f"{path}.savings_policy.sweep_to", "the sweep", checker.start, checker.end))
    for k, event in enumerate(checker.spec.events):
        if isinstance(event, s.ContributeEvent) and event.person == p.id and is_ira(event.account):
            year = checker.resolve(event.at, event.person, _events_by_id(checker))
            if year is not None:
                found.append((f"events[{k}]", "the contribution", year, year))
    if not found:
        return
    spans = [span for who in (p, *_joint_partners(checker, p)) for span in _work_spans(checker, who)]
    whole = checker.start if checker.start_month == 1 else checker.start + 1
    for where, what, first, last in found:
        begins = max(first, checker.start)
        first, last = max(first, whole), min(last, checker.end)
        when = "" if begins == first else f" after {checker.start}"
        if first <= last and not any(start <= last and first <= end for start, end in spans):
            checker.warn(
                where,
                f"{what} puts nothing in the IRA{when}: an IRA takes no more than the year's compensation (wages or business "
                f"profit; a spouse's counts on a joint return), and {p.name} has none in those years.",
                "send the money to a brokerage or bank account, or remove it.",
                "ira_without_compensation",
            )


def check_business_plan(checker: Any, p: Any, path: str) -> None:
    """A business contributes (``contribution_plans[].profit_pct``) to one plan: its solo 401(k) when it has one, else a
    traditional IRA (a SEP), at a rate the law allows."""
    plans = [(k, plan) for k, plan in enumerate(p.contribution_plans or ()) if plan.profit_pct is not None]
    if not plans or p.business is None:
        return
    accounts = checker._person_accounts(p)
    business = p.business[1]
    solo = next((a for a in accounts.values() if a.kind == "401k" and a.job is not None and a.job == business.id), None)
    for n, (k, plan) in enumerate(plans):
        where = f"{path}.contribution_plans[{k}]"
        account = accounts.get(plan.account)
        if n:
            checker.error(f"{where}.profit_pct", "a business contributes to one plan.", "keep one profit_pct entry.")
        if account is None:
            continue  # reported as an unknown reference
        if solo is not None and account is not solo:
            checker.error(
                f"{where}.account",
                f"the business has a solo 401(k), {solo.id!r}, which takes its contributions.",
                f"contribute to {solo.id!r}, or remove it.",
            )
        elif solo is None and account.kind != "traditional_ira":
            checker.error(
                f"{where}.account",
                f"a business does not contribute to a {account.kind} account.",
                "name a traditional_ira (a SEP), or a 401k whose job is the business.",
            )
        limit = checker.config.tax.self_employment.max_plan_rate
        if plan.profit_pct > limit:
            checker.error(f"{where}.profit_pct", f"the plan rate is at most {limit:g} (IRC §404(a)(8)).")


def check_deferrals(checker: Any, p: Any, path: str) -> None:
    """A 401(k) deferral is given once for each bucket: by the account's own percent, or by a contribution plan, which would
    take its place for the whole run."""
    plans = {
        (plan.account, plan.bucket or "pretax"): k
        for k, plan in enumerate(p.contribution_plans or ())
        if plan.profit_pct is None
    }
    for j, account in enumerate(p.accounts):
        if account.kind != "401k" or account.id is None:
            continue
        for bucket in ("pretax", "roth", "after_tax"):
            field, k = f"{bucket}_contrib_pct", plans.get((account.id, bucket))
            if k is not None and getattr(account, field):
                checker.error(
                    f"{path}.accounts[{j}].{field}",
                    f"the deferral is given twice: by the account's {field} and by contribution_plans[{k}], which would "
                    "take its place for the whole run, also in the months outside the plan's own.",
                    f"keep one: remove {field}, or the plan. For a percent that changes later, keep {field} and add a "
                    "change_contribution event.",
                    "deferral_twice",
                )


def check_payroll(checker: Any, p: Any, path: str) -> None:
    """Payroll HSA money needs an HSA; a health FSA over the year's limit is cut to it; employer HSA money is
    entered once; an HSA's HDHP coverage ends no earlier than it starts."""
    has_hsa = any(a.kind == "hsa" for a in p.accounts)
    payroll_employer = any(job.payroll is not None and job.payroll.hsa_employer_annual for _, job in p.wage_jobs)
    for j, account in enumerate(p.accounts):
        if account.kind == "hsa" and account.hdhp_start and account.hdhp_end and account.hdhp_end < account.hdhp_start:
            checker.error(
                f"{path}.accounts[{j}].hdhp_end",
                f"HDHP coverage ends ({account.hdhp_end}) before it starts ({account.hdhp_start}).",
            )
        if account.kind == "hsa" and account.employer_contribution_annual and payroll_employer:
            checker.error(
                f"{path}.accounts[{j}].employer_contribution_annual",
                "employer HSA money is given twice: the account's employer_contribution_annual (a yearly "
                "deposit at each year start) and the job's payroll.hsa_employer_annual (per paycheck) would "
                "both be paid.",
                "keep payroll.hsa_employer_annual (preferred) and remove employer_contribution_annual.",
                "hsa_employer_twice",
            )
    for j, job in p.wage_jobs:
        payroll = job.payroll
        if payroll is None:
            continue
        check_pay_stub(checker, p, job, f"{path}.jobs[{j}]", checker.first_country(p))
        # The year's limit is read only for an FSA election, so other payroll blocks never load the U.S. config.
        fsa_limit = checker.config.tax_year(checker.start).limit_health_fsa if payroll.fsa_annual else None
        if (payroll.hsa_employee_annual or payroll.hsa_employer_annual) and not has_hsa:
            checker.error(
                f"{path}.jobs[{j}].payroll",
                "payroll HSA contributions need an HSA account (kind: hsa).",
                "add {kind: hsa, ...} to the person's accounts.",
                "payroll_hsa_without_hsa",
            )
        if fsa_limit is not None and payroll.fsa_annual > fsa_limit:
            checker.warn(
                f"{path}.jobs[{j}].payroll.fsa_annual",
                f"the health FSA election {payroll.fsa_annual:,.0f} is over the {checker.start} limit "
                f"({fsa_limit:,.0f}); only the limit is excluded from wages.",
                None,
                "fsa_over_limit",
            )


def check_pay_stub(checker: Any, p: Any, job: Any, path: str, home: str) -> None:
    """The items of ``job``'s ``payroll`` are those of a U.S. pay stub (``us_payroll_abroad``): the pre-tax ones (IRC §125, §129,
    §132(f)) come off the pay of a job in the U.S. alone, and the U.S. withholds from such a job or from whoever lives there. ``home`` is
    where ``p`` lives when the job starts, which is its country if it names none."""
    payroll = job.payroll
    country = job.country or home
    if payroll is None or country == US:
        return
    given = [name for name, value in payroll.model_dump().items() if value]
    if US in checker.lived_in(p):
        given = [name for name in given if name != "withholding"]
    if not given:
        return
    checker.error(
        f"{path}.payroll" + (f".{given[0]}" if len(given) == 1 else ""),
        f"{', '.join(given)}: a U.S. pay-stub item, and {p.name}'s job at {job.company} is in {country}, whose payroll has no such "
        "deduction or withholding.",
        "remove it: what an employer in another country withholds follows from the pay, and a premium out of the net pay goes in "
        "the person's spending (or insurance).",
        "us_payroll_abroad",
    )


def _have_us_items(checker: Any) -> "set[str]":
    """The ids of the people with a job, an account or another item in the U.S., of the start or of an event."""
    from ...account.rules import account_kinds

    owners = {f"people[{i}]": p.id for i, p in enumerate(checker.spec.people)}
    owners |= {f"events[{i}]": event.person for i, event in enumerate(checker.spec.events)}
    codes = {kind.code for kind in account_kinds(US)}  # (an IRA is a U.S. account without ``country: US`` too)
    return {
        owners[path.split(".")[0]]
        for path, item, _ in checker._situs_items()
        if item.country == US or (item.country is None and getattr(item, "kind", None) in codes)
    }


def check_converter(checker: Any, p: Any, path: str) -> None:
    """Whoever converts to a Roth account can have a U.S. account to convert (``no_us_account``): they or a spouse live in the U.S. at some
    time in the run, are its citizens or have an item there."""
    couple = {p.id, *_spouse_ids(checker, p)}
    if any(us_connected(checker, checker.people[one]) for one in couple if one in checker.people):
        return
    if not couple.isdisjoint(_have_us_items(checker)):
        return
    checker.error(
        path,
        f"{p.name} has nothing to convert: a Roth conversion moves money from a U.S. traditional IRA or 401(k), and neither they nor a "
        "spouse live in the U.S., are its citizens or have an account there.",
        "remove it.",
        "no_us_account",
    )


# --- person:pensions -----------------------------------------------------------------------------


def check_pensions_and_benefits(checker: Any, index: int, p: Any, path: str) -> None:
    """The checks of this point, in order."""
    check_pension_start(checker, index, p, path)
    check_benefits(checker, index, p, path)


def check_pension_start(checker: Any, index: int, p: Any, path: str) -> None:
    """A pension's after-tax contributions with a ``payout_start`` whose table of payments the model does not have."""
    from ...model import parse_year_month
    from .tax_system import FIRST_SIMPLIFIED_METHOD_MONTH, older_table_message

    for j, account in enumerate(p.accounts):
        if account.kind != "pension" or account.payout_start is None or not account.employee_basis:
            continue
        old = parse_year_month(account.payout_start) < FIRST_SIMPLIFIED_METHOD_MONTH
        if old and (account.country == US or us_connected(checker, p)):
            checker.error(f"{path}.accounts[{j}].payout_start", older_table_message(account.payout_start))


def check_benefits(checker: Any, index: int, p: Any, path: str) -> None:
    """Social Security: an earnings record from 1978 on and within each year's wage base, and an entry for somebody whose
    spouse has one."""
    from .spec_builders import FIRST_EARNINGS_YEAR

    ss = p.public_pension(SOCIAL_SECURITY)
    if ss is None:
        check_no_entry(checker, p, path)
        return
    ss_path = _ss_path(p, path)
    early = sorted(year for year in ss.earnings_history or {} if year < FIRST_EARNINGS_YEAR)
    if early:
        listed = ", ".join(str(year) for year in early)
        checker.error(
            f"{ss_path}.earnings_history",
            f"earnings_history lists {listed}, before {FIRST_EARNINGS_YEAR}: the engine counts Social Security "
            f"credits from yearly earnings, which SSA's rules do only from {FIRST_EARNINGS_YEAR} (earlier credits "
            "were earned per calendar quarter, which a yearly record does not give), so the run would fail.",
            f"remove the years before {FIRST_EARNINGS_YEAR}; with an SSA statement, also give "
            "pia_override_monthly (the statement's benefit), which counts the earlier earnings.",
            "ss_earnings_before_1978",
        )
    over = []
    for year, amount in (ss.earnings_history or {}).items():
        base = checker.config.tax_year(year).ss_wage_base
        if FIRST_EARNINGS_YEAR <= year <= checker.start and amount > base:
            over.append(f"{year} ({amount:,.0f}, limit {base:,.0f})")
    if over:
        listed = ", ".join(over[:3]) + (f" and {len(over) - 3} more" if len(over) > 3 else "")
        checker.warn(
            f"{ss_path}.earnings_history",
            f"earnings_history is over the year's Social Security wage base in {listed}; only the wage base counts "
            "toward the benefit.",
            "use the statement's taxed Social Security earnings, not its Medicare earnings or gross pay.",
            "ss_earnings_over_wage_base",
        )


def check_no_entry(checker: Any, p: Any, path: str) -> None:
    """Warn that somebody without a Social Security entry, but with a spouse who has one, gets no benefit while the spouse
    lives, when they reach the earliest claim age in the run."""
    spouse_ids = _spouse_ids(checker, p)
    spouses = [q.name for q in checker.spec.people if q.id in spouse_ids and q.public_pension(SOCIAL_SECURITY)]
    if not spouses or not us_connected(checker, p):
        return
    earliest = _min_claim_age(checker)
    if checker._year_at(p, earliest) > checker.end:
        return
    checker.warn(
        f"{path}.public_pensions",
        f"{p.name} has no Social Security entry: no benefit of their own is modeled, nor the spousal benefit on "
        f"{spouses[0]}'s record. (A widow(er)'s benefit is paid without one.)",
        "add {program: social_security, claim_age: ...} to the person's public_pensions, with an earnings_history "
        "if they have one.",
        "no_spousal_benefit",
    )


def _spouse_ids(checker: Any, p: Any) -> set[str]:
    """Everyone the person is married to at the start or marries in the run."""
    couples = [m.spouses for m in checker.spec.relationships.marriages]
    couples += [(event.person, event.spouse) for event in checker.spec.events if event.action == "marry"]
    return {pid for couple in couples if p.id in couple for pid in couple} - {p.id}


# --- event ---------------------------------------------------------------------------------------


def check_event(checker: Any, index: int, event: Any, path: str, year: int | None) -> None:
    """A ``convert_to_roth`` event: a bracket fill with a day is in December, its bracket exists, and its accounts are the
    person's. A new job: its pay-stub items (:func:`check_pay_stub`). An ``expatriate`` event: refused. A Social Security claim: the person has an entry for it in ``public_pensions``, and the claim age is not below the earliest."""
    from ...spec import schema as s
    from .spec import EXPATRIATION_NOT_MODELED

    if event.action == "expatriate":
        fix = "remove the event."
        checker.error(path, f"{EXPATRIATION_NOT_MODELED}.", fix, "expatriation_not_modeled")
    if isinstance(event, s.ChangeJobEvent) and isinstance(event.new_job, s.Job) and event.person in checker.people:
        person, starts = checker.people[event.person], checker._event_index(event, _events_by_id(checker))
        home = checker.first_country(person) if starts is None else checker.country_in(person, starts)
        check_pay_stub(checker, person, event.new_job, f"{path}.new_job", home)
    if isinstance(event, s.ConvertToRothEvent):
        if event.person in checker.people:
            check_converter(checker, checker.people[event.person], path)
        if event.at.day is not None and event.fill_bracket_pct is not None and event.at.month != 12:
            checker.error(f"{path}.at.day", "A bracket-fill conversion with a day must be scheduled in December.")
        if event.person in checker.people:
            when = checker.start if year is None else min(max(year, checker.start), checker.end)
            check_bracket(checker, checker.people[event.person], event.fill_bracket_pct, path, (when,))
            check_conversion_refs(
                checker, checker._person_accounts(checker.people[event.person]), event.source, event.target, path
            )
    if _claims_social_security(event):
        person = checker.people.get(event.person)
        if person is not None and person.public_pension(SOCIAL_SECURITY) is None:
            checker.error(
                path,
                f"{person.name} has no Social Security to claim.",
                "add a {program: social_security} entry to the person's public_pensions.",
                "unknown_reference",
            )
        age = checker.claim_age(event, year)
        if age is not None and age < _min_claim_age(checker):
            earliest = _min_claim_age(checker)
            checker.error(
                f"{path}.at",
                f"Social Security claim age {checker.age_text(age)} is below {earliest} (core raises).",
                f"claim at {earliest} or later.",
                "ss_claim_too_early",
            )


# --- run:growth ----------------------------------------------------------------------------------


def check_records(checker: Any) -> None:
    """Who pays estimated tax (:func:`check_estimated_payers`) and what last year's return asks of them
    (:func:`check_last_years_return`), the filed records (:func:`check_actuals`,
    :func:`check_withholding_inputs`), then the tax inputs with a
    surprising treatment (:func:`check_tax_inputs`)."""
    check_estimated_payers(checker)
    check_last_years_return(checker)
    check_actuals(checker)
    check_withholding_inputs(checker)
    check_tax_inputs(checker)


def check_estimated_payers(checker: Any) -> None:
    """Somebody who pays estimates (Form 1040-ES) has a U.S. return to pay them toward: they or a spouse live in the U.S. at
    some time in the run, are its citizens or have a job, an account or another item there (``no_us_return``)."""
    payers = checker.spec.estimated_payments or ()
    if not payers:
        return
    people = checker.spec.people
    tied = {p.id for p in people if us_connected(checker, p)} | _have_us_items(checker)
    for i, entry in enumerate(payers):
        p = checker.people.get(entry.person)
        if p is None or not tied.isdisjoint({p.id, *_spouse_ids(checker, p)}):
            continue
        checker.error(
            f"estimated_payments[{i}]",
            f"{p.name} has no U.S. return to pay estimated tax toward: estimated_payments are the installments of the U.S. "
            "income tax (Form 1040-ES), and neither they nor a spouse live in the U.S., are its citizens or have a job, an "
            "account or a home there.",
            "remove the entry (what is due on another country's return is paid when it is filed), or give the person's "
            "citizenship or residency if they file a U.S. return.",
            "no_us_return",
        )


def joint_at_start(checker: Any) -> list[tuple[int, int]]:
    """The couples, as indexes in ``people``, married when the run starts who file jointly in its first year: neither spouse
    elects separate returns for it."""
    year, spec = checker.start, checker.spec
    separate = {
        item.person
        for item in spec.tax_elections or ()
        if item.election == "married_filing_separately"
        and (item.from_ is None or item.from_ <= year)
        and (item.until is None or year <= item.until)
    }
    index = {p.id: i for i, p in enumerate(spec.people)}
    spouses = checker.start_spouses()
    return [
        (index[a], index[b])
        for a, b in spouses.items()
        if a in index and b in index and index[a] < index[b] and spouses.get(b) == a and separate.isdisjoint((a, b))
    ]


#: Two figures of one return can differ by the rounding of the form to whole dollars.
_ROUNDING = 1.0


def check_last_years_return(checker: Any) -> None:
    """The return of the year before the run (``tax_history.us.returns``), which the first year's estimated tax goes by: the
    joint one of a couple has the same figures on both when both have it (``joint_return_differs``), and a ``safe_harbor`` policy
    needs one (``safe_harbor_without_return``)."""
    people, year = checker.spec.people, checker.start - 1
    found = {
        i: (k, filed) for i, p in enumerate(people) for k, filed in enumerate(_past_returns(p)) if filed.year == year
    }

    def same(one: Any, other: Any) -> bool:
        pairs = ((one.tax, other.tax), (one.agi, other.agi))
        return all(a == b or None not in (a, b) and abs(a - b) <= _ROUNDING for a, b in pairs)

    couples = joint_at_start(checker)
    for a, b in couples:
        if a not in found or b not in found or same(found[a][1], found[b][1]):
            continue
        where, other = (f"people[{i}].tax_history.us.returns[{found[i][0]}]" for i in (b, a))
        checker.error(
            where,
            f"{people[a].name} and {people[b].name} file jointly, and their two entries for {year} ({other} and {where}) differ: "
            "each is the whole of the return the two file on.",
            "give the figures of their joint return on one of the two, or the same on both. If each filed their own for "
            f"{year}, give one entry with both taxes added up and the higher agi.",
            "joint_return_differs",
        )
    for i, entry in enumerate(checker.spec.estimated_payments or ()):
        if entry.policy != "safe_harbor" or entry.person not in checker.people:
            continue
        payer = next(k for k, p in enumerate(people) if p.id == entry.person)
        filers = {payer, *(k for couple in couples if payer in couple for k in couple)}
        filers |= _marry_in_first_year(checker, entry.person)
        if any(k in found and found[k][1].tax is not None for k in filers):
            continue
        name = people[payer].name
        checker.warn(
            f"estimated_payments[{i}]",
            f"a safe_harbor policy pays last year's tax, and {name}'s tax for {year} is not given: it pays nothing in "
            f"{checker.start}.",
            f"add the {year} return to people[{payer}].tax_history.us.returns: {{year: {year}, tax: ..., agi: ...}} (a couple's "
            "joint return on either spouse).",
            "safe_harbor_without_return",
        )


def _marry_in_first_year(checker: Any, pid: str) -> set[int]:
    """The indexes in ``people`` of whom the person ``pid`` marries in the first year of the run."""
    couples = [pair for order, _, pair in checker.weddings() if order and order[0] == checker.start and pid in pair]
    return {i for i, p in enumerate(checker.spec.people) if p.id != pid and any(p.id in pair for pair in couples)}


def check_actuals(checker: Any) -> None:
    """``actuals``: line names exist on that year's forms, and every person/account id resolves."""
    spec = checker.spec
    if not spec.actuals:
        return
    from .reconcile.actuals import LINE_TABLE_YEARS, unknown_lines

    ids = checker.item_ids()
    for year, records in spec.actuals.items():
        base = f"actuals.{year}"
        if year < checker.start or year > checker.end:
            checker.warn(
                base,
                f"actual records for {year} are outside the simulated years {checker.start}-{checker.end}",
                "reconcile a simulated year (start the spec at the year of the records), or run a backtest",
                "actuals_outside_run",
            )
        if not LINE_TABLE_YEARS[0] <= year <= LINE_TABLE_YEARS[-1]:
            checker.warn(
                base,
                f"no Form 1040 line table for {year}; reconcile reads it with the nearest year's line numbers",
                None,
                "actuals_line_table",
            )
        for path, line in unknown_lines(records, year):
            checker.error(
                f"{base}.{path}",
                f"{line!r} is not a line of the {year} forms",
                "use the official line number of that year (docs/reconciliation.md lists them)",
                "unknown_line",
            )
        for collection, items in (("documents", records.documents), ("paystub", records.paystub)):
            for i, item in enumerate(items):
                for name in ("filer", "person"):
                    person = getattr(item, name, None)
                    if person is not None and person not in checker.people:
                        checker.error(
                            f"{base}.{collection}[{i}].{name}", f"unknown person {person!r}", None, "unknown_ref"
                        )
                account = getattr(item, "account", None)
                if account is not None and account not in ids:
                    checker.error(
                        f"{base}.{collection}[{i}].account", f"unknown account id {account!r}", None, "unknown_ref"
                    )
        for account in records.balances:
            if account not in ids:
                checker.error(
                    f"{base}.balances.{account}",
                    f"unknown account or debt id {account!r}",
                    "give the account an 'id' in the spec and use it here",
                    "unknown_ref",
                )


def check_withholding_inputs(checker: Any) -> None:
    """Suggest withholding when the records show it (W-2 box 2) but no job withholds."""
    spec = checker.spec
    if not spec.actuals:
        return
    from .reconcile.actuals import documents_of, models

    withholds = any(
        job.payroll is not None and job.payroll.withholding is not None for p in spec.people for _, job in p.wage_jobs
    )
    estimates = bool(spec.estimated_payments)
    for year, records in spec.actuals.items():
        if not withholds and any(w2.boxes.get("2") for _, w2 in documents_of(records, models().W2)):
            checker.warn(
                f"actuals.{year}.documents",
                "the W-2s show federal tax withheld (box 2) but no job withholds: the model pays the year's "
                "taxes as a December lump, so box 2, the refund and the April settlement cannot reconcile.",
                "set payroll.withholding on the jobs ('w4_default', or the W-4's entries) so withholding, the "
                "refund or balance due and its April settlement are modeled.",
                "withholding_suggested",
            )
        lines = [form.lines for _, form in documents_of(records, models().Form1040)]
        if not estimates and any(line.get("26") for line in lines):
            checker.warn(
                f"actuals.{year}",
                "the return shows estimated tax payments (1040 line 26) but no one pays estimates.",
                "add an estimated_payments entry (quarterly amounts or a policy) for the person who pays them.",
                "estimated_payments_suggested",
            )


def check_tax_inputs(checker: Any) -> None:
    """Warn about tax inputs the engine treats in a way the user may not expect: a dependent-care FSA with no child
    under 13, and a child's investment income over the Form 8814 limit."""
    spec = checker.spec
    children = [child for p in spec.people for child in p.children]
    young = any(0 <= checker.start - child.birth_year < 13 for child in children)
    for p_index, person in enumerate(spec.people):
        for j_index, job in person.wage_jobs:
            if job.payroll is not None and job.payroll.dependent_care_fsa_annual and not young:
                checker.warn(
                    f"people[{p_index}].jobs[{j_index}].payroll.dependent_care_fsa_annual",
                    "A dependent-care FSA with no child under 13 in the household: with no care expenses the "
                    "election is taxable wages (Form 2441 line 26).",
                    "Add the child (children[]), or remove the election.",
                    "fsa_without_care",
                )
        for c_index, child in enumerate(person.children):
            gross = child.interest_annual + child.dividends_annual
            if not gross:
                continue  # nothing to report on Form 8814, so the U.S. config is not read
            params = checker.config.tax_year(checker.start).kiddie_tax
            if params is not None and gross >= 10 * params.base_amount:
                checker.warn(
                    f"people[{p_index}].children[{c_index}]",
                    f"The child's interest and dividends (${gross:,.0f}) are over the Form 8814 limit "
                    f"(${10 * params.base_amount:,.0f}): the child files their own return (Form 8615), which "
                    "the model does not include.",
                    None,
                    "child_files_own_return",
                )


# --- run:children --------------------------------------------------------------------------------


def us_connected(checker: Any, p: Any) -> bool:
    """Whether the spec person's life touches the U.S.: they live in the U.S. at some time in the run, or list a
    U.S. citizenship or green card (without a list their citizenship is their first residence's)."""
    listed = [c if isinstance(c, str) else c.country for c in p.citizenship or ()]
    return US in checker.lived_in(p) or US in listed


def check_retirement_gaps(checker: Any) -> None:
    """Warn when a U.S.-connected worker retiring before Medicare has no health coverage cost before 65 and no
    Medicare after, and when an SSA statement's PIA override (which assumes work until full retirement age) meets
    an earlier retirement without the earnings record that would scale it."""
    from .agents.social_security import full_retirement_age

    medicare_age: int | None = None
    for i, p in enumerate(checker.spec.people):
        path = f"people[{i}]"
        works = bool(p.jobs)
        if works and us_connected(checker, p):
            if medicare_age is None:  # read for a U.S.-connected worker only, so no other spec loads the U.S. config
                medicare_age = checker.config.healthcare.medicare.eligibility_age
            retire_year = checker._year_at(p, p.retirement_age)
            # (retirement_age below the current age with a job is already an error: retirement_before_age)
            if p.age <= p.retirement_age < medicare_age and retire_year <= checker.end:
                care = p.healthcare
                has_policy = any(policy.kind == "health" for policy in p.insurance)
                has_costs = care is not None and (care.medical_costs or care.medical_costs_annual is not None)
                gaps = []
                if not has_policy and not has_costs:
                    gaps.append(
                        f"no health coverage cost from retirement at {p.retirement_age:g} to {medicare_age} "
                        "(payroll premiums stop with the job)"
                    )
                if (care is None or not care.medicare) and checker._year_at(p, medicare_age) <= checker.end:
                    gaps.append(f"no Medicare premiums from {medicare_age}")
                if gaps:
                    checker.warn(
                        f"{path}.healthcare",
                        f"{p.name} retires before Medicare and the spec has " + " and ".join(gaps) + ".",
                        f"add insurance {{kind: health, premium_annual: <quote>, coverage_start_age: "
                        f"{int(p.retirement_age)}, coverage_end_age: {medicare_age - 1}}} for the years before "
                        "Medicare: for ACA marketplace coverage add marketplace: {slcsp_monthly: <benchmark "
                        "premium>, advance_monthly: estimate} (the premium tax credit then offsets the premium "
                        "on the return), or enter a COBRA or retiree plan's premium; and healthcare: "
                        "{medicare: true} from 65 (plus medical_costs: true for out-of-pocket costs); or accept "
                        "it (meta.accepted_warnings: [no_health_coverage]).",
                        "no_health_coverage",
                    )
        ss = p.public_pension(SOCIAL_SECURITY)
        if ss is not None and ss.pia_override_monthly is not None and ss.earnings_history is None and works:
            birth_year = checker._birth(p)[0]
            fra = (
                full_retirement_age(birth_year, checker.config)
                if ss.fra_from_birth_year
                else (checker.config.social_security.normal_retirement_age)
            )
            if p.retirement_age < fra:
                checker.warn(
                    f"{_ss_path(p, path)}.pia_override_monthly",
                    f"the SSA statement's estimate assumes {p.name} keeps working at the latest earnings until "
                    f"full retirement age ({fra:g}), but they retire at {p.retirement_age:g}: the override "
                    "overstates the benefit (a retirement-age change does not move it).",
                    "add earnings_history (the statement's earnings record): the override is then scaled for "
                    "the years not worked; or reduce the override, or accept it (meta.accepted_warnings: "
                    "[ss_estimate_assumes_work]).",
                    "ss_estimate_assumes_work",
                )


# --- a built model ---------------------------------------------------------------------------------


def check_model_state(model: Any, person: Any, path: str, add: Any) -> None:
    """A built person's state needs a state tax pack."""
    from ...spec.validate import ERROR

    state = person.state
    if state is not None and state != DEFAULT_STATE_KEY and state not in model.config.tax.state.packs:
        add(
            ERROR,
            f"{path}.state",
            f"no state tax pack for {state!r}: there is no fallback rate.",
            None,
            "unknown_state",
        )


def check_model_claim_age(model: Any, person: Any, path: str, add: Any) -> None:
    """A built person's Social Security claim age is not below the earliest."""
    from ...spec.validate import ERROR

    ss = person.social_security
    if ss is None:
        return
    min_claim = model.config.social_security.min_early_retirement_age
    if ss.withdrawal_start_age < min_claim:
        add(
            ERROR,
            f"{path}.social_security",
            f"claim age {ss.withdrawal_start_age:g} is below {min_claim}.",
            None,
            "ss_claim_too_early",
        )


def check_model_job(model: Any, job: Any, path: str, add: Any) -> None:
    """A built job's 401(k): the deprecated match percent, and percents that look like fractions."""
    from ...spec.validate import WARNING, _fraction_finding

    account = job.retirement_account
    if account is None:
        return
    if account.company_match_percent:
        pct = account.company_match_percent
        add(
            WARNING,
            f"{path}.retirement_account.company_match_percent",
            f"company_match_percent={pct:g} is deprecated (a {pct:g}% match on each deferred dollar).",
            f"pass match_tiers; a dollar-for-dollar match up to {pct:g}% of pay is match_tiers=[(100, {pct:g})].",
            "deprecated_match",
        )
    for name in ("pretax_contrib_percent", "roth_contrib_percent", "company_match_percent"):
        value = getattr(account, name)
        if 0 < value < 1:
            finding = _fraction_finding(f"{path}.retirement_account.{name}", value)
            add(finding.level, finding.path, finding.message, finding.fix, finding.code)


#: The U.S. checks by check point (``SpecFragment.check_points``).
CHECK_POINTS = {
    "run:countries": check_states,
    "person:retirement_age": check_claim_age,
    "person:policies": check_policies,
    "person:pensions": check_pensions_and_benefits,
    "event": check_event,
    "run:growth": check_records,
    "run:children": check_retirement_gaps,
    "model_person:start": check_model_state,
    "model_person:retirement_age": check_model_claim_age,
    "model_job:salary": check_model_job,
}
