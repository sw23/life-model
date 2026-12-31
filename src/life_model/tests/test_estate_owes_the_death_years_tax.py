# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The estate tax takes off the income tax the decedent still owed on the income of the year of the death.

Treas. Reg. §20.2053-6(f): "Unpaid income taxes are deductible if they are on income properly includible in an income tax return
of the decedent for a period before his death. Taxes on income received after the decedent's death are not deductible." A
refund is the estate's property (IRC §2033). The return is figured in December, by the heir, and it is the same return: nothing
is paid to the decedent after the death.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..account.registered import RegisteredAccount
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import FlatWithholding, payments_of
from ..death import Estate
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from ..work.job import Job, Salary
from .spec_helpers import fixture_config

MILLION = 1_000_000


class TestTheTaxOfTheDeathYear(unittest.TestCase):
    """Pat, 81, dies in July 2026 with 18,000,000 in the bank; the exemption is
    15,000,000 and the rate 40%."""

    def household(self, *, spouse: bool = False):
        config = fixture_config()
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 15 * MILLION}}})
        config.model.tax.federal.estate_tax_rate = 40.0
        self.model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=config)
        self.family = Family(self.model)
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 81, "birth": "1945-07"}
        self.pat = self.person("Pat", None, 90, **dies)
        self.sam = self.person("Sam", 70) if spouse else None
        self.kid = self.person("Kid", 50)
        if spouse:
            self.pat.get_married(self.sam, log_event=False)
        self.bank = BankAccount(self.pat, company="Bank", balance=18 * MILLION, interest_pct=0)
        for person in filter(None, (self.sam, self.kid)):
            BankAccount(person, company=f"{person.name} Bank", balance=10 * MILLION, interest_pct=0)

    def person(self, name, age, retires=65, **details):
        return Person(self.family, name, age, retires, Spending(self.model, base_annual=0), **details)

    def run_year(self) -> float:
        """The estate tax of the year."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.run()
        self.assertEqual(self.pat.death_period, (2026, 7))
        return sum(e.amount for e in self.model.ledger.entries if e.sink == "IRS: estate tax")

    def filed(self, person):
        (found,) = [one for one in self.model.tax_returns.values() if one.unit_id == person.unique_id]
        return found

    def test_the_tax_the_heir_settles_in_december_comes_off_the_estate(self):
        self.household()
        Pension(self.pat, company="State", vesting_years=0, benefit_annual=600000, start_age=60)
        paid = self.run_year()
        tax = self.filed(self.pat).total_tax
        pension = sum(
            e.amount for e in self.model.ledger.entries if e.agent_id == self.pat.unique_id and e.kind == "benefit"
        )
        self.assertGreater(pension, 250000)
        self.assertGreater(tax, 50000)
        self.assertAlmostEqual(paid, 0.4 * (3 * MILLION + pension - tax), delta=0.05)

    def test_without_income_nothing_is_owed(self):
        self.household()
        self.assertAlmostEqual(self.run_year(), 0.4 * 3 * MILLION, places=2)

    def test_what_was_withheld_is_paid_already_and_a_refund_is_in_the_estate(self):
        for rate in (5, 60):
            with self.subTest(withheld_pct=rate):
                self.household()
                payroll = PayrollDeductions(withholding=FlatWithholding(pct=rate))
                Job(self.pat, company="Example Co", salary=Salary(self.model, base_annual=600000), payroll=payroll)
                held: list[float] = []
                value = self.pat._gross_estate_value
                self.pat._gross_estate_value = lambda held=held, value=value: held.append(value()) or held[0]
                paid = self.run_year()
                owed = self.filed(self.pat).total_tax - payments_of(self.pat, 2026).withheld_total
                (self.assertGreater if rate == 5 else self.assertLess)(owed, 0)
                self.assertAlmostEqual(paid, 0.4 * (held[0] - owed - 15 * MILLION), delta=0.05)

    def test_a_joint_return_with_a_surviving_spouse(self):
        """Pat's bank goes to Kid by name and nothing is left to Sam, so the tax lowers what Kid gets. All of the couple's
        income is Pat's, so all of the tax on it so far is."""
        for theirs, part in ((0, 1.0), (600000, 0.5)):
            with self.subTest(sams_pension=theirs):
                self.household(spouse=True)
                self.bank.beneficiary = self.kid
                Pension(self.pat, company="State", vesting_years=0, benefit_annual=600000, start_age=60)
                if theirs:
                    Pension(self.sam, company="City", vesting_years=0, benefit_annual=theirs, start_age=60)
                held = 18 * MILLION + 7 * 50000
                paid = self.run_year()
                deducted = held - 15 * MILLION - paid / 0.4
                # Seven months of the income, and the year's deductions, on a joint return.
                whole = self.filed(self.sam).total_tax
                if not theirs:
                    self.assertAlmostEqual(deducted, whole, delta=0.05)
                else:
                    self.assertGreater(deducted, 50000)
                    self.assertLess(deducted, part * whole)

    def test_the_tax_a_country_charges_at_the_death_is_owed_too(self):
        """An RRSP is income of its owner's last return in Canada (Income Tax Act s. 146(8.8)), so the estate as another
        country's estate tax would see it is less by the tax on it."""
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", default_country="CA")
        family = Family(model)
        place = Jurisdiction("CA", "ON")
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 71, "birth": "1955-07"}
        budgets = [Spending(model, base_annual=0) for _ in range(2)]
        pat = Person(family, "Pat", None, 60, budgets[0], jurisdiction=place, **dies)
        kid = Person(family, "Kid", 45, 65, budgets[1], jurisdiction=place)
        for person in (pat, kid):
            BankAccount(person, company="Bank", balance=100000, interest_pct=0)
        RegisteredAccount(pat, "rrsp", country="CA", balance=500000, growth_pct=0)
        seen: list[Estate] = []
        charge = pat._apply_estate_tax
        pat._apply_estate_tax = lambda heir, base, estate: (seen.append(estate), charge(heir, base, estate))
        model.run()
        (estate,) = seen
        total = pat.profile("CA").returns[2026].total
        self.assertGreater(total, 150000)
        self.assertAlmostEqual(estate.deductions, total, delta=0.05)
        self.assertAlmostEqual(estate.taxable_base, 600000 - total, delta=0.05)


if __name__ == "__main__":
    unittest.main()
