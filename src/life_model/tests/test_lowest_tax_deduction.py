# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The deduction, standard or itemized, that gives the lowest total tax.

IRC §63(b) and (e): a taxpayer who elects it itemizes, whatever the amount, and one who does not takes the standard
deduction. The Form 6251 instructions advise it ("you may be able to lower your total tax ... by claiming itemized
deductions ... even if your total itemized deductions are less than the standard deduction"), and Schedule A line 18
records it. The amounts below are worked by hand from the rate schedules (Rev. Proc. 2023-34 for 2024, Rev. Proc.
2025-32 for 2026) and Form 6251.
"""

import random
import unittest
from dataclasses import replace
from unittest import mock

from ..account.bank import BankAccount
from ..charity.donation import Donation
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax_unit import TaxUnit
from ..dependents.child import Child
from ..healthcare.medical_costs import MedicalCosts
from ..housing.home import Home, HomeExpenses
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..results import RunResult
from ..tax.income import IncomeType

SEPARATE = FilingStatus.MARRIED_FILING_SEPARATELY


def _model(year: int, *, years: int = 1, checks: str = "strict") -> LifeModel:
    return LifeModel(start_year=year, end_year=year + years - 1, checks=checks)


def _person(family, name="Avery", *, wages=0.0, iso=0.0, gifts=0.0, state="TX", bank=1_000_000.0, age=45) -> Person:
    """An adult with the year's wages and option exercise already on the ledger; cash gifts go out during the year."""
    person = Person(family, name, age, 90, Spending(family.model, base_annual=0), state=state)
    BankAccount(person, company="Bank", balance=bank, interest_pct=0)
    if wages:
        person.income.add_wages(wages, wages)
    if iso:
        person.income.add_memo("iso_spread", iso)
    if gifts:
        Donation(person, "Charity", annual_amount=gifts)
    return person


def _couple(year: int, first: dict, second: dict, *, separately: bool) -> "tuple[LifeModel, Person, Person]":
    model = _model(year)
    family = Family(model)
    a, b = _person(family, "Avery", **first), _person(family, "Blair", **second)
    a.get_married(b)
    if separately:
        a.filing_status = b.filing_status = SEPARATE
    return model, a, b


class TestSmallerItemizedDeduction(unittest.TestCase):
    """2024, single: $200,000 of wages, a $300,000 option spread and $12,000 of gifts, under the $14,600 standard
    deduction.

    Standard: AMTI 185,400 + 14,600 + 300,000 = 500,000, less 85,700 = 414,300; 28% less 2% of 232,600 = 111,352.
    Itemized: AMTI 188,000 + 300,000 = 488,000, less 85,700 = 402,300; 107,992. The regular tax on 188,000 is
    1,160 + 4,266 + 11,742.50 + 24% x 87,475 = 38,162.50, so the AMT is 69,829.50."""

    def setUp(self):
        self.model = _model(2024)
        self.person = _person(Family(self.model), wages=200_000, iso=300_000, gifts=12_000)

    def test_the_return_itemizes(self):
        self.model.step_year()
        r = self.person.tax_returns[2024]
        self.assertEqual(r.deduction_taken, "itemized")
        self.assertAlmostEqual(r.deduction, 12_000, places=2)
        self.assertAlmostEqual(r.taxable_income, 188_000, places=2)
        self.assertAlmostEqual(r.ordinary_tax, 38_162.50, places=2)
        self.assertAlmostEqual(r.amt, 69_829.50, places=2)
        self.assertAlmostEqual(r.federal_tax, 107_992, places=2)
        self.assertAlmostEqual(r.deduction_choice_saving, 111_352 - 107_992, places=2)
        self.assertAlmostEqual(self.person.stat_itemized_deductions, 12_000, places=2)
        # The tax was paid once, from the return that was filed.
        self.assertAlmostEqual(self.person.stat_taxes_paid, r.total_tax, places=2)

    def test_the_minimum_tax_credit_follows_the_deduction_taken(self):
        """Form 8801 Part I: on exclusion items alone the itemizing return has no AMT (26% x (188,000 - 85,700) is under
        its regular tax), so the whole 69,829.50 carries forward, not the 73,813.50 of the standard deduction."""
        self.model.step_year()
        self.assertAlmostEqual(self.person.tax_returns[2024].amt_credit_generated, 69_829.50, places=2)
        self.assertAlmostEqual(us_profile(self.person).amt_credit_carryforward, 69_829.50, places=2)

    def test_the_explanation_says_why(self):
        self.model.step_year()
        text = RunResult.from_model(self.model).explain(2024)
        self.assertIn(
            "why the itemized deduction: the smaller of the two (standard $14,600, itemized $12,000), which lowers the "
            "total tax by $3,360",
            text,
        )

    def test_the_checker_wants_a_saving_for_the_smaller_deduction(self):
        self.model.step_year()
        self.assertEqual(check_model(self.model, only=["deduction_choice"]), [])
        key = max(self.model.tax_returns)
        self.model.tax_returns[key] = replace(self.model.tax_returns[key], deduction_choice_saving=0.0)
        (found,) = check_model(self.model, only=["deduction_choice"])
        self.assertIn("took the smaller deduction (itemized 12,000.00) and saves nothing by it", found.message)

    def test_state_tax_does_not_depend_on_the_choice(self):
        for state in ("DEFAULT", "CA", "VA"):
            with self.subTest(state):
                self.person.state = state
                unit = TaxUnit([self.person]).coordinator.filing_unit("US").state
                self.assertAlmostEqual(unit._taxes_with(True).state, unit._taxes_with(False).state, places=6)


class TestSmallerStandardDeduction(unittest.TestCase):
    def test_gifts_the_floor_takes_from_an_itemizer(self):
        """2026, joint: $400,000 of wages, a $200,000 option spread, $36,000 of property tax and $2,000 of gifts. The
        0.5% floor (2,000) leaves an itemizer nothing of the gifts and the AMT adds the property tax back; the
        standard deduction comes with the non-itemizer's $2,000, which the AMT allows (§170(p)).

        Itemized 36,000: AMTI 600,000, less 140,200 = 459,800; 28% less 2% of 244,500 = 123,854.
        Standard 34,200: AMTI 365,800 + 32,200 + 200,000 = 598,000, less 140,200 = 457,800; 123,294."""
        model, a, b = _couple(2026, {"wages": 400_000, "iso": 200_000, "gifts": 2_000}, {}, separately=False)
        Home(a, "Home", 900_000, value_growth_pct=0, expenses=HomeExpenses(model, property_tax_annual=36_000))
        model.step_year()
        r = a.tax_returns[2026]
        self.assertAlmostEqual(r.itemized_deductions, 36_000, places=2)
        self.assertEqual(r.deduction_taken, "standard")
        self.assertAlmostEqual(r.deduction, 34_200, places=2)
        # 2,480 + 9,120 + 24,332 + 24% x 154,400
        self.assertAlmostEqual(r.ordinary_tax, 72_988, places=2)
        self.assertAlmostEqual(r.federal_tax, 123_294, places=2)
        self.assertAlmostEqual(r.deduction_choice_saving, 560, places=2)
        self.assertEqual(b.stat_itemized_deductions, 0)


class TestCreditsDecideToo(unittest.TestCase):
    def _aged_70(self, iso: float):
        """2025, single, 70: $8,000 of wages and $4,000 of gifts, against a standard deduction of $17,750. Schedule R:
        15% of 5,000 less half of the 500 over 7,500 = 712.50."""
        model = _model(2025)
        person = _person(Family(model), wages=8_000, iso=iso, gifts=4_000, age=70)
        model.step_year()
        return person.tax_returns[2025]

    def test_the_credit_for_the_elderly_covers_the_tax_of_the_larger_deduction(self):
        """Standard: AMTI 8,000 + 82,000, less 88,100 = 1,900; 26% is 494, which the credit covers. Itemizing takes the AMT
        away (86,000 is under the exemption) and saves nothing, so the return keeps the standard deduction."""
        r = self._aged_70(82_000)
        self.assertEqual(r.deduction_taken, "standard")
        self.assertAlmostEqual(r.amt, 494, places=2)
        self.assertAlmostEqual(r.credits_nonrefundable["elderly_credit"], 494, places=2)
        self.assertAlmostEqual(r.federal_tax, 0, places=2)
        self.assertEqual(r.deduction_choice_saving, 0)

    def test_the_credit_for_the_elderly_covers_part_of_it(self):
        """Standard: 26% of 3,900 = 1,014, less 712.50 = 301.50. Itemized: AMTI 88,000 is under the exemption, and the
        gifts and the senior deduction leave no taxable income. The saving is after the credit: 301.50, not 1,014."""
        r = self._aged_70(84_000)
        self.assertEqual(r.deduction_taken, "itemized")
        self.assertAlmostEqual(r.amt, 0, places=2)
        self.assertAlmostEqual(r.federal_tax, 0, places=2)
        self.assertAlmostEqual(r.deduction_choice_saving, 301.50, places=2)

    def test_a_minimum_tax_credit_worth_more_when_itemizing(self):
        """2026, single: $200,000 of wages, $15,000 of gifts and a minimum tax credit of $50,000 carried in; no AMT.

        Standard 16,100 + 1,000: regular tax 36,494, tentative minimum tax 26% x (199,000 - 90,100) = 28,314, credit 8,180.
        Itemized 15,000 - 1,000: regular tax 37,238, tentative minimum tax 26% x (186,000 - 90,100) = 24,934, credit
        12,304. The regular tax plus the AMT is lower with the standard deduction; the total is not."""
        model = _model(2026)
        person = _person(Family(model), wages=200_000, gifts=15_000)
        us_profile(person).amt_credit_carryforward = 50_000
        model.step_year()
        r = person.tax_returns[2026]
        self.assertEqual(r.deduction_taken, "itemized")
        self.assertAlmostEqual(r.ordinary_tax, 37_238, places=2)
        self.assertEqual(r.amt, 0)
        self.assertAlmostEqual(r.credits["minimum_tax_credit"], 12_304, places=2)
        self.assertAlmostEqual(r.federal_tax, 24_934, places=2)
        self.assertAlmostEqual(r.deduction_choice_saving, 28_314 - 24_934, places=2)
        self.assertAlmostEqual(us_profile(person).amt_credit_carryforward, 50_000 - 12_304, places=2)

    def test_a_credit_added_later_is_in_the_comparison(self):
        """The totals compared are the finished returns': a further credit, here a refundable one that only the standard
        deduction gets, changes the choice when it is worth more than the $3,360 that itemizing saves."""
        from ..countries.us.tax import credits

        def credit(amount):
            def line(facts, config):
                # The regular tax is 37,538.50 with the standard deduction and 38,162.50 itemizing.
                return credits.CreditLine("later_credit", refundable=amount if facts.regular_tax < 38_000 else 0.0)

            return line

        for amount, taken in ((3_000, "itemized"), (4_000, "standard")):
            with (
                self.subTest(amount=amount),
                mock.patch.object(credits, "CREDITS", (*credits.CREDITS, credit(amount))),
            ):
                model = _model(2024)
                person = _person(Family(model), wages=200_000, iso=300_000, gifts=12_000)
                model.step_year()
                self.assertEqual(person.tax_returns[2024].deduction_taken, taken)


class TestEqualTotalsKeepTheLargerDeduction(unittest.TestCase):
    def test_nothing_to_itemize(self):
        """The AMT adds the standard deduction back, so without itemized deductions the total is the same either way."""
        model = _model(2024)
        person = _person(Family(model), wages=200_000, iso=300_000)
        model.step_year()
        r = person.tax_returns[2024]
        self.assertGreater(r.amt, 0)
        self.assertEqual((r.deduction_taken, r.deduction_choice_saving), ("standard", 0.0))

    def test_only_state_and_local_taxes_to_itemize(self):
        model = _model(2026)
        person = _person(Family(model), wages=300_000, iso=400_000)
        Home(person, "Home", 900_000, value_growth_pct=0, expenses=HomeExpenses(model, property_tax_annual=30_000))
        model.step_year()
        r = person.tax_returns[2026]
        self.assertGreater(r.amt, 0)
        self.assertEqual((r.deduction_taken, r.deduction_choice_saving), ("itemized", 0.0))

    def test_the_second_return_is_figured_only_where_it_can_win(self):
        for iso, figured in ((0, 1), (300_000, 2)):
            with self.subTest(iso=iso):
                model = _model(2024)
                person = _person(Family(model), wages=200_000, iso=iso)
                unit = TaxUnit([person]).coordinator.filing_unit("US").state
                with mock.patch.object(
                    USFilingUnit, "_taxes_with", autospec=True, side_effect=USFilingUnit._taxes_with
                ) as f:
                    unit.get_income_taxes_due()
                self.assertEqual(f.call_count, figured)


class TestSeparateReturnsChooseTogether(unittest.TestCase):
    """§63(c)(6)(A): when either spouse itemizes on a separate return, the other's standard deduction is zero."""

    def _settled(self, year, first, second):
        model, a, b = _couple(year, first, second, separately=True)
        model.step_year()
        self.assertEqual(check_model(model, only=["deduction_choice", "return_identities"]), [])
        return a.tax_returns[year], b.tax_returns[year]

    def test_both_take_the_standard_deduction_when_that_is_cheaper_for_the_two(self):
        """2026: each earns $100,000; one gave $20,000, which is $19,500 itemized against $17,100. Itemizing would save
        that spouse 22% of 2,400 = $528 and cost the other 22% of 16,100 = $3,542."""
        a, b = self._settled(2026, {"wages": 100_000, "gifts": 20_000}, {"wages": 100_000})
        self.assertEqual([a.deduction_taken, b.deduction_taken], ["standard", "standard"])
        self.assertAlmostEqual(a.deduction, 17_100, places=2)
        self.assertAlmostEqual(b.deduction, 16_100, places=2)
        for r in (a, b):
            self.assertAlmostEqual(r.deduction_choice_saving, 3_542 - 528, places=2)

    def test_the_order_of_the_spouses_does_not_matter(self):
        b, a = self._settled(2026, {"wages": 100_000}, {"wages": 100_000, "gifts": 20_000})
        self.assertEqual([a.deduction_taken, b.deduction_taken], ["standard", "standard"])
        self.assertAlmostEqual(a.deduction_choice_saving, 3_014, places=2)

    def test_both_itemize_when_that_is_cheaper_for_the_two(self):
        a, b = self._settled(2026, {"wages": 200_000, "gifts": 60_000}, {"wages": 20_000})
        self.assertEqual([a.deduction_taken, b.deduction_taken], ["itemized", "itemized"])
        self.assertAlmostEqual(a.deduction, 59_000, places=2)
        self.assertEqual((b.standard_deduction, b.deduction), (0, 0))
        self.assertEqual(a.deduction_choice_saving, 0)

    def test_both_itemize_against_the_minimum_tax(self):
        """2024: the first spouse is the single filer above ($12,000 of gifts against $14,600; 28% of the difference
        between nothing and 12,000 is $3,360) and the other has no income to lose a standard deduction on."""
        a, b = self._settled(2024, {"wages": 200_000, "iso": 300_000, "gifts": 12_000}, {})
        self.assertEqual([a.deduction_taken, b.deduction_taken], ["itemized", "itemized"])
        self.assertAlmostEqual(a.deduction_choice_saving, 3_360, places=2)
        self.assertEqual(b.standard_deduction, 0)

    def test_the_explanation_names_the_couple(self):
        model, _a, _b = _couple(2026, {"wages": 100_000, "gifts": 20_000}, {"wages": 100_000}, separately=True)
        model.step_year()
        text = RunResult.from_model(model).explain(2026)
        self.assertEqual(
            text.count(
                "why the standard deduction: both spouses must take the same kind, and this one lowers their total tax "
                "by $3,014"
            ),
            2,
        )

    def test_before_the_year_end_each_return_is_figured_with_the_couples_choice(self):
        _, a, b = _couple(2026, {"wages": 100_000}, {"wages": 100_000}, separately=True)
        us_profile(a).charitable_carryforwards = [(2025, 20_000)]
        for person in (a, b):
            before = [(e.income_type, e.amount) for e in b.income.entries]
            taxes = TaxUnit([person]).get_income_taxes_due()
            self.assertFalse(taxes.itemize)
            self.assertGreater(taxes.deduction_choice_saving, 0)
            self.assertEqual([(e.income_type, e.amount) for e in b.income.entries], before)
        self.assertIsNone(us_profile(a).separate_deduction_choice)

    def test_the_year_of_a_death(self):
        """The survivor and the deceased spouse, on separate returns for the year, take the same kind too: $17,000 of
        gifts itemized would leave the other return, with $100,000 of wages, no deduction."""
        for died in (0, 1):
            with self.subTest(died=died):
                model, *people = _couple(2026, {"wages": 100_000, "gifts": 20_000}, {"wages": 100_000}, separately=True)
                model.step()
                people[died].die()
                while model.year == 2026 and model.running:
                    model.step()
                returns = {r.member_names: r.deduction_taken for (y, _), r in model.tax_returns.items() if y == 2026}
                self.assertEqual(returns, {("Avery",): "standard", ("Blair",): "standard"})


class TestWithdrawalSizing(unittest.TestCase):
    def test_a_draw_that_pays_the_tax_is_exact_on_both_sides_of_the_switch(self):
        """The draw that pays the year's tax is sized against the lower of the two totals; which one that is changes with
        the draw. The banks end the year empty, with nothing left over and no debt."""
        kinds = set()
        for iso in range(20_000, 120_000, 5_000):
            with self.subTest(iso=iso):
                model = _model(2024)
                person = _person(Family(model), wages=60_000, iso=iso, gifts=12_000, bank=12_000, age=62)
                TraditionalIRA(person, balance=1_000_000)
                model.step_year()
                r = person.tax_returns[2024]
                kinds.add(r.deduction_taken)
                self.assertGreater(r.ira_distributions_taxable, 0)
                self.assertAlmostEqual(person.bank_account_balance, 0, delta=0.01)
                self.assertAlmostEqual(person.debt, 0, delta=0.01)
        self.assertEqual(kinds, {"standard", "itemized"})


class TestShortcutIsExact(unittest.TestCase):
    """Figuring the smaller deduction only where the AMT, a minimum tax credit or a net operating loss is in play gives
    the return that always figuring both gives, over random returns with every credit."""

    STATUSES = (FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY, FilingStatus.HEAD_OF_HOUSEHOLD, SEPARATE)
    PLAIN = (IncomeType.INTEREST, IncomeType.PENSION, IncomeType.QUALIFIED_DIVIDEND, IncomeType.LONG_TERM_CAPITAL_GAIN,
             IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.PRETAX_DISTRIBUTION)  # fmt: skip

    def _random_unit(self, rng: random.Random, config: dict):
        year = rng.choice((2024, 2025, 2026))
        model = LifeModel(start_year=year, end_year=year, config=config.get(year))
        config.setdefault(year, model.config)
        family = Family(model)
        status = rng.choice(self.STATUSES)
        married = status in (FilingStatus.MARRIED_FILING_JOINTLY, SEPARATE)

        def money(low, high):
            return low * (high / low) ** rng.random()

        people = []
        for name in ("Avery", "Blair")[: 1 + married]:
            state = rng.choice(("TX", "CA", "NY", "DEFAULT"))
            person = _person(family, name, wages=money(5_000, 600_000) if rng.random() < 0.7 else 0, state=state)
            person.age = rng.randint(25, 80)
            for kind in self.PLAIN:
                if rng.random() < 0.2:
                    person.income.add(kind, money(100, 200_000), source="test")
            if rng.random() < 0.2:
                person.income.add(IncomeType.SELF_EMPLOYMENT, money(500, 300_000), source="self_employment")
            if rng.random() < 0.3:
                person.income.add_memo("iso_spread", money(5_000, 2_000_000))
            profile = us_profile(person)
            if rng.random() < 0.5:
                profile.charitable_carryforwards = [(year - 1, money(500, 60_000))]
            if rng.random() < 0.15:
                profile.amt_credit_carryforward = money(500, 80_000)
            if rng.random() < 0.1:
                profile.net_operating_loss_carryforward = money(500, 200_000)
            if rng.random() < 0.3:
                MedicalCosts(person, annual_cost=money(1_000, 60_000)).stat_medical_costs = money(1_000, 60_000)
            if rng.random() < 0.3:
                profile.elective_deferrals_ytd = rng.randint(100, 5_000)
            people.append(person)
        if married:
            people[0].get_married(people[1])
        for person in people:
            person.filing_status = status
        for index in range(rng.choice((0, 0, 1, 2, 3))):
            child = Child(people[0], f"Kid {index}", birth_year=year - rng.randint(0, 21), cost_annual=0)
            child.care_expenses_this_year = rng.choice((0, 3_000, 9_000))
            child.education_expenses_this_year = rng.choice((0, 4_000, 12_000))
        return USFilingUnit(people if status is FilingStatus.MARRIED_FILING_JOINTLY else people[:1], status)

    def test_random_returns(self):
        rng = random.Random(20_26)
        config: dict = {}
        smaller = {True: 0, False: 0}
        credits = set()
        for case in range(400):
            unit = self._random_unit(rng, config)
            taxes = unit.get_income_taxes_due()
            self.assertAlmostEqual(unit.agi(), max(taxes.total_income, 0.0), places=1)
            with mock.patch.object(USFilingUnit, "_smaller_deduction_may_win", lambda self, taxes: True):
                full = unit.get_income_taxes_due()
            with self.subTest(case=case, status=unit.filing_status.name):
                self.assertAlmostEqual(taxes.total, full.total, places=2)
                self.assertEqual(taxes.itemize, full.itemize)
            if unit.filing_status is not SEPARATE:
                other = unit._taxes_with(not taxes.itemize)
                self.assertGreaterEqual(other.total, taxes.total - 0.01)
                if taxes.deduction_choice_saving:
                    smaller[taxes.itemize] += 1
            credits |= set(taxes.credits_detail)
        self.assertGreater(min(smaller.values()), 0, smaller)
        self.assertLessEqual({"child_tax_credit", "minimum_tax_credit", "savers_credit", "education_credits"}, credits)


if __name__ == "__main__":
    unittest.main()
