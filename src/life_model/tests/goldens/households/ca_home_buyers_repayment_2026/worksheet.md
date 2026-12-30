# `ca_home_buyers_repayment_2026`: a Home Buyers' Plan share repaid in part

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Schedules 7 and 8 and Form ON428
(5006-C), with the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born January 1986 (40), single, living in Ontario all year.
- Income: a salary of 80,000 in twelve equal paycheques, as in `ca_employee_2026`.
- Pat withdrew 16,500 under the Home Buyers' Plan in 2021 and has repaid 1,100 in each of 2023, 2024 and 2025.
- Pat contributes 600 to the RRSP, with 15,000 of room.

## The Home Buyers' Plan

| What | Amount | Arithmetic and source |
|---|---|---|
| The year's share | 1,100.00 | 13,200 over the 12 years left of 15 (CRA, "How to repay the amounts withdrawn from your RRSPs under the HBP") |
| Designated as a repayment | 600.00 | Schedule 7, line 24600: not deducted, and no room used |
| Income | 500.00 | 1,100 - 600, line 12900 |

## T1: federal return

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 10100 | Employment income | 80,000.00 | T4 box 14 |
| 12900 | RRSP income | 500.00 | |
| 20800 | RRSP deduction | 0.00 | |
| 22215 | Enhanced CPP | 927.00 | as in `ca_employee_2026` |
| 23600 | Net income | 79,573.00 | |
| 35000 | Non-refundable credits | 3,163.37 | 22,595.52 x 14%, as in `ca_employee_2026` |
| 40400 | Tax on taxable income | 12,508.47 | 8,193.22 + 21,050 x 20.5% |
| 42000 | Net federal tax | 9,345.10 | |

## ON428: Ontario tax

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 5,071.40 | 2,721.4955 + 25,682 x 9.15% |
| 61500 | Non-refundable credits | 890.39 | 17,631.52 x 5.05% |
| | Ontario tax after credits | 4,181.01 | |
| 89 | Ontario Health Premium | 750.00 | |
| 42800 | Ontario tax | 4,931.01 | |
| 43500 | Total payable | 14,276.10 | 9,345.0972 + 4,931.0067 |
