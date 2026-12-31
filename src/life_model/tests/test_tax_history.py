# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a person's returns from before the run leave for the run (``people[].tax_history``): one field of the person, to which each
country's pack adds its own block (:mod:`~life_model.tests.test_tax_history_blocks`), and the Canadian election that names who is paid the child benefits."""

import copy
import unittest

import yaml
from pydantic import ValidationError

from ..api import build
from ..countries import get_country
from ..spec import HouseholdSpec, dumps, fragments, loads, spec_from_model, validate_spec
from ..spec import schema as s
from .test_ca_benefits import kit, parent, returns, with_robin
from .test_ca_who_is_paid_child_benefits import paid_to


class TestTheNeutralModel(unittest.TestCase):
    def test_every_field_is_a_packs(self):
        """The neutral schema names the field; what it holds is each pack's own model."""
        blocks = {
            fragment.block_field: fragment.item_blocks["TaxHistory"]
            for fragment in fragments.fragments()
            if "TaxHistory" in fragment.item_blocks
        }
        self.assertEqual(set(s.TaxHistory.model_fields), set(blocks))
        self.assertEqual(set(blocks), {"us", "canada"})
        for fragment in fragments.fragments():
            if "TaxHistory" in fragment.item_blocks:
                pack = f"life_model.countries.{get_country(fragment.country).code.lower()}."
                self.assertTrue(fragment.item_blocks["TaxHistory"].__module__.startswith(pack))

    def test_the_household_has_no_country_block(self):
        self.assertNotIn("canada", HouseholdSpec.model_fields)
        self.assertNotIn("us", HouseholdSpec.model_fields)


def family(**named) -> dict:
    """Pat and Robin, a father and a mother in Ontario with a child, and their returns of 2024 and 2025."""
    spec = parent(kit(2020), end=2029, canada=returns(y2024=20000, y2025=20000))
    return with_robin(spec, canada=returns(y2024=20000, y2025=20000)) | (
        {"tax_elections": [{"election": "child_benefit_recipient", "person": "pat", **named}]} if named else {}
    )


#: A Canadian history with every field.
HISTORY = {
    "returns": [{"year": 2025, "net_income": 30000, "rent_annual": 12000}],
    "designated_years": [2019, 2020],
    "last_lived_in_own_home": 2020,
}


class TestTheCanadianPart(unittest.TestCase):
    def spec(self, **history) -> dict:
        spec = parent()
        spec["people"][0]["tax_history"] = {"canada": HISTORY | history}
        return spec

    def test_it_reaches_the_profile_and_is_written_back(self):
        model = build(yaml.safe_dump(self.spec()), seed=1)
        profile = model.household.people["pat"].profile("CA")
        self.assertEqual((profile.net_income(2025), profile.housing_paid(2025).rent), (30000, 12000))
        self.assertEqual(profile.designated_before, frozenset({2019, 2020}))
        self.assertEqual(profile.last_lived_in_own_home, 2020)
        saved = yaml.safe_load(dumps(spec_from_model(model)))
        self.assertEqual(saved["people"][0]["tax_history"], {"canada": HISTORY})
        self.assertNotIn("canada", saved)

    def test_a_couples_rent_is_written_on_one_of_them(self):
        spec = family()
        spec["people"][0]["housing"] = [{"kind": "rental", "name": "Flat", "rent_monthly": 1000, "rent_growth_pct": 0}]
        model = build(yaml.safe_dump(spec), seed=1)
        for _ in range(12):
            model.step()
        written = [
            [(one.year, one.rent_annual) for one in person.tax_history.canada.returns]
            for person in spec_from_model(model).people
        ]
        self.assertEqual(written, [[(2025, 0), (2026, 12000)], [(2025, 0), (2026, 0)]])

    def test_the_paths_of_the_findings(self):
        history = "people[0].tax_history.canada"
        year = {"net_income": 0}
        for given, path, code in (
            ({"returns": [{"year": 2020, **year}]}, f"{history}.returns[0].year", "earlier_return_year"),
            ({"returns": [{"year": 2025, **year}] * 2}, f"{history}.returns[1].year", "earlier_return_year"),
            ({"designated_years": [2020, 2027]}, f"{history}.designated_years", "designated_year"),
            ({"last_lived_in_own_home": 2027}, f"{history}.last_lived_in_own_home", "last_lived_in_own_home_year"),
        ):
            with self.subTest(given=given):
                found = validate_spec(loads(yaml.safe_dump(self.spec(**given))))
                self.assertEqual([(f.path, f.code) for f in found if f.level == "error"], [(path, code)])

    def test_the_returns_that_are_not_given(self):
        spec = family()
        del spec["people"][1]["tax_history"]
        (found,) = (f for f in validate_spec(loads(yaml.safe_dump(spec))) if f.code == "earlier_returns_not_given")
        self.assertEqual(found.path, "people[1].tax_history.canada.returns")
        self.assertIn("Robin's for 2024 and 2025", found.message)

    def test_a_person_outside_canada(self):
        for name, where in (
            ("returns", "returns[0]"),
            ("designated_years", "designated_years"),
            ("last_lived_in_own_home", "last_lived_in_own_home"),
        ):
            with self.subTest(name=name):
                spec = parent()
                del spec["meta"]["default_country"]
                block = {name: HISTORY[name]}
                spec["people"][0] |= {
                    "residency": [{"country": "US", "state": "NY"}],
                    "tax_history": {"canada": block},
                }
                found = [f.path for f in validate_spec(spec) if f.code == "country_data_incomplete"]
                self.assertEqual(found, [f"people[0].tax_history.canada.{where}"])

    def test_an_earlier_spelling_says_to_migrate(self):
        spec = parent()
        spec["canada"] = {"last_lived_in_own_home": [{"person": "pat", "year": 2020}]}
        with self.assertRaisesRegex(ValidationError, r"people\[0\]\.tax_history\.canada.*life-model migrate"):
            HouseholdSpec.model_validate(spec)


class TestWhoIsPaidTheChildBenefits(unittest.TestCase):
    def payees(self, spec: dict) -> dict:
        """``{(year, month): who was paid the Canada Child Benefit}``, by id."""
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        ids = {person.unique_id: key for key, person in model.household.people.items()}
        model.run()
        entries = [entry for entry in model.ledger.entries if entry.source == "CA: ccb"]
        self.assertTrue(entries)
        self.assertLessEqual(paid_to(model, ids)["ccb"], set(ids.values()))
        return {(entry.year, entry.month): ids[entry.agent_id] for entry in entries}

    def test_the_mother_unless_the_father_elects(self):
        self.assertEqual(set(self.payees(family()).values()), {"robin"})
        named = family()
        named["tax_elections"] = [{"election": "child_benefit_recipient", "person": "pat"}]
        self.assertEqual(set(self.payees(named).values()), {"pat"})

    def test_the_years_are_those_of_the_returns(self):
        """The returns for 2026 set the payments from July 2027 to June 2028."""
        for years, first, last in (
            ({"from": 2026, "until": 2026}, (2027, 7), (2028, 6)),
            ({"until": 2026}, (2026, 1), (2028, 6)),
            ({"from": 2027}, (2028, 7), (2029, 12)),
        ):
            with self.subTest(years=years):
                pats = sorted(when for when, who in self.payees(family(**years)).items() if who == "pat")
                self.assertEqual((pats[0], pats[-1]), (first, last))

    def test_only_one_of_a_couple(self):
        spec = family()
        both = [{"election": "child_benefit_recipient", "person": one} for one in ("pat", "robin")]
        for made, expected in (
            (both, [("tax_elections[1].person", "child_benefit_recipient")]),
            ([{**both[0], "until": 2026}, {**both[1], "from": 2027}], []),
        ):
            with self.subTest(made=made):
                found = validate_spec(loads(yaml.safe_dump(copy.deepcopy(spec) | {"tax_elections": made})))
                self.assertEqual([(f.path, f.code) for f in found if f.level == "error"], expected)


if __name__ == "__main__":
    unittest.main()
