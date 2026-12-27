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
* ``accounts``: the 401(k)s, traditional and Roth IRAs, HSAs, inherited pre-tax accounts and 529 plans;
* ``insurance``: a health policy's ACA marketplace coverage (``marketplace``);
* ``healthcare``: Medicare (``healthcare.medicare``);
* ``public_pensions``: the Social Security entry;
* ``person``: ``widowed_year``, ``estimated_payments``, ``self_employment`` and the standing
  Roth conversion (``roth_conversion``);
* ``marriage``: the couple's filing status (``filing_status``).
"""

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


def marriage_fields(context: Any) -> dict[str, Any]:
    """The couple's ``filing_status``: ``separate`` when the person's U.S. record files separately."""
    from .profile import us_record

    record = us_record(context.person)
    separate = getattr(getattr(record, "filing_status", None), "name", None) == "MARRIED_FILING_SEPARATELY"
    return {"filing_status": "separate" if separate else "joint"}


# --- the person ------------------------------------------------------------------------------------


def roth_conversion_accounts(context: Any) -> list:
    """The accounts the standing Roth conversion names (its source and target), so the policy can name them."""
    rc = context.person.roth_conversion_policy
    if rc is None:
        return []
    return [a for a in (rc.source, rc.target) if a is not None]


def person_fields(context: Any) -> dict[str, Any]:
    """The person's U.S. fields: ``widowed_year``, ``estimated_payments``, ``self_employment`` and
    ``roth_conversion``."""
    from ...spec import schema as s
    from .profile import us_record

    person = context.person
    out: dict[str, Any] = {
        "widowed_year": person.spouse_death_year
        if person.spouse_death_year is not None and person.spouse is None
        else None,
        "estimated_payments": estimated_payments_spec(getattr(us_record(person), "estimated_payments", None)),
        "self_employment": self_employment(context),
    }
    rc = person.roth_conversion_policy
    if rc is not None:
        out["roth_conversion"] = s.RothConversion(
            fill_bracket_pct=rc.fill_bracket_pct,
            amount_annual=rc.amount_annual,
            source=context.item_id(rc.source) if rc.source is not None else None,
            target=context.item_id(rc.target) if rc.target is not None else None,
            until_age=rc.until_age,
        )
    return out


def public_pensions(context: Any) -> list[Any]:
    """The person's Social Security entry (none without it)."""
    entry = social_security(context)
    return [] if entry is None else [entry]


def social_security(context: Any) -> Any:
    """The person's Social Security entry: the claim age (as written, when a build-time claim event set it), the
    benefit flags and the earnings record (a statement PIA, a synthesized career or the history)."""
    from ...spec import schema as s
    from ...spec.events import is_claim

    person, pid = context.person, context.pid
    ss = person.social_security
    if ss is None:
        return None
    claim = ss.withdrawal_start_age
    for record in context.extractor.build_time:
        event = record["event"]
        if is_claim(event) and event.claimed_program == "social_security" and event.person == pid:
            claim = record["previous"]["claim_age"]
    flags = {
        "program": "social_security",
        "spousal_benefit": ss.spousal_benefit,
        "fra_from_birth_year": ss.fra_from_birth_year,
        "earnings_test": ss.earnings_test,
    }
    if ss.pia_override is not None:
        history = (
            {income.year: income.amount for income in ss.income_history}
            if getattr(ss, "_statement_history", None)
            else None
        )
        return s.SocialSecurity(
            claim_age=claim, pia_override_monthly=ss.pia_override, earnings_history=history, **flags
        )
    synthesized = getattr(ss, "spec_synthesized_history", None)
    if synthesized is not None and len(ss.income_history) == synthesized[1]:
        return s.SocialSecurity(claim_age=claim, assumed_career_start_age=synthesized[0], **flags)
    history = {income.year: income.amount for income in ss.income_history}
    return s.SocialSecurity(claim_age=claim, earnings_history=history or None, **flags)


def self_employment(context: Any) -> Any:
    """The person's (first active) self-employed job as the spec's ``self_employment``."""
    from ...spec import schema as s

    person, job_ids = context.person, context.job_ids
    job = next((j for j in person.jobs if not j.retired and j.kind == "self_employed"), None)
    if job is None:
        return None
    sep = None
    if job.sep_account is not None:
        sep = context.item_id(job.sep_account)
    receipts_only = job.expenses_annual > 0
    return s.SelfEmployment(
        id=job_ids.get(job.unique_id),
        business=job.company,
        net_profit_annual=None if receipts_only else job.salary.base,
        gross_receipts_annual=job.salary.base if receipts_only else None,
        expenses_annual=job.expenses_annual * (job.salary.base / job._receipts_at_start)
        if receipts_only and job._receipts_at_start > 0
        else job.expenses_annual,
        growth_pct=context.growth(job.salary._yearly_increase_override),
        sep_ira_contrib_pct=job.plan_contribution_percent,
        sep_account=sep,
        sstb=job.sstb,
    )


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
    """A health policy's ACA ``marketplace`` coverage."""
    from ...spec import schema as s

    policy = context.item
    return {
        "marketplace": s.Marketplace(
            slcsp_monthly=policy.marketplace.slcsp_monthly,
            advance_monthly=policy.marketplace.advance_monthly,
        )
        if getattr(policy, "marketplace", None) is not None
        else None
    }


# --- accounts --------------------------------------------------------------------------------------


def accounts(context: Any) -> list:
    """The person's U.S. accounts: 401(k)s, traditional and Roth IRAs, HSAs, inherited pre-tax accounts and 529
    plans (an HSA's and a 529's limits and employer contribution omitted at the U.S. config's defaults)."""
    from ...spec import schema as s
    from .agents.inherited import InheritedPretaxAccount

    extractor, person, job_ids = context.extractor, context.person, context.job_ids
    cfg = extractor.model.config
    growth, invest, situs, item_id = context.growth, context.invest, context.situs, context.item_id
    out: list = []
    for account in person.all_retirement_accounts:
        job = account.job
        out.append(
            s.Job401k(
                kind="401k",
                id=item_id(account),
                job=job_ids.get(job.unique_id) if job is not None else None,
                pretax_balance=account.pretax_balance,
                roth_balance=account.roth_balance,
                pretax_contrib_pct=account.pretax_contrib_percent,
                roth_contrib_pct=account.roth_contrib_percent,
                growth_pct=growth(account._growth_rate_override),
                company_match_pct=account.company_match_percent,
                match_tiers=None
                if account.match_tiers is None
                else [s.MatchTier(match_pct=rate, up_to_pay_pct=width) for rate, width in account.match_tiers],
                bonus_is_plan_pay=account.bonus_is_plan_pay,
                match_vesting_years=account.match_vesting_years,
                after_tax_balance=account.after_tax_balance or None,
                after_tax_basis=None
                if abs(account.after_tax_basis - account.after_tax_balance) < 0.005
                else account.after_tax_basis,
                after_tax_contrib_pct=account.after_tax_contrib_percent,
                in_plan_roth_conversion=account.in_plan_roth_conversion,
                roth_basis=account.roth_basis,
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
                **invest(account),
                **situs(account),
            )
        )
    for account in person.hsas:
        out.append(
            s.HealthSavingsAccount(
                kind="hsa",
                id=item_id(account),
                coverage="family" if account.hsa_type.name == "FAMILY" else "individual",
                balance=account.balance,
                growth_pct=growth(account._growth_rate_override),
                employer_contribution_annual=_none_if(
                    account.employer_contribution, cfg.accounts.hsa.default_employer_contribution
                ),
                contribution_limit_annual=account._contribution_limit_override,
                hdhp_start=_coverage_month(account.hdhp_start),
                hdhp_end=_coverage_month(account.hdhp_end),
                basis=None if abs(account.contribution_basis - account.balance) < 0.005 else account.contribution_basis,
                **invest(account),
                **situs(account),
            )
        )
    for agent in extractor.model.agents:
        if isinstance(agent, InheritedPretaxAccount) and agent.person is person:
            out.append(
                s.InheritedPretaxAccount(
                    kind="inherited_pretax",
                    id=item_id(agent),
                    balance=agent.balance,
                    decedent_name=agent.decedent_name,
                    years=agent.years_remaining,
                    **situs(agent),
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


def estimated_payments_spec(policy: Any) -> Any:
    """The spec form of an estimated-payments policy, or None."""
    from ...spec import schema as s

    if policy is None:
        return None
    quarterly = list(policy.quarterly) if policy.quarterly is not None else None
    if quarterly is not None and len(set(quarterly)) == 1:
        quarterly = quarterly[0]
    return s.EstimatedPayments(
        quarterly=quarterly,
        policy=policy.policy,
        prior_year_tax=policy.prior_year_tax,
        prior_year_agi=policy.prior_year_agi,
    )


#: The U.S. extractors by extraction stage (``SpecFragment.extractors``).
EXTRACTORS = {
    "meta": meta_fields,
    "policy_accounts": roth_conversion_accounts,
    "job": job_fields,
    "accounts": accounts,
    "insurance": insurance_fields,
    "healthcare": healthcare_fields,
    "public_pensions": public_pensions,
    "person": person_fields,
    "marriage": marriage_fields,
}


def _coverage_month(month: "tuple[int, int] | None") -> "str | None":
    """An HSA's HDHP coverage month as the spec writes it (``YYYY-MM``)."""
    return None if month is None else f"{month[0]:04d}-{month[1]:02d}"
