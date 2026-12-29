# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two stub countries and a couple who move between them: the full ZZ and ZY packs end to end, from a spec, under
strict checks.

**The household** (:data:`SPEC`). Alex (born 1968-01, dies at 67) and Blair (born 1970-01) live in ZZ and work there,
Alex for 40,000 ZZD a year and Blair for 20,000 (no withholding policy, so ZZ takes no pension contribution). Each
puts 6,000 ZZD a year into a ``zz_rsp`` (ZZ deducts it) and 2,400 into a ``zz_tfsa``, 500 and 200 a month. Alex spends
24,000 ZZD a year and Blair 12,000; nothing grows except Blair's ZZD fund (two lots: 10,000 at a cost of 4,000 and
10,000 at a cost of 8,000, growing 10% a year, compounded monthly). Alex also holds a ZYD fund of 20,000 ZYD in ZY
that does not grow. Banks pay no interest. The waterfall draws tax-deferred money before selling anything (``cash,
tax_deferred, taxable, ...``). The spec declares the exchange rates (2 ZYD per ZZD, 4 ZZD and 8 ZYD per USD, no
spread) and the ZYD series; the reporting currency is ZZD.

* **July 2032**: a ``move`` event takes the couple to ZY. Their ZZD accounts stay in ZZ.
* **2033**: no income; the banks pay the bills until they run out in December.
* **2034**: the bills are paid by drawing Alex's ``zz_rsp`` (ZZ withholds 15% from a non-resident; ZY taxes the draw
  and credits ZZ's tax).
* **January 2035**: Alex dies in ZY; Blair inherits.
* **July 2036**: Blair moves back to ZZ (a ``move`` event for her alone).

The full packs (``full_zz_system``, ``full_zy_system``): ZZ 10% on residents, 15% final tax on a non-resident's
ZZ-source plan withdrawals, withheld at payment; ZY 10% to 10,000 ZYD and 30% above, a 1,000 ZYD personal credit whose
unused part moves to the spouse, a foreign tax credit up to the ZY tax on the foreign income, a 30% tax on a deemed
disposition at departure and a step-up of its own cost on arrival; ZZ steps an arriving resident's lots up to their
value. ZZ settles in March and ZY in May of the next year.

Worksheet
=========

**2030 and 2031, in ZZ.** ZZ: Alex 10% x (40,000 - 6,000) = **3,400**, Blair 10% x (20,000 - 6,000) = **1,400** a
year; ``Income Tax`` 4,800 ZZD. The banks gain 60,000 - 36,000 - 16,800 = 7,200 in 2030 and 7,200 - 4,800 (2030's tax,
paid in March 2031) = 2,400 in 2031.

**The move year, 2032.** January to June in ZZ: wages 20,000 + 10,000, contributions 3,000 each (July's is skipped: the
move closes the plans first), so ZZ: Alex 10% x 17,000 = **1,700**, Blair 10% x 7,000 = **700**. July's pay (3,333.33
and 1,666.67 ZZD, paid before the jobs end) is booked in a ZY month: ZY taxes it as foreign income (6,666.67 and
3,333.33 ZYD: tax 666.67 and 333.33), ZZ does not tax a non-resident's wages, and each spouse's own 1,000 credit
covers it: ZY **0** for both. ``Income Tax`` 2,400. From July the budgets are converted at 2: 48,000 + 24,000 = 72,000
ZYD a year, 6,000 ZYD a month, which the ZZD banks pay converted (3,000 ZZD). The banks: 43,000 + 7,200 + 2,400 +
(35,000 wages - 8,400 contributions - 6 x 3,000 - 6 x 3,000 - 4,800 tax) = **38,400 ZZD** at the end of 2032.

**2033.** The banks pay 12 x 3,000 = 36,000 plus ZZ's 2032 tax (2,400, in March); ZY's is 0: **0 ZZD** left in
December. No income, so ZY's 2033 returns are 0 and ZZ, which taxes a non-resident only on ZZ-source income, files
none.

**The drawdown year, 2034.** Each month the bills need 3,000 ZZD in the bank (6,000 ZYD). The waterfall draws Alex's
``zz_rsp`` (no penalty at 66; he is first by name): ZZ withholds 15% from a non-resident, so the plan pays 3,000 / 0.85
= 3,529.41 a month, 529.41 to ZZ. For the year:

* gross 12 x 3,529.41 = **42,352.94 ZZD**; ZZ's non-resident tax 15% = **6,352.94**, all withheld: balance **0**;
* ZY (Alex): income 2 x 42,352.94 = 84,705.88 ZYD, all foreign; tax 1,000 + 30% x 74,705.88 = **23,411.76**; credit
  1,000 + Blair's unused 1,000 = **2,000**; foreign tax credit min(2 x 6,352.94 = 12,705.88, 23,411.76) =
  **12,705.88**; total 23,411.76 - 2,000 - 12,705.88 = **8,705.88 ZYD**, paid in May 2035. Blair: **0**.
* ``Income Tax`` 6,352.94 + 8,705.88 / 2 = **10,705.88 ZZD**; ``Foreign Tax Credit`` **6,352.94**;
  ``Tax-Deferred Balance`` 200,000 + 15,000 + 100,000 + 15,000 - 42,352.94 = **287,647.06**; ``Tax-Free Balance``
  2 x 6,000 = **12,000**.

**The death year, 2035.** Alex dies in January, before its bills; his budget stops and Blair's stays 24,000 ZYD (1,000
ZZD a month). Blair inherits everything: the gross estate is 172,647.06 + 6,000 ZZD + 20,000 ZYD (10,000 ZZD) =
**188,647.06 ZZD**. ZY's probate takes 1.5% of the estate in ZY, the ZYD fund: **300 ZYD** (150 ZZD). The year's draws
net 12 x 1,000 + 8,705.88 / 2 (Alex's ZY balance, passed to Blair) + 150 = 16,502.94 ZZD:

* gross 16,502.94 / 0.85 = **19,415.22 ZZD**; ZZ 15% = **2,912.28**, withheld: balance 0;
* ZY (Blair): income 38,830.45 ZYD; tax 1,000 + 30% x 28,830.45 = **9,649.13**; credit 1,000 (no spouse to give her
  one); foreign tax credit 2 x 2,912.28 = **5,824.57**; total **2,824.57 ZYD**.

**The return, July 2036.** ZY deems Blair's brokerage accounts sold at their value: the ZZD fund has grown 78 months,
20,000 x 1.1^6.5 = 37,160.58 ZZD, against ZY's cost from its step-up at the 2032 arrival (30 months:
20,000 x 1.1^2.5 = 25,381.18), a gain of 11,779.40 ZZD = **23,558.81 ZYD**, taxed at 30%: **7,067.64 ZYD**. The ZYD
fund's gain is 0. ZZ steps the ZZD fund's two lots up to their value, 18,580.29 each. Blair's ZZ TFSA room, frozen at
9,000 while she lived in ZY (5,000 - 2,400 + 5,000 - 2,400 + 5,000 - 1,200), accrues 2036's 5,000 on her return:
**14,000**.

**Two residence systems in 2036.** Both systems tax Blair as a resident for part of the year; ZY, resident since
January, runs first and ZZ second, and ZZ's non-resident tax on her January-June draws still reaches ZY's credit. The
draws are 8,720.34 ZZD gross; ZZ withholds 15%, **1,308.05**, and taxes July-December's 6,000 of draws at 10%: ZZ
**1,908.05**. ZY: income 2 x 8,720.34 = 17,440.67 ZYD; tax 1,000 + 30% x 7,440.67 = 3,232.20, less the 1,000 credit;
foreign tax credit min(2 x 1,308.05 = 2,616.10, 2,232.20) = **2,232.20**; with the departure tax, ZY **7,067.64**.
"""

import unittest
import warnings

from ..checks import assert_conservation
from ..model import EventKind
from ..spec.builder import build_model
from ..spec.io import loads
from ..spec.validate import validate_spec
from .stub_countries import register_stub_countries
from .stub_countries.zy import full_zy_system
from .stub_countries.zz import full_zz_system

SPEC = """
meta: {name: Two-country movers, start_year: 2030, end_year: 2036, reporting_currency: ZZD}
economy:
  currencies:
    ZYD: {inflation_pct: 0}
    USD: {}
  fx:
    cost_pct: 0
    pairs:
      ZZD/ZYD: {rate: 2}
      USD/ZZD: {rate: 4}
      USD/ZYD: {rate: 8}
withdrawal_order: [cash, tax_deferred, taxable, tax_free_basis, tax_free_earnings, reserve]
people:
  - id: alex
    name: Alex
    age: 62
    birth: '1968-01'
    gender: male
    retirement_age: 70
    residency: [{country: ZZ}]
    citizenship: [ZZ]
    mortality: fixed_age
    death_age: 67
    spending: {amount_annual: 24000, growth_pct: 0}
    jobs:
      - {id: alex_job, company: ZZ Works, salary_annual: 40000}
    accounts:
      - {kind: bank, id: alex_bank, company: ZZ Bank, balance: 43000, interest_pct: 0}
      - {kind: zz_rsp, country: ZZ, id: alex_rsp, balance: 200000, opening_room: 10000, growth_pct: 0}
      - {kind: zz_tfsa, country: ZZ, id: alex_tfsa, balance: 0, opening_room: 5000, growth_pct: 0}
      - kind: brokerage
        id: alex_zy_fund
        company: ZY Fund
        balance: 20000
        growth_pct: 0
        dividend_yield_pct: 0
        country: ZY
        currency: ZYD
    contribution_plans:
      - {account: alex_rsp, amount_annual: 6000}
      - {account: alex_tfsa, amount_annual: 2400}
  - id: blair
    name: Blair
    age: 60
    birth: '1970-01'
    gender: female
    retirement_age: 70
    residency: [{country: ZZ}]
    citizenship: [ZZ]
    spending: {amount_annual: 12000, growth_pct: 0}
    jobs:
      - {id: blair_job, company: ZZ Labs, salary_annual: 20000}
    accounts:
      - {kind: bank, id: blair_bank, company: ZZ Savings, balance: 0, interest_pct: 0}
      - {kind: zz_rsp, country: ZZ, id: blair_rsp, balance: 100000, opening_room: 10000, growth_pct: 0}
      - {kind: zz_tfsa, country: ZZ, id: blair_tfsa, balance: 0, opening_room: 5000, growth_pct: 0}
      - kind: brokerage
        id: blair_fund
        company: ZZ Fund
        growth_pct: 10
        dividend_yield_pct: 0
        lots:
          - {value: 10000, cost_basis: 4000, acquired_year: 2020, acquired_month: 1}
          - {value: 10000, cost_basis: 8000, acquired_year: 2025, acquired_month: 1}
    contribution_plans:
      - {account: blair_rsp, amount_annual: 6000}
      - {account: blair_tfsa, amount_annual: 2400}
relationships:
  marriages: [{spouses: [alex, blair]}]
events:
  - {action: move, person: alex, at: {year: 2032, month: 7}, country: ZY}
  - {action: move, person: blair, at: {year: 2036, month: 7}, country: ZZ}
"""

#: The kinds a move posts, in the order its steps run.
MOVE_KINDS = (
    EventKind.MOVED_COUNTRY,
    EventKind.EMIGRATED,
    EventKind.IMMIGRATED,
    EventKind.CONTRIBUTION_STOPPED,
    EventKind.HEALTH_SYSTEM_SWITCHED,
    EventKind.MORTALITY_TABLE_SWITCHED,
    EventKind.SPENDING_CONVERTED,
    EventKind.JOB_ENDED_BY_MOVE,
)

# The worksheet's figures.
DRAW_2034 = 12 * 3_000 / 0.85
DRAW_2035 = (12 * 1_000 + 8_705.88 / 2 + 150) / 0.85
FUND_AT_ARRIVAL = 20_000 * 1.1 ** (30 / 12)
FUND_AT_RETURN = 20_000 * 1.1 ** (78 / 12)


class TestTwoCountryMovers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = unittest.TestCase()
        cls.log: list = []
        cls.zz, cls.zy = register_stub_countries(
            cls.case, zz=full_zz_system(log=cls.log), zy=full_zy_system(log=cls.log), fragments=True
        )
        cls.spec = loads(SPEC)
        cls.findings = validate_spec(cls.spec)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls.model = build_model(cls.spec, seed=1)
            cls.model.checks = "strict"
            cls.result = cls.model.run()  # strict: conservation in the reporting currency and in each currency
        cls.alex = cls.model.household.people["alex"]
        cls.blair = cls.model.household.people["blair"]
        cls.frame = cls.model.ledger.to_frame()

    @classmethod
    def tearDownClass(cls):
        cls.case.doCleanups()

    def zz_return(self, year, person):
        return self.zz.settled[(year, person.unique_id)][0]

    def zy_return(self, year, person):
        return self.zy.settled[(year, person.unique_id)][0]

    # -- checks and the spec ----------------------------------------------------------------------------

    def test_the_run_conserves_money_every_month(self):
        self.assertTrue(self.model.multi_country and self.model.multi_currency)
        self.assertEqual(self.model.invariant_violations, [])
        assert_conservation(self.model, monthly=True)

    def test_the_validator_warns_of_the_converted_budgets_and_zys_missing_health_model(self):
        codes = [(f.code, f.path) for f in self.findings]
        self.assertFalse([f for f in self.findings if f.level == "error"])
        self.assertIn(("spending_converted_on_move", "events[0]"), codes)
        self.assertIn(("spending_converted_on_move", "events[1]"), codes)
        self.assertIn("no_public_health_model", {code for code, _ in codes})

    # -- the moves ----------------------------------------------------------------------------------------

    def _moves(self, person, year):
        return [e for e in self.model.event_log.list if e.kind in MOVE_KINDS and e.person_id == person.unique_id
                and e.year == year]  # fmt: skip

    def test_each_spouse_moves_in_july_2032_with_every_step_in_order(self):
        for person in (self.alex, self.blair):
            with self.subTest(person.name):
                events = self._moves(person, 2032)
                self.assertEqual({e.month for e in events}, {7})
                self.assertEqual(
                    [e.kind for e in events],
                    [EventKind.MOVED_COUNTRY, EventKind.EMIGRATED, EventKind.IMMIGRATED,
                     EventKind.CONTRIBUTION_STOPPED, EventKind.CONTRIBUTION_STOPPED,
                     EventKind.HEALTH_SYSTEM_SWITCHED, EventKind.MORTALITY_TABLE_SWITCHED,
                     EventKind.SPENDING_CONVERTED, EventKind.JOB_ENDED_BY_MOVE],
                )  # fmt: skip
                stopped = {e.details["account_kind"] for e in events if e.kind == EventKind.CONTRIBUTION_STOPPED}
                self.assertEqual(stopped, {"zz_rsp", "zz_tfsa"})
                (converted,) = [e for e in events if e.kind == EventKind.SPENDING_CONVERTED]
                self.assertEqual((converted.details["rate"], converted.details["to_currency"]), (2.0, "ZYD"))
        converted = next(e for e in self._moves(self.alex, 2032) if e.kind == EventKind.SPENDING_CONVERTED)
        self.assertEqual(converted.amount, 48_000.0)
        # The departure and arrival rules ran for each spouse: ZZ's emigration, then ZY's immigration.
        for person in (self.alex, self.blair):
            self.assertIn(("emigrate", (2032, 7), person.unique_id), self.zz.moves)
            self.assertIn(("immigrate", (2032, 7), person.unique_id), self.zy.moves)
        self.assertLess(
            self.log.index(("ZZ", "emigrate", (2032, 7), self.alex.unique_id)),
            self.log.index(("ZY", "immigrate", (2032, 7), self.alex.unique_id)),
        )

    def test_blair_moves_back_alone_in_july_2036(self):
        events = self._moves(self.blair, 2036)
        self.assertEqual(
            [e.kind for e in events],
            [EventKind.MOVED_COUNTRY, EventKind.EMIGRATED, EventKind.IMMIGRATED, EventKind.HEALTH_SYSTEM_SWITCHED,
             EventKind.MORTALITY_TABLE_SWITCHED, EventKind.SPENDING_CONVERTED],
        )  # fmt: skip
        self.assertEqual(events[0].details["to_country"], "ZZ")
        self.assertEqual(self.blair.residence_at(2036, 7).country, "ZZ")
        self.assertIn(("emigrate", (2036, 7), self.blair.unique_id), self.zy.moves)
        self.assertIn(("immigrate", (2036, 7), self.blair.unique_id), self.zz.moves)

    # -- the move year ------------------------------------------------------------------------------------

    def test_the_move_year_is_taxed_in_both_countries(self):
        zz_alex, zz_blair = self.zz_return(2032, self.alex), self.zz_return(2032, self.blair)
        self.assertAlmostEqual(zz_alex.detail.resident_income, 20_000.0, places=6)
        self.assertAlmostEqual(zz_alex.detail.deduction, 3_000.0, places=6)
        self.assertAlmostEqual(zz_alex.total, 1_700.0, places=6)
        self.assertAlmostEqual(zz_blair.total, 700.0, places=6)
        zy_alex, zy_blair = self.zy_return(2032, self.alex), self.zy_return(2032, self.blair)
        self.assertAlmostEqual(zy_alex.detail.income, 6_666.67, places=2)
        self.assertAlmostEqual(zy_alex.detail.foreign_income, zy_alex.detail.income, places=6)
        self.assertAlmostEqual(zy_alex.income_tax_national, 666.67, places=2)
        self.assertAlmostEqual(zy_blair.income_tax_national, 333.33, places=2)
        self.assertEqual((round(zy_alex.total, 6), round(zy_blair.total, 6)), (0.0, 0.0))

    def test_the_banks_run_out_at_the_end_of_2033(self):
        banks = [*self.alex.bank_accounts, *self.blair.bank_accounts]
        totals = self.result.model_frame.set_index("Year")["Bank Balance"]
        self.assertAlmostEqual(totals[2032], 38_400.0, places=4)
        self.assertAlmostEqual(totals[2033], 0.0, places=4)
        self.assertTrue(all(bank.currency == "ZZD" for bank in banks))
        # A ZYD bill paid from a ZZD bank is converted: January 2033's 6,000 ZYD of spending (4,000 + 2,000) is posted
        # from the ZZD bank as the 3,000 ZZD it took.
        self.assertEqual((self.alex.spending.currency, self.alex.spending.base), ("ZYD", 48_000.0))
        # Blair's 24,000 ZYD went back to 12,000 ZZD with her return in 2036.
        self.assertEqual((self.blair.spending.currency, self.blair.spending.base), ("ZZD", 12_000.0))
        january = self.frame[(self.frame.year == 2033) & (self.frame.month == 1)]
        spent = january[january.kind == "spending"]
        self.assertEqual(set(spent.currency), {"ZZD"})
        self.assertEqual(sorted(spent.amount.round(6)), [1_000.0, 2_000.0])
        # 2033 has no income: ZY's returns are 0, and ZZ (no ZZ-source income of a non-resident) files none.
        self.assertEqual((self.zy_return(2033, self.alex).total, self.zy_return(2033, self.blair).total), (0.0, 0.0))
        self.assertNotIn((2033, self.alex.unique_id), self.zz.settled)

    # -- the drawdown year --------------------------------------------------------------------------------

    def test_the_drawdown_is_withheld_in_zz_and_credited_in_zy(self):
        zz = self.zz_return(2034, self.alex)
        self.assertAlmostEqual(zz.detail.nonresident_income, DRAW_2034, places=4)
        self.assertAlmostEqual(zz.total, 6_352.94, places=2)
        self.assertAlmostEqual(zz.withheld, zz.total, places=6)
        self.assertAlmostEqual(zz.balance_due, 0.0, places=6)
        self.assertEqual(dict(zz.foreign_tax_paid_out), {("pension_lump_sum", "ZZ"): zz.total})
        withheld = self.frame[(self.frame.year == 2034) & (self.frame.cause == "ZZ non-resident tax withheld")]
        self.assertEqual(len(withheld), 12)
        self.assertAlmostEqual(withheld.amount.sum(), 6_352.94, places=2)
        zy = self.zy_return(2034, self.alex)
        self.assertAlmostEqual(zy.detail.income, 2 * DRAW_2034, places=4)
        self.assertAlmostEqual(zy.income_tax_national, 23_411.76, places=2)
        self.assertAlmostEqual(zy.credits_nonrefundable_used, 2_000.0, places=4)
        self.assertAlmostEqual(zy.detail.credit_transferred_in, 1_000.0, places=4)
        self.assertAlmostEqual(zy.foreign_tax_credit, 12_705.88, places=2)
        self.assertAlmostEqual(zy.total, 8_705.88, places=2)
        self.assertAlmostEqual(self.zy_return(2034, self.blair).total, 0.0, places=6)
        # Each ZY return is credited only its own filer's ZZ tax: Alex's, none of it Blair's.
        alex_inputs = self.zy.settled[(2034, self.alex.unique_id)][1]
        blair_inputs = self.zy.settled[(2034, self.blair.unique_id)][1]
        self.assertAlmostEqual(alex_inputs.foreign_tax[("ZZ", "pension_lump_sum")], 2 * zz.total, places=6)
        self.assertAlmostEqual(sum(blair_inputs.foreign_tax.values()), 0.0, places=6)
        self.assertEqual(self.alex.registered_accounts, [])  # he died: Blair holds them

    def test_the_drawdown_years_neutral_columns(self):
        frame = self.result.model_frame.set_index("Year")
        self.assertAlmostEqual(frame.loc[2030, "Income Tax"], 4_800.0, places=4)
        self.assertAlmostEqual(frame.loc[2032, "Income Tax"], 2_400.0, places=4)
        self.assertAlmostEqual(frame.loc[2034, "Income Tax"], 10_705.88, places=2)
        self.assertAlmostEqual(frame.loc[2034, "Foreign Tax Credit"], 6_352.94, places=2)
        self.assertAlmostEqual(frame.loc[2034, "Tax-Deferred Balance"], 330_000 - DRAW_2034, places=4)
        self.assertAlmostEqual(frame.loc[2034, "Tax-Free Balance"], 12_000.0, places=4)

    def test_returns_are_kept_by_system_year_and_filer(self):
        returns = self.model.tax_returns
        self.assertEqual(len(returns), 0)  # no U.S. return
        zz_key, zy_key = ("ZZ", 2034, self.alex.unique_id), ("ZY", 2034, self.alex.unique_id)
        self.assertIs(returns.result(zz_key), self.zz_return(2034, self.alex))
        self.assertIs(returns.result(zy_key), self.zy_return(2034, self.alex))
        self.assertEqual([system for system, _, _ in returns.results_for_year(2034)], ["ZZ", "ZZ", "ZY", "ZY"])

    def test_explain_gives_each_system_a_paragraph(self):
        text = self.result.explain(2034)
        self.assertIn("### Alex (Zedland, ZZ)", text)
        self.assertIn("### Alex (Whyland, ZY)", text)
        self.assertLess(text.index("(Zedland, ZZ)"), text.index("(Whyland, ZY)"))
        self.assertIn("foreign tax credit Y$12,706 = Y$8,706", text)
        self.assertIn("- non-resident tax (15%): Z$6,353", text)
        self.assertIn("- withheld from withdrawals: Z$6,353", text)
        self.assertIn("- of which moved from a spouse: Y$1,000", text)
        self.assertIn("settled in May 2035", text)
        for term in ("1040", "AGI", "federal"):
            self.assertNotIn(term, text)

    # -- the death year -----------------------------------------------------------------------------------

    def test_the_death_in_zy(self):
        (died,) = [e for e in self.model.event_log.list if e.kind == EventKind.DIED]
        self.assertEqual((died.person_id, died.year, died.month), (self.alex.unique_id, 2035, 1))
        self.assertIn(("ZY", "on_death", self.alex.unique_id, (2035, 1)), self.log)
        probate = self.frame[self.frame.sink == "ZY: probate court"]
        self.assertAlmostEqual(probate.amount.sum(), 150.0, places=6)  # 300 ZYD, paid from ZZD
        self.assertEqual(
            sorted(a.kind.code for a in self.blair.registered_accounts), ["zz_rsp", "zz_rsp", "zz_tfsa", "zz_tfsa"]
        )
        zz, zy = self.zz_return(2035, self.blair), self.zy_return(2035, self.blair)
        self.assertAlmostEqual(zz.detail.nonresident_income, DRAW_2035, places=4)
        self.assertAlmostEqual(zz.total, 2_912.28, places=2)
        self.assertAlmostEqual(zz.balance_due, 0.0, places=6)
        self.assertAlmostEqual(zy.income_tax_national, 9_649.13, places=2)
        self.assertAlmostEqual(zy.credits_nonrefundable_used, 1_000.0, places=6)
        self.assertAlmostEqual(zy.foreign_tax_credit, 5_824.57, places=2)
        self.assertAlmostEqual(zy.total, 2_824.57, places=2)

    def test_the_gross_estate_is_valued_in_one_currency(self):
        """The estate is valued in the reporting currency: the ZYD fund's 20,000 ZYD counts as 10,000 ZZD, not
        20,000 (188,647.06, not 198,647.06)."""
        (estate,) = [e for e in self.model.event_log.list if e.kind == EventKind.INHERITANCE and e.year == 2035]
        self.assertAlmostEqual(estate.amount, 172_647.06 + 6_000 + 10_000, places=2)

    # -- the return ---------------------------------------------------------------------------------------

    def test_the_return_deems_a_disposition_in_zy_and_steps_up_in_zz(self):
        zy = self.zy_return(2036, self.blair)
        gain = 2 * (FUND_AT_RETURN - FUND_AT_ARRIVAL)
        self.assertAlmostEqual(zy.detail.deemed_gain, gain, places=4)
        self.assertAlmostEqual(zy.detail.deemed_gain, 23_558.81, places=2)
        self.assertAlmostEqual(zy.detail.departure_tax, 7_067.64, places=2)
        (fund,) = [a for a in self.blair.brokerage_accounts if a.company == "ZZ Fund"]
        stepped = [
            basis for lot, basis in self.zz.lot_basis(self.model).values() if any(lot is mine for mine in fund.lots)
        ]
        self.assertEqual(len(stepped), 2)
        for basis in stepped:
            self.assertAlmostEqual(basis, FUND_AT_RETURN / 2, places=4)
        # The engine's lots keep their basis.
        self.assertEqual(sorted(lot.cost_basis for lot in fund.lots), [4_000.0, 8_000.0])

    def test_the_return_year_credits_zzs_tax_in_zy(self):
        zz, zy = self.zz_return(2036, self.blair), self.zy_return(2036, self.blair)
        self.assertAlmostEqual(zz.detail.nonresident_tax, 1_308.05, places=2)
        self.assertAlmostEqual(zz.total, 1_908.05, places=2)
        inputs = self.zy.settled[(2036, self.blair.unique_id)][1]
        self.assertAlmostEqual(sum(inputs.foreign_tax.values()), 2 * zz.detail.nonresident_tax, places=6)
        self.assertAlmostEqual(zy.income_tax_national, 3_232.20, places=2)
        self.assertAlmostEqual(zy.foreign_tax_credit, 2_232.20, places=2)
        self.assertAlmostEqual(zy.total, 7_067.64, places=2)

    def test_tfsa_room_was_frozen_abroad_and_accrues_on_return(self):
        state = self.blair.profile("ZZ").rooms["zz_tfsa"]
        self.assertEqual(state.year, 2036)
        self.assertAlmostEqual(state.available - state.contributed, 14_000.0, places=6)


class TestASecondRunInOneProcess(unittest.TestCase):
    def test_running_the_spec_again_gives_the_same_results(self):
        """The packs' registered systems are shared by every model in the process, so a run's own state (the basis
        records, the deemed dispositions) must not carry into the next: the same spec run twice with the same
        systems gives the same frame, ledger and 2036 departure tax (7,067.64 ZYD)."""
        _zz, zy = register_stub_countries(self, zz=full_zz_system(), zy=full_zy_system(), fragments=True)
        spec = loads(SPEC)
        runs = []
        for _ in range(2):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = build_model(spec, seed=1)
                model.checks = "strict"
                result = model.run()
            blair = model.household.people["blair"]
            zy_2036 = zy.settled[(2036, blair.unique_id)][0]
            runs.append((result.model_frame, model.ledger.to_frame(), zy_2036.detail.departure_tax, zy_2036.total))
        (frame, ledger, tax, total), (frame2, ledger2, tax2, total2) = runs
        self.assertAlmostEqual(tax, 7_067.64, places=2)
        self.assertEqual((tax2, total2), (tax, total))
        self.assertTrue(frame.equals(frame2))
        self.assertTrue(
            ledger.drop(columns=[c for c in ("agent_id", "account_id") if c in ledger]).equals(
                ledger2.drop(columns=[c for c in ("agent_id", "account_id") if c in ledger2])
            )
        )
