# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whether a second Canadian payer withholds goes by all of a person's income (``countries/ca/td1.py``).

Form TD1 (2026), page 2: "If your total income from all sources will be more than the personal tax credits you claimed on another
Form TD1, check this box, enter "0" on Line 13". Guide T4001, chapter 5: "If an employee states that their total expected income
from all sources will be less than the total amount claimed, do not deduct any federal, provincial or territorial tax."

The retiree is 71 and has two pensions, 14,000 and 10,000, and the claim is 16,452 + 9,208 + 2,000 = 27,660.
"""

import unittest

from .test_ca_more_than_one_payer import after, jobs, withheld
from .test_ca_payroll import employee

#: A year of 10,000 of pension without a claim: 14% federal, and Ontario's 5.05% = 505 less its reduction, 2 x 300 - 505 = 95.
NO_CLAIM_ON_10000 = 1400 + 505 - 95


def retiree(*accounts: dict) -> dict:
    spec = employee(birth="1955-01", age=71, retirement_age=75, jobs=[], public_pensions=[])
    spec["meta"]["accepted_warnings"] += ["fixed_growth"]
    spec["economy"] = {"inflation_pct": 0}
    spec["people"][0]["accounts"] += [
        {
            "kind": "pension",
            "id": f"pension{i}",
            "company": f"Example {i}",
            "benefit_annual": amount,
            "start_age": 60,
            "vesting_years": 0,
        }
        for i, amount in enumerate((14000, 10000))
    ]
    spec["people"][0]["accounts"] += accounts
    return spec


def rrif(balance: float) -> dict:
    return {"kind": "rrif", "country": "CA", "id": "fund", "balance": balance, "growth_pct": 0}


def shares(balance: float, **more) -> dict:
    account = {"kind": "brokerage", "id": "shares", "company": "Example Brokerage", "growth_pct": 0}
    return {
        **account,
        "dividend_yield_pct": 3,
        "lots": [{"value": balance, "cost_basis": balance, "acquired_year": 2020}],
        **more,
    }


class TestTotalIncome(unittest.TestCase):
    def test_a_rrif(self):
        """At 70 on January 1 the minimum is 5% (a 71-year-old's year): 5,000 makes 29,000, 3,500 makes 27,500. The RRIF withholds
        nothing from its minimum either way."""
        for balance, tax in ((70000, 0), (100000, NO_CLAIM_ON_10000)):
            with self.subTest(balance=balance):
                self.assertAlmostEqual(withheld(retiree(rrif(balance))), tax, places=2)

    def test_interest(self):
        # 2% of 170,000 is 3,400, and of 200,000 is 4,000.
        for balance, tax in ((170000, 0), (200000, NO_CLAIM_ON_10000)):
            with self.subTest(balance=balance):
                spec = retiree()
                spec["people"][0]["accounts"][0] |= {"balance": balance, "interest_pct": 2}
                spec["people"][0]["spending"]["amount_annual"] = 27000
                self.assertAlmostEqual(withheld(spec), tax, places=2)

    def test_dividends(self):
        """Line 12000 has the taxable amount: 3% of 80,000 is 2,400, and 38% more is 3,312; of 95,000, 3,933."""
        for balance, tax in ((80000, 0), (95000, NO_CLAIM_ON_10000)):
            with self.subTest(balance=balance):
                self.assertAlmostEqual(withheld(retiree(shares(balance))), tax, places=2)

    def test_a_gain_from_the_month_after_the_sale(self):
        """Half of a gain of 60,000 in June: the second pension withholds from July."""
        fund = shares(
            100000, dividend_yield_pct=0, lots=[{"value": 100000, "cost_basis": 40000, "acquired_year": 2020}]
        )
        spec = retiree(fund)
        # A purchase of 90,000 by an event sells most of the fund.
        spec["events"] = [
            {"action": "one_time_expense", "person": "pat", "amount": 90000, "at": {"year": 2026, "month": 6}},
        ]
        self.assertAlmostEqual(withheld(spec, 6), 0, places=6)
        self.assertAlmostEqual(withheld(spec), NO_CLAIM_ON_10000 / 2, places=2)

    def test_a_business(self):
        spec = employee(jobs=jobs(7000, 6000))
        self.assertEqual(withheld(spec), 0)
        business = {"kind": "self_employed", "id": "shop", "business": "Example Pat LLC", "net_profit_annual": 20000}
        spec = employee(jobs=[*jobs(7000, 6000), business])
        self.assertGreater(withheld(spec), 0)

    def test_what_the_year_owes_does_not_change(self):
        """Only when the tax is paid does: the return is the same as with one pension of the whole amount."""
        two = after(retiree(rrif(100000))).household.people["pat"].profile("CA").returns[2026]
        one = retiree(rrif(100000))
        one["people"][0]["accounts"] = [
            {**account, "benefit_annual": 24000} if account.get("id") == "pension0" else account
            for account in one["people"][0]["accounts"]
            if account.get("id") != "pension1"
        ]
        self.assertAlmostEqual(
            two.total, after(one).household.people["pat"].profile("CA").returns[2026].total, places=6
        )


if __name__ == "__main__":
    unittest.main()
