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

**The validator.** The model converts every balance, flow and tax into the reporting currency through a direct pair,
so each currency the household holds or is taxed in needs a pair to it (``missing_fx_pair``). A country whose table
the run projects past its last published year needs its currency's series unless that is the reporting currency
(``missing_currency_series``). Each case below crashed at run time before the check existed (``MissingFxPairError`` in
the first month, ``MissingCurrencyEconomyError`` in 2027).

**Cross rates.** Two other currencies with no pair of their own convert through the reporting currency, so what the
validator requires is enough to run. Reporting in USD with 4 ZZD and 8 ZYD per dollar, 1 ZZD buys 8 / 4 = **2 ZYD**:

* a ZZ resident's ZYD bank pays her ZZD spending: 24,000 ZZD a year is **48,000 ZYD** drawn, 96,000 over two years;
* a ZZ resident moving to ZY in July with ``new_spending`` of 48,000 ZYD pays it from her ZZD bank: 2,000 ZZD a month
  before the move and 4,000 ZYD = 2,000 ZZD after, **48,000 ZZD** over two years;
* reporting in ZYD (8 per dollar, 2 per ZZD), a Texan paid 48,000 ZZD a year by a ZZ employer has her U.S. pay
  figured at 2 / 8 = 0.25 dollars per ZZD: wages of **$12,000** on the return.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..checks import assert_conservation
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


#: A ZZ resident spending 24,000 ZZD a year from one bank (``BANK``), reporting in USD with 4 ZZD and 8 ZYD per dollar.
ZZ_SPENDER = """
meta: {name: Spender, start_year: 2026, end_year: 2027}
economy:
  fx: {pairs: {USD/ZZD: {rate: 4}, USD/ZYD: {rate: 8}}}
people:
  - id: ann
    name: Ann
    age: 50
    birth: '1976-01'
    gender: female
    retirement_age: 65
    country: ZZ
    citizenship: [ZZ]
    spending: {amount_annual: 24000, growth_pct: 0}
    accounts:
      - BANK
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

    def runs(self, text: str) -> LifeModel:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(loads(text), seed=1, config=FinancialConfig())
            model.checks = "strict"
            model.run()
        assert_conservation(model, monthly=True)
        return model

    def test_a_currency_with_no_pair_to_the_reporting_currency(self):
        self.assertEqual(self.errors(ZZ_HOUSEHOLD), [("missing_fx_pair", "people[0]")])
        fixed = ZZ_HOUSEHOLD + "economy:\n  fx: {pairs: {USD/ZZD: {rate: 4}}}\n"
        self.assertEqual(self.errors(fixed), [])
        self.runs(fixed)

    def test_a_reporting_currency_household_without_a_pair(self):
        text = ZZ_HOUSEHOLD.replace("end_year: 2027}", "end_year: 2027, reporting_currency: ZZD}")
        self.assertEqual(self.errors(text), [])
        self.runs(text)

    def test_no_rate_is_derived_through_a_currency_other_than_the_reporting_one(self):
        text = ZZ_HOUSEHOLD.replace(
            "interest_pct: 0}\n",
            "interest_pct: 0}\n      - {kind: bank, id: zy, company: ZY Bank, balance: 100, interest_pct: 0, currency: ZYD}\n",
        )
        text += "economy:\n  fx: {pairs: {USD/ZZD: {rate: 4}, ZZD/ZYD: {rate: 2}}}\n"
        self.assertEqual(self.errors(text), [("missing_fx_pair", "people[0].accounts[1]")])

    def test_two_other_currencies_convert_through_the_reporting_currency(self):
        text = ZZ_SPENDER.replace(
            "BANK",
            "{kind: bank, id: b, company: ZY Bank, balance: 100000, interest_pct: 0, country: ZY, currency: ZYD}",
        )
        self.assertEqual(self.errors(text), [])
        model = self.runs(text)
        (bank,) = model.household.people["ann"].bank_accounts
        self.assertAlmostEqual(100_000 - bank.balance, 2 * 2 * 24_000, places=6)

    def test_a_move_between_two_other_currencies_with_new_spending(self):
        text = ZZ_SPENDER.replace("BANK", "{kind: bank, id: b, company: ZZ Bank, balance: 100000, interest_pct: 0}")
        text += (
            "events:\n  - {action: move, person: ann, at: {year: 2026, month: 7}, country: ZY,"
            " new_spending: {amount_annual: 48000, growth_pct: 0}}\n"
        )
        self.assertEqual(self.errors(text), [])
        model = self.runs(text)
        ann = model.household.people["ann"]
        self.assertEqual(ann.spending.currency, "ZYD")
        (bank,) = ann.bank_accounts
        # 2,000 ZZD a month to June 2026, then 4,000 ZYD (2,000 ZZD) a month through 2027.
        self.assertAlmostEqual(100_000 - bank.balance, 6 * 2_000 + 6 * 4_000 / 2 + 24_000, places=6)

    def test_us_pay_from_another_currency_converts_through_the_reporting_currency(self):
        text = """
meta: {name: Pay, start_year: 2026, end_year: 2026, reporting_currency: ZYD}
economy:
  fx: {pairs: {USD/ZYD: {rate: 8}, ZZD/ZYD: {rate: 2}}}
people:
  - id: ann
    name: Ann
    age: 40
    birth: '1986-01'
    gender: female
    retirement_age: 65
    state: TX
    spending: {amount_annual: 24000, growth_pct: 0}
    jobs:
      - {id: zz, company: ZZ Co, salary_annual: 48000, country: ZZ, payroll: {withholding: w4_default}}
    accounts:
      - {kind: bank, id: b, company: US Bank, balance: 20000, interest_pct: 0}
"""
        self.assertEqual(self.errors(text), [])
        model = self.runs(text)
        ann = model.household.people["ann"]
        self.assertAlmostEqual(model.tax_returns[(2026, ann.unique_id)].wages, 12_000.0, places=6)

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
