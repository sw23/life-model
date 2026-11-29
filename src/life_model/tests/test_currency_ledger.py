# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Currency on the ledger, the balance sheet and the conservation checks (Plan 36.6, 36-D5 and D6)."""

import ast
import json
import tempfile
import unittest
import warnings
from pathlib import Path

from .. import checks
from ..account.bank import BankAccount
from ..invariants import InvariantWarning, check_model
from ..ledger import (
    FX_KINDS,
    LEDGER_COLUMNS,
    LEDGER_CURRENCY_COLUMNS,
    FlowKind,
    account_label,
    fx_label,
    household_balance_sheet,
)
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import move_from_bank
from ..tax.income import IncomeEntry, IncomeType
from .stub_currency_household import stub_household

PACKAGE = Path(__file__).resolve().parents[1]


def _json(result) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "result.json"
        result.to_json(path)
        return json.loads(path.read_text(encoding="utf-8"))


def _us_model() -> tuple[LifeModel, Person, BankAccount, BankAccount]:
    model = LifeModel(start_year=2026, end_year=2026, seed=1)
    person = Person(Family(model), "Alex", 40, 65, Spending(model, base_annual=1000), state="TX")
    return model, person, BankAccount(person, company="A", balance=500), BankAccount(person, company="B")


class TestOneCurrency(unittest.TestCase):
    def test_a_transfer_is_the_single_entry_it_always_was(self):
        model, person, a, b = _us_model()
        model.step()
        before = len(model.ledger)
        a.withdraw(100)
        self.assertEqual(model.ledger.post_transfer(100, a, b, FlowKind.TRANSFER, agent=person), 100)
        b.deposit(100)
        (entry,) = model.ledger.between(before)
        self.assertEqual((entry.kind, entry.amount, entry.currency), ("transfer", 100.0, "USD"))
        self.assertEqual((entry.from_account, entry.to_account), (account_label(a), account_label(b)))
        # One side None: a plain one-sided posting.
        model.ledger.post_transfer(5, a, None, FlowKind.SPENDING, sink="shop")
        self.assertEqual(model.ledger.entries[-1].sink, "shop")

    def test_nothing_currency_shaped_is_written(self):
        model, _person, _a, _b = _us_model()
        result = model.run()
        self.assertFalse(model.multi_currency)
        self.assertEqual(list(result.ledger.columns), list(LEDGER_COLUMNS))
        self.assertNotIn("Currency", result.agent_frame.columns)
        self.assertNotIn("currency", model.ledger.to_records()[0])
        self.assertFalse({e.kind for e in model.ledger} & FX_KINDS)
        self.assertNotIn("currency", _json(result)["ledger"][0])


class TestTwoCurrencies(unittest.TestCase):
    def test_a_transfer_posts_the_fx_legs(self):
        model, person, usd, zzd = stub_household(self, checks="off", cost_pct=1.0)
        model.step()  # now February 2026: 4 ZZD per USD
        start, zzd_before = len(model.ledger), zzd.balance
        move_from_bank(person, zzd, 1000.0, cause="move to Stubland", source_bank=usd)
        legs = [(e.kind, e.currency, round(e.amount, 6)) for e in model.ledger.between(start)]
        self.assertEqual(
            legs,
            [
                ("transfer", "USD", 1000.0),  # out of the dollar bank into the USD clearing account
                ("fx_conversion", "USD", 990.0),  # USD leaves the household...
                ("fx_conversion", "ZZD", 3960.0),  # ...and ZZD arrives, at 4 ZZD per USD
                ("fx_cost", "USD", 10.0),  # the 1% spread
                ("transfer", "ZZD", 3960.0),  # into the ZZD bank
            ],
        )
        entries = model.ledger.between(start)
        self.assertEqual(entries[0].to_account, fx_label("USD"))
        self.assertEqual(entries[-1].to_account, account_label(zzd))
        self.assertAlmostEqual(zzd.balance - zzd_before, 3960.0)

    def _run_with_a_transfer(self, **kwargs):
        model, person, usd, zzd = stub_household(self, **kwargs)
        while not model.is_finished:
            model.step()
            if (model.year, model.month) == (2026, 9):  # a driver's move between two months
                move_from_bank(person, zzd, 2000.0, cause="move to Stubland", source_bank=usd)
        return model, person, usd, zzd

    def test_the_household_runs_under_strict_checks(self):
        model, _person, _usd, _zzd = self._run_with_a_transfer(checks="strict", cost_pct=0.5)
        self.assertEqual(model.invariant_violations, [])
        self.assertTrue(model.multi_currency)

    def test_each_currency_conserves_on_its_own(self):
        model, _person, _usd, _zzd = self._run_with_a_transfer(checks="off")
        for currency in ("USD", "ZZD"):
            for monthly in (False, True):
                with self.subTest(currency=currency, monthly=monthly):
                    records = checks.conservation_records(model, currency=currency, monthly=monthly)
                    self.assertTrue(records)
                    self.assertEqual([r for r in records if not r.ok()], [])
        zzd_2026 = checks.conservation_records(model, currency="ZZD")[0]
        self.assertGreater(zzd_2026.closing_net_worth, 40000)  # in ZZD: interest plus the 8,000 ZZD moved in
        checks.assert_conservation(model)
        checks.assert_conservation(model, monthly=True)

    def test_the_reporting_currency_conserves_only_with_revaluation(self):
        model, _person, _usd, zzd = self._run_with_a_transfer(checks="off")
        label = account_label(zzd)
        revaluations = [e for e in model.ledger if e.kind == FlowKind.FX_REVALUATION.value]
        self.assertTrue(revaluations)
        self.assertTrue(all(e.currency == "USD" and e.to_account == label for e in revaluations))
        for record in checks.conservation_records(model):
            self.assertTrue(record.ok(), record)
        # Without the revaluation entries 2026 does not conserve in dollars: the rate moved 4 -> 5 -> 4.
        balances = model.balance_sheets[2026]
        entries = model.ledger.between(balances.ledger_start, balances.ledger_end)
        inflows, outflows = checks.flows(model, [e for e in entries if e.kind != FlowKind.FX_REVALUATION.value])
        residual = balances.closing.net_worth - balances.opening.net_worth - (inflows - outflows)
        revalued = sum(e.amount for e in entries if e.kind == FlowKind.FX_REVALUATION.value)
        self.assertGreater(abs(residual), checks.CONSERVATION_TOLERANCE)
        self.assertAlmostEqual(residual, revalued, places=4)
        # The month the rate moves (4 -> 5 ZZD per USD in June), the gap between May's close and June's open:
        may, june = model.month_balance_sheets[(2026, 5)], model.month_balance_sheets[(2026, 6)]
        (entry,) = model.ledger.between(may.ledger_end, june.ledger_start)
        self.assertEqual(entry.kind, FlowKind.FX_REVALUATION.value)
        moved = june.opening.net_worth - may.closing.net_worth
        self.assertAlmostEqual(moved, may.closing.lines[label] * (1 / 5 - 1 / 4), places=6)
        self.assertAlmostEqual(entry.amount, moved, places=6)

    def test_the_balance_sheet_by_currency(self):
        model, _person, usd, zzd = stub_household(self, checks="off")
        sheet = household_balance_sheet(model)
        parts = sheet.by_currency()
        self.assertEqual(set(parts), {"USD", "ZZD"})
        self.assertEqual(parts["ZZD"].lines, {account_label(zzd): 40000.0})
        self.assertEqual(parts["ZZD"].currency, "ZZD")
        self.assertAlmostEqual(sheet.net_worth, parts["USD"].net_worth + 40000.0 / 4.0)
        self.assertIn(account_label(usd), parts["USD"].lines)

    def test_outputs_gain_their_currency_fields(self):
        model, _person, _usd, zzd = stub_household(self, checks="off", end_year=2026)
        result = model.run()
        self.assertEqual(list(result.ledger.columns), list(LEDGER_CURRENCY_COLUMNS))
        self.assertEqual(set(result.ledger["currency"]), {"USD", "ZZD"})
        frame = result.agent_frame
        self.assertEqual(frame.loc[frame["AgentID"] == zzd.unique_id, "Currency"].iloc[0], "ZZD")
        self.assertIn("currency", _json(result)["ledger"][0])

    def test_currency_consistency_catches_a_bad_entry(self):
        model, person, usd, zzd = stub_household(self, checks="warn", end_year=2026)
        model.step()
        # Moving ZZD into the dollar bank without the helper: one entry joining two currencies.
        model.ledger.post(100.0, FlowKind.TRANSFER, from_account=zzd, to_account=usd, agent=person)
        zzd.withdraw(100.0)
        usd.deposit(25.0)
        # And an income entry recorded without a currency.
        person.income.append(IncomeEntry(IncomeType.ORDINARY, 1.0, source="mystery"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", InvariantWarning)
            model.run()
        found = [v for v in model.invariant_violations if v.invariant == "currency_consistency"]
        self.assertEqual(len(found), 2, found)
        self.assertIn("post_transfer", found[0].message)
        self.assertIn("mystery", found[1].message)
        self.assertEqual(check_model(model, only=["currency_consistency"])[0].message, found[0].message)


class TestPostTransferAudit(unittest.TestCase):
    def test_no_direct_post_names_two_accounts(self):
        """Every movement between two household accounts goes through ``ledger.post_transfer`` (which posts the
        FX legs across currencies); a direct ``post(..., from_account=..., to_account=...)`` would skip them."""
        offenders = []
        for path in sorted(PACKAGE.rglob("*.py")):
            if "tests" in path.parts or path.name == "ledger.py":
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "post":
                    names = {k.arg for k in node.keywords}
                    if {"from_account", "to_account"} <= names:
                        offenders.append(f"{path.relative_to(PACKAGE)}:{node.lineno}")
        self.assertEqual(offenders, [], "use ledger.post_transfer(amount, from_account, to_account, kind, ...)")


if __name__ == "__main__":
    unittest.main()
