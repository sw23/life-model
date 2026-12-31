# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How much of the bank cash goes into a home is a percent, like every rate of the spec: ``cash_funding.cash_pct`` of a
``buy_home`` event and ``cash_pct`` of a ``prepay_mortgage`` event."""

import unittest

from pydantic import ValidationError

from ..model import EventKind
from ..spec import build_household, dumps, loads, validate_spec
from ..spec.migrate import migrate_data
from .spec_helpers import fixture_config, minimal, spec_of
from .test_mortgage_prepayment import prepayment_inputs


def _purchase(**funding) -> dict:
    """180,000 in the bank and nothing owed in tax: 20,000 of closing costs and a floor of 30,000 leave 130,000."""
    data = minimal(
        jobs=[], spending={"amount_annual": 0}, accounts=[{"kind": "bank", "balance": 180_000, "interest_pct": 0}]
    )
    terms = {"closing_costs": 20_000, "cash_floor": 30_000, "minimum_down_payment": 0, "mortgage_limit": 500_000}
    home = {"kind": "home", "id": "home", "purchase_price": 500_000, "expenses": {}}
    data["events"] = [
        {
            "action": "buy_home",
            "person": "alex",
            "at": {"year": 2026, "month": 1},
            "home": home,
            "cash_funding": {**terms, "term_years": 30, "rate_pct": 0, **funding},
        }
    ]
    return data


def _put_down(**funding) -> float:
    built = build_household(spec_of(_purchase(**funding)), config=fixture_config(), collect="month")
    built.model.step()
    return built.items["home"].purchase.down_payment


class TestCashFunding(unittest.TestCase):
    def test_the_percent_of_the_cash_that_is_left(self):
        for percent, down in ((100, 130_000), (50, 65_000), (33.3, 43_290), (0, 0)):
            with self.subTest(percent=percent):
                self.assertEqual(_put_down(cash_pct=percent), down)

    def test_all_of_it_by_default(self):
        self.assertEqual(_put_down(), 130_000)

    def test_an_amount_on_top(self):
        self.assertEqual(_put_down(cash_pct=50, extra_down_payment=5_000), 70_000)

    def test_the_minimum_is_put_down_in_any_case(self):
        self.assertEqual(_put_down(cash_pct=10, minimum_down_payment=100_000), 100_000)


class TestPrepayment(unittest.TestCase):
    def test_the_percent_of_the_surplus(self):
        # 9,500 after the bills less the floor of 3,000.
        for percent, paid in ((100, 6_500), (50, 3_250), (12.5, 812.5)):
            with self.subTest(percent=percent):
                built = build_household(spec_of(prepayment_inputs(cash_pct=percent)), config=fixture_config())
                built.model.step()
                (payment,) = built.model.event_log.of_kind(EventKind.MORTGAGE_PREPAYMENT)
                self.assertEqual((payment.amount, payment.details["cash_fraction"]), (paid, percent / 100))


class TestTheSpec(unittest.TestCase):
    def test_the_limits(self):
        for percent in (-1, 100.5):
            for data in (_purchase(cash_pct=percent), prepayment_inputs(cash_pct=percent)):
                with self.subTest(percent=percent), self.assertRaises(ValidationError):
                    spec_of(data)

    def test_a_fraction_is_flagged(self):
        """1 is one percent, and all of the cash to somebody who thinks of a fraction."""
        for share, meant in ((0.5, "50"), (1, "100"), (1.5, None), (0, None)):
            for data, path in (
                (_purchase(cash_pct=share), "events[0].cash_funding.cash_pct"),
                (prepayment_inputs(cash_pct=share), "events[1].cash_pct"),
            ):
                with self.subTest(path=path, share=share):
                    found = [one.fix for one in validate_spec(spec_of(data)) if one.path == path]
                    self.assertEqual(found, [] if meant is None else [f"did you mean {meant}?"])

    def test_a_share_under_its_earlier_name_is_converted(self):
        data = _purchase(down_payment_fraction=1)
        data["events"].append({"action": "prepay_mortgage", "home": "home", "cash_fraction": 1})
        buys, pays = migrate_data(data)[0]["events"]
        self.assertEqual((buys["cash_funding"]["cash_pct"], pays["cash_pct"]), (100, 100))
        self.assertEqual(
            [one for one in validate_spec(spec_of(_purchase(cash_pct=100))) if one.code == "fraction_percent"], []
        )

    def test_it_round_trips(self):
        for data in (_purchase(cash_pct=50), prepayment_inputs(cash_pct=50)):
            self.assertEqual(loads(dumps(spec_of(data))), spec_of(data))


if __name__ == "__main__":
    unittest.main()
