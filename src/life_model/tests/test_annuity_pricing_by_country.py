# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Annuity pricing on the life table of the country the annuitant lives in.

ZZ's table has ``q`` = 1% for men and 0.5% for women below 80, and 1.0 from 80; ZY has no table (``q`` = 0). The
annuity functions read ``OTHER`` on the female column and an unknown gender (None) on the blend. Worked figures
(the projection horizon is 120, the survival cutoff 0.001):

* life expectancy at 79 in ZZ: a man lives 0.99 of a year (he survives 79 with 0.99 and dies at 80), a woman (and
  ``OTHER``) 0.995, the blend 1 - 0.0075 = 0.9925;
* in ZY, nobody dies before the horizon: at 70 the life expectancy is 120 - 70 = 50 years and a life annuity's factor
  at 0% is 50 x 12 = 600 payments;
* a ZZ man of 79, life only at 0%: each month at 79 he survives with s = 1 - 0.01 / 12 and each month from 80 with
  1 - 1 / 12 = 11/12, so the factor is the expected number of payments, sum(s^m, m = 0..11) + s^12 x sum((11/12)^k,
  k = 0..79), about 23.81 (survival first falls below 0.001 after k = 80 months at 80); 99,000 ZZD buys
  99,000 / 23.81, about 4,158 ZZD a month, and the exclusion ratio expects 0.99 x 12 = 11.88 payments;
* a joint-and-survivor factor at 0% whose second life is a ZY resident pays in full until the horizon: (120 - 79) x 12 =
  492 payments; with no survivor share it is the first life's factor;
* a ZZ pensioner of 79 taking a lump sum of a 12,000 ZZD a year pension at 0% gets 1,000 x 23.81 ZZD.
"""

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..insurance.annuity import (
    Annuity,
    AnnuityPayoutType,
    AnnuityType,
    calculate_annuity_factor,
    calculate_life_expectancy,
)
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zz import ZZ_MORTALITY_Q

LIFE_ONLY = AnnuityPayoutType.LIFE_ONLY
JOINT = AnnuityPayoutType.JOINT_AND_SURVIVOR

#: The month's survival of a ZZ man at 79.
S = 1 - ZZ_MORTALITY_Q / 12
#: A ZZ man of 79's life annuity factor at 0% (the worked figure above).
ZZ_FACTOR_79 = sum(S**m for m in range(12)) + S**12 * sum((11 / 12) ** k for k in range(80))


def _model() -> LifeModel:
    return LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())


def _person(model, name="Ann", age=79, country="ZZ", gender=GenderAtBirth.MALE) -> Person:
    return Person(Family(model), name, age, 100, Spending(model, base_annual=0), country=country, gender=gender)


class TestPricingFunctions(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_the_worked_factor_stops_where_survival_falls_below_the_cutoff(self):
        self.assertLess(S**12 * (11 / 12) ** 80, 0.001)
        self.assertGreaterEqual(S**12 * (11 / 12) ** 79, 0.001)
        self.assertAlmostEqual(ZZ_FACTOR_79, 23.81, places=2)

    def test_life_expectancy_reads_the_countrys_table(self):
        self.assertAlmostEqual(calculate_life_expectancy(79, GenderAtBirth.MALE, country="ZZ"), 0.99, places=12)
        self.assertAlmostEqual(calculate_life_expectancy(79, GenderAtBirth.FEMALE, country="ZZ"), 0.995, places=12)
        self.assertAlmostEqual(calculate_life_expectancy(79, GenderAtBirth.OTHER, country="ZZ"), 0.995, places=12)
        self.assertAlmostEqual(calculate_life_expectancy(79, None, country="ZZ"), 0.9925, places=12)
        self.assertEqual(calculate_life_expectancy(70, GenderAtBirth.MALE, country="ZY"), 50.0)

    def test_annuity_factor_reads_the_countrys_table(self):
        self.assertAlmostEqual(
            calculate_annuity_factor(79, 0.0, LIFE_ONLY, gender=GenderAtBirth.MALE, country="ZZ"),
            ZZ_FACTOR_79,
            places=9,
        )
        self.assertEqual(calculate_annuity_factor(70, 0.0, LIFE_ONLY, gender=GenderAtBirth.MALE, country="ZY"), 600.0)

    def test_the_joint_life_reads_its_own_country(self):
        kwargs = {"gender": GenderAtBirth.MALE, "joint_age": 79, "joint_gender": GenderAtBirth.MALE}
        self.assertEqual(
            calculate_annuity_factor(79, 0.0, JOINT, country="ZZ", joint_country="ZY", survivor_percent=100, **kwargs),
            492.0,
        )
        self.assertAlmostEqual(
            calculate_annuity_factor(79, 0.0, JOINT, country="ZZ", survivor_percent=0, **kwargs), ZZ_FACTOR_79, places=9
        )

    def test_without_a_country_the_default_countrys_table_prices(self):
        for gender in (None, GenderAtBirth.MALE, GenderAtBirth.FEMALE, GenderAtBirth.OTHER):
            self.assertEqual(calculate_life_expectancy(65, gender), calculate_life_expectancy(65, gender, country="US"))
            self.assertEqual(
                calculate_annuity_factor(65, 3.0, LIFE_ONLY, gender=gender),
                calculate_annuity_factor(65, 3.0, LIFE_ONLY, gender=gender, country="US"),
            )


class TestAnnuityAndPension(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_a_zz_annuitant_is_priced_on_zzs_table(self):
        model = _model()
        person = _person(model)
        annuity = Annuity(person, annuity_type=AnnuityType.IMMEDIATE, balance=99000, rate_pct=0.0)
        self.assertTrue(annuity.annuitize())
        self.assertAlmostEqual(annuity.monthly_payout, 99000 / ZZ_FACTOR_79, places=6)
        self.assertAlmostEqual(annuity._expected_payout_months(GenderAtBirth.MALE), 0.99 * 12, places=9)
        self.assertEqual(annuity.exclusion_ratio, 1.0)

    def test_a_us_annuitant_of_the_same_age_is_priced_on_the_us_table(self):
        model = _model()
        person = _person(model, country="US")
        annuity = Annuity(person, annuity_type=AnnuityType.IMMEDIATE, balance=99000, rate_pct=0.0)
        annuity.annuitize()
        us_factor = calculate_annuity_factor(79, 0.0, LIFE_ONLY, gender=GenderAtBirth.MALE)
        self.assertEqual(annuity.monthly_payout, 99000 / us_factor)
        self.assertGreater(us_factor, 4 * ZZ_FACTOR_79)

    def test_a_zz_pensioners_lump_sum_is_priced_on_zzs_table(self):
        model = _model()
        person = _person(model)
        bank = BankAccount(owner=person, company="Bank", balance=0)
        Pension(
            person,
            company="Co",
            vesting_years=0,
            benefit_annual=12000,
            start_age=79,
            lump_sum=True,
            lump_sum_rate_pct=0.0,
        )
        model.step()
        paid = [e for e in model.ledger.entries if e.kind == FlowKind.BENEFIT and e.cause == "Co pension lump sum"]
        self.assertEqual(len(paid), 1)
        self.assertAlmostEqual(paid[0].amount, 1000 * ZZ_FACTOR_79, places=2)
        self.assertEqual(bank.currency, "ZZD")


if __name__ == "__main__":
    unittest.main()
