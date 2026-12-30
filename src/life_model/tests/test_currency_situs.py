# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Jurisdiction and currency on money holders, the spec's ``country`` / ``currency`` and income-entry
currencies."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..currency import UnknownCurrencyError
from ..debt.car_loan import CarLoan
from ..housing.home import Home, HomeExpenses, Mortgage
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind, account_label
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_model, spec_from_model, validate_spec
from ..spec import schema as s
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from .spec_helpers import minimal
from .stub_currency_household import stub_household
from .stub_residence import register_stubland

US_CA = Jurisdiction("US", "CA")


def _person(model: LifeModel, **kwargs) -> Person:
    return Person(Family(model), "Alex", 40, 65, Spending(model, 0), **kwargs)


def _codes(findings) -> list[str]:
    return [f.code for f in findings]


class TestAgentSitus(unittest.TestCase):
    def setUp(self):
        register_stubland(self)
        self.model = LifeModel(start_year=2026, end_year=2027)
        self.person = _person(self.model, state="CA")

    def test_defaults_follow_the_owners_residence(self):
        bank = BankAccount(self.person, company="B", balance=100)
        job = Job(self.person, company="Co", salary=Salary(self.model, base_annual=1000))
        ira = TraditionalIRA(self.person, balance=10)
        loan = CarLoan(self.person, original_amount=1000, term_years=2, rate_pct=5)
        for agent in (bank, job, ira, loan, self.person.spending):
            with self.subTest(agent=type(agent).__name__):
                self.assertEqual(agent.jurisdiction, US_CA)
                self.assertEqual(agent.currency, "USD")
        self.assertEqual(self.person.currency, "USD")
        self.assertEqual(self.model.currencies, {"USD": None})
        self.assertFalse(self.model.multi_currency)

    def test_an_explicit_currency_or_country(self):
        zzd = BankAccount(self.person, company="B", currency="ZZD")
        self.assertEqual((zzd.jurisdiction, zzd.currency), (US_CA, "ZZD"))
        self.assertTrue(self.model.multi_currency)
        self.assertEqual(list(self.model.currencies), ["USD", "ZZD"])
        abroad = BankAccount(self.person, company="C", jurisdiction="ZZ")
        self.assertEqual((abroad.jurisdiction, abroad.currency), (Jurisdiction("ZZ"), "ZZD"))
        self.assertIn("ZZ", self.person.profiles)  # naming a country connects it
        here = BankAccount(self.person, company="D", jurisdiction="US")
        self.assertEqual(here.jurisdiction, US_CA)  # the owner's own country keeps their region
        with self.assertRaises(UnknownCurrencyError):
            BankAccount(self.person, company="E", currency="QQQ")

    def test_fixed_after_the_owner_moves(self):
        bank = BankAccount(self.person, company="B")
        self.person.move_to(Jurisdiction("ZZ", "N"))
        self.assertEqual((bank.jurisdiction, bank.currency), (US_CA, "USD"))
        later = BankAccount(self.person, company="C")
        self.assertEqual((later.jurisdiction, later.currency), (Jurisdiction("ZZ", "N"), "ZZD"))

    def test_a_mortgage_and_its_home_share_a_situs(self):
        mortgage = Mortgage(original_amount=100000, term_years=30, rate_pct=6)
        home = Home(
            self.person,
            "Home",
            200000,
            value_growth_pct=0,
            mortgage=mortgage,
            expenses=HomeExpenses(self.model),
            currency="ZZD",
            jurisdiction="US",
        )
        self.assertEqual((mortgage.jurisdiction, mortgage.currency), (home.jurisdiction, "ZZD"))


class TestSpecSitus(unittest.TestCase):
    def setUp(self):
        register_stubland(self)

    def test_unset_fields_are_not_dumped(self):
        spec = s.HouseholdSpec.model_validate(minimal())
        dumped = spec.model_dump(mode="json")
        for item in (dumped["people"][0]["jobs"][0], dumped["people"][0]["accounts"][0]):
            self.assertNotIn("country", item)
            self.assertNotIn("currency", item)

    def test_foreign_currency_only_where_the_kind_allows_it(self):
        data = minimal(accounts=[{"kind": "bank", "balance": 1000, "currency": "ZZD"}])
        self.assertNotIn("currency_mismatch", _codes(validate_spec(s.HouseholdSpec.model_validate(data))))
        for accounts, jobs in (
            ([{"kind": "traditional_ira", "balance": 10, "currency": "ZZD"}], None),
            (None, [{"company": "Co", "salary_annual": 1000, "currency": "ZZD"}]),
        ):
            data = minimal(**({"accounts": accounts} if accounts else {}), **({"jobs": jobs} if jobs else {}))
            with self.subTest(accounts=accounts, jobs=jobs):
                self.assertIn("currency_mismatch", _codes(validate_spec(s.HouseholdSpec.model_validate(data))))
        data = minimal(accounts=[{"kind": "bank", "balance": 1000, "currency": "QQQ"}])
        self.assertIn("unknown_currency", _codes(validate_spec(s.HouseholdSpec.model_validate(data))))
        data = minimal(accounts=[{"kind": "bank", "balance": 1000, "country": "QQ"}])
        self.assertIn("unknown_country", _codes(validate_spec(s.HouseholdSpec.model_validate(data))))
        # An IRA held in Stubland uses Stubland's currency: no mismatch.
        data = minimal(accounts=[{"kind": "traditional_ira", "balance": 10, "country": "ZZ", "currency": "ZZD"}])
        self.assertNotIn("currency_mismatch", _codes(validate_spec(s.HouseholdSpec.model_validate(data))))

    def test_the_builder_and_extractor_round_trip(self):
        data = minimal(
            accounts=[
                {"kind": "bank", "balance": 1000, "primary": True},
                {"kind": "bank", "company": "Stub Bank", "balance": 500, "currency": "ZZD"},
                {"kind": "brokerage", "balance": 500, "country": "ZZ"},
            ]
        )
        # The ZZ brokerage follows the economy in its home market, ZZD's, which needs series; the ZZD holdings need a
        # rate to the reporting currency.
        data["economy"] = {"currencies": {"ZZD": {}}, "fx": {"pairs": {"USD/ZZD": {"rate": 4}}}}
        model = build_model(s.HouseholdSpec.model_validate(data))
        person = model.household.people["alex"]
        banks = sorted(person.bank_accounts, key=lambda b: b.currency)
        self.assertEqual([b.currency for b in banks], ["USD", "ZZD"])
        (brokerage,) = person.brokerage_accounts
        self.assertEqual((brokerage.jurisdiction, brokerage.currency), (Jurisdiction("ZZ"), "ZZD"))
        accounts = spec_from_model(model).model_dump(mode="json")["people"][0]["accounts"]
        situs = sorted((a["kind"], a.get("country") or "", a.get("currency") or "") for a in accounts)
        self.assertEqual(situs, [("bank", "", ""), ("bank", "", "ZZD"), ("brokerage", "ZZ", "")])


class TestIncomeCurrency(unittest.TestCase):
    def test_producers_stamp_their_currency_and_country(self):
        model, person, _usd, _zzd = stub_household(self, checks="off", end_year=2026)
        model.step()
        by_source = {e.source: e for e in person.income.entries}
        interest = by_source["bank_interest"]
        self.assertEqual((interest.currency, interest.source_country, interest.year), ("ZZD", "US", 2026))
        wages = by_source["wages"]
        self.assertEqual((wages.currency, wages.source_country, wages.year), ("USD", "US", None))

    def test_amount_in_converts_at_the_entrys_month(self):
        model, person, _usd, _zzd = stub_household(self, checks="off", end_year=2026)
        person.income.add(IncomeType.INTEREST, 100.0, source="x", currency="ZZD", source_country="ZZ")
        (entry,) = [e for e in person.income.entries if e.source == "x"]
        self.assertEqual(entry.amount_in("ZZD", model.fx), 100.0)
        self.assertEqual(entry.amount_in("USD", model.fx), 25.0)  # 4 ZZD per USD in January
        entry.month = 6
        self.assertEqual(entry.amount_in("USD", model.fx), 20.0)  # 5 in June
        usd = person.income.entries[0].__class__(IncomeType.INTEREST, 7.0, currency="USD")
        self.assertEqual(usd.amount_in("USD"), 7.0)  # the identity needs no fx

    def test_stub_interest_reaches_the_us_return_at_each_months_rate(self):
        model, _person, _usd, zzd = stub_household(self, checks="off", end_year=2026)
        model.run()
        label = account_label(zzd)
        interest = [e for e in model.ledger if e.kind == FlowKind.INTEREST.value and e.to_account == label]
        self.assertEqual(len(interest), 12)
        expected = sum(e.amount * model.fx.rate("ZZD", "USD", e.year, e.month) for e in interest)
        self.assertNotAlmostEqual(expected, sum(e.amount for e in interest) / 4.0, places=0)  # the rate moved
        (ret,) = model.tax_returns.for_year(2026)
        self.assertAlmostEqual(ret.taxable_interest, expected, places=6)


if __name__ == "__main__":
    unittest.main()
