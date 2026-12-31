# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``meta.accepted_warnings`` takes ``code@path`` for the warning of one place, as ``life-model validate`` shows it or with the
ids of the items, which a saved household keeps."""

import copy
import unittest

from ..spec import build_household, spec_from_model, validate_spec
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


if __name__ == "__main__":
    unittest.main()
