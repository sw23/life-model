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
* ``account``: the U.S. basis of the tax lots of a U.S. person's fund outside the U.S. (``accounts[].lots[].us``);
* ``insurance``: a health policy's ACA marketplace coverage (``marketplace``);
* ``healthcare``: Medicare (``healthcare.medicare``);
* ``public_pensions``: the Social Security entry;
* ``tax_history``: what earlier U.S. returns leave (``tax_history.us``);
* ``person``: the standing Roth conversion (``roth_conversion``);
* ``marriage``: the date of a marriage, which Social Security and the HSA limit go by;
* ``household``: the ``estimated_payments`` entries.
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


def household_fields(context: Any) -> dict[str, Any]:
    """``estimated_payments``: the entry of each person who pays them."""
    from .profile import us_record

    paid = []
    for person in context.people:
        record = us_record(person)
        if record is not None and record.estimated_payments is not None:
            paid.append(estimated_payments_spec(record.estimated_payments, context.extractor.pid(person)))
    return {"estimated_payments": sorted(paid, key=lambda entry: entry.person) or None}


# --- the person ------------------------------------------------------------------------------------


def roth_conversion_accounts(context: Any) -> list:
    """The accounts the standing Roth conversion names (its source and target), so the policy can name them."""
    rc = context.person.roth_conversion_policy
    if rc is None:
        return []
    return [a for a in (rc.source, rc.target) if a is not None]


def person_fields(context: Any) -> dict[str, Any]:
    """The person's standing Roth conversion (``roth_conversion``)."""
    from ...spec import schema as s

    rc = context.person.roth_conversion_policy
    if rc is None:
        return {}
    return {
        "roth_conversion": s.RothConversion(
            fill_bracket_pct=rc.fill_bracket_pct,
            amount_annual=rc.amount_annual,
            source=context.item_id(rc.source) if rc.source is not None else None,
            target=context.item_id(rc.target) if rc.target is not None else None,
            until_age=rc.until_age,
        ),
    }


def tax_history(context: Any) -> dict[str, Any]:
    """What the person's earlier U.S. returns leave for later ones (``tax_history.us``), when they leave something."""
    from .profile import us_record
    from .spec import tax_history_block

    record = us_record(context.person)
    if record is None:
        return {}
    offset = record.deducted_after_70_half_now()
    returns = past_returns(context.person, record, context.extractor.start)
    fields = ({"returns": returns} if returns else {}) | (
        {"ira_deducted_after_70_half": offset} if offset > 0.005 else {}
    )
    return {"us": tax_history_block()(**fields)} if fields else {}


def past_returns(person: Any, record: Any, start: int) -> list[dict[str, Any]]:
    """The person's returns from before the year ``start`` (``tax_history.us.returns``): those from before the run, and for
    somebody who gave one or pays estimated tax the last that the run filed, as next year's estimated tax goes by it. In the first
    year a joint return's figures are the ones the run goes by, on whichever spouse gave some."""
    from .prior_year_tax import given_for_joint_return

    policy, before = record.estimated_payments, person.model.start_year - 1
    given = dict(record.returns_before_run)
    if policy is not None and (policy.prior_year_tax, policy.prior_year_agi) != (None, None):
        given[before] = policy.prior_year_tax, policy.prior_year_agi
    if before == start - 1 and before in given:
        given[before] = given_for_joint_return(person, start) or given[before]
    last = record.last_year_for_estimates(start) if given or policy is not None else None
    if last is not None:
        # A refund bigger than the tax asks for no payments, as no tax does.
        given[start - 1] = max(0.0, last[0]), last[1]
    return [{"year": year, "tax": tax, "agi": agi} for year, (tax, agi) in sorted(given.items())]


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
    if ss is None or ss.is_survivor_only:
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
        "survivor_claim_age": ss.survivor_claim_age,
    }
    if ss.pia_override is not None:
        history = (
            {income.year: income.amount for income in ss.income_history}
            if getattr(ss, "_statement_history", None)
            else None
        )
        pia = ss.statement_benefit(context.extractor.start)
        return s.SocialSecurity(claim_age=claim, pia_override_monthly=pia, earnings_history=history, **flags)
    synthesized = getattr(ss, "spec_synthesized_history", None)
    if synthesized is not None and len(ss.income_history) == synthesized[1]:
        return s.SocialSecurity(claim_age=claim, assumed_career_start_age=synthesized[0], **flags)
    history = {income.year: income.amount for income in ss.income_history}
    return s.SocialSecurity(claim_age=claim, earnings_history=history or None, **flags)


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


def account_fields(context: Any) -> dict[str, Any]:
    """The ``lots`` of the brokerage account ``context.item`` with their ``us`` blocks, for a U.S. person's fund outside the U.S.
    Before the first month the account keeps the blocks it was built with."""
    from .foreign_funds import lots_to_save

    if not context.extractor.stepped:
        return {}
    lots = lots_to_save(context.item, context.extractor.tax_lots)
    return {} if lots is None else {"balance": None, "lots": lots}


def match_tiers(account: Any) -> Any:
    """A 401(k)'s employer match as the spec's tiers; the deprecated ``company_match_percent`` matches that percent of
    every dollar deferred."""
    from ...spec import schema as s

    tiers = account.match_tiers
    if tiers is None and account.company_match_percent:
        tiers = ((account.company_match_percent, 100),)
    return None if tiers is None else [s.MatchTier(match_pct=rate, up_to_pay_pct=width) for rate, width in tiers]


def accounts(context: Any) -> list:
    """The person's U.S. accounts: 401(k)s, traditional and Roth IRAs, HSAs, inherited pre-tax accounts and 529
    plans (an HSA's and a 529's limits and employer contribution omitted at the U.S. config's defaults)."""
    from ...spec import schema as s

    extractor, person, job_ids = context.extractor, context.person, context.job_ids
    cfg = extractor.model.config
    growth, invest, situs, item_id = context.growth, context.invest, context.situs, context.item_id
    out: list = []

    def own_pct(account: Any, bucket: str) -> float:
        """The account's own deferral percent: none for a bucket whose percent a contribution plan sets."""
        if any(plan.elects and plan.account is account and plan.bucket == bucket for plan in person.contribution_plans):
            return 0.0
        return getattr(account, f"{bucket}_contrib_percent")

    for account in person.all_retirement_accounts:
        job = account.job
        job_id = job_ids.get(job.unique_id) if job is not None else None
        # The plan of a job that has ended, or of somebody who died, takes no more contributions.
        paid_into = job_id is not None
        out.append(
            s.Job401k(
                kind="401k",
                id=item_id(account),
                job=job_id,
                pretax_balance=account.pretax_balance,
                roth_balance=account.roth_balance,
                pretax_contrib_pct=own_pct(account, "pretax") if paid_into else 0.0,
                roth_contrib_pct=own_pct(account, "roth") if paid_into else 0.0,
                growth_pct=growth(account._growth_rate_override),
                match_tiers=match_tiers(account) if paid_into else None,
                bonus_is_plan_pay=account.bonus_is_plan_pay,
                match_vesting_years=account.match_vesting_years,
                after_tax_balance=account.after_tax_balance or None,
                after_tax_basis=None
                if abs(account.after_tax_basis - account.after_tax_balance) < 0.005
                else account.after_tax_basis,
                after_tax_contrib_pct=own_pct(account, "after_tax") if paid_into else 0.0,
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
                hdhp_start=_coverage_month(account.hdhp_start) if own else None,
                hdhp_end=_coverage_month(account.hdhp_end if own else (extractor.start - 1, 12)),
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


def estimated_payments_spec(policy: Any, person: str) -> Any:
    """The ``estimated_payments`` entry of an estimated-payments policy ``person`` (a spec id) pays. (Last year's tax and AGI are
    in the person's ``tax_history``: :func:`past_returns`.)"""
    from ...spec import schema as s

    quarterly = list(policy.quarterly) if policy.quarterly is not None else None
    if quarterly is not None and len(set(quarterly)) == 1:
        quarterly = quarterly[0]
    return s.EstimatedPayments(person=person, quarterly=quarterly, policy=policy.policy)


def marriage_fields(context: Any) -> dict[str, Any]:
    """The year of the marriage, and the month of a wedding in the run or of one given with it, when they are known: to a
    spouse's U.S. record, or without a month to a Social Security claim. No date where it would only make a remarried
    widow(er) wait: the spec does not keep the widow(er)'s benefit that waives the year of marriage."""
    from .profile import us_record

    claims = [person.social_security for person in (context.person, context.item)]
    spousal = [claim for claim in claims if claim is not None and claim.has_spousal_benefit]
    if spousal and all(claim.is_spousal_undated for claim in spousal):
        return {}
    records = [us_record(person) for person in (context.person, context.item)]
    for record in records:
        if record is not None and record.marriages and record.marriages[-1][1] is not None:
            year, month = record.marriages[-1][1]
            return {"year": year, "month": month}
    years = [claim.married_in[0] for claim in claims if claim is not None and claim.married_in is not None]
    return {"year": years[0]} if years else {}


#: The U.S. extractors by extraction stage (``SpecFragment.extractors``).
EXTRACTORS = {
    "meta": meta_fields,
    "policy_accounts": roth_conversion_accounts,
    "job": job_fields,
    "work": self_employment,
    "accounts": accounts,
    "account": account_fields,
    "insurance": insurance_fields,
    "healthcare": healthcare_fields,
    "public_pensions": public_pensions,
    "tax_history": tax_history,
    "person": person_fields,
    "marriage": marriage_fields,
    "household": household_fields,
}


def _coverage_month(month: "tuple[int, int] | None") -> "str | None":
    """An HSA's HDHP coverage month as the spec writes it (``YYYY-MM``)."""
    return None if month is None else f"{month[0]:04d}-{month[1]:02d}"
