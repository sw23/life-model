# retiree couple 2025: worked return

Retirees filing jointly (75 and 73): RMDs from two traditional IRAs, Social Security, savings interest, both 65+. Synthetic household (`spec.yaml`); computed by `scripts/household_goldens.py` from the forms, independent of the library.

RMDs (Pub. 590-B): pat $48,780.49; lee $30,188.68 ($1,200,000 / 24.6 at 75; $800,000 / 26.5 at 73). Social Security (SSA-1099 box 5) is an input: $57,936.00.


| Line | How | Amount |
|---|---|---:|
| Form 1040 line 1a | no W-2 | $0.00 |
| Form 1040 line 1z | line 1a | $0.00 |
| Form 1040 line 2a | no tax-exempt interest | $0.00 |
| Form 1040 line 2b | 1099-INT box 1 (Schedule B line 4) | $2,000.00 |
| Form 1040 line 3a | 1099-DIV box 1b | $0.00 |
| Form 1040 line 3b | 1099-DIV box 1a (all dividends here are qualified) | $0.00 |
| Form 1040 line 4a | 1099-R box 1 (required minimum distributions) | $78,969.17 |
| Form 1040 line 4b | 1099-R box 2a (no basis: fully taxable) | $78,969.17 |
| Form 1040 line 5b | no pensions | $0.00 |
| Form 1040 line 7a | none | $0.00 |
| Form 1040 line 8 | Schedule 1 line 10: no additional income | $0.00 |
| Form 1040 line 6a | SSA-1099 box 5 | $57,936.00 |
| Schedule 1 line 26 | Schedule 1 lines 11-25: student loan interest only | $0.00 |
| Form 1040 line 10 | Schedule 1 line 26 | $0.00 |
| | SS worksheet: 1 $57,936.00; 2 = 50% $28,968.00; 3 = 1z+2b+3b+4b+5b+7a+8 $80,969.17; 5 = 2+3+2a $109,937.17; 7 = 5 - 10 $109,937.17; 8 $32,000.00; 9 $77,937.17; 10 $12,000.00; 11 $65,937.17; 12 $12,000.00; 13 $6,000.00; 14 $6,000.00; 15 = 85% x 11 $56,046.59; 16 $62,046.59; 17 = 85% x 1 $49,245.60; 18 = min(16, 17) | |
| Form 1040 line 6b | Social Security Benefits Worksheet line 18 | $49,245.60 |
| Form 1040 line 9 | 1z + 2b + 3b + 4b + 5b + 6b + 7a + 8 | $130,214.77 |
| Form 1040 line 11a | line 9 - line 10 | $130,214.77 |
| Form 1040 line 11b | line 11a | $130,214.77 |
| | standard deduction $31,500.00 + §63(f) 2 x $1,600.00 | |
| Form 1040 line 12e | standard deduction (mfj) | $34,700.00 |
| Schedule 1-A line 37 | 2 x ($6,000 - 6% x max(MAGI - $150,000.00, 0)) | $12,000.00 |
| Schedule 1-A line 38 | no tips, overtime or car-loan interest | $12,000.00 |
| Form 1040 line 13a | no qualified business income | $0.00 |
| Form 1040 line 13b | Schedule 1-A line 38 | $12,000.00 |
| Form 1040 line 14 | 12e + 13a + 13b | $46,700.00 |
| Form 1040 line 15 | line 11b - line 14 | $83,514.77 |
| | exact rate-schedule tax (what the engine computes): $9,544.77 | |
| Form 1040 line 16 | Tax Table row $83,500-$83,550: schedule tax on the midpoint $83,525.00, rounded | $9,546.00 |
| Form 1040 line 17 | no AMT (Schedule 2 line 3) | $0.00 |
| Form 1040 line 18 | 16 + 17 | $9,546.00 |
| | Schedule R: 10 and 12 = $7,500.00; 13c = untaxed Social Security 6a - 6b = $8,690.40; 17 = half of AGI over $10,000.00 = $60,107.39; 19 = $0.00; 20 = 15% = $0.00; 21 = line 18 less Schedule 3 lines 1 and 2 = $9,546.00 | |
| Form 1040 line 19 | no qualifying children | $0.00 |
| Form 1040 line 20 | Schedule 3 line 8: no other credits | $0.00 |
| Form 1040 line 21 | 19 + 20 | $0.00 |
| Form 1040 line 22 | 18 - 21 | $9,546.00 |
| Schedule 2 line 21 | Schedule 2 total other taxes | $0.00 |
| Form 1040 line 23 | Schedule 2 line 21 | $0.00 |
| Form 1040 line 24 | 22 + 23 | $9,546.00 |
| Form 1040 line 28 | no additional child tax credit (credit fully used) | $0.00 |
