# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household with an FHSA or a Home Buyers' Plan that is saved during a run (``spec_from_model``) and run on has the
returns of the run that was not interrupted."""

import random
import unittest
import warnings

import yaml

from ..account.registered import RegisteredAccount
from ..api import build
from ..spec import SpecWarning, dumps, loads, spec_from_model
from ..spec.validate import validate_spec
from .test_ca_accounts import BANK, account, built
from .test_ca_death import house, household
from .test_ca_first_home import FHSA, OLD_FHSA, buy, give, hbp, lines, owing, qualifying, saver, take

#: The lines the first-home plans reach.
LINES = ("T1:12900", "T1:12905", "T1:20800", "T1:20805", "RC728", "T1-OVP", "T1:23600")


def move(amount: float):
    return lambda model: built(model, "rrsp").transfer_to(built(model, "fhsa"), amount)


def returns(model, year: int) -> dict:
    """The lines of each living person's return for ``year``."""
    found = {}
    for key, person in model.household.people.items():
        if not person.is_deceased:
            found[key] = {name: round(lines(person, year).get(name, 0), 2) for name in LINES}
    return found


def run_on(model, first: int, last: int, moves: dict) -> dict:
    """Run ``model`` from ``first`` through ``last``, making ``moves``; the returns by year."""
    found = {}
    while not model.is_finished and model.year <= last:
        year = model.year
        change = moves.get((year, model.month))
        if change is not None:
            change(model)
        model.step()
        if model.year > year:
            found[year] = returns(model, year)
    return {year: one for year, one in found.items() if year >= first}


def saved(model):
    """``model`` as a saved file gives it back, with what the validator says of it."""
    spec = loads(dumps(spec_from_model(model)))
    errors = [(finding.path, finding.code) for finding in validate_spec(spec) if finding.level == "error"]
    return spec, errors


class _Saved(unittest.TestCase):
    def check(self, spec: dict, moves: dict | None = None, saves=None) -> dict:
        """Run ``spec`` straight, and saved after each year (or after ``saves``) and run on; the straight run's returns."""
        moves, end = moves or {}, spec["meta"]["end_year"]
        spec["meta"]["accepted_warnings"] += ["first_time_buyer_not_given", "fhsa_contributed_above_limits"]
        text = yaml.safe_dump(spec)
        straight = run_on(build(text, seed=1), 2026, end, moves)
        for last in saves or range(2026, end):
            with self.subTest(saved_after=last):
                model = build(text, seed=1)
                run_on(model, 2026, last, moves)
                again, errors = saved(model)
                self.assertEqual(errors, [])
                after = run_on(build(again, seed=1), last + 1, end, moves)
                self.assertEqual(after, {year: one for year, one in straight.items() if year > last})
        return straight

    def line(self, found: dict, name: str, who: str = "pat") -> list:
        return [one[who][name] for one in found.values()]


class TestTheHomeBuyersPlan(_Saved):
    def test_a_balance_from_before_the_run(self):
        found = self.check(saver(owing(13200, 2021), end=2028))
        self.assertEqual(self.line(found, "T1:12900"), [1100, 1100, 1100])

    def test_a_withdrawal_in_the_run_and_an_early_repayment(self):
        # 15,000 in 2026. 600 of it is repaid in 2028: 1,000 - 600 in 2031, and then 14,000 over 14 years.
        election = {"election": "hbp_repayment", "person": "pat", "amount": 600, "until": 2028}
        spec = saver(account("rrsp", balance=70000), end=2032, events=[hbp(4, 15000), buy()])
        spec["people"][0]["accounts"][0] = {**BANK, "balance": 400000}
        spec["tax_elections"] = [election]
        found = self.check(spec, {(2028, 5): give(600, "rrsp")}, saves=(2026, 2028, 2030, 2031))
        self.assertEqual(self.line(found, "T1:12900"), [0, 0, 0, 0, 0, 400, 1000])

    def test_the_rest_of_the_limit_in_the_next_january(self):
        # 30,000 in December and 30,000 in January are one participation: 60,000 / 15 from 2031.
        home = buy() | {"at": {"year": 2027, "month": 2}}
        spec = saver(account("rrsp", balance=70000), end=2031, events=[hbp(12, 30000), hbp(1, 30000, 2027), home])
        spec["people"][0]["accounts"][0] = {**BANK, "balance": 400000}
        self.assertEqual(self.line(self.check(spec, saves=(2026, 2027)), "T1:12900"), [0, 0, 0, 0, 0, 4000])

    def test_a_home_bought_just_before_the_save(self):
        home = buy() | {"at": {"year": 2026, "month": 12}}
        spec = saver(account("rrsp", balance=70000), end=2027, events=[home, hbp(1, 30000, 2027)])
        spec["meta"]["accepted_warnings"].append("first_home_money_after_closing")
        self.assertEqual(self.line(self.check(spec), "T1:12900"), [0, 0])

    def test_after_the_rrsp_became_a_rrif(self):
        spec = saver(owing(13200, 2021), birth="1955-06", retirement_age=60, end=2028)
        self.check(spec)

    def test_a_balance_taken_over_from_a_spouse(self):
        block = {"hbp_first_withdrawal": 2023, "hbp_balance": 28500, "hbp_withdrawn": 30000}
        spec = household(account("rrsp", balance=50000, canada=block), married=True, end=2029)
        self.assertEqual(self.line(self.check(spec), "T1:12900", "robin"), [0, 0, 1900, 1900])


class TestTheFHSA(_Saved):
    def test_contributions_and_a_qualifying_withdrawal(self):
        spec = saver(
            OLD_FHSA, end=2029, events=[qualifying(4, 15000, 2027), buy() | {"at": {"year": 2027, "month": 5}}]
        )
        found = self.check(spec, {(2026, 5): give(5000), (2027, 2): give(8000)})
        self.assertEqual(self.line(found, "T1:20805"), [5000, 8000, 0, 0])

    def test_a_deduction_that_waits_until_the_accounts_have_closed(self):
        # The accounts become an RRSP at the end of 2027, and the 5,000 is deducted in 2029.
        election = {"election": "fhsa_deduction", "person": "pat", "amount": 0, "until": 2028}
        spec = saver(OLD_FHSA, end=2029, events=[qualifying(4, 15000), buy()]) | {"tax_elections": [election]}
        found = self.check(spec, {(2026, 2): give(5000)})
        self.assertEqual(self.line(found, "T1:20805"), [0, 0, 0, 5000])

    def test_an_excess_that_the_closed_accounts_did_not_hold(self):
        # 14,000 above the room of 8,000, and all of the money out for a home. It is taxed until later limits cover it.
        spec = saver(FHSA, end=2029, events=[qualifying(4), buy()])
        found = self.check(spec, {(2026, 3): give(30000)})
        self.assertGreater(self.line(found, "RC728")[2], 0)

    def test_the_examples_of_the_room(self):
        for moves in (
            {(2026, 10): give(13000)},
            {(2026, 9): give(10000), (2026, 11): take(5000), (2027, 3): give(1000), (2028, 3): give(18000)},
            {(2026, 3): give(14000), (2026, 7): take(7500), (2027, 2): give(9000), (2028, 2): give(9000)},
            {(2026, 3): give(8000), (2026, 9): take(8000), (2027, 3): give(16000), (2029, 3): give(16000)},
            {(2026, 2): move(11000), (2027, 2): give(4000), (2028, 2): give(9000)},
        ):
            with self.subTest(moves=sorted(moves)):
                self.check(saver(FHSA, account("rrsp", balance=20000), end=2029), moves)

    def test_any_history(self):
        rng = random.Random(1)
        for case in range(12):
            moves, balance = {}, 0
            for year in range(2026, 2032):
                for month in sorted(rng.sample(range(2, 13), rng.choice((0, 1, 2)))):
                    change, amount = rng.choice((give, give, take, move)), rng.choice((1000, 5000, 8000, 11000, 16000))
                    if change is take:
                        amount = min(amount, balance)
                    if amount:
                        balance += -amount if change is take else amount
                        moves[(year, month)] = change(amount)
            with self.subTest(case=case):
                self.check(saver(FHSA, account("rrsp", balance=200000), end=2031), moves, saves=(2027, 2029))

    def test_an_account_that_was_never_opened_has_no_history(self):
        # A home bought in May 2026, and an FHSA in July: nobody may open it, so it has no year of opening.
        model = build(yaml.safe_dump(saver(end=2028, events=[buy()])), seed=1)
        for _ in range(6):
            model.step()
        RegisteredAccount(model.household.people["pat"], "fhsa", country="CA", balance=0)
        model.step()
        (fhsa,) = [one for one in spec_from_model(model).people[0].accounts if one.kind == "fhsa"]
        self.assertIsNone(fhsa.canada)


class TestAHomeSold(_Saved):
    """A home that is sold in June 2026, and a withdrawal for another in April 2028."""

    CODE = "first_home_withdrawal_not_qualifying"

    def spec(self, owner: str, joint: bool) -> dict:
        spec = household(account("rrsp", balance=70000), OLD_FHSA, married=True, end=2028)
        spec["people"][1]["accounts"].append(account("tfsa"))
        old = house("old", 300000, 300000) | {"joint": joint}
        next(one for one in spec["people"] if one["id"] == owner)["housing"] = [old]
        sale = {"action": "sell_home", "person": owner, "at": {"year": 2026, "month": 6}, "home": "old"}
        spec["events"] = [sale | {"selling_cost_pct": 0}]
        return spec

    def refused(self, spec: dict) -> tuple[list, list]:
        """The withdrawals refused in 2028: of the whole spec, and of the household saved after 2026."""
        later = [hbp(4, 60000, 2028), qualifying(4, None, 2028), buy() | {"at": {"year": 2028, "month": 5}}]
        whole = {**spec, "events": [*spec["events"], *later]}
        model = build(yaml.safe_dump(spec), seed=1)
        run_on(model, 2026, 2026, {})
        rest = spec_from_model(model).model_dump(mode="json", by_alias=True, exclude_none=True)
        rest["events"] = later

        def found(one) -> list:
            kinds = [event["action"] for event in one["events"]]
            refused = [finding for finding in validate_spec(one) if finding.code == self.CODE]
            return [kinds[int(finding.path[7:-1])] for finding in refused]

        return found(whole), found(rest)

    def test_whose_home_it_was(self):
        both = ["hbp_withdrawal", "fhsa_withdrawal"]
        for owner, joint, expected in (
            ("pat", False, both),
            ("pat", True, both),
            ("robin", True, both),
            ("robin", False, ["hbp_withdrawal"]),
        ):
            with self.subTest(owner=owner, joint=joint):
                self.assertEqual(self.refused(self.spec(owner, joint)), (expected, expected))

    def test_somebody_without_an_account(self):
        spec = self.spec("pat", False)
        spec["people"][0]["accounts"] = [BANK]
        model = build(yaml.safe_dump(spec), seed=1)
        run_on(model, 2026, 2026, {})
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            again = spec_from_model(model)
        self.assertEqual([str(one.message) for one in caught if one.category is SpecWarning], [])
        said = [(one.person, one.year) for one in again.canada.last_lived_in_own_home]
        self.assertEqual(said, [("pat", 2026)])


class TestTheBlock(unittest.TestCase):
    def test_a_household_that_has_not_run_keeps_its_blocks(self):
        spec = saver(OLD_FHSA, owing(13200, 2021))
        again = spec_from_model(build(yaml.safe_dump(spec), seed=1))
        blocks = {one.id: one.canada for one in again.people[0].accounts if one.id != "bank"}
        self.assertEqual((blocks["fhsa"].opened, blocks["fhsa"].contributed), (2024, 16000))
        self.assertEqual((blocks["rrsp"].hbp_first_withdrawal, blocks["rrsp"].hbp_balance), (2021, 13200))

    def test_an_account_without_a_history_has_no_block(self):
        model = build(yaml.safe_dump(saver(account("rrsp", balance=100), account("tfsa", balance=100))), seed=1)
        model.step()
        self.assertEqual(
            [getattr(one, "canada", None) for one in spec_from_model(model).people[0].accounts], [None] * 3
        )

    def test_saved_part_way_through_a_year(self):
        # 5,000 of 8,000 went in by June: 3,000 of room is left, and the 5,000 is still to be deducted. The block is as the
        # year began, and the 5,000 is in the year so far.
        model = build(yaml.safe_dump(saver(FHSA, end=2027)), seed=1)
        give(5000)(model)
        for _ in range(6):
            model.step()
        spec, errors = saved(model)
        self.assertEqual(errors, [])
        (fhsa,) = [one for one in spec.people[0].accounts if one.id == "fhsa"]
        said = (fhsa.opening_room, fhsa.canada.opened, fhsa.canada.contributed, fhsa.canada.undeducted)
        self.assertEqual(said, (8000, 2026, 0, 0))
        self.assertEqual(fhsa.year_to_date.room_contributed, 5000)
        self.assertEqual(spec.people[0].year_to_date.canada.fhsa_contributed, 5000)
        found = run_on(build(spec, seed=1), 2026, 2027, {})
        self.assertEqual([one["pat"]["T1:20805"] for one in found.values()], [5000, 0])


if __name__ == "__main__":
    unittest.main()
