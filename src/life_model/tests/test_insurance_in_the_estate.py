# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Life insurance in the federal gross estate.

IRC §2042: the gross estate has the insurance on the decedent's life that is receivable by the executor (1), and by
"all other beneficiaries" if the decedent "possessed at his death any of the incidents of ownership" (2), as the owner of a
policy does. What a surviving spouse who is a U.S. citizen gets is deducted (§2056). The exemption of 2026 is $15,000,000
(§2010(c)(3)(A)) and the rate above it 40%, so an estate of $14,000,000 with $3,000,000 of insurance owes 40% x 2,000,000 =
**$800,000**.
"""

import unittest

from ..account.bank import BankAccount
from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending


class TestInsuranceInTheGrossEstate(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        self.family = Family(self.model)
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 60}
        self.pat = Person(self.family, "Pat", 60, 65, Spending(self.model, 0), state="TX", **dies)
        self.bank = BankAccount(self.pat, balance=14_000_000, interest_pct=0)

    def person(self, name, *, bank=True, family=None, **kwargs):
        person = Person(family or self.family, name, 58, 65, Spending(self.model, 0), state="TX", **kwargs)
        if bank:
            BankAccount(person, balance=0, interest_pct=0)
        return person

    def insure(self, amount, beneficiary=None):
        terms = {"policy_type": LifeInsuranceType.TERM, "term_years": 20, "premium_monthly": 0}
        return LifeInsurance(self.pat, death_benefit=amount, beneficiary=beneficiary, **terms)

    def estate_tax(self) -> float:
        self.model.run()
        self.assertTrue(self.pat.is_deceased)
        frame = self.model.ledger.to_frame()
        return round(frame[frame.sink == "IRS: estate tax"].amount.sum(), 2)

    def test_paid_to_a_child(self):
        kid = self.person("Kid")
        self.insure(3_000_000, kid)
        self.assertEqual(self.estate_tax(), 800_000)
        self.assertEqual(kid.bank_account_balance, 14_000_000 + 3_000_000 - 800_000)
        # The insurance does not pass through the estate transfer.
        [passed] = [e for e in self.model.event_log.list if e.kind == EventKind.INHERITANCE]
        self.assertEqual(passed.amount, 14_000_000)

    def test_below_the_exemption(self):
        self.insure(1_000_000, self.person("Kid"))
        self.assertEqual(self.estate_tax(), 0)

    def test_paid_to_a_spouse(self):
        self.pat.get_married(self.person("Sam"))
        self.insure(3_000_000)
        self.assertEqual(self.estate_tax(), 0)

    def test_paid_to_a_spouse_who_is_not_a_citizen(self):
        # IRC §2056(d)(1): no marital deduction, for the bank account or the insurance.
        self.pat.get_married(self.person("Sam", citizenships=[]))
        self.insure(3_000_000)
        self.assertEqual(self.estate_tax(), 800_000)

    def test_paid_to_a_child_beside_a_spouse(self):
        # The bank account is the spouse's, and deducted; the insurance is not: 40% x (16,000,000 - 15,000,000).
        self.pat.get_married(self.person("Sam"))
        self.insure(16_000_000, self.person("Kid"))
        self.assertEqual(self.estate_tax(), 400_000)

    def test_paid_to_the_estate_counts_once(self):
        # Nobody alive is named and the heir has no bank account, so the insurer pays the estate.
        heir = self.person("Heir", bank=False)
        self.insure(3_000_000)
        self.assertEqual(self.estate_tax(), 800_000)
        self.assertEqual(self.bank.balance + heir.cash, 14_000_000 + 3_000_000 - 800_000)

    def test_paid_to_the_estate_beside_a_named_bank_account(self):
        # The insurer's money is then held as cash, which is part of the estate too (IRC §2033).
        heir = self.person("Heir", bank=False)
        self.bank.beneficiary = heir
        self.insure(3_000_000)
        self.assertEqual(self.estate_tax(), 800_000)
        self.assertEqual(self.bank.balance + heir.cash, 14_000_000 + 3_000_000 - 800_000)


if __name__ == "__main__":
    unittest.main()
