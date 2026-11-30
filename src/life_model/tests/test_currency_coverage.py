# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The exchange rates and economy series a model needs, and the validator errors when a spec lacks them.

**The U.S. table without the U.S.** Every model builds the U.S. config each year (it carries the neutral sections),
projected past the last published U.S. year by inflation. While the model involves the U.S. that is the dollar's
inflation; a household with no U.S. connection projects it with the reporting currency's, so it runs without a USD
series. With top-level (reporting, ZZD) inflation of 3% and a USD series of 1%, three years past the table the factor
is 1.03^3 = **1.092727** for a ZZ household and 1.01^3 = **1.030301** once the U.S. is involved.

**The validator.** The model converts every balance, flow and tax into the reporting currency through a direct pair
(it derives no cross rate), so each currency the household holds or is taxed in needs a pair to it
(``missing_fx_pair``). A country whose table the run projects past its last published year needs its currency's
series unless that is the reporting currency (``missing_currency_series``). Each case below crashed at run time
before the check existed (``MissingFxPairError`` in the first month, ``MissingCurrencyEconomyError`` in 2027).
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec.builder import build_model
from ..spec.io import loads
from ..spec.validate import validate_spec
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries

#: A ZZ resident with a ZZD bank and job; the reporting currency is the default, USD.
ZZ_HOUSEHOLD = """
meta: {name: ZZ, start_year: 2026, end_year: 2027}
people:
  - id: ann
    name: Ann
    age: 40
    birth: '1986-01'
    gender: female
    retirement_age: 65
    country: ZZ
    citizenship: [ZZ]
    spending: {amount_annual: 24000, growth_pct: 2}
    jobs:
      - {id: local, company: ZZ Local, salary_annual: 60000, raise_pct: 2}
    accounts:
      - {kind: bank, id: ann_bank, company: ZZ Bank, balance: 50000, interest_pct: 0}
"""

#: A Texas household reporting in ZZD.
TX_REPORTING_IN_ZZD = """
meta: {name: TX, start_year: 2026, end_year: 2027, reporting_currency: ZZD}
people:
  - id: alex
    name: Alex
    age: 40
    birth: '1986-01'
    gender: male
    retirement_age: 65
    state: TX
    spending: {amount_annual: 30000, growth_pct: 2}
    jobs:
      - {id: co, company: Co, salary_annual: 80000, raise_pct: 2}
    accounts:
      - {kind: bank, id: b, company: USD Bank, balance: 20000, interest_pct: 0}
economy:
  fx: {pairs: {USD/ZZD: {rate: 4}}}
"""


def _config(**economy) -> FinancialConfig:
    config = FinancialConfig()
    if economy:
        config.apply_scenario("coverage", {"economy": economy})
    return config


class TestTheUSTableWithoutTheUS(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _zz_household(self, config: FinancialConfig, years_past: int) -> LifeModel:
        last = max(config.model.tax_years)
        model = LifeModel(
            start_year=last,
            end_year=last + years_past,
            seed=1,
            checks="strict",
            config=config,
            reporting_currency="ZZD",
        )
        ann = Person(Family(model), "Ann", 40, 65, Spending(model, base_annual=24_000), country="ZZ")
        BankAccount(ann, company="ZZ Bank", balance=50_000, interest_pct=0.0)
        Job(ann, company="ZZ Local", salary=Salary(model, base_annual=60_000))
        return model

    def test_a_zz_household_reporting_in_zzd_runs_past_the_us_table(self):
        model = self._zz_household(_config(), 1)
        self.assertNotIn("USD", model.config.model.economy.currencies)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
        self.assertFalse(model.running)

    def test_the_us_table_follows_the_reporting_cpi_until_the_us_is_involved(self):
        model = self._zz_household(_config(inflation=3.0, currencies={"USD": {"inflation": 1.0}}), 3)
        last = max(model.config.model.tax_years)
        self.assertAlmostEqual(model._tax_projection_factor(last + 3), 1.03**3)
        before = model.config_for_year(last + 3)
        model.register_country("US")
        self.assertAlmostEqual(model._tax_projection_factor(last + 3), 1.01**3)
        self.assertIsNot(model.config_for_year(last + 3), before)


class TestTheValidatorChecksRatesAndSeries(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self, fragments=True)

    def errors(self, text: str) -> list[tuple[str, str]]:
        return [(f.code, f.path) for f in validate_spec(loads(text), config=FinancialConfig()) if f.level == "error"]

    def runs(self, text: str) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(loads(text), seed=1, config=FinancialConfig())
            model.checks = "strict"
            model.run()

    def test_a_currency_with_no_pair_to_the_reporting_currency(self):
        self.assertEqual(self.errors(ZZ_HOUSEHOLD), [("missing_fx_pair", "people[0]")])
        fixed = ZZ_HOUSEHOLD + "economy:\n  fx: {pairs: {USD/ZZD: {rate: 4}}}\n"
        self.assertEqual(self.errors(fixed), [])
        self.runs(fixed)

    def test_a_reporting_currency_household_without_a_pair(self):
        text = ZZ_HOUSEHOLD.replace("end_year: 2027}", "end_year: 2027, reporting_currency: ZZD}")
        self.assertEqual(self.errors(text), [])
        self.runs(text)

    def test_no_cross_rate_is_derived(self):
        text = ZZ_HOUSEHOLD.replace(
            "interest_pct: 0}\n",
            "interest_pct: 0}\n      - {kind: bank, id: zy, company: ZY Bank, balance: 100, interest_pct: 0, currency: ZYD}\n",
        )
        text += "economy:\n  fx: {pairs: {USD/ZZD: {rate: 4}, ZZD/ZYD: {rate: 2}}}\n"
        self.assertEqual(self.errors(text), [("missing_fx_pair", "people[0].accounts[1]")])

    def test_a_pair_a_move_already_reports_is_reported_once(self):
        text = TX_REPORTING_IN_ZZD.replace("reporting_currency: ZZD}", "}").replace(
            "economy:\n  fx: {pairs: {USD/ZZD: {rate: 4}}}\n",
            "events:\n  - {action: move, person: alex, at: {year: 2027, month: 1}, country: ZZ}\n",
        )
        self.assertEqual(self.errors(text), [("missing_fx_pair", "events[0]")])

    def test_a_country_projected_past_its_table_needs_its_series(self):
        self.assertEqual(self.errors(TX_REPORTING_IN_ZZD), [("missing_currency_series", "people[0]")])
        within = TX_REPORTING_IN_ZZD.replace("end_year: 2027", "end_year: 2026")
        self.assertEqual(self.errors(within), [])
        fixed = TX_REPORTING_IN_ZZD.replace("economy:\n", "economy:\n  currencies: {USD: {}}\n")
        self.assertEqual(self.errors(fixed), [])
        self.runs(fixed)


if __name__ == "__main__":
    unittest.main()
