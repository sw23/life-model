# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a return settles of CPP and EI in a year CPP applies to in part, worked by hand from Schedule 8 (5000-S8).

Part 2 prorates the maximums and the basic exemption by the months CPP applies to: those after the month of the 18th
birthday, through the month of the 70th, and through the month of a death. Line 1 of Part 3 is box 26 of the T4 slips, the
pensionable earnings themselves: what was paid in those months (Guide RC4120, box 26). Notes (1) and (2) prorate
self-employment earnings for the ages, not for a death. EI has no ages.

The 2026 amounts, for six months: 37,300 of maximum pensionable earnings, 42,500 with the additional ones and an exemption of
1,750. The rates: 4.95% base, 1% first additional and 4% second additional CPP, and EI 1.63%.
"""

import unittest

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.payroll import settle_contributions
from .test_ca_payroll import employee

LAW = CAConfigModel.load_defaults().for_year(2026).this_year.payroll
JUNE = {"year": 2026, "month": 6}


def job(salary: float, key: str = "job", company: str = "Example Analytics") -> dict:
    return {"id": key, "company": company, "salary_annual": salary}


def business(profit: float) -> dict:
    return {"kind": "self_employed", "business": "Example Consulting", "net_profit_annual": profit}


def ran(spec: dict):
    """The household's people after a strict run."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    people = dict(model.household.people)
    model.run()
    return people


def with_robin(jobs: list, robins_jobs: list = (), *, married: bool = False) -> dict:
    """Pat, 45, with ``jobs``, who dies in June, after the month's pay, and Robin: Pat's spouse, or else the heir."""
    spec = employee(birth="1980-06", age=45, jobs=jobs)
    (pat,) = spec["people"]
    savings = {**pat["accounts"][0], "id": "savings", "company": "Credit Union"}
    spec["people"].append({**pat, "id": "robin", "name": "Robin", "accounts": [savings], "jobs": list(robins_jobs)})
    if married:
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["events"] = [{"action": "die", "person": "pat", "at": JUNE}]
    spec["meta"]["accepted_warnings"] += ["unmarried_adults"]
    return spec


class Lines(unittest.TestCase):
    def check(self, person, **expected):
        """The lines of ``person``'s 2026 return, ``T1_44800=...`` (0: absent)."""
        lines = person.profile("CA").returns[2026].detail.lines
        for name, amount in expected.items():
            with self.subTest(line=name):
                self.assertAlmostEqual(lines.get(name.replace("_", ":"), 0.0), amount, delta=0.0051)


class TestAWorkerWhoDies(Lines):
    def test_the_contributions_are_settled_on_the_pay_received(self):
        # 10,000 a month to June: CPP on (10,000 - 291.67) x 6 = 58,250 at 5.95% = 3,465.875, EI on 60,000 = 978. Schedule 8:
        # the lesser of 60,000 and 42,500, of which 5,200 second additional, and 42,500 - 5,200 - 1,750 = 35,550: 1,759.725 base,
        # 355.50 + 208 = 563.50 enhanced. Back: 3,465.875 - 2,323.225 = 1,142.65. EI is below its maximum of 68,900.
        pat = ran(with_robin([job(120000)]))["pat"]
        self.check(pat, T1_22215=563.50, T1_30800=1759.725, T1_31200=978.00, T1_44800=1142.65, T1_45000=0)
        # Federal: 8,193.22 + (59,436.50 - 58,523) x 20.5% - 14% x (16,452 + 1,501 + 2,737.725) = 5,483.785. Ontario:
        # 2,721.4955 + (59,436.50 - 53,891) x 9.15% - 5.05% x (12,989 + 2,737.725) + 600 = 3,034.71.
        self.check(pat, T1_43500=8518.495)
        lines = pat.profile("CA").returns[2026].detail.lines
        self.assertAlmostEqual(lines["T1:48500"], lines["T1:43500"] - lines["T1:43700"] - 1142.65, places=6)

    def test_pay_under_the_prorated_maximum(self):
        # 30,000 to June: (30,000 - 1,750) x 5.95% = 1,680.875, which is what was withheld.
        pat = ran(with_robin([job(60000)]))["pat"]
        self.check(pat, T1_22215=282.50, T1_30800=1398.375, T1_31200=489.00, T1_44800=0, T1_45000=0)

    def test_two_employers(self):
        # 30,000 from each to June, withheld 1,680.875 and 489 each. Schedule 8 takes 60,000 as from one employer: 2,323.225.
        jobs = [job(60000), job(60000, "other", "Example Consulting LLC")]
        pat = ran(with_robin(jobs))["pat"]
        self.check(pat, T1_30800=1759.725, T1_44800=3361.75 - 2323.225, T1_31200=978.00, T1_45000=0)

    def test_nobody_inherits(self):
        spec = with_robin([job(120000)])
        spec["people"].pop()
        self.check(ran(spec)["pat"], T1_30800=1759.725, T1_44800=1142.65)

    def test_a_business_owner(self):
        # 30,000 earned to June is not prorated: (30,000 - 1,750) x 11.9% = 3,361.75, 9.9 of the 11.9 base.
        pat = ran(with_robin([business(60000)]))["pat"]
        self.check(pat, T1_13500=30000, T1_42100=3361.75, T1_31000=1398.375, T1_22200=1398.375 + 565.00)


class TestTheSurvivor(Lines):
    def test_the_pay_of_the_one_who_died_does_not_count(self):
        # Robin's 45,000 of profit has the whole exemption: 41,500 x 11.9% = 4,938.50.
        robin = ran(with_robin([job(120000)], [business(45000)], married=True))["robin"]
        self.check(robin, T1_42100=4938.50, T1_44800=0)

    def test_nor_at_the_same_company(self):
        robin = ran(with_robin([job(120000)], [job(60000, "robins")], married=True))["robin"]
        self.check(robin, T1_10100=60000, T1_30800=2796.75, T1_31200=978.00, T1_44800=0, T1_45000=0)


class TestThePensionAdjustment(unittest.TestCase):
    """The room for the next year is 18% of the person's earned income less their own pension adjustment (CRA, "How
    contributions affect your RRSP deduction limit")."""

    def room(self, *events: dict) -> float:
        """Robin's RRSP room for 2027, after a year at 60,000; Pat's job has a pension adjustment of 10,000."""
        rrsp = {"kind": "rrsp", "country": "CA", "id": "rrsp", "balance": 1000, "growth_pct": 0, "opening_room": 0}
        pats = {**job(120000), "canada": {"pension_adjustment": 10000}}
        spec = with_robin([pats], [job(60000, "robins", "Example Consulting LLC")], married=True)
        spec["people"][1]["accounts"] = [*spec["people"][1]["accounts"], rrsp]
        spec["events"] = list(events)
        spec["meta"]["end_year"] = 2027
        spec["meta"]["accepted_warnings"] += ["opening_room_not_given", "earlier_returns_not_given"]
        return ran(spec)["robin"].profile("CA").rooms["rrsp"].accrued

    def test_a_spouses_adjustment_is_their_own(self):
        self.assertAlmostEqual(self.room(), 10800, places=6)

    def test_nor_does_the_survivor_have_it(self):
        self.assertAlmostEqual(self.room({"action": "die", "person": "pat", "at": JUNE}), 10800, places=6)

    def test_a_second_job_after_the_employers_yearly_maximums(self):
        # T1 line 20600: "the total of all pension adjustment amounts shown in box 52 of your T4 slips". At the first job's
        # company the one from October has no CPP or EI withheld, and its adjustment counts: 18% of 180,000 less 20,000.
        for company in ("Example Analytics", "Example Consulting LLC"):
            with self.subTest(company=company):
                first = {**job(180000), "end_year": "2026-09", "canada": {"pension_adjustment": 15000}}
                then = {**job(180000, "then", company), "start_year": "2026-10", "canada": {"pension_adjustment": 5000}}
                # Another job there from next year has no adjustment for this one.
                later = {**job(12000, "later", company), "start_year": "2027-02", "canada": {"pension_adjustment": 900}}
                spec = employee(birth="1980-06", age=45, jobs=[first, then, later])
                spec["meta"]["end_year"] = 2027
                spec["meta"]["accepted_warnings"] += ["earlier_returns_not_given"]
                self.assertAlmostEqual(ran(spec)["pat"].profile("CA").rooms["rrsp"].accrued, 12400, places=6)


class TestTheAges(Lines):
    def turning_70(self, **person) -> dict:
        return employee(birth="1956-06", age=69, retirement_age=80, **person)

    def test_turning_70_and_working_on(self):
        # The pay after June is not pensionable: (30,000 - 1,750) x 5.95%. EI is on the whole year.
        pat = ran(self.turning_70(jobs=[job(60000)]))["pat"]
        self.check(pat, T1_22215=282.50, T1_30800=1398.375, T1_31200=978.00, T1_44800=0)

    def test_turning_70_and_retiring(self):
        spec = self.turning_70(jobs=[job(60000)])
        spec["events"] = [{"action": "retire", "person": "pat", "at": {"year": 2026, "month": 7}}]
        self.check(ran(spec)["pat"], T1_22215=282.50, T1_30800=1398.375, T1_44800=0)

    def test_a_raise_after_the_70th_birthday(self):
        spec = self.turning_70(jobs=[job(60000)])
        change = {"action": "change_job", "person": "pat", "job": "job", "salary_annual": 240000}
        spec["events"] = [{**change, "at": {"year": 2026, "month": 9}}]
        self.check(ran(spec)["pat"], T1_22215=282.50, T1_30800=1398.375, T1_44800=0)

    def test_turning_18(self):
        # From July: (18,000 - 1,750) x 5.95%.
        pat = ran(employee(birth="2008-06", age=17, jobs=[job(36000)]))["pat"]
        self.check(pat, T1_22215=162.50, T1_30800=804.375, T1_44800=0)

    def test_the_second_additional_contribution_after_turning_18(self):
        # T4127 (chapter 6, factor C2): the pensionable earnings to date and the payment's, over 74,600 x 6/12 = 37,300,
        # up to 85,000 x 6/12 = 42,500, at 4%. The pay to June is not pensionable. The six months of 120,000 are 60,000,
        # over both: 5,200. Those of 75,000 are 37,500: 200. Those of 60,000 are under both. What is withheld is what is
        # required.
        for salary, second in ((120000, 208.00), (75000, 8.00), (60000, 0.00)):
            with self.subTest(salary=salary):
                pat = ran(employee(birth="2008-06", age=17, jobs=[job(salary)]))["pat"]
                withheld = pat.profile("CA").payments[2026].contributions
                self.assertAlmostEqual(withheld.get("cpp2", 0.0), second, places=6)
                self.check(pat, T1_44800=0, T1_22215=withheld["cpp"] / 5.95 + second)

    def test_a_job_that_starts_after_the_18th_birthday(self):
        # From August: five months of 10,000 are 50,000, over 42,500 too.
        spec = employee(birth="2008-06", age=17, jobs=[])
        new = {**job(120000), "id": "new"}
        spec["events"] = [{"action": "change_job", "person": "pat", "new_job": new, "at": {"year": 2026, "month": 8}}]
        withheld = ran(spec)["pat"].profile("CA").payments[2026].contributions
        self.assertAlmostEqual(withheld["cpp2"], 208.00, places=6)

    def test_the_second_additional_contribution_before_turning_70(self):
        withheld = ran(self.turning_70(jobs=[job(75000)]))["pat"].profile("CA").payments[2026].contributions
        self.assertAlmostEqual(withheld["cpp2"], 8.00, places=6)

    def test_two_jobs_at_one_employer_after_turning_18(self):
        # As one job of 75,000.
        jobs = [job(50000), job(25000, "other")]
        withheld = ran(employee(birth="2008-06", age=17, jobs=jobs))["pat"].profile("CA").payments[2026].contributions
        self.assertAlmostEqual(withheld["cpp2"], 8.00, places=6)

    def test_a_business_owner_who_turns_70(self):
        # Half of the year's 60,000: (30,000 - 1,750) x 11.9%.
        self.check(ran(self.turning_70(jobs=[business(60000)]))["pat"], T1_13500=60000, T1_42100=3361.75)

    def test_a_business_owner_who_turns_70_and_dies(self):
        # Line A is 3, the months through the birthday's: 3 of 12 months of the 30,000 earned to June, and of the
        # exemption: (7,500 - 875) x 11.9%.
        spec = with_robin([business(60000)])
        spec["people"][0] |= {"birth": "1956-03", "age": 69, "retirement_age": 80}
        self.check(ran(spec)["pat"], T1_13500=30000, T1_42100=788.375)


class TestTheSchedule(unittest.TestCase):
    def test_the_maximums_are_prorated_and_the_pay_is_not(self):
        found = settle_contributions(slips=(60000,), cpp=3465.875, cpp2=0, ei=978, profit=0, law=LAW, months=6)
        self.assertAlmostEqual(found.cpp_refund, 1142.65, places=6)
        self.assertAlmostEqual(found.cpp_credit_base, 1759.725, places=6)
        self.assertAlmostEqual(found.ei_refund, 0, places=6)

    def test_profit_is_prorated_for_the_ages_only(self):
        # 30,000 whole: 28,250 x 11.9%; half of it: 13,250 x 11.9%.
        for share, payable in ((1.0, 3361.75), (0.5, 1576.75)):
            with self.subTest(share=share):
                found = settle_contributions(
                    slips=(), cpp=0, cpp2=0, ei=0, profit=30000, law=LAW, months=6, profit_share=share
                )
                self.assertAlmostEqual(found.self_employed_payable, payable, places=6)


if __name__ == "__main__":
    unittest.main()
