# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The model frame's ``Capital Gains`` in the year somebody who realized gains dies: their last return's gains are the
household's, as its income and tax are, whoever is left to settle it."""

import unittest

import yaml

from ..api import build

ACCEPTED = ["zero_growth", "fixed_growth", "unmarried_adults"]


def household(*others: str, married: bool = False) -> dict:
    """Pat, who sells from a fund worth 400,000 that cost 40,000 to live on, dies in October 2026."""

    def person(key: str, spending: float, balance: float) -> dict:
        bank = {"kind": "bank", "id": f"{key}_bank", "company": "Community Bank", "balance": balance, "interest_pct": 0}
        return {
            "id": key,
            "name": key.capitalize(),
            "birth": "1960-03",
            "age": 65,
            "retirement_age": 60,
            "residency": [{"country": "US", "state": "TX"}],
            "spending": {"amount_annual": spending, "growth_pct": 0},
            "accounts": [bank],
        }

    pat = person("pat", 120000, 0)
    fund = {"kind": "brokerage", "id": "fund", "company": "Example Brokerage", "growth_pct": 0, "dividend_yield_pct": 0}
    pat["accounts"].append({**fund, "lots": [{"value": 400000, "cost_basis": 40000, "acquired_year": 2015}]})
    spec = {
        "spec_version": 2,
        "meta": {"name": "x", "as_of": "2026-01", "start_year": 2026, "end_year": 2027, "accepted_warnings": ACCEPTED},
        "people": [pat, *(person(key, 10000, 0 if married else 100000) for key in others)],
        "events": [{"action": "die", "person": "pat", "at": {"year": 2026, "month": 10}}],
        "economy": {"inflation_pct": 0},
    }
    if married:
        spec["relationships"] = {"marriages": [{"spouses": ["pat", *others]}]}
    return spec


def ran(spec: dict):
    result = build(yaml.safe_dump(spec), seed=1, checks="strict").run()
    frame = result.model_frame
    return result, dict(zip(frame["Year"], frame["Capital Gains"], strict=True))


class TestCapitalGainsAtADeath(unittest.TestCase):
    def test_whoever_is_left(self):
        """Pat pays the bills of nine months, 10,000 each, from a fund that is nine tenths gain: 81,000. A spouse shares
        them, and pays their own."""
        _, gains = ran(household())
        self.assertAlmostEqual(gains[2026], 81000, places=2)
        _, gains = ran(household("robin"))
        self.assertAlmostEqual(gains[2026], 81000, places=2)
        result, gains = ran(household("robin", married=True))
        realized = [one.long_term_gains for one in result.tax_returns.values() if one.year == 2026]
        self.assertGreater(sum(realized), 81000)
        self.assertAlmostEqual(gains[2026], sum(realized), places=2)

    def test_the_heirs_own_gains_stay(self):
        spec = household("robin")
        fund = spec["people"][0]["accounts"][1]
        spec["people"][1]["accounts"].append({**fund, "id": "own"})
        spec["people"][1]["accounts"][0]["balance"] = 0
        result, gains = ran(spec)
        realized = [one.long_term_gains for one in result.tax_returns.values() if one.year == 2026]
        self.assertEqual(len(realized), 2)
        self.assertGreater(min(realized), 5000)
        self.assertAlmostEqual(gains[2026], sum(realized), places=2)


if __name__ == "__main__":
    unittest.main()
