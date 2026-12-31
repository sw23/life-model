# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved during a run keeps what U.S. returns have included of a foreign fund (``accounts[].lots[].us``): IRC §1296(b)
raises the basis by it, so it is not income again, and §1296(d) keeps it for a later fall.

A U.S. dollar is 1.40 Canadian ones in 2026, 1.25 in 2027 and 1.60 in 2028."""

import unittest

import yaml

from ..api import build
from ..spec import HouseholdSpec, dumps, spec_from_model, validate_spec
from .test_ca_us_citizen_december_sale import fund
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN, us_returns
from .test_us_foreign_fund_lots import lots, moving


def figures(model, result) -> dict:
    return {key: (one.agi, one.total_income, one.niit, one.total_tax) for key, one in us_returns(model, result).items()}


def saved(spec: dict, years: int) -> str:
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    for _ in range(12 * years):
        model.step()
    return dumps(spec_from_model(model))


def us_blocks(text: str) -> list:
    """The ``us`` block of each lot (None: none) of the brokerage accounts in a spec."""
    accounts = [account for person in yaml.safe_load(text)["people"] for account in person["accounts"]]
    held = [account for account in accounts if account["kind"] == "brokerage"]
    return [lot.get("us") for account in held for lot in account.get("lots") or []]


class TestASavedFund(unittest.TestCase):
    def assertGoesOn(self, spec: dict, years: int = 2) -> str:
        """The U.S. returns of the household saved after ``years`` and loaded again are those of the run that went on."""
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        whole = {key: one for key, one in figures(model, model.run()).items() if key[1] >= 2026 + years}
        text = saved(spec, years)
        again = build(text, seed=1, checks="warn")
        found = figures(again, again.run())
        self.assertEqual(again.invariant_violations, [])
        self.assertEqual(found.keys(), whole.keys())
        for key, one in whole.items():
            for amount, hand in zip(found[key], one, strict=True):
                self.assertAlmostEqual(amount, hand, places=2, msg=str(key))
        self.assertTrue(any(one[1] for one in whole.values()))
        return text

    def spec(self, account: dict, *, other: list = CANADIAN, **more) -> dict:
        """Nobody dies before the end of 2028, unless ``died`` says so."""
        spec = moving(account, other=other, **more)
        if "died" not in more:
            spec["events"] = []
        spec["people"][1]["accounts"][0]["balance"] = 1000000
        return spec

    def test_a_fund(self):
        """After 2026: the basis is the value of $571,428.57, of which 500,000 has been included."""
        for account in (fund(800000, 100000), fund(800000, 100000, growth_pct=30)):
            for years in (1, 2):
                with self.subTest(growth=account["growth_pct"], years=years):
                    self.assertGoesOn(self.spec(dict(account)), years)
        (block,) = us_blocks(saved(self.spec(fund(800000, 100000)), 1))
        self.assertAlmostEqual(block["adjusted_basis"], 571428.57, places=2)
        self.assertAlmostEqual(block["included"], 500000, places=2)

    def test_a_fund_in_us_dollars(self):
        """The basis is the cost with what was included, which needs no word."""
        text = self.assertGoesOn(self.spec(fund(800000, 100000, "USD", growth_pct=6)))
        (block,) = us_blocks(text)
        self.assertEqual(list(block), ["included"])

    def test_a_joint_fund(self):
        """The figures are of the whole lot, whether one owner or both are U.S. persons."""
        for other in (CANADIAN, BOTH):
            with self.subTest(other=other):
                account = fund(800000, 100000, joint=True, growth_pct=30)
                self.assertGoesOn(self.spec(dict(account), other=other))
                (block,) = us_blocks(saved(self.spec(fund(800000, 100000, joint=True), other=other), 1))
                self.assertAlmostEqual(block["included"], 500000, places=2)

    def test_lots_apart(self):
        """The lot below its cost has nothing included, and its cost in dollars is of 2026: 700,000 / 1.40."""
        account = lots((400000, 50000, 2005), (400000, 700000, 2020))
        account["growth_pct"] = 30
        text = self.assertGoesOn(self.spec(account), 1)
        self.assertEqual(us_blocks(text)[1], {"adjusted_basis": 500000})

    def test_the_two_halves_of_a_survivor(self):
        """The half that was Robin's own has Robin's inclusions, and the half that was Pat's only those since June 2027: they
        are written as two lots."""
        account = fund(800000, 100000, joint=True)
        text = self.assertGoesOn(self.spec(account, other=BOTH, died=(2027, 6)))
        own, taken = us_blocks(text)
        self.assertAlmostEqual(own["included"], 284285.71, places=2)
        self.assertAlmostEqual(taken["included"], 34285.71, places=2)
        self.assertAlmostEqual(own["adjusted_basis"], taken["adjusted_basis"], places=2)

    def test_a_death_in_the_first_year_after_it(self):
        """Pat dies in June 2027, before the reloaded run has figured a December: whoever takes the fund has the saved basis."""
        for joint, heir in ((False, "spouse"), (False, "heir"), (True, "spouse")):
            with self.subTest(joint=joint, heir=heir):
                account = fund(800000, 100000, joint=joint)
                self.assertGoesOn(self.spec(account, other=BOTH, died=(2027, 6), heir=heir), 1)

    def test_what_a_spec_says(self):
        """Read and written back as it is before the first month. Without ``adjusted_basis``, the cost and what was included: 100,000 / 1.40
        and 400,000, so 2026 has 100,000. With it, its own: 571,428.57 less 521,428.57."""
        for block, hand in (({"included": 400000}, 100000), ({"adjusted_basis": 521428.57, "included": 0}, 50000)):
            with self.subTest(block=block):
                spec = self.spec(fund(800000, 100000))
                spec["people"][0]["accounts"][-1]["lots"][0]["us"] = block
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                (written,) = us_blocks(dumps(spec_from_model(model)))
                self.assertEqual({"included": 0, **written}, {"included": 0, **block})
                self.assertAlmostEqual(figures(model, model.run())["pat", 2026][1], hand, places=2)

    def test_figures_that_nothing_reads(self):
        """In an account of somebody who is no U.S. person: a warning. With a joint owner who is one: none."""
        for joint, other, found in ((False, BOTH, True), (True, BOTH, False), (True, CANADIAN, True)):
            with self.subTest(joint=joint, other=other):
                spec = self.spec(fund(800000, 100000, joint=joint), late=CANADIAN, other=other)
                spec["people"][0]["accounts"][-1]["lots"][0]["us"] = {"included": 400000}
                codes = [one.code for one in validate_spec(HouseholdSpec.model_validate(spec))]
                self.assertEqual("lot_figures_unused" in codes, found)

    def test_nothing_for_anybody_else(self):
        """No U.S. person, no block."""
        spec = self.spec(fund(800000, 100000))
        spec["people"][0]["citizenship"] = CANADIAN
        self.assertEqual(us_blocks(saved(spec, 1)), [None])


if __name__ == "__main__":
    unittest.main()
