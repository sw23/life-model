# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The treaty record, the income categories, what each system sees under its segments, and the coordinator's
cross-border passing between the stub countries ZZ and ZY, under strict checks.

Rates are fixed at 2 ZYD per ZZD. ZZ taxes residents 10% and a non-resident's ZZ-source pension 15% (final); ZY taxes
residents 10% up to 10,000 ZYD and 30% above, crediting foreign tax up to the ZY tax on the foreign income.

Worksheet
=========

**Two residence systems in one year** (:class:`TestTwoResidenceSystemsInOneYear`). Ann lives in ZY and moves to ZZ in
July 2030; a ZZ pension pays her 1,000 ZZD a month. ZY, resident from January, runs first; ZZ, resident from July,
second. ZZ: January-June as a non-resident, 15% x 6,000 = 900 (final); July-December as a resident, 10% x 6,000 = 600:
**1,500 ZZD**. ZY: January-June's 6,000 ZZD = 12,000 ZYD, all foreign; tax 1,000 + 30% x 2,000 = 1,600; ZZ's
non-resident tax, 900 ZZD = 1,800 ZYD, reaches ZY although ZZ runs after it: credit min(1,800, 1,600) = 1,600, ZY
**0** (without that pass, ZY would be 1,600).

**A citizen abroad** (:class:`TestACitizenAbroad`). Cy, a ZY citizen, lives in ZZ, and ZY taxes citizens abroad. ZZ
(residence) runs first and reports its tax on Cy's income by source: 100 ZZD on 1,000 of ZZ wages and 30 ZZD on 600 of
ZY pension. ZY (citizenship) runs second and is passed the wage tax, 200 ZYD. Under a treaty that caps a pension's
source tax at 5% and re-sources, ZY is also passed the pension's 30 ZZD (60 ZYD) with the 600 ZZD (1,200 ZYD) of
pension as foreign-source income, and ZZ is passed the 5% cap for ZY-source pensions.

**A treaty that includes half of a pension** (:class:`TestTheResidenceInclusion`). The pension article leaves
pensions to the residence country, which includes 50% of them. Ann lives in ZY with a ZZ pension of 1,000 ZZD a
month: ZZ taxes none of it; ZY includes half of 24,000 ZYD, 12,000: tax 1,000 + 30% x 2,000 = **1,600 ZYD**. Bo lives
in ZZ with a ZY pension of 1,000 ZYD a month: ZZ includes half of 6,000 ZZD, 3,000: tax **300 ZZD**.
"""

import dataclasses
import unittest
import warnings

from ..checks import assert_conservation
from ..countries.treaties import (
    Article,
    Recognition,
    Resourcing,
    Treaty,
    check_treaty,
    register_treaty,
    unregister_treaty,
)
from ..cross_border import NonresidentWithholding, entries_seen, income_category, months_by_kind, residence_inclusion
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import CITIZEN_ABROAD, NONRESIDENT, RESIDENT, Segment
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZYTaxSystem
from .stub_countries.zz import ZZTaxSystem


class TestTheTreatyRecord(unittest.TestCase):
    def test_articles_are_validated_and_cap_the_source_rate(self):
        treaty = Treaty(
            {"ZZ", "ZY"},
            articles={
                "pension": {"source_cap_pct": 10},
                "public_pension": Article(taxed_by="residence"),
                "dividends": Article(source_cap_pct=15, residence_inclusion_pct=85),
            },
            deferral_recognition={"ZY": ("pension", Recognition("tax_free_savings", "zy_tfsa_election"))},
            resourcing=Resourcing(frozenset({"dividends"})),
        )
        self.assertEqual(check_treaty(treaty), [])
        self.assertEqual(treaty.article("pension").source_rate(15.0), 10.0)
        self.assertEqual(treaty.article("pension").source_rate(5.0), 5.0)
        self.assertEqual(treaty.article("public_pension").source_rate(15.0), 0.0)
        self.assertIsNone(treaty.article("wages"))
        self.assertEqual([r.account_class for r in treaty.recognized("ZY")], ["pension", "tax_free_savings"])
        self.assertEqual(treaty.recognized("ZZ"), ())
        self.assertEqual(treaty.other("ZZ"), "ZY")
        self.assertTrue(treaty.resourcing.covers("dividends"))
        self.assertFalse(treaty.resourcing.covers("wages"))

    def test_bad_data_is_refused(self):
        cases = [
            {"articles": {"salary": {}}},
            {"articles": {"pension": {"source_cap_pct": 120}}},
            {"articles": {"pension": {"taxed_by": "anyone"}}},
            {"articles": {"pension": {"taxed_by": "residence", "source_cap_pct": 10}}},
            {"articles": {"pension": {"residence_inclusion_pct": -1}}},
            {"articles": {"pension": {"taxed_by": "source"}}},
            {"deferral_recognition": {"US": ("pension",)}},
            {"deferral_recognition": {"ZY": ("savings",)}},
            {"resourcing": True},
        ]
        for kwargs in cases:
            with self.subTest(kwargs), self.assertRaises((ValueError, TypeError)):
                Treaty({"ZZ", "ZY"}, **kwargs)
        with self.assertRaises(ValueError):
            Resourcing(frozenset({"salary"}))
        with self.assertRaisesRegex(ValueError, "only a final tax"):
            NonresidentWithholding("ZZ", {"pension": 15.0}, final=False)

    def test_a_treaty_with_itself_is_never_found(self):
        from ..countries.treaties import treaty_for

        self.assertIsNone(treaty_for("ZZ", "ZZ"))


class TestIncomeCategories(unittest.TestCase):
    def test_each_type_has_a_category(self):
        cases = [
            (IncomeEntry(IncomeType.WAGES, 1.0), "wages"),
            (IncomeEntry(IncomeType.SELF_EMPLOYMENT, 1.0), "wages"),
            (IncomeEntry(IncomeType.PENSION, 1.0), "pension"),
            (IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 1.0, attributes={"payment": "lump_sum"}), "pension_lump_sum"),
            (IncomeEntry(IncomeType.SS_BENEFIT, 0.0, gross=1.0), "public_pension"),
            (IncomeEntry(IncomeType.QUALIFIED_DIVIDEND, 1.0), "dividends"),
            (IncomeEntry(IncomeType.ORDINARY, 1.0, source="dividend"), "dividends"),
            (IncomeEntry(IncomeType.INTEREST, 1.0), "interest"),
            (IncomeEntry(IncomeType.LONG_TERM_CAPITAL_GAIN, 1.0), "capital_gains"),
            (
                IncomeEntry(IncomeType.SHORT_TERM_CAPITAL_GAIN, 1.0, attributes={"asset": "real_property"}),
                "capital_gains_real_property",
            ),
            (IncomeEntry(IncomeType.ORDINARY, 1.0), "other"),
        ]
        for entry, category in cases:
            with self.subTest(entry.income_type):
                self.assertEqual(income_category(entry), category)


class TestWhatEachSystemSees(unittest.TestCase):
    def test_segments_filter_the_entries(self):
        segments = [Segment(RESIDENT, 1, 3), Segment(NONRESIDENT, 4, 8), Segment(CITIZEN_ABROAD, 10, 12)]
        entries = [
            IncomeEntry(IncomeType.WAGES, 1.0, month=2, source_country="ZY"),
            IncomeEntry(IncomeType.WAGES, 2.0, month=5, source_country="ZY"),
            IncomeEntry(IncomeType.PENSION, 3.0, month=6, source_country="ZZ"),
            IncomeEntry(IncomeType.PENSION, 4.0, month=9, source_country="ZZ"),
            IncomeEntry(IncomeType.INTEREST, 5.0, month=11, source_country="ZY"),
        ]
        draw = IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 6.0, source_country="ZZ")
        seen = list(entries_seen("ZZ", segments, entries, [draw], current_month=7))
        self.assertEqual([s.entry.amount for s in seen], [1.0, 3.0, 5.0, 6.0])
        self.assertEqual([s.kind for s in seen], [RESIDENT, NONRESIDENT, CITIZEN_ABROAD, NONRESIDENT])
        self.assertEqual([s.hypothetical for s in seen], [False, False, False, True])
        self.assertEqual(months_by_kind(segments), {RESIDENT: 3, NONRESIDENT: 5, CITIZEN_ABROAD: 3})


def _model() -> LifeModel:
    return LifeModel(start_year=2030, end_year=2030, seed=1, checks="strict", config=stub_fx_config())


def _run(model) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()


class TestTwoResidenceSystemsInOneYear(unittest.TestCase):
    def test_a_later_systems_source_tax_reaches_the_first(self):
        from ..account.bank import BankAccount
        from ..account.pension import Pension

        zz, zy = register_stub_countries(self)
        model = _model()
        ann = Person(Family(model), "Ann", 70, 65, Spending(model, base_annual=0.0), country="ZY")
        BankAccount(ann, company="ZY Bank", balance=10_000, interest_pct=0.0)
        Pension(ann, company="ZZ Fund", vesting_years=0, benefit_annual=12_000, jurisdiction="ZZ")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2030, 7):
                model.step()
            ann.move(Jurisdiction("ZZ"))
        _run(model)
        zz_result, _zz_inputs = zz.settled[(2030, ann.unique_id)]
        zy_result, zy_inputs = zy.settled[(2030, ann.unique_id)]
        self.assertAlmostEqual(zz_result.detail.nonresident_tax, 900.0, places=6)
        self.assertAlmostEqual(zz_result.detail.resident_tax, 600.0, places=6)
        self.assertAlmostEqual(zz_result.total, 1_500.0, places=6)
        self.assertAlmostEqual(zy_inputs.foreign_tax[("ZZ", "general")], 1_800.0, places=6)
        self.assertAlmostEqual(zy_result.income_tax_national, 1_600.0, places=6)
        self.assertAlmostEqual(zy_result.foreign_tax_credit, 1_600.0, places=6)
        self.assertAlmostEqual(zy_result.total, 0.0, places=6)
        self.assertEqual([s for s, _, _ in model.tax_returns.results_for_year(2030)], ["ZY", "ZZ"])


class TestTheResidenceInclusion(unittest.TestCase):
    def _run(self, country, pension_country):
        from ..account.bank import BankAccount
        from ..account.pension import Pension

        zz, zy = register_stub_countries(self)
        article = Article("residence", residence_inclusion_pct=50)
        register_treaty(Treaty({"ZZ", "ZY"}, articles={"pension": article}), test_only=True)
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model()
        person = Person(Family(model), "Ann", 70, 65, Spending(model, base_annual=0.0), country=country)
        BankAccount(person, company=f"{country} Bank", balance=10_000, interest_pct=0.0)
        Pension(person, company="Fund", vesting_years=0, benefit_annual=12_000, jurisdiction=pension_country)
        _run(model)
        self.assertEqual(model.invariant_violations, [])
        assert_conservation(model, monthly=True)
        return zz, zy, person

    def test_the_inclusion_of_a_foreign_pension(self):
        pension = IncomeEntry(IncomeType.PENSION, 1.0, source_country="ZZ")
        self.assertEqual(residence_inclusion("ZY", pension), 1.0)
        zz, zy, ann = self._run("ZY", "ZZ")
        self.assertEqual(residence_inclusion("ZY", pension), 0.5)
        self.assertEqual(residence_inclusion("ZZ", pension), 1.0)  # its own source
        self.assertEqual(residence_inclusion("ZY", IncomeEntry(IncomeType.WAGES, 1.0, source_country="ZZ")), 1.0)
        self.assertAlmostEqual(zz.settled[(2030, ann.unique_id)][0].total, 0.0, places=6)
        result = zy.settled[(2030, ann.unique_id)][0]
        self.assertAlmostEqual(result.detail.income, 12_000.0, places=6)
        self.assertAlmostEqual(result.total, 1_600.0, places=6)

    def test_the_other_residence_country_includes_the_same_share(self):
        zz, _zy, bo = self._run("ZZ", "ZY")
        result = zz.settled[(2030, bo.unique_id)][0]
        self.assertAlmostEqual(result.detail.resident_income, 3_000.0, places=6)
        self.assertAlmostEqual(result.total, 300.0, places=6)


@dataclasses.dataclass(eq=False)
class _ReportingZZ(ZZTaxSystem):
    """ZZ reporting fixed residence tax by source (a stand-in for a system with a foreign tax credit)."""

    def compute(self, unit, year, inputs):
        result = super().compute(unit, year, inputs)
        taxed = {("wages", "ZZ"): (1_000.0, 100.0), ("pension", "ZY"): (600.0, 30.0)}
        return dataclasses.replace(result, taxed_by_source=taxed)


class TestACitizenAbroad(unittest.TestCase):
    def _run(self, treaty=None):
        zz, zy = register_stub_countries(self, zz=_ReportingZZ(), zy=ZYTaxSystem(taxes_citizens_abroad=True))
        if treaty is not None:
            register_treaty(treaty, test_only=True)
            self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model()
        cy = Person(Family(model), "Cy", 50, 65, Spending(model, base_annual=0.0), country="ZZ", citizenships=["ZY"])
        from ..account.bank import BankAccount

        BankAccount(cy, company="ZZ Bank", balance=10_000, interest_pct=0.0)
        self.assertEqual([s.kind for s in zy.connections(cy, 2030)], [CITIZEN_ABROAD])
        _run(model)
        self.assertEqual([s for s, _, _ in model.tax_returns.results_for_year(2030)], ["ZZ", "ZY"])
        return zz.settled[(2030, cy.unique_id)][1], zy.settled[(2030, cy.unique_id)][1]

    def test_the_citizenship_system_is_passed_the_residence_tax(self):
        zz_inputs, zy_inputs = self._run()
        self.assertEqual(dict(zy_inputs.foreign_tax), {("ZZ", "wages"): 200.0})
        self.assertEqual(dict(zy_inputs.resourced), {})
        self.assertEqual(dict(zz_inputs.source_caps), {})

    def test_a_treaty_re_sources_the_citizenship_countrys_income(self):
        treaty = Treaty({"ZZ", "ZY"}, articles={"pension": {"source_cap_pct": 5}}, resourcing=Resourcing())
        zz_inputs, zy_inputs = self._run(treaty)
        self.assertEqual(dict(zy_inputs.foreign_tax), {("ZZ", "wages"): 200.0, ("ZZ", "pension"): 60.0})
        self.assertEqual(dict(zy_inputs.resourced), {"pension": 1_200.0})
        self.assertEqual(dict(zz_inputs.source_caps), {("ZY", "pension"): 5.0})


if __name__ == "__main__":
    unittest.main()
