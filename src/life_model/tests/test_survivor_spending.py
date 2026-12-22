# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``spending.survivor_pct``: a share of a deceased spouse's living budget passes to the surviving spouse."""

import copy
import unittest
from collections import defaultdict

from pydantic import ValidationError

from ..checks import assert_conservation
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending, SpendingLine
from ..spec import build_household, spec_from_model
from .spec_helpers import fixture_config, spec_of


def _person(pid: str, name: str, *, pct=None, **spending) -> dict:
    block = {"amount_annual": 50000, "growth_pct": "economy", **spending}
    if pct is not None:
        block["survivor_pct"] = pct
    return {
        "id": pid,
        "name": name,
        "age": 69,
        "birth": "1956-06",
        "retirement_age": 65,
        "spending": block,
        "accounts": [{"kind": "bank", "balance": 3_000_000, "interest_pct": 0}],
    }


def _couple(alex_pct=None, sam_pct=None, *, alex=None, sam=None, events=(), end=2031) -> dict:
    """An evenly split retired couple (50,000 each, growing with inflation), cash only, nobody dies unless an event
    says so."""
    return {
        "meta": {"name": "test", "start_year": 2026, "end_year": end},
        "people": [
            _person("alex", "Alex", pct=alex_pct, **(alex or {})),
            _person("sam", "Sam", pct=sam_pct, **(sam or {})),
        ],
        "relationships": {"marriages": [{"spouses": ["alex", "sam"], "year": 1990}]},
        "events": list(events),
    }


def _die(person: str, year: int) -> dict:
    # Born in June: a fixed-age death lands in June of the year.
    return {"action": "die", "person": person, "at": {"year": year}}


def _run(data: dict):
    built = build_household(spec_of(data), config=fixture_config(), collect="month")
    built.model.checks = "strict"
    built.model.run()
    assert_conservation(built.model, monthly=True)
    return built


def _spending_by_month(model, agent_id=None) -> dict[tuple[int, int], float]:
    """Living spending paid each month (every ``spending`` ledger entry), for one person or everyone."""
    totals: dict[tuple[int, int], float] = defaultdict(float)
    for entry in model.ledger.entries:
        if entry.kind == "spending" and (agent_id is None or entry.agent_id == agent_id):
            totals[(entry.year, entry.month)] += entry.amount
    return dict(totals)


def _months_from(year: int, month: int, count: int) -> list[tuple[int, int]]:
    out = []
    for k in range(count):
        index = year * 12 + month - 1 + k
        out.append((index // 12, index % 12 + 1))
    return out


class TestSurvivorSpendingDefault(unittest.TestCase):
    def test_zero_and_absent_run_identically(self):
        events = [_die("alex", 2028)]
        absent = _run(_couple(events=events))
        zero = _run(_couple(0, 0, events=events))
        self.assertEqual(absent.model.ledger.to_records(), zero.model.ledger.to_records())
        self.assertTrue(
            absent.model.datacollector.get_model_vars_dataframe().equals(
                zero.model.datacollector.get_model_vars_dataframe()
            )
        )
        self.assertEqual(zero.model.event_log.of_kind("spending_inherited"), [])
        # Today's behaviour: the survivor keeps exactly their own budget.
        paid = _spending_by_month(zero.model, zero.people["sam"].unique_id)
        self.assertAlmostEqual(paid[(2028, 7)], paid[(2028, 5)], places=6)

    def test_shipped_couple_example_is_unchanged_by_an_explicit_zero(self):
        from ..spec import load_example

        spec = load_example("retiree_couple")
        data = spec.model_dump(mode="json", exclude_unset=True)
        zero = copy.deepcopy(data)
        for person in zero["people"]:
            person["spending"]["survivor_pct"] = 0
        runs = []
        for d in (data, zero):
            built = build_household(spec_of(d), seed=3)
            built.model.run()
            runs.append(built.model)
        self.assertEqual(runs[0].ledger.to_records(), runs[1].ledger.to_records())
        self.assertTrue(
            runs[0].datacollector.get_agent_vars_dataframe().equals(runs[1].datacollector.get_agent_vars_dataframe())
        )


class TestSurvivorSpendingPasses(unittest.TestCase):
    def _check_seventy_percent(self, dies: str, survives: str):
        no_death = _spending_by_month(_run(_couple(40, 40)).model)
        built = _run(_couple(40, 40, events=[_die(dies, 2028)]))
        survivor = built.people[survives]
        paid = _spending_by_month(built.model)
        by_survivor = _spending_by_month(built.model, survivor.unique_id)
        # The month before the death (May 2028) the couple paid 100,000 a year between them, grown by inflation.
        couple_before = paid[(2028, 5)]
        self.assertAlmostEqual(couple_before, no_death[(2028, 5)], places=6)
        self.assertGreater(couple_before, 100000 / 12)
        # From the death month on the survivor alone pays 70% of what the couple would have, for 24 months and more.
        months = _months_from(2028, 6, 24 + 7)
        self.assertAlmostEqual(by_survivor[(2028, 6)], 0.7 * couple_before, places=6)
        for when in months:
            with self.subTest(month=when):
                self.assertAlmostEqual(paid[when], by_survivor[when], places=6)
                self.assertAlmostEqual(by_survivor[when], 0.7 * no_death[when], places=6)
        # It grew with inflation at each year end.
        self.assertGreater(by_survivor[(2029, 1)], by_survivor[(2028, 12)])
        (event,) = built.model.event_log.of_kind("spending_inherited")
        self.assertEqual((event.year, event.month, event.person_name), (2028, 6, survivor.name))
        # Even split: the deceased's base at the death equals the survivor's own.
        self.assertAlmostEqual(event.details["from_base"], event.details["survivor_base_before"], places=6)
        self.assertAlmostEqual(event.amount, 0.4 * event.details["from_base"], places=6)
        self.assertEqual(event.details["survivor_pct"], 40)
        self.assertIn(f"{built.people[dies].name}'s", event.message)

    def test_survivor_spends_seventy_percent_when_alex_dies_first(self):
        self._check_seventy_percent("alex", "sam")

    def test_survivor_spends_seventy_percent_when_sam_dies_first(self):
        self._check_seventy_percent("sam", "alex")

    def test_only_the_deceased_persons_percent_counts(self):
        built = _run(_couple(40, 0, events=[_die("sam", 2028)]))
        self.assertEqual(built.model.event_log.of_kind("spending_inherited"), [])
        built = _run(_couple(0, 40, events=[_die("sam", 2028)]))
        (event,) = built.model.event_log.of_kind("spending_inherited")
        self.assertEqual(event.person_name, "Alex")
        paid = _spending_by_month(built.model, built.people["alex"].unique_id)
        self.assertAlmostEqual(paid[(2028, 6)], 1.4 * paid[(2028, 5)], places=6)

    def test_no_surviving_spouse_passes_nothing(self):
        # Alex dies first (40% passes to Sam); Sam dies later with no spouse: nothing passes to the adult child.
        data = _couple(40, 40, events=[_die("alex", 2027), _die("sam", 2029)])
        child = _person("kim", "Kim", amount_annual=10000)
        child.update(age=40, birth="1985-06")
        data["people"].append(child)
        built = _run(data)
        reference = copy.deepcopy(data)
        for person in reference["people"][:2]:
            person["spending"]["survivor_pct"] = 0
        plain = _run(reference)
        kim, plain_kim = built.people["kim"], plain.people["kim"]
        self.assertEqual(
            _spending_by_month(built.model, kim.unique_id), _spending_by_month(plain.model, plain_kim.unique_id)
        )
        (event,) = built.model.event_log.of_kind("spending_inherited")
        self.assertEqual((event.year, event.person_name), (2027, "Sam"))

    def test_single_person_passes_nothing(self):
        data = _couple(40, 40, events=[_die("alex", 2028)])
        data["people"] = data["people"][:1]
        del data["relationships"]
        built = _run(data)
        self.assertEqual(built.model.event_log.of_kind("spending_inherited"), [])


class TestSurvivorSpendingAdjustments(unittest.TestCase):
    def test_a_schedule_step_the_deceased_reached_is_in_the_passed_budget(self):
        # Alex's step at 70 (June 2026) halves Alex's budget before Alex dies in 2028.
        built = _run(_couple(40, 40, alex={"schedule": [[70, 50]]}, events=[_die("alex", 2028)]))
        alex, sam = built.people["alex"], built.people["sam"]
        (event,) = built.model.event_log.of_kind("spending_inherited")
        # Both budgets grew by the same inflation; Alex's is half of Sam's own at the death.
        own = event.details["survivor_base_before"]
        self.assertAlmostEqual(event.amount, 0.4 * 0.5 * own, places=6)
        self.assertAlmostEqual(event.details["from_base"], 0.5 * own, places=6)
        self.assertNotEqual(alex.spending.base, 0)
        self.assertAlmostEqual(_spending_by_month(built.model, sam.unique_id)[(2028, 6)], 1.2 * own / 12, places=6)

    def test_the_deceaseds_later_schedule_steps_do_not_reach_the_survivor(self):
        with_step = _run(_couple(40, 40, alex={"schedule": [[75, 50]]}, events=[_die("alex", 2028)]))
        without = _run(_couple(40, 40, events=[_die("alex", 2028)]))
        sam_id, plain_id = with_step.people["sam"].unique_id, without.people["sam"].unique_id
        self.assertEqual(_spending_by_month(with_step.model, sam_id), _spending_by_month(without.model, plain_id))

    def test_the_survivors_schedule_steps_apply_to_the_whole_budget(self):
        # Sam reaches 73 in June 2029; the step cuts Sam's budget, the inherited share included, to 80%.
        built = _run(_couple(40, 40, sam={"schedule": [[73, 80]]}, events=[_die("alex", 2028)]))
        sam = built.people["sam"]
        paid = _spending_by_month(built.model, sam.unique_id)
        self.assertAlmostEqual(paid[(2029, 6)], 0.8 * paid[(2029, 5)], places=6)
        self.assertAlmostEqual(paid[(2028, 7)], paid[(2028, 6)], places=6)

    def test_a_change_spending_event_before_the_death_is_in_the_passed_budget(self):
        change = {"action": "change_spending", "person": "alex", "at": {"year": 2027}, "change_pct": -20}
        built = _run(_couple(40, 40, events=[change, _die("alex", 2028)]))
        (event,) = built.model.event_log.of_kind("spending_inherited")
        self.assertAlmostEqual(event.details["from_base"], 0.8 * event.details["survivor_base_before"], places=6)
        self.assertAlmostEqual(event.amount, 0.4 * event.details["from_base"], places=6)

    def test_a_change_spending_event_for_the_deceased_after_the_death_is_skipped(self):
        change = {"action": "change_spending", "person": "alex", "at": {"year": 2029}, "amount_annual": 200000}
        built = _run(_couple(40, 40, events=[_die("alex", 2028), change]))
        without = _run(_couple(40, 40, events=[_die("alex", 2028)]))
        self.assertEqual(
            _spending_by_month(built.model, built.people["sam"].unique_id),
            _spending_by_month(without.model, without.people["sam"].unique_id),
        )
        # The deceased's budget is not changed either, and the skip is logged.
        self.assertAlmostEqual(built.people["alex"].spending.base, without.people["alex"].spending.base)
        notes = [e.message for e in built.model.event_log.of_kind("note") if "change_spending skipped" in e.message]
        self.assertEqual(len(notes), 1)
        self.assertIn("Alex", notes[0])

    def test_a_change_spending_event_for_the_survivor_after_the_death_sets_the_whole_budget(self):
        change = {"action": "change_spending", "person": "sam", "at": {"year": 2029}, "change_pct": -10}
        built = _run(_couple(40, 40, events=[_die("alex", 2028), change]))
        paid = _spending_by_month(built.model, built.people["sam"].unique_id)
        without = _run(_couple(40, 40, events=[_die("alex", 2028)]))
        plain = _spending_by_month(without.model, without.people["sam"].unique_id)
        self.assertAlmostEqual(paid[(2029, 3)], 0.9 * plain[(2029, 3)], places=6)

    def test_categorized_lines_pass_scaled_with_their_own_terms(self):
        alex_lines = {
            "travel": {"amount_annual": 10000, "growth_pct": 0, "essential": False},
            "car": {"amount_monthly": 500, "growth_pct": 0, "end_year": 2030},
        }
        sam_lines = {"travel": {"amount_annual": 6000, "growth_pct": 0, "essential": False}}
        built = _run(
            _couple(40, 40, alex={"categories": alex_lines}, sam={"categories": sam_lines}, events=[_die("alex", 2028)])
        )
        sam = built.people["sam"]
        lines = sam.spending.categories
        # A line of the same name and terms adds up; a new name is copied with its period, growth, years and flag.
        self.assertEqual(lines["travel"].amount, 6000 + 0.4 * 10000)
        self.assertFalse(lines["travel"].essential)
        self.assertEqual((lines["car"].amount, lines["car"].period, lines["car"].end_year), (200, "monthly", 2030))
        (event,) = built.model.event_log.of_kind("spending_inherited")
        self.assertEqual(event.details["lines"], {"travel": 4000, "car": 200})
        paid = defaultdict(float)
        for entry in built.model.ledger.entries:
            if entry.kind == "spending" and entry.agent_id == sam.unique_id:
                paid[(entry.year, entry.sink)] += entry.amount
        self.assertAlmostEqual(paid[(2031, "car")], 0)
        self.assertAlmostEqual(paid[(2030, "car")], 2400, places=6)

    def test_a_same_named_line_with_other_terms_is_kept_apart(self):
        alex_lines = {"travel": {"amount_annual": 10000, "growth_pct": 0, "end_year": 2029}}
        sam_lines = {"travel": {"amount_annual": 6000, "growth_pct": 0}}
        built = _run(
            _couple(40, 40, alex={"categories": alex_lines}, sam={"categories": sam_lines}, events=[_die("alex", 2028)])
        )
        lines = built.people["sam"].spending.categories
        self.assertEqual(lines["travel"].amount, 6000)
        self.assertEqual((lines["travel (Alex)"].amount, lines["travel (Alex)"].end_year), (4000, 2029))

    def test_pending_one_time_expenses_do_not_pass(self):
        model = LifeModel(start_year=2026, end_year=2026, config=fixture_config())
        family = Family(model)
        alex = Person(family, "Alex", 70, 65, Spending(model, base_annual=12000, survivor_pct=50))
        sam = Person(family, "Sam", 70, 65, Spending(model, base_annual=12000))
        alex.get_married(sam)
        alex.spending.add_expense(5000, category="medical")
        alex.die()
        self.assertEqual(sam.spending.base, 18000)
        self.assertEqual(sam.spending.unpaid_one_time_expenses, 0)

    def test_a_shared_budget_object_passes_nothing(self):
        model = LifeModel(start_year=2026, end_year=2026, config=fixture_config())
        family = Family(model)
        shared = Spending(model, base_annual=24000, survivor_pct=50)
        alex = Person(family, "Alex", 70, 65, shared)
        sam = Person(family, "Sam", 70, 65, shared)
        alex.get_married(sam)
        alex.die()
        self.assertEqual(shared.base, 24000)

    def test_core_refuses_a_percent_outside_0_to_100(self):
        model = LifeModel(start_year=2026, end_year=2026, config=fixture_config())
        for bad in (-1, 101, float("nan")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Spending(model, base_annual=1000, survivor_pct=bad)

    def test_a_replaced_budget_keeps_the_percent_unless_it_gives_one(self):
        from ..people.person import SpendingBudget

        model = LifeModel(start_year=2026, end_year=2026, config=fixture_config())
        spending = Spending(model, base_annual=1000, survivor_pct=40)
        spending.restate("USD", 1.0, budget=SpendingBudget(base_annual=2000))
        self.assertEqual((spending.base, spending.survivor_pct), (2000, 40))
        spending.restate("USD", 1.0, budget=SpendingBudget(base_annual=3000, survivor_pct=0))
        self.assertEqual((spending.base, spending.survivor_pct), (3000, 0))
        with self.assertRaises(ValueError):
            spending.restate("USD", 1.0, budget=SpendingBudget(base_annual=3000, survivor_pct=120))

    def test_core_lines_keep_their_identity_on_the_deceased(self):
        model = LifeModel(start_year=2026, end_year=2026, config=fixture_config())
        family = Family(model)
        line = SpendingLine(1200, growth_pct=None)
        alex = Person(family, "Alex", 70, 65, Spending(model, categories={"food": line}, survivor_pct=50))
        sam = Person(family, "Sam", 70, 65, Spending(model))
        alex.get_married(sam)
        alex.die()
        self.assertIsNot(sam.spending.categories["food"], line)
        self.assertEqual((line.amount, sam.spending.categories["food"].amount), (1200, 600))
        self.assertIsNone(sam.spending.categories["food"].growth_pct)
        self.assertEqual(model.event_log.of_kind(EventKind.SPENDING_INHERITED)[0].person_name, "Sam")


class TestSurvivorSpendingSpec(unittest.TestCase):
    def test_round_trip_keeps_the_field(self):
        built = build_household(spec_of(_couple(40, 25)), config=fixture_config())
        extracted = spec_from_model(built.model)
        pcts = {p.id: p.spending.survivor_pct for p in extracted.people}
        self.assertEqual(pcts, {"alex": 40, "sam": 25})
        absent = spec_from_model(build_household(spec_of(_couple()), config=fixture_config()).model)
        self.assertEqual({p.spending.survivor_pct for p in absent.people}, {0})
        self.assertNotIn("survivor_pct", absent.people[0].spending.model_dump(exclude_defaults=True))

    def test_validation_refuses_values_outside_0_to_100(self):
        for bad in (-5, 100.5, 150):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                spec_of(_couple(bad))
        for good in (0, 0.5, 70, 100):
            with self.subTest(good=good):
                self.assertEqual(spec_of(_couple(good)).people[0].spending.survivor_pct, good)


if __name__ == "__main__":
    unittest.main()
