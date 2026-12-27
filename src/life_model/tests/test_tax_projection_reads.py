# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The tax projection helpers are pure reads between months.

Every tax computation records the taxable share of the year's Social Security benefits on the members' income
ledgers. A projection asked between two months (the cash left after the tax holdback, the year's unpaid tax, the room
left in a bracket) must put the ledgers back as it found them: a run that asks before every month equals a run that
never asks, on the model's ledger, returns, events and frame. The engine's own callers keep their recorded state
through ``refresh_ledger=True``; the year-end adjustments figure the taxable share themselves (their MAGIs), so on
this household that recorded state does not move the year's return either (the last test).
"""

import copy
import functools
import unittest
import warnings

from ..countries.us.policies import conversion_room
from ..people.payment_unit import PaymentUnit
from ..policies import available_cash_after_tax, unit_tax_holdback
from ..spec import HouseholdSpec, build_model, load_example, to_data


def _retiree() -> dict:
    """A single retiree on a pension and Social Security with a student loan: the loan's interest deduction phases
    out by MAGI, and the taxable share of the benefits is what puts the MAGI in the phase-out range."""
    person = {
        "id": "sam",
        "name": "Sam",
        "age": 68,
        "birth": "1957-03",
        "retirement_age": 65,
        "spending": {"amount_annual": 40000, "growth_pct": 2},
        "accounts": [
            {"kind": "bank", "balance": 60000},
            {"kind": "traditional_ira", "balance": 600000},
            {
                "kind": "pension",
                "company": "County",
                "vesting_years": 5,
                "years_of_service": 30,
                "benefit_multiplier_pct": 2.5,
                "final_salary_annual": 90000,
            },
        ],
        "debts": [
            {
                "kind": "student",
                "loan_type": "plus",
                "original_amount": 40000,
                "balance": 30000,
                "rate_pct": 7,
                "term_years": 10,
            }
        ],
        "public_pensions": [
            {
                "program": "social_security",
                "claim_age": 67,
                "earnings_history": {year: 60000 for year in range(1980, 2021)},
            }
        ],
    }
    return {
        "meta": {"name": "retiree", "start_year": 2026, "end_year": 2028, "default_state": "FL"},
        "people": [person],
    }


def _homeowners() -> dict:
    data = to_data(load_example("married_homeowners"))
    data["meta"]["end_year"] = data["meta"]["start_year"] + 3
    return data


HOUSEHOLDS = {"retiree": _retiree, "married_homeowners": _homeowners}


def _unit(person):
    return PaymentUnit.for_member(person)


def _us_filing_unit(person):
    return _unit(person).coordinator.filing_unit("US").state


#: Each projection helper, called for one living person.
HELPERS = {
    "available_cash_after_tax": available_cash_after_tax,
    "unit_tax_holdback": lambda p: unit_tax_holdback(_unit(p)),
    "PaymentUnit.expected_unpaid_tax": lambda p: _unit(p).expected_unpaid_tax(),
    "TaxCoordinator.expected_unpaid_tax": lambda p: _unit(p).coordinator.expected_unpaid_tax(),
    "TaxCoordinator.results": lambda p: [r.total for r in _unit(p).coordinator.results()],
    "USFilingUnit.projected_taxes": lambda p: _us_filing_unit(p).projected_taxes().total,
    "USFilingUnit.projected_tax_for_estimates": lambda p: _us_filing_unit(p).projected_tax_for_estimates(),
    "USFilingUnit.expected_unpaid_tax": lambda p: _us_filing_unit(p).expected_unpaid_tax(),
    "conversion_room": lambda p: conversion_room(p, 22),
}


def _run(data: dict, call=None):
    """Run ``data`` month by month, calling ``call(person)`` for every living person before each month."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), seed=3, check=False)
    while not model.is_finished:
        if call is not None:
            for person in model.household.people.values():
                if not person.is_deceased:
                    call(person)
        model.step()
    return model


def _outputs(model) -> dict:
    """Everything a run produces, as comparable values."""
    ledger = [
        (e.year, e.month, e.stage, e.kind, e.amount, e.from_account, e.to_account, e.source, e.sink, e.cause)
        for e in model.ledger.entries
    ]
    returns = sorted((repr(key), repr(value)) for key, value in model.tax_returns.items())
    events = [sorted((k, repr(v)) for k, v in vars(e).items()) for e in model.event_log.list]
    frame = model.result().model_frame
    return {"ledger": ledger, "returns": returns, "events": events, "frame": frame.to_dict("list")}


@functools.cache
def _baseline(name: str) -> dict:
    """The outputs of a run of household ``name`` that never asks."""
    return _outputs(_run(HOUSEHOLDS[name]()))


class ProjectionHelpersArePureReads(unittest.TestCase):
    def test_asking_before_every_month_changes_nothing(self):
        for household, make in HOUSEHOLDS.items():
            expected = _baseline(household)
            for helper, call in HELPERS.items():
                with self.subTest(household=household, helper=helper):
                    outputs = _outputs(_run(make(), call))
                    for part in expected:
                        self.assertEqual(outputs[part], expected[part], part)

    def test_a_pure_read_answers_what_the_refreshing_one_does(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(_retiree()), seed=3, check=False)
        person = model.household.people["sam"]
        for _ in range(18):
            model.step()
            pure = available_cash_after_tax(person)
            self.assertEqual(pure, available_cash_after_tax(person, refresh_ledger=True))
            self.assertEqual(pure, available_cash_after_tax(person))
            unit = _unit(person)
            self.assertEqual(unit.expected_unpaid_tax(), unit.expected_unpaid_tax(refresh_ledger=True))
            self.assertEqual(conversion_room(person, 22), conversion_room(person, 22, refresh_ledger=True))

    def test_the_refreshing_call_does_not_move_the_year_end_adjustments(self):
        # The engine's callers ask with refresh_ledger=True and leave a share recorded; the student loan phase-out
        # figures the return's taxable share itself, so the year's return is the one of a run that never asked.
        refreshed = _outputs(_run(_retiree(), lambda p: available_cash_after_tax(p, refresh_ledger=True)))
        self.assertEqual(refreshed["returns"], _baseline("retiree")["returns"])


if __name__ == "__main__":
    unittest.main()
