# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The health, mortality, death and property hooks.

ZZ has its own mortality table (``q`` = 1% for men below 80, 1.0 from 80) and a health system with a flat 1,200 ZZD
premium; ZY has no health model or mortality table, a 2% transfer tax at purchase and a 1.5% probate fee. Worked
figures:

* a ZZ resident charged ZZ's premium pays 1,200 / 12 = 100 ZZD a covered month;
* a ZY home bought for 200,000 ZYD pays a 4,000 ZYD transfer tax at closing;
* ZZ's care aid pays a care month of a resident with at most 50,000 ZZD less a 25% co-payment
  (:class:`TestLongTermCareProgram` has the worksheet);
* a ZY resident dying with 50,000 ZYD in a bank and a brokerage account of 30,000 ZYD (basis 10,000) leaves a ZY estate
  of 80,000 ZYD and pays a 1,200 ZYD probate fee, after ZY's death rules (on_death, then the step-up of the brokerage
  account to its value) and its (empty) estate tax.
"""

import unittest
import warnings
from unittest import mock

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..countries import get_country
from ..countries.ca.hooks import CA_LONG_TERM_CARE
from ..countries.us import estate as us_estate
from ..countries.us import mortality as us_mortality
from ..countries.us.health import MEDICARE, US_HEALTH_SYSTEM, US_MEDICAID
from ..countries.us.medicaid import USMedicaid, medicaid_rules
from ..countries.us.profile import us_profile
from ..countries.us.property import US_PROPERTY_RULES, section_121_exclusion
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..death import Estate, death_tax_systems
from ..health_system import (
    HealthSystem,
    MeansTestedCare,
    NoHealthSystem,
    active_health_system,
    health_system_for,
    switch_health_system,
)
from ..healthcare.long_term_care import LongTermCare
from ..healthcare.medical_costs import MedicalCosts
from ..healthcare.medicare import Medicare
from ..healthcare.public_coverage import PublicHealthCoverage
from ..housing.home import Home, HomeExpenses, HomePurchase, Mortgage, qualified_residence_interest
from ..model import LifeModel
from ..mortality_table import MortalityTable
from ..people import mortality as legacy_mortality
from ..people.family import Family
from ..people.person import GenderAtBirth, MortalityMode, Person, Spending
from ..property_rules import PropertyRules
from ..spec.validate import validate_spec
from .stub_countries import ZYTaxSystem, register_stub_countries, stub_fx_config
from .stub_countries.zy import ZY_PROBATE_PCT, ZY_TRANSFER_TAX_PCT, ZYPropertyRules
from .stub_countries.zz import ZZ_CARE_AID, ZZ_HEALTH_PREMIUM, ZZ_HEALTH_SYSTEM, ZZ_MORTALITY_Q, ZZ_MORTALITY_TABLE


def _model(**kwargs) -> LifeModel:
    return LifeModel(start_year=2026, end_year=kwargs.pop("end_year", 2027), seed=1, config=stub_fx_config(), **kwargs)


def _person(model, name="Ann", age=50, country="ZZ", **kwargs) -> Person:
    return Person(Family(model), name, age, 100, Spending(model, base_annual=0), country=country, **kwargs)


def _expenses(model) -> HomeExpenses:
    return HomeExpenses(
        model=model,
        property_tax_pct=0.0,
        insurance_pct=0.0,
        maintenance_annual=0,
        maintenance_growth_pct=0.0,
        improvement_annual=0,
        improvement_growth_pct=0.0,
        hoa_annual=0,
        hoa_growth_pct=0.0,
    )


class TestRegistry(unittest.TestCase):
    def test_the_us_pack_carries_every_hook(self):
        us = get_country("US")
        self.assertIs(us.health_system, US_HEALTH_SYSTEM)
        self.assertIs(us.property_rules, US_PROPERTY_RULES)
        self.assertIs(us.mortality_table, us_mortality.US_MORTALITY_TABLE)
        self.assertIsInstance(us.health_system, HealthSystem)
        self.assertIsInstance(us.property_rules, PropertyRules)
        self.assertIsInstance(us.mortality_table, MortalityTable)

    def test_the_ssa_table_moved_and_is_re_exported(self):
        self.assertIs(legacy_mortality.mortality_rates, us_mortality.mortality_rates)
        table = us_mortality.US_MORTALITY_TABLE
        for age in (-3, 0, 50, 85, 119, 140):
            for gender in (GenderAtBirth.MALE, GenderAtBirth.FEMALE):
                self.assertEqual(
                    table.annual_probability(age, gender), legacy_mortality.get_chance_of_mortality(age, gender)
                )
            self.assertEqual(
                table.annual_probability(age, GenderAtBirth.OTHER),
                legacy_mortality.get_blended_chance_of_mortality(age),
            )

    def test_a_country_without_hooks_has_none(self):
        register_stub_countries(self)
        system = health_system_for("ZY")
        self.assertIsInstance(system, NoHealthSystem)
        self.assertIsInstance(system, HealthSystem)
        self.assertIsNone(get_country("ZY").mortality_table)
        self.assertIsNone(get_country("ZZ").property_rules)
        self.assertIs(health_system_for("ZZ"), ZZ_HEALTH_SYSTEM)

    def test_hooks_must_be_the_countrys(self):
        from .stub_countries.zy import zy_country

        with self.assertRaises(ValueError):
            zy_country(property_rules=type("Rules", (ZYPropertyRules,), {"country": "ZZ"})())


class TestMortality(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_the_residence_countrys_table_is_read(self):
        model = _model()
        zz = _person(model, gender=GenderAtBirth.MALE)
        zz_woman = _person(model, "Bea", gender=GenderAtBirth.FEMALE)
        us = _person(model, "Cal", country="US", gender=GenderAtBirth.MALE)
        zy = _person(model, "Dee", country="ZY", gender=GenderAtBirth.MALE)
        self.assertEqual(zz.annual_mortality_chance(), ZZ_MORTALITY_Q)
        self.assertEqual(zz_woman.annual_mortality_chance(), ZZ_MORTALITY_Q / 2)
        self.assertEqual(us.annual_mortality_chance(), legacy_mortality.get_chance_of_mortality(50, GenderAtBirth.MALE))
        self.assertEqual(zy.annual_mortality_chance(), 0.0)
        self.assertEqual(ZZ_MORTALITY_TABLE.annual_probability(80, GenderAtBirth.OTHER), 1.0)

    def test_a_zz_resident_of_80_dies_in_the_first_month(self):
        model = _model()
        person = _person(model, age=80, mortality_mode=MortalityMode.STOCHASTIC)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.step()
        self.assertTrue(person.is_deceased)

    def test_the_draw_is_taken_without_a_table(self):
        """A month's draw is taken in a country without a table too, so the random stream does not depend on where
        anyone lives."""
        draws = []
        for country in ("ZY", "ZZ"):
            model = _model()
            _person(model, age=30, country=country, mortality_mode=MortalityMode.STOCHASTIC)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model.step()
            draws.append(model.random.random())
        self.assertEqual(draws[0], draws[1])


class TestHealth(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _year(self, model):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(12):
                model.step()

    def test_a_zz_resident_pays_the_flat_premium(self):
        model = _model()
        person = _person(model)
        BankAccount(person, company="ZZ Bank", balance=10_000.0, interest_pct=0.0, currency="ZZD")
        coverage = PublicHealthCoverage(person)
        self._year(model)
        self.assertAlmostEqual(coverage.stat_medical_costs, ZZ_HEALTH_PREMIUM, places=6)

    def test_a_zz_subsidy_pays_its_share_of_a_private_premium(self):
        from ..insurance.coverage import HealthCoverage
        from ..insurance.general_insurance import Insurance
        from .stub_countries.zz import ZZSubsidy

        model = _model()
        person = _person(model)
        BankAccount(person, company="ZZ Bank", balance=10_000.0, interest_pct=0.0, currency="ZZD")
        policy = Insurance(
            person, HealthCoverage(marketplace=ZZSubsidy(pct=25)), "ZZ Care", premium_annual=2_400,
            coverage_amount=1e6, currency="ZZD",
        )  # fmt: skip
        self._year(model)
        # 200 ZZD a month, a quarter paid by ZZ: the person pays 150 a month.
        self.assertAlmostEqual(policy.stat_premiums_paid, 12 * 150.0, places=6)
        self.assertEqual(policy.coverage.ptc_months, [])

    def test_a_country_without_a_health_model_charges_nothing(self):
        model = _model()
        person = _person(model, country="ZY", age=70)
        BankAccount(person, company="ZY Bank", balance=10_000.0, interest_pct=0.0, currency="ZYD")
        coverage, medicare, costs = PublicHealthCoverage(person), Medicare(person), MedicalCosts(person)
        care = LongTermCare(person, medicaid=True)
        self._year(model)
        self.assertEqual(
            (coverage.stat_medical_costs, medicare.stat_medical_costs, costs.stat_medical_costs), (0, 0, 0)
        )
        self.assertIsNone(care.means_tested_program())
        self.assertNotIn("medicare_enrolled", us_profile(person).health)

    def test_us_medicare_is_the_us_systems_coverage(self):
        model = _model()
        person = _person(model, country="US", age=70)
        self.assertIs(active_health_system(person), US_HEALTH_SYSTEM)
        self.assertIs(US_HEALTH_SYSTEM.coverage(person, 2026, 1), MEDICARE)
        young = _person(model, "Kim", country="US", age=40)
        self.assertIsNone(US_HEALTH_SYSTEM.coverage(young, 2026, 1))
        medicare = Medicare(person)
        self.assertEqual(US_HEALTH_SYSTEM.annual_premium(person, 2026), medicare.annual_premium())
        self.assertIs(US_HEALTH_SYSTEM.long_term_care_program(person), US_MEDICAID)
        self.assertEqual(US_HEALTH_SYSTEM.out_of_pocket_bands(model), model.config.healthcare.medical_cost_bands)
        self.assertIsNone(US_HEALTH_SYSTEM.marketplace(young))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.step()
        self.assertEqual(us_profile(person).health["medicare_enrolled"], (2026, 1))
        self.assertTrue(medicare._enrollment_logged)
        # The enrolment stays in the U.S. profile through a switch away and back (the switch a move runs).
        switch_health_system(person, "US", "ZZ", (2026, 2))
        switch_health_system(person, "ZZ", "US", (2027, 2))
        self.assertEqual(us_profile(person).health["medicare_enrolled"], (2026, 1))


class TestLongTermCareProgram(unittest.TestCase):
    """The long-term-care agent asks only the residence country's health system for its means-tested program.

    Worksheet (ZZ's care aid: cash and bank balances at most 50,000 ZZD, a 25% co-payment; home care at the stub
    levels' 80,080 ZZD a year, 6,673.33 a month in the start year):

    * with 40,000 ZZD the resident is eligible every month and pays 12 x 1,668.33 = 20,020; ZZ pays 60,060;
    * with 60,000 ZZD the resident pays two full months (13,346.67, leaving 46,653.33), then ten co-payments
      (16,683.33): 30,030 in all; ZZ pays 10 x 5,005 = 50,050.
    """

    def setUp(self):
        register_stub_countries(self)

    def _care_year(self, balance: float) -> tuple[Person, LongTermCare, LifeModel]:
        """A ZZ resident of 75 with ``balance`` ZZD in a bank, in home care all of the start year, with U.S. Medicaid
        refusing to be asked."""
        model = _model(end_year=2026)
        person = _person(model, age=75)
        BankAccount(person, company="ZZ Bank", balance=balance, interest_pct=0.0, currency="ZZD")
        care = LongTermCare(person, medicaid=True)
        care.start_episode("home_care", months=12)
        with (
            mock.patch.object(USMedicaid, "eligible", side_effect=AssertionError("asked U.S. Medicaid")),
            warnings.catch_warnings(),
        ):
            warnings.simplefilter("ignore")
            for _ in range(12):
                model.step()
        return person, care, model

    def test_every_program_is_a_means_tested_care(self):
        for program in (US_MEDICAID, ZZ_CARE_AID, CA_LONG_TERM_CARE):
            self.assertIsInstance(program, MeansTestedCare)
        self.assertIs(ZZ_HEALTH_SYSTEM.long_term_care_program(None), ZZ_CARE_AID)

    def test_zz_care_aid_pays_all_but_the_co_payment(self):
        person, care, model = self._care_year(40_000.0)
        self.assertIs(care.means_tested_program(), ZZ_CARE_AID)
        self.assertAlmostEqual(care.stat_medical_costs, 20_020.0, delta=0.01)
        self.assertAlmostEqual(care.program_paid_this_year, 60_060.0, delta=0.01)
        self.assertEqual(care.medicaid_paid_this_year, care.program_paid_this_year)
        self.assertAlmostEqual(person.bank_accounts[0].balance, 19_980.0, delta=0.01)
        self.assertIn("ZZ care aid began paying Ann's long-term care", [e.message for e in model.event_log.list])

    def test_zz_care_aid_pays_once_the_balances_are_under_its_limit(self):
        person, care, _ = self._care_year(60_000.0)
        self.assertAlmostEqual(care.stat_medical_costs, 30_030.0, delta=0.01)
        self.assertAlmostEqual(care.program_paid_this_year, 50_050.0, delta=0.01)
        self.assertAlmostEqual(person.bank_accounts[0].balance, 29_970.0, delta=0.01)

    def test_the_legacy_names_ask_the_residence_program(self):
        model = _model(end_year=2026)
        rich, poor = _person(model, age=75), _person(model, "Bo", age=75)
        BankAccount(rich, company="ZZ Bank", balance=80_000.0, interest_pct=0.0, currency="ZZD")
        BankAccount(poor, company="ZZ Bank", balance=1_000.0, interest_pct=0.0, currency="ZZD")
        self.assertFalse(LongTermCare(rich, medicaid=True).medicaid_eligible())
        self.assertTrue(LongTermCare(poor, medicaid=True).medicaid_eligible())
        self.assertEqual(LongTermCare(poor, medicaid=True).patient_pay(1_000.0), 250.0)
        # ZY has no program: nobody is eligible and the person pays the whole cost.
        zy = LongTermCare(_person(model, "Cy", age=75, country="ZY"), medicaid=True)
        self.assertFalse(zy.medicaid_eligible())
        self.assertEqual(zy.patient_pay(1_000.0), 1_000.0)

    def test_the_us_program_reads_its_limits_from_the_us_tree(self):
        model = _model(end_year=2026)
        care = LongTermCare(_person(model, age=75, country="US"), medicaid=True)
        self.assertIs(care.means_tested_program(), US_MEDICAID)
        self.assertIs(medicaid_rules(care), model.config.healthcare.long_term_care.medicaid)
        self.assertIs(care.config, model.config.healthcare.long_term_care)


class TestProperty(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_a_zy_purchase_pays_the_transfer_tax_and_no_mortgage_insurance(self):
        model = _model()
        person = _person(model, country="ZY")
        BankAccount(person, company="ZY Bank", balance=300_000.0, interest_pct=0.0, currency="ZYD")
        mortgage = Mortgage(original_amount=180_000, start_year=2026, term_years=30, rate_pct=5.0)
        home = Home(
            person,
            "ZY House",
            200_000,
            value_growth_pct=0.0,
            mortgage=mortgage,
            expenses=_expenses(model),
            purchase=HomePurchase(down_payment=20_000),
        )
        self.assertIsInstance(home.property_rules, ZYPropertyRules)
        self.assertEqual(home._pmi_for_year(), 0.0)  # 90% loan-to-value: the U.S. would charge PMI
        frame = model.ledger.to_frame()
        taxes = frame[frame.sink == "ZY: land transfer tax"]
        self.assertAlmostEqual(taxes.amount.sum(), 200_000 * ZY_TRANSFER_TAX_PCT / 100, places=6)
        self.assertAlmostEqual(taxes.amount.sum(), 4_000.0, places=6)

    def test_us_rules_and_tax_items_are_todays(self):
        model = LifeModel(start_year=2026, end_year=2027)
        person = Person(Family(model), "Lee", 50, 100, Spending(model, base_annual=0))
        BankAccount(person, company="Bank", balance=300_000.0, interest_pct=0.0)
        mortgage = Mortgage(original_amount=360_000, start_year=2026, term_years=30, rate_pct=5.0)
        home = Home(
            person,
            "House",
            400_000,
            value_growth_pct=0.0,
            mortgage=mortgage,
            expenses=_expenses(model),
            purchase=HomePurchase(down_payment=40_000),
        )
        self.assertIs(home.property_rules, US_PROPERTY_RULES)
        self.assertAlmostEqual(home._pmi_for_year(), 360_000 * model.config.housing.pmi_rate / 100, places=6)
        frame = model.ledger.to_frame()
        self.assertFalse(frame.sink.astype(str).str.contains("transfer tax").any())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(3):
                model.step()
        items = US_TAX_SYSTEM.housing_items(None, person, 2026)
        self.assertEqual(items.deductible_interest, qualified_residence_interest(person))
        self.assertGreater(items.deductible_interest, 0)
        self.assertEqual(items.sale_exclusion, 0.0)
        own = US_TAX_SYSTEM.housing_items(home, person, 2026)
        self.assertEqual(own.deductible_interest, items.deductible_interest)  # one home: all of it
        self.assertEqual(own.sale_exclusion, section_121_exclusion(home, person))
        self.assertEqual(home.section_121_exclusion(), own.sale_exclusion)


class TestDeath(unittest.TestCase):
    def test_a_stub_death_runs_the_hooks_in_order(self):
        log: list = []
        from .stub_countries.zy import register_zy
        from .stub_countries.zz import register_zz

        register_zz(self)
        register_zy(self, system=ZYTaxSystem(log=log), property_rules=ZYPropertyRules(log=log))
        model = _model()
        family = Family(model)
        dad = Person(family, "Dad", 70, 60, Spending(model, base_annual=0), country="ZY", death_age=70)
        dad.mortality_mode = MortalityMode.FIXED_AGE
        mom = Person(family, "Mom", 68, 60, Spending(model, base_annual=0), country="ZY")
        dad.get_married(mom)
        BankAccount(dad, company="Dad Bank", balance=50_000.0, interest_pct=0.0, currency="ZYD")
        BankAccount(mom, company="Mom Bank", balance=5_000.0, interest_pct=0.0, currency="ZYD")
        stocks = BrokerageAccount(
            dad, company="Dad Stocks", lots=[Lot(30_000.0, 10_000.0)], growth_pct=0.0, dividend_yield_pct=0.0
        )
        self.assertEqual(death_tax_systems(dad, 2026, 1), [get_country("ZY").tax_system])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.step()
        self.assertTrue(dad.is_deceased)
        steps = [entry[1] for entry in log if entry[0] == "ZY" and entry[1] != "settle"]
        self.assertEqual(steps, ["on_death", "basis_at_death", "estate_tax", "probate"])
        probate = [entry for entry in log if entry[1] == "probate"]
        self.assertEqual(probate, [("ZY", "probate", 80_000.0)])
        self.assertEqual(stocks.cost_basis, 30_000.0)  # ZY's step-up
        frame = model.ledger.to_frame()
        fees = frame[frame.sink == "ZY: probate court"]
        self.assertAlmostEqual(fees.amount.sum(), 80_000.0 * ZY_PROBATE_PCT / 100, places=6)
        self.assertAlmostEqual(fees.amount.sum(), 1_200.0, places=6)

    def test_probate_with_no_one_to_inherit(self):
        # 50,000 and 30,000 ZYD: 1,200 ZYD, asked for once the death rules and the last return are done.
        log: list = []
        from .stub_countries.zy import register_zy
        from .stub_countries.zz import register_zz

        register_zz(self)
        register_zy(self, system=ZYTaxSystem(log=log), property_rules=ZYPropertyRules(log=log))
        model = _model()
        dad = Person(Family(model), "Dad", 70, 60, Spending(model, base_annual=0), country="ZY", death_age=70)
        dad.mortality_mode = MortalityMode.FIXED_AGE
        BankAccount(dad, company="Dad Bank", balance=50_000.0, interest_pct=0.0, currency="ZYD")
        BrokerageAccount(
            dad, company="Dad Stocks", lots=[Lot(30_000.0, 10_000.0)], growth_pct=0.0, dividend_yield_pct=0.0
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.step()
        steps = [entry[1] for entry in log if entry[0] == "ZY"]
        self.assertEqual((steps[0], steps[-1]), ("on_death", "probate"))
        self.assertNotIn("estate_tax", steps)
        self.assertEqual(log[-1], ("ZY", "probate", 80_000.0))
        frame = model.ledger.to_frame()
        self.assertAlmostEqual(frame[frame.sink == "ZY: probate court"].amount.sum(), 1_200.0, places=6)

    def test_us_estate_tax_is_todays_formula(self):
        model = LifeModel(start_year=2026, end_year=2027)
        person = Person(Family(model), "Rich", 80, 60, Spending(model, base_annual=0))
        heir = Person(Family(model), "Heir", 50, 60, Spending(model, base_annual=0))
        federal = model.config_for_year(2026).tax.federal
        self.assertEqual(federal.estate_tax_exemption, 15_000_000)
        self.assertEqual(model.config_for_year(2027).tax.federal.estate_tax_exemption, 15_480_000)
        base = federal.estate_tax_exemption + 1_000_000.0
        estate = Estate(person, heir, False, (2026, 1), base, base)
        charge = US_TAX_SYSTEM.estate_tax(estate)
        self.assertEqual(charge.amount, (base - federal.estate_tax_exemption) * (federal.estate_tax_rate / 100))
        self.assertEqual((charge.currency, charge.sink, charge.label), ("USD", us_estate.ESTATE_TAX_SINK, "estate tax"))
        self.assertIsNone(US_TAX_SYSTEM.estate_tax(Estate(person, heir, False, (2026, 1), 10.0, 10.0)))
        stocks = BrokerageAccount(person, company="B", balance=100.0)
        self.assertEqual(US_TAX_SYSTEM.basis_at_death(stocks), 1.0)
        self.assertEqual(US_TAX_SYSTEM.basis_at_death(stocks, share=0.5), 0.5)
        self.assertIsNone(US_TAX_SYSTEM.basis_at_death(BankAccount(person, company="K", balance=1.0)))
        self.assertEqual(death_tax_systems(person, 2026, 1), [US_TAX_SYSTEM])


class TestValidator(unittest.TestCase):
    SPEC = """
meta: {name: Hooks, start_year: 2026, end_year: 2027}
people:
  - {id: a, name: Ann, age: 50, retirement_age: 65, residency: [{country: COUNTRY}], mortality: MODE, spending: {amount_annual: 0}}
  - {id: b, name: Ben, age: 50, retirement_age: 65, residency: [{country: COUNTRY}], mortality: MODE, spending: {amount_annual: 0}}
"""

    def _codes(self, country, mode="immortal"):
        from ..spec.io import loads

        spec = loads(self.SPEC.replace("COUNTRY", country).replace("MODE", mode))
        return [f.code for f in validate_spec(spec)]

    def test_each_missing_hook_warns_once_per_country(self):
        register_stub_countries(self, fragments=True)
        codes = self._codes("ZY", "stochastic")
        self.assertEqual(codes.count("no_public_health_model"), 1)
        self.assertEqual(codes.count("no_mortality_table"), 1)
        self.assertNotIn("no_mortality_table", self._codes("ZY"))
        zz = self._codes("ZZ", "stochastic")
        self.assertNotIn("no_public_health_model", zz)
        self.assertNotIn("no_mortality_table", zz)

    def test_us_specs_get_none_of_the_warnings(self):
        hooks = {"no_public_health_model", "no_mortality_table", "no_property_rules"}
        self.assertFalse(hooks & set(self._codes("US", "stochastic")))
