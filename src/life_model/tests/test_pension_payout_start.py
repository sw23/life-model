# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A pension that was already paying: each payment is untaxed up to the after-tax contributions "as of the annuity
starting date" over the number of payments for the age then (IRC §72(d)(1)(B)), until they are recovered (§72(b)(2)).

Worked figures. $62,400 of contributions and payments since 62: 260 payments (Pub. 575, Worksheet A, Table 1), $240 each.
At 70, 96 payments have recovered $23,040 and leave $39,360. For two lives Pub. 575's example, Bill Smith, 65, and his
spouse, 57: $31,000 over 310 payments (Table 2, 122 years together), $100 each.
"""

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..people.types import MortalityMode
from ..spec import HouseholdSpec, build_model, dumps, spec_from_model, validate_spec
from ..spec.builder import canonical
from ..tax.income import IncomeType
from .stub_countries import register_stub_countries, stub_fx_config

#: Pub. 575's example.
BILL_SMITH = {"benefit_annual": 14_400, "survivor_pct": 50, "employee_basis": 31_000}
#: 6% less for each year before 65.
REDUCED = {"normal_retirement_age": 65, "early_reduction_pct_per_year": 6, "employee_basis": 0}


def _person(age=70, *, family=None, name="Ann", start=(2027, 1), **person) -> Person:
    family = family or Family(LifeModel(start=f"{start[0]}-{start[1]:02d}", end_year=start[0] + 4, checks="strict"))
    person = Person(family, name, age, 60, Spending(family.model, 0), **person)
    BankAccount(person, company="Bank", balance=0, interest_pct=0)
    return person


def _pension(person, **plan) -> Pension:
    terms = {"benefit_annual": 24_000, "employee_basis": 62_400, "payout_start": "2019-01", **plan}
    return Pension(person, company="Plan", vesting_years=0, **terms)


def _stepped(pension, months=1) -> Pension:
    for _ in range(months):
        pension.model.step()
    return pension


def _couple(age=73, spouse_age=65, *, start=(2027, 1), **person) -> Person:
    bill = _person(age, name="Bill", start=start, **person)
    bill.get_married(_person(spouse_age, family=bill.family, name="Sue"))
    return bill


def _taxed(person) -> list[float]:
    return [round(e.amount, 2) for e in person.income.entries if e.income_type == IncomeType.PENSION]


class TestTheTaxFreePart(unittest.TestCase):
    def test_the_age_and_the_contributions_when_the_payments_began(self):
        pension = _stepped(_pension(_person()))
        self.assertEqual(pension.monthly_exclusion, 240)
        self.assertEqual(pension.remaining_basis, 39_360 - 240)
        self.assertEqual(_taxed(pension.person), [1760])

    def test_without_the_month_it_is_as_if_payments_began_with_the_run(self):
        for terms in ({"payout_start": None, "start_age": 62}, {"payout_start": "2027-01"}):
            with self.subTest(terms=terms):
                pension = _stepped(_pension(_person(), **terms))
                self.assertAlmostEqual(pension.monthly_exclusion, 62_400 / 210)
                self.assertAlmostEqual(pension.remaining_basis, 62_400 * 209 / 210)

    def test_the_age_is_that_of_the_last_birthday_then(self):
        # 65 until June 2022: 260 payments; 66 from then on: 210.
        for start, payments in (("2022-05", 260), ("2022-06", 210)):
            with self.subTest(start=start):
                pension = _stepped(_pension(_person(70, birth="1956-06"), payout_start=start))
                self.assertAlmostEqual(pension.monthly_exclusion, 62_400 / payments)

    def test_it_stops_at_the_contributions(self):
        # 258 payments by June 2027, the 260th in August.
        pension = _pension(_person(84, birth="1943-01", start=(2027, 7)), payout_start="2006-01")
        _stepped(pension, 3)
        self.assertEqual(_taxed(pension.person), [1760, 1760, 2000])
        self.assertEqual(pension.remaining_basis, 0)

    def test_all_recovered_before_the_run(self):
        pension = _stepped(_pension(_person(90), payout_start="1999-01"))
        self.assertEqual((pension.remaining_basis, _taxed(pension.person)), (0, [2000]))

    def test_no_payment_recovers_more_than_itself(self):
        # $200 a month in 2027, 2% more after each December: from $170.70 in 2019. All of each was untaxed.
        pension = _stepped(_pension(_person(), benefit_annual=2400, cola_pct=2))
        paid = sum(12 * 200 / 1.02**years for years in range(1, 9))
        self.assertAlmostEqual(pension.remaining_basis, 62_400 - paid - 200, places=6)

    def test_nothing_to_recover(self):
        pension = _stepped(_pension(_person(), employee_basis=0))
        self.assertEqual((pension.monthly_exclusions, _taxed(pension.person)), ({}, [2000]))


class TestTwoLives(unittest.TestCase):
    def test_the_combined_ages_when_the_payments_began(self):
        pension = _stepped(_pension(_couple(), **BILL_SMITH))
        self.assertEqual(pension.monthly_exclusion, 100)
        self.assertEqual(pension.remaining_basis, 31_000 - 97 * 100)

    def test_before_1998_the_pensioner_s_age_alone(self):
        # Pub. 575: "if your annuity starting date is before 1998, don't use Table 2". At 55 and 50, in a run from 2020.
        for start, payments in (("1997-12", 360), ("1998-01", 410)):
            with self.subTest(start=start):
                bill = _couple(77, 72, start=(2020, 1), birth="1942-06")
                pension = _stepped(_pension(bill, payout_start=start, **BILL_SMITH))
                self.assertAlmostEqual(pension.monthly_exclusion, 31_000 / payments)

    def test_the_survivor_goes_on_with_the_same_part(self):
        # Pub. 575: "Upon Bill's death, ... his spouse will also exclude $100 from their $600 monthly payment."
        bill = _couple(mortality_mode=MortalityMode.FIXED_AGE, death_age=74)
        sue, pension = bill.spouse, _pension(bill, **BILL_SMITH)
        while not bill.is_deceased:
            pension.model.step()
        self.assertIs(pension.person, sue)
        self.assertIsNone(pension.payout_start)
        left = pension.remaining_basis
        pension.model.step()
        self.assertEqual(_taxed(sue)[-1], 500)
        self.assertEqual((pension.monthly_exclusion, left - pension.remaining_basis), (100, 100))


class TestADeath(unittest.TestCase):
    def test_what_is_left_is_deducted(self):
        ann = _person(mortality_mode=MortalityMode.FIXED_AGE, death_age=71)
        pension = _pension(ann)
        while not ann.is_deceased:
            pension.model.step()
        self.assertEqual(ann.death_period, (2028, 1))
        self.assertEqual(ann.profile("US").unrecovered_annuity_basis, {2028: 39_360 - 13 * 240})


class TestTheStartOfTheReductions(unittest.TestCase):
    def test_the_month_sets_the_start_age(self):
        # 62 and six months: 2.5 years early, 15% less.
        for start_age in (None, 62, 63):
            with self.subTest(start_age=start_age):
                ann = _person(70, birth="1957-01")
                pension = _pension(ann, payout_start="2019-07", start_age=start_age, **REDUCED)
                self.assertAlmostEqual(_stepped(pension).get_annual_benefit(), 24_000 * 0.85)

    def test_a_pension_with_the_month_is_paid_before_retirement(self):
        ann = _person()
        ann.retirement_age = 75
        self.assertEqual(_taxed(_stepped(_pension(ann)).person), [1760])

    def test_an_actuarial_survivor_reduction_goes_by_the_ages_then(self):
        terms = {"survivor_pct": 50, "survivor_reduction": "actuarial", "cola_pct": 2, "employee_basis": 0}
        # As old in July 2019 as in the run that starts then: 65 and 57 since January.
        began = _stepped(_pension(_couple(65, 57, start=(2019, 7)), payout_start=None, start_age=65, **terms))
        now = _stepped(_pension(_couple(73, 65), payout_start="2019-07", **terms))
        self.assertAlmostEqual(now.commencement_factor, began.commencement_factor, places=12)


class TestEveryTaxSystem(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _pension(self, country, payout_start="2016-01") -> Pension:
        model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())
        owner = Person(Family(model), "Ann", 72, 60, Spending(model, 0), country=country)
        terms = {"benefit_annual": 24_000, "employee_basis": 60_000, "start_age": 62, "payout_start": payout_start}
        return Pension(owner, company="Plan", vesting_years=0, jurisdiction="US", currency="USD", **terms)

    def test_each_has_recovered_its_own_part(self):
        # ZY: 60,000 over 240 payments. The U.S.: over 260. 120 payments before the run, and one in it.
        pension = _stepped(self._pension("ZY"))
        self.assertEqual(pension.monthly_exclusions, {"US": 60_000 / 260, "ZY": 250})
        self.assertAlmostEqual(pension.remaining_bases["US"], 60_000 * 139 / 260)
        self.assertAlmostEqual(pension.remaining_bases["ZY"], 60_000 - 121 * 250)

    def test_a_system_without_the_rule_recovers_nothing(self):
        for start in ("2016-01", None):
            pension = _stepped(self._pension("ZZ", start))
            (entry,) = [e for e in pension.person.income.entries if e.income_type == IncomeType.PENSION]
            self.assertEqual((entry.taxable_for("ZZ"), pension.remaining_bases["ZZ"]), (2000, 60_000))


class TestWhatIsRefused(unittest.TestCase):
    def test_the_pension(self):
        for problem, plan in (
            ("not for a lump sum", {"lump_sum": True}),
            ("vested", {"years_of_service": -1}),
            ("after the current month", {"payout_start": "2027-02"}),
            ("was born", {"payout_start": "1956-12"}),
            ("start_age 65 does not fit payout_start 2019-01, when Ann was 62", {"start_age": 65}),
            ("start_age 61 does not fit", {"start_age": 61}),
            ("YYYY-MM", {"payout_start": "2019"}),
        ):
            with self.subTest(plan=plan), self.assertRaisesRegex(ValueError, problem):
                _pension(_person(), **plan)

    def test_a_start_with_the_older_table(self):
        with self.assertRaisesRegex(ValueError, "before December 1996"):
            _stepped(_pension(_person(90), payout_start="1996-11"))
        _stepped(_pension(_person(90), payout_start="1996-11", employee_basis=0))

    def test_the_spec(self):
        for where, plan in (
            ("payout_start", {"lump_sum_option": True}),
            ("payout_start", {"payout_start": "2027-02"}),
            ("payout_start", {"payout_start": "1956-12", "employee_basis": 0}),
            ("payout_start", {"vesting_years": 5, "years_of_service": 4}),
            ("payout_start", {"payout_start": "1996-11", "employee_basis": 1}),
            ("start_age", {"start_age": 65}),
        ):
            with self.subTest(plan=plan):
                errors = [f.path for f in validate_spec(_spec(**plan)) if f.level == "error"]
                self.assertEqual(errors, [f"people[0].accounts[1].{where}"])

    def test_the_older_table_is_a_matter_of_u_s_tax_only(self):
        for lives_in, plan_in, refused in (("CA", None, False), ("CA", "US", True), ("US", None, True)):
            with self.subTest(lives_in=lives_in, plan_in=plan_in):
                spec = _spec(lives_in=lives_in, payout_start="1996-11", country=plan_in)
                found = [f.path for f in validate_spec(spec) if "before December 1996" in f.message]
                self.assertEqual(found, ["people[0].accounts[1].payout_start"] if refused else [])


def _spec(*, lives_in=None, spouse=False, person=None, **plan) -> HouseholdSpec:
    bank = {"kind": "bank", "balance": 0, "interest_pct": 0}
    pension = {"kind": "pension", "company": "Plan", "vesting_years": 0, "benefit_annual": 24_000}
    pension = {**pension, "employee_basis": 62_400, "payout_start": "2019-01", **plan}
    region = {"CA": {"province": "ON"}, "US": {"state": "TX"}}.get(lives_in, {})
    ann = {"id": "ann", "name": "Ann", "age": 70, "birth": "1957-01", "retirement_age": 60, **(person or {})}
    ann |= {"spending": {"amount_annual": 0}, "accounts": [bank, pension]}
    if lives_in is not None:
        ann["residency"] = [{"country": lives_in, **region}]
    people, meta = [ann], {"name": "pensioner", "start_year": 2027, "end_year": 2045}
    spec = {"meta": meta if lives_in is not None else {**meta, "default_state": "TX"}, "people": people}
    if spouse:
        people.append({**ann, "id": "bea", "name": "Bea", "age": 65, "birth": "1962-01", "accounts": [bank]})
        for ends in ("mortality", "death_age"):
            people[1].pop(ends, None)
        if isinstance(spouse, dict):
            people[1].update(spouse, death_age=66)
        spec["relationships"] = {"marriages": [{"spouses": ["ann", "bea"]}]}
    return HouseholdSpec.model_validate(spec)


class TestInAHouseholdSpec(unittest.TestCase):
    def test_it_is_written_as_entered(self):
        for plan in ({}, {"start_age": 62}, {"start_age": 62.5, "cola_pct": 2}, {"payout_start": None}):
            with self.subTest(plan=plan):
                spec = _spec(**plan)
                self.assertEqual([f for f in validate_spec(spec) if f.level == "error"], [])
                self.assertEqual(dumps(spec_from_model(build_model(spec))), dumps(canonical(spec)))

    def _saved(self, months, **plan):
        """The pension of a household saved after ``months``, as written, and its figures a year later with and without
        the save."""
        model = build_model(_spec(**plan))
        for _ in range(months):
            model.step()
        saved = spec_from_model(model)
        self.assertEqual([f for f in validate_spec(saved) if f.level == "error"], [])
        figures = []
        for run in (model, build_model(saved)):
            (pension,) = run.registries.pensions.get_all_items()
            for _ in range(13):
                run.step()
            figures.append((pension.get_annual_benefit(), pension.monthly_exclusion, pension.remaining_basis))
        return next(a for p in saved.people for a in p.accounts if a.kind == "pension"), figures

    def test_a_household_saved_part_way_pays_and_excludes_the_same(self):
        formula = {"benefit_annual": 0, "benefit_multiplier_pct": 1.5, "final_salary_annual": 80_000}
        reduced = {"normal_retirement_age": 65, "early_retirement_reduction_pct": 6}
        two = {"survivor_pct": 50, "spouse": True}
        for written, plan in (
            (("2019-01", None), {}),
            (("2019-01", 62), {"start_age": 62, "cola_pct": 2, **reduced}),
            (("2019-01", None), {**two, "survivor_reduction_pct": "actuarial"}),
            (("2019-01", None), {**formula, "years_of_service": 20, **reduced}),
            (("2003-01", None), {"payout_start": "2003-01", "person": {"age": 86, "birth": "1941-01"}}),
            (("2028-01", 71), {"payout_start": None, "start_age": 71}),  # begins in the run
            (("2028-01", 71), {"payout_start": None, "start_age": 71, **two}),
            (("2027-01", None), {"payout_start": None, "start_age": 62}),  # entered without its month
        ):
            for months in (14, 30):
                with self.subTest(plan=plan, months=months):
                    pension, (kept, loaded) = self._saved(months, **plan)
                    self.assertEqual((pension.payout_start, pension.start_age), written)
                    self.assertEqual(pension.employee_basis, 62_400)
                    for a, b in zip(kept, loaded, strict=True):
                        self.assertAlmostEqual(a, b, places=6)

    def test_after_a_death_of_one_of_two_the_rest_is_written(self):
        # The ages counted cannot be written any more: the rest is spread by the age at the save, as without the month.
        dies = {"mortality": "fixed_age", "death_age": 71}
        for who in ("person", "spouse"):
            with self.subTest(dies=who):
                pension, (kept, loaded) = self._saved(30, survivor_pct=50, **{"spouse": True, who: dies})
                self.assertIsNone(pension.payout_start)
                self.assertAlmostEqual(kept[0], loaded[0], places=6)
                self.assertAlmostEqual(kept[1], 62_400 / 360)  # 62 and 57 in 2019
                for _, monthly, left in (kept, loaded):
                    self.assertAlmostEqual(left + 13 * monthly, pension.employee_basis, places=6)


if __name__ == "__main__":
    unittest.main()
