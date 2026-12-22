# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A dated ``change_contribution`` event with ``source: payroll`` starts, changes or stops a payroll HSA deferral.

The payroll plan the event starts is the one a ``contribution_plans`` entry with ``source: payroll`` and a ``start``
month gives: a pre-tax deferral out of the month's wages (and FICA wages), not a transfer from the bank. Without
``source`` the event keeps making a bank plan for an HSA, as it always has.
"""

import copy
import unittest
import unittest.mock
import warnings

from ..spec import HouseholdSpec, SpecValidationError, build_model, validate_spec
from ..spec.live import apply_event


def _earner(**hsa) -> dict:
    person = {
        "id": "alex",
        "name": "Alex",
        "age": 40,
        "birth": "1986-01",
        "retirement_age": 65,
        "spending": {"amount_annual": 30000, "growth_pct": 2},
        "jobs": [{"id": "job", "company": "Co", "salary_annual": 90000, "raise_pct": 2}],
        "accounts": [{"kind": "bank", "balance": 20000}, {"kind": "hsa", "id": "hsa", "balance": 1000, **hsa}],
    }
    return {"meta": {"name": "hsa", "start_year": 2026, "end_year": 2028}, "people": [person], "events": []}


def _run(data: dict, live: "tuple[tuple[int, int], dict] | None" = None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), seed=2, check=True)
    while not model.is_finished:
        if live is not None and (model.year, model.month) == live[0]:
            apply_event(model, copy.deepcopy(live[1]))
        model.step()
    return model


def _ledger(model) -> list:
    return [
        (e.year, e.month, e.stage, e.kind, e.amount, e.from_account, e.to_account, e.source, e.sink, e.cause)
        for e in model.ledger.entries
    ]


def _returns(model) -> list:
    return sorted((repr(key), repr(value)) for key, value in model.tax_returns.items())


def _hsa_flows(model, year: int) -> dict:
    """The year's contributions into the HSA, by cause (``HSA payroll deferral`` or ``contribution plan``)."""
    flows: dict = {}
    for e in model.ledger.entries:
        to_hsa = e.to_account is not None and e.to_account.startswith("HealthSavingsAccount")
        if e.year == year and to_hsa and e.kind == "contribution":
            flows[e.cause] = flows.get(e.cause, 0.0) + e.amount
    return flows


DEFERRAL = "HSA payroll deferral"


START = {"person": "alex", "action": "change_contribution", "account": "hsa", "max_out": True, "source": "payroll"}


class PayrollHsaEvent(unittest.TestCase):
    def test_event_equals_a_payroll_plan_with_a_start_month(self):
        # The same deferrals and returns; the first month's deferral is booked by the month's payroll true-up (the
        # step stage), after the events stage set it, where a plan's start month books it with the paycheck.
        for month in (1, 7):
            planned = _earner()
            planned["people"][0]["contribution_plans"] = [
                {"account": "hsa", "max_out": True, "source": "payroll", "start": f"2027-{month:02d}"}
            ]
            dated = _earner()
            dated["events"].append({**START, "at": {"year": 2027, "month": month}})
            with self.subTest(month=month):
                expected, actual = _run(planned), _run(dated)
                unstaged = [entry[:2] + entry[3:] for entry in _ledger(expected)]
                self.assertEqual([entry[:2] + entry[3:] for entry in _ledger(actual)], unstaged)
                self.assertEqual(_returns(actual), _returns(expected))
                first = [e for e in _ledger(actual) if e[:2] == (2027, month) and e[9] == DEFERRAL]
                self.assertEqual([e[2] for e in first], ["step"])

    def test_the_deferral_comes_out_of_pay_not_the_bank(self):
        payroll = _earner()
        payroll["events"].append({**START, "at": {"year": 2027, "month": 7}})
        bank = _earner()
        bank["events"].append({**{k: v for k, v in START.items() if k != "source"}, "at": {"year": 2027, "month": 7}})
        payroll_model, bank_model = _run(payroll), _run(bank)
        self.assertEqual(_hsa_flows(payroll_model, 2026), {})
        payroll_flows, bank_flows = _hsa_flows(payroll_model, 2027), _hsa_flows(bank_model, 2027)
        self.assertEqual(set(payroll_flows), {DEFERRAL})
        self.assertEqual(set(bank_flows), {"contribution plan"})
        self.assertAlmostEqual(payroll_flows[DEFERRAL], bank_flows["contribution plan"], places=6)
        # The payroll deferral leaves wages and FICA wages; the bank contribution is an adjustment on the return.
        payroll_return = payroll_model.tax_returns[(2027, payroll_model.household.people["alex"].unique_id)]
        bank_return = bank_model.tax_returns[(2027, bank_model.household.people["alex"].unique_id)]
        self.assertLess(payroll_return.wages, bank_return.wages)

    def test_change_then_stop(self):
        data = _earner()
        data["events"] += [
            {**START, "at": {"year": 2026, "month": 3}},
            {
                "person": "alex",
                "action": "change_contribution",
                "account": "hsa",
                "amount_annual": 1200,
                "source": "payroll",
                "at": {"year": 2027, "month": 1},
            },
            {"person": "alex", "action": "stop_contribution", "account": "hsa", "at": {"year": 2028, "month": 1}},
        ]
        model = _run(data)
        self.assertGreater(_hsa_flows(model, 2026)[DEFERRAL], 1200.0)
        self.assertEqual(_hsa_flows(model, 2027), {DEFERRAL: unittest.mock.ANY})
        self.assertAlmostEqual(_hsa_flows(model, 2027)[DEFERRAL], 1200.0, places=6)
        # January's paycheck books the deferral in force before the month's events; the payroll true-up reverses it.
        self.assertAlmostEqual(_hsa_flows(model, 2028).get(DEFERRAL, 0.0), 0.0, places=9)
        plans = model.household.people["alex"].contribution_plans
        self.assertEqual([p for p in plans if p.account is model.household.items["hsa"]], [])

    def test_live_equals_dated(self):
        for month in (1, 7):
            dated = _earner()
            dated["events"].append({**START, "at": {"year": 2027, "month": month}})
            with self.subTest(month=month):
                expected = _run(dated)
                actual = _run(_earner(), ((2027, month), START))
                self.assertEqual(_ledger(actual), _ledger(expected))
                self.assertEqual(_returns(actual), _returns(expected))

    def test_validation(self):
        def errors(event: dict, **person) -> list:
            data = _earner()
            data["people"][0].update(person)
            data["events"].append({**event, "at": {"year": 2027}})
            return [f for f in validate_spec(data) if f.level == "error" and f.path.startswith("events[0]")]

        self.assertEqual(errors(START), [])
        self.assertTrue(errors(START, jobs=[]))  # no W-2 job to deduct it from
        bank_event = {
            "person": "alex",
            "action": "change_contribution",
            "account": "alex_brokerage",
            "amount_annual": 100,
            "source": "payroll",
        }
        brokerage = {"kind": "brokerage", "id": "alex_brokerage", "balance": 0}
        self.assertTrue(errors(bank_event, accounts=[*_earner()["people"][0]["accounts"], brokerage]))
        with self.assertRaises(SpecValidationError):
            data = _earner()
            data["people"][0]["jobs"] = []
            data["events"].append({**START, "at": {"year": 2027}})
            _run(data)


if __name__ == "__main__":
    unittest.main()
