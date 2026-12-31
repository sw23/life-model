# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Ctrl-C ends a command also when it lands in code that raises an error of its own in the interrupt's place. Compiled
code does: pydantic makes a ``PydanticSerializationError`` (a ``ValueError``) of whatever a serializer function raises."""

import json
import signal
import tempfile
import unittest
import warnings
from unittest import mock

from life_model import interrupts
from life_model.montecarlo import MonteCarlo

from .test_cli import invoke
from .test_lost_interrupt import STUDY, Finalized, command

RUN = ("run", "--example", "single_renter")
MONTECARLO = ("montecarlo", *STUDY, "--n", "3", "--workers", "1")
COMPARE = ("compare", *STUDY, "--set", "people[sam].retirement_age=60")
VALIDATE = ("validate", "--example", "single_renter")
#: The months of one run of the example.
MONTHS = 732


class TestWrappedInterrupt(unittest.TestCase):
    def assert_interrupted(self, *argv: str, months: int = 0, **where):
        with self.subTest(command=argv, **where):
            self.assertEqual(command(*argv, **where), (130, "", f"error: interrupted\nmonths: {months}\n"))

    def test_in_a_serializer(self):
        """The first call is before the first month. The 118th of the study is while it builds its second trial."""
        for argv in (RUN, MONTECARLO, COMPARE, (*COMPARE, "--montecarlo", "2", "--workers", "1"), VALIDATE):
            self.assert_interrupted(*argv, place="call", target="serializer")
        self.assert_interrupted(*MONTECARLO, place="call", target="serializer", at=118, months=MONTHS)

    def test_in_a_serializer_while_the_result_is_written(self):
        """The error of the 66th call is dropped: pydantic tries the other members of a union after it."""
        for at in (54, 66):
            with tempfile.TemporaryDirectory() as out:
                self.assert_interrupted(*RUN, "--out", out, months=MONTHS, place="call", target="serializer", at=at)

    def test_in_a_validator(self):
        for argv in (RUN, MONTECARLO, COMPARE, VALIDATE):
            self.assert_interrupted(*argv, place="call", target="validator")
            self.assert_interrupted(*argv, place="wrapped", target="validator")

    def test_in_any_code_that_raises_its_own_error(self):
        self.assert_interrupted(*RUN, place="wrapped", at=30, months=30)
        self.assert_interrupted(*MONTECARLO, place="wrapped", at=1000, months=1000)
        self.assert_interrupted(*COMPARE, place="wrapped", at=1000, months=1000)
        self.assert_interrupted(*VALIDATE, place="wrapped", target="validate")

    def test_in_a_study_with_workers(self):
        """The study does not take it for a failure of its worker processes, and run the trials itself."""
        argv = ("montecarlo", *STUDY, "--n", "4", "--workers", "2")
        self.assert_interrupted(*argv, place="wrapped", target="wait")

    def test_json(self):
        for argv, target in (
            (RUN, "serializer"),
            (MONTECARLO, "serializer"),
            (COMPARE, "serializer"),
            (VALIDATE, "serializer"),
            (RUN, "validator"),
        ):
            place = "call" if target == "serializer" else "wrapped"
            with self.subTest(command=argv, target=target):
                code, out, err = command(*argv, "--json", place=place, target=target)
                self.assertEqual((code, err), (130, "months: 0\n"))
                error = {"kind": "interrupted", "message": "interrupted", "findings": []}
                self.assertEqual(json.loads(out), {"ok": False, "command": argv[0], "error": error})


def wrapped(*args, **kwargs):
    try:
        signal.raise_signal(signal.SIGINT)
    except KeyboardInterrupt:
        raise ValueError("wrapped") from None


def dropped(*args, **kwargs):
    Finalized()
    raise ValueError("another")


class TestTheRecord(unittest.TestCase):
    """Which errors are the interrupt's, in this process."""

    def setUp(self):
        self.addCleanup(signal.signal, signal.SIGINT, signal.getsignal(signal.SIGINT))
        signal.signal(signal.SIGINT, signal.default_int_handler)

    def test_an_error_after_an_interrupt_is_the_interrupt(self):
        with self.assertRaises(KeyboardInterrupt) as raised, interrupts.kept():
            wrapped()
        self.assertIsInstance(raised.exception.__cause__, ValueError)

    def test_an_error_without_an_interrupt_stays(self):
        for error in (ValueError("bad"), SystemExit(3)):
            with self.subTest(error=error), self.assertRaises(type(error)) as raised, interrupts.kept():
                raise error
            self.assertIs(raised.exception, error)

    def test_a_second_interrupt_raises_at_once(self):
        with self.assertRaises(KeyboardInterrupt), interrupts.kept():
            with self.assertRaises(ValueError):
                wrapped()
            signal.raise_signal(signal.SIGINT)
            self.fail("the second interrupt did not raise")

    def test_the_next_command_keeps_its_own_errors(self):
        """The record is of one command: an interrupted one leaves nothing to the next in the same process."""
        invalid = ("run", "--example", "no_such_example")
        for _ in range(2):
            self.assertEqual(invoke(*invalid)[0], 2)
            with mock.patch("life_model.api.run", side_effect=ValueError("bad")):
                code, _, err = invoke(*RUN)
            self.assertEqual((code, err), (1, "error: ValueError: bad\n"))
            for lost in (wrapped, dropped):
                with mock.patch("life_model.api.run", side_effect=lost):
                    self.assertEqual(invoke(*RUN), (130, "", "error: interrupted\n"))

    def test_a_study_does_not_start_over(self):
        study = MonteCarlo(int, n=2, workers=2)
        with (
            mock.patch.object(study, "_run_in_pool", side_effect=wrapped),
            mock.patch.object(study, "_run_here") as run_here,
            warnings.catch_warnings(record=True) as caught,
            self.assertRaises(KeyboardInterrupt),
            interrupts.kept(),
        ):
            warnings.simplefilter("always")
            study.run()
        run_here.assert_not_called()
        self.assertEqual(caught, [])


if __name__ == "__main__":
    unittest.main()
