# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved after a job has ended loads, and goes on: what the job offered or paid into ended with it."""

import unittest

from .saved_household_helpers import SavedHouseholdCase, bank, event, household, job, person


def worker(**job_fields) -> dict:
    """John, with a 401(k), a pension and payroll contribution plans from his job, born in 1970."""
    accounts = [
        bank(50_000),
        {
            "kind": "401k",
            "id": "plan",
            "job": "job",
            "pretax_balance": 300_000,
            "pretax_contrib_pct": 8,
            "after_tax_contrib_pct": 2,
            "match_tiers": [{"match_pct": 50, "up_to_pay_pct": 6}],
            "growth_pct": 5,
        },
        {"kind": "hsa", "id": "hsa", "balance": 1_000, "growth_pct": 5},
        {
            "kind": "pension",
            "company": "Example Analytics",
            "vesting_years": 5,
            "years_of_service": 12,
            "benefit_multiplier_pct": 1.5,
            "final_salary_annual": 90_000,
            "job": "job",
            "start_age": 60,
        },
    ]
    plans = [
        {"account": "hsa", "max_out": True, "source": "payroll"},
        {"account": "plan", "amount_annual": 3_000, "source": "payroll", "bucket": "roth"},
    ]
    return person("John", "1970-06", accounts, jobs=[job(90_000, **job_fields)], contribution_plans=plans)


class TestAJobThatHasEnded(SavedHouseholdCase):
    def test_what_it_offered_is_not_written(self):
        saved = self.assert_goes_on(household(worker(end_year="2028-05"), end=2032), 36, 48)
        john = saved[36].people[0]
        self.assertEqual(john.jobs, [])
        plan = next(a for a in john.accounts if a.kind == "401k")
        self.assertEqual((plan.job, plan.pretax_contrib_pct, plan.after_tax_contrib_pct), (None, 0, 0))
        self.assertIsNone(plan.match_tiers)
        self.assertIsNone(next(a for a in john.accounts if a.kind == "pension").job)
        self.assertIsNone(john.contribution_plans)

    def test_a_job_still_paying_keeps_them(self):
        _, saved = self.saves(household(worker(end_year="2028-05")), 12)
        john = saved[12].people[0]
        self.assertEqual(next(a for a in john.accounts if a.kind == "401k").pretax_contrib_pct, 8)
        self.assertEqual([plan.account for plan in john.contribution_plans], ["hsa", "plan"])

    def test_events_on_the_job_or_its_plan(self):
        """A new job on the date still comes; a change to the job that ended or to what goes into its plan does nothing."""
        events = [
            event("change_job", "john", 2030, 3, job="job", salary_annual=95_000, id="raise"),
            event(
                "change_job", "john", 2030, 3, job="job", stop=True, severance=10_000, new_job=job(50_000, id="next")
            ),
            event("change_contribution", "john", 2030, 3, account="plan", amount_annual=9_000),
            {
                **event("one_time_expense", "john", 2030, name="Roof", amount=5_000),
                "at": {"relative": {"after": "raise"}},
            },
        ]
        saved = self.assert_goes_on(household(worker(end_year="2028-05"), end=2032, events=events), 36)
        self.assertEqual(sorted(e.action for e in saved[36].events), ["change_job", "one_time_expense"])


class TestAPlanAtWork(SavedHouseholdCase):
    def test_it_limits_the_deduction_of_an_ira(self):
        """John is an active participant for the year of his deferrals (IRC §219(g)(5)), also when the job ends in May or the
        limit is reached: at this income his IRA contributions are not deducted."""
        plan = {"kind": "401k", "id": "plan", "job": "job", "pretax_balance": 90_000, "pretax_contrib_pct": 30}
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 9_000, "growth_pct": 5}
        for ends in ("2027-05", None):
            john = person(
                "John", "1980-06", [bank(), plan | {"growth_pct": 5}, ira], jobs=[job(240_000, end_year=ends)]
            )
            john["contribution_plans"] = [{"account": "ira", "max_out": True}]
            with self.subTest(job_ends=ends):
                saved = self.assert_goes_on(household(john, end=2029), 6, 11, 17, 18, 23)
                block = saved[18].people[0].year_to_date.us
                self.assertEqual(None if block is None else block.workplace_plan, None if ends is None else True)


class TestAJobAfterRetirement(SavedHouseholdCase):
    def test_it_goes_on(self):
        """John retires at 62 and takes a job at 64, which no retirement age ends."""
        accounts = [bank(200_000), {"kind": "traditional_ira", "id": "ira", "balance": 90_000, "growth_pct": 5}]
        john = person("John", "1965-06", accounts, jobs=[job(90_000)], retire=62)
        again = event("change_job", "john", 2029, 9, new_job=job(80_000, id="next", company="Bargain Ben"))
        saved = self.assert_goes_on(household(john, end=2034, events=[again]), 12, 30, 43, 44, 60)
        self.assertEqual([saved[k].people[0].retirement_age for k in (12, 30, 60)], [62, 100, 100])


class TestTwoPrimaryBankAccounts(SavedHouseholdCase):
    def test_a_widow_with_both_primary_accounts(self):
        """Both spouses' banks were primary: the survivor's own stays the primary one."""
        accounts = [bank(50_000, id="a", primary=True), bank(5_000, id="c")]
        john = person("John", "1956-03", accounts)
        jane = person("Jane", "1958-05", [bank(60_000, id="b", primary=True)], spend=10_000)
        spec = household(john, jane, married=True, events=[event("die", "john", 2027, 3)])
        saved = self.assert_goes_on(spec, 24)
        self.assertEqual([a.id for a in saved[24].people[0].accounts if a.primary], ["b"])


if __name__ == "__main__":
    unittest.main()
