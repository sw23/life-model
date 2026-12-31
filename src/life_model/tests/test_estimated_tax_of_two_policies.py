# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two spouses on a joint return who each have a policy for their estimated tax. The tax to pay is the return's, whoever pays it
(Form 1040-ES instructions, "Joint payments"), so a ``safe_harbor`` or ``current_year`` policy pays what the other's fixed
quarters leave of it, whichever spouse is listed first.

Worksheet: last year's joint tax is 30,000 on an AGI of 160,000, so the safe harbor is 110% of it, 33,000, and a quarter 8,250. Of
that the fixed policy pays 2,500 and the other 5,750."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.tax.payments import EstimatedPayments, payments_of
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


class TestTheOrder(unittest.TestCase):
    def _paid(self, first, policies):
        model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        family = Family(model)
        people = {name: Person(family, name, 60, 60, Spending(model, 0), state="TX") for name in ("Kim", "Lee")}
        for person, policy in zip(people.values(), policies, strict=True):
            BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
            person.estimated_payments = policy
        second = "Lee" if first == "Kim" else "Kim"
        people[first].get_married(people[second])
        for _ in range(9):
            model.step()
        return {name: [amount for _, amount in payments_of(who, 2026).estimated] for name, who in people.items()}

    def test_a_policy_that_goes_by_the_tax_pays_what_a_fixed_one_leaves(self):
        fixed = EstimatedPayments(quarterly=2_500)
        harbor = EstimatedPayments(policy="safe_harbor", prior_year_tax=30_000, prior_year_agi=160_000)
        for first in ("Kim", "Lee"):
            with self.subTest(first=first):
                self.assertEqual(self._paid(first, (fixed, harbor)), {"Kim": [2_500] * 3, "Lee": [5_750] * 3})
                self.assertEqual(self._paid(first, (harbor, fixed)), {"Kim": [5_750] * 3, "Lee": [2_500] * 3})

    def test_one_of_two_policies_that_go_by_the_tax_pays_it(self):
        """The first by name, as for other choices between two spouses."""
        harbor = EstimatedPayments(policy="safe_harbor", prior_year_tax=30_000, prior_year_agi=160_000)
        for first in ("Kim", "Lee"):
            with self.subTest(first=first):
                self.assertEqual(self._paid(first, (harbor, harbor)), {"Kim": [8_250] * 3, "Lee": []})


if __name__ == "__main__":
    unittest.main()
