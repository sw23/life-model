# What life-model covers

Every financial component the package models, by area. The account, tax and health rules on this page are those of the U.S.; a
household in Ontario, Canada has its own ([Canada](countries.md#canada)).

## Core Components
- **Family & Person Models** - Multi-person households with individual financial profiles
- **Children** - Dependents with education and care costs
- **Jobs** - Employment with salary progression and benefits
- **Stock Compensation** - RSU grants with multi-year vesting schedules

## Accounts & Investments
- **Bank Accounts** - Checking/savings with interest
- **401k Plans** - Traditional and Roth with employer matching, one elective limit across jobs, 415(c) cap
- **Traditional & Roth IRAs** - Deductible Traditional IRAs with RMDs; Roth IRAs drawn basis-first; one shared limit, held to the year's compensation; Form 8606 at the year end for after-tax money, conversions and distributions
- **HSA** - Deductible, invested, one limit for a couple's family coverage, catch-up; non-medical withdrawals taxed
- **529 Plans** - Education savings accounts
- **Brokerage Accounts** - Taxable investment accounts
- **Pensions** - Defined benefit retirement plans with vesting, accrual formula, COLA and survivor elections
- **Trust Accounts** - Revocable and irrevocable trusts for estate planning

## Insurance & Protection
- **Life Insurance** - Term and whole life policies with loans
- **General Insurance** - Health, auto, home, umbrella insurance
- **Long Term Care Insurance** - Coverage for nursing home, assisted living, and in-home care
- **Annuities** - Fixed, variable and immediate annuities, paid for one life, for two (joint and survivor, priced and taxed over both lives), with a period certain or over the life expectancy
- **Social Security** - Retirement, spousal and widow(er)'s benefits, early and delayed claims, the earnings test and repayment of what it charges

## Debt Management
- **Student Loans** - Education debt with various repayment options
- **Car Loans** - Auto financing
- **Credit Cards** - Revolving debt with interest calculations
- **Mortgages** - Home loans (integrated with housing model)

## Tax System
- **Federal Taxes** - Complete income tax calculations with brackets
- **State Taxes** - Per-state, per-year tax packs for 19 states (brackets by filing status or flat rate, exemptions and credits, retirement exclusions, SALT integration), residency timelines with part-year returns; an unknown state is an error
- **FICA Taxes** - Social Security and Medicare taxes
- **Capital Gains** - Short-term and long-term capital gains
- **Required Minimum Distributions (RMDs)** - From 401ks and Traditional IRAs, over the Uniform Lifetime Table or, with a spouse more than ten years younger who inherits the account, the Joint and Last Survivor Table
- **Early-Withdrawal Penalties** - 10% before 59½ on pre-tax and non-qualified Roth IRA draws; 20% on non-medical HSA draws before 65
- **Deductions** - Standard deduction with the §63(f) amount for 65+, OBBBA senior deduction, itemized (SALT cap schedule, mortgage interest on up to two homes, mortgage insurance from 2026 (premiums, and what is paid at once when the loan is made), medical with long-term care premiums, charity at 60% cash / 30% appreciated property with carryovers; 2026 floor, non-itemizer deduction and §68 limit), whichever of the two gives the lowest total tax with the alternative minimum tax and the credits counted (spouses filing separately choose together), QBI (§199A) and net operating losses (§172) with their carryforwards, student loan interest and IRA deduction phase-outs
- **Credits** - Child tax credit and credit for other dependents (Schedule 8812 with the additional child tax credit), earned income credit, child and dependent care credit with dependent-care FSAs, credit for the elderly (Schedule R, 65 and over), American opportunity / lifetime learning credits (529 coordination), saver's credit, prior-year minimum tax credit; each on its own Form 1040 / Schedule 3 line
- **Alternative Minimum Tax** - Form 6251 with capital-gain rates, incentive stock option exercises, and the minimum tax credit carryforward
- **Self-Employment** - Schedule C profit, self-employment tax sharing the wage base with W-2 wages, SEP and solo 401(k) contributions, QBI deduction
- **Kiddie Tax** - A child's interest and dividends on the parents' return (Form 8814)
- **Charitable Distributions** - Qualified charitable distributions from IRAs counting toward the RMD, less the IRA contributions deducted from 70½ on; gifts of appreciated shares at fair market value
- **Withholding & Estimated Payments** - Pub. 15-T paycheck withholding (supplemental rates for bonuses and RSU vests, per-employer FICA, state), quarterly estimates (fixed, safe harbor or this year's income), the balance due or refund settled in April, the Form 2210 penalty; opt-in (the default is a December lump)
- **ACA Premium Tax Credit** - Form 8962 for marketplace coverage, with advance payments and repayment limits by year
- **Filing Statuses** - Single, joint, separate, head of household (a child or a qualifying relative such as a parent), qualifying surviving spouse

## Housing & Lifestyle
- **Home Ownership** - Purchase, mortgage, appreciation, and selling
- **Rental Housing** - Apartment leasing with rent increases
- **Life Events** - Marriage, retirement, career changes, and mortality (stochastic or fixed-age death)

## Healthcare & Aging
- **Medicare Coverage** - Part B and Part D premiums with IRMAA income surcharges (MAGI and filing status of the return two years back; a run's first two years read its first year's); Part A is premium-free
- **Long-Term Care Services** - Seeded care-need hazard with care episodes and annual costs, offset by LTC insurance
- **Medical Expense Modeling** - Age-related healthcare cost increases with medical inflation above CPI
- **Chronic Care Management** - Ongoing medical conditions and treatment costs (modeled via the age-band cost curve)
- **Prescription Drug Coverage** - Medicare Part D premium and IRMAA surcharge (modeled via Part D; supplemental plans not itemized)

## Giving & Legacy
- **Charitable Giving** - Tax-deductible donations with itemized deduction support
- **Donor Advised Funds** - Charitable investment accounts with growth, fees, and distributions
- **Estate Planning** - Mortality-driven death, spousal/beneficiary estate transfer, per-account beneficiary designations, estate tax, revocable/irrevocable trusts, and the SECURE Act 10-year rule for an inherited 401(k) or IRA, pre-tax (with its after-tax money) and Roth, the same ten years for every heir other than the spouse ([where that differs from the law](modeling-a-household.md)); an HSA left to such an heir ends as their income (trust income is untaxed until distributed — no compressed trust brackets)
- **End of Life Care** - Long-term care facilities and a final-year medical expense spike charged to the estate
- **Funeral and Final Expenses** - Funeral cost charged against the estate before transfer and estate tax

## Advanced Features
- **Economic Scenarios** - Configurable market conditions (recession, inflation, etc.)
- **Payment Services** - Intelligent bill payment with account prioritization
- **Tax Optimization** - Strategic withdrawal and contribution planning
