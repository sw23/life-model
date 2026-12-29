# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Delayed retirement credits, insured status, the spouse's benefit beside them and a birth on January 1 (42 U.S.C. 402(a),
(k)(3), (q), (w), 414(a); 20 CFR 404.2(c)(4), 404.110, 404.145, 404.211, 404.313, 404.407).

The expected amounts are worked by hand from each year's published figures, with no price or wage growth after them. The
COLA of 2026 is 3.6%, so a primary insurance amount (PIA) of $3,000 in 2026 is $3,108 from 2027 on.
"""

import unittest

from life_model.countries.us.agents.social_security import SocialSecurity, get_delayed_retirement_credit
from life_model.model import LifeModel
from life_model.people.family import Family
from life_model.people.person import Person, Spending

from .test_retirement_earnings_test import _job, _person, _run


def _years(amount, first, last):
    return dict.fromkeys(range(first, last + 1), amount)


def _claim(birth, claim_age, *, day=15, start=2026, **pension):
    """A claim in a model standing in January of ``start``."""
    model = LifeModel(start_year=start, end_year=start + 1, seed=1)
    person = Person(Family(model), "Alex", None, 75, Spending(model, 0), birth=birth, birth_day=day)
    return SocialSecurity(person, claim_age, fra_from_birth_year=True, **pension)


class TestSpousesOwnCredits(unittest.TestCase):
    """A spouse's benefit is what half the other's PIA is over their own benefit, delayed credits included."""

    def _couple(self, a_pia, b_pia, b_birth="1957-03", b_claim=69):
        people = [
            _person("a", "1957-05", 69, pia_override_monthly=a_pia),
            _person("b", b_birth, b_claim, pia_override_monthly=b_pia, spousal_benefit=True),
        ]
        return _run(people, 2028)[1]

    def test_the_credits_come_off_the_excess(self):
        # Blake, full retirement age 66 and 6 months in September 2023, has 30 months of credits, 20%: 1,036 x 1.2 = 1,243.20.
        # Half of Alex's 3,108 is 1,554, so 310.80 is left as a spouse. The two are paid as 1,243 and 310.
        self.assertEqual(self._couple(3000, 1000)["b", 2028, 6], 1553)

    def test_credits_over_half_the_others_pia_leave_nothing(self):
        # 1,400 x 1.036 = 1,450.40, under 1,554, with 20% of credits is 1,740.48.
        self.assertEqual(self._couple(3000, 1400)["b", 2028, 6], 1740)

    def test_an_early_claim_does_not_raise_the_excess(self):
        # Claimed 24 months before 67: 1,036 x 86.67% = 897.87. The excess is over the PIA, 518,
        # less 22 x 25/36% from Alex's claim in May 2026: 438.86.
        self.assertEqual(self._couple(3000, 1000, "1961-03", 65)["b", 2028, 6], 897 + 438)


class TestInsuredStatus(unittest.TestCase):
    """No benefit, no reduction and no delayed credit before the quarter of the 40th credit."""

    def test_credits_start_with_the_40th_quarter_of_coverage(self):
        # Full retirement age in February 2025, the 40th quarter in October 2025 (4 a year since 2016), claimed in June 2026.
        # AIME 962, PIA 864.60 in 2020 and 1,096.00 in 2026. October to December 2025 are 3 credits, 2%: 1,117.92.
        # January to May 2026 make 8 in January 2027, on 1,135.40: 1,195.95.
        claims, checks = _run([_person("a", "1958-06", 68, earnings_history=_years(40_000, 2016, 2025))], 2027)
        self.assertEqual(claims["a"].insured_period, (2025, 10))
        self.assertEqual(checks["a", 2026, 6], 1117)
        self.assertEqual(checks["a", 2027, 1], 1195)

    def test_a_claim_before_the_40th_quarter_waits_and_is_reduced_from_there(self):
        # Claimed for August 2026; the 40th quarter of coverage is the last of 2028, 32 months before 67. By 2033, with 11 years
        # of earnings: AIME 1,127, PIA 1,014.30 and with the COLA 1,050.80, less 32 x 5/9%: 863.99.
        worker = _person("a", "1964-06", 62.1, jobs=[_job(40_000, end=2029)], earnings_test=False,
                         earnings_history=_years(40_000, 2019, 2025))  # fmt: skip
        claims, checks = _run([worker], 2033)
        self.assertEqual(min(checks), ("a", 2028, 10))
        self.assertEqual((claims["a"].claim_period, claims["a"].entitlement_period), ((2026, 8), (2028, 10)))
        self.assertEqual(claims["a"].withdrawal_start_year, 2028)
        self.assertAlmostEqual(claims["a"].claim_adjustment(), 1 - 32 * 5 / 900)
        self.assertEqual(checks["a", 2033, 1], 863)

    def test_a_credit_earned_after_its_quarter_began_starts_the_benefit_when_it_is_earned(self):
        # 39 credits, and $500 a month: the 40th ($1,890) comes with April's pay, though it is credited to the first quarter.
        history = {**_years(40_000, 2016, 2024), 2025: 6_000}
        worker = _person("a", "1961-02", 64, jobs=[_job(6_000)], earnings_history=history)
        claims, checks = _run([worker], 2027)
        self.assertEqual(claims["a"].insured_period, (2026, 1))
        self.assertEqual(min(checks)[1:], claims["a"].entitlement_period)
        self.assertEqual(claims["a"].entitlement_period, (2026, 4))
        # 22 months before full retirement age, February 2028.
        self.assertAlmostEqual(claims["a"].claim_adjustment(), 1 - 22 * 5 / 900)

    def test_a_benefit_that_started_before_the_run(self):
        # Claimed for July 2022 and insured from October 2024, 32 months before June 2027 (67).
        claim = _claim("1960-06", 62, earnings_history=list(_years(40_000, 2015, 2024).items()))
        self.assertEqual(claim.entitlement_period, (2024, 10))
        self.assertTrue(claim.is_entitled)
        self.assertAlmostEqual(claim.claim_adjustment(), 1 - 32 * 5 / 900)

    def test_a_record_short_of_40_credits_pays_nothing(self):
        claims, checks = _run([_person("a", "1960-06", 65, earnings_history=_years(40_000, 2018, 2025))], 2028)
        self.assertEqual(checks, {})
        self.assertIsNone(claims["a"].insured_period)
        self.assertFalse(claims["a"].is_entitled)

    def test_two_entries_of_a_year_are_one_year_of_credits(self):
        claim = _claim("1960-06", 65, earnings_history=[(y, 20_000) for y in range(2016, 2026) for _ in range(2)])
        self.assertEqual(claim.insured_period, (2025, 10))
        half = _claim("1960-06", 65, earnings_history=[(y, 20_000) for y in range(2021, 2026) for _ in range(2)])
        self.assertEqual((half.insured_period, half.get_aime()), (None, 0))

    def test_a_spouse_waits_for_the_workers_insured_status(self):
        people = [
            _person("a", "1960-02", 66, jobs=[_job(60_000)], earnings_test=False,
                    earnings_history=_years(60_000, 2017, 2025)),
            _person("b", "1957-02", 68, spousal_benefit=True),
        ]  # fmt: skip
        _, checks = _run(people, 2027)
        self.assertEqual(min(key for key in checks if key[0] == "a"), ("a", 2026, 10))
        self.assertEqual(min(key for key in checks if key[0] == "b"), ("b", 2026, 10))

    def test_a_widow_gets_no_credits_for_months_before_it(self):
        # Full retirement age in December 2023, insured from October 2025, dies unclaimed in June 2026: 8 months of credits.
        people = [
            _person("a", "1957-06", 70, earnings_history=_years(40_000, 2016, 2025)),
            _person("b", "1957-03", 69),
        ]
        death = {"action": "die", "person": "a", "at": {"year": 2026, "month": 6}}
        claims, checks = _run(people, 2026, death)
        self.assertEqual(checks["b", 2026, 8], int(claims["a"].primary_insurance_amount(2026) * (1 + 8 / 150)))


class TestDelayedCredits(unittest.TestCase):
    def test_the_credits_of_the_claim_year_wait_for_january(self):
        # Full retirement age June 2025, first month December 2027. 19 credits to December 2026: 3,108 x 1.12667 = 3,501.68.
        # From January 2028 all 30: 3,729.60.
        _, checks = _run([_person("a", "1958-10", 69 + 2 / 12, pia_override_monthly=3000)], 2028)
        self.assertEqual(checks["a", 2027, 12], 3501)
        self.assertEqual(checks["a", 2028, 1], 3729)

    def test_they_count_from_70_in_the_year_of_70(self):
        # Full retirement age, 66 and 8 months, in June 2025. Claimed for March 2028: 31 credits to December 2027, and the
        # 33rd counts in October 2028, the month of 70.
        _, checks = _run([_person("a", "1958-10", 69 + 5 / 12, pia_override_monthly=3000)], 2028)
        self.assertEqual(checks["a", 2028, 3], 3750)  # 3,108 x 1.206667 = 3,750.32
        self.assertEqual(checks["a", 2028, 9], 3750)
        self.assertEqual(checks["a", 2028, 10], 3791)  # 3,108 x 1.22 = 3,791.76

    def test_a_claim_at_70_has_them_all(self):
        claim = _claim("1958-10", 70, pia_override_monthly=3000)
        self.assertAlmostEqual(claim.claim_adjustment(), 1 + 40 / 150)

    def test_the_regulations_example(self):
        # 20 CFR 404.313(b): Alan, born January 15, 1933, 12 credits of 11/24%: 5.5% of $782.60 is $43.04.
        claim = _claim("1933-01", 66, start=1999, pia_override_monthly=782.60)
        self.assertEqual(claim.claim_period, (1999, 1))
        self.assertAlmostEqual(claim.get_early_delayed_pia(782.60) - 782.60, 43.04, places=2)

    def test_the_rate_goes_by_the_birth_year(self):
        # 20 CFR 404.313(b)(2).
        published = {1916: 1, 1917: 3, 1924: 3, 1925: 3.5, 1927: 4, 1929: 4.5, 1931: 5, 1933: 5.5, 1935: 6, 1937: 6.5,
                     1938: 6.5, 1939: 7, 1941: 7.5, 1942: 7.5, 1943: 8, 1960: 8}  # fmt: skip
        self.assertEqual({year: get_delayed_retirement_credit(None, year) for year in published}, published)
        self.assertEqual(get_delayed_retirement_credit(), 8)

    def test_a_birth_on_january_1_has_the_rate_of_the_year_before(self):
        for day, percent in ((1, 7.5), (2, 8)):
            claim = _claim("1943-01", 70, day=day, pia_override_monthly=1000)
            months = 50 if day == 1 else 48  # full retirement age 65 and 10 months, or 66
            self.assertAlmostEqual(claim.claim_adjustment(), 1 + months * percent / 1200)

    def test_a_widow_has_the_credits_of_the_year_of_death_at_once(self):
        # 404.313(e)(1). Alex claims in February 2026 with 24 credits, 23 of them to December 2025, and dies in August.
        people = [
            _person("a", "1957-08", 68.5, pia_override_monthly=3000),
            _person("b", "1957-03", 69, pia_override_monthly=900),
        ]
        death = {"action": "die", "person": "a", "at": {"year": 2026, "month": 8}}
        _, checks = _run(people, 2026, death)
        self.assertEqual(checks["a", 2026, 6], 3460)
        self.assertEqual(checks["b", 2026, 9], 3480)


class TestBornOnJanuary1(unittest.TestCase):
    """An age is attained the day before the birthday: 60 in 2020 and 62 in 2022 for a birth on January 1, 1961."""

    def _born(self, day):
        return _claim("1961-01", 62, day=day, earnings_history=list(_years(50_000, 1990, 2021).items()))

    def test_the_years_of_60_and_62(self):
        # Indexed to 2020, with the bend points of 2022 (1,024 and 6,172) and four COLAs.
        claim = self._born(1)
        self.assertEqual(claim.get_aime(), 6153)
        self.assertEqual(claim.primary_insurance_amount(2022), 2562.8)
        self.assertEqual(claim.primary_insurance_amount(2026), 3029.1)
        self.assertAlmostEqual(claim.get_indexed_income_history()[-1], 50_000)

    def test_a_day_later(self):
        claim = self._born(2)
        self.assertEqual(claim.get_aime(), 6689)
        self.assertEqual(claim.primary_insurance_amount(2026), 3030.6)


class TestRounding(unittest.TestCase):
    """42 U.S.C. 415(a)(1)(A), (e)(2), (g), (i)(2)(A)(ii); 20 CFR 404.211, 404.212, 404.304(f)."""

    def test_earnings_are_averaged_down_and_checks_paid_in_whole_dollars(self):
        # $40,000 a year 1990-2023 average 5,826.951. PIA 2,545.20 in 2024, 2,681.80 in 2026; 59 months early: 1,888.65.
        worker = _person("a", "1962-06", 62 + 1 / 12, earnings_history=_years(40_000, 1990, 2023))
        claims, checks = _run([worker], 2026)
        self.assertAlmostEqual(sum(sorted(claims["a"].get_indexed_income_history())[-35:]) / 420, 5826.951, places=3)
        self.assertEqual(claims["a"].get_aime(), 5826)
        self.assertEqual(claims["a"].primary_insurance_amount(2024), 2545.2)
        self.assertEqual(claims["a"].primary_insurance_amount(2026), 2681.8)
        self.assertEqual({checks["a", 2026, month] for month in range(1, 13)}, {1888})

    def test_a_whole_dime_is_not_lost(self):
        # 304.00 x 1.025 is 311.60, which binary floating point puts just below.
        claim = _claim("1957-06", 67, start=2024, pia_override_monthly=304)
        self.assertEqual(claim.primary_insurance_amount(2025), 311.6)

    def test_excess_earnings_are_whole_dollars(self):
        # (48,483 - 24,480) / 2 = 12,001.50 for 2026, 42 U.S.C. 403(f)(3).
        worker = _person("a", "1963-06", 62.5, jobs=[_job(48_483, end=2026)], pia_override_monthly=2000)
        _, checks = _run([worker], 2027)
        full = checks["a", 2027, 12]
        self.assertEqual(sum(full - checks.get(("a", 2027, month), 0) for month in range(1, 13)), 12_001)


if __name__ == "__main__":
    unittest.main()
