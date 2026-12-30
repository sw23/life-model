# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Non-resident withholding and relief from double tax, as components and end to end with the stub countries, under
strict checks with per-currency conservation.

Rates are fixed at 2 ZYD per ZZD and 4 ZZD per USD, with no spread. ZZ taxes residents 10% and a non-resident's
ZZ-source pension 15%; ZY taxes residents 10% up to 10,000 ZYD and 30% above.

Worksheet
=========

**A ZY citizen lives in ZZ** (:class:`TestAZYCitizenLivesInZZ`). Cy (born 1966-01) is a ZY citizen living in ZZ. ZZ
credits foreign tax (one category); ZY taxes citizens abroad, has its 1,000 ZYD personal credit and a foreign tax
credit with a 1-year carryback and a 10-year carryforward. The ZZ-ZY treaty caps the source tax on pensions at 5% and
re-sources. Cy earns 5,000 ZZD in 2030 and 30,000 ZZD in 2031 from ZZ jobs; a ZY pension of 12,000 ZYD a year starts
in January 2031. ZZ runs first (residence), ZY second (citizenship).

* **2030.** ZZ: 10% x 5,000 = **500 ZZD**. ZY: wages 10,000 ZYD, tax 1,000, less the 1,000 personal credit = 0; the
  limit is 0, so ZZ's 500 ZZD (1,000 ZYD) is an excess: no earlier year's limit to carry it back to, so it carries
  forward. ZY **0**.
* **2031, ZZ.** Income 30,000 + 6,000 (the pension, 12,000 ZYD) = 36,000; tax **3,600**. The treaty-rate credit for
  ZY's tax on its pension: 5% x 6,000 = 300, within the limit 3,600 x 6,000 / 36,000 = 600: credit **300**, ZZ
  **3,300 ZZD**. ZZ's tax by source: wages 3,000; the pension 600 - 300 = 300.
* **2031, ZY.** Income 60,000 + 12,000 = 72,000; tax 1,000 + 30% x 62,000 = 19,600, less 1,000 = 18,600. Re-sourced,
  the pension is foreign-source too: foreign income 72,000, limit **18,600**. ZZ's tax: (3,000 + 300) x 2 = 6,600,
  credited in full, plus 2030's carryforward of 1,000 in the room left: credit **7,600**, ZY **11,000 ZYD**; nothing
  left to carry.
* **Without re-sourcing** (a treaty with the cap but no re-sourcing rule): ZZ still credits the capped 300, ZZ
  **3,300**; ZY's foreign income is the wages, 60,000, limit 18,600 x 60/72 = 15,500; credit 6,000 + 1,000 = 7,000: ZY
  **11,600** (the pension's ZZ tax beyond the cap is not credited).

**Withheld at payment** (:class:`TestWithholdingAtPayment`). Ann lives in ZY. A ZZ pension pays her 1,000 ZZD a month
and the ZZ public pension 100 ZZD a month (1% of 120,000 ZZD of covered earnings). ZZ withholds from both when paid,
at 15%, but the treaty caps a periodic pension at 10%: **100** a month from the pension and **15** from the public
pension, 1,380 ZZD in the year (paid from her ZYD bank: 200 and 30 ZYD a month), all of ZZ's final tax, so ZZ's balance
is 0. ZY: income 2 x 13,200 = 26,400 ZYD (the public pension at its gross), tax 1,000 + 30% x 16,400 = 5,920;
credit 2 x 1,380 = 2,760; ZY **3,160 ZYD**.
"""

import types
import unittest
import warnings

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..checks import assert_conservation
from ..countries.treaties import Article, Resourcing, Treaty, register_treaty, unregister_treaty
from ..cross_border import ForeignIncomeExclusion, ForeignTaxCredit, NonresidentWithholding
from ..insurance.public_pension import PublicPensionClaim
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZY_PERSONAL_CREDIT, ZYTaxSystem, zy_tax
from .stub_countries.zz import ZZ_PENSION, ZZTaxSystem, zz_nonresident


def _profile(carryovers=None, unused=None):
    return types.SimpleNamespace(foreign_tax_carryovers=carryovers or {}, foreign_tax_unused_limits=unused or {})


class TestTheForeignTaxCredit(unittest.TestCase):
    def setUp(self):
        self.ftc = ForeignTaxCredit({"passive": {"dividends", "interest"}, "general": None})

    def test_categories_limits_and_carryovers(self):
        profile = _profile(
            carryovers={"general": {2018: 50.0, 2025: 100.0}, "passive": {2024: 400.0}},
            unused={"general": {2029: 200.0}},
        )
        figures = self.ftc.figure(
            tax=3_000.0,
            income=30_000.0,
            foreign_income={"general": 10_000.0, "passive": 5_000.0},
            foreign_tax=self.ftc.by_category([("wages", 1_500.0), ("dividends", 200.0)]),
            profile=profile,
            year=2030,
        )
        general, passive = figures.category("general"), figures.category("passive")
        # general: limit 3,000 x 10/30 = 1,000; 1,500 paid: 1,000 credited, 500 excess, 200 back to 2029, 300 forward.
        self.assertEqual((general.limit, general.credit, general.excess), (1_000.0, 1_000.0, 500.0))
        self.assertEqual((general.carried_back, general.carried_forward, general.carryforward_used), (200.0, 300.0, 0))
        # passive: limit 500; 200 paid; 300 of room takes 300 of 2024's carryforward.
        self.assertEqual((passive.limit, passive.credit, passive.carryforward_used), (500.0, 200.0, 300.0))
        self.assertEqual((figures.credit, figures.carried_back), (1_500.0, 200.0))
        self.ftc.record(profile, 2030, figures)
        # 2018 is past the ten years; 2025's carryforward stays; 2030's excess is added; 2029's limit is used up.
        self.assertEqual(
            profile.foreign_tax_carryovers, {"general": {2025: 100.0, 2030: 300.0}, "passive": {2024: 100.0}}
        )
        self.assertEqual(profile.foreign_tax_unused_limits, {})

    def test_an_unused_limit_is_kept_for_a_later_carryback(self):
        profile = _profile()
        figures = self.ftc.figure(
            tax=1_000.0, income=10_000.0, foreign_income={"general": 10_000.0}, foreign_tax={"general": 400.0},
            profile=profile, year=2030,
        )  # fmt: skip
        self.ftc.record(profile, 2030, figures)
        self.assertEqual(profile.foreign_tax_unused_limits, {"general": {2030: 600.0}})
        self.assertEqual(profile.foreign_tax_carryovers, {})

    def test_the_categories_need_one_for_everything_else(self):
        with self.assertRaises(ValueError):
            ForeignTaxCredit({"passive": {"dividends"}})
        with self.assertRaises(ValueError):
            ForeignTaxCredit(limitation="overall")
        self.assertEqual(self.ftc.category_of("pension"), "general")
        self.assertEqual(self.ftc.category_of("interest"), "passive")
        self.assertEqual(self.ftc.category_of("passive"), "passive")


class TestTheForeignIncomeExclusion(unittest.TestCase):
    def test_a_prorated_limit_with_stacking(self):
        exclusion = ForeignIncomeExclusion(10_000.0)
        excluded = exclusion.excluded(30_000.0, 2030, months_abroad=6)
        self.assertEqual(excluded, 5_000.0)
        # 25,000 at ZY's rates less 5,000 at them: 5,500 - 500.
        self.assertEqual(exclusion.tax(zy_tax, 20_000.0, excluded), 5_000.0)
        self.assertEqual(ForeignIncomeExclusion(10_000.0, stacking=False).tax(zy_tax, 20_000.0, excluded), 4_000.0)
        self.assertEqual(ForeignIncomeExclusion(lambda year: 1_000.0 * (year - 2020)).limit_for(2030), 10_000.0)


class TestNonresidentWithholdingRates(unittest.TestCase):
    def test_the_treaty_caps_the_source_rate(self):
        register_stub_countries(self)
        component = NonresidentWithholding("ZZ", {"pension": 15.0, "public_pension": 15.0, "dividends": 25.0})
        self.assertEqual(component.rate_pct("pension", "ZY"), 15.0)
        register_treaty(
            Treaty({"ZZ", "ZY"}, articles={"pension": {"source_cap_pct": 10}, "public_pension": Article("residence")}),
            test_only=True,
        )
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        self.assertEqual(component.rate_pct("pension", "ZY"), 10.0)
        self.assertEqual(component.rate_pct("public_pension", "ZY"), 0.0)
        self.assertEqual(component.rate_pct("dividends", "ZY"), 25.0)
        self.assertEqual(component.rate_pct("wages", "ZY"), 0.0)
        with self.assertRaises(ValueError):
            NonresidentWithholding("ZZ", {"pension": 15.0}, at_payment={"bank"})


def _model(end_year: int) -> LifeModel:
    return LifeModel(start_year=2030, end_year=end_year, seed=1, checks="strict", config=stub_fx_config())


def _run(model) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()


class TestAZYCitizenLivesInZZ(unittest.TestCase):
    def _run(self, resourcing: bool):
        zz, zy = register_stub_countries(
            self,
            zz=ZZTaxSystem(foreign_tax_credit=ForeignTaxCredit()),
            zy=ZYTaxSystem(
                taxes_citizens_abroad=True,
                personal_credit=ZY_PERSONAL_CREDIT,
                foreign_tax_credit=ForeignTaxCredit({"passive": {"dividends", "interest"}, "general": None}),
            ),
        )
        treaty = Treaty(
            {"ZZ", "ZY"}, articles={"pension": {"source_cap_pct": 5}}, resourcing=Resourcing() if resourcing else None
        )
        register_treaty(treaty, test_only=True)
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model(2031)
        cy = Person(
            Family(model), "Cy", 64, 70, Spending(model, base_annual=0.0), country="ZZ", citizenships=["ZY"],
            birth="1966-01",
        )  # fmt: skip
        BankAccount(cy, company="ZZ Bank", balance=10_000, interest_pct=0.0)
        Job(cy, company="ZZ One", salary=Salary(model, base_annual=5_000), end_year=2030)
        Job(cy, company="ZZ Two", salary=Salary(model, base_annual=30_000), start_year=2031)
        Pension(cy, company="ZY Fund", vesting_years=0, benefit_annual=12_000, start_age=65, jurisdiction="ZY")
        _run(model)
        assert_conservation(model, monthly=True)
        self.assertEqual(model.invariant_violations, [])
        return zz, zy, cy

    def test_both_returns_with_re_sourcing_and_a_carryforward(self):
        zz, zy, cy = self._run(resourcing=True)
        zz30, zy30 = zz.settled[(2030, cy.unique_id)][0], zy.settled[(2030, cy.unique_id)][0]
        self.assertAlmostEqual(zz30.total, 500.0, places=6)
        self.assertAlmostEqual(zy30.income_tax_national, 1_000.0, places=6)
        self.assertAlmostEqual(zy30.total, 0.0, places=6)
        general = zy30.detail.credit_figures.category("general")
        self.assertAlmostEqual(general.carried_forward, 1_000.0, places=6)
        zz31, zz_inputs = zz.settled[(2031, cy.unique_id)]
        self.assertEqual(dict(zz_inputs.source_caps), {("ZY", "pension"): 5.0})
        self.assertAlmostEqual(zz31.income_tax_national, 3_600.0, places=6)
        self.assertAlmostEqual(zz31.foreign_tax_credit, 300.0, places=6)
        self.assertAlmostEqual(zz31.total, 3_300.0, places=6)
        self.assertEqual(
            {k: (round(i, 6), round(t, 6)) for k, (i, t) in zz31.taxed_by_source.items()},
            {("wages", "ZZ"): (30_000.0, 3_000.0), ("pension", "ZY"): (6_000.0, 300.0)},
        )
        zy31, zy_inputs = zy.settled[(2031, cy.unique_id)]
        self.assertAlmostEqual(zy_inputs.resourced["pension"], 12_000.0, places=6)
        self.assertAlmostEqual(sum(zy_inputs.foreign_tax.values()), 6_600.0, places=6)
        general = zy31.detail.credit_figures.category("general")
        self.assertAlmostEqual(general.limit, 18_600.0, places=6)
        self.assertAlmostEqual(general.carryforward_used, 1_000.0, places=6)
        self.assertAlmostEqual(zy31.foreign_tax_credit, 7_600.0, places=6)
        self.assertAlmostEqual(zy31.total, 11_000.0, places=6)
        self.assertEqual(cy.profile("ZY").foreign_tax_carryovers, {})
        self.assertEqual([s for s, _, _ in [*cy.model.tax_returns.results_for_year(2031)]], ["ZZ", "ZY"])

    def test_without_re_sourcing_zz_credits_only_the_capped_tax(self):
        zz, zy, cy = self._run(resourcing=False)
        zz31, zz_inputs = zz.settled[(2031, cy.unique_id)]
        self.assertEqual(dict(zz_inputs.source_caps), {("ZY", "pension"): 5.0})
        self.assertAlmostEqual(zz31.foreign_tax_credit, 300.0, places=6)
        self.assertAlmostEqual(zz31.total, 3_300.0, places=6)
        zy31 = zy.settled[(2031, cy.unique_id)][0]
        self.assertAlmostEqual(zy31.detail.credit_figures.category("general").limit, 15_500.0, places=6)
        self.assertAlmostEqual(zy31.foreign_tax_credit, 7_000.0, places=6)
        self.assertAlmostEqual(zy31.total, 11_600.0, places=6)


class TestWithholdingAtPayment(unittest.TestCase):
    def test_a_pension_and_a_public_pension_are_withheld_when_paid(self):
        nonresident = zz_nonresident(
            rates_pct={"pension": 15.0, "pension_lump_sum": 15.0, "public_pension": 15.0},
            at_payment={"account", "pension", "public_pension"},
        )
        zz, zy = register_stub_countries(
            self, zz=ZZTaxSystem(nonresident=nonresident), zy=ZYTaxSystem(taxes_public_pensions=True)
        )
        register_treaty(Treaty({"ZZ", "ZY"}, articles={"pension": {"source_cap_pct": 10}}), test_only=True)
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model(2030)
        ann = Person(Family(model), "Ann", 70, 65, Spending(model, base_annual=0.0), country="ZY")
        BankAccount(ann, company="ZY Bank", balance=10_000, interest_pct=0.0)
        Pension(ann, company="ZZ Fund", vesting_years=0, benefit_annual=12_000, jurisdiction="ZZ")
        ZZ_PENSION.record_for(ann).add(120_000.0, 2010)
        PublicPensionClaim(ann, "zz_pension", claim_age=65)
        _run(model)
        assert_conservation(model, monthly=True)
        frame = model.ledger.to_frame()
        withheld = frame[frame.cause == "ZZ non-resident tax withheld"]
        self.assertEqual(sorted(set(withheld.amount.round(6))), [30.0, 200.0])  # from her ZYD bank
        self.assertEqual(set(withheld.currency), {"ZYD"})
        self.assertEqual(len(withheld), 24)
        self.assertEqual(set(withheld.kind), {"tax"})
        self.assertEqual(set(withheld.sink), {"ZZ: revenue"})
        self.assertAlmostEqual(ann.profile("ZZ").withheld[2030], 1_380.0, places=6)
        result = zz.settled[(2030, ann.unique_id)][0]
        self.assertAlmostEqual(result.detail.nonresident_tax, 1_380.0, places=6)
        self.assertAlmostEqual(result.balance_due, 0.0, places=6)
        zy_result = zy.settled[(2030, ann.unique_id)][0]
        self.assertAlmostEqual(zy_result.income_tax_national, 5_920.0, places=6)
        self.assertAlmostEqual(zy_result.foreign_tax_credit, 2_760.0, places=6)
        self.assertAlmostEqual(zy_result.total, 3_160.0, places=6)


class TestPayrollContributionsInThePaysCurrency(unittest.TestCase):
    def test_a_contribution_from_pay_in_another_currency_is_converted_from_it(self):
        """A ZZ job paying 48,000 USD a year withholds the 5% ZZ pension contribution from the pay, in USD: 2,400 USD
        in the neutral ``Payroll Contributions`` (the reporting currency is USD), not 2,400 read as ZZD."""
        from ..countries.us.payroll_deductions import PayrollDeductions

        register_stub_countries(self)
        model = _model(2030)
        pat = Person(Family(model), "Pat", 40, 65, Spending(model, base_annual=0.0), country="ZZ")
        BankAccount(pat, company="ZZ Bank", balance=0.0, interest_pct=0.0)
        Job(
            pat,
            company="ZZ Works",
            salary=Salary(model, base_annual=48_000),
            payroll=PayrollDeductions(withholding="w4_default"),
            currency="USD",
        )
        _run(model)
        self.assertEqual(model.reporting_currency, "USD")
        self.assertAlmostEqual(model.payroll_withheld[2030], 2_400.0, places=6)


if __name__ == "__main__":
    unittest.main()
