# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. return of a U.S. citizen in Canada whose registered accounts are paid at a death.

No treaty in the model recognizes the accounts, so the U.S. taxes their growth each year and leaves what is withdrawn free
(``countries/us/cross_border.US_FOREIGN_ACCOUNT_DEFAULT``). What the owner withdrew in the year, what is paid at their death and what an
heir receives of a First Home Savings Account are all withdrawals.
"""

import unittest

import yaml

from ..api import build
from .test_ca_death import household


def account(kind: str, balance: float, growth_pct: float = 0, **more) -> dict:
    return {"kind": kind, "country": "CA", "id": kind, "balance": balance, "growth_pct": growth_pct, **more}


def citizens(*accounts: dict, heir: bool = True, married: bool = False, month: int = 6, **pat) -> dict:
    """Pat, 60, who dies in ``month``, and Robin, the heir or the spouse: citizens of both countries with no income but the
    accounts'."""
    spec = household(*accounts, married=married, birth="1966-02", end=2026)
    spec["economy"] = {
        "currencies": {"USD": {"inflation_pct": 0}},
        "fx": {"pairs": {"USD/CAD": {"mode": "fixed", "rate": 1.4}}},
        "inflation_pct": 0,
    }
    spec["meta"]["accepted_warnings"] += [
        "foreign_account_default_treatment",
        "fbar_fatca_reporting",
        "us_tax_without_credit",
    ]
    for person in spec["people"]:
        person["citizenship"] = ["CA", "US"]
    spec["people"][0] |= pat
    if not heir:
        spec["people"].pop()
    spec["events"][0]["at"]["month"] = month
    return spec


def returns(spec: dict, who: str = "pat") -> tuple:
    """The year's U.S. return of ``who`` (a couple's joint one is Robin's), and the lines of their Canadian one."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    key = model.household.people[who].unique_id
    files = model.household.people["robin"].unique_id if model.household.people[who].spouse is not None else key
    found = model.run().tax_returns
    return found.result(("US", 2026, files)).detail, found.result(("CA", 2026, key)).detail.lines


class TestWhatIsPaidAtADeath(unittest.TestCase):
    def test_an_rrsp_or_a_rrif(self):
        """140,000 is income of the last Canadian return, and no pension of the U.S. one, with or without an heir."""
        for kind in ("rrsp", "rrif"):
            for heir in (True, False):
                with self.subTest(kind=kind, heir=heir):
                    ours, theirs = returns(citizens(account(kind, 140000), heir=heir))
                    self.assertAlmostEqual(theirs["T1:15000"], 140000, places=2)
                    self.assertEqual((ours.pensions_and_annuities, ours.total_tax), (0, 0))
                    self.assertAlmostEqual(ours.agi, 0, places=6)

    def test_what_was_withdrawn_before_the_death(self):
        """Nothing in the bank and 60,000 a year of spending: five months of it come out of the RRSP."""
        bank = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 0, "interest_pct": 0}
        spending = {"amount_annual": 60000, "growth_pct": 0}
        for more in ({}, {"heir": False}, {"married": True}):
            with self.subTest(**more):
                spec = citizens(spending=spending, accounts=[bank, account("rrsp", 140000)], **more)
                for person in spec["people"][1:]:
                    person["accounts"][0]["balance"] = 0
                ours, theirs = returns(spec)
                self.assertGreater(theirs["T1:15000"], 25000)
                self.assertEqual(ours.pensions_and_annuities, 0)

    def test_a_rrif_that_the_spouse_goes_on_with(self):
        """Its minimum, 4%, was paid to Pat for five months and to Robin after them."""
        ours, theirs = returns(citizens(account("rrif", 120000), married=True))
        self.assertGreater(theirs["T1:15000"], 0)
        self.assertEqual(ours.pensions_and_annuities, 0)

    def test_a_first_home_savings_account_paid_to_an_heir(self):
        spec = citizens(account("fhsa", 14000, canada={"opened": 2024, "contributed": 14000}))
        ours, theirs = returns(spec, "robin")
        self.assertAlmostEqual(theirs["T1:12906"], 14000, places=2)
        self.assertEqual((ours.pensions_and_annuities, ours.agi), (0, 0))

    def test_the_growth_to_the_death_is_income(self):
        """12% a year on 140,000 for the months to the death, in dollars, whoever the account goes to."""
        for kind in ("rrsp", "tfsa"):
            found = {
                heir: returns(citizens(account(kind, 140000, growth_pct=12), heir=heir))[0].agi
                for heir in (True, False)
            }
            with self.subTest(kind=kind):
                self.assertGreater(found[True], 4000)
                self.assertAlmostEqual(found[True], found[False], places=2)


if __name__ == "__main__":
    unittest.main()
