# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Alias tables: a pack's legacy spellings on the neutral classes, installed from its ``Country.aliases``.

The U.S. pack's table gives ``Person`` the names of its record (``filing_status``, ``agi_history``, ...),
``PaymentUnit`` its return's lines and methods (``agi()``, ``state``, ...) and ``IncomeLedger`` its groupings
(``ordinary_taxable``, ``fica_wages``, ...). The stub ZY declares one alias, so the mechanism is not the U.S.'s own.
A person nothing U.S. asks about holds no U.S. record.
"""

import dataclasses
import unittest
import warnings

from ..countries import get_country, register_country, unregister_country
from ..countries.us import income_rules
from ..countries.us.aliases import FILING_UNIT_METHODS, FILING_UNIT_PROPERTIES, PROFILE_NAMES, US_ALIASES
from ..countries.us.profile import USProfile, us_profile, us_record
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.country_profile import Alias, AliasTable, CountryProfile, installed_alias
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax import income
from ..tax.federal import FilingStatus
from ..tax.income import IncomeLedger, IncomeType
from .stub_countries import register_stub_countries, zy_country, zz_country
from .stub_currency_household import stub_config


def _person(model: LifeModel, name: str = "Alex", family: Family | None = None, **kwargs) -> Person:
    return Person(family or Family(model), name, 40, 65, Spending(model, base_annual=30000), **kwargs)


class TestTheUSTable(unittest.TestCase):
    def test_the_us_pack_declares_its_table(self):
        self.assertIs(get_country("US").aliases, US_ALIASES)
        self.assertEqual(set(US_ALIASES.class_names), {"Person", "PaymentUnit", "IncomeLedger"})

    def test_every_us_name_is_installed_as_the_us_pack_s(self):
        for cls in (Person, PaymentUnit, IncomeLedger):
            for name in US_ALIASES.for_class(cls.__name__):
                with self.subTest(cls=cls.__name__, name=name):
                    owner = installed_alias(cls, name)
                    self.assertIsNotNone(owner)
                    self.assertEqual(owner[0], "US")
        self.assertEqual(set(PROFILE_NAMES), set(US_ALIASES.for_class("Person")))
        self.assertEqual(
            set(US_ALIASES.for_class("PaymentUnit")), {"state", *FILING_UNIT_PROPERTIES, *FILING_UNIT_METHODS}
        )

    def test_a_function_alias_is_the_function_itself(self):
        """A method alias costs what the method did: it is the pack's function, bound like any method."""
        self.assertIs(IncomeLedger.set_taxable_social_security, income_rules.set_taxable_social_security)
        self.assertIs(IncomeLedger.usd_entries, IncomeLedger.legacy_entries)
        self.assertIs(IncomeLedger.ordinary_taxable.fget, income_rules.ledger_ordinary_taxable)

    def test_the_unit_methods_read_the_us_filing_unit(self):
        model = LifeModel(start_year=2026, end_year=2026)
        person = _person(model, state="TX")
        person.income.add(IncomeType.ORDINARY, 50_000.0)
        unit = PaymentUnit([person])
        filing_unit = unit.coordinator.filing_unit("US").state
        self.assertEqual(unit.agi(), filing_unit.agi())
        self.assertEqual(unit.agi(), 50_000.0)
        self.assertEqual(unit.filing_status, filing_unit.filing_status)
        self.assertEqual(unit.taxable_income, filing_unit.taxable_income)
        self.assertEqual(unit.state, "TX")
        self.assertEqual(unit.get_income_taxes_due().federal, filing_unit.get_income_taxes_due().federal)

    def test_the_ledger_groupings_read_the_us_rules(self):
        ledger = IncomeLedger()
        ledger.add_wages(40_000.0, 45_000.0)
        ledger.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 3_000.0)
        ledger.add(IncomeType.TAX_EXEMPT_INTEREST, 200.0)
        ledger.add_deduction(1_000.0, source="ira_deduction")
        self.assertEqual(ledger.ordinary_taxable, 39_000.0)
        self.assertEqual(ledger.preferential_income, 3_000.0)
        self.assertEqual(ledger.fica_wages, 45_000.0)
        self.assertEqual(ledger.wages, 40_000.0)
        self.assertEqual(ledger.tax_exempt_interest, 200.0)
        self.assertEqual(ledger.usd_entries(), ledger.entries)

    def test_the_legacy_import_names_still_work(self):
        self.assertIs(income.PREFERENTIAL_TYPES, income_rules.PREFERENTIAL_TYPES)
        self.assertIs(income.NET_INVESTMENT_TYPES, income_rules.NET_INVESTMENT_TYPES)
        self.assertIs(income.NON_TAXABLE_TYPES, income_rules.NON_TAXABLE_TYPES)
        self.assertEqual(income.US_TAX_CURRENCY, "USD")
        self.assertIs(income.entry_in_usd, income_rules.entry_in_usd)
        from ..tax.income import PREFERENTIAL_TYPES

        self.assertIs(PREFERENTIAL_TYPES, income_rules.PREFERENTIAL_TYPES)
        with self.assertRaises(AttributeError):
            income.NOT_A_NAME  # noqa: B018

    def test_the_ledger_s_legacy_currency_is_the_legacy_systems(self):
        self.assertEqual(IncomeLedger().legacy_currency, "USD")


class TestTheMechanism(unittest.TestCase):
    def test_an_alias_is_checked(self):
        with self.assertRaises(ValueError):
            Alias("other", "x")
        with self.assertRaises(TypeError):
            Alias.profile("not a name")
        with self.assertRaises(TypeError):
            Alias.function("not callable")
        with self.assertRaises(ValueError):
            Alias.filing_unit("agi", method=True).__class__("profile", "x", method=True)
        with self.assertRaises(ValueError):
            Alias("profile", "x", setter=lambda obj, value: None)
        with self.assertRaises(TypeError):
            AliasTable({"Person": {"x": "filing_status"}})
        with self.assertRaises(ValueError):
            AliasTable({"Person": {"not a name": Alias.profile("x")}})

    def test_a_name_another_country_installed_refuses_the_registration(self):
        clash = dataclasses.replace(zz_country(), aliases=AliasTable({"Person": {"filing_status": Alias.profile("x")}}))
        with self.assertRaisesRegex(ValueError, r"Person\.filing_status is already US's alias"):
            register_country(clash, test_only=True)
        self.assertNotIn("ZZ", [c.code for c in _known()])

    def test_a_name_the_class_has_refuses_the_registration(self):
        clash = dataclasses.replace(zz_country(), aliases=AliasTable({"Person": {"age": Alias.profile("x")}}))
        with self.assertRaisesRegex(ValueError, r"Person\.age is already a Person attribute"):
            register_country(clash, test_only=True)
        self.assertNotIn("ZZ", [c.code for c in _known()])

    def test_a_country_registering_again_reinstalls_its_own(self):
        register_country(zy_country(), test_only=True)
        unregister_country("ZY")
        register_country(zy_country(), test_only=True)
        self.addCleanup(unregister_country, "ZY")
        self.assertEqual(installed_alias(Person, "zy_withheld")[0], "ZY")
        self.assertIsInstance(Person.zy_withheld, property)


class TestAStubAlias(unittest.TestCase):
    """ZY's table aliases ``person.zy_withheld`` to its record's ``withheld``."""

    def setUp(self):
        register_stub_countries(self)

    def test_the_stub_alias_reads_and_writes_the_zy_record(self):
        model = LifeModel(start_year=2026, end_year=2026, config=stub_config())
        person = _person(model, country="ZY")
        record = person.profile("ZY")
        self.assertIs(person.zy_withheld, record.withheld)
        person.zy_withheld = {2026: 15.0}
        self.assertEqual(record.withheld, {2026: 15.0})
        self.assertEqual(installed_alias(Person, "zy_withheld"), ("ZY", Alias.profile("withheld")))


class TestRecordsOnlyWhenAsked(unittest.TestCase):
    """A person the U.S. never connected to holds a U.S. record only once U.S. code asks for one."""

    def setUp(self):
        register_stub_countries(self)
        self.model = LifeModel(start_year=2026, end_year=2027, config=stub_config())

    def _holds_us(self, person: Person) -> bool:
        return us_record(person) is not None

    def test_a_zz_resident_holds_no_us_record(self):
        person = _person(self.model, country="ZZ")
        self.assertFalse(self._holds_us(person))
        self.assertEqual(list(person.profiles), ["ZZ"])

    def test_reading_a_value_gives_a_new_record_s_value_and_keeps_nothing(self):
        person = _person(self.model, country="ZZ")
        self.assertEqual(person.taxes_owed, 0.0)
        self.assertEqual(person.filing_status, FilingStatus.SINGLE)
        self.assertIsNone(person.estimated_payments)
        self.assertFalse(self._holds_us(person))

    def test_reading_a_container_or_writing_makes_the_record(self):
        person = _person(self.model, country="ZZ")
        person.agi_history[2025] = 1.0
        self.assertTrue(self._holds_us(person))
        self.assertEqual(us_record(person).agi_history, {2025: 1.0})
        other = _person(self.model, "Sam", country="ZZ")
        other.capital_loss_carryforward = 1500.0
        self.assertEqual(us_record(other).capital_loss_carryforward, 1500.0)
        self.assertNotIn("US", other.profiles)

    def test_us_profile_makes_the_record_and_a_connection_adopts_it(self):
        person = _person(self.model, country="ZZ")
        record = us_profile(person)
        self.assertIsInstance(record, USProfile)
        self.assertIs(us_record(person), record)
        self.model.step()
        person.move_to(Jurisdiction("US", "TX"))
        self.assertIs(person.profile("US"), record)

    def test_a_zz_marriage_and_widowhood_make_no_us_record(self):
        alex = _person(self.model, country="ZZ")
        sam = _person(self.model, "Sam", family=alex.family, country="ZZ")
        alex.get_married(sam)
        self.assertFalse(self._holds_us(alex) or self._holds_us(sam))
        sam._widowed_year = 2025
        sam.on_year_start()
        self.assertFalse(self._holds_us(sam))

    def test_a_record_made_after_a_marriage_starts_married_filing_jointly(self):
        alex = _person(self.model, country="ZZ")
        sam = _person(self.model, "Sam", family=alex.family, country="ZZ")
        alex.get_married(sam)
        self.assertEqual(us_profile(alex).filing_status, FilingStatus.MARRIED_FILING_JOINTLY)

    def test_a_us_record_follows_the_marriage_and_the_widowhood(self):
        model = LifeModel(start_year=2026, end_year=2027)
        alex = _person(model, state="TX")
        sam = _person(model, "Sam", family=alex.family, state="TX")
        alex.get_married(sam)
        self.assertEqual((alex.filing_status, sam.filing_status), (FilingStatus.MARRIED_FILING_JOINTLY,) * 2)
        sam._widowed_year = model.year - 1
        sam.on_year_start()
        self.assertEqual(sam.filing_status, FilingStatus.SINGLE)

    def test_a_plain_profile_ignores_the_life_events(self):
        profile = CountryProfile(None, "ZZ")
        profile.on_marriage(None)
        profile.on_widowhood_over()
        self.assertEqual(profile.elections, {})


class TestALedgerWithoutALegacySystem(unittest.TestCase):
    def test_every_entry_in_a_currency_is_stamped_and_totals_are_the_entries_own(self):
        from unittest import mock

        with mock.patch("life_model.tax_returns.legacy_return_system", return_value=None):
            ledger = IncomeLedger(lambda: 3, year_clock=lambda: 2026)
        self.assertIsNone(ledger.legacy_currency)
        ledger.add(IncomeType.ORDINARY, 100.0, currency="USD")
        self.assertEqual(ledger.entries[0].year, 2026)
        self.assertEqual(ledger.totals_by_type()[IncomeType.ORDINARY], 100.0)


def _known():
    from ..countries import known_countries

    return known_countries()


if __name__ == "__main__":
    with warnings.catch_warnings():
        unittest.main()
