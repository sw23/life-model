# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved during its run keeps its Social Security: a widow(er)'s benefit in payment and what is withheld from
it, the waiver of the year's wait after a remarriage, and what the earnings test has done so far.

``relationships.widowed[]`` gives the late spouse's birth and Social Security entry, so a household can also start with
somebody already widowed.
"""

import unittest

from ..spec import HouseholdSpec, build_model
from ..spec.validate import validate_spec
from .saved_household_helpers import SavedHouseholdCase, event, household, job, person


def social_security(claim_age: float, benefit: float | None = None, **fields) -> dict:
    entry = {"program": "social_security", "claim_age": claim_age, "fra_from_birth_year": True, **fields}
    return entry if benefit is None else {**entry, "pia_override_monthly": benefit}


def couple(
    john: dict, jane: dict | None, *, born=("1956-03", "1958-05"), death=(2027, 3), end=2036, events=(), others=()
):
    """John, who dies in ``death``, and Jane, with their Social Security entries."""
    people = [
        person("John", born[0], public_pensions=[john]),
        person("Jane", born[1], public_pensions=[] if jane is None else [jane], spend=10_000),
        *others,
    ]
    return household(*people, married=True, end=end, events=[event("die", "john", *death), *events])


class TestASurvivorsBenefit(SavedHouseholdCase):
    def test_after_the_worker_had_claimed(self):
        saved = self.assert_goes_on(couple(social_security(67, 3000), social_security(67, 500)), 24, 60)
        (late,) = saved[24].relationships.widowed
        self.assertEqual((late.person, late.year, late.month, late.birth), ("jane", 2027, 3, "1956-03"))
        # 3,000 with January 2027's cost-of-living adjustment.
        self.assertGreater(late.public_pensions[0].pia_override_monthly, 3000)

    def test_after_an_early_claim_and_a_later_start(self):
        """The limit of an early claim (42 U.S.C. 402(e)(2)(D)), and a survivor's benefit that starts at 65."""
        jane = social_security(67, 500, survivor_claim_age=65)
        spec = couple(social_security(62, 3000), jane, born=("1962-03", "1963-05"), death=(2028, 3))
        self.assert_goes_on(spec, 36, 48)

    def test_after_a_death_before_62(self):
        """The benefit is figured on the year of the death, or of the survivor's 60th birthday (402(e)(2)(B))."""
        history = {year: 60_000 for year in range(1995, 2026)}
        for john in (social_security(67, 3000), social_security(67, earnings_history=history)):
            with self.subTest(john=john):
                spec = couple(john, social_security(67, 900), born=("1970-03", "1968-05"), end=2034)
                self.assert_goes_on(spec, 24, 48)

    def test_without_an_entry_of_the_survivors_own(self):
        saved = self.assert_goes_on(couple(social_security(67, 3000), None), 24)
        self.assertEqual(saved[24].people[0].public_pensions, [])

    def test_after_a_worker_who_had_not_claimed(self):
        """The benefit is on their record all the same, for a survivor with an entry of their own or without, and the loaded
        household can be saved again."""
        for jane in (None, social_security(67, 500)):
            with self.subTest(own_entry=jane is not None):
                spec = couple(social_security(67, 3000), jane, born=("1970-03", "1968-05"), end=2034)
                saved = self.assert_goes_on(spec, 24, 40)
                self.assertIsNone(saved[24].relationships.widowed[0].public_pensions[0].claim_age)
                self.assert_goes_on(saved[24].model_dump(mode="json", by_alias=True, exclude_none=True), 6, 18)

    def test_what_is_still_to_be_withheld_from_it(self):
        """John's last earnings test leaves benefits to withhold from Jane's benefit on his record (20 CFR 404.502(b))."""
        spec = couple(
            social_security(62, 3000), social_security(62, 500), born=("1962-03", "1963-05"), death=(2028, 12)
        )
        spec["people"][0] |= {"jobs": [job(90_000)], "retirement_age": 68}
        saved = self.assert_goes_on(spec, 36)
        self.assertGreater(saved[36].relationships.widowed[0].public_pensions[0].withholding_due, 0)

    def test_the_earnings_test_of_a_survivor_without_an_entry(self):
        """Jane works on, and what she earns is withheld from the benefit on John's record (20 CFR 404.415), also when she has
        no entry of her own."""
        spec = couple(social_security(67, 3000), None, born=("1958-03", "1966-08"), death=(2027, 3), end=2035)
        spec["people"][1] |= {"jobs": [job(48_000)], "retirement_age": 68}
        saved = self.assert_goes_on(spec, 24, 30, 48, 61)
        (late,) = saved[48].relationships.widowed
        self.assertEqual(sorted(late.us.months_charged), [2027, 2028, 2029])
        self.assertGreater(late.us.withholding_due, 0)

    def test_after_a_remarriage(self):
        morgan = person("Morgan", "1957-05", public_pensions=[social_security(67, 3400)])
        wedding = event("marry", "morgan", 2028, 11, spouse="jane")
        spec = couple(
            social_security(67, 3000),
            social_security(67, 500, spousal_benefit=True),
            others=[morgan],
            events=[wedding],
            end=2033,
        )
        saved = self.assert_goes_on(spec, 24, 36)
        self.assertEqual(len(saved[36].relationships.widowed), 1)
        self.assertEqual(saved[36].relationships.marriages[0].year, 2028)


class TestSomebodyWidowedBeforeTheRun(SavedHouseholdCase):
    def benefit(self, **late) -> float:
        """What Jane, born in May 1958 and widowed in 2024, is paid in January 2026 with an entry of 500 a month."""
        jane = person("Jane", "1958-05", public_pensions=[social_security(67, 500)])
        entry = {"person": "jane", "year": 2024, "month": 5, **late}
        spec = household(jane, end=2027, relationships={"widowed": [entry]})
        model = build_model(HouseholdSpec.model_validate(spec))
        model.step()
        return model.household.people["jane"].stat_ss_income

    def test_the_benefit_on_the_late_spouses_record(self):
        # Claimed at 67, 4 months after full retirement age (66 and 8 months): 500 x 1.02667.
        self.assertEqual(self.benefit(), 513)
        # 3,000 with the adjustments of December 2024 (2.5%) and 2025 (2.8%, https://www.ssa.gov/oact/cola/colaseries.html),
        # each cut to the dime, is 3,161.1; with 8 months of delayed credits (John's full retirement age: 66 and 4 months)
        # it is 3,329.6. Jane's starts in June 2024, 3 of the 76 months from 60 to her full retirement age for it (66 and 4
        # months) early: less 28.5% x 3/76 (42 U.S.C. 402(q)(1)).
        late = {"birth": "1956-03", "public_pensions": [social_security(67, 3000)]}
        self.assertEqual(self.benefit(**late), 3292)

    def test_a_program_without_one(self):
        jane = person("Jane", "1958-05")
        late = {
            "person": "jane",
            "year": 2024,
            "birth": "1956-03",
            "public_pensions": [{"program": "ca_cpp", "statement_at_65_monthly": 900}],
        }
        spec = HouseholdSpec.model_validate(household(jane, relationships={"widowed": [late]}))
        self.assertIn("late_spouse_program", {finding.code for finding in validate_spec(spec)})

    def test_a_death_after_the_start(self):
        spec = household(person("Jane", "1958-05"), relationships={"widowed": [{"person": "jane", "year": 2027}]})
        findings = validate_spec(HouseholdSpec.model_validate(spec))
        self.assertIn("widowed_after_start", {finding.code for finding in findings})


class TestTheEarningsTest(SavedHouseholdCase):
    def test_the_months_charged_and_what_is_due(self):
        """At full retirement age the months charged stop counting as early (20 CFR 404.412)."""
        john = person("John", "1963-06", public_pensions=[social_security(63, 2600)], jobs=[job(60_000)], retire=70)
        saved = self.assert_goes_on(household(john, end=2032), 24, 36, 60)
        entry = saved[36].people[0].public_pensions[0]
        self.assertEqual(sorted(entry.months_charged), [2026, 2027, 2028])
        self.assertGreater(entry.withholding_due, 0)

    def test_the_grace_year_is_used_once(self):
        john = person("John", "1963-06", public_pensions=[social_security(63, 2600)], jobs=[job(60_000)], retire=64)
        saved = self.assert_goes_on(household(john, end=2032), 24)
        self.assertEqual(saved[24].people[0].public_pensions[0].grace_year, 2027)

    def test_a_spousal_benefit_charged_with_the_workers_earnings(self):
        john = person("John", "1962-06", public_pensions=[social_security(63, 3000)], jobs=[job(80_000)], retire=69)
        entry = social_security(63, 500, spousal_benefit=True)
        jane = person("Jane", "1962-08", public_pensions=[entry], spend=10_000)
        saved = self.assert_goes_on(household(john, jane, married=True, end=2032), 24, 36)
        self.assertTrue(saved[24].people[1].public_pensions[0].spousal_months_charged)


class TestAStatementsBenefitAndRecord(SavedHouseholdCase):
    """A statement's estimate assumes work at its latest earnings until full retirement age, and is scaled for what the record
    has instead: the years of the run are the record's, not the statement's."""

    ENTRY = social_security(67, 2050, earnings_history={year: 60_000 for year in range(1995, 2026)})

    def test_the_statement_keeps_its_year(self):
        # 7,500 earned in January 2026 is no yearly wage; in 2028 work ends in June.
        john = person("John", "1966-06", public_pensions=[self.ENTRY], jobs=[job(90_000)], retire=62)
        saved = self.assert_goes_on(household(john, end=2036), 1, 6, 12, 25, 30, 61)
        entry = saved[30].people[0].public_pensions[0]
        self.assertEqual((entry.pia_override_monthly, entry.statement_year), (2050, 2026))
        self.assertAlmostEqual(entry.earnings_history[2027], 91_800, places=2)
        (again,) = self.saves(saved[30].model_dump(mode="json", by_alias=True), 12)[1].values()
        self.assertEqual(again.people[0].public_pensions[0].statement_year, 2026)

    def test_a_statement_without_a_record(self):
        """The estimate is written to the last digit: it is cut to ten cents at 62, where half a cent can be ten."""
        john = person("John", "1971-01", public_pensions=[social_security(62, 3100)])
        economy = {"inflation_pct": 2, "wage_growth_pct": 3}
        self.assert_goes_on(household(john, end=2035, economy=economy), 12, 61)

    def test_a_late_spouses(self):
        john = {**self.ENTRY, "pia_override_monthly": 3000}
        spec = couple(john, social_security(67, 500), born=("1966-03", "1968-05"), death=(2029, 8), end=2037)
        spec["people"][0] |= {"jobs": [job(90_000)], "retirement_age": 62}
        saved = self.assert_goes_on(spec, 46, 60)
        self.assertEqual(saved[60].relationships.widowed[0].public_pensions[0].statement_year, 2026)

    def test_a_statement_from_before_the_start(self):
        """A statement of 2024 is in the dollars of 2024."""
        benefits = {}
        for year, amount in ((2024, 2000), (None, 2000)):
            entry = {**self.ENTRY, "pia_override_monthly": amount} | ({} if year is None else {"statement_year": year})
            john = person("John", "1966-06", public_pensions=[entry], jobs=[job(60_000)], retire=67)
            model = build_model(HouseholdSpec.model_validate(household(john, end=2036)))
            benefits[year] = model.household.people["john"].social_security.primary_insurance_amount(2033)
        self.assertGreater(benefits[2024], 1.05 * benefits[None])

    def test_what_is_refused(self):
        def codes(**fields) -> set:
            john = person("John", "1966-06", public_pensions=[social_security(67, 2050, **fields)])
            return {f.code for f in validate_spec(HouseholdSpec.model_validate(household(john))) if f.level == "error"}

        self.assertIn("statement_after_start", codes(statement_year=2027))
        self.assertNotIn("statement_after_start", codes(statement_year=2026))
        with self.assertRaisesRegex(ValueError, "statement_year"):
            HouseholdSpec.model_validate(
                household(person("John", "1966-06", public_pensions=[social_security(67, statement_year=2025)]))
            )


class TestIndexing(SavedHouseholdCase):
    def test_the_wages_and_prices_since_the_published_tables(self):
        """The wage index and the cost-of-living adjustments of the run's years go on into the loaded household."""
        history = {year: 60_000 for year in range(1990, 2026)}
        entry = social_security(67, earnings_history=history)
        john = person("John", "1964-06", public_pensions=[entry], jobs=[job(80_000)])
        economy = {"mode": "path", "paths": {"inflation_pct": {2027: 6}, "wage_growth_pct": {2027: 7}}}
        saved = self.assert_goes_on(household(john, end=2034, economy=economy), 36, 72)
        self.assertEqual(saved[36].economy.earlier_years["inflation_pct"][2027], 6)

    def test_a_stochastic_economy_keeps_the_past(self):
        john = person("John", "1964-06", jobs=[job(80_000)])
        model, saved = self.saves(household(john, end=2032, economy={"mode": "stochastic"}), 36)
        loaded = build_model(saved[36])
        for year in (2026, 2027, 2028):
            self.assertAlmostEqual(loaded.economy.inflation(year), model.economy.inflation(year), places=6)


if __name__ == "__main__":
    unittest.main()
