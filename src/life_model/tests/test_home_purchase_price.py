# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The price of a home that a ``buy_home`` event buys is paid in full: by its mortgage and the down payment, which is what
the mortgage leaves unless the event states it. A loan can lend its own fee besides."""

import copy
import unittest

from ..spec import build_household, validate_spec
from ..spec.migrate import migrate_data
from .spec_helpers import fixture_config, minimal, spec_of
from .stub_countries.zy import register_zy

HOME = {
    "kind": "home",
    "id": "house",
    "purchase_price": 300000,
    "expenses": {"property_tax_pct": 0, "insurance_pct": 0},
}
LOAN = {"original_amount": 240000, "rate_pct": 6, "term_years": 30}

#: The loan and the down payment on a home of 300,000, and the fee in it.
FEES = {
    "FHA, 1.75% of 289,500": (294566.25, 10500, 5066.25),
    "VA, 2.15% with no down payment": (306450, 0, 6450),
    "VA, not stated": (306450, None, 6450),
    "VA, 3.3% after the first use": (309900, 0, 9900),
    "a down payment rounded up": (240000, 60010, 10),
}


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
        for data in (_household(down_payment=600000), _household(LOAN, down_payment=70000)):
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

    def test_a_purchase_before_the_run(self):
        """The buyer's country is then the one they live in first."""
        for loan, down in ((None, 1000), (LOAN, 50000), ({**LOAN, "original_amount": 306450}, 0)):
            data = _household(loan, down_payment=down, at={"year": 2024, "month": 3})
            with self.subTest(down=down):
                self.assertIn("event_before_start", [f.code for f in _findings(data)])

    def test_a_home_already_owned_is_not_asked(self):
        data = _household()
        data["people"][0]["housing"] = [HOME]
        data["events"] = []
        self.assertEqual(_findings(data), [])


class TestAFeeThatTheLoanPays(unittest.TestCase):
    """An upfront insurance premium, guarantee fee or funding fee is added to a new loan, which then exceeds the rest of the
    price by it."""

    def _terms(self, amount: float, down: float | None, **mortgage) -> dict:
        loan = {**LOAN, "original_amount": amount, "pmi": False, **mortgage}
        return _household(loan, **({} if down is None else {"down_payment": down}))

    def test_it_is_borrowed_and_spent(self):
        for name, (amount, down, fee) in FEES.items():
            with self.subTest(name):
                data = self._terms(amount, down)
                self.assertEqual(_findings(data), [])
                built = build_household(spec_of(data), collect="month")
                model = built.model
                model.checks = "strict"
                model.step()
                home = built.items["house"]
                self.assertEqual((home.home_value, home.cost_basis), (300000, 300000))
                self.assertAlmostEqual(home.mortgage.principal, amount, places=2)
                entries = [e for e in model.ledger if (e.cause or "").startswith("purchase of")]
                paid = sum(e.amount for e in entries if e.kind == "housing" and e.sink != "loan fee")
                borrowed = sum(e.amount for e in entries if e.kind == "borrow")
                fees = [e.amount for e in entries if e.sink == "loan fee"]
                self.assertAlmostEqual(paid, down or 0, places=2)
                self.assertAlmostEqual(borrowed, amount - fee, places=2)
                self.assertEqual([round(spent, 2) for spent in fees], [fee])
                self.assertEqual([e for e in entries if e.kind == "opening_balance"], [])
                model.run()

    def test_the_warning_says_how_the_amounts_were_read(self):
        def warning(data: dict):
            (found,) = [f for f in validate_spec(data, config=fixture_config()) if f.code == "financed_fee"]
            return found

        stated = warning(self._terms(294566.25, 10500))
        self.assertEqual((stated.level, stated.path), ("warning", "events[0].home.mortgage"))
        self.assertIn("$5,066", stated.message)
        self.assertIn("set down_payment to $5,434", stated.fix)
        self.assertIn("$300,000", warning(self._terms(306450, None)).fix)
        data = self._terms(306450, None)
        data["meta"]["accepted_warnings"] = ["financed_fee"]
        self.assertNotIn("financed_fee", [f.code for f in validate_spec(data, config=fixture_config())])

    def test_more_than_any_fee_is_refused(self):
        for amount, down, path in (
            (309950, 0, "events[0].home.mortgage"),
            (299400, 10500, "events[0].down_payment"),
            (320000, None, "events[0].home.mortgage"),
        ):
            with self.subTest(amount=amount):
                (finding,) = _findings(self._terms(amount, down))
                self.assertEqual((finding.code, finding.path), ("purchase_price_not_covered", path))
                self.assertIn("3.3%", finding.fix)

    def test_a_loan_taken_over_has_no_new_fee(self):
        (finding,) = _findings(self._terms(240000, 70000, origination="2020-01"))
        self.assertEqual(finding.code, "purchase_price_not_covered")

    def test_where_the_run_adds_the_premium_itself(self):
        """In Canada the insurer's premium is added to the loan at the closing: a loan that has it would count it twice."""
        for country in ({"residency": [{"country": "CA", "province": "ON"}]}, {}):
            data = self._terms(294000, 15000)
            data["people"][0].update(country)
            if not country:
                data["events"].insert(
                    0, {"action": "move", "person": "alex", "at": 2026, "country": "CA", "province": "ON"}
                )
            with self.subTest(country=country):
                (finding,) = [f for f in _findings(data) if f.code == "purchase_price_not_covered"]
                self.assertIn("adds the premium", finding.message)
                self.assertIn("285,000", finding.fix)


class TestTheFeeOfAnotherCountry(unittest.TestCase):
    def test_the_limit_is_of_the_homes_country(self):
        """In ZY a loan of 200,000 can lend a fee of 2%, 4,000, besides."""
        register_zy(self, fragment=True)
        for amount, found in (
            (200000, []),
            (203900, [("warning", "financed_fee")]),
            (204100, [("error", "purchase_price_not_covered")]),
        ):
            data = _household({**LOAN, "original_amount": amount}, down_payment=100000)
            data["meta"]["default_country"] = "ZY"
            data["people"][0]["residency"] = [{"country": "ZY", "province": "N"}]
            with self.subTest(amount=amount):
                findings = [f for f in validate_spec(data) if f.path.startswith("events[0]")]
                self.assertEqual([(f.level, f.code) for f in findings], found)
                if found != [("error", "purchase_price_not_covered")]:
                    self.assertEqual([f for f in validate_spec(data) if f.level == "error"], [])
                    model = build_household(spec_of(data), collect="month").model
                    model.step()
                    fees = [(e.amount, e.currency) for e in model.ledger if e.sink == "loan fee"]
                    self.assertEqual(fees, [(3900, "ZYD")] if found else [])


class TestTheLeastDownPayment(unittest.TestCase):
    def test_a_loan_taken_over_in_canada(self):
        """What it still owes in the month of the purchase leaves less of the price than a lender there asks for."""
        for borrowed, codes in ((305000, ["down_payment_below_minimum"]), (250000, [])):
            data = _household({**LOAN, "original_amount": borrowed, "origination": "2025-01"})
            data["people"][0]["residency"] = [{"country": "CA", "province": "ON"}]
            found = [f.code for f in validate_spec(data) if "down_payment" in f.path]
            with self.subTest(borrowed=borrowed):
                self.assertEqual(found, codes)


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
