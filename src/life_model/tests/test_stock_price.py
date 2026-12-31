# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The price of an employer's stock over time: what a purchase plan's lookback, a grant's first vest and an option see of
it, from the first month of the run and for a job that starts later."""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..economy import EconomyModel
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_model, spec_from_model
from ..work.job import Job, Salary
from ..work.stock import ESPP, StockGrant, StockOption, StockPlan, VestingSchedule
from .spec_helpers import fixture_config


def _job(start: str = "2026-01", end_year: int = 2030, job_start: "int | str | None" = None) -> Job:
    model = LifeModel(start=start, end_year=end_year, seed=1, checks="strict", config=fixture_config())
    person = Person(Family(model), "Alex", 40, 65, Spending(model, base_annual=0))
    BankAccount(person, company="Bank", balance=100000, interest_pct=0)
    return Job(person, company="Acme", salary=Salary(model, base_annual=120000, raise_pct=0), start_year=job_start)


def _discounts(plan: ESPP, months: int) -> dict[tuple[int, int], float]:
    """The discount of each purchase in the next ``months`` months, by its month."""
    model, found = plan.model, {}
    for _ in range(months):
        when, before = (model.year, model.month), plan.discount_total
        model.step()
        if plan.discount_total != before:
            found[when] = plan.discount_total - before
    return found


def _discount(set_aside: float, growth: float) -> float:
    """What a 15% discount on the price at the offering's start gives when the stock grew by ``growth`` since."""
    return set_aside * (growth / 0.85 - 1)


class TestPurchasePlanLookback(unittest.TestCase):
    """10% of 10,000 a month is set aside, and the stock grows 12% a year."""

    def _plan(self, job: Job, growth_pct: float | None = 12) -> ESPP:
        return ESPP(job, contribution_pct=10, lookback=True, growth_pct=growth_pct)

    def _assert_discounts(self, found: dict, expected: dict) -> None:
        self.assertEqual(list(found), list(expected))
        for when, amount in expected.items():
            self.assertAlmostEqual(found[when], amount, places=6, msg=str(when))

    def test_the_first_purchase_looks_back_to_the_first_month(self):
        half = _discount(6000, 1.12 ** (6 / 12))
        found = _discounts(self._plan(_job()), 24)
        first = _discount(6000, 1.12 ** (5 / 12))  # January to June: 1,400.14
        self.assertAlmostEqual(first, 1400.14, places=2)
        self._assert_discounts(found, {(2026, 6): first, (2026, 12): half, (2027, 6): half, (2027, 12): half})

    def test_a_run_from_july(self):
        found = _discounts(self._plan(_job("2026-07")), 12)
        self._assert_discounts(
            found, {(2026, 12): _discount(6000, 1.12 ** (5 / 12)), (2027, 6): _discount(6000, 1.12 ** (6 / 12))}
        )

    def test_a_job_that_starts_later_offers_the_stock_from_its_first_month(self):
        found = _discounts(self._plan(_job(job_start="2028-04")), 36)
        self._assert_discounts(
            found, {(2028, 6): _discount(3000, 1.12 ** (2 / 12)), (2028, 12): _discount(6000, 1.12 ** (6 / 12))}
        )

    def test_each_year_grows_at_its_own_rate(self):
        # 20% in 2026, -10% in 2027: from December to June the price moves by a month of the one and five of the other.
        rates = {2026: 20.0, 2027: -10.0}
        rate = lambda economy, year=None, **_: rates[economy.model.year if year is None else year]
        with mock.patch.object(EconomyModel, "equity_return", rate):
            found = _discounts(self._plan(_job(), growth_pct=None), 24)
        self.assertLess(1.2 ** (1 / 12) * 0.9 ** (5 / 12), 1)  # so June buys at June's price
        self._assert_discounts(
            found,
            {
                (2026, 6): _discount(6000, 1.2 ** (5 / 12)),
                (2026, 12): _discount(6000, 1.2 ** (6 / 12)),
                (2027, 6): _discount(6000, 1),
                (2027, 12): _discount(6000, 1),
            },
        )

    def test_a_change_of_growth_leaves_the_years_before_it_alone(self):
        plan = self._plan(_job())
        change = lambda: setattr(plan, "growth_pct", 24.0)
        LifeEvents(plan.model, [LifeEvent(2027, "The stock grows faster", change, month=2)])
        found = _discounts(plan, 18)
        june = _discount(6000, 1.12 ** (1 / 12) * 1.24 ** (5 / 12))  # a month of 2026 and five of 2027
        self.assertAlmostEqual(june, 1793.98, places=2)
        self.assertAlmostEqual(found[2027, 6], june, places=6)

    def test_the_index_can_be_set(self):
        plan = self._plan(_job())
        plan.price_index *= 0.5
        self.assertEqual(plan.price_index, 0.5)
        for _ in range(12):
            plan.model.step()
        self.assertAlmostEqual(plan.price_index, 0.5 * 1.12)


class TestStockPlanPrice(unittest.TestCase):
    """The stock grows 10% a year."""

    def _vests(self, plan: StockPlan) -> dict[int, float]:
        model, found = plan.model, {}
        while model.running:
            year = model.year
            model.step()
            if plan.stat_stock_vested:
                found[year] = plan.stat_stock_vested
        return found

    @staticmethod
    def _exercised(plan: StockPlan) -> dict[int, float]:
        """What the plan's options paid, by year."""
        return {e.year: e.amount for e in plan.model.ledger.entries if "exercise" in (e.cause or "")}

    def _assert_vests(self, plan: StockPlan, expected: dict[int, float]) -> None:
        found = self._vests(plan)
        self.assertEqual(list(found), list(expected))
        for year, amount in expected.items():
            self.assertAlmostEqual(found[year], amount, places=6, msg=str(year))

    def test_a_sign_on_grant_has_grown_a_year_at_its_first_vest(self):
        plan = StockPlan(_job(), signon_value=40000, growth_pct=10)
        self._assert_vests(plan, {2026 + n: 10000 * 1.1**n for n in (1, 2, 3, 4)})

    def test_an_existing_grant_vests_at_the_statements_value(self):
        grant = StockGrant(
            value_at_grant=80000, grant_year=2024, schedule=VestingSchedule([0.25] * 4), unvested_value=90000
        )
        self._assert_vests(
            StockPlan(_job(), growth_pct=10, existing_grants=[grant]), {2026: 30000, 2027: 33000, 2028: 36300}
        )

    def test_an_option_is_worth_its_value_in_the_first_year(self):
        for year, growth in ((2026, 1.0), (2027, 1.1)):
            with self.subTest(year=year):
                option = StockOption("nso", year, exercise_cost=10000, value=50000, sell_at_exercise=True)
                plan = StockPlan(_job(end_year=2027), growth_pct=10, options=[option])
                plan.model.run()
                vests = [e for e in plan.model.ledger.entries if e.kind == "vest"]
                self.assertEqual([e.year for e in vests], [year])
                self.assertAlmostEqual(vests[0].amount, 50000 * growth - 10000)

    def test_a_change_of_growth_leaves_an_options_earlier_years_alone(self):
        # 50,000 grows 10% in 2026 and in 2027, and then not at all.
        option = StockOption("nso", 2030, exercise_cost=0, value=50000, sell_at_exercise=True)
        plan = StockPlan(_job(), growth_pct=10, options=[option])
        change = lambda: setattr(plan, "growth_rate", 0.0)
        LifeEvents(plan.model, [LifeEvent(2028, "The stock stops growing", change, month=1)])
        plan.model.run()
        self.assertAlmostEqual(self._exercised(plan)[2030], 60500)

    def test_an_event_can_halve_the_price(self):
        plan = StockPlan(_job(end_year=2027), signon_value=40000, growth_pct=0)
        halve = lambda: setattr(plan, "price_index", plan.price_index * 0.5)
        LifeEvents(plan.model, [LifeEvent(2026, "The stock halves", halve, month=6)])
        self._assert_vests(plan, {2027: 5000})

    def test_a_run_from_july_values_its_grants_and_options_in_july(self):
        # Half a year of growth to the first January, 1.1 ** (6 / 12), and a year to each later one.
        half = 1.1 ** (6 / 12)
        grant = StockGrant(
            value_at_grant=80000, grant_year=2024, schedule=VestingSchedule([0.25] * 4), unvested_value=60000
        )
        plan = StockPlan(_job("2026-07"), growth_pct=10, existing_grants=[grant])
        self.assertAlmostEqual(plan.unvested_value, 60000)
        self.assertAlmostEqual(30000 * half, 31464.27, places=2)
        self._assert_vests(plan, {2027: 30000 * half, 2028: 30000 * half * 1.1})

        unvalued = StockGrant(value_at_grant=80000, grant_year=2024, schedule=VestingSchedule([0.25] * 4))
        plan = StockPlan(_job("2026-07"), growth_pct=10, existing_grants=[unvalued])
        self._assert_vests(plan, {2027: 20000 * half, 2028: 20000 * half * 1.1})

        plan = StockPlan(_job("2026-07"), signon_value=40000, growth_pct=10)
        self._assert_vests(plan, {2027 + n: 10000 * half * 1.1**n for n in range(4)})

        option = StockOption("nso", 2027, exercise_cost=0, value=50000, sell_at_exercise=True)
        plan = StockPlan(_job("2026-07"), growth_pct=10, options=[option])
        plan.model.run()
        self.assertAlmostEqual(self._exercised(plan)[2027], 50000 * half)
        self.assertAlmostEqual(50000 * half, 52440.44, places=2)

    def test_a_run_from_july_exercises_and_grants_at_julys_price(self):
        # The run's first month is when its first year's options are exercised and refreshers are made.
        option = StockOption("nso", 2026, exercise_cost=0, value=50000, sell_at_exercise=True)
        plan = StockPlan(
            _job("2026-07", end_year=2027),
            growth_pct=10,
            refresher_value=40000,
            refresher_start_year=0,
            options=[option],
        )
        self._assert_vests(plan, {2027: 10000 * 1.1 ** (6 / 12)})
        self.assertAlmostEqual(self._exercised(plan)[2026], 50000)

    def test_a_change_of_growth_in_the_first_year_leaves_the_starting_value_alone(self):
        # 40,000 in July 2026; from September the stock no longer grows.
        plan = StockPlan(_job("2026-07"), signon_value=40000, growth_pct=10)
        change = lambda: setattr(plan, "growth_rate", 0.0)
        LifeEvents(plan.model, [LifeEvent(2026, "The stock stops growing", change, month=9)])
        self._assert_vests(plan, {2027 + n: 10000 for n in range(4)})

    def test_a_household_saved_in_any_month_vests_and_exercises_the_same(self):
        def plan(start: str) -> StockPlan:
            four_years = VestingSchedule([0.25] * 4)
            return StockPlan(
                _job(start, end_year=2032),
                signon_value=40000,
                refresher_value=20000,
                growth_pct=10,
                existing_grants=[
                    StockGrant(value_at_grant=80000, grant_year=2024, schedule=four_years, unvested_value=60000),
                    StockGrant(value_at_grant=20000, grant_year=2025, schedule=four_years),
                ],
                options=[
                    StockOption("nso", 2028, exercise_cost=10000, value=50000, sell_at_exercise=True),
                    StockOption("nso", 2030, exercise_cost=0, value=30000, sell_at_exercise=True),
                ],
            )

        for start in ("2026-01", "2026-07"):
            whole = plan(start)
            vested = self._vests(whole)
            exercised = self._exercised(whole)
            self.assertEqual(list(exercised), [2028, 2030])
            for months in (0, 1, 3, 5, 6, 12, 17, 18, 24, 29, 30, 45):
                with self.subTest(start=start, months=months):
                    saving = plan(start)
                    for _ in range(months):
                        saving.model.step()
                    first = saving.model.year if saving.model.month == 1 else saving.model.year + 1
                    saved = build_model(spec_from_model(saving.model), config=fixture_config())
                    (job,) = (agent for agent in saved.agents if isinstance(agent, Job))
                    for found, expected in (
                        (self._vests(job.stock_plan), vested),
                        (self._exercised(job.stock_plan), exercised),
                    ):
                        self.assertEqual(list(found), [y for y in expected if y >= first])
                        for year, amount in found.items():
                            self.assertAlmostEqual(amount, expected[year], delta=0.05, msg=str(year))

    def test_a_job_that_starts_later_grants_when_it_starts(self):
        plan = StockPlan(_job(end_year=2032, job_start=2028), signon_value=40000, refresher_value=20000, growth_pct=10)
        self.assertEqual(plan.unvested_value, 0)
        self._assert_vests(
            plan,
            {
                2029: 10000 * 1.1,
                2030: 10000 * 1.1**2 + 5000 * 1.1,
                2031: 10000 * 1.1**3 + 5000 * (1.1**2 + 1.1),
                2032: 10000 * 1.1**4 + 5000 * (1.1**3 + 1.1**2 + 1.1),
            },
        )

    def test_a_plan_saved_before_the_job_starts_vests_the_same(self):
        whole = StockPlan(_job(job_start=2028), signon_value=40000, refresher_value=20000, growth_pct=10)
        expected = self._vests(whole)
        for months in (0, 5, 12, 17, 24, 30, 36, 40):
            with self.subTest(months=months):
                plan = StockPlan(_job(job_start=2028), signon_value=40000, refresher_value=20000, growth_pct=10)
                for _ in range(months):
                    plan.model.step()
                year = plan.model.year if plan.model.month == 1 else plan.model.year + 1
                saved = build_model(spec_from_model(plan.model), config=fixture_config())
                (job,) = (agent for agent in saved.agents if isinstance(agent, Job))
                found = self._vests(job.stock_plan)
                self.assertEqual(list(found), [y for y in expected if y >= year])
                for y, amount in found.items():
                    self.assertAlmostEqual(amount, expected[y], delta=0.05, msg=str(y))

    def test_a_sign_on_grant_is_saved_as_one_until_it_is_made(self):
        plan = StockPlan(_job(job_start=2028), signon_value=40000, growth_pct=10)
        for months in range(36):
            with self.subTest(year=plan.model.year, month=plan.model.month):
                (person,) = spec_from_model(plan.model).people
                saved = person.jobs[0].stock_plan
                if months <= 24:  # through January 2028, the month it is made in
                    self.assertEqual((saved.signon_value, saved.existing_grants), (40000, None))
                else:
                    self.assertEqual(saved.signon_value, 0)
                    self.assertEqual([(g.grant_year, g.value) for g in saved.existing_grants], [(2028, 40000)])
            plan.model.step()


if __name__ == "__main__":
    unittest.main()
