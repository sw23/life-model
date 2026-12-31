# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Children in Ontario and the benefits a return determines, against amounts worked by hand.

The amounts are the CRA's (cited in ``countries/ca/data/financial_defaults.yaml``). Each expected amount is worked in the
test's comment, not read back from the code.
"""

import unittest

import yaml

from ..api import build
from ..config.models import MissingCostLevelsError
from ..countries.ca.benefits import (
    HousingPaid,
    ccb_amount,
    gst_credit_amount,
    ontario_child_benefit,
    trillium_amount,
)
from ..countries.ca.children import child_care_rate
from ..countries.ca.config import CAConfigModel
from ..countries.ca.couple import couple_terms
from ..countries.ca.on428 import ontario_return
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return
from ..dependents.child import Child
from ..spec import loads, spec_from_model
from ..spec.validate import validate_spec
from .test_ca_payroll import employee

CONFIG = CAConfigModel.load_defaults()
LAW = CONFIG.for_year(2026).this_year
JULY_2025, JULY_2026 = (CONFIG.earlier_years[year] for year in (2024, 2025))


def kit(year: int = 2020, month: int = 1, **more) -> dict:
    child = {"id": f"kit{year}", "name": "Kit", "birth_year": year, "birth_month": month}
    return {**child, "cost_override_annual": 0, "college_cost_annual": 0, **more}


def returns(**incomes: float) -> list:
    """The earlier returns ``y2024=...`` of one person."""
    return [{"year": int(year[1:]), "net_income": income} for year, income in incomes.items()]


def history(spec: dict, person: str) -> dict:
    """What the returns of ``person`` from before the run leave, in ``spec``."""
    given = next(one for one in spec["people"] if one["id"] == person)
    return given.setdefault("tax_history", {}).setdefault("canada", {})


def last_homes(spec) -> list:
    """``(person, year)`` of each last year in a home sold before the run that the household ``spec`` gives."""
    given = [(one.id, one.tax_history.canada) for one in spec.people if one.tax_history is not None]
    return [(who, block.last_lived_in_own_home) for who, block in given if block.last_lived_in_own_home is not None]


def add_returns(spec: dict, person: str, canada: list) -> None:
    held = history(spec, person)
    held["returns"] = [*held.get("returns", ()), *canada]


def parent(*children, end: int = 2026, inflation: float = 0, canada: "list | None" = None, **person) -> dict:
    """Pat, a man of 40 with no income but the earlier returns', and ``children``."""
    bank = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 500000, "interest_pct": 0}
    spec = employee(jobs=[], gender="male", children=list(children), accounts=[bank], **person)
    spec["meta"]["end_year"] = end
    spec["meta"]["accepted_warnings"] += ["fixed_growth", "unmarried_adults"]
    spec["economy"] = {"inflation_pct": inflation}
    if canada:
        add_returns(spec, "pat", canada)
    return spec


def with_robin(
    spec: dict,
    *,
    year: "int | None" = None,
    month: "int | None" = None,
    married: bool = True,
    canada: "list | None" = None,
) -> dict:
    """``spec`` with Robin, a woman, married to Pat (at the start, or by an event) or the heir."""
    (pat,) = spec["people"]
    bank = {**pat["accounts"][0], "id": "robin_bank", "company": "Credit Union"}
    robin = {**pat, "id": "robin", "name": "Robin", "gender": "female", "children": [], "accounts": [bank]}
    robin["housing"] = []
    robin.pop("tax_history", None)
    spec["people"].append(robin)
    if canada:
        add_returns(spec, "robin", canada)
    if not married:
        return spec
    if year is None:
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    else:
        event = {"action": "marry", "person": "pat", "spouse": "robin", "at": {"year": year, "month": month}}
        spec.setdefault("events", []).append(event)
    return spec


def dies(spec: dict, person: str, year: int, month: int) -> dict:
    spec.setdefault("events", []).append({"action": "die", "person": person, "at": {"year": year, "month": month}})
    return spec


def ran(spec: dict, **options):
    model = build(yaml.safe_dump(spec), seed=1, checks="strict", **options)
    model.run()
    return model


def paid(model, kind: str) -> dict:
    """``{(year, month): amount}`` the ledger shows of the benefit ``kind``."""
    found = {}
    for entry in model.ledger.entries:
        if entry.source == f"CA: {kind}":
            found[(entry.year, entry.month)] = found.get((entry.year, entry.month), 0.0) + entry.amount
    return found


def codes(spec: dict) -> list:
    return [finding.code for finding in validate_spec(loads(yaml.safe_dump(spec)))]


class TestTheAmounts(unittest.TestCase):
    def test_the_child_benefit_matches_the_cras_examples(self):
        """CRA, "Canada child benefit - How much you can get", for July 2026 to June 2027."""
        law = JULY_2026.benefits
        examples = (
            (1, 0, 45000, 7683.59),  # 8,157 - 7% x 6,763
            (1, 0, 100000, 4485.10),  # 8,157 - 3,123 - 3.2% x 17,153 = 548.896
            (2, 0, 125000, 7889.28),  # 16,314 - 6,022 - 5.7% x 42,153 = 2,402.721
            (0, 3, 50000, 18414.03),  # 20,649 - 19% x 11,763 = 2,234.97
            (0, 3, 150000, 6800.76),  # 20,649 - 8,476 - 8% x 67,153 = 5,372.24
            (0, 4, 45000, 25976.51),  # 27,532 - 23% x 6,763 = 1,555.49
            (0, 4, 200000, 6142.47),  # 27,532 - 10,260 - 9.5% x 117,153 = 11,129.535
        )
        for younger, older, income, amount in examples:
            with self.subTest(younger=younger, older=older, income=income):
                self.assertAlmostEqual(ccb_amount(younger, older, income, law), amount, delta=0.011)
        # A fifth child is phased out like four: 8,157 + 27,532 - 1,555.49.
        self.assertAlmostEqual(ccb_amount(1, 4, 45000, law), 34133.51, places=2)
        self.assertEqual(ccb_amount(1, 0, 400000, law), 0)
        self.assertEqual(ccb_amount(0, 0, 0, law), 0)

    def test_the_ontario_child_benefit(self):
        # 2 x 1,760 - 8% x (40,000 - 26,865) = 3,520 - 1,050.80.
        self.assertAlmostEqual(ontario_child_benefit(2, 40000, JULY_2026.ontario_benefits), 2469.20, places=2)
        self.assertEqual(ontario_child_benefit(1, 60000, JULY_2026.ontario_benefits), 0)

    def test_the_gst_credit(self):
        law = JULY_2026.benefits
        cases = (
            (True, 0, 10000, 445.00),  # below 11,564: no supplement
            (True, 0, 20000, 613.72),  # 445 + 2% x 8,436 = 168.72
            (True, 0, 40000, 679.00),  # 445 + 234
            (True, 2, 40000, 1358.00),  # 445 + 445 for the first child + 234 + the whole supplement of 234
            (False, 2, 50000, 1179.60),  # 445 + 445 + 2 x 234 - 5% x 3,568
            (False, 0, 70000, 0.0),  # 890 - 1,178.40
        )
        for single, children, income, amount in cases:
            with self.subTest(single=single, children=children, income=income):
                self.assertAlmostEqual(gst_credit_amount(single, children, income, law), amount, places=2)

    def test_the_trillium_benefit(self):
        law = JULY_2026.ontario_benefits
        rent = HousingPaid(rent=18000)
        # Occupancy cost 3,600: energy 290, property tax 360 + 73 = 433. Income 33,047 is 4,000 above 29,047:
        # 378 - 160 = 218, and 723 - 80 = 643.
        self.assertAlmostEqual(trillium_amount(1, 0, False, 33047, rent, law), 861.00, places=2)
        # A senior couple paying 6,000 of property tax: 2 x 378 = 756 to 37,273; 290 + min(600, 581) + 617 = 1,488, less 2% of
        # the 429 above 43,571 = 8.58. Income 44,000: 756 - 4% x 6,727 = 486.92.
        house = HousingPaid(property_tax=6000)
        self.assertAlmostEqual(trillium_amount(2, 0, True, 44000, house, law), 486.92 + 1479.42, places=2)
        # A single parent of one with a small cost of 100: 756 + 100 + min(100, 10 + 73).
        self.assertAlmostEqual(trillium_amount(1, 1, False, 20000, HousingPaid(property_tax=100), law), 939, places=2)


class TestTheYears(unittest.TestCase):
    @staticmethod
    def growth(first: int, last: int) -> float:
        return 1.02 ** (last - first + 1)

    def test_a_published_return_year_is_used_as_it_is(self):
        self.assertIs(CONFIG.benefits_for(2025, "benefits", self.growth), JULY_2026.benefits)
        self.assertEqual(CONFIG.benefits_for(2026, "benefits", self.growth).ccb_under_6_max, 8369)

    def test_each_part_is_projected_from_its_own_last_year(self):
        # Federal: 2026's 8,369 x 1.02 = 8,536.38. Ontario: 2025's 1,760 x 1.02 and x 1.0404.
        self.assertEqual(CONFIG.benefits_for(2027, "benefits", self.growth).ccb_under_6_max, 8536)
        self.assertEqual(CONFIG.benefits_for(2027, "benefits", self.growth).ccb_phase_out[0], (1, 7.0, 3268, 3.2))
        self.assertEqual(CONFIG.benefits_for(2026, "ontario_benefits", self.growth).child_benefit, 1795)
        self.assertEqual(CONFIG.benefits_for(2027, "ontario_benefits", self.growth).child_benefit, 1831)

    def test_the_credits_increase_ends_with_the_2029_return(self):
        # 457 x 1.02^3 = 484.97; from the 2030 return 457 / 1.25 x 1.02^4 = 395.74.
        self.assertEqual(CONFIG.benefits_for(2029, "benefits", self.growth).gst_adult_amount, 485)
        self.assertEqual(CONFIG.benefits_for(2030, "benefits", self.growth).gst_adult_amount, 396)

    def test_a_return_before_the_table_has_no_benefits(self):
        with self.assertRaises(LookupError):
            CONFIG.benefits_for(2023, "benefits", self.growth)


class TestTheReturn(unittest.TestCase):
    def test_an_eligible_dependant_with_income(self):
        # 16,452 - 2,000; Ontario 11,029 + 1,103 - 2,000 = 10,132.
        facts = T1Facts(age=40, employment=60000, eligible_dependant_income=2000)
        federal = federal_return(facts, SINGLE, LAW.federal)
        ontario = ontario_return(facts, SINGLE, federal, LAW.federal.senior_age, LAW.ontario)
        self.assertEqual(federal.lines["T1:30400"], 14452)
        self.assertEqual(ontario.lines["ON428:58160"], 10132)

    def test_a_couple_claims_no_eligible_dependant(self):
        facts = T1Facts(age=40, employment=60000, eligible_dependant_income=0.0)
        settled = couple_terms((facts, T1Facts(age=40, eligible_dependant_income=0.0)), 0, 0.0, LAW)
        self.assertEqual([one.claims_eligible_dependant for one in settled.terms], [False, False])
        self.assertEqual(settled.terms[0].spouse_amount_income, 0)

    def test_a_survivor_has_the_larger_amount(self):
        """Robin's income leaves no spouse amount, so Pat claims the child in the year of the death."""
        pat = T1Facts(age=40, employment=60000, eligible_dependant_income=0.0, widowed=True)
        settled = couple_terms((pat, T1Facts(age=40, employment=30000, eligible_dependant_income=0.0)), 0, 0.0, LAW)
        self.assertEqual(settled.terms[0].spouse_amount_income, None)
        self.assertTrue(settled.terms[0].claims_eligible_dependant)
        self.assertFalse(settled.terms[1].claims_eligible_dependant)

    def test_the_lower_income_deducts_the_child_care(self):
        # Two children (4 and 9): at most 13,000; 15,000 paid; 2/3 x 18,000 = 12,000 on the lower income.
        both = {"child_care_expenses": 15000, "child_care_limit": 13000}
        facts = (T1Facts(age=40, employment=90000, **both), T1Facts(age=40, employment=18000, **both))
        settled = couple_terms(facts, 0, 0.0, LAW)
        returns = [federal_return(facts[i], settled.terms[i], LAW.federal) for i in (0, 1)]
        self.assertEqual([one.child_care for one in returns], [0, 12000])
        # The higher income's spouse amount is on the income after the deduction: 16,452 - 6,000.
        self.assertEqual(returns[0].lines["T1:30300"], 10452)
        # Ontario's credit is on the income before it: 90,000 + 6,000 + 12,000 = 108,000, above 106,800: 23%.
        ontario = ontario_return(facts[1], settled.terms[1], returns[1], LAW.federal.senior_age, LAW.ontario)
        self.assertAlmostEqual(ontario.child_care_credit, 2760, places=6)

    def test_the_child_care_credits_rates(self):
        for income, rate in ((20000, 75), (20001, 73), (40000, 59), (63600, 49), (63601, 47), (150000, 1), (150001, 0)):
            with self.subTest(income=income):
                self.assertEqual(child_care_rate(income, LAW.ontario), rate)

    def test_the_return_of_a_parent_who_leaves_the_children_to_an_heir(self):
        """The last return claims the child, and the heir's does not until the next year."""
        spec = with_robin(parent(kit(2018), end=2027, canada=returns(y2024=0, y2025=0)), married=False)
        model = ran(dies(spec, "pat", 2026, 3))
        pat, robin = (model.household.people[name].profile("CA").returns for name in ("pat", "robin"))
        self.assertEqual(pat[2026].detail.lines["T1:30400"], 16452)
        self.assertNotIn("T1:30400", robin[2026].detail.lines)
        self.assertEqual(robin[2027].detail.lines["T1:30400"], 16879)


class TestThePayments(unittest.TestCase):
    def test_nothing_is_paid_on_returns_that_are_not_known(self):
        spec = parent(kit(2020), end=2027)
        spec["meta"]["accepted_warnings"].append("earlier_returns_not_given")
        found = paid(ran(spec), "ccb")
        self.assertEqual(min(found), (2027, 7))
        self.assertEqual(len(found), 6)
        self.assertAlmostEqual(found[(2027, 7)], 7062 / 12, places=2)

    def test_the_first_months_are_paid_on_the_earlier_returns(self):
        # Six in January 2026: the younger amount in January, the older from February. 2024: 45,000 is 7,513 above 37,487, x 7%
        # = 525.91. 2025: 100,000: 3,123 + 548.896 = 3,671.896.
        found = paid(ran(parent(kit(2020, 1), canada=returns(y2024=45000, y2025=100000))), "ccb")
        self.assertEqual(len(found), 12)
        self.assertAlmostEqual(found[(2026, 1)], (7997 - 525.91) / 12, places=2)
        self.assertAlmostEqual(found[(2026, 2)], (6748 - 525.91) / 12, places=2)
        self.assertAlmostEqual(found[(2026, 6)], (6748 - 525.91) / 12, places=2)
        self.assertAlmostEqual(found[(2026, 7)], (6883 - 3671.896) / 12, places=2)

    def test_a_birth_and_an_eighteenth_birthday(self):
        """A child born in March is paid for from April, and one who turns 18 in March to March."""
        spec = parent(kit(2008, 3), kit(2026, 3), canada=returns(y2024=0, y2025=0))
        found = paid(ran(spec), "ccb")
        self.assertAlmostEqual(found[(2026, 3)], 6748 / 12, places=2)
        self.assertAlmostEqual(found[(2026, 4)], 7997 / 12, places=2)
        self.assertAlmostEqual(found[(2026, 7)], 8157 / 12, places=2)

    def test_the_gst_credit_with_the_one_time_payment(self):
        # One child of 6, income 0 and 0. 2024's return: 349 + 349 + 184 = 882: 220.50 in January and April, and half of 882 in June.
        # 2025's: 445 + 445 + 234 = 1,124: 281 in July and October.
        found = paid(ran(parent(kit(2020), canada=returns(y2024=0, y2025=0))), "gst_credit")
        expected = {(2026, 1): 220.5, (2026, 4): 220.5, (2026, 6): 441, (2026, 7): 281, (2026, 10): 281}
        self.assertEqual(sorted(found), sorted(expected))
        for when, amount in expected.items():
            self.assertAlmostEqual(found[when], amount, places=2)

    def test_a_small_benefit_is_one_payment(self):
        """The 2025 return's credit is 890 - 5% x (62,000 - 46,432) = 111.60, 27.90 a quarter: paid in July. The 2024 one's,
        698 - 5% x (57,000 - 45,521) = 124.05, was paid in July 2025; half of it is the one-time payment."""
        spec = with_robin(parent(canada=returns(y2024=57000, y2025=62000)), canada=returns(y2024=0, y2025=0))
        found = paid(ran(spec), "gst_credit")
        self.assertEqual(sorted(found), [(2026, 6), (2026, 7)])
        self.assertAlmostEqual(found[(2026, 6)], 62.025, places=2)
        self.assertAlmostEqual(found[(2026, 7)], 111.60, places=2)

    def test_the_trillium_benefit_on_the_rent_paid(self):
        # 2026: 12,000 of rent, 2,400 of occupancy cost: 290 + 240 + 73 = 603, and 378. In all 981: 81.75 a month from July 2027
        # (no inflation). The 2025 return: 378 and no rent: one payment in July 2026.
        flat = {"kind": "rental", "name": "Flat", "rent_monthly": 1000, "rent_growth_pct": 0}
        spec = parent(end=2027, housing=[flat], canada=returns(y2024=0, y2025=0))
        found = paid(ran(spec), "trillium")
        self.assertAlmostEqual(found.pop((2026, 7)), 378, places=2)
        # Before that the 2024 return's 371 is more than the 360 of its year: 30.92 a month.
        self.assertAlmostEqual(found[(2026, 1)], 371 / 12, places=2)
        self.assertEqual([when for when in found if when > (2026, 6)], [(2027, month) for month in range(7, 13)])
        self.assertAlmostEqual(found[(2027, 7)], 81.75, places=2)

    def test_the_mother_is_paid(self):
        spec = with_robin(parent(kit(2020), canada=returns(y2024=0, y2025=0)), canada=returns(y2024=0, y2025=0))
        model = ran(spec)
        robin = model.household.people["robin"]
        owners = {entry.agent_id for entry in model.ledger.entries if entry.source == "CA: ccb"}
        self.assertEqual(owners, {robin.unique_id})


class TestAFamilyThatChanges(unittest.TestCase):
    def test_a_recipient_dies(self):
        """Robin dies in September 2026. That month's payment goes to Pat, and from October the benefit is figured on Pat's
        income alone: 2025's 100,000 between them, 40,000 of it Pat's."""
        spec = with_robin(parent(kit(2015), canada=returns(y2024=0, y2025=40000)), canada=returns(y2024=0, y2025=60000))
        model = ran(dies(spec, "robin", 2026, 9))
        found = paid(model, "ccb")
        # 6,883 - 3,671.896 = 3,211.104; then 6,883 - 7% x (40,000 - 38,237) = 6,759.59.
        self.assertAlmostEqual(found[(2026, 9)], 3211.104 / 12, places=2)
        self.assertAlmostEqual(found[(2026, 10)], 6759.59 / 12, places=2)
        self.assertAlmostEqual(found[(2026, 12)], 6759.59 / 12, places=2)
        # The credit of October is a single parent's: 445 + 445 + 234 = 1,124.
        self.assertAlmostEqual(paid(model, "gst_credit")[(2026, 10)], 281, places=2)

    def test_the_only_parent_dies(self):
        """The child goes to Robin, the heir, who has the benefit from the next month on Robin's own income. Pat's estate has
        September's."""
        spec = parent(kit(2015), canada=returns(y2024=0, y2025=0))
        spec = with_robin(spec, married=False, canada=returns(y2024=0, y2025=45000))
        model = ran(dies(spec, "pat", 2026, 9))
        found = paid(model, "ccb")
        self.assertAlmostEqual(found[(2026, 8)], 6883 / 12, places=2)
        self.assertAlmostEqual(found[(2026, 9)], 6883 / 12, places=2)
        self.assertAlmostEqual(found[(2026, 10)], (6883 - 473.41) / 12, places=2)

    def test_nobody_is_left(self):
        spec = dies(parent(kit(2015), canada=returns(y2024=0, y2025=0)), "pat", 2026, 9)
        model = ran(spec)
        self.assertEqual(max(paid(model, "ccb")), (2026, 9))
        self.assertFalse([when for when in model.scheduled_benefits if when > (2026, 9)])

    def test_a_marriage(self):
        """Pat and Robin marry in September 2026: from October both incomes count, 0 and 45,000."""
        spec = parent(kit(2015), canada=returns(y2024=0, y2025=0))
        spec = with_robin(spec, year=2026, month=9, canada=returns(y2024=0, y2025=45000))
        model = ran(spec)
        found = paid(model, "ccb")
        self.assertAlmostEqual(found[(2026, 9)], 6883 / 12, places=2)
        self.assertAlmostEqual(found[(2026, 10)], (6883 - 473.41) / 12, places=2)
        # The credits of July: Pat's 1,124 / 4 and Robin's 679 / 4; of October, the couple's (890 + 234) / 4.
        credit = paid(model, "gst_credit")
        self.assertAlmostEqual(credit[(2026, 7)], (1124 + 679) / 4, places=2)
        self.assertAlmostEqual(credit[(2026, 10)], 1124 / 4, places=2)

    def test_what_was_paid_ahead_is_taken_off(self):
        """The couple's credit of 111.60 was paid in July 2026. Robin, who had all the income, dies in August: Pat's own is 445 a
        year, two quarters of it 222.50 after December's settlement's, less half of the 111.60 a year had for them."""
        spec = with_robin(parent(canada=returns(y2024=0, y2025=0), end=2027), canada=returns(y2024=57000, y2025=62000))
        credit = paid(ran(dies(spec, "robin", 2026, 8)), "gst_credit")
        self.assertAlmostEqual(credit[(2026, 7)], 111.60, places=2)
        # October, January and April: 445 / 4 = 111.25 each, less 111.60 / 4 = 27.90 each.
        for when in ((2026, 10), (2027, 1), (2027, 4)):
            self.assertAlmostEqual(credit[when], 83.35, places=2)


class TestASmallBenefitThatBeginsLater(unittest.TestCase):
    """It is paid in the first month with an amount: Guide T4114, "one lump-sum payment on July 20, 2026 or at a later date"."""

    def paid_to_june(self, spec: dict, kind: str) -> dict:
        """What is paid of the first benefit years, to June 2027, to the cent."""
        found = paid(ran(spec), kind)
        return {when: round(amount, 2) for when, amount in sorted(found.items()) if when <= (2027, 6)}

    def test_a_birth_late_in_the_benefit_year(self):
        # Born in May 2027, 165,000: (8,157 - 3,123 - 3.2% x 82,153 = 2,628.896) / 12 = 200.43 for June, the only month.
        spec = parent(kit(2027, 5), end=2027, canada=returns(y2024=165000, y2025=165000))
        self.assertEqual(self.paid_to_june(spec, "ccb"), {(2027, 6): 200.43})

    def test_a_birth_in_the_first_year_of_a_run(self):
        # Born in May 2026, 150,000: (7,997 - 3,061 - 3.2% x 68,778 = 2,200.896) / 12 = 227.93 for June; then
        # (8,157 - 3,123 - 3.2% x 67,153 = 2,148.896) / 12 = 240.43.
        spec = parent(kit(2026, 5), end=2026, canada=returns(y2024=150000, y2025=150000))
        found = self.paid_to_june(spec, "ccb")
        self.assertEqual(
            {when: found.get(when) for when in ((2026, 6), (2026, 7))}, {(2026, 6): 227.93, (2026, 7): 240.43}
        )
        self.assertEqual(min(found), (2026, 6))

    def test_several_months_are_one_payment(self):
        # Born in March 2027, 230,000: 8,157 - 3,123 - 3.2% x 147,153 = 325.104 a year, 27.09 a month, for April to June.
        spec = parent(kit(2027, 3), end=2027, canada=returns(y2024=230000, y2025=230000))
        self.assertEqual(self.paid_to_june(spec, "ccb"), {(2027, 4): 81.28})

    def test_a_nineteenth_birthday(self):
        # 19 in February 2026, 15,001: 349 + 2% x 3,664 = 422.28, 105.57 for April; June's payment is for January, when they were
        # 18. From July, 15,000: 445 + 2% x 3,436 = 513.72.
        spec = parent(canada=returns(y2024=15001, y2025=15000))
        spec["people"][0].update(age=18, birth="2007-02")
        self.assertEqual(
            self.paid_to_june(spec, "gst_credit"), {(2026, 4): 105.57, (2026, 7): 128.43, (2026, 10): 128.43}
        )

    def test_a_birth_after_the_one_payment_of_july(self):
        """The credit of July 2026 is 679 - 5% x (57,000 - 46,432) = 150.60, 37.65 a quarter: at once. With a child it is
        445 + 445 + 234 - 528.40 = 595.60. Born in September: 148.90 a quarter from October, of which July's had 37.65."""
        spec = parent(kit(2026, 9), end=2027, canada=returns(y2024=0, y2025=57000))
        found = self.paid_to_june(spec, "gst_credit")
        expected = {(2026, 7): 150.60, (2026, 10): 111.25, (2027, 1): 111.25, (2027, 4): 111.25}
        self.assertEqual({when: amount for when, amount in found.items() if when >= (2026, 7)}, expected)

    def test_what_a_birth_adds_to_a_benefit_paid_before_the_run(self):
        """A couple's credit at 57,001 in 2024 is 698 - 5% x 11,480 = 124, paid in July 2025. A child born in February
        2026 adds 184 a year: 46 in April."""
        spec = with_robin(parent(kit(2026, 2), canada=returns(y2024=57001, y2025=0)), canada=returns(y2024=0, y2025=0))
        found = self.paid_to_june(spec, "gst_credit")
        self.assertEqual({when: found[when] for when in found if when < (2026, 7)}, {(2026, 4): 46.0, (2026, 6): 62.0})

    def test_a_birthday_does_not_move_the_one_payment(self):
        # Two children, 240,000: 8,157 + 6,883 - 6,022 - 5.7% x 157,153 = 60.279 a year; from the 18th birthday in September one
        # child of 5 is left: 8,157 - 3,123 - 3.2% x 157,153 = 5.104 a year. Three months and nine: 15.07 + 3.83.
        spec = parent(kit(2008, 9), kit(2021, 12), end=2027, canada=returns(y2024=240000, y2025=240000))
        self.assertEqual(self.paid_to_june(spec, "ccb")[(2026, 7)], 18.90)

    def test_a_marriage_before_the_payment(self):
        """The one payment of June 2027 is still to come when the parents marry in April, so nothing was paid ahead: 60,000
        more makes it 200.4253 - 3.2% x 60,000 / 12 = 40.43."""
        spec = parent(kit(2027, 5), end=2027, canada=returns(y2024=165000, y2025=165000))
        spec = with_robin(spec, year=2027, month=4, canada=returns(y2024=60000, y2025=60000))
        self.assertEqual(self.paid_to_june(spec, "ccb"), {(2027, 6): 40.43})

    def test_a_marriage_after_the_payment(self):
        """Born in February 2027, 220,000: 645.104 a year, 53.7587 a month for March to June: 215.03 in March. In April they marry
        and Robin has no income: May and June are paid already."""
        spec = parent(kit(2027, 2), end=2027, canada=returns(y2024=220000, y2025=220000))
        spec = with_robin(spec, year=2027, month=4, canada=returns(y2024=0, y2025=0))
        self.assertEqual(self.paid_to_june(spec, "ccb"), {(2027, 3): 215.03})

    def test_a_death_after_the_payment(self):
        """The same with the couple married, and Robin, who has 175,000 of the 220,000, dies in April. Pat's own is
        8,157 - 7% x (45,000 - 38,237) = 7,683.59, 640.299 a month, less the 53.7587 a month that March's payment had."""
        spec = parent(kit(2027, 2), end=2027, canada=returns(y2024=0, y2025=45000))
        spec = dies(with_robin(spec, canada=returns(y2024=0, y2025=175000)), "robin", 2027, 4)
        self.assertEqual(self.paid_to_june(spec, "ccb"), {(2027, 3): 215.03, (2027, 5): 586.54, (2027, 6): 586.54})

    def test_two_changes_in_one_month(self):
        """Robin (0 income) and Pat (62,000) had 111.60 in July 2026, 27.90 a quarter. They have a child in August, and in the same
        month Robin dies. Pat's credit is 890 + 234 - 5% x 15,568 = 345.60, 86.40 a quarter, less 27.90."""
        spec = with_robin(
            parent(kit(2026, 8), end=2027, canada=returns(y2024=0, y2025=62000)), canada=returns(y2024=0, y2025=0)
        )
        found = self.paid_to_june(dies(spec, "robin", 2026, 8), "gst_credit")
        expected = {(2026, 7): 111.60, (2026, 10): 58.50, (2027, 1): 58.50, (2027, 4): 58.50}
        self.assertEqual({when: amount for when, amount in found.items() if when >= (2026, 7)}, expected)

    def test_the_trillium_benefit(self):
        """At most 500 a year is one payment. At 38,497 without rent, one adult has 378 - 4% x 9,450 = 0; with a child born in
        March 2027 the threshold is 37,273 (rather than 29,047): 756 - 4% x 1,224 = 707.04 a year, 58.92 for each of April to June."""
        law = JULY_2026.ontario_benefits
        year = trillium_amount(1, 1, False, 38497, HousingPaid(), law)
        self.assertLess(year / 4, law.single_payment_max)
        self.assertEqual(trillium_amount(1, 0, False, 38497, HousingPaid(), law), 0)
        spec = parent(kit(2027, 3), end=2027, canada=returns(y2024=38497, y2025=38497))
        self.assertEqual(self.paid_to_june(spec, "trillium"), {(2027, 4): round(year / 4, 2)})

    def test_the_least_trillium_benefit(self):
        """378 - 4% x 9,300 = 6 a year is paid as 10, in July."""
        spec = parent(canada=returns(y2024=100000, y2025=38347))
        self.assertEqual(self.paid_to_june(spec, "trillium"), {(2026, 7): 10.0})


class TestTheOneTimePayment(unittest.TestCase):
    """Twice January 2026's credit, for January's family (ITA s.122.5(3.004) and (4.4), "the month specified ... is January 2026")."""

    @staticmethod
    def june(spec: dict) -> tuple:
        """June 2026's payment and who has it, by id."""
        model = ran(spec)
        names = {person.unique_id: name for name, person in model.household.people.items()}
        found = [
            (names[entry.agent_id], round(entry.amount, 2))
            for entry in model.ledger.entries
            if entry.source == "CA: gst_credit" and (entry.year, entry.month) == (2026, 6)
        ]
        return tuple(sorted(found))

    def couple(self, **more) -> dict:
        spec = parent(kit(2020), canada=returns(y2024=20000, y2025=20000))
        return with_robin(spec, canada=returns(y2024=30001, y2025=30001), **more)

    def test_a_marriage(self):
        # Pat with a child: 882 a year. Robin alone: 349 + 184 = 533. Half of each, also when they marry in January.
        for month in (1, 3, 5):
            with self.subTest(month=month):
                spec = self.couple(year=2026, month=month)
                self.assertEqual(self.june(spec), (("pat", 441.0), ("robin", 266.5)))

    def test_a_death(self):
        # The couple's year: 698 + 184 - 5% x (50,001 - 45,521) = 658. Whoever dies, the other has half of it.
        for one, other in (("pat", "robin"), ("robin", "pat")):
            for month in (1, 3, 5, 6):
                with self.subTest(dies=one, month=month):
                    self.assertEqual(self.june(dies(self.couple(), one, 2026, month)), ((other, 329.0),))

    def test_a_marriage_and_a_death(self):
        """Robin has their own and the one of the spouse who died."""
        spec = dies(self.couple(year=2026, month=2), "pat", 2026, 4)
        self.assertEqual(self.june(spec), (("robin", 266.5), ("robin", 441.0)))

    def test_both_die(self):
        spec = dies(dies(self.couple(), "pat", 2026, 2), "robin", 2026, 4)
        self.assertEqual(self.june(spec), ())

    def test_nobody_has_the_payment_of_a_person_without_a_spouse(self):
        """The heir takes the child, but has the payment of their own January only."""
        spec = dies(self.couple(married=False), "pat", 2026, 3)
        self.assertEqual(self.june(spec), (("robin", 266.5),))
        self.assertEqual(self.june(dies(parent(canada=returns(y2024=0, y2025=0)), "pat", 2026, 3)), ())

    def test_a_run_that_starts_after_january(self):
        """The family of the start is January's, and what changes later does not count."""
        for start, month in ((2, 3), (5, 5), (6, 6)):
            with self.subTest(start=start):
                spec = self.couple(year=2026, month=month)
                for person in ("pat", "robin"):
                    add_returns(spec, person, returns(y2026=0))
                spec["meta"].update(start=f"2026-{start:02}")
                self.assertEqual(self.june(spec), (("pat", 441.0), ("robin", 266.5)))
        spec = self.couple()
        for person in ("pat", "robin"):
            add_returns(spec, person, returns(y2026=0))
        spec["meta"].update(start="2026-07", end_year=2027)
        for person in ("pat", "robin"):
            held = history(spec, person)
            held["returns"] = [one for one in held["returns"] if one["year"] > 2024]
        self.assertEqual(self.june(spec), ())

    def test_a_household_saved_and_loaded_has_it_once(self):
        """Saved after each month from January to June, and after a marriage in March: the couple's 329 of the family at the start."""
        cases = [(months, {}, 329) for months in range(1, 7)]
        cases += [(months, {"year": 2026, "month": 3}, 329) for months in (3, 5)]
        cases += [(6, {"year": 2026, "month": 3}, 441 + 266.5)]
        for months, married, due in cases:
            with self.subTest(months=months, married=married):
                spec = self.couple(**married)
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                for _ in range(months):
                    model.step()
                before = paid(model, "gst_credit").get((2026, 6), 0.0)
                saved = spec_from_model(model)
                again = build(saved, seed=1)
                again.run()
                self.assertAlmostEqual(before + paid(again, "gst_credit").get((2026, 6), 0.0), due, places=2)


class TestTheSpec(unittest.TestCase):
    def test_a_family_is_accepted(self):
        found = codes(parent(kit(2020), canada=returns(y2024=0, y2025=0)))
        for code in ("country_data_incomplete", "country_data_partial", "earlier_returns_not_given"):
            self.assertNotIn(code, found)

    def test_a_child_needs_a_cost(self):
        child = kit(2010, 6)
        del child["cost_override_annual"], child["college_cost_annual"]
        spec = parent(child, canada=returns(y2024=0, y2025=0))
        findings = [f for f in validate_spec(loads(yaml.safe_dump(spec))) if f.code == "child_cost_not_given"]
        self.assertEqual([f.path for f in findings], ["people[0].children[0].cost_override_annual"])  # 18 in 2028
        spec["meta"]["end_year"] = 2028
        self.assertEqual(codes(spec).count("child_cost_not_given"), 2)

    def test_a_child_built_without_a_cost_stops_the_run(self):
        model = build(yaml.safe_dump(parent()), seed=1, checks="strict")
        Child(model.household.people["pat"], "Kit", 2020)
        with self.assertRaises(MissingCostLevelsError):
            model.run()

    def test_the_earlier_returns_a_run_needs(self):
        family = parent(kit(2020))
        self.assertIn("earlier_returns_not_given", codes(family))
        self.assertNotIn("earlier_returns_not_given", codes(parent()))  # documented, not a warning, without a child
        only_one = with_robin(parent(canada=returns(y2024=0, y2025=0)))
        self.assertIn("earlier_returns_not_given", codes(only_one))
        self.assertIn("earlier_return_year", codes(parent(canada=returns(y2023=0))))
        twice = parent(canada=returns(y2025=0))
        history(twice, "pat")["returns"] *= 2
        self.assertIn("earlier_return_year", codes(twice))

    def test_a_run_from_september_needs_its_own_years_return(self):
        """The model has four months of 2026, so the entered return sets the benefits of July 2027."""
        spec = parent(kit(2020), end=2027, canada=returns(y2025=0, y2026=45000))
        spec["meta"]["start"] = "2026-09"
        self.assertNotIn("earlier_return_year", codes(spec))
        found = paid(ran(spec), "ccb")
        self.assertEqual(min(found), (2026, 9))
        # 7,062 - 7% x (45,000 - 39,231) = 6,658.17.
        self.assertAlmostEqual(found[(2027, 7)], 6658.17 / 12, places=2)

    def test_the_returns_are_written_back(self):
        flat = {"kind": "rental", "name": "Flat", "rent_monthly": 1000, "rent_growth_pct": 0}
        spec = parent(kit(2020), end=2027, housing=[flat], canada=returns(y2024=100, y2025=200))
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        entered = spec_from_model(model).people[0].tax_history.canada.returns
        self.assertEqual([(one.year, one.net_income) for one in entered], [(2024, 100), (2025, 200)])
        for _ in range(12):
            model.step()
        later = spec_from_model(model).people[0].tax_history.canada.returns
        self.assertEqual(
            [(one.year, one.net_income, one.rent_annual) for one in later], [(2025, 200, 0), (2026, 0, 12000)]
        )


if __name__ == "__main__":
    unittest.main()
