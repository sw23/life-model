# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. per-person tax state lives in ``person.profile("US")`` (Plan 37-D9, task 37.5).

``Person`` keeps its old attribute names as properties over the :class:`USProfile`. A stub country's profile
on the same person, written to every month under the same attribute names, leaves every U.S. result unchanged;
and the U.S. profile is the same object, with the same contents, after a move to the stub country and back.
"""

import ast
import dataclasses
import tempfile
import unittest
import warnings
from pathlib import Path

from ..countries import get_country, register_country, unregister_country
from ..countries.us.profile import USProfile, us_profile
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.country_profile import CountryProfile
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_model, load, load_example
from ..tax.federal import FilingStatus
from .stub_currency_household import stub_config
from .stub_residence import STUBLAND

GOLDENS = Path(__file__).parent / "goldens" / "households"

#: Every legacy name and the profile attribute behind it.
LEGACY = (
    "filing_status",
    "estimated_payments",
    "tax_payments",
    "taxes_owed",
    "tax_refund_due",
    "agi_history",
    "tax_returns",
    "charitable_carryforwards",
    "charitable_property_carryforwards",
    "capital_loss_carryforward",
    "amt_credit_carryforward",
    "retirement_distribution_history",
)

#: U.S. results that exercise the carryforwards, the minimum tax credit, estimated payments and the examples.
HOUSEHOLDS = (
    *(f"example:{name}" for name in ("single_renter", "married_homeowners", "retiree_couple", "self_employed")),
    "iso_amt_credit_2026",
    "appreciated_stock_gift_2026",
    "estimated_payments_penalty_2026",
    "qss_widow_2026",
)


class StubProfile(CountryProfile):
    """Stubland's part of a person, with the same attribute names as the U.S. one (to catch aliasing)."""

    def __init__(self, person, country):
        super().__init__(person, country)
        self.capital_loss_carryforward = 0.0
        self.amt_credit_carryforward = 0.0
        self.charitable_carryforwards = []
        self.agi_history = {}
        self.tax_returns = {}
        self.taxes_owed = 0.0
        self.filing_status = "stub"


def _register_stub(case: unittest.TestCase) -> None:
    """Stubland (``ZZ``, no tax system) with :class:`StubProfile` as its profile factory, until cleanup."""
    register_country(dataclasses.replace(STUBLAND, profile_factory=StubProfile), test_only=True)
    case.addCleanup(unregister_country, "ZZ")


def _person(model: LifeModel, name: str = "Alex", **kwargs) -> Person:
    return Person(Family(model), name, 40, 65, Spending(model, base_annual=30000), **kwargs)


def _spec(household: str):
    if household.startswith("example:"):
        return load_example(household.partition(":")[2])
    return load(GOLDENS / household / "spec.yaml")


def _scribble(model: LifeModel) -> None:
    """Write to every person's Stubland profile, every month."""
    for person in model.household.people.values():
        stub = person.profile("ZZ")
        stub.months = getattr(stub, "months", 0) + 1
        stub.capital_loss_carryforward += 1000.0
        stub.amt_credit_carryforward += 7.0
        stub.charitable_carryforwards.append((model.year, 1.0))
        stub.agi_history[model.year] = 1e9
        stub.tax_returns[model.year] = "not a U.S. return"
        stub.taxes_owed = 123.0
        stub.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY


def _run(household: str, *, stub: bool):
    """The household's result document (``RunResult.to_json`` bytes), its tax returns and each person's U.S.
    profile contents. With ``stub``, every person is connected to Stubland and its profile is written monthly."""
    model = build_model(_spec(household), seed=1)
    if stub:
        for person in model.household.people.values():
            person.connect_country("ZZ")
        step = model.step

        def step_and_scribble():
            step()
            _scribble(model)

        model.step = step_and_scribble
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = model.run()
    with tempfile.TemporaryDirectory() as directory:
        document = result.to_json(Path(directory) / "result.json").read_bytes()
    state = {
        pid: {name: getattr(person.profile("US"), name) for name in LEGACY}
        for pid, person in model.household.people.items()
    }
    return document, dict(model.tax_returns), state, model


class TestLegacyProperties(unittest.TestCase):
    def test_the_us_profile_is_a_us_profile_from_the_registry(self):
        self.assertIs(get_country("US").profile_factory, USProfile)
        person = _person(LifeModel(start_year=2026, end_year=2026), state="TX")
        self.assertIsInstance(person.profile("US"), USProfile)
        self.assertIs(us_profile(person), person.profile("US"))

    def test_every_legacy_name_reads_and_writes_the_profile(self):
        person = _person(LifeModel(start_year=2026, end_year=2026), state="TX")
        profile = person.profile("US")
        for name in LEGACY:
            self.assertIs(getattr(person, name), getattr(profile, name), name)
            self.assertNotIn(name, vars(person), name)
            marker = object()
            setattr(person, name, marker)
            self.assertIs(getattr(profile, name), marker, name)
        person.filing_status = FilingStatus.HEAD_OF_HOUSEHOLD
        self.assertEqual(profile.filing_status, FilingStatus.HEAD_OF_HOUSEHOLD)

    def test_defaults_are_unchanged(self):
        person = _person(LifeModel(start_year=2026, end_year=2026), state="TX")
        self.assertEqual(
            [getattr(person, name) for name in LEGACY],
            [FilingStatus.SINGLE, None, {}, 0.0, 0.0, {}, {}, [], [], 0.0, 0.0, {}],
        )
        self.assertIsNone(us_profile(person).estimated_q4)

    def test_person_reaches_the_us_profile_only_through_the_registry(self):
        """``person.py`` imports no country pack: the U.S. profile comes from ``Country.profile_factory``."""
        source = Path(__file__).parents[1] / "people" / "person.py"
        imported = []
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                imported.append(("." * node.level) + (node.module or ""))
            elif isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
        self.assertTrue(imported)
        self.assertEqual([name for name in imported if "countries." in name], [])


class TestStubProfileLeavesUSResultsUnchanged(unittest.TestCase):
    def setUp(self):
        _register_stub(self)

    def test_writing_a_stub_profile_changes_no_us_result(self):
        for household in HOUSEHOLDS:
            with self.subTest(household):
                document, returns, state, _ = _run(household, stub=False)
                stub_document, stub_returns, stub_state, model = _run(household, stub=True)
                self.assertEqual(stub_document, document)
                self.assertEqual(stub_returns, returns)
                self.assertEqual(stub_state, state)
                for person in model.household.people.values():
                    self.assertEqual(list(person.profiles)[-1], "ZZ")
                    stub = person.profile("ZZ")
                    self.assertIsInstance(stub, StubProfile)
                    self.assertEqual(stub.filing_status, FilingStatus.MARRIED_FILING_SEPARATELY)
                    self.assertEqual(stub.taxes_owed, 123.0)
                    self.assertGreaterEqual(stub.months, 12)
                    self.assertEqual(stub.capital_loss_carryforward, 1000.0 * stub.months)
                    self.assertTrue(all(v == 1e9 for v in stub.agi_history.values()))
                    self.assertTrue(all(isinstance(v, float) for v in person.agi_history.values()))

    def test_the_households_exercise_the_carryforwards(self):
        """The comparison is not vacuous: the U.S. state written during these runs is non-trivial."""
        seen = set()
        for household in HOUSEHOLDS:
            _, _, state, _ = _run(household, stub=False)
            for fields in state.values():
                seen |= {name for name in LEGACY if fields[name] not in (None, 0.0, {}, [], FilingStatus.SINGLE)}
        self.assertGreaterEqual(
            seen,
            {
                "agi_history",
                "tax_returns",
                "filing_status",
                "estimated_payments",
                "tax_payments",
                "amt_credit_carryforward",
                "retirement_distribution_history",
            },
        )


class TestUSProfileAcrossAMove(unittest.TestCase):
    def setUp(self):
        _register_stub(self)

    def test_the_us_profile_persists_through_a_move_to_stubland_and_back(self):
        model = LifeModel(start_year=2026, end_year=2028)
        person = _person(model, state="CA")
        us = person.profile("US")
        for _ in range(12):
            model.step()
        self.assertIn(2026, person.agi_history)
        person.capital_loss_carryforward = 4000.0
        person.charitable_carryforwards.append((2026, 500.0))
        snapshot = {name: getattr(us, name) for name in LEGACY}
        contents = {"agi": dict(us.agi_history), "returns": dict(us.tax_returns)}

        person.move_to(Jurisdiction("ZZ", "N"))
        stub = person.profile("ZZ")
        self.assertIsInstance(stub, StubProfile)
        stub.capital_loss_carryforward = 99.0
        for _ in range(12):
            model.step()
        person.state = "CA"
        model.step()

        self.assertIs(person.profile("US"), us)
        self.assertIs(person.profile("ZZ"), stub)
        self.assertEqual(list(person.profiles), ["US", "ZZ"])
        self.assertEqual(stub.capital_loss_carryforward, 99.0)
        for name in ("agi_history", "tax_returns", "tax_payments", "retirement_distribution_history"):
            self.assertIs(getattr(us, name), snapshot[name], name)  # the same containers, kept
        self.assertEqual({y: us.agi_history[y] for y in contents["agi"]}, contents["agi"])
        self.assertEqual({y: us.tax_returns[y] for y in contents["returns"]}, contents["returns"])
        self.assertIn((2026, 500.0), person.charitable_carryforwards)
        self.assertIs(person.agi_history, us.agi_history)

    def test_a_stubland_resident_has_an_unconnected_us_record_adopted_on_arrival(self):
        model = LifeModel(start_year=2026, end_year=2027, config=stub_config())
        person = _person(model, country="ZZ", citizenships=["ZZ"])
        self.assertEqual(list(person.profiles), ["ZZ"])
        with self.assertRaises(KeyError):
            person.profile("US")
        # The legacy names still work, on the record kept aside for the U.S.
        self.assertEqual(person.filing_status, FilingStatus.SINGLE)
        person.capital_loss_carryforward = 1500.0
        record = us_profile(person)
        self.assertIsInstance(record, USProfile)
        model.step()
        person.state = "CA"
        self.assertIs(person.profile("US"), record)
        self.assertEqual(person.profile("US").capital_loss_carryforward, 1500.0)
        self.assertEqual(list(person.profiles), ["ZZ", "US"])


if __name__ == "__main__":
    unittest.main()
