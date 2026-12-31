# Units and conventions

How numbers mean what they mean, in the [household spec](household-spec.md), the core constructors
and the outputs. When a statement gives a number in another form, convert it before it goes into
a spec, and say so when you present the assumptions.

## Rates: percent, not fraction

| Where | Convention | Example |
|---|---|---|
| Spec fields ending `_pct` | Percent | `rate_pct: 6.5` is 6.5% |
| Core constructor rates (`interest_pct`, `growth_pct`, `raise_pct`, `rate_pct`, `*_pct`) | Percent | `BankAccount(owner, interest_pct=0.5)` is 0.5% |
| Config YAML rates (`economy.equity_return`, `tax.state.tax_rate`, ...) | Percent | `equity_return: 7.0` |
| Output rate columns (`Marginal Rate`) and `TaxReturn.marginal_rate` / `effective_rate` | Percent | `22.0` |
| Stock vesting schedules in the spec (`vesting_schedule_pct`) | Percent per year (the builder divides by 100 for the core `VestingSchedule`, which takes fractions) | `[25, 25, 25, 25]` |

The spec validator warns ("did you mean 4.5?") when a percent looks like a fraction, in a list too (`raises`, a
year-by-year path when every year looks like one). The limit fits the field:

- a yearly growth and a loan's rate (`raise_pct`, `growth_pct`, `hoa_growth_pct`, `rate_pct`, inflation), the width of a
  match tier and the cost of selling a home: up to 0.25, so a real 0.5% is quiet;
- one year's raise in `raises`, a card's rate, equity returns and home appreciation: up to 0.5 (a raise of 50%, a fall of 30%);
- shares of pay (`pretax_contrib_pct`, `pay_pct`, `bonus_pct`) and a `change_pct`: anything below 1;
- other shares (`benefit_pct`, `coinsurance_pct`, `survivor_pct`): 1 too; a multiple (a spending `schedule`, an employer's
  `match_pct`): up to 2;
- a percent that is often small in earnest: only well below its real values (`property_tax_pct` up to 0.05, a CD's
  `rate_pct` below 0.1).

Rates that are often tiny are not flagged: a bank's interest, fund and management fees. A small percent that is meant is kept
by its place in `meta.accepted_warnings`, `- fraction_percent@people[alex].jobs[main].raise_pct`; without the place the code
accepts every one, a later mistake included.

## Periods: annual vs monthly

Every spec flow names its period: `*_annual` (per year) or `*_monthly` (per month), for example
`salary_annual`, `amount_annual`, `rent_monthly`, `premium_monthly`, `hoa_monthly`,
`premium_annual`. Balances, prices, face values and one-time amounts (`balance`, `purchase_price`,
`death_benefit`, `amount` on a one-time expense) are plain dollars.

The core constructors for housing, debts, insurance, Social Security and spending use the spec's
names too: `Apartment(rent_monthly=)`, `LifeInsurance(premium_monthly=)` and the loans'
`payment_monthly=` are monthly; `Spending(base_annual=)`, `Insurance(premium_annual=)` and
`HomeExpenses(hoa_annual=, maintenance_annual=)` are annual (the spec's `hoa_monthly` is multiplied by
12). `Salary(base_annual=)` is annual. The older names (`monthly_rent`, `monthly_premium`, `base`,
`annual_premium`, `hoa_amount`, ...) were removed in 0.5.0; [Upgrading](upgrading.md) maps each to its
replacement.

The engine steps one **month** at a time (see [Time](#time) below): annual amounts are paid a
twelfth a month, monthly ones (rent, loan payments) once a month, and loans amortize one period per
month.

## Interest: APR vs APY

- **Loans** (`rate_pct` on mortgages, car and student loans, credit cards): an APR. The monthly rate
  is `APR / 12` and the payment is the standard fully amortizing payment over `term_years * 12`
  months; credit-card interest accrues on the carried balance.
- **Bank accounts** (`interest_pct`): an APR compounded per `compounding` (default monthly, from
  `accounts.bank.compound_rate`): 4% earns 4.07% in a year. If the statement shows an APY, enter it with
  `compounding: annual`. An account without a rate of its own (`interest_pct: economy`) earns the economy's
  cash yield, which is an effective annual rate: 4% earns 4%, as cash in an investment account does,
  whatever `compounding` says.
- **Investment growth** (`growth_pct` on brokerage, IRAs, 401k, HSA, 529, trusts; the economy's
  returns): an effective annual rate (APY), applied monthly as `(1 + rate)^(1/12) - 1`, so twelve
  months compound to the annual rate and money grows from the month it arrives. The means of random runs
  (`economy.stochastic`) are averages of single years instead, and money typically grows by less: see
  [Average return and growth](configuration.md#average-return-and-growth).

## Dollars: nominal vs real

Inputs are **nominal dollars at the as-of date** (`meta.as_of`): what the statements say. Growth
rates are nominal (a 3% raise in a 3% inflation economy is a 0% real raise). Every output is in
**nominal money of the year it describes**, in the reporting currency (below). To compare years, convert with
`RunResult.real_terms()` (or `life-model run --real-terms`; `real_dollars()` and `--real-dollars` are the older
names, kept as aliases, as is `real_dollars=` in `life_model.run`, `compare` and `api.run_montecarlo`, which take
`real_terms=`): every money amount divided by the reporting currency's cumulative inflation since the start year
(`RunResult.deflators`, 1.0 in the start year).
Rates, years and identifiers are unchanged. A few config tables are stated in real start-year
dollars and inflated by the engine (the medical cost curve, long-term-care costs, child costs).

The money-conservation check is a statement about nominal money (a year's change in net worth
equals its ledger flows), so it is always checked in nominal dollars, also for a real-dollar result:
in start-year dollars inflation erodes the opening balance without any ledger flow.
`RunResult.conservation()` returns nominal records either way, and `conservation_failures` is the
same list with and without `--real-terms`.

## Currencies and the reporting currency

Every account, job, home, loan and spending budget holds its money in **one currency**: its `currency`, or by default
its country's (`country`, or the owner's residence). Amounts in the spec are in the item's currency. The model
**reports in one currency**, `meta.reporting_currency` (default: the default country's, the U.S. dollar): the
balance sheets, net worth and conservation, the model-frame columns (each owner's money converted before it is
summed: flows at the year's average exchange rate, balances at the month's) and the neutral columns are in it, and
the CLI formats its summaries in it. The ledger keeps each entry in its own currency (a `currency` column, written
only by a model with more than one currency) and posts every conversion as an FX leg. `real_terms()` deflates by the
reporting currency's inflation.

Exchange rates are `economy.fx.pairs` (`BASE/QUOTE`: quote units per base unit, `USD/CAD: {rate: 1.37}`; the
inverse is derived), from the config, a scenario or the spec. Each currency's inflation and market returns are the
top-level `economy` series for the reporting currency and `economy.currencies.<CODE>` for any other. A
foreign-currency account whose growth follows the economy earns its home market's return, so its currency needs a
series (the validator's `missing_market_series`). A bank account without an `interest_pct` earns its own currency's
cash yield; when that currency has no series it earns nothing, and the validator warns (`missing_cash_yield`). A bond fund
(`kind: fixed_income`) follows its own currency's bond return and an I bond its inflation; without a series the fund earns
only its distribution yield and the I bond only its fixed rate, and the validator warns
(`missing_fixed_income_series`). Every currency the household holds or is taxed in (residences,
moves, citizenships, accounts and other items) needs a pair to the reporting currency itself (`missing_fx_pair`); two
other currencies with no pair of their own convert through the reporting currency, and only through it. A country
whose tax table the run projects past its last published year needs its currency's series unless that is the reporting
currency (`missing_currency_series`; the U.S. table counts only when the household involves the U.S.). A model with one currency writes exactly what it always did.

## Spending is per person and adds up

`people[].spending.amount_annual` is that person's living spending; the household spends the sum
over everyone. Put the whole household budget on one spouse (and leave the other spouse's
`spending` out) or split it, never the full budget on each. Spending excludes what the model adds
itself: housing, debt payments, taxes, payroll deductions, insurance premiums, healthcare agents,
events and **children's cost bands** (see the Child cost bands table in
[household-spec.md](household-spec.md)): when the budget already includes a child, set the child's
`cost_override_annual: 0`.

## Growth: a number, `"economy"` or `None`

| Value | Spec | Core |
|---|---|---|
| A number | That percent every year | Same (the explicit argument overrides the economy) |
| `"economy"` | Follow the simulation economy: inflation for spending, rent and costs; wage growth for salaries; the asset class return for accounts (equity 7%, bonds 3%, cash 3% in the fixed economy); home appreciation (4%) for homes | (spec only) |
| `None` | (spec: field not given; see each field's default) | Follow the economy, re-read every year, so path and stochastic economies flow through |
| `0` | No growth | No growth; this is the **core default** for `Spending` and `Salary` |

Defaults differ between the spec and the core: the spec's spending `growth_pct` defaults to `0`
(and the validator warns), its account growth to `"economy"`, its rent growth to `5`. The costs of a home
(property tax and insurance given in money, maintenance, improvements, HOA dues) follow inflation by default in both. See
[constructor-cheatsheet.md](constructor-cheatsheet.md) for every silent default.

## What `None` means elsewhere

- **Optional spec fields** (`end_year`, `seed`, `scenario`, `residency`, `healthcare`, ...): not given. The field's description says what happens (for example
  `end_year` defaults to `start_year + 50`; without `residency` a person lives in `meta.default_state`; no
  `social_security` entry in `public_pensions` means no Social Security benefit but a widow(er)'s on the record of a
  spouse who has one).
- **Core rate arguments**: follow the economy (above) or a config default (a credit card's
  `rate_pct=None` is `debt.credit_card.default_interest_rate`, 18%).
- **Loans in progress**: enter what the statement shows. `origination="YYYY-MM"` (or
  `payments_made`) with the original amount and term gives today's balance and payment; or give
  `current_balance` (spec: `balance`) with `remaining_months` (or the payment). Any three of balance /
  months remaining / payment determine the fourth, also when the original amount is given (it caps the balance); inputs that contradict each other raise
  `LoanTermsError` (a spec validation error) naming the field. The first payment is in the month after
  origination (a loan originated 2024-03 has made 21 payments by January 2026). A loan made in a month of the
  run counts as made at the end of it: no payment, interest or PMI that month, and the first payment, with one
  month's interest, the month after. That is a loan whose `origination` is the run's first month, the mortgage of
  a `buy_home` event (unless it states an earlier `origination` or `payments_made`, so it is taken over from the
  seller), and a new loan constructed in Python during a run. A loan entered at the start without an `origination`
  is owed already and pays in the first month. A refinance has a payment in its own month, since the old loan
  was last paid the month before. An original amount
  given with only the balance and the months remaining is kept for the record: the balance over
  those months sets the payment. A balance below the original schedule is a prepaid loan: it keeps
  the contract payment and pays off early. Without any of these, `current_balance=None` means a
  loan with no payments made yet and `payment_monthly=None` the computed amortizing payment. Terms are in months
  (`term_months`; `term_years` is sugar). The last scheduled payment settles the loan: it also takes
  what is left when that is less than another payment (a payment rounded to the cent leaves a
  little). A mortgage's `escrow_monthly` is subtracted from a statement payment that includes it
  (the home's expenses pay the tax and insurance). A balance **above** the original schedule (late
  payments, a deferral) is an error under the default `schedule: contract`; when the statement is
  right, `schedule: statement` trusts the balance and amortizes it at `payment_monthly`, else over
  `remaining_months`, else at the contract payment of the original amount and term (paying off after
  the original maturity). The error's Fix names the field combinations that validate.
- **`seed=None`**: draw a fresh seed (reported as `RunResult.seed`); deterministic households give
  the same numbers either way.

## Ages, years and signs

- `age` is the person's age (completed years) **in the first simulated month**; with `birth` the
  ages are exact, without it the birth month is taken to be January (the person is `age` for the
  rest of the first year, `age + 1` the year after). An event `at: {age: A}` fires in the month the
  person turns `A` (see [Ages](#ages) below).
- `retirement_age` may be fractional (`59.5`); every job stops after the paycheck of the month it is
  reached. Full retirement age goes by the year of birth (`fra_from_birth_year: false` takes 67 for
  everyone). Social Security claiming (`claim_age`, 62-70) defaults to the retirement age, and a claim
  before the 40th credit waits for the quarter of that credit. A widow(er)'s benefit does not wait for
  that claim: it starts the month after the death, or at 60 (`survivor_claim_age` puts it off), if the
  spouse who died had a `social_security` entry; the survivor needs none. The couple must have been
  married for nine months, unless they have a child (`children[].other_parent` says so for one born
  before the wedding) or the death was an accident (`accidental: true` on the `die` event; in the U.S.
  set it only for a death within three months of the injury, of somebody who could be expected at the
  wedding to live nine months).
- Years are inclusive: a run covers `start_year` (from `meta.start`'s month, default January)
  through `end_year`'s December, `end_year - start_year + 1` reporting years. Output rows describe
  the year's flows and its year-end balances.
- Money is never negative in a spec: a debt is a positive `balance`. In outputs, `Debt` and
  `Mortgage Principal` are positive amounts owed and `Net Worth` is assets minus liabilities.

## Filing and residence

Everyone files single until married; a marriage in `relationships.marriages` (or a `marry` event)
creates a married-filing-jointly unit (or separate returns, in the years either spouse has a
`married_filing_separately` entry in `tax_elections`) headed by the first spouse listed, and the unit files in
the head's state. An unmarried person files head of household with a dependent child (under 19, or a student under 24) or a qualifying relative
(`dependents[]`: a parent wherever they live, another relative living with them), and as a qualifying
surviving spouse for the two years after a spouse's death (`relationships.widowed`, or a death in
the run) while a dependent child lives with them.

A state needs a state tax pack (`CA`, `NY`, `GA`, ...; `DEFAULT` is the flat rate, chosen
deliberately): an unknown code is an error in the spec and in the core (`UnknownStateError`). The
state follows a residency timeline (`residency: [{state: CA}, {from: YYYY-MM, state: NY}]`; a `move` event
adds an entry): a year with a move files part-year returns, wages allocated by the months worked in each
state and other income by residence when received. A residence in another country is an entry
`{from: YYYY-MM, country: CC, <its region field>: ...}`; a dated entry that changes the country runs
the move's steps that month, as a `move` event does (see [countries.md](countries.md#moving-between-countries)).

## Time

The engine is **monthly**. `LifeModel.step()` simulates one calendar month; a year is a reporting
cadence:

| API | Meaning |
| --- | --- |
| `LifeModel(start_year=2026)` | Starts in January 2026 (`start_month=1`). |
| `LifeModel(start="2026-10")` / `start_month=10` | Starts in October: the first year has three months. Only what is paid and received in them counts on that year's return: student loan interest and property tax paid from January to September, for example, are not deducted. |
| `end_year` | The last simulated year (its December is the last month). |
| `model.year`, `model.month` | The month being simulated during a step; between steps, the next month to simulate. |
| `model.period` | Months simulated so far (0-based index of the current month). |
| `model.is_year_start` / `model.is_year_end` | First simulated month of the year / December. |
| `model.months_in_year(year)` | 12, or fewer for a part-year first year. |
| `model.step()` | One month. |
| `model.step_year()` | The rest of the current year, through its year end. |
| `model.run()` | Every remaining month; returns a `RunResult`. |

Each month runs the stages `pre_step` → `events` → `step` → `post_step` over every agent (by
`STEP_PRIORITY`, then construction order). The first month of each year starts with
`on_year_start`; December ends with `on_year_end` (the year's tax settlement, escalators and
resets), then every agent's `collect_stats` and the year's data collection. With
`LifeModel(collect="month")` a model-level row is also kept at every month end
(`model.monthly_frame()`).

Life events fire in their month: `LifeEvent(year, name, fn, month=7)`; without `month`, in the first
simulated month of the year (January). In a household spec, `at: {year: 2030, month: 7}` or
`at: "2030-07"`; an `at: {age: 65}` event fires in the month the person turns 65.

## Money and rates

* Money is nominal, in the reporting currency, unless a result is converted with `real_terms()` (start-year
  money; `real_dollars()` is its alias).
* Rates are **percent**. Annual rates (`growth_pct=7`, `interest_pct=5`, `economy.equity_return`)
  are annual; the engine applies them monthly. An annual return `R` becomes the monthly rate
  `(1 + R)^(1/12) - 1`, so twelve months compound back to `R`; a bank's stated APR compounded monthly
  accrues `APR / 12` a month (`compounding="annual"`: the monthly equivalent of the APY).
* `EconomyModel.rate(name, year)` is a year's rate (the compound of its months);
  `EconomyModel.monthly_rate(name, year, month)` a month's (percent for the month). Path tables
  take `"YYYY-MM"` keys for single months; stochastic mode draws each month (`vol / sqrt(12)`, an
  optional AR(1) term per series in `economy.stochastic.autocorrelation`, started from its long-run
  distribution, so the first month is as volatile as any other).
* Annual amounts (a salary's `base`, `Spending(base_annual=)`, a pension's `benefit_annual`) are paid a
  twelfth a month.

## Ages

A person has a birth month: `Person(birth="1966-07")`, or `Person(age=40)` with the birth month
taken to be January of the year that makes them 40 now (the validator warns about the assumption
in a spec). An optional day of birth (`Person(birth_day=)`, spec `birth_day`) matters where a U.S. rule counts an age
from the day before the birthday: Social Security retirement benefits start in
the first month the person is 62 throughout, the birth month for a birthday on the 1st or 2nd and
the month after otherwise (the month after when the day is not given), and a person born on the 1st
reaches full retirement age and 70 in the month before the birth month (born on January 1st: the
previous birth year's full retirement age, and 60 and 62 in the year before, for the wages and the formula of the
benefit). Medicare starts in the month before the birth month for a birthday on the 1st. On a federal return a person
born on January 1st is 65 at the end of the year before (the additional standard deduction, the senior deduction and
the credit for the elderly), and somebody who died in the year has the age reached by then, on a state return and for
the limit on long-term care premiums too. Some states count January 1st the same way ([Ages](configuration.md#state-tax-packs)).
Required minimum distributions and catch-up contributions go by the age reached during the year, and so does the limit on
long-term care premiums for a person born on January 1st.

| API | Meaning |
| --- | --- |
| `person.age` | Completed years in the model's current month (frozen at death). |
| `person.age_years_fractional` | Exact age (`59.5` six months after the 59th birthday): thresholds compare it. |
| `person.age_in(year)` | The age reached during `year` (the IRS's "by the end of the year" age). |
| `person.get_year_at_age(age)` | The year the person turns `age`. |
| `person.get_period_at_age(age)` | `(year, month)` the exact age is first reached. |

Exact-age thresholds: the 59.5 early-withdrawal age (pre-tax accounts, Roth earnings), the HSA's 65,
`retirement_age` (a job stops after the paycheck of the month it is reached), Social Security's claim
month, Medicare at 65, annuity payout start, pension start. By the end-of-year age: RMD start, the
401(k) and HSA catch-ups, the senior deduction, the §63(f) additional standard deduction (65 by December
31), the credit for the elderly's 65 (which somebody who died in the year must have reached by then), the earned income
credit's 25-64 test, the saver's credit's 18, the long-term care premium age band and
children's ages for the credits. The qualified charitable distribution's 70½ is exact (at the distribution).

## Monthly versus annual

| Subsystem | Every month | Once a year |
| --- | --- | --- |
| Jobs | A twelfth of base salary (the bonus in `Salary(bonus_month=)`, default March); 401k deferral per paycheck against the year's 402(g) room; the match per paycheck, capped by 415(c) | December match true-up (`Job401kAccount(match_true_up=True)`); the raise at year end |
| Self-employment (`Job(pay=BusinessProfit(...))`) | A twelfth of the net profit (receipts less expenses; the bonus month adds its bonus), no withholding | The owner's SEP / solo 401(k) contribution with December's payment, on the year's profit; self-employment tax and QBI with the year's return |
| Dependent-care FSA (`payroll.dependent_care_fsa_annual`) | A twelfth of the election out of each paycheck (wages and FICA wages) | The Form 2441 exclusion and any taxable excess at settlement |
| Other payroll deductions (`PayrollDeductions`) | Health / dental-vision premiums and commuter benefits (monthly amounts), a twelfth of the health FSA and of employee / employer HSA money: out of wages and FICA wages; premiums and HSA money out of take-home pay | |
| Jobs with `start_year` / `end_year` | Paid only from the start month through the end month; the job retires the month after | |
| ESPP (`ESPP(job, ...)`) | Pay set aside each month | The purchase (and its discount income) in each purchase month (June, December) |
| Contribution plans (`person.add_contribution_plan`) | Bank-sourced: after the month's bills, never more than the bank holds (December: less the year's estimated tax); payroll-sourced: with the paycheck | A 401(k) "max" / dollar plan's percent re-derived at the year start |
| Savings sweep (`person.savings_policy`) | | Cash above the floor invested after the year's taxes: at the year end into a taxable account, at the start of the next year into a tax-advantaged account |
| Roth conversions (`person.roth_conversion_policy`, `convert_to_roth` events) | A dollar event in its month | A standing or `fill_bracket_pct` conversion in December, before the year's taxes |
| Fixed income (`FixedIncomeHolding`) | CD interest credited, Treasury coupons and bond-fund distributions paid, I bond interest accrued (tax deferred); maturity in its month | An I bond's rate resets every six months from its issue month |
| Spending | A twelfth of base and of each annual category (monthly categories in full); one-time expenses in the month they are added; a schedule step in the month the age is reached; part of it charged to a card with `spending_charge_pct` | The base and categories escalate at year end |
| Housing | A twelfth of property tax (a percent of the market or assessed value, or a dollar bill), insurance, upkeep, HOA and PMI (until 80% of the original value, which is the price or a refinance's appraisal, by balance, 78% by the original schedule, or the term's midpoint); one mortgage payment; rent | Home appreciation, the assessed value (capped), and the expense and rent escalators at year end |
| Loans and cards | One payment each (amortization one period per month) plus any `extra_principal_monthly`; a home equity line's interest-only payment | Deferment interest capitalizes at year end (and repayment starts after `deferment_until`); a RAP payment, one for all of a borrower's loans on the plan, is set from the last return's AGI and dependents (after a spouse's death, from the borrower's own income and dependents), and on a joint return from the borrower's share of the couple's federal student debt. Extra principal on the plan is paid with that payment: to the interest due first, also interest that would have been waived, then to principal, where it takes the place of the government's match dollar for dollar. The borrower is taken to have opted out of advancing the due date, so every month still has a payment due |
| Investments | Growth at the month's rate (401k, IRAs, HSA, brokerage, 529, trusts, annuities), an allocation's blend drifting with the classes' returns, net of the expense ratio | Allocations rebalance at year end (in a brokerage account with no taxable gain: see "Funds in a taxable account" in [Modeling a household](modeling-a-household.md)); a DAF's growth, fee and grant; the legacy yearly HSA employer contribution at year start (while employed) |
| Brokerage dividends | Quarterly (March, June, September, December), or monthly (`accounts.brokerage.dividend_frequency`) | |
| Bank interest | Monthly | |
| Social Security, pensions, annuities | One payment a month (from the claim or eligibility month; Social Security in whole dollars, each benefit cut down; a spousal benefit once both spouses claim and have been married a year or have a child; earnings-test withholding, from the checks after the test, takes whole checks, and a worker's excess earnings take the spousal benefit on their record too, and a spouse who reaches full retirement age in such a year gets its months back from the next January; the Medicare premium is a bill of its own, where the law takes Part B off before the cut to the dollar, so what is left can differ by up to a dollar a month); a pension's lump sum in its start month | Pension COLA and service credit at year end; Social Security's PIA (with COLAs, on the earnings through the year before) is set once a year, the early reduction again at FRA after months the earnings test charged, and the delayed credits of the year of the claim count from the next January or from 70; the earnings test at year end, or at FRA in that year |
| RMDs | A twelfth of the year's RMD; at most what the RMD still lacks after the year's other distributions: from any of the owner's traditional IRAs for an IRA, of pre-tax money from that plan for a 401(k) | The amount is set at year start from the prior year-end balance, less any qualified charitable distribution made then (owner 70½ by exact age); a run that starts mid-year takes the twelfths of the months it simulates. When the owner dies, a spouse goes on with the twelfths; any other heir gets the rest of the year's at once, if the owner had reached April 1 of the year after the start age |
| Inherited 401(k)s and IRAs (10-year rule) | Growth; the household's bills when they need it | Pre-tax: the year's even slice at year start (it can differ from the legal minimum: see "Accounts left to someone other than a spouse" in [Modeling a household](modeling-a-household.md)). Roth: what is left, in December of the tenth year |
| Healthcare | Medical costs (capped by a health policy's deductible, coinsurance and out-of-pocket maximum over the calendar year), Medicare premiums (from 65), long-term-care costs while in care; disability benefits after the elimination period | LTC: the onset hazard is drawn each month and an episode lasts whole months (a twelfth of the setting's yearly cost each month; with `healthcare.medicaid`, Medicaid pays once countable assets are spent down); the insurance claim is filed at year end, or at death |
| Children | A twelfth of the age band's yearly cost and of `care_expenses_annual` (529 draws for college, keeping the year's first $4,000 for the AOTC) | The child's `interest_annual` / `dividends_annual` on the parents' return (Form 8814) |
| Insurance premiums, donations (cash, appreciated shares in kind), stock vests and option exercises | | In the first month of the year; policy updates (term expiry, re-pricing, cash value) at year end |
| Bills | Paid through the household waterfall each month; unpaid bills carried as debt with a month of interest | |
| Taxes | With `payroll.withholding`: federal (Pub. 15-T), Social Security, Medicare and state tax withheld from each paycheck; estimated tax installments in April, June, September and January (`estimated_payments`); last year's balance due paid (or refund received) in April | Settled in December from the year's income ledger: by default the whole year as a lump through the sized waterfall; with withholding or estimates the return is figured and the balance due (or refund) accrued as a liability (or receivable), with the Form 2210 penalty |
| RSU vests and exercises of nonqualified options (with withholding) | | Supplemental federal rate (22%, or the aggregate method where the employer withheld no income tax from regular wages this year or last; 37% past $1,000,000), FICA and state tax withheld by selling shares to cover them. Nothing is withheld on an incentive option (ISO) |
| Marketplace health coverage (`marketplace`) | A twelfth of the premium, net of any advance premium tax credit, while covered | The premium tax credit on the return (Form 8962) |
| Contribution plans (bank-sourced), tax hold-back | Each month holds back the balance due on last year's return and the month's share of the year's projected tax not yet withheld or paid | |
| Mortality | Monthly hazard `1 - (1 - q)^(1/12)` (fixed-age deaths in the birth month, a `die` event in its own month); a death in month m stops pay from m+1 | |
| Data | Ledger entries carry their month; month-end balance sheets (the monthly conservation check); monthly rows with `collect="month"` | Model and agent frames at each year end; tax returns |
| Invariant checks (`checks=`) | Read: monthly conservation, between-month continuity, month-end balances, the cash floor at the month of each waterfall draw | Run at each year end, after December's taxes (`life_model.invariants`) |
