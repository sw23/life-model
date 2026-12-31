# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Virginia's age deduction: the income that limits it, whom it does not limit, and a couple's separate returns.

2025 Form 760 instructions, "Age 65 and Older Deduction Worksheet" (pp. 10-11; Va. Code §58.1-322.03(5)): $12,000 for each
filer of 65 or older, less a dollar for every dollar of "AFAGI" over $50,000 ($75,000 married). AFAGI is the federal
adjusted gross income (line 2) less the taxable Social Security benefits (line 7). Interest from U.S. obligations, which
Virginia subtracts further down the return, stays in it.

* Somebody born on or before January 1, 1939 has the $12,000 whatever the income, and is not counted on the worksheet (p.
  11, "Taxpayers Age 65 and Older"; §58.1-322.03(5)(a)).
* A couple measures the limit on the two incomes together, "regardless of whether filing jointly or separately". The
  deduction of those it limits is figured once (line 14: $12,000 for each, less the excess) and "half of the joint
  deduction" goes on each one's return (line 15; §58.1-322.03(5)(b)). Only spouses who both file in Virginia are both
  counted (line 1).
"""

import unittest
import warnings
from dataclasses import replace

import life_model

from ..countries.us.tax.state import StateHousehold, StateSpouse, state_income_tax_detail
from ..tax.income import IncomeType
from .test_state_income_base import CONFIGS, SEPARATE, member, state_return


class TestIncomeLimit(unittest.TestCase):
    def _deduction(self, *members, social_security: float, treasury: float = 0.0) -> float:
        """The subtractions of the return but for Social Security and Treasury interest."""
        return state_return("VA", *members).subtractions - social_security - treasury

    def test_a_couple_under_the_limit_without_their_benefits(self):
        # FAGI 103,660 less 33,660 of benefits: AFAGI 70,000, under 75,000, so 12,000 each.
        couple = member(70, PENSION=70_000, SS_BENEFIT=20_400), member(70, SS_BENEFIT=13_260)
        self.assertAlmostEqual(self._deduction(*couple, social_security=33_660), 24_000)
        # 70,000 - 24,000 - 17,500 - 2 x (930 + 800) = 25,040; 720 + 5.75% of what is over 17,000.
        self.assertAlmostEqual(state_return("VA", *couple).tax, 720 + 0.0575 * 8_040, places=2)

    def test_the_phase_out_reads_what_is_left(self):
        # Couple: AFAGI 80,000 is 5,000 over: 24,000 - 5,000. Single: 55,000 is 5,000 over: 12,000 - 5,000.
        couple = member(70, PENSION=80_000, SS_BENEFIT=20_400), member(70, SS_BENEFIT=13_260)
        self.assertAlmostEqual(self._deduction(*couple, social_security=33_660), 19_000)
        single = member(70, PENSION=55_000, SS_BENEFIT=20_000)
        self.assertAlmostEqual(self._deduction(single, social_security=20_000), 7_000)

    def test_treasury_interest_stays_in_the_limit(self):
        single = member(70, PENSION=45_000, TREASURY_INTEREST=10_000, SS_BENEFIT=20_000)
        self.assertAlmostEqual(self._deduction(single, social_security=20_000, treasury=10_000), 7_000)

    def test_without_benefits_the_limit_is_the_federal_income(self):
        self.assertAlmostEqual(self._deduction(member(70, PENSION=60_000), social_security=0), 2_000)
        self.assertAlmostEqual(self._deduction(member(70, PENSION=62_000), social_security=0), 0)


class TestABirthByJanuary1939(unittest.TestCase):
    def _deduction(self, *members) -> float:
        return state_return("VA", *members).subtractions

    def test_no_income_limit(self):
        self.assertAlmostEqual(self._deduction(member(87, PENSION=100_000)), 12_000)  # born in 1938
        self.assertAlmostEqual(self._deduction(member(86, PENSION=100_000)), 0)

    def test_january_1_1939(self):
        born = replace(member(86, PENSION=100_000), born_january_1=True)
        self.assertAlmostEqual(self._deduction(born), 12_000)

    def test_one_of_a_couple(self):
        # 90,000 is 15,000 over 75,000, more than the 12,000 of the younger one; the older one keeps theirs.
        self.assertAlmostEqual(self._deduction(member(87, PENSION=90_000), member(70)), 12_000)
        # 80,000 is 5,000 over.
        self.assertAlmostEqual(self._deduction(member(87, PENSION=80_000), member(70)), 12_000 + 7_000)


class TestSeparateReturns(unittest.TestCase):
    def _deduction(self, spouse) -> float:
        """The age deduction of somebody of 70 with a pension of 45,000 on a separate return."""
        filer = member(70, PENSION=45_000)
        totals = {t: filer.income.get(t, 0.0) for t in IncomeType}
        household = StateHousehold(45_000, 0, 0, (filer,), separate_spouse=lambda: spouse)
        detail = state_income_tax_detail(totals, SEPARATE, "VA", 45_000, CONFIGS[2025], household=household, year=2025)
        return detail.subtractions

    def test_half_of_the_couple_s_deduction(self):
        # 85,000 together: 24,000 - 10,000 = 14,000, half of it each.
        self.assertAlmostEqual(self._deduction(StateSpouse(member(70), 40_000, "VA")), 7_000)
        self.assertAlmostEqual(self._deduction(StateSpouse(member(70), 30_000, "VA")), 12_000)

    def test_a_spouse_who_does_not_claim_it(self):
        # 12,000 - 10,000, for one of 60, one with a return in another state and one born in 1938.
        for spouse, state in ((member(60), "VA"), (member(70), "NC"), (member(87), "VA")):
            with self.subTest(age=spouse.age, state=state):
                self.assertAlmostEqual(self._deduction(StateSpouse(spouse, 40_000, state)), 2_000)

    def test_a_couple_in_a_run(self):
        # 60,000 and 30,000 of pensions: 24,000 - 15,000 = 9,000, so 4,500 each, less 8,750, 930 and 800.
        # 45,020: 720 + 5.75% of 28,020 = 2,331.15. 15,020: 120 + 5% of 10,020 = 621.
        people = []
        for name, pension in (("Kim", 60_000), ("Lee", 30_000)):
            key = name.lower()
            bank = {"kind": "bank", "id": f"{key}_bank", "balance": 90_000, "interest_pct": 0}
            terms = {"company": "Co", "vesting_years": 0, "benefit_annual": pension, "start_age": 60}
            accounts = [bank, {"kind": "pension", "id": f"{key}_pension", **terms}]
            person = {
                "id": key,
                "name": name,
                "age": 69,
                "birth": "1955-06",
                "retirement_age": 65,
                "accounts": accounts,
            }
            people.append({**person, "spending": {"amount_annual": 0}})
        spec = {
            "spec_version": 2,
            "meta": {
                "name": "synthetic",
                "as_of": "2025-01",
                "start_year": 2025,
                "end_year": 2025,
                "default_state": "VA",
            },
            "people": people,
            "relationships": {"marriages": [{"spouses": ["kim", "lee"]}]},
            "tax_elections": [{"person": "kim", "election": "married_filing_separately"}],
        }
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            returns = life_model.run(spec, seed=1).tax_returns.values()
        taxes = {r.member_names[0]: r.state_tax for r in returns}
        self.assertAlmostEqual(taxes["Kim"], 2_331.15, places=2)
        self.assertAlmostEqual(taxes["Lee"], 621.00, places=2)


if __name__ == "__main__":
    unittest.main()
