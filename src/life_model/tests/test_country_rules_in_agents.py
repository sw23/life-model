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

    def test_a_zz_gift_above_zz_s_exclusion_uses_the_exemption(self):
        grantor = _person(self.model, country="ZZ")
        BankAccount(grantor, company="ZZ Bank", balance=50_000, interest_pct=0, currency="ZZD")
        trust = Trust(grantor, TrustType.IRREVOCABLE, [])
        trust.fund(ZZ_GIFT_EXCLUSION - 2_000)
        self.assertEqual(grantor.estate_exemption_used, 0)
        trust.fund(5_000)
        self.assertAlmostEqual(grantor.estate_exemption_used, 3_000)

    def test_a_zy_gift_uses_nothing(self):
        grantor = _person(self.model, country="ZY")
        BankAccount(grantor, company="ZY Bank", balance=50_000, interest_pct=0, currency="ZYD")
        Trust(grantor, TrustType.IRREVOCABLE, []).fund(40_000)
        self.assertEqual(grantor.estate_exemption_used, 0)

    def _home(self, person, mortgage, currency):
        BankAccount(person, company="Bank", balance=300_000, interest_pct=0, currency=currency)
        return Home(person, "House", 200_000, 0.0, 20_000, mortgage, _expenses(self.model))

    def test_a_zy_mortgage_is_grandfathered_by_zy_s_month(self):
        year, month = ZY_GRANDFATHER_MONTH
        person = _person(self.model, country="ZY")
        old = Mortgage(
            original_amount=180_000, term_years=30, rate_pct=5.0, origination=f"{year}-{month:02d}", start_year=year
        )
        self._home(person, old, "ZYD")
        self.assertEqual(old.grandfathered_cap, old.principal)
        later = Mortgage(
            original_amount=180_000, term_years=30, rate_pct=5.0, origination=f"{year}-{month + 1:02d}", start_year=year
        )
        self._home(_person(self.model, "Bo", country="ZY"), later, "ZYD")
        self.assertEqual(later.grandfathered_cap, 0.0)

    def test_a_zz_mortgage_is_never_grandfathered(self):
        mortgage = Mortgage(
            original_amount=180_000, term_years=30, rate_pct=5.0, origination="2001-01", start_year=2001
        )
        self._home(_person(self.model, country="ZZ"), mortgage, "ZZD")
        self.assertEqual(mortgage.grandfathered_cap, 0.0)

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
