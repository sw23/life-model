# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``explain`` and the ledger call a Canadian registered account by its kind and by whose it was at the time, and a RRIF's required
withdrawal by the CRA's words, the minimum amount."""

import unittest

import yaml

from ..api import build
from .test_ca_accounts import account
from .test_ca_death import household
from .test_ca_payroll import employee


def ran(spec: dict):
    return build(yaml.safe_dump(spec), seed=1, checks="strict").run()


class TestNames(unittest.TestCase):
    def test_a_rrif_that_passes_to_the_spouse(self):
        """Pat, 66, dies in June with a RRIF of 120,000: its minimum is 1/(90 - 65) of it, 400 a month. June's was paid before the death."""
        result = ran(household(account("rrif", balance=120000), married=True))
        text = result.explain(2026)
        self.assertIn("- [required withdrawal] Pat took CA$2,400 from Pat's RRIF, the year's minimum amount", text)
        self.assertIn("- [required withdrawal] Robin took CA$2,400 from Robin's RRIF, the year's minimum amount", text)
        self.assertIn("- required withdrawal: 2026 minimum amount → Pat's BankAccount (Community Bank): CA$2,400", text)
        for word in ("RegisteredAccount", "distribution", "rmd"):
            self.assertNotIn(word, text)
        paid = result.ledger[result.ledger["kind"] == "rmd"]
        names = dict(paid.groupby("from_name")["amount"].sum().round(2))
        self.assertEqual(names, {"Pat's RRIF": 2400, "Robin's RRIF": 2400})

    def test_an_rrsp_that_becomes_a_rrif(self):
        """At the end of the year Pat turns 71."""
        spec = employee(birth="1955-01", age=71, jobs=[])
        spec["people"][0]["accounts"] += [account("rrsp", balance=120000)]
        spec["people"][0]["accounts"][0]["balance"] = 1000
        spec["meta"]["end_year"] = 2027
        spec["meta"]["accepted_warnings"] += ["opening_room_not_given", "fixed_growth"]
        result = ran(spec)
        self.assertIn("from Pat's RRSP", result.explain(2026))
        self.assertNotIn("RRIF", result.explain(2026))
        self.assertIn("from Pat's RRIF", result.explain(2027))
        self.assertNotIn("RRSP", result.explain(2027))


if __name__ == "__main__":
    unittest.main()
