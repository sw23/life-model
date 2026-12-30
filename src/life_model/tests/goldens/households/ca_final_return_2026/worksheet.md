# `ca_final_return_2026`: the final return of someone who leaves an RRSP and a fund to an heir

All amounts are in CAD. The 2026 forms are not published yet: the lines are those of the 2025 T1 (5000-R) and Form ON428 (5006-C), with
the 2026 amounts of the CRA's indexation page, T4127 (124th edition) and Form TD1ON (2026).

## The household

- People: `pat`, born June 1960, who dies in June 2026 at 66, and `robin`, born June 1980, the heir, who is not Pat's
  spouse. Both live in Ontario.
- Pat has no income before the death. At the death Pat owns 90,000 in a bank, an RRSP of 60,000, a TFSA of 20,000 and a
  fund worth 50,000 that cost 30,000.
- Left out: CPP and OAS (the spec claims neither).

## The deemed sales and income at death

| What | Amount | Arithmetic and source |
|---|---|---|
| Gain on the fund | 20,000.00 | 50,000 - 30,000: deemed sold just before the death, with no rollover to an heir who is not a spouse |
| RRSP | 60,000.00 | its whole value is Pat's income |
| TFSA | 0.00 | its value at the death is not taxed |

## T1: federal return of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 12700 | Taxable capital gains | 10,000.00 | 20,000 x 50% |
| 12900 | RRSP income | 60,000.00 | |
| 15000, 23600, 26000 | Total, net and taxable income | 70,000.00 | |
| 30000 | Basic personal amount | 16,452.00 | |
| 30100 | Age amount | 5,672.80 | 9,208 - 15% x (70,000 - 46,432) |
| 33500 | Total amounts | 22,124.80 | |
| 35000 | Non-refundable credits | 3,097.47 | x 14% |
| 40400 | Tax on taxable income | 10,546.01 | 8,193.22 + 11,477 x 20.5% |
| 42000 | Net federal tax | 7,448.53 | no minimum tax in the year of death |

## ON428: Ontario tax of `pat`

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | 4,195.47 | 2,721.4955 + 16,109 x 9.15% |
| 58800 | Total amounts | 15,912.50 | 12,989 + 6,342 - 15% x (70,000 - 47,210) |
| 61500 | Non-refundable credits | 803.58 | x 5.05% |
| 89 | Ontario Health Premium | 600.00 | 48,600 to 72,000 |
| 42800 | Ontario tax | 3,991.89 | 3,391.89 + 600 |
| 43500 | Total payable | 11,440.42 | 7,448.53 + 3,991.89 |

`robin` has no income and pays nothing; Pat's final return is settled with Robin's.
