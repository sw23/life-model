# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which of the countries a model involves make it one of several currencies: those that may tax or hold money. The citizenship of
a country that does not tax its citizens abroad is no reason to."""

import json
import tempfile
import unittest
from pathlib import Path

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.ca.features import CountryFeatureMissing
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config


def rates(fx: "dict[str, float]") -> FinancialConfig:
    return stub_fx_config({pair: (rate, {}) for pair, rate in fx.items()})


def household(citizenships: "list[str] | None" = None, *, config=None, work: str | None = None, country="US") -> Person:
    """Pat, who lives in ``country`` and works in ``work``, or where they live."""
    model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=config)
    place = {"state": "TX"} if country == "US" else {"country": country}
    budget = Spending(model, base_annual=40000)
    pat = Person(Family(model), "Pat", 40, 65, spending=budget, citizenships=citizenships, **place)
    BankAccount(pat, company="Community Bank", balance=50000)
    there = {} if work is None else {"jurisdiction": work}
    Job(pat, company="Example Analytics", role="Engineer", salary=Salary(model, base_annual=90000), **there)
    return pat


def written(model: LifeModel) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "result.json"
        model.run().to_json(path)
        return json.loads(path.read_text())


class TestACitizenship(unittest.TestCase):
    def test_of_a_country_that_does_not_tax_its_citizens_abroad(self):
        """A U.S. resident with nothing in Canada has the output of any other."""
        plain = written(household().model)
        for held in (["US"], ["US", "CA"], ["CA"]):
            with self.subTest(held):
                pat = household(held)
                self.assertEqual(written(pat.model), plain)
                self.assertFalse(pat.model.multi_currency)
                self.assertEqual(set(pat.model.countries), {"US", *held})

    def test_of_a_country_that_taxes_them(self):
        """A U.S. citizen who lives in ZZ files in U.S. dollars too."""
        register_stub_countries(self)
        self.assertEqual(set(household(["ZZ", "US"], country="ZZ").model.currencies), {"USD", "ZZD"})

    def test_a_move_there(self):
        """A citizen who goes to live there has its currency from then on."""
        register_stub_countries(self)
        pat = household(["US", "ZZ"], config=stub_fx_config())
        self.assertEqual(list(pat.model.currencies), ["USD"])
        pat.move_to(Jurisdiction("ZZ"))
        self.assertEqual(list(pat.model.currencies), ["USD", "ZZD"])


class TestAUSResidentWithSomethingElsewhere(unittest.TestCase):
    def check_ran(self, pat: Person, currency: str) -> None:
        model = pat.model
        self.assertTrue(model.multi_currency)
        self.assertEqual(list(model.currencies), ["USD", currency])
        model.run()
        self.assertEqual(model.invariant_violations, [])

    def test_only_an_account(self):
        register_stub_countries(self)
        for country, currency, rate in (("CA", "CAD", 1.4), ("ZZ", "ZZD", 4.0)):
            with self.subTest(country):
                pat = household(config=rates({f"USD/{currency}": rate}))
                BankAccount(pat, company="Credit Union", balance=10000, jurisdiction=country)
                self.check_ran(pat, currency)

    def test_only_an_account_there_in_us_dollars(self):
        """Its country may tax what it pays, in its own currency."""
        register_stub_countries(self)
        pat = household(config=stub_fx_config())
        BankAccount(pat, company="Credit Union", balance=10000, jurisdiction="ZZ", currency="USD")
        self.check_ran(pat, "ZZD")

    def test_only_a_job(self):
        register_stub_countries(self)
        self.check_ran(household(config=stub_fx_config(), work="ZZ"), "ZZD")

    def test_only_a_job_in_canada(self):
        """The pay is in Canadian dollars. Canada's return for somebody who lives elsewhere is not filled in yet."""
        model = household(config=rates({"USD/CAD": 1.4}), work="CA").model
        self.assertEqual(list(model.currencies), ["USD", "CAD"])
        with self.assertRaises(CountryFeatureMissing):
            model.run()


if __name__ == "__main__":
    unittest.main()
