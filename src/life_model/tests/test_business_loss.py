# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a business loss does to later U.S. returns: the net operating loss carryover (IRC §172) and the qualified
business loss carryover (§199A(c)(2)).

The loss is 2026's, and the returns after it 2027's and later, with no inflation. A $100,000 profit is $92,935 of AGI after
half the self-employment tax, and $76,335 of taxable income after 2027's $16,600 standard deduction."""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.profile import us_profile
from ..countries.us.reconcile.reconciliation import schedule_lines
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.net_operating_loss import net_operating_loss, net_operating_loss_deduction
from ..countries.us.tax.payments import EstimatedPayments
from ..countries.us.tax.qbi import qbi_deduction
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit

PROFIT = 100_000
AGI = 92_935.23
STANDARD = 16_600
LIMIT = 0.8 * (AGI - STANDARD)


def _model(years: int = 4) -> LifeModel:
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 0.0}})
    return LifeModel(start_year=2026, end_year=2025 + years, config=config, checks="strict")


def _person(model: LifeModel, name: str = "Alex", age: int = 45, family=None, spending: float = 0) -> Person:
    person = Person(family or Family(model), name, age=age, retirement_age=90, spending=Spending(model, spending))
    BankAccount(person, company="Bank", balance=600_000, interest_pct=0)
    return person


def _business(person: Person, profit: float) -> Job:
    """A business with $100,000 of receipts, and the expenses that leave ``profit``."""
    salary = Salary(person.model, base_annual=PROFIT, raise_pct=0)
    return Job(person, company="Self", role="R", salary=salary, pay=BusinessProfit(expenses_annual=PROFIT - profit))


def _job(person: Person, pay: float, **kwargs) -> Job:
    return Job(person, company="Co", role="R", salary=Salary(person.model, base_annual=pay, raise_pct=0), **kwargs)


def _after_a_loss(person: Person, loss: float, years: int = 3) -> list:
    """The returns of a year with ``loss`` and of the next ``years - 1``, each with $100,000 of profit."""
    pay = BusinessProfit(expenses_annual=PROFIT + loss)
    Job(person, company="Self", role="R", salary=Salary(person.model, base_annual=PROFIT, raise_pct=0), pay=pay)
    returns = []
    for _ in range(years):
        year = person.model.year
        person.model.step_year()
        returns.append(us_profile(person).tax_returns[year])
        pay.expenses_annual = 0
    return returns


def _nol(tax_return) -> float:
    return -tax_return.other_income_by_source.get("net_operating_loss", 0.0)


class TestTheRules(unittest.TestCase):
    def test_a_loss_larger_than_the_other_business_income(self):
        self.assertEqual(net_operating_loss(-50_000, 0, 0), 50_000)
        self.assertEqual(net_operating_loss(40_000, 0, 60_000), 0)

    def test_nonbusiness_deductions_only_offset_nonbusiness_income(self):
        self.assertEqual(net_operating_loss(-50_000, 2_000, 16_100), 50_000)
        self.assertEqual(net_operating_loss(-50_000, 20_000, 16_100), 46_100)
        self.assertEqual(net_operating_loss(-50_000, 90_000, 16_100), 0)

    def test_the_deduction_is_at_most_80_percent_of_taxable_income(self):
        self.assertEqual(net_operating_loss_deduction(50_000, 100_000), 50_000)
        self.assertEqual(net_operating_loss_deduction(150_000, 100_000), 80_000)
        self.assertEqual(net_operating_loss_deduction(150_000, -5), 0)

    def test_a_carried_business_loss_reduces_the_qualified_income(self):
        config = FinancialConfig()
        params = config.year_view(config.tax_year(2026)).tax.federal.qbi
        carried = qbi_deduction(50_000, 80_000, 0, FilingStatus.SINGLE, params, loss_carryforward=20_000)
        self.assertEqual((carried.qbi, carried.deduction), (30_000, 6_000))
        rest = qbi_deduction(50_000, 80_000, 0, FilingStatus.SINGLE, params, loss_carryforward=70_000)
        self.assertEqual((rest.qbi, rest.deduction), (-20_000, 0))


class TestLaterReturns(unittest.TestCase):
    def test_a_loss_is_deducted_the_next_year(self):
        person = _person(_model())
        _, second, third = _after_a_loss(person, 50_000)
        self.assertAlmostEqual(_nol(second), 50_000, places=2)
        self.assertAlmostEqual(second.agi, AGI - 50_000, places=1)
        # The business deduction is on the profit less the loss, and at most 20% of taxable income.
        self.assertAlmostEqual(second.qualified_business_income, AGI - 50_000, places=1)
        self.assertAlmostEqual(second.qbi_deduction, 0.2 * (AGI - 50_000 - STANDARD), places=1)
        self.assertEqual(_nol(third), 0)
        self.assertAlmostEqual(third.agi, AGI, places=1)
        self.assertAlmostEqual(third.qualified_business_income, AGI, places=1)

    def test_a_large_loss_is_deducted_over_several_years(self):
        person = _person(_model())
        _, second, third, fourth = _after_a_loss(person, 150_000, years=4)
        for tax_return, used in ((second, LIMIT), (third, LIMIT), (fourth, 150_000 - 2 * LIMIT)):
            self.assertAlmostEqual(_nol(tax_return), used, places=1)
        # The profits absorb the qualified loss without the 80% limit: 92,935, then the last 57,065.
        self.assertEqual(second.qbi_deduction, 0)
        self.assertAlmostEqual(third.qualified_business_income, 2 * AGI - 150_000, places=1)
        self.assertAlmostEqual(fourth.qualified_business_income, AGI, places=1)
        profile = us_profile(person)
        self.assertEqual((profile.net_operating_loss_carryforward, profile.qbi_loss_carryforward), (0, 0))

    def test_self_employment_tax_does_not_count_the_loss(self):
        with_loss = _after_a_loss(_person(_model()), 50_000)[1]
        without = _after_a_loss(_person(_model()), -PROFIT)[1]
        self.assertAlmostEqual(with_loss.self_employment_tax, without.self_employment_tax, places=2)

    def test_wages_absorb_the_loss_but_not_the_qualified_loss(self):
        person = _person(_model())
        _job(person, 90_000)
        first, second = _after_a_loss(person, 50_000, years=2)
        self.assertAlmostEqual(first.agi, 40_000, places=2)
        self.assertEqual(_nol(second), 0)
        self.assertAlmostEqual(second.qualified_business_income, AGI - 50_000, places=1)

    def test_years_without_a_business_keep_the_qualified_loss(self):
        person = _person(_model())
        _job(person, 90_000)
        business = _business(person, -50_000)
        person.model.step_year()
        business.retire()
        person.model.step_year()
        self.assertAlmostEqual(us_profile(person).qbi_loss_carryforward, 50_000, places=2)

    def test_only_the_standard_deduction_is_wasted(self):
        # A pension of 20,000 is not business income: 3,900 of it is left after the standard deduction.
        person = _person(_model())
        person.income.add(IncomeType.PENSION, 20_000)
        _after_a_loss(person, 50_000, years=1)
        self.assertAlmostEqual(us_profile(person).net_operating_loss_carryforward, 46_100, places=2)

    def test_a_capital_loss_is_not_part_of_it(self):
        person = _person(_model())
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -10_000)
        _after_a_loss(person, 50_000, years=1)
        self.assertAlmostEqual(us_profile(person).net_operating_loss_carryforward, 50_000, places=2)
        # The return deducts 3,000 of it, which uses none up: the taxable income is negative without it (IRC §1212(b)(2)).
        self.assertAlmostEqual(us_profile(person).capital_loss_carryforward, 10_000, places=2)

    def test_schedule_1_shows_it_on_its_own_line(self):
        second = _after_a_loss(_person(_model()), 50_000, years=2)[1]
        schedule = schedule_lines(second)["1"]
        self.assertAlmostEqual(schedule["8a"], -50_000, places=2)
        self.assertAlmostEqual(schedule["8z"], 0, places=2)


class TestCouples(unittest.TestCase):
    def _couple(self, model: LifeModel) -> tuple[Person, Person]:
        family = Family(model)
        alex = _person(model, family=family)
        sam = _person(model, "Sam", family=family)
        alex.get_married(sam)
        _job(sam, 60_000)
        return alex, sam

    def test_the_loss_is_the_owner_s(self):
        alex, sam = self._couple(_model())
        _after_a_loss(alex, 150_000, years=1)
        self.assertAlmostEqual(us_profile(alex).net_operating_loss_carryforward, 90_000, places=2)
        self.assertAlmostEqual(us_profile(alex).qbi_loss_carryforward, 150_000, places=2)
        self.assertEqual(us_profile(sam).net_operating_loss_carryforward, 0)
        self.assertEqual(us_profile(sam).qbi_loss_carryforward, 0)

    def test_it_ends_with_the_owner(self):
        model = _model()
        alex, sam = self._couple(model)
        _after_a_loss(alex, 150_000, years=1)
        alex.die()
        model.step_year()
        model.step_year()
        self.assertEqual(_nol(us_profile(sam).tax_returns[2028]), 0)
        self.assertAlmostEqual(us_profile(sam).tax_returns[2028].agi, 60_000, places=2)


class TestSettlement(unittest.TestCase):
    """The deduction depends on the year's income, so every tax computation figures it again."""

    def _in_december(self) -> tuple[Person, object]:
        model = _model()
        person = _person(model)
        _after_a_loss(person, 150_000, years=1)
        for _ in range(11):
            model.step()
        return person, PaymentUnit.for_member(person).coordinator.filing_units("US")[0].state

    def test_computing_again_changes_nothing(self):
        _, unit = self._in_december()
        first = unit.get_income_taxes_due().total
        self.assertEqual(unit.get_income_taxes_due().total, first)

    def test_a_prospective_withdrawal_raises_the_deduction(self):
        _, unit = self._in_december()
        unit.get_income_taxes_due()
        without = unit.agi()
        unit.get_income_taxes_due(10_000)
        self.assertAlmostEqual(unit.agi(10_000), without + 2_000, places=2)

    def test_a_projection_leaves_the_ledger_alone(self):
        person, unit = self._in_december()
        before = [(e.source, e.amount) for e in person.income.entries]
        unit.projected_taxes()
        self.assertEqual([(e.source, e.amount) for e in person.income.entries], before)

    def test_withdrawals_for_the_bills_are_sized_with_it(self):
        # Strict: the draw covers the bills and the tax, and no more.
        model = _model()
        person = _person(model, age=66, spending=90_000)
        person.bank_accounts[0].balance = 250_000
        TraditionalIRA(person, balance=1_500_000, growth_pct=0)
        business = _business(person, -150_000)
        model.step_year()
        business.retire()
        for _ in range(3):
            model.step_year()
        self.assertGreater(_nol(us_profile(person).tax_returns[2028]), 0)
        self.assertEqual(us_profile(person).qbi_loss_carryforward, 150_000)

    def test_with_withholding_and_estimated_payments(self):
        model = _model()
        person = _person(model)
        _job(person, 30_000, payroll=PayrollDeductions(withholding="w4_default"))
        us_profile(person).estimated_payments = EstimatedPayments(policy="current_year", prior_year_tax=5_000)
        _, second = _after_a_loss(person, 100_000, years=2)
        self.assertAlmostEqual(_nol(second), 70_000, places=2)
        self.assertEqual(second.estimated_tax_penalty, 0)


if __name__ == "__main__":
    unittest.main()
