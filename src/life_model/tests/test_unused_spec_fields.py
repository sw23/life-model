# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A field that is given and changes nothing gets a warning, and the run is the same with and without it."""

import copy
import unittest
import warnings

from ..spec import build_household, validate_spec
from .spec_helpers import fixture_config, minimal, spec_of

HOME = {"kind": "home", "id": "home", "purchase_price": 400000}
LOAN = {"original_amount": 390000, "rate_pct": 6, "term_years": 30, "origination": "2025-06"}
TAX = {"property_tax_annual": 4000, "insurance_annual": 1500}
CD = {"kind": "fixed_income", "face": 50000, "rate_pct": 4, "maturity": "2030-06"}
PENSION = {"kind": "pension", "company": "Plan", "vesting_years": 5, "start_age": 62, "benefit_annual": 12000}
FORMULA = {"benefit_multiplier_pct": 1.5, "final_salary_annual": 90000, "years_of_service": 20}
PLAN = {"kind": "401k", "id": "plan", "job": "job", "pretax_balance": 5000}
ANNUITY = {"kind": "annuity", "annuity_type": "deferred", "balance": 50000, "payout_start_age": 62}
MATCH = [{"match_pct": 100, "up_to_pay_pct": 3}]


CRASH = {"paths": {"equity_return_pct": {2027: -30}}}


def _event(**fields) -> dict:
    return {"action": "change_job", "person": "alex", "at": "2027-03", **fields}


NEXT = {"id": "next", "company": "Next", "salary_annual": 10000, "raise_pct": 1}

HEALTH = {"kind": "health", "premium_annual": 1200, "coverage_amount": 0}
REFINANCE = {
    "action": "refinance",
    "person": "alex",
    "at": "2027-03",
    "debt": "home",
    "rate_pct": 4,
    "term_years": 30,
}

#: By name: the collection, the item without the field, the field (a dict: where in the item) and its value.
UNUSED = {
    "a card's payment": (
        "debts",
        {"kind": "credit_card", "credit_limit": 9000, "balance": 5000},
        {"payment_monthly": 500},
    ),
    "a term on whole life": (
        "insurance",
        {"kind": "life", "policy": "whole", "death_benefit": 100000, "premium_monthly": 50},
        {"term_years": 5},
    ),
    "a cash value on term life": (
        "insurance",
        {"kind": "life", "policy": "term", "term_years": 10, "death_benefit": 100000, "premium_monthly": 50},
        {"cash_value_growth_pct": 9},
    ),
    "a treasury's penalty": ("accounts", {**CD, "instrument": "treasury"}, {"early_withdrawal_penalty_months": 6}),
    "a treasury's accrued interest": ("accounts", {**CD, "instrument": "treasury"}, {"accrued_interest": 900}),
    "a treasury's basis": ("accounts", {**CD, "instrument": "treasury"}, {"cost_basis": 100}),
    "a CD's basis": ("accounts", {**CD, "instrument": "cd"}, {"cost_basis": 100}),
    "an I bond's basis": ("accounts", {**CD, "instrument": "i_bond", "purchased": "2020-01"}, {"cost_basis": 100}),
    "a flat benefit beside the formula": (
        "accounts",
        {**PENSION, "benefit_annual": 0, **FORMULA},
        {"benefit_annual": 12000},
    ),
    "an average without the formula": ("accounts", PENSION, {"final_average_years": 3}),
    "a lump sum not taken": ("accounts", PENSION, {"lump_sum_amount": 5000}),
    "its rate": ("accounts", PENSION, {"lump_sum_rate_pct": 3}),
    "a rate beside the amount": (
        "accounts",
        {**PENSION, "lump_sum_option": True, "lump_sum_amount": 90000},
        {"lump_sum_rate_pct": 9},
    ),
    "a survivor of a lump sum": (
        "accounts",
        {**PENSION, "lump_sum_option": True, "lump_sum_amount": 90000},
        {"survivor_pct": 50},
    ),
    "a reduction for no survivor": ("accounts", PENSION, {"survivor_reduction_pct": 10}),
    "an age without its reduction": ("accounts", PENSION, {"normal_retirement_age": 65}),
    "a survivor of one life": ("accounts", ANNUITY, {"survivor_pct": 50}),
    "a guarantee without its payout": ("accounts", ANNUITY, {"period_certain_years": 20}),
    "vesting of no match": ("accounts", {**PLAN, "pretax_contrib_pct": 5}, {"match_vesting_years": 3}),
    "a match of nothing": ("accounts", PLAN, {"match_tiers": MATCH}),
    "a conversion of nothing": ("accounts", PLAN, {"in_plan_roth_conversion": True}),
    "a basis of no Roth money": ("accounts", PLAN, {"roth_basis": 1000}),
    "a basis of no after-tax money": ("accounts", PLAN, {"after_tax_basis": 1000}),
    "a salary of no job": ("events", _event(new_job=NEXT), {"salary_annual": 200000}),
    "a severance of no job": ("events", _event(new_job=NEXT, id="e"), {"severance": 9000}),
    "a severance of a job that goes on": ("events", _event(job="job", salary_annual=90000), {"severance": 9000}),
    "a salary of a job that stops": ("events", _event(job="job", stop=True), {"salary_annual": 90000}),
    "a job that goes on beside the new one": ("events", _event(new_job=NEXT), {"job": "job"}),
    "a rate beside the tax bill": ("housing", {**HOME, "expenses": TAX}, {"expenses": {**TAX, "property_tax_pct": 2}}),
    "a rate beside the premium": ("housing", {**HOME, "expenses": TAX}, {"expenses": {**TAX, "insurance_pct": 2}}),
    "an assessment beside the bill": ("housing", {**HOME, "expenses": TAX}, {"expenses": {**TAX, "assessed_value": 9}}),
    "a premium of no insurance": (
        "housing",
        {**HOME, "expenses": {}, "mortgage": {**LOAN, "pmi": False}},
        {"mortgage": {**LOAN, "pmi": False, "pmi_monthly": 300}},
    ),
    "a range of no bonus": ("job", {}, {"bonus_range_pct": [50, 150]}),
    "a schedule of no grant": (
        "job",
        {"stock_plan": {"refresher_value": 20000}},
        {"stock_plan": {"refresher_value": 20000, "signon_vesting_schedule_pct": [100]}},
    ),
    "a first year of no grant": (
        "job",
        {"stock_plan": {"signon_value": 20000}},
        {"stock_plan": {"signon_value": 20000, "refresher_start_year": 3}},
    ),
    "a minimum that is not paid": (
        "debts",
        {"kind": "credit_card", "credit_limit": 9000, "balance": 5000, "payment_strategy": "full_balance"},
        {"minimum_payment_pct": 10},
    ),
    "a raise of a lump sum": (
        "accounts",
        {**PENSION, "lump_sum_option": True, "lump_sum_amount": 90000},
        {"cola_pct": 3},
    ),
    "a growth beside a share of the value": (
        "housing",
        {**HOME, "expenses": {"property_tax_pct": 1}},
        {"expenses": {"property_tax_pct": 1, "property_tax_growth_pct": 9}},
    ),
    "a growth beside an insurance rate": (
        "housing",
        {**HOME, "expenses": {"insurance_pct": 1}},
        {"expenses": {"insurance_pct": 1, "insurance_growth_pct": 9}},
    ),
    "costs added to the loan": ("events", REFINANCE, {"finance_costs": True}),
    "a use of no cash": ("events", REFINANCE, {"cash_out_for_improvements": True}),
    "a deductible of no cost sharing": ("insurance", HEALTH, {"deductible": 500}),
    "a cap on costs that are not there": ("insurance", HEALTH, {"oop_max_annual": 5000}),
    "a share of costs that are not there": ("insurance", HEALTH, {"coinsurance_pct": 20}),
    "a cap on no benefit": (
        "insurance",
        {"kind": "disability", "premium_annual": 600, "coverage_amount": 30000},
        {"benefit_max_monthly": 500},
    ),
    "months of a paycheck's share": (
        "contribution_plans",
        {"account": "plan", "source": "payroll", "pay_pct": 5},
        {"months": 6},
    ),
    "a death nobody dies": ("person", {}, {"death_age": 62}),
}


def _household(place: str, item: dict) -> dict:
    data = copy.deepcopy(minimal(age=60, retirement_age=64))
    data["meta"]["end_year"] = 2029
    person = data["people"][0]
    if place == "job":
        person["jobs"][0].update(copy.deepcopy(item))
    elif place == "person":
        person.update(item)
    elif place == "events":
        data["events"] = [copy.deepcopy(item)]
        if item.get("debt") == "home":
            person["housing"] = [{**HOME, "expenses": {}, "mortgage": dict(LOAN)}]
    else:
        if place == "contribution_plans":
            person["accounts"].append(dict(PLAN))
        person.setdefault(place, []).append(copy.deepcopy(item))
    return data


def _found(data: dict, code: str = "unused_field") -> list[str]:
    return [f.path for f in validate_spec(data, config=fixture_config()) if f.code == code or f.level == "error"]


def _frame(data: dict):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_household(spec_of(data), config=fixture_config(), seed=3).model.run().model_frame


class TestFieldsThatChangeNothing(unittest.TestCase):
    def test_each_gets_a_warning_and_changes_nothing(self):
        for name, (place, item, extra) in UNUSED.items():
            with self.subTest(name):
                without, with_it = _household(place, item), _household(place, {**item, **extra})
                self.assertEqual(_found(without), [])
                (path,) = _found(with_it)
                self.assertTrue(path.endswith(next(iter(extra))) or isinstance(next(iter(extra.values())), dict), path)
                self.assertTrue(_frame(without).equals(_frame(with_it)))

    def test_an_event_that_changes_nothing(self):
        self.assertEqual(_found(_household("events", _event(job="job"))), ["events[0]"])

    def test_the_fields_where_they_count(self):
        """The same fields, on an item that uses them."""
        retiree = {**PENSION, "early_retirement_reduction_pct": 5, "normal_retirement_age": 65}
        plan = {**PLAN, "after_tax_contrib_pct": 2, "in_plan_roth_conversion": True, "match_tiers": MATCH}
        for place, item in (
            ("debts", {"kind": "credit_card", "credit_limit": 9, "payment_strategy": "fixed", "payment_monthly": 50}),
            ("accounts", {**CD, "instrument": "cd", "early_withdrawal_penalty_months": 6, "accrued_interest": 90}),
            ("accounts", {**CD, "instrument": "bond_fund", "maturity": None, "cost_basis": 100}),
            (
                "accounts",
                {**CD, "instrument": "i_bond", "purchased": "2020-01", "cost_basis": 4, "accrued_interest": 9},
            ),
            ("accounts", {**PENSION, "lump_sum_option": True, "lump_sum_rate_pct": 3}),
            ("accounts", {**retiree, "survivor_pct": 50, "survivor_reduction_pct": 10}),
            ("accounts", {**PENSION, "start_age": 60, "normal_retirement_age": 65}),  # paying already
            ("accounts", {**plan, "pretax_contrib_pct": 5, "match_vesting_years": 3}),
            ("events", _event(job="job", stop=True, severance=9000, new_job=NEXT)),
            ("housing", {**HOME, "expenses": {"property_tax_pct": 1, "assessed_value": 9, "insurance_pct": 1}}),
            ("housing", {**HOME, "expenses": {**TAX, "property_tax_growth_pct": 3, "insurance_growth_pct": 3}}),
            ("housing", {**HOME, "expenses": {"hoa_growth_pct": 3}}),  # (the growth of nothing misleads nobody)
            ("events", {**REFINANCE, "costs": 4000, "finance_costs": True}),
            ("contribution_plans", {"account": "plan", "source": "payroll", "pay_pct": 5, "months": 12}),
        ):
            with self.subTest(place=place, item=item):
                self.assertEqual(_found(_household(place, item)), [])

    def test_the_cost_sharing_of_medical_costs(self):
        for healthcare in ({"medical_costs": True}, {"medical_costs_annual": 9000}):
            data = _household("insurance", {**HEALTH, "deductible": 500, "oop_max_annual": 5000, "coinsurance_pct": 20})
            data["people"][0]["healthcare"] = healthcare
            self.assertEqual(_found(data), [])

    def test_a_match_of_what_a_plan_or_an_event_contributes(self):
        plan = _household("accounts", {**PLAN, "match_tiers": MATCH})
        event = {"action": "change_contribution", "person": "alex", "at": 2028, "account": "plan", "pay_pct": 5}
        later, now = copy.deepcopy(plan), copy.deepcopy(plan)
        later["events"] = [event]
        now["people"][0]["contribution_plans"] = [{"account": "plan", "source": "payroll", "pay_pct": 5}]
        self.assertEqual((_found(later), _found(now)), ([], []))


class TestTheEconomyOfAnotherMode(unittest.TestCase):
    def _paths(self, economy: dict, **meta) -> list[str]:
        data = minimal(accounts=[{"kind": "bank", "balance": 9}, {"kind": "brokerage", "balance": 100000}])
        data["meta"] |= meta
        data["economy"] = economy
        return _found(data, "unused_economy")

    def test_a_path_and_draws_without_their_mode(self):
        self.assertEqual(self._paths(CRASH), ["economy.paths"])
        self.assertEqual(self._paths({**CRASH, "mode": "path"}), [])
        draws = {"stochastic": {"equity_mean_pct": 5}}
        self.assertEqual(self._paths(draws), ["economy.stochastic"])
        self.assertEqual(self._paths({**draws, "mode": "stochastic"}), [])
        self.assertEqual(self._paths(draws, scenario="stochastic"), [])

    def test_a_constant_beside_draws(self):
        economy = {"mode": "stochastic", "equity_return_pct": 9}
        self.assertEqual(self._paths(economy), ["economy.equity_return_pct"])
        self.assertEqual(self._paths({"equity_return_pct": 9}, scenario="stochastic"), [])

    def test_the_planned_fall_does_not_come(self):
        """The run with a path and no mode is the run without the path."""
        data = _household("accounts", {"kind": "brokerage", "balance": 100000})
        plain = _frame(data)
        self.assertTrue(plain.equals(_frame({**data, "economy": CRASH})))
        self.assertFalse(plain.equals(_frame({**data, "economy": {**CRASH, "mode": "path"}})))

    def test_another_currency_and_an_exchange_rate(self):
        economy = {
            "currencies": {"CAD": {"mode": "path", **CRASH}},
            "fx": {"pairs": {"USD/CAD": {"rate": 1.4, "paths": {2027: 1.5}, "volatility_pct": 7}}},
        }
        pair = "economy.fx.pairs['USD/CAD']"
        self.assertEqual(self._paths(economy), [f"{pair}.paths", f"{pair}.volatility_pct"])
        del economy["currencies"]["CAD"]["mode"]
        self.assertIn("economy.currencies.CAD.paths", self._paths(economy))


class TestWidowed(unittest.TestCase):
    def test_a_death_after_the_start_is_refused(self):
        for died, refused in (
            ({"year": 2025}, False),
            ({"year": 2026}, False),
            ({"year": 2026, "month": 2}, True),
            ({"year": 2030}, True),
        ):
            data = minimal()
            data["relationships"] = {"widowed": [{"person": "alex", **died}]}
            with self.subTest(died):
                found = [(f.code, f.path) for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
                self.assertEqual(found, [("widowed_after_start", "relationships.widowed[0].year")] if refused else [])


if __name__ == "__main__":
    unittest.main()
