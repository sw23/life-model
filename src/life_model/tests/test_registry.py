# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import unittest

from ..account.bank import BankAccount
from ..housing.apartment import Apartment
from ..housing.home import Home, HomeExpenses, Mortgage
from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..registry import PersonRegistry
from ..work.job import Job, Salary


class TestRegistry(unittest.TestCase):
    """Test the registry pattern implementation"""

    def setUp(self):
        self.model = LifeModel()
        self.family = Family(self.model)
        self.spending = Spending(
            model=self.model,
            base_annual=12000,  # yearly base spending
            growth_pct=2.0,  # 2% yearly increase
        )
        self.person = Person(family=self.family, name="Test Person", age=30, retirement_age=65, spending=self.spending)

    def test_bank_account_registration(self):
        """Test that bank accounts are registered correctly"""
        # Initially no bank accounts
        self.assertEqual(len(self.person.bank_accounts), 0)

        # Create a bank account
        bank = BankAccount(owner=self.person, company="Test Bank", type="Checking", balance=10000, interest_pct=0.1)

        # Check that the bank account was registered
        self.assertEqual(len(self.person.bank_accounts), 1)
        self.assertIn(bank, self.person.bank_accounts)

        # Create another bank account
        bank2 = BankAccount(owner=self.person, company="Test Bank 2", type="Savings", balance=5000, interest_pct=0.5)

        # Check that both are registered
        self.assertEqual(len(self.person.bank_accounts), 2)
        self.assertIn(bank, self.person.bank_accounts)
        self.assertIn(bank2, self.person.bank_accounts)

    def test_job_registration(self):
        """Test that jobs are registered correctly"""
        # Initially no jobs
        self.assertEqual(len(self.person.jobs), 0)

        # Create a job
        salary = Salary(model=self.model, base_annual=100000, raise_pct=3.0)
        job = Job(owner=self.person, company="Tech Corp", role="Software Engineer", salary=salary)

        # Check that the job was registered
        self.assertEqual(len(self.person.jobs), 1)
        self.assertIn(job, self.person.jobs)

    def test_home_registration(self):
        """Test that homes are registered correctly"""
        # Initially no homes
        self.assertEqual(len(self.person.homes), 0)

        # Create home components
        mortgage = Mortgage(original_amount=300000, start_year=2023, term_years=30, rate_pct=4.5)

        expenses = HomeExpenses(
            model=self.model,
            property_tax_pct=1.5,
            insurance_pct=0.5,
            maintenance_annual=1000,
            maintenance_growth_pct=2.0,
            improvement_annual=500,
            improvement_growth_pct=2.0,
            hoa_annual=100,
            hoa_growth_pct=2.0,
        )

        # Create a home
        home = Home(
            owner=self.person,
            name="Test House",
            purchase_price=400000,
            value_growth_pct=3.0,
            mortgage=mortgage,
            expenses=expenses,
        )

        # Check that the home was registered
        self.assertEqual(len(self.person.homes), 1)
        self.assertIn(home, self.person.homes)

    def test_apartment_registration(self):
        """Test that apartments are registered correctly"""
        # Initially no apartments
        self.assertEqual(len(self.person.apartments), 0)

        # Create an apartment
        apartment = Apartment(owner=self.person, name="Test Apartment", rent_monthly=1500, rent_growth_pct=3.0)

        # Check that the apartment was registered
        self.assertEqual(len(self.person.apartments), 1)
        self.assertIn(apartment, self.person.apartments)

    def test_life_insurance_registration(self):
        """Test that life insurance policies are registered correctly"""
        # Initially no life insurance
        self.assertEqual(len(self.person.life_insurance_policies), 0)

        # Create a life insurance policy
        policy = LifeInsurance(
            owner=self.person,
            policy_type=LifeInsuranceType.TERM,
            death_benefit=500000,
            premium_monthly=50,
            term_years=20,
        )

        # Check that the policy was registered
        self.assertEqual(len(self.person.life_insurance_policies), 1)
        self.assertIn(policy, self.person.life_insurance_policies)

    def test_multiple_person_registrations(self):
        """Test that registrations work correctly for multiple people"""
        # Create a second person
        person2 = Person(family=self.family, name="Test Person 2", age=25, retirement_age=65, spending=self.spending)

        # Create bank accounts for each person
        bank1 = BankAccount(owner=self.person, company="Bank 1", type="Checking", balance=10000, interest_pct=0.1)

        bank2 = BankAccount(owner=person2, company="Bank 2", type="Checking", balance=5000, interest_pct=0.1)

        # Check that each person only sees their own accounts
        self.assertEqual(len(self.person.bank_accounts), 1)
        self.assertIn(bank1, self.person.bank_accounts)
        self.assertNotIn(bank2, self.person.bank_accounts)

        self.assertEqual(len(person2.bank_accounts), 1)
        self.assertIn(bank2, person2.bank_accounts)
        self.assertNotIn(bank1, person2.bank_accounts)

    def test_registry_clear(self):
        """Test clearing registries for a person"""
        # Create some accounts
        bank = BankAccount(owner=self.person, company="Test Bank", type="Checking", balance=10000, interest_pct=0.1)

        salary = Salary(model=self.model, base_annual=100000, raise_pct=3.0)
        job = Job(owner=self.person, company="Tech Corp", role="Software Engineer", salary=salary)

        # Verify they exist
        self.assertEqual(len(self.person.bank_accounts), 1)
        self.assertEqual(len(self.person.jobs), 1)
        self.assertIn(bank, self.person.bank_accounts)
        self.assertIn(job, self.person.jobs)

        # Clear all registries for this person
        self.model.registries.clear_all(self.person)

        # Verify they are cleared
        self.assertEqual(len(self.person.bank_accounts), 0)
        self.assertEqual(len(self.person.jobs), 0)

    def test_every_registry_is_a_line_of_the_table(self):
        """What passes with an estate is every registry of the table but the trusts, the policies, gifts,
        donor-advised funds, healthcare and ended accounts that a death settles one by one, and the accounts by kind."""
        registries = self.model.registries
        by_owner = {name: r for name, r in vars(registries).items() if isinstance(r, PersonRegistry)}
        settled = {"trusts", "general_insurance_policies", "donations", "donor_advised_funds"}
        settled |= {"medical_costs", "medicare", "long_term_care", "ended_registered_accounts"}
        self.assertEqual([r for name, r in by_owner.items() if name not in settled], registries.iter_registries())
        for registry in by_owner.values():
            registry.register(self.person, object())
        held = registries.held_by(self.person)
        self.assertEqual(len(held), len(by_owner) - len(settled))
        self.assertNotIn(registries.trusts.get_items(self.person), held)
        registries.clear_all(self.person)
        self.assertEqual([r.get_items(self.person) for r in by_owner.values()], [[]] * len(by_owner))

    def test_no_self_appending(self):
        """Person stores no ownership lists; they are registry-backed properties."""
        # Check that Person doesn't have list attributes (they are registry-backed properties)
        self.assertFalse(hasattr(self.person, "_jobs"))
        self.assertFalse(hasattr(self.person, "_bank_accounts"))
        self.assertFalse(hasattr(self.person, "_homes"))
        self.assertFalse(hasattr(self.person, "_apartments"))

        # The properties should still work
        self.assertIsInstance(self.person.jobs, list)
        self.assertIsInstance(self.person.bank_accounts, list)
        self.assertIsInstance(self.person.homes, list)
        self.assertIsInstance(self.person.apartments, list)


if __name__ == "__main__":
    unittest.main()
