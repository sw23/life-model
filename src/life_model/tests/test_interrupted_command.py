# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Ctrl-C ends a command with one line (or one JSON object), exit code 130, and none of its worker processes."""

import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from .test_cli import invoke, invoke_json
from .test_montecarlo_outputs import descendants, pool_workers, still_running, wait_for

STUDY = ("--example", "single_renter", "--scenario", "stochastic", "--seed", "1")
#: How a study starts its worker processes, when not the default way.
START_METHOD = os.environ.get("LIFE_MODEL_TEST_START_METHOD")
#: The command line in a child process. "ready" on stderr is the sign that it can be interrupted: the package is imported,
#: and a study in the process itself (no worker processes) has run its first trial.
SERVE = """
import multiprocessing, sys
from life_model import cli, montecarlo

start_method, workers = sys.argv.pop(1), int(sys.argv.pop(1))
if start_method:
    multiprocessing.set_start_method(start_method)

def ready():
    print("ready", file=sys.stderr, flush=True)

def first_trial(args, run=montecarlo._run_trial):
    trial = run(args)
    montecarlo._run_trial = run
    ready()
    return trial

if workers:
    ready()
else:
    montecarlo._run_trial = first_trial
sys.exit(cli.main())
"""


class TestInterruptedCommand(unittest.TestCase):
    def test_any_command_reports_it(self):
        with mock.patch("life_model.api.run", side_effect=KeyboardInterrupt):
            code, out, err = invoke("run", "--example", "single_renter")
            self.assertEqual((code, out, err), (130, "", "error: interrupted\n"))
            code, payload = invoke_json("run", "--example", "single_renter")
        self.assertEqual(code, 130)
        self.assertEqual(
            payload,
            {
                "ok": False,
                "command": "run",
                "error": {"kind": "interrupted", "message": "interrupted", "findings": []},
            },
        )


@unittest.skipIf(sys.platform == "win32", "signals a process group, and lists the processes with ps")
class TestCtrlC(unittest.TestCase):
    def _interrupt(
        self, *argv: str, workers: int, ready: int | None = None, settle: float = 0.0
    ) -> tuple[int, str, str]:
        """Start a command as a terminal does, in a process group of its own, and interrupt the group once ``ready``
        (default ``workers``) of its worker processes have started, or with none the first trial has run, and ``settle``
        seconds have passed."""
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2]), "PYTHONUNBUFFERED": "1"}
        command = subprocess.Popen(
            [sys.executable, "-c", SERVE, START_METHOD or "", str(workers), *argv],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=True,
        )
        try:
            self.assertEqual(command.stderr.readline(), "ready\n")
            ready = workers if ready is None else ready
            found = wait_for(lambda: pool_workers(command.pid), lambda found: len(found) >= ready, 60)
            self.assertGreaterEqual(len(found), ready)
            time.sleep(settle)
            family = descendants(command.pid)
            os.killpg(command.pid, signal.SIGINT)
            out, err = command.communicate(timeout=60)
        finally:
            command.kill()
            command.wait()
        self.assertEqual(wait_for(lambda: still_running(family), lambda left: not left, 60), [])
        return command.returncode, out, err

    def test_a_study_with_workers(self):
        code, out, err = self._interrupt("montecarlo", *STUDY, "--n", "5000", "--workers", "2", workers=2, settle=4)
        self.assertEqual((code, out, err), (130, "", "error: interrupted\n"))

    def test_a_study_whose_workers_are_still_starting(self):
        code, out, err = self._interrupt("montecarlo", *STUDY, "--n", "5000", "--workers", "2", workers=2, ready=1)
        self.assertEqual((code, out, err), (130, "", "error: interrupted\n"))

    def test_json(self):
        for argv in (
            ("montecarlo", *STUDY, "--n", "5000"),
            ("compare", *STUDY, "--set", "people[sam].retirement_age=60", "--montecarlo", "5000"),
        ):
            with self.subTest(command=argv[0]):
                code, out, err = self._interrupt(*argv, "--workers", "2", "--json", workers=2, settle=2)
                payload = json.loads(out)
                self.assertEqual((code, err), (130, ""))
                self.assertEqual((payload["ok"], payload["command"]), (False, argv[0]))
                self.assertEqual(payload["error"]["kind"], "interrupted")

    def test_a_study_in_this_process(self):
        code, out, err = self._interrupt("montecarlo", *STUDY, "--n", "5000", "--workers", "1", workers=0)
        self.assertEqual((code, out, err), (130, "", "error: interrupted\n"))


if __name__ == "__main__":
    unittest.main()
