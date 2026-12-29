# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. employer plans a job carries (:class:`~life_model.work.employer_plan.EmployerPlan`).

* :class:`US401kPlan`: a W-2 job's 401(k) (``Job401kAccount(job)``, the job's ``retirement_account``). Each paycheck
  defers the pre-tax and Roth percentages of plan pay within the person's 402(g) room, which the person's jobs share,
  so two jobs cannot each defer the full limit and a high rate stops at the limit as it really does. The employer
  match follows the plan formula (match tiers, or the deprecated legacy percent) on the paycheck, or, with a true-up
  (``match_true_up``), in December on the year's totals less what was already matched, within the §415(c) annual
  additions limit. After-tax (non-Roth) contributions fill what §415(c) leaves. Pre-tax deferrals stay FICA wages.
* :class:`USSelfEmployedPlan`: a self-employed owner's own plan, a SEP IRA (the business's ``sep_account``) or a solo
  401(k) (a ``Job401kAccount`` on the self-employed job), with the December payment: Pub. 560's Deduction Worksheet for
  Self-Employed on the year's profit (:func:`~life_model.countries.us.tax.self_employment.self_employed_plan_contribution`),
  half of SE tax figured with the year's W-2 Social Security wages (worksheet steps 1-3), the contribution limited to
  the cash on hand (bank plus the December profit). A SEP gives way to a solo 401(k) on the same job. SIMPLE IRAs are
  not modeled.

The account classes attach their plans (``Job401kAccount.employer_plan``, ``TraditionalIRA.employer_plan``).
"""

from typing import Any

from ...ledger import FlowKind
from ...model import snap_money
from ...tax.income import IncomeType
from ...work.employer_plan import EmployerPlan
from .accounts import job_401k_annual_additions_limit
from .person_rules import record_401k_elective_deferral, remaining_401k_elective_room

__all__ = ["AFTER_TAX_401K_CAUSE", "SELF_EMPLOYED_EMPLOYER_CAUSE", "US401kPlan", "USSelfEmployedPlan"]

#: Ledger cause of a self-employed person's own employer (SEP / profit-sharing) contribution.
SELF_EMPLOYED_EMPLOYER_CAUSE = "self-employed plan contribution (employer)"

#: Ledger cause of after-tax (non-Roth) 401(k) contributions (outside 402(g), inside 415(c)).
AFTER_TAX_401K_CAUSE = "after-tax 401k contribution"


class US401kPlan(EmployerPlan):
    """A W-2 job's 401(k) on :attr:`account` (a ``Job401kAccount``): its items are ``pretax``, ``roth`` (the elective
    deferrals), ``match`` (the employer's) and ``after_tax`` (see the module docstring)."""

    def elective_room(self, person: Any, year: int) -> float:
        """The person's 402(g) room left this year, shared by all of their plans."""
        return remaining_401k_elective_room(person)

    def plan_pay(self, job: Any, paycheck: Any) -> float:
        """Plan pay: the base salary, plus the bonus when the plan counts it (``bonus_is_plan_pay``)."""
        return self.account.plan_compensation(job.salary.base / 12, paycheck.bonus)

    def on_paycheck(self, job: Any, paycheck: Any, booked: Any) -> Any:
        account = self.account
        gross_income = paycheck.gross
        compensation = account.plan_compensation(job.salary.base / 12, paycheck.bonus)
        room = min(self.elective_room(job.owner, job.model.year) + (booked.pretax + booked.roth), compensation)
        pretax = min(account.pretax_contrib(compensation), room)
        room -= pretax
        roth = min(account.roth_contrib(compensation), room)
        elective = pretax + roth

        # The match on this paycheck, or in December (true-up plans) on the year's totals less what was already
        # matched; capped by the year's 415(c) annual additions (employee + employer money per plan).
        prior = job.year_to_date - booked
        additions_limit = job_401k_annual_additions_limit(job.owner.model.year_config)
        year_elective = (prior.pretax + prior.roth) + elective
        if account.match.true_up and job.model.month == 12:
            # This paycheck pays the difference (negative when the paychecks overshot).
            year_compensation = job.plan_pay_before_this_paycheck + compensation
            year_match = account.match.on(year_elective, year_compensation)
            match = max(0.0, min(year_match, additions_limit - year_elective - prior.after_tax)) - prior.match
        else:
            match = account.match.on(elective, compensation)
            match = max(0.0, min(match, additions_limit - year_elective - prior.match - prior.after_tax))
        after_tax = 0.0
        if account.after_tax_contrib_percent:
            # After-tax contributions fill what 415(c) leaves after deferrals and the match.
            room_415c = additions_limit - year_elective - prior.match - match - prior.after_tax
            after_tax = max(0.0, min(account.after_tax_contrib(compensation), room_415c, gross_income - elective))
        return paycheck.with_items(self, pretax=pretax, roth=roth, match=match, after_tax=after_tax)

    def deferred(self, paycheck: Any) -> tuple[float, ...]:
        return (paycheck.pretax,)

    def deductions(self, paycheck: Any) -> tuple[float, ...]:
        return (paycheck.pretax + paycheck.roth, paycheck.after_tax)

    def contributions(self, paycheck: Any) -> tuple[float, float]:
        return (paycheck.pretax + paycheck.roth, paycheck.match)

    def breakdown(self, paycheck: Any) -> "dict[str, float]":
        """The pre-tax deferral (``"deferral:401k"``)."""
        return {f"deferral:{self.account.kind.code}": paycheck.pretax}

    def apply(self, job: Any, delta: Any, pay_to: Any) -> None:
        """The deferrals and the after-tax contribution from the pay, and the employer match, into the 401(k)."""
        account = self.account
        owner = job.owner
        ledger = job.model.ledger
        record_401k_elective_deferral(owner, delta.pretax + delta.roth)
        # Each deposit is what post_transfer delivers (the amount itself unless the currencies differ).
        pretax_in = ledger.post_transfer(
            delta.pretax, pay_to, account, FlowKind.CONTRIBUTION, cause="pre-tax 401k deferral", agent=owner
        )
        roth_in = ledger.post_transfer(
            delta.roth, pay_to, account, FlowKind.CONTRIBUTION, cause="Roth 401k deferral", agent=owner
        )
        account.pretax.add(pretax_in, basis=False)
        account.receive_match(delta.match)
        account.receive_roth(roth_in)
        ledger.post(
            delta.match, FlowKind.MATCH, to_account=account, source=job.company, cause="employer match", agent=owner
        )
        if delta.after_tax:
            account.receive_after_tax(
                ledger.post_transfer(
                    delta.after_tax, pay_to, account, FlowKind.CONTRIBUTION, cause=AFTER_TAX_401K_CAUSE, agent=owner
                )
            )

    def after_paycheck(self, job: Any) -> None:
        self.account.match.vest(self.account.years_of_service)

    def on_job_end(self, job: Any) -> None:
        self.account.forfeit_unvested_match()


class USSelfEmployedPlan(EmployerPlan):
    """A self-employed owner's own plan on :attr:`account`: a SEP IRA (a ``TraditionalIRA``, the business's
    ``sep_account``) or a solo 401(k) (the job's ``retirement_account``). Its items are ``pretax`` and ``roth`` (a
    solo 401(k)'s elective deferrals) and ``match`` (the employer, SEP or profit-sharing, part), in December only."""

    def __init__(self, account: Any, job: Any):
        super().__init__(account)
        #: The self-employed job.
        self.job = job

    @property
    def solo(self) -> bool:
        """Whether the plan is the job's solo 401(k)."""
        return self.account is self.job.retirement_account

    @property
    def active(self) -> bool:
        """Whether the plan contributes: a SEP gives way to a solo 401(k) on the same job."""
        return self.solo or self.job.retirement_account is None

    def elective_room(self, person: Any, year: int) -> float:
        """A solo 401(k)'s room: the person's 402(g) room left this year (a SEP takes no elective deferrals)."""
        return remaining_401k_elective_room(person) if self.solo else 0.0

    def plan_pay(self, job: Any, paycheck: Any) -> "float | None":
        if not self.solo:
            return None
        return self.account.plan_compensation(job.salary.base / 12, paycheck.bonus)

    def on_paycheck(self, job: Any, paycheck: Any, booked: Any) -> Any:
        from .tax.self_employment import self_employed_plan_contribution, self_employment_tax

        paycheck = paycheck.with_items(self)
        if not self.active or job.model.month != 12:
            return paycheck
        owner = job.owner
        profit = paycheck.gross
        account = self.account if self.solo else None
        config = owner.model.year_config
        year_profit = (job.year_to_date - booked).gross + profit
        base = config.tax.fica.social_security_max_income
        se = self_employment_tax(year_profit, min(_w2_social_security_wages(job), base), config)
        if year_profit <= 0:
            return paycheck
        compensation = max(0.0, year_profit - se.deduction)
        plan = self_employed_plan_contribution(
            year_profit,
            se.deduction,
            job.pay.plan_contribution_percent,
            config,
            elective_pretax_wanted=account.pretax_contrib(compensation) if account is not None else 0.0,
            elective_roth_wanted=account.roth_contrib(compensation) if account is not None else 0.0,
            elective_room=self.elective_room(owner, job.model.year) + (booked.pretax + booked.roth)
            if account is not None
            else 0.0,
        )
        pretax, roth, employer = plan.elective_pretax, plan.elective_roth, plan.employer
        cash = (
            sum(a.balance for a in owner.usable_bank_accounts)
            + (booked.pretax + booked.roth)
            + booked.match
            + profit
            - booked.gross
        )
        total = pretax + roth + employer
        if total > cash > 0:
            scale = cash / total
            pretax, roth, employer = pretax * scale, roth * scale, employer * scale
        elif cash <= 0:
            pretax = roth = employer = 0.0
        return paycheck.with_items(self, pretax=pretax, roth=roth, match=employer)

    def deductions(self, paycheck: Any) -> tuple[float, ...]:
        return (paycheck.pretax + paycheck.roth + paycheck.match,) if self.active else ()

    def contributions(self, paycheck: Any) -> "tuple[float, float] | None":
        return (paycheck.pretax + paycheck.roth, paycheck.match) if self.active else None

    def apply(self, job: Any, delta: Any, pay_to: Any) -> None:
        """The contributions from the December payment into the solo 401(k) or the SEP IRA."""
        if not self.active:
            return
        account = self.account
        owner = job.owner
        ledger = job.model.ledger
        if self.solo:
            record_401k_elective_deferral(owner, delta.pretax + delta.roth)
            # Each deposit is what post_transfer delivers (the amount itself unless the currencies differ).
            pretax_in = ledger.post_transfer(
                delta.pretax, pay_to, account, FlowKind.CONTRIBUTION, cause="solo 401k pre-tax deferral", agent=owner
            )
            roth_in = ledger.post_transfer(
                delta.roth, pay_to, account, FlowKind.CONTRIBUTION, cause="solo 401k Roth deferral", agent=owner
            )
            match_in = ledger.post_transfer(
                delta.match, pay_to, account, FlowKind.CONTRIBUTION, cause=SELF_EMPLOYED_EMPLOYER_CAUSE, agent=owner
            )
            account.pretax.add(pretax_in + match_in, basis=False)
            account.receive_roth(roth_in)
            return
        match_in = ledger.post_transfer(
            delta.match, pay_to, account, FlowKind.CONTRIBUTION, cause=SELF_EMPLOYED_EMPLOYER_CAUSE, agent=owner
        )
        account.balance = snap_money(account.balance + match_in)

    def book(self, job: Any, delta: Any) -> None:
        """The plan deduction (Schedule 1 line 16: the employer part and the pre-tax deferrals), with the kind of plan
        in its attributes."""
        if not self.active:
            return
        deductible = delta.match + delta.pretax
        if deductible:
            job.owner.income.add(
                IncomeType.ORDINARY,
                -deductible,
                source="self_employed_plan",
                origin=job,
                attributes={"plan": "solo_401k" if self.solo else "sep_ira"},
            )

    def after_paycheck(self, job: Any) -> None:
        if self.solo:
            self.account.match.vest(self.account.years_of_service)

    def on_job_end(self, job: Any) -> None:
        if self.solo:
            self.account.forfeit_unvested_match()


def _w2_social_security_wages(job: Any) -> float:
    """The person's W-2 Social Security wages for the year from their other jobs (what they paid so far plus this
    month's paycheck if not booked yet), for the wage base Schedule SE shares."""
    total = 0.0
    for other in job.owner.jobs:
        if other is job or other.self_employed:
            continue
        ytd = other.pay_this_year()
        total += ytd.gross - ytd.fsa
    return total
