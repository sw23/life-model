# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the validator refuses of a Canadian registered account: a figure or a date the law does not allow, and an event that
comes too late for the account it names.

The sources: the CRA's First Home Savings Account pages ("Participating in your FHSAs", "Definitions for FHSAs"; an FHSA is an
arrangement entered into after March 31, 2023, "FHSA application package"), "How to participate in the Home Buyers' Plan" (60,000
for a participation), "Opening a TFSA" (18, or 19 where that is the age to enter a contract), Guide T4040 (an RRSP ends by December
31 of the year its owner turns 71; nothing can be contributed to a RRIF), Information Circulars IC72-22 (paragraph 11), IC78-18
(paragraph 19) and IC18-1 (paragraph 13), and the Income Tax Act, s.146.6(1).
"""

import unittest

import yaml

from ..api import build
from ..spec import dumps, loads, spec_from_model
from ..spec.validate import validate_spec
from .test_ca_accounts import account, built, retiree
from .test_ca_death import household
from .test_ca_first_home import OLD_FHSA, buy, hbp, lines, owing, saver


def errors(spec: dict) -> dict:
    """The errors on ``spec``: ``{code: (path, message, fix)}``."""
    found = [one for one in validate_spec(spec) if one.level == "error"]
    assert len({one.code for one in found}) == len(found), found
    return {one.code: (one.path, one.message, one.fix) for one in found}


class _Checks(unittest.TestCase):
    def refused(self, spec: dict, code: str, path: str, *said: str) -> None:
        found = errors(spec)
        self.assertEqual(list(found), [code])
        self.assertEqual(found[code][0], path)
        self.assertTrue(found[code][2])
        for words in said:
            self.assertIn(words, found[code][1])


class TestTheFHSARoom(_Checks):
    CODE = "fhsa_room_above_limit"

    def test_the_first_year_has_8000(self):
        self.assertEqual(errors(saver(account("fhsa", opening_room=8000))), {})
        self.refused(
            saver(account("fhsa", opening_room=40000)),
            self.CODE,
            "people[0].accounts[1].opening_room",
            "40,000",
            "8,000",
        )

    def test_an_account_opened_in_the_run(self):
        opening = {"action": "add_account", "person": "pat", "at": {"year": 2028, "month": 5}}
        self.assertEqual(
            errors(saver(end=2028, events=[opening | {"account": account("fhsa", opening_room=8000)}])), {}
        )
        spec = saver(end=2028, events=[opening | {"account": account("fhsa", opening_room=16000)}])
        self.refused(spec, self.CODE, "events[0].account.opening_room", "8,000")

    def test_a_later_year_has_what_the_years_so_far_left(self):
        """At most 8,000 and 8,000 carried forward, inside 40,000 less what went in; and what taxable withdrawals gave back. (How
        much of a year is unused is not checked: an excess that was withdrawn again gives participation room back.)"""
        for opened, contributed, restored, most in (
            (2025, 0, 0, 16000),  # nothing put in in the first year
            (2023, 8000, 0, 16000),  # 16,000 unused, 8,000 of it carried
            (2024, 0, 3000, 19000),
            (2026, 0, 0, 8000),
        ):
            block = {"opened": opened, "contributed": contributed, "restored_room": restored}
            for room, refused in ((most, []), (most + 1, [self.CODE])):
                with self.subTest(opened=opened, contributed=contributed, room=room):
                    spec = saver(account("fhsa", balance=20000, opening_room=room, canada=block))
                    self.assertEqual(list(errors(spec)), refused)

    def test_the_lifetime_limit(self):
        # 40,000 - 36,000, where the year alone would have 8,000.
        for room, refused in ((4000, []), (4001, [self.CODE])):
            with self.subTest(room=room):
                block = {"opened": 2023, "contributed": 36000}
                spec = saver(account("fhsa", balance=50000, opening_room=room, canada=block))
                spec["meta"] |= {"start_year": 2028, "end_year": 2028}
                spec["people"][0]["age"] = 38
                self.assertEqual(list(errors(spec)), refused)

    def test_the_carry_forward_of_the_deduction_limit(self):
        for carried, refused in ((8000, []), (8001, [self.CODE])):
            with self.subTest(carried=carried):
                block = {"opened": 2024, "carry_forward": carried}
                spec = saver(account("fhsa", balance=5000, opening_room=16000, canada=block))
                self.assertEqual(list(errors(spec)), refused)


class TestFirstHomeHistory(_Checks):
    def test_an_fhsa_opened_before_there_were_any(self):
        for opened in (2010, 2022):
            with self.subTest(opened=opened):
                self.refused(
                    saver(account("fhsa", balance=6000, canada={"opened": opened, "contributed": 6000})),
                    "fhsa_opened_before_plan",
                    "people[0].accounts[1].canada.opened",
                    "2023",
                )
        self.assertEqual(errors(saver(account("fhsa", balance=6000, canada={"opened": 2023, "contributed": 6000}))), {})

    def test_one_history_on_two_accounts(self):
        spec = saver(owing(5000, 2024), owing(7000, 2023) | {"id": "other"})
        self.refused(spec, "first_home_field_repeated", "people[0].accounts[2].canada", "Home Buyers' Plan")
        spec = saver(OLD_FHSA, OLD_FHSA | {"id": "other"})
        self.refused(spec, "first_home_field_repeated", "people[0].accounts[2].canada", "FHSA")

    def test_a_balance_above_what_can_be_withdrawn(self):
        path = "people[0].accounts[1].canada.hbp_balance"
        self.assertEqual(errors(saver(owing(60000, 2024))), {})
        self.refused(saver(owing(60001, 2024)), "hbp_balance_above_limit", path, "60,000")
        # A survivor owes what the spouse who died did too.
        spec = saver(owing(100000, 2024))
        spec["people"][0]["accounts"][1]["canada"]["hbp_from_spouse"] = 40000
        self.assertEqual(errors(spec), {})

    def test_more_left_by_a_spouse_than_is_owed(self):
        for left, refused in ((50000, []), (50001, ["hbp_from_spouse_above_balance"])):
            with self.subTest(left=left):
                spec = saver(owing(50000, 2024))
                spec["people"][0]["accounts"][1]["canada"]["hbp_from_spouse"] = left
                self.assertEqual(list(errors(spec)), refused)

    def test_more_left_by_a_spouse_than_they_could_withdraw(self):
        """ "You cannot withdraw more than $60,000 in total from your RRSPs under the HBP" (CRA, How to participate in the Home Buyers'
        Plan): a spouse leaves no more."""
        path = "people[0].accounts[1].canada.hbp_from_spouse"
        for left in (60001, 500000):
            with self.subTest(left=left):
                spec = saver(owing(left, 2024))
                spec["people"][0]["accounts"][1]["canada"]["hbp_from_spouse"] = left
                self.refused(spec, "hbp_from_spouse_above_limit", path, "60,000")
        spec = saver(owing(120000, 2024))
        spec["people"][0]["accounts"][1]["canada"]["hbp_from_spouse"] = 60000
        self.assertEqual(errors(spec), {})

    def test_a_history_on_an_account_opened_in_the_run(self):
        """What somebody had before the run cannot be in an account that is opened later."""
        for of_before in (
            account("fhsa", balance=6000, canada={"opened": 2024, "contributed": 6000}),
            owing(5000, 2024),
        ):
            with self.subTest(of_before["kind"]):
                opening = {"action": "add_account", "person": "pat", "at": {"year": 2027}, "account": of_before}
                self.assertEqual(errors(saver(of_before, end=2028)), {})
                self.refused(
                    saver(end=2028, events=[opening]),
                    "first_home_field_misplaced",
                    "events[0].account.canada",
                    next(iter(of_before["canada"])),
                )

    def test_less_withdrawn_than_is_owed(self):
        spec = saver(owing(50000, 2024))
        spec["people"][0]["accounts"][1]["canada"]["hbp_withdrawn"] = 100
        self.refused(spec, "hbp_withdrawn_below_balance", "people[0].accounts[1].canada.hbp_withdrawn")

    def test_a_balance_taken_over_is_saved(self):
        """Pat and Robin each owe 45,000: Robin, the survivor, owes 90,000."""
        block = {"hbp_first_withdrawal": 2024, "hbp_balance": 45000}
        spec = household(account("rrsp", balance=50000, canada=block), married=True, end=2032)
        spec["people"][1]["accounts"].append(account("rrsp", balance=50000, canada=block) | {"id": "theirs"})
        model = build(yaml.safe_dump(spec), seed=1)
        while model.year < 2027:
            model.step()
        again = loads(dumps(spec_from_model(model)))
        self.assertEqual([one for one in validate_spec(again) if one.level == "error"], [])
        after = build(again, seed=1)
        model.run()
        after.run()
        for year in (2029, 2030, 2032):
            mine, theirs = (lines(one.household.people["robin"], year) for one in (model, after))
            self.assertGreater(mine["T1:12900"], 0)
            self.assertAlmostEqual(mine["T1:12900"], theirs["T1:12900"], places=2)


class TestTheAgeOfTheOwner(_Checks):
    def test_an_rrsp_after_the_year_its_owner_turned_71(self):
        for kind in ("rrsp", "spousal_rrsp"):
            with self.subTest(kind=kind):
                self.assertEqual(errors(retiree(1955, account(kind, balance=1000))), {})
                self.refused(
                    retiree(1954, account(kind, balance=1000)),
                    "rrsp_past_conversion_age",
                    "people[0].accounts[1].kind",
                    "71",
                )
        opening = {"action": "add_account", "person": "pat", "at": {"year": 2027}, "account": account("rrsp")}
        self.refused(
            retiree(1955, end=2028, events=[opening]), "rrsp_past_conversion_age", "events[0].account.kind", "71"
        )

    def test_a_tfsa_before_18(self):
        young = saver(account("tfsa", balance=1000), birth="2010-01")
        self.refused(young, "tfsa_before_eligibility_age", "people[0].accounts[1].balance", "18")
        self.assertEqual(errors(saver(account("tfsa"), birth="2010-01")), {})
        self.assertEqual(errors(saver(account("tfsa", balance=1000), birth="2008-01")), {})

    def test_a_plan_into_a_rrif(self):
        plan = {"account": "rrif", "amount_annual": 500}
        spec = saver(account("rrif", balance=5000), contribution_plans=[plan])
        self.refused(spec, "rrif_takes_no_contributions", "people[0].contribution_plans[0].account")


class TestAnEventAfterTheConversion(_Checks):
    CODE = "event_after_rrsp_became_rrif"

    def event(self, year: int, **fields) -> dict:
        at = {"year": year, "month": 4}
        return {"action": "convert_rrsp_to_rrif", "person": "pat", "account": "rrsp", "at": at, **fields}

    def test_a_conversion_after_the_automatic_one(self):
        rrsp = account("rrsp", balance=50000)
        self.assertEqual(errors(retiree(1955, rrsp, end=2030, events=[self.event(2026)])), {})
        for fields in ({}, {"account": None}, {"at": {"age": 73}}):
            with self.subTest(fields=fields):
                spec = retiree(1955, rrsp, end=2030, events=[self.event(2028, **fields)])
                self.refused(spec, self.CODE, "events[0]", "2026")

    def test_a_second_conversion(self):
        rrsp = account("rrsp", balance=50000)
        spec = retiree(1960, rrsp, end=2030, events=[self.event(2027), self.event(2028)])
        self.refused(spec, self.CODE, "events[1]", "2027")

    def test_a_home_buyers_withdrawal_from_what_is_a_rrif(self):
        spec = saver(
            account("rrsp", balance=70000),
            end=2028,
            events=[self.event(2026, at={"year": 2026, "month": 2}), hbp(4, 1000), buy()],
        )
        self.refused(spec, self.CODE, "events[1]", "RRIF")

    def test_one_that_is_accepted_can_be_saved_and_loaded(self):
        rrsp = account("rrsp", balance=50000)
        model = build(yaml.safe_dump(retiree(1960, rrsp, end=2030, events=[self.event(2028)])), seed=1)
        while model.year < 2028:
            model.step()
        again = loads(dumps(spec_from_model(model)))
        self.assertEqual([one for one in validate_spec(again) if one.level == "error"], [])


class TestWhatIsSavedAfterAConversion(unittest.TestCase):
    """The checks accept a household saved during a run: nothing goes on being paid into a RRIF, and a survivor past the age for
    an RRSP has a RRIF."""

    def saved(self, model):
        spec = loads(dumps(spec_from_model(model)))
        self.assertEqual([one for one in validate_spec(spec) if one.level == "error"], [])
        return spec.people[0]

    def test_the_plans_and_the_sweep_into_the_rrsp_end(self):
        saving = {
            "contribution_plans": [{"account": "rrsp", "amount_annual": 500}],
            "savings_policy": {"cash_floor": 1000, "sweep_to": "rrsp"},
        }
        event = {"action": "convert_rrsp_to_rrif", "person": "pat", "at": {"year": 2026, "month": 4}}
        for birth, events, last in ((1955, [], (2027, 1)), (1960, [event], (2026, 6))):
            with self.subTest(birth=birth):
                spec = retiree(birth, account("rrsp", balance=50000, opening_room=0), end=2028, events=events)
                spec["people"][0] |= saving
                model = build(yaml.safe_dump(spec), seed=1)
                while (model.year, model.month) < last:
                    model.step()
                person = self.saved(model)
                self.assertFalse(person.contribution_plans)
                self.assertIsNone(person.savings_policy)

    def test_an_rrsp_left_to_an_older_spouse(self):
        for born, kind in ((1950, "rrif"), (1957, "rrsp")):
            with self.subTest(born=born):
                spec = household(account("rrsp", balance=100000), married=True, end=2028)
                spec["people"][1] |= {"birth": f"{born}-03", "age": 2025 - born}
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                while model.month < 9:
                    model.step()
                self.assertEqual(built(model, "rrsp").kind.code, kind)
                self.saved(model)
                # Nothing is due in the year it becomes a RRIF.
                while model.year < 2027:
                    model.step()
                self.assertAlmostEqual(built(model, "rrsp").balance, 100000, places=6)


if __name__ == "__main__":
    unittest.main()
