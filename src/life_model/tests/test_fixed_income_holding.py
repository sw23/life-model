# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a bond fund or an I bond earns in its own currency, what a fixed-income holding carries over at a death, and
holdings dated after they enter the run.

**Another currency.** With a dollar bond return of 3% and a ZZD one of 6%, 10,000 grow to **10,300** and **10,600** in a
year. An I bond with a 1% fixed rate pays 1% + 2 x 2.5% + 1% x 2.5% = **6.025%** at 5% inflation (TreasuryDirect).

**A death.** 26 USC 1014(a)(1): the basis of a fund bought for 40,000 and worth 100,000 becomes 100,000, and 26 USC
1223(9) makes a sale within the year long-term. 1014(c) leaves out income in respect of a decedent: the interest of a CD
or an I bond that nobody has paid tax on.
"""

import unittest

from ..account.brokerage import BrokerageAccount, Lot
from ..account.fixed_income import FixedIncomeHolding
from ..people.person import Person, Spending
from ..spec import schema as s
from ..spec.validate import validate_spec
from ..tax.income import IncomeType
from .helpers import run_months
from .spec_helpers import minimal
from .stub_residence import register_stubland
from .test_cash_yield import FX, _person


class TestAnotherCurrency(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def _person(self, **zzd):
        return _person(bond_return=3.0, inflation=3.0, currencies={"ZZD": zzd} if zzd else {}, fx=FX)

    def _after_a_year(self, holding):
        run_months(holding.model, holding.step)
        return holding.balance

    def test_a_bond_fund_earns_its_own_currencys_return(self):
        person = self._person(bond_return=6.0)
        for currency, expected in (("USD", 10_300.00), ("ZZD", 10_600.00)):
            with self.subTest(currency=currency):
                fund = FixedIncomeHolding(person, kind="bond_fund", face=10_000, rate_pct=2, currency=currency)
                self.assertAlmostEqual(self._after_a_year(fund), expected, places=6)

    def test_an_i_bond_reads_its_own_currencys_inflation(self):
        person = self._person(inflation=5.0)
        for currency, expected in (("USD", 4.015), ("ZZD", 6.025)):
            bond = FixedIncomeHolding(person, kind="i_bond", face=10_000, rate_pct=1, currency=currency)
            self.assertAlmostEqual(bond.i_bond_composite_rate(), expected, places=9)

    def test_without_a_series_only_the_stated_rate_is_earned(self):
        person = self._person()
        fund = FixedIncomeHolding(person, kind="bond_fund", face=10_000, rate_pct=2, currency="ZZD")
        self.assertAlmostEqual(self._after_a_year(fund), 10_000 * (1 + 0.02 / 12) ** 12, places=6)
        self.assertAlmostEqual(fund.cost_basis, fund.balance, places=6)  # the price has not moved
        bond = FixedIncomeHolding(person, kind="i_bond", face=10_000, rate_pct=1, currency="ZZD")
        self.assertAlmostEqual(bond.i_bond_composite_rate(), 1.0, places=9)
        stated = FixedIncomeHolding(person, kind="bond_fund", face=10_000, rate_pct=2, growth_pct=5, currency="ZZD")
        self.assertAlmostEqual(self._after_a_year(stated), 10_500.00, places=6)


class TestAtADeath(unittest.TestCase):
    def _heir_sells(self, **holding):
        person = _person()
        child = Person(person.family, "Test Child", 25, 65, Spending(person.model, base_annual=0))
        person.estate_beneficiary = child
        held = FixedIncomeHolding(person, **holding)
        person.die()
        self.assertIs(held.person, child)
        got = held.redeem(held.balance)
        return got, {e.income_type: e.amount for e in child.income.entries if e.amount}

    def test_a_bond_funds_basis_moves_to_its_value(self):
        for basis in (40_000, 130_000):  # a gain, and a loss, which does not pass to the heir either
            with self.subTest(basis=basis):
                got, income = self._heir_sells(kind="bond_fund", face=100_000, rate_pct=3, cost_basis=basis)
                self.assertEqual((got, income), (100_000, {}))

    def test_a_gain_after_the_death_is_long_term(self):
        person = _person()
        fund = FixedIncomeHolding(person, kind="bond_fund", face=100_000, rate_pct=3, cost_basis=40_000)
        fund.step_up_basis_at_death()
        fund.balance += 1_000
        fund.redeem(fund.balance)
        self.assertEqual(
            [(e.income_type, e.amount) for e in person.income.entries], [(IncomeType.LONG_TERM_CAPITAL_GAIN, 1_000)]
        )

    def test_untaxed_interest_is_the_heirs_income(self):
        got, income = self._heir_sells(
            kind="i_bond", face=10_000, rate_pct=1, accrued_interest=4_000, purchased="2010-01"
        )
        self.assertEqual((got, income), (10_000, {IncomeType.TREASURY_INTEREST: 4_000}))
        got, income = self._heir_sells(kind="cd", face=10_000, rate_pct=4, accrued_interest=300, maturity="2028-01")
        self.assertEqual((got, income), (10_300, {IncomeType.INTEREST: 300}))
        got, income = self._heir_sells(kind="treasury", face=10_000, rate_pct=4, maturity="2030-01")
        self.assertEqual((got, income), (10_000, {}))


class TestTheValidator(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def _findings(self, code, account, economy=None, *, year=None, month=None, start="2026-01"):
        data = minimal(accounts=[{"kind": "bank", "balance": 20_000, "interest_pct": 2}])
        data["meta"].update({"start_year": int(start[:4]), "start": start, "end_year": 2032})
        data["economy"] = {"fx": FX, **(economy or {})}
        if year is None:
            data["people"][0]["accounts"].append(account)
        else:
            at = {"year": year, **({"month": month} if month else {})}
            data["events"] = [{"id": "open", "action": "add_account", "at": at, "person": "pat", "account": account}]
        return [(f.level, f.path) for f in validate_spec(s.HouseholdSpec.model_validate(data)) if f.code == code]

    def test_a_holding_in_a_currency_without_a_series(self):
        code = "missing_fixed_income_series"
        fund = {"kind": "fixed_income", "instrument": "bond_fund", "face": 100, "rate_pct": 3, "currency": "ZZD"}
        path = "people[0].accounts[1]"
        self.assertEqual(self._findings(code, fund), [("warning", path)])
        self.assertEqual(self._findings(code, {**fund, "instrument": "i_bond"}), [("warning", path)])
        self.assertEqual(self._findings(code, {**fund, "instrument": "cd"}), [])
        self.assertEqual(self._findings(code, {**fund, "currency": "USD"}), [])
        self.assertEqual(self._findings(code, {**fund, "currency": "QQQ"}), [])  # reported as unknown_currency
        self.assertEqual(self._findings(code, fund, {"currencies": {"ZZD": {"bond_return_pct": 6}}}), [])

    def test_what_was_acquired_after_the_account_enters_the_run(self):
        code = "acquired_after_start"

        def lots(**date):
            return {"kind": "brokerage", "lots": [{"value": 1, "cost_basis": 1, "acquired_year": 2010}, _lot(**date)]}

        def _lot(**date):
            return {"value": 100, "cost_basis": 50, **date}

        late = [("error", "people[0].accounts[1].lots[1]")]
        self.assertEqual(self._findings(code, lots(acquired_year=2031)), late)
        self.assertEqual(self._findings(code, lots(acquired_year=2026, acquired_month=2)), late)
        self.assertEqual(self._findings(code, lots(acquired_month=2)), late)
        self.assertEqual(self._findings(code, lots(acquired_month=2), start="2026-03"), [])
        self.assertEqual(self._findings(code, lots(acquired_year=2026)), [])
        self.assertEqual(self._findings(code, lots()), [])
        event = [("error", "events[0].account.lots[1]")]
        self.assertEqual(self._findings(code, lots(acquired_year=2028), year=2027), event)
        self.assertEqual(self._findings(code, lots(acquired_year=2027, acquired_month=5), year=2027, month=6), [])
        fund = {"kind": "fixed_income", "instrument": "bond_fund", "face": 100, "rate_pct": 3}
        self.assertEqual(self._findings(code, {**fund, "purchased": "2025-12"}), [])
        self.assertEqual(
            self._findings(code, {**fund, "purchased": "2026-02"}), [("error", "people[0].accounts[1].purchased")]
        )

    def test_a_lot_of_a_later_date_is_an_error_in_python_too(self):
        with self.assertRaisesRegex(ValueError, "acquired in 2027-01 is not held yet in 2026-01"):
            BrokerageAccount(_person(), company="Broker", lots=[Lot(100, 50, "2027")])


if __name__ == "__main__":
    unittest.main()
