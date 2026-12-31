# `ca_first_home_2026`: a first home bought with an FHSA and the Home Buyers' Plan

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Schedules 7, 8 and 15 and Form
ON428 (5006-C), with the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born January 1986 (40), single, living in Ontario all year. Pat never owned a home.
- Income: a salary of 80,000 in twelve equal paycheques, as in `ca_employee_2026`.
- Pat opened an FHSA in 2024. 16,000 went in before 2026, of which 3,000 is not deducted yet, and it is worth 25,000.
- The RRSP is worth 57,500, with 15,000 of room.
- Pat puts 1,000 a month into the RRSP and 666.67 a month into the FHSA, at the end of each month.
- On May 1 Pat withdraws the whole FHSA and 60,000 from the RRSP, and on May 20 buys a condo for 400,000.

## The first-home plans

| What | Amount | Arithmetic and source |
|---|---|---|
| FHSA contributions of the year | 2,666.67 | January to April: 4 x 666.67. The plan stops at the withdrawal, after which nothing is deductible |
| FHSA withdrawal, not income | 27,666.67 | 25,000 + 2,666.67 (CRA, "Withdrawals and transfers out of your FHSAs") |
| FHSA deduction | 5,666.67 | 3,000 + 2,666.67, within the year's limit of 8,000 (Schedule 15) |
| RRSP withdrawal, not income | 60,000.00 | the limit (CRA, "How to participate in the Home Buyers' Plan") |
| Left in the RRSP just after | 1,500.00 | 57,500 + 4 x 1,000 - 60,000 |
| In the 89 days before | 3,000.00 | February, March and April: the ends of those months are 62, 31 and 1 days before May 1; January 31 is 90 days before |
| Not deductible | 1,500.00 | 3,000 - 1,500 left (Income Tax Act, 146(5)(a)(iv.1)) |
| RRSP deduction | 10,500.00 | 12,000 - 1,500, within the room |
| Repayment due | 0.00 | the first is due in 2031, the fifth year after the withdrawal |

## T1: federal return

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 10100 | Employment income | 80,000.00 | T4 box 14 |
| 12900, 12905 | RRSP and FHSA income | 0.00 | |
| 20800 | RRSP deduction | 10,500.00 | |
| 20805 | FHSA deduction | 5,666.67 | |
| 22215 | Enhanced CPP | 927.00 | as in `ca_employee_2026` |
| 23600 | Net income | 62,906.33 | 80,000 - 10,500 - 5,666.67 - 927 |
| 31270 | Home buyers' amount | 10,000.00 | the condo is a first home: Pat never owned another (Income Tax Act, s.118.05) |
| 33500 | Total amounts | 32,595.52 | 16,452 + 3,519.45 + 1,123.07 + 1,501 + 10,000 |
| 35000 | Non-refundable credits | 4,563.37 | x 14% |
| 40400 | Tax on taxable income | 9,091.80 | 8,193.22 + 4,383.33 x 20.5% |
| 42000 | Net federal tax | 4,528.43 | |

## ON428: Ontario tax

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 3,546.40 | 2,721.4955 + 9,015.33 x 9.15% |
| 58800 | Total amounts | 17,631.52 | 12,989 + 3,519.45 + 1,123.07 |
| 61500 | Non-refundable credits | 890.39 | x 5.05% |
| | Ontario tax after credits | 2,656.01 | |
| 89 | Ontario Health Premium | 600.00 | 48,600 to 72,000 |
| 42800 | Ontario tax | 3,256.01 | |
| 43500 | Total payable | 7,784.44 | 4,528.4305 + 3,256.0067 |
