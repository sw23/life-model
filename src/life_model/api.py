# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""One-call functions over a household spec: run, validate, explain, compare, Monte Carlo.

These are what the ``life-model`` command line, the MCP server and an LLM tool definition wrap.
Each takes a household spec in any form :func:`load_spec` accepts (a
:class:`~life_model.spec.HouseholdSpec`, a dict, YAML/JSON text, or a path) and is a thin layer over
:mod:`life_model.spec` (build, validate) and :class:`~life_model.results.RunResult` (outputs). The
spec's JSON Schema (``life_model.spec.json_schema()``, or part by part :func:`schema`) is their input schema.

::

    import life_model

    result = life_model.run("my-models/household.yaml", seed=1)   # RunResult
    print(life_model.explain(result, 2035))                       # markdown account of 2035
    findings = life_model.validate("my-models/household.yaml")    # list[Finding]
    delta = life_model.compare("h.yaml", {"people": {"sam": {"retirement_age": 62}}})
    print(delta.to_dict()["deltas"])

Errors: a spec that fails the schema or the validator raises
:class:`~life_model.spec.SpecValidationError` (``.findings`` lists every problem); other bad input
(an unknown example or scenario, a year outside the run, a bad ``--set`` path) raises
:class:`InputError`. Both are ``ValueError`` subclasses. The command line maps them (and the others in
:func:`invalid_input`) to exit code 2 and anything else to exit code 1.
"""

import contextlib
import copy
import json
import math
import os
import re
import secrets
import warnings
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .montecarlo import MonteCarloResult, StopSignal
    from .results import RunResult
    from .spec import Finding, HouseholdSpec

#: A household spec in any form :func:`load_spec` accepts.
SpecLike = Any
#: ``checks`` modes: ``strict`` fails on validator warnings, invariant violations and conservation
#: residuals, ``warn`` (default) fails on validator errors and warns on the rest, ``off`` skips the
#: validator (only not-yet-supported fields are rejected), the invariant checker
#: (:mod:`life_model.invariants`) and the conservation check.
Checks = Literal["strict", "warn", "off"]
CHECK_MODES = ("strict", "warn", "off")
#: ``collect`` modes: a row per simulated year, or also a row per month end.
Collect = Literal["year", "month"]
COLLECT_MODES = ("year", "month")

#: Model-frame columns shown in summaries (when present). ``Taxes`` counts every country's (:func:`_with_all_taxes`).
SUMMARY_COLUMNS = ("Year", "Income", "Taxes", "Spending", "Housing", "Bank Balance", "Debt", "Net Worth")
#: The columns that together hold every country's taxes, in the frame of any household but a U.S.-only one.
NEUTRAL_TAX_COLUMNS = ("Income Tax", "Payroll Contributions")
#: The ``section`` of :func:`schema` that is all of it.
WHOLE_SCHEMA = "all"
#: Event kind that marks a year the household could not pay its bills (carried as new debt).
SHORTFALL_KIND = "shortfall_debt"


#: A change to a spec: a JSON merge patch, or several to apply in order.
Change = Mapping | Sequence[Mapping]


class InputError(ValueError):
    """Bad input other than an invalid spec: unknown example or scenario, year outside the run, bad
    change path, refused output location."""


class MissingRecordsError(InputError):
    """:func:`reconcile` has no actual records of the year. ``argument`` is what the caller passes them as: the command
    line and the MCP server name their own (:meth:`passed_as`)."""

    def __init__(self, year: int, argument: str = "actuals"):
        self.year = year
        super().__init__(f"No actual records for {year}: add actuals.{year} to the spec, or pass {argument}")

    def passed_as(self, argument: str) -> "MissingRecordsError":
        return MissingRecordsError(self.year, argument)


def invalid_input() -> tuple[type[Exception], ...]:
    """What bad input other than an invalid spec raises, which the command line (exit code 2) and the MCP server
    report as ``validation`` with the error's one-line message."""
    from .saved_records import LaterVersionError
    from .tools import UnsupportedJurisdictionError

    return InputError, FileNotFoundError, UnsupportedJurisdictionError, LaterVersionError


class CheckWarning(UserWarning):
    """A post-run invariant check (money conservation) failed under ``checks="warn"``."""


@contextlib.contextmanager
def collected_warnings() -> Iterator[list[str]]:
    """Collect the warnings life-model emits inside the block (validator ``SpecWarning``,
    :class:`CheckWarning`, and any other ``UserWarning`` raised from life-model code) into the yielded
    list of messages (deduplicated, in order). Other warnings are re-emitted unchanged."""
    from .invariants import InvariantWarning
    from .spec import SpecWarning

    package = str(Path(__file__).resolve().parent)
    messages: list[str] = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            yield messages
        finally:
            others = []
            for warning in caught:
                ours = issubclass(warning.category, (SpecWarning, CheckWarning, InvariantWarning)) or (
                    issubclass(warning.category, UserWarning) and str(warning.filename).startswith(package)
                )
                if ours:
                    if str(warning.message) not in messages:
                        messages.append(str(warning.message))
                else:
                    others.append(warning)
    for warning in others:
        warnings.warn_explicit(warning.message, warning.category, warning.filename, warning.lineno)


# --------------------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------------------


def _looks_like_text(value: str) -> bool:
    stripped = value.lstrip()
    return "\n" in value or stripped.startswith(("{", "spec_version"))


def unreadable(error: Exception) -> str:
    """Why a file or text could not be read as YAML or JSON, in one line. It says where, and does not quote the text."""
    import yaml

    if isinstance(error, json.JSONDecodeError):
        return f"not valid JSON: line {error.lineno}, column {error.colno}: {error.msg}"
    if isinstance(error, UnicodeDecodeError):
        return "not valid YAML or JSON: it is not UTF-8 text"
    mark, problem = getattr(error, "problem_mark", None), getattr(error, "problem", None)
    if mark is not None and problem:
        return f"not valid YAML: line {mark.line + 1}, column {mark.column + 1}: {problem}"
    message = " ".join(str(error).split())
    return f"not valid YAML: {message}" if isinstance(error, yaml.YAMLError) else message


def _read_data(source: "str | Path", what: str) -> Any:
    """The data of a YAML or JSON file, or of YAML or JSON text (``source`` a ``str``); ``what`` names it in errors. A key
    given twice in one place is one."""
    import yaml

    from .spec.text import read_text

    name = what
    try:
        if isinstance(source, Path):
            name = str(source)
            if not source.is_file():
                raise FileNotFoundError(f"No such {what} file: {source}")
            return read_text(source.read_text(encoding="utf-8"), "json" if source.suffix.lower() == ".json" else "yaml")
        if source.lstrip().startswith("{"):
            with contextlib.suppress(json.JSONDecodeError):  # else it is a YAML mapping in braces
                return read_text(source, "json")
        return read_text(source, "yaml")
    except (yaml.YAMLError, ValueError) as error:
        raise InputError(f"{name}: {unreadable(error)}") from None


def _check_nesting(data: Any, what: str) -> None:
    """Refuse ``data`` given as it is (not read from text) that is nested too deep; ``what`` names it."""
    from .spec.text import NestedTooDeepError, check_nesting

    try:
        check_nesting(data)
    except NestedTooDeepError as error:
        raise InputError(f"{what}: {error}") from None


def load_spec(spec: SpecLike) -> "HouseholdSpec":
    """Return a :class:`~life_model.spec.HouseholdSpec` from a spec, a dict, YAML/JSON text, or a
    ``.yaml``/``.yml``/``.json`` path.

    Raises:
        SpecValidationError: The text is not YAML or JSON, or the data is nested too deep or does not match the schema
            (``findings`` lists every error).
        FileNotFoundError: A path that does not exist.
    """
    import yaml
    from pydantic import ValidationError

    from .spec import ERROR, Finding, HouseholdSpec, SpecValidationError, load, loads
    from .spec.text import check_nesting
    from .spec.validate import _schema_findings

    if isinstance(spec, HouseholdSpec):
        return spec
    try:
        if isinstance(spec, Mapping):
            check_nesting(spec)
            return HouseholdSpec.model_validate(dict(spec))
        if isinstance(spec, str) and _looks_like_text(spec):
            return loads(spec)
        if isinstance(spec, (str, os.PathLike)):
            path = Path(spec)
            if not path.is_file():
                raise FileNotFoundError(f"No such spec file: {path}")
            return load(path)
    except ValidationError as error:
        raise SpecValidationError(_schema_findings(error)) from None
    except SpecValidationError:
        raise
    except (yaml.YAMLError, ValueError) as error:
        raise SpecValidationError([Finding(ERROR, "(root)", unreadable(error), None, "unreadable")]) from None
    raise TypeError(f"Cannot read a household spec from {type(spec).__name__}")


def example_spec(name: str) -> "HouseholdSpec":
    """A shipped synthetic example spec (``life_model.spec.EXAMPLES``)."""
    from .spec import EXAMPLES, load_example

    if name not in EXAMPLES:
        raise InputError(f"Unknown example {name!r}; expected one of: {', '.join(EXAMPLES)}")
    return load_example(name)


def list_examples() -> list[dict[str, Any]]:
    """The shipped example specs: name, description, file path and whether the engine can run it
    today (an example may use a not-yet-supported field to show its shape)."""
    from .spec import ERROR, EXAMPLES, example_path, validate_spec

    rows = []
    for name in EXAMPLES:
        spec = example_spec(name)
        errors = [f for f in validate_spec(spec) if f.level == ERROR]
        rows.append(
            {
                "name": name,
                "title": spec.meta.name,
                "description": " ".join((spec.meta.description or "").split()),
                "path": str(example_path(name)),
                "runnable": not errors,
                "blocked_by": [f"{f.path}: {f.message}" for f in errors],
            }
        )
    return rows


def schema(section: str | None = None) -> dict[str, Any]:
    """The household spec's JSON Schema: ``{"schema": ...}`` for all of it, or one ``section`` of it
    (:func:`~life_model.spec.schema_section`), or for ``section="index"`` the list of the sections, ``{"sections":
    ...}`` (:func:`~life_model.spec.schema_index`)."""
    from .spec import UnknownSectionError, json_schema, schema_index, schema_section

    if section is None or section == WHOLE_SCHEMA:
        return {"schema": json_schema()}
    if section == "index":
        return {"sections": schema_index()}
    try:
        return schema_section(section)
    except UnknownSectionError as error:
        raise InputError(str(error)) from None


def _replace_meta(spec: "HouseholdSpec", **updates: Any) -> "HouseholdSpec":
    """``spec`` with ``meta`` fields replaced (``None`` values are skipped), re-validated."""
    from .spec import to_data

    updates = {k: v for k, v in updates.items() if v is not None}
    if not updates:
        return spec
    data = to_data(spec)
    data["meta"] = {**data["meta"], **updates}
    return load_spec(data)


def _scenario_findings(spec: "HouseholdSpec") -> "list[Finding]":
    from .config.scenarios import list_scenarios
    from .spec import ERROR, Finding

    name = spec.meta.scenario
    if name is None or name in list_scenarios():
        return []
    return [
        Finding(
            ERROR,
            "meta.scenario",
            f"unknown scenario {name!r}",
            f"use one of: {', '.join(list_scenarios())}",
            "unknown_scenario",
        )
    ]


def _check_span(spec: "HouseholdSpec") -> None:
    start, end = spec.meta.start_year, spec.meta.end_year
    if start is not None and end is not None and end < start:
        raise InputError(f"the last year, {end}, is before the first year, {start}")


def _check_seed(seed: int | None) -> None:
    if seed is not None and seed < 0:
        raise InputError(f"the seed must be 0 or more, got {seed}")


def _check_workers(workers: int | None) -> None:
    if workers is not None and workers < 1:
        raise InputError(f"workers must be at least 1, got {workers}")


def prepare_spec(
    spec: SpecLike,
    *,
    years: int | None = None,
    end_year: int | None = None,
    scenario: str | None = None,
) -> "HouseholdSpec":
    """Load ``spec`` and apply the run overrides: ``years`` (number of simulated years, so
    ``end_year = start_year + years - 1``) or ``end_year``, and ``scenario`` (a packaged or
    user scenario name, replacing ``meta.scenario``)."""
    from .spec import SpecValidationError

    spec = load_spec(spec)
    if years is not None and end_year is not None:
        raise InputError("Pass years or end_year, not both")
    if years is not None:
        if years < 1:
            raise InputError("years must be at least 1")
        end_year = spec.meta.start_year + years - 1
    spec = _replace_meta(spec, end_year=end_year, scenario=scenario)
    if end_year is not None:
        _check_span(spec)
    findings = _scenario_findings(spec)
    if findings:
        raise SpecValidationError(findings)
    return spec


# --------------------------------------------------------------------------------------------------
# Validate, build, run
# --------------------------------------------------------------------------------------------------


def validate(spec: SpecLike, *, scenario: str | None = None, include_accepted: bool = False) -> "list[Finding]":
    """Every validator finding for ``spec`` (schema errors included; never raises for a bad spec).
    Warnings whose code is in ``meta.accepted_warnings`` are left out unless ``include_accepted``.

    Returns:
        list[Finding]: ``level`` ``"error"`` or ``"warning"``, ``path``, ``message``, ``fix``,
        ``code``. Empty when nothing is wrong.
    """
    from .spec import SpecValidationError, validate_spec

    try:
        loaded = load_spec(spec)
        if scenario is not None:
            loaded = _replace_meta(loaded, scenario=scenario)
    except SpecValidationError as error:
        return list(error.findings)
    return _scenario_findings(loaded) + list(
        validate_spec(loaded, include_accepted=include_accepted, include_assumptions=True)
    )


def build(
    spec: SpecLike,
    *,
    seed: int | None = None,
    checks: Checks = "warn",
    collect_data: bool = True,
    collect: Collect = "year",
    collect_positions: bool = False,
):
    """Build a ready-to-run :class:`~life_model.model.LifeModel` from ``spec`` (see :func:`run` for
    ``checks`` and ``collect``)."""
    from .spec import WARNING, SpecValidationError, SpecWarning, build_model, validate_spec

    if checks not in CHECK_MODES:
        raise InputError(f"checks must be one of {CHECK_MODES}, got {checks!r}")
    spec = load_spec(spec)
    findings = _scenario_findings(spec)
    if findings:
        raise SpecValidationError(findings)
    _check_seed(spec.meta.seed if seed is None else seed)
    if checks == "off":
        _check_span(spec)  # (the validator, which is skipped, or the caller of the override checks it otherwise)
    if checks == "strict":
        strict = [f for f in validate_spec(spec, include_assumptions=True) if f.level == WARNING]
        if strict:
            raise SpecValidationError(strict)
    if collect not in COLLECT_MODES:
        raise InputError(f"collect must be one of {COLLECT_MODES}, got {collect!r}")
    model = build_model(
        spec,
        seed=seed,
        check=checks != "off",
        collect_data=collect_data,
        collect=collect,
        collect_positions=collect_positions,
    )
    if checks == "warn":
        # The assumption warnings (a costly default left in place) are reported by the one-call functions
        # and the command line; build_model itself (used by library callers) emits the others.
        from .spec.validate import ASSUMPTION_CODES

        for finding in validate_spec(spec, include_assumptions=True):
            if finding.code in ASSUMPTION_CODES:
                warnings.warn(f"{finding.path}: {finding.message}", SpecWarning, stacklevel=2)
    # The same mode runs the yearly invariant checker (life_model.invariants): strict raises
    # InvariantError at the first year with a violation, warn emits InvariantWarning.
    model.checks = checks
    return model


def _check_conservation(result: "RunResult", checks: Checks) -> None:
    from .checks import ConservationError

    if checks == "off":
        return
    failures = [record for record in result.conservation() if not record.ok()]
    if not failures:
        return
    years = ", ".join(str(record.year) for record in failures[:10])
    message = f"money conservation failed in {len(failures)} year(s): {years} (see RunResult.conservation())"
    if checks == "strict":
        raise ConservationError(message)
    warnings.warn(message, CheckWarning, stacklevel=3)


def run(
    spec: SpecLike,
    *,
    seed: int | None = None,
    years: int | None = None,
    end_year: int | None = None,
    scenario: str | None = None,
    real_terms: bool = False,
    checks: Checks = "warn",
    collect: Collect = "year",
    collect_positions: bool = False,
    real_dollars: bool = False,
) -> "RunResult":
    """Build and run a household; returns its :class:`~life_model.results.RunResult`.

    Args:
        spec: A spec, dict, YAML/JSON text or path (see :func:`load_spec`).
        seed: Overrides ``meta.seed`` (stochastic economy, mortality and other draws).
        years: Number of simulated years (``end_year = start_year + years - 1``).
        end_year: Last simulated year (inclusive); exclusive with ``years``.
        scenario: Named scenario (``life_model.config.scenarios.list_scenarios()``), replacing
            ``meta.scenario``.
        real_terms: Return the result in start-year money (``RunResult.real_terms()``). ``real_dollars`` is
            an alias.
        checks: ``"warn"`` (default): validator errors raise, validator warnings are emitted as
            ``SpecWarning``, invariant violations (:mod:`life_model.invariants`, checked every
            simulated year) as ``InvariantWarning`` and a failed money-conservation check as
            :class:`CheckWarning`. ``"strict"``: those raise too (``SpecValidationError`` /
            ``InvariantError`` / ``ConservationError``). ``"off"``: no validator (only
            not-yet-supported fields are rejected) and no checks.
        collect: ``"year"`` (default): one row per simulated year. ``"month"``: also a row per
            month end (``RunResult.monthly_frame``, written by ``to_json``/``to_csv``/``to_parquet``).
        collect_positions: Capture signed closing balances by account and owner in
            ``RunResult.monthly_positions``. Defaults to False, independently of ``collect``.

    Raises:
        SpecValidationError: The spec is invalid (``findings`` lists why).
        InputError: Bad overrides (unknown scenario, ``years`` and ``end_year`` both set...).
    """
    spec = prepare_spec(spec, years=years, end_year=end_year, scenario=scenario)
    model = build(spec, seed=seed, checks=checks, collect=collect, collect_positions=collect_positions)
    result = model.run()
    _check_conservation(result, checks)
    return result.real_terms() if real_terms or real_dollars else result


def explain(spec_or_result: "SpecLike | RunResult", year: int, **run_kwargs: Any) -> str:
    """A markdown account of ``year`` (income, bills, how they were paid, tax returns, net worth,
    events). ``spec_or_result`` is a :class:`~life_model.results.RunResult` or anything :func:`run`
    accepts (``run_kwargs`` are passed to it)."""
    from .results import RunResult

    result = spec_or_result if isinstance(spec_or_result, RunResult) else run(spec_or_result, **run_kwargs)
    years = result.years
    if year not in years:
        span = f"{years[0]}-{years[-1]}" if years else "no years"
        raise InputError(f"Year {year} is outside the simulated years ({span})")
    return result.explain(year)


# --------------------------------------------------------------------------------------------------
# Summaries
# --------------------------------------------------------------------------------------------------


def _number(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(number) else number


def shortfall_years(result: "RunResult") -> list[int]:
    """Years in which the household could not pay its bills and carried the gap as new debt."""
    events = result.events
    if events.empty:
        return []
    return sorted({int(y) for y in events.loc[events["kind"] == SHORTFALL_KIND, "year"]})


def _with_all_taxes(frame):
    """A model frame with every country's income tax and payroll contributions in ``Taxes``. That column of a U.S.
    household's frame holds them already; beside the neutral columns it is the U.S. part only, and a frame without the
    U.S. columns has none. A frame with no tax column stays without ``Taxes``."""
    if not set(NEUTRAL_TAX_COLUMNS) <= set(frame.columns):
        return frame
    return frame.assign(Taxes=sum(frame[column] for column in NEUTRAL_TAX_COLUMNS))


def _balance_columns(frame) -> list[str]:
    columns = [c for c in frame.columns if c.endswith(" Balance") and c != "Useable Balance"]
    return columns + [c for c in ("Home Equity", "Debt", "Mortgage Principal") if c in frame.columns]


def _spec_start(spec: Any) -> str | None:
    """``meta.start`` ("YYYY-MM") of a spec or spec dict, if set."""
    if spec is None:
        return None
    meta = getattr(spec, "meta", None)
    if meta is not None:
        return getattr(meta, "start", None)
    if isinstance(spec, Mapping):
        start = (spec.get("meta") or {}).get("start")
        return None if start is None else str(start)
    return None


def _extreme(frame, column: str, deflators: dict, real: bool, pick) -> dict[str, Any] | None:
    """``{"nominal": {"year", "amount"}, "real": {"year", "amount"}}``: the year ``pick`` (max or min)
    selects for ``column`` in nominal and in start-year dollars (each block picks its own year)."""
    if column not in frame.columns or frame.empty:
        return None
    rows = [(int(row["Year"]), _number(row[column])) for _, row in frame[["Year", column]].iterrows()]
    nominal, start_dollars = [], []
    for year, value in rows:
        factor = deflators.get(year, 1.0) or 1.0
        nominal.append((year, value * factor if real else value))
        start_dollars.append((year, value if real else value / factor))
    out = {}
    for name, series in (("nominal", nominal), ("real", start_dollars)):
        year, amount = pick(series, key=lambda item: (item[1], -item[0]) if pick is max else (item[1], item[0]))
        out[name] = {"year": year, "amount": round(amount, 2)}
    return out


def extremes(result: "RunResult") -> dict[str, Any]:
    """The run's net-worth peak and lowest-cash year, each in nominal and in start-year (real) dollars:
    ``{"net_worth_peak": {"nominal": {"year", "amount"}, "real": {...}}, "lowest_cash": {...},
    "lowest_cash_retired": {...}}`` (cash is the year-end ``Bank Balance``; ties go to the earliest
    year; ``lowest_cash_retired`` covers the years after the last worker reaches ``retirement_age``,
    when the result carries its spec)."""
    frame = result.model_frame
    if frame is None or frame.empty:
        return {}
    out: dict[str, Any] = {}
    peak = _extreme(frame, "Net Worth", result.deflators, result.real, max)
    if peak is not None:
        out["net_worth_peak"] = peak
    low = _extreme(frame, "Bank Balance", result.deflators, result.real, min)
    if low is not None:
        out["lowest_cash"] = low
    retired = _all_retired_year(result.spec)
    if retired is not None and low is not None:
        later = frame[frame["Year"] > retired]
        if not later.empty:
            out["lowest_cash_retired"] = _extreme(later, "Bank Balance", result.deflators, result.real, min)
    return out


def _spec_field(item: Any, name: str) -> Any:
    """Field ``name`` of a part of a spec, or of a loaded result's spec, which is plain data."""
    return item.get(name) if isinstance(item, Mapping) else getattr(item, name, None)


def _all_retired_year(spec: Any) -> int | None:
    """The year the last person with a job (or business) reaches ``retirement_age``, from the spec (events
    that retire someone early are not considered); None without a spec or without workers."""
    people = _spec_field(spec, "people")
    meta = _spec_field(spec, "meta")
    if not people or meta is None:
        return None
    years = []
    for person in people:
        if not _spec_field(person, "jobs"):
            continue
        birth = _spec_field(person, "birth")
        if birth is not None:
            birth_year, birth_month = (int(part) for part in birth.split("-"))
        else:
            birth_year, birth_month = _spec_field(meta, "start_year") - _spec_field(person, "age"), 1
        months = birth_year * 12 + (birth_month - 1) + round(_spec_field(person, "retirement_age") * 12)
        years.append(months // 12)
    return max(years) if years else None


def summarize(result: "RunResult", *, yearly: bool = True) -> dict[str, Any]:
    """A JSON-ready summary of a run: span, seed, final-year net worth and balances, run totals,
    shortfall years, conservation status (checked in nominal dollars), the net-worth peak and the
    lowest-cash year (each in nominal and start-year dollars, :func:`extremes`) and (with ``yearly``)
    the key columns per year. ``Taxes`` is the income tax and payroll contributions of every country, also where the
    model frame's column of that name is the U.S. part of them."""
    frame = result.model_frame
    spec = result.spec
    name = None
    if spec is not None:
        meta = getattr(spec, "meta", None)
        name = getattr(meta, "name", None) if meta is not None else (spec.get("meta") or {}).get("name")
    summary: dict[str, Any] = {
        "household": name,
        "seed": result.seed,
        "dollars": "real" if result.real else "nominal",
        "years": [result.years[0], result.years[-1]] if result.years else [],
    }
    _name_currency(summary, result._reporting_currency())
    start = _spec_start(spec)
    if start is not None and not start.endswith("-01"):
        summary["start"] = start  # a part first year: the run starts in this month
    monthly = result.monthly_frame
    if monthly is not None:
        summary["months"] = len(monthly)
    if frame is None or frame.empty:
        return summary
    frame = _with_all_taxes(frame)
    last = frame.iloc[-1]
    summary["final_year"] = int(last["Year"])
    summary["final_net_worth"] = _number(last.get("Net Worth"))
    summary["final_balances"] = {c: _number(last[c]) for c in _balance_columns(frame) if _number(last[c]) != 0}
    summary["totals"] = {
        c: _number(frame[c].sum()) for c in ("Income", "Taxes", "Spending", "Housing", "Interest Paid") if c in frame
    }
    summary["shortfall_years"] = shortfall_years(result)
    failures = [record.year for record in result.conservation() if not record.ok()]
    summary["conservation_failures"] = failures
    summary.update(extremes(result))
    if yearly:
        columns = [c for c in SUMMARY_COLUMNS if c in frame.columns]
        summary["yearly"] = [
            {c: (int(row[c]) if c == "Year" else round(_number(row[c]), 2)) for c in columns}
            for _, row in frame[columns].iterrows()
        ]
    return summary


# --------------------------------------------------------------------------------------------------
# Changes (JSON merge patch + path assignments)
# --------------------------------------------------------------------------------------------------


def _find_item(items: list, key: Any, what: str) -> int:
    if isinstance(key, int) or (isinstance(key, str) and key.lstrip("-").isdigit()):
        index = int(key)
        if -len(items) <= index < len(items):
            return index % len(items)
        raise InputError(f"{what}: index {index} out of range ({len(items)} item(s))")
    for index, item in enumerate(items):
        if isinstance(item, Mapping) and _item_name(item) == key:
            return index
    ids = [name for item in items if isinstance(item, Mapping) and (name := _item_name(item))]
    raise InputError(f"{what}: no item with id {key!r} (ids: {', '.join(map(str, ids)) or 'none'})")


def _item_name(item: Mapping) -> Any:
    """What a change path calls a list item: its ``id``, or the ``program`` of a ``public_pensions`` entry, or the
    ``person`` of an ``estimated_payments`` or ``relationships.widowed`` one (which have one a person)."""
    if item.get("id"):
        return item["id"]
    if "action" in item or "election" in item:
        return None
    return item.get("program") or item.get("person")


def merge_patch(target: Any, patch: Any, *, where: str = "") -> Any:
    """Apply a JSON merge patch (RFC 7386) to ``target`` and return the result (inputs untouched).

    Objects merge key by key, ``null`` deletes a key, anything else replaces. Two extensions for
    the spec's lists, which RFC 7386 can only replace whole:

    * ``key+: [items]`` (a key ending in ``+``) appends the items to the list ``key``;
    * an object patched onto a list patches list items by ``id`` (or by integer index):
      ``people: {sam: {retirement_age: 62}}``; ``null`` removes that item.
    """
    if not isinstance(patch, Mapping):
        return copy.deepcopy(patch)
    if isinstance(target, list):
        items = copy.deepcopy(target)
        removals = []
        for key, value in patch.items():
            index = _find_item(items, key, where or "list")
            if value is None:
                removals.append(index)
            else:
                items[index] = merge_patch(items[index], value, where=f"{where}[{key}]")
        return [item for i, item in enumerate(items) if i not in removals]
    result = copy.deepcopy(dict(target)) if isinstance(target, Mapping) else {}
    for key, value in patch.items():
        if isinstance(key, str) and key.endswith("+"):
            name = key[:-1]
            existing = result.get(name) or []
            if not isinstance(existing, list):
                raise InputError(f"{where}.{name}: '+' appends to a list, but the value is not a list")
            additions = value if isinstance(value, list) else [value]
            result[name] = existing + copy.deepcopy(additions)
        elif value is None:
            result.pop(key, None)
        else:
            result[key] = merge_patch(result.get(key), value, where=f"{where}.{key}" if where else str(key))
    return result


_PATH_TOKEN = re.compile(r"([^.\[\]]+)|\[([^\]]*)\]")


def _path_tokens(path: str) -> list[tuple[str, bool]]:
    """``a.b[0][+].c`` -> [("a", False), ("b", False), ("0", True), ("+", True), ("c", False)]."""
    tokens = []
    position = 0
    for match in _PATH_TOKEN.finditer(path):
        if match.start() != position and path[position : match.start()] != ".":
            raise InputError(f"Cannot parse change path {path!r}")
        position = match.end()
        tokens.append((match.group(1), False) if match.group(1) is not None else (match.group(2), True))
    if not tokens or position != len(path):
        raise InputError(f"Cannot parse change path {path!r}")
    return tokens


def set_path(data: dict, path: str, value: Any) -> dict:
    """Return a copy of ``data`` with ``value`` assigned at ``path``.

    Paths are dotted keys with list selectors: ``meta.end_year``, ``people[0].age``,
    ``people[sam].retirement_age`` or ``people.sam.retirement_age`` (an item by ``id``),
    ``people[sam].public_pensions[social_security]`` (a public pension entry by ``program``),
    ``estimated_payments[sam]`` (an entry by its ``person``), and ``events[+]`` to append. Missing objects along the way are created.
    """
    data = copy.deepcopy(data)
    tokens = _path_tokens(path)
    node: Any = data
    for depth, (token, _) in enumerate(tokens):
        last = depth == len(tokens) - 1
        if isinstance(node, list):
            if token == "+":
                if not last:
                    node.append({})
                    node = node[-1]
                    continue
                node.append(value)
                return data
            index = _find_item(node, token, path)
            if last:
                node[index] = value
                return data
            node = node[index]
            continue
        if not isinstance(node, dict):
            raise InputError(f"{path}: cannot descend into a {type(node).__name__} at {token!r}")
        key: Any = int(token) if token.isdigit() and int(token) in node else token
        if last:
            node[key] = value
            return data
        if node.get(key) is None:
            next_token = tokens[depth + 1][0]
            node[key] = [] if next_token == "+" else {}
        node = node[key]
    return data


def parse_assignment(text: str) -> tuple[str, Any]:
    """``"path=value"`` -> (path, value), the value read as YAML (numbers, booleans, null, strings,
    and flow collections such as ``{action: retire, ...}``)."""
    import yaml

    from .spec.text import read_text

    if "=" not in text:
        raise InputError(f"Expected path=value, got {text!r}")
    path, raw = text.split("=", 1)
    try:
        value = read_text(raw, "yaml") if raw.strip() else ""
    except (yaml.YAMLError, ValueError) as error:
        raise InputError(f"Cannot read the value of {path!r}: {unreadable(error)}") from None
    return path.strip(), value


def _patches(change: "Change | None") -> list[Mapping]:
    """The merge patches of a change, in order."""
    return list(change) if isinstance(change, (list, tuple)) else [change] if change else []


def apply_change(
    spec: SpecLike, change: "Change | None" = None, *, sets: Iterable[str | tuple[str, Any]] = ()
) -> "HouseholdSpec":
    """``spec`` with a merge patch (:func:`merge_patch`; or a sequence of them, each applied to what the one before it
    left) and then ``sets`` (``"path=value"`` strings or ``(path, value)`` pairs, see :func:`set_path`) applied,
    re-validated."""
    from pydantic import ValidationError

    from .spec import HouseholdSpec, SpecValidationError, to_data
    from .spec.validate import _schema_findings

    data = to_data(load_spec(spec))
    for patch in _patches(change):
        if not isinstance(patch, Mapping):
            raise InputError("A change must be a mapping (a JSON merge patch)")
        _check_nesting(patch, "the change")
        data = merge_patch(data, patch)
    for item in sets:
        path, value = parse_assignment(item) if isinstance(item, str) else item
        data = set_path(data, path, value)
        _check_nesting(data, path)
    try:
        return HouseholdSpec.model_validate(data)
    except ValidationError as error:
        raise SpecValidationError(_schema_findings(error)) from None


def load_change(path: "str | os.PathLike") -> dict:
    """Read a change file (YAML or JSON merge patch)."""
    path = Path(path)
    data = _read_data(path, "change")
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise InputError(f"{path}: a change file must hold a mapping (a JSON merge patch)")
    return dict(data)


# --------------------------------------------------------------------------------------------------
# Monte Carlo
# --------------------------------------------------------------------------------------------------


class _SpecModelFactory:
    """Picklable ``factory(seed) -> LifeModel`` for :class:`~life_model.montecarlo.MonteCarlo`. Under
    ``checks="strict"`` every trial runs the invariant checker too (a violation fails the study)."""

    def __init__(self, spec: "HouseholdSpec", checks: Checks = "warn"):
        self.spec = spec
        self.checks = checks

    def __call__(self, seed: int):
        from .spec import build_model

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(self.spec, seed=seed, check=False)
        if self.checks == "strict":
            model.checks = "strict"
        return model


def _with_default_country(spec: "HouseholdSpec") -> "HouseholdSpec":
    """``spec`` with its household default country written into ``meta.default_country``, so a trial built in a worker
    process (which starts from the registry's own default) builds the same household as one built here."""
    from .spec.residence import household_default

    code = household_default(spec.meta)
    if spec.meta.default_country == code:
        return spec
    return spec.model_copy(update={"meta": spec.meta.model_copy(update={"default_country": code})})


def run_montecarlo(
    spec: SpecLike,
    *,
    n: int = 1000,
    seed: int | None = None,
    workers: int | None = None,
    years: int | None = None,
    end_year: int | None = None,
    scenario: str | None = None,
    checks: Checks = "warn",
    real_terms: bool = False,
    real_dollars: bool = False,
    stop: "StopSignal | None" = None,
) -> "MonteCarloResult":
    """Run ``n`` trials of ``spec`` (validated once) that differ only in their seeds; events are
    kept so :func:`montecarlo_summary` can report the success rate. Trials only differ when the spec
    has random draws: ``economy.mode: stochastic`` (or ``scenario="stochastic"``), stochastic
    mortality, or long-term-care need. ``real_terms`` (alias ``real_dollars``) deflates every trial by its own
    realized inflation (``MonteCarloResult.real_terms()``). ``checks="strict"`` also runs the invariant
    checker in every trial (``InvariantError`` at the first violation). Setting ``stop`` (a ``threading.Event``) from
    another thread ends the study early with :class:`~life_model.montecarlo.StudyStopped`."""
    from .montecarlo import MonteCarlo
    from .spec.builder import reporting_currency_of

    if n < 1:
        raise InputError(f"a study needs at least 1 trial, got {n}")
    _check_workers(workers)
    _check_seed(seed)
    spec = prepare_spec(spec, years=years, end_year=end_year, scenario=scenario)
    build(spec, checks=checks, collect_data=False)  # validate once, up front
    spec = _with_default_country(spec)
    factory = _SpecModelFactory(spec, checks)
    result = MonteCarlo(factory, n=n, seed=seed, workers=workers, keep_events=True, stop=stop).run()
    #: The currency the trials report in (``montecarlo_summary`` names it when it is not the default).
    result.reporting_currency = reporting_currency_of(spec.meta)
    return result.real_terms() if real_terms or real_dollars else result


def montecarlo_summary(result: "MonteCarloResult", *, percentiles: Sequence[float] = (10, 50, 90)) -> dict:
    """Success rate (share of trials with no shortfall year), final-year net worth percentiles (keys ``p10``,
    ``p2.5``, ...) and whether the trials differed at all."""
    import numpy as np

    from .montecarlo import percentile_label

    final = np.array([_number(frame["Net Worth"].iloc[-1]) for frame in result.frames])
    if result.events is not None:
        successes = sum(1 for events in result.events if not (events["kind"] == SHORTFALL_KIND).any())
    else:
        successes = sum(1 for value in final if value > 0)
    summary = {
        "trials": result.num_trials,
        "dollars": "real" if result.real else "nominal",
        "years": [result.years[0], result.years[-1]],
        "success_rate": successes / result.num_trials,
        "success_definition": "share of trials in which the household never carried unpaid bills as new debt",
        "final_net_worth": {percentile_label(p): float(np.percentile(final, p)) for p in percentiles},
        "trials_differ": bool(final.size > 1 and np.ptp(final) > 0),
    }
    _name_currency(summary, result.reporting_currency)
    return summary


def _name_currency(summary: dict[str, Any], code: str | None) -> None:
    """Add ``summary["currency"]`` when the run reports in another currency than the default country's (so a U.S.
    summary keeps its shape); the CLI formats the summary's money in it."""
    from .countries import default_country, get_country

    if code is not None and code != get_country(default_country()).currency.code:
        summary["currency"] = code


# --------------------------------------------------------------------------------------------------
# Compare
# --------------------------------------------------------------------------------------------------


@dataclass
class Comparison:
    """A base run and a changed run of the same household, with their deltas (changed - base)."""

    base_spec: "HouseholdSpec"
    changed_spec: "HouseholdSpec"
    base: "RunResult"
    changed: "RunResult"
    deltas: dict[str, Any]
    montecarlo: dict[str, Any] | None = None
    #: What changed: ``{"patch": merge patch (a list of several) or None, "sets": ["path=value", ...]}``.
    changes: dict[str, Any] = field(default_factory=dict)

    @property
    def note(self) -> str | None:
        """That the change does nothing, when both runs, and both sets of Monte Carlo trials, are the same."""
        if not self.base.model_frame.equals(self.changed.model_frame):
            return None
        if self.montecarlo is not None and self.montecarlo["base"] != self.montecarlo["changed"]:
            return None
        if self.base_spec == self.changed_spec:
            return "the change leaves the household as it was"
        return "the change makes no difference in these years"

    def to_dict(self, *, yearly: bool = False) -> dict[str, Any]:
        """JSON-ready: both summaries (with their yearly rows when ``yearly``; ``life-model compare --json``
        includes them), the deltas, the Monte Carlo block and, when the change does nothing, a ``note`` that says so."""
        return {
            "seed": self.base.seed,
            "changes": copy.deepcopy(self.changes),
            "base": summarize(self.base, yearly=yearly),
            "changed": summarize(self.changed, yearly=yearly),
            "deltas": self.deltas,
            "montecarlo": self.montecarlo,
            **({"note": self.note} if self.note else {}),
        }


def _deltas(base: dict, changed: dict, one_sided: "set[str] | frozenset[str]" = frozenset()) -> dict[str, Any]:
    """The differences of two summaries. A balance that is 0 in one run is left out of its summary, and counts as 0;
    ``one_sided`` names the columns only one run's frame has, which have no difference."""
    balances = sorted((set(base.get("final_balances", {})) | set(changed.get("final_balances", {}))) - one_sided)
    taxes = [summary.get("totals", {}).get("Taxes") for summary in (base, changed)]
    return {
        "final_net_worth": changed.get("final_net_worth", 0.0) - base.get("final_net_worth", 0.0),
        "total_taxes": None if None in taxes else taxes[1] - taxes[0],
        "final_balances": {
            column: changed.get("final_balances", {}).get(column, 0.0) - base.get("final_balances", {}).get(column, 0.0)
            for column in balances
        },
        "shortfall_years": len(changed.get("shortfall_years", [])) - len(base.get("shortfall_years", [])),
        **{
            key: {
                dollars: changed[key][dollars]["amount"] - base[key][dollars]["amount"]
                for dollars in ("nominal", "real")
            }
            for key in ("net_worth_peak", "lowest_cash", "lowest_cash_retired")
            if key in base and key in changed
        },
    }


def compare(
    spec: SpecLike,
    change: "Change | None" = None,
    *,
    sets: Iterable[str | tuple[str, Any]] = (),
    seed: int | None = None,
    years: int | None = None,
    end_year: int | None = None,
    scenario: str | None = None,
    real_terms: bool = False,
    checks: Checks = "warn",
    montecarlo: int = 0,
    workers: int | None = None,
    real_dollars: bool = False,
    stop: "StopSignal | None" = None,
) -> Comparison:
    """Run ``spec`` and ``spec`` with a change, and report the differences.

    Args:
        spec: The base household (anything :func:`load_spec` accepts).
        change: A JSON merge patch applied to the spec (:func:`merge_patch`, with the ``key+``
            append and patch-by-id extensions), or a sequence of them, applied in order.
        sets: ``"path=value"`` assignments applied after the patch (:func:`set_path`).
        montecarlo: With ``N > 0``, also run ``N`` paired trials of each (same master seed) and
            report both success rates and their difference.
        stop: Ends the Monte Carlo trials early (as for :func:`run_montecarlo`).
        Other arguments: as for :func:`run`, applied to both runs.

    Returns:
        :class:`Comparison`; ``deltas`` holds the change in final-year net worth, total taxes over
        the run, final-year balances, the number of shortfall years, and the net-worth peak and lowest
        cash (nominal and start-year dollars; each run's own peak / lowest year).
    """
    base_spec = prepare_spec(spec, years=years, end_year=end_year, scenario=scenario)
    sets = list(sets)
    if not change and not sets:
        raise InputError("compare needs a change (a merge patch or at least one path=value)")
    if montecarlo < 0:
        raise InputError(f"montecarlo must be 0 or more trials, got {montecarlo}")
    _check_workers(workers)
    _check_seed(seed)
    changed_spec = apply_change(base_spec, change, sets=sets)
    changed_spec = prepare_spec(changed_spec)
    if seed is None:
        seed = base_spec.meta.seed
    if seed is None:
        # Both runs must share their random draws, so an unseeded spec gets one seed for both.
        seed = secrets.randbelow(2**31)
    real_terms = real_terms or real_dollars
    base = run(base_spec, seed=seed, real_terms=real_terms, checks=checks)
    changed = run(changed_spec, seed=seed, real_terms=real_terms, checks=checks)
    one_sided = set(base.model_frame) ^ set(changed.model_frame)
    deltas = _deltas(summarize(base, yearly=False), summarize(changed, yearly=False), one_sided)
    patches = [copy.deepcopy(dict(patch)) for patch in _patches(change)]
    described = {
        "patch": patches if len(patches) > 1 else patches[0] if patches else None,
        "sets": [s if isinstance(s, str) else f"{s[0]}={s[1]!r}" for s in sets],
    }
    mc = None
    if montecarlo:
        mc_seed = seed
        mc_kwargs = {
            "n": montecarlo,
            "seed": mc_seed,
            "workers": workers,
            "checks": checks,
            "real_terms": real_terms,
            "stop": stop,
        }
        mc_base = montecarlo_summary(run_montecarlo(base_spec, **mc_kwargs))
        mc_changed = montecarlo_summary(run_montecarlo(changed_spec, **mc_kwargs))
        mc = {
            "base": mc_base,
            "changed": mc_changed,
            "success_rate_delta": mc_changed["success_rate"] - mc_base["success_rate"],
        }
    return Comparison(base_spec, changed_spec, base, changed, deltas, mc, described)


# --------------------------------------------------------------------------------------------------
# Reconcile (a simulated year against actual records)
# --------------------------------------------------------------------------------------------------


def load_actuals(source: Any, year: int | None = None) -> "dict[int, Any]":
    """Actual records from a path (YAML/JSON), YAML/JSON text, a mapping or an ``ActualRecords``:
    ``{year: records}``, a spec-like mapping with an ``actuals`` key, or one year's records (then
    ``year`` says which)."""
    from pydantic import ValidationError

    from .spec import SpecValidationError
    from .spec.actuals import ActualRecords
    from .spec.validate import _schema_findings

    if isinstance(source, ActualRecords):
        if year is None:
            raise InputError("one year's actual records need a year")
        return {year: source}
    if isinstance(source, str) and _looks_like_text(source):
        source = _read_data(source, "the actual records")
    elif isinstance(source, (str, os.PathLike)):
        source = _read_data(Path(source), "actuals")
    if isinstance(source, Mapping):
        source = source.get("actuals", source)
    if not isinstance(source, Mapping):
        raise InputError("actual records must be a mapping")
    _check_nesting(source, "the actual records")
    data = dict(source)
    try:
        if data and all(str(key).isdigit() for key in data):
            return {int(key): ActualRecords.model_validate(value) for key, value in data.items()}
        if year is None:
            raise InputError("the actuals hold one year's records: pass the year")
        return {year: ActualRecords.model_validate(data)}
    except ValidationError as error:
        raise SpecValidationError(_schema_findings(error)) from None


def reconcile(
    spec: SpecLike,
    year: int,
    *,
    actuals: Any = None,
    seed: int | None = None,
    scenario: str | None = None,
    checks: Checks = "warn",
):
    """Compare a simulated year with the household's actual records (filed return, forms, statements).

    Args:
        spec: The household (anything :func:`load_spec` accepts), described as of the start of
            ``meta.start_year`` (start it in ``year`` for the cleanest comparison).
        year: The tax year to reconcile; the run ends there.
        actuals: Records to use instead of ``spec.actuals[year]``: a path, YAML/JSON text, a
            mapping or an ``ActualRecords`` (see :func:`load_actuals`).
        seed, scenario, checks: As for :func:`run` (``checks`` validates the spec and runs the
            invariant checker over the simulated years).

    Returns:
        The report of the reconciler (``Country.reconciler``) of the country whose tax documents the records
        hold (the household's default country when they hold none): the U.S. pack's
        :class:`~life_model.countries.us.reconcile.reconciliation.ReconciliationReport` (``to_markdown()``,
        ``to_dict()``).

    Raises:
        MissingRecordsError: Neither ``actuals`` nor the spec has records of ``year``.
        UnsupportedJurisdictionError: The household involves a country whose pack does not reconcile (checked before the
            records are read).
    """
    from .countries import get_country
    from .spec.residence import household_default, records_countries
    from .tools import require_tool

    if checks not in CHECK_MODES:
        raise InputError(f"checks must be one of {CHECK_MODES}, got {checks!r}")
    spec = prepare_spec(spec, scenario=scenario)
    require_tool("reconcile", spec)
    if year < spec.meta.start_year:
        raise InputError(
            f"Year {year} is before the spec's start_year {spec.meta.start_year}; describe the household as of "
            f"the start of {year} to reconcile it"
        )
    records = load_actuals(actuals, year).get(year) if actuals is not None else (spec.actuals or {}).get(year)
    if records is None:
        raise MissingRecordsError(year)
    if checks == "strict":
        from .spec import WARNING, SpecValidationError, validate_spec

        strict = [f for f in validate_spec(spec, include_assumptions=True) if f.level == WARNING]
        if strict:
            raise SpecValidationError(strict)
    owners = records_countries(records) or [household_default(spec.meta)]
    if len(owners) > 1:
        raise InputError(
            f"the {year} records hold documents of several countries ({', '.join(owners)}): reconcile one country's "
            "at a time (pass its records as actuals)"
        )
    reconciler = get_country(owners[0]).reconciler
    if reconciler is None:
        raise InputError(f"the {owners[0]} country pack does not reconcile a year with filed records")
    return reconciler(spec, year, actuals=records, seed=seed, checks=checks)


def finding_dict(finding: "Finding") -> dict[str, Any]:
    """A validator finding as a JSON-ready dict."""
    return asdict(finding)
