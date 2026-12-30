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
- Comments and layout are kept: a comment moves with the field it is on. The script checks that the edited text reads
  back as exactly the migrated data. When it cannot edit a layout (a person written on one line, YAML anchors), it
  writes the file out again without comments, and says so.
- The migration does not change results, with one exception: a home with `purchase: true`
  (see "Buying a home" below). Every shipped example and golden household gives identical output in both formats.
- A file of actual records (`reconcile --actuals FILE`) is migrated by the same command.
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
| `people[].state`, `country`, `province` | The first item of `people[].residency[]` |
| `people[].residency[]` as `[YYYY-MM, state]` | `people[].residency[]` as `{from: YYYY-MM, state: XX}` |
| `people[].widowed_year` | `relationships.widowed[]`: `person` and `year` |
| `relationships.marriages[].filing_status: separate`, and the same on a `marry` event | `tax_elections[]` with `election: married_filing_separately` |
| `filing_status: joint` | Nothing: a married couple files jointly without an election |
| `housing[].pmi`, `housing[].pmi_monthly` | The same field on `housing[].mortgage` |
| `housing[].mortgage.start_year` | `housing[].mortgage.origination` (`YYYY-MM`), where it had an effect |
| `housing[]` with `purchase: true` | A `buy_home` event in the first month |
| `home.down_payment`, `home.closing_cost_pct` of a `buy_home` event | The same field of the event |
| `home.canada.first_time_buyer` of a `buy_home` event | `canada.first_time_buyer` of the event |
| `down_payment`, `closing_cost_pct` and `purchase: false` of a home already owned | Gone: they set nothing |
| `jobs[].stock_plan.espp_*` | `jobs[].espp`, without the prefix |
| `accounts[].company_match_pct: 50` | `accounts[].match_tiers: [{match_pct: 50, up_to_pay_pct: 100}]` |
| `accounts[].match_on_bonus` | `accounts[].bonus_is_plan_pay` |
| `insurance[]` fields of another kind of policy | Gone: they set nothing |
| `insurance[].benefits_taxable` (disability) | `insurance[].premiums_pretax` |
| `giving[].tax_deductible` | `giving[].qualified_charity` |
| `people[].unpaid_bills_debt` | An item of `people[].debts[]` with `kind: unpaid_bills_debt` and its `balance` |
| `people[].jobs[].sep_ira_contrib_pct`, `sep_account` | `people[].contribution_plans[]`: `account` and `profit_pct` |
| `housing[].mortgage.renewal_state` | `housing[].mortgage.original_schedule` |
| `renewal_state.acquisition_cap`, `renewal_state.grandfathered_cap` | `acquisition_debt` and `grandfathered_debt` of the mortgage |
| `end_rental`, `sell_home`, `buy_home`, `new_rental` on a `move` event | An `end_rental`, `sell_home`, `buy_home` or `start_rental` event of their own |
| `actuals.<year>.form_1040`, `schedules`, `state_return`, `returns`, `w2`, `form_1099` | `actuals.<year>.documents[]`, each with its `form` |

The same moves are made inside the events that hold a job, an account or a home (`change_job`, `add_account` and
`buy_home`).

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
`purchase_year` stay on the home: mortgage insurance and the tax on a sale depend on them.

**Results can change for a home with `purchase: true`.** Format 1 paid for it while the household was still being set
up, before the spouse's accounts were there, so it could draw on the buyer's retirement account, with its tax and
penalty, while the spouse had cash. The event pays from the accounts of both.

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
`us.social_security`, `canada.tfsa_room` and the account's `opening_room`, or `company_match_pct` and `match_tiers`).
Delete one and run it again. It also stops when a person files separately in one marriage and jointly in another: replace
`filing_status` with an election that has `from` and `until` years.

**Saved scripts and paths.** Paths into a format 1 file change with it: `events[<id>].sell_home` is now the `home` of the
event `<id>_sell_home`, and `actuals.2025.w2[0]` one of `actuals.2025.documents`.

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
| `Home(down_payment=60000, purchase=True, closing_cost_percent=3, cash_only=True)` (engine) | `Home(purchase=HomePurchase(down_payment=60000, closing_cost_pct=3, cash_only=True))`; without `purchase`, the home is already owned |
| `Home(person, "House", 300000, 3.0, 60000, mortgage, expenses)` | `Home(person, "House", 300000, value_growth_pct=3.0, mortgage=mortgage, expenses=expenses)`: only the first three can go without a name |
| `home.down_payment`, `home.closing_cost_percent` | `home.purchase.down_payment`, `home.purchase.closing_cost_pct` (`home.purchase` is None for a home not bought in the run) |
| `spec.people[0].housing[0].down_payment`, `.closing_cost_pct`, `.purchase` | `BuyHomeEvent(down_payment=, closing_cost_pct=)` |
| `Mortgage(renewal_state=MortgageRenewalState(...))` | `Mortgage(original_schedule=OriginalSchedule(...), acquisition_debt=, grandfathered_debt=)` |
| `Donation(tax_deductible=)` | `Donation(qualified_charity=)` |
| `Insurance(person, insurance_type=InsuranceType.AUTO, ...)` (engine) | `Insurance(person, coverage=InsuranceType.AUTO, ...)`; the old name works for one release, with a warning |
| `Insurance(person, InsuranceType.HEALTH, ..., oop_max_annual=)` (engine) | `Insurance(person, HealthCoverage(oop_max_annual=), ...)`: the terms of a health, disability or long-term care policy are on its coverage (`life_model.insurance.coverage`) |
| `Insurance(benefits_taxable=)` | `DisabilityCoverage(premiums_pretax=)` |
| `policy.marketplace`, `policy.elimination_months` and the other terms | `policy.coverage.marketplace`, `policy.coverage.elimination_months` |
| `policy.start_disability_claim()`, `.disability_claim`, `.stat_disability_benefits` | `policy.coverage.open_claim()`, `.claim`, `.benefits_paid` |
| `MedicalCosts.health_policy()` | `MedicalCosts.health_coverage()` |
| `Job(kind="self_employed", expenses_annual=, sep_account=, plan_contribution_percent=, sstb=)` | `Job(pay=BusinessProfit(expenses_annual=, sep_account=, plan_contribution_percent=, sstb=))` (`life_model.work.pay`) |
| `job.kind == "self_employed"`, `job.kind == "w2"` | `job.self_employed`, `not job.self_employed` |
| `heir.income.absorb(person.income)` | Nothing: whoever died is in the heir's `final_returns`, and their own return is filed |
| `job.sep_account`, `job.net_profit()` and a business's other terms | `job.pay.sep_account`, `job.pay.net_profit` |
| `qbi_deduction(sstb=, w2_wages=, ubia=)` | `qbi_deduction(sstb_qbi=)`: the part of the income from service businesses. No business in the model pays wages or holds property |
| `isinstance(bridge, HomeEquityLine)`, `bridge.make_payment()`, `bridge.charge()` | A `DatedBridgeLine` is a `Debt` (`life_model.debt.base`), not a home equity line: use `draw(amount, when=)` and `repay(when)` |
| `line.sale_payoff_amount(when)`, `line.pay_off_from_sale(cause, when=)` | `line.payoff_amount(when)`, `line.lien.pay_off(cause, when=)` |
| `line.secured_by` | `line.home` |
| `student_loan.repayment_plan = ...` | Read-only: give the plan when the loan is made |
| `isinstance(x, (Loan, RevolvingDebt))` | `isinstance(x, Debt)`, any debt |
| `ira.take_remaining_rmd()`, `ira.rmd_remaining()`, and the same on a 401(k) | `account.minimum.pay_rest()`, `account.minimum.remaining()` (`life_model.account.required`). `account.rmd_for_year` still works |
| `traditional_ira.contribution_basis` | `traditional_ira.nondeductible_basis`: a deducted contribution was never basis |
| `roth_ira.conversions` (a list) | `roth_ira.conversions.lots` (`life_model.countries.us.agents.roth_ira.Conversions`) |
| `TaxAdvantagedAccount(basis=1000)` in your own subclass | `basis=ContributionsFirst(1000)` (`life_model.account.basis`) |
| `plan_401k.roth_basis = ...`, `.after_tax_basis = ...`, `plan_529.total_earnings = ...` | Read-only: set `plan_401k.roth.basis.amount`, `plan_401k.after_tax.basis.amount` or `plan_529.total_contributions` |
| `plan_401k.employer_match(deferred, pay)`, `.company_match(deferred)` | `plan_401k.match.on(deferred, pay)` (`life_model.work.employer_match`) |
| `plan_401k.is_match_vested`, `.vest_match()` | `plan_401k.match.is_vested(plan_401k.years_of_service)`, `plan_401k.match.vest(plan_401k.years_of_service)` |
| `account.is_rmd_eligible` | `account.rules.required_withdrawals is not None` |
| `account.tax_treatment`, `TaxTreatment`, `BY_TAX_TREATMENT` | `account.treatment()`, the U.S. treatment of the account's kind |
| `life_model.registry.JobRegistry` and the other registry classes | `life_model.registry.PersonRegistry` |
| `StockPlan(job, espp=ESPP(contribution_pct=10))` | `ESPP(job, contribution_pct=10)`, read back as `job.espp` |
| `Person(widowed_year=2025)` | `person.spouse_death_year = 2025` |
| `Person(estimated_payments=EstimatedPayments(...))` | `person.estimated_payments = EstimatedPayments(...)` |
| `child.aotc_years_claimed` | `life_model.countries.us.profile.student_record(child).aotc_years_claimed` |
| `donation.make_qcd(ira, room)`, `donation.qcd_this_year` | `donation.give_from(account, room, cause=)`, `us_profile(person).charitable_distributions_ytd` |
| `income.amt_adjustments["iso"]`, `income.add_amt_adjustment(amount)` | `income.memos["iso_spread"]`, `income.add_memo("iso_spread", amount)` |
| `income.dependent_care_benefits` | `income.memos["dependent_care_benefits"]` |
| `spec.people[0].unpaid_bills_debt` | The `UnpaidBills` item of `spec.people[0].debts` |
| `ActualRecords(form_1040=, returns=, w2=, form_1099=)`, `records.all_returns()` | `ActualRecords(documents=[...])` |
| `life_model.spec.actuals`: `W2`, `InformationReturn`, `ReturnActuals` | `life_model.countries.us.reconcile.actuals.models()`: `W2`, `InformationReturn`, `Form1040` |
| `life_model.spec.actuals`: `FORM_1040_LINES`, `SCHEDULE_LINES`, `W2_BOXES`, `FORM_1099_BOXES`, `line_table_year` | `life_model.countries.us.reconcile.actuals` |
| `profile.elections["feie"] = True` | `profile.elect("foreign_earned_income_exclusion", first_year=2031, last_year=2036)` |
| `profile.elections["us_joint_election"] = True` | `profile.elect("nonresident_spouse_as_resident")` |
| `profile.elections.get(name)` | `profile.election(name, year)` |
| `profile.elections["section_3121l_affiliates"] = ["DE"]` | `Job(..., covered_by_agreement=["US"])` |
| `life_model.countries.us.cross_border.us_setting(person, name)` | `us_election(person, name, year)` |
| `ForeignIncomeExclusion.elected(person, country)` | `ForeignIncomeExclusion.elected(person, country, year)` |

The `Type` column of the agent frame is the class name, so it now reads `ESPP` for a stock purchase plan, which was part
of a `StockPlan`. A job with both grants and a purchase plan has a row for each.

A required minimum distribution's event is in the reporting currency (a U.S. account's used to be in dollars whatever the
model reported in), and an account that changes hands during the year has one event for each person who was paid.

The engine's other names are unchanged: `person.social_security` on a built `Person` is still their Social Security agent,
and `person.filing_status` can still be read and set.

## Country packs

| 0.6.0 | 0.7.0 |
|---|---|
| `SpecFragment(person_block=, block_aliases=)` | Gone. Put each field on what it describes: `public_pensions=`, `elections=`, `account_kinds=` or `item_blocks=` |
| `profile.spec_block.<field>` | `profile.pension_inputs[program]` and `profile.election(name, year)` |
| `SpecFragment(elections=)`, models that no spec field held | Items of `tax_elections`: subclass `schema.ElectionBase`, and set `VALUE_FIELD` when the election chooses a value |
| `SpecFragment(legacy_fields=("actuals", ...))` | `SpecFragment(documents=)`: the country's tax document models, each with a `form` literal |
| A `person_builders` function for `person` that returned arguments of `Person` | Called once the person exists: set what it owns on `context.person` |
| `spec.residence.pair_country`, `residence_country(person.country, ...)` on a spec person | `spec.residence.residences(person, meta)`: each residence of the run, with its month, country and region |
| `legacy_owner("people[].state")` | `region_owner("state")` |
| `life_model.spec.validate.spelled_path` | `pension_path(person, path, program)` for a pension entry; a plain field path otherwise |

See [Adding a country](countries.md#adding-a-country) for the slots.
