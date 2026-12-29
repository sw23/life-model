# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An annuity's price is actuarially equivalent to its payments: the premium is their expected present value at the
rate its reserve is credited, on the life table's annual survival.

Worked figures. In ZY nobody dies before the projection horizon of 120, so an annuitant of 110 is paid exactly 120
times. At 3% a year, credited as 1.03^(1/12) - 1 a month, with v = 1.03^(-1/12):

* one year of payments of 1 in advance is worth A = (1 - v^12) / (1 - v) = 11.8390;
* a level annuity costs A x (1 - 1.03^-10) / (1 - 1 / 1.03) = A x 8.7861 = 104.0183, so 100,000 buys 961.37 a month;
* one that rises 3% each January costs the same A for every year (the rise cancels the discount), 10 x A = 118.3895, so
  100,000 buys 844.67 a month at first;
* that contract is expected to return 844.67 x 12 x (1.03^10 - 1) / 0.03 = 116,198 in all, the increases included
  (Treas. Reg. §1.72-5(a)(5)), so its exclusion ratio is 100,000 / 116,198 = 86.06%.

ZZ's table has ``q`` = 1% for a man of 79 and 1.0 from 80: he survives a month at 79 with s = 0.99^(1/12), is paid once
at 80 with chance 0.99, and never again.
"""

import unittest

from ..insurance.annuity import Annuity, AnnuityPayoutType, AnnuityType, calculate_annuity_factor
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config

LIFE_ONLY = AnnuityPayoutType.LIFE_ONLY
V = 1.03 ** (-1 / 12)
#: A year of monthly payments of 1 in advance, at 3% a year.
YEAR = (1 - V**12) / (1 - V)
LEVEL_FACTOR = YEAR * (1 - 1.03**-10) / (1 - 1 / 1.03)
RISING_FACTOR = 10 * YEAR
#: The payments of the first 10 years in units of the first, rising 3% each January.
RISING_TOTAL = 12 * (1.03**10 - 1) / 0.03


def _annuitant(start="2026-01", *, age=110, country="ZY", years=11) -> Person:
    model = LifeModel(start=start, end_year=2026 + years, seed=1, config=stub_fx_config())
    spending = Spending(model, base_annual=0)
    return Person(Family(model), "Ann", age, 100, spending, country=country, gender=GenderAtBirth.MALE)


def _annuity(person, **contract) -> Annuity:
    contract = {"annuity_type": AnnuityType.IMMEDIATE, "balance": 100000, "rate_pct": 3.0, **contract}
    return Annuity(person, **contract)


class TestPriceOfAnAnnuity(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_the_worked_figures(self):
        self.assertAlmostEqual(YEAR, 11.8390, places=4)
        self.assertAlmostEqual(LEVEL_FACTOR, 104.0183, places=4)
        self.assertAlmostEqual(100000 / LEVEL_FACTOR, 961.37, places=2)
        self.assertAlmostEqual(100000 / RISING_FACTOR, 844.67, places=2)
        self.assertAlmostEqual(100000 / RISING_FACTOR * RISING_TOTAL, 116198, delta=1)

    def test_payments_are_discounted_at_the_rate_the_reserve_is_credited(self):
        for payout_type in AnnuityPayoutType:
            with self.subTest(payout_type=payout_type):
                factor = calculate_annuity_factor(
                    110, 3.0, payout_type, period_certain_years=5, joint_age=110, country="ZY"
                )
                self.assertAlmostEqual(factor, LEVEL_FACTOR, places=9)

    def test_twelve_months_survive_with_the_tables_annual_probability(self):
        s = 0.99 ** (1 / 12)
        factor = calculate_annuity_factor(79, 3.0, LIFE_ONLY, gender=GenderAtBirth.MALE, country="ZZ")
        self.assertAlmostEqual(factor, (1 - (s * V) ** 12) / (1 - s * V) + 0.99 / 1.03, places=9)

    def test_a_cola_rider_raises_the_price(self):
        for payout_type in AnnuityPayoutType:
            with self.subTest(payout_type=payout_type):
                factor = calculate_annuity_factor(
                    110, 3.0, payout_type, period_certain_years=5, joint_age=110, country="ZY", cola_percent=3.0
                )
                self.assertAlmostEqual(factor, RISING_FACTOR, places=9)

    def test_increases_are_weighted_by_survival(self):
        s = 0.99 ** (1 / 12)
        factor = calculate_annuity_factor(79, 3.0, LIFE_ONLY, gender=GenderAtBirth.MALE, country="ZZ", cola_percent=3.0)
        self.assertAlmostEqual(factor, (1 - (s * V) ** 12) / (1 - s * V) + 0.99, places=9)

    def test_the_first_increase_can_come_within_the_first_year(self):
        # 6 payments of 1, nine years of twelve at 1.03, 1.03^2, ..., and 6 at 1.03^10.
        factor = calculate_annuity_factor(
            110, 0.0, LIFE_ONLY, country="ZY", cola_percent=3.0, payments_before_increase=6
        )
        self.assertAlmostEqual(factor, 6 + 12 * sum(1.03**k for k in range(1, 10)) + 6 * 1.03**10, places=9)


class TestPayoutsOfAContract(unittest.TestCase):
    """The premium and its interest are worth the 120 payments to the horizon. The annuitant, who lives past it, is paid
    on."""

    def setUp(self):
        register_stub_countries(self)

    def _payouts(self, annuity) -> list[float]:
        annuity.model.run()
        paid = [
            e.amount for e in annuity.model.ledger.entries if e.kind == FlowKind.BENEFIT and e.cause == "annuity payout"
        ]
        self.assertGreater(len(paid), 120)
        self.assertAlmostEqual(sum(p * V**k for k, p in enumerate(paid[:120])), 100000, places=4)
        return paid[:120]

    def test_a_level_contract(self):
        annuity = _annuity(_annuitant())
        paid = self._payouts(annuity)
        self.assertAlmostEqual(paid[0], 961.37, places=2)
        self.assertAlmostEqual(paid[-1], paid[0], places=5)

    def test_a_rising_contract_starts_lower_and_is_worth_the_same(self):
        annuity = _annuity(_annuitant(), cola_pct=3.0)
        paid = self._payouts(annuity)
        self.assertAlmostEqual(paid[0], 844.67, places=2)
        self.assertAlmostEqual(paid[12], 844.67 * 1.03, places=2)
        self.assertAlmostEqual(paid[-1], paid[0] * 1.03**9, places=5)

    def test_a_contract_bought_in_july_rises_first_after_six_payments(self):
        annuity = _annuity(_annuitant("2026-07"), cola_pct=3.0)
        paid = self._payouts(annuity)
        self.assertAlmostEqual(paid[5], paid[0], places=9)
        self.assertAlmostEqual(paid[6], paid[0] * 1.03, places=9)
        self.assertAlmostEqual(paid[-1], paid[0] * 1.03**10, places=5)

    def test_a_stated_payout_is_not_repriced(self):
        annuity = _annuity(_annuitant(), cola_pct=3.0, payout_monthly=900)
        annuity.annuitize()
        self.assertEqual(annuity.monthly_payout, 900)


class TestExclusionRatioOfARisingAnnuity(unittest.TestCase):
    """The expected return counts the increases the contract provides for (Treas. Reg. §1.72-5(a)(5))."""

    def setUp(self):
        register_stub_countries(self)

    def test_a_purchased_contract(self):
        annuity = _annuity(_annuitant(), cola_pct=3.0)
        annuity.annuitize()
        self.assertAlmostEqual(annuity.exclusion_ratio, 0.8606, places=4)
        level = _annuity(_annuitant())
        level.annuitize()
        self.assertAlmostEqual(level.exclusion_ratio, 100000 / (100000 / LEVEL_FACTOR * 120), places=9)

    def test_a_contract_already_paying(self):
        # 1,000 a month rising 3%: 137,567 expected, of which 50,000 is basis.
        for payout_type in (LIFE_ONLY, AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN):
            with self.subTest(payout_type=payout_type):
                annuity = _annuity(
                    _annuitant(),
                    balance=0,
                    payout_type=payout_type,
                    payout_monthly=1000,
                    basis=50000,
                    in_payout=True,
                    cola_pct=3.0,
                )
                self.assertAlmostEqual(annuity.exclusion_ratio, 50000 / (1000 * RISING_TOTAL), places=9)


if __name__ == "__main__":
    unittest.main()
