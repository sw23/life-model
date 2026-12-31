# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``meta.accepted_warnings`` takes ``code@path`` for the warning of one place, as ``life-model validate`` shows it or with the
ids of the items, which a saved household keeps."""

import copy
import unittest

from ..spec import build_household, spec_from_model, validate_spec
from ..spec.builder import canonical
from .spec_helpers import fixture_config, minimal, spec_of


def _household(*accepted: str) -> dict:
    data = copy.deepcopy(minimal())
    data["meta"]["accepted_warnings"] = list(accepted)
    data["people"][0]["jobs"][0]["raise_pct"] = 0.2
    data["people"][0]["jobs"].append({"id": "second", "company": "Next", "salary_annual": 9000, "raise_pct": 0.1})
    return data


def _found(data, code: str = "fraction_percent") -> list[str]:
    return [f.path for f in validate_spec(data, config=fixture_config()) if f.code == code]


FIRST, SECOND = "people[0].jobs[0].raise_pct", "people[0].jobs[1].raise_pct"


class TestOnePlace(unittest.TestCase):
    def test_the_path_as_shown_or_with_ids(self):
        for accepted, left in (
            ((), [FIRST, SECOND]),
            (("fraction_percent",), []),
            ((f"fraction_percent@{FIRST}",), [SECOND]),
            ((f"fraction_percent@{FIRST}", f"fraction_percent@{SECOND}"), []),
            (("fraction_percent@people[alex].jobs[second].raise_pct",), [FIRST]),
            (("fraction_percent@people[0].jobs[second].raise_pct",), [FIRST]),
            (("fraction_percent@people[alex].jobs[third].raise_pct",), [FIRST, SECOND]),
            (("fraction_percent@people[0].jobs",), [FIRST, SECOND]),
            ((f"zero_growth@{FIRST}",), [FIRST, SECOND]),
        ):
            with self.subTest(accepted=accepted):
                data = _household(*accepted)
                self.assertEqual(_found(data), left)
                self.assertEqual([f for f in validate_spec(data, config=fixture_config()) if f.level == "error"], [])

    def test_a_code_that_no_warning_has(self):
        """The path does not make it one, and an error is not accepted at a place either."""
        for code in ("zero_growht", "missing_spending"):
            with self.subTest(code):
                found = [f for f in validate_spec(_household(f"{code}@{FIRST}")) if f.level == "error"]
                self.assertEqual([f.code for f in found], ["unknown_warning_code"])
                self.assertIn(repr(code), found[0].message)

    def test_a_household_that_is_saved(self):
        accepted = "fraction_percent@people[alex].jobs[second].raise_pct"
        built = build_household(spec_of(_household(accepted)), config=fixture_config())
        saved = spec_from_model(built.model)
        self.assertEqual(saved.meta.accepted_warnings, [accepted])
        self.assertEqual(len(_found(saved)), 1)


def _two(*accepted: str, ids: tuple[str, str] = ("zoe", "alex")) -> dict:
    """Two people, the first listed not the first by id, each with a raise and two expenses that are taken for fractions."""
    data = copy.deepcopy(minimal())
    data["meta"]["accepted_warnings"] = list(accepted)
    first = data["people"][0]
    people, events = [], []
    for name in ids:
        job = {"id": f"job-{name}", "company": "Example Co", "salary_annual": 60000, "raise_pct": 0.1}
        bank = {"kind": "bank", "balance": 50000, "interest_pct": 0}
        people.append({**first, "id": name, "name": name.title(), "jobs": [job], "accounts": [bank]})
        for year in (2026, 2028):
            event = {"action": "change_spending", "person": name, "at": f"{year}-02", "change_pct": 0.5}
            events.append(event)
    data["people"] = people
    data["events"] = events
    return data


def _saved(data: dict, months: int = 0) -> dict:
    built = build_household(spec_of(data), config=fixture_config())
    for _ in range(months):
        built.model.step()
    return spec_from_model(built.model)


class TestAPlaceByItsNumber(unittest.TestCase):
    def test_a_saved_household_names_it_by_id(self):
        """Saving puts the people in the order of their ids."""
        entry = "fraction_percent@people[0].jobs[0].raise_pct"
        named = "fraction_percent@people[zoe].jobs[job-zoe].raise_pct"
        for months in (0, 6):
            with self.subTest(months=months):
                saved = _saved(_two(entry), months)
                self.assertEqual([p.id for p in saved.people], ["alex", "zoe"])
                self.assertEqual(saved.meta.accepted_warnings, [named])
                jobs = [path for path in _found(saved) if "jobs" in path]
                self.assertEqual(jobs, ["people[0].jobs[0].raise_pct"])
        self.assertEqual(canonical(spec_of(_two(entry))).meta.accepted_warnings, [named])

    def test_an_item_without_an_id(self):
        """The events have none: one that is past goes with its entry, and another's number changes."""
        of_zoe = [f"fraction_percent@events[{k}].change_pct" for k in (0, 1)]
        data = _two(*of_zoe)
        for months, count in ((0, 2), (6, 1)):
            with self.subTest(months=months):
                saved = _saved(data, months)
                self.assertEqual(len(saved.meta.accepted_warnings), count)
                left = [path for path in _found(saved) if "events" in path]
                people = [saved.events[int(path[len("events[")])].person for path in left]
                self.assertEqual(people, ["alex"] * count)

    def test_an_id_that_is_a_number(self):
        """It counts before the place in the list."""
        for ids in (("1", "alex"), ("alex", "1")):
            data = _two("fraction_percent@people[1].jobs[0].raise_pct", ids=ids)
            left = [path for path in _found(data) if "jobs" in path]
            self.assertEqual(left, [f"people[{ids.index('alex')}].jobs[0].raise_pct"])


class TestAPlaceThereIsNot(unittest.TestCase):
    def test_it_is_a_warning(self):
        for path, unmatched in (
            ("people[zoee].jobs[0].raise_pct", True),
            ("people[9].jobs[0].raise_pct", True),
            ("people[zoe].jobs[0].raise", True),
            ("nonsense[[]", True),
            ("people[zoe]", True),  # (the warning is of a field further down)
            ("people[zoe].jobs[0].raise_pct", False),
            ("people[zoe].jobs[0].salary_annual", False),  # (a place whose warning is gone)
        ):
            with self.subTest(path=path):
                data = _two(f"fraction_percent@{path}")
                found = [f for f in validate_spec(data) if f.code == "unmatched_accepted_warning"]
                self.assertEqual(
                    [(f.level, f.path) for f in found], [("warning", "meta.accepted_warnings")] * unmatched
                )
        accepted = _two("fraction_percent@people[zoee].jobs[0].raise_pct", "unmatched_accepted_warning")
        self.assertEqual(_found(accepted, "unmatched_accepted_warning"), [])

    def test_the_message_says_where_the_warnings_are(self):
        (found,) = [f for f in validate_spec(_two("fraction_percent@people[zoe]")) if f.code.startswith("unmatched")]
        self.assertIn("only the start of a warning's path", found.message)
        self.assertIn("people[0].jobs[0].raise_pct", found.fix)

    def test_a_field_by_its_name_in_the_file(self):
        """``residency[].from``, and a mapping's key."""
        data = _two("fraction_percent@people[zoe].residency[1].from")
        data["people"][0]["residency"] = [{"state": "TX"}, {"from": "2027-01", "state": "CA"}]
        self.assertEqual(_found(data, "unmatched_accepted_warning"), [])


if __name__ == "__main__":
    unittest.main()
