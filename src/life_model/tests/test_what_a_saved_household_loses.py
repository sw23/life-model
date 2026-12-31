# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""docs/household-spec.md lists what a household saved during a run loses. Each case here loses what its item says: a field
that keeps it makes the case fail, and the item goes."""

import re
import unittest

from ..spec import HouseholdSpec, build_model, dumps, loads, spec_from_model
from ..spec.docs import render_markdown


def _household(*, end=2034, economy=None, **person) -> HouseholdSpec:
    person = {
        "id": "alex",
        "name": "Alex",
        "retirement_age": 62,
        "residency": [{"state": "TX"}],
        "spending": {"amount_annual": 0},
        "accounts": [{"kind": "bank", "balance": 900_000, "interest_pct": 0}],
        **person,
    }
    meta = {"name": "saved", "start_year": 2026, "end_year": end, "seed": 1}
    return HouseholdSpec.model_validate({"spec_version": 2, "meta": meta, "people": [person]})


def _both(spec: HouseholdSpec, months: int, prepare=None):
    """The model after ``months``, and one of the household saved then."""
    model = build_model(spec)
    for _ in range(months):
        model.step()
    if prepare is not None:
        prepare(model)
    return model, build_model(loads(dumps(spec_from_model(model))))


class TestTheList(unittest.TestCase):
    def says(self, *phrases):
        text = re.sub(r"\s+", " ", render_markdown())
        losses = text[text.index("**Saving a household during a run.**") :]
        for phrase in phrases:
            self.assertIn(phrase, losses)

    def test_the_months_the_earnings_test_took(self):
        """Alex claims at 63 and earns 60,000 until 66: benefits withheld are given back from full retirement age on."""
        self.says("the months in which the Social Security earnings test took the benefit", "still has to withhold")
        pension = {
            "program": "social_security",
            "claim_age": 63,
            "fra_from_birth_year": True,
            "earnings_history": dict.fromkeys(range(1985, 2026), 60_000),
        }
        job = {"company": "Co", "salary_annual": 60_000, "raise_pct": 0}
        spec = _household(age=63, birth="1963-01", retirement_age=66, jobs=[job], public_pensions=[pension])
        benefits = []
        for model in _both(spec, 36):
            benefits.append(model.run().model_frame.set_index("Year")["SS Income"])
        went_on, loaded = benefits
        self.assertGreater(loaded[2029], 1.5 * went_on[2029])
        self.assertLess(loaded[2034], 0.9 * went_on[2034])

    def test_the_year_of_a_conversion(self):
        self.says("the year of each Roth conversion")
        accounts = [
            {"kind": "bank", "balance": 100_000, "interest_pct": 0},
            {"kind": "traditional_ira", "balance": 60_000, "growth_pct": 0},
            {"kind": "roth_ira", "balance": 0, "growth_pct": 0},
        ]
        spec = _household(age=50, birth="1976-01", accounts=accounts, roth_conversion={"amount_annual": 60_000})
        penalties = []
        for model in _both(spec, 12):
            (alex,) = model.household.people.values()
            alex.roth_iras[0].withdraw(30_000)
            penalties.append(alex.income.penalties)
        self.assertEqual(penalties, [3_000, 0])

    def test_a_stay_in_long_term_care(self):
        self.says("a long-term care stay under way", "elimination period")
        spec = _household(age=70, birth="1956-01", healthcare={"long_term_care": True})

        def fall_ill(model):
            (alex,) = model.household.people.values()
            alex.long_term_care[0].start_episode("nursing_home", months=36)

        in_care = [
            person.long_term_care[0].in_care
            for model in _both(spec, 12, fall_ill)
            for person in model.household.people.values()
        ]
        self.assertEqual(in_care, [True, False])

    def test_the_growth_of_a_young_childs_costs(self):
        """At every later age, college included; those of a child of 6 or more go on as they were."""
        self.says("a child who is under 6 at the save, at every later age too, college included")
        for born, kept in ((2024, False), (2015, True)):
            child = {"id": "kit", "name": "Kit", "birth_year": born}
            spec = _household(age=40, birth="1986-01", children=[child], end=2042)
            costs = []
            for model in _both(spec, 24):
                (kit,) = (one for person in model.household.people.values() for one in person.children)
                economy, levels = model.economy, model.cost_levels(kit.person).children
                price = economy.cumulative_inflation(model.year)
                costs.append(
                    [
                        price * (levels.school_age_annual_cost if kit.cost_annual is None else kit.cost_annual),
                        price
                        * (levels.college_annual_cost if kit.college_cost_annual is None else kit.college_cost_annual),
                    ]
                )
            with self.subTest(born=born):
                for went_on, loaded in zip(*costs, strict=True):
                    self.assertAlmostEqual(loaded / went_on, 1 if kept else 1 / 1.03**2, places=4)


if __name__ == "__main__":
    unittest.main()
