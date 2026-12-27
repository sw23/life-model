# Migrating household specs

life-model 0.7.0 reads household specs in format 2 (`spec_version: 2`). This page is for anyone with spec files, or code
that builds specs, from 0.6.0 or earlier. A script updates the files; the rest of the page says what it changes and
what to update by hand.

## Why the format changed

In format 1 a person carried a block for each country, `us` and `canada`, holding whatever that country's rules needed.
Format 2 keeps on a person only what is true of the person, wherever they live, and puts everything else on what it
describes. A choice on a tax return is a tax election, with the years it is in effect. Contribution room is on the
account it limits. A fact about an employer is on the job, a business is one of the jobs, and mortgage insurance is on
the mortgage. Someone who moves from the U.S. to Canada is one person with a residence
timeline, an entry in each pension program they paid into, and elections that start and stop.

## Update your files

```bash
life-model migrate my-models/household.yaml            # list the changes; nothing is written
life-model migrate my-models/household.yaml --write    # update the file
life-model validate my-models/household.yaml
```

- `--write` keeps the original beside the file, as `household.yaml.bak`, and stops rather than replace a `.bak` that is
  already there. `--output FILE` writes a new file instead and leaves yours alone.
- Several files can be given at once. All of them are migrated and checked before any is written.
- Comments and layout are kept: a comment moves with the field it is on. The script checks that the edited text reads
  back as exactly the migrated data. When it cannot edit a layout (a person written on one line, YAML anchors), it
  writes the file out again without comments, and says so.
- The migration does not change results. Every shipped example and golden household gives identical output in both
  formats.
- A file that is already in format 2 is left as it is, so running the command twice is safe.

A format 1 file is refused with the error `outdated_spec` until it is migrated. So is a spec with no `spec_version` that
uses one of the moved fields.

## What moves where

**Country blocks and pensions**, all under `people[]` in format 1:

| Format 1 | Format 2 |
|---|---|
| `social_security`, `us.social_security` | `people[].public_pensions[]` with `program: social_security` |
| `canada.cpp` | `people[].public_pensions[]` with `program: ca_cpp` |
| `canada.oas` | `people[].prior_residence[]`: `country: CA` and the `years` |
| `us.feie: true` | `tax_elections[]` with `election: foreign_earned_income_exclusion` |
| `us.us_joint_election: true` | `tax_elections[]` with `election: nonresident_spouse_as_resident` |
| `canada.pension_split` | `tax_elections[]` with `election: pension_split` and `share` |
| `canada.tfsa_room`, `canada.rrsp_room` | `opening_room` of the person's `tfsa` or `rrsp` account |
| `us.section_3121l_affiliates` | `covered_by_agreement: [US]` on the jobs in those countries |
| `us.healthcare`, `us.roth_conversion` | The same field, directly on the person |
| `us.widowed_year`, `us.estimated_payments`, `us.self_employment` | As in the next table |

`jobs[].canada` and `housing[].canada` are unchanged.

**Everything else:**

| Format 1 | Format 2 |
|---|---|
| `people[].self_employment` | An item of `people[].jobs[]` with `kind: self_employed` |
| `people[].estimated_payments` | `estimated_payments[]` at the top level, with `person` |
| `people[].widowed_year` | `relationships.widowed[]`: `person` and `year` |
| `relationships.marriages[].filing_status: separate`, and the same on a `marry` event | `tax_elections[]` with `election: married_filing_separately` |
| `filing_status: joint` | Nothing: a married couple files jointly without an election |
| `housing[].pmi`, `housing[].pmi_monthly` | The same field on `housing[].mortgage` |
| `housing[].mortgage.start_year` | `housing[].mortgage.origination` (`YYYY-MM`), where it had an effect |
| `jobs[].stock_plan.espp_*` | `jobs[].espp`, without the prefix |
| `accounts[].company_match_pct: 50` | `accounts[].match_tiers: [{match_pct: 50, up_to_pay_pct: 100}]` |
| `accounts[].match_on_bonus` | `accounts[].bonus_is_plan_pay` |
| `insurance[]` fields of another kind of policy | Gone: they set nothing |

The same moves are made inside the events that hold a job, an account or a home (`change_job`, `add_account`, `buy_home`
and `move`).

### Public pensions

Each program a person has a claim on is one entry, with the fields it had before.

```yaml
# Format 1
people:
  - id: alex
    social_security: {claim_age: 67, pia_override_monthly: 2400}
    canada:
      cpp: {statement_at_65_monthly: 900}
      oas: {residence_years_before_run: 12}

# Format 2
people:
  - id: alex
    public_pensions:
      - {program: social_security, claim_age: 67, pia_override_monthly: 2400}
      - {program: ca_cpp, statement_at_65_monthly: 900}
    prior_residence:
      - {country: CA, years: 12}
```

Old Age Security has no entry of its own: it counts the years lived in Canada, which are a fact about the person whatever
program uses them. A person has at most one entry for a program. The claim events (`claim_social_security`, `claim_public_pension`) are
unchanged.

### Tax elections

An election belongs to the household's list and names who makes it.

```yaml
# Format 1
people:
  - id: alex
    us: {feie: true}
    canada: {pension_split: 40}

# Format 2
tax_elections:
  - {election: foreign_earned_income_exclusion, person: alex}
  - {election: pension_split, person: alex, share: 40}
```

Format 1 made an election for the whole run, and the migrated entry does the same. Format 2 also takes the first and last
tax years it is in effect:

```yaml
tax_elections:
  - {election: foreign_earned_income_exclusion, person: alex, from: 2031, until: 2036}
```

The validator refuses two elections of the same kind by one person for the same year (`duplicate_election`). It warns when
a U.S. election is made again sooner than the law allows after it ended (`election_after_revocation`).

An election that was switched off (`feie: false`) has no entry: leaving it out means the same.

Separate returns are an election too, made by either spouse for the couple:

```yaml
# Format 1
relationships:
  marriages:
    - {spouses: [alex, sam], filing_status: separate}

# Format 2
relationships:
  marriages:
    - {spouses: [alex, sam]}
tax_elections:
  - {election: married_filing_separately, person: alex}
```

With `from` and `until`, a couple can now file separately in some years and jointly in the others.

### Account room

```yaml
# Format 1
people:
  - id: alex
    accounts:
      - {kind: tfsa, country: CA, balance: 20000}
    canada: {tfsa_room: 7000, rrsp_room: 15000}

# Format 2
people:
  - id: alex
    accounts:
      - {kind: tfsa, country: CA, balance: 20000, opening_room: 7000}
      - {kind: rrsp, country: CA, opening_room: 15000}
```

When the person has no account of that kind, the script adds an empty one to hold the room.

### An employer's §3121(l) agreement

```yaml
# Format 1
people:
  - id: alex
    jobs:
      - {company: Example GmbH, salary_annual: 90000, country: DE}
    us: {section_3121l_affiliates: [DE]}

# Format 2
people:
  - id: alex
    jobs:
      - {company: Example GmbH, salary_annual: 90000, country: DE, covered_by_agreement: [US]}
```

The script marks the person's `jobs[]` in the listed countries. A job that starts through a `change_job` event is not
marked: add `covered_by_agreement` to its `new_job` if the agreement covers it.

### A business, its tax payments and a spouse who died

```yaml
# Format 1
people:
  - id: alex
    jobs: []
    self_employment: {business: Example Consulting, net_profit_annual: 90000}
    estimated_payments: {policy: safe_harbor}
    widowed_year: 2025

# Format 2
people:
  - id: alex
    jobs:
      - {kind: self_employed, business: Example Consulting, net_profit_annual: 90000}
estimated_payments:
  - {person: alex, policy: safe_harbor}
relationships:
  widowed:
    - {person: alex, year: 2025}
```

An item of `jobs` without a `kind` is employment, as before. A person has at most one business.

### Homes, mortgages and stock purchase plans

```yaml
# Format 1
people:
  - id: alex
    jobs:
      - company: Example Co
        salary_annual: 90000
        stock_plan: {refresher_value: 20000, espp_contribution_pct: 10, espp_lookback: true}
    housing:
      - kind: home
        purchase_price: 400000
        pmi_monthly: 120
        mortgage: {original_amount: 380000, rate_pct: 6, term_years: 30, start_year: 2024}

# Format 2
people:
  - id: alex
    jobs:
      - company: Example Co
        salary_annual: 90000
        stock_plan: {refresher_value: 20000}
        espp: {contribution_pct: 10, lookback: true}
    housing:
      - kind: home
        purchase_price: 400000
        mortgage: {original_amount: 380000, rate_pct: 6, term_years: 30, pmi_monthly: 120, origination: 2024-01}
```

`start_year` was read only when the mortgage gave no balance, no `payments_made` and no `origination`. There the script
writes January of that year as the `origination`, which is what it meant. Anywhere else it set nothing, and the script
drops it and says so. If the statement has the origination month, add it.

### Insurance

Each kind of policy now takes only its own fields: `oop_max_annual`, `coinsurance_pct` and `marketplace` are for `health`,
the benefit percentage and end age for `disability`, the benefit growth and lifetime maximum for `ltc`. Format 1 accepted
any of them on any policy and ignored the ones that did not apply. The script drops those, and lists each one: check
that it was not meant for another policy.

## What to update by hand

**`--set` paths.** A pension entry is named by its program:

```bash
# Format 1: --set 'people[alex].social_security.claim_age=70'
life-model compare h.yaml --set 'people[alex].public_pensions[social_security].claim_age=70'
```

**Change files** (`compare --change`) are partial specs, which the script does not read:

```yaml
# Format 1
people: {alex: {social_security: {claim_age: 70}}}
# Format 2
people: {alex: {public_pensions: {social_security: {claim_age: 70}}}}
```

To add an election in a change file, append it: `tax_elections+: [{election: ..., person: alex}]`.

An estimated payment is named by its person: `--set 'estimated_payments[alex].policy=current_year'`.

**Saved results.** `result.json` holds the spec it was run with, in the format of that release. Saved numbers still load. To
run the household again, migrate the spec first:

```python
import json
import life_model
from life_model.spec.migrate import migrate_data

saved = json.load(open("result.json"))
spec, changes = migrate_data(saved["spec"])
result = life_model.run(spec, seed=1)
```

**Conflicts.** The script stops, and changes nothing, when a file gives one value in two places (`social_security` and
`us.social_security`, `canada.tfsa_room` and the account's `opening_room`, or `company_match_pct` and `match_tiers`).
Delete one and run it again. It also stops when a person files separately in one marriage and jointly in another: replace
`filing_status` with an election that has `from` and `until` years.

## Python code

Code that builds specs as dicts can call `migrate_data(data)`, which returns the new data and the list of changes.
`migrate_text(text)` does the same for the text of a file. For the rest:

| 0.6.0 | 0.7.0 |
|---|---|
| `Person(social_security=SocialSecurity(...))` (spec) | `Person(public_pensions=[SocialSecurity(program="social_security", ...)])` |
| `spec.people[0].social_security` | `spec.people[0].public_pension("social_security")` (None without one) |
| `spec.people[0].us`, `.canada` | Gone: read `public_pensions`, `spec.tax_elections` and the person's own fields |
| `spec.people[0].jobs` | Jobs and at most one business. `person.wage_jobs` and `person.business` pick out each, with its index |
| `spec.people[0].self_employment`, `SelfEmployment(...)` | An item of `jobs`: `SelfEmployment(kind="self_employed", ...)` |
| `spec.people[0].estimated_payments`, `.widowed_year` | `spec.estimated_payments`, `spec.relationships.widowed` |
| `Marriage(filing_status="separate")` (spec) | `spec.tax_elections`, an election of `married_filing_separately` |
| `GeneralInsurance(kind="health")` (spec), `"disability"` or `"ltc"` | `HealthInsurance`, `DisabilityInsurance`, `LongTermCareInsurance` |
| `Home(pmi=, pmi_monthly=)` (engine) | `Mortgage(pmi=, pmi_monthly=)` |
| `profile.elections["feie"] = True` | `profile.elect("foreign_earned_income_exclusion", first_year=2031, last_year=2036)` |
| `profile.elections["us_joint_election"] = True` | `profile.elect("nonresident_spouse_as_resident")` |
| `profile.elections.get(name)` | `profile.election(name, year)` |
| `profile.elections["section_3121l_affiliates"] = ["DE"]` | `Job(..., covered_by_agreement=["US"])` |
| `life_model.countries.us.cross_border.us_setting(person, name)` | `us_election(person, name, year)` |
| `ForeignIncomeExclusion.elected(person, country)` | `ForeignIncomeExclusion.elected(person, country, year)` |

The engine's other names are unchanged: `person.social_security` on a built `Person` is still their Social Security agent,
and `person.filing_status` can still be read and set.

## Country packs

| 0.6.0 | 0.7.0 |
|---|---|
| `SpecFragment(person_block=, block_aliases=)` | Gone. Put each field on what it describes: `public_pensions=`, `elections=`, `account_kinds=` or `item_blocks=` |
| `profile.spec_block.<field>` | `profile.pension_inputs[program]` and `profile.election(name, year)` |
| `SpecFragment(elections=)`, models that no spec field held | Items of `tax_elections`: subclass `schema.ElectionBase`, and set `VALUE_FIELD` when the election chooses a value |
| `life_model.spec.validate.spelled_path` | `pension_path(person, path, program)` for a pension entry; a plain field path otherwise |

See [Adding a country](countries.md#adding-a-country) for the slots.
