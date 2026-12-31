# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What ``contribution_limits`` counts as kept of IRA contributions over the year's compensation (IRC §219(b)(1)(B)): only
what could still have come out before the return was due (§408(d)(4)). What was withdrawn already, or converted and then
returned from the Roth IRA, is not kept, whatever else that Roth IRA holds."""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..countries.us.tax import household
from ..invariants import check_model
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


class TestWithoutCompensation(unittest.TestCase):
    def start(self, end_year=2026, checks="strict"):
        self.model = LifeModel(start_year=2026, end_year=end_year, checks=checks)
        self.alex = Person(Family(self.model), "Alex", 45, 95, Spending(self.model, 0), state="TX")
        BankAccount(self.alex, company="Bank", balance=100_000, interest_pct=0)
        self.new = TraditionalIRA(self.alex, growth_pct=0)
        self.old = TraditionalIRA(self.alex, balance=50_000, growth_pct=0)
        self.roth = RothIRA(self.alex, growth_pct=0)

    def at(self, month, act, year=2026):
        LifeEvents(self.model, [LifeEvent(year, "act", act, month=month)])

    def put_in_and_convert(self):
        """1,000 that is withdrawn, 1,750 that is converted, and 20,000 from another IRA in the same Roth IRA."""
        self.at(1, lambda: self.new.contribute(1_000))
        self.at(2, lambda: self.alex.receive_cash(self.new.distribute(1_000), from_account=self.new))
        self.at(3, lambda: self.new.contribute(1_750))
        self.at(4, lambda: convert_to_roth(self.alex, 1_750, source=self.new, target=self.roth))
        self.at(5, lambda: convert_to_roth(self.alex, 20_000, source=self.old, target=self.roth))

    def found(self) -> list:
        return [(v.year, round(v.amount, 2)) for v in check_model(self.model) if v.invariant == "contribution_limits"]

    def test_withdrawn_or_returned(self):
        self.start()
        self.put_in_and_convert()
        self.model.run()
        self.assertAlmostEqual(self.roth.balance, 20_000)
        self.assertEqual(self.found(), [])

    def test_what_a_roth_ira_keeps(self):
        self.start(checks="off")
        self.put_in_and_convert()
        with mock.patch.object(household, "return_excess_traditional", lambda *_: None):
            self.model.run()
        self.assertEqual(self.found(), [(2026, 1_750)])

    def test_in_two_iras(self):
        """What was withdrawn from one IRA is not kept, whatever another one holds; what the other could return is."""
        for returns, found in ((True, []), (False, [(2026, 6_875)])):
            for converted in (0, 6_875, 40_000, 60_000):
                with self.subTest(returns=returns, converted=converted):
                    self.start(checks="off")
                    self.at(1, lambda: self.new.contribute(625))
                    self.at(1, lambda: self.old.contribute(6_875))
                    self.at(5, lambda: self.alex.receive_cash(self.new.distribute(625), from_account=self.new))
                    if converted:
                        amount = converted
                        self.at(
                            6, lambda some=amount: convert_to_roth(self.alex, some, source=self.old, target=self.roth)
                        )
                    take_out = household.return_excess_traditional if returns else lambda *_: None
                    with mock.patch.object(household, "return_excess_traditional", take_out):
                        self.model.run()
                    self.assertEqual(self.found(), found)

    def test_converted_to_a_roth_ira_that_is_empty_now(self):
        """The net income of the Roth contributions, returned first, takes a little of what the converted 200 earned (Treas. Reg.
        §1.408-11(a) spreads what the IRA earned over every dollar in it), so that not all of the 200 can come back."""
        self.start()
        self.roth = RothIRA(self.alex, growth_pct=6)
        for month in range(1, 7):
            self.at(month, lambda: self.roth.contribute(700))
        self.at(1, lambda: self.new.contribute(200))
        self.at(2, lambda: convert_to_roth(self.alex, 200, source=self.new, target=self.roth))
        self.model.run()
        self.assertAlmostEqual(self.roth.balance, 0, places=2)
        returned = [
            e.amount for e in self.model.ledger.entries if "traditional IRA contribution returned" in (e.cause or "")
        ]
        self.assertTrue(190 < sum(returned) < 199.5, returned)
        self.assertEqual(self.found(), [])

    def test_in_two_iras_after_a_death(self):
        """The spouse who has the two IRAs now empties one of them for the bills."""
        self.start()
        sam = Person(self.alex.family, "Sam", 45, 95, Spending(self.model, 0), state="TX")
        BankAccount(sam, company="Bank", balance=0, interest_pct=0)
        self.alex.get_married(sam)
        self.at(1, lambda: self.new.contribute(625))
        self.at(1, lambda: self.old.contribute(6_875))
        self.at(3, self.alex.die)
        self.at(5, lambda: sam.receive_cash(self.new.distribute(625), from_account=self.new))
        self.model.run()
        self.assertEqual((self.new.balance, round(self.old.balance, 2)), (0, 50_000))
        self.assertEqual(self.found(), [])

    def test_after_later_years(self):
        for returns, found in ((True, []), (False, [(2026, 1_750)])):
            with self.subTest(returns=returns):
                self.start(2028, checks="off")
                self.put_in_and_convert()
                self.at(3, lambda: self.new.deposit(30_000), 2028)
                take_out = household.return_excess_traditional if returns else lambda *_: None
                with mock.patch.object(household, "return_excess_traditional", take_out):
                    self.model.run()
                self.assertEqual(self.found(), found)


if __name__ == "__main__":
    unittest.main()
