# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Roth conversion that fills a bracket is sized with what December does to the year's IRA contributions: those over the
compensation (IRC §219(b)(1)(B)) or over the income limits (§219(g), §408A(c)(3)) are not deducted, or come out again with
their net income (§408(d)(4)), which is income.

Tops of the 2026 brackets of the packaged ``tax_years`` table: single, 105,700 (22%) and 201,775 (24%); joint, 211,400 (22%)."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.social_security import SocialSecurity
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import RothConversionPolicy, convert_to_roth
from ..countries.us.tax.returned_contributions import RETURNED_IRA_CONTRIBUTIONS
from ..invariants import check_model
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


class TestTheTop(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        self.family = Family(self.model)

    def person(self, name, age, *, wages=0, profit=0, covered=False, benefits=False) -> Person:
        person = Person(self.family, name, age, 95, Spending(self.model, 0), state="TX")
        BankAccount(person, company=f"{name}'s bank", balance=400_000, interest_pct=0)
        if wages:
            salary = Salary(self.model, base_annual=wages, raise_pct=0)
            job = Job(person, company=f"{name} Co", role="Clerk", salary=salary)
            if covered:
                Job401kAccount(job, pretax_contrib_pct=1, growth_pct=0)
        if profit:
            salary = Salary(self.model, base_annual=profit, raise_pct=0)
            Job(person, company="Shop", role="Owner", salary=salary, pay=BusinessProfit())
        if benefits:
            SocialSecurity(person, claim_age=66, pia_override_monthly=2_500)
        RothIRA(person, growth_pct=6)
        return person

    def taxable(self, person, rate, *, event=False) -> float:
        """The taxable income of the year in which ``person`` fills the bracket of ``rate``, with money left to convert."""
        if event:
            fill = LifeEvent(2026, "fill", lambda: convert_to_roth(person, fill_bracket_pct=rate), month=12)
            LifeEvents(self.model, [fill])
        else:
            person.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=rate)
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        self.assertGreater(sum(ira.balance for ira in person.traditional_iras), 1)
        (filed,) = self.model.tax_returns.for_year(2026)
        self.assertGreater(filed.taxable_income, 0)
        return filed.taxable_income

    def returned(self) -> float:
        entries = self.model.ledger.entries
        return sum(entry.amount for entry in entries if entry.cause in RETURNED_IRA_CONTRIBUTIONS)

    def test_a_contribution_without_compensation(self):
        # All of the 7,500 come out in December, with the net income of a year at 6%.
        # An event of December comes before the month's growth, which the untaxed share of a conversion depends on, so that
        # one is without basis.
        for basis, event in ((0, False), (90_000, False), (0, True)):
            with self.subTest(basis=basis, event=event):
                self.setUp()
                alex = self.person("Alex", 67, benefits=True)
                ira = TraditionalIRA(alex, balance=300_000, nondeductible_basis=basis, growth_pct=6)
                self.assertEqual(ira.contribute(7_500), 7_500)
                self.assertAlmostEqual(self.taxable(alex, 22, event=event), 105_700, delta=1)
                self.assertAlmostEqual(self.returned(), 7_500)

    def test_a_roth_contribution_over_the_income_limit(self):
        # At 180,000 of wages, a single person may not contribute to a Roth IRA (the 2026 range ends at 168,000).
        alex = self.person("Alex", 45, wages=180_000)
        TraditionalIRA(alex, balance=300_000, growth_pct=6)
        alex.roth_iras[0].contribute(7_500)
        self.assertAlmostEqual(self.taxable(alex, 24), 201_775, delta=1)
        self.assertAlmostEqual(self.returned(), 7_500)

    def test_a_roth_contribution_within_the_limits_changes_nothing(self):
        amounts = []
        for contributed in (0, 7_500):
            self.setUp()
            alex = self.person("Alex", 45, wages=100_000)
            TraditionalIRA(alex, balance=300_000, growth_pct=6)
            alex.roth_iras[0].contribute(contributed)
            amounts.append(self.taxable(alex, 24))
        self.assertEqual(amounts[0], amounts[1])
        self.assertEqual(self.returned(), 0)

    def test_taxable_social_security_in_the_income_that_limits_the_deduction(self):
        # A couple of 72 and 46 with Social Security: the conversion taxes more of the benefits, which is in the income that
        # phases out their deductions.
        alex = self.person("Alex", 72, benefits=True)
        blake = self.person("Blake", 46, wages=50_000, covered=True)
        alex.get_married(blake)
        TraditionalIRA(alex, balance=900_000, nondeductible_basis=360_000, growth_pct=6)
        TraditionalIRA(blake, balance=0, growth_pct=6).contribute(7_500)
        self.assertAlmostEqual(self.taxable(alex, 22), 211_400, delta=10)  # the deduction goes by steps of 10

    def test_a_business(self):
        # Half the self-employment tax is deducted, and the profit's qualified business income (IRC §199A).
        alex = self.person("Alex", 45, profit=60_000)
        TraditionalIRA(alex, balance=300_000, nondeductible_basis=30_000, growth_pct=6)
        self.assertAlmostEqual(self.taxable(alex, 24), 201_775, delta=1)


if __name__ == "__main__":
    unittest.main()
