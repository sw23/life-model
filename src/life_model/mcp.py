# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An MCP server exposing the household tools over stdio (optional extra: ``life-model[mcp]``).

Start it with ``life-model mcp`` or ``python -m life_model.mcp``. Register it with Claude Code::

    claude mcp add life-model -- life-model mcp

Tools (thin wrappers over :mod:`life_model.api`; no simulation logic lives here):

* ``run_household``: run a spec, return the summary (final net worth and balances, totals, shortfall
  years, key columns per year) and the warnings;
* ``validate_household``: the validator's findings;
* ``compare_change``: run a spec with and without a JSON merge patch / ``path=value`` changes, return
  the deltas (and Monte Carlo success rates with ``montecarlo=N``);
* ``explain_year``: the markdown account of one simulated year;
* ``reconcile_household``: a simulated year against the household's filed return and statements;
* ``get_schema``: the household spec JSON Schema, a section at a time;
* ``list_examples``: the shipped synthetic examples (optionally with their YAML) and the scenarios.

Every tool that takes a household takes it as exactly one of ``spec`` (an object or YAML/JSON text),
``spec_path`` (a file the server can read) or ``example`` (a shipped example name), and returns a
JSON object with ``ok``; a failure has ``error`` (``kind`` ``validation`` or ``runtime``,
``message``) and ``findings``, mirroring ``life-model --json``, and its result is marked ``isError``. A household that is
not valid fails every tool but ``validate_household``, whose answer it is (``valid`` and ``findings``). An argument a
tool does not have, or one of the wrong type, is refused by the SDK (``isError``, and text that is not JSON).

The tools run one at a time, on a worker thread: collecting a call's warnings changes state the whole process shares.
The server goes on answering pings while one runs. A call the client cancels, or leaves open when it disconnects, is
abandoned: one that has not started never does, its Monte Carlo study ends after the trials that are running, and a
single run (seconds) finishes unread before the next call starts or the server ends. A study has at most
:data:`MAX_TRIALS` trials and :data:`MAX_WORKERS` worker processes.
"""

import contextlib
import functools
import inspect
import json
import logging
import signal
import sys
import threading
import warnings
from collections.abc import Callable
from contextvars import ContextVar
from typing import Annotated, Any

from pydantic import Field

from . import __version__, api, interrupts

SERVER_NAME = "life-model"
INSTRUCTIONS = (
    "Simulate a household's finances year by year from a household spec (YAML/JSON; get_schema for "
    "the format, a section at a time, list_examples for synthetic examples). Validate first, then run, explain a year, or "
    "compare a change. Rates are percentages (4.5 = 4.5%); every flow says _annual or _monthly. "
    "Never invent balances: ask for the statement values that are missing."
)


#: The most trials ``compare_change`` runs of each household, and the most worker processes it runs them in.
MAX_TRIALS = 1000
MAX_WORKERS = 4

#: Held by the one tool body that runs (see the module docstring).
_running = threading.Lock()
#: Set when the client gives up on the call this context runs.
_stop: ContextVar[threading.Event | None] = ContextVar("life_model_mcp_stop", default=None)

_ONE_OF = "Give exactly one of spec, spec_path and example."
Spec = Annotated[
    dict[str, Any] | str | None,
    Field(
        description=f"The household spec: an object, or its YAML or JSON text (get_schema has the format). {_ONE_OF}"
    ),
]
SpecPath = Annotated[
    str | None, Field(description=f"The path of a spec file (.yaml, .yml or .json) the server can read. {_ONE_OF}")
]
Example = Annotated[
    str | None, Field(description=f"The name of a shipped example household (list_examples has them). {_ONE_OF}")
]
Seed = Annotated[
    int | None, Field(description="Random seed, 0 or more. Default: the spec's meta.seed, else a drawn one.")
]
Years = Annotated[
    int | None,
    Field(description="Number of calendar years to simulate, from meta.start_year. Not together with end_year."),
]
EndYear = Annotated[
    int | None, Field(description="Last calendar year to simulate (inclusive). Not together with years.")
]
Scenario = Annotated[
    str | None,
    Field(
        description="A named scenario (list_examples has them) in place of the spec's meta.scenario, such as "
        "'recession', or 'stochastic' for random returns and inflation."
    ),
]
RealTerms = Annotated[
    bool, Field(description="Report money in start-year terms (inflation taken out) instead of nominal amounts.")
]
RealDollars = Annotated[bool, Field(description="Another name of real_terms.")]
Checks = Annotated[
    str,
    Field(
        description="'warn' (default) reports validator warnings and failed invariants, 'strict' fails on them, 'off' "
        "skips the checks."
    ),
]


def _spec_source(spec: Any = None, spec_path: str | None = None, example: str | None = None) -> Any:
    given = [value is not None for value in (spec, spec_path, example)]
    if sum(given) != 1:
        raise api.InputError("Pass exactly one of spec, spec_path and example")
    if example is not None:
        return api.example_spec(example)
    if spec_path is not None:
        return spec_path
    if isinstance(spec, str) and not api._looks_like_text(spec):
        raise api.InputError("spec text must be a YAML or JSON document (use spec_path for a file)")
    return spec


def _call(function: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run a tool body, alone, under the CLI's error contract. One whose client has given up on it does not run."""
    from .spec import SpecValidationError

    try:
        with _running:
            stop = _stop.get()
            if stop is not None and stop.is_set():
                raise RuntimeError("the client gave up on this call before it started")
            with api.collected_warnings() as messages:
                payload = function()
        return {"ok": True, **payload, "warnings": messages}
    except SpecValidationError as error:
        findings = [api.finding_dict(f) for f in error.findings]
        return {
            "ok": False,
            "error": {"kind": "validation", "message": f"{len(findings)} validation error(s)"},
            "findings": findings,
        }
    except api.invalid_input() as error:
        return {"ok": False, "error": {"kind": "validation", "message": str(error)}, "findings": []}
    except Exception as error:  # noqa: BLE001 - every other failure is a runtime error
        return {
            "ok": False,
            "error": {"kind": "runtime", "message": f"{type(error).__name__}: {error}"},
            "findings": [],
        }


# --- Tool bodies (plain functions, testable without the mcp package) ------------------------------


def run_household(
    spec: Spec = None,
    spec_path: SpecPath = None,
    example: Example = None,
    seed: Seed = None,
    years: Years = None,
    end_year: EndYear = None,
    scenario: Scenario = None,
    real_terms: RealTerms = False,
    real_dollars: RealDollars = False,
    checks: Checks = "warn",
    yearly: Annotated[bool, Field(description="Include the key columns of every year in the summary.")] = True,
) -> dict[str, Any]:
    """Run a household spec and summarize it: final-year net worth and balances, run totals (income,
    taxes, spending, housing), years with unpaid bills, and key columns per year. Give the household as exactly one of
    spec, spec_path and example. Money is in the household's reporting currency (summary.currency, when it is not the
    default one)."""

    def body() -> dict[str, Any]:
        result = api.run(
            _spec_source(spec, spec_path, example),
            seed=seed,
            years=years,
            end_year=end_year,
            scenario=scenario,
            real_terms=real_terms or real_dollars,
            checks=checks,  # type: ignore[arg-type]
        )
        return {"summary": api.summarize(result, yearly=yearly)}

    return _call(body)


def validate_household(
    spec: Spec = None,
    spec_path: SpecPath = None,
    example: Example = None,
    scenario: Scenario = None,
) -> dict[str, Any]:
    """Validate a household spec: every finding (level 'error' or 'warning', path, message, fix,
    code). valid is false when any finding is an error. accepted_count is how many warnings are left out because the
    spec accepts them (meta.accepted_warnings). Give the household as exactly one of spec, spec_path and example."""

    def body() -> dict[str, Any]:
        source = _spec_source(spec, spec_path, example)
        findings = api.validate(source, scenario=scenario)
        return {
            "valid": not any(f.level == "error" for f in findings),
            "findings": [api.finding_dict(f) for f in findings],
            "accepted_count": len(api.validate(source, scenario=scenario, include_accepted=True)) - len(findings),
        }

    return _call(body)


def compare_change(
    spec: Spec = None,
    spec_path: SpecPath = None,
    example: Example = None,
    change: Annotated[
        dict[str, Any] | None,
        Field(
            description="A JSON merge patch on the spec: null deletes a key, 'key+': [...] appends to a list, and "
            "{'people': {'<id>': {...}}} patches a list item by id."
        ),
    ] = None,
    sets: Annotated[
        list[str] | None,
        Field(description="'path=value' strings applied after change, such as 'people[alex].retirement_age=62'."),
    ] = None,
    seed: Seed = None,
    years: Years = None,
    end_year: EndYear = None,
    scenario: Scenario = None,
    real_terms: RealTerms = False,
    real_dollars: RealDollars = False,
    montecarlo: Annotated[
        int,
        Field(
            description=f"Also run this many random trials of each household (at most {MAX_TRIALS}; 0 for none) and "
            "compare the success rates; use it with scenario='stochastic'. A few hundred can take minutes."
        ),
    ] = 0,
) -> dict[str, Any]:
    """Run a household with and without a change (change, sets or both) and return the deltas (changed minus base) in
    final net worth, total taxes, final balances and shortfall years. Give the household as exactly one of spec,
    spec_path and example."""

    def body() -> dict[str, Any]:
        if montecarlo > MAX_TRIALS:
            raise api.InputError(
                f"montecarlo is at most {MAX_TRIALS} trials here, got {montecarlo}: run a larger study with the "
                "life-model command"
            )
        comparison = api.compare(
            _spec_source(spec, spec_path, example),
            change,
            sets=sets or (),
            seed=seed,
            years=years,
            end_year=end_year,
            scenario=scenario,
            real_terms=real_terms or real_dollars,
            montecarlo=montecarlo,
            workers=MAX_WORKERS,
            stop=_stop.get(),
        )
        return comparison.to_dict()

    return _call(body)


def explain_year(
    year: Annotated[int, Field(description="The simulated calendar year to explain.")],
    spec: Spec = None,
    spec_path: SpecPath = None,
    example: Example = None,
    seed: Seed = None,
    scenario: Scenario = None,
    real_terms: RealTerms = False,
    real_dollars: RealDollars = False,
) -> dict[str, Any]:
    """Explain one simulated year in markdown: income by source, bills, how they were paid (forced
    sales, pre-tax withdrawals), each tax return, the change in net worth, and the year's events. Give the household as
    exactly one of spec, spec_path and example."""

    def body() -> dict[str, Any]:
        markdown = api.explain(
            _spec_source(spec, spec_path, example),
            year,
            seed=seed,
            scenario=scenario,
            real_terms=real_terms or real_dollars,
        )
        return {"year": year, "markdown": markdown}

    return _call(body)


def reconcile_household(
    year: Annotated[int, Field(description="The tax year to reconcile; the simulation ends there.")],
    spec: Spec = None,
    spec_path: SpecPath = None,
    example: Example = None,
    actuals: Annotated[
        dict[str, Any] | None,
        Field(
            description="The actual records, {year: records} or one year's records, in place of the spec's actuals. "
            "Not together with actuals_path."
        ),
    ] = None,
    actuals_path: Annotated[
        str | None, Field(description="The path of a YAML or JSON file of actual records. Not together with actuals.")
    ] = None,
    seed: Seed = None,
    scenario: Scenario = None,
    checks: Checks = "warn",
) -> dict[str, Any]:
    """Compare a simulated tax year with the household's actual records (filed Form 1040 lines by that
    year's line numbers, W-2 boxes, 1099 boxes, paystub, year-end balances): per line simulated vs
    actual, difference, status (green/yellow/red/not_modeled) and likely cause. Give the household as exactly one of
    spec, spec_path and example; one that involves a country whose tax forms are not compared is refused."""

    def body() -> dict[str, Any]:
        if actuals is not None and actuals_path is not None:
            raise api.InputError("Pass actuals or actuals_path, not both")
        try:
            report = api.reconcile(
                _spec_source(spec, spec_path, example),
                year,
                actuals=actuals if actuals is not None else actuals_path,
                seed=seed,
                scenario=scenario,
                checks=checks,  # type: ignore[arg-type]
            )
        except api.MissingRecordsError as error:
            raise error.passed_as("actuals or actuals_path") from None
        return {"report": report.to_dict(), "markdown": report.to_markdown()}

    return _call(body)


def get_schema(
    section: Annotated[
        str | None,
        Field(
            description="One part of the schema: a name from the index, such as 'meta', 'accounts', 'Person', "
            "'accounts.roth_ira' (an account kind) or 'events.retire' (an event). Without it, the index: the sections "
            f"with a line for each. '{api.WHOLE_SCHEMA}' is the whole schema, several hundred thousand characters."
        ),
    ] = None,
) -> dict[str, Any]:
    """The household spec's JSON Schema (the input format of every other tool), a section at a time: call it without
    arguments for the index of the sections, then with the name of each one you need. A section has the JSON Schema of a
    field or a model (each field with its description and unit) and, in refers_to, the sections its $refs are in."""
    return _call(lambda: api.schema("index" if section is None else section))


def list_examples(
    include_spec: Annotated[bool, Field(description="Include each example's YAML text.")] = False,
) -> dict[str, Any]:
    """The shipped synthetic example households (name, description, whether the engine can run them
    today) and the named scenarios."""
    from .config.scenarios import list_scenarios
    from .spec import example_path

    def body() -> dict[str, Any]:
        examples = api.list_examples()
        if include_spec:
            for row in examples:
                row["spec"] = example_path(row["name"]).read_text(encoding="utf-8")
        return {"examples": examples, "scenarios": list_scenarios()}

    return _call(body)


TOOLS: tuple[Callable[..., dict[str, Any]], ...] = (
    run_household,
    validate_household,
    compare_change,
    explain_year,
    reconcile_household,
    get_schema,
    list_examples,
)


def _server_class():
    try:  # mcp >= 2
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        pass
    try:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError as error:
        raise ImportError(
            "The MCP server needs the official MCP Python SDK: pip install 'life-model[mcp]' (or pip install mcp)"
        ) from error


def _answer(body: dict[str, Any]) -> Any:
    """What the server returns for a tool's ``body``: the body, and for a failure (``ok`` false) a result marked
    ``isError`` that holds it as the SDK writes any other, in the text and in ``structuredContent``."""
    if body["ok"]:
        return body
    from mcp.types import CallToolResult

    text = json.dumps(body, indent=2, ensure_ascii=False, default=str)
    return CallToolResult.model_validate(
        {"content": [{"type": "text", "text": text}], "structuredContent": json.loads(text), "isError": True}
    )


def _served(tool: Callable[..., dict[str, Any]], turn: Any) -> Callable[..., Any]:
    """``tool`` as the server calls it: on a worker thread once it is its ``turn`` (an async lock), and abandoned when
    the client cancels the call or disconnects."""
    import anyio.to_thread

    @functools.wraps(tool)
    async def call(**arguments: Any) -> Any:
        stop = threading.Event()

        def body() -> dict[str, Any]:
            _stop.set(stop)
            return tool(**arguments)

        async with turn:
            try:
                return _answer(await anyio.to_thread.run_sync(body, abandon_on_cancel=True))
            finally:
                stop.set()

    return call


def _refuse_unknown_arguments(tool: Any) -> None:
    """Make a registered ``tool`` refuse an argument it does not have, which the SDK drops without a word."""
    from pydantic import ConfigDict

    class Arguments(tool.fn_metadata.arg_model):
        model_config = ConfigDict(extra="forbid", title=f"{tool.name} arguments")

    tool.fn_metadata.arg_model = Arguments
    tool.parameters = {**tool.parameters, "additionalProperties": False}


def create_server():
    """The MCP server with every tool in :data:`TOOLS` registered."""
    server_class = _server_class()
    if "version" in inspect.signature(server_class).parameters:  # mcp >= 2
        server = server_class(SERVER_NAME, instructions=INSTRUCTIONS, version=__version__)
    else:  # FastMCP takes no version, and reports the SDK's own unless its low-level server has one
        server = server_class(SERVER_NAME, instructions=INSTRUCTIONS)
        server._mcp_server.version = __version__
    import anyio

    turn = anyio.Lock()
    for tool in TOOLS:
        server.tool()(_served(tool, turn))
        _refuse_unknown_arguments(server._tool_manager.get_tool(tool.__name__))
    # The SDK shows log messages from INFO up, and Mesa logs one for every simulated month.
    logging.getLogger("MESA").setLevel(logging.WARNING)
    return server


class _WarningsLeftAlone:
    """The ``warnings`` module for the low-level server of mcp 1.x, which collects the warnings of every message it
    handles: it would swap the process's warning state under the tool that runs, and take its warnings."""

    def __getattr__(self, name: str) -> Any:
        return getattr(warnings, name)

    @staticmethod
    def catch_warnings(**_: Any) -> Any:
        return contextlib.nullcontext([])


async def _serve_until_disconnect(server: Any) -> None:
    """Serve low-level mcp 1.x ``server`` over stdio, and cancel its open calls when the client disconnects (mcp before
    1.27 waits for them to finish)."""
    import anyio
    from mcp.server.lowlevel import server as sdk
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (incoming, outgoing), anyio.create_task_group() as tasks:
        relay, relayed = anyio.create_memory_object_stream(0)

        async def listen() -> None:
            async with relay:
                async for message in incoming:
                    await relay.send(message)
            tasks.cancel_scope.cancel()

        tasks.start_soon(listen)
        sdk.warnings = _WarningsLeftAlone()
        try:
            await server.run(relayed, outgoing, server.create_initialization_options())
        finally:
            sdk.warnings = warnings


def main() -> None:
    """Serve over stdio until the client disconnects. An interrupt (Ctrl-C) ends the server at once, as SIGTERM does, and
    the worker processes end with it."""
    try:
        server = create_server()
    except ImportError as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    # (Python's own handler would wait for the thread that reads stdin, which waits for the client.)
    handler = signal.signal(signal.SIGINT, signal.SIG_DFL)
    try:
        interrupts.check()  # one that came while the server was being made
        if hasattr(server, "_mcp_server"):  # mcp 1.x
            import anyio

            anyio.run(_serve_until_disconnect, server._mcp_server)
        else:
            server.run("stdio")
        # An abandoned call ends before the interpreter shuts down, which a study with worker processes cannot do well.
        with _running:
            pass
    finally:
        signal.signal(signal.SIGINT, handler)


if __name__ == "__main__":
    main()
