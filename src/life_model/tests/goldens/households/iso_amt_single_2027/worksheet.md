# iso amt single 2027: worked return

Single filer with $200,000 of wages who exercises incentive stock options and holds the shares (a $400,000 bargain element): alternative minimum tax and the minimum tax credit it creates. Synthetic household (`spec.yaml`); computed by `scripts/household_goldens.py` from the forms, independent of the library.

W-2 Example Analytics (morgan): box 1 = $200,000.00 - 401(k) $0.00 = $200,000.00; box 3 = min(wages, $192,300.00) = $192,300.00; box 4 = 6.2% = $11,922.60; box 5 = $200,000.00; box 6 = 1.45% (+0.9% over $200,000) = $2,900.00.

| Line | How | Amount |
|---|---|---:|
| Form 1040 line 1a | W-2 box 1 Example Analytics $200,000.00 | $200,000.00 |
| Form 1040 line 1z | line 1a | $200,000.00 |
| Form 1040 line 2a | no tax-exempt interest | $0.00 |
| Form 1040 line 2b | 1099-INT box 1 (Schedule B line 4) | $0.00 |
| Form 1040 line 3a | 1099-DIV box 1b | $0.00 |
| Form 1040 line 3b | 1099-DIV box 1a (all dividends here are qualified) | $0.00 |
| Form 1040 line 4a | 1099-R box 1 (required minimum distributions) | $0.00 |
| Form 1040 line 4b | 1099-R box 2a (no basis: fully taxable) | $0.00 |
| Form 1040 line 5b | no pensions | $0.00 |
| Form 1040 line 7a | none | $0.00 |
| Form 1040 line 8 | Schedule 1 line 10: no additional income | $0.00 |
| Form 1040 line 6a | SSA-1099 box 5 | $0.00 |
| Schedule 1 line 26 | Schedule 1 lines 11-25: student loan interest only | $0.00 |
| Form 1040 line 10 | Schedule 1 line 26 | $0.00 |
| Form 1040 line 6b | no benefits | $0.00 |
| Form 1040 line 9 | 1z + 2b + 3b + 4b + 5b + 6b + 7a + 8 | $200,000.00 |
| Form 1040 line 11a | line 9 - line 10 | $200,000.00 |
| Form 1040 line 11b | line 11a | $200,000.00 |
| Form 1040 line 12e | standard deduction (single) | $16,600.00 |
| Form 1040 line 12f | itemizes or no cash gifts (non-itemizer charitable deduction) | $0.00 |
| Form 1040 line 13a | Schedule 1-A line 44 | $0.00 |
| Form 1040 line 13b | no qualified business income | $0.00 |
| Form 1040 line 14 | 12e + 12f + 13a + 13b | $16,600.00 |
| Form 1040 line 15 | line 11b - line 14 | $183,400.00 |
| | exact rate-schedule tax (what the engine computes): $36,375.00 | |
| Form 1040 line 16 | Tax Computation Worksheet (exact schedule) | $36,375.00 |
| | Form 6251: 1 = taxable income $183,400.00; 2a = standard deduction $16,600.00; 2i ISO $400,000.00; 4 AMTI $600,000.00; 5 exemption $50,975.00; 6 $549,025.00; 7 = 26%/28% (breakpoint $252,500.00) -> 9 tentative minimum tax $148,677.00; 10 regular tax $36,375.00 | |
| Form 6251 line 4 | alternative minimum taxable income | $600,000.00 |
| Form 6251 line 9 | tentative minimum tax | $148,677.00 |
| Form 6251 line 11 | line 9 - line 10 | $112,302.00 |
| | Form 8801 Part I (next year's credit): AMT on exclusion items only: tentative minimum tax $27,820.00 - regular tax = $0.00; credit carried forward = $112,302.00 - that = $112,302.00 | |
| Form 1040 line 17 | Form 6251 line 11 (Schedule 2 line 3) | $112,302.00 |
| Schedule 2 line 2 | Form 6251 line 11 | $112,302.00 |
| Schedule 2 line 3 | 1z + 2 | $112,302.00 |
| Form 1040 line 18 | 16 + 17 | $148,677.00 |
| Form 1040 line 19 | no qualifying children | $0.00 |
| Form 1040 line 20 | Schedule 3 line 8: no other credits | $0.00 |
| Form 1040 line 21 | 19 + 20 | $0.00 |
| Form 1040 line 22 | 18 - 21 | $148,677.00 |
| Schedule 2 line 21 | Schedule 2 total other taxes | $0.00 |
| Form 1040 line 23 | Schedule 2 line 21 | $0.00 |
| Form 1040 line 24a | 22 + 23 | $148,677.00 |
| Form 1040 line 24c | 24a + 24b (no Form 1062) | $148,677.00 |
| Form 1040 line 28 | no additional child tax credit (credit fully used) | $0.00 |
