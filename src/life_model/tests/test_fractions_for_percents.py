# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A percent written as a fraction (0.8 for 80%) is a warning, by a limit that fits its field: below 1 where real percents are
above it, 1 or 2 for a share or a multiple, less where smaller percents are real."""

import copy
import unittest
from typing import get_args

from pydantic import BaseModel

from ..spec import schema as s
from ..spec import validate_spec
from ..spec.validate import _percents
from .spec_helpers import fixture_config, minimal

IRA = {"kind": "traditional_ira", "id": "ira", "balance": 1000}
HOME = {"kind": "home", "id": "home", "purchase_price": 400000, "expenses": {}}


def _with(place: str, value) -> dict:
    """A household with the item ``value`` at ``place``: a field of the person, or a collection of the household."""
    data = copy.deepcopy(minimal())
    person = data["people"][0]
    person["accounts"].append(copy.deepcopy(IRA))
    if place in ("events", "economy"):
        data["events" if place == "events" else "economy"] = [value] if place == "events" else value
        person["housing"] = [copy.deepcopy(HOME)]
    elif place in ("accounts", "insurance", "debts", "housing", "contribution_plans"):
        person[place] = [*person.get(place, []), value]
    elif place == "jobs":
        person["jobs"][0].update(value)
    else:
        person[place] = {**person.get(place, {}), **value} if isinstance(value, dict) else value
    return data


def _event(action: str, **fields) -> dict:
    return {"action": action, "person": "alex", "at": 2027, **fields}


#: By field: where it goes, what makes the item with a value, a fraction for it and the percent it stands for.
CASES = {
    "schedule": ("spending", lambda v: {"schedule": [[50, v]]}, (0.8, 1, 1.2), (80, 100, 120, 5)),
    "raises": ("jobs", lambda v: {"raises": [[2027, v]]}, (0.03, 0.2, 0.5, -0.1), (3, 0.6, 0, -10)),
    "raise_pct": ("jobs", lambda v: {"raise_pct": v}, (0.02, 0.25), (2, 0.5, 0.3, 0)),
    "bonus_pct": ("jobs", lambda v: {"bonus_pct": v}, (0.15,), (15, 1)),
    "bonus_range_pct": ("jobs", lambda v: {"bonus_pct": 10, "bonus_range_pct": [0, v]}, (1, 1.5), (100, 150)),
    "match_pct": (
        "accounts",
        lambda v: {"kind": "401k", "job": "job", "match_tiers": [{"match_pct": v, "up_to_pay_pct": 6}]},
        (0.5, 1),
        (50, 100),
    ),
    "up_to_pay_pct": (
        "accounts",
        lambda v: {"kind": "401k", "job": "job", "match_tiers": [{"match_pct": 100, "up_to_pay_pct": v}]},
        (0.06, 0.1),
        (6, 1, 0.5),
    ),
    "fixed income": (
        "accounts",
        lambda v: {"kind": "fixed_income", "instrument": "cd", "face": 1000, "rate_pct": v},
        (0.04, 0.095),
        (4, 0.5, 0.125, 0.1, 0),
    ),
    "pay_pct": ("contribution_plans", lambda v: {"account": "ira", "pay_pct": v}, (0.1,), (10, 1)),
    "fill_bracket_pct": ("roth_conversion", lambda v: {"fill_bracket_pct": v}, (0.22,), (22,)),
    "benefit_pct": (
        "insurance",
        lambda v: {"kind": "disability", "premium_annual": 1, "coverage_amount": 0, "benefit_pct": v},
        (0.6, 1),
        (60, 100),
    ),
    "coinsurance_pct": (
        "insurance",
        lambda v: {"kind": "health", "premium_annual": 1, "coverage_amount": 0, "coinsurance_pct": v},
        (0.2, 1),
        (20, 0),
    ),
    "property_tax_pct": (
        "housing",
        lambda v: {**HOME, "expenses": {"property_tax_pct": v}},
        (0.012,),
        (1.2, 0.3, 0.1),
    ),
    "the growth of a bill": (
        "housing",
        lambda v: {**HOME, "expenses": {"hoa_monthly": 100, "hoa_growth_pct": v}},
        (0.03,),
        (3, 0.5, 0),
    ),
    "a cap on an assessment": (
        "housing",
        lambda v: {**HOME, "expenses": {"property_tax_pct": 1, "assessment_growth_cap_pct": v}},
        (0.02,),
        (2, 0.5),
    ),
    "the rate of a loan": (
        "debts",
        lambda v: {"kind": "car", "original_amount": 9000, "rate_pct": v, "term_months": 60, "origination": "2025-12"},
        (0.05, 0.2),
        (5, 0.9, 0.5, 0),
    ),
    "the rate of a card": (
        "debts",
        lambda v: {"kind": "credit_card", "credit_limit": 9000, "rate_pct": v},
        (0.18, 0.36),
        (18, 0.99, 0),
    ),
    "growth_pct": ("accounts", lambda v: {**IRA, "id": "more", "growth_pct": v}, (0.07,), (7, 0.5, 0, -20)),
    "a spending cut": ("events", lambda v: _event("change_spending", change_pct=v), (-0.2, 0.1, -0.5), (-20, 10)),
    "selling_cost_pct": (
        "events",
        lambda v: _event("sell_home", home="home", selling_cost_pct=v),
        (0.06,),
        (6, 0.9, 0),
    ),
    "equity_mean_pct": (
        "economy",
        lambda v: {"mode": "stochastic", "stochastic": {"equity_mean_pct": v}},
        (0.07,),
        (7, 0),
    ),
    "a path": (
        "economy",
        lambda v: {"mode": "path", "paths": {"equity_return_pct": {2026: 0, 2027: v}}},
        (0.07, -0.3, -0.5),
        (7, -30, 0),
    ),
    "low inflation": (
        "economy",
        lambda v: {"mode": "path", "paths": {"inflation_pct": {2026: v, 2027: 2 * v}}},
        (0.02,),
        (0.4, 2),
    ),
}


def _fractions(data: dict) -> list[str]:
    return [f.path for f in validate_spec(data, config=fixture_config()) if f.code == "fraction_percent"]


class TestFractionsForPercents(unittest.TestCase):
    def test_each_field(self):
        for name, (place, item, fractions, percents) in CASES.items():
            for value in (*fractions, *percents):
                with self.subTest(name, value=value):
                    self.assertEqual(len(_fractions(_with(place, item(value)))), int(value in fractions))

    def test_the_path_and_what_was_meant(self):
        data = _with("spending", {"schedule": [[50, 80], [60, 1.1]]})
        (finding,) = [f for f in validate_spec(data, config=fixture_config()) if f.code == "fraction_percent"]
        self.assertEqual(finding.path, "people[0].spending.schedule[1][1]")
        self.assertIn("1.1 looks like a multiple", finding.message)
        self.assertEqual(finding.fix, "did you mean 110?")
        path = _with("economy", {"mode": "path", "paths": {"inflation_pct": {2026: 0.02, 2027: 0.03}}})
        self.assertEqual(_fractions(path), ["economy.paths.inflation_pct"])

    def test_a_path_with_a_quiet_year_is_one_of_percents(self):
        years = {2026: 0.1, 2027: 1.3, 2028: 2.1}
        self.assertEqual(_fractions(_with("economy", {"mode": "path", "paths": {"inflation_pct": years}})), [])

    def test_a_bank_that_pays_next_to_nothing(self):
        """0.01% is what many accounts pay."""
        data = minimal(accounts=[{"kind": "bank", "balance": 1000, "interest_pct": 0.01}])
        self.assertEqual(_fractions(data), [])

    def test_a_bracket_that_does_not_exist_is_an_error(self):
        event = _event("convert_to_roth", fill_bracket_pct=23)
        for data, path in (
            (_with("roth_conversion", {"fill_bracket_pct": 0.22}), "people[0].roth_conversion.fill_bracket_pct"),
            (_with("events", event), "events[0].fill_bracket_pct"),
        ):
            found = [(f.code, f.path) for f in validate_spec(data) if f.level == "error"]
            self.assertEqual(found, [("unknown_bracket", path)])
        self.assertEqual(
            [f for f in validate_spec(_with("events", {**event, "fill_bracket_pct": 24})) if f.level == "error"], []
        )

    def test_the_warning_can_be_accepted(self):
        """Everywhere, or where the small percent is meant: another one still warns."""
        data = _with("jobs", {"raises": [[2027, 0.2], [2028, 3], [2029, 0.4]]})
        first, second = "people[0].jobs[0].raises[0][1]", "people[0].jobs[0].raises[2][1]"
        for accepted, left in (
            ([], [first, second]),
            (["fraction_percent"], []),
            ([f"fraction_percent@{first}"], [second]),
        ):
            data["meta"]["accepted_warnings"] = accepted
            with self.subTest(accepted=accepted):
                self.assertEqual(_fractions(data), left)


#: The percent fields without the warning: rates that are often this small, and the parts of a whole that must add up to 100.
WITHOUT = {
    "BankAccount.interest_pct",
    "CashReserveAccount.interest_pct",
    "ReserveCashEvent.interest_pct",
    "DonorAdvisedFund.management_fee_pct",
    "Fx.cost_pct",
    "StockPlan.vesting_schedule_pct",
    "StockPlan.signon_vesting_schedule_pct",
    "StockGrant.vesting_schedule_pct",
}


class TestEveryPercentField(unittest.TestCase):
    def _fields(self):
        found, seen = {}, set()

        def walk(annotation) -> None:
            if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                if annotation in seen:
                    return
                seen.add(annotation)
                for name, info in annotation.model_fields.items():
                    extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
                    if extra.get(s.UNIT_KEY) == "percent":
                        found[f"{annotation.__name__}.{name}"] = extra
                    walk(info.annotation)
            for part in get_args(annotation):
                walk(part)

        walk(s.HouseholdSpec)
        return found

    def test_each_has_a_limit_or_a_reason_for_none(self):
        without = {
            name
            for name, extra in self._fields().items()
            if not extra.get(s.ABOVE_ONE_KEY) and s.FRACTION_LIMIT_KEY not in extra
        }
        without = {name for name in without if not name.endswith((".allocation_pct", ".expense_ratio_pct"))}
        self.assertEqual(sorted(without ^ WITHOUT), [])

    def test_the_values_of_a_field(self):
        self.assertEqual(_percents(5.0, "a"), [("a", 5.0)])
        self.assertEqual(_percents("economy", "a"), [])
        self.assertEqual(_percents((50, 150), "a"), [("a[0]", 50), ("a[1]", 150)])
        self.assertEqual(_percents([(2027, 3)], "a"), [("a[0][1]", 3)])


if __name__ == "__main__":
    unittest.main()
