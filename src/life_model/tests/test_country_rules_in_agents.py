# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The country rules the neutral agents ask for: a qualifying relative's income limit
(``TaxSystem.dependent_income_limit``), the gift exclusion (``TaxSystem.gift_exclusion``), the month a mortgage is
grandfathered by (``TaxSystem.mortgage_grandfather_month``) and the loan-to-value percents that end mortgage insurance
(``PropertyRules.mortgage_insurance_ltv``).

Each is asked of the relevant country: the supporter's, the grantor's and the borrower's residence country, the home's
country. The U.S. answers are its tables' (the same arithmetic as the agents had); ZZ and ZY answer their own fixed
values; the defaults are no rule.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.person_rules import qualified_residence_interest
from ..countries.us.profile import us_record
from ..countries.us.property import US_PROPERTY_RULES
from ..countries.us.tax.household import qualifies_for_head_of_household
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..debt.terms import parse_origination
from ..dependents.dependent import Dependent
from ..estate.trust import Trust, TrustType
from ..housing.home import Home, HomeExpenses, Mortgage
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..property_rules import PropertyRulesDefaults
from ..tax_system import TaxSystemDefaults
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZY_GRANDFATHER_MONTH, ZY_MORTGAGE_INSURANCE_LTV
from .stub_countries.zz import ZZ_DEPENDENT_INCOME_LIMIT, ZZ_GIFT_EXCLUSION


def _stub_model() -> LifeModel:
    return LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())


def _person(model: LifeModel, name: str = "Ann", country: str | None = None, **kwargs) -> Person:
    if country is not None:
        kwargs["country"] = country
    return Person(Family(model), name, 50, 100, Spending(model, base_annual=0), **kwargs)


def _expenses(model: LifeModel) -> HomeExpenses:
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


class TestTheDefaults(unittest.TestCase):
    def test_no_rule(self):
        system = TaxSystemDefaults()
        self.assertIsNone(system.dependent_income_limit(None, 2026))
        self.assertIsNone(system.gift_exclusion(None, 2026))
        self.assertIsNone(system.mortgage_grandfather_month(None))
        self.assertIsNone(PropertyRulesDefaults().mortgage_insurance_ltv(None))


class TestTheUSRules(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2027)
        self.person = _person(self.model)

    def test_the_answers_are_the_us_tables(self):
        params = self.model.tax_params_for_year(2040)
        dependent = Dependent(self.person, "Pat")
        self.assertEqual(US_TAX_SYSTEM.dependent_income_limit(dependent, 2040), params.qualifying_relative_income_limit)
        self.assertEqual(US_TAX_SYSTEM.gift_exclusion(self.person, 2040), params.gift_exclusion)
        mortgage = Mortgage(original_amount=100_000, term_years=30, rate_pct=5.0)
        mortgage.model = self.model
        self.assertEqual(
            US_TAX_SYSTEM.mortgage_grandfather_month(mortgage),
            parse_origination(self.model.config.tax.federal.mortgage_interest_grandfather_date),
        )
        housing = self.model.config.housing
        self.assertEqual(
            US_PROPERTY_RULES.mortgage_insurance_ltv(mortgage),
            (housing.pmi_ltv_threshold, housing.pmi_termination_ltv),
        )

    def test_a_dependent_qualifies_by_the_us_limit(self):
        limit = self.model.tax_params_for_year(2026).qualifying_relative_income_limit
        under = Dependent(self.person, "Pat", gross_income_annual=limit - 1)
        over = Dependent(self.person, "Lou", relationship="sibling", gross_income_annual=limit, lives_with=True)
        self.assertTrue(under.qualifies(2026))
        self.assertTrue(under.qualifies(2026, "US"))
        self.assertFalse(over.qualifies(2026))
        self.assertTrue(under.qualifies_for_head_of_household)
        self.assertFalse(over.qualifies_for_head_of_household)
        self.assertEqual(under.qualifies_for_head_of_household, qualifies_for_head_of_household(under))

    def test_a_gift_above_the_us_exclusion_uses_the_exemption(self):
        BankAccount(self.person, company="Bank", balance=100_000, interest_pct=0)
        trust = Trust(self.person, TrustType.IRREVOCABLE, [])
        exclusion = self.model.tax_params_for_year(2026).gift_exclusion
        trust.fund(exclusion + 1_000)
        self.assertAlmostEqual(self.person.estate_exemption_used, 1_000)

    def test_an_old_us_mortgage_is_grandfathered(self):
        BankAccount(self.person, company="Bank", balance=100_000, interest_pct=0)
        mortgage = Mortgage(
            original_amount=300_000, term_years=30, rate_pct=4.0, origination="2015-03", start_year=2015
        )
        Home(self.person, "House", 400_000, 0.0, 100_000, mortgage, _expenses(self.model))
        self.assertGreater(mortgage.grandfathered_cap, 0)
        self.assertEqual(mortgage.grandfathered_cap, mortgage.principal)


class TestAUSCitizenAbroad(unittest.TestCase):
    """A U.S. citizen living in ZZ gets the U.S. treatment a U.S. resident gets: a gift above the U.S. exclusion uses
    the U.S. exemption, and a mortgage originated before 2017-12-16 keeps the $1,000,000 limit on the U.S. return."""

    def setUp(self):
        register_stub_countries(self)
        self.model = _stub_model()
        self.resident = _person(self.model, "Res")
        self.abroad = _person(self.model, "Abe", country="ZZ", citizenships=["US", "ZZ"])

    def test_a_gift_uses_the_us_exemption_wherever_the_citizen_lives(self):
        exclusion = self.model.tax_params_for_year(2026).gift_exclusion
        for person, currency in ((self.resident, "USD"), (self.abroad, "ZZD")):
            BankAccount(person, company="Bank", balance=exclusion + 50_000, interest_pct=0, currency=currency)
            Trust(person, TrustType.IRREVOCABLE, []).fund(exclusion + 1_000)
            self.assertAlmostEqual(us_record(person).estate_exemption_used, 1_000)
            self.assertAlmostEqual(person.estate_exemption_used, 1_000)
        # ZZ taxes only the citizen living there, on its own exclusion and record.
        self.assertAlmostEqual(self.abroad.profile("ZZ").gift_exemption_used, exclusion + 1_000 - ZZ_GIFT_EXCLUSION)
        self.assertNotIn("ZZ", self.resident.profiles)

    def _mortgage(self, person, origination, currency):
        BankAccount(person, company="Bank", balance=200_000, interest_pct=0, currency=currency)
        year = int(origination[:4])
        mortgage = Mortgage(
            original_amount=900_000, term_years=30, rate_pct=5.0, origination=origination, start_year=year
        )
        Home(person, "House", 1_200_000, 0.0, 100_000, mortgage, _expenses(self.model))
        return mortgage

    def test_an_old_mortgage_keeps_the_us_limit_wherever_the_citizen_lives(self):
        for person, currency in ((self.resident, "USD"), (self.abroad, "ZZD")):
            mortgage = self._mortgage(person, "2017-12", currency)
            self.assertEqual(mortgage.grandfathered_cap, mortgage.principal)
            self.assertEqual(mortgage.grandfathered_caps["US"], mortgage.principal)
            # Grandfathered under $1,000,000: the U.S. return deducts all of the interest.
            self.assertAlmostEqual(qualified_residence_interest(person), mortgage.interest_paid_this_year, places=6)

    def test_a_later_mortgage_is_held_to_the_current_us_limit(self):
        mortgage = self._mortgage(self.abroad, "2018-01", "ZZD")
        self.assertEqual(mortgage.grandfathered_cap, 0.0)
        limit = self.model.config.tax.federal.mortgage_interest_debt_limit
        acquisition, _ = mortgage.acquisition_split("US")
        self.assertAlmostEqual(
            qualified_residence_interest(self.abroad), mortgage.interest_paid_this_year * limit / acquisition, places=6
        )


class TestUninvolvedCountries(unittest.TestCase):
    """A registered country the model does not involve is asked nothing: a U.S. household runs with the stub packs
    registered, although ZZ keeps its own basis record and ZY taxes its citizens abroad."""

    def test_a_us_household_runs_with_the_stubs_registered(self):
        from pathlib import Path

        from ..api import build, load_spec
        from ..tax_coordinator import involved_tax_systems

        register_stub_countries(self)
        example = Path(__file__).resolve().parents[1] / "spec" / "examples" / "retiree_couple.yaml"
        model = build(load_spec(example), seed=7)
        frame = model.run().model_frame
        # The couple sells brokerage shares, which ZZ (keeping its own basis) would otherwise be told of.
        self.assertGreater(frame["Brokerage Balance"].iloc[0], frame["Brokerage Balance"].min())
        self.assertEqual([system.country for system in involved_tax_systems(model)], ["US"])


class TestTheStubRules(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.model = _stub_model()

    def test_a_zz_dependent_qualifies_by_zz_s_limit(self):
        supporter = _person(self.model, country="ZZ")
        under = Dependent(supporter, "Pat", gross_income_annual=ZZ_DEPENDENT_INCOME_LIMIT - 1)
        over = Dependent(supporter, "Lou", gross_income_annual=ZZ_DEPENDENT_INCOME_LIMIT)
        self.assertTrue(under.qualifies(2026))
        self.assertFalse(over.qualifies(2026))
        # ZY has no income test.
        self.assertTrue(over.qualifies(2026, "ZY"))

    def test_a_zz_gift_above_zz_s_exclusion_uses_zz_s_record(self):
        grantor = _person(self.model, country="ZZ")
        BankAccount(grantor, company="ZZ Bank", balance=50_000, interest_pct=0, currency="ZZD")
        trust = Trust(grantor, TrustType.IRREVOCABLE, [])
        trust.fund(ZZ_GIFT_EXCLUSION - 2_000)
        self.assertEqual(grantor.profile("ZZ").gift_exemption_used, 0)
        trust.fund(5_000)
        self.assertAlmostEqual(grantor.profile("ZZ").gift_exemption_used, 3_000)
        # The U.S. does not tax a ZZ citizen living in ZZ: no U.S. record is made.
        self.assertIsNone(us_record(grantor))
        self.assertEqual(grantor.estate_exemption_used, 0.0)

    def test_a_zy_gift_uses_nothing(self):
        grantor = _person(self.model, country="ZY")
        BankAccount(grantor, company="ZY Bank", balance=50_000, interest_pct=0, currency="ZYD")
        Trust(grantor, TrustType.IRREVOCABLE, []).fund(40_000)
        self.assertEqual(grantor.estate_exemption_used, 0)
        self.assertIsNone(us_record(grantor))

    def _home(self, person, mortgage, currency):
        BankAccount(person, company="Bank", balance=300_000, interest_pct=0, currency=currency)
        return Home(person, "House", 200_000, 0.0, 20_000, mortgage, _expenses(self.model))

    def test_each_registered_system_grandfathers_by_its_own_month(self):
        year, month = ZY_GRANDFATHER_MONTH
        person = _person(self.model, country="ZY")
        old = Mortgage(
            original_amount=180_000, term_years=30, rate_pct=5.0, origination=f"{year}-{month:02d}", start_year=year
        )
        self._home(person, old, "ZYD")
        # ZY's month (2010-06) and the U.S.'s (2017-12) both grandfather it; ZZ has no such rule.
        self.assertEqual(old.grandfathered_caps, {"US": old.principal, "ZY": old.principal})
        later = Mortgage(
            original_amount=180_000, term_years=30, rate_pct=5.0, origination=f"{year}-{month + 1:02d}", start_year=year
        )
        self._home(_person(self.model, "Bo", country="ZY"), later, "ZYD")
        self.assertEqual(later.grandfathered_caps, {"US": later.principal})
        recent = Mortgage(original_amount=180_000, term_years=30, rate_pct=5.0, origination="2019-01", start_year=2019)
        self._home(_person(self.model, "Cy", country="ZZ"), recent, "ZZD")
        self.assertEqual(recent.grandfathered_caps, {})
        self.assertEqual(recent.acquisition_split("US")[1], 0.0)

    def test_a_refinance_keeps_each_cap_up_to_the_refinanced_balance(self):
        mortgage = Mortgage(
            original_amount=180_000, term_years=30, rate_pct=5.0, origination="2009-01", start_year=2009
        )
        self._home(_person(self.model, country="ZY"), mortgage, "ZYD")
        mortgage._on_refinance(100_000.0, 150_000.0)
        self.assertEqual(mortgage.grandfathered_caps, {"US": 100_000.0, "ZY": 100_000.0})

    def test_mortgage_insurance_ends_at_the_home_country_s_loan_to_value(self):
        cancel, _ = ZY_MORTGAGE_INSURANCE_LTV
        zy_mortgage = Mortgage(original_amount=180_000, term_years=30, rate_pct=5.0)
        zy_home = self._home(_person(self.model, country="ZY"), zy_mortgage, "ZYD")
        self.assertTrue(zy_home.pmi_active())
        zy_mortgage.principal = zy_home.original_value * (cancel + 1) / 100
        self.assertTrue(zy_home.pmi_active())
        zy_mortgage.principal = zy_home.original_value * cancel / 100
        self.assertFalse(zy_home.pmi_active())
        # ZZ has no property rules: the insurance runs while the loan does.
        zz_mortgage = Mortgage(original_amount=180_000, term_years=30, rate_pct=5.0)
        zz_home = self._home(_person(self.model, "Bo", country="ZZ"), zz_mortgage, "ZZD")
        zz_mortgage.principal = 1.0
        self.assertTrue(zz_home.pmi_active())
        zz_mortgage.principal = 0.0
        self.assertFalse(zz_home.pmi_active())


if __name__ == "__main__":
    unittest.main()
