# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tests for mortality wiring, death orchestration, and estate transfer."""

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.federal import FilingStatus
from ..housing.home import Home, HomeExpenses, Mortgage
from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, MortalityMode, Person, Spending
from ..work.job import Job, Salary


def _make_home(person, purchase_price=400000, loan_amount=300000, rate=4.5):
    mortgage = Mortgage(original_amount=loan_amount, start_year=2026, term_years=30, rate_pct=rate)
    expenses = HomeExpenses(
        model=person.model,
        property_tax_pct=1.0,
        insurance_pct=0.0,
        maintenance_annual=0,
        maintenance_growth_pct=0.0,
        improvement_annual=0,
        improvement_growth_pct=0.0,
        hoa_annual=0,
        hoa_growth_pct=0.0,
    )
    return Home(
        owner=person,
        name="Test House",
        purchase_price=purchase_price,
        value_growth_pct=0.0,
        mortgage=mortgage,
        expenses=expenses,
    )


class TestMortalityModes(unittest.TestCase):
    def test_immortal_is_default_and_never_dies(self):
        model = LifeModel(start_year=2026, end_year=2076)
        family = Family(model)
        person = Person(family, "Ancient", age=80, retirement_age=100, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=1000, interest_pct=0)
        model.run()
        self.assertFalse(person.is_deceased)
        self.assertEqual(person.mortality_mode, MortalityMode.IMMORTAL)

    def test_fixed_age_death(self):
        model = LifeModel(start_year=2026, end_year=2036)
        family = Family(model)
        person = Person(
            family,
            "Mort",
            age=61,
            retirement_age=100,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=65,
        )
        BankAccount(person, company="Bank", balance=10000, interest_pct=0)
        Job(person, company="Co", role="Dev", salary=Salary(model=model, base_annual=50000))
        model.run()

        self.assertTrue(person.is_deceased)
        self.assertEqual(person.age, 65)  # aging stops at death
        # No income earned once dead: earning years are ages 61..64 (2026..2029), then zero.
        df = model.datacollector.get_model_vars_dataframe()
        income_by_year = dict(zip(df["Year"], df["Income"]))
        self.assertEqual(income_by_year[2029], 50000)
        # Died in January 2030 (the month Mort turned 65), after January's paycheck.
        self.assertAlmostEqual(income_by_year[2030], 50000 / 12, places=2)
        self.assertEqual(income_by_year[2035], 0)

    def test_stochastic_is_reproducible(self):
        def run_once():
            model = LifeModel(start_year=2026, end_year=2116, seed=1234)
            family = Family(model)
            person = Person(
                family,
                "Rand",
                age=50,
                retirement_age=100,
                spending=Spending(model, 0),
                gender=GenderAtBirth.MALE,
                mortality_mode=MortalityMode.STOCHASTIC,
            )
            BankAccount(person, company="Bank", balance=1000, interest_pct=0)
            model.run()
            df = model.datacollector.get_model_vars_dataframe()
            return person.age, person.is_deceased, list(df["Year"])

        a = run_once()
        b = run_once()
        self.assertEqual(a, b)
        # Over a 90-year horizon from age 50, a stochastic person is essentially certain to die.
        self.assertTrue(a[1])


class TestEstateTransferToSpouse(unittest.TestCase):
    def test_spouse_inherits_bank_and_death_benefit(self):
        model = LifeModel(start_year=2026, end_year=2030)
        family = Family(model)
        breadwinner = Person(
            family,
            "Bread",
            age=75,
            retirement_age=100,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=75,
        )
        spouse = Person(family, "Spouse", age=75, retirement_age=100, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        BankAccount(breadwinner, company="B1", balance=20000, interest_pct=0)
        BankAccount(spouse, company="B2", balance=5000, interest_pct=0)
        LifeInsurance(
            owner=breadwinner,
            policy_type=LifeInsuranceType.TERM,
            death_benefit=500000,
            premium_monthly=0,
            term_years=30,
        )
        model.run()

        self.assertTrue(breadwinner.is_deceased)
        self.assertFalse(spouse.is_deceased)
        self.assertNotIn(breadwinner, family.members)
        # Spouse now holds both banks plus the death benefit: 5000 + 20000 + 500000.
        self.assertAlmostEqual(spouse.bank_account_balance, 525000, delta=1.0)
        self.assertIsNone(spouse.spouse)

        # Death benefits stat is recorded in the death year (2026).
        df = model.datacollector.get_model_vars_dataframe()
        death_benefits = dict(zip(df["Year"], df["Death Benefits"]))
        self.assertEqual(death_benefits[2026], 500000)

    def test_filing_status_switches_to_single_after_death(self):
        model = LifeModel(start_year=2026, end_year=2030)
        family = Family(model)
        breadwinner = Person(
            family,
            "Bread",
            age=74,
            retirement_age=100,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=75,
        )
        spouse = Person(family, "Spouse", age=74, retirement_age=100, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        BankAccount(spouse, company="B2", balance=5000, interest_pct=0)
        model.run()

        # Files jointly in the death year, single thereafter.
        self.assertEqual(spouse.filing_status, FilingStatus.SINGLE)

    def test_mortgage_still_serviced_after_owner_dies(self):
        model = LifeModel(start_year=2026, end_year=2031)
        family = Family(model)
        breadwinner = Person(
            family,
            "Bread",
            age=74,
            retirement_age=100,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=75,
        )
        spouse = Person(family, "Spouse", age=74, retirement_age=100, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        BankAccount(spouse, company="B2", balance=500000, interest_pct=0)
        home = _make_home(breadwinner)
        principal_at_start = home.mortgage.principal
        model.run()

        # Home transferred to the surviving spouse and mortgage kept amortizing.
        self.assertIn(home, spouse.homes)
        self.assertNotIn(home, breadwinner.homes)
        self.assertLess(home.mortgage.principal, principal_at_start)


class TestEstateTransferNonSpouse(unittest.TestCase):
    def test_estate_flows_to_child_when_both_parents_die(self):
        model = LifeModel(start_year=2026, end_year=2030)
        family = Family(model)
        dad = Person(
            family,
            "Dad",
            age=79,
            retirement_age=100,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=80,
        )
        mom = Person(
            family,
            "Mom",
            age=79,
            retirement_age=100,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=80,
        )
        dad.get_married(mom)
        child = Person(family, "Kid", age=40, retirement_age=100, spending=Spending(model, 0))
        BankAccount(dad, company="D", balance=30000, interest_pct=0)
        BankAccount(mom, company="M", balance=20000, interest_pct=0)
        BankAccount(child, company="C", balance=1000, interest_pct=0)
        model.run()

        self.assertTrue(dad.is_deceased)
        self.assertTrue(mom.is_deceased)
        self.assertFalse(child.is_deceased)
        # Child ends up with everyone's cash: 1000 + 30000 + 20000.
        self.assertAlmostEqual(child.bank_account_balance, 51000, delta=1.0)

    def test_nonspouse_pretax_inheritance_is_taxed(self):
        # Pins the lump-sum simplification under the explicit "lump_sum" mode ("ten_year" is
        # the default; this mode must reproduce the earlier behavior exactly).
        model = LifeModel(start_year=2026, end_year=2027)
        model.config.model.estate.inherited_pretax_mode = "lump_sum"
        family = Family(model)
        parent = Person(
            family,
            "Parent",
            age=80,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=80,
        )
        child = Person(family, "Kid", age=41, retirement_age=100, spending=Spending(model, 0))
        BankAccount(child, company="C", balance=1000, interest_pct=0)
        TraditionalIRA(owner=parent, balance=100000, growth_pct=0)
        model.run()

        self.assertTrue(parent.is_deceased)
        # The inherited pre-tax balance was distributed as a lump sum and taxed to the child, so
        # the child's cash gain is less than the full $100k.
        df = model.datacollector.get_model_vars_dataframe()
        taxes = dict(zip(df["Year"], df["Taxes"]))
        self.assertGreater(taxes[2026], 0)
        self.assertLess(child.bank_account_balance, 101000)


class TestPerAccountBeneficiary(unittest.TestCase):
    """Per-account beneficiary designation honored in _transfer_estate."""

    def _family_with_designated_ira(self, *, designate_child=True, child_dies_first=False):
        from ..config.financial_config import FinancialConfig

        cfg = FinancialConfig()
        # Use the lump-sum path so the designated routing is visible in a single year.
        cfg.model.estate.inherited_pretax_mode = "lump_sum"
        model = LifeModel(start_year=2026, end_year=2027, config=cfg)
        family = Family(model)
        # Everyone stays below RMD age (73) so the IRA balance isolates the death transfer itself:
        # Traditional IRAs take required minimum distributions, which would otherwise draw it down.
        breadwinner = Person(
            family,
            "Bread",
            age=70,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=70,
        )
        spouse = Person(family, "Spouse", age=69, retirement_age=50, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        child = Person(family, "Kid", age=41, retirement_age=100, spending=Spending(model, 0))
        BankAccount(breadwinner, company="B1", balance=50000, interest_pct=0)
        BankAccount(spouse, company="B2", balance=0, interest_pct=0)
        BankAccount(child, company="C", balance=0, interest_pct=0)
        ira = TraditionalIRA(owner=breadwinner, balance=100000, growth_pct=0)
        if designate_child:
            ira.beneficiary = child
        if child_dies_first:
            child.is_deceased = True
        return model, breadwinner, spouse, child, ira

    def test_designated_ira_routed_to_child_residual_to_spouse(self):
        model, breadwinner, spouse, child, _ira = self._family_with_designated_ira()
        model.run()

        self.assertTrue(breadwinner.is_deceased)
        # The IRA went to the designated child as a taxable pre-tax inheritance (lump-sum mode):
        # child got the $100k minus the income tax settled at year end.
        self.assertGreater(child.bank_account_balance, 0)
        self.assertLessEqual(child.bank_account_balance, 100000)
        # The residual estate (the $50k bank account) went to the surviving spouse, not the child.
        self.assertAlmostEqual(spouse.bank_account_balance, 50000, delta=1.0)

    def test_spouse_designee_gets_tax_free_rollover(self):
        model, _breadwinner, spouse, _child, ira = self._family_with_designated_ira()
        ira.beneficiary = spouse
        model.run()

        # Spouse designee: no taxable distribution, the account itself rolls over intact.
        self.assertIs(ira.person, spouse)
        self.assertEqual(ira.balance, 100000)
        df = model.datacollector.get_model_vars_dataframe()
        self.assertEqual(sum(df["Taxes"]), 0)

    def test_predeceased_beneficiary_falls_back_to_residual_path(self):
        model, _breadwinner, spouse, child, ira = self._family_with_designated_ira(child_dies_first=True)
        model.run()

        # The designation is void (child predeceased); the pre-tax balance follows the residual
        # path to the spouse: tax-free spousal rollover of the account.
        self.assertIs(ira.person, spouse)
        self.assertEqual(ira.balance, 100000)
        self.assertEqual(child.bank_account_balance, 0)

    def test_nonspouse_designation_stays_in_estate_tax_base(self):
        # The marital deduction shelters only what actually passes to the spouse.
        # $2M IRA designated to a child + $1M residual bank to the spouse, $1M exemption:
        # taxable base = $3M - $1M marital share = $2M; tax = ($2M - $1M) x 40% = $400k,
        # charged to the residual inheritor (the spouse) -> spouse nets $600k.
        from ..config.financial_config import FinancialConfig

        cfg = FinancialConfig()
        cfg.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 1000000}}})
        cfg.model.economy.equity_return = 0
        model = LifeModel(start_year=2026, end_year=2026, config=cfg)
        family = Family(model)
        # Bread dies at 72 (before RMDs start), so no January RMD leaves the IRA before the
        # January death and the estate keeps its round numbers.
        breadwinner = Person(
            family,
            "Bread",
            age=72,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=72,
        )
        spouse = Person(family, "Spouse", age=75, retirement_age=50, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        child = Person(family, "Kid", age=41, retirement_age=100, spending=Spending(model, 0))
        BankAccount(breadwinner, company="B1", balance=1000000, interest_pct=0)
        BankAccount(spouse, company="B2", balance=0, interest_pct=0)
        BankAccount(child, company="C", balance=0, interest_pct=0)
        ira = TraditionalIRA(owner=breadwinner, balance=2000000, growth_pct=0)
        ira.beneficiary = child
        model.run()

        self.assertTrue(breadwinner.is_deceased)
        events = " | ".join(e.message for e in model.event_log.list)
        self.assertIn("Estate tax of $400,000", events)
        self.assertAlmostEqual(spouse.bank_account_balance, 600000, delta=1.0)

    def _estate_with(self, *, heir_is_spouse=False, **contract):
        """The federal estate tax of an owner of 72 who leaves one annuity, with an exemption of $1M; no interest."""
        from ..config.financial_config import FinancialConfig
        from ..insurance.annuity import Annuity, AnnuityType

        cfg = FinancialConfig()
        cfg.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 1000000}}})
        cfg.model.tax.federal.estate_tax_rate = 40.0
        model = LifeModel(start_year=2026, end_year=2027, config=cfg, checks="strict")
        family = Family(model)
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 72}
        owner = Person(family, "Owner", age=72, retirement_age=50, spending=Spending(model, 0), **dies)
        heir = Person(family, "Heir", age=60, retirement_age=50, spending=Spending(model, 0))
        if heir_is_spouse:
            owner.get_married(heir)
        for person in (owner, heir):
            BankAccount(person, company="B", balance=0, interest_pct=0)
        if contract.pop("joint", False):
            contract["joint_annuitant"] = heir
        Annuity(owner, **{"annuity_type": AnnuityType.FIXED, "rate_pct": 0, **contract})
        model.run()
        frame = model.ledger.to_frame()
        return frame[frame.sink == "IRS: estate tax"].amount.sum(), heir

    def test_an_annuity_others_are_paid_from_is_in_the_gross_estate(self):
        """IRC §2039(a): "the value of an annuity or other payment receivable by any beneficiary by reason of surviving
        the decedent". The value is the price of a comparable contract (Treas. Reg. §20.2031-8(a)(1))."""
        from ..insurance.annuity import AnnuityPayoutType, calculate_annuity_factor

        with self.subTest("a death benefit"):
            tax, _ = self._estate_with(balance=3000000)
            self.assertAlmostEqual(tax, 0.4 * 2000000, places=2)
        paying = {"in_payout": True, "payout_monthly": 25000}
        # The owner's payment of the month of the death, in the bank, less the tax the estate owes on it: 25,000 less the
        # deductions of 16,100, 2,050 and 6,000 is 850, at 10% and the default state's 6%.
        own = 25000 - 0.16 * 850
        with self.subTest("the rest of a guarantee"):
            certain = AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN
            tax, _ = self._estate_with(payout_type=certain, payments_left=100, **paying)
            self.assertAlmostEqual(tax, 0.4 * (own + 99 * 25000 - 1000000), places=2)
        with self.subTest("a survivor's share"):
            joint = {"payout_type": AnnuityPayoutType.JOINT_AND_SURVIVOR, "survivor_pct": 50, "joint": True}
            tax, heir = self._estate_with(**joint, **paying)
            payments = calculate_annuity_factor(60, 0.0, AnnuityPayoutType.LIFE_ONLY, gender=heir.gender)
            self.assertAlmostEqual(tax, 0.4 * (own + 12500 * payments - 1000000), places=2)
        with self.subTest("nothing after the owner"):
            tax, _ = self._estate_with(**paying)
            self.assertEqual(tax, 0)

    def test_an_annuity_for_the_spouse_has_the_marital_deduction(self):
        from ..insurance.annuity import AnnuityPayoutType

        joint = {"payout_type": AnnuityPayoutType.JOINT_AND_SURVIVOR, "in_payout": True, "payout_monthly": 25000}
        for contract in ({"balance": 3000000}, joint):
            with self.subTest(contract=contract):
                self.assertEqual(self._estate_with(heir_is_spouse=True, **contract)[0], 0)

    def test_spousal_residual_alone_still_untaxed(self):
        # Control for the above: everything to the spouse -> fully sheltered, no estate tax.
        from ..config.financial_config import FinancialConfig

        cfg = FinancialConfig()
        cfg.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 1000000}}})
        model = LifeModel(start_year=2026, end_year=2026, config=cfg)
        family = Family(model)
        breadwinner = Person(
            family,
            "Bread",
            age=76,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=76,
        )
        spouse = Person(family, "Spouse", age=75, retirement_age=50, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        BankAccount(breadwinner, company="B1", balance=3000000, interest_pct=0)
        BankAccount(spouse, company="B2", balance=0, interest_pct=0)
        model.run()

        events = " | ".join(e.message for e in model.event_log.list)
        self.assertNotIn("Estate tax", events)
        self.assertAlmostEqual(spouse.bank_account_balance, 3000000, delta=1.0)

    def test_life_insurance_designated_beneficiary_paid(self):
        model = LifeModel(start_year=2026, end_year=2027)
        family = Family(model)
        breadwinner = Person(
            family,
            "Bread",
            age=75,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=76,
        )
        spouse = Person(family, "Spouse", age=74, retirement_age=50, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        child = Person(family, "Kid", age=40, retirement_age=100, spending=Spending(model, 0))
        BankAccount(spouse, company="B2", balance=0, interest_pct=0)
        BankAccount(child, company="C", balance=0, interest_pct=0)
        LifeInsurance(
            owner=breadwinner,
            policy_type=LifeInsuranceType.TERM,
            death_benefit=250000,
            premium_monthly=0,
            term_years=30,
            beneficiary=child,
        )
        model.run()

        # The death benefit goes to the designated child even though a spouse survives.
        self.assertAlmostEqual(child.bank_account_balance, 250000, delta=1.0)
        self.assertAlmostEqual(spouse.bank_account_balance, 0, delta=1.0)


class TestMaritalDeductionForANonCitizenSpouse(unittest.TestCase):
    """IRC §2056(d)(1) in a U.S.-only household: the marital deduction needs a surviving spouse who is a U.S. citizen.

    Bread, a U.S. citizen in Texas, dies in January 2026 leaving a $3,000,000 bank account to his wife, who lives with
    him. The exemption is $1,000,000 and the rate 40%.

    * She holds a green card (a U.S. permanent resident, not a citizen): no marital deduction (a qualified domestic
      trust is not modeled), so (3,000,000 - 1,000,000) x 40% = **800,000**, charged to her as the residual
      inheritor: she keeps 3,000,000 - 800,000 = **2,200,000**.
    * She is a U.S. citizen: the whole estate passes free of tax, **0**, and she keeps **3,000,000**.
    """

    def _run(self, citizenships):
        from ..config.financial_config import FinancialConfig

        cfg = FinancialConfig()
        cfg.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 1000000}}})
        cfg.model.tax.federal.estate_tax_rate = 40.0
        model = LifeModel(start_year=2026, end_year=2026, config=cfg)
        family = Family(model)
        bread = Person(
            family, "Bread", age=76, retirement_age=50, spending=Spending(model, 0), state="TX",
            mortality_mode=MortalityMode.FIXED_AGE, death_age=76,
        )  # fmt: skip
        spouse = Person(
            family, "Spouse", age=75, retirement_age=50, spending=Spending(model, 0), state="TX",
            citizenships=citizenships,
        )  # fmt: skip
        bread.get_married(spouse)
        BankAccount(bread, company="B1", balance=3000000, interest_pct=0)
        BankAccount(spouse, company="B2", balance=0, interest_pct=0)
        model.run()
        self.assertFalse(model.multi_country)
        self.assertTrue(bread.is_deceased)
        paid = model.ledger.to_frame()
        return paid[paid.sink == "IRS: estate tax"].amount.sum(), spouse.bank_account_balance

    def test_a_green_card_spouse_gets_no_marital_deduction(self):
        from ..jurisdiction import Citizenship

        tax, kept = self._run([Citizenship("US", kind="permanent_resident")])
        self.assertAlmostEqual(tax, 800_000.0, places=4)
        self.assertAlmostEqual(kept, 2_200_000.0, delta=1.0)

    def test_a_citizen_spouse_gets_the_marital_deduction(self):
        tax, kept = self._run(["US"])
        self.assertEqual(tax, 0.0)
        self.assertAlmostEqual(kept, 3_000_000.0, delta=1.0)


class TestPensionSurvivorAtDeath(unittest.TestCase):
    def _couple(self, *, survivor_percent, death_age=76):
        model = LifeModel(start_year=2026, end_year=2030)
        family = Family(model)
        breadwinner = Person(
            family,
            "Bread",
            age=75,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=death_age,
        )
        spouse = Person(family, "Spouse", age=75, retirement_age=50, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        BankAccount(spouse, company="B2", balance=0, interest_pct=0)
        Pension(breadwinner, company="MegaCorp", vesting_years=5, benefit_annual=40000, survivor_pct=survivor_percent)
        return model, breadwinner, spouse

    def test_survivor_pension_continues_at_reduced_amount(self):
        model, breadwinner, spouse = self._couple(survivor_percent=50)
        model.run()

        self.assertTrue(breadwinner.is_deceased)
        # The pension survived (moved to the spouse) at half the benefit.
        self.assertEqual(len(spouse.pensions), 1)
        self.assertEqual(len(breadwinner.pensions), 0)
        self.assertEqual(spouse.pensions[0].benefit_amount, 20000)
        # The spouse receives the reduced stream in years after the death.
        df = model.datacollector.get_model_vars_dataframe()
        pension_income = dict(zip(df["Year"], df["Pension Income"]))
        # Breadwinner dies at start of 2027 (age 76). 2026 full benefit, 2027+ reduced to survivor.
        self.assertEqual(pension_income[2026], 40000)
        # The death comes in January after that month's full payment, then the survivor's.
        self.assertAlmostEqual(pension_income[2027], 40000 / 12 + 20000 * 11 / 12, places=2)
        self.assertEqual(pension_income[2030], 20000)

    def test_single_life_pension_terminates(self):
        model, breadwinner, spouse = self._couple(survivor_percent=0)
        model.run()

        self.assertTrue(breadwinner.is_deceased)
        # No survivor election: the pension terminates and is not inherited.
        self.assertEqual(len(spouse.pensions), 0)
        self.assertEqual(len(breadwinner.pensions), 0)
        df = model.datacollector.get_model_vars_dataframe()
        pension_income = dict(zip(df["Year"], df["Pension Income"]))
        self.assertEqual(pension_income[2026], 40000)  # full benefit the year before death
        # Terminates at death (January 2027, age 76), after that month's payment.
        self.assertAlmostEqual(pension_income[2027], 40000 / 12, places=2)
        self.assertEqual(pension_income[2030], 0)

    def test_survivor_transfer_runs_before_benefit_sweep(self):
        # The survivor transfer must happen before
        # _remove_from_simulation's Benefit sweep, or the continued stream would be deleted.
        model, _breadwinner, spouse = self._couple(survivor_percent=50)
        model.run()
        # The pension agent still exists in the model (not swept) and is owned by the spouse.
        surviving = spouse.pensions[0]
        self.assertIn(surviving, model.agents)
        self.assertIs(surviving.person, spouse)

    def test_nonretired_survivor_receives_benefit_immediately(self):
        # The survivor annuity is in pay immediately — eligibility must not
        # re-evaluate against the survivor's own retirement status. A 50-year-old working widow
        # of a retired pensioner receives the survivor benefit from the year of death.
        model = LifeModel(start_year=2026, end_year=2030)
        family = Family(model)
        retiree = Person(
            family,
            "Retiree",
            age=71,
            retirement_age=65,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=72,
        )
        widow = Person(family, "Widow", age=50, retirement_age=65, spending=Spending(model, 0))
        retiree.get_married(widow)
        BankAccount(widow, company="WB", balance=0, interest_pct=0)
        Pension(retiree, company="MegaCorp", vesting_years=5, benefit_annual=40000, survivor_pct=50)
        model.run()

        self.assertTrue(retiree.is_deceased)
        self.assertFalse(widow.is_retired)  # still working, far from retirement age
        df = model.datacollector.get_model_vars_dataframe()
        pension_income = dict(zip(df["Year"], df["Pension Income"]))
        # Retiree dies at the start of 2027 (age 72): full benefit in 2026, and the survivor
        # benefit is paid to the non-retired widow every year from 2027 on — not $0 until she
        # retires.
        self.assertEqual(pension_income[2026], 40000)
        # The death comes in January after that month's full payment, then the survivor's.
        self.assertAlmostEqual(pension_income[2027], 40000 / 12 + 20000 * 11 / 12, places=2)
        self.assertEqual(pension_income[2030], 20000)

    def test_no_spouse_survivor_pension_still_terminates(self):
        # Survivor election but no surviving spouse: pension terminates (to the non-spouse heir it
        # does not continue).
        model = LifeModel(start_year=2026, end_year=2028)
        family = Family(model)
        parent = Person(
            family,
            "Parent",
            age=74,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=75,
        )
        child = Person(family, "Kid", age=40, retirement_age=100, spending=Spending(model, 0))
        BankAccount(child, company="C", balance=0, interest_pct=0)
        Pension(parent, company="MegaCorp", vesting_years=5, benefit_annual=40000, survivor_pct=50)
        model.run()
        self.assertEqual(len(child.pensions), 0)


class TestDeathConservation(unittest.TestCase):
    def test_money_conserved_through_spousal_death(self):
        model = LifeModel(start_year=2026, end_year=2027)
        family = Family(model)
        breadwinner = Person(
            family,
            "Bread",
            age=74,
            retirement_age=50,
            spending=Spending(model, 0),
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=75,
        )
        spouse = Person(family, "Spouse", age=74, retirement_age=50, spending=Spending(model, 0))
        breadwinner.get_married(spouse)
        BankAccount(breadwinner, company="B1", balance=40000, interest_pct=0)
        BankAccount(spouse, company="B2", balance=10000, interest_pct=0)
        model.run()

        # No income, no spending, no interest: assets are exactly conserved into the survivor.
        self.assertAlmostEqual(spouse.bank_account_balance, 50000, delta=1.0)


if __name__ == "__main__":
    unittest.main()
