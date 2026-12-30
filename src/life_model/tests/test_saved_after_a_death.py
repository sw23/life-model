# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved after a death (``spec_from_model``) loads, and goes on as the run it was saved from.

Alex dies in March 2027, with events still to come that name Alex. The household is saved at the end of 2028 and loaded:
its later years are the original run's. What Alex was to do does not happen, and is left out; what is to happen to a home,
a loan or a bank account happens for whoever has it now, and names them.
"""

import unittest
import warnings

from ..model import EventKind
from ..spec import build_model, spec_from_model
from ..spec.schema import HouseholdSpec

MAY = {"year": 2030, "month": 5}
COLUMNS = ["Income", "Taxes", "Spending", "Bank Balance", "Debt", "Home Value", "Net Worth"]
COSTS = {"property_tax_pct": 1, "insurance_pct": 0, "maintenance_annual": 0, "improvement_annual": 0, "hoa_monthly": 0}
CABIN = {"kind": "home", "id": "cabin", "name": "Cabin", "purchase_price": 90_000, "expenses": COSTS}


def _person(pid: str, age: int) -> dict:
    return {
        "id": pid,
        "name": pid.title(),
        "age": age,
        "birth": f"{2026 - age}-01",
        "retirement_age": 65,
        "residency": [{"state": "TX"}],
        "spending": {"amount_annual": 30_000, "growth_pct": 0},
        "jobs": [{"id": f"{pid}_job", "company": pid, "salary_annual": 70_000, "raise_pct": 0}],
        "accounts": [{"kind": "bank", "id": f"{pid}_bank", "balance": 200_000, "interest_pct": 0}],
    }


def _household(events=(), *, married=True) -> dict:
    alex, bo = _person("alex", 60), _person("bo", 58)
    alex["accounts"] += [
        {"kind": "traditional_ira", "id": "ira", "balance": 100_000, "growth_pct": 0},
        {"kind": "brokerage", "id": "fund", "balance": 50_000, "growth_pct": 0, "dividend_yield_pct": 0},
    ]
    mortgage = {"original_amount": 200_000, "rate_pct": 5, "term_years": 30, "origination": "2025-12"}
    alex["housing"] = [{**CABIN, "id": "home", "name": "Home", "purchase_price": 300_000, "mortgage": mortgage}]
    alex["debts"] = [
        {"kind": "car", "id": "car", "name": "Car", "original_amount": 20_000, "rate_pct": 5, "term_years": 6},
        {"kind": "heloc", "id": "line", "home": "home", "credit_limit": 50_000, "rate_pct": 6},
    ]
    return {
        "meta": {"name": "Synthetic", "start_year": 2026, "end_year": 2032},
        "people": [alex, bo],
        "relationships": {"marriages": [{"spouses": ["alex", "bo"]}] if married else []},
        "events": [
            {"person": "alex", "action": "die", "at": {"year": 2027, "month": 3}},
            *({"person": "alex", "at": MAY, **event} for event in events),
        ],
    }


class TestSavedAfterADeath(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore")
        self.addCleanup(warnings.resetwarnings)

    def run_from(self, data, until=None):
        model = build_model(HouseholdSpec.model_validate(data))
        while not model.is_finished and model.year != until:
            model.step_year()
        return model

    def years(self, model):
        frame = model.get_model_dataframe() if hasattr(model, "get_model_dataframe") else model.result().model_frame
        frame = frame.set_index("Year")
        return frame.loc[frame.index >= 2029, COLUMNS].round(2)

    def saved_and_loaded(self, data):
        """The household saved at the end of 2028, whose later years are those of the run it was saved from."""
        self.original = self.run_from(data)
        saved = spec_from_model(self.run_from(data, until=2029))
        loaded = self.run_from(saved.model_dump(mode="json", by_alias=True, exclude_none=True))
        difference = (self.years(self.original) - self.years(loaded)).abs().max().max()
        self.assertLess(difference, 0.05)
        return saved

    def without_events(self, *, married):
        return self.years(self.run_from(_household(married=married)))

    def test_what_the_deceased_were_to_do(self):
        job = {"company": "New", "salary_annual": 90_000}
        account = {"kind": "brokerage", "id": "new", "balance": 7_000, "growth_pct": 0}
        cases = {
            "retire": [{"action": "retire"}],
            "a new job": [{"action": "change_job", "new_job": job}],
            "leave a job": [{"action": "change_job", "job": "alex_job", "stop": True, "severance": 9_000}],
            "one expense": [{"action": "one_time_expense", "amount": 12_345}],
            "an expense a year": [{"action": "recurring_expense", "at": 2029, "amount_annual": 2_000, "until": 2031}],
            "a budget": [{"action": "change_spending", "amount_annual": 1}],
            "a home": [{"action": "buy_home", "home": CABIN}, {"action": "sell_home", "home": "cabin", "at": 2032}],
            "an account": [
                {"action": "add_account", "account": account},
                {"action": "contribute", "account": "new", "amount": 500, "person": "bo", "at": 2031},
            ],
            "a deposit": [{"action": "contribute", "account": "fund", "amount": 5_000}],
            "no more deposits": [{"action": "stop_contribution", "account": "ira"}],
            "yearly deposits": [{"action": "change_contribution", "account": "fund", "amount_annual": 4_000}],
            "a conversion": [{"action": "convert_to_roth", "amount": 20_000, "source": "ira"}],
            "a disability": [{"action": "disability"}],
        }
        for married in (True, False):
            nothing = self.without_events(married=married)
            for name, events in cases.items():
                with self.subTest(name, married=married):
                    saved = self.saved_and_loaded(_household(events, married=married))
                    self.assertEqual(saved.events, [])
                    self.assertTrue(self.years(self.original).equals(nothing))

    def test_what_happens_to_the_things_they_had(self):
        may_3, may_31 = {**MAY, "day": 3}, {**MAY, "day": 31}
        reserve = {"bank": "alex_bank", "amount": 9_000, "release_on": "2031-06-01", "interest_pct": 0}
        cases = [
            {"action": "sell_home", "home": "home"},
            {"action": "reserve_cash", "at": may_3, **reserve},
            {"action": "refinance", "debt": "home", "rate_pct": 3, "term_years": 20},
            {"action": "refinance", "debt": "car", "rate_pct": 3, "term_years": 5},
            {"action": "renew_mortgage", "home": "home", "rate_pct": 3, "amortization_months": 240},
            {"action": "pay_mortgage_at_maturity", "at": may_3, "home": "home", "interest_due": 100},
            {"action": "prepay_mortgage", "at": may_31, "home": "home", "cash_fraction": 0.5, "cash_floor": 10_000},
            {"action": "heloc_draw", "heloc": "line", "amount": 10_000},
        ]
        for married in (True, False):
            nothing = self.without_events(married=married)
            for event in cases:
                with self.subTest(event["action"], married=married):
                    saved = self.saved_and_loaded(_household([event], married=married))
                    self.assertEqual([(e.person, e.action) for e in saved.events], [("bo", event["action"])])
                    self.assertFalse(self.years(self.original).equals(nothing))

    def test_a_move_takes_the_surviving_spouse_along(self):
        for married, expected in ((True, [("bo", "move")]), (False, [])):
            with self.subTest(married=married):
                saved = self.saved_and_loaded(_household([{"action": "move", "state": "CA"}], married=married))
                self.assertEqual([(e.person, e.action) for e in saved.events], expected)

    def test_an_event_dated_from_one_left_out(self):
        for years in (0, 1):
            with self.subTest(years=years):
                gift = {"action": "one_time_expense", "id": "gift", "amount": 1}
                after = {"relative": {"after": "gift", "years": years}}
                follows = {"action": "one_time_expense", "person": "bo", "at": after, "amount": 777}
                saved = self.saved_and_loaded(_household([gift, follows]))
                [event] = saved.events
                self.assertEqual((event.person, event.at.year, event.at.month), ("bo", 2030 + years, 5))

    def test_an_event_on_a_home_sold_since(self):
        sale = {"action": "sell_home", "home": "home", "at": 2028}
        renewal = {"action": "renew_mortgage", "home": "home", "rate_pct": 3, "amortization_months": 240}
        self.assertEqual(self.saved_and_loaded(_household([renewal, sale])).events, [])

    def test_a_marriage_to_the_deceased(self):
        nothing = self.without_events(married=False)
        with self.subTest("an event"):
            for person, spouse in (("alex", "bo"), ("bo", "alex")):
                marry = {"action": "marry", "person": person, "spouse": spouse}
                self.assertEqual(self.saved_and_loaded(_household([marry], married=False)).events, [])
                self.assertTrue(self.years(self.original).equals(nothing))
                self.assertIsNone(self.original.household.people["bo"].spouse)
        with self.subTest("a dated marriage"):
            data = _household(married=False)
            data["relationships"] = {"marriages": [{"spouses": ["alex", "bo"], "year": 2030}]}
            self.assertEqual(self.saved_and_loaded(data).relationships.marriages, [])
            self.assertTrue(self.years(self.original).equals(nothing))

    def test_the_deceased_as_a_beneficiary(self):
        data = _household(married=False)
        terms = {"policy": "term", "death_benefit": 100_000, "premium_monthly": 10, "term_years": 30}
        data["people"][1]["insurance"] = [{"kind": "life", "beneficiary": "alex", **terms}]
        trust = {"kind": "trust", "trust_type": "revocable", "name": "T", "balance": 50_000, "growth_pct": 0}
        data["people"][1]["accounts"].append({**trust, "beneficiaries": ["alex"]})
        bo = self.saved_and_loaded(data).person("bo")
        self.assertIsNone(bo.insurance[0].beneficiary)
        self.assertEqual(bo.accounts[-1].beneficiaries, [])

    def test_the_deceased_as_the_second_life_of_an_annuity(self):
        # Saved before the payments start in 2031: they are for Bo's life only.
        terms = {"annuity_type": "deferred", "balance": 50_000, "interest_pct": 2, "payout_start_age": 63}
        for married, named in ((True, True), (True, False), (False, True)):
            with self.subTest(married=married, named=named):
                data = _household(married=married)
                joint = {"joint_annuitant": "alex"} if named else {}
                annuity = {"kind": "annuity", "payout_type": "joint_and_survivor", **terms, **joint}
                data["people"][1]["accounts"].append(annuity)
                [written] = [a for a in self.saved_and_loaded(data).person("bo").accounts if a.kind == "annuity"]
                self.assertEqual((written.payout_type, written.joint_annuitant), ("life_only", None))
                started = [e for e in self.original.event_log.list if e.kind == EventKind.ANNUITIZED]
                self.assertEqual([event.year for event in started], [2031])

    def test_nobody_has_died(self):
        # Events go on naming whom they name.
        data = _household([{"action": "sell_home", "home": "home"}, {"action": "one_time_expense", "amount": 5}])
        del data["events"][0]
        self.assertEqual({event.person for event in self.saved_and_loaded(data).events}, {"alex"})


if __name__ == "__main__":
    unittest.main()
