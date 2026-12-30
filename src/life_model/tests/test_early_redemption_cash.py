# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Bills paid from a holding that forfeits interest when it is cashed early.

A CD of 100,000 at 6% with a penalty of 12 months of interest forfeits 6% of what is cashed. A bill of 2,000 then takes
2,000 / 0.94 = 2,127.66 off the CD: 127.66 is forfeited (and deductible, 26 USC 62(a)(9)) and 2,000 pays the bill. The
household has no unpaid bill until the CD is spent. An I bond forfeits its last three months of interest the same way.
"""

import random
import unittest
from typing import Any

from ..account.bank import BankAccount
from ..account.fixed_income import FixedIncomeHolding
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..spec import build_household, spec_from_model
from ..tax.income import IncomeType, preserved_income
from .stub_countries import FX, ZZTaxSystem, register_stub_countries

BILL = 2_000
SHARE = 0.06


def _config(**economy) -> FinancialConfig:
    cfg = FinancialConfig()
    cfg.apply_scenario("still", {"economy": {"inflation": 0.0, **economy}})
    return cfg


def _alex(*, floors: "dict | None" = None, bill: float = BILL, end: int = 2026) -> Person:
    model = LifeModel(start_year=2026, end_year=end, seed=1, checks="strict", config=_config(), collect="month")
    alex = Person(Family(model, withdrawal_floors=floors), "Alex", 50, 45, Spending(model, base_annual=12 * bill))
    BankAccount(owner=alex, company="Bank", balance=0, interest_pct=0)
    return alex


def _cd(owner: Person, face: float = 100_000, *, reserve: bool = False, **kwargs) -> FixedIncomeHolding:
    terms: dict[str, Any] = {"rate_pct": 6, "purchased": "2025-01", "maturity": "2031-01"}
    terms |= {"early_withdrawal_penalty_months": 12} | kwargs
    return FixedIncomeHolding(owner, kind="cd", face=face, reserve=reserve, **terms)


def _i_bond(owner: Person, *, reserve: bool = False) -> FixedIncomeHolding:
    return FixedIncomeHolding(
        owner, kind="i_bond", face=100_000, rate_pct=4, accrued_interest=8_000, purchased="2024-01", reserve=reserve
    )


def _posted(model, **where) -> float:
    frame = model.ledger.to_frame()
    for column, value in where.items():
        frame = frame[frame[column] == value]
    return float(frame.amount.sum())


class TestAMonthlyBillIsPaidInFull(unittest.TestCase):
    def test_a_cd_is_cashed_for_the_bill_and_its_penalty(self):
        for reserve in (False, True):
            with self.subTest(reserve=reserve):
                alex = _alex()
                cd = _cd(alex, reserve=reserve)
                alex.model.step()
                self.assertEqual(alex.debt, 0)
                self.assertAlmostEqual(alex.bank_account_balance, 0, places=6)
                self.assertAlmostEqual(cd.balance, 100_500 - BILL / (1 - SHARE), places=6)
                self.assertAlmostEqual(_posted(alex.model, kind="penalty"), 127.66, places=2)
                self.assertAlmostEqual(_posted(alex.model, kind="withdrawal"), BILL, places=6)

    def test_the_penalty_is_deducted_and_no_bill_is_unpaid_all_year(self):
        alex = _alex()
        _cd(alex)
        alex.model.run()
        self.assertEqual(alex.debt, 0)
        self.assertEqual(list(alex.model.event_log.of_kind("shortfall_debt")), [])
        ret = alex.model.tax_returns[2026]
        self.assertAlmostEqual(ret.taxable_interest - ret.agi, 12 * BILL / (1 - SHARE) * SHARE, places=2)

    def test_an_i_bond_is_cashed_for_the_bill_and_the_forfeited_interest(self):
        for reserve in (False, True):
            with self.subTest(reserve=reserve):
                alex = _alex()
                bond = _i_bond(alex, reserve=reserve)
                alex.model.step()
                # No inflation: 4% compounded semiannually. January's interest and that of the two months before the run
                # are forfeited: what is cashed is worth what it was three months earlier (31 CFR §359.7).
                value = 100_000 * 1.02 ** (1 / 6)
                self.assertEqual(alex.debt, 0)
                self.assertAlmostEqual(bond.balance, value - BILL * 1.02 ** (3 / 6), places=6)
                self.assertAlmostEqual(alex.bank_account_balance, 0, places=6)

    def test_no_penalty_no_gross_up(self):
        for terms in ({"early_withdrawal_penalty_months": 0}, {"rate_pct": 0}, {"kind": "treasury"}):
            with self.subTest(terms=terms):
                alex = _alex()
                kind = terms.get("kind", "cd")
                extra = {k: v for k, v in terms.items() if k != "kind"}
                if kind == "cd":
                    held = _cd(alex, **extra)
                else:
                    held = FixedIncomeHolding(alex, kind=kind, face=100_000, rate_pct=0, reserve=False)
                interest = 100_000 * held.rate_pct / 1_200
                alex.model.step()
                self.assertAlmostEqual(held.balance, 100_000 + interest - BILL, places=6)
                self.assertEqual(alex.debt, 0)


class TestHoldingsThatRunOut(unittest.TestCase):
    def test_a_cd_too_small_for_the_bill_is_cashed_whole(self):
        alex = _alex()
        cd = _cd(alex, 1_000)
        alex.model.step()
        self.assertEqual(cd.balance, 0)
        # 1,005 with January's interest, less 6%.
        self.assertAlmostEqual(alex.debt, BILL - 1_005 * (1 - SHARE), places=2)

    def test_the_next_holding_pays_only_what_the_first_could_not(self):
        alex = _alex()
        first = _cd(alex, 1_000, maturity="2028-01")
        second = _cd(alex, maturity="2029-01", early_withdrawal_penalty_months=6)
        alex.model.step()
        self.assertEqual((first.balance, alex.debt), (0, 0))
        self.assertAlmostEqual(second.balance, 100_500 - (BILL - 1_005 * 0.94) / 0.97, places=6)

    def test_the_next_holding_is_untouched_when_the_first_pays(self):
        for bill in (2_000, 1_234.56, 777.77, 3_333.33):
            with self.subTest(bill=bill):
                alex = _alex(bill=bill)
                _cd(alex, maturity="2028-01")
                second = _cd(alex, maturity="2029-01")
                alex.model.step()
                self.assertEqual(second.balance, 100_500)
                self.assertAlmostEqual(alex.debt, 0, places=6)

    def test_a_cd_whose_penalty_is_all_of_it_is_left_alone(self):
        alex = _alex()
        cd = _cd(alex, 1_000, rate_pct=50, early_withdrawal_penalty_months=24)
        self.assertEqual(alex.redeem_fixed_income(500, reserve=False), 0)
        self.assertEqual(cd.balance, 1_000)

    def test_a_negative_rate_forfeits_nothing(self):
        cd = _cd(_alex(), rate_pct=-1)
        self.assertEqual(cd.redeem(1_000), 1_000)

    def test_the_penalty_counts_against_a_floor(self):
        for reserve, source in ((False, "fixed_income"), (True, "reserve")):
            with self.subTest(source=source):
                alex = _alex(floors={source: 99_000})
                cd = _cd(alex, reserve=reserve)
                alex.model.step()
                self.assertAlmostEqual(cd.balance, 99_000, places=6)
                self.assertAlmostEqual(alex.debt, BILL - 1_500 * (1 - SHARE), places=2)


class TestAnIBondCashedInParts(unittest.TestCase):
    def test_each_part_forfeits_its_own_three_months(self):
        # In the sixth month the value is 100,000 x 1.02 and the last three months earned 1.02 - 1.02^(1/2) of 100,000.
        for first in (0.5, 0.9, 0.995):
            with self.subTest(first=first):
                alex = _alex(bill=0)
                bond = _i_bond(alex)
                for _ in range(6):
                    alex.model.step()
                value = bond.balance
                cash = bond.redeem(value * first) + bond.redeem(value)
                self.assertEqual(bond.balance, 0)
                self.assertAlmostEqual(value, 102_000, places=6)
                self.assertAlmostEqual(value - cash, 100_000 * (1.02 - 1.02**0.5), places=6)

    def test_what_is_left_after_a_large_bill_still_pays(self):
        alex = _alex(bill=0)
        bond = _i_bond(alex)
        for _ in range(6):
            alex.model.step()
        alex.redeem_fixed_income(100_500, reserve=False)
        self.assertGreater(bond.balance, 200)
        self.assertAlmostEqual(alex.redeem_fixed_income(200, reserve=False), 200, places=6)


class TestAnIBondBoughtBeforeTheRun(unittest.TestCase):
    """31 CFR §359.7: a bond cashed within five years is worth what it was three months earlier, never less than its
    issue price. The first months of a run forfeit interest that was earned before it."""

    @staticmethod
    def bond(months=0, *, config=None, **terms) -> FixedIncomeHolding:
        """A bond of 100,000 at the start of 2026, ``months`` later, for an owner with no bills."""
        model = LifeModel(start_year=2026, end_year=2032, seed=1, checks="strict", config=config or _config())
        alex = Person(Family(model), "Alex", 50, 45, Spending(model, base_annual=0))
        BankAccount(owner=alex, company="Bank", balance=0, interest_pct=0)
        given: dict[str, Any] = {"rate_pct": 4, "accrued_interest": 8_000, "purchased": "2024-01", "reserve": False}
        bond = FixedIncomeHolding(alex, kind="i_bond", face=100_000, **(given | terms))
        for _ in range(months):
            model.step()
        return bond

    def test_forfeits_three_months_from_the_first(self):
        for months in range(6):
            with self.subTest(months=months):
                bond = self.bond(months)
                cash = bond.redeem(bond.balance)
                self.assertAlmostEqual(cash, 100_000 * 1.02 ** ((months - 3) / 6), places=6)
                self.assertAlmostEqual(bond.person.income.entries[-1].amount, cash - 92_000, places=6)

    def test_forfeits_three_months_when_cashed_in_parts(self):
        for months in (0, 1, 2):
            with self.subTest(months=months):
                bond = self.bond(months)
                cash = bond.redeem(60_000)
                bond.model.step()
                cash += bond.redeem(bond.balance)
                before = 60_000 * 1.02 ** (-3 / 6)
                rest = (100_000 * 1.02 ** (months / 6) - 60_000) * 1.02 ** (-2 / 6)
                self.assertAlmostEqual(cash, before + rest, places=6)

    def test_never_below_the_issue_price(self):
        # 100,300 on a bond issued for 100,000 or with no interest stated: only what it has earned is lost.
        for accrued in (0, 300):
            with self.subTest(accrued=accrued):
                bond = self.bond(1, accrued_interest=accrued)
                self.assertAlmostEqual(bond.redeem(bond.balance), 100_000 - accrued, places=6)

    def test_at_the_earliest_the_bond_is_a_year_old_and_the_run_has_seen_the_three_months(self):
        bond = self.bond(0, purchased="2025-11", accrued_interest=0)
        for _ in range(10):
            self.assertEqual(bond.redeemable, 0)
            bond.model.step()
        self.assertEqual((bond.model.year, bond.model.month), (2026, 11))
        self.assertAlmostEqual(bond.redeem(bond.balance), 100_000 * 1.02 ** (7 / 6), places=6)

    def test_after_five_years_nothing_is_forfeited(self):
        for purchased, forfeited in (("2021-02", True), ("2021-01", False), ("2015-06", False)):
            with self.subTest(purchased=purchased):
                bond = self.bond(purchased=purchased)
                self.assertAlmostEqual(
                    bond.redeem(bond.balance), 100_000 * (1.02 ** (-3 / 6) if forfeited else 1), places=6
                )

    def test_no_interest_nothing_to_forfeit(self):
        bond = self.bond(1, rate_pct=0)
        self.assertEqual(bond.redeem(bond.balance), 100_000)

    def test_a_quote_changes_nothing(self):
        bond = self.bond()
        self.assertEqual(bond.quote_for(2_000), bond.quote_for(2_000))
        bond.model.step()
        self.assertAlmostEqual(bond.balance, 100_000 * 1.02 ** (1 / 6), places=6)

    def test_a_saved_and_loaded_household_forfeits_the_same(self):
        for months in (12, 24):
            for later in (0, 1, 2, 3):
                with self.subTest(months=months, later=later):
                    unbroken = self.bond(months, config=FinancialConfig(), purchased="2024-04")
                    saved = spec_from_model(unbroken.model)
                    built = build_household(saved, config=FinancialConfig())
                    (loaded,) = built.model.registries.fixed_income.get_all_items()
                    for bond in (unbroken, loaded):
                        for _ in range(later):
                            bond.model.step()
                    first, second = unbroken.quote(unbroken.balance), loaded.quote(loaded.balance)
                    self.assertGreater(first.lost, 1_000)
                    self.assertAlmostEqual(first.lost, second.lost, places=2)
                    self.assertAlmostEqual(first.cash, second.cash, places=2)


class TestAHoldingInAnotherCurrency(unittest.TestCase):
    def test_the_bill_is_grossed_up_for_the_spread_and_the_penalty(self):
        register_stub_countries(self, zz=ZZTaxSystem())
        pairs = {pair: {"mode": "path", "rate": rate, "paths": dict(paths)} for pair, (rate, paths) in FX.items()}
        config = _config(fx={"cost_pct": 1.0, "pairs": pairs})
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=config)
        rae = Person(Family(model), "Rae", 50, 45, Spending(model, base_annual=12 * BILL), country="ZZ")
        BankAccount(rae, company="ZZ Bank", balance=0, interest_pct=0, currency="ZZD")
        cd = _cd(rae, currency="ZYD")
        model.step()
        # 2 ZYD per ZZD with a spread of 1%, then the 6% the CD forfeits.
        self.assertAlmostEqual(cd.balance, 100_500 - BILL * 2 / 0.99 / 0.94, places=5)
        self.assertAlmostEqual(rae.debt, 0, places=6)


class TestDecember(unittest.TestCase):
    def test_the_tax_is_paid_once_and_in_full(self):
        # The IRA conversion's tax comes from the CD: nothing is left over in the bank and nothing is owed.
        for reserve in (False, True):
            for held in (_cd, _i_bond):
                with self.subTest(reserve=reserve, held=held.__name__):
                    alex = _alex()
                    held(alex, reserve=reserve)
                    for _ in range(11):
                        alex.model.step()
                    alex.income.add(IncomeType.PRETAX_DISTRIBUTION, 90_000)
                    alex.model.step()
                    ret = alex.model.tax_returns[2026]
                    self.assertGreater(ret.total_tax, 5_000)
                    self.assertAlmostEqual(alex.bank_account_balance, 0, delta=0.02)
                    self.assertEqual(alex.debt, 0)
                    raised = _posted(alex.model, kind="withdrawal", year=2026, month=12)
                    self.assertAlmostEqual(raised, ret.total_tax + BILL, delta=0.02)

    def test_the_preview_is_the_redemption(self):
        rng = random.Random(5)
        for trial in range(60):
            reserve = trial % 2 == 0
            source = "reserve" if reserve else "fixed_income"
            floor = rng.choice([None, rng.uniform(1_000, 60_000)])
            alex = _alex(floors=floor and {source: floor}, bill=0, end=2027)
            if reserve:
                BankAccount(alex, company="Savings", balance=rng.uniform(0, 9_000), interest_pct=0, reserve=True)
            for _ in range(rng.randint(1, 3)):
                months = rng.choice([0, 3, 12, 24])
                _cd(alex, rng.uniform(500, 40_000), reserve=reserve, early_withdrawal_penalty_months=months)
            _i_bond(alex, reserve=reserve).balance = rng.uniform(10_000, 50_000)
            for _ in range(4):
                alex.model.step()
            unit = PaymentUnit.for_member(alex)
            ask = rng.uniform(100, 150_000)
            held = unit._source_balance(alex, source)
            with self.subTest(trial=trial), alex.model.ledger.caused_by("test"):
                with preserved_income([alex]):
                    cash = unit._preview_redemption(source, ask)
                    booked = [(e.income_type, e.amount, e.source) for e in alex.income.entries]
                raised = unit._raise_cash(source, ask)
                self.assertAlmostEqual(cash, raised, places=6)
                after = [(e.income_type, e.amount, e.source) for e in alex.income.entries]
                self.assertEqual(len(booked), len(after))
                for (kind, amount, origin), (kind2, amount2, origin2) in zip(booked, after, strict=True):
                    self.assertEqual((kind, origin), (kind2, origin2))
                    self.assertAlmostEqual(amount, amount2, places=6)
                if floor is not None:
                    self.assertGreaterEqual(unit._source_balance(alex, source), min(floor, held) - 0.01)


if __name__ == "__main__":
    unittest.main()
