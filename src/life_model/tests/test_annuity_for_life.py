# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A life annuity pays as long as the annuitant lives (IRS Pub. 939, "Annuities for a single life"), whether it was
annuitized in the run or was already paying at the start. A payment is made at the start of a month, so the month of the
death still has one.

Worked figures. A woman of 65 pays 200,000 at 3% for 1,122.08 a month. The premium and its interest alone would pay
235 months, to age 84.6: 1,122.08 x (1 - v^n) / (1 - v), v = 1.03^(-1/12), is 199,805 for n = 234 and 200,436 for 235. In ZY nobody dies before
120, so an annuitant of 110 is priced at 120 payments of 961.37 for 100,000; one who lives past 120 is still paid.
"""

import unittest

from ..account.bank import BankAccount
from ..insurance.annuity import Annuity, AnnuityPayoutType, AnnuityType
from ..ledger import FlowKind, balance_sheet_lines
from ..model import LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending
from ..people.types import MortalityMode
from ..spec import HouseholdSpec, build_model, dumps, spec_from_model, validate_spec

LIFE_ONLY = AnnuityPayoutType.LIFE_ONLY
CERTAIN = AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN
JOINT = AnnuityPayoutType.JOINT_AND_SURVIVOR
LUMP_SUM = AnnuityPayoutType.LUMP_SUM


def _person(family, name="Ann", *, age=65, death_age=None):
    model = family.model
    dies = {} if death_age is None else {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": death_age}
    person = Person(family, name, age, 60, Spending(model, 0), gender=GenderAtBirth.FEMALE, **dies)
    BankAccount(person, company="Bank", balance=0, interest_pct=0)
    return person


def _model(years=45) -> LifeModel:
    return LifeModel(start_year=2027, end_year=2026 + years, checks="strict")


def _annuity(person, **contract) -> Annuity:
    contract = {"annuity_type": AnnuityType.IMMEDIATE, "balance": 200000, "rate_pct": 3.0, **contract}
    return Annuity(person, **contract)


def _payments(model) -> list[float]:
    return [e.amount for e in model.ledger.entries if e.cause == "annuity payout"]


class TestPaysForLife(unittest.TestCase):
    def test_life_only_pays_every_month_the_annuitant_lives(self):
        model = _model()
        annuity = _annuity(_person(Family(model)))
        model.run()
        paid = _payments(model)
        self.assertEqual(len(paid), 45 * 12)
        self.assertAlmostEqual(paid[0], 1122.08, places=2)
        self.assertAlmostEqual(paid[-1], paid[0], places=9)
        self.assertTrue(annuity.is_active)

    def test_payments_stop_at_death(self):
        model = _model()
        annuity = _annuity(_person(Family(model), death_age=90))
        _person(annuity.person.family, "Heir", age=40)
        model.run()
        # Dies in January 2052, after 25 years: more payments than the 235 the premium alone would fund.
        self.assertEqual(len(_payments(model)), 301)
        self.assertFalse(annuity.is_active)

    def test_a_contract_already_paying_and_one_annuitized_in_the_run_are_the_same(self):
        quote = _annuity(_person(Family(_model())))
        quote.annuitize()
        paying = {"balance": 0, "payout_monthly": quote.monthly_payout, "basis": 200000, "in_payout": True}
        runs = []
        for contract in ({}, paying):
            model = _model()
            annuity = _annuity(_person(Family(model)), **contract)
            result = model.run()
            runs.append((annuity, result.model_frame))
        (bought, bought_frame), (existing, existing_frame) = runs
        for column in ("Bank Balance", "Annuity Balance", "Net Worth"):
            for a, b in zip(bought_frame[column], existing_frame[column], strict=True):
                self.assertAlmostEqual(a, b, places=4)
        self.assertAlmostEqual(bought.exclusion_ratio, existing.exclusion_ratio, places=9)

    def test_a_guarantee_does_not_end_the_payments_of_a_living_annuitant(self):
        model = _model()
        annuity = _annuity(_person(Family(model)), payout_type=CERTAIN, period_certain_years=10)
        model.run()
        self.assertEqual(len(_payments(model)), 45 * 12)
        self.assertEqual(annuity.remaining_period_certain_payments, 0)

    def test_the_guarantee_is_paid_to_the_heir_and_nothing_after_it(self):
        model = _model()
        family = Family(model)
        annuity = _annuity(_person(family, death_age=70), payout_type=CERTAIN, period_certain_years=10)
        heir = _person(family, "Heir", age=40)
        model.run()
        self.assertIs(annuity.person, heir)
        self.assertEqual(len(_payments(model)), 120)
        self.assertFalse(annuity.is_active)

    def test_a_joint_annuity_pays_until_both_are_dead(self):
        model = _model()
        family = Family(model)
        ann, bea = _person(family, death_age=75), _person(family, "Bea", death_age=100)
        ann.get_married(bea)
        _person(family, "Heir", age=40)
        annuity = _annuity(ann, payout_type=JOINT, survivor_pct=50)
        model.run()
        paid = _payments(model)
        self.assertEqual(len(paid), 35 * 12 + 1)  # both are 65 in January 2027; Bea dies in January 2062
        self.assertEqual({round(p / paid[0], 9) for p in paid[:121]}, {1.0})
        self.assertEqual({round(p / paid[0], 9) for p in paid[121:]}, {0.5})
        self.assertFalse(annuity.is_active)

    def test_payments_over_the_life_expectancy_end(self):
        from ..insurance.annuity import calculate_life_expectancy

        months = calculate_life_expectancy(65, GenderAtBirth.FEMALE) * 12
        for contract in ({}, {"balance": 0, "payout_monthly": 1000, "in_payout": True}):
            with self.subTest(contract=contract):
                model = _model()
                annuity = _annuity(_person(Family(model)), payout_type=LUMP_SUM, **contract)
                model.run()
                self.assertEqual(len(_payments(model)), int(months) + 1)
                self.assertFalse(annuity.is_active)

    def test_the_rest_of_a_fixed_number_of_payments_goes_to_the_heir(self):
        """The price of these payments has no mortality in it: the reserve is the owner's money, at their death too."""
        for contract in ({}, {"balance": 0, "payout_monthly": 1000, "in_payout": True, "payments_left": 90}):
            with self.subTest(contract=contract):
                model = _model()
                annuity = _annuity(_person(Family(model), death_age=70), payout_type=LUMP_SUM, basis=90000, **contract)
                heir = _person(annuity.person.family, "Heir", age=40)
                months = 0
                while model.period < 60:
                    model.step()
                share, expected = annuity.exclusion_ratio, annuity.remaining_period_certain_payments
                model.run()
                months = len(_payments(model))
                self.assertIs(annuity.person, heir)
                self.assertEqual(annuity.exclusion_ratio, share)  # Treas. Reg. §1.72-11(c)(2), Example 4
                self.assertGreater(months, 61)
                if contract:
                    self.assertEqual((expected, months), (30, 90))
                else:
                    self.assertAlmostEqual(heir.bank_account_balance, sum(_payments(model)), delta=25000)
                self.assertEqual([e for e in model.ledger.entries if e.kind == FlowKind.FORFEIT], [])
                self.assertFalse(annuity.is_active)

    def test_without_an_heir_the_reserve_leaves_with_the_owner(self):
        model = _model(years=8)
        annuity = _annuity(_person(Family(model), death_age=70), payout_type=LUMP_SUM)
        model.run()
        self.assertFalse(annuity.is_active)
        self.assertGreater(sum(e.amount for e in model.ledger.entries if e.kind == FlowKind.FORFEIT), 100000)


class TestBalanceSheet(unittest.TestCase):
    def test_the_value_is_the_insurers_from_annuitization(self):
        model = _model()
        annuity = _annuity(_person(Family(model)))
        self.assertEqual(sum(value for _, value, _ in balance_sheet_lines(annuity)), 200000)
        model.step()
        self.assertEqual(sum(value for _, value, _ in balance_sheet_lines(annuity)), 0)
        self.assertEqual(annuity.surrender(), 0)
        self.assertEqual(annuity.withdraw(1000), 0)
        (premium,) = [e for e in model.ledger.entries if e.kind == FlowKind.PREMIUM]
        self.assertEqual((premium.amount, premium.sink, premium.to_account), (200000, "insurer: life annuity", None))
        (payout,) = [e for e in model.ledger.entries if e.cause == "annuity payout"]
        self.assertEqual((payout.kind, payout.from_account), (FlowKind.BENEFIT, None))

    def test_an_early_death_leaves_nothing_to_the_heirs(self):
        model = _model(years=5)
        family = Family(model)
        _annuity(_person(family, death_age=66))
        heir = _person(family, "Heir", age=40)
        result = model.run()
        self.assertAlmostEqual(heir.bank_account_balance, 13 * 1122.08, delta=0.1)
        self.assertEqual(result.model_frame["Annuity Balance"].iloc[-1], 0)

    def test_payments_over_the_life_expectancy_keep_their_reserve(self):
        model = _model()
        annuity = _annuity(_person(Family(model)), payout_type=LUMP_SUM)
        model.step()
        self.assertGreater(annuity.annuitized_reserve, 190000)
        self.assertEqual(
            sum(value for _, value, _ in balance_sheet_lines(annuity)), annuity.balance + annuity.annuitized_reserve
        )

    def test_explain_does_not_take_the_premium_from_cash(self):
        text = _model_run_with_annuity().explain(2027)
        self.assertIn("- premium: insurer: life annuity: $200,000", text)
        self.assertIn("- from the annuity itself: $200,000", text)
        self.assertIn("- benefit from insurer: annuity payout (Ann): $13,465", text)


def _model_run_with_annuity():
    model = _model(years=1)
    _annuity(_person(Family(model)))
    return model.run()


class TestTax(unittest.TestCase):
    """IRC §72(b)(2): the excluded amounts add up to the investment in the contract, no more."""

    def test_the_whole_payment_is_taxed_once_the_basis_is_recovered(self):
        model = _model()
        annuity = _annuity(_person(Family(model)))
        taxed = []
        while model.year <= model.end_year:
            before = annuity.stat_taxable_payouts
            model.step_year()
            taxed.append(annuity.stat_taxable_payouts - before)
        yearly = 12 * annuity.monthly_payout
        self.assertAlmostEqual(taxed[0], yearly * (1 - annuity.exclusion_ratio), places=6)
        self.assertLess(taxed[0], 0.5 * yearly)
        for amount in taxed[25:]:
            self.assertAlmostEqual(amount, yearly, places=6)
        self.assertEqual(annuity.basis, 0)
        self.assertAlmostEqual(annuity.stat_payouts_received - annuity.stat_taxable_payouts, 200000, places=4)


def _spec(*, people=(), **contract) -> HouseholdSpec:
    annuity = {"kind": "annuity", "id": "spia", "annuity_type": "immediate", "balance": 200000, "interest_pct": 3}
    ann = {
        "id": "ann",
        "name": "Ann",
        "age": 65,
        "gender": "female",
        "retirement_age": 60,
        "residency": [{"state": "TX"}],
        "spending": {"amount_annual": 0},
        "accounts": [{"kind": "bank", "balance": 0, "interest_pct": 0}, {**annuity, **contract}],
    }
    data: dict = {"meta": {"name": "annuitant", "start_year": 2027, "end_year": 2071}, "people": [ann]}
    for person in people:
        person = dict(person)
        ann.update(person.pop("ann", {}))
        if person.pop("spouse", False):
            data["relationships"] = {"marriages": [{"spouses": ["ann", person["id"]]}]}
        base = {k: ann[k] for k in ("gender", "retirement_age", "residency", "spending")}
        bank = {"kind": "bank", "balance": 0, "interest_pct": 0}
        data["people"].append({**base, "accounts": [bank], **person})
    return HouseholdSpec.model_validate(data)


def _dies(age) -> dict:
    return {"mortality": "fixed_age", "death_age": age}


HEIR = {"id": "heir", "name": "Heir", "age": 40, "ann": _dies(70)}
SPOUSE = {"id": "bea", "name": "Bea", "age": 62, "spouse": True, "ann": _dies(70), **_dies(95)}


class TestSavedPartWay(unittest.TestCase):
    """A household saved part way through a run keeps its annuity: both runs then pay and tax the same."""

    @staticmethod
    def _contracts(model):
        return [a for a in model.registries.annuities.get_all_items() if a.is_active]

    def _same_after(self, months, **spec):
        model = build_model(_spec(**spec))
        model.checks = "strict"
        for _ in range(months):
            model.step()
        saved = HouseholdSpec.model_validate(spec_from_model(model).model_dump(mode="json"))
        self.assertEqual([f for f in validate_spec(saved) if f.level == "error"], [])
        again = build_model(saved)
        again.checks = "strict"
        self.assertEqual(dumps(spec_from_model(again)), dumps(saved))
        totals = []
        for run in (model, again):
            contracts = self._contracts(run)
            before = [(a.stat_payouts_received, a.stat_taxable_payouts) for a in contracts]
            run.run()
            totals.append(
                [
                    (a.stat_payouts_received - paid, a.stat_taxable_payouts - taxed)
                    for a, (paid, taxed) in zip(contracts, before, strict=True)
                ]
            )
        for kept, loaded in zip(*totals, strict=True):
            self.assertAlmostEqual(kept[0], loaded[0], places=3)
            self.assertAlmostEqual(kept[1], loaded[1], places=3)
        return saved, totals[0]

    @staticmethod
    def _saved_annuities(saved):
        return [a for p in saved.people for a in p.accounts if a.kind == "annuity"]

    def test_life_only(self):
        for months in (60, 63, 300):
            with self.subTest(months=months):
                saved, ((paid, _),) = self._same_after(months)
                (annuity,) = self._saved_annuities(saved)
                self.assertTrue(annuity.in_payout)
                self.assertAlmostEqual(paid, 1122.08 * (540 - months), delta=5)

    def test_with_a_yearly_increase(self):
        self._same_after(60, cola_pct=3)

    def test_a_guarantee_still_running(self):
        for contract in ({}, {"annuity_type": "deferred", "purchase_year": 2010}):
            with self.subTest(contract=contract):
                saved, ((paid, _),) = self._same_after(
                    40, payout_type="life_with_period_certain", people=[HEIR], **contract
                )
                (annuity,) = self._saved_annuities(saved)
                self.assertEqual((annuity.payments_left, annuity.annuitant_deceased), (80, False))
                self.assertAlmostEqual(paid / annuity.payout_monthly, 80, places=6)

    def test_an_heirs_rest_of_the_guarantee(self):
        saved, ((paid, _),) = self._same_after(84, payout_type="life_with_period_certain", people=[HEIR])
        (annuity,) = self._saved_annuities(saved)
        self.assertTrue(annuity.annuitant_deceased)
        self.assertAlmostEqual(paid / annuity.payout_monthly, 36, places=6)

    def test_joint_lives_before_and_after_the_first_death(self):
        joint = {"payout_type": "joint_and_survivor", "survivor_pct": 50, "joint_annuitant": "bea", "people": [SPOUSE]}
        saved, _ = self._same_after(36, **joint)
        (annuity,) = self._saved_annuities(saved)
        self.assertEqual((annuity.payout_type, annuity.joint_annuitant), ("joint_and_survivor", "bea"))
        full = annuity.payout_monthly
        saved, _ = self._same_after(84, **joint)
        (annuity,) = self._saved_annuities(saved)
        self.assertEqual((annuity.payout_type, annuity.joint_annuitant), ("life_only", None))
        self.assertAlmostEqual(annuity.payout_monthly, full / 2, places=6)

    def test_a_joint_contract_with_nothing_for_the_survivor(self):
        joint = {"payout_type": "joint_and_survivor", "survivor_pct": 0, "joint_annuitant": "bea", "people": [SPOUSE]}
        model = build_model(_spec(**joint))
        for _ in range(84):
            model.step()
        self.assertEqual(self._saved_annuities(spec_from_model(model)), [])

    def test_a_joint_annuitant_who_died_first(self):
        bea = {**SPOUSE, "ann": {}, **_dies(65)}
        saved, _ = self._same_after(60, payout_type="joint_and_survivor", joint_annuitant="bea", people=[bea])
        (annuity,) = self._saved_annuities(saved)
        self.assertEqual(annuity.payout_type, "life_only")

    def test_payments_over_the_life_expectancy(self):
        saved, _ = self._same_after(60, payout_type="lump_sum")
        (annuity,) = self._saved_annuities(saved)
        self.assertGreater(annuity.balance, 100000)
        self._same_after(60, payout_type="lump_sum", balance=0, payout_monthly=900, basis=9000, in_payout=True)

    def test_an_ended_contract_is_not_written(self):
        saved, totals = self._same_after(130, payout_type="life_with_period_certain", people=[HEIR])
        self.assertEqual((self._saved_annuities(saved), totals), ([], []))

    def test_stated_terms_round_trip_before_the_first_month(self):
        stated = _spec(
            balance=0,
            payout_monthly=900,
            basis=9000,
            in_payout=True,
            payout_type="life_with_period_certain",
            payments_left=7,
            annuitant_deceased=True,
            exclusion_pct=7,
        )
        model = build_model(stated)
        written = self._saved_annuities(spec_from_model(model))[0]
        self.assertEqual((written.payments_left, written.annuitant_deceased, written.exclusion_pct), (7, True, 7))
        model.run()
        self.assertEqual(_payments(model), [900.0] * 7)


class TestStatedTerms(unittest.TestCase):
    def test_terms_of_a_contract_in_payout_need_one(self):
        paying = {"balance": 0, "payout_monthly": 900, "in_payout": True}
        for contract in (
            {"payments_left": 10},
            {"annuitant_deceased": True, "payout_type": CERTAIN},
            {"annuitant_deceased": True, **paying},
            {"payments_left": 10, **paying},
        ):
            with self.subTest(contract=contract), self.assertRaises(ValueError):
                _annuity(_person(Family(_model())), **contract)

    def test_the_validator_says_so_too(self):
        paying = {"balance": 0, "payout_monthly": 900, "in_payout": True}
        for contract, where in (
            ({"payments_left": 10}, "payments_left"),
            ({"annuitant_deceased": True, "payout_type": "life_with_period_certain"}, "annuitant_deceased"),
            ({"annuitant_deceased": True, **paying}, "annuitant_deceased"),
            ({"payments_left": 10, **paying}, "payments_left"),
        ):
            with self.subTest(contract=contract):
                errors = [f.path for f in validate_spec(_spec(**contract)) if f.level == "error"]
                self.assertEqual(errors, [f"people[0].accounts[1].{where}"])


if __name__ == "__main__":
    unittest.main()
