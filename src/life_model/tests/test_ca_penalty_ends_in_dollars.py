# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. underpayment penalty that ends at the death of a citizen in Canada (IRM 20.1.3.3.1.1.5) is an amount in U.S. dollars, whoever
of the couple is the first of their household."""

import unittest

import yaml

from ..api import build
from ..ledger import FlowKind
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN, couple

RATE = 1.4


class TestThePenaltyThatEnds(unittest.TestCase):
    def test_in_either_order(self):
        """Robin, paid C$90,000, or Pat dies in February 2028 owing the U.S. tax of 2027. What comes off is worth the same in either
        order, at 1.40."""
        found, paid_beside = [], 0
        for first, second, late in ((CANADIAN, BOTH, "robin"), (BOTH, CANADIAN, "pat")):
            spec = couple(first, second, end=2028)
            for person in spec["people"]:
                person["accounts"][0]["balance"] = 200000
                person["spending"]["amount_annual"] = 24000
                if person["id"] == late:
                    person["jobs"] = [{"id": "job", "company": "Example Analytics", "salary_annual": 90000}]
            spec["events"] = [{"action": "die", "person": late, "at": {"year": 2028, "month": 2}}]
            spec["meta"]["accepted_warnings"] += ["public_pension_not_claimed", "zero_growth"]
            with self.subTest(late=late):
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                model.run()
                entries = [entry for entry in model.ledger.entries if entry.year == 2028]
                (ended,) = [
                    entry for entry in entries if entry.cause.startswith("estimated tax penalty (Form 2210) ends")
                ]
                self.assertEqual((ended.kind, ended.currency), (FlowKind.PENALTY.value, "USD"))
                saved = -ended.amount
                self.assertGreater(saved, 50)
                # Off the balance due, or, when that is the survivor's, a refund paid beside it.
                due = [
                    e.amount
                    for e in entries
                    if e.cause == "2027 balance due" and (e.to_account or "").startswith("TaxDue")
                ]
                refund = [e.amount for e in entries if e.cause == "2027 tax refund"]
                if saved in refund:
                    self.assertTrue(any(abs(amount - saved * RATE) < 0.005 for amount in refund), refund)
                found.append((saved, round(sum(due) - (saved if saved in refund else 0), 2)))
                paid_beside += saved in refund
        self.assertEqual(found[0], found[1])
        self.assertEqual(paid_beside, 1)


if __name__ == "__main__":
    unittest.main()
