# qcd retiree 2024: worked return

Single 75-year-old taking a required minimum distribution from a traditional IRA, $10,000 of it paid to charity as a qualified charitable distribution, and savings interest. Synthetic household (`spec.yaml`); computed by `scripts/household_goldens.py` from the forms, independent of the library.

RMD (Pub. 590-B): lee $20,325.20 ($500,000 / 24.6 at 75); the $10,000 qualified charitable distribution counts toward it (1099-R box 1 and box 2a show the whole distribution; the return excludes the QCD on line 4b).


| Line | How | Amount |
|---|---|---:|
| Form 1040 line 1a | no W-2 | $0.00 |
| Form 1040 line 1z | line 1a | $0.00 |
| Form 1040 line 2a | no tax-exempt interest | $0.00 |
| Form 1040 line 2b | 1099-INT box 1 (Schedule B line 4) | $8,000.00 |
| Form 1040 line 3a | 1099-DIV box 1b | $0.00 |
| Form 1040 line 3b | 1099-DIV box 1a (all dividends here are qualified) | $0.00 |
| Form 1040 line 4a | 1099-R box 1 (RMD, including the qualified charitable distribution) | $20,325.20 |
| Form 1040 line 4b | box 1 less the qualified charitable distribution (QCD) | $10,325.20 |
| Form 1040 line 5b | no pensions | $0.00 |
| Form 1040 line 7 | none | $0.00 |
| Form 1040 line 8 | Schedule 1 line 10: no additional income | $0.00 |
| Form 1040 line 6a | SSA-1099 box 5 | $0.00 |
| Schedule 1 line 26 | Schedule 1 lines 11-25: student loan interest only | $0.00 |
| Form 1040 line 10 | Schedule 1 line 26 | $0.00 |
| Form 1040 line 6b | no benefits | $0.00 |
| Form 1040 line 9 | 1z + 2b + 3b + 4b + 5b + 6b + 7 + 8 | $18,325.20 |
| Form 1040 line 11 | line 9 - line 10 | $18,325.20 |
| | standard deduction $14,600.00 + §63(f) 1 x $1,950.00 | |
| Form 1040 line 12 | standard deduction (single) | $16,550.00 |
| Form 1040 line 13 | no qualified business income | $0.00 |
| Form 1040 line 14 | 12 + 13 | $16,550.00 |
| Form 1040 line 15 | line 11 - line 14 | $1,775.20 |
| | exact rate-schedule tax (what the engine computes): $177.52 | |
| Form 1040 line 16 | Tax Table row $1,775-$1,800: schedule tax on the midpoint $1,787.50, rounded | $179.00 |
| Form 1040 line 17 | no AMT (Schedule 2 line 3) | $0.00 |
| Form 1040 line 18 | 16 + 17 | $179.00 |
| | Schedule R: 10 and 12 = $5,000.00; 13c = untaxed Social Security 6a - 6b = $0.00; 17 = half of AGI over $7,500.00 = $5,412.60; 19 = $0.00; 20 = 15% = $0.00; 21 = line 18 less Schedule 3 lines 1 and 2 = $179.00 | |
| Form 1040 line 19 | no qualifying children | $0.00 |
| Form 1040 line 20 | Schedule 3 line 8: no other credits | $0.00 |
| Form 1040 line 21 | 19 + 20 | $0.00 |
| Form 1040 line 22 | 18 - 21 | $179.00 |
| Schedule 2 line 21 | Schedule 2 total other taxes | $0.00 |
| Form 1040 line 23 | Schedule 2 line 21 | $0.00 |
| Form 1040 line 24 | 22 + 23 | $179.00 |
| Form 1040 line 28 | no additional child tax credit (credit fully used) | $0.00 |
