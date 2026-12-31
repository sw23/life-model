# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The ``ira_basis`` invariant: what the year's Forms 8606 left untaxed is off the basis in the IRAs they are for (line 14 is
line 3 less line 13), and the forms are what the year's records make of them."""

import unittest
import warnings
from unittest import mock

from ..charity.donation import Donation, DonationType
from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.ira_year import Form8606, InheritedIRAYear
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..countries.us.policies import convert_to_roth
from ..countries.us.profile import USProfile, us_profile
from ..countries.us.tax import household
from ..invariants import check_model
from ..lifeevents import LifeEvents
from .test_inherited_ira_basis import _Case


class TestTheCheck(_Case):
    def household(self):
        self.start(2027)
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=100_000, nondeductible_basis=50_000, growth_pct=0)
        self.own = TraditionalIRA(bo, balance=100_000, nondeductible_basis=10_000, growth_pct=0)
        self.at(1, alex.die)
        self.at(6, lambda: withdraw_from_traditional_iras(bo, 20_000), 2027)
        self.finish()

    def found(self):
        return [round(v.amount, 2) for v in check_model(self.model) if v.invariant == "ira_basis"]

    def test_basis_from_nowhere(self):
        self.household()
        self.own.nondeductible_basis += 100
        self.assertEqual(self.found(), [100])

    def test_basis_moved_to_another_form(self):
        self.household()
        (inherited,) = self.inherited()
        self.own.nondeductible_basis += 100
        inherited.basis -= 100
        self.assertEqual(sorted(self.found()), [-100, 100])

    def test_an_account_opened_in_the_run(self):
        self.start(2028)
        bo = self.person("Bo", age=62)
        self.at(6, lambda: TraditionalIRA(bo, balance=50_000, nondeductible_basis=20_000), 2027)
        self.at(9, lambda: withdraw_from_traditional_iras(bo, 10_000), 2027)
        self.finish()

    def test_basis_left_when_the_money_is_gone(self):
        # After a loss the last payment cannot return all of it; what is left ends with the account.
        self.start(2028)
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=8_000, nondeductible_basis=8_000, growth_pct=-50)
        self.at(2, alex.die)
        self.at(6, lambda: InheritedPretaxAccount.withdraw_for(bo, 8_000))
        self.finish()
        self.assertEqual(self.agi("Bo"), 0)

    def test_a_run_that_nobody_survives(self):
        # Checked after the run: what 2026 noted of Alex's IRA is gone by the death in 2028.
        self.start(2030)
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=40_000, nondeductible_basis=20_000, growth_pct=0)
        TraditionalIRA(bo, balance=10_000, nondeductible_basis=1_000, growth_pct=0)
        self.at(6, bo.die, 2026)
        self.at(6, lambda: withdraw_from_traditional_iras(alex, 10_000), 2026)
        self.at(3, alex.die, 2028)
        self.finish()

    def test_withdrawals_between_two_years(self):
        # Made after December's month and before January's: they are the new year's.
        self.start(2027)
        bo = self.person("Bo", age=62)
        TraditionalIRA(bo, balance=100_000, nondeductible_basis=50_000, growth_pct=0)
        withdraw_from_traditional_iras(bo, 10_000)
        self.model.step_year()
        withdraw_from_traditional_iras(bo, 10_000)
        self.model.step()
        self.assertEqual(self.found(), [])
        self.finish()
        self.assertAlmostEqual(self.agi("Bo", 2027), 5_000)


def _violations(case) -> list:
    """Run the household of ``case`` to its end: what the check finds."""
    case.model.checks = "warn"
    LifeEvents(case.model, case.events)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        case.model.run()
    return check_model(case.model, only=["ira_basis"])


class TestTheForms(_Case):
    """A form that is divided wrongly is found, though the basis in the IRAs is what it leaves."""

    def household(self):
        """Alex, who converts and dies in May, leaves an IRA to Bo, the spouse, and one to Cy; each draws."""
        self.start()
        alex, bo, cy = self.person("Alex"), self.person("Bo", age=62), self.person("Cy", age=40)
        alex.get_married(bo)
        for basis in (30_000, 10_000):
            TraditionalIRA(alex, balance=100_000, nondeductible_basis=basis, growth_pct=12)
        TraditionalIRA(bo, balance=100_000, nondeductible_basis=5_000, growth_pct=12)
        alex.traditional_iras[1].beneficiary = cy
        RothIRA(alex, growth_pct=0)
        self.at(2, lambda: convert_to_roth(alex, 30_000))
        self.at(5, alex.die)
        self.at(8, lambda: withdraw_from_traditional_iras(bo, 20_000))
        self.at(8, lambda: InheritedPretaxAccount.withdraw_for(cy, 20_000))

    def found(self) -> set:
        """Whose forms the check finds wrong."""
        people = {person.unique_id: person.name for person in [*self.family.members, *self.model.deceased_people]}
        return {people[v.person_id] for v in _violations(self) if "Form 8606" in v.message}

    def test_right(self):
        self.household()
        self.assertEqual(self.found(), set())

    def test_the_share_of_the_day(self):
        self.household()
        with (
            mock.patch.object(Form8606, "figure", lambda self, contributed=None: None),
            mock.patch.object(InheritedIRAYear, "figure", lambda self: None),
        ):
            self.assertEqual(self.found(), {"Alex", "Bo", "Cy"})

    def test_an_inherited_ira_taxed_in_full(self):
        def in_full(form):
            for distribution in form.distributions:
                distribution.tax(0.0)

        self.household()
        with mock.patch.object(InheritedIRAYear, "figure", in_full):
            self.assertEqual(self.found(), {"Cy"})

    def test_a_value_without_the_year_s_distributions(self):
        def untaxed(form, basis, more=0.0, to_come=0.0):
            return (form.distributed + more) * min(1.0, basis / (form.value + to_come))

        self.household()
        with mock.patch.object(Form8606, "_untaxed", untaxed):
            self.assertLessEqual({"Alex", "Bo"}, self.found())

    def test_a_survivor_s_form_before_the_late_spouse_s(self):
        def living_first(members):
            return sorted(members, key=lambda member: member.is_deceased)

        self.household()
        with mock.patch.object(household, "in_order_of_their_forms", living_first):
            self.assertEqual(self.found(), {"Bo"})

    def test_a_limited_deduction_without_the_worksheet(self):
        # Wages of 86,000 let half of the 8,600 be deducted. Pub. 590-B, Worksheet 1-1, counts all of it as basis.
        def by_the_form(form, *, contributed=None, **terms):
            return figure(form, **terms)

        self.start()
        bo = self.person("Bo", 86_000, age=62, covered=True)
        TraditionalIRA(bo, balance=100_000, nondeductible_basis=20_000, growth_pct=0).contribute(8_600)
        self.at(6, lambda: withdraw_from_traditional_iras(bo, 5_000))
        figure = Form8606.untaxed
        with mock.patch.object(Form8606, "untaxed", by_the_form):
            self.assertEqual(self.found(), {"Bo"})


class TestCharitableDistributions(_Case):
    """Amy, 72, has 50,000 of wages, puts 5,000 in an IRA and gives 8,000 from it, in 2026 and in 2027. 3,000 deducted at 71
    have not offset a gift: all of the first is taxed, and of the second the 5,000 deducted for 2027 (IRC §408(d)(8)(A))."""

    def household(self, *, basis=0):
        self.start(2027)
        self.amy = self.person("Amy", 50_000, age=72)
        ira = TraditionalIRA(self.amy, balance=200_000, nondeductible_basis=basis, growth_pct=0)
        us_profile(self.amy).deducted_after_70_half = 3_000
        Donation(self.amy, "Charity", 8_000, DonationType.QCD)
        for year in (2026, 2027):
            self.at(6, lambda: ira.contribute(5_000), year)

    def years(self) -> "list[int]":
        found = _violations(self)
        self.assertTrue(all("charit" in violation.message for violation in found), found)
        self.assertLessEqual({violation.person_id for violation in found}, {self.amy.unique_id})
        return sorted({violation.year for violation in found})

    def test_right(self):
        for basis in (0, 20_000, 200_000):
            with self.subTest(basis=basis):
                self.household(basis=basis)
                self.assertEqual(self.years(), [])

    def test_the_offset_never_taxed(self):
        self.household()
        with mock.patch.object(Form8606, "tax_gifts", lambda self, deducted=0.0, **terms: None):
            self.assertIn(2027, self.years())

    def test_the_year_s_deduction_counted_twice(self):
        def twice(form, deducted=0.0, **terms):
            tax_gifts(form, 2 * deducted, **terms)

        self.household()
        tax_gifts = Form8606.tax_gifts
        with mock.patch.object(Form8606, "tax_gifts", twice):
            self.assertIn(2027, self.years())

    def test_what_is_left_not_carried_on(self):
        self.household()
        with mock.patch.object(USProfile, "deducted_after_70_half_now", lambda self: self.deducted_after_70_half):
            self.assertIn(2027, self.years())


if __name__ == "__main__":
    unittest.main()
