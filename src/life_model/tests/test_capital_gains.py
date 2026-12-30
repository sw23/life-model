# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tests for capital gains, qualified dividends, and the net investment income surtax.

Dollar assertions read the frozen fixture config (fixtures/test_config.yaml): ordinary rates are
10% to $40k then 25%, and the preferential schedule is 0% to $40k ($80k MFJ), then 15%, then 20%.
"""

import unittest
from pathlib import Path

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, TaxLot
from ..config.financial_config import FinancialConfig
from ..countries.us.tax.federal import FilingStatus, capital_gains_tax, net_investment_income_tax
from ..countries.us.tax.tax import compute_taxes
from ..countries.us.tax_unit import TaxUnit
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from .helpers import run_months

TEST_CONFIG = str(Path(__file__).parent / "fixtures" / "test_config.yaml")


def _fixture_config() -> FinancialConfig:
    """Fresh FinancialConfig loaded from the frozen test fixture."""
    return FinancialConfig(config_file=TEST_CONFIG)


def _person(model: LifeModel, bank_balance: float = 0.0, spending: float = 0.0) -> Person:
    family = Family(model)
    person = Person(family, "P", age=40, retirement_age=70, spending=Spending(model, base_annual=spending))
    BankAccount(person, company="Bank", balance=bank_balance, interest_pct=0)
    return person


def _quarterly_dividends(balance: float, annual_return: float = 7.0, dividend_yield: float = 2.0) -> float:
    """A year's quarterly dividends on ``balance`` growing at ``annual_return`` (total return): a quarter
    of the yield on the balance at the start of March, June, September and December."""
    monthly = (1 + annual_return / 100) ** (1 / 12)
    return sum(balance * monthly ** (month - 1) * dividend_yield / 400 for month in (3, 6, 9, 12))


class TestTaxLots(unittest.TestCase):
    """Basis tracking: FIFO consumption, pro-rata growth, holding-period classification."""

    def setUp(self):
        self.model = LifeModel(start_year=2020, end_year=2030, config=_fixture_config())
        self.person = _person(self.model)

    def test_opening_balance_seeds_a_full_basis_lot(self):
        account = BrokerageAccount(self.person, company="B", balance=10000, growth_pct=0)
        self.assertEqual(account.cost_basis, 10000)
        self.assertEqual(account.unrealized_gain, 0)

    def test_growth_is_untaxed_until_sale(self):
        account = BrokerageAccount(self.person, company="B", balance=10000, growth_pct=10)
        run_months(self.model, account.apply_growth)  # a year of monthly growth
        self.assertEqual(account.balance, 11000)
        self.assertEqual(account.cost_basis, 10000)
        self.assertEqual(account.unrealized_gain, 1000)
        # Realization principle: growth alone creates no income.
        self.assertEqual(self.person.income.ordinary_taxable, 0)
        self.assertEqual(self.person.income.preferential_income, 0)

    def test_growth_accrues_to_lots_pro_rata(self):
        account = BrokerageAccount(self.person, company="B", balance=1000, growth_pct=10)
        account.deposit(3000)  # 25% / 75% split of a $4,000 balance
        run_months(self.model, account.apply_growth)
        self.assertAlmostEqual(account.lots[0].value, 1100.0, places=6)
        self.assertAlmostEqual(account.lots[1].value, 3300.0, places=6)

    def test_fifo_consumes_oldest_lot_first(self):
        account = BrokerageAccount(self.person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=1000, cost_basis=400, acquired_year=2015))
        account.lots.append(TaxLot(value=1000, cost_basis=900, acquired_year=2019))
        account.balance = 2000

        withdrawn, long_term, short_term = account.sell(1000)
        self.assertEqual(withdrawn, 1000)
        self.assertEqual(long_term, 600)  # the older, lower-basis lot
        self.assertEqual(short_term, 0)
        self.assertEqual(len(account.lots), 1)
        self.assertEqual(account.lots[0].cost_basis, 900)

    def test_partial_lot_sale_consumes_basis_proportionally(self):
        account = BrokerageAccount(self.person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=1000, cost_basis=400, acquired_year=2015))
        account.balance = 1000

        _, long_term, _ = account.sell(250)  # a quarter of the lot
        self.assertEqual(long_term, 150)  # 250 - (400 * 0.25)
        self.assertEqual(account.lots[0].cost_basis, 300)
        self.assertEqual(account.lots[0].value, 750)

    def test_holding_period_classification(self):
        account = BrokerageAccount(self.person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=1000, cost_basis=500, acquired_year=self.model.year))
        account.balance = 1000
        _, long_term, short_term = account.sell(1000)
        self.assertEqual(long_term, 0)
        self.assertEqual(short_term, 500)  # acquired this year

        account.lots.append(TaxLot(value=1000, cost_basis=500, acquired_year=self.model.year - 1))
        account.balance = 1000
        _, long_term, short_term = account.sell(1000)
        self.assertEqual(long_term, 500)
        self.assertEqual(short_term, 0)

    def test_basis_never_exceeds_balance_across_deposits_and_sales(self):
        account = BrokerageAccount(self.person, company="B", balance=5000, growth_pct=8)
        for _ in range(5):
            account.apply_growth()
            account.deposit(1000)
            account.sell(2000)
            self.assertLessEqual(round(account.cost_basis, 6), round(account.balance, 6))

    def test_withdraw_posts_gains_to_the_ledger(self):
        account = BrokerageAccount(self.person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=1000, cost_basis=400, acquired_year=2015))
        account.balance = 1000
        account.withdraw(1000)
        totals = self.person.income.totals_by_type()
        self.assertEqual(totals[IncomeType.LONG_TERM_CAPITAL_GAIN], 600)
        self.assertEqual(self.person.income.preferential_income, 600)
        # The gain is not swept into the ordinary base — that is the whole point of the channel.
        self.assertEqual(self.person.income.ordinary_taxable, 0)

    def test_person_withdrawal_realizes_gains_and_credits_the_bank(self):
        account = BrokerageAccount(self.person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=1000, cost_basis=400, acquired_year=2015))
        account.balance = 1000
        withdrawn = self.person.withdraw_from_brokerage_accounts(1000)
        self.assertEqual(withdrawn, 1000)
        self.assertEqual(self.person.bank_account_balance, 1000)
        self.assertEqual(self.person.income.preferential_income, 600)

    def test_selling_at_a_loss_produces_a_negative_gain(self):
        account = BrokerageAccount(self.person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=600, cost_basis=1000, acquired_year=2015))
        account.balance = 600
        _, long_term, _ = account.sell(600)
        self.assertEqual(long_term, -400)


class TestDividends(unittest.TestCase):
    """The dividend yield is carved out of the growth rate, not added on top."""

    def setUp(self):
        self.model = LifeModel(start_year=2020, end_year=2030, config=_fixture_config())
        self.person = _person(self.model)

    def test_default_yield_leaves_growth_untouched(self):
        account = BrokerageAccount(self.person, company="B", balance=10000, growth_pct=7)
        run_months(self.model, account.apply_growth)
        self.assertAlmostEqual(account.balance, 10700.0, places=6)
        self.assertEqual(self.person.income.preferential_income, 0)
        self.assertEqual(len(account.lots), 1)

    def test_dividend_splits_total_return_without_changing_it(self):
        account = BrokerageAccount(self.person, company="B", balance=10000, growth_pct=7, dividend_yield_pct=2)
        run_months(self.model, account.apply_growth)
        # Total return is still 7%: appreciation plus a 2% dividend that is reinvested. The
        # dividend is paid quarterly (0.5% of the balance at the start of March, June, ...).
        self.assertAlmostEqual(account.balance, 10700.0, places=6)
        self.assertAlmostEqual(self.person.income.preferential_income, _quarterly_dividends(10000), places=6)
        totals = self.person.income.totals_by_type()
        self.assertAlmostEqual(totals[IncomeType.QUALIFIED_DIVIDEND], _quarterly_dividends(10000), places=6)

    def test_reinvested_dividend_gets_full_basis(self):
        account = BrokerageAccount(self.person, company="B", balance=10000, growth_pct=7, dividend_yield_pct=2)
        run_months(self.model, account.apply_growth)
        # $10,000 original basis plus the dividends (four quarterly ones) reinvested at cost.
        dividends = _quarterly_dividends(10000)
        self.assertAlmostEqual(account.cost_basis, 10000 + dividends, places=6)
        self.assertAlmostEqual(account.unrealized_gain, 700.0 - dividends, places=6)
        self.assertEqual(len(account.lots), 5)


class TestPreferentialStacking(unittest.TestCase):
    """The gain is stacked above ordinary income; ordinary income fills the low bands first."""

    def setUp(self):
        self.config = _fixture_config()

    def test_gain_alone_fills_the_zero_band(self):
        tax = capital_gains_tax(0, 40000, FilingStatus.SINGLE, self.config)
        self.assertAlmostEqual(tax, 0.0, places=6)

    def test_ordinary_income_pushes_the_gain_into_the_next_band(self):
        # Ordinary income exactly fills the 0% band, so the gain's first dollar is taxed at 15%.
        tax = capital_gains_tax(40000, 10000, FilingStatus.SINGLE, self.config)
        self.assertAlmostEqual(tax, 1500.0, places=6)

    def test_gain_straddling_a_boundary_is_split(self):
        # $30k of ordinary leaves $10k of 0% band; the remaining $10k of gain is taxed at 15%.
        tax = capital_gains_tax(30000, 20000, FilingStatus.SINGLE, self.config)
        self.assertAlmostEqual(tax, 1500.0, places=6)

    def test_a_gain_is_never_taxed_above_the_ordinary_rates(self):
        # Single, 2026: the 0% rate ends at $49,450 and the 12% bracket at $50,400. On $49,500 of ordinary income and
        # $1,010.80 of dividends the worksheet's line 23 has 15% x 1,010.80 = 151.62 for the dividends, and line 24
        # (all of it at ordinary rates) 12% x 900 + 22% x 110.80 = 132.376. Line 25 takes the smaller.
        config = LifeModel(start_year=2026, end_year=2026).year_config
        tax = capital_gains_tax(49500, 1010.80, FilingStatus.SINGLE, config)
        self.assertAlmostEqual(tax, 132.376, places=6)
        taxes = compute_taxes(49500, 0, FilingStatus.SINGLE, [0.0], config, preferential_income=1010.80)
        self.assertAlmostEqual(taxes.federal, 1240 + 0.12 * 38000 + 0.22 * 110.80, places=6)

    def test_negative_preferential_income_is_clamped(self):
        self.assertEqual(capital_gains_tax(50000, -10000, FilingStatus.SINGLE, self.config), 0.0)

    def test_retiree_living_on_gains_owes_no_federal_tax(self):
        # MFJ with $20k ordinary and $80k of long-term gain. The $20k standard deduction wipes out
        # the ordinary income and spills onto the gain, leaving $80k of gain inside the $80k 0%
        # band. This single case pins both the stacking direction and the deduction spillover.
        taxes = compute_taxes(
            20000,
            20000,
            FilingStatus.MARRIED_FILING_JOINTLY,
            [0.0],
            self.config,
            preferential_income=80000,
        )
        self.assertAlmostEqual(taxes.federal, 0.0, places=6)

    def test_deduction_applies_to_ordinary_income_first(self):
        # Single: $30k ordinary, $30k gain, $10k deduction. The deduction comes off ordinary
        # income, leaving $20k ordinary (taxed at 10%) and $30k of gain stacked above it. $20k of
        # the 0% band remains, so $20k of gain is free and $10k is taxed at 15%.
        taxes = compute_taxes(30000, 10000, FilingStatus.SINGLE, [0.0], self.config, preferential_income=30000)
        self.assertAlmostEqual(taxes.federal, 2000.0 + 1500.0, places=6)

    def test_zero_preferential_income_matches_the_ordinary_only_path(self):
        with_arg = compute_taxes(100000, 10000, FilingStatus.SINGLE, [0.0], self.config, preferential_income=0)
        without = compute_taxes(100000, 10000, FilingStatus.SINGLE, [0.0], self.config)
        self.assertEqual(with_arg.federal, without.federal)
        self.assertEqual(with_arg.total, without.total)


class TestNIIT(unittest.TestCase):
    """§1411 surtax: 3.8% on the lesser of net investment income and the MAGI excess."""

    def setUp(self):
        self.config = _fixture_config()

    def test_no_surtax_below_the_threshold(self):
        tax = net_investment_income_tax(50000, 150000, FilingStatus.SINGLE, self.config)
        self.assertEqual(tax, 0.0)

    def test_surtax_limited_by_the_magi_excess(self):
        # $210k MAGI is $10k over the $200k single threshold, so only $10k is surtaxed even
        # though there is $50k of investment income.
        tax = net_investment_income_tax(50000, 210000, FilingStatus.SINGLE, self.config)
        self.assertAlmostEqual(tax, 10000 * 0.038, places=6)

    def test_surtax_limited_by_investment_income(self):
        tax = net_investment_income_tax(5000, 300000, FilingStatus.SINGLE, self.config)
        self.assertAlmostEqual(tax, 5000 * 0.038, places=6)

    def test_mfj_threshold_is_higher(self):
        tax = net_investment_income_tax(50000, 240000, FilingStatus.MARRIED_FILING_JOINTLY, self.config)
        self.assertEqual(tax, 0.0)

    def test_zero_investment_income_owes_nothing(self):
        self.assertEqual(net_investment_income_tax(0, 1000000, FilingStatus.SINGLE, self.config), 0.0)

    def test_wages_are_not_investment_income(self):
        model = LifeModel(start_year=2020, end_year=2020, config=_fixture_config())
        person = _person(model)
        person.income.add_wages(ordinary_amount=500000, fica_wages=500000)
        self.assertEqual(person.income.net_investment_income, 0.0)

    def test_gains_and_dividends_are_investment_income(self):
        model = LifeModel(start_year=2020, end_year=2020, config=_fixture_config())
        person = _person(model)
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 10000)
        person.income.add(IncomeType.QUALIFIED_DIVIDEND, 2000)
        person.income.add(IncomeType.INTEREST, 500)
        person.income.add(IncomeType.PRETAX_DISTRIBUTION, 40000)
        self.assertEqual(person.income.net_investment_income, 12500)


class TestNetInvestmentIncomeWithALoss(unittest.TestCase):
    """The net capital loss deducted against other income (§1211(b)) lowers net investment income: Treas. Reg.
    §1.1411-4(d)(3)(ii), Example 1; Form 8960 line 5a takes the loss from Form 1040 line 7a."""

    LT = IncomeType.LONG_TERM_CAPITAL_GAIN

    def setUp(self):
        self.model = LifeModel(start_year=2025, end_year=2025)

    def _niit(self, status, *people):
        from ..countries.us.filing_unit import USFilingUnit

        unit = USFilingUnit(list(people), status)
        unit._apply_capital_loss_netting()
        return unit.get_income_taxes_due().niit

    def _earner(self, wages, interest, *gains):
        person = _person(self.model)
        person.income.add_wages(ordinary_amount=wages, fica_wages=wages)
        person.income.add(IncomeType.INTEREST, interest)
        for gain in gains:
            person.income.add(self.LT, gain)
        return person

    def test_the_example_in_the_regulation(self):
        # Wages 300,000, interest 5,000, a 40,000 loss and a 10,000 gain: 3.8% x (5,000 - 3,000).
        person = self._earner(300000, 5000, -40000, 10000)
        self.assertAlmostEqual(self._niit(FilingStatus.SINGLE, person), 76.0, places=6)

    def test_a_separate_filer(self):
        person = self._earner(300000, 5000, -40000)
        self.assertAlmostEqual(self._niit(FilingStatus.MARRIED_FILING_SEPARATELY, person), 0.038 * 3500, places=6)

    def test_never_below_zero(self):
        person = self._earner(300000, 1000, -40000)
        self.assertEqual(self._niit(FilingStatus.SINGLE, person), 0)

    def test_one_spouses_loss_lowers_the_others_investment_income(self):
        a, b = self._earner(300000, 0, -40000), self._earner(0, 20000)
        a.get_married(b)
        self.assertAlmostEqual(self._niit(FilingStatus.MARRIED_FILING_JOINTLY, a, b), 0.038 * 17000, places=6)

    def test_one_spouses_loss_lowers_the_others_gain(self):
        a, b = self._earner(300000, 0, -10000), self._earner(0, 0, 15000)
        a.get_married(b)
        self.assertAlmostEqual(self._niit(FilingStatus.MARRIED_FILING_JOINTLY, a, b), 0.038 * 5000, places=6)


class TestCapitalLosses(unittest.TestCase):
    """Losses net against gains, offset $3,000 of ordinary income, and carry forward."""

    def _settle(self, person: Person, status: FilingStatus | None = None) -> TaxUnit:
        if status is not None:
            person.filing_status = status
        unit = TaxUnit([person])
        unit._apply_capital_loss_netting()
        return unit

    def setUp(self):
        self.model = LifeModel(start_year=2020, end_year=2030, config=_fixture_config())
        self.person = _person(self.model)

    def test_loss_year_clamps_the_preferential_base_and_offsets_ordinary(self):
        self.person.income.add_wages(ordinary_amount=100000, fica_wages=100000)
        self.person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -10000)
        self._settle(self.person)

        self.assertEqual(self.person.income.preferential_income, 0.0)
        # Exactly $3,000 offsets ordinary income; the other $7,000 carries forward.
        self.assertAlmostEqual(self.person.income.ordinary_taxable, 97000.0, places=6)
        self.assertAlmostEqual(self.person.capital_loss_carryforward, 7000.0, places=6)

    def test_a_separate_filer_deducts_half_as_much(self):
        # IRC §1211(b)(1): $1,500 for a married individual filing a separate return (Schedule D line 21).
        self.person.income.add_wages(ordinary_amount=100000, fica_wages=100000)
        self.person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -10000)
        self._settle(self.person, FilingStatus.MARRIED_FILING_SEPARATELY)
        self.assertAlmostEqual(self.person.income.ordinary_taxable, 98500.0, places=6)
        self.assertAlmostEqual(self.person.capital_loss_carryforward, 8500.0, places=6)

    def test_a_state_that_starts_from_federal_income_follows_a_separate_filers_limit(self):
        from ..countries.us.filing_unit import USFilingUnit

        for state in ("CA", "NY", "IL", "OH", "GA", "NC", "MI", "VA", "AZ", "IN", "MO", "MD"):
            with self.subTest(state=state):
                model = LifeModel(start_year=2025, end_year=2025)
                person = _person(model)
                person.state = state
                person.income.add_wages(ordinary_amount=60000, fica_wages=60000)
                person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -20000)
                unit = USFilingUnit([person], FilingStatus.MARRIED_FILING_SEPARATELY)
                unit._apply_capital_loss_netting()
                self.assertAlmostEqual(unit.get_income_taxes_due().state_detail.income, 58500)

    def test_losses_cancel_the_years_gains_first(self):
        self.person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 4000)
        self.person.income.add(IncomeType.SHORT_TERM_CAPITAL_GAIN, -10000)
        self._settle(self.person)
        # Net loss is $6,000: $3,000 offsets ordinary income, $3,000 carries forward.
        self.assertEqual(self.person.income.preferential_income, 0.0)
        self.assertAlmostEqual(self.person.income.ordinary_taxable, -3000.0, places=6)
        self.assertAlmostEqual(self.person.capital_loss_carryforward, 3000.0, places=6)

    def test_carryforward_is_consumed_by_a_later_gain_year(self):
        self.person.capital_loss_carryforward = 7000
        self.person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 20000)
        self._settle(self.person)
        self.assertAlmostEqual(self.person.income.preferential_income, 13000.0, places=6)
        self.assertEqual(self.person.capital_loss_carryforward, 0.0)

    def test_carryforward_consumes_short_term_gains_first(self):
        self.person.capital_loss_carryforward = 5000
        self.person.income.add(IncomeType.SHORT_TERM_CAPITAL_GAIN, 4000)
        self.person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 6000)
        self._settle(self.person)
        totals = self.person.income.totals_by_type()
        self.assertAlmostEqual(totals[IncomeType.SHORT_TERM_CAPITAL_GAIN], 0.0, places=6)
        self.assertAlmostEqual(totals[IncomeType.LONG_TERM_CAPITAL_GAIN], 5000.0, places=6)

    def test_gainless_year_leaves_the_ledger_untouched(self):
        self.person.income.add_wages(ordinary_amount=100000, fica_wages=100000)
        entries_before = len(self.person.income.entries)
        self._settle(self.person)
        self.assertEqual(len(self.person.income.entries), entries_before)

    def test_mfj_carryforward_is_attributed_to_whoever_realized_the_loss(self):
        family = Family(self.model)
        a = Person(family, "A", age=40, retirement_age=70, spending=Spending(self.model, 0))
        b = Person(family, "B", age=40, retirement_age=70, spending=Spending(self.model, 0))
        a.get_married(b)
        a.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -20000)
        b.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 2000)

        unit = TaxUnit([a, b])
        unit._apply_capital_loss_netting()

        # $18,000 net loss, $3,000 offset, $15,000 carried forward — all of it to the member who
        # actually realized a loss, so a surviving spouse never inherits the decedent's carryover.
        self.assertAlmostEqual(a.capital_loss_carryforward, 15000.0, places=6)
        self.assertEqual(b.capital_loss_carryforward, 0.0)


class TestShortAndLongTermNetting(unittest.TestCase):
    """The preferential rates apply to net capital gain: the net long-term gain over the net short-term loss (IRC
    §1222(11), Schedule D lines 7, 15 and 16), so a loss of one term comes off the other's gain."""

    ST, LT = IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN

    def setUp(self):
        self.model = LifeModel(start_year=2020, end_year=2030, config=_fixture_config())
        self.person = _person(self.model)

    def _net(self, *people):
        unit = TaxUnit(list(people) or [self.person])
        unit._apply_capital_loss_netting()
        return unit

    def _totals(self, person=None):
        totals = (person or self.person).income.totals_by_type()
        return totals[self.ST], totals[self.LT]

    def test_a_short_term_loss_comes_off_the_long_term_gain(self):
        self.person.income.add(self.ST, -20000)
        self.person.income.add(self.LT, 50000)
        self._net()
        self.assertEqual(self._totals(), (0, 30000))
        self.assertEqual(self.person.income.preferential_income, 30000)
        self.assertEqual(self.person.income.ordinary_taxable, 0)
        self.assertEqual(self.person.capital_loss_carryforward, 0)

    def test_a_long_term_loss_comes_off_the_short_term_gain_not_dividends(self):
        self.person.income.add(self.ST, 50000)
        self.person.income.add(self.LT, -20000)
        self.person.income.add(IncomeType.QUALIFIED_DIVIDEND, 10000)
        self._net()
        self.assertEqual(self._totals(), (30000, 0))
        self.assertEqual(self.person.income.preferential_income, 10000)

    def test_equal_and_opposite_terms_leave_nothing(self):
        self.person.income.add(self.ST, -20000)
        self.person.income.add(self.LT, 20000)
        self._net()
        self.assertEqual(self._totals(), (0, 0))

    def test_the_year_is_netted_before_a_carryforward(self):
        self.person.capital_loss_carryforward = 10000
        self.person.income.add(self.ST, 50000)
        self.person.income.add(self.LT, -20000)
        self._net()
        self.assertEqual(self._totals(), (20000, 0))
        self.assertEqual(self.person.capital_loss_carryforward, 0)

    def test_a_joint_return_nets_across_the_spouses(self):
        spouse = _person(self.model)
        self.person.get_married(spouse)
        self.person.income.add(self.ST, -20000)
        spouse.income.add(self.LT, 50000)
        self._net(self.person, spouse)
        self.assertEqual((self._totals(), self._totals(spouse)), ((0, 0), (0, 30000)))

    def test_nothing_is_posted_when_neither_term_is_a_loss(self):
        spouse = _person(self.model)
        self.person.get_married(spouse)
        self.person.income.add(self.LT, -20000)
        spouse.income.add(self.LT, 50000)
        spouse.income.add(self.ST, 1000)
        self._net(self.person, spouse)
        self.assertEqual((len(self.person.income.entries), len(spouse.income.entries)), (1, 2))

    def test_netting_twice_changes_nothing(self):
        self.person.income.add(self.ST, -20000)
        self.person.income.add(self.LT, 50000)
        self._net()
        entries = len(self.person.income.entries)
        self._net()
        self.assertEqual(len(self.person.income.entries), entries)

    def test_the_preview_of_a_sale_is_the_tax_after_it(self):
        from ..countries.us.filing_unit import USFilingUnit
        from ..tax.income import IncomeEntry

        self.person.income.add_wages(ordinary_amount=90000, fica_wages=90000)
        self.person.income.add(IncomeType.QUALIFIED_DIVIDEND, 10000)
        single, separate = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_SEPARATELY
        for status, realized, sale in (
            (single, (0, 0), (-20000, 50000)),
            (single, (-20000, 0), (0, 50000)),
            (single, (0, 0), (50000, -20000)),
            (separate, (0, 0), (0, -20000)),
        ):
            with self.subTest(status=status, realized=realized, sale=sale):
                self.person.filing_status = status
                before = len(self.person.income.entries)
                for kind, amount in zip((self.ST, self.LT), realized):
                    self.person.income.add(kind, amount)
                entries = [(self.person, IncomeEntry(kind, amount)) for kind, amount in zip((self.ST, self.LT), sale)]
                preview = USFilingUnit([self.person], status).taxes_with_sale(entries)
                for kind, amount in zip((self.ST, self.LT), sale):
                    self.person.income.add(kind, amount)
                self._net()
                settled = USFilingUnit([self.person], status).get_income_taxes_due().total
                self.assertAlmostEqual(preview, settled, places=6)
                self.person.capital_loss_carryforward = 0
                del self.person.income.entries[before:]
                self.person.income.touch()


class TestNettingOnAReturn(unittest.TestCase):
    """Single, 2025, $90,000 of wages and both lots sold to live on: worked on Schedule D and the Qualified Dividends and
    Capital Gain Tax Worksheet with the published 2025 brackets (standard deduction $15,750)."""

    def _return(self, long_term, short_term):
        from .. import api

        lots = [
            {"value": 60000, "cost_basis": 60000 - long_term, "acquired_year": 2015, "acquired_month": 1},
            {"value": 30000, "cost_basis": 30000 - short_term, "acquired_year": 2025, "acquired_month": 1},
        ]
        accounts = [
            {"kind": "bank", "company": "Bank", "balance": 10000, "interest_pct": 0, "primary": True},
            {"kind": "brokerage", "growth_pct": 0, "dividend_yield_pct": 0, "lots": lots},
        ]
        person = {
            "id": "a",
            "name": "A",
            "age": 45,
            "retirement_age": 100,
            "spending": {"amount_annual": 200000},
            "jobs": [{"company": "Employer", "salary_annual": 90000}],
            "accounts": accounts,
        }
        meta = {"name": "x", "start_year": 2025, "end_year": 2025, "seed": 1, "default_state": "TX"}
        result = api.run({"spec_version": 2, "meta": meta, "people": [person]}, checks="off")
        return next(iter(result.tax_returns.values()))

    def _assert_gains(self, actual, expected):
        self.assertEqual(tuple(round(amount, 2) for amount in actual), expected)

    def test_a_short_term_loss_and_a_larger_long_term_gain(self):
        from ..countries.us.reconcile.reconciliation import schedule_lines

        r = self._return(50000, -20000)
        self.assertAlmostEqual(r.taxable_income, 104250, places=2)
        self.assertAlmostEqual(r.taxable_preferential_income, 30000, places=2)
        # Ordinary: 1,192.50 + 4,386 + 22% x (74,250 - 48,475) = 11,249; 15% x 30,000 = 4,500.
        self.assertAlmostEqual(r.ordinary_tax + r.preferential_tax, 15749, places=2)
        self._assert_gains((r.short_term_gains_realized, r.long_term_gains_realized), (-20000, 50000))
        self._assert_gains((r.short_term_gains, r.long_term_gains), (0, 30000))
        # Schedule D nets each term by itself on lines 7 and 15, and the two together on line 16.
        lines = schedule_lines(r)["D"]
        self._assert_gains((lines["7"], lines["15"], lines["16"]), (-20000, 50000, 30000))

    def test_a_long_term_loss_and_a_larger_short_term_gain(self):
        r = self._return(-20000, 25000)
        self._assert_gains((r.short_term_gains, r.long_term_gains), (5000, 0))
        self.assertAlmostEqual(r.taxable_income, 79250, places=2)
        self.assertAlmostEqual(r.taxable_preferential_income, 0, places=2)


class TestAgiIncludesGains(unittest.TestCase):
    """AGI must include preferential income or the IRMAA lookback under-charges."""

    def test_settled_agi_includes_capital_gains(self):
        model = LifeModel(start_year=2020, end_year=2020, config=_fixture_config())
        person = _person(model, bank_balance=500000)
        person.income.add_wages(ordinary_amount=50000, fica_wages=50000)
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 100000)

        TaxUnit([person]).settle_year()

        # AGI is all $150k: the standard deduction comes after AGI (Form 1040 line 11 vs 12).
        self.assertAlmostEqual(person.agi_history[2020], 150000.0, places=2)


class TestBasisStepUpAtDeath(unittest.TestCase):
    """IRC §1014: an heir's basis is fair market value at the decedent's death."""

    def setUp(self):
        self.model = LifeModel(start_year=2020, end_year=2030, config=_fixture_config())
        self.family = Family(self.model)
        self.owner = Person(self.family, "Owner", age=80, retirement_age=70, spending=Spending(self.model, 0))
        self.heir = Person(self.family, "Heir", age=50, retirement_age=70, spending=Spending(self.model, 0))
        BankAccount(self.owner, company="Bank", balance=0, interest_pct=0)
        BankAccount(self.heir, company="Bank", balance=0, interest_pct=0)
        self.owner.estate_beneficiary = self.heir

    def test_immediate_post_inheritance_sale_realizes_nothing(self):
        account = BrokerageAccount(self.owner, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=100000, cost_basis=20000, acquired_year=2000))
        account.balance = 100000

        self.owner._step_up_taxable_basis()

        self.assertEqual(account.cost_basis, 100000)
        _, long_term, short_term = account.sell(100000)
        self.assertEqual(long_term, 0)
        self.assertEqual(short_term, 0)

    def test_post_death_appreciation_is_taxed_as_long_term(self):
        account = BrokerageAccount(self.owner, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=100000, cost_basis=20000, acquired_year=2000))
        account.balance = 100000

        self.owner._step_up_taxable_basis()
        account.person = self.heir
        account.balance += 5000
        account.lots[0].value += 5000

        _, long_term, short_term = account.sell(105000)
        self.assertEqual(long_term, 5000)  # inherited property is always long-term
        self.assertEqual(short_term, 0)


class TestWithdrawalSolverWithGains(unittest.TestCase):
    """The fixed-point withdrawal solve still terminates once gains enter the tax base."""

    def test_brokerage_funded_retiree_solve_terminates_without_over_withdrawing(self):
        from ..countries.us.agents.job401k import Job401kAccount
        from ..work.job import Job, Salary

        model = LifeModel(start_year=2020, end_year=2020, config=_fixture_config())
        person = _person(model, bank_balance=0.0, spending=60000)
        job = Job(person, company="Old Co", role="Retiree", salary=Salary(model=model, base_annual=0))
        Job401kAccount(job=job, pretax_balance=1000000, growth_pct=0)
        job.retired = True

        account = BrokerageAccount(person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=200000, cost_basis=50000, acquired_year=2000))
        account.balance = 200000
        person.withdraw_from_brokerage_accounts(100000)  # realizes $75k of long-term gain

        unit = TaxUnit([person])
        unit.settle_year()

        # The unit is solvent: bills and taxes were covered without leaving year-end debt, and
        # the solver did not drain the 401k beyond what was actually needed.
        self.assertEqual(person.debt, 0)
        self.assertGreater(sum(a.pretax_balance for a in person.all_retirement_accounts), 0)


def _settle_a_year(person) -> None:
    """The month's bills are paid monthly and the year's taxes in December."""
    unit = TaxUnit([person])
    run_months(person.model, unit.settle_month)
    unit.settle_year()


class TestBrokerageFundsSpending(unittest.TestCase):
    """Brokerage accounts are tapped for spending after the bank but before retirement accounts,
    realizing capital-gains tax on the way (settlement approach B: preview-sized draw)."""

    def _retiree_with_brokerage(self, *, bank, spending, broker_value, broker_basis, pretax=0.0):
        from ..countries.us.agents.job401k import Job401kAccount
        from ..work.job import Job, Salary

        model = LifeModel(start_year=2020, end_year=2020, config=_fixture_config())
        person = _person(model, bank_balance=bank, spending=spending)
        job = Job(person, company="Old Co", role="Retiree", salary=Salary(model=model, base_annual=0))
        acct401k = Job401kAccount(job=job, pretax_balance=pretax, growth_pct=0)
        job.retired = True
        account = BrokerageAccount(person, company="B", balance=0, growth_pct=0)
        account.lots.append(TaxLot(value=broker_value, cost_basis=broker_basis, acquired_year=2000))
        account.balance = broker_value
        return model, person, account, acct401k

    def test_brokerage_is_drained_before_pretax_401k(self):
        # $60k of bills, no bank, a brokerage that can cover them, and a large 401k. The 401k must
        # be left untouched: brokerage beats retirement accounts.
        _, person, account, acct401k = self._retiree_with_brokerage(
            bank=0.0, spending=60000, broker_value=200000, broker_basis=50000, pretax=1000000
        )
        _settle_a_year(person)

        self.assertEqual(person.debt, 0)
        self.assertEqual(acct401k.pretax_balance, 1000000)  # 401k never touched
        self.assertLess(account.balance, 200000)  # brokerage funded the year

    def test_brokerage_sale_realizes_capital_gains_tax(self):
        # Basis is 25% of value, so every dollar sold is 75% long-term gain. Selling to cover
        # $60k of bills realizes gain and pays preferential-rate tax on it.
        _, person, _account, _ = self._retiree_with_brokerage(
            bank=0.0, spending=60000, broker_value=200000, broker_basis=50000
        )
        _settle_a_year(person)

        self.assertGreater(person.income.preferential_income, 0)
        self.assertGreater(person.stat_taxes_paid, 0)
        # Solvent: the preview-sized draw covered bills plus the tax the sale itself triggered.
        self.assertEqual(person.debt, 0)

    def test_bank_covers_bills_leaves_brokerage_untouched(self):
        # Bank alone covers the year: no brokerage sale, no realized gain.
        _, person, account, _ = self._retiree_with_brokerage(
            bank=100000, spending=60000, broker_value=200000, broker_basis=50000
        )
        _settle_a_year(person)

        self.assertEqual(account.balance, 200000)
        self.assertEqual(person.income.preferential_income, 0)

    def test_brokerage_then_pretax_401k_when_brokerage_insufficient(self):
        # Bills exceed the brokerage; brokerage is fully drained and the 401k covers the rest.
        _, person, account, acct401k = self._retiree_with_brokerage(
            bank=0.0, spending=120000, broker_value=50000, broker_basis=50000, pretax=1000000
        )
        _settle_a_year(person)

        self.assertEqual(person.debt, 0)
        self.assertEqual(account.balance, 0)  # brokerage exhausted first
        self.assertLess(acct401k.pretax_balance, 1000000)  # then the 401k


if __name__ == "__main__":
    unittest.main()


class TestRothVersusBrokerageOverThirtyYears(unittest.TestCase):
    """Identical saving into a Roth IRA vs a taxable brokerage diverges as the
    tax code says it should over a 30-year horizon."""

    def _run(self, use_roth: bool):
        from ..countries.us.agents.roth_ira import RothIRA
        from ..work.job import Job, Salary

        model = LifeModel(start_year=2020, end_year=2050, config=_fixture_config())
        person = Person(Family(model), "Saver", age=35, retirement_age=65, spending=Spending(model, base_annual=60000))
        BankAccount(person, company="Bank", balance=50000, interest_pct=0)
        Job(person, company="Co", role="Dev", salary=Salary(model, base_annual=120000, raise_pct=0, bonus_pct=0))
        if use_roth:
            account = RothIRA(person, growth_pct=7.0)
        else:
            account = BrokerageAccount(person, company="Broker", growth_pct=7.0, dividend_yield_pct=2.0)
        for _year in range(30):
            person.deduct_from_bank_accounts(6000)
            if use_roth:
                account.contribute(6000)  # the fixture IRA limit
            else:
                account.deposit(6000)
            model.step_year()
        taxes = sum(model.datacollector.get_model_vars_dataframe()["Taxes"])
        return model, person, account, taxes

    def test_divergence(self):
        _m, roth_person, roth, roth_taxes = self._run(use_roth=True)
        _m, brk_person, brokerage, brk_taxes = self._run(use_roth=False)

        # Same total return: dividends are carved out of the return and reinvested.
        self.assertAlmostEqual(roth.balance, brokerage.balance, delta=1e-6 * roth.balance)
        # The taxable account paid tax on its dividends along the way.
        self.assertGreater(brk_taxes, roth_taxes)
        # At exit (age 65) the Roth comes out tax-free; the brokerage sale realizes the embedded gain.
        self.assertGreater(roth_person.age, 59.5)
        roth_person.withdraw_from_roth_iras(roth.balance)
        self.assertEqual(roth_person.income.ordinary_taxable, 0)
        self.assertEqual(roth_person.preferential_income, 0)
        gain = brokerage.unrealized_gain
        self.assertGreater(gain, 0)
        brk_person.withdraw_from_brokerage_accounts(brokerage.balance)
        # Dividend lots reinvested in the last 12 months (quarterly) sell at a short-term gain.
        short_term = brk_person.income.totals_by_type()[IncomeType.SHORT_TERM_CAPITAL_GAIN]
        self.assertAlmostEqual(brk_person.preferential_income + short_term, gain, places=2)
        self.assertLess(short_term, 0.01 * gain)
