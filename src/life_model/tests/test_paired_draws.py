# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Seeded runs of one household that differ only in a decision meet the same random draws.

A stochastic economy and stochastic mortality draw from the model's main stream; a job's ranged bonus draws its
yearly payout multiplier from its own stream, so retiring at another age (fewer bonus years) or sizing a maximum
401(k) deferral from the year's bonus (an earlier read) changes no economy or mortality draw.
"""

import copy
import unittest
import warnings

from .. import api
from ..account.bank import BankAccount
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Bonus, Job, Salary


def _household(*, retirement_age: float = 65, max_deferral: bool = False) -> dict:
    """One person aged 50 with a ranged bonus, a 401(k) and stochastic mortality."""
    person = {
        "id": "alex",
        "name": "Alex",
        "age": 50,
        "birth": "1975-03",
        "retirement_age": retirement_age,
        "mortality": "stochastic",
        "spending": {"amount_annual": 40000, "growth_pct": "economy"},
        "jobs": [
            {
                "id": "alex_job",
                "company": "Example Co",
                "salary_annual": 90000,
                "raise_pct": "economy",
                "bonus_pct": 10,
                "bonus_range_pct": [50, 150],
            }
        ],
        "accounts": [
            {"kind": "bank", "balance": 30000},
            {"kind": "401k", "id": "alex_401k", "job": "alex_job", "pretax_balance": 50000, "pretax_contrib_pct": 6},
        ],
        "public_pensions": [{"program": "social_security", "claim_age": 67, "assumed_career_start_age": 22}],
    }
    if max_deferral:
        person = copy.deepcopy(person)
        person["accounts"][1]["pretax_contrib_pct"] = 0
        person["contribution_plans"] = [
            {"account": "alex_401k", "max_out": True, "source": "payroll", "bucket": "pretax"}
        ]
    return {
        "spec_version": 2,
        "meta": {
            "name": "Synthetic",
            "start_year": 2026,
            "end_year": 2085,
            "default_state": "TX",
            "accepted_warnings": ["cash_not_invested", "no_health_coverage", "no_end_of_life_costs"],
        },
        "people": [person],
    }


def _draws(spec: dict, seed: int) -> tuple[dict, list, float]:
    """The realized economy by year, the deaths ``(name, year, month)`` and the total bonus paid."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = api.build(api.prepare_spec(spec, scenario="stochastic"), seed=seed, checks="off", collect_data=False)
        model.run()
    economy = {year: dict(rates) for year, rates in model.economy.series().rates_by_year.items()}
    deaths = [(e.person_name, e.year, e.month) for e in model.event_log.list if e.kind == EventKind.DIED]
    bonus = sum(e.amount for e in model.ledger if e.kind == "bonus")
    return economy, deaths, bonus


class TestRangedBonusKeepsDrawsPaired(unittest.TestCase):
    SEEDS = (1, 2, 3)

    def assert_paired(self, changed: dict) -> None:
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                base_economy, base_deaths, base_bonus = _draws(_household(), seed)
                economy, deaths, bonus = _draws(changed, seed)
                self.assertTrue(base_deaths, "pick a seed with a death in the run")
                self.assertGreater(min(base_bonus, bonus), 0)
                years = sorted(set(base_economy) & set(economy))
                self.assertGreaterEqual(len(years), 20)
                self.assertEqual([economy[y] for y in years], [base_economy[y] for y in years])
                self.assertEqual(deaths, base_deaths)

    def test_another_retirement_age_meets_the_same_economy_and_deaths(self):
        self.assert_paired(_household(retirement_age=60))

    def test_a_maximum_deferral_meets_the_same_economy_and_deaths(self):
        self.assert_paired(_household(max_deferral=True))


def _bonus_paid(model, names=("Alex",), *, draws_before=0) -> list[float]:
    """Each named person's first-year ranged bonus, with ``draws_before`` draws taken from the main stream first."""
    family, people = Family(model), []
    for name in names:
        person = Person(family, name, age=40, retirement_age=67, spending=Spending(model, 0), state="TX")
        BankAccount(person, company="Bank", balance=0.0, interest_pct=0)
        salary = Salary(model, base_annual=100_000, bonus=Bonus(target_pct=20, range_pct=(50, 150)))
        Job(person, company="Example Analytics", salary=salary)
        people.append(person)
    for _ in range(draws_before):
        model.random.random()
    model.step_year()
    return [sum(e.amount for e in model.ledger if e.kind == "bonus" and e.agent_id == p.unique_id) for p in people]


class TestBonusStream(unittest.TestCase):
    def test_the_multiplier_does_not_depend_on_other_draws(self):
        quiet = _bonus_paid(LifeModel(start_year=2026, end_year=2026, seed=7))
        busy = _bonus_paid(LifeModel(start_year=2026, end_year=2026, seed=7), draws_before=5)
        self.assertEqual(quiet, busy)
        self.assertTrue(10_000 <= quiet[0] <= 30_000)
        self.assertNotEqual(quiet, _bonus_paid(LifeModel(start_year=2026, end_year=2026, seed=8)))

    def test_each_job_draws_its_own_multiplier(self):
        alex, sam = _bonus_paid(LifeModel(start_year=2026, end_year=2026, seed=7), ("Alex", "Sam"))
        self.assertNotEqual(alex, sam)
        (sam_alone,) = _bonus_paid(LifeModel(start_year=2026, end_year=2026, seed=7), ("Sam",))
        self.assertEqual(sam, sam_alone)


if __name__ == "__main__":
    unittest.main()
