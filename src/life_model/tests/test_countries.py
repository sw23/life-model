# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The country registry, currencies, jurisdictions and the spec's country meta."""

import re
import unittest
from pathlib import Path
from unittest import mock

from .. import countries
from ..countries import (
    DEFAULT_COUNTRY,
    Country,
    RegionFieldError,
    UnknownCountryError,
    UnknownRegionError,
    UnsupportedCountryError,
    default_country,
    default_country_as,
    get_country,
    is_test_only,
    known_countries,
    parse_jurisdiction,
    register_country,
    set_default_country,
    unregister_country,
)
from ..countries.us.config import DEFAULT_STATE_KEY, US_STATE_CODES
from ..currency import (
    Currency,
    UnknownCurrencyError,
    format_money,
    get_currency,
    known_currencies,
    register_currency,
    unregister_currency,
)
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..spec import build_model, spec_from_model, validate_spec
from ..spec.io import to_data
from .spec_helpers import minimal, spec_of

PACKAGE = Path(__file__).resolve().parents[1]

#: A stub country for tests: its region field is ``district``, its currency the stub ``ZZD``.
STUB = Country(
    code="ZZ",
    name="Stubland",
    currency=Currency("ZZD", "Z$", 2),
    region_field="district",
    regions=frozenset({"N", "S"}),
    region_aliases={"NORTH": "N"},
)


class StubCountryCase(unittest.TestCase):
    """Registers :data:`STUB` for the class's tests."""

    @classmethod
    def setUpClass(cls):
        register_country(STUB, test_only=True)
        cls.addClassCleanup(unregister_country, STUB.code)


class TestCurrency(unittest.TestCase):
    def test_built_in_table(self):
        usd = get_currency("USD")
        self.assertEqual((usd.code, usd.symbol, usd.decimals, usd.symbol_first), ("USD", "$", 2, True))
        self.assertEqual(get_currency("CAD").decimals, 2)
        self.assertEqual([c.code for c in known_currencies()][:2], ["USD", "CAD"])
        self.assertIs(get_currency(usd), usd)
        self.assertEqual(str(usd), "USD")

    def test_unknown_and_lowercase_codes_are_errors(self):
        with self.assertRaisesRegex(UnknownCurrencyError, "ZZQ"):
            get_currency("ZZQ")
        with self.assertRaisesRegex(UnknownCurrencyError, "did you mean 'USD'"):
            get_currency("usd")

    def test_code_shape_is_checked(self):
        for bad in ("US", "usd", "USDX", ""):
            with self.assertRaises(ValueError):
                Currency(bad, "$", 2)
        with self.assertRaises(ValueError):
            Currency("ZZD", "", 2)
        with self.assertRaises(ValueError):
            Currency("ZZD", "Z$", 9)

    def test_register_and_unregister_a_test_currency(self):
        stub = register_currency(Currency("ZZE", "E", 0), test_only=True)
        self.addCleanup(lambda: "ZZE" in {c.code for c in known_currencies()} and unregister_currency("ZZE"))
        self.assertIs(get_currency("ZZE"), stub)
        self.assertIs(register_currency(Currency("ZZE", "E", 0)), stub)  # an equal re-registration is a no-op
        with self.assertRaisesRegex(ValueError, "already registered"):
            register_currency(Currency("ZZE", "F", 0))
        unregister_currency("ZZE")
        with self.assertRaises(UnknownCurrencyError):
            get_currency("ZZE")

    def test_built_in_currencies_cannot_be_unregistered(self):
        with self.assertRaisesRegex(ValueError, "test-only"):
            unregister_currency("USD")


class TestJurisdiction(unittest.TestCase):
    def test_iso_3166_2_display_form(self):
        self.assertEqual(str(Jurisdiction("US", "CA")), "US-CA")
        self.assertEqual(str(Jurisdiction("US")), "US")

    def test_frozen_hashable_and_ordered(self):
        j = Jurisdiction("US", "NY")
        with self.assertRaises(AttributeError):
            j.region = "CA"  # type: ignore[misc]
        self.assertEqual(len({Jurisdiction("US", "CA"), Jurisdiction("US", "CA"), j}), 2)
        unsorted = [Jurisdiction("ZZ", "N"), Jurisdiction("US", "NY"), Jurisdiction("US"), Jurisdiction("US", "CA")]
        self.assertEqual(
            sorted(unsorted),
            [Jurisdiction("US"), Jurisdiction("US", "CA"), Jurisdiction("US", "NY"), Jurisdiction("ZZ", "N")],
        )
        self.assertLess(Jurisdiction("US"), Jurisdiction("US", "AL"))

    def test_shape_is_checked(self):
        for country in ("us", "USA", "U", "1A"):
            with self.assertRaises(ValueError):
                Jurisdiction(country)
        with self.assertRaises(ValueError):
            Jurisdiction("US", "")


class TestUSPack(unittest.TestCase):
    def test_us_is_registered_first_with_usd(self):
        us = get_country("US")
        self.assertEqual(DEFAULT_COUNTRY, "US")
        self.assertIs(known_countries()[0], us)
        self.assertEqual((us.name, us.currency.code, us.region_field), ("United States", "USD", "state"))
        self.assertTrue(us.has_regions)
        self.assertFalse(is_test_only("US"))

    def test_regions_come_from_the_state_table(self):
        self.assertEqual(get_country("US").regions, US_STATE_CODES | {DEFAULT_STATE_KEY})

    def test_state_ca_is_california_with_or_without_a_country(self):
        california = Jurisdiction("US", "CA")
        self.assertEqual(parse_jurisdiction(state="CA"), california)
        self.assertEqual(parse_jurisdiction("US", state="CA"), california)
        self.assertEqual(get_country("US").jurisdiction("CA"), california)
        self.assertEqual(str(parse_jurisdiction(state="CA")), "US-CA")
        self.assertEqual(parse_jurisdiction(state="DEFAULT"), Jurisdiction("US", "DEFAULT"))

    def test_no_region_is_country_level(self):
        self.assertEqual(parse_jurisdiction(), Jurisdiction("US"))
        self.assertEqual(parse_jurisdiction("US", state=None), Jurisdiction("US"))
        self.assertIsNone(get_country("US").parse_region(None))

    def test_unknown_and_lowercase_regions(self):
        us = get_country("US")
        with self.assertRaisesRegex(UnknownRegionError, "state 'ON'"):
            us.parse_region("ON")
        with self.assertRaisesRegex(UnknownRegionError, "did you mean 'CA'"):
            us.parse_region("ca")
        with self.assertRaisesRegex(UnknownRegionError, "did you mean 'CA'"):
            parse_jurisdiction(state="ca")

    def test_unknown_and_lowercase_countries(self):
        with self.assertRaisesRegex(UnknownCountryError, "'QQ'"):
            get_country("QQ")
        with self.assertRaisesRegex(UnknownCountryError, "did you mean 'US'"):
            get_country("us")
        with self.assertRaises(UnknownCountryError):
            parse_jurisdiction("QQ", state="CA")

    def test_a_foreign_region_field_is_an_error(self):
        with self.assertRaisesRegex(RegionFieldError, "uses 'state', not 'province'"):
            parse_jurisdiction("US", province="ON")
        with self.assertRaisesRegex(RegionFieldError, "one region field"):
            parse_jurisdiction("US", state="CA", district="N")

    def test_registering_a_code_twice_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "already registered"):
            register_country(get_country("US"))
        with self.assertRaisesRegex(ValueError, "test-only"):
            unregister_country("US")


class TestStubCountry(StubCountryCase):
    def test_stub_is_registered_test_only_with_its_currency(self):
        self.assertIs(get_country("ZZ"), STUB)
        self.assertTrue(is_test_only("ZZ"))
        self.assertEqual(get_currency("ZZD").symbol, "Z$")
        self.assertEqual(known_countries()[0].code, "US")
        self.assertIn("ZZ", [c.code for c in known_countries()])

    def test_parses_its_own_region_field(self):
        self.assertEqual(parse_jurisdiction("ZZ", district="N"), Jurisdiction("ZZ", "N"))
        self.assertEqual(parse_jurisdiction("ZZ", district="NORTH"), Jurisdiction("ZZ", "N"))  # an alias
        self.assertEqual(str(parse_jurisdiction("ZZ", district="S")), "ZZ-S")

    def test_wrong_field_names_the_countrys_field(self):
        with self.assertRaisesRegex(RegionFieldError, r"Stubland \(ZZ\) uses 'district', not 'state'"):
            parse_jurisdiction("ZZ", state="N")
        with self.assertRaisesRegex(RegionFieldError, "'district' is the Stubland field"):
            parse_jurisdiction("US", district="N")

    def test_unknown_and_lowercase_regions(self):
        with self.assertRaisesRegex(UnknownRegionError, "district 'E'"):
            parse_jurisdiction("ZZ", district="E")
        with self.assertRaisesRegex(UnknownRegionError, "did you mean 'N'"):
            parse_jurisdiction("ZZ", district="n")

    def test_a_country_without_regions(self):
        flat = register_country(Country(code="ZY", name="Flatland", currency=get_currency("ZZD")), test_only=True)
        self.addCleanup(lambda: is_test_only("ZY") and unregister_country("ZY"))
        self.assertFalse(flat.has_regions)
        self.assertEqual(parse_jurisdiction("ZY"), Jurisdiction("ZY"))
        with self.assertRaisesRegex(UnknownRegionError, "has no regions"):
            flat.parse_region("N")
        with self.assertRaisesRegex(RegionFieldError, "no region field"):
            parse_jurisdiction("ZY", state="CA")
        unregister_country("ZY")
        self.assertEqual(get_currency("ZZD").code, "ZZD")  # still the stub's currency

    def test_country_definition_is_checked(self):
        with self.assertRaisesRegex(ValueError, "together"):
            Country(code="ZX", name="X", currency=get_currency("USD"), region_field="district")
        with self.assertRaisesRegex(ValueError, "aliases"):
            Country(
                code="ZX",
                name="X",
                currency=get_currency("USD"),
                region_field="district",
                regions=frozenset({"A"}),
                region_aliases={"B": "C"},
            )
        with self.assertRaises(ValueError):
            Country(code="zx", name="X", currency=get_currency("USD"))

    def test_unregistering_removes_the_stub_currency(self):
        register_country(
            Country(code="ZW", name="Westland", currency=Currency("ZZW", "W", 2)),
            test_only=True,
        )
        self.assertEqual(get_currency("ZZW").code, "ZZW")
        unregister_country("ZW")
        with self.assertRaises(UnknownCountryError):
            get_country("ZW")
        with self.assertRaises(UnknownCurrencyError):
            get_currency("ZZW")


class TestReportingCurrency(StubCountryCase):
    def test_model_default_is_usd(self):
        self.assertEqual(LifeModel(start_year=2026, end_year=2026).reporting_currency, "USD")
        self.assertEqual(LifeModel(start_year=2026, reporting_currency="CAD").reporting_currency, "CAD")
        with self.assertRaises(UnknownCurrencyError):
            LifeModel(start_year=2026, reporting_currency="ZZQ")

    def test_spec_meta_defaults(self):
        model = build_model(spec_of(minimal()))
        self.assertEqual(model.reporting_currency, "USD")
        meta = spec_from_model(model).meta
        self.assertIsNone(meta.default_country)
        self.assertIsNone(meta.reporting_currency)

    def test_default_country_supplies_the_reporting_currency(self):
        data = minimal(residency=[{"country": "US"}])
        data["meta"]["default_country"] = "ZZ"
        # The U.S. household's dollars need a rate to ZZD, and the U.S. table past its last year the USD series.
        data["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/ZZD": {"rate": 4}}}}
        self.assertEqual(validate_spec(data), [])
        model = build_model(spec_of(data))
        self.assertEqual(model.reporting_currency, "ZZD")
        meta = spec_from_model(model).meta
        self.assertEqual((meta.default_country, meta.reporting_currency), ("ZZ", None))

    def test_explicit_reporting_currency(self):
        data = minimal()
        data["meta"]["reporting_currency"] = "CAD"
        data["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
        model = build_model(spec_of(data))
        self.assertEqual(model.reporting_currency, "CAD")
        self.assertEqual(spec_from_model(model).meta.reporting_currency, "CAD")
        del data["economy"]
        data["meta"]["reporting_currency"] = "USD"  # explicit, equal to the default: kept
        self.assertEqual(spec_from_model(build_model(spec_of(data))).meta.reporting_currency, "USD")

    def test_unknown_country_and_currency_are_errors(self):
        data = minimal()
        data["meta"]["default_country"] = "QQ"
        data["meta"]["reporting_currency"] = "usd"
        findings = validate_spec(data)
        self.assertEqual(
            sorted((f.code, f.path) for f in findings),
            [("unknown_country", "meta.default_country"), ("unknown_currency", "meta.reporting_currency")],
        )
        self.assertIn("did you mean 'USD'", next(f.message for f in findings if f.code == "unknown_currency"))
        data["meta"]["default_country"] = "us"
        data["meta"].pop("reporting_currency")
        finding = validate_spec(data)[0]
        self.assertEqual(finding.code, "unknown_country")
        self.assertIn("did you mean 'US'", finding.message)

    def test_unset_fields_are_not_serialized(self):
        """The output-shape rule: a spec that does not set the optional fields dumps without them."""
        spec = spec_of(minimal())
        dumped = spec.model_dump(mode="json")["meta"]
        self.assertNotIn("default_country", dumped)
        self.assertNotIn("reporting_currency", dumped)
        self.assertIn("default_state", dumped)  # existing None fields still are
        data = minimal()
        data["meta"].update(default_country="US", reporting_currency="USD")
        dumped = spec_of(data).model_dump(mode="json")["meta"]
        self.assertEqual((dumped["default_country"], dumped["reporting_currency"]), ("US", "USD"))
        self.assertEqual(to_data(spec_of(data))["meta"]["default_country"], "US")


class TestDefaultCountry(StubCountryCase):
    """The default country is registry state, and a model fixes its own at construction."""

    def test_the_simulated_pack_with_the_lowest_order_is_the_default(self):
        self.assertEqual(default_country(), "US")
        self.assertEqual(DEFAULT_COUNTRY, "US")
        self.assertEqual(min((c for c in known_countries() if c.simulated), key=lambda c: c.order).code, "US")

    def test_default_country_as_sets_and_restores_it(self):
        with default_country_as("ZZ") as code:
            self.assertEqual((code, default_country(), countries.DEFAULT_COUNTRY), ("ZZ", "ZZ", "ZZ"))
            with default_country_as("CA"):
                self.assertEqual(default_country(), "CA")
            self.assertEqual(default_country(), "ZZ")
        self.assertEqual(default_country(), "US")
        set_default_country("CA")
        self.addCleanup(set_default_country, None)
        self.assertEqual(default_country(), "CA")
        set_default_country(None)
        self.assertEqual(default_country(), "US")

    def test_the_default_must_be_a_registered_country_a_person_can_live_in(self):
        with self.assertRaises(UnknownCountryError):
            set_default_country("QQ")
        with (
            mock.patch.object(countries, "is_test_only", return_value=False),
            self.assertRaises(UnsupportedCountryError),
        ):
            set_default_country("ZZ")
        self.assertEqual(default_country(), "US")

    def test_unregistering_the_default_restores_the_registry_default(self):
        other = Country(code="ZW", name="Westland", currency=Currency("ZZW", "W$", 2))
        register_country(other, test_only=True)
        set_default_country("ZW")
        unregister_country("ZW")
        self.assertEqual(default_country(), "US")

    def test_a_model_fixes_its_default_country_and_reporting_currency(self):
        model = LifeModel(start_year=2026, end_year=2026)
        self.assertEqual((model.default_country, model.reporting_currency), ("US", "USD"))
        model = LifeModel(start_year=2026, end_year=2026, default_country="ZZ")
        self.assertEqual((model.default_country, model.reporting_currency), ("ZZ", "ZZD"))
        with default_country_as("ZZ"):
            model = LifeModel(start_year=2026, end_year=2026)
        self.assertEqual((model.default_country, model.reporting_currency), ("ZZ", "ZZD"))
        with self.assertRaises(UnknownCountryError):
            LifeModel(start_year=2026, end_year=2026, default_country="QQ")

    def test_the_spec_meta_gives_the_model_its_default_country(self):
        data = minimal(residency=[{"country": "US"}])
        data["meta"]["default_country"] = "ZZ"
        data["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/ZZD": {"rate": 4}}}}
        self.assertEqual(build_model(spec_of(data)).default_country, "ZZ")
        self.assertEqual(build_model(spec_of(minimal())).default_country, "US")

    def test_amounts_and_records_without_a_currency_are_in_the_default_countrys(self):
        from ..ledger import BalanceSheet, LedgerEntry

        entry = LedgerEntry(0, 2026, None, "step", "wage", 10.0, None, "Bank:1", "Acme", None, None, 1)
        self.assertEqual((entry.currency, BalanceSheet({}, {}).currency, format_money(5)), ("USD", "USD", "$5"))
        with default_country_as("ZZ"):
            entry = LedgerEntry(0, 2026, None, "step", "wage", 10.0, None, "Bank:1", "Acme", None, None, 1)
            self.assertEqual((entry.currency, BalanceSheet({}, {}).currency, format_money(5)), ("ZZD", "ZZD", "Z$5"))

    def test_an_owner_without_a_residence_is_in_its_models_default_country(self):
        from types import SimpleNamespace

        from ..situs import resolve_situs

        owner = SimpleNamespace(model=LifeModel(start_year=2026, end_year=2026, default_country="ZZ"))
        self.assertEqual(resolve_situs(owner), (Jurisdiction("ZZ"), "ZZD"))
        self.assertEqual(resolve_situs(SimpleNamespace()), (Jurisdiction("US"), "USD"))


class TestDefaultCountryAudit(unittest.TestCase):
    """``meta.default_country`` only supplies defaults: nothing outside the spec layer reads it (the model carries its
    own ``LifeModel.default_country``)."""

    ALLOWED_DIRS = ("countries", "spec", "tests")
    ALLOWED_FILES = ("api.py", "cli.py")

    def test_only_the_spec_layer_reads_default_country(self):
        readers = []
        for path in sorted(PACKAGE.rglob("*.py")):
            rel = path.relative_to(PACKAGE)
            if rel.parts[0] in self.ALLOWED_DIRS or str(rel) in self.ALLOWED_FILES:
                continue
            if re.search(r"\bmeta\.default_country\b", path.read_text(encoding="utf-8")):
                readers.append(str(rel))
        self.assertEqual(readers, [])

    def test_audit_is_not_vacuous(self):
        builder = (PACKAGE / "spec" / "builder.py").read_text(encoding="utf-8")
        self.assertRegex(builder, r"\bmeta\.default_country\b")


if __name__ == "__main__":
    unittest.main()
