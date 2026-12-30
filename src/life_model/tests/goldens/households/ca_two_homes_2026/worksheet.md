# `ca_two_homes_2026`: the last return of someone who leaves two homes, with nobody to inherit

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R) and Form ON428 (5006-C), with
the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born June 1960, who dies in June 2026 at 66, in Ontario, with no spouse and nobody to inherit.
- Pat has no income before the death. At the death Pat owns 90,000 in a bank and two homes without a mortgage: a cottage
  bought in 2006 for 300,000, worth 615,000, and a house bought in 2016 for 300,000, worth 520,000. Both were lived in every year.
- Left out: CPP and OAS (features not filled in).

## The principal residence exemption (Income Tax Folio S1-F3-C2, 2.13 and 2.20)

Both homes are deemed sold just before the death. The exempt part of a gain is (1 + years designated) / years owned, and only one home
can be designated for a year.

| Home | Gain | Years owned | Gain a year | Years designated | Exempt | Taxed |
|---|---|---|---|---|---|---|
| House | 220,000 | 11 (2016 to 2026) | 20,000 | 10 (2016 to 2025) | 11/11: 220,000 | 0 |
| Cottage | 315,000 | 21 (2006 to 2026) | 15,000 | 11 (2006 to 2015, and 2026) | 12/21: 180,000 | 135,000 |

The other way round, with 2006 to 2025 to the cottage and 2026 to the house, 9/11 of 220,000 would be taxed: 180,000.

## T1: federal return of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 12700 | Taxable capital gains | 67,500.00 | 135,000 x 50% |
| 15000, 23600, 26000 | Total, net and taxable income | 67,500.00 | |
| 30000 | Basic personal amount | 16,452.00 | |
| 30100 | Age amount | 6,047.80 | 9,208 - 15% x (67,500 - 46,432) |
| 33500 | Total amounts | 22,499.80 | |
| 35000 | Non-refundable credits | 3,149.97 | x 14% |
| 40400 | Tax on taxable income | 10,033.51 | 8,193.22 + 8,977 x 20.5% |
| 42000 | Net federal tax | 6,883.53 | no minimum tax in the year of death |

## ON428: Ontario tax of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 3,966.72 | 2,721.4955 + 13,609 x 9.15% |
| 58800 | Total amounts | 16,287.50 | 12,989 + 6,342 - 15% x (67,500 - 47,210) |
| 61500 | Non-refundable credits | 822.52 | x 5.05% |
| 89 | Ontario Health Premium | 600.00 | 48,600 to 72,000 |
| 42800 | Ontario tax | 3,744.20 | 3,144.20 + 600 |
| 43500 | Total payable | 10,627.73 | 6,883.53 + 3,744.20 |

## What the estate pays

| What | Amount | Arithmetic and source |
|---|---|---|
| Estate Administration Tax | 17,625.00 | 15 for each 1,000 above 50,000 of 90,000 + 615,000 + 520,000 = 1,225,000 (Ontario Ministry of Finance) |
| The last return | 10,627.73 | |

`test_ca_death.py` checks the Estate Administration Tax, which is on no line of the return.
