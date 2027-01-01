# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Household goldens: synthetic households whose full-year return was worked from the
IRS forms independently of the library (``scripts/household_goldens.py``; every line's arithmetic is
in the golden's ``worksheet.md``). Each golden's ``expected.json`` is an ``actuals`` record, so the
test is the reconciliation itself: every line the golden states must match the engine within the
golden's tolerance (a cent, except where its JSON says otherwise), and lines marked ``xfail`` (an input
or feature the engine lacks) must still differ, so they are noticed when the feature lands.

Canadian goldens (``ca_<case>_<year>/``) run through the same discovery with their own comparison
(:func:`run_ca_golden`): each one's ``expected.json`` states the Canadian return's form lines per person, worked by
hand on the CAD worksheet template (``goldens/households/ca_worksheet_template.md``).

See ``goldens/households/README.md`` for the format and how to add a golden.
"""

import json
import re
import unittest
from pathlib import Path

from ..countries.us.reconcile.reconciliation import RED, reconcile
from ..spec import load
from ..spec.actuals import ActualRecords

GOLDENS = Path(__file__).parent / "goldens" / "households"
SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "household_goldens.py"
HOUSEHOLDS = (
    "single_renter",
    "married_homeowners",
    "head_of_household",
    "retiree_couple",
    "early_retiree",
    "married_separately",
    # Credits, deductions and regimes
    "eitc_head_of_household",
    "dependent_care_mfj",
    "education_aotc_mfj",
    "savers_credit_single",
    "iso_amt_single",
    "self_employed_single",
    "kiddie_tax_mfj",
    "appreciated_stock_gift",
    "qcd_retiree",
    "elderly_credit_single",
    "ira_deduction_phaseout",
    "student_loan_phaseout",
    # Payments, the premium tax credit, filing statuses
    "withholding_single",
    "estimated_payments_penalty",
    "aca_ptc_early_retirees",
    "qss_widow",
    "hoh_dependent_parent",
)
#: Goldens that need a prior year (the minimum tax credit after an ISO exercise), or whose state rules are
#: packed for 2025 and 2026 only (part-year residency, one golden per state pack): 2025 and 2026 (the first 2027 too).
FOLLOW_ON = (
    "iso_amt_credit",
    "part_year_mover",
    *(f"state_{code}" for code in ("oh", "ga", "nc", "mi", "nj", "va", "az", "tn", "in", "mo", "md")),
)


#: The prefix of a Canadian golden's directory.
CA_PREFIX = "ca_"


def goldens() -> list[Path]:
    """The U.S. goldens (every directory with an ``expected.json`` that is not a Canadian one)."""
    return sorted(
        path for path in GOLDENS.iterdir() if (path / "expected.json").is_file() and not path.name.startswith(CA_PREFIX)
    )


def ca_goldens(root: Path = GOLDENS) -> list[Path]:
    """The Canadian goldens under ``root``: ``ca_<case>_<year>/`` directories with an ``expected.json``."""
    return sorted(
        path for path in root.iterdir() if path.name.startswith(CA_PREFIX) and (path / "expected.json").is_file()
    )


def run_ca_golden(directory: Path) -> "list[tuple[str, float | None, float, float, str | None]]":
    """Run a Canadian golden under strict checks and compare its lines.

    ``expected.json`` holds ``year``, ``lines`` (``{person id: {"<form>:<line>": amount}}``, CAD), ``tolerance``
    (``default`` and per-line overrides keyed ``<person id>/<form>:<line>``) and ``xfail`` (``{key: reason}``). Returns
    ``(key, engine value or None, golden value, tolerance, xfail reason or None)`` for every stated line; the engine's
    value is that line of the person's Canadian return for the year (``CAReturn.lines``). ``benefits`` states what the year's
    returns schedule for later months, as ``{person id: {"<kind> <YYYY-MM>": amount}}``."""
    from ..api import build

    expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    year = expected["year"]
    model = build(load(directory / "spec.yaml"), seed=1, checks="strict")
    result = model.run()
    people = model.household.people  # someone who died in the year included
    tolerances = expected.get("tolerance", {})
    xfail = expected.get("xfail", {})
    rows = []
    for person_id, lines in expected["lines"].items():
        tax = result.tax_returns.results.get(("CA", year, people[person_id].unique_id))
        engine = tax.detail.lines if tax is not None else {}
        for line, value in lines.items():
            key = f"{person_id}/{line}"
            tolerance = tolerances.get(key, tolerances.get("default", 0.01))
            rows.append((key, engine.get(line), value, tolerance, xfail.get(key)))
    for person_id, payments in expected.get("benefits", {}).items():
        for payment, value in payments.items():
            kind, _, month = payment.partition(" ")
            due = model.scheduled_benefits.get(tuple(int(part) for part in month.split("-")), [])
            paid = [p.amount for _, p, who in due if p.kind == kind and who is people[person_id]]
            key = f"{person_id}/{payment}"
            tolerance = tolerances.get(key, tolerances.get("default", 0.01))
            rows.append((key, sum(paid) if paid else None, value, tolerance, xfail.get(key)))
    return rows


def run_golden(directory: Path, actuals: dict | None = None):
    expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    spec = load(directory / "spec.yaml")
    records = ActualRecords.model_validate(actuals if actuals is not None else expected["actuals"])
    report = reconcile(spec, expected["year"], actuals=records, checks="strict")
    return expected, report


def line_key(item) -> str:
    """The golden's key for a report line: ``[filer/]section:line`` (W-2 lines: ``W-2:box 1@person``)."""
    prefix = ""
    match = re.match(r"return of (\w+)", item.source or "")
    if match:
        prefix = f"{match.group(1)}/"
    key = f"{prefix}{item.section}:{item.line}"
    if item.section == "W-2":
        key += "@" + item.source.split(" / ")[-1]
    return key


class TestHouseholdGoldens(unittest.TestCase):
    def test_coverage(self):
        names = {path.name for path in goldens()}
        for household in HOUSEHOLDS:
            for year in (2024, 2025, 2026, 2027):
                if (household, year) != ("savers_credit_single", 2027):  # the credit ended with 2026
                    self.assertIn(f"{household}_{year}", names)
        self.assertIn("iso_amt_credit_2027", names)
        for household in FOLLOW_ON:
            for year in (2025, 2026):
                self.assertIn(f"{household}_{year}", names)

    def test_every_golden_matches_the_engine(self):
        for directory in goldens():
            with self.subTest(golden=directory.name):
                expected, report = run_golden(directory)
                tolerances = expected["tolerance"]
                xfail = expected["xfail"]
                compared = 0
                for item in report.lines:
                    key = line_key(item)
                    self.assertIsNotNone(item.simulated, f"{key}: the engine has no value for a golden line")
                    tolerance = tolerances.get(key, tolerances["default"])
                    difference = abs(item.simulated - item.actual)
                    if key in xfail:
                        self.assertGreater(difference, tolerance, f"{key} now matches: remove its xfail ({xfail[key]})")
                    else:
                        self.assertLessEqual(
                            difference,
                            tolerance,
                            f"{key}: engine {item.simulated:,.2f}, golden {item.actual:,.2f} ({item.label})",
                        )
                    compared += 1
                self.assertGreater(compared, 25)

    def test_exact_rate_schedule_tax(self):
        """Line 16 by the exact rate schedule (the engine never uses the Tax Table) to the cent."""
        for directory in goldens():
            expected, report = run_golden(directory)
            for key, value in expected["exact"].items():
                filer, _, line = key.rpartition("/")
                with self.subTest(golden=directory.name, line=key):
                    item = report.find("1040", line.split(":")[1], source=f"return of {filer}" if filer else None)
                    engine_tax = item.simulated
                    if f"exact:{key}" in expected["xfail"]:
                        self.assertNotAlmostEqual(engine_tax, value, places=2)
                    else:
                        self.assertAlmostEqual(engine_tax, value, places=2)

    def test_reconciling_a_golden_against_itself_has_no_red_lines(self):
        for directory in goldens():
            with self.subTest(golden=directory.name):
                expected, report = run_golden(directory)
                red = {line_key(item) for item in report.red}
                # A golden with no expected failures reconciles with zero red lines; one with xfails is
                # red only on those lines.
                self.assertLessEqual(red, set(expected["xfail"]))

    def test_a_perturbed_golden_names_the_line_and_cause(self):
        directory = GOLDENS / "head_of_household_2025"
        expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
        actuals = json.loads(json.dumps(expected["actuals"]))
        # The filed return reports $1,500 more interest (a 1099-INT the spec is missing) and a $1,000
        # child and dependent care credit the engine does not compute (Schedule 3 line 2).
        for line in ("2b", "9", "11a", "11b", "15"):
            actuals["documents"][0]["lines"][line] += 1500
        actuals["documents"][0]["lines"]["20"] = 1000
        actuals["documents"][0]["lines"]["21"] += 1000
        actuals["documents"][0]["schedules"]["3"] = {"2": 1000, "8": 1000}
        _, report = run_golden(directory, actuals)
        interest = report.find("1040", "2b")
        self.assertEqual((interest.status, interest.cause), (RED, "missing_income_source"))
        self.assertEqual(report.find("1040", "9").cause, "propagated")
        self.assertIn("follows 1040 line 2b", report.find("1040", "15").note)
        self.assertEqual(report.find("schedule 3", "2").cause, "unmodeled_credit")
        self.assertEqual(report.find("1040", "20").cause, "propagated")  # follows Schedule 3 line 8

    def test_worksheets_are_independent_of_the_library(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotRegex(source, r"^\s*(from|import)\s+life_model", "the golden worksheets must not use the library")
        self.assertNotIn("from life_model", source)


class TestCanadianHouseholdGoldens(unittest.TestCase):
    """The ``ca_*`` goldens, compared line by line (:func:`run_ca_golden`)."""

    def check(self, directory: Path) -> int:
        compared = 0
        for key, engine, golden, tolerance, reason in run_ca_golden(directory):
            with self.subTest(golden=directory.name, line=key):
                if reason is not None:
                    self.assertTrue(
                        engine is None or abs(engine - golden) > tolerance, f"{key} now matches: remove its xfail"
                    )
                else:
                    self.assertIsNotNone(engine, f"{key}: the engine's return has no such line")
                    self.assertLessEqual(abs(engine - golden), tolerance, f"{key}: engine {engine}, golden {golden}")
            compared += 1
        return compared

    def test_every_canadian_golden_matches_the_engine(self):
        for directory in ca_goldens():
            self.assertGreater(self.check(directory), 0, directory.name)

    def test_the_harness_runs_a_canadian_golden(self):
        """A golden written for the stub fill (``tests/ca_fill.py``: 10% federal and 5% Ontario on 24,000 CAD)
        passes, and a wrong line is reported with both values."""
        import tempfile

        from .ca_fill import MINIMAL_FEATURES, MINIMAL_SPEC, fill

        fill(self, *MINIMAL_FEATURES)
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "ca_stub_fill_2026"
            directory.mkdir()
            (directory / "spec.yaml").write_text(MINIMAL_SPEC, encoding="utf-8")
            expected = {
                "year": 2026,
                "lines": {"rae": {"T1:26000": 24000.0, "T1:42000": 2400.0, "ON428:ontario_tax": 1200.0}},
                "tolerance": {"default": 0.01},
                "xfail": {},
            }
            (directory / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
            self.assertEqual([path.name for path in ca_goldens(Path(root))], ["ca_stub_fill_2026"])
            self.assertEqual(self.check(directory), 3)
            expected["lines"]["rae"]["T1:42000"] = 2500.0
            (directory / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
            rows = {key: (engine, golden) for key, engine, golden, _, _ in run_ca_golden(directory)}
            self.assertEqual(rows["rae/T1:42000"], (2400.0, 2500.0))

    def test_the_us_goldens_leave_the_canadian_ones_out(self):
        self.assertFalse(any(path.name.startswith(CA_PREFIX) for path in goldens()))
        self.assertTrue((GOLDENS / "ca_worksheet_template.md").is_file())


if __name__ == "__main__":
    unittest.main()
