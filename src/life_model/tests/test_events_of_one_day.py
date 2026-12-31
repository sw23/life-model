# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Events of one day: one that names what another adds fires after it, whatever their ids, and the validator knows the
order they fire in."""

import copy
import itertools
import unittest
import warnings

from ..lifeevents import LifeEvents
from ..spec import build_household, spec_from_model, validate_spec
from ..spec.firing import FiringOrder
from ..spec.validate import _SpecChecker
from .spec_helpers import fixture_config, minimal, spec_of

BANK = {"kind": "bank", "id": "bank", "balance": 500000, "interest_pct": 0}
BROKERAGE = {"kind": "brokerage", "id": "new", "balance": 0, "growth_pct": 0}
JOB = {"id": "next", "company": "Next", "salary_annual": 60000, "raise_pct": 3}
PLAN = {"kind": "401k", "id": "plan", "job": "next", "pretax_contrib_pct": 5}


def _event(action: str, at="2027-03", **fields) -> dict:
    return {"action": action, "person": "alex", "at": at, **fields}


OPENS = _event("add_account", account=BROKERAGE)
PAYS = _event("contribute", account="new", amount=1000)


def _household(*events: dict) -> dict:
    data = copy.deepcopy(minimal())
    data["meta"]["end_year"] = 2028
    data["people"][0]["accounts"] = [BANK]
    data["events"] = list(events)
    return data


def _errors(data: dict) -> list[tuple[str, str]]:
    return [(f.code, f.path) for f in validate_spec(data, config=fixture_config()) if f.level == "error"]


def _built(data: dict):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_household(spec_of(data), config=fixture_config())


def _order(built) -> list[str]:
    """The ids of the events in the order they fire in."""
    (schedule,) = [agent for agent in built.model.agents if isinstance(agent, LifeEvents)]
    due = [(e.year, schedule.due_month(e), e.day or 1, k, e) for k, e in enumerate(schedule.life_events)]
    return [event.spec_source.id for *_, event in sorted(due, key=lambda item: item[:4])]


class TestWhatAnEventAddsTheSameDay(unittest.TestCase):
    def _run(self, *events: dict):
        for order in itertools.permutations(events):
            data = _household(*order)
            self.assertEqual(_errors(data), [])
            built = _built(data)
            built.model.checks = "strict"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                built.model.run()
            yield built

    def test_a_contribution_to_an_account_opened_then(self):
        """Without ids they sort by their content, and with these the contribution's comes first."""
        for name, (opens, pays) in {
            "no ids": (OPENS, PAYS),
            "ids": ({**OPENS, "id": "z"}, {**PAYS, "id": "a"}),
            "one with a month": ({**OPENS, "at": "2027-01"}, {**PAYS, "at": 2027}),
            "one day": tuple({**e, "at": {"year": 2027, "month": 3, "day": 9}} for e in (OPENS, PAYS)),
        }.items():
            for built in self._run(opens, pays):
                with self.subTest(name):
                    self.assertAlmostEqual(built.items["new"].balance, 1000, places=2)

    def test_the_plan_of_a_job_that_starts_then(self):
        change = _event("change_contribution", id="a", account="plan", pay_pct=10)
        for built in self._run(_event("add_account", account=PLAN), change, _event("change_job", new_job=JOB)):
            self.assertAlmostEqual(built.items["plan"].pretax_contrib_percent, 10)

    def test_an_event_timed_relative_to_the_later_one_follows_it(self):
        events = (
            {**OPENS, "id": "opens"},
            {**PAYS, "id": "pays"},
            _event("one_time_expense", {"relative": {"after": "pays", "years": 0}}, id="after", amount=10),
        )
        for order in itertools.permutations(events):
            self.assertEqual(_order(_built(_household(*order))), ["opens", "pays", "after"])

    def test_a_conversion_that_fills_a_bracket_waits_for_december(self):
        ira = {"kind": "traditional_ira", "id": "new", "balance": 10000}
        converts = _event("convert_to_roth", 2027, source="new", fill_bracket_pct=10)
        stops = _event("change_job", "2026-12", job="job", stop=True)  # (so that the year's income leaves room)
        for built in self._run(_event("add_account", "2027-06", account=ira), converts, stops):
            self.assertAlmostEqual(built.items["new"].balance, 0, places=2)
        data = _household(_event("add_account", "2028-06", account=ira), converts)
        self.assertEqual(_errors(data), [("event_order", "events[1].source")])

    def test_an_event_of_an_earlier_day_is_refused(self):
        for opens, pays in (
            ({"year": 2027, "month": 3, "day": 2}, "2027-03"),
            ("2027-03", "2027-02"),
        ):
            data = _household({**OPENS, "at": opens}, {**PAYS, "at": pays})
            with self.subTest(pays=pays):
                self.assertEqual(_errors(data), [("event_order", "events[1].account")])

    def test_a_saved_household_keeps_the_order(self):
        built = _built(_household(OPENS, PAYS))
        built.model.step()
        saved = _built(spec_from_model(built.model).model_dump(mode="json", exclude_none=True, by_alias=True))
        saved.model.run()
        self.assertAlmostEqual(saved.items["new"].balance, 1000, places=2)


class TestTheWorkOfTheOrder(unittest.TestCase):
    def test_an_event_that_names_and_is_relative_to_the_one_before(self):
        """The two reasons to follow one event count once, so a chain of them is not followed twice at each link."""
        events = []
        for i in range(12):
            at = {"relative": {"after": f"e{i - 1}", "years": 0}} if i else "2027-03"
            job = f"n{i - 1}" if i else "job"
            events.append(_event("change_job", at, id=f"e{i}", job=job, stop=True, new_job={**JOB, "id": f"n{i}"}))
        spec = spec_of(_household(*events))
        asked = []

        def natural(event):
            asked.append(event.id)
            return "the day", (spec.events.index(event),)

        order = FiringOrder(spec.events, natural)
        keys = [order.key(event) for event in spec.events]
        self.assertEqual(keys, sorted(keys))
        asked.clear()
        order.key(spec.events[-1])
        self.assertLessEqual(len(asked), 2 * len(events))


class TestTheValidatorsOrder(unittest.TestCase):
    def test_it_is_the_order_of_the_run(self):
        """Every pair of dates of four events that name one another's items, or are timed by one another."""
        dates = (2027, "2027-01", {"year": 2027, "month": 1, "day": 5}, "2027-02")
        for first, second, third in itertools.product(dates, repeat=3):
            data = _household(
                {**OPENS, "id": "m", "at": first},
                {**PAYS, "id": "c", "at": second},
                _event("one_time_expense", third, id="a", amount=1),
                _event("one_time_expense", {"relative": {"after": "c", "years": 0}}, id="b", amount=1),
            )
            with self.subTest(dates=(first, second, third)):
                spec = spec_of(data)
                checker = _SpecChecker(spec, fixture_config())
                by_id = {e.id: e for e in spec.events}
                told = sorted(by_id, key=lambda i: checker.firing_order(by_id[i]))
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    built = build_household(spec, config=fixture_config(), check=False)
                self.assertEqual(told, _order(built))


if __name__ == "__main__":
    unittest.main()
