# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Fields of a spec that are given and change nothing, because another field of the item decides (a fixed card payment on a
card that pays the minimum). The validator warns of each (``unused_field``): the household does not do what they say.

:func:`unused_fields` knows the items whose own fields tell; :mod:`life_model.spec.validate` adds what takes the rest of
the household to tell (a 401(k)'s match without a contribution, the economy's mode). A field that a description calls a
record (``Plan529.plan_state``, the original terms of a loan on ``schedule: statement``) is not one of them.
"""

from collections.abc import Callable, Iterator
from typing import Any

from .schema import (
    Annuity,
    ChangeJobEvent,
    CreditCard,
    DisabilityInsurance,
    FixedIncomeAccount,
    HealthInsurance,
    HomeCashFunding,
    HomeEquityLine,
    HomeExpenses,
    Job,
    LifeInsurance,
    Mortgage,
    Pension,
    Person,
    RefinanceEvent,
    StockPlan,
)

__all__ = ["UnusedField", "unused_fields"]

#: A field that is given and not used, why, and what to do about it. The field is None for the item itself.
UnusedField = tuple[str | None, str, str]


def _given(item: Any, name: str) -> bool:
    """Whether ``item`` gives the field ``name`` a value that says something (not its default, nothing or zero)."""
    value = getattr(item, name)
    return bool(value) and value != type(item).model_fields[name].get_default(call_default_factory=True)


def _each(item: Any, names: str, why: str, fix: str) -> Iterator[UnusedField]:
    """Each of the fields ``names`` that is given."""
    for name in names.split():
        if _given(item, name):
            yield name, f"{name} is not used: {why}.", fix


def _revolving(line: CreditCard | HomeEquityLine) -> Iterator[UnusedField]:
    if line.payment_strategy != "fixed":
        why = f"with payment_strategy: {line.payment_strategy} the payment is figured from the balance"
        yield from _each(line, "payment_monthly", why, "set payment_strategy: fixed, or leave payment_monthly out.")
    if isinstance(line, CreditCard) and line.payment_strategy != "minimum":
        why = f"payment_strategy: {line.payment_strategy} says what is paid"
        yield from _each(line, "minimum_payment_pct", why, "set payment_strategy: minimum, or leave it out.")


def _fixed_income(holding: FixedIncomeAccount) -> Iterator[UnusedField]:
    kind, fix = holding.instrument, "leave it out."
    if kind != "cd":
        yield from _each(holding, "early_withdrawal_penalty_months", f"it is a CD's, and the instrument is {kind}", fix)
    if kind not in ("cd", "i_bond"):
        yield from _each(holding, "accrued_interest", f"it is a CD's or an I bond's, and the instrument is {kind}", fix)
    if kind == "i_bond":
        if not holding.accrued_interest:
            fix = "give the interest in face as accrued_interest, which is taxed when the bond is redeemed."
            yield from _each(holding, "cost_basis", "an I bond has its interest in accrued_interest", fix)
    elif kind != "bond_fund" and holding.cost_basis != holding.face:
        yield from _each(holding, "cost_basis", f"it is a bond fund's, and the instrument is {kind}", fix)


def _life_insurance(policy: LifeInsurance) -> Iterator[UnusedField]:
    if policy.policy == "whole":
        yield from _each(policy, "term_years", "a whole life policy has no term", "set policy: term, or leave it out.")
    else:
        why = "a term policy has no cash value"
        names = "cash_value_growth_pct loan_interest_pct"
        yield from _each(policy, names, why, "set policy: whole, or leave it out.")


def _pension(pension: Pension) -> Iterator[UnusedField]:
    if pension.benefit_multiplier_pct is not None:
        why = "the benefit is figured by the formula (benefit_multiplier_pct)"
        yield from _each(pension, "benefit_annual", why, "leave out benefit_annual, or the formula's fields.")
    else:
        why = "the benefit is benefit_annual, not a formula on pay"
        yield from _each(pension, "final_average_years", why, "leave it out, or give the formula's fields.")
    if pension.lump_sum_option:
        why = "the benefit is taken as a lump sum"
        # (survivor_pct counts: the spouse has that share when the owner dies before the lump sum is paid.)
        yield from _each(pension, "survivor_reduction_pct", why, "leave it out.")
        if pension.lump_sum_amount is not None:
            why = "lump_sum_amount says what the lump sum is"
            yield from _each(pension, "lump_sum_rate_pct", why, "leave out one of the two.")
            yield from _each(pension, "cola_pct early_retirement_reduction_pct", why, "leave it out.")
    else:
        fix = "set lump_sum_option: true to take the lump sum, or leave it out."
        yield from _each(pension, "lump_sum_amount lump_sum_rate_pct", "the benefit is paid monthly", fix)
        if not pension.survivor_pct:
            fix = "give survivor_pct, the share the spouse goes on receiving, or leave it out."
            yield from _each(pension, "survivor_reduction_pct", "the pension has no survivor_pct", fix)


def _annuity(annuity: Annuity) -> Iterator[UnusedField]:
    if annuity.payout_type != "joint_and_survivor":
        why = f"a {annuity.payout_type} annuity pays no survivor"
        fix = "set payout_type: joint_and_survivor, or leave it out."
        yield from _each(annuity, "joint_annuitant survivor_pct", why, fix)
    if annuity.payout_type != "life_with_period_certain":
        why = f"a {annuity.payout_type} annuity guarantees no years"
        fix = "set payout_type: life_with_period_certain, or leave it out."
        yield from _each(annuity, "period_certain_years", why, fix)


def _stock_plan(plan: StockPlan) -> Iterator[UnusedField]:
    if not plan.signon_value:
        yield from _each(
            plan, "signon_vesting_schedule_pct", "there is no signon_value", "give signon_value, or leave it out."
        )
    if not plan.refresher_value:
        names, fix = "refresher_growth_pct refresher_delay_years", "give refresher_value, or leave it out."
        yield from _each(plan, names, "there is no refresher_value", fix)


def _job(job: Job) -> Iterator[UnusedField]:
    if not job.bonus_pct and not job.bonus_fixed_annual:
        fix = "give bonus_pct or bonus_fixed_annual, the bonus that the range is a percent of, or leave it out."
        yield from _each(job, "bonus_range_pct", "the job has no yearly bonus", fix)


def _loan_insurance(loan: Mortgage | HomeCashFunding) -> Iterator[UnusedField]:
    if not loan.pmi:
        yield from _each(
            loan, "pmi_monthly", "pmi: false says that the loan has no such insurance", "leave out one of the two."
        )


def _home_expenses(expenses: HomeExpenses) -> Iterator[UnusedField]:
    if expenses.property_tax_annual is not None:
        why = "property_tax_annual is the bill"
        names = "property_tax_pct assessed_value assessment_growth_cap_pct"
        yield from _each(expenses, names, why, "leave it out, or leave out property_tax_annual.")
    elif not expenses.property_tax_pct:
        why = "no property tax is given"
        names = "assessed_value assessment_growth_cap_pct"
        yield from _each(expenses, names, why, "give property_tax_pct, or leave it out.")
    if expenses.insurance_annual is not None:
        fix = "leave out one of the two."
        yield from _each(expenses, "insurance_pct", "insurance_annual is the premium", fix)
    for part in ("property_tax", "insurance"):
        if getattr(expenses, f"{part}_pct") and getattr(expenses, f"{part}_annual") is None:
            why = f"it is the growth of {part}_annual, and {part}_pct is a percent of the home's value, which it grows with"
            yield from _each(expenses, f"{part}_growth_pct", why, f"give {part}_annual, or leave it out.")


def _refinance(event: RefinanceEvent) -> Iterator[UnusedField]:
    if not event.costs:
        yield from _each(event, "finance_costs", "the refinance has no costs", "give costs, or leave it out.")
    if not event.cash_out:
        fix = "give cash_out, or leave it out."
        yield from _each(event, "cash_out_for_improvements", "no cash is taken out", fix)


def _health(policy: HealthInsurance) -> Iterator[UnusedField]:
    if policy.oop_max_annual is None and policy.coinsurance_pct is None:
        why = "without coinsurance_pct or oop_max_annual the policy limits no medical costs"
        yield from _each(policy, "deductible", why, "give the policy's oop_max_annual, or leave it out.")


def _disability(policy: DisabilityInsurance) -> Iterator[UnusedField]:
    if not policy.benefit_pct:
        why = "without benefit_pct the policy pays nothing"
        fix = "give benefit_pct, the percent of pay the policy replaces, or leave it out."
        yield from _each(policy, "benefit_max_monthly benefit_end_age", why, fix)


def _change_job(event: ChangeJobEvent) -> Iterator[UnusedField]:
    if event.job is None:
        fix = "name the job it is about in job (new_job has a salary_annual of its own), or leave it out."
        yield from _each(event, "salary_annual stop severance", "the event names no job to change", fix)
        return
    if not event.stop:
        yield from _each(event, "severance", "the job does not stop", "set stop: true, or leave it out.")
    elif event.salary_annual is not None:
        yield from _each(event, "salary_annual", "the job stops", "leave out one of the two.")
    if event.salary_annual is None and not event.stop:
        if event.new_job is None:
            yield None, "the event changes nothing.", "give salary_annual, stop: true or new_job, or remove it."
        else:
            fix = "set stop: true for a change from one job to the other, or leave job out."
            yield from _each(event, "job", "the event neither changes nor stops it, so both jobs go on", fix)


def _person(person: Person) -> Iterator[UnusedField]:
    if person.mortality != "fixed_age":
        why = f"with mortality: {person.mortality} it is not the age they die at"
        yield from _each(person, "death_age", why, "set mortality: fixed_age, or leave it out.")


_RULES: dict[type, Callable[[Any], Iterator[UnusedField]]] = {
    Annuity: _annuity,
    ChangeJobEvent: _change_job,
    CreditCard: _revolving,
    DisabilityInsurance: _disability,
    FixedIncomeAccount: _fixed_income,
    HealthInsurance: _health,
    HomeCashFunding: _loan_insurance,
    HomeEquityLine: _revolving,
    HomeExpenses: _home_expenses,
    Job: _job,
    LifeInsurance: _life_insurance,
    Mortgage: _loan_insurance,
    Pension: _pension,
    Person: _person,
    RefinanceEvent: _refinance,
    StockPlan: _stock_plan,
}


def unused_fields(item: Any) -> list[UnusedField]:
    """The fields of the spec model ``item`` that its other fields make useless."""
    rule = _RULES.get(type(item))
    return [] if rule is None else list(rule(item))
