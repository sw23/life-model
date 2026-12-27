# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Alias tables: a pack's legacy spellings on the neutral classes, installed from its ``Country.aliases``.

The U.S. pack's table gives ``Person`` the names of its record (``filing_status``, ``agi_history``, ...) and its
return helpers and waterfall draws (``itemized_deductions()``, ``withdraw_from_pretax_401ks()``, ...), ``Family`` its
filing status and deductions, ``PaymentUnit`` its return's lines and methods (``agi()``, ``state``, ...) and
``IncomeLedger`` its groupings (``ordinary_taxable``, ``fica_wages``, ...). The stub ZY declares one alias, so the
mechanism is not the U.S.'s own. A person nothing U.S. asks about holds no U.S. record.

The U.S. rules moved off the person reach the person's country through slots any pack can fill: the retirement-age
event's age (``Country.retirement_event_age``), the medical reimbursement before the waterfall
(``HealthSystem.reimburse_medical``) and the successor rule for deferred accounts (``TaxSystem.inherit_deferred``).
"""

import dataclasses
import unittest
import warnings

from ..config.financial_config import FinancialConfig
from ..countries import get_country, register_country, unregister_country
from ..countries.us import income_rules, person_rules, tree
from ..countries.us.aliases import (
    FILING_UNIT_METHODS,
    FILING_UNIT_PROPERTIES,
    PERSON_METHODS,
    PERSON_PROPERTIES,
    PROFILE_NAMES,
    US_ALIASES,
)
from ..countries.us.profile import USProfile, us_profile, us_record
from ..dependents.dependent import Dependent
from ..healthcare.long_term_care import LongTermCare
from ..housing.home import Mortgage
from ..invariants import YearContext
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.country_profile import Alias, AliasTable, CountryProfile, installed_alias
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax import income
from ..tax.federal import FilingStatus
from ..tax.income import IncomeLedger, IncomeType
from .stub_countries import register_stub_countries, stub_fx_config, zy_country, zz_country
from .stub_currency_household import stub_config


def _person(model: LifeModel, name: str = "Alex", family: Family | None = None, **kwargs) -> Person:
    return Person(family or Family(model), name, 40, 65, Spending(model, base_annual=30000), **kwargs)


class TestTheUSTable(unittest.TestCase):
    def test_the_us_pack_declares_its_table(self):
        self.assertIs(get_country("US").aliases, US_ALIASES)
        self.assertEqual(
            set(US_ALIASES.class_names),
            {
                "Person",
                "Family",
                "PaymentUnit",
                "IncomeLedger",
                "LongTermCare",
                "LifeModel",
                "YearContext",
                "FinancialConfig",
                "Dependent",
                "Mortgage",
            },
        )

    def test_every_us_name_is_installed_as_the_us_pack_s(self):
        for cls in (
            Person,
            Family,
            PaymentUnit,
            IncomeLedger,
            LongTermCare,
            LifeModel,
            YearContext,
            FinancialConfig,
            Dependent,
            Mortgage,
        ):
            for name in US_ALIASES.for_class(cls.__name__):
                with self.subTest(cls=cls.__name__, name=name):
                    owner = installed_alias(cls, name)
                    self.assertIsNotNone(owner)
                    self.assertEqual(owner[0], "US")
        functions = {function.__name__ for function in (*PERSON_PROPERTIES, *PERSON_METHODS)}
        services = {"tax_service", "payment_service", "pay_bills", "social_security"}
        self.assertEqual(set(US_ALIASES.for_class("Person")), set(PROFILE_NAMES) | functions | services)
        self.assertEqual(
            set(US_ALIASES.for_class("PaymentUnit")),
            {
                "state",
                *FILING_UNIT_PROPERTIES,
                *FILING_UNIT_METHODS,
                "withdraw_from_pretax_401ks",
                "withdraw_from_pretax_accounts",
            },
        )
        self.assertEqual(
            set(US_ALIASES.for_class("LifeModel")), {"config", "config_for_year", "year_config", "tax_params_for_year"}
        )
        self.assertEqual(set(US_ALIASES.for_class("YearContext")), {"config"})
        self.assertEqual(set(US_ALIASES.for_class("FinancialConfig")), {"tax_year"})
        self.assertEqual(set(US_ALIASES.for_class("Dependent")), {"qualifies_for_head_of_household"})
        self.assertEqual(set(US_ALIASES.for_class("Mortgage")), {"grandfathered_cap"})
        self.assertEqual(
            set(US_ALIASES.for_class("Family")),
            {
                "filing_status",
                "combined_taxable_income",
                "federal_deductions",
                "total_itemized_deductions",
                "withdraw_from_pretax_401ks",
            },
        )

    def test_a_function_alias_is_the_function_itself(self):
        """A method alias costs what the method did: it is the pack's function, bound like any method."""
        self.assertIs(IncomeLedger.set_taxable_social_security, income_rules.set_taxable_social_security)
        self.assertIs(IncomeLedger.usd_entries, IncomeLedger.legacy_entries)
        self.assertIs(IncomeLedger.ordinary_taxable.fget, income_rules.ledger_ordinary_taxable)
        self.assertIs(Person.itemized_deductions, person_rules.itemized_deductions)
        self.assertIs(Person.withdraw_from_pretax_401ks, person_rules.withdraw_from_pretax_401ks)
        self.assertIs(Person.pretax_account_balance.fget, person_rules.pretax_account_balance)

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


class TestTheConfigAccessors(unittest.TestCase):
    """The U.S. tree's legacy accessors are U.S. alias entries over the model's ``financial_config`` and its
    ``year_config_for``."""

    def test_they_are_the_pack_s_functions(self):
        self.assertIs(LifeModel.config_for_year, tree.config_for_year)
        self.assertIs(LifeModel.tax_params_for_year, tree.tax_params_for_year)
        self.assertIs(LifeModel.config.fget, tree.model_config)
        self.assertIs(LifeModel.year_config.fget, tree.year_config)
        self.assertIs(YearContext.config.fget, tree.context_config)
        self.assertIs(FinancialConfig.tax_year, tree.config_tax_year)

    def test_model_config_is_the_model_s_financial_config(self):
        model = LifeModel(start_year=2026, end_year=2027)
        self.assertIs(model.config, model.financial_config)
        replacement = FinancialConfig()
        model.config = replacement
        self.assertIs(model.financial_config, replacement)
        self.assertIs(model.config_set.us, replacement)

    def test_the_year_configs_are_the_model_s_us_year_configs(self):
        model = LifeModel(start_year=2026, end_year=2027)
        self.assertIs(model.config_for_year(2040), model.year_config_for("US", 2040))
        self.assertIs(model.year_config, model.year_config_for("US", 2026))
        factor = model.inflation_factor_for("US", 2040)
        self.assertEqual(model.tax_params_for_year(2040), model.config.tax_year(2040, inflation_factor=factor))
        self.assertEqual(model.config.tax_year(2026), model.config.model.tax_year(2026))
        self.assertEqual(model.config_for_year(2040).model, model.config.model.for_year(2040, factor))

    def test_an_invariant_context_reads_its_year_s(self):
        from ..checks import YearBalances

        model = LifeModel(start_year=2026, end_year=2027)
        ctx = YearContext(model, 2027, YearBalances(2027, None, None, 0, 0), [], [], [])
        self.assertIs(ctx.config, model.config_for_year(2027))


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
        self.assertEqual(profile.elections, [])


class TestTheRulesOffThePerson(unittest.TestCase):
    """The U.S. return helpers answer as before, under the person's and the family's legacy names."""

    def test_the_person_s_return_helpers_are_the_pack_s(self):
        model = LifeModel(start_year=2026, end_year=2026)
        person = _person(model, state="TX")
        person.income.add_wages(80_000.0, 80_000.0)
        self.assertEqual(person.agi(), person_rules.agi(person))
        self.assertEqual(person.agi(), 80_000.0)
        self.assertEqual(person.taxable_income, 80_000.0)
        self.assertEqual(person.fica_wages, 80_000.0)
        self.assertEqual(person.standard_deduction, person_rules.standard_deduction(person))
        self.assertGreater(person.standard_deduction, 0.0)
        self.assertEqual(person.federal_deductions, person.standard_deduction)
        self.assertEqual(person.remaining_401k_elective_room(), person_rules.remaining_401k_elective_room(person))
        person.record_401k_elective_deferral(1_000.0)
        self.assertEqual(person.elective_deferrals_ytd, 1_000.0)

    def test_the_family_s_names_are_the_pack_s(self):
        model = LifeModel(start_year=2026, end_year=2026)
        alex = _person(model, state="TX")
        sam = _person(model, "Sam", family=alex.family, state="TX")
        alex.get_married(sam)
        family = alex.family
        self.assertEqual(family.filing_status, FilingStatus.MARRIED_FILING_JOINTLY)
        self.assertEqual(family.total_itemized_deductions, 0.0)
        self.assertGreater(family.federal_deductions, 0.0)
        self.assertEqual(family.withdraw_from_pretax_401ks(100.0), 100.0)

    def test_long_term_care_s_medicaid_names_read_the_program(self):
        model = LifeModel(start_year=2026, end_year=2026)
        care = LongTermCare(_person(model, state="TX"), medicaid=True)
        care.medicaid_paid_this_year = 1_200.0
        self.assertEqual(care.program_paid_this_year, 1_200.0)
        self.assertEqual(care.medicaid_paid_this_year, 1_200.0)
        self.assertEqual(care.medicaid_eligible(), care.program_eligible())

    def test_the_legacy_import_of_the_mortgage_interest_rule(self):
        from ..housing import home

        self.assertIs(home.qualified_residence_interest, person_rules.qualified_residence_interest)
        with self.assertRaises(AttributeError):
            home.not_a_name  # noqa: B018


class TestTheRetirementAgeEvent(unittest.TestCase):
    """The retirement-age event marks the residence country's age (``Country.retirement_event_age``)."""

    def _events(self, model: LifeModel) -> list[str]:
        from ..model import EventKind

        return [e.message for e in model.event_log.of_kind(EventKind.RETIREMENT_AGE)]

    def _run(self, **residence) -> tuple[LifeModel, Person]:
        model = LifeModel(start_year=2026, end_year=2027, config=stub_fx_config())
        person = Person(
            Family(model), "Alex", None, 70, Spending(model, base_annual=1000), birth="1966-07", **residence
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(24):
                model.step()
        return model, person

    def test_a_us_resident_reaches_the_federal_retirement_age(self):
        register_stub_countries(self)
        model, _ = self._run(state="TX")
        self.assertEqual(self._events(model), ["Alex reached retirement age (age 59.5)"])

    def test_a_zz_resident_reaches_zz_s_own_age(self):
        """ZZ marks 60, its plan's penalty-free age: in 2026 at 59.5 nothing, in July 2026 at 60 the event."""
        register_stub_countries(self)
        model, _ = self._run(country="ZZ")
        self.assertEqual(self._events(model), ["Alex reached retirement age (age 60.0)"])

    def test_a_country_that_marks_no_age_logs_no_event(self):
        register_stub_countries(self)
        self.assertIsNone(get_country("ZY").retirement_event_age)
        model, _ = self._run(country="ZY")
        self.assertEqual(self._events(model), [])

    def test_the_slot_is_checked(self):
        with self.assertRaises(TypeError):
            dataclasses.replace(zz_country(), retirement_event_age=60)


class TestTheHooks(unittest.TestCase):
    def test_the_defaults_do_nothing(self):
        from ..health_system import HealthSystemDefaults
        from ..tax_system import TaxSystemDefaults

        self.assertEqual(HealthSystemDefaults().reimburse_medical(None, 100.0), 0.0)
        self.assertIsNone(TaxSystemDefaults().inherit_deferred(None, None, []))

    def test_the_us_hooks_are_the_pack_s_rules(self):
        from unittest import mock

        from ..countries.us.health import US_HEALTH_SYSTEM
        from ..countries.us.tax_system import US_TAX_SYSTEM

        with mock.patch.object(person_rules, "reimburse_medical", return_value=7.0) as reimburse:
            self.assertEqual(US_HEALTH_SYSTEM.reimburse_medical("unit", 10.0), 7.0)
        reimburse.assert_called_once_with("unit", 10.0)
        with mock.patch.object(person_rules, "inherit_deferred") as inherit:
            US_TAX_SYSTEM.inherit_deferred("decedent", "heir", ["account"])
        inherit.assert_called_once_with("decedent", "heir", ["account"])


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
