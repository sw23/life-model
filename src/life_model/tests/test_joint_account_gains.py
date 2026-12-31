# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A sale from a couple's joint brokerage account in a system that keeps its own record of basis: each spouse has half of the gain.

The rule is the account's (the spec's ``accounts[].joint``: "dividends and realized gains are split half and half between their
returns"), and the engine's own gains follow it (``FinancialAccount.income_owners``). Canada's pools
(:class:`~life_model.countries.ca.profile.ACBPools`) and the records in :mod:`life_model.cross_border.moves` do the same.
"""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..people.family import Family
from .test_ca_acb import buy, fund, gain, household, pools, sell
from .test_ca_death import household as dying_household
from .test_ca_death import ran
from .test_ca_payroll import returned
from .test_stub_country_mechanisms import _FullPacks, _model, _person, _run


def couple(titled: str, *mine, value: float = 10000, cost: float = 4000, **fields):
    """Pat and Robin, with a joint fund titled to ``titled`` (and ``mine``, Pat's other accounts)."""
    joint = fund("joint", value, cost, joint=True, **fields)
    small = fund("small", 100, 100)
    return household(*mine, *([joint] if titled == "pat" else []), spouse=(joint if titled == "robin" else small,))


class TestInCanada(unittest.TestCase):
    def test_each_spouse_has_half_of_the_gain_whoever_holds_the_title(self):
        for titled in ("pat", "robin"):
            with self.subTest(titled=titled):
                model = couple(titled)
                model.step()
                sell(model, "joint", 5000)  # half of the cost of 4,000 is used: a gain of 3,000
                for who in ("pat", "robin"):
                    self.assertAlmostEqual(gain(model, who), 1500, places=6)
                self.assertAlmostEqual(pools(model, titled).cost(model.household.items["joint"]), 2000, places=6)
                result = model.run()
                for who in ("pat", "robin"):
                    lines = returned(result, model, who, 2026).detail.lines
                    self.assertAlmostEqual(lines["T1:12700"], 750, places=6)

    def test_an_account_of_one_spouse_is_theirs(self):
        model = household(fund("mine", 10000, 4000), spouse=(fund("theirs", 100, 100),))
        model.step()
        sell(model, "mine", 5000)
        self.assertAlmostEqual(gain(model), 3000, places=6)
        self.assertAlmostEqual(gain(model, "robin"), 0, places=6)

    def test_a_loss_denied_by_a_later_purchase_is_split(self):
        """s.54, "superficial loss", and s.53(1)(f): the denied loss joins the cost of what was bought."""
        for titled in ("pat", "robin"):
            with self.subTest(titled=titled):
                model = couple(titled, cost=15000)
                model.step()
                sell(model, "joint", 4000)  # cost 6,000: a loss of 2,000
                self.assertAlmostEqual(gain(model), -1000, places=6)
                self.assertAlmostEqual(gain(model, "robin"), -1000, places=6)
                model.step()
                buy(model, "joint", 1000)  # a quarter bought back: 500 is denied, 250 for each
                self.assertAlmostEqual(gain(model), -750, places=6)
                self.assertAlmostEqual(gain(model, "robin"), -750, places=6)
                self.assertAlmostEqual(pools(model, titled).cost(model.household.items["joint"]), 10500, places=6)

    def test_a_loss_denied_by_an_earlier_purchase_is_split(self):
        model = couple("pat", cost=15000)
        model.step()
        buy(model, "joint", 1000)
        model.step()
        sell(model, "joint", 5500)  # half of 16,000: a loss of 2,500, of which 1,000 / 5,500 is denied
        for who in ("pat", "robin"):
            self.assertAlmostEqual(gain(model, who), -1250 * (1 - 1000 / 5500), places=6)
        self.assertAlmostEqual(pools(model).cost(model.household.items["joint"]), 8000 + 2500 * 1000 / 5500, places=6)

    def test_a_loss_on_a_joint_account_denied_by_a_purchase_in_a_sole_one(self):
        """The joint account and Pat's own hold one security: one pool, and the loss is still the couple's, half each."""
        model = couple("pat", fund("mine", 10000, 15000, security="XYZ"), cost=15000, security="XYZ")
        model.step()
        sell(model, "joint", 4000)  # cost 30,000 x 4,000 / 20,000 = 6,000: a loss of 2,000
        buy(model, "mine", 4000)
        self.assertAlmostEqual(gain(model), 0, places=6)
        self.assertAlmostEqual(gain(model, "robin"), 0, places=6)
        # The pool of 24,000 left has the 4,000 paid and the 2,000 denied; 14,000 of its 20,000 is in this account.
        self.assertAlmostEqual(pools(model).cost(model.household.items["mine"]), 21000, places=6)

    def test_a_joint_account_passes_whole_to_the_survivor_at_its_cost(self):
        spec = dying_household(fund("joint", 50000, 30000, joint=True), married=True)
        model, pat, _ = ran(spec)
        self.assertEqual(pat.profile("CA").returns[2026].detail.lines["T1:15000"], 0)
        self.assertAlmostEqual(pools(model, "robin").cost(model.household.items["joint"]), 30000, places=6)
        self.assertAlmostEqual(gain(model, "robin"), 0, places=6)


class TestInTheStubs(_FullPacks):
    """Lou and Kim share an account of two lots, 10,000 bought for 2,000 and 10,000 bought for 8,000, and sell 5,000."""

    def _sold(self, country: str, **changes):
        model = _model()
        family = Family(model)
        lou, kim = _person(family, "Lou", 50, country=country), _person(family, "Kim", 50, country=country)
        lou.get_married(kim)
        for one in (lou, kim):
            BankAccount(one, company="Bank", balance=10_000, interest_pct=0.0)
        account = BrokerageAccount(
            lou,
            company="Broker",
            joint_owner=kim,
            lots=[Lot(10_000, 2_000, "2020-01"), Lot(10_000, 8_000, "2025-01")],
            growth_pct=0.0,
            dividend_yield_pct=0.0,
        )
        model.step()
        return model, lou, kim, account

    def test_zys_pool_gain_is_split(self):
        """The pool's cost of 5,000 is 2,500: a gain of 2,500, 1,250 each."""
        model, lou, kim, _ = self._sold("ZY")
        lou.withdraw_from_brokerage_accounts(5_000)
        _run(model)
        for one in (lou, kim):
            self.assertAlmostEqual(self.result(self.zy, 2030, one).detail.pool_gains, 1_250.0, places=6)

    def test_zzs_adjustment_is_split(self):
        """With its basis of both lots reset to their value, ZZ has no gain: the engine's 4,000 (2,000 on each return) less
        4,000 (2,000 on each)."""
        model, lou, kim, account = self._sold("ZZ")
        self.zz.basis(model).reset(account, (2030, 1))
        lou.withdraw_from_brokerage_accounts(5_000)
        _run(model)
        for one in (lou, kim):
            detail = self.result(self.zz, 2030, one).detail
            self.assertAlmostEqual(detail.gain_adjustment, -2_000.0, places=6)
            self.assertAlmostEqual(detail.resident_income, 0.0, places=6)


if __name__ == "__main__":
    unittest.main()
