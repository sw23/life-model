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
from the start of its month (in January, before the year's start, so that year's sweep and required minimums see the
new residence), then runs these steps in the events stage, each posting its typed event:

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
   `job_kept_remote`); a kept job is then worked from the new country.

**Where the work is done.** A job's work is done in its own country (`jurisdiction`), or where its owner lives when
that is a country in its `remote_from` (`Job.work_country`): a remote job is worked from home. Pay for work is
sourced where the work is done, so a job's wage and self-employment entries carry that country as their
`source_country`; when it is not the job's own country they also name the employer's (`attributes["employer_country"]`)
and, for a detached worker (`Job(detached=True)`, spec `detached: true`: an employee the employer sent abroad for a
while), the first month of the posting (`attributes["posted"]`). The job's payroll and its pension coverage are still
asked of its own country's system, which reads where the work is done.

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
| `totalization` | `Totalization`: linked public pension programs, and the coverage rules (`CoverageRules`) | the public pensions; the payroll systems |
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

No system sees what another one's return posted on the income ledger for itself (`TaxSystem.return_sources`: a loss it netted, a
deduction it figured). `life_model.cross_border.entries_seen` applies the rule; `months_by_kind` gives the month counts a system prorates
a part-year return by. How it prorates its credits and deductions is the system's own rule.

## The order the systems are computed in

The coordinator orders the systems that tax a payment unit's members: source-only systems first, then residence
systems in the order the members became resident, then citizenship systems (any system with a `CITIZEN_ABROAD`
month, so in a citizen's departure or arrival year too it runs after the residence system of its months abroad); a
treaty's `ordering` overrides the default for its pair. Then it computes them in that order, passing on:

- **Source tax.** Each system's tax on a non-resident's income sourced there (`TaxResult.foreign_tax_paid_out`, by
  income category) is passed to the other systems' returns of the same people as `TaxInputs.foreign_tax`, in their
  currency at the year's average rate (every tax and re-sourced income the coordinator passes on is converted so:
  divided by the mean of the year's monthly rates of the receiving system's currency, as yearly average rates are
  published), by month: a system that taxes the person's worldwide income in only part of the year is passed the share
  of the source tax on the income booked in its months (of the income the source system taxed as a non-resident's).
  When two systems both tax a person as a resident for part of a year (a move), the system that runs later is still
  a source system for the months before, so its non-resident tax reaches the earlier system's credit too.
- **Residence tax, for a citizen abroad.** A system connected `CITIZEN_ABROAD` runs after the residence system and
  is passed the residence system's tax on the person's income by category and source
  (`TaxResult.taxed_by_source`).
- **Re-sourcing.** Under a treaty with a `Resourcing` rule, the residence system's tax on income sourced in the
  citizenship country, in a category an article caps, counts as foreign tax too, and that income is passed as
  `TaxInputs.resourced`: foreign-source for the citizenship system's limit. The residence system, computed first, is
  passed the treaty's caps on the citizenship country's tax on that income (`TaxInputs.source_caps`) and credits the
  capped amount. Income of a category no article caps is not re-sourced (the residence system credits the citizenship
  country's whole tax on it, below), so the two systems never credit each other's tax on the same income.
- **The citizenship country as a source.** A residence system credits the treaty's cap on a citizenship country's tax
  on its own source income (`source_caps`), with or without a re-sourcing rule; an article only the residence country
  may tax (`taxed_by="residence"`) caps it at 0. Where no treaty article caps a category, the citizenship system is
  computed first with no foreign tax, and its tax on that income (`taxed_by_source`) is passed to the residence system
  as foreign tax: the citizenship country is the source country there.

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
(`profile.elect(election)` in the system's country, for the tax years it is in effect): foreign-source income of its categories up to the year's
limit, prorated by the months abroad, is left out of the base, and with `stacking` the rest is taxed at the rates it
would bear on top of the excluded amount. The foreign tax on the excluded income is not creditable
(`ForeignIncomeExclusion.creditable`: a tax of an excluded category keeps the share of the income left in the base; a
tax given by credit category keeps the share of that category's foreign income not excluded).

## Departure and arrival: `DeemedDisposition` and `BasisReset`

A system that keeps its own basis (`keeps_basis`) holds a basis record, in its own currency:

- `LotBasis`: the engine's lots, with the system's own basis for the lots it has reset (the rest keep the engine's);
- `PoolBasis`: one average-cost pool per account, starting at the engine's basis of its lots; with `by_security`, one
  pool per owner and security across the owner's accounts that name the same `security` (identical property), whose
  values are added in one currency when the accounts are in several.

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
   (`profile.election(name, year)`), a deferred treatment: growth not taxed, withdrawals of earnings ordinary income;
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
- **Coverage.** A `Totalization`'s `coverage` (`CoverageRules(detached_years=5, self_employment="residence")`) says
  which country's social security alone covers work both countries' would: an employee's work is the country's where
  it is done, except a detached worker's, which stays with the employer's country for the first `detached_years` of
  the posting; self-employment is the country of residence's (or, with `self_employment="work"`, where it is done).
  `covering_country` answers for a month; work it does not place in the pair (in a third country) is left to each
  country's law.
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

## The United States

The U.S. side is `countries/us/cross_border.py` (its pieces are the components above) and applies only in a model
with more than one country; a U.S.-only household never reaches it.

**Connections.** A U.S. person (a citizen, or a green-card holder: `Citizenship("US", kind="permanent_resident")`) is
`RESIDENT` in the months they live in the U.S. and `CITIZEN_ABROAD` in the others: the U.S. runs after the residence
country and credits its tax. Anyone else is `RESIDENT` in the months they live in the U.S. and `NONRESIDENT` in the
others, so an arrival or departure year is a dual-status year. The §6013(g)/(h) election
(`tax_elections`, `election: nonresident_spouse_as_resident`) makes a non-resident alien married to a U.S. person a
U.S. person for each year it is in effect.

**What the U.S. return sees.** Each person's income ledger carries a U.S. view (`IncomeLedger.view`):

- a non-resident month keeps only effectively connected income (wages and self-employment income for work done in the
  U.S.: pay for services is sourced where they are performed, IRC §861(a)(3), §862(a)(3)) and the return's own
  adjustments. The other U.S.-source income of those
  months is FDAP income, taxed apart at 30% (IRC §871(a)) or the treaty's cap, Social Security at 30% of 85%;
  interest and capital gains are exempt (§871(h), (i), (a)(2)). A U.S. pension withholds the tax as it pays
  (`NonresidentWithholding`, credited as federal withholding); the rest is due with the return
  (`penalties["nonresident_alien_tax"]` on the return);
- FICA wages are kept only where FICA applies (`us_covers`): work done in the U.S., whoever the employer
  (§3121(b)(A)); work abroad of a U.S. citizen or resident (a citizen or green-card holder, or a person living in the
  U.S. that month) for an American employer (a U.S. job, §3121(b)(B), (h)) or a foreign affiliate under a §3121(l)
  agreement (the job's `covered_by_agreement: [US]`). Self-employment income bears the
  SECA tax unless the person is a non-resident alien (§1402(b)). A totalization agreement's `CoverageRules` with the
  other country concerned then exempts work it gives to that country (§3101(c), §1401(c)); U.S. Social Security
  credits and FICA withheld from a U.S. job follow the same answer;
- for a U.S. person, a foreign account is booked under the U.S. treatment (`withdrawal_entries`): a kind a treaty
  recognizes for the U.S. is deferred (withdrawals of earnings are income, of contributions free, except the
  contributions of a person who became a U.S. person later that the pension's country deducted: IRC §72(w)); any
  other foreign kind's growth is taxed each year and its withdrawals are free (`US_FOREIGN_ACCOUNT_DEFAULT`). A
  foreign brokerage account's funds are PFICs (`countries/us/foreign_funds.py`): each lot is marked to market each year (§1296; a loss
  only up to its earlier inclusions), with its dividends and gains ordinary, and all of it net investment income. The exchange gain on repaying a foreign-currency loan is
  ordinary income (`US_FX_GAIN_RULE`): a personal loan is outside §988 (§988(e)(1); its $200 exclusion is for
  disposing of foreign currency, §988(e)(2)), so the gain is taxed in full (§61) and a loss is not deductible
  (§165(c)).

**The return.** A dual-status return has no standard deduction, no head of household status (Pub. 519) and no credit for
the elderly (IRC §22(f)), and a
couple with a non-resident alien spouse files separately unless they elect, also in the year one of them dies (IRC §6013(a)(1); an election
holds for all of that year, §6013(g)(4)(B)). The other spouse, treated as unmarried, files as head of household with a qualifying person (IRC §2(b)(2)(B)). In a month the person lives in the U.S.,
the U.S. includes the share of foreign-source income a treaty article has the residence country include
(`residence_inclusion`). A head who lives abroad in some months pays no state tax on those months'
income; the states' part-year returns leave out the foreign earned income exclusion (a state follows its own rules,
as California does), and a twelfth of each year-end addition (a fund's mark-to-market inclusion, a foreign account's
growth, an exchange gain) belongs to each month's state. The foreign tax credit is Form 1116 (`US_FOREIGN_TAX_CREDIT`: passive and general categories, the
proportional limit against the regular tax and the AMT, a 1-year carryback and a 10-year carryforward in the head's
U.S. profile; the income a treaty re-sources is foreign-source in a separate category for each treaty and category,
IRC §904(d)(6), so the excess tax on other foreign income does not shelter it); it is the first nonrefundable credit. The
foreign earned income exclusion is Form 2555 (`tax_elections`, `election: foreign_earned_income_exclusion`): foreign wages and self-employment income of the
months abroad up to the year's limit (`tax_years.<year>.foreign_earned_income_exclusion`), prorated by those
months, with §911(f) stacking; the foreign tax on the excluded part is not creditable, and the excluded pay is not
compensation for an IRA. As on any U.S. return, IRA contributions are limited to the year's U.S.-taxable compensation (on a
joint return, a spouse with less may use the couple's, less the other spouse's own IRA contributions: IRC §219(c)), and the
excess is returned at the year end with its net income. Without an exclusion, the year a run starts within is not held to
that limit. A non-resident alien's pay for work outside the U.S. is no compensation either (it is not in their gross
income: §872(a)), so a U.S. IRA of theirs takes nothing for it. The excluded income is added back to every modified AGI
that names §911: the net investment income tax's (§1411(d)), Social Security's provisional income (§86(b)(2)(A)), the
IRA deduction and Roth phase-outs (§219(g)(3)(A)(ii), §408A(c)(3)(B)(i)), the premium tax credit's household income
(§36B(d)(2)(B)), and the child tax, saver's and education credits (§24(b)(1), §25B(e), §25A(d)(2)). The earned
income credit needs the head's main home in
the U.S. for more than half the year (seven months of residence), and neither it nor the refundable child tax credit
is allowed with the exclusion; a return with a non-resident alien month gets no earned income credit (IRC §32(c),
§24(d)(3)).

**Estates.** A citizen, or a person domiciled in the U.S. at death (living there in the death month), is taxed on the
worldwide estate in dollars at the death month's rate; a green card or the joint-filing election alone does not make
one domiciled (Treas. Reg. §20.0-1(b)). Anyone else is taxed on the estate situated in the U.S.
(`taxes_nonresident_estates`): the §2001(c) tax less the §2102(b)(1) $13,000 credit ($60,000 sheltered), or with a
treaty whose `Treaty.estate` gives `prorated_unified_credit` the citizen's credit times the U.S. share of the gross
estate. The marital deduction is allowed only for a spouse who is a U.S. citizen (§2056(d)(1); §2106(a)(3) for a
non-resident's estate).

**Health and Social Security.** Medicare does not cover care abroad; a person back at 65 or later after full
12-month periods abroad pays the Part B late-enrollment penalty, 10% per period, for life. An ACA marketplace policy
ends when the person leaves. A person short of 40 credits whom a totalization agreement insures gets the
pro rata PIA of 20 CFR 404.1918: the relative earnings position (each year with U.S. quarters of coverage, its earnings
over the year's national average wage, averaged per quarter) attributed to every computation year from age 22 to
the year before full retirement age, the theoretical PIA on that record, times the U.S. quarters over the quarters of
the benefit computation years, at most the PIA of the U.S. record alone. There is no Windfall Elimination Provision or
Government Pension Offset (repealed by the Social Security Fairness Act for benefits after December 2023).

**Expatriation** (an `expatriate` event) is refused by the validator (`expatriation_not_modeled`), and
`countries.us.spec.expatriate` raises `NotImplementedError`: the §877A exit tax is not modeled.

The validator also refuses U.S. pay-stub items (`jobs[].payroll`) on a job in another country (`us_payroll_abroad`; its
`withholding` stands for somebody who lives in the U.S.), a Roth conversion of somebody without a tie to the U.S.
(`no_us_account`), and a Repayment Assistance Plan on a loan in a country whose tax system reports no adjusted income
(`rap_needs_adjusted_income`).

The validator warns `pfic_simplified` (a U.S. person's foreign brokerage account), `fbar_fatca_reporting` (a note:
FBAR and Form 8938 are not modeled) and `medicare_part_b_gap` (a U.S. person abroad at 65 or later).

## Simplifications

| Rule | What the engine does | What it leaves out |
| --- | --- | --- |
| Tax residence | Each system's `connections` decides it from the residence and citizenship timelines; the spec can override it per year. | Day counts, substantial-presence tests and treaty tie-breakers applied automatically. |
| Re-sourcing | The citizenship system treats the whole re-sourced income as foreign-source (the U.S. in a separate category per treaty and category). | Re-sourcing only the amount needed to credit the residence tax. |
| The treaty-rate credit | The residence system credits the cap times the income, as the citizenship country's tax. | The citizenship country's actual tax when it is lower than the cap. |
| Carryback | An excess carried back is refunded on the current year's return. | Amending the earlier year's return. |
| Foreign tax in another currency | Converted at the year's average rate (the U.S. rule for a tax accrued, IRC §986(a)(1)(A)). | Each payment's own rate (a U.S. filer who credits foreign tax when paid, §986(a)(2)), and the rate of a tax paid more than two years after the year (§986(a)(1)(B)). |
| The credit limit | Proportional: the tax times the category's foreign share of the income. | Per-country limits, and allocating deductions between foreign and domestic income. |
| The credit and the AMT | One credit, against the larger of the regular and the tentative minimum tax. The year's tax is the one Forms 1116 and 6251 give, and the return's `amt` is the AMT before the credit. The minimum tax credit (Form 8801) goes by the two taxes after the credit against each. | Form 6251's lines 8 and 10 on the return, and separate carryovers of the credit for the two taxes. |
| Treaty articles | Who may tax a category (`residence` or `both`), the source cap and the residence country's inclusion. | An article only the source country taxes (`taxed_by="source"`, refused): the residence country's exemption is an inclusion of 0, without exemption with progression. |
| Non-resident tax | Final: withheld at payment or figured on the return, and nothing more is due. | A withholding credited on a return the person files or elects (`final=False`, refused), such as an election to be taxed on net income. |
| Withholding on a pension paid abroad | Paid from the person's bank right after the payment arrives (in a model with more than one country). | Withholding by a payer's certificate or a reduced-rate form; a pension in a one-country model is not asked. |
| The tax by source a residence system reports | Its tax spread over its income in proportion to each category and source, less the credit for each. | The system's own ordering of income slices. |
| The exclusion | Foreign earned income up to the limit, prorated by months abroad. | Day-count tests and the housing exclusion. |
| A deemed disposition | Every account in scope at its value in the move month; exemptions are predicates. | Elections to defer, security posting and property brought in by a short-term resident (the exemption covers all of their accounts). |
| A basis reset | Each account in scope to its value in the arrival month. | Per-property elections. |
| A system's basis of a lot in another currency | The cost at the rate of the lot's acquisition month; a lot acquired before the run at the run's first month's rate. | The rate history before the run (a statement's basis in the system's currency). |
| The foreign-account default | Growth taxed each year (prorated by the months taxed), withdrawals untaxed. On a U.S. return the growth is net investment income, also a TFSA's, an RRSP's or an employer's plan's: the exception for qualified plans is for those of IRC §§401(a), 403(a), 403(b), 408, 408A and 457(b) (26 CFR §1.1411-8(a)), and a plan under another country's law is none of them. | Tracking which part of a withdrawal was taxed before arrival. |
| A treaty's deferral recognition | Growth not taxed; withdrawals of earnings ordinary, of contributions free. | Contributions after arrival undoing the recognition. |
| Totalization | The program's benefit on the combined periods times its own share. | Minimum periods for counting a program's coverage, and each agreement's own formula. |
| Health gaps | No public premium in the waiting months; a bridge plan is a flat monthly premium. | Medical costs incurred while uncovered. |
| U.S. tax residence | Months of residence (the substantial presence test approximated); a citizen or green-card holder abroad is a U.S. person. | Day counts, the first-year choice, the closer-connection exception, and treaty tie-breakers. |
| U.S. dual-status year | No standard deduction and no head of household for the whole return; separate returns without the election. | The non-resident part's itemized-deduction limits and the year-end-resident spouse's own rules. |
| Where a job's work is done | Its own country, or the owner's residence when that is a country in `remote_from`, for the whole month. | Days worked in another country (a business trip, a commuter's split month), and the §861(a)(3) exception for a short stay. |
| FICA and the SECA tax across the border | §3121(b) and (l), §1402(b) by the month's work country, employer and residence; a totalization agreement's rules by country. | Social Security credits for a foreign employer's wages FICA covers (work in the U.S., §3121(l)): the job's own country's system records its coverage; and an agreement's own exceptions (a nationality rule, crews, government workers). |
| A detached worker | Covered by the employer's country for the agreement's period from the first month worked in the other country (the job's start, or the arrival on the residence timeline, the run's first month at the earliest). | Whether the posting was expected to last longer (which ends it at once), extensions, and a certificate of coverage. |
| U.S. FDAP tax | 30% or the treaty cap on the non-resident months' U.S.-source dividends, pensions and other income; Social Security at 25.5%; interest and gains exempt. | Withholding by other payers (dividends are taxed on the return), and the 183-day capital gains rule. |
| Form 1116 limit | Gross foreign-source income over the return's total income, by passive and general categories; re-sourced income in a separate category for each treaty and category (§904(d)(6), Treas. Reg. §1.904-4(k)), with its own carryovers. | Allocating deductions, and the qualified dividend and capital gain adjustments. |
| A state's part-year return after months abroad | The income of the months abroad is in the year's income but taxed by no state; the exclusion is left out; the year-end additions are spread evenly over the months. | A state that follows the federal exclusion (its year's income would be less), and when in the year a fund's value or a loan's exchange gain arose. |
| The earned income credit abroad | A U.S. main home for more than half the year is more than six months of U.S. residence of the head. | Days, and the main home of U.S. military personnel stationed abroad (which counts as in the U.S.). |
| Form 2555 | Foreign wages and self-employment income of the months abroad, prorated by those months; §911(f) stacking on the regular tax; the whole excluded amount added back to each modified AGI. | Day counts, the bona fide residence and physical presence tests, the housing exclusion, the AMT's stacking, and the deductions §911(d)(6) disallows netted from an add-back (§1411(d)(2)). |
| PFIC | Mark-to-market every year as ordinary income (and net investment income, 26 CFR §1.1411-10(c)(2)(ii)), in dollars and lot by lot (26 CFR §1.1296-1(c)(5)): a lot's value at December's rate over its adjusted basis, which is its cost at the rate of its purchase month (the run's first month for a lot bought before the run) with what was included before. A lot below its basis is deducted up to its own earlier inclusions; a sale at a loss is an ordinary loss up to them and a capital loss beyond. The first year of somebody who was a U.S. person before the run includes the whole unrealized gain; somebody who becomes one during it starts from the value on the first day of that year, if greater (§1296(l); see below). Of a fund held jointly, each owner's half, whoever it is titled to. A gift takes its part of the basis along. Given to a charity, it is deducted at its value less the gain a sale would have as ordinary income (§170(e)(1)(A)), so at its adjusted basis if that is less, and of a joint fund only the halves of owners who are U.S. persons. A saved household has the figures in `accounts[].lots[].us`. For a death see the table below. | The §1291 excess-distribution regime, the qualified electing fund election, the rate history before the run, and the 50% limit of §170(b)(1)(A) for a gift of shares whose sale would give only ordinary income (the model keeps it under the 30% of appreciated property; what is above is carried forward). |
| A U.S. person's foreign pension | Treaty-deferred: the engine's basis-first withdrawals; contributions are basis except a later U.S. person's that the foreign country deducted. | Pro-rata recovery, and contributions made while a U.S. person counted apart. |
| The exchange gain on a personal loan | Each loan's year of principal repaid is one transaction (a gain taxed, a loss not deducted), at the year's average rate. | Each payment as its own transaction, and a loan for a business or an investment (§988 itself). |
| U.S. estate tax residence | Domicile is living in the U.S. in the death month. | An intention to remain or leave, which domicile turns on. |
| The marital deduction for a spouse who is not a citizen | None, in a model with more than one country (in a U.S.-only model every spouse is taken to be a citizen). | A qualified domestic trust (§2056(d)(2)), a spouse naturalized before the return is filed (§2056(d)(4)), and a treaty's marital credit. |
| U.S. estate of a non-resident alien | Every asset situated in the U.S. counts; deductions prorated by the U.S. share. | The §2105 exclusion of bank deposits, the marital credit of a treaty, and the step-up of the U.S. property's basis. |
| Medicare abroad | Part B is taken to be dropped while abroad; the penalty counts the full 12-month periods from leaving (or 65) to the return. | Keeping Part B abroad, the general enrollment period's wait, and Part A premiums. |
| Totalized Social Security | The pro rata PIA of 20 CFR 404.1918 (relative earnings position, theoretical record and PIA, U.S. quarters over the coverage lifetime), with the model's wage index for years not yet published. | The agreement's own minimum of U.S. quarters, the average wages before 1951, the death and disability computations, and the other agreement's benefit formulas. |
| Exchange gains on a loan (the stub ZY's) | The year's principal repaid (`Loan.principal_repaid_by_origination`: payments, a payoff at a sale, and the old loan's balance at a refinance, by the month each loan was borrowed), valued at the rate when borrowed less the year's average. | Each payment at its own month's rate; a home equity line's repayments. |

### A fall of a foreign fund and the net investment income tax

26 CFR §1.1411-10(c)(2)(ii) takes the mark-to-market deduction (§1296(a)(2)) "into account in determining net gain", which "may not be less
than zero" (§1.1411-4(d)(2)); what is above the year's gains is then a deduction only if it is one of the "losses described in section
165" (§1.1411-4(f)(4)(i)). §1296(c)(1)(B) treats the deduction as an ordinary loss, but it is §1296, not §165, that allows it, so by the
regulation alone it can be read either way. The model follows the instructions of Form 8960 (line 6): "deduct from NII any amounts deducted
from income for regular income tax purposes under section 1296(a)(2)". A deduction larger than the year's gains lowers interest and
dividends too, and never makes the total negative. A preparer who reads the regulation strictly has more of the tax in such a year.

### The foreign fund of somebody who becomes a U.S. person

Whoever the U.S. taxes on worldwide income is a U.S. person here: a citizen or a green-card holder, somebody who lives in the U.S., or a
spouse treated as a resident (`nonresident_spouse_as_resident`). In the year in which somebody becomes one, their basis in each lot they
have owned since its first day is "the greater of its fair market value or its adjusted basis on such first day" (26 CFR
§1.1296-1(d)(5)(i)), so what the lot had risen before is not in any yearly inclusion:

- the first day is that of the calendar year, also for a citizenship or a move later in it. Its value is the lot's as the year begins (as
  the run begins, in a first year that starts later), at the exchange rate of the year's first month in the run: the model has one rate a
  month;
- an election or a citizenship from the year in which the run starts counts as new in it. Give the earlier year if it was made before;
- the greater basis is "solely for purposes of this section": when the lot is sold, the rise from before the first day is a capital gain,
  long-term by the lot's own holding period (its (d)(5)(ii) Example). `accounts[].lots[].us.gain_before_us_person` keeps it in a saved
  household, and whoever inherits the lot goes on from both bases.

### A U.S. person's foreign fund at a death

What the last U.S. return has, and the basis whoever takes the fund goes on from (`countries/us/foreign_funds.py`):

| Whose fund | On the last return | The taker's U.S. basis |
| --- | --- | --- |
| A U.S. person's | The sales of the year, over the adjusted basis. Nothing is included at the death. | The decedent's adjusted basis, lot by lot, or the value if that is less (IRC §1296(i), 26 CFR §1.1296-1(d)(4)): the rise since the last inclusion is in the first inclusion of a taker who is a U.S. person, and what the decedent had included is no deduction of theirs. |
| A non-resident alien's | No U.S. return. | The value at the death's exchange rate (§1014, §1291(e)(2)). |
| A non-resident alien's half of a joint account | No U.S. return. | The decedent's cost: no step-up. |
| The survivor's own half, when a U.S. person dies | | As before; of community property, the value (§1014(b)(6)), with the survivor's own earlier inclusions still there for a later fall. |

Three of these are readings of the law that a preparer may see otherwise:

- **No inclusion at the death.** §1296(a) includes the gain of stock owned "at the close of any taxable year", a decedent's year ends
  with the death, and §1296(i) gives the taker the basis before it, which passes the gain since the last inclusion on. The statute does
  not say it outright.
- **The half that passes by survivorship from a non-resident alien is not stepped up.** Such property comes under §1014(b)(9), which
  asks that it be in the U.S. gross estate, and a non-resident alien's property abroad is not (§2103): the paragraph "does not include
  property not includible in the decedent's gross estate such as property not situated in the United States acquired from a nonresident
  who is not a citizen of the United States" (26 CFR §1.1014-2(b)(2)). The same goes for both halves of community property
  (§1014(b)(6) has the like condition). What passes by will or intestacy needs no such inclusion (§1014(b)(1)).
- **The half that passes by survivorship from a U.S. person** is taken to be "acquired by bequest, devise, or inheritance" for
  §1296(i), so its untaxed rise is not forgiven.

The step-up from a non-resident alien needs that the decedent was one "at all times during his holding period in the stock"
(§1291(e)(2)). The model asks what it knows of the years since the oldest lot was bought: a residence in the U.S. earlier in the run, or an
election that has ended (`nonresident_spouse_as_resident`). Whoever takes such a fund goes on from the adjusted basis. Somebody who lived
in the U.S. before the run is treated as if they never had.

## Limitations

- **Spouses in different countries.** A married couple must live in the same country every month: the payment and
  filing units cannot span countries. The validator errors `spouses_in_different_countries`, and a move event moves
  both spouses. Lifting this means building payment and filing units across countries; the residence timelines
  already allow it.
- **The tax year is the calendar year** for every system.
- **Paying as you go is decided for the whole payment unit.**
- **U.S. expatriation** (§877A) is refused, and the FBAR and FATCA reports are not modeled.
- **A dual-status spouse** must live with the U.S. spouse (spouses in different countries are refused), so the joint
  election covers a couple who arrive or leave together.
- **Draw sizing** reads a tax-deferred draw's hypothetical entries without their account kind or source country, so
  a source system's penalty on the kind is not in the sizing (withholding at payment is: the account grosses the draw
  up for it).
- **A bridge plan** is given only through the Python API (`Person.move(bridge_coverage=)`), not in the spec.
