# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's insurance and medical costs when they die.

A policy on somebody's own health, care or pay ends with them; one on a car, a home or a household's liability goes on for
whoever inherits. What the decedent paid for medical care before the death is on their return of that year (IRC §213(a);
IRS Pub. 502, "Decedent"), and so is what their estate pays within a year after it (§213(c)(1)), unless the estate deducts
it from the estate tax (§213(c)(2)).

Worked figures for 2026, by hand, for a person with $120,000 of income who pays $50,000 a year for medical care and dies in
July, at 71:

* six months paid before the death: 25,000. The estate pays the rest of a final year of twice the cost: 75,000.
* less 7.5% of 120,000, 9,000: 91,000 is deducted.
* on a joint return with a spouse of 70: 120,000 - 91,000 - 2 x 6,000 (the senior deduction) = 17,000, taxed 1,700 at 10%.
* on a single return: the senior deduction is 6,000 less 6% of (120,000 - 75,000), 3,300. 120,000 - 91,000 - 3,300 =
  25,700: 1,240 on 12,400 and 12% of 13,300, 1,596, make 2,836.
"""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.medicare import Medicare, medicare_annual_premium
from ..countries.us.person_rules import unreimbursed_medical_expenses
from ..countries.us.profile import us_profile
from ..countries.us.tax.deductions import deductible_insurance_premiums
from ..countries.us.tax.ptc import MarketplaceCoverage
from ..healthcare import LongTermCare, MedicalCosts
from ..insurance.coverage import DisabilityCoverage, HealthCoverage, LongTermCareCoverage
from ..insurance.general_insurance import Insurance, InsuranceType
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType

OWN = (InsuranceType.HEALTH, InsuranceType.DISABILITY, InsuranceType.LONG_TERM_CARE)


class _Household(unittest.TestCase):
    def household(self, *, heir="spouse", dies=7, end=2026, born=("1955-02", "1956-02"), stage="events", config=None):
        """Kim, who dies in month ``dies`` of 2026, and Lee: Kim's spouse, another heir ("child"), or nobody (None)."""
        config = config or FinancialConfig()
        config.model.economy.inflation = 0.0
        config.model.healthcare.medical_inflation_premium = 0.0
        self.model = LifeModel(start_year=2026, end_year=end, config=config)
        family = Family(self.model)
        self.people = [
            Person(family, name, None, 60, Spending(self.model, 0), birth=birth, state="TX")
            for name, birth in zip(("Kim", "Lee"), born, strict=True)
            if name == "Kim" or heir
        ]
        for person in self.people:
            BankAccount(person, company="Bank", balance=1_000_000, interest_pct=0)
        kim = self.people[0]
        if heir == "spouse":
            kim.get_married(self.people[1])
        self.events = [LifeEvent(2026, "death", kim.die, month=dies, stage=stage)]
        return self.people if heir else (kim, None)

    def run_model(self):
        LifeEvents(self.model, self.events)
        return self.model.run()

    def through_november(self):
        """Run to December, whose return is still to be figured."""
        LifeEvents(self.model, self.events)
        while (self.model.year, self.model.month) != (2026, 12):
            self.model.step()

    def premiums(self):
        """The premiums paid, by year."""
        paid: dict[int, float] = {}
        for entry in self.model.ledger.entries:
            if entry.sink == "insurance premium":
                paid[entry.year] = paid.get(entry.year, 0) + entry.amount
        return paid

    def policy(self, owner, coverage, premium=8_000, **terms):
        return Insurance(owner, coverage, "Mutual", premium, 100_000, premium_increase_pct=0, **terms)


class TestThePolicy(_Household):
    def test_on_the_person_ends_with_them(self):
        for kind in OWN:
            for heir in ("spouse", "child", None):
                with self.subTest(kind=kind.name, heir=heir):
                    kim, lee = self.household(heir=heir, end=2028)
                    policy = self.policy(kim, kind)
                    self.run_model()
                    self.assertEqual(self.premiums(), {2026: 8_000})
                    self.assertFalse(policy.is_coverage_active)
                    self.assertNotIn(policy, list(self.model.agents))
                    registry = self.model.registries.general_insurance_policies
                    self.assertEqual(registry.get_items(kim), [policy])
                    if lee is not None:
                        self.assertEqual(registry.get_items(lee), [])

    def test_on_property_goes_on_for_the_heir(self):
        # Lee is ten years younger: the policy is in force at once, not from the age at which Kim's began.
        for kind in InsuranceType:
            if kind in OWN:
                continue
            for heir in ("spouse", "child"):
                with self.subTest(kind=kind.name, heir=heir):
                    kim, lee = self.household(heir=heir, end=2028, born=("1955-02", "1965-02"))
                    policy = self.policy(kim, kind)
                    self.run_model()
                    self.assertEqual(self.premiums(), {2026: 8_000, 2027: 8_000, 2028: 8_000})
                    self.assertIs(policy.person, lee)

    def test_on_property_that_starts_later_still_does(self):
        kim, _lee = self.household(end=2028, born=("1955-02", "1956-02"))
        self.policy(kim, InsuranceType.AUTO, coverage_start_age=72)
        self.run_model()
        self.assertEqual(self.premiums(), {})  # Lee is 72 in February 2028, after that January

    def test_a_death_in_the_month_of_the_premium(self):
        # The decedent's bills of the month of the death are not paid. The heir pays for the car that is now theirs.
        for kind, paid in ((InsuranceType.LONG_TERM_CARE, {}), (InsuranceType.AUTO, {2026: 8_000})):
            for stage in ("pre_step", "events"):
                with self.subTest(kind=kind.name, stage=stage):
                    kim, _lee = self.household(dies=1, stage=stage)
                    policy = self.policy(kim, kind)
                    self.through_november()
                    self.assertEqual(self.premiums(), paid)
                    self.assertEqual(policy.stat_premiums_paid, sum(paid.values()))
                    self.assertEqual(deductible_insurance_premiums(kim), 0)

    def test_after_the_months_bills_the_premium_stays_paid(self):
        kim, _lee = self.household(dies=1, stage="post_step")
        self.policy(kim, InsuranceType.LONG_TERM_CARE)
        self.policy(kim, InsuranceType.AUTO, premium=1_000)
        self.through_november()
        self.assertEqual(self.premiums(), {2026: 9_000})
        self.assertEqual(deductible_insurance_premiums(kim), 4_960)  # the 2026 limit to 70

    def test_a_budget_shared_with_the_heir_pays_the_premium_once(self):
        for kind in (InsuranceType.AUTO, InsuranceType.LONG_TERM_CARE):
            with self.subTest(kind=kind.name):
                kim, lee = self.household(dies=1)
                kim.spending = lee.spending
                self.policy(kim, kind)
                self.run_model()
                self.assertEqual(self.premiums(), {2026: 8_000})

    def test_a_canceled_one_ends_quietly(self):
        kim, _lee = self.household()
        self.policy(kim, InsuranceType.HEALTH).cancel_policy()
        self.run_model()
        self.assertFalse(any("ended at the death" in event.message for event in self.model.event_log.list))


class TestBenefits(_Household):
    def test_disability_benefits_stop(self):
        # $3,000 a month from April; Kim dies in July, after that month's benefit.
        kim, _lee = self.household(end=2028, born=("1975-02", "1976-02"))
        policy = self.policy(kim, DisabilityCoverage(benefit_pct=60), premium=0)
        policy.coverage.open_claim(5_000)
        self.run_model()
        self.assertEqual(policy.coverage.benefits_paid, 4 * 3_000)

    def test_a_survivor_has_no_claim_on_the_long_term_care_policy(self):
        kim, lee = self.household(end=2027)
        policy = self.policy(kim, LongTermCareCoverage(elimination_months=0))
        LongTermCare(lee).start_episode("nursing_home", months=24)
        self.run_model()
        self.assertEqual(policy.stat_claims_paid_out, 0)

    def test_the_decedents_own_care_is_claimed_before_the_policy_ends(self):
        kim, _lee = self.household()
        policy = self.policy(kim, LongTermCareCoverage(elimination_months=0))
        policy.coverage_amount = 20_000
        care = LongTermCare(kim)
        care.start_episode("nursing_home", months=24)
        self.through_november()
        self.assertAlmostEqual(policy.stat_claims_paid_out, 20_000)
        # Six months of care, less what the policy paid, are left for the return (no premium is due while it pays).
        self.assertAlmostEqual(unreimbursed_medical_expenses(kim), care.config.annual_cost / 2 - 20_000, places=2)

    def test_a_survivors_medical_costs_are_their_own(self):
        kim, lee = self.household(end=2027)
        self.policy(kim, HealthCoverage(oop_max_annual=1_000))
        costs = MedicalCosts(lee, annual_cost=12_000)
        self.run_model()
        self.assertAlmostEqual(costs.oop_ytd, 0)
        self.assertAlmostEqual(costs.gross_costs_ytd, 12_000)


class TestMarketplaceCoverage(_Household):
    BORN = ("1970-02", "1975-02")

    def marketplace(self, owner):
        return self.policy(owner, HealthCoverage(marketplace=MarketplaceCoverage(700)), premium=12_000)

    def test_goes_on_for_a_surviving_spouse(self):
        kim, lee = self.household(end=2027, born=self.BORN)
        policy = self.marketplace(kim)
        self.run_model()
        self.assertIs(policy.person, lee)
        self.assertAlmostEqual(self.premiums()[2026], 12_000)  # July's too, which Kim no longer paid
        self.assertAlmostEqual(self.premiums()[2027], 12_000)
        self.assertEqual(len(policy.coverage.ptc_months), 12)

    def test_ends_when_the_spouse_has_a_policy_too(self):
        kim, lee = self.household(end=2027, born=self.BORN)
        policies = self.marketplace(kim), self.marketplace(lee)
        self.run_model()
        self.assertAlmostEqual(self.premiums()[2026], 6_000 + 12_000)
        self.assertAlmostEqual(self.premiums()[2027], 12_000)
        self.assertEqual([policy.is_active for policy in policies], [False, True])

    def test_ends_with_another_heir_and_the_credit_is_on_the_final_return(self):
        # Six months of a benchmark of 700. Income of 40,000 is 255% of the poverty line for one (15,650).
        kim, _lee = self.household(heir="child", born=self.BORN)
        policy = self.marketplace(kim)
        kim.income.add(IncomeType.ORDINARY, 40_000)
        returns = self.run_model().tax_returns.values()
        self.assertEqual(policy.coverage.ptc_months, [(1_000, 700, 0)] * 6)
        self.assertAlmostEqual(self.premiums()[2026], 6_000)
        credit = {r.member_names: r.credits.get("premium_tax_credit", 0) for r in returns}
        self.assertGreater(credit[("Kim",)], 0)
        self.assertEqual(credit[("Lee",)], 0)


class TestMedicalCosts(_Household):
    def returned(self, heir="spouse", *, income=120_000, **options):
        kim, _lee = self.household(heir=heir, **options)
        self.costs = MedicalCosts(kim, annual_cost=50_000)
        kim.income.add(IncomeType.ORDINARY, income)
        (found,) = [r for r in self.run_model().tax_returns.values() if "Kim" in r.member_names]
        return found

    def test_are_on_the_joint_return_of_the_year(self):
        filed = self.returned()
        self.assertAlmostEqual(filed.itemized_components["medical"], 91_000)
        self.assertAlmostEqual(filed.federal_tax, 1_700)

    def test_are_on_the_final_return_of_a_single_person(self):
        filed = self.returned("child")
        self.assertEqual(filed.member_names, ("Kim",))
        self.assertAlmostEqual(filed.itemized_components["medical"], 91_000)
        self.assertAlmostEqual(filed.federal_tax, 2_836)

    def test_of_the_month_of_the_death_are_counted_once(self):
        # Dying in pre_step or in the events stage, the seventh month's charge is not paid as such; after the month's bills
        # it is, and the estate pays that much less.
        for stage, months in (("pre_step", 6), ("events", 6), ("post_step", 7)):
            with self.subTest(stage=stage):
                self.assertAlmostEqual(self.returned(stage=stage).itemized_components["medical"], 91_000)
                self.assertAlmostEqual(self.costs.stat_medical_costs, months * 50_000 / 12)
                self.assertAlmostEqual(self.costs.final_cost[0], 100_000 - months * 50_000 / 12)

    def test_of_care_paid_in_the_month_of_the_death(self):
        for stage, months in (("events", 6), ("post_step", 7)):
            with self.subTest(stage=stage):
                kim, _lee = self.household(stage=stage)
                care = LongTermCare(kim)
                care.start_episode("nursing_home", months=24)
                self.through_november()
                self.assertAlmostEqual(
                    unreimbursed_medical_expenses(kim), care.config.annual_cost * months / 12, places=2
                )

    def test_after_a_health_policys_cost_sharing(self):
        kim, _lee = self.household()
        self.policy(kim, HealthCoverage(oop_max_annual=9_000), premium=0, deductible=1_000)
        MedicalCosts(kim, annual_cost=50_000)
        self.run_model()
        self.assertAlmostEqual(unreimbursed_medical_expenses(kim), 9_000)

    def test_that_the_estate_deducts_from_the_estate_tax(self):
        # With an exemption of 0 the estate owes tax, and its own deduction took the 75,000. 25,000 less 9,000 is left,
        # less than the standard deduction.
        config = FinancialConfig()
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 0}}})
        filed = self.returned("child", config=config)
        kim = self.people[0]
        self.assertTrue(us_profile(kim).estate_tax_due)
        self.assertAlmostEqual(unreimbursed_medical_expenses(kim), 25_000)
        self.assertEqual(filed.member_names, ("Kim",))

    def test_paid_from_an_hsa_are_not_deducted(self):
        # Pub. 502: "aren't deductible if paid with a tax-free distribution from any ... health savings account".
        kim, lee = self.household()
        for person in (kim, lee):
            for account in person.bank_accounts:
                account.balance = 0
        HealthSavingsAccount(kim, balance=10_000, growth_pct=0)
        MedicalCosts(kim, annual_cost=24_000)
        self.run_model()
        # Five months of 2,000 from the HSA, a sixth unpaid as a debt; the final year is twice 24,000.
        self.assertAlmostEqual(us_profile(kim).hsa_medical_reimbursed, 10_000)
        self.assertAlmostEqual(unreimbursed_medical_expenses(kim), 48_000 - 10_000)

    def test_medicare_premiums_until_the_month_before(self):
        for stage, months in (("events", 6), ("post_step", 7)):
            with self.subTest(stage=stage):
                kim, _lee = self.household(stage=stage)
                Medicare(kim)
                self.run_model()
                premium = medicare_annual_premium(kim, 2026)
                self.assertAlmostEqual(unreimbursed_medical_expenses(kim), months * premium / 12, 2)

    def test_the_premium_of_the_long_term_care_policy_is_the_decedents(self):
        # An heir other than the spouse does not deduct it. 2026: at most 6,200 over 70.
        kim, lee = self.household(heir="child")
        self.policy(kim, InsuranceType.LONG_TERM_CARE)
        self.through_november()
        self.assertEqual((deductible_insurance_premiums(kim), deductible_insurance_premiums(lee)), (6_200, 0))


if __name__ == "__main__":
    unittest.main()
