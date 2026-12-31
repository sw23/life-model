# Checking the model: reconciliation, goldens, invariants and backtests

Four tools tie the simulation to reality:

* **Reconciliation**: compare a simulated year with the household's real documents
  (`life-model reconcile`).
* **Household goldens**: synthetic households whose returns were worked by hand from the IRS forms,
  which the engine must match line by line.
* **The invariant checker**: rules every simulated year must satisfy (`--checks`,
  `LifeModel(checks=)`).
* **Backtests**: run past years with the realized economy and score statement balances.

## Actual records (`actuals`)

A household spec may carry what its documents say, by tax year. Line and box numbers are the
official ones for that year (the 2025 Form 1040 renumbered several lines: `7` became `7a`, `11` became
`11a`/`11b`, `12` became `12e`, `13` became `13a`/`13b`; the 2026 draft adds `12f`, swaps `13a`/`13b`
and splits `24`):

```yaml
actuals:
  2025:
    documents:
      - form: "1040"
        lines: {"1a": 85400, "2b": 412, "9": 85812, "11a": 85812, "11b": 85812, "12e": 15750,
                "14": 15750, "15": 70062, "16": 10308, "24": 10308, "25a": 11200, "34": 892}
        schedules:
          "1": {"21": 1850, "26": 1850}
          A: {"5e": 12000, "17": 31000}
      - {form: W-2, person: alex, employer: Example Analytics,
         boxes: {"1": 85400, "2": 11200, "3": 92000, "5": 92000}, box12: {D: 6600}}
      - {form: 1099-INT, person: alex, account: alex_savings, boxes: {"1": 412}}
    paystub:
      - {person: alex, gross_monthly: 7666.67, pretax_deductions_monthly: {401k: 550, health: 180}}
    balances: {alex_savings: 10412, alex_401k: 61250}     # December 31 statements, by account id
    spending: {living_annual: 31000}
```

The `documents` are the tax forms, which each country's pack defines; the rest of the records is the same everywhere.
A state return goes on the 1040 it was filed with (`state_return`). A household that files several returns (married
filing separately, several single adults) lists a `form: "1040"` for each, with its `filer`. The builder ignores
`actuals`; the validator checks every line name against that year's forms and every person and
account id. Real documents belong in `my-models/` (git-ignored): a separate actuals file works too
(`--actuals FILE`, holding `{2025: {...}}` or one year's records).

## `life-model reconcile`

```bash
life-model reconcile my-models/h.yaml --year 2025 [--actuals my-models/2025.yaml] [--json]
```

```python
report = life_model.reconcile("my-models/h.yaml", 2025)  # ReconciliationReport
print(report.to_markdown())
report.to_dict()
report.red
```

The household is run from its first simulated month through the year's December (describe it as of
January 1 of that year for the cleanest comparison; a spec whose `meta.start` falls inside the year
reconciles a part year: its return and flows cover only the simulated months, and the report's notes
say so), each `TaxReturn` is mapped onto that year's lines
(`life_model.countries.us.reconcile.reconciliation.form_1040_lines` / `schedule_lines`), W-2 boxes are rebuilt from the
ledger per employer, 1099 boxes from the account's flows, balances from the December 31 balance
sheet. Every line the records carry gets a status:

| Status | Meaning (default tolerance) |
|---|---|
| `green` | within $2 or 0.05% (whole-dollar rounding on a filed return); line 16 and the totals after it within $10 (the Tax Table taxes the midpoint of a $50 row; the engine computes the exact schedule); balances within $5 or 0.5% |
| `yellow` | within $100 or 2% |
| `red` | further off |
| `not_modeled` | the engine has no equivalent yet (or, without `payroll.withholding`, withholding and the refund) |

and anything not green gets a likely cause:

| Cause | Means | Fix |
|---|---|---|
| `missing_income_source` | the document shows income the spec lacks | add the account, job or income |
| `input_difference` | both have it, amounts differ | correct the spec input (salary, balance, rate) |
| `unmodeled_credit` / `unmodeled_deduction` | a credit or deduction the engine does not compute (foreign tax credit, energy credits, ...) or computes from an input the spec lacks (care or college costs, a child's income, marketplace coverage) | add the input (`children[].care_expenses_annual`, `payroll.dependent_care_fsa_annual`, `insurance[].marketplace`, ...); otherwise none yet |
| `unit_mismatch` | off by 12x or 100x | a monthly amount entered as annual, or a fraction as a percent |
| `timing` | withholding, estimated payments, the refund or balance due of a household that settles as a December lump | set `payroll.withholding` (`w4_default`, or the W-4's entries) and `estimated_payments` (the validator suggests it when the W-2s show box 2) |
| `missing_input` | needs a spec field the engine does not take yet | none yet (a 1099-B's per-sale basis, the 1098 lines) |
| `unmodeled_line` | a line with no engine equivalent | none |
| `propagated` | a total off only because a line it adds up is off | fix the line it names (`follows 1040 line 2b`) |
| `unexplained` | none of the above | investigate |

The tolerance table is `life_model.countries.us.reconcile.reconciliation.TOLERANCES` (override per call with
`tolerances=`). Calibration lines (`spending`) show the model's assumed amount next to the actual one
and name the setting that drives it (medical cost bands, child cost bands, Medicare).

### What the engine computes (line coverage)

Every `TaxReturn` field maps onto the year's lines, and each credit has its own line:

| Item | Lines |
|---|---|
| Wages, interest, dividends, IRA / pension / Social Security, capital gains | 1040 lines 1a-7a (401(k)s on 5a and 5b, with the pensions and annuities); Schedules B and D |
| Taxable dependent care benefits (FSA over the exclusion) | 1040 line 1e; Form 2441 line 26; W-2 box 10 |
| Schedule C profit, self-employment tax and its deductible half | Schedule 1 lines 3, 15; Schedule C line 31; Schedule SE lines 2-13; Schedule 2 line 4 (and the Additional Medicare Tax on SE income, Form 8959 Part II) |
| SEP / solo 401(k) deduction | Schedule 1 line 16 |
| Form 8814 (child's interest and dividends) | 1040 line 3a share, Schedule 1 line 8z, the 10% tax in line 16 (Form 8814 line 15) |
| Adjustments (HSA, IRA after the phase-out, student loan interest after the phase-out) | Schedule 1 lines 13, 20, 21, 26 |
| Standard deduction with the §63(f) amount for 65+, or itemized after the 2026 floor and §68: the one with the lowest total tax | 1040 line 12 / 12e; Schedule A lines 4-17 (mortgage insurance premiums line 8d, cash line 11, appreciated property line 12), and line 18 when the smaller itemized total is taken (§63(e)) |
| Non-itemizer charitable deduction (2026) | 1040 line 12f |
| Senior deduction | Schedule 1-A lines 37-38 (2025) / 43-44 (2026); 1040 line 13b / 13a |
| Qualified business income deduction | Form 8995 lines 1, 15; 1040 line 13 / 13a / 13b |
| AMT (ISO bargain element, SALT or standard deduction add-back, Part III gains) | Form 6251 lines 4, 9, 11; Schedule 2 lines 2-3; 1040 line 17 |
| Child tax credit and credit for other dependents; additional child tax credit | 1040 lines 19, 28; Schedule 8812 lines 14, 27 |
| Dependent care, education (nonrefundable part), saver's, prior-year minimum tax and elderly credits | Schedule 3 lines 2, 3, 4, 6b, 6d (7, 8); 1040 line 20; Forms 2441 line 11, 8863 line 19, 8880 line 12; Schedule R line 22 |
| Earned income credit; refundable American opportunity credit | 1040 line 27 (27a); line 29, Form 8863 line 8 |
| NIIT, Additional Medicare Tax, early-distribution and HSA additional taxes | Schedule 2; 1040 line 23 |
| Withholding (with `payroll.withholding`) | W-2 boxes 2, 4, 6, 17 (per employer); 1040 lines 25a, 25c, 25d; Schedule 3 line 11 (excess Social Security from several employers); the paystub's federal withholding |
| Estimated payments, the refund or balance due, the penalty | 1040 lines 26, 33, 34, 35a, 37, 38; Form 2210 lines 4, 6, 9, 19 |
| ACA premium tax credit | Form 8962 lines 3, 5, 7, 8a, 11a-11f, 24-29; Schedule 3 lines 9, 15; 1040 lines 31, 32; Schedule 2 lines 1a, 1z, 3 (excess advance credit repaid) |
| State return | state AGI, taxable income, tax, withheld (a part-year return compares the share of the record's state) |

Not modeled yet: the foreign tax credit, Form 1099 withholding (box 4). Form 8606 basis is recovered pro rata on distributions and
Roth conversions (8606 lines 2 and 14, 1099-R box 2a), and box 2a of a 401(k)'s form leaves out its after-tax contributions
and qualified Roth money; Treasury coupons are 1099-INT box 3.

## Household goldens

`src/life_model/tests/goldens/households/` holds synthetic households for 2024, 2025 and 2026: six
core returns (single renter with a student loan; married homeowners who itemize, with two children; head
of household; a retiree couple with RMDs, Social Security, the §63(f) amount and Medicare; an early
retiree harvesting gains; married filing separately), five on payments and filing status for 2024-2026
(withholding with the April refund or balance due; estimated payments with a Form 2210 penalty; the
ACA premium tax credit with advance payments and the repayment limit; a qualifying surviving spouse; head
of household with a dependent parent), twelve for 2025-2026 (a California-to-Texas part-year mover's
Form 540NR; one W-2 state return for each of OH, GA, NC, MI, NJ, VA, AZ, TN, IN, MO and MD) and thirteen
on credits and deductions (the earned income and additional child tax credits; dependent care with an FSA; the American opportunity credit with a 529;
the saver's credit and the 2026 non-itemizer deduction; an ISO exercise with AMT, and the next year's
minimum tax credit; a self-employed filer with SE tax, a SEP and the QBI deduction; the kiddie tax
on Form 8814; a gift of appreciated shares with the 30% limit, the 2026 floor and §68; a qualified
charitable distribution; the credit for the elderly; the IRA deduction and student loan interest phase-outs). Each return was
worked line by line from the year's Form 1040 and
instructions by `scripts/household_goldens.py`, which does not use the library; each golden's
`worksheet.md` shows every line's arithmetic and its `expected.json` is an `actuals` record, so
`test_household_goldens.py` simply reconciles it. Lines the engine cannot produce yet are expected
failures, each with the reason. See the
[goldens README](https://github.com/sw23/life-model/blob/main/src/life_model/tests/goldens/households/README.md)
for the format and how to add one.

## The invariant checker

`life_model.invariants` holds the rules every simulated year must satisfy. They read the year's
results (the balance sheets around the year and around each month, the cash-flow ledger, typed
events, tax returns), not engine internals, and run at each year end, after December's taxes:

| Invariant | Rule |
|---|---|
| `conservation` | Net worth changed by exactly the ledger's net external flow over the year (within $1, or 1e-13 of the largest amount past ten trillion, where floating-point rounding is more). |
| `monthly_conservation` | The same for each month of the year (catches money that appears in one month and leaves in another). |
| `continuity` | Between two years and between two months (outside `step()`), net worth moved only by posted ledger entries. |
| `no_negative_balances` | At no month end an asset below zero or a liability below zero. |
| `no_draw_above_cash_floor` | No waterfall draw (a brokerage sale, a bond or CD redemption, a withdrawal from a retirement account, a reserve) in a month the tax unit ends with cash above its floor, not counting money that arrived after the month's last draw (a year-end insurance payout, a refund) (the floor is $0: the waterfall spends all bank cash, and `SavingsPolicy.cash_floor` only limits the yearly sweep). The waterfall pays each month's bills, so a sale in a lean month is fine when later pay refills the bank. |
| `contribution_limits` | 402(g) deferrals (+ catch-up), 415(c) additions per employer (without the catch-up), IRA and HSA contributions within the year's limits (the HSA family limit is one for a couple). Somebody who died is held to their own limits, whoever has the account now, and HSA contributions made before a wedding or a death to the limit as it stood then; an account that left the books at the death is not checked. |
| `no_income_after_job_end` | No wages, bonus or vests from an employer after the job ended. |
| `payroll_maximums` | Each payroll item is its rate on the wages up to its yearly maximum, per worker, as each country's tax system sets it; no payroll tax without wages. The U.S.: Social Security tax = 6.2% of wages up to the wage base and Medicare at least 1.45%, reported as `fica_wage_base` (the old name, which `check_model(only=[...])` still accepts). |
| `rmd_minimum` | From the start age, each pre-tax IRA/401(k) pays out at least the prior year-end pre-tax balance over the Uniform Lifetime Table period (the joint life expectancy when the account passes to a spouse more than ten years younger); an owner's traditional IRAs are counted together. |
| `ira_basis` | Each Form 8606 of the year (a person's own IRAs, what they inherited from each owner, those of somebody who died) recovers what the ledger's distributions, the values at the year end or the death and the basis at the start make of it, and the nondeductible contributions left in traditional IRAs and inherited pre-tax accounts are last year's with the year's, less what the year's Forms 8606 left untaxed, for each person's own IRAs and for what they inherited from each owner. Of the gifts straight from IRAs to charities, what the contributions deducted since the age of 70½ offset is taxed, and the rest of those contributions is left for later years. Needs a run with checks on, and one currency. |
| `taxes_non_negative` | No tax line negative; federal tax negative only by refundable credits. |
| `deduction_choice` | Every return deducts the larger of the standard and the itemized deduction (plus the senior deduction), or the smaller one with the total tax that it saves (`TaxReturn.deduction_choice_saving`). Spouses filing separately must take the same kind, so there the smaller one needs no saving of its own. |
| `return_identities` | The Form 1040 identities of each `TaxReturn`. |
| `currency_consistency` | With more than one currency: no ledger entry joins accounts in two currencies (a movement between currencies goes through `ledger.post_transfer`), and every income entry has a currency. With more than one currency, the three conservation rules also hold in each currency on its own, and in the reporting currency with the `fx_revaluation` entries. |
| `one_payment_unit` | Each month, one payment unit pays each living person's bills (two would pay them twice, none leaves them unpaid). |

`contribution_limits`, `rmd_minimum`, `ira_basis`, `taxes_non_negative`, `deduction_choice` and `return_identities` are
the U.S. pack's (`countries/us/invariants.py`): they run, in the order above, for a model that involves the U.S. Any country
pack adds its own rules the same way, with `Country.invariants` (see [Countries](countries.md#outputs)).

Run them every year with `LifeModel(checks="strict" | "warn" | "off")` (library default `off`;
`strict` raises `InvariantError` at the end of the first bad year, `warn` emits `InvariantWarning`),
on a finished run with `life_model.invariants.check_model(model)`, or from the command line with
`--checks` (default `warn`). Violations are kept on `model.invariant_violations`.

The brokerage sale that funds a year is sized against the tax on its gains after any prior-year
capital-loss carryforward, so the sale does not over-sell. The test suite runs every example
spec and the broad test scenarios for 50 years under `strict`.

## Backtests

`life_model.backtest.backtest(spec)` runs a household from `meta.start_year` through the last year
with statement balances in `actuals`, feeding the realized economy as a `path`: the S&P 500 total
return as the equity return of each year, the CPI-U annual-average change as the escalator from each
year to the next, and the SSA average wage index change as the next year's raise
(the `USD` block of `config/data/realized_economy.yaml`, which has one block per currency, each series
stamped with its source). It scores every December 31 statement balance against the simulated one:

```python
from life_model.backtest import backtest
from life_model.spec import load

report = backtest(load("my-models/h.yaml"))
print(report.to_markdown(), report.max_relative_error(final_only=True))
```

To feed real statements: describe the household as of January 1 of the first year (the December 31
balances before it), give each account an `id`, put the later December 31 balances under
`actuals.<year>.balances`, and use `growth_pct: economy` for accounts invested like the index (a
fixed rate for the rest). The synthetic 2020-2025 example
([backtest-2020-2025.md](backtest-2020-2025.md), `scripts/backtest_example.py`) reproduces its
statements to the cent (they are computed with the engine's conventions: monthly paycheck deposits at
the start of the month, monthly compounding of the year's return); with real statements expect
differences from intra-month contribution timing (about 0.3% on a growing 401(k) over six years
between start- and end-of-month deposits), fees and the actual fund mix.
