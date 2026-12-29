# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The untaxed share of an annuity's payments: the investment in the contract over the expected return (IRC §72(b)(1),
(c)(3)).

A U.S. contract for one life uses the multiples of Treas. Reg. §1.72-9, Table V, which stand as they are for monthly
payments (§1.72-5(a)(2)(i)), with the investment less the value of a guarantee (§1.72-7(b)). The worked figures are the
regulation's own examples, and a man who pays 100,000 at 5%: 100,000 / (740.42 x 12 x 20.0) at 65, and
100,000 / (2,339.33 x 12 x 5.0) at 90. A joint contract, and one of another country, counts the payments of the life
table that prices it.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.annuity_tables import (
    EXPECTED_RETURN_MULTIPLES,
    expected_return_multiple,
    refund_feature_percent,
    temporary_multiple,
)
from ..insurance.annuity import (
    Annuity,
    AnnuityPayoutType,
    AnnuityType,
    calculate_annuity_factor,
    calculate_life_expectancy,
)
from ..model import LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending
from ..people.types import MortalityMode
from .stub_countries import register_stub_countries, stub_fx_config

CERTAIN = AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN
JOINT = AnnuityPayoutType.JOINT_AND_SURVIVOR
MALE, FEMALE = GenderAtBirth.MALE, GenderAtBirth.FEMALE


def _person(age=65, gender=MALE, *, family=None, **person) -> Person:
    family = family or Family(LifeModel(start_year=2027, end_year=2030))
    person = Person(family, "Ann", age, 60, Spending(family.model, 0), gender=gender, **person)
    BankAccount(person, company="Bank", balance=0, interest_pct=0)
    return person


def _bought(person, **contract) -> Annuity:
    contract = {"annuity_type": AnnuityType.IMMEDIATE, "balance": 100000, "rate_pct": 5.0, **contract}
    annuity = Annuity(person, **contract)
    annuity.annuitize()
    return annuity


def _paying(person, monthly, basis, **contract) -> Annuity:
    return Annuity(
        person,
        annuity_type=AnnuityType.IMMEDIATE,
        payout_monthly=monthly,
        basis=basis,
        in_payout=True,
        **contract,
    )


class TestTheRegulationsTables(unittest.TestCase):
    def test_table_v(self):
        self.assertEqual((len(EXPECTED_RETURN_MULTIPLES), EXPECTED_RETURN_MULTIPLES[0]), (111, 76.6))
        # The ends and the ages of the regulation's examples (§§1.72-5 and 1.72-7).
        for age, multiple in ((5, 76.6), (60, 24.2), (65, 20.0), (66, 19.2), (70, 16.0), (90, 5.0), (115, 0.5)):
            self.assertEqual(expected_return_multiple(age), multiple)
        self.assertEqual(list(EXPECTED_RETURN_MULTIPLES), sorted(EXPECTED_RETURN_MULTIPLES, reverse=True))

    def test_ages_off_the_table_take_its_ends(self):
        self.assertEqual((expected_return_multiple(3), expected_return_multiple(118)), (76.6, 0.5))

    def test_table_vii(self):
        # §1.72-7(b) Example 2; (e) Example 2, both lives; and entries of the table's corners.
        for age, years, percent in ((65, 18, 15), (70, 10, 11), (60, 20, 11), (5, 1, 0), (51, 19, 4), (90, 10, 53)):
            with self.subTest(age=age, years=years):
                self.assertEqual(refund_feature_percent(age, years), percent)
        self.assertEqual(refund_feature_percent(65, 0), 0)

    def test_table_viii(self):
        # §1.72-5(a)(3): 60 years old, 5 years: 3,528 / 720 = 4.9.
        self.assertAlmostEqual(temporary_multiple(60, 5), 4.9, delta=0.05)


class TestOneLife(unittest.TestCase):
    def test_the_worked_figures(self):
        for age, gender, monthly, share in ((65, MALE, 740.42, 0.5627), (90, MALE, 2339.33, 0.7125)):
            with self.subTest(age=age):
                annuity = _bought(_person(age, gender))
                self.assertAlmostEqual(annuity.monthly_payout, monthly, places=2)
                self.assertAlmostEqual(annuity.exclusion_ratio, share, places=4)

    def test_the_multiple_does_not_depend_on_sex(self):
        for gender in (MALE, FEMALE):
            self.assertAlmostEqual(
                _paying(_person(gender=gender), 1000, 100000).exclusion_ratio, 100000 / 240000, places=12
            )

    def test_the_regulations_example(self):
        # §1.72-5(a)(1): 100 a month at 66 is an expected return of 23,040.
        self.assertAlmostEqual(_paying(_person(66), 100, 11520).exclusion_ratio, 0.5, places=12)

    def test_the_age_is_the_one_at_the_nearest_birthday(self):
        for birth, multiple in (("1961-08", 20.0), ("1961-07", 19.2), ("1961-01", 19.2)):  # 65 5/12, 65 1/2, 66
            with self.subTest(birth=birth):
                person = _person(2027 - 1961 - (birth != "1961-01"), birth=birth)
                self.assertAlmostEqual(_paying(person, 1000, 100000).exclusion_ratio, 100 / 12 / multiple, places=12)

    def test_a_year_s_taxable_payments(self):
        annuity = _bought(_person())
        annuity.model.step_year()
        self.assertAlmostEqual(annuity.stat_taxable_payouts, 3885, delta=1)

    def test_a_stated_share_is_kept(self):
        self.assertEqual(_paying(_person(), 1000, 100000, exclusion_pct=33.0).exclusion_ratio, 0.33)

    def test_a_basis_over_the_expected_return_is_all_of_it(self):
        self.assertEqual(_paying(_person(), 100, 100000).exclusion_ratio, 1.0)

    def test_an_income_that_rises(self):
        # At 113 the multiple is 0.7. Of 6.6962 alive, 1.19385 reach 114 and 0.11146 reach 115: the first year's
        # payments are 0.58914 of a year's, the second's 0.09747, the rest 0.00832. Rising 10% a year they add up to
        # (0.58914 + 1.1 x 0.09747 + 1.21 x 0.00832) / 0.69493 = 1.01654 times as much.
        annuity = _paying(_person(113), 1000, 1000, cola_pct=10)
        self.assertAlmostEqual(annuity.exclusion_ratio, 1000 / (12000 * 0.7 * 1.01654), places=5)
        # From July the first increase comes after six payments.
        person = _person(113, family=Family(LifeModel(start="2027-07", end_year=2030)), birth="1914-07")
        self.assertLess(_paying(person, 1000, 1000, cola_pct=10).exclusion_ratio, annuity.exclusion_ratio)


class TestGuaranteedPayments(unittest.TestCase):
    """§1.72-7(b): the investment is reduced by a percentage of the smaller of it and the amount guaranteed."""

    def test_the_regulations_example_2(self):
        # 21,053 for 100 a month at 65, 18 years certain: 15% of 21,053 off, 17,895 left, over 24,000.
        annuity = _paying(_person(), 100, 21053, payout_type=CERTAIN, payments_left=216)
        self.assertAlmostEqual(annuity.exclusion_ratio, 0.85 * 21053 / 24000, places=9)

    def test_a_guarantee_below_the_investment(self):
        # (e) Example 2: 4,146 a year at 70, 10 years certain, 42,398 invested: 11% of 41,460 = 4,560.60 off.
        annuity = _paying(_person(70), 4146 / 12, 42398, payout_type=CERTAIN, payments_left=120)
        self.assertAlmostEqual(annuity.exclusion_ratio, 37837.40 / 66336, places=9)

    def test_the_years_are_rounded_to_the_nearest(self):
        for left, percent in ((5, 0), (6, 7), (113, 49), (114, 53)):  # at 90: 0, 1, 9 and 10 years
            with self.subTest(left=left):
                annuity = _paying(_person(90), 2000, 60000, payout_type=CERTAIN, payments_left=left)
                expected = (60000 - percent / 100 * min(60000, 2000 * left)) / 120000
                self.assertAlmostEqual(annuity.exclusion_ratio, expected, places=9)

    def test_a_contract_bought_in_the_run(self):
        annuity = _bought(_person(75), payout_type=CERTAIN, period_certain_years=10)
        guaranteed = 120 * annuity.monthly_payout
        expected = (100000 - 0.17 * min(100000, guaranteed)) / (150 * annuity.monthly_payout)
        self.assertAlmostEqual(annuity.exclusion_ratio, expected, places=9)

    def test_an_heir_recovers_the_rest_of_the_investment_first(self):
        # §1.72-11(c)(2), Example 6: 3,600 for 75 a month at 60, ten years certain. After five years 15.9% of 4,500 has been
        # untaxed; the heir's payments are untaxed until the rest, 38.46 payments, is recovered.
        family = Family(LifeModel(start_year=2027, end_year=2040, checks="strict"))
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 65, "birth": "1966-12"}
        annuity = _paying(_person(60, family=family, **dies), 75, 3600, payout_type=CERTAIN, payments_left=120)
        heir = _person(30, family=family)
        self.assertAlmostEqual(annuity.exclusion_ratio, 3456 / 21780, places=9)
        for _ in range(60):
            family.model.step()
        self.assertIs(annuity.person, heir)
        self.assertAlmostEqual(annuity.basis, 3600 - 3456 / 21780 * 4500, places=6)
        taxed = []
        for _ in range(60):
            before = annuity.stat_taxable_payouts
            family.model.step()
            taxed.append(annuity.stat_taxable_payouts - before)
        self.assertEqual(taxed[:38], [0.0] * 38)
        self.assertAlmostEqual(taxed[38], 39 * 75 - (3600 - 3456 / 21780 * 4500), places=6)
        self.assertEqual(taxed[39:], [75.0] * 21)

    def test_an_heir_who_was_already_paid(self):
        annuity = _paying(_person(), 1000, 30000, payout_type=CERTAIN, payments_left=60, annuitant_deceased=True)
        self.assertEqual((annuity.exclusion_ratio, annuity.basis), (1.0, 30000))


class TestTheLifeTableThatPrices(unittest.TestCase):
    """What the regulation's one-life tables are not used for."""

    def test_two_lives(self):
        family = Family(LifeModel(start_year=2027, end_year=2030))
        owner, joint = _person(70, family=family), _person(67, FEMALE, family=family)
        annuity = _bought(owner, payout_type=JOINT, joint_annuitant=joint, survivor_pct=50.0)
        terms = {"joint_age": 67, "joint_gender": FEMALE, "survivor_percent": 50.0}
        payments = calculate_annuity_factor(70, 0.0, JOINT, gender=MALE, **terms)
        self.assertAlmostEqual(annuity.exclusion_ratio, 100000 / (annuity.monthly_payout * payments), places=12)

    def test_a_contract_of_another_country(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())
        # Nobody dies in ZY before 120: 600 payments at 70, guaranteed or not.
        for contract in ({}, {"payout_type": CERTAIN, "period_certain_years": 10}):
            with self.subTest(contract=contract):
                person = _person(70, family=Family(model), country="ZY")
                annuity = _bought(person, **contract)
                self.assertAlmostEqual(annuity.exclusion_ratio, 100000 / (annuity.monthly_payout * 600), places=12)

    def test_life_expectancy_counts_the_year_of_death(self):
        # The SSA's published period life expectancies at birth for the 2023 table.
        self.assertAlmostEqual(calculate_life_expectancy(0, MALE), 75.79, places=2)
        self.assertAlmostEqual(calculate_life_expectancy(0, FEMALE), 81.06, places=2)


if __name__ == "__main__":
    unittest.main()
