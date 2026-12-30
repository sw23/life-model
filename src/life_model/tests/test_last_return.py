# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The last return of a household: someone who dies with no one to inherit still files for the year (IRC §6012(b)(1)), and
their estate pays the tax, or takes the refund, before it is dissolved.

Worked figures for 2026, by hand. Single: 16,100 standard deduction, 10% to 12,400, 12% to 50,400, 22% to 105,700 and 24%
above. Joint: 32,200, and 10% to 24,800, 12% to 100,800, 22% to 211,400. Payroll tax is 7.65% of the wages.

* Sam alone, nine months of 200,000: 150,000 - 16,100 = 133,900. 1,240 + 4,560 + 12,166 + 6,768 = 24,734, and 11,475 of
  payroll tax: 36,209.
* Sam (six months of 200,000) and Kim (nine months of 60,000), married, on a joint return (§6013(a)(2) and (3)): 145,000 -
  32,200 = 112,800. 2,480 + 9,120 + 2,640 = 14,240, and 11,092.50: 25,332.50.
* 80,000 from an IRA at 70, single: 2,050 more for age and a senior deduction of 6,000 less 6% of 5,000 leave 56,150.
  1,240 + 4,560 + 1,265 = 7,065.
"""

import unittest
import warnings
from unittest import mock

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..api import montecarlo_summary
from ..charity.donation import Donation
from ..config.financial_config import FinancialConfig
from ..countries import get_country
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.inherited import InheritedPretaxAccount, InheritedRothAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.person_rules import withdraw_from_pretax_accounts
from ..countries.us.tax.payments import FlatWithholding
from ..countries.us.tax_system import US_TAX_SYSTEM, USTaxSystem
from ..death import Charge
from ..dependents.child import Child
from ..estate.trust import Trust, TrustType
from ..healthcare import MedicalCosts
from ..housing.home import Home, HomeExpenses, Mortgage
from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType
from ..lifeevents import LifeEvent, LifeEvents
from ..model import EventKind, LifeModel
from ..montecarlo import MonteCarlo
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from .stub_countries import ZYTaxSystem, stub_fx_config

YEAR = 2026
ALONE, JOINT = 36_209.0, 25_332.5


class _Case(unittest.TestCase):
    def setUp(self):
        self.start()

    def start(self, end=YEAR + 1, config=None, **options):
        self.model = LifeModel(start_year=YEAR, end_year=end, seed=1, config=config, checks="strict", **options)
        self.family = Family(self.model)
        self.events = []

    def person(self, name, salary=0, age=45, bank=500_000, spending=0, **job):
        person = Person(self.family, name, age, 100, Spending(self.model, spending), state="TX")
        if bank is not None:
            BankAccount(person, company="Bank", balance=bank, interest_pct=0)
        if salary:
            Job(person, company="Co", role="Analyst", salary=Salary(self.model, base_annual=salary), **job)
        return person

    def dies(self, person, after, year=YEAR):
        """``person`` dies at the end of month ``after`` (0: before anything in January)."""
        stage = "post_step" if after else "events"
        self.events.append(LifeEvent(year, "death", person.die, month=max(after, 1), stage=stage))

    def run_model(self):
        LifeEvents(self.model, self.events)
        self.result = self.model.run()
        self.frame = self.result.model_frame.set_index("Year")
        self.assertEqual(float(self.frame["Net Worth"].iloc[-1]), 0)
        self.assertTrue(all(record.ok for record in self.result.conservation()))
        return self.result

    def returns(self, year=YEAR):
        return {r.member_names: r for r in self.model.tax_returns.for_year(year)}

    def taxes(self, year=YEAR):
        return float(self.frame.loc[year, "Taxes"])

    def flows(self, **wanted):
        return sum(e.amount for e in self.model.ledger.entries if all(getattr(e, k) == v for k, v in wanted.items()))

    def paid(self):
        """What left the household's accounts for its tax balances."""
        return sum(
            e.amount
            for e in self.model.ledger.entries
            if e.kind == "transfer" and (e.to_account or "").startswith("TaxDue:")
        )

    def messages(self):
        return [event.message for event in self.model.event_log.list]


class TestWhoFiles(_Case):
    def test_one_person_alone(self):
        sam = self.person("Sam", 200_000)
        self.dies(sam, 9)
        self.run_model()
        ((names, filed),) = self.returns().items()
        self.assertEqual((names, filed.filing_status), (("Sam",), "SINGLE"))
        self.assertAlmostEqual(filed.total_tax, ALONE, places=2)
        self.assertAlmostEqual(self.taxes(), ALONE, places=2)
        self.assertAlmostEqual(float(self.frame.loc[YEAR, "Federal Taxes"]), 24_734, places=2)
        self.assertEqual(self.taxes(YEAR + 1), 0)
        self.assertEqual(self.returns(YEAR + 1), {})
        self.assertAlmostEqual(self.paid(), ALONE, places=2)
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 650_000 - ALONE, places=2)
        self.assertIn("Sam's estate paid $36,209 of tax", " ".join(self.messages()))

    def test_retirement_money_drawn_before_the_death(self):
        kim = self.person("Kim", age=70)
        TraditionalIRA(kim, balance=500_000, growth_pct=0)
        self.events.append(LifeEvent(YEAR, "draw", lambda: withdraw_from_pretax_accounts(kim, 80_000), month=3))
        self.dies(kim, 9)
        self.run_model()
        self.assertAlmostEqual(self.taxes(), 7_065, places=2)
        # What is left in the IRA is no income of the last return (§691(a)).
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 1_000_000 - 7_065, places=2)

    def test_both_spouses_in_one_year(self):
        for first, second, tax in ((6, 9, JOINT), (9, 9, 25_240 + 14_917.5)):
            with self.subTest(first=first):
                self.start()
                sam, kim = self.person("Sam", 200_000), self.person("Kim", 60_000)
                sam.get_married(kim)
                self.dies(sam, first)
                self.dies(kim, second)
                self.run_model()
                ((names, filed),) = self.returns().items()
                self.assertEqual((names, filed.filing_status), (("Kim", "Sam"), "MARRIED_FILING_JOINTLY"))
                self.assertAlmostEqual(self.taxes(), tax, places=2)
                self.assertAlmostEqual(self.paid(), tax, places=2)

    def test_someone_who_was_settling_anothers_return(self):
        # Sam: 100,000 - 16,100 = 83,900, 13,170 and 7,650. Lee: 30,000 - 16,100 = 13,900, 1,420 and 2,295.
        sam, lee = self.person("Sam", 200_000), self.person("Lee", 40_000)
        self.dies(sam, 6)
        self.dies(lee, 9)
        self.run_model()
        self.assertEqual({r.filing_status for r in self.returns().values()}, {"SINGLE"})
        taxes = {names[0]: filed.total_tax for names, filed in self.returns().items()}
        self.assertAlmostEqual(taxes["Sam"], 20_820, places=2)
        self.assertAlmostEqual(taxes["Lee"], 3_715, places=2)
        self.assertAlmostEqual(self.taxes(), 24_535, places=2)
        self.assertAlmostEqual(self.paid(), 24_535, places=2)

    def test_a_child_left_behind_is_on_the_return(self):
        # Nobody else can claim them: head of household and the whole child tax credit (§24(f), §443(a)(2)).
        sam = self.person("Sam", 200_000)
        Child(sam, "Junior", YEAR - 6, cost_annual=0)
        self.dies(sam, 9)
        self.run_model()
        (filed,) = self.returns().values()
        self.assertEqual(filed.filing_status, "HEAD_OF_HOUSEHOLD")
        self.assertAlmostEqual(filed.credits["child_tax_credit"], 2_200)


class TestWhen(_Case):
    def test_before_anything_is_earned(self):
        sam = self.person("Sam", 200_000)
        sam.die()
        self.run_model()
        self.assertEqual(self.taxes(), 0)
        self.assertEqual(len(self.returns()), 1)
        self.assertEqual(self.paid(), 0)
        self.assertFalse([m for m in self.messages() if "of tax" in m])

    def test_once_in_any_month(self):
        for end in (YEAR, YEAR + 1):
            for stage in ("pre_step", "events", "post_step"):
                for month in (1, 12):
                    with self.subTest(end=end, stage=stage, month=month):
                        self.start(end)
                        sam = self.person("Sam", 200_000)
                        self.events.append(LifeEvent(YEAR, "death", sam.die, month=month, stage=stage))
                        self.run_model()
                        (filed,) = self.returns().values()
                        self.assertAlmostEqual(self.taxes(), filed.total_tax, places=2)
                        self.assertAlmostEqual(self.paid(), filed.total_tax, places=2)
                        self.assertAlmostEqual(filed.wages, 200_000 * month / 12, delta=200_000 / 12 + 1)

    def test_last_years_balance_is_paid_too(self):
        # The balance due in April is an earlier year's tax: the estate pays it, and no year reports it again.
        sam = self.person("Sam", 200_000, payroll=PayrollDeductions(withholding=FlatWithholding(pct=5)))
        self.dies(sam, 1, YEAR + 1)
        self.run_model()
        first, second = (next(iter(self.returns(year).values())) for year in (YEAR, YEAR + 1))
        self.assertGreater(first.amount_owed, 20_000)
        self.assertAlmostEqual(self.taxes(YEAR + 1), second.total_tax, places=2)
        # January's return is a refund, which stays with the estate.
        self.assertAlmostEqual(self.paid(), first.amount_owed, delta=0.02)
        self.assertIn(
            f"- last year's balance due, in what the estate owed: ${first.amount_owed:,.0f}\n",
            self.result.explain(YEAR + 1),
        )

    def test_last_years_refund_is_named(self):
        # Both years' refunds are left to the estate. Cash paid January's spending and what was withheld from its pay.
        sam = self.person(
            "Sam", 200_000, spending=12_000, payroll=PayrollDeductions(withholding=FlatWithholding(pct=40))
        )
        self.dies(sam, 1, YEAR + 1)
        self.run_model()
        first, second = (next(iter(self.returns(year).values())) for year in (YEAR, YEAR + 1))
        last, this = first.overpayment, second.overpayment
        self.assertGreater(min(last, this), 5_000)
        story = self.result.explain(YEAR + 1)
        self.assertIn(f"- tax refund, left to the estate: ${last + this:,.0f}\n", story)
        self.assertIn(f"- last year's refund, in what the estate was owed: ${last:,.0f}\n", story)
        bills = 1_000 + second.total_tax
        self.assertIn(f"- from cash on hand (income and bank balances): ${bills + this:,.0f}\n", story)

    def test_last_years_refund_pays_this_years_tax(self):
        sam = self.person("Sam", 200_000, payroll=PayrollDeductions(withholding=FlatWithholding(pct=40)))
        TraditionalIRA(sam, balance=300_000, growth_pct=0)
        self.events.append(LifeEvent(YEAR + 1, "draw", lambda: withdraw_from_pretax_accounts(sam, 200_000), month=1))
        self.dies(sam, 1, YEAR + 1)
        self.run_model()
        last = next(iter(self.returns(YEAR).values())).overpayment
        story = self.result.explain(YEAR + 1)
        self.assertIn(f"- directly from Sam's tax refund due: ${last:,.0f}\n", story)
        self.assertIn(f"- last year's refund, in what the estate was owed: ${last:,.0f}\n", story)
        self.assertNotIn("tax refund, left to the estate", story)


class TestWithheld(_Case):
    def left(self, withholding):
        self.start()
        job = {"payroll": PayrollDeductions(withholding=withholding)} if withholding else {}
        sam = self.person("Sam", 200_000, **job)
        self.dies(sam, 9)
        self.run_model()
        self.assertAlmostEqual(self.taxes(), ALONE, places=2)
        return self.flows(sink="dissolved estate")

    def test_the_refund_joins_the_estate(self):
        # Nine months are withheld for as at a whole year's pay, so there is a refund. It changes when the tax is paid only.
        self.assertAlmostEqual(self.left("w4_default"), self.left(None), delta=0.02)
        self.left("w4_default")
        (filed,) = self.returns().values()
        self.assertGreater(filed.overpayment, 1_000)
        self.assertAlmostEqual(
            self.flows(from_account=f"TaxRefund:{filed.unit_id}", sink="dissolved estate"),
            filed.overpayment,
            delta=0.02,
        )
        self.assertTrue(filed.settled_by_estate)
        story = self.result.explain(YEAR)
        self.assertIn("settled by the estate at the death", story)
        self.assertRegex(story, r"- tax refund, left to the estate: \$2,81[67]\n")
        self.assertNotIn("last year's refund", story)
        self.assertNotIn("due next April", story)


class TestWhatPays(_Case):
    def test_an_estate_too_small(self):
        # 150,000 earned, 149,000 spent and 10,000 in the bank: 11,000 of the 36,209 can be paid.
        sam = self.person("Sam", 200_000, bank=10_000, spending=149_000 * 12 / 9)
        self.dies(sam, 9)
        self.run_model()
        self.assertAlmostEqual(self.taxes(), ALONE, places=2)
        self.assertAlmostEqual(self.paid(), 11_000, places=2)
        self.assertAlmostEqual(self.flows(source="debts discharged with the estate"), ALONE - 11_000, places=2)
        self.assertEqual(self.flows(sink="dissolved estate"), 0)
        self.assertFalse([e for e in self.model.event_log.list if e.kind == EventKind.SHORTFALL_DEBT])
        self.assertIn("it could not pay $25,209 more", " ".join(self.messages()))
        story = self.result.explain(YEAR)
        self.assertIn(
            "- tax due that the estate paid, counted above: $11,000\n- tax due that the estate could not pay: $25,209\n",
            story,
        )
        self.assertNotIn("payable next April", story)

    def test_an_unpaid_last_bill_is_no_failed_trial(self):
        def trial(seed):
            self.start()
            sam = self.person("Sam", 200_000, bank=10_000, spending=149_000 * 12 / 9)
            self.dies(sam, 9)
            LifeEvents(self.model, self.events)
            return self.model

        study = MonteCarlo(trial, n=2, seed=1, workers=1, keep_events=True).run()
        self.assertEqual(montecarlo_summary(study)["success_rate"], 1.0)

    def test_what_is_not_cash_pays_after_the_cash(self):
        for asset in ("stocks", "ira", "trust", "cash"):
            with self.subTest(asset=asset):
                self.start()
                sam = self.person("Sam", 200_000, bank=0, spending=150_000 * 12 / 9)
                if asset == "stocks":
                    BrokerageAccount(sam, company="Broker", balance=100_000, growth_pct=0, dividend_yield_pct=0)
                elif asset == "ira":
                    TraditionalIRA(sam, balance=100_000, growth_pct=0)
                elif asset == "trust":
                    Trust(sam, TrustType.REVOCABLE, [], balance=100_000, growth_rate=0)
                else:
                    sam.cash = 100_000
                    self.model.ledger.post_opening(f"Cash:{sam.unique_id}", 100_000)
                self.dies(sam, 9)
                self.run_model()
                # Selling to pay adds nothing to the return.
                self.assertAlmostEqual(self.taxes(), ALONE, places=2)
                self.assertAlmostEqual(self.paid(), ALONE, places=2)
                self.assertAlmostEqual(self.flows(sink="dissolved estate"), 100_000 - ALONE, places=2)

    def test_a_home_pays_what_it_is_worth_over_its_loan(self):
        sam = self.person("Sam", 200_000, bank=0, spending=150_000 * 12 / 9)
        loan = Mortgage(current_balance=280_000, original_amount=300_000, remaining_months=300, rate_pct=0, pmi=False)
        Home(sam, "Home", 300_000, value_growth_pct=0, mortgage=loan, expenses=HomeExpenses(self.model))
        self.dies(sam, 9)
        self.run_model()
        left = [e for e in self.model.ledger.entries if e.source == "debts discharged with the estate"]
        lender = sum(e.amount for e in left if e.to_account.startswith("Mortgage"))
        self.assertAlmostEqual(self.paid(), 300_000 - lender, places=2)


class TestProbate(_Case):
    """A probate fee is a cost of settling the estate: after the funeral, ahead of the tax. The U.S. rules charge none, so
    these give them one."""

    def charge(self, fee):
        def probate(rules, part):
            self.assertIsNone(part.estate.inheritor)
            self.assertEqual(part.country, "US")
            self.valued = part.value
            return Charge(fee, "USD", "the court", "probate fee")

        patch = mock.patch.object(type(get_country("US").property_rules), "probate", probate)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_estate_pays_it(self):
        sam = self.person("Sam", 200_000)
        self.dies(sam, 9)
        self.charge(10_000)
        self.run_model()
        self.assertAlmostEqual(self.valued, 650_000, places=2)
        self.assertAlmostEqual(self.flows(kind="tax", sink="the court", cause="probate fee on Sam's estate"), 10_000)
        self.assertAlmostEqual(self.paid(), ALONE, places=2)
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 650_000 - 10_000 - ALONE, places=2)
        self.assertIn("Probate fee of $10,000 paid on Sam's estate", self.messages())
        self.assertAlmostEqual(self.taxes(), ALONE, places=2)  # as beside an heir, it is not in the year's income taxes

    def test_it_is_paid_before_the_tax(self):
        # 10,000 is left for a tax of 36,209.
        sam = self.person("Sam", 200_000)
        self.dies(sam, 9)
        self.charge(640_000)
        self.run_model()
        self.assertAlmostEqual(self.flows(sink="the court"), 640_000, places=2)
        self.assertAlmostEqual(self.paid(), 10_000, places=2)
        self.assertEqual(self.flows(sink="dissolved estate"), 0)
        self.assertIn("it could not pay $26,209 more", " ".join(self.messages()))

    def test_what_the_estate_cannot_pay_is_never_paid(self):
        sam = self.person("Sam", 200_000)
        self.dies(sam, 9)
        self.charge(700_000)
        self.run_model()
        self.assertAlmostEqual(self.flows(sink="the court"), 650_000, places=2)
        self.assertEqual(self.paid(), 0)
        self.assertIn("Probate fee of $650,000 paid on Sam's estate; it could not pay $50,000 more", self.messages())
        self.assertAlmostEqual(self.flows(source="debts discharged with the estate"), ALONE, places=2)  # the tax alone

    def test_the_funeral_comes_first(self):
        sam = self.person("Sam", bank=0)
        MedicalCosts(sam, annual_cost=0)
        BrokerageAccount(sam, company="Broker", balance=20_000, growth_pct=0, dividend_yield_pct=0)
        self.dies(sam, 9)
        self.charge(20_000)
        funeral = self.model.cost_level(sam, "end_of_life").funeral_cost
        self.run_model()
        self.assertGreater(funeral, 5_000)
        self.assertAlmostEqual(self.flows(sink="end-of-life costs"), funeral, places=2)
        self.assertAlmostEqual(self.flows(sink="the court"), 20_000 - funeral, places=2)


class TestLifeInsurance(_Case):
    """A benefit with nobody to take it is the estate's: it can be used for the funeral and the tax, and is no income
    (IRC §101(a)(1)). Sam earns 150,000, spends it, has 20,000 in the bank and owes 36,209."""

    def policy(self, person, policy_type=LifeInsuranceType.TERM, **more):
        return LifeInsurance(person, policy_type, 200_000, 0, 20, **more)

    def sam(self, bank=20_000):
        return self.person("Sam", 200_000, bank=bank, spending=200_000)

    def check(self, held=20_000, benefit=200_000):
        self.assertAlmostEqual(self.taxes(), ALONE, places=2)
        self.assertAlmostEqual(self.paid(), ALONE, places=2)
        self.assertAlmostEqual(self.flows(kind="benefit"), benefit, places=2)
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), held + benefit - ALONE, places=2)
        self.assertEqual(float(self.frame.loc[YEAR, "Death Benefits"]), benefit)
        self.assertAlmostEqual(self.returns()[("Sam",)].agi, 150_000, places=2)

    def test_nobody_inherits(self):
        sam = self.sam()
        self.policy(sam)
        self.dies(sam, 9)
        self.run_model()
        self.check()
        story = self.result.explain(YEAR)
        self.assertIn("- benefit from life insurer: death benefit (Sam): $200,000\n", story)
        self.assertIn("- tax due that the estate paid, counted above: $36,209\n", story)
        self.assertIn("- what was left, with no one to inherit it: $183,791\n", story)
        self.assertIn("Life insurance death benefit of $200,000 paid to Sam's estate", self.messages())

    def test_without_a_bank_account(self):
        sam = self.sam(bank=None)
        self.policy(sam)
        self.dies(sam, 9)
        self.run_model()
        self.assertAlmostEqual(self.paid(), ALONE, places=2)

    def test_the_named_beneficiary_died_first(self):
        sam, lee = self.sam(), self.person("Lee", bank=0)
        self.policy(sam, beneficiary=lee)
        self.dies(lee, 3)
        self.dies(sam, 9)
        self.run_model()
        self.check()

    def test_whole_life(self):
        # The benefit less the policy loan. The cash value is the insurer's.
        sam = self.sam()
        self.policy(sam, LifeInsuranceType.WHOLE, cash_value=30_000, loan_balance=10_000, cash_value_growth_pct=0)
        self.dies(sam, 9)
        self.run_model()
        self.check(benefit=190_000)
        self.assertAlmostEqual(self.flows(sink="insurer"), 20_000, places=2)

    def test_it_pays_the_funeral(self):
        sam = self.person("Sam", bank=0)
        MedicalCosts(sam, annual_cost=0)
        self.policy(sam)
        self.dies(sam, 9)
        funeral = self.model.cost_level(sam, "end_of_life").funeral_cost
        self.run_model()
        self.assertGreater(funeral, 5_000)
        self.assertAlmostEqual(self.flows(sink="end-of-life costs"), funeral, places=2)
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 200_000 - funeral, places=2)

    def test_an_heir_without_a_bank_account(self):
        # The money goes to the estate, and to Lee with it.
        sam, lee = self.sam(), self.person("Lee", bank=None)
        self.policy(sam)
        self.dies(sam, 9)
        LifeEvents(self.model, self.events)
        result = self.model.run()
        self.assertTrue(all(record.ok for record in result.conservation()))
        self.assertAlmostEqual(self.flows(kind="benefit"), 200_000, places=2)
        self.assertAlmostEqual(float(result.model_frame["Net Worth"].iloc[-1]), 220_000 - ALONE, places=2)
        self.assertEqual(lee.cash, 0)

    def test_a_bank_account_that_names_somebody(self):
        # What is payable to the estate does not go to the person the bank account names.
        sam, other = self.sam(), Family(self.model)
        lee = Person(other, "Lee", 40, 100, Spending(self.model, 0), state="TX")
        sam.bank_accounts[0].beneficiary = lee
        self.policy(sam)
        self.dies(sam, 9)
        LifeEvents(self.model, self.events)
        result = self.model.run()
        self.assertTrue(all(record.ok for record in result.conservation()))
        self.assertAlmostEqual(self.paid(), ALONE, places=2)
        self.assertAlmostEqual(lee.bank_account_balance, 20_000, places=2)
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 200_000 - ALONE, places=2)

    def test_an_heir_of_another_family(self):
        # Through the estate, which counts it (IRC §2042(1)).
        sam, other = self.sam(), Family(self.model)
        lee = Person(other, "Lee", 40, 100, Spending(self.model, 0), state="TX")
        BankAccount(lee, company="Bank", balance=0, interest_pct=0)
        sam.estate_beneficiary = lee
        self.policy(sam)
        self.dies(sam, 9)
        LifeEvents(self.model, self.events)
        self.model.run()
        self.assertAlmostEqual(lee.bank_account_balance, 220_000 - ALONE, places=2)

    def test_a_policy_in_another_currency(self):
        from .stub_countries import register_stub_countries

        register_stub_countries(self)
        self.start(config=stub_fx_config())
        sam, kim = self.person("Sam", bank=1_000), self.person("Kim", bank=1_000)
        sam.get_married(kim)
        BankAccount(sam, company="Stub", balance=0, interest_pct=0, currency="ZYD")
        self.policy(sam, jurisdiction="ZY", currency="ZYD")
        self.dies(sam, 9)
        LifeEvents(self.model, self.events)
        self.model.run()
        self.assertAlmostEqual(kim.usable_bank_balance, 2_000 + self.model.fx.convert(200_000, "ZYD", "USD"), places=2)


class TestAccountsLeftToSomebody(_Case):
    """Sam dies with no heir in the household, but accounts name Lee, of another one in the model. A designation passes an
    account outside the estate, by the same rules as beside an heir."""

    def start(self, **options):
        super().start(**options)
        self.other = Family(self.model)

    def lee(self):
        lee = Person(self.other, "Lee", 40, 100, Spending(self.model, 0), state="TX")
        BankAccount(lee, company="Bank", balance=0, interest_pct=0)
        return lee

    def leave(self, kind, sam, lee, **more):
        account = kind(sam, balance=100_000, growth_pct=0, **more)
        account.beneficiary = lee
        return account

    def finish(self):
        LifeEvents(self.model, self.events)
        self.result = self.model.run()
        self.frame = self.result.model_frame.set_index("Year")
        self.assertTrue(all(record.ok for record in self.result.conservation()))

    def test_retirement_accounts(self):
        # A tenth of the IRA each year from the one after the death (IRC §401(a)(9)(B)(ii), over ten years); none is Sam's income.
        sam, lee = self.person("Sam", 200_000), self.lee()
        self.leave(TraditionalIRA, sam, lee)
        self.leave(RothIRA, sam, lee)
        TraditionalIRA(sam, balance=70_000, growth_pct=0)
        self.dies(sam, 9)
        self.finish()
        self.assertAlmostEqual(self.returns()[("Sam",)].total_tax, ALONE, places=2)
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 720_000 - ALONE, places=2)
        kinds = (InheritedPretaxAccount, InheritedRothAccount)
        (pretax,), (roth,) = ([a for a in self.model.agents if isinstance(a, kind)] for kind in kinds)
        self.assertEqual((pretax.person, roth.person), (lee, lee))
        self.assertAlmostEqual(pretax.balance + roth.balance + lee.bank_account_balance, 200_000, places=2)
        self.assertAlmostEqual(self.returns(YEAR + 1)[("Lee",)].agi, 10_000, places=2)

    def test_the_rest_of_the_years_minimum(self):
        # 246,000 / 24.6 at 75 is due that year. Kim had January's twelfth; Lee takes the rest (Treas. Reg. §1.408-8(e)(4)).
        kim, lee = self.person("Kim", age=75), self.lee()
        ira = TraditionalIRA(kim, balance=246_000, growth_pct=0)
        ira.beneficiary = lee
        self.dies(kim, 0)
        self.finish()
        self.assertAlmostEqual(self.returns()[("Lee",)].agi, 10_000 * 11 / 12, places=2)

    def test_an_hsa_is_the_beneficiarys_income(self):
        # IRC §223(f)(8)(B)(i)(I), where one left to the estate is income of the last return.
        sam, lee = self.person("Sam", 200_000), self.lee()
        self.leave(HealthSavingsAccount, sam, lee)
        self.dies(sam, 9)
        self.finish()
        returns = self.returns()
        self.assertAlmostEqual(returns[("Sam",)].total_tax, ALONE, places=2)
        self.assertAlmostEqual(returns[("Lee",)].other_income_by_source["hsa"], 100_000, places=2)

    def test_stocks_have_their_value_as_basis(self):
        sam, lee = self.person("Sam", 200_000), self.lee()
        stocks = BrokerageAccount(sam, company="Broker", growth_pct=0, lots=[Lot(100_000, 20_000, 2010)])
        stocks.beneficiary = lee
        self.dies(sam, 9)
        self.finish()
        self.assertEqual((stocks.person, stocks.balance, stocks.cost_basis), (lee, 100_000, 100_000))
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 650_000 - ALONE, places=2)

    def test_a_bank_account(self):
        sam, lee = self.person("Sam", 200_000), self.lee()
        pod = BankAccount(sam, company="Payable on death", balance=30_000, interest_pct=0)
        pod.beneficiary = lee
        self.dies(sam, 9)
        self.finish()
        self.assertIs(pod.person, lee)
        self.assertEqual(sorted(a.balance for a in lee.bank_accounts), [0, 30_000])

    def test_it_pays_none_of_the_estates_bills(self):
        # As in test_an_estate_too_small: 11,000 of the 36,209 is paid, whatever the account named for Lee holds.
        sam, lee = self.person("Sam", 200_000, bank=10_000, spending=149_000 * 12 / 9), self.lee()
        stocks = self.leave(BrokerageAccount, sam, lee, company="Broker", dividend_yield_pct=0)
        self.dies(sam, 9)
        self.finish()
        self.assertAlmostEqual(self.paid(), 11_000, places=2)
        self.assertEqual((stocks.person, stocks.balance), (lee, 100_000))

    def test_a_beneficiary_who_died_first(self):
        sam, lee = self.person("Sam", 200_000), self.lee()
        self.leave(TraditionalIRA, sam, lee)
        self.dies(lee, 3)
        self.dies(sam, 9)
        self.finish()
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 750_000 - ALONE, places=2)

    def test_without_a_last_return(self):
        sam, lee = self.person("Sam", 200_000), self.lee()
        stocks = self.leave(BrokerageAccount, sam, lee, company="Broker", dividend_yield_pct=0)
        self.dies(sam, 9)
        with mock.patch.object(USTaxSystem, "last_return_at_death", False):
            self.finish()
        self.assertEqual((stocks.person, stocks.balance), (lee, 100_000))


class TestWhatTheReturnHas(_Case):
    def test_an_hsa_left_to_the_estate(self):
        # §223(f)(8)(B)(i)(II): income of the last return, without the 20% additional tax. 24% of 30,000 more.
        sam = self.person("Sam", 200_000)
        HealthSavingsAccount(sam, balance=30_000, growth_pct=0)
        self.dies(sam, 9)
        self.run_model()
        (filed,) = self.returns().values()
        self.assertAlmostEqual(filed.other_income_by_source["hsa"], 30_000)
        self.assertAlmostEqual(self.taxes(), ALONE + 7_200, places=2)
        self.assertEqual(filed.penalties, {})

    def medical(self, bank, stocks):
        """Kim, 71, draws 120,000 and dies after six months of a 50,000 a year medical cost. The final year is twice it."""
        config = FinancialConfig()
        config.model.economy.inflation = 0.0
        config.model.healthcare.medical_inflation_premium = 0.0
        self.start(config=config)
        kim = self.person("Kim", age=70, bank=bank)
        MedicalCosts(kim, annual_cost=50_000)
        kim.income.add(IncomeType.PENSION, 120_000, 0, source="pension")
        if stocks:
            BrokerageAccount(kim, company="Broker", balance=stocks, growth_pct=0, dividend_yield_pct=0)
        self.dies(kim, 6)
        self.run_model()
        (filed,) = self.returns().values()
        return filed

    def test_the_final_medical_costs(self):
        # 100,000 less 7.5% of 120,000 is 91,000, and the senior deduction 3,300: 25,700 is taxed 2,836. The bank has the
        # money, or the estate sells stocks to pay.
        for bank, stocks in ((1_000_000, 0), (30_000, 500_000)):
            with self.subTest(bank=bank):
                filed = self.medical(bank, stocks)
                self.assertAlmostEqual(filed.itemized_components["medical"], 91_000, places=2)
                self.assertAlmostEqual(self.taxes(), 2_836, places=2)

    def test_a_medical_cost_the_estate_cannot_pay(self):
        # 5,000 is left for the funeral, which comes first: only the 25,000 paid before the death counts, 16,000 of it.
        filed = self.medical(30_000, 0)
        self.assertAlmostEqual(filed.itemized_components["medical"], 16_000, places=2)
        self.assertAlmostEqual(self.flows(sink="end-of-life costs"), 5_000, places=2)
        self.assertEqual(self.paid(), 0)

    def test_the_gifts_of_the_year(self):
        # 40,000 given in January, less 0.5% of the income. Sam alone: 150,000 - 39,250 = 110,750 is taxed 19,178, and 11,475
        # of payroll tax. On the joint return, where Kim went on with Sam's gifts: 145,000 - 39,275 = 105,725 is taxed
        # 12,683.50, and 11,092.50.
        for married, tax in ((False, 30_653), (True, 23_776)):
            with self.subTest(married=married):
                self.start()
                sam = self.person("Sam", 200_000)
                Donation(sam, "Charity", 40_000)
                if married:
                    kim = self.person("Kim", 60_000)
                    sam.get_married(kim)
                    self.dies(kim, 9)
                self.dies(sam, 6 if married else 9)
                self.run_model()
                self.assertAlmostEqual(self.taxes(), tax, places=2)
                self.assertAlmostEqual(self.flows(kind="gift"), 40_000, places=2)

    def test_the_property_tax_paid_before_the_death(self):
        sam = self.person("Sam", 200_000)
        Home(sam, "Home", 600_000, value_growth_pct=0, expenses=HomeExpenses(self.model, property_tax_annual=24_000))
        self.dies(sam, 9)
        self.run_model()
        (filed,) = self.returns().values()
        self.assertAlmostEqual(filed.itemized_components["salt"], 18_000, places=2)


class TestOtherSystems(_Case):
    def test_a_system_without_a_last_return_makes_none(self):
        sam = self.person("Sam", 200_000)
        self.dies(sam, 9)
        with mock.patch.object(USTaxSystem, "last_return_at_death", False):
            self.run_model()
        self.assertEqual((self.taxes(), self.returns(), self.paid()), (0, {}, 0))
        self.assertAlmostEqual(self.flows(sink="dissolved estate"), 650_000, places=2)

    def test_both_countries_make_one(self):
        # Canada's: test_ca_death.TestNoOneToInherit.
        self.assertTrue(US_TAX_SYSTEM.last_return_at_death)
        self.assertTrue(get_country("CA").tax_system.last_return_at_death)

    def test_the_hooks_of_another_system(self):
        # 20,000 ZYD: 10% of 10,000 and 30% of the rest.
        from .stub_countries.zy import register_zy
        from .stub_countries.zz import register_zz

        log: list = []
        register_zz(self)
        register_zy(self, system=ZYTaxSystem(log=log))
        model = LifeModel(start_year=YEAR, end_year=YEAR + 1, config=stub_fx_config(), checks="strict")
        dad = Person(Family(model), "Dad", 70, 60, Spending(model, 0), country="ZY")
        bank = BankAccount(dad, company="Bank", balance=50_000, interest_pct=0, currency="ZYD")
        dad.income.add(IncomeType.PENSION, 20_000, 0, source="pension")
        LifeEvents(model, [LifeEvent(YEAR, "death", dad.die, month=6)])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
        self.assertEqual(
            [entry[1] for entry in log if entry[1] in ("on_death", "estate_tax", "settle")][:1], ["on_death"]
        )
        paid = [e for e in model.ledger.entries if (e.to_account or "").startswith("TaxDue:")]
        self.assertAlmostEqual(sum(e.amount for e in paid), 4_000, places=2)
        self.assertEqual({e.currency for e in paid}, {"ZYD"})
        self.assertEqual(bank.balance, 0)


if __name__ == "__main__":
    unittest.main()
