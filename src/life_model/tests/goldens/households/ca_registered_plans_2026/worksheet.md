# `ca_registered_plans_2026`: RRSP and TFSA contributions beside a spouse's RRIF

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Schedule 2 and Form ON428 (5006-C), with
the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born June 1965 (61 at the year's end), and `robin`, born June 1954 (72), married, living in Ontario
  all year.
- Income: Pat's salary of 80,000 in twelve equal paycheques; Robin's RRIF minimum.
- Pat contributes 10,000 to an RRSP (room: 15,000) and 5,000 to a TFSA (room: 9,000).
- They elect no pension splitting.
- Left out: CPP and OAS (the spec claims neither).

## The registered plans

| What | Amount | Arithmetic and source |
|---|---|---|
| Pat's RRSP deduction | 10,000.00 | within the room of 15,000 |
| Pat's TFSA contribution | 0.00 | not deducted, and no line of the return |
| Robin's RRIF minimum | 26,400.00 | 500,000 x 5.28%: 71 on January 1 (CRA, "Chart - Prescribed factors") |
| Withheld from the minimum | 0.00 | Guide T4040, Chart 5 |

## T1: federal returns

| Line | What | Pat | Robin | Arithmetic and source |
|---|---|---|---|---|
| 10100 | Employment income | 80,000.00 | | |
| 11500 | RRIF income | | 26,400.00 | 65 or older |
| 20800 | RRSP deduction | 10,000.00 | | |
| 22215 | Enhanced CPP | 927.00 | | as in `ca_employee_2026` |
| 23600 | Net income | 69,073.00 | 26,400.00 | |
| 30000 | Basic personal amount | 16,452.00 | 16,452.00 | |
| 30100 | Age amount | | 9,208.00 | net income below 46,432 |
| 30300 | Spouse amount | 0.00 | | 16,452 - 26,400 is negative |
| 30800, 31200, 31260 | CPP, EI, employment | 6,143.52 | | 3,519.45 + 1,123.07 + 1,501 |
| 31400 | Pension income amount | | 2,000.00 | |
| 32600 | Transferred from the spouse | 1,260.00 | | Schedule 2: 27,660 - 26,400 of Robin's 11,208 is not needed |
| 33500 | Total amounts | 23,855.52 | 27,660.00 | |
| 35000 | Non-refundable credits | 3,339.77 | 3,872.40 | x 14% |
| 40400 | Tax on taxable income | 10,355.97 | 3,696.00 | 8,193.22 + 10,550 x 20.5%; 26,400 x 14% |
| 42000 | Net federal tax | 7,016.20 | 0.00 | |

## ON428: Ontario tax

| Line | What | Pat | Robin | Arithmetic and source |
|---|---|---|---|---|
| | Ontario tax on taxable income | 4,110.65 | 1,333.20 | 2,721.4955 + 15,182 x 9.15%; 26,400 x 5.05% |
| 58800 | Total amounts | 17,631.52 | 21,127.00 | 12,989 + 4,642.52; 12,989 + 6,342 + 1,796 |
| 61500 | Non-refundable credits | 890.39 | 1,066.91 | x 5.05%. Robin needs all of them: nothing is transferred |
| | Ontario tax after credits | 3,220.26 | 266.29 | |
| | Ontario tax reduction | 0.00 | 266.29 | 2 x 300 - tax: 333.71 covers Robin's tax |
| 89 | Ontario Health Premium | 600.00 | 300.00 | 48,600 to 72,000; 25,000 to 36,000 |
| 42800 | Ontario tax | 3,820.26 | 300.00 | |
| 43500 | Total payable | 10,836.45 | 300.00 | |
