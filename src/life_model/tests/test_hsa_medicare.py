# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An HSA owner entitled to Medicare is no longer an eligible individual (IRC §223(b)(7)): the months from the month
the engine enrols the owner in Medicare (the Medicare eligibility age, for a person the household gives Medicare)
count no limit, so that year's limit is the covered months' twelfths and later years' is zero. An owner without
Medicare keeps every covered month. Dollar amounts use the frozen fixture config: 4,000 self-only, 1,000 catch-up
from 55."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.medicare import Medicare
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from .spec_helpers import fixture_config


def _owner(*, medicare: bool, birth="1961-07", birth_day=None, end=2027):
    model = LifeModel(start_year=2026, end_year=end, config=fixture_config(), checks="strict")
    person = Person(Family(model), "Sam", None, 70, Spending(model, 0), birth=birth, birth_day=birth_day)
    BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
    if medicare:
        Medicare(person)
    return model, person


def _contributions(model) -> dict:
    out: dict = {}
    for e in model.ledger.entries:
        if e.kind == "contribution" and (e.to_account or "").startswith("HealthSavingsAccount"):
            out[e.year] = round(out.get(e.year, 0.0) + e.amount, 2)
    return out


class TestMedicareEndsEligibility(unittest.TestCase):
    def test_the_months_before_medicare_count(self):
        # 65 in July 2026: January to June are eligible, (4,000 + 1,000) x 6/12 = 2,500; 2027 none.
        _, person = _owner(medicare=True)
        hsa = HealthSavingsAccount(person, growth_pct=0)
        self.assertEqual(hsa.eligible_months(2026), 6)
        self.assertEqual(hsa.eligible_months(2027), 0)
        self.assertAlmostEqual(hsa.annual_contribution_limit(), 2500)

    def test_a_birthday_on_the_1st_ends_it_a_month_earlier(self):
        _, person = _owner(medicare=True, birth_day=1)  # Medicare from June (42 CFR 407.10(a)(2)(i))
        self.assertEqual(HealthSavingsAccount(person, growth_pct=0).eligible_months(2026), 5)

    def test_a_max_plan_reaches_the_limit_of_the_months_before_medicare(self):
        model, person = _owner(medicare=True)
        hsa = HealthSavingsAccount(person, growth_pct=0)
        person.add_contribution_plan(ContributionPlan(hsa, amount_annual="max", source="bank"))
        model.run()  # strict
        # The prorated limit caps the year; contributions for the eligible months may still be made after them.
        contributions = _contributions(model)
        self.assertEqual(set(contributions), {2026})
        self.assertAlmostEqual(contributions[2026], 2500, delta=0.05)
        self.assertEqual(check_model(model), [])

    def test_with_a_coverage_window_the_earlier_end_wins(self):
        _, person = _owner(medicare=True)
        hsa = HealthSavingsAccount(person, hdhp_start=(2026, 3))
        self.assertEqual(hsa.eligible_months(2026), 4)  # March to June

    def test_without_medicare_every_month_counts(self):
        _, person = _owner(medicare=False)
        hsa = HealthSavingsAccount(person, growth_pct=0)
        self.assertEqual(hsa.eligible_months(2027), 12)
        self.assertAlmostEqual(hsa.annual_contribution_limit(), 5000)


if __name__ == "__main__":
    unittest.main()
