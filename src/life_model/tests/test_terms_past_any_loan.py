# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A term no loan, contract or record has is an error at its field, and the longest one accepted works at any rate: validation
returns findings, whatever the numbers."""

import copy
import math
import typing
import unittest
import warnings

from pydantic import BaseModel

from ..debt.terms import amortizing_payment, scheduled_balance
from ..spec import build_household, validate_spec
from ..spec import schema as s
from .spec_helpers import fixture_config, minimal, spec_of

HOME = {"kind": "home", "id": "home", "purchase_price": 400000, "expenses": {}}
LOAN = {"original_amount": 300000, "rate_pct": 6, "term_years": 30}
CAR = {"kind": "car", "original_amount": 20000, "rate_pct": 6, "term_years": 5}
STUDENT = {"kind": "student", "original_amount": 20000, "rate_pct": 6, "term_years": 10}


def _household(debt: dict | None = None, mortgage: dict | None = None, event: dict | None = None) -> dict:
    data = copy.deepcopy(minimal())
    if debt is not None:
        data["people"][0]["debts"] = [debt]
    if mortgage is not None:
        data["people"][0]["housing"] = [{**HOME, "mortgage": mortgage}]
    if event is not None:
        data["events"] = [{"person": "alex", "at": 2027, **event}]
    return data


def _errors(data: dict) -> list[tuple[str, str]]:
    return [(f.code, f.path) for f in validate_spec(data, config=fixture_config()) if f.level == "error"]


class TestTermsPastAnyLoan(unittest.TestCase):
    def test_an_absurd_term_is_an_error_at_its_field(self):
        months = {"term_years": None, "original_amount": 9000}
        refinance = {"action": "refinance", "debt": "home", "rate_pct": 5}
        for name, data, path in (
            ("a mortgage", _household(mortgage={**LOAN, "term_years": 100000}), "housing[0].mortgage.term_years"),
            ("a car loan", _household({**CAR, "term_years": 101}), "debts[0].term_years"),
            ("in months", _household({**CAR, **months, "term_months": 10**7}), "debts[0].term_months"),
            ("months left", _household({**STUDENT, "remaining_months": 10**12}), "debts[0].remaining_months"),
            ("payments made", _household({**STUDENT, "payments_made": 1201}), "debts[0].payments_made"),
        ):
            with self.subTest(name):
                self.assertEqual(_errors(data), [("schema.less_than_equal", f"people[0].{path}")])
        data = _household(mortgage=LOAN, event={**refinance, "term_years": 100000})
        self.assertEqual(_errors(data), [("schema.less_than_equal", "events[0].term_years")])

    def test_the_longest_term_at_any_rate(self):
        for rate in (0, 6, 900, 1000):
            for debt in ({**CAR, "term_years": 100}, {**STUDENT, "term_years": 100, "balance": 20000}):
                with self.subTest(rate=rate, kind=debt["kind"]), warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    data = _household({**debt, "rate_pct": rate})
                    self.assertEqual(_errors(data), [])
                    build_household(spec_of(data), config=fixture_config())
            mortgage = {**LOAN, "term_years": 100, "rate_pct": rate, "origination": "1950-01"}
            for one in (mortgage, {k: v for k, v in mortgage.items() if k != "origination"}):
                with self.subTest(rate=rate, mortgage=one):
                    self.assertEqual(_errors(_household(mortgage=one)), [])

    def test_the_payment_and_the_balance_of_a_debt_that_grows_without_end(self):
        """At 100% a month the payment is the month's interest, and the balance stays what it was."""
        self.assertEqual(amortizing_payment(1000, 1200, 1200), 1000)
        self.assertEqual(scheduled_balance(1000, 1200, 1000, 1200), 1000)
        self.assertEqual(scheduled_balance(1000, 1200, 1001, 1200), 0)
        self.assertEqual(scheduled_balance(1000, 1200, 999, 1200), math.inf)

    def test_a_floor_that_is_no_mapping(self):
        for floors in (5, "roth", [1], {"roth": "x"}):
            with self.subTest(floors=floors):
                found = _errors({**_household(), "withdrawal_floors": floors})
                self.assertEqual([path for _, path in found], ["withdrawal_floors"])


class TestEveryTermHasALimit(unittest.TestCase):
    def test_the_fields_in_years_and_months(self):
        """Each number in years, months or a calendar year has an upper bound, in the schema."""
        found, seen = [], set()

        def bounded(parts) -> bool:
            return any(getattr(p, "le", None) is not None or bounded(getattr(p, "metadata", ())) for p in parts)

        def limits(annotation) -> bool:
            args = [part for part in typing.get_args(annotation) if not isinstance(part, (str, int))]
            return bounded(args) or any(limits(part) for part in args)

        def walk(annotation) -> None:
            if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                if annotation in seen:
                    return
                seen.add(annotation)
                for name, info in annotation.model_fields.items():
                    extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
                    timed = extra.get(s.UNIT_KEY) in ("year", "years", "month", "months", "age")
                    number = any(kind in str(info.annotation) for kind in ("int", "float"))
                    if timed and number and not bounded(info.metadata) and not limits(info.annotation):
                        found.append(f"{annotation.__name__}.{name}")
                    walk(info.annotation)
            for part in typing.get_args(annotation):
                walk(part)

        walk(s.HouseholdSpec)
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
