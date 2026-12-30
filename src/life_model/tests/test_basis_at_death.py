# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The basis of a home and of a joint brokerage account at a death, and the exclusion of a surviving spouse who sells.

The figures are worked from the statute. 26 USC 1014(a)(1) gives property acquired from a decedent its value at the
death; (b)(9) with 2040(b) makes that half of what spouses own jointly, and (b)(6) both halves of community property.
26 USC 121(b)(4) gives an unmarried surviving spouse $500,000 for two years after the death.

The house of the examples was bought for $200,000 and is worth $1,200,000; a sale costs 6% ($72,000).
"""

import copy
import unittest

from ..account.brokerage import BrokerageAccount, Lot
from ..countries.us.tax.federal import FilingStatus
from ..housing.home import Home, HomeExpenses, Mortgage
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..property_rules import is_community_property
from ..spec import build_model, dumps, spec_from_model, validate_spec
from ..spec.builder import canonical
from ..spec.validate import ERROR
from .spec_helpers import fixture_config, spec_of
from .stub_countries import register_stub_countries, stub_fx_config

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
    people: list[dict] = [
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


def _home_sale(who_dies, state="NC", *, death=(2026, 12), sale=(2030, 1), married=True, **house):
    """``(seller's name, basis at the sale, taxed gain)`` of the house, sold at ``sale`` after ``who_dies`` died."""
    model = _build(_spec(state, married=married, house=house))
    home, gone = model.household.items["house"], model.household.people[who_dies]
    taxed = []

    def sell():
        home.sell(6.0)
        taxed.append(sum(e.amount for e in home.person.income.entries if e.source == "home_sale"))

    LifeEvents(
        model,
        [
            LifeEvent(death[0], "death", gone.die, stage="post_step", month=death[1]),
            LifeEvent(sale[0], "sale", sell, stage="pre_step", month=sale[1]),
        ],
    )
    while not home.sold:
        model.step()
    return home.person.name, home.cost_basis, taxed[0]


class TestAHomeAtAnOwnersDeath(unittest.TestCase):
    def test_a_couple_s_home_moves_half_way_whoever_dies(self):
        # Basis (200,000 + 1,200,000) / 2 = 700,000. Gain 1,200,000 - 72,000 - 700,000 = 428,000, less 250,000.
        self.assertEqual(_home_sale("ann"), ("Bob", 700_000, 178_000))
        self.assertEqual(_home_sale("bob"), ("Ann", 700_000, 178_000))

    def test_in_a_community_property_state_all_of_it_moves(self):
        self.assertEqual(_home_sale("ann", "TX"), ("Bob", 1_200_000, 0))
        self.assertEqual(_home_sale("bob", "TX"), ("Ann", 1_200_000, 0))

    def test_a_home_of_one_spouse_moves_whole_at_their_death_and_not_at_the_others(self):
        for state in ("NC", "TX"):
            with self.subTest(state=state):
                self.assertEqual(_home_sale("ann", state, joint=False), ("Bob", 1_200_000, 0))
                # 1,200,000 - 72,000 - 200,000 = 928,000, less 250,000.
                self.assertEqual(_home_sale("bob", state, joint=False), ("Ann", 200_000, 678_000))

    def test_an_unmarried_owner_s_home_moves_whole(self):
        self.assertEqual(_home_sale("ann", married=False), ("Bob", 1_200_000, 0))
        self.assertEqual(_home_sale("bob", married=False), ("Ann", 200_000, 678_000))

    def test_the_setting_overrides_the_state(self):
        self.assertEqual(_home_sale("bob", "NC", community_property=True)[1], 1_200_000)
        self.assertEqual(_home_sale("bob", "TX", community_property=False)[1], 700_000)

    def test_a_value_below_the_basis_moves_it_down(self):
        lost = {"purchase_price": 1_400_000}
        self.assertEqual(_home_sale("ann", "NC", **lost)[1], 1_300_000)
        self.assertEqual(_home_sale("ann", "TX", **lost)[1], 1_200_000)

    def _couple(self, **home):
        model = LifeModel(start_year=2026, end_year=2030, config=fixture_config())
        family = Family(model)
        ann, bob = (Person(family, name, 70, 50, Spending(model, base_annual=0)) for name in ("Ann", "Bob"))
        ann.get_married(bob)
        kid = Person(family, "Kid", 40, 65, Spending(model, base_annual=0))
        house = Home(ann, "House", 200_000, current_value=1_200_000, expenses=HomeExpenses(model), **home)
        return ann, bob, kid, house

    def test_improvements_are_part_of_the_basis_that_moves(self):
        ann, _, _, home = self._couple()
        home.total_improvements = 100_000.0
        ann.die()
        # (200,000 + 100,000 + 1,200,000) / 2; what is improved later is added to it.
        self.assertEqual((home.cost_basis, home.total_improvements), (750_000, 0.0))

    def test_a_mortgage_does_not_change_the_basis(self):
        ann, _, _, home = self._couple(
            mortgage=Mortgage(original_amount=300_000, term_years=30, rate_pct=4.0, current_balance=250_000)
        )
        ann.die()
        self.assertEqual(home.cost_basis, 700_000)

    def test_the_second_death_moves_the_rest(self):
        ann, bob, kid, home = self._couple()
        ann.die()
        home.home_value = 1_300_000.0
        bob.die()
        self.assertIs(home.person, kid)
        self.assertEqual(home.cost_basis, 1_300_000)

    def test_a_home_already_sold_is_left_alone(self):
        ann, _, _, home = self._couple()
        home.sell(6.0)
        ann.die()
        self.assertEqual(home.cost_basis, 200_000)

    def test_the_event_list_says_that_the_basis_moved(self):
        ann, _, _, _ = self._couple()
        ann.die()
        messages = [e.message for e in ann.model.event_log.list if "cost basis" in e.message]
        self.assertEqual(messages, ["House's cost basis moved from $200,000 to $700,000 at Ann's death"])

    def test_an_heir_s_ownership_starts_at_the_death(self):
        ann, bob, kid, home = self._couple()
        ann.die()
        bob.die()
        self.assertEqual((home.purchase_period, home.joint), ((2026, 1), False))
        # 26 USC 121(a): two years of the heir's own ownership (121(d)(2) adds the deceased's only for a spouse).
        self.assertEqual(home.section_121_exclusion(), 0.0)
        for _ in range(24):
            kid.model.step()
        self.assertEqual(home.section_121_exclusion(), 250_000)


class TestTheSurvivingSpousesExclusion(unittest.TestCase):
    """26 USC 121(b)(4): $500,000 for a sale at most two years after the death."""

    def test_the_two_years(self):
        # Half stepped up, a gain of 428,000: nothing is taxed inside the two years, 178,000 after them.
        self.assertEqual(_home_sale("ann", sale=(2027, 6))[2], 0)
        self.assertEqual(_home_sale("ann", sale=(2028, 12))[2], 0)
        self.assertEqual(_home_sale("ann", sale=(2029, 1))[2], 178_000)
        # Ann's own house, Bob dies: 928,000 less 500,000.
        self.assertEqual(_home_sale("bob", sale=(2028, 12), joint=False)[2], 428_000)

    def test_the_couple_must_have_met_the_two_years_of_ownership_before_the_death(self):
        # Bought in January 2025, sold in November 2028: owned for two years at the sale. At a death in December 2026 it
        # had been owned for 23 months, at one in January 2027 for 24.
        late = {"purchase_year": 2025, "sale": (2028, 11), "joint": False}
        self.assertEqual(_home_sale("bob", death=(2026, 12), **late)[2], 678_000)
        self.assertEqual(_home_sale("bob", death=(2027, 1), **late)[2], 428_000)

    def test_not_for_another_heir(self):
        self.assertEqual(_home_sale("bob", married=False, sale=(2027, 6))[2], 678_000)

    def _widowed(self, year, month=None, *, sale=(2026, 6), purchase_year=1990):
        data = _spec(house={"purchase_year": purchase_year}, married=False)
        data["relationships"] = {"widowed": [{"person": "ann", "year": year, **({"month": month} if month else {})}]}
        model = _build(data)
        while (model.year, model.month) < sale:
            model.step()
        return model.household.items["house"].section_121_exclusion()

    def test_a_death_before_the_run(self):
        self.assertEqual(self._widowed(2024, 6), 500_000)
        self.assertEqual(self._widowed(2024, 5), 250_000)
        # Without a month the death counts as in January, so the larger amount is never given wrongly.
        self.assertEqual(self._widowed(2024), 250_000)
        self.assertEqual(self._widowed(2025), 500_000)
        self.assertEqual(self._widowed(2025, 12, purchase_year=2024), 250_000)

    def test_a_new_marriage_ends_it(self):
        data = _spec(house={"joint": False}, married=False)  # not half of it Bob's, with an exclusion of their own
        data["relationships"] = {"widowed": [{"person": "ann", "year": 2025, "month": 12}]}
        model = _build(data)
        ann, bob = (model.household.people[k] for k in ("ann", "bob"))
        ann.get_married(bob)
        self.assertEqual((ann.spouse_death_year, ann.spouse_death_month), (None, None))
        ann.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        self.assertEqual(model.household.items["house"].section_121_exclusion(), 250_000)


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


class TestWhichStateCounts(unittest.TestCase):
    """Property keeps the character it had where the couple lived when they acquired it (IRS Publication 555)."""

    def _moved(self, first, then, *, when="2027-01"):
        data = _spec(first, house={}, stocks={})
        for person in data["people"]:
            person["residency"].append({"from": when, "state": then})
        model = _build(data)
        while model.year < 2028:
            model.step()
        return model

    def _bases(self, model):
        model.household.people["bob"].die()
        return tuple(self._item(model, kind).cost_basis for kind in (Home, BrokerageAccount))

    @staticmethod
    def _item(model, kind):
        (found,) = model.agents_by_type[kind]
        return found

    def test_a_move_does_not_change_what_they_own(self):
        self.assertEqual(self._bases(self._moved("TX", "NC")), (1_200_000, 1_000_000))
        self.assertEqual(self._bases(self._moved("NC", "TX")), (700_000, 600_000))

    def test_a_home_bought_after_the_move_is_the_new_state_s(self):
        data = _spec("NC", stocks={})
        for person in data["people"]:
            person["residency"].append({"from": "2027-01", "state": "TX"})
        home = {"kind": "home", "id": "new", "purchase_price": 100_000, "expenses": {}}
        data["events"] = [
            {"action": "buy_home", "at": {"year": 2027}, "person": "ann", "home": home, "down_payment": 100_000}
        ]
        model = _build(data)
        while model.year < 2028:
            model.step()
        home, stocks = (self._item(model, kind) for kind in (Home, BrokerageAccount))
        self.assertEqual((is_community_property(home), is_community_property(stocks)), (True, False))

    def test_a_spec_taken_after_the_move_keeps_it(self):
        for first, then in (("TX", "NC"), ("NC", "TX")):
            with self.subTest(first=first):
                model = self._moved(first, then)
                again = build_model(spec_from_model(model), check=False)
                for kind in (Home, BrokerageAccount):
                    self.assertEqual(self._item(again, kind).community_property, first == "TX")
                self.assertEqual(self._bases(again), self._bases(model))

    def test_a_spec_taken_without_a_move_says_nothing(self):
        text = dumps(spec_from_model(self._moved("TX", "CA")))
        self.assertNotIn("community_property", text)


class TestAbroad(unittest.TestCase):
    def _couple(self, citizenships):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())
        family = Family(model)
        ann, bob = (
            Person(family, name, 70, 50, Spending(model, base_annual=0), country="ZZ", citizenships=citizenships)
            for name in ("Ann", "Bob")
        )
        ann.get_married(bob)
        home = Home(ann, "House", 200_000, current_value=1_200_000, expenses=HomeExpenses(model))
        stocks = BrokerageAccount(ann, lots=[Lot(1_000_000, 200_000)], joint_owner=bob)
        return ann, home, stocks

    def test_a_home_abroad_of_u_s_citizens_moves_half_way(self):
        ann, home, stocks = self._couple(["US", "ZZ"])
        self.assertFalse(is_community_property(home))
        ann.die()
        self.assertEqual((home.cost_basis, stocks.cost_basis), (700_000, 600_000))

    def test_people_the_u_s_does_not_tax_keep_their_own_country_s_rule(self):
        # ZZ has no death rule: the basis is carried over.
        ann, home, stocks = self._couple(["ZZ"])
        ann.die()
        self.assertEqual((home.cost_basis, stocks.cost_basis), (200_000, 200_000))


class TestTheSpecFields(unittest.TestCase):
    def _errors(self, data):
        found = validate_spec(data)
        return [(f.code, f.path) for f in found if f.level == ERROR]

    def test_they_round_trip(self):
        couple = _spec("TX", house={"joint": True, "community_property": False}, stocks={"community_property": False})
        widow = _spec("TX", house={"joint": False}, married=False)
        widow["relationships"] = {"widowed": [{"person": "ann", "year": 2025, "month": 7}]}
        for data in (couple, widow):
            del data["economy"]
            for person in data["people"]:
                del person["healthcare"]
            self.assertEqual(self._errors(data), [])
            self.assertEqual(dumps(spec_from_model(_build(data))), dumps(canonical(spec_of(data))))

    def test_community_property_needs_a_joint_account_or_home(self):
        data = _spec(stocks={"joint": False, "community_property": True})
        self.assertTrue(any("community_property" in f.message for f in validate_spec(data)))
        data = _spec(house={"joint": False, "community_property": True})
        self.assertTrue(any("community_property" in f.message for f in validate_spec(data)))

    def test_a_death_in_the_run_is_written_with_its_month(self):
        model = _build(_spec(house={}))
        while model.month < 5:
            model.step()
        model.household.people["bob"].die()
        while model.year < 2027:
            model.step()
        (widowed,) = spec_from_model(model).relationships.widowed
        self.assertEqual((widowed.person, widowed.year, widowed.month), ("ann", 2026, 5))


if __name__ == "__main__":
    unittest.main()
