# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A field of a neutral model that only some countries' rules read is said to be unused, or refused, where none of them is concerned
(``SpecFragment.fields``, :mod:`life_model.spec.country_fields`)."""

import unittest
import warnings

from ..spec import HouseholdSpec, build_model, fragments, spec_from_model
from ..spec.docs import render_markdown
from ..spec.fragments import CountryField
from ..spec.validate import validate_spec
from .spec_helpers import minimal
from .stub_countries import stub_fx_config
from .test_spec_country_hooks import register_fragments, spec_with

HOME = {"kind": "home", "id": "flat", "purchase_price": 300000, "expenses": {}}


def buys(person: str, home: dict | None = None, **event) -> dict:
    """The event in which ``person`` buys :data:`HOME`, with the fields of ``home``."""
    at = {"year": 2026, "month": 6}
    return {"action": "buy_home", "person": person, "at": at, "home": {**HOME, **(home or {})}, **event}


def unused(data, config=None) -> dict[str, str]:
    """``{path: message}`` of the fields that are not used."""
    return {f.path: f.message for f in validate_spec(data, config=config) if f.code == "unused_field"}


class TestTheFactsOfAPurchase(unittest.TestCase):
    """``home.municipality`` and ``first_time_buyer`` are facts of a home in any country, which Canada's rules read."""

    def test_the_united_states_reads_neither(self):
        data = minimal(housing=[{**HOME, "id": "old", "municipality": "Boston"}])
        data["events"] = [buys("alex", {"municipality": "Boston"}, first_time_buyer=False)]
        found = unused(data)
        paths = ["people[0].housing[0].municipality", "events[0].home.municipality", "events[0].first_time_buyer"]
        self.assertEqual(list(found), paths)
        for path, message in found.items():
            name = path.rpartition(".")[2]
            self.assertEqual(
                message,
                f"{name} is not used: only the rules of Canada (CA) read it, and the home is in United States (US).",
            )
        self.assertEqual([f for f in validate_spec(data) if f.level == "error" and "canada" in f.message.lower()], [])

    def test_a_home_without_them_is_left_alone(self):
        self.assertEqual(unused(minimal(housing=[HOME]) | {"events": [buys("alex", {"id": "next"})]}), {})

    def test_a_home_in_canada(self):
        data = minimal(residency=[{"country": "CA", "province": "ON"}], housing=[{**HOME, "municipality": "Toronto"}])
        data["meta"]["default_country"] = "CA"
        data["events"] = [buys("alex", {"id": "next", "municipality": "Toronto"}, first_time_buyer=False)]
        self.assertEqual(unused(data), {})

    def test_the_home_decides_not_the_buyer(self):
        data = minimal()
        data["events"] = [buys("alex", {"country": "CA", "municipality": "Toronto"}, first_time_buyer=True)]
        self.assertEqual(unused(data), {})


class TestAHomeSoldBeforeTheRun(unittest.TestCase):
    """``people[].last_lived_in_own_home`` is a fact of the person, which Canada's tests of a first-time buyer read."""

    def test_nobody_reads_it_for_somebody_in_the_united_states(self):
        self.assertEqual(
            unused(minimal(last_lived_in_own_home=2020)),
            {
                "people[0].last_lived_in_own_home": "last_lived_in_own_home is not used: only the rules of Canada (CA) read "
                "it, and that country does not tax Alex."
            },
        )

    def test_whoever_lives_in_canada_at_some_time(self):
        for residency in (
            [{"country": "CA", "province": "ON"}],
            [{"state": "NY"}, {"from": "2028-01", "country": "CA"}],
        ):
            with self.subTest(residency=residency):
                self.assertEqual(unused(minimal(last_lived_in_own_home=2020, residency=residency)), {})

    def test_it_is_of_a_time_before_the_run_in_any_country(self):
        found = [f for f in validate_spec(minimal(last_lived_in_own_home=2027)) if f.level == "error"]
        self.assertEqual(
            [(f.path, f.code) for f in found], [("people[0].last_lived_in_own_home", "last_lived_in_own_home_year")]
        )

    def test_it_is_built_and_written_back(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(minimal(last_lived_in_own_home=2020)), seed=1)
            for _ in range(13):
                model.step()
            saved = spec_from_model(model)
        self.assertEqual(model.household.people["alex"].last_lived_in_own_home, 2020)
        self.assertEqual(saved.people[0].last_lived_in_own_home, 2020)


class TestAnyCountryCanReadThem(unittest.TestCase):
    """What Canada and the U.S. do is open to every pack: here Zedland's."""

    def found(self, spec, *codes: str) -> list[tuple[str, str]]:
        findings = validate_spec(spec, config=stub_fx_config())
        return [(f.path, f.message) for f in findings if f.code in codes]

    def test_a_fact_that_two_countries_read(self):
        spec = {"housing": [{**HOME, "municipality": "Zed City"}]}
        register_fragments(self, zz={"fields": ()})
        self.assertEqual(len(self.found(spec_with(spec), "unused_field")), 1)
        fragments.unregister_fragment("ZZ")
        self.addCleanup(lambda: fragments.register_fragment(fragments.SpecFragment("ZZ"), test_only=True))
        reads = (CountryField("people[].housing[].municipality", "item", own=False),)
        fragments.register_fragment(fragments.SpecFragment("ZZ", fields=reads), test_only=True)
        self.assertEqual(self.found(spec_with(spec), "unused_field"), [])
        ((_, message),) = self.found(minimal(housing=[{**HOME, "municipality": "Boston"}]), "unused_field")
        self.assertIn("only the rules of Canada (CA) and Zedland (ZZ) read it", message)
        fragments.unregister_fragment("ZZ")

    def test_a_term_of_its_own_law(self):
        path = "people[].debts[].in_deferment"
        fields = (
            CountryField("people[].accounts[].reserve", "resident", own=False),
            CountryField(path, "taxed", otherwise="The payments go on."),
            CountryField("people[].giving[].donation_type", "tied", ("property",)),
        )
        register_fragments(self, zz={"fields": fields})
        loan = {"kind": "student", "original_amount": 1000, "rate_pct": 5, "term_years": 5, "in_deferment": True}
        gift = {"kind": "donation", "charity": "Food Bank", "amount_annual": 10, "donation_type": "property"}
        bank = {"kind": "bank", "balance": 20000, "reserve": True}
        person = {"accounts": [{"kind": "bank", "balance": 20000}, bank], "debts": [loan], "giving": [gift]}
        found = dict(self.found(minimal(**person), "unused_field"))
        self.assertEqual(
            found,
            {
                "people[0].accounts[1].reserve": "reserve is not used: only the rules of Zedland (ZZ) read it, and Alex does "
                "not live there.",
                "people[0].debts[0].in_deferment": "in_deferment is not used: only the rules of Zedland (ZZ) read it, and "
                "that country does not tax Alex. The payments go on.",
                "people[0].giving[0].donation_type": "donation_type: property is not used: only the rules of Zedland (ZZ) "
                "read it, and that country does not tax Alex.",
            },
        )
        self.assertIn(path, fragments.fragment_for("ZZ").legacy_fields)
        self.assertNotIn("people[].giving[].donation_type", fragments.fragment_for("ZZ").legacy_fields)
        self.assertIn("`people[].giving[].donation_type: property`", render_markdown())
        at_home = spec_with({"debts": [loan], "giving": [gift]})
        self.assertEqual(self.found(at_home, "unused_field"), [])
        # Somebody with an account there is tied to it, and is not taxed there on the rest.
        person["accounts"].append({"kind": "zz_tfsa", "country": "ZZ", "balance": 1})
        self.assertNotIn("people[0].giving[0].donation_type", dict(self.found(minimal(**person), "unused_field")))

    def test_a_term_that_would_give_a_wrong_result(self):
        field = CountryField(
            "people[].giving[].donation_type", "taxed", ("other",), refused="zz_gift", fix="write donation_type: cash."
        )
        register_fragments(self, zz={"fields": (field,)})
        gift = {"kind": "donation", "charity": "Food Bank", "amount_annual": 10, "donation_type": "other"}
        (found,) = [f for f in validate_spec(minimal(giving=[gift])) if f.code == "zz_gift"]
        self.assertEqual((found.level, found.path), ("error", "people[0].giving[0].donation_type"))
        self.assertEqual(
            found.message,
            "donation_type: other is a term of the law of Zedland (ZZ), and that country does not tax Alex.",
        )
        self.assertEqual(found.fix, "write donation_type: cash.")

    def test_for_whom_is_checked(self):
        with self.assertRaisesRegex(ValueError, "read_for 'owner' is not one of"):
            CountryField("people[].jobs[].sstb", "owner")


if __name__ == "__main__":
    unittest.main()
