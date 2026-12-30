# `ca_cpp_survivor_2026`: an early CPP pension, and a survivor's pension beside it

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R) and Form ON428 (5006-C), with
the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026). The CPP amounts are ESDC's, "Maximum Benefit
Amounts and Related Figures" (2026); the rules cited are the Canada Pension Plan's.

## The household

- People: `pat`, born September 1962, who dies in September 2026, and `robin`, born June 1964 (62), married, living in
  Ontario.
- Pat has received 900 a month of CPP since claiming at 60 (from October 2022).
- Robin claims CPP at 62. The Service Canada statement says 1,000 a month at 65. Robin also has a lifetime pension of 30,000
  from a registered pension plan, which they elect not to split.

## The Canada Pension Plan

| What | A month | Months | Amount | Arithmetic and source |
|---|---|---|---|---|
| Pat's pension | 900.00 | January to September | 8,100.00 | paid through the month of the death |
| Robin's pension | 784.00 | July to September | 2,352.00 | the first payment is the month after the birthday's; 36 months early: 1,000 x (1 - 36 x 0.6%) |
| Robin's survivor's pension | 554.58 | October to December | 1,663.73 | see below |
| Robin's pension from then | 829.56 | October to December | 2,488.69 | see below |
| Robin's line 11400 | | | 6,504.42 | |
| Death benefit | | | 2,500.00 | line 13000 of the one who receives it; no top-up: Pat had a pension and leaves a spouse |

- Pat's pension before the reduction for claiming at 60: 900 / (1 - 60 x 0.6%) = 900 / 0.64 = 1,406.25.
- A survivor under 65 gets the flat part and 37.5% of it: 238.17 + 527.34 (s.58(1)(a)).
- Beside a pension of their own, the 527.34 falls by 40% of the smaller of 527.34 and 1,000: by 210.94, to 316.41. The
  maximum for both, 1,441.25 (25% of 69,180 / 12), leaves 441.25 above Robin's 1,000, so it does not reduce it further. Paid:
  238.17 + 316.41 = 554.58.
- The 210.94 lost is taken out of what the early claim reduces (s.46(5)): (1,000 - 210.94) x 0.784 + 210.94 = 829.56.

## T1: federal return of `robin`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 11400 | CPP benefits | 6,504.42 | |
| 11500 | Pension | 30,000.00 | |
| 13000 | Other income | 2,500.00 | the death benefit |
| 23600 | Net income | 39,004.42 | |
| 30000 | Basic personal amount | 16,452.00 | |
| 30300 | Spouse amount | 8,352.00 | 16,452 - 8,100 |
| 31400 | Pension income amount | 2,000.00 | on the plan's pension; CPP is not eligible pension income |
| 33500 | Total amounts | 26,804.00 | |
| 35000 | Non-refundable credits | 3,752.56 | x 14% |
| 40400 | Tax on taxable income | 5,460.62 | 39,004.42 x 14% |
| 42000 | Net federal tax | 1,708.06 | |

## ON428: Ontario tax of `robin`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 1,969.72 | 39,004.42 x 5.05% |
| 58800 | Total amounts | 18,817.00 | 12,989 + spouse 11,029 - (8,100 - 1,103) = 4,032 + pension 1,796 |
| 61500 | Non-refundable credits | 950.26 | x 5.05% |
| | Ontario tax after credits | 1,019.46 | above 600: no reduction |
| 89 | Ontario Health Premium | 450.00 | 38,500 to 48,000 |
| 42800 | Ontario tax | 1,469.46 | |
| 43500 | Total payable | 3,177.52 | 1,708.06 + 1,469.46 |

`pat`'s final return has 8,100 of CPP benefits, under the basic personal amount: no tax.
