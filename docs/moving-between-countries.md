# Moving between countries

A person can live in more than one country during a run, be a citizen of one while living in another, and hold
accounts, pensions and jobs in a country they do not live in. This page describes what the engine does about it:
what happens at a move, in order, the cross-border mechanisms a country pack composes, and what each one leaves out.
[countries.md](countries.md) describes the tax-system protocol and the country packs themselves.

Every mechanism here is country-neutral. A country configures it with its own data or with a `Treaty` between two
countries; none of the engine's code names a country. The stub countries ZZ and ZY (`tests/stub_countries/`) are
the worked examples, and each mechanism has a test with a hand-worked worksheet.

## What happens at a move, in order

A `move` event to another country (or a dated `residency` entry that changes the country) changes the residence
from the start of its month, then runs these steps in the events stage, each posting its typed event:

1. **Departure rules.** The old country's tax system's `on_emigrate(person, month)` (`emigrated`).
2. **Arrival rules.** The new country's `on_immigrate` (`immigrated`).
3. **Accounts.** Each owned account kind's `on_owner_moved`: the year's contribution room is re-figured, and planned
   contributions the owner may no longer make stop (`contribution_stopped`).
4. **Health and mortality.** The public health system switches to the new country's (`health_system_switched`),
   and the mortality table follows the residence (`mortality_table_switched`).
5. **Spending.** The budget is restated in the new currency, or replaced by the event's `new_spending`
   (`spending_converted`, `spending_replaced`).
6. **Jobs.** Jobs in the old country end, unless `remote_from` lists the new one (`job_ended_by_move`,
   `job_kept_remote`).

From then on every tax system decides, each year, how it is connected to the person (below).

## Treaties

A `Treaty` (`life_model.countries.treaties`) is a record for a pair of countries, registered with
`register_treaty`. Nothing in the engine is specific to one treaty: each field is data that the coordinator or a
mechanism reads.

| Field | What it holds | Read by |
| --- | --- | --- |
| `ordering` | the order the two systems are computed in | the coordinator |
| `tie_breaker` | the residence tie-breaker tests, by name | the country packs |
| `articles` | income category -> `Article(taxed_by, source_cap_pct, residence_inclusion_pct)` | withholding at source, the treaty-rate credit |
| `deferral_recognition` | country -> the foreign account classes it treats as deferred (`Recognition(account_class, requires_election)`) | the foreign-account rule |
| `resourcing` | `Resourcing(categories)`: the citizenship country re-sources income its residence country taxed | the coordinator |
| `totalization` | `Totalization`: linked public pension programs | the public pensions |
| `estate` | the estate article | the country packs |

The income categories are `wages`, `pension` (periodic), `pension_lump_sum`, `public_pension`, `dividends`,
`interest`, `capital_gains`, `capital_gains_real_property` and `other`
(`life_model.cross_border.income_category` names an income entry's). A treaty is checked when it is built
(`check_treaty`): an unknown category, a cap or inclusion outside 0-100, a cap on an article only the residence
country may tax, a recognition for a country outside the pair or an unknown account class is an error.

With no treaty, there is no tie-breaker (a resident of both countries is taxed as a resident by both), and each
residence country credits the source country's tax under its own rules.

## Who taxes a person in a year: segments

Each tax system says how it is connected to a person in each month of the year (`TaxSystem.connections`):

- **`RESIDENT`**: the system sees every income entry booked that month.
- **`NONRESIDENT`**: it sees only the entries sourced in its own country (`IncomeEntry.source_country`).
- **`CITIZEN_ABROAD`**: it sees every entry, and its relief for foreign tax applies.
- **No connection**: it sees nothing.

`life_model.cross_border.entries_seen` applies the rule; `months_by_kind` gives the month counts a system prorates
a part-year return by. How it prorates its credits and deductions is the system's own rule.

## The order the systems are computed in

The coordinator orders the systems that tax a payment unit's members: source-only systems first, then residence
systems in the order the members became resident, then citizenship-only systems; a treaty's `ordering` overrides
the default for its pair. Then it computes them in that order, passing on:

- **Source tax.** Each system's tax on a non-resident's income sourced there (`TaxResult.foreign_tax_paid_out`) is
  passed to the other systems' returns of the same people as `TaxInputs.foreign_tax`, in their currency. When two
  systems both tax a person as a resident for part of a year (a move), the system that runs later is still a source
  system for the months before, so its non-resident tax reaches the earlier system's credit too.
- **Residence tax, for a citizen abroad.** A system connected `CITIZEN_ABROAD` runs after the residence system and
  is passed the residence system's tax on the person's income by category and source
  (`TaxResult.taxed_by_source`).
- **Re-sourcing.** Under a treaty with a `Resourcing` rule, the residence system's tax on income sourced in the
  citizenship country counts as foreign tax too, and that income is passed as `TaxInputs.resourced`: foreign-source
  for the citizenship system's limit. The residence system, computed first, is passed the treaty's caps on the
  citizenship country's tax on that income (`TaxInputs.source_caps`) and credits the capped amount.

A system that does not credit foreign tax says so (`credits_foreign_tax = False`) and is passed neither a later
system's source tax nor a residence system's tax.

## Simplifications

| Rule | What the engine does | What it leaves out |
| --- | --- | --- |
| Tax residence | Each system's `connections` decides it from the residence and citizenship timelines; the spec can override it per year. | Day counts, substantial-presence tests and treaty tie-breakers applied automatically. |
| Re-sourcing | The citizenship system treats the whole re-sourced income as foreign-source in its category. | Re-sourcing only the amount needed to credit the residence tax. |
| The treaty-rate credit | The residence system credits the cap times the income, as the citizenship country's tax. | The citizenship country's actual tax when it is lower than the cap. |

## Limitations

- **Spouses in different countries.** A married couple must live in the same country every month: the payment and
  filing units cannot span countries. The validator errors `spouses_in_different_countries`, and a move event moves
  both spouses. Lifting this means building payment and filing units across countries; the residence timelines
  already allow it.
- **The tax year is the calendar year** for every system.
- **Paying as you go is decided for the whole payment unit.**
- **The U.S. side** (citizens abroad, non-resident aliens, the foreign tax credit and exclusion on the U.S. return)
  is not modeled: the U.S. return refuses foreign tax inputs.
