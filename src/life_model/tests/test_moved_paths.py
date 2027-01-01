# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The import paths that moved into the U.S. pack: nothing answers at an old one, and ``docs/migrating-python.md`` leads
from each to its new one.

The guide's tables are the list. Code written for an earlier release still needs them, and its commands, after the old
paths are gone.
"""

import importlib
import importlib.util
import re
import unittest
from pathlib import Path

GUIDE = Path(__file__).resolve().parents[3] / "docs" / "migrating-python.md"


@unittest.skipUnless(GUIDE.is_file(), "the docs are not installed")
class TestMovedPaths(unittest.TestCase):
    def setUp(self):
        self.text = GUIDE.read_text(encoding="utf-8")
        #: Every moved module: ``{old path: new path}``.
        self.modules = dict(
            re.findall(
                r"^\| `(life_model[\w.]+)` \| `(life_model[\w.]+)` \|$",
                self._section("Modules that moved"),
                re.MULTILINE,
            )
        )
        section = self._section("Names that moved")
        config_names = set(re.split(r",\s+", section.split("```text\n", 1)[1].split("```", 1)[0].strip()))
        #: Every name that moved out of a module that stayed: ``{old module: (new module, names)}``.
        self.names = {
            old: (new, set(re.findall(r"`(\w+)`", names)) or config_names)
            for old, names, new in re.findall(r"^\| `([\w.]+)` \| (.+) \| `([\w.]+)` \|$", section, re.MULTILINE)
        }

    def _section(self, heading: str) -> str:
        return re.split(r"\n##+ ", self.text.split(f"\n### {heading}\n", 1)[1], maxsplit=1)[0]

    def _rewrite(self, text: str) -> str:
        """``text`` after the guide's ``sed`` rules, whose patterns Python reads the same way."""
        rules = self._section("Rewrite the module paths").split("```sed\n", 1)[1].split("```", 1)[0].splitlines()
        self.assertTrue(rules)
        for rule in rules:
            command, pattern, replacement, flags = rule.split("/")
            self.assertEqual((command, flags), ("s", "g"), rule)
            text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
        return text

    def test_the_tables_are_read_whole(self):
        self.assertEqual(len(self.modules), 28)
        self.assertEqual(len(self.names), 8)
        self.assertEqual(sum(len(names) for _, names in self.names.values()), 88)

    def test_no_moved_module_is_at_its_old_path(self):
        for old, new in self.modules.items():
            with self.subTest(old=old):
                self.assertIsNone(importlib.util.find_spec(old))
                self.assertEqual(importlib.import_module(new).__name__, new)

    def test_no_moved_name_is_in_its_old_module(self):
        for old, (new, names) in self.names.items():
            for name in sorted(names):
                with self.subTest(old=old, name=name):
                    self.assertFalse(hasattr(importlib.import_module(old), name))
                    self.assertTrue(hasattr(importlib.import_module(new), name))

    def test_the_top_level_filing_status_stays(self):
        import life_model
        from life_model.countries.us.tax.federal import FilingStatus

        self.assertIs(life_model.FilingStatus, FilingStatus)

    def test_the_rules_rewrite_every_moved_module(self):
        for old, new in self.modules.items():
            for before in (
                "from {} import name",
                "import {}",
                "import {} as short",
                "{}.name()",
                'mock.patch("{}.name")',
                "import {}, {}",
            ):
                with self.subTest(old=old, before=before):
                    after = self._rewrite(before.replace("{}", old) + "\n")
                    self.assertEqual(after, before.replace("{}", new) + "\n")
                    self.assertEqual(self._rewrite(after), after, "running the rules twice changes nothing more")

    def test_the_rules_leave_other_paths_alone(self):
        for path in (
            "life_model.tax.income",
            "life_model.tax.brackets",
            "life_model.tax.taxes",
            "life_model.account.bank",
            "life_model.people.person",
            "life_model.limits_of_mine",
            *self.names,
        ):
            with self.subTest(path=path):
                self.assertEqual(self._rewrite(f"from {path} import name"), f"from {path} import name")

    def test_the_searches_find_each_import_the_rules_leave(self):
        modules, names = re.findall(r"git grep -nE '([^']+)'", self._section("Change the rest by hand"))
        for old in self.modules:
            package, _, name = old.rpartition(".")
            with self.subTest(old=old):
                self.assertRegex(f"from {package} import {name}", modules)
        for old in self.names:
            with self.subTest(old=old):
                self.assertRegex(f"from {old} import name", names)

    def test_the_examples_run_as_changed_and_not_before(self):
        blocks = re.findall(r"```python\n(.*?)```", self.text.split("## Classes and arguments")[0], re.DOTALL)
        self.assertEqual(len(blocks), 2)
        for block in blocks:
            before, after = block.split("# After")
            with self.subTest(block=block):
                with self.assertRaises(ImportError):
                    exec(before, {})  # noqa: S102
                exec(after, {})  # noqa: S102


if __name__ == "__main__":
    unittest.main()
