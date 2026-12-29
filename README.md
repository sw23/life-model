<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/sw23/life-model/main/.github/assets/logo-dark.svg">
    <img alt="life-model" src="https://raw.githubusercontent.com/sw23/life-model/main/.github/assets/logo-light.svg" width="390">
  </picture>
</h1>

<p align="center"><em>Simulate and visualize how life events impact financial growth</em></p>

[![PyPI](https://img.shields.io/pypi/v/life-model)](https://pypi.org/project/life-model/)
[![Python](https://img.shields.io/pypi/pyversions/life-model)](https://pypi.org/project/life-model/)
[![Tests](https://img.shields.io/github/actions/workflow/status/sw23/life-model/python-tox.yml?branch=main&label=tests)](https://github.com/sw23/life-model/actions/workflows/python-tox.yml)
[![License](https://img.shields.io/pypi/l/life-model)](https://github.com/sw23/life-model/blob/main/LICENSE)

life-model simulates a household's finances month by month: people, jobs, accounts, insurance, debt, housing and U.S.
taxes. Describe a household, run it, then change one thing at a time to see how it affects the outcome. Use it in your
browser, or as a Python package with a command line. It is built on the
[Mesa](https://github.com/projectmesa/mesa) agent-based modeling framework.

> **Beta.** life-model is still early in development and likely contains bugs. Use it at your own risk.

## Web app

**[Open the web app](https://sw23.github.io/life-model/)** to build a household in a form and see its future in charts,
with nothing to install. The simulation runs in your browser, and the household stays on your computer.

[![The web app, with a household's form beside its results](https://raw.githubusercontent.com/sw23/life-model/main/img/web-app.png)](https://sw23.github.io/life-model/)

[Using the web app][web-app] explains the form and the results. A household saved from it also runs with the command
line and Python below, from version 0.7.0 on.

## Features

- **Households:** Families, children, jobs, stock compensation, and life events such as marriage and retirement
- **Accounts:** Bank, brokerage, 401(k), IRA, HSA, 529, pensions and trusts
- **Taxes:** Federal, FICA and 19 states, with deductions, credits, AMT and required distributions
- **Insurance and benefits:** Social Security, Medicare, life, long-term care and annuities
- **Debt and housing:** Mortgages, renting, student loans, car loans and credit cards
- **Scenarios:** Recessions, high inflation, alternative tax rules, and random markets for Monte Carlo runs
- **Interfaces:** Web app, command line, Python, and an MCP server for AI agents

[What life-model covers][features] has the full list.

## Installation

To use life-model from the command line or Python, install the package:

```bash
pip install life-model
```

This needs Python 3.12 or newer. [Upgrading][upgrading] lists what each release changed.

## Quick Start

### Command line

Copy a synthetic example household, then check it, run it and ask about it:

```bash
life-model examples --copy married_homeowners my-models/h.yaml   # a synthetic example to edit
life-model validate my-models/h.yaml                             # findings, exit code 2 on errors
life-model run my-models/h.yaml --out my-models/out              # yearly summary + out/result.json
life-model explain my-models/h.yaml --year 2035                  # one year: income, bills, taxes
life-model compare my-models/h.yaml --set 'people[john].retirement_age=58'
life-model montecarlo my-models/h.yaml --scenario stochastic --n 1000
```

Every command takes `--json` for machine-readable output. The household is a YAML or JSON
[household spec][household-spec]. If yours describes real people, keep it out of version control: this repository
git-ignores `my-models/` for that.

### Python

The same operations are one-line functions:

```python
import life_model

result = life_model.run("my-models/h.yaml", seed=1)
print(life_model.explain(result, 2035))
```

A run gives a table with a row per year, such as this one from an example household:

![A table of an example household's income, balances, taxes and spending in each year](https://raw.githubusercontent.com/sw23/life-model/main/img/stats.png)

### Notebook

The [example notebook](https://github.com/sw23/life-model/blob/main/ExampleSimulation.ipynb) builds a household in Python step by step. You can also
[run it in Google Colab](https://colab.research.google.com/github/sw23/life-model/blob/main/ExampleSimulation.ipynb).

### AI agents

`pip install 'life-model[mcp]'` adds an [MCP](https://modelcontextprotocol.io) server, `life-model mcp`, for Claude Code
and other clients. [Command line, Python and MCP][cli] covers the setup.

The web app has tools for agents too. In a browser with [WebMCP](https://developer.chrome.com/docs/ai/webmcp), an AI
agent can read the household and its results, explain a year, and make changes that you can undo. What the agent reads
goes to its provider. [More about the tools](https://github.com/sw23/life-model/blob/main/web/README.md#ai-agents).

## Documentation

The full documentation, with the API reference, is at [life-model.readthedocs.io](https://life-model.readthedocs.io/).

| Guide | What it covers |
|---|---|
| [Using the web app][web-app] | Filling in the form, reading the results and trying a change |
| [Modeling a household][modeling-a-household] | The whole workflow, from statements to results |
| [Command line, Python and MCP][cli] | Every command, function and tool |
| [Household spec][household-spec] | Every field, with units and defaults |
| [Units and conventions][units-and-conventions] | Percentages, monthly and annual amounts, real and nominal money |
| [Configuration][configuration] | Financial constants, scenarios and the economy |
| [Outputs][outputs] | Every output column |

Coding agents: start with [AGENTS.md](https://github.com/sw23/life-model/blob/main/AGENTS.md).

## Contributing

Contributions are welcome. [CONTRIBUTING.md](https://github.com/sw23/life-model/blob/main/CONTRIBUTING.md) covers the development setup, the checks CI runs and the
pre-commit hooks.

## How to Cite

If you use this package in your research, please cite it with the version you ran:

```bibtex
@software{life_model,
  author = {Spencer Williams},
  title = {life-model: Personal Finance Simulation Framework},
  url = {https://github.com/sw23/life-model},
  version = {0.6.0},
  year = 2026
}
```

## License

[MIT](https://github.com/sw23/life-model/blob/main/LICENSE)

<!-- Full addresses: PyPI shows this file too, and relative links break there. -->
[features]: https://github.com/sw23/life-model/blob/main/docs/features.md
[web-app]: https://github.com/sw23/life-model/blob/main/docs/web-app.md
[upgrading]: https://github.com/sw23/life-model/blob/main/docs/upgrading.md
[household-spec]: https://github.com/sw23/life-model/blob/main/docs/household-spec.md
[cli]: https://github.com/sw23/life-model/blob/main/docs/cli.md
[modeling-a-household]: https://github.com/sw23/life-model/blob/main/docs/modeling-a-household.md
[units-and-conventions]: https://github.com/sw23/life-model/blob/main/docs/units-and-conventions.md
[configuration]: https://github.com/sw23/life-model/blob/main/docs/configuration.md
[outputs]: https://github.com/sw23/life-model/blob/main/docs/outputs.md
