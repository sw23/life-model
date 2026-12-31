# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. employer plans a job carries (:class:`~life_model.work.employer_plan.EmployerPlan`).

* :class:`US401kPlan`: a W-2 job's 401(k) (``Job401kAccount(job)``, the job's ``retirement_account``). Each paycheck
  defers the pre-tax and Roth percentages of plan pay within the person's 402(g) room, which the person's jobs share,
  so two jobs cannot each defer the full limit and a high rate stops at the limit as it really does. A high earner's
  catch-up goes to the Roth bucket (:func:`roth_catch_up_required`). The employer match follows the plan formula (match
  tiers, or the deprecated legacy percent) on the paycheck, or, with a true-up (``match_true_up``), in December on the
  year's totals less what was already matched, on at most the §401(a)(17) limit of the year's plan pay. Pre-tax deferrals
  stay FICA wages.

  The §415(c) limit on annual additions (the dollar limit, or the year's pay when that is less) is one for all the
  plans of an employer (:func:`jobs_at_employer`). It is shared in this order: the deferrals, without the catch-up; the
  match; then after-tax (non-Roth) contributions. Each paycheck's after-tax contribution leaves room for the deferrals
  and the match still to come this year (:meth:`US401kPlan.after_tax_room`). When more of them come than expected,
  after-tax money is returned, as a plan corrects an excess (Rev. Proc. 2021-30 §6.06(2)).
* :class:`USSelfEmployedPlan`: a self-employed owner's own plan, a SEP IRA (the business's ``sep_account``) or a solo
  401(k) (a ``Job401kAccount`` on the self-employed job), with the December payment: Pub. 560's Deduction Worksheet for
  Self-Employed on the year's profit (:func:`~life_model.countries.us.tax.self_employment.self_employed_plan_contribution`),
  half of SE tax figured with the year's W-2 Social Security wages (worksheet steps 1-3), the contribution limited to
  the cash on hand (bank plus the December profit). A SEP gives way to a solo 401(k) on the same job. SIMPLE IRAs are
  not modeled.

The account classes attach their plans (``Job401kAccount.employer_plan``, ``TraditionalIRA.employer_plan``).
"""

import math
from dataclasses import dataclass, replace
from typing import Any

from ...ledger import FlowKind
from ...model import snap_money
from ...tax.income import IncomeType
from ...work.employer_plan import EmployerPlan
from .accounts import job_401k_annual_additions_limit, job_401k_catch_up_limit, regular_401k_deferrals
from .person_rules import record_401k_elective_deferral, remaining_401k_elective_room

__all__ = [
    "AFTER_TAX_401K_CAUSE",
    "SELF_EMPLOYED_EMPLOYER_CAUSE",
    "US401kPlan",
    "USSelfEmployedPlan",
    "jobs_at_employer",
    "roth_catch_up_required",
]

#: Ledger cause of a self-employed person's own employer (SEP / profit-sharing) contribution.
SELF_EMPLOYED_EMPLOYER_CAUSE = "self-employed plan contribution (employer)"

#: Ledger cause of after-tax (non-Roth) 401(k) contributions (outside 402(g), inside 415(c)).
AFTER_TAX_401K_CAUSE = "after-tax 401k contribution"

#: Dollars over the 415(c) limit that are rounding, not an excess to return.
_ROUNDING = 0.005


def jobs_at_employer(job: Any) -> list[Any]:
    """``job`` and its owner's other jobs with the same employer (those that share its
    :attr:`~life_model.work.job.Job.employer_pay`), the ones that have ended included."""
    return [job, *(other for other in job.owner.jobs if other is not job and other.employer_pay is job.employer_pay)]


def roth_catch_up_required(job: Any) -> bool:
    """Whether this year's catch-up deferrals from ``job`` must be Roth: the employer paid the owner more than the
    year's threshold in the year before, in whichever of their jobs there (IRC §414(v)(7)(A), 26 CFR 1.414(v)-2(a)(2),
    (b)(4)(i)).

    The wages are the payroll wages the employer paid in the run. In a run's first year none are known, and the catch-up
    may be pre-tax, as in a first year with an employer."""
    year = job.model.year
    threshold = job.model.year_config.tax.federal.roth_catch_up_wage_threshold
    return threshold is not None and sum(j.payroll_wages_in(year - 1) for j in jobs_at_employer(job)) > threshold


@dataclass(frozen=True)
class _PlanYear:
    """What a 401(k) took in from a year's paychecks so far, and the plan pay they were figured on."""

    pay: float = 0.0
    pretax: float = 0.0
    roth: float = 0.0
    match: float = 0.0

    @property
    def deferred(self) -> float:
        return self.pretax + self.roth

    def plus(self, pay: float, pretax: float, roth: float, match: float) -> "_PlanYear":
        """The year with one more paycheck."""
        return _PlanYear(self.pay + pay, self.pretax + pretax, self.roth + roth, self.match + match)


@dataclass(frozen=True)
class _Employer:
    """The year with a job's employer, as far as its §415(c) limit needs it (one limit for all of an employer's plans, 26
    CFR 1.415(f)-1(a)(2)), and what the employer's other plans took in."""

    #: The annual additions limit: the dollar limit, or the year's pay when that is less (IRC §415(c)(1)).
    limit: float
    #: The owner's catch-up limit, and whether only Roth deferrals can be catch-up contributions.
    catch_up: float
    roth_catch_up: bool
    #: The other plans' contributions.
    others: _PlanYear
    others_after_tax: float

    def room(self, year: _PlanYear) -> float:
        """What the year's deferrals and the other plans' match leave of the limit for the plan with ``year``."""
        catch_up = min(self.catch_up, year.roth + self.others.roth) if self.roth_catch_up else self.catch_up
        return self.limit - regular_401k_deferrals(year.deferred + self.others.deferred, catch_up) - self.others.match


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
        compensation = self.plan_pay(job, paycheck)
        prior = self._before_this_paycheck(job, booked)
        employer = self._employer(
            job, job.year_to_date.gross - booked.gross + paycheck.gross, job.pay_months_left()[1:]
        )
        room = self.elective_room(job.owner, job.model.year) + (booked.pretax + booked.roth)
        pretax, roth, match = self._deferral_and_match(job, employer, prior, compensation, job.model.month, room)
        after_tax = 0.0
        # The employer's after-tax contributions this year, in all of its plans.
        prior_after_tax = job.year_to_date.after_tax - booked.after_tax + employer.others_after_tax
        if account.after_tax_contrib_percent or prior_after_tax:
            year = prior.plus(compensation, pretax, roth, match)
            over = prior_after_tax - (employer.room(year) - year.match)
            if over > _ROUNDING:
                after_tax = -min(over, sum(self._after_tax_held(plan) for plan in self._plans_at_employer(job)))
            else:
                later = job.pay_months_left()[1:]
                after_tax = min(
                    account.after_tax_contrib(compensation),
                    self._after_tax_limit(job, employer, year, later, room - (pretax + roth)) - prior_after_tax,
                    paycheck.gross - (pretax + roth),
                )
                after_tax = max(0.0, after_tax)
        return paycheck.with_items(self, pretax=pretax, roth=roth, match=match, after_tax=after_tax)

    def after_tax_room(self, job: Any, booked: Any) -> float:
        """The after-tax contributions ``job`` can still make this year, from this month's paycheck on: the §415(c) limit
        less what the employer's plans took in before it (``booked`` is what this month's paycheck booked already) and the
        deferrals and the match expected from the paychecks left, at the current pay and elections."""
        prior = self._before_this_paycheck(job, booked)
        months = job.pay_months_left()
        employer = self._employer(job, job.year_to_date.gross - booked.gross, months)
        room = self.elective_room(job.owner, job.model.year) + (booked.pretax + booked.roth)
        made = job.year_to_date.after_tax - booked.after_tax + employer.others_after_tax
        return max(0.0, self._after_tax_limit(job, employer, prior, months, room) - made)

    @staticmethod
    def _before_this_paycheck(job: Any, booked: Any) -> _PlanYear:
        prior = job.year_to_date - booked
        return _PlanYear(job.plan_pay_before_this_paycheck, prior.pretax, prior.roth, prior.match)

    @staticmethod
    def _plans_at_employer(job: Any) -> "list[US401kPlan]":
        """The 401(k) plans of ``job``'s employer the owner is in, ``job``'s own first."""
        return [plan for j in jobs_at_employer(job) for plan in j.plans if isinstance(plan, US401kPlan)]

    @staticmethod
    def _months_to_book(job: Any) -> "list[int]":
        """The months of this year whose paycheck ``job`` has not booked yet."""
        months = job.pay_months_left()
        return months if job._booked_this_month() is None else [m for m in months if m != job.model.month]

    def _employer(self, job: Any, paid: float, months: "list[int]") -> _Employer:
        """The year with ``job``'s employer: ``job`` has ``paid`` so far and pays in ``months`` as well, and the owner's
        other jobs there paid what they booked and pay in the months they have left (at the current pay). Pay is what
        the paychecks pay, before anything is deferred or excluded (26 CFR 1.415(c)-2(b)(1)); a stock vest is not
        counted ((c)(2))."""
        config = job.model.year_config

        def still_to_pay(each: Any, in_months: "list[int]") -> float:
            salary = each.salary
            return salary.base / 12 * len(in_months) + (salary.bonus if salary.bonus_month in in_months else 0.0)

        pay = paid + still_to_pay(job, months)
        others = _PlanYear()
        others_after_tax = 0.0
        for other in jobs_at_employer(job)[1:]:
            booked = other.year_to_date
            pay += booked.gross + still_to_pay(other, self._months_to_book(other))
            others = others.plus(0.0, booked.pretax, booked.roth, booked.match)
            others_after_tax += booked.after_tax
        return _Employer(
            limit=min(job_401k_annual_additions_limit(config), pay),
            catch_up=job_401k_catch_up_limit(job.owner.age_in(job.model.year), config),
            roth_catch_up=roth_catch_up_required(job),
            others=others,
            others_after_tax=others_after_tax,
        )

    def _deferral_and_match(
        self, job: Any, employer: _Employer, prior: _PlanYear, compensation: float, month: int, elective_room: float
    ) -> tuple[float, float, float]:
        """The pre-tax deferral, the Roth deferral and the match of the paycheck of ``month`` with ``compensation`` of plan
        pay, after ``prior``."""
        account = self.account
        config = job.model.year_config
        room = min(elective_room, compensation)
        pretax = min(account.pretax_contrib(compensation), room)
        roth = min(account.roth_contrib(compensation), room - pretax)
        if employer.roth_catch_up:
            # Pre-tax deferrals stop at the 402(g) limit without the catch-up; the rest of them is deemed elected as Roth
            # (26 CFR 1.414(v)-2(c)(3)(i)(B)). Roth deferrals made earlier count toward the catch-up ((b)(1)).
            regular = config.retirement.job_401k_contrib_limit.base
            allowed = min(pretax, max(0.0, regular - prior.pretax - employer.others.pretax))
            pretax, roth = allowed, roth + (pretax - allowed)
        deferral = pretax + roth
        deferred = prior.deferred + deferral

        # The match on this paycheck, or in December (true-up plans) on the year's totals less what was already
        # matched. The plan pay it is figured on is limited for the year, not by the month (26 CFR
        # 1.401(a)(17)-1(b)(3)(iii)(B)); the year's match is at most what the regular deferrals leave of 415(c). A
        # difference is negative when the earlier paychecks' match was too much.
        pay_limit = config.tax.federal.compensation_limit
        if pay_limit is None:
            pay_limit = math.inf
        largest = max(0.0, employer.room(prior.plus(compensation, pretax, roth, 0.0)))
        if account.match.true_up and month == 12:
            year_match = account.match.on(deferred, min(prior.pay + compensation, pay_limit))
            match = min(year_match, largest) - prior.match
        else:
            match = account.match.on(deferral, min(compensation, max(0.0, pay_limit - prior.pay)))
            match = min(match, largest - prior.match)
        return pretax, roth, match

    def _year_expected(
        self, job: Any, employer: _Employer, year: _PlanYear, months: "list[int]", elective_room: float
    ) -> _PlanYear:
        """``year`` with the paychecks of ``months``, at the current pay and elections."""
        salary = job.salary
        for month in months:
            bonus = salary.bonus if month == salary.bonus_month else 0.0
            compensation = self.account.plan_compensation(salary.base / 12, bonus)
            pretax, roth, match = self._deferral_and_match(job, employer, year, compensation, month, elective_room)
            elective_room -= pretax + roth
            year = year.plus(compensation, pretax, roth, match)
        return year

    def _after_tax_limit(
        self, job: Any, employer: _Employer, year: _PlanYear, months: "list[int]", elective_room: float
    ) -> float:
        """What §415(c) leaves for the year's after-tax contributions with ``job``'s employer after the deferrals and the
        match: those of ``year`` and of ``job``'s paychecks of ``months``, and those of the other jobs there."""
        expected = self._year_expected(job, employer, year, months, elective_room)
        elective_room -= expected.deferred - year.deferred
        for other in jobs_at_employer(job)[1:]:
            for plan in other.plans:
                if not isinstance(plan, US401kPlan):
                    continue
                booked = other.year_to_date
                before = (
                    _PlanYear(other._ytd_compensation, booked.pretax, booked.roth, booked.match)
                    if booked.gross
                    else _PlanYear()
                )
                # Seen from the other plan, this one's year is among the others'.
                rest = employer.others.plus(0.0, -before.pretax, -before.roth, -before.match)
                there = replace(employer, others=rest.plus(0.0, expected.pretax, expected.roth, expected.match))
                after = plan._year_expected(other, there, before, self._months_to_book(other), elective_room)
                elective_room -= after.deferred - before.deferred
                employer = replace(employer, others=rest.plus(0.0, after.pretax, after.roth, after.match))
        return employer.room(expected) - expected.match

    @staticmethod
    def _after_tax_held(plan: "US401kPlan") -> float:
        """The after-tax contributions ``plan``'s account can return: the bucket they went to."""
        account = plan.account
        return account.roth_balance if account.in_plan_roth_conversion else account.after_tax_balance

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
        for into, amount in self._after_tax_split(job, delta.after_tax):
            into.receive_after_tax(
                ledger.post_transfer(
                    amount, pay_to, into, FlowKind.CONTRIBUTION, cause=AFTER_TAX_401K_CAUSE, agent=owner
                )
            )

    def _after_tax_split(self, job: Any, amount: float) -> "list[tuple[Any, float]]":
        """The accounts an after-tax contribution goes to: the plan's own. One that is returned (negative) comes from the
        employer's other plans too, for what the plan's own account does not hold."""
        split = []
        for plan in self._plans_at_employer(job)[1:] if amount < 0 else ():
            missing = -amount - self._after_tax_held(self)
            if missing <= 0:
                break
            part = min(missing, self._after_tax_held(plan))
            if part > 0:
                split.append((plan.account, -part))
                amount += part
        return [(self.account, amount), *split] if amount else split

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

    def contributes_in_december(self) -> bool:
        """Whether the plan is to take a contribution from December's payment, still to come this year."""
        job = self.job
        if not self.active or job.model.month == 12 or 12 not in job.pay_months_left():
            return False
        percent = job.pay.plan_contribution_percent
        if self.solo:
            percent += self.account.pretax_contrib_percent + self.account.roth_contrib_percent
        profit = job.year_to_date.gross + job.pay.this_month().gross * len(job.pay_months_left())
        return percent > 0 and profit > 0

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
            catch_up=job_401k_catch_up_limit(owner.age_in(job.model.year), config) if account is not None else 0.0,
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
