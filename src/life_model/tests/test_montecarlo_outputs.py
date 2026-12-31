# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a Monte Carlo study keeps of each trial (the columns of its household's countries, its events), a saved study,
and stopping one."""

import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
from pathlib import Path

import pandas as pd

from .. import api
from ..montecarlo import MonteCarlo, MonteCarloResult, StudyStopped
from .ontario_households import ontario, quiet_run, two_currencies
from .test_cli import CliTestCase, invoke
from .test_montecarlo import _build_trial
from .test_run_result import HAS_PYARROW, SKIP_NO_PYARROW


def _study(spec, **kwargs):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return api.run_montecarlo(spec, **{"n": 2, "seed": 1, "workers": 1, **kwargs})


class TestTrialColumns(unittest.TestCase):
    def test_a_trial_has_the_columns_of_a_run(self):
        for spec in (ontario(), two_currencies(), api.example_spec("single_renter")):
            study = _study(spec, years=2)
            run = quiet_run(spec, seed=study.seeds[0], years=2).model_frame
            pd.testing.assert_frame_equal(study.frames[0], run)

    def test_the_neutral_columns_are_deflated(self):
        nominal, real = (_study(ontario(), real_terms=flag) for flag in (False, True))
        factor = nominal.deflators[0][2028]
        self.assertGreater(factor, 1.01)
        for column in ("Income Tax", "Payroll Contributions", "Net Worth"):
            before, after = (study.frames[0][column].iloc[-1] for study in (nominal, real))
            self.assertAlmostEqual(after, before / factor, places=6)
        self.assertEqual(real.frames[0]["Year"].tolist(), [2026, 2027, 2028])


class TestSavedColumns(CliTestCase):
    def test_the_command_line_writes_the_tax_columns(self):
        code, _, err = invoke(
            *("montecarlo", str(self.write_spec(ontario())), "--n", "2", "--years", "2", "--workers", "1"),
            *("--format", "csv", "--out", str(self.tmp / "mc")),
        )
        self.assertEqual(code, 0, err)
        frame = pd.read_csv(self.tmp / "mc" / "model.csv")
        self.assertGreater(frame["Income Tax"].min(), 0)
        self.assertNotIn("401k Balance", frame)


@unittest.skipUnless(HAS_PYARROW, SKIP_NO_PYARROW)
class TestLoadedStudy(unittest.TestCase):
    def test_trials_without_events_are_kept(self):
        frames = [pd.DataFrame({"Year": [2026], "Net Worth": [1.0]}) for _ in range(3)]
        none = pd.DataFrame({"year": pd.Series(dtype="int64"), "kind": pd.Series(dtype="object")})
        unpaid = pd.DataFrame({"year": [2026], "kind": [api.SHORTFALL_KIND]})
        for events in ([none, unpaid, none], [none, none, none]):
            study = MonteCarloResult(frames, seeds=[5, 6, 7], events=events)
            with tempfile.TemporaryDirectory() as tmp:
                loaded = MonteCarloResult.load(study.to_parquet(tmp))
            self.assertEqual([len(e) for e in loaded.events], [len(e) for e in events])
            self.assertEqual(api.montecarlo_summary(loaded), api.montecarlo_summary(study))

    def test_a_canadian_study_keeps_its_currency_and_success_rate(self):
        study = _study(ontario())
        with tempfile.TemporaryDirectory() as tmp:
            loaded = MonteCarloResult.load(study.to_parquet(tmp))
        self.assertEqual(api.montecarlo_summary(loaded), api.montecarlo_summary(study))
        self.assertEqual(api.montecarlo_summary(loaded.real_terms())["currency"], "CAD")

    def test_a_us_study_is_saved_with_no_new_fields(self):
        study = _study(api.example_spec("single_renter"), years=1)
        with tempfile.TemporaryDirectory() as tmp:
            meta = json.loads((Path(study.to_parquet(tmp)) / "meta.json").read_text())
        self.assertEqual(list(meta), ["seeds", "real", "deflators"])


class _StopsItself:
    """A factory of a study in this process that sets ``event`` while it builds its second trial."""

    def __init__(self, event):
        self.event, self.built = event, 0

    def __call__(self, seed):
        self.built += 1
        if self.built == 2:
            self.event.set()
        return _build_trial(seed)


class TestStop(unittest.TestCase):
    def test_a_study_in_this_process_stops_after_the_trial(self):
        event = threading.Event()
        factory = _StopsItself(event)
        with self.assertRaises(StudyStopped):
            MonteCarlo(factory, n=50, seed=1, workers=1, stop=event).run()
        self.assertEqual(factory.built, 2)

    def test_a_pool_stops_and_leaves_no_workers(self):
        event = threading.Event()
        before = set(multiprocessing.active_children())
        threading.Timer(1.5, event.set).start()
        started = time.monotonic()
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # a stopped study does not run its trials again in this process
            with self.assertRaises(StudyStopped):
                MonteCarlo(_build_trial, n=5000, seed=1, workers=2, stop=event).run()
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(set(multiprocessing.active_children()) - before, set())

    @unittest.skipIf(sys.platform == "win32", "kills a process group member by signal")
    def test_the_workers_end_with_their_parent(self):
        code = (
            "from life_model.montecarlo import MonteCarlo\n"
            "from life_model.tests.test_montecarlo import _build_trial\n"
            "if __name__ == '__main__':\n"
            "    print('started', flush=True)\n"
            "    MonteCarlo(_build_trial, n=20000, seed=1, workers=2).run()\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "study.py"
            script.write_text(code)
            env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])}
            study = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, env=env)
            study.stdout.readline()
            workers = _wait_for(lambda: _children(study.pid), lambda found: len(found) >= 2)
            study.kill()
            study.wait()
            study.stdout.close()
        self.assertGreaterEqual(len(workers), 2)
        left = _wait_for(lambda: [pid for pid in workers if _alive(pid)], lambda found: not found)
        self.assertEqual(left, [])


def _children(pid: int) -> list[int]:
    found = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True, check=False)
    return [int(line) for line in found.stdout.split()]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_for(read, done, seconds: float = 20):
    """``read()`` once ``done`` accepts it, or its last answer after ``seconds``."""
    until = time.monotonic() + seconds
    while not done(found := read()) and time.monotonic() < until:
        time.sleep(0.2)
    return found


if __name__ == "__main__":
    unittest.main()
