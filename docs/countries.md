# Countries and tax systems

life-model taxes a household through the tax systems of the countries it is connected to. The United
States is the one built-in country; the code paths are country-neutral so that another country plugs in as a
pack of parts (a tax system, a config model, a spec fragment, a person profile) without changes to the
engine. This page describes the tax-system protocol, its result record, how the tax coordinator orders and
combines systems, and the calendar rule. The protocol lives in `life_model/tax_system.py`, the coordinator in
`life_model/tax_coordinator.py` and the U.S. system in `life_model/countries/us/`.

## Paying and filing

Paying and filing are separate.

- A **payment unit** (`PaymentUnit`, `people/payment_unit.py`) is a single person, or a married couple who pool
  their money. It pays the month's bills and, at the year's end, every system's tax, through one household
  waterfall. `TaxUnit` is the same class under its old name.
- A **filing unit** (`FilingUnit`) is the people who file one return in one system for one year. Each system
  groups the people it taxes its own way: the U.S. files joint or separate, head of household or qualifying
  surviving spouse, and its `FilingUnit.state` is a `USFilingUnit` (`countries/us/filing_unit.py`), which owns the
  U.S. return. For a U.S. household, the payment unit and its one U.S. filing unit hold the same people.

Each payment unit has a **tax coordinator** (`TaxCoordinator`), which asks every registered country's tax
system who it taxes and runs them.

## The protocol

A country's `Country.tax_system` implements `TaxSystem`, a `typing.Protocol`. `TaxSystemDefaults` supplies
the optional methods.

| Method | What it answers |
|---|---|
| `connections(person, year)` | The months the system taxes the person, as `Segment`s tagged `RESIDENT`, `NONRESIDENT` or `CITIZEN_ABROAD`. |
| `filing_units(people, year, household)` | The returns the people file. |
| `compute(unit, year, inputs)` | The return, as a `TaxResult` in the system's currency. |
| `preview(unit, year, inputs)` | `compute(...).total`, cheaply: the waterfall's sizing question. |
| `prepare_year_end`, `realize_gains` | The year-end ledger steps (the U.S.: half of SE tax, capital-loss netting). |
| `settle(unit, year, inputs, *, paid_as_you_go)` | Records the year's return and returns a `YearEndSettlement`: the bill lines the payment unit pays. |
| `expected_unpaid(unit, year)` | Tax owed so far beyond what was withheld or paid. |
| `payroll(job, pay)`, `withholding(job, pay)` | The payroll contributions of a job in this country, and the income tax withheld for a resident. |
| `pays_during_year`, `instalments`, `balance_labels` | Paying as you go: instalments, and the labels of the year's balance due or refund. |
| `region_packs(unit, year)` | The regional taxes that apply to the return (the U.S.: its states). |
| `on_payment_unit(unit)` | A check when a payment unit is built (the U.S. warns when spouses declare different states). |
| `treatment`, `capital_gain`, `benefits`, `on_emigrate`, `on_immigrate` | Account treatments, gains, benefits paid through the tax system and moves (later plans fill these in). |

`TaxInputs` is what the coordinator passes besides the recorded income: `hypothetical` additions (a
prospective draw or sale, as `(member, IncomeEntry)` pairs), the `foreign_tax` earlier systems levied
(`{(country, category): amount}`, in this system's currency) and `elections`.

### `TaxResult`

A `TaxResult` is one filing unit's return in one system, in that system's `currency`:

| Field | Meaning |
|---|---|
| `income_tax_national`, `income_tax_regional` | Income tax (the U.S.: federal less penalties; state). |
| `payroll_employee` | Payroll contributions settled on the return rather than withheld. |
| `credits_nonrefundable_used`, `credits_refundable`, `foreign_tax_credit` | Credits. |
| `other_taxes` | Penalties and surtaxes that are not income tax. |
| `total` | The year's tax. |
| `withheld`, `instalments_paid`, `balance_due` | Paid during the year, and what is left (negative for a refund). |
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
`NET_INVESTMENT_TYPES`, the state Treasury-interest exemption) are in `countries/us/income_rules.py`. The
`IncomeLedger` properties that apply them (`ordinary_taxable`, `preferential_income`, `net_investment_income`,
`fica_wages`) delegate to the U.S. rules.

### Regions

A region is a pack of its country's tax system. The neutral layer only asks which apply
(`TaxSystem.region_packs`, `TaxCoordinator.region_packs`), as `RegionPack(system, region, months, pack)`
records. There is no general region format: the U.S. states keep their year-keyed packs (`tax/state.py`,
wrapped by `countries/us/regions.py`, which also owns the federal filing-status keys the packs are read by),
and another country's regional tax is its own code.

## The coordinator

For the model's current year, a payment unit's coordinator:

1. **Collects connections.** It asks every registered system for its `connections` to every member. It drops a
   system with no connection, and a system whose only connection is `NONRESIDENT` when no member has income
   sourced in its country.
2. **Orders the systems.** Source-only systems come first (non-resident withholding), then residence systems
   in the order the members first became resident, then citizenship-only systems. Ties keep registry order.
   A `Treaty` for a pair of countries may set `ordering` to override the default.
3. **Builds filing units.** Each system groups the members it connects to.
4. **Computes in order.** Each system's `foreign_tax_paid_out` is converted into the next systems' currencies
   and passed as their `TaxInputs.foreign_tax`, so a residence country can credit the tax a source country
   levied. With no treaty there is no tie-breaker: a resident of both countries is taxed as a resident by both.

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
  (`pays_during_year`: withholding or instalments; today the decision is the whole unit's, so one such system
  is enough), each system's balance is accrued in December to that system's labels, `TaxDue:<id>:<cc>` (a liability) or `TaxRefund:<id>:<cc>` (an asset), in the system's
  currency. The balance is paid or received in the system's `settlement_month` of the next year, from the
  payment unit's banks at that month's exchange rate. The U.S. keeps its bare labels, `TaxDue:<id>` and
  `TaxRefund:<id>`, settled in April. A unit that pays nothing during the year settles every system as a
  December lump.
- **Instalments** are due in the calendar's instalment months; the payment unit pays them with the month's
  bills.

## The stub countries

Two stub countries in the test packs (`life_model/tests/stub_countries/`) exercise the protocol end to end:

- **ZZ** (currency ZZD) taxes residents at a flat 10%, and non-residents at a 15% final tax on the `PENSION`
  and `PRETAX_DISTRIBUTION` income sourced in ZZ, which it reports as foreign tax paid. It settles in March.
- **ZY** (currency ZYD) taxes residents' worldwide income at 10% up to 10,000 ZYD and 30% above, and credits
  foreign tax up to the ZY tax on the same income (one category). It settles in May.

`tests/test_tax_stub_systems.py` runs a ZZ resident and a ZY resident with a ZZ pension through the
coordinator, with a hand-computed worksheet: the ordering, the 15% ZZ tax and its credit against ZY's 30%,
`marginal_cost` for a draw from the ZZ pension, and each system settling in its own month and currency.
