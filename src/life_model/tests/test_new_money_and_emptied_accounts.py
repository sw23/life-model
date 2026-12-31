# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An IRA whose owner died and left it to somebody other than the spouse is empty: its money is in the heir's inherited
account, which takes no contributions or conversions (Pub. 590-B, "Inherited from someone other than spouse"). The heir's new
money goes to an account of their own."""

import unittest
from functools import partial

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import RothConversionPolicy, convert_to_roth
from ..countries.us.tax import returned_contributions
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..work.job import Job, Salary
from .spec_helpers import fixture_config


class _Case(unittest.TestCase):
    def people(self, *names, end_year=2027, age=60):
        self.model = LifeModel(start_year=2026, end_year=end_year, config=fixture_config(), checks="strict")
        family = Family(self.model)
        people = [Person(family, name, age, 67, Spending(self.model, 0)) for name in names]
        for person in people:
            BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        return people

    def at(self, year, month, what, act):
        LifeEvents(self.model, [LifeEvent(year, what, act, month=month)])


class TestTheHeirsConversion(_Case):
    def _heir(self, left):
        alex, pat = self.people("Alex", "Pat")
        late = RothIRA(pat, balance=left, growth_pct=0)
        own = TraditionalIRA(alex, balance=0, growth_pct=0)
        self.at(2026, 5, "death", pat.die)
        return alex, late, own

    def test_of_a_contribution_over_the_compensation(self):
        """Alex earns 3,000 a year, puts the most into a traditional IRA and converts it. What is over 3,000 comes back
        from the Roth IRA it was converted to (IRC §408(d)(4)): the conversion is of a deducted contribution of 3,000, so
        AGI is 3,000 - 3,000 + 3,000. The late owner's Roth IRA had money or was empty."""
        for left in (50_000, 0):
            with self.subTest(left=left):
                alex, late, own = self._heir(left)
                Job(alex, company="Co", role="Clerk", salary=Salary(self.model, base_annual=3_000, raise_pct=0))
                alex.add_contribution_plan(ContributionPlan(own, amount_annual="max"))
                alex.roth_conversion_policy = RothConversionPolicy(amount_annual=20_000)
                self.model.run()
                agi = {
                    filed.year: filed.agi for filed in self.model.tax_returns.values() if "Alex" in filed.member_names
                }
                self.assertEqual({year: round(value, 2) for year, value in agi.items()}, {2026: 3_000, 2027: 3_000})
                self.assertEqual(late.balance, 0)
                (opened,) = [roth for roth in alex.roth_iras if roth is not late]
                self.assertAlmostEqual(opened.conversion_basis, 6_000)

    def test_with_the_late_owners_ira_as_its_target(self):
        alex, late, own = self._heir(50_000)
        own.balance = 10_000
        self.at(2026, 7, "conversion", lambda: convert_to_roth(alex, 10_000, target=late))
        self.model.run()
        self.assertEqual(late.balance, 0)
        (opened,) = [roth for roth in alex.roth_iras if roth is not late]
        self.assertEqual(opened.conversion_basis, 10_000)

    def test_of_the_heirs_widow(self):
        """The emptied IRA goes on to the heir's spouse with the rest of the estate."""
        alex, pat, sam = self.people("Alex", "Pat", "Sam")
        late = RothIRA(pat, balance=50_000, growth_pct=0)
        own = TraditionalIRA(sam, balance=10_000, growth_pct=0)
        pat.estate_beneficiary = alex
        alex.get_married(sam)
        self.at(2026, 5, "death", pat.die)
        self.at(2026, 6, "death", alex.die)
        self.at(2026, 7, "conversion", lambda: convert_to_roth(sam, 10_000))
        self.model.run()
        self.assertEqual((own.balance, late.balance), (0, 0))


class TestAContribution(_Case):
    def test_is_not_taken_by_an_emptied_account(self):
        for cls in (TraditionalIRA, RothIRA):
            with self.subTest(cls=cls.__name__):
                alex, pat = self.people("Alex", "Pat")
                Job(alex, company="Co", role="Clerk", salary=Salary(self.model, base_annual=50_000, raise_pct=0))
                late = cls(pat, balance=50_000, growth_pct=0)
                self.at(2026, 5, "death", pat.die)
                plan = ContributionPlan(late, amount_annual=1_200)
                self.at(2026, 6, "plan", partial(alex.add_contribution_plan, plan))
                self.model.run()
                self.assertIs(late.person, alex)
                self.assertEqual((late.balance, late.remaining_contribution_room()), (0, 0))
                self.assertEqual(late.contribute(100), 0)


class TestAPensionsLumpSum(_Case):
    """A survivor's lump sum can be rolled into an IRA of the survivor's (IRC §402(c)(9)), not into the pensioner's that
    somebody else was left."""

    def _run(self, own_ira):
        kim, lee, robin = self.people("Kim", "Lee", "Robin", end_year=2026)
        kim.get_married(lee)
        ira = TraditionalIRA(kim, balance=40_000, growth_pct=0)
        ira.beneficiary = robin
        own = TraditionalIRA(lee, balance=1_000, growth_pct=0) if own_ira else None
        Pension(
            kim,
            company="Co",
            vesting_years=0,
            benefit_annual=12_000,
            start_age=66,
            survivor_pct=100,
            lump_sum=True,
            lump_sum_amount=90_000,
            rollover_account=ira,
        )
        self.at(2026, 5, "death", kim.die)
        self.model.run()
        return ira, own

    def test_goes_to_the_survivors_ira(self):
        ira, own = self._run(own_ira=True)
        self.assertEqual((ira.balance, own.balance), (0, 91_000))

    def test_is_paid_out_without_one(self):
        ira, _ = self._run(own_ira=False)
        self.assertEqual(ira.balance, 0)
        filed = [one for one in self.model.tax_returns.values() if "Lee" in one.member_names]
        self.assertAlmostEqual(sum(one.agi for one in filed), 90_000)


class TestInconsistentRecords(_Case):
    def test_are_named(self):
        _, pat = self.people("Alex", "Pat")
        late = RothIRA(pat, balance=50_000, growth_pct=0)
        pat.die()
        heirs = late.passed_to
        self.model.ledger.entries.clear()
        with self.assertRaisesRegex(RuntimeError, rf"RothIRA:{late.unique_id}.*{type(heirs).__name__}"):
            returned_contributions._passed_on(late)


if __name__ == "__main__":
    unittest.main()
