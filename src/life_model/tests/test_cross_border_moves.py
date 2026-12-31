# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Departure and arrival rules, a retiree drawing from abroad, health gaps, foreign accounts and currency in the tax
base, run with the stub countries ZZ and ZY under strict checks with per-currency conservation.

Rates are fixed at 2 ZYD per ZZD (4 ZZD and 8 ZYD per USD), with no spread, unless a test says otherwise. ZZ taxes
residents 10% and a non-resident's ZZ-source pension 15%; ZY taxes residents 10% up to 10,000 ZYD and 30% above.

Worksheet
=========

**A ZZ citizen emigrates to ZY in July** (:class:`TestAnEmigrantInJuly`). Ema lives in ZZ, earns 5,000 ZZD a month
from a ZZ job (which ends with the move) and a ZY pension of 1,000 ZYD a month, and holds a ZZD fund worth 30,000
(cost 10,000) that does not grow. She moves to ZY in July 2030 and sells 15,000 ZZD of the fund in October. ZZ deems
the fund sold at departure; ZY resets its average-cost pool to the value on arrival and prorates its 1,000 ZYD personal
credit by the months it taxes her.

* **ZZ (resident January-June).** Wages 30,000, the pension's 6,000 ZYD = 3,000 ZZD, the deemed gain
  30,000 - 10,000 = 20,000: income 53,000, tax **5,300 ZZD**. ZZ's own basis of the fund is now 30,000; the October
  sale is a non-resident's capital gain, which ZZ does not tax.
* **ZY (resident July-December).** The pension's 6,000 ZYD; the sale: proceeds 15,000 ZZD = 30,000 ZYD against half of
  the 60,000 ZYD pool = 0 gain (the engine's gain is 10,000 ZZD). Tax 600, less the personal credit prorated to
  1,000 x 6 / 12 = 500: **100 ZYD**.

**A ZZ retiree in ZY** (:class:`TestARetireeAbroad`). Rae (born 1956-01) is a ZZ citizen living in ZY. Her ``zz_rif`` of
150,000 ZZD pays its minimum, 150,000 / (90 - 74) = 9,375 ZZD in 2030 (781.25 a month). ZZ's pension here is a flat 300
ZZD a month after 10 years of coverage, paid abroad on 5 years of its own record; she has 6 ZZ years and 8 years in a
ZY coverage program the treaty links to it. The treaty caps a periodic pension's source tax at 10% and leaves public
pensions to the residence country.

* **Totalized eligibility:** 6 + 8 = 14 years, so the pension is 300 x 6 / 14 = **128.57 ZZD** a month (1,542.86 a
  year); with only 4 ZZ years it is eligible (4 + 8 = 12) but not paid abroad.
* **ZZ:** 10% (not 15%) withheld from each minimum, 78.125 a month, **937.50** in the year, its final tax; nothing from
  the public pension.
* **ZY:** income 2 x (9,375 + 1,542.86) = 21,835.71 ZYD; tax 1,000 + 30% x 11,835.71 = 4,550.71; credit 2 x 937.50 =
  1,875: **2,675.71 ZYD**.

**A move into a waiting period** (:class:`TestAHealthWaitingPeriod`). Hal moves from ZY (no public health model) to
ZZ in July 2030; ZZ covers a new resident after **3** months, at 1,200 ZZD a year. Without a bridge plan he is
uncovered July-September and pays ZZ's premium from October: **300 ZZD**. With a bridge plan of 3 months at 150 ZZD,
he pays **450** for July-September, then the same 300. Had ZY covered him abroad, there would be no gap.

**A foreign account by default** (:class:`TestAForeignAccountByDefault`). Zoe lives in ZY with a ``zz_tfsa`` of 10,000
ZZD growing 12% a year. ZY has no rule for it and, by default, taxes its growth every year: 1,200 ZZD = 2,400 ZYD, tax
**240 ZYD**; under a treaty that recognizes tax-free savings as deferred when the owner elects it, and with the
election, **0**.

**An exchange gain on a loan** (:class:`TestAnExchangeGainOnALoan`). Lou lives in ZY with a ZZD loan of 12,000 at 0%
over two years (500 a month), taken in January 2030 at 2 ZYD per ZZD; in 2031 the rate is 1.6. 2031's 6,000 ZZD of
principal cost 6,000 x 1.6 = 9,600 ZYD against 12,000 when borrowed: a gain of 2,400, of which ZY taxes the part above
its 200 de-minimis: 2,200, tax **220 ZYD**.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.pension import Pension
from ..account.registered import RegisteredAccount
from ..checks import assert_conservation
from ..countries.treaties import Article, Recognition, Treaty, register_treaty, unregister_treaty
from ..cross_border import (
    DeemedDisposition,
    ForeignAccountDefault,
    ForeignTaxCredit,
    FxConversion,
    FxGainRule,
    asset_fx_gain,
    short_term_resident,
    situated_in,
)
from ..debt.car_loan import CarLoan
from ..health_system import coverage_gap_months
from ..healthcare.public_coverage import BridgeCoverage, PublicHealthCoverage
from ..insurance.public_pension import PublicPensionClaim
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..public_pension import PublicPensionDefaults, Totalization
from ..spec.io import loads
from ..spec.validate import validate_spec
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZZ_RIF, ZZ_TFSA
from .stub_countries.zy import ZY_PERSONAL_CREDIT, ZYTaxSystem, register_zy
from .stub_countries.zz import ZZCoveragePension, ZZHealthSystem, ZZTaxSystem, register_zz, zz_nonresident


def _model(end_year: int = 2030, fx=None) -> LifeModel:
    return LifeModel(start_year=2030, end_year=end_year, seed=1, checks="strict", config=stub_fx_config(fx))


def _quiet(fn, *args):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return fn(*args)


def _step_to(model, year: int, month: int) -> None:
    while (model.year, model.month) < (year, month):
        _quiet(model.step)


def _person(model, name, age, country, **kwargs) -> Person:
    return Person(Family(model), name, age, 65, Spending(model, base_annual=0.0), country=country, **kwargs)


def _checked(test, model) -> None:
    test.assertEqual(model.invariant_violations, [])
    assert_conservation(model, monthly=True)


class TestAnEmigrantInJuly(unittest.TestCase):
    def test_a_deemed_disposition_at_departure_and_a_basis_reset_on_arrival(self):
        zz, zy = register_stub_countries(
            self,
            zz=ZZTaxSystem(departure=DeemedDisposition()),
            zy=ZYTaxSystem(
                average_cost=True, steps_up_on_arrival=True, personal_credit=ZY_PERSONAL_CREDIT, prorate_part_year=True
            ),
        )
        model = _model()
        ema = _person(model, "Ema", 60, "ZZ", citizenships=["ZZ"])
        BankAccount(ema, company="ZZ Bank", balance=10_000, interest_pct=0.0)
        Job(ema, company="ZZ Works", salary=Salary(model, base_annual=60_000))
        Pension(ema, company="ZY Fund", vesting_years=0, benefit_annual=12_000, start_age=59, jurisdiction="ZY")
        fund = BrokerageAccount(
            ema, company="ZZ Fund", lots=[Lot(30_000, 10_000, "2020-01")], growth_pct=0.0, dividend_yield_pct=0.0
        )
        _step_to(model, 2030, 7)
        ema.move(Jurisdiction("ZY"))
        self.assertEqual(zz.deemed(model)[(ema.unique_id, 2030)], [(7, 20_000.0, "ZZ")])
        self.assertEqual([basis for _, basis in zz.lot_basis(model).values()], [30_000.0])
        self.assertEqual(zy.pools(model)[id(fund)][1], 60_000.0)
        _step_to(model, 2030, 10)
        ema.withdraw_from_brokerage_accounts(15_000)
        _quiet(model.run)
        _checked(self, model)
        zz_return = zz.settled[(2030, ema.unique_id)][0]
        self.assertAlmostEqual(zz_return.detail.deemed_gain, 20_000.0, places=6)
        self.assertAlmostEqual(zz_return.detail.resident_income, 53_000.0, places=6)
        self.assertAlmostEqual(zz_return.total, 5_300.0, places=6)
        zy_return = zy.settled[(2030, ema.unique_id)][0]
        self.assertAlmostEqual(zy_return.detail.pool_gains, 0.0, places=6)
        self.assertAlmostEqual(zy_return.detail.income, 6_000.0, places=6)
        self.assertAlmostEqual(zy_return.credits_nonrefundable_used, 500.0, places=6)
        self.assertAlmostEqual(zy_return.total, 100.0, places=6)
        # The engine's lot keeps its basis: its gain on the sale is 10,000 ZZD.
        self.assertEqual([lot.cost_basis for lot in fund.lots], [5_000.0])

    def test_exemptions_read_the_timeline_and_the_situs(self):
        register_stub_countries(self)
        model = _model()
        ema = _person(model, "Ema", 70, "ZZ")
        fund = BrokerageAccount(ema, company="ZZ Fund", balance=1_000, growth_pct=0.0, jurisdiction="ZZ")
        self.assertTrue(short_term_resident("ZY")(fund, ema, (2030, 7)))
        self.assertFalse(short_term_resident("ZZ")(fund, ema, (2030, 7)))
        self.assertTrue(short_term_resident("ZZ", months=200)(fund, ema, (2030, 7)))
        self.assertTrue(situated_in("ZZ")(fund, ema, (2030, 7)))
        self.assertFalse(situated_in("ZY")(fund, ema, (2030, 7)))
        with self.assertRaises(ValueError):
            DeemedDisposition(at="cost")


class _FlatZZPension(ZZCoveragePension):
    """A ZZ pension of a flat 300 ZZD a month after 10 years of coverage, paid abroad on 5 years of its own record."""

    minimum_years = 10.0
    abroad_minimum_years = 5.0

    def benefit(self, claim) -> float:
        return 300.0

    def benefit_for_periods(self, claim, periods):
        return 300.0


class _ZYCoverage(PublicPensionDefaults):
    """A ZY coverage program (the ZY periods the treaty links to the ZZ pension)."""

    program = "zy_coverage"
    country = "ZY"
    currency = "ZYD"
    name = "ZY coverage"

    def benefit(self, claim) -> float:
        return 0.0


class TestARetireeAbroad(unittest.TestCase):
    def _run(self, zz_years: int):
        nonresident = zz_nonresident(
            rates_pct={"pension": 15.0, "pension_lump_sum": 15.0, "public_pension": 15.0},
            at_payment={"account", "public_pension"},
        )
        zz_pension, zy_coverage = _FlatZZPension(), _ZYCoverage()
        zz = register_zz(self, system=ZZTaxSystem(nonresident=nonresident), pension=zz_pension).tax_system
        zy = register_zy(self, system=ZYTaxSystem(taxes_public_pensions=True), pensions=(zy_coverage,)).tax_system
        treaty = Treaty(
            {"ZZ", "ZY"},
            articles={"pension": {"source_cap_pct": 10}, "public_pension": Article("residence")},
            totalization=Totalization(frozenset({frozenset({"zz_pension", "zy_coverage"})})),
        )
        register_treaty(treaty, test_only=True)
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model()
        rae = _person(model, "Rae", 74, "ZY", citizenships=["ZZ"], birth="1956-01")
        BankAccount(rae, company="ZY Bank", balance=10_000, interest_pct=0.0)
        rif = RegisteredAccount(rae, ZZ_RIF, balance=150_000, opening_room=0.0, growth_pct=0.0)
        for year in range(2010, 2010 + zz_years):
            zz_pension.record_for(rae).add(40_000.0, year)
        for year in range(2015, 2023):
            zy_coverage.record_for(rae).add(50_000.0, year)
        claim = PublicPensionClaim(rae, "zz_pension", claim_age=65)
        _quiet(model.run)
        _checked(self, model)
        return zz, zy, rae, rif, claim

    def test_treaty_caps_totalized_eligibility_and_payment_abroad(self):
        zz, zy, rae, rif, claim = self._run(zz_years=6)
        self.assertTrue(claim.eligible)
        self.assertAlmostEqual(rif.balance, 150_000 - 9_375, places=6)
        frame = rae.model.ledger.to_frame()
        paid = frame[frame.source == "ZZ pension"]
        self.assertEqual(len(paid), 12)
        self.assertAlmostEqual(paid.amount.sum(), 300 * 6 / 14 * 12, places=4)
        withheld = frame[frame.cause == "ZZ non-resident tax withheld"]
        self.assertEqual(len(withheld), 12)
        self.assertAlmostEqual(withheld.amount.sum(), 937.5, places=6)
        zz_return = zz.settled[(2030, rae.unique_id)][0]
        self.assertAlmostEqual(zz_return.detail.nonresident_tax, 937.5, places=6)
        self.assertAlmostEqual(zz_return.balance_due, 0.0, places=6)
        zy_return = zy.settled[(2030, rae.unique_id)][0]
        self.assertAlmostEqual(zy_return.detail.income, 2 * (9_375 + 300 * 6 / 14 * 12), places=4)
        self.assertAlmostEqual(zy_return.foreign_tax_credit, 1_875.0, places=6)
        self.assertAlmostEqual(zy_return.total, 2_675.71, places=2)

    def test_eligible_by_totalization_but_not_paid_abroad(self):
        _zz, _zy, rae, _rif, claim = self._run(zz_years=4)
        self.assertTrue(claim.eligible)
        frame = rae.model.ledger.to_frame()
        self.assertTrue(frame[frame.source == "ZZ pension"].empty)


class TestAHealthWaitingPeriod(unittest.TestCase):
    #: The three ways a move happens: ``Person.move`` between steps, ``Person.move_residence`` (a spec's move event:
    #: the residence changes from the start of the month and the move's steps run in its events stage) and a dated
    #: residency entry.
    FORMS = ("move", "move_residence", "timeline")

    def _run(self, bridge=None, form="move"):
        health = ZZHealthSystem()
        health.waiting_period_months = 3
        register_zz(self, health_system=health)
        register_zy(self)
        model = _model()
        timeline = {"residency": [("2030-07", Jurisdiction("ZZ"))]} if form == "timeline" else {}
        hal = Person(Family(model), "Hal", 50, 65, Spending(model, base_annual=1_200.0), country="ZY", **timeline)
        BankAccount(hal, company="ZY Bank", balance=20_000, interest_pct=0.0)
        BankAccount(hal, company="ZZ Bank", balance=5_000, interest_pct=0.0, jurisdiction="ZZ")
        coverage = PublicHealthCoverage(hal)
        _step_to(model, 2030, 7)
        if form == "move":
            hal.move(Jurisdiction("ZZ"), bridge_coverage=bridge)
        elif form == "move_residence":
            hal.move_residence(Jurisdiction("ZZ"), bridge_coverage=bridge)
        _quiet(model.run)
        _checked(self, model)
        (switched,) = [e for e in model.event_log.list if e.kind == EventKind.HEALTH_SYSTEM_SWITCHED]
        return model, coverage, switched

    def test_no_coverage_during_the_wait(self):
        """However the move happens, July to September are uncovered and October to December cost 100 ZZD each:
        **300 ZZD**, $75."""
        for form in self.FORMS:
            self.doCleanups()
            with self.subTest(form):
                _, coverage, switched = self._run(form=form)
                self.assertEqual(switched.details["coverage_gap_months"], 3)
                self.assertNotIn("bridge_months", switched.details)
                self.assertAlmostEqual(coverage.stat_medical_costs, 75.0, places=6)

    def test_a_bridge_plan_covers_the_gap(self):
        """The bridge plan charges July to September, 3 x 150 = **450 ZZD**, and the public premium starts in October:
        **300 ZZD**. In dollars, $112.50 and $75."""
        for form in self.FORMS[:2]:
            self.doCleanups()
            with self.subTest(form):
                model, coverage, switched = self._run({"months": 3, "monthly_premium": 150.0}, form=form)
                self.assertEqual(switched.details["bridge_months"], 3)
                (bridge,) = [a for a in model.agents if isinstance(a, BridgeCoverage)]
                self.assertEqual(bridge.charged, 3)
                self.assertAlmostEqual(bridge.stat_medical_costs, 112.5, places=6)
                self.assertAlmostEqual(coverage.stat_medical_costs, 75.0, places=6)

    def test_a_system_that_covers_abroad_leaves_no_gap(self):
        health = ZZHealthSystem()
        health.waiting_period_months = 3
        register_zz(self, health_system=health)
        register_zy(self)
        self.assertEqual(coverage_gap_months("ZY", "ZZ"), 3)
        self.assertEqual(coverage_gap_months("ZZ", "ZY"), 0)
        health.covers_abroad = True
        self.assertEqual(coverage_gap_months("ZZ", "ZZ"), 0)


class TestAForeignAccountByDefault(unittest.TestCase):
    def _run(self, treaty: bool):
        _zz, zy = register_stub_countries(self, zy=ZYTaxSystem(foreign_account_default=ForeignAccountDefault()))
        if treaty:
            recognition = Recognition("tax_free_savings", "zz_tfsa_election")
            register_treaty(Treaty({"ZZ", "ZY"}, deferral_recognition={"ZY": (recognition,)}), test_only=True)
            self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model()
        zoe = _person(model, "Zoe", 50, "ZY")
        BankAccount(zoe, company="ZY Bank", balance=10_000, interest_pct=0.0)
        tfsa = RegisteredAccount(zoe, ZZ_TFSA, balance=10_000, opening_room=0.0, growth_pct=12.0)
        if treaty:
            zoe.connect_country("ZY").elect("zz_tfsa_election")
        _quiet(model.run)
        _checked(self, model)
        return zy, zoe, tfsa

    def test_growth_is_taxed_every_year(self):
        zy, zoe, tfsa = self._run(treaty=False)
        self.assertEqual(zy.treatment_source(ZZ_TFSA, zoe, 2030), "default")
        self.assertEqual(tfsa.classes(2030), ("taxable",))
        self.assertAlmostEqual(tfsa.balance, 11_200.0, places=6)
        result = zy.settled[(2030, zoe.unique_id)][0]
        self.assertAlmostEqual(result.detail.income, 2_400.0, places=6)
        self.assertAlmostEqual(result.total, 240.0, places=6)

    def test_a_treaty_election_defers_it(self):
        zy, zoe, tfsa = self._run(treaty=True)
        self.assertEqual(zy.treatment_source(ZZ_TFSA, zoe, 2030), "treaty")
        self.assertEqual(tfsa.classes(2030), ("tax_deferred",))
        self.assertAlmostEqual(zy.settled[(2030, zoe.unique_id)][0].total, 0.0, places=6)

    def _new_account(self, opened_in: int):
        """Zoe (in ZY, 100,000 ZYD in the bank) opens an empty ``zz_tfsa`` growing 12% in month ``opened_in`` of 2030
        and puts 5,000 ZZD of new money into it at once, before that month's step."""
        _zz, zy = register_stub_countries(self, zy=ZYTaxSystem(foreign_account_default=ForeignAccountDefault()))
        model = _model()
        zoe = _person(model, "Zoe", 50, "ZY")
        BankAccount(zoe, company="ZY Bank", balance=100_000, interest_pct=0.0)
        _step_to(model, 2030, opened_in)
        tfsa = RegisteredAccount(zoe, ZZ_TFSA, balance=0, opening_room=10_000.0, growth_pct=12.0)
        self.assertEqual(tfsa.contribute(5_000.0, explicit=True), 5_000.0)
        _quiet(model.run)
        _checked(self, model)
        return zy.settled[(2030, zoe.unique_id)][0], tfsa

    def test_the_growth_of_an_account_funded_before_the_first_step(self):
        """Opened empty at the start and funded with 5,000 before January's step: the balance grows to
        5,000 x 1.12 = 5,600. Growth = 5,600 - 0 (opening balance) + 0 (withdrawals) - 5,000 (contributions) = 600 ZZD
        = 1,200 ZYD; tax 10% x 1,200 = **120 ZYD** (not a negative income from counting the 5,000 twice)."""
        result, tfsa = self._new_account(1)
        self.assertAlmostEqual(tfsa.balance, 5_600.0, places=6)
        self.assertAlmostEqual(result.detail.income, 1_200.0, places=6)
        self.assertAlmostEqual(result.total, 120.0, places=6)

    def test_the_growth_of_an_account_opened_in_july(self):
        """Opened empty in July and funded with 5,000: six months at 12% a year give 5,000 x 1.12 ** 0.5 = 5,291.50.
        Growth = 5,291.50 - 0 + 0 - 5,000 = 291.50 ZZD = 583.01 ZYD; tax **58.30 ZYD**."""
        result, tfsa = self._new_account(7)
        growth = 5_000 * 1.12**0.5 - 5_000
        self.assertAlmostEqual(tfsa.balance, 5_000 + growth, places=6)
        self.assertAlmostEqual(result.detail.income, 2 * growth, places=6)
        self.assertAlmostEqual(result.total, 0.2 * growth, places=6)


class TestATreatyDeferredWithdrawal(unittest.TestCase):
    def test_the_earnings_are_income_where_the_treaty_defers_the_account(self):
        """Zoe lives in ZY with a ``zz_tfsa`` of 10,000 ZZD (all contributions) growing 12% a year; the treaty
        recognizes tax-free savings as deferred in ZY and she made the election. ZZ's own view of the kind is
        tax-free, so a withdrawal books nothing by ZZ's treatment; ZY's deferred view makes the earnings ordinary.

        * 2030: the growth is deferred in ZY: tax **0**.
        * June 2031: she withdraws the whole balance, 10,000 x 1.12 ** (17 / 12) = 11,741.55 ZZD (17 months of
          growth), of which 10,000 is contributions (free) and 1,741.55 earnings: 3,483.10 ZYD of income, tax
          10% = **348.31 ZYD**.
        """
        _zz, zy = register_stub_countries(self, zy=ZYTaxSystem(foreign_account_default=ForeignAccountDefault()))
        recognition = Recognition("tax_free_savings", "zz_tfsa_election")
        register_treaty(Treaty({"ZZ", "ZY"}, deferral_recognition={"ZY": (recognition,)}), test_only=True)
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model(2031)
        zoe = _person(model, "Zoe", 50, "ZY")
        bank = BankAccount(zoe, company="ZY Bank", balance=10_000, interest_pct=0.0)
        tfsa = RegisteredAccount(zoe, ZZ_TFSA, balance=10_000, opening_room=0.0, growth_pct=12.0)
        zoe.connect_country("ZY").elect("zz_tfsa_election")
        _step_to(model, 2031, 6)
        balance = tfsa.balance
        self.assertAlmostEqual(balance, 10_000 * 1.12 ** (17 / 12), places=6)
        net = tfsa.pay_out(balance)
        self.assertAlmostEqual(net, balance, places=6)
        bank.balance += model.ledger.post_transfer(net, tfsa, bank, FlowKind.TRANSFER, cause="withdrawal", agent=zoe)
        self.assertEqual([e for e in zoe.income.entries if e.source == "zz_tfsa"], [])
        _quiet(model.run)
        _checked(self, model)
        self.assertAlmostEqual(zy.settled[(2030, zoe.unique_id)][0].total, 0.0, places=6)
        result = zy.settled[(2031, zoe.unique_id)][0]
        earnings = balance - 10_000
        self.assertAlmostEqual(result.detail.income, 2 * earnings, places=6)
        self.assertAlmostEqual(result.detail.foreign_income, 2 * earnings, places=6)
        self.assertAlmostEqual(result.total, 0.2 * earnings, places=6)

    def test_a_withdrawal_is_booked_by_the_kind_it_was_made_under(self):
        """Zoe (in ZY) withdraws 1,000 ZZD of earnings from a ``zz_rsp`` in March: ZZ and ZY both tax it as ordinary
        income, so ZY keeps ZZ's entry (2,000 ZYD). If the account then becomes a ``zz_tfsa`` (ZZ: free; ZY under
        the treaty: deferred), ZY re-books only withdrawals of that kind: the March one stays ZZ's, counted once."""
        from ..cross_border import withdrawal_entries
        from .stub_countries.accounts import ZZ_RSP

        _zz, zy = register_stub_countries(self)
        recognition = Recognition("tax_free_savings", "zz_tfsa_election")
        register_treaty(Treaty({"ZZ", "ZY"}, deferral_recognition={"ZY": (recognition,)}), test_only=True)
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        model = _model(2030)
        zoe = _person(model, "Zoe", 65, "ZY")
        zoe.connect_country("ZY").elect("zz_tfsa_election")
        plan = RegisteredAccount(zoe, ZZ_RSP, balance=10_000, basis=0.0, opening_room=0.0, growth_pct=0.0)
        _step_to(model, 2030, 3)
        plan.distribute(1_000)
        (booked,) = [e for e in zoe.income.entries if e.source == "zz_rsp"]
        plan.kind = ZZ_TFSA
        codes, entries = withdrawal_entries(zy, zoe, 2030)
        self.assertEqual((codes, entries), (frozenset(), []))
        self.assertAlmostEqual(booked.amount, 1_000.0, places=6)


#: 2 ZYD per ZZD in 2030, 1.6 in 2031.
_LOAN_FX = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {}), "ZZD/ZYD": (2.0, {2031: 1.6})}


class TestAnExchangeGainOnALoan(unittest.TestCase):
    def test_the_gain_above_the_de_minimis_is_taxed(self):
        fx = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {}), "ZZD/ZYD": (2.0, {2031: 1.6})}
        _zz, zy = register_stub_countries(self, zy=ZYTaxSystem(fx_gain_rule=FxGainRule(de_minimis=200.0)))
        model = _model(2031, fx)
        lou = _person(model, "Lou", 50, "ZY")
        BankAccount(lou, company="ZY Bank", balance=50_000, interest_pct=0.0)
        CarLoan(lou, original_amount=12_000, term_years=2, rate_pct=0.0, jurisdiction="ZZ")
        _quiet(model.run)
        _checked(self, model)
        (gain,) = zy.fx_gains(lou, 2031)
        self.assertAlmostEqual(gain, 2_400.0, places=6)
        result = zy.settled[(2031, lou.unique_id)][0]
        self.assertAlmostEqual(result.detail.income, 2_200.0, places=6)
        self.assertAlmostEqual(result.total, 220.0, places=6)
        self.assertAlmostEqual(zy.settled[(2030, lou.unique_id)][0].total, 0.0, places=6)

    def test_a_refinance_repays_the_old_loan(self):
        """Lou's ZZD loan of 12,000 (0%, 500 a month from January 2030, at 2 ZYD per ZZD) has 3,000 left in July
        2031, when he refinances it over a year (250 a month). 2031's repayments of the loan borrowed in 2030 are the
        3,000 paid January to June and the 3,000 the refinance repays: 6,000 x (2 - 1.6) = **2,400 ZYD**; the new
        loan's 1,500 was borrowed at 1.6: no gain. Taxed above 200: 2,200, tax **220 ZYD**."""
        _zz, zy = register_stub_countries(self, zy=ZYTaxSystem(fx_gain_rule=FxGainRule(de_minimis=200.0)))
        model = _model(2031, _LOAN_FX)
        lou = _person(model, "Lou", 50, "ZY")
        BankAccount(lou, company="ZY Bank", balance=50_000, interest_pct=0.0)
        loan = CarLoan(lou, original_amount=12_000, term_years=2, rate_pct=0.0, jurisdiction="ZZ")
        _step_to(model, 2031, 7)
        self.assertAlmostEqual(loan.principal, 3_000.0, places=6)
        loan.refinance(0.0, term_months=12)
        _quiet(model.run)
        _checked(self, model)
        self.assertAlmostEqual(loan.principal, 1_500.0, places=6)
        self.assertAlmostEqual(loan.principal_paid_this_year, 7_500.0, places=6)
        (gain,) = zy.fx_gains(lou, 2031)
        self.assertAlmostEqual(gain, 2_400.0, places=6)
        self.assertAlmostEqual(zy.settled[(2031, lou.unique_id)][0].total, 220.0, places=6)

    def test_a_sale_pays_the_mortgage_off(self):
        """Lou owns a ZZ flat worth 100,000 ZZD with a ZZD mortgage of 12,000 (0%, two years, from January 2030 at 2
        ZYD per ZZD). He sells the flat in July 2031, at no cost and no gain: 2031's repayments are the 3,000 paid
        January to June and the 3,000 paid off from the price, 6,000 x (2 - 1.6) = **2,400 ZYD**; taxed above 200,
        tax **220 ZYD**."""
        from ..housing.home import Home, HomeExpenses, Mortgage

        _zz, zy = register_stub_countries(self, zy=ZYTaxSystem(fx_gain_rule=FxGainRule(de_minimis=200.0)))
        model = _model(2031, _LOAN_FX)
        lou = _person(model, "Lou", 50, "ZY")
        BankAccount(lou, company="ZY Bank", balance=50_000, interest_pct=0.0)
        mortgage = Mortgage(original_amount=12_000, start_year=2030, term_years=2, rate_pct=0.0)
        home = Home(
            lou,
            "ZZ Flat",
            100_000,
            value_growth_pct=0.0,
            mortgage=mortgage,
            expenses=HomeExpenses(model),
            jurisdiction="ZZ",
        )
        _step_to(model, 2031, 7)
        self.assertAlmostEqual(mortgage.principal, 3_000.0, places=6)
        home.sell(0.0)
        _quiet(model.run)
        _checked(self, model)
        self.assertAlmostEqual(mortgage.principal_paid_this_year, 6_000.0, places=6)
        (gain,) = zy.fx_gains(lou, 2031)
        self.assertAlmostEqual(gain, 2_400.0, places=6)
        self.assertAlmostEqual(zy.settled[(2031, lou.unique_id)][0].total, 220.0, places=6)

    def test_a_renewal_keeps_the_month_borrowed(self):
        """Lou's ZZD mortgage of 24,000 (0%, two years, 1,000 a month from 2030) has 12,000 left in January 2031 (3
        ZYD per ZZD), when he refinances it over two years (500 a month). In January 2032 (1.6 ZYD per ZZD) he renews
        it, which reprices the loan but borrows nothing: 2032's 6,000 of principal was borrowed in January 2031, so
        the gain is 6,000 x (3 - 1.6) = **8,400 ZYD** (with no de-minimis), tax 10% x 8,400 = **840 ZYD**."""
        from ..housing.home import Home, HomeExpenses, Mortgage

        fx = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {}), "ZZD/ZYD": (2.0, {2031: 3.0, 2032: 1.6})}
        _zz, zy = register_stub_countries(self, zy=ZYTaxSystem(fx_gain_rule=FxGainRule(de_minimis=0.0)))
        model = _model(2032, fx)
        lou = _person(model, "Lou", 50, "ZY")
        BankAccount(lou, company="ZY Bank", balance=80_000, interest_pct=0.0)
        mortgage = Mortgage(original_amount=24_000, start_year=2030, term_years=2, rate_pct=0.0)
        Home(
            lou,
            "ZZ Flat",
            100_000,
            value_growth_pct=0.0,
            mortgage=mortgage,
            expenses=HomeExpenses(model),
            jurisdiction="ZZ",
        )
        _step_to(model, 2031, 1)
        mortgage.refinance(0.0, term_months=24)
        _step_to(model, 2032, 1)
        mortgage.renew(rate_pct=0.0)
        self.assertIsNone(mortgage.origination)  # the renewal's schedule; the extractor reads it
        self.assertEqual(mortgage.borrowed, (2031, 1))
        _quiet(model.run)
        _checked(self, model)
        self.assertEqual(mortgage.principal_repaid_by_origination, {(2031, 1): 6_000.0})
        (gain,) = zy.fx_gains(lou, 2032)
        self.assertAlmostEqual(gain, 8_400.0, places=6)
        self.assertAlmostEqual(zy.settled[(2032, lou.unique_id)][0].total, 840.0, places=6)


class TestGainsBySource(unittest.TestCase):
    def test_a_deemed_gain_bears_its_own_share_of_the_tax(self):
        """Cy, a ZY citizen, lives in ZZ, earns 5,000 ZZD a month from a ZZ job and holds a ZZ fund worth 30,000
        (cost 10,000). He moves to ZY in July (the job ends); ZZ deems the fund sold. ZZ credits foreign tax; ZY taxes
        its citizens abroad and credits foreign tax in two categories, capital gains apart from everything else.

        * **ZZ.** Wages 30,000 + the deemed gain 20,000 = 50,000, tax **5,000 ZZD**; by source, the wages bear
          **3,000** and the gain **2,000** (not 5,000 on the wages alone).
        * **ZY.** The wages, 60,000 ZYD, all foreign; tax 1,000 + 30% x 50,000 = 16,000. ZZ's tax on the wages,
          3,000 ZZD = 6,000 ZYD, is credited in full (limit 16,000); its tax on the gain, 4,000 ZYD, falls in the
          capital-gains category, where ZY has no foreign income: no credit, all carried forward. ZY **10,000 ZYD**
          (6,000 had the gain's tax been counted on the wages).
        """
        passive = ForeignTaxCredit({"capital_gains": {"capital_gains", "capital_gains_real_property"}, "general": None})
        zz, zy = register_stub_countries(
            self,
            zz=ZZTaxSystem(foreign_tax_credit=ForeignTaxCredit(), departure=DeemedDisposition()),
            zy=ZYTaxSystem(taxes_citizens_abroad=True, foreign_tax_credit=passive),
        )
        model = _model()
        cy = _person(model, "Cy", 50, "ZZ", citizenships=["ZY"])
        BankAccount(cy, company="ZZ Bank", balance=10_000, interest_pct=0.0)
        Job(cy, company="ZZ Works", salary=Salary(model, base_annual=60_000))
        BrokerageAccount(
            cy, company="ZZ Fund", lots=[Lot(30_000, 10_000, "2020-01")], growth_pct=0.0, dividend_yield_pct=0.0
        )
        _step_to(model, 2030, 7)
        cy.move(Jurisdiction("ZY"))
        _quiet(model.run)
        _checked(self, model)
        zz_return = zz.settled[(2030, cy.unique_id)][0]
        self.assertAlmostEqual(zz_return.total, 5_000.0, places=6)
        self.assertEqual(set(zz_return.taxed_by_source), {("wages", "ZZ"), ("capital_gains", "ZZ")})
        for key, (income, tax) in {("wages", "ZZ"): (30_000, 3_000), ("capital_gains", "ZZ"): (20_000, 2_000)}.items():
            self.assertAlmostEqual(zz_return.taxed_by_source[key][0], income, places=6)
            self.assertAlmostEqual(zz_return.taxed_by_source[key][1], tax, places=6)
        zy_return, inputs = zy.settled[(2030, cy.unique_id)]
        self.assertAlmostEqual(inputs.foreign_tax[("ZZ", "wages")], 6_000.0, places=6)
        self.assertAlmostEqual(inputs.foreign_tax[("ZZ", "capital_gains")], 4_000.0, places=6)
        self.assertAlmostEqual(zy_return.detail.tax, 16_000.0, places=6)
        self.assertAlmostEqual(zy_return.foreign_tax_credit, 6_000.0, places=6)
        self.assertAlmostEqual(zy_return.detail.credit_figures.category("capital_gains").carried_forward, 4_000.0)
        self.assertAlmostEqual(zy_return.total, 10_000.0, places=6)

    def test_an_average_cost_gain_is_sourced_where_the_fund_is(self):
        """Pat lives in ZY (average cost) with a ZZ fund worth 10,000 ZZD (cost 5,000): ZY's pool is 10,000 ZYD. She
        raises 5,000 ZYD by selling 2,500 ZZD: proceeds 5,000 ZYD less a quarter of the pool, 2,500: a gain of 2,500
        ZYD, sourced in ZZ, so **2,500 ZYD** of foreign income (for the credit's limit), tax **250 ZYD**."""
        _zz, zy = register_stub_countries(
            self, zy=ZYTaxSystem(average_cost=True, foreign_tax_credit=ForeignTaxCredit())
        )
        model = _model()
        pat = _person(model, "Pat", 50, "ZY")
        BankAccount(pat, company="ZY Bank", balance=10_000, interest_pct=0.0)
        BrokerageAccount(
            pat,
            company="ZZ Fund",
            lots=[Lot(10_000, 5_000, "2025-06")],
            growth_pct=0.0,
            dividend_yield_pct=0.0,
            jurisdiction="ZZ",
        )
        _step_to(model, 2030, 12)
        pat.withdraw_from_brokerage_accounts(5_000)
        _quiet(model.run)
        _checked(self, model)
        result = zy.settled[(2030, pat.unique_id)][0]
        self.assertAlmostEqual(result.detail.pool_gains, 2_500.0, places=6)
        self.assertAlmostEqual(result.detail.foreign_income, 2_500.0, places=6)
        self.assertAlmostEqual(result.detail.credit_figures.category("general").foreign_income, 2_500.0, places=6)
        self.assertAlmostEqual(result.total, 250.0, places=6)


#: ZYD weakens against ZZD in July 2030: 2 ZYD per ZZD until June, 4 from July (USD/ZYD follows, USD/ZZD stays 4).
_ZYD_WEAKENS = {
    "USD/ZZD": (4.0, {}),
    "USD/ZYD": (8.0, {f"2030-{m:02d}": 16.0 for m in range(7, 13)}),
    "ZZD/ZYD": (2.0, {f"2030-{m:02d}": 4.0 for m in range(7, 13)}),
}
#: ZYD strengthens against ZZD in July 2030: 2 ZYD per ZZD until June, 1 from July.
_ZYD_STRENGTHENS = {
    "USD/ZZD": (4.0, {}),
    "USD/ZYD": (8.0, {f"2030-{m:02d}": 4.0 for m in range(7, 13)}),
    "ZZD/ZYD": (2.0, {f"2030-{m:02d}": 1.0 for m in range(7, 13)}),
}


class TestGainsInTheSystemsCurrency(unittest.TestCase):
    """A system's own basis of a fund in another currency is the cost at the rate of each lot's acquisition month (the
    run's first month for a lot bought before it), so its gain includes the currency's move."""

    def _fund(self, country, fund_country, fx, **systems):
        zz, zy = register_stub_countries(self, **systems)
        model = _model(fx=fx)
        pat = _person(model, "Pat", 50, country)
        BankAccount(pat, company=f"{country} Bank", balance=10_000, interest_pct=0.0)
        fund = BrokerageAccount(
            pat,
            company="Fund",
            lots=[Lot(10_000, 10_000, "2025-06")],
            growth_pct=0.0,
            dividend_yield_pct=0.0,
            jurisdiction=fund_country,
        )
        return zz, zy, model, pat, fund

    def test_an_average_cost_pool(self):
        """Pat lives in ZY (average cost) with a ZZD fund of 10,000 bought in 2025 at cost, so ZY's pool is 10,000 ZZD
        at the run's first rate, 2: 20,000 ZYD. ZYD weakens to 4 per ZZD in July, and in December Pat raises 10,000 ZYD by
        selling 2,500 ZZD: proceeds 2,500 x 4 = 10,000 ZYD less a quarter of the pool, 5,000: a gain of **5,000 ZYD**
        (the engine's gain, in ZZD, is 0); ZY tax 10% = **500 ZYD**."""
        _zz, zy, model, pat, fund = self._fund("ZY", "ZZ", _ZYD_WEAKENS, zy=ZYTaxSystem(average_cost=True))
        _step_to(model, 2030, 12)
        pat.withdraw_from_brokerage_accounts(10_000)
        self.assertAlmostEqual(fund.balance, 7_500.0, places=6)
        self.assertAlmostEqual(zy.pools(model)[id(fund)][1], 15_000.0, places=6)
        _quiet(model.run)
        _checked(self, model)
        result = zy.settled[(2030, pat.unique_id)][0]
        self.assertAlmostEqual(result.detail.pool_gains, 5_000.0, places=6)
        self.assertAlmostEqual(result.total, 500.0, places=6)

    def test_the_engines_lots(self):
        """Pat lives in ZZ (the engine's lots) with a ZYD fund of 10,000 bought in 2025 at cost: ZZ's basis is 10,000
        ZYD at the run's first rate, 0.5 ZZD per ZYD: 5,000 ZZD. ZYD strengthens to 1 ZZD in July, and in December Pat
        sells 2,500 ZYD (2,500 ZZD): proceeds 2,500 ZZD less a quarter of the basis, 1,250: a gain of **1,250 ZZD** (ZZ's
        adjustment to the engine's gain of 0); ZZ tax 10% = **125 ZZD**."""
        zz, _zy, model, pat, fund = self._fund("ZZ", "ZY", _ZYD_STRENGTHENS)
        _step_to(model, 2030, 12)
        pat.withdraw_from_brokerage_accounts(2_500)
        self.assertAlmostEqual(fund.balance, 7_500.0, places=6)
        _quiet(model.run)
        _checked(self, model)
        result = zz.settled[(2030, pat.unique_id)][0]
        self.assertAlmostEqual(result.detail.gain_adjustment, 1_250.0, places=6)
        self.assertAlmostEqual(result.total, 125.0, places=6)

    def test_a_deemed_disposition(self):
        """The same ZZ resident moves to ZY in July, when ZYD has strengthened to 1 ZZD; ZZ deems the fund sold:
        10,000 ZZD less ZZ's basis of 5,000 ZZD: a gain of **5,000 ZZD**, ZZ tax **500 ZZD**."""
        zz, _zy, model, pat, _fund = self._fund(
            "ZZ", "ZY", _ZYD_STRENGTHENS, zz=ZZTaxSystem(departure=DeemedDisposition())
        )
        _step_to(model, 2030, 7)
        pat.move(Jurisdiction("ZY"))
        _quiet(model.run)
        _checked(self, model)
        result = zz.settled[(2030, pat.unique_id)][0]
        self.assertAlmostEqual(result.detail.deemed_gain, 5_000.0, places=6)
        self.assertAlmostEqual(result.total, 500.0, places=6)


class TestFxRules(unittest.TestCase):
    def test_the_gain_rule(self):
        self.assertEqual(FxGainRule(de_minimis=200).taxable_amount([300.0, -50.0]), 50.0)
        self.assertEqual(FxGainRule(de_minimis=200, per="transaction").taxable_amount([300.0, 150.0]), 100.0)
        self.assertEqual(FxGainRule(losses_deductible=False).taxable_amount([-300.0]), 0.0)
        self.assertEqual(FxGainRule().taxable_amount([-300.0]), -300.0)
        self.assertEqual(FxGainRule(taxable=False).taxable_amount([300.0]), 0.0)

    def test_conversion_rules_and_an_asset_gain(self):
        from ..tax.income import IncomeEntry, IncomeType

        fx = {"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {}), "ZZD/ZYD": (2.0, {"2030-12": 3.2})}
        register_stub_countries(self)
        model = _model(fx=fx)
        entry = IncomeEntry(IncomeType.WAGES, 100.0, month=12, currency="ZZD", year=2030)
        self.assertAlmostEqual(FxConversion().amount(entry, "ZYD", model.fx, 2030), 320.0)
        self.assertAlmostEqual(
            FxConversion(by_category={"wages": "annual_average"}).amount(entry, "ZYD", model.fx, 2030), 210.0
        )
        self.assertAlmostEqual(asset_fx_gain(100.0, "ZZD", "ZYD", (2030, 1), (2030, 12), model.fx), 120.0)
        with self.assertRaises(ValueError):
            FxConversion(default="weekly")


SPEC = """
meta: {name: Movers, start_year: 2030, end_year: 2031, reporting_currency: ZYD}
economy:
  currencies:
    ZZD: {inflation_pct: 0}
  fx:
    cost_pct: 0
    pairs:
      ZZD/ZYD: {rate: 2}
people:
  - id: hal
    name: Hal
    age: 50
    retirement_age: 65
    residency: [{country: ZY}]
    citizenship: [ZY]
    spending: {amount_annual: 12000, growth_pct: 0}
    accounts:
      - {kind: bank, id: hal_bank, company: ZY Bank, balance: 1000, interest_pct: 0}
      - {kind: zz_tfsa, country: ZZ, id: hal_tfsa, balance: 1000, opening_room: 0, growth_pct: 0}
events:
  - {action: move, person: hal, at: {year: 2030, month: 7}, country: ZZ}
"""


class TestTheValidator(unittest.TestCase):
    def test_a_health_gap_and_a_foreign_account_default_are_warned(self):
        health = ZZHealthSystem()
        health.waiting_period_months = 3
        register_zz(self, health_system=health, fragment=True)
        register_zy(self, system=ZYTaxSystem(foreign_account_default=ForeignAccountDefault()), fragment=True)
        findings = validate_spec(loads(SPEC))
        codes = {(f.code, f.path) for f in findings}
        self.assertIn(("health_coverage_gap", "events[0]"), codes)
        self.assertIn(("foreign_account_default_treatment", "people[0].accounts[1]"), codes)
        self.assertEqual([f for f in findings if f.level == "error"], [])


CITIZEN_SPEC = """
meta: {name: Citizen, start_year: 2030, end_year: 2030, reporting_currency: ZZD}
economy:
  fx:
    cost_pct: 0
    pairs:
      USD/ZZD: {rate: 4}
people:
  - id: cy
    name: Cy
    age: 50
    retirement_age: 65
    residency: [{country: ZZ}]
    citizenship: [ZZ, ZY]
    spending: {amount_annual: 12000, growth_pct: 0}
    accounts:
      - {kind: bank, id: cy_bank, company: ZZ Bank, balance: 1000, interest_pct: 0}
"""


class TestTheValidatorsCurrencyChecks(unittest.TestCase):
    def _codes(self, text, zy=None):
        register_zz(self, fragment=True)
        register_zy(self, system=zy, fragment=True)
        return {(f.code, f.path) for f in validate_spec(loads(text))}

    def test_a_citizenship_needs_a_rate_only_when_its_country_taxes_citizens_abroad(self):
        self.assertNotIn(("missing_fx_pair", "people[0].citizenship[1]"), self._codes(CITIZEN_SPEC))

    def test_a_citizenship_of_a_country_taxing_citizens_abroad_needs_a_rate(self):
        codes = self._codes(CITIZEN_SPEC, zy=ZYTaxSystem(taxes_citizens_abroad=True))
        self.assertIn(("missing_fx_pair", "people[0].citizenship[1]"), codes)

    def test_a_stochastic_rate_correlated_with_equities_needs_their_series(self):
        text = CITIZEN_SPEC.replace(
            "      USD/ZZD: {rate: 4}",
            "      USD/ZZD: {rate: 4, mode: stochastic, volatility_pct: 8, equity_correlation: {USD: 0.3}}",
        )
        codes = self._codes(text)
        self.assertIn(("missing_currency_series", "economy.fx.pairs['USD/ZZD'].equity_correlation"), codes)
        self.doCleanups()
        text = text.replace("economy:\n", "economy:\n  currencies:\n    USD: {}\n")
        self.assertNotIn(
            ("missing_currency_series", "economy.fx.pairs['USD/ZZD'].equity_correlation"), self._codes(text)
        )
