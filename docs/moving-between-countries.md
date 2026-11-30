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

1. **Departure rules.** The old country's tax system's `on_emigrate(person, month)` (`emigrated`): a
   `DeemedDisposition` there treats the person's accounts in its scope as sold at their value.
2. **Arrival rules.** The new country's `on_immigrate` (`immigrated`): a `BasisReset` there sets its own basis of the
   accounts in its scope to their value.
3. **Accounts.** Each owned account kind's `on_owner_moved`: the year's contribution room is re-figured, and planned
   contributions the owner may no longer make stop (`contribution_stopped`).
4. **Health and mortality.** The public health system switches to the new country's (`health_system_switched`,
   with `coverage_gap_months` when the new system's waiting period leaves a gap and `bridge_months` for a bridge
   plan), and the mortality table follows the residence (`mortality_table_switched`).
5. **Spending.** The budget is restated in the new currency, or replaced by the event's `new_spending`
   (`spending_converted`, `spending_replaced`); a bridge plan's premium is charged from this month, in the new
   currency.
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
| `articles` | income category -> `Article(taxed_by, source_cap_pct, residence_inclusion_pct)` | withholding at source, the treaty-rate credit, the residence systems' inclusion (`residence_inclusion`) |
| `deferral_recognition` | country -> the foreign account classes it treats as deferred (`Recognition(account_class, requires_election)`) | the foreign-account rule |
| `resourcing` | `Resourcing(categories)`: the citizenship country re-sources income its residence country taxed | the coordinator |
| `totalization` | `Totalization`: linked public pension programs | the public pensions |
| `estate` | the estate article | the country packs |

The income categories are `wages`, `pension` (periodic), `pension_lump_sum`, `public_pension`, `dividends`,
`interest`, `capital_gains`, `capital_gains_real_property` and `other`
(`life_model.cross_border.income_category` names an income entry's). A treaty is checked when it is built
(`check_treaty`): an unknown category, a cap or inclusion outside 0-100, a cap on an article only the residence
country may tax, an article only the source country may tax (`taxed_by="source"`, not modeled: an exemption in the
residence country is `residence_inclusion_pct=0`), a recognition for a country outside the pair or an unknown account
class is an error.

An article's `residence_inclusion_pct` is the share of the category's income, sourced in the other country, that the
residence country includes; `life_model.cross_border.residence_inclusion` gives it to a residence system for an
entry (the stub systems apply it in their resident months).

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
systems in the order the members became resident, then citizenship systems (any system with a `CITIZEN_ABROAD`
month, so in a citizen's departure or arrival year too it runs after the residence system of its months abroad); a
treaty's `ordering` overrides the default for its pair. Then it computes them in that order, passing on:

- **Source tax.** Each system's tax on a non-resident's income sourced there (`TaxResult.foreign_tax_paid_out`, by
  income category) is passed to the other systems' returns of the same people as `TaxInputs.foreign_tax`, in their
  currency, by month: a system that taxes the person's worldwide income in only part of the year is passed the share
  of the source tax on the income booked in its months (of the income the source system taxed as a non-resident's).
  When two systems both tax a person as a resident for part of a year (a move), the system that runs later is still
  a source system for the months before, so its non-resident tax reaches the earlier system's credit too.
- **Residence tax, for a citizen abroad.** A system connected `CITIZEN_ABROAD` runs after the residence system and
  is passed the residence system's tax on the person's income by category and source
  (`TaxResult.taxed_by_source`).
- **Re-sourcing.** Under a treaty with a `Resourcing` rule, the residence system's tax on income sourced in the
  citizenship country counts as foreign tax too, and that income is passed as `TaxInputs.resourced`: foreign-source
  for the citizenship system's limit. The residence system, computed first, is passed the treaty's caps on the
  citizenship country's tax on that income (`TaxInputs.source_caps`) and credits the capped amount.
- **The citizenship country as a source.** A residence system credits the treaty's cap on a citizenship country's tax
  on its own source income (`source_caps`), with or without a re-sourcing rule. Where no treaty article caps a
  category, the citizenship system is computed first with no foreign tax, and its tax on that income
  (`taxed_by_source`) is passed to the residence system as foreign tax: the citizenship country is the source country
  there.

A system that does not credit foreign tax says so (`credits_foreign_tax = False`) and is passed neither a later
system's source tax nor a residence system's tax.

## Tax at source: `NonresidentWithholding`

A system taxes non-residents with a `NonresidentWithholding(country, rates_pct, final, at_payment, kinds)`
(`life_model.cross_border`):

- **Rates** are by income category, capped by the treaty with the person's residence country that month: nothing
  for a category only the residence country may tax, else at most the article's cap.
- **At payment.** The payers in `at_payment` withhold when they pay: `"account"` (a withdrawal from a registered
  account of the country's kinds, `TaxSystem.withdrawal_withholding`), `"pension"` (a `Pension`) and
  `"public_pension"` (a `PublicPensionClaim`), the last two through `TaxSystem.payment_withholding`. The tax is
  posted as a `TAX` ledger entry to the system's sink (an account pays it out of the withdrawal; a pension's is
  paid from the person's bank right after the payment arrives, and only what the bank could pay is collected), and
  what was collected is recorded with the system for the return, in the payer's currency, which the system converts
  into its own. Only a model with more than one country asks a pension or a public pension claim.
- **On the return.** `tax_on` figures the year's tax on the non-resident months' income sourced in the country. The
  tax is final: the withheld amount settles it. A non-final withholding (`final=False`) is refused.

## Relief from double tax

**`ForeignTaxCredit(categories, limitation="proportional", carryback=1, carryforward=10)`.** Per credit category (a
basket of income categories; one basket takes everything not listed):

- the limit is the system's tax times the category's share of foreign-source income;
- the credit is the foreign tax passed in for the category, at most the limit;
- an excess is carried back into the unused limit of the earlier years (refunded on this year's return), then
  forward, to be used oldest first in a later year's room;
- the carryovers live in the person's profile for the system's country (`profile.foreign_tax_carryovers`,
  `profile.foreign_tax_unused_limits`), written once the year is settled.

A residence system with the credit reports its tax by source after the credit (`taxed_by_source`), which a
citizenship system credits. The income it spreads its tax over is all the income the tax is on, including the gains
it figures on its own basis record and a deemed disposition's gain, as capital gains sourced where each account is. It counts a citizenship country's tax on income sourced there at the treaty's cap
(`TaxInputs.source_caps`), and a citizenship system counts re-sourced income (`TaxInputs.resourced`) as
foreign-source.

**`ForeignIncomeExclusion(limit, election, categories={"wages"}, stacking=True, prorate=True)`** is an election
(`profile.elections[election]` in the system's country): foreign-source income of its categories up to the year's
limit, prorated by the months abroad, is left out of the base, and with `stacking` the rest is taxed at the rates it
would bear on top of the excluded amount. The foreign tax on the excluded income is not creditable
(`ForeignIncomeExclusion.creditable`: a tax of an excluded category keeps the share of the income left in the base; a
tax given by credit category keeps the share of that category's foreign income not excluded).

## Departure and arrival: `DeemedDisposition` and `BasisReset`

A system that keeps its own basis (`keeps_basis`) holds a basis record, in its own currency:

- `LotBasis`: the engine's lots, with the system's own basis for the lots it has reset (the rest keep the engine's);
- `PoolBasis`: one average-cost pool per account, starting at the engine's basis of its lots.

A lot's cost in another currency is converted at the rate of the month it was acquired (the run's first month for a
lot acquired before the run), and a purchase or a value at the month it is recorded. Both are told of every purchase,
sale, gift and step-up (`TaxSystem.record_basis`), keep the year's gains that differ from the engine's by the country
each account is situated in (`gains_by_source`), and answer the system's `capital_gain(disposition)` for an account.
The engine's lots never change, so every other system keeps its own view.

- **`DeemedDisposition(scope, at="market", exemptions, holdings)`**, run in `on_emigrate` (or `on_death`): each account
  in scope and not exempt is deemed sold at its value; the system's gain over its own basis (`capital_gain`) goes on
  its return for the year, and the basis is reset to the value. Exemptions are predicates `(account, person, month)`:
  `situated_in(country)` (property in the departure country) and `short_term_resident(country, months, within_years)`,
  which reads the residence timeline.
- **`BasisReset(scope, to="market", holdings)`**, run in `on_immigrate`: the system's basis of each account in scope
  becomes its value, so a later sale's gain is the gain since arrival.

## Foreign accounts

A system asked for its treatment of another country's account kind (`TaxSystem.treatment`) answers through
`foreign_treatment`:

1. its own rule for the kind, when it has one;
2. otherwise, when the treaty recognizes the kind's `account_class` (`"pension"`, `"tax_free_savings"`,
   `"education"`) for this country, with the owner's election when the recognition needs one
   (`profile.elections`), a deferred treatment: growth not taxed, withdrawals of earnings ordinary income;
3. otherwise its `ForeignAccountDefault`, when it declares one: growth taxed every year
   (`annual_growth`: the year's change in balance plus withdrawals less contributions, measured from the opening
   balance for an account opened during the year), withdrawals free, and a `taxable` account in the waterfall.

A withdrawal books its income by the kind's own country's treatment. A system whose treatment taxes the
withdrawal's contributions or earnings differently (a treaty's deferral of a kind its own country leaves tax-free,
or a default that leaves withdrawals free) sets those entries aside and books the withdrawal by its own treatment:
`withdrawal_entries` reads the year's withdrawals with their contribution and earnings parts
(`RegisteredAccount.distributions`).

The validator warns `foreign_account_default_treatment` once per kind and system that falls to the default
(`TaxSystemDefaults.treatment_source`). Contribution eligibility after a move is the kind's own rule: the move's
account step stops contributions the owner may no longer make.

## Public pensions across the border

- **Totalization.** When a treaty's `Totalization` links two programs, a program short of its own minimum counts the
  linked program's periods for eligibility, and the benefit of a person eligible only that way is the program's
  benefit on the combined periods times its own share of them (`PublicPensionDefaults.payable_benefit`). A program
  whose formula is not proportional to its periods says what it pays on a number of periods (`benefit_for_periods`).
- **Payment abroad** is the program's rule (`payable_abroad`): with `abroad_minimum_years`, a person living outside
  the program's country is paid only on that many years of its own record.
- **Tax** on a benefit paid abroad is each system's: the source country's `NonresidentWithholding` (capped, or
  nothing when the treaty leaves public pensions to the residence country) and the residence country's own rule.

## Health coverage gaps

Each `HealthSystem` declares `waiting_period_months` (how long a new resident waits for coverage) and
`covers_abroad` (whether it keeps covering a resident who moves away). A move into a waiting period, from a system that
does not cover abroad, leaves the person uncovered for those months, counted from the first month of the new
residence on the timeline whichever way the move is made: no public premium is charged
(`health_system.coverage_now`), and the validator warns `health_coverage_gap`. A move can carry a bridge plan
(`Person.move(place, bridge_coverage={"months": n, "monthly_premium": amount})`, in the new currency), a
`BridgeCoverage` charged to the spending for its months. When the old system covers abroad, it charges its own
premium through the wait.

## Currency in the tax base

- **Conversion.** A system converts income in another currency by its `FxConversion`: at the rate of the entry's
  month (`"spot_month"`) or at the year's average (`"annual_average"`), per income category.
- **Gains on holdings** are measured in the system's own currency against its own basis (the basis records above), so a
  foreign-currency fund's gain includes the currency move.
- **Exchange gains** on a foreign-currency amount or liability follow the system's `FxGainRule(taxable,
  losses_deductible, de_minimis, per)`: `asset_fx_gain` and `liability_fx_gain` measure them against the rate when
  the amount was acquired or borrowed.

## Simplifications

| Rule | What the engine does | What it leaves out |
| --- | --- | --- |
| Tax residence | Each system's `connections` decides it from the residence and citizenship timelines; the spec can override it per year. | Day counts, substantial-presence tests and treaty tie-breakers applied automatically. |
| Re-sourcing | The citizenship system treats the whole re-sourced income as foreign-source in its category. | Re-sourcing only the amount needed to credit the residence tax. |
| The treaty-rate credit | The residence system credits the cap times the income, as the citizenship country's tax. | The citizenship country's actual tax when it is lower than the cap. |
| Carryback | An excess carried back is refunded on the current year's return. | Amending the earlier year's return. |
| The credit limit | Proportional: the tax times the category's foreign share of the income. | Per-country limits, and allocating deductions between foreign and domestic income. |
| Treaty articles | Who may tax a category (`residence` or `both`), the source cap and the residence country's inclusion. | An article only the source country taxes (`taxed_by="source"`, refused): the residence country's exemption is an inclusion of 0, without exemption with progression. |
| Non-resident tax | Final: withheld at payment or figured on the return, and nothing more is due. | A withholding credited on a return the person files or elects (`final=False`, refused), such as an election to be taxed on net income. |
| Withholding on a pension paid abroad | Paid from the person's bank right after the payment arrives (in a model with more than one country). | Withholding by a payer's certificate or a reduced-rate form; a pension in a one-country model is not asked. |
| The tax by source a residence system reports | Its tax spread over its income in proportion to each category and source, less the credit for each. | The system's own ordering of income slices. |
| The exclusion | Foreign earned income up to the limit, prorated by months abroad. | Day-count tests, the housing exclusion and the exclusion's effect on other credits. |
| A deemed disposition | Every account in scope at its value in the move month; exemptions are predicates. | Elections to defer, security posting and property brought in by a short-term resident (the exemption covers all of their accounts). |
| A basis reset | Each account in scope to its value in the arrival month. | Per-property elections. |
| A system's basis of a lot in another currency | The cost at the rate of the lot's acquisition month; a lot acquired before the run at the run's first month's rate. | The rate history before the run (a statement's basis in the system's currency). |
| The foreign-account default | Growth taxed each year (prorated by the months taxed), withdrawals untaxed. | Tracking which part of a withdrawal was taxed before arrival. |
| A treaty's deferral recognition | Growth not taxed; withdrawals of earnings ordinary, of contributions free. | Contributions after arrival undoing the recognition. |
| Totalization | The program's benefit on the combined periods times its own share. | Minimum periods for counting a program's coverage, and each agreement's own formula. |
| Health gaps | No public premium in the waiting months; a bridge plan is a flat monthly premium. | Medical costs incurred while uncovered. |
| Exchange gains on a loan (the stub ZY's) | The year's principal repaid (`Loan.principal_repaid_by_origination`: payments, a payoff at a sale, and the old loan's balance at a refinance, by the month each loan was borrowed), valued at the rate when borrowed less the year's average. | Each payment at its own month's rate; a home equity line's repayments. |

## Limitations

- **Spouses in different countries.** A married couple must live in the same country every month: the payment and
  filing units cannot span countries. The validator errors `spouses_in_different_countries`, and a move event moves
  both spouses. Lifting this means building payment and filing units across countries; the residence timelines
  already allow it.
- **The tax year is the calendar year** for every system.
- **Paying as you go is decided for the whole payment unit.**
- **The U.S. side** (citizens abroad, non-resident aliens, the foreign tax credit and exclusion on the U.S. return)
  is not modeled: the U.S. return refuses foreign tax inputs (`credits_foreign_tax = False`).
- **Draw sizing** reads a tax-deferred draw's hypothetical entries without their account kind or source country, so
  a source system's penalty on the kind is not in the sizing (withholding at payment is: the account grosses the draw
  up for it).
- **A bridge plan** is given only through the Python API (`Person.move(bridge_coverage=)`), not in the spec.
