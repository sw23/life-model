# `ca_pension_split_2026`: a retired Ontario couple splitting a pension

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Form T1032 and Form ON428 (5006-C), with
the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born January 1956 (70), and `robin`, born January 1964 (62), married, living in Ontario all year.
- Income: Pat's lifetime pension of 70,000 from a registered pension plan; Robin's 4,000 of interest (100,000 at an
  effective 4%).
- They elect to split 40% of the pension: 28,000 (Form T1032, line 22; at most 50%).
- Left out: CPP and OAS (the spec claims neither).

## T1: federal returns

| Line | What | Pat | Robin | Arithmetic and source |
|---|---|---|---|---|
| 11500 | Pension | 70,000.00 | | |
| 11600 | Elected split pension | | 28,000.00 | 70,000 x 40% |
| 12100 | Interest | | 4,000.00 | |
| 21000 | Split pension deducted | 28,000.00 | | |
| 23600 | Net income | 42,000.00 | 32,000.00 | |
| 30000 | Basic personal amount | 16,452.00 | 16,452.00 | |
| 30100 | Age amount | 9,208.00 | | Pat's net income is below 46,432 |
| 30300 | Spouse amount | 0.00 | | 16,452 - 32,000 is negative |
| 31400 | Pension income amount | 2,000.00 | 2,000.00 | a pension plan's payments count at 62 too (T1032, line 33) |
| 33500 | Total amounts | 27,660.00 | 18,452.00 | |
| | Credits | 3,872.40 | 2,583.28 | x 14% |
| 40400 | Tax on taxable income | 5,880.00 | 4,480.00 | x 14% |
| 42000 | Net federal tax | 2,007.60 | 1,896.72 | |

## ON428: Ontario tax

| Line | What | Pat | Robin | Arithmetic and source |
|---|---|---|---|---|
| | Ontario tax on taxable income | 2,121.00 | 1,616.00 | x 5.05% |
| 58800 | Total amounts | 21,127.00 | 14,785.00 | 12,989 + 6,342 + 1,796; 12,989 + 1,796 |
| 61500 | Non-refundable credits | 1,066.91 | 746.64 | x 5.05% |
| | Ontario tax after credits | 1,054.09 | 869.36 | above 600: no reduction |
| 89 | Ontario Health Premium | 450.00 | 300.00 | 38,500 to 48,000; 25,000 to 36,000 |
| 42800 | Ontario tax | 1,504.09 | 1,169.36 | |

## The plan's withholding (line 43700)

The plan withholds a twelfth a month of the tax on 70,000 a year at 70, claiming the age and pension amounts (T4127,
option 1; Form TD1).

- Federal: 8,193.22 + 11,477 x 20.5% = 10,546.005. Age amount 9,208 - 15% x (70,000 - 46,432) = 5,672.80. Credits
  (16,452 + 5,672.80 + 2,000) x 14% = 3,377.472. Tax 7,168.533.
- Ontario: 2,721.4955 + 16,109 x 9.15% = 4,195.469. Age amount 6,342 - 15% x (70,000 - 47,210) = 2,923.50. Credits
  17,708.50 x 5.05% = 894.27925. Tax 3,301.18975, and the premium of 600: 3,901.18975.
- Together 11,069.72. Pat's refund: 2,007.60 + 1,504.0865 - 11,069.72275 = -7,558.04.

Form T1032 (Step 5) also moves 40% of the withholding to Robin's return. The model leaves it on Pat's: the couple's
total is the same.
