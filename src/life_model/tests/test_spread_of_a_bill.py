# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A bill paid from a bank in another currency with an exchange spread (``economy.fx.cost_pct``): the bill is what was
owed, and the spread is a cost of its own, as it is for a transfer. So ``explain`` and the frame name the same amounts."""

import re
import unittest
import warnings

from .. import api
from ..account.bank import BankAccount
from ..invariants import InvariantWarning
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .ontario_households import quiet_run, two_currencies
from .stub_countries import register_stub_countries, stub_fx_config


def _household() -> dict:
    """An Ontario resident with little cash in Canadian dollars, who pays from a bank in U.S. dollars at a 1% spread."""
    data = two_currencies(end_year=2027)
    data["economy"]["fx"]["cost_pct"] = 1
    person = data["people"][0]
    person["accounts"][0]["balance"] = 100
    person["accounts"][2]["balance"] = 90000
    person["jobs"][0]["salary_annual"] = 30000
    loan = {"kind": "car", "id": "car", "name": "Example loan", "original_amount": 20000, "balance": 20000}
    person["debts"] = [{**loan, "rate_pct": 6, "term_years": 5}]
    person["giving"] = [{"kind": "donation", "charity": "Example Charity", "amount_annual": 5000}]
    return data


class TestSpreadOfABill(unittest.TestCase):
    def setUp(self):
        self.result = quiet_run(_household(), seed=1)
        self.frame = self.result.model_frame.set_index("Year")

    def _line(self, text: str, start: str) -> float:
        found = re.search(rf"^- {re.escape(start)}: CA\$([\d,]+)", text, re.MULTILINE)
        self.assertIsNotNone(found, start)
        return float(found.group(1).replace(",", ""))

    def test_explain_and_the_frame_agree(self):
        for year in (2026, 2027):
            text = self.result.explain(year)
            for start, column in (
                ("spending: living expenses", "Spending"),
                ("debt service: interest: Example loan", "Interest Paid"),
                ("gift: Example Charity", "Charity"),
            ):
                with self.subTest(year=year, column=column):
                    self.assertAlmostEqual(self._line(text, start), self.frame.loc[year, column], delta=0.51)
            self.assertGreater(self._line(text, "fx cost: fx spread"), 0)

    def test_the_spread_is_one_percent_of_what_was_converted(self):
        """What the U.S. dollar bank paid out in bills, less the spread, converts into the bills it covered."""
        ledger = self.result.ledger
        bills = ledger[ledger["from_account"].fillna("").str.startswith("BankAccount") & ledger["to_account"].isna()]
        dollars = bills[(bills["currency"] == "USD") & (bills["year"] == 2026)]
        spread = dollars[dollars["kind"] == "fx_cost"]["amount"].sum()
        self.assertGreater(spread, 0)
        self.assertAlmostEqual(spread, dollars["amount"].sum() / 100, places=6)

    def test_money_is_conserved(self):
        self.assertTrue(all(record.ok() for record in self.result.conservation()))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            api.run(_household(), seed=1, checks="warn")
        self.assertEqual([str(w.message) for w in caught if issubclass(w.category, InvariantWarning)], [])

    def test_without_a_spread_there_is_no_such_entry(self):
        data = _household()
        data["economy"]["fx"]["cost_pct"] = 0
        self.assertNotIn("fx_cost", set(quiet_run(data, seed=1).ledger["kind"]))


class TestRefunds(unittest.TestCase):
    """Ann lives in ZZ (4 ZZD a dollar, 1% spread) and has only a bank in dollars."""

    def setUp(self):
        register_stub_countries(self)
        config = stub_fx_config()
        config.apply_scenario("spread", {"economy": {"fx": {"cost_pct": 1.0}}})
        self.model = LifeModel(start_year=2026, end_year=2026, seed=1, config=config)
        self.ann = Person(Family(self.model), "Ann", 40, 65, Spending(self.model, base_annual=0), country="ZZ")
        self.bank = BankAccount(self.ann, company="Bank", balance=10_000, interest_pct=0, currency="USD")

    def _posted(self, *amounts: float) -> dict[str, float]:
        """Pay (or be paid) bill lines in ZZD, and add up what the ledger has by kind, in dollars."""
        from ..people.payment_unit import BillLine, PaymentUnit

        lines = [BillLine(a, FlowKind.TAX, self.ann, "tax", sink="ZZ", currency="ZZD") for a in amounts]
        before = self.bank.balance
        unit = PaymentUnit([self.ann])
        unit._pay_lines_converting(lines, "pay", "unpaid", raise_cash=False)
        found: dict[str, float] = {}
        for entry in self.model.ledger:
            self.assertEqual(entry.currency, "USD")
            found[str(entry.kind)] = found.get(str(entry.kind), 0.0) + entry.amount
        self.assertAlmostEqual(before - self.bank.balance, sum(found.values()), places=6)
        return found

    def test_a_payment_outside_the_bills(self):
        """A closing cost of 4,000 ZZD, and a gift of as much: $1,000 each, and 1/99 of it."""
        from ..people.payment_unit import PaymentUnit

        PaymentUnit([self.ann]).pay_from_banks(4_000, currency="ZZD", kind=FlowKind.HOUSING, cause="closing")
        self.ann.deduct_from_bank_accounts(4_000, kind=FlowKind.GIFT, sink="Charity")
        entries = [(str(e.kind), round(e.amount, 6)) for e in self.model.ledger]
        spread = ("fx_cost", round(1_000 / 99, 6))
        self.assertEqual(entries, [("housing", 1_000), spread, ("gift", 1_000), spread])
        self.assertAlmostEqual(self.bank.balance, 10_000 - 2_000 / 0.99, places=6)

    def test_a_refund_arrives_less_the_spread(self):
        found = self._posted(-4_000)
        self.assertAlmostEqual(found["tax"], -1_000, places=6)
        self.assertAlmostEqual(found["fx_cost"], 10, places=6)

    def test_a_charge_less_a_refund(self):
        """4,000 less 1,000 ZZD: 3,000 are converted, $750 and 1/99 of it."""
        found = self._posted(4_000, -1_000)
        self.assertAlmostEqual(found["tax"], 750, places=6)
        self.assertAlmostEqual(found["fx_cost"], 750 / 99, places=6)


if __name__ == "__main__":
    unittest.main()
