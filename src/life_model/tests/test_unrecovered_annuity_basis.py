# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""After-tax money an annuity or a pension had not paid back when it ended with a life is an itemized deduction: the
annuitant's in their last taxable year (IRC §72(b)(3)(A), §72(d)(1)(B)(ii)), or, after a guarantee, the heir's in the
year of the last payment (§72(b)(3)(B)).

Worked figures. $100,000 at 65 for $500 a month: Table V's multiple is 20.0, so 100,000 / 120,000 of each payment is
untaxed, $416.67. Death in the 37th month leaves 100,000 - 37 x 416.67 = $84,583.33. A pension with $62,400 of the
employee's own money: Table 1 of IRS Pub. 575 gives 260 payments at 65, so $240 a month; after 37 it is $53,520.
"""

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..insurance.annuity import Annuity, AnnuityPayoutType, AnnuityType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..people.types import MortalityMode
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config

CERTAIN = AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN
JOINT = AnnuityPayoutType.JOINT_AND_SURVIVOR


def _model(years=6, **more) -> LifeModel:
    return LifeModel(start_year=2027, end_year=2026 + years, checks="strict", **more)


def _person(family, name="Ann", *, age=65, death_age=None, **more) -> Person:
    model = family.model
    dies = {} if death_age is None else {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": death_age}
    person = Person(family, name, age, 60, Spending(model, 0), **dies, **more)
    BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
    return person


def _annuity(person, **contract) -> Annuity:
    contract = {"payout_monthly": 500, "basis": 100_000, "in_payout": True, **contract}
    return Annuity(person, annuity_type=AnnuityType.IMMEDIATE, **contract)


def _pension(person, **plan) -> Pension:
    plan = {"benefit_annual": 24_000, "employee_basis": 62_400, "start_age": 65, **plan}
    return Pension(person, company="Plan", vesting_years=0, **plan)


def _deducted(person) -> dict[int, float]:
    return {year: round(amount, 2) for year, amount in person.profile("US").unrecovered_annuity_basis.items()}


class TestTheAnnuitantsLastReturn(unittest.TestCase):
    def _run(self, contract, *, married=False, income=60_000):
        model = _model()
        family = Family(model)
        ann, heir = _person(family, death_age=68), _person(family, "Heir", age=60)
        if married:
            ann.get_married(heir)
        contract(ann)
        # Income in the short last year too: paid in January.
        _pension(ann, benefit_annual=12 * income, employee_basis=0)
        model.run()
        return model, ann, heir

    def test_an_annuity(self):
        for married in (False, True):
            with self.subTest(married=married):
                model, ann, heir = self._run(_annuity, married=married)
                self.assertEqual((_deducted(ann), _deducted(heir)), ({2030: 84_583.33}, {}))
                last = model.tax_returns[2030, (heir if married else ann).unique_id]
                self.assertAlmostEqual(last.itemized_components["unrecovered_annuity_basis"], 84_583.33, places=2)
                self.assertAlmostEqual(last.itemized_deductions, 84_583.33, places=2)
                self.assertEqual(last.deduction_taken, "itemized")
                self.assertEqual(last.federal_tax, 0)  # January's $60,083

    def test_a_pension(self):
        _, ann, _ = self._run(_pension)
        self.assertEqual(_deducted(ann), {2030: 53_520.00})

    def test_nothing_is_left_of_money_that_was_never_taxed(self):
        for contract in (
            lambda p: _annuity(p, basis=None, qualified=True),
            lambda p: _pension(p, employee_basis=0),
        ):
            _, ann, _ = self._run(contract)
            self.assertEqual(_deducted(ann), {})

    def test_a_pension_that_had_not_begun(self):
        """§72(b)(3)(A)(i): only after the annuity starting date."""
        _, ann, _ = self._run(lambda p: _pension(p, start_age=70))
        self.assertEqual(_deducted(ann), {})

    def test_a_lump_sum_leaves_nothing(self):
        _, ann, _ = self._run(lambda p: _pension(p, lump_sum=True, lump_sum_amount=100_000))
        self.assertEqual(_deducted(ann), {})


class TestWhoeverIsPaidLast(unittest.TestCase):
    def test_a_joint_contract_ends_with_the_second_life(self):
        model = _model()
        family = Family(model)
        ann, bea = _person(family, death_age=66), _person(family, "Bea", death_age=68)
        _person(family, "Heir", age=40)
        ann.get_married(bea)
        annuity = _annuity(ann, payout_type=JOINT, survivor_pct=100, exclusion_pct=80)
        model.run()
        self.assertEqual((_deducted(ann), _deducted(bea)), ({}, {2030: 100_000 - 37 * 400}))
        self.assertFalse(annuity.is_active)

    def test_a_joint_contract_with_nothing_for_the_survivor_ends_with_the_owner(self):
        """§72(b)(3)(A): "payments as an annuity under the contract cease by reason of the death of an annuitant"."""
        model = _model()
        family = Family(model)
        ann, bea = _person(family, death_age=66), _person(family, "Bea", death_age=68)
        ann.get_married(bea)
        annuity = _annuity(ann, payout_type=JOINT, survivor_pct=0, exclusion_pct=80)
        model.run()
        self.assertEqual((_deducted(ann), _deducted(bea)), ({2028: 100_000 - 13 * 400}, {}))
        self.assertFalse(annuity.is_active)

    def test_a_survivors_pension_ends_with_the_survivor(self):
        model = _model()
        family = Family(model)
        ann, bea = _person(family, death_age=66), _person(family, "Bea", death_age=68)
        _person(family, "Heir", age=40)
        ann.get_married(bea)
        _pension(ann, survivor_pct=100)
        model.run()
        # Table 2 of Pub. 575: 310 payments for two lives of 130 together.
        self.assertEqual((_deducted(ann), _deducted(bea)), ({}, {2030: round(62_400 * (1 - 37 / 310), 2)}))

    def test_an_heir_whose_guarantee_does_not_return_it(self):
        model = _model()
        family = Family(model)
        ann, heir = _person(family, death_age=66), _person(family, "Heir", age=40)
        annuity = _annuity(ann, payout_type=CERTAIN, payments_left=30, exclusion_pct=80)
        model.run()
        # 13 payments to Ann (400 of each untaxed), 17 to the heir (all of each), the last in June 2029.
        self.assertEqual((_deducted(ann), _deducted(heir)), ({}, {2029: 100_000 - 13 * 400 - 17 * 500}))
        self.assertFalse(annuity.is_active)

    def test_what_is_over_the_heirs_income_is_a_net_operating_loss(self):
        """§72(b)(3)(C). $86,300 of deduction against $40,000 of wages carries $46,300; the annuitant's own ends with
        them."""
        model = _model()
        family = Family(model)
        ann, heir = _person(family, death_age=66), _person(family, "Heir", age=40)
        Job(heir, company="Co", role="R", salary=Salary(model, base_annual=40_000, raise_pct=0))
        _annuity(ann, payout_type=CERTAIN, payments_left=30, exclusion_pct=80)
        carried = {}
        while model.year <= 2030:
            year = model.year
            model.step_year()
            carried[year] = round(heir.profile("US").net_operating_loss_carryforward, 2)
        self.assertEqual((carried[2028], carried[2029]), (0, 46_300))
        used = 46_300 - carried[2030]
        last = model.tax_returns[2030, heir.unique_id]
        self.assertAlmostEqual(last.agi, 40_000 - used, places=2)
        # At most 80% of the taxable income before it (§172(a)(2)(B)).
        self.assertAlmostEqual(used, 0.8 * (40_000 - last.standard_deduction), places=2)

    def test_the_annuitants_own_loss_ends_with_them(self):
        model = _model()
        family = Family(model)
        ann, bea = _person(family, death_age=68), _person(family, "Bea", age=60)
        ann.get_married(bea)
        _annuity(ann)
        model.run()
        self.assertEqual(_deducted(ann), {2030: 84_583.33})
        self.assertEqual(bea.profile("US").net_operating_loss_carryforward, 0)


class TestEachSystemIsAsked(unittest.TestCase):
    def test_a_system_that_allows_nothing(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2029, seed=1, config=stub_fx_config())
        family = Family(model)
        ann = _person(family, death_age=66, country="ZZ")
        _person(family, "Heir", age=40, country="ZZ")
        _annuity(ann, exclusion_pct=80)
        _pension(ann)
        model.run()
        self.assertTrue(ann.is_deceased)
        self.assertNotIn("US", ann._profiles)


if __name__ == "__main__":
    unittest.main()
