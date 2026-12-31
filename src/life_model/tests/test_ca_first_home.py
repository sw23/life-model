# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The First Home Savings Account and the Home Buyers' Plan, by hand.

The people named in the comments are those of the CRA's own examples (its FHSA and Home Buyers' Plan pages), with
the years moved to the packaged table's: the limits are the same.
"""

import unittest

import yaml

from ..account.rules import kind_for, room_state
from ..api import build
from ..countries.ca.accounts import taxable_withdrawal
from ..countries.ca.config import CAConfigModel
from ..countries.ca.first_home import Owned, month_number, owned_recently, purchase_in_time
from ..spec import HouseholdSpec, build_model
from ..spec.validate import validate_spec
from .test_ca_accounts import BANK, account, built
from .test_ca_death import final_return, house, household
from .test_ca_housing import codes, purchase
from .test_ca_pack import incomplete
from .test_ca_payroll import employee

LAW = CAConfigModel.load_defaults().for_year(2026).this_year.accounts


def saver(*accounts, end: int = 2026, birth: str = "1990-01", events=(), **person) -> dict:
    """Pat, an Ontario resident without income, with ``accounts`` and 100,000 in the bank."""
    age = 2026 - int(birth[:4]) - (birth[5:] != "01")
    spending = {"amount_annual": 2400, "growth_pct": 0}
    spec = employee(jobs=[], accounts=[BANK, *accounts], birth=birth, age=age, spending=spending, **person)
    spec["meta"]["end_year"] = end
    spec["meta"]["accepted_warnings"] += ["opening_room_not_given", "fixed_growth"]
    spec["events"] = list(events)
    return spec


def lived(spec: dict, moves: dict | None = None):
    """Run ``spec``, making each of ``moves`` (``(year, month) -> f(model)``) as its month starts."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    todo = dict(moves or {})
    while not model.is_finished:
        move = todo.pop((model.year, model.month), None)
        if move is not None:
            move(model)
        model.step()
    assert not todo
    return model, model.household.people["pat"]


def give(amount: float, key: str = "fhsa"):
    return lambda model: built(model, key).contribute(amount, explicit=True)


def take(amount: float, key: str = "fhsa"):
    return lambda model: taxable_withdrawal(built(model, key), amount)


def buy(**canada) -> dict:
    """Pat's condo: 200,000 in May 2026, with 50,000 down and no land transfer tax refund."""
    return purchase(200000, 50000, month=5, **{"first_time_buyer": False, **canada})


def room(person, year: int, key: str = "fhsa"):
    """The room on January 1 of ``year``."""
    kind = kind_for("CA", key)
    return room_state(person, kind, year).available


def lines(person, year: int = 2026) -> dict:
    return person.profile("CA").returns[year].detail.lines


FHSA = account("fhsa")
#: An FHSA opened in 2024 with 16,000 put in, all deducted.
OLD_FHSA = account("fhsa", balance=20000, opening_room=8000, canada={"opened": 2024, "contributed": 16000})


class TestTheRoom(unittest.TestCase):
    def test_the_limit_is_8000_and_an_excess_uses_the_next_years_room(self):
        # Karla: 13,000 in the first year is 5,000 over, for October to December: 3 x 50. In 2027 the room is 8,000 - 5,000,
        # and the 5,000 is deductible.
        _, pat = lived(saver(FHSA, end=2027), {(2026, 10): give(13000)})
        self.assertAlmostEqual(lines(pat)["RC728"], 150, places=6)
        self.assertAlmostEqual(lines(pat)["T1:20805"], 8000, places=6)
        self.assertAlmostEqual(room(pat, 2027), 3000, places=6)
        self.assertNotIn("RC728", lines(pat, 2027))
        self.assertAlmostEqual(lines(pat, 2027)["T1:20805"], 5000, places=6)

    def test_a_taxable_withdrawal_takes_back_the_excess_first(self):
        # Julie: 10,000 in September, 5,000 out in November. 2,000 was over for three months: 3 x 20. The other 3,000
        # is added to 2027's 8,000.
        _, pat = lived(saver(FHSA, end=2027), {(2026, 9): give(10000), (2026, 11): take(5000)})
        self.assertAlmostEqual(lines(pat)["RC728"], 60, places=6)
        self.assertAlmostEqual(lines(pat)["T1:12905"], 5000, places=6)
        self.assertAlmostEqual(room(pat, 2027), 11000, places=6)

    def test_the_opening_room_is_all_that_can_be_carried_forward(self):
        # Opened in 2025, with nothing contributed in 2026. 3,000 of room carries 3,000: 8,000 + 3,000. Of 11,000, 8,000 is
        # carried. An excess of 3,000 leaves nothing to carry and takes from the new room: 8,000 - 3,000.
        for opening, following in ((3000, 11000), (0, 8000), (11000, 16000), (-3000, 5000)):
            with self.subTest(opening=opening):
                old = account("fhsa", balance=20000, opening_room=opening, canada={"opened": 2025, "contributed": 5000})
                _, pat = lived(saver(old, end=2027))
                self.assertAlmostEqual(room(pat, 2027), following, places=6)

    def test_room_given_back_waits_when_it_is_not_used(self):
        # Tony: 14,000 in March, 7,500 out in July: 6,000 over for five months, 5 x 60, and 1,500 back. In 2027 9,000 goes
        # into 9,500 of room, the 8,000 first, so 500 waits for 2028.
        moves = {(2026, 3): give(14000), (2026, 7): take(7500), (2027, 2): give(9000)}
        _, pat = lived(saver(FHSA, end=2028), moves)
        self.assertAlmostEqual(lines(pat)["RC728"], 300, places=6)
        self.assertNotIn("RC728", lines(pat, 2027))
        self.assertAlmostEqual(room(pat, 2028), 8500, places=6)

    def test_unused_room_carries_forward_up_to_a_years_worth(self):
        # 6,000 unused of 2026 makes 14,000; none of that used, only 8,000 carries: 16,000.
        for end, expected in ((2027, 14000), (2028, 16000)):
            _, pat = lived(saver(FHSA, end=end), {(2026, 5): give(2000)})
            self.assertAlmostEqual(room(pat, end), expected, places=6)

    def test_nothing_accrues_before_an_account_is_open(self):
        opening = {"action": "add_account", "person": "pat", "at": {"year": 2028, "month": 5}, "account": FHSA}
        _, pat = lived(saver(end=2028, events=[opening]))
        self.assertAlmostEqual(room(pat, 2028), 8000, places=6)

    def test_the_lifetime_limit(self):
        # 32,000 went in before the run and 8,000 in 2026: nothing is left.
        old = account("fhsa", balance=32000, opening_room=8000, canada={"opened": 2023, "contributed": 32000})
        spec = saver(old, end=2027)
        spec["meta"]["accepted_warnings"].append("fhsa_contributed_above_limits")
        _, pat = lived(spec, {(2026, 5): give(8000)})
        self.assertAlmostEqual(room(pat, 2027), 0, places=6)
        # Without a statement's room it is the year's limit within the lifetime's: 40,000 - 35,000.
        del old["opening_room"]
        old["canada"]["contributed"] = 35000
        model = build(yaml.safe_dump(saver(old)), seed=1)
        model.step()
        self.assertAlmostEqual(built(model, "fhsa").remaining_contribution_room(), 5000, places=6)

    def test_contributions_waiting_to_be_deducted_use_the_room_that_would_carry_forward(self):
        # 8,000 in and out in 2026 leaves 16,000 of room for 2027, all used in March: 8,000 is deductible then, and 8,000 waits.
        # In 2028 it uses that year's limit, so nothing carries into 2029: of 16,000 in March, 8,000 is over for ten months.
        moves = {(2026, 3): give(8000), (2026, 9): take(8000), (2027, 3): give(16000), (2029, 3): give(16000)}
        _, pat = lived(saver(FHSA, end=2029), moves)
        self.assertEqual([round(lines(pat, year).get("T1:20805", 0), 6) for year in range(2026, 2030)], [8000] * 4)
        self.assertEqual([round(lines(pat, year).get("RC728", 0), 6) for year in range(2026, 2030)], [0, 0, 0, 800])
        self.assertAlmostEqual(room(pat, 2029), 8000, places=6)

    def test_an_excess_withdrawn_still_uses_the_next_years_deduction_limit(self):
        # 10,000 in September and 5,000 out in November: 2,000 was over for three months, 3 x 20. It is no excess any more, but
        # it is deducted in 2027 with that year's 1,000. Of the limit of 8,000, 5,000 carries: 13,000 of 2028's 18,000 is
        # deductible. The room is larger, 8,000 + 7,000 and the other 3,000 withdrawn, so nothing is over.
        moves = {(2026, 9): give(10000), (2026, 11): take(5000), (2027, 3): give(1000), (2028, 3): give(18000)}
        _, pat = lived(saver(FHSA, end=2028), moves)
        found = [round(lines(pat, year).get("T1:20805", 0), 6) for year in (2026, 2027, 2028)]
        self.assertEqual(found, [8000, 3000, 13000])
        self.assertEqual([round(lines(pat, year).get("RC728", 0), 6) for year in (2026, 2027, 2028)], [60, 0, 0])

    def test_a_planned_contribution_stops_at_the_room(self):
        spec = saver(FHSA, end=2027, contribution_plans=[{"account": "fhsa", "max_out": True}])
        model, pat = lived(spec)
        self.assertAlmostEqual(built(model, "fhsa").balance, 16000, places=6)
        self.assertAlmostEqual(lines(pat, 2027)["T1:20805"], 8000, places=6)


class TestTheDeduction(unittest.TestCase):
    def test_a_deduction_can_wait(self):
        # Nagia: 8,000 in 2026, not deducted, and 5,000 in 2027: 13,000.
        election = {"election": "fhsa_deduction", "person": "pat", "amount": 0, "until": 2026}
        spec = saver(FHSA, end=2027) | {"tax_elections": [election]}
        _, pat = lived(spec, {(2026, 5): give(8000), (2027, 5): give(5000)})
        self.assertEqual(lines(pat).get("T1:20805", 0), 0)
        self.assertAlmostEqual(lines(pat, 2027)["T1:20805"], 13000, places=6)

    def test_an_excess_from_before_the_run_is_deducted_within_the_next_limits(self):
        # 11,000 in 2025, the first year: 3,000 above its limit, which is deducted in 2026. Stated by the room, 3,000 below
        # nothing, or by the field beside the 5,000 that it leaves of 2026's 8,000.
        for opening, contributed, said in ((-3000, 11000, {}), (5000, 8000, {"above_limits": 3000})):
            with self.subTest(opening=opening):
                block = {"opened": 2025, "contributed": contributed, **said}
                spec = saver(account("fhsa", balance=11000, opening_room=opening, canada=block), end=2027)
                spec["meta"]["accepted_warnings"].append("fhsa_contributed_above_limits")
                _, pat = lived(spec)
                self.assertAlmostEqual(lines(pat)["T1:20805"], 3000, places=6)
                self.assertEqual(lines(pat, 2027).get("T1:20805", 0), 0)

    def test_a_transfer_from_an_rrsp_uses_the_limit_and_is_not_deductible(self):
        # Janella: 5,000 put in and 5,000 moved from an RRSP: 8,000 - 5,000 is deductible, and 2,000 is over the limit.
        def move(model):
            built(model, "rrsp").transfer_to(built(model, "fhsa"), 5000)
            built(model, "fhsa").contribute(5000, explicit=True)

        _, pat = lived(saver(FHSA, account("rrsp", balance=9000), end=2027), {(2026, 12): move})
        self.assertAlmostEqual(lines(pat)["T1:20805"], 3000, places=6)
        self.assertAlmostEqual(lines(pat)["RC728"], 20, places=6)
        self.assertAlmostEqual(lines(pat)["T1:15000"], 0, places=6)
        self.assertAlmostEqual(room(pat, 2027), 6000, places=6)

    def test_nothing_is_deductible_after_the_plan_ends(self):
        # Beau: 22,000 in the first year, then a qualifying withdrawal: 8,000 is deducted in that year and in the next, the
        # accounts' last, and the other 6,000 never.
        spec = saver(FHSA, end=2028, events=[qualifying(4), buy()])
        _, pat = lived(spec, {(2026, 3): give(22000)})
        found = [lines(pat, year).get("T1:20805", 0) for year in (2026, 2027, 2028)]
        self.assertEqual([round(one, 6) for one in found], [8000, 8000, 0])
        self.assertAlmostEqual(lines(pat)["T1:15000"], 0, places=6)

    def test_a_contribution_after_the_withdrawal_is_not_deductible(self):
        spec = saver(FHSA, events=[qualifying(4), buy()])
        _, pat = lived(spec, {(2026, 3): give(5000), (2026, 8): give(1000)})
        self.assertAlmostEqual(lines(pat)["T1:20805"], 5000, places=6)


def qualifying(month: int, amount: float | None = None, year: int = 2026) -> dict:
    event = {"action": "fhsa_withdrawal", "person": "pat", "at": {"year": year, "month": month}, "account": "fhsa"}
    return event | {"home": "condo"} | ({} if amount is None else {"amount": amount})


def hbp(month: int, amount: float, year: int = 2026) -> dict:
    event = {"action": "hbp_withdrawal", "person": "pat", "at": {"year": year, "month": month}, "account": "rrsp"}
    return event | {"home": "condo", "amount": amount}


class TestTheEnd(unittest.TestCase):
    def test_the_year_after_a_qualifying_withdrawal(self):
        # 15,000 of 20,000 is withdrawn; the 5,000 left becomes an RRSP at the end of 2027, without room or income.
        spec = saver(OLD_FHSA, end=2028, events=[qualifying(4, 15000), buy()])
        model, pat = lived(spec)
        left = built(model, "fhsa")
        self.assertEqual((left.kind.code, left.balance), ("rrsp", 5000))
        self.assertEqual([lines(pat, year)["T1:15000"] for year in (2026, 2027, 2028)], [0, 0, 0])
        converted = [e for e in model.event_log.list if e.kind == "account_converted"]
        self.assertEqual([(e.year, e.month) for e in converted], [(2027, 12)])
        self.assertAlmostEqual(room(pat, 2028, "rrsp"), 0, places=6)

    def test_the_fifteenth_year(self):
        old = account("fhsa", balance=5000, canada={"opened": 2023, "contributed": 5000})
        spec = saver(old, end=2038)
        spec["meta"]["accepted_warnings"].append("cash_not_invested")
        model, _ = lived(spec)
        (converted,) = [e for e in model.event_log.list if e.kind == "account_converted"]
        self.assertEqual((converted.year, converted.details["to_kind"]), (2038, "rrsp"))

    def test_at_71_it_becomes_a_rrif(self):
        spec = saver(OLD_FHSA, birth="1955-06", retirement_age=60)
        model, _ = lived(spec)
        self.assertEqual(built(model, "fhsa").kind.code, "rrif")

    def test_an_excess_does_not_go_free(self):
        # 3,000 over from October: 3 x 30, and at the end it is income and an RRSP contribution, within 10,000 of room.
        full = account("fhsa", balance=20000, opening_room=0, canada={"opened": 2024, "contributed": 16000})
        spec = saver(full, account("rrsp", balance=100, opening_room=10000), birth="1955-06", retirement_age=60)
        _, pat = lived(spec, {(2026, 10): give(3000)})
        self.assertAlmostEqual(lines(pat)["RC728"], 90, places=6)
        self.assertAlmostEqual(lines(pat)["T1:12905"], 3000, places=6)
        self.assertAlmostEqual(lines(pat)["T1:20800"], 3000, places=6)
        self.assertAlmostEqual(room(pat, 2027, "rrsp"), 7000, places=6)

    def test_a_transfer_to_an_rrsp_uses_no_room(self):
        move = {"action": "fhsa_transfer", "person": "pat", "at": {"year": 2026, "month": 4}, "account": "fhsa"}
        spec = saver(OLD_FHSA, account("rrsp", opening_room=0), end=2027, events=[move | {"to": "rrsp"}])
        model, pat = lived(spec)
        self.assertEqual((built(model, "fhsa").balance, built(model, "rrsp").balance), (0, 20000))
        self.assertEqual(lines(pat)["T1:15000"], 0)
        self.assertAlmostEqual(room(pat, 2027, "rrsp"), 0, places=6)
        self.assertAlmostEqual(
            room(pat, 2027), 16000, places=6
        )  # a transfer gives no room back: 8,000 unused, and 8,000


class TestAHome(unittest.TestCase):
    """Pat buys a condo for 200,000 with 50,000 down."""

    def bought(self, *accounts, events, end: int = 2026, **options):
        return lived(saver(*accounts, end=end, events=[*events, buy()], **options))

    def test_both_plans_pay_for_one_home(self):
        # 20,000 and 60,000 arrive whole. The bank: 100,000 + 80,000 - 50,000 down, 1,725 of land transfer tax (275 +
        # 1,450), the 2,400 of spending and seven mortgage payments.
        rrsp = account("rrsp", balance=70000)
        model, pat = self.bought(OLD_FHSA, rrsp, events=[qualifying(4), hbp(4, 60000)])
        self.assertEqual((built(model, "fhsa").balance, built(model, "rrsp").balance), (0, 10000))
        self.assertEqual(lines(pat)["T1:15000"], 0)
        self.assertEqual(pat.profile("CA").payments_for(2026).withheld, 0)
        paid = sum(
            e.amount
            for e in model.ledger.entries
            if e.sink and "mortgage" in e.sink or "Mortgage" in (e.to_account or "")
        )
        self.assertAlmostEqual(built(model, "bank").balance, 180000 - 50000 - 1725 - 2400 - paid, delta=0.05)

    def test_the_money_is_there_at_a_cash_funded_closing(self):
        # The bank has 100,000 less four months of spending, 800, and the 60,000 withdrawn on the same day. It keeps 5,000
        # and pays 2,000 of closing costs and 1,725 of land transfer tax: 150,475 down, so 49,525 is borrowed. Withdrawn a
        # month later, the 60,000 is borrowed too: 109,525.
        funding = {"cash_floor": 5000, "closing_costs": 2000, "minimum_down_payment": 50000, "mortgage_limit": 150000}
        for month, borrowed in ((5, 49525), (6, 109525)):
            with self.subTest(month=month):
                home = buy() | {"cash_funding": funding | {"rate_pct": 4, "term_years": 25}}
                del home["down_payment"], home["closing_cost_pct"], home["home"]["mortgage"]
                spec = saver(account("rrsp", balance=70000), events=[home, hbp(month, 60000)])
                spec["meta"]["accepted_warnings"].append("first_home_money_after_closing")
                model, _ = lived(spec)
                self.assertAlmostEqual(model.household.items["condo"].mortgage.loan_amount, borrowed, places=6)

    def test_above_the_limit_is_a_taxable_withdrawal(self):
        # 5,000 of 65,000: 10% is withheld.
        spec = saver(account("rrsp", balance=70000), events=[hbp(4, 65000), buy()])
        spec["meta"]["accepted_warnings"].append("hbp_limit_exceeded")
        _, pat = lived(spec)
        self.assertAlmostEqual(lines(pat)["T1:12900"], 5000, places=6)
        self.assertAlmostEqual(pat.profile("CA").payments_for(2026).withheld, 500, places=6)

    def test_a_withdrawal_for_no_home_is_income(self):
        taxed = qualifying(4)
        del taxed["home"]
        # 20,000: 30% is withheld.
        _, pat = lived(saver(OLD_FHSA, events=[taxed]))
        self.assertAlmostEqual(lines(pat)["T1:12905"], 20000, places=6)
        self.assertAlmostEqual(pat.profile("CA").payments_for(2026).withheld, 6000, places=6)

    def test_what_was_just_contributed_is_not_deductible(self):
        # 5,000 in February and 12,000 out in April: 3,000 of the 15,000 is left, so 2,000 is not deductible, and uses no
        # room: 10,000 - 3,000. In January it is more than 89 days before.
        for month, deducted in ((2, 3000), (1, 5000)):
            spec = saver(
                account("rrsp", balance=10000, opening_room=10000),
                end=2027,
                events=[hbp(4, 12000), buy()],
            )
            with self.subTest(month=month):
                _, pat = lived(spec, {(2026, month): give(5000, "rrsp")})
                self.assertAlmostEqual(lines(pat)["T1:20800"], deducted, places=6)
                self.assertAlmostEqual(room(pat, 2027, "rrsp"), 10000 - deducted, places=6)

    def test_contributions_are_withdrawn_in_the_order_they_were_made(self):
        # 5,000 from before, 5,000 in January and 5,000 in February. In April 15,000 comes out, at once or in two withdrawals:
        # February's 5,000 is lost, once, and January's is deducted. With 11,000 out as income in March, 4,000 of February's is
        # left for April, and 6,000 is deducted.
        for amounts, taxed, deducted in (
            ((15000,), 0, 5000),
            ((12000, 3000), 0, 5000),
            ((3000, 12000), 0, 5000),
            ((4000,), 11000, 6000),
        ):
            with self.subTest(amounts=amounts, taxed=taxed):
                rrsp = account("rrsp", balance=5000, opening_room=10000)
                moves = {(2026, 1): give(5000, "rrsp"), (2026, 2): give(5000, "rrsp")}
                if taxed:
                    moves[(2026, 3)] = take(taxed, "rrsp")
                _, pat = lived(saver(rrsp, events=[*(hbp(4, one) for one in amounts), buy()]), moves)
                self.assertAlmostEqual(lines(pat)["T1:20800"], deducted, places=6)

    def test_a_monthly_contribution_is_made_at_the_end_of_its_month(self):
        # 1,000 at the end of each month from January. The withdrawal on May 1 comes 62 days after February's and 91 after
        # January's. It leaves 500 of the 3,000 of February to April: 2,500 is lost of the year's 12,000.
        spec = saver(
            account("rrsp", balance=50000, opening_room=20000),
            events=[hbp(5, 53500), buy() | {"at": {"year": 2026, "month": 5, "day": 9}}],
            contribution_plans=[{"account": "rrsp", "amount_annual": 12000}],
        )
        _, pat = lived(spec)
        self.assertAlmostEqual(lines(pat)["T1:20800"], 9500, places=6)

    def test_a_contribution_of_the_year_before_is_withdrawn_first(self):
        # 1,000 in December and 1,000 in January. In February all but 1,000 comes out: December's is gone, which was deducted
        # in its own year, and January's is left.
        rrsp = account("rrsp", balance=5000, opening_room=10000)
        later = buy() | {"at": {"year": 2027, "month": 2, "day": 9}}
        moves = {(2026, 12): give(1000, "rrsp"), (2027, 1): give(1000, "rrsp")}
        _, pat = lived(saver(rrsp, end=2027, events=[hbp(2, 6000, 2027), later]), moves)
        self.assertEqual([lines(pat, year)["T1:20800"] for year in (2026, 2027)], [1000, 1000])

    def test_the_first_share_is_five_years_later(self):
        # 15,000 in 2026: 1,000 a year from 2031, which is income without a repayment.
        spec = saver(account("rrsp", balance=70000), end=2032, events=[hbp(4, 15000), buy()])
        spec["people"][0]["accounts"][0] = {**BANK, "balance": 400000}
        _, pat = lived(spec)
        found = [lines(pat, year).get("T1:12900", 0) for year in range(2026, 2033)]
        self.assertEqual([round(one, 6) for one in found], [0, 0, 0, 0, 0, 1000, 1000])


def owing(balance: float, first: int, **fields) -> dict:
    """An RRSP whose owner owes ``balance`` to the Home Buyers' Plan since ``first``."""
    block = {"hbp_first_withdrawal": first, "hbp_balance": balance}
    return account("rrsp", balance=50000, canada=block, **fields)


class TestTheRepayments(unittest.TestCase):
    def test_a_share_not_repaid_is_income(self):
        # Suzanne: 16,500 in 2021, 1,100 a year from 2023. After three of them 13,200 is left over 12 years.
        _, pat = lived(saver(owing(13200, 2021), end=2027))
        self.assertAlmostEqual(lines(pat)["T1:12900"], 1100, places=6)
        self.assertAlmostEqual(lines(pat, 2027)["T1:12900"], 1100, places=6)
        self.assertAlmostEqual(pat.profile("CA").hbp.balance, 11000, places=6)

    def test_a_contribution_is_a_repayment_first(self):
        # 1,500 put in: 1,100 repays, 400 is deducted and uses the room.
        spec = saver(owing(13200, 2021, opening_room=10000), end=2027)
        _, pat = lived(spec, {(2026, 5): give(1500, "rrsp")})
        self.assertEqual(lines(pat).get("T1:12900", 0), 0)
        self.assertAlmostEqual(lines(pat)["T1:20800"], 400, places=6)
        self.assertAlmostEqual(room(pat, 2027, "rrsp"), 9600, places=6)

    def test_a_repayment_needs_no_room(self):
        spec = saver(
            owing(13200, 2021, opening_room=0), contribution_plans=[{"account": "rrsp", "amount_annual": 5000}]
        )
        model, pat = lived(spec)
        self.assertAlmostEqual(built(model, "rrsp").balance, 51100, places=6)
        self.assertEqual((lines(pat).get("T1:12900", 0), lines(pat).get("T1:20800", 0)), (0, 0))

    def test_repaying_more_lowers_the_later_shares(self):
        # Paul: 30,000 in 2023, 2,000 a year from 2028. After three, 24,000 over 12 years; he repays 8,000 in 2031, which
        # leaves 16,000 over 11: 1,454.55.
        election = {"election": "hbp_repayment", "person": "pat", "amount": 8000, "from": 2031, "until": 2031}
        spec = saver(owing(30000, 2023), end=2032) | {"tax_elections": [election]}
        _, pat = lived(spec, {(2031, 5): give(9000, "rrsp")})
        found = [lines(pat, year).get("T1:12900", 0) for year in range(2026, 2033)]
        self.assertEqual([round(one, 2) for one in found], [0, 0, 2000, 2000, 2000, 0, 1454.55])

    def test_repaying_early_lowers_the_first_share(self):
        # 1,500 in 2026 for a 2023 withdrawal of 30,000: 2,000 - 1,500 in 2028, then 28,000 over 14 years.
        election = {"election": "hbp_repayment", "person": "pat", "amount": 1500, "until": 2026}
        spec = saver(owing(30000, 2023), end=2029) | {"tax_elections": [election]}
        _, pat = lived(spec, {(2026, 5): give(1500, "rrsp")})
        found = [lines(pat, year).get("T1:12900", 0) for year in range(2026, 2030)]
        self.assertEqual([round(one, 6) for one in found], [0, 0, 500, 2000])

    def couple(self, **fields) -> dict:
        """Pat, who owes 13,200 since 2021 and has an RRSP, and Robin, with a spousal RRSP that Pat pays into."""
        spec = household(owing(13200, 2021, **fields), married=True)
        spec["people"][1]["accounts"].append(account("spousal_rrsp") | {"id": "robins"})
        spec["events"] = []
        return spec

    def test_a_contribution_to_a_spouses_plan_is_no_repayment(self):
        # Pat puts 5,000 in Robin's plan and 1,100 in their own, which repays the year's share. Robin then withdraws the 5,000
        # for a home, so it is not deductible and uses no room: 20,000 is left.
        spec = self.couple(opening_room=20000)
        spec["meta"]["end_year"] = 2027
        spec["events"] = [hbp(4, 5000) | {"person": "robin", "account": "robins"}, buy() | {"person": "robin"}]

        def pay(model):
            built(model, "robins").contribute(5000, contributor=model.household.people["pat"])
            built(model, "rrsp").contribute(1100)

        _, pat = lived(spec, {(2026, 3): pay})
        self.assertEqual((lines(pat).get("T1:12900", 0), lines(pat).get("T1:20800", 0)), (0, 0))
        self.assertNotIn("T1-OVP", lines(pat))
        self.assertAlmostEqual(room(pat, 2027, "rrsp"), 20000, places=6)

    def test_a_share_due_makes_no_room_for_a_spouses_plan(self):
        # Without room nothing planned goes into Robin's plan. Pat's own takes the share of 1,100.
        found = {}

        def pay(model):
            found["robin"] = built(model, "robins").contribute(4000, contributor=model.household.people["pat"])
            found["pat"] = built(model, "rrsp").contribute(4000)

        lived(self.couple(opening_room=0), {(2026, 3): pay})
        self.assertEqual(found, {"robin": 0, "pat": 1100})

    def test_after_71_the_share_is_income(self):
        spec = saver(owing(13200, 2021), birth="1953-06", retirement_age=60)
        spec["people"][0]["accounts"][1]["kind"] = "rrif"
        _, pat = lived(spec)
        self.assertAlmostEqual(lines(pat)["T1:12900"], 1100, places=6)


class TestADeath(unittest.TestCase):
    """Pat dies in June 2026."""

    def dead(self, *accounts, married: bool, housing=(), end: int = 2026):
        model, pat = lived(household(*accounts, married=married, housing=housing, end=end))
        return model, pat, model.household.people["robin"]

    def test_a_spouse_is_the_successor_holder(self):
        model, pat, robin = self.dead(OLD_FHSA, married=True)
        fhsa = built(model, "fhsa")
        self.assertIs(fhsa.person, robin)
        self.assertEqual((fhsa.kind.code, fhsa.balance), ("fhsa", 20000))
        self.assertEqual((lines(pat)["T1:15000"], lines(robin)["T1:15000"]), (0, 0))
        self.assertAlmostEqual(room(robin, 2027), 16000, places=6)  # 8,000 of 2026 and of 2027

    def test_an_excess_counts_as_the_spouses_contribution(self):
        # Tori: 3,000 over in Clint's account leaves 5,000 of the 8,000.
        full = account("fhsa", balance=20000, opening_room=-3000, canada={"opened": 2024, "contributed": 16000})
        _, pat, robin = self.dead(full, married=True)
        self.assertAlmostEqual(room_state(robin, kind_for("CA", "fhsa"), 2026).contributed, 3000, places=6)
        self.assertAlmostEqual(room(robin, 2027), 5000 + 8000, places=6)
        self.assertEqual(lines(robin).get("T1:20805", 0), 0)
        self.assertAlmostEqual(lines(pat)["RC728"], 6 * 30, places=6)  # January to June

    def test_a_spouse_with_a_home_gets_an_rrsp(self):
        model, pat, robin = self.dead(OLD_FHSA, married=True, housing=[house("house", 500000, 300000)])
        plan = built(model, "fhsa")
        self.assertEqual((plan.person, plan.kind.code, plan.balance), (robin, "rrsp", 20000))
        self.assertEqual((lines(pat)["T1:15000"], lines(robin)["T1:15000"]), (0, 0))

    def test_an_heir_is_taxed_on_what_they_receive(self):
        # 20,000 is Robin's income, not Pat's, and 30% of it is withheld.
        _, pat, robin = self.dead(OLD_FHSA, married=False)
        self.assertEqual(lines(pat)["T1:15000"], 0)
        self.assertAlmostEqual(lines(robin)["T1:12906"], 20000, places=6)
        self.assertAlmostEqual(robin.profile("CA").payments_for(2026).withheld, 6000, places=6)

    def test_with_nobody_to_inherit_the_estate_is_taxed(self):
        # The lowest rates on 20,000: 14% and 5.05%, with no personal credits: 2,800 and 1,010.
        spec = household(OLD_FHSA, married=False)
        del spec["people"][1]
        _, pat = lived(spec)
        self.assertEqual(lines(pat)["T1:15000"], 0)
        self.assertAlmostEqual(final_return(pat).detail.lines["T3"], 3810, places=6)
        self.assertAlmostEqual(final_return(pat).total, 3810, places=6)

    def test_a_home_buyers_plan_goes_on_with_a_spouse(self):
        # 13,200 over 12 years is due from 2026. Nothing is due in the year of the death; in 2027 it is over 11.
        _, pat, robin = self.dead(owing(13200, 2021), married=True, end=2027)
        self.assertEqual((lines(pat)["T1:15000"], lines(robin)["T1:15000"]), (0, 0))
        self.assertAlmostEqual(lines(robin, 2027)["T1:12900"], 1200, places=6)

    def test_a_spouse_who_owes_too_pays_on_both_from_the_next_year(self):
        # Each owes 13,200 since 2021. Robin's share of 2026 is on their own: 1,100. Then 12,100 and Pat's 13,200 over the 11
        # years Robin has left.
        spec = household(owing(13200, 2021), married=True, end=2027)
        spec["people"][1]["accounts"].append(owing(13200, 2021) | {"id": "robins"})
        model, _ = lived(spec)
        robin = model.household.people["robin"]
        found = [lines(robin, year)["T1:12900"] for year in (2026, 2027)]
        self.assertEqual([round(one, 6) for one in found], [1100, 2300])

    def test_what_the_one_who_died_repaid_early_lowers_the_balance_alone(self):
        # 30,000 in 2023 with 1,500 repaid early. Robin takes over 28,500: a fifteenth in 2028, 1,900, and then the same.
        block = {"hbp_first_withdrawal": 2023, "hbp_balance": 28500, "hbp_withdrawn": 30000}
        _, _, robin = self.dead(account("rrsp", balance=50000, canada=block), married=True, end=2029)
        found = [lines(robin, year).get("T1:12900", 0) for year in range(2026, 2030)]
        self.assertEqual([round(one, 6) for one in found], [0, 0, 1900, 1900])

    def test_with_no_spouse_the_balance_is_income(self):
        _, pat, _ = self.dead(owing(13200, 2021), married=False)
        self.assertAlmostEqual(lines(pat)["T1:12900"], 13200 + 50000, places=6)


class TestAFirstTimeBuyer(unittest.TestCase):
    def test_the_years_that_count(self):
        # A withdrawal in May 2026 looks at 2022 to March 2026; an opening at 2022 to May 2026.
        may = (2026, 5)
        for home, opening, withdrawal, by_hbp in (
            (Owned(None, month_number(2021, 12)), False, False, False),
            (Owned(None, month_number(2022, 1)), True, True, True),
            (Owned(month_number(2026, 4)), True, False, False),  # bought within the 30 days
            (Owned(month_number(2026, 3)), True, True, True),
            (Owned(None, None, own=False), True, False, True),  # the spouse's
        ):
            with self.subTest(home=home):
                self.assertEqual(owned_recently([home], *may, LAW.fhsa, own_only=False, grace=False), opening)
                self.assertEqual(owned_recently([home], *may, LAW.fhsa, own_only=True, grace=True), withdrawal)
                self.assertEqual(owned_recently([home], *may, LAW.hbp, own_only=False, grace=True), by_hbp)

    def test_the_purchase_is_from_a_month_before_to_the_next_september(self):
        for bought, expected in (((2026, 3), False), ((2026, 4), True), ((2027, 9), True), ((2027, 10), False)):
            with self.subTest(bought=bought):
                self.assertEqual(purchase_in_time((2026, 5), bought, LAW.hbp), expected)


class TestTheHomeQualifies(unittest.TestCase):
    """The home is in Canada, and the person who withdraws gets a share of it."""

    CODE = "first_home_withdrawal_not_qualifying"

    def couple(self, joint: bool, buyer: str = "robin") -> dict:
        """Pat withdraws 60,000 and 20,000 in April, and ``buyer`` buys in May."""
        spec = household(account("rrsp", balance=70000), OLD_FHSA, married=True)
        bought = buy() | {"person": buyer}
        bought["home"] = bought["home"] | {"joint": joint}
        spec["events"] = [hbp(4, 60000), qualifying(4), bought]
        return spec

    def income(self, spec) -> tuple[float, float]:
        """Lines 12900 and 12905 of 2026, in a run that does not ask the validator."""
        model = build_model(HouseholdSpec.model_validate(spec), seed=1, check=False)
        model.run()
        found = lines(model.household.people["pat"])
        return round(found.get("T1:12900", 0), 6), round(found.get("T1:12905", 0), 6)

    def refused(self, spec) -> list:
        return [finding for finding in validate_spec(spec) if finding.code == self.CODE]

    def test_a_joint_home_qualifies_for_both(self):
        for joint, buyer in ((True, "pat"), (True, "robin"), (False, "pat")):
            with self.subTest(joint=joint, buyer=buyer):
                spec = self.couple(joint, buyer)
                self.assertEqual(self.refused(spec), [])
                self.assertEqual(self.income(spec), (0, 0))

    def test_a_home_of_the_spouse_alone_does_not(self):
        spec = self.couple(False)
        found = self.refused(spec)
        self.assertEqual([one.path for one in found], ["events[0]", "events[1]"])
        self.assertIn("no share", found[0].message)
        self.assertEqual(self.income(spec), (60000, 20000))

    def test_a_home_abroad_does_not(self):
        bought = buy()
        del bought["canada"]
        bought["home"] = bought["home"] | {"country": "US"}
        spec = saver(account("rrsp", balance=70000), OLD_FHSA, events=[hbp(4, 60000), qualifying(4), bought])
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
        found = self.refused(spec)
        self.assertEqual([one.path for one in found], ["events[0]", "events[1]"])
        self.assertIn("not in Canada", found[0].message)
        self.assertEqual(self.income(spec), (60000, 20000))

    def test_a_home_that_is_bought_already_is_asked_about_too(self):
        # Bought on May 1, and the money withdrawn on May 9.
        for joint, expected in ((True, (0, 0)), (False, (60000, 20000))):
            spec = self.couple(joint)
            for event in spec["events"][:2]:
                event["at"] = {"year": 2026, "month": 5, "day": 9}
            with self.subTest(joint=joint):
                self.assertEqual(self.income(spec), expected)

    def test_a_couple_has_to_be_married_when_one_of_them_buys(self):
        spec = self.couple(True)
        del spec["relationships"]
        for month, refusals in ((3, 0), (7, 2)):
            wedding = {"action": "marry", "person": "pat", "spouse": "robin", "at": {"year": 2026, "month": month}}
            with self.subTest(month=month):
                self.assertEqual(len(self.refused(spec | {"events": [*spec["events"], wedding]})), refusals)

    def test_a_spouses_home_from_before_the_run_counts(self):
        # Robin sold their own home in 2024: that counts for Pat's Home Buyers' Plan, but not for Pat's FHSA.
        spec = self.couple(True)
        spec["people"][1]["accounts"].append(account("tfsa", canada={"last_lived_in_own_home": 2024}))
        self.assertEqual([one.path for one in self.refused(spec)], ["events[0]"])
        self.assertEqual(self.income(spec), (60000, 0))


class TestTheValidator(unittest.TestCase):
    def found(self, spec) -> dict:
        return {finding.code: finding for finding in validate_spec(spec)}

    def test_a_household_that_qualifies_is_accepted(self):
        spec = saver(
            OLD_FHSA,
            account("rrsp", balance=70000),
            events=[qualifying(4), hbp(4, 60000), buy(first_time_buyer=True)],
        )
        self.assertEqual(codes(spec) - {"zero_growth", "country_data_partial"}, set())

    def test_an_fhsa_needs_its_history(self):
        spec = saver(account("fhsa", balance=5000))
        self.assertEqual(self.found(spec)["fhsa_history_not_given"].path, "people[0].accounts[1]")

    def test_an_owner_cannot_open_an_fhsa(self):
        spec = saver(FHSA, housing=[house("house", 500000, 300000)])
        self.assertIn("lived in a home", self.found(spec)["fhsa_cannot_open"].message)
        young = saver(FHSA, birth="2009-06")
        self.assertIn("under 18", self.found(young)["fhsa_cannot_open"].message)
        sold = account("fhsa", canada={"last_lived_in_own_home": 2022})
        self.assertIn("fhsa_cannot_open", codes(saver(sold)))
        sold["canada"]["last_lived_in_own_home"] = 2021
        self.assertNotIn("fhsa_cannot_open", codes(saver(sold)))

    def test_a_withdrawal_that_does_not_qualify(self):
        code = "first_home_withdrawal_not_qualifying"
        rrsp = account("rrsp", balance=70000)
        self.assertNotIn(code, codes(saver(rrsp, events=[hbp(4, 1000), buy()])))
        self.assertIn("no buy_home event", self.found(saver(rrsp, events=[hbp(4, 1000)]))[code].message)
        self.assertIn("not bought in time", self.found(saver(rrsp, events=[hbp(7, 1000), buy()]))[code].message)
        owner = saver(rrsp, events=[hbp(4, 1000), buy()], housing=[house("house", 500000, 300000)])
        self.assertIn("lived in an owned home", self.found(owner)[code].message)

    def test_contributions_above_the_limits_have_their_own_field(self):
        # Three years of 8,000 at most from 2023 to 2025.
        for contributed, warned in ((24000, False), (24001, True)):
            old = account("fhsa", balance=30000, opening_room=0, canada={"opened": 2023, "contributed": contributed})
            with self.subTest(contributed=contributed):
                self.assertEqual("fhsa_contributed_above_limits" in codes(saver(old)), warned)

    def test_the_warnings(self):
        rrsp = account("rrsp", balance=70000)
        self.assertIn("first_home_money_after_closing", codes(saver(rrsp, events=[buy(), hbp(6, 1000)])))
        self.assertNotIn("first_home_money_after_closing", codes(saver(rrsp, events=[hbp(4, 1000), buy()])))
        late, early = hbp(5, 1000), hbp(5, 1000)
        late["at"]["day"] = 9
        self.assertIn("first_home_money_after_closing", codes(saver(rrsp, events=[late, buy()])))
        dated = buy()
        dated["at"]["day"] = 9
        self.assertNotIn("first_home_money_after_closing", codes(saver(rrsp, events=[dated, early])))
        self.assertIn("hbp_limit_exceeded", codes(saver(rrsp, events=[hbp(4, 60001), buy()])))
        self.assertIn(
            "first_time_buyer_not_given", codes(saver(rrsp, events=[hbp(4, 1000), buy(first_time_buyer=None)]))
        )
        first = buy(first_time_buyer=True)
        owner = saver(events=[first], housing=[house("house", 500000, 300000)])
        self.assertIn("first_time_buyer_contradicted", codes(owner))

    def test_an_heir_abroad_needs_cross_border(self):
        # Robin, who may inherit Pat's FHSA, lives in the United States: Canada's tax on what a non-resident receives is not
        # filled in.
        spec = household(OLD_FHSA, married=False)
        spec["people"][1]["residency"] = [{"country": "US", "state": "NY"}]
        self.assertIn("cross_border", incomplete(validate_spec(spec)))
        spec["people"][0]["accounts"].pop()
        self.assertNotIn("cross_border", incomplete(validate_spec(spec)))

    def test_a_field_on_the_wrong_account(self):
        for kind, block in (
            ("rrsp", {"opened": 2024}),
            ("fhsa", {"hbp_balance": 1000, "hbp_first_withdrawal": 2024}),
            ("fhsa", {"contributed": 1000}),
            ("rrsp", {"hbp_balance": 1000}),
        ):
            with self.subTest(kind=kind, block=block):
                self.assertIn("first_home_field_misplaced", codes(saver(account(kind, canada=block))))

    def test_an_event_names_the_right_accounts(self):
        event = {"action": "fhsa_transfer", "person": "pat", "at": {"year": 2026}, "account": "rrsp", "to": "rrsp"}
        self.assertIn("unknown_reference", codes(saver(account("rrsp"), FHSA, events=[event])))
        event["to"] = "fhsa"
        self.assertNotIn("unknown_reference", codes(saver(account("rrsp"), FHSA, events=[event])))
        event = qualifying(4) | {"account": "bank"}
        self.assertIn("unknown_reference", codes(saver(FHSA, events=[event])))


if __name__ == "__main__":
    unittest.main()
