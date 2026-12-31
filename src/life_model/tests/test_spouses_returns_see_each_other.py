# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple who pay separately both draw what December's taxes need before either return is figured, so a rule that goes by the
income of both spouses (a state's deduction) sees the whole year of each, whoever is built first."""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..countries import get_country
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.federal import FilingStatus
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType


class TestSpousesReturnsSeeEachOther(unittest.TestCase):
    def seen(self, first: str) -> dict:
        """Kim and Lee, 72, live on pensions that their spending uses up, and pay the year's tax from retirement accounts of
        their own; nothing is joint. For each, by name: what the spouse had drawn when the return was figured, and what
        they had drawn at the year's end."""
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict")
        family = Family(model)
        pensions = {"Kim": 44000, "Lee": 64000}
        people = {}
        for name in sorted(pensions, reverse=first == "Lee"):
            budget = Spending(model, base_annual=pensions[name])
            person = people[name] = Person(family, name, 70, 60, budget, state="NY")
            BankAccount(person, company="Bank", balance=1000, interest_pct=0)
            Pension(person, company="Plan", vesting_years=0, benefit_annual=pensions[name], start_age=60)
            TraditionalIRA(person, balance=400000, growth_pct=0)
        people["Kim"].get_married(people["Lee"])
        for person in people.values():
            person.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY

        def drawn(person) -> float:
            entries = person.income.entries
            return sum(e.amount for e in entries if e.income_type is IncomeType.PRETAX_DISTRIBUTION)

        found = {}
        system = type(get_country("US").tax_system)
        settle = system.settle

        def figured(this, unit, *args, **kwargs):
            for member in unit.members:
                found[member.name] = [drawn(member.spouse)]
            return settle(this, unit, *args, **kwargs)

        with mock.patch.object(system, "settle", figured), mock.patch.object(Person, "on_year_end", lambda _: None):
            model.run()
        for person in people.values():
            found[person.name].append(drawn(person.spouse))
        return found

    def test_each_return_is_figured_with_all_the_other_drew(self):
        for first in ("Kim", "Lee"):
            with self.subTest(first=first):
                for name, (then, whole) in self.seen(first).items():
                    self.assertGreater(whole, 1000, name)
                    self.assertAlmostEqual(then, whole, places=2, msg=name)

    def test_the_returns_are_settled_in_the_households_order(self):
        """The money is raised in an order of its own; the returns and their ledger entries keep the household's."""
        for first, second in (("Kim", "Lee"), ("Lee", "Kim")):
            self.assertEqual(list(self.seen(first)), [first, second])


if __name__ == "__main__":
    unittest.main()
