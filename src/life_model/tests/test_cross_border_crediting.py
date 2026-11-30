# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which system credits which tax: the order of a citizen's departure year, source tax by month, the excluded
income's tax, and the citizenship country's tax on its own source income. Stub countries, strict checks, per-currency
conservation.

Rates are fixed: 2 ZYD per ZZD, 4 ZZD and 8 ZYD per USD, and for the third stub country ZX (a copy of ZY with the
currency ZXD) 2 ZXD per ZZD and 1 ZXD per ZYD. ZZ taxes residents 10% and a non-resident's ZZ pension 15%; ZY and ZX
tax residents 10% up to 10,000 and 30% above.

Worksheet
=========

**A citizen leaves in July** (:class:`TestACitizenLeavesInJuly`). Cy, a ZY citizen, moves from ZY to ZZ in July
2030 and earns 30,000 ZZD there from July. ZY taxes its citizens abroad, and both systems have a foreign tax credit.
ZY's citizen-abroad months credit ZZ's tax, so ZY runs after ZZ: ZZ 10% x 30,000 = **3,000 ZZD**; ZY on 60,000
ZYD of July-December wages, 1,000 + 30% x 50,000 = 16,000, all foreign-source, limit 16,000, credit 2 x 3,000 =
6,000: **10,000 ZYD**.

**Source tax by month** (:class:`TestSourceTaxByMonth`). Ann lives in ZY from January to June and in ZX from July.
A ZZ pension pays her 1,000 ZZD a month, 15% withheld (150 a month, 1,800 ZZD in the year), and a ZZ job pays
5,000 ZZD a month until she leaves ZY (it ends in June). ZY is passed the January-June share of the pension's
tax, 900 ZZD = **1,800 ZYD**, and ZX the July-December share, 900 ZZD = **1,800 ZXD** (not 3,600 each). ZY: income
2 x (30,000 + 6,000) = 72,000, tax 1,000 + 30% x 62,000 = 19,600, credit 1,800: **17,800 ZYD**. ZX: the pension's
6,000 ZZD = 12,000 ZXD, tax 1,000 + 30% x 2,000 = 1,600, the limit binds: credit 1,600, **0**. Credited in all:
3,400 of the 3,600 ZYD-equivalent paid.

**The excluded income's tax** (:class:`TestTheExcludedIncomesTax`). Cy, a ZY citizen, lives in ZZ all of 2030 and
earns 60,000 ZZD (120,000 ZYD); ZZ's tax is 6,000 ZZD (12,000 ZYD). With ZY's exclusion elected (limit 50,000
ZYD): ZY's tax stacks, (1,000 + 30% x 110,000) - (1,000 + 30% x 40,000) = 34,000 - 13,000 = 21,000 on the 70,000
left. The tax on the excluded 50/120 of the wages is not creditable: 12,000 x 70/120 = **7,000**, so ZY charges
**14,000 ZYD**. Without the election: tax 1,000 + 30% x 110,000 = 34,000, credit 12,000: **22,000 ZYD**.

**The citizenship country's own source income** (:class:`TestTheCitizenshipCountrysOwnSource`). Cy, a ZY citizen,
lives in ZZ; ZZ credits foreign tax; ZY taxes citizens abroad with its 1,000 ZYD personal credit and a foreign tax
credit. In 2031 Cy earns 30,000 ZZD of ZZ wages and a ZY pension of 12,000 ZYD (6,000 ZZD). ZZ: 3,600 ZZD before its
credit, its limit on the pension 3,600 x 6,000 / 36,000 = 600.

* *Under a treaty capping pensions at 5%, without re-sourcing:* ZZ credits the capped 5% x 6,000 = 300: **3,300
  ZZD**. ZY does not re-source its own pension: foreign income 60,000, limit 18,600 x 60/72 = 15,500, credit ZZ's
  3,000 ZZD on the wages (6,000 ZYD) plus 2030's 1,000 carried forward: **11,600 ZYD**.
* *With no treaty:* ZY is the pension's source country, so ZZ credits ZY's tax on it, figured first: ZY's 18,600
  after the personal credit, spread over 72,000 of income, 18,600 x 12/72 = 3,100 ZYD = 1,550 ZZD, at most the 600
  limit: **3,000 ZZD**. ZY: credit 6,000 + 1,000 = 7,000 as above, **11,600 ZYD**.

(2030: 5,000 ZZD of wages: ZZ 500; ZY 1,000 - 1,000 = 0, so ZZ's 1,000 ZYD carries forward.)
"""

import unittest
import warnings
from dataclasses import dataclass

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..checks import assert_conservation
from ..countries import Country, register_country, unregister_country
from ..countries.treaties import Treaty, register_treaty, unregister_treaty
from ..cross_border import ForeignIncomeExclusion, ForeignTaxCredit
from ..currency import Currency
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZY_PERSONAL_CREDIT, ZYTaxSystem
from .stub_countries.zz import ZZTaxSystem, zz_nonresident

#: The stub rates with ZX: 2 ZXD per ZZD, 1 per ZYD, 8 per USD.
FX3 = {
    "USD/ZZD": (4.0, {}),
    "USD/ZYD": (8.0, {}),
    "ZZD/ZYD": (2.0, {}),
    "USD/ZXD": (8.0, {}),
    "ZZD/ZXD": (2.0, {}),
    "ZYD/ZXD": (1.0, {}),
}


@dataclass(eq=False)
class ZXTaxSystem(ZYTaxSystem):
    """ZX: ZY's system in ZXD."""

    country = "ZX"
    currency = "ZXD"


def _register_zx(case) -> ZXTaxSystem:
    country = Country(code="ZX", name="Exland", currency=Currency("ZXD", "X$", 2), tax_system=ZXTaxSystem())
    register_country(country, test_only=True)
    case.addCleanup(unregister_country, "ZX")
    return country.tax_system


def _model(end_year: int = 2030, fx=None) -> LifeModel:
    return LifeModel(start_year=2030, end_year=end_year, seed=1, checks="strict", config=stub_fx_config(fx))


def _person(model, name, age, country, retirement_age=65, **kwargs) -> Person:
    spending = Spending(model, base_annual=0.0)
    return Person(Family(model), name, age, retirement_age, spending, country=country, **kwargs)


def _quiet(fn, *args):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return fn(*args)


def _step_to(model, year, month) -> None:
    while (model.year, model.month) < (year, month):
        _quiet(model.step)


def _checked(test, model) -> None:
    test.assertEqual(model.invariant_violations, [])
    assert_conservation(model, monthly=True)


class TestACitizenLeavesInJuly(unittest.TestCase):
    def test_the_citizenship_system_runs_after_the_new_residence_system(self):
        zz, zy = register_stub_countries(
            self,
            zz=ZZTaxSystem(foreign_tax_credit=ForeignTaxCredit()),
            zy=ZYTaxSystem(taxes_citizens_abroad=True, foreign_tax_credit=ForeignTaxCredit()),
        )
        model = _model()
        cy = _person(model, "Cy", 50, "ZY", citizenships=["ZY"])
        BankAccount(cy, company="ZY Bank", balance=100_000, interest_pct=0.0)
        _step_to(model, 2030, 7)
        cy.move(Jurisdiction("ZZ"))
        Job(cy, company="ZZ Works", salary=Salary(model, base_annual=60_000))
        _quiet(model.run)
        _checked(self, model)
        self.assertEqual([s for s, _, _ in model.tax_returns.results_for_year(2030)], ["ZZ", "ZY"])
        self.assertAlmostEqual(zz.settled[(2030, cy.unique_id)][0].total, 3_000.0, places=6)
        result, inputs = zy.settled[(2030, cy.unique_id)]
        self.assertAlmostEqual(sum(inputs.foreign_tax.values()), 6_000.0, places=6)
        self.assertAlmostEqual(result.income_tax_national, 16_000.0, places=6)
        self.assertAlmostEqual(result.foreign_tax_credit, 6_000.0, places=6)
        self.assertAlmostEqual(result.total, 10_000.0, places=6)


class TestSourceTaxByMonth(unittest.TestCase):
    def test_each_residence_system_is_passed_its_own_months_tax(self):
        nonresident = zz_nonresident(at_payment={"account", "pension"})
        zz, zy = register_stub_countries(self, zz=ZZTaxSystem(nonresident=nonresident), zy=ZYTaxSystem())
        zx = _register_zx(self)
        model = _model(fx=FX3)
        ann = _person(model, "Ann", 70, "ZY", 75, citizenships=["ZY"])
        BankAccount(ann, company="ZY Bank", balance=50_000, interest_pct=0.0)
        Pension(ann, company="ZZ Fund", vesting_years=0, benefit_annual=12_000, start_age=65, jurisdiction="ZZ")
        Job(ann, company="ZZ Works", salary=Salary(model, base_annual=60_000), end_year="2030-06", jurisdiction="ZZ")
        _step_to(model, 2030, 7)
        ann.move(Jurisdiction("ZX"))
        _quiet(model.run)
        _checked(self, model)
        self.assertAlmostEqual(zz.settled[(2030, ann.unique_id)][0].detail.nonresident_tax, 1_800.0, places=6)
        zy_result, zy_inputs = zy.settled[(2030, ann.unique_id)]
        self.assertAlmostEqual(sum(zy_inputs.foreign_tax.values()), 1_800.0, places=6)
        self.assertAlmostEqual(zy_result.detail.tax, 19_600.0, places=6)
        self.assertAlmostEqual(zy_result.total, 17_800.0, places=6)
        zx_result, zx_inputs = zx.settled[(2030, ann.unique_id)]
        self.assertAlmostEqual(sum(zx_inputs.foreign_tax.values()), 1_800.0, places=6)
        self.assertAlmostEqual(zx_result.detail.tax, 1_600.0, places=6)
        self.assertAlmostEqual(zx_result.foreign_tax_credit, 1_600.0, places=6)
        self.assertAlmostEqual(zx_result.total, 0.0, places=6)


class TestTheExcludedIncomesTax(unittest.TestCase):
    def _run(self, elect: bool):
        _zz, zy = register_stub_countries(
            self,
            zz=ZZTaxSystem(foreign_tax_credit=ForeignTaxCredit()),
            zy=ZYTaxSystem(
                taxes_citizens_abroad=True,
                foreign_tax_credit=ForeignTaxCredit(),
                foreign_income_exclusion=ForeignIncomeExclusion(50_000.0),
            ),
        )
        model = _model()
        cy = _person(model, "Cy", 40, "ZZ", citizenships=["ZY"])
        BankAccount(cy, company="ZZ Bank", balance=10_000, interest_pct=0.0)
        Job(cy, company="ZZ Works", salary=Salary(model, base_annual=60_000))
        if elect:
            cy.connect_country("ZY").elections["foreign_income_exclusion"] = True
        _quiet(model.run)
        _checked(self, model)
        return zy.settled[(2030, cy.unique_id)][0]

    def test_the_excluded_shares_foreign_tax_is_not_credited(self):
        result = self._run(elect=True)
        self.assertAlmostEqual(result.detail.excluded, 50_000.0, places=6)
        self.assertAlmostEqual(result.detail.tax, 21_000.0, places=6)
        self.assertAlmostEqual(result.foreign_tax_credit, 7_000.0, places=6)
        self.assertAlmostEqual(result.total, 14_000.0, places=6)

    def test_without_the_election_all_of_it_is(self):
        result = self._run(elect=False)
        self.assertAlmostEqual(result.detail.tax, 34_000.0, places=6)
        self.assertAlmostEqual(result.foreign_tax_credit, 12_000.0, places=6)
        self.assertAlmostEqual(result.total, 22_000.0, places=6)

    def test_creditable_by_income_and_credit_category(self):
        exclusion = ForeignIncomeExclusion(50_000.0)
        ftc = ForeignTaxCredit({"passive": {"dividends"}, "general": None})
        pairs = exclusion.creditable(
            [("wages", 12_000.0), ("general", 600.0), ("passive", 100.0)],
            {"wages": 120_000.0, "pension": 30_000.0, "dividends": 1_000.0},
            50_000.0,
            ftc.category_of,
        )
        # wages keep 70/120; "general" holds 150,000 of foreign income, 50,000 of it excluded: 600 x 100/150.
        self.assertEqual([(name, round(amount, 6)) for name, amount in pairs], [
            ("wages", 7_000.0), ("general", 400.0), ("passive", 100.0)
        ])  # fmt: skip


class TestTheCitizenshipCountrysOwnSource(unittest.TestCase):
    def _run(self, treaty: "Treaty | None"):
        zz, zy = register_stub_countries(
            self,
            zz=ZZTaxSystem(foreign_tax_credit=ForeignTaxCredit()),
            zy=ZYTaxSystem(
                taxes_citizens_abroad=True,
                personal_credit=ZY_PERSONAL_CREDIT,
                foreign_tax_credit=ForeignTaxCredit({"passive": {"dividends", "interest"}, "general": None}),
            ),
        )
        if treaty is not None:
            register_treaty(treaty, test_only=True)
            self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model(2031)
        cy = _person(model, "Cy", 64, "ZZ", 70, citizenships=["ZY"], birth="1966-01")
        BankAccount(cy, company="ZZ Bank", balance=10_000, interest_pct=0.0)
        Job(cy, company="ZZ One", salary=Salary(model, base_annual=5_000), end_year=2030)
        Job(cy, company="ZZ Two", salary=Salary(model, base_annual=30_000), start_year=2031)
        Pension(cy, company="ZY Fund", vesting_years=0, benefit_annual=12_000, start_age=65, jurisdiction="ZY")
        _quiet(model.run)
        _checked(self, model)
        return zz.settled[(2031, cy.unique_id)], zy.settled[(2031, cy.unique_id)][0]

    def test_a_treaty_cap_without_re_sourcing_is_credited_by_the_residence_system(self):
        (zz31, inputs), zy31 = self._run(Treaty({"ZZ", "ZY"}, articles={"pension": {"source_cap_pct": 5}}))
        self.assertEqual(dict(inputs.source_caps), {("ZY", "pension"): 5.0})
        self.assertAlmostEqual(zz31.foreign_tax_credit, 300.0, places=6)
        self.assertAlmostEqual(zz31.total, 3_300.0, places=6)
        self.assertAlmostEqual(zy31.foreign_tax_credit, 7_000.0, places=6)
        self.assertAlmostEqual(zy31.total, 11_600.0, places=6)

    def test_without_a_treaty_the_residence_system_credits_the_source_countrys_tax(self):
        (zz31, inputs), zy31 = self._run(None)
        self.assertEqual(dict(inputs.source_caps), {})
        self.assertAlmostEqual(inputs.foreign_tax[("ZY", "pension")], 1_550.0, places=6)
        self.assertAlmostEqual(zz31.foreign_tax_credit, 600.0, places=6)
        self.assertAlmostEqual(zz31.total, 3_000.0, places=6)
        self.assertAlmostEqual(zy31.foreign_tax_credit, 7_000.0, places=6)
        self.assertAlmostEqual(zy31.total, 11_600.0, places=6)


if __name__ == "__main__":
    unittest.main()
