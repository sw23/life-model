# Upgrading

What to change in your code when a release removes something. Household specs (YAML/JSON) are not
affected by the 0.5.0 removals: only Python code that calls the core constructors directly or imports
the global config.

## Upgrading to 0.5.0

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
