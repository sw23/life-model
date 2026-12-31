# Command line, Python functions and MCP server

Three thin layers over the same functions drive the simulator from a
[household spec](household-spec.md): the `life-model` command line, the `life_model.run` /
`validate` / `explain` / `compare` Python functions, and an optional MCP server for Claude Code,
Claude Desktop and other MCP clients. None of them contains simulation logic; they load the spec,
build it with `life_model.spec.build_model`, run it and read the
[`RunResult`](outputs.md).

## Command line

`pip install life-model` installs the `life-model` console script; `python -m life_model` is the
same program. `life-model --version` prints the version; `life-model COMMAND --help` lists a
command's flags.

```bash
life-model examples --copy married_homeowners h.yaml
life-model validate h.yaml
life-model run h.yaml --out out --format json
life-model explain h.yaml --year 2035
life-model reconcile h.yaml --year 2025 --actuals my-models/2025-actuals.yaml
life-model compare h.yaml --set 'people[john].retirement_age=58'
life-model montecarlo h.yaml --scenario stochastic --n 1000 --seed 7 --out mc
life-model migrate h.yaml --write
```

### Common flags

Every command that runs a household takes the spec as a positional `SPEC` path (`.yaml`, `.yml`
or `.json`) or `--example NAME` (a shipped synthetic example), plus:

| Flag | Meaning |
|---|---|
| `--seed N` | Random seed; overrides `meta.seed`. An unseeded run draws a seed and reports it. |
| `--years N` | Number of simulated calendar years: `end_year = start_year + N - 1` (a spec whose `meta.start` is mid-year counts its part first year as one). |
| `--end-year Y` | Last simulated year (inclusive); overrides `meta.end_year`. Exclusive with `--years`. |
| `--scenario NAME` | A named scenario (`life-model examples` lists them), replacing `meta.scenario`. `stochastic` draws random returns and inflation each year. |
| `--checks strict\|warn\|off` | `warn` (default): validator errors fail; validator warnings, invariant violations (the checker in `life_model.invariants`, run at each year end: yearly and monthly conservation, no negative month-end balances, contribution limits, RMDs, FICA, ...; see [reconciliation.md](reconciliation.md)) and a failed money-conservation check are reported. `strict`: those fail too, with exit code 2 for validator warnings and 1 for an invariant or conservation failure, with or without `--real-terms` (on `montecarlo` every trial runs the invariant checker). Warnings whose code is in `meta.accepted_warnings` are kept on purpose and do not fail. `off`: skip the validator (fields the engine does not support are still rejected) and every check. |
| `--real-terms` (alias `--real-dollars`) | Report money in start-year terms (`RunResult.real_terms()`; on `montecarlo` each trial by its own inflation). The conservation check always runs on nominal money, so it gives the same answer either way. |
| `--json` | Print exactly one JSON object to stdout (every command, see below). |

Summaries are in the household's reporting currency. A household that reports in another currency than the
U.S. dollar (`meta.reporting_currency: CAD`) also gets a `currency` key in its `--json` summary, and the text
formats its money in that currency (`CA$1,234`); a U.S. summary has no `currency` key.

Seeds are 0 or more, `--workers` is at least 1, and the last year may not be before the first: anything else is
invalid input (exit code 2), like a spec, change or records file that is not valid YAML or JSON, or that gives a key
twice in one place (only the last would count). The message for such a file gives the line.

### `run`

`life-model run SPEC [--out DIR] [--format json|csv|parquet] [--collect year|month]`

Builds and runs the household and prints the key columns per year (Year, Income, Taxes, Spending,
Housing, Bank Balance, Debt, Net Worth; `Taxes` is the income tax and payroll contributions of every country, which
the model frame of a household outside the U.S. has as `Income Tax` and `Payroll Contributions`) and a summary: the span (`2026-05 to 2030-12` when
`meta.start` is mid-year; `start` in the JSON summary), final net worth, run totals, the net-worth
peak and the lowest year-end cash (each in nominal and start-year money, named by the reporting currency's
unit, "dollars" or its code, and the lowest cash after
the last worker reaches `retirement_age`: `net_worth_peak`, `lowest_cash`, `lowest_cash_retired`),
the years with unpaid bills (`shortfall years ...: none` when there are none) and the conservation
line (`conservation check: passed in every year`, or the years that failed, a model bug to report). `--collect month` also
collects a row per month end (`RunResult.monthly_frame`: `Year`, `Month` and the model columns, flows
for the year to date; `months` in the JSON summary), written as `monthly_frame` in `result.json` or
`monthly.csv` / `monthly.parquet`. `--collect-positions` adds signed month-end balances by account
and owner as `monthly_positions` in JSON or `monthly_positions.csv` / `monthly_positions.parquet`.
`--out DIR` writes
the whole result: `--format json` (default) writes `DIR/result.json` (one document: seed,
deflators, the spec, every tax return, the model and agent frames, the ledger, the events and the
balance sheets); `csv` writes `model.csv`, `agents.csv`, `ledger.csv`, `events.csv`,
`balance_sheets.csv`, `monthly_balance_sheets.csv`, `tax_returns.csv` and `meta.json`; `parquet` writes the same tables as
Parquet (needs `pip install 'life-model[parquet]'`; `RunResult.load(DIR)` reads it back). See
[outputs.md](outputs.md) for every column. The `wrote:` line (`files` in the JSON payload) lists the files this run
wrote. `--out` refuses a directory inside `src/` or inside the
installed package: outputs describe a household and belong in a git-ignored place such as
`my-models/`. It also refuses a path that is a file or cannot be written. All of this is checked before the household
runs.

### `validate`

`life-model validate SPEC [--scenario NAME]`

Prints every finding as `[level] path: message Fix: ...` (or `no findings`) and exits 2 when any
finding is an error. Warnings the spec keeps on purpose (`meta.accepted_warnings: [code, ...]`, or `code@path` for one place) are
left out and noted on a last line (`accepted` in the JSON payload); errors cannot be accepted. The
assumption warnings (a costly default left in place: `default_child_costs`, `no_health_coverage`,
`cash_not_invested`, `ss_estimate_assumes_work`, `child_birth_month_assumed`) come from these
functions and the command line; the lower-level `life_model.spec.validate_spec` returns them only
with `include_assumptions=True`. Schema errors (unknown keys, wrong types), validator errors (an unknown state,
an event before the start year, a field the engine cannot simulate yet) and warnings (0% spending
growth, a rate that looks like a fraction) all come back with a stable `code`.

### `explain`

`life-model explain SPEC --year Y`

Runs the household and prints the markdown account of year `Y`: income by source, growth, bills by category (money in
another currency than the reporting one converted at the rate of its month; money the household converts between its own
accounts is not a bill, and the spread that costs is), how they were paid (every forced sale and
pre-tax withdrawal and its cause, and the 529 and HSA withdrawals that paid college and medical costs), savings moves
(each with its target account), each tax return line by line, the change in net worth, and the year's events
(`RunResult.explain`). A year outside the run exits 2.

### `reconcile`

`life-model reconcile SPEC --year Y [--actuals FILE]`

Reconciliation compares U.S. forms, so it refuses a household in another jurisdiction (any residence, citizenship
or item outside the U.S.) with one line that names it, and exit code 2 (`UnsupportedJurisdictionError` in Python;
`life_model.supported_tools` says what a household's countries support). It checks this before it reads any records.

Runs the household through year `Y` and compares the year with the household's real documents:
the filed Form 1040 and schedule lines (by that year's line numbers), W-2 and 1099 boxes, paystub
amounts, the state return and year-end statement balances. The records come from the spec's
`actuals` block or from `--actuals FILE` (YAML/JSON: `{2025: records}`, or one year's records).
Every line shows simulated vs actual, the difference, a status (`green` within rounding, `yellow`,
`red`, `not_modeled` for lines the engine has no equivalent for, such as withholding) and the
likely cause of a difference (`missing_income_source`, `input_difference`, `unmodeled_credit`,
`unmodeled_deduction`, `unit_mismatch`, `timing`, `missing_input`, `propagated`). Describe the
household as of January 1 of `Y` (`meta.start_year: Y`) for the cleanest comparison (a `meta.start`
inside `Y` reconciles a part year: only the simulated months, as the report notes); a year before
`meta.start_year` exits 2, and `--years`/`--end-year` do not apply. `--json` returns the report as
`report` (`counts`, `lines`, `notes`). See [reconciliation.md](reconciliation.md).

### `compare`

`life-model compare SPEC (--change FILE | --set PATH=VALUE)... [--montecarlo N] [--workers N]`

Runs the household as written and with a change, on the same seed, and prints the deltas
(changed minus base): final-year net worth, total taxes over the run (income tax and payroll contributions, in
every country), each final-year balance that both runs have a column for, the
number of shortfall years (always printed, `0 -> 0 (+0)` included), each run's net-worth peak and
lowest cash with their years (nominal and start-year dollars), and with `--montecarlo N` both success
rates over `N` paired trials and their difference (use `--scenario stochastic` so trials differ; `--workers N` sets the Monte Carlo
worker processes).

A change is a **JSON merge patch** ([RFC 7386](https://www.rfc-editor.org/rfc/rfc7386)) on the spec,
written in YAML or JSON, with two extensions for lists:

```yaml
# change.yaml
people:
  jane:                      # an object patched onto a list patches the item with id "jane"
    retirement_age: 62
    spending: {growth_pct: economy}
events+:                     # "key+" appends to the list "key"
  - id: kitchen
    at: {year: 2030}
    person: jane
    action: one_time_expense
    amount: 40000
```

`null` deletes a key (or, in the by-id form, the list item); anything else replaces. `--change`
may be repeated: each file is applied to what the one before it left (`changes.patch` in the JSON payload is then the
list of patches). A change that makes no difference, to the runs or to the Monte Carlo trials, is reported
on a `note:` line (`note` in the payload). `--set PATH=VALUE` assigns one value after the patches:
the path is dotted keys with list selectors (`people[0].age`, `people[jane].age` or
`people.jane.age` for the item with that id, `events[+]` to append), and the value is read as YAML
(`62`, `economy`, `null`, `'{action: retire, ...}'`). Examples:
`--set 'people[jane].accounts[0].balance=25000'`, `--set meta.end_year=2060`,
`--set 'events[+]={id: early, at: {year: 2030}, person: john, action: retire}'`.

### `montecarlo`

`life-model montecarlo SPEC [--n 1000] [--seed N] [--workers N] [--real-terms] [--out DIR] [--format auto|parquet|csv]`

Runs `--n` trials (default 1000; `--workers N` worker processes, automatic by default, `1` runs
them in this process) that differ only in their seeds (per-trial seeds derive from `--seed`, so a study is
reproducible) and prints the success rate (the share of trials in which the household never carried
unpaid bills as new debt) and the 10th/50th/90th percentile of final-year net worth. Trials only
differ when the household has random draws: a stochastic economy (`--scenario stochastic` or
`economy.mode: stochastic`), stochastic mortality or long-term-care need; otherwise the output says
every trial was identical. `--out DIR` writes every trial's yearly frame and events (`model.parquet`
/ `events.parquet` with `Trial` and `Seed` columns, or `.csv`) plus `meta.json` and `summary.json`. A trial's frame has
the columns of `run`'s. The worker processes end with the command, however it ends: Ctrl-C ends the study and them at once, in the middle of
their trials, and nothing is written.

### `migrate`

`life-model migrate FILE...` updates spec files of an earlier format to the one this version reads
([Migrating household specs](migrating-specs.md)). By default it lists what would change and writes nothing. `--write`
replaces each file and keeps the original as `FILE.bak`; `--output FILE` writes the result of one file elsewhere. Neither
replaces a file that is already there. Comments are kept. With `--json`, `files` has one row per file: `changes`
(`from`, `to`), `changed_defaults` (`field`, `was`, `now`: what the file leaves to a default that
changed, which can change its results), `comments_kept`, `findings` (schema errors the migration leaves) and `written`.

### `schema`

`life-model schema [SECTION | --index]`

Prints the household spec's JSON Schema: the input schema of every function and tool on this page. All of it is several
hundred thousand characters, so it can also be read in parts. `--index` lists the sections with a line for each, and `SECTION`
prints one:

- a field: `meta`, `economy`, `people`, `events`, or a field of a person that holds more than a plain value (`accounts`,
  `jobs`, `spending`);
- one kind of a list that has several, as `list.kind`: `accounts.roth_ira`, `events.retire`, `debts.car`,
  `insurance.ltc`; the kind alone will do when no other list has it (`retire`);
- a model by its name: `Person`, `Mortgage`, `Payroll`.

The name of a section may also start with its group in the index: `household.meta`, `people.jobs`, `parts.Mortgage`.

A section has `schema` (the JSON Schema of the field with the models it holds, or of the model: every field with its
description and unit, `x-unit`) and `refers_to`: the sections that its `$ref`s to other models are in, with a line for
each. An unknown name exits 2 and suggests the nearest ones. In Python: `life_model.spec.json_schema()`,
`schema_index()` and `schema_section(name)`.

### `examples`

`life-model examples` lists the shipped synthetic example specs (marking any that use a field the
engine cannot simulate yet) and the scenario names. `--show NAME` prints one; `--copy NAME DEST`
copies it to `DEST` (a file, or a directory to copy `NAME.yaml` into; `--force` overwrites).

### `mcp`

`life-model mcp` serves the tools below over MCP on stdio (needs `pip install 'life-model[mcp]'`).

### JSON output and exit codes

With `--json`, stdout is exactly one JSON object. Success:

```json
{"ok": true, "command": "run", "summary": {"...": "..."}, "files": [], "warnings": []}
```

Failure:

```json
{"ok": false, "command": "run",
 "error": {"kind": "validation", "message": "1 validation error(s)",
           "findings": [{"level": "error", "path": "people[0].residency[0].state", "message": "...",
                         "fix": "...", "code": "unknown_state"}]}}
```

| Exit code | Meaning | `error.kind` |
|---|---|---|
| 0 | Success | (none) |
| 2 | Invalid input: the spec fails the schema or the validator, an unknown example or scenario, a year outside the run, a last year before the first, a file that is not valid YAML or JSON, a bad change path, a refused or unwritable output path, a country `reconcile` does not support, bad flags | `validation` |
| 130 | Interrupted (Ctrl-C) | `interrupted` |
| 1 | Any other error while running | `runtime` |

Ctrl-C ends a command this way once it has started. In the first second or two, while Python is still importing the
package, it ends the process with a traceback and no JSON object, as the interrupt it is (a shell shows 130 there too).
One Ctrl-C is enough, also when it lands in a place where Python drops exceptions (a finalizer or the garbage collector):
a run, or a study in the command's own process, then stops before the next simulated month or, after the last one,
before it writes anything, and a study with worker processes stops within a fraction of a second. An error that ends a
command after a Ctrl-C is reported as the interrupt, because library code can raise one of its own in the interrupt's
place. A command started with interrupts ignored (a background job of a shell script) goes on ignoring them.

Payloads: `run` has `summary` (`household`, `seed`, `dollars`, `years`, `final_year`,
`final_net_worth`, `final_balances`, `totals`, `shortfall_years`, `conservation_failures`,
`net_worth_peak`, `lowest_cash`, `lowest_cash_retired`, `yearly`) and `files`; `validate` has
`valid`, `error_count`, `warning_count`, `findings` and `accepted`;
`explain` has `year` and `markdown`; `compare` has `seed`, `changes`, `base` and `changed`
summaries (each with its `yearly` rows), `deltas` (`total_taxes` is null, never 0, when a run has no tax column),
`montecarlo` and, when the change makes no difference, `note`; `montecarlo` has `summary` (`trials`, `dollars`, `years`,
`success_rate`, `success_definition`, `final_net_worth` percentiles, `trials_differ`) and `files`;
`schema` has `schema`, with a section also `section` and `refers_to`, and with `--index` only `sections` (a mapping of
each group's sections to their lines); `examples` has `examples` and `scenarios`. Every success also lists the
validator and engine `warnings` raised while running.

## Python functions

The same operations as one-call functions (`life_model/api.py`), for scripts and for LLM tool
definitions (whose input schema is `life_model.spec.json_schema()`):

```python
import life_model
from life_model import api

result = life_model.run("my-models/h.yaml", seed=1, years=30)  # RunResult
findings = life_model.validate("my-models/h.yaml")  # list[Finding]
print(life_model.explain(result, 2035))  # markdown
comparison = life_model.compare("my-models/h.yaml", {"people": {"jane": {"retirement_age": 62}}})
print(comparison.to_dict()["deltas"])
mc = api.run_montecarlo("my-models/h.yaml", n=500, scenario="stochastic", seed=7)
print(api.montecarlo_summary(mc)["success_rate"])
report = life_model.reconcile("my-models/h.yaml", 2025)  # ReconciliationReport
print(report.to_markdown())
print(api.schema("accounts.roth_ira")["schema"])  # one section of the spec's JSON Schema
```

A spec argument may be a `HouseholdSpec`, a dict, YAML/JSON text or a path. `run`, `explain`,
`compare` and `api.run_montecarlo` take `seed`, `years` or `end_year`, `scenario` and `checks` like
the command line (`run`, `compare` and `api.run_montecarlo` also `real_terms`, with `real_dollars` as its alias). Errors: `SpecValidationError`
(`.findings`) for an invalid spec, `api.InputError` for other bad input; both are `ValueError`s. `compare` and
`api.apply_change` take one merge patch or a list of them. `compare` and `api.run_montecarlo` also take `stop`, a
`threading.Event`: setting it from another thread ends the trials early with `montecarlo.StudyStopped`.
`api.summarize(result)`, `api.apply_change(spec, patch, sets=[...])`, `api.merge_patch` and
`api.set_path` are the building blocks the command line uses.

## MCP server

`life_model/mcp.py` exposes the functions as MCP tools over stdio, using the official MCP Python
SDK (the optional `mcp` extra):

```bash
pip install 'life-model[mcp]'
claude mcp add life-model -- life-model mcp       # Claude Code; or python -m life_model.mcp
```

| Tool | Does |
|---|---|
| `run_household` | Run a spec; returns the `run` summary and warnings. |
| `validate_household` | The validator's findings, `valid`, and `accepted_count`: how many warnings are left out because `meta.accepted_warnings` keeps them. |
| `compare_change` | Base vs changed run (`change` merge patch and/or `sets`), deltas, optional `montecarlo`. |
| `explain_year` | The markdown account of one year. |
| `reconcile_household` | A simulated year against the actual records (`actuals` / `actuals_path`, or the spec's). |
| `get_schema` | The household spec JSON Schema in parts (those of `life-model schema`, above): without arguments the index (`sections`), with `section` one of them, and with `section: "all"` the whole schema, several hundred thousand characters. |
| `list_examples` | The example specs (`include_spec` for their YAML) and the scenarios. |

Each tool takes the household as exactly one of `spec` (an object or YAML/JSON text), `spec_path`
(a file the server can read) or `example`, and returns an object with `ok`, mirroring `--json`. The other arguments are
those of the matching command, and each is described in the tool's schema. `real_terms` reports start-year money
(`real_dollars` is its alias).

**A failed call** has `ok: false` with `error.kind`, `error.message` and `findings`, and its result is marked `isError`,
so a client can tell without reading the body. A household that is not valid fails every tool that runs it. It does not
fail `validate_household`, whose answer it is: that call has `ok: true`, `valid: false` and the findings, also for a spec
that does not match the schema or is not YAML (a file that does not exist is a failure). An argument the tool does not
have, or one of the wrong type, is refused before the tool runs: `isError` with a message in plain text, not an object.

**Several calls, and long ones.** The tools run one at a time, so a call waits for the one before it; the server
answers pings meanwhile. `montecarlo` is at most 1,000 trials of each household, in at most 4 worker processes: use
`life-model compare` or `life-model montecarlo` for a larger study. When the client cancels a call or disconnects, its
Monte Carlo study ends once the trials that are running finish, usually a few seconds. A single run is not interrupted:
it finishes unread, and the next call waits for it. A cancelled call that was still waiting its turn does not run. The
server ends when the client disconnects, or at once on Ctrl-C or SIGTERM, and its worker processes with it.

**What the server can reach.** It runs as your user and reads any path you can read that a call names in `spec_path` or
`actuals_path`; it writes no files and uses no network. It is not a way to read other files: a file that is not a spec
is refused with an error, which can name the file's keys, and for text that is not YAML the line and column of the
problem and sometimes the word there, but not its lines. Register it only with a client you would trust with that.
