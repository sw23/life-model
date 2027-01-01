---
name: refresh-financial-data
description: Annual refresh of tax/retirement/Social Security constants (brackets, standard deduction, contribution limits, wage base, credits, AMT/QBI, withholding tables, ACA, Medicare, state packs, bend points, COLA, RMD rules), and the Canadian pack's data (CRA, ESDC, Ontario). Use when asked to update tax data, add a new tax year, or when values in countries/us/data/financial_defaults.yaml are stale.
---

# Refreshing financial data

The U.S. constants live in `src/life_model/countries/us/data/financial_defaults.yaml` and the neutral sections
(economy, insurance products, credit cards, medical inflation) in `src/life_model/config/data/base_defaults.yaml`,
validated by `countries/us/config.py` and `config/models.py` (`extra='forbid'` everywhere, so a misspelled key fails
at load). A test compares every leaf of the merged U.S. tree with `src/life_model/tests/fixtures/us_config_leaves.txt`:
regenerate it after a refresh (`test_config_data.write_snapshot()`) and review its diff. The point of
this skill is that refreshes are complete, sourced, and don't silently break.
`docs/configuration.md` describes every key, its source and its projection rule — read its
"Year-indexed tax parameters" and "Withholding, estimated tax and the premium tax credit" sections
first, and update its prose (year ranges, quoted amounts) along with the YAML.

## How the data is shaped

Simulated years read the **per-year table** `tax_years.<year>` through `model.year_config`
(`LifeModel.config_for_year(year)`; `FinancialConfig.year_view` copies the year onto `tax.federal`).
A new tax year is an appended `tax_years` entry. Past the last published year, indexed amounts are
inflation-projected with each statute's rounding rule (`config/financial_config.py`); statutory,
unindexed thresholds stay fixed. Some keys have a **static mirror** of the latest year
(`tax.federal.standard_deduction` / `tax_brackets` / `capital_gains`, `tax.fica`, `retirement.*`,
`accounts.hsa.*`), the fallback for module helpers; the credit and regime keys have none. The frozen
test fixture (`tests/fixtures/test_config.yaml`) lacks many of them, which leaves those features off
there — don't add live values to it.

## Values to refresh, and primary sources (never trust model memory for these)

### Indexed every year

| Config path | Values | Primary source (typical release) |
|---|---|---|
| `tax_years.<year>` core | standard deduction and brackets per status (separate = joint halved unless set), §63(f) `additional_standard_deduction`, `capital_gains` breakpoints, SS wage base, `gift_exclusion`, `estate_tax_exemption`, `ctc_per_child` / `ctc_refundable_max`, `salt` cap and phase-out threshold, `kiddie_tax`, `ltc_premium_limits`, `student_loan_phaseout`, `amt`, `qbi`, `eitc` | IRS Rev. Proc. inflation adjustments (Oct; e.g. Rev. Proc. 2025-32 for 2026); SSA COLA fact sheet (Oct) for the wage base |
| `tax_years.<year>` retirement | `limit_401k_base`, `limit_401k_catch_up`, `limit_401k_catch_up_60_63`, `limit_415c`, `limit_ira`, `limit_ira_catch_up`, `ira_phaseouts`, `savers_credit`, `qcd_limit`, `compensation_limit`, `roth_catch_up_wage_threshold`, `rmd_start_age` | IRS retirement-limits notice (Nov; e.g. Notice 2025-67) |
| `tax_years.<year>` health & payroll | `limit_hsa_self` / `limit_hsa_family` (May Rev. Proc.), `limit_health_fsa`, `limit_commuter_monthly`, `dependent_care`, `foreign_earned_income_exclusion` (§911, Form 2555) | IRS Rev. Procs.; IRC §21/§129 as amended by OBBBA |
| `tax_years.<year>.withholding` | Pub. 15-T Worksheet 1A amounts and annual percentage-method tables; supplemental rates | IRS Pub. 15-T (Dec), Pub. 15 |
| `tax_years.<year>.premium_tax_credit`, `qualifying_relative_income_limit` | Form 8962 applicable-percentage bands, the poverty guideline the return uses, 400% cap, repayment limits; §152(d)(1)(B) amount | IRS Rev. Proc. (applicable percentage, ~Jul); HHS poverty guidelines; Form 8962 instructions |
| `tax.federal.estimated_tax.underpayment_rates` | IRS individual underpayment rate per quarter (append quarters) | IRS quarterly interest-rate news releases (IRC §6621(a)(2)) |
| static mirrors | `tax.federal.standard_deduction` / `tax_brackets` / `capital_gains`, `tax.fica.social_security_max_income`, `retirement.*`, `accounts.hsa.*` | same as the latest `tax_years` entry |
| `social_security` | AWI, COLA, bend points — **append** the new year, never overwrite history; the `last_*_year` markers; `wage_base` for a year without a `tax_years` entry yet (drop it when the entry is added) | ssa.gov OACT (AWI series, COLA, bend points) |
| `healthcare.medicare.years.<year>` (append; the section's own amounts stay 2026's) | `part_b_base_monthly_premium`, `part_d_base_monthly_premium`, every `irmaa_tiers` row (single + joint thresholds, Part B, Part D surcharge; copy the published totals, they are not exact multiples of the base premium), `irmaa_mfs_top_threshold` | CMS Medicare Parts B premiums fact sheet (Nov); CMS Part D national base beneficiary premium (Jul); SSA POMS HI 01101.020 |
| `healthcare.long_term_care` | `annual_cost`, `mean_duration_years`, incidence hazard bands | Genworth/CareScout Cost of Care Survey; ASPE LTC risk studies |
| `healthcare.funeral_cost`, `final_year_medical_multiplier`, `medical_cost_bands`, `medical_inflation_premium` | end-of-life and age-banded medical costs | NFDA General Price List study (funeral); CMS NHE / MEPS (medical) |
| `tax.state.packs.<STATE>.years.<year>` | brackets or flat rate per status, state standard deduction, exemptions/credits, retirement-income and Social Security treatment, capital gains | each state's department of revenue (every pack is stamped with its sources); clear `TODO(verify)` items once the state publishes |
| `dependents` | child-cost bands | Child Care Aware, USDA/Brookings, College Board |
| `accounts.plan_529` | annual contribution limit (gift exclusion) | IRS Rev. Proc. |
| `countries/us/mortality.py` | SSA period life table (male / female death probabilities, ages 0-119) | SSA OACT period life table, refreshed with each Trustees Report (`table4c6.html`) |

### Fixed by statute or rule — re-check only when the law changes

| Config path | Values | Source |
|---|---|---|
| `retirement.rmd_distribution_periods` | Uniform Lifetime Table (the only copy; `countries/us/accounts.py` reads it from config) | IRS Pub. 590-B |
| `countries/us/joint_life_table.py` | Joint and Last Survivor Table, for a spouse more than ten years younger | 26 CFR 1.401(a)(9)-9(d) (IRS Pub. 590-B, Table II) |
| `tax.federal.senior_deduction` | first/last year of OBBBA's $6,000 deduction (2025-2028; the amount is `tax_years.<year>.senior_deduction_amount`) | OBBBA (IRC §151(d)(5)(C)) — drop or extend if Congress acts |
| `tax.federal.salt_cap_statute` | the cap's 1%/yr rise through 2029, the $10k floor, the 2030 reversion (applies past the table) | OBBBA §70120, IRC §164(b)(6) |
| `tax.federal.charitable`, `credits.education`, `credits.elderly`, `credits.savers_credit_last_year` | 60% cash / 30% appreciated-property limits, carryover, non-itemizer deduction, 0.5% floor, §68 limit; §25A phase-outs; Schedule R amounts; saver's credit sunset | IRC §170, §68, §25A, §22; OBBBA; SECURE 2.0 §103 |
| `tax.federal.niit`, `capital_loss_ordinary_offset`, `mortgage_interest_*`, `tax.fica.medicare_additional_rate_threshold`, `social_security.benefit_taxation` | unindexed statutory thresholds (never projected) | IRC §1411, §1211(b), §163(h)(3), §3101(b)(2), §86 |
| `tax.federal.estimated_tax` (except the rates) | Form 2210 safe-harbor rules and the $1,000 threshold | IRC §6654 |
| `tax.self_employment` (defaults in `countries/us/config.py`, `SelfEmploymentTaxConfig`; not in the YAML), `dependents.odc_per_dependent`, `actc_earned_income_threshold` | SE tax rules; ODC and the ACTC formula | IRC §1401-1402, §24 |
| `retirement.early_withdrawal_penalty_rate`, `accounts.hsa.non_medical_penalty_*` | 10% / 20% additional taxes and ages | IRC §72(t), §223(f)(4) |
| `debt.student_loan` | interest deduction cap; Repayment Assistance Plan tiers, credits, match, horizon, forgiveness taxability | IRC §221; OBBBA / studentaid.gov |

## Canada (the CA pack)

The Canadian data lives in `src/life_model/countries/ca/data/financial_defaults.yaml`, validated by
`CAConfigModel` (`countries/ca/config.py`, `extra='forbid'`), one `tax_years.<year>` entry per published year with a
section per area. Each section belongs to one feature of `countries/ca/features.py`; a feature's values arrive with
the feature, and the refresh below keeps the filled ones current. Leave a section out rather than guess: the
validator then names the feature (`country_data_incomplete`), which is the intended failure. The same rules apply as
for the U.S.: primary sources only, a `# vintage:` stamp per section, years appended.

| YAML key (`tax_years.<year>.`) | Feature | Values | Primary source (typical release) |
|---|---|---|---|
| `federal` | `federal_tax` | brackets, the lowest rate credits use, the basic personal amount and its phase-down, age, pension, Canada employment amounts, the child care limits (Form T778), the medical and charitable parameters, dividend gross-ups and credits, the capital-gain inclusion rate, the AMT exemption and rate | CRA indexation release (each November, for the next year); the T1 General and Schedule 1 (January); Finance Canada budget documents for enacted rate changes |
| `ontario` | `ontario_tax` | Ontario brackets and basic personal amount, surtax tiers, the Ontario Health Premium schedule, the tax reduction, the Ontario dividend credits, the child care tax credit's rates (Schedule ON479-A) | CRA ON428 and its worksheet (January); Ontario Ministry of Finance (the indexed amounts each fall, the budget each spring) |
| `payroll` | `payroll` | the CPP basic exemption, YMPE and rates, CPP2's YAMPE and rate, EI's maximum insurable earnings, rate and employer multiple, the instalment threshold | CRA "CPP contribution rates, maximums and exemptions" and "EI premium rates and maximums" (each November); T4127 Payroll Deductions Formulas (January and July editions) |
| `accounts.rrsp`, `accounts.tfsa` | `rrsp`, `tfsa` | the RRSP percent of earned income and dollar limit (and the next year's, which the page has a year ahead: `next_dollar_limit`), the over-contribution allowance and tax; the TFSA annual limit and the amount it is rounded from, eligibility age and over-contribution tax | CRA "MP, DB, RRSP, DPSP, ALDA, TFSA limits, YMPE and the YAMPE" (updated each fall) |
| `accounts.rrif` | `rrif` | the conversion age and the minimum withdrawal percent by age | CRA RRIF minimum amount factors (changes only with the law) |
| `accounts.fhsa`, `accounts.hbp` | `fhsa`, `hbp` | FHSA annual and lifetime limits, carry-forward, participation period; the HBP withdrawal limit and repayment period | CRA FHSA guide; Guide RC4135 (change with budgets) |
| `pensions` | `cpp`, `oas` | the CPP maximum at 65, January's increase, the early and late adjustments, the survivor's flat part, the death benefit (`cpp_history` holds the years before the table and does not change); the full OAS pension by quarter, deferral and later-age increases, the recovery threshold and rate, the income limits of the GIS and the Allowances (for a warning: they are not paid) | ESDC / Service Canada CPP payment amounts (each January); OAS payment amounts (each quarter: January, April, July, October); the OAS recovery threshold (CRA, each November) |
| `benefits` | `ccb`, `gst_credit` | CCB maximums by age band and phase-out; GST/HST credit amounts (with any temporary increase, and its last return year) and phase-out | CRA indexation page (each November or December, the column of the next July); the CCB and GST/HST credit pages and guides |
| `ontario_benefits` | `ccb`, `trillium` | the Ontario Child Benefit; the Ontario sales tax credit and energy and property tax credit, with their thresholds and payment rules | CRA "Province of Ontario" page and the Ontario energy and property tax credit calculation sheets (each July) |
| `housing` | `housing` | CMHC premiums by loan-to-value and the insured price cap; Ontario land transfer tax brackets and first-time-buyer refund; Toronto's municipal land transfer tax and rebate | CMHC mortgage loan insurance premiums; Ontario Ministry of Finance land transfer tax; City of Toronto (as changed) |
| `death` | `death` | the Ontario Estate Administration Tax exemption and rate | Ontario Ministry of Finance (as changed) |
| `health` | `health` | the Ontario Drug Benefit deductible and co-payment, long-term care co-payments, out-of-pocket bands | Ontario Ministry of Health; Ontario Ministry of Long-Term Care (co-payments each July) |

**The benefit-year key.** A July release's CCB and GST/HST credit amounts are for the benefit year July of year
`Y + 1` to June of `Y + 2`, which the `Y` return (adjusted family net income for `Y`) determines: put them under
`tax_years.<Y>.benefits`, the year of the return, not the year of the release or of the payments (the release of
July 2027 goes under `tax_years.2026`). The tax system reads them when it settles year `Y`
(`CATaxSystem.household_benefits`). `earlier_years.<Y>` holds the same two sections for the two tax years before the
first one in `tax_years`, which set the payments of a run's first months. A section not published yet is left out: the
last one before it is then projected with prices, the federal and the Ontario one each from its own last year. The 25%
increase of the GST/HST credit ends with the 2029 return, so the amounts of `tax_years.2030` are published without it: leave
out `gst_increase_pct` there.

Outside the YAML: the Statistics Canada period life table (Table 13-10-0114-01, feature `life_table`, a module like
`countries/us/mortality.py`); the CAD CPI (Table 18-10-0005-01) for the CAD economy series and the projection past
the table (feature `indexation`); Bank of Canada annual average exchange rates for `config/data/realized_fx.yaml`.

**After a refresh:** run `pytest src/life_model/tests/test_ca_pack.py` and the Canadian goldens
(`test_household_goldens.py -k Canadian`), regenerate the status table if a feature's status changed
(`python scripts/generate_country_status.py`), and add a golden year for the new tax year from the same sources.

## Procedure

1. **Fetch each value from its primary source** (WebSearch/WebFetch the pages above). Record the
   document ID (e.g. "Rev. Proc. 2025-32 §3.01"). Avoid WebFetch for numeric tables (it summarizes
   through a small model); fetch the raw page or PDF and parse it. **ssa.gov returns 403 to
   automated clients**: use the Internet Archive raw capture
   (`http://web.archive.org/web/<timestamp>id_/https://www.ssa.gov/...`, timestamps from the CDX API),
   cross-check against the page's redundant columns, and say in the vintage stamp that the capture
   was the source.
2. **Append, don't overwrite, year-keyed tables** (`tax_years`, state pack `years`, SS AWI/COLA/bend
   points, `healthcare.medicare.years`, underpayment-rate quarters). Scalar values: update in place.
3. **Stamp vintage comments** on every section touched:
   `# vintage: 2027, source: Rev. Proc. 2026-XX` — this convention is how staleness gets caught.
   Mark anything not yet published `TODO(verify)` rather than guessing.
4. **Keep the static mirror and the year table consistent.** When appending `tax_years.<year>` for a
   new latest year, update the static mirrors to match it, and grep an old value across `src/` to be
   sure nothing else carries it (`rg -n "<old number>" src/life_model`).
5. **Expect test breakage — handle it correctly.** Tests that assert dollars should use the frozen
   fixture config; one that breaks because it read live defaults should be moved to the fixture, not
   re-pinned. Tests that check the live table itself (year coverage, mirror consistency, projection
   rounding) get the new values from the source document.
6. **Household goldens.** `scripts/household_goldens.py` works each golden's return independently of
   the library from its own table of published amounts (2024-2027 today). For a new tax year, add the
   year's amounts there from the same primary sources, generate the year's goldens, and require
   `test_household_goldens.py` to pass: a mismatch means the YAML or the worksheet is wrong.
7. **Re-run the full suite and the example notebook** (see `dev-setup` and `verify-simulation`);
   commit the data change and any re-baseline separately.
8. **Sanity table in the PR/commit message**: old value → new value → source, one row per
   constant. Flag anything that moved >10% for reviewer attention.

## Known traps

- A key added to `tax_years` but missing from the Pydantic model fails at load; a key in the model
  but absent from a year leaves that feature off for the year without an error. Check the feature
  actually runs for the new year (a probe `explain` shows the credit or line).
- Projected years use each statute's rounding (`config/financial_config.py`); a new indexed key needs
  its rounding rule there, and a statutory unindexed one must be kept out of the projection.
- The 2025 Pub. 15-T tables predate OBBBA's 2025 standard deduction; projected years derive the
  withholding tables from the year's brackets instead. Re-check that this still reproduces the newly
  published tables.
