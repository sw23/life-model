# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The upkeep of a home follows inflation and a donor-advised fund the equity return, as their siblings do, unless a
household gives a rate."""

import copy
import inspect
import unittest

import yaml

from ..account.brokerage import BrokerageAccount
from ..charity.daf import DonorAdvisedFund
from ..housing.home import HomeExpenses
from ..people.person import Person
from ..spec import build_model, dumps, loads, spec_from_model
from ..spec import schema as s
from ..spec.migrate import migrate_text
from ..spec.validate import validate_spec

UPKEEP = ("maintenance", "improvement", "hoa")
HOUSEHOLD = yaml.safe_load("""
spec_version: 2
meta: {name: Upkeep, start_year: 2026, end_year: 2036}
economy: {mode: fixed, inflation_pct: 4, equity_return_pct: 9}
people:
- id: alex
  name: Alex
  age: 40
  birth: 1986-01
  retirement_age: 65
  spending: {amount_annual: 1000, growth_pct: economy}
  residency: [{state: TX}]
  accounts:
  - {kind: bank, balance: 900000}
  - {kind: daf, balance: 100000}
  housing:
  - kind: home
    purchase_price: 300000
    expenses: {maintenance_annual: 3000, improvement_annual: 1000, hoa_monthly: 100}
""")


def _household(daf=None, expenses=None):
    data = copy.deepcopy(HOUSEHOLD)
    data["people"][0]["accounts"][1].update(daf or {})
    data["people"][0]["housing"][0]["expenses"].update(expenses or {})
    return data


def _built(data):
    model = build_model(loads(yaml.safe_dump(data)), seed=1)
    (alex,) = model.agents_by_type[Person]
    return model, alex


class TestTheDefaults(unittest.TestCase):
    def test_the_spec_and_the_constructors_have_those_of_their_siblings(self):
        expenses, fund = inspect.signature(HomeExpenses).parameters, inspect.signature(DonorAdvisedFund).parameters
        for part in UPKEEP:
            name = f"{part}_growth_pct"
            self.assertEqual(s.HomeExpenses.model_fields[name].default, "economy")
            self.assertIs(expenses[name].default, expenses["property_tax_growth_pct"].default)
        self.assertEqual(s.DonorAdvisedFund.model_fields["growth_pct"].default, "economy")
        self.assertIs(fund["growth_rate"].default, inspect.signature(BrokerageAccount).parameters["growth_pct"].default)

    def test_upkeep_follows_inflation(self):
        model, alex = _built(_household())
        for _ in range(10):
            model.step_year()
        lines = alex.homes[0].expenses.year_lines()
        grown = 1.04**10  # ten year ends at 4%: 48.0% more in 2036
        for line, amount in {"maintenance": 3000, "improvements": 1000, "hoa": 1200}.items():
            self.assertAlmostEqual(lines[line], amount * grown, places=6)

    def test_a_stated_rate_is_kept(self):
        model, alex = _built(_household(expenses={f"{part}_growth_pct": 0 for part in UPKEEP}, daf={"growth_pct": 7}))
        model.step_year()
        self.assertEqual(sum(alex.homes[0].expenses.year_lines().values()), 5200)
        self.assertAlmostEqual(alex.donor_advised_funds[0].balance, 100_000 * 1.07 * 0.994 * 0.95, places=6)

    def test_a_fund_follows_the_equity_return(self):
        # 9% in the year, then the 0.6% fee and the 5% granted.
        model, alex = _built(_household())
        model.step_year()
        self.assertAlmostEqual(alex.donor_advised_funds[0].balance, 100_000 * 1.09 * 0.994 * 0.95, places=6)

    def test_a_fund_in_a_currency_without_a_series_is_refused(self):
        found = [f for f in validate_spec(_household(daf={"currency": "CAD"})) if f.code == "missing_market_series"]
        self.assertEqual([f.path for f in found], ["people[0].accounts[1].growth_pct"])
        self.assertNotIn(
            "missing_market_series",
            [f.code for f in validate_spec(_household(daf={"currency": "CAD", "growth_pct": 5}))],
        )


class TestSavedHouseholds(unittest.TestCase):
    def _saved(self, data):
        person = yaml.safe_load(dumps(spec_from_model(_built(data)[0])))["people"][0]
        (fund,) = [account for account in person["accounts"] if account["kind"] == "daf"]
        expenses = person["housing"][0]["expenses"]
        return fund.get("growth_pct"), [expenses.get(f"{part}_growth_pct") for part in UPKEEP]

    def test_a_fixed_rate_is_written_and_the_default_is_not(self):
        fixed = _household(expenses={f"{part}_growth_pct": 0 for part in UPKEEP}, daf={"growth_pct": 7})
        self.assertEqual(self._saved(fixed), (7, [0, 0, 0]))
        self.assertEqual(self._saved(_household()), (None, [None, None, None]))


class TestTheMigration(unittest.TestCase):
    def test_it_lists_what_a_file_leaves_out(self):
        result = migrate_text("""\
spec_version: 1
people:
- id: alex
  accounts:
  - {kind: daf, balance: 1000}
  - {kind: daf, balance: 1000, growth_pct: 7}
  housing:
  - kind: home
    purchase_price: 300000
    expenses: {maintenance_annual: 3000, hoa_monthly: 100, hoa_growth_pct: 0}
events:
- action: buy_home
  year: 2030
  person: alex
  home: {purchase_price: 400000, expenses: {improvement_annual: 500}}
- {action: add_account, year: 2031, person: alex, account: {kind: daf}}
""")
        self.assertEqual(
            [str(default) for default in result.defaults],
            [
                "people[0].accounts[0].growth_pct (donor-advised fund): economy, was 7",
                "events[1].account.growth_pct (donor-advised fund): economy, was 7",
                "people[0].housing[0].expenses.maintenance_growth_pct (costs of a home): economy, was 0",
                "events[0].home.expenses.improvement_growth_pct (costs of a home): economy, was 0",
            ],
        )


if __name__ == "__main__":
    unittest.main()
