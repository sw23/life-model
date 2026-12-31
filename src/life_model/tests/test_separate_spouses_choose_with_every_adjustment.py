# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Spouses who file separately take the same kind of deduction: neither has a standard one when the other itemizes (IRC
§63(c)(6)(A), (e)). They choose the kind with the lower tax on the two returns together as they are filed: with half the
self-employment tax (§164(f)) and the IRA deduction (§219) of both, whichever return is figured first."""

import unittest
from unittest import mock

from ..countries.us.filing_unit import USFilingUnit
from ..spec import HouseholdSpec, build_household

#: Kim's work (a business's profit or a salary) and whether Kim has an IRA, the property tax and the mortgage on Kim's home,
#: and Lee's gifts. Lee has a business with a profit of 90,000 and puts the most into an IRA.
COUPLES = {
    "two businesses": ("profit", 40_000, False, 12_367, 420_529, 7_252),
    "two businesses, two IRAs": ("profit", 90_000, True, 5_345, 352_146, 11_589),
    "a large business": ("profit", 180_000, True, 9_837, 404_066, 0),
    "a salary": ("salary", 50_000, True, 12_571, 367_972, 5_683),
    "a large salary": ("salary", 300_000, False, 7_731, 255_203, 6_813),
    "a salary without gifts": ("salary", 120_000, False, 13_758, 289_315, 0),
}


def _spec(first, work, pay, ira, property_tax, mortgage, gifts) -> HouseholdSpec:
    def person(name, job, has_ira, **more):
        accounts = [{"kind": "bank", "balance": 600_000, "interest_pct": 0}]
        if has_ira:
            accounts.append({"kind": "traditional_ira", "id": f"{name}_ira", "balance": 0, "growth_pct": 0})
            more["contribution_plans"] = [{"account": f"{name}_ira", "max_out": True}]
        return {
            "id": name,
            "name": name.title(),
            "age": 45,
            "birth": "1981-01",
            "retirement_age": 70,
            "residency": [{"state": "TX"}],
            "spending": {"amount_annual": 0},
            "accounts": accounts,
            "jobs": [job],
            **more,
        }

    def business(profit):
        return {"kind": "self_employed", "business": "Example Consulting LLC", "net_profit_annual": profit}

    job = business(pay) if work == "profit" else {"company": "Co", "salary_annual": pay, "raise_pct": 0}
    loan = {"original_amount": mortgage, "rate_pct": 6, "term_years": 30, "origination": "2018-05"}
    home = {
        "kind": "home",
        "name": "House",
        "purchase_price": 400_000,
        "current_value": 400_000,
        "purchase_year": 2018,
        "expenses": {"property_tax_annual": property_tax},
        "mortgage": loan,
    }
    giving = [{"kind": "donation", "charity": "Food Bank", "amount_annual": gifts}] if gifts else []
    data = {
        "spec_version": 2,
        "meta": {"name": "separate", "start_year": 2026, "end_year": 2026},
        "people": [person("kim", job, ira, housing=[home]), person("lee", business(90_000), True, giving=giving)],
        "relationships": {"marriages": [{"spouses": ["kim", "lee"] if first == "kim" else ["lee", "kim"]}]},
        "tax_elections": [{"election": "married_filing_separately", "person": "kim"}],
    }
    return HouseholdSpec.model_validate(data)


def _filed(spec: HouseholdSpec) -> "tuple[set[bool], float]":
    """The kinds of deduction on the couple's two returns (whether itemized), and their tax together."""
    model = build_household(spec).model
    model.checks = "strict"
    model.run()
    returns = list(model.tax_returns.values())
    assert len(returns) == 2
    return {filed.deduction_taken == "itemized" for filed in returns}, sum(filed.total_tax for filed in returns)


class TestTheKindOfDeduction(unittest.TestCase):
    def test_is_the_one_with_the_lower_tax_on_both_returns(self):
        for (name, terms), first in ((couple, first) for couple in COUPLES.items() for first in ("kim", "lee")):
            with self.subTest(couple=name, first=first):
                spec = _spec(first, *terms)
                tax = {}
                for itemize in (True, False):
                    with mock.patch.object(USFilingUnit, "_couple_choice", return_value=(itemize, 0.0)):
                        kinds, tax[itemize] = _filed(spec)
                    self.assertEqual(kinds, {itemize})
                kinds, total = _filed(spec)
                self.assertEqual(kinds, {tax[True] < tax[False]})
                self.assertAlmostEqual(total, min(tax.values()), places=2)


if __name__ == "__main__":
    unittest.main()
