# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year from which earnings count in a benefit (42 U.S.C. 415(f)(2)(D); 20 CFR 404.211(b)(2)).

The expected amounts are worked by hand from each year's published figures, with no price or wage growth after them. The law
pays whole dollars where the model pays cents: a check the law gives in dollars is compared by its dollars.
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


class TestEarningsOfTheClaimYear(unittest.TestCase):
    """Earnings count from the January after their year."""

    HISTORY = dict.fromkeys(range(1995, 2026), 40_000)

    def test_a_job_in_the_claim_year_changes_nothing_until_january(self):
        # AIME 4,450, PIA 2,251.60 in 2026, 17 months early: 2,038.95, with or without the job.
        spouse = _person("b", "1961-02", 65 + 8 / 12, pia_override_monthly=100, spousal_benefit=True)
        checks = {}
        for salary in (0, 150_000):
            worker = _person("a", "1961-03", 65 + 7 / 12, jobs=[_job(salary)] if salary else [],
                             earnings_history=self.HISTORY, earnings_test=False)  # fmt: skip
            checks[salary] = _run([worker, spouse], 2027)[1]
        for month in (10, 11, 12):
            self.assertEqual(checks[150_000]["a", 2026, month], 2038.95)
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
