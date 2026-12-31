# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Income tax withheld from somebody whom more than one employer or pension plan pays.

Form TD1 (2026), page 2, and Guide T4001, chapter 5: "If you have more than one employer or payer at the same time and
you have already claimed personal tax credit amounts on another Form TD1 for 2026, you cannot claim them again. If your
total income from all sources will be more than the personal tax credits you claimed on another Form TD1, check this
box, enter "0" on Line 13". In T4127 (chapter 4) a claim of nothing makes the factors TC and TCP nothing, and with them
K1 and K1P. The credits for CPP and EI (K2, K2P), the Canada employment credit (K4), Ontario's reduction (S) and its
health premium (V2) stay.

The payer who has the claim is the one that pays the most.
"""

import unittest

import yaml

from ..api import build
from .test_ca_payroll import employee


def jobs(*salaries: float) -> list:
    names = ("Example Analytics", "Example Consulting LLC", "Example Pat LLC")
    return [
        {"id": f"job{i}", "company": name, "salary_annual": salary}
        for i, (name, salary) in enumerate(zip(names, salaries, strict=False))
    ]


def after(spec: dict, months: int = 12):
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    for _ in range(months):
        model.step()
    return model


def withheld(spec: dict, months: int = 12) -> float:
    return after(spec, months).household.people["pat"].profile("CA").payments_for(2026).withheld


#: A year of 24,000 without a claim. CPP is (2,000 - 291.67) x 5.95% a month, 17.0833 of it enhanced, so A = 23,795.
#: Federal: 14% x (23,795 - 1,014.75 of base CPP - 391.20 of EI - 1,501) = 2,924.327. Ontario: 5.05% x (23,795 -
#: 1,405.95) = 1,130.647, too much for a reduction, and a premium of 6% x 3,795 = 227.70.
NO_CLAIM_ON_24000 = 2924.327 + 1130.647 + 227.70


class TestTwoEmployers(unittest.TestCase):
    def test_only_the_one_that_pays_more_has_the_claim(self):
        alone = withheld(employee(jobs=jobs(60000)))
        for salaries in ((60000, 24000), (24000, 60000)):
            with self.subTest(salaries=salaries):
                self.assertAlmostEqual(withheld(employee(jobs=jobs(*salaries))), alone + NO_CLAIM_ON_24000, places=2)

    def test_the_first_of_two_equals(self):
        both = withheld(employee(jobs=jobs(24000, 24000)))
        self.assertAlmostEqual(both, withheld(employee(jobs=jobs(24000))) + NO_CLAIM_ON_24000, places=2)

    def test_nothing_when_all_the_pay_is_under_the_claim(self):
        # "Your employer or payer will not deduct tax": 11,000 is less than 16,452, and Ontario's 12,989.
        self.assertEqual(withheld(employee(jobs=jobs(6000, 5000))), 0)

    def test_the_year_is_closer_to_paid(self):
        # What is left is the difference of the rates: the 24,000 is on top of the 60,000, at 20.5% and 9.15%, and has
        # 14% and 5.05% withheld. A second claim would be 14% x 16,452, 5.05% x 12,989 and 125.30 of Ontario's
        # reduction: 3,084.52 more.
        model = after(employee(jobs=jobs(60000, 24000)))
        result = model.household.people["pat"].profile("CA").returns[2026]
        self.assertGreater(result.balance_due, 0)
        self.assertLess(result.balance_due, 2500)

    def test_a_raise_moves_the_claim_from_the_next_month(self):
        raised = {"action": "change_job", "person": "pat", "job": "job1", "salary_annual": 96000}
        spec = employee(jobs=jobs(60000, 24000))
        spec["events"] = [{**raised, "at": {"year": 2026, "month": 3}}]
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        first = model.household.people["pat"].jobs[0]
        found = []
        for _ in range(5):
            model.step()
            found.append(sum(i.employee for i in first.year_to_date.withheld_items if i.program is None) - sum(found))
        claim = (0.14 * 16452 + 0.0505 * 12989) / 12
        self.assertAlmostEqual(found[1], found[0], places=6)
        self.assertAlmostEqual(found[2], found[0], places=6)
        self.assertAlmostEqual(found[3], found[0] + claim, places=2)
        self.assertAlmostEqual(found[4], found[3], places=6)

    def test_a_new_job_after_another_ends(self):
        # The old employer's claim ends with the job: the new one has it from its first pay.
        spec = employee(jobs=jobs(60000))
        new = {"id": "new", "company": "Example Consulting LLC", "salary_annual": 60000}
        change = {"action": "change_job", "person": "pat", "job": "job0", "stop": True, "new_job": new}
        spec["events"] = [{**change, "at": {"year": 2026, "month": 7}}]
        # Both paid in July: thirteen payments with the claim.
        self.assertAlmostEqual(withheld(spec), withheld(employee(jobs=jobs(60000))) * 13 / 12, places=2)

    def test_the_claim_goes_to_the_job_that_is_left(self):
        spec = employee(jobs=jobs(60000, 24000))
        spec["events"] = [
            {"action": "change_job", "person": "pat", "job": "job0", "stop": True, "at": {"year": 2026, "month": 6}}
        ]
        alone, small = withheld(employee(jobs=jobs(60000))), withheld(employee(jobs=jobs(24000)))
        self.assertAlmostEqual(withheld(spec), alone / 2 + NO_CLAIM_ON_24000 / 2 + small / 2, places=2)


class TestAPension(unittest.TestCase):
    def pensioner(self, pension: float, *salaries: float) -> dict:
        plan = {
            "kind": "pension",
            "id": "pension",
            "company": "Example Pension",
            "benefit_annual": pension,
            "start_age": 60,
            "vesting_years": 0,
        }
        spec = employee(birth="1959-01", age=67, retirement_age=75, jobs=jobs(*salaries))
        spec["people"][0]["accounts"].append(plan)
        return spec

    def test_a_pension_beside_a_larger_job(self):
        # 24,000 of pension without a claim: 14% and 5.05% of all of it, no Ontario reduction, and 6% x 4,000 of
        # premium.
        both = withheld(self.pensioner(24000, 60000))
        alone = withheld(employee(birth="1959-01", age=67, retirement_age=75, jobs=jobs(60000)))
        self.assertAlmostEqual(both, alone + 24000 * (0.14 + 0.0505) + 240, places=2)

    def test_a_job_beside_a_larger_pension(self):
        both = withheld(self.pensioner(60000, 24000))
        self.assertAlmostEqual(both, withheld(self.pensioner(60000)) + NO_CLAIM_ON_24000, places=2)

    def test_a_job_beside_a_pension_taken_as_a_lump_sum(self):
        # A lump sum has a rate of its own, with no claim in it (Guide RC4157, lump sums), here 30% of 100,000. So the job is
        # the only payer that asks for a Form TD1, and has the claim in the month of the lump sum too.
        spec = self.pensioner(40000, 30000)
        alone = withheld(employee(birth="1959-01", age=67, retirement_age=75, jobs=jobs(30000)))
        spec["people"][0]["accounts"][-1] |= {"start_age": 67, "lump_sum_option": True, "lump_sum_amount": 100000}
        self.assertAlmostEqual(withheld(spec), alone + 30000, places=2)


class TestCPPAndOAS(unittest.TestCase):
    """The person's CPP and OAS are in "your total income from all sources" (Form TD1, page 2), which decides whether the
    payer without the claim withholds."""

    #: Somebody who is 71 has 16,452 + 9,208 + 2,000 to claim with a pension of 14,000.
    CLAIM = 27660
    #: A year of 10,000 of pension without a claim: 14% federal, and Ontario's 5.05% = 505 less the reduction (T4127, factor
    #: S: 2 x 300 - 505 = 95).
    NO_CLAIM_ON_10000 = 1400 + 505 - 95

    def retiree(self, *pensions: float, cpp: float = 0.0, oas: bool = False, **more) -> dict:
        spec = employee(birth="1955-01", age=71, retirement_age=75, jobs=[], **more)
        (pat,) = spec["people"]
        pat["accounts"] += [
            {
                "kind": "pension",
                "id": f"pension{i}",
                "company": f"Example {i}",
                "benefit_annual": amount,
                "start_age": 60,
                "vesting_years": 0,
            }
            for i, amount in enumerate(pensions)
        ]
        pat["public_pensions"] = []
        if cpp:
            pat["public_pensions"].append({"program": "ca_cpp", "claim_age": 65, "pension_paid_monthly": cpp / 12})
        if oas:
            pat["public_pensions"].append({"program": "ca_oas", "claim_age": 65})
            pat["prior_residence"] = [{"country": "CA", "years": 53}]
        return spec

    def test_two_small_pensions(self):
        # 24,000 of pensions is less than the claim, and with 12,000 of CPP, or 9,000 of OAS, it is more. The smaller pension
        # then withholds with a claim of 0.
        self.assertEqual(withheld(self.retiree(14000, 10000)), 0)
        for public in ({"cpp": 12000}, {"oas": True}, {"cpp": 12000, "oas": True}):
            with self.subTest(**public):
                self.assertAlmostEqual(withheld(self.retiree(14000, 10000, **public)), self.NO_CLAIM_ON_10000, places=2)

    def test_up_to_the_claim(self):
        for cpp, tax in ((self.CLAIM - 24000 - 12, 0), (self.CLAIM - 24000 + 12, self.NO_CLAIM_ON_10000)):
            with self.subTest(cpp=cpp):
                self.assertAlmostEqual(withheld(self.retiree(14000, 10000, cpp=cpp)), tax, places=2)

    def test_a_survivors_pension_is_cpp(self):
        spec = self.retiree(14000, 10000)
        spec["people"][0]["public_pensions"] = [{"program": "ca_cpp", "survivor_pension_monthly": 600}]
        self.assertAlmostEqual(withheld(spec), self.NO_CLAIM_ON_10000, places=2)

    def test_from_the_first_month_they_are_paid(self):
        # OAS starts in July, the month after the 65th birthday, for six months of the year.
        spec = self.retiree(14000, 10000, oas=True)
        spec["people"][0] |= {"birth": "1961-06", "age": 64, "prior_residence": [{"country": "CA", "years": 46}]}
        self.assertAlmostEqual(withheld(spec, 6), 0, places=6)
        self.assertAlmostEqual(withheld(spec, 7), self.NO_CLAIM_ON_10000 / 12, places=2)
        self.assertAlmostEqual(withheld(spec), self.NO_CLAIM_ON_10000 / 2, places=2)

    def test_one_payer_has_the_claim_whatever_cpp_and_oas_pay(self):
        # No other Form TD1 claims the amounts.
        for pensions in ((), (40000,)):
            with self.subTest(pensions=pensions):
                both = self.retiree(*pensions, cpp=12000, oas=True)
                self.assertAlmostEqual(withheld(both), withheld(self.retiree(*pensions)), places=6)


if __name__ == "__main__":
    unittest.main()
