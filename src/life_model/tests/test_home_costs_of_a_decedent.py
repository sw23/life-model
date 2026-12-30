# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Mortgage interest, property tax and student loan interest in the year of a death.

Whoever pays deducts (IRC §163(a), §164(a)): what was paid before the death is on the last return of the deceased, and what
is paid after it on the return of whoever took the home and its loan over (§691(b)(1); IRS Pub. 559, "Deductions in Respect
of a Decedent"). A joint return for the year has both. Student loan interest is deducted only by somebody with a legal
obligation to pay it, on a loan they took out (§221(d)(1); 26 CFR §1.221-1(b)(1)): nobody deducts what an inheritor pays.

Kim has $120,000 of income in 2026, and a home with $12,000 a year of property tax and a mortgage of $600,000 at 6%, taken
out in December 2024 over 30 years. Kim dies in July at 71, after six payments; the month's bills are the inheritor's.
"""

import unittest

from ..account.bank import BankAccount
from ..checks import assert_conservation
from ..countries.us.person_rules import salt_paid
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..debt.heloc import HomeEquityLine
from ..debt.student_loan import StudentLoan, StudentLoanType
from ..housing.home import Home, HomeExpenses, Mortgage
from ..lifeevents import LifeEvent
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from .test_costs_of_a_decedent import _Household


def interest(first: int, last: int, amount: float = 600_000, rate: float = 0.06, term: int = 360) -> float:
    """The interest in payments ``first`` to ``last`` of a level-payment loan."""
    monthly = rate / 12
    payment = amount * monthly / (1 - (1 + monthly) ** -term)
    balance = total = 0.0
    balance = amount
    for number in range(1, last + 1):
        due = balance * monthly
        balance -= payment - due
        if number >= first:
            total += due
    return total


def tax_of_a_single_return(deduction: float) -> float:
    """2026, by hand: $120,000 less the itemized ``deduction`` and the senior deduction, 6,000 - 6% of 45,000 = 3,300;
    10% of 12,400 and 12% of the next 38,000 are 5,800, and the rest is taxed at 22%."""
    return 5_800 + 0.22 * (120_000 - deduction - 3_300 - 50_400)


#: Payments 13 to 18 are made before the death, 19 to 24 after it (the first was in January 2025, the month after the loan was made).
BEFORE, AFTER = interest(13, 18), interest(19, 24)


class _Home(_Household):
    def home(self, owner, *, amount=600_000):
        mortgage = Mortgage(original_amount=amount, origination="2024-12", term_years=30, rate_pct=6)
        expenses = HomeExpenses(self.model, property_tax_annual=12_000, property_tax_growth_pct=0)
        return Home(owner, "House", 1_500_000, value_growth_pct=0, mortgage=mortgage, expenses=expenses)

    def separate(self):
        for person in self.people:
            us_profile(person).filing_status = FilingStatus.MARRIED_FILING_SEPARATELY

    def file(self):
        """Run, and return each 2026 return's mortgage interest and state and local taxes by its members' names."""
        returns = list(self.run_model().tax_returns.values())
        assert_conservation(self.model)
        self.filed = {"+".join(sorted(r.member_names)): r for r in returns if r.year == 2026}
        parts = {name: r.itemized_components for name, r in self.filed.items()}
        return {
            name: (round(p.get("mortgage_interest", 0), 2), round(p.get("salt", 0), 2)) for name, p in parts.items()
        }


class TestTheHome(_Home):
    def test_an_heir_deducts_what_is_paid_after_the_death(self):
        kim, _lee = self.household(heir="child")
        self.home(kim)
        kim.income.add(IncomeType.ORDINARY, 120_000)
        self.assertEqual(self.file(), {"Kim": (round(BEFORE, 2), 6_000), "Lee": (round(AFTER, 2), 6_000)})
        self.assertAlmostEqual(self.filed["Kim"].federal_tax, tax_of_a_single_return(BEFORE + 6_000), places=0)

    def test_a_joint_return_has_all_of_the_year(self):
        kim, _lee = self.household()
        self.home(kim)
        self.assertEqual(self.file(), {"Kim+Lee": (round(BEFORE + AFTER, 2), 12_000)})

    def test_the_average_balance_of_a_joint_return_is_the_years(self):
        # Pub. 936: 750,000 over the average of the year's twelve balances, not of each spouse's months.
        kim, _lee = self.household()
        self.home(kim, amount=1_000_000)
        paid = interest(13, 24, 1_000_000)
        average = paid / 0.06  # twelve months at a twelfth of 6%
        self.assertEqual(self.file()["Kim+Lee"][0], round(paid * 750_000 / average, 2))

    def test_separate_returns_have_a_part_each(self):
        kim, _lee = self.household()
        self.separate()
        self.home(kim)
        # Half of the limit each: 375,000 over the average balance of the months of each.
        half = round(375_000 * 0.06 / 2, 2)
        self.assertEqual(self.file(), {"Kim": (half, 6_000), "Lee": (half, 6_000)})

    def test_the_survivors_own_home_is_all_theirs(self):
        _kim, lee = self.household()
        self.separate()
        self.home(lee, amount=300_000)
        self.assertEqual(self.file(), {"Kim": (0, 0), "Lee": (round(interest(13, 24, 300_000), 2), 12_000)})

    def test_a_sale_by_the_heir_leaves_the_deceaseds_part(self):
        kim, _lee = self.household(heir="child")
        house = self.home(kim)
        self.events.append(LifeEvent(2026, "sale", house.sell, month=10))
        self.assertEqual(self.file()["Kim"], (round(BEFORE, 2), 6_000))

    def test_next_year_is_all_the_heirs(self):
        kim, lee = self.household(heir="child", end=2027)
        self.home(kim)
        self.file()
        (later,) = [r for r in self.model.run().tax_returns.values() if r.year == 2027]
        self.assertAlmostEqual(later.itemized_components["mortgage_interest"], interest(25, 36), places=2)
        self.assertEqual(salt_paid(lee), 12_000)

    def test_a_home_equity_line(self):
        kim, _lee = self.household(heir="child")
        house = self.home(kim, amount=100_000)
        HomeEquityLine(kim, home=house, credit_limit=50_000, balance=50_000, rate_pct=6, improvement_balance=50_000)
        # The line pays its interest only: 250 a month.
        parts = [round(interest(a, b, 100_000) + 1_500, 2) for a, b in ((13, 18), (19, 24))]
        self.assertEqual(self.file(), {"Kim": (parts[0], 6_000), "Lee": (parts[1], 6_000)})

    def test_a_death_in_the_first_month(self):
        kim, _lee = self.household(heir="child", dies=1, stage="pre_step")
        self.home(kim)
        self.assertEqual(self.file(), {"Kim": (0, 0), "Lee": (round(interest(13, 24), 2), 12_000)})

    def test_a_death_before_the_run(self):
        kim, _lee = self.household(heir="child")
        self.home(kim)
        kim.die()
        self.events = []
        self.assertEqual(self.file()["Lee"], (round(interest(13, 24), 2), 12_000))


class TestTwoDeathsInAYear(_Home):
    def three(self, *, separate=False, heir="spouse"):
        """Kim dies in April and Lee in October; Cat inherits from Lee."""
        kim, lee = self.household(heir=heir, dies=4)
        if separate:
            self.separate()
        cat = Person(kim.family, "Cat", None, 60, Spending(self.model, 0), birth="1990-02", state="TX")
        BankAccount(cat, company="Bank", balance=1_000_000, interest_pct=0)
        kim.estate_beneficiary, lee.estate_beneficiary = lee, cat
        self.events.append(LifeEvent(2026, "second death", lee.die, month=10))
        self.home(kim, amount=300_000)
        return [round(interest(a, b, 300_000), 2) for a, b in ((13, 15), (16, 21), (22, 24), (13, 21))]

    def test_spouses_with_a_joint_return(self):
        _first, _second, third, both = self.three()
        self.assertEqual(self.file(), {"Kim+Lee": (both, 9_000), "Cat": (third, 3_000)})

    def test_three_returns(self):
        for separate, heir in ((True, "spouse"), (False, "child")):
            with self.subTest(heir=heir):
                first, second, third, _both = self.three(separate=separate, heir=heir)
                self.assertEqual(self.file(), {"Kim": (first, 3_000), "Lee": (second, 6_000), "Cat": (third, 3_000)})


class TestTheStudentLoan(_Household):
    #: $40,000 at 6% over ten years, from the start of the run: payments 1 to 6 are made before the death.
    PAID = interest(1, 6, 40_000, term=120)

    def deducted(self, heir, kind, *, end=2027):
        kim, lee = self.household(heir=heir, end=end)
        for person in (kim, lee):
            person.income.add(IncomeType.ORDINARY, 60_000)
        self.events.append(LifeEvent(2027, "income", lee.income.add, IncomeType.ORDINARY, 60_000, month=1))
        self.loan = StudentLoan(kim, original_amount=40_000, term_years=10, rate_pct=6, loan_type=kind)
        found = {}
        for r in self.run_model().tax_returns.values():
            amount = r.adjustments.get("student_loan_interest", 0)
            found[r.year, "+".join(sorted(r.member_names))] = round(amount, 2)
        return found

    def test_the_borrower_deducts_what_they_paid(self):
        for kind in (StudentLoanType.PRIVATE, StudentLoanType.FEDERAL_UNSUBSIDIZED):
            with self.subTest(kind=kind):
                paid = round(self.PAID, 2)
                found = self.deducted("child", kind)
                self.assertEqual(found, {(2026, "Kim"): paid, (2026, "Lee"): 0, (2027, "Lee"): 0})
                found = self.deducted("spouse", kind)
                self.assertEqual(found, {(2026, "Kim+Lee"): paid, (2027, "Lee"): 0})

    def test_the_loan_is_still_paid(self):
        self.deducted("child", StudentLoanType.PRIVATE)
        self.assertGreater(self.loan.interest_paid_this_year, 2_000)

    def test_somebody_else_who_dies_leaves_the_borrowers_interest(self):
        kim, lee = self.household()
        lee.income.add(IncomeType.ORDINARY, 60_000)
        StudentLoan(lee, original_amount=40_000, term_years=10, rate_pct=6, loan_type=StudentLoanType.PRIVATE)
        (filed,) = self.run_model().tax_returns.values()
        whole = interest(1, 12, 40_000, term=120)
        self.assertAlmostEqual(filed.adjustments["student_loan_interest"], whole, places=2)
        self.assertEqual(kim.paid_in_last_year.student_loans, [])


if __name__ == "__main__":
    unittest.main()
