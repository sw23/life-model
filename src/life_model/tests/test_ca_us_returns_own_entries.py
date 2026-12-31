# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the U.S. return of a citizen in Canada posts for itself is no U.S. income there: Canada has no U.S. tax on it to credit.

The entries are the netting of a capital loss (IRC §1211(b), §1212(b)) and a child's interest and dividends on Form 8814 (§1(g)(7)), which
Canada taxes, if at all, as the child's own."""

import unittest
from types import SimpleNamespace

import yaml

from ..api import build
from ..countries.us.cross_border import NO_SOURCE, USReturnAbroad
from ..countries.us.income_rules import CAPITAL_LOSS_CARRYFORWARD_SOURCE, CAPITAL_LOSS_NETTING_SOURCE
from ..tax.income import IncomeEntry, IncomeType
from .test_ca_us_citizen_december_sale import citizen, fund

LONG, SHORT = IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN


def child(**income) -> dict:
    return {
        "id": "sam",
        "name": "Sam",
        "birth_year": 2016,
        "cost_override_annual": 0,
        "college_cost_annual": 0,
        **income,
    }


class TestCitizensInCanada(unittest.TestCase):
    def ran(self, spec: dict):
        """The model after its run under strict checks, and its U.S. return of 2026."""
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        result = model.run()
        (one,) = [one for one in result.tax_returns.values() if hasattr(one, "standard_deduction")]
        self.assertIn(2026, model.household.people["pat"].profile("CA").returns)
        return model, one

    def test_a_childs_interest(self):
        """$4,000 of interest: $1,300 of it above twice Form 8814's base of $1,350 is the parent's income (Rev. Proc. 2025-32, §4.02)."""
        for cash in (100000, 1500000):
            with self.subTest(cash=cash):
                spec = citizen(cash=cash)
                spec["people"][0]["accounts"][0]["interest_pct"] = 4
                spec["people"][0]["children"] = [child(interest_annual=4000)]
                spec["meta"]["accepted_warnings"] += ["earlier_returns_not_given"]
                _, filed = self.ran(spec)
                self.assertAlmostEqual(filed.other_income_by_source["form_8814"], 1300)

    def test_a_bond_fund_sold_below_its_cost(self):
        bonds = {"kind": "fixed_income", "id": "bonds", "instrument": "bond_fund", "name": "Bonds", "face": 200000}
        bonds |= {"rate_pct": 3, "cost_basis": 230000, "reserve": False}
        cd = {
            "kind": "fixed_income",
            "id": "cd",
            "instrument": "cd",
            "name": "Certificate",
            "face": 1000000,
            "rate_pct": 4,
        }
        _, filed = self.ran(citizen(cd, bonds, cash=5000))
        self.assertGreater(filed.total_tax, 0)

    def test_fund_shares_sold_below_their_cost(self):
        lots = [
            {"value": 100000, "cost_basis": 130000, "acquired_year": 2020},
            {"value": 50000, "cost_basis": 20000, "acquired_year": 2022},
        ]
        for rate in (1.36, 1.38, 1.4, 1.42):
            for spending in (24000, 36000, 60000):
                with self.subTest(rate=rate, spending=spending):
                    spec = citizen(fund(0, 0, lots=lots), spending=spending, cash=2000)
                    spec["economy"]["fx"]["pairs"]["USD/CAD"]["rate"] = rate
                    self.ran(spec)


class TestBySource(unittest.TestCase):
    """The return's income by category and source country."""

    def by_source(self, *entries: "tuple[IncomeType, float, str | None, str | None]") -> dict:
        booked = [IncomeEntry(kind, amount, source=source, source_country=cc) for kind, amount, source, cc in entries]
        income = SimpleNamespace(legacy_entries=lambda: booked, view=None)
        return USReturnAbroad(SimpleNamespace(members=[SimpleNamespace(income=income)])).by_source()

    def test_the_netting_of_a_loss(self):
        for loss in (-20000.0, -4941.70588235294):
            netted = self.by_source((LONG, loss, "sale", "CA"), (LONG, -loss, CAPITAL_LOSS_NETTING_SOURCE, None))
            self.assertEqual(netted, {})

    def test_terms_set_against_each_other(self):
        """A short-term loss abroad against a U.S. long-term gain: what is left of the gain is U.S. income."""
        netted = self.by_source(
            (SHORT, -10000, "sale", "CA"),
            (LONG, 30000, "sale", "US"),
            (SHORT, 10000, CAPITAL_LOSS_NETTING_SOURCE, None),
            (LONG, -10000, CAPITAL_LOSS_NETTING_SOURCE, None),
        )
        self.assertEqual(netted, {("capital_gains", "CA"): -10000, ("capital_gains", "US"): 30000})

    def test_a_loss_carried_forward(self):
        """It comes off the gains of every source in proportion."""
        left = self.by_source(
            (LONG, 30000, "sale", "US"),
            (LONG, 10000, "sale", "CA"),
            (LONG, -20000, CAPITAL_LOSS_CARRYFORWARD_SOURCE, None),
        )
        self.assertEqual(left, {("capital_gains", "US"): 15000, ("capital_gains", "CA"): 5000})

    def test_income_only_the_return_has(self):
        own = self.by_source((IncomeType.INTEREST, 1300, "form_8814", None), (IncomeType.WAGES, 50000, "wages", "CA"))
        self.assertEqual(own, {("interest", NO_SOURCE): 1300, ("wages", "CA"): 50000})


if __name__ == "__main__":
    unittest.main()
