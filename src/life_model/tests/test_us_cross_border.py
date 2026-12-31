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
  income is foreign-source, but re-sourced income has its own limit for each treaty and category (IRC §904(d)(6),
  Treas. Reg. §1.904-4(k)): general (the wages and the ZY pension) 151,500, the ZY-treaty general (the IRA) 12,000,
  the ZY-treaty passive (the dividend) 2,000. Limits 28,274 x 151,500 / 165,500 = 25,882.24, 28,274 x 12,000 /
  165,500 = 2,050.08 and 28,274 x 2,000 / 165,500 = 341.68. ZY's tax in dollars: general (358,187.31 + 3,581.87) / 8
  = 45,221.15, credit 25,882.24, **19,338.91 carried forward**; on the IRA 14,254.98 / 8 = 1,781.87, all credited,
  268.21 of its limit unused; on the dividend 2,375.83 / 8 = 296.98, all credited, 44.70 unused (both kept for a
  carryback). Credit **27,961.09**, U.S. tax **$312.91**: the excess ZY tax on the wages does not shelter the
  re-sourced income. No FICA: the ZY job is a foreign employer's.
* **The minimum tax credit** (Forms 6251 and 8801). Tentative minimum tax: 165,500 less the $90,100 exemption = 75,400;
  26% x 73,400 + 15% x 2,000 = 19,384. The foreign tax credit against it: the limits 19,384 x 151,500 / 165,500 =
  17,744.26, 1,405.51 on the IRA and 234.25 on the dividend, all below ZY's tax: 19,384, so line 9 is 0. A credit of
  $5,000 carried in is allowed up to the regular tax after its foreign tax credit, 28,274 - 27,961.09 = **312.91**,
  less 0. With a held incentive option's spread of $200,000 instead: 275,400 of excess, 28% x 273,400 - 4,890 + 300 =
  71,962 of tentative minimum tax, 43,688 over the regular tax; ZY's tax is within every limit, 45,221.15 + 1,781.87 +
  296.98 = 47,300.00: line 9 is **24,662.00**, the AMT 24,662.00 - 312.91 = **24,349.09**. On exclusion items it is
  0 - 312.91, none, so all of the AMT is a credit for later years.
* **U.S., Form 2555 instead**: the $132,900 limit (2026, twelve months abroad) excludes 132,900 of the wages. Income
  165,500 - 132,900 = 32,600, taxable 16,500 (14,500 ordinary). Stacked: tax(14,500 + 132,900) - tax(132,900) =
  27,974 - 24,494 = **3,480**, plus 300 on the dividends: **3,780**. The wage tax on the excluded 132,900/150,000 is
  not creditable: general 44,773.41 x 17,100/150,000 + 447.73 = 5,551.90 against a limit of 3,780 x 18,600 / 32,600
  = 2,156.69; the IRA's 1,781.87 against 3,780 x 12,000 / 32,600 = 1,391.41; the dividend's 296.98 against 231.90.
  Credit 3,780: U.S. tax **0**.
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

**A ZYD mortgage paid off after ZYD weakened** (:class:`TestAZYDMortgagePayoff`). Mia, a U.S. citizen living in ZY,
borrowed 800,000 ZYD in January 2025 at 0% for 30 years ($100,000 at 8 ZYD per dollar). After eleven payments she
owes 800,000 - 11 x 2,222.22 = 775,555.56 ZYD, and pays it off in January 2026; the dollar buys 10 ZYD all of 2026.
The repayment costs 775,555.56 / 10 = 77,555.56 dollars for a debt worth 775,555.56 / 8 = 96,944.44 when borrowed: a
gain of **$19,388.89**, ordinary (passive) income: a personal loan is outside §988 (§988(e)(1)), so it is taxed in
full (§61). Her ZY job pays 480,000 ZYD ($48,000); ZY taxes it 1,000 + 30% x 470,000 = 142,000 ZYD ($14,200) and
not the gain. U.S.: 48,000 + 19,388.89 =
67,388.89, taxable 51,288.89, tax 1,240 + 4,560 + 22% x 888.89 = **5,995.56**; the general limit 5,995.56 x 48,000 /
67,388.89 = 4,270.54 is credited, nothing against the passive gain: U.S. tax **$1,725.02** (the gain's share). Had
the ZYD strengthened, the loss would not be deductible (§165(c)); a small gain is taxed too.

**Foreign accounts of a U.S. person** (:class:`TestForeignAccounts`):

* A ZY fund account of 80,000 ZYD ($10,000) growing 10% with no dividends: the 2026 mark-to-market inclusion is its
  gain, 8,000 ZYD = **$1,000**, ordinary; a 20% fall in 2027 (value 70,400 ZYD, $1,200 below its basis) is a loss of
  $2,200, allowed only up to the $1,000 included before: **-$1,000**.
* A ZZ savings account (``zz_tfsa``, no treaty recognizes it) of 10,000 ZZD growing 10%: the year's growth, 1,000 ZZD
  = **$250**, is ordinary income each year (the U.S. default).
* A ``zy_rrsp`` (contributions deducted in ZY) of 80,000 ZYD of contributions, under a treaty the U.S. defers: an
  8,000 ZYD ($1,000) withdrawal comes out of the contributions (basis first). For a U.S. citizen it is free (the U.S.
  never deducted them); for a ZY citizen living in the U.S. it is **$1,000** of income (IRC §72(w): the contributions
  were made from pay no country taxed).

**A U.S. citizen dies abroad** (:class:`TestAUSCitizenDiesAbroad`). Dee, a U.S. citizen living in ZY, dies in June
2026 holding a ZY bank account of 80,000,000 ZYD and a U.S. brokerage account of $8,000,000; her heir is not a
spouse. The dollar buys 10 ZYD in June (8 otherwise), so the worldwide estate is 80,000,000 / 10 + 8,000,000 =
**$16,000,000** (at 8 it would be $18,000,000). Above the $15,000,000 exemption: 40% x 1,000,000 = **$400,000**,
paid in ZYD (4,000,000 ZYD). ZY's probate takes 1.5% of the ZY part, 1,200,000 ZYD; ZY levies no estate tax.

**A non-resident alien's estate** (:class:`TestANonresidentAliensEstate`). Ann, a ZY citizen living in ZY, dies holding
$500,000 in a U.S. brokerage account and 4,000,000 ZYD ($500,000) in ZY. The U.S. taxes the half situated in the
U.S.: §2001(c) on $500,000 = 155,800, less the $13,000 credit: **$142,800**. Under a treaty with the prorated
unified credit the credit is the larger of 13,000 and the tax on the $15,000,000 exclusion (345,800 + 40% x
14,000,000 = 5,945,800) times the U.S. share, 2,972,900: **none**. Insurance on her life is not property in the U.S.
(§2105(a)), so $60,000,000 of it changes nothing without a treaty; with one, the U.S. share of the whole estate is
500,000 / 61,000,000, the credit 48,736.07 and the tax **$107,063.93**.

**Medicare abroad** (:class:`TestMedicareAbroad`). Ann (U.S. citizen, born 1960-01, on Medicare) lives in ZY from July
2026 to July 2028 and is back in Texas from August 2028: no Medicare premium while abroad, and 25 months abroad at
65 or older are two full 12-month periods, so her Part B premium carries a **20%** penalty from then on. Bo's ACA
marketplace policy ends when he leaves for ZY.

**Social Security** (:class:`TestSocialSecurityAbroad`). Ty (born 1966-01, claiming at 67 in 2033, his full
retirement age) has 5 years (20 credits) of U.S. earnings, $60,000 a year in 2015-2019, and 30 years of ZZ coverage.
Without a totalization agreement he is not insured (40 credits needed): no benefit. With one linking Social Security
and the ZZ pension he is, and his PIA is the pro rata PIA of 20 CFR 404.1918:

* his relative earnings position: the mean of 60,000 / AWI(year) over 2015-2019, times 4 quarters a year over 4;
* a theoretical record of that position times each year's AWI, from 1988 (age 22) to 2032 (the year before full
  retirement age), indexed to 2026 (age 60): every year before 2026 indexes to the position times AWI(2026), and
  2026-2032 are taken as they are;
* the theoretical PIA on the highest 35 of them (the benefit computation years: 1988-2027, 40, less 5), with 2028's
  bend points, times his 20 U.S. quarters over the 140 quarters of those 35 years, truncated to the dime. (The
  earlier model padded his own five years with zeros and prorated by 20 / 40.)

A ZZ pension does not reduce Social Security (no Windfall Elimination Provision: the Social Security Fairness Act
repealed it for benefits payable for months after December 2023).

**FICA and where the work is done** (:class:`TestFicaCoverage`). FICA is 7.65% (6.2% + 1.45%) of $100,000 =
**$7,650**; the SECA tax on $100,000 of profit 15.3% x 92.35% x 100,000 = **$14,129.55**. A job's work is done in its
own country, or where its owner lives when the job is worked remotely from there (``remote_from``).

* Alex, a U.S. citizen in Texas, works in ZZ for a ZZ employer (400,000 ZZD, $100,000): no FICA (work abroad for a
  foreign employer, §3121(b)); with the ZZ employer a §3121(l) affiliate: **7,650**. The same job worked from Texas:
  **7,650** (work in the U.S., whoever the employer, §3121(b)(A)). A U.S. job in Texas: **7,650**.
* A U.S. citizen living in ZY on a U.S. job worked from ZY: **7,650** without a totalization agreement (an American
  employer, §3121(b)(B)); under one, none (the work is ZY's, §3101(c)), unless he is a detached worker:
  **7,650** in his first five years, and with an agreement of six months **3,825** (January to June).
* Ann, a ZY citizen living in ZY, works for a U.S. employer: commuting to the U.S., FICA **7,650** and the wages are
  U.S.-source effectively connected income; worked from ZY, neither (a non-resident alien working abroad: foreign-
  source pay, §862(a)(3)).
* Self-employment: Ann's U.S. business ($100,000 of profit, done in the U.S.) bears no SECA tax (§1402(b)), so no
  half of it is deducted: no standard deduction (a non-resident alien), the 20% business income deduction 20,000,
  taxable 80,000, tax 1,240 + 4,560 + 22% x 29,600 = **12,312**. A U.S. citizen's business in ZY bears **14,129.55**, and none under a totalization agreement (self-employment is the
  residence country's, §1401(c)).

**A non-resident alien's FDAP income** (:class:`TestANonresidentAliensFDAP`). Ann, a ZY citizen living in ZY, holds a
U.S. brokerage account of $100,000 paying a 2% dividend (about $2,000, paid quarterly and reinvested) and a U.S. bank
account: 30% of the dividends (about **$600**), or 15% under the treaty; the bank interest is exempt. Social Security paid to a non-resident alien
bears 30% of 85%, 25.5%: $10,000 bears **$2,550**, and nothing where the treaty gives the benefit to the residence
country.
"""

import unittest
import warnings
from math import inf

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.pension import Pension
from ..checks import assert_conservation
from ..countries.treaties import Article, Resourcing, Treaty, register_treaty, unregister_treaty
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.cross_border import US_NONRESIDENT, joint_filing_allowed, resourced_category, us_kinds
from ..countries.us.filing_unit import us_filing_units
from ..countries.us.foreign_funds import marks
from ..cross_border import ForeignTaxCredit, SeenEntry
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..public_pension import Totalization
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import CITIZEN_ABROAD, NONRESIDENT, RESIDENT
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit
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
            bea.connect_country("US").elect("nonresident_spouse_as_resident")
        return al, bea, us_filing_units(al.family.members, 2026, al.family)

    def test_a_couple_with_a_nonresident_spouse_files_separately(self):
        al, bea, units = self._couple(elect=False)
        self.assertFalse(joint_filing_allowed(al, bea, 2026))
        self.assertEqual([u.kind for u in units], ["married_filing_separately"] * 2)
        self.assertTrue(units[1].state.abroad.dual_status)

    def test_a_dual_status_parent_files_single(self):
        def kind(**kwargs):
            parent = _person(self.model, "Bea", **kwargs)
            parent.add_child("Kid", birth_year=2018)
            (unit,) = us_filing_units([parent], 2026, parent.family)
            return unit.kind

        self.assertEqual(kind(state="TX"), "head_of_household")
        mover = {"country": "ZY", "citizenships": ["ZY"], "residency": [("2026-07", Jurisdiction("US", "TX"))]}
        self.assertEqual(kind(**mover), "single")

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
    def _run(
        self, *, feie: bool = False, roth: bool = False, wages: float = 1_200_000, spread: float = 0, carried: float = 0
    ):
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
            sam.connect_country("US").elect("foreign_earned_income_exclusion")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            sam.withdraw_from_traditional_iras(96_000)  # $12,000, asked for in the bank's ZYD
            if spread:
                sam.income.add_memo("iso_spread", spread)
            if carried:
                sam.profile("US").amt_credit_carryforward = carried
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
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], 27_961.09, places=2)
        self.assertAlmostEqual(us.federal_tax, 312.91, places=2)
        self.assertEqual((us.social_security_tax, us.medicare_tax, us.state_tax), (0.0, 0.0, 0.0))
        profile = sam.profile("US")
        self.assertEqual(set(profile.foreign_tax_carryovers), {"general"})
        self.assertAlmostEqual(profile.foreign_tax_carryovers["general"][2026], 19_338.91, places=2)
        unused = profile.foreign_tax_unused_limits
        self.assertEqual(set(unused), {resourced_category("general", "ZY"), resourced_category("passive", "ZY")})
        self.assertAlmostEqual(unused[resourced_category("general", "ZY")][2026], 268.21, places=2)
        self.assertAlmostEqual(unused[resourced_category("passive", "ZY")][2026], 44.70, places=2)

    def _with_minimum_tax(self, *, spread=0.0, carried=0.0):
        """Sam's 2026 return with a held incentive option's ``spread`` or a minimum tax credit ``carried`` in."""
        model, sam, *_ = self._run(spread=spread, carried=carried)
        return model.tax_returns[(2026, sam.unique_id)], sam.profile("US")

    def test_the_minimum_tax_credit_reads_both_taxes_after_the_foreign_tax_credit(self):
        # Worksheet, "The minimum tax credit".
        us, profile = self._with_minimum_tax(carried=5_000.0)
        self.assertAlmostEqual(us.tentative_minimum_tax, 19_384.0, places=6)
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], 27_961.09, places=2)
        self.assertAlmostEqual(us.credits["minimum_tax_credit"], 312.91, places=2)
        self.assertAlmostEqual(us.federal_tax, 0.0, places=2)
        self.assertAlmostEqual(profile.amt_credit_carryforward, 5_000.0 - 312.91, places=2)

    def test_the_minimum_tax_credit_of_a_year_with_a_foreign_tax_credit(self):
        us, profile = self._with_minimum_tax(spread=200_000.0)
        self.assertAlmostEqual(us.amt, 43_688.0, places=6)
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], 47_300.00, places=2)
        self.assertAlmostEqual(us.federal_tax, 24_662.00, places=2)
        self.assertAlmostEqual(us.amt_credit_generated, 24_349.09, places=2)
        self.assertAlmostEqual(profile.amt_credit_carryforward, 24_349.09, places=2)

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
        self.assertAlmostEqual(carried["general"][2026], 5_551.90 - 2_156.69, places=1)
        self.assertAlmostEqual(carried[resourced_category("general", "ZY")][2026], 1_781.87 - 1_391.41, places=1)
        self.assertAlmostEqual(carried[resourced_category("passive", "ZY")][2026], 296.98 - 231.90, places=1)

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
        returned = frame[frame.cause == "excess Roth IRA contribution returned (over compensation)"]
        out = returned[(returned.kind == "withdrawal") & (returned.currency == "USD")]
        self.assertAlmostEqual(out.amount.sum(), 7_000.0, places=6)


#: The stub rates with the dollar buying 10 ZYD all of 2026 (8 before).
WEAKER_ZYD = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {2026: 10.0}), "ZZD/ZYD": (2.0, {})}


class TestAZYDMortgagePayoff(unittest.TestCase):
    def test_the_exchange_gain_on_paying_off_a_foreign_currency_mortgage(self):
        from ..housing.home import Home, HomeExpenses, Mortgage

        _, zy = register_stub_countries(self, zy=ZYTaxSystem(foreign_tax_credit=ForeignTaxCredit()))
        register_us_zy_treaty(self)
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=stub_fx_config(WEAKER_ZYD))
        mia = _person(model, "Mia", 45, country="ZY", citizenships=["US"])
        BankAccount(mia, company="ZY Bank", balance=1_000_000, interest_pct=0.0)
        Job(mia, company="ZY Works", salary=Salary(model, base_annual=480_000))
        mortgage = Mortgage(original_amount=800_000, origination="2025-01", term_years=30, rate_pct=0.0)
        expenses = HomeExpenses(
            model=model, property_tax_pct=0.0, insurance_pct=0.0, maintenance_annual=0, maintenance_growth_pct=0.0,
            improvement_annual=0, improvement_growth_pct=0.0, hoa_annual=0, hoa_growth_pct=0.0,
        )  # fmt: skip
        Home(mia, "ZY House", 1_000_000, value_growth_pct=0.0, mortgage=mortgage, expenses=expenses)
        self.assertEqual(mortgage.currency, "ZYD")
        owed = mortgage.principal
        self.assertAlmostEqual(owed, 800_000 - 11 * 800_000 / 360, places=4)
        mortgage.extra_principal_monthly = owed
        _run(self, model)
        self.assertEqual(mortgage.principal, 0.0)
        self.assertAlmostEqual(zy.settled[(2026, mia.unique_id)][0].total, 142_000.0, places=6)
        us = model.tax_returns[(2026, mia.unique_id)]
        gain = owed * (1 / 8 - 1 / 10)
        self.assertAlmostEqual(gain, 19_388.89, places=2)
        self.assertAlmostEqual(us.total_income, 48_000 + gain, places=4)
        self.assertAlmostEqual(us.ordinary_tax, 1_240 + 4_560 + 0.22 * (48_000 + gain - 16_100 - 50_400), places=4)
        limit = us.ordinary_tax * 48_000 / (48_000 + gain)
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], limit, places=4)
        self.assertAlmostEqual(us.federal_tax, us.ordinary_tax - limit, places=4)
        self.assertAlmostEqual(us.federal_tax, 1_725.02, places=2)

    def test_the_rule(self):
        from ..countries.us.cross_border import US_FX_GAIN_RULE

        # No $200 exclusion on a loan (§988(e)(2) is for disposing of currency), and no loss (§165(c)).
        self.assertEqual(US_FX_GAIN_RULE.taxable_amount([150.0, 200.0]), 350.0)
        self.assertEqual(US_FX_GAIN_RULE.taxable_amount([250.0, -5_000.0]), 250.0)


class TestForeignAccounts(unittest.TestCase):
    def test_a_foreign_fund_is_marked_to_market(self):
        register_stub_countries(self)
        model = _model(2026, 2027)
        sam = _person(model, "Sam", 50, country="ZY", citizenships=["US"])
        BankAccount(sam, company="ZY Bank", balance=10_000, interest_pct=0.0)
        fund = BrokerageAccount(
            sam, company="ZY Fund", lots=[Lot(80_000, 80_000, "2020-01")], growth_pct=10.0, dividend_yield_pct=0.0
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while model.year == 2026:
                model.step()
            fund.growth_rate = -20.0
            model.run()
        self.assertEqual(model.invariant_violations, [])
        first, second = (model.tax_returns[(year, sam.unique_id)] for year in (2026, 2027))
        ((mark,),) = (marks(fund, lot, sam, 1.0) for lot in fund.lots)
        self.assertAlmostEqual(first.total_income, 1_000.0, places=4)
        self.assertAlmostEqual(second.total_income, -1_000.0, places=4)
        self.assertAlmostEqual(
            mark.basis, first.total_income * 10, places=4
        )  # the cost: the fund rose by a tenth of it
        self.assertAlmostEqual(mark.inclusions, 0.0, places=4)

    def _registered(self, kind, *, citizen: bool, treaty: bool, balance: float, withdraw: float = 0.0):
        from ..account.registered import RegisteredAccount
        from ..countries.us.cross_border import GROWTH_SOURCE

        register_stub_countries(self)
        if treaty:
            register_us_zy_treaty(self, deferral_recognition={"US": ("pension",)})
        model = _model()
        kwargs = {"citizenships": ["US"]} if citizen else {"citizenships": ["ZY"]}
        holder = _person(model, "Ira", 50, state="TX", **kwargs)
        BankAccount(holder, company="US Bank", balance=10_000, interest_pct=0.0)
        account = RegisteredAccount(
            holder, kind, balance=balance, opening_room=0.0, growth_pct=0.0 if withdraw else 10.0
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            if withdraw:
                # ``withdraw`` ZYD gross: ZY withholds 20%, and what is left reaches the dollar bank.
                net = model.fx.convert(withdraw * 0.8, account.currency, "USD")
                holder.withdraw_from_registered(account.classes(2026)[0], net)
        _run(self, model)
        tax_return = model.tax_returns[(2026, holder.unique_id)]
        return tax_return, GROWTH_SOURCE

    def test_a_foreign_savings_account_is_taxed_on_its_growth(self):
        from .stub_countries.accounts import ZZ_TFSA

        tax_return, _ = self._registered(ZZ_TFSA, citizen=True, treaty=False, balance=10_000)
        self.assertAlmostEqual(tax_return.total_income, 250.0, places=4)

    def test_a_deferred_foreign_pensions_contributions_give_basis_only_to_a_us_person(self):
        from .stub_countries.accounts import ZY_RRSP

        citizen, _ = self._registered(ZY_RRSP, citizen=True, treaty=True, balance=80_000, withdraw=8_000)
        self.assertAlmostEqual(citizen.total_income, 0.0, places=6)
        self.doCleanups()
        immigrant, _ = self._registered(ZY_RRSP, citizen=False, treaty=True, balance=80_000, withdraw=8_000)
        self.assertAlmostEqual(immigrant.total_income, 1_000.0, places=6)


ABROAD_SPEC = """
meta: {name: Abroad, start_year: 2030, end_year: 2032}
economy:
  currencies:
    ZYD: {inflation_pct: 0}
  fx:
    cost_pct: 0
    pairs:
      USD/ZYD: {rate: 8}
people:
  - id: al
    name: Al
    age: 64
    birth: 1966-01
    retirement_age: 65
    residency: [{state: TX}]
    spending: {amount_annual: 12000, growth_pct: 0}
    accounts:
      - {kind: bank, id: al_bank, company: US Bank, balance: 1000, interest_pct: 0}
      - {kind: brokerage, id: al_fund, company: ZY Fund, country: ZY, balance: 1000}
events:
  - {action: move, person: al, at: {year: 2030, month: 7}, country: ZY}
"""


class TestTheValidator(unittest.TestCase):
    def test_a_us_person_abroad_is_warned(self):
        from ..spec import loads
        from ..spec.validate import validate_spec

        register_stub_countries(self, fragments=True)
        findings = validate_spec(loads(ABROAD_SPEC))
        codes = {(f.code, f.path) for f in findings}
        self.assertIn(("pfic_simplified", "people[0].accounts[1]"), codes)
        self.assertIn(("fbar_fatca_reporting", "people[0].accounts[1]"), codes)
        self.assertIn(("medicare_part_b_gap", "people[0]"), codes)
        self.assertNotIn(("fbar_fatca_reporting", "people[0].accounts[0]"), codes)

    def test_an_election_made_again_after_it_ended_is_warned(self):
        """The exclusion ended in 2030, so it was revoked for 2031: it can be made again for 2037, the sixth tax year
        after that (IRC §911(e)(2)). A joint election that ended can never be made again (§6013(g)(6))."""
        from ..spec import loads
        from ..spec.validate import validate_spec

        register_stub_countries(self, fragments=True)

        def warned(election, *terms):
            made = "".join(
                f"  - {{election: {election}, person: al, " + ", ".join(f"{k}: {v}" for k, v in term.items()) + "}\n"
                for term in terms
            )
            findings = validate_spec(loads(ABROAD_SPEC + "tax_elections:\n" + made))
            return [f.path for f in findings if f.code == "election_after_revocation"]

        exclusion, joint = "foreign_earned_income_exclusion", "nonresident_spouse_as_resident"
        self.assertEqual(warned(exclusion, {"until": 2030}, {"from": 2036}), ["tax_elections[1].from"])
        self.assertEqual(warned(exclusion, {"until": 2030}, {"from": 2037}), [])
        self.assertEqual(warned(exclusion, {"until": 2030}, {"from": 2031}), [])
        self.assertEqual(warned(joint, {"until": 2030}, {"from": 2045}), ["tax_elections[1].from"])

    def test_an_unknown_country_in_covered_by_agreement(self):
        from ..spec import loads
        from ..spec.validate import validate_spec

        register_stub_countries(self, fragments=True)
        job = "    jobs:\n      - {company: W, salary_annual: 1, covered_by_agreement: [US, QQ]}\n    accounts:\n"
        findings = validate_spec(loads(ABROAD_SPEC.replace("    accounts:\n", job)))
        self.assertEqual(
            [f.path for f in findings if f.code == "unknown_country"], ["people[0].jobs[0].covered_by_agreement[1]"]
        )

    def test_a_person_without_a_country_lives_in_the_household_default(self):
        """Under ``meta.default_country: ZZ`` a person who names no country lives in ZZ: without a citizenship they are
        not a U.S. person (no U.S. finding for their ZZ fund), and a U.S. citizen there is warned about it."""
        from ..spec import loads
        from ..spec.validate import validate_spec

        register_stub_countries(self, fragments=True)
        spec = """
meta: {name: ZZ default, start_year: 2030, end_year: 2032, default_country: ZZ}
people:
  - id: zed
    name: Zed
    age: 50
    retirement_age: 65
    spending: {amount_annual: 12000, growth_pct: 0}
    accounts:
      - {kind: bank, id: zed_bank, company: ZZ Bank, balance: 1000, interest_pct: 0}
      - {kind: brokerage, id: zed_fund, company: ZZ Fund, country: ZZ, balance: 1000}
"""
        us_codes = {"pfic_simplified", "fbar_fatca_reporting", "medicare_part_b_gap"}
        findings = validate_spec(loads(spec))
        self.assertEqual([f for f in findings if f.code in us_codes], [])
        citizen = spec.replace("    retirement_age: 65\n", "    retirement_age: 65\n    citizenship: [US]\n")
        codes = {(f.code, f.path) for f in validate_spec(loads(citizen))}
        self.assertIn(("pfic_simplified", "people[0].accounts[1]"), codes)
        self.assertIn(("fbar_fatca_reporting", "people[0].accounts[0]"), codes)


class TestADatedElection(unittest.TestCase):
    """An election changes the returns of the tax years it is in effect, and no others."""

    def test_the_exclusion_for_the_middle_year_of_three(self):
        from ..spec import loads
        from ..spec.builder import build_model

        register_stub_countries(self, fragments=True)
        text = ABROAD_SPEC[: ABROAD_SPEC.index("events:")]
        text = text.replace("    residency: [{state: TX}]\n", "    citizenship: [US]\n    residency: [{country: ZY}]\n")
        text = text.replace("    accounts:\n", "    jobs: [{company: ZY Works, salary_annual: 50000}]\n    accounts:\n")
        text = text.replace("retirement_age: 65", "retirement_age: 70")

        def incomes(elections=""):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = build_model(loads(text + elections), seed=1)
                model.run()
            al = model.household.people["al"]
            return [model.tax_returns[(year, al.unique_id)].total_income for year in (2030, 2031, 2032)]

        without = incomes()
        made = "tax_elections: [{election: foreign_earned_income_exclusion, person: al, from: 2031, until: 2031}]\n"
        dated = incomes(made)
        self.assertEqual((dated[0], dated[2]), (without[0], without[2]))
        self.assertLess(dated[1], without[1])


class TestAUSCitizenDiesAbroad(unittest.TestCase):
    def test_the_worldwide_estate_in_dollars_at_the_death_months_rate(self):
        register_stub_countries(self)
        fx = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {"2026-06": 10.0}), "ZZD/ZYD": (2.0, {})}
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=stub_fx_config(fx))
        dee = _person(model, "Dee", 80, country="ZY", citizenships=["US"])
        kit = Person(dee.family, "Kit", 50, 65, Spending(model, base_annual=0.0), country="ZY", citizenships=["ZY"])
        BankAccount(dee, company="ZY Bank", balance=80_000_000, interest_pct=0.0)
        BankAccount(kit, company="Kit Bank", balance=1_000_000, interest_pct=0.0)
        BrokerageAccount(
            dee, company="US Broker", lots=[Lot(8_000_000, 8_000_000, "2020-01")], growth_pct=0.0,
            dividend_yield_pct=0.0, jurisdiction="US", currency="USD",
        )  # fmt: skip
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            dee.die()
        _run(self, model)
        frame = model.ledger.to_frame()
        estate_tax = frame[frame.sink == "IRS: estate tax"]
        self.assertEqual(set(estate_tax.currency), {"ZYD"})
        self.assertAlmostEqual(estate_tax.amount.sum(), 4_000_000.0, places=4)  # $400,000 at 10
        self.assertAlmostEqual(frame[frame.sink == "ZY: probate court"].amount.sum(), 1_200_000.0, places=4)


class TestANonresidentAliensEstate(unittest.TestCase):
    def _estate_tax(self, treaty: bool, insurance: float = 0) -> float:
        from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType

        register_stub_countries(self)
        if treaty:
            register_us_zy_treaty(self, estate={"prorated_unified_credit": True})
        model = _model()
        ann = _person(model, "Ann", 80, country="ZY", citizenships=["ZY"])
        kit = Person(ann.family, "Kit", 50, 65, Spending(model, base_annual=0.0), country="ZY", citizenships=["ZY"])
        BankAccount(ann, company="ZY Bank", balance=4_000_000, interest_pct=0.0)
        BankAccount(kit, company="Kit Bank", balance=1_000_000, interest_pct=0.0)
        BrokerageAccount(
            ann, company="US Broker", lots=[Lot(500_000, 500_000, "2020-01")], growth_pct=0.0, dividend_yield_pct=0.0,
            jurisdiction="US", currency="USD",
        )  # fmt: skip
        LifeInsurance(
            ann, policy_type=LifeInsuranceType.TERM, death_benefit=insurance, premium_monthly=0, term_years=20,
            beneficiary=kit, jurisdiction="US", currency="USD",
        )  # fmt: skip
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            ann.die()
        _run(self, model)
        frame = model.ledger.to_frame()
        paid = frame[frame.sink == "IRS: estate tax"]
        return model.fx.convert(paid.amount.sum(), "ZYD", "USD") if len(paid) else 0.0

    def test_the_us_situs_estate_with_the_60000_exemption(self):
        from ..countries.us.estate import tentative_tax

        self.assertEqual(tentative_tax(60_000), 13_000.0)
        self.assertEqual(tentative_tax(15_000_000), 5_945_800.0)
        self.assertAlmostEqual(self._estate_tax(treaty=False), 142_800.0, places=4)

    def test_a_treatys_prorated_unified_credit(self):
        self.assertEqual(self._estate_tax(treaty=True), 0.0)

    def test_insurance_on_a_non_resident(self):
        self.assertAlmostEqual(self._estate_tax(treaty=False, insurance=60_000_000), 142_800.0, places=2)

    def test_insurance_in_a_treatys_prorated_credit(self):
        self.assertAlmostEqual(self._estate_tax(treaty=True, insurance=60_000_000), 107_063.93, places=2)


class TestMedicareAbroad(unittest.TestCase):
    def test_the_part_b_penalty_on_return(self):
        from ..countries.us.agents.medicare import Medicare, medicare_annual_premium
        from ..countries.us.health import US_HEALTH_SYSTEM
        from ..healthcare.inflation import medical_inflation_factor

        register_stub_countries(self)
        model = _model(2026, 2028)
        ann = _person(
            model, "Ann", 66, birth="1960-01", state="TX",
            residency=[("2026-07", Jurisdiction("ZY")), ("2028-08", Jurisdiction("US", "TX"))],
        )  # fmt: skip
        BankAccount(ann, company="US Bank", balance=200_000, interest_pct=0.0)
        Medicare(ann)
        _run(self, model)
        self.assertEqual(ann.profile("US").health["part_b_penalty_pct"], 20.0)
        amounts, published = model.config.healthcare.medicare.published(2028)
        self.assertEqual((amounts.part_b_base_monthly_premium, published), (209.40, 2027))
        rise = medical_inflation_factor(model, 2028) / medical_inflation_factor(model, 2027)
        self.assertAlmostEqual(
            US_HEALTH_SYSTEM.annual_premium(ann, 2028) - medicare_annual_premium(ann, 2028),
            209.40 * 12 * 0.2 * rise,
            places=6,
        )
        frame = model.ledger.to_frame()
        medicare = frame[frame.sink == "medicare premium"]
        self.assertEqual(sorted(set(medicare.year)), [2026, 2028])
        self.assertEqual(sorted(set(medicare[medicare.year == 2026].month)), list(range(1, 7)))

    def test_aca_coverage_ends_on_leaving(self):
        from ..countries.us.tax.ptc import MarketplaceCoverage
        from ..insurance.coverage import HealthCoverage
        from ..insurance.general_insurance import Insurance

        register_stub_countries(self)
        model = _model()
        bo = _person(model, "Bo", 50, state="TX", residency=[("2026-07", Jurisdiction("ZY"))])
        BankAccount(bo, company="US Bank", balance=100_000, interest_pct=0.0)
        policy = Insurance(
            bo, HealthCoverage(marketplace=MarketplaceCoverage(slcsp_monthly=1_000)), "Marketplace",
            premium_annual=12_000, coverage_amount=1e6,
        )  # fmt: skip
        _run(self, model)
        self.assertFalse(policy.is_active)


class TestSocialSecurityAbroad(unittest.TestCase):
    def _ty(self, totalization: bool):
        from ..countries.treaties import Treaty
        from ..countries.us.agents.social_security import SocialSecurity
        from .stub_countries.zz import ZZ_PENSION

        register_stub_countries(self)
        if totalization:
            programs = frozenset({frozenset({"social_security", "zz_pension"})})
            register_treaty(Treaty({"US", "ZZ"}, totalization=Totalization(programs)), test_only=True)
            self.addCleanup(unregister_treaty, "US", "ZZ")
        model = _model()
        ty = _person(model, "Ty", 60, 67, state="TX", birth="1966-01")
        BankAccount(ty, company="ZZ Bank", balance=1_000, interest_pct=0.0, jurisdiction="ZZ")
        for year in range(1990, 2020):
            ZZ_PENSION.record_for(ty).add(50_000.0, year)
        ss = SocialSecurity(ty, claim_age=67, earnings_history=[(y, 60_000.0) for y in range(2015, 2020)])
        return ss

    def test_totalization_insures_a_short_record_and_prorates_its_benefit(self):
        from ..countries.us.agents.social_security import get_avg_wage_index, get_bend_points

        self.assertEqual(self._ty(totalization=False).primary_insurance_amount(), 0.0)
        self.doCleanups()
        ss = self._ty(totalization=True)
        model = ss.model

        def awi(year):
            return get_avg_wage_index(year, model.config, economy=model.economy)

        position = sum(60_000 / awi(year) for year in range(2015, 2020)) / 20 * 4
        record = [position * awi(2026)] * (2026 - 1988) + [position * awi(year) for year in range(2026, 2033)]
        aime = int(sum(sorted(record, reverse=True)[:35]) / (35 * 12))
        first, second = get_bend_points(2028, model.config, economy=model.economy)
        theoretical = 0.9 * min(aime, first) + 0.32 * min(max(0, aime - first), second - first)
        theoretical += 0.15 * max(0, aime - second)
        theoretical = int(theoretical * 10) / 10.0
        expected = int(theoretical * 20 / 140 * 10) / 10.0
        self.assertGreater(expected, 0)
        self.assertAlmostEqual(ss.primary_insurance_amount(2026), expected, places=6)

    def test_a_foreign_pension_does_not_reduce_social_security(self):
        from ..countries.us.agents.social_security import SocialSecurity

        paid = []
        for foreign in (False, True):
            register_stub_countries(self)
            model = _model()
            sam = _person(model, "Sam", 67, 67, state="TX", birth="1959-01")
            BankAccount(sam, company="US Bank", balance=10_000, interest_pct=0.0)
            BankAccount(sam, company="ZZ Bank", balance=1_000, interest_pct=0.0, jurisdiction="ZZ")
            SocialSecurity(sam, claim_age=67, pia_override_monthly=2_000.0)
            if foreign:
                Pension(sam, company="ZZ Fund", vesting_years=0, benefit_annual=24_000, jurisdiction="ZZ")
            _run(self, model)
            frame = model.ledger.to_frame()
            paid.append(frame[frame.source == "Social Security"].amount.sum())
            self.doCleanups()
        self.assertGreater(paid[0], 0)
        self.assertEqual(paid[0], paid[1])


class TestASharedBenefitEntry(unittest.TestCase):
    def test_the_us_taxable_share_stays_on_the_us_return(self):
        """Sam (Texas) receives 2,000 a month of Social Security and a 60,000 pension. The U.S. return's taxable share
        of the benefit is the same with or without a ZZ bank (which makes the model multi-country), but in the
        multi-country model the shared entries keep only the gross, which every other system reads."""
        from ..countries.us.agents.social_security import SocialSecurity

        found = []
        for foreign in (False, True):
            register_stub_countries(self)
            model = _model()
            sam = _person(model, "Sam", 67, 67, state="TX", birth="1959-01")
            BankAccount(sam, company="US Bank", balance=10_000, interest_pct=0.0)
            if foreign:
                BankAccount(sam, company="ZZ Bank", balance=1_000, interest_pct=0.0, jurisdiction="ZZ")
            SocialSecurity(sam, claim_age=67, pia_override_monthly=2_000.0, fra_from_birth_year=False)
            Pension(sam, company="Co", vesting_years=0, benefit_annual=60_000)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                for _ in range(6):
                    model.step()
            (unit,) = us_filing_units([sam], 2026)
            unit.state.get_income_taxes_due()
            raw = [e for e in sam.income.entries if e.income_type == IncomeType.SS_BENEFIT]
            self.assertEqual([e.received for e in raw], [2_000.0] * 6)
            found.append((sam.income.taxable_social_security, [e.amount for e in raw]))
            self.doCleanups()
        (us_only, us_amounts), (shared, shared_amounts) = found
        self.assertGreater(us_only, 0.0)
        self.assertEqual(shared, us_only)
        self.assertAlmostEqual(sum(us_amounts), us_only, places=6)  # one country: the entry carries it
        self.assertEqual(shared_amounts, [0.0] * 6)


class TestExpatriation(unittest.TestCase):
    def test_an_expatriation_is_refused(self):
        from ..api import build
        from ..countries.us.spec import expatriate
        from ..spec import SpecValidationError, loads

        with self.assertRaisesRegex(NotImplementedError, "§877A"):
            expatriate()
        spec = loads(
            """
meta: {name: Leaving, start_year: 2030, end_year: 2031}
people:
  - {id: al, name: Al, age: 50, retirement_age: 65, spending: {amount_annual: 0, growth_pct: 0},
     accounts: [{kind: bank, id: b, company: Bank, balance: 1000, interest_pct: 0}]}
events:
  - {action: expatriate, person: al, at: {year: 2030}}
"""
        )
        with self.assertRaisesRegex(SpecValidationError, "events\\[0\\]: .*§877A"):
            build(spec)


class TestTreatyResidenceInclusion(unittest.TestCase):
    def test_a_us_resident_includes_the_articles_share(self):
        """A ZY pension of 12,000 ZYD ($1,500) paid to a Texas resident, under an article that has the residence
        country include 85% of it: $1,275 of U.S. income."""
        register_stub_countries(self)
        register_us_zy_treaty(self, articles={"pension": {"residence_inclusion_pct": 85}})
        model = _model()
        al = _person(model, "Al", 70, state="TX")
        BankAccount(al, company="US Bank", balance=10_000, interest_pct=0.0)
        Pension(al, company="ZY Plan", vesting_years=0, benefit_annual=12_000, start_age=65, jurisdiction="ZY")
        _run(self, model)
        self.assertAlmostEqual(model.tax_returns[(2026, al.unique_id)].total_income, 1_275.0, places=6)


class TestFicaCoverage(unittest.TestCase):
    def _fica(
        self, *, job_country="ZZ", lives="TX", treaty=None, by_agreement=(), remote=False, detached=False,
        citizen="US", kind="w2",
    ):  # fmt: skip
        register_stub_countries(self)
        if treaty is not None:
            register_us_zy_treaty(self, totalization=treaty)
        model = _model()
        kwargs = {"state": lives} if lives == "TX" else {"country": lives, "citizenships": [citizen]}
        alex = _person(model, "Alex", 40, **kwargs)
        BankAccount(alex, company="USD Bank", balance=50_000, interest_pct=0.0)
        salary = {"ZZ": 400_000, "ZY": 800_000}.get(job_country, 100_000)
        remote_from = ["US" if lives == "TX" else lives] if remote else None
        own = (
            {"detached": detached, "covered_by_agreement": by_agreement} if kind == "w2" else {"pay": BusinessProfit()}
        )
        Job(
            alex, company="Works", salary=Salary(model, base_annual=salary), jurisdiction=job_country,
            remote_from=remote_from, **own,
        )  # fmt: skip
        _run(self, model)
        self.alex = alex
        try:
            tax_return = model.tax_returns[(2026, alex.unique_id)]
        except KeyError:  # no U.S. return: nothing the U.S. taxes
            self.tax_return = None
            return 0.0
        self.tax_return = tax_return
        if kind == "self_employed":
            return tax_return.self_employment_tax
        return tax_return.social_security_tax + tax_return.medicare_tax

    def test_a_foreign_employers_wages_for_work_abroad_bear_no_fica(self):
        self.assertAlmostEqual(self._fica(), 0.0, places=6)

    def test_a_us_employers_wages_do(self):
        self.assertAlmostEqual(self._fica(job_country="US"), 7_650.0, places=6)

    def test_a_section_3121l_affiliate_brings_its_wages_under_fica(self):
        self.assertAlmostEqual(self._fica(by_agreement=("US",)), 7_650.0, places=6)

    def test_work_in_the_us_is_covered_whoever_the_employer(self):
        self.assertAlmostEqual(self._fica(remote=True), 7_650.0, places=6)

    def test_a_us_job_worked_abroad_is_covered_unless_the_agreement_gives_it_to_the_work_country(self):
        from ..countries.us.social_security import US_SOCIAL_SECURITY
        from ..public_pension import CoverageRules

        self.assertAlmostEqual(self._fica(job_country="US", lives="ZY", remote=True), 7_650.0, places=6)
        self.assertAlmostEqual(US_SOCIAL_SECURITY.record_for(self.alex).earnings(2026), 100_000.0, places=6)
        self.doCleanups()
        rules = Totalization(coverage=CoverageRules())
        self.assertAlmostEqual(self._fica(job_country="US", lives="ZY", remote=True, treaty=rules), 0.0, places=6)
        self.assertEqual(US_SOCIAL_SECURITY.record_for(self.alex).earnings(2026), 0.0)
        self.doCleanups()
        detached = self._fica(job_country="US", lives="ZY", remote=True, treaty=rules, detached=True)
        self.assertAlmostEqual(detached, 7_650.0, places=6)
        self.doCleanups()
        six_months = Totalization(coverage=CoverageRules(detached_years=0.5))
        half = self._fica(job_country="US", lives="ZY", remote=True, treaty=six_months, detached=True)
        self.assertAlmostEqual(half, 3_825.0, places=6)

    def test_a_nonresident_aliens_pay_follows_where_the_work_is_done(self):
        commuting = self._fica(job_country="US", lives="ZY", citizen="ZY")
        self.assertAlmostEqual(commuting, 7_650.0, places=6)
        self.assertAlmostEqual(self.tax_return.total_income, 100_000.0, places=6)
        self.doCleanups()
        self.assertEqual(self._fica(job_country="US", lives="ZY", citizen="ZY", remote=True), 0.0)
        self.assertIsNone(self.tax_return)  # the U.S. taxes none of her income: no return

    def test_a_detached_job_in_the_spec(self):
        from ..spec import loads
        from ..spec.builder import build_model
        from ..spec.extract import spec_from_model

        register_stub_countries(self, fragments=True)
        spec = loads(ABROAD_SPEC.replace(
            "    accounts:\n",
            "    jobs:\n      - {id: posted, company: US Works, salary_annual: 100000, remote_from: [ZY], detached: true}\n"
            "    accounts:\n",
        ))  # fmt: skip
        undetached = loads(
            ABROAD_SPEC.replace("    accounts:\n", "    jobs:\n      - {company: W, salary_annual: 1}\n    accounts:\n")
        )
        self.assertNotIn("detached", undetached.model_dump()["people"][0]["jobs"][0])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(spec, seed=1)

        (job,) = [agent for agent in model.agents if isinstance(agent, Job)]
        self.assertTrue(job.detached)
        self.assertTrue(spec_from_model(model).people[0].jobs[0].detached)

    def test_self_employment_tax(self):
        from ..public_pension import CoverageRules

        self.assertEqual(self._fica(job_country="US", lives="ZY", citizen="ZY", kind="self_employed"), 0.0)
        self.assertAlmostEqual(self.tax_return.total_income, 100_000.0, places=6)
        self.assertAlmostEqual(self.tax_return.federal_tax, single_tax(80_000), places=6)
        self.doCleanups()
        citizen = self._fica(job_country="ZY", lives="ZY", kind="self_employed")
        self.assertAlmostEqual(citizen, 100_000 * 0.9235 * 0.153, places=6)
        self.assertAlmostEqual(citizen, 14_129.55, places=2)
        self.doCleanups()
        rules = Totalization(coverage=CoverageRules())
        self.assertEqual(self._fica(job_country="ZY", lives="ZY", kind="self_employed", treaty=rules), 0.0)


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


#: The 2026 single brackets: ``(upper bound, percent)``.
SINGLE_2026 = ((12_400, 10), (50_400, 12), (105_700, 22), (201_775, 24), (256_225, 32), (640_600, 35), (inf, 37))


def single_tax(taxable: float) -> float:
    """The 2026 tax on ``taxable`` dollars of a single filer's ordinary income."""
    tax = lower = 0.0
    for upper, rate in SINGLE_2026:
        tax += max(0.0, min(taxable, upper) - lower) * rate / 100
        lower = upper
    return tax


def zy_tax(income: float) -> float:
    """ZY's tax on ``income`` ZYD: 10% to 10,000 and 30% above."""
    return 0.1 * min(income, 10_000) + 0.3 * max(0.0, income - 10_000)


class TestAUSCitizensUSInterestInZY(unittest.TestCase):
    """U.S. interest of a U.S. citizen living in ZY: neither country credits the other's tax on the same income.

    Sam, a U.S. citizen, lives in ZY all of 2026, earns 800,000 ZYD ($100,000) from a ZY job and holds $500,000 in a
    U.S. bank at 2%, compounded monthly: interest I = 500,000 x ((1 + 0.02/12)^12 - 1) = 10,092.18. ZY credits by
    category (passive: dividends and interest). The treaty re-sources.

    * U.S. tax before credits: T = tax(100,000 + I - 16,100) = 1,240 + 4,560 + 22% x 43,592.18 = 15,390.28; the
      interest's share T x I / (100,000 + I) = 1,410.83.
    * ZY tax: 1,000 + 30% x (800,000 + 8 I - 10,000) = 262,221.23 ZYD.

    **The interest article leaves interest to the residence country** (``taxed_by="residence"``): the U.S. may not tax
    a ZY resident's interest at source, so ZY's credit for the U.S. tax on it is capped at 0 (``source_caps``), and the
    U.S. re-sources it and credits ZY's tax: ZY **262,221.23 ZYD**; the U.S. credit covers its whole tax (ZY's tax on
    the interest, 262,221.23 x 8 I / (800,000 + 8 I) / 8 = 3,004.74 dollars, is over its 1,410.83 limit): **0**.

    **No interest article**: the U.S. is the interest's source country without a cap, so ZY credits the U.S. tax on it
    in full and the U.S. does not re-source it: U.S. **1,410.83**; ZY 262,221.23 - 8 x 1,410.83 = **250,934.58 ZYD**.

    Either way the interest bears ZY's rate. Re-sourcing the uncapped interest too would have each country credit the
    other's tax on it, leaving 1,616.82 dollars on it, less than either country's tax.
    """

    def _run(self, articles):
        _, zy = register_stub_countries(
            self,
            zy=ZYTaxSystem(
                foreign_tax_credit=ForeignTaxCredit({"passive": {"dividends", "interest"}, "general": None})
            ),
        )
        register_us_zy_treaty(self, articles=articles)
        model = _model()
        sam = _person(model, "Sam", 50, 67, country="ZY", citizenships=["US"])
        BankAccount(sam, company="ZY Bank", balance=500_000, interest_pct=0.0)
        BankAccount(sam, company="US Bank", balance=500_000, interest_pct=2.0, jurisdiction="US", currency="USD")
        Job(sam, company="ZY Works", salary=Salary(model, base_annual=800_000))
        _run(self, model)
        interest = 500_000 * ((1 + 0.02 / 12) ** 12 - 1)
        us = model.tax_returns[(2026, sam.unique_id)]
        self.assertAlmostEqual(us.total_income, 100_000 + interest, places=6)
        tax = single_tax(100_000 + interest - 16_100)
        self.assertAlmostEqual(us.ordinary_tax, tax, places=6)
        result, inputs = zy.settled[(2026, sam.unique_id)]
        self.assertAlmostEqual(result.income_tax_national, zy_tax(800_000 + 8 * interest), places=6)
        return us, result, inputs, tax * interest / (100_000 + interest)

    def test_a_residence_only_article_caps_the_zy_credit_at_nothing(self):
        us, zy, inputs, _share = self._run({"interest": {"taxed_by": "residence"}})
        self.assertEqual(dict(inputs.source_caps), {("US", "interest"): 0.0})
        self.assertEqual(dict(inputs.foreign_tax), {})
        self.assertAlmostEqual(zy.total, 262_221.23, places=2)
        self.assertAlmostEqual(us.federal_tax, 0.0, places=6)

    def test_without_an_article_zy_credits_the_us_tax_and_the_us_does_not_re_source(self):
        us, zy, inputs, share = self._run({})
        self.assertAlmostEqual(share, 1_410.83, places=2)
        self.assertAlmostEqual(inputs.foreign_tax[("US", "interest")], 8 * share, places=6)
        self.assertAlmostEqual(zy.total, 262_221.23 - 8 * share, places=2)
        self.assertAlmostEqual(zy.total, 250_934.58, places=2)
        self.assertAlmostEqual(us.federal_tax, share, places=6)


class TestForeignTaxAtTheYearsAverageRate(unittest.TestCase):
    """The foreign tax a U.S. return credits is converted at the year's average rate (IRC §986(a)(1)(A)).

    Sam, a U.S. citizen, lives in ZY all of 2026 and earns 400,000 ZYD (33,333.33 a month). The dollar buys 8 ZYD in
    every month but December, when it buys 16. ZY: 1,000 + 30% x 390,000 = **118,000 ZYD**. The year's average rate is
    (11 x 8 + 16) / 12 = 8.6667, so ZY's tax is **13,615.38 dollars** (at December's rate it would be 7,375).

    U.S.: wages 11 x 33,333.33 / 8 + 33,333.33 / 16 = 47,916.67; taxable 31,816.67; tax 1,240 + 12% x 19,416.67 =
    **3,570**, all of it credited (the wages are all foreign-source); 13,615.38 - 3,570 = **10,045.38** carries
    forward.
    """

    def test_the_credit_and_the_carryforward(self):
        fx = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {"2026-12": 16.0}), "ZZD/ZYD": (2.0, {})}
        _, zy = register_stub_countries(self, zy=ZYTaxSystem(foreign_tax_credit=ForeignTaxCredit()))
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=stub_fx_config(fx))
        sam = _person(model, "Sam", 50, 67, country="ZY", citizenships=["US"])
        BankAccount(sam, company="ZY Bank", balance=500_000, interest_pct=0.0)
        Job(sam, company="ZY Works", salary=Salary(model, base_annual=400_000))
        _run(self, model)
        self.assertAlmostEqual(zy.settled[(2026, sam.unique_id)][0].total, 118_000.0, places=6)
        us = model.tax_returns[(2026, sam.unique_id)]
        wages = 400_000 / 12 * (11 / 8 + 1 / 16)
        self.assertAlmostEqual(us.total_income, wages, places=6)
        self.assertAlmostEqual(us.ordinary_tax, single_tax(wages - 16_100), places=6)
        self.assertAlmostEqual(us.ordinary_tax, 3_570.0, places=6)
        self.assertAlmostEqual(us.credits["foreign_tax_credit"], 3_570.0, places=6)
        paid = 118_000 / ((11 * 8 + 16) / 12)
        self.assertAlmostEqual(paid, 13_615.38, places=2)
        carried = sam.profile("US").foreign_tax_carryovers["general"][2026]
        self.assertAlmostEqual(carried, paid - 3_570.0, places=6)


#: California's 2026 single brackets: ``(upper bound, percent)``, its standard deduction and its personal credit.
CA_SINGLE_2026 = ((11_456, 1), (27_157, 2), (42_861, 4), (59_498, 6), (75_197, 8), (384_109, 9.3))
CA_DEDUCTION_2026, CA_CREDIT_2026 = 5_900, 158


def ca_tax(income: float) -> float:
    """California's 2026 tax on a full-year single resident's ``income`` (below the top brackets)."""
    taxable, tax, lower = income - CA_DEDUCTION_2026, 0.0, 0.0
    for upper, rate in CA_SINGLE_2026:
        tax += max(0.0, min(taxable, upper) - lower) * rate / 100
        lower = upper
    return tax - CA_CREDIT_2026


class TestTheExclusionAndTheStateOfAPartYear(unittest.TestCase):
    """A state's part-year tax after a year begun abroad (the state follows its own rules, not Form 2555).

    Al, a U.S. citizen, lives in ZY from January to June 2026 on a ZY job of 800,000 ZYD a year (400,000 ZYD, $50,000)
    and in California from July on a U.S. job of $100,000 a year ($50,000). The state's part-year return (the
    income-ratio method) taxes California's share of the tax a full-year resident would pay on the year's income:
    1% x 11,456 + 2% x 15,701 + 4% x 15,704 + 6% x 16,637 + 8% x 15,699 + 9.3% x (94,100 - 75,197) = 5,068.86 on
    100,000 - 5,900 = 94,100, less the 158 credit: 4,910.86, times 50,000 / 100,000: **2,455.43**, with or without the
    exclusion. Form 2555 excludes the ZY wages (min(50,000, 132,900 x 6 / 12)) from the federal return; it was booked in
    December, so it took California's July-December income to 0 and its tax with it.

    The December additions spread over the year: a ZY fund of 80,000 ZYD growing 10% adds a $1,000 mark-to-market
    inclusion, of which California's part-year income takes the six months lived there: 50,000 + **500**.
    """

    def _run(self, *, feie: bool, fund: bool = False):
        register_stub_countries(self)
        model = _model()
        al = _person(
            model, "Al", 40, country="ZY", citizenships=["US"], residency=[("2026-07", Jurisdiction("US", "CA"))]
        )
        BankAccount(al, company="ZY Bank", balance=100_000, interest_pct=0.0)
        BankAccount(al, company="US Bank", balance=50_000, interest_pct=0.0, jurisdiction="US", currency="USD")
        Job(al, company="ZY Works", salary=Salary(model, base_annual=800_000), end_year="2026-06")
        Job(
            al, company="US Works", salary=Salary(model, base_annual=100_000), start_year="2026-07",
            jurisdiction="US", currency="USD",
        )  # fmt: skip
        if fund:
            BrokerageAccount(
                al, company="ZY Fund", lots=[Lot(80_000, 80_000, "2026-01")], growth_pct=10.0, dividend_yield_pct=0.0,
                jurisdiction="ZY", currency="ZYD",
            )  # fmt: skip
        if feie:
            al.connect_country("US").elect("foreign_earned_income_exclusion")
        _run(self, model)
        return model.tax_returns[(2026, al.unique_id)]

    def test_the_states_tax_is_the_same_with_the_exclusion(self):
        self.assertAlmostEqual(ca_tax(100_000), 4_910.86, places=2)
        without = self._run(feie=False)
        self.doCleanups()
        with_feie = self._run(feie=True)
        self.assertAlmostEqual(with_feie.total_income, 50_000.0, places=6)
        for tax_return in (without, with_feie):
            self.assertAlmostEqual(tax_return.state_tax, ca_tax(100_000) / 2, places=6)

    def test_a_december_addition_belongs_to_the_months_it_accrued_in(self):
        tax_return = self._run(feie=False, fund=True)
        self.assertAlmostEqual(tax_return.total_income, 101_000.0, places=6)
        (california,) = tax_return.state_return.parts
        self.assertEqual(california.state, "CA")
        self.assertAlmostEqual(california.income, 50_500.0, places=6)


class TestAUSResidentWithoutAState(unittest.TestCase):
    """A U.S. resident who names no state is taxed by the default state (``DEFAULT``: 6% of the federal base) whatever
    other country the model holds; only the months lived outside the U.S. escape state tax.

    **A full year.** Dan lives in the U.S. without a state and earns $100,000 in 2026, with a 1,000 ZYD bank account
    (so the model has two countries). Federal base 100,000 - 16,100 = 83,900; state tax 6% x 83,900 = **5,034**, as in
    the same household without the ZYD account.

    **A year begun abroad.** Al, a U.S. citizen, lives in ZY from January to June on a ZY job of 800,000 ZYD a year
    (400,000 ZYD, $50,000) and in the U.S. without a state from July on a U.S. job of $100,000 a year ($50,000). The
    default state's part-year return taxes its share of the full-year tax on the year's income: 6% x (100,000 - 16,100)
    = 5,034, times 50,000 / 100,000: **2,517**. The ZY months are taxed by no state.
    """

    def _dan(self, *, zyd: bool):
        register_stub_countries(self)
        model = _model()
        dan = _person(model, "Dan", 40, country="US")
        BankAccount(dan, company="US Bank", balance=50_000, interest_pct=0.0)
        if zyd:
            BankAccount(dan, company="ZY Bank", balance=1_000, interest_pct=0.0, jurisdiction="ZY", currency="ZYD")
        Job(dan, company="US Works", salary=Salary(model, base_annual=100_000))
        _run(self, model)
        self.assertEqual(model.multi_country, zyd)
        return model.tax_returns[(2026, dan.unique_id)]

    def test_a_full_year_is_taxed_by_the_default_state(self):
        alone = self._dan(zyd=False)
        self.doCleanups()
        with_zyd = self._dan(zyd=True)
        for tax_return in (alone, with_zyd):
            self.assertEqual(tax_return.state_return.state, "DEFAULT")
            self.assertAlmostEqual(tax_return.state_tax, 5_034.0, places=6)

    def test_the_us_months_of_a_year_begun_abroad_are_taxed_by_the_default_state(self):
        register_stub_countries(self)
        model = _model()
        al = _person(model, "Al", 40, country="ZY", citizenships=["US"], residency=[("2026-07", Jurisdiction("US"))])
        BankAccount(al, company="ZY Bank", balance=100_000, interest_pct=0.0)
        BankAccount(al, company="US Bank", balance=50_000, interest_pct=0.0, jurisdiction="US", currency="USD")
        Job(al, company="ZY Works", salary=Salary(model, base_annual=800_000), end_year="2026-06")
        Job(
            al, company="US Works", salary=Salary(model, base_annual=100_000), start_year="2026-07",
            jurisdiction="US", currency="USD",
        )  # fmt: skip
        _run(self, model)
        tax_return = model.tax_returns[(2026, al.unique_id)]
        (default,) = tax_return.state_return.parts
        self.assertEqual(default.state, "DEFAULT")
        self.assertAlmostEqual(default.income, 50_000.0, places=6)
        self.assertAlmostEqual(tax_return.state_tax, 2_517.0, places=6)


class TestASpousalIRA(unittest.TestCase):
    """The IRA limit of a spouse without pay on a joint return (IRC §219(c)): the couple's compensation counts.

    **A Texas couple with a ZYD bank account** (so the model has two countries): Al earns $100,000, Bea none and puts
    $7,000 in a traditional IRA in June. Nothing is excluded, so the U.S.-only rules apply: the contribution stays and is
    deducted. Taxable 100,000 - 32,200 - 7,000 = 60,800; tax 10% x 24,800 + 12% x 36,000 = **6,800**.

    **The same couple in ZY**, both U.S. citizens, with Form 2555 elected: Al earns 1,200,000 ZYD ($150,000), of which
    132,900 is excluded, leaving $17,100 of U.S.-taxable compensation. Bea's $7,000 contribution is within the couple's
    17,100 (her own 0 plus Al's 17,100 less his own IRA contributions, none), so it stays. Were all of Al's pay excluded
    (480,000 ZYD, $60,000), her limit would be 0 and the contribution would be returned.
    """

    def _couple(self, *, abroad: bool, wages: float):
        register_stub_countries(self)
        model = _model()
        place = {"country": "ZY", "citizenships": ["US"]} if abroad else {"state": "TX"}
        al = _person(model, "Al", **place)
        bea = Person(al.family, "Bea", 50, 65, Spending(model, base_annual=0.0), **place)
        al.get_married(bea)
        if abroad:
            BankAccount(al, company="ZY Bank", balance=100_000, interest_pct=0.0)
            al.connect_country("US").elect("foreign_earned_income_exclusion")
            bea.connect_country("US").elect("foreign_earned_income_exclusion")
            Job(al, company="ZY Works", salary=Salary(model, base_annual=wages))
        else:
            BankAccount(al, company="US Bank", balance=50_000, interest_pct=0.0)
            BankAccount(al, company="ZY Bank", balance=1_000, interest_pct=0.0, jurisdiction="ZY", currency="ZYD")
            Job(al, company="US Works", salary=Salary(model, base_annual=wages))
        ira = TraditionalIRA(owner=bea, balance=0, growth_pct=0, jurisdiction="US", currency="USD")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            ira.contribute(7_000)
        _run(self, model)
        self.assertTrue(model.multi_country)
        return model.tax_returns[(2026, al.unique_id)], ira

    def test_a_couple_with_nothing_excluded_keeps_the_us_only_rule(self):
        tax_return, ira = self._couple(abroad=False, wages=100_000)
        self.assertEqual(tax_return.filing_status, "MARRIED_FILING_JOINTLY")
        self.assertAlmostEqual(ira.balance, 7_000.0, places=6)
        self.assertAlmostEqual(tax_return.taxable_income, 60_800.0, places=6)
        self.assertAlmostEqual(tax_return.federal_tax, 6_800.0, places=6)

    def test_the_spouses_us_taxable_pay_counts_on_a_joint_return(self):
        _return, ira = self._couple(abroad=True, wages=1_200_000)
        self.assertAlmostEqual(ira.balance, 7_000.0, places=6)
        self.doCleanups()
        _return, ira = self._couple(abroad=True, wages=480_000)
        self.assertEqual(ira.balance, 0.0)


class TestRefundableCreditsAbroad(unittest.TestCase):
    """The earned income credit needs a main home in the U.S. for more than half the year (IRC §32(c)(1)(A)(ii)(I),
    §32(c)(3)(C)) and is barred with Form 2555 (§32(c)(1)(C)); the refundable child tax credit is barred with Form 2555
    (§24(d)(3)).

    Sam, a U.S. citizen, head of household with two children (born 2018 and 2020), earns 160,000 ZYD ($20,000) from a
    ZY job. 2026's EITC for two children is the maximum, **7,316**, at earned income and AGI of 20,000 (over the 18,290
    earned income amount, under the 23,890 phase-out start). The refundable child tax credit is 15% x (20,000 - 2,500)
    = **2,625** (under the 2 x 1,700 maximum); his tax is 0 (20,000 is under the 24,150 standard deduction).

    * In ZY all year: no EITC; the refundable child tax credit **2,625** stays.
    * In ZY all year with Form 2555 (all 20,000 excluded): neither.
    * In ZY until May and in Texas from June (seven months), working remotely: the EITC **7,316**; until June (six
      months): none.
    """

    def _credits(self, *, feie: bool = False, back: str | None = None):
        register_stub_countries(self)
        model = _model()
        residency = [(back, Jurisdiction("US", "TX"))] if back else []
        sam = _person(model, "Sam", 35, 67, country="ZY", citizenships=["US"], residency=residency)
        sam.add_child("Kid1", birth_year=2018)
        sam.add_child("Kid2", birth_year=2020)
        BankAccount(sam, company="ZY Bank", balance=500_000, interest_pct=0.0)
        Job(sam, company="ZY Works", salary=Salary(model, base_annual=160_000), remote_from=["US"])
        if feie:
            sam.connect_country("US").elect("foreign_earned_income_exclusion")
        _run(self, model)
        tax_return = model.tax_returns[(2026, sam.unique_id)]
        self.assertEqual(tax_return.filing_status, "HEAD_OF_HOUSEHOLD")
        refundable = tax_return.credits_refundable
        return refundable.get("earned_income_credit", 0.0), refundable.get("child_tax_credit", 0.0)

    def test_no_eitc_abroad_and_no_refundable_credit_with_the_exclusion(self):
        self.assertEqual(self._credits(), (0.0, 2_625.0))
        self.doCleanups()
        self.assertEqual(self._credits(feie=True), (0.0, 0.0))

    def test_the_eitc_needs_more_than_six_months_at_home(self):
        self.assertEqual(self._credits(back="2026-06"), (7_316.0, 2_625.0))
        self.doCleanups()
        self.assertEqual(self._credits(back="2026-07"), (0.0, 2_625.0))


class TestTheExclusionInModifiedAGI(unittest.TestCase):
    """The excluded foreign earned income is added back to every modified AGI that names §911.

    * **Net investment income tax** (§1411(d)): Sam, a U.S. citizen in ZY, earns 1,040,000 ZYD ($130,000), all
      excluded with Form 2555, and $150,000 of U.S. dividends. MAGI 150,000 + 130,000 = 280,000: 3.8% x min(150,000,
      280,000 - 200,000) = **3,040**, as without the election.
    * **Social Security** (§86(b)(2)(A)): Ty, 67, in ZY, earns 400,000 ZYD ($50,000), all excluded, and Social Security
      of B dollars. Provisional income 50,000 + B / 2 is over the 34,000 upper base, so 85% x B is taxable (the lesser
      of that and 85% x (provisional - 34,000) + 4,500). Without the add-back it would be B / 2, under 25,000: none.
    * **The Roth limit** (§408A(c)(3)(B)(i), through §219(g)(3)(A)(ii)): Sam earns 1,360,000 ZYD ($170,000), 132,900
      excluded, and puts $7,000 in a Roth IRA. MAGI 170,000 is over 2026's 168,000 single phase-out end: returned.
    * **The child tax credit** (§24(b)(1)), the saver's credit (§25B(e)) and the education credits (§25A(d)(2)) read
      AGI plus the excluded income: one child on AGI 167,100 with 132,900 excluded is 100,000 over the 200,000
      threshold, a reduction of 5% x 100,000 = 5,000, more than the 2,200 credit.
    """

    def _abroad(self, *, wages: float, age: int = 50, dividends: bool = False, roth: bool = False, ss: bool = False):
        register_stub_countries(self)
        model = _model()
        sam = _person(model, "Sam", age, 70, country="ZY", citizenships=["US"], birth=f"{2026 - age}-01")
        BankAccount(sam, company="ZY Bank", balance=5_000_000, interest_pct=0.0)
        BankAccount(sam, company="US Bank", balance=10_000, interest_pct=0.0, jurisdiction="US", currency="USD")
        Job(sam, company="ZY Works", salary=Salary(model, base_annual=wages))
        if dividends:
            BrokerageAccount(
                sam, company="US Broker", lots=[Lot(3_750_000, 3_750_000, "2020-01")], growth_pct=0.0,
                dividend_yield_pct=4.0, jurisdiction="US", currency="USD",
            )  # fmt: skip
        if ss:
            from ..countries.us.agents.social_security import SocialSecurity

            SocialSecurity(sam, claim_age=67, pia_override_monthly=2_000.0)
        sam.connect_country("US").elect("foreign_earned_income_exclusion")
        account = RothIRA(owner=sam, balance=0, growth_pct=0, jurisdiction="US", currency="USD") if roth else None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            if account is not None:
                account.contribute(7_000)
        _run(self, model)
        return model, model.tax_returns[(2026, sam.unique_id)], account

    def test_the_net_investment_income_tax(self):
        _, tax_return, _ = self._abroad(wages=1_040_000, dividends=True)
        self.assertAlmostEqual(tax_return.total_income, 150_000.0, places=6)
        self.assertAlmostEqual(tax_return.niit, 0.038 * 80_000, places=6)

    def test_the_taxable_part_of_social_security(self):
        _, tax_return, _ = self._abroad(wages=400_000, age=67, ss=True)
        benefits = tax_return.social_security_gross
        self.assertGreater(benefits, 20_000)
        provisional = 50_000 + benefits / 2
        expected = min(0.85 * benefits, 0.85 * (provisional - 34_000) + min(4_500, benefits / 2))
        self.assertAlmostEqual(tax_return.social_security_taxable, round(expected, 2), places=6)

    def test_the_roth_limit(self):
        model, _return, account = self._abroad(wages=1_360_000, roth=True)
        self.assertEqual(account.balance, 0.0)
        frame = model.ledger.to_frame()
        returned = frame[frame.cause == "excess Roth IRA contribution returned (MAGI over the limit)"]
        out = returned[(returned.kind == "withdrawal") & (returned.currency == "USD")]
        self.assertAlmostEqual(out.amount.sum(), 7_000.0, places=6)

    def test_the_credits_modified_agi(self):
        from ..countries.us.tax.credits import ReturnFacts, child_tax_credit_line
        from ..countries.us.tax.federal import FilingStatus

        def credit(excluded: float) -> float:
            facts = ReturnFacts(
                year=2026, filing_status=FilingStatus.SINGLE, agi=167_100.0, tax_before_credits=30_000.0,
                ctc_children=1, foreign_income_excluded=excluded,
            )  # fmt: skip
            return child_tax_credit_line(facts, _model().config_for_year(2026)).total

        self.assertEqual(credit(0.0), 2_200.0)
        self.assertEqual(credit(132_900.0), 0.0)


class TestHeadOfHouseholdWithANonresidentSpouse(unittest.TestCase):
    """A U.S. citizen married to a non-resident alien is treated as unmarried for head of household status (IRC
    §2(b)(2)(B)); the non-resident spouse never is (§2(b)(3)(A)).

    Al, a U.S. citizen, and Bea, a ZY citizen, live in ZY and do not make the joint-filing election. With a child, Al
    files as **head of household** and Bea separately; without one, both file separately.
    """

    def _kinds(self, *, child: bool):
        register_stub_countries(self)
        model = _model()
        al = _person(model, "Al", 40, country="ZY", citizenships=["US"])
        bea = Person(al.family, "Bea", 40, 65, Spending(model, base_annual=0.0), country="ZY", citizenships=["ZY"])
        al.get_married(bea)
        if child:
            al.add_child("Kid", birth_year=2018)
        return [
            (unit.kind, [p.name for p in unit.members]) for unit in us_filing_units(al.family.members, 2026, al.family)
        ]

    def test_the_citizen_is_head_of_household(self):
        self.assertEqual(
            self._kinds(child=True), [("head_of_household", ["Al"]), ("married_filing_separately", ["Bea"])]
        )

    def test_without_a_dependent_both_file_separately(self):
        self.assertEqual(
            self._kinds(child=False),
            [("married_filing_separately", ["Al"]), ("married_filing_separately", ["Bea"])],
        )


class TestTheEstateOfAUSPersonAbroad(unittest.TestCase):
    """Whose estate the U.S. taxes worldwide, and the marital deduction for a spouse who is not a citizen.

    **A non-citizen spouse** (IRC §2056(d)(1)): Dee, a U.S. citizen in Texas, dies in June 2026 leaving $20,000,000
    in a U.S. brokerage account and $100,000 in a U.S. bank to her husband Kit, a ZY citizen living with her. No
    marital deduction without a qualified domestic trust (not modeled): (20,100,000 - 15,000,000) x 40% =
    **2,040,000**. Were Kit a U.S. citizen: **0**.

    **A green-card holder domiciled abroad** (Treas. Reg. §20.0-1(b)): Gus holds a green card but lives in ZY, where he
    dies in June 2026 with 80,000,000 ZYD ($10,000,000) in ZY and $8,000,000 in a U.S. brokerage account; his heir is
    not a spouse. For the estate tax he is a non-resident not a citizen: only the U.S. part, §2001(c) on 8,000,000 =
    345,800 + 40% x 7,000,000 = 3,145,800, less the 13,000 credit: **3,132,800** (not 40% x (18,000,000 - 15,000,000)
    = 1,200,000 on the worldwide estate).
    """

    def _estate_tax(self, frame) -> float:
        paid = frame[frame.sink == "IRS: estate tax"]
        return sum(row.amount / (8.0 if row.currency == "ZYD" else 1.0) for row in paid.itertuples())

    def _dee(self, spouse_citizen: str) -> float:
        register_stub_countries(self)
        model = _model()
        dee = _person(model, "Dee", 80, state="TX")
        kit = Person(
            dee.family, "Kit", 78, 65, Spending(model, base_annual=0.0), state="TX", citizenships=[spouse_citizen]
        )
        dee.get_married(kit)
        BankAccount(kit, company="ZY Bank", balance=1_000, interest_pct=0.0, jurisdiction="ZY", currency="ZYD")
        BankAccount(dee, company="US Bank", balance=100_000, interest_pct=0.0)
        BrokerageAccount(
            dee, company="US Broker", lots=[Lot(20_000_000, 20_000_000, "2020-01")], growth_pct=0.0,
            dividend_yield_pct=0.0,
        )  # fmt: skip
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            dee.die()
        _run(self, model)
        return self._estate_tax(model.ledger.to_frame())

    def test_no_marital_deduction_for_a_spouse_who_is_not_a_citizen(self):
        self.assertAlmostEqual(self._dee("ZY"), 2_040_000.0, places=4)
        self.doCleanups()
        self.assertEqual(self._dee("US"), 0.0)

    def test_a_green_card_holder_living_abroad_is_taxed_on_the_us_estate(self):
        from ..countries.us.estate import tentative_tax
        from ..jurisdiction import Citizenship

        self.assertEqual(tentative_tax(8_000_000), 3_145_800.0)
        register_stub_countries(self)
        model = _model()
        gus = _person(model, "Gus", 80, country="ZY", citizenships=[Citizenship("US", kind="permanent_resident")])
        kit = Person(gus.family, "Kit", 50, 65, Spending(model, base_annual=0.0), country="ZY", citizenships=["ZY"])
        BankAccount(gus, company="ZY Bank", balance=80_000_000, interest_pct=0.0)
        BankAccount(kit, company="Kit Bank", balance=1_000_000, interest_pct=0.0)
        BrokerageAccount(
            gus, company="US Broker", lots=[Lot(8_000_000, 8_000_000, "2020-01")], growth_pct=0.0,
            dividend_yield_pct=0.0, jurisdiction="US", currency="USD",
        )  # fmt: skip
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 6):
                model.step()
            gus.die()
        _run(self, model)
        self.assertAlmostEqual(self._estate_tax(model.ledger.to_frame()), 3_132_800.0, places=4)


class TestAForeignFundsDollarBasis(unittest.TestCase):
    """A foreign fund's mark-to-market is measured in dollars against a dollar basis at the purchase month's rate.

    Sam, a U.S. citizen in ZY, buys a ZY fund for 80,000 ZYD in January 2025, when the dollar buys 8 ZYD: a basis of
    **$10,000**. The fund does not move in ZYD; in 2026 the dollar buys 4. 2025's inclusion is 0 (80,000 / 8 - 10,000);
    2026's is 80,000 / 4 - 10,000 = **$10,000**, ordinary income (converting the ZYD basis at 2026's rate would give 0).
    """

    def test_the_inclusion_follows_the_exchange_rate(self):
        register_stub_countries(self)
        fx = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {2026: 4.0}), "ZZD/ZYD": (2.0, {})}
        model = LifeModel(start_year=2025, end_year=2026, seed=1, checks="strict", config=stub_fx_config(fx))
        sam = _person(model, "Sam", 50, country="ZY", citizenships=["US"])
        BankAccount(sam, company="ZY Bank", balance=10_000, interest_pct=0.0)
        BrokerageAccount(
            sam, company="ZY Fund", lots=[Lot(80_000, 80_000, "2025-01")], growth_pct=0.0, dividend_yield_pct=0.0
        )
        _run(self, model)
        first, second = (model.tax_returns[(year, sam.unique_id)] for year in (2025, 2026))
        self.assertAlmostEqual(first.total_income, 0.0, places=6)
        self.assertAlmostEqual(second.total_income, 10_000.0, places=6)


class TestTheViewAfterAMove(unittest.TestCase):
    """The U.S. view's months follow a move made during the year: Zoe, a ZY citizen, lives in Texas until a move to ZY
    in July, so July to December are non-resident months, whenever the view first read the year."""

    def test_the_months_are_read_again_after_the_move(self):
        from ..countries.us.cross_border import install_views, view_of

        register_stub_countries(self)
        model = _model()
        zoe = _person(model, "Zoe", 40, state="TX", citizenships=["ZY"])
        BankAccount(zoe, company="US Bank", balance=50_000, interest_pct=0.0)
        BankAccount(zoe, company="ZY Bank", balance=10_000, interest_pct=0.0, jurisdiction="ZY", currency="ZYD")
        Job(zoe, company="US Works", salary=Salary(model, base_annual=60_000), end_year="2026-06")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) < (2026, 7):
                model.step()
            install_views([zoe])
            view = view_of(zoe)
            self.assertEqual(view.kinds, [RESIDENT] * 12)
            zoe.move(Jurisdiction("ZY"))
        self.assertEqual(view.kinds, [RESIDENT] * 6 + [NONRESIDENT] * 6)
        self.assertEqual(view.kinds, us_kinds(zoe, 2026))


if __name__ == "__main__":
    unittest.main()
