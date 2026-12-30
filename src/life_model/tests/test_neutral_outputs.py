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
from ..model import LifeModel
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
        from ..countries.us.agents.job401k import Job401kAccount
        from ..frame_columns import class_balances

        model, _ = _us_result("married_homeowners")
        (account, *_) = [a for a in model.agents if isinstance(a, Job401kAccount)]
        account.roth_balance += 1000.0
        parts = class_balances(account, model.year)
        self.assertEqual(parts["tax_free_earnings"], account.roth_balance)
        self.assertEqual(parts["tax_deferred"], account.pretax_balance + account.after_tax_balance)

    def test_the_us_registers_every_us_column_under_its_name(self):
        _, result = _us_result()
        us = [column.title for column in country_columns("US")]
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
        # The neutral columns, then the involved countries' own captured columns (ZY's resident count).
        self.assertEqual(list(self.result.model_frame.columns)[-len(NEUTRAL) - 1 :], [*NEUTRAL, "ZY Residents"])
        self.assertEqual(frame.loc[2026, "ZY Residents"], 1)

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


#: Every model-frame stat column with the U.S. pack registered, in frame order (``STATS`` then ``EXTRA_STATS``).
FRAME_ORDER = [
    "Income", "Bank Balance", "Brokerage Balance", "401k Balance", "Useable Balance", "Debt", "Taxes", "Spending",
    "401k Contrib", "401k Match", "RMDs", "Housing", "Interest Paid", "SS Income", "Charity",
    "Federal Taxes", "State Taxes", "SS Taxes", "Medicare Taxes", "Life Ins Premiums", "Life Ins Cash Value",
    "Death Benefits", "Medical Costs", "Dependent Costs", "Pension Income", "NIIT", "Capital Gains", "Stock Vested",
    "Stock Unvested", "Itemized Deductions", "Credits", "Penalties", "Net Worth", "Traditional IRA Balance",
    "Roth IRA Balance", "HSA Balance", "529 Balance", "Fixed Income Balance", "Inherited IRA Balance",
    "Cash Reserve Balance", "Annuity Balance", "DAF Balance", "Trust Balance", "Home Value", "Home Equity",
    "Mortgage Principal", "AGI", "Taxable Income", "Marginal Rate", "Standard Deduction Taken", "Forced Sales",
    "Pre-tax Withdrawals",
]  # fmt: skip


class TestFrameByInvolvement(unittest.TestCase):
    """A country's columns are in a model's frames only when the model involves it; the neutral columns unless every
    involved country's own columns replace them (the U.S.), and always with more than one currency."""

    def test_the_us_columns_keep_their_places(self):
        from ..countries.us.frame import US_FRAME_COLUMNS
        from ..model import LifeModel

        self.assertEqual([s.title for s in LifeModel.STATS], FRAME_ORDER[:15])
        self.assertEqual([s.title for s in LifeModel.EXTRA_STATS], FRAME_ORDER[15:])
        self.assertEqual(tuple(c.title for c in country_columns("US")), US_FRAME_COLUMNS)
        self.assertTrue(all(c.stat is not None and c.country == "US" for c in country_columns("US")))
        core = {s.title for s in (*LifeModel.CORE_STATS, *LifeModel.CORE_EXTRA_STATS)}
        self.assertFalse(core & set(US_FRAME_COLUMNS))
        _, result = _us_result()
        self.assertEqual(list(result.model_frame.columns), ["Year", *FRAME_ORDER])

    def _zz_model(self, reporting: str) -> LifeModel:
        """A ZZ resident with a ZZD bank and a job, run 2026-2027 (reporting in USD: two currencies)."""
        from ..account.bank import BankAccount
        from ..people.family import Family
        from ..people.person import Person, Spending
        from ..work.job import Job, Salary
        from .stub_countries import register_stub_countries, stub_fx_config

        register_stub_countries(self)
        model = LifeModel(
            start_year=2026,
            end_year=2027,
            seed=1,
            checks="strict",
            config=stub_fx_config(),
            reporting_currency=reporting,
        )
        rae = Person(Family(model), "Rae", 50, 65, Spending(model, base_annual=20000), country="ZZ")
        BankAccount(rae, company="ZZ Bank", balance=50000, interest_pct=0.0, currency="ZZD")
        Job(rae, company="ZZ Co", salary=Salary(model, base_annual=60000))
        return model

    def test_a_zz_model_writes_the_neutral_columns_and_no_us_column(self):
        from ..countries.us.frame import US_FRAME_COLUMNS

        for reporting in ("ZZD", "USD"):
            with self.subTest(reporting):
                model = self._zz_model(reporting)
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    result = model.run()
                self.assertEqual((list(model.countries), model.multi_currency), (["ZZ"], reporting == "USD"))
                expected = [t for t in FRAME_ORDER if t not in US_FRAME_COLUMNS]
                self.assertEqual(list(result.model_frame.columns), ["Year", *expected, *NEUTRAL])
                for frame in (result.agent_frame, result.model_frame):
                    self.assertFalse(set(US_FRAME_COLUMNS) & set(frame.columns))
                self.assertFalse(set(US_FRAME_COLUMNS) & set(result.money_columns))
                self.assertEqual([s.title for s in (*model.STATS, *model.EXTRA_STATS)], expected)
                self.assertGreater(result.model_frame["Income Tax"].iloc[0], 0)
                self.doCleanups()

    def test_a_us_model_with_another_country_keeps_every_column(self):
        from ..people.person import Person, Spending

        model = self._zz_model("USD")
        (rae,) = [agent for agent in model.agents if isinstance(agent, Person)]
        Person(
            rae.family, "Sam", 50, 65, Spending(model, base_annual=0), country="ZZ", citizenships=["US"]
        )  # a U.S. citizen abroad: the model involves the U.S. too
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = model.run()
        self.assertEqual(set(model.countries), {"ZZ", "US"})
        self.assertEqual(list(result.model_frame.columns), ["Year", *FRAME_ORDER, *NEUTRAL])

    def test_a_column_is_placed_after_the_column_it_names(self):
        from ..frame_columns import FrameColumn, _place
        from ..model import MoneyStat

        def column(title, after, country, default=False):
            stat = MoneyStat(f"stat_{title.lower()}", title, country=country)
            return FrameColumn.of_stat(stat, after=after, default_column=default)

        core = [MoneyStat("stat_a", "A"), MoneyStat("stat_b", "B")]
        extra = [MoneyStat("stat_c", "C")]
        columns = [
            column("X1", "A", "XA", default=True),
            column("X2", "X1", "XA", default=True),
            column("X3", "B", "XA"),  # follows the last default column: first of the extra ones
            column("Y1", "A", "XB", default=True),  # after XA's columns placed after A
            column("Y2", "nowhere", "XB"),  # unknown: last
        ]
        stats, extras = _place(core, extra, columns)
        self.assertEqual([s.title for s in stats], ["A", "X1", "X2", "Y1", "B"])
        self.assertEqual([s.title for s in extras], ["X3", "C", "Y2"])

    def test_an_agent_with_an_unknown_stat_fails_when_built(self):
        from ..model import LifeModelAgent

        class Odd(LifeModelAgent):
            STATS_OWNED = frozenset({"stat_nowhere"})

        with self.assertRaisesRegex(TypeError, "Odd.STATS_OWNED names unknown model stats: \\['stat_nowhere'\\]"):
            Odd(LifeModel(start_year=2026, end_year=2026))


class TestCountryStatOwners(unittest.TestCase):
    """A country's stat column names the neutral agent classes that report it, which own its stat while the country
    is registered."""

    def test_the_neutral_agents_declare_only_core_stats(self):
        import ast
        import inspect

        from ..account.bank import BankAccount
        from ..people.person import Person
        from ..work.job import Job

        core = {stat.name for stat in (*LifeModel.CORE_STATS, *LifeModel.CORE_EXTRA_STATS)}
        for cls in (Person, Job, BankAccount):
            with self.subTest(cls.__name__):
                tree = ast.parse(inspect.getsource(cls))
                declared = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == [
                        "STATS_OWNED"
                    ]:
                        declared |= {c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant)}
                self.assertLessEqual(declared, core)
                owned = {c.stat.name for c in country_columns("US") if cls.__name__ in c.owners}
                self.assertTrue(owned)
                self.assertEqual(cls.STATS_OWNED, frozenset(declared | owned))

    def test_the_us_columns_name_their_owners(self):
        owners = {c.stat.name: c.owners for c in country_columns("US") if c.owners}
        self.assertEqual(owners["stat_agi"], ("Person",))
        self.assertEqual(owners["stat_retirement_match"], ("Job",))
        self.assertEqual(owners["stat_useable_balance"], ("BankAccount",))
        self.assertNotIn("stat_401k_balance", owners)  # the U.S. 401(k) class declares it

    def test_a_registered_country_adds_its_stats_to_the_classes_it_names(self):
        import dataclasses

        from ..countries import register_country, unregister_country
        from ..frame_columns import FrameColumn, reports_country_stats
        from ..model import LifeModelAgent, MoneyStat
        from .stub_countries import zz_country

        class Reporter(LifeModelAgent):
            STATS_OWNED = frozenset({"stat_money_spent"})

        class EarlyReporter(Reporter):
            pass

        reports_country_stats(Reporter)
        columns = (
            FrameColumn.of_stat(MoneyStat("stat_zz_levy", "ZZ Levy", country="ZZ"), owners=("Reporter",)),
            FrameColumn.of_stat(MoneyStat("stat_zz_other", "ZZ Other", country="ZZ"), owners=("Elsewhere",)),
        )
        register_country(dataclasses.replace(zz_country(), frame_columns=columns), test_only=True)
        self.addCleanup(unregister_country, "ZZ")

        class LateReporter(Reporter):
            pass

        for cls in (Reporter, EarlyReporter, LateReporter):
            self.assertEqual(cls.STATS_OWNED, frozenset({"stat_money_spent", "stat_zz_levy"}), cls.__name__)
        agent = LateReporter(LifeModel(start_year=2026, end_year=2026))
        self.assertEqual(agent.stat_zz_levy, 0)


class TestExplainThroughThePacks(unittest.TestCase):
    """``explain()`` names the reporting currency's unit and asks each return's tax system for its section."""

    def test_a_zzd_model_reads_in_zzd(self):
        model = TestFrameByInvolvement._zz_model(self, "ZZD")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = model.run()
        text = result.explain(2026)
        self.assertIn("All amounts in nominal ZZD.", text)
        self.assertIn("All amounts in start-year ZZD.", result.real_terms().explain(2026))
        self.assertIn("### Rae (Zedland, ZZ)", text)
        self.assertNotRegex(text, r"dollars|(?<![A-Z])\$")
        self.assertIn("nominal ZZD)", repr(result))

    def test_each_system_writes_its_own_section(self):
        from .stub_countries.zy import ZYTaxSystem

        model, *_ = _household(self, "ZY", zz_pension=48000.0, zy_pension=12000.0, run=False)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = model.run()
        default = result.explain(2027)

        def section(system, result, names):
            return [f"### {names}: the {system.country} return", f"- total {result.total:,.0f} {result.currency}"]

        with mock.patch.object(ZYTaxSystem, "explain_section", section):
            text = result.explain(2027)
        self.assertIn("### Rae: the ZY return\n- total ", text)
        self.assertIn("### Rae (Zedland, ZZ)", text)
        self.assertNotIn("(Whyland, ZY)", text)
        self.assertIn("(Whyland, ZY)", default)

    def test_the_us_section_is_the_us_systems(self):
        from ..countries import get_country

        _, result = _us_result()
        (tax_return,) = result.tax_returns.for_year(2030)
        names = ", ".join(tax_return.member_names)
        lines = get_country("US").tax_system.explain_section(tax_return.neutral_result(), names)
        self.assertEqual(lines[0], f"### {names} (married filing jointly, {tax_return.state})")
        self.assertIn("\n".join(lines), result.explain(2030))

    def test_an_unregistered_system_gets_the_neutral_paragraph(self):
        from ..tax_system import TaxResult, neutral_explain_section

        result = TaxResult(system="QQ", year=2026, currency="USD", total=100.0, balance_due=100.0)
        lines = neutral_explain_section(result, "Ann", country_name="QQ", settlement_month=None)
        self.assertEqual(lines[0], "### Ann (QQ, QQ)")
        self.assertIn("balance due $100, settled in its settlement month 2027", lines[-1])


class TestOneRecordForEverySystem(unittest.TestCase):
    """``tax_returns`` keeps every system's returns the same way; the pack that sets ``legacy_return_keys`` (the
    U.S.) also answers to the two-part keys."""

    def test_the_two_part_keys_belong_to_the_pack_that_asks_for_them(self):
        from .. import tax_returns
        from ..countries import get_country
        from ..countries.us.tax.return_record import TaxReturns as old_path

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
        for tool in ("reconcile", "household_goldens"):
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
        from ..countries.us.reconcile.reconciliation import run_for_reconciliation
        from .spec_helpers import minimal, spec_of
        from .stub_residence import register_stubland

        register_stubland(self)
        spec = spec_of(minimal(residency=[{"country": "ZZ", "district": "N"}]))
        with self.assertRaisesRegex(UnsupportedJurisdictionError, "reconcile supports only US households"):
            run_for_reconciliation(spec, 2026)

    def test_each_pack_declares_the_tools_that_support_it(self):
        table = tool_countries()
        self.assertEqual(TOOL_COUNTRIES, table)
        self.assertEqual([tool for tool, allowed in table.items() if allowed is None], list(EVERY_COUNTRY_TOOLS))
        us_only = {tool: allowed for tool, allowed in table.items() if allowed is not None}
        self.assertEqual(us_only, dict.fromkeys(("reconcile", "household_goldens"), frozenset({"US"})))

    def test_a_pack_may_declare_a_tool_of_its_own(self):
        from .stub_countries import register_stub_countries

        register_stub_countries(self)
        self.assertEqual(tool_countries()["zz_statement"], frozenset({"ZZ"}))
        zz_only = {"people": [{"name": "Rae", "residency": [{"country": "ZZ"}]}]}
        self.assertEqual(supported_tools(zz_only), frozenset({*EVERY_COUNTRY_TOOLS, "zz_statement"}))
        require_tool("zz_statement", zz_only)
        with self.assertRaisesRegex(
            UnsupportedJurisdictionError, r"^the household goldens script supports only US households"
        ):
            require_tool("household_goldens", zz_only)
        both = {"people": [{"name": "Rae", "residency": [{"country": "ZZ"}], "citizenship": ["US"]}]}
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
