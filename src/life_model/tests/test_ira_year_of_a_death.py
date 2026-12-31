# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The IRA contributions of the year somebody dies in, whoever has the account by December, on the published 2026 year of
the packaged ``tax_years`` table.

* The limits are the contributor's: 7,500 (IRC §219(b)), and on the last return the compensation (§219(b)(1)(B)) and the
  phase-outs by income (§219(g), §408A(c)(3)). A surviving spouse's own contributions have a limit of their own.
* What is over the limit is taken out by the due date of the return with its net income (§408(d)(4)), from the account
  that has the money (Treas. Reg. §1.408-11(c)(3)); whoever is paid it has the net income (§408(d)(1)).
* The basis in an IRA stays with it for the heir (Pub. 590-B, "IRA with basis").

2026: a covered single person's deduction is phased out from 81,000 to 91,000, and a joint return's from 129,000."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.inherited import InheritedPretaxAccount, InheritedRothAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import RothConversionPolicy, convert_to_roth
from ..invariants import check_model
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .test_ira_compensation import without_returned_causes


class _Case(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        self.family = Family(self.model)

    def person(self, name, wages=0, *, age=45, covered=False) -> Person:
        person = Person(self.family, name, age, 90, Spending(self.model, 0), state="TX")
        BankAccount(person, company=f"{name}'s bank", balance=100_000, interest_pct=0)
        if wages:
            salary = Salary(self.model, base_annual=wages, raise_pct=0)
            job = Job(person, company=f"{name} Co", role="Clerk", salary=salary)
            if covered:
                Job401kAccount(job, after_tax_contrib_pct=1, growth_pct=0)
        return person

    def dies(self, person, month):
        LifeEvents(self.model, [LifeEvent(2026, "death", person.die, month=month)])

    def finish(self):
        while not self.model.is_finished:
            self.model.step()
        self.assertEqual(check_model(self.model), [])

    def filed(self, name):
        (filed,) = [r for r in self.model.tax_returns.for_year(2026) if name in r.member_names]
        return filed


class TestASpouseWhoContributesToo(_Case):
    def couple(self, kind, *, covered=True):
        alex, bo = self.person("Alex", 40_000, covered=covered), self.person("Bo", 40_000, covered=covered)
        alex.get_married(bo)
        return alex, bo, [kind(p, growth_pct=0) for p in (alex, bo)]

    def test_both_deduct_what_they_put_in(self):
        alex, _, (first, second) = self.couple(TraditionalIRA)
        self.model.step()
        self.assertEqual((first.contribute(7_500), second.contribute(7_500)), (7_500, 7_500))
        self.dies(alex, 6)
        self.finish()
        self.assertAlmostEqual(self.filed("Alex").adjustments["ira_deduction"], 15_000)

    def test_neither_roth_contribution_is_returned(self):
        alex, _, iras = self.couple(RothIRA)
        self.model.step()
        for ira in iras:
            ira.contribute(7_500)
        self.dies(alex, 6)
        self.finish()
        self.assertEqual([ira.balance for ira in iras], [7_500, 7_500])

    def test_the_survivor_s_limit_is_their_own(self):
        alex, _, (first, second) = self.couple(TraditionalIRA)
        first.contribute(7_500)
        self.dies(alex, 2)
        for _ in range(3):
            self.model.step()
        self.assertEqual(second.contribute(7_500), 7_500)
        self.finish()

    def test_the_two_forms_8606(self):
        # Joint wages of 300,000 allow no deduction. Alex converts all of the 7,500 before the death, so all of its basis
        # comes back; Bo, who converts nothing, keeps theirs.
        alex, bo = self.person("Alex", 400_000, covered=True), self.person("Bo", 200_000, covered=True)
        alex.get_married(bo)
        mine, theirs = TraditionalIRA(alex, growth_pct=0), TraditionalIRA(bo, balance=22_500, growth_pct=0)
        mine.contribute(7_500)
        theirs.contribute(7_500)
        self.model.step()
        convert_to_roth(alex, 7_500)
        self.dies(alex, 3)
        self.finish()
        self.assertAlmostEqual(self.filed("Alex").agi, 100_000 + 200_000)
        self.assertAlmostEqual(mine.nondeductible_basis, 0)
        self.assertAlmostEqual(theirs.nondeductible_basis, 7_500)


class TestAChildAsHeir(_Case):
    """Alex, 45, dies in March after three months of pay; Bo, 22, has the money in an inherited account."""

    def family_of(self, wages, *, growth_pct=0, kind=TraditionalIRA, bos_wages=0, bos_ira=0, contributed=7_500):
        self.alex, self.bo = self.person("Alex", wages, covered=True), self.person("Bo", bos_wages, age=22)
        if bos_ira:
            TraditionalIRA(self.bo, balance=bos_ira, growth_pct=0)
        ira = kind(self.alex, growth_pct=growth_pct)
        ira.contribute(contributed)
        self.model.step()
        self.dies(self.alex, 3)
        return ira

    def inherited(self, kind=InheritedPretaxAccount):
        """The inherited account that is not from the 401(k)."""
        (account,) = [a for a in self.model.agents if type(a) is kind and a.balance > 2_000]
        return account

    def test_what_is_over_the_compensation_comes_out_of_the_inherited_account(self):
        # 6,000 of pay: 1,500 comes back.
        self.family_of(24_000)
        self.finish()
        self.assertAlmostEqual(self.inherited().balance, 6_000)
        self.assertAlmostEqual(self.filed("Alex").adjustments["ira_deduction"], 6_000)
        self.assertAlmostEqual(self.filed("Bo").agi, 0)

    def test_the_check_reports_what_is_left_over_the_compensation(self):
        ira = self.family_of(24_000, contributed=0)
        ira.contribute(7_500)
        self.finish()
        without_returned_causes(self.model)
        (found,) = check_model(self.model, only=["contribution_limits"])
        self.assertIn("7,500.00 contributed, limit 6,000.00", found.message)

    def test_its_net_income_is_the_heir_s(self):
        # 21% a year on the 1,500: 315.
        self.family_of(24_000, growth_pct=21, bos_wages=30_000)
        self.finish()
        self.assertAlmostEqual(self.inherited().balance, 6_000 * 1.21)
        self.assertAlmostEqual(self.filed("Bo").agi, 30_315)
        self.assertAlmostEqual(self.filed("Alex").agi, 0)
        self.assertEqual(self.filed("Bo").total_penalties, 0)

    def test_a_roth_ira(self):
        self.family_of(24_000, growth_pct=21, kind=RothIRA)
        self.finish()
        self.assertAlmostEqual(self.inherited(InheritedRothAccount).balance, 6_000 * 1.21)
        self.assertAlmostEqual(self.filed("Bo").agi, 315)

    def test_a_contribution_that_was_converted(self):
        ira = self.family_of(24_000, growth_pct=21)
        convert_to_roth(self.alex, ira.balance, target=RothIRA(self.alex, growth_pct=21))
        self.finish()
        self.assertAlmostEqual(self.inherited(InheritedRothAccount).balance, 6_000 * 1.21)
        self.assertAlmostEqual(self.filed("Bo").agi, 315)

    def test_the_phase_out_of_the_last_return(self):
        # 100,000 of pay by March, over 91,000: nothing is deducted, and the basis goes with the money.
        self.family_of(400_000)
        self.finish()
        self.assertAlmostEqual(self.filed("Alex").agi, 100_000)
        self.assertAlmostEqual(self.inherited().balance, 7_500)
        self.assertAlmostEqual(self.inherited().basis, 7_500)

    def test_a_backdoor_roth_before_the_death(self):
        self.family_of(400_000)
        convert_to_roth(self.alex, 7_500)
        self.finish()
        self.assertAlmostEqual(self.filed("Alex").agi, 100_000)

    def test_the_heir_is_not_covered_by_the_last_job_of_the_one_who_died(self):
        # Bo's own 100,000 would allow no deduction to somebody covered.
        self.family_of(24_000, bos_wages=100_000)
        TraditionalIRA(self.bo, growth_pct=0).contribute(7_500)
        self.finish()
        self.assertAlmostEqual(self.filed("Bo").adjustments["ira_deduction"], 7_500)

    def test_the_heir_fills_a_bracket(self):
        # Bo's return is one of two that Bo settles. 105,700 of taxable income is the top of the 22% bracket.
        self.family_of(24_000, bos_wages=60_000, bos_ira=200_000)
        self.bo.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=22)
        self.finish()
        self.assertAlmostEqual(self.filed("Bo").taxable_income, 105_700, delta=1)

    def test_a_survivor_converts_what_the_late_spouse_put_in(self):
        # Neither has any pay after January's 2,000 of Alex, so 5,500 of the 7,500 comes back out of Bo's Roth IRA.
        alex, bo = self.person("Alex", 24_000), self.person("Bo", age=60)
        alex.get_married(bo)
        ira, roth = TraditionalIRA(alex, growth_pct=0), RothIRA(bo, growth_pct=0)
        self.dies(alex, 1)
        ira.contribute(7_500)
        bo.roth_conversion_policy = RothConversionPolicy(amount_annual=20_000, target=roth)
        self.finish()
        self.assertAlmostEqual(roth.balance, 2_000)
        self.assertAlmostEqual(self.filed("Bo").agi, 2_000 - 2_000 + 2_000)

    def test_a_lump_sum_to_the_heir(self):
        # Of the 7,500 paid out, the 1,500 was no income: it was a contribution over the compensation.
        self.model.config.estate.inherited_pretax_mode = "lump_sum"
        self.family_of(24_000)
        self.finish()
        self.assertAlmostEqual(self.filed("Bo").agi, 6_000)
        self.assertAlmostEqual(self.filed("Alex").adjustments["ira_deduction"], 6_000)


if __name__ == "__main__":
    unittest.main()
