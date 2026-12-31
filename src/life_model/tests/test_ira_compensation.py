# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An IRA takes no more than the year's compensation, on the published 2026 year of the packaged ``tax_years`` table.

* IRC §219(b)(1): the contribution is at most the dollar limit or "the compensation includible in the individual's gross
  income", if less. Pub. 590-A, "What Is Compensation?": wages (Form W-2 box 1) and self-employment earnings less half the
  self-employment tax and the owner's own plan contributions; a business's loss is not taken off the wages. Pensions,
  interest and Social Security are not compensation.
* §219(c): on a joint return the spouse with less may use the couple's, less what the other put in their own IRAs.
* §408A(c)(2): a Roth IRA takes what the same limit leaves after the contributions to other IRAs.
* What was put in above the limit is taken out by the due date of the return (§408(d)(4)).
* Pub. 590-A Worksheet 1-2: the phase-outs reduce the dollar limit; the deduction is the smallest of that (line 4), the
  compensation (line 5) and the contribution (line 6).

2026: 7,500 (8,600 from 50); a covered single person's deduction is phased out from 81,000 to 91,000."""

import unittest
import warnings
from dataclasses import replace
from functools import partial
from typing import ClassVar

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.returned_contributions import RETURNED_IRA_CONTRIBUTIONS
from ..invariants import check_model
from ..ledger import FlowKind, account_label
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan, SavingsPolicy
from ..spec import HouseholdSpec, build_household, spec_from_model, validate_spec
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit
from .spec_helpers import minimal

JOINT, SEPARATE = FilingStatus.MARRIED_FILING_JOINTLY, FilingStatus.MARRIED_FILING_SEPARATELY


def without_returned_causes(model) -> None:
    """Take away what says in ``model``'s ledger that the money over a limit was a returned contribution."""
    entries = model.ledger.entries
    for i, entry in enumerate(entries):
        if entry.cause in RETURNED_IRA_CONTRIBUTIONS:
            entries[i] = replace(entry, cause="another withdrawal")


class _Case(unittest.TestCase):
    def setUp(self):
        self.start()

    def start(self, end_year: int = 2026, *, month: int = 1) -> None:
        self.model = LifeModel(start_year=2026, end_year=end_year, start_month=month, checks="strict")
        self.family = Family(self.model)

    def person(self, name="Alex", wages=0.0, *, profit=0.0, age=40, end=None) -> Person:
        person = Person(self.family, name, age, 70, Spending(self.model, 0), state="TX")
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        if wages:
            salary = Salary(self.model, base_annual=wages, raise_pct=0)
            Job(person, company="Co", role="Clerk", salary=salary, end_year=end)
        if profit:
            salary = Salary(self.model, base_annual=profit, raise_pct=0)
            Job(person, company="Self", role="Owner", salary=salary, pay=BusinessProfit())
        return person

    def ira(self, kind, person, amount=0.0):
        account = kind(person, balance=0, growth_pct=0)
        self.assertEqual(account.contribute(amount), amount)
        return account

    def filed(self, year=2026):
        return self.model.tax_returns.for_year(year)


class TestOnePerson(_Case):
    def test_wages_under_the_limit(self):
        alex = self.person(wages=3_000)
        ira = self.ira(TraditionalIRA, alex, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(ira.balance, 3_000)
        # The rest is in the bank, with the pay less the year's tax.
        tax = self.filed()[0].total_tax
        self.assertAlmostEqual(alex.bank_account_balance, 100_000 + 4_500 + 3_000 - tax, places=2)
        self.assertAlmostEqual(self.filed()[0].adjustments["ira_deduction"], 3_000)
        self.assertAlmostEqual(ira.nondeductible_basis, 0)

    def test_the_roth_ira_takes_what_the_other_leaves(self):
        alex = self.person(wages=4_000)
        traditional, roth = self.ira(TraditionalIRA, alex, 2_500), self.ira(RothIRA, alex, 3_000)
        self.model.step_year()
        self.assertAlmostEqual(traditional.balance, 2_500)
        self.assertAlmostEqual(roth.balance, 1_500)
        self.assertAlmostEqual(roth.contribution_basis, 1_500)

    def test_a_business(self):
        # 5,000 of profit less half of 5,000 x 92.35% x 15.3%.
        ira = self.ira(TraditionalIRA, self.person(profit=5_000), 7_500)
        self.model.step_year()
        self.assertAlmostEqual(ira.balance, 5_000 - 5_000 * 0.9235 * 0.153 / 2, places=2)

    def test_a_business_loss_does_not_lower_the_wages(self):
        alex = self.person(wages=8_000)
        alex.income.add(IncomeType.SELF_EMPLOYMENT, -5_000)
        ira = self.ira(TraditionalIRA, alex, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(ira.balance, 7_500)

    def test_the_phase_out_reduces_the_dollar_limit(self):
        # A pension of 83,000, and wages of 3,000 at a job with after-tax money put in its 401(k):
        # (91,000 - 86,000) x 75% = 3,750, more than the 3,000 of compensation, which is all deducted.
        alex = self.person(wages=3_000)
        Job401kAccount(alex.jobs[0], after_tax_contrib_pct=1)
        alex.income.add(IncomeType.PENSION, 83_000)
        ira = self.ira(TraditionalIRA, alex, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(self.filed()[0].adjustments["ira_deduction"], 3_000)
        self.assertAlmostEqual(ira.nondeductible_basis, 0)

    def test_money_drawn_before_the_year_end(self):
        # 500 of the 7,500 is left to give back; only the 3,000 of compensation is deducted.
        alex = self.person(wages=3_000, age=62)
        ira = self.ira(TraditionalIRA, alex)
        self.model.step()
        ira.contribute(7_500)
        self.assertEqual(withdraw_from_traditional_iras(alex, 7_000), 7_000)
        self.model.step_year()
        self.assertAlmostEqual(ira.balance, 0)
        self.assertAlmostEqual(self.filed()[0].adjustments["ira_deduction"], 3_000)
        self.assertEqual(check_model(self.model), [])


class TestACouple(_Case):
    def couple(self, status=JOINT, kim_wages=10_000, lee_wages=0.0):
        kim, lee = self.person("Kim", kim_wages), self.person("Lee", lee_wages)
        kim.get_married(lee)
        for person in (kim, lee):
            us_profile(person).filing_status = status
        return kim, lee

    def test_the_spouse_uses_what_the_other_leaves(self):
        kim, lee = self.couple()
        kims, lees = self.ira(TraditionalIRA, kim, 7_500), self.ira(TraditionalIRA, lee, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(kims.balance, 7_500)
        self.assertAlmostEqual(lees.balance, 2_500)

    def test_the_other_s_roth_contributions_count(self):
        kim, lee = self.couple()
        kims, lees = self.ira(RothIRA, kim, 6_000), self.ira(TraditionalIRA, lee, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(kims.balance, 6_000)
        self.assertAlmostEqual(lees.balance, 4_000)

    def test_enough_for_both(self):
        kim, lee = self.couple(kim_wages=60_000)
        kims, lees = self.ira(TraditionalIRA, kim, 7_500), self.ira(RothIRA, lee, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(kims.balance + lees.balance, 15_000)

    def test_separate_returns(self):
        _, lee = self.couple(SEPARATE, kim_wages=60_000, lee_wages=1_000)
        lees = self.ira(TraditionalIRA, lee, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(lees.balance, 1_000)


class TestPlans(_Case):
    def contributed(self, account, year: int) -> float:
        label = account_label(account)
        return sum(
            e.amount
            for e in self.model.ledger.entries
            if e.kind == FlowKind.CONTRIBUTION.value and e.to_account == label and e.year == year
        )

    def test_a_plan_stops_after_the_last_year_of_work(self):
        self.start(2028)
        ann = self.person("Ann", 60_000, age=62, end="2026-06")
        ira = self.ira(TraditionalIRA, ann)
        ann.add_contribution_plan(ContributionPlan(ira, amount_annual="max"))
        self.model.run()
        self.assertAlmostEqual(self.contributed(ira, 2026), 8_600)
        self.assertEqual((self.contributed(ira, 2027), self.contributed(ira, 2028)), (0, 0))

    def test_a_spouse_still_working_keeps_it_going(self):
        self.start(2027)
        ann, bea = self.person("Ann", age=62), self.person("Bea", 60_000, age=55)
        ann.get_married(bea)
        ira = self.ira(RothIRA, ann)
        ann.add_contribution_plan(ContributionPlan(ira, amount_annual="max"))
        self.model.run()
        self.assertAlmostEqual(self.contributed(ira, 2026), 8_600)
        self.assertGreaterEqual(self.contributed(ira, 2027), 8_600)
        self.assertAlmostEqual(ira.balance, self.contributed(ira, 2026) + self.contributed(ira, 2027))

    def test_a_sweep_leaves_the_cash_in_the_bank(self):
        self.start(2027)
        ann = self.person("Ann", age=62)
        roth = self.ira(RothIRA, ann)
        ann.savings_policy = SavingsPolicy(cash_floor=10_000, sweep_to=roth)
        self.model.run()
        self.assertEqual((roth.balance, ann.bank_account_balance), (0, 100_000))

    def test_a_sweep_in_january_before_the_first_pay(self):
        self.start(2027)
        ann = self.person("Ann", 60_000)
        roth = self.ira(RothIRA, ann)
        ann.savings_policy = SavingsPolicy(cash_floor=10_000, sweep_to=roth)
        self.model.run()
        self.assertGreaterEqual(roth.balance, 7_500)


class TestPayThatComesLaterInTheYear(_Case):
    """A contribution comes before the year's compensation is known. One made in a year whose scheduled events can still
    bring some goes in, and December takes out what is over it."""

    def january_plan(self, *events, amount=7_000):
        """Ann's Roth IRA in 2027, with a plan that pays in January, a job until June 2026 and ``events`` of 2027."""
        self.start(2027)
        ann = self.person("Ann", 60_000, end="2026-06")
        roth = self.ira(RothIRA, ann)
        ann.add_contribution_plan(ContributionPlan(roth, amount_annual=amount, months=1, start="2027-01"))
        LifeEvents(
            self.model, [LifeEvent(2027, name, partial(event, ann), month=month) for name, event, month in events]
        )
        self.model.run()
        return roth

    def new_job(self, pay, person):
        Job(person, company="New", role="Clerk", salary=Salary(self.model, base_annual=pay, raise_pct=0))

    def test_a_job_that_an_event_starts(self):
        # Six months of 80,000; six of 6,000.
        self.assertAlmostEqual(self.january_plan(("job", partial(self.new_job, 80_000), 7)).balance, 7_000)
        self.assertAlmostEqual(self.january_plan(("job", partial(self.new_job, 6_000), 7)).balance, 3_000)

    def test_an_event_that_brings_no_pay(self):
        self.assertAlmostEqual(self.january_plan(("holiday", lambda ann: None, 7)).balance, 0)
        self.assertAlmostEqual(self.january_plan().balance, 0)

    def test_the_last_pay_of_a_job_that_has_ended(self):
        # Wages belong to the year they are paid in (Treas. Reg. §1.451-1(a)): a bonus of 4,000 paid in January.
        def bonus(ann):
            ann.income.add_wages(ordinary_amount=4_000, fica_wages=4_000)
            ann.receive_cash(4_000, source="last bonus")

        self.assertAlmostEqual(self.january_plan(("bonus", bonus, 1)).balance, 4_000)

    def household(self, *events, people=(), **fields):
        """The Roth IRA contributions kept by Alex, 40, who has no job until ``events`` start one, by the end of 2027."""
        accounts = [{"kind": "bank", "id": "bank", "balance": 200_000}]
        accounts.append({"kind": "roth_ira", "id": "roth", "balance": 0, "growth_pct": 0})
        data = {"spec_version": 2, **minimal(accounts=accounts, **fields), "events": list(events)}
        data["people"] += people
        data["meta"]["end_year"] = 2027
        if "jobs" not in fields:
            del data["people"][0]["jobs"]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(HouseholdSpec.model_validate(data))
            built.model.checks = "strict"
            built.model.run()
        return built.items["roth"].balance

    SWEEP: ClassVar[dict] = {"savings_policy": {"cash_floor": 1_000, "sweep_to": "roth", "start_year": 2027}}

    def event(self, action, month, **terms):
        return {"action": action, "person": "alex", "at": {"year": 2027, "month": month}, **terms}

    def test_a_sweep_and_a_dated_contribution_before_the_job(self):
        job = self.event("change_job", 7, new_job={"company": "Co", "salary_annual": 60_000})
        self.assertGreaterEqual(self.household(job, **self.SWEEP), 7_000)
        money = self.event("contribute", 2, account="roth", amount=5_000)
        self.assertAlmostEqual(self.household(job, money), 5_000)

    def test_a_marriage_to_somebody_who_works(self):
        bo = {**minimal(id="bo", name="Bo")["people"][0]}
        bo["jobs"][0]["id"] = "bo_job"
        marriage = self.event("marry", 6, spouse="bo")
        self.assertGreaterEqual(self.household(marriage, people=[bo], **self.SWEEP), 7_000)
        idle = {k: v for k, v in bo.items() if k != "jobs"}
        self.assertEqual(self.household(marriage, people=[idle], **self.SWEEP), 0)

    def test_scheduled_events_of_the_spec_that_bring_no_pay(self):
        expense = self.event("one_time_expense", 9, amount=1_000)
        later = self.event("change_job", 7, new_job={"company": "Co", "salary_annual": 60_000, "start_year": 2028})
        for event in (expense, later):
            with self.subTest(action=event["action"]):
                self.assertEqual(self.household(event, **self.SWEEP), 0)

    def test_severance(self):
        # The job stops in January 2027: 5,000 of pay for the month and 1,000 of severance.
        job = {"id": "job", "company": "Co", "salary_annual": 60_000}
        stop = self.event("change_job", 1, job="job", stop=True, severance=1_000)
        plan = [{"account": "roth", "amount_annual": 7_000, "months": 1, "start": "2027-01"}]
        self.assertAlmostEqual(self.household(stop, jobs=[job], contribution_plans=plan), 6_000)


class TestAPartFirstYear(_Case):
    """The limit is the whole year's compensation, and a run that starts within a year does not know what was paid before
    it: that year's contributions are not held to it."""

    def test_a_contribution_in_the_first_year(self):
        # 60,000 a year: 5,000, 10,000 and 30,000 of it in the run.
        for month in (12, 11, 7):
            for kind in (TraditionalIRA, RothIRA):
                with self.subTest(month=month, kind=kind.__name__):
                    self.start(2027, month=month)
                    alex = self.person(wages=60_000)
                    ira = self.ira(kind, alex)
                    alex.add_contribution_plan(ContributionPlan(ira, amount_annual=7_500))
                    self.model.step_year()
                    self.assertAlmostEqual(ira.balance, 7_500)
                    deducted = self.filed()[0].adjustments.get("ira_deduction", 0)
                    self.assertAlmostEqual(deducted, 7_500 if kind is TraditionalIRA else 0)
                    self.model.step_year()
                    self.assertAlmostEqual(ira.balance, 15_000)

    def test_the_next_year_is_held_to_it(self):
        self.start(2027, month=12)
        alex = self.person(wages=3_000)
        roth = self.ira(RothIRA, alex)
        alex.add_contribution_plan(ContributionPlan(roth, amount_annual="max"))
        self.model.run()
        self.assertAlmostEqual(roth.balance, 7_500 + 3_000)

    def test_somebody_who_worked_before_the_start(self):
        self.start(2027, month=7)
        alex = self.person()
        roth = self.ira(RothIRA, alex)
        alex.add_contribution_plan(ContributionPlan(roth, amount_annual=7_500))
        self.model.run()
        self.assertAlmostEqual(roth.balance, 7_500)

    def test_a_death_in_it(self):
        self.start(month=11)
        alex = self.person("Alex", 24_000)
        alex.get_married(self.person("Bo"))
        self.ira(TraditionalIRA, alex, 7_500)
        LifeEvents(self.model, [LifeEvent(2026, "death", alex.die, month=12)])
        self.model.run()
        self.assertAlmostEqual(self.filed()[0].adjustments["ira_deduction"], 7_500)

    def test_a_household_saved_within_a_year(self):
        # The job ended in March; the household saved after July knows nothing of its pay.
        data = minimal(accounts=[{"kind": "bank", "balance": 90_000}, {"kind": "roth_ira", "id": "roth", "balance": 0}])
        person = data["people"][0]
        person["jobs"][0]["end_year"] = "2026-03"
        person["contribution_plans"] = [{"account": "roth", "amount_annual": 6_000}]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(HouseholdSpec.model_validate({"spec_version": 2, **data}))
            built.model.checks = "strict"
            for _ in range(7):
                built.model.step()
            saved = spec_from_model(built.model)
            again = build_household(saved)
            again.model.checks = "strict"
            again.model.step_year()
        (roth,) = again.people["alex"].roth_iras
        self.assertGreater(roth.contribution_basis, built.people["alex"].roth_iras[0].contribution_basis)


class TestADeathInTheYear(_Case):
    def filed_after(self, heir: str):
        """The 2026 return of Alex, who puts 7,500 in an IRA in February and dies in March, after three months of 2,000."""
        alex = self.person("Alex", 24_000, age=45)
        if heir != "nobody":
            other = self.person("Bo", age=45 if heir == "spouse" else 20)
            if heir == "spouse":
                alex.get_married(other)
        ira = self.ira(TraditionalIRA, alex)
        self.model.step()
        ira.contribute(7_500)
        LifeEvents(self.model, [LifeEvent(2026, "death", alex.die, month=3)])
        self.model.run()
        (filed,) = [r for r in self.filed() if "Alex" in r.member_names]
        return filed

    def test_the_deduction_stays_within_the_compensation(self):
        for heir in ("spouse", "child", "nobody"):
            with self.subTest(heir=heir):
                self.start()
                filed = self.filed_after(heir)
                self.assertAlmostEqual(filed.wages, 6_000)
                self.assertAlmostEqual(filed.adjustments["ira_deduction"], 6_000)


class TestInvariant(_Case):
    def test_a_contribution_over_the_compensation_is_reported(self):
        alex = self.person(wages=3_000)
        ira = self.ira(TraditionalIRA, alex)
        self.model.step()
        ira.contribute(7_500)
        self.model.step_year()
        self.assertEqual(check_model(self.model, only=["contribution_limits"]), [])
        without_returned_causes(self.model)
        (found,) = check_model(self.model, only=["contribution_limits"])
        self.assertIn("over the year's compensation: 7,500.00 contributed, limit 3,000.00", found.message)


class TestValidator(unittest.TestCase):
    CODE = "ira_without_compensation"

    def findings(self, data):
        return [f.path for f in validate_spec(HouseholdSpec.model_validate(data)) if f.code == self.CODE]

    def spec(self, *, plan=None, sweep=False, job=False, spouse_works=False, separate=False, events=()):
        """Alex, 62 in 2026, who retires at 65; with a ``job`` until then, and a spouse who works or none."""
        accounts = [
            {"kind": "bank", "id": "bank", "balance": 200_000},
            {"kind": "roth_ira", "id": "roth", "balance": 0},
        ]
        fields: dict = {"age": 62, "retirement_age": 65, "accounts": accounts}
        if plan is not None:
            fields["contribution_plans"] = [{"account": "roth", **plan}]
        if sweep:
            fields["savings_policy"] = {"cash_floor": 1_000, "sweep_to": "roth"}
        data = {"spec_version": 2, **minimal(**fields), "events": list(events)}
        if not job:
            del data["people"][0]["jobs"]
        if spouse_works:
            data["people"].append(minimal(id="bo", name="Bo")["people"][0])
            data["people"][1]["jobs"][0]["id"] = "bo_job"
            data["relationships"] = {"marriages": [{"spouses": ["alex", "bo"]}]}
            if separate:
                data["tax_elections"] = [{"person": "alex", "election": "married_filing_separately"}]
        return data

    def test_a_plan_or_a_sweep_that_would_contribute_nothing(self):
        plan = {"max_out": True}
        self.assertEqual(self.findings(self.spec(plan=plan)), ["people[0].contribution_plans[0]"])
        self.assertEqual(self.findings(self.spec(sweep=True)), ["people[0].savings_policy.sweep_to"])

    def test_a_plan_that_starts_after_the_work(self):
        # Born in January 1964: 65, and retired, in January 2029.
        plan = {"amount_annual": 7_000, "start": "2030-01"}
        self.assertEqual(self.findings(self.spec(plan=plan, job=True)), ["people[0].contribution_plans[0]"])

    def test_compensation_from_work_or_a_joint_return(self):
        plan = {"max_out": True}
        self.assertEqual(self.findings(self.spec(plan=plan, job=True)), [])
        self.assertEqual(self.findings(self.spec(plan=plan, spouse_works=True)), [])
        separate = self.spec(plan=plan, spouse_works=True, separate=True)
        self.assertEqual(self.findings(separate), ["people[0].contribution_plans[0]"])

    def test_a_run_that_starts_within_a_year(self):
        # The first year's contributions are not held to the compensation: only what comes after puts nothing in.
        data = self.spec(plan={"max_out": True})
        data["meta"]["start"] = "2026-07"
        data["people"][0]["birth"] = "1964-01"
        self.assertEqual(self.findings(data), ["people[0].contribution_plans[0]"])
        self.assertEqual(list(self.contributions(data)), [2026])
        (found,) = [f for f in validate_spec(HouseholdSpec.model_validate(data)) if f.code == self.CODE]
        self.assertIn("puts nothing in the IRA after 2026", found.message)
        data["people"][0]["contribution_plans"][0]["end"] = "2026-12"
        self.assertEqual(self.findings(data), [])

    def test_a_dated_contribution(self):
        event = {"action": "contribute", "person": "alex", "account": "roth", "amount": 5_000, "at": {"year": 2027}}
        self.assertEqual(self.findings(self.spec(events=[event])), ["events[0]"])
        self.assertEqual(self.findings(self.spec(events=[event], job=True)), [])

    def business(self, person: int = 0) -> dict:
        """The spec of a couple in which ``person`` has a business and nobody a job."""
        data = self.spec(plan={"max_out": True}, spouse_works=True)
        for other in data["people"]:
            other.pop("jobs", None)
        data["people"][person]["jobs"] = [
            {"kind": "self_employed", "id": "studio", "business": "Studio", "net_profit_annual": 60_000}
        ]
        return data

    def test_a_business(self):
        for person, whose in enumerate(("their own", "the spouse's")):
            with self.subTest(business=whose):
                data = self.business(person)
                self.assertEqual(self.findings(data), [])
                self.assertGreater(self.contributions(data).get(2026, 0), 8_000)

    def test_a_business_ends_at_the_retirement(self):
        data = self.business()
        data["people"][0]["contribution_plans"][0]["start"] = "2030-01"
        self.assertEqual(self.findings(data), ["people[0].contribution_plans[0]"])
        self.assertEqual(self.contributions(data), {})

    def contributions(self, data) -> "dict[int, float]":
        """What the household of ``data`` puts in Alex's Roth IRA, by year, in a strict run to 2031."""
        data = {**data, "meta": {**data["meta"], "end_year": 2031}}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(HouseholdSpec.model_validate(data))
            built.model.checks = "strict"
            built.model.run()
        label = account_label(built.items["roth"])
        out: dict[int, float] = {}
        for entry in built.model.ledger.entries:
            if entry.kind == FlowKind.CONTRIBUTION.value and entry.to_account == label:
                out[entry.year] = out.get(entry.year, 0.0) + entry.amount
        return out

    def test_the_year_of_the_retirement(self):
        # January 2029, the month Alex turns 65, is still paid.
        data = self.spec(plan={"amount_annual": 7_000, "start": "2029-01"}, job=True)
        self.assertEqual(self.findings(data), [])
        self.assertEqual(list(self.contributions(data)), [2029])

    def test_a_job_that_starts_after_the_retirement(self):
        # Alex is 65, and retired from the jobs of the time, in January 2029; a job started later pays on.
        plan = {"amount_annual": 7_000, "start": "2030-01"}
        job = {"company": "Co", "salary_annual": 60_000}
        for at in ({"year": 2029, "month": 7}, {"year": 2029, "month": 2}, {"age": 66}):
            with self.subTest(at=at):
                event = {"action": "change_job", "person": "alex", "at": at, "new_job": job}
                data = self.spec(plan=plan, events=[event])
                self.assertEqual(self.findings(data), [])
                self.assertAlmostEqual(self.contributions(data)[2030], 7_000)

    def test_a_job_that_starts_by_the_retirement(self):
        plan = {"amount_annual": 7_000, "start": "2030-01"}
        job = {"company": "Co", "salary_annual": 60_000}
        for at in ({"year": 2028, "month": 7}, {"year": 2029, "month": 1}):
            with self.subTest(at=at):
                event = {"action": "change_job", "person": "alex", "at": at, "new_job": job}
                data = self.spec(plan=plan, events=[event])
                self.assertEqual(self.findings(data), ["people[0].contribution_plans[0]"])
                self.assertEqual(self.contributions(data), {})

    def test_a_contribution_dated_by_age(self):
        event = {"action": "contribute", "person": "alex", "account": "roth", "amount": 5_000, "at": {"age": 63}}
        self.assertEqual(self.findings(self.spec(events=[event])), ["events[0]"])
        self.assertEqual(self.findings(self.spec(events=[event], job=True)), [])
        job = {"company": "Co", "salary_annual": 60_000}
        start = {"action": "change_job", "person": "alex", "at": {"age": 66}, "new_job": job}
        late = {**event, "at": {"age": 67}}
        self.assertEqual(self.findings(self.spec(events=[start, late])), [])

    def test_the_household_runs(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(HouseholdSpec.model_validate(self.spec(plan={"max_out": True})))
            built.model.checks = "strict"
            built.model.run()
        self.assertEqual(built.people["alex"].roth_iras[0].balance, 0)


if __name__ == "__main__":
    unittest.main()
