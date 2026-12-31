# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The household of docs/modeling-a-household.md that starts in July from a pay stub and statements ends its first year as
the same household started in January does: its return, the limits, the required minimum distribution, the taxes withheld and
the balance settled in April."""

import copy
import re
import unittest
import warnings
from pathlib import Path
from typing import Any

import yaml

from ..ledger import account_label
from ..spec import HouseholdSpec, build_model
from ..spec.validate import validate_spec

DOC = Path(__file__).parents[3] / "docs" / "modeling-a-household.md"
#: The balances of January 1: the example has those of July 1, to the dollar.
JANUARY = {"checking": 40_000, "plan": 400_000, "ira": 60_000, "savings": 80_000, "jane_ira": 300_000}
#: What two runs of the same money may differ by, with the statements' amounts to the dollar.
CLOSE = 3.0


def example() -> dict:
    text = DOC.read_text(encoding="utf-8")
    found = re.search(r"```yaml\n(# A household that starts in July\n.*?)```", text, re.DOTALL)
    assert found is not None
    return yaml.safe_load(found.group(1))


def from_january(spec: dict) -> dict:
    """The household of ``spec`` as it was on January 1, without what the year has had since."""

    def without_blocks(value: Any) -> Any:
        if isinstance(value, dict):
            return {name: without_blocks(item) for name, item in value.items() if name != "year_to_date"}
        return [without_blocks(item) for item in value] if isinstance(value, list) else value

    january = without_blocks(copy.deepcopy(spec))
    del january["meta"]["start"]
    for person in january["people"]:
        person["age"] -= 1  # both birthdays are between January and July
        for account in person["accounts"]:
            account["pretax_balance" if account["kind"] == "401k" else "balance"] = JANUARY[account["id"]]
    return january


def ran(spec: dict) -> tuple[Any, Any]:
    model = build_model(HouseholdSpec.model_validate(spec))
    model.checks = "strict"
    return model, model.run()


@unittest.skipUnless(DOC.exists(), "the docs are not beside the package")
class TestTheExampleThatStartsInJuly(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls.july = ran(example())
            cls.january = ran(from_january(example()))

    def both(self, read) -> list:
        return [read(*run) for run in (self.july, self.january)]

    def assert_agree(self, read) -> float:
        july, january = self.both(read)
        self.assertAlmostEqual(july, january, delta=CLOSE)
        return january

    def test_it_is_valid(self):
        findings = validate_spec(HouseholdSpec.model_validate(example()))
        self.assertEqual([(one.path, one.message) for one in findings if one.level == "error"], [])
        self.assertNotIn("year_to_date_missing", {one.code for one in findings})

    def test_the_years_return(self):
        for name in ("agi", "federal_tax", "state_tax", "total_tax", "withholding"):
            with self.subTest(figure=name):
                self.assertGreater(self.assert_agree(lambda _, run, n=name: _figure(run.tax_returns[2026], n)), 0)
        deducted = self.both(lambda _, run: run.tax_returns[2026].adjustments["ira_deduction"])
        self.assertAlmostEqual(deducted[0], deducted[1], places=2)

    def test_the_limits(self):
        """The deferrals and the IRA contributions of the whole year."""

        def into(account: str):
            def read(model: Any, run: Any) -> float:
                before = {"plan": 7_800, "ira": 3_000}[account] if model is self.july[0] else 0  # (January to June)
                paid = run.ledger[(run.ledger.year == 2026) & run.ledger.kind.isin(["contribution", "match"])]
                return before + paid[paid.to_account == account_label(model.household.items[account])].amount.sum()

            return read

        self.assertAlmostEqual(self.assert_agree(into("plan")), 15_600, delta=CLOSE)
        self.assertAlmostEqual(self.assert_agree(into("ira")), 6_000, delta=CLOSE)

    def test_the_required_minimum(self):
        """300,000 over 26.1, the Joint and Last Survivor Table's period at 75 with a spouse of 63 as the beneficiary (26 CFR
        1.401(a)(9)-9(d)): half of it was paid by June."""
        july, january = self.both(lambda _, run: run.model_frame.set_index("Year").at[2026, "RMDs"])
        self.assertAlmostEqual(january, 300_000 / 26.1, delta=CLOSE)
        self.assertAlmostEqual(5_747 + july, january, delta=CLOSE)

    def test_the_balance_settled_in_april(self):
        def april(_: Any, run: Any) -> float:
            ledger = run.ledger
            settled = ledger[
                (ledger.year == 2027) & (ledger.month == 4) & ledger.cause.str.contains("2026 balance due")
            ]
            return settled.amount.sum()

        self.assertGreater(self.assert_agree(april), 1_000)

    def test_the_years_after(self):
        for year in (2026, 2027, 2028):
            with self.subTest(year=year):
                july, january = self.both(lambda _, run, y=year: run.model_frame.set_index("Year").at[y, "Net Worth"])
                self.assertAlmostEqual(july, january, delta=3 * CLOSE)


def _figure(filed: Any, name: str) -> float:
    if name == "withholding":
        return filed.federal_income_tax_withheld + filed.state_withheld
    return getattr(filed, name)


if __name__ == "__main__":
    unittest.main()
