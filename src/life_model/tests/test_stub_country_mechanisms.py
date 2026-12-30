# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The mechanisms a country like Canada relies on, each run through a stub feature (the full ZZ and ZY packs,
:func:`~.stub_countries.zz.full_zz_system` and :func:`~.stub_countries.zy.full_zy_system`), under strict checks.

Every household starts in 2030, banks pay no interest, accounts do not grow and the rates are fixed: 4 ZZD and 8 ZYD
per USD, 2 ZYD per ZZD, with no spread. ZZ taxes residents 10%; ZY taxes residents 10% up to 10,000 ZYD and 30%
above, less a 1,000 ZYD personal credit.

Worksheet
=========

**Individual returns with a household pass** (:class:`TestTheHouseholdPass`). Ann (ZY) has a 30,000 ZYD pension;
Bo has nothing. Bo's tax is 0, so his whole 1,000 credit is unused and the pass moves it to Ann: her tax
1,000 + 30% x 20,000 = 7,000, less 2,000 of credit = **5,000 ZYD**; Bo **0**.

**A regional surtax on the national tax** (:class:`TestTheRegionalSurtax`). The same 30,000 ZYD pension for a single
resident of region N: 7,000 - 1,000 = 6,000, plus 10% of it = **6,600 ZYD**; in region S **6,000 ZYD**.

**Earned-income room with carry-forward** (:class:`TestEarnedIncomeRoom`). Yan works in ZY for 60,000 ZYD a year
and has a ``zy_rrsp`` opened with no room in 2030. 2031's room is 18% of 2030's wages, **10,800**. She contributes
500 a month in 2031 (6,000, deducted: ZY's 2031 tax is 1,000 + 30% x 44,000 - 1,000 = **13,200**). 2032's room is
the 4,800 carried forward plus 10,800: **15,600**.

**Cumulative room restored next January, none accrued while non-resident** (:class:`TestCumulativeRoom`). Zoe (ZZ)
has a ``zz_tfsa`` of 10,000 ZZD with 5,000 of room, an empty bank and 1,200 ZZD of spending a year: the waterfall's
tax-free step pays each month's 100 from the account (no income is booked; ZZ's tax is **0**), so it ends 2030 at
**8,800** and her 2031 room is 5,000 + the 1,200 withdrawn + 5,000 accrued = **11,200**. She moves to ZY in March
2031 and the account keeps paying her bills (still tax-free: ZY has no view of the kind, so ZZ's decides). 2032
accrues nothing, so the room is 11,200 + 2031's 1,200 withdrawn = **12,400**, and a planned contribution is refused
while she lives in ZY.

**Forced conversion at an age, with minimum withdrawals** (:class:`TestConversionAndMinimum`). Rex (ZZ, born
1960-01) has a 100,000 ZZD ``zz_rsp``. He turns 71 in 2031, so at that year's end it becomes a ``zz_rif``
(``account_converted``). 2032's minimum is 100,000 / (90 - 72) = **5,555.56**, paid in twelfths (462.96 a month),
ordinary income: ZZ's 2032 tax **555.56**; the fund ends 2032 at **94,444.44**. The year's ``rmd`` event and the
model frame's RMDs column are in the reporting currency: 5,555.56 / 4 = **1,388.89** USD.

**The minimum counts the year's other withdrawals** (:class:`TestTheMinimumAfterOtherWithdrawals`). Rex (ZZ, 72 in
2032) has a 100,000 ZZD ``zz_rif``, an empty bank and a 20,000 ZZD expense in January. January's twelfth of the
5,555.56 minimum (462.96) arrives first; the waterfall then draws the other 19,537.04 from the fund. The year's
withdrawals, 20,000, already exceed the minimum, so nothing more is paid: the fund ends 2032 at **80,000**, the
minimum paid is **462.96** and ZZ taxes **20,000** of income (paying the twelfths anyway would draw 5,092.59 more).

**A deferred plan's annual limit and early-withdrawal penalty** (:class:`TestEarlyWithdrawalPenalty`). Max (ZZ, 50)
has a 50,000 ZZD ``zz_rsp``, an empty bank and 12,000 ZZD of spending: the waterfall draws 12,000 from the plan
(a resident: nothing withheld), ordinary income taxed 10% (1,200) plus the 10% penalty before 60 (1,200): ZZ
**2,400**.

**A benefit paid through the tax system on a July-to-June year** (:class:`TestTheChildBenefit`). A ZY couple with
one child; Ann's 40,000 ZYD of ZY wages are the family income. The 2030 benefit is 2,400 - 10% x (40,000 - 30,000) =
**1,400 ZYD**, paid in twelfths of **116.67** from July 2031 to June 2032; 2031's (the same) from July 2032. So 2031
pays 700 and 2032 pays 1,400.

**Average cost in ZY, lots in ZZ** (:class:`TestAverageCostAndLots`; the pool of a security held in two accounts is
in its test). A brokerage account with two lots, 10,000 of
value at a cost of 2,000 and 10,000 at a cost of 8,000, sells 5,000 in January 2030. The engine (and ZZ) take the
first lot: cost 1,000, gain **4,000**. ZY's pool has cost 10,000 on a value of 20,000: cost 2,500, gain **2,500**.

**Payroll with a yearly maximum, refunded across employers** (:class:`TestPayrollMaximum`). Two ZZ jobs of 30,000 ZZD
each withhold 5% on each one's first 40,000: 1,500 each, 3,000 in all. The person's maximum is 5% x 40,000 = 2,000,
so the return refunds **1,000**: ZZ's tax 10% x 60,000 = 6,000, balance due **5,000**.

**Withholding on lump-sum withdrawals, credited on the return** (:class:`TestWithdrawalWithholding`). Yan (ZY) has a
50,000 ZYD ``zy_rrsp``, an empty bank and 12,000 ZYD of spending a year. Each month the waterfall needs 1,000: it
withdraws 1,250 and ZY withholds 20% (250). 2030: 15,000 withdrawn, 3,000 withheld; the tax is 1,000 + 30% x 5,000 -
1,000 = 1,500, so the return refunds **1,500**, received in May 2031.

**A benefit clawed back through the tax above a threshold** (:class:`TestThePensionRecovery`). A 70-year-old ZY
resident with 40 years of ZY residence draws the full ZY pension, 12,000 ZYD, and a 50,000 ZYD pension: income
62,000; recovery min(12,000, 15% x (62,000 - 40,000)) = **3,300**; tax 1,000 + 30% x 52,000 - 1,000 + 3,300 =
**18,900 ZYD**.

**A mortgage-insurance premium added to the principal** (:class:`TestFinancedPremium`). A ZY home bought for 500,000
ZYD with 50,000 down: the 450,000 mortgage is under 20% down, so 4% (18,000) is added to its principal (468,000) and
paid to the insurer; the 2% transfer tax (10,000) is paid at closing.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.pension import Pension
from ..account.registered import RegisteredAccount
from ..checks import assert_conservation
from ..countries.us.payroll_deductions import PayrollDeductions
from ..dependents.child import Child
from ..housing.home import Home, HomeExpenses, HomePurchase, Mortgage
from ..insurance.public_pension import PublicPensionClaim
from ..jurisdiction import Jurisdiction
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZY_RRSP, ZZ_RIF, ZZ_RSP, ZZ_TFSA
from .stub_countries.zy import ZY_PENSION, full_zy_system
from .stub_countries.zz import full_zz_system


def _model(end_year: int = 2030) -> LifeModel:
    return LifeModel(start_year=2030, end_year=end_year, seed=1, checks="strict", config=stub_fx_config())


def _run(model):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return model.run()


def _step_to(model, year: int, month: int) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        while (model.year, model.month) < (year, month):
            model.step()


def _person(family, name, age, *, country="ZY", spending=0.0, **kwargs) -> Person:
    """A person retiring at 65 (so a pension pays from the start for those over it)."""
    model = family.model
    if "jurisdiction" not in kwargs:
        kwargs["country"] = country
    return Person(family, name, age, 65, Spending(model, base_annual=spending), **kwargs)


class _FullPacks(unittest.TestCase):
    def setUp(self):
        self.zz, self.zy = register_stub_countries(self, zz=full_zz_system(), zy=full_zy_system())

    def result(self, system, year, person):
        return system.settled[(year, person.unique_id)][0]


class TestTheHouseholdPass(_FullPacks):
    def test_the_unused_credit_moves_to_the_spouse(self):
        model = _model()
        family = Family(model)
        ann, bo = _person(family, "Ann", 70), _person(family, "Bo", 70)
        ann.get_married(bo)
        BankAccount(ann, company="ZY Bank", balance=10_000, interest_pct=0.0)
        Pension(ann, company="ZY Fund", vesting_years=0, benefit_annual=30_000, jurisdiction="ZY")
        _run(model)
        mine, his = self.result(self.zy, 2030, ann), self.result(self.zy, 2030, bo)
        self.assertAlmostEqual(mine.total, 5_000.0, places=6)
        self.assertAlmostEqual(mine.credits_nonrefundable_used, 2_000.0, places=6)
        self.assertAlmostEqual(mine.detail.credit_transferred_in, 1_000.0, places=6)
        self.assertAlmostEqual(his.total, 0.0, places=6)
        self.assertEqual(his.credits_nonrefundable_used, 0.0)
        # Both returns are kept by system, year and filer.
        self.assertIs(model.tax_returns.result(("ZY", 2030, ann.unique_id)), mine)


class TestTheRegionalSurtax(_FullPacks):
    def test_region_n_pays_ten_percent_of_the_national_tax(self):
        for region, total, surtax in (("N", 6_600.0, 600.0), ("S", 6_000.0, 0.0)):
            with self.subTest(region):
                model = _model()
                person = _person(Family(model), "Nan", 70, jurisdiction=Jurisdiction("ZY", region))
                BankAccount(person, company="ZY Bank", balance=10_000, interest_pct=0.0)
                Pension(person, company="ZY Fund", vesting_years=0, benefit_annual=30_000, jurisdiction="ZY")
                _run(model)
                result = self.result(self.zy, 2030, person)
                self.assertAlmostEqual(result.income_tax_regional, surtax, places=6)
                self.assertAlmostEqual(result.total, total, places=6)
                self.assertEqual(result.detail.region, region)


class TestEarnedIncomeRoom(_FullPacks):
    def test_room_from_last_years_wages_carries_forward(self):
        model = _model(2032)
        person = _person(Family(model), "Yan", 40, spending=6_000)
        BankAccount(person, company="ZY Bank", balance=10_000, interest_pct=0.0)
        Job(person, company="ZY Co", salary=Salary(model, base_annual=60_000), jurisdiction="ZY")
        rrsp = RegisteredAccount(person, ZY_RRSP, opening_room=0.0, growth_pct=0.0)
        self.assertAlmostEqual(rrsp.remaining_contribution_room(), 0.0, places=6)
        _step_to(model, 2031, 1)
        self.assertAlmostEqual(rrsp.remaining_contribution_room(), 10_800.0, places=6)
        person.add_contribution_plan(ContributionPlan(rrsp, amount_annual=6_000, source="bank"))
        _step_to(model, 2032, 1)
        self.assertAlmostEqual(rrsp.balance, 6_000.0, places=6)
        result = self.result(self.zy, 2031, person)
        self.assertAlmostEqual(result.detail.deduction, 6_000.0, places=6)
        self.assertAlmostEqual(result.total, 13_200.0, places=6)
        self.assertAlmostEqual(rrsp.remaining_contribution_room(), 15_600.0, places=6)


class TestCumulativeRoom(_FullPacks):
    def test_a_withdrawal_is_restored_next_january_and_nothing_accrues_abroad(self):
        model = _model(2032)
        person = _person(Family(model), "Zoe", 50, country="ZZ", spending=1_200)
        BankAccount(person, company="ZZ Bank", balance=0.0, interest_pct=0.0)
        tfsa = RegisteredAccount(person, ZZ_TFSA, balance=10_000, opening_room=5_000.0, growth_pct=0.0)
        self.assertEqual(tfsa.classes(2030), ("tax_free_earnings",))
        _step_to(model, 2031, 1)
        self.assertAlmostEqual(tfsa.balance, 8_800.0, places=6)
        self.assertAlmostEqual(self.result(self.zz, 2030, person).total, 0.0, places=6)
        frame = model.ledger.to_frame()
        drawn = frame[(frame.from_account == f"RegisteredAccount:{tfsa.unique_id}") & (frame.kind == "withdrawal")]
        self.assertEqual(len(drawn), 12)
        self.assertAlmostEqual(drawn.amount.sum(), 1_200.0, places=6)
        self.assertFalse([e for e in person.income.entries if e.source == "zz_tfsa"])
        _step_to(model, 2031, 2)
        self.assertAlmostEqual(tfsa.remaining_contribution_room(), 11_200.0, places=6)
        _step_to(model, 2031, 3)
        person.move(Jurisdiction("ZY"))
        _step_to(model, 2032, 2)
        self.assertAlmostEqual(tfsa.remaining_contribution_room(), 12_400.0, places=6)
        self.assertEqual(tfsa.contribute(100.0), 0.0)  # planned while living in ZY: refused


class TestConversionAndMinimum(_FullPacks):
    def test_the_plan_becomes_a_fund_at_71_and_pays_its_minimum(self):
        model = _model(2032)
        person = _person(Family(model), "Rex", 70, country="ZZ", spending=1_200, birth="1960-01")
        BankAccount(person, company="ZZ Bank", balance=50_000, interest_pct=0.0)
        plan = RegisteredAccount(person, ZZ_RSP, balance=100_000, opening_room=0.0, growth_pct=0.0)
        result = _run(model)
        (event,) = [e for e in model.event_log.list if e.kind == EventKind.ACCOUNT_CONVERTED]
        self.assertEqual((event.year, event.details["from_kind"], event.details["to_kind"]), (2031, "zz_rsp", "zz_rif"))
        self.assertEqual(plan.kind.code, "zz_rif")
        self.assertEqual(model.registries.accounts_by_kind.get_items(("ZZ", "zz_rif")), [plan])
        minimum = 100_000 / (90 - 72)
        self.assertAlmostEqual(plan.balance, 100_000 - minimum, places=4)
        self.assertAlmostEqual(self.result(self.zz, 2032, person).total, minimum * 0.10, places=4)
        rmds = [e for e in model.event_log.list if e.kind == EventKind.RMD]
        self.assertEqual([(e.year, round(e.amount, 2)) for e in rmds], [(2032, round(minimum / 4, 2))])
        self.assertAlmostEqual(result.model_frame.set_index("Year").loc[2032, "RMDs"], minimum / 4, places=4)
        self.assertEqual(self.result(self.zz, 2031, person).total, 0.0)


class TestTheMinimumAfterOtherWithdrawals(_FullPacks):
    def test_no_minimum_is_paid_once_the_years_withdrawals_reach_it(self):
        model = LifeModel(start_year=2032, end_year=2032, seed=1, checks="strict", config=stub_fx_config())
        person = _person(Family(model), "Rex", 72, country="ZZ", birth="1960-01")
        bank = BankAccount(person, company="ZZ Bank", balance=0.0, interest_pct=0.0)
        fund = RegisteredAccount(person, ZZ_RIF, balance=100_000, opening_room=0.0, growth_pct=0.0)
        person.spending.add_expense(20_000)
        _run(model)
        assert_conservation(model, monthly=True)
        twelfth = 100_000 / 18 / 12
        frame = model.ledger.to_frame()
        paid = frame[frame.from_account == f"RegisteredAccount:{fund.unique_id}"]
        self.assertAlmostEqual(paid[paid.kind == "rmd"].amount.sum(), twelfth, places=6)
        self.assertAlmostEqual(paid[paid.kind == "withdrawal"].amount.sum(), 20_000 - twelfth, places=6)
        self.assertAlmostEqual(fund.balance, 80_000.0, places=6)
        self.assertAlmostEqual(bank.balance, 0.0, places=6)
        self.assertAlmostEqual(self.result(self.zz, 2032, person).detail.resident_income, 20_000.0, places=6)


class TestTheChildBenefit(_FullPacks):
    def test_paid_july_to_june_from_last_years_family_income(self):
        model = _model(2032)
        family = Family(model)
        ann, bo = _person(family, "Ann", 40), _person(family, "Bo", 40)
        ann.get_married(bo)
        BankAccount(ann, company="ZY Bank", balance=50_000, interest_pct=0.0)
        Job(ann, company="ZY Co", salary=Salary(model, base_annual=40_000), jurisdiction="ZY")
        Child(ann, "Kit", 2025, cost_annual=0.0)
        _run(model)
        frame = model.ledger.to_frame()
        paid = frame[frame.source == "ZY: zy_child_benefit"]
        self.assertEqual((paid.year.iloc[0], paid.month.iloc[0]), (2031, 7))
        self.assertEqual(set(paid.amount.round(2)), {116.67})
        self.assertAlmostEqual(paid[paid.year == 2031].amount.sum(), 700.0, places=6)
        self.assertAlmostEqual(paid[paid.year == 2032].amount.sum(), 1_400.0, places=6)
        self.assertEqual(set(paid.currency), {"ZYD"})

    def _family(self):
        model = _model(2032)
        family = Family(model)
        ann, bo = _person(family, "Ann", 40), _person(family, "Bo", 40)
        ann.get_married(bo)
        BankAccount(ann, company="ZY Bank", balance=50_000, interest_pct=0.0)
        BankAccount(bo, company="ZY Bank B", balance=1_000, interest_pct=0.0)
        Job(ann, company="ZY Co", salary=Salary(model, base_annual=40_000), jurisdiction="ZY")
        Child(ann, "Kit", 2025, cost_annual=0.0)
        return model, ann, bo

    def _paid(self, model):
        frame = model.ledger.to_frame()
        return frame[frame.source == "ZY: zy_child_benefit"]

    def test_the_benefit_stops_when_the_family_leaves(self):
        """The 1,400 a year (116.67 a month) from July 2031 is paid only while the family lives in ZY: they move to
        ZZ in September 2031, so July and August are paid (233.33) and nothing after."""
        model, ann, bo = self._family()
        _step_to(model, 2031, 9)
        ann.move(Jurisdiction("ZZ"))
        bo.move(Jurisdiction("ZZ"))
        _run(model)
        paid = self._paid(model)
        self.assertEqual(list(zip(paid.year, paid.month, strict=True)), [(2031, 7), (2031, 8)])
        self.assertAlmostEqual(paid.amount.sum(), 1_400.0 * 2 / 12, places=6)

    def test_the_benefit_goes_to_the_surviving_spouse(self):
        """Ann, the recipient, dies in February 2032: the payments of the benefit year her 2030 return set (February
        to June) and of the one her 2031 return set (from July, also 1,400 a year) are paid to Bo, 11 x 116.67 =
        1,283.33 in 2032, not dropped."""
        model, ann, bo = self._family()
        _step_to(model, 2032, 2)
        ann.die()
        _run(model)
        paid = self._paid(model)
        to_bo = paid[(paid.year == 2032) & (paid.agent_id == bo.unique_id)]
        self.assertEqual(list(to_bo.month), list(range(2, 13)))
        self.assertAlmostEqual(to_bo.amount.sum(), 1_400.0 * 11 / 12, places=6)


class TestAverageCostAndLots(_FullPacks):
    def _sale(self, country):
        model = _model()
        person = _person(Family(model), "Lou", 50, country=country)
        BankAccount(person, company="Bank", balance=10_000, interest_pct=0.0)
        BrokerageAccount(
            person,
            company="Broker",
            lots=[Lot(10_000, 2_000, "2020-01"), Lot(10_000, 8_000, "2025-01")],
            growth_pct=0.0,
            dividend_yield_pct=0.0,
        )
        model.step()
        person.withdraw_from_brokerage_accounts(5_000)
        _run(model)
        return person

    def test_a_security_held_in_two_accounts_is_one_pool(self):
        """Lou (in ZY) holds fund XYZ in two accounts worth 10,000 each, bought for 2,000 and 6,000, and sells 5,000
        from the first. Pooled across the accounts the cost used is 8,000 x 5,000 / 20,000 = 2,000: a gain of
        **3,000**. Without a security each account is its own pool: 2,000 x 5,000 / 10,000 = 1,000, a gain of
        **4,000**."""
        for security, gain in (("XYZ", 3_000.0), (None, 4_000.0)):
            with self.subTest(security=security):
                model = _model()
                lou = _person(Family(model), "Lou", 50, country="ZY")
                BankAccount(lou, company="Bank", balance=10_000, interest_pct=0.0)
                first, second = (
                    BrokerageAccount(
                        lou,
                        company=company,
                        lots=[Lot(10_000, cost, "2020-01")],
                        growth_pct=0.0,
                        dividend_yield_pct=0.0,
                        security=security,
                    )
                    for company, cost in (("Broker A", 2_000), ("Broker B", 6_000))
                )
                self.assertEqual({lot.security for lot in first.lots + second.lots}, {security})
                model.step()
                lou.withdraw_from_brokerage_accounts(5_000)
                self.assertEqual((first.balance, second.balance), (5_000.0, 10_000.0))
                _run(model)
                self.assertAlmostEqual(self.result(self.zy, 2030, lou).detail.pool_gains, gain, places=6)

    def test_zy_uses_its_pool_and_zz_the_lots(self):
        person = self._sale("ZY")
        detail = self.result(self.zy, 2030, person).detail
        self.assertAlmostEqual(detail.pool_gains, 2_500.0, places=6)
        self.assertAlmostEqual(detail.income, 2_500.0, places=6)
        person = self._sale("ZZ")
        detail = self.result(self.zz, 2030, person).detail
        self.assertAlmostEqual(detail.resident_income, 4_000.0, places=6)
        self.assertEqual(detail.gain_adjustment, 0)


class TestTransfers(_FullPacks):
    def _accounts(self, rsp_kind=ZZ_RSP):
        model = _model()
        zoe = _person(Family(model), "Zoe", 65, country="ZZ")
        BankAccount(zoe, company="ZZ Bank", balance=1_000, interest_pct=0.0)
        rsp = RegisteredAccount(zoe, rsp_kind, balance=20_000, basis=10_000, opening_room=0.0, growth_pct=0.0)
        return model, zoe, rsp

    def test_a_transfer_the_kind_allows_moves_money_without_income_or_room(self):
        """Zoe moves 8,000 of her 20,000 ``zz_rsp`` (10,000 of contributions) to a ``zz_rif``: 12,000 and 8,000 are
        left, 4,000 of the contributions move with it, and nothing is booked as income."""
        model, zoe, rsp = self._accounts()
        rif = RegisteredAccount(zoe, ZZ_RIF, opening_room=0.0, growth_pct=0.0)
        self.assertEqual(rsp.transfer_to(rif, 8_000), 8_000)
        self.assertEqual((rsp.balance, rif.balance), (12_000.0, 8_000.0))
        self.assertEqual((rsp.contribution_basis, rif.contribution_basis), (6_000.0, 4_000.0))
        self.assertEqual((rsp.transferred_ytd, rif.transferred_ytd, rif.contributions_ytd), (-8_000.0, 8_000.0, 0.0))
        self.assertEqual(zoe.income.entries, [])
        with self.assertRaisesRegex(ValueError, "zz_rif account cannot be transferred to a zz_rsp"):
            rif.transfer_to(rsp, 1_000)
        _run(model)

    def test_a_transfer_that_uses_room_charges_the_target(self):
        """Under a rule that uses the target's room, 3,000 moved into a ``zz_tfsa`` (5,000 of room) leaves 2,000."""
        import dataclasses

        from ..account.rules import Transfer

        kind = dataclasses.replace(
            ZZ_RSP, rules=dataclasses.replace(ZZ_RSP.rules, transfers=(Transfer("zz_tfsa", uses_room=True),))
        )
        _, zoe, rsp = self._accounts(kind)
        tfsa = RegisteredAccount(zoe, ZZ_TFSA, growth_pct=0.0)
        rsp.transfer_to(tfsa, 3_000)
        self.assertAlmostEqual(tfsa.remaining_contribution_room(), 2_000.0, places=6)


class TestASpousalPlan(_FullPacks):
    def test_the_contributor_s_room_is_charged_and_recent_contributions_are_their_income(self):
        """Ann earns 50,000 ZYD in 2030, so she has 18% = 9,000 of ``zy_rrsp`` room in 2031. She puts 5,000 into her
        husband Bo's ``zy_spousal_rrsp``: her room is charged (4,000 left) and Bo's is not. In 2032 Bo withdraws
        3,000, within three years of her contribution: the 3,000 is Ann's income, none of it Bo's. Someone who is not
        Bo's spouse may not contribute."""
        from .stub_countries.accounts import ZY_SPOUSAL_RRSP

        model = _model(2032)
        family = Family(model)
        ann, bo = _person(family, "Ann", 45), _person(family, "Bo", 45)
        ann.get_married(bo)
        BankAccount(ann, company="ZY Bank", balance=10_000, interest_pct=0.0)
        Job(ann, company="ZY Works", salary=Salary(model, base_annual=50_000), end_year=2030)
        _step_to(model, 2031, 1)
        plan = RegisteredAccount(bo, ZY_SPOUSAL_RRSP, growth_pct=0.0)
        self.assertEqual(plan.contribute(5_000, contributor=ann), 5_000)
        rrsp_room = ann.profile("ZY").rooms["zy_rrsp"]
        self.assertAlmostEqual(rrsp_room.available - rrsp_room.contributed, 4_000.0, places=6)
        self.assertEqual(bo.profile("ZY").rooms["zy_rrsp"].contributed, 0.0)
        self.assertEqual(plan.contributions_by, {ann: {2031: 5_000.0}})
        stranger = _person(Family(model), "Cy", 45)
        with self.assertRaisesRegex(ValueError, "Cy cannot contribute"):
            plan.contribute(100, contributor=stranger)
        _step_to(model, 2032, 3)
        plan.distribute(3_000)

        def booked(person):
            return [e.amount for e in person.income.entries if e.source == "zy_spousal_rrsp"]

        self.assertEqual((booked(ann), booked(bo)), ([3_000.0], []))


class TestPayrollMaximum(_FullPacks):
    def test_two_employers_over_withhold_and_the_return_refunds_it(self):
        model = _model()
        person = _person(Family(model), "Pat", 40, country="ZZ", spending=1_200)
        BankAccount(person, company="ZZ Bank", balance=10_000, interest_pct=0.0)
        for company in ("ZZ One", "ZZ Two"):
            Job(
                person,
                company=company,
                salary=Salary(model, base_annual=30_000),
                payroll=PayrollDeductions(withholding="w4_default"),
            )
        _run(model)
        profile = person.profile("ZZ")
        self.assertAlmostEqual(profile.contributions[2030], 3_000.0, places=6)
        result = self.result(self.zz, 2030, person)
        self.assertAlmostEqual(result.credits_refundable, 1_000.0, places=6)
        self.assertAlmostEqual(result.total, 6_000.0, places=6)
        self.assertAlmostEqual(result.balance_due, 5_000.0, places=6)


class TestWithdrawalWithholding(_FullPacks):
    def test_twenty_percent_is_withheld_and_credited(self):
        model = _model(2031)
        person = _person(Family(model), "Yan", 70, spending=12_000)
        bank = BankAccount(person, company="ZY Bank", balance=0.0, interest_pct=0.0)
        rrsp = RegisteredAccount(person, ZY_RRSP, balance=50_000, opening_room=0.0, growth_pct=0.0)
        _step_to(model, 2031, 1)
        self.assertAlmostEqual(rrsp.balance, 50_000 - 15_000, places=4)
        frame = model.ledger.to_frame()
        withheld = frame[(frame.cause == "ZY tax withheld") & (frame.year == 2030)]
        self.assertEqual(len(withheld), 12)
        self.assertAlmostEqual(withheld.amount.sum(), 3_000.0, places=4)
        self.assertAlmostEqual(person.profile("ZY").withheld[2030], 3_000.0, places=4)
        result = self.result(self.zy, 2030, person)
        self.assertAlmostEqual(result.total, 1_500.0, places=4)
        self.assertAlmostEqual(result.withheld, 3_000.0, places=4)
        self.assertAlmostEqual(result.balance_due, -1_500.0, places=4)
        _step_to(model, 2031, 6)
        frame = model.ledger.to_frame()
        refund = frame[(frame.year == 2031) & (frame.month == 5) & (frame.cause == "2030 tax refund")]
        self.assertAlmostEqual(refund.amount.sum(), 1_500.0, places=4)
        self.assertGreater(bank.balance, 0.0)


class TestThePensionRecovery(_FullPacks):
    def test_the_zy_pension_is_recovered_above_the_threshold(self):
        model = _model()
        person = _person(Family(model), "Old", 70, birth="1960-01")
        BankAccount(person, company="ZY Bank", balance=50_000, interest_pct=0.0)
        Pension(person, company="ZY Fund", vesting_years=0, benefit_annual=50_000, jurisdiction="ZY")
        ZY_PENSION.record_for(person).prior_years = 40.0
        PublicPensionClaim(person, "zy_pension", claim_age=65)
        _run(model)
        result = self.result(self.zy, 2030, person)
        self.assertAlmostEqual(result.detail.income, 62_000.0, places=4)
        self.assertAlmostEqual(result.detail.pension_recovery, 3_300.0, places=4)
        self.assertAlmostEqual(result.other_taxes, 3_300.0, places=4)
        self.assertAlmostEqual(result.total, 18_900.0, places=4)


class TestFinancedPremium(_FullPacks):
    def test_under_twenty_percent_down_the_premium_joins_the_principal(self):
        model = _model()
        person = _person(Family(model), "Hal", 40)
        BankAccount(person, company="ZY Bank", balance=200_000, interest_pct=0.0)
        mortgage = Mortgage(original_amount=450_000, start_year=2030, term_years=30, rate_pct=0.0)
        expenses = HomeExpenses(
            model=model,
            property_tax_pct=0.0,
            insurance_pct=0.0,
            maintenance_annual=0,
            maintenance_growth_pct=0.0,
            improvement_annual=0,
            improvement_growth_pct=0.0,
            hoa_annual=0,
            hoa_growth_pct=0.0,
        )
        Home(
            person,
            "ZY House",
            500_000,
            value_growth_pct=0.0,
            mortgage=mortgage,
            expenses=expenses,
            purchase=HomePurchase(down_payment=50_000),
        )
        self.assertAlmostEqual(mortgage.principal, 468_000.0, places=6)
        self.assertAlmostEqual(mortgage.monthly_payment, 468_000 / 360, places=6)
        frame = model.ledger.to_frame()
        self.assertAlmostEqual(frame[frame.sink == "ZY: mortgage insurer"].amount.sum(), 18_000.0, places=6)
        self.assertAlmostEqual(frame[frame.sink == "ZY: land transfer tax"].amount.sum(), 10_000.0, places=6)
        _run(model)
        # Bought in January: eleven payments of 1,300, February to December.
        self.assertAlmostEqual(mortgage.principal, 468_000 - 11 * 468_000 / 360, places=4)


class TestIncomeOfARegisteredWithdrawal(_FullPacks):
    def test_a_draw_books_ordinary_income_sourced_in_the_kinds_country(self):
        model = _model()
        person = _person(Family(model), "Ida", 70, country="ZZ")
        plan = RegisteredAccount(person, ZZ_RSP, balance=1_000, opening_room=0.0, growth_pct=0.0)
        self.assertEqual(plan.distribute(400.0), 400.0)
        (entry,) = [e for e in person.income.entries if e.source == "zz_rsp"]
        self.assertEqual(
            (entry.income_type, entry.amount, entry.currency, entry.source_country),
            (IncomeType.PRETAX_DISTRIBUTION, 400.0, "ZZD", "ZZ"),
        )


class TestEarlyWithdrawalPenalty(_FullPacks):
    def test_a_draw_before_60_pays_ten_percent_more(self):
        model = _model()
        person = _person(Family(model), "Max", 50, country="ZZ", spending=12_000)
        BankAccount(person, company="ZZ Bank", balance=0.0, interest_pct=0.0)
        plan = RegisteredAccount(person, ZZ_RSP, balance=50_000, opening_room=0.0, growth_pct=0.0)
        self.assertEqual(plan.classes(2030), ("tax_deferred",))
        _run(model)
        # 12,000 drawn (no withholding for a resident): ZZ 10% = 1,200, plus the 10% penalty, 1,200.
        result = self.result(self.zz, 2030, person)
        self.assertAlmostEqual(plan.balance, 38_000.0, places=4)
        self.assertAlmostEqual(result.detail.penalty, 1_200.0, places=4)
        self.assertAlmostEqual(result.other_taxes, 1_200.0, places=4)
        self.assertAlmostEqual(result.total, 2_400.0, places=4)
