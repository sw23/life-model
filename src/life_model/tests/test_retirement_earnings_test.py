# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The retirement earnings test (42 U.S.C. 403(b), (f), 402(q)(7); 20 CFR 404.412, 404.415, 404.430-404.435), and the year
from which earnings count in a benefit (42 U.S.C. 415(f)(2)(D); 20 CFR 404.211(b)(2)).

The expected amounts are worked by hand from each year's published figures, with no price or wage growth after them. Every
check is in whole dollars (42 U.S.C. 415(g)).
"""

import unittest

from life_model import api
from life_model.countries.us.agents.social_security import SocialSecurity
from life_model.model import LifeModel
from life_model.people.family import Family
from life_model.people.person import Person, Spending


def _person(pid, birth, claim_age, start=2026, *, jobs=(), **pension):
    year, month = map(int, birth.split("-"))
    return {
        "id": pid,
        "name": {"a": "Alex", "b": "Blake"}[pid],
        "birth": birth,
        "birth_day": 15,
        "age": start - year - (month > 1),
        "retirement_age": 75,
        "spending": {"amount_annual": 0},
        "accounts": [{"kind": "bank", "company": "Bank", "balance": 1_000_000, "primary": True}],
        "jobs": list(jobs),
        "public_pensions": [
            {"program": "social_security", "claim_age": claim_age, "fra_from_birth_year": True, **pension}
        ],
    }


def _job(salary, start=None, end=None):
    job = {"company": "Company", "salary_annual": salary, "raise_pct": 0}
    if start is not None:
        job["start_year"] = start
    if end is not None:
        job["end_year"] = end
    return job


def _run(people, end, *events, start=2026):
    """The claims by person, and the checks by ``(person, year, month)``."""
    model = api.build(
        {
            "spec_version": 2,
            "meta": {
                "name": "earnings test",
                "as_of": f"{start}-01",
                "start_year": start,
                "end_year": end,
                "default_state": "FL",
            },
            "economy": {"mode": "fixed", "inflation_pct": 0, "wage_growth_pct": 0},
            "people": people,
            "relationships": {"marriages": [{"spouses": ["a", "b"]}]} if len(people) > 1 else {},
            "events": list(events),
        },
        collect="month",
    )
    ledger = model.run().ledger
    paid = ledger[ledger["kind"].astype(str) == "benefit"]
    checks = {}
    for year, month, amount, name in zip(paid["year"], paid["month"], paid["amount"], paid["to_name"]):
        checks[name[0].lower(), year, month] = round(amount, 2)
    claims = {claim.person.name[0].lower(): claim for claim in model.agents_by_type[SocialSecurity]}
    return claims, checks


def _withheld(checks, full, pid, year, months=range(1, 13)):
    """What ``year``'s checks lack of ``full`` each."""
    return round(sum(full - checks.get((pid, year, month), 0) for month in months), 2)


class TestGraceYear(unittest.TestCase):
    """In the first year with a month of benefits and little or no work, only the months of work are charged."""

    def test_nothing_is_withheld_after_retiring_and_claiming_in_one_year(self):
        # $60,000 to June; 47 months early: 2,500 x (1 - 36 x 5/9% - 11 x 5/12%) = 1,885.42, and with the COLA of
        # December 2026 (3.6%) 2,590 x 75.4167% = 1,953.29.
        claims, checks = _run([_person("a", "1963-06", 63 + 1 / 12, jobs=[_job(120_000, end="2026-06")],
                                       pia_override_monthly=2500)], 2030)  # fmt: skip
        self.assertEqual(checks["a", 2026, 7], 1885)
        self.assertEqual(_withheld(checks, 1953, "a", 2027), 0)
        self.assertEqual(checks["a", 2030, 7], 1953)  # no months to give back at full retirement age
        self.assertEqual(claims["a"].grace_year, 2026)

    def test_months_of_work_are_charged_and_small_pay_is_not_work(self):
        # 20 CFR 404.435, example 1: full-time to April, then part-time under the monthly amount ($2,040 in 2026).
        def run(part_time):
            jobs = [_job(120_000, end="2026-04"), _job(part_time * 12, start="2026-05", end="2026-12")]
            return _run([_person("a", "1963-06", 62.5, jobs=jobs, pia_override_monthly=2000)], 2027)

        # Entitled since December 2025, 54 months early: 2,000 x 72.5%. The excess, (40,000 + 16,320 - 24,480) / 2 = 15,920,
        # is more than the four checks of January to April.
        claims, checks = run(2040)
        self.assertEqual(checks["a", 2026, 1], 1450)
        self.assertEqual(claims["a"].months_charged, [(2026, m) for m in (1, 2, 3, 4)])
        self.assertEqual(_withheld(checks, checks["a", 2027, 12], "a", 2027), 5800)
        # A dollar more a month and no month is free of work: the yearly test, over 15,924 / 1,450 = 11 checks.
        claims, _ = run(2041)
        self.assertNotEqual(claims["a"].grace_year, 2026)
        self.assertEqual(claims["a"].months_charged, [(2026, m) for m in range(1, 12)])

    def test_only_the_first_such_year_has_it(self):
        # Idle from July 2026: the grace year. Work from January to June 2027 is judged by the year's earnings:
        # (60,000 - 25,560) / 2 = 17,220, from the first check of 1,953 on, whether or not they worked in that month.
        jobs = [_job(120_000, end="2026-06"), _job(120_000, start="2027-01", end="2027-06")]
        claims, checks = _run([_person("a", "1963-06", 63 + 1 / 12, jobs=jobs, pia_override_monthly=2500)], 2028)
        self.assertEqual(claims["a"].months_charged, [(2027, m) for m in range(1, 10)])
        self.assertEqual(_withheld(checks, 1953, "a", 2028), 17_220)

    def test_a_year_without_excess_earnings_uses_it_up(self):
        # Little work in 2026; the job that ends in June 2027 gets the yearly test.
        jobs = [_job(12_000, end="2026-12"), _job(120_000, start="2027-01", end="2027-06")]
        claims, _ = _run([_person("a", "1963-06", 62.5, jobs=jobs, pia_override_monthly=2000)], 2028)
        self.assertEqual(claims["a"].grace_year, 2026)
        self.assertGreater(len(claims["a"].months_charged), 6)

    def test_a_business_is_work_whatever_it_makes(self):
        business = {"kind": "self_employed", "business": "Shop", "net_profit_annual": 1200}
        jobs = [_job(120_000, end="2026-06"), business]
        claims, _ = _run([_person("a", "1963-06", 63 + 1 / 12, jobs=jobs, pia_override_monthly=2500)], 2027)
        self.assertIsNone(claims["a"].grace_year)
        self.assertEqual(claims["a"].months_charged, [(2026, m) for m in range(7, 13)])

    def test_a_survivor_has_one_too(self):
        # Widowed in May 2026 at 62, at work until August. Entitled from June, 60 of 84 months early: 3,000 x (1 - 28.5% x
        # 60/84) = 2,389.20. (80,000 - 24,480) / 2 is more than the checks of June to August, the only months of work.
        people = [
            _person("a", "1960-05", 70, pia_override_monthly=3000),
            _person("b", "1964-06", 70, jobs=[_job(120_000, end="2026-08")], pia_override_monthly=900),
        ]
        death = {"action": "die", "person": "a", "at": {"year": 2026, "month": 5}}
        claims, checks = _run(people, 2027, death)
        self.assertEqual(checks["b", 2026, 12], 2389)
        self.assertEqual(claims["b"].months_charged, [(2026, 6), (2026, 7), (2026, 8)])
        self.assertEqual(_withheld(checks, checks["b", 2027, 12], "b", 2027), 3 * 2389)

    def test_the_year_of_full_retirement_age_has_the_higher_monthly_amount(self):
        # Full retirement age, 66 and 10 months, in October 2026. A twelfth of $65,160 is $5,430.
        jobs = [_job(400_000, end="2026-03"), _job(5_430 * 12, start="2026-04", end="2026-12")]
        claims, _ = _run([_person("a", "1959-12", 66, jobs=jobs, pia_override_monthly=2000)], 2027)
        self.assertEqual(claims["a"]._fra_period(), (2026, 10))
        self.assertEqual(claims["a"].grace_year, 2026)
        self.assertEqual(claims["a"].months_charged, [(2026, 1), (2026, 2), (2026, 3)])


class TestMonthsGivenBack(unittest.TestCase):
    """At full retirement age no month charged with excess earnings, in full or in part, counts as early."""

    def _worker(self, salary, last_year):
        # Born 15 February 1958 (full retirement age October 2024), benefits from January 2021, 45 months early.
        return _run([_person("a", "1958-02", 62 + 11 / 12, 2020, jobs=[_job(salary, end=last_year)],
                             pia_override_monthly=900)], 2026, start=2020)  # fmt: skip

    def test_a_month_charged_in_part_counts(self):
        # Excess (24,000 - 18,960) / 2 = 2,520, 2,220 and 1,380 over checks of 695, 736 and 800: 4 + 4 + 2 months.
        claims, checks = self._worker(24_000, 2023)
        self.assertEqual(claims["a"].months_withheld, 10)
        # 35 months early of the PIA of 2026: 918.
        self.assertEqual(checks["a", 2026, 11], 918)

    def test_the_year_of_full_retirement_age(self):
        # Every check from January 2021 to September 2024 is charged: 45 months, so nothing is early.
        claims, checks = self._worker(150_000, 2024)
        self.assertEqual(claims["a"].months_withheld, 45)
        self.assertEqual(checks["a", 2026, 11], 1140)

    def test_no_more_is_withheld_than_the_checks_before_full_retirement_age(self):
        # Born November 1958 (full retirement age July 2025), from January 2022, PIA $1,500 in 2021. For 2025 at most the six
        # checks before July at the reduced amount: 6 x 1,415 = 8,490, not at the raised amount.
        claims, checks = _run([_person("a", "1958-11", 63 + 2 / 12, 2021, jobs=[_job(300_000, end=2025)],
                                       pia_override_monthly=1500)], 2029, start=2021)  # fmt: skip
        pia = claims["a"].primary_insurance_amount
        reduced = pia(2025) * 0.775  # 42 months early: 20% and 2.5%
        self.assertEqual(int(reduced), 1415)
        # Every check before July 2025 is due back, so what is paid in the end is the checks from then on, unreduced.
        self.assertEqual(claims["a"].months_withheld, 42)
        self.assertEqual(checks["a", 2029, 12], int(pia(2029)))
        paid = sum(checks.values())
        self.assertEqual(paid, 6 * int(pia(2025)) + sum(12 * int(pia(year)) for year in range(2026, 2030)))

    def test_the_spouses_benefit_gets_its_months_back(self):
        # Blake's pay takes every check from August 2026, the first month of 62 throughout, to full retirement age in
        # July 2031. From then neither the own benefit of 600 nor the spouse's part, half of 3,000 less 600, is reduced.
        people = [
            _person("a", "1957-05", 69, pia_override_monthly=3000),
            _person("b", "1964-07", 62, jobs=[_job(400_000)], pia_override_monthly=600, spousal_benefit=True),
        ]
        claims, checks = _run(people, 2035)
        self.assertEqual(claims["b"].months_withheld, 59)
        # With the COLA of 2026 (3.6%): 621.60, and half of 3,108 less that, 932.40, each in whole dollars.
        self.assertEqual(checks["b", 2035, 12], 621 + 932)

    def test_a_survivors_months_before_62_are_given_back_at_62(self):
        # Entitled from 60 in July 2026, 84 months before 67. Work to the end of 2027 takes 18 months, given back at 62 in
        # July 2028: 3,108 (3,000 with the COLA of 2026) x (1 - 28.5% x 66/84) = 2,412.
        people = [
            _person("a", "1960-06", 70, pia_override_monthly=3000),
            _person("b", "1966-07", 70, jobs=[_job(200_000, end=2027)], pia_override_monthly=900),
        ]
        death = {"action": "die", "person": "a", "at": {"year": 2026, "month": 6}}
        claims, checks = _run(people, 2034, death)
        self.assertEqual(len(claims["b"].months_charged), 18)
        self.assertEqual(checks["b", 2030, 1], 2412.0)
        self.assertEqual(checks["b", 2034, 1], 2412.0)


class TestSpousesBenefit(unittest.TestCase):
    """A worker's excess earnings are charged to the worker's benefit and the spousal benefit on that record together (42
    U.S.C. 403(b)(1); 20 CFR 404.415(b), 404.434(b), 404.439-404.441)."""

    def _couple(self, salary, end=2031, *, b_birth="1960-12", b_claim=63 + 1 / 12, b_jobs=(), b_pia=0, year=2024):
        # Alex, full retirement age December 2027, from January 2024: 2,000 less 25.42% (47 months), 1,508.33. Blake, of the
        # same age and without a benefit of their own, half of 2,000 less 29.58%, 704.17. Together 2,212 a month.
        people = [
            _person(
                "a",
                "1960-12",
                63 + 1 / 12,
                2024,
                jobs=[_job(salary, end=year)] if salary else [],
                pia_override_monthly=2000,
            ),
            _person("b", b_birth, b_claim, 2024, jobs=b_jobs, pia_override_monthly=b_pia, spousal_benefit=True),
        ]
        return _run(people, end, start=2024)

    def _lost(self, checks, pid):
        """What the checks to full retirement age lack of those without work."""
        full = self._couple(0)[1]
        return sum(full[key] - checks.get(key, 0) for key in full if key[0] == pid and key[1:] < (2027, 12))

    def test_earnings_that_take_the_whole_year_take_the_spouses_too(self):
        # (100,000 - 22,320) / 2 = 38,840 is more than the year's 12 x 2,212 = 26,544.
        claims, checks = self._couple(100_000)
        self.assertEqual(self._lost(checks, "a"), 12 * 1508)
        self.assertEqual(self._lost(checks, "b"), 12 * 704)
        self.assertEqual(claims["b"].months_charged, [])
        # At full retirement age neither has the 12 months counted as early: 35 are left. The PIA is 2,183.20 by then
        # (2.5%, 2.8% and 3.6%): 80.56% of it, and 75.69% of 1,091.60.
        self.assertEqual(checks["a", 2030, 11], 1758)
        self.assertEqual(checks["b", 2030, 11], 826)

    def test_a_month_charged_in_part_is_shared(self):
        # (40,000 - 22,320) / 2 = 8,840: three months of 2,212 and all but 8 of the fourth, which are paid 5.33 and 2.67.
        claims, checks = self._couple(40_000)
        charged = [(2024, month) for month in (1, 2, 3, 4)]
        self.assertEqual(claims["a"].months_charged, charged)
        self.assertEqual(claims["b"].spousal_months_charged, charged)
        self.assertEqual(self._lost(checks, "a"), 4 * 1508 - 5)
        self.assertEqual(self._lost(checks, "b"), 4 * 704 - 2)
        # 43 months early: 77.08% of 2,183.20, and 72.08% of 1,091.60.
        self.assertEqual(checks["a", 2030, 11], 1682)
        self.assertEqual(checks["b", 2030, 11], 786)

    def test_the_months_are_given_back_to_the_spousal_benefit_only(self):
        # Blake's own 400, 436.50 by 2030, stays reduced for 47 months, 24.58%: 329.19. The rest of half of 2,183.20, 655.10,
        # is reduced for 35, 24.31%: 495.87.
        claims, checks = self._couple(100_000, b_pia=400)
        self.assertEqual(len(claims["b"].spousal_months_charged), 12)
        self.assertEqual(claims["b"].months_withheld, 0)
        self.assertEqual(checks["b", 2030, 11], 329 + 495)

    def test_a_spouse_past_full_retirement_age_loses_it_too(self):
        # Born May 1956, full retirement age September 2022: half of 2,000, unreduced, with no months to give back.
        checks = self._couple(100_000, b_birth="1956-05", b_claim=67)[1]
        full = self._couple(0, b_birth="1956-05", b_claim=67)[1]
        self.assertEqual(full["b", 2024, 6], 1000)
        self.assertEqual(sum(full[k] - checks.get(k, 0) for k in full if k[0] == "b"), 12_000)

    def test_a_worker_without_the_test_takes_nothing(self):
        people = [
            _person(
                "a",
                "1960-12",
                63 + 1 / 12,
                2024,
                jobs=[_job(100_000, end=2024)],
                pia_override_monthly=2000,
                earnings_test=False,
            ),
            _person("b", "1960-12", 63 + 1 / 12, 2024, pia_override_monthly=0, spousal_benefit=True),
        ]
        claims, _ = _run(people, 2026, start=2024)
        self.assertEqual(claims["b"].spousal_months_charged, [])

    def test_the_year_of_full_retirement_age(self):
        # The checks of January to November 2027 are charged in December, the month of full retirement age.
        claims, _ = self._couple(400_000, year=2027)
        self.assertEqual(len(claims["a"].months_charged), 47)
        self.assertEqual(claims["a"].months_charged, claims["b"].spousal_months_charged)

    def test_the_regulations_example_of_two_with_excess_earnings(self):
        # 20 CFR 404.441: 176 and 88 a month. The worker's 1,599, with no work in February, take January and March to July
        # and leave 249 of August, 166 and 83. The spouse's 265 then take 88 in February, 83 in August, 88 in September and 6
        # in October. The order in which the two take their turn does not matter.
        for order in ("ab", "ba"):
            model = LifeModel(start_year=2024, end_year=2025, seed=1)
            family = Family(model)
            people = {pid: Person(family, pid, None, 75, Spending(model, 0), birth="1960-12") for pid in "ab"}
            people["a"].get_married(people["b"])
            claims = {pid: SocialSecurity(person, 63, earnings_test=True) for pid, person in people.items()}
            for pid, benefit, spousal, excess, worked in (
                ("a", 176.0, 0.0, 1_599, [1, *range(3, 13)]),
                ("b", 88.0, 88.0, 265, range(1, 13)),
            ):
                claim, pay = claims[pid], (22_320 + 2 * excess) / len(worked)
                claim._benefits_by_month = dict.fromkeys(range(1, 13), benefit)
                claim._spousal_by_month = dict.fromkeys(range(1, 13), spousal)
                claim._earnings_by_month = {m: round(pay * sum(w <= m for w in worked), 6) for m in range(1, 13)}
            for pid in order:
                claims[pid].on_year_end()
            with self.subTest(order=order):
                shared = [(2024, month) for month in (1, 3, 4, 5, 6, 7, 8)]
                self.assertEqual(claims["a"].months_charged, shared)
                self.assertEqual(claims["b"].spousal_months_charged, shared)
                self.assertEqual(claims["a"].withholding_due, 6 * 176 + 176 - 166)
                self.assertEqual(claims["b"].months_charged, [(2024, month) for month in (2, 8, 9, 10)])
                self.assertEqual(claims["b"].withholding_due, 6 * 88 + 88 - 83 + 265)


class TestEarningsOfTheClaimYear(unittest.TestCase):
    """Earnings count from the January after their year."""

    HISTORY = dict.fromkeys(range(1995, 2026), 40_000)

    def test_a_job_in_the_claim_year_changes_nothing_until_january(self):
        # AIME 4,450, PIA 2,251.60 in 2026, 17 months early: 2,038.95, paid as 2,038, with or without the job.
        spouse = _person("b", "1961-02", 65 + 8 / 12, pia_override_monthly=100, spousal_benefit=True)
        checks = {}
        for salary in (0, 150_000):
            worker = _person("a", "1961-03", 65 + 7 / 12, jobs=[_job(salary)] if salary else [],
                             earnings_history=self.HISTORY, earnings_test=False)  # fmt: skip
            checks[salary] = _run([worker, spouse], 2027)[1]
        for month in (10, 11, 12):
            self.assertEqual(checks[150_000]["a", 2026, month], 2038)
            self.assertEqual(checks[150_000]["b", 2026, month], checks[0]["b", 2026, month])
        for pid in "ab":  # one raise a year, in January
            self.assertGreater(checks[150_000][pid, 2027, 1], checks[0][pid, 2027, 1])
            self.assertEqual(len({checks[150_000][pid, 2027, month] for month in range(1, 13)}), 1)

    def _claim(self, years):
        model = LifeModel(start_year=2026, end_year=2027, seed=1)
        person = Person(Family(model), "Alex", 63, 70, Spending(model, base_annual=1), birth="1962-03")
        return SocialSecurity(person, 67, [(year, 42_000) for year in years], fra_from_birth_year=True)

    def test_the_year_of_a_death_counts_at_once(self):
        claim = self._claim(range(2010, 2026))
        before, own = claim.get_aime(), claim.primary_insurance_amount()
        claim.add_income_for_year(84_000)
        self.assertEqual(claim.primary_insurance_amount(), own)
        # $84,000 over the 420 months averaged is $200, in the 32% band of the formula: $64, with the COLAs of 2024 (2.5%)
        # and 2025 (2.8%) 67.44, before the cuts to the dime.
        self.assertEqual(claim.get_aime(), before + 200)
        self.assertAlmostEqual(claim.survivor_pia(2026, (2026, 6), (2026, 6)), own + 67.4, delta=0.11)
        self.assertGreater(claim.primary_insurance_amount(2027), own + 67)  # and for the living worker from January

    def test_credits_count_as_they_are_earned(self):
        claim = self._claim(range(2017, 2026))  # 36 credits
        self.assertEqual(claim.primary_insurance_amount(), 0)
        claim.add_income_for_year(8_000)  # the 40th credit: insured, on the years before this one
        insured = claim.primary_insurance_amount()
        self.assertGreater(insured, 0)
        claim.add_income_for_year(80_000)
        self.assertEqual(claim.primary_insurance_amount(), insured)


if __name__ == "__main__":
    unittest.main()
