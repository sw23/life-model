# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An event dated after the run is reported once: by the validator where it has looked, else by the engine."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
import warnings
from pathlib import Path

from .. import api, cli
from .. import mcp as server
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..spec import build_model, dumps
from ..spec.builder import populate_model
from ..spec.live import schedule_event
from .spec_helpers import minimal, spec_of

LATE = {"id": "late", "person": "alex", "action": "one_time_expense", "at": {"year": 2040}, "amount": 5}
VALIDATOR = "events[0].at: 'one_time_expense' resolves to 2040, after end_year 2030; it never fires."


def household(**meta) -> dict:
    spec = copy.deepcopy(minimal())
    spec["meta"].update(meta)
    spec["events"] = [LATE]
    return spec


def about_it(messages) -> list[str]:
    return [str(m) for m in messages if "2040" in str(m) or "2035" in str(m)]


@contextlib.contextmanager
def caught():
    messages: list[str] = []
    with warnings.catch_warnings(record=True) as found:
        warnings.simplefilter("always")
        yield messages
    messages += about_it(w.message for w in found)


class TestSaidOnce(unittest.TestCase):
    def test_run(self):
        with api.collected_warnings() as messages:
            api.run(household())
        self.assertEqual(about_it(messages), [VALIDATOR])

    def test_compare(self):
        with api.collected_warnings() as messages:
            api.compare(household(), sets=["events[late].amount=6"])
        self.assertEqual(about_it(messages), [VALIDATOR])

    def test_the_command_line(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(out):
            path = Path(directory) / "h.yaml"
            path.write_text(dumps(spec_of(household())), encoding="utf-8")
            code = cli.main(["run", str(path), "--json"])
        self.assertEqual((code, about_it(json.loads(out.getvalue())["warnings"])), (0, [VALIDATOR]))

    def test_the_server(self):
        self.assertEqual(about_it(server.run_household(spec=household())["warnings"]), [VALIDATOR])

    def test_an_accepted_warning_is_not_said_at_all(self):
        with api.collected_warnings() as messages:
            api.run(household(accepted_warnings=["event_after_end"]))
        self.assertEqual(about_it(messages), [])

    def test_an_event_applied_to_a_running_model(self):
        model = build_model(spec_of(minimal()))
        with caught() as messages:
            schedule_event(model, LATE)
        self.assertEqual(messages, [VALIDATOR])


class TestTheEngineStillSaysIt(unittest.TestCase):
    def assert_said_by_the_engine(self, messages, what="one-time expense"):
        (message,) = messages
        self.assertIn("it will not fire", message)
        self.assertIn(what, message)

    def test_without_the_validator(self):
        with api.collected_warnings() as messages:
            api.run(household(), checks="off")
        self.assert_said_by_the_engine(about_it(messages))

    def test_a_wedding_the_validator_does_not_date(self):
        spec = minimal()
        spec["people"].append({**spec["people"][0], "id": "sam", "name": "Sam", "jobs": []})
        spec["relationships"] = {"marriages": [{"spouses": ["alex", "sam"], "year": 2035}]}
        with api.collected_warnings() as messages:
            api.run(spec)
        self.assert_said_by_the_engine(about_it(messages), "marry")

    def test_a_model_that_ends_before_the_spec_does(self):
        model = LifeModel(start_year=2026, end_year=2028)
        with caught() as messages:
            populate_model(model, spec_of(household(end_year=2045)))
        self.assert_said_by_the_engine(messages)

    def test_a_model_built_in_python(self):
        model = LifeModel(start_year=2026, end_year=2028)
        with caught() as messages:
            LifeEvents(model, [LifeEvent(2040, "a one-time expense", print)])
        self.assert_said_by_the_engine(messages)


if __name__ == "__main__":
    unittest.main()
