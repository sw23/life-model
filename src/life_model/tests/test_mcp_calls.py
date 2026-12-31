# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How the MCP server treats its calls: their arguments, several at once, and one the client gives up on."""

import json
import os
import signal
import sys
import threading
import unittest
import warnings
from contextlib import asynccontextmanager
from unittest import mock

from .. import mcp as server
from .ontario_households import ontario
from .test_mcp import HAS_MCP, _StdioClient
from .test_montecarlo_outputs import descendants, pool_workers, still_running, wait_for

#: How the server under test starts its worker processes ("spawn", "forkserver" or "fork"), when not the default way.
START_METHOD = os.environ.get("LIFE_MODEL_TEST_START_METHOD")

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


class TestAbandonedCalls(unittest.TestCase):
    def test_a_call_cancelled_before_it_starts_does_not_run(self):
        stop, body = threading.Event(), mock.Mock(return_value={})

        def call():
            server._stop.set(stop)
            answers.append(server._call(body))

        answers: list[dict] = []
        waiting = threading.Thread(target=call)
        with server._running:  # another call runs
            waiting.start()
            stop.set()
        waiting.join(60)
        body.assert_not_called()
        self.assertFalse(answers[0]["ok"])

    @unittest.skipUnless(HAS_MCP, "the mcp extra is not installed (pip install 'life-model[mcp]')")
    def test_an_old_sdk_ends_open_calls_at_a_disconnect_and_leaves_their_warnings(self):
        import anyio
        from mcp.server.lowlevel import server as sdk

        started, ended = threading.Event(), threading.Event()
        collected: list = []

        def body():
            started.set()
            if server._stop.get().wait(60):
                ended.set()
            return {}

        class WaitsForItsCalls:
            """What matters here of mcp 1.26's low-level server: ``run`` returns once every call has, and collects the
            warnings of each message."""

            def create_initialization_options(self):
                return None

            async def run(self, incoming, outgoing, options):
                with warnings.catch_warnings(record=True) as of_the_tool, sdk.warnings.catch_warnings(record=True):
                    warnings.warn("from the tool that runs", stacklevel=1)
                collected.extend(of_the_tool)
                tool = server._served(lambda: server._call(body), anyio.Lock())
                async with anyio.create_task_group() as calls:
                    async for _ in incoming:
                        calls.start_soon(tool)

        async def messages():
            yield "a call"
            while not started.is_set():
                await anyio.sleep(0.01)
            # The client disconnects.

        @asynccontextmanager
        async def client():
            yield messages(), None

        async def serve():
            with anyio.fail_after(50):
                await server._serve_until_disconnect(WaitsForItsCalls())

        with mock.patch("mcp.server.stdio.stdio_server", client):
            anyio.run(serve)
        self.assertTrue(ended.wait(60))
        self.assertEqual(len(collected), 1)
        self.assertIs(sdk.warnings, warnings)


class _Session(_StdioClient):
    """A connected client that can have several calls open."""

    def __init__(self):
        serve = "import multiprocessing; from life_model import mcp"
        if START_METHOD:
            serve += f"; multiprocessing.set_start_method({START_METHOD!r})"
        super().__init__([sys.executable, "-c", f"{serve}; mcp.main()"])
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
        workers = wait_for(
            lambda: pool_workers(self.client.process.pid), lambda found: len(found) >= server.MAX_WORKERS, 60
        )
        self.assertEqual(len(workers), server.MAX_WORKERS)
        return call

    def _assert_all_end(self, processes: list[int]):
        self.assertEqual(wait_for(lambda: still_running(processes), lambda found: not found, 60), [])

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
        call, server_id = self._start_long_study(), self.client.process.pid
        self.assertIn("result", self.client.request(2000, "ping", {}, timeout=60))
        self.assertEqual(len(pool_workers(server_id)), server.MAX_WORKERS)  # answered while the study runs
        self.client.send({"method": "notifications/cancelled", "params": {"requestId": call, "reason": "test"}})
        self.assertTrue(self.client.call("run_household", **RENTER)["ok"])
        self.assertEqual(wait_for(lambda: pool_workers(server_id), lambda found: not found, 60), [])
        self.assertIsNone(self.client.process.poll())
        helpers = descendants(server_id)
        self.client.process.stdin.close()
        self.assertEqual(self.client.process.wait(timeout=60), 0)
        self._assert_all_end(helpers)

    def test_a_study_ends_when_the_client_disconnects(self):
        self._start_long_study()
        started = descendants(self.client.process.pid)
        self.client.process.stdin.close()
        self.assertEqual(self.client.process.wait(timeout=60), 0)
        self._assert_all_end(started)

    def test_a_study_ends_when_the_server_is_terminated(self):
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signal=number.name):
                self._start_long_study()
                started = descendants(self.client.process.pid)
                self.client.process.send_signal(number)
                self.assertEqual(self.client.process.wait(timeout=60), -number)
                self._assert_all_end(started)
                self._close()
                self.client = _Session()

    def test_an_interrupt_ends_an_idle_server(self):
        self.client.process.send_signal(signal.SIGINT)
        self.assertEqual(self.client.process.wait(timeout=60), -signal.SIGINT)
        self.assertNotIn("Traceback", self.client.process.stderr.read())

    def test_the_server_does_not_log_every_month(self):
        self.client.call("run_household", **RENTER)
        self.client.process.stdin.close()
        self.client.process.wait(timeout=60)
        self.assertNotIn("Step ", self.client.process.stderr.read())


if __name__ == "__main__":
    unittest.main()
