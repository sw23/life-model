# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The amounts of a household saved during a run (``spec_from_model``) are in the money of the year it starts again in.

The spec gives amounts in the money of its first year, and the model indexes many of them from there. A household saved
after some years has another first year, so an amount written as it was given loses the growth since. Each household of
:data:`CASES` is run, saved, loaded, and both go on: every flow of the next years must be the same. A yearly or monthly
amount of the spec that no case has set must be in :data:`NOT_INDEXED`, which says why it needs none."""

import copy
import re
import unittest
import warnings
from typing import Any, get_args

from pydantic import BaseModel

from ..spec import HouseholdSpec, build_model, dumps, loads, spec_from_model
from ..spec.schema import UNIT_KEY

BANK = {"kind": "bank", "id": "bank", "balance": 3_000_000, "interest_pct": 0}
JOB = {"id": "job", "company": "Co", "salary_annual": 90_000, "raise_pct": 3}
AT_60 = {"age": 60, "birth": "1966-01", "retirement_age": 60}
COSTS = {
    "property_tax_annual": 5_000,
    "insurance_annual": 1_500,
    "maintenance_annual": 2_000,
    "improvement_annual": 500,
}
MORTGAGE = {"original_amount": 200_000, "rate_pct": 5, "term_years": 30, "origination": "2020-01"}


def _household(*, events=(), economy=None, **person) -> dict[str, Any]:
    """Alex, 40, in a state without income tax, with money in the bank and only what a case is about."""
    alex = {
        "id": "alex",
        "name": "Alex",
        "age": 40,
        "birth": "1986-01",
        "retirement_age": 65,
        "spending": {"amount_annual": 0},
        "residency": [{"state": "TX"}],
        "accounts": [BANK],
        **person,
    }
    meta = {"name": "Synthetic", "start_year": 2026, "end_year": 2040}
    return {"meta": meta, "people": [alex], "events": list(events), "economy": economy}


def _canada(*people, **person) -> dict[str, Any]:
    """Pat (and whoever else is given) in Ontario."""
    everyone = []
    for index, one in enumerate(people or (person,)):
        pat = {"id": f"pat{index}", "name": f"Pat {index}", "retirement_age": 60, "spending": {"amount_annual": 0}}
        pat |= {"accounts": [{**BANK, "id": f"bank{index}"}], "residency": [{"country": "CA", "province": "ON"}]}
        everyone.append({**pat, "age": 2026 - int(one["birth"][:4]) - (one["birth"][5:] > "01"), **one})
    meta = {"name": "Synthetic", "start_year": 2026, "end_year": 2040, "default_country": "CA"}
    couple = {"marriages": [{"spouses": ["pat0", "pat1"]}]} if len(everyone) == 2 else {}
    return {"meta": meta, "people": everyone, "relationships": couple}


def _child(born: int, **costs) -> dict[str, Any]:
    return {"id": "kit", "name": "Kit", "birth_year": born, **costs}


def _policy(kind: str, premium: float, **terms) -> dict[str, Any]:
    return {"kind": kind, "company": "Mutual", "premium_annual": premium, "coverage_amount": 60_000, **terms}


def _life(**terms) -> dict[str, Any]:
    return {"kind": "life", "policy": "term", "death_benefit": 1e5, "premium_monthly": 50, "term_years": 30, **terms}


def _social_security(**entry) -> dict[str, Any]:
    return {"public_pensions": [{"program": "social_security", **entry}]}


def _cpp(birth: str, **entry) -> dict[str, Any]:
    return {"birth": birth, "public_pensions": [{"program": "ca_cpp", **entry}]}


def _expense(action: str, year: int, **fields) -> dict[str, Any]:
    return {"action": action, "person": "alex", "at": {"year": year}, **fields}


RECORD = dict.fromkeys(range(1990, 2026), 40_000)
MARKET = {"slcsp_monthly": 1_050, "advance_monthly": 300}

#: Each household, and the years compared after it is saved at the end of its fifth.
CASES: dict[str, tuple[dict[str, Any], int]] = {
    "spending": (
        _household(
            spending={
                "amount_annual": 30_000,
                "categories": {"trips": {"amount_monthly": 100}, "gym": {"amount_annual": 500, "growth_pct": 1}},
            }
        ),
        3,
    ),
    "a child's costs": (
        _household(children=[_child(2018, cost_override_annual=6_000, care_expenses_annual=2_000)]),
        3,
    ),
    "a child in college": (_household(children=[_child(2013, cost_override_annual=0, college_cost_annual=20_000)]), 3),
    "a child by the country's costs": (_household(children=[_child(2014)]), 5),
    "a dependent": (
        _household(
            jobs=[JOB],
            dependents=[
                {
                    "name": "Sam",
                    "relationship": "parent",
                    "birth_year": 1950,
                    "gross_income_annual": 4_000,
                    "support_annual": 9_000,
                }
            ],
        ),
        3,
    ),
    "medical costs": (_household(healthcare={"medical_costs_annual": 700}), 3),
    # The increase of a policy other than life insurance starts after its first full year, also in the loaded household.
    "insurance": (_household(insurance=[_policy("auto", 180, premium_increase_pct=5)]), 1),
    "insurance at a level premium": (_household(insurance=[_policy("umbrella", 180, premium_increase_pct=0)]), 3),
    "disability insurance": (
        _household(jobs=[JOB], insurance=[_policy("disability", 500, benefit_pct=60, benefit_max_monthly=4_000)]),
        1,
    ),
    "marketplace insurance": (
        _household(
            jobs=[{**JOB, "salary_annual": 40_000}],
            insurance=[_policy("health", 9_000, oop_max_annual=9_000, marketplace=MARKET)],
        ),
        1,
    ),
    "long-term care insurance": (
        _household(
            age=80,
            birth="1946-01",
            insurance=[_policy("ltc", 2_000, benefit_growth_pct=3, lifetime_benefit_max=200_000)],
        ),
        1,
    ),
    "life insurance": (
        _household(
            insurance=[_life(), _life(premium_monthly=40, premium_schedule="yearly_increase", premium_increase_pct=4)]
        ),
        3,
    ),
    "a home": (
        _household(
            housing=[
                {
                    "kind": "home",
                    "name": "Home",
                    "purchase_price": 400_000,
                    "mortgage": MORTGAGE,
                    "expenses": {**COSTS, "hoa_monthly": 100},
                }
            ]
        ),
        3,
    ),
    "rent": (_household(housing=[{"kind": "rental", "name": "Flat", "rent_monthly": 1_500}]), 3),
    "a gift every three years": (
        _household(giving=[{"kind": "donation", "charity": "C", "amount_annual": 1_000, "frequency_years": 3}]),
        5,
    ),
    "pay and refreshers": (
        _household(
            jobs=[
                {
                    **JOB,
                    "bonus_fixed_annual": 5_000,
                    "stock_plan": {
                        "refresher_value": 4_000,
                        "refresher_start_year": 2,
                        "refresher_growth_pct": 5,
                        "growth_pct": 3,
                    },
                }
            ]
        ),
        4,
    ),
    "the first refresher after the save": (
        _household(
            jobs=[
                {
                    **JOB,
                    "stock_plan": {
                        "refresher_value": 4_000,
                        "refresher_start_year": 7,
                        "refresher_growth_pct": 5,
                        "growth_pct": 3,
                    },
                }
            ]
        ),
        5,
    ),
    "a business": (
        _household(
            jobs=[
                {
                    "kind": "self_employed",
                    "business": "Studio",
                    "gross_receipts_annual": 90_000,
                    "expenses_annual": 20_000,
                    "growth_pct": 3,
                }
            ]
        ),
        3,
    ),
    "contributions": (
        _household(
            jobs=[JOB],
            accounts=[
                BANK,
                {"kind": "traditional_ira", "id": "ira", "balance": 0},
                {"kind": "hsa", "id": "hsa", "balance": 0, "employer_contribution_annual": 500},
            ],
            contribution_plans=[{"account": "ira", "amount_annual": 3_000}],
        ),
        3,
    ),
    "pensions and annuities": (
        _household(
            **AT_60,
            accounts=[
                BANK,
                {"kind": "pension", "company": "P", "vesting_years": 5, "years_of_service": 10}
                | {"benefit_annual": 10_000, "start_age": 62, "cola_pct": 2},
                {"kind": "annuity", "annuity_type": "immediate", "balance": 100_000, "payout_type": "life_only"}
                | {"cola_pct": 2},
            ],
        ),
        3,
    ),
    "Roth conversions": (
        _household(
            accounts=[
                BANK,
                {"kind": "traditional_ira", "id": "ira", "balance": 500_000},
                {"kind": "roth_ira", "id": "roth", "balance": 0},
            ],
            roth_conversion={"amount_annual": 20_000},
        ),
        3,
    ),
    "a statement's Social Security, claimed": (
        _household(**AT_60, **_social_security(claim_age=65, pia_override_monthly=2_000)),
        3,
    ),
    "a statement's Social Security, claimed late": (
        _household(
            **{**AT_60, "age": 66, "birth": "1960-01"}, **_social_security(claim_age=67, pia_override_monthly=2e3)
        ),
        3,
    ),
    "a statement's Social Security with its record": (
        _household(
            **{**AT_60, "retirement_age": 63},
            jobs=[JOB],
            **_social_security(claim_age=65, pia_override_monthly=2_000, earnings_history=RECORD),
        ),
        3,
    ),
    "events": (
        _household(
            events=[
                _expense("recurring_expense", 2028, until={"year": 2036}, amount_annual=3_000),
                _expense("one_time_expense", 2032, amount=7_000),
                _expense("change_spending", 2033, amount_annual=7_000),
            ]
        ),
        3,
    ),
    "CPP to come, by the statement": (_canada(**_cpp("1971-01", statement_at_65_monthly=1_000, claim_age=62)), 3),
    "CPP started, by the statement": (_canada(**_cpp("1963-06", statement_at_65_monthly=1_000, claim_age=65)), 3),
    "CPP started, by the record": (_canada(**_cpp("1963-06", earnings_history=RECORD, claim_age=65)), 3),
    "CPP paid before the run": (
        _canada(**_cpp("1955-06", pension_paid_monthly=900, post_retirement_paid_monthly=100, claim_age=65)),
        3,
    ),
    "CPP survivor's pension": (
        _canada(**_cpp("1955-06", pension_paid_monthly=900, claim_age=65, survivor_pension_monthly=300)),
        3,
    ),
    "CPP of a spouse who died in the run": (
        _canada(
            {**_cpp("1955-06", pension_paid_monthly=900, claim_age=65), "mortality": "fixed_age", "death_age": 73},
            _cpp("1957-06", pension_paid_monthly=400, claim_age=65),
        ),
        3,
    ),
}

_ELECTIONS = {"HbpRepaymentElection", "FhsaDeductionElection"}
_REPORTED = {"Form1040", "StateReturnActuals", "W2", "InformationReturn", "Paystub", "SpendingActuals", "EarlierReturn"}
#: The yearly and monthly amounts no case needs, by why: they are the same number of dollars every year.
NOT_INDEXED = {
    "what a paper of a past date says": {(model, None) for model in _REPORTED},
    "the year before the start, in its own dollars": {("HealthPolicyYearToDate", "advance_monthly")},
    "a loan's payments": {
        (model, name)
        for model in (
            "CarLoan",
            "StudentLoan",
            "CreditCard",
            "HomeEquityLine",
            "Mortgage",
            "HomeCashFunding",
            "OriginalSchedule",
        )
        for name in ("payment_monthly", "extra_principal_monthly", "escrow_monthly", "pmi_monthly")
    },
    "an election or an amount withheld, in dollars of each year": {
        *((model, None) for model in _ELECTIONS),
        ("Payroll", None),
        ("Withholding", None),
        ("W4Spec", None),
    },
    "a limit entered in place of the law's": {
        (model, "contribution_limit_annual")
        for model in ("TraditionalIRA", "RothIRA", "HealthSavingsAccount", "Plan529")
    },
    "income that stays the same": {
        ("DisabilityClaim", "benefit_monthly"),
        ("Child", "interest_annual"),
        ("Child", "dividends_annual"),
        ("Annuity", "payout_monthly"),
        ("Pension", "final_salary_annual"),
        ("Pension", "salary_history_annual"),
        ("SelfEmployment", "net_profit_annual"),  # grows like the receipts, by the year end
    },
    "an amount an event gives from its own date on": {
        ("ChangeJobEvent", "salary_annual"),
        ("ChangeContributionEvent", "amount_annual"),
    },
}


def _build(spec):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_model(spec)


def _saved(model) -> HouseholdSpec:
    """The household of ``model`` as it is now, through the text of the file."""
    return loads(dumps(spec_from_model(model)))


def _run(model, months: int):
    for _ in range(months):
        model.step()
    return model


def _flows(model, since: int) -> dict[tuple, float]:
    """What moved from ``since`` on: the ledger by year, kind and what it was for."""
    out: dict[tuple, float] = {}
    for entry in model.ledger.entries:
        if entry.year >= since:
            names = (re.sub(r"[:#]?\d+\b", "", text or "") for text in (entry.cause, entry.source, entry.sink))
            key = (entry.year, str(entry.kind), *names)
            out[key] = out.get(key, 0.0) + entry.amount
    return out


def _amounts(model: type[BaseModel], found: dict[type, set[str]]) -> dict[type, set[str]]:
    """The yearly and monthly amounts of ``model`` and of every spec model in it."""
    if model in found:
        return found
    found[model] = set()

    def visit(annotation: Any) -> None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            _amounts(annotation, found)
        for part in get_args(annotation):
            visit(part)

    for name, field in model.model_fields.items():
        extra = field.json_schema_extra
        unit = extra.get(UNIT_KEY) if isinstance(extra, dict) else None
        if unit in ("money/year", "money/month"):
            found[model].add(name)
        visit(field.annotation)
    return found


def _given(value: Any, found: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """The fields set in ``value`` and in the spec models in it, by model."""
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            inner = getattr(value, name)
            if inner:
                found.add((type(value).__name__, name))
                _given(inner, found)
    elif isinstance(value, dict):
        for inner in value.values():
            _given(inner, found)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            _given(inner, found)
    return found


class TestTheAmountsOfASavedHousehold(unittest.TestCase):
    def compare(self, went_on, loaded, since: int) -> None:
        expected, got = _flows(went_on, since), _flows(loaded, since)
        self.assertTrue(expected)
        for key in sorted(expected.keys() | got.keys(), key=str):
            # The file has cents; Social Security pays whole dollars a month.
            right = expected.get(key, 0.0)
            self.assertAlmostEqual(got.get(key, 0.0), right, delta=0.1 + 1e-4 * abs(right), msg=str(key))

    def test_the_next_years_are_those_of_the_run_that_went_on(self):
        for name, (data, years) in CASES.items():
            with self.subTest(name):
                went_on = _run(_build(HouseholdSpec.model_validate(data)), 60)
                loaded = _build(_saved(went_on))
                self.compare(_run(went_on, 12 * years), _run(loaded, 12 * years), 2031)

    def test_every_amount_has_a_case_or_a_reason(self):
        given: set[tuple[str, str]] = set()
        for data, _ in CASES.values():
            _given(HouseholdSpec.model_validate(data), given)
        exempt = set().union(*NOT_INDEXED.values())
        for model, names in _amounts(HouseholdSpec, {}).items():
            for name in names:
                with self.subTest(model=model.__name__, field=name):
                    entry = (model.__name__, name)
                    self.assertTrue(
                        entry in given or entry in exempt or (model.__name__, None) in exempt,
                        "a new amount: give it a case, or say in NOT_INDEXED why it needs none",
                    )

    def test_saving_twice_grows_nothing_twice(self):
        for name, (data, _) in CASES.items():
            with self.subTest(name):
                once = _run(_build(HouseholdSpec.model_validate(data)), 36)
                again = _run(_build(_saved(once)), 24)
                self.compare_specs(_saved(_run(once, 24)), _saved(again), name)

    def compare_specs(self, once: HouseholdSpec, again: HouseholdSpec, name: str) -> None:
        def numbers(value: Any, path: str = "") -> dict[str, float]:
            if isinstance(value, dict):
                pairs = list(value.items())
            elif isinstance(value, list):
                pairs = list(enumerate(value))
            else:
                return {path: value} if isinstance(value, (int, float)) else {}
            return {key: number for one, inner in pairs for key, number in numbers(inner, f"{path}.{one}").items()}

        first = numbers([person.model_dump(mode="json") for person in once.people])
        second = numbers([person.model_dump(mode="json") for person in again.people])
        self.assertEqual(first.keys(), second.keys())
        for path, amount in first.items():
            # The premium of a policy other than life insurance misses one increase at each load.
            late = name in ("insurance", "disability insurance", "marketplace insurance", "long-term care insurance")
            # Which of two banks pays a bill can differ after a load; the flows are compared above.
            if ".accounts." in path or (late and re.search("premium_annual|slcsp", path)):
                continue
            # The wage index of the years before a load is the published trend, not the run's.
            delta = 3e-3 if "pia_override" in path else 1e-4
            self.assertAlmostEqual(second[path], amount, delta=0.15 + delta * abs(amount), msg=path)

    def test_an_unstepped_household_is_written_as_it_was_given(self):
        for name, (data, _) in CASES.items():
            with self.subTest(name):
                spec = HouseholdSpec.model_validate(data)
                written = _saved(_build(spec))
                for person, before in zip(written.people, spec.people, strict=True):
                    self.assertEqual(person.children, before.children)
                    self.assertEqual(person.public_pensions, before.public_pensions)
                    self.assertEqual(
                        [policy.model_dump().get("premium_annual") for policy in person.insurance],
                        [policy.model_dump().get("premium_annual") for policy in before.insurance],
                    )

    def test_amounts_by_hand(self):
        # Five years at 3% inflation, and at 5% for medical costs (2 points more).
        self.assertEqual(round(8_000 * 1.03**5, 2), 9_274.19)
        child = _household(
            children=[_child(2018, cost_override_annual=8_000)], healthcare={"medical_costs_annual": 700}
        )
        child["people"][0]["insurance"] = [_policy("auto", 180, premium_increase_pct=3)]
        (person,) = _saved(_run(_build(HouseholdSpec.model_validate(child)), 60)).people
        self.assertAlmostEqual(person.children[0].cost_override_annual, 9_274.19, places=2)
        self.assertAlmostEqual(person.healthcare.medical_costs_annual, 700 * 1.05**5, places=2)
        self.assertAlmostEqual(person.insurance[0].premium_annual, 180 * 1.03**4, places=2)

    def test_long_term_care_insurance_by_hand(self):
        model = _run(_build(HouseholdSpec.model_validate(CASES["long-term care insurance"][0])), 60)
        (policy,) = [a for a in model.agents if type(a).__name__ == "Insurance"]
        policy.stat_claims_paid_out = 50_000.0
        (written,) = _saved(model).people[0].insurance
        # Five years of the rider at 3%, on the benefit and on the pool. What the policy has paid is apart: the pool goes on
        # growing whole.
        self.assertAlmostEqual(written.coverage_amount, 60_000 * 1.03**5, places=2)
        self.assertAlmostEqual(written.lifetime_benefit_max, 200_000 * 1.03**5, places=2)
        self.assertEqual(written.lifetime_benefit_paid, 50_000)

    def test_the_refresher_of_a_year_that_has_begun_is_not_given_again(self):
        # 4,000 from the second year on, 5% more each: June 2031 is after the fifth year's, so 2032's is next.
        data = HouseholdSpec.model_validate(CASES["pay and refreshers"][0])
        plan = _saved(_run(_build(data), 66)).people[0].jobs[0].stock_plan
        self.assertEqual(plan.refresher_start_year, 1)
        self.assertAlmostEqual(plan.refresher_value, 4_000 * 1.05**4, places=2)

    def test_a_dependents_income_grows(self):
        (person,) = _saved(_run(_build(HouseholdSpec.model_validate(CASES["a dependent"][0])), 60)).people
        self.assertAlmostEqual(person.dependents[0].gross_income_annual, 4_000 * 1.03**5, places=2)

    def test_saved_part_way_through_a_year(self):
        # The loaded household starts that year again in July: from the next January it is the run that went on.
        for name in ("a child's costs", "medical costs", "a dependent", "rent"):
            with self.subTest(name):
                went_on = _run(_build(HouseholdSpec.model_validate(CASES[name][0])), 66)
                loaded = _build(_saved(went_on))
                self.assertEqual((loaded.year, loaded.month), (2031, 7))
                self.compare(_run(went_on, 30), _run(loaded, 30), 2032)


class TestAStochasticRun(unittest.TestCase):
    def test_the_amounts_have_the_inflation_there_was(self):
        data = copy.deepcopy(CASES["a child's costs"][0])
        data["economy"] = {"mode": "stochastic"}
        data["people"][0]["healthcare"] = {"medical_costs_annual": 700}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = _run(build_model(HouseholdSpec.model_validate(data), seed=7), 60)
        rates = [model.economy.inflation(year) for year in range(2026, 2031)]
        self.assertGreater(max(rates) - min(rates), 0.1)
        price = medical = 1.0
        for rate in rates:
            price *= 1 + rate / 100
            medical *= 1 + (rate + 2) / 100
        (person,) = _saved(model).people
        self.assertAlmostEqual(person.children[0].cost_override_annual, 6_000 * price, places=2)
        self.assertAlmostEqual(person.healthcare.medical_costs_annual, 700 * medical, places=2)

    def test_an_exchange_rate_goes_on_from_where_it_came(self):
        pair = {"rate": 1.37, "mode": "stochastic", "volatility_pct": 10}
        data = _household(economy={"fx": {"pairs": {"USD/CAD": pair}}, "currencies": {"CAD": {}}})
        model = _run(_build(HouseholdSpec.model_validate(data)), 24)
        written = _saved(model).economy.fx.pairs["USD/CAD"].rate
        self.assertEqual(written, model.fx.rate("USD", "CAD", 2027, 12))
        self.assertNotEqual(written, 1.37)
        self.assertEqual(_saved(_build(HouseholdSpec.model_validate(data))).economy.fx.pairs["USD/CAD"].rate, 1.37)


class TestCanadianClaims(unittest.TestCase):
    def test_a_claim_by_an_event_that_has_passed_is_kept(self):
        person = {"birth": "1963-06", "prior_residence": [{"country": "CA", "years": 45}]}
        person["public_pensions"] = [{"program": "ca_cpp", "earnings_history": RECORD}, {"program": "ca_oas"}]
        data = _canada(**person)
        data["events"] = [
            {"action": "claim_public_pension", "person": "pat0", "program": program, "at": {"year": 2029}}
            for program in ("ca_cpp", "ca_oas")
        ]
        model = _run(_build(HouseholdSpec.model_validate(data)), 60)
        cpp, oas = _saved(model).people[0].public_pensions
        self.assertGreater(cpp.pension_paid_monthly, 0)
        self.assertIsNone(cpp.earnings_history)
        self.assertGreaterEqual(oas.claim_age, 65)


if __name__ == "__main__":
    unittest.main()
