# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Residence and citizenship timelines, with a stub country whose region field is
``district`` (``tests/stub_residence.py``)."""

import copy
import json
import unittest
import warnings
from unittest import mock

from .. import countries
from ..countries import RegionFieldError, UnknownCountryError, UnknownRegionError, UnsupportedCountryError
from ..countries.us.config import UnknownStateError
from ..currency import Currency
from ..jurisdiction import Citizenship, Jurisdiction
from ..model import LifeModel
from ..people.country_profile import CountryProfile
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_model, spec_from_model, validate_spec
from ..spec import schema as s
from ..spec.residence import residences
from .spec_helpers import minimal, spec_of
from .stub_currency_household import stub_config
from .stub_residence import register_stubland

US_CA = Jurisdiction("US", "CA")
ZZ_N = Jurisdiction("ZZ", "N")


def _person(model: LifeModel, name: str = "Alex", **kwargs) -> Person:
    return Person(Family(model), name, age=40, retirement_age=65, spending=Spending(model, 0), **kwargs)


def _real_country(code: str):
    """Treat ``code`` as a registered real country (not test-only) for the duration of a ``with``."""
    real = countries.is_test_only
    return mock.patch.object(countries, "is_test_only", side_effect=lambda c: c != code and real(c))


def _codes(findings, level=None) -> list[str]:
    return [f.code for f in findings if level is None or f.level == level]


def _couple(**overrides) -> dict:
    """Two married people (Alex, the head, and Sam), both in California unless overridden."""
    data = minimal(residency=[{"state": "CA"}])
    sam = copy.deepcopy(data["people"][0])
    sam.update(id="sam", name="Sam", jobs=[], accounts=[{"kind": "bank", "balance": 1000}])
    sam.pop("spending")
    data["people"].append(sam)
    data["relationships"] = {"marriages": [{"spouses": ["alex", "sam"]}]}
    for pid, fields in overrides.items():
        next(p for p in data["people"] if p["id"] == pid).update(fields)
    return data


class TestPersonResidence(unittest.TestCase):
    def setUp(self):
        register_stubland(self)
        self.model = LifeModel(start_year=2026, end_year=2032)

    def test_residence_across_a_move(self):
        person = _person(
            self.model, state="CA", residency=[("2027-04", ZZ_N), ("2029-01", "TX"), ("2030-07", Jurisdiction("ZZ"))]
        )
        self.assertEqual(person.residence, US_CA)
        self.assertEqual(person.residence_at(2027, 3), US_CA)
        self.assertEqual(person.residence_at(2027, 4), ZZ_N)
        self.assertEqual(person.state_at(2027, 3), "CA")
        self.assertIsNone(person.state_at(2027, 4))  # living outside the U.S.: no state
        self.assertEqual(person.jurisdictions_in_year(2027), [US_CA, ZZ_N])
        self.assertEqual(person.states_in_year(2027), ["CA"])  # U.S. regions only
        self.assertEqual(person.states_in_year(2028), [])
        self.assertEqual(person.states_in_year(2029), ["TX"])
        self.assertEqual(person.residence_countries(2027), ["US", "ZZ"])
        self.assertEqual(person.residence_countries(2030), ["US", "ZZ"])
        self.assertEqual(person.months_resident_in("ZZ", 2027), 9)
        self.assertEqual(person.months_resident_in("US", 2030), 6)
        self.assertEqual(
            person.residency,
            [("2026-01", "CA"), ("2027-04", ZZ_N), ("2029-01", "TX"), ("2030-07", Jurisdiction("ZZ"))],
        )

    def test_residence_years_counts_months_through_now(self):
        # The April entry moves Alex to Stubland, which runs the move's steps: the budget is converted,
        # so the model needs a USD/ZZD rate and ZZD series.
        from .stub_currency_household import stub_config

        config = stub_config()
        config.apply_scenario("zzd-economy", {"economy": {"currencies": {"ZZD": {}}}})
        self.model = LifeModel(start_year=2026, end_year=2032, config=config)
        person = _person(self.model, birth="1986-01", residency=[("2026-04", ZZ_N)])
        self.assertEqual(person.residence_years("US"), 1 / 12)
        for _ in range(11):  # through 2026-12
            self.model.step()
        self.assertEqual((self.model.year, self.model.month), (2026, 12))
        self.assertEqual(person.residence_years("US"), 3 / 12)
        self.assertEqual(person.residence_years("ZZ"), 9 / 12)
        self.assertEqual(person.residence_years("ZZ", from_age=40.5), 6 / 12)  # from 2026-07

    def test_state_ca_is_california_with_or_without_country_us(self):
        for kwargs in ({"state": "CA"}, {"state": "CA", "country": "US"}, {"jurisdiction": US_CA}):
            with self.subTest(**{k: str(v) for k, v in kwargs.items()}):
                person = _person(self.model, **kwargs)
                self.assertEqual(person.residence, US_CA)
                self.assertEqual(person.state, "CA")

    def test_other_country_takes_its_own_region(self):
        self.assertEqual(_person(self.model, country="ZZ").residence, Jurisdiction("ZZ"))
        self.assertEqual(_person(self.model, jurisdiction=ZZ_N).residence, ZZ_N)
        with self.assertRaisesRegex(RegionFieldError, "'district'"):
            _person(self.model, country="ZZ", state="N")
        with self.assertRaises(UnknownRegionError):
            _person(self.model, jurisdiction=Jurisdiction("ZZ", "Q"))
        with self.assertRaises(UnknownRegionError):
            _person(self.model, residency=[("2027-01", Jurisdiction("ZZ", "Q"))])
        with self.assertRaises(ValueError):
            _person(self.model, jurisdiction=ZZ_N, state="CA")
        with self.assertRaises(UnknownCountryError):
            _person(self.model, country="ZQ")

    def test_real_non_us_country_is_unsupported(self):
        with _real_country("ZZ"):
            with self.assertRaisesRegex(UnsupportedCountryError, "cannot be simulated"):
                _person(self.model, country="ZZ")
            with self.assertRaisesRegex(UnsupportedCountryError, "cannot be simulated"):
                _person(self.model, residency=[("2027-01", ZZ_N)])

    def test_moving_updates_only_the_timeline(self):
        person = _person(self.model, state="CA")
        self.model.step()
        person.move_to(ZZ_N)
        self.assertEqual(person.residence, ZZ_N)
        self.assertIsNone(person.state)
        self.model.step()
        person.state = "TX"  # a U.S. state, from abroad too
        self.assertEqual(person.residence, Jurisdiction("US", "TX"))
        self.assertEqual(person.residence_at(2026, 1), US_CA)


class TestCitizenshipAndProfiles(unittest.TestCase):
    def setUp(self):
        register_stubland(self)
        self.model = LifeModel(start_year=2026, end_year=2032)

    def test_citizenship_defaults_to_the_first_residence_country(self):
        self.assertEqual(_person(self.model, state="CA").citizenships, (Citizenship("US"),))
        abroad = _person(self.model, jurisdiction=ZZ_N, residency=[("2028-01", "CA")])
        self.assertEqual(abroad.citizenships, (Citizenship("ZZ"),))
        self.assertTrue(abroad.is_citizen("ZZ", 2026))
        self.assertFalse(abroad.is_citizen("US", 2030))

    def test_dated_citizenships(self):
        person = _person(
            self.model,
            citizenships=["ZZ", Citizenship("US", start="2030-06"), Citizenship("US", kind="permanent_resident")],
        )
        self.assertTrue(person.is_citizen("ZZ", 2026, 1))
        self.assertFalse(person.is_citizen("US", 2030, 5))
        self.assertTrue(person.is_citizen("US", 2030, 6))
        self.assertEqual([c.kind for c in person.citizenships_at(2027)], ["citizen", "permanent_resident"])
        with self.assertRaises(UnknownCountryError):
            _person(self.model, citizenships=["ZQ"])
        with self.assertRaises(ValueError):
            Citizenship("US", kind="resident")
        with self.assertRaises(ValueError):
            Citizenship("US", start="2030")

    def test_profile_is_created_on_connection_and_kept_after_a_move(self):
        person = _person(self.model, state="CA")
        self.assertEqual(list(person.profiles), ["US"])
        with self.assertRaises(KeyError):
            person.profile("ZZ")
        us = person.profile("US")
        self.assertIsInstance(us, CountryProfile)
        self.model.step()
        person.move_to(ZZ_N)
        stubland = person.profile("ZZ")
        self.assertEqual((stubland.country, stubland.person), ("ZZ", person))
        self.model.step()
        person.state = "CA"
        self.assertIs(person.profile("ZZ"), stubland)  # still there after leaving
        self.assertIs(person.profile("US"), us)
        self.assertEqual(list(person.profiles), ["US", "ZZ"])

    def test_timeline_and_citizenship_connect_at_construction(self):
        person = _person(self.model, residency=[("2029-01", ZZ_N)])
        self.assertEqual(list(person.profiles), ["US", "ZZ"])
        dual = _person(self.model, citizenships=["US", "ZZ"])
        self.assertEqual(list(dual.profiles), ["US", "ZZ"])


class TestMixedStateWarning(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def test_only_us_regions_are_compared(self):
        from ..countries.us.tax_unit import TaxUnit

        model = LifeModel(start_year=2026, end_year=2027)
        family = Family(model)
        a = Person(family, "A", age=40, retirement_age=65, spending=Spending(model, 0), state="CA")
        b = Person(family, "B", age=40, retirement_age=65, spending=Spending(model, 0), jurisdiction=ZZ_N)
        a.get_married(b)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            TaxUnit.build_units(family)
        self.assertEqual([w for w in caught if "different states" in str(w.message)], [])


class TestSpecResidence(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def build(self, data):
        return build_model(spec_of(data))

    def test_state_ca_stays_california(self):
        for place in ({"state": "CA"}, {"state": "CA", "country": "US"}):
            with self.subTest(**place):
                built = self.build(minimal(residency=[place]))
                person = built.household.people["alex"]
                self.assertEqual(person.residence, US_CA)
                self.assertEqual(person.citizenships, (Citizenship("US"),))
        # an entry with the country, and one without, are both U.S. states
        moves = [{"from": "2027-01", "state": "TX"}, {"from": "2028-01", "country": "US", "state": "CA"}]
        data = minimal(residency=[{"state": "CA"}, *moves])
        person = self.build(data).household.people["alex"]
        self.assertEqual(person.residence_at(2027, 6), Jurisdiction("US", "TX"))
        self.assertEqual(person.residence_at(2028, 1), US_CA)

    def test_us_specs_dump_no_new_keys(self):
        places = [{"state": "CA"}, {"from": "2027-01", "state": "TX"}]
        spec = spec_of(minimal(residency=places))
        for by_alias in (False, True):
            dumped = spec.model_dump(mode="json", by_alias=by_alias)
            self.assertEqual(dumped["people"][0]["residency"], places)
            self.assertNotIn("citizenship", dumped["people"][0])
        self.assertNotIn("residency", spec_of(minimal()).model_dump(mode="json")["people"][0])
        move = spec_of(
            {**minimal(), "events": [{"action": "move", "person": "alex", "at": {"year": 2027}, "state": "TX"}]}
        )
        self.assertNotIn("country", move.events[0].model_dump(mode="json"))
        self.assertNotIn("district", move.events[0].model_dump(mode="json"))

    def test_stub_country_residence_builds_and_round_trips(self):
        data = minimal(
            residency=[
                {"country": "ZZ", "district": "N"},
                {"from": "2027-04", "country": "ZZ", "district": "S"},
                {"from": "2028-01", "state": "TX"},
            ],
            citizenship=["ZZ", {"country": "US", "from": "2028-01"}],
        )
        spec = spec_of(data)
        self.assertEqual(spec_of(json.loads(json.dumps(spec.model_dump(mode="json")))), spec)
        self.assertIn("district", s.json_schema()["$defs"]["Residence"]["properties"])
        # The 2028-01 entry moves Alex to Texas, which converts the ZZD budget: it needs a USD/ZZD rate.
        built = self.build({**data, "economy": {"fx": {"pairs": {"USD/ZZD": {"rate": 4.0}}}}})
        person = built.household.people["alex"]
        self.assertEqual(person.residence, ZZ_N)
        self.assertEqual(person.residence_at(2027, 4), Jurisdiction("ZZ", "S"))
        self.assertEqual(person.residence_at(2028, 1), Jurisdiction("US", "TX"))
        self.assertEqual(person.citizenships, (Citizenship("ZZ"), Citizenship("US", start="2028-01")))
        extracted = spec_from_model(built).people[0]
        self.assertEqual(extracted.residency, spec.people[0].residency)
        self.assertEqual(extracted.citizenship, spec.people[0].citizenship)

    def test_region_field_error_names_the_right_field(self):
        cases = (
            (
                minimal(residency=[{"country": "ZZ", "state": "N"}]),
                "people[0].residency[0]",
                "Stubland (ZZ) uses 'district', not 'state'",
            ),
            (
                minimal(residency=[{"district": "N"}]),
                "people[0].residency[0]",
                "United States (US) uses 'state', not 'district'",
            ),
            (
                minimal(residency=[{"state": "CA"}, {"from": "2027-01", "country": "ZZ", "state": "N"}]),
                "people[0].residency[1]",
                "'district'",
            ),
            (
                {
                    **minimal(),
                    "events": [
                        {"action": "move", "person": "alex", "at": {"year": 2027}, "country": "ZZ", "state": "N"}
                    ],
                },
                "events[0]",
                "Stubland (ZZ) uses 'district', not 'state'",
            ),
        )
        for data, path, message in cases:
            with self.subTest(path=path, message=message):
                found = [f for f in validate_spec(data) if f.code == "wrong_region_field"]
                self.assertEqual([f.path for f in found], [path])
                self.assertIn(message, found[0].message)

    def test_unknown_region_and_country(self):
        found = validate_spec(minimal(residency=[{"country": "ZZ", "district": "Q"}]))
        self.assertIn("unknown_region", _codes(found))
        found = validate_spec(minimal(residency=[{"from": "2027-01", "country": "ZZ", "district": "Q"}]))
        self.assertEqual([f.path for f in found if f.code == "unknown_region"], ["people[0].residency[0]"])
        found = validate_spec(minimal(residency=[{"country": "ZQ"}]))
        self.assertEqual([f.path for f in found if f.code == "unknown_country"], ["people[0].residency[0].country"])
        found = validate_spec(minimal(citizenship=["zz"]))
        self.assertEqual([f.path for f in found if f.code == "unknown_country"], ["people[0].citizenship[0]"])
        # a U.S. state without a pack stays unknown_state, without a second error
        found = validate_spec(minimal(residency=[{"country": "US", "state": "ZZ"}]))
        self.assertEqual([c for c in _codes(found) if c.startswith("unknown")], ["unknown_state"])

    def test_real_non_us_country_is_rejected(self):
        data = minimal(residency=[{"country": "ZZ", "district": "N"}])
        with _real_country("ZZ"):
            found = [f for f in validate_spec(data) if f.code == "unsupported_country"]
            self.assertEqual([f.path for f in found], ["people[0].residency[0].country"])
            self.assertIn("cannot be simulated", found[0].message)
            with self.assertRaisesRegex(UnsupportedCountryError, "cannot be simulated"):
                build_model(spec_of(data), check=False)
            move = {
                **minimal(),
                "events": [{"action": "move", "person": "alex", "at": {"year": 2027}, "country": "ZZ"}],
            }
            with self.assertRaisesRegex(UnsupportedCountryError, "cannot be simulated"):
                build_model(spec_of(move), check=False)

    def test_citizenship_unspecified_warns_only_with_more_than_one_country(self):
        self.assertNotIn("citizenship_unspecified", _codes(validate_spec(minimal(residency=[{"state": "CA"}]))))
        data = minimal(residency=[{"state": "CA"}, {"from": "2027-01", "country": "ZZ", "district": "N"}])
        found = [f for f in validate_spec(data) if f.code == "citizenship_unspecified"]
        self.assertEqual([(f.level, f.path) for f in found], [("warning", "people[0].citizenship")])
        self.assertNotIn(
            "citizenship_unspecified",
            _codes(validate_spec({**data, "people": [{**data["people"][0], "citizenship": ["US"]}]})),
        )


class TestTheResidencyTimeline(unittest.TestCase):
    """``people[].residency``: one list says where a person lives, from the first month on."""

    def places(self, *residency, **meta):
        data = minimal(residency=list(residency))
        data["meta"].update(meta)
        spec = spec_of(data)
        return [
            (f"{p.month // 12}-{p.month % 12 + 1:02d}", p.regions.get("state"), p.path(0))
            for p in residences(spec.people[0], spec.meta)
        ]

    def test_without_an_entry_for_the_first_month_the_household_default_holds(self):
        self.assertEqual(self.places(), [("2026-01", None, "people[0]")])
        self.assertEqual(
            self.places({"from": "2027-07", "state": "NY"}),
            [("2026-01", None, "people[0]"), ("2027-07", "NY", "people[0].residency[0]")],
        )
        data = minimal(residency=[{"from": "2027-07", "state": "NY"}])
        data["meta"]["default_state"] = "CA"
        alex = build_model(spec_of(data)).household.people["alex"]
        self.assertEqual(alex.residency, [("2026-01", "CA"), ("2027-07", "NY")])

    def test_the_last_entry_to_start_by_the_first_month_is_the_first_residence(self):
        history = [{"from": "2019-05", "state": "TX"}, {"from": "2026-04", "state": "NY"}]
        self.assertEqual(
            self.places({"state": "CA"}, *history),
            [("2026-01", "TX", "people[0].residency[1]"), ("2026-04", "NY", "people[0].residency[2]")],
        )
        self.assertEqual(self.places(*history, start="2026-04"), [("2026-04", "NY", "people[0].residency[1]")])

    def test_the_run_reads_the_same_timeline(self):
        spec = spec_of(minimal(residency=[{"from": "2019-05", "state": "TX"}, {"from": "2027-04", "state": "NY"}]))
        alex = build_model(spec).household.people["alex"]
        self.assertEqual(alex.residency, [("2026-01", "TX"), ("2027-04", "NY")])
        written = [entry.model_dump() for entry in spec_from_model(alex.model).people[0].residency]
        self.assertEqual(written, [{"state": "TX"}, {"from": "2027-04", "state": "NY"}])

    def test_the_schema_refuses_an_unclear_timeline(self):
        cases = (
            ([{"state": "CA"}, {"state": "NY"}], r"residency\[1\] needs a 'from'"),
            ([{"from": "2028-01", "state": "CA"}, {"from": "2027-01", "state": "NY"}], "not after the one before it"),
            ([{"from": "2027-01", "state": "CA"}, {"from": "2027-01", "state": "NY"}], "not after the one before it"),
            ([{"from": "2027-01"}], "a residence needs a place: give one of country, state, province"),
        )
        for residency, message in cases:
            with self.subTest(residency=residency), self.assertRaisesRegex(ValueError, message):
                spec_of(minimal(residency=residency))


class TestResidenceFollowsTheDefaultCountry(unittest.TestCase):
    """A residence given without a country is in the default country; ``state`` keeps naming a U.S. state."""

    def setUp(self):
        register_stubland(self)

    def test_a_person_without_a_country_lives_in_the_models_default_country(self):
        model = LifeModel(start_year=2026, end_year=2027, default_country="ZZ")
        self.assertEqual(_person(model).residence, Jurisdiction("ZZ"))
        self.assertEqual(_person(model, state="CA").residence, US_CA)  # state is the U.S. region field
        self.assertEqual(_person(model, residency=[("2027-01", "TX")]).residence_at(2027, 1), Jurisdiction("US", "TX"))
        self.assertEqual(_person(LifeModel(start_year=2026, end_year=2027)).residence, Jurisdiction("US"))
        with countries.default_country_as("ZZ"):
            self.assertEqual(_person(LifeModel(start_year=2026, end_year=2027)).residence, Jurisdiction("ZZ"))

    def test_each_region_field_is_a_person_property(self):
        model = LifeModel(start_year=2026, end_year=2032)
        person = _person(model, jurisdiction=ZZ_N, residency=[("2027-01", "TX")])
        self.assertEqual((person.district, person.state), ("N", None))
        self.assertEqual((person.region_at("ZZ", 2026), person.region_at("US", 2026)), ("N", None))
        self.assertEqual(person.region_at("US", 2027), "TX")
        self.assertEqual(person.regions_in_year("ZZ", 2026), ["N"])
        self.assertEqual(person.regions_in_year("US", 2026), [])
        person.district = "S"  # moves within Stubland
        self.assertEqual(person.residence, Jurisdiction("ZZ", "S"))
        person.state = "CA"  # from abroad, to the one country whose region field is 'state'
        self.assertEqual((person.residence, person.state, person.district), (US_CA, "CA", None))
        self.assertEqual(person.state_at(2026), person.region_at("US", 2026))
        self.assertEqual(person.states_in_year(2027), person.regions_in_year("US", 2027))

    def test_a_region_field_that_is_another_person_attribute_refuses_the_country(self):
        for field in ("name", "residence"):  # an instance attribute, a class attribute
            clash = countries.Country(
                code="ZW", name="Westland", currency=Currency("ZWD", "W$", 2), region_field=field, regions={"A"}
            )
            with self.assertRaisesRegex(ValueError, f"region field '{field}' is already a Person attribute"):
                countries.register_country(clash, test_only=True)
            self.assertNotIn("ZW", [c.code for c in countries.known_countries()])

    def test_a_us_region_needs_the_us_packs_check(self):
        model = LifeModel(start_year=2026, end_year=2027)
        with self.assertRaises(UnknownStateError):
            _person(model, state="ZZ")
        with self.assertRaisesRegex(ValueError, "not an alias"):
            _person(model, jurisdiction=Jurisdiction("ZZ", "NORTH"))

    def default_zz(self, **person) -> dict:
        data = minimal(**person)
        data["meta"]["default_country"] = "ZZ"
        return data

    def test_spec_people_and_moves_without_a_country_follow_meta_default_country(self):
        data = self.default_zz(residency=[{"from": "2027-01", "district": "S"}, {"from": "2028-01", "state": "TX"}])
        data["events"] = [{"action": "move", "person": "alex", "at": {"year": 2029}, "district": "N"}]
        data["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/ZZD": {"rate": 4.0}}}}
        self.assertEqual(
            [f for f in validate_spec(data) if f.code in ("wrong_region_field", "unknown_country", "unknown_region")],
            [],
        )
        built = build_model(spec_of(data))
        person = built.household.people["alex"]
        self.assertEqual(built.default_country, "ZZ")
        self.assertEqual(person.residence_at(2026, 1), Jurisdiction("ZZ"))
        self.assertEqual(person.residence_at(2028, 1), Jurisdiction("US", "TX"))
        self.assertEqual(person.citizenships, (Citizenship("ZZ"),))
        extracted = spec_from_model(built).people[0]
        self.assertEqual(  # the first residence is the default country's, so only the moves are written
            [entry.model_dump() for entry in extracted.residency],
            [
                {"from": "2027-01", "district": "S"},
                {"from": "2028-01", "country": "US", "state": "TX"},
            ],
        )
        built.run()
        self.assertEqual(person.residence_at(2029, 1), ZZ_N)  # the move's district is the default country's

    def test_a_us_state_without_a_country_stays_in_the_us_whatever_the_default(self):
        data = self.default_zz(residency=[{"state": "CA"}])
        data["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/ZZD": {"rate": 4.0}}}}
        built = build_model(spec_of(data))
        self.assertEqual(built.household.people["alex"].residence, US_CA)
        extracted = spec_from_model(built).people[0]
        self.assertEqual([entry.model_dump() for entry in extracted.residency], [{"country": "US", "state": "CA"}])
        found = [
            f for f in validate_spec(self.default_zz(residency=[{"district": "N"}])) if f.code == "wrong_region_field"
        ]
        self.assertEqual(found, [])  # the default country's own field
        found = [f for f in validate_spec(minimal(residency=[{"district": "N"}])) if f.code == "wrong_region_field"]
        self.assertEqual(
            [f.path for f in found], ["people[0].residency[0]"]
        )  # not a legacy field: it goes with its country

    def test_a_model_given_its_default_country_writes_it_to_the_spec(self):
        model = LifeModel(start_year=2026, end_year=2027, default_country="ZZ")
        _person(model)
        self.assertEqual(spec_from_model(model).meta.default_country, "ZZ")

    def test_tools_read_the_spec_default_country(self):
        from ..tools import jurisdictions

        self.assertEqual(list(jurisdictions(self.default_zz())), ["ZZ"])
        self.assertEqual(list(jurisdictions(self.default_zz(residency=[{"state": "CA"}]))), ["US"])
        self.assertEqual(
            list(jurisdictions(self.default_zz(residency=[{"from": "2027-01", "state": "TX"}]))), ["ZZ", "US"]
        )
        self.assertEqual(list(jurisdictions(minimal())), ["US"])


class TestASecondCountryWithTheStateField(unittest.TestCase):
    """A second country whose region field is also ``state``: the U.S. spellings keep naming the U.S. (the country whose
    spec fragment keeps the field for its residences), and a spelling both countries could claim is an error naming both."""

    def register_xland(self) -> None:
        xland = countries.Country(
            code="ZX",
            name="Xland",
            currency=Currency("ZXD", "X$", 2),
            region_field="state",
            regions=frozenset({"NSW", "VIC", "WA"}),
        )
        countries.register_country(xland, test_only=True)
        self.addCleanup(countries.unregister_country, "ZX")

    def test_the_us_spellings_keep_naming_the_us(self):
        self.register_xland()
        model = LifeModel(start_year=2026, end_year=2028)
        person = _person(model, state="NY", residency=[("2027-01", "TX")])
        self.assertEqual(person.residence, Jurisdiction("US", "NY"))
        self.assertEqual(person.residence_at(2027, 1), Jurisdiction("US", "TX"))
        self.assertEqual((person.state_at(2027, 1), person.states_in_year(2027)), ("TX", ["TX"]))
        self.assertEqual(person.residency, [("2026-01", "NY"), ("2027-01", "TX")])
        abroad = _person(model, jurisdiction=Jurisdiction("ZX", "WA"))
        self.assertEqual((abroad.state, abroad.state_at(2026)), ("WA", None))  # Xland's state, not a U.S. one
        abroad.state = "VIC"  # within Xland
        self.assertEqual(abroad.residence, Jurisdiction("ZX", "VIC"))

    def test_us_specs_run_as_before(self):
        from ..api import example_spec
        from ..api import run as run_spec

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the example's events after the shortened run
            without = run_spec(example_spec("married_homeowners"), seed=1, years=3).model_frame
            self.register_xland()
            with_xland = run_spec(example_spec("married_homeowners"), seed=1, years=3).model_frame
        self.assertTrue(with_xland.equals(without))
        data = minimal(residency=[{"from": "2027-01", "state": "TX"}])
        data["meta"]["default_state"] = "CA"
        self.assertEqual(_codes(validate_spec(data), "error"), [])
        person = build_model(spec_of(data)).household.people["alex"]
        self.assertEqual(
            (person.residence_at(2026, 1), person.residence_at(2027, 1)), (US_CA, Jurisdiction("US", "TX"))
        )

    def test_a_state_both_countries_could_claim_is_an_error_naming_both(self):
        self.register_xland()
        data = minimal(residency=[{"state": "WA"}])
        data["meta"]["default_country"] = "ZX"
        found = [f for f in validate_spec(data) if f.code == "ambiguous_region"]
        self.assertEqual([(f.level, f.path) for f in found], [("error", "people[0].residency[0].state")])
        self.assertIn("United States (US)", found[0].message)
        self.assertIn("Xland (ZX)", found[0].message)
        self.assertEqual(found[0].fix, "add country: US or country: ZX.")
        for country in ("US", "ZX"):
            with self.subTest(country=country):
                named = copy.deepcopy(data)
                named["people"][0]["residency"][0]["country"] = country
                self.assertNotIn("ambiguous_region", _codes(validate_spec(named)))
        self.assertNotIn(
            "ambiguous_region", _codes(validate_spec(minimal(residency=[{"state": "WA"}])))
        )  # a U.S. default: Washington
        with self.assertRaisesRegex(ValueError, r"United States \(US\) or of Xland \(ZX\)"):
            _person(LifeModel(start_year=2026, end_year=2027, default_country="ZX"), state="WA")

    def test_a_second_fragment_keeping_the_same_legacy_field_is_refused(self):
        from ..spec import fragments

        self.register_xland()
        before = s.json_schema()
        with self.assertRaisesRegex(
            fragments.FragmentRegistrationError, r"'people\[\]\.residency\[\]\.state' is already US's"
        ):
            fields = ("people[].residency[].state",)
            fragments.register_fragment(fragments.SpecFragment("ZX", legacy_fields=fields), test_only=True)
        self.assertIsNone(fragments.fragment_for("ZX"))
        self.assertEqual(s.json_schema(), before)


class TestSpousesInDifferentCountries(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def test_spouses_moving_together(self):
        data = _couple()
        data["events"] = [
            {"action": "move", "person": "alex", "at": {"year": 2028, "month": 4}, "country": "ZZ", "district": "N"}
        ]
        found = validate_spec(data)
        self.assertNotIn("spouses_in_different_countries", _codes(found))
        # A move to another currency converts the spending budget, which grows with that currency's inflation after
        # it: the run needs a USD/ZZD rate and ZZD series.
        config = stub_config()
        config.apply_scenario("zzd-economy", {"economy": {"currencies": {"ZZD": {}}}})
        built = build_model(spec_of(data), check=False, config=config)
        built.run()
        for pid in ("alex", "sam"):
            person = built.household.people[pid]
            self.assertEqual(person.residence_at(2028, 3), US_CA)
            self.assertEqual(person.residence_at(2028, 4), ZZ_N)
            self.assertIn("ZZ", person.profiles)

    def test_spouses_apart_is_a_known_limitation(self):
        data = _couple(
            sam={
                "residency": [{"state": "CA"}, {"from": "2028-04", "country": "ZZ", "district": "N"}],
                "citizenship": ["US"],
            }
        )
        found = [f for f in validate_spec(data) if f.code == "spouses_in_different_countries"]
        self.assertEqual([(f.level, f.path) for f in found], [("error", "relationships.marriages[0]")])
        self.assertIn("from 2028-04", found[0].message)
        self.assertIn("known limitation", found[0].message)
        self.assertIn("not a mistake in the spec", found[0].message)

    def test_apart_before_marrying_or_after_divorcing_is_fine(self):
        apart_then_together = _couple(
            sam={"residency": [{"country": "ZZ", "district": "N"}, {"from": "2028-01", "state": "CA"}]}
        )
        apart_then_together["relationships"]["marriages"][0]["year"] = 2029
        self.assertNotIn("spouses_in_different_countries", _codes(validate_spec(apart_then_together)))
        divorced = _couple(sam={"residency": [{"from": "2029-01", "country": "ZZ", "district": "N"}]})
        divorced["events"] = [{"action": "divorce", "person": "alex", "spouse": "sam", "at": {"year": 2028}}]
        self.assertNotIn("spouses_in_different_countries", _codes(validate_spec(divorced)))
        married_apart = _couple(sam={"residency": [{"country": "ZZ", "district": "N"}]})
        found = [f for f in validate_spec(married_apart) if f.code == "spouses_in_different_countries"]
        self.assertIn("from 2026-01", found[0].message)


if __name__ == "__main__":
    unittest.main()
