# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Everybody's bills are paid by one payment unit, also when an election to pay apart ties only one spouse to its country."""

import unittest
import warnings
from collections import Counter

import yaml

from ..account.bank import BankAccount
from ..api import build
from ..config.financial_config import FinancialConfig
from ..countries.us.tax.federal import FilingStatus
from ..invariants import check_model
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from .stub_countries import ZYTaxSystem, ZZTaxSystem, register_stub_countries, stub_fx_config
from .test_ca_us_citizen_december_sale import ACCEPTED
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN, couple


def household(names: str, *, separate: bool = False, shared=None):
    """A family of U.S. residents, the first two of them married."""
    model = LifeModel(start_year=2026, end_year=2026, config=FinancialConfig(), checks="strict")
    family = Family(model, shared_waterfall=shared)
    people = [Person(family, name, 50, 65, Spending(model, base_annual=12000), state="TX") for name in names.split()]
    for person in people:
        BankAccount(person, company="Community Bank", balance=50000, interest_pct=0)
    if len(people) > 1:
        people[0].get_married(people[1])
    if separate:
        people[0].filing_status = people[1].filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
    return model, family, people


def grouped(family: Family) -> "list[list[str]]":
    return [[member.name for member in unit.members] for unit in PaymentUnit.build(family)]


class TestGrouping(unittest.TestCase):
    def test_a_us_couple(self):
        for separate, expected in ((False, [["Pat", "Robin"]]), (True, [["Pat"], ["Robin"]])):
            model, family, people = household("Pat Robin", separate=separate)
            self.assertEqual(grouped(family), expected)
            model.run()
            self.assertAlmostEqual(sum(p.bank_accounts[0].balance for p in people), 100000 - 24000, places=2)

    def test_an_election_of_either_spouse(self):
        """The two get the same answer, whoever is asked."""
        for one in (0, 1):
            _, family, people = household("Pat Robin")
            people[one].filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
            self.assertEqual({family.shares_waterfall(person) for person in people}, {False})
            self.assertEqual(grouped(family), [["Pat"], ["Robin"]])

    def test_three_adults(self):
        for separate, expected in (
            (False, [["Pat", "Robin"], ["Sam"]]),
            (True, [["Pat"], ["Robin"], ["Sam"]]),
        ):
            model, family, people = household("Pat Robin Sam", separate=separate)
            self.assertEqual(grouped(family), expected)
            model.run()
            self.assertAlmostEqual(sum(p.bank_accounts[0].balance for p in people), 150000 - 36000, places=2)

    def test_a_couple_of_a_country_that_pools(self):
        register_stub_countries(self, zy=ZYTaxSystem())
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=stub_fx_config())
        family = Family(model)
        ann = Person(family, "Ann", 70, 65, Spending(model, base_annual=12000), country="ZY")
        bob = Person(family, "Bob", 70, 65, Spending(model, base_annual=12000), country="ZY")
        ann.get_married(bob)
        BankAccount(ann, company="ZY Bank", balance=50000, interest_pct=0.0, currency="ZYD")
        self.assertEqual(grouped(family), [["Ann", "Bob"]])
        model.run()
        self.assertEqual(model.paid_together[(2026, 1)], [(ann.unique_id, bob.unique_id)])

    def test_only_the_countries_of_the_model_are_asked(self):
        class Asked(ZZTaxSystem):
            def pays_separately(self, person, year):
                raise AssertionError("asked about a household without a tie to ZZ")

        register_stub_countries(self, zz=Asked())
        _, family, _ = household("Pat Robin")
        self.assertEqual(grouped(family), [["Pat", "Robin"]])


class TestTheRules(unittest.TestCase):
    def one_sided(self):
        """A family whose rule answers differently for the two spouses."""

        class OneSided(Family):
            def shares_waterfall(self, member):
                return member.name != "Pat"

        model = LifeModel(start_year=2026, end_year=2026, config=FinancialConfig())
        family = OneSided(model)
        pat, robin = (Person(family, name, 50, 65, Spending(model, 0), state="TX") for name in ("Pat", "Robin"))
        pat.get_married(robin)
        return family

    def test_nobody_is_grouped_twice(self):
        with self.assertRaisesRegex(AssertionError, "one payment unit: Pat in two"):
            PaymentUnit.build(self.one_sided())

    def test_the_checker_reports_who_was_paid_for_twice_or_never(self):
        model, _, (pat, robin) = household("Pat Robin")
        model.run()
        self.assertEqual(check_model(model), [])
        model.paid_together[(2026, 5)] = [(pat.unique_id,), (robin.unique_id, pat.unique_id)]
        model.paid_together[(2026, 7)] = [(pat.unique_id,)]
        found = [(v.month, v.message) for v in check_model(model, only=["one_payment_unit"])]
        self.assertEqual(
            found, [(5, "Pat's bills were paid by 2 payment units"), (7, "Robin's bills were paid by no payment units")]
        )

    def test_somebody_who_dies_and_somebody_who_joins(self):
        model, family, (_, robin) = household("Pat Robin")
        model.checks = "off"  # (Sam's cash comes from nowhere)
        for month in range(1, 13):
            if month == 4:
                sam = Person(family, "Sam", 30, 65, Spending(model, base_annual=1200), state="TX")
                BankAccount(sam, company="Community Bank", balance=5000, interest_pct=0)
            if month == 7:
                robin.die()
            model.step()
        self.assertEqual(check_model(model, only=["one_payment_unit"]), [])


class TestACitizenInCanadaWhoFilesSeparately(unittest.TestCase):
    """The spouse has no U.S. tie, so the election is about one of the two."""

    def results(self, *people: dict) -> dict:
        spec = couple(*people)
        for person in spec["people"]:
            person["spending"]["amount_annual"] = 24000
            person["accounts"][0]["balance"] = 100000
        citizen = next(p for p in spec["people"] if "US" in p["citizenship"])
        citizen["jobs"] = [{"id": "job", "company": "Example Analytics", "salary_annual": 200000}]
        citizen["housing"] = [
            {"kind": "rental", "id": "flat", "name": "Flat", "rent_monthly": 1500, "rent_growth_pct": 0}
        ]
        spec["tax_elections"] = [{"election": "married_filing_separately", "person": citizen["id"]}]
        spec["meta"]["accepted_warnings"] = sorted({*spec["meta"]["accepted_warnings"], *ACCEPTED, "zero_growth"})
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build(yaml.safe_dump(spec), seed=1, checks="strict")
            model.run()
        paid: Counter = Counter()
        for entry in model.ledger.entries:
            paid[entry.kind] += entry.amount
        return {
            "units": len(next(iter(model.paid_together.values()))),
            "spending": round(paid[FlowKind.SPENDING.value], 2),
            "tax": round(paid[FlowKind.TAX.value], 2),
            "net worth": round(model.balance_sheets[2026].closing.net_worth, 2),
        }

    def test_in_either_order(self):
        first, second = self.results(BOTH, CANADIAN), self.results(CANADIAN, BOTH)
        self.assertEqual(first, second)
        self.assertEqual((first["units"], first["spending"]), (2, 48000))


if __name__ == "__main__":
    unittest.main()
