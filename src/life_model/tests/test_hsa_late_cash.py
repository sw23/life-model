# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple's one family HSA limit (IRC §223(b)(5)) when the cash for it comes late in the year: neither goes over it, and all
of it can be used. Dollar amounts use the frozen fixture config: 8,000 family, 1,000 catch-up from 55."""

import unittest

from ..invariants import check_model
from .test_hsa_shared_limit import FAMILY, _Household


class TestCashThatComesLate(_Household):
    def year(self, *, cash=(0, 0), gifts=(), plans=("max", "max"), overrides=(None, None), ages=(40, 40), order=(0, 1)):
        """What each spouse puts in, with ``cash`` in the bank and ``gifts`` of ``(who, month, amount)``."""
        self.setUp()
        people = [None, None]
        for index in order:
            people[index] = self.person(("Alex", "Blake")[index], ages[index])
        people[0].get_married(people[1])
        for index in order:
            people[index].bank_accounts[0].balance = cash[index]
            self.hsa(people[index], FAMILY, plans[index], contribution_limit_annual=overrides[index])
        for month in range(1, 13):
            for who, when, amount in gifts:
                if when == month:
                    people[who].receive_cash(amount, "gift")
            self.model.step()
        self.assertEqual(check_model(self.model), [])
        return [self.paid_in(person, 2026) for person in people]

    def test_nobody_has_cash_until_december(self):
        self.assertEqual(self.year(gifts=[(0, 12, 50_000)]), [8000, 0])
        self.assertEqual(self.year(gifts=[(0, 12, 50_000), (1, 12, 50_000)]), [4000, 4000])

    def test_the_other_keeps_what_their_bank_can_pay_in_december(self):
        self.assertEqual(self.year(gifts=[(0, 12, 50_000), (1, 12, 1_500)]), [6500, 1500])

    def test_a_catch_up_beside_it(self):
        self.assertEqual(self.year(gifts=[(0, 12, 50_000)], ages=(56, 40)), [9000, 0])

    def test_an_override_whose_cash_comes_last(self):
        # Alex's plan has used Blake's part by December, when Blake has the cash for the 6,000 of the override.
        paid = self.year(cash=(100_000, 0), gifts=[(1, 12, 50_000)], overrides=(None, 6000))
        self.assertAlmostEqual(sum(paid), 8000)
        # With cash from the start the override is taken as given.
        self.assertEqual(self.year(cash=(100_000, 100_000), overrides=(None, 6000)), [2000, 6000])

    def test_the_order_does_not_matter(self):
        for terms in (
            {"gifts": [(0, 12, 50_000), (1, 12, 1_500)]},
            {"gifts": [(0, 6, 5_000), (1, 9, 50_000)], "overrides": (6000, None), "plans": (5000, "max")},
            {"cash": (2_000, 100_000), "gifts": [(0, 8, 50_000)], "overrides": (None, 6000), "plans": ("max", 5000)},
        ):
            with self.subTest(**terms):
                first, second = (self.year(order=order, **terms) for order in ((0, 1), (1, 0)))
                for one, other in zip(first, second, strict=True):
                    self.assertAlmostEqual(one, other, places=2)

    def test_overrides_that_are_more_than_the_limit_are_reported(self):
        with self.assertRaisesRegex(Exception, "a couple with family coverage"):
            self.year(cash=(100_000, 100_000), overrides=(8000, 8000))


if __name__ == "__main__":
    unittest.main()
