# Upgrading

What to change in your code when a release moves, renames or removes something.

## Upgrading to 0.7.0

### Household specs are in format 2

Spec files from 0.6.0 and earlier must be migrated: `life-model migrate FILE --write` does it, keeping comments and
results. Each field is now on what it describes: public pensions are entries of `people[].public_pensions`, tax
elections (separate returns included) are in the household's `tax_elections` with the years they are in effect, a
business is one of the `jobs`, mortgage insurance is on the mortgage, and the `people[].us` and `people[].canada` blocks
are gone.
[Migrating household specs](migrating-specs.md) lists every move, and [Migrating Python code](migrating-python.md) the
Python and country-pack changes.

### Engine classes hold only their own terms

The terms of a health, disability or long-term care policy are on the policy's coverage (`HealthCoverage`,
`DisabilityCoverage`, `LongTermCareCoverage`), those of a business of one's own are on how its job pays
(`Job(pay=BusinessProfit(...))`), a debt's are on its interest, its repayment and the lien of the home that secures it
(`life_model.debt`), a stock purchase plan is a class of its own (`ESPP`), and what U.S. rules count about a
person is on their U.S. record. [Migrating Python code](migrating-python.md#classes-and-arguments) has the tables of
old and new names. Results are the same with one exception: a stock purchase plan that buys in January now pays that
year's price, where it paid the price of the January before.

### One residence timeline

`people[].residency` says where a person lives for the whole run: `[{state: CA}, {from: 2027-07, state: NY}]`. It
replaces the person's `state`, `country` and `province` fields and the `[YYYY-MM, state]` pairs, which `life-model
migrate` converts. Its entries are one spec model, `life_model.spec.schema.Residence` (`from`, `country` and each
country's region field), in place of a model per country. `Person(state=, country=, residency=)` in Python is unchanged.

- `schema.ResidenceEntry`, `USResidence` and `CAResidence` still name it, with a `DeprecationWarning`, for one release.
- A country the registry does not know, or a region given in another country's field (`country: CA` with `state:`), is
  now a validator finding with a fix (`unknown_country`, `wrong_region_field`), as it is for the `move` event, instead
  of a schema error.
- A finding about where a person lives has the path of the entry (`people[0].residency[0]`).
- An entry without a region is written without the field, instead of with a null one.
- A country pack drops `SpecFragment(residence=)`: its region field comes from `Country.region_field`, and
  `region_help` adds to the field's description.

### A home purchase is an event

What a purchase costs is on the `buy_home` event (`down_payment`, `closing_cost_pct`), and a home in `housing` is always
one that is already owned. `life-model migrate` moves the fields, and turns a home with `purchase: true` into a
`buy_home` event in the first month. In Python, `Home(purchase=HomePurchase(down_payment=...))` buys the home, and only
its owner, name and price can be given by position.

### Households in Ontario, Canada

A household that lives in Ontario can be simulated: `residency: [{country: CA, province: 'ON'}]`, with amounts in Canadian
dollars. In 0.6.0 every Canadian household was refused.

- **What works:** federal and Ontario income tax, payroll, CPP and OAS pensions, RRSPs, RRIFs, TFSAs, the First Home
  Savings Account, the Home Buyers' Plan, investments, homes, benefits for families, and what a death costs.
- **What is refused:** the other provinces, group and locked-in plans, healthcare costs, random ages at death, and
  moves between Canada and another country. The validator names what a household needs that is missing. [Canada](countries.md#canada) lists each feature, and what the finished ones leave out.
- **The Guaranteed Income Supplement is not paid.** A household whose income would give it is warned when it runs.
- **Give each child's costs.** Canada publishes none that fit the model's ages, so a child without them is refused.

How far the results have been checked differs by part, so compare them with your own return before you rely on them:

- **Income tax** has been compared with other tax calculators, which stop at 2025 or earlier. The rules were compared on the
  amounts of those years, and the amounts of 2026 and 2027 were checked against the published ones.
- **Tax withheld from pay** has been compared with the Canada Revenue Agency's payroll calculator.
- **Registered accounts, investments, homes and deaths** have been compared with other programs in part. The rest was
  checked against the official rules only.
- **OAS** and its recovery tax have been compared with other calculators on the amounts of 2022 to 2025.
- **The CPP retirement pension**, claimed at 65 on a record of earnings, has been compared with another calculator for 2022
  to 2026. That covers little of the enhanced part of the pension, which mostly rests on our own reading of the law; it
  gives the maximum pensions that are published. Early and late claims, survivor's pensions and the death benefit have
  not been compared.
- **The Canada Child Benefit, the Ontario Child Benefit and the GST/HST credit** have been compared with another calculator
  for July 2022 to June 2026, and with examples the Canada Revenue Agency prints for the year after. That calculator is out of
  date for the second and tests the third on another income, so those two rest mostly on the official rules.
- **The Ontario Trillium Benefit and the first-home plans** have not been compared with another calculator. Their tests
  are worked by hand from the official rules.

"Known problems in 0.7.0" below has three that meet some households in Ontario.

### Social Security amounts for 2027

The amounts SSA published in October 2026 replace projections: the 2025 average wage index ($72,800.33), the 3.6%
cost-of-living increase of December 2026, and 2027's wage base ($192,300), bend points ($1,340 and $8,077) and earnings
test amounts ($25,560 and $67,920). Results change for runs that reach 2027:

- Benefits already being paid in 2026 rise 3.6% for 2027, where they rose by the run's inflation (3% by default).
- Benefits of people who turn 60 in 2025 or later are up to about 0.6% lower, as wages grew less in 2025 than projected.
- Pay above $189,900 is taxed, and counts toward benefits, up to the higher wage base.

### IRS and Medicare amounts for 2027

The tax year 2027 has its published amounts, where they were projected from 2026: brackets, the standard deduction,
credits, withholding tables, contribution limits, the premium tax credit and Medicare premiums. The projections were
close, so most results that reach 2027 move little. What else changes:

- **Medicare Part D's base premium for 2026** was wrong: it is $38.99 a month, not $34.50. Everyone on Medicare pays about
  $54 more in 2026.
- **The estate tax exemption** follows inflation after 2026: $15,480,000 in 2027. It stayed at $15,000,000 in every year.
- **A scenario that sets a Medicare amount**, such as `healthcare.medicare.part_b_base_monthly_premium`, still sets it for
  every year of the run. To change one year only, set it under `healthcare.medicare.years`.
- **Code that reads the config's undated amounts**, such as `config.tax.federal.standard_deduction`, gets 2027's. For the
  amounts of a year, use `config.tax_year(2026)`.
- **Goldens and saved results** of your own that reach 2027 need to be made again.

The states' 2027 amounts are still projected from 2026.

### Cash earns 3% by default

A bank account without an `interest_pct`, and the `cash` part of an allocation, earn 3% a year where they earned
nothing: $100,000 pays $3,000 in the first year, taxed as interest, and grows to $242,726 in 30 years before tax. That is
the new default of `economy.cash_yield`, and of `economy.stochastic.cash_yield_mean` in Monte Carlo runs, where such cash
earned about 0.7%. Three-month Treasury bills averaged 3.4% from 1934 to November 2026.

- **A checking account that pays nothing needs `interest_pct: 0`** (`BankAccount(..., interest_pct=0)` in Python).
- An account that states its rate earns what it did.
- To have all such cash earn what it did before, in both kinds of run, add one line to the household spec:
  `economy: {cash_yield_pct: 0, stochastic: {cash_yield_mean_pct: 0}}`.
- The packaged `boom` scenario pays 5% on cash in 2027-2029 (it was 3%), to stay above the new default.

### Old import paths warn

The U.S. modules and names that moved in 0.6.0 raise a `DeprecationWarning` when they are imported by their old path,
such as `life_model.tax.federal` or `life_model.policies.RothConversionPolicy`. They still work, and will be removed in
the next minor release. The warning names the new path. [Migrating Python code](migrating-python.md#import-paths) lists them
all, with commands that find and rewrite them in your code. `life_model.FilingStatus` stays.

### Four ignored configuration keys are removed

`accounts.brokerage.default_growth_rate`, `accounts.bank.default_interest_rate`, `retirement.ira.default_growth_rate`
and `accounts.plan_529.default_growth_rate` had no effect in 0.6.0, and a configuration that sets one of them no longer
loads. Delete the line: results stay the same. Growth follows the economy or the account's own rate, and cash earns
`economy.cash_yield` or the account's own rate.

### The Solara dashboard is removed

The [web app](https://sw23.github.io/life-model/) replaces `dashboard/app.py`, with nothing to install.
`life_model.tools` no longer has a `dashboard` tool.

### Known problems in 0.7.0

- **A U.S. citizen or green-card holder in Canada** gets no U.S. credit for the Canadian tax, so both countries tax the same
  income. With a salary of C$300,000 in 2026 the model charges $41,388 of U.S. tax on top of C$113,216 of Canadian income tax,
  which is the larger of the two: with the credit, little or no U.S. tax would be left. The validator warns
  (`us_tax_without_credit`). The Canadian side is right.
- **A U.S. citizen in Canada whose accounts are all in Canadian dollars** has their U.S. tax in the ledger in U.S. dollars
  marked as Canadian ones. The bank pays the right amount, but the ledger does not add up, so a run with
  `--checks strict` stops with a `conservation` error. An account in U.S. dollars, even a small one, avoids it.
- **A December withdrawal in Canada that empties an account** and goes on to the next one can leave part of the year's tax
  unpaid. It becomes a debt that is paid in January. In an example with $43,000 of tax, $96 was left. The returns are right.

### Corrected rules in 0.7.0

- **A home bought at the start of a run** (`purchase: true`, now a `buy_home` event in the first month) is paid for from
  both spouses' accounts. It was bought before the spouse's accounts were set up, and could take the down payment from the
  buyer's retirement account, with tax and a penalty, while the spouse had cash.
- **Tax lots bought in the same year** are sold oldest first, by the month they were bought. A spec's lots of one year
  were sold lowest cost first, and `BrokerageAccount(lots=)` sold its lots in the order of the list. Of two $10,000 lots
  bought in February 2025 for $9,000 and in November 2025 for $6,000, a sale of $8,000 in June 2026 now has a long-term
  gain of $800; it had a short-term gain of $3,200. Lots of one month are sold in the order listed. A spec lot with
  `acquired_month` and no `acquired_year` is now taken as bought in that month of the start year; the month was ignored.
- **Earnings over the Social Security wage base** no longer count toward benefits. An `earnings_history` entry over its
  year's base counted in full, and `assumed_career_start_age` capped every year before 2022 at 2022's $147,000. Both now
  use each year's own base ($61,200 in 1995, $137,700 in 2020), so benefits of high earners are lower: by $1,036 a month
  at full retirement age for a career synthesized from a $300,000 salary. The validator warns of a year over its base
  (`ss_earnings_over_wage_base`). Runs that start in 2020 or 2021 also stop the 6.2% tax at those years' bases.
- **A worker's earnings over the Social Security earnings test** also take the benefit a spouse is paid on that record
  (`spousal_benefit: true`), as the law has it. The excess is charged to the two benefits together, month by month, and the
  months count again for both at full retirement age. With $100,000 of pay in 2024 and benefits from January of $1,508
  and, for the spouse, $704 a month, the spouse now loses that year's $8,448, and gets $826 a month in place of $768 in
  2030. With $40,000 of pay the couple loses the same $8,840 as before (cut to whole dollars), but over four months instead of six.
- **A death early in the year** gives a worker no credits for the quarters after it. A year's pay could count for four
  credits by March, and a survivor's benefit was paid on the record of a worker who was short of credits: $1,745 a month
  after the death of a 23-year-old with one year and three months of work, where nothing is due.
- **The age of 65 on a federal return** is the age at death for somebody who died in the year, and is reached on
  December 31 by a birth on January 1 (`birth_day: 1`). A widow(er) whose spouse died a few months short of 65 took the
  spouse's additional standard deduction ($1,650 in 2026) and senior deduction ($6,000); a person born on January 1, 1962 did not have theirs
  ($2,050 and $6,000) in 2026. The earned income credit without children also goes by the age at death.
- **Medicare for a birthday on the 1st of a month** (`birth_day: 1`) starts in the month before, and so do its premiums. An
  HSA takes contributions for a month less.
- **One spouse's capital loss in Pennsylvania** no longer lowers the other's gain, which the state does not allow on a
  joint return either. With a gain of $50,000 and a spouse's loss of $30,000 the tax is $921 higher.
- **State amounts for older filers** go by the age at death for somebody who died in the year. In Georgia the return of a
  person who died at 64 excluded up to $65,000 of retirement income in place of $35,000. A 65th birthday on January 1
  (67th in Michigan) counts for the year before in Arizona, California, Illinois, Indiana, Michigan, Missouri and
  Virginia, as it does on the federal return.
- **Long-term care premiums in the year of a death** are deductible up to the limit for the age at death: $1,860 in place
  of $4,960 in 2026 for somebody who died at 60, before the birthday. A surviving spouse's return takes the age of the one
  who was insured, not the survivor's.
- **Health, disability and long-term care insurance** ends when the insured person dies. The heir went on paying: $24,000
  over three years for a policy of $8,000, after a death in the first. The heir was also paid the benefits: $36,000 a year
  of a deceased spouse's disability claim. Marketplace coverage goes on for a surviving spouse who has no health policy.
- **Car, home and other property insurance** goes on for the heir at once. A younger heir paid nothing until the age at
  which the deceased's policy began, and nobody paid the premium of a January in which the owner died.
- **Medical costs in the year of a death** count toward the itemized deduction: what the person paid before it, and the
  final costs the estate pays, unless it owes estate tax. They were lost. With $120,000 of income, $50,000 a year of costs
  and a death in July, a couple's federal tax for 2026 is $1,700 in place of $8,204.
- **Recurring gifts** (`giving`) end when the giver dies and somebody other than a spouse inherits. The heir went on giving
  every year, and the gift of the year of the death was deducted on the heir's return, not on the deceased's. With $120,000
  of income, a gift of $40,000 and a death in July, a single person's last federal tax for 2026 is $11,718 in place of
  $16,393. A surviving spouse still goes on with the gifts; if the couple files separately, that year's gift is now on the
  return of the one who gave it.
- **A contribution to a donor-advised fund** in the year of the giver's death is deducted on the giver's own return, unless a
  spouse files jointly with them. The heir's return had it. With $120,000 of income, a contribution of $40,000 and a death
  in July, a single person's last federal tax for 2026 is $11,718 in place of $16,393. The fund's balance is no longer in the
  estate: $500,000 in a fund could cost the heir up to $200,000 of estate tax. The heir advises the fund, as before.
- **Charitable gifts above the yearly limit** are carried forward by the spouse whose they are. After a joint return one spouse
  had all of them, so a surviving spouse deducted $128,600 of a gift of $200,000 by the deceased in later years. The
  deceased's part now ends with the return of the year of the death, and each spouse keeps their own after a divorce.
- **Mortgage interest and property tax in the year of a death** are deducted by whoever paid them. An heir deducted all of the
  year's, and so did a surviving spouse who filed separately. With $120,000 of income, a mortgage of $600,000 at 6% and
  $12,000 of property tax, the last federal tax of somebody who dies in July 2026 is $15,165 in place of $16,393.
- **Mortgage interest and property tax in the year a home is sold or bought** are deducted for the months it was owned. The
  seller deducted nothing, and the buyer the whole year's property tax. With the same income, mortgage and property tax, the
  federal tax of somebody who sells in July 2026 is $15,165 in place of $16,393. A buyer in July deducts $6,000 of
  $12,000 of property tax.
- **The $750,000 limit on mortgage debt** is one for a joint return. Each spouse had their own. A couple with $300,000 of
  income and a mortgage of $700,000 at 6% each deducts $45,000 of interest in place of $82,472, and pays $40,636 of federal
  tax for 2026 in place of $32,000. Loans on two homes that a move puts one after the other no longer count together.
- **Mortgage insurance premiums** are deducted from 2026, as the law now allows, for those who itemize: 10% less for each
  $1,000, or part of it, of income over $100,000, so nothing above $109,000 (half of these amounts on a separate return).
  With an income of $90,000, a mortgage of $300,000 at 6%, a property tax of $12,000 and $200 a month of insurance, the
  federal tax for 2026 is $7,456 in place of $7,984. A return for an earlier year does not change.
- **Mortgage interest on more than two homes** is not deducted: the law allows the main home and one other. The main home is
  the first one listed in `housing`, with or without a mortgage, and the other is the one with the most interest. Somebody
  with mortgages of $200,000, $240,000 and $300,000 at 6%, in this order, deducts $29,454 in 2026 in place of $43,592. The
  property tax of every home still counts. A spec with more than two homes should list the main one first. The builder
  now keeps the order of a person's homes, which it sorted before, and so do the keys of homes without an `id`
  (`alex.housing[0]`).
- **The gain on a home sale is excluded for the main home only, and once in two years** (IRC §121). Every home sold had the
  whole exclusion. The main home is the first one listed in `housing`, as for the mortgage interest. A single person with
  a house and a cabin who sells the cabin with a gain of $240,000 in 2026, and has no other income, pays $27,688 of federal
  tax in place of nothing. A home bought within a year before or after the main home is sold takes its place, for the
  mortgage interest too. Without one, the next home becomes the main home: after two years its gain is excluded, except the
  part for the time before. A couple needs both spouses to have used the home for two years for the
  $500,000, so a sale soon after a marriage during the run has $250,000. One home sold after two years, and a move from one
  home to the next, are taxed as before. A spec with more than one home should list the main one first.
- **A home sold by spouses who file separately.** Each has half of the gain on a home that both own, and excludes up to
  $250,000 of it (26 CFR §1.121-2(a)(2)). The whole gain was on the return of the spouse the home is listed under, with one
  exclusion. A couple with a gain of $500,000 in 2026 and no other income owes nothing in place of $32,418. The gain on a home
  with `joint: false` stays on its owner's return. The same goes for somebody married to a non-resident alien, except that
  the model has no U.S. tax on the other half.
- **A home sold within a year of its purchase.** The gain is short-term, taxed like other income (IRC §1222). It was taxed at
  the lower rates for long-term gains. Somebody who buys a home in February 2026, sells it in November with a gain of
  $100,000 and has no other income pays $13,170 of federal tax in place of $5,168. The gain on an inherited home stays
  long-term however soon it is sold.
- **A mortgage from before December 16, 2017 that is refinanced** keeps the $1,000,000 limit for the months before the
  refinance. They went by the balance at the refinance, so a large payment before it, or a balance over $750,000, lowered the
  deduction. A loan of $1,100,000 from December 2016 at 6%, refinanced without cash in July 2026, deducts $56,068 of
  interest in place of $55,937.
- **A home loan that changes during the year.** The interest of each month is deducted for what was owed in that month. The
  loan as it was in December counted for the whole year. So a home equity line of $50,000 for improvements, paid off in six
  months, deducts its $839 of interest, where it deducted nothing. A draw or a refinance for cash late in the year no longer
  lowers the deduction for the months before it.
- **The property tax of a first year that starts mid-year** is that of the months simulated, like everything else on that
  return: $6,000 of $12,000 a year for a run that starts in July. All of the year's was deducted.
- **Capital losses carried forward** stay with the spouse whose they are for as long as they last. After a second joint return
  the first spouse on it had all of them. Of a loss of $50,000 in 2026 by somebody who dies in 2027, the surviving spouse
  could still deduct $44,000 from 2028 on. That is now nothing, and a survivor keeps all of their own.
- **The minimum tax credit** stays with the spouse whose incentive stock options it comes from. After a joint return the first
  spouse on it had all of it. Of a credit of $50,000 of somebody who dies in 2025, a surviving spouse with $200,000 of
  income could still use $8,160 in 2026. Their federal tax for that year is now $36,734 in place of $28,574, and a survivor
  keeps all of their own.
- **Life insurance paid to an heir** counts in the federal estate of the person who was insured. With an estate of
  $14,000,000 and a policy of $3,000,000 for a child, the estate tax is $800,000 in place of $0. What a spouse gets is
  deducted. Cash held outside a bank account counts too.
- **A household saved after a death** (`spec_from_model`) can be loaded again when an event still to come, a life insurance
  policy or a joint annuity names the person who died. It was refused as an "unknown person", or could not be saved. The
  events the rest of the run would skip are left out, and one on a home, a loan or a bank account names whoever has it now.
- **Events of somebody who has died** no longer change what the living have. A `convert_to_roth` with a `source` emptied the
  heir's IRA into the account of the deceased. A marriage dated after the death gave the survivor joint tax brackets: with
  $70,000 a year, $9,741 of federal tax for 2032 in place of $12,393. A `change_contribution` stopped the run. All are
  skipped now.
- **A joint annuity whose second person dies before the payments begin** pays for the owner's life alone. The run stopped with
  an error.
- **Shares in another currency given to charity**: what is above the yearly limit is carried forward in dollars. The gift
  was counted in its own currency, so of shares worth $100,000 in a currency at four to the dollar, $370,000 was carried in
  place of $70,000 (with an income of $100,000).
- **Student loan interest** is deducted only for the person who took out the loan. An heir or a surviving spouse who went on
  paying a private loan deducted up to $2,500 a year, and an heir also what the deceased had paid.
- **An `end_rental` event** ends a rental that passed to somebody else at a death, also when it names the person who died. The
  rent went on to the end of the run.
- **The rent of a renter who dies** ends at the death, unless a spouse survives them. Every heir went on paying it to the end
  of the run: with a rent of $1,000, $31,000 in the two and a half years after a death in June. To have an heir go on paying,
  as before, set `kept_by_heir: true` on the rental (`Apartment(kept_by_heir=True)`). A `start_rental` event dated after the
  renter's death is skipped, and so is an `end_rental` event for a rental that has ended.
- **The minimum tax credit with a foreign tax credit** compares the regular tax and the tentative minimum tax after the
  foreign tax credit against each. Before, a U.S. citizen abroad could seldom use the credit ($0 in place of $312.91 in our
  test), and got too much of one for a year with incentive stock options ($43,688 in place of $24,349). Only a country
  pack of your own reaches this, as Canada has no cross-border rules yet.
- **A loan behind or ahead of its schedule** can be saved part way through a run (`spec_from_model`) and loaded again. A
  student loan that had been deferred or was on an income-driven plan, and a loan paid off early, were refused, or came
  back owing a different amount. They are now written with `schedule: statement`, which may carry fewer
  `payments_made` than the months since `origination`.
- **Mortgage insurance after a refinance** is measured against the home's value when it was refinanced, not the purchase
  price. A home bought for $300,000 and worth $500,000, refinanced at $270,000, stops paying $112.50 a month; one that
  has lost value can start to pay it. For a loan refinanced before the run, enter the appraisal as the mortgage's new
  `appraised_value`.
- **A `pmi_monthly` premium** ends with the loan it was charged on. After a refinance the new loan's premium is the
  configured rate on its balance: $155.67 a month in place of $300 carried over from the old statement.
- **A pension's `cola_pct`** counts in its computed lump sum and in an `actuarial` survivor reduction. $24,000 a year from 65
  with a 2% increase is worth $320,170 at 5%; the lump sum was $270,119. A stated `lump_sum_amount` is unchanged.
- **An annuity with `payout_type: lump_sum`** passes the payments that are left to the heir at a death. They ended with the
  owner: of $100,000 paid out from 65, $79,854 was lost at a death at 70.
- **After-tax money in an annuity or a pension** that a death leaves unreturned is an itemized deduction on the last return
  (IRC §72(b)(3)). With $86,545 of it left, the last year's tax of $3,904 is now zero.
- **An annuity that was already paying** can say when: `payout_start: YYYY-MM`, the month of its first payment. The untaxed
  share then goes by the owner's age and the whole cost (`basis`) at that date, as the law has it (IRC §72(b)(1)), and what
  the earlier payments returned is taken off. A contract bought at 60 for $100,000 that pays $500 a month is 68.9% untaxed
  ten years later, with $58,678 left to return; without the date every payment is untaxed. Nothing changes without the date.
- **A `refinance` event's `pmi`** says whether the new loan carries mortgage insurance. Set it to `true` when the old
  loan's had been cancelled (`pmi: false`) and the new one needs it: $225 a month on $540,000 against a home worth $600,000.
  Without it the new loan is as the old one was, as before.
- **A pension's computed lump sum** is not cut by `survivor_reduction_pct`: it must be worth the benefit for one life
  (IRC §417(e)(3)). $24,000 a year from 65 at 5% is $270,119; with a 10% reduction it was $243,107.
- **An early retirement reduction of a pension that is already paying** goes by its `start_age`, not by the age at the start
  of the run: $24,000 reduced by 6% a year for a start at 60, five years early, is $16,800, where somebody of 70 was paid
  $24,000. When `benefit_annual` is what the pension pays now, leave the reduction out.
- **A pension that was already paying** can say when: `payout_start: YYYY-MM`, the month of its first payment, as for an
  annuity. The untaxed part of each payment then goes by the whole after-tax contribution (`employee_basis`) and the
  owner's age at that date, as the law has it (IRC §72(d)(1)(B)), and what the earlier payments recovered is taken off.
  With $62,400 of contributions and payments since 62, somebody of 70 has $240 a month untaxed and $39,360 left to
  recover; without the month it is $297 a month of the whole $62,400. The month also dates the start for the reductions, in
  place of `start_age`. Nothing changes without it, except that a household saved part way through a run (`spec_from_model`)
  now writes it for a pension with contributions that has started, so that the untaxed part stays the same when it is loaded.
- **A pension in a household saved part way through a run** (`spec_from_model`) pays the same after it is loaded. Its
  reductions were figured again at the later age, a formula benefit lost its cost-of-living increases, and a lump sum
  already paid was paid again.
- **A joint annuity with `survivor_pct: 0`** ends at its owner's death: the after-tax money it had not returned is deducted
  on the owner's last return. It was deducted on the joint annuitant's, years later.
- **What an annuity leaves to others** is in the gross estate (IRC §2039): a death benefit, the rest of a guarantee, a
  survivor's payments. It matters above the federal exemption. A $3,000,000 contract left to a child adds $1,200,000 of tax
  to an estate that has used it up. What goes to a spouse who is a citizen is deducted.
- **An heir's deduction for after-tax annuity money** that is more than the year's income is carried to later years as a net
  operating loss (IRC §72(b)(3)(C)). With $13,638 left over, an heir who earns $30,000 pays $154 in the next year in place
  of $770.
- **An heir's guaranteed annuity payments** are untaxed until the rest of the basis is back. They kept the annuitant's
  untaxed share, so part of the basis was often never returned: $2,172 of $3,600 in one case.
- **The Repayment Assistance Plan after a spouse's death** counts only the borrower's income. The first January's payment was
  still set from the couple's last joint return: $854 a month in place of $250 for a borrower who earns $60,000.
- **A federal student loan** is discharged when the borrower dies. The heir went on paying it. A private loan, or one with
  no `loan_type`, still passes to the heir.
- **A loan entered with its original amount, payment and `remaining_months`** but no balance starts at the balance those
  payments pay off. It started at the original amount: $300,000 in place of $279,163, with 300 payments of $1,798.65
  left at 6%.
- **A loan entered with its original amount, balance and `remaining_months`** (and no term, origination or
  `payments_made`) pays the balance off over the months remaining. The payment was figured from the original amount:
  $1,932.90 a month instead of $1,798.65 on $300,000 borrowed at 6%, with $279,163.07 left and 300 months to go. For a
  loan paid ahead of its schedule, give the term or `payment_monthly` as well to keep the contract's payment.
- **A loan's last scheduled payment** also takes a remainder smaller than another payment. A `payment_monthly` rounded
  down to the cent left one, paid a month after the loan's maturity: $14.58 on $400,000 at 7.125% over 40 years.
- **A new loan's first payment** is in the month after the loan is made, as documented. The mortgage of a `buy_home` event,
  and a loan whose `origination` is the run's first month, paid in that month already. $240,000 borrowed at 6% over 30
  years in March 2027 owes $237,806.20 at the end of the year, where it owed $237,556.31. PMI starts with the first
  payment. A mortgage renewal dated by counting payments from the purchase moves a month later.
- **A 401(k)'s required minimum distribution** counts the year's other pre-tax withdrawals from the plan, as a
  traditional IRA's already did. A retiree who takes a large withdrawal from a 401(k) no longer has the full minimum paid
  out, and taxed, on top of it. One who only draws for ordinary spending sees little change beyond less of it being
  reported as required.
- **A nonqualified stock option** is withheld on when it is exercised, like a vest, if the job has `payroll.withholding`:
  the federal 22% (37% past $1,000,000 a year), Social Security, Medicare and state tax. They come out of the proceeds or,
  when the shares are held, out of the shares. Nothing was withheld, so the tax came due in April. On a spread of $200,000
  beside a salary of $120,000 in Texas, $13,564 is due in April in place of $58,658. If the same is done the next year,
  that year's penalty for underpaying is $277 in place of $2,382. The law asks for no withholding on an incentive option,
  and there is still none.
- **State tax withheld from a stock vest** is at the marginal rate of the year's wages, as it was for a bonus. It was at the
  lowest bracket: $1,000 in place of $9,300 in California on a vest of $100,000 beside a salary of $120,000. The year's tax
  is the same; less of it is due in April.
- **A bond fund or an I bond in another currency** (`kind: fixed_income`) follows its own currency's bond return or
  inflation, not the reporting currency's: with bond returns of 3% in dollars and 6% in Canadian dollars, C$10,000 becomes
  C$10,600 in a year, not C$10,300. In a currency without a series (`economy.currencies`) the fund earns only its
  distribution yield and the I bond its fixed rate, and the validator says so (`missing_fixed_income_series`).
- **A bond fund** (`kind: fixed_income`) left at a death has its basis moved to its value. The heir was taxed on the gain of
  the owner's lifetime: a survivor who lives on a $400,000 fund bought for $100,000 paid $5,893 in the first two years. CDs,
  Treasuries and I bonds pass as before; the untaxed interest of an I bond stays taxable to the heir who cashes it.
- **What is sold or withdrawn in December for the year's taxes** counts the year's gains and losses and the losses carried
  forward, whichever account it comes from and in any withdrawal order. A single retiree who sold a bond fund at a loss
  ended the year with a debt of $6,370 and $750,000 still in the fund. A sale from a cash reserve could also deduct more
  than $3,000 of losses in a year.
- **A CD or an I bond cashed early to pay a bill** is cashed for enough to pay it after the interest it forfeits. It was
  cashed for the bill alone, so the forfeited interest was left unpaid: a household living on a $100,000 CD at 6% with a
  penalty of 12 months owed $120 after the first bill of $2,000, and every year counted as a shortfall, also in the
  success rate of a Monte Carlo run. Now $2,127.66 comes off the CD and nothing is owed.
- **An I bond cashed in parts** forfeits three months of interest on each part. What was left still counted the interest of
  the part already cashed: cashing 90% of a bond worth $102,000 at 4% and then the rest cost $1,909 instead of $1,005.
- **An I bond bought before the run** forfeits three months of interest from the first month, never more than its
  `accrued_interest`. In the first two months it lost only the interest of the months simulated: $331 in place of $988 on
  $100,000 at 4% cashed in January. The months before the run are estimated at the bond's rate. The `face` of an I bond
  includes those three months: TreasuryDirect leaves them out of the value it shows for a bond less than five years old,
  so add them.
- **The strict check that nothing is sold while there is cash** covers sales of CDs, bonds and bond funds too.
- **A `die` event with a `month`** happens in that month, and **a claim** (`claim_social_security`,
  `claim_public_pension`) starts in it. Both were moved to the person's birth month without a word: someone born in March
  who earns $120,000 and dies in November had $30,000 of wages in that year instead of $110,000. Without a month, both
  are still in the birth month.
- **401(k) distributions are on lines 5a and 5b** of the tax return, not with the IRAs on 4a and 4b:
  `ira_distributions_gross` and `ira_distributions_taxable` no longer hold them, and `pensions_and_annuities` does. The new
  `pensions_and_annuities_gross` is line 5a, the whole payments: $300,000 for a pension's lump sum of which $50,000 is the
  employee's own money, where line 5a showed $250,000. What an annuity pays at a death moved there from other income. No
  tax changes.
- **A lot or a holding dated after it enters the run** (`acquired_year`, `acquired_month`, `purchased`) is an error
  (`acquired_after_start`). It was accepted, and its gain was short-term until a year after that date.
- **The December sale for the year's taxes** counts a loss realized earlier in the year against the 3.8% tax on investment
  income. It sold too much, by 3.8% of the loss: $456 left in the bank after a loss of $12,000. Only incomes over the
  threshold of that tax ($200,000, or $250,000 for a couple) are affected.
- **Catch-up 401(k) deferrals** no longer use up the limit on all of a plan's contributions ($72,000 in 2026). At 52, with
  $32,500 deferred, an employer can add up to $47,500, where it was $39,500. The same holds for a solo 401(k).
- **After-tax 401(k) contributions** come after the deferrals and the employer match in that limit. A high percentage, or
  `max_out: true`, filled the limit early in the year: it cost part or all of the match (with `max_out: true`, $8,500 of a
  $12,000 match), and the total could pass the limit. Each contribution now leaves room for what is still to come.
- **An employer match** counts pay up to the year's limit ($360,000 in 2026). A 5% match on pay of $500,000 is $18,000,
  where it was as much as $24,500.
- **High earners' catch-up deferrals** go into the Roth part of the 401(k) from 2026, as the law now requires when the
  employer paid more than $150,000 the year before. At 55 that is $8,000 a year that is taxed now and not in retirement. The
  rule needs the year before, so it does not apply in a run's first year.
- **A phased-out IRA limit** that comes to an exact multiple of $10 is no longer rounded up by another $10.
- **A bank account without an `interest_pct`** earns the economy's cash yield, no more: $4,000 in a year on $100,000 at
  4%, where it earned $4,074.15, because the yield, an effective yearly rate, was compounded a second time. In a
  stochastic economy the account now also earns each month's own yield instead of the year's average. An `interest_pct`
  you state is still an APR.
- **A bank account in another currency** without an `interest_pct` earns its own currency's cash yield. It earned the
  reporting currency's: with yields of 4% in dollars and 2% in Canadian dollars, C$10,000 earned C$400 in a year and now
  earns C$200. A currency the economy has no series for (`economy.currencies`) pays nothing, and the validator says so
  (`missing_cash_yield`); add the series, or give the account its rate.
- **A correlation of exactly 1 or -1** in `economy.stochastic` is drawn as asked. It gave independent series, as did any
  three correlations that no series can have together. Such a set is now an error that names the values, the packaged
  ones you left in place included: with those, `equity_bond_correlation` can be from -0.9548 to 0.9948
  (`impossible_correlations`).
- **An autocorrelated series** (`economy.stochastic.autocorrelation`) has its full volatility from the first month. It
  started too calm: at 0.8, the first month of equity with 15% volatility varied by 2.60% instead of 4.33%.
- **Percentiles that are not whole numbers** keep their name: the 97.5th is the column `p97.5`, not `p97`, in
  `MonteCarloResult.percentiles`, `fan_chart` and `montecarlo_summary`. Asking for 99 and 99.9 returned one column, `p99`,
  with the figures of the 99.9th. Read `p2.5` where your code reads `p2`; whole numbers (`p10`) are named as before. The
  fan chart calls its line the median only when it is the 50th percentile.
- **Several traditional IRAs** share one required minimum distribution. Each still figures its own, but a withdrawal from
  one now counts toward the total of all, so splitting the money into several IRAs no longer changes what is paid out. A
  qualified charitable distribution larger than one IRA's minimum counts for the others too. A Roth conversion from one
  IRA first pays out what the total still lacks, not only that IRA's share. A 401(k)'s minimum stays its own.
- **Deferrals that the 415(c) limit has no room for** count as catch-up from age 50, as those above the 402(g) limit do.
  Someone of 52 who defers $24,500 and gets a large match, or makes after-tax contributions, can reach $80,000 in 2026; the
  model stopped at $72,000. Someone who must make their catch-up as Roth gets the room only for Roth deferrals.
- **Contributions to a 401(k)** are never more than the year's pay from that employer. On $60,000 of pay, half of it
  deferred, with a 5% match and after-tax contributions as high as possible, $62,000 went in; now $60,000 does.
- **A solo 401(k)** follows the IRS worksheet for the self-employed: the business adds at most half of what is left of the
  earnings after the deferral. Net earnings of $30,000 with a deferral of $24,500 allow $27,250 in total instead of $30,000.
- **Jobs with the same `company`** share one 415(c) limit ($72,000 in 2026, not that for each job), and the wages of all of
  them decide whether the catch-up must be Roth. After a promotion in the middle of a year, each job was tested alone.
- **An owner born before July 1949** had to start their minimum distributions by April 1 of the year after they turned
  70½. If one born in March 1949 dies in February 2022, the heir now receives the rest of that year's minimum.
- **`ira_distributions_gross`** on the tax return includes after-tax and Roth money, as line 4a of Form 1040 does. It
  showed only the taxable part, plus charitable distributions. No tax changes.
- **`explain`** lists what an inherited account pays out on its ten-year schedule, under "Savings moves".
- **An employer's pension** is no longer taxed by Illinois or Pennsylvania. Only withdrawals from accounts were exempt, so
  a retiree in Illinois with a $48,000 pension paid $2,235 in 2025, and pays nothing now.
- **Withdrawals before 59½** are taxed by Pennsylvania, and by Michigan even where the owner's birth year would allow its
  retirement subtraction. Someone of 50 who takes $30,000 from an IRA owes Pennsylvania $921, where they owed nothing.
  Pennsylvania leaves out a conversion to a Roth IRA; Michigan does not.
- **New Jersey's pension exclusion** goes by New Jersey income, which leaves out Social Security. A couple of 70 with
  $120,000 of pensions and $50,000 of Social Security lost the whole exclusion; their 2025 tax falls from $3,634 to $952.
  Between $100,000 and $150,000 of income the exclusion is now the state's share of the pensions, not the full cap, so
  the same couple without Social Security pays $952 instead of $224. Ohio's exemptions go by Ohio income in the same way.
- **New Jersey's exclusion for other income** is modeled. What pensions leave of the exclusion covers the other income of
  someone of 62 or over with at most $3,000 of wages and business income. A single person of 70 with $60,000 of interest,
  dividends and gains owed $1,712 in 2025, and owes nothing now.
- **Michigan's standard deduction from 67** is modeled: $20,000 ($40,000 on a joint return) against any income, less the
  exemptions for those born from 1953, where that is more than the retirement subtraction. A single worker of 68 with
  $60,000 of wages pays $1,700 instead of $2,304 in 2025. Those born before 1946 get the smaller deduction for
  investment income, and a couple's limits go by the older spouse.
- **A withdrawal sized in December** counts toward the state's retirement exclusion while it is sized. In Michigan it was
  sized as if the state taxed it, so a little more was withdrawn than the year needed.
- **Pay deferred into a 401(k)** is taxed by Pennsylvania, which allows no deduction for it, and is part of the pay its
  withholding is figured on. On $90,000 of pay with $20,000 deferred the tax was $614 too low.
- **Federal deductions a state does not allow** are added back to its income: a traditional IRA contribution, half of
  self-employment tax and a net capital loss in Pennsylvania, New Jersey and Massachusetts (which lets $2,000 of the loss
  offset interest and dividends), HSA contributions in California and New Jersey, the employer's too in California,
  and student loan interest in New Jersey. A sole proprietor with $60,000 of profit in Pennsylvania pays $130 more.
- **A sole proprietor's own retirement plan** is not deducted by Pennsylvania and Massachusetts, nor a SEP IRA by New
  Jersey, which does allow a solo 401(k). A SEP contribution of $11,152 lowered Pennsylvania's tax by $342.
- **Massachusetts** has the $6,800 exemption of a head of household, $1,000 for each dependent, $700 for each filer of 65
  or over, and the deduction of up to $2,000 a person of Social Security and Medicare tax. A head of household with two
  children and $60,000 of wages pays $2,460 instead of $2,780. Short-term gains are taxed at 8.5%, not 5%, and the
  exemptions on a separate return no longer reach interest, dividends and gains.
- **Missouri** taxes qualified dividends, which were left out together with capital gains: $564 on $12,000. Its standard
  deduction has the federal addition at 65, worth $94 to a single filer.
- **Arizona** leaves out a quarter of a long-term gain, and subtracts the federal deduction for seniors: $250 less tax on
  a gain of $40,000, and $150 less for someone of 67 with $60,000 of wages.
- **Withdrawals from an HSA that are not for medical costs** are no longer retirement income to a state. Illinois and
  Pennsylvania tax them at any age ($990 and $614 on $20,000), and the retirement exclusions of Georgia, Maryland,
  Michigan and Missouri do not cover them. The same goes for an heir's income from an HSA. California and New Jersey,
  which allow no deduction for the contributions, do not tax them.
- **Michigan's retirement subtraction** leaves out accounts inherited from someone other than a spouse. An heir of 64 who
  receives $40,000 a year pays $1,449 in 2026, where they paid nothing.
- **Capital losses of earlier years** no longer lower the gains Pennsylvania and New Jersey tax: neither state lets a loss
  be carried to another year. On $30,000 of gains Pennsylvania's tax was $921 too low.
- **Massachusetts withholding** counts the deduction of up to $2,000 of Social Security and Medicare tax, so $100 a year
  that came back in April is no longer withheld.
- **Illinois** has its exemption for each dependent, and $1,000 for each filer of 65 or over: a couple with three
  children pays $423 less. It taxes municipal interest, $446 on $9,000.
- **A qualifying surviving spouse** no longer gets a couple's state amounts in Arizona, Georgia, Illinois, Massachusetts,
  Michigan, Missouri, New Jersey and Virginia. With one child and $90,000 of wages, Georgia's tax rises from $3,218 to
  $3,841. In California they get both personal exemption credits.
- **A specified service business** (`sstb: true` on a self-employed job: health, law, accounting, consulting and the
  like) loses its qualified business income deduction as taxable income passes the year's threshold ($201,750, or
  $403,500 on a joint return, in 2026), and gets none of it, nor the $400 minimum, above the range. The flag was
  accepted but ignored, so these owners' tax was too low. On a return with several businesses, each is counted by its
  own kind.
- **A student loan on the Repayment Assistance Plan** has a full first-year payment when the run has no earlier return
  to read. The plan measured one month's income as if it were the year's, so most borrowers paid the $10 monthly
  minimum until the first return was filed. It now uses a year's income at the current rate: regular pay and pensions for
  twelve months, and a bonus, stock vest or other one-time income once.
- **Several loans on the Repayment Assistance Plan** share one payment. Each loan was charged the borrower's whole
  payment, so two loans at an income of $60,000 took $500 a month where the plan asks $250. The dependent credit, the $10
  minimum and the $50 principal match are also given once. The payment covers the interest on every loan first, then
  principal by balance. Forgiveness still counts each loan's own payments.
- **Spouses with federal student loans who file jointly** each pay their share of the couple's Repayment Assistance Plan
  payment, by what each owes on federal loans (on any plan). Each paid all of it: with equal debts and an income of
  $105,000, $875 a month instead of $437.50.
- **Dependents under the Repayment Assistance Plan** are those on the return the payment is figured from: a child entered
  under either spouse of a joint return, a child of 18, a student and a supported parent count too. Each takes $50 a month
  off. Only the borrower's own children under 18 did.
- **An income less than a dollar above a step of the Repayment Assistance Plan** pays the higher percent: $20,000.50 pays
  2%, $400 a year, not 1%.
- **Extra principal on the Repayment Assistance Plan** (`extra_principal_monthly`) is paid. It was ignored: $30,000 at 6%
  with an income of $84,000 and $400 extra pays $960 a month, not $560. The extra goes to the interest due first, then to
  principal, and lowers the government's principal match.
- **Deductions after a mid-year start.** The full year's income that programs read for a first return on part of a year
  allows the deductions for student loan interest and an IRA that a full year's pay allows. It kept those of the shorter
  return, which shows less pay: with $140,000 a year from July and a $160,000 loan, the Repayment Assistance Plan
  payment of the second year is $1,166.67 a month, not $1,145.83. Medicare surcharges, the marketplace's estimate, the
  529 plan's reserve and the `safe_harbor` estimated tax change the same way.
- **The untaxed share of an annuity for one life** is worked out with the Treasury's tables (Treas. Reg. §1.72-9). The
  expected payments left out about half a year and came from the life table that sets the payout. For a man of 65 who
  pays $100,000 at 5%, 56.3% of each payment is untaxed, not 63.9%: $3,885 of the first year is taxed, not $3,208. A
  period certain lowers the share more. A stated `exclusion_pct` is kept, and joint contracts are
  [as before](countries.md#health-mortality-death-and-property).
- **An annuity paid out over the life expectancy** (`payout_type: lump_sum`) counts half a year for the year of death, as the
  published life expectancies do. $100,000 at 5% pays a man of 65 $691 for 218 months, not $704 for 212.
- **Medicare surcharges and the marketplace's `advance_monthly: estimate`** also use a year's income at the current rate
  in a run's first year. Before, a high earner on Medicare paid the base premium that year, and a marketplace plan got no advance credit. A 529 plan
  no longer keeps tuition back that year for an education credit the household earns too much to claim.
- **Medicare surcharges after a death or a marriage** use the filing status of the tax return they are based on, the one
  of two years before. A widow(er)'s first two years were charged on the couple's joint income with the single
  thresholds: with $150,000 a year, $6,085 in place of $3,023 in 2029 for a death in 2028. A newly married couple keeps
  the single thresholds for two years. Asking Social Security to use a later year's income is not modeled.
- **The Medicare surcharge table** has the published 2026 amounts (four were up to 16 cents a month off). The highest
  tier starts at exactly $500,000 ($750,000 on a joint return), and that threshold stays the same until 2028. The other
  thresholds of later years are rounded to $1,000.
- **Required minimum distributions with a spouse more than ten years younger** use the IRS joint life table when the
  spouse would inherit the account. An owner of 75 with a spouse of 60 and $1,000,000 must take $35,336, not $40,650.
- **Required minimum distributions in 2022** start at 72, the age in force for those born in 1950. A run that starts in
  2022 paid them nothing that year: with $1,000,000 it now pays $36,496.
- **A run that starts mid-year** files its first return on part of a year. Medicare, the marketplace, the Repayment
  Assistance Plan and the 529 plan read that return as a full year's income, where they took the part for the whole. The
  return, its tax and `agi_history` do not change.
- **Deductions and credits in the estimated tax after a mid-year start.** The second year's `safe_harbor` payments go by a
  full year of mortgage interest, mortgage insurance, property tax, medical, care and college costs and marketplace
  premiums. They had a full year's income and only the first year's months of these costs, so they were too high for whoever
  itemizes or has such a credit. In a state without income tax, with a business profit of $200,000 from July, a mortgage of
  $500,000 at 6% and $10,000 of property tax, the second year pays $53,742 of estimated tax, not $57,955. For a business
  whose full year's profit is over the Social Security wage base, the deduction for half the self-employment tax is that
  of a full year too, and the payments are a little higher. The return itself does not change.
- **Estimated tax of a household saved during a run** (`spec_from_model`) goes by the tax of its last return. The saved
  household kept the `prior_year_tax` of the year before the run: with $10,000 given and a tax of $37,608 since, the
  first year after loading paid $10,000 of estimated tax.
- **Deductions and credits in the `current_year` estimated tax.** The projection of the year's tax puts mortgage interest,
  mortgage insurance, medical, care and college costs, student loan interest and marketplace premiums on a full year, as it
  does the income, and takes the deduction for half the self-employment tax. April, June and September paid too much, and
  January the rest, for whoever itemizes or has such a credit, and a little too much for every business. In a state without
  income tax, with a business profit of $200,000, a mortgage of $500,000 at 6% and $10,000 of property tax, the
  installments were $12,572, $12,141, $11,390 and $7,883; now each is about $10,997. The return does not change. A credit
  larger than expected could make the payments for the year too high: with $12,000 of marketplace premiums and a profit of
  $50,000 they came to $3,244, not $2,074. Contribution plans hold back a little less cash for the year's tax too.
- **Amounts of a household saved during a run** (`spec_from_model`) are in the money of the year it is saved in. Several were
  written as given for the first year, without the growth since: the costs of children and dependents,
  `medical_costs_annual`, insurance premiums (with a marketplace plan's benchmark premium, the benefit of a long-term care
  policy with an inflation rider and what is left of its lifetime maximum), refresher grants, a statement's Social
  Security benefit and a stochastic exchange rate. After five years at 3% inflation, a child's costs of $8,000 a year are
  written as $9,274, and a benefit of $2,000 a month from the statement pays $24,396 a year after loading, not $20,796. A
  gift made every few years keeps its years. For Canada, the CPP entry has what the pension pays by then, or the statement's
  estimate or the record of earnings up to then, a survivor's pension that began in the run is kept, and so are CPP and OAS
  claims made by an event. The run itself does not change.
- **Estimated tax after a mid-year start.** The `safe_harbor` policy pays a full year's tax in the second year, where it
  paid the tax of the first, shorter return. In the first year, `safe_harbor` pays the share of `prior_year_tax` for the
  months simulated, both policies spread the year over the installments due from the start on, and the underpayment
  penalty no longer counts installments due before it.
- **Federal income tax withheld in 2022 and 2023.** A job with a withholding policy has federal income tax withheld in runs
  that start before 2024, where nothing was withheld and the whole tax fell due the next April. On a salary of $100,000,
  a single filer has $14,768 withheld in 2022. Years before 2022 use the tables of 2022.
- **A bonus of more than $500,000** is withheld on at 22% up to $1,000,000 of the year's bonuses and stock vests. It was
  counted twice toward the $1,000,000, so $266,000 was withheld on a bonus of $800,000 in place of $176,000.
- **Two jobs at one company** in a year, one after the other or together, share one Social Security wage base, and one
  $200,000 and $1,000,000 threshold for the Additional Medicare Tax and bonuses. On $300,000 from two jobs, $11,439 of
  Social Security tax is withheld in place of $18,600. Two companies still withhold up to the wage base each, and the
  return credits the excess. Jobs are at one company when their `company` is the same name.
- **A bonus or stock vest from an employer that withheld no income tax from the salary**, this year or last, is withheld on
  together with the month's salary, as the law requires, not at 22%. On a $5,000 bonus with a $15,000 salary, $639 is
  withheld in place of $1,100. A run's first year goes by that year alone.
- **Withholding on a stock vest** no longer takes the monthly extra amount of a Form W-4 or a fixed `amount_monthly` a
  second time in January, and no longer changes the Social Security and Medicare tax of the paycheck before it. With a
  salary of $120,000 and a vest of $200,000, $11,439 of Social Security tax is withheld in place of $10,819.
- **Required minimum distributions after a mid-year start** are those of the months simulated. The monthly payments do not
  change, but a December Roth conversion no longer pays out the earlier months' share first, and strict checks no longer
  report the first year as short.
- **The medical deduction** counts costs above 7.5% of the return's adjusted gross income. The floor was 7.5% of the
  ordinary income of the spouse who paid, so it left out the other spouse's income, qualified dividends and long-term
  gains, and the deduction was too large: $30,000 in place of $23,105 for a single retiree with $30,000 of costs and
  $91,938 of income, nearly all dividends. A withdrawal or a sale is sized with the same floor.
- **A separate return's cap on state and local taxes** is half of what the income phase-down leaves of the full cap.
  The phase-down came off half the cap, so it fell twice as fast: with $300,000 of income in 2025 the cap was $5,000 in
  place of $12,500.
- **A separate return deducts up to $1,500 of net capital loss** a year against other income, not $3,000. The rest carries
  forward, so a $30,000 loss leaves $28,500 for later years where it left $27,000. State tax follows where the state
  starts from federal income.
- **The net investment income tax** counts the net capital loss that the return deducts: a high earner with $20,000 of
  interest and a large loss pays it on $17,000, $646 in place of $760. On a joint return, one spouse's loss now also
  lowers the other's investment income.
- **Long-term gains and qualified dividends** are never taxed above the ordinary rates. The 15% rate starts a little
  below the end of the 12% bracket, so gains between the two paid up to $57 too much on a joint return in 2026.
- **The alternative minimum tax** follows Form 6251 in three more places:
  - a separate return's income for this tax goes up by as much as the exemption once the exemption has phased out, which
    adds up to $19,628 of tax in 2026;
  - gains and dividends that the deductions absorbed on the regular return keep their 0%, 15% and 20% rates, where they
    were taxed at 26% or 28%;
  - an advance premium tax credit repaid counts as regular tax, for the minimum tax credit too. A household that owed the
    alternative minimum tax paid it twice: $67,301 of that tax in place of $63,151 after repaying $4,150.
- **A return takes the deduction, standard or itemized, that gives the lowest total tax**, where it took the larger one.
  The alternative minimum tax adds back the standard deduction and state and local taxes, but not mortgage interest or
  gifts, so the smaller deduction can be the better one (§63(e)). With $200,000 of wages, a $300,000 option exercise and
  $12,000 of gifts in 2024, itemizing under the $14,600 standard deduction lowers the tax from $111,352 to $107,992.
  - When both give the same tax, the return still takes the larger one, so other returns do not change.
  - Spouses who file separately take the same kind, the one that lowers their two returns together.
  - `TaxReturn.deduction_choice_saving` and `explain` say what the smaller deduction saves.
- **The premium tax credit under the poverty line** is allowed when part of it was paid in advance. A household whose
  income ended the year below 100% of the line lost the whole credit and repaid the advance: with $13,000 of income in
  2026 and $600 a month in advance, it now gets $1,200 where it owed $7,200. Without an advance there is still no credit.
- **The premium tax credit** is no longer $1 too high when the household's contribution ends in exactly 50 cents: with
  $17,000 of income in 2027 the contribution is $366 (2.15% is $365.50), not $365. An income of exactly a whole percent of
  the poverty line, such as $33,037.20 (207%), is no longer taken as one percent less.
- **The saver's credit** counts contributions less the distributions that Form 8880 lists. Pensions, Roth withdrawals and
  other untaxed withdrawals now reduce it: a worker of 62 who defers $900 and draws a $6,000 pension gets nothing in place
  of $450. Roth conversions and inherited accounts no longer do: converting $1,500 leaves a $575 credit where it left
  nothing. A withdrawal that pays the year's tax is sized with the credit it takes away, where the difference was left
  as debt.
- **The student loan interest deduction** no longer lowers the taxable part of Social Security: $8,648 of the benefits is
  taxed in place of $6,523 for a single retiree with a $24,000 pension, $29,760 of benefits and the full $2,500 deduction.
- **A capital loss** lowers the income that phases out the student loan interest deduction, the traditional IRA deduction
  and the Roth IRA limit by at most the $3,000 the return deducts, not by the whole loss: with $93,000 of pay and a
  $30,000 loss in 2025, $1,667.50 of student loan interest is deducted in place of $2,500. A loss carried from earlier
  years now counts too.
- **The child and dependent care credit** counts up to $6,000 of costs with two children under 13, even when only one
  of them had costs: $1,200 in place of $600 for $6,000 of care at the 20% rate.
- **The credit for the elderly** (Schedule R) is new, for people of 65 and over with a low income and little or no Social
  Security: a single retiree of 70 with a $17,000 pension owes $7.50 for 2024 in place of $45. From 2025 the larger
  deductions for people of 65 leave almost no one who can use it. The same credit for people under 65 with a permanent
  disability is not modeled.
- **A home's cost basis** moves to its value when its owner dies, as an account's does, up or down. It kept the price the
  deceased had paid, so the survivor or heir was taxed on gains from before the death. A married person's home is taken as
  both spouses': half of its basis moves at the first death, whichever spouse dies, and all of it in a community property
  state. A widow(er) in North Carolina who sells a $1,200,000 house bought for $200,000 after three years owes $16,560 in
  place of $118,852. Set `joint: false` for a home that one spouse owns alone, and `community_property` where the state the
  couple lived in does not tell. An heir other than the spouse counts as the owner from the death, so a sale within two
  years gets no exclusion.
- **A surviving spouse who sells the home within two years of the death** may exclude $500,000 of gain, as the couple could,
  in place of $250,000. For a death before the run, give its `month` in `relationships.widowed`; without it the two years
  count from January.
- **A joint brokerage account in a community property state** (Arizona, California, Idaho, Louisiana, Nevada, New Mexico,
  Texas, Washington, Wisconsin) has its whole basis moved to its value at the first death, not half. A couple in Texas with
  $1,000,000 of shares bought for $200,000 leaves the survivor no gain in place of $400,000, on which selling cost $57,460.
  It goes by where the couple lived at the start of the run or when the account was opened. Set
  `community_property: false` for property that is not, and `true` for a couple who chose it in another state. An account in
  one name is still taken as that person's separate property.
- **A business loss** now lowers later years' tax. What the year's wages and other business income do not absorb is a net
  operating loss, deducted from up to 80% of each later year's taxable income (Schedule 1 line 8a) until it is used up;
  before, it was lost at the year end. A loss also reduces the income that later years' qualified business income
  deduction is figured on, even when wages absorbed the loss itself, so those owners can owe a little more. State tax
  follows the federal income, and the limit on a very large loss in the year it happens (§461(l)) is not modeled.
- **An annuity with a yearly increase** (`cola_pct`) starts lower than a level one when life-model works out the payout. The
  increase was free: $200,000 at 65 and 3% started at $1,118 a month with or without it. With a 3% increase it now starts
  at $816 for a woman. The untaxed share of each payment counts the increases too, also for a contract that already pays.
  A stated `payout_monthly` does not change.
- **Annuity payouts** are worked out with the interest the contract earns and the life table's yearly chance of dying. Each
  was turned into a monthly rate in a different way. The $1,118 above is now $1,122 without an increase; at 95 the payout
  rises from $4,990 to $5,537. A pension's computed lump sum and `survivor_reduction_pct: actuarial` use the same prices.
- **A life annuity pays for life.** One that starts paying during a run stopped when its premium and interest were used up:
  the $1,122 a month above ended after 235 payments, at age 84. It is now paid until the annuitant dies, with a period
  certain at least for the guaranteed years, and with a joint annuitant until both have died. Payments after the basis is
  recovered are taxed in full. Such a contract cannot be cashed in, so its value leaves net worth and `Annuity Balance`
  when the payments start, as a `premium` paid to the insurer: net worth is $200,000 lower in this example, and cash is
  the same until the payments would have stopped. The payments are `benefit` income in the ledger, not withdrawals. This is
  how a contract entered with `in_payout: true` already worked. `payout_type: lump_sum`, which pays over the life
  expectancy, keeps its balance until it is paid out; entered with `in_payout` it now ends too, after `payments_left` months.
  A household saved part way through a run keeps an annuity that is paying (it was lost), with the new optional fields
  `payments_left`, `annuitant_deceased` and `exclusion_pct`.
- **An inherited 401(k) or IRA pays the bills.** An heir other than the spouse who needed more than the yearly slice of
  inherited pre-tax money borrowed at 18% instead: with $500,000 inherited and $80,000 a year of spending, $240,485 of debt after
  five years. The bills now draw on the inherited account, before the household's own 401(k)s and IRAs. The money is
  ordinary income without the 10% penalty at any age, and the later slices are smaller.
- **An inherited Roth account stays apart.** A Roth IRA, or the Roth part of a 401(k), left to someone other than the spouse
  became the heir's own account: it was never emptied, and an heir of 48 who drew $200,000 of $500,000 paid $23,170 of tax and
  penalty. It is now an `InheritedRothAccount`: free of tax and penalty, there for the bills at any age, and paid into the
  bank in December of the tenth year after the death. `Roth IRA Balance` and `401k Balance` no longer include it;
  `Inherited IRA Balance` does. A household spec can start with one (`kind: inherited_roth`).
- **An inherited account keeps the owner's after-tax money.** Nondeductible IRA contributions (Form 8606) and after-tax
  401(k) contributions were lost at the death: with $200,000 of them in a $500,000 IRA the heir was taxed on $500,000, and is now
  taxed on $300,000. Each payment returns a share, apart from the heir's own IRAs. A lump sum
  (`estate.inherited_pretax_mode: lump_sum`) is taxed less the after-tax money too. `kind: inherited_pretax` has a new
  optional field, `basis`.
- **An inherited account keeps the owner's investments.** It changed to the economy's return on shares. Each of the
  owner's accounts now becomes an inherited account of its own, with the same `growth_pct`, allocation and expense
  ratio: $500,000 held in bonds that earn 3% pays the heir $608,101 over the ten years, not $761,355. `kind:
  inherited_pretax` takes `growth_pct`, `allocation_pct`, `expense_ratio_pct` and `first_year`; without them it works as
  before.
- **An HSA left to someone other than the spouse ends at the death.** It became the heir's own HSA, untaxed. Its value is now
  the heir's ordinary income for the year of the death, without the 20% additional tax, and the money goes to their bank: a child
  with no other income pays $13,170 of federal tax on $100,000 in 2026. A spouse still takes the HSA over.
- **The rest of a required minimum distribution in the year of the owner's death** is paid to the heir, as the heir's income. It was
  dropped when the heir was not the spouse: of the $49,505 due from a $1,000,000 IRA whose owner died in January at 80, only
  $4,125 was paid. Nothing more is due when the owner died before April 1 of the year after they reached the start age. A spouse
  still gets the rest month by month.
- **A widow(er)'s Social Security benefit** follows the law. It was fixed at the deceased's benefit at the claim age
  they had planned, and paid only from the survivor's own claim. Now:
  - it starts the month after the death, or at 60, without the survivor's own claim. `survivor_claim_age` puts it off;
  - a spouse who died before claiming leaves their benefit at full retirement age, with the delayed credits earned by then;
  - it rises with every cost-of-living adjustment;
  - it is reduced, by up to 28.5%, when it starts before the survivor's full retirement age;
  - the deceased's delayed credits are cut down to 10 cents before that reduction: on a $2,440 benefit at full retirement
    age claimed at 70, a widow(er) starting at 63 gets $2,668 a month, not $2,669;
  - when the deceased had claimed early, it is at most the larger of what they would be getting and 82.5% of their
    benefit at full retirement age;
  - the earnings test applies to it, and remarrying before 60 ends it for as long as that marriage lasts.

  In Python, `SocialSecurity.survivor_benefits` replaces `survivor_pia_floor`, and `survivor_floor` is read-only.
- **The Social Security earnings test in the year of retiring** charges only the months of work. In the first year with a month
  of benefits and little or no work, a month with wages of at most a twelfth of the exempt amount ($2,040 in 2026) and no
  business of one's own keeps its check. Someone who left a $120,000 job in June 2026 and claimed $1,885 a month from July
  lost six checks, and now loses none.
- **Months the earnings test charged** are all given back at full retirement age. A month that lost part of its check, and one
  whose amount was collected after that age, counted as early for good. With $24,000 a year in 2021 to 2023 and a benefit
  of $900 at full retirement age, 10 months are given back, not 6, and the check in 2026 is $918, not $898. The spouse's
  benefit gets its months back too, and a widow(er)'s also at 62. In the year of full retirement age the test takes no more
  than the checks before it, at their own amount, and is settled in that month.

  In Python, `SocialSecurity.months_withheld` is read-only and counts the months in `SocialSecurity.months_charged`.
- **Wages of the year of a claim** raise the benefit from the next January. They counted at once: a $150,000 job in 2026 raised
  a check claimed that October from $2,039 to $2,133, and a spouse's benefit on that record rose every month.
- **Delayed credits of the year of a Social Security claim** count from the next January, or from 70. They were paid from the
  first check: with $3,000 at full retirement age in June 2025, a claim in December 2027 pays $3,380 that month and $3,600
  from January, cost-of-living adjustments aside. For births before 1943 the credit is the one of the birth year, 6.5% to
  7.5% a year for 1937 to 1942, not 8%.
- **A Social Security claim before the 40th credit** starts in the quarter the 40th credit belongs to. It started the next
  January, reduced for good for all the months since the claim: a claim at 62 by someone insured at 64 pays $833 a month,
  not $719. Delayed credits need insured months too: someone insured eight months before their claim at 68 gets eight,
  not sixteen.

  In Python, `SocialSecurity.claim_period` is still the month claimed for, `entitlement_period` is the first month of the
  own benefit, and `claim_adjustment` takes a month.
- **The spousal benefit** (`spousal_benefit: true`) counts the person's own delayed credits. Someone with $1,000 of their
  own at full retirement age who claims at 70, $1,280, is topped up to half the other's $3,000, $1,500. The credits were paid
  on top, $1,780.
- **A birth on January 1** (`birth_day: 1`) counts as reaching 60 and 62 in the year before, for the wages a benefit is
  indexed to, its formula and its first cost-of-living adjustment, as it already did for full retirement age. For one birth
  year the check is up to $54 higher, for another up to $55 lower.
- **Social Security rounding** is the law's. A check is in whole dollars, where it was in cents: $1,888, not $1,888.65. Average
  monthly earnings are cut down to the dollar, not rounded to the nearest, the formula's bend points of later years are
  whole dollars, and a dime is no longer lost now and then in a cost-of-living adjustment. Most benefits fall by less than
  $2 a month.
- **A worker who dies before 62** leaves the benefit the law figures as of the year of the death. It was figured as if
  they had lived to 62: a short record left nothing, and a long one too much, with wages projected to that year. Now one
  credit is enough for each year after that of age 21 and before the death (at least 6), earnings are averaged over those
  years less 5, and a statement's benefit grows with wages only until the death. A younger survivor gets the amount as of
  the year they turn 60 when that is more.
- **The final return of someone who died** is now filed whenever they are not on a surviving spouse's joint return, and
  the spouse or heir who inherits pays it. Before, a couple filing separate returns paid no income tax on the deceased
  spouse's last year. An heir reported an unmarried person's last year as their own income, at their own rates, without
  credit for the tax already withheld from it, and without its incentive stock option and dependent care adjustments.
  Joint returns do not change.
- **The last return of a household** is made. When the last person died, or one with nobody to inherit, the tax on that
  year's income was never figured, and a refund of withheld tax was lost. Now the return is figured at the death, and the
  estate pays it before it is dissolved. A single person of 70 who drew $80,000 from an IRA before dying in September owes
  $7,065 of federal tax for 2026; it was 0. Lifetime tax totals are higher in every run in which everybody dies.
  See "The last return of a household" in the [modeling guide](modeling-a-household.md).
- **An account that names its own beneficiary** goes to that person when nobody inherits the rest of the estate. The
  account left the books with the estate, an HSA was taxed on the owner's last return, and other accounts could be used to
  pay the owner's tax. This can only happen in Python, with a beneficiary from another `Family` of the same model: in a
  household spec everybody is an heir. A $100,000 IRA left to such a person now becomes their inherited account.
- **The `contribution_limits` check** no longer reports a person who died. It counted their 401(k) deferrals without the
  catch-up, and their IRA and HSA contributions as the heir's. A run with `--checks strict` stopped when somebody of 50 or
  older who had deferred $32,500 in 2026 died and left an heir ("limit 24,500"). No amount in a projection changes.
- **`explain`** no longer lists the estate as a bill paid from cash when nobody inherits. What was left, and the debts
  nobody pays, are in a section of their own, "The dissolved estate". With $394,000 left after $6,000 of spending, it said
  that $400,000 was paid from cash; it says $6,000. What an account pays without going through a bank (a gift straight from
  an IRA) has a line of its own too, and interest added to unpaid bills counts as new debt. After a death before
  April, last year's balance due or refund is named: a refund of $54,846 left to the estate held $43,266 of last year's,
  which no line said.
- **A life insurance benefit with nobody to take it** is paid to the estate, which can use it for the funeral and the last
  tax. It was reported in `Death Benefits` but went nowhere: with a benefit of $200,000 and $20,000 in the bank, $16,209 of
  a last tax of $36,209 stayed unpaid. In Python an heir can be without a bank account: the benefit now reaches them
  through the estate, where they got nothing. A benefit in another currency than the bank's is converted.
- **Short- and long-term capital gains and losses** of one year are netted against each other. In a year with a net gain,
  a short-term loss came off ordinary income while the whole long-term gain got the lower rates, so the tax was too low
  ($1,400 on a $20,000 loss and a $50,000 gain, in a 22% bracket). A long-term loss came off qualified dividends instead
  of the short-term gain, so the tax was too high. Withdrawals from a brokerage account are sized with the same netting.

## Upgrading to 0.6.0

0.6.0 makes life-model multi-country: every country, the United States included, is a *pack* under
`life_model/countries/<cc>/` that plugs into a country-neutral engine ([Countries and tax systems](countries.md)).
Nothing is removed. Household specs, CLI flags, output column titles, `result.json` fields and the Python names you
used keep working without a warning, and the restructuring changes no U.S. household's results; the
corrected rules listed at the end of this section change some. What changes for your code is where the U.S. modules live,
and which neutral names you may now meet.

### Moved import paths

The U.S. code moved into the U.S. pack. Each old module path is an *alias module*: importing it gives the new
module itself (`import life_model.tax.federal` and `import life_model.countries.us.tax.federal` are one module
object), so `from old import name`, private names and `mock.patch("old.name")` all keep working.

The old paths are silent in 0.6.0. From 0.7.0 they raise a `DeprecationWarning` on first import, and they are removed
one release after that. A few names that moved out of modules that stayed, such as `life_model.policies.RothConversionPolicy`,
follow the same schedule. `life_model.FilingStatus`, a top-level name, stays.

[Migrating Python code](migrating-python.md#import-paths) lists each old path with its new one, and has commands that rewrite
your imports. `life_model.spec.actuals` keeps the actual records, and the U.S. tax forms in them are in
`life_model.countries.us.reconcile.actuals`.

### Neutral names you may meet

The neutral engine has neutral names; the U.S. names you used are kept beside them, permanently and without a
warning. You need to change nothing, but new code, and code for another country, uses the neutral name.

| Neutral name | Kept U.S. or earlier name |
|---|---|
| `model.financial_config`: the model's `FinancialConfig` (the neutral base, a scenario's country configs and the U.S. tree, loaded when read) | `model.config` |
| `model.base_config` (the neutral sections: economy, bank, brokerage, insurance products, credit cards, equity compensation, ...) | `model.config.<section>` |
| `model.country_config(cc)`, `model.year_config_for(cc, year)`, `model.inflation_factor_for(cc, year)` | `model.config`, `model.config_for_year(year)`, `model.year_config`, `model.tax_params_for_year(year)` |
| `model.default_country`, `LifeModel(default_country=)` (from the spec's `meta.default_country`) | The United States, the registry's default |
| `PaymentUnit` (`life_model.people.payment_unit`): a single person or a couple who pool their money; returns are filed by each tax system's filing units | `TaxUnit` (now `PaymentUnit` under its U.S. name; its U.S. return methods, such as `agi()`, read the U.S. filing unit) |
| `RunResult.real_terms()`, `--real-terms`, `run(..., real_terms=)` | `real_dollars()`, `--real-dollars`, `real_dollars=` |
| `model.tax_returns[(system, year, unit_id)]` (any system's return) | `model.tax_returns[(year, unit_id)]` (the U.S. returns) |
| `person.region_at(cc, year, month)`, `person.regions_in_year(cc, year)` | `person.state_at(year, month)`, `person.states_in_year(year)` |
| `LongTermCare.program_paid_this_year`, `program_eligible()` | `medicaid_paid_this_year`, `medicaid_eligible()` |
| `Mortgage.grandfathered_cap_for(cc)` and `Mortgage.set_grandfathered_cap(cc, value)` (one country's grandfathered balance, figured when asked), `Mortgage.grandfathered_caps` (those of the systems taxing the borrower, by country code) | `mortgage.grandfathered_cap`, read and set (the U.S. one: `grandfathered_cap_for("US")`) |
| `Pension.monthly_exclusions`, `Pension.remaining_bases` (each taxing system's tax-free part of a payment and basis left, by country code) | `pension.monthly_exclusion`, `pension.remaining_basis` (the first taxing system's, in registry order: the U.S. for a U.S. taxpayer) |
| `IncomeEntry.taxable_for(cc)` (what one system taxes of an entry) | `entry.amount` (what the U.S. return taxes) |
| `life_model.supported_tools(model or spec)` | (new) |

### What else you may notice

- **Negative amounts** print with the sign before the symbol (`-$5`) in styled tables and in the event messages
  that used to print `$-5`. The home sale event and the mortgage and loan-terms messages keep their earlier layout
  (`$-5`), in the amount's own currency.
- **Pension payments with an employee basis** are booked at their gross: the income entry's `gross` is the payment
  and `attributes["excluded"]` holds each taxing system's tax-free part, by country code. Its `amount` is the
  U.S. taxable part, as before.
  `Pension.monthly_exclusion` and `remaining_basis` read and set the first taxing system's figures (before
  payments start, `remaining_basis` sets the basis every system starts from).
- **The spec reference** labels money fields of the neutral models `money` instead of `USD`, and their
  descriptions name the holder's currency (the person's, the parent's, the job's, the account's or the home's,
  "start-year terms" where the amount grows from the start year) instead of "dollars"; the U.S. fields keep `USD`.
- **A home sale's taxable gain is figured per taxing system**: each system taxing the seller excludes its own part
  of the gain (`Home.sale_exclusions()`), and the sale event's `taxable_gain` is the first taxing system's (the U.S.
  for a U.S. taxpayer), as before.
- **Property tax on a foreign home** enters a U.S. taxpayer's state and local tax deduction in dollars, at the
  year's average rate.
- **Cost levels are country data.** The child cost bands, long-term-care costs and end-of-life costs are the
  residence country's (`CountryConfigModel.cost_levels()`, read through `model.cost_level(person, part)`), with no
  fallback to another country's: a household that relies on cost levels its country has not filled in is the
  validator error `missing_cost_levels` (the engine raises `MissingCostLevelsError`). The U.S. publishes all of
  them, so a U.S. household is unaffected. A new country's cost levels are an error until its pack fills them in;
  Canada's are the `cost_levels` feature, so a Canadian household with a child, long-term care or healthcare costs
  at a death is refused until that feature is done.

### Corrected rules

These change the results of the U.S. households they apply to. Most households see none of them.

- **Phase-outs** of the IRA deduction, Roth contributions and student loan interest count taxable Social Security, in
  the worksheets' order; the Roth limit leaves out the income of a Roth conversion.
- **Roth conversions** (from a traditional IRA or inside a 401(k)) take the year's remaining required distribution
  first, distributed rather than converted.
- **A `max` 401(k) election made mid-year** defers the year's remaining room over the remaining paychecks.
- **HSA limits** stop at Medicare enrollment, and count only covered months when the account states its coverage
  (`hdhp_start`, `hdhp_end`).
- **Social Security** starts at the earliest in the first month a person is 62 throughout, and an optional day of
  birth moves the dates of someone born on the 1st or 2nd.
- **A year-end draw** near an income threshold where a credit is lost is sized to cover the year's bills.
- **A scheduled job change** of someone who has died does nothing. It used to hire and pay them.
- **A job's ranged bonus** draws from its own random stream, so seeded stochastic runs of a household with one change.

New and optional: `economy.mortgage` and a `refinance` event without a rate (the market's is used),
`spending.survivor_pct` (the share of a deceased spouse's living budget the survivor keeps; 0 as before), payroll HSA
deferrals in `change_contribution` events, and `life_model.spec.live.apply_event` (a spec event applied to a running
model).

## Upgrading to 0.5.0

Household specs (YAML/JSON) are not affected by the 0.5.0 removals: only Python code that calls the core
constructors directly or imports the global config.

0.5.0 removes the names deprecated in 0.4.0. Code that still uses them fails at construction time
with an error that does not name the replacement:

```text
TypeError: BankAccount.__init__() got an unexpected keyword argument 'interest_rate'
TypeError: StudentLoan.__init__() got an unexpected keyword argument 'person'
TypeError: Mortgage.__init__() takes 1 positional argument but 2 were given
ModuleNotFoundError: No module named 'life_model.config.config_manager'
```

### Find every affected call

The quickest way is to run your code once on 0.4.0 with deprecation warnings turned into errors.
Each one stops at the call, names the class and the replacement:

```bash
pip install 'life-model==0.4.0'
python -W error::DeprecationWarning your_script.py
```

Fix each one, rerun until it passes, then upgrade. Without 0.4.0, look up the argument named in each
`TypeError` in the table below.

### Constructor arguments

Rename the old keywords as below. Constructors marked keyword-only past the owner no longer take
positional arguments after the owner (`Mortgage` takes none): pass them by name.

```python
# 0.3.x / 0.4.0
BankAccount(person, "Chase", "Checking", 1000, interest_rate=0.5)
# 0.5.0
BankAccount(person, company="Chase", type="Checking", balance=1000, interest_pct=0.5)
```

The new names follow the spec's conventions: `owner=` for the person, `*_pct` for percentages
(still percent: `interest_pct=0.5` is 0.5%), `*_annual` / `*_monthly` for flows. See
[Units and conventions](units-and-conventions.md) and the current signatures in the
[constructor cheat sheet](constructor-cheatsheet.md).

| Class | Old name -> new name | Keyword-only past the owner |
|---|---|---|
| `BankAccount` (account.bank) | `interest_rate` -> `interest_pct` | yes |
| `BrokerageAccount` (account.brokerage) | `person` -> `owner`, `growth_rate` -> `growth_pct`, `dividend_yield` -> `dividend_yield_pct` | yes |
| `HealthSavingsAccount` (account.hsa) | `person` -> `owner`, `contribution_limit` -> `contribution_limit_annual`, `employer_contribution` -> `employer_contribution_annual`, `growth_rate` -> `growth_pct` | yes |
| `Job401kAccount` (account.job401k) | `pretax_contrib_percent` -> `pretax_contrib_pct`, `roth_contrib_percent` -> `roth_contrib_pct`, `average_growth` -> `growth_pct`, `person` -> `owner`, `match_on_bonus` -> `bonus_is_plan_pay` | yes |
| `Pension` (account.pension) | `person` -> `owner`, `benefit_amount` -> `benefit_annual`, `cola_percent` -> `cola_pct`, `survivor_percent` -> `survivor_pct`, `benefit_multiplier` -> `benefit_multiplier_pct`, `final_salary` -> `final_salary_annual` | yes |
| `RothIRA` (account.roth_IRA) | `person` -> `owner`, `growth_rate` -> `growth_pct`, `contribution_limit` -> `contribution_limit_annual` | yes |
| `TraditionalIRA` (account.traditional_IRA) | `person` -> `owner`, `growth_rate` -> `growth_pct`, `contribution_limit` -> `contribution_limit_annual` | yes |
| `Loan` (base_classes) | `person` -> `owner`, `loan_amount` -> `original_amount`, `yearly_interest_rate` -> `rate_pct`, `length_years` -> `term_years`, `principal` -> `current_balance`, `monthly_payment` -> `payment_monthly` | no |
| `CarLoan` (debt.car_loan) | `person` -> `owner`, `loan_amount` -> `original_amount`, `yearly_interest_rate` -> `rate_pct`, `length_years` -> `term_years`, `principal` -> `current_balance`, `monthly_payment` -> `payment_monthly` | yes |
| `CreditCard` (debt.credit_card) | `person` -> `owner`, `card_name` -> `name`, `current_balance` -> `balance`, `yearly_interest_rate` -> `rate_pct`, `minimum_payment_percent` -> `minimum_payment_pct`, `fixed_payment` -> `payment_monthly` | yes |
| `RevolvingDebt` (debt.credit_card) | `person` -> `owner`, `yearly_interest_rate` -> `rate_pct`, `minimum_payment_percent` -> `minimum_payment_pct`, `fixed_payment` -> `payment_monthly` | yes |
| `StudentLoan` (debt.student_loan) | `person` -> `owner`, `loan_amount` -> `original_amount`, `yearly_interest_rate` -> `rate_pct`, `length_years` -> `term_years`, `principal` -> `current_balance`, `monthly_payment` -> `payment_monthly` | yes |
| `Plan529` (dependents.plan529) | `growth_rate` -> `growth_pct`, `annual_contribution_limit` -> `contribution_limit_annual` | yes |
| `Apartment` (housing.apartment) | `person` -> `owner`, `monthly_rent` -> `rent_monthly`, `yearly_increase` -> `rent_growth_pct` | no |
| `Home` (housing.home) | `person` -> `owner`, `value_yearly_increase` -> `value_growth_pct` | no |
| `HomeExpenses` (housing.home) | `property_tax_percent` -> `property_tax_pct`, `home_insurance_percent` -> `insurance_pct`, `maintenance_amount` -> `maintenance_annual`, `maintenance_increase` -> `maintenance_growth_pct`, `improvement_amount` -> `improvement_annual`, `improvement_increase` -> `improvement_growth_pct`, `hoa_amount` -> `hoa_annual`, `hoa_increase` -> `hoa_growth_pct` | no |
| `Mortgage` (housing.home) | `loan_amount` -> `original_amount`, `yearly_interest_rate` -> `rate_pct`, `length_years` -> `term_years`, `principal` -> `current_balance`, `monthly_payment` -> `payment_monthly`, `start_date` -> `start_year` | yes (no positional arguments at all) |
| `Annuity` (insurance.annuity) | `person` -> `owner`, `initial_balance` -> `balance`, `interest_rate` -> `rate_pct`, `monthly_payout` -> `payout_monthly`, `surrender_charge_rate` -> `surrender_charge_pct`, `survivor_percent` -> `survivor_pct`, `cola_percent` -> `cola_pct` | yes |
| `Insurance` (insurance.general_insurance) | `person` -> `owner`, `annual_premium` -> `premium_annual`, `premium_increase_rate` -> `premium_increase_pct` | no |
| `LifeInsurance` (insurance.life_insurance) | `person` -> `owner`, `monthly_premium` -> `premium_monthly`, `cash_value_growth_rate` -> `cash_value_growth_pct`, `loan_interest_rate` -> `loan_interest_pct` | no |
| `SocialSecurity` (insurance.social_security) | `person` -> `owner`, `withdrawal_start_age` -> `claim_age`, `income_history` -> `earnings_history` | no |
| `Spending` (people.person) | `base` -> `base_annual`, `yearly_increase` -> `growth_pct` | no |
| `Job` (work.job) | — | yes |
| `Salary` (work.job) | `base` -> `base_annual`, `yearly_increase` -> `raise_pct`, `yearly_bonus` -> `bonus_pct` | yes |
| `StockPlan` (work.stock) | `refresher_growth_percent` -> `refresher_growth_pct`, `growth_rate` -> `growth_pct` | no |

### The global config

`life_model.config.config_manager` (the process-global `config` and `GlobalConfigManager`) is
removed. It never affected `LifeModel` instances, which own their config, so dropping it does not
change any model's results.

| 0.4.0 | 0.5.0 |
|---|---|
| `config.apply_scenario("recession")` or `config.apply_predefined_scenario("recession")` | `LifeModel(scenario="recession")` (the global call never reached a model; this does) |
| `config.financial` | `model.config` for a model; `default_financial_config()` for the packaged defaults |
| `config.list_available_scenarios()` | `list_scenarios()` |
| `config.get_current_scenario()` | `model.config.scenario` |
| `config.reset_to_defaults()` | Not needed: each `LifeModel` starts from the packaged defaults |

`default_financial_config` is in `life_model.config.financial_config`; `list_scenarios` is in
`life_model.config.scenarios`. See [Configuration](configuration.md).
