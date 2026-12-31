# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A country's own events that name accounts (``SpecFragment.event_accounts``) follow the event of their day that opens the
account, and are refused when dated before it."""

import itertools
import unittest
import warnings
from typing import Literal

from ..spec import build_household, fragments, validate_spec
from ..spec import schema as s
from ..spec.schema import HouseholdSpec
from .stub_countries import stub_fx_config
from .test_spec_country_hooks import UnbuiltEvent, build, register_fragments, spec_with

RRSP = {"kind": "rrsp", "country": "CA", "id": "new", "balance": 1000, "growth_pct": 0}
FHSA = {"kind": "fhsa", "country": "CA", "id": "new", "balance": 0, "growth_pct": 0}
HELD = {"kind": "rrsp", "country": "CA", "id": "held", "balance": 60000, "growth_pct": 0}


def _household(*events: dict) -> dict:
    return {
        "meta": {"name": "t", "start_year": 2026, "end_year": 2029, "default_country": "CA"},
        "people": [
            {
                "id": "alex",
                "name": "Alex",
                "age": 45,
                "birth": "1980-06",
                "retirement_age": 65,
                "residency": [{"country": "CA", "province": "ON"}],
                "spending": {"amount_annual": 30000, "growth_pct": 2},
                "jobs": [{"id": "job", "company": "Example Co", "salary_annual": 90000, "raise_pct": 2}],
                "accounts": [{"kind": "bank", "id": "bank", "balance": 90000, "interest_pct": 0}, HELD],
            }
        ],
        "events": list(events),
    }


def _event(action: str, month: int = 3, **fields) -> dict:
    return {"action": action, "person": "alex", "at": {"year": 2028, "month": month}, **fields}


def _errors(data, config=None) -> list[tuple[str, str]]:
    return [(f.code, f.path) for f in validate_spec(data, config=config) if f.level == "error"]


def _ids(opens: dict, uses: dict):
    """The two events without ids and with ids that sort either way, in both list orders."""
    for ids in ((None, None), ("a", "z"), ("z", "a")):
        pair = [{**event, **({"id": i} if i else {})} for event, i in zip((opens, uses), ids, strict=True)]
        yield from itertools.permutations(pair)


class TestTheCanadianEvents(unittest.TestCase):
    """Each event, with the account it names opened on its day and the month after."""

    def _run(self, events) -> object:
        data = _household(*events)
        self.assertEqual(_errors(data), [])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(HouseholdSpec.model_validate(data), seed=1)
            built.model.checks = "strict"
            built.model.run()
        messages = [event.message for event in built.model.event_log.list]
        self.assertEqual([text for text in messages if "skipped" in text or "never" in text], [])
        return built

    def test_the_account_is_opened_first(self):
        cases = {
            "convert_rrsp_to_rrif": (RRSP, {"account": "new"}),
            "hbp_withdrawal": (RRSP, {"account": "new", "amount": 500, "home": "home"}),
            "fhsa_transfer": (FHSA, {"account": "held", "to": "new", "amount": 2000}),
        }
        home = {"kind": "home", "id": "home", "purchase_price": 300000, "expenses": {}}
        for action, (account, fields) in cases.items():
            for pair in _ids(_event("add_account", account=account), _event(action, **fields)):
                buys = [_event("buy_home", 4, home=home, down_payment=60000)] if "home" in fields else []
                for purchase in buys:
                    purchase["home"] = {
                        **home,
                        "mortgage": {"original_amount": 240000, "rate_pct": 5, "term_years": 25},
                    }
                with self.subTest(action, ids=[event.get("id") for event in pair]):
                    new = self._run([*pair, *buys]).items["new"]
                    if action == "convert_rrsp_to_rrif":
                        self.assertEqual(new.kind.code, "rrif")
                    elif action == "fhsa_transfer":
                        self.assertAlmostEqual(new.balance, 2000)
                    else:
                        self.assertAlmostEqual(new.balance, 500, places=2)

    def test_one_dated_before_it_is_refused(self):
        for action, account, fields, path in (
            ("convert_rrsp_to_rrif", RRSP, {"account": "new"}, "account"),
            ("fhsa_transfer", FHSA, {"account": "held", "to": "new", "amount": 2000}, "to"),
            ("fhsa_withdrawal", FHSA, {"account": "new"}, "account"),
        ):
            for pair in _ids(_event("add_account", account=account), _event(action, 2, **fields)):
                with self.subTest(action):
                    index = next(i for i, event in enumerate(pair) if event["action"] == action)
                    self.assertEqual(_errors(_household(*pair)), [("event_order", f"events[{index}].{path}")])


class DepositEvent(s.EventBase):
    """A Zedland deposit into the account ``into``."""

    action: Literal["zz_deposit"]
    into: str = s.spec_field(description="The account.")


#: The ids of the accounts deposited into.
DEPOSITS: list = []


def build_deposit(context) -> list:
    return [context.life_event("deposit", lambda: DEPOSITS.append(context.item(context.event.into).company))]


class TestAStubCountrysEvent(unittest.TestCase):
    """ZZ's ``zz_deposit`` names its account in the field ``into``."""

    def _register(self, **slots) -> None:
        register_fragments(
            self, zz={"events": (DepositEvent, UnbuiltEvent), "event_builders": {"zz_deposit": build_deposit}, **slots}
        )

    def _events(self) -> list:
        account = {
            "kind": "bank",
            "id": "second",
            "company": "Second",
            "balance": 5,
            "interest_pct": 0,
            "currency": "ZZD",
        }
        return [
            {"action": "zz_deposit", "id": "a", "person": "rae", "at": "2027-03", "into": "second"},
            {"action": "add_account", "id": "z", "person": "rae", "at": "2027-03", "account": account},
        ]

    def test_it_follows_the_opening_of_its_account(self):
        self._register(event_accounts={"zz_deposit": ("into",)})
        DEPOSITS.clear()
        spec = spec_with(events=self._events())
        self.assertEqual(_errors(spec, stub_fx_config()), [])
        build(spec).run()
        self.assertEqual(DEPOSITS, ["Second"])
        early = self._events()
        early[0]["at"] = "2027-02"
        self.assertEqual(_errors(spec_with(events=early), stub_fx_config()), [("event_order", "events[0].into")])

    def test_without_the_slot_the_ids_decide(self):
        self._register()
        with self.assertRaises(KeyError):
            build(spec_with(events=self._events())).run()

    def test_the_slot_names_its_own_events_and_their_fields(self):
        for named, message in (
            ({"zz_other": ("into",)}, "not one of its events"),
            ({"zz_deposit": ("to",)}, "no field 'to'"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                fragments.SpecFragment(country="ZZ", events=(DepositEvent,), event_accounts=named)


if __name__ == "__main__":
    unittest.main()
