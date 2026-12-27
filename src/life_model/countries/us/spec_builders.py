# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. builders of a household spec (the U.S. fragment's ``account_builders``, ``person_builders`` and
``event_builders``).

* **Account kinds** (:data:`ACCOUNT_BUILDERS`): the 401(k), the traditional and Roth IRAs, the HSA, the 529 plan and
  the inherited pre-tax account, each built from its spec entry when the builder reaches it.
* **Person builders** (:data:`PERSON_BUILDERS`), by build stage (:data:`~life_model.spec.fragments.BUILD_STAGES`):

  * ``person``: the person's ``widowed_year`` and ``estimated_payments``;
  * ``job``: a W-2 job's payroll deductions and withholding (``jobs[].payroll``);
  * ``work``: the self-employment business (``self_employment``), a ``Job(kind="self_employed")``;
  * ``insurance``: a health policy's ACA marketplace coverage (``marketplace``);
  * ``plans``: the SEP IRA of a self-employed job with a plan rate and no solo 401(k);
  * ``healthcare``: Medicare (``healthcare.medicare``);
  * ``public_pensions``: Social Security (its ``public_pensions`` entry), claimed at the age a ``claim_social_security`` event
    (or ``claim_public_pension`` of ``social_security``) gives, else at its ``claim_age``;
  * ``policies``: the standing Roth conversion (``roth_conversion``);
  * ``marriage``: married filing separately (``filing_status: separate``).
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
    return Job401kAccount(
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
        company_match_percent=account.company_match_pct,  # deprecated; the validator warns
        match_tiers=None
        if account.match_tiers is None
        else [(tier.match_pct, tier.up_to_pay_pct) for tier in account.match_tiers],
        bonus_is_plan_pay=account.bonus_is_plan_pay,
        match_vesting_years=account.match_vesting_years,
        **context.investment,
        **context.situs(account),
    )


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
    from .agents.roth_ira import RothIRA

    account = context.account
    return RothIRA(
        context.person,
        balance=account.balance,
        growth_pct=context.growth(account.growth_pct),
        contribution_limit_annual=account.contribution_limit_annual,
        contribution_basis=account.contribution_basis,
        conversion_basis=account.conversion_basis or 0.0,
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
}


# --- the person and their work ---------------------------------------------------------------------


def person_arguments(context: Any) -> dict[str, Any]:
    """``Person``'s U.S. keyword arguments: ``widowed_year`` and ``estimated_payments``."""
    p = context.spec
    return {"widowed_year": p.widowed_year, "estimated_payments": estimated_payments(p.estimated_payments)}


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
    """A sole proprietorship (``self_employment``): ``Job(kind="self_employed")`` whose salary is the gross receipts
    (its SEP IRA is attached once the traditional IRAs exist, :func:`attach_sep_account`)."""
    from ...work.job import Job, Salary

    se = context.spec.self_employment
    if se is None:
        return
    salary = Salary(context.model, base_annual=se.receipts, raise_pct=context.growth(se.growth_pct))
    job = Job(
        context.person,
        company=se.business,
        role="Owner",
        salary=salary,
        kind="self_employed",
        expenses_annual=se.expenses_annual,
        plan_contribution_percent=se.sep_ira_contrib_pct,
        sstb=se.sstb,
    )
    context.register("self_employment", 0, se, job)


def insurance_arguments(context: Any) -> dict[str, Any]:
    """A health policy's ACA marketplace coverage (``marketplace``), when given."""
    coverage = marketplace(context.item.marketplace)
    return {} if coverage is None else {"marketplace": coverage}


def attach_sep_account(context: Any) -> None:
    """Give a self-employed job with a plan rate and no solo 401(k) its SEP IRA: the named ``sep_account``, else the
    person's first traditional IRA, else a new empty one."""
    from .agents.traditional_ira import TraditionalIRA

    p, person, items = context.spec, context.person, context.builder.built.items
    se = p.self_employment
    if se is None:
        return
    job = items[se.id or f"{p.id}.self_employment[0]"]
    if not se.sep_ira_contrib_pct or job.retirement_account is not None:
        return
    if se.sep_account is not None:
        job.sep_account = items[se.sep_account]
    elif person.traditional_iras:
        job.sep_account = person.traditional_iras[0]
    else:
        job.sep_account = TraditionalIRA(person, balance=0.0)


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
    salary = float(person_spec.jobs[0].salary_annual) if person_spec.jobs else 0.0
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
    agent = SocialSecurity(
        person,
        claim_age=claim_age,
        earnings_history=history,
        pia_override_monthly=ss.pia_override_monthly,
        fra_from_birth_year=ss.fra_from_birth_year,
        spousal_benefit=ss.spousal_benefit,
        earnings_test=ss.earnings_test,
    )
    if ss.assumed_career_start_age is not None:
        # Provenance for the extractor: the record was synthesized, not entered.
        agent.spec_synthesized_history = (ss.assumed_career_start_age, len(history))
    return agent


def build_public_pensions(context: Any) -> None:
    """Social Security (the program's ``public_pensions`` entry), claimed at the build-time claim's age when there is one (which it
    takes from ``context.claims``), else at the entry's ``claim_age``."""
    p = context.spec
    missing = object()
    claimed = context.claims.pop((p.id, SOCIAL_SECURITY), missing)
    ss = p.public_pension(SOCIAL_SECURITY)
    if ss is None:
        return
    claim = ss.claim_age if claimed is missing else claimed
    agent = build_social_security(context.builder, context.person, p, ss, claim)
    context.register("public_pensions", p.public_pensions.index(ss), ss, agent)


# --- policies and marriage -------------------------------------------------------------------------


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


def marry(context: Any) -> None:
    """A marriage's filing status: ``separate`` makes both spouses married filing separately (``joint`` is what the
    marriage already gives)."""
    from .profile import us_profile
    from .tax.federal import FilingStatus

    if context.item.filing_status == "separate":
        separate = FilingStatus.MARRIED_FILING_SEPARATELY
        us_profile(context.person).filing_status = us_profile(context.spouse).filing_status = separate


#: The U.S. person builders by build stage (``SpecFragment.person_builders``).
PERSON_BUILDERS = {
    "person": person_arguments,
    "job": job_arguments,
    "work": build_self_employment,
    "insurance": insurance_arguments,
    "plans": attach_sep_account,
    "healthcare": build_medicare,
    "public_pensions": build_public_pensions,
    "policies": attach_roth_conversion,
    "marriage": marry,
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
    from .policies import convert_to_roth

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
    """The estimated tax payments of a spec ``estimated_payments`` block, or None."""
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
