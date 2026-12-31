# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Retirement money left to someone other than the spouse (IRC §401(a)(9)(H), §408(d), §408A(d), §72(t)(2)(A)(ii)).

Worked figures, by hand:

* 500,000 inherited with 200,000 of the owner's after-tax money: 300,000 of it is income (IRS Pub. 590-B, "IRA with
  basis"), 60% of every payment while nothing grows.
* A fund that earns 2% a year and pays an even slice over ten years pays ten rising amounts whose first is a tenth of
  500,000 x 1.02^2 = 52,020 when the owner dies in January of the second year: 52,020 x (1.02^10 - 1) / 0.02 = 569,604. At 3%:
  53,045 x (1.03^10 - 1) / 0.03 = 608,102.
* A Roth IRA of 100,000 left in 2026 has to be empty by the end of 2036. At 5% a year nothing is due before.
"""

import unittest

from ..account.bank import BankAccount
from ..account.classes import class_balance, class_draws, draw_turns, withdraw_from_class
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.inherited import InheritedPretaxAccount, InheritedRothAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.person_rules import (
    distribute_inherited_pretax,
    inherited_taxable_capacity,
    withdraw_from_roth_iras,
    withdraw_from_traditional_iras,
)
from ..countries.us.policies import convert_to_roth
from ..countries.us.reconcile.reconciliation import reconcile
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.household import retirement_distributions
from ..ledger import FlowKind
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from ..spec import HouseholdSpec, build_model, dumps, loads, spec_from_model, validate_spec
from ..tax.income import IncomeType


def _model(start=2026, end=2037, *, mode=None, equity=0.0) -> LifeModel:
    config = FinancialConfig()
    config.model.economy.equity_return = equity
    if mode is not None:
        config.model.estate.inherited_pretax_mode = mode
    return LifeModel(start_year=start, end_year=end, config=config, checks="strict")


def _person(family, name, age, *, spending=0, cash=0, dies=None) -> Person:
    model = family.model
    death = {} if dies is None else {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": dies}
    person = Person(family, name, age, 45, Spending(model, spending), **death)
    BankAccount(person, company="Bank", balance=cash, interest_pct=0)
    return person


def _estate(*, spending=0, cash=0, heir_age=40, **options):
    """A model with an heir, Kim, and an owner, Pat, of 70 who dies in the first month, before any required minimum."""
    model = _model(**options)
    family = Family(model)
    kim = _person(family, "Kim", heir_age, spending=spending, cash=cash)
    return model, kim, _person(family, "Pat", 70, dies=70)


def _frame(model):
    return model.run().model_frame.set_index("Year")


def _taxed(model) -> dict[int, float]:
    """Each year's taxable distributions."""
    returns = model.run().tax_returns_frame()
    return returns.groupby("year")["ira_distributions_taxable"].sum().to_dict()


def _paid(model, person) -> float:
    return sum(
        e.amount for e in model.ledger.entries if e.kind == FlowKind.WITHDRAWAL and e.agent_id == person.unique_id
    )


def _held(model, person):
    registries = model.registries
    return (
        registries.inherited_pretax_accounts.get_items(person),
        registries.inherited_roth_accounts.get_items(person),
    )


class TestBillsDrawOnInheritedMoney(unittest.TestCase):
    def _run(self, make, *, age=62, spending=80_000):
        model = _model(end=2030)
        person = _person(Family(model), "Kim", age, spending=spending)
        make(person)
        return model, _frame(model)

    def test_as_on_the_persons_own_ira_past_59_and_a_half(self):
        _, inherited = self._run(lambda p: InheritedPretaxAccount(p, 500_000, "Pat"))
        _, own = self._run(lambda p: TraditionalIRA(p, balance=500_000, growth_pct=0))
        self.assertEqual(inherited["Debt"].tolist(), [0.0] * 5)
        for year in range(2026, 2031):
            self.assertAlmostEqual(
                inherited["Inherited IRA Balance"][year], own["Traditional IRA Balance"][year], delta=1.0
            )
            self.assertAlmostEqual(inherited["Federal Taxes"][year], own["Federal Taxes"][year], delta=1.0)

    def test_without_the_additional_tax_at_any_age(self):
        _, frame = self._run(lambda p: InheritedPretaxAccount(p, 500_000, "Pat"), age=40)
        self.assertEqual((frame["Penalties"].sum(), frame["Debt"].max()), (0.0, 0.0))
        self.assertGreater(frame["Federal Taxes"][2026], 0)

    def test_taking_more_lowers_the_later_slices(self):
        model = _model(end=2029)
        kim = _person(Family(model), "Kim", 40)
        account = InheritedPretaxAccount(kim, 100_000, "Pat")
        model.step_year()  # a tenth: 10,000
        self.assertAlmostEqual(InheritedPretaxAccount.withdraw_for(kim, 45_000), 45_000)
        model.step_year()  # a ninth of the 45,000 that are left
        slices = [e.amount for e in model.ledger.entries if e.cause == "inherited IRA 10-year distribution"]
        self.assertEqual([round(amount, 6) for amount in slices], [10_000, 5_000])
        self.assertAlmostEqual(account.balance, 40_000)

    def test_a_spent_account_ends(self):
        model = _model(end=2029)
        kim = _person(Family(model), "Kim", 40)
        account = InheritedPretaxAccount(kim, 100_000, "Pat")
        roth = InheritedRothAccount(kim, 5_000, "Pat")
        model.step_year()
        InheritedPretaxAccount.withdraw_for(kim, 90_000)
        InheritedRothAccount.withdraw_for(kim, 5_000)
        model.step_year()
        self.assertEqual(_held(model, kim), ([], []))
        self.assertFalse(account in model.agents or roth in model.agents)
        self.assertEqual(model.registries.accounts_by_kind.get_items(account.kind), [])

    def test_before_the_households_own_accounts(self):
        # Ann's own IRA comes first in name order; the money Zoe inherited is drawn before it all the same.
        model = _model(end=2027)
        family = Family(model)
        ann = _person(family, "Ann", 62, spending=60_000)
        zoe = _person(family, "Zoe", 62)
        ann.get_married(zoe)
        ira = TraditionalIRA(ann, balance=300_000, growth_pct=0)
        inherited = InheritedPretaxAccount(zoe, 300_000, "Pat")
        turns = draw_turns([ann, zoe], "tax_deferred")
        self.assertEqual([(m.name, [step.first for step in steps]) for m, steps in turns if steps],
                         [("Zoe", [True]), ("Ann", [False])])  # fmt: skip
        unit = USFilingUnit([ann, zoe], FilingStatus.MARRIED_FILING_JOINTLY)
        sized = unit._prospective_withdrawal_allocation(310_000.0)
        self.assertEqual({k: round(v) for k, v in sized.items() if v}, {zoe.unique_id: 300_000, ann.unique_id: 10_000})
        self.assertEqual(sum(unit.prospective_inherited_allocation(310_000.0).values()), 300_000)
        frame = _frame(model)
        self.assertEqual(ira.balance, 300_000)
        self.assertLess(inherited.balance, 200_000)
        self.assertEqual(frame["Debt"].max(), 0.0)

    def test_a_prospective_draw_on_it_is_no_early_distribution(self):
        # Pennsylvania taxes an early withdrawal, 3.07% of 30,000, but not a payment at the owner's death (Form 1099-R
        # code 4; PA-40 instructions, "Individual Retirement Accounts").
        def due(make):
            model = LifeModel(start_year=2025, end_year=2025)
            person = Person(Family(model), "Kim", 50, 45, Spending(model, 0), birth="1975-01", state="PA")
            BankAccount(person, company="Bank", balance=0, interest_pct=0)
            make(person)
            return person.get_income_taxes_due(30_000)

        inherited = due(lambda p: InheritedPretaxAccount(p, 100_000, "Pat"))
        own = due(lambda p: TraditionalIRA(p, balance=100_000))
        self.assertAlmostEqual(own.state, 921.00)
        self.assertAlmostEqual(inherited.state, 0.0)
        self.assertAlmostEqual(own.federal - inherited.federal, 3_000)  # the 10% additional tax

    def test_a_prospective_draw_on_it_keeps_the_savers_credit(self):
        # A distribution from the saver's own accounts lowers the contributions counted; an inherited one does not (§25B(d)(2)(A)).
        def credit(make):
            model = LifeModel(start_year=2025, end_year=2026)
            person = _person(Family(model), "Kim", 62)
            person.income.add_wages(ordinary_amount=22_000, fica_wages=22_000)
            roth = RothIRA(person, balance=0, growth_pct=0)
            roth.contribute(1_150)
            make(person)
            return person.get_income_taxes_due(1_000).credits_detail.get("savers_credit", 0.0)

        self.assertAlmostEqual(credit(lambda p: InheritedPretaxAccount(p, 50_000, "Pat")), 575)
        self.assertAlmostEqual(credit(lambda p: TraditionalIRA(p, balance=50_000, growth_pct=0)), 75)


class TestInheritedRoth(unittest.TestCase):
    def test_a_roth_ira_is_free_and_empty_by_the_end_of_the_tenth_year(self):
        model, kim, pat = _estate(equity=5)
        own = RothIRA(kim, balance=1_000, growth_pct=0)
        RothIRA(pat, balance=100_000, contribution_basis=20_000, growth_pct=5)
        frame = _frame(model)
        self.assertEqual(frame["Roth IRA Balance"].iloc[-1], 1_000)
        self.assertAlmostEqual(frame["Inherited IRA Balance"][2035], 100_000 * 1.05**10, delta=1.0)
        self.assertEqual(frame["Inherited IRA Balance"][2036], 0.0)
        # Nothing before December 2036, then all of it: eleven years of growth, with no tax.
        paid = [
            (e.year, e.month, e.amount)
            for e in model.ledger.entries
            if e.cause == "inherited Roth IRA final distribution"
        ]
        self.assertEqual([p[:2] for p in paid], [(2036, 12)])
        self.assertAlmostEqual(paid[0][2], 100_000 * 1.05**11, delta=1.0)
        self.assertAlmostEqual(kim.bank_account_balance, paid[0][2])
        self.assertEqual((frame["Taxes"].sum(), own.balance), (0.0, 1_000))
        (done,) = [e for e in model.event_log.for_year(2036) if e.kind == EventKind.INHERITANCE]
        self.assertAlmostEqual(done.amount, paid[0][2])

    def test_bills_draw_on_it_at_any_age_without_tax(self):
        for age in (40, 62):
            with self.subTest(age=age):
                model, _, pat = _estate(end=2030, spending=30_000, heir_age=age)
                RothIRA(pat, balance=500_000, contribution_basis=100_000, growth_pct=0)
                frame = _frame(model)
                self.assertEqual((frame["Debt"].max(), frame["Taxes"].sum()), (0.0, 0.0))
                self.assertAlmostEqual(frame["Inherited IRA Balance"][2030], 500_000 - 5 * 30_000, delta=1.0)

    def test_it_is_drawn_just_before_the_heirs_own_roth_ira(self):
        for age, cls in ((40, "tax_free_basis"), (62, "tax_free_earnings")):
            with self.subTest(age=age):
                model = _model()
                kim = _person(Family(model), "Kim", age)
                own = RothIRA(kim, balance=1_000, contribution_basis=1_000, growth_pct=0)
                inherited = InheritedRothAccount(kim, 1_000, "Pat")
                self.assertAlmostEqual(withdraw_from_class(kim, cls, 1_500), 1_500)
                self.assertEqual((inherited.balance, own.balance), (0.0, 500.0))
                self.assertAlmostEqual(class_balance(kim, "tax_free"), 500.0)
                sam = _person(kim.family, "Sam", age)
                InheritedRothAccount(sam, 1_000, "Pat")
                (other,) = {"tax_free_basis", "tax_free_earnings"} - {cls}
                self.assertEqual(withdraw_from_class(sam, other, 1_500), 0.0)
                self.assertEqual(class_draws(sam, "tax_free")[0].draw(100.0), 0.0)  # a class to read, not to draw

    def test_the_buckets_of_a_401k(self):
        # The Roth bucket goes to an inherited Roth account, the pre-tax and after-tax buckets to a pre-tax one, which
        # keeps the 60,000 of after-tax contributions as its basis.
        model, kim, pat = _estate(end=2036)
        plan = Job401kAccount(
            owner=pat, pretax_balance=100_000, roth_balance=200_000, after_tax_balance=100_000, after_tax_basis=60_000,
            growth_pct=0,
        )  # fmt: skip
        model.step_year()
        (pretax,), (roth,) = _held(model, kim)
        self.assertEqual((pretax.balance, pretax.basis, roth.balance), (200_000, 60_000, 200_000))
        self.assertEqual((plan.balance, plan.after_tax_basis, kim.debt), (0.0, 0.0, 0.0))
        self.assertAlmostEqual(sum(_taxed(model).values()), 140_000, delta=0.01)
        self.assertAlmostEqual(_paid(model, kim), 400_000, delta=0.01)

    def test_it_takes_no_contributions(self):
        model = _model()
        account = InheritedRothAccount(_person(Family(model), "Kim", 40), 1_000, "Pat")
        self.assertFalse(account.deposit(100))
        self.assertEqual((account.balance, account.years_remaining, account.last_year), (1_000, 10, 2035))
        self.assertIn("Inherited from: Pat", account._repr_html_())

    def test_in_a_lump_sum_estate_too(self):
        model, kim, pat = _estate(end=2027, mode="lump_sum")
        RothIRA(pat, balance=10_000, growth_pct=0)
        model.step_year()
        self.assertEqual([account.balance for account in _held(model, kim)[1]], [10_000])


class TestTheOwnersAfterTaxMoney(unittest.TestCase):
    def test_comes_back_pro_rata(self):
        model, kim, pat = _estate(end=2036)
        TraditionalIRA(pat, balance=500_000, nondeductible_basis=200_000, growth_pct=0)
        taxed = _taxed(model)
        self.assertEqual([round(taxed.get(year, 0.0)) for year in range(2026, 2037)], [0] + [30_000] * 10)
        self.assertAlmostEqual(_paid(model, kim), 500_000, delta=0.01)

    def test_apart_from_the_heirs_own_iras(self):
        model, kim, pat = _estate(end=2027)
        own = TraditionalIRA(kim, balance=100_000, nondeductible_basis=90_000, growth_pct=0)
        TraditionalIRA(pat, balance=500_000, nondeductible_basis=200_000, growth_pct=0)
        taxed = _taxed(model)
        self.assertAlmostEqual(taxed[2027], 30_000)
        self.assertEqual((own.balance, own.nondeductible_basis), (100_000, 90_000))

    def test_over_everything_inherited_from_one_person(self):
        # 100,000 with 50,000 after tax and 300,000 without: an eighth of every payment from either is free. Money from
        # someone else is a contract of its own.
        model = _model()
        kim = _person(Family(model), "Kim", 40)
        first = InheritedPretaxAccount(kim, 100_000, "Pat", basis=50_000)
        second = InheritedPretaxAccount(kim, 300_000, "Pat")
        other = InheritedPretaxAccount(kim, 50_000, "Sam")
        self.assertEqual([a.basis_ratio() for a in (first, second, other)], [0.125, 0.125, 0.0])
        self.assertAlmostEqual(inherited_taxable_capacity(kim), 400_000)
        self.assertAlmostEqual(second.distribute(80_000), 80_000)
        self.assertAlmostEqual(kim.income.totals_by_type()[IncomeType.PRETAX_DISTRIBUTION], 70_000)
        self.assertAlmostEqual(first.basis, 40_000)
        self.assertEqual(first.basis_recovered, {2026: 10_000})

    def test_is_not_lost_when_one_account_is_spent(self):
        model = _model()
        kim = _person(Family(model), "Kim", 40)
        InheritedPretaxAccount(kim, 100_000, "Pat", basis=50_000)
        second = InheritedPretaxAccount(kim, 100_000, "Pat")
        InheritedPretaxAccount.withdraw_for(kim, 100_000)  # all of the first: 25,000 of the 50,000 comes back
        model.step_year()  # the first ends; the second pays a tenth, 10,000, a quarter of it free
        self.assertEqual(_held(model, kim)[0], [second])
        self.assertAlmostEqual(second.basis, 22_500)

    def test_more_than_the_balance_after_a_loss(self):
        model = _model()
        kim = _person(Family(model), "Kim", 40)
        account = InheritedPretaxAccount(kim, 10_000, "Pat", basis=15_000)
        self.assertEqual(account.basis_ratio(), 1.0)
        account.distribute(10_000)
        self.assertEqual(kim.income.totals_by_type().get(IncomeType.PRETAX_DISTRIBUTION, 0.0), 0.0)
        self.assertEqual((account.basis, account.basis_ratio(), account.distribute(1.0)), (5_000, 1.0, 0.0))
        with self.assertRaisesRegex(ValueError, "non-negative"):
            InheritedPretaxAccount(kim, 10_000, "Pat", basis=-1)

    def test_a_lump_sum_is_taxed_less_it(self):
        model, kim, pat = _estate(end=2027, mode="lump_sum")
        TraditionalIRA(pat, balance=500_000, nondeductible_basis=200_000, growth_pct=0)
        self.assertAlmostEqual(_taxed(model)[2026], 300_000)
        self.assertEqual(_held(model, kim), ([], []))

    def test_a_bequest_without_a_basis(self):
        model = _model()
        family = Family(model)
        kim, pat = _person(family, "Kim", 40), _person(family, "Pat", 70)
        ira = TraditionalIRA(pat, balance=5_000, growth_pct=0)
        with model.ledger.moving_balances():
            ira.balance = 0.0
        distribute_inherited_pretax(pat, 5_000, kim, [(ira, 5_000)])
        (account,) = _held(model, kim)[0]
        self.assertEqual((account.balance, account.basis), (5_000, 0.0))


class TestTheOwnersInvestments(unittest.TestCase):
    def _paid(self, **investment):
        model = _model(end=2037, equity=7)
        family = Family(model)
        kim, pat = _person(family, "Kim", 40), _person(family, "Pat", 69, dies=70)
        TraditionalIRA(pat, balance=500_000, **investment)
        model.run()
        return _paid(model, kim)

    def test_a_fixed_return(self):
        self.assertAlmostEqual(self._paid(growth_pct=2), 569_604, delta=2)

    def test_an_allocation(self):
        # Bonds earn 3%.
        self.assertAlmostEqual(self._paid(allocation={"bond": 100.0}), 608_102, delta=2)

    def test_each_account_keeps_its_own(self):
        model, kim, pat = _estate(end=2030, equity=7)
        TraditionalIRA(pat, balance=100_000, growth_pct=2)
        TraditionalIRA(pat, balance=200_000, allocation={"equity": 60.0, "bond": 40.0}, expense_ratio_pct=0.5)
        RothIRA(pat, balance=50_000, growth_pct=1)
        model.step_year()
        (fixed, blend), (roth,) = _held(model, kim)
        self.assertEqual((fixed._growth_rate_override, roth._growth_rate_override), (2, 1))
        self.assertEqual((blend._growth_rate_override, blend.allocation), (None, {"equity": 0.6, "bond": 0.4}))
        self.assertEqual((blend.expense_ratio_pct, fixed.expense_ratio_pct), (0.5, 0.0))
        self.assertAlmostEqual(fixed.balance, 102_000, delta=0.01)


class TestTheHeirDies(unittest.TestCase):
    def _run(self, *, married):
        model = _model(end=2038)
        family = Family(model)
        kim, lee = _person(family, "Kim", 40, dies=44), _person(family, "Lee", 41)
        if married:
            kim.get_married(lee)
        pretax = InheritedPretaxAccount(kim, 100_000, "Pat", basis=20_000)
        roth = InheritedRothAccount(kim, 50_000, "Pat")
        taxed = _taxed(model)
        return model, lee, pretax, roth, taxed

    def test_the_next_holder_has_the_years_that_are_left(self):
        for married in (True, False):
            with self.subTest(married=married):
                model, lee, pretax, roth, taxed = self._run(married=married)
                self.assertEqual((pretax.person, roth.person), (lee, lee))
                self.assertEqual([round(taxed.get(year, 0.0)) for year in (2026, 2030, 2035, 2036)], [8_000] * 3 + [0])
                roth_paid = [e for e in model.ledger.entries if e.cause == "inherited Roth IRA final distribution"]
                self.assertEqual([(e.year, e.amount) for e in roth_paid], [(2035, 50_000)])
                self.assertAlmostEqual(
                    lee.bank_account_balance + sum(model.run().model_frame["Taxes"]), 150_000, delta=1
                )


class TestTheDeath(unittest.TestCase):
    def test_a_designated_account_names_its_amount(self):
        model, kim, pat = _estate(end=2027)
        lee = _person(kim.family, "Lee", 35)
        for account in (TraditionalIRA(pat, balance=10_000, growth_pct=0), RothIRA(pat, balance=20_000, growth_pct=0)):
            account.beneficiary = lee
        model.step_year()
        self.assertEqual([[a.balance for a in accounts] for accounts in _held(model, lee)], [[10_000], [20_000]])
        events = [
            e for e in model.event_log.list if e.kind == EventKind.INHERITANCE and "designated" in (e.cause or "")
        ]
        self.assertEqual([e.amount for e in events], [10_000, 20_000])

    def test_a_spouse_still_takes_the_accounts_as_their_own(self):
        model, kim, pat = _estate(end=2028)
        kim.get_married(pat)
        ira = TraditionalIRA(pat, balance=10_000, nondeductible_basis=4_000, growth_pct=0)
        roth = RothIRA(pat, balance=20_000, growth_pct=0)
        model.run()
        self.assertEqual(_held(model, kim), ([], []))
        self.assertEqual((ira.person, ira.nondeductible_basis, roth.person, roth.balance), (kim, 4_000, kim, 20_000))

    def test_net_worth_and_useable_money(self):
        model, _kim, pat = _estate(end=2026)
        TraditionalIRA(pat, balance=10_000, growth_pct=0)
        RothIRA(pat, balance=20_000, growth_pct=0)
        year = _frame(model).loc[2026]
        self.assertEqual((year["Inherited IRA Balance"], year["Useable Balance"]), (30_000, 30_000))


def _spec(*accounts, start=2026, end=2036, **meta) -> dict:
    return {
        "spec_version": 2,
        "meta": {"name": "x", "start_year": start, "end_year": end, "default_state": "FL", **meta},
        "economy": {"mode": "fixed", "inflation_pct": 0, "equity_return_pct": 7, "cash_yield_pct": 0},
        "people": [{
            "id": "kim", "name": "Kim", "age": start - 1980, "birth": "1980-01", "retirement_age": 45,
            "mortality": "immortal", "spending": {"amount_annual": 0},
            "accounts": [{"kind": "bank", "balance": 0, "interest_pct": 0}, *accounts],
        }],
    }  # fmt: skip


PRETAX = {"kind": "inherited_pretax", "id": "pretax", "balance": 100_000, "decedent_name": "Pat"}
ROTH = {"kind": "inherited_roth", "id": "roth", "balance": 50_000, "decedent_name": "Pat"}


class TestTheSpec(unittest.TestCase):
    def _built(self, *accounts, **meta):
        built = build_model(HouseholdSpec.model_validate(_spec(*accounts, **meta)), check=False)
        (kim,) = [a for a in built.agents if isinstance(a, Person)]
        return built, *_held(built, kim)

    def _codes(self, *accounts, **meta):
        return {f.code for f in validate_spec(_spec(*accounts, **meta))}

    def test_the_fields(self):
        _, (pretax,), (roth,) = self._built(
            {**PRETAX, "first_year": 2024, "basis": 20_000, "growth_pct": 3},
            {**ROTH, "first_year": 2024, "allocation_pct": {"equity": 50, "bond": 50}, "expense_ratio_pct": 0.4},
        )
        self.assertEqual((pretax.last_year, pretax.years_remaining, pretax.basis), (2033, 8, 20_000))
        self.assertEqual((pretax._growth_rate_override, roth.last_year, roth.years_remaining), (3, 2033, 8))
        self.assertEqual((roth.allocation, roth.expense_ratio_pct), ({"equity": 0.5, "bond": 0.5}, 0.4))

    def test_without_the_new_fields_it_has_the_years_from_the_start(self):
        model, (pretax,), _ = self._built({**PRETAX, "years": 8, "growth_pct": 0})
        self.assertEqual((pretax.years_remaining, pretax.basis), (8, 0.0))
        frame = _frame(model)
        self.assertEqual((frame["Inherited IRA Balance"][2032] > 0, frame["Inherited IRA Balance"][2033]), (True, 0.0))

    def test_the_first_year_can_be_the_next(self):
        model, (pretax,), _ = self._built({**PRETAX, "first_year": 2027, "growth_pct": 0})
        self.assertEqual((pretax.years_remaining, pretax.last_year), (10, 2036))
        balances = _frame(model)["Inherited IRA Balance"]
        self.assertEqual((balances[2026], round(balances[2027]), balances[2036]), (100_000, 90_000, 0.0))

    def test_years_that_are_over_are_an_error(self):
        self.assertIn("inherited_years_over", self._codes({**ROTH, "first_year": 2016}))
        self.assertNotIn("inherited_years_over", self._codes({**PRETAX, "first_year": 2017}))

    def test_after_tax_money_over_the_balance_is_a_warning(self):
        self.assertIn("inherited_basis_over_balance", self._codes({**PRETAX, "basis": 120_000}))
        self.assertNotIn("inherited_basis_over_balance", self._codes({**PRETAX, "basis": 100_000}))

    def test_a_withdrawal_floor_finds_them(self):
        for account, floor in ((PRETAX, "pretax"), (ROTH, "roth")):
            data = _spec(account)
            data["withdrawal_floors"] = {floor: 10_000}
            self.assertNotIn("unused_withdrawal_floor", {f.code for f in validate_spec(data)})

    def test_saved_and_read_back(self):
        spec = HouseholdSpec.model_validate(_spec({**PRETAX, "basis": 5_000}, ROTH))
        self.assertEqual(loads(dumps(spec)), spec)

    def test_a_household_saved_part_way_goes_on_the_same(self):
        # Each year's slice, a tenth, a ninth, an eighth of the balance, returns the basis by the value at the year end: 3%
        # more than what is left of it, with the slice added back.
        basis = 20_000.0
        for left in (10, 9, 8):
            basis *= 1 - (1 / left) / ((1 - 1 / left) * 1.03 + 1 / left)
        accounts = (
            {**PRETAX, "basis": 20_000, "growth_pct": 3},
            {**ROTH, "expense_ratio_pct": 0.4, "allocation_pct": {"equity": 100}},
        )
        for months in (36, 41):
            with self.subTest(months=months):
                whole, *_ = self._built(*accounts)
                part, *_ = self._built(*accounts)
                for _ in range(months):
                    part.step()
                saved = spec_from_model(part)
                self.assertEqual([f for f in validate_spec(saved) if f.level == "error"], [])
                pretax, roth = (a for a in saved.people[0].accounts if a.kind.startswith("inherited"))
                self.assertEqual(roth.years, 7)
                self.assertEqual((pretax.first_year, pretax.years), (None, 7) if months == 36 else (2030, 6))
                # The fourth year's slice, a seventh, counts by the value on its day until December.
                self.assertAlmostEqual(pretax.basis, basis * (1 if months == 36 else 6 / 7), delta=1.5)
                after = build_model(saved, check=False)
                expected, got = _frame(whole), _frame(after)
                for column in ("Inherited IRA Balance", "Bank Balance"):
                    self.assertAlmostEqual(got[column][2034], expected[column][2034], delta=2.0)
                self.assertEqual(got["Inherited IRA Balance"][2035], 0.0)


class TestReconciliation(unittest.TestCase):
    def test_form_1099_r(self):
        spec = HouseholdSpec.model_validate(
            _spec({**PRETAX, "basis": 20_000, "growth_pct": 0}, {**ROTH, "years": 1, "growth_pct": 0})
        )
        documents = [
            {"form": "1099-R", "person": "kim", "boxes": {"1": 10_000, "2a": 8_000}},
            {"form": "1099-R", "person": "kim", "account": "pretax", "boxes": {"1": 10_000, "2a": 8_000}},
            {"form": "1099-R", "person": "kim", "account": "roth", "boxes": {"1": 50_000, "2a": 0}},
        ]
        data = spec.model_dump(mode="json", exclude_none=True, by_alias=True)
        data["actuals"] = {2026: {"documents": documents}}
        report = reconcile(HouseholdSpec.model_validate(data), 2026)
        boxes = [(item.line, item.simulated) for item in report.lines if "1099-R" in item.section]
        self.assertEqual([round(v) for _, v in boxes], [10_000, 8_000, 10_000, 8_000, 50_000, 0])


class TestReportedInFull(unittest.TestCase):
    """Form 1040 line 4a is the whole distribution, line 4b its taxable part; explain() names the money."""

    def _heir(self):
        model = _model(end=2027)
        kim = _person(Family(model), "Kim", 45, spending=10_000, cash=100_000)
        InheritedPretaxAccount(kim, 500_000, "Pat", basis=200_000, growth_pct=0)
        InheritedRothAccount(kim, 30_000, "Pat", years=1, growth_pct=0)
        return kim, model.run()

    def test_the_untaxed_part_is_in_the_gross(self):
        # A slice of 50,000, 60% of it taxable, and 30,000 of Roth money. None of it lowers a saver's credit.
        kim, result = self._heir()
        frame = result.tax_returns_frame().set_index("year")
        self.assertAlmostEqual(frame.loc[2026, "ira_distributions_gross"], 80_000)
        self.assertAlmostEqual(frame.loc[2026, "ira_distributions_taxable"], 30_000)
        self.assertAlmostEqual(retirement_distributions(kim), 0)

    def test_explain_lists_the_slice_and_the_last_payment(self):
        text = self._heir()[1].explain(2026)
        self.assertIn("- withdrawal: inherited IRA 10-year distribution → Kim's BankAccount (Bank): $50,000", text)
        self.assertIn("- withdrawal: inherited Roth IRA final distribution → Kim's BankAccount (Bank): $30,000", text)

    def test_the_owners_own(self):
        # 40% of a traditional IRA is after-tax money: of 10,000 withdrawn and 20,000 converted, 18,000 is income.
        model = _model(end=2026)
        kim = _person(Family(model), "Kim", 65)
        ira = TraditionalIRA(kim, balance=100_000, nondeductible_basis=40_000, growth_pct=0)
        withdraw_from_traditional_iras(kim, 10_000)
        convert_to_roth(kim, 20_000)
        withdraw_from_roth_iras(kim, 5_000)
        filed = model.run().tax_returns_frame().iloc[0]
        self.assertAlmostEqual(filed["ira_distributions_gross"], 35_000)
        self.assertAlmostEqual(filed["ira_distributions_taxable"], 18_000)
        self.assertAlmostEqual(ira.balance, 70_000)

    def test_a_lump_sum(self):
        model, kim, pat = _estate(end=2026, mode="lump_sum")
        TraditionalIRA(pat, balance=500_000, nondeductible_basis=200_000, growth_pct=0)
        model.run()
        (filed,) = [r for r in model.tax_returns.values() if kim.name in r.member_names]
        self.assertAlmostEqual(filed.ira_distributions_gross, 500_000)
        self.assertAlmostEqual(filed.ira_distributions_taxable, 300_000)


if __name__ == "__main__":
    unittest.main()
