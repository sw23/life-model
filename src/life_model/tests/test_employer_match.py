# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An employer's match is one part: its formula, and what has not vested."""

import unittest

from ..countries.us.agents.job401k import Job401kAccount
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.employer_match import EmployerMatch
from ..work.job import Job, Salary


class TestTheFormula(unittest.TestCase):
    def test_each_tier_matches_its_slice(self):
        match = EmployerMatch([(100, 3), (50, 2)])
        self.assertEqual([match.on(pay * 1_000, 100_000) for pay in (0, 2, 4, 5, 10)], [0, 2_000, 3_500, 4_000, 4_000])
        self.assertEqual(match.on(1_000, 0), 0)

    def test_no_match_without_a_formula(self):
        self.assertEqual(EmployerMatch().on(10_000, 100_000), 0)

    def test_the_legacy_percent_is_of_the_deferral_and_capped_at_it_of_pay(self):
        match = EmployerMatch(legacy_percent=6)
        self.assertEqual((match.on(6_000, 100_000), match.on(100_000, 50_000)), (360, 3_000))

    def test_bad_terms_are_refused(self):
        for terms in ({"tiers": [(-1, 3)]}, {"tiers": [(100, 0)]}, {"vesting_years": -1}):
            with self.subTest(terms), self.assertRaises(ValueError):
                EmployerMatch(**terms)


class TestVesting(unittest.TestCase):
    def test_a_match_vests_after_the_years_of_service(self):
        match = EmployerMatch([(100, 3)], vesting_years=3)
        match.paid(1_000, service=1)
        match.paid(-200, service=1)
        match.grow(0.5)
        self.assertEqual(match.unvested, 1_200)
        match.limit_to(1_100)
        match.vest(service=2)
        self.assertEqual(match.unvested, 1_100)
        match.vest(service=3)
        match.paid(1_000, service=3)
        self.assertEqual(match.unvested, 0)

    def test_leaving_gives_up_what_has_not_vested(self):
        match = EmployerMatch([(100, 3)], vesting_years=3)
        match.paid(1_000, service=0)
        self.assertEqual((match.forfeit(), match.forfeit(), match.unvested), (1_000, 0, 0))


class TestThe401kHoldsOne(unittest.TestCase):
    def test_the_constructors_terms_are_on_it(self):
        model = LifeModel(start_year=2026, end_year=2026)
        person = Person(Family(model), "Alex", 40, 65, Spending(model, base_annual=0))
        job = Job(person, company="Co", salary=Salary(model, base_annual=100_000))
        plan = Job401kAccount(job, match_tiers=[(100, 3)], match_true_up=False, match_vesting_years=2)
        self.assertEqual((plan.match.tiers, plan.match.true_up, plan.match.vesting_years), (((100, 3),), False, 2))
        self.assertEqual((plan.match_tiers, plan.match_vesting_years), (((100, 3),), 2))
        plan.receive_match(500)
        self.assertEqual((plan.unvested_match, plan.pretax_balance), (500, 500))
        plan.deduct_pretax(200)
        self.assertEqual(plan.unvested_match, 300)
        self.assertEqual((plan.forfeit_unvested_match(), plan.balance), (300, 0))


if __name__ == "__main__":
    unittest.main()
