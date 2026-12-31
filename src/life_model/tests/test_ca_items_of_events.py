# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What an event opens, buys or starts in another country than its person's residence needs the ``cross_border`` feature, like an
item of the start: the validator says so before the run would stop at the missing rule."""

import unittest

from ..spec.validate import validate_spec
from .test_ca_accounts import BANK, account
from .test_ca_first_home import saver
from .test_ca_pack import incomplete

AT = {"year": 2027, "month": 3}
FX = {"fx": {"pairs": {"USD/CAD": {"rate": 1.4}}}}


def home(country: str | None) -> dict:
    expenses = {"property_tax_pct": 1, "insurance_pct": 1}
    where = {} if country is None else {"country": country}
    return {
        "kind": "home",
        "id": "home",
        "purchase_price": 200000,
        "expenses": expenses,
        **where,
    }


def opened(country: str) -> dict:
    """An event for each kind of item that can be had in ``country``."""
    event = {"person": "pat", "at": AT}
    job = {"id": "job", "company": "Example North", "salary_annual": 60000, "country": country}
    rental = {"kind": "rental", "id": "flat", "rent_monthly": 1000, "country": country}
    return {
        "a bank account": event | {"action": "add_account", "account": BANK | {"id": "other", "country": country}},
        "a home": event | {"action": "buy_home", "home": home(country), "down_payment": 200000},
        "a job": event | {"action": "change_job", "new_job": job},
        "a rental": event | {"action": "start_rental", "rental": rental},
    }


class TestAcrossTheBorder(unittest.TestCase):
    def findings(self, lives_in: str, event: dict) -> list:
        spec = saver(end=2028, events=[event])
        place = {"country": "CA", "province": "ON"} if lives_in == "CA" else {"country": "US", "state": "NY"}
        spec["people"][0]["residency"] = [place]
        spec["meta"]["default_country"] = lives_in
        spec["economy"] = FX | {"currencies": {"CAD" if lives_in == "US" else "USD": {}}}
        return validate_spec(spec)

    def check(self, lives_in: str, event: dict, needed: bool, path: str = "events[0]") -> None:
        found = self.findings(lives_in, event)
        self.assertEqual("cross_border" in incomplete(found), needed, found)
        if needed:
            (finding,) = [
                one for one in found if one.code == "country_data_incomplete" and "cross_border" in one.message
            ]
            self.assertTrue(finding.path.startswith(path), finding.path)

    def test_a_canadian_item_of_a_us_resident(self):
        for kind in ("rrsp", "spousal_rrsp", "rrif", "tfsa", "fhsa", "lira"):
            with self.subTest(kind=kind):
                event = {"action": "add_account", "person": "pat", "at": AT, "account": account(kind)}
                self.check("US", event, True, "events[0].account")
        for what, event in opened("CA").items():
            with self.subTest(what=what):
                self.check("US", event, True)

    def test_a_us_item_of_a_canadian_resident(self):
        for what, event in opened("US").items():
            with self.subTest(what=what):
                self.check("CA", event, True)

    def test_an_item_where_the_person_lives(self):
        for country in ("CA", "US"):
            for what, event in opened(country).items():
                with self.subTest(country=country, what=what):
                    self.check(country, event, False)
            with self.subTest(country=country, what="a home without a country"):
                self.check(country, opened(country)["a home"] | {"home": home(None)}, False)


if __name__ == "__main__":
    unittest.main()
