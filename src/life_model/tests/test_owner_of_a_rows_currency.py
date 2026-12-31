# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Every row of the agent frame with money in it takes its currency from the agent itself, or from its job or person.
None falls through to the reporting currency because nobody can say what it is in."""

import importlib
import pkgutil
import unittest

import life_model

from .. import api
from ..base_classes import FinancialAccount
from ..debt.base import Debt
from ..model import LifeModel, LifeModelAgent, MoneyStat
from ..spec import EXAMPLES, to_data
from .ontario_households import quiet_run

#: The money columns of the frame that are no stat, and the attribute each is read from.
SNAPSHOTS = {"Salary": "base_salary", "Spending Base": "base_spending"}
STATS = {stat.name: stat.title for stat in LifeModel.STATS if isinstance(stat, MoneyStat)}


def _in_canadian_dollars(name: str, extras: bool = False) -> dict:
    """Two years of an example, whose money is all in U.S. dollars, reported in Canadian ones."""
    data = to_data(api.example_spec(name))
    data["meta"].update(reporting_currency="CAD", end_year=data["meta"]["start_year"] + 1)
    data["economy"] = {
        "inflation_pct": 2,
        "currencies": {"USD": {"inflation_pct": 2}},
        "fx": {"pairs": {"USD/CAD": {"mode": "fixed", "rate": 1.4}}},
    }
    if extras:
        john = data["people"][0]
        john["accounts"] += [
            {"kind": "trust", "trust_type": "revocable", "beneficiaries": ["jane"], "balance": 10000},
            {"kind": "annuity", "annuity_type": "fixed", "balance": 30000, "interest_pct": 3, "payout_start_age": 70},
        ]
        john["jobs"][0].update(
            stock_plan={"existing_grants": [{"grant_year": 2025, "value": 40000, "vesting_schedule_pct": [50, 50]}]},
            espp={"contribution_pct": 5},
        )
    return data


def _subclasses(cls) -> set[type]:
    return {cls}.union(*(_subclasses(sub) for sub in cls.__subclasses__()))


class TestOwnerOfARowsCurrency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {name: quiet_run(_in_canadian_dollars(name), seed=1) for name in EXAMPLES}
        cls.results["extras"] = quiet_run(_in_canadian_dollars("married_homeowners", extras=True), seed=1)

    def test_a_salary_is_in_the_currency_of_its_job(self):
        frame = self.results["married_homeowners"].agent_frame
        salaries = frame[(frame["Type"] == "Salary") & (frame["Year"] == 2026)]
        self.assertEqual(sorted(salaries["Salary"]), [50_000, 65_000])
        self.assertEqual(set(salaries["Currency"]), {"USD"})

    def test_a_row_with_money_has_an_owner_of_its_currency(self):
        for name, result in self.results.items():
            model, frame = result._model, result.agent_frame
            agents = {agent.unique_id: agent for agent in model.agents}
            for row in frame.to_dict("records"):
                agent = agents.get(row["AgentID"])
                money = [
                    title for title in (*STATS.values(), *SNAPSHOTS) if row.get(title) and row[title] == row[title]
                ]
                if agent is not None and money:
                    with self.subTest(household=name, type=row["Type"], columns=money):
                        self.assertIsNotNone(model._own_stat_currency(agent))

    def test_every_type_with_a_money_column_is_covered(self):
        """A type with a money column keeps it in the reporting currency, is an account or a debt (which have a
        currency), or is in the households above with an owner of its currency."""
        for module in pkgutil.walk_packages(life_model.__path__, "life_model."):
            if ".tests" not in module.name and not module.name.endswith(("__main__", ".mcp")):
                importlib.import_module(module.name)
        seen = {}
        for result in self.results.values():
            for agent in result._model.agents:
                seen.setdefault(type(agent), result._model._own_stat_currency(agent))
        for kind in _subclasses(LifeModelAgent):
            has_money = kind.STATS_OWNED & set(STATS) or any(hasattr(kind, name) for name in SNAPSHOTS.values())
            if ".tests." in kind.__module__ or not has_money:
                continue
            if kind.STATS_IN_REPORTING_CURRENCY or issubclass(kind, (FinancialAccount, Debt)):
                continue
            with self.subTest(type=kind.__name__):
                self.assertIsNotNone(seen.get(kind))


if __name__ == "__main__":
    unittest.main()
