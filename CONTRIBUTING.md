# Contributing to life-model

Thanks for your interest in improving life-model! This guide covers the local
development setup and the tox targets used by CI.

## Development setup

life-model uses a `src/` layout and requires **Python 3.12+**. Create a virtual
environment and install the package with its dev dependencies:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e . -r requirements.txt -r requirements-dev.txt
```

The financial config ships inside the package and is loaded with
`importlib.resources`, so the package works from any directory; run pytest from
the repo root anyway, since the generated-docs tests read `docs/`.

[AGENTS.md](AGENTS.md) summarizes the architecture, conventions and known
landmines; read it before a substantial change.

Install the pre-commit hooks once per clone so lint/format run automatically:

```bash
pip install pre-commit
pre-commit install
```

## Running checks

We use [tox](https://tox.wiki) as the local and CI runner. Common targets:

| Command | What it does |
| --- | --- |
| `tox` | Unit tests on the current Python (`py312`–`py314`), excludes notebooks |
| `tox -e lint` | `ruff check` + `ruff format --check` on `src`, `dashboard`, `deepqlearning` |
| `tox -e type` | `mypy` type check (lenient; non-blocking for now) |
| `tox -e notebooks` | Executes `ExampleSimulation.ipynb` end-to-end (slow) |
| `tox -e dashboard` | Solara dashboard tests |
| `tox -e deepqlearning` | Reinforcement-learning tests (installs torch) |
| `tox -e docs` | Builds the Sphinx HTML docs with warnings treated as errors |
| `tox -e slm` | Language-model adviser tests (stub model; no weights) |

CI also builds the wheel, installs it into a clean virtual environment and runs
the `life-model` console script end to end (`build-and-smoke`).

Some docs are generated from the code; regenerate them after changing their
sources (`make -C docs generated`, or the `scripts/generate_*.py`
scripts); tests fail while they are stale.

To run the fast unit suite directly:

```bash
pytest src/life_model/tests/ -m "not notebooks" --cov
```

## Filling in a country pack

A country pack lives in `src/life_model/countries/<cc>/` and plugs into the engine through the protocols in
[docs/countries.md](docs/countries.md). The Canadian pack (`countries/ca/`) has its structure in place (registered,
typed, wired into the spec, the validator, the docs and the golden runner) and its Canadian law is filled in one
*feature* at a time. This section is for whoever fills one in.

### What a feature is

`countries/ca/features.py` lists the features (`federal_tax`, `ontario_tax`, `payroll`, `rrsp`, `tfsa`, `cpp`, ...).
Each one says:

- **what it covers** (`covers`) and **what in a household needs it** (`needed_by`);
- **what it implements** (`methods`): the protocol methods and parts that raise `CountryFeatureMissing` until it is
  filled in. Each of those methods says so in its docstring, so `grep -n 'missing("tfsa")' -r src/life_model/countries/ca`
  finds every place a feature plugs in;
- **what data it adds** (`config_keys`): the sections of `CAConfigModel` (`countries/ca/config.py`) it fills, in
  `countries/ca/data/financial_defaults.yaml`;
- **its status**: `missing`, `partial` (with a `note` saying what is left) or `done`.

The validator works out which features a spec uses (`countries/ca/validate.py`) and refuses a household that needs a
`missing` one with `country_data_incomplete`, naming the feature; a `partial` one warns `country_data_partial`. The
status table in `docs/countries.md` is generated from the same list.

### Filling one in

1. Read the feature's `methods` and the docstrings of the code they name. Replace each `raise missing("<feature>")`
   with the rule. Read the year's values from `member.model.year_config_for("CA", year).this_year`.
2. Add the values to the YAML from **primary sources only**: the CRA (the T1 and provincial forms, T4127, the limits
   pages), Finance Canada, ESDC / Service Canada (CPP and OAS), the Ontario Ministry of Finance, Statistics Canada,
   the Bank of Canada and CMHC. Never a value from memory or a secondary site, and never a placeholder: leave a value
   out (and the feature `partial`) until it is published.
3. Stamp every section you touch with `# vintage: <year>, source: <document>`. `tax_years` is appended to, never
   overwritten: a new tax year is a new key.
4. Write the feature's tests next to the pack's (`src/life_model/tests/test_ca_pack.py` shows the style; dollar
   amounts in tests come from the data you added or from a worksheet, never from the engine's own output).
5. Add the goldens the feature unlocks (below).
6. Set the feature's `status` to `done` (or `partial` with a `note`), then regenerate the docs:
   `make -C docs generated` (or `python scripts/generate_country_status.py` and
   `python scripts/generate_household_spec_docs.py`).

A feature may rename or add spec fields and config fields within its own part; keep their descriptions current.
The yearly refresh of the Canadian data is in the `refresh-financial-data` skill (`.claude/skills/`), section
"Canada".

### Running only the Canadian tests

```bash
pytest src/life_model/tests/test_ca_pack.py
pytest src/life_model/tests/test_household_goldens.py -k Canadian
```

Run the whole suite before you open a pull request: the U.S. results must not move.

### Adding a golden

A Canadian golden is a directory `src/life_model/tests/goldens/households/ca_<case>_<year>/` with `spec.yaml`,
`expected.json` and `worksheet.md`, worked by hand from the forms on the CAD worksheet template
(`goldens/households/ca_worksheet_template.md`). The golden runner finds every `ca_*` directory and compares each
line of `expected.json` with the person's Canadian return. The goldens `README.md` in that directory has the format.

### Engine gaps

If filling in a feature seems to need a change outside `countries/ca/` (the engine, the spec schema, the builder,
another country's pack), that is an engine gap, not part of the feature: don't change the neutral code; open an
issue describing what the feature needs, and we fix the engine separately, keeping the U.S. results identical. The
known gaps are the expected failures in `TestEngineGaps` (`test_ca_pack.py`).

## Code style

- Line length is **120**. Formatting and linting are handled by
  [ruff](https://docs.astral.sh/ruff/); run `ruff format` and `ruff check --fix`
  (or just `pre-commit run --all-files`) before pushing.
- Notebook outputs are stripped by `nbstripout` on commit, so committed
  notebooks (including `ExampleSimulation.ipynb`) carry no cell outputs.

## Making changes

Write a failing test first for every bug fix, and don't change an existing
test's expected values to make a test pass unless that test was deliberately
pinning buggy or stale behavior. Money-flow changes should be validated with a
probe simulation and conservation checks, not just a green suite.

## Releasing

Versions are derived from git tags by `setuptools-scm`. Publishing is triggered
by manually dispatching the `Publish` workflows from a `vX.Y.Z` tag; the build
is validated (metadata, wheel contents, smoke install) before upload.
