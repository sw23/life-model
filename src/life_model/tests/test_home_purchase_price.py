# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The price of a home that a ``buy_home`` event buys is paid in full: by its mortgage and the down payment, which is what
the mortgage leaves unless the event states it."""

import copy
import unittest

from ..spec import build_household, validate_spec
from ..spec.migrate import migrate_data
from .spec_helpers import fixture_config, minimal, spec_of

HOME = {
    "kind": "home",
    "id": "house",
    "purchase_price": 300000,
    "expenses": {"property_tax_pct": 0, "insurance_pct": 0},
}
LOAN = {"original_amount": 240000, "rate_pct": 6, "term_years": 30}


def _household(mortgage: dict | None = None, balance: float = 400000, **event) -> dict:
    data = copy.deepcopy(minimal())
    data["meta"]["end_year"] = 2028
    data["people"][0]["jobs"] = []
    data["people"][0]["accounts"] = [{"kind": "bank", "id": "bank", "balance": balance, "interest_pct": 0}]
    home = {**HOME, **({"mortgage": mortgage} if mortgage else {})}
    data["events"] = [
        {"action": "buy_home", "person": "alex", "at": {"year": 2026}, "home": home, "closing_cost_pct": 0, **event}
    ]
    return data


def _findings(data: dict) -> list:
    return [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]


class TestTheDownPayment(unittest.TestCase):
    def _bought(self, data: dict):
        """The household after its first month, whose purchase made no value from nothing."""
        self.assertEqual(_findings(data), [])
        built = build_household(spec_of(data), collect="month")
        built.model.step()
        rows = [row for row in built.model.ledger if row.source == "price not covered by down payment and mortgage"]
        self.assertEqual(rows, [])
        return built

    def test_unset_it_is_the_whole_price_without_a_mortgage(self):
        built = self._bought(_household())
        self.assertEqual(built.items["house"].purchase.down_payment, 300000)
        self.assertAlmostEqual(built.items["bank"].balance, 400000 - 300000 - 30000 / 12, delta=1)

    def test_unset_it_is_what_the_mortgage_leaves(self):
        built = self._bought(_household(LOAN))
        self.assertEqual(built.items["house"].purchase.down_payment, 60000)

    def test_unset_beside_a_loan_taken_over_it_is_what_the_balance_leaves(self):
        """The loan counts by what is owed at the purchase, not by what was borrowed."""
        built = self._bought(_household({**LOAN, "origination": "2020-01"}))
        home = built.items["house"]
        self.assertLess(home.mortgage.principal, 235000)
        paid_since = home.purchase.down_payment - (300000 - home.mortgage.principal)
        self.assertAlmostEqual(-paid_since, 340.44, places=2)  # the first month's payment on principal

    def test_stated_it_is_paid(self):
        built = self._bought(_household(LOAN, down_payment=60000))
        self.assertEqual(built.items["house"].purchase.down_payment, 60000)

    def test_a_mortgage_for_the_whole_price_needs_none(self):
        for stated in ({}, {"down_payment": 0}):
            with self.subTest(stated=stated):
                built = self._bought(_household({**LOAN, "original_amount": 300000}, **stated))
                self.assertEqual(built.items["house"].purchase.down_payment, 0)


class TestWhatDoesNotAddUp(unittest.TestCase):
    def _finding(self, data: dict):
        (finding,) = _findings(data)
        self.assertEqual(finding.code, "purchase_price_not_covered")
        return finding

    def test_a_down_payment_below_what_the_mortgage_leaves(self):
        finding = self._finding(_household({**LOAN, "original_amount": 100000}, down_payment=1000))
        self.assertEqual(finding.path, "events[0].down_payment")
        self.assertIn("199,000", finding.message)
        self.assertIn("200,000", finding.fix)

    def test_a_down_payment_above_it(self):
        for data in (_household(down_payment=600000), _household(LOAN, down_payment=60010)):
            with self.subTest(data=data["events"][0]):
                self.assertEqual(self._finding(data).path, "events[0].down_payment")

    def test_a_stated_down_payment_of_nothing(self):
        self.assertEqual(self._finding(_household(down_payment=0)).path, "events[0].down_payment")

    def test_a_mortgage_above_the_price(self):
        finding = self._finding(_household({**LOAN, "original_amount": 310000}))
        self.assertEqual(finding.path, "events[0].home.mortgage")

    def test_a_rounded_down_payment_is_close_enough(self):
        self.assertEqual(_findings(_household({**LOAN, "original_amount": 240000.45}, down_payment=60000)), [])

    def test_a_mortgage_without_enough_terms(self):
        (finding,) = _findings(_household({"original_amount": 240000, "rate_pct": 6}, down_payment=60000))
        self.assertEqual(finding.code, "loan_terms")
        self.assertTrue(finding.path.startswith("events[0].home.mortgage."))

    def test_a_home_already_owned_is_not_asked(self):
        data = _household()
        data["people"][0]["housing"] = [HOME]
        data["events"] = []
        self.assertEqual(_findings(data), [])


class TestAMigratedPurchase(unittest.TestCase):
    """What the format 1 file did not state, the event pays."""

    def _migrated(self, **home) -> dict:
        data = _household()
        data["spec_version"] = 1
        data["people"][0]["housing"] = [{**HOME, "purchase": True, **home}]
        del data["events"]
        return migrate_data(data)[0]

    def test_a_down_payment_of_nothing_is_left_out(self):
        for home in ({}, {"down_payment": 0}, {"mortgage": LOAN}, {"mortgage": LOAN, "down_payment": 60000}):
            with self.subTest(home=home):
                self.assertEqual(_findings(self._migrated(**home)), [])

    def test_one_that_does_not_add_up_is_reported(self):
        (finding,) = _findings(self._migrated(down_payment=60000))
        self.assertEqual(finding.code, "purchase_price_not_covered")


if __name__ == "__main__":
    unittest.main()
