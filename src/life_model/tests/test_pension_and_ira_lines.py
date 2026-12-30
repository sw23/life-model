# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Lines 4a to 5b of Form 1040: IRAs on 4a and 4b; pensions, annuities and employers' plans on 5a and 5b.

The form's instructions: "Pension and annuity payments include distributions from 401(k), 403(b), and governmental 457(b)
plans", and for a payment that is partly taxable or rolled over, "Enter the total distribution on line 5a and the taxable
part on line 5b." No tax depends on the line.
"""

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import (
    withdraw_from_after_tax_401ks,
    withdraw_from_pretax_401ks,
    withdraw_from_roth_401ks,
    withdraw_from_traditional_iras,
)
from ..countries.us.policies import convert_to_roth
from ..countries.us.reconcile.reconciliation import form_1040_lines
from ..countries.us.tax.household import retirement_distributions
from ..insurance.annuity import Annuity, AnnuityPayoutType, AnnuityType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending


def _alex(age=65, **options):
    """Alex, single and without other income, with 100,000 in the bank."""
    model = LifeModel(start_year=2026, end_year=2027, seed=0, checks="strict")
    alex = Person(Family(model), "Alex", age=age, retirement_age=55, spending=Spending(model, 0), **options)
    BankAccount(owner=alex, company="Bank", balance=100_000, interest_pct=0)
    return model, alex


def _lines(model, year=2026):
    while model.year <= min(year, model.end_year) and year not in {key[0] for key in model.tax_returns}:
        model.step_year()
    filed = model.tax_returns[year]
    lines = form_1040_lines(filed)
    return filed, tuple(round(lines[line], 2) for line in ("4a", "4b", "5a", "5b", "9"))


class TestEmployersPlans(unittest.TestCase):
    def test_a_401k_is_on_5a_and_5b_and_an_ira_on_4a_and_4b(self):
        model, alex = _alex()
        Job401kAccount(owner=alex, pretax_balance=500_000, growth_pct=0)
        TraditionalIRA(alex, balance=500_000, growth_pct=0)
        withdraw_from_pretax_401ks(alex, 30_000)
        withdraw_from_traditional_iras(alex, 10_000)
        filed, lines = _lines(model)
        self.assertEqual(lines, (10_000, 10_000, 30_000, 30_000, 40_000))
        self.assertEqual((filed.ira_distributions_gross, filed.pensions_and_annuities_gross), (10_000, 30_000))

    def test_its_required_minimum_distribution(self):
        # 500,000 over 22.9 at 77 (Uniform Lifetime Table).
        model, alex = _alex(age=77)
        Job401kAccount(owner=alex, pretax_balance=500_000, growth_pct=0)
        minimum = round(500_000 / 22.9, 2)
        self.assertEqual(_lines(model)[1], (0, 0, minimum, minimum, minimum))

    def test_roth_and_after_tax_money_is_on_5a_only(self):
        # Half of the after-tax bucket is contributions.
        model, alex = _alex()
        Job401kAccount(owner=alex, roth_balance=100_000, growth_pct=0)
        Job401kAccount(owner=alex, after_tax_balance=20_000, after_tax_basis=10_000, growth_pct=0)
        withdraw_from_roth_401ks(alex, 40_000)
        withdraw_from_after_tax_401ks(alex, 20_000)
        self.assertEqual(retirement_distributions(alex), 60_000)  # Form 8880 line 4 counts all of it
        self.assertEqual(_lines(model)[1], (0, 0, 60_000, 10_000, 10_000))

    def test_a_conversion_is_on_the_line_of_the_account_it_comes_from(self):
        for plan, expected in ((True, (0, 0, 20_000, 20_000, 20_000)), (False, (20_000, 20_000, 0, 0, 20_000))):
            with self.subTest(plan=plan):
                model, alex = _alex()
                if plan:
                    source = Job401kAccount(owner=alex, pretax_balance=100_000, growth_pct=0)
                else:
                    source = TraditionalIRA(alex, balance=100_000, growth_pct=0)
                convert_to_roth(alex, 20_000, source=source)
                self.assertEqual(_lines(model)[1], expected)


class TestPensions(unittest.TestCase):
    def _pension(self, alex, **options):
        return Pension(alex, company="Company", vesting_years=5, start_age=65, benefit_annual=24_000, **options)

    def test_payments_that_return_contributions(self):
        # The Simplified Method: 65,000 over 260 payments for someone of 65 is 250 a month untaxed.
        model, alex = _alex()
        self._pension(alex, employee_basis=65_000)
        _, lines = _lines(model)
        self.assertEqual(lines[2] - lines[3], 3_000)
        self.assertEqual(lines[2:], (24_000, 21_000, 21_000))

    def test_a_lump_sum(self):
        model, alex = _alex()
        self._pension(alex, employee_basis=50_000, lump_sum=True, lump_sum_amount=300_000)
        self.assertEqual(_lines(model)[1], (0, 0, 300_000, 250_000, 250_000))

    def test_a_lump_sum_rolled_over(self):
        model, alex = _alex()
        ira = TraditionalIRA(alex, balance=0, growth_pct=0)
        self._pension(alex, lump_sum=True, lump_sum_amount=300_000, rollover_account=ira)
        self.assertEqual(_lines(model)[1], (0, 0, 300_000, 0, 0))


class TestAnnuities(unittest.TestCase):
    def _annuity(self, owner, **options):
        return Annuity(owner, annuity_type=AnnuityType.FIXED, rate_pct=0, surrender_charge_years=0, **options)

    def test_payouts(self):
        model, alex = _alex()
        self._annuity(
            alex, balance=240_000, basis=120_000, payout_type=AnnuityPayoutType.LIFE_ONLY, payout_start_age=65
        )
        _, (_, _, gross, taxable, total) = _lines(model)
        paid = sum(e.amount for e in model.ledger if e.cause == "annuity payout")
        self.assertAlmostEqual(gross, paid, places=2)
        self.assertGreater(gross - taxable, 1_000)
        self.assertEqual(total, taxable)

    def test_a_withdrawal_and_a_surrender(self):
        # Gains come out first: 20,000 of the first 50,000 is income; the surrender returns the other 70,000.
        model, alex = _alex()
        annuity = self._annuity(alex, balance=120_000, basis=100_000)
        annuity.withdraw(50_000)
        self.assertEqual(annuity.surrender(), 70_000)
        self.assertEqual(_lines(model)[1], (0, 0, 120_000, 20_000, 20_000))

    def test_a_contract_paid_out_at_a_death(self):
        model, alex = _alex(mortality_mode=MortalityMode.FIXED_AGE, death_age=66)
        blake = Person(alex.family, "Blake", age=60, retirement_age=55, spending=Spending(model, 0))
        BankAccount(owner=blake, company="Bank", balance=1_000, interest_pct=0)
        alex.get_married(blake)
        self._annuity(alex, balance=120_000, basis=100_000)
        filed, lines = _lines(model, 2027)
        self.assertEqual(lines, (0, 0, 120_000, 20_000, 20_000))
        self.assertEqual(filed.other_income, 0)


if __name__ == "__main__":
    unittest.main()
