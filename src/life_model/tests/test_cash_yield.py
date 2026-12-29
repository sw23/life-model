# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What cash earns without a rate of its own: the economy's cash yield, in the account's own currency.

**The default.** Cash earns 3% a year. In 2026 a Texan with no other income and 1,000,000 dollars in the bank earns
**30,000.00** of interest. After the single standard deduction of 16,100 that is 13,900 of taxable income, taxed 10% to
12,400 (1,240) and 12% on the other 1,500 (180): **1,420.00**. The account ends the year at 1,030,000 - 1,420 =
**1,028,580.00**. An account that states 0 stays at 1,000,000.

**The floor.** A month's draw is normal around 3%'s monthly rate, 0.24663%, with a standard deviation of 0.5% / sqrt(12)
= 0.14434%, and is never below zero. The mean of such a draw is m x N(m/s) + s x n(m/s) = 0.24921%, so a year averages
**3.03%** and not 3%.

**Another currency.** With a dollar yield of 3% and a ZZD yield of 5%, 100,000 dollars earn **3,000.00** dollars in a
year and 40,000 ZZD earn **2,000.00** ZZD. In a currency the economy has no series for, an account without a stated rate
earns nothing, and the validator says so.
"""

import math
import statistics
import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..config.models import CurrencyEconomyConfig, StochasticEconomyConfig
from ..config.scenarios import get_scenario
from ..countries.us.agents.roth_ira import RothIRA
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import EXAMPLES, build_model, load_example, to_data
from ..spec import schema as s
from ..spec.validate import validate_spec
from .helpers import run_months
from .spec_helpers import minimal
from .stub_residence import register_stubland

FX = {"pairs": {"USD/ZZD": {"rate": 4.0}}}


def _config(**economy) -> FinancialConfig:
    config = FinancialConfig()
    config.apply_scenario("test", {"economy": economy})
    return config


def _person(**economy) -> Person:
    model = LifeModel(start_year=2026, end_year=2030, seed=3, config=_config(**economy))
    return Person(Family(model), "Test Person", 30, 65, Spending(model, base_annual=0))


class TestTheDefault(unittest.TestCase):
    def _texan(self, **bank) -> tuple[LifeModel, Person]:
        model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        person = Person(Family(model), "Tex", 40, 65, Spending(model, base_annual=0), state="TX")
        BankAccount(person, company="Bank", balance=1_000_000, **bank)
        model.run()
        return model, person

    def test_a_year_of_interest_and_its_tax(self):
        model, person = self._texan()
        tax_return = person.tax_returns[2026]
        self.assertAlmostEqual(sum(e.amount for e in model.ledger if e.kind == "interest"), 30_000.00, places=2)
        self.assertAlmostEqual(tax_return.taxable_income, 13_900.00, places=2)
        self.assertAlmostEqual(tax_return.federal_tax, 1_420.00, places=2)
        self.assertAlmostEqual(person.bank_account_balance, 1_028_580.00, places=2)

    def test_a_checking_account_that_pays_nothing_says_so(self):
        _, person = self._texan(interest_pct=0)
        self.assertEqual(person.bank_account_balance, 1_000_000)

    def test_every_source_of_the_default_agrees(self):
        packaged = FinancialConfig().economy
        self.assertEqual((packaged.cash_yield, packaged.stochastic.cash_yield_mean), (3.0, 3.0))
        # A currency's block without a cash yield has the same default, as for every other series.
        self.assertEqual((CurrencyEconomyConfig().cash_yield, StochasticEconomyConfig().cash_yield_mean), (3.0, 3.0))

    def test_the_cash_of_an_allocation_earns_it_too(self):
        person = _person()
        fund = RothIRA(person, balance=100_000, allocation={"cash": 100})
        run_months(person.model, fund.step)
        self.assertAlmostEqual(fund.balance, 103_000.00, places=6)

    def test_the_floor_adds_three_hundredths_of_a_point(self):
        mean, deviation = (1.03 ** (1 / 12) - 1) * 100, 0.5 / math.sqrt(12)
        normal = statistics.NormalDist()
        floored = mean * normal.cdf(mean / deviation) + deviation * normal.pdf(mean / deviation)
        self.assertAlmostEqual(((1 + floored / 100) ** 12 - 1) * 100, 3.03, places=2)
        economy = LifeModel(start_year=2026, end_year=2027, seed=1, scenario="stochastic").economy
        drawn = statistics.fmean(economy.cash_yield(year) for year in range(2026, 4026))
        self.assertAlmostEqual(drawn, 3.03, delta=0.05)  # 2,000 years: a standard error of 0.011

    def test_the_boom_pays_more_than_the_default_and_the_recession_less(self):
        usual = FinancialConfig().economy.cash_yield
        boom = get_scenario("boom")["economy"]["paths"]["cash_yield"]
        recession = get_scenario("recession")["economy"]["paths"]["cash_yield"]
        self.assertGreater(min(boom.values()), usual)
        self.assertLess(max(recession.values()), usual)

    def test_a_household_whose_accounts_state_their_rates_is_unchanged(self):
        # No account of the examples follows the economy, so the default moves none of their results.
        for name in EXAMPLES:
            data = to_data(load_example(name))
            data["meta"]["end_year"] = data["meta"]["start_year"] + 9
            for mode in ("fixed", "stochastic"):
                frames = []
                for rate in (0.0, 3.0):
                    config = _config(mode=mode, cash_yield=rate, stochastic={"cash_yield_mean": rate})
                    model = build_model(s.HouseholdSpec.model_validate(data), config=config, seed=5)
                    frames.append(model.run().model_frame)
                with self.subTest(example=name, mode=mode):
                    self.assertTrue(frames[0].equals(frames[1]))


class TestAnotherCurrency(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def test_each_account_earns_its_own_currencys_yield(self):
        person = _person(cash_yield=3.0, currencies={"ZZD": {"cash_yield": 5.0}}, fx=FX)
        dollars = BankAccount(person, balance=100_000)
        zzd = BankAccount(person, balance=40_000, currency="ZZD")
        self.assertEqual((dollars.interest_rate, zzd.interest_rate, zzd.annual_yield), (3.0, 5.0, 5.0))
        run_months(person.model, dollars.step)
        run_months(person.model, zzd.step)
        self.assertAlmostEqual(dollars.balance, 103_000.00, places=6)
        self.assertAlmostEqual(zzd.balance, 42_000.00, places=6)

    def test_a_drawn_yield_is_the_currencys_own_draw(self):
        drawn = {"mode": "stochastic", "stochastic": {"cash_yield_mean": 5.0, "cash_yield_vol": 1.0}}
        person = _person(cash_yield=3.0, currencies={"ZZD": drawn}, fx=FX)
        zzd = BankAccount(person, balance=1, currency="ZZD")
        economy = person.model.economy
        for month in range(1, 13):
            person.model.month = month
            self.assertEqual(zzd.monthly_interest_rate, economy.monthly_rate("cash_yield", currency="ZZD"))
        self.assertGreater(len(set(economy.monthly_rates("cash_yield", 2026, currency="ZZD"))), 1)

    def test_without_a_series_it_earns_nothing_unless_it_states_a_rate(self):
        person = _person(cash_yield=3.0, fx=FX)
        follows = BankAccount(person, balance=40_000, currency="ZZD")
        stated = BankAccount(person, balance=40_000, currency="ZZD", interest_pct=5.0, compounding="annual")
        for account in (follows, stated):
            run_months(person.model, account.step)
        self.assertEqual((follows.interest_rate, follows.annual_yield, follows.balance), (0.0, 0.0, 40_000))
        self.assertAlmostEqual(stated.balance, 42_000.00, places=6)


class TestTheValidatorKnowsTheYield(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def findings(self, code, *accounts, economy=None, events=(), scenario=None, end_year=2027, config=None):
        data = minimal(accounts=[{"kind": "bank", "balance": 20000, "interest_pct": 2}, *accounts])
        data["meta"].update({"start_year": 2026, "end_year": end_year}, **({"scenario": scenario} if scenario else {}))
        data["economy"] = {"fx": FX, **(economy or {})}
        data["events"] = list(events)
        found = validate_spec(s.HouseholdSpec.model_validate(data), config=config, include_assumptions=True)
        return [(f.level, f.path) for f in found if f.code == code]

    def test_a_currency_without_a_series_is_a_warning(self):
        zzd = {"kind": "bank", "balance": 10, "currency": "ZZD"}
        code = "missing_cash_yield"
        self.assertEqual(self.findings(code, zzd), [("warning", "people[0].accounts[1].interest_pct")])
        self.assertEqual(self.findings(code, {**zzd, "interest_pct": 0}), [])
        self.assertEqual(self.findings(code, {"kind": "bank", "balance": 10}), [])
        self.assertEqual(self.findings(code, zzd, economy={"currencies": {"ZZD": {"cash_yield_pct": 1}}}), [])
        self.assertEqual(self.findings(code, zzd, config=_config(currencies={"ZZD": {}})), [])
        self.assertEqual(self.findings(code, {**zzd, "currency": "QQQ"}), [])  # reported as unknown_currency
        opened = {"id": "open", "action": "add_account", "at": {"year": 2027}, "person": "pat", "account": zzd}
        self.assertEqual(self.findings(code, events=[opened]), [("warning", "events[0].account.interest_pct")])

    def test_the_idle_cash_warning_reads_the_yield_of_the_run(self):
        follows, zzd = {"kind": "bank", "balance": 10}, {"kind": "bank", "balance": 10, "currency": "ZZD"}
        cases = [
            ({"cash_yield_pct": 0.5}, follows, 1),
            ({"cash_yield_pct": 3}, follows, 0),
            ({"mode": "stochastic", "cash_yield_pct": 3, "stochastic": {"cash_yield_mean_pct": 0}}, follows, 1),
            ({"mode": "stochastic", "cash_yield_pct": 0, "stochastic": {"cash_yield_mean_pct": 3}}, follows, 0),
            ({"cash_yield_pct": 3, "currencies": {"ZZD": {"cash_yield_pct": 0.5}}}, zzd, 1),
            ({"cash_yield_pct": 0.5, "currencies": {"ZZD": {"cash_yield_pct": 3}}}, zzd, 0),
            ({"cash_yield_pct": 3}, zzd, 1),
        ]
        for economy, account, expected in cases:
            with self.subTest(economy=economy, account=account):
                self.assertEqual(
                    len(self.findings("cash_not_invested", account, economy=economy, end_year=2040)), expected
                )
        self.assertEqual(len(self.findings("cash_not_invested", follows, scenario="deflation", end_year=2040)), 1)


if __name__ == "__main__":
    unittest.main()
