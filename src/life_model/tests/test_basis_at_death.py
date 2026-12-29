# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The basis of a joint brokerage account at a death.

The figures are worked from the statute. 26 USC 1014(a)(1) gives property acquired from a decedent its value at the
death; (b)(9) with 2040(b) makes that half of what spouses own jointly, and (b)(6) both halves of community property.
"""

import copy
import unittest

from ..housing.home import Home, HomeExpenses
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_model
from .spec_helpers import fixture_config, spec_of

HOUSE = {"kind": "home", "id": "house", "purchase_price": 200_000, "current_value": 1_200_000, "purchase_year": 1990}
STOCKS = {
    "kind": "brokerage",
    "id": "stocks",
    "joint": True,
    "growth_pct": 0,
    "dividend_yield_pct": 0,
    "lots": [{"value": 1_000_000, "cost_basis": 200_000, "acquired_year": 2010}],
}


def _spec(state="NC", *, married=True, end_year=2031, house=None, stocks=None) -> dict:
    """Ann (who holds the house and the stocks) and Bob, both 70, with nothing growing."""
    people = [
        {
            "id": name.lower(),
            "name": name,
            "age": 70,
            "birth": "1956-01",
            "retirement_age": 50,
            "mortality": "immortal",
            "residency": [{"state": state}],
            "spending": {"amount_annual": 0},
            "healthcare": {"medicare": False},
            "accounts": [{"kind": "bank", "balance": 500_000, "interest_pct": 0}],
        }
        for name in ("Ann", "Bob")
    ]
    if house is not None:
        people[0]["housing"] = [{**HOUSE, "value_growth_pct": 0, "expenses": {}, **house}]
    if stocks is not None:
        people[0]["accounts"].append({**copy.deepcopy(STOCKS), **stocks})
    return {
        "spec_version": 2,
        "meta": {"name": "x", "start_year": 2026, "end_year": end_year},
        "economy": {"inflation_pct": 0, "equity_return_pct": 0, "cash_yield_pct": 0},
        "people": people,
        "relationships": {"marriages": [{"spouses": ["ann", "bob"]}]} if married else {},
    }


def _build(data):
    return build_model(spec_of(data), check=False)


class TestAJointAccountInACommunityPropertyState(unittest.TestCase):
    """A couple's shares, bought for $200,000 and worth $1,000,000 at the first death."""

    def _basis(self, state, who_dies="bob", **stocks):
        model = _build(_spec(state, stocks=stocks))
        model.household.people[who_dies].die()
        return model.household.items["stocks"].cost_basis

    def test_both_halves_move_in_a_community_property_state(self):
        for state in ("AZ", "CA", "TX", "WA"):
            for who in ("ann", "bob"):
                with self.subTest(state=state, dies=who):
                    self.assertEqual(self._basis(state, who), 1_000_000)

    def test_one_half_moves_elsewhere(self):
        # Tennessee and Florida let a couple choose community property (a trust); without the setting they have not.
        for state in ("NC", "TN", "FL", "DEFAULT"):
            with self.subTest(state=state):
                self.assertEqual(self._basis(state), 600_000)

    def test_the_setting_overrides_the_state(self):
        self.assertEqual(self._basis("TX", community_property=False), 600_000)
        self.assertEqual(self._basis("TN", community_property=True), 1_000_000)

    def test_both_halves_of_a_loss_go(self):
        lots = [{"value": 1_000_000, "cost_basis": 1_500_000, "acquired_year": 2010}]
        self.assertEqual(self._basis("TX", lots=lots), 1_000_000)
        self.assertEqual(self._basis("NC", lots=lots), 1_250_000)

    def test_an_account_in_one_name_is_its_owner_s_separate_property(self):
        self.assertEqual(self._basis("TX", "ann", joint=False), 1_000_000)
        self.assertEqual(self._basis("TX", "bob", joint=False), 200_000)

    def test_the_nine_states(self):
        model = LifeModel(start_year=2026, end_year=2027, config=fixture_config())
        rules = Home(
            Person(Family(model), "Ann", 70, 50, Spending(model, base_annual=0)),
            "House",
            1.0,
            expenses=HomeExpenses(model),
        ).property_rules
        nine = {"AZ", "CA", "ID", "LA", "NV", "NM", "TX", "WA", "WI"}
        for state in (*nine, "AK", "FL", "KY", "SD", "TN", "NY", "DEFAULT", None):
            self.assertEqual(rules.community_property(state), state in nine, state)


if __name__ == "__main__":
    unittest.main()
