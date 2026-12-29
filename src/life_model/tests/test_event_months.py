# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The month of a ``die`` event and of a public pension claim: the event happens in it, not in the person's birth month."""

import unittest

from life_model import api
from life_model.spec import spec_from_model, validate_spec
from life_model.spec.live import apply_event


def _household(*events, end=2029, **alex):
    """Alex (born 15 March 1959, $120,000 a year, $2,000 a month at full retirement age) and Blake, in Florida."""
    return {
        "spec_version": 2,
        "meta": {"name": "event months", "start_year": 2026, "end_year": end, "default_state": "FL"},
        "economy": {"inflation_pct": 0, "wage_growth_pct": 0},
        "people": [
            {
                "id": "alex",
                "name": "Alex",
                "age": 66,
                "birth": "1959-03",
                "birth_day": 15,
                "retirement_age": 75,
                "spending": {"amount_annual": 40_000},
                "jobs": [{"company": "Company", "salary_annual": 120_000, "raise_pct": 0}],
                "public_pensions": [{"program": "social_security", "claim_age": 70, "pia_override_monthly": 2_000}],
                "accounts": [{"kind": "bank", "id": "bank", "balance": 200_000, "interest_pct": 0}],
                **alex,
            },
            {
                "id": "blake",
                "name": "Blake",
                "age": 60,
                "birth": "1965-06",
                "retirement_age": 55,
                "spending": {"amount_annual": 0},
                "accounts": [{"kind": "bank", "balance": 1_000, "interest_pct": 0}],
            },
        ],
        "relationships": {"marriages": [{"spouses": ["alex", "blake"]}]},
        "events": list(events),
    }


def _die(at):
    return {"id": "death", "action": "die", "person": "alex", "at": at}


def _claim(at):
    return {"id": "claim", "action": "claim_social_security", "person": "alex", "at": at}


def _months(result, kind):
    events = result.events
    return [(int(e.year), int(e.month)) for e in events[events.kind == kind].itertuples()]


def _alex(model):
    return next(person for person in model.agents if getattr(person, "name", None) == "Alex")


class TestMonthOfADeath(unittest.TestCase):
    def test_the_death_is_in_the_month_of_the_event(self):
        cases = [
            ({"year": 2027, "month": 11}, (2027, 11)),  # after the birthday
            ({"year": 2027, "month": 1}, (2027, 1)),  # before it, at 67
            ({"year": 2026, "month": 2}, (2026, 2)),
            ({"age": 68, "month": 10}, (2027, 10)),
            ({"age": 68}, (2027, 3)),
            ({"year": 2027}, (2027, 3)),
            ({"year": 2026}, (2026, 3)),
        ]
        for at, expected in cases:
            with self.subTest(at=at):
                self.assertEqual(_months(api.build(_household(_die(at))).run(), "died"), [expected])

    def test_wages_stop_after_that_month(self):
        # $10,000 a month, January through November.
        returns = api.build(_household(_die({"year": 2027, "month": 11}))).run().tax_returns
        wages = [record.wages for (year, _), record in returns.items() if year == 2027]
        self.assertAlmostEqual(sum(wages), 110_000, places=2)

    def test_a_death_without_a_month_before_the_simulation_starts_is_in_its_first_month(self):
        spec = _household(_die({"year": 2026}))
        spec["meta"].update(start="2026-06")
        spec["people"][0]["age"], spec["people"][1]["age"] = 67, 61
        self.assertEqual(_months(api.build(spec).run(), "died"), [(2026, 6)])

    def test_an_event_timed_by_the_death_follows_its_month(self):
        for at, expected in (({"year": 2027, "month": 11}, (2027, 11)), ({"year": 2027}, (2027, 3))):
            with self.subTest(at=at):
                funeral = {
                    "action": "one_time_expense",
                    "person": "blake",
                    "at": {"relative": {"after": "death"}},
                    "amount": 9_000,
                }
                model = api.build(_household(_die(at), funeral))
                model.run()
                paid = [(e.year, e.month) for e in model.ledger if e.kind == "spending" and e.sink == "one time"]
                self.assertEqual(paid, [expected])

    def test_a_death_timed_by_another_event_takes_its_month(self):
        gift = {
            "id": "trip",
            "action": "one_time_expense",
            "person": "blake",
            "at": {"year": 2026, "month": 9},
            "amount": 100,
        }
        death = _die({"relative": {"after": "trip", "years": 1}})
        self.assertEqual(_months(api.build(_household(gift, death)).run(), "died"), [(2027, 9)])

    def test_a_household_written_back_in_mid_run_keeps_the_month(self):
        model = api.build(_household(_die({"year": 2027, "month": 11})))
        for _ in range(14):
            model.step()  # through February 2027
        self.assertEqual(_months(api.build(spec_from_model(model)).run(), "died"), [(2027, 11)])


class TestMonthOfAClaim(unittest.TestCase):
    def test_the_benefit_starts_in_the_month_of_the_event(self):
        # Full retirement age is 66 and 10 months for 1959; every case is after it and before 70.
        cases = [
            ({"year": 2028, "month": 11}, (2028, 11)),
            ({"year": 2028, "month": 1}, (2028, 1)),
            ({"age": 68, "month": 12}, (2027, 12)),
            ({"age": 69}, (2028, 3)),
            ({"year": 2028}, (2028, 3)),
        ]
        for action in (
            {"action": "claim_social_security"},
            {"action": "claim_public_pension", "program": "social_security"},
        ):
            for at, expected in cases:
                with self.subTest(at=at, **action):
                    model = api.build(_household({**_claim(at), **action}))
                    model.run()
                    self.assertEqual(_alex(model).social_security.claim_period, expected)

    def test_the_claiming_age_is_checked_to_the_month(self):
        # Alex, born in March 1965 here, is 61 and 11 months in February 2027.
        for month, found in ((2, ["ss_claim_too_early"]), (3, []), (4, [])):
            with self.subTest(month=month):
                spec = _household(_claim({"year": 2027, "month": month}), birth="1965-03", age=60)
                findings = [f for f in validate_spec(spec) if f.code == "ss_claim_too_early"]
                self.assertEqual([f.code for f in findings], found)
                if found:
                    self.assertIn("61 and 11 months", findings[0].message)

    def test_a_claim_applied_to_a_running_model_starts_that_month(self):
        model = api.build(_household())
        for _ in range(21):
            model.step()
        apply_event(model, {"person": "alex", "action": "claim_social_security"})
        self.assertEqual(_alex(model).social_security.claim_period, (2027, 10))


if __name__ == "__main__":
    unittest.main()
