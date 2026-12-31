# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two spouses' ``contribution_plans`` that draw on one bank account: when it cannot fund both, those of the first of the
marriage's ``spouses`` are paid first, whichever of the two had a plan first."""

import unittest
import warnings

from ..spec import build_household, spec_from_model
from .spec_helpers import fixture_config, minimal, spec_of


def _couple(marriage: list[str], *, listed: int = 1, by_event: str | None = None, cash: float = 3000) -> dict:
    """Alex and Sam with a joint account of ``cash``, and a plan of 2,500 a month for each one's brokerage."""
    data = minimal()
    data["meta"]["end_year"] = 2027
    people, events = [], []
    for name in ("alex", "sam"):
        plan = {"account": f"{name}_taxable", "amount_annual": 30000}
        accounts = [{"kind": "brokerage", "id": f"{name}_taxable", "balance": 0, "growth_pct": 0}]
        if name == "alex":
            accounts.append({"kind": "bank", "id": "joint", "balance": cash, "interest_pct": 0, "joint": True})
        person = {
            **data["people"][0],
            "id": name,
            "name": name.title(),
            "jobs": [],
            "spending": {"amount_annual": 0, "growth_pct": 0},
            "accounts": accounts,
        }
        if name == by_event:
            events.append({"action": "change_contribution", "person": name, "at": "2026-01", **plan})
        else:
            person["contribution_plans"] = [plan]
        people.append(person)
    data |= {"people": people[::listed], "relationships": {"marriages": [{"spouses": marriage}]}, "events": events}
    return data


class TestThePlansOfTwoSpouses(unittest.TestCase):
    """An account that cannot fund both: the first of the marriage's ``spouses`` goes first."""

    def _built(self, data):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return build_household(spec_of(data), config=fixture_config(), seed=1)

    def _invested(self, built, months: int = 1) -> dict:
        for _ in range(months):
            built.model.step()
        return {name: round(built.items[f"{name}_taxable"].balance) for name in ("alex", "sam")}

    def test_the_first_spouse_goes_first(self):
        for first, second in (("alex", "sam"), ("sam", "alex")):
            for listed in (1, -1):
                for by_event in (None, "alex", "sam"):
                    with self.subTest(first=first, listed=listed, by_event=by_event):
                        built = self._built(_couple([first, second], listed=listed, by_event=by_event))
                        self.assertEqual(self._invested(built), {first: 2500, second: 500})

    def test_a_saved_household_keeps_the_order(self):
        for first, second in (("alex", "sam"), ("sam", "alex")):
            built = self._built(_couple([first, second], by_event=first, cash=8000))
            self.assertEqual(self._invested(built), {"alex": 2500, "sam": 2500})
            again = self._built(spec_from_model(built.model).model_dump(mode="json", by_alias=True, exclude_none=True))
            invested = self._invested(again)
            self.assertEqual(sum(invested.values()), 8000)
            self.assertGreater(invested[first], invested[second])


if __name__ == "__main__":
    unittest.main()
