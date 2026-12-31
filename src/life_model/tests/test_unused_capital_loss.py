# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The capital loss a return carries forward when its deduction was worth nothing.

IRC §1212(b)(2): the loss deducted from ordinary income is taken off the carryover only up to the "adjusted taxable income",
the taxable income with that deduction added back, and a negative taxable income counts as negative. Instructions for
Schedule D (2025), Capital Loss Carryover Worksheet: line 1, taxable income, negative when the deductions are over the
income; line 2, the loss deducted (at most 3,000); line 3, the two together, not under zero; line 4, the smaller of lines 2
and 3, is what comes off the loss.

2025: the standard deduction is 15,750 for a single filer and 31,500 on a joint return."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.profile import us_profile
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from ..work.job import Job, Salary


class TestCarryover(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2025, end_year=2026, checks="strict")
        self.family = Family(self.model)

    def person(self, name="Alex", *, wages=0.0, carried=0.0, loss=0.0, withheld=False) -> Person:
        """Somebody of 40 with ``wages``, a loss ``carried`` into 2025 and a long-term ``loss`` in it."""
        person = Person(self.family, name, 40, 70, Spending(self.model, 0), state="TX")
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        if wages:
            payroll = PayrollDeductions(withholding="w4_default") if withheld else None
            salary = Salary(self.model, base_annual=wages, raise_pct=0)
            Job(person, company="Co", role="Clerk", salary=salary, payroll=payroll)
        us_profile(person).capital_loss_carryforward = carried
        if loss:
            person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -loss)
        return person

    def carries(self, *people) -> "list[float]":
        self.model.step_year()
        return [round(us_profile(person).capital_loss_carryforward, 2) for person in people]

    def deducted(self) -> float:
        (filed,) = self.model.tax_returns.values()
        return filed.capital_loss_deduction

    def test_without_income_nothing_is_used(self):
        # Line 1: -3,000 - 15,750; line 3: 0.
        self.assertEqual(self.carries(self.person(carried=10_000)), [10_000])
        self.assertEqual(self.deducted(), 3_000)

    def test_income_under_the_standard_deduction_uses_nothing(self):
        # Line 1: 14,000 - 3,000 - 15,750 = -4,750; line 3: 0.
        self.assertEqual(self.carries(self.person(wages=14_000, carried=10_000)), [10_000])

    def test_income_just_over_it_uses_a_part(self):
        # Line 1: 17,000 - 3,000 - 15,750 = -1,750; line 3: 1,250.
        for withheld in (False, True):
            with self.subTest(withheld=withheld):
                self.setUp()
                person = self.person(wages=17_000, carried=10_000, withheld=withheld)
                self.assertEqual(self.carries(person), [8_750])

    def test_enough_income_uses_it_all(self):
        # Line 1: 18,750 - 3,000 - 15,750 = 0; line 3: 3,000.
        self.assertEqual(self.carries(self.person(wages=18_750, carried=10_000)), [7_000])

    def test_a_small_loss_of_the_year_itself(self):
        # The loss is under 3,000, but none of it was worth anything.
        self.assertEqual(self.carries(self.person(loss=2_000)), [2_000])
        self.assertEqual(self.deducted(), 2_000)

    def test_a_couples_parts(self):
        # Line 1: 30,000 - 3,000 - 31,500 = -4,500: nothing is used, and each keeps their own.
        kim = self.person("Kim", wages=30_000, carried=8_000)
        lee = self.person("Lee", carried=4_000)
        kim.get_married(lee)
        self.assertEqual(self.carries(kim, lee), [8_000, 4_000])

    def test_a_couples_parts_of_what_is_left(self):
        # Line 1: 33,000 - 3,000 - 31,500 = -1,500; line 3: 1,500, an eighth of the 12,000.
        kim = self.person("Kim", wages=33_000, carried=8_000)
        lee = self.person("Lee", carried=4_000)
        kim.get_married(lee)
        self.assertEqual(self.carries(kim, lee), [7_000, 3_500])

    def test_the_loss_is_there_for_a_later_gain(self):
        # 10,000 of loss outlives a year without income and meets 2026's gain of 9,000: 1,000 is left to deduct.
        person = self.person(carried=10_000)
        self.assertEqual(self.carries(person), [10_000])
        self.model.step()
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 9_000)
        self.model.step_year()
        (filed,) = self.model.tax_returns.for_year(2026)
        self.assertEqual((filed.long_term_gains, filed.capital_loss_deduction), (0, 1_000))


if __name__ == "__main__":
    unittest.main()
