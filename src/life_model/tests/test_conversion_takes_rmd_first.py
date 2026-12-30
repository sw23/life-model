# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Roth conversion from a traditional IRA that owes a required minimum distribution this year takes what the year's
distribution still lacks first: distributed (ordinary income, to the bank), not converted (a required distribution
cannot be converted, Treas. Reg. §1.408A-4 Q&A-6; the year's first distributions are its required one, §1.402(c)-2
Q&A-7). Only the rest converts. The dated spec event and a standing policy convert through the same function."""

import copy
import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import HouseholdSpec, build_model
from ..tax.income import IncomeType


def _retiree(balance=192_000.0):
    model = LifeModel(start_year=2026, end_year=2026, checks="strict")
    lee = Person(Family(model), "Lee", age=77, retirement_age=65, spending=Spending(model, 0))
    BankAccount(lee, company="Bank", balance=10_000, interest_pct=0)
    ira = TraditionalIRA(lee, balance=balance, growth_pct=0)
    roth = RothIRA(lee, growth_pct=0)
    return model, lee, ira, roth


def _rmds(model) -> float:
    return sum(e.amount for e in model.ledger.entries if e.kind == "rmd")


class TestConversionAfterTheDistribution(unittest.TestCase):
    def test_converting_everything_in_march_pays_the_distribution_first(self):
        model, lee, ira, roth = _retiree()
        model.step()
        model.step()  # January and February: two twelfths of the year's distribution
        minimum = ira.rmd_for_year
        self.assertGreater(minimum, 0)
        converted = convert_to_roth(lee, 192_000)
        self.assertAlmostEqual(converted, 192_000 - minimum, places=6)
        self.assertAlmostEqual(_rmds(model), minimum, places=6)
        self.assertAlmostEqual(ira.balance, 0.0, places=6)
        self.assertAlmostEqual(roth.balance, 192_000 - minimum, places=6)
        model.run()  # strict: the rmd_minimum invariant holds
        self.assertAlmostEqual(_rmds(model), minimum, places=6)
        self.assertEqual(check_model(model), [])

    def test_a_partial_conversion_leaves_nothing_more_to_pay_later(self):
        model, lee, ira, _ = _retiree()
        model.step()
        minimum = ira.rmd_for_year
        convert_to_roth(lee, 50_000)
        model.run()
        # The year's distributions are its minimum exactly: none of the later twelfths is paid twice.
        self.assertAlmostEqual(_rmds(model), minimum, places=6)
        self.assertAlmostEqual(ira.balance, 192_000 - minimum - 50_000, places=6)
        self.assertEqual(check_model(model), [])

    def test_the_distribution_is_income_and_the_conversion_is_too(self):
        model, lee, ira, _ = _retiree()
        model.step()
        minimum = ira.rmd_for_year
        convert_to_roth(lee, 100_000)
        sources = {}
        for entry in lee.income.legacy_entries():
            if entry.income_type == IncomeType.PRETAX_DISTRIBUTION:
                sources[entry.source] = sources.get(entry.source, 0.0) + entry.amount
        self.assertAlmostEqual(sources["rmd"], minimum, places=6)
        self.assertAlmostEqual(sources["roth_conversion"], 100_000, places=6)

    def test_no_distribution_due_converts_as_before(self):
        model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        sam = Person(Family(model), "Sam", age=60, retirement_age=65, spending=Spending(model, 0))
        BankAccount(sam, company="Bank", balance=10_000, interest_pct=0)
        TraditionalIRA(sam, balance=100_000, growth_pct=0)
        model.step()
        self.assertEqual(convert_to_roth(sam, 100_000), 100_000)
        self.assertEqual(_rmds(model), 0)


class TestDatedEvent(unittest.TestCase):
    def test_the_spec_event_passes_the_rmd_minimum_check(self):
        person = {
            "id": "lee",
            "name": "Lee",
            "age": 77,
            "birth": "1948-06",
            "retirement_age": 65,
            "spending": {"amount_annual": 20000},
            "accounts": [
                {"kind": "bank", "balance": 30000},
                {"kind": "traditional_ira", "id": "ira", "balance": 192000, "growth_pct": 0},
            ],
        }
        data = {
            "meta": {"name": "conversion", "start_year": 2026, "end_year": 2026},
            "people": [person],
            "events": [
                {"action": "convert_to_roth", "person": "lee", "amount": 192000, "at": {"year": 2026, "month": 3}}
            ],
        }
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), check=False)
        model.checks = "strict"
        model.run()
        self.assertEqual(check_model(model), [])
        ira = model.household.items["ira"]
        self.assertAlmostEqual(ira.stat_required_min_distrib, ira.rmd_for_year, places=6)


if __name__ == "__main__":
    unittest.main()
