# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Neutral outputs: the model frame's neutral columns, the country column registry, the per-system
``tax_returns`` keys, ``explain()``'s per-system paragraphs and settlement months, and money sums converted into
the reporting currency.

Worksheet
=========

**A ZY resident with a ZZ pension** (``test_tax_stub_systems``: 48,000 ZZD a year from ZZ, 12,000 ZYD from ZY;
fixed rates 4 ZZD and 8 ZYD per USD):

* 2026: ZZ levies 7,200 ZZD (= 1,800 USD); ZY 30,400 ZYD less a 14,400 ZYD credit = 16,000 ZYD (= 2,000 USD).
  ``Income Tax`` = 1,800 + 2,000 = **3,800**, ``Foreign Tax Credit`` = 14,400 / 8 = **1,800**, ``Payroll
  Contributions`` **0**.
* 2027: ZY's tax is 16,355.93 ZYD (March's pension at 2.5, ZZ's tax at 2027's average rate):
  ``Income Tax`` = 1,800 + 16,355.93 / 8 = **3,844.49**.

**A Paystub resident** (``test_tax_payments_per_system``: 120,000 ZZD of wages, a 10% income tax and a 5% pension
contribution up to 40,000 ZZD of wages; 4 ZZD per USD, 5 in June and July 2026):

* the pension contribution, 2,000 ZZD withheld January to April at 4: ``Payroll Contributions`` = **500**;
* the income tax, 12,000 ZZD, at 2026's average rate (10 months at 1/4 and 2 at 1/5: 2.9 / 12):
  ``Income Tax`` = **2,900**.

**Alex in Texas with a ZZD bank** (``stub_currency_household``): December 2026's rate is 4, so ``Bank Balance`` is
the dollar bank plus the ZZD bank / 4.
"""

import json
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

from ..api import example_spec as load_example
from ..frame_columns import NEUTRAL_COLUMNS, column_country, country_columns, neutral_frame
from ..results import RunResult
from ..spec import build_model
from ..tools import (
    EVERY_COUNTRY_TOOLS,
    TOOL_COUNTRIES,
    UnsupportedJurisdictionError,
    jurisdictions,
    require_tool,
    supported_tools,
    tool_countries,
)
from .stub_currency_household import stub_household
from .test_tax_payments_per_system import PaystubSystem
from .test_tax_payments_per_system import _run as paystub_run
from .test_tax_stub_systems import ZY_2027, _household

NEUTRAL = [c.title for c in NEUTRAL_COLUMNS]


def _us_result(name: str = "married_homeowners"):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(load_example(name), seed=1)
        return model, model.run()


class TestUSShapeIsUnchanged(unittest.TestCase):
    def test_a_us_model_writes_no_neutral_column_but_keeps_them_in_memory(self):
        model, result = _us_result()
        self.assertFalse(model.multi_country or model.multi_currency)
        self.assertEqual(list(model.countries), ["US"])
        self.assertFalse(set(NEUTRAL) & set(result.model_frame.columns))
        self.assertFalse(set(NEUTRAL) & set(result.money_columns))
        neutral = result.neutral_frame
        self.assertEqual(list(neutral.columns), ["Year", *NEUTRAL])
        self.assertEqual(neutral["Year"].tolist(), result.model_frame["Year"].tolist())
        self.assertNotIn("tax_results", result._meta())

    def test_the_us_neutral_columns_add_up_from_the_us_columns(self):
        for name in ("married_homeowners", "retiree_couple", "self_employed"):
            with self.subTest(name):
                _, result = _us_result(name)
                frame = result.model_frame.set_index("Year")
                neutral = result.neutral_frame.set_index("Year")
                for year in frame.index:
                    row, n = frame.loc[year], neutral.loc[year]
                    self.assertAlmostEqual(
                        n["Income Tax"], row["Taxes"] - row["SS Taxes"] - row["Medicare Taxes"], delta=0.02
                    )
                    self.assertAlmostEqual(
                        n["Payroll Contributions"], row["SS Taxes"] + row["Medicare Taxes"], delta=0.02
                    )
                    self.assertEqual(n["Foreign Tax Credit"], 0.0)
                    registered = (
                        row["401k Balance"]
                        + row["Traditional IRA Balance"]
                        + row["Roth IRA Balance"]
                        + row["HSA Balance"]
                        + row["Inherited IRA Balance"]
                    )
                    self.assertAlmostEqual(n["Tax-Deferred Balance"] + n["Tax-Free Balance"], registered, delta=0.02)

    def test_a_401ks_roth_bucket_is_tax_free(self):
        from ..account.job401k import Job401kAccount
        from ..frame_columns import class_balances

        model, _ = _us_result("married_homeowners")
        (account, *_) = [a for a in model.agents if isinstance(a, Job401kAccount)]
        account.roth_balance += 1000.0
        parts = class_balances(account, model.year)
        self.assertEqual(parts["tax_free_earnings"], account.roth_balance)
        self.assertEqual(parts["tax_deferred"], account.pretax_balance + account.after_tax_balance)

    def test_the_us_registers_every_us_column_under_its_name(self):
        _, result = _us_result()
        us = country_columns("US")
        self.assertIn("401k Balance", us)
        self.assertIn("Federal Taxes", us)
        self.assertTrue(set(us) <= set(result.model_frame.columns))
        self.assertEqual(column_country("Medicare Taxes"), "US")
        self.assertIsNone(column_country("Bank Balance"))
        self.assertIsNone(column_country("Income Tax"))

    def test_us_returns_keep_their_keys_and_answer_by_system(self):
        _, result = _us_result()
        returns = result.tax_returns
        (key,) = [k for k in returns if k[0] == 2030]
        self.assertIs(returns[("US", *key)], returns[key])
        self.assertIn(("US", *key), returns)
        self.assertNotIn(("ZZ", *key), returns)
        self.assertEqual(returns.system_keys()[0], ("US", *min(returns)))
        neutral = returns.result(("US", *key))
        self.assertEqual((neutral.system, neutral.currency), ("US", "USD"))
        self.assertIs(neutral.detail, returns[key])
        self.assertAlmostEqual(neutral.total, returns[key].total_tax, places=6)
        self.assertEqual(returns.results, {})


class TestTwoSystems(unittest.TestCase):
    def setUp(self):
        self.model, self.person, *_ = _household(self, "ZY", zz_pension=48000.0, zy_pension=12000.0)
        self.result = self.model.result()

    def test_neutral_columns_are_written_in_the_reporting_currency(self):
        self.assertTrue(self.model.multi_country)
        frame = self.result.model_frame.set_index("Year")
        self.assertAlmostEqual(frame.loc[2026, "Income Tax"], 3800.0, places=6)
        self.assertAlmostEqual(frame.loc[2027, "Income Tax"], 1800.0 + ZY_2027 / 8, places=6)
        self.assertAlmostEqual(frame.loc[2027, "Income Tax"], 3844.49, places=2)
        self.assertAlmostEqual(frame.loc[2026, "Foreign Tax Credit"], 1800.0, places=6)
        self.assertEqual(frame.loc[2026, "Payroll Contributions"], 0.0)
        self.assertTrue(set(NEUTRAL) <= set(self.result.money_columns))
        self.assertEqual(list(self.result.model_frame.columns)[-len(NEUTRAL) :], NEUTRAL)

    def test_returns_are_keyed_by_system(self):
        returns = self.result.tax_returns
        uid = self.person.unique_id
        self.assertEqual(len(returns), 0)  # no U.S. return: the two-part keys stay the U.S. view
        self.assertEqual(
            returns.system_keys(), [("ZY", 2026, uid), ("ZY", 2027, uid), ("ZZ", 2026, uid), ("ZZ", 2027, uid)]
        )
        self.assertIs(returns[("ZZ", 2026, uid)], returns.result(("ZZ", 2026, uid)).detail)
        self.assertAlmostEqual(returns.result(("ZY", 2026, uid)).total, 16000.0, places=6)
        self.assertEqual([s for s, _, _ in returns.results_for_year(2026)], ["ZZ", "ZY"])  # the coordinator's order

    def test_explain_has_a_paragraph_per_system_and_each_settlement_month(self):
        text = self.result.explain(2027)
        self.assertIn("### Rae (Zedland, ZZ)", text)
        self.assertIn("### Rae (Whyland, ZY)", text)
        self.assertLess(text.index("(Zedland, ZZ)"), text.index("(Whyland, ZY)"))
        self.assertIn("foreign tax credit Y$14,644 = Y$16,356", text)
        self.assertIn("settled in March 2028", text)
        self.assertIn("settled in May 2028", text)
        self.assertIn("- last year's Zedland balance due, paid in March: Z$7,200", text)
        self.assertIn("- this year's Whyland balance due, payable next May: Y$16,356", text)
        self.assertNotIn("April", text)
        for term in ("1040", "AGI", "federal"):
            self.assertNotIn(term, text)

    def test_the_results_round_trip_through_every_format(self):
        with tempfile.TemporaryDirectory() as directory:
            document = json.loads(self.result.to_json(Path(directory) / "result.json").read_text())
            self.assertEqual(len(document["tax_results"]), 4)
            self.assertIn("Income Tax", document["model_frame"][0])
            for writer in ("to_parquet", "to_csv"):
                out = Path(directory) / writer
                getattr(self.result, writer)(out)
                back = RunResult.load(out)
                self.assertEqual(back.tax_returns.system_keys(), self.result.tax_returns.system_keys())
                self.assertEqual(back.explain(2027), self.result.explain(2027))
                self.assertAlmostEqual(back.neutral_frame["Income Tax"].iloc[0], 3800.0, places=6)

    def test_real_terms_scales_every_systems_results(self):
        real = self.result.real_terms()
        key = ("ZY", 2027, self.person.unique_id)
        deflator = self.result.deflators[2027]
        self.assertAlmostEqual(real.tax_returns.result(key).total, ZY_2027 / deflator, places=6)
        income_tax = real.model_frame.set_index("Year").loc[2027, "Income Tax"]
        self.assertAlmostEqual(income_tax, (1800.0 + ZY_2027 / 8) / deflator, places=6)


class TestOneRecordForEverySystem(unittest.TestCase):
    """``tax_returns`` keeps every system's returns the same way; the pack that sets ``legacy_return_keys`` (the
    U.S.) also answers to the two-part keys."""

    def test_the_two_part_keys_belong_to_the_pack_that_asks_for_them(self):
        from .. import tax_returns
        from ..countries import get_country
        from ..tax.return_record import TaxReturns as old_path

        self.assertIs(old_path, tax_returns.TaxReturns)
        self.assertTrue(get_country("US").legacy_return_keys)
        self.assertEqual(tax_returns.legacy_return_system(), "US")
        with mock.patch("life_model.countries.known_countries", return_value=()):
            returns = tax_returns.TaxReturns({(2026, 1): "a record"})
            self.assertIsNone(tax_returns.legacy_return_system())
            self.assertEqual(returns.system_keys(), [])
            self.assertNotIn(("US", 2026, 1), returns)

    def test_every_systems_units_name_their_members(self):
        model, person, *_ = _household(self, "ZY", zz_pension=48000.0, zy_pension=12000.0)
        uid = person.unique_id
        units = model.tax_returns.units_for_year(2026)
        self.assertEqual(
            [(u.system, u.unit_id, u.member_ids, u.member_names) for u in units],
            [("ZZ", uid, (uid,), ("Rae",)), ("ZY", uid, (uid,), ("Rae",))],
        )
        self.assertEqual(model.result().tax_returns.units_for_year(2026), units)

    def test_the_us_units_come_from_its_returns(self):
        _, result = _us_result()
        (unit,) = result.tax_returns.units_for_year(2030)
        (tax_return,) = result.tax_returns.for_year(2030)
        self.assertEqual((unit.system, unit.unit_id), ("US", tax_return.unit_id))
        self.assertEqual((unit.member_ids, unit.member_names), (tax_return.member_ids, tax_return.member_names))


class TestPayrollWithheld(unittest.TestCase):
    def test_contributions_withheld_for_a_system_off_the_return_are_counted(self):
        model, *_ = paystub_run(self, PaystubSystem(withholding_pct=8.0))
        frame = neutral_frame(model).set_index("Year")
        self.assertAlmostEqual(frame.loc[2026, "Payroll Contributions"], 500.0, places=6)
        self.assertAlmostEqual(frame.loc[2026, "Income Tax"], 12000.0 * 2.9 / 12, places=6)


class TestMoneySumsConvert(unittest.TestCase):
    def test_a_foreign_bank_counts_at_decembers_rate(self):
        model, person, usd, zzd = stub_household(self, checks="off", end_year=2026)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = model.run()
        row = result.model_frame.set_index("Year").loc[2026]
        self.assertAlmostEqual(row["Bank Balance"], usd.balance + zzd.balance / 4.0, places=6)
        # A person's stats are kept in the reporting currency (the agent frame's Currency is the person's own).
        agents = result.agent_frame
        person_row = agents[agents["AgentID"] == person.unique_id].iloc[0]
        self.assertAlmostEqual(person_row["Bank Balance"], usd.balance + zzd.balance / 4.0, places=6)
        self.assertIn("Income Tax", result.model_frame.columns)  # two currencies: the neutral columns are written


class TestSupportedTools(unittest.TestCase):
    def test_a_us_household_is_supported_everywhere(self):
        model, _ = _us_result()
        self.assertEqual(supported_tools(model), frozenset(TOOL_COUNTRIES))
        self.assertEqual(set(jurisdictions(model)), {"US"})
        spec = load_example("married_homeowners")
        self.assertEqual(supported_tools(spec), frozenset(TOOL_COUNTRIES))
        require_tool("reconcile", spec)

    def test_another_jurisdiction_is_refused_by_the_us_only_tools(self):
        model, *_ = _household(self, "ZY", zz_pension=48000.0, run=False)
        self.assertEqual(supported_tools(model), frozenset({"run", "explain", "compare", "montecarlo", "validate"}))
        for tool in ("rl_env", "slm", "reconcile", "household_goldens"):
            with self.subTest(tool):
                with self.assertRaises(UnsupportedJurisdictionError) as caught:
                    require_tool(tool, model)
                message = str(caught.exception)
                self.assertNotIn("\n", message)
                self.assertIn("supports only US households", message)
                self.assertIn("ZY (Rae's residence)", message)
        with self.assertRaisesRegex(ValueError, "unknown tool"):
            require_tool("nope", model)

    def test_a_us_household_with_a_foreign_item_is_refused_too(self):
        from .stub_residence import register_stubland

        register_stubland(self)
        spec = load_example("married_homeowners").model_dump(mode="json")
        spec["people"][0]["accounts"].append({"kind": "bank", "balance": 1000, "country": "ZZ"})
        self.assertEqual(jurisdictions(spec)["ZZ"], f"{spec['people'][0]['name']}'s bank")
        self.assertNotIn("reconcile", supported_tools(spec))

    def test_reconcile_refuses_another_jurisdiction(self):
        from ..reconciliation import run_for_reconciliation
        from .spec_helpers import minimal, spec_of
        from .stub_residence import register_stubland

        register_stubland(self)
        spec = spec_of(minimal(country="ZZ", district="N"))
        with self.assertRaisesRegex(UnsupportedJurisdictionError, "reconcile supports only US households"):
            run_for_reconciliation(spec, 2026)

    def test_each_pack_declares_the_tools_that_support_it(self):
        table = tool_countries()
        self.assertEqual(TOOL_COUNTRIES, table)
        self.assertEqual([tool for tool, allowed in table.items() if allowed is None], list(EVERY_COUNTRY_TOOLS))
        us_only = {tool: allowed for tool, allowed in table.items() if allowed is not None}
        self.assertEqual(
            us_only, dict.fromkeys(("rl_env", "slm", "reconcile", "household_goldens", "dashboard"), frozenset({"US"}))
        )

    def test_a_pack_may_declare_a_tool_of_its_own(self):
        from .stub_countries import register_stub_countries

        register_stub_countries(self)
        self.assertEqual(tool_countries()["zz_statement"], frozenset({"ZZ"}))
        zz_only = {"people": [{"name": "Rae", "country": "ZZ"}]}
        self.assertEqual(supported_tools(zz_only), frozenset({*EVERY_COUNTRY_TOOLS, "zz_statement"}))
        require_tool("zz_statement", zz_only)
        with self.assertRaisesRegex(UnsupportedJurisdictionError, r"^the dashboard supports only US households"):
            require_tool("dashboard", zz_only)
        both = {"people": [{"name": "Rae", "country": "ZZ", "citizenship": ["US"]}]}
        self.assertEqual(supported_tools(both), frozenset(EVERY_COUNTRY_TOOLS))
        with self.assertRaisesRegex(UnsupportedJurisdictionError, r"^zz_statement supports only ZZ households"):
            require_tool("zz_statement", both)


class TestGoldensScriptGuard(unittest.TestCase):
    def test_the_script_refuses_a_golden_in_another_country(self):
        import importlib.util

        script = Path(__file__).resolve().parents[3] / "scripts" / "household_goldens.py"
        loaded = importlib.util.spec_from_file_location("household_goldens_guard", script)
        module = importlib.util.module_from_spec(loaded)
        loaded.loader.exec_module(module)
        module.check_jurisdictions("part_year_mover", 2026, {})  # a U.S. golden passes
        with tempfile.TemporaryDirectory() as directory:
            module.GOLDENS = Path(directory)
            for text, code in (
                ("people:\n- id: a\n  country: ZZ\n", "ZZ"),
                ("people:\n- id: a\n  citizenship: [US, ZY]\n", "ZY"),
                ("people:\n- id: a\n  citizenship:\n  - US\n  - ZZ\n", "ZZ"),
            ):
                with self.subTest(code=code):
                    (Path(directory) / "x_2026").mkdir(exist_ok=True)
                    (Path(directory) / "x_2026" / "spec.yaml").write_text(text)
                    with self.assertRaisesRegex(module.UnsupportedJurisdictionError, f"involves {code}$"):
                        module.check_jurisdictions("x", 2026, {})


if __name__ == "__main__":
    unittest.main()
