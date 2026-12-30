# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Drawing a waterfall class: each person's accounts of a class are drawn by their kinds' ranks, whatever country the
kinds come from, and members are ordered by the penalty rule of their residence country."""

import dataclasses
import unittest
from pathlib import Path

from ..account.bank import BankAccount
from ..account.classes import (
    DEFAULT_DRAW_RANK,
    class_accounts,
    class_balance,
    class_draws,
    draw_penalty,
    draw_rank,
    withdraw_from_class,
)
from ..account.registered import RegisteredAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.accounts import US_401K, US_HSA, US_ROTH_IRA, US_TRADITIONAL_IRA
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZZ_RIF, ZZ_RSP

TEST_CONFIG = str(Path(__file__).parent / "fixtures" / "test_config.yaml")


def _us_person(age: float = 50) -> Person:
    model = LifeModel(start_year=2026, end_year=2026, config=FinancialConfig(config_file=TEST_CONFIG))
    person = Person(Family(model), "Pat", age, 65, Spending(model, base_annual=0))
    BankAccount(person, company="Bank", balance=0.0, interest_pct=0.0)
    return person


class TestTheUSKindsRanks(unittest.TestCase):
    def test_the_ranks_give_the_order_the_waterfall_always_drew(self):
        self.assertEqual(
            [draw_rank(kind) for kind in (US_401K, US_TRADITIONAL_IRA, US_HSA, US_ROTH_IRA)], [10, 20, 30, 40]
        )
        person = _us_person()
        hsa = HealthSavingsAccount(person, balance=400, growth_pct=0)
        ira = TraditionalIRA(person, balance=300, growth_pct=0)
        k401 = Job401kAccount(owner=person, pretax_balance=100, after_tax_balance=200, roth_balance=50, growth_pct=0)
        roth = RothIRA(person, balance=70, growth_pct=0)
        self.assertEqual(
            [step.rank for step in class_draws(person, "tax_deferred")], [(10, 0), (10, 1), (20, 0), (30, 0)]
        )
        self.assertEqual(class_accounts(person, "tax_deferred"), [k401, ira, hsa])
        self.assertEqual(class_accounts(person, "tax_free"), [k401, roth])
        self.assertAlmostEqual(class_balance(person, "tax_deferred"), 1_000.0)
        self.assertAlmostEqual(class_balance(person, "tax_free"), 120.0)
        # 450 takes the pre-tax bucket, the after-tax bucket and 150 of the IRA; the HSA is untouched.
        self.assertAlmostEqual(withdraw_from_class(person, "tax_deferred", 450), 450.0)
        self.assertEqual((k401.pretax_balance, k401.after_tax_balance), (0.0, 0.0))
        self.assertAlmostEqual(ira.balance, 150.0)
        self.assertAlmostEqual(hsa.balance, 400.0)

    def test_the_roth_401k_bucket_comes_before_the_qualified_roth_ira(self):
        person = _us_person(age=62)
        k401 = Job401kAccount(owner=person, roth_balance=100, growth_pct=0)
        roth = RothIRA(person, balance=100, growth_pct=0)
        self.assertEqual([step.rank for step in class_draws(person, "tax_free_earnings")], [(10, 0), (40, 0)])
        self.assertAlmostEqual(withdraw_from_class(person, "tax_free_earnings", 150), 150.0)
        self.assertAlmostEqual(k401.roth_balance, 0.0)
        self.assertAlmostEqual(roth.balance, 50.0)

    def test_a_roth_ira_is_drawn_only_in_the_class_its_treatment_gives_it(self):
        young = _us_person(age=50)
        roth = RothIRA(young, balance=100, growth_pct=0)
        roth.contribution_basis = 40.0
        # Before 59.5 the basis is drawn as tax-free basis, and the earnings are never drawn tax-free.
        self.assertAlmostEqual(withdraw_from_class(young, "tax_free_basis", 100), 40.0)
        self.assertAlmostEqual(withdraw_from_class(young, "tax_free_earnings", 100), 0.0)
        self.assertAlmostEqual(roth.balance, 60.0)
        # From 59.5 the whole account is tax-free earnings and has no basis class.
        older = _us_person(age=62)
        qualified = RothIRA(older, balance=100, growth_pct=0)
        qualified.contribution_basis = 40.0
        self.assertAlmostEqual(withdraw_from_class(older, "tax_free_basis", 100), 0.0)
        self.assertAlmostEqual(withdraw_from_class(older, "tax_free_earnings", 100), 100.0)

    def test_a_us_resident_is_ordered_by_the_401k_penalty(self):
        self.assertGreater(draw_penalty(_us_person(age=50)), 0.0)
        self.assertEqual(draw_penalty(_us_person(age=60)), 0.0)


class TestAnotherCountrysKindsTakeTheirRank(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2030, end_year=2030, seed=1, config=stub_fx_config())
        self.person = Person(Family(model), "Zoe", 50, 65, Spending(model, base_annual=0), country="ZZ")
        BankAccount(self.person, company="ZZ Bank", balance=0.0, interest_pct=0.0)

    def test_unranked_kinds_are_one_step_after_the_ranked_ones_in_construction_order(self):
        rsp = RegisteredAccount(self.person, ZZ_RSP, balance=100, opening_room=0.0, growth_pct=0.0)
        rif = RegisteredAccount(self.person, ZZ_RIF, balance=100, opening_room=0.0, growth_pct=0.0)
        self.assertEqual([step.rank for step in class_draws(self.person, "tax_deferred")], [(DEFAULT_DRAW_RANK, 0)])
        self.assertAlmostEqual(withdraw_from_class(self.person, "tax_deferred", 150), 150.0)
        self.assertEqual((rsp.balance, rif.balance), (0.0, 50.0))

    def test_a_kind_that_ranks_itself_is_drawn_first(self):
        rsp = RegisteredAccount(self.person, ZZ_RSP, balance=100, opening_room=0.0, growth_pct=0.0)
        ranked = dataclasses.replace(ZZ_RIF, draw_rank=5)
        rif = RegisteredAccount(self.person, ranked, balance=100, opening_room=0.0, growth_pct=0.0)
        self.assertEqual(
            [step.rank for step in class_draws(self.person, "tax_deferred")], [(5, 0), (DEFAULT_DRAW_RANK, 0)]
        )
        self.assertAlmostEqual(withdraw_from_class(self.person, "tax_deferred", 150), 150.0)
        self.assertEqual((rif.balance, rsp.balance), (0.0, 50.0))

    def test_a_resident_is_ordered_by_their_countrys_penalty_rule(self):
        self.person.age = 59.8  # past the U.S. 59.5, before ZZ's 60
        self.assertEqual(draw_penalty(self.person), 10.0)


if __name__ == "__main__":
    unittest.main()
