# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A move between countries: the hooks in order, each with its typed event.

**The household.** Ann and Bo, both 40, are married and live in ZZ (ZZD) until they move to ZY (ZYD) in July 2027.
Rates (fixed path, no spread): 2 ZYD per ZZD, except 2.5 in March 2027. ZZD spending grows with the reporting
(USD) inflation, as every budget does before a move; ZYD's inflation is 7%.

* Ann spends 24,000 ZZD a year, following inflation, works for "ZZ Local" (60,000 ZZD, ending with the move) and
  has a ZZD bank and a ZZ tax-free savings account (``zz_tfsa``, contributions only while resident in ZZ) with a
  planned 3,000 ZZD a year: 250 a month, so 3,000 in 2026 and 1,500 from January to June 2027. The plan is closed in
  July's events stage, before July's contribution, with a ``contribution_stopped`` event.
* Bo spends 6,000 ZZD a year (no growth) and works for "ZZ Remote" (48,000 ZZD, ``remote_from: [ZY]``). His only
  bank is in ZYD, so each month's 4,000 ZZD of pay lands in ``Payroll:<job>`` and is converted: 8,000 ZYD.
* July 2027: Ann's budget is 24,000 x (1 + 2026 inflation) ZZD, converted at 2: twice that in ZYD, then 7% more at
  the 2027 year end. Bo's 6,000 ZZD becomes 12,000 ZYD, with no growth.
* The mortality table switches with the residence: ZZ's ``q`` (1% for men, 0.5% for women) to 0 (ZY has none).
"""

import unittest
import warnings
from unittest import mock

from .. import health_system
from ..account.bank import BankAccount
from ..account.registered import RegisteredAccount
from ..account.rules import AccountKind
from ..checks import assert_conservation
from ..health_system import NoHealthSystem, active_health_system
from ..healthcare.public_coverage import PublicHealthCoverage
from ..jurisdiction import Jurisdiction
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending, SpendingBudget
from ..policies import ContributionPlan
from ..results import RunResult
from ..spec.builder import build_model
from ..spec.io import loads
from ..spec.validate import validate_spec
from ..work.job import Job, Salary
from .stub_countries import ZYTaxSystem, ZZTaxSystem, register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZY_RRSP, ZZ_TFSA, ZZ_TFSA_ANNUAL
from .stub_countries.zz import ZZ_HEALTH_PREMIUM, ZZ_HEALTH_SYSTEM, ZZ_MORTALITY_Q

ZYD_INFLATION = 7.0

SPEC = """
meta: {name: Movers, start_year: 2026, end_year: 2028}
people:
  - id: ann
    name: Ann
    age: 40
    birth: '1986-01'
    gender: female
    retirement_age: 65
    residency: [{country: ZZ}]
    citizenship: [ZZ]
    spending: {amount_annual: 24000, growth_pct: economy}
    jobs:
      - {id: local, company: ZZ Local, salary_annual: 60000}
    accounts:
      - {kind: bank, id: ann_bank, company: ZZ Bank, balance: 50000, interest_pct: 0}
      - {kind: zz_tfsa, country: ZZ, id: tfsa, balance: 0, growth_pct: 0}
    contribution_plans:
      - {account: tfsa, amount_annual: 3000}
  - id: bo
    name: Bo
    age: 40
    birth: '1986-01'
    gender: male
    retirement_age: 65
    residency: [{country: ZZ}]
    citizenship: [ZZ]
    spending: {amount_annual: 6000, growth_pct: 0}
    jobs:
      - {id: remote, company: ZZ Remote, salary_annual: 48000, remote_from: [ZY]}
    accounts:
      - {kind: bank, id: bo_bank, company: ZY Bank, balance: 10000, interest_pct: 0, currency: ZYD}
relationships:
  marriages: [{spouses: [ann, bo]}]
events:
  - {action: move, person: ann, at: {year: 2027, month: 7}, country: ZY}
"""

#: The kinds a move posts, in the order Person.move runs its steps.
MOVE_KINDS = {
    EventKind.MOVED_COUNTRY,
    EventKind.EMIGRATED,
    EventKind.IMMIGRATED,
    EventKind.CONTRIBUTION_STOPPED,
    EventKind.HEALTH_SYSTEM_SWITCHED,
    EventKind.MORTALITY_TABLE_SWITCHED,
    EventKind.SPENDING_CONVERTED,
    EventKind.SPENDING_REPLACED,
    EventKind.JOB_ENDED_BY_MOVE,
    EventKind.JOB_KEPT_REMOTE,
}


def _config():
    config = stub_fx_config()
    config.apply_scenario("zyd-economy", {"economy": {"currencies": {"ZYD": {"inflation": ZYD_INFLATION}}}})
    return config


class TestMoveBetweenCountries(unittest.TestCase):
    """The spec household above, built and run under strict checks."""

    def setUp(self):
        self.log: list = []
        self.zz, self.zy = register_stub_countries(
            self, zz=ZZTaxSystem(log=self.log), zy=ZYTaxSystem(log=self.log), fragments=True
        )
        self.spec = loads(SPEC)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model = build_model(self.spec, seed=1, config=_config())
        self.model.checks = "strict"
        self.ann = self.model.household.people["ann"]
        self.bo = self.model.household.people["bo"]

    def _run_to(self, year: int, month: int) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (self.model.year, self.model.month) < (year, month):
                self.model.step()

    def _run(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.run()

    def _move_events(self, person) -> list:
        return [e for e in self.model.event_log.list if e.kind in MOVE_KINDS and e.person_id == person.unique_id]

    def test_the_validator_warns_of_each_converted_budget(self):
        found = validate_spec(self.spec, config=_config())
        self.assertEqual([f.code for f in found if f.level == "error"], [])
        converted = [f for f in found if f.code == "spending_converted_on_move"]
        self.assertEqual([(f.level, f.path) for f in converted], [("warning", "events[0]")] * 2)
        self.assertIn(
            "Ann's spending budget is converted from ZZD to ZYD at the 2027-07 exchange rate", converted[0].message
        )
        self.assertIn("Bo's", converted[1].message)

    def test_the_hooks_run_in_order_with_their_typed_events(self):
        self._run()
        kinds = [e.kind for e in self._move_events(self.ann)]
        self.assertEqual(
            kinds,
            [
                EventKind.MOVED_COUNTRY,
                EventKind.EMIGRATED,
                EventKind.IMMIGRATED,
                EventKind.CONTRIBUTION_STOPPED,
                EventKind.HEALTH_SYSTEM_SWITCHED,
                EventKind.MORTALITY_TABLE_SWITCHED,
                EventKind.SPENDING_CONVERTED,
                EventKind.JOB_ENDED_BY_MOVE,
            ],
        )
        self.assertEqual(
            [e.kind for e in self._move_events(self.bo)],
            [
                EventKind.MOVED_COUNTRY,
                EventKind.EMIGRATED,
                EventKind.IMMIGRATED,
                EventKind.HEALTH_SYSTEM_SWITCHED,
                EventKind.MORTALITY_TABLE_SWITCHED,
                EventKind.SPENDING_CONVERTED,
                EventKind.JOB_KEPT_REMOTE,
            ],
        )
        self.assertTrue(all((e.year, e.month) == (2027, 7) for e in self._move_events(self.ann)))
        hooks = [entry for entry in self.log if entry[1] in ("emigrate", "immigrate")]
        self.assertEqual(
            hooks,
            [
                ("ZZ", "emigrate", (2027, 7), self.ann.unique_id),
                ("ZY", "immigrate", (2027, 7), self.ann.unique_id),
                ("ZZ", "emigrate", (2027, 7), self.bo.unique_id),
                ("ZY", "immigrate", (2027, 7), self.bo.unique_id),
            ],
        )
        moved = self._move_events(self.ann)[0]
        self.assertEqual((moved.details["from_country"], moved.details["to_country"]), ("ZZ", "ZY"))
        # explain() lists every step.
        text = RunResult.from_model(self.model).explain(2027)
        for kind in ("moved_country", "emigrated", "contribution_stopped", "spending_converted", "job_ended_by_move"):
            self.assertIn(f"- [{kind}]", text)
        self.assertIn("Bo keeps working for ZZ Remote remotely from Whyland", text)

    def test_spending_is_converted_and_grows_with_the_new_currency(self):
        self._run_to(2027, 7)
        before = self.ann.spending.base
        self.assertAlmostEqual(before, 24_000 * (1 + self.model.economy.inflation(2026) / 100), places=6)
        self.assertEqual(self.ann.spending.currency, "ZZD")
        self._run_to(2027, 8)
        self.assertEqual((self.ann.spending.currency, self.bo.spending.currency), ("ZYD", "ZYD"))
        self.assertAlmostEqual(self.ann.spending.base, before * 2.0, places=6)
        self.assertAlmostEqual(self.bo.spending.base, 12_000.0, places=6)
        (event,) = [e for e in self._move_events(self.ann) if e.kind == EventKind.SPENDING_CONVERTED]
        self.assertEqual((event.details["from_currency"], event.details["to_currency"]), ("ZZD", "ZYD"))
        self.assertEqual(event.details["rate"], 2.0)
        self.assertAlmostEqual(event.amount, before * 2.0, places=6)
        # A twelfth of each budget a month: June's in ZZD, from Ann's ZZD bank; August's in ZYD, from Bo's ZYD bank
        # (the banks in the bill's currency pay first), unconverted.
        self._run_to(2027, 9)
        frame = self.model.ledger.to_frame()
        spending = frame[(frame.year == 2027) & (frame.kind == "spending")]
        june, august = spending[spending.month == 6], spending[spending.month == 8]
        self.assertEqual((set(june.currency), set(august.currency)), ({"ZZD"}, {"ZYD"}))
        self.assertEqual(set(august.from_account), {f"BankAccount:{self.bo.bank_accounts[0].unique_id}"})
        self.assertAlmostEqual(june.amount.sum(), (before + 6_000.0) / 12, places=4)
        self.assertAlmostEqual(august.amount.sum(), (before * 2.0 + 12_000.0) / 12, places=4)
        self._run_to(2028, 1)
        self.assertAlmostEqual(self.ann.spending.base, before * 2.0 * (1 + ZYD_INFLATION / 100), places=6)
        self.assertAlmostEqual(self.bo.spending.base, 12_000.0, places=6)

    def test_the_local_job_ends_and_the_remote_job_is_paid_in_zyd(self):
        self._run()
        local = self.model.registries.jobs.get_items(self.ann)[0]
        remote = self.model.registries.jobs.get_items(self.bo)[0]
        self.assertTrue(local.retired)
        self.assertFalse(remote.retired)
        self.assertEqual(remote.remote_from, ("ZY",))
        (ended,) = [e for e in self._move_events(self.ann) if e.kind == EventKind.JOB_ENDED_BY_MOVE]
        self.assertEqual((ended.cause, ended.details["country"]), ("ZZ Local", "ZZ"))
        frame = self.model.ledger.to_frame()
        wages = frame[frame.kind == "wage"]
        local_pay = wages[wages.source == "ZZ Local"]
        self.assertEqual(int((local_pay.year * 100 + local_pay.month).max()), 202707)  # July's pay is kept
        # Bo's pay: 4,000 ZZD into the job's payroll account, 8,000 ZYD into his bank, every month of the run.
        clearing = f"Payroll:{remote.unique_id}"
        remote_pay = wages[wages.source == "ZZ Remote"]
        self.assertEqual(len(remote_pay), 36)
        self.assertEqual(set(remote_pay.to_account), {clearing})
        self.assertEqual(set(remote_pay.currency), {"ZZD"})
        self.assertTrue(all(abs(remote_pay.amount - 4_000.0) < 1e-6))
        bank = self.bo.primary_bank_account
        arrived = frame[(frame.from_account == "FX:ZYD") & (frame.to_account == f"BankAccount:{bank.unique_id}")]
        after = arrived[(arrived.year == 2027) & (arrived.month == 8)]
        self.assertEqual(list(after.currency), ["ZYD"])
        self.assertAlmostEqual(after.amount.sum(), 8_000.0, places=6)

    def test_contributions_to_a_residence_kind_stop(self):
        self._run()
        tfsa = next(a for a in self.model.agents if isinstance(a, RegisteredAccount))
        self.assertEqual(self.ann.contribution_plans, ())
        self.assertAlmostEqual(tfsa.balance, 3_000.0 + 1_500.0, places=6)
        (stopped,) = [e for e in self._move_events(self.ann) if e.kind == EventKind.CONTRIBUTION_STOPPED]
        self.assertEqual((stopped.cause, stopped.details["account_kind"]), ("not resident in ZZ", "zz_tfsa"))
        self.assertEqual(stopped.account, f"RegisteredAccount:{tfsa.unique_id}")
        frame = self.model.ledger.to_frame()
        into = frame[(frame.to_account == f"RegisteredAccount:{tfsa.unique_id}") & (frame.kind == "contribution")]
        self.assertEqual(int((into.year * 100 + into.month).max()), 202706)

    def test_the_health_system_and_mortality_table_switch(self):
        self._run_to(2027, 7)
        self.assertIs(active_health_system(self.ann), ZZ_HEALTH_SYSTEM)
        self.assertAlmostEqual(self.ann.annual_mortality_chance(), ZZ_MORTALITY_Q / 2)
        self.assertAlmostEqual(self.bo.annual_mortality_chance(), ZZ_MORTALITY_Q)
        self._run_to(2027, 8)
        self.assertIsInstance(active_health_system(self.ann), NoHealthSystem)
        self.assertEqual(active_health_system(self.bo).country, "ZY")
        self.assertEqual((self.ann.annual_mortality_chance(), self.bo.annual_mortality_chance()), (0.0, 0.0))
        (table,) = [e for e in self._move_events(self.bo) if e.kind == EventKind.MORTALITY_TABLE_SWITCHED]
        self.assertIsNone(table.details["table"])
        self.assertIn("Whyland has no mortality table", table.message)

    def test_strict_checks_hold_with_conservation_in_each_currency(self):
        self._run()  # checks="strict" raises at the end of a year with a violation
        self.assertEqual(self.model.invariant_violations, [])
        self.assertEqual(set(self.model.currencies), {"USD", "ZZD", "ZYD"})
        assert_conservation(self.model, monthly=True)


class TestMoveMechanics(unittest.TestCase):
    """``Person.move`` through the Python API."""

    def setUp(self):
        register_stub_countries(self)
        self.model = LifeModel(start_year=2026, end_year=2028, seed=1, config=_config())

    def _person(self, name="Ann", country="ZZ", spending=12_000.0, **kwargs) -> Person:
        return Person(
            Family(self.model),
            name,
            40,
            65,
            Spending(self.model, base_annual=spending),
            country=country,
            gender=GenderAtBirth.FEMALE,
            **kwargs,
        )

    def _step_to(self, year: int, month: int) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (self.model.year, self.model.month) < (year, month):
                self.model.step()

    def test_the_steps_run_in_order(self):
        person = self._person()
        BankAccount(person, company="ZZ Bank", balance=10_000.0, interest_pct=0.0)
        tfsa = RegisteredAccount(person, ZZ_TFSA, growth_pct=0.0)
        person.add_contribution_plan(ContributionPlan(tfsa, amount_annual=1_200.0, source="bank"))
        Job(person, company="Co", salary=Salary(self.model, base_annual=12_000))
        calls: list = []
        real_kind, real_switch = AccountKind.on_owner_moved, health_system.switch_health_system
        real_restate, real_retire = Spending.restate, Job.retire

        def record(name, real):
            def wrapper(*args, **kwargs):
                calls.append(name)
                return real(*args, **kwargs)

            return wrapper

        with (
            mock.patch.object(
                ZZTaxSystem, "on_emigrate", autospec=True, side_effect=lambda *a: calls.append("emigrate")
            ),
            mock.patch.object(
                ZYTaxSystem, "on_immigrate", autospec=True, side_effect=lambda *a: calls.append("immigrate")
            ),
            mock.patch.object(AccountKind, "on_owner_moved", record("account kinds", real_kind)),
            mock.patch.object(health_system, "switch_health_system", record("health", real_switch)),
            mock.patch.object(Spending, "restate", record("spending", real_restate)),
            mock.patch.object(Job, "retire", record("jobs", real_retire)),
        ):
            self._step_to(2026, 4)
            person.move(Jurisdiction("ZY"), (2026, 4))
        self.assertEqual(calls, ["emigrate", "immigrate", "account kinds", "health", "spending", "jobs"])
        with self.assertRaisesRegex(ValueError, "current month"):
            person.move(Jurisdiction("ZZ"), (2026, 5))

    def test_a_move_within_a_country_changes_only_the_residence(self):
        person = self._person(country="US", state="CA")
        Job(person, company="Co", salary=Salary(self.model, base_annual=12_000))
        events = len(self.model.event_log.list)
        person.move("TX")
        self.assertEqual(person.state, "TX")
        self.assertEqual(len(self.model.event_log.list), events)
        self.assertEqual(person.spending.currency, "USD")
        self.assertFalse(person.jobs[0].retired)

    def test_new_spending_replaces_the_budget(self):
        person = self._person(spending=24_000.0)
        self._step_to(2026, 7)
        person.move(Jurisdiction("ZY"), new_spending=SpendingBudget(30_000.0, growth_pct=None))
        self.assertEqual(person.spending.currency, "ZYD")
        self.assertEqual(person.spending.base, 30_000.0)
        (event,) = self.model.event_log.of_kind(EventKind.SPENDING_REPLACED)
        self.assertEqual((event.amount, event.details["old_base"]), (30_000.0, 24_000.0))
        self._step_to(2027, 1)
        self.assertAlmostEqual(person.spending.base, 30_000.0 * (1 + ZYD_INFLATION / 100), places=6)

    def test_public_coverage_follows_the_move(self):
        person = self._person()
        BankAccount(person, company="ZZ Bank", balance=10_000.0, interest_pct=0.0)
        coverage = PublicHealthCoverage(person)
        self._step_to(2026, 4)
        in_dollars = 3 * ZZ_HEALTH_PREMIUM / 12 / 4
        self.assertAlmostEqual(coverage.stat_medical_costs, in_dollars, places=6)
        person.move(Jurisdiction("ZY"))
        self._step_to(2026, 8)
        self.assertAlmostEqual(coverage.stat_medical_costs, in_dollars, places=6)
        (switched,) = self.model.event_log.of_kind(EventKind.HEALTH_SYSTEM_SWITCHED)
        self.assertEqual((switched.details["from_country"], switched.details["to_country"]), ("ZZ", "ZY"))

    def test_a_move_in_re_figures_a_residence_room(self):
        person = self._person(country="ZY")
        tfsa = RegisteredAccount(person, ZZ_TFSA, growth_pct=0.0)
        self.assertEqual(tfsa.remaining_contribution_room(), 0.0)  # not resident in ZZ in 2026 (as declared)
        self._step_to(2026, 6)
        person.move(Jurisdiction("ZZ"))
        self.assertEqual(tfsa.remaining_contribution_room(), ZZ_TFSA_ANNUAL)
        # An earned-income room does not read the residence: unchanged by the move.
        rrsp = RegisteredAccount(person, ZY_RRSP, growth_pct=0.0)
        room = rrsp.remaining_contribution_room()
        self._step_to(2026, 8)
        person.move(Jurisdiction("ZY"))
        self.assertEqual(rrsp.remaining_contribution_room(), room)
        self.assertEqual(tfsa.remaining_contribution_room(), ZZ_TFSA_ANNUAL)  # 2026 still has months in ZZ


class TestMoveValidation(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self, fragments=True)

    def _codes(self, text: str, config=None) -> list[str]:
        return [f.code for f in validate_spec(loads(text), config=config or _config()) if f.level == "error"]

    def test_a_move_into_a_country_without_a_pack_is_an_error(self):
        self.assertIn("unknown_country", self._codes(SPEC.replace("country: ZY}", "country: QQ}")))

    def test_missing_rate_and_series_are_errors(self):
        codes = self._codes(SPEC, config=stub_fx_config({"USD/ZZD": (4.0, {})}))
        self.assertIn("missing_fx_pair", codes)
        self.assertIn("missing_spending_series", codes)
        # A pair from each currency to the reporting one (USD) converts the budget through it.
        codes = self._codes(SPEC, config=stub_fx_config({"USD/ZZD": (4.0, {}), "USD/ZYD": (8.0, {})}))
        self.assertNotIn("missing_fx_pair", codes)
        self.assertIn("missing_spending_series", codes)

    def test_new_spending_replaces_the_warning_and_needs_a_country_change(self):
        replaced = SPEC.replace("country: ZY}", "country: ZY, new_spending: {amount_annual: 40000}}")
        found = validate_spec(loads(replaced), config=_config())
        self.assertEqual([f.message.split("'")[0] for f in found if f.code == "spending_converted_on_move"], ["Bo"])
        same = SPEC.replace("country: ZY}", "country: ZZ, new_spending: {amount_annual: 40000}}")
        self.assertIn("new_spending_without_country_change", self._codes(same))

    def test_remote_from_names_known_countries(self):
        self.assertIn("unknown_country", self._codes(SPEC.replace("remote_from: [ZY]", "remote_from: [QQ]")))

    def test_spouses_apart_is_still_a_known_limitation(self):
        found = validate_spec(loads(SPEC), config=_config())
        self.assertNotIn("spouses_in_different_countries", [f.code for f in found])  # the move takes Bo along
        separated = SPEC.replace(
            "    residency: [{country: ZZ}]\n    citizenship: [ZZ]\n    spending: {amount_annual: 6000",
            "    residency: [{country: ZY}]\n    citizenship: [ZZ]\n    spending: {amount_annual: 6000",
        )
        found = [
            f for f in validate_spec(loads(separated), config=_config()) if f.code == "spouses_in_different_countries"
        ]
        self.assertEqual(len(found), 1)
        self.assertIn("known limitation", found[0].message)
        self.assertIn("not a mistake in the spec", found[0].message)

    def test_the_new_fields_stay_out_of_the_dump_when_unset(self):
        spec = loads(SPEC)
        dumped = spec.model_dump()
        self.assertNotIn("new_spending", dumped["events"][0])
        self.assertNotIn("remote_from", dumped["people"][0]["jobs"][0])
        self.assertEqual(dumped["people"][1]["jobs"][0]["remote_from"], ["ZY"])


if __name__ == "__main__":
    unittest.main()
