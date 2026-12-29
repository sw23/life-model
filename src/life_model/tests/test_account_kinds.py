# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. account kinds and their rules, and ``RegisteredAccount`` for a stub country's kinds.

The ZZ resident in :class:`TestRegisteredAccountSimulation` has a ZZD bank of 50,000 and a ``zz_tfsa`` account (5,000
of room a year while resident in ZZ, a withdrawal restored the next January 1), with a bank contribution plan of
6,000 a year, run 2026-2028 under strict checks. A driver withdraws 2,000 after 2026.

| Year | January 1 room | Contributed (the plan, capped by the room) | Withdrawn | Left at the year end |
|---|---|---|---|---|
| 2026 | 5,000 | 5,000 | | 0 |
| 2027 | 0 + 5,000 = 5,000 | 5,000 | 2,000 (in January, before the plan) | 0 |
| 2028 | 0 + 2,000 + 5,000 = 7,000 | 6,000 (the plan's amount) | | 1,000 |

The account grows at 0%, so its balance ends at 5,000 + 5,000 - 2,000 + 6,000 = 14,000, and the room on January 1,
2029 is 1,000 + 5,000 = 6,000.
"""

import math
import unittest
import warnings
from typing import get_args

from .. import base_classes, limits
from ..account import traditional_IRA
from ..account.bank import BankAccount
from ..account.hsa import HealthSavingsAccount, HSAType
from ..account.inherited import InheritedPretaxAccount
from ..account.job401k import Job401kAccount
from ..account.registered import RegisteredAccount
from ..account.roth_IRA import RothIRA
from ..account.rules import (
    AccountKind,
    AccountRules,
    UnknownAccountKindError,
    account_kinds,
    find_kind,
    kind_for,
)
from ..account.traditional_IRA import TraditionalIRA
from ..base_classes import TaxAdvantagedAccount
from ..countries import get_country
from ..countries.us import accounts as us_accounts
from ..countries.us import treatment as us_treatment
from ..countries.us.agents import base as us_bases
from ..countries.us.agents.inherited import InheritedRothAccount
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..dependents.plan529 import Plan529
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..spec import fragments, schema
from ..spec.docs import render_markdown
from ..spec.extract import _Extractor
from ..spec.io import loads
from ..spec.validate import validate_spec
from ..tax_system import AccountTreatment
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZY_RRSP, ZZ_RSP, ZZ_TFSA, ZZ_TFSA_ANNUAL


def _us_household():
    model = LifeModel(start_year=2026, end_year=2027, seed=1)
    person = Person(Family(model), "Alex", 52, 65, Spending(model, base_annual=30000), state="TX")
    job = Job(person, company="Co", salary=Salary(model, base_annual=90000))
    return model, person, job


class TestLimitsReexports(unittest.TestCase):
    def test_old_names_are_the_moved_objects(self):
        for name in limits.__all__:
            with self.subTest(name=name):
                self.assertIs(getattr(limits, name), getattr(us_accounts, name))
        self.assertIs(traditional_IRA.ira_contribution_limit, us_accounts.ira_contribution_limit)
        self.assertIs(traditional_IRA.IRA_CATCH_UP_AGE, us_accounts.IRA_CATCH_UP_AGE)

    def test_the_account_bases_keep_their_legacy_import_path(self):
        for name in ("TaxAdvantagedAccount", "RetirementAccount"):
            with self.subTest(name=name):
                self.assertIs(getattr(base_classes, name), getattr(us_bases, name))
        self.assertIs(TaxAdvantagedAccount, us_bases.TaxAdvantagedAccount)
        with self.assertRaisesRegex(AttributeError, "has no attribute 'NoSuchBase'"):
            base_classes.NoSuchBase  # noqa: B018


class TestUSKinds(unittest.TestCase):
    def test_the_registry_lists_the_us_kinds(self):
        self.assertEqual(account_kinds("US"), us_accounts.US_ACCOUNT_KINDS)
        self.assertEqual(
            [kind.code for kind in account_kinds("US")],
            ["401k", "traditional_ira", "roth_ira", "hsa", "529", "inherited_pretax", "inherited_roth"],
        )
        self.assertIs(kind_for("US", "roth_ira"), us_accounts.US_ROTH_IRA)
        self.assertIs(find_kind("hsa"), us_accounts.US_HSA)
        self.assertIsNone(find_kind("zz_tfsa"))
        with self.assertRaisesRegex(UnknownAccountKindError, "US has no account kind 'tfsa'.*401k"):
            kind_for("US", "tfsa")
        for kind in account_kinds("US"):
            self.assertEqual(kind.currencies(), ("USD",))

    def test_each_class_carries_its_kind_and_rules(self):
        model, person, job = _us_household()
        accounts = {
            "401k": Job401kAccount(job),
            "traditional_ira": TraditionalIRA(person),
            "roth_ira": RothIRA(person),
            "hsa": HealthSavingsAccount(person),
            "529": Plan529(person),
            "inherited_pretax": InheritedPretaxAccount(person, 10_000.0, "Sam"),
            "inherited_roth": InheritedRothAccount(person, 10_000.0, "Sam"),
        }
        for code, account in accounts.items():
            with self.subTest(code=code):
                self.assertEqual(account.kind.code, code)
                self.assertIs(account.rules, account.kind.rules)
                self.assertIsInstance(account.treatment(), AccountTreatment)
                self.assertEqual(model.registries.accounts_by_kind.get_items(account.kind), [account])
                self.assertEqual(model.registries.accounts_by_kind.get_items(account.kind, person), [account])
        self.assertIsInstance(accounts["roth_ira"], TaxAdvantagedAccount)
        self.assertEqual(TraditionalIRA.limit_group, "ira")
        self.assertEqual(RothIRA.limit_group, "ira")
        self.assertIsNone(HealthSavingsAccount.limit_group)
        self.assertIs(accounts["401k"].rules.required_withdrawals, us_accounts.US_RMD)
        self.assertEqual(accounts["traditional_ira"].rules.successor.distribution_years, 10)
        registries = model.registries
        self.assertEqual(registries.by_treatment_class("tax_free_earnings", person), [accounts["roth_ira"]])
        # The person is under 59.5: an inherited Roth account is drawn with the contributions of a Roth IRA.
        self.assertEqual(
            registries.by_treatment_class("tax_free_basis", person),
            [accounts["roth_ira"], accounts["inherited_roth"]],
        )
        self.assertEqual(
            registries.by_treatment_class("tax_deferred"),
            [accounts[c] for c in ("401k", "traditional_ira", "hsa", "inherited_pretax")],
        )
        with self.assertRaisesRegex(ValueError, "unknown treatment class 'pretax'"):
            registries.by_treatment_class("pretax")

    def test_limits_equal_the_config_formulas(self):
        model, person, _ = _us_household()
        hsa = HealthSavingsAccount(person, hsa_type=HSAType.FAMILY)
        for age in range(40, 70):
            person.birth_year = model.year - age
            with self.subTest(age=age):
                config = model.year_config
                self.assertEqual(
                    us_accounts.US_401K_ELECTIVE_LIMIT.limit(person, model.year),
                    config.get_job_401k_contrib_limit(age),
                )
                ira = config.retirement.ira.contribution_limit + (
                    model.tax_params_for_year(model.year).limit_ira_catch_up if age >= 50 else 0
                )
                self.assertEqual(us_accounts.ira_contribution_limit(person, model.year), ira)
                hsa_config = config.accounts.hsa
                expected = hsa_config.contribution_limit_family + (
                    hsa_config.catch_up_amount if age >= hsa_config.catch_up_age else 0
                )
                self.assertEqual(hsa.annual_contribution_limit(), expected)
                self.assertEqual(person.remaining_401k_elective_room(), config.get_job_401k_contrib_limit(age))

    def test_rmds_equal_the_table(self):
        model, person, _ = _us_household()
        for age in (70, 73, 75, 80, 100, 125):
            person.birth_year = model.year - age
            with self.subTest(age=age):
                start = limits.rmd_start_age(person.birth_year, config=model.config, year=model.year)
                self.assertEqual(
                    us_accounts.US_RMD.amount(person, 250_000.0, model.year),
                    limits.required_min_distrib(age, 250_000.0, config=model.config, start_age=start),
                )
        self.assertEqual(limits.required_min_distrib(73, 100_000.0), 100_000.0 / 26.5)
        self.assertEqual(limits.required_min_distrib(60, 100_000.0), 0)

    def test_penalties_are_the_us_treatments(self):
        model, person, _ = _us_household()
        config = model.config
        year = model.year
        for age, rate in ((52, config.retirement.early_withdrawal_penalty_rate), (60, 0.0)):
            person.birth_year = year - age
            with self.subTest(age=age):
                self.assertEqual(
                    us_treatment.TRADITIONAL_IRA_TREATMENT.penalty(1_000.0, person, year), 1_000.0 * rate / 100
                )
                self.assertEqual(
                    us_treatment.early_distribution_penalty(1_000.0, person), person.early_withdrawal_penalty(1_000.0)
                )
                self.assertEqual(us_treatment.ROTH_IRA_TREATMENT.penalty(1_000.0, person, year), 1_000.0 * (rate / 100))
        person.birth_year = year - 60
        hsa = config.accounts.hsa
        self.assertEqual(
            us_treatment.HSA_TREATMENT.penalty(1_000.0, person, year), 1_000.0 * hsa.non_medical_penalty_rate / 100
        )
        self.assertEqual(
            us_treatment.PLAN_529_TREATMENT.penalty(1_000.0, person, year),
            1_000.0 * (config.accounts.plan_529.qualified_expense_penalty / 100),
        )
        self.assertEqual(us_treatment.INHERITED_PRETAX_TREATMENT.penalty(1_000.0, person, year), 0.0)
        self.assertEqual(us_treatment.early_distribution_penalty(0.0, person), 0.0)

    def test_useable_from_the_penalty_free_age_of_the_treatment(self):
        model, person, job = _us_household()
        accounts = {
            "401k": Job401kAccount(job),
            "traditional_ira": TraditionalIRA(person),
            "roth_ira": RothIRA(person),
            "hsa": HealthSavingsAccount(person),
            "529": Plan529(person),
            "inherited_pretax": InheritedPretaxAccount(person, 10_000.0, "Sam"),
            "inherited_roth": InheritedRothAccount(person, 10_000.0, "Sam"),
        }
        retirement_age = model.config.retirement.federal_retirement_age
        hsa_age = model.config.accounts.hsa.non_medical_penalty_age
        self.assertEqual((retirement_age, hsa_age), (59.5, 65))
        # 529: a penalty no age ends; inherited money: no penalty at all.
        ages = {"401k": 59.5, "traditional_ira": 59.5, "roth_ira": 59.5, "hsa": 65, "529": math.inf}
        ages["inherited_pretax"] = ages["inherited_roth"] = 0.0
        for code, account in accounts.items():
            with self.subTest(code=code):
                self.assertEqual(account.treatment().penalty_free_age(person, model.year), ages[code])
        for age in (58, 62, 66):
            person.birth_year = model.year - age
            for code, account in accounts.items():
                with self.subTest(age=age, code=code):
                    self.assertEqual(account.is_useable, person.age_years_fractional >= ages[code])
        person.birth_year = model.year - 62
        self.assertEqual([code for code, account in accounts.items() if account.is_useable],
                         ["401k", "traditional_ira", "roth_ira", "inherited_pretax", "inherited_roth"])  # fmt: skip

    def test_every_us_kind_has_a_us_treatment(self):
        for kind in account_kinds("US"):
            with self.subTest(kind=kind.code):
                treatment = US_TAX_SYSTEM.treatment(kind, None, 2030)
                self.assertEqual((treatment.system, treatment.kind), ("US", kind.code))
                self.assertIs(US_TAX_SYSTEM.treatment(kind.code, None, 2030), treatment)
        roth = us_treatment.ROTH_IRA_TREATMENT
        self.assertFalse(roth.contribution_deductible)
        self.assertEqual(roth.treatment_classes, ("tax_free_basis", "tax_free_earnings"))
        with self.assertRaisesRegex(ValueError, "unknown U.S. account kind 'ira'"):
            US_TAX_SYSTEM.treatment("ira", None, 2030)
        # A foreign kind no treaty recognizes: the U.S. default, growth taxed each year and withdrawals free.
        foreign = US_TAX_SYSTEM.treatment(AccountKind("x", "ZZ", AccountRules()), None, 2030)
        self.assertEqual((foreign.treatment_classes, foreign.growth_taxed_annually), (("taxable",), True))


class TestRegisteredAccount(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.model = LifeModel(start_year=2026, end_year=2027, seed=1)
        self.person = Person(Family(self.model), "Rae", 40, 65, Spending(self.model, base_annual=6000), country="ZZ")

    def test_situs_currency_and_kind(self):
        account = RegisteredAccount(self.person, "zz_tfsa", balance=1_000.0)
        self.assertIs(account.kind, ZZ_TFSA)
        self.assertEqual((account.jurisdiction.country, account.currency), ("ZZ", "ZZD"))
        self.assertEqual(account.contribution_basis, 1_000.0)
        self.assertIs(account.rules, ZZ_TFSA.rules)
        # The kind's own country's view: ZZ's tax-free treatment (the stub's treatments module).
        self.assertEqual((account.treatment().system, account.treatment().kind), ("ZZ", "zz_tfsa"))
        self.assertEqual(self.model.registries.registered_accounts.get_items(self.person), [account])
        self.assertEqual(self.model.registries.accounts_by_kind.get_items(("ZZ", "zz_tfsa")), [account])
        self.assertEqual(self.model.registries.by_treatment_class("tax_free_basis"), [])
        rrsp = RegisteredAccount(self.person, ZY_RRSP)  # a ZY kind held by a ZZ resident
        self.assertEqual((rrsp.jurisdiction.country, rrsp.currency), ("ZY", "ZYD"))
        self.assertIs(RegisteredAccount(self.person, "zy_rrsp", country="ZY").kind, ZY_RRSP)
        with self.assertRaisesRegex(UnknownAccountKindError, "ZZ has no account kind 'zy_rrsp'"):
            RegisteredAccount(self.person, "zy_rrsp")
        with self.assertRaisesRegex(ValueError, "holds ZZD, not USD"):
            RegisteredAccount(self.person, ZZ_TFSA, currency="USD")
        with self.assertRaisesRegex(ValueError, "belongs to ZZ, not ZY"):
            RegisteredAccount(self.person, ZZ_TFSA, jurisdiction="ZY")
        with self.assertRaisesRegex(ValueError, "is ZZ's, not ZY's"):
            RegisteredAccount(self.person, ZZ_TFSA, country="ZY")

    def test_useable_from_the_penalty_free_age_of_the_kind(self):
        rsp = RegisteredAccount(self.person, ZZ_RSP)  # penalized before 60
        tfsa = RegisteredAccount(self.person, ZZ_TFSA)  # no penalty
        self.assertEqual(rsp.treatment().penalty_free_age(self.person, self.model.year), 60.0)
        self.assertEqual(tfsa.treatment().penalty_free_age(self.person, self.model.year), 0.0)
        self.assertEqual((rsp.is_useable, tfsa.is_useable), (False, True))
        self.person.birth_year = self.model.year - 61
        self.assertEqual((rsp.is_useable, tfsa.is_useable), (True, True))

    def test_room_is_shared_and_restored(self):
        first = RegisteredAccount(self.person, ZZ_TFSA, opening_room=7_000.0)
        second = RegisteredAccount(self.person, ZZ_TFSA, opening_room=1.0)  # the room exists: ignored
        self.assertEqual(self.person.profile("ZZ").rooms["zz_tfsa"].available, 7_000.0)
        self.assertEqual(first.contribute(4_000.0), 4_000.0)
        self.assertEqual(second.remaining_contribution_room(), 3_000.0)
        self.assertEqual(second.contribute(5_000.0), 3_000.0)  # capped by the shared room
        self.assertEqual(first.annual_contribution_limit(), 4_000.0)
        self.assertEqual(first.withdraw(1_500.0), 1_500.0)
        self.assertEqual((first.balance, first.contribution_basis, first.withdrawals_ytd), (2_500.0, 2_500.0, 1_500.0))
        self.assertEqual(first.remaining_contribution_room(), 0.0)
        self.assertEqual(second.contribute(100.0, explicit=True), 100.0)
        self.assertEqual(first.excess_contributions(), 100.0)

    def test_eligibility(self):
        abroad = Person(Family(self.model), "Kit", 40, 65, Spending(self.model, base_annual=6000), country="ZY")
        calls = []
        kind = AccountKind(
            "zz_tfsa",
            "ZZ",
            AccountRules(
                room=ZZ_TFSA.rules.room,
                eligibility=ZZ_TFSA.rules.eligibility,
                ineligible_contribution=lambda account, amount, year: calls.append((account.kind.code, amount, year)),
            ),
        )
        account = RegisteredAccount(abroad, kind)
        self.assertEqual(account.eligibility().reason, "not resident in ZZ")
        self.assertEqual(account.contribute(1_000.0), 0.0)  # planned: refused
        self.assertEqual(account.contribute(1_000.0, explicit=True), 1_000.0)
        self.assertEqual(calls, [("zz_tfsa", 1_000.0, 2026)])
        self.assertEqual(account.remaining_contribution_room(), 0.0)  # no room accrues abroad
        self.assertEqual(account.excess_contributions(), 1_000.0)

    def test_a_contribution_from_a_bank_in_another_currency_is_converted(self):
        model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())
        person = Person(Family(model), "Rae", 40, 65, Spending(model, base_annual=6000), country="ZZ")
        bank = BankAccount(person, company="Bank", balance=1_000.0, currency="ZZD")
        account = RegisteredAccount(person, ZY_RRSP, opening_room=500.0)
        # 100 ZZD at 2 ZYD per ZZD (no spread) is 200 ZYD of the 500 ZYD of room.
        self.assertEqual(account.contribute(100.0, from_account=bank), 100.0)
        self.assertEqual((account.balance, account.contributions_ytd), (200.0, 200.0))
        # The 300 ZYD of room left caps the next one at 150 ZZD.
        self.assertEqual(account.contribute(1_000.0, from_account=bank), 150.0)
        self.assertEqual(account.balance, 500.0)
        self.assertEqual(account.remaining_contribution_room(), 0.0)

    def test_a_kind_without_room_and_with_required_withdrawals(self):
        from ..account.rules import RequiredWithdrawals

        kind = AccountKind(
            "zz_fund",
            "ZZ",
            AccountRules(
                required_withdrawals=RequiredWithdrawals(lambda p, y: 30, lambda p, y, age: 20.0),
                currencies=("ZZD", "USD"),
            ),
        )
        account = RegisteredAccount(self.person, kind, balance=10_000.0, currency="USD")
        self.assertEqual(account.remaining_contribution_room(), float("inf"))
        self.assertIsNone(account.room_state())
        self.assertEqual(account.excess_contributions(), 0.0)
        account.on_year_start()
        self.assertEqual(account.rmd_for_year, 500.0)


class TestRegisteredAccountSimulation(unittest.TestCase):
    def test_a_short_run_under_strict_checks(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2028, seed=1, checks="strict", config=stub_fx_config())
        person = Person(Family(model), "Rae", 40, 65, Spending(model, base_annual=6000), country="ZZ")
        bank = BankAccount(person, company="ZZ Bank", balance=50_000.0, interest_pct=0.0, currency="ZZD")
        Job(person, company="ZZ Co", salary=Salary(model, base_annual=40_000.0), jurisdiction="ZZ")
        tfsa = RegisteredAccount(person, ZZ_TFSA, growth_pct=0.0)
        person.add_contribution_plan(ContributionPlan(tfsa, amount_annual=6_000.0, source="bank"))
        state = person.profile("ZZ").rooms["zz_tfsa"]
        rows = []
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for year in (2026, 2027, 2028):
                if year == 2027:
                    taken = tfsa.withdraw(2_000.0)
                    person.deposit_into_bank_account(
                        taken, kind=FlowKind.WITHDRAWAL, from_account=tfsa, cause="tfsa withdrawal"
                    )
                model.step_year()
                rows.append((year, state.available, state.contributed, state.withdrawn))
        self.assertEqual(
            rows,
            [(2026, ZZ_TFSA_ANNUAL, 5_000.0, 0.0), (2027, 5_000.0, 5_000.0, 2_000.0), (2028, 7_000.0, 6_000.0, 0.0)],
        )
        self.assertAlmostEqual(tfsa.balance, 14_000.0, places=6)
        self.assertEqual(model.year, 2029)
        self.assertEqual(tfsa.remaining_contribution_room(), 6_000.0)  # the 1,000 left plus 2029's 5,000
        contributions = model.ledger.to_frame()
        contributions = contributions[(contributions.kind == "contribution") & (contributions.currency == "ZZD")]
        self.assertAlmostEqual(contributions.amount.sum(), 16_000.0, places=6)
        self.assertGreater(bank.balance, 0)


class TestRegisteredAccountSpec(unittest.TestCase):
    SPEC = """
meta: {name: Registered, start_year: 2026, end_year: 2027}
people:
  - id: rae
    name: Rae
    age: 40
    birth: '1985-11'
    retirement_age: 65
    residency: [{country: ZZ}]
    spending: {amount_annual: 6000, growth_pct: 2}
    accounts:
      - {kind: bank, id: bank, company: ZZ Bank, balance: 50000, interest_pct: 0, currency: ZZD}
      - {kind: zz_tfsa, country: ZZ, id: tfsa, balance: 2000, opening_room: 8000, growth_pct: 0}
    contribution_plans:
      - {account: tfsa, amount_annual: 9000}
"""

    def test_schema_and_docs_change_only_while_registered(self):
        before = (schema.json_schema(), render_markdown())
        case = unittest.TestCase()
        register_stub_countries(case, fragments=True)
        try:
            spec_schema = schema.json_schema()
            self.assertNotEqual(spec_schema, before[0])
            self.assertIn(
                "Registered account kinds ([RegisteredAccount](#registeredaccount)): `zz_tfsa`, `zz_rsp`, `zz_rif`.",
                render_markdown(),
            )
            self.assertEqual(fragments.fragment_for("ZY").account_kinds, ("zy_rrsp",))
        finally:
            case.doCleanups()
        self.assertEqual((schema.json_schema(), render_markdown()), before)
        # Only the built-in packs' registered kinds are left (Canada's).
        self.assertEqual(
            get_args(schema.RegisteredAccount.model_fields["kind"].annotation),
            tuple(kind.code for kind in account_kinds("CA")),
        )

    def test_validate_build_run_and_extract(self):
        register_stub_countries(self, fragments=True)
        spec = loads(self.SPEC)
        account = spec.people[0].accounts[1]
        self.assertIsInstance(account, schema.RegisteredAccount)
        self.assertEqual([f.code for f in validate_spec(spec, config=stub_fx_config()) if f.level == "error"], [])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from ..spec.builder import build_model

            model = build_model(spec, seed=1, config=stub_fx_config())
            model.checks = "strict"
            tfsa = next(a for a in model.agents if isinstance(a, RegisteredAccount))
            self.assertEqual(tfsa.remaining_contribution_room(), 8_000.0)
            # The extractor's registered accounts (the whole spec's economy is the test's ad hoc FX scenario).
            person = next(iter(model.household.people.values()))
            self.assertEqual(_Extractor(model).registered_accounts(person), [account])
            model.run()
        # 2026: 8,000 of room; 2027: 0 + 5,000 (the plan wants 9,000 a year)
        self.assertAlmostEqual(tfsa.balance, 2_000.0 + 8_000.0 + 5_000.0, places=6)

    def test_a_kind_s_rules_say_whether_a_plan_maxes_it_out_or_a_sweep_fills_it(self):
        """A registered kind with a room can be maxed out and swept into (``zz_rsp``); one without a room cannot
        (``zz_rif``)."""
        register_stub_countries(self, fragments=True)
        text = self.SPEC.replace(
            "      - {kind: zz_tfsa, country: ZZ, id: tfsa, balance: 2000, opening_room: 8000, growth_pct: 0}\n",
            "      - {kind: zz_rsp, country: ZZ, id: rsp, growth_pct: 0}\n"
            "      - {kind: zz_rif, country: ZZ, id: rif, growth_pct: 0}\n",
        ).replace("      - {account: tfsa, amount_annual: 9000}\n", "      - {account: rsp, max_out: true}\n")

        def errors(data: str) -> list:
            found = validate_spec(loads(data), config=stub_fx_config())
            return [(f.path, f.code) for f in found if f.level == "error"]

        self.assertEqual(errors(text + "    savings_policy: {cash_floor: 10000, sweep_to: rsp}\n"), [])
        rif = text.replace("{account: rsp, max_out: true}", "{account: rif, max_out: true}")
        self.assertEqual(
            [path for path, _ in errors(rif + "    savings_policy: {cash_floor: 10000, sweep_to: rif}\n")],
            ["people[0].contribution_plans[0].max_out", "people[0].savings_policy.sweep_to"],
        )

    def test_validator_checks_the_kind_and_currency(self):
        register_stub_countries(self, fragments=True)
        for account, code in (
            ("{kind: zy_rrsp, country: ZZ}", "unknown_account_kind"),
            ("{kind: zz_tfsa, country: ZZ, currency: USD}", "currency_not_allowed"),
            ("{kind: zz_tfsa, country: QQ}", "unknown_country"),
        ):
            with self.subTest(account=account):
                text = self.SPEC.replace(
                    "{kind: zz_tfsa, country: ZZ, id: tfsa, balance: 2000, opening_room: 8000, growth_pct: 0}",
                    account.replace("}", ", id: tfsa}"),
                )
                codes = [f.code for f in validate_spec(loads(text)) if f.level == "error"]
                self.assertIn(code, codes)

    def test_us_kinds_keep_their_own_models(self):
        self.assertEqual(get_country("US").account_kinds(), us_accounts.US_ACCOUNT_KINDS)
        self.assertEqual(fragments.fragment_for("US").account_kinds, ())


if __name__ == "__main__":
    unittest.main()
