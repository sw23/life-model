# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The room models of ``account.rules``, with hand-worked tables.

**CumulativeRoom** (the TFSA shape): 5,000 a year, accruing only in a year the owner lives in ZZ for at least one
month; resident in 2026, 2027 and 2029, abroad all of 2028. A withdrawal is restored on the next January 1.

| Year | January 1 room (carried + withdrawals restored + new) | Contributions | Withdrawals | Left | Excess |
|---|---|---|---|---|---|
| 2026 | opening: 5,000 | 3,000, then 2,500 (explicit) | 1,000 | 0 | 500 |
| 2027 | (5,000 - 5,500) + 1,000 + 5,000 = 5,500 | 1,500 | 4,000 | 4,000 | 0 |
| 2028 | (5,500 - 1,500) + 4,000 + 0 (abroad) = 8,000 | 0 | 0 | 8,000 | 0 |
| 2029 | 8,000 + 0 + 5,000 = 13,000 | | | 13,000 | |

In 2026, after the 3,000 contribution and the 1,000 withdrawal, 2,000 is left: the withdrawal comes back only next
year.

**EarnedIncomeRoom** (the RRSP shape): 18% of the prior year's earned income, up to the year's maximum (10,000 in
2027, 10,500 from 2028), less the prior year's adjustment (1,200 for 2027), with a 2,000 over-contribution
allowance. Earned income: 50,000 in 2026, 80,000 in 2027, 20,000 in 2028. The 2026 room is the statement's 4,000.

| Year | January 1 room (carried + new) | Contributions | Left | Excess |
|---|---|---|---|---|
| 2026 | opening: 4,000 | 1,000 | 3,000 | 0 |
| 2027 | (4,000 - 1,000) + min(9,000, 10,000) - 0 = 12,000 | 13,500 (explicit); a 5,000 withdrawal | 0 | 13,500 - 12,000 - 2,000 < 0: 0 |
| 2028 | (12,000 - 13,500) + min(14,400, 10,500) - 1,200 = 7,800 | 10,000 (explicit) | 0 | 10,000 - 7,800 - 2,000 = 200 |
| 2029 | (7,800 - 10,000) + min(3,600, 10,500) - 0 = 1,400 | | 1,400 | |
"""

import unittest
from typing import ClassVar

from ..account.rules import (
    AnnualAndLifetime,
    AnnualLimit,
    CatchUp,
    CumulativeRoom,
    EarnedIncomeRoom,
    Eligibility,
    RequiredWithdrawals,
    all_of,
    min_age,
    resident_in_year,
    resident_of,
)
from ..jurisdiction import Jurisdiction


class _Person:
    """A stand-in owner: an age and a residence timeline by year (ZZ unless listed abroad)."""

    def __init__(self, birth_year: int = 1980, abroad: tuple[int, ...] = (), here: str = "ZZ"):
        self.birth_year = birth_year
        self.abroad = abroad
        self.residence = Jurisdiction(here)

    def age_in(self, year: int) -> int:
        return year - self.birth_year

    def jurisdictions_in_year(self, year: int) -> list[Jurisdiction]:
        return [Jurisdiction("ZY" if year in self.abroad else "ZZ")]


class TestCumulativeRoom(unittest.TestCase):
    def setUp(self):
        self.room = CumulativeRoom(annual=5_000.0, accrues=resident_in_year("ZZ"))
        self.person = _Person(abroad=(2028,))

    def test_the_table(self):
        room, person = self.room, self.person
        state = room.open(person, 2026)
        self.assertEqual(state.available, 5_000.0)
        room.record_contribution(state, 3_000.0)
        room.record_withdrawal(state, 1_000.0)
        self.assertEqual(room.remaining(state, person, 2026), 2_000.0)  # not restored until next January
        room.record_contribution(state, 2_500.0)
        self.assertEqual(room.remaining(state, person, 2026), 0.0)
        self.assertEqual(room.excess(state, person, 2026), 500.0)

        room.roll(state, person, 2027)
        self.assertEqual((state.year, state.available, state.contributed, state.withdrawn), (2027, 5_500.0, 0.0, 0.0))
        self.assertEqual(room.excess(state, person, 2027), 0.0)
        room.record_contribution(state, 1_500.0)
        room.record_withdrawal(state, 4_000.0)
        self.assertEqual(room.remaining(state, person, 2027), 4_000.0)

        room.roll(state, person, 2028)
        self.assertEqual(state.available, 8_000.0)  # restored withdrawals, no accrual abroad
        room.roll(state, person, 2029)
        self.assertEqual(state.available, 13_000.0)
        self.assertEqual(state.lifetime, 7_000.0)

    def test_roll_skips_years_one_january_at_a_time(self):
        state = self.room.open(self.person, 2026)
        self.room.roll(state, self.person, 2029)  # 5,000 + 5,000 + 0 + 5,000
        self.assertEqual((state.year, state.available), (2029, 15_000.0))
        self.room.roll(state, self.person, 2027)  # never backwards
        self.assertEqual(state.year, 2029)

    def test_opening_room_and_no_condition(self):
        room = CumulativeRoom(annual=lambda person, year: 1_000.0 * (year - 2025))
        state = room.open(self.person, 2026, opening=-300.0)  # a statement's over-contribution
        self.assertEqual(room.remaining(state, self.person, 2026), 0.0)
        self.assertEqual(room.excess(state, self.person, 2026), 300.0)
        room.roll(state, self.person, 2028)  # -300 + 2,000 (abroad, but no condition) + 3,000
        self.assertEqual(state.available, 4_700.0)

    def test_allowance(self):
        room = CumulativeRoom(annual=5_000.0, allowance=100.0)
        state = room.open(self.person, 2026)
        room.record_contribution(state, 5_250.0)
        self.assertEqual(room.excess(state, self.person, 2026), 150.0)

    def test_a_withdrawal_reduces_the_excess_when_the_rule_says_so(self):
        """7,000 of room, 10,000 contributed: 3,000 over. Withdrawing the 3,000 the same year ends the excess under a
        rule that says so (the TFSA's), though the room comes back only next January; otherwise it stays 3,000."""
        for reduces, after in ((True, 0.0), (False, 3_000.0)):
            room = CumulativeRoom(annual=7_000.0, withdrawals_reduce_excess=reduces)
            state = room.open(self.person, 2026)
            room.record_contribution(state, 10_000.0)
            self.assertEqual(room.excess(state, self.person, 2026), 3_000.0)
            room.record_withdrawal(state, 3_000.0)
            self.assertEqual(room.excess(state, self.person, 2026), after)
            self.assertEqual(room.remaining(state, self.person, 2026), 0.0)

    def test_the_highest_excess_in_each_month(self):
        """5,000 of room. March: 7,000 contributed (2,000 over); May: 1,500 withdrawn, then 500 contributed (the
        withdrawal reduces the excess: 500, then 1,000); nothing after. The month's highest excess is what it started
        with or reached: January-February 0, March-April 2,000, May 2,000 (held until the withdrawal), June on 1,000."""
        from ..account.rules import track_excess

        room = CumulativeRoom(annual=5_000.0, withdrawals_reduce_excess=True)
        state = room.open(self.person, 2026)
        room.record_contribution(state, 7_000.0)
        track_excess(room, state, self.person, 2026, 3)
        room.record_withdrawal(state, 1_500.0)
        track_excess(room, state, self.person, 2026, 5)
        room.record_contribution(state, 500.0)
        track_excess(room, state, self.person, 2026, 5)
        months = [state.highest_excess(month) for month in range(1, 13)]
        self.assertEqual(months, [0.0, 0.0, 2_000.0, 2_000.0, 2_000.0] + [1_000.0] * 7)


class TestEarnedIncomeRoom(unittest.TestCase):
    def test_the_year_closes_for_a_person_without_an_account(self):
        """A room that accrues without an account (the RRSP's) is closed every year the person lives in the kind's
        country, so an account opened later has the room the earlier years earned: Wes earns 50,000 ZYD in ZY in
        2030 and opens a ``zy_rrsp`` in 2031 with 18% x 50,000 = **9,000** of room."""
        import warnings

        from ..account.bank import BankAccount
        from ..account.registered import RegisteredAccount
        from ..model import LifeModel
        from ..people.family import Family
        from ..people.person import Person, Spending
        from ..work.job import Job, Salary
        from .stub_countries import register_stub_countries, stub_fx_config
        from .stub_countries.accounts import ZY_RRSP

        register_stub_countries(self)
        model = LifeModel(start_year=2030, end_year=2031, seed=1, config=stub_fx_config())
        wes = Person(Family(model), "Wes", 40, 65, Spending(model, base_annual=0.0), country="ZY")
        BankAccount(wes, company="ZY Bank", balance=10_000, interest_pct=0.0)
        Job(wes, company="ZY Works", salary=Salary(model, base_annual=50_000), end_year=2030)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(12):
                model.step()
        self.assertEqual(wes.profile("ZY").rooms["zy_rrsp"].earned, {2030: 50_000.0})
        rrsp = RegisteredAccount(wes, ZY_RRSP)
        self.assertAlmostEqual(rrsp.remaining_contribution_room(), 9_000.0, places=6)

    EARNED: ClassVar[dict[int, float]] = {2026: 50_000.0, 2027: 80_000.0, 2028: 20_000.0}

    def setUp(self):
        self.calls: list[int] = []

        def earned(person, year):
            self.calls.append(year)
            return self.EARNED[year]

        self.room = EarnedIncomeRoom(
            rate_pct=18.0,
            maximum=lambda person, year: 10_000.0 if year <= 2027 else 10_500.0,
            earned_income=earned,
            adjustment=lambda person, year: {2027: 1_200.0}.get(year, 0.0),
            allowance=2_000.0,
        )
        self.person = _Person()

    def test_the_table(self):
        room, person = self.room, self.person
        state = room.open(person, 2026, opening=4_000.0)
        room.record_contribution(state, 1_000.0)
        self.assertEqual(room.remaining(state, person, 2026), 3_000.0)
        room.close_year(state, person, 2026)

        room.roll(state, person, 2027)
        self.assertEqual(state.available, 12_000.0)
        room.record_contribution(state, 13_500.0)
        room.record_withdrawal(state, 5_000.0)
        self.assertEqual(room.remaining(state, person, 2027), 0.0)
        self.assertEqual(room.excess(state, person, 2027), 0.0)  # inside the 2,000 allowance
        room.close_year(state, person, 2027)

        room.roll(state, person, 2028)
        self.assertEqual(state.available, 7_800.0)  # the withdrawal restored nothing
        room.record_contribution(state, 10_000.0)
        self.assertEqual(room.remaining(state, person, 2028), 0.0)
        self.assertEqual(room.excess(state, person, 2028), 200.0)
        room.close_year(state, person, 2028)

        room.roll(state, person, 2029)
        self.assertAlmostEqual(state.available, 1_400.0, places=9)
        self.assertEqual(state.earned, self.EARNED)

    def test_close_year_records_once(self):
        state = self.room.open(self.person, 2026)
        self.assertEqual(state.available, 0.0)  # no earned income recorded before the first year
        self.room.close_year(state, self.person, 2026)
        self.room.close_year(state, self.person, 2026)
        self.assertEqual(self.calls, [2026])

    def test_a_year_without_a_recorded_close_earns_no_room(self):
        state = self.room.open(self.person, 2026, opening=4_000.0)
        self.room.roll(state, self.person, 2027)
        self.assertEqual(state.available, 4_000.0)

    def test_the_maximum_binds(self):
        state = self.room.open(self.person, 2027, opening=0.0)
        self.room.close_year(state, self.person, 2027)  # 80,000: 14,400, capped at 10,500, less 1,200
        self.room.roll(state, self.person, 2028)
        self.assertEqual(state.available, 9_300.0)


class TestAnnualModels(unittest.TestCase):
    def test_annual_limit_adds_the_largest_catch_up_that_applies(self):
        limit = AnnualLimit(
            base=lambda person, year, account: 20_000,
            catch_ups=(
                CatchUp(age=50, amount=7_000),
                CatchUp(age=60, until_age=63, amount=lambda person, year: 10_000),
                CatchUp(age=55, amount=lambda person, year: None),  # not offered that year
            ),
        )
        for age, expected in ((49, 20_000), (50, 27_000), (59, 27_000), (60, 30_000), (63, 30_000), (64, 27_000)):
            with self.subTest(age=age):
                self.assertEqual(limit.limit(_Person(birth_year=2030 - age), 2030), expected)
        self.assertIsInstance(limit.limit(_Person(birth_year=2000), 2030), int)  # the base itself, unchanged

    def test_annual_limit_room_resets_each_year(self):
        limit = AnnualLimit(base=6_000.0)
        person = _Person()
        state = limit.open(person, 2026)
        limit.record_contribution(state, 4_000.0)
        self.assertEqual(limit.remaining(state, person, 2026), 2_000.0)
        limit.roll(state, person, 2027)
        self.assertEqual((state.available, limit.remaining(state, person, 2027)), (6_000.0, 6_000.0))

    def test_annual_and_lifetime(self):
        room = AnnualAndLifetime(annual=8_000.0, lifetime=40_000.0, carry_forward_max=8_000.0)
        person = _Person()
        state = room.open(person, 2026)
        room.record_contribution(state, 3_000.0)
        room.roll(state, person, 2027)  # 8,000 + 5,000 carried
        self.assertEqual(state.available, 13_000.0)
        room.roll(state, person, 2028)  # the carry is capped at 8,000
        self.assertEqual(state.available, 16_000.0)
        room.record_contribution(state, 16_000.0)
        state.lifetime = 39_000.0
        room.roll(state, person, 2029)
        self.assertEqual(room.remaining(state, person, 2029), 1_000.0)  # the lifetime limit binds
        self.assertEqual(AnnualAndLifetime.available(5, 1, 10, 9.5), 0.5)

    def test_required_withdrawals(self):
        rule = RequiredWithdrawals(start_age=lambda person, year: 73, divisor=lambda person, year, age: 26.5)
        self.assertEqual(rule.amount(_Person(birth_year=1958), 100_000.0, 2030), 0)
        self.assertEqual(rule.amount(_Person(birth_year=1957), 100_000.0, 2030), 100_000.0 / 26.5)

    def test_eligibility_rules(self):
        abroad = _Person(birth_year=2010, here="ZY")
        check = all_of(min_age(18), resident_of("ZZ"))
        self.assertEqual(check(abroad, 2026), Eligibility(False, "under 18"))
        self.assertEqual(check(abroad, 2030), Eligibility(False, "not resident in ZZ"))
        self.assertTrue(check(_Person(birth_year=2000), 2030))
        self.assertFalse(Eligibility(False))


if __name__ == "__main__":
    unittest.main()
