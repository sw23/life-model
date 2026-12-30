# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A home's tax items under each system taxing its owner.

A sale's gain is excluded by each system taxing the seller under its own rule (``TaxSystem.housing_items``'s
``sale_exclusion``, in the system's currency, converted into the home's at the month of the sale): the U.S. applies
§121 in dollars, ZZ excludes nothing, ZY (with ``home_exemption``) its own fixed amount, and neither applies the
other's. A home's property tax enters the U.S. state-and-local-tax deduction in dollars. ZZD converts at 4 a dollar,
ZYD at 8.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.income_rules import ledger_preferential_income
from ..countries.us.person_rules import itemized_deduction_components, salt_paid
from ..countries.us.profile import ElectionTerm, us_profile
from ..housing.home import Home, HomeExpenses, HomePurchase
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries._common import booked_entries
from .stub_countries.zy import ZY_HOME_EXEMPTION, ZYTaxSystem

#: The U.S. §121 exclusion of a single filer, in dollars.
SECTION_121_SINGLE = 250_000.0


def _model() -> LifeModel:
    return LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())


def _expenses(model: LifeModel, property_tax_pct: float = 0.0) -> HomeExpenses:
    return HomeExpenses(
        model=model,
        property_tax_pct=property_tax_pct,
        insurance_pct=0.0,
        maintenance_annual=0,
        maintenance_growth_pct=0.0,
        improvement_annual=0,
        improvement_growth_pct=0.0,
        hoa_annual=0,
        hoa_growth_pct=0.0,
    )


def _owner(model: LifeModel, country: str | None, citizenships: list[str] | None, currency: str) -> Person:
    kwargs = {} if country is None else {"country": country, "citizenships": citizenships}
    person = Person(Family(model), "Abe", 50, 100, Spending(model, base_annual=0), **kwargs)
    BankAccount(person, company="Bank", balance=100_000, interest_pct=0, currency=currency)
    return person


def _home(person: Person, price: float, value: float) -> Home:
    """A home bought before the run for ``price``, worth ``value`` now."""
    home = Home(person, "House", price, value_growth_pct=0.0, mortgage=None, expenses=_expenses(person.model))
    home.home_value = value
    return home


def _sell(person: Person, price: float, value: float) -> Home:
    """A home bought before the run for ``price``, sold now at ``value`` with no selling costs."""
    home = _home(person, price, value)
    home.sell(selling_cost_percent=0.0)
    return home


def _gain_entries(person: Person) -> list:
    return [entry for entry in person.income.entries if entry.source == "home_sale"]


def _taxed_by(person: Person, country: str, currency: str) -> float:
    """The sale's gain a stub system taxes, in its currency."""
    return sum(item.amount for item in booked_entries(person, _gain_entries(person), currency, country=country))


class TestAUSCitizenAbroadSellsAHome(unittest.TestCase):
    def test_in_zz_the_us_applies_section_121_and_zz_taxes_the_whole_gain(self):
        register_stub_countries(self)
        model = _model()
        abe = _owner(model, "ZZ", ["US", "ZZ"], "ZZD")
        # 2,000,000 ZZD of gain is $500,000; the U.S. exclusion is 1,000,000 ZZD of it.
        home = _home(abe, 1_000_000, 3_000_000)
        self.assertEqual(home.sale_exclusions(), {"US": SECTION_121_SINGLE * 4, "ZZ": 0.0})
        # The first taxing system's (the U.S.).
        self.assertEqual(home.section_121_exclusion(), SECTION_121_SINGLE * 4)
        home.sell(selling_cost_percent=0.0)
        (entry,) = _gain_entries(abe)
        self.assertEqual(
            (entry.income_type, entry.currency, entry.gross), (IncomeType.LONG_TERM_CAPITAL_GAIN, "ZZD", 2e6)
        )
        self.assertEqual(entry.attributes["excluded"], {"US": SECTION_121_SINGLE * 4})
        # The U.S. return: the gain less §121, in dollars.
        self.assertAlmostEqual(ledger_preferential_income(abe.income), 500_000 - SECTION_121_SINGLE, places=6)
        # ZZ has no exclusion: it taxes the whole gain.
        self.assertAlmostEqual(_taxed_by(abe, "ZZ", "ZZD"), 2_000_000, places=6)
        # The exclusion is used: another sale has none for two years.
        self.assertEqual(home.section_121_exclusion(), 0.0)

    def test_in_zy_each_system_applies_its_own_exclusion(self):
        register_stub_countries(self, zy=ZYTaxSystem(home_exemption=True))
        model = _model()
        abe = _owner(model, "ZY", ["US", "ZY"], "ZYD")
        # 4,000,000 ZYD of gain is $500,000; the U.S. exclusion is 2,000,000 ZYD of it, ZY's 250,000 ZYD.
        home = _home(abe, 1_000_000, 5_000_000)
        self.assertEqual(home.sale_exclusions(), {"US": SECTION_121_SINGLE * 8, "ZY": ZY_HOME_EXEMPTION})
        home.sell(selling_cost_percent=0.0)
        (entry,) = _gain_entries(abe)
        self.assertEqual(entry.attributes["excluded"], {"US": SECTION_121_SINGLE * 8, "ZY": ZY_HOME_EXEMPTION})
        self.assertAlmostEqual(ledger_preferential_income(abe.income), 500_000 - SECTION_121_SINGLE, places=6)
        self.assertAlmostEqual(_taxed_by(abe, "ZY", "ZYD"), 4_000_000 - ZY_HOME_EXEMPTION, places=6)

    def test_a_gain_one_system_excludes_whole_is_still_taxed_by_the_other(self):
        register_stub_countries(self)
        model = _model()
        abe = _owner(model, "ZZ", ["US", "ZZ"], "ZZD")
        # 400,000 ZZD ($100,000) of gain: all of it under §121, none of it under ZZ's rules.
        _sell(abe, 1_000_000, 1_400_000)
        (entry,) = _gain_entries(abe)
        self.assertEqual(entry.attributes["excluded"], {"US": 400_000})
        self.assertEqual(entry.amount, 0.0)
        self.assertAlmostEqual(ledger_preferential_income(abe.income), 0.0, places=6)
        self.assertAlmostEqual(_taxed_by(abe, "ZZ", "ZZD"), 400_000, places=6)


class TestASystemThatSplitsTheGain(unittest.TestCase):
    """ZY puts half of a couple's gain on each return (``TaxSystem.home_sale_shares``); the U.S. taxes the citizen, who
    cannot file jointly with a non-resident alien, on their half."""

    def couple(self, citizenships: list[str]) -> tuple[Person, Person]:
        register_stub_countries(self, zy=ZYTaxSystem(home_exemption=True, split_home_gains=True))
        model = _model()
        abe, bea = _owner(model, "ZY", citizenships, "ZYD"), _owner(model, "ZY", ["ZY"], "ZYD")
        abe.get_married(bea)
        return abe, bea

    def test_each_owner_has_an_entry(self):
        abe, bea = self.couple(["ZY"])
        # 1,000,000 of gain: 500,000 each, less half of the exemption.
        home = _sell(abe, 1_000_000, 2_000_000)
        for one in (abe, bea):
            (entry,) = _gain_entries(one)
            self.assertEqual((entry.amount, entry.attributes), (500_000 - ZY_HOME_EXEMPTION / 2, None))
            self.assertEqual((entry.currency, entry.source_country), ("ZYD", "ZY"))
        (sold,) = home.model.event_log.of_kind("home_sold")
        self.assertEqual(sold.details["taxable_gain"], 1_000_000 - ZY_HOME_EXEMPTION)

    def test_beside_a_system_that_does_not(self):
        self.check_the_us_half(*self.couple(["US", "ZY"]))

    def test_beside_separate_us_returns(self):
        # Electing them changes nothing: the two cannot file jointly.
        abe, bea = self.couple(["US", "ZY"])
        us_profile(abe).elections.append(ElectionTerm("married_filing_separately", True, None, None))
        self.check_the_us_half(abe, bea)

    def check_the_us_half(self, abe, bea):
        # The U.S. taxes Abe on half of the 8,000,000 ($500,000) less a single person's section 121 (26 CFR 1.121-2(a)(2)), ZY
        # each of them on their half less half of the exemption.
        home = _home(abe, 1_000_000, 9_000_000)
        self.assertEqual(home.sale_exclusions()["US"], SECTION_121_SINGLE * 8)
        home.sell(selling_cost_percent=0.0)
        (sold,) = home.model.event_log.of_kind("home_sold")
        self.assertEqual(sold.details["taxable_gain"], (500_000 - SECTION_121_SINGLE) * 8)
        self.assertAlmostEqual(ledger_preferential_income(abe.income), 500_000 - SECTION_121_SINGLE, places=6)
        for one in (abe, bea):
            self.assertAlmostEqual(_taxed_by(one, "ZY", "ZYD"), 4_000_000 - ZY_HOME_EXEMPTION / 2, places=6)
        (entry,) = _gain_entries(bea)
        self.assertEqual(entry.taxable_for("US"), 0.0)

    def test_a_home_listed_under_the_non_resident(self):
        # The citizen's half is on the U.S. return all the same.
        abe, bea = self.couple(["US", "ZY"])
        _sell(bea, 1_000_000, 9_000_000)
        self.assertAlmostEqual(ledger_preferential_income(abe.income), 500_000 - SECTION_121_SINGLE, places=6)
        (entry,) = _gain_entries(bea)
        self.assertEqual(entry.taxable_for("US"), 0.0)


class TestTheCostsOfBuying(unittest.TestCase):
    def test_a_us_home_costs_its_price(self):
        model = LifeModel(start_year=2026, end_year=2027)
        lee = _owner(model, None, None, "USD")
        purchase = HomePurchase(down_payment=50_000, closing_cost_pct=3)
        home = Home(lee, "House", 50_000, expenses=_expenses(model), purchase=purchase)
        self.assertEqual(home.cost_basis, 50_000)


class TestOneSystem(unittest.TestCase):
    def test_a_us_sale_books_the_gain_less_section_121(self):
        model = LifeModel(start_year=2026, end_year=2027)
        lee = _owner(model, None, None, "USD")
        home = _home(lee, 200_000, 600_000)
        self.assertEqual(home.sale_exclusions(), {"US": SECTION_121_SINGLE})
        home.sell(selling_cost_percent=0.0)
        (entry,) = _gain_entries(lee)
        # One system: the plain entry (no gross, no parts).
        self.assertEqual((entry.amount, entry.gross, entry.attributes), (400_000 - SECTION_121_SINGLE, 0.0, None))

    def test_a_us_gain_under_section_121_books_nothing(self):
        model = LifeModel(start_year=2026, end_year=2027)
        lee = _owner(model, None, None, "USD")
        _sell(lee, 200_000, 400_000)
        self.assertEqual(_gain_entries(lee), [])

    def test_a_zy_resident_gets_zy_s_exemption_only(self):
        register_stub_countries(self, zy=ZYTaxSystem(home_exemption=True))
        model = _model()
        pat = _owner(model, "ZY", ["ZY"], "ZYD")
        home = _sell(pat, 1_000_000, 2_000_000)
        self.assertEqual(home.sale_exclusions(), {"ZY": ZY_HOME_EXEMPTION})
        (entry,) = _gain_entries(pat)
        self.assertEqual((entry.amount, entry.gross), (1_000_000 - ZY_HOME_EXEMPTION, 0.0))


class TestPropertyTaxInTheUSDeduction(unittest.TestCase):
    def test_a_zzd_home_s_property_tax_is_deducted_in_dollars(self):
        register_stub_countries(self)
        model = _model()
        abe = _owner(model, "ZZ", ["US", "ZZ"], "ZZD")
        home = Home(
            abe,
            "House",
            1_000_000,
            value_growth_pct=0.0,
            mortgage=None,
            expenses=_expenses(model, property_tax_pct=1.0),
        )
        self.assertEqual((home.currency, home.property_tax_for_year), ("ZZD", 10_000))
        self.assertAlmostEqual(salt_paid(abe), 2_500, places=6)
        self.assertAlmostEqual(salt_paid(abe, 1_000), 3_500, places=6)
        self.assertAlmostEqual(itemized_deduction_components(abe)["salt"], 2_500, places=6)

    def test_a_dollar_home_s_property_tax_is_unchanged(self):
        model = LifeModel(start_year=2026, end_year=2027)
        lee = _owner(model, None, None, "USD")
        home = Home(
            lee, "House", 400_000, value_growth_pct=0.0, mortgage=None, expenses=_expenses(model, property_tax_pct=1.0)
        )
        self.assertEqual(salt_paid(lee), home.property_tax_for_year)


if __name__ == "__main__":
    unittest.main()
