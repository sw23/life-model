# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Pre-tax payroll deductions of a U.S. W-2 job (:class:`PayrollDeductions`) and the pay part that books them
(:class:`USPayrollBenefits`).

What a pay stub shows between gross pay and take-home pay, other than the 401(k) (which belongs to the
plan, ``Job401kAccount``). Each item's tax and cash treatment:

* ``health_premium_monthly``, ``dental_vision_monthly``: excluded from wages (box 1) and FICA wages (a
  §125 cafeteria plan); out of each paycheck, a premium paid to the employer's plan.
* ``fsa_annual`` (health FSA): excluded from both, up to the year's §125(i) limit; cash is unchanged (the
  FSA pays medical bills the household's spending already carries).
* ``dependent_care_fsa_annual``: excluded from both (box 10); cash unchanged (it pays the care bill); the
  part over the Form 2441 exclusion is added back at settlement.
* ``hsa_employee_annual``: excluded from both (§125; box 12 code W); out of each paycheck into the owner's
  first HSA, within the HSA limit.
* ``hsa_employer_annual``: never wages (box 12 code W); into the owner's HSA a twelfth a month while the
  job pays, so it stops with the job.
* ``commuter_monthly``: excluded from both up to the year's §132(f) monthly limit (the excess is wages);
  cash unchanged (the benefit pays the commute the household's spending already carries).
* ``withholding``: federal, FICA and state tax withheld from each paycheck (and from the job's
  bonuses, RSU vests and nonqualified option exercises as supplemental wages): ``"w4_default"``, a :class:`~life_model.countries.us.tax.payments.W4`,
  a :class:`~life_model.countries.us.tax.payments.FlatWithholding`, or a mapping (``{"w4": {...}}``, ``{"pct": 15}``,
  ``{"amount_monthly": 900}``). None (the default) withholds nothing: the year's taxes are settled as a
  December lump. With withholding the household's balance due or refund is settled in April of the next year.

A planned HSA contribution through payroll (``ContributionPlan(hsa, source="payroll")``) is booked by the same part,
on the owner's first W-2 job paying that month (the HSA kind's ``PayrollContribution``).
"""

from dataclasses import dataclass
from typing import Any

from ...ledger import FlowKind
from ...work.employer_plan import PayPart
from .income_rules import EMPLOYER_HSA_MEMO

__all__ = ["PayrollDeductions", "USPayrollBenefits", "benefits_part"]


@dataclass(frozen=True)
class PayrollDeductions:
    """A job's pre-tax payroll deductions (see the module docstring for each item's treatment)."""

    #: Dependent care FSA election (W-2 box 10), per year.
    dependent_care_fsa_annual: float = 0.0
    #: Employee share of the employer health premium, per month (pre-tax, §125).
    health_premium_monthly: float = 0.0
    #: Dental and vision premiums, per month (pre-tax, §125).
    dental_vision_monthly: float = 0.0
    #: Health FSA election, per year (capped at the year's §125(i) limit).
    fsa_annual: float = 0.0
    #: Employee HSA contributions through payroll, per year (within the HSA limit).
    hsa_employee_annual: float = 0.0
    #: Employer HSA contributions, per year (paid a twelfth a month while the job pays).
    hsa_employer_annual: float = 0.0
    #: Qualified transportation (transit / parking) through payroll, per month.
    commuter_monthly: float = 0.0
    #: Tax withholding policy (see the module docstring). None: no withholding.
    withholding: Any = None

    def __post_init__(self):
        from .tax.payments import resolve_withholding

        object.__setattr__(self, "withholding", resolve_withholding(self.withholding))
        for name in (
            "dependent_care_fsa_annual",
            "health_premium_monthly",
            "dental_vision_monthly",
            "fsa_annual",
            "hsa_employee_annual",
            "hsa_employer_annual",
            "commuter_monthly",
        ):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be non-negative")

    @property
    def premiums_monthly(self) -> float:
        """Pre-tax premiums out of each paycheck (health plus dental/vision)."""
        return self.health_premium_monthly + self.dental_vision_monthly

    def pay_parts(self, job: Any) -> tuple:
        """The parts of ``job``'s pay that book these deductions (its :class:`USPayrollBenefits`)."""
        return (benefits_part(job),)


class USPayrollBenefits(PayPart):
    """The U.S. pre-tax benefits of a W-2 job's paychecks: the job's :class:`PayrollDeductions` and the owner's
    planned HSA contributions through payroll. Its items are ``fsa`` (dependent care), ``premiums``, ``health_fsa``,
    ``hsa``, ``hsa_employer`` and ``commuter``. It runs after the employer plans: the premiums and the HSA deferral are
    paid from the cash the plans leave."""

    key = "us_payroll_benefits"
    order = 20
    ITEMS = ("premiums", "hsa", "hsa_employer", "health_fsa", "fsa", "commuter")

    def on_paycheck(self, job: Any, paycheck: Any, booked: Any) -> Any:
        deductions = job.payroll if isinstance(job.payroll, PayrollDeductions) else None
        fsa = 0.0
        if deductions is not None:
            # A twelfth of the year's election from each paycheck (W-2 box 10).
            fsa = min(deductions.dependent_care_fsa_annual / 12, paycheck.gross)
        params = job.model.tax_params_for_year(job.model.year)
        cash = max(0.0, paycheck.cash_left())
        premiums = health_fsa = commuter = hsa_employer = 0.0
        hsa_employee_target = 0.0
        if deductions is not None:
            premiums = min(deductions.premiums_monthly, cash)
            fsa_limit = params.limit_health_fsa if params.limit_health_fsa is not None else float("inf")
            health_fsa = min(deductions.fsa_annual, fsa_limit) / 12
            commuter_limit = params.limit_commuter_monthly
            commuter = min(deductions.commuter_monthly, commuter_limit if commuter_limit is not None else float("inf"))
            hsa_employee_target = deductions.hsa_employee_annual / 12
            hsa_employer = deductions.hsa_employer_annual / 12
        hsa = 0.0
        owner = job.owner
        account = owner.model.registries.hsa_accounts.first(owner)
        if account is not None:
            for plan in owner.payroll_contribution_plans(job):
                if plan.account is account:
                    hsa_employee_target += self._planned(plan, job, booked.hsa + booked.hsa_employer)
            room = account.remaining_contribution_room() + booked.hsa + booked.hsa_employer
            hsa = max(0.0, min(hsa_employee_target, room, cash - premiums))
            hsa_employer = max(0.0, min(hsa_employer, room - hsa))
        else:
            hsa_employer = 0.0
        return paycheck.with_items(
            self,
            fsa=fsa,
            premiums=premiums,
            health_fsa=health_fsa,
            commuter=commuter,
            hsa=hsa,
            hsa_employer=hsa_employer,
        )

    @staticmethod
    def _planned(plan: Any, job: Any, booked: float) -> float:
        """This month's payroll HSA deferral of the planned contribution ``plan`` through ``job``. ``booked`` is the
        HSA money (employee and employer) this month's paycheck already booked, so a true-up recomputes the same
        amount. A ``"max"`` plan spreads what the year's limit leaves, after the employer's remaining payroll
        contributions, over the plan's remaining months."""
        from ...policies import MAX

        model = job.model
        month = model.month
        if month not in plan.months or not plan.active(model.year, month):
            return 0.0
        if plan.pct_of_pay is not None:
            gross = job.salary.base / 12 + (job.salary.bonus if month == job.salary.bonus_month else 0.0)
            return gross * plan.pct_of_pay / 100
        remaining_months = plan._remaining_months(model.year, month)
        if plan.amount_annual != MAX:
            return float(plan.amount_annual or 0.0) / len(plan.months)
        account = plan.account
        employer = job.payroll.hsa_employer_annual / 12 if job.payroll is not None else 0.0
        employer_left = employer * (13 - month)
        room = account.annual_contribution_limit() - (account.counted_contributions() - booked) - employer_left
        return max(0.0, room) / max(1, remaining_months)

    def excluded(self, paycheck: Any) -> tuple[float, ...]:
        """The cafeteria-plan items and the commuter benefit: out of wages and FICA wages alike."""
        return (paycheck.fsa + paycheck.premiums + paycheck.health_fsa + paycheck.hsa + paycheck.commuter,)

    def deductions(self, paycheck: Any) -> tuple[float, ...]:
        """The premiums and the HSA deferral leave the paycheck (the FSAs and the commuter benefit pay bills the
        household's spending already carries)."""
        return (paycheck.premiums, paycheck.hsa)

    def breakdown(self, paycheck: Any) -> "dict[str, float]":
        """The pre-tax benefits by item: the §125 cafeteria-plan items (``"section_125:premiums"``,
        ``"section_125:health_fsa"``, ``"section_125:hsa"``, ``"section_125:dependent_care_fsa"``) and the §132(f)
        commuter benefit (``"section_132:commuter"``)."""
        return {
            "section_125:premiums": paycheck.premiums,
            "section_125:health_fsa": paycheck.health_fsa,
            "section_125:hsa": paycheck.hsa,
            "section_125:dependent_care_fsa": paycheck.fsa,
            "section_132:commuter": paycheck.commuter,
        }

    def apply(self, job: Any, delta: Any, pay_to: Any) -> None:
        """The premiums out to the health plan and the HSA money into the owner's HSA."""
        owner = job.owner
        ledger = job.model.ledger
        ledger.post(
            delta.premiums,
            FlowKind.PREMIUM,
            from_account=pay_to,
            sink=f"{job.company} health plan",
            cause="pre-tax health premiums (payroll)",
            agent=owner,
        )
        if not (delta.hsa or delta.hsa_employer):
            return
        account = owner.model.registries.hsa_accounts.first(owner)
        if account is None:  # pragma: no cover - on_paycheck books no HSA money without an HSA
            return
        hsa_in = ledger.post_transfer(
            delta.hsa, pay_to, account, FlowKind.CONTRIBUTION, cause="HSA payroll deferral", agent=owner
        )
        account.credit_payroll(hsa_in + delta.hsa_employer)
        ledger.post(
            delta.hsa_employer,
            FlowKind.CONTRIBUTION,
            to_account=account,
            source=job.company,
            cause="employer HSA contribution",
            agent=owner,
        )

    def book(self, job: Any, delta: Any) -> None:
        """The dependent care benefits left out of wages (the return adds back any part over the Form 2441
        exclusion) and the employer's HSA contributions (which some states tax)."""
        job.owner.income.add_memo("dependent_care_benefits", delta.fsa)
        job.owner.income.add_memo(EMPLOYER_HSA_MEMO, delta.hsa_employer)


def benefits_part(job: Any) -> USPayrollBenefits:
    """``job``'s :class:`USPayrollBenefits` (one per job, shared by its deductions and the planned HSA
    contributions)."""
    return job.pay_part(USPayrollBenefits.key, USPayrollBenefits)
