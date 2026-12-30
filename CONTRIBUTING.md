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
| `tox` | Unit tests on the current Python (`py312`–`py314`), excludes notebooks; `py314` also checks coverage |
| `tox -e lint` | `ruff check` + `ruff format --check` on `src/life_model` |
| `tox -e type` | `mypy` type check (lenient; non-blocking for now) |
| `tox -e notebooks` | Executes `ExampleSimulation.ipynb` end-to-end (slow) |
| `tox -e docs` | Builds the Sphinx HTML docs with warnings treated as errors |

CI also builds the wheel, installs it into a clean virtual environment and runs
the `life-model` console script end to end (`build-and-smoke`).

Some docs are generated from the code; regenerate them after changing their
sources (`make -C docs generated`, or the `scripts/generate_*.py`
scripts); tests fail while they are stale.

To run the fast unit suite directly:

```bash
pytest src/life_model/tests/ -m "not notebooks" -n auto         # one worker per core
pytest src/life_model/tests/ -m "not notebooks" -n auto --cov   # with coverage; much slower before Python 3.14
```

## Proposing a country

life-model is built to take more countries, and we would welcome a contributor who knows a country's tax and
benefits law and wants to take it end to end: its income tax, payroll contributions, registered accounts and public
pensions, with worksheets from that country's own forms. The United States is a country pack like any other, so a
new country needs no change outside its own directory, `src/life_model/countries/<cc>/` (plus its docs, an example
spec and its goldens).

- Start with "Adding a country" in [docs/countries.md](docs/countries.md#adding-a-country): the checklist, every
  `Country` slot, spec fragment slot and tax-system hook with its default, which systems are asked and in what
  currency, and the stub packs ZZ and ZY (`src/life_model/tests/stub_countries/`) as a worked example of each. The
  [support matrix](docs/countries.md#support-matrix) shows what each country supports today.
- Three rules catch most first attempts. Your tax system's `connections` connects a person only through a tie to
  your country (a residence, a citizenship, something situated there). Every amount a hook takes or returns is in
  your system's currency, except a part of an agent's own amount (a pension's tax-free part, in the pension's
  currency). And your config model extends `CountryConfigModel`, reading the shared sections from
  `model.base_config`: only the U.S. tree extends `BaseFinancialConfigModel`, and a second such pack is refused.
- The guards tell you when a pack is complete and self-contained: the neutral audit
  (`src/life_model/tests/test_neutral_audit.py`) fails if code outside the pack names it, and the acceptance tests
  (`src/life_model/tests/test_equal_footing.py`) check that a country runs with nothing from the U.S. and that every
  slot and hook a pack uses is one any pack can fill. The audit reads the source: it flags a pack import (a folded
  `import_module` or `__import__` too), a country or currency code (a folded `"U" + "S"` too), a read of a country's
  config (through `getattr` with a constant name or a plain alias of the model too) and, in its Tier B scan, a use of
  a pack's legacy spelling (`person.filing_status`); a name a neutral class defines itself is listed in
  `TIER_B_SHARED`, and the remaining allowed uses in `TIER_B_ALLOWLIST`, which only shrinks. It cannot see a name
  computed at run time, the model reached through a container, a parameter or another scope, a renamed `getattr`,
  or `exec`/`eval`, so reviewers check for those. Money in neutral text goes through `currency.format_money` (or
  `currency.format_amount`) in the amount's own currency, never a bare `$`.
- Open an issue first describing the country and its scope (the regions, the programs, what is left out), so we can
  agree on the features and their order. If the pack seems to need a change to the engine, that is an engine gap:
  describe it in the issue and we add the slot or hook, keeping the U.S. results identical.

Canada is the first country being filled in this way; the next section is the guide for it, and its steps apply to
any pack built feature by feature.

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

A feature may rename or add spec fields and config fields within its own part; keep their descriptions current. A
neutral spec field's description names its holder's currency ("in the person's currency (start-year terms)"), never
dollars; only a country's own fields name its currency.
The yearly refresh of the Canadian data is in the `refresh-financial-data` skill (`.claude/skills/`), section
"Canada".

### What the engine gives a feature

The neutral mechanisms a feature plugs into, so filling one in changes only `countries/ca/`:

- **Testing a part before its law is in.** `src/life_model/tests/ca_fill.py`'s `fill(case, *features, **parts)` marks
  features done for one test and swaps in parts (a `CATaxSystem` method of the feature's name, or `{method name:
  part}`); `MINIMAL_SPEC` and `MINIMAL_FEATURES` are the smallest household that runs. Its stub parts tax all income
  at a flat rate and are obviously not Canadian law.
- **Couples** (`federal_tax`). Everyone files their own return; `CATaxSystem.household_pass(units, year, inputs)` is
  asked before every question about a couple's returns (the settlement, the waterfall's sizing once per prospective
  draw, the tax still unpaid) whenever a married couple shares a payment unit, and its answer for each return is
  that return's `TaxInputs.household`. Without prospective draws it is asked once per change to the couple's income;
  a search (the `auto` pension split) should cache its own answer in `model.country_state("CA")` for the sizing
  questions.
- **Benefits** (`ccb`, `gst_credit`, `trillium`). `CATaxSystem.household_benefits(units, year, household)` is asked once per
  family (the payment unit and its children) after the year is settled, with every member's return, and returns
  `ScheduledPayment`s over the July-to-June benefit year; `benefit_recipient(payment, recipient, when)` is asked when
  each falls due (resident in Canada at the start of the month, and who is paid after a recipient's death). A July
  release is keyed under the tax year whose return determines it (the `refresh-financial-data` skill). A payment's amount
  cannot change once scheduled, so a marriage (`CAProfile.on_marriage`) and a death (`CATaxSystem.on_death`) replace the
  payments left (`countries/ca/benefits.py`, `refigure`).
- **Public pension income** (`cpp`, `oas`, `federal_tax`). Each benefit is one `SS_BENEFIT` entry whose `source` is
  the program (`ca_cpp`, `ca_oas`), whose `origin` is the claim and whose `gross` is the benefit received; its
  `amount` is the U.S. return's taxable share. Read `IncomeEntry.received` (the Canadian return's `CAIncome` already
  does). A Canadian payer's withholding goes through `CATaxSystem.withholds_at_payment` and `payment_withholding`
  (any model) and is recorded in CAD by `record_withholding`.
- **Income with a part each country excludes** (`federal_tax`, `housing`). An employer pension whose owner has an employee
  basis, and a home's gain when the systems exclude different parts of it, are booked at the gross with each taxing
  system's own part on the entry (`attributes["excluded"]`, by country). `received` is the gross;
  `IncomeEntry.taxable_for("CA")` is the gross less Canada's part, and `CATaxSystem.income` reads that for every such
  entry. Canada's part of a pension is what `CATaxSystem.pension_exclusion` gives (none by default, so the return taxes
  the gross); its part of a home's gain is the principal residence exemption and what is on the other owner's return.
- **The adjusted cost base** (`non_registered_acb`). Canada keeps its own basis (`keeps_basis`): every purchase,
  sale, gift and step-up of a resident's taxable account reaches `CATaxSystem.record_basis` as a `BasisChange` in
  values, routed to `profile("CA").acb_pools` (`ACBPools`, a `PoolBasis` per security across the person's accounts
  that name the same `security`). The return sets the engine's sale gains aside for the pools' (`gains`), and
  `capital_gain` reads the pools for a deemed disposition. A system is told only of the accounts of people it is
  connected to.
- **Rooms** (`rrsp`, `tfsa`, `fhsa`). Rooms close every year end whether or not an account is held, and a room model
  with `accrues_without_account` opens for every resident; `RoomState.highest_excess(month)` gives the monthly
  over-contribution base, and `withdrawals_reduce_excess` the TFSA's same-year rule. `RegisteredAccount.contribute(...,
  contributor=)`, the kind's `contributors` and `attribution` rules (the spousal RRSP), and `transfer_to` with the
  kind's `Transfer`s (an FHSA to an RRSP) cover the rest.
- **Fields on homes and jobs.** `housing[].canada` (`CanadaHome`) and `jobs[].canada` (`CanadaJob`) reach the built
  home or job (`countries.item_block(agent, "CA")`); a feature may add fields to them.
- **Per-run state** belongs in a person's profile or `model.country_state("CA")`, never on the pack's singletons.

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
issue describing what the feature needs, and we fix the engine separately, keeping the U.S. results identical.
`TestEngineGaps` (`test_ca_pack.py`) holds the mechanisms the features rely on; a gap found later is added there as an
expected failure until the engine closes it. The known limitations today:

- **Superficial losses across a year end.** A year is settled in December, so a loss followed by a repurchase in
  January cannot be denied in the year already settled (the rule works within a year).
- **The waterfall sizes a sale on the engine's lots**, not the ACB pools: the sale's tax on the return is the pools',
  but the amount drawn to pay a bill is figured with the engine's gain.
- **A joint account** is reported to the systems of either owner once; its ACB pool is the titled owner's.
- **Common-law partners** are entered as a marriage; there is no separate partner relationship.
- **The spec** has no event for a contribution by someone other than the owner (a spousal RRSP contribution) or for a
  transfer between registered accounts, except an FHSA's (`fhsa_transfer`): both exist in the engine
  (`contribute(..., contributor=)`, `transfer_to`) and need a spec event.
- **A RRIF withdrawal toward the year's minimum** has tax withheld when the owner asks for it: `pay_out` figures the
  withholding after the withdrawal has counted toward the minimum. The year's return is right either way.
- **An account that a December withdrawal empties** is sized at its whole balance, though tax is withheld from it: the next
  account then pays out more than was sized for, and the tax on that becomes a debt paid the next month. The year's
  returns and payments are right.
- **Cash checked at a closing** (`cash_funding`) asks for the land transfer tax without the home or the purchase, so
  Toronto's tax and a first-time buyer's refund are left out of the check (the purchase itself pays the right tax). A
  home's own `canada` block is delivered after the closing, so the municipality is read from the event's. Money from an
  FHSA or the Home Buyers' Plan is in the check when it is withdrawn before the purchase.
- **A registered account's country block** (`accounts[].canada`) is not written back by `spec_from_model`, so an FHSA's
  history and a Home Buyers' Plan balance from before the run are lost.
- **A child added while the run goes on** (`person.add_child`) is not reported to a country's record, so the benefits
  already scheduled do not count the child until the next July. A birth planned in the spec (`children[].birth_year` in a later
  year) is counted from the month after it.
- **A country's child cost bands** come with their costs: a pack that publishes the ages and no costs has to give costs of
  0. The Canadian pack refuses a child without entered costs itself, but the spec reference shows its bands at CA$0.
- **A home has one cost basis** (`Home.cost_basis`), which the first system taxing the buyer decides. For a U.S. citizen in
  Canada it is the price, so Canada's gain has the costs of buying in it.
- **A U.S. tax bill paid from Canadian dollars alone** (a U.S. citizen in Canada without an account in U.S. dollars) is taken
  from the bank converted, but its ledger entries carry the amount in U.S. dollars as if it were Canadian. A model counts as
  one with several currencies only once an account holds a second one.
- **An estate nobody inherits** has nobody to pay a death benefit to, so the CPP's is left out.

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

Publishing to PyPI also creates the GitHub release.

The [docs site](https://life-model.readthedocs.io/) is built by Read the Docs from
`.readthedocs.yaml`: `latest` follows `main`, and `stable` follows the newest release
tag (v0.6.0 and older tags have no `.readthedocs.yaml`, so they cannot be built).

The [web app](https://sw23.github.io/life-model/) ([web/](web/README.md)) is on GitHub
Pages, updated by each PyPI release. To update it between releases, or again after a
failed deploy, dispatch the `Web app` workflow from `main` or a release tag (v0.6.0 and
older tags cannot be used): `gh workflow run app.yml --ref main`.
