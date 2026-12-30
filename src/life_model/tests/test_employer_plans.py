# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Employer plans and payroll benefits as parts of a job's pay that a country supplies.

The U.S. 401(k), self-employment plans and payroll benefits attach to a job as U.S. parts; a planned payroll
contribution goes to any account whose kind declares one; a stub country's group plan (ZZ) runs through the same
mechanism with no neutral change (a worksheet), and Canada's group plan has its structure with the law missing.
"""

import unittest
import warnings
from dataclasses import replace
from types import SimpleNamespace

from ..account.bank import BankAccount
from ..account.registered import RegisteredAccount
from ..account.rules import PayrollContribution
from ..countries.ca.accounts import CA_ACCOUNT_KINDS
from ..countries.ca.employer_plans import CAGroupPlan
from ..countries.ca.features import CountryFeatureMissing
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.employer_plans import US401kPlan, USSelfEmployedPlan
from ..countries.us.payroll_deductions import PayrollDeductions, USPayrollBenefits
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..tax.income import IncomeType
from ..work.employer_plan import EmployerPlan, PayPart
from ..work.job import Job, Payroll, Salary
from ..work.pay import BusinessProfit
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZZ_RSP
from .stub_countries.employer_plans import ZZGroupPlan
from .stub_countries.zz import ZZTaxSystem


def _us_person(model, name="Alex"):
    person = Person(Family(model), name, 40, 67, Spending(model, base_annual=0), state="TX")
    BankAccount(person, company="Bank", balance=10_000, interest_pct=0.0)
    return person


def _job(person, salary=120_000, **kwargs):
    return Job(person, company="Acme", salary=Salary(person.model, base_annual=salary), **kwargs)


def _run(model):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return model.run()


class TestUSPlansAreParts(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026)
        self.alex = _us_person(self.model)

    def test_a_401k_attaches_its_plan_to_its_job(self):
        job = _job(self.alex)
        account = Job401kAccount(job, pretax_contrib_pct=6)
        (plan,) = job.plans
        self.assertIsInstance(plan, US401kPlan)
        self.assertIs(plan.account, account)
        self.assertIs(job.retirement_account, account)
        # Setting the same account again keeps the one plan; a second 401(k) on the job replaces it.
        job.retirement_account = account
        self.assertEqual(len(job.plans), 1)
        second = Job401kAccount(job, roth_contrib_pct=3)
        self.assertEqual([p.account for p in job.plans], [second])

    def test_the_self_employment_plans(self):
        ira = TraditionalIRA(self.alex, balance=0.0)
        business = Job(
            self.alex,
            company="Acme",
            salary=Salary(self.model, base_annual=120_000),
            pay=BusinessProfit(sep_account=ira, plan_contribution_percent=20),
        )
        (sep,) = business.plans
        self.assertIsInstance(sep, USSelfEmployedPlan)
        self.assertTrue(sep.active)
        self.assertFalse(sep.solo)
        solo = Job401kAccount(business, pretax_contrib_pct=10)
        self.assertEqual([type(p) for p in business.plans], [USSelfEmployedPlan, USSelfEmployedPlan])
        self.assertTrue(business.plans[1].solo)
        # A SEP gives way to a solo 401(k) on the same job.
        self.assertFalse(sep.active)
        self.assertIs(business.retirement_account, solo)

    def test_payroll_deductions_and_a_payroll_hsa_plan_share_one_benefits_part(self):
        hsa = HealthSavingsAccount(self.alex, growth_pct=0, employer_contribution_annual=0)
        job = _job(self.alex, payroll=PayrollDeductions(health_premium_monthly=100))
        Job401kAccount(job, pretax_contrib_pct=5)
        self.alex.add_contribution_plan(ContributionPlan(hsa, amount_annual=1_200, source="payroll"))
        parts = job.pay_parts()
        self.assertEqual([type(p) for p in parts], [US401kPlan, USPayrollBenefits])
        self.assertIs(parts[1], job.pay_part(USPayrollBenefits.key, USPayrollBenefits))

    def test_planned_payroll_contributions_go_to_a_kind_that_declares_them(self):
        job = _job(self.alex)
        k401 = Job401kAccount(job)
        plan = ContributionPlan(k401, pct_of_pay=4, source="payroll", bucket="roth")
        self.assertTrue(plan.elects)
        self.assertTrue(plan.is_401k)
        self.alex.add_contribution_plan(plan)
        self.assertEqual(k401.roth_contrib_percent, 4)
        ira = TraditionalIRA(self.alex, balance=0.0)
        with self.assertRaisesRegex(ValueError, "payroll contributions go to an account whose kind takes them"):
            ContributionPlan(ira, amount_annual=1_000, source="payroll")
        with self.assertRaisesRegex(ValueError, r"401\(k\) contributions come from payroll"):
            ContributionPlan(k401, amount_annual=1_000)


class _PlannedPart(PayPart):
    """A test country's part booking planned payroll contributions into a registered account: each month's
    amount of the plan (``ContributionPlan.month_amount``) leaves the take-home pay."""

    key = "zz_planned"
    order = 20

    def on_paycheck(self, job, paycheck, booked):
        year, month = job.model.year, job.model.month
        amount = sum(
            plan.month_amount(year, month, paycheck.gross) for plan in job.owner.payroll_contribution_plans(job)
        )
        return paycheck.with_items(self, zz_planned=amount)

    def deductions(self, paycheck):
        return (paycheck.zz_planned,)

    def apply(self, job, delta, pay_to):
        for plan in job.owner.payroll_contribution_plans(job):
            plan.account.contribute(delta.zz_planned, from_account=pay_to, explicit=True)


class _ZZ(unittest.TestCase):
    def setUp(self):
        self.zz, self.zy = register_stub_countries(self)
        self.model = LifeModel(start_year=2030, end_year=2030, seed=1, checks="strict", config=stub_fx_config())
        self.zed = Person(Family(self.model), "Zed", 45, 65, Spending(self.model, base_annual=0), country="ZZ")
        self.bank = BankAccount(self.zed, company="ZZ Bank", balance=10_000, interest_pct=0.0, currency="ZZD")
        self.job = Job(self.zed, company="ZZ Co", salary=Salary(self.model, base_annual=60_000))


class TestPayrollContributionByKind(_ZZ):
    def test_a_kind_declaring_a_payroll_part_takes_planned_payroll_contributions(self):
        kind = replace(ZZ_RSP, payroll=PayrollContribution(part=lambda job: job.pay_part("zz_planned", _PlannedPart)))
        rsp = RegisteredAccount(self.zed, kind, growth_pct=0.0)
        self.zed.add_contribution_plan(ContributionPlan(rsp, pct_of_pay=2, source="payroll"))
        _run(self.model)
        self.assertAlmostEqual(rsp.balance, 1_200.0, places=6)
        self.assertAlmostEqual(self.job._ytd.cash_left(), 60_000.0 - 1_200.0, places=6)

    def test_a_kind_without_one_refuses_them(self):
        rsp = RegisteredAccount(self.zed, ZZ_RSP, growth_pct=0.0)
        with self.assertRaisesRegex(ValueError, "payroll contributions go to an account whose kind takes them"):
            ContributionPlan(rsp, amount_annual=1_200, source="payroll")


class TestZZGroupPlan(_ZZ):
    """Worksheet: a ZZ resident earning 60,000 ZZD in 2030 (5,000 a month), a group plan of 5% from the employee and
    3% from the employer into a zz_rsp (room 10,000 ZZD). Each month 250 leaves the take-home pay and 150 more comes
    from the employer: 4,800 for the year. ZZ taxes 10% of the resident income, 60,000 of wages plus the employer's
    1,800 (a taxable benefit), less the 4,800 of zz_rsp contributions it deducts: 10% of 57,000 is 5,700."""

    def test_the_plan_contributes_and_zz_taxes_the_pay_by_its_own_rules(self):
        rsp = RegisteredAccount(self.zed, ZZ_RSP, growth_pct=0.0)
        plan = self.job.add_plan(ZZGroupPlan(rsp, employee_pct=5, employer_pct=3))
        self.assertEqual(self.job.plans, (plan,))
        self.assertIsInstance(plan, EmployerPlan)
        _run(self.model)
        self.assertAlmostEqual(rsp.balance, 4_800.0, places=6)
        self.assertAlmostEqual(self.job.stat_retirement_contrib, 3_000.0, places=6)
        self.assertAlmostEqual(self.job.stat_retirement_match, 1_800.0, places=6)
        ytd = self.job._ytd
        self.assertAlmostEqual(ytd.zz_employee, 3_000.0, places=6)
        self.assertAlmostEqual(ytd.cash_left(), 57_000.0, places=6)
        # The pay stays taxable wages and payroll wages.
        self.assertAlmostEqual(ytd.taxable_wages, 60_000.0, places=6)
        self.assertAlmostEqual(ytd.payroll_wages, 60_000.0, places=6)
        result, _inputs = self.zz.settled[(2030, self.zed.unique_id)]
        self.assertAlmostEqual(result.detail.resident_income, 61_800.0, places=6)
        self.assertAlmostEqual(result.detail.deduction, 4_800.0, places=6)
        self.assertAlmostEqual(result.detail.resident_tax, 5_700.0, places=6)


class TestCAGroupPlan(unittest.TestCase):
    def setUp(self):
        self.kinds = {kind.code: kind for kind in CA_ACCOUNT_KINDS}

    def test_it_takes_a_group_rrsp_or_a_dc_rpp(self):
        for code in ("rrsp", "rpp_dc"):
            plan = CAGroupPlan(SimpleNamespace(kind=self.kinds[code]), employee_pct=5, employer_pct=5)
            self.assertIsInstance(plan, EmployerPlan)
        with self.assertRaisesRegex(ValueError, "not a tfsa"):
            CAGroupPlan(SimpleNamespace(kind=self.kinds["tfsa"]), employee_pct=5)

    def test_its_contributions_are_the_group_plans_feature(self):
        plan = CAGroupPlan(SimpleNamespace(kind=self.kinds["rpp_dc"]), employee_pct=5, employer_pct=5)
        job = SimpleNamespace()
        for call in (
            lambda: plan.on_paycheck(job, Payroll(gross=5_000.0), Payroll()),
            lambda: plan.apply(job, Payroll(gross=5_000.0), None),
        ):
            with self.assertRaises(CountryFeatureMissing) as caught:
                call()
            self.assertEqual(caught.exception.feature, "group_plans")


class TestPaycheck(unittest.TestCase):
    def test_an_item_reads_as_an_attribute_and_sums_by_name(self):
        part = _PlannedPart()
        one = Payroll(gross=100.0).with_items(part, zz_planned=10.0)
        two = Payroll(gross=50.0).with_items(part, zz_planned=5.0)
        total = one + two
        self.assertEqual((total.gross, total.zz_planned, total.parts), (150.0, 15.0, (part,)))
        self.assertEqual((one - two).zz_planned, 5.0)
        self.assertEqual(Payroll().pretax, 0.0)
        self.assertEqual(total.cash_left(), 135.0)
        self.assertTrue(one.is_close(Payroll(gross=100.0).with_items(part, zz_planned=10.0)))
        self.assertFalse(one.is_close(two))
        with self.assertRaises(AttributeError):
            _ = Payroll()._private


class TestWageEntry(unittest.TestCase):
    def test_a_us_paycheck_carries_its_gross_pay_and_pre_tax_items(self):
        model = LifeModel(start_year=2026, end_year=2026)
        alex = _us_person(model)
        HealthSavingsAccount(alex, growth_pct=0, employer_contribution_annual=0)
        job = _job(alex, payroll=PayrollDeductions(health_premium_monthly=100, hsa_employee_annual=1_200))
        Job401kAccount(job, pretax_contrib_pct=10, roth_contrib_pct=5)
        model.step()
        (entry,) = [e for e in alex.income.entries if e.income_type == IncomeType.WAGES]
        # 10,000 a month: 1,000 deferred pre-tax (the 500 Roth is not pre-tax), 100 of premiums and 100 to the HSA
        # excluded from both wages and FICA wages.
        self.assertAlmostEqual(entry.amount, 8_800.0, places=6)
        self.assertAlmostEqual(entry.fica_wages, 9_800.0, places=6)
        self.assertEqual(
            entry.attributes,
            {
                "gross": 10_000.0,
                "deferral:401k": 1_000.0,
                "section_125:premiums": 100.0,
                "section_125:health_fsa": 0.0,
                "section_125:hsa": 100.0,
                "section_125:dependent_care_fsa": 0.0,
                "section_132:commuter": 0.0,
            },
        )


class _Deferral(EmployerPlan):
    """A test plan deferring ``pct`` of the gross pay before tax (out of taxable wages, not payroll wages), paid to a
    plan outside the household; its breakdown key is ``"deferral:test"``."""

    def __init__(self, pct: float):
        super().__init__(None)
        self.pct = pct

    def on_paycheck(self, job, paycheck, booked):
        return paycheck.with_items(self, test_deferral=paycheck.gross * self.pct / 100)

    def deferred(self, paycheck):
        return (paycheck.test_deferral,)

    def deductions(self, paycheck):
        return (paycheck.test_deferral,)

    def breakdown(self, paycheck):
        return {"deferral:test": paycheck.test_deferral}

    def apply(self, job, delta, pay_to):
        job.model.ledger.post(delta.test_deferral, FlowKind.OTHER, from_account=pay_to, sink="test plan")


class TestEachSystemCharacterizesThePay(unittest.TestCase):
    """Worksheet: a ZZ resident earning 60,000 ZZD in 2030 (5,000 a month) defers 10% before tax into a test plan.
    Each wage entry's amount is 4,500 (the job's taxable wages) and its attributes carry the gross 5,000 and the
    500 deferral. ZZ as packaged taxes the amount: 10% of 54,000 is 5,400. A ZZ that excludes no other plan's
    deferral (``wages_at_gross``) taxes the gross pay: 10% of 60,000 is 6,000."""

    def household(self, zz):
        register_stub_countries(self, zz=zz)
        model = LifeModel(start_year=2030, end_year=2030, seed=1, checks="strict", config=stub_fx_config())
        zed = Person(Family(model), "Zed", 45, 65, Spending(model, base_annual=0), country="ZZ")
        BankAccount(zed, company="ZZ Bank", balance=10_000, interest_pct=0.0, currency="ZZD")
        job = Job(zed, company="ZZ Co", salary=Salary(model, base_annual=60_000))
        job.add_plan(_Deferral(10))
        return model, zed

    def test_zz_taxes_the_amount_or_the_gross_pay(self):
        for wages_at_gross, income, tax in ((False, 54_000.0, 5_400.0), (True, 60_000.0, 6_000.0)):
            with self.subTest(wages_at_gross=wages_at_gross):
                zz = ZZTaxSystem(wages_at_gross=wages_at_gross)
                model, zed = self.household(zz)
                _run(model)
                result = zz.settled[(2030, zed.unique_id)][0]
                self.assertAlmostEqual(result.detail.resident_income, income, places=6)
                self.assertAlmostEqual(result.detail.resident_tax, tax, places=6)
                self.doCleanups()

    def test_the_wage_entry_carries_the_gross_and_the_deferral(self):
        model, zed = self.household(ZZTaxSystem())
        for _ in range(6):
            model.step()
        wages = [e for e in zed.income.entries if e.income_type == IncomeType.WAGES]
        self.assertEqual(len(wages), 6)
        for entry in wages:
            self.assertAlmostEqual(entry.amount, 4_500.0, places=6)
            self.assertAlmostEqual(entry.fica_wages, 5_000.0, places=6)
            self.assertEqual(entry.attributes, {"gross": 5_000.0, "deferral:test": 500.0})
