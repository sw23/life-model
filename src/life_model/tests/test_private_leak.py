# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The local private-data leak check (``scripts/check_private_leak.py``).

Every test builds its own git repository and private directory in a temporary directory. The
"private" values below are invented for these tests; none comes from a real household.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check_private_leak.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("check_private_leak", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


leak = _load_script()

HOUSEHOLD_YAML = """\
people:
  - id: quill_primary
    name: Zephyrine Quillfeather
    employer: "Brackenridge Optics"
    salary: 98765.43
    cash: 52000          # round, not distinctive
    retirement_age: 62
    filing_status: married_filing_jointly
accounts:
  - kind: brokerage
    balance: 184,302.17
address: 4821 Thistlewood Lane
"""

STATEMENT_JSON = {"institution": "Vellichor Credit Union", "account": "ab-77213", "amount": 6248.91, "year": 2025}

NOTEBOOK = {
    "cells": [
        {"cell_type": "markdown", "metadata": {}, "source": ["# Plan for the Halloway household\n"]},
        {
            "cell_type": "code",
            "metadata": {},
            "execution_count": None,
            "outputs": [],
            "source": ['owner = "Corvin Halloway"\n', "balance = 73519.26\n"],
        },
    ],
    "metadata": {},
    "nbformat": 4,
    "nbformat_minor": 5,
}

STATEMENT_CSV = "Date,Payee,Amount\n2025-03-14,Quorvex Dental,412.37\n"

NOTES_MD = 'Spoke with Marigold Penhallow about the "Ostrander Trust" on Monday.\n'

#: Every private value planted above; output must never contain any of them.
SECRETS = (
    "Zephyrine",
    "Quillfeather",
    "Brackenridge",
    "98765.43",
    "98,765.43",
    "184,302.17",
    "184302.17",
    "Thistlewood",
    "4821",
    "Vellichor",
    "77213",
    "6248.91",
    "Corvin",
    "Halloway",
    "73519.26",
    "Quorvex",
    "412.37",
    "Marigold",
    "Penhallow",
    "Ostrander",
    "quill",
    "fernsby",
)

CORPUS = {
    "README.md": (
        "A synthetic household saves part of its salary in a bank account and a brokerage account until\n"
        "retirement. The 2025 plan keeps 52000 in cash; married_filing_jointly is a filing status.\n"
    ),
    "docs/a.md": "Household notes. Pay the Credit Union from the account on Elm Lane. Primary earner, Trust fund.\n",
    "docs/b.md": "Household notes. A Credit Union on Oak Lane. Primary owner. Trust.\n",
    "docs/c.md": "Household notes. The Credit Union branch on Pine Lane. The primary account. Trust.\n",
    "docs/d.md": "Household notes. Credit Union statements; Birch Lane; primary residence; Trust.\n",
    "docs/once.md": "Thistlewood appears in one tracked file only.\n",
}


def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(repo, *args):
    config = [
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "init.defaultBranch=main",
    ]
    return subprocess.run(["git", *config, *args], cwd=repo, env=_clean_env(), check=True, capture_output=True)


class _Fixture(unittest.TestCase):
    """A temporary git repository with a committed corpus and a git-ignored private directory."""

    with_private = True

    def setUp(self):
        if shutil.which("git") is None:
            self.skipTest("git is not available")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(os.path.realpath(self._tmp.name)) / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        (self.repo / ".gitignore").write_text("my-models/\n")
        for rel, text in CORPUS.items():
            self.write(rel, text)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "corpus")
        if self.with_private:
            self.make_private(self.repo / "my-models")

    def make_private(self, private):
        private.mkdir(parents=True)
        (private / "household.yaml").write_text(HOUSEHOLD_YAML)
        (private / "statement.json").write_text(json.dumps(STATEMENT_JSON, indent=1))
        (private / "analysis.ipynb").write_text(json.dumps(NOTEBOOK, indent=1))
        (private / "statement.csv").write_text(STATEMENT_CSV)
        (private / "notes.md").write_text(NOTES_MD)
        (private / "fernsby-2025.yaml").write_text("x: 1\n")
        (private / "scan.pdf").write_bytes(b"%PDF-1.4\x00\x01 Zephyrine binary\x00")

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def stage(self, rel, text):
        self.write(rel, text)
        _git(self.repo, "add", rel)

    def run_check(self, *args, cwd=None):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            cwd=cwd or self.repo,
            env=_clean_env(),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        output = result.stdout + result.stderr
        folded = re.sub(r"\[id [0-9a-f]+\]", "", output).casefold()
        for secret in SECRETS:
            self.assertNotIn(secret.casefold(), folded, "a private token was printed")
        return result.returncode, output

    def findings(self, output):
        return [line for line in output.splitlines() if ": matches a private " in line]


class StagedCheckTest(_Fixture):
    def test_a_planted_name_in_a_staged_file_is_found(self):
        self.stage("docs/new.md", "Intro line.\nThe client is Zephyrine Quillfeather of Brackenridge Optics.\n")
        code, output = self.run_check()
        self.assertEqual(code, 1, output)
        found = self.findings(output)
        self.assertTrue(found)
        self.assertTrue(all(line.startswith("docs/new.md:2:") for line in found), found)
        self.assertIn("string", found[0])

    def test_a_planted_balance_is_found_however_it_is_formatted(self):
        self.stage("data/numbers.csv", "a,b\n1,$98,765.43\n2,184302.170\n3,6248.91\n")
        code, output = self.run_check()
        self.assertEqual(code, 1, output)
        lines = sorted(line.split(":")[1] for line in self.findings(output))
        self.assertEqual(lines, ["2", "3", "4"])
        self.assertTrue(all("number" in line for line in self.findings(output)))

    def test_round_numbers_years_and_common_words_do_not_fire(self):
        self.stage(
            "docs/ordinary.md",
            "The household keeps 52000 in cash from 2025, retires at 62 and files married_filing_jointly.\n"
            "Salary, brokerage, balance, account, Credit Union, Lane, Trust and the primary earner.\n"
            "Rates like 7.5 and 4.25 and amounts like 1,000,000 are round.\n",
        )
        code, output = self.run_check()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.findings(output), [])

    def test_a_rare_word_already_in_a_few_tracked_files_is_still_reported(self):
        self.stage("docs/new.md", "Thistlewood again.\n")
        code, output = self.run_check()
        self.assertEqual(code, 1, output)

    def test_the_common_file_threshold_is_configurable(self):
        self.stage("docs/new.md", "Thistlewood again.\n")
        code, _ = self.run_check("--common-min-files", "1")
        self.assertEqual(code, 0)

    def test_notebook_sources_json_csv_notes_and_file_names_are_sources(self):
        cases = {
            "Corvin Halloway": "notebook source",
            "73519.26": "notebook number",
            "Vellichor": "JSON value",
            "ab-77213": "JSON identifier",
            "Quorvex Dental": "CSV cell",
            "Marigold Penhallow": "capitalized phrase in notes",
            "Ostrander Trust": "quoted string in notes",
            "fernsby": "private file name",
        }
        for text, source in cases.items():
            with self.subTest(source=source):
                self.stage("docs/new.md", f"Some text with {text} inside.\n")
                code, output = self.run_check()
                self.assertEqual(code, 1, f"{source} not found: {output}")

    def test_unstaged_edits_are_not_what_is_checked(self):
        self.stage("docs/new.md", "Clean text.\n")
        self.write("docs/new.md", "Zephyrine Quillfeather\n")
        code, output = self.run_check()
        self.assertEqual(code, 0, output)

    def test_nothing_staged_passes(self):
        code, output = self.run_check()
        self.assertEqual(code, 0, output)

    def test_an_allowlist_in_the_private_directory_suppresses_a_token(self):
        (self.repo / "my-models" / ".leak-check-allow").write_text("# not private\nBrackenridge Optics\n")
        self.stage("docs/new.md", "Brackenridge Optics makes lenses.\n")
        code, output = self.run_check()
        self.assertEqual(code, 0, output)

    def test_the_output_names_file_and_line_with_a_short_id_only(self):
        self.stage("docs/new.md", "x\ny\nZephyrine\n")
        code, output = self.run_check()
        self.assertEqual(code, 1)
        (line,) = self.findings(output)
        self.assertRegex(line, r"^docs/new\.md:3:1: matches a private string \[id [0-9a-f]{8}\]$")
        self.assertIn("never printed", output)


class ExplicitFilesTest(_Fixture):
    def test_files_given_on_the_command_line_are_read_from_disk(self):
        self.write("docs/draft.md", "Balance 73,519.26 at Vellichor.\n")
        self.write("docs/fine.md", "Nothing private.\n")
        code, output = self.run_check("docs/draft.md", "docs/fine.md")
        self.assertEqual(code, 1, output)
        self.assertEqual({line.split(":")[0] for line in self.findings(output)}, {"docs/draft.md"})
        self.assertEqual(len(self.findings(output)), 2)

    def test_binary_files_and_files_inside_the_private_directory_are_skipped(self):
        self.write("docs/blob.bin", "")
        (self.repo / "docs" / "blob.bin").write_bytes(b"\x00\x01Zephyrine\x00")
        code, output = self.run_check("docs/blob.bin", "my-models/household.yaml")
        self.assertEqual(code, 0, output)

    def test_a_private_directory_elsewhere_can_be_named(self):
        elsewhere = Path(self._tmp.name) / "vault"
        self.make_private(elsewhere)
        shutil.rmtree(self.repo / "my-models")
        self.write("docs/draft.md", "Zephyrine\n")
        code, output = self.run_check("docs/draft.md")
        self.assertEqual(code, 0, output)
        self.assertIn("no private directory", output)
        code, output = self.run_check("--private-dir", elsewhere, "docs/draft.md")
        self.assertEqual(code, 1, output)


class AlreadyCommittedValueTest(_Fixture):
    """A value that the committed version of a file already has does not block a later change to it."""

    def test_a_change_elsewhere_in_the_file_passes(self):
        self.stage("docs/once.md", "A new first line.\nThistlewood appears in one tracked file only.\n")
        for args in ((), ("docs/once.md",)):
            with self.subTest(args=args):
                code, output = self.run_check(*args)
                self.assertEqual(code, 0, output)

    def test_a_value_added_to_the_file_is_reported_alone(self):
        self.stage("docs/once.md", "Thistlewood appears in one tracked file only.\nOwed: 98,765.43\n")
        for args in ((), ("docs/once.md",)):
            with self.subTest(args=args):
                code, output = self.run_check(*args)
                self.assertEqual(code, 1, output)
                (line,) = self.findings(output)
                self.assertTrue(line.startswith("docs/once.md:2:7: matches a private number"), line)

    def test_a_longer_value_around_a_committed_one_is_reported(self):
        self.stage("docs/once.md", "4821 Thistlewood Lane\n")
        code, output = self.run_check()
        self.assertEqual(code, 1, output)

    def test_a_value_committed_in_another_file_is_still_new_here(self):
        self.stage("docs/a.md", "Household notes, with Thistlewood added.\n")
        code, output = self.run_check()
        self.assertEqual(code, 1, output)

    def test_every_tracked_file_can_still_be_checked_in_full(self):
        self.stage("docs/once.md", "A new first line.\nThistlewood appears in one tracked file only.\n")
        code, output = self.run_check("--all-tracked")
        self.assertEqual(code, 1, output)
        self.assertEqual([line.split(":")[:2] for line in self.findings(output)], [["docs/once.md", "2"]])

    def test_the_first_commit_has_nothing_committed_to_compare_with(self):
        fresh = self.repo.parent / "fresh"
        fresh.mkdir()
        _git(fresh, "init", "-q")
        self.make_private(fresh / "my-models")
        (fresh / "notes.md").write_text("Thistlewood\n")
        _git(fresh, "add", "notes.md")
        code, output = self.run_check(cwd=fresh)
        self.assertEqual(code, 1, output)


class AllTrackedTest(_Fixture):
    def test_every_tracked_file_is_checked(self):
        code, output = self.run_check("--all-tracked")
        self.assertEqual(code, 1, output)
        self.assertEqual({line.split(":")[0] for line in self.findings(output)}, {"docs/once.md"})

    def test_a_clean_tree_passes(self):
        _git(self.repo, "rm", "-q", "docs/once.md")
        _git(self.repo, "commit", "-q", "-m", "drop")
        code, output = self.run_check("--all-tracked")
        self.assertEqual(code, 0, output)


class LinkedWorktreeTest(_Fixture):
    """The private directory is git-ignored, so a linked worktree does not have the main worktree's."""

    def setUp(self):
        super().setUp()
        self.linked = self.repo.parent / "linked"
        _git(self.repo, "worktree", "add", "-q", str(self.linked), "-b", "linked")
        (self.linked / "docs/new.md").write_text("Prepared for Zephyrine.\n")
        _git(self.linked, "add", "docs/new.md")

    def test_the_main_worktrees_private_directory_is_used(self):
        for args in ((), ("docs/new.md",), ("--all-tracked",)):
            with self.subTest(args=args):
                code, output = self.run_check(*args, cwd=self.linked)
                self.assertEqual(code, 1, output)
                self.assertIn("docs/new.md:1:14: matches a private string", output)

    def test_a_private_directory_in_the_linked_worktree_adds_to_it(self):
        private = self.linked / "my-models"
        private.mkdir()
        code, output = self.run_check(cwd=self.linked)
        self.assertEqual(code, 1, output)
        (private / "other.yaml").write_text("name: Isolde Wrenfield\n")
        (self.linked / "docs/other.md").write_text("Prepared for Wrenfield.\n")
        _git(self.linked, "add", "docs/other.md")
        code, output = self.run_check(cwd=self.linked)
        self.assertEqual(code, 1, output)
        self.assertEqual({line.split(":")[0] for line in self.findings(output)}, {"docs/new.md", "docs/other.md"})

    def test_a_named_private_directory_is_the_only_one_read(self):
        empty = self.repo.parent / "empty"
        empty.mkdir()
        code, output = self.run_check("--private-dir", empty, cwd=self.linked)
        self.assertEqual(code, 0, output)

    def test_a_commit_hook_in_the_linked_worktree_blocks_the_commit(self):
        # Git sets GIT_DIR and GIT_INDEX_FILE for a hook, which the direct runs above do not have.
        hooks = self.repo.parent / "hooks"
        hooks.mkdir()
        hook = hooks / "pre-commit"
        hook.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "{SCRIPT.as_posix()}"\n')
        hook.chmod(0o755)
        commit = ["-c", f"core.hooksPath={hooks.as_posix()}", "commit", "-q", "-m", "new"]
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            _git(self.linked, *commit)
        self.assertIn(b"docs/new.md:1:14: matches a private string", caught.exception.stderr + caught.exception.stdout)
        (self.linked / "docs/new.md").write_text("Prepared for nobody.\n")
        _git(self.linked, "add", "docs/new.md")
        _git(self.linked, *commit)


class NoPrivateDirectoryTest(_Fixture):
    with_private = False

    def test_exits_zero_with_a_one_line_note(self):
        self.stage("docs/new.md", "Zephyrine Quillfeather 98765.43\n")
        for args in ((), ("--all-tracked",), ("docs/new.md",)):
            with self.subTest(args=args):
                code, output = self.run_check(*args)
                self.assertEqual(code, 0, output)
                self.assertEqual(len(output.strip().splitlines()), 1, output)
                self.assertIn("no private directory", output)


class WritesNothingTest(_Fixture):
    def _snapshot(self):
        root = Path(self._tmp.name)
        return {
            str(path.relative_to(root)): (path.stat().st_mtime_ns, path.stat().st_size)
            for path in root.rglob("*")
            if path.is_file()
        }

    def test_the_tree_and_the_git_directory_are_untouched(self):
        self.stage("docs/new.md", "Zephyrine\n")
        before = self._snapshot()
        for args in ((), ("--all-tracked",), ("docs/new.md",)):
            self.run_check(*args)
        self.assertEqual(self._snapshot(), before)


class TokenRuleTest(unittest.TestCase):
    def strings(self, value, **kwargs):
        return {" ".join(key) for kind, key in leak.string_tokens(value, **kwargs)}

    def test_numbers_need_several_significant_digits_and_must_not_be_round(self):
        keep = ["98765.43", "184,302.17", "$6,248.91", "4821", "12,540", "100.50", "0.07255"]
        drop = ["52000", "1,000,000", "62", "7.5", "4.25", "0.0725", "2025", "1987", "125.00", "3"]
        self.assertEqual({leak.number_token(n) for n in keep} - {None}, {leak.canonical_number(n) for n in keep})
        for n in drop:
            with self.subTest(number=n):
                self.assertIsNone(leak.number_token(n))

    def test_number_canonical_form_ignores_formatting(self):
        self.assertEqual(leak.canonical_number("$184,302.170"), "184302.17")
        self.assertEqual(leak.canonical_number("0098765.4300"), "98765.43")
        self.assertEqual(leak.canonical_number("85432.0"), "85432")

    def test_numbers_inside_identifiers_are_not_numbers(self):
        found = [m.group(1) for m in leak.NUMBER_RE.finditer("v1.2.3 abc12345 401k 1.5e6 x 98765.43, (4821)")]
        self.assertEqual(found, ["98765.43", "4821"])

    def test_capitalized_spaced_and_mixed_values_are_distinctive(self):
        self.assertEqual(
            self.strings("Zephyrine Quillfeather"), {"zephyrine quillfeather", "zephyrine", "quillfeather"}
        )
        self.assertEqual(self.strings("4821 Thistlewood Lane"), {"4821 thistlewood lane", "thistlewood", "lane"})
        self.assertIn("ab 77213", self.strings("ab-77213"))
        self.assertIn("pat example invalid", self.strings("pat@example.invalid"))

    def test_plain_lowercase_words_short_values_and_constants_are_not(self):
        for value in ("brokerage", "stochastic", "Ann", "True", "None", "null", "12", "N/A", "", "  "):
            with self.subTest(value=value):
                self.assertEqual(self.strings(value), set())

    def test_lowercase_compound_identifiers_give_their_long_parts(self):
        self.assertEqual(self.strings("quill_primary", identifier=True), {"quill", "primary"})
        self.assertEqual(self.strings("penhallow-2025", identifier=True), {"penhallow", "penhallow 2025"})
        self.assertEqual(self.strings("married_filing_jointly"), set())

    def test_long_sentences_contribute_only_their_capitalized_words(self):
        tokens = self.strings("we should ask Marigold about moving the savings to another account soon")
        self.assertEqual(tokens, {"marigold"})

    def test_values_come_from_keys_lists_quotes_and_capitalized_phrases(self):
        text = (
            "name: Zephyrine\n"
            "  - Brackenridge Optics  # employer\n"
            'note = "Ostrander Trust"\n'
            "Spoke with Marigold Penhallow today; it's 'Kestrel' they said\n"
            "items: [Alpha Corp, beta]\n"
        )
        values = set(leak.line_values(text))
        for expected in ("Zephyrine", "Brackenridge Optics", "Ostrander Trust", "Marigold Penhallow", "Kestrel"):
            self.assertIn(expected, values)
        self.assertIn("Alpha Corp", values)
        self.assertNotIn("employer", " ".join(values))


if __name__ == "__main__":
    unittest.main()
