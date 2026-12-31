# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. builders of a household spec (the U.S. fragment's ``account_builders``, ``person_builders`` and
``event_builders``).

* **Account kinds** (:data:`ACCOUNT_BUILDERS`): the 401(k), the traditional and Roth IRAs, the HSA, the 529 plan and
  the inherited pre-tax account, each built from its spec entry when the builder reaches it.
* **Person builders** (:data:`PERSON_BUILDERS`), by build stage (:data:`~life_model.spec.fragments.BUILD_STAGES`):

  * ``person``: the person's ``estimated_payments`` entry of the household;
  * ``job``: a W-2 job's payroll deductions and withholding (``jobs[].payroll``);
  * ``work``: the person's business (``jobs[]``, ``kind: self_employed``), a ``Job`` paying ``BusinessProfit``;
  * ``insurance``: a health policy's ACA marketplace coverage (``marketplace``);
  * ``plans``: the SEP IRA of a self-employed job with a plan rate and no solo 401(k);
  * ``healthcare``: Medicare (``healthcare.medicare``);
  * ``public_pensions``: Social Security (its ``public_pensions`` entry), claimed at the age a ``claim_social_security`` event
    (or ``claim_public_pension`` of ``social_security``) gives, else at its ``claim_age``;
  * ``policies``: the standing Roth conversion (``roth_conversion``) and the person's ``tax_history``;
  * ``year_to_date``: the taxes paid so far in a first year under way, and what counts toward its limits;
  * ``marriage``: the date of a marriage from before the run, for Social Security and the HSA limit.
* **Events** (:data:`EVENT_BUILDERS`): ``convert_to_roth``, a Roth conversion in the event's year.
"""

from typing import Any

__all__ = [
    "ACCOUNT_BUILDERS",
    "EVENT_BUILDERS",
    "FIRST_EARNINGS_YEAR",
    "PERSON_BUILDERS",
    "build_social_security",
    "synthetic_earnings",
]

#: Earliest year a synthesized earnings record may start (SSA quarter-of-coverage table start).
FIRST_EARNINGS_YEAR = 1978

#: The program of the U.S. public pension entry.
SOCIAL_SECURITY = "social_security"


# --- account kinds ---------------------------------------------------------------------------------


def build_401k(context: Any) -> Any:
    """A 401(k) (``kind: 401k``), offered by the job it names (none: an old employer's plan)."""
    from .agents.job401k import Job401kAccount

    account = context.account
    job = context.builder.job_agent(context.spec, account.job)
    built = Job401kAccount(
        job,
        owner=context.person,
        pretax_balance=account.pretax_balance,
        pretax_contrib_pct=account.pretax_contrib_pct,
        roth_balance=account.roth_balance,
        roth_contrib_pct=account.roth_contrib_pct,
        after_tax_balance=account.after_tax_balance or 0.0,
        after_tax_basis=account.after_tax_basis,
        after_tax_contrib_pct=account.after_tax_contrib_pct,
        in_plan_roth_conversion=account.in_plan_roth_conversion,
        roth_basis=account.roth_basis,
        growth_pct=context.growth(account.growth_pct),
        match_tiers=None
        if account.match_tiers is None
        else [(tier.match_pct, tier.up_to_pay_pct) for tier in account.match_tiers],
        bonus_is_plan_pay=account.bonus_is_plan_pay,
        match_vesting_years=account.match_vesting_years,
        **context.investment,
        **context.situs(account),
    )
    built.unvested_match = account.unvested_match or 0.0
    return built


def build_traditional_ira(context: Any) -> Any:
    """A traditional IRA (``kind: traditional_ira``)."""
    from .agents.traditional_ira import TraditionalIRA

    account = context.account
    return TraditionalIRA(
        context.person,
        balance=account.balance,
        growth_pct=context.growth(account.growth_pct),
        contribution_limit_annual=account.contribution_limit_annual,
        nondeductible_basis=account.nondeductible_basis or 0.0,
        **context.investment,
        **context.situs(account),
    )


def build_roth_ira(context: Any) -> Any:
    """A Roth IRA (``kind: roth_ira``)."""
    from .agents.roth_ira import ConversionLot, RothIRA

    account = context.account
    recent = [
        ConversionLot(lot.amount, lot.year, lot.amount if lot.taxable is None else lot.taxable)
        for lot in account.recent_conversions or ()
    ]
    return RothIRA(
        context.person,
        balance=account.balance,
        growth_pct=context.growth(account.growth_pct),
        contribution_limit_annual=account.contribution_limit_annual,
        contribution_basis=account.contribution_basis,
        conversion_basis=account.conversion_basis or 0.0,
        recent_conversions=recent,
        **context.investment,
        **context.situs(account),
    )


def build_hsa(context: Any) -> Any:
    """A health savings account (``kind: hsa``)."""
    from .agents.hsa import HealthSavingsAccount, HSAType

    account = context.account
    return HealthSavingsAccount(
        context.person,
        hsa_type=HSAType.FAMILY if account.coverage == "family" else HSAType.INDIVIDUAL,
        balance=account.balance,
        contribution_limit_annual=account.contribution_limit_annual,
        employer_contribution_annual=account.employer_contribution_annual,
        growth_pct=context.growth(account.growth_pct),
        basis=account.basis,
        hdhp_start=account.hdhp_start,
        hdhp_end=account.hdhp_end,
        **context.investment,
        **context.situs(account),
    )


def build_529(context: Any) -> Any:
    """A 529 plan (``kind: 529``) for the child it names."""
    from .agents.plan529 import Plan529

    account = context.account
    items = context.builder.built.items
    beneficiary = items[account.beneficiary] if account.beneficiary is not None else None
    return Plan529(
        context.person,
        beneficiary=beneficiary,
        balance=account.balance,
        state=account.plan_state,
        growth_pct=context.growth(account.growth_pct),
        contribution_limit_annual=account.contribution_limit_annual,
        lifetime_contribution_limit=account.lifetime_contribution_limit,
        basis=account.basis,
        **context.investment,
        **context.situs(account),
    )


def build_inherited_pretax(context: Any) -> Any:
    """An inherited pre-tax account (``kind: inherited_pretax``)."""
    from .agents.inherited import InheritedPretaxAccount

    account = context.account
    return InheritedPretaxAccount(
        beneficiary=context.person,
        balance=account.balance,
        decedent_name=account.decedent_name,
        years=account.years,
        first_year=account.first_year,
        basis=account.basis or 0.0,
        growth_pct=context.growth(account.growth_pct),
        **context.investment,
        **context.situs(account),
    )


def build_inherited_roth(context: Any) -> Any:
    """An inherited Roth account (``kind: inherited_roth``)."""
    from .agents.inherited import InheritedRothAccount

    account = context.account
    return InheritedRothAccount(
        beneficiary=context.person,
        balance=account.balance,
        decedent_name=account.decedent_name,
        years=account.years,
        first_year=account.first_year,
        growth_pct=context.growth(account.growth_pct),
        **context.investment,
        **context.situs(account),
    )


#: The U.S. account kinds' builders (``SpecFragment.account_builders``).
ACCOUNT_BUILDERS = {
    "401k": build_401k,
    "traditional_ira": build_traditional_ira,
    "roth_ira": build_roth_ira,
    "hsa": build_hsa,
    "529": build_529,
    "inherited_pretax": build_inherited_pretax,
    "inherited_roth": build_inherited_roth,
}


# --- the person and their work ---------------------------------------------------------------------


def build_estimated_payments(context: Any) -> None:
    """The person's entry of the household's ``estimated_payments``."""
    from .profile import us_profile

    paid = next((e for e in context.builder.spec.estimated_payments or () if e.person == context.spec.id), None)
    if paid is not None:
        us_profile(context.person).estimated_payments = estimated_payments(paid)


def build_tax_history(context: Any) -> None:
    """What the person's earlier returns left (``tax_history``)."""
    history = context.spec.tax_history
    if history is None:
        return
    from ...tax_system import ReturnHousehold
    from .profile import student_record, us_profile
    from .tax.federal import FilingStatus

    person, record = context.person, us_profile(context.person)
    for filed in history.returns or ():
        record.agi_history[filed.year] = filed.agi
        if filed.tax is not None:
            record.full_year_tax[filed.year] = filed.tax
        if filed.filing_status is not None:
            record.earlier_filing_status[filed.year] = FilingStatus[filed.filing_status.upper()]
        if filed.retirement_distributions:
            record.retirement_distribution_history[filed.year] = filed.retirement_distributions
        if filed.filing_status == "married_filing_jointly":
            # Filed with today's spouse, or with somebody who is no longer theirs.
            filers = (person, context.builder.start_spouse(context.spec) or object())
        else:
            filers = (person,)
        record.return_households[filed.year] = ReturnHousehold(filers, filed.dependents or 0)
    record.paid_before_the_run = history.paid_during_year
    record.capital_loss_carryforward = history.capital_loss or 0.0
    record.net_operating_loss_carryforward = history.net_operating_loss or 0.0
    record.qbi_loss_carryforward = history.qualified_business_loss or 0.0
    record.amt_credit_carryforward = history.minimum_tax_credit or 0.0
    gifts = history.charitable_gifts or ()
    record.charitable_carryforwards = [(gift.year, gift.cash) for gift in gifts if gift.cash]
    record.charitable_property_carryforwards = [(gift.year, gift.property) for gift in gifts if gift.property]
    record.unrecovered_annuity_basis = dict(history.unrecovered_annuity_basis or {})
    record.estate_exemption_used = history.estate_exemption_used or 0.0
    record.last_excluded_home_sale = _period(history.last_excluded_home_sale)
    if history.january_estimate:
        record.estimated_q4 = (context.model.start_year - 1, history.january_estimate)
    for child in person.children:
        if child.name in (history.american_opportunity_years or {}):
            student_record(child).aotc_years_claimed = history.american_opportunity_years[child.name]


def job_arguments(context: Any) -> dict[str, Any]:
    """A W-2 job's payroll deductions and withholding (``jobs[].payroll``), when any is set."""
    from .payroll_deductions import PayrollDeductions

    job = context.item
    if job.payroll is None or not any(job.payroll.model_dump().values()):
        return {}
    values = job.payroll.model_dump()
    values["withholding"] = withholding(job.payroll.withholding)
    return {"payroll": PayrollDeductions(**values)}


def build_self_employment(context: Any) -> None:
    """A sole proprietorship (``jobs[]``, ``kind: self_employed``): a ``Job`` paying ``BusinessProfit``, whose
    salary is the gross receipts (its plan is attached once the accounts exist, :func:`attach_business_plan`)."""
    from ...work.job import Job, Salary
    from ...work.pay import BusinessProfit

    if context.spec.business is None:
        return
    index, se = context.spec.business
    salary = Salary(context.model, base_annual=se.receipts, raise_pct=context.growth(se.growth_pct))
    pay = BusinessProfit(expenses_annual=se.expenses_annual, sstb=se.sstb)
    job = Job(context.person, company=se.business, salary=salary, pay=pay)
    context.register("jobs", index, se, job)


def insurance_arguments(context: Any) -> dict[str, Any]:
    """A health policy's ACA marketplace coverage (``marketplace``), when given."""
    coverage = marketplace(getattr(context.item, "marketplace", None))
    return {} if coverage is None else {"marketplace": coverage}


def attach_business_plan(context: Any) -> None:
    """Have the person's business contribute to its plan (the ``contribution_plans`` entry with ``profit_pct``): the solo
    401(k) attached to it, or a traditional IRA, which becomes its SEP."""
    p, items = context.spec, context.builder.built.items
    plan = next((plan for plan in p.contribution_plans or () if plan.profit_pct is not None), None)
    if plan is None or p.business is None:
        return
    index, se = p.business
    job, account = items[se.id or f"{p.id}.jobs[{index}]"], items[plan.account]
    job.pay.plan_contribution_percent = plan.profit_pct
    if account is not job.retirement_account:
        job.pay.sep_account = account


# --- healthcare and Social Security ------------------------------------------------------------------


def build_medicare(context: Any) -> None:
    """Medicare (``healthcare.medicare``)."""
    from .agents.medicare import Medicare

    care = context.spec.healthcare
    if care is not None and care.medicare:
        Medicare(context.person)


def synthetic_earnings(builder: Any, person_spec: Any, career_start_age: int) -> list[tuple[int, float]]:
    """A flat real career at the first job's salary (see ``SocialSecurity.assumed_career_start_age``)."""
    from .agents.social_security import get_avg_wage_index

    model = builder.model
    start_year = model.start_year
    years_worked = max(0, int(person_spec.age) - int(career_start_age))
    jobs = person_spec.wage_jobs
    salary = float(jobs[0][1].salary_annual) if jobs else 0.0
    config, economy = model.config, model.economy
    awi_now = get_avg_wage_index(start_year, config, economy=economy)
    # SSA's wage index and quarter-of-coverage tables start in 1951 / 1978; earlier working
    # years are dropped (only very old start ages reach them).
    first_year = max(start_year - years_worked, FIRST_EARNINGS_YEAR)
    history: list[tuple[int, float]] = []
    for year in range(first_year, start_year):
        wage = salary * get_avg_wage_index(year, config, economy=economy) / awi_now
        cap = model.config_for_year(year).tax.fica.social_security_max_income
        history.append((year, round(min(wage, cap), 2)))
    return history


def build_social_security(builder: Any, person: Any, person_spec: Any, ss: Any, claim_age: float | None) -> Any:
    """The person's Social Security agent from their ``public_pensions`` entry ``ss``, claimed from ``claim_age``."""
    from .agents.social_security import SocialSecurity

    if ss.assumed_career_start_age is not None:
        history = synthetic_earnings(builder, person_spec, ss.assumed_career_start_age)
    else:
        history = sorted((ss.earnings_history or {}).items())
    agent = SocialSecurity(person, claim_age=claim_age, earnings_history=history, **benefit_terms(ss))
    set_benefit_state(agent, ss)
    if ss.assumed_career_start_age is not None:
        # Provenance for the extractor: the record was synthesized, not entered.
        agent.spec_synthesized_history = (ss.assumed_career_start_age, len(history))
    return agent


def benefit_terms(ss: Any) -> dict[str, Any]:
    """The terms of the Social Security entry ``ss``, as the claim takes them."""
    return {
        "pia_override_monthly": ss.pia_override_monthly,
        "fra_from_birth_year": ss.fra_from_birth_year,
        "spousal_benefit": ss.spousal_benefit,
        "earnings_test": ss.earnings_test,
        "survivor_claim_age": ss.survivor_claim_age,
        "statement_year": ss.statement_year,
    }


def set_benefit_state(claim: Any, ss: Any) -> None:
    """What has happened to the benefit of ``claim`` by the start, from its entry ``ss``: a late start, and the earnings
    test's months and withholding."""
    claim.benefit_start = _period(ss.benefit_start)
    claim.months_charged = _periods(ss.months_charged)
    claim.spousal_months_charged = _periods(ss.spousal_months_charged)
    claim.withholding_due = ss.withholding_due or 0.0
    claim.grace_year = ss.grace_year


def _period(month: "str | None") -> "tuple[int, int] | None":
    """``YYYY-MM`` as ``(year, month)``."""
    return None if month is None else (int(month[:4]), int(month[5:]))


def _periods(months: "dict[int, list[int]] | None") -> "list[tuple[int, int]]":
    """``{year: [month, ...]}`` as ``(year, month)`` pairs."""
    return [(year, month) for year, listed in (months or {}).items() for month in listed]


def build_survivor_benefits(context: Any) -> None:
    """The widow(er)'s benefits of the person on the records of spouses who died before the run
    (``relationships.widowed[].public_pensions``), with a claim to them alone for somebody without an entry of their own."""
    from .agents.social_security import LateSpouse, LateSpouseClaim
    from .social_security import US_SOCIAL_SECURITY

    person = context.person
    for late in context.builder.spec.relationships.widowed or ():
        ss = next((entry for entry in late.public_pensions or () if entry.program == SOCIAL_SECURITY), None)
        if late.person != context.spec.id or ss is None:
            continue
        spouse = LateSpouse(person, _period(late.birth), late.birth_day, (late.year, late.month or 1))
        history = sorted((ss.earnings_history or {}).items())
        deceased = LateSpouseClaim(spouse, ss.claim_age, earnings_history=history, **benefit_terms(ss))
        set_benefit_state(deceased, ss)
        claim = person.social_security or US_SOCIAL_SECURITY.survivor_claim(person, deceased)
        claim.add_earlier_survivor_benefit(deceased, _period(late.remarried_until))


def build_public_pensions(context: Any) -> None:
    """Social Security (the program's ``public_pensions`` entry), claimed at the build-time claim's age when there is one (which it
    takes from ``context.claims``), else at the entry's ``claim_age``; and the person's widow(er)'s benefits."""
    build_own_social_security(context)
    build_survivor_benefits(context)


def build_own_social_security(context: Any) -> None:
    """The claim of the person's own entry (:func:`build_public_pensions`)."""
    p = context.spec
    missing = object()
    claimed = context.claims.pop((p.id, SOCIAL_SECURITY), missing)
    ss = p.public_pension(SOCIAL_SECURITY)
    if ss is None:
        return
    claim = ss.claim_age if claimed is missing else claimed
    agent = build_social_security(context.builder, context.person, p, ss, claim)
    context.register("public_pensions", p.public_pensions.index(ss), ss, agent)


def note_marriage_date(context: Any) -> None:
    """The date of a marriage that began by the start of the run (``relationships.marriages[]``: ``year`` and ``month``,
    January without one, as for a later one), from which a spousal benefit can start."""
    from .profile import us_record

    year, month = getattr(context.item, "year", None), getattr(context.item, "month", None)
    if year is None or year > context.person.model.start_year:
        return
    for person, spouse in ((context.person, context.spouse), (context.spouse, context.person)):
        record = us_record(person)
        if month is not None and record is not None:
            record.marriages[-1] = (spouse, (year, month))
        claim = person.social_security
        if claim is not None:
            claim.note_marriage((year, month or 1))


# --- policies --------------------------------------------------------------------------------------


def attach_roth_conversion(context: Any) -> None:
    """The standing Roth conversion (``roth_conversion``)."""
    from .policies import RothConversionPolicy

    rc = context.spec.roth_conversion
    if rc is None:
        return
    items = context.builder.built.items
    context.person.roth_conversion_policy = RothConversionPolicy(
        fill_bracket_pct=rc.fill_bracket_pct,
        amount_annual=rc.amount_annual,
        source=items[rc.source] if rc.source is not None else None,
        target=items[rc.target] if rc.target is not None else None,
        until_age=rc.until_age,
    )


def resume_tax_year(context: Any) -> None:
    """The U.S. part of the person's ``year_to_date``: the taxes paid so far, and what counts toward the year's limits."""
    from .profile import student_record, us_profile
    from .tax.payments import payments_for

    block = context.spec.year_to_date
    figures = {} if block is None else block.figures()
    record = us_profile(context.person) if figures else None
    for name, attribute in {} if record is None else record.YEAR_FIGURES.items():
        setattr(record, attribute, figures.get(name, 0.0))
    if "estimated_agi" in figures:
        record.agi_estimate = (context.model.year, figures["estimated_agi"])
    if record is not None:
        items = context.builder.built.items
        record.main_homes_sold += [(items[one], context.model.year) for one in figures.get("main_homes_sold", ())]
    for child in context.person.children:
        if child.name in figures.get("education_kept_for_credit", {}):
            kept = figures["education_kept_for_credit"][child.name]
            student_record(child).aotc_reserve = (context.model.year, kept)
    if not any(name in figures for name in ("withheld", "estimated_payments")):
        return
    paid = payments_for(context.person, context.model.year)
    additional = figures.get("additional_medicare_withheld", 0.0)
    for one in figures.get("withheld", ()):
        paid.add_withholding(
            one.employer,
            federal=one.federal or 0.0,
            federal_on_regular=one.federal_on_regular or 0.0,
            ss=one.social_security or 0.0,
            medicare=one.medicare or 0.0,
            state=one.state or 0.0,
        )
    paid.additional_medicare_withheld = additional
    paid.estimated += [(number - 1, amount) for number, amount in sorted(figures.get("estimated_payments", {}).items())]


def attach_policies(context: Any) -> None:
    """The person's standing Roth conversion and their tax history."""
    attach_roth_conversion(context)
    build_tax_history(context)


#: The U.S. person builders by build stage (``SpecFragment.person_builders``).
PERSON_BUILDERS = {
    "person": build_estimated_payments,
    "job": job_arguments,
    "work": build_self_employment,
    "insurance": insurance_arguments,
    "plans": attach_business_plan,
    "healthcare": build_medicare,
    "public_pensions": build_public_pensions,
    "policies": attach_policies,
    "year_to_date": resume_tax_year,
    "marriage": note_marriage_date,
}


# --- events --------------------------------------------------------------------------------------


def build_convert_to_roth(context: Any) -> list:
    """The ``convert_to_roth`` event: a conversion of ``amount``, or to the top of a bracket, in the event's year. One
    that fills a bracket needs the year's income, so it fires in December, before the year's taxes."""
    event, person = context.event, context.person
    if event.amount is not None:
        what = person.model.format_money(event.amount)
    else:
        what = f"to the top of the {event.fill_bracket_pct:g}% bracket"
    life_event = context.life_event(f"{person.name} converts {what} to Roth", _convert_to_roth, context, person, event)
    if event.fill_bracket_pct is not None:
        life_event.fixed_month = 12
    return [life_event]


def _convert_to_roth(context: Any, person: Any, event: Any) -> None:
    from ...model import Event
    from .policies import convert_to_roth

    if person.is_deceased:
        # An IRA the event names may be the heir's by now: converting it is up to them.
        person.model.event_log.add(Event(f"Roth conversion skipped: {person.name} has died"))
        return
    convert_to_roth(
        person,
        event.amount,
        fill_bracket_pct=event.fill_bracket_pct,
        source=context.item(event.source) if event.source is not None else None,
        target=context.item(event.target) if event.target is not None else None,
    )


#: The U.S. event builders by action (``SpecFragment.event_builders``).
EVENT_BUILDERS = {"convert_to_roth": build_convert_to_roth}


# --- spec values as engine objects ---------------------------------------------------------------


def withholding(value: Any) -> Any:
    """The withholding policy of a spec ``payroll.withholding``."""
    from .tax.payments import W4, FlatWithholding

    if value is None or value == "w4_default":
        return value
    if value.w4 is not None:
        return W4(**value.w4.model_dump())
    return FlatWithholding(pct=value.wages_pct, amount_monthly=value.amount_monthly)


def estimated_payments(value: Any) -> Any:
    """The estimated tax payments of a spec ``estimated_payments`` entry, or None."""
    from .tax.payments import EstimatedPayments

    if value is None:
        return None
    quarterly = tuple(value.quarterly) if isinstance(value.quarterly, list) else value.quarterly
    return EstimatedPayments(
        quarterly=quarterly,
        policy=value.policy,
        prior_year_tax=value.prior_year_tax,
        prior_year_agi=value.prior_year_agi,
    )


def marketplace(value: Any) -> Any:
    """The ACA marketplace coverage of a spec ``marketplace`` block, or None."""
    from .tax.ptc import MarketplaceCoverage

    if value is None:
        return None
    return MarketplaceCoverage(slcsp_monthly=value.slcsp_monthly, advance_monthly=value.advance_monthly)
