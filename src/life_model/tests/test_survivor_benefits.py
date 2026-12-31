# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A widow(er)'s Social Security benefit (42 U.S.C. 402(e)-(f), 402(q); 20 CFR 404.335, 404.338, 404.410).

Expected amounts are worked by hand from the deceased's primary insurance amount (PIA): $3,000 at full retirement age
(FRA), prices and wages constant unless a test says otherwise, and cut down to the dollar. The survivor's own PIA is $900.
"""

import unittest

from life_model import api
from life_model.countries.us.agents.social_security import SocialSecurity, get_avg_wage_index
from life_model.countries.us.social_security import US_SOCIAL_SECURITY
from life_model.model import LifeModel
from life_model.people.family import Family
from life_model.people.person import Person, Spending
from life_model.spec.extract import spec_from_model

START = 2026

#: The Social Security tables the amounts here were worked with: later years are projected at each test's own prices and
#: wages, whatever SSA has published since.
TABLES = {
    "last_avg_wage_index_year": 2024,
    "last_avg_wage_index_increase": 4.84,
    "last_cost_of_living_adj_year": 2025,
    "last_bend_points_year": 2026,
}


def _pin_tables(model):
    model.config.apply_scenario("tables", {"social_security": TABLES})
    model.config.scenario = None  # not a named scenario a spec could ask for
    return model


def _person(pid, birth, claim_age, *, pia=None, job=None, **pension):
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
                **({} if pia is None else {"pia_override_monthly": pia}),
                **pension,
            }
        ],
    }
    if job is not None:
        person["jobs"] = [{"company": "Company", "salary_annual": job}]
    return person


def _run(people, end_year, *events, inflation=0, wages=0):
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
            "economy": {"mode": "fixed", "inflation_pct": inflation, "wage_growth_pct": wages},
            "people": people,
            "relationships": {"marriages": [{"spouses": ["a", "b"]}]},
            "events": list(events),
        },
        collect="month",
    )
    ledger = _pin_tables(model).run().ledger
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
        for year, expected in ((2028, 3819), (2030, 4051), (2032, 4298)):
            self.assertEqual(self._survivor("1957-05", 69, (2027, 5), (year, 6), inflation=3), expected)

    def test_an_early_claim_leaves_at_least_the_limit(self):
        # Claimed 58 months early: 70.83% of the PIA, 2,125. The survivor gets 82.5% of the PIA.
        self.assertEqual(self._survivor("1963-11", 62 + 2 / 12, (2033, 11), (2034, 6)), 2475)
        # Claimed 12 months early: 93.33% of the PIA, over 82.5%.
        self.assertEqual(self._survivor("1962-05", 66, (2028, 11), (2029, 6)), 2800)

    def test_a_survivor_under_full_retirement_age_is_reduced(self):
        # Born July 1963, survivor FRA 67, starting at 63: 48 of 84 months x 28.5% off 3,600: 3,013.71.
        self.assertEqual(self._survivor("1957-05", 69, (2026, 5), (2027, 1), "1963-07", 63, b_survivor=63), 3013)

    def test_the_delayed_credits_are_cut_to_the_dime_before_the_reduction(self):
        # PIA 2,440, FRA 66 and 2 months, claimed at 70: 46 credits of 2/3% are 748.27, cut to 748.20 (20 CFR
        # 404.313(b)(1)): 3,188.20. 48 of 84 months early x 28.5% is 519.22, raised to 519.30: 2,668.90, paid as 2,668.
        people = [_person("a", "1955-02", 70, pia=2440), _person("b", "1963-03", 70, pia=300)]
        checks = _run(people, 2026, _death(2026, 2))[1]
        self.assertEqual(checks["a", 2026, 1], 3188)
        self.assertEqual(checks["b", 2026, 3], 2668)

    def test_the_limit_caps_the_reduced_benefit(self):
        # Starting 12 of 84 months early, 95.93% of the PIA, is still over the limit of 82.5%.
        self.assertEqual(self._survivor("1963-11", 62 + 2 / 12, (2033, 11), (2034, 6), "1967-12", 70), 2475)


class TestDeathBefore62(unittest.TestCase):
    """The benefit on the record of a worker who dies before 62: the year of death stands in for the year of 62
    (42 U.S.C. 414(a)(1), 415(b)(2)-(3); 20 CFR 404.110, 404.115, 404.211, 404.212).

    The worker is born in March 1976 and dies in March 2026. 1998 to 2025 are the 28 years after the one of age 21 and
    before the death: 28 credits are needed, and earnings are averaged over 28 - 5 = 23 years. The survivor, born in March
    1961, starts at 67, past full retirement age, with $500 of their own."""

    def _paid(self, worker, *, death=(2026, 3), at=(2028, 6), survivor="1961-03", **options):
        people = [worker, _person("b", survivor, 67, pia=500, survivor_claim_age=67)]
        return _run(people, at[0], _death(*death), **options)[1].get(("b", *at), 0)

    def _worked_since(self, first):
        return _person("a", "1976-03", 67, earnings_history={year: 60_000 for year in range(first, 2026)})

    def test_fewer_credits_are_enough(self):
        # 8 years, 32 credits. Average indexed monthly earnings (AIME) 1,996 (earnings indexed to 2024), and 2026's bend points of 1,286 and 7,749:
        # 0.9 x 1,286 + 0.32 x 710 = 1,384.60.
        self.assertEqual(self._paid(self._worked_since(2018)), 1384)

    def test_too_few_credits_leave_no_benefit(self):
        self.assertEqual(self._paid(self._worked_since(2020)), 500)  # 24 credits

    def test_the_year_of_death_sets_the_wages_and_the_years(self):
        self.assertEqual(self._paid(self._worked_since(2015)), 1681)  # AIME 2,925: 1,681.80
        self.assertEqual(self._paid(self._worked_since(1998)), 3368)  # AIME 8,705, 23 of 28 years: 3,368.90

    def test_at_least_six_credits_and_two_years(self):
        # Dies at 23: one year after that of 21, so 6 credits, and the average is over 2 years.
        young = _person("a", "2003-03", 67, earnings_history={2024: 60_000, 2025: 60_000})
        # AIME 5,000 (2025 is not indexed past 2024): 0.9 x 1,286 + 0.32 x 3,714 = 2,345.80.
        self.assertEqual(self._paid(young), 2345)
        short = _person("a", "2003-03", 67, earnings_history={2025: 60_000})
        self.assertEqual(self._paid(short), 500)  # 4 credits

    def test_no_credit_for_a_quarter_after_the_one_of_the_death(self):
        # 20 CFR 404.146(b). 6 credits are needed, 4 are from 2025. The pay of 2026 to the death in March is worth four
        # ($1,890 each), but only one quarter has begun: 5. By a death in April it is 6. (A death is in the birth month.)
        for month in (3, 4):
            young = _person("a", f"2003-0{month}", 67, job=60_000, earnings_history={2025: 60_000})
            with self.subTest(month=month):
                self.assertEqual(self._paid(young, death=(2026, month)) > 500, month == 4)

    def test_nor_after_a_death_at_62_or_later(self):
        # 39 credits to 2025 (3 in 2016, at $1,260): the first quarter of 2026 is the 40th. With 38, the second one is.
        for first_year, month in ((4_000, 2), (2_600, 2), (2_600, 4)):
            history = {2016: first_year, **{year: 40_000 for year in range(2017, 2026)}}
            worker = _person("a", f"1963-0{month}", 70, job=60_000, earnings_history=history)
            with self.subTest(first_year=first_year, month=month):
                self.assertEqual(self._paid(worker, death=(2026, month)) > 500, (first_year, month) != (2_600, 2))

    def test_a_statement_benefit_is_not_grown_past_the_death(self):
        for birth in ("1966-03", "1976-03", "1986-03"):
            self.assertEqual(self._paid(_person("a", birth, 67, pia=2500)), 2500)

    def test_a_statement_benefit_grows_with_wages_to_the_death_then_with_prices(self):
        worker = _person("a", "1976-03", 67, pia=2500)
        paid = self._paid(worker, death=(2030, 3), at=(2031, 6), wages=3, inflation=2)
        model, _ = _run([worker, _person("b", "1961-03", 67, pia=500)], 2031, wages=3, inflation=2)
        wages = [get_avg_wage_index(year, model.config, economy=model.economy) for year in (2024, 2028)]
        at_death = int(2500 * wages[1] / wages[0] * 10) / 10
        self.assertEqual(paid, int(at_death * 1.02))

    def test_a_statement_with_its_record_is_scaled_to_the_years_worked(self):
        # The statement assumes work to 67. The benefit on the record itself is known (1,384.60), and the statement's
        # estimate here is the formula's own, so both ways of giving the same worker agree.
        history = {year: 60_000 for year in range(2018, 2026)}
        plain = SocialSecurity(self._worker(), claim_age=67, earnings_history=list(history.items()))
        model = plain.model
        plain._statement_history = list(history.items())
        assumed = plain._formula_pia(plain.get_aime(plain.statement_assumed_history()), 2038)
        today = assumed * get_avg_wage_index(2024, model.config, economy=model.economy)
        today /= get_avg_wage_index(2036, model.config, economy=model.economy)
        worker = _person("a", "1976-03", 67, pia=round(today, 2), earnings_history=history)
        self.assertAlmostEqual(self._paid(worker), 1384.6, delta=1)

    def _worker(self):
        model = _pin_tables(LifeModel(start_year=START, end_year=START + 1, seed=1))
        return Person(Family(model), "Alex", 49, 67, Spending(model, base_annual=1), birth="1976-03")

    def test_a_younger_survivor_gets_the_later_wages_when_they_give_more(self):
        # 42 U.S.C. 402(e)(2)(B): figured as of the year the survivor turns 60 (2032), when wages have outgrown prices.
        worker = self._worked_since(2018)
        flat = self._paid(worker, at=(2039, 6), survivor="1972-03", inflation=2.4, wages=2.4)
        grown = self._paid(worker, at=(2039, 6), survivor="1972-03", inflation=2.4, wages=3.5)
        self.assertGreater(grown, flat * 1.03)

    def test_a_death_after_62_is_figured_as_before(self):
        worker = _person("a", "1963-03", 70, earnings_history={year: 60_000 for year in range(1998, 2026)})
        _, checks = _run([worker, _person("b", "1957-03", 69, pia=500)], 2028, _death(2026, 3))
        alone, _ = _run([worker, _person("b", "1957-03", 69, pia=500)], 2028)
        living = next(a for a in alone.agents_by_type[SocialSecurity] if a.person.name == "Alex")
        self.assertEqual(checks["b", 2028, 6], int(living.primary_insurance_amount(2028)))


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
        people = [_person("a", "1957-05", 69, pia=3000), _person("b", "1957-03", 69, pia=900, spousal_benefit=False)]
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
        _, checks = _run(people, 2032, _death(2026, 6))
        # Entitled from July 2026, 60 of 84 months early. The pay is far over the exempt amount, so each year's checks to
        # the end of 2030, 54 of them, are due back from the next year's.
        self.assertFalse([key for key in checks if key[:2] == ("b", 2028)])
        # In 2031, the year of FRA (July), $1 for $3 over the higher amount takes (100,000 - 67,920) / 3 = 10,693, which is
        # charged to 5 of the 6 checks of 2,389. From FRA the 59 months do not count as early: 3,000 x (1 - 28.5% / 84),
        # 2,989.82.
        self.assertEqual(checks["b", 2032, 12], 2989)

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
