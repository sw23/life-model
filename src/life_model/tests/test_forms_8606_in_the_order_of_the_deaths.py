# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Forms 8606 of a year are figured in the order the people died, and those of the living last: whoever has somebody's
IRAs, or an account somebody inherited, has only the basis that the form of the one before leaves (Form 8606 instructions, "More
than one Form 8606 required"; Pub. 590-B, "IRA with basis")."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..work.job import Job, Salary
from .spec_helpers import fixture_config


class _Case(unittest.TestCase):
    def couple(self, first, *, end_year, spending=0, cash=300_000, config=None):
        self.model = LifeModel(start_year=2026, end_year=end_year, config=config, checks="strict")
        family = Family(self.model)
        kim, lee = (
            Person(family, name, 60, 67, Spending(self.model, amount, survivor_pct=100))
            for name, amount in (("Kim", spending), ("Lee", 0))
        )
        for person in (kim, lee):
            BankAccount(person, company="Bank", balance=cash, interest_pct=0)
        (kim if first == "Kim" else lee).get_married(lee if first == "Kim" else kim)
        return kim, lee


class TestAnInheritedAccountOfTheOneWhoDied(_Case):
    """Pat left Kim an IRA of 600,000, of which 300,000 is after-tax, and it grows by nothing: the form's line 10 is 0.5 in
    every year, whoever has the account, so half of every withdrawal is taxed."""

    def test_half_of_every_withdrawal_is_taxed(self):
        for first in ("Kim", "Lee"):
            with self.subTest(first=first):
                kim, _ = self.couple(first, end_year=2029, spending=120_000, cash=0, config=fixture_config())
                InheritedPretaxAccount(kim, 600_000, "Pat", basis=300_000, first_year=2026, growth_pct=0)
                LifeEvents(self.model, [LifeEvent(2027, "death", kim.die, month=7)])
                self.model.run()
                returns = list(self.model.tax_returns.values())
                self.assertEqual([filed.year for filed in returns], [2026, 2027, 2028, 2029])
                for filed in returns:
                    self.assertGreater(filed.ira_distributions_gross, 120_000)
                    self.assertAlmostEqual(filed.ira_distributions_taxable, filed.ira_distributions_gross / 2, places=2)


class TestBothSpousesDieInTheYear(_Case):
    """Kim, whose 401(k) and pay leave no deduction, puts the most, C, into an IRA of 20,000 and dies; Lee, who has it then,
    converts 20,000 and dies too. Lee's form has C of basis in 20,000 + C: at 60 in 2026 C is 8,600 (IRS Notice 2025-67), and
    20,000 x 20,000 / 28,600 = 13,986.01 is taxed, whether somebody inherits what is left or nobody does."""

    def test_the_first_ones_contribution_is_in_the_second_ones_basis(self):
        for first in ("Kim", "Lee"):
            for heir in (False, True):
                with self.subTest(first=first, heir=heir):
                    kim, lee = self.couple(first, end_year=2026)
                    if heir:
                        robin = Person(kim.family, "Robin", 30, 67, Spending(self.model, 0))
                        BankAccount(robin, company="Bank", balance=0, interest_pct=0)
                    job = Job(
                        kim, company="Co", role="Clerk", salary=Salary(self.model, base_annual=400_000, raise_pct=0)
                    )
                    Job401kAccount(job, pretax_balance=0, pretax_contrib_pct=5)
                    ira = TraditionalIRA(kim, balance=20_000, growth_pct=0)
                    kim.add_contribution_plan(ContributionPlan(ira, amount_annual="max", months=1))
                    RothIRA(lee, balance=0, growth_pct=0)
                    LifeEvents(
                        self.model,
                        [
                            LifeEvent(2026, "death", kim.die, month=7),
                            LifeEvent(2026, "conversion", lambda who=lee: convert_to_roth(who, 20_000), month=8),
                            LifeEvent(2026, "death", lee.die, month=10),
                        ],
                    )
                    self.model.run()
                    (filed,) = [one for one in self.model.tax_returns.values() if "Kim" in one.member_names]
                    self.assertAlmostEqual(filed.ira_distributions_taxable, 13_986.01, places=2)


if __name__ == "__main__":
    unittest.main()
