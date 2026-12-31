# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A spec that could not be run is a validation error: a run that ends before it starts, a reference to something an event
adds later, an item of an event that breaks the rules of an opening one, and a tax basis above its balance."""

import copy
import unittest
import warnings

from ..countries.ca.validate import check_spec
from ..spec import SpecValidationError, build_household, validate_spec
from ..spec.live import apply_event, schedule_event
from .spec_helpers import fixture_config, minimal, spec_of

BANK = {"kind": "bank", "id": "bank", "balance": 50000, "interest_pct": 0}
IRA = {"kind": "traditional_ira", "id": "ira", "balance": 0}
JOB = {"id": "new", "company": "Next", "salary_annual": 60000, "raise_pct": 3}
FEB_1 = {"year": 2026, "month": 2, "day": 1}
PLAN = {"kind": "401k", "id": "plan", "job": "new", "pretax_contrib_pct": 5}


def _event(action: str, at, **fields) -> dict:
    return {"action": action, "person": "alex", "at": at, **fields}


def _open(account: dict, at=2027, **fields) -> dict:
    return _event("add_account", at, account=account, **fields)


def _household(*events: dict, accounts: tuple = (), end: int = 2029, **person) -> dict:
    data = copy.deepcopy(minimal(**person))
    data["meta"]["end_year"] = end
    data["people"][0]["accounts"] = [BANK, *accounts]
    data["events"] = list(events)
    return data


def _errors(data: dict) -> list[tuple[str, str]]:
    return [(f.code, f.path) for f in validate_spec(data, config=fixture_config()) if f.level == "error"]


def _run(data: dict):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        built = build_household(spec_of(data), config=fixture_config())
        built.model.run()
    return built


class TestTheRun(unittest.TestCase):
    def test_an_end_before_the_start(self):
        data = _household(end=2025)
        (finding,) = [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
        self.assertEqual((finding.code, finding.path), ("end_before_start", "meta.end_year"))
        self.assertIn("2026", finding.fix or "")

    def test_a_canadian_household_that_buys_a_home(self):
        home = {"kind": "home", "id": "h", "purchase_price": 500000, "expenses": {}}
        data = _household(_event("buy_home", 2026, home=home), end=2025)
        data["people"][0]["residency"] = [{"country": "CA", "province": "ON"}]
        self.assertEqual(_errors(data), [("end_before_start", "meta.end_year")])
        list(check_spec(spec_of(data), fixture_config()))  # raises nothing

    def test_one_year_is_a_run(self):
        self.assertEqual(_errors(_household(end=2026)), [])

    def test_a_job_and_a_plan_that_end_before_they_start(self):
        job = {**JOB, "start_year": 2028, "end_year": 2027}
        plan = {"account": "ira", "amount_annual": 100, "start": "2028-03", "end": "2028-02"}
        for data, path in (
            (_household(jobs=[job]), "people[0].jobs[0].end_year"),
            (_household(_event("change_job", 2027, new_job=job)), "events[0].new_job.end_year"),
            (_household(accounts=(IRA,), contribution_plans=[plan]), "people[0].contribution_plans[0].end"),
        ):
            with self.subTest(path=path):
                self.assertEqual(_errors(data), [("end_before_start", path)])

    def test_the_year_it_starts_is_a_whole_one(self):
        job = {**JOB, "start_year": "2027-06", "end_year": 2027}
        plan = {"account": "ira", "amount_annual": 100, "start": 2027, "end": "2027-01"}
        data = _household(accounts=(IRA,), jobs=[job], contribution_plans=[plan])
        self.assertEqual(_errors(data), [])
        _run(data)


class TestWhatAnEventAddsLater(unittest.TestCase):
    def test_an_event_before_it_is_an_error(self):
        opens, starts = _open(IRA), _event("change_job", 2027, new_job=JOB)
        cases = {
            "contribute": (opens, _event("contribute", 2026, account="ira", amount=100), "account"),
            "stop": (opens, _event("stop_contribution", 2026, account="ira"), "account"),
            "change": (opens, _event("change_contribution", 2026, account="ira", amount_annual=100), "account"),
            "convert": (opens, _event("convert_to_roth", 2026, source="ira", amount=100), "source"),
            "reserve": (
                _open({**BANK, "id": "other"}),
                _event("reserve_cash", FEB_1, bank="other", amount=100, release_on="2028-01-01"),
                "bank",
            ),
            "job": (starts, _event("change_job", 2026, job="new", salary_annual=5), "job"),
            "its plan": (starts, _open(PLAN, 2026), "account.job"),
        }
        for name, (adds, uses, field) in cases.items():
            with self.subTest(name):
                self.assertEqual(_errors(_household(adds, uses)), [("event_order", f"events[1].{field}")])

    def test_an_event_that_never_acts_is_not_asked(self):
        """One after the run, or of somebody who has died by then."""
        change = _event("change_contribution", 2031, account="ira", amount_annual=100)
        after = _household(_open(IRA, 2032), change)
        dies = _event("die", "2027-06")
        for name, data in {
            "after the run": after,
            "died": _household(dies, _open(IRA, 2029), {**change, "at": "2027-06"}),
            "died at a fixed age": _household(
                _open(IRA, 2029), {**change, "at": 2028}, mortality="fixed_age", death_age=41
            ),
        }.items():
            with self.subTest(name):
                self.assertEqual(_errors(data), [])
                _run(data)
        alive = _household(dies, _open(IRA, 2029), {**change, "at": "2027-05"})
        self.assertEqual(_errors(alive), [("event_order", "events[2].account")])

    def test_a_die_event_replaces_the_fixed_age(self):
        """They live past the age, so the events before the death act."""
        early = _event("change_job", "2028-02", job="new", salary_annual=70000)
        for died, codes in (("2029-05", [("event_order", "events[2].job")]), ("2027-05", [])):
            data = _household(
                _event("die", died),
                _event("change_job", "2028-06", new_job=JOB),
                early,
                mortality="fixed_age",
                death_age=41,
            )
            with self.subTest(died=died):
                self.assertEqual(_errors(data), codes)

    def test_an_event_after_it_runs(self):
        events = [
            _open(IRA),
            _event("contribute", 2028, account="ira", amount=100),
            _event("change_contribution", 2028, account="ira", amount_annual=100),
            _event("stop_contribution", 2029, account="ira"),
            _event("change_job", 2027, new_job=JOB),
            _event("change_job", 2028, job="new", salary_annual=70000),
            _open(PLAN, 2028),
        ]
        data = _household(*events)
        self.assertEqual(_errors(data), [])
        self.assertGreater(_run(data).items["plan"].pretax_balance, 0)

    def test_what_the_person_has_from_the_start_cannot_name_it(self):
        opens, starts = _open(IRA), _event("change_job", 2027, new_job=JOB)
        plan = {"account": "ira", "amount_annual": 100, "start": "2028-01"}
        pension = {"kind": "pension", "company": "P", "vesting_years": 5, "job": "new"}
        conversion = {"source": "ira", "amount_annual": 100}
        cases = {
            "contribution_plans[0].account": _household(opens, contribution_plans=[plan]),
            "roth_conversion.source": _household(opens, roth_conversion=conversion),
            "accounts[1].job": _household(starts, accounts=(PLAN,)),
            "accounts[1].job ": _household(starts, accounts=(pension,)),
        }
        for path, data in cases.items():
            with self.subTest(path=path):
                (finding,) = [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
                self.assertEqual((finding.code, finding.path), ("event_order", f"people[0].{path.strip()}"))
                self.assertTrue(finding.fix)

    def test_an_unknown_job_of_a_pension(self):
        pension = {"kind": "pension", "company": "P", "vesting_years": 5, "job": "nowhere"}
        self.assertEqual(_errors(_household(accounts=(pension,))), [("unknown_reference", "people[0].accounts[1].job")])

    def test_events_applied_to_a_running_model_fire_in_the_order_they_are_applied(self):
        """Of two events of one month the spec's order is by content: a live one follows those applied before it."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(spec_of(_household()), config=fixture_config())
            built.model.step()
            apply_event(built.model, {"action": "change_job", "person": "alex", "new_job": JOB})
            apply_event(built.model, {"action": "add_account", "person": "alex", "account": PLAN})
            apply_event(built.model, {"action": "add_account", "person": "alex", "id": "z", "account": IRA})
            contribute = {"action": "contribute", "id": "a", "person": "alex", "account": "ira", "amount": 100}
            apply_event(built.model, contribute)
            built.model.step()
            self.assertGreater(built.items["ira"].balance, 0)
            schedule_event(built.model, _open({**IRA, "id": "late"}, 2028))
            with self.assertRaisesRegex(SpecValidationError, "fires before"):
                apply_event(built.model, _event("contribute", None, account="late", amount=1))
        self.assertIn("plan", built.items)


class TestTheItemsOfEvents(unittest.TestCase):
    """What an event adds follows the rules of an opening item."""

    def test_accounts(self):
        annuity = {"kind": "annuity", "annuity_type": "immediate", "in_payout": True, "payout_type": "life_only"}
        reserve = {"kind": "cash_reserve", "id": "r", "balance": 5, "release_on": "2026-06-01"}
        pension = {"kind": "pension", "company": "P", "vesting_years": 0, "lump_sum_option": True}
        cases = {
            "joint": ("joint_without_spouse", {"kind": "bank", "joint": True, "balance": 0}),
            "allocation_pct": ("allocation_sum", {"kind": "brokerage", "balance": 0, "allocation_pct": {"equity": 50}}),
            "payout_monthly": ("invalid", annuity),
            "release_on": ("invalid", reserve),
            "rollover_account": ("unknown_reference", {**pension, "rollover_account": "nowhere"}),
        }
        for field, (code, account) in cases.items():
            with self.subTest(field=field):
                self.assertEqual(_errors(_household(_open(account))), [(code, f"events[0].account.{field}")])

    def test_a_reserve_released_after_it_is_opened(self):
        reserve = {"kind": "cash_reserve", "id": "r", "balance": 5, "release_on": "2027-06-01"}
        data = _household(_open(reserve))
        self.assertEqual(_errors(data), [])
        _run(data)

    def test_the_country_and_currency_of_a_job_and_a_rental(self):
        rental = {"kind": "rental", "rent_monthly": 1000, "rent_growth_pct": 1}
        for field, event in (
            ("new_job", _event("change_job", 2027, new_job={**JOB, "country": "XX"})),
            ("rental", _event("start_rental", 2027, rental={**rental, "country": "XX"})),
        ):
            with self.subTest(field=field):
                self.assertEqual(_errors(_household(event)), [("unknown_country", f"events[0].{field}.country")])
        for event in (
            _event("change_job", 2027, new_job={**JOB, "country": "CA"}),
            _event("start_rental", 2027, rental={**rental, "country": "CA"}),
        ):
            with self.subTest(event=event["action"]):
                self.assertIn("missing_fx_pair", [code for code, _ in _errors(_household(event))])

    def test_a_joint_annuity_without_a_second_life(self):
        annuity = {"kind": "annuity", "id": "a", "annuity_type": "deferred", "balance": 5000, "payout_start_age": 42}
        joint = {**annuity, "payout_type": "joint_and_survivor"}
        for data, path in (
            (_household(accounts=(joint,)), "people[0].accounts[1]"),
            (_household(_open(joint)), "events[0].account"),
        ):
            with self.subTest(path=path):
                self.assertEqual(_errors(data), [("no_joint_annuitant", f"{path}.joint_annuitant")])
        married = _household(accounts=(joint,))
        spouse = {**copy.deepcopy(married["people"][0]), "id": "sam", "name": "Sam", "accounts": [{**BANK, "id": "b"}]}
        spouse["jobs"] = []
        married["people"].append(spouse)
        married["relationships"] = {"marriages": [{"spouses": ["alex", "sam"], "year": 2020}]}
        self.assertEqual(_errors(married), [])
        _run(married)

    def test_a_grant_with_unvested_shares_and_no_value(self):
        grant = {"grant_year": 2025, "vesting_schedule_pct": [50, 50]}
        vested = {"grant_year": 2020, "vesting_schedule_pct": [50, 50], "value": 100, "unvested_value": 100}
        for name, bad in (
            ("value", {**grant, "value": 0, "unvested_value": 100}),
            ("unvested_value", {**grant, "value": 100, "unvested_value": 0}),
            ("unvested_value", vested),
        ):
            data = _household(jobs=[{**JOB, "stock_plan": {"existing_grants": [bad]}}])
            with self.subTest(bad=bad):
                path = f"people[0].jobs[0].stock_plan.existing_grants[0].{name}"
                self.assertEqual(_errors(data), [("grant_without_value", path)])
        good = _household(
            jobs=[{**JOB, "stock_plan": {"existing_grants": [{**grant, "value": 100, "unvested_value": 90}]}}]
        )
        self.assertEqual(_errors(good), [])
        _run(good)

    def test_the_grants_of_a_job_that_starts_later(self):
        """What is left to vest is counted when the job enters the run; a year's vest is in January."""

        def household(at: str, grant_year: int) -> dict:
            grant = {"grant_year": grant_year, "vesting_schedule_pct": [25] * 4, "value": 100, "unvested_value": 90}
            return _household(_event("change_job", at, new_job={**JOB, "stock_plan": {"existing_grants": [grant]}}))

        path = "events[0].new_job.stock_plan.existing_grants[0].unvested_value"
        for at, last_vested in (("2028-01", 2023), ("2028-06", 2024)):
            with self.subTest(at=at):
                self.assertEqual(_errors(household(at, last_vested)), [("grant_without_value", path)])
                good = household(at, last_vested + 1)
                self.assertEqual(_errors(good), [])
                _run(good)
        self.assertEqual(_errors(household("2031-01", 2020)), [])  # after the run: the job never starts


#: An account of each kind with a tax basis, by its field (a space tells two fields of one name apart).
BASES = {
    "contribution_basis": {"kind": "roth_ira", "balance": 9000},
    "conversion_basis": {"kind": "roth_ira", "balance": 9000},
    "nondeductible_basis": {"kind": "traditional_ira", "balance": 9000},
    "basis": {"kind": "529", "balance": 9000},
    "basis ": {"kind": "hsa", "balance": 9000},
    "roth_basis": {"kind": "401k", "roth_balance": 9000},
    "after_tax_basis": {"kind": "401k", "after_tax_balance": 9000},
}


class TestABasisAboveTheBalance(unittest.TestCase):
    def test_each_is_an_error_that_says_what_to_enter(self):
        for name, account in BASES.items():
            field = name.strip()
            for data, path in (
                (_household(accounts=({**account, field: 10000},)), f"people[0].accounts[1].{field}"),
                (_household(_open({**account, field: 10000})), f"events[0].account.{field}"),
            ):
                with self.subTest(path=path, kind=account["kind"]):
                    (finding,) = [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
                    self.assertEqual((finding.code, finding.path), ("basis_over_balance", path))
                    self.assertIn("9,000", finding.fix or "")

    def test_what_it_says_to_enter_is_accepted(self):
        """To the cent, and never above the balance."""
        for balance, basis, enter in ((8612.73, 10000, "8,612.73"), (8612.739, 10000, "8,612.73"), (0.3, 0.31, "0.30")):
            account = {"kind": "roth_ira", "balance": balance, "contribution_basis": basis}
            with self.subTest(balance=balance):
                (finding,) = [f for f in validate_spec(_household(accounts=(account,))) if f.level == "error"]
                self.assertIn(f"${enter}", finding.fix or "")
                followed = {**account, "contribution_basis": float(enter.replace(",", ""))}
                self.assertEqual(_errors(_household(accounts=(followed,))), [])

    def test_beside_a_currency_that_does_not_exist(self):
        account = {"kind": "roth_ira", "balance": 9000, "contribution_basis": 10000, "currency": "XXX"}
        self.assertIn("unknown_currency", [code for code, _ in _errors(_household(accounts=(account,)))])

    def test_the_two_parts_of_a_roth_ira_share_its_balance(self):
        account = {"kind": "roth_ira", "balance": 9000, "contribution_basis": 6000, "conversion_basis": 4000}
        (finding,) = [f for f in validate_spec(_household(accounts=(account,))) if f.level == "error"]
        self.assertEqual(finding.path, "people[0].accounts[1].contribution_basis")
        self.assertIn("5,000", finding.fix or "")

    def test_a_registered_account(self):
        account = {"kind": "tfsa", "country": "CA", "balance": 9000, "basis": 10000}
        data = _household(accounts=(account,))
        self.assertIn(("basis_over_balance", "people[0].accounts[1].basis"), _errors(data))

    def test_the_whole_balance_is_right(self):
        for name, account in BASES.items():
            data = _household(accounts=({**account, name.strip(): 9000},), end=2026)
            with self.subTest(name=name, kind=account["kind"]):
                self.assertEqual(_errors(data), [])
                _run(data)


if __name__ == "__main__":
    unittest.main()
