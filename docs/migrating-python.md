# Migrating Python code

This page is for anyone with Python code written for life-model 0.6.0 or earlier. It covers two things:

- [Import paths](#import-paths): the U.S. code is in `life_model.countries.us`. The old paths still work, with a warning, and
  the commands below rewrite them.
- [Classes and arguments](#classes-and-arguments): what 0.7.0 renamed or removed. Code that uses an old name has to
  change before it runs on 0.7.0.

Spec files have a script of their own: see [Migrating household specs](migrating-specs.md). Changes in what the model
computes are in [Upgrading](upgrading.md).

## Import paths

In 0.6.0 the U.S. code moved out of the general modules into the U.S. pack, `life_model.countries.us`. Only the place
changed: an old path gives the same module object as the new one, so results and `isinstance` checks are the same
whichever you import.

The old paths still work in 0.7.0, but importing one raises a `DeprecationWarning` that names the new path. Switch now, for
two reasons:

- The next minor release removes them.
- A type checker or an editor reads the source without running it, and sees no names in an old path. It reports
  `from life_model.account.job401k import Job401kAccount` as an error although it runs.

### Find the old paths

Python hides most of these warnings: it shows one only when the script you run does the import itself, not when a module it
imports does. To stop at each old path instead, turn life-model's warnings into errors:

```bash
python -W "error:life_model:DeprecationWarning" your_script.py
pytest -W "error:life_model:DeprecationWarning"
```

The error names the old path and the new one:

```text
DeprecationWarning: life_model.tax.federal is deprecated since 0.7.0; import life_model.countries.us.tax.federal instead
```

It stops at the first one. The next two sections change them all, and running the same command again then checks your work.

### Rewrite the module paths

Save these rules as `imports.sed`:

```sed
s/life_model\.tax\.(amt|credits|deductions|federal|fica|household|payments|ptc|qbi|return_record|self_employment|state|tax)([^A-Za-z0-9_]|$)/life_model.countries.us.tax.\1\2/g
s/life_model\.account\.(job401k|hsa|inherited)([^A-Za-z0-9_]|$)/life_model.countries.us.agents.\1\2/g
s/life_model\.account\.traditional_IRA([^A-Za-z0-9_]|$)/life_model.countries.us.agents.traditional_ira\1/g
s/life_model\.account\.roth_IRA([^A-Za-z0-9_]|$)/life_model.countries.us.agents.roth_ira\1/g
s/life_model\.dependents\.plan529([^A-Za-z0-9_]|$)/life_model.countries.us.agents.plan529\1/g
s/life_model\.insurance\.social_security([^A-Za-z0-9_]|$)/life_model.countries.us.agents.social_security\1/g
s/life_model\.healthcare\.medicare([^A-Za-z0-9_]|$)/life_model.countries.us.agents.medicare\1/g
s/life_model\.limits([^A-Za-z0-9_]|$)/life_model.countries.us.accounts\1/g
s/life_model\.people\.(mortality|tax_unit)([^A-Za-z0-9_]|$)/life_model.countries.us.\1\2/g
s/life_model\.reconciliation([^A-Za-z0-9_]|$)/life_model.countries.us.reconcile.reconciliation\1/g
s/life_model\.work\.payroll([^A-Za-z0-9_]|$)/life_model.countries.us.payroll_deductions\1/g
s/life_model\.services\.(payment_service|tax_calculation_service)([^A-Za-z0-9_]|$)/life_model.countries.us.services.\1\2/g
```

Commit your work, then run them on your code from the top of its repository, and look at what changed:

```bash
git ls-files -z '*.py' '*.ipynb' | xargs -0 sed -E -i.bak -f imports.sed
git diff
```

`sed` keeps each original as `<file>.bak`; delete those when you are done. The rules change every place a path is written
in full, `mock.patch("life_model.tax.federal.name")` included, and running them twice does no harm.

### Change the rest by hand

The rules leave two kinds of import alone.

**A module imported from its package.** List the candidates:

```bash
git grep -nE 'from life_model(\.(account|dependents|healthcare|insurance|people|services|tax|work))? import' -- '*.py' '*.ipynb'
```

Of those lines, change the ones that import a module in "Modules that moved" below. Modules that shared an
import can now be in different packages:

```python
# Before
from life_model.tax import federal, income
from life_model.account import roth_IRA
from life_model import limits

# After
from life_model.countries.us.tax import federal
from life_model.tax import income
from life_model.countries.us.agents import roth_ira
from life_model.countries.us import accounts as limits
```

**A name that moved out of a module that stayed.** List the candidates:

```bash
git grep -nE 'life_model\.(base_classes|config\.models|config\.financial_config|dependents|healthcare|housing\.home|policies|tax\.income)([^A-Za-z0-9_.]|$)' -- '*.py' '*.ipynb'
```

Of those lines, change the ones that use a name in "Names that moved" below, and leave the other names where
they are:

```python
# Before
from life_model.policies import ContributionPlan, RothConversionPolicy

# After
from life_model.countries.us.policies import RothConversionPolicy
from life_model.policies import ContributionPlan
```

### Modules that moved

| Old path | New path |
|---|---|
| `life_model.tax.amt` | `life_model.countries.us.tax.amt` |
| `life_model.tax.credits` | `life_model.countries.us.tax.credits` |
| `life_model.tax.deductions` | `life_model.countries.us.tax.deductions` |
| `life_model.tax.federal` | `life_model.countries.us.tax.federal` |
| `life_model.tax.fica` | `life_model.countries.us.tax.fica` |
| `life_model.tax.household` | `life_model.countries.us.tax.household` |
| `life_model.tax.payments` | `life_model.countries.us.tax.payments` |
| `life_model.tax.ptc` | `life_model.countries.us.tax.ptc` |
| `life_model.tax.qbi` | `life_model.countries.us.tax.qbi` |
| `life_model.tax.return_record` | `life_model.countries.us.tax.return_record` |
| `life_model.tax.self_employment` | `life_model.countries.us.tax.self_employment` |
| `life_model.tax.state` | `life_model.countries.us.tax.state` |
| `life_model.tax.tax` | `life_model.countries.us.tax.tax` |
| `life_model.account.job401k` | `life_model.countries.us.agents.job401k` |
| `life_model.account.traditional_IRA` | `life_model.countries.us.agents.traditional_ira` |
| `life_model.account.roth_IRA` | `life_model.countries.us.agents.roth_ira` |
| `life_model.account.hsa` | `life_model.countries.us.agents.hsa` |
| `life_model.account.inherited` | `life_model.countries.us.agents.inherited` |
| `life_model.dependents.plan529` | `life_model.countries.us.agents.plan529` |
| `life_model.insurance.social_security` | `life_model.countries.us.agents.social_security` |
| `life_model.healthcare.medicare` | `life_model.countries.us.agents.medicare` |
| `life_model.limits` | `life_model.countries.us.accounts` |
| `life_model.people.mortality` | `life_model.countries.us.mortality` |
| `life_model.people.tax_unit` | `life_model.countries.us.tax_unit` |
| `life_model.reconciliation` | `life_model.countries.us.reconcile.reconciliation` |
| `life_model.work.payroll` | `life_model.countries.us.payroll_deductions` |
| `life_model.services.payment_service` | `life_model.countries.us.services.payment_service` |
| `life_model.services.tax_calculation_service` | `life_model.countries.us.services.tax_calculation_service` |

`life_model.tax` keeps the income vocabulary that every country shares (`life_model.tax.income`) and the bracket engine
(`life_model.tax.brackets`).

### Names that moved

| Old module | Names | New module |
|---|---|---|
| `life_model.config.models` | The U.S. config models, listed below | `life_model.countries.us.config` |
| `life_model.config.financial_config` | `YEAR_ONLY_FEDERAL_FIELDS` | `life_model.countries.us.config` |
| `life_model.base_classes` | `RetirementAccount`, `TaxAdvantagedAccount` | `life_model.countries.us.agents.base` |
| `life_model.policies` | `RothConversionPolicy`, `bracket_top`, `conversion_room`, `convert_to_roth` | `life_model.countries.us.policies` |
| `life_model.healthcare` | `Medicare` | `life_model.countries.us.agents.medicare` |
| `life_model.dependents` | `Plan529` | `life_model.countries.us.agents.plan529` |
| `life_model.housing.home` | `qualified_residence_interest` | `life_model.countries.us.person_rules` |
| `life_model.tax.income` | `NET_INVESTMENT_TYPES`, `NON_TAXABLE_TYPES`, `PREFERENTIAL_TYPES`, `US_TAX_CURRENCY`, `entry_in_usd` | `life_model.countries.us.income_rules` |

`from life_model import FilingStatus` stays as it is: the names of `life_model` itself are permanent.

Five names moved or went in 0.6.0 without a stand-in at the old place, so code written for 0.5.0 that uses one fails at once:

| 0.5.0 | Now |
|---|---|
| `life_model.invariants.fica_wage_base` | `life_model.invariants.payroll_maximums`, for every country's payroll items. The violations of the U.S. Social Security maximum are still named `fica_wage_base` |
| `life_model.spec.events.BUILD_TIME_ACTIONS` | `life_model.spec.events.is_build_time(event)` |
| `life_model.spec.builder.FIRST_EARNINGS_YEAR` | The same name in `life_model.countries.us.spec_builders` |
| `life_model.work.job.AFTER_TAX_401K_CAUSE`, `SELF_EMPLOYED_EMPLOYER_CAUSE` | The same names in `life_model.countries.us.employer_plans` |

The names that moved from `life_model.config.models`:

```text
AMTYear, AccountsConfig, AdditionalStandardDeduction, CTCPhaseoutStartConfig, CharitableConfig,
CreditStatuteConfig, DEFAULT_STATE_KEY, DebtConfig, DependentCareYear, DependentsConfig, EITCYear,
EarningsTestConfig, EducationCreditsConfig, ElderlyCreditConfig, EstateConfig, EstimatedTaxConfig,
FICATaxConfig, FederalTaxConfig, FinancialConfigModel, HSAAccountConfig, HealthcareConfig, HousingConfig,
IRAConfig, IRAPhaseoutsYear, InsuranceConfig, Job401kContribLimitConfig, KiddieTaxYear, LTCPremiumLimit,
MedicaidLTCConfig, MedicalCostBandConfig, MedicareConfig, MedicareIRMAATierConfig, MedicareThresholdConfig,
MedicareYear, MortgageInsuranceConfig, NIITConfig, PensionConfig, Phaseout, Plan529Config, PovertyLine,
PremiumTaxCreditYear, QBIYear, RepaymentAssistancePlanConfig, RetirementConfig, STATE_BRACKET_STATUSES,
SaltCapStatuteConfig, SaltCapYear, SaversCreditYear, Section121ExclusionConfig, SelfEmploymentTaxConfig,
SeniorDeductionConfig, SocialSecurityBenefitTaxationConfig, SocialSecurityConfig, StandardDeductionConfig,
StateCreditPhaseout, StateFilerAge, StateRetirementExclusion, StateSeniorDeduction,
StateStandardDeductionConfig, StateTaxConfig, StateTaxPack, StudentLoanConfig, StudentLoanPhaseoutYear,
TaxBracketsConfig, TaxConfig, USConfigModel, USLongTermCareConfig, US_STATE_CODES, UnknownStateError,
WithholdingTable, WithholdingYear, YEAR_ONLY_FEDERAL_FIELDS, YearlyTaxParameters
```

## Classes and arguments

These changed in 0.7.0. Unless the table says otherwise, the old name is gone: passing it to a constructor, calling it or
reading it raises an error, so running your code finds most of them. Two kinds of use raise nothing. Search your code for
these:

- **Setting an attribute that is gone**, such as `person.widowed_year = 2025` or `home.down_payment = 60000`. Python
  creates the attribute, and nothing reads it.
- **An `isinstance` check on a debt.** `isinstance(bridge, HomeEquityLine)` is now False.

Constructor arguments that were renamed before 0.6.0 are in [Upgrading](upgrading.md).

Code that builds specs as dicts can call `migrate_data(data)` (`life_model.spec.migrate`), which returns the new data and
the list of changes. `migrate_text(text)` does the same for the text of a file.

### Household specs built in Python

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
| `spec.people[0].housing[0].down_payment`, `.closing_cost_pct`, `.purchase` | `BuyHomeEvent(down_payment=, closing_cost_pct=)` |
| `spec.people[0].unpaid_bills_debt` | The `UnpaidBills` item of `spec.people[0].debts` |
| `schema.HomeCashFunding(down_payment_fraction=0.35)`, `schema.MortgagePrepaymentEvent(cash_fraction=0.5)` | `cash_pct=35`, `cash_pct=50`: percents. In the engine, `cash_funded_down_payment(down_payment_fraction=)` and `Mortgage.prepay_surplus(cash_fraction=)` are still shares from 0 to 1 |
| `schema.Donation(tax_deductible=)` | `schema.Donation(qualified_charity=)` |
| `EventTiming.resolve_month(at, person)` | `EventTiming.month_of(event)`. `year_of`, `month_of`, `resolve` and `depth` no longer take `stack=` |

### Actual records

| 0.6.0 | 0.7.0 |
|---|---|
| `ActualRecords(form_1040=, returns=, w2=, form_1099=)`, `records.all_returns()` | `ActualRecords(documents=[...])` |
| `life_model.spec.actuals`: `W2`, `InformationReturn`, `ReturnActuals` | `life_model.countries.us.reconcile.actuals.models()`: `W2`, `InformationReturn`, `Form1040` |
| `life_model.spec.actuals`: `FORM_1040_LINES`, `SCHEDULE_LINES`, `W2_BOXES`, `FORM_1099_BOXES`, `LINE_TABLE_YEARS`, `line_table_year`, `unknown_lines` | `life_model.countries.us.reconcile.actuals` |
| `life_model.spec.actuals.StateReturnActuals` | Gone as a name: give `state_return` of a `Form1040` as a dict |

(homes-and-debt)=

### Homes and debt

| 0.6.0 | 0.7.0 |
|---|---|
| `Home(pmi=, pmi_monthly=)` (engine) | `Mortgage(pmi=, pmi_monthly=)` |
| `Home(down_payment=60000, purchase=True, closing_cost_percent=3, cash_only=True)` (engine) | `Home(purchase=HomePurchase(down_payment=60000, closing_cost_pct=3, cash_only=True))`; without `purchase`, the home is already owned |
| `Home(person, "House", 300000, 3.0, 60000, mortgage, expenses)` | `Home(person, "House", 300000, value_growth_pct=3.0, mortgage=mortgage, expenses=expenses)`: only the first three can go without a name |
| `home.down_payment`, `home.closing_cost_percent` | `home.purchase.down_payment`, `home.purchase.closing_cost_pct` (`home.purchase` is None for a home not bought in the run) |
| `Mortgage(renewal_state=MortgageRenewalState(...))` | `Mortgage(original_schedule=OriginalSchedule(...), acquisition_debt=, grandfathered_debt=)` |
| `isinstance(bridge, HomeEquityLine)`, `bridge.make_payment()`, `bridge.charge()` | A `DatedBridgeLine` is a `Debt` (`life_model.debt.base`), not a home equity line: use `draw(amount, when=)` and `repay(when)` |
| `line.sale_payoff_amount(when)`, `line.pay_off_from_sale(cause, when=)` | `line.payoff_amount(when)`, `line.lien.pay_off(cause, when=)` |
| `line.secured_by` | `line.home` |
| `line.grandfathered_cap` of a `HomeEquityLine` | Gone. It was always 0: a home equity line has no part under the older limit |
| `life_model.debt.bridge.BRIDGE_INTEREST_MODES` | `ACTUAL_DAYS_MODES` in `life_model.debt.interest` |
| `student_loan.repayment_plan = ...` | Read-only: give the plan when the loan is made |
| `isinstance(x, (Loan, RevolvingDebt))` | `isinstance(x, Debt)`, any debt |

### Insurance and health costs

| 0.6.0 | 0.7.0 |
|---|---|
| `Insurance(person, insurance_type=InsuranceType.AUTO, ...)` (engine) | `Insurance(person, coverage=InsuranceType.AUTO, ...)`; the old name works for one release, with a warning |
| `Insurance(person, InsuranceType.HEALTH, ..., oop_max_annual=)` (engine) | `Insurance(person, HealthCoverage(oop_max_annual=), ...)`: the terms of a health, disability or long-term care policy are on its coverage (`life_model.insurance.coverage`) |
| `Insurance(benefits_taxable=)` | `DisabilityCoverage(premiums_pretax=)` |
| `policy.marketplace`, `policy.elimination_months` and the other terms | `policy.coverage.marketplace`, `policy.coverage.elimination_months` |
| `policy.claim_limit`, `.out_of_pocket(gross)`, `.caps_medical_costs`, `.lifetime_benefit_remaining`, `.benefit_growth_factor`, `.ptc_months` | The same names on `policy.coverage` |
| `policy.start_disability_claim()`, `.disability_claim`, `.stat_disability_benefits` | `policy.coverage.open_claim()`, `.claim`, `.benefits_paid` |
| `MedicalCosts.health_policy()` | `MedicalCosts.health_coverage()` |

### Jobs and stock plans

| 0.6.0 | 0.7.0 |
|---|---|
| `Job(kind="self_employed", expenses_annual=, sep_account=, plan_contribution_percent=, sstb=)` | `Job(pay=BusinessProfit(expenses_annual=, sep_account=, plan_contribution_percent=, sstb=))` (`life_model.work.pay`) |
| `job.kind == "self_employed"`, `job.kind == "w2"` | `job.self_employed`, `not job.self_employed` |
| `job.sep_account`, `job.net_profit()` and a business's other terms | `job.pay.sep_account`, `job.pay.net_profit` |
| `Job.KINDS` | Gone: how a job pays is its `pay` |
| `job.withhold(regular, supplemental, payroll_wages, prior_payroll_wages)` | `job.withhold(regular, supplemental, payroll_wages)`: what the employer paid before is read from `job.employer_pay`. For a payment beside the month's paycheck, such as a stock vest, add `separate=True` |
| `job.post_withholding(items, bank, cause, supplemental=, payroll_wages=)` | `job.post_withholding(items, bank, cause)` |
| `StockPlan(job, espp=ESPP(contribution_pct=10))` | `ESPP(job, contribution_pct=10)`, read back as `job.espp` |
| `plan.espp_discount_total` | `job.espp.discount_total` |
| `life_model.work.stock.ESPP_ANNUAL_LIMIT`, `ESPP_MAX_DISCOUNT_PCT` | `job.stock_purchase_limits()`, the limits of the job's country (None without any); the U.S. ones are `value_annual` and `discount_pct` of `life_model.countries.us.tax_system.STOCK_PURCHASE_LIMITS` |

### Accounts

| 0.6.0 | 0.7.0 |
|---|---|
| `ira.take_remaining_rmd()`, `ira.rmd_remaining()`, and the same on a 401(k) | `account.minimum.pay_rest()`, `account.minimum.remaining()` (`life_model.account.required`). `account.rmd_for_year` still works |
| `traditional_ira.contribution_basis` | `traditional_ira.nondeductible_basis`: a deducted contribution was never basis |
| `roth_ira.conversions` (a list) | `roth_ira.conversions.lots` (`life_model.countries.us.agents.roth_ira.Conversions`) |
| `TaxAdvantagedAccount(basis=1000)` in your own subclass | `basis=ContributionsFirst(1000)` (`life_model.account.basis`) |
| `plan_401k.roth_basis = ...`, `.after_tax_basis = ...`, `plan_529.total_earnings = ...` | Read-only: set `plan_401k.roth.basis.amount`, `plan_401k.after_tax.basis.amount` or `plan_529.total_contributions` |
| `plan_401k.employer_match(deferred, pay)`, `.company_match(deferred)` | `plan_401k.match.on(deferred, pay)` (`life_model.work.employer_match`) |
| `plan_401k.is_match_vested`, `.vest_match()` | `plan_401k.match.is_vested(plan_401k.years_of_service)`, `plan_401k.match.vest(plan_401k.years_of_service)` |
| `account.is_rmd_eligible` | `account.rules.required_withdrawals is not None` |
| `account.tax_treatment`, `TaxTreatment`, `BY_TAX_TREATMENT` | `account.treatment()`, the U.S. treatment of the account's kind |

### People, taxes and elections

| 0.6.0 | 0.7.0 |
|---|---|
| `Donation(tax_deductible=)` | `Donation(qualified_charity=)` |
| `heir.income.absorb(person.income)` | Nothing: whoever died is in the heir's `final_returns`, and their own return is filed |
| `qbi_deduction(sstb=, w2_wages=, ubia=)` | `qbi_deduction(sstb_qbi=)`: the part of the income from service businesses. No business in the model pays wages or holds property |
| `life_model.registry.JobRegistry` and the other registry classes | `life_model.registry.PersonRegistry` |
| `SocialSecurity.survivor_pia_floor` | `SocialSecurity.survivor_benefits`; `survivor_floor` can only be read |
| `SocialSecurity.earnings_test_withholding()` | Nothing to call: the year-end test charges the excess to the year's checks (`SocialSecurity.months_charged`), and `SocialSecurity.withholding_due` is what is still to be withheld |
| `Person(widowed_year=2025)` | `person.spouse_death_year = 2025` |
| `Person(estimated_payments=EstimatedPayments(...))` | `person.estimated_payments = EstimatedPayments(...)` |
| `child.aotc_years_claimed` | `life_model.countries.us.profile.student_record(child).aotc_years_claimed` |
| `donation.make_qcd(ira, room)`, `donation.qcd_this_year` | `donation.give_from(account, room, cause=)`, `us_profile(person).charitable_distributions_ytd` |
| `income.amt_adjustments["iso"]`, `income.add_amt_adjustment(amount)` | `income.memos["iso_spread"]`, `income.add_memo("iso_spread", amount)` |
| `income.dependent_care_benefits` | `income.memos["dependent_care_benefits"]` |
| `profile.elections["feie"] = True` | `profile.elect("foreign_earned_income_exclusion", first_year=2031, last_year=2036)` |
| `profile.elections["us_joint_election"] = True` | `profile.elect("nonresident_spouse_as_resident")` |
| `profile.elections.get(name)` | `profile.election(name, year)` |
| `profile.elections["section_3121l_affiliates"] = ["DE"]` | `Job(..., covered_by_agreement=["US"])` |
| `life_model.countries.us.cross_border.us_setting(person, name)` | `us_election(person, name, year)` |
| `ForeignIncomeExclusion.elected(person, country)` | `ForeignIncomeExclusion.elected(person, country, year)` |

(what-else-you-may-notice)=

### What else you may notice

The `Type` column of the agent frame is the class name, so it now reads `ESPP` for a stock purchase plan, which was part
of a `StockPlan`. A job with both grants and a purchase plan has a row for each.

A required minimum distribution's event is in the reporting currency (a U.S. account's used to be in dollars whatever the
model reported in), and an account that changes hands during the year has one event for each person who was paid.

In a model built with constructors, the lists of a person's like things are put in the order they are drawn or charged in
when the first month begins: lowest rate first (an investment that follows the economy has none, and comes last), then by
name, then the larger balance first. So `person.traditional_iras[0]` is the first one built until the model runs, and the
one drawn first afterwards. The same goes for `roth_iras`, `hsas`, `all_retirement_accounts`, `brokerage_accounts`,
`fixed_income_holdings`, `registered_accounts`, `car_loans`, `credit_cards`, `student_loans`, `home_equity_lines` and
`bank_accounts`, where the account that income is paid into stays first. What was opened later comes after those. Keep a
reference to the account you built, or ask the registry for the first one built:

```python
ira = person.model.registries.traditional_iras.first(person)  # None without one
```

The registries have the names of those lists, except `hsa_accounts`, `job_401k_accounts` (`all_retirement_accounts`) and
`fixed_income`. A model built from a household spec keeps the spec's order.

`person.usable_bank_accounts` starts with the person's cash (`life_model.account.cash.Cash`) when they hold money outside
a bank account (`person.cash`, of somebody without one). It has a `balance`, a `currency` and `withdraw`, but it is not a
`BankAccount`.

`convert_to_roth(person, fill_bracket_pct=...)` called during a December month (from a life event, say) returns 0 and
converts at the year end, just before the standing policy and the year's taxes, when the whole year's income is known.
Somebody who has died by then converts nothing. Do not go by the amount it returns there: the ledger has what was
converted, under the cause `"2026 Roth conversion"` (with the year). In another month, or between two months, it still
converts at once and returns the amount, as `convert_to_roth(person, amount)` does in every month.

These keep their names and give something else:

- **Amounts in a model with more than one currency.** `stat_dependent_costs` of a `Child` or a `Dependent`, and
  `stat_medical_costs` of the health agents, are in `model.reporting_currency`. `costs_by_currency` has the medical
  costs as they were charged. The agent frame's `Currency` column is the currency of the row's amounts, not the person's
  own.
- **`plan.price_index`** of a `StockPlan` made after January is below 1.0 in the plan's first year: it is January's
  price, and 1.0 is the month the plan is made in. It can be set as before.
- **`hsa.eligible_months(year)`** goes by the person the account was opened for, so an HSA inherited from a spouse gives
  the survivor no months.
- **`SocialSecurity(...)`** pays the spousal benefit, goes by the full retirement age of the birth year and applies the
  retirement earnings test: `spousal_benefit`, `fra_from_birth_year` and `earnings_test` default to `True`, where they were
  `False`. Pass `False` for the old figures. A household spec already had the earnings test on.
- **`HomeExpenses(...)`** has maintenance, improvements and HOA dues grow with inflation: `maintenance_growth_pct`,
  `improvement_growth_pct` and `hoa_growth_pct` default to `None`, where they were `0.0`. Pass `0` for costs that stay the
  same.
- **`DonorAdvisedFund(...)`** follows the economy's equity return: `growth_rate` defaults to `None`, where it was `7.0`. A
  fund in another currency than the model's needs a series for it (`economy.currencies`), or a rate.
- **`SocialSecurity.months_withheld`** is read-only.
- **`roth_ira.receive_conversion(amount, taxable)`** returns the conversion's lot, where it returned nothing.
- **`api.load_spec`, `run` and the other one-call functions** raise `SpecValidationError` for text that is not valid
  YAML or JSON, where a `yaml.YAMLError` or a `JSONDecodeError` came through, and `api.validate` returns it as a finding
  (`unreadable`). `api.run_montecarlo(workers=0)` is refused.
- **`MonteCarloResult.frames`** have the columns of a run's model frame, without those of countries that the household
  does not involve.

The engine's other names are unchanged: `person.social_security` on a built `Person` is still their Social Security agent,
and `person.filing_status` can still be read and set.

## Country packs

| 0.6.0 | 0.7.0 |
|---|---|
| `SpecFragment(person_block=, block_aliases=)` | Gone. Put each field on what it describes: `public_pensions=`, `elections=`, `account_kinds=` or `item_blocks=` |
| `SpecFragment(residence=)` | Gone: the region field comes from `Country.region_field`, and `region_help` adds to its description |
| `profile.spec_block.<field>` | `profile.pension_inputs[program]` and `profile.election(name, year)` |
| `SpecFragment(elections=)`, models that no spec field held | Items of `tax_elections`: subclass `schema.ElectionBase`, and set `VALUE_FIELD` when the election chooses a value |
| `SpecFragment(legacy_fields=("actuals", ...))` | `SpecFragment(documents=)`: the country's tax document models, each with a `form` literal |
| A `person_builders` function for `person` that returned arguments of `Person` | Called once the person exists: set what it owns on `context.person` |
| `spec.residence.pair_country`, `residence_country(person.country, ...)` on a spec person | `spec.residence.residences(person, meta)`: each residence of the run, with its month, country and region |
| `legacy_owner("people[].state")` | `region_owner("state")` |
| `life_model.spec.fragments.holds_legacy_field`, `.block_description` | Gone, with the per-country blocks of a person |
| `life_model.countries.us.spec_builders.person_arguments`, `.attach_sep_account`, `.marry` | Gone: the steps are in the builders of the U.S. spec fragment |
| `life_model.countries.us.cross_border.USReturnAbroad.taxable_compensation`, `.compensation_limit` | Gone: `life_model.countries.us.tax.household.ira_compensation_limit(unit, member)` is the limit |
| `USProfile.pfic_unrealized`, `.pfic_inclusions`, `USIncomeView.pfic_inclusion(account)` | `life_model.countries.us.foreign_funds`: `marks(account, lot, owner, share)`, which have each lot's `basis` and `inclusions`, and `inclusion(account, owner, share)` |
| `life_model.countries.us.spec.LEGACY_FIELDS` | `fields()` of that module is the whole list, and `life_model.spec.fragments.fragment_for("US").legacy_fields` has the paths of the U.S.'s own |
| `life_model.spec.validate.spelled_path` | `pension_path(person, path, program)` for a pension entry; a plain field path otherwise |

See [Adding a country](countries.md#adding-a-country) for the slots.

`life_model.countries.us.cross_border.is_us_person` is also true for somebody who lives in the U.S., where it asked for a citizenship or
a green card.

A public pension program may define `survivor_claim(survivor, deceased)`. It is asked at a death when the survivor has no claim on the
program. Without it the survivor gets nothing, as before.
