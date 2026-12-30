# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A ``max`` 401(k) election made in the middle of a year defers the year's remaining 402(g) room over the year's
remaining paychecks, as a ``max`` IRA or HSA plan spreads its remaining room over the remaining months; the job's
402(g) room check still stops it at the limit, and pay still caps it. In January the election is the year's limit
over the year's pay. Dollar amounts use the frozen fixture config: a 20,000 limit (no catch-up at 40)."""

import copy
import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..spec import HouseholdSpec, build_model
from ..work.job import Job, Salary
from .spec_helpers import fixture_config, minimal


def _worker(salary=120_000, *, job_start=None):
    model = LifeModel(start_year=2026, end_year=2026, config=fixture_config(), checks="strict")
    person = Person(Family(model), "Pat", age=40, retirement_age=65, spending=Spending(model, 0))
    BankAccount(person, company="Bank", balance=50_000, interest_pct=0)
    kwargs = {"start_year": job_start} if job_start is not None else {}
    job = Job(person, company="Co", role="Analyst", salary=Salary(model, base_annual=salary, bonus_pct=0), **kwargs)
    account = Job401kAccount(job, pretax_contrib_pct=0, growth_pct=0)
    return model, person, account


def _deferred(model, year=2026) -> float:
    return sum(
        e.amount
        for e in model.ledger.entries
        if e.year == year and e.kind == "contribution" and (e.cause or "").startswith("pre-tax 401k")
    )


class TestMaxElectionMidYear(unittest.TestCase):
    def test_january_max_is_unchanged(self):
        model, person, account = _worker()
        person.add_contribution_plan(ContributionPlan(account, amount_annual="max", source="payroll"))
        self.assertAlmostEqual(account.pretax_contrib_percent, 16.67)  # 20,000 / 120,000, rounded up
        model.run()
        self.assertAlmostEqual(_deferred(model), 20_000, places=2)

    def test_a_july_start_fills_the_remaining_room(self):
        model, person, account = _worker()
        person.add_contribution_plan(ContributionPlan(account, amount_annual="max", source="payroll", start="2026-07"))
        model.run()
        # Six paychecks of 10,000: 20,000 of room over 60,000 of pay.
        self.assertAlmostEqual(_deferred(model), 20_000, places=2)
        self.assertEqual(check_model(model), [])

    def test_a_switch_to_max_after_deferring_fills_what_is_left(self):
        model, person, account = _worker()
        plan = ContributionPlan(account, pct_of_pay=5, source="payroll")
        person.add_contribution_plan(plan)
        for _ in range(6):
            model.step()  # January to June at 5%: 3,000 deferred
        plan.set_amount("max")
        # 17,000 left over the six remaining paychecks of 10,000: 28.34%.
        self.assertAlmostEqual(account.pretax_contrib_percent, 28.34)
        while not model.is_finished:
            model.step()
        self.assertAlmostEqual(_deferred(model), 20_000, places=2)

    def test_pay_still_caps_the_deferral(self):
        model, person, account = _worker(salary=24_000)
        person.add_contribution_plan(ContributionPlan(account, amount_annual="max", source="payroll", start="2026-10"))
        model.run()
        # Three paychecks of 2,000 cannot defer the 20,000 room: the election is 100% of pay.
        self.assertAlmostEqual(_deferred(model), 6_000, places=2)

    def test_a_job_starting_mid_year_fills_the_room_from_its_first_paycheck(self):
        model, person, account = _worker(job_start="2026-07")
        person.add_contribution_plan(ContributionPlan(account, amount_annual="max", source="payroll"))
        model.run()
        self.assertAlmostEqual(_deferred(model), 20_000, places=2)

    def test_the_dated_event_fills_the_remaining_room(self):
        data = minimal(
            jobs=[{"id": "job", "company": "Co", "salary_annual": 120000, "raise_pct": 0}],
            accounts=[{"kind": "bank", "balance": 20000}, {"kind": "401k", "id": "k", "job": "job"}],
        )
        data["meta"]["end_year"] = 2026
        data["events"] = [
            {
                "action": "change_contribution",
                "person": "alex",
                "account": "k",
                "max_out": True,
                "at": {"year": 2026, "month": 7},
            }
        ]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), config=fixture_config())
        model.run()
        self.assertAlmostEqual(_deferred(model), 20_000, places=2)


if __name__ == "__main__":
    unittest.main()
