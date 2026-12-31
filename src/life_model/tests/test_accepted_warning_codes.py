# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``meta.accepted_warnings`` names codes that warnings have: each warning has one, the validator knows them all, and a word
that is none of them is an error."""

import ast
import unittest
from pathlib import Path

from ..countries import get_country
from ..spec import fragments, validate_spec
from ..spec.migrate import migrate_data, migrate_text, outdated
from ..spec.validate import ASSUMPTION_CODES, WARNING_CODES, Finding, validate_model, warning_codes
from .spec_helpers import fixture_config, minimal
from .test_spec_country_hooks import register_fragments, spec_with

PACKAGE = Path(__file__).parent.parent


def _codes_given(path: Path) -> set[str]:
    """The codes of the warnings in the source of the modules at ``path``: of each ``warn(path, message, fix, code)``, and of
    each ``Finding`` or ``add`` whose level is a warning. One without a code is ``None``'s."""
    found = set()
    for file in [path] if path.is_file() else sorted(path.rglob("*.py")):
        for call in ast.walk(ast.parse(file.read_text())):
            if not isinstance(call, ast.Call):
                continue
            named = {word.arg: word.value for word in call.keywords}
            name = getattr(call.func, "attr", getattr(call.func, "id", None))
            place = 3
            if name in ("Finding", "add"):
                level = ast.unparse(call.args[0]) if call.args else ""
                if "WARNING" not in level and "warning" not in level:
                    continue
                place = 4
            elif name != "warn" or ast.unparse(call.func) == "warnings.warn":
                continue
            code = named.get("code", call.args[place] if len(call.args) > place else None)
            found.add(f"{file.name}:{call.lineno}" if code is None else ast.unparse(code).strip("'"))
    return found


class TestTheListOfCodes(unittest.TestCase):
    def test_it_is_that_of_the_validator(self):
        """(``code`` is a variable: ``warn``'s own, and the code that a warning shares with an error.)"""
        given = _codes_given(PACKAGE / "spec" / "validate.py") | _codes_given(PACKAGE / "spec" / "validate_year.py")
        given -= {"code"}
        self.assertEqual(sorted(given ^ (WARNING_CODES - {"event_home_purchase_year"})), [])

    def test_each_pack_lists_its_own(self):
        for country in ("US", "CA"):
            with self.subTest(country):
                listed = set(get_country(country).spec_fragment().warning_codes)
                given = _codes_given(PACKAGE / "countries" / country.lower())
                self.assertEqual(sorted(given - WARNING_CODES), sorted(listed))

    def test_the_assumptions_are_among_them(self):
        self.assertLessEqual(ASSUMPTION_CODES, warning_codes())


class TestAcceptedWarnings(unittest.TestCase):
    def _errors(self, *codes: str, **data) -> list[tuple[str, str, str | None]]:
        spec = minimal()
        spec["meta"]["accepted_warnings"] = list(codes)
        spec |= data
        return [(f.code, f.path, f.fix) for f in validate_spec(spec, config=fixture_config()) if f.level == "error"]

    def test_a_misspelled_code_is_refused(self):
        ((code, path, fix),) = self._errors("fixed_growth", "zero_growht")
        self.assertEqual(
            (code, path, fix), ("unknown_warning_code", "meta.accepted_warnings", "did you mean zero_growth?")
        )
        ((_, _, fix),) = self._errors("everything")
        self.assertIn("--json", fix or "")

    def test_a_code_without_its_warning_is_accepted(self):
        """Another scenario can have it, and so can the household of another day."""
        self.assertEqual(self._errors("zero_growth", "no_health_coverage", "opening_room_not_given"), [])

    def test_the_code_of_an_error(self):
        """No code accepts an error, whether the household has it or not."""
        ((_, _, _),) = self._errors("missing_spending")
        spec = minimal()
        spec["meta"]["accepted_warnings"] = ["missing_spending"]
        (finding,) = [f for f in validate_spec(spec, config=fixture_config()) if f.level == "error"]
        self.assertEqual(finding.code, "unknown_warning_code")
        self.assertIn("an error cannot be accepted", finding.message)
        del spec["people"][0]["spending"]
        found = [f.code for f in validate_spec(spec, config=fixture_config()) if f.level == "error"]
        self.assertEqual(sorted(found), ["missing_spending", "unknown_warning_code"])

    def test_an_event_after_the_run_has_a_code(self):
        event = {"action": "one_time_expense", "person": "alex", "at": 2040, "amount": 5}
        spec = minimal()
        spec["events"] = [event]
        (finding,) = [f for f in validate_spec(spec, config=fixture_config()) if f.path == "events[0].at"]
        self.assertEqual((finding.level, finding.code), ("warning", "event_after_end"))
        spec["meta"]["accepted_warnings"] = ["event_after_end"]
        self.assertEqual([f for f in validate_spec(spec, config=fixture_config()) if f.path == "events[0].at"], [])

    def test_a_country_lists_its_codes(self):
        def check(spec, config) -> list:
            return [Finding("warning", "people[0]", "a warning of Zedland's", None, "zz_warning")]

        for slots, codes, refused in (
            ({"checks": (check,), "warning_codes": ("zz_warning", "zz_other")}, ["zz_warning", "zz_other"], []),
            ({"checks": (check,)}, ["zz_warning", "zz_other"], ["zz_other"]),  # (one that is given is known)
        ):
            with self.subTest(slots=sorted(slots)):
                register_fragments(self, zz=slots)
                spec = spec_with()
                spec.meta.accepted_warnings = codes
                found = [f for f in validate_spec(spec) if f.code == "unknown_warning_code"]
                self.assertEqual([f.message.split("'")[1] for f in found], refused)
                self.doCleanups()
        self.assertNotIn("zz_warning", warning_codes())
        self.assertIsNone(next((f for f in fragments.fragments() if f.country == "ZZ"), None))


class TestABuiltModel(unittest.TestCase):
    def test_an_event_after_its_end(self):
        from ..lifeevents import LifeEvent, LifeEvents
        from ..model import LifeModel

        model = LifeModel(start_year=2026, end_year=2027, config=fixture_config())
        LifeEvents(model, [LifeEvent(2040, "Late", lambda: None)])
        self.assertIn("event_after_end", [f.code for f in validate_model(model)])


class TestTheMigration(unittest.TestCase):
    """The warning of an event after the run had the code ``warning``."""

    def test_its_code_is_replaced(self):
        text = """spec_version: 1
meta:
  name: t
  start_year: 2026
  accepted_warnings: [zero_growth, warning]  # kept on purpose
people:
  - id: alex
    name: Alex
    age: 40
"""
        migrated = migrate_text(text)
        self.assertIn("  accepted_warnings: [zero_growth, event_after_end]  # kept on purpose\n", migrated.text)
        changes = [(change.old, change.new) for change in migrated.changes if "accepted_warnings" in change.old]
        self.assertEqual(changes, [("meta.accepted_warnings (warning)", "meta.accepted_warnings (event_after_end)")])

    def test_a_code_no_warning_has_is_dropped(self):
        data = {
            "meta": {"accepted_warnings": ["country_feature_not_modeled", "warning", "event_after_end"]},
            "people": [],
        }
        self.assertIn("migrate", outdated(data) or "")
        self.assertEqual(migrate_data(data)[0]["meta"]["accepted_warnings"], ["event_after_end"])


if __name__ == "__main__":
    unittest.main()
