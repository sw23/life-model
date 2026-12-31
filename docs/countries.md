# Countries and tax systems

life-model taxes a household through the tax systems of the countries it is connected to. Every country is a
*pack* under `life_model/countries/<cc>/`, and the engine outside the packs names none of them: it reaches a country
through the registry, the person's residence, an account's kind or a tax system. The United States is the first and
most complete pack, on the same footing as any other: everything it does goes through a slot or hook any pack can
fill (see [The United States pack](#the-united-states-pack)). Canada's pack taxes a household in Ontario, with
its health costs, life table and cross-border rules still to be filled in (see [Canada](#canada)).

This page describes what each country supports, how to add a country, the protocols and who owns which rule, the
tax-system protocol, its result record, how the tax coordinator orders and combines systems, the calendar rule, the
public-pension protocol, the health, mortality, death and property hooks, moves between countries, the neutral
outputs, the limitations, the U.S. pack and what it keeps for compatibility, and what neutral code may still name.
The protocol lives in `life_model/tax_system.py`, the coordinator in `life_model/tax_coordinator.py` and the registry
in `life_model/countries/__init__.py`.

## Support matrix

What each registered pack models, and which tools support a household in it (generated from the packs by
`scripts/generate_country_status.py`). The United States is complete. Canada's law is filled in one feature at a time:
income tax, payroll, the CPP and OAS, the RRSP, the RRIF, the TFSA, the first-home plans (the FHSA and the Home Buyers' Plan), children's
benefits and credits, investments, homes and deaths in Ontario work, and the validator refuses a household that needs a feature not yet
filled in (`country_data_incomplete`), such as a group pension plan. "Can be lived in" is `Country.simulated`; "Parts" are the protocol slots the pack fills.
The simulator, `explain`, `compare`, Monte Carlo and the validator support every country; any other tool supports
the countries whose pack lists it in `Country.supported_tools`, and refuses a household that involves any other
country, even through one item (see **Tools** under [Outputs](#outputs)).

<!-- BEGIN: support matrix (scripts/generate_country_status.py writes this table) -->

| Country | Currency | Region field | Can be lived in | Parts | Law and data |
|---|---|---|---|---|---|
| United States (`US`) | USD | `state` | yes | tax system, `social_security`, health, property, life table, account kinds, spec fragment | complete |
| Canada (`CA`) | CAD | `province` | yes | tax system, `ca_cpp`, `ca_oas`, health, property, life table, account kinds, spec fragment | in progress: 16 of 22 features done, 2 partial (see [Canada](#canada)) |

| Tool | `US` | `CA` |
|---|---|---|
| `run` | yes | yes |
| `explain` | yes | yes |
| `compare` | yes | yes |
| `montecarlo` | yes | yes |
| `validate` | yes | yes |
| `reconcile` | yes | no |
| `household_goldens` | yes | no |

<!-- END: support matrix -->

The stub countries ZZ and ZY ([The stub countries](#the-stub-countries)) are registered only by the tests, so they
are not listed.

## Adding a country

A country is a pack under `life_model/countries/<cc>/` (its code in lowercase) whose `__init__.py` defines one
`Country` as `COUNTRY`. **Adding one needs no edit outside the pack** (plus its docs, example specs and goldens):

- importing `life_model.countries` discovers every subpackage named by a two-letter code that defines `COUNTRY` (the
  code must be the directory's name in capitals) and registers them by `(order, code)`, the order every
  registry-derived listing uses;
- the pack's `data/*.yaml` files ship by the `countries/*/data/*.yaml` package-data pattern;
- the schema, the spec reference (`scripts/generate_household_spec_docs.py`), the outputs glossary, the support
  matrix and a `features` status table (`scripts/generate_country_status.py`) pick the pack up;
- the neutral audit fails if code outside the pack imports it, names its country or currency code, or reads its
  config.

Every slot after `region_aliases` is optional and has a default (the tables below), and the validator warns where a
missing hook matters. The stub packs ZZ and ZY (`life_model/tests/stub_countries/`) are the worked example of every
slot and hook (**The stub packs as a worked example**, below); the U.S. pack
(`countries/us/__init__.py`) is the most complete one. If a step seems to need a change outside the pack (the engine,
the spec schema, the builder, another pack), that is an engine gap: the engine gets a new slot or hook, separately,
keeping U.S. outputs byte-identical, and the pack then fills it.

The [web app](web-app.md) is not part of the package, so a pack does not appear in its form by itself:
[its README](https://github.com/sw23/life-model/blob/main/web/README.md#add-a-country) says how to add a country there. A
household in any simulated country already runs there, edited as text.

### The checklist

1. **Code, currency and regions.** `Country(code, name, currency, region_field=, regions=, region_aliases=)` with
   the pack's `Currency` (ISO 4217, symbol, minor units), which registering the country registers. The region field
   is the country's own spec key (`state` for the U.S., `province` for Canada); there is no generic `region`.
   `order=` places the pack among the others (the U.S. is 0, Canada 10, the default 100), and `simulated=True` lets
   a person live there (`require_supported`); a pack whose law is not modeled leaves it False. The simulated pack
   with the lowest `order` is the **default country** (`countries.default_country()`), whose currency is the
   default reporting currency and the currency of an amount or record given none. `set_default_country(code)`, and
   the context manager `default_country_as(code)` for tests, name another. A model fixes its own at construction
   (`LifeModel(default_country=)`, from the spec's `meta.default_country`; `model.default_country`), and the neutral
   defaults read it. `countries.DEFAULT_COUNTRY` reads `default_country()`. A residence given without a country is
   in the model's default country (`Person(country=None)`; in a spec, `meta.default_country`, else the registry's),
   except that a region field a spec fragment keeps in its legacy placement names that fragment's country
   (`spec/residence.py`, shared by the builder, the validator, the extractor and `tools`). The legacy U.S. spellings
   (`people[].residency[].state` without a `country`, `meta.default_state`, `Person(state=)`, `state_at`,
   `states_in_year`) name the country whose fragment keeps the field (`spec.residence.region_owner(field)`), not the
   country whose region field is `state`, so another pack may use `state` as its region field too. `state: CA` is
   California under any default whose region field is not `state`. Under a default country whose region field is
   also `state`, a residence that gives `state:` without `country:` could be in either country: the validator error
   `ambiguous_region` names both and asks for the `country`, and `Person(state=)` without `country=` raises a
   `ValueError`. Any other region field goes with its `country` or with a default country that uses it.
   `check_region=` (`(model, region) -> None`) is the pack's check of a region
   a person lives in (a U.S. state needs a state tax pack); without one a region must be a code of the table, not an
   alias. Each region field is a `Person` property (`person.state`, `person.province`): the region while the person
   lives in a country that uses the field, else None; setting it moves within that country. A field that names
   another `Person` attribute refuses the registration. `person.region_at(cc, year, month)` and
   `person.regions_in_year(cc, year)` read any country's regions; `state_at` and `states_in_year` are their U.S.
   spellings.
2. **Config.** A `CountryConfigModel` subclass (`config_model=`) with the year-keyed constants and their
   `# vintage:` comments, and its **cost levels**: `cost_levels()` returns a `CostLevels` in the country's currency
   (`children`: the child cost bands and their ages; `long_term_care`: the care costs and hazards; `end_of_life`: the
   funeral cost and final-year medical multiplier), each part None when the country does not publish it. Neutral
   code reads the residence country's through `model.cost_level(person, part)`; there is no fallback to another
   country's: a household that relies on a missing part is the validator error `missing_cost_levels` (a child, care
   costs, or a death with healthcare costs), and the engine raises `MissingCostLevelsError`. The out-of-pocket medical
   curve is the health system's (`HealthSystem.out_of_pocket_bands`), not a cost level. Neutral code reads the
   config through `model.country_config(cc)` and `model.year_config_for(cc, year)`, never `model.config` (the U.S.
   spelling of `model.financial_config`, whose U.S. tree is loaded only when read), and the neutral sections through
   `model.base_config`. A scenario patches it under `countries: {CC: ...}`. **One tree model:** only one registered
   pack's config model may extend `BaseFinancialConfigModel` (the U.S. `USConfigModel`, the `FinancialConfig` tree
   behind `model.config`); registering a second such pack is refused with a `ValueError` naming both
   (`config/config_set.py`). A new pack's model extends `CountryConfigModel`, reads the shared neutral sections from
   `model.base_config`, and may reuse or extend the neutral section models of `config/models.py` for its own sections.
3. **Spec fragment** (`spec_fragment=`, a zero-argument callable returning a `SpecFragment`): account kinds,
   public pension entries, tax elections and events. It needs no residence model: every country's residences are the one
   `Residence` entry (`{from, country: CC, <region field>}`), which the schema gives the region field of each country
   with a fragment. The schema picks the fragments up at import; `scripts/generate_household_spec_docs.py` documents them. There is no block
   of country fields on a person: a field goes on what it describes. What a person has in a pension program is an entry of
   `people[].public_pensions` (`public_pensions`, models with a `program` literal), which the builder delivers to their
   profile for the country (`person.profile(cc).pension_inputs[program]`). A choice on a return is an item of the
   household's `tax_elections` (`elections`, subclasses of `schema.ElectionBase` with an `election` literal and, when it
   chooses a value, a `VALUE_FIELD`), which the builder makes on that profile for its tax years (`profile.elect`; ask
   `profile.election(name, year, default)`). Both connect the country to the person. What a person's returns from before the run
   leave for it is the country's block of their `tax_history` (below).
   A fragment can also put a block on neutral items (`item_blocks`, `{"Home": model, "Job": model}`): it is the
   item's field `<block_field>` (`jobs[].canada`), written
   only when set, delivered to the built agent (`agent.country_blocks`, read with `countries.item_block(agent, cc)`)
   and written back by the extractor. A block on `BuyHomeEvent` is a fact about the purchase, and
   goes to the home's `purchase` before it is paid. A block is for what is unique to the country: a fact that people in any country
   have is a field of the neutral model (a home's `municipality`, a purchase's `first_time_buyer`), whose meaning the country's
   rules give, and the pack lists it among its `fields` (`CountryField`), so that the validator says where nobody reads it. A block on `TaxHistory` (`people[].tax_history.us`, `.canada`: earlier
   returns, amounts carried forward, what a rule looks back at) goes to no agent: the pack's `policies` builder reads it from the
   spec person, and its `tax_history` extractor writes it from the profile. Each event needs a builder (`SpecFragment.event_builders`, by action): given a `FragmentEventContext` (the
   event, its person's agent, its year, lookups of built agents by spec id), it returns the `LifeEvent`s that carry
   the event out, dated by the event's `at` (`context.life_event(name, fn, *args)`), or none when it applies the
   event at once. Each account kind a fragment registers with a model needs a builder too
   (`SpecFragment.account_builders`, by kind: given an `AccountBuild`, it returns the account agent). The parts of a
   person the country owns are built by `person_builders`, by build stage (`spec.fragments.BUILD_STAGES`: `job` and
   `insurance` return extra keyword arguments of the `Job` or `Insurance` being made; `person`, `work`, `plans`, `healthcare`, `public_pensions`, `policies` and `marriage` build or attach the rest), each given a
   `PersonBuild` for every person at that point of the builder's fixed order. A stage's `PersonBuild.item` is its
   spec item: the job (`job`), the policy (`insurance`) or the spec's marriage (`marriage`: its
   `relationships.marriages` entry or its `marry` event); None at the other stages. The U.S. pack builds its account
   kinds, payroll, self-employment, SEP IRA, marketplace coverage, Medicare, Social Security and standing Roth
   conversion this way (`countries/us/spec_builders.py`), and both record a person's `tax_history` this way.
   The inverse are the fragment's `extractors`, by extraction stage (`spec.fragments.EXTRACT_STAGES`: `meta`,
   `policy_accounts`, `job`, `work`, `accounts`, `account`, `insurance`, `healthcare`, `public_pensions`, `tax_history`,
   `person`, `marriage`, `household`, `events`), each given a `PersonExtract` when `spec_from_model` reads a model back into a spec; they return the fields of the country's
   parts (or its account entries, or the events to leave out), so the neutral extractor writes none of them. The U.S. pack writes its
   fields and account kinds this way (`countries/us/spec_extract.py`).
   Fragment `checks` add the country's validator checks, run after the neutral ones; `check_points`
   (`spec.fragments.CHECK_POINTS`) run a country's checks among the neutral ones, for each person, event or built
   agent where its findings belong (the U.S. checks are `countries/us/checks.py`). The account kinds and events every
   country shares (a bank, a brokerage, `marry`, `move`, ...) are the core fragment's (`spec/core_fragment.py`),
   registered first; a fragment's own models follow them in the assembled unions, or go where its `after` says
   (`{kind or action: the kind or action it follows}`). Two fragments may not keep
   the same neutral-model field (`legacy_fields`): registering the second is refused (`FragmentRegistrationError`,
   naming the country that keeps it), so each such path has one owner.
4. **Tax system** (`tax_system=`): a `TaxSystem` ([The protocol](#the-protocol)), usually inheriting
   `TaxSystemDefaults`. Start with `connections`, `filing_units`, `compute` and `settle`; add `payroll` /
   `withholding` / `covered_earnings` for its jobs, `instalments` and `balance_labels` for paying as it goes,
   `treatment` for account kinds, `on_death` / `basis_at_death` / `estate_tax` / `inherit_deferred` for deaths,
   `on_emigrate` / `on_immigrate` for moves, and the rules neutral agents ask of it (`pension_exclusion`,
   `housing_items`, `dependent_income_limit`, `gift_exclusion` / `record_taxable_gift`,
   `mortgage_grandfather_month`, `annuity_withdrawal`, `annuity_exclusion_ratio`, `unrecovered_basis`,
   `adjusted_income`, `stock_purchase_limits`) where the country
   has them. Its `calendar` is a `TaxCalendar`. `connections` follows the contract in **Which systems are asked, and in
   what currency** (below), and **Tax system hooks and who is asked** lists every hook with its default.
5. **Account kinds** (`account_kinds=`): `AccountKind(code, country, rules)` with `AccountRules` (room,
   eligibility, required withdrawals, conversions, successor, currencies). Spec accounts are the generic
   `{kind: <code>, country: <cc>}` entry, built as `RegisteredAccount`; no new agent classes are needed. A kind
   that takes planned contributions from pay declares `payroll=PayrollContribution(...)`, and a country's employer
   plans (a group plan on a registered account) are `EmployerPlan`s attached to a job (see
   [Account kinds](#account-kinds), "Employer plans and payroll").
6. **Public pensions** (`public_pensions=`): `PublicPension` objects with their coverage or residence records.
7. **Hooks**: `health_system=`, `mortality_table=`, `property_rules=`, each optional (a warning names the missing
   one). `retirement_event_age=`, `(person) -> float | None`, is the age at which the country marks a resident with
   the retirement-age event (the U.S.: the federal retirement age, 59.5); without it a resident gets no such event.
8. **Person profile** (`profile_factory=`): the country's per-person state (`person.profile(cc)`), kept across a
   move away and back. The pack's own code may ask for a person's record before the country connects
   (`person.country_record(cc)`; `make=False` only reads): the record is kept aside and becomes the profile on
   connection, and a person nothing asks about has none. A profile hears of a marriage (`on_marriage(spouse)`) and of
   the end of the year a spouse died (`on_widowhood_over()`), for elections that follow them (the U.S. filing
   status), and of a child that `Person.add_child` adds (`on_child(child)`; Canada counts it in the benefits still to be paid). The rest of a run's state goes in `model.country_state(cc)` (**Per-run state**, below).
9. **Frame columns** (`frame_columns=`): the country's own model-frame columns, as `FrameColumn`s: an agent stat
   placed after a column it names and reported by the agent classes it names, or a `capture` function (see
   [Outputs](#outputs)). A callable slot is called once per registration and its columns kept until the country
   registers another value, so it must return the same columns whenever it is called.
10. **Economy.** The currency's series (the config's `economy.currencies.<CODE>`) and an exchange rate to the
    reporting currency (`economy.fx.pairs`; two other currencies convert through it). A spec can override both
    (`economy.currencies`, `economy.fx`). A pack's realized exchange-rate history is its `realized_fx` slot, in the
    format of `config/data/realized_fx.yaml` (read by a pair in `realized` mode beside that file), not an edit to
    the neutral file; a pair, or its inverse, belongs in one source only.
11. **Invariants, tools, the reconciler and legacy outputs.** `invariants` adds the pack's own year-end checks,
    `supported_tools` the tools built on its law, and `reconciler` its reconciliation of a simulated year with the
    forms a household filed there (**Invariants**, **Tools** and **Reconcile** under [Outputs](#outputs)).
    `frame_replaces_neutral` and `legacy_return_keys` keep a legacy output shape (see [Outputs](#outputs)); a new
    pack leaves them False.
12. **Legacy spellings** (`aliases=`): an `AliasTable` (`people/country_profile.py`) of attribute names the pack
    installs on neutral classes, by class name: `Person`, `Family`, `PaymentUnit`, `IncomeLedger`, `LongTermCare`,
    `LifeModel`, `YearContext`, `FinancialConfig`, `Dependent` and `Mortgage` accept them. An `Alias` reads an
    attribute of the person's record for the country (`Alias.profile`), an attribute or method of the payment unit's
    filing unit for it (`Alias.filing_unit`), or a pack function of the object (`Alias.function`, installed as the
    method itself or a property). A name the class already has, or another country's alias, refuses the
    registration. The U.S. keeps its legacy names this way ([The United States pack](#the-united-states-pack)); its
    own code reads the profile, the filing unit and the functions directly, and code outside the pack uses the
    neutral API. A new pack should not add legacy spellings; the stub ZY declares one (`person.zy_withheld`) so the
    mechanism is exercised.
13. **Tests and docs.** A hand-worked worksheet test in the style of the household goldens, strict checks with
    conservation per currency, and a section here. Run the guards and the acceptance tests
    (**The guards and the acceptance tests**, below): no module outside the packs may import the pack, name its country
    or currency code, read its config paths or use its legacy spellings. Money in neutral text (event messages,
    validator findings, errors) is written in the amount's own currency, never with a bare `$`:
    `currency.format_money(x, currency)` (`model.format_money(x)` for an amount in the reporting currency), or
    `currency.format_amount(x, currency, spec)` where text keeps the layout of an f-string such as `f"${x:,.0f}"`
    (`$-5`, where `format_money` writes `-$5`). Regenerate the docs
    (`make -C docs generated`).

### `Country` slots

Every slot of `Country` (`life_model/countries/__init__.py`) and what a pack that leaves it out gets. The slots are
type-checked when the `Country` is made.

| Slot | What it is | Default |
|---|---|---|
| `code`, `name`, `currency` | The ISO 3166-1 code, the display name and the `Currency` (registered with the country). | Required. |
| `region_field`, `regions`, `region_aliases` | The spec key of the country's regions, their codes, and other spellings of them (given together). | No regions. |
| `config_model` | A `CountryConfigModel` subclass: year-keyed constants, projection, `cost_levels()`. Only one registered pack's may extend `BaseFinancialConfigModel` (the `FinancialConfig` tree); a second is refused. | None: `model.country_config(cc)` raises `MissingCountryConfigError`, and the country has no cost levels. |
| `tax_system` | The `TaxSystem` ([The protocol](#the-protocol)); its `country` and `currency` must be the pack's. | None: the country taxes nobody. |
| `account_kinds` | A tuple of `AccountKind`s, or a zero-argument callable returning one. | No kinds. |
| `public_pensions` | `PublicPension` programs, each the country's, with names unique across countries. | No programs. |
| `health_system` | The residence country's public coverage and care hooks (`HealthSystem`). | None: `NoHealthSystem`, and the validator's `no_public_health_model`. |
| `property_rules` | The property country's rules (`PropertyRules`). | None: no mortgage insurance, transfer tax or probate; the validator's `no_property_rules`. |
| `mortality_table` | The residence country's life table (`MortalityTable`). | None: `q = 0`, and `no_mortality_table` for stochastic mortality. |
| `realized_economy` | The currency's realized-economy series. No engine code reads it: the backtest reads `config/data/realized_economy.yaml`, by currency. | None. |
| `realized_fx` | The pack's realized exchange-rate history: a mapping, or a zero-argument callable returning one, of `"BASE/QUOTE"` tables in the format of `config/data/realized_fx.yaml` (`monthly` and `annual_average`, units of the quote per unit of the base), read by an FX pair in `realized` mode (`fx.realized_fx`) beside that file's tables. A pair found in two places (the file and a pack, two packs, or a pair and its inverse) is a `ValueError` naming both when the pair is read. | None: no history. |
| `spec_fragment` | A zero-argument callable returning the pack's `SpecFragment` (the next table). | None: the spec has no region field, block, kinds or events for the country. |
| `profile_factory` | `(person, code) -> CountryProfile`: a person's record for the country. | A plain `CountryProfile`. |
| `frame_columns` | The country's model-frame columns (`FrameColumn`s and titles of core columns it owns, or a zero-argument callable returning them, called once per registration). | None. |
| `order` | Where the pack sorts among the discovered packs. | 100 (the U.S. is 0, Canada 10). |
| `simulated` | Whether a person may live in the country (`require_supported`). | False. |
| `check_region` | `(model, region) -> None`: the pack's check of a region a person lives in. | None: a region must be a code of the table, not an alias. |
| `invariants` | `(name, check, after)` triples run after the invariant `after` names. | None. |
| `supported_tools` | The tools beyond the every-country ones that support a household there. | None. |
| `reconciler` | `(spec, year, *, actuals, seed, checks) -> report`. | None: `reconcile` refuses the household (`InputError`). |
| `frame_replaces_neutral` | Legacy output shape: the country's own columns stand in for the neutral ones. | False. |
| `legacy_return_keys` | Legacy output shape: the country's returns also answer the two-part `(year, unit_id)` keys. | False. |
| `retirement_event_age` | `(person) -> float or None`: the age of the residence country's retirement-age event. | None: no event. |
| `aliases` | An `AliasTable` of legacy attribute names on neutral classes. | None. |

The country's config model fills its own hooks on `CountryConfigModel` (`config/models.py`): `data_package` (the
package whose `data/*.yaml` it loads; None: every field has a default), `published_years()` (none),
`indexes_unpublished_years()` (False: a year past the table is frozen), `for_year(year, inflation_factor)` (the
config itself) and `cost_levels()` (None: no cost levels, so a household that relies on them is the validator error
`missing_cost_levels`).

### `SpecFragment` slots

A fragment (`life_model/spec/fragments.py`) is the country's part of the household spec. Every slot but `country`
is empty by default.

| Slot | What it is |
|---|---|
| `country` | The country's code (None for the core fragment, `spec/core_fragment.py`). |
| `region_help` | What a spec writer should know about the region codes (which have a tax pack, a default), added to the description of the region field on `Residence`, `Person` and `MoveEvent`. |
| `item_blocks`, `block_field` | Blocks on neutral items, `{schema model name: block model}`, each at `<block_field>` of that model (`jobs[].canada`, `people[].tax_history.canada`). |
| `accounts`, `account_kinds` | Account models with a `kind` literal, and the codes of registered kinds written as the generic `{kind, country}` entry. An account of one of the models is in the fragment's country without saying so, wherever its owner lives, and naming another country is the validator error `account_kind_country`. |
| `account_builders` | `{kind: (AccountBuild) -> account}` for each of `accounts`; an account of a kind without one is refused when the household is built. |
| `events`, `event_builders` | Event models with an `action` literal, and `{action: (FragmentEventContext) -> LifeEvents}`; an event without a builder is refused when the household is built. |
| `event_accounts` | `{action: field names}`: the fields of `events` that name accounts by id (`{"fhsa_transfer": ("account", "to")}`). Such an event fires after the `add_account` event of its day that opens the account, and one dated before it is the validator error `event_order`. |
| `public_pensions` | Public pension entry models with a `program` literal, items of `people[].public_pensions`. |
| `elections` | Tax election models with an `election` literal (`schema.ElectionBase`), items of `tax_elections`. |
| `documents` | Tax document models with a `form` literal, items of `actuals.<year>.documents`, which the country's `reconciler` reads. |
| `after` | `{kind or action: the kind or action it follows}`: where the fragment's models go in the assembled unions. Unnamed ones follow everything assembled before them. |
| `legacy_fields` | Spec paths of the country's fields at the top level or on a neutral model (`people[].residency[].state`, `people[].healthcare.medicare`), shown in its docs section. A path another registered fragment keeps refuses the registration, so `spec.residence.legacy_owner(path)` names one country. |
| `fields` | The fields of the neutral models that the country's rules read and not every country's do, each a `CountryField` with its spec path, the values it is about (all, when none is given), whether it is a term of the country's own law (then it is one of the `legacy_fields` without being listed there) and for whom or what it is read (`FIELD_READ_FOR`): an `item` in the country, a `resident` of it, somebody it has `taxed`, or somebody `tied` to it. Where no country that reads a field is concerned, the validator warns that the field is not used (`unused_field`), or refuses it with the code in `refused`: a term of one country's law is never silently ignored, or applied, in a household of another. Canada's: `housing[].municipality`, a purchase's `first_time_buyer` and `people[].last_lived_in_own_home`. |
| `person_builders` | `{stage: (PersonBuild) -> keyword arguments or None}`, by `BUILD_STAGES`: `person`, `job`, `work`, `insurance`, `plans`, `healthcare`, `public_pensions`, `policies`, `marriage` (whose `item` is the spec's marriage entry or `marry` event). |
| `extractors` | `{stage: (PersonExtract) -> fields, entries or None}`, by `EXTRACT_STAGES`: `meta`, `policy_accounts`, `job`, `work` (a business in `jobs`), `accounts`, `account` (each registered account, for a country's block as it is now), `insurance`, `healthcare`, `public_pensions` (without one, the entries the profile holds are written back), `tax_history` (the country's block of the person's), `person`, `marriage`, `household` (household-level fields such as `estimated_payments`), `events` (last, for a household saved during a run: the events of `household.events` that do nothing by now, which are left out). |
| `checks` | Validator checks `(spec, config) -> findings`, run after the neutral ones. |
| `check_points` | `{point: fn}`, by `CHECK_POINTS`: `run:countries`, `person:retirement_age`, `person:policies`, `person:pensions`, `event`, `run:growth`, `run:children`, and for a built model `model_person:start`, `model_person:retirement_age`, `model_job:salary`. |
| `warning_codes` | The codes of the warnings that `checks` and `check_points` give. `meta.accepted_warnings` can name these beside the validator's own; a code nobody has is the error `unknown_warning_code`. |

### Which systems are asked, and in what currency

Every row of the hook table below follows these rules.

**Connections.** `TaxSystem.connections(person, year)` gives the months a system taxes a person, each `RESIDENT`
(they live in its country), `CITIZEN_ABROAD` (a citizen it taxes while they live abroad) or `NONRESIDENT` (taxed only
on what is sourced or situated in its country). A system connects a person only through a tie to its country: a
residence, a citizenship, or something of theirs situated there (income sourced there). A person's ties are the
countries of `person.profiles`: every residence on their timeline, every citizenship and every agent given an
explicit jurisdiction connects its country (an agent without one sits in its owner's residence), and so do the
person's public pension entries and tax elections in the spec and a record the country's own code keeps for them (a public pension record).
Every country a person is tied to is one the model involves (`model.countries`). All of these but one that somebody is only a
citizen of, and that does not tax its citizens abroad (`TaxSystem.taxes_citizens_abroad`), may tax or hold money
(`model.money_countries`): with two of them the model holds money in the currency of each (`model.multi_currency`). A U.S.
resident who is also a Canadian citizen, with nothing in Canada, has the output of any U.S. household.

**Who is asked.**

- Neutral code asks only the **involved systems**: `tax_coordinator.involved_tax_systems(model)`, the tax systems
  of the countries the model involves, in registry order. A registered country the model never involves is never
  asked about anyone in it, so a system may report `NONRESIDENT` for everyone it does not tax as a resident or
  citizen (the U.S. does) without being asked about another country's household. The coordinator's connections,
  `taxing_systems`, `basis_keepers` and `death_tax_systems` all start from it.
- **Every system taxing a person** in a year is `account.classes.taxing_systems(person, year)`: the involved
  systems whose `connections` to the person are not empty. A question neutral code asks on every system's behalf goes
  to these (a gift's exclusion, a pension's basis exclusion, a home sale's exclusion, an annuity's additional tax, a dependent's income test
  with no country named, the grandfathered caps a mortgage lists), and each system answers for the kind of
  connection it has: the U.S. answers `gift_exclusion` with None for a donor it taxes only as a non-resident.
- A question a system's own return asks names that system's country and is that system's alone:
  `Dependent.qualifies(year, "US")`, `Mortgage.grandfathered_cap_for("US")`, `Mortgage.acquisition_split("US")`.
- **The residence country** is the country the person lives in that month, and **the situs** the country an item
  is in: a job's country (the work system), an account kind's country, a pension's, a payer's, a loan's or a home's.
- One check of a payment unit, `on_payment_unit`, goes to every registered system, which answers only for the people it
  taxes.

**In what currency.** An amount a hook takes or returns is in the answering system's currency
(`TaxSystem.currency`), except a part of an agent's own amount, which stays in the agent's currency:
`pension_exclusion` is a part of each payment, in the pension's currency; `annuity_withdrawal`'s `taxable` is in
the annuity's (a system that records in its own currency converts it at the month of the withdrawal), and
`unrecovered_basis`'s `amount` in the contract's; and
`Mortgage.acquisition_split` gives balances in the mortgage's. The caller converts with `model.fx` before it compares
or records: a trust's gifts into each asking system's currency, each at the month it was made; a dependent's gross
income at the year's average rate; a home sale's exclusion into the home's currency at the sale month's rate; a
student loan's adjusted income into the loan's currency at this month's rate. An amount already in the right
currency is never converted, so a one-currency model computes exactly what it would without the rule.

### Tax system hooks and who is asked

A tax system implements `TaxSystem` (`life_model/tax_system.py`) and usually inherits `TaxSystemDefaults`, which
fills every optional hook. Each hook is asked of a particular system, by the rules above.

| Hook | Asked of | Default (`TaxSystemDefaults`) |
|---|---|---|
| `country`, `currency`, `calendar` | (attributes) | Required. |
| `connections` | Every involved system (`involved_tax_systems`), for every member of a payment unit, and for any person a hook asks about (`taxing_systems`, `death_tax_systems`, `keepers_taxing`). | Required. |
| `filing_units`, `compute`, `settle` | Each system connected to a payment unit's members (its coordinator). | Required (`settle` raises `NotImplementedError`). |
| `preview`, `prepare_year_end`, `realize_gains`, `expected_unpaid`, `region_packs`, `household_pass`, `pays_during_year`, `benefits`, `household_benefits` | The same, from the coordinator. | `compute(...).total`; nothing; nothing; 0; none; None; False; none; each unit's `benefits`. |
| `pays_instalments`, `instalments`, `balance_labels`, `benefit_recipient` | The payment unit, of the systems it pays. | False; required; `TaxDue:<id>:<cc>` and `TaxRefund:<id>:<cc>`; the recipient while alive. |
| `treatment` | Every system taxing the owner (the most-taxed treatment wins); the kind's own country when none has a view. | Required. |
| `withholding` | The owner's residence system, for each paycheck. | Required. |
| `payroll`, `covered_earnings` | The job's country (the work system). | Required; the programs of the payment's payroll items, else `covered_programs(job)` (none). |
| `withholds_from` | Both of the above, before a paycheck. | True. |
| `record_withholding` | The system whose items were posted. | Nothing recorded. |
| `withdrawal_withholding`, `inherit_deferred` | The account kind's country. | None withheld; nothing (the accounts pass as they are). |
| `withholds_at_payment`, `payment_withholding` | The payer's country (a pension or a public pension claim). | False; none. |
| `pension_exclusion` | Each system taxing the owner of an employer pension with an employee basis, once, at the first payment it taxes (at commencement for the systems taxing the owner then). The tax-free part of each payment, in the pension's currency; each system recovers the basis on its own (`Pension.monthly_exclusions`, `Pension.remaining_bases`, by country code; less what the payments since a `payout_start` recovered before the run), and each payment's income entry carries every system's part (`IncomeEntry.taxable_for`; see "Income" under [The protocol](#the-protocol)). | 0: every payment taxable. |
| `home_sale_shares` | Every system taxing the owner the home is listed under that year, at a home sale. | The whole gain on that owner's return, less `housing_items`'s `sale_exclusion`. |
| `housing_items` | Every system taxing the seller that year, at a home sale, for its `sale_exclusion` (`Home.sale_exclusions()`); in the system's currency, converted into the home's at the sale month's rate. Each system taxes the gain less its own part. A pack whose `housing_items` raises `CountryFeatureMissing` (one with that feature not filled in) stops a sale by anyone it taxes, resident or not. | `HousingItems()`: nothing allowed. |
| `dependent_income_limit` | Every system taxing the supporter that year (`Dependent.qualifies(year)`: the dependent qualifies when each finds the income under its limit), or only the country named (`Dependent.qualifies(year, cc)`, a system's own return). In the system's currency; the income is converted at the year's average rate. | None: no income test. |
| `gift_exclusion`, `record_taxable_gift` | Every system taxing the grantor that year, at each gift to an irrevocable trust (`Trust.fund`); `record_taxable_gift` only of a system whose exclusion is not None, with the part of the year's gifts newly above it. In the system's currency; the gifts are converted, each at its month. | None (no gift tax); nothing recorded. |
| `mortgage_grandfather_month` | Only the system whose grandfathered balance is read, when it is read (`Mortgage.grandfathered_cap_for(cc)`; a system's return reads it through `Mortgage.acquisition_split(cc)`). `Mortgage.grandfathered_caps` lists the caps of the systems taxing the borrower that year. The answer depends on the loan, not on where the borrower lives; `Mortgage.set_grandfathered_cap(cc, value)` overrides it. | None: no grandfathered balance. |
| `annuity_withdrawal` | Every system taxing the owner that year, at a deferred annuity's withdrawal before it is annuitized; `taxable` is in the annuity's currency. | Nothing recorded. |
| `annuity_exclusion_ratio` | The annuity contract's country's system, when its payments begin (for a contract already paying, on its terms at `payout_start`, else at the start of the run: `annuity.payout_terms`), unless the untaxed share is stated (`exclusion_pct`). A fraction. | None: the basis over the payments expected on the life table that prices the contract. |
| `unrecovered_basis` | Every system taxing the recipient that year, when a death (or an heir's last guaranteed payment) ends an annuity's or a pension's payments before they returned its basis; `amount` is in the contract's currency, a pension's the part that system had still to recover. | Nothing recorded. |
| `adjusted_income` | The student loan's country's system, for the Repayment Assistance Plan's payment. In the system's currency, converted into the loan's at this month's rate; a loan whose country reports None raises a `ValueError` naming it. | None: no such measure. |
| `return_household` | The same, with `adjusted_income`: whose income that is (a couple on a joint return share the plan's payment by their federal student debt) and the dependents who reduce the payment. | `ReturnHousehold((person,))`: the borrower alone, no dependents. |
| `stock_purchase_limits` | The job's country's system, when an employee stock purchase plan is made and at each purchase, and by the spec validator. In the system's currency. | None: no limit. |
| `on_emigrate`, `on_immigrate` | The old and the new residence country, at a move. | Nothing. |
| `on_death`, `basis_at_death` | Every system taxing the decedent as a resident or citizen in the death month (`death.death_tax_systems`); `basis_at_death` only when someone inherits. | Nothing; None (basis carried over). |
| `end_deferred` | The account kind's country, at a death with no one to inherit. | Nothing. |
| `estate_tax` | The same, then each system with `taxes_nonresident_estates` whose country holds part of the estate. | None. |
| `capital_gain` | A system's own deemed disposition. | Required. |
| `record_basis` | Each involved system with `keeps_basis` (`basis_keepers`) connected that year to the account's owner or joint owner (`keepers_taxing`). | Nothing recorded. |
| `prospective_gain` | Each system taxing the payment unit that has `keeps_basis`, while the waterfall sizes the December sale that pays the year's tax: for each brokerage account the sale would draw. `amount` is in the account's currency, the answer in the system's; the caller gives each of a joint account's owners half. | None: the engine's gain on its first lots. |
| `part_of_joint_balance` | The system of a joint return that a decedent is on with a surviving spouse, when the estate is valued: this year's return on the income by the death, and last year's while its balance or refund is not settled. | None: in proportion to `TaxResult.by_member`. |
| `on_payment_unit` | Every registered system, when a payment unit is built. Each answers only for people it taxes. | Nothing. |
| `pays_separately` | Every involved system, for both spouses, when a family decides whether a couple shares its waterfall (`Family.shares_waterfall`): one answer of True for either keeps their money apart. | False. |
| `payroll_checks` | Each involved country's system (the `payroll_maximums` invariant). | None. |
| `explain_section` | Each return's system, in `explain()`. | The neutral paragraph (`neutral_explain_section`). |
| `load_return` | The system whose pack sets `legacy_return_keys`, when a saved result is loaded. | Raises `NotImplementedError`. |

Flags a system may set: `payroll_on_return` (False: the contributions withheld for it are added to the neutral
`Payroll Contributions` column), `keeps_basis` (False), `home_costs_in_basis` (False: a home's cost is its price; True
adds the closing costs and the transfer tax of a purchase, when the system is the first one taxing the buyer),
`credits_foreign_tax` (True), `taxes_citizens_abroad` (False),
`return_sources` (none: the `source` of each entry the system's return posts on the income ledger for itself, such as a loss it nets
against gains; no other system's return has them, `life_model.cross_border.entries_for`),
`last_return_at_death` (True: it can figure a last return at the death; see [Death and estate](#health-mortality-death-and-property))
and `taxes_nonresident_estates` (read with a False default). The other protocols have defaults too:
`HealthSystemDefaults` (no coverage, premium, curve, care program or subsidy, `reimburse_medical` 0, no waiting
period, `covers_abroad` False), `PropertyRulesDefaults` (nothing charged, and `mortgage_insurance_ltv` None: mortgage
insurance runs while the loan does), `PublicPensionDefaults` and `CountryProfile`'s `on_marriage`,
`on_widowhood_over` and `on_child` (no-ops). The health system is the residence country's (`HealthSystem.advance_premium_credit`
is the policy's country's and `reimburse_medical` is asked of every country the model involves); the property rules
are the home's country's.

### Per-run state

A pack's registered parts (its tax system, programs and hooks) are process-wide singletons that every model shares:
Monte Carlo trials, `compare` and a second run in one process all use them. They hold no state of a run. A person's
state goes in their profile (`person.profile(cc)`, or `person.country_record(cc)` before the country connects), and
the rest (a tax system's own basis record, its deemed dispositions, a household pass's cache) in
`model.country_state(cc)`, a dict the model keeps for the pack.

Monte Carlo's worker processes import the packs afresh, so a worker knows only the packs discovered there and the
registry's own default country. `run_montecarlo` writes the household's default country (`meta.default_country`,
else the registry's in the parent, as `set_default_country` left it) into the spec it hands the trials, so a worker
builds the household `workers=1` would. When the process pool fails (an object in the model that cannot be pickled,
or a worker that lacks something registered only in the parent, such as a pack a test registered), the trials run
again in the parent process, with a `RuntimeWarning` naming the error.

### The stub packs as a worked example

The stub packs ZZ and ZY (`life_model/tests/stub_countries/`, registered by the tests with
`register_country(country, test_only=True)`) fill every slot and hook the U.S. pack fills, each with a rule simple
enough to check by hand, so they are the shortest worked example of each one:

- `zz.py` and `zy.py`: the `Country`, the tax system, the profile, the public pension, the health system (ZZ's subsidy
  and care aid), ZY's property rules and region packs, ZZ's invariant, tool and reconciler, ZY's alias
  (`person.zy_withheld`);
- `accounts.py` and `treatments.py`: account kinds with each room model, ranks and penalties;
- `employer_plans.py`: a group plan on a registered account;
- the fragments: each stub's `spec_fragment` lists its registered kinds (`accounts.stub_fragment`), and the spec
  tests register fuller ones through the same API: public pension entries, a tax election and events with their builders
  (`tests/test_spec_country_hooks.py`), and an account kind with its builder, every build and extraction stage and
  check points (`tests/test_spec_fragment_parts.py`).

`full_zz_system()` and `full_zy_system()` turn on their optional rules ([The stub countries](#the-stub-countries)).
`tests/test_stub_capabilities.py` runs each hook the U.S. uses through a stub, and
`tests/test_stub_country_mechanisms.py`, `tests/test_two_country_exit.py` and `tests/test_country_hooks.py` work them
through households with hand-worked worksheets.

### The guards and the acceptance tests

- **The neutral audit** (`tests/test_neutral_audit.py`) scans the source of every module under `life_model` except
  the packs and the tests for three kinds of violation, keyed by module, scope (the module-level function or class),
  kind and target:
  - `import`: an import of a pack, or of U.S. code at a legacy path outside the pack (an alias module's target
    included); a dynamic import whose name folds to a constant (`importlib.import_module(...)`,
    `import_module(...)`, `__import__(...)`); and a `getattr`, `hasattr`, `setattr` or `delattr` whose constant name
    is a pack's subpackage (`getattr(countries, "u" + "s")`);
  - `literal`: a string equal to a registered country or currency code, or a string expression that folds to one
    (`"U" + "S"`), counted once (a docstring is prose and allowed);
  - `config`: a read of a country's config: `model.config`, `year_config`, `config_for_year`,
    `tax_params_for_year`, the `tax_years` table or `tax_year(...)` of a config or a model, a country-only section
    (`tax`, `social_security`, `retirement`, `healthcare`) of anything named like a config but `base_config`, or
    anything but the container's own attributes off `model.financial_config`; the same reads spelled with a
    `getattr`-family call and a constant name, or made off a plain name assigned the model (`m = self.model;
    m.config`) or its `financial_config` in the same scope.

  What it finds must match `tests/neutral_audit_allowlist.py`'s `ALLOWLIST`, which only shrinks: a new violation
  fails, and so does a stale line. It holds only the [final exception list](#what-neutral-code-may-name).
  **Tier B**: a second scan flags neutral code that uses a registered pack's legacy spelling on a neutral class, an
  attribute read or write (or a `getattr`-family call with a constant name) whose name is in a pack's `AliasTable`
  (`person.filing_status`, `unit.agi()`). The legacy config accessors are left to the `config` rule. A name a
  neutral class also defines for itself goes in `TIER_B_SHARED` with its reason (a test checks that a neutral class
  defines it); any other use is matched against `TIER_B_ALLOWLIST`, which only shrinks like `ALLOWLIST`. **What the
  scans cannot see:** they read the source, so they miss a name computed at run time (a variable, a format with a
  non-constant field, a lookup in a table), the model reached through a container, an attribute, a parameter or
  another scope, a `getattr` or `import_module` under another name, and `exec` or `eval`. They guard against the
  usual spellings; they are not a proof, so a review still checks that neutral code reaches a country only through
  the registry, a residence, an account's kind or a tax system.
- **The acceptance tests** (`tests/test_equal_footing.py`): a household in a stub default country runs with nothing
  from the U.S. (no U.S. config, profile, column, currency or wording); an interpreter without the U.S. pack imports
  and runs it; the generated docs label neutral fields, constructors and columns neutrally; every slot and hook the
  U.S. pack fills, a stub pack fills too; and packs are discovered and shipped by pattern.
- **Discovery** (`tests/test_pack_discovery.py`), **import isolation** (`tests/test_import_isolation.py`: every
  module and legacy path imported first in a fresh interpreter, with the known import cycles listed) and **alias
  modules** (`tests/test_alias_modules.py`).

## The protocols and who owns which rule

**Rule ownership.** A rule belongs to whoever makes it:

- a **tax system** owns how it taxes people: their connections, returns, credits, payroll contributions and
  withholding, the treatment of every account kind it has a view of, deaths (deemed dispositions, step-ups, estate
  tax) and the tax side of a move (departure and arrival rules);
- a **product's country** owns the product: an account kind's room, eligibility, required withdrawals, conversions
  and successor are the kind's country's wherever the owner lives (a TFSA is Canadian in France too);
- the **residence country** owns public health coverage and the mortality table;
- the **property's country** owns the property rules (mortgage insurance, transfer tax, probate);
- the **work country's** system (the job's own country's: its `jurisdiction`) decides a job's payroll and the pension
  coverage it earns, reading where the work is done (`Job.work_country`: the owner's residence for a remote job);
- the **household** owns how it pays: one payment unit, one waterfall, whatever systems tax its members.

| Protocol | Module | Slot | What it is |
|---|---|---|---|
| `TaxSystem` (+ `TaxSystemDefaults`) | `tax_system.py` | `tax_system` | Connections, returns (`TaxResult`), settlement, payroll and withholding, treatments, deaths, moves. |
| `TaxCalendar` | `tax_system.py` | `TaxSystem.calendar` | Tax year end, settlement month and day, instalment dates, benefit years. |
| `AccountKind`, `AccountRules` | `account/rules.py` | `account_kinds` | A product's room, eligibility, required withdrawals, conversions, successor, currencies. |
| `AccountTreatment` | `tax_system.py` | `TaxSystem.treatment` | How a system taxes a kind: deductibility, growth, withdrawals, penalty, waterfall classes. |
| `PublicPension` (+ `PublicPensionDefaults`) | `public_pension.py` | `public_pensions` | Eligibility, claim range, benefit, spousal and survivor rules, indexation, records. |
| `HealthSystem` (+ `HealthSystemDefaults`) | `health_system.py` | `health_system` | Public coverage, premiums, out-of-pocket bands, long-term care. |
| `MortalityTable` | `mortality_table.py` | `mortality_table` | The year's probability of death by age and sex. |
| `PropertyRules` (+ `PropertyRulesDefaults`) | `property_rules.py` | `property_rules` | Mortgage insurance, transfer tax, probate. |
| `Treaty`, `Totalization` | `countries/treaties/` | (registered per pair) | System ordering, articles, deferral recognition, re-sourcing and linked pension periods ([moving-between-countries.md](moving-between-countries.md)). |
| `SpecFragment` | `spec/fragments.py` | `spec_fragment` | The country's spec models. |
| `CountryProfile` | `people/country_profile.py` | `profile_factory` | A person's state for the country. |
| `FrameColumn` | `frame_columns.py` | `frame_columns` | The country's own model-frame columns. |

## Paying and filing

Paying and filing are separate.

- A **payment unit** (`PaymentUnit`, `people/payment_unit.py`) is a single person, or a married couple who pool
  their money. It pays the month's bills and, at the year's end, every system's tax, through one household
  waterfall. `TaxUnit` is its U.S. name (`countries/us/tax_unit.py`, also importable from
  `life_model.people.tax_unit`). Grouping is the household's rule, not any tax
  system's: `Family(shared_waterfall=)` is True (a couple always shares one waterfall), False (each member pays
  alone) or None, the default: a couple shares one unless an election of a system covering them keeps their money
  apart (`TaxSystem.pays_separately`; the U.S. married-filing-separately election, for spouses the U.S. taxes as
  residents or citizens). So a U.S. couple filing separately pays separately, and a couple in a country
  that files everyone individually (the ZY stub, Canada) shares one waterfall.
- A **filing unit** (`FilingUnit`) is the people who file one return in one system for one year. Each system
  groups the people it taxes its own way: the U.S. files joint or separate, head of household or qualifying
  surviving spouse, and its `FilingUnit.state` is a `USFilingUnit` (`countries/us/filing_unit.py`), which owns the
  U.S. return. For a U.S. household, the payment unit and its one U.S. filing unit hold the same people.

Each payment unit has a **tax coordinator** (`TaxCoordinator`), which asks the tax system of every country the
model involves who it taxes and runs them.

## The protocol

A country's `Country.tax_system` implements `TaxSystem`, a `typing.Protocol`. `TaxSystemDefaults` supplies
the optional methods.

| Method | What it answers |
|---|---|
| `connections(person, year)` | The months the system taxes the person, as `Segment`s tagged `RESIDENT`, `NONRESIDENT` or `CITIZEN_ABROAD`; only through a tie to its country (see **Which systems are asked, and in what currency** under [Adding a country](#adding-a-country)). |
| `filing_units(people, year, household)` | The returns the people file. |
| `compute(unit, year, inputs)` | The return, as a `TaxResult` in the system's currency. |
| `preview(unit, year, inputs)` | `compute(...).total`, cheaply: the waterfall's sizing question. A system that withholds from the withdrawals a December lump is paid with (Canada) gives what is left to pay after it. |
| `prepare_year_end`, `realize_gains` | The year-end ledger steps (the U.S.: half of SE tax, capital-loss netting). |
| `settle(unit, year, inputs, *, paid_as_you_go)` | Records the year's return and returns a `YearEndSettlement`: the bill lines the payment unit pays. |
| `expected_unpaid(unit, year)` | Tax owed so far beyond what was withheld or paid. |
| `payroll(job, pay)`, `withholding(job, pay)` | The payroll contributions of a job in this country, and the income tax withheld for a resident. |
| `withholds_from(job)` | Whether the system takes anything from the job's pay: a cheap check before a paycheck's `Pay` is figured. Default True. |
| `record_withholding(job, items)` | Records the system's posted items (from pay, a withdrawal or a payment) toward the year's return; `job` is the payer. |
| `covered_earnings(job, wages, items, kind=)` | The public pension coverage one payment by a job in this country earns (see [Public pensions](#public-pensions)). |
| `pays_during_year`, `pays_instalments`, `instalments`, `balance_labels` | Paying as you go: whether the unit pays during the year, whether a person pays instalments (a cheap check), the instalments, and the labels of the year's balance due or refund. |
| `payroll_checks(model, year)` | The year's payroll items to check against their maximums (the `payroll_maximums` invariant). |
| `region_packs(unit, year)` | The regional taxes that apply to the return (the U.S.: its states). |
| `on_death`, `basis_at_death`, `estate_tax` | A death's rules, a decedent's asset basis and the estate tax (see [Health, mortality, death and property](#health-mortality-death-and-property)). |
| `inherit_deferred(decedent, beneficiary, accounts)` | The successor rule for the decedent's accounts of the country's kinds passing to someone other than the spouse (the U.S.: a 401(k)'s and a traditional IRA's pre-tax and after-tax money under `estate.inherited_pretax_mode`, Roth money into an inherited Roth account, the rest of the year's required minimum and an HSA's value as the heir's income). Default: nothing. |
| `end_deferred(decedent, accounts)` | The rule for the decedent's accounts of the country's kinds when no one inherits: it books what is income of the last return (the U.S.: an HSA). Default: nothing. |
| `pension_exclusion(pension)` | The tax-free part of each monthly payment of an employer pension whose owner made after-tax contributions (`Pension.employee_basis`), in the pension's currency (the U.S.: the Simplified Method), by the ages at its `payout_start` when it has one (`Pension.age_at_payout_start`). Default: 0, every payment taxable. |
| `housing_items(home, person, year)` | A home's tax items, `HousingItems(deductible_interest, sale_exclusion, deductible_insurance)`, in the system's currency; `home` None figures them over every home the person owned this year (the U.S.: §163(h)(3), with mortgage insurance premiums from 2026, and §121). |
| `home_sale_shares(home, gain, year)` | Whose returns a home sale's `gain` (after the selling costs, in the home's currency) is on, and what each excludes: a `HomeSaleShare(person, gain, exclusion)` for each owner. Default: all of it on the return of the owner the home is listed under, less `housing_items`'s `sale_exclusion`. |
| `dependent_income_limit(dependent, year)` | The gross income, in the system's currency, at or above which a dependent is not a qualifying relative (the U.S.: §152(d)(1)(B)). Default: None, no income test. |
| `gift_exclusion(donor, year)`, `record_taxable_gift(donor, year, amount)` | The gifts to one recipient a year that use none of the donor's lifetime exemption, and the system's record of the excess, both in the system's currency (the U.S.: the annual exclusion for a donor it taxes as a resident or citizen, None for a non-resident; the excess recorded as `estate_exemption_used` on the U.S. record). Default: None, no gift tax. |
| `mortgage_grandfather_month(mortgage)` | The `(year, month)` on or before which a home loan's origination keeps its balance under the system's earlier interest-deduction limit (`Mortgage.grandfathered_cap_for(cc)`; the U.S.: debt incurred by 2017-12-15 keeps the $1,000,000 limit). Default: None. |
| `annuity_withdrawal(annuity, taxable)` | Records the additional tax the system levies on a deferred annuity's withdrawal before it is annuitized, whose taxable part is `taxable`, in the annuity's currency (the U.S.: the §72(q) additional tax, converted to dollars at the month of the withdrawal, on the owner's ledger). Default: nothing. |
| `annuity_exclusion_ratio(annuity)` | The part of each payment of an annuity that recovers its basis untaxed, by the tables the system's law prescribes (the U.S.: Treas. Reg. §1.72-9 for a contract for one life, `countries/us/annuity_tables.py`; None for a joint one). Default: None, the basis over the payments expected on the life table that prices the contract. |
| `unrecovered_basis(contract, amount)` | Records the basis that the payments of an annuity or pension had not returned when they ended with a life, in the contract's currency (the U.S.: an itemized deduction of the recipient's for that year, IRC §72(b)(3), in dollars). Default: nothing. |
| `adjusted_income(person, year)` | The income the person's income-tested programs measure, in the system's currency: that of the last year before `year` with a filed return, else an estimate from `year`'s income so far (the U.S.: adjusted gross income, a full year's where the return covers part of one, and estimated as a year's at the month's rate, also when the last return was a joint one with a spouse who has died since, `countries/us/earlier_income.py`; read by a student loan's Repayment Assistance Plan). Default: None. |
| `stock_purchase_limits(year)` | `StockPurchaseLimits(discount_pct, value_annual, source)`: the highest discount an employee stock purchase plan of a job in this country can give, and the most stock it can buy a calendar year, valued at the offering date (the U.S.: 15% and $25,000, IRC §423(b)). Default: None, no limit. |
| `return_household(person, year)` | Who is on the return `adjusted_income` reads, `ReturnHousehold(filers, dependents)` (the U.S.: both spouses of a joint return, and the number of its section 152 dependents, with a child born since; this year's when no return is on record). Default: the person alone, no dependents. |
| `on_payment_unit(unit)` | A check when a payment unit is built (the U.S. warns when spouses declare different states). |
| `part_of_joint_balance(person, spouse, result, balance)` | What `person` owes of `balance`, what is left to pay on their joint return `result` with `spouse`, as between the two (negative: they have paid more than their part), in the system's currency: a debt of the decedent's estate, or its property (the U.S.: the joint federal and state tax divided each by what the two would owe of it on separate returns, with each one's own payroll and self-employment tax, less what each has paid; a refund is at most what the return is overpaid by, Treas. Reg. §20.2053-6(f), `countries/us/joint_return.py`). Default: None, `balance` in proportion to each one's share of the tax (`TaxResult.by_member`). |
| `pays_separately(person, year)` | Whether an election in the system keeps a married person's money apart from their spouse's (the U.S. married-filing-separately election); see [Paying and filing](#paying-and-filing). |
| `explain_section(result, names)` | `explain()`'s section for one of the system's returns (see **`explain()`** under [Outputs](#outputs)). |
| `load_return(data)` | One of the system's returns rebuilt from a saved result's `meta.json`, for the system whose pack sets `legacy_return_keys`. |
| `treatment(kind, person, year)` | How the system taxes an account kind, as an `AccountTreatment` (see [Account kinds](#account-kinds)). |
| `household_pass(units, year, inputs)` | For a system that files a payment unit's members on more than one return: their interactions (a credit moved between spouses, pension splitting), one mapping per return, passed as its `TaxInputs.household`. |
| `household_benefits(units, year, household)`, `benefit_recipient(payment, recipient, when)` | A family's benefits, asked once per payment unit with all of the system's returns for it (the default is each return's `benefits`), and whom to pay when a payment falls due: the recipient, another person (the surviving parent after a death) or nobody (the family left the country). |
| `benefits(unit, year)` | Benefits paid through the return (a child benefit), as `ScheduledPayment`s asked for once the year is settled and paid in their months to their recipients, in the system's currency, as non-taxable benefits. |
| `withholds_at_payment(payer, person, category)`, `payment_withholding(payer, person, amount, category)` | The tax a pension or public pension claim of the country withholds when it pays (a payer's income tax withholding, a benefit's recovery tax, a non-resident's source tax), in any model: the cheap `withholds_at_payment` gate (default False) says whether `payment_withholding` is asked. Each item is paid to its sink and recorded with `record_withholding`, the payer as `job`. |
| `withdrawal_withholding(account, amount, *, required=)` | The tax withheld from a withdrawal from one of the country's account kinds (a lump-sum withholding, a non-resident's final tax), paid to the item's sink and recorded with `record_withholding`. |
| `keeps_basis`, `record_basis(change)`, `prospective_gain(account, amount)` | A system's own basis record for taxable accounts (an average-cost pool, its own lot adjustments): told, by value, of every purchase, sale, gift and step-up of an account whose owner (or joint owner) the system is connected to that year, as a `BasisChange`, before the engine's lots change. The system books the year's gains from its record and sets the engine's sale gains (`source="brokerage_sale"`) aside, and answers `prospective_gain` with the gain a sale now would book, so the waterfall sells what the year's tax needs (`PoolBasis.prospective_gain` for a pool). An account's `security` (on each of its lots) lets a record pool identical property across a person's accounts (`PoolBasis(by_security=True)`). |
| `capital_gain`, `on_emigrate`, `on_immigrate` | The gain on a disposition from the system's own basis record, which a deemed disposition asks (the engine does not ask it on a sale), and the departure and arrival rules of a move (a deemed disposition, a step-up). |

`TaxInputs` is what the coordinator passes besides the recorded income: `hypothetical` additions (a
prospective draw or sale, as `(member, IncomeEntry)` pairs), the `foreign_tax` earlier systems levied on the return's
members (`{(country, category): amount}`, in this system's currency; an earlier joint return's tax by each member's
share), `elections` and the household pass's `household`.

### `TaxResult`

A `TaxResult` is one filing unit's return in one system, in that system's `currency`:

| Field | Meaning |
|---|---|
| `income_tax_national`, `income_tax_regional` | Income tax before the credits below (the U.S.: federal less penalties; state). |
| `payroll_employee` | Payroll contributions settled on the return rather than withheld. |
| `credits_nonrefundable_used`, `credits_refundable`, `foreign_tax_credit` | Credits. |
| `other_taxes` | Penalties and surtaxes that are not income tax. |
| `total` | The year's tax. |
| `withheld`, `instalments_paid`, `balance_due` | Paid during the year, and what is left (negative for a refund). |
| `underpayment_penalty` | A penalty for paying too little during the year (the U.S. Form 2210): in `balance_due` and the `Income Tax` column, not in `total`. |
| `marginal_rate` | Percent. |
| `by_member` | Each member's share of `total`, by `unique_id`. |
| `foreign_tax_paid_out` | The tax this system levied on income sourced here from non-residents, `{(category, source_country): amount}`: the next system's credit input. |
| `detail` | The country's own record: the U.S. `TaxReturn`. |

### Income

`IncomeType` is the vocabulary every country shares. An `IncomeEntry` records its `currency` and its
`source_country` (where the income arises), and is written once in the producer's currency. Each system
reads the raw entries, or `IncomeLedger.totals_by_type(currency)`, and converts them with its own rule (the
U.S. and the stub systems convert each entry at the rate of its own month). How a country groups the
vocabulary is its own law: the U.S. groupings (`PREFERENTIAL_TYPES`, `NON_TAXABLE_TYPES`,
`NET_INVESTMENT_TYPES`, the state Treasury-interest exemption) are in `countries/us/income_rules.py`, as functions
of the ledger; `ledger.ordinary_taxable`, `preferential_income`, `net_investment_income`, `fica_wages` and the other
U.S. groupings on `IncomeLedger` are the U.S. pack's alias entries for them. The neutral ledger names no currency:
`IncomeLedger.legacy_currency` is the currency of the system whose pack sets `legacy_return_keys`, and
`legacy_entries()` gives the entries in it (`usd_entries` is its U.S. spelling).

A paycheck's wage entry is booked with the job's characterization: its `amount` is the taxable wages (the gross
pay less the pay parts' pre-tax deferrals and exclusions) and its `fica_wages` the payroll wages. Its `attributes`
carry the paycheck's parts so that a system can characterize the pay by its own rules: `"gross"` (the gross pay) and
each part's pre-tax items by key (`"deferral:401k"`, `"section_125:premiums"`, `"section_125:hsa"`,
`"section_132:commuter"`, ...; see [Account kinds](#account-kinds), "Employer plans and payroll"), in the entry's
currency. The stub ZZ shows both readings: as packaged it taxes the `amount`, and with `wages_at_gross` the gross pay.

An employer pension whose owner has an employee basis is taxed by each system on its own figure. Each system taxing
the owner gives its tax-free part of each payment (`TaxSystem.pension_exclusion`, asked once, at the first payment
that system taxes) and recovers the basis on its own: `Pension.monthly_exclusions` and `Pension.remaining_bases` hold
each system's part and the basis it has left, by country code (`monthly_exclusion` and `remaining_basis` read and set the
first taxing system's, in registry order: the U.S. for a U.S. taxpayer). A payment is booked at its gross
(`IncomeLedger.add_excluding`): `IncomeEntry.gross`, which `received` reads, with each system's excluded part in
`attributes["excluded"]` (by country, in the entry's currency). `IncomeEntry.taxable_for(country)` is the gross less
that system's part (for any other entry, its `amount`); the entry's `amount`, which the system with the two-part
return keys reads (the U.S.), is the gross less that system's part. An entry with no excluded part is booked as
before. A lump sum is one entry for every system: the amount less the basis left (`remaining_basis`), after which
no system has basis left. A system that first taxes the owner after payments start is asked then and starts from the
full basis.

A pension that was already paying when the run starts can say since when (`payout_start`). A system's rule then goes by
the ages at that month (`Pension.age_at_payout_start`), and each system taxing the owner in the first month starts from
the basis less what the payments before the run recovered by its own rule. For the U.S. two lives count by their
combined ages from January 1998 on, and by the pensioner's age alone before (IRS Pub. 575); a start before December 1996
is refused when there is a basis, because the older table of that time is not in the model. The spouse at the start of the
run is taken for the one the pension was elected with, and one who died before it is not counted. Without a `payout_start` the payments count as if they began with
the run: the age then, and an `employee_basis` that is the part not recovered yet.
**A limitation:** a survivor goes on with the untaxed part fixed for the couple, but a household saved after the death of
one of the two (`spec_from_model`) cannot say what it was: the basis left is written, and spread again by the age at the save.

### Regions

A region is a pack of its country's tax system. The neutral layer only asks which apply
(`TaxSystem.region_packs`, `TaxCoordinator.region_packs`), as `RegionPack(system, region, months, pack)`
records. There is no general region format: the U.S. states keep their year-keyed packs (`countries/us/tax/state.py`,
wrapped by `countries/us/regions.py`, which also owns the federal filing-status keys the packs are read by),
and another country's regional tax is its own code.

## Account kinds

An account's *kind* is a country's product, and its rules belong to that country: a TFSA is Canadian
wherever its owner lives. A pack declares its kinds as `Country.account_kinds`, a tuple of
`AccountKind(code, country, rules)` (`life_model/account/rules.py`); codes are unique across countries. The ledger and
`explain` call an account of a kind by its `short_name` ("RRIF"), and its yearly required withdrawal by `minimum_name`
("minimum amount"). `AccountRules` describes the product:

| Rule | What it is |
|---|---|
| `room` | The contribution room, one of four models: `AnnualLimit` (a yearly limit with age `CatchUp`s, shared by a `limit_group`: the U.S. 401(k), IRA and HSA), `EarnedIncomeRoom` (a percentage of the prior year's earned income up to a maximum, carried forward: an RRSP), `CumulativeRoom` (accrues each year a residence condition holds, carried forward, a withdrawal restored the next January 1: a TFSA) and `AnnualAndLifetime` (a yearly limit inside a lifetime one: an FHSA, the U.S. 529). |
| `eligibility(person, year)` | An `Eligibility(eligible, reason)`: whether the owner may contribute now. |
| `required_withdrawals` | `RequiredWithdrawals(start_age, divisor, spouse_divisor=None)`: the balance at the start of the year over the divisor for the age reached (the U.S. RMD table); `spouse_divisor(person, spouse, year, age)` replaces it for an account the owner's spouse would inherit (the U.S. joint life table). |
| `conversions`, `successor` | A forced change of kind at an age (an RRSP becoming a RRIF), and what happens at the owner's death (`Successor`: a spousal rollover or successor holder, an inherited account over `distribution_years`, or an account that ends as the heir's income). |
| `currencies` | The currencies the kind may hold (default: its country's). |
| `ineligible_contribution` | The country's rule for an explicit contribution made while ineligible (a penalty tax, say). |
| `contributors`, `attribution` | Who other than the owner may contribute, from their own room under the kind's room key (`RegisteredAccount.contribute(..., contributor=)`, kept in `contributions_by`), and the part of a withdrawal whose income is another person's (a spousal plan's recent contributions are the contributor's). |
| `transfers` | The direct transfers the kind allows (`Transfer(to_kind, uses_room=False, allowed=None)`): `RegisteredAccount.transfer_to(other, amount)` moves money to another account of the owner without income or withholding, charging the target's room only when `uses_room` (an FHSA to an RRSP is room-free). |
| `accepts_rollovers` | Whether an employer pension's lump sum may be rolled into an account of the kind untaxed (`Pension(rollover_account=)`: the U.S. 401(k) and traditional IRA). |

The rules also decide what plans and sweeps may do with a kind: a contribution plan can max out an account whose kind
has a room (`account.rules.has_room`), and a bank contribution or a savings sweep goes to one whose kind takes cash
contributions (`account.rules.takes_cash_contributions`: a room, and not payroll elections only, so not a 401(k)).

A person's room under a kind lives in their profile for the kind's country (`person.profile(cc).rooms`, a
`RoomState` per room group), so it follows them across accounts and years. Every room model rolls its state one
January 1 at a time and answers `remaining` (the room left) and `excess` (an over-contribution beyond the room and
any allowance). Each person's rooms are closed at every year end whether or not an account is still held
(`close_person_rooms`), and a room model with `accrues_without_account` is opened for everyone who lived in the
kind's country that year (the RRSP's earned income). `RoomState.highest_excess(month)` is the highest excess in each
month (tracked on every contribution and withdrawal), for a monthly over-contribution tax; with
`withdrawals_reduce_excess` a same-year withdrawal reduces the excess at once (the TFSA's rule), though it restores
room only on a later January 1.

How a kind is taxed is each system's: `TaxSystem.treatment(kind, person, year)` returns an `AccountTreatment` (in
`tax_system.py`) with `contribution_deductible`, `growth_taxed_annually`, `withdrawal` (a `WithdrawalTax` for the
basis and the earnings, `exempt`, `ordinary` or `capital_gain`, with a `qualified` test), the waterfall
`treatment_classes` the money falls in, and `penalty(amount, person, year)`. A product's penalty for an early or
non-qualified withdrawal is its treatment's, and so is the age from which it ends (`penalty_free_age(person, year)`,
from `penalty_free_age_rule`): an account of any kind is `is_useable` once its owner reaches that age.

**The U.S. kinds** (`countries/us/accounts.py`, treatments in `countries/us/treatment.py`) are `401k`,
`traditional_ira`, `roth_ira`, `hsa`, `529`, `inherited_pretax` and `inherited_roth`. Their classes (`Job401kAccount`,
`TraditionalIRA`, ...) keep their constructors and carry `kind` and `rules`: their limits, RMDs and successors come
from the rules and their penalties from the U.S. treatment. Their bases (`TaxAdvantagedAccount`,
`RetirementAccount`) are in `countries/us/agents/base.py`, also importable from `life_model.base_classes`. The
classes live in `countries/us/agents/` (`job401k.py`, `traditional_ira.py`, `roth_ira.py`, `hsa.py`, `inherited.py`,
`plan529.py`), and `life_model.limits` is the legacy import path of `countries/us/accounts.py`.

**A new country's kinds** need no classes: `RegisteredAccount(owner, kind)` (`account/registered.py`) takes its
room, eligibility and required minimum from the kind's rules and holds one of its currencies, at the kind's country.
An account with a required yearly minimum, of any country, holds a `YearlyMinimum` (`account/required.py`), which figures
it at the year start and pays it in monthly twelfths; the account's `pay_required_withdrawal(amount)` moves the money and
books its tax. Where the total of an owner's accounts can come from any of them (U.S. traditional IRAs), the account gives
it the others' minimums (`combined_with`). How a withdrawal takes money that was already taxed is a part too (`account/basis.py`):
`ContributionsFirst` (a `RegisteredAccount`, a Roth IRA, an HSA) or `ProRata` (a 529 plan, and each `Bucket` of a
401(k)).
In the spec a pack lists its registered kinds' codes in its fragment (`SpecFragment.account_kinds`), and each
account is written `{kind: <code>, country: <cc>}` (the `RegisteredAccount` entry); the validator checks that the kind
is the country's (`unknown_account_kind`) and that its currency is allowed (`currency_not_allowed`). `opening_room` is the
owner's, shared by their accounts of one room: it can be on any of those the run starts with. Two different figures are
refused (`opening_room_conflict`), and one on an account opened later, when the room is there already, is not used
(`opening_room_not_used`, a warning).

A registered account is drawn by the household waterfall in the classes its treatments give it (below): a
`tax_deferred` one in the tax-deferred step, a tax-free one in the tax-free steps, at its kind's draw rank.
Its required minimum is paid in monthly twelfths; the year's other withdrawals count toward it, so once they have
been made a month pays at most what the minimum still lacks. Every withdrawal books its income by the kind's own country's
treatment (`RegisteredAccount.distribute`: the basis part, then the earnings, as a pre-tax distribution, a long-term
gain or nothing, sourced in the kind's country, with the kind's code as the entry's `source`), and the kind's
country's system may withhold from it (`TaxSystem.withdrawal_withholding`) before the rest reaches the owner's bank.
A contribution from a bank in another currency is converted (the room in the account's currency). At the end of the
year the owner reaches a `Conversion`'s age the account becomes the conversion's kind (`account_converted`), whose
rules (a minimum table, no contributions) apply from the next year.

`registries.accounts_by_kind` lists every kinded account by `(country, code)`, and
`registries.by_treatment_class(cls, owner, year)` those the classification rule below puts in a waterfall class.

### Employer plans and payroll

A job pays gross pay. What comes out of a paycheck before the take-home pay, other than the taxes withheld, comes
from the job's **pay parts** (`PayPart`, `life_model/work/employer_plan.py`), which a country supplies: the neutral
`Job` has no plan of its own. Each month the job asks its parts, lowest `order` first, for their items of the paycheck
(`on_paycheck(job, paycheck, booked)`; `booked` is what the job already booked this month, so a mid-month change
recomputes the month), has each move its money (`apply`) and records the wages, then lets each record what follows
them (`book`). A part says how its items treat the pay:

| Method | What it gives |
|---|---|
| `deferred(paycheck)` | Amounts out of taxable wages but still payroll wages (a pre-tax deferral). |
| `excluded(paycheck)` | Amounts out of taxable wages and payroll wages alike (a cafeteria-plan benefit). |
| `deductions(paycheck)` | Amounts out of the take-home pay, in the order they are taken. |
| `contributions(paycheck)` | The employee's and the employer's plan contributions (the job's columns). |
| `breakdown(paycheck)` | The pre-tax items by key, which the wage entry's `attributes` carry with the gross pay ([The protocol](#the-protocol), "Income"). |
| `plan_pay`, `after_paycheck`, `on_job_end` | The pay a plan's formulas apply to (the job keeps the year's total), a vesting check, a forfeiture. |

The paycheck (`life_model.work.job.Payroll`) holds the gross pay, its bonus part, the parts' items by name (read as
attributes: `paycheck.pretax`) and the taxes withheld: its taxable wages are the gross less the parts' `deferred` and
`excluded` amounts, its payroll wages the gross less the `excluded` ones. A job's parts are:

- its **employer plans** (`job.plans`): an `EmployerPlan` contributes from the pay into an `account` and may limit
  elective deferrals (`elective_room(person, year)`). Attach one with `job.add_plan(plan)`. An account that takes a
  job's contributions attaches its own plan when it becomes the job's `retirement_account`, or its business's `sep_account`
  (`account.employer_plan(job)`);
- the parts its **payroll deductions** supply (`Job(payroll=...)`, `payroll.pay_parts(job)`). One part that several
  things bring to a job is shared by key (`job.pay_part(key, make)`);
- the parts booking the owner's **planned payroll contributions** (`ContributionPlan(source="payroll")`). A kind
  takes them when it declares `AccountKind.payroll`, a `PayrollContribution`: `elective` with its `buckets` (the plan
  sets the account's deferral percent, `account.set_election(bucket, percent)` and `account.election_percent(bucket,
  amount)`, and the employer plan defers it), or a `part(job)` that books the plan's amount on the paying job's
  paychecks.

**The U.S.** supplies `US401kPlan` (a W-2 job's 401(k), attached by `Job401kAccount(job)`) and `USSelfEmployedPlan`
(a self-employed owner's SEP IRA or solo 401(k), with the December payment), both in
`countries/us/employer_plans.py`, and `USPayrollBenefits` (`countries/us/payroll_deductions.py`): the
`PayrollDeductions` items (§125 premiums and FSAs, HSA money, the commuter benefit) and planned HSA contributions
through payroll. The `401k` kind is elective with the buckets `pretax`, `roth` and `after_tax`; the `hsa` kind's part
is the payroll benefits. SIMPLE IRAs are not modeled. `life_model.work.payroll` is the legacy import path of
`countries/us/payroll_deductions.py` (`PayrollDeductions`). **Canada**'s `CAGroupPlan` (`countries/ca/employer_plans.py`) is a group RRSP or a DC RPP on a
job (an `rrsp` or `rpp_dc` account); its contributions are part of the `rrsp` feature. The stub country ZZ's
`ZZGroupPlan` (in the tests) is a group plan on a `zz_rsp`, attached with `add_plan`.

## The waterfall's treatment classes

The household waterfall (`Family(withdrawal_order=)`) draws by **treatment class**, in this default order:
`cash` (bank accounts), `fixed_income`, `taxable` (brokerage), `tax_free_basis`, `tax_deferred`,
`tax_free_earnings`, `reserve`. The legacy names are aliases, accepted everywhere a source is named (the spec's
`withdrawal_order` and `withdrawal_floors`, `Family`); the draw events use the legacy names:

| Alias | Class |
|---|---|
| `bank` | `cash` |
| `brokerage` | `taxable` |
| `roth_basis` | `tax_free_basis` |
| `pretax` | `tax_deferred` |
| `roth_earnings` | `tax_free_earnings` |
| `roth` (floors only) | `tax_free` (both tax-free classes, against their combined balance) |

**The classification rule** (`account/classes.py`). An account of a kind falls in the classes given it by every tax
system that taxes its owner this year (`TaxSystem.treatment(kind, person, year)`, then
`AccountTreatment.classes_for(person, year)`), and **the most-taxed treatment wins**:

1. if any system taxes its withdrawals as ordinary income, it is `tax_deferred`;
2. else, if any taxes them as capital gains, it is `taxable`;
3. else it is tax-free: `tax_free_basis` and `tax_free_earnings` when every system lets the basis out free before
   the earnings, otherwise only `tax_free_earnings`.

`classes_for` applies the treatment's own qualification test: a withdrawal whose earnings are qualified (exempt now)
has no separate basis class. That is where the U.S. 59.5 rule lives: the U.S. Roth IRA treatment's `roth_qualified`,
so a Roth IRA's basis is drawn as `tax_free_basis` before 59.5 and with the rest of the account as
`tax_free_earnings` from 59.5. A treatment whose money moves between classes in another way gives a `classes_rule`: an
inherited Roth account is free at any age, and is drawn in the class its holder's own Roth IRA is in, just before it. A system
with no view of the kind (`treatment` returns None, or a foreign kind whose
treatment it does not model) does not vote; with no vote at all, the kind's own country's treatment decides. A treatment
with no classes (a 529 plan) is not a waterfall source.

*Example.* A U.S. citizen living in a country that taxes Roth IRA withdrawals as ordinary income is taxed by both
systems. The U.S. treatment says `tax_free_basis` and `tax_free_earnings`; the other says `tax_deferred`. Rule 1
makes the account `tax_deferred` for that person while both tax them, so neither tax-free step draws it. The same
person back in the United States alone draws it in its U.S. classes. (No packaged country gives a U.S. kind a foreign
view, and drawing a reclassified U.S. account in its new step is not modeled. The Roth IRA's two tax-free steps
and the registered accounts are drawn only in the classes the rule gives them.)

**Sizing across returns.** The waterfall sizes its taxable steps against `TaxCoordinator.tax_with`, the year's tax
summed over every system taxing the members. A prospective tax-deferred draw is the entries it would book
(`account.classes.prospective_entries`), walking each member's sizing sources (`DrawSource`) in draw order:

- **Plain pre-tax income.** A source with no entries of its own (the U.S. kinds, whose system figures their penalties
  from the amount) is sized as plain pre-tax income. A member's such sources fold into one entry.
- **Entries of its own.** A registered account books what its withdrawal would book
  (`RegisteredAccount.prospective_entries`): the grossed-up withdrawal's basis part, then its earnings, by its own
  country's treatment. Each entry carries the kind's code as `source`, the account's country, its currency and the
  kind's attribution. A withdrawal its country does not tax books one entry of 0.0, so that another system can still
  see it.

Every system then sizes its own tax and penalty on these entries: ZZ's penalty on a `zz_rsp` reads the entry's kind.

- **The coordinator** gives each system the entries as it would book them
  (`cross_border.accounts.prospective_entries_for`). A withdrawal of another country's kind that the system taxes
  differently from that country is booked by its own treatment, `withdrawal_entries`' rule, through the entries'
  `ProspectiveWithdrawal` origin. When a sale is from an account held jointly by people on two returns, each return has its
  owner's share of the gain (`prospective_entries_of`), whoever the account is titled to.
- **A source-only system** that is connected joins the question when an entry is sourced in its country, so its
  non-resident tax is sized before anything is booked there.
- **Withholding.** Tax withheld from the prospective withdrawal at payment is subtracted: the withdrawal pays it
  itself.
- **One return.** When one system files every member on one return (every U.S. household,
  `TaxCoordinator.single_return`) and every source is plain pre-tax income, the draw is one hypothetical entry naming
  the head, as it always was. Otherwise each member's share of the draw is that member's own entries, so a system
  filing people individually taxes the part drawn from each person's accounts on that person's return.

**Currencies.** Each bill line has a currency: living spending is in the spending's currency, housing in the
home's (rent in the apartment's), a loan payment in the loan's, carried debt in the person's, and each tax system's
balance, instalments and year-end lines in that system's currency. In a model with more than one currency the payment
unit pays its lines currency by currency. The banks in the bill's currency pay first, then the others, each group in
its usual order (lowest yield first); a bank in another currency pays what converts into the amount still due at this
month's rate, net of the FX spread (`ledger.source_amount_for`), and the line is posted from it in its own currency, with
the spread as an `fx_cost` entry beside it (a transfer's destination, such as a tax balance or a loan, receives the
line's amount after conversion). The waterfall's later steps raise the
remaining gap, in the payment currency, into each member's bank; within a step a member's accounts in the bank's
currency are drawn first, the others through `post_transfer`, and the bank is credited with what arrives. Income
lands converted too (`Person.receive_cash(..., currency=)`, `ledger.post_inflow`). The unit's cash
(`bank_account_balance`), the cash-floor invariant and the tax hold-back of optional payments (every system's balance
due, not only the U.S. one) are in the payment or reporting currency. A contribution plan's amount is in its
account's currency: a bank in another currency pays what converts into it, within the cash left after tax, and the
plan counts what the account was credited. A one-currency model takes none of these branches, so its floats are
unchanged.

The U.S. 401(k) has a treatment per bucket (`countries/us/treatment.py`): the pre-tax and after-tax buckets are
`tax_deferred`, the Roth bucket `tax_free_earnings`. Within a class, members are taken in name order, except that
`tax_deferred` takes first the members whose withdrawal carries no penalty, by the rule of their residence country's
first-ranked `tax_deferred` kind (`account.classes.draw_penalty`; for a U.S. resident, the 401(k)'s).

**Drawing a class.** Each member's money in a class is drawn **by rank** (`account/classes.py`). A kind declares its
`AccountKind.draw_rank`; a kind without one ranks after every kind with one (`DEFAULT_DRAW_RANK`), so another
country's kinds come after the U.S. kinds unless their pack ranks them. An account type the waterfall draws offers
`waterfall_draws(person, accounts, treatment_class)`, a classmethod giving its `ClassDraw` steps for the person's
accounts of that type: one step per part of a kind (the 401(k)'s pre-tax and after-tax buckets are two), each with its
rank `(draw_rank, part)`, its draw, its balance and its sizing sources. `class_draws(person, cls)` gathers and orders
them; `withdraw_from_class` draws them in turn, each asked for what the earlier ones did not raise; `class_balance`,
`class_value` and `class_accounts` read them. A step draws all of the person's accounts of its part in one go (in the
order they became the person's), so one 401(k) withdrawal books one income entry whatever the number of plans. The U.S.
ranks reproduce the order the engine has always drawn: in `tax_deferred` the 401(k) (10: its pre-tax bucket, then its
after-tax bucket), the traditional IRA (20), the HSA (30); in `tax_free_earnings` the 401(k)'s Roth bucket, then the
Roth IRA (40). Registered accounts of one rank are one step. A kind with `drawn_first` (the U.S. inherited accounts, 5)
is drawn from every member before any member's other money in the class (`draw_turns`), since it has to be emptied anyway
and carries no penalty. The payment unit's `withdraw_from_class(cls, amount)`
takes the members in turn; `withdraw_from_pretax_accounts` is its U.S. spelling for `tax_deferred`.

The stub kinds are ZZ's `zz_tfsa` (cumulative room while resident in ZZ) and ZY's `zy_rrsp` (18% of the prior year's
wages, in ZYD), in `tests/stub_countries/accounts.py`; `tests/test_account_rules.py` works both room models by hand.

## The coordinator

For the model's current year, a payment unit's coordinator:

1. **Collects connections.** It asks each involved system (`involved_tax_systems`: those of the countries the
   model involves) for its `connections` to every member. It drops a system with no connection, and a system whose
   only connection is `NONRESIDENT` when no member has income sourced in its country.
2. **Orders the systems.** Source-only systems come first (non-resident withholding), then residence systems
   in the order the members first became resident, then citizenship-only systems. Ties keep registry order.
   A `Treaty` for a pair of countries may set `ordering` to override the default.
3. **Builds filing units.** Each system groups the members it connects to.
4. **Computes in order.** Each system's `foreign_tax_paid_out` is converted into the next systems' currencies
   and passed as their `TaxInputs.foreign_tax` to the returns of the same people (a joint return's by each member's
   share of it), so a residence country can credit the tax a source country levied on that person. A system that
   files the members on more than one return runs its `household_pass` first; after a system settles, its
   `benefits` are scheduled. With no treaty there is no tie-breaker: a resident of both countries is taxed as a resident by both.
   A later system's non-resident tax, and a residence system's tax for a citizen abroad, are passed on too
   ([moving-between-countries.md](moving-between-countries.md#the-order-the-systems-are-computed-in)).

The waterfall's questions are in the payment unit's currency: `tax_with(entries)` is the year's tax across every
system with a prospective draw or sale on top, and `marginal_cost(member, entries)` is what the entries
themselves cost (`tax_with(entries) - tax_with()`, the base cached for the month). A unit taxed by one system
with one filing unit (every U.S. household) is asked directly, so its floats are exactly that system's.

## The calendar rule

Each system owns a `TaxCalendar(tax_year_end_month, settlement_month, settlement_day, instalment_dates,
benefit_years)`.

- **The tax year is the calendar year.** The coordinator refuses a system whose tax year does not end in
  December (`NotImplementedError`). Every system's year-end runs in the model's December.
- **Settlement happens in each system's own month and currency.** When a unit pays as it goes
  (`pays_during_year`: withholding or instalments; the decision is the whole unit's, so one such system
  is enough), each system's balance is accrued in December to that system's labels, `TaxDue:<id>:<cc>` (a liability) or `TaxRefund:<id>:<cc>` (an asset), in the system's
  currency. The balance is paid or received in the system's `settlement_month` of the next year, from the
  payment unit's banks at that month's exchange rate. The U.S. keeps its bare labels, `TaxDue:<id>` and
  `TaxRefund:<id>`, settled in April and kept in dollars (also for a person whose own currency is another; they pass
  to an heir in dollars too). A unit that pays nothing during the year settles every system as a
  December lump. When the withdrawal that pays it has tax withheld, the system's line is the rest (Canada).
- **Instalments** are due in the calendar's instalment months; the payment unit pays them with the month's
  bills.

## Public pensions

A country lists its public pension programs in `Country.public_pensions`. Each is a `PublicPension`
(`life_model/public_pension.py`, a `typing.Protocol`; `PublicPensionDefaults` supplies the optional parts):

| Member | What it answers |
|---|---|
| `program`, `country`, `currency`, `name` | The program's name (unique across countries, `"social_security"`), its country, the currency benefits are paid in and the name its payments show. |
| `record_for(person)` | The person's record in the program, created when first asked for. |
| `eligible(person, year)` | Whether the record (or, under a totalization agreement, a linked program's periods) qualifies for a benefit. |
| `claim_range(person)`, `adjustment(claim)` | The earliest and latest claim ages, and the factor for the claim age (early reduction, delayed credit). |
| `claim_ages(config)` | The claim ages from the config alone, without a person: the validator checks a spec's claim against them (`claim_age_out_of_range`); None when they depend on the person. A pack whose rule is not filled in raises `CountryRuleMissing`, and the validator leaves the claim to the pack's own checks. |
| `benefit(claim)`, `spousal(claim)`, `survivor(deceased)` | This month's own benefit, the spousal benefit on top, and the floor a surviving spouse's benefit gets. |
| `grant_survivor(claim, deceased)` | Optional (`PublicPensionDefaults`): gives the surviving spouse's claim its benefit at a death. The default fixes the claim's `survivor_floor` at `survivor(deceased)`; U.S. Social Security overrides it with a benefit figured each month, which can start before the survivor's own, and refuses it after a marriage of less than nine months unless the death was an accident (`deceased.person.accidental_death`, set by the `die` event's `accidental`). |
| `survivor_claim(survivor, deceased)` | Optional (`PublicPensionDefaults`): the claim made at a death for a surviving spouse who has none on the program, for `grant_survivor` to give the benefit to. Default None, also for a program without the method: they get nothing; U.S. Social Security makes a claim to the widow(er)'s benefit only. |
| `indexation(year, currency)`, `statement_estimate(claim)` | The yearly increase (percent), and the program's own estimate of the benefit. |

**Records** are per program and per person, in the profile of the program's country
(`person.profile(cc).pension_records[program]`):

- a `CoverageRecord` holds covered earnings by year (clamped to a yearly maximum where the program has one) and,
  where the program counts them, contribution months;
- a `ResidenceRecord` is derived from the residence timeline (`Person.residence_years`, from an age such as 18,
  plus `prior_years` lived there before the run).

**Coverage comes from the work country's tax system.** On every payment (a paycheck or its true-up, a vest, an
option spread, a month of self-employment profit), a job asks its country's system for `covered_earnings` and writes
each `CoveredEarnings(program, amount, months)` to the owner's record in that program. The default reads the programs
from the payment's payroll items (`PayrollItem.program`, with the item's `wages`), and without such items from the
system's covered-wage rule (`covered_programs(job)`). The write does not depend on a withholding policy: the U.S.
takes FICA from pay only under one, so U.S. coverage is always the payment's FICA wages (or net earnings from
self-employment), whichever path the pay took.

**A claim** is an agent that pays the benefit: a generic `PublicPensionClaim(owner, program, claim_age=)`
(`insurance/public_pension.py`) pays `max(benefit, survivor floor) + spousal` a month from the claim month, once the
program finds the person eligible, booked as `IncomeType.SS_BENEFIT` ("public pension benefit") in the program's
currency and sourced in its country. Claims register in `person.public_pension_claims`, and
`person.claim_public_pension(program, age=None)` claims now. In the spec, `claim_public_pension` with `program:` the
program claims it from the event's month: Social Security sets the claim age of the person's `social_security` entry, and any
other registered program gives the person a `PublicPensionClaim` (the program reads its inputs, the person's
`public_pensions` entry, from their profile's `pension_inputs`). At a death, each program both spouses have a claim on
grants the survivor's benefit (`grant_survivor`); for a survivor without a claim the program may make one
(`survivor_claim`).

**Taxing a benefit** is each tax system's job. Each payment is one `SS_BENEFIT` entry whose `source` is the program
(`"social_security"`, `"ca_oas"`), whose `origin` is the claim and whose `gross` is the benefit received: the neutral
meaning, which every system reads (`IncomeEntry.received`, or `amount_in(currency, fx, field="received")`), so a
system can tell its programs apart (a recovery tax capped at one program's benefit). The entry's `amount` is the U.S.
return's taxable part by IRC §86 (`countries/us/social_security.py`, set by the U.S. filing unit). In a model with
more than one country that part is kept on the U.S. return's copies of the entries (`IncomeLedger.legacy_entries()`), so
the shared entries carry only the gross; in a U.S.-only model it is written on the entries.

**Totalization.** `Treaty.totalization` is a `Totalization` linking program pairs: a program short of its minimum
counts the linked program's periods (`totalized_periods`); the benefit stays the program's own rule. Its `coverage`
(`CoverageRules`) says which country's social security alone covers work both would (territorial for an employee,
with a detached-worker period; residence or work for self-employment); a payroll system reads it. No packaged treaty
carries the data.

**U.S. Social Security** is `USSocialSecurity` (`countries/us/social_security.py`). The person's claim is
`SocialSecurity` (`countries/us/agents/social_security.py`): its constructor and the spec's `social_security` pension entry are the
program's U.S. spelling, `pia_override_monthly` is the program's statement estimate, and the benefit math stays on it
(the program reads it there). Its coverage record is in `profile("US")`; `SocialSecurity.income_history` and
`earnings_history` are views of it.

## Health, mortality, death and property

Each of these hooks is a `Country` slot that defaults to none: a country that leaves one out gets no model for it, and
the validator warns once per country (`no_public_health_model`, `no_mortality_table` when someone there has
stochastic mortality, `no_property_rules` for a home there).

### Health

Public health coverage belongs to the country of residence. `Country.health_system` is a `HealthSystem`
(`life_model/health_system.py`, a `typing.Protocol`; `HealthSystemDefaults` supplies the optional parts), and a
person's active system is their residence country's that month (`active_health_system(person)`; `NoHealthSystem` for
a country without one).

| Member | What it answers |
|---|---|
| `coverage(person, year, month)` | The public program covering the person this month (a `Coverage`), or None. |
| `annual_premium(person, year)` | That coverage's premium for the year, in the system's currency. |
| `on_covered(person, coverage, month)` | Called each covered month before the premium (the U.S. logs the Medicare enrolment once). |
| `out_of_pocket_bands(model)` | The age-banded out-of-pocket cost curve, or None. |
| `long_term_care_program(person)` | The means-tested program that pays long-term care, or None: a `MeansTestedCare` with a `name`, `eligible(care)` (its means test), `patient_pay(care, cost)` (the person's share; the program pays the rest) and `after_month(care)` (what it records each month for the next test, kept in `care.program_state[name]`). |
| `on_enter`, `on_leave` | A move here or away (`switch_health_system(person, old, new, month)`, which a move runs). |
| `advance_premium_credit(policy, premium)` | The subsidy the system pays in advance toward a covered month's premium of a private health policy bought in its country with its subsidy (`HealthCoverage(marketplace=...)`); the person pays the rest. Default 0. |
| `reimburse_medical(unit, shortfall)` | When a payment unit's bills exceed its bank by `shortfall`, the year's medical costs the system pays tax-free first, before the waterfall (the U.S.: HSA qualified medical distributions); returns the amount raised. Asked of every country the model involves. Default 0. |

The opt-in health agents ask the active system: `PublicHealthCoverage` (`healthcare/public_coverage.py`) charges a
twelfth of the premium each covered month, a subsidized `Insurance` asks the system of the country it was bought in for
each month's advance subsidy, `MedicalCosts` reads the out-of-pocket curve and `LongTermCare` asks the long-term-care
program of the country the person lives in that month (with `medicaid=True`, the switch's legacy name; a country without
one pays nothing and the unpaid cost becomes debt). What a system remembers about a person lives in their profile for
its country (`person.profile(cc).health`), so it is kept across a move away and back.

In the spec these agents are a person's `healthcare` block (`medical_costs`, `medical_costs_annual`,
`long_term_care`, `facility_spending_offset_pct`), which is neutral and in the residence country's currency. Its
`medicare` and `medicaid` switches are the U.S. pack's fields
(`people[].healthcare.medicare`, `people[].healthcare.medicaid`); `medicaid` turns on the means-tested care program
that the residence country's health system answers.

**The U.S. system** (`countries/us/health.py`) covers a U.S. resident with Medicare from the eligibility age, charges
Part B and Part D with IRMAA (`Medicare` is the U.S. spelling of `PublicHealthCoverage`), records the enrolment month in
`profile("US").health["medicare_enrolled"]`, uses the configured cost bands and Medicaid's asset test and patient pay
(`countries/us/medicaid.py`; its limits are the U.S. tree's `healthcare.long_term_care.medicaid`), and runs the ACA
marketplace: a marketplace policy's advance premium tax credit is its `advance_premium_credit`
(`countries/us/agents/marketplace.py`, which records the months Form 8962 reads), and it exposes `marketplace(person)`
and `premium_tax_credit`. The stub ZZ pays a stated share of a subsidized premium, and its care aid pays long-term care
with its own means test (balances under a limit, a co-payment). Canada's program is `CALongTermCare` (Ontario's
long-term care co-payment), part of the `health` feature.

### Mortality

`Country.mortality_table` is a `MortalityTable` (`life_model/mortality_table.py`): `annual_probability(age, gender)`,
the year's `q` (`OTHER` blends the sexes). A person's stochastic mortality reads the table of the country they live in
that month; a country without one gives `q = 0`, and the month's draw is taken anyway, so the random stream does not
depend on where anyone lives. `PeriodLifeTable(name, rows)` is a table of `[age, male, female]` rows. The U.S. table
is the SSA period life table (`countries/us/mortality.py`, with the functions that read it by age and gender);
`life_model.people.mortality` is their legacy import path.

Annuity pricing reads the same tables: an annuity's payout and a pension's computed lump sum and actuarial survivor
reduction are priced on the table of the country each life lives in when the payout is fixed
(`calculate_annuity_factor(..., country=, joint_country=)` and
`calculate_life_expectancy(..., country=)`; no country means the default country). A country without a table prices
with `q = 0` up to the projection horizon. The price is the expected present value of the payments, with the engine's
own monthly conversions of the interest rate and of `q` (see [units and conventions](units-and-conventions.md)), and
with the contract's or the plan's yearly increase (`cola_pct`). Pricing reads `OTHER` on the female rates and an unknown gender on the
blend.

The untaxed share of an annuity's payments does not read them for a U.S. contract for one life: the law prescribes
the Treasury's tables, which do not depend on sex (`countries/us/annuity_tables.py`: the multiples of Treas. Reg.
§1.72-9, Table V, for monthly payments and the age at the nearest birthday, with the investment reduced for a period
certain as §1.72-7(b) requires). A contract already paying is figured at its `payout_start`: the cost, the ages, the
guarantee and the payment as they were then, and the payments since have returned that share, up to the cost
(§72(b)(2); the rule for payments that began before 1987, which stay partly untaxed for life, is not modeled). Without a
`payout_start` it uses the basis, the age and the guaranteed payments left at the start of the run, which gives too high
a share; the insurer's figure in `exclusion_pct` keeps the one fixed when the payments began.
The guaranteed payments that go to an heir after the annuitant's death are untaxed until the rest of the basis is
back (§1.72-11(c)). What a contract for life never returns is a deduction on the last return (§72(b)(3)).
**A limitation:** for a joint-and-survivor contract, and for any contract of another country whose tax system
prescribes no tables (`annuity_exclusion_ratio`), the payments expected come from the life tables above. The law has
its own table for two lives (Table VI). For a man of 70 and a woman of 67 with half to the survivor, at 5%, 62.6% of each
payment is untaxed in place of 60.2%.

### Death and estate

At a death with an inheritor the estate is valued first (`Estate` in `life_model/death.py`: the gross value, with what
the decedent's annuities and life insurance pay others after the death but without a pension's survivor benefit, and the
taxable base in the reporting currency, each asset, the marital share and the debts converted at the death month's
rate, and the value by the country of each asset's situs in that country's currency), and the hooks run in a fixed
order:

1. **each tax system's death rules**: every system that taxes the decedent as a resident or citizen in the death month
   (`death_tax_systems`: residence systems first) gets `on_death(person, month)`, then each asset's basis moves toward
   its value by `basis_at_death(asset, share=)` (the fraction, or None to carry it over). It is asked for each account
   of the decedent and each home the decedent owned or shared (`Home.share_of`), with the decedent's `share`: 0.5 of
   what the spouses own jointly, whoever it is titled to. The U.S. rule is §1014: the share, or all of it for
   community property. An account or a home has one basis, so the first system with a rule for it moves it for all. When
   none has a rule for a brokerage account and each keeps a basis of its own (`keeps_basis`, as Canada does), the other systems that
   tax whoever takes the account are asked: a U.S. citizen has the §1014 basis of what a Canadian spouse leaves them, while Canada
   goes on from the cost. A home and a bond fund, whose one basis Canada reads too, keep the cost for both countries;
2. the transfers: an account passing to someone other than the spouse goes first through its kind's country's
   `inherit_deferred(decedent, beneficiary, accounts)` (each country's accounts together);
3. **estate taxes**: each death tax system's `estate_tax(estate)`, then that of each other system that taxes a
   non-resident's estate (`taxes_nonresident_estates`) and whose country holds part of it, a
   `Charge(amount, currency, sink, label)` or None (the U.S. federal estate tax, `countries/us/estate.py`, on
   `estate.taxable_base_in("USD")`: a system reads the base in its own currency);
4. **probate per property country**: each country the estate holds assets in charges its
   `PropertyRules.probate(estate_in_country)`.

The inheritor's payment unit pays each charge in its own currency, carrying any shortfall as debt.

At a death with no one to inherit there is no estate tax, and only an account that names a surviving
beneficiary (a person of another family in the model) passes to anybody. The estate is valued as above (its `inheritor` is
None). The last return is made at once, for the
decedent and anybody whose final return they were settling (`Person._settle_last_returns`):

1. each death tax system's `on_death(person, month)`;
2. the accounts that name a beneficiary pass to them, each with its basis moved by `basis_at_death` and through
   `inherit_deferred`, as above;
3. the estate pays the end-of-life costs the bank could not;
4. each account kind's country's `end_deferred(decedent, accounts)` on what is left;
5. the year's settlement, as in December but with no waterfall draw (`PaymentUnit.settle_last_return`), whose balance due or
   refund goes to the decedent's tax balances, and no benefit is scheduled from it;
6. the estate pays probate per property country, on the same value and with the same `Charge` as beside an heir
   (`Person._pay_probate_from_estate`);
7. the estate pays the balances due from what it still holds, and is dissolved (`Person._dissolve_estate`).

Probate is a cost of settling the estate, so like the funeral it comes ahead of the tax, and the tax ahead of the other
debts. What the estate cannot pay is never paid, and an event says how much it was.

`basis_at_death` is asked only for what somebody inherits. A system that taxes a gain at the death books the gains on the rest
in `on_death`, as the Canadian one does; its `end_deferred` books the value of an RRSP or a RRIF.

A system that cannot do this yet sets `last_return_at_death` to False. While one that taxes any of them does, no system
makes a last return.

### Property

Property rules belong to the property's country. `Country.property_rules` is a `PropertyRules`
(`life_model/property_rules.py`; `PropertyRulesDefaults` charges nothing), fixed on a home at construction
(`Home.property_rules`):

| Member | What it answers |
|---|---|
| `mortgage_insurance(home, year)` | The year's mortgage default insurance premium (a twelfth paid monthly; the U.S.: PMI). |
| `mortgage_insurance_ltv(home)` | The loan-to-value percents at which mortgage insurance is cancelled (by the balance) and terminated (on the original schedule), read by `Home.pmi_active()`; None, the default: it runs while the loan does (the U.S.: 80% and 78%). |
| `transfer_tax(home, price)` | A transfer tax at closing, a `Charge` or None (in the closing cash checks too, `housing/closing.py`). |
| `financed_premium(home, price, loan)` | A mortgage default insurance premium charged at a purchase and added to the mortgage's principal (re-amortized over its term), a `Charge` or None. |
| `financed_fee_pct` | The most that a fee the household's new mortgage lends besides the price can be, in percent of the rest of the loan (the U.S.: 3.3, the highest VA funding fee). The validator takes a loan above the price less the down payment by up to that as such a fee (`financed_fee`), and refuses a larger one. Default: 0. |
| `upfront_insurance_months(fee, loan, made)` | The months for which such a fee, lent besides `loan` in the month `made`, insures the mortgage (`Mortgage.upfront_insurance`, which a tax system can deduct over them): 1 for one that counts at once, None for a fee that is not for insurance (the U.S.: 84 for the FHA's 1.75%, 1 for the VA's and the USDA's rates). Default: None. |
| `probate(estate_in_country)` | A probate fee or estate administration tax on the estate in the country, whether or not somebody inherits (`estate.inheritor` is None when nobody does). |
| `community_property(region)` | Whether what spouses acquire while living in the region is community property (the U.S.: nine states). `is_community_property(asset)` asks it for the place a joint account or home was acquired in, unless the household says (`community_property`). Default: False. |

How a home is taxed is each system's `housing_items`, in that system's currency. At a sale, every system taxing the
seller that year gives its `sale_exclusion` (`Home.sale_exclusions()`, by country code, each converted into the
home's currency at the sale month's rate; the U.S. gives one for the main home only, `Person.main_homes`), and each
system taxes the gain less its own part, as with a pension's basis (see "Income" under
[The protocol](#the-protocol)). `home_sale_shares` puts the gain on a return: a system
overrides it to split the gain between a home's owners (the U.S. on separate returns). When every system excludes the
same part, the gain entry is the gain less that part; when the parts differ, it is booked at the gross gain with each system's part in
`attributes["excluded"]`, so a pack reads `IncomeEntry.taxable_for(country)`. `Home.section_121_exclusion()` and the
sale event's `taxable_gain` give the first taxing system's view (registry order: the U.S. for a U.S. taxpayer).

## Moving between countries

A person's residence is a timeline (`people[].residency` in the spec, `Person(residency=)`); a `move` event
(`Person.move(place, month)`, which `MoveEvent` calls for the mover and the spouse) adds an entry in its month. A
move within a country (a U.S. state change) only changes the timeline. A move to another country changes the timeline
first, so every step sees the new residence, then posts `moved_country` and runs, in order, each step posting its
typed event (`explain()` lists them under Events):

1. the old country's tax system's `on_emigrate(person, (year, month))` (`emigrated`; skipped for a country with no
   tax system);
2. the new country's `on_immigrate` (`immigrated`);
3. each owned account kind's `AccountKind.on_owner_moved`: the year's room re-figured (`RoomModel.reaccrue`), and each
   planned contribution the owner is no longer eligible to make closed (`contribution_stopped`, with the
   eligibility rule's reason). Plans contribute in `post_step`, so the move month's contribution is skipped;
4. the health-system switch (`switch_health_system`, `health_system_switched`) and the mortality table of the new
   residence (`mortality_table_switched`: the table is read from the residence every month, so this only reports it);
5. the spending budget: restated in the new country's currency at the month's mid rate (no spread: a restatement,
   not a movement), growing with that currency's inflation after (`spending_converted`), or replaced by the event's
   `new_spending` block (`{amount_annual, growth_pct, categories, schedule}`, in the new currency; the mover's only,
   the spouse's budget is converted: `spending_replaced`);
6. every job in the old country ends after the month's pay (`job_ended_by_move`), unless the new country is in its
   `remote_from` list (`job_kept_remote`).

**Residency entries move too.** A dated `residency` entry runs the same six steps in its month when the country it
names differs from last month's (`Person.events`, in the events stage), for that person only; whether it does is
decided in its month, so an entry that a move event made into a return (an entry back to the country a person had
moved away from) runs them too. The steps run once when a move event names the same month. An entry at or before the
model's first month (residence history), or one that keeps the country, only changes the timeline. Use a `move` event
to take the spouse along or to give `new_spending`.

**The same month either way.** A residence applies from the start of its month. A spec's `move` event to another
country therefore changes the mover's and the spouse's residence at the start of the month (before the month's pay,
withholding and mortality; in a month that opens a year, before the year-start stage, so the year's sweep and required
minimums see the new residence), and the six steps run in the events stage, as for an entry: an entry and an event
give the same ledger. (`Person.move` called directly changes the residence when it is called.)

**Requirements.** The validator warns `spending_converted_on_move` for each converted budget and errors on a missing
exchange rate (`missing_fx_pair`), on economy-following spending with no series for the new currency
(`missing_spending_series`), on `new_spending` for a move within a country, on an unknown `remote_from` code and on a
move into a country without a pack. Rates and series come from the config or the spec (`economy.fx.pairs`,
`economy.currencies`). Whatever the moves, every currency the household involves needs a direct pair to the reporting
currency (`missing_fx_pair`; two other currencies with no pair of their own convert through it, so a move between them
needs no pair of its own), and a country whose table the run projects past its last published year needs its
currency's series unless that is the reporting currency (`missing_currency_series`).

**Pay across currencies.** A job paid into a bank in another currency (a remote job after a move, or any job whose
pay currency differs from the payee's bank) books the paycheck in a clearing label, `Payroll:<job id>`, in the job's
currency: wages, bonus, deferrals, withholding and premiums post there in the job's units, and the take-home moves
into the bank converted (`FX:<cc>` is the conversion counterparty). Withholding items (`PayrollItem`) are in the pay's
currency: a system that taxes in another currency converts the pay and its items itself (the U.S. figures FICA and
Pub. 15-T withholding on the pay in dollars at the month's rate, posts each item back in the job's currency and
records the dollars on the W-2). `person.currency`, the currency of the person's own pseudo-accounts (cash,
unpaid-bills debt), stays the construction residence's; a tax system's balance labels are in its own currency.

## Outputs

**Neutral columns.** Every model figures `Income Tax`, `Payroll Contributions`, `Foreign Tax Credit`, `Tax-Deferred
Balance` and `Tax-Free Balance` in the reporting currency (`life_model.frame_columns`, `RunResult.neutral_frame`):
the tax columns from every system's `TaxResult` (at the year's average rate), the payroll contributions withheld for
a system that does not settle them on its return (`TaxSystemDefaults.payroll_on_return`), and the year-end balances
of kinded accounts by the classification rule (at December's rate). The model frame carries them unless every
country in `model.money_countries` sets `Country.frame_replaces_neutral` (its own columns stand in for them), and always when
the model holds more than one currency. The U.S. sets it, so a U.S. household's outputs are unchanged; a household in
any other country alone (a Canadian one) gets the neutral columns.

`Capital Gains` is a core column, the net gains a person realized in the year, which the tax system that settles their
return writes (`Person.stat_capital_gains`, in the reporting currency at the year's average rate). It has the whole gain, also
where a return taxes a part of it: a Canadian return's line 12700 is half of the column. The gains of somebody who died in the
year, with those of their last return, are in the column of the heir or spouse who settles it, and so in the model's. Each gain is
counted once, on the residence country's return: a U.S. citizen in Canada has the Canadian return's gains, though the U.S. return
has them too (a foreign fund's as ordinary income, so they are not in its own capital gains). When the residence country's return
reports none, the column is the U.S. return's.

**Country columns.** `Country.frame_columns` lists a country's own columns, as `FrameColumn`s. A stat column
(`FrameColumn.of_stat(stat, after=, default_column=)`) is an agent stat collected like the core ones, placed after the
column `after` names (in `LifeModel.STATS` when `default_column`, else in `EXTRA_STATS`): the U.S. columns
(`countries/us/frame.py`: `401k Balance`, `Federal Taxes`, `AGI`, ...) keep their places this way. A stat column's
`owners` names the neutral agent classes that report it (`Person` reports `Federal Taxes`, `Job` `401k Match`,
`BankAccount` `Useable Balance`): a neutral class that takes country stats (`frame_columns.reports_country_stats`)
owns them (`STATS_OWNED`) while the country is registered, so the neutral classes declare only core stats; a pack's
own agent classes declare the stats they report. A captured column
(`FrameColumn(title, description, flow=, capture=)`) is read at each year end of a model that involves the country and
appended after the neutral columns. A model's frames (`RunResult.model_frame`, `agent_frame`, `monthly_frame`) carry a
country's columns only when the model involves the country: a household in ZZ or Canada alone has no U.S. column. The
core columns (`LifeModel.CORE_STATS`, `CORE_EXTRA_STATS`) name no country.

**Money sums.** In a model with more than one currency every model-frame money column converts each owner's value into
the reporting currency before summing (a flow at the year's average rate, a balance at the month's); a person's own
stats are kept in the reporting currency as they accrue. A one-currency model sums raw values.

**Returns.** `model.tax_returns` (`life_model.tax_returns.TaxReturns`) keeps every system's returns the same way:
`tax_returns[(system, year, unit_id)]` is any system's return (its detail record, or its `TaxResult`), `.result(key)`
its neutral `TaxResult`, `.results_for_year(year)` a year's results in settlement order and `.units_for_year(year)` who
each was filed for (the cash-floor invariant checks every system's units). A pack that sets
`Country.legacy_return_keys` (the U.S.) also keeps its records under the two-part `(year, unit_id)` keys: the dict's
own items, so iteration, `len` and `for_year` are its returns, and each record answers `neutral_result()`; its
`TaxSystem.load_return(data)` rebuilds one from a saved result's `meta.json`. Other systems' results are serialized as
`tax_results` only when there are any.

**`explain()`.** Each return's section is written by its tax system: `TaxSystem.explain_section(result, names)`
returns Markdown lines from the return's `TaxResult` (its `detail` is the system's own record), starting with a `###`
heading. The default (`TaxSystemDefaults`, `life_model.tax_system.neutral_explain_section`) is a paragraph of neutral
totals in the system's currency (income tax, credits, the foreign tax credit, payroll, total, what was paid and what is
due), with the record's detail lines when it has `explain_lines()`; the U.S. system writes its return form by form
(`countries/us/explain.py`). The sections follow the returns' order (`tax_returns.results_for_year`), and a system that
is not registered (a loaded result) gets the default. Balances due and refunds are named with each system's settlement
month from its calendar (April for the U.S.), in registry order. "All amounts in nominal dollars" and the CLI's
summaries name the reporting currency's unit: `Currency.unit_name` (`"dollars"` for USD and CAD), else its code
(`life_model.currency.unit_name`), so a ZZD household reads "nominal ZZD".

**Invariants.** `Country.invariants` adds a pack's own rules to the invariant checker (`life_model.invariants`):
`(name, check, after)` triples, `check(ctx) -> list[Violation]` on the year's `YearContext`, run at each year end of a
model that involves the country, right after the invariant `after` names (None: last; `invariants_for(model)` is the
year's list). A check that needs the state at the year's start is marked with `snapshots_at_year_start(take)`;
`take(model)` adds its items to `ctx.snapshot`. The U.S. pack's are `contribution_limits`, `rmd_minimum`, `ira_basis`,
`taxes_non_negative`, `deduction_choice` and `return_identities` (`countries/us/invariants.py`); the stub ZZ adds
`zz_taxes_non_negative`. `payroll_maximums` asks only the involved countries' tax systems.

**Tools.** `life_model.supported_tools(model or spec)` lists the tools that support every jurisdiction the household
involves. The simulator, `explain`, `compare`, Monte Carlo and the validator support every country
(`life_model.tools.EVERY_COUNTRY_TOOLS`); any other tool supports the countries whose pack lists it in
`Country.supported_tools` (`life_model.tools.tool_countries()`, also `TOOL_COUNTRIES`). The U.S. pack lists `reconcile`
and `scripts/household_goldens.py` (`household_goldens`); each calls `require_tool`, which raises `UnsupportedJurisdictionError` with a
one-line reason for anything else, including a U.S. household with one foreign item. A pack may also list a tool of
its own (the stub ZZ's `zz_statement`).

**Reconcile.** `life_model.reconcile` (and `life-model reconcile`) validates the spec and reads the year's records,
then calls `Country.reconciler(spec, year, actuals=, seed=, checks=)` of the country whose tax documents the
records hold (`SpecFragment.documents`; the household's default country when they hold none) and returns its report. The U.S. reconciler
(`countries/us/reconcile/`) compares the year with the filed Form 1040, W-2s, 1099s and statements and calls
`require_tool("reconcile", ...)` on the built model; the stub ZZ declares a reconciler of its own.

## Limitations

- **Spouses in different countries.** A married couple must live in the same country every month: the payment and
  filing units cannot span countries. The validator errors `spouses_in_different_countries` (a known limitation,
  not a spec mistake); a move event moves both spouses.
- **The tax year is the calendar year** for every system (the coordinator refuses another `tax_year_end_month`).
- **Paying as you go is decided for the whole payment unit**: if any system is paid during the year, every system's
  balance is accrued to its settlement month.
- **Itemized deductions in other currencies.** The U.S. return converts its inputs into dollars at the year's
  average rate: a foreign home's mortgage interest and property tax, and the medical costs, cash and property gifts,
  donor-advised fund contributions and long-term-care premiums by the currency each agent booked them in (a move can
  split a year's costs between currencies). A long-term-care policy's payout comes off the care costs booked in its
  own currency first, then off the others, and HSA reimbursements are taken to be in dollars.
- **A renewed mortgage** carries one grandfathered balance in its renewal state (the largest of the caps of the
  systems taxing the borrower), and a loan resumed from it gives that balance to every system with a grandfather
  month.
- **Cross-border tax.** Treaties, segments, citizens abroad and re-sourcing are described in
  [moving-between-countries.md](moving-between-countries.md), with the U.S. side (citizens abroad, dual-status
  years, non-resident aliens, Form 1116 and Form 2555, foreign accounts and PFICs, §988, estates, Medicare abroad)
  in its "The United States" section.
- **Currencies.** The cost bands of children and long-term care and the end-of-life
  costs are the residence country's cost levels, in its currency, which is the spending's (an entered cost is the
  spending's); medical cost bands are in the health system's currency and insurance premiums in the policy's, both
  converted. Inheritances are converted: a
  decedent's carried debt becomes the heir's in the heir's currency, an inherited lump sum lands converted, and an
  inherited ten-year account keeps the currency of the account it came from.
- **A spending budget that never moved** grows with the reporting currency's inflation, even in a foreign currency;
  only a moved budget follows its currency's CPI.
- **Sizing a tax-deferred draw** walks each member's sources up to the member's balance added in the accounts' own
  currencies; a registered account's part is converted into its currency at this month's rate. A member whose
  accounts are in several currencies can be drained in the walk before or after the real draw drains them. An account
  with tax withheld that the draw empties is counted at what it brings, and the next account is sized for the rest. The U.S.
  return figures a prospective penalty on a registered account at its own country's rate as a U.S. penalty
  (`Person.prospective_penalty`), so a household on a joint U.S. return sizes a foreign plan's penalty there too.
  Withdrawal withholding is figured on each account's draw; a waterfall step that pays as it goes (the monthly bills)
  is exact.
- **Basis records of a system** (`keeps_basis`) see the engine's purchases, sales, gifts and step-ups of brokerage
  accounts whose owner it is connected to that year; the waterfall sizes a sale on the gain each of them would book
  (`prospective_gain`), and on the engine's lots for a system that does not say.
  A joint account is reported once, to the systems of either owner. A rule that looks past the year's end (a loss
  denied by a repurchase in the next month, such as Canada's superficial-loss rule across December and January)
  cannot reach back into a year already settled.

## The United States pack

The U.S. is a pack like any other: everything it does goes through a slot, registry or hook that any pack can fill
(the tables in [Adding a country](#adding-a-country)), and the stub packs fill each one too. It is the first pack
(`order` 0), so it is the registry's default country, and the most complete. A model with no U.S. connection loads
no U.S. config, makes no U.S. record for anyone, writes no U.S. column and shows no dollars.

### What lives in `countries/us/`

| Module | What it is |
|---|---|
| `__init__.py` | `COUNTRY` (also `US`) and the dollar (`USD`). |
| `tax_system.py`, `filing_unit.py`, `calendar.py` | `USTaxSystem`, the filing unit that owns a U.S. return (`USFilingUnit`) and the April 15 calendar. |
| `tax/` | The return engine: `federal`, `state`, `fica`, `deductions`, `credits`, `household`, `amt`, `qbi`, `ptc`, `payments`, `self_employment`, `return_record` (`TaxReturn`) and `tax`. |
| `income_rules.py`, `regions.py`, `explain.py` | The U.S. groupings of the shared income vocabulary, the states as region packs, and the return's `explain()` section. |
| `payroll.py`, `employer_plans.py`, `payroll_deductions.py` | FICA and withholding, the 401(k) and self-employed plans, and the paycheck's §125, FSA, HSA and commuter items. |
| `accounts.py`, `hsa_limit.py`, `treatment.py`, `agents/` | The account kinds and their limits, the HSA limit that a person's HSAs and a couple share, their U.S. treatments, and the classes: `base.py`, `job401k.py`, `traditional_ira.py`, `roth_ira.py`, `hsa.py`, `inherited.py`, `plan529.py`, `social_security.py` (the claim), `medicare.py` and `marketplace.py`. |
| `social_security.py`, `health.py`, `medicaid.py`, `mortality.py`, `annuity_tables.py`, `property.py`, `estate.py` | Social Security as a public pension program, the health system (Medicare, the ACA marketplace, Medicaid's long-term care), the SSA life table, the Treasury's tables for the untaxed share of an annuity, the property rules (PMI) and the estate tax. |
| `cross_border.py`, `validate.py` | The U.S. side of a life across borders ([moving-between-countries.md](moving-between-countries.md)) and its checks. |
| `profile.py`, `person_rules.py`, `ages.py`, `tax_unit.py` | A person's U.S. record (`USProfile`, `us_profile`, `us_record`), the return helpers and named draws as functions of a person, when a person attains an age, and `TaxUnit`. |
| `config.py`, `data/financial_defaults.yaml`, `tree.py` | The U.S. config models (`USConfigModel`) and data, and the config tree's legacy accessors. |
| `spec.py`, `spec_builders.py`, `spec_extract.py`, `checks.py` | The spec fragment, its builders, its extractors and its validator checks. |
| `frame.py`, `invariants.py`, `reconcile/` | The U.S. model-frame columns, invariants and reconciler. |
| `policies.py`, `services/` | The Roth conversion policy and the single-person payment and tax services. |
| `aliases.py` | The alias table: the U.S. spellings on neutral classes. |

### How it plugs in

`COUNTRY` fills every slot but `realized_economy` and `realized_fx`: its config model (the U.S. tree, the one
config model that extends the neutral base: `model.financial_config` holds it, loaded only when read), tax system,
account kinds, Social Security, health system, property rules, mortality table, spec fragment, profile, frame
columns, invariants, tools, `check_region` (a state needs a state tax pack), reconciler, `retirement_event_age`
(59.5), the two legacy output flags and its alias table. Its tax system (`USTaxSystem`) overrides every optional hook
of `TaxSystemDefaults` except `covered_programs`, `on_emigrate`, `on_immigrate`, `benefits`, `household_benefits`,
`benefit_recipient`, `household_pass`, `on_death`, `record_basis`, `prospective_gain` and `withdrawal_withholding`, and sets
`taxes_citizens_abroad`, `taxes_nonresident_estates` and `payroll_on_return`. Inside the pack, code reads the U.S. record (`us_profile(person)`), the U.S. filing
unit (`coordinator.filing_unit("US").state`) and the pack's functions directly; the alias names are for code outside
it.

### What it keeps for compatibility

Users of the U.S. pack keep every name they relied on. Each is a legacy spelling the pack registers through a
generic mechanism ([the alias tiers](#compatibility-the-alias-tiers)); none gives the U.S. a capability another pack
lacks.

- **Outputs** (permanent). `frame_replaces_neutral`: a model whose only country is the U.S., in one currency, writes
  the U.S. columns (`401k Balance`, `Federal Taxes`, `AGI`, ...) instead of the neutral ones. `legacy_return_keys`:
  its returns answer `tax_returns[(year, unit_id)]`, and iteration, `len` and `for_year` are its returns, so
  `result.json` keeps its shape. Its balance labels are the bare `TaxDue:<id>` and `TaxRefund:<id>`. The
  dollar-named spellings stay beside the neutral ones: `RunResult.real_dollars()` and `--real-dollars`.
- **Spec keys.** The U.S. fields of the neutral models (`legacy_fields`, listed in the spec reference's United States
  section): `meta.default_state`, `people[].residency[].state`, `people[].healthcare.medicare`, `people[].healthcare.medicaid`, `people[].roth_conversion`,
  `people[].jobs[].payroll`, a business's `sstb`, `estimated_payments`, a health policy's `marketplace`, a mortgage's
  `acquisition_debt` and `grandfathered_debt`, a holding's `state_tax_exempt` and `tax_exempt`, and a student loan's
  `qualifying_payments`; and the values `kind: iso` of a stock option, `instrument: i_bond` and `donation_type: qcd`. One table
  (`countries/us/spec.py`, `fields`) is that list and what the validator goes by: in a household that the U.S. has no say in, an
  incentive stock option and an I bond are refused (`us_term_abroad`), since the engine would leave their income untaxed, and the
  others are said to be unused (`unused_field`). Last year's return, which the estimated tax of the
  first year goes by, is in the person's `tax_history.us` (`returns`).
- **Attribute names** (permanent, from the alias table `countries/us/aliases.py`): on `Person` the U.S. record's
  attributes (`filing_status`, `agi_history`, the carryforwards, `estate_exemption_used`, ...), the return helpers
  (`agi()`, `itemized_deductions()`, `federal_deductions()`, ...) and the named draws (`withdraw_from_pretax_401ks()`,
  `withdraw_from_roth_iras()`, ...), 61 names in all; on `Family` `filing_status`, `federal_deductions`,
  `combined_taxable_income`, `total_itemized_deductions` and `withdraw_from_pretax_401ks`; on
  `PaymentUnit` the return's lines (`agi()`, `get_income_taxes_due()`, `state`, ...); on `IncomeLedger` the U.S.
  groupings (`ordinary_taxable`, `fica_wages`, `usd_entries()`, ...); on `LifeModel` the config tree's accessors
  (`model.config`, `config_for_year(year)`, `year_config`, `tax_params_for_year(year)`), on `YearContext` `config`
  and on `FinancialConfig` `tax_year(year)`; `LongTermCare.medicaid_eligible()` and `medicaid_paid_this_year`;
  `Dependent.qualifies_for_head_of_household`; `Mortgage.grandfathered_cap` (the U.S. one,
  `grandfathered_cap_for("US")`, and its setter, `set_grandfathered_cap("US", value)`). The alias table lists every
  name by class. Constructor arguments keep their names
  too (`Person(state=)`, `LongTermCare(medicaid=)`).
- **Import paths** (kept through the deprecation schedule): the modules that moved into the pack keep their old
  paths as alias modules (`life_model.tax.federal`, `life_model.account.job401k`, `life_model.limits`, ...), and
  moved names stay importable from the modules that remain (`life_model.healthcare.Medicare`,
  `life_model.config.models.USConfigModel`, ...). [Migrating Python code](migrating-python.md) lists each with its
  new path.

## Compatibility: the alias tiers

| Tier | What | Rule | Mechanism |
|---|---|---|---|
| A: user data and outputs | Spec keys (by `spec_version`), CLI flags, `life_model.*` top-level names, frame column titles, `tax_returns[(year, unit_id)]`, `result.json` fields, event and ledger kinds. | Permanent, without a warning; a spec key moves only with a new `spec_version`, which `life-model migrate` applies to a file. | `life-model migrate` (`spec/migrate.py`) for spec keys, `Country.frame_replaces_neutral`, `Country.legacy_return_keys`. |
| B: Python names on neutral classes | `person.filing_status`, `unit.agi()`, `ledger.ordinary_taxable`, `model.config`, `withdraw_from_pretax_accounts`, `TaxUnit` and every other name in the alias table (`countries/us/aliases.py`). | Permanent, without a warning. | The pack's `AliasTable` (`Country.aliases`), installed on the classes that accept aliases. |
| C: import paths of moved modules and names | `life_model.tax.federal` and the other moved modules, and the moved names of `config.models`, `policies`, `healthcare`, `dependents`, `base_classes`, ... | Silent in the release that moves them; a `DeprecationWarning` from the next minor release; removed one release after that. [Migrating Python code](migrating-python.md) lists each and has commands that rewrite them. | Alias modules (`life_model/_aliases.py`) and lazy re-exports (a module `__getattr__`). |

Tier B is for code written against the U.S. names. The U.S. pack's own code calls its functions, the profile and
the filing unit directly, and code outside the pack is written against the neutral API.

An **alias module** is a file at the old path that holds only its license header, a docstring and
`alias_module(__name__, "<new path>")`, which puts the new module object into `sys.modules` under the old name: `old
is new`, private names, `mock.patch` through the old path and module state all hold, in either import order.
`tests/test_alias_modules.py` lists every one (`MOVED`), and checks each file's shape and that the guide lists it.
`_aliases.DEPRECATED_IN` is the one switch for their warnings and those of the lazy re-exports (`warn_moved_name`),
on since 0.7.0; the Sphinx API reference documents each module once, at its new path. A **lazy re-export** is a
module-level `__getattr__` in a neutral module that imports the pack only when one of its listed names is read, so
importing the neutral module never imports the pack. `life_model.FilingStatus` is a top-level name, and so in tier
A.

## What neutral code may name

The neutral audit's allowlist (`tests/neutral_audit_allowlist.py`) holds only these exceptions, by reason:

1. **The registry** (`countries/__init__.py`): it discovers the packs and names none. It has no allowlist line.
2. **Alias modules** (tier C): each holds nothing but the alias call, and its target counts as an import of the
   pack. 28 lines: `account/hsa.py`, `account/inherited.py`, `account/job401k.py`, `account/roth_IRA.py`,
   `account/traditional_IRA.py`, `dependents/plan529.py`, `healthcare/medicare.py`, `insurance/social_security.py`,
   `limits.py`, `people/mortality.py`, `people/tax_unit.py`, `reconciliation.py`, `services/payment_service.py`,
   `services/tax_calculation_service.py`, `work/payroll.py`, and the 13 modules of the U.S. return engine in `tax/`
   (`amt`, `credits`, `deductions`, `federal`, `fica`, `household`, `payments`, `ptc`, `qbi`, `return_record`,
   `self_employment`, `state`, `tax`).
3. **Lazy legacy re-exports**: a module-level `__getattr__` that imports the pack only for its listed names. 9
   lines:

   | Module | Names |
   |---|---|
   | `life_model/__init__.py` | `FilingStatus` |
   | `base_classes.py` | `TaxAdvantagedAccount`, `RetirementAccount` |
   | `config/financial_config.py` | `YEAR_ONLY_FEDERAL_FIELDS` |
   | `config/models.py` | The U.S. config models: the names in `countries/us/config.py`'s `__all__` (`USConfigModel`, `FinancialConfigModel`, `US_STATE_CODES`, `UnknownStateError`, `StateTaxPack`, ...) |
   | `dependents/__init__.py` | `Plan529` |
   | `healthcare/__init__.py` | `Medicare` |
   | `housing/home.py` | `qualified_residence_interest` |
   | `policies.py` | `RothConversionPolicy`, `bracket_top`, `conversion_room`, `convert_to_roth` |
   | `tax/income.py` | `PREFERENTIAL_TYPES`, `NON_TAXABLE_TYPES`, `NET_INVESTMENT_TYPES`, `US_TAX_CURRENCY`, `entry_in_usd` |

4. **The U.S. legacy-placement spec models**: `spec/schema.py`. They describe U.S. concepts with no
   country-code literal and no pack import, so they have no allowlist line.
5. **Product rules the U.S. tax system reads**, kept with the product: the Repayment Assistance Plan in
   `debt/student_loan.py` (its one line: `StudentLoan` reads `model.config` once, for the plan's parameters; the
   borrower's income is its country's `adjusted_income`, and who shares it the `return_household`), and, with no line (no pack import, no country-code
   literal), the §72 gains-first and exclusion-ratio rules of `insurance/annuity.py` (its early-withdrawal tax is
   each taxing system's `annuity_withdrawal`, the Treasury's tables its country's `annuity_exclusion_ratio`, and the deduction for basis not
   recovered by a death each taxing system's `unrecovered_basis`), the
   fixed-income kinds of `account/fixed_income.py` (a CD's early
   withdrawal penalty is booked as negative ordinary income in the holding's currency, a fund's step-up), the FIFO default and step-up
   of `account/brokerage.py`, the ESPP and ISO rules of `work/stock.py`, the U.S.-flavored `IncomeType` members of
   `tax/income.py`.
6. **Outside the audit's scope**: the tests, and `scripts/`, which is
   outside the package. `scripts/household_goldens.py` refuses a non-U.S. golden itself.

The Tier B scan's lists (same file) hold the legacy spellings neutral code may still use:

- `TIER_B_SHARED`: names a neutral class defines for itself, which the scan cannot tell from the U.S. alias by
  spelling: `pay_bills` (`PaymentUnit.pay_bills`), `state` (`FilingUnit.state`), `tax_returns` (`LifeModel.tax_returns`,
  `RunResult.tax_returns`) and `wages` (a payroll item's and a payroll check's field).
- `TIER_B_ALLOWLIST`: one use, `FinancialConfig`'s legacy helper reading the U.S. tree's `standard_deduction` field
  (`config/financial_config.py`).

## Canada

The Canadian pack (`life_model/countries/ca/`) is for a household that lives in Ontario. Its structure is complete,
and its Canadian law and data are filled in one *feature* at a time (`countries/ca/features.py`). Until a feature is
filled in, the validator refuses a household that needs it with `country_data_incomplete`, naming the feature and
what in the spec needs it, and the code that needs it raises `CountryFeatureMissing`. There are no placeholder
numbers: a part that is not filled in is an error, never a guess.

What is real today:

- **The country.** `Country("CA")`, currency CAD, region field `province` with the 13 province and territory codes.
  Only Ontario has a tax pack: a residence in another province or territory is an error (`unknown_region`), and a
  Canadian residence needs a province (`missing_region`). Quebec, with its own return and pension plan, is not
  modeled.
- **The tax system** (`CATaxSystem`). Canada taxes a person connected to it (a residence, an account or a job there)
  as a resident in the months they live in Canada and a non-resident otherwise; everyone files their own return; the
  year settles on April 30 of the next year, or as a December lump when nothing was withheld or paid in instalments (the tax
  withheld from an RRSP or a RRIF withdrawal that pays it is part of the payment, and what is over comes back at once);
  benefits run over the July-to-June benefit year that a return determines. A return is its income in CAD, the
  federal part, the province's part and the payroll contributions settled on it (`TaxPart`s), recorded as a
  `TaxResult` whose detail is a `CAReturn` with the form lines the parts report.
- **The spec.** The region field `province` (`{from: YYYY-MM, country: CA, province: ON}`), the public pension
  entries `ca_cpp` (the CPP statement, the record of earnings or the pension already paid) and `ca_oas` (the age it is
  claimed at; its years in Canada before the run are the person's `prior_residence`), the tax elections `pension_split`,
  `rrif_spouse_age`, `fhsa_deduction`, `hbp_repayment` and `child_benefit_recipient`, the registered account kinds
  `rrsp`, `spousal_rrsp`, `rrif`, `tfsa`, `fhsa`, `lira` and `rpp_dc` (`{kind: <code>, country: CA}`),
  the events `convert_rrsp_to_rrif`, `hbp_withdrawal`, `fhsa_withdrawal` and `fhsa_transfer`, and a person's
  `tax_history.canada` with their returns from before the run (`returns`) and the years that homes sold before it used
  (`designated_years`). What an owner did with a first-home plan
  before the run is in the account's `canada` block, which a household saved during a run has too. See "Canada (CA)" under Countries in
  [the spec reference](household-spec.md#countries).
- **The config** (`CAConfigModel`, `countries/ca/data/financial_defaults.yaml`): the year-keyed `tax_years` table
  with one typed section per area, for 2026 and 2027, each naming its primary source. A section is empty until its
  feature is filled in; `earlier_years` has the benefits that the 2024 and 2025 returns determine, and the `indexation`
  section grows the last published year's amounts with prices.
- **The other parts.** The Canada Pension Plan (`ca_cpp`, a coverage record) and Old Age Security (`ca_oas`, a
  residence record), the account kinds, the health system, the property rules, the mortality table, and the person
  profile (`person.profile("CA")`), which keeps the year's payments, the settled returns and the adjusted cost base
  pools (`ACBPools`, value-based, one per security across a person's accounts that name the same `security`, an
  account without one its own pool), which the tax system keeps through `keeps_basis` and `record_basis`.

**Couples.** Canada files everyone individually; a couple's interactions (credit transfers, pension splitting, the
spouse amount) are the `federal_tax` feature's household pass (`CATaxSystem.household_pass`), which runs whenever a
married couple shares a payment unit. The engine knows only marriages (`relationships.marriages`, the `marry`
event): a common-law partner (ITA s.248(1), a "spouse or common-law partner" throughout the Act) is entered as a
marriage, which also makes the pair one payment unit and one family for the benefits. There is no separate partner
relationship, so a household where the distinction matters outside the tax (a U.S. return, survivor benefits of
another country) cannot be told apart.

**Children and benefits.** Enter each child's costs (`cost_override_annual`, and `college_cost_annual` when the run
reaches 18): there is no Canadian figure to fall back on, so the validator refuses a child without them
(`child_cost_not_given`). Statistics Canada estimates what parents spend on a child, but with a share of the family's housing,
which the model already counts. The care that is deducted goes in `care_expenses_annual`; it stops at the 13th birthday.

On the return a single parent claims the amount for an eligible dependant, the lower income of a couple deducts child care
expenses (Form T778), and Ontario gives its child care tax credit and a tax reduction for each child. In the year a parent dies
their last return deducts the care paid through the month of the death, and the surviving spouse's what that return does not
claim of the year's (or the other way around, when that gives the lower tax). An heir who takes the children deducts the care
paid after the death.

The Canada Child Benefit with the Ontario Child Benefit, the GST/HST credit (since July 2026 the Canada Groceries and Essentials
Benefit) and the Ontario Trillium Benefit are paid from July to June on the return of the year before, tested on the net income
of both spouses:

- Each month counts the children of that month: a child is paid for from the month after the birth, changes age band the
  month after the 6th birthday, and is last paid for in the month of the 18th.
- The child benefits go to the person who elects it (`tax_elections: [{election: child_benefit_recipient, person: kim}]`), the one
  primarily responsible for the children. Its `from` and `until` are the years of the returns that set the payments: `from: 2028`
  starts in July 2029. Without it they go to the mother, when exactly one of the couple is a woman
  (`people[].gender`), as the CRA presumes, else to the first of the couple. The other benefits go to the first of the couple: the CRA pays
  the one whose return it assesses first (Booklet RC4210), which the model does not know. The first of the couple is the first spouse of
  the marriage in a household spec, and in Python code goes by name. It is the same for spouses who pay separately
  (`Family(shared_waterfall=False)`).
- When people marry or one dies, the payments left are figured again from the next month, on the incomes of who is there
  then. In the month of a death the surviving spouse has the payment, and without a spouse the estate has it. The children of a
  parent without a spouse go to the heir, who has their benefits from the next month.
- Without a spouse or a child, the Ontario sales tax credit is for the months that begin after the 19th birthday, and the energy
  and property tax credit for those after the 18th.
- A small benefit is paid at once: less than $240 a year of the Canada Child Benefit, less than $50 a quarter of the credit, or
  at most $500 a year of the Ontario Trillium Benefit ($360 to June 2026). That is in July, or in the first month with an amount when
  the family begins to have it later: a first child is born, or somebody turns 19. The CRA says "or at a later date" for the child
  benefit and does not name the month; the model takes the first one that is due. A later birth does not change that payment: what
  the child adds is paid in its own months. When the family changes after the payment, what it had for the months left comes off
  what the family is due for them. Without a spouse, the estate repays what it had for the months after the death (ledger kind
  `benefit_repaid`), as far as the money in the bank goes: the CRA's Trillium Benefit questions and answers, 24, and Booklet RC4210
  say that the estate has no payment for them. An heir who is not the spouse then has the children's benefits whole.
- The one-time payment of June 2026 is twice January 2026's credit, for January's family. After a marriage each of the two has their
  own, and after a death the surviving spouse has it. The estate of a person who leaves no spouse has it when they die in June, and
  not when they die before: the CRA pays no credit to the
  estate of somebody who died before the month of a payment. Its pages do not say whether this one, which the law dates to January,
  is an exception.
- The run's first months are paid on returns from before it. Enter them, from the notices of assessment:

  ```yaml
  people:
    - id: pat
      tax_history:
        canada:
          returns:
            - {year: 2024, net_income: 45000}   # sets January to June 2026
            - {year: 2025, net_income: 47000, rent_annual: 18000}   # sets July 2026 to June 2027
  ```

  Without them these benefits start in July of the second year. The validator warns a family with a child
  (`earlier_returns_not_given`); a household without one gets no warning, and may miss the credits. A run that starts after
  January also needs its first year's whole net income.
  A run takes the family it starts with to have been the same since the July before. A small benefit due before the start is taken as paid,
  and the payment of June 2026 goes by the family at the start. So a household saved between a marriage or a death and June 2026,
  and loaded again, has that payment once, but for the family as it is then.
- The federal amounts of July 2027 are the CRA's. Ontario's are not published yet, and are the last ones grown with prices.

**What the returns leave out.** These hold for the features marked done:

- *Income tax.* Every dividend from Canada is an eligible one. Medical expenses, tuition and moving expenses are not claimed.
  A net capital loss is carried forward, never back. Gifts are claimed on the giver's own return, as much as lowers the
  year's tax, and the rest in the next five years. A last return claims them up to the whole net income, and what it leaves is
  claimed on the return of the year before, up to that year's whole net income (Pamphlet P113, "Gifts in the year of death"): the
  refund comes with the last return's balance. For a death in the first year of a run there is no such return, and the rest is lost. The Canada caregiver amount, the disability amounts and the Canada
  workers benefit are not claimed. A couple who marry in a year have the spouse amount for it, not an eligible
  dependant, and can split the pension of the months they were married in. Somebody widowed who marries again in the same year
  files as a couple with the new spouse, and claims the late spouse's unused age and pension amounts where they are worth more than
  the new one's; the last return of the one who died then has no pension split. It claims the spouse amount for the survivor, as the
  new spouse may too, and the survivor's unused age and pension amounts only when the new spouse does not. That both may claim the
  survivor follows a CRA letter of 2004 (document 2003-0050255, read in a published summary), which says that it may not be the
  CRA's current position; the CRA's current guide does not address the case. That the survivor may choose the better of the two
  spouses' unused amounts is an inference: the guide lets a survivor have the late spouse's and does not mention a remarriage. The 2027 amounts the CRA marks as proposed are used as published.
- *Payroll.* Income tax is withheld on the payee's own claim only (no spouse or eligible dependant amount on the TD1, and no
  child care), and tax withheld on pension income that a couple splits stays with the spouse who received it. Two jobs at one
  employer (the same `company`) are one pay: they share its CPP and EI maximums and the month's CPP exemption, and income tax is
  withheld on the two together. Two employers each withhold on their own pay. The personal amounts are claimed at one payer, as
  Form TD1 asks: the employer or pension plan that pays the most a year, from month to month. The others withhold with a claim
  of 0, or nothing when the year's total income is no more than the claim: what the payers, CPP and OAS pay a year, the RRIFs'
  minimum, a year's interest, dividends and business profit at the month's amounts, and any other income from the month after
  it. Tax can still be due in April, since each withholds
  at the rates of its own pay. The claim goes by that payer's own pay: other income does not lower the age amount in it, and an
  employer's does not have the pension income amount.
  Instalments follow the prior-year option, and end at a death: those due in the month of the death or later are not paid.
- *Tax withheld from RRSPs, RRIFs and FHSAs.* Each withdrawal is a request of its own, with the rate for its own amount: ten
  monthly withdrawals of 5,000 have 10% withheld. A payer who is asked once for 50,000 and pays it in ten parts
  withholds the rate of the whole, 30%, from each, and so does a RRIF with a standing order above its minimum. The
  return is the same either way: only the month the tax is paid differs.
- *Benefits.* The child disability benefit, shared custody, the Northern Ontario energy credit and the seniors' homeowners'
  property tax grant are left out. Every home and rental the family pays for counts for the energy and property tax credit.
- *Registered accounts.* A contribution in the first 60 days of a year is deducted in that year, not the one before.
  The monthly tax on an over-contribution goes on until it is withdrawn or new room covers it, and nothing is waived. For
  an RRSP it is on what is over at the month's end, so not in the month of a death, and a withdrawal lowers it whether it
  came before the contribution or after; for a TFSA or an FHSA the month of the death counts, and from the next month the
  excess is the contribution of a spouse who takes the account over. In a run that starts part-way through a year the tax is
  for the months from its start, like a RRIF's minimum.
  An RRSP becomes a RRIF at the end of the year its owner turns 71, and the plans that paid into it end. The validator refuses an
  RRSP held after that year, a plan or an event that contributes to a RRIF (`rrif_takes_no_contributions`), an event on an RRSP
  that is a RRIF by then (`event_after_rrsp_became_rrif`), and money in a TFSA before the year its owner turns 18.
  A contribution that was never deducted is income when it is withdrawn, and can still be deducted later: the deduction for
  withdrawing it instead (Form T746) is not claimed.
  Who reports a withdrawal from a spousal RRSP or RRIF is figured again at the year end, when all of the year's contributions
  are known, with the marriage and the residence as they were in the month of the withdrawal. A December withdrawal from two
  spousal plans of the same owner is sized as if the contributor could report the whole of their contributions for each.
- *Canada Pension Plan.* Disability and children's benefits, credit splitting after a divorce, pension sharing between spouses and
  the enhanced plan's credits for years with a young child are not modeled. A statement's pension at 65 grows with the plan's
  maximum earnings, not with the work done in the run, and is taken as all base pension when a survivor's pension is combined
  with it. A pension from the record is figured when it starts and again the next January, without back pay. The death benefit
  goes to whoever inherits, and is not paid when nobody does. For a pension already paid (`pension_paid_monthly`), give the
  post-retirement benefits in it as `post_retirement_paid_monthly` when the person is married or has a survivor's pension. They
  come from work done while receiving the pension, and a survivor's pension is not figured on them; without the field the
  whole amount is taken as the retirement pension. It is taken back to age 65 at the early or late rate of the year it started.
- *Old Age Security.* The full pension changes each quarter: the published amounts, then a quarter of a year's CAD inflation at a
  time. The recovery tax is withheld from the payments of July to June by the return of the year before, so none is in a
  run's first eighteen months, and the return settles it. The Guaranteed Income Supplement and the Allowances are not paid:
  a household whose income is under their limits is warned when it runs, and the event log names the year. Also left out are
  payments for months before the application, the full pension under the rules for people in Canada before July 1977 (state
  `residence_years_at_claim: 40`) and a pension under a social security agreement for someone short of ten years. The months before the
  run and after the claim are taken to have been lived in Canada.
- *First-home plans.* See "Buying a first home" below for the rules by month, the dates and the simplifications.
- *Investments.* Gains are on the average cost, which starts from the cost of the lots or from the account's
  `canada.adjusted_cost_base`. The model splits what a couple's joint account earns evenly: interest, dividends, gains and any denied
  loss are half each on the two returns, whoever it is titled to. For interest the CRA goes by what
  each of them contributed ("Line 12100 – Interest and other investment income"). When one spouse paid in everything, hold the account in that spouse's name
  alone (`joint: false`): there are no other shares. The superficial-loss rule counts months (the month before, of and after a sale), within one year.
  The part of a loss it denies is by value, what was bought over what was sold, where the CRA counts units. The two are
  the same at a steady price or within a month. After a fall in the price since the sale too little is denied, after a rise
  too much, and the other way round for a purchase in the month before the sale.
- *Homes.* Every home is taken to be lived in. A couple's joint home is half each spouse's, and each reports half of the gain
  (`joint: false` for a home of one of them). The home sold first takes the years it needs for the principal residence
  exemption, and a home sold when no year is left has none. That is so for homes sold in the same year too, where the
  owner may choose on the return and could do better by giving the years to the home that gained more a year. A couple
  shares the years they were married throughout, so the years up to and including that of a marriage in the run stay each
  one's own. A marriage from before the run is taken to have lasted throughout, and so is one of the run in a household
  saved after it. A home without a `purchase_year` counts from the first year of the run, also of one saved and run on. Homes that
  pass together at a death to someone other than the spouse, or to nobody, have the years where they exempt the most gain.
  A home sold within twelve months of its purchase is taxed in full whatever the reason for the sale. The land
  transfer tax on a purchase goes by the home's `municipality` (`Toronto` has a tax of its own) and the event's
  `first_time_buyer` (its refunds).
  That tax and the closing costs (`closing_cost_pct`, or its default) join the home's cost, unless the event gives a
  `cost_basis` or the U.S. taxes the buyer too: a home has one cost, and for a U.S. citizen in Canada it is the price, so
  Canada's gain is too large by those costs. Prepaid property tax and the costs of the mortgage are no cost of the home, so
  leave them out of the closing costs; the mortgage insurance premium is not counted. The years that homes sold before the run used
  are in the person's `tax_history.canada` (`designated_years`), and a home bought in the twelve months before the run needs the month
  in its `purchase_year` (`2025-11`): a year alone counts from January. A household saved during a run has both.
- *Deaths.* What passes to a spouse is not taxed until the spouse sells or withdraws it; what passes to anyone else is taxed on
  the final return. The value of a RRIF at the death is other income, which is not pension income; what a spouse is paid
  from a RRIF they took over is, at any age, but not what they report as the contributor to a spousal plan for the months
  before the death. The minimum of a RRIF taken over stays on the age the owner who died would have been, or on the younger
  spouse's if they had elected it. An RRSP becomes a RRIF of the spouse's own when they are past the year they turned 71. Every
  estate pays the Estate Administration Tax on what passes by the will,
  which includes a registered account unless its `beneficiary` is set from Python, and a home less its mortgage and what is
  owed on its lines of credit. When no one inherits, the estate pays the Estate Administration Tax and then the tax of
  the last return, at the death. In the year one of a couple dies, Ontario's low-income (LIFT) and child care (CARE) credits
  are figured on each one's own income, and the reduction for the children goes to the return it reduces more.

**Buying a first home.** An `hbp_withdrawal` and an `fhsa_withdrawal` with a `home` name the home of a `buy_home` event, and
both can pay for the same one.

- *Who is a first-time buyer* differs by law, so each test is its own (`countries/ca/first_home.py`). To open an FHSA: no home
  of the person or their spouse lived in during this calendar year or the four before. For an FHSA's qualifying withdrawal: the
  same years, the person's own homes only, and not the last 30 days. For the Home Buyers' Plan: the same years, a spouse's home
  too, and not the last 30 days. A spouse's homes count from the marriage on. After a spouse's death a home the couple owned
  together still counts, since it was the survivor's too, also when they marry again; one that only the late spouse owned does
  not (the CRA asks about the spouse at the time of the withdrawal or the opening). For the land transfer tax refund: never to have owned a home anywhere, which the
  spec cannot tell, so the purchase says it (`first_time_buyer: true` on the event). The validator warns when it is not said beside a first-home
  withdrawal, or when the spec contradicts it. A home sold before the run is told by
  its owner, with or without a registered account: `people[].last_lived_in_own_home: 2023`, the last year
  they lived in it, for each owner of a joint home.
- *Which home.* It must be in Canada, and the person who withdraws must own a share of it: they buy it, or they are married by
  the purchase and it is `joint`. A couple who buy a joint home can each withdraw from their own plans. The validator refuses
  any other withdrawal, and in a run it is an ordinary, taxed one.
- *When.* The home is bought from the month before the withdrawal to the end of September of the next year. Money that is to pay
  for it must be withdrawn first: in an earlier month or on an earlier `at.day` (the order of the events in the
  spec does not count). It is then in the bank at the closing, and a down payment by `cash_funding` uses it. The
  validator warns of a withdrawal that comes after the purchase. It is sized after the land transfer tax, with Toronto's
  and a first-time buyer's refund.
- *The 89-day rule.* An RRSP contribution less than 90 days before a Home Buyers' Plan withdrawal is not deductible, as far
  as the withdrawal took it out. The oldest money leaves first, so that is what the recent contributions are more than what
  is left in that RRSP. Events happen at the start of a month and a contribution plan pays at its end, so the rule reaches
  what a plan paid in the three months before the withdrawal's, and what an event contributed in that month or the two before.
  A contribution of the year before that the rule reaches stays deducted.
- *Repayment* starts in the second year after the first withdrawal, or in the fifth for a first withdrawal from 2022 to
  2028: 2031 for one in 2026, 2032 for one in 2027. Each year's share is the balance over the years left of fifteen. RRSP
  contributions are repayments up to the year's share unless `hbp_repayment` says otherwise, and what is missing is
  income. After the year the person turns 71 every share is income.
- *The FHSA's end* is December 31 of the fifteenth year, of the year the holder turns 71, or of the year after the first
  qualifying withdrawal. What is left then moves to an RRSP or a RRIF, except an excess, which is income and no longer an
  excess. One that the accounts do not hold is taxed until the next years' limits cover it.
- *The FHSA's deduction.* Contributions are deducted at once unless `fhsa_deduction` says otherwise. What was put in above a
  year's limit is deducted in the later years whose limits cover it, also when it was withdrawn as income since. A taxable
  withdrawal gives room back the next January, but does not raise the deduction limit. In a spec, what was above the
  limits before the run is `above_limits`, not `contributed`; the validator warns of a `contributed` that the limits
  since the opening cannot hold (`fhsa_contributed_above_limits`). It refuses an `opening_room` that no FHSA can have
  (`fhsa_room_above_limit`): more than 8,000 in the year of the opening, or 16,000 in a later one, besides `restored_room`, or more
  than `contributed` leaves of the lifetime 40,000.
- *The home buyers' amount* (line 31270, 10,000 at the lowest rate) is claimed for a home bought in the run by somebody who, and
  whose spouse, owned none that year before the purchase nor in the four years before. The spouse is the one at the purchase, so a
  home that only a late spouse owned counts for a purchase before the death, not after it. A couple who both qualify divide it so that
  it saves the most. A home sold before the run counts when it is given in `people[].last_lived_in_own_home`.
- *A death.* A spouse who could open an FHSA becomes its successor holder, and any other spouse receives it as an RRSP or a RRIF;
  neither is taxed. Any other heir has what they receive as income, with tax withheld, and with no heir the estate is taxed at
  the rates of a graduated rate estate: an FHSA is never income of the person who died. A surviving spouse is taken to
  continue the repayments of the Home Buyers' Plan; with none, the balance is income on the final return. No share of what they
  take over is due in the year of the death.
- *Saving.* A household saved during a run (`spec_from_model`) has each person's history in the `canada` block of an account:
  the FHSA's on an FHSA (on the RRSP or RRIF once the FHSAs had to close), the Home Buyers' Plan's on an RRSP or a RRIF, and for a
  RRIF taken over from a spouse who died the birth year its minimum goes by (`taken_over_birth_year`). A brokerage account has its
  adjusted cost base in CAD (`adjusted_cost_base`) where that is not the cost of its lots. Saved at a
  year's end and run on, it has the returns of the uninterrupted run. Saved part-way through a year, it starts that
  year again, and a taxable FHSA withdrawal made in it gives no room back the next January. A marriage of the run is
  taken as one from before it. The history of a plan whose account is gone has
  nowhere to be kept, and the save warns.
  An event still to come on an RRSP or an FHSA that is something else by its date (a survivor's conversion of an RRSP they
  hold as a RRIF, a withdrawal from an FHSA that has closed) does nothing, and is left out.
  An RRSP's own contributions are not in the saved household: one above the room that is still to be deducted, and, part-way
  through a year, what went in that year, are not deducted after it.
- *Not modeled:* canceling a Home Buyers' Plan withdrawal when the purchase falls through, and taking an FHSA's
  excess out as a designated amount.

The features and their status (generated from `features.py` by `scripts/generate_country_status.py`):

<!-- BEGIN: Canada feature status (scripts/generate_country_status.py writes this table) -->

| Feature | Status | What it covers | Needed by |
|---|---|---|---|
| `federal_tax` (Federal income tax (T1)) | done | Net and taxable income, the federal brackets, the non-refundable credits at the lowest rate (basic personal amount and its phase-down, age, spouse, eligible dependant, pension income, Canada employment, home buyers, CPP and EI), the deduction for child care expenses, charitable gifts and their carry-forward, the top-up tax credit, the dividend gross-up and credit, the capital-gain inclusion rate, net capital losses carried forward, the household pass (the spouse amount, transfers of the age and pension amounts, pension splitting) and the alternative minimum tax with its carryover. | Every Canadian resident. |
| `ontario_tax` (Ontario income tax (ON428)) | done | The Ontario brackets and credits on federal taxable income, the surtax, the Ontario dividend credit, the Ontario Health Premium, the Ontario tax reduction, the low-income (LIFT) credit, the child care tax credit (CARE) and Ontario's part of the minimum tax. | Every Ontario resident. |
| `payroll` (Payroll contributions and withholding) | done | CPP (base and first additional), CPP2 and EI on each paycheque with the employer's share, the refund of over-contributions and of EI premiums on small earnings on the return, self-employed CPP, income tax withholding (the T4127 formulas, with the credits a person claims from their own age and income), the payer's withholding on a pension and a lump sum, and instalments (the prior-year option). | A Canadian resident with a job, self-employment or a pension paid in Canada. |
| `rrsp` (Registered Retirement Savings Plan) | done | RRSP and spousal RRSP room (earned income, the pension adjustment, carry-forward, the over-contribution allowance and its monthly tax), the deduction in the year of the contribution, withholding on withdrawals, and the attribution of a spousal plan's withdrawals. | An rrsp or spousal_rrsp account; jobs[].canada.pension_adjustment. |
| `rrif` (Registered Retirement Income Fund) | done | The conversion of an RRSP by the end of the year the owner reaches the conversion age (or earlier, by an event), the minimum withdrawal by age (with the younger-spouse election, and by the first owner's age after a spouse takes the fund over), and withholding on other withdrawals. | An rrif account; an RRSP (which must convert); a convert_rrsp_to_rrif event; a rrif_spouse_age election. |
| `group_plans` (Group and locked-in pension plans) | missing | A group RRSP or a defined-contribution registered pension plan on a job (its contributions within the room or the money purchase limit, the employer's share, the pension adjustment it reports), and the locked-in LIRA with its conversion to a LIF and the LIF's maximum withdrawal. | An rpp_dc or lira account. |
| `tfsa` (Tax-Free Savings Account) | done | TFSA room from the eligibility age or arrival, carried forward, a withdrawal restored on the next January 1, and the over-contribution tax. | A tfsa account. |
| `fhsa` (First Home Savings Account) | done | The annual and lifetime limits with carry-forward, deductible contributions (at once or later), the monthly tax on an excess, the tax-free qualifying withdrawal for a first home, transfers to and from an RRSP, closure at the plan's time limit, and what the holder's spouse, heir or estate receives at a death. | An fhsa account; an fhsa_withdrawal or fhsa_transfer event; an fhsa_deduction election. |
| `hbp` (Home Buyers' Plan) | done | RRSP withdrawals for a first home up to the limit, the 89-day rule, repayment over the repayment period, a shortfall added to income, and a death. | An hbp_withdrawal event; an hbp_repayment election; accounts[].canada.hbp_first_withdrawal. |
| `non_registered_acb` (Non-registered accounts (adjusted cost base)) | done | Gains on the average cost of identical properties across all of a taxpayer's accounts (the ACB pool), the superficial-loss rule, and foreign-currency holdings at each transaction's rate. | A brokerage account of a Canadian resident. |
| `cpp` (Canada Pension Plan) | done | The retirement pension from a statement estimate or the contributory record, the early and late adjustments, the post-retirement benefit, survivor rules, the death benefit and indexation. | A ca_cpp entry in people[].public_pensions; a claim on ca_cpp (by a non-resident too, with cross_border). |
| `oas` (Old Age Security) | done | The OAS pension by years of residence, deferral, the increase at the later age, the recovery tax on the return and its withholding, and the residence rule for payment abroad. The Guaranteed Income Supplement and the Allowances are not paid: a household whose income would give them is warned. | A ca_oas entry in people[].public_pensions; a claim on ca_oas (by a non-resident too, with cross_border). |
| `ccb` (Canada Child Benefit) | done | The benefit per child by age band, phased out on adjusted family net income by the number of children, and the Ontario Child Benefit paid with it, monthly over the July-to-June benefit year, for the children of each month; figured again when the parents marry or one dies. The child disability benefit and shared custody are left out. | A Canadian resident household with a child. |
| `gst_credit` (GST/HST credit) | done | The credit on adjusted family net income, with the single supplement, paid quarterly over the July-to-June benefit year. From July 2026 it is the Canada Groceries and Essentials Benefit, 25% higher to the 2029 return, with a one-time payment in June 2026. | Every Canadian resident household. |
| `trillium` (Ontario Trillium Benefit) | done | The Ontario sales tax credit, and the Ontario energy and property tax credit on the year's rent and property tax, on adjusted family net income, paid monthly over the July-to-June benefit year (a small one at once). The Northern Ontario energy credit and the seniors' homeowners' property tax grant are left out. | Every Ontario resident household. |
| `housing` (Housing) | partial: Ontario's sales tax on a mortgage insurance premium, paid in cash at closing, is not charged. | CMHC mortgage-default insurance added to the principal, Ontario land transfer tax with Toronto's municipal tax and the first-time-buyer refunds, no mortgage-interest deduction, and the principal residence exemption on a sale. | A home a Canadian resident owns or buys; a buy_home event's home.municipality and first_time_buyer. |
| `death` (Death and estates) | done | The deemed disposition of capital property at death with the spousal rollover, registered accounts on the final return unless they roll over, the TFSA successor holder, and the Ontario Estate Administration Tax. | A death in the run: a death_age it reaches, a die event, or stochastic mortality. |
| `health` (Health) | missing | OHIP, the Ontario Drug Benefit, out-of-pocket cost bands, long-term care co-payments and the medical expense credit's inputs. | Health costs for a Canadian resident (people[].healthcare). |
| `cost_levels` (Cost levels) | partial: The long-term care costs and hazards, the funeral cost and the final-year medical multiplier are missing. | What a household in Canada costs unless the spec enters its own, in CAD: the ages of a child's cost bands (their costs are the spec's to enter: no official figure follows the bands), the long-term care costs and hazards, and the funeral cost and final-year medical multiplier. | A Canadian resident's child; long-term care (people[].healthcare.long_term_care); healthcare costs charged at a death (people[].healthcare). |
| `life_table` (Life table) | missing | The Statistics Canada period life table, for stochastic mortality and annuity pricing while living in Canada. | Stochastic mortality, an annuity, or a pension's computed lump sum or actuarial survivor reduction for a Canadian resident. |
| `indexation` (Indexation) | done | Projecting the year table past its last published year by the CAD CPI, each indexed amount rounded to its multiple. | A run past the last year in tax_years (once the table has a year). |
| `cross_border` (Cross-border) | missing | Part-year and non-resident returns, the departure and arrival rules, Canada's view of foreign registered plans, and the foreign tax credit. | A Canadian connection in a month the person does not live in Canada (an account there, a citizenship, or a move); a Canadian resident's U.S. account, U.S. job or Social Security; a non-resident's claim on ca_cpp or ca_oas; an event that opens, buys or starts any of these. |

<!-- END: Canada feature status -->

How to fill a feature in, run the Canadian tests and add a Canadian golden is in "Filling in a country pack" in
`CONTRIBUTING.md`.

## The stub countries

Two stub countries in the test packs (`life_model/tests/stub_countries/`) exercise the protocol end to end:

- **ZZ** (currency ZZD) taxes residents at a flat 10%, and non-residents at a 15% final tax on the `PENSION`
  and `PRETAX_DISTRIBUTION` income sourced in ZZ, which it reports as foreign tax paid. It connects only a person
  tied to ZZ (one with a ZZ profile), as the `connections` contract asks; ZY connects only its residents and, with
  `taxes_citizens_abroad`, its citizens. It settles in March. Its
  coverage pension (`zz_pension`) covers every ZZ job (a 5% contribution under a withholding policy) and pays 1% of
  the covered earnings a year per year of coverage.
- **ZY** (currency ZYD) taxes residents' worldwide income at 10% up to 10,000 ZYD and 30% above, and credits
  foreign tax up to the ZY tax on the same income (one category). It settles in May. Its residence pension
  (`zy_pension`) pays 1/40 of 12,000 ZYD a year per whole year of residence after 18, with ten years needed.

Their hooks: ZZ has a stub mortality table (`q` 1% for men, half for women, below 80; 1.0 from 80) and a
health system covering every resident for a flat 1,200 ZZD a year, with a premium subsidy and a care aid. ZY has no
health model or mortality table, a 2% transfer tax at purchase and a 1.5% probate fee; its death rules step brokerage
bases up. `tests/test_country_hooks.py` runs them, including a ZY death whose hooks run in order.

Between them they fill every slot and hook the U.S. pack fills (the acceptance tests check it): both publish cost
levels (the packaged U.S. numbers in their currencies) and supply a spec fragment. ZZ marks a retirement-age event at
60, adds an invariant (`zz_taxes_non_negative`), a tool (`zz_statement`) and a reconciler, has a 5,000 ZZD dependent
income limit and a 10,000 ZZD gift exclusion for its residents, records each annuity withdrawal it is asked about
(`annuity_withdrawal`) and each basis not recovered (`unrecovered_basis`), reports the income on a person's last ZZ return as `adjusted_income`, and rebuilds its saved
returns (`load_return`). ZY recovers a pension's
basis over 240 payments, ends mortgage insurance at 75% and 70% loan-to-value, grandfathers a mortgage originated by
2010-06, refuses its province `W` (`check_region`), captures a `ZY Residents` column and declares one alias
(`person.zy_withheld`). `tests/test_stub_capabilities.py` works each with a hand-checked value; a stub also sets
`frame_replaces_neutral` and `legacy_return_keys` once, to exercise the legacy-output mechanisms.

`tests/test_tax_stub_systems.py` runs a ZZ resident and a ZY resident with a ZZ pension through the
coordinator, with a hand-computed worksheet: the ordering, the 15% ZZ tax and its credit against ZY's 30%,
`marginal_cost` for a draw from the ZZ pension, and each system settling in its own month and currency.
`tests/test_public_pension.py` runs the two pensions (coverage written with and without a withholding policy, the
benefits, a totalization agreement) and checks that U.S. Social Security is unchanged.

**The full packs.** `full_zz_system()` and `full_zy_system()` turn on the stubs' optional rules, each the shape of a
mechanism a real country needs, so a pack like Canada's needs no engine change for it:

| A country needs | The stub feature | Test |
|---|---|---|
| Individual returns with a household pass | ZY files individually; its `household_pass` moves the unused part of a spouse's 1,000 ZYD credit | `test_stub_country_mechanisms.TestTheHouseholdPass` |
| A regional tax on the national base | ZY region `N` adds a 10% surtax on the national tax | `TestTheRegionalSurtax` |
| Earned-income room with carry-forward | ZY's `zy_rrsp` (18% of last year's ZY wages, deducted) | `TestEarnedIncomeRoom` |
| Cumulative room restored next January, none accrued abroad | ZZ's `zz_tfsa`, drawn tax-free by the waterfall | `TestCumulativeRoom` |
| A deferred plan with a limit and an early-withdrawal penalty | ZZ's `zz_rsp` (10,000 ZZD a year, 10% before 60) | `TestEarlyWithdrawalPenalty` |
| A forced conversion at an age, with minimum withdrawals | `zz_rsp` becomes `zz_rif` at 71, its minimum the balance over `90 - age` | `TestConversionAndMinimum` |
| A benefit paid through the return on a July-to-June year | ZY's child benefit from last year's family income | `TestTheChildBenefit` |
| Average cost as a tax system's own record | ZY's average-cost pools; ZZ on the engine's lots | `TestAverageCostAndLots` |
| Payroll contributions with a yearly maximum, refunded across employers | ZZ's 5% contribution on each employer's first 40,000 ZZD | `TestPayrollMaximum` |
| Withholding on lump-sum withdrawals, credited on the return | ZY withholds 20% from `zy_rrsp` withdrawals | `TestWithdrawalWithholding` |
| A benefit clawed back through the tax | ZY recovers its pension at 15% of income above 40,000 ZYD | `TestThePensionRecovery` |
| Property rules at closing and probate | ZY's 2% transfer tax and 1.5% probate | `test_country_hooks`, `test_two_country_exit` |
| A mortgage insurance premium added to the principal | ZY's 4% premium below 20% down | `TestFinancedPremium` |
| A departure tax and an arrival step-up | ZY's deemed disposition at 30% and its step-up of its own cost; ZZ steps an arriving resident's lots up (`DeemedDisposition`, `BasisReset`) | `test_two_country_exit`, `test_cross_border_moves` |
| A source country's final tax withheld at payment | ZZ's 15% on a non-resident's plan withdrawals (`NonresidentWithholding`), and optionally on pensions and public pensions, from a payer in another currency | `test_two_country_exit`, `test_cross_border_relief`, `test_cross_border_withholding` |
| Taxing citizens abroad, a foreign tax credit with carryovers and re-sourcing | ZY's `taxes_citizens_abroad` and `foreign_tax_credit`; ZZ's `foreign_tax_credit` | `test_cross_border_relief` |
| Totalization and payment abroad, health waiting periods, foreign accounts, exchange gains | `PublicPension.payable_benefit` / `payable_abroad`; ZZ's waiting period; ZY's `foreign_account_default` and `fx_gain_rule` | `test_cross_border_moves` |

`tests/test_two_country_exit.py` runs a couple through both full packs from a spec under strict checks: working and
saving in ZZ, a move to ZY in July 2032, a drawdown of the ZZ plan from ZY (ZZ's 15% withheld, ZY's tax with its
credit), a death in ZY and the survivor's move back to ZZ, with a hand-worked worksheet of the move year, the
drawdown year and the death year, the typed events of both moves, the neutral columns, the returns by system and the
`explain()` paragraphs of both systems.
