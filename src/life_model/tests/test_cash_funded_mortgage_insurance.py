# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Mortgage insurance on the loan of a purchase sized from bank cash (``cash_funding.pmi`` and ``pmi_monthly``)."""

import copy
import unittest

import yaml

from ..spec import build_household, spec_from_model
from ..spec.migrate import MigrationError, migrate_data, migrate_text
from .spec_helpers import minimal, spec_of

HOME = {
    "kind": "home",
    "id": "house",
    "purchase_price": 300000,
    "expenses": {"property_tax_pct": 0, "insurance_pct": 0},
}
FUNDING = {
    "closing_costs": 0,
    "cash_floor": 170000,
    "minimum_down_payment": 0,
    "mortgage_limit": 300000,
    "rate_pct": 6,
    "term_years": 30,
}


def _household(year: int = 2026, **funding) -> dict:
    """A household that buys with $30,000 down, a tenth of the price."""
    data = copy.deepcopy(minimal())
    data["meta"]["end_year"] = 2028
    data["people"][0]["accounts"] = [{"kind": "bank", "id": "bank", "balance": 200000, "interest_pct": 0}]
    data["people"][0]["jobs"] = []
    event = {"action": "buy_home", "person": "alex", "at": {"year": year, "month": 1}, "home": HOME}
    data["events"] = [{**event, "cash_funding": {**FUNDING, **funding}}]
    return data


def _old(**home) -> dict:
    """The same household in format 1, with ``home``'s fields on the home."""
    data = _household()
    data["spec_version"] = 1
    data["events"][0]["home"] = {**HOME, **home}
    return data


class TestTheLoan(unittest.TestCase):
    def _premium(self, data: dict) -> float:
        built = build_household(spec_of(data), collect="month")
        built.model.step()
        built.model.step()
        self.assertAlmostEqual(built.items["house"].mortgage.loan_amount, 270000, delta=5000)
        return built.items["house"].year_payment.get("pmi", 0)

    def test_the_statements_premium_is_charged(self):
        self.assertAlmostEqual(self._premium(_household(pmi_monthly=400)), 400)

    def test_a_loan_without_insurance_pays_none(self):
        self.assertEqual(self._premium(_household(pmi=False)), 0)

    def test_without_either_the_configured_rate_is_charged(self):
        self.assertGreater(self._premium(_household()), 0)

    def test_a_saved_household_keeps_them(self):
        spec = spec_of(_household(year=2027, pmi=False, pmi_monthly=400))
        built = build_household(spec)
        (event,) = spec_from_model(built.model).events
        self.assertEqual((event.cash_funding.pmi, event.cash_funding.pmi_monthly), (False, 400))


class TestTheMigration(unittest.TestCase):
    def test_the_homes_fields_go_to_the_funding(self):
        migrated, changes = migrate_data(_old(pmi=False, pmi_monthly=400))
        event = migrated["events"][0]
        self.assertEqual(event["cash_funding"], {**FUNDING, "pmi": False, "pmi_monthly": 400})
        self.assertEqual(event["home"], HOME)
        moved = {change.old: change.new for change in changes}
        self.assertEqual(moved["events[0].home.pmi_monthly"], "events[0].cash_funding.pmi_monthly")
        spec_of(migrated)

    def test_the_text_keeps_its_comments(self):
        text = """\
spec_version: 1
meta: {name: old, start_year: 2026}
people:
  - id: alex
    age: 40
events:
  - action: buy_home
    person: alex
    at: {year: 2027}
    cash_funding:
      closing_costs: 0
      term_years: 30
    home:
      kind: home
      pmi_monthly: 400  # the lender's quote
      purchase_price: 300000
"""
        result = migrate_text(text)
        self.assertTrue(result.comments_kept)
        self.assertIn("      term_years: 30\n      pmi_monthly: 400  # the lender's quote\n", result.text)
        self.assertEqual(yaml.safe_load(result.text), migrate_data(yaml.safe_load(text))[0])

    def test_a_home_paid_for_without_a_loan_has_none(self):
        data = _old(pmi_monthly=400)
        del data["events"][0]["cash_funding"]
        changes = {change.old: change.new for change in migrate_data(data)[1]}
        self.assertIn("dropped", changes["events[0].home.pmi_monthly"])

    def test_one_given_both_ways_is_an_error(self):
        data = _old(pmi_monthly=400)
        data["events"][0]["cash_funding"]["pmi_monthly"] = 300
        with self.assertRaisesRegex(MigrationError, "keep one"):
            migrate_data(data)


if __name__ == "__main__":
    unittest.main()
