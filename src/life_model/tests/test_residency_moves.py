# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A dated ``residency`` entry that changes the country runs the move's steps, and the spec's own
``economy.currencies`` and ``economy.fx`` blocks.

Ann lives in ZZ with a ZZ job, a 24,000 ZZD budget that follows inflation and a ZZD bank; she moves to Texas in July
2027. Written as a ``residency`` entry or as a ``move`` event, the run is the same: the same typed events in the same
order, the same ledger (the budget converted at July's 0.25 USD per ZZD, the ZZ job ended after July's pay).
"""

import unittest
import warnings

from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import schema as s
from ..spec.builder import build_model
from ..spec.extract import spec_from_model
from ..spec.io import loads
from ..spec.validate import validate_spec
from .stub_countries import register_stub_countries, stub_fx_config
from .test_country_move import MOVE_KINDS, _config

BASE = """
meta: {name: Mover, start_year: 2026, end_year: 2028}
people:
  - id: ann
    name: Ann
    age: 40
    birth: '1986-01'
    gender: female
    retirement_age: 65
    country: ZZ
    citizenship: [ZZ]
    spending: {amount_annual: 24000, growth_pct: economy}
    jobs:
      - {id: local, company: ZZ Local, salary_annual: 60000}
    accounts:
      - {kind: bank, id: ann_bank, company: ZZ Bank, balance: 50000, interest_pct: 0}
"""
ENTRY = BASE.replace("    citizenship: [ZZ]\n", "    citizenship: [ZZ]\n    residency: [['2027-07', TX]]\n")
MOVE = "  - {action: move, person: ann, at: {year: 2027, month: 7}, country: US, state: TX}\n"
EVENT = BASE + "events:\n" + MOVE


def _run(text: str, config=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(loads(text), seed=1, config=config or _config())
        model.checks = "strict"
        return model, model.run()


class TestResidencyEntryRunsTheMove(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self, fragments=True)

    def test_an_entry_and_a_move_event_run_the_same_steps(self):
        by_entry, entry_result = _run(ENTRY)
        by_event, event_result = _run(EVENT)

        def steps(model):
            return [(e.kind, e.year, e.month, e.message) for e in model.event_log.list if e.kind in MOVE_KINDS]

        self.assertEqual(steps(by_entry), steps(by_event))
        kinds = [kind for kind, *_ in steps(by_entry)]
        self.assertEqual(kinds[0], EventKind.MOVED_COUNTRY)
        self.assertIn(EventKind.SPENDING_CONVERTED, kinds)
        self.assertIn(EventKind.JOB_ENDED_BY_MOVE, kinds)
        self.assertEqual({(year, month) for _, year, month, _ in steps(by_entry)}, {(2027, 7)})
        self.assertTrue(entry_result.ledger.equals(event_result.ledger))
        ann = by_entry.household.people["ann"]
        self.assertEqual(ann.spending.currency, "USD")
        self.assertTrue(ann.jobs[0].retired)

    def test_the_steps_run_once_when_a_move_event_has_the_same_month(self):
        both = ENTRY + "events:\n" + MOVE
        model, _ = _run(both)
        moved = [e for e in model.event_log.list if e.kind == EventKind.MOVED_COUNTRY]
        self.assertEqual(len(moved), 1)

    def test_an_entry_within_a_country_or_at_the_start_moves_nothing(self):
        model = LifeModel(start_year=2026, end_year=2027, seed=1, config=_config())
        person = Person(
            Family(model),
            "Lee",
            40,
            65,
            Spending(model, base_annual=1000),
            state="CA",
            residency=[("2026-01", "TX"), ("2026-07", "NY")],
        )
        # The July entry is checked in its month (the country does not change, so nothing runs); January's is the start.
        self.assertEqual(person._entry_months, {2026 * 12 + 6})
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
        self.assertFalse([e for e in model.event_log.list if e.kind in MOVE_KINDS])

    def test_the_validator_checks_an_entry_like_a_move(self):
        found = validate_spec(loads(ENTRY), config=_config())
        self.assertEqual([f.code for f in found if f.level == "error"], [])
        (converted,) = [f for f in found if f.code == "spending_converted_on_move"]
        self.assertEqual((converted.level, converted.path), ("warning", "people[0].residency[0]"))
        self.assertIn("by the residency entry to US", converted.message)
        missing = validate_spec(loads(ENTRY), config=stub_fx_config({"USD/ZYD": (8.0, {})}))
        codes = {(f.code, f.path) for f in missing if f.level == "error"}
        self.assertIn(("missing_fx_pair", "people[0].residency[0]"), codes)


class TestSpecEconomyBlocks(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self, fragments=True)

    def test_the_blocks_build_into_the_config_and_round_trip(self):
        economy = (
            "economy:\n"
            "  currencies: {ZYD: {inflation_pct: 7}}\n"
            "  fx: {cost_pct: 0.5, pairs: {ZZD/ZYD: {mode: path, rate: 2, paths: {'2027-03': 2.5}}, USD/ZZD: {rate: 4}}}\n"
        )
        spec = loads(EVENT + economy)
        self.assertEqual([f.code for f in validate_spec(spec) if f.level == "error"], [])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(spec, seed=1)
        config = model.config.economy
        self.assertEqual(config.currencies["ZYD"].inflation, 7.0)
        self.assertEqual(config.fx.cost_pct, 0.5)
        self.assertEqual(config.fx.pairs["ZZD/ZYD"].paths, {"2027-03": 2.5})
        self.assertEqual(model.fx.rate("ZZD", "ZYD", 2027, 3), 2.5)
        self.assertEqual(spec_from_model(model).economy, spec.economy)

    def test_the_spec_blocks_satisfy_the_move_checks(self):
        economy = "economy:\n  fx: {pairs: {USD/ZZD: {rate: 4}}}\n"
        self.assertIn("missing_fx_pair", [f.code for f in validate_spec(loads(ENTRY))])
        found = validate_spec(loads(ENTRY + economy))
        self.assertEqual([f.code for f in found if f.level == "error"], [])

    def test_bad_keys_are_errors(self):
        cases = {
            "economy: {currencies: {QQQ: {}}}": ("unknown_currency", "economy.currencies.QQQ"),
            "economy: {currencies: {USD: {}}}": ("reporting_currency_block", "economy.currencies.USD"),
            "economy: {fx: {pairs: {USD/USD: {rate: 1}}}}": ("invalid_fx_pair", "economy.fx.pairs.USD/USD"),
            "economy: {fx: {pairs: {USD/QQQ: {rate: 1}}}}": ("unknown_currency", "economy.fx.pairs.USD/QQQ"),
            "economy: {fx: {pairs: {USD-ZZD: {rate: 1}}}}": ("invalid_fx_pair", "economy.fx.pairs.USD-ZZD"),
            "economy: {fx: {pairs: {USD/ZZD: {rate: 4}, ZZD/USD: {rate: 0.25}}}}": (
                "invalid_fx_pair",
                "economy.fx.pairs.USD/ZZD",
            ),
        }
        for text, (code, path) in cases.items():
            with self.subTest(text):
                found = validate_spec(loads(BASE + text + "\n"))
                self.assertIn((code, path), {(f.code, f.path) for f in found if f.level == "error"})

    def test_a_foreign_currency_accounts_home_market_needs_series(self):
        brokerage = "      - {kind: brokerage, id: zz_fund, balance: 1000, allocation_pct: {equity: 100}}\n"
        plain = BASE + brokerage
        no_allocation = BASE + "      - {kind: brokerage, id: zz_fund, balance: 1000}\n"
        for text, path in ((plain, "allocation_pct"), (no_allocation, "growth_pct")):
            with self.subTest(path):
                found = [f for f in validate_spec(loads(text)) if f.code == "missing_market_series"]
                self.assertEqual([f.path for f in found], [f"people[0].accounts[1].{path}"])
                self.assertIn("home market of the account's currency, ZZD", found[0].message)
                fixed = validate_spec(loads(text + "economy: {currencies: {ZZD: {}}}\n"))
                self.assertNotIn("missing_market_series", [f.code for f in fixed])

    def test_unset_blocks_stay_out_of_the_dump(self):
        dumped = s.Economy(inflation_pct=2.0).model_dump(mode="json")
        self.assertNotIn("currencies", dumped)
        self.assertNotIn("fx", dumped)
        pair = s.FxPair(rate=1.5).model_dump(mode="json")
        self.assertEqual(pair["rate"], 1.5)


if __name__ == "__main__":
    unittest.main()
