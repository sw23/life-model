# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a decedent's estate owes of the tax on a joint return with the surviving spouse.

Treas. Reg. §20.2053-6(f): "in the absence of evidence to the contrary, the deductible amount equals: Decedent's separate tax ÷
Both separate taxes × Joint tax", not more than "the decedent's liability for the period ... reduced by the amounts already
contributed by the decedent toward payment of the joint liability"; of a refund, the estate has "the amount by which the
decedent's contributions toward payment of the joint tax exceeds his liability", up to what the return is overpaid by.
"""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import EstimatedPayments, FlatWithholding, payments_of
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from ..work.job import Job, Salary
from .spec_helpers import fixture_config
from .stub_countries.zz import JointZZTaxSystem, register_zz

MILLION = 1_000_000


class Household(unittest.TestCase):
    """Pat dies at 81 with 18,000,000 in a bank account that goes to Kid by name; Sam survives. The exemption is 15,000,000
    and the rate 40%."""

    def household(self, *, died: str = "2026-07", years: int = 1):
        config = fixture_config()
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 15 * MILLION}}})
        config.model.tax.federal.estate_tax_rate = 40.0
        self.model = LifeModel(start_year=2026, end_year=2025 + years, seed=1, checks="strict", config=config)
        self.family = Family(self.model)
        year, month = died.split("-")
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 81, "birth": f"{int(year) - 81}-{month}"}
        self.pat, self.sam, self.kid = self.person("Pat", None, **dies), self.person("Sam", 70), self.person("Kid", 50)
        self.pat.get_married(self.sam, log_event=False)
        bank = BankAccount(self.pat, company="Bank", balance=18 * MILLION, interest_pct=0)
        bank.beneficiary = self.kid
        for person in (self.sam, self.kid):
            BankAccount(person, company=f"{person.name} Bank", balance=10 * MILLION, interest_pct=0)

    def person(self, name, age, **details):
        return Person(self.family, name, age, 95, Spending(self.model, base_annual=0), **details)

    def job(self, person, pay: float, withheld_pct: float) -> None:
        payroll = PayrollDeductions(withholding=FlatWithholding(pct=withheld_pct))
        salary = Salary(self.model, base_annual=pay)
        Job(person, company=f"Example {person.name}", salary=salary, payroll=payroll)

    def deducted(self) -> float:
        """What Pat's estate deducts for income tax, a refund negative. Runs the model."""
        found = []
        finish = Person._with_tax_of_death_year

        def spy(person, estate, *, is_spouse):
            before = estate.deductions - estate.gross_value
            taxed = finish(person, estate, is_spouse=is_spouse)
            found.append((taxed.deductions - taxed.gross_value - before, taxed))
            return taxed

        with mock.patch.object(Person, "_with_tax_of_death_year", spy):
            self.model.run()
        ((owed, self.estate),) = found
        paid = sum(e.amount for e in self.model.ledger.entries if e.sink == "IRS: estate tax")
        self.assertAlmostEqual(paid, 0.4 * (self.estate.taxable_base - 15 * MILLION), delta=0.05)
        return owed


class TestTheYearOfTheDeath(Household):
    def owed(self, pats: "tuple[float, float]", sams: "tuple[float, float]") -> float:
        self.household()
        self.job(self.pat, *pats)
        self.job(self.sam, *sams)
        return self.deducted()

    def test_equal_pay_by_who_paid(self):
        """350,000 each by the death. On separate returns each would owe the same, 96,275 (Additional Medicare Tax included),
        so half of the joint 192,550 is Pat's, less what was withheld from Pat's pay: 1,350 of Additional Medicare Tax
        (0.9% above 200,000), and 140,000 at 40% or 70,000 at 20%. With 140,000 from Pat's pay alone the two still owe
        192,550 - 142,700 = 49,850: that Pat paid 45,075 more than half makes no refund."""
        cases = {
            "only Sam withheld": ((600000, 0), (600000, 40), 94925),
            "only Pat withheld": ((600000, 40), (600000, 0), 0),
            "both withheld alike": ((600000, 20), (600000, 20), 94925 - 70000),
        }
        for name, (pats, sams, owed) in cases.items():
            with self.subTest(name):
                self.assertAlmostEqual(self.owed(pats, sams), owed, delta=0.05)

    def test_unequal_pay_by_the_tax_on_separate_returns(self):
        """Pay of 350,000 and 58,333.33 by the death. The federal tax is 77,250 + 2,025 of Additional Medicare Tax and
        6,083.33 on separate returns, and 85,083.33 + 1,425 on the joint one; the state's 5% is 17,000, 2,416.67 and 19,416.67.
        Each is divided by its own ratio: 86,508.33 x 79,275 / 85,358.33 + 17,000 = 97,343.04 of the 105,925 is the higher
        earner's, and 1,350 was withheld from that pay. Social Security and Medicare tax is each worker's own, all withheld,
        and on no joint return."""
        whole, state = 105925.0, (17000.0, 2416 + 2 / 3)
        high, low = 79275.0, 6083 + 1 / 3
        for pays, mine, of_state, paid in (
            ((600000, 100000), high, state[0], 1350),
            ((100000, 600000), low, state[1], 0),
        ):
            with self.subTest(pays=pays):
                owed = self.owed((pays[0], 0), (pays[1], 0))
                part = mine / (high + low) * (whole - sum(state)) + of_state
                self.assertAlmostEqual(owed, part - paid, delta=0.05)

    def test_the_survivor_settles_the_whole_balance_in_december(self):
        self.owed((600000, 0), (600000, 40))
        (filed,) = [one for one in self.model.tax_returns.values() if one.unit_id == self.sam.unique_id]
        paid = sum(payments_of(one, 2026).withheld_total for one in (self.pat, self.sam))
        settled = self.sam.taxes_owed - self.sam.tax_refund_due
        self.assertAlmostEqual(settled, filed.total_tax + filed.estimated_tax_penalty - paid, delta=0.05)

    def test_an_installment_the_survivor_is_to_pay_later_is_not_paid_yet(self):
        """Sam's January installment, still to come, takes nothing off the tax of which Pat's estate owes a part."""
        self.household()
        self.job(self.pat, 600000, 0)
        self.job(self.sam, 600000, 0)
        self.sam.estimated_payments = EstimatedPayments(quarterly=(0, 0, 0, 50000))
        self.assertAlmostEqual(self.deducted(), 94925, delta=0.05)


class TestLastYearsReturn(Household):
    def test_a_balance_not_settled_yet_goes_by_the_same_rule(self):
        """Pat dies in February with the joint return of the year before still to be paid in April. Both had equal pay, so
        half of its tax is Pat's, less what was withheld from Pat's pay. When 243,600 was, 70,825 more than half of the
        345,550 (278,000 of federal tax, 59,000 of state tax, 8,550 of Additional Medicare Tax), the two still owe 98,350, so
        nothing comes back."""
        for pats, sams, quarterly in ((0, 40, None), (40, 0, None), (20, 20, None), (0, 20, (0, 0, 9000, 5000))):
            with self.subTest(withheld_pct=(pats, sams), sams_installments=quarterly):
                self.household(died="2027-02", years=2)
                self.job(self.pat, 600000, pats)
                self.job(self.sam, 600000, sams)
                if quarterly:
                    self.sam.estimated_payments = EstimatedPayments(quarterly=quarterly)
                found = []
                value = Person._value_estate

                def spy(person, *args, found=found, value=value):
                    if person is self.pat:
                        found.append([person._filed_tax_balance(refund=refund) for refund in (False, True)])
                    return value(person, *args)

                with mock.patch.object(Person, "_value_estate", spy):
                    self.model.run()
                ((due, refund),) = found
                filed = next(one for one in self.model.tax_returns.values() if one.year == 2026)
                payments = {one: payments_of(one, 2026) for one in (self.pat, self.sam)}
                self.assertEqual(payments[self.sam].estimated_total, sum(quarterly or ()))
                both = sum(one.withheld_total + one.estimated_total for one in payments.values())
                balance = filed.total_tax + filed.estimated_tax_penalty - both
                half = (balance + both) / 2 - payments[self.pat].withheld_total
                self.assertAlmostEqual(due - refund, max(half, min(0, balance)), delta=0.05)
                self.assertEqual(min(due, refund), 0)


class TestAnotherCountrysRule(unittest.TestCase):
    def test_a_system_says_what_each_owes_and_else_it_goes_by_each_ones_tax(self):
        """A couple on one ZZ return, equal pay, tax withheld from Pat's only: with ZZ's own rule Pat's estate owes Pat's
        tax less what Pat paid, without one half of what is left to pay."""
        system = JointZZTaxSystem()
        register_zz(self, system=system)
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", default_country="ZZ")
        family = Family(model)
        zz = Jurisdiction("ZZ", None)
        pat = Person(family, "Pat", 50, 65, Spending(model, base_annual=0), jurisdiction=zz)
        sam = Person(family, "Sam", 50, 65, Spending(model, base_annual=0), jurisdiction=zz)
        pat.get_married(sam, log_event=False)
        for person in (pat, sam):
            BankAccount(person, company="Bank", balance=100000, interest_pct=0)
            Job(person, company=f"Example {person.name}", salary=Salary(model, base_annual=60000))
        for _ in range(6):
            model.step()
        system.paid[pat.unique_id] = 3000.0
        owed = {}
        for system.each_owes_their_own in (True, False):
            owed[system.each_owes_their_own] = pat._tax_of_death_year()
        tax = owed[False] * 2 + 3000
        self.assertAlmostEqual(owed[False], (tax - 3000) / 2, places=6)
        self.assertAlmostEqual(owed[True], tax / 2 - 3000, places=6)
        self.assertGreater(tax, 1000)


if __name__ == "__main__":
    unittest.main()
