# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Who reports a withdrawal from a spousal RRSP or RRIF over a whole year (``countries/ca/spousal.py``, Form T2205).

Pat contributes to Robin's plan. Every expected amount is worked by hand in the test's comment: Pat reports the least of
the withdrawal, of what Pat put in in that year and the two before and has not reported yet, and, from a RRIF, of what the
year's withdrawals are above its minimum.
"""

import unittest

import yaml

from ..account.registered import RegisteredAccount
from ..api import build
from ..countries.ca.accounts import convert, taxable_withdrawal
from ..model import Event, EventKind
from .test_ca_accounts import account
from .test_ca_death import household

Year = tuple[float, float]


class Couple:
    """Pat and Robin, with 50,000 in Robin's spousal RRSP from before the run and room for Pat's contributions."""

    def __init__(self, *, end: int = 2026, dies: str | None = None, at: tuple[int, int] = (2026, 9), robin=()):
        spec = household(account("rrsp", opening_room=50000), married=True, end=end)
        births = {"pat": "1965-01", "robin": "1965-01"}
        if dies is not None:
            births[dies] = f"1965-{at[1]:02d}"  # a die event falls in the birthday's month
        for person in spec["people"]:
            person["birth"] = births[person["id"]]
            person["age"] = 2026 - 1965 - (births[person["id"]] != "1965-01")
        spec["people"][1]["accounts"] += list(robin)
        spec["events"] = [] if dies is None else [{"action": "die", "person": dies, "at": {"year": at[0]}}]
        self.model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        self.pat, self.robin = (self.model.household.people[who] for who in ("pat", "robin"))
        self.plan = RegisteredAccount(self.robin, "spousal_rrsp", country="CA", balance=50000, growth_pct=0)

    def item(self, key: str):
        return self.model.household.items[key]

    def lived(self, *moves) -> "Couple":
        """Run to the end, with each of ``moves`` (``(year, month, amount[, account])``: put in by Pat, or, below zero, taken
        out by Robin) as its month starts, in the order they are given."""
        todo = list(moves)
        while not self.model.is_finished:
            while todo and (self.model.year, self.model.month) == todo[0][:2]:
                _, _, amount, *where = todo.pop(0)
                plan = where[0] if where else self.plan
                if callable(amount):
                    amount()
                elif amount > 0:
                    plan.contribute(amount, contributor=self.pat, explicit=True)
                else:
                    taxable_withdrawal(plan, -amount)
            self.model.step()
        assert not todo
        return self

    def reported(self, year: int = 2026) -> Year:
        """What Pat and Robin have as plan income (line 12900, and a RRIF's before 65 on line 13000) on their returns of ``year``."""
        found = []
        for person in (self.pat, self.robin):
            result = person.profile("CA").returns.get(year)
            lines = result.detail.lines if result is not None else {}
            found.append(round(sum(lines.get(f"T1:{line}", 0.0) for line in (12900, 13000, 11500)), 2))
        return tuple(found)


class TestALaterContribution(unittest.TestCase):
    def test_it_counts_for_the_whole_year(self):
        for name, moves, expected in (
            ("8,000 out, then 10,000 in", [(2026, 2, -8000), (2026, 9, 10000)], (8000, 0)),
            ("8,000 out, then 5,000 in", [(2026, 2, -8000), (2026, 9, 5000)], (5000, 3000)),
            ("3,000 in, 8,000 out, 5,000 in", [(2026, 1, 3000), (2026, 2, -8000), (2026, 9, 5000)], (8000, 0)),
            ("two out, 5,000 in", [(2026, 2, -4000), (2026, 5, -4000), (2026, 9, 5000)], (5000, 3000)),
        ):
            with self.subTest(name):
                self.assertEqual(Couple().lived(*moves).reported(), expected)

    def test_the_next_years_does_not(self):
        couple = Couple(end=2027).lived((2026, 2, -8000), (2027, 1, 10000))
        self.assertEqual(couple.reported(2026), (0, 8000))

    def test_the_next_year_starts_from_what_was_reported(self):
        # Of the 10,000, 8,000 was reported in 2026: 2,000 of the 6,000 is left for 2027.
        couple = Couple(end=2027).lived((2026, 2, -8000), (2026, 9, 10000), (2027, 2, -6000))
        self.assertEqual((couple.reported(2026), couple.reported(2027)), ((8000, 0), (2000, 4000)))
        self.assertEqual(couple.pat.profile("CA").attributed, {2026: 8000, 2027: 2000})

    def test_the_tax_withheld_stays_with_the_owner(self):
        # 20% of 8,000.
        couple = Couple().lived((2026, 2, -8000), (2026, 9, 10000))
        withheld = [who.profile("CA").payments_for(2026).withheld for who in (couple.pat, couple.robin)]
        self.assertEqual([round(one, 6) for one in withheld], [0, 1600])

    def test_a_withdrawal_before_the_marriage_stays_the_owners(self):
        """Robin took 8,000 out in February and 2,000 in June, and the two married in April."""
        couple = Couple()
        married = Event(EventKind.MARRIED, person=couple.pat, spouse=couple.robin.name)
        married.year, married.month = 2026, 4
        couple.model.event_log.list.append(married)
        couple.lived((2026, 2, -8000), (2026, 6, -2000), (2026, 9, 10000))
        self.assertEqual(couple.reported(), (2000, 8000))


class TestARRIF(unittest.TestCase):
    def test_a_later_contribution_counts_above_the_minimum(self):
        # A spousal RRIF of 50,000, set up in 2026, and Pat's 10,000 to a second spousal plan in September 2027. Robin is 61 on
        # January 1, 2027: the minimum is 50,000 / (90 - 61) = 1,724.14. January pays a twelfth of it, and the 8,000 of
        # February the rest: what is above it is Pat's.
        couple = Couple(end=2027)
        second = RegisteredAccount(couple.robin, "spousal_rrsp", country="CA", growth_pct=0)
        turn = (2026, 3, lambda: convert(couple.plan, "rrif"))
        couple.lived(turn, (2027, 2, -8000), (2027, 9, 10000, second))
        minimum = 50000 / 29
        pat, robin = couple.reported(2027)
        self.assertAlmostEqual(robin, minimum, places=2)
        self.assertAlmostEqual(pat, minimum / 12 + 8000 - minimum, places=2)

    def test_the_owners_own_rrif_is_not_attributed(self):
        # Robin takes 5,000 out of a RRIF Pat never put anything in, while Pat contributes to the spousal plan.
        couple = Couple(robin=[account("rrsp", balance=40000, opening_room=0) | {"id": "own"}])
        own = couple.item("own")
        convert(own, "rrif")
        couple.lived((2026, 2, 6000), (2026, 5, -5000, own))
        self.assertEqual(couple.reported()[0], 0)

    def test_a_transfer_to_another_rrif_keeps_it_spousal(self):
        couple = Couple(robin=[account("rrsp", balance=0, opening_room=0) | {"id": "own"}])
        own = couple.item("own")
        convert(own, "rrif")
        couple.lived(
            (2026, 2, 6000),
            (2026, 3, lambda: convert(couple.plan, "rrif")),
            (2026, 4, lambda: couple.plan.transfer_to(own, 20000)),
            (2026, 5, -5000, own),
        )
        self.assertEqual(couple.reported(), (5000, 0))


class TestADeath(unittest.TestCase):
    """Pat puts 10,000 in in February and Robin takes it out in April."""

    MOVES = ((2026, 2, 10000), (2026, 4, -10000))

    def test_nothing_is_attributed_in_the_year_the_contributor_dies(self):
        couple = Couple(dies="pat").lived(*self.MOVES)
        self.assertEqual(couple.reported(), (0, 10000))

    def test_it_stands_when_the_owner_dies(self):
        couple = Couple(dies="robin").lived(*self.MOVES)
        self.assertEqual(couple.reported(), (10000, 0))

    def test_the_contributors_share_is_not_a_survivors_payment(self):
        """Pat is 62. Robin's RRIF of 60,000 on January 1, 2027 has a minimum of 60,000 / (90 - 61) = 2,068.97, and Pat reports
        what the withdrawals before Robin's death in June are above it: line 13000 before 65. The 1,000 of September is
        what Pat is paid as the surviving spouse: line 11500, and all the pension income there is for line 31400."""
        minimum = 60000 / 29
        for month, paid in ((2, 1), (6, 5)):  # and how many twelfths of the minimum were paid before it
            with self.subTest(month=month):
                couple = Couple(end=2027, dies="robin", at=(2027, 6))
                turn = (2026, 3, lambda c=couple: convert(c.plan, "rrif"))
                couple.lived((2026, 2, 10000), turn, (2027, month, -9000), (2027, 9, -1000))
                lines = couple.pat.profile("CA").returns[2027].detail.lines
                self.assertAlmostEqual(lines["T1:13000"], paid * minimum / 12 + 9000 - minimum, places=2)
                self.assertAlmostEqual(lines["T1:11500"], 1000, places=2)
                self.assertAlmostEqual(lines["T1:31400"], 1000, places=2)

    def test_a_contribution_after_the_withdrawal_counts_when_the_owner_dies(self):
        couple = Couple(dies="robin").lived((2026, 2, -10000), (2026, 6, 7000))
        self.assertEqual(couple.reported(), (7000, 3000))

    def test_an_earlier_year_stays_the_contributors(self):
        couple = Couple(dies="pat", at=(2027, 1), end=2027).lived(*self.MOVES)
        self.assertEqual(couple.reported(2026), (10000, 0))

    def test_both_deaths_in_a_year(self):
        # Robin dies in June and Pat in September: the withdrawal is Robin's again. Pat has the 50,000 left in the plan.
        couple = Couple(dies="robin", at=(2026, 6))
        couple.lived(*self.MOVES, (2026, 9, couple.pat.die))
        self.assertEqual(couple.reported(), (50000, 10000))


if __name__ == "__main__":
    unittest.main()
