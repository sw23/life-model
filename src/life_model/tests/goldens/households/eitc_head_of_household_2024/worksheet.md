# eitc head of household 2024: worked return

Head of household with two school-age children and $28,000 of wages: earned income credit, child tax credit limited by the tax and the additional child tax credit. Synthetic household (`spec.yaml`); computed by `scripts/household_goldens.py` from the forms, independent of the library.

W-2 Example County (robin): box 1 = $28,000.00 - 401(k) $0.00 = $28,000.00; box 3 = min(wages, $168,600.00) = $28,000.00; box 4 = 6.2% = $1,736.00; box 5 = $28,000.00; box 6 = 1.45% (+0.9% over $200,000) = $406.00.

| Line | How | Amount |
|---|---|---:|
| Form 1040 line 1a | W-2 box 1 Example County $28,000.00 | $28,000.00 |
| Form 1040 line 1z | line 1a | $28,000.00 |
| Form 1040 line 2a | no tax-exempt interest | $0.00 |
| Form 1040 line 2b | 1099-INT box 1 (Schedule B line 4) | $0.00 |
| Form 1040 line 3a | 1099-DIV box 1b | $0.00 |
| Form 1040 line 3b | 1099-DIV box 1a (all dividends here are qualified) | $0.00 |
| Form 1040 line 4a | 1099-R box 1 (required minimum distributions) | $0.00 |
| Form 1040 line 4b | 1099-R box 2a (no basis: fully taxable) | $0.00 |
| Form 1040 line 5b | no pensions | $0.00 |
| Form 1040 line 7 | none | $0.00 |
| Form 1040 line 8 | Schedule 1 line 10: no additional income | $0.00 |
| Form 1040 line 6a | SSA-1099 box 5 | $0.00 |
| Schedule 1 line 26 | Schedule 1 lines 11-25: student loan interest only | $0.00 |
| Form 1040 line 10 | Schedule 1 line 26 | $0.00 |
| Form 1040 line 6b | no benefits | $0.00 |
| Form 1040 line 9 | 1z + 2b + 3b + 4b + 5b + 6b + 7 + 8 | $28,000.00 |
| Form 1040 line 11 | line 9 - line 10 | $28,000.00 |
| Form 1040 line 12 | standard deduction (hoh) | $21,900.00 |
| Form 1040 line 13 | no qualified business income | $0.00 |
| Form 1040 line 14 | 12 + 13 | $21,900.00 |
| Form 1040 line 15 | line 11 - line 14 | $6,100.00 |
| | exact rate-schedule tax (what the engine computes): $610.00 | |
| Form 1040 line 16 | Tax Table row $6,100-$6,150: schedule tax on the midpoint $6,125.00, rounded | $613.00 |
| Form 1040 line 17 | no AMT (Schedule 2 line 3) | $0.00 |
| Form 1040 line 18 | 16 + 17 | $613.00 |
| | Schedule 8812: 2 x $2,000.00 = $4,000.00; MAGI under $200,000.00; Credit Limit Worksheet A: line 18 less Schedule 3 lines 1-4 and 6d = $613.00 | |
| Form 1040 line 19 | Schedule 8812 line 14 | $613.00 |
| Form 8812 line 14 | smaller of line 12 and Credit Limit Worksheet A | $613.00 |
| Form 1040 line 20 | Schedule 3 line 8: no other credits | $0.00 |
| Form 1040 line 21 | 19 + 20 | $613.00 |
| Form 1040 line 22 | 18 - 21 | $0.00 |
| Schedule 2 line 21 | Schedule 2 total other taxes | $0.00 |
| Form 1040 line 23 | Schedule 2 line 21 | $0.00 |
| Form 1040 line 24 | 22 + 23 | $0.00 |
| Form 1040 line 27 | EIC Table, 2 children, earned income $28,000.00 | $5,843.00 |
| Form 8812 line 27 | Schedule 8812 Part II-A: 16a $3,387.00; 16b $3,400.00; 17 $3,387.00; 20 = 15% x (earned $28,000.00 - $2,500) $3,825.00 | $3,387.00 |
| Form 1040 line 28 | Schedule 8812 line 27 | $3,387.00 |
