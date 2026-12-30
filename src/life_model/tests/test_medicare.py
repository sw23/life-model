# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tests for AGI history recording and the Medicare/IRMAA agent."""

import unittest
from types import SimpleNamespace

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.medicare import (
    irmaa_thresholds,
    medicare_annual_premium,
    medicare_lookback_magi,
    medicare_tier,
)
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..healthcare import Medicare
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType

#: A scenario that sets a Medicare amount drops the published amounts of later years: 2026's are kept in all of them.
ONLY_2026 = {"healthcare": {"medicare": {"part_b_base_monthly_premium": 202.90}}}


def _flat_model(start_year=2026, end_year=2040):
    """A model with zero CPI and zero medical inflation premium, so factors are exactly 1.0, and 2026's Medicare
    amounts."""
    cfg = FinancialConfig()
    cfg.apply_scenario("2026", ONLY_2026)
    cfg.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 0.0}})
    return LifeModel(start_year=start_year, end_year=end_year, config=cfg)


def _make_person(model, age, balance=5_000_000):
    family = Family(model)
    person = Person(family=family, name="P", age=age, retirement_age=90, spending=Spending(model, base_annual=0))
    BankAccount(owner=person, company="Bank", balance=balance, interest_pct=0)
    return person


class TestAGIHistory(unittest.TestCase):
    def test_settle_year_records_agi(self):
        """TaxUnit.settle_year records the unit's AGI: income before the standard/itemized deduction."""
        model = LifeModel(start_year=2026, end_year=2027)
        person = _make_person(model, age=40)
        person.income.add(IncomeType.ORDINARY, 100000)
        model.step_year()
        self.assertIn(2026, person.agi_history)
        self.assertAlmostEqual(person.agi_history[2026], 100000, places=2)

    def test_agi_floored_at_zero(self):
        """AGI never goes negative when deductions exceed income."""
        model = LifeModel(start_year=2026, end_year=2027)
        person = _make_person(model, age=40)
        model.step_year()
        self.assertEqual(person.agi_history[2026], 0.0)

    def test_married_couple_both_record_unit_agi(self):
        """Both spouses record the joint return's AGI (not a split)."""
        model = LifeModel(start_year=2026, end_year=2027)
        family = Family(model)
        a = Person(family=family, name="A", age=40, retirement_age=90, spending=Spending(model, base_annual=0))
        b = Person(family=family, name="B", age=40, retirement_age=90, spending=Spending(model, base_annual=0))
        BankAccount(owner=a, company="Bank", balance=1_000_000)
        a.get_married(b)
        a.income.add(IncomeType.ORDINARY, 150000)
        b.income.add(IncomeType.ORDINARY, 50000)
        model.step_year()
        self.assertEqual(a.agi_history[2026], b.agi_history[2026])
        self.assertGreater(a.agi_history[2026], 0)


class TestMedicare(unittest.TestCase):
    def test_not_eligible_before_65_no_charge(self):
        """No premiums are charged before the eligibility age."""
        model = _flat_model()
        person = _make_person(model, age=50)
        medicare = Medicare(person)
        model.step_year()
        self.assertEqual(medicare.stat_medical_costs, 0.0)
        self.assertEqual(person.stat_money_spent, 0.0)

    def test_a_birthday_on_the_1st_starts_it_the_month_before(self):
        # 42 CFR 407.10(a)(2)(i): 65 is attained the day before the birthday.
        for birth, day, months in (
            ("1961-07", 15, 6),
            ("1961-07", 1, 7),
            ("1961-07", None, 6),
            ("1962-01", 1, 1),
            ("1962-01", 2, 0),
        ):
            with self.subTest(birth=birth, day=day):
                model = _flat_model()
                person = Person(Family(model), "P", None, 90, Spending(model, 0), birth=birth, birth_day=day)
                BankAccount(owner=person, company="Bank", balance=100_000, interest_pct=0)
                medicare = Medicare(person)
                yearly = medicare.annual_premium()
                eligible = 0
                for _ in range(12):
                    eligible += medicare.is_eligible
                    model.step()
                self.assertAlmostEqual(medicare.stat_medical_costs, yearly * months / 12, places=2)
                self.assertEqual(eligible, months)

    def test_below_threshold_pays_base_premium(self):
        """MAGI below the first IRMAA threshold pays base Part B + Part D only."""
        model = _flat_model()
        person = _make_person(model, age=70)
        person.agi_history[model.year - 2] = 50000
        medicare = Medicare(person)
        cfg = model.config.healthcare.medicare
        expected = (cfg.irmaa_tiers[0].part_b_monthly + cfg.part_d_base_monthly_premium) * 12
        self.assertAlmostEqual(medicare.annual_premium(), expected, places=6)

    def test_one_tier_over_pays_base_plus_surcharge(self):
        """MAGI one dollar over the first threshold pays the tier-1 premium + Part D surcharge."""
        model = _flat_model()
        person = _make_person(model, age=70)
        cfg = model.config.healthcare.medicare
        person.agi_history[model.year - 2] = cfg.irmaa_tiers[1].magi_min_single + 1
        medicare = Medicare(person)
        tier1 = cfg.irmaa_tiers[1]
        expected = (tier1.part_b_monthly + cfg.part_d_base_monthly_premium + tier1.part_d_monthly_surcharge) * 12
        self.assertAlmostEqual(medicare.annual_premium(), expected, places=6)

    def test_exactly_at_threshold_stays_in_lower_tier(self):
        """IRMAA applies only when MAGI exceeds the threshold (a cliff, not >=)."""
        model = _flat_model()
        person = _make_person(model, age=70)
        cfg = model.config.healthcare.medicare
        person.agi_history[model.year - 2] = cfg.irmaa_tiers[1].magi_min_single
        medicare = Medicare(person)
        expected = (cfg.irmaa_tiers[0].part_b_monthly + cfg.part_d_base_monthly_premium) * 12
        self.assertAlmostEqual(medicare.annual_premium(), expected, places=6)

    def test_mfj_uses_married_thresholds(self):
        """A married person is assessed against the MFJ threshold column."""
        model = _flat_model()
        family = Family(model)
        a = Person(family=family, name="A", age=70, retirement_age=65, spending=Spending(model, base_annual=0))
        b = Person(family=family, name="B", age=70, retirement_age=65, spending=Spending(model, base_annual=0))
        BankAccount(owner=a, company="Bank", balance=1_000_000)
        a.get_married(b)
        cfg = model.config.healthcare.medicare
        # A MAGI over the single threshold but under the MFJ threshold stays at the base premium.
        magi = cfg.irmaa_tiers[1].magi_min_single + 1000
        self.assertLess(magi, cfg.irmaa_tiers[1].magi_min_married_filing_jointly)
        a.agi_history[model.year - 2] = magi
        medicare = Medicare(a)
        expected = (cfg.irmaa_tiers[0].part_b_monthly + cfg.part_d_base_monthly_premium) * 12
        self.assertAlmostEqual(medicare.annual_premium(), expected, places=6)

    def test_lookback_uses_year_minus_two(self):
        """Raising year-N AGI above a tier boundary raises premiums in year N+2 exactly."""
        model = _flat_model(start_year=2026, end_year=2032)
        person = _make_person(model, age=66)
        medicare = Medicare(person)
        cfg = model.config.healthcare.medicare
        base_annual = (cfg.irmaa_tiers[0].part_b_monthly + cfg.part_d_base_monthly_premium) * 12
        tier1 = cfg.irmaa_tiers[1]
        tier1_annual = (tier1.part_b_monthly + cfg.part_d_base_monthly_premium + tier1.part_d_monthly_surcharge) * 12

        premiums_by_year = {}
        # One-time income spike in 2028 pushes that year's AGI into (only) the first IRMAA tier.
        for _ in model.get_year_range():
            if model.year == 2028:
                person.income.add(IncomeType.ORDINARY, 130000)
            model.step_year()
            premiums_by_year[model.year - 1] = medicare.stat_medical_costs

        self.assertGreater(person.agi_history[2028], tier1.magi_min_single)
        self.assertLess(person.agi_history[2028], cfg.irmaa_tiers[2].magi_min_single)
        # 2029 (lookback to 2027, AGI 0) still pays base; 2030 (lookback to 2028) pays tier 1;
        # 2031 (lookback to 2029, AGI 0) drops back to base.
        self.assertAlmostEqual(premiums_by_year[2029], base_annual, places=6)
        self.assertAlmostEqual(premiums_by_year[2030], tier1_annual, places=6)
        self.assertAlmostEqual(premiums_by_year[2031], base_annual, places=6)

    def test_lookback_falls_back_to_earliest_available(self):
        """With no year-2 record, the earliest recorded AGI is used; with none at all, 0."""
        model = _flat_model()
        person = _make_person(model, age=70)
        medicare = Medicare(person)
        self.assertEqual(medicare.lookback_magi(), 0.0)
        person.agi_history[model.year - 1] = 250000  # only last year recorded
        self.assertEqual(medicare.lookback_magi(), 250000)

    def test_premium_flows_through_settlement(self):
        """The premium lands in stat_money_spent via the bill path."""
        model = _flat_model()
        person = _make_person(model, age=70)
        Medicare(person)
        model.step_year()
        cfg = model.config.healthcare.medicare
        expected = (cfg.irmaa_tiers[0].part_b_monthly + cfg.part_d_base_monthly_premium) * 12
        self.assertAlmostEqual(person.stat_money_spent, expected, places=2)


def _tiers_paid(model, person, magi_and_status, year):
    """The Part B amount for ``year`` with a return of (MAGI, status) two years before it."""
    magi, status = magi_and_status
    record = us_profile(person)
    record.agi_history = {year - 2: magi}
    record.tax_returns = {} if status is None else {year - 2: SimpleNamespace(filing_status=status.name)}
    return medicare_tier(person, medicare_lookback_magi(person, year), year).part_b_monthly


class TestSurchargeTable(unittest.TestCase):
    """CMS, "2026 Medicare Parts A & B Premiums and Deductibles"; 42 USC 1395r(i)(3) and (5); 20 CFR 418.1115."""

    S, J, M = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY, FilingStatus.MARRIED_FILING_SEPARATELY

    def setUp(self):
        config = FinancialConfig()
        config.apply_scenario("2026", ONLY_2026)
        config.apply_scenario("rate", {"economy": {"inflation": 2.5}})
        self.model = LifeModel(start_year=2026, end_year=2032, config=config)
        self.person = _make_person(self.model, age=70)

    def assert_paid(self, year, rows):
        for magi, status, expected in rows:
            with self.subTest(year=year, magi=magi, status=status):
                self.assertEqual(_tiers_paid(self.model, self.person, (magi, status), year), expected)

    def test_2026_amounts(self):
        rows = [(50_000, 202.90), (120_000, 284.10), (150_000, 405.80), (190_000, 527.50), (300_000, 649.20)]
        self.assert_paid(2026, [(magi, self.S, paid) for magi, paid in [*rows, (600_000, 689.90)]])

    def test_every_edge_belongs_to_the_lower_tier_except_the_top_one(self):
        self.assert_paid(2026, [(109_000, self.S, 202.90), (205_000, self.S, 527.50), (410_000, self.J, 527.50)])
        self.assert_paid(2026, [(499_999, self.S, 649.20), (500_000, self.S, 689.90)])
        self.assert_paid(2026, [(749_999, self.J, 649.20), (750_000, self.J, 689.90)])
        self.assert_paid(2026, [(109_000, self.M, 202.90), (109_001, self.M, 649.20)])
        self.assert_paid(2026, [(390_999, self.M, 649.20), (391_000, self.M, 689.90)])

    def test_projected_thresholds_are_rounded_to_a_thousand(self):
        # 109,000 x 1.025 = 111,725 -> 112,000 (224,000 joint); 137,000 x 1.025 = 140,425 -> 140,000 (280,000).
        self.assert_paid(2027, [(112_000, self.S, 202.90), (112_001, self.S, 284.10)])
        self.assert_paid(2027, [(140_000, self.S, 284.10), (140_001, self.S, 405.80)])
        self.assert_paid(2027, [(224_000, self.J, 202.90), (224_001, self.J, 284.10), (280_001, self.J, 405.80)])

    def test_the_top_threshold_stands_still_until_2028(self):
        self.assert_paid(2027, [(499_999, self.S, 649.20), (500_000, self.S, 689.90), (750_000, self.J, 689.90)])
        # 2029: 500,000 x 1.025^2 = 525,312 -> 525,000, and one and a half times that on a joint return.
        self.assert_paid(2029, [(524_999, self.S, 649.20), (525_000, self.S, 689.90)])
        self.assert_paid(2029, [(787_499, self.J, 649.20), (787_500, self.J, 689.90)])

    def test_separate_returns_take_the_first_threshold_off_the_top_one(self):
        # 2027: 500,000 - 112,000. 2029: 525,000 less 109,000 x 1.025^3 = 117,381 -> 117,000.
        self.assert_paid(2027, [(387_999, self.M, 649.20), (388_000, self.M, 689.90)])
        self.assert_paid(2029, [(407_999, self.M, 649.20), (408_000, self.M, 689.90)])

    def test_a_table_with_fewer_tiers(self):
        medicare = self.model.config.healthcare.medicare
        everyone, first = medicare.irmaa_tiers[:2]
        no_surcharge = medicare.model_copy(update={"irmaa_tiers": [everyone]})
        # A tier that starts at 0 on a single return has no multiple for a joint one.
        two = medicare.model_copy(update={"irmaa_tiers": [everyone, first.model_copy(update={"magi_min_single": 0})]})
        for config, thresholds, paid in ((no_surcharge, [], 202.90), (two, [0], 284.10)):
            self.model.config.healthcare.medicare = config
            self.assertEqual(irmaa_thresholds(self.model, self.J), thresholds)
            self.assertEqual(_tiers_paid(self.model, self.person, (900_000, self.J), 2026), paid)


class TestPublishedYears(unittest.TestCase):
    """CMS, "2027 Medicare Parts A & B Premiums and Deductibles" (17 November 2026), and what follows it."""

    S, J, M = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY, FilingStatus.MARRIED_FILING_SEPARATELY

    def _model(self, start_year, **medicare):
        config = FinancialConfig()
        healthcare = {"medical_inflation_premium": 1.0, **({"medicare": medicare} if medicare else {})}
        config.apply_scenario("rates", {"economy": {"inflation": 2.5}, "healthcare": healthcare})
        return LifeModel(start_year=start_year, end_year=start_year + 8, config=config)

    def assert_paid(self, model, year, rows):
        person = _make_person(model, age=70)
        for magi, status, expected in rows:
            with self.subTest(year=year, magi=magi, status=status):
                self.assertEqual(_tiers_paid(model, person, (magi, status), year), expected)

    def test_2027_amounts(self):
        single = [(112_000, 209.40), (112_001, 293.10), (141_001, 418.80), (177_001, 544.40), (212_001, 670.00)]
        rows = [(magi, self.S, paid) for magi, paid in [*single, (500_000, 711.80)]]
        rows += [
            (224_000, self.J, 209.40),
            (224_001, self.J, 293.10),
            (424_001, self.J, 670.00),
            (750_000, self.J, 711.80),
        ]
        rows += [(112_001, self.M, 670.00), (387_999, self.M, 670.00), (388_000, self.M, 711.80)]
        for start_year in (2026, 2027):  # whatever year the run starts
            self.assert_paid(self._model(start_year), 2027, rows)

    def test_2026_keeps_its_own(self):
        self.assert_paid(self._model(2026), 2026, [(109_001, self.S, 284.10), (112_001, self.S, 284.10)])

    def test_later_years_grow_from_2027(self):
        model = self._model(2026)
        # 112,000 x 1.025^2 = 117,670 -> 118,000; the top one from 2027's too: 500,000 x 1.025^2 = 525,312 -> 525,000.
        self.assertEqual([irmaa_thresholds(model, self.S, 2029)[i] for i in (0, -1)], [118_000, 525_000])
        person = _make_person(model, age=70)
        # 12 x (209.40 + 41.33), up 3.5% a year (2.5% inflation and the 1% medical premium).
        for year, growth in ((2026, None), (2027, 1), (2028, 1.035), (2029, 1.035**2)):
            expected = 12 * 241.89 if growth is None else 12 * 250.73 * growth
            self.assertAlmostEqual(medicare_annual_premium(person, year), expected, places=6)

    def test_a_run_that_starts_after_the_last_published_year_starts_from_its_amounts(self):
        person = _make_person(self._model(2030), age=70)
        self.assertAlmostEqual(medicare_annual_premium(person, 2030), 12 * 250.73, places=6)
        self.assertAlmostEqual(medicare_annual_premium(person, 2031), 12 * 250.73 * 1.035, places=6)

    def test_a_scenario_s_amounts_hold_past_a_published_year(self):
        model = self._model(2026, part_d_base_monthly_premium=0.0)
        person = _make_person(model, age=70)
        self.assertAlmostEqual(medicare_annual_premium(person, 2027), 12 * 202.90 * 1.035, places=6)
        # The eligibility age is not one of the amounts.
        self.assertIn(2027, self._model(2026, eligibility_age=67).config.healthcare.medicare.years)


class TestSurchargeFilingStatus(unittest.TestCase):
    """The thresholds are those of the filing status on the return the income comes from (20 CFR 418.1120(b))."""

    def test_the_return_two_years_back_decides(self):
        model = _flat_model()
        person = _make_person(model, age=70)
        rows = {
            FilingStatus.MARRIED_FILING_JOINTLY: 202.90,
            FilingStatus.SINGLE: 405.80,
            FilingStatus.HEAD_OF_HOUSEHOLD: 405.80,
            FilingStatus.QUALIFYING_SURVIVING_SPOUSE: 405.80,
            FilingStatus.MARRIED_FILING_SEPARATELY: 649.20,
        }
        for now in (FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY):
            person.filing_status = now
            for then, expected in rows.items():
                self.assertEqual(_tiers_paid(model, person, (150_000, then), 2028), expected, (now, then))

    def test_without_a_return_the_current_status_decides(self):
        model = _flat_model()
        person = _make_person(model, age=70)
        for now, expected in ((FilingStatus.SINGLE, 405.80), (FilingStatus.MARRIED_FILING_JOINTLY, 202.90)):
            person.filing_status = now
            self.assertEqual(_tiers_paid(model, person, (150_000, None), 2028), expected)

    def _couple(self, end_year=2032):
        """A couple of 76 with a 150,000 pension, and prices that rise 2% a year for medical care only."""
        cfg = FinancialConfig()
        cfg.apply_scenario("2026", ONLY_2026)
        cfg.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 2.0}})
        model = LifeModel(start_year=2026, end_year=end_year, config=cfg)
        family = Family(model)
        people = [
            Person(family=family, name=n, age=76, retirement_age=60, spending=Spending(model, base_annual=0))
            for n in ("A", "B")
        ]
        for person in people:
            BankAccount(owner=person, company="Bank", balance=5_000_000, interest_pct=0)
        return model, *people

    def _premiums(self, model, person, change):
        """The person's premium by year, with 150,000 of income every year and ``change`` at the end of 2028."""
        medicare, paid = Medicare(person), {}
        while model.year <= model.end_year:
            year = model.year
            person.income.add(IncomeType.ORDINARY, 150_000)
            for month in range(12):
                if year == 2028 and month == 11:
                    change()
                model.step()
            paid[year] = medicare.stat_medical_costs
        return paid

    def test_a_widow_s_first_two_years_read_the_joint_returns(self):
        model, a, b = self._couple()
        a.get_married(b)
        paid = self._premiums(model, a, b.die)
        self.assertEqual(us_profile(a).tax_returns[2028].filing_status, "MARRIED_FILING_JOINTLY")
        self.assertEqual(us_profile(a).tax_returns[2029].filing_status, "SINGLE")
        # 12 x (202.90 + 38.99), up 2% a year, for the joint returns of 2027 and 2028 (150,000 is under 218,000).
        self.assertAlmostEqual(paid[2029], 12 * 241.89 * 1.02**3, delta=0.06)
        self.assertAlmostEqual(paid[2030], 12 * 241.89 * 1.02**4, delta=0.06)
        # From 2031 the income is on the survivor's own return: 12 x (405.80 + 38.99 + 37.50).
        self.assertAlmostEqual(paid[2031], 12 * 482.29 * 1.02**5, delta=0.06)

    def test_a_marriage_waits_two_years_too(self):
        model, a, b = self._couple()
        paid = self._premiums(model, a, lambda: a.get_married(b))
        self.assertAlmostEqual(paid[2029], 12 * 482.29 * 1.02**3, delta=0.06)  # 2027's single return
        self.assertAlmostEqual(paid[2030], 12 * 241.89 * 1.02**4, delta=0.06)  # 2028's joint one


if __name__ == "__main__":
    unittest.main()
