# Interactive dashboard

A web interface, built with [Solara](https://solara.dev), for running simulations without writing code. It lives beside
the package rather than in it, so it runs from a clone of the repository:

```bash
git clone https://github.com/sw23/life-model
cd life-model
pip install -e . -r dashboard/requirements-dash.txt
solara run dashboard/app.py
```

Then open <http://localhost:8765>.

![The dashboard, with its controls on the left and charts on the right](https://raw.githubusercontent.com/sw23/life-model/main/img/dashboard.png)

The interactive dashboard simulates a two-person household (John and Jane) and charts income, bank
and 401k balances, debt, spending, 401k contributions and match, and income vs. taxes, with a
results table and CSV download. Its controls cover:
- Each person: include/exclude, age, retirement age, salary, bonus, spending, starting bank balance,
  401k (balance, contribution, employer match) and number of children
- Household: start and end year, state of residence, annual salary and spending increase, bank
  interest rate, an optional home (price, mortgage rate and term) and optional healthcare costs
- Economy: a packaged economic scenario (there is no separate inflation control; pick
  `high_inflation`, `deflation`, `stochastic`, ... to change inflation and returns)
