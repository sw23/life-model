# `ca_couple_interest_2026`: a retired Ontario couple living on interest

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R), Schedules 2
and 9, Form ON428 (5006-C) and Schedule ON(S2), with the 2026 amounts of the CRA's indexation page, T4127 (124th
edition, Tables 8.22 and 8.23) and Form TD1ON (2026).

## The household

- People: `pat`, born January 1956 (70), and `robin`, born January 1959 (67), married, living in Ontario all year.
- Income: interest only. Pat's savings of 1,500,000 at an effective 4% earn 60,000; Robin's 250,000 earn 10,000. Both
  accounts are reserves nothing is drawn from, so the balance is constant apart from its own interest.
- Pat gives 1,000 to a registered charity.
- Left out: CPP and OAS, which people of these ages would normally receive (the spec claims neither).

## T1: federal return, Pat

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 12100 | Interest | 60,000.00 | 1,500,000 x 4% |
| 23600 | Net income | 60,000.00 | no deductions |
| 26000 | Taxable income | 60,000.00 | |
| 30000 | Basic personal amount | 16,452.00 | net income is below 181,440 |
| 30100 | Age amount | 7,172.80 | 9,208 - 15% x (60,000 - 46,432) = 9,208 - 2,035.20 |
| 30300 | Spouse amount | 6,452.00 | 16,452 - Robin's net income of 10,000 |
| 32600 | Transferred from spouse | 9,208.00 | Schedule 2: Robin's age amount; his 10,000 is below his own 16,452 |
| 33500 | Total amounts | 39,284.80 | sum |
| 33800 | Credit on the amounts | 5,499.87 | 39,284.80 x 14% |
| 34900 | Donations | 260.00 | Schedule 9: 200 x 14% + 800 x 29% = 28 + 232 |
| 34990 | Top-up tax credit | 0.00 | 5,499.87 + 28 is below 58,523 x 14% = 8,193.22 |
| 35000 | Non-refundable credits | 5,759.87 | |
| 40400 | Tax on taxable income | 8,496.01 | 8,193.22 + (60,000 - 58,523) x 20.5% = 8,193.22 + 302.785 |
| 42000 | Net federal tax | 2,736.13 | 8,496.005 - 5,759.872 |

## ON428: Ontario tax, Pat

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 3,280.47 | 53,891 x 5.05% + 6,109 x 9.15% = 2,721.4955 + 558.9735 |
| 58040 | Basic personal amount | 12,989.00 | |
| 58080 | Age amount | 4,423.50 | 6,342 - 15% x (60,000 - 47,210) = 6,342 - 1,918.50 |
| 58120 | Spouse amount | 2,132.00 | 11,029 + 1,103 - 10,000 |
| 58640 | Transferred from spouse | 6,342.00 | Ontario Schedule 2: Robin's age amount; 10,000 is below 12,989 |
| 58800 | Total amounts | 25,886.50 | |
| 58969 | Donations | 99.38 | 200 x 5.05% + 800 x 11.16% = 10.10 + 89.28 |
| 61500 | Non-refundable credits | 1,406.65 | 25,886.50 x 5.05% + 99.38 = 1,307.268 + 99.38 |
| | Ontario tax after credits | 1,873.82 | below 5,818: no surtax; above 2 x 300: no reduction |
| 89 | Ontario Health Premium | 600.00 | taxable income from 48,600 to 72,000 |
| 42800 | Ontario tax | 2,473.82 | 1,873.82 + 600 |

## Robin

Interest of 10,000 is below his basic amounts, federal (16,452) and Ontario (12,989), and below the health premium's
20,000: no tax. His age amount (9,208 at a net income below 46,432) goes to Pat.
