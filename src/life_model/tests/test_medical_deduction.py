# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tests for the unreimbursed-medical itemized deduction."""

import itertools
import unittest

from ..account.bank import BankAccount
from ..healthcare import LongTermCare, MedicalCosts
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax.income import IncomeType


def _make_person(model, age, balance=5_000_000):
    family = Family(model)
    person = Person(family=family, name="P", age=age, retirement_age=90, spending=Spending(model, base_annual=0))
    BankAccount(owner=person, company="Bank", balance=balance, interest_pct=0)
    return person


class TestMedicalDeduction(unittest.TestCase):
    def test_no_healthcare_agents_no_deduction(self):
        """Without healthcare agents there is no medical deduction (opt-in guarantee)."""
        model = LifeModel(start_year=2026, end_year=2027)
        person = _make_person(model, age=70)
        person.income.add(IncomeType.ORDINARY, 50000)
        self.assertEqual(person.unreimbursed_medical_expenses, 0.0)
        self.assertEqual(person.medical_expense_deduction, 0.0)

    def test_deduction_is_excess_over_floor(self):
        """Only medical spend above 7.5% of pre-deduction ordinary income is deductible."""
        model = LifeModel(start_year=2026, end_year=2027)
        person = _make_person(model, age=70)
        mc = MedicalCosts(person)
        mc.stat_medical_costs = 20000.0  # as stamped by pre_step
        person.income.add(IncomeType.ORDINARY, 100000)
        # Floor = 7.5% of 100,000 = 7,500; deduction = 20,000 - 7,500 = 12,500.
        self.assertEqual(person.unreimbursed_medical_expenses, 20000.0)
        self.assertAlmostEqual(person.medical_expense_deduction, 12500.0, places=6)
        self.assertGreaterEqual(person.total_itemized_deductions, 12500.0)

    def test_below_floor_no_deduction(self):
        """Medical spend below the floor yields no deduction."""
        model = LifeModel(start_year=2026, end_year=2027)
        person = _make_person(model, age=70)
        mc = MedicalCosts(person)
        mc.stat_medical_costs = 5000.0
        person.income.add(IncomeType.ORDINARY, 100000)  # floor 7,500 > 5,000
        self.assertEqual(person.medical_expense_deduction, 0.0)

    def test_ltc_net_cost_counts_toward_deduction(self):
        """The LTC agent's net (post-insurance) cost feeds the medical deduction."""
        model = LifeModel(start_year=2026, end_year=2027)
        person = _make_person(model, age=80)
        ltc = LongTermCare(person)
        ltc.stat_medical_costs = 60000.0  # net care cost stamped by pre_step
        person.income.add(IncomeType.ORDINARY, 40000)
        # Floor = 3,000; deduction = 57,000.
        self.assertAlmostEqual(person.medical_expense_deduction, 57000.0, places=6)

    def test_high_medical_retiree_itemizes_end_to_end(self):
        """A retiree with medical > floor and other itemized > standard deduction pays less tax.

        Acceptance scenario: identical high-income retirees, one with a MedicalCosts agent whose
        costs exceed the 7.5% floor. The medical retiree's federal taxes must be lower by more
        than zero (they itemize past the standard deduction), and their reported itemized
        deduction must include the medical excess.
        """

        def run(with_medical: bool):
            from ..config.financial_config import FinancialConfig

            cfg = FinancialConfig()
            # Inflate the top medical band so the retiree's costs decisively beat the floor and
            # the standard deduction (isolates the deduction path from the config's magnitudes).
            cfg.apply_scenario(
                "high_medical",
                {
                    "economy": {"inflation": 0.0},
                    "healthcare": {
                        "medical_inflation_premium": 0.0,
                        "medical_cost_bands": [{"max_age": 200, "annual_cost": 40000}],
                    },
                },
            )
            model = LifeModel(start_year=2026, end_year=2026, config=cfg)
            person = _make_person(model, age=70)
            if with_medical:
                MedicalCosts(person)
            person.income.add(IncomeType.ORDINARY, 100000)
            model.step_year()
            return person

        without = run(False)
        with_med = run(True)
        # Floor = 7.5% of 100k = 7.5k; deduction = 40k - 7.5k = 32.5k > standard deduction.
        self.assertGreater(with_med.stat_taxes_paid, 0)
        self.assertLess(with_med.stat_taxes_paid, without.stat_taxes_paid)

    def test_agi_history_is_not_reduced_by_itemized_medical(self):
        """Recorded AGI is before itemized deductions: the medical deduction is itemized, so it is
        taken after AGI (Form 1040 line 12), and IRMAA reads MAGI off this history."""
        from ..config.financial_config import FinancialConfig

        cfg = FinancialConfig()
        cfg.apply_scenario(
            "high_medical",
            {
                "economy": {"inflation": 0.0},
                "healthcare": {
                    "medical_inflation_premium": 0.0,
                    "medical_cost_bands": [{"max_age": 200, "annual_cost": 40000}],
                },
            },
        )
        model = LifeModel(start_year=2026, end_year=2026, config=cfg)
        person = _make_person(model, age=70)
        MedicalCosts(person)
        person.income.add(IncomeType.ORDINARY, 100000)
        model.step_year()
        # The 32,500 medical deduction lowers taxable income, not AGI.
        self.assertAlmostEqual(person.agi_history[2026], 100000, places=2)
        self.assertGreater(person.stat_itemized_deductions, 32500)


class TestFloorIsOnTheReturnsAGI(unittest.TestCase):
    """The floor is 7.5% of the adjusted gross income of the return (IRC §213(a), Schedule A lines 1 to 4)."""

    def _person(self, model, name="P", family=None, costs=0.0, age=70, state="TX"):
        person = Person(
            family=family or Family(model),
            name=name,
            age=age,
            retirement_age=90,
            spending=Spending(model, base_annual=0),
            state=state,  # Texas: no income tax, so medical is the only itemized deduction
        )
        BankAccount(owner=person, company="Bank", balance=1_000_000)
        if costs:
            MedicalCosts(person).stat_medical_costs = costs  # as stamped by pre_step
        return person

    def _couple(self, payer_income, spouse_income, payer_costs, spouse_costs=0.0):
        model = LifeModel(start_year=2025, end_year=2025)
        family = Family(model)
        payer = self._person(model, "Pat", family, payer_costs, age=50)
        spouse = self._person(model, "Lee", family, spouse_costs, age=50)
        payer.get_married(spouse)
        payer.income.add(IncomeType.ORDINARY, payer_income)
        spouse.income.add(IncomeType.ORDINARY, spouse_income)
        return PaymentUnit.for_member(payer).coordinator.filing_unit("US").state

    def test_a_joint_floor_counts_both_spouses_income(self):
        unit = self._couple(20000, 100000, 40000)
        # 7.5% of 120,000 is 9,000: 31,000 itemized, so the standard deduction of 31,500 is taken.
        self.assertAlmostEqual(unit.itemized_components()["medical"], 31000)
        taxes = unit.get_income_taxes_due()
        self.assertAlmostEqual(taxes.itemized_deduction, 31000)
        self.assertFalse(taxes.itemize)
        self.assertAlmostEqual(taxes.federal, 10143)  # 10% to 23,850 and 12% above, on 88,500

    def test_a_joint_return_has_one_floor(self):
        # Pat's costs are below 7.5% of Pat's income, but the return adds both spouses' costs and has one floor.
        unit = self._couple(100000, 20000, 5000, 30000)
        self.assertAlmostEqual(unit.itemized_components()["medical"], 26000)

    def test_dividends_and_long_term_gains_raise_the_floor(self):
        model = LifeModel(start_year=2025, end_year=2025)
        person = self._person(model, costs=30000)
        person.income.add(IncomeType.ORDINARY, 1938)
        person.income.add(IncomeType.QUALIFIED_DIVIDEND, 60000)
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 30000)
        self.assertAlmostEqual(person.medical_expense_deduction, 30000 - 0.075 * 91938)  # 23,104.65
        unit = PaymentUnit([person]).coordinator.filing_unit("US").state
        self.assertAlmostEqual(unit.get_income_taxes_due().itemized_deduction, 23104.65)

    def test_no_more_than_the_cost_is_deducted(self):
        model = LifeModel(start_year=2025, end_year=2025)
        person = self._person(model, costs=40000)
        person.income.add(IncomeType.ORDINARY, -3000)
        self.assertAlmostEqual(person.medical_expense_deduction, 40000)
        unit = PaymentUnit([person]).coordinator.filing_unit("US").state
        self.assertAlmostEqual(unit.itemized_components()["medical"], 40000)

    def test_income_being_sized_raises_the_floor_as_income_on_the_ledger_does(self):
        kinds = {
            "additional_income": IncomeType.PRETAX_DISTRIBUTION,
            "additional_preferential": IncomeType.LONG_TERM_CAPITAL_GAIN,
            "additional_short_term": IncomeType.SHORT_TERM_CAPITAL_GAIN,
        }
        # The flat-rate state's tax is on the federal taxable income, so the floor is in it too.
        for (argument, income_type), state in itertools.product(kinds.items(), ("TX", "DEFAULT")):
            with self.subTest(argument, state=state):
                taxes = []
                for on_ledger in (False, True):
                    model = LifeModel(start_year=2025, end_year=2025)
                    person = self._person(model, costs=60000, state=state)
                    person.income.add(IncomeType.ORDINARY, 80000)
                    if on_ledger:
                        person.income.add(income_type, 50000)
                    unit = PaymentUnit([person]).coordinator.filing_unit("US").state
                    taxes.append(unit.get_income_taxes_due(**({} if on_ledger else {argument: 50000})))
                sized, settled = taxes
                self.assertEqual(settled.state > 0, state == "DEFAULT")
                self.assertAlmostEqual(settled.itemized_deduction - settled.state, 60000 - 0.075 * 130000)
                self.assertAlmostEqual(sized.itemized_deduction, settled.itemized_deduction)
                self.assertAlmostEqual(sized.state, settled.state)
                self.assertAlmostEqual(sized.federal, settled.federal)


class TestWithdrawalSizingWithMedicalDeduction(unittest.TestCase):
    """The 401k-withdrawal solver and settlement must agree on the medical floor (review fix).

    The prospective withdrawal is ``additional_income`` during sizing but ledger income at
    settlement. If the 7.5% medical floor ignores it during sizing, the sized taxes come in
    lower than the settled taxes and the difference lands as phantom year-end debt.
    """

    @staticmethod
    def _high_medical_config(annual_cost):
        from ..config.financial_config import FinancialConfig

        cfg = FinancialConfig()
        cfg.apply_scenario(
            "high_medical",
            {
                "economy": {"inflation": 0.0},
                "healthcare": {
                    "medical_inflation_premium": 0.0,
                    "medical_cost_bands": [{"max_age": 200, "annual_cost": annual_cost}],
                },
            },
        )
        return cfg

    def _make_retiree(self, model, pretax_balance):
        from ..countries.us.agents.job401k import Job401kAccount
        from ..work.job import Job, Salary

        family = Family(model)
        person = Person(family=family, name="R", age=70, retirement_age=65, spending=Spending(model, base_annual=0))
        BankAccount(owner=person, company="Bank", balance=1000)
        job = Job(owner=person, company="Co", role="Retiree", salary=Salary(model, base_annual=0))
        Job401kAccount(job=job, pretax_balance=pretax_balance, roth_balance=0, growth_pct=0)  # isolate the draw
        return person

    def test_medical_costs_funded_from_401k_leave_no_phantom_debt(self):
        """Reviewer's repro: $2M pretax, $1k bank, $60k medical band => debt == 0 at year end."""
        model = LifeModel(start_year=2026, end_year=2026, config=self._high_medical_config(60000))
        person = self._make_retiree(model, pretax_balance=2_000_000)
        MedicalCosts(person)
        model.step_year()
        self.assertEqual(person.debt, 0)
        # The withdrawal actually happened (medical costs were funded from the 401k).
        self.assertLess(person.all_retirement_accounts[0].pretax_balance, 2_000_000)

    def test_ltc_episode_funded_from_401k_leaves_no_phantom_debt(self):
        """LTC variant: a $111,325/yr care episode funded from the 401k => debt == 0."""
        model = LifeModel(start_year=2026, end_year=2026, config=self._high_medical_config(0))
        person = self._make_retiree(model, pretax_balance=2_000_000)
        ltc = LongTermCare(person)
        ltc.in_care = True
        ltc.care_years_remaining = 2
        model.step_year()
        self.assertEqual(person.debt, 0)
        self.assertLess(person.all_retirement_accounts[0].pretax_balance, 2_000_000)


if __name__ == "__main__":
    unittest.main()
