# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The mortgage that a purchase with ``cash_funding`` takes out can be prepaid, renewed, refinanced and paid at maturity, like
one the home is entered with."""

import unittest
import warnings

from ..spec import build_household, validate_spec
from .spec_helpers import fixture_config, spec_of
from .test_cash_percents import _purchase

PREPAY = {"action": "prepay_mortgage", "at": {"year": 2026, "month": 2, "day": 28}, "home": "home"}
RENEW = {
    "action": "renew_mortgage",
    "at": {"year": 2026, "month": 3},
    "home": "home",
    "rate_pct": 6,
    "amortization_months": 240,
}
REFINANCE = {"action": "refinance", "at": "2026-03", "debt": "home", "rate_pct": 3, "term_years": 15}
MATURITY = {
    "action": "pay_mortgage_at_maturity",
    "at": {"year": 2026, "month": 3, "day": 15},
    "home": "home",
    "interest_due": 0,
}


def _household(event: dict, **funding) -> dict:
    """130,000 of 500,000 put down in January 2026 and 370,000 borrowed; 30,000 stays in the bank."""
    data = _purchase(**funding)
    data["events"].append({**event, "person": "alex"})
    return data


def _errors(data: dict) -> list[tuple[str, str]]:
    return [(f.path, f.message) for f in validate_spec(data, config=fixture_config()) if f.level == "error"]


class TestTheMortgageOfACashFundedPurchase(unittest.TestCase):
    def _run(self, event: dict, months: int):
        data = _household(event)
        self.assertEqual(_errors(data), [])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(spec_of(data), config=fixture_config(), collect="month")
            built.model.checks = "strict"
            for _ in range(months):
                built.model.step()
        return built.items["home"]

    def test_it_is_prepaid(self):
        """The payment of February leaves 28,972.22 of the 30,000 in the bank: all of it goes to principal."""
        mortgage = self._run(PREPAY, 2).mortgage
        self.assertAlmostEqual(mortgage.principal, 370_000 - 30_000, places=2)

    def test_it_is_renewed(self):
        mortgage = self._run(RENEW, 3).mortgage
        self.assertAlmostEqual(mortgage.yearly_interest_rate, 6)

    def test_it_is_refinanced(self):
        mortgage = self._run(REFINANCE, 3).mortgage
        self.assertAlmostEqual(mortgage.yearly_interest_rate, 3)

    def test_it_is_due_at_maturity(self):
        self.assertEqual(self._run(MATURITY, 3).mortgage.principal, 0)

    def test_a_purchase_that_borrows_nothing_has_no_mortgage(self):
        for funding in ({"mortgage_limit": 0}, {"minimum_down_payment": 500_000}):
            for event, field, act in (
                (PREPAY, "home", "prepay"),
                (RENEW, "home", "renew"),
                (REFINANCE, "debt", "refinance"),
                (MATURITY, "home", "pay off"),
            ):
                with self.subTest(funding=funding, act=act):
                    ((path, message),) = _errors(_household(event, **funding))
                    self.assertEqual(path, f"events[1].{field}")
                    self.assertRegex(message, f"has no mortgage to {act}")

    def test_an_event_before_the_purchase_is_refused(self):
        data = _household(PREPAY)
        data["events"][0]["at"] = {"year": 2026, "month": 5}
        self.assertEqual([path for path, _ in _errors(data)], ["events[1].home"])


if __name__ == "__main__":
    unittest.main()
