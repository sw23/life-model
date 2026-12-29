# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A widow(er)'s Social Security benefit (42 U.S.C. 402(e)-(f), 402(q); 20 CFR 404.335, 404.338, 404.410).

Expected amounts are worked by hand from the deceased's primary insurance amount (PIA): $3,000 at full retirement age
(FRA), prices and wages constant unless a test says otherwise, and cut down to the dime. The survivor's own PIA is $900.
"""

import unittest

from life_model import api
from life_model.countries.us.agents.social_security import SocialSecurity
from life_model.countries.us.social_security import US_SOCIAL_SECURITY
from life_model.model import LifeModel
from life_model.people.family import Family
from life_model.people.person import Person, Spending
from life_model.spec.extract import spec_from_model

START = 2026


def _person(pid, birth, claim_age, *, pia, job=None, **pension):
    year, month = map(int, birth.split("-"))
    person = {
        "id": pid,
        "name": {"a": "Alex", "b": "Blake", "c": "Casey"}[pid],
        "birth": birth,
        "birth_day": 15,
        "age": START - year - (month > 1),
        "retirement_age": 75,
        "spending": {"amount_annual": 0},
        "accounts": [{"kind": "bank", "company": "Bank", "balance": 1_000_000, "primary": True}],
        "public_pensions": [
            {
                "program": "social_security",
                "claim_age": claim_age,
                "fra_from_birth_year": True,
                "pia_override_monthly": pia,
                **pension,
            }
        ],
    }
    if job is not None:
        person["jobs"] = [{"company": "Company", "salary_annual": job}]
    return person


def _run(people, end_year, *events, inflation=0):
    """The run, and each person's Social Security payments by ``(id, year, month)``."""
    model = api.build(
        {
            "spec_version": 2,
            "meta": {
                "name": "survivor",
                "as_of": f"{START}-01",
                "start_year": START,
                "end_year": end_year,
                "default_state": "FL",
            },
            "economy": {"mode": "fixed", "inflation_pct": inflation, "wage_growth_pct": 0},
            "people": people,
            "relationships": {"marriages": [{"spouses": ["a", "b"]}]},
            "events": list(events),
        },
        collect="month",
    )
    ledger = model.run().ledger
    paid = ledger[ledger["kind"].astype(str) == "benefit"]
    checks = {}
    for year, month, amount, name in zip(paid["year"], paid["month"], paid["amount"], paid["to_name"]):
        checks[name[0].lower(), year, month] = round(amount, 2)
    return model, checks


def _death(year, month):
    return {"action": "die", "person": "a", "at": {"year": year, "month": month}}


def _first(checks, pid):
    return min(key for key in checks if key[0] == pid)[1:]


class TestAmount(unittest.TestCase):
    """What the survivor is paid, by when the deceased claimed and when the survivor starts."""

    def _survivor(self, a_birth, a_claim, death, at, b_birth="1957-03", b_claim=69, b_survivor=None, **options):
        own = {} if b_survivor is None else {"survivor_claim_age": b_survivor}
        people = [_person("a", a_birth, a_claim, pia=3000), _person("b", b_birth, b_claim, pia=900, **own)]
        return _run(people, at[0], _death(*death), **options)[1][("b", *at)]

    def test_a_death_before_claiming_pays_the_pia_not_the_planned_claim(self):
        # Died at 66, before the FRA of 67: no credits for the claim planned at 70.
        self.assertEqual(self._survivor("1961-03", 70, (2027, 3), (2028, 6)), 3000)
        # Died at 63, before the claim planned at 64: no early reduction either.
        self.assertEqual(self._survivor("1963-03", 64, (2026, 3), (2028, 6)), 3000)

    def test_a_death_before_claiming_past_fra_keeps_the_credits_earned_to_the_death(self):
        # FRA 66 and 6 months in November 2023; 30 months to May 2026 at 2/3% are 20%.
        self.assertEqual(self._survivor("1957-05", 70, (2026, 5), (2026, 8)), 3600)

    def test_the_benefit_gets_every_cola(self):
        # PIA 3,000 with 3% a year, down to the dime each time: 3,182.70, 3,376.40, 3,581.90; 20% of credits.
        for year, expected in ((2028, 3819.2), (2030, 4051.6), (2032, 4298.2)):
            self.assertEqual(self._survivor("1957-05", 69, (2027, 5), (year, 6), inflation=3), expected)

    def test_an_early_claim_leaves_at_least_the_limit(self):
        # Claimed 58 months early: 70.83% of the PIA, 2,125. The survivor gets 82.5% of the PIA.
        self.assertEqual(self._survivor("1963-11", 62 + 2 / 12, (2033, 11), (2034, 6)), 2475)
        # Claimed 12 months early: 93.33% of the PIA, over 82.5%.
        self.assertEqual(self._survivor("1962-05", 66, (2028, 11), (2029, 6)), 2800)

    def test_a_survivor_under_full_retirement_age_is_reduced(self):
        # Born July 1963, survivor FRA 67, starting at 63: 48 of 84 months x 28.5% off 3,600.
        self.assertEqual(self._survivor("1957-05", 69, (2026, 5), (2027, 1), "1963-07", 63, b_survivor=63), 3013.7)

    def test_the_limit_caps_the_reduced_benefit(self):
        # Starting 12 of 84 months early, 95.93% of the PIA, is still over the limit of 82.5%.
        self.assertEqual(self._survivor("1963-11", 62 + 2 / 12, (2033, 11), (2034, 6), "1967-12", 70), 2475)


class TestStart(unittest.TestCase):
    """When the survivor's benefit starts: without their own claim, from 60."""

    def test_it_does_not_wait_for_the_survivors_own_claim(self):
        people = [_person("a", "1957-02", 69, pia=3000), _person("b", "1960-06", 70, pia=900)]
        _, checks = _run(people, 2031, _death(2027, 2))
        # Survivor FRA (66 and 8 months) is February 2027. The deceased is paid for the month of death.
        self.assertEqual(max(key for key in checks if key[0] == "a")[1:], (2027, 2))
        self.assertEqual(_first(checks, "b"), (2027, 3))
        self.assertEqual(checks["b", 2027, 3], 3600)
        self.assertEqual(checks["b", 2031, 1], 3600)  # the own benefit from 70 is smaller

    def test_it_starts_at_60_for_a_younger_survivor(self):
        people = [_person("a", "1961-03", 70, pia=3000), _person("b", "1968-04", 70, pia=900)]
        _, checks = _run(people, 2028, _death(2026, 6))
        self.assertEqual(_first(checks, "b"), (2028, 4))
        self.assertEqual(checks["b", 2028, 4], 2145)  # the whole 28.5% off 3,000

    def test_a_survivor_claim_age_puts_it_off(self):
        people = [
            _person("a", "1961-03", 70, pia=3000),
            _person("b", "1963-07", 70, pia=900, survivor_claim_age=67),
        ]
        _, checks = _run(people, 2030, _death(2026, 6))
        self.assertEqual(_first(checks, "b"), (2030, 7))
        self.assertEqual(checks["b", 2030, 7], 3000)

    def test_a_larger_own_benefit_takes_over(self):
        people = [_person("a", "1961-03", 70, pia=1200), _person("b", "1960-02", 70, pia=2000)]
        _, checks = _run(people, 2030, _death(2027, 3))
        self.assertEqual(checks["b", 2030, 1], 1200)
        self.assertEqual(checks["b", 2030, 2], 2480)  # 36 months of credits: 24%

    def test_an_own_claim_before_the_death_is_topped_up_from_the_month_after(self):
        people = [_person("a", "1957-05", 69, pia=3000), _person("b", "1957-03", 69, pia=900)]
        _, checks = _run(people, 2027, _death(2027, 5))
        self.assertLess(checks["b", 2027, 5], 1100)
        self.assertEqual(checks["b", 2027, 6], 3600)

    def test_a_survivor_claim_age_under_60_is_refused(self):
        model = LifeModel(start_year=START, end_year=START + 1, seed=1)
        person = Person(Family(model), "Blake", 58, 67, Spending(model, base_annual=1))
        with self.assertRaisesRegex(ValueError, "60"):
            SocialSecurity(person, claim_age=67, survivor_claim_age=59)

    def test_the_spec_field_survives_a_round_trip(self):
        people = [_person("a", "1961-03", 70, pia=3000), _person("b", "1963-07", 70, pia=900, survivor_claim_age=66)]
        model, _ = _run(people, START)
        entries = {p.id: p.public_pensions[0].survivor_claim_age for p in spec_from_model(model).people}
        self.assertEqual(entries, {"a": None, "b": 66})


class TestRemarriage(unittest.TestCase):
    """Remarrying before 60 ends the entitlement while that marriage lasts (20 CFR 404.335(e))."""

    def _checks(self, wedding):
        people = [
            _person("a", "1961-03", 70, pia=3000),
            _person("b", "1967-07", 70, pia=900),
            _person("c", "1967-07", 70, pia=900),
        ]
        marry = {"action": "marry", "person": "b", "spouse": "c", "at": wedding}
        return _run(people, 2029, _death(2026, 6), marry)[1]

    def test_before_60(self):
        self.assertFalse([key for key in self._checks({"year": 2027, "month": 3}) if key[0] == "b"])

    def test_after_60(self):
        checks = self._checks({"year": 2028, "month": 3})
        self.assertEqual(_first(checks, "b"), (2027, 7))
        self.assertEqual(checks["b", 2029, 12], 2145)


class TestEarningsTest(unittest.TestCase):
    """The earnings test applies to a survivor's benefit, by the age for the person's own benefit (20 CFR 404.430)."""

    def test_pay_withholds_the_benefit_and_gives_the_months_back_at_fra(self):
        people = [
            _person("a", "1961-03", 70, pia=3000),
            _person("b", "1964-07", 70, pia=900, job=200_000, earnings_test=True),
        ]
        _, checks = _run(people, 2031, _death(2026, 6))
        # Entitled from July 2026, 60 of 84 months early. The pay is far over the exempt amount, so each year's checks are
        # due back from the next year's: 6 in 2027, 12 a year in 2028 to 2030, and 6 of 2031 before FRA in July.
        self.assertFalse([key for key in checks if key[:2] == ("b", 2028)])
        # From FRA those 48 months no longer count as early, which leaves 12 of 84: 3,000 x (1 - 28.5% x 12 / 84).
        self.assertEqual(checks["b", 2031, 12], 2877.8)

    def test_withheld_survivor_months_do_not_raise_the_own_benefit(self):
        people = [
            _person("a", "1961-03", 70, pia=100),
            _person("b", "1964-07", 65, pia=2000, job=200_000, earnings_test=True),
        ]
        model, _ = _run(people, 2028, _death(2026, 6))
        own = next(iter(model.agents_by_type[SocialSecurity]))
        self.assertEqual(own.months_withheld, 0)  # the own claim starts in 2029


class TestProgram(unittest.TestCase):
    def test_the_program_reports_the_amount_at_the_survivors_full_retirement_age(self):
        model = LifeModel(start_year=2026, end_year=2027, seed=1)
        person = Person(Family(model), "Alex", 66, 66, Spending(model, base_annual=1), birth="1960-01")
        late = SocialSecurity(person, claim_age=70, pia_override_monthly=3000)
        self.assertEqual(US_SOCIAL_SECURITY.survivor(late), 3000)  # not claimed yet, and under FRA
        early = SocialSecurity(person, claim_age=62, pia_override_monthly=3000)
        self.assertEqual(US_SOCIAL_SECURITY.survivor(early), 2475)


if __name__ == "__main__":
    unittest.main()
