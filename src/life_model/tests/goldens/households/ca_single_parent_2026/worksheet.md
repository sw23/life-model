# `ca_single_parent_2026`: an Ontario single parent with a child in care

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Form T778,
Form ON428 (5006-C) and Schedule ON479-A, with the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and
Form TD1ON (2026).

## The household

- People: `pat`, born February 1990 (36), single, living in Ontario all year, with one child, Kit, born in May 2022 (4 at
  the end of 2026).
- Income: a salary of 50,000 in twelve equal paycheques from one employer.
- Pat pays 9,600 for child care and 18,000 of rent in the year. The spending includes the child's other costs.
- Prices rise by 2% a year.

## Payroll

| Item | Earnings | Rate | Amount |
|---|---|---|---|
| CPP, base | 50,000 - 3,500 = 46,500 | 4.95% | 2,301.75 |
| CPP, first additional | 46,500 | 1.00% | 465.00 |
| EI | 50,000 | 1.63% | 815.00 |

## T1: federal return

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 10100 | Employment income | 50,000.00 | T4 box 14 |
| 21400 | Child care expenses | 8,000.00 | Form T778: the least of 9,600 paid, 8,000 for a child of 6 or less, and 2/3 x 50,000 |
| 22215 | Enhanced CPP | 465.00 | |
| 23600 | Net income | 41,535.00 | 50,000 - 8,000 - 465 |
| 30000 | Basic personal amount | 16,452.00 | |
| 30400 | Eligible dependant | 16,452.00 | the basic amount less Kit's income of 0 |
| 30800 | Base CPP | 2,301.75 | |
| 31200 | EI premiums | 815.00 | |
| 31260 | Canada employment amount | 1,501.00 | |
| 33500 | Total amounts | 37,521.75 | |
| 35000 | Non-refundable credits | 5,253.05 | 37,521.75 x 14% |
| 40400 | Tax on taxable income | 5,814.90 | 41,535 x 14% |
| 42000 | Net federal tax | 561.86 | 5,814.90 - 5,253.045 |

## ON428 and ON479: Ontario

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 2,097.52 | 41,535 x 5.05% |
| 58160 | Eligible dependant | 11,029.00 | 11,029 + 1,103 - 0, at most 11,029 |
| 58800 | Total amounts | 27,134.75 | 12,989 + 11,029 + 2,301.75 + 815 |
| 61500 | Non-refundable credits | 1,370.30 | x 5.05% |
| | Ontario tax after credits | 727.21 | below 5,818: no surtax |
| | Ontario tax reduction | 727.21 | 2 x (300 + 554) - 727.21 = 980.79, at most the tax |
| 89 | Ontario Health Premium | 450.00 | 300 + 6% x (41,535 - 36,000), at most 450 |
| 42800 | Ontario tax | 450.00 | |
| 43500 | Total payable | 1,011.86 | 561.855 + 450 |
| 63050 | Child care tax credit | 4,400.00 | Schedule ON479-A: family income 41,535 + 8,000 = 49,535, above 45,000: 55% x 8,000 |
| 47900 | Provincial credits | 4,400.00 | |

## Benefits the return determines (July 2027 to June 2028)

Adjusted family net income is 41,535. The federal amounts are the CRA's for July 2027. Ontario's are not published yet: the
2025 return's grow by the 2% of 2026, each to the dollar.

| Benefit | Amount for the benefit year | Payments |
|---|---|---|
| Canada Child Benefit, Kit at 5 | 8,369 - 7% x (41,535 - 39,231) = 8,207.72 | 683.98 a month, July to May |
| The same, Kit at 6 (from the month after May 2028's birthday) | 7,062 - 161.28 = 6,900.72 | 575.06 in June |
| Ontario Child Benefit | 1,795 - 8% x (41,535 - 27,402) = 664.36 | 55.36 a month |
| GST/HST credit | 457 + 457 for Kit + 240 supplement = 1,154, below 47,639 | 288.50 a quarter |
| Ontario sales tax credit | 2 x 386 - 4% x (41,535 - 37,035) = 592.00 | |
| Ontario energy and property tax credit | occupancy cost 20% x 18,000 = 3,600; energy 296, property tax 360 + 74; 730 - 2% x 4,500 = 640.00 | |
| Ontario Trillium Benefit | 592 + 640 = 1,232.00, above 500 | 102.67 a month |
