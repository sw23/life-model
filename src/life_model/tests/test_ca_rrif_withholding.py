# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The tax withheld from a RRIF: none on the year's minimum amount, however it is asked for, and the lump-sum rate on what is above.

CRA, "Frequently asked questions (RRSPs/RRIFs)": "No withholding is required on minimum amounts"; "income tax must be withheld at source on
amounts in excess of the minimum using the lump-sum withholding tax rates": 10% up to 5,000, 20% up to 15,000 and 30% above."""

import unittest

import yaml

from ..api import build
from ..ledger import FlowKind
from .test_ca_accounts import account
from .test_ca_december_tax import December, interest, lived, penniless
from .test_ca_payroll import employee


class TestARequestedWithdrawal(unittest.TestCase):
    """Pat, 70 on January 1: the minimum of a RRIF of 100,000 is 100,000 / (90 - 70) = 5,000. January pays 416.67 of it."""

    def fund(self):
        spec = employee(birth="1955-06", age=70, jobs=[])
        spec["people"][0]["accounts"] += [account("rrif", balance=100000)]
        spec["meta"]["accepted_warnings"] += ["fixed_growth"]
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.step()
        self.assertAlmostEqual(model.household.items["rrif"].minimum.amount, 5000, places=6)
        return model.household.items["rrif"], model.household.people["pat"]

    def take(self, net: float) -> "tuple[float, float]":
        """What leaves the fund for ``net``, and the tax withheld from it."""
        fund, pat = self.fund()
        before = fund.balance
        arrived = fund.pay_out(net)
        self.assertAlmostEqual(arrived, net, places=6)
        pat.receive_cash(arrived, kind=FlowKind.WITHDRAWAL, from_account=fund)
        return before - fund.balance, pat.profile("CA").payments_for(2026).withheld

    def test_within_the_minimum(self):
        for net in (1000, 4583):
            gross, withheld = self.take(net)
            self.assertAlmostEqual(gross, net, places=6)
            self.assertEqual(withheld, 0)

    def test_above_it(self):
        """6,000 with 4,583.33 of the minimum left: 1,416.67 has 10% withheld. 24,583.33: 20,000 has 30%."""
        for gross, tax in ((6000, 141.67), (24583.33, 6000)):
            taken, withheld = self.take(gross - tax)
            self.assertAlmostEqual(taken, gross, places=1)
            self.assertAlmostEqual(withheld, tax, places=1)


class TestADecemberThatEmptiesAnAccount(December):
    def test_the_next_account_pays_the_rest(self):
        """Whichever account runs out, and whether the next is the same person's or the spouse's."""
        moves = {(2026, 5): interest(60000), (2026, 6): interest(90000, "robin")}
        for kinds in (("rrsp", "rrsp"), ("rrif", "rrsp"), ("rrsp", "rrif")):
            for balance in (100, 5000, 5500, 16000):
                for theirs in (True, False):
                    with self.subTest(kinds=kinds, balance=balance, theirs=theirs):
                        first = account(kinds[0], balance=balance)
                        second = account(kinds[1], balance=200000) | {"id": "second"}
                        spec = penniless(first, robins=[second]) if theirs else penniless(first, second)
                        model = lived(spec, moves)
                        self.assert_settled(model)


if __name__ == "__main__":
    unittest.main()
