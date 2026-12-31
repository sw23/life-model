# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian registered accounts: RRSP and spousal RRSP, RRIF and TFSA (``countries/ca/accounts.py``).

Every expected amount is worked by hand in the test's comment from the packaged table and the CRA's rules.
"""

import unittest
from types import SimpleNamespace

import yaml

from ..account.registered import RegisteredAccount
from ..account.rules import RoomState
from ..api import build
from ..countries.ca.accounts import TFSARoom, rrsp_deduction
from ..countries.ca.spousal import attributable
from ..ledger import FlowKind
from ..model import EventKind
from ..spec.validate import validate_spec
from .test_ca_payroll import employee, returned, run

BANK = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 100000, "interest_pct": 0}


def account(kind: str, **fields) -> dict:
    return {"kind": kind, "country": "CA", "id": kind, "balance": 0, "growth_pct": 0, **fields}


def retiree(birth_year: int, *accounts, end: int = 2026, **extra) -> dict:
    """A retired Ontario resident with ``accounts`` and a bank."""
    spec = employee(
        jobs=[], accounts=[BANK, *accounts], birth=f"{birth_year}-06", age=2025 - birth_year, retirement_age=60
    )
    spec["meta"]["end_year"] = end
    spec["meta"]["accepted_warnings"] += ["opening_room_not_given"]
    return {**spec, **extra}


def built(model, key: str):
    return model.household.items[key]


def draw(plan, net: float) -> float:
    """Withdraw what leaves ``net`` after the withholding, into the owner's bank."""
    paid = plan.pay_out(net)
    plan.person.receive_cash(paid, kind=FlowKind.WITHDRAWAL, from_account=plan, cause="a withdrawal")
    return paid


class TestTheDeduction(unittest.TestCase):
    def test_it_is_limited_by_the_room_and_carries_what_is_left(self):
        for available, accrued, contributed, expected in (
            (10000, 4000, 3000, 3000),  # within the room
            (10000, 4000, 12000, 10000),  # 2,000 waits
            (-1000, 4000, 0, 4000),  # 5,000 waiting from before, 4,000 of new room
            (-3000, 0, 1000, 0),  # no room at all
            (3000, 4000, 0, 1000),  # 1,000 waiting from before is deducted, 3,000 of room is left
            (0, 0, 0, 0),
        ):
            with self.subTest(available=available, accrued=accrued, contributed=contributed):
                state = RoomState(2026, available=available, accrued=accrued, contributed=contributed)
                self.assertEqual(rrsp_deduction(state), expected)


class TestTheRRSP(unittest.TestCase):
    def saver(self, salary: float = 80000, rrsp: dict | None = None, **job) -> dict:
        jobs = [{"id": "job", "company": "Example Analytics", "salary_annual": salary, **job}]
        spec = employee(
            jobs=jobs,
            accounts=[BANK, account("rrsp", opening_room=10000, **(rrsp or {}))],
            contribution_plans=[{"account": "rrsp", "amount_annual": 6000}],
        )
        spec["meta"]["end_year"] = 2027
        return spec

    def room(self, model, year: int = 2027):
        return model.household.people["pat"].profile("CA").rooms["rrsp"]

    def test_a_contribution_is_deducted_and_the_rest_carries_forward(self):
        model, result = run(self.saver())
        self.assertAlmostEqual(returned(result, model, "pat", 2026).detail.lines["T1:20800"], 6000, places=6)
        # 10,000 - 6,000 left, and 18% of 80,000.
        self.assertAlmostEqual(self.room(model).available, 18400, places=6)
        self.assertAlmostEqual(built(model, "rrsp").balance, 12000, places=6)

    def test_the_pension_adjustment_reduces_the_next_years_room(self):
        model, _ = run(self.saver(canada={"pension_adjustment": 5000}))
        self.assertAlmostEqual(self.room(model).available, 13400, places=6)

    def test_the_dollar_limit(self):
        # 18% of 300,000 is 54,000; the 2027 limit is 35,390.
        model, _ = run(self.saver(salary=300000))
        self.assertAlmostEqual(self.room(model).available, 4000 + 35390, places=6)

    def test_room_accrues_without_an_account(self):
        spec = employee()
        spec["meta"]["end_year"] = 2027
        model, _ = run(spec)
        self.assertAlmostEqual(self.room(model).available, 14400, places=6)

    def test_an_over_contribution_is_taxed_each_month(self):
        # 3,000 over at the start, 1,000 above the allowance for 12 months: 12 x 10.
        model, result = run(retiree(1980, account("rrsp", balance=3000, opening_room=-3000)))
        tax = returned(result, model, "pat", 2026)
        self.assertAlmostEqual(tax.detail.lines["T1-OVP"], 120, places=6)
        self.assertAlmostEqual(tax.other_taxes, 120, places=6)
        self.assertAlmostEqual(tax.total, 120, places=6)

    def test_a_missing_opening_room_is_named(self):
        spec = self.saver()
        del spec["people"][0]["accounts"][1]["opening_room"]
        (finding,) = [f for f in validate_spec(spec) if f.code == "opening_room_not_given"]
        self.assertEqual(finding.path, "people[0].contribution_plans[0]")

    def test_a_withdrawal_is_income_with_tax_withheld(self):
        model = build(yaml.safe_dump(retiree(1980, account("rrsp", balance=50000))), seed=1, checks="strict")
        rrsp = built(model, "rrsp")
        model.step()
        # 4,491 arrives from 4,990 (10%); 16,000 needs 22,857.14 at 30%.
        self.assertAlmostEqual(draw(rrsp, 4491), 4491, places=6)
        self.assertAlmostEqual(rrsp.balance, 50000 - 4990, places=6)
        self.assertAlmostEqual(draw(rrsp, 16000), 16000, places=6)
        self.assertAlmostEqual(rrsp.balance, 45010 - 16000 / 0.7, places=6)
        payments = model.household.people["pat"].profile("CA").payments[2026]
        self.assertAlmostEqual(payments.withheld, 499 + 16000 / 0.7 * 0.3, places=6)
        result = model.run()
        lines = returned(result, model, "pat", 2026).detail.lines
        self.assertAlmostEqual(lines["T1:12900"], 4990 + 16000 / 0.7, places=6)

    def test_a_payment_at_the_edge_of_a_withholding_band(self):
        # 5,000 at 10% leaves 4,500 and 15,000 at 20% leaves 12,000: the last payments of their bands. A cent more is in
        # the next one: 4,500.01 is 5,625.0125 at 20%, 12,000.01 is 17,142.8714 at 30%.
        for net, gross in ((4500, 5000), (12000, 15000), (4500.01, 5625.0125), (12000.01, 17142.8714)):
            with self.subTest(net=net):
                model = build(yaml.safe_dump(retiree(1980, account("rrsp", balance=50000))), seed=1, checks="strict")
                rrsp = built(model, "rrsp")
                self.assertAlmostEqual(draw(rrsp, net), net, places=6)
                self.assertAlmostEqual(50000 - rrsp.balance, gross, places=4)

    def test_spending_at_the_edge_of_a_withholding_band_leaves_no_debt(self):
        # 54,000 a year of spending is 4,500 a month: 5,000 out of the RRSP, 500 withheld.
        spec = retiree(1965, account("rrsp", balance=300000))
        spec["people"][0]["accounts"][0] = {**BANK, "balance": 0}
        spec["people"][0]["spending"] = {"amount_annual": 54000, "growth_pct": 0}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        pat = model.household.people["pat"]
        for month in range(1, 12):
            model.step()
            self.assertAlmostEqual(pat.debt, 0, places=6)
            self.assertAlmostEqual(built(model, "rrsp").balance, 300000 - 5000 * month, places=4)


class TestTheRRIF(unittest.TestCase):
    def test_the_minimum_by_the_age_on_january_1(self):
        # 70 on January 1, 2026: 1/20 of 100,000. 71 on January 1, 2027: 5.28% of the 95,000 left.
        model, result = run(retiree(1955, account("rrif", balance=100000), end=2027))
        lines = returned(result, model, "pat", 2026).detail.lines
        self.assertAlmostEqual(lines["T1:11500"], 5000, places=6)
        self.assertNotIn("T1:43700", lines)  # nothing is withheld from the minimum
        self.assertAlmostEqual(returned(result, model, "pat", 2027).detail.lines["T1:11500"], 5016, places=6)

    def test_the_last_factor_goes_on(self):
        model, _ = run(retiree(1925, account("rrif", balance=100000)))
        self.assertAlmostEqual(built(model, "rrif").balance, 80000, places=6)

    def test_an_rrsp_becomes_a_rrif_at_71(self):
        spec = retiree(1955, account("rrsp", balance=100000), end=2027)
        model, _ = run(spec)
        rrif = built(model, "rrsp")
        self.assertEqual(rrif.kind.code, "rrif")
        # No minimum in 2026; 5.28% of 100,000 in 2027.
        self.assertAlmostEqual(rrif.balance, 94720, places=6)

    def test_an_event_converts_earlier_and_the_minimum_starts_the_next_year(self):
        event = {"action": "convert_rrsp_to_rrif", "person": "pat", "at": {"year": 2026, "month": 3}, "account": "rrsp"}
        model, _ = run(retiree(1960, account("rrsp", balance=100000), end=2027, events=[event]))
        # 66 on January 1, 2027: 1/24.
        self.assertAlmostEqual(built(model, "rrsp").balance, 100000 - 100000 / 24, places=6)
        converted = [e for e in model.event_log.list if e.kind is EventKind.ACCOUNT_CONVERTED]
        self.assertEqual(len(converted), 1)

    def test_a_younger_spouses_age_when_elected(self):
        def balance(*elections) -> float:
            spec = retiree(1950, account("rrif", balance=100000))
            pat = spec["people"][0]
            robin = {**pat, "id": "robin", "name": "Robin", "birth": "1960-06", "age": 65}
            robin["accounts"] = [{**BANK, "id": "bank2", "company": "Credit Union"}]
            spec["people"].append(robin)
            spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
            spec["tax_elections"] = list(elections)
            return built(run(spec)[0], "rrif").balance

        # 75 on January 1: 5.82%. Robin is 65 then: 1/25.
        self.assertAlmostEqual(balance(), 94180, places=6)
        self.assertAlmostEqual(balance({"election": "rrif_spouse_age", "person": "pat"}), 96000, places=6)


class TestTheTFSA(unittest.TestCase):
    def test_room_accrues_and_a_withdrawal_comes_back_next_year(self):
        spec = retiree(1980, account("tfsa", balance=20000, opening_room=9000), end=2027)
        spec["people"][0]["contribution_plans"] = [{"account": "tfsa", "amount_annual": 4000, "end": 2026}]
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.step()
        tfsa = built(model, "tfsa")
        self.assertAlmostEqual(draw(tfsa, 5000), 5000, places=6)  # nothing withheld
        result = model.run()
        state = model.household.people["pat"].profile("CA").rooms["tfsa"]
        # 9,000 - 4,000 left, 5,000 restored and 2027's 7,500.
        self.assertAlmostEqual(state.available, 17500, places=6)
        self.assertEqual(returned(result, model, "pat", 2026).total, 0)

    def test_no_room_before_18(self):
        room = TFSARoom()
        model = build(yaml.safe_dump(retiree(1980)), seed=1)
        pat = model.household.people["pat"]
        self.assertEqual(room.annual(pat, 2027), 7500)
        young = SimpleNamespace(
            age_in=lambda year: year - 2009,
            model=pat.model,
            residence_at=pat.residence_at,
            jurisdictions_in_year=pat.jurisdictions_in_year,
        )
        self.assertFalse(room.accrues(young, 2026))
        self.assertTrue(room.accrues(young, 2027))

    def test_an_excess_is_taxed_and_a_withdrawal_cures_it(self):
        # 1,000 over from January; 1,500 is withdrawn in April, whose highest excess is still 1,000: four months of 10.
        spec = retiree(1980, account("tfsa", balance=20000, opening_room=-1000), end=2027)
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        for _ in range(3):
            model.step()
        draw(built(model, "tfsa"), 1500)
        result = model.run()
        self.assertAlmostEqual(returned(result, model, "pat", 2026).detail.lines["RC243"], 40, places=6)
        # 2027: the room is 500 (what was withdrawn above the excess) and 7,500.
        self.assertAlmostEqual(model.household.people["pat"].profile("CA").rooms["tfsa"].available, 8000, places=6)

    def test_a_recontribution_in_the_same_year_is_an_excess(self):
        spec = retiree(1980, account("tfsa", balance=20000, opening_room=0))
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.step()
        tfsa = built(model, "tfsa")
        draw(tfsa, 5000)
        tfsa.contribute(5000, explicit=True)
        self.assertEqual(tfsa.excess_contributions(), 5000)


class TestASpousalRRSP(unittest.TestCase):
    def test_the_pool_of_form_t2205(self):
        # Guide T4040: 2,000 + 2,000 + 1,000 contributed, nothing attributed before.
        self.assertEqual(attributable({2023: 2000, 2024: 2000, 2025: 1000}, {}, 2025), 5000)
        # Form T2205's example: the 5,000 of 2024 used the 3,000 of 2022 and 2,000 of 2023, so 6,000 is left.
        self.assertEqual(attributable({2022: 3000, 2023: 8000}, {2024: 5000}, 2025), 6000)
        self.assertEqual(attributable({2022: 3000, 2023: 8000}, {2024: 5000}, 2026), 0)

    def couple(self, end: int = 2026):
        spec = retiree(1970, account("rrsp", opening_room=20000), end=end)
        pat = spec["people"][0]
        robin = {**pat, "id": "robin", "name": "Robin"}
        robin["accounts"] = [{**BANK, "id": "bank2", "company": "Credit Union"}]
        spec["people"].append(robin)
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        pat, robin = (model.household.people[who] for who in ("pat", "robin"))
        return model, pat, robin, RegisteredAccount(robin, "spousal_rrsp", country="CA", balance=10000, growth_pct=0)

    def test_the_contributor_uses_their_room_and_reports_the_withdrawal(self):
        model, pat, robin, plan = self.couple(end=2027)
        model.step()
        plan.contribute(6000, contributor=pat)
        with self.assertRaisesRegex(ValueError, "only the owner may contribute"):
            built(model, "rrsp").contribute(1, contributor=robin)
        for _ in range(12):
            model.step()
        self.assertEqual(model.year, 2027)
        draw(plan, 6400)  # 8,000 less 20%
        result = model.run()
        first = returned(result, model, "pat", 2026).detail.lines
        self.assertAlmostEqual(first["T1:20800"], 6000, places=6)
        # Of the 8,000, Pat reports the 6,000 contributed the year before and Robin the rest.
        self.assertAlmostEqual(returned(result, model, "pat", 2027).detail.lines["T1:12900"], 6000, places=6)
        self.assertAlmostEqual(returned(result, model, "robin", 2027).detail.lines["T1:12900"], 2000, places=6)
        self.assertEqual(pat.profile("CA").attributed, {2027: 6000})

    def test_two_withdrawals_in_a_year_share_the_pool(self):
        model, pat, _, plan = self.couple()
        model.step()
        plan.contribute(6000, contributor=pat)
        draw(plan, 3600)  # 4,000 less 10%
        draw(plan, 3600)  # 4,000 less 10%
        result = model.run()
        self.assertAlmostEqual(returned(result, model, "pat", 2026).detail.lines["T1:12900"], 6000, places=6)
        self.assertAlmostEqual(returned(result, model, "robin", 2026).detail.lines["T1:12900"], 2000, places=6)

    def test_a_rrifs_minimum_stays_the_owners(self):
        from ..countries.ca.accounts import convert

        model, pat, _, plan = self.couple(end=2027)
        model.step()
        plan.contribute(6000, contributor=pat)
        convert(plan, "rrif")
        for _ in range(12):
            model.step()
        self.assertEqual((model.year, model.month), (2027, 2))
        # 2027's minimum: 56 on January 1, 16,000 / 34 = 470.59; January paid a twelfth. A 3,000 withdrawal pays the
        # rest of it, and Pat reports what is above, which alone has 10% withheld.
        minimum = 16000 / 34
        above = 3000 - minimum * 11 / 12
        draw(plan, 3000 - 0.1 * above)
        model.run()
        self.assertAlmostEqual(pat.profile("CA").attributed[2027], minimum / 12 + 3000 - minimum, places=6)


class TestTheOpeningRoom(unittest.TestCase):
    """``opening_room`` is the owner's, and shared by their accounts of the kind: it can be given on any one of them."""

    def rooms(self, *accounts) -> list[float]:
        model = build(yaml.safe_dump(retiree(1980, *accounts)), seed=1)
        return [built(model, one["id"]).remaining_contribution_room() for one in accounts]

    def findings(self, *accounts, events=()) -> list:
        spec = retiree(1980, *accounts, end=2028, events=list(events))
        return [(f.code, f.level, f.path) for f in validate_spec(spec) if f.code.startswith("opening_room")]

    def test_on_either_account(self):
        for kind in ("tfsa", "rrsp"):
            for first, second in (({"opening_room": 20000}, {}), ({}, {"opening_room": 20000})):
                with self.subTest(kind=kind, first=first):
                    accounts = account(kind, **first) | {"id": "a"}, account(kind, **second) | {"id": "b"}
                    self.assertEqual(self.rooms(*accounts), [20000, 20000])
                    self.assertEqual(self.findings(*accounts), [])

    def test_an_fhsa_beside_the_one_with_the_history(self):
        block = {"opened": 2024, "contributed": 1000}
        old = account("fhsa", balance=1000, canada=block) | {"id": "a"}
        self.assertEqual(self.rooms(old, account("fhsa", opening_room=15000) | {"id": "b"}), [15000, 15000])

    def test_an_rrsp_and_a_spousal_one_share_it(self):
        self.assertEqual(self.rooms(account("rrsp"), account("spousal_rrsp", opening_room=20000)), [20000, 20000])

    def test_each_kind_has_its_own(self):
        self.assertEqual(self.rooms(account("rrsp", opening_room=20000), account("tfsa")), [20000, 7000])

    def test_the_same_figure_twice(self):
        both = account("tfsa", opening_room=20000) | {"id": "a"}, account("tfsa", opening_room=20000) | {"id": "b"}
        self.assertEqual(self.rooms(*both), [20000, 20000])
        self.assertEqual(self.findings(*both), [])

    def test_two_figures_are_refused(self):
        found = self.findings(account("rrsp", opening_room=20000), account("spousal_rrsp", opening_room=5000))
        self.assertEqual(found, [("opening_room_conflict", "error", "people[0].accounts[2].opening_room")])

    def test_a_figure_on_a_later_account_is_not_used(self):
        def opened(name, year):
            new = account("tfsa", opening_room=20000) | {"id": name}
            return {"action": "add_account", "at": {"year": year}, "person": "pat", "account": new}

        late = [("opening_room_not_used", "warning", "events[0].account.opening_room")]
        self.assertEqual(self.findings(account("tfsa"), events=[opened("new", 2027)]), late)
        # The first account of the kind to be opened has the room, whatever the order of the events.
        self.assertEqual(self.findings(events=[opened("second", 2028), opened("first", 2027)]), late)
        self.assertEqual(self.findings(events=[opened("new", 2027)]), [])


if __name__ == "__main__":
    unittest.main()
