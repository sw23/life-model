# head of household 2027: worked return

Head of household: one W-2 with a 5% deferral and one child under 17. Synthetic household (`spec.yaml`); computed by `scripts/household_goldens.py` from the forms, independent of the library.

W-2 Example County (riley): box 1 = $72,000.00 - 401(k) $3,600.00 = $68,400.00; box 3 = min(wages, $192,300.00) = $72,000.00; box 4 = 6.2% = $4,464.00; box 5 = $72,000.00; box 6 = 1.45% (+0.9% over $200,000) = $1,044.00.

| Line | How | Amount |
|---|---|---:|
| Form 1040 line 1a | W-2 box 1 Example County $68,400.00 | $68,400.00 |
| Form 1040 line 1z | line 1a | $68,400.00 |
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
| Form 1040 line 9 | 1z + 2b + 3b + 4b + 5b + 6b + 7a + 8 | $68,400.00 |
| Form 1040 line 11a | line 9 - line 10 | $68,400.00 |
| Form 1040 line 11b | line 11a | $68,400.00 |
| Form 1040 line 12e | standard deduction (hoh) | $24,925.00 |
| Form 1040 line 12f | itemizes or no cash gifts (non-itemizer charitable deduction) | $0.00 |
| Form 1040 line 13a | Schedule 1-A line 44 | $0.00 |
| Form 1040 line 13b | no qualified business income | $0.00 |
| Form 1040 line 14 | 12e + 12f + 13a + 13b | $24,925.00 |
| Form 1040 line 15 | line 11b - line 14 | $43,475.00 |
| | exact rate-schedule tax (what the engine computes): $4,852.00 | |
| Form 1040 line 16 | Tax Table row $43,450-$43,500: schedule tax on the midpoint $43,475.00, rounded | $4,852.00 |
| Form 1040 line 17 | no AMT (Schedule 2 line 3) | $0.00 |
| Form 1040 line 18 | 16 + 17 | $4,852.00 |
| | Schedule 8812: 1 x $2,300.00 = $2,300.00; MAGI under $200,000.00; Credit Limit Worksheet A: line 18 less Schedule 3 lines 1-4 and 6d = $4,852.00 | |
| Form 1040 line 19 | Schedule 8812 line 14 | $2,300.00 |
| Form 8812 line 14 | smaller of line 12 and Credit Limit Worksheet A | $2,300.00 |
| Form 1040 line 20 | Schedule 3 line 8: no other credits | $0.00 |
| Form 1040 line 21 | 19 + 20 | $2,300.00 |
| Form 1040 line 22 | 18 - 21 | $2,552.00 |
| Schedule 2 line 21 | Schedule 2 total other taxes | $0.00 |
| Form 1040 line 23 | Schedule 2 line 21 | $0.00 |
| Form 1040 line 24a | 22 + 23 | $2,552.00 |
| Form 1040 line 24c | 24a + 24b (no Form 1062) | $2,552.00 |
| Form 1040 line 28 | no additional child tax credit (credit fully used) | $0.00 |
