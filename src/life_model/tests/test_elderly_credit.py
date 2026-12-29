# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The credit for the elderly (IRC §22; Schedule R (Form 1040) and its instructions).

Expected values are worked by hand from Schedule R in each test's comment. 2024 is the year most of them use: its
standard deduction leaves some tax on an AGI at which the credit is not yet zero, and from 2025 the senior deduction
does not.
"""

import unittest
from itertools import pairwise
from types import SimpleNamespace
from unittest import mock

from ..account.bank import BankAccount
from ..config.financial_config import default_financial_config
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.tax.credits import ReturnFacts, Student, apply_credits, elderly_credit
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.household import elderly_filers, nontaxable_social_security
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_household
from ..tax.income import IncomeType
from .spec_helpers import fixture_config, spec_of

S, J, H, M, Q = (
    FilingStatus.SINGLE,
    FilingStatus.MARRIED_FILING_JOINTLY,
    FilingStatus.HEAD_OF_HOUSEHOLD,
    FilingStatus.MARRIED_FILING_SEPARATELY,
    FilingStatus.QUALIFYING_SURVIVING_SPOUSE,
)


def year(y: int):
    return default_financial_config().for_year(y)


def schedule_r(status, filers, agi, benefits=0.0, tax=10_000.0, y=2024):
    facts = ReturnFacts(y, status, agi, tax, elderly_filers=filers, nontaxable_social_security=benefits)
    return elderly_credit(facts, year(y))


class TestScheduleR(unittest.TestCase):
    def test_the_first_example_of_the_2024_instructions(self):
        # Untaxed Social Security of 700, AGI 15,100: 5,000 - 700 - (15,100 - 7,500) / 2 = 500; 15% is 75, and the tax
        # left is 51. (Jesse is 58 and disabled with a disability pension over 5,000, so the figures are those of a
        # filer of 65.)
        line = schedule_r(S, 1, 15_100, benefits=700, tax=51)
        self.assertAlmostEqual(line.nonrefundable, 51)
        self.assertEqual(line.refundable, 0)
        self.assertAlmostEqual(line.detail["credit_before_limit"], 75)
        self.assertAlmostEqual(line.detail["agi_reduction"], 3_800)

    def test_the_second_example_of_the_2024_instructions(self):
        # Joint, both qualify: 7,500 - 2,000 - (29,350 - 10,000) / 2 is less than zero.
        line = schedule_r(J, 2, 29_350, benefits=2_000)
        self.assertEqual(line.total, 0)
        self.assertAlmostEqual(line.detail["agi_reduction"], 9_675)

    def test_the_initial_amount_and_the_threshold_of_each_status(self):
        # Lines 10 and 15, with an AGI 2,000 over the line 15 amount: (initial - 1,000) x 15%.
        for status, filers, agi, expected in (
            (S, 1, 9_500, 600),
            (H, 1, 9_500, 600),
            (Q, 1, 9_500, 600),
            (J, 1, 12_000, 600),  # one spouse under 65
            (J, 2, 12_000, 975),
        ):
            with self.subTest(status=status.name, filers=filers):
                self.assertAlmostEqual(schedule_r(status, filers, agi).nonrefundable, expected)

    def test_agi_under_the_threshold_takes_nothing_off(self):
        self.assertAlmostEqual(schedule_r(S, 1, 5_000).nonrefundable, 750)

    def test_the_income_limits_of_the_instructions(self):
        # The table "Income Limits": no credit at these AGIs or with this much untaxed Social Security.
        for status, filers, agi, benefits in ((S, 1, 17_500, 5_000), (J, 1, 20_000, 5_000), (J, 2, 25_000, 7_500)):
            with self.subTest(status=status.name, filers=filers):
                self.assertEqual(schedule_r(status, filers, agi).total, 0)
                self.assertGreater(schedule_r(status, filers, agi - 1).total, 0)
                self.assertEqual(schedule_r(status, filers, 0, benefits=benefits).total, 0)
                self.assertGreater(schedule_r(status, filers, 0, benefits=benefits - 1).total, 0)

    def test_the_amounts_are_the_same_in_every_year(self):
        config = default_financial_config()
        for y in (*config.model.published_years(), 2040):  # and a projected one
            with self.subTest(year=y):
                self.assertAlmostEqual(schedule_r(S, 1, 9_500, y=y).nonrefundable, 600)

    def test_a_config_without_it_has_no_credit(self):
        facts = ReturnFacts(2024, S, 9_500, 1_000, elderly_filers=1)
        self.assertIsNone(fixture_config().tax.federal.credits.elderly)
        self.assertEqual(elderly_credit(facts, fixture_config()).total, 0)


class TestOrder(unittest.TestCase):
    def test_after_the_care_credit_and_before_the_others(self):
        # Joint, one of 70 and one of 62, AGI 14,000, tax 1,300. Care 3,000 x 35% = 1,050; the credit for the elderly is
        # (5,000 - 2,000) x 15% = 450 and gets the 250 left; the education, saver's and child tax credits get none.
        facts = ReturnFacts(
            2024,
            J,
            14_000,
            1_300,
            regular_tax=1_300,
            earned_income=[14_000, 14_000],
            ages=[70, 62],
            care_persons=1,
            care_expenses=3_000,
            elderly_filers=1,
            students=[Student(4_000)],
            savers_contributions=[2_000, 0],
            ctc_children=1,
        )
        lines = {line.name: line for line in apply_credits(facts, year(2024))}
        self.assertAlmostEqual(lines["dependent_care_credit"].nonrefundable, 1_050)
        self.assertAlmostEqual(lines["elderly_credit"].nonrefundable, 250)
        self.assertAlmostEqual(lines["elderly_credit"].detail["credit_before_limit"], 450)
        for name in ("education_credits", "savers_credit", "child_tax_credit"):
            self.assertEqual(getattr(lines.get(name), "nonrefundable", 0), 0, name)

    def test_the_later_credits_get_what_it_leaves(self):
        # Single, AGI 16,000: (5,000 - 4,250) x 15% = 112.50. Tax 140, so the saver's credit, 50% of 1,000, gets 27.50.
        facts = ReturnFacts(
            2024, S, 16_000, 140, regular_tax=140, ages=[70], elderly_filers=1, savers_contributions=[1_000]
        )
        lines = {line.name: line for line in apply_credits(facts, year(2024))}
        self.assertAlmostEqual(lines["elderly_credit"].nonrefundable, 112.50)
        self.assertAlmostEqual(lines["savers_credit"].nonrefundable, 27.50)


class _Household(unittest.TestCase):
    def person(self, start_year, name="Lee", *, birth, family=None, birth_day=None):
        if family is None:
            self.model = LifeModel(start_year=start_year, end_year=start_year + 1)
            family = Family(self.model)
        born, month = map(int, birth.split("-"))
        age = start_year - born - (month > 1)
        person = Person(family, name, age, 60, Spending(self.model, 0), birth=birth, birth_day=birth_day)
        BankAccount(person, company="Bank", balance=50_000, interest_pct=0)
        return person

    def taxes(self, *members, status=S, **extra):
        return USFilingUnit(list(members), status).get_income_taxes_due(**extra)


class TestOnAReturn(_Household):
    def test_a_single_retiree_in_2024(self):
        # AGI 17,000 less 14,600 + 1,950 leaves 450, taxed 45. (5,000 - 4,750) x 15% = 37.50.
        lee = self.person(2024, birth="1954-06")
        lee.income.add(IncomeType.PENSION, 17_000)
        taxes = self.taxes(lee)
        self.assertAlmostEqual(taxes.federal, 45)
        self.assertAlmostEqual(taxes.credits_nonrefundable["elderly_credit"], 37.50)
        self.assertAlmostEqual(taxes.nonrefundable_credits, 37.50)

    def test_the_senior_deduction_leaves_it_no_tax_in_2025(self):
        lee = self.person(2025, birth="1955-06")
        lee.income.add(IncomeType.PENSION, 17_000)
        taxes = self.taxes(lee)
        self.assertEqual(taxes.federal, 0)
        self.assertNotIn("elderly_credit", taxes.credits_detail)

    def test_the_untaxed_part_of_social_security(self):
        # 200 of benefits, none taxed: (5,000 - 200 - 4,750) x 15% = 7.50.
        lee = self.person(2024, birth="1954-06")
        lee.income.add(IncomeType.PENSION, 17_000)
        lee.income.add_social_security(200, currency="USD", source_country="US")
        self.assertAlmostEqual(self.taxes(lee).credits_detail["elderly_credit"], 7.50)

    def test_the_repaid_premium_credit_is_part_of_the_limit(self):
        # Credit Limit Worksheet (line 21): line 18, which has Schedule 2's repayment. 2025: AGI 12,000 owes no tax
        # itself; (5,000 - 2,250) x 15% = 412.50, and the repayment is 375.
        lee = self.person(2025, birth="1955-06")
        lee.income.add(IncomeType.PENSION, 12_000)
        for repayment, expected in ((375, 375), (600, 412.50)):
            figures = {"repayment": repayment, "allowed": 0.0, "advance": repayment, "net": 0.0}
            with mock.patch("life_model.countries.us.tax.household.premium_tax_credit_figures", return_value=figures):
                taxes = self.taxes(lee)
            self.assertAlmostEqual(taxes.credits_nonrefundable["elderly_credit"], expected)

    def test_the_minimum_tax_is_part_of_the_limit(self):
        # 2025: AGI 12,000 and an ISO spread of 91,000. Form 6251: the standard deduction does not count, so 103,000 less
        # the 88,100 exemption is taxed at 26%, 3,874. The credit is (5,000 - 2,250) x 15%.
        lee = self.person(2025, birth="1955-06")
        lee.income.add(IncomeType.PENSION, 12_000)
        lee.income.add_memo("iso_spread", 91_000)
        taxes = self.taxes(lee)
        self.assertAlmostEqual(taxes.amt, 3_874)
        self.assertAlmostEqual(taxes.federal, taxes.amt)
        self.assertAlmostEqual(taxes.credits_nonrefundable["elderly_credit"], 412.50)

    def test_a_withdrawal_being_sized_counts(self):
        # 100 more of AGI: 10 more tax and 50 less in line 19, 7.50 of credit.
        lee = self.person(2024, birth="1954-06")
        lee.income.add(IncomeType.PENSION, 17_000)
        before, after = self.taxes(lee), self.taxes(lee, additional_income=100)
        self.assertAlmostEqual(after.credits_detail["elderly_credit"], 30)
        self.assertAlmostEqual((after.federal - after.credits) - (before.federal - before.credits), 10 + 7.50)

    def test_a_withdrawal_that_taxes_the_benefits_lowers_the_untaxed_part(self):
        # Single, 24,900 of other income and 200 of benefits: provisional income 25,000, nothing taxed. A withdrawal of
        # 100 taxes 50 of the benefits, so line 13a goes from 200 to 150.
        lee = self.person(2024, birth="1954-06")
        lee.income.add(IncomeType.PENSION, 24_900)
        lee.income.add_social_security(200, currency="USD", source_country="US")
        for extra, untaxed in ((0, 200), (100, 150)):
            unit = USFilingUnit([lee], S)
            unit.get_income_taxes_due(additional_income=extra)
            self.assertAlmostEqual(nontaxable_social_security(unit), untaxed)

    def test_a_roth_withdrawal_takes_nothing_off(self):
        # Untaxed under the tax code itself, so not in line 13b (§22(c)(3)(A)(ii)).
        lee = self.person(2024, birth="1954-06")
        lee.income.add(IncomeType.PENSION, 17_000)
        roth = RothIRA(lee, balance=20_000, growth_pct=0)
        roth.withdraw(5_000)
        self.assertAlmostEqual(self.taxes(lee).credits_detail["elderly_credit"], 37.50)


class TestWhoQualifies(_Household):
    def count(self, *members, status=S, dual_status=None):
        unit = USFilingUnit(list(members), status)
        if dual_status is not None:
            unit.abroad = SimpleNamespace(dual_status=dual_status)
        return elderly_filers(unit)

    def test_the_year_of_the_65th_birthday(self):
        # Attained the day before the birthday: a birth on January 1 counts for the year before (Schedule R
        # instructions, "Age 65").
        for birth, day, start, expected in (
            ("1959-12", None, 2024, 1),
            ("1960-01", None, 2024, 0),
            ("1960-01", 1, 2024, 1),
            ("1960-01", 2, 2024, 0),
            ("1960-02", 1, 2024, 0),
            ("1960-01", 1, 2023, 0),
        ):
            with self.subTest(birth=birth, day=day, year=start):
                self.assertEqual(self.count(self.person(start, birth=birth, birth_day=day)), expected)

    def test_a_couple(self):
        lee = self.person(2024, birth="1954-06")
        kim = self.person(2024, "Kim", birth="1962-06", family=lee.family)
        sam = self.person(2024, "Sam", birth="1955-06", family=lee.family)
        self.assertEqual(self.count(lee, kim, status=J), 1)
        self.assertEqual(self.count(lee, sam, status=J), 2)
        self.assertEqual(self.count(kim, status=S), 0)

    def test_a_married_person_needs_a_joint_return(self):
        # §22(e)(1); the spouses share a household. A head of household with a spouse is one married to a non-resident.
        lee = self.person(2024, birth="1954-06")
        self.assertEqual(self.count(lee, status=M), 0)
        self.assertEqual(self.count(lee, status=H), 1)
        lee.get_married(self.person(2024, "Kim", birth="1955-06", family=lee.family))
        self.assertEqual(self.count(lee, status=H), 0)

    def test_a_nonresident_alien_month(self):
        lee = self.person(2024, birth="1954-06")
        self.assertEqual(self.count(lee, dual_status=True), 0)  # §22(f)
        self.assertEqual(self.count(lee, dual_status=False), 1)

    def test_a_death_before_or_after_65(self):
        # Born in June 1959: 65 in June 2024. Kim dies in May, then in June. Both are on the joint return of the year.
        for months, expected in ((4, 1), (5, 2)):
            with self.subTest(months=months):
                lee = self.person(2024, birth="1954-03")
                kim = self.person(2024, "Kim", birth="1959-06", family=lee.family)
                lee.get_married(kim)
                for _ in range(months):
                    self.model.step()
                kim.die()
                self.assertEqual(self.count(lee, kim, status=J), expected)


def _run(spending, *, benefits=0, start=2024, pension=9_000):
    """A single filer of 70 living on a pension and, for the rest of the bills, IRA draws; ``benefits`` are Social
    Security benefits a year. The strict checks raise on a draw above the cash floor and on an unpaid tax."""
    claims = {}
    if benefits:
        claim = {"program": "social_security", "claim_age": 66.5, "pia_override_monthly": benefits / 12}
        claims = {"public_pensions": [claim]}
    person = {
        "id": "lee",
        "name": "Lee",
        "age": 70,
        "birth": f"{start - 70}-01",
        "retirement_age": 60,
        "spending": {"amount_annual": spending},
        "accounts": [
            {"kind": "bank", "balance": 0, "interest_pct": 0},
            {"kind": "traditional_ira", "balance": 60_000, "growth_pct": 0},
            {
                "kind": "pension",
                "company": "Example County",
                "vesting_years": 0,
                "benefit_annual": pension,
                "start_age": 60,
                "cola_pct": 0,
            },
        ],
        **claims,
    }
    meta = {"name": "elderly", "start_year": start, "end_year": start, "default_state": "TX"}
    built = build_household(spec_of({"meta": meta, "people": [person]}))
    built.model.checks = "strict"
    built.model.run()
    return built.people["lee"], built.model.tax_returns[start]


class TestTheYearEndDraw(unittest.TestCase):
    """The December IRA draw that pays the tax pays for the credit it takes away too."""

    def test_the_draw_covers_the_credit_it_takes_away(self):
        # 2024, bills of 17,000 and an AGI of 17,000 + t: t = 10% x (450 + t) - 15% x (250 - t / 2), so t = 7.50 / 0.825.
        lee, ret = _run(17_000)
        draw = 7.50 / 0.825
        self.assertAlmostEqual(ret.agi, 17_000 + draw, delta=0.01)
        self.assertAlmostEqual(ret.total_tax, draw, delta=0.01)
        self.assertAlmostEqual(ret.credits["elderly_credit"], 37.50 - 0.075 * draw, delta=0.01)
        self.assertAlmostEqual(lee.bank_account_balance, 0, delta=0.01)
        self.assertEqual(lee.debt, 0)

    def test_the_tax_has_no_cliff_or_cycle_where_the_credit_ends(self):
        # From no tax to no credit (AGI 17,500), with and without a little Social Security.
        for benefits in (0, 600):
            taxes = []
            for spending in range(16_400, 17_801, 100):
                with self.subTest(benefits=benefits, spending=spending):
                    lee, ret = _run(spending, benefits=benefits)
                    self.assertEqual(lee.debt, 0)
                    self.assertAlmostEqual(lee.bank_account_balance, 0, delta=0.01)
                    taxes.append(ret.total_tax)
            steps = [b - a for a, b in pairwise(taxes)]
            self.assertGreaterEqual(min(steps), -0.01)
            # 100 more to spend costs at most 17.5% of the draw that pays for it and its own tax.
            self.assertLessEqual(max(steps), 100 * 0.175 / 0.825 + 0.01)


if __name__ == "__main__":
    unittest.main()
