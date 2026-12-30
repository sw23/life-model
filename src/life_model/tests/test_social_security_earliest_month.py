# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The first month of Social Security retirement benefits: the first month the person is 62 throughout (20 CFR
404.311; an age is attained the day before the birthday, 20 CFR 404.2(c)(4)). That is the birth month for a birthday
on the 1st or 2nd and the month after otherwise; without a day of birth the engine takes the general case. A claim
"at 62" starts in that month, and the early-claim reduction counts the months from it to full retirement age."""

import copy
import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.agents.social_security import SocialSecurity
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import ERROR, HouseholdSpec, build_model, spec_from_model, to_data, validate_spec
from .spec_helpers import minimal

#: The reduction for 59 months before a full retirement age of 67: 36 x 5/9% + 23 x 5/12%.
FACTOR_59 = 1 - (36 * 5 / 9 + 23 * 5 / 12) / 100


def _claimant(birth="1964-09", birth_day=None, claim_age=62):
    model = LifeModel(start_year=2026, end_year=2027)
    kwargs = {} if birth_day is None else {"birth_day": birth_day}
    person = Person(Family(model), "Sam", None, 62, Spending(model, 0), birth=birth, **kwargs)
    BankAccount(person, company="Bank", balance=0)
    ss = SocialSecurity(owner=person, claim_age=claim_age, earnings_history=[(y, 60000) for y in range(1986, 2026)])
    return model, person, ss


class TestEarliestMonth(unittest.TestCase):
    def test_the_month_after_the_birth_month_without_a_day(self):
        _, _, ss = _claimant()
        self.assertEqual(ss.earliest_claim_period, (2026, 10))
        self.assertEqual(ss.claim_period, (2026, 10))

    def test_born_on_the_first_or_second(self):
        for day in (1, 2):
            with self.subTest(day=day):
                _, _, ss = _claimant(birth_day=day)
                self.assertEqual(ss.claim_period, (2026, 9))

    def test_born_later_in_the_month(self):
        _, _, ss = _claimant(birth_day=3)
        self.assertEqual(ss.claim_period, (2026, 10))

    def test_a_later_claim_age_is_unchanged(self):
        _, _, ss = _claimant(claim_age=63)
        self.assertEqual(ss.claim_period, (2027, 9))
        self.assertAlmostEqual(ss.claim_adjustment(), 1 - (36 * 5 / 9 + 12 * 5 / 12) / 100)

    def test_the_reduction_counts_from_the_first_month_of_entitlement(self):
        _, _, ss = _claimant()
        self.assertEqual(ss.normal_retirement_age, 67)
        self.assertAlmostEqual(ss.claim_adjustment(), FACTOR_59)
        _, _, on_the_second = _claimant(birth_day=2)
        self.assertAlmostEqual(on_the_second.claim_adjustment(), 0.70)

    def test_benefits_start_in_the_first_legal_month(self):
        model, _, _ = _claimant()
        model.run()
        first = min(
            (e.year, e.month) for e in model.ledger.entries if e.kind == "benefit" and e.source == "Social Security"
        )
        self.assertEqual(first, (2026, 10))

    def test_claiming_now_in_the_birth_month_starts_next_month(self):
        model, _, ss = _claimant(claim_age=67)
        for _ in range(8):
            model.step()  # January to August
        self.assertEqual((model.year, model.month), (2026, 9))
        ss.claim()
        self.assertEqual(ss.claim_period, (2026, 10))


class TestSpecBirthDay(unittest.TestCase):
    def _data(self, **person):
        data = minimal(age=61, birth="1964-09", **person)
        data["people"][0]["public_pensions"] = [{"program": "social_security", "claim_age": 62}]
        return data

    def test_builds_and_round_trips(self):
        data = self._data(birth_day=2)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)))
        person = model.household.people["alex"]
        self.assertEqual(person.birth_day, 2)
        self.assertEqual(person.social_security.claim_period, (2026, 9))
        self.assertEqual(to_data(spec_from_model(model))["people"][0]["birth_day"], 2)

    def test_absent_means_the_general_case(self):
        data = self._data()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)))
        self.assertEqual(model.household.people["alex"].social_security.claim_period, (2026, 10))
        self.assertNotIn("birth_day", to_data(spec_from_model(model))["people"][0])

    def test_a_day_needs_a_birth_month_and_must_exist(self):
        def errors(data):
            return [f.message for f in validate_spec(data) if f.level == ERROR and f.path.endswith("birth_day")]

        self.assertTrue(any("needs the birth month" in m for m in errors(minimal(age=61, birth=None, birth_day=5))))
        self.assertTrue(any("has no day 31" in m for m in errors(self._data(birth_day=31))))  # 30 days in September


if __name__ == "__main__":
    unittest.main()
