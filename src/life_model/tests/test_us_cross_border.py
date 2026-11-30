# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. side of cross-border tax, against the stub country ZY (and ZZ) with a stub U.S.-ZY treaty: connections,
the dual-status return, non-resident aliens and FICA. Strict checks and per-currency conservation; the tax year is
2026 (published U.S. parameters: single brackets 10% to $12,400, 12% to $50,400, 22% to $105,700; FICA 6.2% to the
$184,500 wage base and 1.45%).

Rates are fixed: 8 ZYD and 4 ZZD per USD. The stub treaty caps a periodic pension and dividends at 15% at source and
re-sources.

Worksheet
=========

**A U.S. citizen lives in ZY** (:class:`TestAUSCitizenInZY`). Sam (born 1966-01, single), a U.S. citizen, lives in ZY
all of 2026. A ZY job pays 1,200,000 ZYD ($150,000); a U.S. brokerage account of $50,000 pays a 4% qualified dividend
($500 a quarter, $2,000); he takes $12,000 from a U.S. traditional IRA in June; a ZY pension pays 12,000 ZYD ($1,500).
ZY credits foreign tax by category (passive: dividends and interest); ZY runs first (residence), the U.S. second
(citizen abroad).

* **ZY**: income 1,200,000 + 16,000 + 96,000 + 12,000 = 1,324,000 ZYD; tax 1,000 + 30% x 1,314,000 = 395,200. The
  U.S. tax on its own source income at the treaty's 15% cap: dividends 2,400 (limit 395,200 x 16/1,324 = 4,775.83),
  the IRA 14,400 (limit 28,654.98): credit 16,800, ZY **378,400 ZYD**. Its tax by source after the credit: wages
  358,187.31, the ZY pension 3,581.87, dividends 4,775.83 - 2,400 = 2,375.83, the IRA 28,654.98 - 14,400 =
  14,254.98.
* **U.S., Form 1116**: income 150,000 + 12,000 + 1,500 + 2,000 = 165,500; less the 16,100 standard deduction:
  149,400, of which 2,000 qualified dividends. Tax 1,240 + 4,560 + 22% x 55,300 + 24% x 41,700 = **27,974** on the
  ordinary 147,400, plus 15% x 2,000 = 300: **28,274**. The treaty re-sources the dividend and the IRA, so all
  income is foreign-source: general (wages, pensions) 150,000 + 1,500 + 12,000 = 163,500, passive 2,000. Limits
  28,274 x 163,500 / 165,500 = 27,932.32 and 28,274 x 2,000 / 165,500 = 341.68. ZY's tax in dollars: general
  (358,187.31 + 3,581.87 + 14,254.98) / 8 = 47,003.02, credit 27,932.32, **19,070.70 carried forward**; passive
  2,375.83 / 8 = 296.98, all credited, 44.70 of the limit unused (kept for a carryback). Credit **28,229.30**, U.S.
  tax **$44.70**. No FICA: the ZY job is a foreign employer's.
* **U.S., Form 2555 instead**: the $132,900 limit (2026, twelve months abroad) excludes 132,900 of the wages. Income
  165,500 - 132,900 = 32,600, taxable 16,500 (14,500 ordinary). Stacked: tax(14,500 + 132,900) - tax(132,900) =
  27,974 - 24,494 = **3,480**, plus 300 on the dividends: **3,780**. The wage tax on the excluded 132,900/150,000 is
  not creditable: general (44,773.41 x 17,100/150,000 + 447.73 + 1,781.87) = 7,333.78 against a limit of 3,780 x
  30,600 / 32,600 = 3,548.10; passive 296.98 against 231.90. Credit 3,780: U.S. tax **0**.
* **Leaving in July** (:meth:`TestAUSCitizenInZY.test_a_citizen_leaving_in_july_credits_the_new_residence_tax`):
  Al earns $60,000 a year in Texas until June, then 240,000 ZYD a year in ZY. ZY: 120,000 ZYD, 1,000 + 30% x 110,000
  = 34,000 ZYD ($4,250). The U.S. runs after ZY (its months abroad credit ZY's tax): income 30,000 + 15,000 = 45,000,
  taxable 28,900, tax 1,240 + 12% x 16,500 = 3,220; limit 3,220 x 15/45 = 1,073.33, all credited (4,250 paid): income
  tax **2,146.67**, FICA 7.65% x 30,000 = 2,295.
* **An IRA contribution with every wage excluded** (a 480,000 ZYD, $60,000, job) is over the U.S.-taxable
  compensation (0) and is returned.

**A ZY citizen moves to the U.S. in July** (:class:`TestAZYCitizenMovesToTheUSInJuly`). Zoe, a ZY citizen, lives in ZY
until June 2026 and in Texas from July. A ZY job pays 72,000 ZYD a year until June, a U.S. job $120,000 a year from
July. A U.S. pension pays her $1,000 a month and a ZY pension 1,000 ZYD a month, all year. ZY runs first (resident
from January), the U.S. second (resident from July): a dual-status year.

* **U.S., the non-resident months** (January-June): only U.S.-source income is taxed. The U.S. pension is FDAP income,
  30% capped by the treaty at 15%: 15% x 6,000 = **$900**, withheld by the plan as it pays ($150 a month) and credited
  as federal withholding. The ZY wages and pension are foreign-source: not taxed.
* **U.S., the resident months** (July-December), at graduated rates: wages 60,000 + U.S. pension 6,000 + the ZY pension
  6,000 ZYD / 8 = 750: **66,750**. No standard deduction on a dual-status return: taxable 66,750. Tax 1,240 + 12% x
  38,000 + 22% x 16,350 = 1,240 + 4,560 + 3,597 = **9,397**. Federal tax 9,397 + 900 = **10,297**; FICA on the U.S.
  wages 6.2% x 60,000 + 1.45% x 60,000 = 3,720 + 870 = **4,590**; total **$14,887**, $900 of it withheld.
* **ZY** (January-June, worldwide): wages 36,000 + ZY pension 6,000 + the U.S. pension 6,000 x 8 = 48,000: 90,000 ZYD;
  tax 1,000 + 30% x 80,000 = 25,000. The U.S. tax on the pension, 900 x 8 = 7,200, is credited (limit 25,000 -
  tax(42,000) = 25,000 - 10,600 = 14,400): **17,800 ZYD**.

**FICA on a foreign employer's wages** (:class:`TestFicaCoverage`). Alex, a U.S. citizen in Texas, works for a ZZ
employer for 400,000 ZZD a year ($100,000): no FICA (it was $7,650 = 7.65% of $100,000 before; the job is a foreign
employer's). A U.S. job paying $100,000 has FICA of $7,650; so does the ZZ job when the ZZ employer is a foreign
affiliate under a §3121(l) agreement. A U.S. citizen living in ZY on a U.S. job pays FICA ($7,650), unless the
totalization agreement assigns coverage to the country of residence: then none.

**A non-resident alien's FDAP income** (:class:`TestANonresidentAliensFDAP`). Ann, a ZY citizen living in ZY, holds a
U.S. brokerage account of $100,000 paying a 2% dividend (about $2,000, paid quarterly and reinvested) and a U.S. bank
account: 30% of the dividends (about **$600**), or 15% under the treaty; the bank interest is exempt. Social Security paid to a non-resident alien
bears 30% of 85%, 25.5%: $10,000 bears **$2,550**, and nothing where the treaty gives the benefit to the residence
country.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.pension import Pension
from ..account.roth_IRA import RothIRA
from ..account.traditional_IRA import TraditionalIRA
from ..checks import assert_conservation
from ..countries.treaties import Article, Resourcing, Treaty, register_treaty, unregister_treaty
from ..countries.us.cross_border import US_NONRESIDENT, joint_filing_allowed, us_kinds
from ..countries.us.filing_unit import us_filing_units
from ..cross_border import ForeignTaxCredit, SeenEntry
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..public_pension import Totalization
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import CITIZEN_ABROAD, NONRESIDENT, RESIDENT
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZYTaxSystem

#: The stub U.S.-ZY treaty: periodic pensions and dividends capped at 15% at source, with re-sourcing.
US_ZY_ARTICLES = {"pension": {"source_cap_pct": 15}, "dividends": {"source_cap_pct": 15}}


def register_us_zy_treaty(case, **kwargs) -> Treaty:
    """Register the stub U.S.-ZY treaty for ``case`` (its articles, re-sourcing, and ``kwargs``)."""
    kwargs.setdefault("articles", US_ZY_ARTICLES)
    kwargs.setdefault("resourcing", Resourcing())
    treaty = register_treaty(Treaty({"US", "ZY"}, **kwargs), test_only=True)
    case.addCleanup(unregister_treaty, "US", "ZY")
    return treaty


def _model(start: int = 2026, end: int = 2026) -> LifeModel:
    return LifeModel(start_year=start, end_year=end, seed=1, checks="strict", config=stub_fx_config())


def _person(model, name, age=50, retirement_age=65, **kwargs) -> Person:
    return Person(Family(model), name, age, retirement_age, Spending(model, base_annual=0.0), **kwargs)


def _run(test, model) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()
    test.assertEqual(model.invariant_violations, [])
    assert_conservation(model, monthly=True)


class TestConnections(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.model = _model()

    def test_a_us_person_abroad_is_a_citizen_abroad_and_others_are_resident_by_month(self):
        abroad = _person(self.model, "Al", country="ZY", citizenships=["US"])
        mover = _person(
            self.model, "Bea", country="ZY", citizenships=["ZY"], residency=[("2026-07", Jurisdiction("US", "TX"))]
        )
        self.assertEqual(set(us_kinds(abroad, 2026)), {CITIZEN_ABROAD})
        self.assertEqual(us_kinds(mover, 2026), [NONRESIDENT] * 6 + [RESIDENT] * 6)

    def _couple(self, elect: bool):
        al = _person(self.model, "Al", state="TX")
        bea = Person(
            al.family, "Bea", 50, 65, Spending(self.model, base_annual=0.0), country="ZY", citizenships=["ZY"],
            residency=[("2026-07", Jurisdiction("US", "TX"))],
        )  # fmt: skip
        al.get_married(bea)
        if elect:
            bea.connect_country("US").elections["us_joint_election"] = True
        return al, bea, us_filing_units(al.family.members, 2026, al.family)

    def test_a_couple_with_a_nonresident_spouse_files_separately(self):
        al, bea, units = self._couple(elect=False)
        self.assertFalse(joint_filing_allowed(al, bea, 2026))
        self.assertEqual([u.kind for u in units], ["married_filing_separately"] * 2)
        self.assertTrue(units[1].state.abroad.dual_status)

    def test_the_joint_election_makes_the_spouse_a_us_person_for_the_year(self):
        _al, bea, units = self._couple(elect=True)
        self.assertEqual(us_kinds(bea, 2026), [CITIZEN_ABROAD] * 6 + [RESIDENT] * 6)
        self.assertEqual([u.kind for u in units], ["married_filing_jointly"])
        self.assertFalse(units[0].state.abroad.dual_status)


class TestAZYCitizenMovesToTheUSInJuly(unittest.TestCase):
    def test_the_dual_status_return_and_fdap_before_arrival(self):
        _, zy = register_stub_countries(self, zy=ZYTaxSystem())
        register_us_zy_treaty(self)
        model = _model()
        zoe = _person(
            model, "Zoe", country="ZY", citizenships=["ZY"], residency=[("2026-07", Jurisdiction("US", "TX"))]
        )
        BankAccount(zoe, company="ZY Bank", balance=100_000, interest_pct=0.0)
        BankAccount(zoe, company="US Bank", balance=10_000, interest_pct=0.0, jurisdiction="US", currency="USD")
        Job(zoe, company="ZY Works", salary=Salary(model, base_annual=72_000), end_year="2026-06")
        Job(
            zoe, company="US Works", salary=Salary(model, base_annual=120_000), start_year="2026-07",
            jurisdiction="US", currency="USD",
        )  # fmt: skip
        Pension(zoe, company="US Plan", vesting_years=0, benefit_annual=12_000, start_age=50, jurisdiction="US",
                currency="USD")  # fmt: skip
        Pension(zoe, company="ZY Plan", vesting_years=0, benefit_annual=12_000, start_age=50, jurisdiction="ZY")
        _run(self, model)
        us = model.tax_returns[(2026, zoe.unique_id)]
        self.assertEqual(us.filing_status, "SINGLE")
        self.assertAlmostEqual(us.total_income, 66_750.0, places=6)
        self.assertEqual(us.standard_deduction, 0.0)
        self.assertAlmostEqual(us.taxable_income, 66_750.0, places=6)
        self.assertAlmostEqual(us.ordinary_tax, 9_397.0, places=6)
        self.assertAlmostEqual(us.penalties["nonresident_alien_tax"], 900.0, places=6)
        self.assertAlmostEqual(us.federal_tax, 10_297.0, places=6)
        self.assertAlmostEqual(us.social_security_tax + us.medicare_tax, 4_590.0, places=6)
        self.assertAlmostEqual(us.total_tax, 14_887.0, places=6)
        self.assertAlmostEqual(us.federal_income_tax_withheld, 900.0, places=6)
        frame = model.ledger.to_frame()
        withheld = frame[frame.cause == "U.S. nonresident alien tax withheld"]
        self.assertEqual(sorted(set(withheld.month)), list(range(1, 7)))
        # Paid from her ZYD bank (drawn first): $150 a month at 8 ZYD.
        self.assertEqual(set(withheld.currency), {"ZYD"})
        self.assertAlmostEqual(withheld.amount.sum(), 7_200.0, places=6)
        result, inputs = zy.settled[(2026, zoe.unique_id)]
        self.assertEqual(dict(inputs.foreign_tax), {("US", "pension"): 7_200.0})
        self.assertAlmostEqual(result.income_tax_national, 25_000.0, places=6)
        self.assertAlmostEqual(result.foreign_tax_credit, 7_200.0, places=6)
        self.assertAlmostEqual(result.total, 17_800.0, places=6)


class TestAUSCitizenInZY(unittest.TestCase):
    def _run(self, *, feie: bool = False, roth: bool = False, wages: float = 1_200_000):
        _, zy = register_stub_countries(
            self,
            zy=ZYTaxSystem(
                foreign_tax_credit=ForeignTaxCredit({"passive": {"dividends", "interest"}, "general": None})
            ),
        )
        register_us_zy_treaty(self)
        model = _model()
        sam = _person(model, "Sam", 60, 67, country="ZY", citizenships=["US"], birth="1966-01")
        BankAccount(sam, company="ZY Bank", balance=500_000, interest_pct=0.0)
        BankAccount(sam, company="US Bank", balance=10_000, interest_pct=0.0, jurisdiction="US", currency="USD")
        Job(sam, company="ZY Works", salary=Salary(model, base_annual=wages))
        BrokerageAccount(
            sam, company="US Broker", lots=[Lot(50_000, 50_000, "2020-01")], growth_pct=0.0, dividend_yield_pct=4.0,
            jurisdiction="US", currency="USD",
        )  # fmt: skip
        TraditionalIRA(owner=sam, balance=100_000, growth_pct=0, jurisdiction="US", currency="USD")
        Pension(sam, company="ZY Plan", vesting_years=0, benefit_annual=12_000, start_age=50, jurisdiction="ZY")
        account = RothIRA(owner=sam, balance=0, growth_pct=0, jurisdiction="US", currency="USD") if roth else None
        if feie:
            sam.connect_country("US").elections["feie"] = True
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            sam.withdraw_from_traditional_iras(96_000)  # $12,000, asked for in the bank's ZYD
            if account is not None:
                account.contribute(7_000)
        _run(self, model)
        return model, sam, zy, account

    def test_form_1116_with_re_sourcing(self):
        model, sam, zy, _ = self._run()
        result, inputs = zy.settled[(2026, sam.unique_id)]
        self.assertEqual(dict(inputs.source_caps), {("US", "pension"): 15.0, ("US", "dividends"): 15.0})
        self.assertAlmostEqual(result.income_tax_national, 395_200.0, places=6)
        self.assertAlmostEqual(result.foreign_tax_credit, 16_800.0, places=6)
        self.assertAlmostEqual(result.total, 378_400.0, places=6)
        us = model.tax_returns[(2026, sam.unique_id)]
        self.assertAlmostEqual(us.total_income, 165_500.0, places=6)
        self.assertAlmostEqual(us.taxable_income, 149_400.0, places=6)
        self.assertAlmostEqual(us.ordinary_tax, 27_974.0, places=6)
        self.assertAlmostEqual(us.preferential_tax, 300.0, places=6)
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], 28_229.30, places=2)
        self.assertAlmostEqual(us.federal_tax, 44.70, places=2)
        self.assertEqual((us.social_security_tax, us.medicare_tax, us.state_tax), (0.0, 0.0, 0.0))
        profile = sam.profile("US")
        self.assertEqual(set(profile.foreign_tax_carryovers), {"general"})
        self.assertAlmostEqual(profile.foreign_tax_carryovers["general"][2026], 19_070.70, places=2)
        self.assertAlmostEqual(profile.foreign_tax_unused_limits["passive"][2026], 44.70, places=2)

    def test_the_foreign_earned_income_exclusion_instead(self):
        model, sam, _zy, _ = self._run(feie=True)
        us = model.tax_returns[(2026, sam.unique_id)]
        self.assertAlmostEqual(us.total_income, 32_600.0, places=6)
        self.assertAlmostEqual(us.taxable_income, 16_500.0, places=6)
        self.assertAlmostEqual(us.ordinary_tax, 3_480.0, places=6)
        self.assertAlmostEqual(us.preferential_tax, 300.0, places=6)
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], 3_780.0, places=6)
        self.assertAlmostEqual(us.federal_tax, 0.0, places=6)
        carried = sam.profile("US").foreign_tax_carryovers
        self.assertAlmostEqual(carried["general"][2026], 7_333.78 - 3_548.10, places=1)
        self.assertAlmostEqual(carried["passive"][2026], 296.98 - 231.90, places=1)

    def test_a_citizen_leaving_in_july_credits_the_new_residence_tax(self):
        _, zy = register_stub_countries(self, zy=ZYTaxSystem(foreign_tax_credit=ForeignTaxCredit()))
        register_us_zy_treaty(self)
        model = _model()
        al = _person(model, "Al", 40, state="TX", residency=[("2026-07", Jurisdiction("ZY"))])
        BankAccount(al, company="US Bank", balance=50_000, interest_pct=0.0)
        Job(al, company="US Works", salary=Salary(model, base_annual=60_000), end_year="2026-06")
        Job(al, company="ZY Works", salary=Salary(model, base_annual=240_000), start_year="2026-07", jurisdiction="ZY")
        _run(self, model)
        self.assertAlmostEqual(zy.settled[(2026, al.unique_id)][0].total, 34_000.0, places=6)
        us = model.tax_returns[(2026, al.unique_id)]
        self.assertAlmostEqual(us.ordinary_tax, 3_220.0, places=6)
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], 3_220.0 / 3, places=6)
        self.assertAlmostEqual(us.federal_tax, 3_220.0 * 2 / 3, places=6)
        self.assertAlmostEqual(us.social_security_tax + us.medicare_tax, 2_295.0, places=6)

    def test_an_ira_contribution_needs_us_taxable_compensation(self):
        model, _sam, _zy, roth = self._run(feie=True, roth=True, wages=480_000)
        self.assertEqual(roth.balance, 0.0)
        frame = model.ledger.to_frame()
        returned = frame[frame.cause == "excess Roth IRA contribution returned (MAGI over the limit)"]
        out = returned[(returned.kind == "withdrawal") & (returned.currency == "USD")]
        self.assertAlmostEqual(out.amount.sum(), 7_000.0, places=6)


class TestFicaCoverage(unittest.TestCase):
    def _fica(self, *, job_country="ZZ", lives="TX", treaty=None, affiliates=()):
        register_stub_countries(self)
        if treaty is not None:
            register_us_zy_treaty(self, totalization=treaty)
        model = _model()
        kwargs = {"state": lives} if lives == "TX" else {"country": lives, "citizenships": ["US"]}
        alex = _person(model, "Alex", 40, **kwargs)
        BankAccount(alex, company="USD Bank", balance=50_000, interest_pct=0.0)
        if affiliates:
            alex.connect_country("US").elections["section_3121l_affiliates"] = list(affiliates)
        salary = 400_000 if job_country == "ZZ" else 100_000
        Job(alex, company="Works", salary=Salary(model, base_annual=salary), jurisdiction=job_country)
        _run(self, model)
        tax_return = model.tax_returns[(2026, alex.unique_id)]
        return tax_return.social_security_tax + tax_return.medicare_tax

    def test_a_foreign_employers_wages_bear_no_fica(self):
        self.assertAlmostEqual(self._fica(), 0.0, places=6)

    def test_a_us_employers_wages_do(self):
        self.assertAlmostEqual(self._fica(job_country="US"), 7_650.0, places=6)

    def test_a_section_3121l_affiliate_brings_its_wages_under_fica(self):
        self.assertAlmostEqual(self._fica(affiliates=("ZZ",)), 7_650.0, places=6)

    def test_a_us_job_abroad_is_covered_unless_the_totalization_agreement_says_residence(self):
        self.assertAlmostEqual(self._fica(job_country="US", lives="ZY"), 7_650.0, places=6)
        self.doCleanups()
        coverage = Totalization(coverage="residence")
        self.assertAlmostEqual(self._fica(job_country="US", lives="ZY", treaty=coverage), 0.0, places=6)


class TestANonresidentAliensFDAP(unittest.TestCase):
    def _dividend_tax(self, treaty: bool) -> float:
        register_stub_countries(self)
        if treaty:
            register_us_zy_treaty(self)
        model = _model()
        ann = _person(model, "Ann", country="ZY", citizenships=["ZY"])
        BankAccount(ann, company="ZY Bank", balance=50_000, interest_pct=0.0)
        BankAccount(ann, company="US Bank", balance=50_000, interest_pct=2.0, jurisdiction="US", currency="USD")
        BrokerageAccount(
            ann, company="US Broker", lots=[Lot(100_000, 100_000, "2020-01")], growth_pct=2.0, dividend_yield_pct=2.0,
            jurisdiction="US", currency="USD",
        )  # fmt: skip
        _run(self, model)
        tax_return = model.tax_returns[(2026, ann.unique_id)]
        self.assertEqual(tax_return.taxable_income, 0.0)
        frame = model.ledger.to_frame()
        dividends = frame[frame.kind == "dividend"].amount.sum()
        self.assertAlmostEqual(dividends, 2_000.0, delta=25.0)  # 2% a year, paid quarterly and reinvested
        return tax_return.penalties.get("nonresident_alien_tax", 0.0) / dividends

    def test_dividends_bear_30_percent_or_the_treaty_cap_and_interest_is_exempt(self):
        self.assertAlmostEqual(self._dividend_tax(treaty=False), 0.30, places=9)
        self.doCleanups()
        self.assertAlmostEqual(self._dividend_tax(treaty=True), 0.15, places=9)

    def test_social_security_bears_30_percent_of_85_percent(self):
        register_stub_countries(self)
        model = _model()
        ann = _person(model, "Ann", 70, country="ZY", citizenships=["ZY"])
        entry = IncomeEntry(IncomeType.SS_BENEFIT, 0.0, gross=10_000.0, month=3, source_country="US")
        seen = [(SeenEntry(entry, 3, NONRESIDENT, "public_pension"), 10_000.0)]
        self.assertAlmostEqual(US_NONRESIDENT.tax_on(seen, ann, 2026).total, 2_550.0, places=6)
        register_us_zy_treaty(self, articles={"public_pension": Article("residence")})
        self.assertEqual(US_NONRESIDENT.tax_on(seen, ann, 2026).total, 0.0)


if __name__ == "__main__":
    unittest.main()
