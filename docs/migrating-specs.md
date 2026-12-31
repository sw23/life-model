# Migrating household specs

life-model 0.7.0 reads household specs in format 2 (`spec_version: 2`). This page is for anyone with spec files, or code
that builds specs, from 0.6.0 or earlier. A script updates the files; the rest of the page says what it changes and
what to update by hand.

## Why the format changed

In format 1 a person carried a block for each country, `us` and `canada`, holding whatever that country's rules needed.
Format 2 keeps on a person only what is true of the person, wherever they live, and puts everything else on what it
describes. A choice on a tax return is a tax election, with the years it is in effect. Contribution room is on the
account it limits. A fact about an employer is on the job, a business is one of the jobs, and mortgage insurance is on
the mortgage. An event does one thing, and a filed tax form is a document of the country that issues it. Where
someone lives is one dated list. Someone who moves from the U.S. to Canada is one person with a residence timeline, an
entry in each pension program they paid into, and elections that start and stop.

## Update your files

```bash
life-model migrate my-models/household.yaml            # list the changes; nothing is written
life-model migrate my-models/household.yaml --write    # update the file
life-model validate my-models/household.yaml
```

- `--write` keeps the original beside the file, as `household.yaml.bak`, and stops rather than replace a `.bak` that is
  already there. `--output FILE` writes a new file instead and leaves yours alone.
- Several files can be given at once. All of them are migrated and checked before any is written.
- Comments and layout are kept: a comment moves with the field it is on, and one on a block that is gone stays where
  the block was. The script checks that the edited text reads
  back as exactly the migrated data. When it cannot edit a layout (a person written on one line, YAML anchors), or cannot
  tell whose a comment is (one above the dash of a home that becomes a `buy_home` event, beside other homes), it writes the
  file out again without comments, and says so.
- The migration does not change what a file says, with two exceptions, both under "Buying a home" below: a home with
  `purchase: true`, and a purchase whose price was not all paid for.
- What a file leaves to a default can change: some defaults are others than in 0.6.0. The migration lists the ones your file
  leaves out, and writes none of them into it. See [Defaults that changed](#defaults-that-changed).
- The validator is stricter than that of 0.6.0, so it can refuse a file that ran there, such as one with two plans for one
  account. [The codes and what to do](upgrading.md#the-validator-refuses-and-warns-of-more) are in Upgrading.
- A file of actual records (`reconcile --actuals FILE`) is migrated by the same command.
- A file that is already in format 2 is left as it is, so running the command twice is safe. One that the web app or a
  development version of 0.7.0 wrote before the release can have a few fields under earlier names, and the command moves those
  too: see [Files from before the release](#files-from-before-the-release).

A format 1 file is refused with the error `schema.outdated_spec` until it is migrated. So is a spec with no `spec_version` that
uses one of the moved fields. A file of a later format than the installed life-model reads is refused with `schema.newer_spec`:
upgrade life-model.

A file that gives one key twice in one place, such as two `accounts:` lists for a person, is refused too, by the migration
and when it is loaded (`duplicate_key`). YAML keeps only the last of the two. That includes two merge keys (`<<`) in one mapping: write one with a
list, `<<: [*a, *b]`.

## What moves where

**Country blocks and pensions**, all under `people[]` in format 1:

| Format 1 | Format 2 |
|---|---|
| `social_security`, `us.social_security` | `people[].public_pensions[]` with `program: social_security` |
| `canada.cpp` | `people[].public_pensions[]` with `program: ca_cpp` |
| `canada.oas` | `people[].prior_residence[]`: `country: CA` and the `years` |
| `us.feie: true` | `tax_elections[]` with `election: foreign_earned_income_exclusion` |
| `us.us_joint_election: true` | `tax_elections[]` with `election: nonresident_spouse_as_resident` |
| `canada.pension_split` | `tax_elections[]` with `election: pension_split` and `share_pct` |
| `canada.tfsa_room`, `canada.rrsp_room` | `opening_room` of the person's `tfsa` or `rrsp` account |
| `us.section_3121l_affiliates` | `covered_by_agreement: [US]` on the jobs in those countries |
| `us.healthcare`, `us.roth_conversion` | The same field, directly on the person |
| `us.widowed_year`, `us.estimated_payments`, `us.self_employment` | As in the next table |

`jobs[].canada` is unchanged.

**Everything else:**

| Format 1 | Format 2 |
|---|---|
| `people[].self_employment` | An item of `people[].jobs[]` with `kind: self_employed` |
| `people[].estimated_payments` | `estimated_payments[]` at the top level, with `person` |
| Its `prior_year_tax` and `prior_year_agi` | `tax` and `agi` of last year's return, an item of the person's `tax_history.us.returns[]` with its `year` |
| `people[].state`, `country`, `province` | The first item of `people[].residency[]` |
| `people[].residency[]` as `[YYYY-MM, state]` | `people[].residency[]` as `{from: YYYY-MM, state: XX}` |
| `people[].widowed_year` | `relationships.widowed[]`: `person` and `year` |
| `relationships.marriages[].filing_status: separate`, and the same on a `marry` event | `tax_elections[]` with `election: married_filing_separately` |
| `filing_status: joint` | Nothing: a married couple files jointly without an election |
| `housing[].pmi`, `housing[].pmi_monthly` | The same field on `housing[].mortgage` |
| `home.pmi`, `home.pmi_monthly` of a `buy_home` event with `cash_funding` | The same field of `cash_funding`, which makes the mortgage |
| `housing[].mortgage.start_year` | `housing[].mortgage.origination` (`YYYY-MM`), where it had an effect |
| `housing[]` with `purchase: true` | A `buy_home` event in the first month |
| `home.down_payment`, `home.closing_cost_pct` of a `buy_home` event | The same field of the event |
| `home.canada.municipality` of a `buy_home` event, `housing[].canada.municipality` | `municipality` of the home |
| `home.canada.first_time_buyer` of a `buy_home` event | `first_time_buyer` of the event |
| `housing[].canada.first_time_buyer` of a home already owned | Gone: it set nothing |
| `cash_funding.down_payment_fraction: 0.5` of a `buy_home` event | `cash_funding.cash_pct: 50` |
| `cash_fraction: 0.5` of a `prepay_mortgage` event | `cash_pct: 50` |
| `down_payment`, `closing_cost_pct` and `purchase: false` of a home already owned | Gone: they set nothing |
| `jobs[].stock_plan.espp_*` | `jobs[].espp`, without the prefix |
| `jobs[].stock_plan.refresher_start_year` (a number of years, not a year) | `jobs[].stock_plan.refresher_delay_years` |
| `accounts[].company_match_pct: 50` | `accounts[].match_tiers: [{match_pct: 50, up_to_pay_pct: 100}]` |
| `accounts[].match_on_bonus` | `accounts[].bonus_is_plan_pay` |
| `insurance[]` fields of another kind of policy | Gone: they set nothing |
| `insurance[].coverage_amount` of an `ltc` policy | `insurance[].benefit_annual` |
| `insurance[].coverage_amount` of any other policy, `deductible` and `max_claims_per_year` where they do nothing | Gone: they set nothing |
| `insurance[].benefits_taxable` (disability) | `insurance[].premiums_pretax` |
| `giving[].tax_deductible` | `giving[].qualified_charity` |
| `people[].unpaid_bills_debt` | An item of `people[].debts[]` with `kind: unpaid_bills_debt` and its `balance` |
| `people[].jobs[].sep_ira_contrib_pct`, `sep_account` | `people[].contribution_plans[]`: `account` and `profit_pct`. The `account` is the business's solo 401(k) when it has one, whatever `sep_account` named |
| `housing[].mortgage.renewal_state` | `housing[].mortgage.original_schedule` |
| `renewal_state.acquisition_cap`, `renewal_state.grandfathered_cap` | `acquisition_debt` and `grandfathered_debt` of the mortgage |
| `meta.accepted_warnings: [warning]` | `[event_after_end]`: the warning of an event after the run has this code now |
| `end_rental`, `sell_home`, `buy_home`, `new_rental` on a `move` event | An `end_rental`, `sell_home`, `buy_home` or `start_rental` event of their own |
| `actuals.<year>.form_1040`, `schedules`, `state_return`, `returns`, `w2`, `form_1099` | `actuals.<year>.documents[]`, each with its `form` |

The same moves are made inside the events that hold a job, an account or a home (`change_job`, `add_account` and
`buy_home`).

(defaults-that-changed)=
### Defaults that changed

These fields have another default than in 0.6.0. A file that states a value keeps it. For one that leaves the field out, the
results change, and the old value brings the old results back:

| Field | In 0.6.0 | Now | To keep the old results |
|---|---|---|---|
| `spousal_benefit` of a `social_security` entry | `false` | `true` | `spousal_benefit: false` |
| `fra_from_birth_year` of a `social_security` entry | `false` | `true` | `fra_from_birth_year: false` |
| `maintenance_growth_pct`, `improvement_growth_pct` and `hoa_growth_pct` of a home's `expenses` | `0` | `economy` (inflation) | `0` for each |
| `growth_pct` of a `daf` account | `7` | `economy` (the equity return) | `growth_pct: 7` |

Social Security figures change for a couple in which one's own benefit is less than half the other's, and for people born
before 1960, whose full retirement age is below 67 (for a widow(er)'s benefit, before 1962). Both rules are the law.
[Upgrading](upgrading.md#changed-social-security) has an example. The costs of a home rise with inflation, 3% a year in the
default economy, where they stayed the same. A donor-advised fund changes only where the equity return is not 7%, as in a
Monte Carlo run. The warning `ss_fra_by_birth_year` is gone, and the migration takes
its code out of `meta.accepted_warnings`.

The command lists these defaults only for a format 1 file. A file that is already in format 2, written by a development
version of 0.7.0 or stored by the web app before the release, gets the new defaults without a list: its results change in the
same way.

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

Old Age Security counts the years lived in Canada, which are a fact about the person whatever program uses them, so they are
not in its entry: `{program: ca_oas, claim_age: 65}` says only when it is claimed. A person has at most one entry for a program. The claim events (`claim_social_security`, `claim_public_pension`) are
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
  - {election: pension_split, person: alex, share_pct: 40}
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
    estimated_payments: {policy: safe_harbor, prior_year_tax: 8000, prior_year_agi: 60000}
    widowed_year: 2025

# Format 2
people:
  - id: alex
    jobs:
      - {kind: self_employed, business: Example Consulting, net_profit_annual: 90000}
    tax_history: {us: {returns: [{year: 2025, tax: 8000, agi: 60000}]}}
estimated_payments:
  - {person: alex, policy: safe_harbor}
relationships:
  widowed:
    - {person: alex, year: 2025}
```

An item of `jobs` without a `kind` is employment, as before. A person has at most one business.

Last year's tax and AGI are facts of a return, not of the payments. The script dates them with the year before `meta.start_year`,
and stops when the file gives no start year. A couple's joint return is a return of each spouse: an entry has the whole return's
figures, and one is enough, on either of the two. If both policies had figures, both entries stay when they are the same. When they
differ, the script keeps the first spouse's, which is what the run went by, and lists the other as dropped. Spouses who file
separately in the first year, and two people who marry after the start, each keep their own.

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

(buying-a-home)=

### Buying a home

```yaml
# Format 1
meta: {start_year: 2026}
people:
  - id: alex
    housing:
      - {kind: home, id: house, purchase_price: 300000, purchase: true, down_payment: 60000, closing_cost_pct: 3,
         expenses: {property_tax_pct: 1}}
events:
  - action: buy_home
    person: alex
    at: {year: 2030}
    home: {kind: home, id: cabin, purchase_price: 100000, down_payment: 100000, expenses: {property_tax_pct: 1}}

# Format 2
meta: {start_year: 2026}
people:
  - id: alex
events:
  - action: buy_home
    person: alex
    at: {year: 2026}
    home: {kind: home, id: house, purchase_price: 300000, expenses: {property_tax_pct: 1}}
    down_payment: 60000
    closing_cost_pct: 3
  - action: buy_home
    person: alex
    at: {year: 2030}
    home: {kind: home, id: cabin, purchase_price: 100000, expenses: {property_tax_pct: 1}}
    down_payment: 100000
```

A home in `housing` is one the person already owns, so what it once cost to buy is not asked. `purchase_price` and
`purchase_year` stay on the home: mortgage insurance and the tax on a sale depend on them. `purchase_year` can now have the
month too, `2024-11`, and a year alone still counts from January. Give the month of a home bought in the last few years: with
`2024` for one bought in November 2024 and sold in May 2026, the U.S. exclusion takes 18 months for more than two years.
The home of a `buy_home` event is bought in the event's month: leave `purchase_year` out of it. One that says another date
was ignored in 0.6.0 and is refused now (`event_home_purchase_year`), and so is a home in `housing` bought after the start of the
run (`purchase_after_start`).

**How much of the cash goes in** is a percent, like every rate of a spec. It is a percent of the cash that is left, not of the
price:

```yaml
# Format 1
events:
  - {action: buy_home, ..., cash_funding: {cash_floor: 20000, down_payment_fraction: 0.35, ...}}
  - {action: prepay_mortgage, ..., cash_floor: 5000, cash_fraction: 0.5}

# Format 2
events:
  - {action: buy_home, ..., cash_funding: {cash_floor: 20000, cash_pct: 35, ...}}
  - {action: prepay_mortgage, ..., cash_floor: 5000, cash_pct: 50}
```

**A municipality** (`municipality: Toronto`) is a field of the home, and whether its buyer is a first-time buyer one of the
event, in every country: the rules of the home's country say what they decide (in Canada the land transfer taxes and their
refunds). In a country whose rules read neither, the validator warns that they are not used (`unused_field`).

```yaml
# Format 1
events:
  - {action: buy_home, ..., home: {kind: home, id: condo, ..., canada: {municipality: Toronto, first_time_buyer: true}}}

# Format 2
events:
  - {action: buy_home, ..., first_time_buyer: true, home: {kind: home, id: condo, ..., municipality: Toronto}}
```

**Results can change for a home with `purchase: true`.** Format 1 paid for it while the household was still being set
up, before the spouse's accounts were there, so it could draw on the buyer's retirement account, with its tax and
penalty, while the spouse had cash. The event pays from the accounts of both.

**The whole price is paid.** Format 1 took a `down_payment` that was not given as 0, and what the mortgage and the down
payment did not cover of the price cost nothing: a $400,000 home with neither was free. In format 2 a `buy_home` event
without a `down_payment` pays the price less the mortgage. The script leaves out a `down_payment` of 0. It keeps any other,
and the validator then refuses the file when the two do not add up to the price (`purchase_price_not_covered`) and says what
would: correct the down payment or the mortgage.

**A loan that pays its own fee** (an FHA upfront premium, a VA funding fee, a USDA guarantee fee) is larger than the rest of
the price by the fee: a $400,000 home bought with $14,000 down and a loan of $392,755 has a fee of $6,755. The file runs as
it did, with a warning (`financed_fee`) that says how the amounts were read. Keep the `down_payment` in the file, since
without one the household would pay only what the whole loan leaves of the price.

The script stops when a HELOC or a bridge line in `debts` is on a home with `purchase: true`: the line cannot come
before the home. Write the home as already owned, without `purchase`, and lower the bank balance by what was paid.

### What a business puts in its owner's plan

```yaml
# Format 1
people:
  - id: alex
    jobs:
      - {kind: self_employed, business: Example Consulting, net_profit_annual: 90000, sep_ira_contrib_pct: 20}
    accounts:
      - {kind: traditional_ira, id: alex_ira, balance: 5000}

# Format 2
people:
  - id: alex
    jobs:
      - {kind: self_employed, business: Example Consulting, net_profit_annual: 90000}
    accounts:
      - {kind: traditional_ira, id: alex_ira, balance: 5000}
    contribution_plans:
      - {account: alex_ira, profit_pct: 20}
```

Format 1 chose the account when none was named: the business's solo 401(k), else the person's first traditional IRA, else
a new one. The script names the account it chose, giving it an id (or adding the empty IRA) when needed. With several
accounts to choose from and one without an id, it stops and asks for the ids.

### A renewed mortgage

```yaml
# Format 1
people:
  - id: alex
    housing:
      - kind: home
        mortgage:
          balance: 200000
          remaining_months: 200
          rate_pct: 4
          renewal_state: {original_amount: 300000, rate_pct: 3, payment_monthly: 1264.81, term_months: 360,
                          payments_made: 120, origination: 2013-01, grandfathered_cap: 180000}

# Format 2
people:
  - id: alex
    housing:
      - kind: home
        mortgage:
          balance: 200000
          remaining_months: 200
          rate_pct: 4
          original_schedule: {original_amount: 300000, rate_pct: 3, payment_monthly: 1264.81, term_months: 360,
                              payments_made: 120, origination: 2013-01}
          grandfathered_debt: 180000
```

Without `grandfathered_debt`, format 2 figures it from the month the loan was taken out. Format 1 took it as 0, so the
script writes `grandfathered_debt: 0` for a loan from 2017 or earlier that gave none: check it, since such a loan
usually has some.

### Where a person lives

```yaml
# Format 1
people:
  - id: alex
    state: CA
    residency: [["2027-07", NY], {from: 2031-04, country: CA, province: "ON"}]

# Format 2
people:
  - id: alex
    residency:
      - {state: CA}
      - {from: 2027-07, state: NY}
      - {from: 2031-04, country: CA, province: "ON"}
```

`residency` is the whole timeline, in order. The first item may leave out `from`: the person already lives there when the
run starts. A person without `residency`, or before its first `from`, lives in `meta.default_state` or
`meta.default_country`. An item may start before the run, and the last one to do so is where the person lives when it
starts. Format 1 ignored an item dated before the run, so the script leaves it out.

### Moving, and what happens to the homes

```yaml
# Format 1
events:
  - {id: go, action: move, person: alex, at: {year: 2027}, state: TX, sell_home: house}
  - {id: rent, action: move, person: alex, at: {year: 2028}, end_rental: flat}

# Format 2
events:
  - {id: go, action: move, person: alex, at: {year: 2027}, state: TX}
  - {id: go_sell_home, at: {relative: {after: go, years: 0}}, person: alex, action: sell_home, home: house}
  - {id: rent, action: end_rental, person: alex, at: {year: 2028}, rental: flat}
```

A `move` changes where a person lives, and needs a destination. Each new event is dated `0` years after the one before
it, which puts it in the same month and keeps the order: end the rental, sell, buy, then start the new rental. You can
give them dates of their own. A `move` that went nowhere becomes the event for what it did.

### Actual records

```yaml
# Format 1
actuals:
  2025:
    form_1040: {"1a": 85400, "2b": 412}
    schedules: {"1": {"21": 1850}}
    w2:
      - {person: alex, employer: Example Analytics, boxes: {"1": 85400}}
    form_1099:
      - {form: 1099-INT, person: alex, boxes: {"1": 412}}
    balances: {alex_savings: 10412}

# Format 2
actuals:
  2025:
    balances: {alex_savings: 10412}
    documents:
      - {form: "1040", lines: {"1a": 85400, "2b": 412}, schedules: {"1": {"21": 1850}}}
      - {form: W-2, person: alex, employer: Example Analytics, boxes: {"1": 85400}}
      - {form: 1099-INT, person: alex, boxes: {"1": 412}}
```

A household that files several returns gives one `form: "1040"` document for each, with its `filer`.

### Insurance and giving

A disability policy says whether its premiums are paid from pre-tax pay (`premiums_pretax`), and a gift whether the
recipient is a qualified charity (`qualified_charity`). Whether the benefits are taxed and the gift is deducted follows
from that. The values are the same as before.

Each kind of policy now takes only its own fields: `oop_max_annual`, `coinsurance_pct` and `marketplace` are for `health`,
the benefit percentage and end age for `disability`, the benefit growth and lifetime maximum for `ltc`. Format 1 accepted
any of them on any policy and ignored the ones that did not apply. The script drops those, and lists each one: check
that it was not meant for another policy.

The coverage limits are among them. A run claims only for long-term care, for medical costs and for lost pay, so a car, home
or umbrella policy is its premium:

```yaml
# Format 1
insurance:
  - {kind: ltc, premium_annual: 3000, coverage_amount: 60000}
  - {kind: health, premium_annual: 6000, coverage_amount: 1000000, deductible: 1500, oop_max_annual: 6000}
  - {kind: renters, premium_annual: 180, coverage_amount: 30000, deductible: 500}

# Format 2
insurance:
  - {kind: ltc, premium_annual: 3000, benefit_annual: 60000}
  - {kind: health, premium_annual: 6000, deductible: 1500, oop_max_annual: 6000}
  - {kind: renters, premium_annual: 180}
```

`deductible` stays on `health` and `ltc`, and `max_claims_per_year` on `ltc`.

### Files from before the release

Format 2 changed a little before 0.7.0 was released. A file with `spec_version: 2` from the web app or from a development version
can have these fields under their earlier names. `life-model migrate` moves them, and the web app does it when it opens such a
household, from a file or as it was saved in the browser.

| Earlier | Now |
|---|---|
| `canada.home_purchases[]` with `home` and `month` | The month in that home's `purchase_year` |
| `canada.earlier_returns[]` with `person` | `returns[]` in that person's `tax_history.canada` |
| `canada.designated_years[]` with `person` and `years` | `designated_years`, a list of years, in that person's `tax_history.canada` |
| `canada.last_lived_in_own_home[]` with `person` and `year` | `last_lived_in_own_home`, a year, of that person |
| `accounts[].canada.last_lived_in_own_home` | The same field of the account's owner |
| `people[].tax_history.canada.last_lived_in_own_home` | The same field of the person |
| `canada.child_benefit_recipients[]` with `person` | `tax_elections[]` with `election: child_benefit_recipient` and the `person` |
| `people[].tax_history.ira_deducted_after_70_half` | The same field in `people[].tax_history.us` |
| `estimated_payments[].prior_year_tax`, `prior_year_agi` | `tax` and `agi` of an item of the person's `tax_history.us.returns[]`, as for [format 1](#a-business-its-tax-payments-and-a-spouse-who-died) |
| `home.canada.municipality` or `canada.municipality` of a `buy_home` event | `municipality` of its `home` |
| `home.canada.first_time_buyer` or `canada.first_time_buyer` of a `buy_home` event | `first_time_buyer` of the event |
| `housing[].canada.municipality` | `housing[].municipality` |
| `cash_funding.down_payment_fraction`, `cash_fraction` (0 to 1) | `cash_pct` (0 to 100) |
| `share` of a `pension_split` election | `share_pct` |
| `municipal_tax_not_in_closing_cash` in `meta.accepted_warnings` | Gone: no warning has this code |
| `jobs[].stock_plan.refresher_start_year` | `refresher_delay_years` |
| `insurance[].coverage_amount` of an `ltc` policy | `benefit_annual` |
| `insurance[].coverage_amount` of any other policy, `deductible` except on `health` and `ltc`, `max_claims_per_year` except on `ltc` | Gone: they set nothing |

```yaml
# Earlier
people:
  - id: alex
    accounts:
      - {kind: tfsa, country: CA, balance: 20000, canada: {last_lived_in_own_home: 2023}}
    housing:
      - {kind: home, id: house, purchase_price: 400000, purchase_year: 2025, expenses: {property_tax_pct: 1}}
canada:
  home_purchases: [{home: house, month: 2025-11}]
  earlier_returns: [{person: alex, year: 2025, net_income: 47000}]
  child_benefit_recipients: [{person: alex}]

# Now
people:
  - id: alex
    accounts:
      - {kind: tfsa, country: CA, balance: 20000}
    housing:
      - {kind: home, id: house, purchase_price: 400000, purchase_year: 2025-11, expenses: {property_tax_pct: 1}}
    tax_history:
      canada: {returns: [{year: 2025, net_income: 47000}]}
    last_lived_in_own_home: 2023
tax_elections:
  - {election: child_benefit_recipient, person: alex}
```

The household has no `canada` block any more. What a person's returns from before the run leave for it is in their `tax_history`,
under `us` or `canada`. Everybody who owned a home that was sold before the run gives its year in `last_lived_in_own_home`, a field of
the person in every country, with or without a registered account. The script stops at an entry of the old block for a `person` who is not in the household: correct the id, or
remove the entry.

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

A residence is named by its position: `--set 'people[alex].residency[0].state=TX'`, where format 1 had
`people[alex].state=TX`. In a change file, give the person's whole `residency`.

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
`us.social_security`, or either and an entry of `public_pensions` for the same program, `canada.tfsa_room` and the
account's `opening_room`, or `company_match_pct` and `match_tiers`). Delete one and run it again. It also stops when a
person files separately in one marriage and jointly in another: replace `filing_status` with an election that has `from`
and `until` years.

**Saved scripts and paths.** Paths into a format 1 file change with it: `events[<id>].sell_home` is now the `home` of the
event `<id>_sell_home`, and `actuals.2025.w2[0]` one of `actuals.2025.documents`.

## Python code

[Migrating Python code](migrating-python.md) covers the import paths, classes, arguments and country-pack interfaces that
changed, for code that builds specs or uses the engine.
