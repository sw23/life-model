# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. income groupings and region packs behind the U.S. tax system (Plan 37-D5 and D6).

The groupings of the shared income vocabulary (``PREFERENTIAL_TYPES``, ``NON_TAXABLE_TYPES``,
``NET_INVESTMENT_TYPES``, the state Treasury-interest exemption) live in ``countries/us/income_rules.py`` and
stay importable from ``tax/income.py``; the ledger properties that apply them delegate to the U.S. rules, and
``IncomeLedger.totals_by_type`` (optionally in another currency) and the raw entries are the neutral API. The
states are the U.S. system's region packs (``countries/us/regions.py``), which the neutral layer only asks for.
"""

import unittest
import warnings

from ..countries.us import income_rules, regions
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax import income as income_module
from ..tax import state as state_module
from ..tax.federal import FilingStatus
from ..tax.income import IncomeLedger, IncomeType
from ..tax_system import FilingUnit, RegionPack, TaxSystemDefaults
from .stub_currency_household import stub_config
from .stub_residence import register_stubland


def _ledger() -> IncomeLedger:
    ledger = IncomeLedger()
    ledger.add_wages(50000.0, 52000.0)
    ledger.add(IncomeType.INTEREST, 300.0)
    ledger.add(IncomeType.TREASURY_INTEREST, 200.0)
    ledger.add(IncomeType.TAX_EXEMPT_INTEREST, 150.0)
    ledger.add(IncomeType.LONG_TERM_CAPITAL_GAIN, 4000.0)
    ledger.add(IncomeType.QUALIFIED_DIVIDEND, 700.0)
    ledger.add(IncomeType.SHORT_TERM_CAPITAL_GAIN, -900.0)
    ledger.add(IncomeType.PENSION, 1200.0)
    ledger.add(IncomeType.PRETAX_DISTRIBUTION, 800.0)
    return ledger


class TestIncomeRules(unittest.TestCase):
    def test_the_groupings_are_re_exported(self):
        for name in ("PREFERENTIAL_TYPES", "NON_TAXABLE_TYPES", "NET_INVESTMENT_TYPES"):
            with self.subTest(name=name):
                self.assertIs(getattr(income_module, name), getattr(income_rules, name))
        self.assertIs(state_module._STATUS_KEYS, regions.STATE_STATUS_KEYS)
        self.assertEqual(income_rules.STATE_EXEMPT_TYPES, (IncomeType.TREASURY_INTEREST,))

    def test_the_ledger_properties_apply_the_us_rules(self):
        ledger = _ledger()
        entries = ledger.entries
        # By hand: ordinary = wages 50,000 + interest 300 + Treasury 200 - short-term 900 + pension 1,200 + pre-tax
        # 800 = 51,600 (municipal interest and the preferential types are out).
        self.assertEqual(ledger.ordinary_taxable, 51600.0)
        self.assertEqual(ledger.ordinary_taxable, income_rules.ordinary_taxable(entries))
        self.assertEqual(ledger.preferential_income, 4700.0)
        self.assertEqual(ledger.preferential_income, income_rules.preferential_income(entries))
        # NIIT base: 300 + 200 + 4,000 + 700 - 900.
        self.assertEqual(ledger.net_investment_income, 4300.0)
        self.assertEqual(ledger.net_investment_income, income_rules.net_investment_income(entries))
        self.assertEqual(ledger.fica_wages, 52000.0)
        self.assertEqual(ledger.fica_wages, income_rules.fica_wages(entries))
        self.assertEqual(ledger.retirement_income, 2000.0)
        self.assertEqual(ledger.retirement_income, income_rules.retirement_income(entries))
        self.assertEqual(income_rules.state_exempt_interest(ledger.totals_by_type()), 200.0)
        self.assertEqual(income_rules.state_exempt_interest({}), 0.0)

    def test_totals_by_type_in_another_currency(self):
        register_stubland(self)
        model = LifeModel(start_year=2026, end_year=2026, config=stub_config())
        ledger = IncomeLedger(lambda: 6, year_clock=lambda: 2026, fx=lambda: model.fx)
        ledger.add(IncomeType.PENSION, 1000.0, currency="ZZD")  # booked in June 2026, at 5 ZZD per USD
        ledger.add(IncomeType.INTEREST, 40.0, currency="USD")
        ledger.add(IncomeType.ORDINARY, 7.0)  # no currency: read as the currency asked for
        usd = ledger.totals_by_type()
        self.assertEqual(usd[IncomeType.PENSION], 200.0)
        self.assertEqual(usd[IncomeType.INTEREST], 40.0)
        self.assertEqual(set(usd), set(IncomeType))
        zzd = ledger.totals_by_type("ZZD")
        self.assertEqual(zzd[IncomeType.PENSION], 1000.0)
        # The dollar entry (unstamped) converts at the model's current month (January 2026: 4 ZZD per USD).
        self.assertEqual(zzd[IncomeType.INTEREST], 160.0)
        self.assertEqual(zzd[IncomeType.ORDINARY], 7.0)
        self.assertEqual(ledger.totals_by_type("USD"), usd)


class TestRegionPacks(unittest.TestCase):
    def test_a_full_year_resident_files_in_one_state(self):
        model = LifeModel(start_year=2026, end_year=2026)
        person = Person(Family(model), "Alex", 40, 65, Spending(model, 0), state="TX")
        unit = PaymentUnit([person])
        (pack,) = US_TAX_SYSTEM.region_packs(unit.coordinator.filing_unit("US"), 2026)
        self.assertEqual((pack.system, pack.region, pack.months), ("US", "TX", tuple(range(1, 13))))
        self.assertIs(pack.pack, model.year_config.tax.state.get_pack("TX", 2026))
        self.assertEqual(unit.coordinator.region_packs(), {"US": [pack]})

    def test_a_mover_has_one_pack_per_state(self):
        model = LifeModel(start_year=2026, end_year=2026)
        person = Person(Family(model), "Mover", 40, 65, Spending(model, 0), state="CA", residency=[("2026-07", "TX")])
        filing = PaymentUnit([person]).coordinator.filing_unit("US")
        packs = US_TAX_SYSTEM.region_packs(filing, 2026)
        self.assertEqual(
            [(p.region, p.months) for p in packs], [("CA", (1, 2, 3, 4, 5, 6)), ("TX", (7, 8, 9, 10, 11, 12))]
        )

    def test_other_systems_have_none_by_default(self):
        class Bare(TaxSystemDefaults):
            pass

        unit = FilingUnit("ZZ", 2026, (object(),), "individual")
        self.assertEqual(Bare().region_packs(unit, 2026), [])
        with self.assertRaises(ValueError):
            RegionPack("US", "CA", (0,))

    def test_status_keys(self):
        self.assertEqual(
            regions.status_keys(FilingStatus.QUALIFYING_SURVIVING_SPOUSE), ("married_filing_jointly", "single")
        )
        self.assertEqual(regions.status_keys(FilingStatus.SINGLE), ("single",))

    def test_the_mixed_state_warning_comes_from_the_us_system(self):
        model = LifeModel(start_year=2026, end_year=2026)
        family = Family(model)
        a = Person(family, "A", 40, 65, Spending(model, 0), state="CA")
        b = Person(family, "B", 40, 65, Spending(model, 0), state="TX")
        a.get_married(b)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            PaymentUnit.build(family)
        (warning,) = [w for w in caught if "different states" in str(w.message)]
        # It points at the payment unit's builder, as it did before it moved.
        self.assertTrue(warning.filename.endswith("payment_unit.py"))


if __name__ == "__main__":
    unittest.main()
