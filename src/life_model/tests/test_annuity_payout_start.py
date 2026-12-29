# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An annuity that was already paying: the untaxed share is the investment over the expected return "as of the annuity
starting date" (IRC §72(b)(1)), and stops once it has returned the investment (§72(b)(2)).

Worked figures. $100,000 at 60 for $500 a month: Table V of Treas. Reg. §1.72-9 gives 24.2 years, so
100,000 / (500 x 12 x 24.2) = 68.87% of each payment is untaxed, $344.35. Ten years return $41,322.31 and leave
$58,677.69; the 291st payment returns the last of it.
"""

import unittest

from ..account.bank import BankAccount
from ..insurance.annuity import Annuity, AnnuityPayoutType, AnnuityType, calculate_annuity_factor
from ..model import LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending
from ..people.types import MortalityMode
from ..spec import HouseholdSpec, build_model, dumps, spec_from_model, validate_spec
from ..spec.builder import canonical

CERTAIN = AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN
JOINT = AnnuityPayoutType.JOINT_AND_SURVIVOR
LUMP_SUM = AnnuityPayoutType.LUMP_SUM
MALE, FEMALE = GenderAtBirth.MALE, GenderAtBirth.FEMALE
SHARE = 100_000 / (500 * 12 * 24.2)


def _person(age=70, gender=MALE, *, family=None, name="Ann", **person) -> Person:
    family = family or Family(LifeModel(start_year=2027, end_year=2030, checks="strict"))
    person = Person(family, name, age, 60, Spending(family.model, 0), gender=gender, **person)
    BankAccount(person, company="Bank", balance=0, interest_pct=0)
    return person


def _paying(person, monthly=500, basis=100_000, payout_start: str | None = "2017-01", **contract) -> Annuity:
    return Annuity(
        person,
        annuity_type=AnnuityType.IMMEDIATE,
        payout_monthly=monthly,
        basis=basis,
        in_payout=True,
        payout_start=payout_start,
        **contract,
    )


class TestTheShareOfTheStartingDate(unittest.TestCase):
    def test_one_life(self):
        annuity = _paying(_person())
        self.assertAlmostEqual(annuity.exclusion_ratio, SHARE, places=12)
        self.assertAlmostEqual(annuity.basis, 58_677.69, places=2)
        self.assertEqual(annuity.purchase_year, 2017)
        annuity.model.step_year()
        self.assertAlmostEqual(annuity.stat_taxable_payouts, 6000 - 12 * 344.35, places=1)

    def test_without_the_date_the_payments_begin_with_the_run(self):
        for start in (None, "2027-01"):
            with self.subTest(start=start):
                annuity = _paying(_person(), payout_start=start)
                self.assertEqual((annuity.exclusion_ratio, annuity.basis), (1.0, 100_000))  # 96,000 expected at 70

    def test_the_nearest_birthday_then(self):
        # 60 and six months in July 2016: the multiple of 61, 23.3; 126 payments since.
        annuity = _paying(_person(71, birth="1956-01"), payout_start="2016-07")
        self.assertAlmostEqual(annuity.exclusion_ratio, 100_000 / (6000 * 23.3), places=12)
        self.assertAlmostEqual(annuity.basis, 100_000 - 126 * 500 * annuity.exclusion_ratio, places=6)

    def test_the_untaxed_part_stops_at_the_cost(self):
        # Begun at 60 in November 2002: 290 payments leave 100,000 x (1 - 290 / 290.4).
        annuity = _paying(_person(84, birth="1942-11"), payout_start="2002-11")
        self.assertAlmostEqual(annuity.basis, 137.74, places=2)
        annuity.model.step()
        self.assertAlmostEqual(annuity.stat_taxable_payouts, 500 - 137.74, places=2)
        recovered = _paying(_person(90), payout_start="1997-01")  # 360 payments
        self.assertEqual(recovered.basis, 0)
        recovered.model.step()
        self.assertEqual(recovered.stat_taxable_payouts, 500)

    def test_a_guarantee_counts_as_it_was(self):
        # §1.72-7(b) Example 2, seven years on: 21,053 for 100 a month at 65, 18 years certain, of which 11 are left.
        for terms in ({"period_certain_years": 18}, {"payments_left": 132}):
            with self.subTest(terms=terms):
                annuity = _paying(_person(72), 100, 21_053, "2020-01", payout_type=CERTAIN, **terms)
                self.assertEqual(annuity.remaining_period_certain_payments, 132)
                self.assertAlmostEqual(annuity.exclusion_ratio, 0.85 * 21_053 / 24_000, places=9)

    def test_a_guarantee_that_has_run_out(self):
        # §1.72-7(e) Example 2, twelve years on: 11% of 41,460 off for ten years certain at 70.
        annuity = _paying(_person(82), 4146 / 12, 42_398, "2015-01", payout_type=CERTAIN, period_certain_years=10)
        self.assertEqual(annuity.remaining_period_certain_payments, 0)
        self.assertAlmostEqual(annuity.exclusion_ratio, 37_837.40 / 66_336, places=9)

    def test_an_income_that_rises_began_smaller(self):
        family = Family(LifeModel(start="2022-07", end_year=2030))
        began = _paying(_person(65, family=family, birth="1957-07"), 1000, 200_000, None, cola_pct=3)
        # Raised after each December's payment: five times by 2027.
        now = _paying(_person(69, birth="1957-07"), 1000 * 1.03**5, 200_000, "2022-07", cola_pct=3)
        self.assertAlmostEqual(now.exclusion_ratio, began.exclusion_ratio, places=12)
        paid = 6000 + sum(12_000 * 1.03**year for year in range(1, 5))
        self.assertAlmostEqual(now.basis, 200_000 - began.exclusion_ratio * paid, places=6)

    def test_two_lives_are_as_old_as_they_were(self):
        family = Family(LifeModel(start_year=2027, end_year=2030))
        owner, joint = _person(75, family=family), _person(72, FEMALE, family=family, name="Bea")
        annuity = _paying(owner, 600, start := 100_000, "2022-01", payout_type=JOINT, joint_annuitant=joint)
        payments = calculate_annuity_factor(70, 0.0, JOINT, gender=MALE, joint_age=67, joint_gender=FEMALE)
        self.assertAlmostEqual(annuity.exclusion_ratio, start / (600 * payments), places=12)
        self.assertAlmostEqual(annuity.basis, start * (1 - 60 / payments), places=6)

    def test_a_fixed_number_of_payments(self):
        # 60 made and 40 to come.
        annuity = _paying(_person(), 1000, 50_000, "2022-01", payout_type=LUMP_SUM, payments_left=40)
        self.assertAlmostEqual(annuity.exclusion_ratio, 0.5, places=12)
        self.assertAlmostEqual(annuity.basis, 20_000, places=6)

    def test_a_stated_share_returned_its_part(self):
        annuity = _paying(_person(), exclusion_pct=60)
        self.assertEqual((annuity.exclusion_ratio, annuity.basis), (0.6, 100_000 - 120 * 300))

    def test_nothing_to_return_of_untaxed_money(self):
        annuity = _paying(_person(), basis=None, qualified=True)
        self.assertEqual((annuity.exclusion_ratio, annuity.basis), (0.0, 0.0))

    def test_a_death_leaves_the_rest_of_the_cost(self):
        family = Family(LifeModel(start_year=2027, end_year=2030, checks="strict"))
        owner = _person(family=family, mortality_mode=MortalityMode.FIXED_AGE, death_age=71)
        heir = _person(40, family=family, name="Heir")
        terms = {"payout_type": CERTAIN, "period_certain_years": 20, "exclusion_pct": 60}
        annuity = _paying(owner, **terms)
        while not owner.is_deceased:
            family.model.step()
        left, taxed = 100_000 - 132 * 300, annuity.stat_taxable_payouts
        self.assertIs(annuity.person, heir)
        self.assertLessEqual(abs(annuity.basis - left), 300)
        family.model.run()
        self.assertEqual(annuity.stat_taxable_payouts, taxed)  # all of the heir's payments return it
        self.assertIsNone(annuity.payout_start)


class TestWhatIsRefused(unittest.TestCase):
    def test_the_contract(self):
        for problem, contract in (
            ("whose annuitant is alive", {"in_payout": False}),
            ("whose annuitant is alive", {"payout_type": CERTAIN, "annuitant_deceased": True}),
            ("after the current month", {"payout_start": "2027-02"}),
            ("was born", {"payout_start": "1956-12"}),
            ("purchase_year 2018 is after", {"purchase_year": 2018}),
            ("YYYY-MM", {"payout_start": "2017"}),
        ):
            with self.subTest(contract=contract), self.assertRaisesRegex(ValueError, problem):
                terms = {"payout_monthly": 500, "basis": 0, "in_payout": True, "payout_start": "2017-01", **contract}
                Annuity(_person(), annuity_type=AnnuityType.IMMEDIATE, **terms)

    def test_the_spec(self):
        for where, contract in (
            ("payout_start", {"in_payout": False, "payout_start_age": 75}),
            ("payout_start", {"payout_type": "life_with_period_certain", "annuitant_deceased": True}),
            ("payout_start", {"payout_start": "2027-02"}),
            ("payout_start", {"payout_start": "1956-12"}),
            ("purchase_year", {"purchase_year": 2018}),
        ):
            with self.subTest(contract=contract):
                errors = [f.path for f in validate_spec(_spec(**contract)) if f.level == "error"]
                self.assertEqual(errors, [f"people[0].accounts[1].{where}"])


def _spec(**contract) -> HouseholdSpec:
    annuity = {"kind": "annuity", "annuity_type": "immediate", "in_payout": True, "payout_monthly": 500}
    person = {
        "id": "ann",
        "name": "Ann",
        "age": 70,
        "birth": "1957-01",
        "gender": "male",
        "retirement_age": 60,
        "spending": {"amount_annual": 0},
        "accounts": [
            {"kind": "bank", "balance": 0, "interest_pct": 0},
            {**annuity, "basis": 100_000, "payout_start": "2017-01", **contract},
        ],
    }
    meta = {"name": "annuitant", "start_year": 2027, "end_year": 2045, "default_state": "TX"}
    return HouseholdSpec.model_validate({"meta": meta, "people": [person]})


class TestInAHouseholdSpec(unittest.TestCase):
    def test_it_is_written_as_entered(self):
        for contract in (
            {},
            {"cola_pct": 2},
            {"exclusion_pct": 60, "purchase_year": 2010},
            {"payout_type": "life_with_period_certain", "period_certain_years": 15},
            {"payout_type": "life_with_period_certain", "payments_left": 7},
        ):
            with self.subTest(contract=contract):
                spec = _spec(**contract)
                self.assertEqual([f for f in validate_spec(spec) if f.level == "error"], [])
                self.assertEqual(dumps(spec_from_model(build_model(spec))), dumps(canonical(spec)))

    def test_a_household_saved_part_way_pays_and_taxes_the_same(self):
        model = build_model(_spec(cola_pct=2))
        for _ in range(30):
            model.step()
        saved = spec_from_model(model)
        written = saved.people[0].accounts[1]
        self.assertIsNone(written.payout_start)  # the rest of the basis and the share it has
        runs = []
        for run in (model, build_model(saved)):
            (annuity,) = run.registries.annuities.get_all_items()
            before = annuity.stat_payouts_received, annuity.stat_taxable_payouts
            run.run()
            runs.append((annuity.stat_payouts_received - before[0], annuity.stat_taxable_payouts - before[1]))
        self.assertAlmostEqual(runs[0][0], runs[1][0], places=4)
        self.assertAlmostEqual(runs[0][1], runs[1][1], places=4)


if __name__ == "__main__":
    unittest.main()
