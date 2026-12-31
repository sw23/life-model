# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A tax basis above the balance, as a statement shows it after the market fell: the account opens with it, what comes out is
free of tax up to it, and what is left of it covers later growth. A loss is never deducted: it was a miscellaneous itemized
deduction (IRC §67), which has not been allowed since 2018 (§67(g)).

* A Roth IRA: contributions come out before conversions and earnings (IRC §408A(d)(4)(B); Pub. 590-B, "Ordering Rules for
  Distributions").
* A traditional IRA: the tax-free share is the basis over the value, at most 1 (Form 8606, line 10); what the distributions did
  not recover stays on line 14.
* A 529: a distribution with no earnings is all basis (Form 1099-Q: with a loss box 2 is zero, and box 3, the basis, is box 1
  less box 2); the loss is there once the whole account is distributed (Pub. 970, "Losses on QTP Investments").
* The Roth and after-tax money of a 401(k): each distribution lowers the investment in the contract by what was left out of
  income (IRC §72(e)(6)).
* An HSA: its basis taxes nothing (IRC §223(f)).
"""

import unittest
import warnings

from ..account.basis import ProRata
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.plan529 import Plan529
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_household, dumps, loads, spec_from_model, validate_spec
from ..tax.income import IncomeType
from .spec_helpers import fixture_config, minimal, spec_of

#: An account of each kind worth 9,000, with 10,000 put in.
AFTER_A_LOSS = {
    "Roth contributions": {"kind": "roth_ira", "balance": 9000, "contribution_basis": 10000},
    "Roth conversions": {"kind": "roth_ira", "balance": 9000, "conversion_basis": 10000},
    "both": {"kind": "roth_ira", "balance": 9000, "contribution_basis": 6000, "conversion_basis": 4000},
    "Form 8606": {"kind": "traditional_ira", "balance": 9000, "nondeductible_basis": 10000},
    "an empty IRA": {"kind": "traditional_ira", "balance": 0, "nondeductible_basis": 1000},
    "529": {"kind": "529", "balance": 9000, "basis": 10000},
    "HSA": {"kind": "hsa", "balance": 9000, "basis": 10000},
    "Roth 401(k)": {"kind": "401k", "roth_balance": 9000, "roth_basis": 10000},
    "after-tax 401(k)": {"kind": "401k", "after_tax_balance": 9000, "after_tax_basis": 10000},
}


class TestWithdrawals(unittest.TestCase):
    """Alex, 40: before 59.5 every dollar of earnings is taxed and penalized."""

    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2030, config=fixture_config())
        self.family = Family(self.model)
        self.alex = Person(self.family, "Alex", 40, 65, Spending(self.model, base_annual=0))

    def _taxed(self, person=None) -> float:
        income = (person or self.alex).income
        kinds = (IncomeType.PRETAX_DISTRIBUTION, IncomeType.ORDINARY)
        return sum(entry.amount for entry in income.entries if entry.income_type in kinds)

    def test_a_roth_ira(self):
        """9,000 with 10,000 put in: 4,000 comes out free; the 5,000 left doubles, and 6,000 of the 10,000 is still the
        owner's own money."""
        roth = RothIRA(self.alex, balance=9000, contribution_basis=10000)
        self.assertEqual((roth.earnings, roth.tax_free_withdrawable()), (0.0, 9000))
        self.assertEqual(roth.withdraw(4000), 4000)
        self.assertEqual((roth.contribution_basis, self._taxed()), (6000, 0))
        roth.balance *= 2
        self.assertEqual((roth.earnings, roth.tax_free_withdrawable()), (4000, 6000))
        roth.withdraw(10000)
        self.assertAlmostEqual(self._taxed(), 4000)

    def test_a_roth_ira_with_conversions(self):
        roth = RothIRA(self.alex, balance=9000, contribution_basis=6000, conversion_basis=4000)
        self.assertEqual(roth.withdraw(9000), 9000)
        self.assertEqual((roth.contribution_basis, roth.conversion_basis, self._taxed()), (0, 1000, 0))

    def test_unstated_contributions_beside_conversions_above_the_balance(self):
        roth = RothIRA(self.alex, balance=9000, conversion_basis=10000)
        self.assertEqual((roth.contribution_basis, roth.conversion_basis), (0, 10000))

    def test_a_traditional_ira(self):
        """Line 10 is 1.000, so nothing is taxed. The basis goes over all of the owner's IRAs: with one that has grown, 10,000
        of 30,000 is basis."""
        ira = TraditionalIRA(self.alex, balance=9000, nondeductible_basis=10000)
        self.assertEqual(ira.distribute(3000), 3000)
        self.assertEqual((ira.nondeductible_basis, self._taxed()), (7000, 0))
        other = TraditionalIRA(self.alex, balance=8000)
        self.assertAlmostEqual(other.distribute(7000), 7000)  # 7,000 of 14,000 is basis
        self.assertAlmostEqual(self._taxed(), 3500)

    def test_a_conversion(self):
        ira = TraditionalIRA(self.alex, balance=9000, nondeductible_basis=10000)
        roth = RothIRA(self.alex, balance=0)
        self.assertEqual(convert_to_roth(self.alex, 9000), 9000)
        self.assertEqual((self._taxed(), ira.nondeductible_basis, roth.balance), (0, 1000, 9000))

    def test_a_529(self):
        """8,000 with 10,000 put in: 4,000 of basis comes out with the first 4,000, and 6,000 is left. (A share of 4,000 / 8,000
        of the basis would leave 5,000, and tax 3,000 of the last withdrawal.)"""
        plan = Plan529(self.alex, balance=8000, basis=10000)
        plan.withdraw_qualified(4000)
        self.assertEqual(plan.total_contributions, 6000)
        plan.balance *= 2
        plan.withdraw_non_qualified(8000)
        self.assertAlmostEqual(self._taxed(), 2000)
        self.assertEqual(plan.total_contributions, 0)

    def test_the_two_after_tax_kinds_of_a_401k(self):
        for field, draw in (("roth", "distribute_roth"), ("after_tax", "distribute_after_tax")):
            with self.subTest(field):
                self.setUp()
                plan = Job401kAccount(owner=self.alex, **{f"{field}_balance": 8000, f"{field}_basis": 10000})
                self.assertEqual(getattr(plan, draw)(4000), 4000)
                self.assertEqual((getattr(plan, f"{field}_basis"), self._taxed()), (6000, 0))
                getattr(plan, field).balance *= 2
                getattr(plan, draw)(8000)
                self.assertAlmostEqual(self._taxed(), 2000)

    def test_the_whole_account_ends_the_basis(self):
        basis = ProRata(10000.0)
        self.assertEqual((basis.withdraw(8000, 8000), basis.amount), (0.0, 0.0))

    def test_an_heir_has_the_basis_too(self):
        """An IRA of 9,000 with 10,000 of basis, and an emptied one with 2,000 of it, beside 11,000 that was deducted: the heir's
        20,000 have 12,000 of basis (Pub. 590-B, "IRA with basis"), whether each account names the heir or none does."""
        for named in (True, False):
            with self.subTest(named=named):
                self.setUp()
                robin = Person(self.family, "Robin", 30, 65, Spending(self.model, base_annual=0))
                TraditionalIRA(self.alex, balance=0, nondeductible_basis=2000)
                TraditionalIRA(self.alex, balance=11000)
                TraditionalIRA(self.alex, balance=9000, nondeductible_basis=10000)
                for account in self.alex.all_tax_advantaged_accounts if named else ():
                    account.beneficiary = robin
                self.alex.die()
                inherited = self.model.registries.inherited_pretax_accounts.get_items(robin)
                self.assertEqual(sum(account.balance for account in inherited), 20000)
                self.assertEqual(sum(account.basis for account in inherited), 12000)
                inherited[0].distribute(5000)
                self.assertAlmostEqual(self._taxed(robin), 2000)

    def test_a_spouse_has_it_as_their_own(self):
        robin = Person(self.family, "Robin", 38, 65, Spending(self.model, base_annual=0))
        self.alex.get_married(robin)
        TraditionalIRA(self.alex, balance=9000, nondeductible_basis=10000)
        TraditionalIRA(self.alex, balance=0, nondeductible_basis=2000)
        RothIRA(self.alex, balance=9000, contribution_basis=10000)
        self.alex.die()
        self.assertEqual(sum(ira.nondeductible_basis for ira in robin.traditional_iras), 12000)
        self.assertEqual([roth.contribution_basis for roth in robin.roth_iras], [10000])


class TestTheSpec(unittest.TestCase):
    def _household(self, account: dict, **meta) -> dict:
        data = minimal(accounts=[{"kind": "bank", "balance": 50000, "interest_pct": 0}, account])
        data["meta"] |= {"end_year": 2028, **meta}
        return data

    def _errors(self, data) -> list:
        return [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]

    def _built(self, data):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return build_household(spec_of(data), config=fixture_config(), seed=1)

    def test_a_statement_after_a_loss_loads_runs_and_saves(self):
        for name, account in AFTER_A_LOSS.items():
            account = {"id": "account", "growth_pct": 0, **account}
            opened = self._household({"kind": "brokerage", "balance": 0})
            opened["events"] = [{"action": "add_account", "person": "alex", "at": "2027-02", "account": account}]
            for data in (self._household(account), opened):
                with self.subTest(name, opened=data is opened):
                    self.assertEqual(self._errors(data), [])
                    built = self._built(data)
                    if data is not opened:
                        written = loads(dumps(spec_from_model(built.model))).people[0].accounts[1]
                        for field in (key for key in account if key.endswith("basis")):
                            self.assertEqual(getattr(written, field), account[field])
                    built.model.checks = "strict"
                    built.model.run()
                    self.assertEqual(check_model(built.model), [])

    def test_a_registered_account(self):
        account = {"kind": "tfsa", "country": "CA", "id": "tfsa", "balance": 9000, "basis": 10000, "growth_pct": 0}
        data = self._household(account, default_country="CA", end_year=2027)
        data["people"][0]["residency"] = [{"country": "CA", "province": "ON"}]
        self.assertEqual([f for f in validate_spec(data) if f.level == "error"], [])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tfsa = build_household(spec_of(data), seed=1).items["tfsa"]
        self.assertEqual((tfsa.contribution_basis, tfsa.earnings), (10000, 0))

    def test_a_household_saved_after_a_fall_loads_again(self):
        accounts = [
            {"kind": "bank", "balance": 50000, "interest_pct": 0},
            {"kind": "roth_ira", "id": "roth", "balance": 9000, "contribution_basis": 8000},
            {"kind": "529", "id": "college", "balance": 9000, "basis": 8000},
            {"kind": "hsa", "id": "hsa", "balance": 9000, "basis": 8000},
            {"kind": "traditional_ira", "id": "ira", "balance": 9000, "nondeductible_basis": 8000},
        ]
        data = minimal(accounts=accounts)
        data["economy"] = {"mode": "path", "paths": {"equity_return_pct": {2026: -40, 2027: 10}}}
        built = self._built(data)
        for _ in range(12):
            built.model.step()
        saved = spec_of(
            loads(dumps(spec_from_model(built.model))).model_dump(mode="json", by_alias=True, exclude_none=True)
        )
        self.assertEqual(self._errors(saved), [])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            again = build_household(saved, config=fixture_config(), seed=1)
        for name, field in (
            ("roth", "contribution_basis"),
            ("college", "total_contributions"),
            ("hsa", "contribution_basis"),
            ("ira", "nondeductible_basis"),
        ):
            with self.subTest(name):
                self.assertLess(again.items[name].balance, 6000)
                self.assertAlmostEqual(getattr(again.items[name], field), 8000)

    def test_a_negative_basis_is_refused(self):
        self.assertTrue(self._errors(self._household({"kind": "roth_ira", "balance": 9000, "contribution_basis": -1})))


if __name__ == "__main__":
    unittest.main()
