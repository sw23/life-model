# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What cash earns without a rate of its own: the economy's cash yield, in the account's own currency.

**Another currency.** With a dollar yield of 3% and a ZZD yield of 5%, 100,000 dollars earn **3,000.00** dollars in a
year and 40,000 ZZD earn **2,000.00** ZZD. In a currency the economy has no series for, an account without a stated rate
earns nothing, and the validator says so.
"""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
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
