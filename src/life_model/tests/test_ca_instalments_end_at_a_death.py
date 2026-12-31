# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's tax instalments in Canada end at their death.

CRA, "Payment due dates - Required tax instalments for individuals": "If an individual who has to pay tax by instalments dies
during the year, instalment payments due on or after the date of death do not have to be paid."
"""

import unittest

import yaml

from ..api import build
from ..countries.ca.calendar import CA_TAX_CALENDAR
from .test_ca_payroll import employee


def savers(*, others: str | None, death: tuple | None) -> dict:
    """Pat, and Robin unless ``others`` is None, each have 3,000,000 at 3%: about 90,000 a year with no tax withheld."""
    bank = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 3000000, "interest_pct": 3}
    spec = employee(jobs=[], accounts=[bank])
    spec["meta"]["end_year"] = 2028
    spec["meta"]["accepted_warnings"] += ["fixed_growth", "unmarried_adults"]
    spec["economy"] = {"inflation_pct": 0}
    if others is not None:
        own = {**bank, "id": "robin_bank"}
        spec["people"].append({**spec["people"][0], "id": "robin", "name": "Robin", "accounts": [own]})
    if others == "spouse":
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    if death is not None:
        spec["events"] = [{"action": "die", "person": "pat", "at": {"year": death[0], "month": death[1]}}]
    return spec


class TestInstalmentsEndAtADeath(unittest.TestCase):
    def check(self, others: str | None, death: tuple | None, months: list[int]) -> None:
        """Pat pays a quarter of 2026's tax in each of ``months`` of 2027, and nothing else toward 2027 or 2028."""
        model = build(yaml.safe_dump(savers(others=others, death=death)), seed=1, checks="strict")
        model.run()
        pat = model.household.people["pat"]
        returns = pat.profile("CA").returns
        quarter = returns[2026].total / 4
        self.assertGreater(quarter, 3000 / 4)  # above the threshold for instalments

        paid = self.instalments(model, pat, 2027)
        self.assertEqual([month for month, _ in paid], months)
        for _, amount in paid:
            self.assertAlmostEqual(amount, quarter, places=6)
        self.assertAlmostEqual(returns[2027].instalments_paid, len(months) * quarter, places=6)
        self.assertAlmostEqual(returns[2027].balance_due, returns[2027].total - len(months) * quarter, places=6)
        if death is not None:
            self.assertEqual(self.instalments(model, pat, 2028), [])
        if others is not None:  # the survivor's own go on
            robin = model.household.people["robin"]
            for year in (2027, 2028):
                self.assertEqual([month for month, _ in self.instalments(model, robin, year)], [3, 6, 9, 12])

    @staticmethod
    def instalments(model, person, year: int) -> list[tuple[int, float]]:
        return [
            (entry.month, entry.amount)
            for entry in model.ledger.for_year(year)
            if entry.cause == f"{year} income tax instalment" and entry.agent_id == person.unique_id
        ]

    def test_the_due_months(self):
        self.assertEqual(CA_TAX_CALENDAR.instalment_dates, ((0, 3, 15), (0, 6, 15), (0, 9, 15), (0, 12, 15)))

    def test_a_death_between_two_due_dates(self):
        """A death in August: March's and June's are paid, September's and December's are not."""
        for others in ("spouse", "heir", None):
            with self.subTest(others):
                self.check(others, (2027, 8), [3, 6])

    def test_a_death_in_a_due_month(self):
        """The model has no day of death: a death comes at the start of its month, before the month's bills, so before the 15th.
        June's instalment is then due after the date of death and is not paid."""
        for others in ("spouse", "heir", None):
            with self.subTest(others):
                self.check(others, (2027, 6), [3])

    def test_a_death_in_the_month_after_a_due_date(self):
        for others in ("spouse", "heir", None):
            with self.subTest(others):
                self.check(others, (2027, 7), [3, 6])

    def test_a_death_before_the_first_due_date(self):
        for others in ("spouse", "heir", None):
            with self.subTest(others):
                self.check(others, (2027, 2), [])

    def test_somebody_who_lives(self):
        for others in ("spouse", "heir", None):
            with self.subTest(others):
                self.check(others, None, [3, 6, 9, 12])


if __name__ == "__main__":
    unittest.main()
