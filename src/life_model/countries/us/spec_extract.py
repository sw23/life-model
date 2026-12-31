# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. extractors of a household spec (the U.S. fragment's ``extractors``): what
:func:`life_model.spec.spec_from_model` writes back for the U.S. parts of a model, the inverse of
:mod:`~life_model.countries.us.spec_builders`. By extraction stage (:data:`~life_model.spec.fragments.EXTRACT_STAGES`):

* ``meta``: the default state (``meta.default_state``), as the source spec gave it;
* ``policy_accounts``: the accounts the standing Roth conversion takes from and puts into;
* ``job``: a W-2 job's payroll deductions and withholding (``jobs[].payroll``);
* ``work``: the person's business (``jobs[]``, ``kind: self_employed``);
* ``accounts``: the 401(k)s, traditional and Roth IRAs, HSAs, inherited pre-tax accounts and 529 plans;
* ``insurance``: a health policy's ACA marketplace coverage (``marketplace``);
* ``healthcare``: Medicare (``healthcare.medicare``);
* ``public_pensions``: the Social Security entry;
* ``person``: the standing Roth conversion (``roth_conversion``), and what earlier returns leave (``tax_history``);
* ``year_to_date``: the taxes the person has paid this year, and what counts toward its limits;
* ``marriage``: the date of a marriage, which Social Security and the HSA limit go by;
* ``widowed``: the late spouses whose Social Security records the person's widow(er)'s benefits are on;
* ``household``: the ``estimated_payments`` entries;
* ``events``: the changes to what goes into a 401(k) whose job has ended, which do nothing.
"""

import math
from dataclasses import asdict
from typing import Any

__all__ = ["EXTRACTORS"]


def _none_if(value: Any, default: Any) -> Any:
    return None if value == default else value


# --- the household ---------------------------------------------------------------------------------


def meta_fields(context: Any) -> dict[str, Any]:
    """``meta.default_state``: the source spec's (a model built outside a spec has none)."""
    src = context.extractor.source_meta
    return {"default_state": src.default_state if src is not None else None}


def household_fields(context: Any) -> dict[str, Any]:
    """``estimated_payments``: the entry of each person who pays them."""
    from .profile import us_record

    paid = []
    for person in context.people:
        record = us_record(person)
        if record is not None and record.estimated_payments is not None:
            last = record.last_year_for_estimates(context.extractor.start)
            paid.append(estimated_payments_spec(record.estimated_payments, context.extractor.pid(person), last))
    return {"estimated_payments": sorted(paid, key=lambda entry: entry.person) or None}


# --- the person ------------------------------------------------------------------------------------


def roth_conversion_accounts(context: Any) -> list:
    """The accounts the standing Roth conversion names (its source and target), so the policy can name them."""
    rc = context.person.roth_conversion_policy
    if rc is None:
        return []
    return [a for a in (rc.source, rc.target) if a is not None]


def person_fields(context: Any) -> dict[str, Any]:
    """The person's standing Roth conversion (``roth_conversion``), and what their earlier returns leave
    (``tax_history``)."""
    from ...spec import schema as s

    history = tax_history(context)
    fields = {} if history is None else {"tax_history": history}
    rc = context.person.roth_conversion_policy
    if rc is None or context.person.is_deceased:
        return fields
    return {
        **fields,
        "roth_conversion": s.RothConversion(
            fill_bracket_pct=rc.fill_bracket_pct,
            amount_annual=rc.amount_annual,
            source=context.item_id(rc.source) if rc.source is not None else None,
            target=context.item_id(rc.target) if rc.target is not None else None,
            until_age=rc.until_age,
        ),
    }


def tax_history(context: Any) -> Any:
    """What the person's earlier U.S. returns leave for later ones, None when they leave nothing."""
    from ...spec import schema as s
    from .profile import us_record

    record, start = us_record(context.person), context.extractor.start
    if record is None:
        return None
    by_year: dict[int, dict[str, float]] = {}
    for name, gifts in (
        ("cash", record.charitable_carryforwards),
        ("property", record.charitable_property_carryforwards),
    ):
        for year, amount in gifts:
            given = by_year.setdefault(year, {"cash": 0.0, "property": 0.0})
            given[name] += amount
    stashed = record.estimated_q4
    history = {
        "returns": earlier_returns(context.person, record, start),
        "paid_during_year": paid_during_year(context),
        "capital_loss": record.capital_loss_carryforward or None,
        "net_operating_loss": record.net_operating_loss_carryforward or None,
        "qualified_business_loss": record.qbi_loss_carryforward or None,
        "minimum_tax_credit": record.amt_credit_carryforward or None,
        "charitable_gifts": [s.CharitableCarryover(year=year, **by_year[year]) for year in sorted(by_year)] or None,
        "unrecovered_annuity_basis": {y: left for y, left in record.unrecovered_annuity_basis.items() if y >= start}
        or None,
        "estate_exemption_used": record.estate_exemption_used or None,
        "last_excluded_home_sale": _ym(record.last_excluded_home_sale),
        "january_estimate": stashed[1] if stashed is not None and stashed[0] == start - 1 else None,
        "american_opportunity_years": {
            child.name: student.aotc_years_claimed
            for child in context.person.children
            if (student := child.country_records.get("US")) is not None and student.aotc_years_claimed
        }
        or None,
    }
    return s.TaxHistory(**history) if any(value is not None for value in history.values()) else None


def paid_during_year(context: Any) -> "str | None":
    """How the person has paid tax during the year, as far as nothing else of the saved household says that they did: from
    then on their returns are settled in April."""
    from .profile import us_record

    person, record = context.person, us_record(context.person)
    if not context.extractor.stepped:
        return None
    withheld = [job for job in person.jobs if getattr(job, "withholding", None) is not None]
    if any(not job.retired for job in withheld):
        return None
    if withheld or record.paid_before_the_run == "withholding":
        return "withholding"
    # (The payments of somebody who died end with them, and the last return is settled in April all the same.)
    estimates = record.tax_payments if record.estimated_payments is None else person.is_deceased
    return "estimates" if estimates else record.paid_before_the_run


#: How many years back a later return, premium or loan payment looks.
LOOKBACK_YEARS = 3


def earlier_returns(person: Any, record: Any, start: int) -> "list | None":
    """The person's returns of the last years, as far as later rules read them."""
    from ...spec import schema as s
    from .earlier_income import agi_by_year

    returns = []
    for year, agi in sorted(agi_by_year(person).items()):
        if not start - LOOKBACK_YEARS <= year < start:
            continue
        filed, household = record.tax_returns.get(year), record.return_households.get(year)
        known = record.earlier_filing_status.get(year)
        status = filed.filing_status if filed is not None else None if known is None else known.name
        last = record.last_year_for_estimates(start) if year == start - 1 else None
        returns.append(
            s.PastReturn(
                year=year,
                agi=agi,
                tax=None if last is None else max(0.0, last[0]),
                filing_status=None if status is None else status.lower(),
                dependents=None if household is None else household.dependents or None,
                retirement_distributions=record.retirement_distribution_history.get(year) or None,
            )
        )
    return returns or None


def public_pensions(context: Any) -> list[Any]:
    """The person's Social Security entry (none without it)."""
    entry = social_security(context)
    return [] if entry is None else [entry]


def social_security(context: Any) -> Any:
    """The person's Social Security entry: the claim age (as written, when a build-time claim event set it), the
    benefit flags and the earnings record (a statement PIA, a synthesized career or the history)."""
    from ...spec.events import is_claim

    person, pid = context.person, context.pid
    ss = person.social_security
    if ss is None or ss.is_survivor_only:
        return None
    claim = ss.withdrawal_start_age
    for record in context.extractor.build_time:
        event = record["event"]
        if is_claim(event) and event.claimed_program == "social_security" and event.person == pid:
            claim = record["previous"]["claim_age"]
    return social_security_entry(ss, claim, context.extractor.start, **context.year_to_date(ss))


def benefit_state(ss: Any) -> dict[str, Any]:
    """What has happened to a claim's benefit so far, as far as anything has: a late start, and the earnings test's months
    and withholding."""

    def by_year(months: list) -> "dict[int, list[int]] | None":
        return {year: sorted(m for y, m in set(months) if y == year) for year in sorted({y for y, _ in months})} or None

    return {
        "benefit_start": _ym(ss.benefit_start or ss.late_start),
        "months_charged": by_year(ss.months_charged),
        "spousal_months_charged": by_year(ss.spousal_months_charged),
        "withholding_due": ss.withholding_due or None,
        "grace_year": ss.grace_year,
    }


def social_security_entry(ss: Any, claim: "float | None", year: int, **fields: Any) -> Any:
    """The entry of the claim ``ss`` with the claim age ``claim``, a statement's benefit in the dollars of ``year`` (of the statement's year when it
    came with its record)."""
    from ...spec import schema as s

    flags = {
        "program": "social_security",
        "spousal_benefit": ss.spousal_benefit,
        "fra_from_birth_year": ss.fra_from_birth_year,
        "earnings_test": ss.earnings_test,
        "survivor_claim_age": ss.survivor_claim_age,
        **benefit_state(ss),
        **fields,
    }
    if ss.pia_override is not None:
        if not ss._statement_history:
            return s.SocialSecurity(claim_age=claim, pia_override_monthly=ss.statement_benefit(year), **flags)
        # The statement as it was given: its estimate is of its own record, and is scaled for the years since.
        history = {income.year: income.amount for income in ss.income_history}
        as_given = ss.statement_year == year and len(history) == len(ss._statement_history)
        return s.SocialSecurity(
            claim_age=claim,
            pia_override_monthly=ss.pia_override,
            statement_year=None if as_given else ss.statement_year,
            earnings_history=history,
            **flags,
        )
    synthesized = getattr(ss, "spec_synthesized_history", None)
    if synthesized is not None and len(ss.income_history) == synthesized[1]:
        return s.SocialSecurity(claim_age=claim, assumed_career_start_age=synthesized[0], **flags)
    history = {income.year: income.amount for income in ss.income_history}
    return s.SocialSecurity(claim_age=claim, earnings_history=history or None, **flags)


def year_to_date_fields(context: Any) -> dict[str, Any]:
    """The U.S. part of the person's ``year_to_date``: the taxes withheld by employer and the estimated tax paid this year,
    and what counts toward the year's limits."""
    from .profile import us_record

    record = us_record(context.person)
    if record is None:
        return {}
    figures = {name: getattr(record, attribute) or None for name, attribute in record.YEAR_FIGURES.items()}
    estimate = record.agi_estimate
    if estimate is not None and estimate[0] == context.extractor.start:
        figures["estimated_agi"] = estimate[1]
    sold = [home for home, year in record.main_homes_sold if year == context.extractor.start]
    figures["main_homes_sold"] = [one for home in sold if (one := context.item_id(home)) is not None] or None
    students = {child.name: child.country_records.get("US") for child in context.person.children}
    figures["education_kept_for_credit"] = {
        name: student.aotc_reserve[1]
        for name, student in students.items()
        if student is not None and student.aotc_reserve[0] == context.extractor.start and student.aotc_reserve[1]
    } or None
    paid = record.tax_payments.get(context.extractor.start)
    if paid is None:
        return figures
    books = {
        "federal": paid.federal_by_employer,
        "federal_on_regular": paid.federal_on_regular_by_employer,
        "social_security": paid.ss_by_employer,
        "medicare": paid.medicare_by_employer,
        "state": paid.state_by_employer,
    }
    employers = dict.fromkeys(employer for book in books.values() for employer in book)
    figures["withheld"] = [
        {"employer": employer, **{name: book.get(employer) for name, book in books.items()}} for employer in employers
    ] or None
    figures["additional_medicare_withheld"] = paid.additional_medicare_withheld or None
    estimated: dict[int, float] = {}
    for installment, amount in paid.estimated:
        estimated[installment + 1] = estimated.get(installment + 1, 0.0) + amount
    figures["estimated_payments"] = estimated or None
    return figures


def widowed(context: Any) -> list[Any]:
    """The ``relationships.widowed`` entry of each late spouse on whose record the person has a widow(er)'s benefit."""
    from ...spec import schema as s

    claim = context.person.social_security
    entries = []
    for benefit in () if claim is None else claim.survivor_benefits:
        deceased, died = benefit.deceased, benefit.death_period
        spouse = deceased.person
        # A claim still to come at the death counts for nothing, and what was to be withheld is the survivor's now.
        age = deceased.withdrawal_start_age
        claimed = None if math.isinf(age) or deceased.entitlement_period > died else age
        ss = social_security_entry(deceased, claimed, died[0], withholding_due=benefit.withholding_due or None)
        entries.append(
            s.Widowed(
                person=context.pid,
                year=died[0],
                month=died[1],
                birth=f"{spouse.birth_year:04d}-{spouse.birth_month:02d}",
                birth_day=spouse.birth_day,
                public_pensions=[ss],
                remarried_until=_ym(benefit.remarried_until or claim.ended_early_marriage(died)),
            )
        )
    return entries


def self_employment(context: Any) -> list[Any]:
    """The person's (first active) self-employed job, as an entry of ``jobs[]``."""
    from ...spec import schema as s

    person, job_ids = context.person, context.job_ids
    job = next((j for j in person.jobs if not j.retired and j.self_employed), None)
    if job is None:
        return []
    receipts_only = job.pay.expenses_annual > 0
    business = s.SelfEmployment(
        kind="self_employed",
        id=job_ids.get(job.unique_id),
        business=job.company,
        net_profit_annual=None if receipts_only else job.salary.base,
        gross_receipts_annual=job.salary.base if receipts_only else None,
        expenses_annual=job.pay.expenses_this_year,
        growth_pct=context.growth(job.salary._yearly_increase_override),
        sstb=job.pay.sstb,
        **context.year_to_date(job),
    )
    return [business]


def healthcare_fields(context: Any) -> dict[str, Any]:
    """``healthcare.medicare``: whether the person has Medicare."""
    return {"medicare": bool(context.person.medicare)}


# --- jobs and insurance ----------------------------------------------------------------------------


def job_fields(context: Any) -> dict[str, Any]:
    """A W-2 job's ``payroll``: its payroll deductions and withholding, when any is set."""
    from ...spec import schema as s

    job = context.item
    payroll = None
    if job.payroll is not None:
        values = asdict(job.payroll)
        values["withholding"] = withholding_spec(job.payroll.withholding)
        if any(values.values()):
            payroll = s.Payroll(**values)
    return {"payroll": payroll}


def insurance_fields(context: Any) -> dict[str, Any]:
    """A health policy's ACA ``marketplace`` coverage, with this year's benchmark premium."""
    from ...spec import schema as s
    from .agents.marketplace import benchmark_premium

    coverage = getattr(context.item.coverage, "marketplace", None)
    if coverage is None:
        return {}
    slcsp = benchmark_premium(context.item)
    return {"marketplace": s.Marketplace(slcsp_monthly=slcsp, advance_monthly=coverage.advance_monthly)}


# --- accounts --------------------------------------------------------------------------------------


def match_tiers(account: Any) -> Any:
    """A 401(k)'s employer match as the spec's tiers; the deprecated ``company_match_percent`` matches that percent of
    every dollar deferred."""
    from ...spec import schema as s

    tiers = account.match_tiers
    if tiers is None and account.company_match_percent:
        tiers = ((account.company_match_percent, 100),)
    return None if tiers is None else [s.MatchTier(match_pct=rate, up_to_pay_pct=width) for rate, width in tiers]


def recent_conversions(roth: Any, year: int) -> "list | None":
    """The conversions still in a Roth IRA that are less than five years old in ``year``."""
    from ...spec import schema as s

    lots = roth.conversions.recent(year)
    return [
        s.RothConversionLot(year=lot.year, amount=lot.amount, taxable=_none_if(lot.taxable, lot.amount)) for lot in lots
    ] or None


def elections_and_match(account: Any) -> dict[str, Any]:
    """The part of a 401(k) that comes from the job offering it: the deferral elections, what counts as plan pay, and the
    employer match with its vesting."""
    return {
        "pretax_contrib_pct": account.pretax_contrib_percent,
        "roth_contrib_pct": account.roth_contrib_percent,
        "after_tax_contrib_pct": account.after_tax_contrib_percent,
        "in_plan_roth_conversion": account.in_plan_roth_conversion,
        "match_tiers": match_tiers(account),
        "bonus_is_plan_pay": account.bonus_is_plan_pay,
        "match_vesting_years": account.match_vesting_years,
        "unvested_match": account.unvested_match or None,
    }


def accounts(context: Any) -> list:
    """The person's U.S. accounts: 401(k)s, traditional and Roth IRAs, HSAs, inherited pre-tax accounts and 529
    plans (an HSA's and a 529's limits and employer contribution omitted at the U.S. config's defaults)."""
    from ...spec import schema as s

    extractor, person, job_ids = context.extractor, context.person, context.job_ids
    cfg = extractor.model.config
    growth, invest, situs, item_id = context.growth, context.invest, context.situs, context.item_id
    out: list = []
    for account in person.all_retirement_accounts:
        job = None if account.job is None else job_ids.get(account.job.unique_id)
        offered = {} if job is None else elections_and_match(account)  # a job that has ended pays nothing in
        out.append(
            s.Job401k(
                kind="401k",
                id=item_id(account),
                job=job,
                pretax_balance=account.pretax_balance,
                roth_balance=account.roth_balance,
                growth_pct=growth(account._growth_rate_override),
                after_tax_balance=account.after_tax_balance or None,
                after_tax_basis=None
                if abs(account.after_tax_basis - account.after_tax_balance) < 0.005
                else account.after_tax_basis,
                roth_basis=account.roth_basis,
                **offered,
                **invest(account),
                **situs(account),
            )
        )
    for account in person.traditional_iras:
        out.append(
            s.TraditionalIRA(
                kind="traditional_ira",
                id=item_id(account),
                balance=account.balance,
                growth_pct=growth(account._growth_rate_override),
                contribution_limit_annual=account._contribution_limit_override,
                nondeductible_basis=account.nondeductible_basis or None,
                **invest(account),
                **situs(account),
            )
        )
    for account in person.roth_iras:
        out.append(
            s.RothIRA(
                kind="roth_ira",
                id=item_id(account),
                balance=account.balance,
                growth_pct=growth(account._growth_rate_override),
                contribution_limit_annual=account._contribution_limit_override,
                contribution_basis=None
                if abs(account.contribution_basis + account.conversion_basis - account.balance) < 0.005
                else account.contribution_basis,
                conversion_basis=account.conversion_basis or None,
                recent_conversions=recent_conversions(account, extractor.start),
                **invest(account),
                **situs(account),
            )
        )
    for account in person.hsas:
        # What an inherited HSA says of coverage was the late spouse's: for the survivor it ended before the spec starts.
        own = account.opened_for is person
        out.append(
            s.HealthSavingsAccount(
                kind="hsa",
                id=item_id(account),
                coverage="family" if own and account.hsa_type.name == "FAMILY" else "individual",
                balance=account.balance,
                growth_pct=growth(account._growth_rate_override),
                employer_contribution_annual=_none_if(
                    account.employer_contribution if own else 0.0,
                    cfg.accounts.hsa.default_employer_contribution,
                ),
                contribution_limit_annual=account.own_override,
                hdhp_start=_ym(account.hdhp_start) if own else None,
                hdhp_end=_ym(account.hdhp_end if own else (extractor.start - 1, 12)),
                basis=None if abs(account.contribution_basis - account.balance) < 0.005 else account.contribution_basis,
                **invest(account),
                **situs(account),
            )
        )
    registries = extractor.model.registries
    for account in registries.inherited_pretax_accounts.get_items(person):
        out.append(
            s.InheritedPretaxAccount(
                kind="inherited_pretax",
                id=item_id(account),
                balance=account.balance,
                decedent_name=account.decedent_name,
                years=account.years_remaining,
                # Once the year's slice is paid, the next one is due when the next year starts.
                first_year=account.next_year if account.next_year > extractor.start else None,
                basis=account.basis or None,
                growth_pct=growth(account._growth_rate_override),
                **invest(account),
                **situs(account),
            )
        )
    for account in registries.inherited_roth_accounts.get_items(person):
        out.append(
            s.InheritedRothAccount(
                kind="inherited_roth",
                id=item_id(account),
                balance=account.balance,
                decedent_name=account.decedent_name,
                years=account.years_remaining,
                growth_pct=growth(account._growth_rate_override),
                **invest(account),
                **situs(account),
            )
        )
    for plan in person.plan_529s:
        plan_cfg = cfg.accounts.plan_529
        beneficiary = None
        if plan.beneficiary is not None:
            beneficiary = getattr(plan.beneficiary, "spec_id", None) or extractor.item_ids.get(id(plan.beneficiary))
        out.append(
            s.Plan529(
                kind="529",
                id=item_id(plan),
                beneficiary=beneficiary,
                balance=plan.balance,
                plan_state=plan.state,
                growth_pct=growth(plan._growth_rate_override),
                contribution_limit_annual=_none_if(plan.annual_contribution_limit, plan_cfg.annual_contribution_limit),
                lifetime_contribution_limit=_none_if(
                    plan.lifetime_contribution_limit, plan_cfg.lifetime_contribution_limit
                ),
                basis=None if abs(plan.total_contributions - plan.balance) < 0.005 else plan.total_contributions,
                **invest(plan),
                **situs(plan),
            )
        )
    return out


# --- engine objects as spec values ---------------------------------------------------------------


def withholding_spec(policy: Any) -> Any:
    """The spec form of a withholding policy (``"w4_default"``, a W-4 or a flat rate), or None."""
    from ...spec import schema as s
    from .tax.payments import W4

    if policy is None:
        return None
    if isinstance(policy, W4):
        if policy == W4():
            return "w4_default"
        return s.Withholding(w4=s.W4Spec(**asdict(policy)))
    return s.Withholding(wages_pct=policy.pct, amount_monthly=policy.amount_monthly)


def estimated_payments_spec(policy: Any, person: str, last_year: "tuple[float, float] | None" = None) -> Any:
    """The ``estimated_payments`` entry of an estimated-payments policy ``person`` (a spec id) pays. ``last_year``: the tax
    and AGI of the return the run filed for the year before, in place of the ones given for the year before the run."""
    from ...spec import schema as s

    quarterly = list(policy.quarterly) if policy.quarterly is not None else None
    if quarterly is not None and len(set(quarterly)) == 1:
        quarterly = quarterly[0]
    prior_tax, prior_agi = last_year or (policy.prior_year_tax, policy.prior_year_agi)
    return s.EstimatedPayments(
        person=person,
        quarterly=quarterly,
        policy=policy.policy,
        # A refund bigger than the tax asks for no payments, as no tax does.
        prior_year_tax=None if prior_tax is None else max(0.0, prior_tax),
        prior_year_agi=prior_agi,
    )


def marriage_fields(context: Any) -> dict[str, Any]:
    """The year of the marriage, and the month of a wedding in the run or of one given with it, when they are known: to a
    spouse's U.S. record, or without a month to a Social Security claim."""
    from .profile import us_record

    claims = [person.social_security for person in (context.person, context.item)]
    records = [us_record(person) for person in (context.person, context.item)]
    for record in records:
        if record is not None and record.marriages and record.marriages[-1][1] is not None:
            year, month = record.marriages[-1][1]
            return {"year": year, "month": month}
    years = [claim.married_in[0] for claim in claims if claim is not None and claim.married_in is not None]
    return {"year": years[0]} if years else {}


def spent_events(context: Any) -> list:
    """The events to come that change or stop the contributions to a 401(k) without a job: nothing pays into one."""
    from ...spec import schema as s

    without_job = {
        account.id
        for person in context.household.people
        for account in person.accounts
        if isinstance(account, s.Job401k) and account.job is None and account.id is not None
    }
    changes = (s.ChangeContributionEvent, s.StopContributionEvent)
    return [event for event in context.household.events if isinstance(event, changes) and event.account in without_job]


#: The U.S. extractors by extraction stage (``SpecFragment.extractors``).
EXTRACTORS = {
    "meta": meta_fields,
    "policy_accounts": roth_conversion_accounts,
    "job": job_fields,
    "work": self_employment,
    "accounts": accounts,
    "insurance": insurance_fields,
    "healthcare": healthcare_fields,
    "public_pensions": public_pensions,
    "person": person_fields,
    "year_to_date": year_to_date_fields,
    "marriage": marriage_fields,
    "widowed": widowed,
    "household": household_fields,
    "events": spent_events,
}


def _ym(month: "tuple[int, int] | None") -> "str | None":
    """A month as the spec writes it (``YYYY-MM``)."""
    return None if month is None else f"{month[0]:04d}-{month[1]:02d}"
