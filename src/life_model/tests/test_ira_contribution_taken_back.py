# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A January contribution let in because of an event that does not say what it does (a Python callable). Without any pay it is
over the limit, so when the cash runs out it is taken back first, untaxed (IRC §408(d)(4)), before other retirement money
with its tax and the 10% additional tax (§72(t)).

Alex, 40, has 9,000 in the bank for 12,000 of bills, and 50,000 in a traditional IRA, and puts in 6,000 more. That comes back
for the bills; the 3,000 still missing is drawn, with the 10% tax on it: 3,000 / 0.9 = 3,333.33."""

import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.compensation import hopes_for_compensation
from ..invariants import check_model
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..spec import HouseholdSpec, build_household
from ..work.job import Job, Salary
from .spec_helpers import minimal


class TestACallable(unittest.TestCase):
    def run_with(self, event, *, growth_pct=0):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        self.alex = Person(Family(self.model), "Alex", 40, 65, Spending(self.model, 12_000), state="TX")
        BankAccount(self.alex, company="Bank", balance=9_000, interest_pct=0)
        self.ira = TraditionalIRA(self.alex, balance=50_000, growth_pct=growth_pct)
        self.alex.add_contribution_plan(ContributionPlan(self.ira, amount_annual=6_000, months=1))
        LifeEvents(self.model, [LifeEvent(2026, "something", event, month=9)])
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        (filed,) = self.model.tax_returns.for_year(2026)
        return filed

    def test_the_contribution_comes_back_first(self):
        filed = self.run_with(lambda: None)
        self.assertAlmostEqual(filed.agi, (12_000 - 9_000) / 0.9, places=2)
        self.assertAlmostEqual(filed.total_penalties, (12_000 - 9_000) / 0.9 / 10, places=2)
        self.assertAlmostEqual(self.ira.balance, 50_000 - (12_000 - 9_000) / 0.9, places=2)

    def test_its_net_income_is_taxed_without_the_additional_tax(self):
        filed = self.run_with(lambda: None, growth_pct=12)
        # 1,000 of cash a month from April on, each with what the IRA has earned since the contribution, over what
        # it held with it (Treas. Reg. §1.408-11(a)).
        opening = 50_000 * 1.12 ** (1 / 12) + 6_000
        balance, earned, left, expected = opening, 0.0, 6_000.0, 0.0
        for month in range(2, 12):
            growth = balance * (1.12 ** (1 / 12) - 1)
            earned, balance = earned + growth, balance + growth
            if month >= 4:
                rate = earned / opening
                taken = min(left, 1_000 / (1 + rate))
                left, balance, expected = left - taken, balance - taken * (1 + rate), expected + taken * rate
        self.assertAlmostEqual(filed.agi - filed.total_penalties * 10, expected, places=2)

    def test_not_once_there_is_pay(self):
        # A job from September: its 4,000 a month pays the bills, and 6,000 is within the year's 16,000.
        def hired():
            salary = Salary(self.model, base_annual=48_000, raise_pct=0)
            Job(self.alex, company="Co", role="Clerk", salary=salary)
            self.assertFalse(hopes_for_compensation(self.alex))

        self.run_with(hired)
        self.assertFalse(hopes_for_compensation(self.alex))


class TestAHouseholdSpec(unittest.TestCase):
    """Every event of a spec says what it does: a contribution before the pay that one brings stays in."""

    def test_a_job_that_starts_later(self):
        job = {"company": "Co", "salary_annual": 48_000}
        plan = {"account": "ira", "amount_annual": 6_000, "months": 1}
        data = {
            "spec_version": 2,
            **minimal(
                accounts=[
                    {"kind": "bank", "id": "bank", "balance": 9_000, "interest_pct": 0},
                    {"kind": "traditional_ira", "id": "ira", "balance": 50_000, "growth_pct": 0},
                ],
                contribution_plans=[plan],
            ),
            "events": [{"action": "change_job", "person": "alex", "at": {"year": 2026, "month": 9}, "new_job": job}],
        }
        del data["people"][0]["jobs"]
        data["people"][0]["spending"] = {"amount_annual": 12_000, "growth_pct": 0}
        data["meta"]["end_year"] = data["meta"]["start_year"] = 2026
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(HouseholdSpec.model_validate(data))
            for _ in range(6):
                built.model.step()
        ira = built.items["ira"]
        self.assertFalse(hopes_for_compensation(ira.person))
        self.assertEqual(ira.contributions_ytd, 6_000)
        self.assertLess(ira.balance, 56_000)


if __name__ == "__main__":
    unittest.main()
