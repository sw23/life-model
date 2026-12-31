# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Roth conversion that fills a bracket is sized against the return as the year end figures it: with every adjustment of
the year end (half the self-employment tax, student loan interest, dependent care benefits over the exclusion, a child's
income, net operating and capital losses, returned contributions) and after December's growth, also when a dated event asks
for it.

Tops of the 2026 brackets of the packaged ``tax_years`` table for a single person: 50,400 (12%), 105,700 (22%), 201,775 (24%)."""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import RothConversionPolicy, convert_to_roth
from ..countries.us.profile import us_profile
from ..countries.us.tax import household
from ..debt.student_loan import StudentLoan, StudentLoanType
from ..dependents.child import Child
from ..ledger import FlowKind
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import PolicyRunner
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


class _Case(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        self.alex = Person(Family(self.model), "Alex", 50, 95, Spending(self.model, 0), state="TX")
        BankAccount(self.alex, company="Bank", balance=600_000, interest_pct=0)

    def job(self, *, wages=0, profit=0):
        salary = Salary(self.model, base_annual=wages or profit, raise_pct=0)
        pay = {"pay": BusinessProfit()} if profit else {}
        return Job(self.alex, company="Acme", role="Clerk", salary=salary, **pay)

    def ira(self, basis=0, growth_pct=0) -> TraditionalIRA:
        self.roth = RothIRA(self.alex, growth_pct=0)
        return TraditionalIRA(self.alex, balance=900_000, nondeductible_basis=basis, growth_pct=growth_pct)

    def event(self, rate, *, month=12, **conversion):
        terms = conversion or {"fill_bracket_pct": rate}
        LifeEvents(self.model, [LifeEvent(2026, "convert", lambda: convert_to_roth(self.alex, **terms), month=month)])

    def policy(self, rate, **terms):
        self.alex.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=rate, **terms)

    def taxable(self) -> float:
        self.model.run()
        (filed,) = self.model.tax_returns.for_year(2026)
        return filed.taxable_ordinary_income


class TestWhatTheYearEndChanges(_Case):
    def test_a_business(self):
        # Half the self-employment tax, and the qualified business income deduction (IRC §164(f), §199A).
        for profit, rate, top in ((130_000, 24, 201_775), (130_000, 22, 105_700), (40_000, 24, 201_775)):
            for basis in (0, 1):
                for fill in (self.policy, self.event):
                    with self.subTest(profit=profit, rate=rate, basis=basis, fill=fill.__name__):
                        self.setUp()
                        fill = getattr(self, fill.__name__)
                        self.job(profit=profit)
                        self.ira(basis)
                        fill(rate)
                        self.assertAlmostEqual(self.taxable(), top, delta=1)

    def test_student_loan_interest(self):
        # 2,500 deducted (IRC §221), with an AGI below the phase-out.
        self.job(wages=40_000)
        self.ira()
        StudentLoan(self.alex, loan_type=StudentLoanType.PRIVATE, original_amount=60_000, rate_pct=7, term_years=20)
        self.policy(12)
        self.assertAlmostEqual(self.taxable(), 50_400, delta=1)
        (filed,) = self.model.tax_returns.for_year(2026)
        self.assertAlmostEqual(filed.adjustments["student_loan_interest"], 2_500)

    def test_student_loan_interest_that_the_conversion_phases_out(self):
        # The conversion takes the AGI over the end of the range: nothing is deducted.
        self.job(wages=40_000)
        self.ira()
        StudentLoan(self.alex, loan_type=StudentLoanType.PRIVATE, original_amount=60_000, rate_pct=7, term_years=20)
        self.policy(24)
        self.assertAlmostEqual(self.taxable(), 201_775, delta=1)
        (filed,) = self.model.tax_returns.for_year(2026)
        self.assertFalse(filed.adjustments.get("student_loan_interest"))

    def test_losses_of_earlier_years(self):
        # 3,000 of the capital loss is deducted (IRC §1211(b)), and the net operating loss (§172).
        self.job(wages=100_000)
        self.ira()
        us_profile(self.alex).capital_loss_carryforward = 20_000
        us_profile(self.alex).net_operating_loss_carryforward = 30_000
        self.policy(24)
        self.assertAlmostEqual(self.taxable(), 201_775, delta=1)

    def test_care_benefits_and_a_child_s_income(self):
        # The benefits, more than the care that was paid for, are wages (Form 2441); Form 8814 brings in the child's income.
        self.job(wages=60_000)
        self.ira()
        self.alex.income.add_memo("dependent_care_benefits", 6_000)
        Child(self.alex, "Kim", 2016, interest_annual=9_000)
        self.policy(22)
        self.assertAlmostEqual(self.taxable(), 105_700, delta=1)

    def test_a_rollover_in_a_401k(self):
        # Unlike a conversion to a Roth IRA, it is in the income that limits Roth contributions (IRC §408A(c)(3)(B)): the
        # year's 7,500 comes out, with the net income of a year at 40%.
        self.job(wages=100_000)
        RothIRA(self.alex, growth_pct=40).contribute(7_500)
        plan = Job401kAccount(owner=self.alex, pretax_balance=900_000, growth_pct=0)
        self.policy(24, source=plan)
        self.assertAlmostEqual(self.taxable(), 201_775, delta=1)

    def test_an_adjustment_of_any_kind(self):
        # Whatever a step of the year end posts is in the size of the conversion, and counts once.
        def another(unit):
            unit.members[0].income.add(IncomeType.ORDINARY, -7_000, source="another")

        self.job(wages=100_000)
        self.ira()
        self.policy(24)
        with mock.patch.object(household, "_post_form_8814", another):
            self.assertAlmostEqual(self.taxable(), 201_775, delta=1)
        (filed,) = self.model.tax_returns.for_year(2026)
        self.assertAlmostEqual(filed.other_income_by_source["another"], -7_000)


class TestADatedEvent(_Case):
    def test_basis_and_december_s_growth(self):
        # What of the conversion is not taxed goes by the value of the IRA at the year end (IRC §408(d)(2)).
        for basis, growth in ((100_000, 6), (400_000, 6), (400_000, 18)):
            with self.subTest(basis=basis, growth=growth):
                self.setUp()
                self.job(wages=100_000)
                self.ira(basis, growth)
                self.event(24)
                self.assertAlmostEqual(self.taxable(), 201_775, delta=1)

    def converted_in(self) -> list:
        entries = [e for e in self.model.ledger.entries if e.kind == FlowKind.TRANSFER.value]
        return [(e.month, e.stage) for e in entries if e.to_account.startswith("RothIRA")]

    def test_it_waits_for_the_year_end(self):
        self.job(wages=100_000)
        self.ira()
        self.event(24)
        self.taxable()
        self.assertEqual(self.converted_in(), [(12, "on_year_end")])

    def test_a_fixed_amount_does_not(self):
        for month in (6, 12):
            with self.subTest(month=month):
                self.setUp()
                self.ira()
                self.event(None, month=month, amount=10_000)
                self.model.run()
                self.assertEqual(self.converted_in(), [(month, "events")])

    def test_it_comes_before_the_standing_policy(self):
        self.job(wages=100_000)
        self.ira()
        self.event(22)
        self.policy(24)
        self.assertAlmostEqual(self.taxable(), 201_775, delta=1)
        self.assertEqual(len(self.converted_in()), 2)

    def test_somebody_who_has_died_by_then(self):
        self.job(wages=100_000)
        self.ira()
        self.event(24)
        LifeEvents(self.model, [LifeEvent(2026, "death", self.alex.die, month=12, day=20)])
        self.model.run()
        self.assertEqual(self.converted_in(), [])
        self.assertIn("Roth conversion skipped: Alex has died", [str(e.message) for e in self.model.event_log.list])


class TestWhatWaitsForTheYearEnd(unittest.TestCase):
    def test_once_after_december_s_bills(self):
        model = LifeModel(start_year=2026, end_year=2027)
        ran = []
        runner = PolicyRunner.for_model(model)
        act = LifeEvent(2026, "act", lambda: runner.at_year_end(lambda: ran.append((model.year, model.current_stage))))
        LifeEvents(model, [act])
        model.run()
        self.assertEqual(ran, [(2026, "on_year_end")])


if __name__ == "__main__":
    unittest.main()
