# Quickstart

This page runs an example household, looks inside one year, and measures what an earlier retirement would cost. It
takes a few minutes and needs only the package:

```bash
pip install life-model
```

The amounts shown come from one version of the package. Yours can differ a little, since tax data and rules are
updated between releases.

:::{tip}
To fill in a form instead, use the [web app](https://sw23.github.io/life-model/), which has the same example under
"Start from". Its "Open file" and "Save file" buttons read and write the file that this page works with.
:::

## 1. Copy an example household

A household is described in one YAML file, the *household spec*. Copy one of the examples to edit:

```bash
life-model examples --copy married_homeowners my-models/h.yaml
```

John and Jane are married, both work, own a home with a mortgage, and save for their son's college. Part of the file:

```yaml
people:
- id: john
  name: John
  age: 44
  retirement_age: 60
  spending:
    amount_annual: 12000
    growth_pct: 5
  jobs:
  - id: john_job
    company: Pizza Papa
    salary_annual: 50000
    raise_pct: 1
```

Rates are percentages (`5` is 5%), and amounts say whether they are `_annual` or `_monthly`.

:::{tip}
If the file describes real people, keep it out of version control. The life-model repository ignores `my-models/`
for that; in your own project, add it to `.gitignore`.
:::

## 2. Check it

```bash
life-model validate my-models/h.yaml
```

This finds mistakes such as a misspelled field or a 401(k) for a job that does not exist, without running anything.

## 3. Run it

```bash
life-model run my-models/h.yaml --seed 1 --out my-models/out
```

You get a row per year and a summary, shortened here:

```text
Year    Income    Taxes  Spending  Housing  Bank Balance      Debt   Net Worth
2026  $116,800  $17,633   $36,140  $22,848       $81,117  $241,170    $544,171
2027  $124,445  $19,239   $37,580  $23,154       $95,463  $228,339    $632,676
2028  $127,158  $19,591   $39,087  $23,473      $104,794  $214,842    $726,009
...

Married homeowners: 2026-2072, seed 1, nominal dollars
final net worth (2072): $6,749,525
net worth peak: $6,749,525 in 2072 (nominal); $1,732,850 in 2072 (start-year dollars)
shortfall years (bills carried as debt): none
```

Two things to know when reading it:

- **Amounts are nominal**: each year is in its own dollars, so later years look large. The $6.7 million of 2072 is worth
  $1.7 million in 2026 dollars. Add `--real-terms` to report everything in the first year's money.
- **A shortfall year** is one where the household could not pay a bill and carried it as debt. `none` means the plan
  holds under these assumptions.

`--out` also writes every column of every year to `my-models/out/result.json`. The [outputs glossary](outputs.md)
explains them.

## 4. Look inside a year

```bash
life-model explain my-models/h.yaml --year 2035
```

The answer lists where the money came from, which bills it paid, and how the tax was worked out:

```text
## Income
- wage from Pizza Papa (John): $54,684
- match from Pizza Papa (John): $1,641
- wage from Bargain Ben (Jane): $91,207
...

## Tax returns
### John, Jane (married filing jointly, DEFAULT)
- total income $124,263, adjustments $0, AGI $124,263
- standard deduction $42,000 → taxable income $82,263
...
- marginal rate 12%, effective federal rate 5.0%
```

## 5. Compare a decision

What if John retires at 58 instead of 60? `compare` runs the household twice, with and without the change:

```bash
life-model compare my-models/h.yaml --seed 1 --set 'people[john].retirement_age=58'
```

```text
changes (seed 1): set people[john].retirement_age=58
final net worth: $6,749,525 -> $6,443,191 (-$306,334)
total taxes: $524,619 -> $455,059 (-$69,559)
...
```

Your file is not changed.

## 6. Test it against uncertain markets

So far, returns and inflation were the same every year. `montecarlo` runs many trials with random ones and reports how
often the plan holds:

```bash
life-model montecarlo my-models/h.yaml --scenario stochastic --n 100 --seed 7
```

```text
success rate: 100.0% (share of trials in which the household never carried unpaid bills as new debt)
final net worth: p10 $6,304,131, p50 $6,663,662, p90 $7,080,624
```

One trial in ten ends below the `p10` figure, and one in ten above `p90`.

## The same in Python

The main commands have matching functions:

```python
import life_model

result = life_model.run("my-models/h.yaml", seed=1)
print(result.model_frame[["Year", "Income", "Taxes", "Net Worth"]].head(3))  # a pandas DataFrame
print(life_model.explain(result, 2035))

change = {"people": {"john": {"retirement_age": 58}}}
comparison = life_model.compare("my-models/h.yaml", change)
print(comparison.to_dict()["deltas"]["final_net_worth"])
```

## Next steps

- [Modeling a household](modeling-a-household.md) goes from your own statements to a complete household.
- [Household spec](household-spec.md) lists every field.
- [Command line, Python and MCP](cli.md) covers every command, and the server for AI agents.
- [Configuration](configuration.md) changes the tax constants, the economy and the scenarios.
