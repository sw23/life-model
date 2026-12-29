# `ca_employee_2026`: an Ontario employee paid 80,000 a year

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Schedule 8 and Form ON428 (5006-C), with
the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born January 1986 (40), single, living in Ontario all year.
- Income: a salary of 80,000 in twelve equal paycheques from one employer. No pension plan, no other income.

## Payroll

| Item | Earnings | Rate | Maximum | Amount |
|---|---|---|---|---|
| CPP, base | 74,600 - 3,500 = 71,100 | 4.95% | 3,519.45 | 3,519.45 |
| CPP, first additional | 71,100 | 1.00% | 711.00 | 711.00 |
| CPP2 | 80,000 - 74,600 = 5,400 | 4.00% | 416.00 | 216.00 |
| EI | 68,900 | 1.63% | 1,123.07 | 1,123.07 |

A month's CPP is (6,666.67 - 291.67) x 5.95% = 379.31. Twelve would be 4,551.75, so December stops at the maximum.

## T1: federal return

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 10100 | Employment income | 80,000.00 | T4 box 14 |
| 22215 | Enhanced CPP | 927.00 | Schedule 8, line 48: 711 + 216 |
| 23600 | Net income | 79,073.00 | |
| 30000 | Basic personal amount | 16,452.00 | |
| 30800 | Base CPP | 3,519.45 | |
| 31200 | EI premiums | 1,123.07 | |
| 31260 | Canada employment amount | 1,501.00 | |
| 33500 | Total amounts | 22,595.52 | |
| 35000 | Non-refundable credits | 3,163.37 | 22,595.52 x 14% |
| 40400 | Tax on taxable income | 12,405.97 | 58,523 x 14% + 20,550 x 20.5% = 8,193.22 + 4,212.75 |
| 42000 | Net federal tax | 9,242.60 | |

## ON428: Ontario tax

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 5,025.65 | 53,891 x 5.05% + 25,182 x 9.15% = 2,721.4955 + 2,304.153 |
| 58800 | Total amounts | 17,631.52 | 12,989 + 3,519.45 + 1,123.07 |
| 61500 | Non-refundable credits | 890.39 | x 5.05% |
| | Ontario tax after credits | 4,135.26 | below 5,818: no surtax; no reduction; no LIFT credit at this income |
| 89 | Ontario Health Premium | 750.00 | taxable income from 72,600 to 200,000 |
| 42800 | Ontario tax | 4,885.26 | |
| 43500 | Total payable | 14,127.85 | 9,242.5972 + 4,885.2567 |
