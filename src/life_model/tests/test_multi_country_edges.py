# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Edge cases of households in more than one country: foreign tax kept per filer, a draw sized in the payment
currency, a residency entry that becomes a move after an earlier move, a residency entry and a move event giving
the same ledger, a refund converted net of the FX spread, and a charge and a refund netted in one currency.

Rates (fixed): 2 ZYD per ZZD, 4 ZZD and 8 ZYD per USD.

* **Foreign tax per filer.** A ZY couple sharing one waterfall: Ann has a 48,000 ZZD ZZ pension (ZZ's 15%: 7,200 ZZD =
  14,400 ZYD), Bob a 4,000 ZZD one (600 ZZD = 1,200 ZYD) and a 24,000 ZYD ZY pension. Each ZY return is credited only
  its own filer's ZZ tax: Ann **14,400**, Bob **1,200** (credits 15,600 in all, what ZZ levied).
* **Sizing in the payment currency.** Rae (a ZZ resident since February 2026, payment currency USD) owes ZZ's 10% on a
  48,000 ZZD pension = 4,800 ZZD; 2027 settles in December from a USD IRA with an empty bank. The draw is sized in USD,
  so ZZ sees it at 4 ZZD per USD: ``g = (4,800 + 0.1 x 4 g) / 4`` gives g = **1,333.33 USD** and ZZ's tax 4,800 + 0.1 x
  5,333.33 = **5,333.33 ZZD**, paid in full (no debt).
* **An entry that becomes a move.** Ann lives in ZZ with an entry ``2028-01: ZZ``; she moves to ZY in June 2027, so
  the entry is a return to ZZ, and its month runs the move's steps (her 48,000 ZYD budget back to 24,000 ZZD).
* **The same ledger either way.** The ``test_residency_moves`` household with the ZZ job withholding: a move event and
  a residency entry give the same ledger, July's paycheck included, and an 80-year-old ZZ resident (ZZ's ``q`` is 1.0
  from 80) moving in their birthday month dies in the same month either way.
* **A January move and the year-start sweep.** Alex (ZZ) keeps 10,000 ZZD in his bank and sweeps the rest into a
  ``zz_tfsa`` (5,000 of room, contributions only while resident in ZZ) at each year's start. 2030 sweeps 5,000 (the
  room); 2031 opens with 30,000 - 5,000 - 12,000 of spending = 13,000, a 3,000 surplus. He moves to Texas in January
  2031: by a residency entry or by a move event, he is a Texan when 2031's sweep runs, so it puts **nothing** in (the
  TFSA stays at **5,000**, with no excess), and the two ledgers are the same.
* **A refund through the spread.** A December lump settlement that nets to a refund in a currency without a bank
  arrives net of the 1% spread: a 1,000 ZYD refund into a ZZD bank is 1,000 / 2 x 0.99 = **495 ZZD**.
* **A charge and a refund in one currency.** Ann owes 2,000 ZYD and Bo is refunded 500 ZYD; the couple has only a ZZD
  bank and the spread is 1%. The bank converts the net 1,500 ZYD: 1,500 / 2 / 0.99 = **757.58 ZZD**, and the lines
  post exactly that: Ann's 2,000 grossed up (1,010.10) less Bo's 500 grossed up the same way (252.53), not net of the
  spread (247.50, which would post 762.60). In a run: Ann's 30,000 ZYD ZY pension owes 6,000 ZYD at settlement and Bo's
  12,000 ZYD RRSP draw, withheld 20% (2,400), is refunded 1,500; the bank pays 4,500 / 2 / 0.99 = **2,272.73 ZZD**
  and the year conserves money month by month.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..account.registered import RegisteredAccount
from ..checks import assert_conservation
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..jurisdiction import Citizenship, Jurisdiction
from ..ledger import FlowKind
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.payment_unit import BillLine, PaymentUnit
from ..people.person import Person, Spending
from ..policies import SavingsPolicy
from ..spec.builder import build_model
from ..spec.io import loads
from . import test_residency_moves
from .stub_countries import FX, ZYTaxSystem, ZZTaxSystem, register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZY_RRSP
from .stub_countries.zy import full_zy_system
from .stub_countries.zz import full_zz_system
from .test_country_move import _config


def _run(model) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()


class TestForeignTaxPerFiler(unittest.TestCase):
    def test_each_return_is_credited_its_own_filers_foreign_tax(self):
        _, zy = register_stub_countries(self, zz=ZZTaxSystem(), zy=ZYTaxSystem())
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=stub_fx_config())
        family = Family(model)
        ann = Person(family, "Ann", 70, 65, Spending(model, base_annual=0), country="ZY")
        bob = Person(family, "Bob", 70, 65, Spending(model, base_annual=0), country="ZY")
        ann.get_married(bob)
        BankAccount(ann, company="ZY Bank", balance=100_000, interest_pct=0.0, currency="ZYD")
        Pension(ann, company="ZZ Fund", vesting_years=0, benefit_annual=48_000, jurisdiction="ZZ", currency="ZZD")
        Pension(bob, company="ZZ Fund B", vesting_years=0, benefit_annual=4_000, jurisdiction="ZZ", currency="ZZD")
        Pension(bob, company="ZY Fund", vesting_years=0, benefit_annual=24_000, jurisdiction="ZY", currency="ZYD")
        _run(model)
        self.assertEqual(len(PaymentUnit.build(family)), 1)
        for person, paid in ((ann, 14_400.0), (bob, 1_200.0)):
            with self.subTest(person.name):
                result, inputs = zy.settled[(2026, person.unique_id)]
                self.assertAlmostEqual(inputs.foreign_tax[("ZZ", "pension")], paid, places=6)
                self.assertAlmostEqual(result.foreign_tax_credit, paid, places=6)
        # The waterfall's question, asked of a mid-year state, credits per filer too.
        model2 = LifeModel(start_year=2026, end_year=2026, seed=1, config=stub_fx_config())
        family2 = Family(model2)
        a2 = Person(family2, "Ann", 70, 65, Spending(model2, base_annual=0), country="ZY")
        b2 = Person(family2, "Bob", 70, 65, Spending(model2, base_annual=0), country="ZY")
        a2.get_married(b2)
        BankAccount(a2, company="ZY Bank", balance=100_000, interest_pct=0.0, currency="ZYD")
        Pension(a2, company="ZZ Fund", vesting_years=0, benefit_annual=48_000, jurisdiction="ZZ", currency="ZZD")
        Pension(b2, company="ZZ Fund B", vesting_years=0, benefit_annual=4_000, jurisdiction="ZZ", currency="ZZD")
        Pension(b2, company="ZY Fund", vesting_years=0, benefit_annual=24_000, jurisdiction="ZY", currency="ZYD")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(12):
                model2.step()
        coordinator = PaymentUnit.build(family2)[0].coordinator
        totals = sum(coordinator.in_payment_currency(r.total, r.currency) for r in coordinator.results())
        self.assertAlmostEqual(coordinator.tax_with(), totals, places=6)


class TestSizingInThePaymentCurrency(unittest.TestCase):
    def test_a_draw_is_sized_against_the_tax_in_its_own_currency(self):
        zz, _ = register_stub_countries(self, zz=ZZTaxSystem(settles_next_year=False))
        model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=_config())
        person = Person(
            Family(model),
            "Rae",
            70,
            65,
            Spending(model, base_annual=12_000),
            state="TX",
            residency=[("2026-02", Jurisdiction("ZZ"))],
            citizenships=[Citizenship("ZZ")],
        )
        BankAccount(person, company="USD Bank", balance=0, interest_pct=0.0)
        Pension(person, company="ZZ Fund", vesting_years=0, benefit_annual=48_000, jurisdiction="ZZ", currency="ZZD")
        TraditionalIRA(owner=person, balance=100_000, growth_pct=0)
        _run(model)
        frame = model.ledger.to_frame()
        drawn = frame[(frame.year == 2027) & (frame.cause == "fund 2027 taxes") & (frame.kind == "withdrawal")]
        self.assertAlmostEqual(drawn.amount.sum(), 4_000 / 3, places=4)
        self.assertAlmostEqual(zz.settled[(2027, person.unique_id)][0].total, 16_000 / 3, places=4)
        self.assertEqual(person.debt, 0)


class TestAnEntryThatBecomesAMove(unittest.TestCase):
    def test_the_entry_month_runs_the_moves_steps(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2028, seed=1, checks="strict", config=_config())
        ann = Person(
            Family(model),
            "Ann",
            40,
            65,
            Spending(model, base_annual=24_000),
            country="ZZ",
            residency=[("2028-01", Jurisdiction("ZZ"))],
        )
        BankAccount(ann, company="ZZ Bank", balance=50_000, interest_pct=0.0, currency="ZZD")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (model.year, model.month) != (2027, 6):
                model.step()
            ann.move(Jurisdiction("ZY"))
        _run(model)
        moves = [(e.year, e.month) for e in model.event_log.list if e.kind == EventKind.MOVED_COUNTRY]
        self.assertEqual(moves, [(2027, 6), (2028, 1)])
        self.assertEqual((ann.spending.currency, ann.spending.base), ("ZZD", 24_000.0))


class TestEntryAndEventGiveTheSameLedger(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self, fragments=True)

    def _run(self, text):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(loads(text), seed=1, config=_config())
            model.checks = "strict"
            model.run()
        return model

    def test_withholding_in_the_move_month(self):
        job = "      - {id: local, company: ZZ Local, salary_annual: 60000}\n"
        withheld = "      - {id: local, company: ZZ Local, salary_annual: 60000, payroll: {withholding: w4_default}}\n"
        base = test_residency_moves.BASE.replace(job, withheld)
        self.assertNotEqual(base, test_residency_moves.BASE)
        entry = base.replace("[{country: ZZ}]", "[{country: ZZ}, {from: 2027-07, state: TX}]")
        event = base + "events:\n" + test_residency_moves.MOVE
        by_entry, by_event = self._run(entry), self._run(event)
        self.assertTrue(by_entry.ledger.to_frame().equals(by_event.ledger.to_frame()))
        july = by_event.ledger.to_frame()
        july = july[(july.year == 2027) & (july.month == 7) & (july.kind == "tax")]
        self.assertTrue(len(july))

    def test_a_january_move_before_the_year_start_sweep(self):
        spec = """
meta: {name: Sweep, start_year: 2030, end_year: 2031, reporting_currency: ZZD}
economy:
  currencies: {USD: {inflation_pct: 0}}
  fx: {pairs: {USD/ZZD: {rate: 4}}}
people:
  - id: alex
    name: Alex
    age: 50
    birth: '1980-01'
    gender: male
    retirement_age: 70
    residency: [{country: ZZ}]
    citizenship: [ZZ]
    spending: {amount_annual: 12000, growth_pct: 0}
    accounts:
      - {kind: bank, id: bank, company: ZZ Bank, balance: 30000, interest_pct: 0}
      - {kind: zz_tfsa, country: ZZ, id: tfsa, balance: 0, opening_room: 5000, growth_pct: 0}
"""
        entry = spec.replace("[{country: ZZ}]", "[{country: ZZ}, {from: 2031-01, state: TX}]")
        event = spec + "events:\n  - {action: move, person: alex, at: {year: 2031, month: 1}, country: US, state: TX}\n"
        models = []
        for text in (entry, event):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = build_model(loads(text), seed=1, config=_config())
            model.checks = "strict"
            alex = model.household.people["alex"]
            (tfsa,) = alex.registered_accounts
            # A spec's savings_policy cannot sweep into a zz_tfsa, so the policy is set here.
            alex.savings_policy = SavingsPolicy(cash_floor=10_000, sweep_to=tfsa)
            _run(model)
            assert_conservation(model, monthly=True)
            self.assertAlmostEqual(tfsa.balance, 5_000.0, places=6)
            self.assertEqual(tfsa.excess_contributions(), 0.0)
            models.append(model)
        by_entry, by_event = models
        self.assertTrue(by_entry.ledger.to_frame().equals(by_event.ledger.to_frame()))

    def test_mortality_in_the_move_month(self):
        spec = """
meta: {name: Late move, start_year: 2026, end_year: 2027}
economy:
  fx: {pairs: {USD/ZZD: {rate: 4}}}
  currencies: {ZZD: {}}
people:
  - id: old
    name: Old
    age: 79
    birth: '1946-07'
    gender: male
    retirement_age: 65
    residency: [{country: ZZ}]
    citizenship: [ZZ]
    mortality: stochastic
    spending: {amount_annual: 0, growth_pct: 0}
    accounts:
      - {kind: bank, id: bank, company: Bank, balance: 1000, interest_pct: 0}
"""
        entry = spec.replace("[{country: ZZ}]", "[{country: ZZ}, {from: 2026-07, state: TX}]")
        event = spec + "events:\n  - {action: move, person: old, at: {year: 2026, month: 7}, country: US, state: TX}\n"
        outcomes = []
        for text in (entry, event):
            model = self._run(text)
            outcomes.append(([(e.year, e.month) for e in model.event_log.list if e.kind == EventKind.DIED], model))
        # He turns 80 in July 2026, the move month: ZZ's q is 1.0 from 80, so reading ZZ's table that month would kill
        # him. Either form has him living in Texas that month, under the U.S. table, with the same fate after.
        (entry_deaths, by_entry), (event_deaths, by_event) = outcomes
        self.assertEqual(entry_deaths, event_deaths)
        self.assertNotIn((2026, 7), entry_deaths)
        self.assertTrue(by_entry.ledger.to_frame().equals(by_event.ledger.to_frame()))


class TestARefundThroughTheSpread(unittest.TestCase):
    def test_a_refund_in_another_currency_arrives_net_of_the_spread(self):
        register_stub_countries(self)
        pairs = {pair: {"mode": "path", "rate": rate, "paths": dict(paths)} for pair, (rate, paths) in FX.items()}
        config = FinancialConfig()
        config.apply_scenario("spread", {"economy": {"fx": {"cost_pct": 1.0, "pairs": pairs}}})
        model = LifeModel(start_year=2030, end_year=2030, seed=1, checks="strict", config=config)
        person = Person(Family(model), "Rae", 70, 65, Spending(model, base_annual=0), country="ZZ")
        bank = BankAccount(person, company="ZZ Bank", balance=0.0, interest_pct=0.0, currency="ZZD")
        BankAccount(person, company="ZY Bank", balance=0.0, interest_pct=0.0, currency="ZYD").balance = 0.0
        unit = PaymentUnit.for_member(person)
        # Leave only the ZZD bank: the refund is in a currency without one.
        unit._unit_bank_accounts = lambda: [bank]
        refund = BillLine(-1_000.0, FlowKind.TAX, person, "a ZY refund", sink="ZY: revenue")
        refund.currency = "ZYD"
        unit._pay_lines_converting([refund], "settle", "unpaid", raise_cash=False)
        self.assertAlmostEqual(bank.balance, 1_000 / 2 * 0.99, places=6)
        posted = model.ledger.to_frame()
        posted = posted[posted.cause == "a ZY refund"]
        self.assertAlmostEqual(posted.amount.sum(), -495.0, places=6)


def _spread_config() -> FinancialConfig:
    pairs = {pair: {"mode": "path", "rate": rate, "paths": dict(paths)} for pair, (rate, paths) in FX.items()}
    config = FinancialConfig()
    config.apply_scenario("spread", {"economy": {"fx": {"cost_pct": 1.0, "pairs": pairs}}})
    return config


class TestAChargeAndARefundInOneCurrency(unittest.TestCase):
    def test_the_lines_post_what_the_bank_converted(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2030, end_year=2030, seed=1, checks="strict", config=_spread_config())
        family = Family(model)
        ann = Person(family, "Ann", 70, 65, Spending(model, base_annual=0), country="ZZ")
        bo = Person(family, "Bo", 70, 65, Spending(model, base_annual=0), country="ZZ")
        ann.get_married(bo)
        bank = BankAccount(ann, company="ZZ Bank", balance=10_000.0, interest_pct=0.0, currency="ZZD")
        unit = PaymentUnit.for_member(ann)
        due = BillLine(2_000.0, FlowKind.TAX, ann, "Ann ZY due", sink="ZY: revenue")
        due.currency = "ZYD"
        refund = BillLine(-500.0, FlowKind.TAX, bo, "Bo ZY refund", sink="ZY: revenue")
        refund.currency = "ZYD"
        unit._pay_lines_converting([due, refund], "settle", "unpaid", raise_cash=False)
        converted = 1_500 / 2 / 0.99
        self.assertAlmostEqual(10_000 - bank.balance, converted, places=6)
        posted = model.ledger.to_frame()
        posted = posted[posted.from_account == f"BankAccount:{bank.unique_id}"]
        self.assertAlmostEqual(posted.amount.sum(), converted, places=6)
        self.assertAlmostEqual(posted[posted.cause == "Bo ZY refund"].amount.sum(), -500 / 2 / 0.99, places=6)

    def test_a_couples_settlement_conserves_money(self):
        _, zy = register_stub_countries(self, zz=full_zz_system(), zy=full_zy_system(settles_next_year=False))
        model = LifeModel(start_year=2030, end_year=2030, seed=1, checks="strict", config=_spread_config())
        family = Family(model)
        ann = Person(family, "Ann", 70, 65, Spending(model, base_annual=0), country="ZY")
        bo = Person(family, "Bo", 70, 65, Spending(model, base_annual=0), country="ZY")
        ann.get_married(bo)
        bank = BankAccount(ann, company="ZZ Bank", balance=50_000.0, interest_pct=0.0, currency="ZZD")
        Pension(ann, company="ZY Fund", vesting_years=0, benefit_annual=30_000, jurisdiction="ZY", currency="ZYD")
        rrsp = RegisteredAccount(bo, ZY_RRSP, balance=50_000, opening_room=0.0, growth_pct=0.0)
        model.step()
        ann.receive_cash(rrsp.pay_out(12_000), kind=FlowKind.WITHDRAWAL, from_account=rrsp, cause="a draw")
        _run(model)
        assert_conservation(model, monthly=True)
        self.assertEqual(model.invariant_violations, [])
        self.assertAlmostEqual(zy.settled[(2030, ann.unique_id)][0].balance_due, 6_000.0, places=6)
        self.assertAlmostEqual(zy.settled[(2030, bo.unique_id)][0].balance_due, -1_500.0, places=6)
        frame = model.ledger.to_frame()
        paid = frame[frame.from_account == f"BankAccount:{bank.unique_id}"]
        settled = paid[paid.kind == "tax"]
        self.assertAlmostEqual(settled.amount.sum(), 4_500 / 2, places=6)
        spread = paid[(paid.kind == "fx_cost") & paid.cause.isin(settled.cause)]
        self.assertAlmostEqual(spread.amount.sum(), 4_500 / 2 / 0.99 - 4_500 / 2, places=6)
