# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrating keeps the comments of a block or a list that is gone, and says so when a business's ``sep_account`` is not where
its contributions went."""

import re
import unittest

from ..spec.migrate import migrate_text

HEAD = """spec_version: 1
meta: {name: t, start_year: 2026}
people:
  - id: alex
    name: Alex
    age: 40
    retirement_age: 65
    spending: {amount_annual: 1}
"""

#: By what goes: the fields of the person, with a comment at each place.
BLOCKS = {
    "a block": """    # above
    us:  # beside it
      # above its field
      healthcare: {medicare: true}  # beside its field
      feie: true  # of an election
      # last in it
""",
    "a block that sets nothing": """    us:  # beside it
      feie: false  # of an election that is not made
      healthcare: null  # of nothing
""",
    "a block in a block": """    canada:  # beside it
      # above the inner one
      oas:  # beside the inner one
        residence_years_before_run: 5  # its field
""",
    "an empty list": """    # above
    jobs: []  # beside it
    self_employment:  # the business
      business: Shop
      net_profit_annual: 5000  # its field
""",
    "a list whose only item moved": """    # above
    housing:  # beside it
      # above the item
      - kind: home  # its first field
        id: home
        purchase: true  # what makes it move
        down_payment: 5000
        purchase_price: 400000  # its price
        expenses: {}
""",
}


class TestTheCommentsOfWhatGoes(unittest.TestCase):
    def test_each_is_kept_once(self):
        for name, block in BLOCKS.items():
            with self.subTest(name):
                result = migrate_text(HEAD + block)
                self.assertTrue(result.comments_kept)
                comments = [comment.strip() for comment in re.findall("#.*", block)]
                self.assertEqual(sorted(re.findall("#.*", result.text)), sorted(comments))

    def test_a_hash_in_a_value_is_no_comment(self):
        result = migrate_text(HEAD.replace("name: Alex", 'name: "Alex # 1"') + BLOCKS["a block"])
        self.assertEqual(result.text.count("#"), 1 + BLOCKS["a block"].count("#"))


class TestTheSepOfABusinessWithASolo401k(unittest.TestCase):
    """Its contributions went into the solo 401(k), whatever ``sep_account`` named."""

    TEXT = (
        HEAD
        + """    jobs: []
    accounts:
      - {kind: 401k, id: solo, job: shop, pretax_balance: 5}
      - {kind: traditional_ira, id: sep, balance: 5}
    self_employment:
      id: shop
      business: Shop
      net_profit_annual: 50000
      sep_ira_contrib_pct: 10
      sep_account: %s  # the plan
"""
    )

    def _changes(self, account: str) -> list[str]:
        result = migrate_text(self.TEXT % account)
        self.assertIn("{account: solo, profit_pct: 10}", result.text)
        self.assertIn("# the plan", result.text)
        self.assertNotIn("sep_account", result.text)
        return [str(change) for change in result.changes if "sep_account" in change.old]

    def test_the_change_is_listed(self):
        (line,) = self._changes("sep")
        self.assertIn("sep_account -> dropped: the business contributes to its solo 401(k), solo, not to sep", line)

    def test_the_same_account_is_no_change(self):
        self.assertEqual(self._changes("solo"), [])


if __name__ == "__main__":
    unittest.main()
