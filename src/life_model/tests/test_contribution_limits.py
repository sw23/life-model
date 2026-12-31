# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The limits a 401(k)'s several kinds of money share. The expected amounts are worked out from the 2026 limits (IRS
Notice 2025-67: deferrals 24,500, catch-up 8,000 or 11,250 at 60-63, annual additions 72,000, plan pay 360,000, Roth
catch-up wages 150,000) and the rules:

* IRC §414(v)(3)(A): a catch-up contribution does not count toward the §415(c) limit; 26 CFR 1.414(v)-1(b)(1)(i): a
  deferral that would pass that limit is one;
* IRC §415(c)(1)(B): the limit is never more than the year's pay; 26 CFR 1.415(f)-1(a)(2): it is one for all the plans of
  an employer;
* Rev. Proc. 2021-30 §6.06(2): over the §415(c) limit, after-tax money is the first to go back;
* IRC §401(a)(17): an employer matches at most the year's compensation limit of pay;
* IRC §414(v)(7): the catch-up of someone the employer paid over the threshold the year before is Roth."""

import unittest
from typing import ClassVar

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.medicare import Medicare
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.household import _round_ira_limit
from ..countries.us.tax.self_employment import self_employed_plan_contribution, self_employment_tax
from ..invariants import check_model
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..work.job import Job, Salary
from ..work.stock import StockGrant, StockPlan, VestingSchedule

CAUSES = {
    "pretax": "pre-tax 401k deferral",
    "roth": "Roth 401k deferral",
    "match": "employer match",
    "after_tax": "after-tax 401k contribution",
}


def _worker(age, salary, *, start=2026, end=2026, checks="strict", bonus_pct=0, **plan):
    """A worker who is ``age`` in the last year, and their 401(k)."""
    model = LifeModel(start_year=start, end_year=end, checks=checks)
    person = Person(Family(model), "Pat", age=age - (end - start), retirement_age=90, spending=Spending(model, 0))
    BankAccount(person, company="Bank", balance=500_000, interest_pct=0)
    job = Job(person, company="Co", salary=Salary(model, base_annual=salary, bonus_pct=bonus_pct))
    return model, person, Job401kAccount(job, growth_pct=0, **plan)


def _paid(model, item, year=2026, month=None):
    """What reached the 401(k)s as ``item`` in ``year`` (or its ``month``)."""
    return sum(
        e.amount
        for e in model.ledger.entries
        if e.cause == CAUSES[item] and e.year == year and (month is None or e.month == month)
    )


def _year(model, year=2026):
    return tuple(round(_paid(model, item, year), 2) for item in ("pretax", "roth", "match", "after_tax"))


class TestCatchUpOutsideAnnualAdditions(unittest.TestCase):
    def test_the_match_keeps_the_room_the_catch_up_does_not_use(self):
        # 200% of 32,500 is 65,000; 72,000 - 24,500 = 47,500 is left for it, whatever the catch-up (11,250 at 61).
        for age, deferral in ((45, 24_500), (52, 32_500), (61, 35_750)):
            with self.subTest(age=age):
                model, _, _ = _worker(age, 300_000, pretax_contrib_pct=15, match_tiers=[(200, 15)])
                model.run()
                self.assertEqual(_year(model), (deferral, 0, 47_500, 0))

    def test_after_tax_money_too(self):
        model, _, _ = _worker(52, 300_000, pretax_contrib_pct=15, after_tax_contrib_pct=40, match_tiers=[(100, 4)])
        model.run()
        self.assertEqual(_year(model), (32_500, 0, 12_000, 72_000 - 24_500 - 12_000))

    def test_a_solo_401k(self):
        # Pub. 560's worksheet on a profit of 385,000: 72,000 with the regular deferral, then the catch-up.
        config = FinancialConfig()
        config = config.year_view(config.tax_year(2026))
        se = self_employment_tax(385_000, 0.0, config)
        for room, total in ((24_500, 72_000), (32_500, 80_000), (35_750, 83_250)):
            with self.subTest(room=room):
                plan = self_employed_plan_contribution(
                    385_000, se.deduction, 25, config, elective_pretax_wanted=room, elective_room=room
                )
                self.assertAlmostEqual(plan.employer, 47_500, places=2)
                self.assertAlmostEqual(plan.employer + plan.elective_pretax, total, places=2)

    def test_the_checker_counts_the_same_way(self):
        model, _, account = _worker(52, 300_000, checks="off", pretax_contrib_pct=15, match_tiers=[(200, 15)])
        LifeEvents(model, [LifeEvent(2026, "extra", lambda: self._add_match(model, account, 500), month=12)])
        model.run()
        over = [v for v in check_model(model) if v.invariant == "contribution_limits"]
        self.assertEqual([round(v.amount, 2) for v in over], [500])

    @staticmethod
    def _add_match(model, account, amount):
        account.receive_match(amount)
        model.ledger.post(amount, "match", to_account=account, source="Co", cause="employer match")


class TestDeferralsOverTheLimitAreCatchUp(unittest.TestCase):
    """24,500 deferred is within the 402(g) limit, and part of it still becomes a catch-up contribution when the year's
    additions would pass 72,000."""

    def test_room_for_the_match(self):
        # 300% of 24,500 is 73,500. 72,000 + the catch-up limit - 24,500 is left for it.
        for age, match in ((45, 47_500), (52, 55_500), (61, 58_750)):
            with self.subTest(age=age):
                model, _, _ = _worker(age, 245_000, pretax_contrib_pct=10, match_tiers=[(300, 10)])
                model.run()
                self.assertEqual(_year(model), (24_500, 0, match, 0))

    def test_room_for_after_tax_money(self):
        for age, defer, after_tax in (
            (45, 10, 72_000 - 24_500 - 9_800),
            (52, 10, 80_000 - 24_500 - 9_800),
            (52, 2, 72_000 - 4_900),  # all of the 4,900 deferred is catch-up; the match is 4,900
        ):
            with self.subTest(age=age, defer=defer):
                model, _, _ = _worker(
                    age, 245_000, pretax_contrib_pct=defer, after_tax_contrib_pct=50, match_tiers=[(100, 4)]
                )
                model.run()
                self.assertEqual(_year(model), (245 * 10 * defer, 0, 2_450 * min(defer, 4), after_tax))

    def test_a_high_earners_only_when_they_are_roth(self):
        # IRC §414(v)(7)(A): their catch-up contributions have to be Roth.
        for pretax, roth, room in ((10, 0, 72_000), (8, 2, 72_000 + 4_900), (5, 5, 80_000)):
            with self.subTest(roth=roth):
                model, _, _ = _worker(
                    52, 245_000, start=2025, pretax_contrib_pct=pretax, roth_contrib_pct=roth, after_tax_contrib_pct=50
                )
                model.run()
                self.assertEqual(_year(model), (2_450 * pretax, 2_450 * roth, 0, room - 24_500))

    def test_a_solo_401k(self):
        config = FinancialConfig()
        config = config.year_view(config.tax_year(2026))
        for catch_up, employer in ((0, 47_500), (8_000, 55_500)):
            with self.subTest(catch_up=catch_up):
                plan = self_employed_plan_contribution(
                    385_000, 20_000, 25, config, elective_pretax_wanted=24_500, elective_room=24_500, catch_up=catch_up
                )
                self.assertEqual((plan.elective_pretax, plan.employer), (24_500, employer))


class TestNoMoreThanThePay(unittest.TestCase):
    def test_after_tax_money_leaves_room_for_the_match(self):
        # 60,000 of pay: 24,500 deferred, 3,000 matched, 32,500 left. With a 6,000 bonus, 66,000 - 24,500 - 3,300.
        for bonus, match, after_tax in ((0, 3_000, 32_500), (10, 3_300, 38_200)):
            with self.subTest(bonus=bonus):
                model, _, _ = _worker(
                    45,
                    60_000,
                    bonus_pct=bonus,
                    bonus_is_plan_pay=True,
                    pretax_contrib_pct=50,
                    after_tax_contrib_pct=100,
                    match_tiers=[(100, 5)],
                )
                model.run()
                self.assertEqual(_year(model), (24_500, 0, match, after_tax))

    def test_a_part_time_job_deferred_whole(self):
        # At 45 the deferrals are all of the 20,000. At 52, 8,000 of them is catch-up, which leaves room for the match.
        for age, match in ((45, 0), (52, 1_000)):
            with self.subTest(age=age):
                model, _, _ = _worker(age, 20_000, pretax_contrib_pct=100, match_tiers=[(100, 5)])
                model.run()
                self.assertEqual(_year(model), (20_000, 0, match, 0))

    def test_a_job_of_half_a_year(self):
        # Six months at 5,000 are the year's pay: 30,000.
        model, person, _ = _worker(45, 0)
        job = Job(person, company="Half", salary=Salary(model, base_annual=60_000), end_year="2026-06")
        Job401kAccount(job, pretax_contrib_pct=50, after_tax_contrib_pct=100, match_tiers=[(100, 5)], growth_pct=0)
        model.run()
        self.assertEqual(_year(model), (15_000, 0, 1_500, 13_500))

    def test_the_worksheet_of_the_self_employed(self):
        # Pub. 560 with 30,000 of net earnings (step 3): 24,500 deferred (step 9) leaves 5,500 (11), half of it 2,750 (12)
        # for the employer's part, less than 20% of 30,000 (7). The most in all is 27,250 (19), not 30,000.
        config = FinancialConfig()
        config = config.year_view(config.tax_year(2026))
        plan = self_employed_plan_contribution(
            30_000, 0, 25, config, elective_pretax_wanted=30_000, elective_room=24_500, catch_up=0
        )
        self.assertEqual((plan.elective_pretax, plan.employer), (24_500, 2_750))
        # At 52 the catch-up is outside that half, and all of it together is not more than the earnings.
        plan = self_employed_plan_contribution(
            30_000, 0, 25, config, elective_pretax_wanted=24_500, elective_room=32_500, catch_up=8_000
        )
        self.assertEqual((plan.elective_pretax, plan.employer), (24_500, 5_500))


class TestOneEmployer(unittest.TestCase):
    """A person's jobs at the same company are one employer."""

    @staticmethod
    def _second_job(model, person, salary, *, company="Co", start=None, **plan):
        job = Job(person, company=company, salary=Salary(model, base_annual=salary), start_year=start)
        return Job401kAccount(job, growth_pct=0, **plan)

    def test_the_wages_of_all_jobs_count_for_the_roth_catch_up(self):
        # 26 CFR 1.414(v)-2(b)(4)(i): 85,000 until June 2025 and 100,000 after a promotion are over 150,000 in all.
        for company, catch_up in (("Co", 8_000), ("Other", 0)):
            with self.subTest(company=company):
                model, person, first = _worker(55, 170_000, start=2025, pretax_contrib_pct=20)
                first.job.end = (2025, 6)
                self._second_job(model, person, 200_000, company=company, start="2025-07", pretax_contrib_pct=20)
                model.run()
                self.assertEqual(_year(model), (32_500 - catch_up, catch_up, 0, 0))

    def test_the_pretax_deferrals_of_all_jobs_count_for_it(self):
        # 24,500 deferred by June: the rest of the year is catch-up, in the second plan too.
        model, person, first = _worker(55, 245_000, start=2025, pretax_contrib_pct=20)
        first.job.end = (2026, 6)
        second = self._second_job(model, person, 245_000, start="2026-07", pretax_contrib_pct=20)
        model.run()
        self.assertEqual((second.pretax_balance, second.roth_balance), (0, 8_000))

    def test_one_limit_for_both_plans(self):
        plan = {"pretax_contrib_pct": 10, "after_tax_contrib_pct": 60, "match_tiers": [(100, 4)]}
        for start, end, match in (("2026-07", (2026, 6), 12_000), (None, None, 24_000)):
            for company, limits in (("Co", 1), ("Other", 2)):
                with self.subTest(start=start, company=company):
                    model, person, first = _worker(45, 300_000, **plan)
                    first.job.end = end
                    self._second_job(model, person, 300_000, company=company, start=start, **plan)
                    model.run()
                    paid = _year(model)
                    self.assertEqual(paid[0], 24_500)
                    self.assertEqual(paid[3], limits * 72_000 - 24_500 - paid[2])
                    if start is not None:
                        self.assertEqual(paid[2], match)

    def test_after_tax_money_goes_back_from_the_first_plan(self):
        # Nobody expects the second job, and the first plan has taken 72,000 by June. The second then takes 24,500 of
        # deferrals and matches 6,000.
        model, person, first = _worker(45, 300_000, after_tax_contrib_pct=60)

        def change_jobs():
            first.job.retire()
            self._second_job(model, person, 300_000, pretax_contrib_pct=50, match_tiers=[(100, 4)])

        LifeEvents(model, [LifeEvent(2026, "promotion", change_jobs, month=7)])
        model.run()
        self.assertEqual(_year(model), (24_500, 0, 6_000, 72_000 - 24_500 - 6_000))
        self.assertAlmostEqual(first.after_tax_balance, 41_500, places=2)

    def test_the_checker_adds_them_up(self):
        model, person, _ = _worker(45, 300_000, checks="off", after_tax_contrib_pct=60)
        self._second_job(model, person, 300_000)
        second = person.jobs[-1].retirement_account
        LifeEvents(
            model,
            [LifeEvent(2026, "extra", TestCatchUpOutsideAnnualAdditions._add_match, model, second, 500, month=12)],
        )
        model.run()
        (over,) = [v for v in check_model(model) if v.invariant == "contribution_limits"]
        self.assertEqual((round(over.amount, 2), over.account), (500, None))


class TestAfterTaxMoneyComesLast(unittest.TestCase):
    def test_deferrals_and_the_match_come_first(self):
        # 72,000 - 24,500 deferred - 12,000 matched (100% of 4% of 300,000) = 35,500, however much is asked for.
        for percent in (12, 30, 50, 90):
            for true_up in (True, False):
                with self.subTest(percent=percent, true_up=true_up):
                    model, _, _ = _worker(
                        45,
                        300_000,
                        # Spread evenly, so that a plan without a true-up matches all year.
                        pretax_contrib_pct=24_500 / 3_000,
                        after_tax_contrib_pct=percent,
                        match_tiers=[(100, 4)],
                        match_true_up=true_up,
                    )
                    model.run()
                    self.assertEqual(_year(model), (24_500, 0, 12_000, 35_500))
                    # The match is paid every month, and nothing is taken back.
                    self.assertEqual([round(_paid(model, "match", month=m), 2) for m in range(1, 13)], [1_000] * 12)
                    self.assertGreaterEqual(min(_paid(model, "after_tax", month=m) for m in range(1, 13)), 0)

    def test_a_request_with_room_is_met(self):
        model, _, _ = _worker(45, 300_000, pretax_contrib_pct=10, after_tax_contrib_pct=5, match_tiers=[(100, 4)])
        model.run()
        self.assertEqual(_year(model), (24_500, 0, 12_000, 15_000))

    def test_the_maximum_leaves_room_for_the_match(self):
        for start in (None, "2026-07"):
            with self.subTest(start=start):
                model, person, account = _worker(45, 300_000, pretax_contrib_pct=10, match_tiers=[(100, 4)])
                person.add_contribution_plan(
                    ContributionPlan(account, amount_annual="max", source="payroll", bucket="after_tax", start=start)
                )
                if start is None:
                    self.assertAlmostEqual(account.after_tax_contrib_percent, 11.84)  # 35,500 / 300,000, rounded up
                model.run()
                self.assertEqual(_year(model), (24_500, 0, 12_000, 35_500))

    def test_the_maximum_of_both(self):
        for order in (("pretax", "after_tax"), ("after_tax", "pretax")):
            with self.subTest(order=order):
                model, person, account = _worker(45, 300_000, match_tiers=[(100, 4)])
                for bucket in order:
                    person.add_contribution_plan(
                        ContributionPlan(account, amount_annual="max", source="payroll", bucket=bucket)
                    )
                model.run()
                self.assertEqual(_year(model), (24_500, 0, 12_000, 35_500))

    def test_a_bonus_still_to_come_is_counted(self):
        # Plan pay 300,000 + a 60,000 bonus in March: a match of 14,400.
        model, _, _ = _worker(
            45,
            300_000,
            bonus_pct=20,
            bonus_is_plan_pay=True,
            pretax_contrib_pct=8,
            after_tax_contrib_pct=90,
            match_tiers=[(100, 4)],
        )
        model.run()
        self.assertEqual(_year(model), (24_500, 0, 14_400, 72_000 - 24_500 - 14_400))
        self.assertGreaterEqual(min(_paid(model, "after_tax", month=m) for m in range(1, 13)), 0)

    def test_after_tax_money_goes_back_when_deferrals_start_late(self):
        # Nothing is deferred until October, so the after-tax money reaches 72,000. Then 24,500 is deferred and matched
        # with 12,000 (the December true-up), and that much after-tax money is returned.
        for converted in (False, True):
            with self.subTest(converted=converted):
                model, _, account = _worker(
                    45,
                    300_000,
                    after_tax_contrib_pct=50,
                    match_tiers=[(100, 4)],
                    in_plan_roth_conversion=converted,
                    roth_basis=0,
                )
                LifeEvents(model, [LifeEvent(2026, "defer", account.set_election, "pretax", 50, month=10)])
                model.run()
                self.assertEqual(_year(model), (24_500, 0, 12_000, 35_500))
                self.assertAlmostEqual(account.pretax_balance, 36_500, places=2)
                self.assertAlmostEqual(
                    account.roth_balance if converted else account.after_tax_balance, 35_500, places=2
                )
                self.assertAlmostEqual(account.roth_basis if converted else account.after_tax_basis, 35_500, places=2)

    def test_no_more_goes_back_than_the_account_holds(self):
        model, _, account = _worker(45, 300_000, checks="off", after_tax_contrib_pct=50, match_tiers=[(100, 4)])

        def spend_and_defer():
            account.distribute_after_tax(70_000)
            account.set_election("pretax", 50)

        LifeEvents(model, [LifeEvent(2026, "defer", spend_and_defer, month=10)])
        model.run()
        self.assertEqual(account.after_tax_balance, 0)

    def test_deferrals_after_a_large_match_do_not_pass_the_limit(self):
        # 300% of a 10% deferral of 240,000 fills the limit in nine months; the later deferrals take the match's place.
        model, _, _ = _worker(45, 240_000, pretax_contrib_pct=10, match_tiers=[(300, 10)], match_true_up=False)
        model.run()
        self.assertEqual(_year(model), (24_000, 0, 48_000, 0))


class TestMatchOnPlanPay(unittest.TestCase):
    def test_pay_over_the_compensation_limit_is_not_matched(self):
        for salary, defer, tiers, match in (
            (500_000, 10, [(100, 5)], 18_000),  # 5% of 360,000
            (1_000_000, 10, [(50, 6)], 10_800),  # half of 6% of 360,000
            (360_000, 10, [(100, 5)], 18_000),
            (300_000, 10, [(100, 5)], 15_000),
        ):
            with self.subTest(salary=salary):
                model, _, _ = _worker(45, salary, pretax_contrib_pct=defer, match_tiers=tiers)
                model.run()
                self.assertEqual(_year(model), (24_500, 0, match, 0))

    def test_without_a_true_up_the_match_stops_when_the_years_pay_reaches_the_limit(self):
        # 40,000 a month: nine months of pay reach 360,000. The deferral goes on (4% of 480,000).
        model, _, _ = _worker(45, 480_000, pretax_contrib_pct=4, match_tiers=[(100, 4)], match_true_up=False)
        model.run()
        self.assertEqual(_year(model), (19_200, 0, 14_400, 0))
        self.assertEqual([round(_paid(model, "match", month=m), 2) for m in (9, 10, 12)], [1_600, 0, 0])

    def test_a_month_partly_over_the_limit(self):
        # 50,000 a month: the eighth paycheck counts for 10,000.
        model, _, _ = _worker(45, 600_000, pretax_contrib_pct=4, match_tiers=[(100, 4)], match_true_up=False)
        model.run()
        self.assertEqual([round(_paid(model, "match", month=m), 2) for m in (7, 8, 9)], [2_000, 400, 0])

    def test_the_limit_of_each_published_year(self):
        config = FinancialConfig()
        limits = {year: config.tax_year(year).compensation_limit for year in range(2022, 2027)}
        self.assertEqual(limits, {2022: 305_000, 2023: 330_000, 2024: 345_000, 2025: 350_000, 2026: 360_000})


class TestRothCatchUp(unittest.TestCase):
    def test_a_high_earners_catch_up_is_roth(self):
        for age, catch_up in ((45, 0), (55, 8_000), (61, 11_250), (64, 8_000)):
            with self.subTest(age=age):
                model, _, _ = _worker(age, 250_000, start=2025, pretax_contrib_pct=20)
                model.run()
                self.assertEqual(_year(model), (24_500, catch_up, 0, 0))

    def test_it_is_taxed(self):
        model, _, _ = _worker(55, 250_000, start=2025, pretax_contrib_pct=20)
        frame = model.run().tax_returns_frame().set_index("year")
        self.assertAlmostEqual(frame.loc[2026, "agi"], 250_000 - 24_500, places=2)

    def test_the_wages_must_be_over_the_threshold(self):
        for salary, catch_up in ((150_000, 0), (150_012, 8_000)):
            with self.subTest(salary=salary):
                model, _, _ = _worker(55, salary, start=2025, pretax_contrib_pct=30)
                model.run()
                self.assertEqual(_year(model), (32_500 - catch_up, catch_up, 0, 0))

    def test_roth_deferrals_already_made_count(self):
        # 26 CFR 1.414(v)-2(b)(1), (d) example 6: Roth deferrals made before the limit is reached count.
        model, _, _ = _worker(55, 250_000, start=2025, pretax_contrib_pct=8, roth_contrib_pct=5)
        model.run()
        self.assertEqual(_year(model), (20_000, 12_500, 0, 0))
        model, _, _ = _worker(55, 250_000, start=2025, pretax_contrib_pct=18, roth_contrib_pct=2)
        model.run()
        self.assertEqual(_year(model), (24_500, 8_000, 0, 0))

    def test_not_before_2026(self):
        # IRS Notice 2023-62: plans were treated as compliant through 2025.
        model, _, _ = _worker(55, 250_000, start=2024, end=2025, pretax_contrib_pct=20)
        model.run()
        self.assertEqual(_year(model, 2025), (31_000, 0, 0, 0))

    def test_not_in_the_first_year_with_an_employer(self):
        model, person, _ = _worker(55, 250_000, start=2025, end=2026, pretax_contrib_pct=0)
        new = Job(person, company="New", salary=Salary(model, base_annual=250_000), start_year=2026)
        account = Job401kAccount(new, pretax_contrib_pct=20, growth_pct=0)
        model.run()
        self.assertEqual((account.pretax_balance, account.roth_balance), (32_500, 0))

    def test_each_employers_plan_is_judged_by_its_own_deferrals(self):
        # Two employers paid 300,000 each. Neither plan takes more than 24,500, so neither holds a catch-up contribution
        # (26 CFR 1.414(v)-1(b)(1)), though the owner defers 32,500 in all. Each plan has its own 72,000.
        model, person, first = _worker(
            55, 300_000, start=2025, pretax_contrib_pct=10, after_tax_contrib_pct=50, match_tiers=[(100, 4)]
        )
        job = Job(person, company="Two", salary=Salary(model, base_annual=300_000))
        Job401kAccount(job, pretax_contrib_pct=10, after_tax_contrib_pct=50, match_tiers=[(100, 4)], growth_pct=0)
        model.run()
        self.assertEqual(_year(model), (32_500, 0, 24_000, 2 * 72_000 - 32_500 - 24_000))
        self.assertEqual(first.roth_balance, 0)

    def test_not_in_a_runs_first_year(self):
        model, _, _ = _worker(55, 250_000, pretax_contrib_pct=20)
        model.run()
        self.assertEqual(_year(model), (32_500, 0, 0, 0))

    def test_a_stock_vest_is_wages(self):
        # 120,000 of salary and 40,000 of vested stock in 2025.
        model, _, account = _worker(55, 120_000, start=2025, pretax_contrib_pct=30)
        StockPlan(account.job, growth_pct=0, existing_grants=[StockGrant(40_000, 2024, VestingSchedule((1.0,)))])
        model.run()
        self.assertEqual(account.job.payroll_wages_in(2025), 160_000)
        self.assertEqual(_year(model), (24_500, 8_000, 0, 0))

    def test_the_threshold_is_projected_down_to_5000(self):
        config = FinancialConfig()
        self.assertEqual(
            [config.tax_year(y).roth_catch_up_wage_threshold for y in (2025, 2026, 2027)], [None, 150_000, 155_000]
        )
        # 26 CFR 1.414(v)-2(a)(3): an increase is rounded to the next lower multiple of 5,000.
        self.assertEqual(config.tax_year(2029, inflation_factor=1.06).roth_catch_up_wage_threshold, 160_000)


class TestTheCheckerAfterADeath(unittest.TestCase):
    """What somebody contributed before they died is held to their own limits, at the age they would have reached that
    year (26 CFR 1.414(v)-1(g)(3) for the 401(k)), whoever has the account now. Limits for 2026: 401(k) 24,500, and
    8,000 more from 50 or 11,250 at 60-63; IRA 7,500, and 1,100 from 50 (IRS Notice 2025-67); HSA 4,400, and 1,000 from
    55 (Rev. Proc. 2025-19, IRC §223(b)(3))."""

    LIMITS: ClassVar = {
        "401k": {49: 24_500, 50: 32_500, 60: 35_750, 63: 35_750, 64: 32_500},
        "ira": {49: 7_500, 50: 8_600, 60: 8_600, 63: 8_600, 64: 8_600},
        "roth": {49: 7_500, 50: 8_600, 60: 8_600, 63: 8_600, 64: 8_600},
        "hsa": {49: 4_400, 50: 4_400, 60: 5_400, 63: 5_400, 64: 5_400},
    }
    KINDS: ClassVar = {"ira": TraditionalIRA, "roth": RothIRA, "hsa": HealthSavingsAccount}

    def _run(self, kind, age, heir, heir_age, *, extra=0.0, checks="strict", match=0.0):
        """Kim and Lee each contribute the most they may by February and Kim, ``age``, dies in November, leaving all
        to Lee, ``heir`` ("spouse" or "other"). ``extra`` goes into Kim's account over the limit."""
        model = LifeModel(start_year=2026, end_year=2027, seed=1, checks=checks)
        family = Family(model)
        people = [Person(family, name, a, 90, Spending(model, 0)) for name, a in (("Kim", age), ("Lee", heir_age))]
        events = []
        for person in people:
            BankAccount(person, company="Bank", balance=500_000, interest_pct=0)
            if kind == "401k":
                job = Job(person, company=f"{person.name}'s", salary=Salary(model, base_annual=300_000))
                account = Job401kAccount(job, pretax_contrib_pct=20, growth_pct=0, match_tiers=[(match, 20)])
            else:
                account = self.KINDS[kind](person, balance=0, growth_pct=0)
                events.append(LifeEvent(2026, "pay in", lambda account=account: account.contribute(50_000), month=2))
            if person is people[0] and extra:
                events.append(LifeEvent(2026, "extra", lambda a=account: self._over(model, a, extra), month=3))
        kim, lee = people
        if heir == "spouse":
            kim.get_married(lee)
        LifeEvents(model, [*events, LifeEvent(2026, "death", kim.die, month=11)])
        model.run()
        paid = sum(e.amount for e in model.ledger.entries if e.kind == "contribution" and e.agent_id == kim.unique_id)
        return model, kim, paid

    @staticmethod
    def _over(model, account, amount):
        if isinstance(account, Job401kAccount):
            account.pretax_balance += amount
        else:
            account.balance += amount
        model.ledger.post(amount, "contribution", to_account=account, source="test", agent=account.person)

    def test_a_full_contribution_is_within_the_limit(self):
        for kind, limits in self.LIMITS.items():
            for age, limit in limits.items():
                for heir in ("spouse", "other"):
                    for heir_age in (40, 62):
                        with self.subTest(kind=kind, age=age, heir=heir, heir_age=heir_age):
                            model, _, paid = self._run(kind, age, heir, heir_age)
                            self.assertAlmostEqual(paid, limit, places=2)
                            self.assertEqual(check_model(model), [])

    def test_the_catch_up_stays_outside_annual_additions(self):
        # A match that fills 72,000 beside 24,500 of regular deferrals; the catch-up is the decedent's, not the heir's.
        for heir in ("spouse", "other"):
            for heir_age in (40, 62):
                with self.subTest(heir=heir, heir_age=heir_age):
                    model, _, _ = self._run("401k", 61, heir, heir_age, match=200)
                    self.assertEqual(check_model(model), [])

    def test_an_excess_is_still_found_and_named(self):
        for kind, message in (("401k", "401(k) elective"), ("ira", "IRA"), ("hsa", "HSA")):
            with self.subTest(kind=kind):
                # A younger heir, whose limit is lower, and one with a higher limit than Kim's.
                for age, heir_age in ((60, 40), (49, 62)):
                    model, kim, _ = self._run(kind, age, "spouse", heir_age, extra=300, checks="off")
                    found = [v for v in check_model(model) if v.invariant == "contribution_limits"]
                    # Kim has no pay, so what is left of the 300 in the IRA is over the compensation too.
                    (over,) = [v for v in found if "compensation" not in v.message]
                    self.assertTrue(over.message.startswith(message), over.message)
                    self.assertAlmostEqual(over.amount, 300, places=2)
                    self.assertEqual((over.year, over.person_id), (2026, kim.unique_id))

    def test_a_spouse_on_medicare_takes_the_hsa_over(self):
        # Kim had a year of coverage; that Lee is no eligible individual (IRC §223(b)(7)) says nothing about Kim's.
        model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict")
        family = Family(model)
        kim, lee = (Person(family, name, a, 90, Spending(model, 0)) for name, a in (("Kim", 60), ("Lee", 70)))
        for person in (kim, lee):
            BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        kim.get_married(lee)
        Medicare(lee)
        hsa = HealthSavingsAccount(kim, balance=0, growth_pct=0)
        events = [LifeEvent(2026, "pay in", lambda: hsa.contribute(5_400), month=2)]
        LifeEvents(model, [*events, LifeEvent(2026, "death", kim.die, month=11)])
        model.run()
        self.assertIs(hsa.person, lee)
        self.assertEqual(check_model(model), [])


class TestPhasedOutIRALimit(unittest.TestCase):
    def test_an_exact_multiple_of_ten_stays(self):
        # IRC §219(g)(2)(C); Pub. 590-A Worksheet 1-2: rounded up only when it is not a multiple of 10.
        for amount, limit in ((3_500, 3_500), (3_500.0000000001, 3_500), (3_499.9999999999, 3_500), (3_500.01, 3_510)):
            with self.subTest(amount=amount):
                self.assertEqual(_round_ira_limit(amount), limit)
        self.assertEqual([_round_ira_limit(amount) for amount in (0, 1e-10, 50)], [0, 0, 200])


if __name__ == "__main__":
    unittest.main()
