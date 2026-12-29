# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The limits a 401(k)'s several kinds of money share. The expected amounts are worked out from the 2026 limits (IRS
Notice 2025-67: deferrals 24,500, catch-up 8,000 or 11,250 at 60-63, annual additions 72,000, plan pay 360,000, Roth
catch-up wages 150,000) and the rules:

* IRC §414(v)(3)(A): a catch-up contribution does not count toward the §415(c) limit;
* Rev. Proc. 2021-30 §6.06(2): over the §415(c) limit, after-tax money is the first to go back;
* IRC §401(a)(17): an employer matches at most the year's compensation limit of pay;
* IRC §414(v)(7): the catch-up of someone the employer paid over the threshold the year before is Roth."""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.job401k import Job401kAccount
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
        self.assertEqual([config.tax_year(y).roth_catch_up_wage_threshold for y in (2025, 2026)], [None, 150_000])
        # 26 CFR 1.414(v)-2(a)(3): an increase is rounded to the next lower multiple of 5,000.
        self.assertEqual(config.tax_year(2028, inflation_factor=1.06).roth_catch_up_wage_threshold, 155_000)


class TestPhasedOutIRALimit(unittest.TestCase):
    def test_an_exact_multiple_of_ten_stays(self):
        # IRC §219(g)(2)(C); Pub. 590-A Worksheet 1-2: rounded up only when it is not a multiple of 10.
        for amount, limit in ((3_500, 3_500), (3_500.0000000001, 3_500), (3_499.9999999999, 3_500), (3_500.01, 3_510)):
            with self.subTest(amount=amount):
                self.assertEqual(_round_ira_limit(amount), limit)
        self.assertEqual([_round_ira_limit(amount) for amount in (0, 1e-10, 50)], [0, 0, 200])


if __name__ == "__main__":
    unittest.main()
