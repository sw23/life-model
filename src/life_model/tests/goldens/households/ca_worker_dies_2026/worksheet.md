# `ca_worker_dies_2026`: an employee who dies in June, and an heir with a business

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Schedule 8 (5000-S8) and Form ON428
(5006-C), with the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born June 1980, who dies in June 2026 at 46 after the month's pay, and `robin`, born June 1980, the heir, who is not
  Pat's spouse. Both live in Ontario.
- Income: Pat's salary of 120,000, 10,000 a month, so 60,000 to June. Robin's business makes 45,000 in the year.
- Left out: the death benefit of the CPP (the spec has no CPP entry). Pat's bank account passes to Robin untaxed.

## Payroll of `pat`

What the employer withholds each month, not knowing of the death:

| Item | Monthly earnings | Rate | Amount | Six months |
|---|---|---|---|---|
| CPP | 10,000 - 291.67 = 9,708.33 | 5.95% | 577.65 | 3,465.88 |
| EI | 10,000 | 1.63% | 163.00 | 978.00 |
| Income tax | | T4127, below | 2,239.27 | 13,435.60 |

T4127 takes twelve such months: 120,000 less 12 x 97.0833 of enhanced CPP is 118,835. Federal: 8,193.22 + 11,997.01 + 1,790 x 26% =
20,655.63, less 14% x (16,452 + 1,501 + 3,519.45 + 1,123.07) = 3,163.3728, is 17,492.2572. Ontario: 2,721.4955 + 53,894 x 9.15% +
11,050 x 11.16% = 8,885.9765, less 5.05% x (12,989 + 3,519.45 + 1,123.07) = 890.3918, is 7,995.5847; the surtax is 20% x 2,177.5847 +
36% x 549.5847 = 633.3675 and the premium 750. In all 26,871.2094, a twelfth of it a month.

## Schedule 8 of `pat`

Part 2: CPP applies to six months (h: through the month of the death). The maximums for them are 37,300 of pensionable earnings, 5,200 of
second additional and 42,500 in all, and the exemption is 1,750. The earnings themselves are not prorated.

| Line | What | Amount | Arithmetic |
|---|---|---|---|
| 1 | Pensionable earnings | 60,000.00 | T4 box 26 |
| 2 | The lesser of it and line D | 42,500.00 | |
| 4 | Second additional | 5,200.00 | 42,500 - 37,300 |
| 7 | Base and first additional | 35,550.00 | 42,500 - 5,200 - 1,750 |
| 11 | Required base | 1,759.73 | x 4.95% |
| 12 | Required first additional | 355.50 | x 1% |
| 22 | Required second additional | 208.00 | 5,200 x 4% |
| 24 | Overpayment | 1,142.65 | 3,465.875 - 2,323.225 |

EI is not prorated: 60,000 x 1.63% = 978.00 is what was withheld.

## T1: federal return of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 10100, 15000 | Employment income | 60,000.00 | T4 box 14 |
| 22215 | Enhanced CPP | 563.50 | 355.50 + 208 |
| 23600 | Net income | 59,436.50 | |
| 30000 | Basic personal amount | 16,452.00 | not prorated in the year of death |
| 30800 | Base CPP | 1,759.73 | |
| 31200 | EI premiums | 978.00 | |
| 31260 | Canada employment amount | 1,501.00 | |
| 33500 | Total amounts | 20,690.73 | |
| 35000 | Non-refundable credits | 2,896.70 | x 14% |
| 40400 | Tax on taxable income | 8,380.49 | 8,193.22 + 913.50 x 20.5% |
| 42000 | Net federal tax | 5,483.79 | |

## ON428: Ontario tax of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 3,228.91 | 2,721.4955 + 5,545.50 x 9.15% |
| 58800 | Total amounts | 15,726.73 | 12,989 + 1,759.725 + 978 |
| 61500 | Non-refundable credits | 794.20 | x 5.05% |
| 62140 | LIFT credit | 0.00 | 875 - 5% x (59,436.50 - 32,500) is below zero |
| 89 | Ontario Health Premium | 600.00 | 48,600 to 72,000 |
| 42800 | Ontario tax | 3,034.71 | 2,434.71 + 600 |
| 43500 | Total payable | 8,518.50 | 5,483.7860 + 3,034.7091 |
| 43700 | Tax deducted | 13,435.60 | |
| 44800 | CPP overpayment | 1,142.65 | |
| 48500 | Refund | -6,059.76 | 8,518.4951 - 13,435.6047 - 1,142.65 |

## The return of `robin`

Pat's pay is not Robin's, so the whole basic exemption is left for the profit (Schedule 8, Part 4: no employment income).

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 13500 | Business income | 45,000.00 | |
| | Schedule 8, line 9 | 41,500.00 | 45,000 - 3,500 |
| 42100 | CPP payable | 4,938.50 | 41,500 x (9.9% + 2%) |
| 31000 | Base CPP, the half that is credited | 2,054.25 | 41,500 x 9.9% / 2 |
| 22200 | CPP deducted | 2,884.25 | 2,054.25 + 41,500 x 2% |
| 23600 | Net income | 42,115.75 | |
| 33500 | Total amounts | 18,506.25 | 16,452 + 2,054.25 |
| 40400 | Tax on taxable income | 5,896.21 | x 14% |
| 42000 | Net federal tax | 3,305.33 | less 2,590.875 |
| | Ontario tax on taxable income | 2,126.85 | x 5.05% |
| 58800 | Total amounts | 15,043.25 | 12,989 + 2,054.25 |
| 61500 | Non-refundable credits | 759.68 | x 5.05% |
| 89 | Ontario Health Premium | 450.00 | 38,500 to 48,000 |
| 42800 | Ontario tax | 1,817.16 | 1,367.1613 + 450: twice the reduction's 300 is less than the tax |
| 43500 | Total payable | 10,060.99 | 3,305.33 + 1,817.1613 + 4,938.50 |
