# `ca_oas_recovery_2026`: OAS and its recovery tax, and a partial OAS pension from 65

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R) and Form ON428 (5006-C), with
the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026). The OAS amounts are ESDC's for each quarter of
2026, and the recovery threshold Canada.ca's, "Old Age Security pension recovery tax".

## The household

- People: `pat`, born June 1957 (69 in June), and `robin`, born June 1961, married, living in Ontario all year.
- Pat has 50 years in Canada after 18 and has received OAS and 1,200 a month of CPP since 65, with a lifetime pension of 120,000
  from a registered pension plan. They elect not to split it.
- Robin has 24 years in Canada before 2026, and claims OAS and CPP (800 a month at 65 on the statement) in the month of the
  65th birthday.

## Old Age Security and the Canada Pension Plan

| What | Amount | Arithmetic and source |
|---|---|---|
| Pat's OAS (line 11300) | 8,999.49 | 3 x (742.31 + 743.05 + 751.97 + 762.50), the full pension |
| Pat's CPP (line 11400) | 14,400.00 | 12 x 1,200 |
| Robin's OAS (line 11300) | 2,726.05 | 24.5 years in June, so 24 / 40 of the full pension, from July: 3 x 451.182 + 3 x 457.50 |
| Robin's CPP (line 11400) | 4,800.00 | 6 x 800, from July |

## T1: federal return of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 11500 | Pension | 120,000.00 | |
| 23400 | Net income before adjustments | 143,399.49 | |
| 23500 | Social benefits repayment | 7,211.47 | 15% x (143,399.49 - 95,323), less than the pension received |
| 23600 | Net income | 136,188.02 | |
| 30000 | Basic personal amount | 16,452.00 | below 181,440 |
| 30100 | Age amount | 0.00 | 9,208 - 15% x (136,188.02 - 46,432) is negative |
| 30300 | Spouse amount | 8,925.95 | 16,452 - Robin's 7,526.05 |
| 31400 | Pension income amount | 2,000.00 | on the plan's pension: OAS and CPP are not eligible pension income |
| 32600 | Transferred from the spouse | 9,208.00 | Robin's age amount: Robin's income is under the basic personal amount |
| 33500 | Total amounts | 36,585.95 | |
| 35000 | Non-refundable credits | 5,122.03 | x 14% |
| 40400 | Tax on taxable income | 25,167.41 | 8,193.22 + 58,522 x 20.5% + 19,143.0165 x 26% |
| 42000 | Net federal tax | 20,045.38 | no minimum tax: income is below its exemption |
| 42200 | Social benefits repayment | 7,211.47 | line 23500 |

## ON428: Ontario tax of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 10,822.57 | 2,721.4955 + 53,894 x 9.15% + 28,403.0165 x 11.16% |
| 58800 | Total amounts | 25,732.95 | 12,989 + spouse 11,029 - (7,526.046 - 1,103) = 4,605.954 + pension 1,796 + Robin's age amount 6,342 |
| 61500 | Non-refundable credits | 1,299.51 | x 5.05% |
| | Ontario tax after credits | 9,523.06 | |
| | Surtax | 1,488.75 | 20% x (9,523.06 - 5,818) + 36% x (9,523.06 - 7,446) |
| 89 | Ontario Health Premium | 750.00 | 72,600 to 200,000 |
| 42800 | Ontario tax | 11,761.81 | |
| 43500 | Total payable | 39,018.67 | 20,045.38 + 7,211.47 + 11,761.81 |

Nothing is withheld from Pat's OAS in 2026: the returns that would set it are of years before the run. `robin` has a net income of
7,526.05 (2,726.05 + 4,800) and pays nothing.
