# Copyright 2023 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig, default_financial_config
from ..countries.us.agents.social_security import Income, SocialSecurity
from ..countries.us.config import EarningsTestConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .helpers import run_months

# TODO - Add unit test for the scenario below:
# For example a person who had maximum-taxable earnings in each year since
# age 22 and who retires at age 62 in 2023 would have an AIME equal to
# $12,427. Based on this AIME amount and the bend points $1,115 and $6,721,
# the PIA would equal $3,653.30. This person would receive a reduced benefit
# based on the $3,653.30 PIA.


# Test the two scenarios detailed at this URL:
# https://www.ssa.gov/oact/ProgData/retirebenefit1.html
example_caseA_earnings = (
    (1983, 14249, 3.9749, 56639),
    (1984, 15134, 3.7542, 56817),
    (1985, 15828, 3.6008, 56994),
    (1986, 16349, 3.497, 57173),
    (1987, 17446, 3.2874, 57352),
    (1988, 18362, 3.1331, 57530),
    (1989, 19149, 3.0138, 57710),
    (1990, 20095, 2.8807, 57887),
    (1991, 20908, 2.7772, 58066),
    (1992, 22053, 2.6411, 58244),
    (1993, 22311, 2.6186, 58423),
    (1994, 22980, 2.5502, 58602),
    (1995, 23974, 2.4519, 58781),
    (1996, 25223, 2.3376, 58960),
    (1997, 26776, 2.2087, 59139),
    (1998, 28262, 2.0988, 59317),
    (1999, 29927, 1.988, 59496),
    (2000, 31677, 1.8839, 59675),
    (2001, 32529, 1.84, 59852),
    (2002, 32954, 1.8217, 60032),
    (2003, 33860, 1.7782, 60211),
    (2004, 35539, 1.6992, 60389),
    (2005, 36948, 1.6392, 60567),
    (2006, 38760, 1.5672, 60745),
    (2007, 40639, 1.4992, 60925),
    (2008, 41695, 1.4655, 61103),
    (2009, 41187, 1.4879, 61282),
    (2010, 42283, 1.4536, 61461),
    (2011, 43735, 1.4094, 61640),
    (2012, 45231, 1.3667, 61818),
    (2013, 45941, 1.3495, 61996),
    (2014, 47709, 1.3032, 62175),
    (2015, 49511, 1.2594, 62354),
    (2016, 50214, 1.2453, 62533),
    (2017, 52096, 1.2038, 62711),
    (2018, 54138, 1.1616, 62889),
    (2019, 56326, 1.1197, 63068),
    (2020, 58082, 1.0889, 63247),
    (2021, 63425, 1, 63425),
    (2022, 65712, 1, 65712),
)

example_caseB_earnings = (
    (1983, 35700, 3.3021, 117886),
    (1984, 37800, 3.1188, 117890),
    (1985, 39600, 2.9913, 118457),
    (1986, 42000, 2.9051, 122015),
    (1987, 43800, 2.731, 119616),
    (1988, 45000, 2.6028, 117124),
    (1989, 48000, 2.5036, 120174),
    (1990, 51300, 2.3931, 122766),
    (1991, 53400, 2.3071, 123200),
    (1992, 55500, 2.1941, 121771),
    (1993, 57600, 2.1754, 125301),
    (1994, 60600, 2.1185, 128381),
    (1995, 61200, 2.0369, 124656),
    (1996, 62700, 1.9419, 121756),
    (1997, 65400, 1.8348, 119998),
    (1998, 68400, 1.7436, 119260),
    (1999, 72600, 1.6515, 119901),
    (2000, 76200, 1.565, 119252),
    (2001, 80400, 1.5285, 122893),
    (2002, 84900, 1.5133, 128483),
    (2003, 87000, 1.4772, 128519),
    (2004, 87900, 1.4116, 124081),
    (2005, 90000, 1.3618, 122560),
    (2006, 94200, 1.3019, 122643),
    (2007, 97500, 1.2454, 121429),
    (2008, 102000, 1.2174, 124177),
    (2009, 106800, 1.2361, 132011),
    (2010, 106800, 1.2075, 128963),
    (2011, 106800, 1.1708, 125045),
    (2012, 110100, 1.1354, 125005),
    (2013, 113700, 1.1211, 127463),
    (2014, 117000, 1.0826, 126667),
    (2015, 118500, 1.0462, 123977),
    (2016, 118500, 1.0345, 122592),
    (2017, 127200, 1, 127200),
    (2018, 128400, 1, 128400),
    (2019, 132900, 1, 132900),
    (2020, 137700, 1, 137700),
    (2021, 142800, 1, 142800),
    (2022, 147000, 1, 147000),
)


class TestSocialSecurity(unittest.TestCase):
    def test_get_aime_caseA(self):
        model = LifeModel(start_year=1983)
        # Born on the 2nd: entitled from the month of the 62nd birthday, the month SSA's example reduces from.
        person = Person(
            family=Family(model),
            name="Test A",
            age=22,
            retirement_age=62,
            spending=Spending(model, 10000),
            birth="1961-01",
            birth_day=2,
        )
        self.assertEqual(person.get_year_at_age(62), 2023)

        income_history = []
        chk_scaled_income = []
        for year, income, _, scaled_income in example_caseA_earnings:
            income_history.append(Income(year, income))
            chk_scaled_income.append(scaled_income)

        ss = SocialSecurity(owner=person, claim_age=67, earnings_history=income_history)

        # Make sure the scaled income matches the example data
        indexed_income_history = ss.get_indexed_income_history()
        self.assertEqual(len(chk_scaled_income), len(indexed_income_history))
        for (
            chk,
            val,
        ) in zip(chk_scaled_income, indexed_income_history):
            self.assertEqual(chk, round(val))

        # Make sure the AIME matches the example data
        self.assertEqual(5052, ss.get_aime())

        # Make sure PIA matches the example data
        self.assertEqual(2263.30, ss.primary_insurance_amount(2023))
        # A check is in whole dollars: 2,263.30 x 70% = 1,584.31
        self.assertEqual(2263, ss.get_pia(2023))
        ss.withdrawal_start_age = 62
        self.assertEqual(1584, ss.get_pia(2023))

    def test_get_aime_caseB(self):
        model = LifeModel(start_year=1983)
        person = Person(family=Family(model), name="Test B", age=26, retirement_age=62, spending=Spending(model, 10000))
        self.assertEqual(person.get_year_at_age(66), 2023)

        income_history = []
        chk_scaled_income = []
        for year, income, _, scaled_income in example_caseB_earnings:
            income_history.append(Income(year, income))
            chk_scaled_income.append(scaled_income)

        ss = SocialSecurity(owner=person, claim_age=67, earnings_history=income_history, fra_from_birth_year=False)

        # Make sure the scaled income matches the example data
        indexed_income_history = ss.get_indexed_income_history()
        self.assertEqual(len(chk_scaled_income), len(indexed_income_history))
        for (
            chk,
            val,
        ) in zip(chk_scaled_income, indexed_income_history):
            self.assertEqual(chk, round(val))

        # Make sure the AIME matches the example data
        self.assertEqual(10503, ss.get_aime())

        # Make sure PIA matches the example data
        self.assertEqual(3627.10, ss.primary_insurance_amount(2023))
        self.assertEqual(3627, ss.get_pia(2023))

    def test_get_early_delayed_pia(self):
        model = LifeModel(start_year=1983)
        # Born on the 2nd, so the table's 62 (the month of the 62nd birthday) is the first month of entitlement.
        person = Person(
            family=Family(model),
            name="Test C",
            age=26,
            retirement_age=62,
            spending=Spending(model, 10000),
            birth="1957-01",
            birth_day=2,
        )
        # The table's row for a full retirement age of 67.
        ss = SocialSecurity(owner=person, fra_from_birth_year=False)

        # https://www.ssa.gov/oact/ProgData/ar_drc.html
        test_values = (
            (62, 70),
            (63, 75),
            (64, 80),
            (65, 86.667),
            (66, 93.333),
            (67, 100),
            (68, 108),
            (69, 116),
            (70, 124),
            (71, 124),
            (72, 124),
        )

        for age, pct in test_values:
            ss.withdrawal_start_age = age
            self.assertAlmostEqual(1000 * (pct / 100), ss.get_early_delayed_pia(1000), places=2)

    def test_variable_sanity_chk(self):
        # Get social security configuration (typed model)
        ss_config = default_financial_config().social_security

        # Make sure the last bend point year is accurate
        last_bend_points_year = ss_config.last_bend_points_year
        bend_points = ss_config.bend_points
        self.assertIn(last_bend_points_year, bend_points)
        self.assertNotIn(last_bend_points_year + 1, bend_points)

        # Make sure the last cost of living year is accurate
        last_cost_of_living_adj_year = ss_config.last_cost_of_living_adj_year
        cost_of_living_adj = ss_config.cost_of_living_adj
        self.assertIn(last_cost_of_living_adj_year, cost_of_living_adj)
        self.assertNotIn(last_cost_of_living_adj_year + 1, cost_of_living_adj)

        # Make sure the last avg wage index year is accurate
        last_avg_wage_index_year = ss_config.last_avg_wage_index_year
        avg_wage_index = ss_config.avg_wage_index
        last_avg_wage_index_increase = ss_config.last_avg_wage_index_increase
        self.assertIn(last_avg_wage_index_year, avg_wage_index)
        self.assertNotIn(last_avg_wage_index_year + 1, avg_wage_index)
        chk_pct = avg_wage_index[last_avg_wage_index_year] / avg_wage_index[last_avg_wage_index_year - 1]
        self.assertAlmostEqual(chk_pct * 100, last_avg_wage_index_increase + 100, places=2)


class TestSocialSecurityBenefitsAndWageBase(unittest.TestCase):
    """Per-year wage-base capping, benefit ledger routing/taxation, and extrapolation."""

    def _person(self, start_year=2020, age=67):
        model = LifeModel(start_year=start_year, end_year=start_year + 10)
        person = Person(family=Family(model), name="SS", age=age, retirement_age=62, spending=Spending(model, 10000))
        BankAccount(owner=person, company="Bank", balance=0)
        return model, person

    def test_wage_base_capping_uses_each_years_base(self):
        """AIME income is capped at each year's own wage base, not a single frozen value."""
        _, person = self._person()
        ss = SocialSecurity(owner=person, claim_age=67)
        ss.add_income_for_year(200000, 2024)
        ss.add_income_for_year(200000, 2025)
        by_year = {inc.year: inc.amount for inc in ss.income_history}
        # Published wage bases: 2024 = $168,600, 2025 = $176,100.
        self.assertEqual(by_year[2024], 168600)
        self.assertEqual(by_year[2025], 176100)

    def test_benefits_route_through_income_ledger(self):
        """Benefits deposit as cash and record an SS_BENEFIT ledger entry."""
        from ..tax.income import IncomeType

        model, person = self._person(start_year=2030, age=67)
        income_history = [(y, 60000) for y in range(1985, 2025)]
        ss = SocialSecurity(owner=person, claim_age=67, earnings_history=income_history)
        bank_before = person.bank_account_balance
        run_months(model, ss.pre_step)  # twelve monthly benefits
        yearly_pia = ss.get_pia() * 12
        self.assertGreater(yearly_pia, 0)
        self.assertAlmostEqual(person.bank_account_balance - bank_before, yearly_pia, places=2)
        self.assertTrue(any(e.income_type == IncomeType.SS_BENEFIT for e in person.income.entries))
        self.assertAlmostEqual(person.stat_ss_income, yearly_pia, places=6)

    def test_benefit_taxable_portion_zero_when_no_other_income(self):
        """A modest benefit with no other income falls below the provisional threshold."""
        _, person = self._person()
        ss = SocialSecurity(owner=person, claim_age=67)
        # $20k benefit, provisional = 0.5*20000 = 10000 < 25000 single threshold -> not taxable.
        self.assertEqual(ss._taxable_benefit_portion(20000), 0.0)

    def test_benefit_taxable_portion_capped_at_85_percent(self):
        """With high other income, up to 85% of the benefit is taxable."""
        _, person = self._person()
        ss = SocialSecurity(owner=person, claim_age=67)
        person.income.add_wages(100000, 100000)
        # Provisional income well above the upper threshold -> capped at 85% of the benefit.
        self.assertAlmostEqual(ss._taxable_benefit_portion(20000), 0.85 * 20000, places=2)

    def test_ineligible_person_gets_zero_aime(self):
        """Fewer than 40 credits yields no AIME/benefit (eligibility gating)."""
        _, person = self._person()
        # Only two years of income -> well under 40 credits.
        ss = SocialSecurity(owner=person, claim_age=67, earnings_history=[(2020, 50000), (2021, 50000)])
        self.assertEqual(ss.get_aime(), 0)

    def test_cost_of_living_adj_uses_long_run_beyond_table(self):
        """COLA beyond the published table uses the configured long-run assumption."""
        from ..countries.us.agents.social_security import get_cost_of_living_adj

        last_year = default_financial_config().social_security.last_cost_of_living_adj_year
        long_run = default_financial_config().social_security.long_run_cost_of_living_adj
        self.assertEqual(get_cost_of_living_adj(last_year + 5), long_run)


class TestSocialSecurityPerModelConfig(unittest.TestCase):
    """Social Security reads the owning model's config, not a process-global one."""

    EARNINGS = tuple((year, 60000) for year in range(1978, 2013))  # 35 years, well over 40 credits

    def _pia(self, config=None):
        model = LifeModel(start_year=2020, end_year=2030, config=config)
        person = Person(family=Family(model), name="SS", age=67, retirement_age=62, spending=Spending(model, 10000))
        BankAccount(owner=person, company="Bank", balance=0)
        ss = SocialSecurity(owner=person, claim_age=67, earnings_history=list(self.EARNINGS), fra_from_birth_year=False)
        return ss.get_pia()

    def test_models_with_different_ss_config_compute_different_benefits(self):
        """Raising the full retirement age to 70 in one model makes a claim at 67 three years early.

        The custom model is built first so any leak into shared state would also corrupt the default.
        """
        custom = FinancialConfig()
        custom.apply_scenario("late_fra", {"social_security": {"normal_retirement_age": 70}})
        pia_custom = self._pia(custom)
        pia_default = self._pia()

        # 36 months early -> 36 * 5/9 % = 20% reduction.
        self.assertAlmostEqual(pia_custom / pia_default, 0.80, places=3)
        self.assertEqual(default_financial_config().social_security.normal_retirement_age, 67)

    def test_module_helpers_honor_explicit_config(self):
        from ..countries.us.agents.social_security import get_cost_of_living_adj, get_normal_retirement_age

        custom = FinancialConfig()
        custom.apply_scenario("low_cola", {"social_security": {"long_run_cost_of_living_adj": 1.0}})
        future = custom.social_security.last_cost_of_living_adj_year + 5

        self.assertEqual(get_cost_of_living_adj(future, custom), 1.0)
        self.assertEqual(
            get_cost_of_living_adj(future), default_financial_config().social_security.long_run_cost_of_living_adj
        )
        self.assertEqual(get_normal_retirement_age(custom), get_normal_retirement_age())


class TestPublishedAmountsFor2027(unittest.TestCase):
    """The amounts SSA published for 2027 (91 FR 67380, 26 October 2026)."""

    def setUp(self):
        self.config = FinancialConfig()
        self.ss = self.config.social_security

    def test_amounts_of_the_notice(self):
        from ..countries.us.agents.social_security import (
            get_avg_wage_index,
            get_bend_points,
            get_cost_of_living_adj,
            get_qc_earnings_for_year,
        )

        economy = LifeModel(start_year=2026, end_year=2028).economy
        self.assertEqual(get_avg_wage_index(2025, self.config, economy=economy), 72800.33)
        self.assertEqual(get_cost_of_living_adj(2026, self.config, economy=economy), 3.6)
        self.assertEqual(get_bend_points(2027, self.config, economy=economy), (1340, 8077))
        self.assertEqual(self.ss.earnings_test.exempt_amounts[2027], [25560, 67920])
        self.assertEqual(get_qc_earnings_for_year(2027, self.config, economy=economy), 1970)
        self.assertEqual(self.config.tax_year(2027).ss_wage_base, 192300)

    def test_amounts_follow_from_the_wage_index(self):
        """Each 2027 amount is its statutory formula at the 2025 index, so a mistyped figure fails here."""
        index = self.ss.avg_wage_index
        for base, amount in zip((180, 1085), self.ss.bend_points[2027], strict=True):  # 42 U.S.C. 415(a)(1)(B)
            self.assertEqual(round(base * index[2025] / index[1977]), amount)
        self.assertEqual(round(60600 * index[2025] / index[1992] / 300) * 300, self.config.tax_year(2027).ss_wage_base)
        lower, higher = self.ss.earnings_test.exempt_amounts[2027]  # 403(f)(8)
        self.assertEqual(round(670 * index[2025] / index[1992] / 10) * 120, lower)
        self.assertEqual(round(2500 * index[2025] / index[2000] / 10) * 120, higher)

    def test_the_packaged_and_default_earnings_test_tables_agree(self):
        self.assertEqual(self.ss.earnings_test.exempt_amounts, EarningsTestConfig().exempt_amounts)


class TestWageBaseOfYearsWithoutATaxYear(unittest.TestCase):
    """The wage base of a year without a ``tax_years`` entry (``social_security.wage_base``): before the first, and
    after the last, as SSA publishes a year's base before the IRS amounts its entry needs."""

    def _base(self, model, year):
        return model.config_for_year(year).tax.fica.social_security_max_income

    def test_it_is_in_effect_in_its_year_and_later_years_grow_from_it(self):
        config = FinancialConfig()
        config.apply_scenario("econ", {"economy": {"inflation": 3.0}})
        model = LifeModel(start_year=2026, end_year=2035, config=config)
        self.assertEqual(self._base(model, 2026), 184500)
        self.assertEqual(self._base(model, 2027), 192300)
        self.assertEqual(self._base(model, 2028), 198000)  # 192,300 x 1.03 = 198,069, to $300
        self.assertEqual(self._base(model, 2030), 210000)  # 192,300 x 1.03^3 = 210,131

    def test_a_base_published_before_the_years_other_amounts(self):
        """SSA's base for the year after the table is used as it is; the year's other amounts are projected."""
        after = max(FinancialConfig().model.tax_years) + 1
        table = FinancialConfig().model
        base = {**table.social_security.wage_base, after: 200100}
        with_base = table.model_copy(
            update={"social_security": table.social_security.model_copy(update={"wage_base": base})}
        )
        params, projected = with_base.tax_year(after, 1.03), table.tax_year(after, 1.03)
        self.assertEqual((params.ss_wage_base, projected.ss_wage_base), (200100, 198000))  # 192,300 x 1.03, to $300
        self.assertEqual(params.model_copy(update={"ss_wage_base": 198000}), projected)
        self.assertEqual(with_base.tax_year(after + 1, 1.03**2).ss_wage_base, 206100)  # 200,100 x 1.03

    def test_frozen_years_keep_the_last_published_base(self):
        config = FinancialConfig()
        config.apply_scenario("frozen", {"tax_years_projection": "frozen"})
        model = LifeModel(start_year=2026, end_year=2035, config=config)
        self.assertEqual([self._base(model, y) for y in (2026, 2027, 2035)], [184500, 192300, 192300])

    def test_falling_prices_never_lower_it(self):
        """42 U.S.C. 430(a): the base is never below the year before's."""
        config = FinancialConfig()
        config.apply_scenario("deflation", {"economy": {"inflation": -2.0}})
        model = LifeModel(start_year=2026, end_year=2035, config=config)
        self.assertEqual(self._base(model, 2030), 192300)

    def test_a_scenario_that_sets_the_base_sets_every_year(self):
        config = FinancialConfig()
        config.apply_scenario("base", {"tax": {"fica": {"social_security_max_income": 300000}}})
        self.assertEqual([config.tax_year(y).ss_wage_base for y in (2025, 2026, 2027, 2030)], [300000] * 4)

    def test_years_before_the_first_entry_have_their_own_base(self):
        # 20 CFR 404.1047 through 1992, then SSA's yearly notices.
        published = {1951: 3600, 1978: 17700, 1985: 39600, 1994: 60600, 2015: 118500, 2020: 137700, 2021: 142800}
        config = FinancialConfig()
        self.assertEqual({y: config.tax_year(y).ss_wage_base for y in published}, published)
        self.assertEqual(config.tax_year(2022).ss_wage_base, 147000)
        self.assertEqual(config.tax_year(2020).standard_deduction.single, 12950)  # the rest is 2022's, as before

    def test_every_base_since_1995_follows_from_the_wage_index(self):
        """42 U.S.C. 430(b): 1994's $60,600 by the index two years before, to $300, never lower, and unchanged after a
        year without a cost-of-living increase."""
        config = FinancialConfig()
        ss = config.social_security
        base = 60600
        for year in range(1995, 2028):
            if ss.cost_of_living_adj[year - 1]:
                base = max(base, round(60600 * ss.avg_wage_index[year - 2] / ss.avg_wage_index[1992] / 300) * 300)
            self.assertEqual(config.tax_year(year).ss_wage_base, base, year)

    def test_a_tax_year_entry_takes_over(self):
        config = FinancialConfig()
        entry = {**config.model.tax_years[2026].model_dump(), "ss_wage_base": 192000}
        config.apply_scenario("entry", {"tax_years": {2027: entry}})
        self.assertEqual(config.tax_year(2027).ss_wage_base, 192000)


class TestEarningsOverTheWageBase(unittest.TestCase):
    """Earnings count toward benefits up to each year's wage base (20 CFR 404.211(d)(3), 42 U.S.C. 415(e)(1)).

    Born 15 June 1962 with $300,000 a year from 1985 to 2023: the 35 highest indexed bases give an AIME of $13,100, a PIA
    of $3,849.10 at 62 in 2024, and $4,055.70 in 2026 after increases of 2.5% and 2.8%.
    """

    HISTORY = tuple((year, 300_000) for year in range(1985, 2024))

    def _claim(self, history, start_year=2026):
        model = LifeModel(start_year=start_year, end_year=start_year + 1)
        person = Person(Family(model), "SS", start_year - 1963, 67, Spending(model, 0), birth="1962-06", birth_day=15)
        return SocialSecurity(person, claim_age=67, earnings_history=history)

    def test_a_history_is_capped_year_by_year(self):
        claim = self._claim(list(self.HISTORY))
        amounts = {income.year: income.amount for income in claim.income_history}
        self.assertEqual((amounts[1985], amounts[2015], amounts[2023]), (39600, 118500, 160200))
        self.assertEqual(claim.get_aime(), 13100)
        self.assertEqual(claim.primary_insurance_amount(2024), 3849.1)
        self.assertEqual(claim.primary_insurance_amount(2026), 4055.7)

    def test_a_year_entered_twice_is_capped_once(self):
        claim = self._claim([(2020, 100_000), (2020, 100_000)])
        self.assertEqual(claim.record.earnings(2020), 137_700)

    def test_the_callers_history_is_left_alone(self):
        given = Income(2020, 300_000)
        claim = self._claim([given])
        self.assertEqual((given.amount, claim.income_history[0].amount), (300_000, 137_700))

    def test_earnings_under_the_base_are_kept(self):
        history = [(1985, 39_600), (2020, 50_000), (2023, 160_200)]
        self.assertEqual([(i.year, i.amount) for i in self._claim(history).income_history], history)

    def test_a_synthesized_career_is_capped_at_each_years_base(self):
        from .. import api

        for salary in (200_000, 500_000):
            person = {
                "id": "a",
                "name": "A",
                "age": 63,
                "birth": "1962-06",
                "birth_day": 15,
                "retirement_age": 64.5,
                "spending": {"amount_annual": 0},
                "accounts": [{"kind": "bank", "company": "Bank", "balance": 1_000_000, "primary": True}],
                "jobs": [{"company": "X", "salary_annual": salary, "end_year": 2026}],
                "public_pensions": [{"program": "social_security", "claim_age": 67, "assumed_career_start_age": 23}],
            }
            meta = {"name": "x", "as_of": "2026-01", "start_year": 2026, "end_year": 2026, "default_state": "FL"}
            model = api.build({"spec_version": 2, "meta": meta, "people": [person]}, checks="off")
            model.run()
            claim = model.agents_by_type[SocialSecurity][0]
            amounts = {income.year: income.amount for income in claim.income_history}
            self.assertEqual((amounts[1995], amounts[2015]), (61200, 118500))
            # At the base in every year from 1985: through 2025, and from January 2027 with 2026 and its COLA of 3.6% too.
            self.assertEqual(claim.primary_insurance_amount(2026), 4071.8)
            self.assertEqual(claim.primary_insurance_amount(2027), 4231.1)


class TestSocialSecurityFollowsTheEconomy(unittest.TestCase):
    """Projections past the published SSA tables use the economy's realized rates."""

    def setUp(self):
        config = FinancialConfig()
        config.apply_scenario("econ", {"economy": {"inflation": 4.0, "wage_growth": 5.0}})
        self.model = LifeModel(start_year=2027, end_year=2040, config=config)
        self.ss = self.model.config.social_security

    def test_cola_uses_realized_inflation_then_the_long_run_assumption(self):
        from ..countries.us.agents.social_security import get_cost_of_living_adj

        economy = self.model.economy
        self.assertEqual(get_cost_of_living_adj(2027, self.model.config, economy=economy), 4.0)
        # 2030 has not been simulated yet: the configured long-run assumption, no draw ahead.
        self.assertEqual(
            get_cost_of_living_adj(2030, self.model.config, economy=economy), self.ss.long_run_cost_of_living_adj
        )
        self.assertNotIn(2030, economy._rates_by_year)

    def test_wage_index_uses_realized_wage_growth(self):
        from ..countries.us.agents.social_security import get_avg_wage_index

        last = self.ss.last_avg_wage_index_year
        base = self.ss.avg_wage_index[last]
        long_run = 1 + self.ss.last_avg_wage_index_increase / 100
        # Years between the table and the start year aren't simulated: long-run growth; 2027: 5%.
        expected = base * long_run ** (2026 - last) * 1.05
        self.assertAlmostEqual(
            get_avg_wage_index(2027, self.model.config, economy=self.model.economy), expected, places=4
        )

    def test_bend_points_scale_with_the_wage_index(self):
        from ..countries.us.agents.social_security import get_avg_wage_index, get_bend_points

        economy = self.model.economy
        # 42 U.S.C. 415(a)(1)(B): $180 and $1,085 of 1979 by the index two years before, to the nearest dollar.
        for year in (self.ss.last_bend_points_year + 1, self.ss.last_bend_points_year + 3):
            index = get_avg_wage_index(year - 2, self.model.config, economy=economy) / self.ss.avg_wage_index[1977]
            projected = get_bend_points(year, self.model.config, economy=economy)
            self.assertEqual(projected, (int(180 * index + 0.5), int(1085 * index + 0.5)))

    def test_bend_points_without_an_economy_grow_from_the_last_published(self):
        from ..countries.us.agents.social_security import get_bend_points

        config = FinancialConfig()
        self.assertEqual(get_bend_points(2030, config), (1340, 8077))
        config.apply_scenario("growth", {"social_security": {"long_run_bend_point_increase": 4.0}})
        self.assertEqual(get_bend_points(2029, config), (1449, 8736))  # x 1.0816: 1,449.34 and 8,736.08
