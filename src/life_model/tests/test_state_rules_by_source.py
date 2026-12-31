# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""State rules that go by where income comes from: Maryland's pension exclusion, Pennsylvania's exemption of a main home,
and the months that a part-year return puts the year-end entries of the federal return in.

Each expected figure is worked by hand from the state's own form or statute, beside it."""

import unittest
import warnings
from typing import ClassVar

import life_model

from ..countries.us.income_rules import entries_by_months_earned
from ..countries.us.regions import state_allocations
from ..people.payment_unit import PaymentUnit
from ..spec import HouseholdSpec, build_household
from ..tax.income import IncomeType


def _spec(state, *people, events=(), year=2026, **sections) -> dict:
    listed = []
    for name, fields in people:
        fields = dict(fields)
        bank = {"kind": "bank", "company": "Bank", "balance": 300_000, "interest_pct": 0}
        listed.append(
            {
                "id": name.lower(),
                "name": name,
                "age": 70,
                "birth": f"{year - 70}-01",
                "retirement_age": 66,
                "spending": {"amount_annual": 0, "growth_pct": "economy"},
                **fields,
                "accounts": [bank, *fields.get("accounts", [])],
            }
        )
    meta = {"name": "state rules", "start_year": year, "end_year": year, "default_state": state}
    spec = {"spec_version": 2, "meta": meta, "people": listed, "events": list(events), **sections}
    if len(people) == 2:
        spec["relationships"] = {"marriages": [{"spouses": [name.lower() for name, _ in people]}]}
    return spec


def _returns(*args, **kwargs) -> list:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = life_model.run(_spec(*args, **kwargs), seed=1)
    return sorted(result.tax_returns.values(), key=lambda filed: filed.member_names)


def _pension(annual: float) -> dict:
    return {
        "kind": "pension",
        "company": "Plan",
        "vesting_years": 0,
        "benefit_annual": annual,
        "payout_start": "2022-01",
    }


def _benefits(monthly: float) -> dict:
    return {"public_pensions": [{"program": "social_security", "claim_age": 67, "pia_override_monthly": monthly}]}


class TestMarylandsPensionExclusion(unittest.TestCase):
    """2025 Maryland Resident Tax Booklet, Worksheet 13A: the maximum ($41,200 for 2025, $40,600 for 2026) less all the
    Social Security of the person with the pension, and at most the pension. Md. Code, Tax-General §10-209(a): the pension
    of an employer's plan, not of an IRA."""

    def _excluded(self, *people, **kwargs) -> float:
        """What the return leaves out besides the Social Security that is in federal income."""
        (filed,) = _returns("MD", *people, **kwargs)
        return filed.state_return.subtractions - filed.social_security_taxable

    def test_the_maximum_of_each_year(self):
        self.assertAlmostEqual(self._excluded(("Kim", {"accounts": [_pension(70_000)]}), year=2025), 41_200, places=2)
        self.assertAlmostEqual(self._excluded(("Kim", {"accounts": [_pension(70_000)]})), 40_600, places=2)
        self.assertAlmostEqual(self._excluded(("Kim", {"accounts": [_pension(30_000)]})), 30_000, places=2)

    def test_social_security_comes_off_the_maximum(self):
        (filed,) = _returns("MD", ("Kim", {"accounts": [_pension(70_000)], **_benefits(1_500)}))
        received = filed.social_security_gross
        self.assertGreater(received, 17_000)
        self.assertAlmostEqual(
            filed.state_return.subtractions, filed.social_security_taxable + 40_600 - received, places=2
        )

    def test_more_social_security_than_the_maximum_leaves_nothing(self):
        self.assertAlmostEqual(
            self._excluded(("Kim", {"accounts": [_pension(70_000)], **_benefits(3_600)})), 0, places=2
        )

    def test_only_the_benefits_of_the_one_with_the_pension_count(self):
        # Worksheet 13A, line 3: "enter only the Social Security ... benefits of the spouse receiving the pension".
        excluded = self._excluded(("Kim", {"accounts": [_pension(70_000)]}), ("Lee", _benefits(2_000)))
        self.assertAlmostEqual(excluded, 40_600, places=2)

    def test_an_ira_is_no_employers_plan(self):
        """The money for the bills and the year's tax comes out of the plan: December sizes that draw with the same
        exclusion that the return then takes, so nothing is short and little is left over."""
        plans = (
            ({"kind": "traditional_ira", "balance": 900_000}, 0),
            ({"kind": "401k", "pretax_balance": 900_000}, 40_600),
        )
        for plan, excluded in plans:
            with self.subTest(plan["kind"]):
                kim = {
                    "accounts": [{**plan, "growth_pct": 0}],
                    "spending": {"amount_annual": 60_000, "growth_pct": "economy"},
                }
                spec = _spec("MD", ("Kim", kim))
                spec["people"][0]["accounts"][0]["balance"] = 1_000
                household = build_household(HouseholdSpec.model_validate(spec))
                household.model.checks = "strict"
                household.model.run()
                (filed,) = household.model.tax_returns.values()
                self.assertGreater(filed.agi, 60_000)
                self.assertAlmostEqual(filed.state_return.subtractions, excluded, places=2)
                self.assertEqual(household.people["kim"].debt, 0)
                self.assertLess(household.people["kim"].bank_account_balance, 1)


class TestPennsylvaniasMainHome(unittest.TestCase):
    """PA Personal Income Tax Guide, "Sale of Principal Residence": the gain on a home owned and used as the main one for
    two of the last five years is exempt, without a dollar limit."""

    HOME: ClassVar[dict] = {
        "kind": "home",
        "id": "house",
        "name": "House",
        "purchase_price": 200_000,
        "current_value": 900_000,
        "purchase_year": 2005,
        "value_growth_pct": 0,
        "expenses": {"property_tax_annual": 0, "insurance_annual": 0, "maintenance_annual": 0},
    }
    SALE: ClassVar[dict] = {
        "action": "sell_home",
        "person": "kim",
        "home": "house",
        "selling_cost_pct": 0,
        "at": {"year": 2026, "month": 5},
    }

    def _filed(self, *others, home=None, **kwargs) -> list:
        kim = {"housing": [{**self.HOME, **(home or {})}]}
        events = [self.SALE, *kwargs.pop("events", ())]
        return _returns(kwargs.pop("state", "PA"), ("Kim", kim), *others, events=events, **kwargs)

    def test_a_gain_above_the_federal_limit(self):
        (filed,) = self._filed()
        self.assertAlmostEqual(filed.agi, 450_000, places=2)  # 700,000 less 250,000
        self.assertAlmostEqual(filed.state_return.taxable_income, 0, places=2)
        self.assertEqual(filed.state_tax, 0)

    def test_a_couple(self):
        (joint,) = self._filed(("Lee", {}), home={"current_value": 1_000_000})
        self.assertAlmostEqual(joint.agi, 300_000, places=2)
        self.assertEqual(joint.state_tax, 0)
        both = self._filed(("Lee", {}), tax_elections=[{"person": "kim", "election": "married_filing_separately"}])
        self.assertEqual(len(both), 2)
        self.assertEqual([filed.state_tax for filed in both], [0, 0])

    def test_a_home_of_less_than_two_years_is_taxed(self):
        (filed,) = self._filed(home={"purchase_year": 2025})
        self.assertAlmostEqual(filed.state_tax, 0.0307 * 700_000, places=2)

    def test_another_state_follows_the_federal_return(self):
        (filed,) = self._filed(state="IL")
        self.assertAlmostEqual(filed.state_return.taxable_income, 450_000 - 3_850, places=2)

    def test_a_loss_on_something_else_does_not_reach_other_income(self):
        """The exempt gain is left out as far as the year's net gain holds it, so the wages stay taxed in full."""
        for loss in (100_000, 450_000, 600_000):
            with self.subTest(loss=loss):
                spec = _spec(
                    "PA",
                    ("Kim", {"housing": [self.HOME], "accounts": [_pension(10_000)]}),
                    events=[self.SALE],
                )
                household = build_household(HouseholdSpec.model_validate(spec))
                person = household.people["kim"]
                person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -loss, source="brokerage_sale")
                person.income.add(IncomeType.INTEREST, 10_000, source="bank_interest")
                household.model.run()
                (filed,) = household.model.tax_returns.values()
                self.assertAlmostEqual(filed.state_return.taxable_income, 10_000, places=2)


class TestAPartYearReturn(unittest.TestCase):
    """What the federal return figures in December belongs to the months of the income it comes from: 2025 Schedule CA
    (540NR) instructions, line 15 (half the self-employment tax by the ratio of the self-employment income earned while a
    resident), and Form IT-203 instructions, line 18."""

    def _mover(self, first: str, then: str, **fields):
        business = {"kind": "self_employed", "business": "Studio", "net_profit_annual": 200_000, "growth_pct": 0}
        kim = {
            "age": 45,
            "birth": "1981-01",
            "retirement_age": 67,
            "jobs": [business],
            "residency": [{"state": first}, {"from": "2026-07", "state": then}],
            **fields,
        }
        return ("Kim", kim)

    def test_half_the_self_employment_tax_follows_the_profit(self):
        (there,), (back,) = (_returns("CA", self._mover(*states)) for states in (("TX", "CA"), ("CA", "TX")))
        (whole,) = _returns("CA", ("Kim", {**self._mover("CA", "CA")[1], "residency": [{"state": "CA"}]}))
        # Six months of an even profit either way: half of the tax of a full year.
        self.assertAlmostEqual(there.state_tax, whole.state_tax / 2, places=2)
        self.assertAlmostEqual(back.state_tax, whole.state_tax / 2, places=2)

    def _allocated(self, entries) -> dict:
        """The capital gains and ordinary income by state of somebody who moves from Texas to California in July, with
        ``(month, type, amount)`` entries, after the year's netting."""
        household = build_household(HouseholdSpec.model_validate(_spec("CA", self._mover("TX", "CA", jobs=[]))))
        person = household.people["kim"]
        for month, income_type, amount in entries:
            person.income.add(income_type, amount, source="brokerage_sale")
            person.income.entries[-1].month = month
        unit = PaymentUnit.for_member(person)
        (filing,) = unit.coordinator.filing_units("US")
        filing.state._apply_capital_loss_netting()
        for entry in person.income.entries:
            entry.month = 12 if entry.source.startswith("capital_loss") else entry.month
        booked = sum(e.amount for e in person.income.entries)
        self.assertAlmostEqual(sum(e.amount for e in entries_by_months_earned(person)), booked, places=6)
        allocations = state_allocations(filing.state, 2026, ["TX", "CA"], 0.0)
        return {state: round(sum(totals.values()), 2) for state, totals in allocations.items()}

    def test_a_loss_realized_before_the_move_is_no_income_after_it(self):
        gain = IncomeType.LONG_TERM_CAPITAL_GAIN
        self.assertEqual(self._allocated([(3, gain, -100_000)]), {"TX": -3_000, "CA": 0})
        self.assertEqual(self._allocated([(3, gain, -100_000), (9, gain, 40_000)]), {"TX": -3_000, "CA": 0})
        self.assertEqual(self._allocated([(3, gain, 20_000), (9, gain, 30_000)]), {"TX": 20_000, "CA": 30_000})


if __name__ == "__main__":
    unittest.main()
