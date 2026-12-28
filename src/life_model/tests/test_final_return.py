# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The final return of someone who died this year: on the joint return a surviving spouse files, else a return of their
own, paid by the spouse or heir their estate passed to.

Each household earns wages at a round monthly rate and the death is at the end of September, so the return reports nine
months of the deceased's pay and twelve of everyone else's.
"""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.profile import ElectionTerm, us_profile
from ..dependents.child import Child
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.stock import StockOption, StockPlan

YEAR = 2026


class _Case(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=YEAR, end_year=YEAR + 1, seed=1, checks="strict")
        self.family = Family(self.model)

    def person(self, name, salary=0, age=45, **job):
        person = Person(self.family, name, age, 67, Spending(self.model, 0))
        BankAccount(person, company="Bank", balance=500_000, interest_pct=0)
        if salary:
            Job(person, company="Co", role="Analyst", salary=Salary(self.model, base_annual=salary), **job)
        return person

    def separate_couple(self, **job):
        sam, kim = self.person("Sam", 200_000, **job), self.person("Kim", 60_000)
        sam.get_married(kim)
        us_profile(sam).elections.append(ElectionTerm("married_filing_separately", True, None, None))
        return sam, kim

    def months(self, count):
        for _ in range(count):
            self.model.step()

    def returns(self, year=YEAR):
        return {r.unit_id: r for r in self.model.tax_returns.for_year(year)}

    def taxes_reported(self, result, year=YEAR):
        return float(result.model_frame.set_index("Year").loc[year, "Taxes"])


class TestSeparateFilers(_Case):
    def test_the_deceased_spouse_gets_their_own_separate_return(self):
        sam, kim = self.separate_couple()
        self.months(9)
        sam.die()
        result = self.model.run()
        returns = self.returns()
        self.assertEqual(set(returns), {sam.unique_id, kim.unique_id})
        self.assertAlmostEqual(returns[sam.unique_id].wages, 150_000)
        self.assertAlmostEqual(returns[kim.unique_id].wages, 60_000)
        self.assertEqual({r.filing_status for r in returns.values()}, {"MARRIED_FILING_SEPARATELY"})
        total = sum(r.total_tax for r in returns.values())
        self.assertGreater(returns[sam.unique_id].total_tax, 40_000)
        # The survivor pays both, and the year's taxes report both.
        self.assertAlmostEqual(self.taxes_reported(result), total, places=2)
        first, second = total, sum(r.total_tax for r in self.returns(YEAR + 1).values())
        self.assertAlmostEqual(kim.bank_account_balance, 1_000_000 + 150_000 + 120_000 - first - second, places=2)

    def test_a_shared_budget_reports_the_same_taxes(self):
        self.family.shared_waterfall = True
        sam, _kim = self.separate_couple()
        self.months(9)
        sam.die()
        result = self.model.run()
        self.assertEqual(len(self.returns()), 2)
        self.assertAlmostEqual(self.taxes_reported(result), sum(r.total_tax for r in self.returns().values()), places=2)

    def test_a_joint_return_still_covers_both(self):
        sam, kim = self.person("Sam", 200_000), self.person("Kim", 60_000)
        sam.get_married(kim)
        self.months(9)
        sam.die()
        result = self.model.run()
        ((unit, r),) = self.returns().items()
        self.assertEqual((unit, r.filing_status), (kim.unique_id, "MARRIED_FILING_JOINTLY"))
        self.assertAlmostEqual(r.wages, 210_000)
        self.assertAlmostEqual(self.taxes_reported(result), r.total_tax, places=2)

    def test_a_survivor_who_remarries_in_the_year_files_with_the_new_spouse(self):
        sam, kim, lee = self.person("Sam", 200_000), self.person("Kim", 60_000), self.person("Lee", 80_000)
        sam.get_married(kim)
        self.months(6)
        sam.die()
        self.months(2)
        kim.get_married(lee)
        self.model.run()
        by_status = {r.filing_status: r.wages for r in self.returns().values()}
        self.assertEqual(set(by_status), {"MARRIED_FILING_JOINTLY", "MARRIED_FILING_SEPARATELY"})
        self.assertAlmostEqual(by_status["MARRIED_FILING_JOINTLY"], 140_000)
        self.assertAlmostEqual(by_status["MARRIED_FILING_SEPARATELY"], 100_000)


class TestUnmarried(_Case):
    def test_the_heir_pays_a_separate_final_return(self):
        sam, kim = self.person("Sam", 200_000), self.person("Kim", 60_000, age=24)
        self.months(9)
        sam.die()
        result = self.model.run()
        returns = self.returns()
        self.assertAlmostEqual(returns[sam.unique_id].wages, 150_000)
        self.assertAlmostEqual(returns[kim.unique_id].wages, 60_000)
        self.assertEqual({r.filing_status for r in returns.values()}, {"SINGLE"})
        self.assertAlmostEqual(self.taxes_reported(result), sum(r.total_tax for r in returns.values()), places=2)

    def test_tax_withheld_from_the_deceased_counts_toward_their_return(self):
        def left(withholding):
            self.setUp()
            payroll = {"payroll": PayrollDeductions(withholding="w4_default")} if withholding else {}
            sam, _kim = self.person("Sam", 200_000, **payroll), self.person("Kim", 60_000, age=24, **payroll)
            self.months(9)
            sam.die()
            frame = self.model.run().model_frame.set_index("Year")
            withheld = self.returns()[sam.unique_id].federal_income_tax_withheld
            return float(frame.loc[YEAR + 1, "Net Worth"]), withheld

        lump, _ = left(False)
        withheld, credited = left(True)
        self.assertGreater(credited, 25_000)
        # Withholding changes when the tax is paid, not how much.
        self.assertAlmostEqual(withheld, lump, delta=1)

    def test_an_option_exercise_keeps_its_minimum_tax(self):
        sam, kim = self.person("Sam", 200_000), self.person("Kim", 60_000, age=24)
        BrokerageAccount(sam, company="Broker", balance=10_000, growth_pct=0, dividend_yield_pct=0)
        StockPlan(sam.jobs[0], growth_pct=0, options=[StockOption("iso", YEAR, exercise_cost=50_000, value=450_000)])
        self.months(9)
        sam.die()
        self.model.run()
        returns = self.returns()
        self.assertGreater(returns[sam.unique_id].amt, 90_000)
        self.assertEqual(returns[kim.unique_id].amt, 0)
        # The credit it creates ends with the person who owed the tax.
        self.assertEqual(us_profile(kim).amt_credit_carryforward, 0)

    def test_dependent_care_benefits_are_taxed_over_the_exclusion(self):
        for care, taxable in ((12_000, 0), (0, 3_750)):
            with self.subTest(care=care):
                self.setUp()
                fsa = PayrollDeductions(dependent_care_fsa_annual=5_000)
                sam, _kim = self.person("Sam", 100_000, payroll=fsa), self.person("Kim", 60_000, age=24)
                Child(sam, "Junior", birth_year=YEAR - 4, care_expenses_annual=care, cost_annual=0)
                self.months(9)
                sam.die()
                self.model.run()
                r = self.returns()[sam.unique_id]
                self.assertAlmostEqual(r.taxable_dependent_care_benefits, taxable)
                self.assertAlmostEqual(r.wages, 75_000 - 3_750 + taxable)

    def test_two_deaths_in_a_year_pass_both_returns_on(self):
        sam, kim, lee = self.person("Sam", 200_000), self.person("Kim", 60_000), self.person("Lee", 40_000, age=24)
        sam.get_married(kim)
        self.months(6)
        sam.die()
        self.months(3)
        kim.die()
        result = self.model.run()
        returns = self.returns()
        self.assertEqual(set(returns), {kim.unique_id, lee.unique_id})
        self.assertEqual(returns[kim.unique_id].filing_status, "MARRIED_FILING_JOINTLY")
        self.assertAlmostEqual(returns[kim.unique_id].wages, 100_000 + 45_000)
        self.assertAlmostEqual(self.taxes_reported(result), sum(r.total_tax for r in returns.values()), places=2)
        self.assertEqual(len(self.returns(YEAR + 1)), 1)


if __name__ == "__main__":
    unittest.main()
