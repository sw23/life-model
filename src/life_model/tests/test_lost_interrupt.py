# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Ctrl-C ends a command also when it lands where Python drops exceptions: a finalizer or a garbage-collection
callback. Python reports a ``KeyboardInterrupt`` raised there as "Exception ignored in" and goes on."""

import gc
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from life_model import interrupts
from life_model.model import LifeModel

STUDY = ("--example", "single_renter", "--scenario", "stochastic", "--seed", "1")

#: A command whose process gets SIGINT at the ``AT``-th call of the function ``TARGET`` names: inside a finalizer or a
#: collection callback, in the call itself (``PLACE`` is "call"), or in the call and under a handler that raises its own
#: error in the interrupt's place, as compiled code does ("wrapped"). The process ends by saying how many months it
#: simulated.
CHILD = """
import atexit, gc, os, signal, sys, types
from life_model import api, cli, mcp, montecarlo
from life_model.model import LifeModel
from life_model.spec.schema import HouseholdSpec, SpecModel

place, target, at = os.environ["PLACE"], os.environ["TARGET"], int(os.environ["AT"])
signal.signal(signal.SIGINT, signal.default_int_handler)  # (a background job starts with it ignored)

class Finalized:
    def __del__(self):
        signal.raise_signal(signal.SIGINT)

def interrupt():
    if place == "finalizer":
        Finalized()
        return
    if place == "call":
        signal.raise_signal(signal.SIGINT)
    if place == "wrapped":
        try:
            signal.raise_signal(signal.SIGINT)
        except BaseException as error:
            raise ValueError(f"wrapped: {type(error).__name__}") from None
    pending = [True]
    def callback(phase, info):
        if pending:
            pending.clear()
            signal.raise_signal(signal.SIGINT)
    gc.callbacks.append(callback)
    gc.collect()

def counted(owner, name, calls):
    function = getattr(owner, name)
    def call(*args, **kwargs):
        calls.append(None)
        if name == target and len(calls) == at:
            interrupt()
        return function(*args, **kwargs)
    setattr(owner, name, call)

def counted_inside(function, name):
    # (Pydantic's compiled code holds the function itself, so its code is what can change.)
    owner = types.SimpleNamespace(**{name: types.FunctionType(function.__code__, function.__globals__)})
    counted(owner, name, [])
    function.__globals__["counted_" + name] = owner
    function.__code__ = eval(f"lambda *args: counted_{name}.{name}(*args)").__code__

months = []
counted(LifeModel, "step", months)
for owner, name in ((montecarlo, "wait"), (api, "summarize"), (api, "montecarlo_summary"), (api, "validate"),
                    (mcp, "create_server")):
    counted(owner, name, [])
counted_inside(SpecModel._omit_unset_fields, "serializer")
counted_inside(HouseholdSpec._current_format.__func__, "validator")
atexit.register(lambda: print("months:", len(months), file=sys.stderr))
sys.exit(cli.main())
"""


def command(*argv: str, place: str, target: str = "step", at: int = 1) -> tuple[int, str, str]:
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])}
    env |= {"PLACE": place, "TARGET": target, "AT": str(at)}
    done = subprocess.run(
        [sys.executable, "-c", CHILD, *argv],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )
    return done.returncode, done.stdout, done.stderr


class TestLostInterrupt(unittest.TestCase):
    def test_the_month_ends_the_command(self):
        """The command ends before the month after the one the interrupt came in, whatever runs the months (a run of the
        example has 732)."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        actuals = Path(directory.name) / "actuals.yaml"
        actuals.write_text("2026: {}\n", encoding="utf-8")
        run = ("run", "--example", "single_renter")
        study = ("montecarlo", *STUDY, "--n", "3", "--workers", "1")
        compare = ("compare", *STUDY, "--set", "people[sam].retirement_age=60")
        for argv, place, at in (
            (run, "finalizer", 30),
            (run, "collection", 30),
            (study, "finalizer", 1000),
            (study, "collection", 1000),
            (("explain", "--example", "single_renter", "--year", "2030"), "finalizer", 30),
            (("reconcile", "--example", "single_renter", "--year", "2026", "--actuals", str(actuals)), "finalizer", 3),
            (compare, "finalizer", 1000),
            ((*compare, "--montecarlo", "2", "--workers", "1"), "finalizer", 1500),
        ):
            with self.subTest(command=argv, place=place):
                self.assertEqual(command(*argv, place=place, at=at), (130, "", f"error: interrupted\nmonths: {at}\n"))

    def test_a_study_with_workers(self):
        for place in ("finalizer", "collection"):
            with self.subTest(place=place):
                argv = ("montecarlo", *STUDY, "--n", "60", "--workers", "2")
                self.assertEqual(
                    command(*argv, place=place, target="wait"), (130, "", "error: interrupted\nmonths: 0\n")
                )

    def test_after_the_last_month_nothing_is_written(self):
        for argv, target in (
            (("run", "--example", "single_renter"), "summarize"),
            (("montecarlo", *STUDY, "--n", "1", "--workers", "1"), "montecarlo_summary"),
        ):
            with self.subTest(command=argv[0]), tempfile.TemporaryDirectory() as directory:
                out = Path(directory) / "out"
                code, stdout, err = command(*argv, "--out", str(out), place="finalizer", target=target)
                self.assertEqual((code, stdout, err.splitlines()[0]), (130, "", "error: interrupted"))
                self.assertFalse(out.exists() and list(out.iterdir()))

    def test_a_command_without_months(self):
        code, out, err = command("validate", "--example", "single_renter", place="finalizer", target="validate")
        self.assertEqual((code, out, err), (130, "", "error: interrupted\nmonths: 0\n"))

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "needs the mcp extra")
    def test_a_server_that_is_starting(self):
        code, out, err = command("mcp", place="finalizer", target="create_server")
        self.assertEqual((code, out, err), (130, "", "error: interrupted\nmonths: 0\n"))

    def test_json(self):
        code, out, err = command("run", "--example", "single_renter", "--json", place="finalizer", at=5)
        self.assertEqual((code, err), (130, "months: 5\n"))
        self.assertEqual(json.loads(out)["error"]["kind"], "interrupted")


class Finalized:
    def __del__(self):
        signal.raise_signal(signal.SIGINT)


class TestKept(unittest.TestCase):
    def setUp(self):
        self.addCleanup(signal.signal, signal.SIGINT, signal.getsignal(signal.SIGINT))
        signal.signal(signal.SIGINT, signal.default_int_handler)

    def assert_restored(self):
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)
        interrupts.check()

    def test_a_lost_interrupt_is_raised_at_the_next_check(self):
        with self.assertRaises(KeyboardInterrupt), interrupts.kept():
            interrupts.check()
            Finalized()
            with self.assertRaises(KeyboardInterrupt):
                interrupts.check()
            interrupts.check()
        self.assert_restored()

    def test_a_lost_interrupt_is_raised_at_the_end_of_the_block(self):
        reached = False
        with self.assertRaises(KeyboardInterrupt), interrupts.kept():
            Finalized()
            reached = True
        self.assertTrue(reached)
        self.assert_restored()

    def test_every_interrupt_raises(self):
        """A second Ctrl-C, while the first is being handled, raises too."""
        with self.assertRaises(KeyboardInterrupt), interrupts.kept():
            try:
                signal.raise_signal(signal.SIGINT)
            except KeyboardInterrupt:
                signal.raise_signal(signal.SIGINT)
                self.fail("the second interrupt did not raise")
        self.assert_restored()

    def test_an_error_restores_the_handler(self):
        hook = sys.unraisablehook
        with self.assertRaises(ZeroDivisionError), interrupts.kept():
            raise ZeroDivisionError
        self.assert_restored()
        self.assertIs(sys.unraisablehook, hook)

    def test_only_the_lost_interrupt_goes_unreported(self):
        class Broken:
            def __del__(self):
                raise ZeroDivisionError

        self.addCleanup(setattr, sys, "unraisablehook", sys.unraisablehook)
        reported = []
        sys.unraisablehook = lambda unraisable: reported.append(unraisable.exc_type)
        with self.assertRaises(KeyboardInterrupt), interrupts.kept():
            Broken()
            Finalized()
            Broken()
        self.assertEqual(reported, [ZeroDivisionError, ZeroDivisionError])

    def test_another_handler_stays(self):
        """An ignored interrupt (a background job) stays ignored, and a program's own handler is its own."""
        for handler in (signal.SIG_IGN, signal.SIG_DFL, lambda number, frame: None):
            with self.subTest(handler=handler):
                signal.signal(signal.SIGINT, handler)
                with interrupts.kept():
                    self.assertIs(signal.getsignal(signal.SIGINT), handler)
                self.assertIs(signal.getsignal(signal.SIGINT), handler)

    def test_another_thread(self):
        """Another thread installs nothing, and a model it runs is not the one an interrupt ends."""
        seen = []

        def run():
            with interrupts.kept():
                seen.append(signal.getsignal(signal.SIGINT))
            interrupts.check()
            model = LifeModel(start_year=2026, end_year=2026)
            model.run()
            seen.append(model.is_finished)

        def in_a_thread():
            seen.clear()
            thread = threading.Thread(target=run)
            thread.start()
            thread.join()

        in_a_thread()
        self.assertEqual(seen, [signal.default_int_handler, True])
        with self.assertRaises(KeyboardInterrupt), interrupts.kept():
            Finalized()
            kept = signal.getsignal(signal.SIGINT)
            in_a_thread()
            self.assertEqual(seen, [kept, True])
        self.assert_restored()

    def tearDown(self):
        gc.collect()


if __name__ == "__main__":
    unittest.main()
