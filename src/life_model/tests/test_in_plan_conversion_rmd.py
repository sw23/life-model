# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An in-plan Roth conversion of a 401(k) that owes a required minimum distribution this year takes what the year's
distribution still lacks first, distributed rather than converted (a required distribution is not an eligible
rollover distribution, IRC §402(c)(4)(B); the year's first distributions are its required one, Treas. Reg.
§1.402(c)-2 Q&A-7), as a traditional IRA's conversion does. The engine does not model the still-working exception
(a plan participant still employed by the sponsor may delay the distribution), so every 401(k) owes its distribution
from the start age."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.policies import convert_to_roth
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


def _retiree():
    model = LifeModel(start_year=2026, end_year=2026, checks="strict")
    lee = Person(Family(model), "Lee", 77, 65, Spending(model, 0))
    BankAccount(lee, company="Bank", balance=10_000, interest_pct=0)
    plan = Job401kAccount(owner=lee, pretax_balance=192_000, roth_balance=0, roth_basis=0, growth_pct=0)
    return model, lee, plan


def _rmds(model) -> float:
    return sum(e.amount for e in model.ledger.entries if e.kind == "rmd")


class TestInPlanConversion(unittest.TestCase):
    def test_converting_everything_in_march_pays_the_distribution_first(self):
        model, lee, plan = _retiree()
        model.step()
        model.step()
        minimum = plan.rmd_for_year
        self.assertGreater(minimum, 0)
        converted = convert_to_roth(lee, 192_000, source=plan)
        self.assertAlmostEqual(converted, 192_000 - minimum, places=6)
        self.assertAlmostEqual(_rmds(model), minimum, places=6)
        self.assertAlmostEqual(plan.pretax_balance, 0.0, places=6)
        self.assertAlmostEqual(plan.roth_balance, 192_000 - minimum, places=6)
        model.run()  # strict: rmd_minimum holds
        self.assertAlmostEqual(_rmds(model), minimum, places=6)
        self.assertEqual(check_model(model), [])

    def test_a_partial_conversion_pays_no_twelfth_twice(self):
        model, lee, plan = _retiree()
        model.step()
        minimum = plan.rmd_for_year
        convert_to_roth(lee, 50_000, source=plan)
        model.run()
        self.assertAlmostEqual(_rmds(model), minimum, places=6)
        self.assertAlmostEqual(plan.pretax_balance, 192_000 - minimum - 50_000, places=6)

    def test_no_distribution_due_converts_as_asked(self):
        model = LifeModel(start_year=2026, end_year=2026)
        sam = Person(Family(model), "Sam", 50, 65, Spending(model, 0))
        plan = Job401kAccount(owner=sam, pretax_balance=50_000, roth_balance=0, roth_basis=0, growth_pct=0)
        self.assertEqual(convert_to_roth(sam, 10_000, source=plan), 10_000)
        self.assertEqual(_rmds(model), 0)


if __name__ == "__main__":
    unittest.main()
