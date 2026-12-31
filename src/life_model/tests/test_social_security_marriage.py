# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Social Security's spousal benefit after a wedding (42 U.S.C. 402(b)-(c), (k)(3), (q); 416(b), (f); 20 CFR 404.330,
404.407).

Amounts are worked by hand from the primary insurance amounts (PIAs), with constant prices and wages, and cut down to the
dollar. Alex, Blake and Casey are born on March 15, 1957 unless a test says otherwise: full retirement age (FRA) is 66 and
6 months, in September 2023, and each claims then, so nothing of theirs is reduced or increased for age.
"""

import unittest

from life_model import api
from life_model.countries.us.agents.social_security import SocialSecurity
from life_model.spec import build_model
from life_model.spec.extract import spec_from_model
from life_model.tests.test_survivor_benefits import START, _death, _person, _pin_tables

FRA_1957 = 66.5


def _spec(people, end_year, *events, marriages=()):
    return {
        "spec_version": 2,
        "meta": {
            "name": "wedding",
            "as_of": f"{START}-01",
            "start_year": START,
            "end_year": end_year,
            "default_state": "FL",
        },
        "economy": {"mode": "fixed", "inflation_pct": 0, "wage_growth_pct": 0},
        "people": people,
        "relationships": {"marriages": list(marriages)},
        "events": list(events),
    }


def _built(people, end_year, *events, marriages=()):
    return _pin_tables(api.build(_spec(people, end_year, *events, marriages=marriages), collect="month"))


def _checks(result):
    """Each person's Social Security payments by ``(id, year, month)``."""
    ledger = result.ledger
    paid = ledger[ledger["kind"].astype(str) == "benefit"]
    rows = zip(paid["year"], paid["month"], paid["amount"], paid["to_name"])
    return {
        (name[0].lower(), year, month): round(amount, 2) for year, month, amount, name in rows if isinstance(name, str)
    }


def _paid(people, end_year, *events, marriages=()):
    model = _built(people, end_year, *events, marriages=marriages)
    model.checks = "strict"
    return _checks(model.run())


def _wedding(year, month=1, person="b"):
    return {"action": "marry", "person": person, "spouse": "c", "at": {"year": year, "month": month}}


class TestWidowWhoRemarries(unittest.TestCase):
    """A widow(er) who remarried after 60 has two benefits on others' records. Each is what it adds to their own, and the
    spousal one is paid only as far as it is more than the widow(er)'s (42 U.S.C. 402(k)(3); 20 CFR 404.407(a)-(b))."""

    AB = ({"spouses": ["a", "b"]},)

    def _people(self, late_pia, **casey):
        return [
            _person("a", "1957-03", FRA_1957, pia=late_pia),
            _person("b", "1957-03", FRA_1957, pia=800, spousal_benefit=True),
            _person("c", **{"birth": "1957-03", "claim_age": FRA_1957, "pia": 3000, **casey}),
        ]

    def test_the_larger_widows_benefit_is_all_that_is_paid(self):
        # On Alex's record Blake has 1,200 - 800 = 400 on top of the own 800, then as a widow(er) 2,400 - 800 = 1,600; on
        # Casey's 1,500 - 800 = 700.
        checks = _paid(self._people(2400), 2028, _death(2026, 3), _wedding(2027, 3), marriages=self.AB)
        self.assertEqual(checks["b", 2026, 3], 1200)
        self.assertEqual(checks["b", 2027, 2], 2400)
        self.assertEqual({checks["b", 2027, m] for m in range(3, 13)}, {2400})
        self.assertEqual({checks["b", 2028, m] for m in range(1, 13)}, {2400})

    def test_a_larger_spousal_benefit_is_paid_over_the_widows(self):
        # 1,000 - 800 = 200 against 700: 800 + 200 + (700 - 200). A widow(er) need not wait a year (404.330(a)(3)): the
        # first check after the wedding has it.
        model = _built(self._people(1000), 2028, _death(2026, 3), _wedding(2027, 3), marriages=self.AB)
        result = model.run()
        checks = _checks(result)
        self.assertEqual(checks["b", 2027, 3], 1000)
        self.assertEqual({checks["b", 2027, m] for m in range(4, 13)}, {1500})
        claim = next(c for c in model.agents_by_type[SocialSecurity] if c.person.name == "Blake")
        self.assertEqual((claim.own_benefit(), claim.survivor_floor, claim.spousal_amount()), (800, 1000, 500))
        # The return has what was paid.
        benefits = [r.social_security_gross for (year, _), r in result.tax_returns.items() if year == 2028]
        paid = sum(amount for (_, year, _), amount in checks.items() if year == 2028)
        self.assertAlmostEqual(sum(benefits), paid, places=2)

    def test_the_new_spouses_excess_earnings_take_only_the_spousal_part(self):
        # Casey (FRA 67, July 2030) claims at 63 in July 2026 and earns far over the exempt amount, so every check on
        # Casey's record in 2027 is due back in 2028: of Blake's, 500 for each month from April.
        people = self._people(1000, birth="1963-07", claim_age=63, job=200_000, earnings_test=True)
        checks = _paid(people, 2028, _death(2026, 3), _wedding(2027, 3), marriages=self.AB)
        paid = [checks.get(("b", 2028, m), 0) for m in range(1, 13)]
        self.assertEqual(sum(paid), 12 * 1500 - 9 * 500)


class TestWeddingInTheRun(unittest.TestCase):
    """The spousal benefit starts after a year of marriage and is reduced only for the months from its own start to full
    retirement age (42 U.S.C. 402(q)(1), (6); 416(b), (f)).

    Blake is born June 15, 1961 (FRA 67, June 2028), and claims a PIA of 500 in the first month that is possible, July 2023,
    59 months early: 36 x 5/9% + 23 x 5/12% = 29.58% off, 352. Half of Casey's 3,000 is 1,000 over Blake's PIA."""

    def _people(self, **casey):
        casey = {"birth": "1957-03", "claim_age": FRA_1957, "pia": 3000, **casey}
        return [_person("b", "1961-06", 62, pia=500, spousal_benefit=True), _person("c", **casey)]

    def _blake(self, end_year, *events, people=None, marriages=()):
        checks = _paid(people or self._people(), end_year, *events, marriages=marriages)
        return {key[1:]: amount for key, amount in checks.items() if key[0] == "b"}

    def test_after_full_retirement_age_there_is_no_reduction(self):
        paid = self._blake(2030, _wedding(2029, 1))
        self.assertEqual({paid[2029, m] for m in range(1, 13)}, {352})
        self.assertEqual({paid[2030, m] for m in range(1, 13)}, {1352})

    def test_the_first_month_is_that_of_the_first_anniversary(self):
        paid = self._blake(2030, _wedding(2029, 5))
        self.assertEqual((paid[2030, 4], paid[2030, 5]), (352, 1352))

    def test_before_full_retirement_age_the_months_from_the_anniversary_count(self):
        # June 2027 is 12 months before FRA: 12 x 25/36% = 8.33% off 1,000.
        paid = self._blake(2028, _wedding(2026, 6))
        self.assertEqual((paid[2027, 5], paid[2027, 6], paid[2028, 12]), (352, 352 + 916, 352 + 916))

    def test_a_marriage_from_long_before_the_run_is_reduced_from_the_claims(self):
        # From September 2023, when both had claimed, 57 months: 36 x 25/36% + 21 x 5/12% = 33.75% off 1,000.
        for year in (None, 1990):
            with self.subTest(year=year):
                paid = self._blake(2026, marriages=[{"spouses": ["b", "c"], "year": year}])
                self.assertEqual(paid[2026, 1], 352 + 662)

    def test_a_marriage_dated_shortly_before_the_run(self):
        # Married in 2025, so a year by January 2026, 29 months before FRA: 20.14% off. Married in 2026, by January 2027,
        # 17 months before: 11.81% off.
        paid = self._blake(2026, marriages=[{"spouses": ["b", "c"], "year": 2025}])
        self.assertEqual(paid[2026, 1], 352 + 798)
        paid = self._blake(2027, marriages=[{"spouses": ["b", "c"], "year": 2026}])
        self.assertEqual((paid[2026, 12], paid[2027, 1]), (352, 352 + 881))

    def test_parents_of_a_child_do_not_wait(self):
        # 20 CFR 404.330(a)(2).
        people = self._people()
        people[1]["children"] = [{"name": "Dana", "birth_year": 2028, "birth_month": 11, "cost_override_annual": 0}]
        paid = self._blake(2029, _wedding(2028, 8), people=people)
        self.assertEqual((paid[2028, 10], paid[2028, 11]), (352, 1352))

    def test_a_saved_household_keeps_the_year_of_the_wedding(self):
        model = _built(self._people(), 2032, _wedding(2029, 1))
        while model.year < 2031:
            model.step()
        spec = spec_from_model(model)
        self.assertEqual(spec.relationships.marriages[0].year, 2029)
        again = _pin_tables(build_model(spec))
        checks = _checks(again.run())
        self.assertEqual(checks["b", 2031, 6], 1352)


class TestSavedAroundAWedding(unittest.TestCase):
    """``relationships.marriages[].month`` keeps the month of a wedding in a saved household, so what is left to wait and
    the reduction are the same after loading it."""

    def _saved_at(self, period, *events, people=None, marriages=(), end_year=2030):
        """``(checks of the whole run from period on, those of the household saved at period, its spec, its events)``."""
        people = people or TestWeddingInTheRun()._people
        whole = _checks(_built(people(), end_year, *events, marriages=marriages).run())
        model = _built(people(), end_year, *events, marriages=marriages)
        while (model.year, model.month) < period:
            model.step()
        spec = spec_from_model(model)
        again = _pin_tables(build_model(spec))
        result = again.run()
        left = {key: amount for key, amount in whole.items() if key[1:] >= period}
        return left, _checks(result), spec, [str(e.message) for e in again.event_log.list]

    def test_the_benefit_starts_and_is_reduced_as_in_the_whole_run(self):
        # December 2028: paid from December 2029. November 2026: from November 2027, reduced for the 7 months to FRA.
        for wedding, saves in {
            (2028, 12): [(2029, 1), (2029, 6)],
            (2026, 11): [(2026, 12), (2027, 1), (2027, 12), (2028, 2)],
        }.items():
            for period in saves:
                with self.subTest(wedding=wedding, saved=period):
                    left, again, spec, events = self._saved_at(period, _wedding(*wedding))
                    marriage = spec.relationships.marriages[0]
                    self.assertEqual((marriage.year, marriage.month), wedding)
                    self.assertEqual(again, left)
                    self.assertFalse([message for message in events if "married" in message])

    def test_a_household_saved_twice_keeps_the_month(self):
        _, _, spec, _ = self._saved_at((2029, 3), _wedding(2028, 12))
        self.assertEqual(spec_from_model(build_model(spec)).relationships.marriages[0].month, 12)

    def _widow_saved_at(self, period, **blake):
        """:meth:`_saved_at` for Blake, widowed in March 2026 and remarried in March 2027."""
        blake = {"birth": "1957-03", "claim_age": FRA_1957, "pia": 800, "spousal_benefit": True, **blake}

        def people():
            alex = _person("a", "1957-03", FRA_1957, pia=1000)
            alex["accounts"][0]["primary"] = False  # Blake inherits it
            return [alex, _person("b", **blake), _person("c", "1957-03", FRA_1957, pia=3000)]

        events = _death(2026, 3), _wedding(2027, 3)
        return self._saved_at(period, *events, people=people, marriages=TestWidowWhoRemarries.AB)

    def test_a_remarried_widow_does_not_wait_after_loading(self):
        # 800 and 700 on Casey's record from April 2027 (20 CFR 404.330(a)(3)); the spec does not keep the widow(er)'s
        # benefit that waives the year, so it keeps no date that would start one.
        for period in ((2027, 4), (2027, 12), (2028, 2)):
            with self.subTest(saved=period):
                left, again, spec, _ = self._widow_saved_at(period)
                self.assertEqual(left[("b", *period)], 1500)
                self.assertEqual(again, left)
                marriage = spec.relationships.marriages[0]
                self.assertEqual((marriage.year, marriage.month), (None, None))

    def test_the_date_is_kept_where_the_reduction_goes_by_it(self):
        # Blake (FRA 67, June 2029) claimed at 62: without the date the benefit on Casey's record would be reduced for
        # good for the months since July 2024, not since the wedding.
        _, again, spec, _ = self._widow_saved_at((2027, 4), birth="1962-06", claim_age=62)
        marriage = spec.relationships.marriages[0]
        self.assertEqual((marriage.year, marriage.month), (2027, 3))
        self.assertEqual(again["b", 2028, 3], 1190)

    def test_a_marriage_with_only_a_year_is_saved_with_only_a_year(self):
        model = _built(TestWeddingInTheRun()._people(), 2027, marriages=[{"spouses": ["b", "c"], "year": 2025}])
        marriage = spec_from_model(model).relationships.marriages[0]
        self.assertEqual((marriage.year, marriage.month), (2025, None))
        self.assertNotIn("month", marriage.model_dump(exclude_none=True))

    def test_a_marriage_in_the_first_year_is_logged_only_from_its_first_month(self):
        for month, logged in ((1, 1), (None, 1)):
            with self.subTest(month=month):
                marriage = {"spouses": ["b", "c"], "year": START, "month": month}
                model = _built(TestWeddingInTheRun()._people(), START, marriages=[marriage])
                married = [e for e in model.event_log.list if "married" in str(e.message)]
                self.assertEqual(len(married), logged)

    def test_the_month_is_for_a_wedding_before_the_run(self):
        for year, month in ((START, 2), (START + 1, 3), (None, 3)):
            with self.subTest(year=year, month=month):
                spec = _spec(TestWeddingInTheRun()._people(), 2030, marriages=[_marriage(year, month)])
                found = [f for f in api.validate(spec) if f.path == "relationships.marriages[0].month"]
                self.assertEqual([f.code for f in found], ["marriage_month_after_start" if year else "marriage_month"])


def _marriage(year, month):
    return {"spouses": ["b", "c"], "year": year, "month": month}


class TestAMarriageBefore60(unittest.TestCase):
    """A widow(er)'s benefit is not paid while a marriage made before 60 lasts (42 U.S.C. 402(e)(1)(A), (e)(3); 20 CFR
    404.335(e)(1)). Afterwards it is reduced for the months from the first one of entitlement, or from the month of 60 if
    that is later, to full retirement age (402(q)(6)(A)(iii))."""

    AB = ({"spouses": ["a", "b"]},)

    def _blake(self, birth, end_year, *events, **own):
        people = [
            _person("a", "1957-03", FRA_1957, pia=3000),
            _person("b", birth, 67, **{"pia": 500, **own}),
            _person("c", "1957-03", FRA_1957, pia=1000),
        ]
        paid = _paid(people, end_year, *events, marriages=self.AB)
        return {key[1:]: amount for key, amount in paid.items() if key[0] == "b"}

    def test_the_reduction_starts_when_the_marriage_has_ended(self):
        # Blake is born July 15, 1968 (FRA 67, July 2035), and 60 in July 2028. June 2030 is 61 months before FRA:
        # 61/84 of 28.5% = 20.70% off 3,000.
        casey_dies = {"action": "die", "person": "c", "at": {"year": 2030, "month": 5}}
        paid = self._blake("1968-07", 2030, _death(2026, 2), _wedding(2026, 8), casey_dies)
        self.assertEqual((min(paid), set(paid.values())), ((2030, 6), {2379}))

    def test_it_is_what_a_claim_in_that_month_gives(self):
        paid = self._blake("1968-07", 2030, _death(2026, 2), survivor_claim_age=61 + 11 / 12)
        self.assertEqual((min(paid), set(paid.values())), ((2030, 6), {2379}))

    def test_a_marriage_that_ends_before_60_changes_nothing(self):
        casey_dies = {"action": "die", "person": "c", "at": {"year": 2028, "month": 3}}
        paid = self._blake("1968-07", 2028, _death(2026, 2), _wedding(2026, 8), casey_dies)
        self.assertEqual((min(paid), set(paid.values())), ((2028, 7), {2145}))

    def test_a_wedding_in_the_month_before_60_bars_the_benefit(self):
        # Blake is born April 15, 1967, and 60 in April 2027.
        for month, first in ((2, None), (3, None), (4, (2027, 4))):
            with self.subTest(month=month):
                paid = self._blake("1967-04", 2028, _death(2026, 2), _wedding(2027, month))
                self.assertEqual(min(paid, default=None), first)

    def test_a_birthday_on_the_first_is_60_the_day_before(self):
        # 20 CFR 404.2(c)(4): born April 1, 1967, 60 on March 31, 2027.
        for month, first in ((2, None), (3, (2027, 3))):
            with self.subTest(month=month):
                people = [
                    _person("a", "1957-03", FRA_1957, pia=3000),
                    _person("b", "1967-04", 67, pia=100) | {"birth_day": 1},
                    _person("c", "1957-03", FRA_1957, pia=100),
                ]
                paid = _paid(people, 2028, _death(2026, 2), _wedding(2027, month), marriages=self.AB)
                self.assertEqual(min((key[1:] for key in paid if key[0] == "b"), default=None), first)


if __name__ == "__main__":
    unittest.main()
