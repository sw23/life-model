# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a projected year has once: a deduction taken all at once, a capital loss, and the figures of December.

The ``current_year`` estimates are a quarter each of 90% of the year's tax (IRC §6654(d)(1)(A) and (B)(i)). A contribution
made in January and a loss realized in February do not come again in the months that follow, a net loss is deducted up to
$3,000 a year (§1211(b)), and in December the year is known."""

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.hsa import HealthSavingsAccount, HSAType
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.payments import EstimatedPayments, payments_of
from ..cross_border import ForeignTaxCredit
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..policies import ContributionPlan, available_cash_after_tax
from ..spec import HouseholdSpec, build_model
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZYTaxSystem
from .test_us_cross_border import register_us_zy_treaty


def _owner(profit: float, *, end_year: int = 2026, policy: str = "current_year") -> Person:
    """Somebody of 45 in Texas (no state income tax) with a business, who pays 90% of the year's tax."""
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}})
    model = LifeModel(start_year=2026, end_year=end_year, config=config, checks="strict")
    person = Person(Family(model), "Alex", 45, 90, Spending(model, 0), state="TX")
    BankAccount(person, company="Bank", balance=900_000, interest_pct=0)
    salary = Salary(model, base_annual=profit, raise_pct=0)
    Job(person, company="Self", role="Owner", salary=salary, pay=BusinessProfit())
    us_profile(person).estimated_payments = EstimatedPayments(policy=policy)
    return person


class _Installments(unittest.TestCase):
    def assert_even(self, person: Person, delta: float = 0.01):
        """Every installment is a quarter of 90% of the tax on the return, without a penalty."""
        filed = us_profile(person).tax_returns[2026]
        paid = [amount for _, amount in payments_of(person, 2026).estimated]
        self.assertGreaterEqual(len(paid), 3)
        for installment in paid[:3]:
            self.assertAlmostEqual(installment, 0.9 * filed.tax_for_estimates / 4, delta=delta)
        self.assertLess(filed.estimated_tax_penalty, 1)
        return filed


class TestContributions(_Installments):
    def _contribute(self, month: int, ira_amount: float, hsa_amount: float, profit: float = 120_000) -> Person:
        person = _owner(profit)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        hsa = HealthSavingsAccount(
            person, hsa_type=HSAType.FAMILY, balance=0, growth_pct=0, employer_contribution_annual=0
        )
        bank = person.bank_accounts[0]
        for now in range(1, 13):
            if now == month:
                for account, amount in ((ira, ira_amount), (hsa, hsa_amount)):
                    bank.balance -= account.contribute(amount, from_account=bank)
            person.model.step()
        return person

    def test_made_at_once_counts_once(self):
        # Profit of 120,000: self-employment tax of 16,955.46. With 7,000 and 8,700 deducted, the tax is that of the
        # return whenever in the year they were paid.
        for month in (1, 2, 4):
            with self.subTest(month=month):
                filed = self.assert_even(self._contribute(month, 7_000, 8_700))
                self.assertAlmostEqual(filed.agi, 120_000 - 0.5 * 120_000 * 0.9235 * 0.153 - 7_000 - 8_700, places=2)

    def test_a_monthly_plan_goes_on(self):
        person = _owner(120_000)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        person.add_contribution_plan(ContributionPlan(ira, amount_annual=6_000))
        person.model.run()
        self.assertAlmostEqual(self.assert_even(person).adjustments["ira_deduction"], 6_000, places=2)

    def test_a_monthly_plan_stops_at_the_years_limit(self):
        # 2,000 a month reaches the limit of 7,500 (2026) in April.
        person = _owner(120_000)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        bank = person.bank_accounts[0]
        for _ in range(12):
            bank.balance -= ira.contribute(2_000, from_account=bank)
            person.model.step()
        self.assertAlmostEqual(self.assert_even(person).adjustments["ira_deduction"], 7_500, places=2)

    def test_a_deduction_that_the_income_does_not_allow(self):
        """Somebody in a workplace plan with an income over the range deducts nothing (IRC §219(g))."""
        person = _owner(200_000)
        job = Job(person, company="Co", role="R", salary=Salary(person.model, base_annual=24_000, raise_pct=0))
        Job401kAccount(job=job, pretax_contrib_pct=10)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        person.add_contribution_plan(ContributionPlan(ira, amount_annual=6_000))
        person.model.run()
        self.assertEqual(self.assert_even(person).adjustments.get("ira_deduction", 0.0), 0)

    def test_a_monthly_plan_that_the_income_partly_allows(self):
        """The plan's whole year is held to the income limit (IRC §219(g)(2)), not only what has been paid so far."""
        person = _owner(20_000)
        job = Job(person, company="Co", role="R", salary=Salary(person.model, base_annual=72_000, raise_pct=0))
        Job401kAccount(job=job, pretax_contrib_pct=5)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        person.add_contribution_plan(ContributionPlan(ira, amount_annual=7_200))
        person.model.run()
        # Self-employment tax of 2,825.91, so a MAGI of 72,000 - 3,600 + 20,000 - 1,412.96 = 86,987.04. In 2026 the range is
        # 81,000 to 91,000 and the limit 7,500: 7,500 x 4,012.96 / 10,000 = 3,009.72, rounded up to 3,010.
        self.assertAlmostEqual(self.assert_even(person).adjustments["ira_deduction"], 3_010, places=2)


class TestCapitalLosses(_Installments):
    def _with_gain(self, amount: float, carried: float = 0.0) -> Person:
        person = _owner(200_000)
        us_profile(person).capital_loss_carryforward = carried
        for month in range(1, 13):
            if month == 2 and amount:
                person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, amount, source="brokerage_sale")
            person.model.step()
        return person

    def test_a_loss_takes_off_the_years_limit_once(self):
        se_tax = min(200_000 * 0.9235, 184_500) * 0.124 + 200_000 * 0.9235 * 0.029
        for amount, carried in ((-100_000, 0), (0, 100_000), (20_000, 100_000)):
            with self.subTest(amount=amount, carried=carried):
                person = self._with_gain(amount, carried)
                filed = self.assert_even(person)
                self.assertAlmostEqual(filed.agi, 200_000 - se_tax / 2 - 3_000, places=2)
                self.assertAlmostEqual(us_profile(person).capital_loss_carryforward, carried - amount - 3_000, places=2)

    def test_the_income_of_a_year_without_a_return(self):
        """What Medicare reads before a return is filed has no more of a loss than the return would."""
        person = _owner(120_000)
        person.income.add(IncomeType.PENSION, 10_000, source="pension")
        unit = USFilingUnit([person], FilingStatus.SINGLE)
        self.assertAlmostEqual(unit.annual_agi(), 120_000, places=2)
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -100_000, source="brokerage_sale")
        self.assertAlmostEqual(unit.annual_agi(), 117_000, places=2)
        self.assertEqual(us_profile(person).capital_loss_carryforward, 0)


class TestDecember(unittest.TestCase):
    def test_the_tax_held_back_is_the_years(self):
        """With half the self-employment tax deducted, December holds back the tax that the return then shows."""
        person = _owner(150_000)
        us_profile(person).estimated_payments = None
        held = []
        original = USFilingUnit.expected_unpaid_tax

        def recorded(unit, **options):
            held.append((person.model.month, original(unit, **options)))
            return held[-1][1]

        brokerage = BrokerageAccount(person, company="Broker", balance=0, growth_pct=0)
        person.add_contribution_plan(ContributionPlan(brokerage, amount_annual=6_000))
        with unittest.mock.patch.object(USFilingUnit, "expected_unpaid_tax", recorded):
            person.model.run()
        filed = us_profile(person).tax_returns[2026]
        by_month = dict(held)
        self.assertAlmostEqual(by_month[12], filed.total_tax, places=2)
        for month in range(1, 13):
            self.assertAlmostEqual(by_month[month], filed.total_tax * month / 12, places=2)


def _household(policy: dict, **fields) -> dict:
    """A couple with a business, a brokerage account at a loss, IRAs, an HSA, a home and Social Security."""

    def person(pid: str, birth: int, **more) -> dict:
        bank = {"kind": "bank", "company": "Bank", "balance": 200_000, "interest_pct": 2}
        return {
            "id": pid,
            "name": pid.title(),
            "age": 2026 - birth,
            "birth": f"{birth}-01",
            "gender": "other",
            "retirement_age": 66,
            "spending": {"amount_annual": 60_000, "growth_pct": 2},
            "residency": [{"state": "CA"}],
            **more,
            "accounts": [bank, *more.get("accounts", [])],
        }

    lots = [{"value": 300_000, "cost_basis": 420_000, "acquired_year": 2015}]
    alex = person(
        "alex",
        1976,
        jobs=[{"kind": "self_employed", "business": "Shop", "net_profit_annual": 150_000, "growth_pct": 2}],
        accounts=[
            {"kind": "brokerage", "lots": lots},
            {"kind": "traditional_ira", "id": "ira", "balance": 50_000},
            {"kind": "hsa", "id": "hsa", "balance": 5_000, "coverage": "family"},
        ],
        contribution_plans=[{"account": "hsa", "amount_annual": 4_800}],
        tax_history={"us": {"returns": [{"year": 2025, "tax": 20_000, "agi": 160_000}]}},
    )
    blair = person(
        "blair",
        1958,
        accounts=[{"kind": "traditional_ira", "balance": 600_000}],
        public_pensions=[{"program": "social_security", "claim_age": 67, "pia_override_monthly": 2_500}],
        healthcare={"medicare": True},
    )
    return {
        "spec_version": 2,
        "meta": {"name": "projected", "start_year": 2026, "end_year": 2028, **fields.pop("meta", {})},
        "people": [alex, blair],
        "relationships": {"marriages": [{"spouses": ["alex", "blair"]}]},
        "estimated_payments": [{"person": "alex", **policy}],
        "events": [
            {
                "action": "contribute",
                "person": "alex",
                "account": "ira",
                "amount": 7_000,
                "at": {"year": 2027, "month": 1},
            },
            {"action": "one_time_expense", "person": "alex", "amount": 250_000, "at": {"year": 2027, "month": 2}},
        ],
        **fields,
    }


def _ask(model: LifeModel) -> None:
    """Every figure that stands for a year that is not over, as the policies ask for it."""
    asked = set()
    for person in model.agents_by_type[Person]:
        if person.is_deceased or person.unique_id in asked:
            continue
        unit = PaymentUnit.for_member(person)
        asked |= {member.unique_id for member in unit.members}
        for filing in unit.coordinator.filing_units("US"):
            filing.state.projected_taxes()
            filing.state.expected_unpaid_tax()
            filing.state.annual_agi()
            filing.state.annual_agi(settled=True)
        available_cash_after_tax(person)


class TestAskingChangesNothing(unittest.TestCase):
    def test_a_run_asked_between_months_gives_the_same_result(self):
        separate = [{"person": "alex", "election": "married_filing_separately"}]
        cases = {
            "current_year": ({"policy": "current_year"}, {}),
            "safe_harbor from July": ({"policy": "safe_harbor"}, {"meta": {"start": "2026-07"}}),
            "separate returns from July": (
                {"policy": "current_year"},
                {"meta": {"start": "2026-07"}, "tax_elections": separate},
            ),
        }
        for name, (policy, fields) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                spec = HouseholdSpec.model_validate(_household(policy, **fields))
                results = []
                for asks in (False, True):
                    model = build_model(spec, seed=1)
                    while not model.is_finished:
                        model.step()
                        if asks and not model.is_finished:
                            _ask(model)
                    path = Path(folder) / f"{asks}.json"
                    model.run().to_json(path)
                    results.append(json.loads(path.read_text()))
                self.assertEqual(results[0], results[1])


class TestTheForeignTaxCreditOfAPartYear(unittest.TestCase):
    def test_the_carryover_is_the_returns(self):
        """The full year's figures of a U.S. citizen abroad leave the credit that the return carries forward."""
        register_stub_countries(
            self,
            zy=ZYTaxSystem(
                foreign_tax_credit=ForeignTaxCredit({"passive": {"dividends", "interest"}, "general": None})
            ),
        )
        register_us_zy_treaty(self)
        model = LifeModel(start_year=2026, start_month=7, end_year=2026, seed=1, config=stub_fx_config())
        sam = Person(
            Family(model), "Sam", 60, 67, Spending(model, 0), country="ZY", citizenships=["US"], birth="1966-01"
        )
        BankAccount(sam, company="ZY Bank", balance=500_000, interest_pct=0.0)
        BankAccount(sam, company="US Bank", balance=10_000, interest_pct=0.0, jurisdiction="US", currency="USD")
        Job(sam, company="ZY Works", role="R", salary=Salary(model, base_annual=1_200_000))
        model.run()
        profile = us_profile(sam)
        self.assertGreater(profile.full_year_agi[2026], 1.9 * profile.tax_returns[2026].agi)
        self.assertGreater(profile.foreign_tax_carryovers["general"][2026], 10_000)
        self.assertEqual(profile.foreign_tax_unused_limits, {})


if __name__ == "__main__":
    unittest.main()
