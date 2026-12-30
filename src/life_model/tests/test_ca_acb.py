# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The adjusted cost base of a Canadian resident's holdings (``ACBPools``): average cost and the superficial-loss rule.

Every expected amount is worked by hand in the test's comment.
"""

import unittest

import yaml

from ..api import build
from .test_ca_payroll import employee, returned

BANK = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 100000, "interest_pct": 0}


def fund(key: str, value: float, cost: float, **fields) -> dict:
    lots = [{"value": value, "cost_basis": cost, "acquired_year": 2020, "acquired_month": 1}]
    return {"kind": "brokerage", "id": key, "company": "Example Brokerage", "lots": lots, "growth_pct": 0, **fields}


def household(*accounts, spouse: tuple = ()):
    """Pat, retired, holding ``accounts`` (and Robin, married to Pat, holding ``spouse``'s), built at January 2026."""
    spec = employee(jobs=[], accounts=[BANK, *accounts])
    spec["meta"]["accepted_warnings"].append("fixed_growth")
    if spouse:
        (pat,) = spec["people"]
        bank = {**BANK, "id": "savings"}
        spec["people"].append({**pat, "id": "robin", "name": "Robin", "accounts": [bank, *spouse]})
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    return build(yaml.safe_dump(spec), seed=1, checks="strict")


def buy(model, key: str, amount: float) -> None:
    account = model.household.items[key]
    bank = account.person.bank_accounts[0]
    bank.balance -= amount
    account.deposit(amount)
    model.ledger.post_transfer(amount, bank, account, "contribution", cause="a purchase", agent=account.person)


def sell(model, key: str, amount: float) -> None:
    account = model.household.items[key]
    sold = account.withdraw(amount)
    account.person.receive_cash(sold, kind="withdrawal", from_account=account, cause="a sale")


def pools(model, person: str = "pat"):
    return model.household.people[person].profile("CA").acb_pools


def gain(model, person: str = "pat", year: int = 2026) -> float:
    return pools(model, person).gains_in(model.household.people[person], year)


class TestAverageCost(unittest.TestCase):
    def test_a_sale_uses_the_average_cost_of_the_lots(self):
        account = fund("fund", 5000, 1000)
        account["lots"].append({"value": 5000, "cost_basis": 5000, "acquired_year": 2025, "acquired_month": 1})
        model = household(account)
        model.step()
        sell(model, "fund", 2500)
        # A quarter of the 6,000 cost, whichever lot is sold: 2,500 - 1,500.
        self.assertAlmostEqual(gain(model), 1000, places=6)
        self.assertAlmostEqual(pools(model).cost(model.household.items["fund"]), 4500, places=6)
        # The return has half of it, not of the engine's 2,000.
        result = model.run()
        self.assertAlmostEqual(returned(result, model, "pat", 2026).detail.lines["T1:12700"], 500, places=6)

    def test_two_accounts_of_one_security_share_a_pool(self):
        model = household(fund("a", 10000, 4000, security="XYZ"), fund("b", 10000, 8000, security="XYZ"))
        model.step()
        sell(model, "b", 5000)
        # A quarter of 12,000: 5,000 - 3,000.
        self.assertAlmostEqual(gain(model), 2000, places=6)


class TestSuperficialLosses(unittest.TestCase):
    def test_a_repurchase_in_the_next_month_denies_its_part(self):
        model = household(fund("fund", 10000, 15000))
        model.step()
        sell(model, "fund", 4000)  # cost 6,000: a loss of 2,000
        self.assertAlmostEqual(gain(model), -2000, places=6)
        model.step()
        buy(model, "fund", 1000)
        # A quarter of what was sold is bought back: 500 is denied and joins the cost of 9,000 + 1,000.
        self.assertAlmostEqual(gain(model), -1500, places=6)
        self.assertAlmostEqual(pools(model).cost(model.household.items["fund"]), 10500, places=6)

    def test_a_purchase_the_month_before_denies_its_part(self):
        model = household(fund("fund", 10000, 15000))
        model.step()
        buy(model, "fund", 1000)
        model.step()
        sell(model, "fund", 5500)  # half of 16,000: a loss of 2,500, of which 1,000 / 5,500 is denied
        self.assertAlmostEqual(gain(model), -2500 * (1 - 1000 / 5500), places=6)
        self.assertAlmostEqual(pools(model).cost(model.household.items["fund"]), 8000 + 2500 * 1000 / 5500, places=6)

    def test_a_purchase_no_longer_held_denies_nothing(self):
        model = household(fund("fund", 10000, 15000))
        model.step()
        buy(model, "fund", 1000)
        sell(model, "fund", 11000)
        self.assertAlmostEqual(gain(model), -5000, places=6)

    def test_a_purchase_two_months_later_denies_nothing(self):
        model = household(fund("fund", 10000, 15000))
        model.step()
        sell(model, "fund", 4000)
        model.step()
        model.step()
        buy(model, "fund", 1000)
        self.assertAlmostEqual(gain(model), -2000, places=6)

    def test_a_purchase_counts_against_one_loss_only(self):
        model = household(fund("fund", 10000, 15000))
        model.step()
        buy(model, "fund", 1000)
        sell(model, "fund", 1100)  # cost 1,600: a loss of 500, with 1,000 / 1,100 denied
        first = gain(model)
        self.assertAlmostEqual(first, -500 / 11, places=6)
        cost = pools(model).cost(model.household.items["fund"])
        sell(model, "fund", 990)  # a tenth of the 9,900 left: the purchase is used up
        self.assertAlmostEqual(gain(model) - first, 990 - cost / 10, places=6)

    def test_a_spouses_purchase_of_the_same_security_counts(self):
        model = household(
            fund("mine", 10000, 15000, security="XYZ"), spouse=(fund("theirs", 1000, 900, security="XYZ"),)
        )
        model.step()
        sell(model, "mine", 4000)
        buy(model, "theirs", 4000)
        # The whole loss is denied, and the spouse's cost is 900 + 4,000 + 2,000.
        self.assertAlmostEqual(gain(model), 0, places=6)
        self.assertAlmostEqual(pools(model, "robin").cost(model.household.items["theirs"]), 6900, places=6)
