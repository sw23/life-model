# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The taxable Social Security (IRC §86) in the figures that stand for a full year: the income and tax of a run's part
first year, which the next year's estimated tax safe harbor goes by, and the income that Medicare reads before there is a
return for the year it asks about."""

import unittest

from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import HouseholdSpec, build_household
from ..tax.income import IncomeType


def _person(pid: str, *, pension: float = 0.0, claim_age: int = 67, birth: str = "1956-01", **fields) -> dict:
    accounts = [{"kind": "bank", "company": "Bank", "balance": 600_000, "interest_pct": 0}]
    if pension:
        plan = {"kind": "pension", "company": "Plan", "vesting_years": 5, "years_of_service": 10}
        accounts.append({**plan, "benefit_annual": pension, "start_age": 60})
    benefits = {"program": "social_security", "claim_age": claim_age, "pia_override_monthly": 3_200}
    return {
        "id": pid,
        "name": pid.title(),
        "age": 2026 - int(birth[:4]) - (birth[5:] != "01"),
        "birth": birth,
        "gender": "other",
        "retirement_age": 62,
        "spending": {"amount_annual": 40_000, "growth_pct": 0},
        "residency": [{"state": "TX"}],
        "accounts": accounts,
        "public_pensions": [benefits],
        "healthcare": {"medicare": True},
        **fields,
    }


def _run(people: list[dict], start: str, policy: dict, end_year: int = 2027):
    ids = [person["id"] for person in people]
    spec = {
        "spec_version": 2,
        "meta": {"name": "benefits", "start_year": 2026, "start": start, "end_year": end_year},
        "people": people,
        "relationships": {"marriages": [{"spouses": ids}]} if len(ids) == 2 else {},
        "estimated_payments": [{"person": ids[0], **policy}],
        "economy": {"inflation_pct": 0},
    }
    household = build_household(HouseholdSpec.model_validate(spec))
    household.model.run()
    return household


_SAFE_HARBOR = {"policy": "safe_harbor"}
_LAST_YEAR = {"us": {"returns": [{"year": 2025, "tax": 30_000, "agi": 160_000}]}}


def _medicare_costs(model, year: int) -> float:
    return sum(e.amount for e in model.ledger.entries if e.year == year and "medicare" in str(e.cause).lower())


class TestAPartFirstYear(unittest.TestCase):
    def _couple(self, start: str, pension: float):
        household = _run(
            [_person("alex", pension=pension, tax_history=_LAST_YEAR), _person("blair")], start, _SAFE_HARBOR
        )
        return household.model, us_profile(household.people["alex"])

    def test_the_full_years_income_by_hand(self):
        # A pension of 100,000 puts the couple far over the second base amount, so 85% of the benefits is taxable
        # (§86(a)(2)(B)): twice those of the six months that the return covers.
        _, alex = self._couple("2026-07", 100_000)
        received = 2 * alex.tax_returns[2026].social_security_gross
        self.assertAlmostEqual(alex.full_year_agi[2026], 100_000 + 0.85 * received, places=2)
        self.assertGreater(received, 70_000)

    def test_a_july_start_pays_what_a_january_start_pays(self):
        for pension in (30_000, 100_000, 135_000):
            with self.subTest(pension=pension):
                (part_model, part), (full_model, full) = (self._couple(s, pension) for s in ("2026-07", "2026-01"))
                whole = full.tax_returns[2026]
                self.assertAlmostEqual(part.full_year_agi[2026], whole.agi, places=2)
                self.assertAlmostEqual(part.full_year_tax[2026], whole.tax_for_estimates, places=2)
                self.assertAlmostEqual(
                    part.tax_returns[2027].estimated_tax_payments,
                    full.tax_returns[2027].estimated_tax_payments,
                    places=2,
                )
                self.assertAlmostEqual(_medicare_costs(part_model, 2027), _medicare_costs(full_model, 2027), places=2)


class TestTheIncomeMedicareReadsFirst(unittest.TestCase):
    def test_the_estimate_does_not_depend_on_a_projection_made_before_it(self):
        """Somebody of 65 in August has had benefits since 62: April's payment leaves a taxable share on the ledger."""
        policies = {
            "fixed": {"quarterly": 5_000},
            "projected": {"policy": "current_year"},
        }
        estimates, costs = {}, {}
        for name, policy in policies.items():
            person = _person("alex", pension=95_000, claim_age=62, birth="1961-08")
            household = _run([person], "2026-01", policy)
            estimates[name] = us_profile(household.people["alex"]).agi_estimate
            costs[name] = _medicare_costs(household.model, 2026)
        self.assertIsNotNone(estimates["fixed"])
        self.assertAlmostEqual(estimates["projected"][1], estimates["fixed"][1], places=2)
        self.assertAlmostEqual(costs["projected"], costs["fixed"], places=2)


class TestBenefitsPaidBack(unittest.TestCase):
    def test_none_is_taxable_when_all_of_them_are_repaid(self):
        """Net benefits of nothing or less leave nothing in the income (§86(d)(2)(A)), also after a tax figured before."""
        model = LifeModel(start_year=2026, end_year=2026)
        person = Person(Family(model), "Alex", 70, 95, Spending(model, 0), state="TX")
        unit = USFilingUnit([person], FilingStatus.SINGLE)
        person.income.add(IncomeType.PENSION, 60_000, source="pension")
        person.income.add_social_security(30_000)
        unit.get_income_taxes_due()
        self.assertAlmostEqual(unit.agi(), 60_000 + 0.85 * 30_000, places=2)
        for repaid in (30_000, 10_000):
            person.income.repay_social_security(repaid)
            unit.get_income_taxes_due()
            self.assertEqual(unit.agi(), 60_000)


if __name__ == "__main__":
    unittest.main()
