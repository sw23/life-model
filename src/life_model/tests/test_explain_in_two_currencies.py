# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``explain()`` and the U.S. tax columns of a household that holds two currencies: every amount shown in the reporting
currency is converted into it, at the rate of the month the money moved, also from a saved result."""

import re
import tempfile
import unittest

import pandas as pd

from ..results import RunResult
from .ontario_households import ontario, quiet_run, two_currencies, us_citizen


def _rate(month: int, year: int = 2027) -> float:
    """CAD per USD (``FX_PATH``)."""
    if year != 2027:
        return 1.4
    return 1.3 if (year, month) == (2027, 3) else 1.5


def _shown(text: str, start: str) -> float:
    """The amount at the end of the line of ``text`` that starts with ``start``."""
    line = next(line for line in text.splitlines() if line.startswith(start))
    return float(re.search(r"CA\$([\d,]+)", line)[1].replace(",", ""))


class TestExplainConverts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain = quiet_run(two_currencies())
        cls.citizen = quiet_run(us_citizen())

    def _paid(self, result, kinds, year=2027):
        rows = result.ledger[(result.ledger["year"] == year) & result.ledger["kind"].isin(kinds)]
        return rows[rows["from_account"].notna() & rows["to_account"].isna()]

    def test_interest_on_a_dollar_account_is_converted_month_by_month(self):
        rows = self.plain.ledger
        rows = rows[(rows["year"] == 2027) & (rows["source"] == "US Example Bank")]
        self.assertEqual(set(rows["currency"]), {"USD"})
        expected = sum(row.amount * _rate(row.month) for row in rows.itertuples())
        self.assertLess(expected, rows["amount"].sum() * 1.5 - 5)
        self.assertEqual(_shown(self.plain.explain(2027), "- interest from US Example Bank"), round(expected))

    def test_taxes_of_two_countries_add_up_in_one_currency(self):
        text = self.citizen.explain(2027)
        rows = self._paid(self.citizen, ["tax", "penalty"])
        self.assertEqual(set(rows["currency"]), {"CAD", "USD"})
        expected = sum(r.amount * (_rate(r.month) if r.currency == "USD" else 1) for r in rows.itertuples())
        self.assertEqual(_shown(text, "- taxes:"), round(expected))

    def test_a_balance_due_stays_in_its_systems_currency(self):
        owed = self.citizen.tax_returns[("US", 2027, next(iter(self.citizen.tax_returns))[1])].amount_owed
        self.assertIn(f"- this year's balance due, payable next April: ${owed:,.0f}", self.citizen.explain(2027))

    def test_the_bills_add_up_to_what_paid_them(self):
        text = self.citizen.explain(2027)
        bills = text.split("## Bills")[1].split("##")[0]
        total = sum(float(x.replace(",", "")) for x in re.findall(r": CA\$([\d,]+)", bills))
        rows = self.citizen.ledger
        rows = rows[rows["year"] == 2027]
        accrued = rows[rows["from_account"].fillna("").str.startswith("TaxDue:") & rows["to_account"].isna()]
        settled = rows[(rows["kind"] == "tax") & rows["to_account"].fillna("").str.startswith("TaxDue:")]

        def value(frame):
            return sum(r.amount * (_rate(r.month) if r.currency == "USD" else 1) for r in frame.itertuples())

        cash = _shown(text, "- from cash on hand")
        self.assertAlmostEqual(cash, total - value(accrued) + value(settled), delta=3)

    def test_real_terms_and_a_saved_result_convert_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            loaded = RunResult.load(self.citizen.to_csv(tmp))
        real = self.citizen.real_terms()
        with tempfile.TemporaryDirectory() as tmp:
            loaded_real = RunResult.load(real.to_csv(tmp))
        self.assertEqual(loaded.explain(2027), self.citizen.explain(2027))
        self.assertEqual(loaded_real.explain(2027), real.explain(2027))
        nominal, start_year = (_shown(r.explain(2027), "- taxes:") for r in (self.citizen, real))
        self.assertAlmostEqual(start_year, nominal / self.citizen.deflators[2027], delta=1)

    def test_a_saved_result_without_rates_says_so(self):
        saved = RunResult(
            ledger=self.plain.ledger,
            events=self.plain.events,
            model_frame=self.plain.model_frame,
            spec=self.plain.spec,
        )
        self.assertIn("no exchange rates", saved.explain(2027))
        self.assertNotIn("no exchange rates", self.plain.explain(2027))


class TestUSTaxColumns(unittest.TestCase):
    def test_the_us_columns_are_in_the_reporting_currency(self):
        result = quiet_run(us_citizen())
        frame = result.model_frame.set_index("Year")
        for (year, _), tax_return in result.tax_returns.items():
            rate = _rate(12, year)
            for column, amount in (
                ("Taxes", tax_return.total_tax),
                ("Federal Taxes", tax_return.federal_tax),
                ("AGI", tax_return.agi),
                ("Taxable Income", tax_return.taxable_income),
            ):
                with self.subTest(year=year, column=column):
                    self.assertAlmostEqual(frame.loc[year, column], amount * rate, places=2)
        tax = frame.loc[2026]
        # 2026 has one rate all year, so the neutral column (at the year's average) is both countries' tax exactly.
        canadian = result.tax_returns.results[next(k for k in result.tax_returns.results if k[:2] == ("CA", 2026))]
        self.assertAlmostEqual(tax["Income Tax"], tax["Taxes"] + canadian.total - canadian.payroll_employee, places=2)

    def test_a_couples_us_columns_are_too(self):
        data = us_citizen(end_year=2026)
        spouse = {**data["people"][0], "id": "sam", "name": "Sam"}
        spouse["accounts"] = [
            {"kind": "bank", "id": "bank2", "company": "Community Bank", "balance": 9000, "interest_pct": 1}
        ]
        spouse["jobs"] = [{"id": "job2", "company": "Example Books", "salary_annual": 60000}]
        data["people"].append(spouse)
        data["relationships"] = {"marriages": [{"spouses": ["pat", "sam"]}]}
        result = quiet_run(data)
        (tax_return,) = result.tax_returns.values()
        self.assertEqual(len(tax_return.member_names), 2)
        frame = result.model_frame.set_index("Year").loc[2026]
        for column, amount in (
            ("Taxes", tax_return.total_tax),
            ("Federal Taxes", tax_return.federal_tax),
            ("AGI", tax_return.agi),
            ("Taxable Income", tax_return.taxable_income),
        ):
            with self.subTest(column=column):
                self.assertAlmostEqual(frame[column], amount * 1.4, places=2)


class TestExplainText(unittest.TestCase):
    def test_no_negative_zero(self):
        ledger = pd.DataFrame(
            [
                {"year": 2026, "month": 1, "kind": "growth", "amount": -0.2, "to_account": "BankAccount:1"},
                {"year": 2026, "month": 1, "kind": "spending", "amount": 0.7, "from_account": "BankAccount:1"},
            ]
        ).reindex(columns=["year", "month", "kind", "amount", "from_account", "to_account", "source", "sink", "cause",
                           "agent_id", "from_name", "to_name"]).astype({"cause": object, "from_name": object})  # fmt: skip
        result = RunResult(ledger=ledger, model_frame=pd.DataFrame({"Year": [2026]}))
        text = result.explain(2026)
        self.assertIn("- growth (): $0", text)
        self.assertIn("$1", text)
        for spec in (ontario(), us_citizen()):
            result = quiet_run(spec)
            for year in result.years:
                self.assertNotRegex(result.explain(year), r"-\D{0,3}0(\.0+)?(?![\d.,]*\d)")

    def test_a_us_citizen_abroad_has_no_empty_region(self):
        text = quiet_run(us_citizen()).explain(2026)
        self.assertIn("### Pat (single)\n", text)


if __name__ == "__main__":
    unittest.main()
