# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The first home of a household spec is the main one, whose mortgage interest the U.S. return always counts (IRC
§163(h)(4)(A)). The order of the homes is the spec's, then that of the purchases and inheritances, and saving a household
(``spec_from_model``) keeps it. A home bought within a year of the sale of the main one takes its place. The loans cost 6%, and their interest is more the larger they are."""

import unittest
import warnings

from ..countries.us.person_rules import qualified_residence_interest
from ..spec import build_model, canonical, spec_from_model
from ..spec.schema import HouseholdSpec
from .test_home_costs_of_a_decedent import interest

COSTS = {"property_tax_pct": 0, "insurance_pct": 0, "maintenance_annual": 0, "improvement_annual": 0, "hoa_monthly": 0}


def _home(name, amount=0):
    home = {"kind": "home", "id": name, "name": name, "purchase_price": 400_000, "expenses": COSTS}
    if amount:
        home["mortgage"] = {"original_amount": amount, "rate_pct": 6, "term_years": 30, "origination": "2024-12"}
    return home


def _person(pid, *homes):
    return {
        "id": pid,
        "name": pid,
        "age": 50,
        "birth": "1976-01",
        "retirement_age": 65,
        "residency": [{"state": "TX"}],
        "spending": {"amount_annual": 0},
        "accounts": [{"kind": "bank", "id": f"{pid}_bank", "balance": 3_000_000, "interest_pct": 0}],
        "housing": list(homes),
    }


def _buy(person, name, month):
    home = _home(name)
    return {"action": "buy_home", "person": person, "home": home, "down_payment": 400_000, "closing_cost_pct": 0} | {
        "at": {"year": 2026, "month": month}
    }


def _sell(person, name, year, month):
    return {"action": "sell_home", "person": person, "home": name, "at": {"year": year, "month": month}}


def _household(*people, events=(), married=True):
    couple = [{"spouses": [p["id"] for p in people]}] if len(people) == 2 and married else []
    return {
        "meta": {"name": "Synthetic", "start_year": 2026, "end_year": 2028},
        "people": list(people),
        "relationships": {"marriages": couple},
        "events": list(events),
    }


class TestTheOrderOfTheHomes(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore")
        self.addCleanup(warnings.resetwarnings)

    def deducted(self, data, year=2026):
        """The mortgage interest deducted in ``year``, by who files."""
        self.model = build_model(data if isinstance(data, HouseholdSpec) else HouseholdSpec.model_validate(data))
        found = self.model.run().tax_returns.values()
        return {
            "+".join(r.member_names): round(r.itemized_components["mortgage_interest"], 2)
            for r in found
            if r.year == year
        }

    def check(self, data, order, later):
        """``order`` is each person's homes at the end of 2026. The interest of 2028 is ``later``, in the run and in one
        from the household saved then."""
        self.assertEqual(self.deducted(data, 2028), later)
        model = build_model(HouseholdSpec.model_validate(data))
        model.step_year()
        saved = spec_from_model(model)
        self.assertEqual({p.id: [h.id for h in p.housing] for p in saved.people}, order)
        self.assertEqual(
            self.deducted(HouseholdSpec.model_validate(saved.model_dump(mode="json", by_alias=True)), 2028), later
        )

    def year(self, *amounts):
        """The interest of 2028 on loans of ``amounts`` from December 2024."""
        return round(sum(interest(37, 48, amount) for amount in amounts), 2)

    def test_as_written(self):
        # The names sort the other way.
        homes = [_home("c", 100_000), _home("b", 200_000), _home("a", 300_000)]
        self.check(_household(_person("Kim", *homes)), {"Kim": ["c", "b", "a"]}, {"Kim": self.year(100_000, 300_000)})
        homes = [_home("c"), *homes[1:]]
        self.check(_household(_person("Kim", *homes)), {"Kim": ["c", "b", "a"]}, {"Kim": self.year(300_000)})

    def test_homes_before_rentals(self):
        flat = {"kind": "rental", "id": "flat", "name": "Flat", "rent_monthly": 1}
        spec = canonical(HouseholdSpec.model_validate(_household(_person("Kim", flat, _home("b"), _home("a")))))
        self.assertEqual([h.id for h in spec.people[0].housing], ["b", "a", "flat"])

    def test_a_home_bought_comes_last(self):
        data = _household(_person("Kim", _home("z", 100_000), _home("y", 200_000)), events=[_buy("Kim", "a", 6)])
        self.check(data, {"Kim": ["z", "y", "a"]}, {"Kim": self.year(100_000, 200_000)})

    def test_after_the_main_home_is_sold(self):
        homes = [_home("z"), _home("y", 100_000), _home("x", 200_000), _home("w", 300_000)]
        sale = {"action": "sell_home", "person": "Kim", "home": "z", "at": {"year": 2026, "month": 6}}
        data = _household(_person("Kim", *homes), events=[sale])
        self.check(data, {"Kim": ["y", "x", "w"]}, {"Kim": self.year(100_000, 300_000)})

    def test_of_a_couple(self):
        # The first spouse of the marriage, not of ``people``.
        kim, lee = _person("Kim", _home("z")), _person("Lee", _home("b", 200_000), _home("a", 300_000))
        data = _household(kim, lee)
        data["people"].reverse()
        self.check(data, {"Kim": ["z"], "Lee": ["b", "a"]}, {"Kim+Lee": self.year(300_000)})
        data["relationships"]["marriages"] = [{"spouses": ["Lee", "Kim"]}]
        self.check(data, {"Lee": ["b", "a"], "Kim": ["z"]}, {"Lee+Kim": self.year(200_000, 300_000)})

    def test_a_home_bought_joins_those_of_its_buyer(self):
        # Kim, the first spouse, has a home from June on: it is the couple's first, as it is in the saved household.
        lee = _person("Lee", _home("b", 200_000), _home("a", 300_000))
        data = _household(_person("Kim"), lee, events=[_buy("Kim", "z", 6)])
        self.check(data, {"Kim": ["z"], "Lee": ["b", "a"]}, {"Kim+Lee": self.year(300_000)})

    def test_a_home_that_replaces_the_main_one(self):
        # The new home has no loan, so the interest of one other counts: two when the first home left is the main one.
        homes = [_home("z"), _home("y", 200_000), _home("x", 300_000)]
        for bought in (3, 6, 9):
            with self.subTest(bought=bought):
                events = [_buy("Kim", "new", bought), _sell("Kim", "z", 2026, 6)]
                data = _household(_person("Kim", *homes), events=events)
                self.check(data, {"Kim": ["new", "y", "x"]}, {"Kim": self.year(300_000)})

    def test_the_year_of_a_move(self):
        # Both homes from March to August: the new one is the main one, so the loan on the old is the other that counts.
        homes = [_home("z", 300_000), _home("y", 200_000)]
        data = _household(_person("Kim", *homes), events=[_buy("Kim", "new", 3), _sell("Kim", "z", 2026, 9)])
        self.assertEqual(
            self.deducted(data)["Kim"],
            round(interest(13, 20, 300_000) + interest(13, 14, 200_000) + interest(21, 24, 200_000), 2),
        )
        # Between the two, from March to August, y is the main home: x is the other one.
        homes = [_home("z", 300_000), _home("y"), _home("x", 200_000), _home("w", 250_000)]
        data = _household(_person("Kim", *homes), events=[_buy("Kim", "new", 9), _sell("Kim", "z", 2026, 3)])
        self.assertEqual(self.deducted(data)["Kim"], round(interest(13, 14, 300_000) + interest(13, 24, 250_000), 2))

    def test_the_first_of_several(self):
        homes = [_home("z"), _home("y", 200_000)]
        for months in ((2, 4), (8, 9), (4, 8)):  # both before the sale, both after it, and one of each
            events = [_buy("Kim", "b", months[0]), _buy("Kim", "a", months[1]), _sell("Kim", "z", 2026, 6)]
            with self.subTest(months=months):
                data = _household(_person("Kim", *homes), events=events)
                self.check(data, {"Kim": ["b", "y", "a"]}, {"Kim": self.year(200_000)})

    def test_a_second_sale_before_the_new_home(self):
        homes = [_home("z"), _home("y"), _home("x", 200_000), _home("w", 300_000)]
        sales = [_sell("Kim", "z", 2026, 3), _sell("Kim", "y", 2026, 6)]
        data = _household(_person("Kim", *homes), events=[*sales, _buy("Kim", "new", 9)])
        self.check(data, {"Kim": ["new", "x", "w"]}, {"Kim": self.year(300_000)})

    def test_another_home_sold(self):
        # y was not the main home, so nothing takes its place.
        homes = [_home("z", 200_000), _home("y"), _home("x", 300_000)]
        data = _household(_person("Kim", *homes), events=[_sell("Kim", "y", 2026, 3), _buy("Kim", "new", 6)])
        self.check(data, {"Kim": ["z", "x", "new"]}, {"Kim": self.year(200_000, 300_000)})

    def test_a_couple_replaces_the_main_home(self):
        kim, lee = _person("Kim", _home("z")), _person("Lee", _home("b", 200_000), _home("a", 300_000))
        sale = _sell("Kim", "z", 2026, 6)
        one = {"Kim+Lee": self.year(300_000)}
        for month in (3, 9):
            with self.subTest(month=month):
                data = _household(kim, lee, events=[sale, _buy("Kim", "new", month)])
                self.check(data, {"Kim": ["new"], "Lee": ["b", "a"]}, one)
                data = _household(kim, lee, events=[sale, _buy("Lee", "new", month)])
                self.check(data, {"Kim": [], "Lee": ["new", "b", "a"]}, one)
                # The first spouse has another home, which comes before every home of the second.
                kims = _person("Kim", _home("z"), _home("y", 100_000))
                data = _household(kims, lee, events=[sale, _buy("Lee", "new", month)])
                self.check(data, {"Kim": ["y"], "Lee": ["b", "a", "new"]}, {"Kim+Lee": self.year(100_000, 300_000)})

    def test_a_surviving_spouse_replaces_the_main_home(self):
        # Kim sold the couple's main home, and Lee buys the next one.
        kim, lee = _person("Kim", _home("z")), _person("Lee", _home("b", 200_000), _home("a", 300_000))
        death = {"action": "die", "person": "Kim", "at": {"year": 2026, "month": 6}}
        data = _household(kim, lee, events=[_sell("Kim", "z", 2026, 3), death, _buy("Lee", "new", 9)])
        self.check(data, {"Lee": ["new", "b", "a"]}, {"Lee": self.year(300_000)})

    def test_an_inherited_home_replaces_nothing(self):
        kim, lee = _person("Kim", _home("z")), _person("Lee", _home("c"), _home("b", 200_000), _home("a", 300_000))
        death = {"action": "die", "person": "Kim", "at": {"year": 2026, "month": 3}}
        data = _household(kim, lee, events=[death, _sell("Lee", "c", 2026, 6)], married=False)
        self.check(data, {"Lee": ["b", "a", "z"]}, {"Lee": self.year(200_000, 300_000)})

    def test_a_widows_and_a_widowers(self):
        kim, lee = _person("Kim", _home("z")), _person("Lee", _home("b", 200_000), _home("a", 300_000))
        for who, left in (("Kim", "Lee"), ("Lee", "Kim")):
            with self.subTest(dies=who):
                death = {"action": "die", "person": who, "at": {"year": 2026, "month": 6}}
                data = _household(kim, lee, events=[death])
                self.check(data, {left: ["z", "b", "a"]}, {left: self.year(300_000)})
                self.assertEqual(
                    list(self.deducted(data).values()), [round(interest(13, 24, 300_000), 2)]
                )  # the year of the death

    def test_an_heirs_own_come_first(self):
        kim, lee = _person("Kim", _home("z")), _person("Lee", _home("b", 200_000), _home("a", 300_000))
        death = {"action": "die", "person": "Kim", "at": {"year": 2026, "month": 6}}
        data = _household(kim, lee, events=[death], married=False)
        self.check(data, {"Lee": ["b", "a", "z"]}, {"Lee": self.year(200_000, 300_000)})

    def test_asked_during_the_year(self):
        homes = [_home("c"), _home("b", 200_000), _home("a", 300_000)]
        model = build_model(HouseholdSpec.model_validate(_household(_person("Kim", *homes))))
        for _ in range(6):
            model.step()
        (kim,) = model.household.people.values()
        self.assertAlmostEqual(qualified_residence_interest(kim), interest(13, 18, 300_000), places=2)


if __name__ == "__main__":
    unittest.main()
