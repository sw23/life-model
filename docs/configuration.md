# Configuration

life-model's financial constants (tax brackets, contribution limits, Social
Security tables, account defaults, …) live in a single validated configuration.
This page documents the schema, how configuration is resolved per model, how to
author scenarios, and the year-table projection rule.

## Where the values live

The packaged defaults are in
`src/life_model/config/data/base_defaults.yaml` (the neutral sections) and
`src/life_model/countries/us/data/financial_defaults.yaml` (the U.S. sections),
merged into one tree. Every value is validated
against the Pydantic models in `src/life_model/countries/us/config.py`
(`FinancialConfigModel` and its nested U.S. models) and `src/life_model/config/models.py`
(the neutral base, `BaseFinancialConfigModel`). Validation is strict:
`extra='forbid'` is set on **every** nested model, so a misspelled or unknown key
— in the defaults *or* in a scenario override — raises a `ValidationError` at load
time instead of being silently dropped.

Field defaults live only in the YAML/Pydantic models; call sites do not carry
their own hardcoded fallbacks. Each dated section of the YAML carries a
`# vintage: <year>, source: <doc>` comment citing the primary IRS/SSA source.

## Per-model configuration

Configuration is resolved when a `LifeModel` is constructed, not at import time
(importing `life_model` performs no file I/O). Each model owns its own
`FinancialConfig`, so two models can run different scenarios in the same process:

```python
from life_model.model import LifeModel

baseline = LifeModel()  # packaged defaults
high_tax = LifeModel(scenario="high_tax")  # a packaged scenario
custom = LifeModel(config=my_config)  # a FinancialConfig you built
```

Domain code reads configuration through the model. The model's `FinancialConfig` is
`model.financial_config`: the neutral base, the scenario's country configs and the U.S. tree, which is
loaded only when something reads it. Neutral code reads the neutral sections through
`self.model.base_config` (`self.model.base_config.economy`) and a country's config through
`self.model.country_config(cc)` and `self.model.year_config_for(cc, year)`. U.S. code (the U.S. pack)
reads the U.S. tree through `self.model.config`, the permanent U.S. spelling of
`model.financial_config` (`self.model.config.tax.state.tax_rate`,
`self.model.config.accounts.hsa.contribution_limit`), and so on. Module-level helpers (the tax functions such as
`federal_income_tax` and `get_income_taxes_due`, the `limits` helpers, the Social
Security table lookups, and the annuity pricing functions) accept an optional
`config` argument; agents pass `self.model.config` so the correct per-model values
are used. Called without `config`, a helper falls back to the packaged defaults
(`life_model.config.financial_config.default_financial_config()`).

### The removed global `config`

`life_model.config.config_manager` (the process-global `config`, deprecated in
0.4.0) has been removed. It never affected `LifeModel` instances, which own their
config. Pass `LifeModel(config=..., scenario=...)` instead, or use
`life_model.config.financial_config.default_financial_config()` for the packaged
defaults. [Upgrading](upgrading.md) maps each of its methods to its replacement.

### Typed access

Read values through the typed properties on `FinancialConfig`:

| Property | Returns |
| --- | --- |
| `config.tax` | federal / state / FICA parameters |
| `config.retirement` | retirement age, 401k & IRA limits, RMD table |
| `config.social_security` | Social Security tables and constants |
| `config.accounts` | bank / brokerage / HSA / 529 defaults |
| `config.insurance` | life insurance defaults |
| `config.debt` | credit card defaults |
| `config.equity_comp` | stock compensation vesting defaults |

There is no dot-notation accessor (`config.get("tax.state.tax_rate")`); use the
typed properties above.

### The config set: the neutral base and per-country configs

The validated tree is `USConfigModel` (`FinancialConfigModel` is the same class
under its earlier name). It extends `BaseFinancialConfigModel`, the
country-neutral sections that neutral code may read: `economy` (home
appreciation defaults included), `accounts.bank`, `accounts.brokerage`, the
insurance products, `debt` (credit cards and unpaid bills), the neutral housing
keys (`closing_cost_percent`, `selling_cost_percent`), `equity_comp`, `payroll`
and `healthcare.medical_inflation_premium`. Every `model.config.<section>` path
is unchanged.

`model.base_config` is the base. The U.S. tree is loaded only when something
reads it (`model.config.<section>`, `model.config_for_year`): a model whose
default country is the U.S. loads it at construction, and any other model only
if it involves the U.S. Until then `model.base_config` is a base validated from
`base_defaults.yaml` alone; once the tree is loaded it is the tree's own model
(the same objects), so a scenario patch is seen by both.

`model.config_set` (a `ConfigSet`, built on first use) holds the base plus one
config per country. `model.country_config("US")` is `model.config` (the U.S.
spelling of `model.financial_config`, the model's `FinancialConfig`); any other
registered country returns an instance of its pack's `Country.config_model` (a
`CountryConfigModel`), loaded from the pack's `countries/<cc>/data/*.yaml` the
first time it is asked for. `model.year_config_for(cc, year)` is that country's
config with the year's table in effect: for the U.S. it is
`model.config_for_year(year)` (the IRC-rounded projection below lives on
`USConfigModel`). Every country, the U.S. included, projects its own table past
its last published year with its own currency's inflation and its own rounding
rules.

The tree is one pack's: only one registered country's config model may extend
`BaseFinancialConfigModel`, since that model is the `FinancialConfig` tree
behind `model.config`. Registering a second such pack is refused with a
`ValueError` naming both. Every other pack's config model extends
`CountryConfigModel`, reads the shared neutral sections from
`model.base_config`, and may reuse or extend the neutral section models of
`config/models.py` for its own sections.

## Authoring scenarios

Scenarios are YAML files under
`src/life_model/config/data/scenarios/<name>.yaml` that override a subset of the
defaults. A scenario only needs to include the keys it changes; the rest are
inherited. Applying a scenario deep-merges it into the current configuration and
**re-validates through Pydantic**, so a typo or an out-of-range value fails
loudly:

```yaml
# high_tax.yaml (excerpt)
tax:
  state:
    tax_rate: 10.0
```

```python
LifeModel(scenario="high_tax")
```

A scenario that changes the federal brackets or deductions gives them for `single`, `married_filing_jointly` and
`head_of_household`: a status it leaves out keeps the published figures.

The packaged scenarios:

- `conservative` - lower equity returns (5%)
- `aggressive` - higher equity returns (10%)
- `boom` - a multi-year run of elevated equity returns and cash yields (path economy)
- `recession` - a multi-year equity downturn, then recovery (path economy)
- `high_inflation` - 8% inflation, wages lagging, lower real returns
- `deflation` - falling prices with depressed returns
- `stochastic` - random, correlated equity/bond/inflation draws each year (for Monte Carlo)
- `high_tax`, `low_tax`, `tax_reform` - alternative federal brackets, deductions, state and payroll rates, for every
  filing status: a head of household's figures keep the published ratio to a single person's, a separate return has half
  the joint ones, and a qualifying surviving spouse the joint ones

`life_model.config.scenarios.list_scenarios()` (or `life-model examples`) lists them, user
scenarios included.

Neutral top-level keys (the base's: `economy`, `debt`, `insurance.life`, ...)
patch the base, and the U.S. tree's own top-level keys (`tax`, `retirement`, ...)
patch the U.S. tree, its legacy spelling. A scenario of neutral keys alone does
not load the U.S. tree: it patches the standalone base and is applied to the
tree, in order, if the tree loads later. A `countries:` block patches a
country's config, and each entry is validated against that country's config
model (an unknown country or a country without a config is an error).
`countries: {US: ...}` is the equal spelling of the U.S. tree's top-level keys,
validated the same way and merged over them; it holds only U.S. keys (a neutral
key there is an error: write it at the top level):

```yaml
economy:
  inflation: 4.0
countries:
  US:
    tax:
      state:
        tax_rate: 5.0
  CA:
    some_section:
      some_key: 1
```

You can point life-model at your own scenario directory with
`life_model.config.scenarios.set_scenario_directory(path)`; scenarios found there
take precedence over the packaged ones.

## State tax packs

State income tax is configured per state under `tax.state.packs`. Each pack
describes one state's tax; a person opts in with the keyword-only
`Person(..., state="CA")` argument (or a residency timeline,
`Person(..., residency=[("2026-07", "TX")])`). People without a `state` use
`tax.state.default_state` (packaged default: `DEFAULT`, the flat rate on the
federal-style base). `DEFAULT` is a deliberate choice: a state code without a
pack raises `UnknownStateError` when the person is built (and is a spec
validation error); nothing falls back silently. A married couple
files in the head-of-unit's state; a year in which the head moved files
part-year returns (below).

```yaml
tax:
  state:
    tax_rate: 6.0        # flat rate; becomes the DEFAULT pack
    default_state: DEFAULT
    packs:
      PA:                              # key: two-letter USPS code (or DEFAULT)
        flat_rate: 3.07                # EITHER flat_rate ...
        retirement_income_taxable: false   # exempt 401k/IRA distributions, RMDs & pensions
        early_distributions_taxed: [withdrawal, annuity]   # but not these before 59 1/2
        federal_deductions_disallowed: [401k_deferral, ira, ...]   # taxed though the federal return does not
        ss_taxable: false                  # exempt the taxable portion of Social Security
      NJ:
        years:                         # one full pack per tax year
          2025:
            brackets:                  # ... OR progressive [lower, upper, rate] rows
              single: [[0, 20000, 1.4], [20001, 35000, 1.75], ...]   # last upper .inf
              married_filing_jointly: [...]
              head_of_household: [...] # missing statuses fall back (below)
            standard_deduction: {single: 0, married_filing_jointly: 0}
            personal_exemption: 1000   # per filer (both spouses on a joint return)
            dependent_exemption: 1500  # per dependent
            additional_exemption_65: 1000
            retirement_exclusion:      # per person, or per_return; tiers by age / birth year
              - amount_by_status: {single: 75000, married_filing_jointly: 100000}
                min_age: 62
                per_return: true
                share_by_income:       # the share of the pensions excluded, by income
                  single: [[100000, 1.0], [125000, 0.375], [150000, 0.1875]]
                  married_filing_jointly: [[100000, 1.0], [125000, 0.5], [150000, 0.25]]
                other_income_earned_limit: 3000   # what is left covers other income
            income_limits_on: state_income        # not federal AGI
          2026: ...
```

Rules enforced at load time (Pydantic `ValidationError`, not a tax-time surprise):
exactly one of `flat_rate`/`brackets` per pack (`flat_rate: 0` models a
no-income-tax state), bracket rows must be contiguous (`lower == previous upper +
1`, first row starts at 0), `brackets` must define at least `single`, pack keys
must be valid state codes, `default_state` must have a pack, and a pack with
`years` sets everything per year.

**Years.** A pack with `years` uses, for a simulated year, the latest entry at
or before it (the earliest entry before the table, the latest after it: state
amounts are not inflation-projected). The year's config view resolves it.

**Filing statuses.** `head_of_household` and `married_filing_separately` fall
back to `single`. A qualifying surviving spouse gets the amounts of the pack's
`surviving_spouse_files_as` (default `married_filing_jointly`): one person's in
Georgia, Illinois, Michigan and Virginia, a head of household's in Arizona and
Massachusetts. A table by status can also have a `qualifying_surviving_spouse`
row of its own (Missouri's deduction, New Jersey's pension exclusion), and
`surviving_spouse_personal_credits` counts their personal credits (two in
California).

**The base.** The state taxable-income base starts from the unit's income and
subtracts what the pack exempts (pre-tax retirement distributions and employer
pensions when `retirement_income_taxable: false`; the Social Security taxable
portion unless `ss_taxable: true`; gains, but not qualified dividends, with
`capital_gains_taxable: false`; the `long_term_gain_exclusion` share of a net
long-term gain, and the federal deduction for seniors with
`federal_senior_deduction: true`, both Arizona's; municipal interest unless
`municipal_interest_taxable: true`, Illinois's; a partial `retirement_exclusion` of distributions and pensions, or an age deduction
against any income with `applies_to: any` and `phaseout_start`; the federally taxed gain on a main home with
`main_home_gain_taxable: false`, Pennsylvania's; a
`senior_deduction` against any income, or investment income, where it is larger
than the retirement exclusion, Michigan's), then the standard
deduction and exemptions (`personal_exemption`, `dependent_exemption`,
`additional_exemption_65`, one amount or one by status, `exemption_by_agi`
bands, a per-child `child_deduction` by AGI band) and up to
`payroll_tax_deduction` of each filer's Social Security, Medicare and
self-employment tax (Massachusetts). The tax is the flat rate or brackets
(`bracket_base_tax` for a schedule with jumps, Ohio's) less nonrefundable
credits (`personal_credit`, `senior_credit`, `dependent_credit`,
`other_dependent_credit`, phased out by `credit_phaseout`). State income tax
joins property tax in the federal SALT itemized deduction, subject to the
year's SALT cap (see below). It is the year's own tax, not what was withheld, so a
state refund the next April was never deducted and is not income. The `DEFAULT` pack applies a single flat `tax_rate`
to the federal AGI base.

**Federal deductions a state does not allow.** The income a state starts from is
after the deductions of the federal return. `federal_deductions_disallowed` lists
the ones a state adds back:

| Item | Not allowed by |
|---|---|
| `401k_deferral`: pre-tax pay into a job's 401(k) | PA |
| `ira`: a traditional IRA contribution | PA, NJ, MA |
| `hsa`: the owner's HSA contributions, by payroll or not | CA, NJ |
| `employer_hsa`: the employer's HSA contributions | CA |
| `self_employment_tax`: half of self-employment tax | PA, NJ, MA |
| `sep_ira`: a sole proprietor's own SEP IRA | PA, NJ, MA |
| `solo_401k`: a sole proprietor's own 401(k) | PA, MA |
| `student_loan_interest` | NJ |
| `capital_loss`: a net capital loss against other income | PA, NJ, MA |
| `capital_loss_carryforward`: capital losses of earlier years against the year's gains | PA, NJ |
| `spouse_capital_loss`: one spouse's net capital loss against the other's net gain | PA |

Massachusetts still lets `capital_loss_against_interest_and_dividends`, $2,000,
offset interest and dividends.

**Massachusetts's investment income.** `short_term_gain_extra_rate` is added to
the pack's rates on net short-term gains (8.5% in all), after deductions have come
off the other income except long-term gains. With
`separate_exemptions_cover_investments: false`, the deductions of a separate
return do not reach interest, dividends and gains. All interest is taken to be
from outside Massachusetts banks.

**Early distributions.** `early_distributions_taxed` lists what a state does not
treat as retirement income before the owner is 59 1/2: `withdrawal` from an
account, `conversion` to a Roth account, `annuity` for a qualified annuity's
payments for life. Pennsylvania taxes the first and the last, Michigan the first
two. Each distribution counts by the owner's age in its month; inherited money and
an employer's pension are never early. Pennsylvania lets the owner's own
contributions come out untaxed first, and leaves out a 401(k) paid under the
plan's own earlier retirement age; the model tracks neither, so it taxes the whole
distribution.

**Health savings accounts.** What the federal return taxes of an HSA (withdrawals
that are not for medical costs, and an account's value to an heir) is not retirement
income to any state, at any age: Illinois and Pennsylvania tax it, and no exclusion
covers it. California and New Jersey, which taxed the contributions, leave it out
(`hsa_distributions_taxable: false`).

**Inherited accounts.** Money inherited from someone other than a spouse counts as
the heir's retirement income, except in Michigan
(`inherited_is_retirement_income: false`), where only a surviving spouse may
subtract it.

**Ages.** `min_age`, `max_age`, `additional_exemption_65` and `senior_credit` go by the age at the end of the year,
or at the death of somebody who died in it. With `age_attained_day_before_birthday: true` a birth on January 1
(`birth_day: 1`) counts for the year before, as on the federal return: Arizona, California, Illinois, Indiana,
Michigan, Missouri and Virginia. New Jersey counts the birthday itself. The model takes the birthday in Georgia,
Maryland and Massachusetts too, whose forms do not say. Where the older spouse decides (Michigan), it is the one born
first, also when that spouse died in the year.

**Employers' plans.** With `employer_plans_only: true` a `retirement_exclusion` covers employers' pensions and 401(k)s,
not solo 401(k)s, IRAs, annuities bought from an insurer or inherited accounts, and with `less_social_security: true` each person's
`amount` is less by all the Social Security they received, taxed or not (both Maryland's, Worksheet 13A).

**Main homes.** A state taxes the part of the gain on a main home that the federal return does, above $250,000 or
$500,000. Pennsylvania (`main_home_gain_taxable: false`) exempts all of it on a sale that meets the federal tests: owned
and used for two of the last five years, and no other exempt sale in two years.

**Income limits.** `income_limits_on` says which income the pack's limits, bands
and phase-outs read: `federal_agi` (the default), `federal_agi_less_social_security`,
without the taxable benefits in it (Virginia's age deduction), or `state_income`, the state's
own total, without Social Security and Treasury interest (New Jersey, Ohio).
With `separate_spouses_share: true` on a `retirement_exclusion` with a `phaseout_start`, a couple's separate
returns are limited on the income of both, their December withdrawals included, and each takes half of what the two are
left with (Virginia). `born_from` / `born_through` say whom a rule covers; with `january_1_as_year_before: true` a
birth on January 1 counts for the year before (Virginia: no income limit for those born on or before January 1, 1939).

**Part-year residents.** Income entries carry the month they were booked in;
each month's income belongs to the head's state that month (wages by the
months worked there, investment income by residence at receipt). What the
federal return figures at the year end goes with the income it comes from: half
of self-employment tax with the profit, the netting of capital losses with the
gains and losses netted, student loan interest over the year. Each state
taxes its share by the income-ratio method of California's Form 540NR and New
York's IT-203: the tax as a full-year resident on the year's income, times the
state's share of the base (deductions, exemptions and credits prorated the same
way). `TaxReturn.state_return.parts` lists each state's share; states with
other part-year methods are approximated by this one.

**Packs.** CA, NY (2025 and 2026, with head-of-household schedules;
California's exemption credits) and eleven more (OH, GA, NC, MI, NJ, VA, AZ,
TN, IN, MO, MD: 2025 and 2026, from each state's revenue department; the ten
next-largest states by Census Bureau Vintage 2025 estimates, plus Maryland,
11th) are year-keyed; TX, FL, WA, PA, IL and MA are single 2025-vintage packs.
Every pack is stamped with its sources in the YAML; refresh them annually
alongside the federal data (see the `refresh-financial-data` checklist). Not
modeled: local, city and county income taxes (NYC, Ohio and Michigan cities,
Indiana and Maryland counties), state EITCs and every other state credit but
California's exemption credits and Arizona's dependent credit, New York's tax
benefit recapture and pension exclusion, Ohio's $20 exemption, joint filing and
retirement credits, state itemized deductions (a return always takes the
state's standard deduction, also where it itemizes on the federal return), New
Jersey's and Indiana's property tax deductions and Massachusetts's for gifts,
the income levels under which Virginia, Maryland, New Jersey and Massachusetts
charge no tax, Maryland's subtraction for couples with two incomes, Indiana's
$500 more at 65 under $40,000 of income and $1,500 more in a child's first
year, Missouri's federal income tax deduction and per-spouse computation (its
joint rows double the thresholds), Arizona's dependent credit phase-out and
public pension subtraction, Maryland's 2% capital gain surtax, California's and
New Jersey's tax on what an HSA earns, New Jersey's on an employer's HSA
contributions and on benefits other than an HSA bought by salary reduction, and
Pennsylvania's and New Jersey's rule that a business loss offsets no other
income, in its own year or a later one (nor, in Pennsylvania, the other
spouse's profit). Pennsylvania sets a CD's early withdrawal penalty only
against that CD's interest of the year; the model deducts all of it.
Michigan taxes 401(k) savings that the employer did not match; the model
subtracts every 401(k) withdrawal as retirement income. Arizona's share of a
long-term gain is taken of what a short-term loss leaves of it, where the form
does not net the two. Georgia's retirement exclusion is applied to retirement
income only (the state also lets it cover investment income and $5,000 of
wages). Pack items marked `TODO(verify)` in the YAML are 2026 amounts the
states had not published by October 2026.

**State withholding** (with `payroll.withholding`): the pack's tax on each
paycheck's taxable wages annualized (with the 401(k) deferral where the state
taxes it), less Massachusetts's deduction of payroll tax, a twelfth a month;
bonuses, RSU vests and the spread of nonqualified stock options at the flat rate
or the marginal rate at the annualized wages. An approximation of each state's
own withholding formula.

## Withholding, estimated tax and the premium tax credit

`tax_years.<year>.withholding` holds IRS Pub. 15-T's Worksheet 1A amounts and
annual percentage method tables (2022-2027, 2022's for earlier years; projected
years derive the tables from the year's brackets and standard deduction, which
reproduces the published tables except those of 2025, published before OBBBA's
2025 standard deduction) and Pub. 15's supplemental rates (22%, 37% over
$1,000,000). The 22% applies where the employer withheld income tax from the
employee's regular wages in the year of the payment or the year before. Where it
did not, a bonus, a vest or an option's spread is withheld on by the aggregate method (Pub. 15
section 7): the tax on the month's pay with it, less the tax on the pay without it.
A run's first year goes by that year alone. The wage base, the $200,000 at which the
Additional Medicare Tax starts to be withheld and the $1,000,000 go by employer: a
person's jobs with the same `company` in the same country are one employer.
`tax.federal.estimated_tax` holds Form 2210's rules (90% / 100% / 110% over
$150,000 of prior-year AGI, the $1,000 threshold) and the IRS underpayment rates
by quarter (later quarters reuse the latest). The return of someone who died, or of a couple who both died, is
charged only for the installments due before the (later) death, with interest to it. `tax_years.<year>.premium_tax_credit`
holds Form 8962's applicable percentage bands, the poverty guideline the year's
return uses, the 400% cap (none 2021-2025) and the repayment limits (none from
2026). Under 100% of the poverty line the credit is allowed only when some of it was paid in
advance (26 CFR 1.36B-2(b)(6)); `qualifying_relative_income_limit` the §152(d)(1)(B) amount.

## Year-indexed tax parameters

A multi-decade simulation should not apply a single frozen year's brackets to
incomes decades later. The `tax_years` table in the YAML holds published values
for 2022–2027 (standard deduction, brackets, Social Security wage base, 401k/IRA/
HSA limits including the §415(c) annual-additions limit `limit_415c`, gift
exclusion, estate tax exemption (`estate_tax_exemption`, from 2026), RMD start age), the long-term capital-gains brackets
(`capital_gains`, with married-filing-separately set explicitly), the Child Tax Credit
(`ctc_per_child`, `ctc_refundable_max`), the SALT cap (`salt: {cap,
phaseout_threshold}`), the OBBBA senior deduction (`senior_deduction_amount`), the
NIIT thresholds (`niit`) and the §63(f) additional standard deduction
(`additional_standard_deduction`). Each
was verified against the year's Rev. Proc. or the statute and carries its source
stamp in the YAML. Access them with:

```python
params = model.config.tax_year(2025)
params.standard_deduction.single  # 15750
params.ss_wage_base  # 176100
```

SSA publishes a year's Social Security amounts in October, before the IRS amounts the year's entry needs. The Social
Security tables (`social_security.avg_wage_index` through 2025, `cost_of_living_adj` through 2026, `bend_points` and
`earnings_test.exempt_amounts` through 2027) are kept apart from `tax_years` for that reason, and
`social_security.wage_base` holds the wage base of the years with no entry: 1951 to 2021, which cap an earnings record,
and each fall the next year's, until its entry is added. Years after the last published one grow from it (the bend points from 1979's with the wage index, as the law has it, so a
scenario that changes only the last published pair does not move later years),
and a year's `ss_wage_base` replaces its amount once there is an entry.

### Credits, deductions and regimes

The 2024-2027 entries also carry (each stamped with its Rev. Proc., IRS notice or OBBBA section):

| Key | What | Source |
|---|---|---|
| `eitc` | earned income credit: earned income amount, maximum credit, phase-out thresholds (joint and other) for 0-3+ children, the investment income limit | Rev. Proc. §32 table |
| `dependent_care` | §129 exclusion ($5,000; $7,500 from 2026) and the §21 rate schedule (35%-20%; OBBBA's 50%-35%-20% from 2026) | IRC §21, §129; OBBBA §§70404-70405 |
| `savers_credit` | §25B AGI ceilings of the 50/20/10% tiers. The contributions are counted less the distributions of the year and the two before it: 401(k) and IRA withdrawals, Roth ones included, and pensions, but not Roth conversions or inherited accounts. The law also counts distributions after the year end, up to the return's due date; the model figures the return in December and leaves those out, so somebody who saves one year and withdraws early in the next can get a credit the law would refuse | IRS notices (Notice 2025-67 for 2026, 2026-66 for 2027); Form 8880 line 4 |
| `ira_phaseouts` | traditional IRA deduction (covered single / joint / spouse covered) and Roth contribution ranges; the MAGI each is read at includes the taxable Social Security benefits, figured in Pub. 590-A Appendix B's order (before the IRA deduction for the deduction, after it for the Roth limit), and the Roth limit's MAGI leaves out the year's conversions to a Roth IRA. A net capital loss lowers these MAGIs, and the student loan's, by at most the $3,000 the return deducts. A worker is covered in a year in which anything goes into the 401(k) or self-employed plan of one of their jobs, also one that ended in it (a plan that nobody pays into covers nobody; a business's plan counts all year when December's payment is to bring a contribution), and in a year in which a job with a pension that still accrues pays them; on a separate return the spouse's coverage counts too (the $0-$10,000 range), since the model's spouses live together | IRS notices; Pub. 590-A; IRC §408A(c)(3)(B) |
| `student_loan_phaseout` | §221 MAGI range (single, joint); the MAGI is the AGI before the deduction with the return's taxable Social Security (which this deduction does not lower), plus excluded foreign earned income | Rev. Proc.; Form 1040 instructions (Student Loan Interest Deduction Worksheet); IRC §86(b)(2)(A) |
| `amt` | exemption, phase-out start and rate (25%; 50% from 2026; also the rate of a separate return's addition to its income once the exemption is gone, §55(d)(2)), 26/28% breakpoint | Rev. Proc.; OBBBA §70107 |
| `qbi` | §199A thresholds, phase-in widths (75k/150k from 2026) and the minimum deduction ($400 in 2026, $415 in 2027) | Rev. Proc.; OBBBA §70105 |
| `kiddie_tax` | §1(g) base amount (Form 8814) | Rev. Proc. |
| `qcd_limit` | §408(d)(8) qualified charitable distribution limit | IRS notices |
| `ltc_premium_limits` | §213(d)(10) long-term care premium limits by age | Rev. Proc. |
| `compensation_limit` | §401(a)(17): caps the year's pay an employer match or a SEP / solo 401(k) contribution is figured on (from 2022) | IRS notices |
| `roth_catch_up_wage_threshold` | §414(v)(7): wages from the employer the year before above which a year's catch-up deferrals must be Roth ($150,000 for 2026, $155,000 for 2027; no rule before 2026) | IRS Notices 2025-67, 2026-66; Notice 2023-62 |

`FinancialConfig.year_view` copies them onto `tax.federal` for the year. They have no static mirror
(read them through `model.year_config`), and a config without them, such as the frozen test fixture,
leaves the feature off. Statutory, unindexed rules sit outside the year table: the charitable limits
and OBBBA's 2026 changes (`tax.federal.charitable`: the 30% limit on appreciated property, the
non-itemizer deduction, the 0.5% floor, the §68 2/37 limit), the education credits
(`tax.federal.credits.education`), the credit for the elderly (`credits.elderly`), the saver's credit sunset after 2026 (`credits.savers_credit_last_year`,
SECURE 2.0 §103), the credit for other dependents and the additional child tax credit formula
(`dependents.odc_per_dependent`, `actc_earned_income_threshold`), and self-employment tax
(`tax.self_employment`). Past 2027 each indexed amount is scaled by inflation and rounded the way its
statute rounds the yearly adjustment (EITC amounts to $10, IRA ranges down to $1,000, the student-loan
range down to $5,000, AMT amounts to $100, the QCD limit down to $1,000, the compensation limit and the
Roth catch-up wage threshold down to $5,000, the estate tax exemption to $10,000; see `life_model/config/financial_config.py`).

The credit for the elderly (IRC §22, Schedule R) goes to a filer of 65 or older: 15% of $5,000 ($7,500 on a joint return
when both spouses are 65) less the untaxed Social Security benefits and half of the AGI over $7,500 ($10,000 joint). It
cannot exceed the tax left after the foreign tax and dependent care credits. Few people get it: Social Security usually
uses up the $5,000, and from 2025 the deductions for people of 65 leave no regular tax at the incomes that still qualify
(up to $17,500 single), so there it needs another tax, such as the alternative minimum tax or a repaid advance premium
credit. The amounts are not indexed. The model leaves out:

- the credit for people under 65 who retired on a permanent and total disability. Disability insurance is modeled, but not
  a doctor's certificate that the disability is permanent and total, nor an employer's taxable disability pension, which
  limits their credit;
- married people who file separately. They qualify only if they lived apart all year, and the model's spouses share a
  household; the same goes for a head of household married to a non-resident alien;
- untaxed pensions other than Social Security, such as a veteran's pension, which would lower the credit. The model has no
  such income.

**Refreshing them** (add these rows to the annual refresh): the Rev. Proc. sections on the earned
income credit (§32), AMT exemptions (§55), the kiddie tax (§1(g)), qualified business income
(§199A), long-term care premiums (§213(d)(10)) and education loan interest (§221); the IRS
retirement-limits notice for the IRA and Roth phase-outs, saver's credit ceilings, the QCD limit,
§401(a)(17) and the §414(v)(7) Roth catch-up wage threshold. The §25A phase-outs, §21/§129 amounts,
the §22 amounts and the 2026 charitable rules are statutory.

### Medicare amounts

`healthcare.medicare` holds the 2026 premiums and IRMAA tiers, and `healthcare.medicare.years` those of each year published
since (2027: Part B $209.40 a month, Part D's base premium $41.33). A run reads its year's own amounts. Past the last
published year, premiums grow with medical inflation and the thresholds with the CPI. A scenario that sets one of these
amounts, other than `eligibility_age`, replaces the published years too, unless it states `years` itself.

### Payroll and contribution limits

| Key | What | Source |
|---|---|---|
| `limit_401k_catch_up_60_63` | §414(v)(2)(E) catch-up at ages 60-63 ($11,250 in 2025 and 2026, $11,750 in 2027; the regular catch-up otherwise) | IRS Notices 2024-80, 2025-67, 2026-66 |
| `limit_health_fsa` | §125(i) health FSA salary-reduction limit ($3,200 / $3,300 / $3,400 / $3,500 for 2024-2027) | Rev. Procs. 2023-34 §3.16, 2024-40, 2025-32, 2026-35 §3.16 |
| `limit_commuter_monthly` | §132(f) monthly transit / parking exclusion ($315 / $325 / $340 / $350 for 2024-2027) | Rev. Procs. 2023-34 §3.17, 2024-40, 2025-32, 2026-35 §3.18 |
| `foreign_earned_income_exclusion` | §911(b)(2)(D) foreign earned income exclusion, Form 2555 ($112,000 / $120,000 / $126,500 / $130,000 / $132,900 / $137,300 for 2022-2027; projected rounded down to $100) | Rev. Procs. 2021-45, 2022-38, 2023-34, 2024-40, 2025-32, 2026-35 |

`limit_ira_catch_up` (§219(b)(5)(B), $1,000; $1,100 from 2026) is added to the IRA limit from age 50.
Statutory rules sit in the code: the §423(b)(8) $25,000 ESPP limit and the §423(b)(6) 15%
maximum discount (`work/stock.py`), and the I bond rules from TreasuryDirect (12-month lock, the
three-month interest forfeiture before five years, 30-year maturity, the composite rate formula;
`account/fixed_income.py`). Past 2027 the IRA catch-up is rounded down to $100 (§219(b)(5)(C)), the
health FSA down to $50 (§125(i)(2)) and the commuter limit down to $5 (§132(f)(6)); the 60-63 catch-up
is rounded to $500 (`TODO(verify)`: its post-2025 rounding rule).

### Projection rule for years outside the table

`tax_year(year)` never fails for an out-of-range year; it projects:

- **Before the earliest published year** → the earliest entry's values, with the year's own wage base.
- **After the latest published year** → frozen at the latest entry's values (the wage base at the latest in
  `social_security.wage_base`, when that is newer).
- **A gap within the range** → the most recent published year at or before the
  requested year.

The returned object always has `year` stamped with the *requested* year. To index
future parameters by realized inflation instead of freezing them, pass an
`inflation_factor` (cumulative price growth from the last published year), or use
`model.tax_params_for_year(year)`, which computes that factor from the economy's
realized inflation and applies IRS-style rounding automatically:

```python
model.tax_params_for_year(2050).standard_deduction.single  # inflation-projected, not frozen
```

Always verify new published values against IRS Revenue Procedures and SSA fact
sheets before extending the table.

### Parameters deliberately outside the projection path

Some thresholds are written into the statute and have never been inflation-indexed.
Indexing them would silently erase the real fiscal drag they create, so the projection
leaves them fixed even where the year table carries them:

- `niit` — the §1411 surtax rate and its $200k/$250k ($125k separate) MAGI thresholds.
- `senior_deduction_amount` — $6,000 per person 65+, 2025–2028 only (the sunset years are
  `tax.federal.senior_deduction.first_year`/`last_year`).
- `tax.federal.capital_loss_ordinary_offset` — the $3,000 annual capital-loss
  deduction against ordinary income, unchanged since 1978. A separate return gets half.

The SALT cap follows its own statute past the table (`tax.federal.salt_cap_statute`):
OBBBA §70120 raises the cap and the phase-down threshold 1% a year through 2029, and from
2030 the cap is $10,000 with no phase-down. The cap is per return (a joint return caps the
spouses' combined state and local taxes once), reduced by 30% of MAGI over the threshold
but not below $10,000. A separate return measures its MAGI against half of the threshold and
gets half of the cap that leaves. The Child Tax Credit amounts
are indexed (rounded down to $100, §24(i)); its $200k/$400k phase-out is not.

## Capital gains and dividends

`tax.federal.capital_gains` holds the preferential rate schedule for long-term
capital gains and qualified dividends, in the same `[lower, upper, rate]` shape as
the ordinary brackets. The gain is stacked *above* ordinary income: ordinary income
fills the 0% and 15% bands first, and the gain is taxed only in the band space that
remains, never at more than the ordinary rates would charge.

`accounts.brokerage.dividend_yield` splits a brokerage account's return into untaxed
price appreciation and a taxable qualified dividend that is reinvested at full basis.
The yield is carved *out of* the total return rather than added on top, so total
return is unchanged — only the tax character of that slice moves. It is `0` in the
packaged defaults, which keeps accounts pure-appreciation. A spec brokerage account's
`dividend_yield_pct` overrides it per account, and an account that leaves
`dividend_yield_pct` unset uses this configured value (so 0% unless a config or
scenario changes it).

States tax capital gains as ordinary income by default; set `capital_gains_taxable:
false` on a state pack for the exceptions. Qualified dividends are taxed either way.

## Retirement and health accounts

Contribution limits are enforced per person per year and reset at year end:

- `retirement.job_401k_contrib_limit` — the 402(g) elective-deferral limit (`base`, plus
  `catch_up_amount` from `catch_up_age`, or the larger `super_catch_up_amount` at ages 60-63), shared
  across all of a person's jobs, and the 415(c) `annual_additions_limit` that caps employee plus
  employer money (including after-tax contributions) per employer, at no more than the year's pay there. Catch-up
  deferrals are outside the 415(c) limit (§414(v)(3)(A)): from `catch_up_age`, those above `base` and those that
  the 415(c) limit has no room for, together up to the year's catch-up amount (26 CFR 1.414(v)-1(b)(1)). The rest share
  it in this order: the deferrals, the match, then after-tax contributions, which leave room for the deferrals and the match
  still to come that year at the current pay and elections. If more of them come (a deferral raised late in
  the year), after-tax money is returned. A `max` election is the room the year has left over the plan pay
  of the job's paychecks left (this month's included): set in January it is the limit over the year's pay,
  set mid-year it still reaches the limit by December when pay allows.
- The employer match counts the year's plan pay up to `compensation_limit`. Without a true-up it stops with the
  paycheck in which the year's pay reaches the limit; the deferrals go on.
- The pay limit applies to each plan on its own (26 CFR 1.401(a)(17)-1), and every job's 401(k) counts as its own plan, also
  when two jobs have the same `company`. A promotion entered as a second job with its own 401(k) therefore gets the limit
  twice in that year. Enter it as a raise of the same job if the plan stays the same.
- Jobs with the same `company` are one employer, with one 415(c) limit and one wage test for the Roth catch-up. Jobs with
  different `company` names count as separate employers, also where the law treats related companies, or two businesses
  with one owner, as one (§414(b), (c)): give such jobs the same `company`.
- From 2026 the catch-up of someone whose employer paid more than `roth_catch_up_wage_threshold` in payroll wages the year
  before is Roth: their pre-tax deferrals into the plan stop at `base`, and the rest goes to the Roth bucket, as a plan
  treats it (26 CFR 1.414(v)-2(c)(3)(i)(B)). Every modeled 401(k) takes Roth deferrals. (In a plan that does not, the law
  allows these employees no catch-up: give them a contribution within `base`.) The wages are those the employer paid in the
  run, so the rule starts in a run's second year, as in the second year with a new employer; a run that starts mid-year
  counts only the months it simulated. A solo 401(k) is not affected, since a business's profit is not wages.
- `retirement.ira.contribution_limit` — one limit shared by a person's Roth and Traditional
  IRAs, plus the year's `limit_ira_catch_up` from age 50.
  They take no more than the year's compensation, on a joint return the couple's (IRC §219(b)(1)(B) and (c), §408A(c)(2)):
  wages, and business profit less half the self-employment tax and the owner's own plan contributions, but not a pension,
  interest or Social Security. A non-resident alien's pay counts only for work done in the U.S. A contribution plan, a
  sweep or a dated contribution puts nothing in an IRA in a year in which nobody on the return has been paid, has a job
  still to pay, or may be paid by an event scheduled for later in the year (a new job, a severance, a marriage to somebody
  with a job, or a Python event, which does not say what it does). What a year puts in over its compensation goes back to
  the bank at the year end, the Roth IRA's first, and is not deducted; what was converted to a Roth IRA in the meantime
  comes out of that one, and that part of the conversion is not income. So does a Roth contribution over the income
  limit. The contribution comes out with its net income (IRC §408(d)(4); Treas. Reg. §1.408-11, the last contributions
  first), which is income of the year without the 10% additional tax. Money let in only because of a Python event is taken
  back during the year too, before any other retirement money, when the cash does not cover the bills and nobody on the
  return has been paid yet. The contributions of somebody who dies in the year keep their own limits, apart from a surviving
  spouse's; what is over them comes out of the account of whoever has the money by then, with its net income as theirs.
  In a run that starts within a year, that year's
  contributions are not held to the compensation, since the model does not know what was paid before the start. The
  validator warns of an IRA contribution that would put nothing in (`ira_without_compensation`).
- `accounts.hsa` — `contribution_limit` (self-only) or `contribution_limit_family`, plus
  `catch_up_amount` from `catch_up_age`. Employer contributions count against the same limit. It is
  one limit for all of a person's HSAs, and spouses of whom either has family coverage share one family limit
  (IRC §223(b)(5)): half each, or what the other's paychecks, plans and cash do not use, however late in the year the cash
  comes. An HSA inherited from a
  spouse takes contributions under the survivor's own coverage, which their own HSAs state. Both limits are
  prorated by the months of HDHP coverage an HSA states (`hdhp_start` / `hdhp_end`): a twelfth for each
  month covered (IRC §223(b)(2); Form 8889, lines 3 and 7). The last-month rule is not modelled (the
  engine has no testing period); an HSA without a coverage window is covered every month. A month the
  owner is entitled to Medicare is not eligible (§223(b)(7)): for an owner the household gives
  Medicare (`healthcare.medicare`), from the month of `healthcare.medicare.eligibility_age`.

Tax treatment follows the account type. Traditional IRA and personal HSA contributions are
deductible; pre-tax 401k, Traditional IRA and RMD distributions are ordinary income. Two
statutory additional taxes are settled as federal tax with the year's return:

- `retirement.early_withdrawal_penalty_rate` (10%) on pre-tax distributions and non-qualified
  Roth IRA earnings taken before `retirement.federal_retirement_age` (59.5). Exceptions such as
  age-55 separation and substantially equal payments are not modeled.
- `accounts.hsa.non_medical_penalty_rate` (20%) on non-medical HSA distributions before
  `accounts.hsa.non_medical_penalty_age` (65).

When a year's bills exceed the bank balance, settlement redeems non-reserve fixed income, sells
brokerage holdings, then draws pre-tax 401ks and Traditional IRAs, sizing the draw to cover the tax and
penalty it triggers; emergency reserves come last. A CD or an I bond cashed early is cashed for the bill and the interest
it forfeits. A traditional IRA distribution (or Roth conversion) is
tax-free in proportion to the owner's Form 8606 basis (`nondeductible_basis`) over the value of all their
traditional IRAs (the pro-rata rule), figured for the whole year at the year end as the form does: the basis includes the
year's own nondeductible contributions, and the value is that of December 31 with the year's distributions and conversions
added back, so a nondeductible contribution converted in the same year is not taxed twice, in whatever month. After-tax 401(k) money and Roth 401(k) money before 59.5 are taxed
on their earnings share.

What happens to these accounts when the owner dies, and where the ten-year rule for an heir other than the spouse is
simplified, is in [Modeling a household](modeling-a-household.md), under "Accounts left to someone other than a spouse".
`estate.inherited_pretax_mode: lump_sum` pays the pre-tax money out in the year of the death instead.

## Stock compensation

`equity_comp.default_schedule` names the vesting preset a `StockPlan` uses when it is
given no explicit schedule (`four_year`, `three_year`, `front_loaded`, `back_loaded`,
or `even`, which spans `equity_comp.default_vesting_years`). These are modeling
conventions rather than published figures, so they carry no `vintage` stamp.

## Housing, insurance and Social Security statement rules

| Config path | What it sets | Source |
|---|---|---|
| `tax.federal.mortgage_interest_debt_limit`, `mortgage_interest_grandfathered_debt_limit`, `mortgage_interest_grandfather_date` | $750,000 acquisition-debt limit; $1,000,000 for debt incurred on or before 2017-12 (months are compared). One limit for a joint return, half of it on a separate one; months with loans on other homes are figured apart | IRC §163(h)(3) |
| `tax.federal.mortgage_insurance` | The deduction for mortgage insurance premiums: from `first_year` (2026), `phaseout_rate` (10%) less for each `phaseout_step` ($1,000), or part of it, of AGI over `phaseout_start` ($100,000), half of both amounts on a separate return; contracts issued from `contracts_from_year` (2007) on | IRC §163(h)(3)(E), (F)(i)(III) |
| `housing.pmi_ltv_threshold`, `housing.pmi_termination_ltv` | PMI cancellation at 80% of the original value (the price, or the appraisal of a refinance), by balance, automatic termination at 78% of the original schedule (and at the term's midpoint) | 12 U.S.C. 4901-4902 |
| `social_security.full_retirement_age_by_birth_year` | `[first birth year, years, months]` rows. `SocialSecurity(fra_from_birth_year=False)` takes `social_security.normal_retirement_age` (67) for everyone instead | SSA OACT NRA table |
| `social_security.min_early_retirement_age` | 62: benefits start no earlier than the first month the person is 62 throughout (the birth month for a birthday, `Person.birth_day`, on the 1st or 2nd, else the month after; without a day of birth the month after), and the early reduction counts the months from that month to full retirement age; a person born on the 1st attains full retirement age and 70 a month before the birth month, and one born on January 1st takes the previous birth year's full retirement age; delayed credits count the whole months from full retirement age, or from insured status if later, to the first month of entitlement, up to 70; those of the year of the claim are paid from the next January, or from 70 | 20 CFR 404.311, 404.2(c)(4), 404.410, 404.313; POMS RS 00615.003 |
| `social_security.delayed_retirement_credit`, `delayed_retirement_credit_through_birth_year` | 8% a year; `[last birth year, percent a year]` rows for births before 1943 | 42 U.S.C. 402(w); 20 CFR 404.313 |
| `social_security.min_eligible_credits` | 40 credits; a benefit, its reduction and delayed credits start no earlier than the first month of the quarter of the last one, a year's credits going to its first quarters | 42 U.S.C. 402(a), 414(a); 20 CFR 404.110, 404.143, 404.145 |
| `social_security.spousal_benefit_percent` | half of the worker's PIA, less the person's own with their delayed credits (reduced 25/36 of 1% a month for 36 months, 5/12 beyond) | 42 U.S.C. 402(b), (k)(3), 402(q) |
| `social_security.survivor_min_age`, `survivor_max_reduction_percent`, `survivor_limit_percent` | a widow(er)'s benefit from 60, 28.5% off at 60 in equal monthly steps from full retirement age; after an early claim by the deceased, at most the larger of their benefit and 82.5% of their PIA; the couple were married for nine months, or have a child (`children[].other_parent` for one born before the wedding), or the survivor could have had a widow(er)'s benefit before the wedding, or the death was an accident, within three months of the injury, of somebody who could be expected at the wedding to live nine months (`accidental: true` on the `die` event, which also serves for one in the line of duty in the uniformed services) | 42 U.S.C. 402(e), 402(q)(1), 416(c), (g), (k); 20 CFR 404.335, 404.338, 404.410(c) |
| `social_security.earnings_test` | exempt amounts by year, the projection bases and the $1-for-$2 / $1-for-$3 ratios | SSA OACT rtea.html, rtdet.html |
| `insurance.pension.simplified_method_single`, `simplified_method_joint` | anticipated payments for recovering an employee's after-tax pension basis | IRS Pub. 575 Tables 1-2 |
| `insurance.pension.lump_sum_interest_rate` | rate for a lump sum's present value and the actuarial survivor reduction when a plan states neither (assumption) | — |

## Economy (inflation & returns)

A single `EconomyModel` per simulation supplies the year's economic rates —
inflation, wage growth, and the returns on cash, bonds, equities, and homes — to
every account, salary, spending, and housing object, so one coherent economic
assumption drives every rate. Configure it in
the `economy` section of the YAML (or via a scenario):

```yaml
economy:
  mode: fixed          # fixed | path | stochastic
  inflation: 3.0
  wage_growth: 3.0
  equity_return: 7.0   # brokerage / IRA / 529 default return
  bond_return: 3.0
  cash_yield: 3.0      # effective annual rate; bank account default interest
  home_appreciation: 4.0
```

Cash earns 3%: three-month Treasury bills averaged 3.4% from 1934 to November 2026 (FRED series TB3MS). It is what a
bank account without an `interest_pct` and the `cash` part of an allocation earn, and it is taxed as interest. A
checking account that pays nothing needs its own `interest_pct: 0`; `cash_yield: 0` makes all such cash earn nothing.
In stochastic mode set `stochastic.cash_yield_mean` (also 3%) instead.

- **`fixed`** — every year returns these constants.
- **`path`** — an explicit per-year series overrides individual years; unlisted
  years fall back to the fixed constants. Use it to model, e.g., a multi-year
  recession:

  ```yaml
  economy:
    mode: path
    paths:
      equity_return: {2027: -12.0, 2028: -4.0, 2029: 3.0}
  ```

- **`stochastic`** — equity, bond, and inflation are drawn as correlated normals
  (the rest independently) from the model's seeded RNG, so runs are reproducible
  under a fixed `seed`. Distribution parameters live under `economy.stochastic`.
  A month's cash yield is never drawn below zero, which adds about 0.03 percentage
  points a year to the packaged 3% mean (more for a mean nearer to zero: a mean of
  0 earns about 0.7%).
  The three correlations (`equity_bond_correlation`, `equity_inflation_correlation`,
  `bond_inflation_correlation`) may be anything from -1 to 1 as long as they fit
  together: with the packaged -0.1 and -0.2 for inflation, the correlation of
  equity and bonds can be from -0.9548 to 0.9948. A set no three series can have is
  an error (the validator's `impossible_correlations`). A stress test in which equity
  and bonds move as one (a correlation of 1) sets the other two as well, to the same
  value, such as 0.
  `autocorrelation` (`{equity_return: 0.1}`, default none) makes good and bad months
  cluster; the volatility is the configured one from the first month on. The
  correlations are those of the monthly shocks: two series with different
  autocorrelations `a` and `b` correlate less, by the factor
  `sqrt((1 - a^2)(1 - b^2)) / (1 - a b)`.
  The packaged `stochastic` scenario (`LifeModel(scenario="stochastic")`,
  `meta.scenario: stochastic` in a household spec, or `--scenario stochastic` on
  the command line) switches the mode on with these default parameters. Money
  typically grows by less than the mean it sets: see
  [Average return and growth](#average-return-and-growth).

**The market mortgage rate** (`mortgage_rate`, `model.economy.mortgage_rate(year, month)`) is
derived from the bond series in every mode and draws nothing of its own, so the other series and
the model's random stream are what they would be without it. The long rate is the yield the
bond series implies: its level is the bond series' long-run return (`bond_return`; in
stochastic mode `stochastic.bond_mean`), and each month the bond return's surprise against that
level moves it by `-surprise / bond_duration` (a bond returns about its yield less its duration
times the change in yield, so a year of high bond returns is a year of falling rates), its gap
from the level decaying by `persistence` a month. The mortgage rate is that long rate plus
`spread`, at least `floor`; in path mode `paths.mortgage_rate` entries (an annual rate, for a
year or a month) replace it. A fixed economy's rate is `bond_return + spread` (4.7%). The
defaults are modeling assumptions (the spread is about the long-run average of the 30-year fixed
rate over the 10-year Treasury yield); the realized history the backtest feeds has no mortgage
rates, so a backtest's rate stays at its level unless a path gives one. A `refinance` event
without `rate_pct` takes the rate in force in its month; new mortgages always state their own
rate.

```yaml
economy:
  mortgage:
    spread: 1.7         # percentage points over the long rate
    floor: 2.5          # percent
    bond_duration: 6.0  # years
    persistence: 0.98   # monthly
```

Each account/salary/spending/housing object still accepts an explicit rate that
overrides the economy (constructor argument wins); pass `None` to defer to the
economy.

Query rates directly with `model.economy.equity_return(year)`,
`model.economy.inflation(year)`, etc. Report balances in start-year terms with
`model.get_yearly_stat_df(..., real_dollars=True)`, which deflates every money
column by the economy's cumulative inflation, or with `model.run().real_terms()`
(also spelled `real_dollars()`), which deflates everything a run produced (model
and agent frames, ledger, events and tax returns) by the reporting currency's
CPI. See [the outputs glossary](outputs.md) for every output.

### Series per currency

The top-level series above are the **reporting currency's** (`USD` unless the
model sets `reporting_currency`). Another currency gets its own block under
`economy.currencies`, keyed by its ISO 4217 code. A block holds the same keys
as the top level (`mode`, the six rates, `paths` and `stochastic`), with the
same defaults. Those are assumptions for the United States (cash at 3%, inflation
at 3% and so on), so state each rate that differs in the currency's own market:

```yaml
economy:
  currencies:
    CAD:
      mode: fixed
      inflation: 2.0
      equity_return: 6.5
```

Every accessor takes a keyword-only `currency=` that defaults to the reporting
currency: `model.economy.inflation(2030, currency="CAD")`, `rate(name, year,
currency=)`, `monthly_rate`, `monthly_rates` and
`cumulative_inflation(year, month, currency=)`. Asking for a currency other than
the reporting one that has no block is an error
(`MissingCurrencyEconomyError`), and so is a block for the reporting currency
itself. A country's year table past its last published year is indexed by its
own currency's CPI. The U.S. table is built for every model (it carries the
neutral sections); in a model with no U.S. connection its dollar amounts tax no
one, and it is indexed by the reporting currency's CPI instead, so such a
household needs no USD series.

A currency's `stochastic` mode draws from its own random generator, seeded from
the model seed and the series name (`model.rng_for("economy:CAD")`). Only the
reporting currency draws from the model's main stream, so adding a currency, or
an FX pair, never changes the draws of a U.S.-only run. A block nothing reads
creates no generator and draws nothing.

### Exchange rates

`model.fx` (an `FxService`, owned by the economy) converts between currencies:

- `model.fx.rate(base, quote, year, month)`: units of `quote` per unit of
  `base` during that month (the current month by default);
- `model.fx.convert(amount, base, quote, when=(year, month))` (or
  `when="YYYY-MM"`; the current month by default);
- `model.fx.annual_average(base, quote, year)`: the mean of the year's twelve
  monthly rates, in that direction.

A currency's rate to itself is exactly `1.0` and needs no configuration. Every
other pair is a series under `economy.fx.pairs`, listed once as `BASE/QUOTE`;
the inverse is derived (`CAD/USD` is `1 / USD/CAD`). Two currencies with no pair
of their own convert through the reporting currency, and only through it: with
`USD` reporting and the pairs `USD/CAD` and `USD/EUR`, `rate("CAD", "EUR")` is
`rate("CAD", "USD") * rate("USD", "EUR")` in the same month. A direct pair, when
listed, always wins.

```yaml
economy:
  fx:
    cost_pct: 0.0          # the spread a conversion costs, percent of the amount
    pairs:
      USD/CAD:
        mode: stochastic   # fixed | path | realized | stochastic
        rate: 1.37         # CAD per USD at the model's first month
        volatility: 8.0    # annual volatility of the log rate, percent
        equity_correlation: {USD: -0.3}
        paths: {}          # PATH mode: {2027: 1.40, "2027-03": 1.41}
```

- **`fixed`**: every month is `rate`.
- **`path`**: `paths` sets the level of a listed year or month; an unlisted
  month falls back to its year's entry, then `rate`. So after the last listed
  period the pair returns to `rate`: to hold a level, list every year or set
  `rate` to it.
- **`realized`**: the packaged history (a month's rate, else the year's annual
  average, else `rate`): the tables in `config/data/realized_fx.yaml` and each
  registered country pack's `Country.realized_fx`, in the same format. A pair,
  or its inverse, belongs in one place: a pair found both in the file and in a
  pack, or both as itself and as its inverse, is an error naming the two
  sources. The file and the packaged packs hold no history, so this mode is an
  error for every pair: the validator reports it (`missing_fx_history`).
- **`stochastic`**: a monthly log random walk from `rate`. Each month's log
  change is the two currencies' inflation difference that month (relative
  purchasing power, so the real exchange rate has no drift), plus
  `volatility / sqrt(12)` times a standard normal shock. The shock is correlated
  with each listed currency's equity shock by `equity_correlation` (only
  currencies whose own economy is stochastic contribute; the squares must sum to
  at most 1). The walk draws from `model.rng_for("fx:USD/CAD")`.

`cost_pct` is read by the currency-conversion helper; it defaults to
`0.0`.

### Markets

An investment's asset class has a market. `asset_class="equity"` (or `bond`,
`cash`), and the same key in an `allocation`, means that class in the **home
market of the account's currency**: a dollar account earns the dollar series,
a CAD account the `CAD` block's. A key may name a country's market instead:
`"equity:US"`, `"bond:CA"`. A market in the account's currency earns that
currency's rate unchanged. A market in another currency earns, in the account's
currency, each month

```text
(1 + r_market) * (fx_t / fx_{t-1}) - 1
```

where `r_market` is the market currency's monthly rate
(`economy.monthly_rate("equity_return", currency=...)`) and `fx` is the
account's currency per unit of the market's currency
(`model.fx.rate(market, account)`) this month and last month. A Canadian
holding an S&P 500 fund in a CAD account therefore gets the U.S. return plus
the currency move. Drift and the year-end rebalance treat each key as its own
sleeve, so `{equity: 60, "equity:US": 40}` drifts with the two returns and is
reset to 60/40 each December. The validator rejects a market whose country is
unknown (`unknown_market`), whose currency has no economy series
(`missing_market_series`), or, in another currency than the account's, with no
exchange rate to it (`missing_fx_pair`). The helpers are in
`life_model/markets.py`.

## Average return and growth

In `fixed` mode a return is a growth rate: at `equity_return: 7.0` money grows by exactly 7% every
year. In `stochastic` mode `equity_mean: 7.0` is the average of the single years' returns
(the *arithmetic* average), and money that goes up and down typically grows by less than that
average: 50% up and then 50% down averages zero and leaves 75 cents of a dollar.

With the packaged settings, a mean of 7% and a volatility of 15%, the typical (median) growth over a
long run is about **5.8% a year**. The gap is about half the squared volatility:

| Series | Mean | Volatility | Median growth a year |
| --- | --- | --- | --- |
| `equity` | 7% | 15% | 5.8% |
| `bond` | 3% | 5% | 2.9% |
| `home_appreciation` | 4% | 6% | 3.8% |

So the median of a Monte Carlo run usually lies below the fixed run of the same household: $100,000 left in
stocks for 30 years becomes $761,000 in a fixed run and about $545,000 in the median trial. The *average*
of the trials does grow by 7% a year, pulled up by a few very good ones.

Which figure to enter depends on where yours comes from:

- **An average of yearly returns** goes into `equity_mean` as it is.
- **A long-run compound growth rate** (an "annualized" return, the CAGR of an index or a fund's 10-year
  return) goes into `equity_return` for fixed runs as it is. For random runs raise `equity_mean`, so that the
  median trial grows at your figure: by `(1 + rate / 100) * volatility^2 / 200` points. For 7% a year at a
  15% volatility that is 1.2 points: enter 8.2.

`stochastic` mode reads the means under `economy.stochastic`, never `equity_return` and the other fixed
rates, so set both when a household is run both ways. In a household spec:

```yaml
economy:
  equity_return_pct: 7.0    # fixed runs grow by 7% a year
  stochastic:
    equity_mean_pct: 8.2    # the median random run grows by about 7% a year
```

An account with a number for `growth_pct` grows at that rate in both modes.

## Monte Carlo studies

Run many trials that differ only in their random draws and aggregate the results
with the `MonteCarlo` runner. The factory must be a picklable top-level callable
so trials can run in worker processes (it falls back to sequential execution
otherwise). When the worker pool itself fails, for example because a worker
lacks something registered only in the parent process, every trial runs again
in the parent with a `RuntimeWarning` naming the error:

```python
from life_model import MonteCarlo, LifeModel


def build(seed):
    model = LifeModel(seed=seed, scenario="stochastic")  # a stochastic-economy scenario
    # ... construct the family, jobs, and accounts ...
    return model


result = MonteCarlo(build, n=1000, seed=42).run()
result.success_rate(lambda row: row["Bank Balance"] > 0)  # probability of not running out
result.percentiles("Bank Balance", [10, 50, 90])  # fan-chart frames: columns p10, p50, p90 (p97.5 for 97.5)
result.fan_chart("Bank Balance")  # matplotlib fan chart
```

For a household spec, the command line does this in one step:
`life-model montecarlo SPEC --scenario stochastic --n 1000 --seed 42` (or
`life_model.api.run_montecarlo(spec, n=1000, scenario="stochastic", seed=42)`);
see [the command line reference](cli.md). `run_montecarlo` writes the
household's default country into the spec it hands the trials
(`meta.default_country`, else the registry's default in the calling process),
so a worker process, which imports the country packs afresh, builds the same
household as `workers=1`.

Per-trial seeds are derived deterministically from the master `seed`, so a study
is reproducible; `result.seeds[i]` rebuilds trial `i`. Pass `keep_agent_frames=True`
and/or `keep_events=True` to keep each trial's agent frame and events, convert with
`result.real_terms()`, and save with `result.to_parquet(directory)` (needs the
`parquet` extra) / `MonteCarloResult.load(directory)`.
