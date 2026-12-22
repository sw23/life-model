# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Pack discovery and the registry slots of a ``Country``.

The registry imports every subpackage of ``life_model.countries`` named by a country code, collects the ``COUNTRY``
each defines and registers them by ``(order, code)``; the packs bring their currencies. Every registry slot is
optional, defaults to None or False, is checked when the ``Country`` is built and is kept by the registry.
"""

import dataclasses
import importlib
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from .. import countries
from ..config.models import CountryConfigModel
from ..countries import (
    Country,
    UnsupportedCountryError,
    discover_countries,
    get_country,
    is_test_only,
    known_countries,
    register_country,
    require_supported,
    unregister_country,
)
from ..currency import Currency, get_currency, known_currencies
from ..people.country_profile import AliasTable
from .stub_countries import zz_country


def _check(ctx):
    return []


def _region_check(model, region):
    return None


def _reconcile(spec, actuals, year):
    return None


class TestBuiltInPacks(unittest.TestCase):
    def test_the_packs_register_by_order_then_code_with_their_currencies(self):
        from ..countries.ca import CA, CAD
        from ..countries.us import US, USD

        packs = [c for c in known_countries() if not is_test_only(c.code)]
        self.assertEqual(packs, [US, CA])
        self.assertEqual([(c.order, c.simulated) for c in packs], [(0, True), (10, True)])
        self.assertEqual(discover_countries(), (US, CA))
        self.assertIs(get_country("US"), US)
        self.assertIs(get_currency("USD"), USD)
        self.assertIs(get_currency("CAD"), CAD)
        self.assertIs(US.currency, USD)
        self.assertEqual([c.code for c in known_currencies()][:2], ["USD", "CAD"])

    def test_the_pack_modules_keep_their_names(self):
        us = importlib.import_module("life_model.countries.us")
        ca = importlib.import_module("life_model.countries.ca")
        self.assertIs(us.US, us.COUNTRY)
        self.assertIs(ca.CA, ca.COUNTRY)

    def test_simulated_lists_the_packs_a_person_may_live_in(self):
        self.assertEqual(countries._SIMULATED, frozenset({"US", "CA"}))
        self.assertIs(require_supported("CA"), get_country("CA"))
        with self.assertRaises(AttributeError):
            countries.NO_SUCH_NAME  # noqa: B018


_PACK = """
from life_model.countries import Country
from life_model.currency import Currency

COUNTRY = Country(code="{code}", name="{code} land", currency=Currency("{code}D", "{code}$", 2){extra})
"""


class TestDiscovery(unittest.TestCase):
    """Discovery over a package of test packs written to a temporary directory."""

    def _package(self, packs: dict[str, str | None]) -> str:
        """A package holding a subpackage per ``packs`` entry: ``name -> module source`` (None: an empty module)."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        name = f"discovery_{id(self)}"
        root = Path(directory.name) / name
        root.mkdir()
        (root / "__init__.py").write_text("", encoding="utf-8")
        for pack, source in packs.items():
            (root / pack).mkdir()
            (root / pack / "__init__.py").write_text(source or "", encoding="utf-8")
        sys.path.insert(0, directory.name)
        self.addCleanup(sys.path.remove, directory.name)
        self.addCleanup(lambda: [sys.modules.pop(m) for m in list(sys.modules) if m.split(".")[0] == name])
        return name

    @staticmethod
    def _pack(code: str, extra: str = "") -> str:
        return textwrap.dedent(_PACK.format(code=code, extra=extra))

    def test_packs_sort_by_order_then_code_and_nothing_registers(self):
        package = self._package(
            {
                "qb": self._pack("QB"),
                "qc": self._pack("QC", ", order=5"),
                "qa": self._pack("QA", ", order=5"),
                "qd": None,
                "helpers": self._pack("QE"),
            }
        )
        found = discover_countries(package)
        self.assertEqual([(c.code, c.order) for c in found], [("QA", 5), ("QC", 5), ("QB", 100)])
        for code in ("QA", "QB", "QC", "QE"):
            self.assertNotIn(code, [c.code for c in known_countries()])

    def test_a_pack_is_named_by_its_code(self):
        package = self._package({"qf": self._pack("QG")})
        with self.assertRaisesRegex(ValueError, "QG's, not QF's"):
            discover_countries(package)

    def test_country_must_be_a_country(self):
        package = self._package({"qh": "COUNTRY = 'QH'\n"})
        with self.assertRaisesRegex(TypeError, "must be a Country"):
            discover_countries(package)


class TestRegistrySlots(unittest.TestCase):
    def test_the_slots_default_to_none_or_false(self):
        plain = Country(code="QZ", name="Plain", currency=Currency("QZD", "Q$", 2))
        self.assertEqual((plain.order, plain.simulated), (100, False))
        for name in ("check_region", "invariants", "supported_tools", "reconciler", "aliases"):
            self.assertIsNone(getattr(plain, name), name)
        self.assertFalse(plain.frame_replaces_neutral)
        self.assertFalse(plain.legacy_return_keys)

    def test_a_stub_pack_fills_every_slot_and_the_registry_keeps_them(self):
        aliases = AliasTable({})
        stub = dataclasses.replace(
            zz_country(),
            order=100,
            simulated=True,
            check_region=_region_check,
            invariants=[("zz_room", _check, "conservation"), ["zz_last", _check, None]],
            supported_tools={"reconcile"},
            reconciler=_reconcile,
            frame_replaces_neutral=True,
            legacy_return_keys=True,
            aliases=aliases,
        )
        register_country(stub, test_only=True)
        self.addCleanup(unregister_country, "ZZ")
        zz = get_country("ZZ")
        self.assertIs(zz, stub)
        self.assertEqual(zz.invariants, (("zz_room", _check, "conservation"), ("zz_last", _check, None)))
        self.assertEqual(zz.supported_tools, frozenset({"reconcile"}))
        self.assertIs(zz.check_region, _region_check)
        self.assertIs(zz.reconciler, _reconcile)
        self.assertIs(zz.aliases, aliases)
        self.assertTrue(zz.frame_replaces_neutral and zz.legacy_return_keys and zz.simulated)
        self.assertIs(known_countries()[-1], zz)

    def test_slots_are_checked(self):
        for slot, value in (
            ("order", "1"),
            ("order", True),
            ("simulated", 1),
            ("frame_replaces_neutral", None),
            ("legacy_return_keys", "yes"),
            ("check_region", 5),
            ("reconciler", "reconcile"),
            ("invariants", [("zz_room", 1, None)]),
            ("invariants", [("zz_room", _check)]),
            ("invariants", [("zz_room", _check, 3)]),
            ("supported_tools", "reconcile"),
            ("supported_tools", {1}),
            ("aliases", {"Person": {}}),
        ):
            with self.subTest(slot=slot, value=value), self.assertRaises(TypeError):
                dataclasses.replace(zz_country(), **{slot: value})

    def test_only_a_simulated_pack_can_be_lived_in(self):
        real = countries.is_test_only
        for simulated in (False, True):
            with self.subTest(simulated=simulated):
                register_country(dataclasses.replace(zz_country(), simulated=simulated), test_only=True)
                self.addCleanup(unregister_country, "ZZ")
                with mock.patch.object(countries, "is_test_only", side_effect=lambda c: c != "ZZ" and real(c)):
                    if simulated:
                        self.assertIs(require_supported("ZZ"), get_country("ZZ"))
                    else:
                        with self.assertRaisesRegex(UnsupportedCountryError, "can live only in CA, US$"):
                            require_supported("ZZ")
                self.assertIs(require_supported("ZZ"), get_country("ZZ"))
                self.doCleanups()

    def test_a_country_config_has_no_cost_levels_unless_it_says(self):
        class LevelsConfig(CountryConfigModel):
            def cost_levels(self):
                return {"funeral": 9000.0}

        self.assertIsNone(CountryConfigModel().cost_levels())
        self.assertEqual(LevelsConfig().cost_levels(), {"funeral": 9000.0})


if __name__ == "__main__":
    unittest.main()
