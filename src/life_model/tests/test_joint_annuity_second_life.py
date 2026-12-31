# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The second life of a spec's joint-and-survivor annuity that names no ``joint_annuitant``: the owner's spouse when the
payments begin, or when a contract already in payout enters the run."""

import copy
import unittest
import warnings

from ..insurance.annuity import Annuity, AnnuityPayoutType
from ..spec import build_household, spec_from_model, validate_spec
from .spec_helpers import fixture_config, minimal, spec_of

BANK = {"kind": "bank", "id": "bank", "balance": 50000, "interest_pct": 0}
#: Alex (40 in 2026) is paid from 2028.
DEFERRED = {
    "kind": "annuity",
    "id": "annuity",
    "annuity_type": "deferred",
    "balance": 50000,
    "payout_start_age": 42,
    "payout_type": "joint_and_survivor",
}
PAYING = {
    "kind": "annuity",
    "id": "annuity",
    "annuity_type": "immediate",
    "in_payout": True,
    "payout_monthly": 200,
    "payout_type": "joint_and_survivor",
}
IMMEDIATE = {
    "kind": "annuity",
    "id": "annuity",
    "annuity_type": "immediate",
    "balance": 50000,
    "payout_type": "joint_and_survivor",
}
MARRIED = {"marriages": [{"spouses": ["alex", "sam"], "year": 2020}]}
WIDOWED = {"widowed": [{"person": "alex", "year": 2020}]}


def _event(action: str, at, person: str = "alex", **fields) -> dict:
    return {"action": action, "person": person, "at": at, **fields}


def _household(*events: dict, accounts: tuple = (), relationships: dict | None = None) -> dict:
    data = copy.deepcopy(minimal())
    data["meta"]["end_year"] = 2030
    alex = data["people"][0]
    alex["jobs"] = []
    data["people"].append({**copy.deepcopy(alex), "id": "sam", "name": "Sam", "accounts": [{**BANK, "id": "other"}]})
    alex["accounts"] = [BANK, *accounts]
    data["events"] = list(events)
    if relationships is not None:
        data["relationships"] = relationships
    return data


def _built(data: dict):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_household(spec_of(data), config=fixture_config())


def _errors(data: dict) -> list:
    return [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]


class TestTheSecondLife(unittest.TestCase):
    def _annuity(self, data: dict) -> Annuity:
        """The annuity after the household, which validates, has run to the end."""
        self.assertEqual(_errors(data), [])
        built = _built(data)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built.model.checks = "strict"
            built.model.run()
        annuity = built.items["annuity"]
        self.assertTrue(annuity.is_annuitized)
        self.assertGreater(annuity.stat_payouts_received, 0)
        return annuity

    def _refused(self, data: dict, path: str, *words: str) -> None:
        (finding,) = _errors(data)
        self.assertEqual((finding.code, finding.path), ("no_joint_annuitant", f"{path}.joint_annuitant"))
        for word in words:
            self.assertIn(word, f"{finding.message} {finding.fix}")

    def test_a_widowed_person_is_paid_for_one_life(self):
        """The contract named the spouse who has died, so the payments that have not begun are for the owner's life."""
        for name, data in {
            "from the start": _household(accounts=(DEFERRED,), relationships=WIDOWED),
            "by an event": _household(_event("add_account", 2027, account=DEFERRED), relationships=WIDOWED),
        }.items():
            with self.subTest(name):
                self.assertEqual(self._annuity(data).payout_type, AnnuityPayoutType.LIFE_ONLY)

    def test_the_spouse_of_a_contract_in_payout(self):
        for name, data in {
            "from the start": _household(accounts=(PAYING,), relationships=MARRIED),
            "by an event": _household(_event("add_account", 2027, account=PAYING), relationships=MARRIED),
            "after a wedding": _household(
                _event("marry", 2027, spouse="sam"), _event("add_account", 2028, account=PAYING)
            ),
            "named": _household(accounts=({**PAYING, "joint_annuitant": "sam"},)),
        }.items():
            with self.subTest(name):
                annuity = self._annuity(data)
                self.assertEqual(annuity.payout_type, AnnuityPayoutType.JOINT_AND_SURVIVOR)
                self.assertEqual(annuity.joint_annuitant.name, "Sam")

    def test_a_contract_in_payout_after_the_second_life_has_died_pays_for_one(self):
        """The owner's payments are the same for as long as they live, and nothing follows them."""
        for named in ({}, {"joint_annuitant": "sam"}):
            with self.subTest(named=named):
                opens = _event("add_account", 2028, account={**PAYING, **named})
                data = _household(_event("die", 2027, "sam"), opens, relationships=MARRIED)
                self.assertEqual(self._annuity(data).payout_type, AnnuityPayoutType.LIFE_ONLY)

    def test_a_remarried_widowed_persons_contract_pays_the_present_spouse(self):
        """The earlier marriage's end says nothing about the spouse they have now, who is paid after them."""
        dies = _event("die", "2028-02")
        annuity = self._annuity(_household(dies, accounts=(PAYING,), relationships={**WIDOWED, **MARRIED}))
        self.assertEqual(annuity.payout_type, AnnuityPayoutType.JOINT_AND_SURVIVOR)
        self.assertEqual(annuity.joint_annuitant.name, "Sam")
        paid = dict.fromkeys(range(2026, 2031), 0.0)
        for entry in annuity.model.ledger:
            if "annuity" in f"{entry.cause} {entry.source}".lower():
                paid[entry.year] += entry.amount
        self.assertEqual({year: round(amount) for year, amount in paid.items()}, dict.fromkeys(paid, 2400))

    def test_a_contract_opened_in_the_month_of_the_wedding(self):
        """An account that an event opens is paid from the month after, when the two are married."""
        for name, account in {
            "immediate": IMMEDIATE,
            "deferred, at its age": DEFERRED,
            "fixed, at its age": {**DEFERRED, "annuity_type": "fixed"},
        }.items():
            for month in ("2026-01", "2028-06"):
                if month == "2026-01" and account is not IMMEDIATE:
                    continue
                events = _event("marry", month, spouse="sam"), _event("add_account", month, account=account)
                for order in (events, events[::-1]):
                    with self.subTest(name, month=month, first=order[0]["action"]):
                        self.assertEqual(self._annuity(_household(*order)).joint_annuitant.name, "Sam")

    def test_payments_that_begin_in_the_month_of_the_wedding(self):
        """A month's payments come before its events."""
        opens = _event("add_account", 2027, account=DEFERRED)
        for name, path, data in (
            (
                "there from the start",
                "people[0].accounts[1]",
                _household(_event("marry", "2026-01", spouse="sam"), accounts=(IMMEDIATE,)),
            ),
            ("opened earlier", "events[0].account", _household(opens, _event("marry", "2028-01", spouse="sam"))),
        ):
            with self.subTest(name):
                self._refused(data, path, "no spouse yet")

    def test_a_widowed_persons_contract_opened_in_payout_pays_for_one_life(self):
        """As it does in the household that was saved before the account opened."""
        opens = _event("add_account", 2028, account=PAYING)
        saved = _built(_household(_event("die", "2027-02", "sam"), opens, relationships=MARRIED))
        for _ in range(20):
            saved.model.step()
        for name, data in {
            "stated": _household(opens, relationships=WIDOWED),
            "saved": spec_from_model(saved.model).model_dump(mode="json", exclude_none=True, by_alias=True),
        }.items():
            with self.subTest(name):
                self.assertEqual(self._annuity(data).payout_type, AnnuityPayoutType.LIFE_ONLY)

    def test_a_wedding_after_the_other_has_died(self):
        """The run skips it, so there is no second life."""
        weds = _event("marry", "2028-06", spouse="sam")
        later = {"marriages": [{"spouses": ["alex", "sam"], "year": 2028}]}
        opens = _event("add_account", 2029, account=PAYING)
        for name, data in {
            "die": _household(opens, weds, _event("die", "2028-06", "sam")),
            "die, married in a year": _household(opens, _event("die", 2027, "sam"), relationships=later),
        }.items():
            with self.subTest(name):
                self._refused(data, "events[0].account", "never has a spouse")
        for death_age, refused in ((42, True), (43, False)):  # Sam turns 42 in 2028-03
            data = _household(opens, weds)
            data["people"][1].update(birth="1986-03", age=39, mortality="fixed_age", death_age=death_age)
            with self.subTest(death_age=death_age):
                self.assertEqual([f.code for f in _errors(data)], ["no_joint_annuitant"] if refused else [])

    def test_a_contract_in_payout_without_a_second_life(self):
        opens, weds = _event("add_account", 2027, account=PAYING), _event("marry", 2028, spouse="sam")
        for name, path, data, words in (
            ("widowed", "people[0].accounts[1]", _household(accounts=(PAYING,), relationships=WIDOWED), ("has died",)),
            ("weds later", "people[0].accounts[1]", _household(weds, accounts=(PAYING,)), ("2026-01", "2028-01")),
            ("opened first", "events[0].account", _household(opens, weds), ("2027-01", "2028-01")),
            (
                "opened first in a later marriage",
                "events[0].account",
                _household(opens, relationships={"marriages": [{"spouses": ["alex", "sam"], "year": 2028}]}),
                ("2027-01", "2028-01"),
            ),
            ("never", "events[0].account", _household(opens), ("never has a spouse",)),
        ):
            with self.subTest(name):
                self._refused(data, path, "life_only", *words)

    def test_payments_that_begin_before_the_wedding(self):
        weds = _event("marry", 2029, spouse="sam")
        self._refused(_household(weds, accounts=(DEFERRED,)), "people[0].accounts[1]", "2028-01", "2029-01")
        for data in (
            _household(_event("marry", 2027, spouse="sam"), accounts=(DEFERRED,)),
            _household(weds, accounts=({**DEFERRED, "payout_start_age": 44},)),
            _household(weds, accounts=({**DEFERRED, "annuity_type": "fixed", "payout_start_age": None},)),
        ):
            self.assertEqual(_errors(data), [])


if __name__ == "__main__":
    unittest.main()
