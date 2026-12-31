# Modeling a household

This walkthrough takes a household from statements to a validated spec, a run, an explanation of
any year and a comparison of a decision. It uses only the `life-model` command line (see
[cli.md](cli.md)); the same steps work from Python with `life_model.run/validate/explain/compare`.
The example is the synthetic `married_homeowners` household that ships with the package.

The [web app](web-app.md) is another way to start a spec: fill in its form and choose "Save file". The form covers the
common cases, and the saved file, which needs life-model 0.7.0 or later, can be completed by hand with the fields below.

## Where files go

Real household data never goes into the repository. Work in `my-models/`, which git ignores:

```bash
mkdir -p my-models
life-model examples --copy married_homeowners my-models/household.yaml
```

Refer to household files by path in notes, issues, commit messages and prompts; don't paste names,
employers or balances. The command line refuses to write outputs inside `src/`, and the repository's
example specs and test fixtures use only synthetic names (a test enforces an allowlist).

## 1. From statements to a spec

A spec is YAML (or JSON) with `meta`, optional `economy`, `people` (each with spending, jobs,
accounts, debts, housing, insurance, Social Security, healthcare, giving and children),
`relationships` and dated `events`. Every field is in [household-spec.md](household-spec.md); the
units are in [units-and-conventions.md](units-and-conventions.md).

| Statement | Spec |
|---|---|
| Statement date | `meta.as_of: 2026-01`; `meta.start_year` is the first simulated year |
| Statements of a month in the middle of a year | `meta.start: 2026-07`, and what the year has had so far in `year_to_date` blocks: see "Starting in the middle of a year" below. Without any, the first year's return is that of the months simulated |
| Ages, state, retirement plans | `people[].age` (age during `start_year`), `residency: [{state: CA}]` (a packed state, or `DEFAULT` deliberately), with a planned move as another item (`{from: YYYY-MM, state: NY}`), `retirement_age`, `gender`, `mortality`; `relationships.widowed[]` (`person`, `year`, `month`) for a spouse who died recently; `prior_residence[]` (`country`, `years`) for earlier years in another country |
| Pay stub / offer letter | `jobs[]`: `company`, `salary_annual`, `bonus_pct`, `raise_pct`; `payroll.withholding` (`w4_default`, or the W-4's entries) when taxes are withheld |
| Estimated tax vouchers (1040-ES) | `estimated_payments[]`: `person`, then `quarterly` amounts, or `policy: safe_harbor` with last year's tax |
| Schedule C (a business of one's own) | An item of `jobs[]` with `kind: self_employed`: `business`, `gross_receipts_annual` and `expenses_annual` (or `net_profit_annual`); its SEP or solo 401(k) contribution is a `contribution_plans[]` item with `profit_pct` |
| RSU and ESPP statements | On the job: `stock_plan` (`existing_grants`, `refresher_value`) and `espp` (`contribution_pct`, `discount_pct`) |
| Form 1095-A (marketplace coverage) | `insurance[]` `kind: health` with `marketplace: {slcsp_monthly, advance_monthly}` |
| A supported parent or other relative | `dependents[]` (`relationship`, `gross_income_annual`, `lives_with`) |
| Budget or bank history | `spending.amount_annual` (living costs, excluding housing, debt payments, taxes and the costs the model adds itself, such as children's cost bands), `growth_pct`; optional `categories` (`amount_annual` or `amount_monthly`, `essential`, `start_year`/`end_year`) and an age `schedule` (a retirement spending smile). **Spending is per person and adds up across the household**: give the whole budget on one spouse (leave the other's `spending` out) or split it. At a death the deceased's budget ends and the survivor keeps only their own, unless the deceased's `spending.survivor_pct` passes a share (two spouses with equal budgets at 40 leave the survivor 70% of the couple's spending; with the whole budget on one spouse, set it on that spouse) |
| Bank statements | `accounts[]` `kind: bank`: `balance`, `interest_pct` (APR; `compounding: annual` for an APY; **a checking account that pays nothing needs `interest_pct: 0`**, because an account without a rate earns the economy's 3%), one `primary: true`; a joint account once, under either spouse, with `joint: true` (the other spouse then needs no bank account); an emergency fund as its own `reserve: true` account |
| 401k statement | `kind: 401k`, `job:` (the job's `id`), `pretax_balance`, `roth_balance`, `pretax_contrib_pct`, `roth_contrib_pct`, `match_tiers` |
| Brokerage statement | `kind: brokerage` with `lots` (`value`, `cost_basis`, `acquired_year`, `acquired_month`: the oldest lot is sold first) or a single `balance`; separate stock and bond funds as one account per fund (see "Funds in a taxable account" below); `joint: true` for a joint account. No lot can be dated after the month the account enters the run (`acquired_after_start`). At the first death half of a joint account's `cost_basis` moves to its value, or all of it in a community property state (AZ, CA, ID, LA, NV, NM, TX, WA, WI); set `community_property` when the state the couple lived in at the start does not tell. An account in one name is taken as that person's separate property in every state: list community property as `joint: true` |
| Recurring contributions (a 529 from checking, an IRA) | `contribution_plans[]`: `account`, `amount_annual` / `pay_pct` / `max_out`, `start`, `end` or `until_age` (a 529 for a child stops the month before college unless `end` says otherwise); `stop_contribution` / `change_contribution` events. List the most important first: each month they are paid in the order listed, while the month's cash lasts and what is left of a yearly limit that two of them share (a traditional and a Roth IRA). Two spouses whose cash cannot pay for all their plans each use their own money first and divide a joint account in proportion to what each still wants and its account can take, whoever is listed first. Plans leave the cash that the year's tax still owed needs, and when that is not enough for both spouses' plans, both get the same part of what they would have had. Plans use any other spendable cash, savings too: money to be kept from them goes in a bank account with `reserve: true`. One plan an account: a later change is an event |
| IRA / HSA / 529 statements | `kind: traditional_ira` (`nondeductible_basis`: line 14 of the last Form 8606), `roth_ira` (`contribution_basis`, `conversion_basis`), `hsa`, `529` (`basis`: what was put in). After a loss the basis is more than the balance: enter both as the statement has them. What comes out is then free of tax, the basis that is left covers later growth, and the loss is never deducted |
| Mortgage statement | `housing[]` `kind: home`, the main home first: `purchase_price`, `current_value`, `cost_basis`, `purchase_year` (`2016`, or the month, `2024-11`, of a home bought in the last few years), `joint: false` when a married person owns it alone (a couple's home is otherwise taken as both spouses', which decides how its basis moves at a death), `mortgage` (`original_amount`, `rate_pct`, `term_years`, and `origination: YYYY-MM`, or the current `balance` with `remaining_months`; `payment_monthly` with `escrow_monthly` when the statement payment includes escrow, and `rate_compounding: semiannual` if the quoted annual rate compounds twice a year, and `pmi_monthly`, or `pmi: false` when there is none; `appraised_value` for a loan that refinanced an earlier one), `expenses` (property tax as `property_tax_annual` or % of an `assessed_value`, `insurance_annual`, maintenance, HOA) |
| Lease | `kind: rental`: `rent_monthly`, `rent_growth_pct`; `kept_by_heir` if an heir lives there |
| Loan statements | `debts[]` `kind: car`, `student`, `credit_card`, `heloc`: `rate_pct` (APR), then the statement's terms (`original_amount` with `term_months`/`term_years` and `origination`, or the current `balance` with `remaining_months`), `extra_principal_monthly`; `schedule: statement` when the balance is above what the original terms leave (late payments, a deferral); a student loan's `loan_type` (leave it unset when the statement does not say); a student loan's `deferment_until` and `qualifying_payments`; a card's `spending_charged_pct`; a HELOC's `home`, `improvement_balance` |
| Insurance declarations | `insurance[]` `kind: life` (term/whole; an existing policy's `issue_year`, `cash_value`, `loan_balance`) or another kind, each with its own fields (`health` with `deductible`, `coinsurance_pct`, `oop_max_annual`; `disability` with `benefit_pct`; `auto`, `home`, `renters`, ...) |
| Pension / annuity statements | `kind: pension` (`benefit_annual` or the formula with `salary_history_annual`, `normal_retirement_age`, `early_retirement_reduction_pct`, `survivor_reduction_pct`, `employee_basis`, `lump_sum_option`; for one already paying `payout_start` (the month of the first payment) with all the after-tax contributions as `employee_basis`); `kind: annuity` (`basis`, `purchase_year`, `qualified`; for one already paying `in_payout` with `payout_monthly`, `payout_start` (the month of the first payment) with the whole cost as `basis`, and `payments_left` and `exclusion_pct` from the insurer's statement) |
| SSA statement | `public_pensions[]` `program: social_security`: `pia_override_monthly` (the full-retirement-age benefit) **with** `earnings_history` (year: covered earnings, from the same statement): the estimate assumes work until full retirement age, and the history lets an earlier retirement lower it; `claim_age`, `fra_from_birth_year`, `spousal_benefit` |
| Children | `children[]`: `name`, `birth_year`, `birth_month`, `cost_override_annual` / `college_cost_annual` (the configured bands are added on top of spending unless overridden: 0 when the budget already includes the child), `care_expenses_annual` (until the 13th birthday), and `kind: 529` accounts that name them as `beneficiary` |
| Health insurance after a job ends | `insurance[]` `kind: health` with `premium_annual`, `coverage_start_age` (the retirement age) and `coverage_end_age: 64` (for marketplace coverage add `marketplace: {slcsp_monthly, advance_monthly}`, which earns the ACA premium tax credit); `healthcare: {medicare: true}` from 65. Payroll premiums stop with the job |
| Late life (retirees, or a run that reaches old age) | `mortality: stochastic` with `healthcare: {medical_costs: true, medicare: true, long_term_care: true}`: out-of-pocket medical costs by age, Medicare premiums, a long-term-care hazard (home care, assisted living or a nursing home), and the funeral and final-year medical costs at death (charged only with a `healthcare` block). An `ltc` policy (`coverage_amount` is the yearly benefit; `elimination_months`, `benefit_growth_pct` for an inflation rider, `lifetime_benefit_max`) pays only with `long_term_care: true`. Add `medicaid: true` when Medicaid should pay care once savings are spent down; otherwise an unpaid care cost becomes debt |
| Term life policy | `kind: life`, `policy: term`, `issue_year` and `issue_month` (premiums on the anniversary; coverage ends at the last anniversary) |
| Tax elections (separate returns, Form 2555, a joint return with a non-resident spouse) | `tax_elections[]`: `election`, `person`, and `from` / `until` when it is not for the whole run |
| Marriage | `relationships.marriages[]`: `spouses` (the first is the tax-unit head); a wedding to come is a `marry` event. Nobody marries while their spouse is alive (`married_twice`). They file jointly unless one has a `married_filing_separately` entry in `tax_elections` |
| Plans | `events[]`: `at: {year}` / `{age}` / `{relative: {after, years}}`, `person`, `action` (`retire`, `change_job`, `move`, `buy_home`, `sell_home`, `start_rental`, `end_rental`, `one_time_expense`, `recurring_expense`, `change_spending`, `contribute`, `convert_to_roth`, `claim_social_security`, `refinance`, `renew_mortgage`, `heloc_draw`, `disability`, ...) |

Schedule `renew_mortgage` with the borrower's `person`, the `home` id, and an effective month such as
`at: 2030-07`. The new `rate_pct` applies to that month's regular payment using the current balance and
remaining amortization. Set `amortization_months` to change the payment count or
`rate_compounding: semiannual` to use a semiannual quote. Renewal adds no fees or cash-out. A mortgage
originated in 2027-03 is first paid in 2027-04, so a five-year term has its 60th payment in 2032-03: renew it
at 2032-04.

A `savings_policy` can name one spendable opening bank account with `source_bank`. The
`cash_floor` then applies to that account alone. If you omit `source_bank`, the floor applies
across spendable bank accounts. The destination must also be an opening account. Optional
`start_year` and `end_year` bound the actual transfer year, inclusively. Taxable destinations
receive the sweep at year end. Tax-advantaged accounts and 529s receive it at the start of the
transfer year, up to that year's contribution room.

Schedule `pay_mortgage_at_maturity` with the borrower's `person`, `home` id and an explicit
`at: {year, month, day}`. It pays the live principal and the lender's quoted `interest_due` before the
month's regular bills. Use the date on the mortgage contract. The engine accepts that date and
bypasses prepayment caps and fees. The payoff follows the home's current owner and draws spendable
bank cash above `cash_floor`, with emergency reserves excluded. Any unpaid amount is logged as
`shortfall_debt` and comes due with the next month's bills. When relying on a same-day receipt,
give both events IDs that sort with the receipt first (for example, `01-sale` and `02-payoff`).
Set the payoff's optional `bridge` to a borrower-owned `bridge_line` id to draw automatically.
The draw rounds the amount needed to fund the payoff and preserve `cash_floor` up to whole cents,
then caps it at approved headroom. The payoff records the bridge draw and carries any remaining gap
as `shortfall_debt`, due with the next month's bills. Bridge interest is never deductible in the
model, including interest on an automatic draw. Under U.S. rules, debt that refinances a mortgage
can stay acquisition debt up to the balance it replaced
([IRS Publication 936](https://www.irs.gov/publications/p936)), but the model doesn't apply that
rule to a bridge that pays off a mortgage, so the mortgage-interest deduction can be understated in
that case.

Schedule `prepay_mortgage` on the last calendar day of a month to apply spendable cash
to principal after scheduled bills. Each month it uses the same tax holdback as bank-funded
contributions, reserving cash for this year's accrued unpaid tax and any balance owed from last
year. Set `cash_floor` to keep additional cash and `cash_pct` to pay a percent of the remaining
surplus (`50` for half; all of it by default). Scheduled payments continue at the contracted amount.

In December, prepayment runs first, then annual taxes settle, then the taxable `savings_policy`
sweep runs. The sweep applies its own `cash_floor`, and can leave less cash than the prepayment's
floor. Tax-advantaged sweeps run at the start of the following year.

For a contractual annual cap, set the mortgage's `prepayment_privilege` with the first eligible
`anniversary` and `annual_limit_pct`. The cap resets on that anniversary each year. Set
`basis_amount` if the contract uses a different amount from the original mortgage, and `used` for
lump sums already paid in the opening contract year. A saved projection carries forward the cap's
basis and usage. Use the lump-sum cap with `prepay_mortgage` events and enter regular principal in
the mortgage's scheduled payment.

A `renew_mortgage` event keeps the same cap and usage by default. New `prepayment_privilege` terms
start at zero usage and use the balance immediately before renewal as their default basis. Pass
`prepayment_privilege: uncapped` to end the cap at renewal. A refinance starts a new loan and
clears the previous cap. It carries mortgage insurance if the old loan did (`pmi`) and the balance is over 80% of the
home's value; set the event's `pmi: true` when the old loan's had been cancelled, or `pmi: false` when the new lender pays it.

Use a `bridge_line` under `debts` for approved, short-term credit secured by an existing
home. Set the `home` id, `credit_limit`, and annual `rate_pct`. A `draw_bridge` event deposits
its `amount` in spendable bank cash. A `repay_bridge` event draws spendable cash above `cash_floor`
and carries any gap as `shortfall_debt` due with the next month's bills. Both events require an
explicit calendar date and follow the current owner of the line. Interest accrues using actual
days divided by 365 according to `interest_mode`: `"simple"` (the default) accrues on drawn
principal only, `"compound_monthly"` capitalizes unpaid interest at each calendar month end (not
on draw-date anniversaries), and `"monthly_interest"` bills accrued interest monthly through the
household payment waterfall while keeping principal flat. Outstanding interest counts toward
liabilities, and the approved limit applies to drawn principal plus any capitalized interest. A
sale of the collateral clears the bridge through the sale date before depositing the net proceeds.
Set `maturity` to the date the lender must be repaid: everything owed is then paid from spendable cash,
any gap is carried like a `repay_bridge` event's, and the line closes. A bridge that is drawn with no
`maturity`, `repay_bridge` or sale of the home after the last draw gets a `bridge_without_repayment` warning.
An event that names an account or a job which another event of the same day adds fires after it: `contribute`,
`change_contribution`, `stop_contribution`, `reserve_cash`, `change_job`, a country's own events (`convert_to_roth`,
`convert_rrsp_to_rrif`, `hbp_withdrawal`, `fhsa_withdrawal`, `fhsa_transfer`), and the `add_account` event of a 401(k) or a
pension. So one month can open an account and contribute to it. For other same-day events that rely on one another, such as
the purchase and sale of a home, give them IDs that sort in the intended order.

To set cash aside for a later date, such as a deposit held for a closing, schedule `reserve_cash`
with the funding `bank` (an account the person owns), the `amount` and a `release_on` date in a
later month, at an explicit `at: {year, month, day}`. Cash already earmarked on the statement date
is an opening `cash_reserve` account with its `balance` and `release_on`. Earmarked cash counts in
net worth (the model frame reports it as Cash Reserve Balance, not Bank Balance), earns no interest
by default (set `interest_pct` to accrue taxable ordinary interest using actual days/365,
compounded at calendar month ends and booked through `release_on`), and is never drawn to pay
bills, even when the household has to borrow. On the release date it
returns to the bank before that day's other events, so a same-day closing can use it. The earmark
takes at most the bank's balance and the owner's cash after the year's unpaid tax; the
`cash_reserved` event records the requested and earmarked amounts. After the person's death the
bank's surviving owner funds it. The validator warns (`release_after_run`) when the release falls
after the run ends.

A home in `housing` is already owned. To buy one, even in the first month, use a `buy_home` event: the `home` with its
`mortgage`, the `down_payment` and the `closing_cost_pct`. The mortgage and the down payment add up to the price; without a
`down_payment` the household pays the price less the mortgage. The mortgage's first payment is in the month after the
purchase.

A U.S. loan that also pays its own fee (an FHA upfront premium, a VA funding fee, a USDA guarantee fee) is entered whole,
with the `down_payment` the buyer makes. What the two are above the price is taken as the fee, up to 3.3% of the rest of the
loan, with the warning `financed_fee`: accept it when the loan has the fee. The fee is a cost of the purchase, and mortgage
insurance on a U.S. return that itemizes: the FHA's (1.75% of the rest of the loan) is deducted over 84 months or the loan's
term, while the loan is owed, and the VA's and the USDA's in the year of the purchase, under the income limit of the monthly
premiums. The fee is told by its rate: a charge of the lender at the rate of a program (1%, say, is the USDA's) is taken as
insurance unless the mortgage has `upfront_insurance: 0`, and a charge at another rate is not deducted. Give what was paid at
once in cash, or for a loan made before the run, as the mortgage's `upfront_insurance`, with `upfront_insurance_kind:
guarantee_fee` for a fee of the VA or the USDA; a `refinance` event has both fields for its new loan. For a home in Canada,
enter the mortgage without the insurance premium, which the run adds to it.

In the year of a purchase or a sale, the U.S. return deducts the mortgage interest and the property tax of the months the
home was owned: the seller pays up to the month before the sale, the buyer from the month of the purchase. Points and other
closing costs are not deducted.

Spouses who file separately each pay their bills from their own money. The costs of a home, also of one that both own, are
bills of the spouse it is listed under. So all of the mortgage interest, the insurance premiums and the property tax are on
that spouse's return, within the limits of one separate return ($375,000 of debt). That is the law when one spouse pays them
([IRS Publication 504](https://www.irs.gov/publications/p504), Table 1). By law each deducts half when the money comes from
a joint bank account, or is community property. The model does not divide the costs then (nor community income), so the tax
on the two returns can be too high: with a mortgage of $750,000 at 6%, $12,000 of property tax and two salaries of $200,000,
by about $5,300 in 2026.

The U.S. return deducts mortgage interest on two homes at most, the main home and one other. **With more than two homes,
list the main one first** in `housing`, even when it has no mortgage: the first home is taken as the main one, and the other
is the one of the rest with the most interest.

- A couple's homes are in the order of the marriage's `spouses`: the first spouse's homes, then the other's. So list the main
  home under the first spouse. Spouses who file separately have the same two homes together, one each or both one spouse's.
- A home bought or inherited during the run comes after its owner's other homes. When the first home is sold, the next one
  is the main one from that month on. After a death, a surviving spouse's homes keep the couple's order.
- **A home bought within a year before or after the main home is sold takes its place** as the main one, from its purchase.
  Of several, the first one bought does, even if it was meant as a second home. In the months between a sale and a later
  purchase, the next home in the list is the main one. A home that is inherited takes no place.
- A home that the second spouse buys takes the place only when the first spouse has no other home. So have the first spouse
  buy it if they own a cabin, say. A household that starts between the sale and the purchase gives the month of the sale
  (`people[].main_home_sold_in`), as one saved then does.
- The deduction is still wrong when the main home is not the first one, when you live in an apartment you rent (the first
  home you own then counts as the main one), and for a home that is let, which has rules of its own.

When a home is sold, the U.S. return excludes up to $250,000 of the gain, or $500,000 for a couple (IRC §121), **for the main
home only**, the same first home. The gain on any other home is taxed.

- The home must have been owned, and been the main home, for two of the last five years. The first home at the start of the
  run counts as the main one since its purchase; without a `purchase_year` it passes.
- A gain on a home sold less than twelve months after its purchase is short-term, taxed like other income (§1222). A
  `purchase_year` without a month counts from January, here and for the two years above: a home bought in November 2024 needs
  `purchase_year: 2024-11`. An inherited home's gain is long-term from the start (§1223(9)): give a home inherited before the
  run `inherited_from: other`, or `late_spouse` when it was the late spouse's own. A loss on a home is not deducted.
- Once a gain was excluded, no other sale in the next two years has an exclusion.
- After the first home is sold, the next one needs two years as the main home. The gain is then divided by time: the part for
  the months it was a second home stays taxed. A second home without a `purchase_year` counts as bought when the run starts,
  so give the year. The home that takes the place of the main one, as above, counts as the main home from its purchase.
- A couple has $500,000 when both used the home for two years and neither had an exclusion in the last two. When only one of
  them did, it is $250,000. Two people who marry during the run each had a main home of their own until then. From the
  marriage on, the first spouse's first home is the main one of both.
- Spouses who file separately each have half of the gain on a home that both own (`joint`, as homes are unless you say
  otherwise) on their own return, and exclude up to $250,000 of it if they meet the tests themselves. The gain on a home with
  `joint: false` is all its owner's. The half of a non-resident alien is not taxed by the U.S. in the model; by law it is
  when the home is in the U.S. (§897). The money from the sale all goes to the owner the home is listed under, so the
  other needs money for the tax on a gain above the limit: a bank account with `joint: true` serves both.
- A surviving spouse keeps the couple's maximum for two years, and counts the time the home was the deceased's main one.
  For another heir, the two years start at the death.

This is wrong for someone who moves and keeps the first home: the home they left still counts as the main one, and the new
one never does, unless the old one is sold within a year. It is also wrong when you live in an apartment you rent and own a
home elsewhere, and for a home that was let, whose depreciation is taxed too. The smaller exclusion for a move after less
than two years because of work, health or an unforeseen event (§121(c)) is not modeled, so that gain is taxed in full.

From 2026 the premiums of a mortgage's `pmi` are deducted with the interest, on the same two homes, up to an income of
$109,000.

A mortgage from before December 16, 2017 keeps the $1,000,000 limit when it is refinanced, up to the balance it had. By law
that ends with the term of the original loan (IRC §163(h)(3)(F)(ii)(II)); the model lets it go on as long as the new loan,
so in those later years the deduction can be too large on a balance over $750,000.

A `buy_home` event can also size the purchase from bank cash with `cash_funding`: the `closing_costs`,
a `cash_floor` to keep in the bank, the `minimum_down_payment`, the `mortgage_limit`, and the new
loan's `rate_pct` (with `rate_compounding: semiannual` for a semiannual quote), `term_years`, and `pmi: false` or
`pmi_monthly` when the lender's quote says so.
The required down payment, the larger of the minimum and the price above the mortgage limit, can
use all bank cash above the costs and floor. `cash_pct` (100 by default) and `extra_down_payment` add
an optional share from cash left after the year's unpaid tax: a percent of that cash, not of the price. The mortgage covers the rest of the
price. When the bank can't cover the required down payment, the `closing_shortfall` event records
the gap and the purchase closes on the required down payment through the household payment
waterfall, so any amount no account covers becomes `shortfall_debt`. A purchase dated after the
buyer's death is skipped, and later events on that home skip too.

Two rules matter most. **Never invent a value**: a missing balance or rate is a question for the
person, or a labeled assumption, never a plausible-looking number. Behavioral inputs that
statements never show (raises, spending growth) are not "missing values": use the economy-linked
choice (`raise_pct: economy`, `growth_pct: economy`) and list it among the assumptions, rather than
the silent 0% core default. **Say what the engine would
otherwise assume**: people are immortal unless `mortality: stochastic` (or `fixed_age`), spending
and salaries don't grow unless given a rate or `economy`, rent rises 5% a year by default,
investments grow at the economy's 7% equity return, and a bank account without an `interest_pct` earns 3% (enter 0 for
a checking account that pays nothing). [constructor-cheatsheet.md](constructor-cheatsheet.md)
lists every silent default.

Something that already happened belongs in the starting state, not in an event: a past marriage is
a `relationships.marriages` entry, a past purchase is an owned home with its current mortgage
balance. Events dated before `start_year` are errors. (A marriage dated before the start year is
part of the starting state: it does not appear in the run's event list.)

The defaults that most often change a long-run answer, and that the validator warns about: a
child's configured cost bands added on top of spending, no health coverage between an early
retirement and Medicare (and no Medicare premiums), surplus cash left in a low-yield bank without a
`savings_policy`, and an SSA estimate without its earnings record. Fix each one, or keep it on purpose
by listing its code in `meta.accepted_warnings` (it then stops failing `--checks strict`; a misspelled code is an
error, and [docs/household-spec.md](household-spec.md) lists them all) and report it
as an assumption. `code@path` accepts one place's warning and leaves the others: the path as `life-model validate` shows it
(`fraction_percent@people[0].jobs[1].raise_pct`), or with ids, which stay right when a list changes
(`fraction_percent@people[alex].jobs[main].raise_pct`; an id counts before a number, and a saved household has the ids). A
path that leads nowhere is itself a warning (`unmatched_accepted_warning`). An error cannot be accepted.

### Starting in the middle of a year

A household can start in any month (`meta.start`). Its first year is a whole one when it says what the months before had: the
year-to-date column of a pay stub, a W-2 of a job that has ended, what went into an IRA or came out of it. These are in
`year_to_date` blocks on the person, their jobs and their accounts. The year's return, the limits, the required minimum
distributions and the balance settled in April then come out as if the run had begun in January. This couple starts in July
2026:

```yaml
# A household that starts in July
meta:
  name: From a pay stub and statements
  start_year: 2026
  start: 2026-07
  end_year: 2028
  default_state: CA
people:
  - id: john
    name: John
    birth: 1963-06
    age: 63
    retirement_age: 67
    spending: {amount_annual: 60000}
    jobs:
      - id: job
        company: Example Analytics
        salary_annual: 120000
        raise_pct: 3
        payroll: {withholding: w4_default, health_premium_monthly: 200}
        year_to_date:                 # the pay stub's year-to-date column
          gross_pay: 60000
          items: {pretax: 6000, match: 1800, premiums: 1200}
    accounts:
      - {kind: bank, id: checking, balance: 33291, interest_pct: 2, primary: true}
      - kind: 401k
        id: plan
        job: job
        pretax_balance: 417790
        pretax_contrib_pct: 10
        match_tiers: [{match_pct: 50, up_to_pay_pct: 6}]
        growth_pct: 5
      - kind: traditional_ira
        id: ira
        balance: 64512
        growth_pct: 5
        year_to_date: {contributed: 3000}
    contribution_plans:
      - {account: ira, amount_annual: 6000}
    housing:
      - kind: home
        id: house
        purchase_price: 500000
        purchase_year: 2016
        current_value: 800000
        value_growth_pct: 3
        mortgage: {original_amount: 400000, rate_pct: 4, term_years: 30, origination: 2016-03}
        expenses: {property_tax_annual: 9000, insurance_annual: 2400}
    year_to_date:
      income:
        - {type: interest, amount: 444, item: checking}
      us:
        withheld:                     # from the same pay stub
          - employer: Example Analytics
            federal: 4156
            social_security: 3645.60
            medicare: 852.60
            state: 1141.08
  - id: jane
    name: Jane
    birth: 1951-03
    age: 75
    retirement_age: 65
    accounts:
      - {kind: bank, id: savings, balance: 100079, interest_pct: 3}
      - kind: traditional_ira
        id: jane_ira
        balance: 301579
        growth_pct: 5
        year_to_date: {opening_balance: 300000}   # the statement of December 31
    public_pensions:
      - {program: social_security, claim_age: 67, pia_override_monthly: 2000, fra_from_birth_year: true}
    year_to_date:
      income:
        - {type: interest, amount: 1372, item: savings}
        - {type: ss_benefit, received: 12960}
        - {type: pretax_distribution, source: rmd, amount: 5747, item: jane_ira}
relationships:
  marriages:
    - spouses: [john, jane]
```

What follows from these need not be given. John's wages come from the pay stub (the gross pay less `pretax` and the
`premiums`), and so do his deferrals toward the 402(g) limit. The $3,000 in his IRA is deducted, counts toward the limit, and
leaves $3,000 of the plan's $6,000 for the rest of the year. The mortgage interest and property tax of January to June come
from the loan's schedule and the year's tax. Jane's required minimum is figured from the opening balance, and what she has
withdrawn so far is the entry that names the IRA. The rest is paid by December.

Give more when it matters:

- Somebody without any income so far has `year_to_date: {}`. The validator warns of a person without a block
  (`year_to_date_missing`).
- A job that has ended is not in `jobs[]`. Its wages are an entry of `income` (`type: wages`, `amount` box 1, `payroll_wages` box 5),
  its taxes one of `us.withheld`, and its deferrals are added to `us.elective_deferrals`.
- An income entry without a `month` was paid evenly over the months before the start. Give the month (before the start's) for
  what was paid at once, when somebody moved this year or the earnings test of Social Security applies.
- Estimated tax paid so far is in `us.estimated_payments` by installment; the household's `estimated_payments` has those to come.
- A loan that was not paid on schedule, or a line of credit, says its `interest_paid` (and `balances` by month for a home loan
  above the debt limit). A home sold this year is an item of the person's `year_to_date.homes_sold`.
- A yearly premium, a gift, medical costs and college costs of the months before are on the policy, the gift,
  `healthcare` and the child.

The validator refuses blocks that contradict each other: taxes withheld from no pay or by a misspelled employer, more
deferred than was paid, an estimate or income of a month that the run simulates.

### Residence, citizenship and moves

`residency` lists where a person lives, in order: `{country: CC, <region field>: ...}` when the run starts, then
`{from: YYYY-MM, ...}` for each move. The region field is `state` for the U.S. (`{state: CA}` needs no country); another
country names its own. Without `residency` the person lives in `meta.default_state`. `citizenship` lists the person's citizenships (codes, or
`{country, from, kind: citizen | permanent_resident}`); without it a person is a citizen of their first residence
country, and the validator asks (`citizenship_unspecified`) once a household involves more than one country. Tax
systems tax by residence and citizenship, so state both for a household with a foreign tie.

A **move between countries** is either a `move` event (`{action: move, person, at, country, <region field>}`), which
moves the person and their spouse, or a dated `residency` entry, which moves that person alone. Both run the same
steps in that month: the old country's departure rules and the new one's arrival rules, contribution eligibility (a
planned contribution the person may no longer make stops), the health system, the spending budget (converted into
the new currency at that month's rate and growing with its inflation, or replaced by the event's `new_spending`
block), and jobs in the old country (they end, unless the job lists the new country in `remote_from`, when its pay is
converted into the bank's currency). `explain()` lists each step as an event. A move needs an exchange rate between
the two currencies and, for spending that follows inflation, the new currency's series: give them in the spec when
the config has none:

```yaml
economy:
  currencies: {CAD: {inflation_pct: 2.0}}   # the new currency's series
  fx: {pairs: {USD/CAD: {rate: 1.37}}}      # CAD per USD
```

Married spouses must live in the same country every month (`spouses_in_different_countries` is a known limitation
of the model, not a mistake in the spec): move them together with a `move` event. The tools built on U.S. law
(`reconcile`, the household goldens) refuse a household with any non-U.S. residence, citizenship or item.
[countries.md](countries.md) describes the rules in full.

### Student loans at a death

A federal student loan is discharged when the borrower dies (20 U.S.C. 1087), and nobody pays tax on it. A private loan
passes with the rest of the estate to whoever inherits, who goes on paying it; the model does the same with a loan
whose `loan_type` is not set. If the private lender's contract cancels the loan at death, the projection charges the heir
too much.

### Insurance and medical costs at a death

- **A policy on the person** (`health`, `disability`, `ltc`) ends when they die, and so do the benefits it was paying. The
  year's premium is not refunded for the months after the death.
- **A policy on property or liability** (`auto`, `home`, `renters`, `umbrella`, `flood`, `earthquake`) goes on for whoever
  inherits, at the same premium.
- **Marketplace coverage** (`marketplace`) can be a couple's, so it goes on for a surviving spouse at the same premium,
  though a plan for one costs less. It ends when the spouse has a health policy too, or when anybody else inherits. Give
  each spouse a policy of their own if that is what they have.
- **What the person paid for medical care** that year counts toward the itemized deduction on the return of the year: the
  joint return with a surviving spouse, or their final return. So do the final medical costs the estate pays (IRC §213(c)),
  unless the estate owes federal estate tax, which they lower already. The funeral is not deductible.

- **Life insurance on the person** counts in their estate for the federal estate tax, whoever gets it (IRC §2042), but what
  goes to a spouse is deducted. This matters only above the exemption ($15,000,000 in 2026). The model takes the insured
  to own the policy. For one that a trust or somebody else owns, which the law leaves out, the tax is too high.

### Recurring gifts at a death

- **A person's recurring gifts** (`giving`) end when they die, whether they go to a charity or, with
  `qualified_charity: false`, to anybody else. Whoever else inherits takes over none of them.
- **A surviving spouse goes on with them**, as the couple's giving, for the same amount. Unlike the living budget, no share
  of it can be set (`spending.survivor_pct` does not apply). To end or lower it at a death planned for a known year, give
  `end_year`, and a second gift of the lower amount with a `start_year`.
- **What was given that year before the death** counts on the return of the year: the joint return with a surviving spouse,
  or the person's own.
- **A gift above the year's limit** can still be deducted in the five years after it. After a joint return each spouse keeps
  their own part of what is left, by what each would have had left on a separate return (26 CFR §1.170A-10(d)(4)). The
  deceased's part can be used on the return of the year of the death, and ends with it.
- **A donor-advised fund** is not part of the estate: its money belongs to the charity that runs it. The model goes on
  with the fund, with whoever inherits as its adviser. If the fund's own rules end it or give it to a charity instead, only
  the `DAF Balance` and `Charity` columns differ. What was contributed that year before the death counts on the return of
  the year, like a gift.

### Home loans, property tax and student loans in the year of a death

- **Mortgage interest and property tax** are deducted by whoever paid them: what was paid before the death on the last
  return of the deceased, what is paid from the month of the death on the return of whoever inherits the home. A joint
  return for the year has both.
- **Student loan interest** is deducted only for the person who took out the loan. Whoever inherits a private loan goes on
  paying it, but does not deduct the interest, a surviving spouse included. (A co-signer could; the model does not know of
  one. In a household saved part way through a run, an inherited loan counts as the heir's own.)

### Losses and credits carried forward at a death

- **Capital losses and business losses** of earlier years stay with the spouse who had them. The deceased's can be used on the
  return of the year of the death, and end with it (Rev. Rul. 74-175). A surviving spouse goes on with their own.
- **The minimum tax credit** (Form 8801) works in the same way (*Vichich v. Commissioner*, 146 T.C. 163). When both spouses
  have incentive stock options, no rule says how to divide it. The model goes by the gain each had at exercise, and takes
  what a joint return uses from both in proportion.
- **The foreign tax credit** carried forward from a joint return goes to the first spouse on it, though the law divides it
  between the two (26 CFR §1.904-3). It matters only in a model with more than one country.

### Rent and dependents at a death

- **The rent** of the deceased (`kind: rental`) goes on for a surviving spouse, from the month of the death. For any other
  heir it ends: the last rent is that of the month before, as with the deceased's other bills. A lease may ask for a month
  or two more, which a `one_time_expense` of the heir can add.
- **If an heir lives there** (an unmarried partner, a grown child), set `kept_by_heir: true` on the rental. Whoever
  inherits then goes on paying, at every later death too. An `end_rental` event can end it.
- **A rental that was to start after the renter's death** (`start_rental`) does not start, not even for a surviving spouse.
  Add an event that names the spouse if they would rent it.
- **The support of a dependent** and the costs of a child pass to whoever inherits, and so does the claim of them as a
  dependent. That does not keep the home they lived in: the rent of the deceased ends beside a dependent child too, unless
  `kept_by_heir` is set.

### Events after a death

- **What the deceased were to do themselves** (spend, contribute, convert to a Roth account, buy a home, marry) is skipped.
- **An event on a home, a loan or a bank account** happens all the same, for whoever has it now. If the heir would not
  refinance, sell or pay it off, take the event out.
- **A move** takes the surviving spouse along.

### The last return of a household

When the last person dies, or one with nobody left in the household to inherit, their return for the year is figured at the
death, and the estate pays it (or takes the refund) before it leaves the books. The tax is in the year's `Taxes`.

- **Two spouses who die in one year** are on one joint return, unless they file separately.
- **The estate pays with what it holds**: cash first, then accounts, and last what a home is worth over its loans. First
  come the funeral and the final medical costs, then probate (the U.S. rules charge none; Ontario's Estate Administration
  Tax is one), then the tax, then other debts. Selling to pay is not taxed: what the
  person owned has its value at the death as its basis.
- **Life insurance** that names nobody who is still alive is paid to the estate too, so it can pay the funeral, the tax and
  the debts. It is not taxed as income.
- **What the estate cannot pay** is never paid. It still counts in `Taxes`, and an event says how much it was, but it is no
  unpaid bill of the household: it does not lower the success rate of a Monte Carlo run.
- **An account that names a beneficiary** is not part of the estate. It goes to that person, and none of it pays the
  funeral, the tax or the debts, though some states let creditors claim it when the estate is too small. In a household
  spec everybody alive is an heir, so this only matters in Python, for a beneficiary from another `Family`.
- **An HSA** left to nobody is income of the last return, without the 20% tax (IRC §223(f)(8)(B) and (f)(4)(B)).
- **Not modeled**: the income tax that an estate, or whoever takes from it, owes on 401(k)s, traditional IRAs and savings
  bond interest left to nobody, and federal estate tax when nobody inherits.
- **Outside the U.S.** a country whose pack has no rules for a death yet makes no last return: the year's `Taxes` are 0. For
  somebody taxed by two countries, that holds for both. [Canada](countries.md) has them.

### Accounts left to someone other than a spouse

A surviving spouse takes the 401(k)s, IRAs and HSAs over as their own. Anyone else (a child, a sibling, an unmarried
partner) receives them as follows. Whoever inherits the rest of the estate counts as if named on each account.

- **The rest of the year's required minimum** is paid to the heir in the month of the death, as the heir's income, if the
  owner died on or after April 1 of the year after they reached the start age. After an earlier death nothing more is due.
- **A 401(k) or IRA** then becomes an inherited account. Pre-tax money pays an even slice in each of the ten years after
  the death; Roth money is paid out, free of tax, by the end of the tenth. The household's bills can draw more at any time.
  The owner's after-tax money in their 401(k)s and traditional IRAs is one share of the whole (the heir moves the 401(k)s
  into an inherited IRA), so the same part of each payment is free of tax.
- **The deduction for estate tax** on inherited retirement money (IRC §691(c)) is not modeled: the heir of an estate that paid
  federal estate tax owes more income tax in the model than under the law.
- **An HSA** ends. Its value is the heir's ordinary income for the year of the death, without the 20% additional tax, and the
  money goes to their bank. The law subtracts the owner's own medical bills that the heir pays within a year; the model does
  not.

Every such heir gets the same ten years, which differs from the law in two cases:

- **Too little for a very old heir.** When the owner died at 81 or older and the heir is 82 or over in the year after the
  death, the even slice can be less than the minimum the law asks for that year. The model neither pays the difference nor shows
  the excise tax on it (25% of the shortfall, IRC §4974).
- **Too soon for an heir who may take longer.** The owner's minor child, a disabled or chronically ill heir, and an heir who is
  older than the owner or no more than ten years younger may spread the money over a longer time, often their life expectancy. The
  model taxes them sooner than the law requires. For an account that is already inherited when the run starts, a larger `years` on the
  `inherited_pretax` entry comes closer.

### Funds in a taxable account

`allocation_pct` on a brokerage account (`{equity: 60, bond: 40}`) describes **one balanced fund**. The account
returns to its target every December without a taxable gain, as inside such a fund, and a sale takes the
account's oldest lots, whatever they are invested in. The capital gain distributions that a real balanced
fund pays out, and that its holder is taxed on, are not modeled.

If the household holds **separate funds**, enter one account per fund, each at 100% of its asset class and
with its own lots:

```yaml
accounts:
  - kind: brokerage
    id: bond_fund
    allocation_pct: {bond: 100}
    lots:
      - {value: 400000, cost_basis: 390000, acquired_year: 2021, acquired_month: 6}
  - kind: brokerage
    id: stock_fund
    allocation_pct: {equity: 100}
    lots:
      - {value: 600000, cost_basis: 240000, acquired_year: 2012, acquired_month: 3}
```

Each fund's gains are then taxed from its own lots when it is sold. Nothing rebalances between the accounts, so
their shares drift apart with the markets, and there is no event that sells one fund to buy another. When
bills need a sale, the accounts are sold one after the other, in the alphabetical order of their `id`s: here all of
the bond fund goes first.

In a retirement account none of this matters: trades inside it are not taxed, so `allocation_pct` with several
asset classes is right.

## 2. Validate

```bash
life-model validate my-models/household.yaml
```

The validator prints every finding as `[error|warning] path: message Fix: ...` and exits 2 while
errors remain. Errors are things the builder refuses (a schema mismatch, an unknown state, an event
before the start year, a field the engine cannot simulate yet); warnings are likely mistakes (0%
spending growth, a percent typed as a fraction, an event after the end year, a field that another field
makes useless, such as a `death_age` without `mortality: fixed_age` or an `economy.paths` without
`mode: path`). Fix errors; fix each
warning or keep it on purpose and say so.

## 3. Run

```bash
life-model run my-models/household.yaml --seed 1 --out my-models/out
```

The run prints the key columns per year (income, taxes, spending, housing, bank balance, debt, net
worth) and a summary: final net worth, run totals, `shortfall_years` (years the household could not
pay its bills and carried the gap as debt) and `conservation_failures` (years where net worth moved
without a matching ledger flow, always checked in nominal dollars; this must be empty, and a
non-empty list is a model bug to report). It also reports the net-worth peak and the lowest cash
(overall and after everyone retires), in nominal and start-year dollars.
`my-models/out/result.json` holds everything: model and agent frames, every tax return, the
cash-flow ledger and the events ([outputs.md](outputs.md) documents every column). Add
`--real-terms` to compare years in start-year money, `--years N` to shorten the run.

## 4. Explain a year

```bash
life-model explain my-models/household.yaml --seed 1 --year 2035
```

The account of one year: income by source and person, investment growth, every bill by category,
how the bills were paid (cash on hand, then the household waterfall's brokerage sales and pre-tax
withdrawals, each with its cause), savings moves, each tax return line by line (income,
adjustments, AGI, deduction, taxable income, federal, state, payroll, marginal and effective rate),
an estate that nobody inherits, the change in net worth and the year's events. Explain the years where something happens:
retirement, a home purchase, college, the first required minimum distribution.

## 5. Compare a decision

```bash
life-model compare my-models/household.yaml --seed 1 --set 'people[john].retirement_age=58'
life-model compare my-models/household.yaml --seed 1 --change my-models/kitchen.yaml
```

Both runs use the same seed; the output is changed minus base for final net worth, total taxes,
each final balance, the number of shortfall years and each run's net-worth peak and lowest cash
(`--json` adds both runs' yearly rows). A change file is a JSON merge patch in YAML,
with `key+:` to append to a list and `people: {<id>: {...}}` to patch a list item by id:

```yaml
# my-models/kitchen.yaml
events+:
  - id: kitchen
    at: {year: 2030}
    person: jane
    action: one_time_expense
    amount: 40000
```

## 6. Measure risk

```bash
life-model montecarlo my-models/household.yaml --scenario stochastic --n 1000 --seed 1
life-model compare my-models/household.yaml --set 'people[john].retirement_age=58' \
    --scenario stochastic --montecarlo 500 --seed 1
```

The `stochastic` scenario draws correlated equity, bond and inflation rates every year; with
`mortality: stochastic` lifespans vary too. The success rate is the share of trials in which the
household never carried unpaid bills as new debt.

The mean return of the random runs is an average of single years, so the median trial grows by less than
the same figure does in a fixed run: about 5.8% a year for the packaged 7%. See
[Average return and growth](configuration.md#average-return-and-growth) for what to enter when your figure
is a long-run growth rate.

## 7. Reconcile against actuals

When the household has actual results for a simulated year (a filed tax return, W-2s, 1099s, a
paystub, year-end statements), write them into the spec's `actuals` block under that year (each tax form
an item of `documents`), by the form's own line and box numbers (or keep them in a separate file in `my-models/`), and run:

```bash
life-model reconcile my-models/h.yaml --year 2025                      # spec's actuals
life-model reconcile my-models/h.yaml --year 2025 --actuals my-models/2025-actuals.yaml
```

Describe the household as of January 1 of that year (`meta.start_year: 2025`; a `meta.start` later in
the year reconciles only the simulated months). Every line comes
back green, yellow or red with the likely cause of a difference: fix `input_difference` and
`missing_income_source` lines in the spec; `unmodeled_credit`/`unmodeled_deduction` lines are tax
features the engine lacks; `timing` lines (withholding, refund) mean the spec settles taxes as a December
lump: set `payroll.withholding` and `estimated_payments` (the validator suggests it); `missing_input` lines
need an input the spec does not take yet; `propagated` totals follow the line they name. See
[reconciliation.md](reconciliation.md) for the format and the tolerances.

## 8. Present the results

Lead with the answer, then state every assumption: the economy (fixed 3% inflation, 7% equity
unless a scenario says otherwise), growth rates, mortality, Social Security claiming ages, the
seed, nominal or real dollars, the validator warnings kept, and anything the engine cannot model
yet (fields marked *not yet supported* in the spec reference). It is a simulation, not financial
advice.

## Checklist for agents

The same workflow is packaged as an agent skill in
[agent-skills/model-household/SKILL.md](agent-skills/model-household/SKILL.md). A clone of this
repository already has it installed (`.github/skills/model-household` links to it, and
`.claude/skills` links to `.github/skills`); to use it in another project, copy it to that
project's `.claude/skills/model-household/SKILL.md`:

1. Gather facts from statements, not memory; record `meta.as_of`.
2. Never invent a balance, rate or date: ask, or label an assumption.
3. Start from a shipped example (`life-model examples --copy ...`) in `my-models/`.
4. Fill the spec in percents and stated periods; set mortality, growth (economy-linked when the
   statements are silent, listed as an assumption), state and filing status explicitly instead of
   relying on silent defaults. Spending is per person and adds up; children cost the configured
   bands on top of it; early retirees need health coverage before 65 and Medicare after.
5. `life-model validate` until there are no errors; decide on every warning (fix it, or list its code
   in `meta.accepted_warnings` and report it).
6. `life-model run --out my-models/out`; check `shortfall_years` and `conservation_failures`.
7. `life-model explain` the years that matter; `life-model compare` the decision; `montecarlo` with
   `--scenario stochastic` for risk.
8. Reconcile against actual documents when you have them (`life-model reconcile --year Y`); fix
   every red `input_difference` / `missing_income_source` line in the spec.
9. Present the answer with every assumption, default and limitation stated.
10. Keep real names, employers and balances out of tracked files, commit messages and prompts.
