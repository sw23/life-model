# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The market dimension of asset classes (Plan 36.7b, 36-D7): ``"equity:US"`` allocation keys, cross-market
growth through the exchange rate, drift and rebalancing with mixed markets, the spec and the validator.

Stubland (``ZZ``, currency ``ZZD``) comes from :mod:`.stub_residence`. Its economy earns 10% on equity and 4% on
bonds against 7% and 3% for the dollar, and the USD/ZZD rate (ZZD per USD) is 4, except 5 in January 2026: from
a dollar account, a ZZD holding loses a fifth of its value in January and gains a quarter back in February.
"""

import unittest

from ..account.bank import BankAccount
from ..account.traditional_IRA import TraditionalIRA
from ..base_classes import Investment
from ..config.financial_config import FinancialConfig
from ..estate.trust import Trust, TrustType
from ..markets import ASSET_CLASS_RATES, resolve_asset_class, split_asset_class
from ..model import LifeModel
from ..montecarlo import MonteCarloResult, _money_columns
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_model, spec_from_model, validate_spec
from ..spec import schema as s
from .spec_helpers import minimal
from .stub_residence import register_stubland

#: The USD/ZZD path (ZZD per USD): 4 everywhere but January 2026.
FX_PATH = {"2026-01": 5.0}


def _economy(*, zzd: bool = True, pair: bool = True, mode: str = "fixed") -> dict:
    economy: dict = {"mode": mode, "equity_return": 7.0, "bond_return": 3.0}
    if zzd:
        economy["currencies"] = {"ZZD": {"mode": mode, "equity_return": 10.0, "bond_return": 4.0}}
    if pair:
        fx = {"mode": "path", "rate": 4.0, "paths": FX_PATH}
        if mode == "stochastic":
            fx = {"mode": "stochastic", "rate": 4.0, "volatility": 8.0}
        economy["fx"] = {"pairs": {"USD/ZZD": fx}}
    return economy


def _config(**kwargs) -> FinancialConfig:
    cfg = FinancialConfig()
    cfg.apply_scenario("markets", {"economy": _economy(**kwargs)})
    return cfg


class _Holding(Investment):
    """A minimal concrete investment with a single asset class."""

    def get_balance(self) -> float:
        return self.balance

    def deposit(self, amount: float) -> bool:
        self.balance += amount
        return True

    def withdraw(self, amount: float) -> float:
        self.balance -= amount
        return amount


class MarketCase(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def household(self, *, checks: str = "off", seed: int | None = 1, config: FinancialConfig | None = None, **economy):
        config = config or _config(**economy)
        model = LifeModel(start_year=2026, end_year=2027, seed=seed, checks=checks, config=config)
        person = Person(Family(model), "Alex", 40, 65, Spending(model, 0), state="TX")
        BankAccount(person, company="Bank", balance=1_000_000, interest_pct=0.0)
        return model, person


#: Monthly rates (fractions) of the fixed economy.
R_US_EQUITY = 1.07 ** (1 / 12) - 1
R_US_BOND = 1.03 ** (1 / 12) - 1
R_ZZ_EQUITY = 1.10 ** (1 / 12) - 1


class TestAssetClassKeys(MarketCase):
    def test_split_and_resolve(self):
        self.assertEqual(split_asset_class("equity"), ("equity", None))
        self.assertEqual(split_asset_class("bond:ZZ"), ("bond", "ZZ"))
        self.assertEqual(resolve_asset_class("equity", "ZZD"), ("equity_return", "ZZD"))
        self.assertEqual(resolve_asset_class("equity:US", "ZZD"), ("equity_return", "USD"))
        self.assertEqual(resolve_asset_class("cash:ZZ", "USD"), ("cash_yield", "ZZD"))
        for bad in ("stock", "equity:", ":US", "equity:QQ", "stock:US"):
            with self.subTest(key=bad), self.assertRaises(ValueError):
                split_asset_class(bad)

    def test_the_class_table_keeps_its_keys(self):
        self.assertEqual(list(Investment._ASSET_CLASS_RATES), ["equity", "bond", "cash"])
        self.assertIs(Investment._ASSET_CLASS_RATES, ASSET_CLASS_RATES)

    def test_constructors_reject_an_unknown_market(self):
        _model, person = self.household()
        with self.assertRaises(ValueError):
            TraditionalIRA(person, balance=10, allocation={"equity": 50, "equity:QQ": 50})
        with self.assertRaises(ValueError):
            _Holding(person, balance=10, asset_class="bond:QQ")
        with self.assertRaises(ValueError):
            Trust(person, TrustType.REVOCABLE, [person], asset_class="equity:QQ")


class TestCrossMarketGrowth(MarketCase):
    def test_one_month_hand_checked(self):
        _model, person = self.household()
        ira = TraditionalIRA(person, balance=100_000, allocation={"equity": 60, "equity:ZZ": 40})
        # January 2026: USD per ZZD goes from 1/4 (December) to 1/5, a ratio of 0.8.
        cross = (1 + R_ZZ_EQUITY) * 0.8 - 1
        self.assertAlmostEqual(cross, -0.193621, places=6)
        expected = 100_000 * (0.6 * R_US_EQUITY + 0.4 * cross)
        self.assertAlmostEqual(expected, -7405.58, places=2)
        self.assertAlmostEqual(ira.monthly_growth_rate, expected / 1000, places=9)
        self.assertAlmostEqual(ira.apply_growth(), expected, places=6)
        self.assertAlmostEqual(ira.balance, 100_000 + expected, places=6)

    def test_the_rate_moves_both_ways(self):
        model, person = self.household(checks="strict")
        holding = _Holding(person, balance=1000, asset_class="equity:ZZ")
        model.step()  # January: 0.8
        model.step()  # February: back from 5 to 4 ZZD per USD, 1.25
        jan, feb = holding.stat_growth_history
        self.assertAlmostEqual(jan, 1000 * ((1 + R_ZZ_EQUITY) * 0.8 - 1), places=9)
        self.assertAlmostEqual(feb, (1000 + jan) * ((1 + R_ZZ_EQUITY) * 1.25 - 1), places=9)
        # Over the two months the currency is back where it started: the ZZD return alone.
        self.assertAlmostEqual(holding.balance, 1000 * (1 + R_ZZ_EQUITY) ** 2, places=9)

    def test_a_foreign_account_converts_the_us_market(self):
        _model, person = self.household()
        # ZZD account: "equity" is Stubland's market, "equity:US" the dollar market seen in ZZD.
        home = _Holding(person, balance=1000, asset_class="equity", currency="ZZD")
        us = _Holding(person, balance=1000, asset_class="equity:US", currency="ZZD")
        self.assertAlmostEqual(home.monthly_growth_rate, R_ZZ_EQUITY * 100, places=12)
        # ZZD per USD goes from 4 to 5 in January, a ratio of 1.25.
        self.assertAlmostEqual(us.monthly_growth_rate, ((1 + R_US_EQUITY) * 1.25 - 1) * 100, places=12)

    def test_the_annual_rate_compounds_the_months(self):
        _model, person = self.household()
        ira = TraditionalIRA(person, balance=100, allocation={"equity": 60, "equity:ZZ": 40})
        # December 2025 to December 2026 is 4 to 4 ZZD per USD: the ZZD return alone.
        self.assertAlmostEqual(ira.growth_rate, 0.6 * 7.0 + 0.4 * 10.0, places=9)
        config = _config()
        config.apply_scenario("markets", {"economy": {"fx": {"pairs": {"USD/ZZD": {"paths": {"2026-12": 4.2}}}}}})
        model, person = self.household(config=config)
        holding = _Holding(person, balance=1000, asset_class="equity:ZZ")
        # 4 ZZD per USD in December 2025, 4.2 in December 2026.
        self.assertAlmostEqual(holding.growth_rate, (1.10 * 4 / 4.2 - 1) * 100, places=9)
        annual = holding.growth_rate
        for _ in range(12):
            model.step()
        self.assertAlmostEqual((holding.balance / 1000 - 1) * 100, annual, places=9)

    def test_a_trust_in_another_market(self):
        _model, person = self.household()
        trust = Trust(person, TrustType.REVOCABLE, [person], balance=1000, asset_class="bond:ZZ")
        r_zz_bond = 1.04 ** (1 / 12) - 1
        self.assertAlmostEqual(trust.monthly_growth_rate, ((1 + r_zz_bond) * 0.8 - 1) * 100, places=12)
        self.assertAlmostEqual(trust.growth_rate, 4.0, places=9)


class TestDriftAndRebalance(MarketCase):
    def test_mixed_markets_drift_and_rebalance_at_year_end(self):
        model, person = self.household(checks="strict")
        target = {"equity": 0.5, "bond": 0.2, "equity:ZZ": 0.3}
        ira = TraditionalIRA(person, balance=100_000, allocation={k: v * 100 for k, v in target.items()})
        model.step()
        grown = {
            "equity": 0.5 * (1 + R_US_EQUITY),
            "bond": 0.2 * (1 + R_US_BOND),
            "equity:ZZ": 0.3 * (1 + R_ZZ_EQUITY) * 0.8,
        }
        total = sum(grown.values())
        for key, value in grown.items():
            self.assertAlmostEqual(ira._weights[key], value / total, places=12)
        # February grows at the drifted weights, so the ZZD sleeve's 25% rebound counts on its smaller share.
        balance = ira.balance
        model.step()
        feb = {
            "equity": R_US_EQUITY,
            "bond": R_US_BOND,
            "equity:ZZ": (1 + R_ZZ_EQUITY) * 1.25 - 1,
        }
        expected = balance * sum(grown[k] / total * feb[k] for k in feb)
        self.assertAlmostEqual(ira.stat_growth_history[-1], expected, places=6)
        self.assertNotEqual(ira._weights, ira.allocation)
        for _ in range(10):
            model.step()
        self.assertEqual(ira._weights, ira.allocation)  # rebalanced at the year end
        self.assertEqual(ira.allocation, target)


class TestUSAccountsAreUnaffected(MarketCase):
    def test_home_market_is_the_economy_rate_itself(self):
        model, person = self.household()
        economy = model.economy
        plain = _Holding(person, balance=1000)
        named = _Holding(person, balance=1000, asset_class="equity:US")
        self.assertEqual(plain.monthly_growth_rate, economy.monthly_rate("equity_return"))
        self.assertEqual(named.monthly_growth_rate, economy.monthly_rate("equity_return"))
        self.assertEqual(plain.growth_rate, economy.rate("equity_return"))
        blended = TraditionalIRA(person, balance=1000, allocation={"equity": 70, "bond": 30})
        self.assertEqual(
            blended.monthly_growth_rate,
            0.7 * economy.monthly_rate("equity_return") + 0.3 * economy.monthly_rate("bond_return"),
        )

    def test_another_market_in_the_model_leaves_us_growth_and_draws_alone(self):
        def growth(**economy):
            model, person = self.household(seed=7, mode="stochastic", **economy)
            ira = TraditionalIRA(person, balance=100_000, allocation={"equity": 70, "bond": 30})
            if economy.get("zzd", True):
                _Holding(person, balance=1000, asset_class="equity:ZZ")  # draws the ZZD series and the pair
            for _ in range(24):
                model.step()
            return ira.stat_growth_history, ira._weights

        us_only = growth(zzd=False, pair=False)
        with_zzd = growth()
        self.assertEqual(len(us_only[0]), 24)
        self.assertEqual(us_only, with_zzd)


class TestSpecMarkets(MarketCase):
    def spec(self, accounts, **meta) -> s.HouseholdSpec:
        data = minimal(accounts=[{"kind": "bank", "balance": 20000}, *accounts])
        data["meta"].update(meta)
        return s.HouseholdSpec.model_validate(data)

    def codes(self, spec, config=None) -> list[str]:
        return [f.code for f in validate_spec(spec, config=config)]

    def test_the_schema_takes_the_market_form(self):
        spec = self.spec([{"kind": "roth_ira", "balance": 10, "allocation_pct": {"equity": 60, "equity:US": 40}}])
        self.assertEqual(spec.people[0].accounts[1].allocation_pct, {"equity": 60, "equity:US": 40})
        for bad in ({"equity:us": 100}, {"stock:US": 100}, {"equity:USA": 100}):
            with self.subTest(allocation=bad), self.assertRaises(ValueError):
                self.spec([{"kind": "roth_ira", "balance": 10, "allocation_pct": bad}])
        trust = {"kind": "trust", "trust_type": "revocable", "asset_class": "bond:US"}
        self.assertEqual(self.spec([trust]).people[0].accounts[1].asset_class, "bond:US")

    def test_the_validator_checks_the_market(self):
        account = {"kind": "brokerage", "balance": 10, "allocation_pct": {"equity": 60, "equity:ZZ": 40}}
        self.assertIn("missing_market_series", self.codes(self.spec([account])))
        self.assertIn("missing_fx_pair", self.codes(self.spec([account]), _config(pair=False)))
        self.assertNotIn("missing_fx_pair", self.codes(self.spec([account]), _config(zzd=False)))
        self.assertIn("missing_market_series", self.codes(self.spec([account]), _config(zzd=False)))
        clean = self.codes(self.spec([account]), _config())
        for code in ("unknown_market", "missing_market_series", "missing_fx_pair"):
            self.assertNotIn(code, clean)
        unknown = {"kind": "roth_ira", "balance": 10, "allocation_pct": {"equity:QQ": 100}}
        self.assertIn("unknown_market", self.codes(self.spec([unknown])))
        trust = {"kind": "trust", "trust_type": "irrevocable", "asset_class": "equity:QQ"}
        self.assertIn("unknown_market", self.codes(self.spec([trust])))
        # A fixed growth rate does not follow the economy, so only the market itself is checked.
        fixed = {**account, "growth_pct": 5.0}
        self.assertNotIn("missing_market_series", self.codes(self.spec([fixed])))
        # The U.S. market in a dollar account needs nothing more.
        us = {"kind": "roth_ira", "balance": 10, "allocation_pct": {"equity": 50, "equity:US": 50}}
        self.assertEqual(
            [c for c in self.codes(self.spec([us])) if c in ("unknown_market", "missing_market_series")], []
        )

    def test_the_builder_and_extractor_round_trip(self):
        accounts = [
            {"kind": "traditional_ira", "balance": 1000, "allocation_pct": {"bond": 30, "equity:ZZ": 70}},
            {"kind": "trust", "trust_type": "revocable", "balance": 500, "asset_class": "equity:ZZ"},
        ]
        config = _config()
        config.scenario = None  # not a packaged scenario: the extractor compares with the packaged defaults
        model = build_model(self.spec(accounts), config=config)
        person = model.household.people["alex"]
        (ira,) = person.traditional_iras
        self.assertEqual(ira.allocation_pct, {"bond": 30, "equity:ZZ": 70})
        (trust,) = person.trusts
        self.assertEqual(trust.asset_class, "equity:ZZ")
        out = spec_from_model(model).model_dump(mode="json")["people"][0]["accounts"]
        by_kind = {a["kind"]: a for a in out}
        self.assertEqual(by_kind["traditional_ira"]["allocation_pct"], {"bond": 30, "equity:ZZ": 70})
        self.assertEqual(by_kind["trust"]["asset_class"], "equity:ZZ")
        model.run()
        self.assertEqual(len(ira.stat_growth_history), 60)  # five years of monthly growth


class TestMonteCarloRealTerms(unittest.TestCase):
    def test_real_terms_and_its_alias(self):
        import pandas as pd

        column = _money_columns()[0]
        frame = pd.DataFrame({"Year": [2026, 2027], column: [100.0, 110.0]})
        result = MonteCarloResult([frame, frame.copy()], deflators=[{2026: 1.0, 2027: 1.1}, {2026: 1.0, 2027: 1.0}])
        real = result.real_terms()
        self.assertTrue(real.real)
        self.assertEqual(list(real.frames[0][column]), [100.0, 110.0 / 1.1])
        self.assertEqual(list(real.frames[1][column]), [100.0, 110.0])
        self.assertIs(real.real_terms(), real)
        alias = result.real_dollars()
        for a, b in zip(alias.frames, real.frames, strict=True):
            pd.testing.assert_frame_equal(a, b)


if __name__ == "__main__":
    unittest.main()
