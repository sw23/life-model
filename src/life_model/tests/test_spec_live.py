# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A spec event applied to a running model between months equals the same event dated that month in the spec.

Each supported action is applied live before month ``m`` (January and July of the second simulated year) on two
synthetic households, and the run is compared with a run of the spec carrying the event dated month ``m``: the
model ledger, the tax returns, the event log and the model frame must be identical.
"""

import calendar
import copy
import functools
import unittest
import warnings

from ..spec import HouseholdSpec, SpecValidationError, build_model, load_example, to_data
from ..spec.live import NOT_LIVE, apply_event, schedule_event

START, END = 2026, 2028
MONTHS = ((2027, 1), (2027, 7))


def _homeowners() -> dict:
    """The married homeowners example with ids on the items the events name, a home equity line, and no events."""
    data = to_data(load_example("married_homeowners"))
    data["meta"]["end_year"] = END
    data["events"] = []
    john, jane = data["people"]
    john["accounts"][1]["id"] = "john_401k"
    jane["accounts"][2]["id"] = "jane_401k"
    john["housing"][0]["id"] = "house"
    jane["debts"][0]["id"] = "jane_car"
    john.setdefault("debts", []).append(
        {"kind": "heloc", "id": "house_line", "home": "house", "credit_limit": 50000, "rate_pct": 8}
    )
    return data


def _older_homeowners() -> dict:
    """:func:`_homeowners` with John at 61 and planning to claim Social Security at 70."""
    data = _homeowners()
    john = data["people"][0]
    john.update(age=61, birth="1964-11", retirement_age=65)
    john["public_pensions"][0]["claim_age"] = 70
    return data


def _renter() -> dict:
    """The single renter example with ids on the items the events name and no events."""
    data = to_data(load_example("single_renter"))
    data["meta"]["end_year"] = END
    data["events"] = []
    (sam,) = data["people"]
    ids = {"bank": "sam_bank", "401k": "sam_401k", "brokerage": "sam_brokerage", "roth_ira": "sam_roth"}
    for account in sam["accounts"]:
        if account["kind"] in ids:
            account["id"] = ids[account["kind"]]
    sam["debts"][0]["id"] = "sam_loan"
    return data


def _single_homeowner() -> dict:
    """A single earner with a mortgaged home, a home equity line, a 401(k), an IRA and Social Security."""
    person = {
        "id": "kim",
        "name": "Kim",
        "age": 61,
        "birth": "1964-09",
        "retirement_age": 66,
        "spending": {"amount_annual": 36000, "growth_pct": 2},
        "jobs": [{"id": "kim_job", "company": "Co", "salary_annual": 95000, "raise_pct": 2}],
        "accounts": [
            {"kind": "bank", "id": "kim_bank", "balance": 60000},
            {"kind": "401k", "id": "kim_401k", "job": "kim_job", "pretax_balance": 250000, "pretax_contrib_pct": 6},
            {"kind": "traditional_ira", "id": "kim_ira", "balance": 80000},
            {"kind": "brokerage", "id": "kim_brokerage", "balance": 40000},
        ],
        "housing": [
            {
                "kind": "home",
                "id": "kim_home",
                "name": "House",
                "purchase_price": 300000,
                "down_payment": 60000,
                "mortgage": {"original_amount": 240000, "rate_pct": 6.5, "term_years": 30, "origination": "2020-01"},
                "expenses": {"property_tax_pct": 1.0, "insurance_pct": 0.4, "maintenance_annual": 1500},
            }
        ],
        "debts": [{"kind": "heloc", "id": "kim_line", "home": "kim_home", "credit_limit": 40000, "rate_pct": 9}],
        "public_pensions": [
            {
                "program": "social_security",
                "claim_age": 67,
                "earnings_history": {year: 70000 for year in range(1990, 2026)},
            }
        ],
    }
    return {"meta": {"name": "kim", "start_year": START, "end_year": END}, "people": [person], "events": []}


_NEW_HOME = {
    "kind": "home",
    "id": "new_home",
    "name": "New house",
    "purchase_price": 250000,
    "down_payment": 50000,
    "mortgage": {"original_amount": 200000, "rate_pct": 6.0, "term_years": 30},
    "expenses": {"property_tax_pct": 1.0, "insurance_pct": 0.4, "maintenance_annual": 1200},
}
#: An event dated on the last day of its month (``_at``).
_LAST_DAY = {"at": {"day": "last"}}
_NEW_JOB = {"id": "new_job", "company": "NewCo", "salary_annual": 70000, "raise_pct": 2}


def _cases() -> dict:
    """``{action: [(household, event without at), ...]}``: each supported action on two households."""
    homeowners, renter, single = _homeowners, _renter, _single_homeowner
    return {
        "change_contribution": [
            (homeowners, {"person": "john", "action": "change_contribution", "account": "john_401k", "pay_pct": 12}),
            (renter, {"person": "sam", "action": "change_contribution", "account": "sam_roth", "amount_annual": 3000}),
        ],
        "stop_contribution": [
            (homeowners, {"person": "jane", "action": "stop_contribution", "account": "jane_401k"}),
            (single, {"person": "kim", "action": "stop_contribution", "account": "kim_401k", "bucket": "pretax"}),
        ],
        "contribute": [
            (renter, {"person": "sam", "action": "contribute", "account": "sam_roth", "amount": 2500}),
            (single, {"person": "kim", "action": "contribute", "account": "kim_brokerage", "amount": 8000}),
        ],
        "prepay_mortgage": [
            (
                homeowners,
                {**_LAST_DAY, "person": "john", "action": "prepay_mortgage", "home": "house", "cash_fraction": 0.5},
            ),
            (
                single,
                {**_LAST_DAY, "person": "kim", "action": "prepay_mortgage", "home": "kim_home", "cash_fraction": 1},
            ),
        ],
        "change_spending": [
            (homeowners, {"person": "jane", "action": "change_spending", "change_pct": -10}),
            (renter, {"person": "sam", "action": "change_spending", "amount_annual": 45000}),
        ],
        "one_time_expense": [
            (homeowners, {"person": "john", "action": "one_time_expense", "amount": 6000}),
            (single, {"person": "kim", "action": "one_time_expense", "amount": 15000}),
        ],
        "recurring_expense": [
            (renter, {"person": "sam", "action": "recurring_expense", "amount_annual": 2400}),
            (single, {"person": "kim", "action": "recurring_expense", "amount_annual": 5000, "until": {"year": 2027}}),
        ],
        "add_account": [
            (
                renter,
                {
                    "person": "sam",
                    "action": "add_account",
                    "account": {"kind": "bank", "id": "sam_savings", "balance": 1000},
                },
            ),
            (
                single,
                {
                    "person": "kim",
                    "action": "add_account",
                    "account": {"kind": "roth_ira", "id": "kim_roth", "balance": 5000},
                },
            ),
        ],
        "convert_to_roth": [
            (single, {"person": "kim", "action": "convert_to_roth", "amount": 20000, "source": "kim_ira"}),
            (homeowners, {"person": "john", "action": "convert_to_roth", "fill_bracket_pct": 22}),
        ],
        "retire": [
            (homeowners, {"person": "jane", "action": "retire"}),
            (single, {"person": "kim", "action": "retire"}),
        ],
        "change_job": [
            (homeowners, {"person": "john", "action": "change_job", "job": "john_job", "salary_annual": 58000}),
            (renter, {"person": "sam", "action": "change_job", "job": "sam_job", "stop": True, "new_job": _NEW_JOB}),
        ],
        "refinance": [
            (homeowners, {"person": "john", "action": "refinance", "debt": "house", "rate_pct": 3.0, "term_years": 15}),
            (
                single,
                {
                    "person": "kim",
                    "action": "refinance",
                    "debt": "kim_home",
                    "rate_pct": 5.0,
                    "term_years": 20,
                    "costs": 3000,
                },
            ),
        ],
        "heloc_draw": [
            (homeowners, {"person": "john", "action": "heloc_draw", "heloc": "house_line", "amount": 10000}),
            (single, {"person": "kim", "action": "heloc_draw", "heloc": "kim_line", "amount": 15000}),
        ],
        "sell_home": [
            (homeowners, {"person": "john", "action": "sell_home", "home": "house"}),
            (single, {"person": "kim", "action": "sell_home", "home": "kim_home", "selling_cost_pct": 6}),
        ],
        "buy_home": [
            (renter, {"person": "sam", "action": "buy_home", "home": _NEW_HOME}),
            (single, {"person": "kim", "action": "buy_home", "home": _NEW_HOME}),
        ],
        "move": [
            (renter, {"person": "sam", "action": "move", "state": "TX"}),
            (single, {"person": "kim", "action": "move", "state": "FL"}),
        ],
        "end_rental": [(renter, {"person": "sam", "action": "end_rental", "rental": "apartment"})],
        "start_rental": [
            (
                renter,
                {
                    "person": "sam",
                    "action": "start_rental",
                    "rental": {"kind": "rental", "id": "second", "rent_monthly": 900},
                },
            )
        ],
    }


def _build(data: dict):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), seed=5, check=False)


def _outputs(model) -> dict:
    ledger = [
        (e.year, e.month, e.stage, e.kind, e.amount, e.from_account, e.to_account, e.source, e.sink, e.cause)
        for e in model.ledger.entries
    ]
    returns = sorted((repr(key), repr(value)) for key, value in model.tax_returns.items())
    events = [sorted((k, repr(v)) for k, v in vars(e).items()) for e in model.event_log.list]
    return {"ledger": ledger, "returns": returns, "events": events, "frame": model.result().model_frame.to_dict("list")}


def _at(event: dict, year: int, month: int) -> dict:
    """``event`` dated ``year``-``month`` (on its month's last day when its ``at`` asks for it)."""
    day = event.get("at", {}).get("day")
    at = {"year": year, "month": month}
    if day is not None:
        at["day"] = calendar.monthrange(year, month)[1] if day == "last" else day
    return {**copy.deepcopy(event), "at": at}


def _dated(data: dict, event: dict, year: int, month: int) -> dict:
    data = copy.deepcopy(data)
    data.setdefault("events", []).append(_at(event, year, month))
    model = _build(data)
    model.run()
    return _outputs(model)


def _stepped_to(data: dict, year: int, month: int):
    model = _build(data)
    while (model.year, model.month) != (year, month):
        model.step()
    return model


def _live(data: dict, event: dict, year: int, month: int) -> dict:
    model = _stepped_to(data, year, month)
    apply_event(model, _at(event, year, month) if "at" in event else copy.deepcopy(event))
    model.run()
    return _outputs(model)


@functools.cache
def _without_event(make) -> dict:
    model = _build(make())
    model.run()
    return _outputs(model)


class LiveEventsEqualDatedEvents(unittest.TestCase):
    def assert_equivalent(self, make, event, year, month):
        expected = _dated(make(), event, year, month)
        actual = _live(make(), event, year, month)
        for part in expected:
            self.assertEqual(actual[part], expected[part], part)
        # The event changed the run.
        self.assertNotEqual(actual, _without_event(make))

    def test_every_supported_action(self):
        for action, cases in _cases().items():
            for make, event in cases:
                for year, month in MONTHS:
                    with self.subTest(action=action, household=make.__name__, month=f"{year}-{month:02d}"):
                        self.assert_equivalent(make, event, year, month)

    def test_reserve_cash(self):
        for make, bank, person in ((_renter, "sam_bank", "sam"), (_single_homeowner, "kim_bank", "kim")):
            for year, month in MONTHS:
                event = {
                    "person": person,
                    "action": "reserve_cash",
                    "bank": bank,
                    "amount": 5000,
                    "release_on": f"{year}-{month + 3:02d}-01",
                }
                data = make()
                dated = copy.deepcopy(data)
                dated["events"].append({**event, "at": {"year": year, "month": month, "day": 15}})
                model = _build(dated)
                model.run()
                live = _stepped_to(data, year, month)
                apply_event(live, {**event, "at": {"year": year, "month": month, "day": 15}})
                live.run()
                with self.subTest(household=make.__name__, month=month):
                    self.assertEqual(_outputs(live), _outputs(model))

    def test_claim_social_security(self):
        # Kim (born September 1964) and John (born November 1964 here) claim at 63, the age they reach in 2027: the
        # claim starts in their birth month either way.
        for make, event in (
            (_single_homeowner, {"person": "kim", "action": "claim_social_security"}),
            (_older_homeowners, {"person": "john", "action": "claim_public_pension", "program": "social_security"}),
        ):
            for year, month in MONTHS:
                with self.subTest(household=make.__name__, month=month):
                    self.assert_equivalent(make, event, year, month)

    def test_a_later_month_and_a_relative_event(self):
        data = _single_homeowner()
        event = {"id": "raise", "person": "kim", "action": "change_job", "job": "kim_job", "salary_annual": 99000}
        follow = {"person": "kim", "action": "one_time_expense", "amount": 2000}
        dated = copy.deepcopy(data)
        dated["events"] += [
            {**event, "at": {"year": 2027, "month": 9}},
            {**follow, "at": {"relative": {"after": "raise", "years": 1}}},
        ]
        expected = _build(dated)
        expected.run()
        model = _stepped_to(data, 2027, 2)
        schedule_event(model, {**event, "at": {"year": 2027, "month": 9}})
        schedule_event(model, {**follow, "at": {"relative": {"after": "raise", "years": 1}}})
        model.run()
        self.assertEqual(_outputs(model), _outputs(expected))
        self.assertEqual([e.action for e in model.household.live_events], ["change_job", "one_time_expense"])


class LiveEventsAreChecked(unittest.TestCase):
    def test_schema_errors_raise(self):
        model = _stepped_to(_renter(), 2027, 1)
        with self.assertRaises(SpecValidationError) as caught:
            apply_event(model, {"person": "sam", "action": "change_spending"})
        self.assertTrue(all(f.path.startswith("events[") for f in caught.exception.findings))

    def test_validator_errors_raise(self):
        model = _stepped_to(_renter(), 2027, 1)
        with self.assertRaises(SpecValidationError):
            apply_event(model, {"person": "sam", "action": "contribute", "account": "no_such_account", "amount": 5})
        with self.assertRaises(SpecValidationError):
            apply_event(model, {"person": "nobody", "action": "retire"})

    def test_timing_is_refused_outside_the_coming_month(self):
        model = _stepped_to(_renter(), 2027, 7)
        with self.assertRaises(ValueError):
            schedule_event(model, {"person": "sam", "action": "retire", "at": {"year": 2027, "month": 3}})
        with self.assertRaises(ValueError):
            apply_event(model, {"person": "sam", "action": "retire", "at": {"year": 2027, "month": 9}})
        with self.assertRaises(ValueError):
            # Kim turned 63 in September 2027: a claim dated October 2027 (at 63) would have started then.
            apply_event(
                _stepped_to(_single_homeowner(), 2027, 10), {"person": "kim", "action": "claim_social_security"}
            )
        with self.assertRaises(ValueError):
            # John, 67 in June 2027 and claiming at 67, already receives benefits: a dated claim at 68 would have
            # left 2027's benefits unpaid.
            homeowners = _homeowners()
            homeowners["people"][0].update(age=65, birth="1960-06", retirement_age=65)
            homeowners["people"][0]["public_pensions"][0]["claim_age"] = 66
            later = _stepped_to(homeowners, 2027, 8)
            schedule_event(later, {"person": "john", "action": "claim_social_security", "at": {"year": 2028}})
        self.assertEqual(model.household.live_events, [])

    def test_unsupported_actions(self):
        self.assertEqual(set(NOT_LIVE), {"die", "divorce"})
        model = _stepped_to(_renter(), 2027, 1)
        with self.assertRaises(NotImplementedError):
            apply_event(model, {"person": "sam", "action": "die"})

    def test_only_between_months_and_before_the_end(self):
        model = _build(_renter())
        model.run()
        with self.assertRaises(RuntimeError):
            apply_event(model, {"person": "sam", "action": "retire"})


if __name__ == "__main__":
    unittest.main()
