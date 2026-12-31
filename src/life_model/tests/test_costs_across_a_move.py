# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``Dependent Costs`` and ``Medical Costs`` when the currency they are charged in changes with a move, and what the
U.S. return deducts of them.

**The household.** Alex, 68, supports a child (12,000 a year) and a parent (6,000), and has a medical cost of 24,000 a
year, on Medicare. Alex lives in Texas and moves to ZZ in July 2027. An entered cost is in the currency of the spending
(docs/countries.md), so from August it is that many ZZD: July's is charged before the move, which is in the month's
events. ZZD converts at 4 a dollar until the end of 2027 and at 5 in 2028, and prices do not rise. In dollars, the child
and the parent cost 18,000 in 2026, 7 x 1,500 + 5 x 1,500/4 = 12,375 in 2027 and 18,000/5 = 3,600 in 2028.
"""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.person_rules import unreimbursed_medical_expenses
from ..healthcare.long_term_care import LongTermCare
from ..insurance.coverage import LongTermCareCoverage
from ..insurance.general_insurance import Insurance
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .ontario_households import quiet_run
from .stub_countries import register_stub_countries, stub_fx_config

DEPENDENTS = {2026: 18_000.0, 2027: 12_375.0, 2028: 3_600.0}
#: The categories of spending that are medical costs.
MEDICAL = ("medical", "medicare", "health premium")


def _household(reporting: str) -> dict:
    other = "USD" if reporting == "ZZD" else "ZZD"
    rates = {f"{year}-{month:02d}": 5.0 for year in (2028,) for month in range(1, 13)}
    alex = {
        "id": "alex",
        "name": "Alex",
        "age": 68,
        "birth": "1958-01",
        "retirement_age": 65,
        "residency": [{"country": "US", "state": "TX"}],
        "citizenship": ["US"],
        "spending": {"amount_annual": 30000, "growth_pct": 0},
        "healthcare": {"medical_costs": True, "medical_costs_annual": 24000, "medicare": True},
        "children": [{"name": "Robin", "birth_year": 2016, "cost_override_annual": 12000}],
        "dependents": [{"name": "Pat", "relationship": "parent", "support_annual": 6000}],
        "accounts": [{"kind": "bank", "id": "bank", "company": "Example Bank", "balance": 900000, "interest_pct": 0}],
    }
    return {
        "meta": {"name": "A move", "start_year": 2026, "end_year": 2028, "reporting_currency": reporting},
        "people": [alex],
        "events": [{"action": "move", "person": "alex", "at": {"year": 2027, "month": 7}, "country": "ZZ"}],
        "economy": {
            "inflation_pct": 0,
            "currencies": {other: {"inflation_pct": 0}},
            "fx": {"pairs": {"USD/ZZD": {"mode": "path", "rate": 4, "paths": rates}}},
        },
    }


class TestCostsAcrossAMove(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _run(self, reporting: str):
        result = quiet_run(_household(reporting), seed=1)
        bills, _ = result._in_reporting(result.ledger[result.ledger["to_account"].isna()])
        return result, result.model_frame.set_index("Year"), bills

    def _billed(self, bills, year: int, names: tuple[str, ...]) -> float:
        named = bills["sink"].fillna("").str.contains("|".join(names))
        return bills[named & (bills["year"] == year)]["amount"].sum()

    def test_the_columns_are_what_the_ledger_paid(self):
        for reporting, per_dollar in (("USD", {}), ("ZZD", {2026: 4, 2027: 4, 2028: 5})):
            _, frame, bills = self._run(reporting)
            for year, dollars in DEPENDENTS.items():
                with self.subTest(reporting=reporting, year=year):
                    cost = frame.loc[year, "Dependent Costs"]
                    self.assertAlmostEqual(cost, dollars * per_dollar.get(year, 1), delta=0.02)
                    self.assertAlmostEqual(cost, self._billed(bills, year, ("dependents",)), delta=0.02)
                    medical = frame.loc[year, "Medical Costs"]
                    self.assertGreater(medical, 0)
                    self.assertAlmostEqual(medical, self._billed(bills, year, MEDICAL), delta=0.02)

    def test_the_us_return_deducts_the_same_dollars_whatever_the_report_is_in(self):
        in_dollars, in_zzd = (self._run(reporting)[0] for reporting in ("USD", "ZZD"))
        for year in DEPENDENTS:
            with self.subTest(year=year):
                (one,), (other,) = (
                    [r for (code, y, _), r in ((k, v) for k, v in _us_returns(result)) if y == year]
                    for result in (in_dollars, in_zzd)
                )
                medical = one.itemized_components["medical"]
                self.assertAlmostEqual(other.itemized_components["medical"], medical, places=4)
        self.assertGreater(medical, 0)

    def test_the_monthly_rows_add_up_to_the_year(self):
        household = _household("ZZD")
        result = quiet_run(household, seed=1, collect="month")
        monthly = result.monthly_frame
        december = monthly[monthly["Month"] == 12].set_index("Year")
        for column in ("Dependent Costs", "Medical Costs"):
            for year, value in result.model_frame.set_index("Year")[column].items():
                self.assertAlmostEqual(december.loc[year, column], value, places=6)


def _us_returns(result):
    return [(("US", *key), record) for key, record in result.tax_returns.items()]


class TestLongTermCareInAnotherCurrency(unittest.TestCase):
    """A dollar policy pays for care in ZZ: 30,000 ZZD of care, of which it covers $5,000 (20,000 ZZD)."""

    def setUp(self):
        register_stub_countries(self)
        self.model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())
        spending = Spending(self.model, base_annual=0)
        self.abe = Person(Family(self.model), "Abe", 50, 100, spending, country="ZZ", citizenships=["US", "ZZ"])
        self.bank = BankAccount(self.abe, company="Bank", balance=100_000, interest_pct=0, currency="ZZD")
        coverage = LongTermCareCoverage(elimination_months=0)
        Insurance(self.abe, coverage, "Co", 0, 5_000, currency="USD")
        self.care = LongTermCare(self.abe)
        self.care.in_care, self.care.care_months_remaining = True, 24

    def test_the_payout_comes_off_the_costs_in_each_currency(self):
        care = self.care
        self.abe.spending.currency = "USD"  # (the first month's care is billed in dollars, as before a move)
        care._charge_care_month()
        self.abe.spending.currency = "ZZD"
        care._charge_care_month()
        first = care.costs_by_currency["USD"]
        second = care.costs_by_currency["ZZD"]
        gross = first + second / 4
        self.assertAlmostEqual(care.stat_medical_costs, gross, places=4)
        self.assertGreater(gross, 0)
        limit = min(gross, 5_000)
        care._claim_care_year()
        self.assertAlmostEqual(self.bank.balance, 100_000 + 4 * limit, places=4)
        self.assertAlmostEqual(care.stat_medical_costs, gross - limit, places=4)
        self.assertAlmostEqual(unreimbursed_medical_expenses(self.abe), gross - limit, places=4)

    def test_a_rate_that_moves_before_the_claim(self):
        """A year of care at 9,581.25 ZZD a month and a policy that pays 100,000 ZZD of it in December: 14,975 ZZD are
        left. ZZD converts at 4 a dollar, and at 3 in December, so the payout is worth more dollars (33,333) than the
        months of care were when they were charged (29,542): the column has no cost left. The U.S. return deducts the
        14,975 ZZD at the year's average, (11/4 + 1/3)/12, whatever the report is in."""
        rates = {"mode": "path", "rate": 4, "paths": {"2026-12": 3}}
        expected = 14_975 * (11 / 4 + 1 / 3) / 12
        for reporting, column in (("USD", 0.0), ("ZZD", 14_975.0)):
            with self.subTest(reporting=reporting):
                config = FinancialConfig()
                config.apply_scenario("rates", {"economy": {"fx": {"pairs": {"USD/ZZD": rates}}}})
                model = LifeModel(start_year=2026, end_year=2026, seed=1, config=config, reporting_currency=reporting)
                spending = Spending(model, base_annual=0)
                abe = Person(Family(model), "Abe", 72, 100, spending, country="ZZ", citizenships=["US", "ZZ"])
                BankAccount(abe, company="Bank", balance=900_000, interest_pct=0, currency="ZZD")
                Insurance(abe, LongTermCareCoverage(elimination_months=0), "Co", 0, 100_000, currency="ZZD")
                care = LongTermCare(abe)
                care.in_care, care.care_months_remaining = True, 24
                result = model.run()
                self.assertAlmostEqual(result.model_frame["Medical Costs"].iloc[0], column, places=2)
                self.assertAlmostEqual(care.costs_by_currency["ZZD"], 14_975, places=2)
                (filed,) = result.tax_returns.values()
                self.assertAlmostEqual(filed.itemized_components["medical"], expected, places=2)


if __name__ == "__main__":
    unittest.main()
