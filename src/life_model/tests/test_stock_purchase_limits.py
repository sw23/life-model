# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The limits of an employee stock purchase plan are those of the job's country (``TaxSystem.stock_purchase_limits``): IRC §423(b) for a
U.S. job, a discount of 15% and $25,000 of stock a year; none where no law sets them."""

import unittest
import warnings

from ..cli import main
from ..spec import HouseholdSpec, build_model
from ..spec.validate import validate_spec
from ..work.stock import ESPP
from .spec_helpers import minimal
from .stub_countries import stub_fx_config
from .test_spec_country_hooks import register_fragments, spec_with

ONTARIO = [{"country": "CA", "province": "ON"}]


def household(discount: float, *, pay: float = 80000, contribution: float = 10, **person) -> dict:
    espp = {"contribution_pct": contribution, "discount_pct": discount}
    job = {"id": "job", "company": "Example Analytics", "salary_annual": pay, "raise_pct": "economy", "espp": espp}
    job["stock_plan"] = {"growth_pct": 0}
    return minimal(jobs=[job], **person)


def refused(spec, config=None) -> list[tuple[str, str]]:
    return [(f.path, f.code) for f in validate_spec(spec, config=config) if f.level == "error"]


def bought(spec, config=None) -> float:
    """The stock that the plan bought in the first year, at its value."""
    spec = spec if isinstance(spec, HouseholdSpec) else HouseholdSpec.model_validate(spec)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(spec, seed=1, config=config)
        (plan,) = (agent for agent in model.agents if isinstance(agent, ESPP))
        for _ in range(12):
            model.step()
    return plan.discount_total / (plan.discount_pct / 100)


class TestTheDiscount(unittest.TestCase):
    def test_a_us_job(self):
        self.assertEqual(refused(household(15)), [])
        error = [("people[0].jobs[0].espp.discount_pct", "stock_purchase_discount")]
        self.assertEqual(refused(household(20)), error)
        abroad = household(20, residency=ONTARIO)
        abroad["people"][0]["jobs"][0]["country"] = "US"
        self.assertIn(error[0], refused(abroad))
        (found,) = [f for f in validate_spec(household(20)) if f.level == "error"]
        self.assertEqual(
            found.message,
            "a discount of 20% is more than the 15% that the law of United States (US) lets a stock purchase plan give (IRC "
            "§423(b)(6)).",
        )

    def test_a_job_that_an_event_starts(self):
        spec = household(15)
        job = household(20)["people"][0]["jobs"][0] | {"id": "next"}
        spec["events"] = [{"action": "change_job", "person": "alex", "at": {"year": 2027}, "job": "job", "stop": True}]
        spec["events"][0]["new_job"] = job
        self.assertEqual(refused(spec), [("events[0].new_job.espp.discount_pct", "stock_purchase_discount")])

    def test_a_canadian_job_has_no_such_limit(self):
        spec = household(20, residency=ONTARIO)
        spec["meta"]["default_country"] = "CA"
        self.assertEqual(refused(spec), [])
        self.assertGreater(bought(spec), 0)

    def test_what_no_plan_can_give(self):
        for discount in (100, 120, -1):
            with self.subTest(discount=discount):
                self.assertEqual(len(refused(household(discount))), 1)

    def test_another_countrys_law(self):
        register_fragments(self)
        plan = {"contribution_pct": 10, "discount_pct": 20}
        job = {
            "id": "job",
            "company": "ZZ Works",
            "salary_annual": 40000,
            "espp": plan,
            "stock_plan": {"growth_pct": 0},
        }
        person = {"jobs": [job], "retirement_age": 70}
        self.assertEqual(refused(spec_with(person), stub_fx_config()), [])
        self.assertAlmostEqual(bought(spec_with(person), stub_fx_config()), 1000, places=6)
        plan["discount_pct"] = 21
        self.assertEqual(
            refused(spec_with(person), stub_fx_config()),
            [("people[0].jobs[0].espp.discount_pct", "stock_purchase_discount")],
        )


class TestTheStockOfAYear(unittest.TestCase):
    def test_the_limit_is_of_a_us_plan(self):
        # 15% of 300,000 buys 45,000 / 0.85 = 52,941 of stock where no law limits it.
        spec = household(15, pay=300000, contribution=15)
        self.assertAlmostEqual(bought(spec), 25000, places=2)
        spec = household(15, pay=300000, contribution=15, residency=ONTARIO)
        spec["meta"]["default_country"] = "CA"
        self.assertAlmostEqual(bought(spec), 45000 / 0.85, places=2)


class TestReconcile(unittest.TestCase):
    def test_its_help_says_whose_households_it_supports(self):
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            main(["reconcile", "-h"])
        self.assertIn("U.S. households only", " ".join(out.getvalue().split()))


if __name__ == "__main__":
    unittest.main()
