# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tests for the Apartment housing option (rent paid through tax-unit settlement)."""

import unittest

from ..account.bank import BankAccount
from ..dependents.child import Child
from ..housing.apartment import Apartment
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


class TestApartment(unittest.TestCase):
    def test_yearly_rent_is_twelve_months(self):
        model = LifeModel(start_year=2020, end_year=2020)
        family = Family(model)
        person = Person(family, "Renter", age=30, retirement_age=70, spending=Spending(model, 0))
        apartment = Apartment(owner=person, name="Downtown", rent_monthly=1500, rent_growth_pct=0.0)
        self.assertEqual(apartment.yearly_rent, 18000)

    def test_rent_is_paid_from_bank_each_year(self):
        model = LifeModel(start_year=2020, end_year=2020)
        family = Family(model)
        person = Person(family, "Renter", age=30, retirement_age=70, spending=Spending(model, 0))
        bank = BankAccount(person, company="Bank", balance=100000, interest_pct=0)
        Apartment(owner=person, name="Downtown", rent_monthly=1500, rent_growth_pct=0.0)
        model.run()
        self.assertEqual(bank.balance, 100000 - 18000)

    def test_rent_escalates_after_the_year(self):
        model = LifeModel(start_year=2020, end_year=2021)
        family = Family(model)
        person = Person(family, "Renter", age=30, retirement_age=70, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=1000000, interest_pct=0)
        apartment = Apartment(owner=person, name="Downtown", rent_monthly=1000, rent_growth_pct=10.0)
        model.run()
        # Rent escalates 10% per year after each year's rent is paid.
        self.assertAlmostEqual(apartment.monthly_rent, 1000 * 1.10 * 1.10, places=2)


class TestTheRentersDeath(unittest.TestCase):
    """Sam rents for 1,000 a month and dies in June 2026, before that month's bills are paid."""

    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2028, seed=1, checks="strict")
        self.family = Family(self.model)
        self.events = []
        self.sam = self.person("Sam")

    def person(self, name):
        person = Person(self.family, name, 45, 100, Spending(self.model, 0), state="TX")
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        return person

    def rents(self, person, name="Flat", rent=1_000, **more):
        return Apartment(person, name, rent, 0, **more)

    def dies(self, person, year, month):
        self.events.append(LifeEvent(year, "death", person.die, month=month))

    def paid(self):
        """The rent paid, by rental and payer."""
        LifeEvents(self.model, self.events)
        result = self.model.run()
        self.assertTrue(all(record.ok for record in result.conservation()))
        names = {person.unique_id: person.name for person in (*self.family.members, *self.model.deceased_people)}
        paid = {}
        for entry in self.model.ledger.entries:
            if str(entry.sink).startswith("rent: "):
                key = (entry.sink[6:], names[entry.agent_id])
                paid[key] = paid.get(key, 0) + entry.amount
        return paid

    def test_ends_for_an_heir(self):
        self.rents(self.sam)
        self.rents(self.person("Kim"), "Studio", 800)
        self.dies(self.sam, 2026, 6)
        self.assertEqual(self.paid(), {("Flat", "Sam"): 5_000, ("Studio", "Kim"): 28_800})
        self.assertIn("the rent for Flat ended at Sam's death", [event.message for event in self.model.event_log.list])

    def test_goes_on_for_a_spouse(self):
        self.rents(self.sam)
        kim = self.person("Kim")
        self.sam.get_married(kim)
        self.dies(self.sam, 2026, 6)
        self.assertEqual(self.paid(), {("Flat", "Sam"): 5_000, ("Flat", "Kim"): 31_000})

    def test_kept_by_an_heir(self):
        self.rents(self.sam, kept_by_heir=True)
        self.person("Kim")
        self.dies(self.sam, 2026, 6)
        self.assertEqual(self.paid(), {("Flat", "Sam"): 5_000, ("Flat", "Kim"): 31_000})

    def test_the_death_of_the_spouse_who_took_it_over(self):
        for kept, rest in ((False, {}), (True, {("Flat", "Lee"): 21_000})):
            with self.subTest(kept=kept):
                self.setUp()
                self.rents(self.sam, kept_by_heir=kept)
                kim = self.person("Kim")
                self.sam.get_married(kim)
                self.person("Lee")
                self.dies(self.sam, 2026, 6)
                self.dies(kim, 2027, 4)
                self.assertEqual(self.paid(), {("Flat", "Sam"): 5_000, ("Flat", "Kim"): 10_000, **rest})

    def test_ends_with_nobody_to_inherit(self):
        for kept in (False, True):
            with self.subTest(kept=kept):
                self.setUp()
                self.rents(self.sam, kept_by_heir=kept)
                self.dies(self.sam, 2026, 6)
                self.assertEqual(self.paid(), {("Flat", "Sam"): 5_000})
                self.assertFalse([agent for agent in self.model.agents if isinstance(agent, Apartment)])

    def test_ends_beside_a_child(self):
        # The heir takes over the child, but not the home the child lived in.
        self.rents(self.sam)
        kim = self.person("Kim")
        child = Child(self.sam, "Ann", birth_year=2016)
        self.dies(self.sam, 2026, 6)
        self.assertEqual(self.paid(), {("Flat", "Sam"): 5_000})
        self.assertEqual(kim.children, [child])


if __name__ == "__main__":
    unittest.main()
