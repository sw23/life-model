# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The monthly tax on what is above the room of an RRSP, a TFSA and an FHSA, over the years, after withdrawals and at a
death (``countries/ca/accounts.py``).

Every expected amount is worked by hand in the test's comment: 1% a month, of the excess above 2,000 at the month's end
for an RRSP (Form T1-OVP), and of the month's highest excess for a TFSA (Form RC243) and an FHSA (Form RC728).
"""

import unittest

import yaml

from ..account.registered import RegisteredAccount
from ..api import build
from .test_ca_accounts import account, built, draw
from .test_ca_death import household
from .test_ca_first_home import OLD_FHSA, buy, give, hbp, lines, lived, owing, room, saver, take

JOB = {"id": "job", "company": "Example Analytics"}


def each_year(person, line: str, *years: int) -> list[float]:
    """What ``line`` is on the person's return of each of ``years``."""
    return [round(lines(person, year).get(line, 0.0), 6) for year in years]


def working(salary: float, end: int) -> dict:
    """Pat with a job and an RRSP without room."""
    spec = saver(rrsp(), end=end)
    spec["people"][0]["jobs"] = [{**JOB, "salary_annual": salary}]
    return spec


def rrsp(opening_room: float = 0, balance: float = 0) -> dict:
    return account("rrsp", balance=balance, opening_room=opening_room)


class TestAQuietYear(unittest.TestCase):
    """A year with no contribution of its own."""

    def test_an_rrsp_excess_is_taxed_every_year(self):
        # 5,000 over is 3,000 above the allowance: 12 x 30 a year.
        _, pat = lived(saver(rrsp(-5000, 5000), end=2028))
        self.assertEqual(each_year(pat, "T1-OVP", 2026, 2027, 2028), [360, 360, 360])

    def test_a_tfsa_excess_is_taxed_until_new_room_covers_it(self):
        # 20,000 over: 12 x 200. The 7,500 of 2027 leaves 12,500, and that of 2028 5,000.
        _, pat = lived(saver(account("tfsa", balance=20000, opening_room=-20000), end=2028))
        self.assertEqual(each_year(pat, "RC243", 2026, 2027, 2028), [2400, 1500, 600])

    def test_a_run_that_starts_in_july_has_six_months_of_it(self):
        # 3,000 above the RRSP's allowance, 2,000 over in the TFSA and 1,000 in the FHSA: six months, then twelve. 2027's
        # room covers the TFSA's and the FHSA's.
        old = account("fhsa", balance=20000, opening_room=-1000, canada={"opened": 2024, "contributed": 16000})
        spec = saver(rrsp(-5000, 5000), account("tfsa", balance=20000, opening_room=-2000), old, end=2027)
        spec["meta"]["start"] = "2026-07"
        _, pat = lived(spec)
        for line, expected in (("T1-OVP", [180, 360]), ("RC243", [120, 0]), ("RC728", [60, 0])):
            with self.subTest(line):
                self.assertEqual(each_year(pat, line, 2026, 2027), expected)

    def test_a_contribution_is_deducted_once_there_is_room(self):
        # 60,000 of pay makes 10,800 of room for 2027, for the 8,000 of 2026.
        _, pat = lived(working(60000, 2028), {(2026, 2): give(8000, "rrsp")})
        self.assertEqual(each_year(pat, "T1:20800", 2026, 2027, 2028), [0, 8000, 0])

    def test_it_is_deducted_over_the_years_as_the_room_comes(self):
        # 20,000 of pay makes 3,600 of room a year. The excess above the allowance: 6,000 for 11 months, 8,000 - 3,600 -
        # 2,000 = 2,400 for 12, and none.
        _, pat = lived(working(20000, 2028), {(2026, 2): give(8000, "rrsp")})
        self.assertEqual(each_year(pat, "T1:20800", 2026, 2027, 2028), [0, 3600, 3600])
        self.assertEqual(each_year(pat, "T1-OVP", 2026, 2027, 2028), [660, 288, 0])
        self.assertAlmostEqual(room(pat, 2029, "rrsp"), 3600 - 800, places=6)


class TestAnRRSPExcessWithdrawn(unittest.TestCase):
    """Without room, so 10,000 of 12,000 is above the allowance."""

    def taxed(self, moves: dict, end: int = 2026, opening_room: float = 0, balance: float = 0) -> list[float]:
        _, pat = lived(saver(rrsp(opening_room, balance), end=end), moves)
        return each_year(pat, "T1-OVP", *range(2026, end + 1))

    def test_a_withdrawal_lowers_the_excess(self):
        into, out = give(12000, "rrsp"), lambda amount: take(amount, "rrsp")
        for name, moves, expected in (
            ("left in: 11 x 100", {}, 1100),
            ("all out in May: 3 x 100", {(2026, 5): out(12000)}, 300),
            ("5,000 out in May: 3 x 100 and 8 x 50", {(2026, 5): out(5000)}, 700),
        ):
            with self.subTest(name):
                self.assertEqual(self.taxed({(2026, 2): into, **moves}), [expected])

    def test_only_the_month_end_counts(self):
        def in_and_out(model):
            give(12000, "rrsp")(model)
            take(12000, "rrsp")(model)

        self.assertEqual(self.taxed({(2026, 2): in_and_out}), [0])

    def test_a_withdrawal_before_the_contribution_counts(self):
        # 12,000 less the 12,000 withdrawn before it.
        moves = {(2026, 2): take(12000, "rrsp"), (2026, 5): give(12000, "rrsp")}
        self.assertEqual(self.taxed(moves, balance=20000), [0])

    def test_what_was_withdrawn_is_not_over_in_the_next_year(self):
        # 3 x 100 in 2026. In 2027 the 12,000 are still not deducted, but nothing of them is over.
        moves = {(2026, 2): give(12000, "rrsp"), (2026, 5): take(12000, "rrsp"), (2027, 2): give(1, "rrsp")}
        self.assertEqual(self.taxed(moves, end=2027), [300, 0])

    def test_a_withdrawal_does_not_make_room_for_the_next_year(self):
        # 20,000 out in 2026, and 12,000 in in 2027: line 6 of Form T1-OVP starts each year at zero or more.
        moves = {(2026, 2): take(20000, "rrsp"), (2027, 2): give(12000, "rrsp")}
        self.assertEqual(self.taxed(moves, end=2027, balance=20000), [0, 1100])

    def test_what_is_withdrawn_is_still_deducted_once_there_is_room(self):
        # The contribution of 8,000 and the withdrawal of 8,000 are both of 2026; 2027's room of 10,800 is for the first.
        _, pat = lived(working(60000, 2028), {(2026, 2): give(8000, "rrsp"), (2026, 3): take(8000, "rrsp")})
        self.assertEqual(each_year(pat, "T1:20800", 2026, 2027, 2028), [0, 8000, 0])
        # 6,000 above the allowance at the end of February only.
        self.assertEqual(each_year(pat, "T1-OVP", 2026, 2027), [60, 0])

    def test_no_excess_within_the_room(self):
        self.assertEqual(self.taxed({(2026, 2): give(12000, "rrsp")}, opening_room=10000), [0])

    def test_a_spousal_withdrawal_the_contributor_reports(self):
        # Pat puts 12,000 in Robin's plan in February without room, and Robin takes 5,000 out in May, which is Pat's
        # income: 3 x 100 and 8 x 50.
        spec = household(rrsp(), married=True)
        spec["events"] = []
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        pat, robin = (model.household.people[who] for who in ("pat", "robin"))
        plan = RegisteredAccount(robin, "spousal_rrsp", country="CA", growth_pct=0)
        model.step()
        plan.contribute(12000, contributor=pat, explicit=True)
        for _ in range(3):
            model.step()
        draw(plan, 4500)  # 5,000 less 10%
        model.run()
        self.assertAlmostEqual(lines(pat)["T1:12900"], 5000, places=6)
        self.assertEqual(each_year(pat, "T1-OVP", 2026), [700])
        self.assertEqual(each_year(robin, "T1-OVP", 2026), [0])


class TestTheAllowance(unittest.TestCase):
    def test_it_needs_18_years_in_an_earlier_year(self):
        # From February, 11 months: 1,500 is 15 a month without the allowance, 3,000 is 30, or 10 with it.
        for birth, amount, expected in ((2009, 1500, 165), (2008, 1500, 165), (2007, 1500, 0), (2008, 3000, 330)) + (
            (2007, 3000, 110),
        ):
            with self.subTest(birth=birth, amount=amount):
                _, pat = lived(saver(rrsp(), birth=f"{birth}-06"), {(2026, 2): give(amount, "rrsp")})
                self.assertEqual(each_year(pat, "T1-OVP", 2026), [expected])


class TestTheMonthOfADeath(unittest.TestCase):
    """Pat dies in June 2026, with Robin's room as it is on January 1."""

    def died(self, *accounts, married: bool = True, robins: float | None = None, moves=None, end: int = 2026):
        spec = household(*accounts, married=married, end=end)
        if robins is not None:
            tfsa = account("tfsa", balance=100, opening_room=robins)
            spec["people"][1]["accounts"].append({**tfsa, "id": "robins"})
        model, pat = lived(spec, moves)
        return model, pat, model.household.people["robin"]

    def test_an_rrsps_excess_is_taxed_at_the_month_ends_before_it(self):
        # 3,000 over, 1,000 above the allowance, from January to May.
        _, pat, robin = self.died(rrsp(-3000, 3000))
        self.assertEqual(each_year(pat, "T1-OVP", 2026), [50])
        self.assertEqual(each_year(robin, "T1-OVP", 2026), [0])

    def test_a_tfsas_excess_is_taxed_through_the_month_and_then_in_the_survivors_room(self):
        # 2,000 over from January to June: 6 x 20. From July it is Robin's contribution: within 7,000 of room, or 2,000
        # over for six months when Robin has used all of theirs.
        over = account("tfsa", balance=20000, opening_room=-2000)
        for robins, taxed in ((7000, 0), (500, 6 * 15), (0, 120)):
            with self.subTest(robins=robins):
                _, pat, robin = self.died(over, robins=robins, end=2027)
                self.assertEqual(each_year(pat, "RC243", 2026), [120])
                self.assertEqual(each_year(robin, "RC243", 2026), [taxed])
                self.assertAlmostEqual(room(robin, 2027, "tfsa"), robins - 2000 + 7500, places=6)

    def test_a_death_in_december_counts_from_january(self):
        # Twelve months of 2,000 over. Robin is 6,500 over themselves, 12 x 65; 2027's 7,500 leaves 1,000 of the 2,000 over,
        # 12 x 10.
        spec = household(account("tfsa", balance=20000, opening_room=-2000), married=True, end=2027, birth="1960-12")
        robins = account("tfsa", balance=100, opening_room=-6500)
        spec["people"][1]["accounts"].append({**robins, "id": "robins"})
        model, pat = lived(spec)
        robin = model.household.people["robin"]
        self.assertEqual(pat.death_period, (2026, 12))
        self.assertEqual(each_year(pat, "RC243", 2026), [240])
        self.assertEqual(each_year(robin, "RC243", 2026, 2027), [780, 120])

    def test_what_the_survivor_does_later_in_the_month_does_not_meet_it(self):
        # Robin puts 7,000 in in June, after the death in it: it fills the room, and the 2,000 is over from July.
        over = account("tfsa", balance=20000, opening_room=-2000)
        _, _, robin = self.died(over, robins=7000, moves={(2026, 7): lambda model: None, (2026, 9): give(1, "robins")})
        self.assertEqual(each_year(robin, "RC243", 2026), [0])
        _, _, robin = self.died(over, robins=7000, moves={(2026, 5): give(7000, "robins")})
        self.assertEqual(each_year(robin, "RC243", 2026), [120])

    def test_a_tfsa_that_somebody_else_receives_lowers_what_passes(self):
        # Of the 2,000, 1,500 is in a TFSA that goes to an heir by name: 500 is Robin's, six months of 5.
        spec = household(account("tfsa", balance=20000, opening_room=-2000), married=True)
        spec["people"][0]["accounts"].append({**account("tfsa", balance=1500, opening_room=-2000), "id": "named"})
        kim = {**spec["people"][1], "id": "kim", "name": "Kim", "birth": "1990-03", "age": 35}
        kim["accounts"] = [{**kim["accounts"][0], "id": "kims", "company": "Third Bank"}]
        spec["people"].append(kim)
        spec["people"][1]["accounts"].append({**account("tfsa", balance=100, opening_room=0), "id": "robins"})
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        built(model, "named").beneficiary = model.household.people["kim"]
        model.run()
        self.assertEqual(each_year(model.household.people["robin"], "RC243", 2026), [30])

    def test_a_tfsa_excess_left_to_an_heir_ends(self):
        _, pat, robin = self.died(account("tfsa", balance=20000, opening_room=-2000), married=False, end=2027)
        self.assertEqual(each_year(pat, "RC243", 2026), [120])
        self.assertEqual(each_year(robin, "RC243", 2026, 2027), [0, 0])

    def test_an_fhsas_excess_is_the_survivors_from_the_next_month(self):
        # 10,000 over from January to June: 6 x 100. Robin's own room is 8,000: 2,000 over from July, 6 x 20.
        full = account("fhsa", balance=20000, opening_room=-10000, canada={"opened": 2024, "contributed": 16000})
        _, pat, robin = self.died(full)
        self.assertEqual(each_year(pat, "RC728", 2026), [600])
        self.assertEqual(each_year(robin, "RC728", 2026), [120])


def ended(qualifying: int, *, contributed: float) -> dict:
    """The history of an FHSA that closes at the end of the year after ``qualifying``, the year of a qualifying withdrawal."""
    return {"opened": 2023, "contributed": contributed, "first_qualifying_withdrawal": qualifying}


class TestTheFirstHomePlans(unittest.TestCase):
    def test_an_fhsa_withdrawal_before_the_contribution_counts(self):
        # January's 8,000 uses the room. 5,000 is withdrawn in February, so 5,000 put in in May is not over, and 7,000 is by
        # 2,000 for eight months. The room restored for 2027 is the part of the 5,000 the contributions did not use.
        for amount, taxed, left in ((3000, 0, 8000 + 2000), (5000, 0, 8000), (7000, 160, 8000 - 2000)):
            with self.subTest(amount=amount):
                moves = {(2026, 1): give(8000), (2026, 2): take(5000), (2026, 5): give(amount)}
                _, pat = lived(saver(OLD_FHSA, end=2027), moves)
                self.assertEqual(each_year(pat, "RC728", 2026), [taxed])
                self.assertAlmostEqual(room(pat, 2027), left, places=6)

    def test_an_excess_when_the_fhsa_closes_after_a_quiet_year(self):
        # A qualifying withdrawal in 2026, so 2027 is the last year. 20,000 over in 2026, 12 x 200; 2027's 8,000 leaves 12,000, 12 x 120, and
        # the 12,000 is income then, and an RRSP contribution within 15,000 of room.
        old = account("fhsa", balance=30000, opening_room=-20000, canada=ended(2026, contributed=10000))
        _, pat = lived(saver(old, rrsp(15000), end=2027))
        self.assertEqual(each_year(pat, "RC728", 2026, 2027), [2400, 1440])
        self.assertEqual(each_year(pat, "T1:12905", 2026, 2027), [0, 12000])
        self.assertEqual(each_year(pat, "T1:20800", 2026, 2027), [0, 12000])

    def test_an_fhsas_closing_excess_is_a_december_rrsp_contribution(self):
        # The 3,000 over is a contribution without RRSP room at the end of December: 1,000 above the allowance, 10, and
        # 12 x 10 in each next year. It is income, so it is no excess of the FHSA from January, with room left or without.
        for contributed in (16000, 40000):
            with self.subTest(contributed=contributed):
                history = ended(2025, contributed=contributed)
                full = account("fhsa", balance=20000, opening_room=-3000, canada=history)
                spec = saver(full, rrsp(), end=2028)
                spec["meta"]["accepted_warnings"].append("fhsa_contributed_above_limits")
                _, pat = lived(spec)
                self.assertEqual(each_year(pat, "RC728", 2026, 2027, 2028), [360, 0, 0])
                self.assertEqual(each_year(pat, "T1-OVP", 2026, 2027, 2028), [10, 120, 120])

    def test_an_excess_that_the_closing_fhsa_does_not_hold(self):
        # 15,000 over, 12 x 150, and only 2,000 in the account: that is income. The other 13,000 is still over, and each year's
        # limit goes on taking from it: 8,000 in 2027, which leaves 5,000, 12 x 50, and the rest in 2028.
        full = account("fhsa", balance=2000, opening_room=-15000, canada=ended(2025, contributed=16000))
        _, pat = lived(saver(full, rrsp(), end=2028))
        self.assertEqual(each_year(pat, "RC728", 2026, 2027, 2028), [1800, 600, 0])
        self.assertEqual(each_year(pat, "T1:12905", 2026, 2027, 2028), [2000, 0, 0])

    def test_an_excess_left_in_the_month_the_survivors_fhsas_close(self):
        # Pat dies in December 2026 with 12,000 over: 12 x 120. Robin, who turns 71 in 2026, takes the FHSA over and it closes
        # that month. The 12,000 is Robin's contribution of January 2027, within 8,000 for 2027 and 8,000 carried from 2026.
        full = account("fhsa", balance=20000, opening_room=-12000, canada={"opened": 2024, "contributed": 16000})
        spec = household(full, married=True, end=2028, birth="1960-12")
        spec["people"][1] |= {"birth": "1955-03", "age": 70}
        model, pat = lived(spec)
        self.assertEqual(each_year(pat, "RC728", 2026), [1440])
        self.assertEqual(each_year(model.household.people["robin"], "RC728", 2026, 2027, 2028), [0, 0, 0])

    def test_a_home_buyers_share_in_income_lowers_an_rrsp_excess(self):
        # A share of 13,200 / 12 = 1,100 is income of 2026, and 1,100 of 2027. 5,000 over: 5,000 - 2,000 - 1,100 = 1,900, 12
        # x 19, then 800, 12 x 8.
        _, pat = lived(saver(owing(13200, 2021, opening_room=-5000), end=2027))
        self.assertEqual(each_year(pat, "T1:12900", 2026, 2027), [1100, 1100])
        self.assertEqual(each_year(pat, "T1-OVP", 2026, 2027), [228, 96])

    def test_what_a_home_buyers_withdrawal_takes_from_the_deduction_is_not_over(self):
        # 5,000 in January and 12,000 in February, then 60,000 out in April, which leaves 7,000: 5,000 of the 12,000 can
        # never be deducted, and is not a contribution for this tax. 3,000 above the allowance in January, then 10,000.
        moves = {(2026, 1): give(5000, "rrsp"), (2026, 2): give(12000, "rrsp")}
        _, pat = lived(saver(rrsp(0, 50000), events=[hbp(4, 60000), buy()]), moves)
        self.assertEqual(pat.profile("CA").hbp.not_deductible, {2026: 5000})
        self.assertEqual(each_year(pat, "T1-OVP", 2026), [30 + 11 * 100])

    def test_a_repayment_is_not_over(self):
        # 5,000 in June, of which 1,100 repays the plan: 3,900 less the allowance, seven months of 19.
        _, pat = lived(saver(owing(13200, 2021, opening_room=0)), {(2026, 6): give(5000, "rrsp")})
        self.assertEqual(each_year(pat, "T1-OVP", 2026), [133])


if __name__ == "__main__":
    unittest.main()
