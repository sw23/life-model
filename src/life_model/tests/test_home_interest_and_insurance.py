# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which home costs of a year are deducted: the months of the run, the use of the loan, two homes, mortgage insurance.

* A run that starts in July files a return for July to December: six months of a property tax of $12,000 a year.
* Interest counts for what the loan paid for while it was owed (IRC §163(h)(3)(A) and (B)): paying a loan off, drawing on it
  or refinancing it later in the year changes nothing for the months before.
* The interest of the main home and one other home counts (§163(h)(4)(A)). The first home is the main one, with a loan or
  without, and the other is the one with the most interest. A couple with separate returns has two homes together.
* A loan from before December 16, 2017 keeps its $1,000,000 limit when it is refinanced, up to the old balance
  (§163(h)(3)(F)(ii)(I)). The months before keep all of it.
* From 2026, mortgage insurance premiums count like the interest (§163(h)(3)(E) and (F)(i)(III)), less 10% for each $1,000
  or part of it of adjusted gross income over $100,000 (separate returns: $500 and $50,000).

The loans cost 6%. A home equity line pays its interest each month, so $50,000 cost $250 a month.
"""

import unittest
from datetime import date

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.profile import us_profile
from ..countries.us.reconcile.reconciliation import schedule_lines
from ..countries.us.tax.deductions import deductible_mortgage_insurance
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..debt.heloc import HomeEquityLine
from ..debt.repayment import PaymentStrategy
from ..housing.home import Home, HomeExpenses, HomePurchase, Mortgage
from ..jurisdiction import Jurisdiction
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from .test_home_costs_of_a_decedent import interest


class _Homes(unittest.TestCase):
    def people(self, *, names=("Kim",), income=90_000, year=2026, month=1, years=1, status=None, married=True):
        """The household, with ``income`` for each in the first year; two people are a couple unless not ``married``."""
        config = FinancialConfig()
        config.model.economy.inflation = 0.0
        config.model.healthcare.medical_inflation_premium = 0.0
        self.model = LifeModel(
            start_year=year, start_month=month, end_year=year + years - 1, config=config, checks="strict"
        )
        self.events = []
        family = Family(self.model)
        people = [Person(family, n, None, 65, Spending(self.model, 0), birth="1980-02", state="TX") for n in names]
        for person in people:
            BankAccount(person, company="Bank", balance=3_000_000, interest_pct=0)
            if income:
                person.income.add(IncomeType.ORDINARY, income)
        if len(people) == 2 and married:
            people[0].get_married(people[1])
        if status is not None:
            for person in people:
                us_profile(person).filing_status = status
        return people if len(people) > 1 else people[0]

    def home(self, owner, amount=0, *, name="House", price=None, tax=0, purchase=None, origination="2024-12", **terms):
        loan = None
        if amount:
            since = {} if purchase else {"origination": origination}
            loan = Mortgage(original_amount=amount, term_years=30, rate_pct=6, **since, **terms)
        expenses = HomeExpenses(self.model, property_tax_annual=tax, property_tax_growth_pct=0)
        price = price or 2 * (amount or 100_000)
        down = HomePurchase(down_payment=price - amount) if purchase else None
        return Home(owner, name, price, value_growth_pct=0, mortgage=loan, expenses=expenses, purchase=down)

    def homes(self, *owners_and_amounts, **options):
        return [self.home(p, a, name=f"Home {i}", tax=1_000, **options) for i, (p, a) in enumerate(owners_and_amounts)]

    def insured(self, owner, amount=300_000, *, monthly=200, **options):
        """A home whose loan is 90% of its price, with a premium of $200 a month."""
        return self.home(owner, amount, price=round(amount / 0.9), pmi_monthly=monthly, **options)

    def at(self, month, action, stage="events"):
        self.events.append(LifeEvent(2026, f"event {len(self.events)}", action, month=month, stage=stage))

    def file(self, year=2026):
        """Run once, and return the returns of ``year`` by their members' names."""
        if self.events:
            LifeEvents(self.model, self.events)
            self.events = []
        self.returns = list(self.model.run().tax_returns.values())
        return {"+".join(r.member_names): r for r in self.returns if r.year == year}

    def part(self, name, year=2026):
        """One line of the itemized deductions of each return, in cents."""
        return {who: round(r.itemized_components.get(name, 0), 2) for who, r in self.file(year).items()}


class TestARunThatStartsMidYear(_Homes):
    def test_the_property_tax_of_the_months_of_the_run(self):
        house = self.home(self.people(month=7, years=2), 300_000, tax=12_000)
        filed = self.file()["Kim"].itemized_components
        self.assertEqual((filed["salt"], house.property_tax_paid_this_year), (6_000, 12_000))
        # The interest is of the same months: payments 19 to 24 of a loan of December 2024.
        self.assertAlmostEqual(filed["mortgage_interest"], interest(19, 24, 300_000), places=2)
        (later,) = [r for r in self.returns if r.year == 2027]
        self.assertEqual(later.itemized_components["salt"], 12_000)

    def test_a_purchase_and_a_sale_later_in_the_first_year(self):
        kim = self.people(month=7)
        house = self.home(kim, tax=12_000)
        self.at(9, lambda: self.home(kim, tax=12_000, name="New", purchase=True))
        self.at(10, house.sell)
        # July to September of the one, September to December of the other.
        self.assertEqual(self.part("salt"), {"Kim": 7_000})


class TestWhatTheLoanPaidFor(_Homes):
    def line(self, kim, *, improvements=50_000, **options):
        terms = {"credit_limit": 100_000, "balance": 50_000, "improvement_balance": improvements, "rate_pct": 6}
        return HomeEquityLine(kim, home=self.home(kim), **terms, **options)

    def test_a_line_paid_down_to_nothing(self):
        line = self.line(self.people(), payment_strategy=PaymentStrategy.FIXED, payment_monthly=9_000)
        # 250 on 50,000, then on 41,250, 32,456.25, 23,618.53, 14,736.62 and 5,810.31.
        balance, expected = 50_000.0, 0.0
        while balance > 0:
            due = balance * 0.005
            expected += due
            balance -= min(9_000 - due, balance)
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(expected, 2)})
        self.assertEqual(line.principal, 0)
        self.assertEqual(round(expected, 2), 839.36)

    def test_a_later_draw_for_something_else(self):
        kim = self.people()
        line = self.line(kim)
        self.at(12, lambda: line.draw(50_000))
        # Twelve months of 250 for the improvements; 250 more in December is for the other half.
        self.assertEqual(self.part("mortgage_interest"), {"Kim": 3_000})
        self.assertEqual(line.interest_paid_this_year, 3_250)

    def test_a_later_draw_for_improvements(self):
        kim = self.people()
        line = self.line(kim, improvements=0)
        self.at(12, lambda: line.draw(50_000, for_improvements=True))
        self.assertEqual(self.part("mortgage_interest"), {"Kim": 250})

    def test_a_refinance_without_cash(self):
        house = self.home(self.people(), 300_000)
        self.at(7, lambda: house.mortgage.refinance(6, term_years=30))
        filed = self.part("mortgage_interest")
        self.assertEqual(filed, {"Kim": round(house.mortgage.interest_paid_this_year, 2)})

    def test_a_refinance_with_cash_after_a_large_payment(self):
        # The loan of 300,000 is paid down to 50,000 in May, and refinanced in July for 200,000
        # more. January to June are all home debt; from July on, 50,000 is.
        kim = self.people()
        loan = self.home(kim, 300_000).mortgage
        paid = {}

        def pay_down():
            loan.prepay_surplus(date(2026, 5, 31), cash_floor=kim.bank_accounts[0].balance - 245_000)

        def refinance():
            paid["until July"], paid["balance"] = loan.interest_paid_this_year, loan.principal
            loan.refinance(6, term_years=30, cash_out=200_000)

        self.at(5, pay_down, stage="post_step")
        self.at(7, refinance)
        (deducted,) = self.part("mortgage_interest").values()
        self.assertAlmostEqual(deducted, paid["until July"] + 6 * paid["balance"] * 0.005, delta=1)

    def test_a_mortgage_paid_off(self):
        house = self.home(self.people(), 300_000)
        self.at(8, lambda: house.mortgage.pay_at_maturity(date(2026, 8, 1), interest_due=0))
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(interest(13, 19, 300_000), 2)})


def year_of(amount, first=13, last=24):
    return interest(first, last, amount)


class TestTwoHomes(_Homes):
    def test_the_first_and_the_one_with_the_most_interest(self):
        kim = self.people()
        homes = self.homes((kim, 200_000), (kim, 100_000), (kim, 300_000))
        found = []
        self.at(12, lambda: found.extend(US_TAX_SYSTEM.housing_items(h, kim, 2026).deductible_interest for h in homes))
        filed = self.file()["Kim"].itemized_components
        self.assertAlmostEqual(filed["mortgage_interest"], year_of(200_000) + year_of(300_000), places=2)
        self.assertEqual([part > 0 for part in found], [True, False, True])
        # Property tax is not limited to two homes (IRC §164(a)).
        self.assertEqual(filed["salt"], 3_000)

    def test_a_couple(self):
        kim, lee = self.people(names=("Kim", "Lee"), income=60_000)
        self.homes((kim, 200_000), (lee, 100_000), (lee, 300_000))
        self.assertEqual(self.part("mortgage_interest"), {"Kim+Lee": round(year_of(200_000) + year_of(300_000), 2)})

    def test_separate_returns_share_two_homes(self):
        separate = FilingStatus.MARRIED_FILING_SEPARATELY
        # The first of the couple's homes, and the other with the most interest: one each, or both of one spouse.
        for kims, lees, expected in (
            ((200_000,), (100_000, 150_000), (200_000, 150_000)),
            ((100_000,), (200_000, 150_000), (100_000, 200_000)),
            ((100_000, 200_000), (150_000,), (300_000, 0)),
            ((), (100_000, 150_000, 200_000), (0, 300_000)),
        ):
            with self.subTest(kims=kims, lees=lees):
                kim, lee = self.people(names=("Kim", "Lee"), income=60_000, status=separate)
                self.homes(*((kim, a) for a in kims), *((lee, a) for a in lees))
                parts = {"Kim": round(year_of(expected[0]), 2), "Lee": round(year_of(expected[1]), 2)}
                self.assertEqual(self.part("mortgage_interest"), parts)

    def test_a_loan_paid_off_does_not_change_the_choice(self):
        # The third home's interest to July is the least for the year, although it is more than the second's to July.
        kim = self.people()
        *_, third = self.homes((kim, 300_000), (kim, 200_000), (kim, 250_000))
        self.at(8, lambda: third.mortgage.pay_at_maturity(date(2026, 8, 1), interest_due=0))
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(year_of(300_000) + year_of(200_000), 2)})

    def test_a_home_sold_makes_room_for_another(self):
        kim = self.people()
        *_, third = self.homes((kim, 300_000), (kim, 200_000), (kim, 250_000))
        self.at(8, third.sell)
        expected = year_of(300_000) + year_of(250_000, 13, 19) + year_of(200_000, 20, 24)
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(expected, 2)})

    def test_two_homes_kept_after_a_third_is_sold_count_once_against_the_limit(self):
        kim = self.people()
        *_, third = self.homes((kim, 400_000), (kim, 300_000), (kim, 50_000))
        self.at(8, third.sell)
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(year_of(400_000) + year_of(300_000), 2)})

    def test_a_home_bought_can_take_the_place_of_another(self):
        kim = self.people()
        self.homes((kim, 300_000), (kim, 200_000))
        self.at(7, lambda: self.home(kim, 400_000, name="New", purchase=True))
        # The new loan is first paid in August; July is a month with three homes, two of them with a payment.
        expected = year_of(300_000) + year_of(200_000, 13, 18) + year_of(400_000, 1, 5)
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(expected, 2)})

    def test_no_insurance_on_a_third_home(self):
        kim = self.people()
        self.homes((kim, 300_000), (kim, 200_000))
        self.insured(kim, 100_000, name="Small")
        self.assertEqual(self.part("mortgage_insurance"), {"Kim": 0})


class TestTheMainHome(_Homes):
    """The first home is the main one."""

    def assert_interest(self, expected, year=2026, who="Kim"):
        self.assertEqual(self.part("mortgage_interest", year)[who], round(expected, 2))

    def test_with_the_least_interest(self):
        kim = self.people()
        self.homes((kim, 100_000), (kim, 200_000), (kim, 300_000))
        self.assert_interest(year_of(100_000) + year_of(300_000))

    def test_without_a_mortgage(self):
        kim = self.people()
        self.homes((kim, 0), (kim, 200_000), (kim, 300_000))
        self.assert_interest(year_of(300_000))

    def test_two_homes_count_whatever_is_owed_on_them(self):
        for amounts in ((0, 300_000), (300_000, 0), (200_000, 100_000)):
            with self.subTest(amounts=amounts):
                kim = self.people()
                self.homes(*((kim, amount) for amount in amounts))
                self.assert_interest(sum(year_of(amount) for amount in amounts if amount))

    def test_the_insurance_follows(self):
        for first, expected in ((0, 0), (100_000, 1_200)):
            with self.subTest(first=first):
                kim = self.people()
                if first:
                    self.insured(kim, first, monthly=100, name="Main")
                else:
                    self.home(kim)
                    self.insured(kim, 100_000, monthly=100, name="Small")
                self.homes((kim, 200_000), (kim, 300_000))
                self.assertEqual(self.part("mortgage_insurance"), {"Kim": expected})

    def test_of_a_couple(self):
        # The first spouse's first home, whoever is asked and in whichever order the homes were made.
        kim, lee = self.people(names=("Kim", "Lee"), income=60_000)
        cabin, flat = self.homes((lee, 300_000), (lee, 200_000))
        house = self.home(kim)
        found = []

        def ask():
            for home in (house, cabin, flat):
                found.append([US_TAX_SYSTEM.housing_items(home, p, 2026).deductible_interest > 0 for p in (kim, lee)])

        self.at(12, ask)
        self.assert_interest(year_of(300_000), who="Kim+Lee")
        self.assertEqual(found, [[False, False], [False, True], [False, False]])

    def test_sold_the_next_is_the_main_one(self):
        kim = self.people()
        first, *_ = self.homes((kim, 0), (kim, 100_000), (kim, 200_000), (kim, 300_000))
        self.at(8, first.sell)
        self.assert_interest(year_of(300_000) + year_of(100_000, 20, 24))

    def test_a_home_bought_comes_last(self):
        kim = self.people()
        self.homes((kim, 100_000), (kim, 200_000))
        self.at(7, lambda: self.home(kim, 0, name="New", purchase=True))
        self.assert_interest(year_of(100_000) + year_of(200_000))

    def test_a_home_bought_after_a_sale(self):
        # January to June the old main home and the most of the others; from July the first of the others.
        kim = self.people()
        first, *_ = self.homes((kim, 0), (kim, 100_000), (kim, 200_000))
        self.at(7, first.sell)
        self.at(7, lambda: self.home(kim, 0, name="New", purchase=True))
        self.assert_interest(year_of(200_000) + year_of(100_000, 19, 24))

    def test_stays_when_a_spouse_dies(self):
        for status in (None, FilingStatus.MARRIED_FILING_SEPARATELY):
            for who, left in ((0, "Lee"), (1, "Kim")):
                with self.subTest(status=status, dies=who):
                    people = self.people(names=("Kim", "Lee"), income=60_000, years=2, status=status)
                    first, *_ = self.homes((people[0], 0), (people[1], 200_000), (people[1], 300_000))
                    self.at(9, people[who].die)
                    filed = self.part("mortgage_interest")
                    self.assertAlmostEqual(sum(filed.values()), year_of(300_000), places=1)
                    self.assertIs(people[1 - who].homes_in_order[0], first)
                    (later,) = [r for r in self.returns if r.year == 2027]
                    self.assertEqual(later.member_names, (left,))
                    self.assertAlmostEqual(
                        later.itemized_components["mortgage_interest"], year_of(300_000, 25, 36), places=2
                    )

    def test_an_inherited_home_comes_after_the_heirs_own(self):
        kim, lee = self.people(names=("Kim", "Lee"), married=False)
        self.homes((kim, 300_000), (lee, 100_000), (lee, 200_000))
        self.at(9, kim.die)
        filed = self.part("mortgage_interest")
        self.assertEqual(filed["Kim"], round(year_of(300_000, 13, 20), 2))
        expected = year_of(100_000) + year_of(200_000, 13, 20) + year_of(300_000, 21, 24)
        self.assertEqual(filed["Lee"], round(expected, 2))

    def test_on_the_last_return_of_somebody_who_dies(self):
        kim, _lee = self.people(names=("Kim", "Lee"), married=False)
        self.homes((kim, 0), (kim, 200_000), (kim, 300_000))
        self.at(9, kim.die)
        filed = self.part("mortgage_interest")
        self.assertEqual(filed["Kim"], round(year_of(300_000, 13, 20), 2))
        self.assertEqual(filed["Lee"], round(year_of(300_000, 21, 24), 2))

    def test_with_no_one_to_inherit(self):
        kim = self.people()
        self.homes((kim, 0), (kim, 200_000), (kim, 300_000))
        self.at(9, kim.die)
        self.assert_interest(year_of(300_000, 13, 20))

    def test_a_line_on_a_home_of_somebody_else(self):
        kim, lee = self.people(names=("Kim", "Lee"), married=False)
        (theirs, *_) = self.homes((lee, 0), (kim, 100_000), (kim, 200_000))
        HomeEquityLine(kim, home=theirs, credit_limit=50_000, balance=50_000, improvement_balance=50_000, rate_pct=6)
        self.assert_interest(year_of(100_000) + year_of(200_000))


class TestALoanFromBefore2018(_Homes):
    """1,100,000 borrowed in December 2016 at 6%: about 930,000 is owed in 2026, all of it under the old limit."""

    def loan(self, **options):
        kim = self.people(income=300_000)
        return kim, self.home(kim, 1_100_000, origination="2016-12", **options).mortgage

    def test_refinanced_without_cash(self):
        _, loan = self.loan()
        self.at(7, lambda: loan.refinance(6, term_years=30))
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(loan.interest_paid_this_year, 2)})

    def test_refinanced_after_a_large_payment(self):
        # What is left after a payment of more than 200,000 is refinanced. All of the year's debt is from 2016.
        kim, loan = self.loan()
        cash = kim.bank_accounts[0]
        self.at(
            5,
            lambda: loan.prepay_surplus(date(2026, 5, 31), cash_floor=cash.balance - 400_000),
            stage="post_step",
        )
        self.at(7, lambda: loan.refinance(6, term_years=30))
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(loan.interest_paid_this_year, 2)})
        self.assertLess(loan.principal, 700_000)

    def test_refinanced_with_cash_for_improvements(self):
        # The cash of 200,000 is new debt, with no room under $750,000 beside the old: six months of it are over the limit.
        _, loan = self.loan()
        old = {}

        def refinance():
            old["balance"] = loan.principal
            loan.refinance(6, term_years=30, cash_out=200_000, cash_out_for_improvements=True)

        self.at(7, refinance)
        (deducted,) = self.part("mortgage_interest").values()
        balances = [start.balance for start in loan.lien.month_starts]
        allowed = sum(balances[:6]) + 6 * old["balance"]
        self.assertAlmostEqual(deducted, loan.interest_paid_this_year * allowed / sum(balances), places=2)

    def test_not_refinanced(self):
        _, loan = self.loan()
        self.assertEqual(self.part("mortgage_interest"), {"Kim": round(loan.interest_paid_this_year, 2)})


class TestThePhaseOut(unittest.TestCase):
    """The worksheet for line 8d of Schedule A: AGI over the threshold rounded up to the next step, a tenth for each."""

    def test_by_income(self):
        config = FinancialConfig()
        single, separate = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_SEPARATELY
        for status, income, left in (
            (single, 100_000, 1_000),
            (single, 100_000.004, 1_000),  # float noise, less than a cent
            (single, 100_425, 900),
            (single, 101_000, 900),
            (single, 102_025, 700),
            (single, 109_000, 100),
            (single, 109_001, 0),
            (single, 500_000, 0),
            (FilingStatus.MARRIED_FILING_JOINTLY, 104_500, 500),
            (separate, 50_000, 1_000),
            (separate, 50_425, 900),
            (separate, 52_025, 500),
            (separate, 54_500, 100),
            (separate, 54_501, 0),
        ):
            with self.subTest(status=status, income=income):
                self.assertAlmostEqual(deductible_mortgage_insurance(1_000, status, income, config), left, places=9)


class TestMortgageInsurance(_Homes):
    def test_from_2026_on(self):
        for year, expected in ((2025, 0), (2026, 2_400), (2027, 2_400)):
            with self.subTest(year=year):
                self.insured(self.people(year=year))
                self.assertEqual(self.part("mortgage_insurance", year), {"Kim": expected})

    def test_the_tax(self):
        # 2026, by hand: 90,000 of income, itemized; 5,800 on the first 50,400 and 22% of the rest.
        self.insured(self.people(), tax=12_000)
        filed = self.file()["Kim"]
        deducted = 12_000 + year_of(300_000) + 2_400
        self.assertAlmostEqual(filed.itemized_deductions, deducted, places=2)
        self.assertEqual(filed.deduction_taken, "itemized")
        self.assertAlmostEqual(filed.federal_tax, 5_800 + 0.22 * (90_000 - deducted - 50_400), places=2)
        # Interest on the loan that bought the home is deducted for the alternative minimum tax too (§56(e)).
        self.assertAlmostEqual(filed.alternative_minimum_taxable_income, 90_000 - deducted + 12_000, places=2)

    def test_the_lines_of_schedule_a(self):
        self.insured(self.people(income=104_500))
        filed = self.file()["Kim"]
        lines = schedule_lines(filed)["A"]
        self.assertEqual(lines["8d"], 1_200)
        self.assertAlmostEqual(lines["8e"], lines["8a"] + 1_200)
        self.assertEqual(lines["10"], lines["8e"])

    def test_one_phase_out_for_a_couple(self):
        # 60,000 each: over 109,000 together. On separate returns each is over 54,500.
        for status, income, expected in (
            (None, 60_000, {"Kim+Lee": 0}),
            (None, 51_000, {"Kim+Lee": 0.8 * 3_600}),
            (FilingStatus.MARRIED_FILING_SEPARATELY, 51_000, {"Kim": 0.8 * 2_400, "Lee": 0.8 * 1_200}),
        ):
            with self.subTest(status=status, income=income):
                kim, lee = self.people(names=("Kim", "Lee"), income=income, status=status)
                self.insured(kim)
                self.insured(lee, 200_000, monthly=100, name="Cabin")
                self.assertEqual(self.part("mortgage_insurance"), expected)

    def test_each_home_and_each_spouse_adds_up(self):
        kim, lee = self.people(names=("Kim", "Lee"), income=51_000)
        homes = [self.insured(kim), self.insured(lee, 200_000, monthly=100, name="Cabin")]
        found = []

        def ask():
            for person, home in zip((kim, lee), homes, strict=True):
                found.append(US_TAX_SYSTEM.housing_items(home, person, 2026).deductible_insurance)
                found.append(US_TAX_SYSTEM.housing_items(None, person, 2026).deductible_insurance)
                found.append(person.itemized_deduction_components()["mortgage_insurance"])

        self.at(12, ask)
        self.file()
        # Eleven months at the start of December, less a fifth for an income of 102,000.
        self.assertEqual([round(part, 2) for part in found], [1_760] * 3 + [880] * 3)

    def test_the_seller_and_the_buyer(self):
        kim = self.people()
        house = self.insured(kim)
        self.at(7, house.sell)
        self.at(7, lambda: self.insured(kim, monthly=100, name="New", purchase=True))
        # Six months of 200, and five of 100: the new loan is first paid in August.
        self.assertEqual(self.part("mortgage_insurance"), {"Kim": 1_700})

    def test_the_deceased_and_the_heir(self):
        kim, _lee = self.people(names=("Kim", "Lee"), married=False)
        self.insured(kim)
        self.at(9, kim.die)
        self.assertEqual(self.part("mortgage_insurance"), {"Kim": 1_600, "Lee": 800})

    def test_a_joint_return_in_the_year_of_a_death_has_all(self):
        kim, _lee = self.people(names=("Kim", "Lee"), income=40_000)
        self.insured(kim)
        self.at(9, kim.die)
        self.assertEqual(list(self.part("mortgage_insurance").values()), [2_400])

    def test_the_part_for_cash_spent_elsewhere(self):
        # Refinanced in January at 89% of the home's value: the old balance is home debt, the cash of 60,000 is not.
        loan = self.home(self.people(), 300_000, price=400_000).mortgage
        kept = {}

        def refinance():
            kept["old"] = loan.principal
            loan.refinance(6, term_years=30, cash_out=60_000)
            loan.pmi_monthly = 200

        self.at(1, refinance)
        (deducted,) = self.part("mortgage_insurance").values()
        average = sum(start.balance for start in loan.lien.month_starts) / 12
        self.assertAlmostEqual(deducted, 2_400 * kept["old"] / average, places=2)

    def test_the_debt_limit_does_not_cut_it(self):
        self.insured(self.people(), 900_000, monthly=500)
        self.assertEqual(self.part("mortgage_insurance"), {"Kim": 6_000})

    def test_a_contract_from_before_2007(self):
        for origination, expected in (("2006-12", 0), ("2007-01", 2_400)):
            with self.subTest(origination=origination):
                house = self.insured(self.people(), origination=origination)
                house.pmi_active = lambda: True  # the law ends it at the middle of the term, before 2026
                self.assertEqual(self.part("mortgage_insurance"), {"Kim": expected})

    def test_insurance_of_another_country(self):
        # The law names U.S. agencies and private insurance under the Homeowners Protection Act (§163(h)(4)(E)).
        house = self.insured(self.people())
        house.jurisdiction = Jurisdiction("CA")
        self.assertEqual(self.part("mortgage_insurance"), {"Kim": 0})
        self.assertEqual(house.mortgage.insurance_paid_this_year, 2_400)

    def test_a_run_that_starts_mid_year(self):
        self.insured(self.people(month=7))
        self.assertEqual(self.part("mortgage_insurance"), {"Kim": 1_200})


if __name__ == "__main__":
    unittest.main()
