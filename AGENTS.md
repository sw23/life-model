# AGENTS.md

Guidance for coding agents (and humans) working in this repository. It is the tracked, durable
version of the project notes: architecture, conventions, landmines, how to run things, and the
household-modeling workflow. Keep it current when you change any of these.

## What this is

`life-model` is a Python package (src layout, import name `life_model`) for month-step
personal-finance simulation built on [Mesa 3](https://mesa.readthedocs.io/) agent-based modeling.
A web app (`web/`, see `web/README.md`) lives beside it.

## Using the model (start here for household questions)

Describe a household as a **household spec** (YAML/JSON) and drive it with the `life-model`
command line or the matching Python functions. Do not read `src/` to model a household.

```bash
life-model examples --copy married_homeowners my-models/h.yaml   # start from a synthetic example
life-model validate my-models/h.yaml                             # errors and warnings, nothing runs
life-model run my-models/h.yaml --out my-models/out              # summary + out/result.json
life-model explain my-models/h.yaml --year 2035                  # one year in prose
life-model reconcile my-models/h.yaml --year 2025                # a simulated year vs the filed return
life-model compare my-models/h.yaml --set 'people[john].retirement_age=58'
life-model montecarlo my-models/h.yaml --scenario stochastic --n 500
```

```python
import life_model

result = life_model.run("my-models/h.yaml", seed=1)  # RunResult
print(life_model.explain(result, 2035))
```

Every command takes `--json` (one JSON object on stdout) and exits 0 (ok), 2 (invalid input: the
spec, an unknown example/scenario, a year outside the run), 130 (Ctrl-C) or 1 (runtime error). Docs:

- [docs/modeling-a-household.md](docs/modeling-a-household.md): statements -> spec -> validate ->
  run -> explain -> compare, the agent checklist and the privacy rules.
- [docs/household-spec.md](docs/household-spec.md): every spec field (generated).
- [docs/units-and-conventions.md](docs/units-and-conventions.md): percent vs fraction, annual vs
  monthly, nominal vs real, APR, what `None` and `"economy"` mean.
- [docs/constructor-cheatsheet.md](docs/constructor-cheatsheet.md): silent defaults and every core
  constructor (generated).
- [docs/outputs.md](docs/outputs.md): every output column, ledger kind and event kind (generated).
- [docs/cli.md](docs/cli.md): the command line, the Python one-call functions and the MCP server.
- [docs/configuration.md](docs/configuration.md): financial constants, scenarios, the economy.
- [docs/reconciliation.md](docs/reconciliation.md): actual records and `reconcile`, the invariant
  checker (`--checks`, `LifeModel(checks=)`), the household goldens and the backtest.

**Privacy.** Real household files live in `my-models/` (git-ignored). Never put a real person's
name, employer or balance in a tracked file, a test, a fixture, a commit message or a PR; refer to
household files by path. The CLI refuses to write outputs inside `src/`. Example specs and test
fixtures use only synthetic names (a test enforces an allowlist). A pre-commit hook
(`scripts/check_private_leak.py`) refuses a commit that adds a distinctive value from `my-models/`
to a file, also in a linked worktree; it runs only in a clone where `pre-commit install` has been run.
It is a backstop: it does not see commit messages, PR text or rounded amounts. Never skip it: if a
match looks harmless, ask the owner.

## Architecture

- **Model.** `LifeModel` (`src/life_model/model.py`) subclasses `mesa.Model`; every domain object
  (Person, Family, Job, accounts, homes, insurance, ...) is a `LifeModelAgent`.
- **Stages.** Each simulated month (`model.step()`) runs four stages over all agents:
  `pre_step` (ages advance, mortality, wages and benefits arrive, RMDs) -> `events` (scheduled
  `LifeEvents` fire, after income and before the month's bills) -> `step` (account growth, then the
  month's bills through each payment unit) -> `post_step` (end-of-month bookkeeping). The first month of a
  year starts with `on_year_start`; December ends with `on_year_end` (the year's tax settlement,
  escalators and resets). Within a stage, agents run by `STEP_PRIORITY` (ascending; e.g. the economy
  at -100 in `pre_step`), then construction order.
- **Paying and filing.** `Family.step` groups members into **payment units**
  (`PaymentUnit.build`, `people/payment_unit.py`): a single person, or a married couple who pool their
  money (the household's rule, `Family(shared_waterfall=)`: by default a couple shares one waterfall unless a
  system's election keeps them apart, `TaxSystem.pays_separately`, so U.S. spouses filing separately are two units
  and a ZY couple is one). The
  payment unit holds only payment code: the waterfall, bills, floors and the cash side of settlement.
  Filing is separate: its `TaxCoordinator` (`tax_coordinator.py`) asks the `TaxSystem` (`tax_system.py`, reached
  through the country registry) of every country the model involves (`involved_tax_systems`) for its `connections`
  to each member, drops systems that tax nobody, orders the rest (source-only, residence, citizenship-only;
  a treaty's `ordering` overrides) and builds each system's **filing units**. The U.S. system
  (`countries/us/tax_system.py`) files joint or separate, head of household and qualifying surviving
  spouse; a `FilingUnit`'s `state` is a `USFilingUnit` (`countries/us/filing_unit.py`), which owns the
  return. For a U.S. household the payment unit and its one U.S. filing unit hold the same people.
  `TaxUnit` (`countries/us/tax_unit.py`) is `PaymentUnit` under its U.S. name; the U.S. return methods on a payment
  unit (`agi()`, `get_income_taxes_due()`, ...) are the U.S. pack's alias entries over the U.S. filing unit, and new
  code calls the filing unit or the coordinator. The waterfall asks the coordinator its tax questions (`tax_with`, the year's tax
  with a prospective draw or sale; `marginal_cost`), and December settlement runs each system's
  `prepare_year_end`, `realize_gains` and `settle`, which records the return and returns the tax lines
  the payment unit pays. `IncomeType` is the shared vocabulary; the U.S. groupings of it (preferential,
  net investment, the state Treasury-interest exemption) are `countries/us/income_rules.py`, and the
  states are the U.S. system's region packs (`countries/us/regions.py`, wrapping `countries/us/tax/state.py`).
  `docs/countries.md` describes the protocol, `TaxResult`, the ordering and the calendar rule; the stub
  countries ZZ and ZY (`tests/stub_countries/`) are its worked test packs.
- **Account kinds.** An account's product rules are its kind's (`account/rules.py`: `AccountKind(code, country,
  rules)`, `AccountRules` with a room model, eligibility, required withdrawals, conversions, successor and
  currencies); how it is taxed is each tax system's `treatment(kind, person, year)` (an `AccountTreatment`, with the
  penalty). The U.S. kinds and limits are `countries/us/accounts.py` (`limits.py` is its alias module; the HSA limit a person's
  HSAs and a couple share is `countries/us/hsa_limit.py`), their treatments
  `countries/us/treatment.py`; the U.S. classes carry `kind` and `rules` and read their limits, RMDs and penalties
  from them. A new country's kind is a `RegisteredAccount(owner, kind)` (`account/registered.py`; spec `{kind,
  country}`), with its room in `person.profile(cc).rooms`. `registries.accounts_by_kind` and
  `registries.by_treatment_class` list kinded accounts.
- **Settlement.** Each payment unit pays the month's bills, and in December the
  year's taxes, through one **household waterfall** (`Family(withdrawal_order=, withdrawal_floors=)`,
  by treatment class, default cash -> fixed_income -> taxable -> tax_free_basis -> tax_deferred (sized for its
  own tax and penalty) -> tax_free_earnings -> reserve; the legacy names bank, brokerage, roth_basis, pretax and
  roth_earnings are aliases, and the draw events keep them) across every member. Each kinded account's class comes
  from the treatments of every system taxing its owner, the most-taxed winning (`account/classes.py`; the U.S. 59.5
  rule is the Roth treatment's `roth_qualified`). Within a class each member's accounts are drawn by their kinds'
  `draw_rank` (`class_draws`, from each account type's `waterfall_draws`; unranked kinds after the ranked ones), and
  the U.S. ranks give the engine's historical order, so a new rank or step changes U.S. floats. A person's like accounts
  (two IRAs, two cards) go by registry order: the canonical order for a spec-built model, else the stable order the first
  month puts them in (`ModelRegistries.put_in_order`: `account/draw_order.py`, lowest rate first, then name, balance and the
  other terms). Build order still decides two things: which one money without a named destination goes to
  (`PersonRegistry.first`), and which of two that are alike in every term is drawn first, which matters when something
  names one of them (a contribution plan, a savings policy). Optional household-wide
  `withdrawal_floors` cap waterfall draws per non-bank source (`"tax_free"`/`"roth"` covers both tax-free steps) while
  leaving RMDs, HSA medical reimbursements, Roth conversions, contribution plans and explicit events
  unaffected. An unpaid gap becomes debt (`shortfall_debt` events). Payment units that can use the same account
  (a couple who pay separately, with a joint bank or brokerage account or reserve) take the waterfall's steps together
  (`people/shared_settlement.py`): before each step a joint account is divided by what each still needs beyond their own
  money, so neither borrows or draws an IRA while there is money in it, and in December their sales are sized together,
  because each books half of a joint account's gain on the other's return (spouses who pay separately always raise
  December's cash before either return is figured, since a return may go by the income of both). `Person.cash` (money of somebody without a
  bank account) is among their `usable_bank_accounts` as a `Cash` (`account/cash.py`), so whatever pays from a person's
  banks (bills, taxes, contribution plans, sweeps, gifts, premiums) pays from it: go by that list or
  `deduct_from_bank_accounts`, not by `bank_accounts`. Settlement is order-independent:
  `tests/test_construction_order.py`, `tests/test_like_accounts_order.py` and
  `tests/test_couples_who_pay_separately.py` build households in shuffled construction orders and require
  identical frames.
- **The federal return.** `USFilingUnit.get_income_taxes_due` computes the return the
  waterfall sizes against; the return-level rules live in `countries/us/tax/`: `household.py` (deduction choice
  with §63(f), the 2026 charitable floor / non-itemizer deduction / §68 limit, QBI; the Form 8814 tax;
  AMT; the year-end adjustments posted once before the waterfall: half of SE tax, taxable dependent
  care benefits, IRA and Roth phase-outs, student loan interest), `returned_contributions.py` (an IRA contribution over
  the year's limit, taken out with its net income; what each person contributed, the year's IRA distributions and the Form
  8606 they are taxed by at the year end are `countries/us/ira_year.py`), `credits.py` (an ordered registry:
  EITC, dependent care, elderly, education, saver's, CTC/ODC with Schedule 8812 Part II, prior-year minimum
  tax credit; nonrefundable before refundable, each limited to the tax the earlier ones left),
  `amt.py`, `qbi.py`, `self_employment.py`, `deductions.py`, `ptc.py` (the ACA premium tax credit, Form
  8962, for `HealthCoverage(marketplace=MarketplaceCoverage(...))`), `payments.py` (withholding by IRS
  Pub. 15-T, estimated payments, Form 2210), `state.py` (year-keyed state packs, part-year returns).
  Tax payments are opt-in: `PayrollDeductions(withholding="w4_default" | W4(...) |
  FlatWithholding(...))` withholds federal, FICA (per employer: a person's jobs with the same `company` and country
  share `Job.employer_pay`, `work/employer_pay.py`) and state tax from each paycheck (bonuses and
  RSU vests as supplemental wages), `person.estimated_payments = EstimatedPayments(...)` pays quarterly; such a
  unit's December settlement figures the return (last year's tax after a marriage, a death or an election of separate
  returns: `countries/us/prior_year_tax.py`) and accrues the balance due (`TaxDue:<id>`, a liability) or
  refund (`TaxRefund:<id>`, an asset), paid in April. Without either the year settles as a December lump.
  These run through the tax systems: a job asks its own country's `TaxSystem.payroll` for the payroll items
  (FICA; the system reads where the work is done, `Job.work_country`: the owner's residence for a remote job) and
  its owner's residence system's `withholding` for the income tax (`countries/us/payroll.py`), and
  the payment unit asks each system for its `instalments` and settles each system's balance in its calendar's
  `settlement_month`, in its currency (another system's labels are `TaxDue:<id>:<cc>` / `TaxRefund:<id>:<cc>`,
  held in `Person.tax_balances`).
  Filing statuses: head of household for a dependent child or a qualifying relative
  (`Dependent`), qualifying surviving spouse for two years after a spouse's death. Self-employment is
  `Job(pay=BusinessProfit(...))` (profit paid monthly; the SEP via its `sep_account`, or a solo 401(k) via a
  `Job401kAccount` on the job, contributed with December's payment on the year's profit);
  ISO/NSO exercises are `StockPlan(options=[StockOption(...)])`. Every parameter is the year's
  (`tax_years`); a config without one leaves that feature off. Age tests use the age at the end of the
  tax year (`Person.age_in(year)`), not the current month's age.
- **Statement-faithful inputs and standing policies.** Accounts take the existing position a
  statement shows (`BrokerageAccount(lots=[Lot(...)])`, IRA / Roth / HSA / 529 basis, a standalone
  `Job401kAccount(owner=)`, after-tax and Roth 401(k) basis, `FixedIncomeHolding` for CDs / Treasuries /
  I bonds / bond funds, `allocation=` / `expense_ratio_pct=` on investments); jobs take the pay stub
  (`PayrollDeductions`, `start_year` / `end_year`, `Bonus`, `raises`, existing RSU grants, `ESPP`).
  Recurring contributions, the yearly surplus sweep and Roth conversions are standing policies on the
  person (`life_model/policies.py`: `ContributionPlan`, `SavingsPolicy`; the U.S. `RothConversionPolicy` and
  `convert_to_roth` are in `countries/us/policies.py`, also importable from `policies`), changeable between months; a `ContributionPlan` has a `start`/`end` window, and two spouses whose cash is short divide
  it by what each still wants (`policies._share_cash`), whoever is listed first. Bank
  and brokerage accounts can be joint between spouses (`joint_owner=`; registered under the titled
  owner, usable by both, income split 50/50, passed to the survivor at a death). Constructors take canonical keyword names (`owner=`,
  `*_pct`, `*_annual`) and are keyword-only past the owner. A future rename keeps the old name for one
  release with a `DeprecationWarning` (`life_model/deprecated_names.py`); library code uses the canonical
  names. A module that moves keeps its old import path as an *alias module* (`life_model/_aliases.py`: the file
  holds only `alias_module(__name__, "<new path>")`, so the old path is the same module object;
  `tests/test_alias_modules.py` lists every one). `_aliases.DEPRECATED_IN` turns their warnings on: silent in
  the release that moves a module, a `DeprecationWarning` from the next minor release, removed one release after
  that. `docs/migrating-python.md` lists each: a module or name that moves goes in its tables, and a module in its rewrite
  rules (a test checks).
- **Construction.** The recommended path is the household spec (`life_model.spec`):
  `build_model(load(path))` validates, canonicalizes list order and constructs agents in a fixed
  order (`spec/builder.py` docstring). Direct constructors remain the low-level API; keep their
  changes keyword-only with defaults, since users' Python code calls them directly.
- **Outputs.** `model.run()` returns a `RunResult` (`results.py`): model and agent frames,
  `tax_returns` (`TaxReturn` per unit and year), the cash-flow `ledger` (every money movement),
  typed `events`, balance sheets, `real_terms()` (alias `real_dollars()`), `explain(year)`,
  `conservation()`, and `to_json/to_csv/to_parquet/load`. `MonteCarlo` (`montecarlo.py`) runs seeded trials.
  Neutral outputs: `frame_columns.py` figures the neutral columns (`Income Tax`, `Payroll
  Contributions`, `Foreign Tax Credit`, `Tax-Deferred Balance`, `Tax-Free Balance`, reporting currency) for every
  model (`RunResult.neutral_frame`), written to the model frame unless every country the model involves sets
  `Country.frame_replaces_neutral` (the U.S.), and always with more than one currency; `Country.frame_columns` registers
  a country's own columns (the U.S. ones are agent stats in their places, `countries/us/frame.py`), which a model's
  frames carry only when the model involves the country. `tax_returns[(system, year, unit_id)]` reaches any system's
  return (`tax_returns.py`; the coordinator records other systems' `TaxResult`s; `(year, unit_id)`, iteration and `len`
  are the returns of the pack that sets `Country.legacy_return_keys`, the U.S.), and `explain()` asks each return's
  tax system for its section (`TaxSystem.explain_section`; the default is a neutral paragraph, the U.S. writes its
  form-by-form one), with each system's settlement month, and names money by the reporting currency's
  `Currency.unit_name` (or its code). `life_model.supported_tools` (`tools.py`) says which tools support a household's jurisdictions, from each pack's `Country.supported_tools`; the
  `reconcile` and the goldens script are the U.S. pack's and raise
  `UnsupportedJurisdictionError` for anything not U.S.
- **Moves between countries.** `Person.move` (from `MoveEvent`, for the mover and spouse) and a dated
  cross-country `residency` entry (`Person.events`, that person alone) run the same steps in order: departure and
  arrival rules, account eligibility, the health switch, the spending budget, jobs in the old country (kept when
  `remote_from` the new one). See [docs/countries.md](docs/countries.md#moving-between-countries).
- **Cross-border tax.** A tax system composes the neutral parts in `life_model/cross_border/` rather than writing its
  own cross-border code: what it sees under its connection segments (`entries_seen`), `NonresidentWithholding`
  (withheld at payment from accounts, pensions and public pensions, capped by treaty), `ForeignTaxCredit`
  (categories, carryovers in `CountryProfile`) and `ForeignIncomeExclusion`, `DeemedDisposition` / `BasisReset` on a
  `LotBasis` or `PoolBasis` record, `foreign_treatment` with `ForeignAccountDefault` (and `withdrawal_entries` for a
  withdrawal it taxes by its own treatment), and `FxConversion` / `FxGainRule`. A `Treaty` (`countries/treaties/`) is validated data: articles, deferral recognition, re-sourcing,
  totalization. The coordinator passes a later system's source tax, a residence system's tax for a citizen abroad
  (`TaxResult.taxed_by_source`) and re-sourced income, each system's source tax by the months a system taxes the
  person's worldwide income. The U.S. side is `countries/us/cross_border.py`: the U.S. view of a person's income
  (`IncomeLedger.view`, installed only in a model with more than one country), `USReturnAbroad` on a return (Form
  1116, Form 2555, FDAP tax), a U.S. person's foreign funds marked to market lot by lot (`countries/us/foreign_funds.py`; the marks are in
  `TaxLot.country_records`, the spec's in `accounts[].lots[].us`), and the U.S. elections of the spec's `tax_elections`. See
  [docs/moving-between-countries.md](docs/moving-between-countries.md).
- **Country profiles.** Per-person state that belongs to one country lives in `person.profile(cc)`, a
  `CountryProfile` made by the pack's `Country.profile_factory` when the country first connects to the person
  (residence, citizenship, an account or job, a public pension entry or a tax election), and kept after they leave. The
  builder delivers `people[].public_pensions` entries as `profile.pension_inputs[program]` and makes each of
  `tax_elections` with `profile.elect(name, value, first_year=, last_year=)`; rules ask `profile.election(name, year)`. The U.S. one, `USProfile`
  (`countries/us/profile.py`), holds the filing status, returns, AGI history, carryforwards, estimated-payment
  policy, payment records and the April balance; the old attribute names on `Person` (`person.filing_status`, ...)
  are the U.S. pack's alias entries over it (`countries/us/aliases.py`), and pack code reads `us_profile(person)`.
- **Public pensions.** `Country.public_pensions` lists a country's programs (`PublicPension`,
  `public_pension.py`); each person's record in a program (`CoverageRecord` of covered earnings, or
  `ResidenceRecord` from the residence timeline) is in `profile(cc).pension_records`. A job writes coverage on every
  payment from its own country's system's `covered_earnings` (with or without a withholding policy), never to a pension object
  directly. U.S. Social Security is `USSocialSecurity` (`countries/us/social_security.py`, with §86); the person's
  claim is still `SocialSecurity` (its `income_history` is a view of the U.S. record), any other program's a
  `PublicPensionClaim`; both register in `person.public_pension_claims`, and `claim_public_pension(program)` is the
  neutral claim (spec event; the spec event claims any registered program). See
  [docs/countries.md](docs/countries.md).
- **Parts, not subclasses.** Where one kind of thing varies (what a policy covers, how a job pays, what comes out of a
  paycheck), the agent holds an object for that part and asks it: `Insurance.coverage` (`insurance/coverage.py`),
  `Job.pay` (`work/pay.py`), the job's pay parts (`work/employer_plan.py`), a 401(k)'s `match`
  (`work/employer_match.py`), an account's `kind`, required yearly `minimum` (`account/required.py`) and `basis`
  (`account/basis.py`), and a `Debt`'s `interest`, `repayment` and `lien` (`debt/`). `Mortgage`, `CreditCard` and the
  other debt classes choose the parts and add what only they do. A new variant is a new part; the agent does not
  change. Do not subclass an agent to add terms, or to turn off or copy part of what it does.
- **Registries and stats.** Ownership links live in per-type registries, one line each of `ModelRegistries`
  (`registry.py`), keyed by person `unique_id` and exposed as `Person` properties. Stats are `stat_*` attributes each agent class
  declares in `STATS_OWNED`; model reporters sum only over owners (a suite-wide fixture rejects
  undeclared writes). A country's stat columns name the neutral classes that report them
  (`FrameColumn.owners`), which own those stats while the pack is registered.
- **Config.** Financial constants live in `src/life_model/config/data/base_defaults.yaml` (the neutral
  sections) and `src/life_model/countries/us/data/financial_defaults.yaml` (the U.S. ones), merged into the U.S. tree
  (loaded with `importlib.resources`, so it works from an installed wheel and any working
  directory), validated by Pydantic models in `countries/us/config.py` (the U.S. tree) and `config/models.py` (the
  neutral base and the models every country shares). Each `LifeModel` owns a
  `FinancialConfig` (`model.financial_config`; `model.config` is its permanent U.S. spelling); U.S. code reads a
  simulated year's brackets, deductions, wage base and contribution limits from `model.year_config_for("US", year)`
  (`model.config_for_year(year)` and `model.year_config` are its U.S. spellings: the `tax_years` table,
  inflation-projected past the last published year). The tree is `USConfigModel` (alias `FinancialConfigModel`), which extends the
  neutral `BaseFinancialConfigModel` (economy, bank, brokerage, insurance products, credit cards and unpaid bills,
  neutral housing, equity compensation, payroll, medical inflation), which neutral code reads as
  `model.base_config` (the U.S. tree is loaded only when read: at construction for a model whose default
  country is the U.S., else only if the model involves the U.S.); other
  countries' configs are read through `model.country_config(cc)` and `model.year_config_for(cc, year)`
  (`config/config_set.py`; only one pack's config model may extend `BaseFinancialConfigModel`, the tree behind
  `model.config`: another pack's extends `CountryConfigModel` and reads the neutral sections from
  `model.base_config`, and registering a second tree model is refused), and a scenario's `countries:` block patches them (`countries: {US: ...}` is the U.S. tree's equal spelling of its top-level keys; neutral top-level keys patch the base without loading the U.S. tree). Module helpers take an optional `config=` that falls back to
  `default_financial_config()` (there is no process-global config). Scenarios are YAML overlays in `config/data/scenarios/`
  (`list_scenarios()`; `stochastic` turns on random economy draws). The top-level `economy` series are
  the reporting currency's; `economy.currencies` adds other currencies (every economy accessor takes
  `currency=`) and `economy.fx.pairs` the exchange rates (`model.fx`, `fx.py`). Only the reporting
  currency's series draw from `model.random`; every other stochastic series draws from its own
  `model.rng_for(name)`, so adding one never changes a U.S. run's draws. The market `mortgage_rate` draws nothing: it
  is derived from the bond series (`economy.mortgage`, docs/configuration.md). An investment's asset class
  (and each `allocation` key) is in the home market of the account's currency unless it names one
  (`"equity:US"`, `"bond:CA"`); a market in another currency adds the month's exchange-rate move
  (`markets.py`).
- **Agent interface.** `life_model/api.py` (one-call functions; `life_model.run/compare/validate/
  explain`), `life_model/cli.py` (the `life-model` console script and `python -m life_model`),
  `life_model/mcp.py` (optional stdio MCP server, extra `life-model[mcp]`). Keep these thin: no
  simulation logic outside the engine, spec and results modules. A command runs inside `interrupts.kept()`
  (`life_model/interrupts.py`), which remembers a Ctrl-C whose `KeyboardInterrupt` Python drops (raised in a finalizer
  or a garbage-collection callback) and turns an error that ends the command after a Ctrl-C into the interrupt (pydantic
  raises its own error in its place); a new long loop outside `LifeModel.run` and `MonteCarlo` calls
  `interrupts.check()`. Bad input raises `SpecValidationError` or one of
  `api.invalid_input()` (exit 2, `validation`). The spec's JSON Schema is also given in sections (`spec/sections.py`:
  `life-model schema SECTION | --index`, MCP `get_schema(section)`). A failed MCP call is marked `isError` and keeps the
  body `ok: false`; `validate_household` answers with its findings. The MCP tools run one at a time, because `api.collected_warnings` swaps
  the process's warning state: never call it from two threads at once. A summary's `Taxes`
  counts every country's (from the neutral columns); the model frame's `Taxes` is the U.S. part, and is missing from
  another country's frame.

## Development

```bash
python3.12 -m venv .venv                     # Python 3.12+ (CI runs 3.12, 3.13, 3.14)
.venv/bin/pip install -e . -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest src/life_model/tests -m "not notebooks" -n auto    # core suite, in parallel
.venv/bin/python -m pytest src/life_model/tests -m notebooks                  # example notebook
.venv/bin/ruff check src/life_model && .venv/bin/ruff format --check src/life_model
.venv/bin/sphinx-build -W -b html docs /tmp/life-model-docs
```

Tests live inside the package at
`src/life_model/tests/`; run pytest from the repo root (docs-staleness tests read `docs/`). CI
(`.github/workflows/python-tox.yml`) runs tox `py312`-`py314` (`py314` also checks coverage),
`lint` (ruff, pinned in `tox.ini` and `.pre-commit-config.yaml`), `type` (mypy, non-blocking), `notebooks`
and **build-and-smoke**, which builds the wheel, installs it in
a clean venv and runs the `life-model` console script end to end; `docs.yml` builds Sphinx with
warnings as errors, and `app.yml` tests the web app and publishes it to GitHub Pages after a release. Read the Docs builds the docs site
(<https://life-model.readthedocs.io/>) from `.readthedocs.yaml`.

Generated docs (regenerate after changing their sources; tests fail while they are stale):
`python scripts/generate_household_spec_docs.py`, `python scripts/generate_outputs_doc.py`,
`python scripts/generate_cheatsheet.py`, `python scripts/generate_country_status.py` (or `make -C docs generated`). The household goldens and the
backtest example are written by `python scripts/household_goldens.py` (re-run it after changing a
golden's inputs and review the `worksheet.md` diff) and `python scripts/backtest_example.py
[statements]`.

Agent skills live in `.github/skills/<name>/SKILL.md` (`.claude/skills` is a symlink to that
directory): `dev-setup`, `implement-change`, `verify-simulation`, `refresh-financial-data`, and
`model-household`, a link to [docs/agent-skills/model-household](docs/agent-skills/model-household/SKILL.md).
Keep them consistent with this file. `CLAUDE.md` only imports this file; personal, machine-specific
notes go in the git-ignored `CLAUDE.local.md`.

## Conventions

- Line length 120; ruff (default rules + isort). Match the surrounding test style (mostly
  `unittest.TestCase`).
- **Tests first.** Write the failing test, watch it fail, then fix. Don't change an existing test's
  expected values to make it pass: several tests deliberately pin known behavior, and everything
  else is a regression. Dollar assertions use the frozen fixture config
  (`src/life_model/tests/fixtures/test_config.yaml`), not the live defaults.
- **Money-flow changes need more than a green suite**: run a probe simulation (a spec plus
  `life-model run`/`explain` works well) under the invariant checker (`LifeModel(checks="strict")`,
  `--checks strict`, or `life_model.invariants.check_model(model)`: conservation, continuity, no
  negative balances, no taxable draw while cash sits above the floor, contribution limits, RMDs,
  FICA, return identities), check sign and magnitude sanity and year alignment; compare before
  and after in a scratch worktree, and explain every changed number. Tax changes must keep the
  household goldens (`src/life_model/tests/goldens/households/`) green. Update notebook outputs or
  golden frames deliberately, and say in the PR why each number moved.
- **Financial constants** (brackets, limits, wage bases, premiums) must come from primary sources
  (IRS, SSA, CMS, state revenue departments) and carry `# vintage: <year>, source: <doc>` comments.
  Append year-keyed tables, never overwrite history; keep the static mirror of the latest
  `tax_years` entry consistent with the table.
- Core constructor changes stay keyword-only with defaults (users' Python code
  constructs core objects directly).
- New spec fields: add them to `spec/schema.py` with units and descriptions (a neutral field's money is in its
  holder's currency, written that way: "in the person's currency (start-year terms)", never "dollars"; only a
  U.S.-owned field says dollars), map them in the builder
  and extractor, and regenerate `docs/household-spec.md`.
- New CLI subcommands: one handler plus one `Command(...)` line in `cli.py` (`COMMANDS`), and a
  section in `docs/cli.md` (a test checks every subcommand and flag is documented).
- **Country packs.** A country is a pack under `countries/<cc>/` defining one `Country` as `COUNTRY`, which the
  registry discovers and registers by `(order, code)`; adding one needs no edit outside its directory (plus its
  docs, examples and goldens). [docs/countries.md](docs/countries.md#adding-a-country) has the checklist and every
  `Country` slot, `SpecFragment` slot and `TaxSystem` hook with its default and who is asked. A rule belongs to its
  owner (the tax system taxes, the product's country sets its account rules, the residence country owns health and
  mortality, the property's country its property rules). Neutral code asks only the tax systems of the countries
  the model involves (`involved_tax_systems`); a question it asks on every system's behalf goes to the systems taxing
  the person (`account.classes.taxing_systems`), and a question a system's own return asks names its country. A
  hook's amounts are in the answering system's currency (a part of an agent's own amount stays in the agent's), and
  the caller converts with `model.fx`; a system connects a person only through a tie to its country (docs/countries.md,
  "Which systems are asked, and in what currency"). Per-run state goes in the person's profile or
  `model.country_state(cc)`, never on a pack's shared parts. Money in neutral text goes through
  `currency.format_money` (or `currency.format_amount` where the text keeps an f-string's layout) in the amount's own
  currency, never a bare `$`. If a pack seems to need a neutral edit, the engine needs a slot or hook instead: add it
  separately, with a stub using it and U.S. output byte-identical.
- **The U.S. pack.** The U.S. is one pack among others, the first and most complete
  ([docs/countries.md](docs/countries.md#the-united-states-pack)). All U.S. code lives in `countries/us/`: the
  return engine `countries/us/tax/`, the account classes, the 529, Social Security, Medicare and the marketplace
  `countries/us/agents/`, the config models and data `countries/us/config.py` and `countries/us/data/`, the
  reconciler `countries/us/reconcile/`, and the policies, services, spec builders, extractors, checks, frame columns
  and invariants beside them. **Edit only those paths.** The old paths (`tax/federal.py`, `account/job401k.py`,
  `limits.py`, ... `MOVED` in `tests/test_alias_modules.py`) are alias modules that hold a docstring and an
  `alias_module` call, nothing else; a few moved names are lazy re-exports (a module `__getattr__`) in neutral
  modules. The U.S. names on neutral classes (`person.filing_status`, `unit.agi()`, `ledger.ordinary_taxable`,
  `model.config`) are the pack's alias table (`countries/us/aliases.py`): permanent, but code in the pack reads
  `us_profile(person)`, the filing unit and the pack's functions, and neutral code uses the neutral API
  (`model.financial_config`, `model.base_config`, `model.country_config(cc)`, `model.year_config_for(cc, year)`).
  A spec field sits on what it describes: there is one `Person`, with no block per country, so a choice on a return is
  a `tax_elections` item, a pension record a `public_pensions` entry, what a person's returns from before the run leave for later
  ones is in their `tax_history` (`us` or `canada`, each block defined in its own pack), and an employer's or an account's fact is
  on the job or account. Only what is unique to a country is in its block, its item or a term of its own; a fact that people in any
  country have (a home's `municipality`, a purchase's `first_time_buyer`, `people[].last_lived_in_own_home`) is a field of the
  neutral model, and what it means is asked of the country. Each pack lists the neutral fields and values that its rules read and not
  every country's do (`SpecFragment.fields`, a `CountryField` each; the U.S. ones in `countries/us/spec.py`), and the validator
  (`spec/country_fields.py`) says where no country reads one (`unused_field`), or refuses a term that would give a wrong result.
  Moving or renaming a spec field raises `SPEC_VERSION`: extend `spec/migrate.py`, run `life-model migrate --write` on the
  repo's own specs, and update `docs/migrating-specs.md`. A format that no release has shipped
  may still change without a new `SPEC_VERSION`: the same stages of `spec/migrate.py` move its earlier spellings.
  `people[].healthcare` is a neutral block (only its `medicare` and `medicaid` switches are U.S. fields). Where a spec
  person lives is one list, `people[].residency`, which every reader takes from `spec.residence.residences`. `state`
  without a `country`, `meta.default_state` and `Person(state=)` name the country whose spec fragment keeps the field
  (`spec.residence.region_owner`), and two fragments may not keep the same legacy field.
- **The neutral audit and the acceptance tests.** `tests/test_neutral_audit.py` scans the source of every module
  outside the packs and the tests for three kinds of violation: `import` (a pack, U.S. code at a legacy path, an
  alias module's target, a dynamic import whose name folds to a constant: `importlib.import_module`,
  `import_module`, `__import__`, and a `getattr`-family call whose constant name is a pack's subpackage), `literal`
  (a country or currency code, or a string expression that folds to one, `"U" + "S"`) and `config` (`model.config`,
  `year_config`, `config_for_year`, `tax_params_for_year`, the `tax_years` table, a country-only section; spelled
  directly, with a `getattr`-family call and a constant name, or off a plain name assigned the model in the same
  scope). The findings must match `ALLOWLIST` in `tests/neutral_audit_allowlist.py`, which only shrinks and holds
  only the final exception list (alias modules, lazy legacy re-exports, the student loan's Repayment Assistance Plan;
  see "What neutral code may name" in docs/countries.md): a new violation fails, and so does a stale line. A second,
  Tier B, scan flags neutral code using a registered pack's legacy spelling (a name in its `AliasTable`:
  `person.filing_status`, `unit.agi()`); a name a neutral class defines itself goes in `TIER_B_SHARED` with its
  reason, and any other use must match `TIER_B_ALLOWLIST`, which only shrinks. The scans read the source, so they
  cannot see a name computed at run time, the model reached through a container, an attribute, a parameter or
  another scope, a renamed `getattr` or `import_module`, or `exec`/`eval`: review neutral code for those. `tests/test_equal_footing.py` holds
  the acceptance tests (a stub default country with nothing from the U.S., an interpreter without the U.S. pack,
  neutral generated docs, capability parity between the U.S. and the stubs, discovery by pattern); keep them
  passing. `tests/test_import_isolation.py` imports every module and legacy path in a fresh interpreter (update its
  `KNOWN_CYCLES` when imports change), and `tests/test_pack_discovery.py` and `tests/test_alias_modules.py` guard
  discovery and the alias modules.
- **Output shape.** A new output field follows the output-shape rule: written only when the model uses
  it (another country or currency), so a U.S. household's `result.json`, CSV, Parquet and `explain` stay
  byte-identical (`plans/_baseline/COMPARE.md` locally). Test a pack with the stub countries ZZ and ZY and a
  hand-worked worksheet; API and CLI names are currency-neutral (`real_terms`, `--real-terms`; the `dollars` names
  stay as aliases).
- **The Canadian pack** (`countries/ca/`) is filled in feature by feature (`countries/ca/features.py`; tax, payroll,
  registered accounts, cost base, homes, deaths, children and family benefits work for Ontario): a rule still missing raises
  `CountryFeatureMissing` and the validator refuses a household needing it (`country_data_incomplete`). Never put a
  placeholder number in it; see "Filling in a country pack" in `CONTRIBUTING.md`.

## Known landmines

- Results depend on `STEP_PRIORITY` then construction order within a stage. Settlement is
  order-independent, but a married unit files in its head's state (the first spouse constructed;
  the spec builder makes it the first spouse in `relationships.marriages`), following the head's
  residency timeline.
- Silent defaults: `Person` is immortal and files single unless told otherwise; `Spending` and
  `Salary` growth default to 0%; a widowed spouse keeps only their own spending (the deceased's budget ends
  unless `Spending(survivor_pct=)`, spec `spending.survivor_pct`, passes a share); a married person's home is
  taken as both spouses' (`Home(joint=False)` for one's own), which decides how its basis moves at a death; rent
  rises 5%, and ends at the renter's death unless a spouse survives them or `Apartment(kept_by_heir=True)`; investments grow at 7%; cash without a stated rate earns 3% (a checking account that pays nothing needs `interest_pct: 0`) and surplus cash is never invested without a `SavingsPolicy`; every child costs its parent's residence country's bands
  (`model.cost_level(person, "children")`; a country without cost levels is an error, never another country's) on
  top of spending; health costs stop with the job (no coverage before Medicare, no Medicare premiums without
  `healthcare`); funeral and final-year medical costs are charged only for a person with a `healthcare`
  block; long-term care is off unless `healthcare.long_term_care`, and an unpaid care cost becomes debt
  unless `healthcare.medicaid` (an `ltc` policy without `long_term_care` only pays premiums); an assisted
  living or nursing home month cuts the resident's own living spending (base and essential lines) by the
  setting's `spending_offset_pct` (BLS CE shares; `healthcare.facility_spending_offset_pct` overrides), and
  all of it on Medicaid, while housing bills, debts and the spouse's spending continue; a person
  with no state files in `DEFAULT` (a flat 6% of the federal-style base);
  taxes are paid as a December lump unless a job withholds or the person pays estimates. An unknown
  state code is an error (`UnknownStateError`), never a silent fallback. The spec validator warns or
  errors on these (a spec keeps a warning on purpose with `meta.accepted_warnings`: a code, or `code@path` for one place); direct
  construction does not. See [docs/constructor-cheatsheet.md](docs/constructor-cheatsheet.md).
- Bank-sourced contribution plans hold back the tax the year's income still owes (and last year's
  balance due until April), so a plan contributes less than its amount when taxes are not withheld.
- Results from older releases had correctness bugs (married-couple housing, FICA on retirement
  income, the RMD age table, and more). Investigate surprising numbers rather than papering over them.
- The PyPI release can lag `main`; test against `pip install -e .`, or build the wheel the way CI's
  build-and-smoke job does.
- Money holders carry a fixed `jurisdiction` and `currency` (`life_model/situs.py`, from the owner's residence at
  construction). A movement between two household accounts is posted with `ledger.post_transfer(amount,
  from_account, to_account, kind, ...)`, which posts the FX legs across currencies and returns what reaches the
  destination (deposit that: every converting site does); a direct `ledger.post` naming both accounts
  fails an audit test. Outside money in a currency other than the bank's goes through `receive_cash(...,
  currency=)` / `ledger.post_inflow`; `ledger.source_amount_for` is the gross-up for "what must leave to deliver
  X". Bill lines carry a `currency` (spending's, home's, loan's, tax system's), and in a multi-currency model the
  payment unit pays them currency by currency, converting a bank in another currency. A one-currency model writes
  no `currency` field or FX kind (the output-shape rule), and every multi-currency branch is behind
  `model.multi_currency`, so U.S. floats do not move.
- `ProcessPoolExecutor` Monte Carlo needs a picklable top-level factory; it silently falls back to
  sequential runs otherwise. Workers import the packs afresh: `run_montecarlo` pins the household's default country
  into the trials' `meta.default_country`, and when the pool itself fails (a worker lacks something registered only
  in the parent, an object that cannot be pickled) every trial runs again in the parent with a `RuntimeWarning`.
- In a multi-currency model a person's `stat_*` values are kept in the reporting currency (`Person.in_reporting`
  at each tally; `STATS_IN_REPORTING_CURRENCY`; a figure of the year's U.S. return at the year's average rate, like the
  neutral columns), and so are those of a child, a dependent and the health agents, whose costs are charged in the
  spending's currency, which a move changes; what a U.S. return deducts it reads from the agent's record by currency
  (`costs_by_currency`, `property_by_currency`), never from the stat. Another agent's stats are in its own currency, or
  without one its job's or person's (`LifeModel.stat_currency`, also the agent frame's `Currency`), and `MoneyStat`
  converts them when it sums. A new tally must do one or the other; a one-currency model never converts, so its floats
  do not move.
- A dated `residency` entry that changes the country is a move: it converts the budget and ends jobs in its month,
  so the model needs the exchange rate and series a `move` event would (the validator checks both). Same-country
  entries and entries at the first month only change the timeline. Married spouses in different countries are an
  error (`spouses_in_different_countries`, a known limitation).
