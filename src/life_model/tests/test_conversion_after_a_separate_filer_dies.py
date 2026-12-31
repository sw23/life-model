# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Roth conversion that fills a bracket, in the year one of a couple who file separately dies. The survivor settles two
returns, their own and the late spouse's last one: the conversion fills the bracket of their own, and somebody who has died
converts nothing."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import RothConversionPolicy, bracket_top, conversion_room, convert_to_roth
from ..countries.us.profile import SEPARATE_RETURNS, us_profile
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary

#: The top of the 22% bracket of 2026 on a separate return (the packaged ``tax_years`` table).
TOP = 105_700


class TestTheSurvivorsConversion(unittest.TestCase):
    def couple(self, *, elects, died):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        family = Family(self.model)
        self.alex, self.sam = (
            Person(family, name, 50, 95, Spending(self.model, 0), state="TX") for name in ("Alex", "Sam")
        )
        for person, wages, balance in ((self.alex, 60_000, 900_000), (self.sam, 30_000, 300_000)):
            BankAccount(person, company="Bank", balance=200_000, interest_pct=0)
            Job(person, company="Acme", role="Clerk", salary=Salary(self.model, base_annual=wages, raise_pct=0))
            TraditionalIRA(person, balance=balance, growth_pct=0)
        self.alex.get_married(self.sam)
        us_profile(getattr(self, elects)).elect(SEPARATE_RETURNS, True)
        self.events = [LifeEvent(2026, "death", self.sam.die, month=died)]

    def check(self):
        filed = {r.member_names: r for r in self.model.tax_returns.for_year(2026)}
        self.assertEqual(set(filed), {("Alex",), ("Sam",)})
        self.assertAlmostEqual(filed["Alex",].taxable_ordinary_income, TOP, delta=1)
        self.assertEqual(filed["Sam",].ira_distributions_gross, 0)
        conversions = [e for e in self.model.ledger.entries if "Roth conversion" in (e.cause or "")]
        self.assertEqual({entry.agent_id for entry in conversions}, {self.alex.unique_id})

    def test_the_standing_policy(self):
        for elects in ("alex", "sam"):
            for died in (6, 12):
                with self.subTest(elects=elects, died=died):
                    self.couple(elects=elects, died=died)
                    for person in (self.alex, self.sam):
                        person.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=22)
                    LifeEvents(self.model, self.events)
                    self.model.run()
                    self.check()

    def test_a_dated_event(self):
        self.couple(elects="alex", died=6)
        for person in (self.alex, self.sam):
            self.events.append(
                LifeEvent(2026, "convert", lambda p=person: convert_to_roth(p, fill_bracket_pct=22), month=12)
            )
        LifeEvents(self.model, self.events)
        self.model.run()
        self.check()

    def test_the_room_in_the_bracket(self):
        self.couple(elects="alex", died=6)
        LifeEvents(self.model, self.events)
        for _ in range(11):
            self.model.step()
        self.assertEqual(bracket_top(self.alex, 22), TOP)
        self.assertGreater(conversion_room(self.alex, 22), 0)


if __name__ == "__main__":
    unittest.main()
