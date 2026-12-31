# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How the MCP server treats its calls: their arguments, several at once, and one the client gives up on."""

import json
import signal
import sys
import time
import unittest

from .. import mcp as server
from .ontario_households import ontario
from .test_mcp import HAS_MCP, _StdioClient
from .test_montecarlo_outputs import pool_workers, still_running, wait_for

RENTER = {"example": "single_renter", "seed": 1, "years": 2, "yearly": False}


class TestToolArguments(unittest.TestCase):
    def test_real_terms_and_its_alias(self):
        nominal, real, alias = (
            server.run_household(**RENTER, **terms)["summary"]
            for terms in ({}, {"real_terms": True}, {"real_dollars": True})
        )
        self.assertEqual((nominal["dollars"], real["dollars"]), ("nominal", "real"))
        self.assertLess(real["final_net_worth"], nominal["final_net_worth"])
        self.assertEqual(real, alias)
        self.assertIn("start-year", server.explain_year(2026, example="single_renter", real_terms=True)["markdown"])
        change = server.compare_change(
            example="single_renter", sets=["people[sam].retirement_age=60"], years=1, real_terms=True
        )
        self.assertEqual(change["base"]["dollars"], "real")

    def test_the_monte_carlo_study_is_capped(self):
        change = {"example": "single_renter", "sets": ["people[sam].retirement_age=60"], "years": 1}
        refused = server.compare_change(**change, montecarlo=server.MAX_TRIALS + 1)
        self.assertEqual(refused["error"]["kind"], "validation")
        self.assertIn(f"at most {server.MAX_TRIALS} trials", refused["error"]["message"])
        self.assertEqual(server.compare_change(**change, montecarlo=-1)["error"]["kind"], "validation")
        self.assertLessEqual(server.MAX_WORKERS, 4)

    def test_validate_counts_the_accepted_warnings(self):
        spec = ontario()
        findings = server.validate_household(spec=spec)
        self.assertEqual(findings["accepted_count"], 0)
        code = findings["findings"][0]["code"]
        spec["meta"]["accepted_warnings"] = [code]
        accepted = server.validate_household(spec=spec)
        self.assertNotIn(code, [f["code"] for f in accepted["findings"]])
        self.assertEqual(accepted["accepted_count"], len(findings["findings"]) - len(accepted["findings"]))

    def test_invalid_input_is_not_a_runtime_error(self):
        for result in (
            server.run_household(example="single_renter", end_year=2000),
            server.run_household(spec="meta: {name: [x\npeople: : 1\n"),
            server.reconcile_household(2026, spec=ontario()),
        ):
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["kind"], "validation", result)
        unreadable = server.validate_household(spec="meta: {name: [x\npeople: : 1\n")
        self.assertEqual([f["code"] for f in unreadable["findings"]], ["unreadable"])


class _Session(_StdioClient):
    """A connected client that can have several calls open."""

    def __init__(self):
        super().__init__([sys.executable, "-m", "life_model.mcp"])
        hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}
        self.request(0, "initialize", hello)
        self.send({"method": "notifications/initialized"})
        self.last = 0

    def start(self, tool: str, **arguments) -> int:
        self.last += 1
        self.send({"id": self.last, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
        return self.last

    def results(self, ids: list[int], timeout: float = 120) -> list[dict]:
        found: dict[int, dict] = {}
        while len(found) < len(ids):
            line = self.lines.get(timeout=timeout)
            if line is None:
                raise RuntimeError("the server ended")
            message = json.loads(line)
            if message.get("id") in ids:
                found[message["id"]] = message["result"]
        return [found[i] for i in ids]

    def call(self, tool: str, **arguments) -> dict:
        return json.loads(self.results([self.start(tool, **arguments)])[0]["content"][0]["text"])


@unittest.skipIf(sys.platform == "win32", "lists the processes with ps")
@unittest.skipUnless(HAS_MCP, "the mcp extra is not installed (pip install 'life-model[mcp]')")
class TestCallsOverStdio(unittest.TestCase):
    def setUp(self):
        self.client = _Session()
        self.addCleanup(self._close)

    def _close(self):
        process = self.client.process
        if process.poll() is None and not process.stdin.closed:
            self.client.close()
            return
        process.kill()
        process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()

    def _start_long_study(self) -> int:
        """A study far longer than the test waits, whose trials each end quickly."""
        call = self.client.start(
            "compare_change",
            example="single_renter",
            sets=["people[sam].retirement_age=60"],
            scenario="stochastic",
            montecarlo=server.MAX_TRIALS,
            seed=1,
        )
        self.workers = wait_for(
            lambda: pool_workers(self.client.process.pid), lambda found: len(found) >= server.MAX_WORKERS, 60
        )
        self.assertEqual(len(self.workers), server.MAX_WORKERS)
        return call

    def _assert_workers_ended(self):
        left = wait_for(lambda: still_running(self.workers), lambda found: not found, 60)
        self.assertEqual(left, [])

    def test_arguments_are_described_and_unknown_ones_refused(self):
        tools = self.client.request(1000, "tools/list")["result"]["tools"]
        for tool in tools:
            with self.subTest(tool=tool["name"]):
                schema = tool["inputSchema"]
                self.assertIs(schema["additionalProperties"], False)
                for name, argument in schema.get("properties", {}).items():
                    self.assertTrue(argument.get("description"), name)
                if "spec_path" in schema.get("properties", {}):
                    self.assertIn("exactly one of spec, spec_path and example", " ".join(tool["description"].split()))
        (refused,) = self.client.results([self.client.start("run_household", **RENTER, in_real_terms=True)])
        self.assertTrue(refused["isError"])
        self.assertIn("in_real_terms", refused["content"][0]["text"])
        self.assertTrue(self.client.call("run_household", **RENTER, real_terms=True)["ok"])

    def test_parallel_calls_keep_their_own_warnings(self):
        other = {**RENTER, "example": "retiree_couple"}
        expected = [self.client.call("run_household", **arguments) for arguments in (RENTER, other)]
        self.assertTrue(all(answer["warnings"] for answer in expected))
        self.assertNotEqual(expected[0]["warnings"], expected[1]["warnings"])
        ids = [self.client.start("run_household", **arguments) for _ in range(5) for arguments in (RENTER, other)]
        answers = [json.loads(result["content"][0]["text"]) for result in self.client.results(ids)]
        self.assertEqual(answers, expected * 5)

    def test_a_cancelled_study_ends_and_the_server_goes_on(self):
        call = self._start_long_study()
        started = time.monotonic()
        self.assertIn("result", self.client.request(2000, "ping", {}, timeout=20))
        self.assertLess(time.monotonic() - started, 10)
        self.client.send({"method": "notifications/cancelled", "params": {"requestId": call, "reason": "test"}})
        self.assertTrue(self.client.call("run_household", **RENTER)["ok"])
        self._assert_workers_ended()

    def test_a_study_ends_when_the_client_disconnects(self):
        self._start_long_study()
        self.client.process.stdin.close()
        self.client.process.wait(timeout=60)
        self._assert_workers_ended()

    def test_a_study_ends_when_the_server_is_terminated(self):
        self._start_long_study()
        self.client.process.send_signal(signal.SIGTERM)
        self.client.process.wait(timeout=20)
        self._assert_workers_ended()

    def test_the_server_does_not_log_every_month(self):
        self.client.call("run_household", **RENTER)
        self.client.process.stdin.close()
        self.client.process.wait(timeout=60)
        self.assertNotIn("Step ", self.client.process.stderr.read())


if __name__ == "__main__":
    unittest.main()
