# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two spouses' contribution plans that their joint accounts, in two currencies, cannot pay for: they are divided in the payment
currency, whoever is listed first."""

import unittest
import warnings

from ..spec import build_household
from .stub_countries import stub_fx_config
from .test_spec_country_hooks import register_fragments, spec_with


class TestTwoCurrencies(unittest.TestCase):
    """1 USD is 2 ZZD. Rae and Ann, in Zedland, hold 1,000 ZZD and 1,000 USD jointly (3,000 ZZD). Rae wants 2,000 ZZD a month and
    Ann 2,000 USD, twice as much: 1,000 ZZD for Rae, and for Ann 2,000 ZZD, which is 1,000 USD."""

    def setUp(self):
        register_fragments(self)

    def _balances(self, marriage: list[str], owner: str) -> dict:
        def person(name: str, currency: str) -> dict:
            fund = {"kind": "brokerage", "id": f"{name}s", "balance": 0, "growth_pct": 0, "currency": currency}
            joint = [
                {"kind": "bank", "id": f"joint_{code}", "company": code, "balance": 1000, "currency": code}
                | {"interest_pct": 0, "joint": True, "primary": code == "ZZD"}
                for code in ("ZZD", "USD")
            ]
            own = [{"kind": "bank", "id": f"{name}_own", "company": "Own", "balance": 0, "interest_pct": 0}]
            return {
                "accounts": [fund, *(joint if name == owner else own)],
                "jobs": [],
                "spending": {"amount_annual": 0, "growth_pct": 0},
                "contribution_plans": [{"account": f"{name}s", "amount_annual": 24000}],
            }

        spec = spec_with(person("rae", "ZZD"))
        data = spec.model_dump(mode="json", by_alias=True, exclude_none=True)
        data["people"].append({**data["people"][0], "id": "ann", "name": "Ann", **person("ann", "USD")})
        data["relationships"] = {"marriages": [{"spouses": marriage}]}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(
                type(spec).model_validate(data), seed=1, config=stub_fx_config({"USD/ZZD": (2.0, {})})
            )
            built.model.checks = "strict"
            for _ in range(12):
                built.model.step()
        return {name: round(item.balance, 2) for name, item in built.items.items() if getattr(item, "balance", 0)}

    def test_whoever_is_first(self):
        for marriage in (["rae", "ann"], ["ann", "rae"]):
            for owner in ("rae", "ann"):
                with self.subTest(marriage=marriage, owner=owner):
                    self.assertEqual(self._balances(marriage, owner), {"raes": 1000, "anns": 1000})


if __name__ == "__main__":
    unittest.main()
