# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The ages of the Ontario Trillium Benefit's credits.

The CRA's "Ontario tax information for 2025" (5006-PC): the sales tax credit is for a month at whose beginning the person is "19
years of age or older", or who had a spouse or is a parent; the energy and property tax credit, the same at "18 years of age or
older".
"""

import unittest

import yaml

from ..api import build
from .test_ca_payroll import employee

FREE = {"cost_override_annual": 0, "college_cost_annual": 0}
FLAT = {"kind": "rental", "name": "Flat", "rent_monthly": 1000, "rent_growth_pct": 0}


def young(birth: str, end: int, **person) -> dict:
    spec = employee(jobs=[], birth=birth, age=2025 - int(birth[:4]) + (birth[5:] == "01"), retirement_age=70, **person)
    (pat,) = spec["people"]
    pat["accounts"][0]["balance"] = 200000
    spec["meta"]["end_year"] = end
    spec["economy"] = {"inflation_pct": 0}
    spec["meta"]["accepted_warnings"] += ["fixed_growth", "earlier_returns_not_given", "unmarried_adults"]
    return spec


def paid(spec: dict) -> dict:
    """What was paid of the Trillium Benefit, by month."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    model.run()
    entries = [e for e in model.ledger.entries if (e.source or "").endswith("trillium")]
    return {(e.year, e.month): round(e.amount, 2) for e in entries}


class TestTheAges(unittest.TestCase):
    def test_the_sales_tax_credit_starts_the_month_after_19(self):
        # Born in January 2009: 19 when February 2028 begins. The 2026 return's benefit year has five months left, 378 x 5/12 =
        # 157.50, which is small and paid at once; the 2027 return's 378 is paid in July.
        self.assertEqual(paid(young("2009-01", 2028)), {(2028, 2): 157.50, (2028, 7): 378.00})

    def test_the_property_tax_credit_starts_the_month_after_18(self):
        # Born in September 2009: 18 when October 2027 begins, and 19 when October 2028 does. Rent of 12,000 is 2,400 of
        # occupancy cost: 290 of energy and 240 + 73 of property tax, 603 a year. The nine months to June 2028 are 452.25, paid
        # at once. The next year's 603 and nine months of 378 are more than 500, paid by the month.
        found = paid(young("2009-09", 2028, housing=[FLAT]))
        self.assertEqual(min(found), (2027, 10))
        self.assertAlmostEqual(found[2027, 10], 452.25, places=2)
        self.assertAlmostEqual(found[2028, 9], 603 / 12, places=2)
        self.assertAlmostEqual(found[2028, 10], (603 + 378) / 12, places=2)

    def test_a_young_parent_has_both(self):
        child = {"id": "kit", "name": "Kit", "birth_year": 2025, "birth_month": 5, **FREE}
        # Two people's 378 a year.
        found = paid(young("2009-01", 2027, children=[child]))
        self.assertAlmostEqual(sum(found.values()), 378 * 2 * (1 if len(found) == 1 else len(found) / 12), places=1)

    def test_an_adult(self):
        self.assertEqual(paid(young("1990-01", 2027)), {(2027, 7): 378.00})


if __name__ == "__main__":
    unittest.main()
