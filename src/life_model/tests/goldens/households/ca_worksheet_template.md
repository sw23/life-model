# `ca_<case>_<year>`: <one-line description> (template)

Copy this file to `ca_<case>_<year>/worksheet.md` and fill in every line from the forms, not from the engine. All
amounts are in CAD. Cite the form, line and year of every figure, and the primary source of every rate or amount
(the CRA's forms and indexation release, ESDC / Service Canada, the Ontario Ministry of Finance), with the document
and its vintage. A golden is reviewed by a person against the forms before it is committed.

## The household

- People: <id, birth month, province (ON), marital status>.
- Income for the year, by source and person: <employment (T4), pensions (T4A), CPP and OAS (T4A(P), T4A(OAS)),
  interest and dividends (T5, eligible or not), capital gains (T5008 and the ACB worksheet), RRSP and RRIF
  withdrawals (T4RSP, T4RIF)>.
- Accounts and room: <RRSP deduction limit (Notice of Assessment), TFSA room (CRA My Account), FHSA>.
- What the spec models and what it leaves out (and why).

## T1: federal return

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| 10100 | Employment income | | T4 box 14 |
| 15000 | Total income | | sum of lines 10100-14600 |
| 23600 | Net income | | line 15000 less deductions |
| 26000 | Taxable income | | |
| 30000 | Basic personal amount | | <year> amount, phase-down if net income is above <threshold> |
| 33500 | Federal non-refundable credits | | sum of the amounts |
| 35000 | Credits at the lowest rate | | line 33500 x <rate> |
| 42000 | Net federal tax | | Schedule 1 |
| 42100 | CPP contributions payable on self-employment | | Schedule 8 |
| 43700 | Total income tax deducted | | T4 box 22 and other slips |
| 48500 | Balance owing (refund) | | |

## ON428: Ontario tax

| Line | What | Amount | Arithmetic and source |
|---|---|---|---|
| | Ontario tax on taxable income | | ON428 Part A, <year> brackets |
| | Ontario non-refundable credits | | |
| | Ontario surtax | | the two tiers |
| | Ontario Health Premium | | the schedule |
| | Ontario tax reduction | | |
| | Ontario tax | | |

## Payroll (each employer)

| Item | Earnings | Rate | Maximum | Amount |
|---|---|---|---|---|
| CPP (base and first additional) | | | | |
| CPP2 | | | | |
| EI | | | | |

## Benefits the return determines (July of the next year to June)

| Benefit | Adjusted family net income | Amount for the benefit year | Payments |
|---|---|---|---|
| Canada Child Benefit | | | monthly |
| Ontario Child Benefit | | | monthly |
| GST/HST credit | | | quarterly |
| Ontario Trillium Benefit | | | monthly, or once in July |

## `expected.json`

```json
{
  "year": 2026,
  "lines": {"<person id>": {"T1:15000": 0.0, "T1:26000": 0.0, "T1:42000": 0.0, "ON428:<line>": 0.0}},
  "benefits": {"<person id>": {"ccb 2027-07": 0.0}},
  "tolerance": {"default": 0.01},
  "xfail": {}
}
```

Keys are `<form>:<line>` as the Canadian return reports them (`CAReturn.lines`); a per-line tolerance or an
`xfail` (a line the engine cannot match yet, with the reason) is keyed `<person id>/<form>:<line>`.
