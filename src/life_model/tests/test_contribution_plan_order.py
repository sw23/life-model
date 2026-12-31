# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's ``contribution_plans`` are paid each month in the order listed: the first has the month's cash, and what is left
of a yearly limit two of them share, before the next. A saved household keeps the order, and an account has one plan."""

import unittest
import warnings

from ..spec import build_household, dumps, loads, spec_from_model, validate_spec
from ..spec.builder import canonical
from .spec_helpers import fixture_config, minimal, spec_of

TRADITIONAL = {"account": "traditional", "amount_annual": 8400}
ROTH = {"account": "roth", "amount_annual": 6000}


def _household(*plans: dict, events: list | None = None, balance: float = 50000) -> dict:
    data = minimal(
        accounts=[
            {"kind": "bank", "balance": balance, "interest_pct": 0},
            {"kind": "traditional_ira", "id": "traditional", "balance": 0, "growth_pct": 0},
            {"kind": "roth_ira", "id": "roth", "balance": 0, "growth_pct": 0},
            {"kind": "brokerage", "id": "taxable", "balance": 0, "growth_pct": 0},
        ],
        contribution_plans=list(plans),
    )
    data["events"] = events or []
    return data


def _built(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_household(data if not isinstance(data, dict) else spec_of(data), config=fixture_config(), seed=1)


class TestTheOrderOfThePlans(unittest.TestCase):
    def test_the_first_has_the_limit_the_two_share(self):
        """700 and 500 a month use up a limit of 6,500 in the sixth month, which has 500 left: the first listed gets it."""
        for plans, traditional, roth in (((TRADITIONAL, ROTH), 4000, 2500), ((ROTH, TRADITIONAL), 3500, 3000)):
            with self.subTest(traditional=traditional):
                built = _built(_household(*plans))
                for account in ("traditional", "roth"):
                    built.items[account]._contribution_limit_override = 6500
                for _ in range(12):
                    built.model.step()
                self.assertAlmostEqual(built.items["traditional"].balance, traditional)
                self.assertAlmostEqual(built.items["roth"].balance, roth)

    def test_the_first_has_the_cash(self):
        taxable = {"account": "taxable", "amount_annual": 600000}
        for plans, contributed in (((taxable, ROTH), 0), ((ROTH, taxable), 500)):
            built = _built(_household(*plans, balance=5000))
            built.model.step()
            self.assertAlmostEqual(built.items["roth"].balance, contributed)

    def test_a_saved_household_keeps_it(self):
        """At the start and during a run, after an event has changed the first plan too."""
        change = {
            "action": "change_contribution",
            "person": "alex",
            "at": 2027,
            "account": "roth",
            "amount_annual": 3000,
        }
        taxable = {"account": "taxable", "amount_annual": 1200}
        for plans in ((ROTH, taxable, TRADITIONAL), (TRADITIONAL, ROTH, taxable)):
            named = [plan["account"] for plan in plans]
            built = _built(_household(*plans, events=[change]))
            self.assertEqual([plan.account for plan in canonical(built.spec).people[0].contribution_plans], named)
            for month in range(15):
                with self.subTest(named=named, month=month):
                    saved = loads(dumps(spec_from_model(built.model)))
                    self.assertEqual([plan.account for plan in saved.people[0].contribution_plans], named)
                built.model.step()


class TestOnePlanAnAccount(unittest.TestCase):
    def _codes(self, data) -> list:
        return [(f.code, f.path) for f in validate_spec(data, config=fixture_config()) if f.level == "error"]

    def test_a_second_one_is_refused(self):
        """It would replace the first, whatever the years of the two."""
        early = {**ROTH, "end": 2027}
        late = {**ROTH, "amount_annual": 7000, "start": 2028}
        data = _household(early, TRADITIONAL, late)
        self.assertEqual(self._codes(data), [("duplicate_contribution_plan", "people[0].contribution_plans[2]")])

    def test_the_buckets_of_a_401k_are_apart(self):
        def plan(bucket=None) -> dict:
            return {"account": "plan", "source": "payroll", "pay_pct": 5, **({"bucket": bucket} if bucket else {})}

        for plans, refused in (((plan(), plan("roth")), False), ((plan(), plan("pretax")), True)):
            data = _household(*plans)
            data["people"][0]["accounts"].append({"kind": "401k", "id": "plan", "job": "job"})
            with self.subTest(plans=plans):
                self.assertEqual(bool(self._codes(data)), refused)


if __name__ == "__main__":
    unittest.main()
