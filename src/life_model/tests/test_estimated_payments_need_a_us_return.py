# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``estimated_payments`` are installments of the U.S. income tax, so somebody without a U.S. tie cannot pay them."""

import unittest
import warnings

from .. import api

FX = {"fx": {"pairs": {"USD/CAD": {"rate": 1.4}}}, "currencies": {"USD": {}}}


def _household(country: str = "CA", **person) -> dict:
    region = {"province": "ON"} if country == "CA" else {"state": "TX"}
    alex = {
        "id": "alex",
        "name": "Alex",
        "age": 40,
        "birth": "1985-12",
        "retirement_age": 65,
        "residency": [{"country": country, **region}],
        "spending": {"amount_annual": 30000, "growth_pct": 2},
        "jobs": [{"id": "job", "company": "Co", "salary_annual": 60000, "raise_pct": 2}],
        "accounts": [{"kind": "bank", "id": "bank", "balance": 60000, "interest_pct": 0}],
    }
    return {
        "spec_version": 2,
        "meta": {"name": "t", "start_year": 2026, "end_year": 2027, "default_country": country},
        "people": [{**alex, **person}],
        "estimated_payments": [{"person": "alex", "quarterly": 500}],
        **({} if country == "US" else {"economy": FX}),
    }


def _errors(data: dict) -> list[tuple[str, str]]:
    return [(f.code, f.path) for f in api.validate(data) if f.level == "error"]


REFUSED = [("no_us_return", "estimated_payments[0]")]


class TestWhoPaysEstimatedTax(unittest.TestCase):
    def test_a_canadian_without_a_us_tie(self):
        """With an exchange rate the payments would go to a system that never settles them; without one the run stopped."""
        data = _household()
        self.assertEqual(_errors(data), REFUSED)
        del data["economy"]
        self.assertEqual(_errors(data), REFUSED)
        (finding,) = [f for f in api.validate(data) if f.level == "error"]
        self.assertIn("Form 1040-ES", finding.message)

    def test_a_tie_of_their_own_or_a_spouses(self):
        us_account = {"kind": "brokerage", "balance": 0, "country": "US", "currency": "USD"}
        bank = _household()["people"][0]["accounts"]
        for name, data in (
            ("a U.S. resident", _household("US")),
            ("a citizen", _household(citizenship=["CA", "US"])),
            ("an account", _household(accounts=[*bank, us_account])),
        ):
            with self.subTest(name):
                self.assertNotIn(REFUSED[0], _errors(data))
        couple = _household()
        sam = {**couple["people"][0], "id": "sam", "name": "Sam", "jobs": [], "citizenship": ["US"]}
        sam["accounts"] = [{**bank[0], "id": "sams"}]
        couple["people"].append(sam)
        self.assertEqual(_errors(couple)[:1], REFUSED)
        couple["relationships"] = {"marriages": [{"spouses": ["alex", "sam"]}]}
        self.assertNotIn(REFUSED[0], _errors(couple))

    def test_an_account_of_a_us_kind(self):
        """It is a U.S. account without ``country: US`` too, one that an event opens as well; a Canadian kind is not."""
        bank = _household()["people"][0]["accounts"]
        for kind, refused in (
            ({"kind": "traditional_ira", "balance": 0}, False),
            ({"kind": "roth_ira", "balance": 0}, False),
            ({"kind": "401k", "job": "job", "pretax_balance": 0}, False),
            ({"kind": "rrsp", "country": "CA", "balance": 0}, True),
            ({"kind": "brokerage", "balance": 0}, True),
        ):
            account = {"id": "plan", **kind}
            opened = _household()
            opened["events"] = [{"action": "add_account", "person": "alex", "at": "2026-06", "account": account}]
            for name, data in (("held", _household(accounts=[*bank, account])), ("opened", opened)):
                with self.subTest(kind=kind["kind"], account=name):
                    codes = [code for code, _ in _errors(data)]
                    self.assertEqual("no_us_return" in codes, refused)
                    self.assertFalse([code for code in codes if code.startswith("schema.")])

    def test_a_move_to_the_us(self):
        data = _household()
        move = {"action": "move", "person": "alex", "at": "2027-03", "country": "US", "state": "TX"}
        data["events"] = [move]
        self.assertNotIn(REFUSED[0], _errors(data))

    def test_a_us_household_runs(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            api.run(_household("US"), seed=1)


if __name__ == "__main__":
    unittest.main()
