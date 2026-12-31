# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The refund of a decedent's return in the gross estate.

Treas. Reg. §20.2053-6(f): when "the decedent's estate and his surviving spouse are entitled to a refund on account of an
overpayment of a joint income tax liability, the overpayment is an asset includible in the decedent's gross estate". The estate
has the part of it that is the decedent's, "the amount by which the decedent's contributions toward payment of the joint tax
exceeds his liability", and never more than the overpayment: what the decedent paid of the spouse's part is no refund.
"""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.payments import EstimatedPayments
from ..model import EventKind
from ..people.person import Person
from ..spec import HouseholdSpec, build_model
from .spec_helpers import fixture_config
from .test_estate_owes_its_part_of_a_joint_return import MILLION, Household


class TestTheRefundIsOfWhatWasOverpaid(Household):
    def test_last_years_refund_that_the_decedent_paid_in_all(self):
        """Pat and Robin earn 150,000 each; 60% is withheld from Pat's pay and 1% from Robin's. Pat dies in March, before the
        refund arrives. The joint tax on 300,000, less the standard deduction of 20,000, is 58,000 (10% of 80,000 and 25% of
        200,000), 5% state tax, 14,000, and 0.9% of Additional Medicare Tax above 250,000, 450: 72,450. They paid 90,000 +
        1,500, so 19,050 comes back. Pat paid 90,000 - 36,225 = 53,775 more than Pat's half, but the refund is 19,050."""

        def person(name, withheld_pct, **details):
            return {
                "id": name.lower(),
                "name": name,
                "birth": "1966-03",
                "age": 59,
                "retirement_age": 65,
                "spending": {"amount_annual": 0, "growth_pct": 2},
                "accounts": [{"kind": "bank", "balance": 100000, "interest_pct": 0}],
                "jobs": [
                    {
                        "id": f"{name.lower()}_job",
                        "company": "Example Co",
                        "salary_annual": 150000,
                        "raise_pct": 2,
                        "payroll": {"withholding": {"wages_pct": withheld_pct}},
                    }
                ],
                **details,
            }

        spec = {
            "spec_version": 2,
            "meta": {"name": "refund", "start_year": 2026, "end_year": 2027, "default_country": "US"},
            "people": [person("Pat", 60, mortality="fixed_age", death_age=61), person("Robin", 1)],
            "relationships": {"marriages": [{"spouses": ["pat", "robin"]}]},
        }
        model = build_model(HouseholdSpec.model_validate(spec), config=fixture_config(), seed=1)
        bank = []
        value = Person._value_estate

        def spy(person, *args, **kwargs):
            bank.append(person.bank_account_balance)
            return value(person, *args, **kwargs)

        with mock.patch.object(Person, "_value_estate", spy):
            model.run()
        (filed,) = [one for one in model.tax_returns.values() if one.year == 2026]
        self.assertAlmostEqual(-filed.neutral_result().balance_due, 19050, places=2)
        (left,) = [e.amount for e in model.event_log.list if e.kind == EventKind.INHERITANCE]
        self.assertAlmostEqual(left, bank[0] + 19050, places=2)

    def in_the_death_year(self, pats, sams, quarterly=None) -> float:
        self.household()
        self.job(self.pat, *pats)
        self.job(self.sam, *sams)
        if quarterly:
            self.sam.estimated_payments = EstimatedPayments(quarterly=quarterly)
        return self.deducted()

    def test_the_year_of_the_death(self):
        """350,000 each by the death: the joint tax is 192,550, of which 1,350 each was withheld for Additional Medicare Tax.
        At 50% and 10% of pay the two paid 175,000 + 35,000 + 2,700 = 212,700, 20,150 more than the tax; Pat paid 80,075 more
        than half of it. At 50% and 0% they still owe 14,850, although Pat paid as much; the 50,000 Sam is to pay in January
        makes no refund of it."""
        self.assertAlmostEqual(self.in_the_death_year((600000, 50), (600000, 10)), -20150, delta=0.05)
        self.assertAlmostEqual(self.in_the_death_year((600000, 50), (600000, 0)), 0, delta=0.05)
        january = self.in_the_death_year((600000, 50), (600000, 0), quarterly=(0, 0, 0, 50000))
        self.assertAlmostEqual(january, 0, delta=0.05)

    def test_a_refund_that_is_partly_the_survivors(self):
        """At 30% each, half of an overpayment of 210,000 + 2,700 - 192,550 is Pat's."""
        self.assertAlmostEqual(self.in_the_death_year((600000, 30), (600000, 30)), -20150 / 2, delta=0.05)


class TestAReturnWithNoTax(Household):
    def test_estimates_paid_on_a_separate_return(self):
        """Pat and Sam file separately and have no income. Pat's 100,000 of estimates comes back to the estate; Sam's, on
        Sam's own return, do not."""
        for payer, refund in (("pat", 100000), ("sam", 0)):
            with self.subTest(payer=payer):
                self.household()
                for person in (self.pat, self.sam):
                    person.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
                getattr(self, payer).estimated_payments = EstimatedPayments(quarterly=(50000, 50000, 0, 0))
                self.assertAlmostEqual(self.deducted(), -refund, delta=0.05)
                # The bank went to Kid by name less what was paid; the refund goes to Sam, whose share is deducted.
                paid = 100000 if payer == "pat" else 0
                self.assertAlmostEqual(self.estate.gross_value, 18 * MILLION - paid + refund, delta=0.05)
                self.assertAlmostEqual(self.estate.taxable_base, 18 * MILLION - paid, delta=0.05)

    def test_a_return_the_survivor_settles_for_somebody_else(self):
        """Sam's mother dies in April with tax due on her pay, and Sam settles her return: Pat's estate owes none of it."""
        self.household()
        gran = self.person("Gran", 75)
        gran.estate_beneficiary = self.sam
        BankAccount(gran, company="Bank", balance=MILLION, interest_pct=0)
        self.job(gran, 200000, 0)
        for _ in range(4):
            self.model.step()
        gran.die()
        self.assertIs(gran.settled_by, self.sam)
        self.assertAlmostEqual(self.deducted(), 0, delta=0.05)


if __name__ == "__main__":
    unittest.main()
