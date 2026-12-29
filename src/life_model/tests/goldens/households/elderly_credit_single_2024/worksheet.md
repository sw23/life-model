# elderly credit single 2024: worked return

Single 70-year-old living on a $17,000 pension, with no Social Security: the credit for the elderly, which from 2025 has no tax left to lower. Synthetic household (`spec.yaml`); computed by `scripts/household_goldens.py` from the forms, independent of the library.


| Line | How | Amount |
|---|---|---:|
| Form 1040 line 1a | no W-2 | $0.00 |
| Form 1040 line 1z | line 1a | $0.00 |
| Form 1040 line 2a | no tax-exempt interest | $0.00 |
| Form 1040 line 2b | 1099-INT box 1 (Schedule B line 4) | $0.00 |
| Form 1040 line 3a | 1099-DIV box 1b | $0.00 |
| Form 1040 line 3b | 1099-DIV box 1a (all dividends here are qualified) | $0.00 |
| Form 1040 line 4a | 1099-R box 1 (required minimum distributions) | $0.00 |
| Form 1040 line 4b | 1099-R box 2a (no basis: fully taxable) | $0.00 |
| Form 1040 line 5a | 1099-R box 1 (pension) | $17,000.00 |
| Form 1040 line 5b | 1099-R box 2a (no employee contributions: fully taxable) | $17,000.00 |
| Form 1040 line 7 | none | $0.00 |
| Form 1040 line 8 | Schedule 1 line 10: no additional income | $0.00 |
| Form 1040 line 6a | SSA-1099 box 5 | $0.00 |
| Schedule 1 line 26 | Schedule 1 lines 11-25: student loan interest only | $0.00 |
| Form 1040 line 10 | Schedule 1 line 26 | $0.00 |
| Form 1040 line 6b | no benefits | $0.00 |
| Form 1040 line 9 | 1z + 2b + 3b + 4b + 5b + 6b + 7 + 8 | $17,000.00 |
| Form 1040 line 11 | line 9 - line 10 | $17,000.00 |
| | standard deduction $14,600.00 + §63(f) 1 x $1,950.00 | |
| Form 1040 line 12 | standard deduction (single) | $16,550.00 |
| Form 1040 line 13 | no qualified business income | $0.00 |
| Form 1040 line 14 | 12 + 13 | $16,550.00 |
| Form 1040 line 15 | line 11 - line 14 | $450.00 |
| | exact rate-schedule tax (what the engine computes): $45.00 | |
| Form 1040 line 16 | Tax Table row $450-$475: schedule tax on the midpoint $462.50, rounded | $46.00 |
| Form 1040 line 17 | no AMT (Schedule 2 line 3) | $0.00 |
| Form 1040 line 18 | 16 + 17 | $46.00 |
| | Schedule R: 10 and 12 = $5,000.00; 13c = untaxed Social Security 6a - 6b = $0.00; 17 = half of AGI over $7,500.00 = $4,750.00; 19 = $250.00; 20 = 15% = $37.50; 21 = line 18 less Schedule 3 lines 1 and 2 = $46.00 | |
| Schedule R line 22 | smaller of 20 and 21 | $37.50 |
| Schedule 3 line 6d | Schedule R line 22 | $37.50 |
| Form 1040 line 19 | no qualifying children | $0.00 |
| Schedule 3 line 7 | 6b + 6d | $37.50 |
| Schedule 3 line 8 | lines 1-4 and 7 | $37.50 |
| Form 1040 line 20 | Schedule 3 line 8 | $37.50 |
| Form 1040 line 21 | 19 + 20 | $37.50 |
| Form 1040 line 22 | 18 - 21 | $8.50 |
| Schedule 2 line 21 | Schedule 2 total other taxes | $0.00 |
| Form 1040 line 23 | Schedule 2 line 21 | $0.00 |
| Form 1040 line 24 | 22 + 23 | $8.50 |
| Form 1040 line 28 | no additional child tax credit (credit fully used) | $0.00 |
