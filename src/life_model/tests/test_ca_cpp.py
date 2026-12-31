# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canada Pension Plan (feature ``cpp``): the arithmetic against ESDC's published maximums, and the pensions a
household receives. Every amount is worked in a comment."""

import unittest
from unittest import mock

from ..countries.ca.config import CAConfigModel
from ..countries.ca.cpp import NOTHING, CPPYears, Parts, post_retirement, retirement_parts, survivor_amount
from ..countries.ca.pensions import CA_CPP
from ..spec.validate import validate_spec
from ..tax.income import IncomeLedger
from .test_ca_payroll import employee, returned, run

CONFIG = CAConfigModel.load_defaults()
HISTORY = CONFIG.cpp_history
LAW = {year: CONFIG.tax_years[year].pensions for year in (2026, 2027)}
AGES = (18, 70)


def _payroll(year):
    return CONFIG.tax_years[year].payroll


YEARS = CPPYears(
    ympe=lambda y: HISTORY.ympe[y] if y < 2026 else _payroll(y).cpp_ympe,
    yampe=lambda y: HISTORY.yampe.get(y) if y < 2026 else _payroll(y).cpp2_yampe,
    basic_exemption=lambda y: HISTORY.basic_exemption[y] if y < 2026 else _payroll(y).cpp_basic_exemption,
    first_counted=lambda y: 0.0 if y < 2019 else HISTORY.first_additional_counted_pct.get(y, 100) / 100,
    first_year=1966,
)


def month(year, number):
    return year * 12 + number - 1


def pension(earnings, *, born, start, **options) -> Parts:
    return retirement_parts(
        earnings,
        birth=month(*born),
        end=month(*start),
        reference_year=start[0],
        years=YEARS,
        law=LAW[start[0]],
        ages=AGES,
        **options,
    )


MAXIMUM = dict.fromkeys(range(1966, 2028), 1_000_000.0)


class TestThePublishedMaximums(unittest.TestCase):
    """ESDC, "Maximum Benefit Amounts and Related Figures", 2026 and 2027."""

    def test_the_retirement_pension_at_65(self):
        """2026: the YMPE average is (74,600 + 71,300 + 68,500 + 66,600 + 64,900) / 5 = 69,180, or 5,765 a month.
        Base 25% = 1,441.25. First: (0.15 + 0.3 + 0.5 + 0.75 + 3) x 12 / 480 = 0.1175 of it at 8.33% = 56.43. Second:
        (4,700 / 68,500 + 9,900 / 71,300) x 12 / 480 at 33.33% = 9.97. Total 1,507.65.
        2027: 71,540, or 5,961.67 a month: 1,490.42 + 0.1425 x 496.61 = 70.77 + 17.23 = 1,578.42."""
        for year, parts in ((2026, (1441.25, 56.43, 9.97)), (2027, (1490.42, 70.77, 17.23))):
            with self.subTest(year=year):
                found = pension(MAXIMUM, born=(year - 66, 12), start=(year, 1))
                for mine, stated in zip((found.base, found.first, found.second), parts, strict=True):
                    self.assertAlmostEqual(mine, stated, delta=0.005)
                self.assertAlmostEqual(found.total, LAW[year].cpp_maximum_monthly_at_65, delta=0.01)

    def test_the_post_retirement_benefit_at_65(self):
        """2026: 69,180 x (0.625% + 0.208% + 9,900 / 71,300 x 0.833%) / 12 = 54.69; 2027: 56.58."""
        for year, stated in ((2026, 54.69), (2027, 56.58)):
            born = month(year - 66, 12)
            found = post_retirement(1e6, year - 1, birth=born, months_before=0, years=YEARS, law=LAW[year])
            self.assertAlmostEqual(found, stated, delta=0.005)

    def test_the_survivors_pension(self):
        """Before 65: the flat part + 37.5% of the maximum: 238.17 + 565.37 = 803.54 (2027: 244.60 + 591.91 = 836.51).
        From 65: 60% = 904.59 (947.05). With the maximum retirement pension: nothing of the base part (it is at its
        maximum) and 60% x 60% of the other two: 0.36 x 66.40 = 23.90, 1,531.55 in all (published 1,531.56; 2027: 1,610.10)."""
        for year, young, old, both in ((2026, 803.54, 904.59, 1531.56), (2027, 836.51, 947.05, 1610.10)):
            law = LAW[year]
            most = pension(MAXIMUM, born=(year - 66, 12), start=(year, 1))
            with self.subTest(year=year):
                alone = [survivor_amount(most, None, from_normal_age=s, most=0, law=law) for s in (False, True)]
                self.assertAlmostEqual(alone[0][0], young, delta=0.01)
                self.assertAlmostEqual(alone[1][0], old, delta=0.01)
                paid, lost = survivor_amount(most, most, from_normal_age=True, most=most.base, law=law)
                self.assertAlmostEqual(most.total + paid, both, delta=0.02)  # ESDC rounds each part
                self.assertAlmostEqual(paid + lost, alone[1][0], places=9)


class TestTheRecord(unittest.TestCase):
    def test_the_general_drop_out(self):
        """Born January 1961: 18 in January 1979, so the period is February 1979 to January 2026 = 564 months. 17% is
        95.88, so 96 months go and 468 are left. Maximum earnings in all years but the ten of 1981-1990 (120 months):
        96 of the 120 empty months are dropped, and 444 of 468 months count: 1,441.25 x 444 / 468 = 1,367.34 (February
        2026: the average is still 2026's)."""
        earnings = {y: a for y, a in MAXIMUM.items() if not 1981 <= y <= 1990}
        self.assertAlmostEqual(pension(earnings, born=(1961, 1), start=(2026, 2)).base, 1367.34, delta=0.005)

    def test_the_child_rearing_drop_out(self):
        """The same person had a child in December 1980: the 84 months of 1981-1987 have no earnings and leave the period
        (564 - 84 = 480 months). 17% is 81.6, so 82 of which the 36 empty months of 1988-1990 are 36: the full pension."""
        earnings = {y: a for y, a in MAXIMUM.items() if not 1981 <= y <= 1990}
        found = pension(earnings, born=(1961, 1), start=(2026, 2), children=(month(1980, 12),))
        self.assertAlmostEqual(found.base, 1441.25, places=6)

    def test_a_low_year_with_a_child_is_dropped_too(self):
        """Half the maximum for 1981-1987 (84 months with a child) is under the average, so those months leave as well."""
        earnings = {y: (HISTORY.ympe[y] / 2 if 1981 <= y <= 1987 else a) for y, a in MAXIMUM.items() if y < 2026}
        found = pension({**earnings, 2026: 1e6}, born=(1961, 1), start=(2026, 2), children=(month(1980, 12),))
        self.assertAlmostEqual(found.base, 1441.25, places=6)

    def test_work_after_65_replaces_low_months(self):
        """Born January 1956 and starting in February 2026: 60 months after 65 (February 2021 to January 2026) replace the
        60 lowest. Period: February 1974 to January 2026 = 624 months, less 60 = 564, less 96 = 468. With no earnings
        in 1974-1986 (155 months), 156 months leave: the full base pension."""
        earnings = {y: a for y, a in MAXIMUM.items() if y >= 1987}
        self.assertAlmostEqual(pension(earnings, born=(1956, 1), start=(2026, 2)).base, 1441.25, places=6)

    def test_a_year_at_the_exemption_counts_for_nothing(self):
        self.assertEqual(pension({2025: 3500.0}, born=(1960, 12), start=(2026, 1)), NOTHING)
        self.assertGreater(pension({2025: 3501.0}, born=(1960, 12), start=(2026, 1)).base, 0)

    def test_a_short_record_is_averaged_over_120_months(self):
        """Born January 2000, dead at 26 in January 2026 (February is the first month after): the period is February 2018
        to January 2026 = 96 months, so a retirement pension divides by 120 and a survivor's by 96: with maximum
        earnings 1,441.25 x 96 / 120 = 1,153, and 1,441.25."""
        record = {"born": (2000, 1), "start": (2026, 2)}
        self.assertAlmostEqual(pension(MAXIMUM, **record).base, 1153.0, places=6)
        self.assertAlmostEqual(pension(MAXIMUM, **record, fewest_months=36).base, 1441.25, places=6)


def household(*people: dict, end: int = 2028, events=(), married: bool = False, inflation: float = 2.0) -> dict:
    """Ontario residents without work unless they have ``jobs``, each with ``public_pensions``' ca_cpp entry ``cpp``."""
    spec = employee()
    spec["meta"] |= {
        "end_year": end,
        "accepted_warnings": [*spec["meta"]["accepted_warnings"], "unmarried_adults", "cpp_record_not_given"],
    }
    spec["economy"] = {"inflation_pct": inflation}
    spec["events"] = list(events)
    spec["people"] = []
    for name, person in zip(("Pat", "Robin"), people, strict=False):
        key, (year, born) = name.lower(), person["birth"].split("-")
        bank = {"kind": "bank", "id": f"{key}_bank", "company": "Community Bank", "balance": 300000, "interest_pct": 0}
        cpp = person.pop("cpp", None)
        entry = {} if cpp is None else {"public_pensions": [{"program": "ca_cpp", **cpp}]}
        base = employee(
            jobs=[], id=key, name=name, age=2025 - int(year) + (born == "01"), retirement_age=70, accounts=[bank]
        )
        spec["people"].append({**base["people"][0], **entry, **person})
    if married:
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    return spec


def paid(spec: dict):
    """The built model, the run's result and each person's public pension by month: ``{name: {(year, month): amount}}``."""
    received: dict[str, dict] = {}
    book = IncomeLedger.add_social_security

    def recorded(ledger, benefit, *args, **kwargs):
        person = kwargs["origin"].person
        mine, now = received.setdefault(person.name, {}), (person.model.year, person.model.month)
        mine[now] = mine.get(now, 0.0) + benefit
        return book(ledger, benefit, *args, **kwargs)

    with mock.patch.object(IncomeLedger, "add_social_security", recorded):
        model, result = run(spec)
    return model, result, received


def codes(spec: dict) -> list[str]:
    return [f.code for f in validate_spec(spec, include_accepted=True) if f.code]


DIES = {"action": "die", "person": "pat"}


class TestTheRetirementPension(unittest.TestCase):
    def test_a_statements_pension_from_the_month_after_the_birthday(self):
        """65 in June 2026: 1,000 from July, x 1.027 in 2027 and x 1.02 (the inflation of 2027) in 2028. It is line 11400
        of the return: 6,000 in 2026."""
        spec = household({"birth": "1961-06", "cpp": {"statement_at_65_monthly": 1000, "claim_age": 65}})
        model, result, received = paid(spec)
        got = received["Pat"]
        self.assertEqual(min(got), (2026, 7))
        for when, amount in (((2026, 7), 1000), ((2026, 12), 1000), ((2027, 1), 1027), ((2028, 12), 1047.54)):
            self.assertAlmostEqual(got[when], amount, places=6)
        self.assertAlmostEqual(returned(result, model, "pat", 2026).detail.lines["T1:11400"], 6000, places=6)

    def test_an_early_and_a_late_pension(self):
        """At 60 in January 2027: 60 months early, x 0.64, from February, on a statement grown with the YMPE average
        (71,540 / 69,180): 1,000 x 1.034114 x 0.64 = 661.83. At 70 in January 2026: x 1.42 = 1,420. At 62 and a half
        (an event in July 2026, born in January 1964): 30 months early, x 0.82 = 820, from August."""
        early = household({"birth": "1967-01", "cpp": {"statement_at_65_monthly": 1000, "claim_age": 60}}, end=2027)
        got = paid(early)[2]["Pat"]
        self.assertEqual(min(got), (2027, 2))
        self.assertAlmostEqual(got[2027, 2], 661.83, delta=0.005)
        late = household({"birth": "1956-01", "cpp": {"statement_at_65_monthly": 1000, "claim_age": 70}}, end=2026)
        got = paid(late)[2]["Pat"]
        self.assertEqual((min(got), len(got)), ((2026, 2), 11))
        self.assertAlmostEqual(got[2026, 2], 1420, places=6)
        claim = {"action": "claim_public_pension", "program": "ca_cpp", "person": "pat"}
        half = household(
            {"birth": "1964-01", "cpp": {"statement_at_65_monthly": 1000}},
            end=2026,
            events=[{**claim, "at": {"year": 2026, "month": 7}}],
        )
        got = paid(half)[2]["Pat"]
        self.assertEqual(min(got), (2026, 8))
        self.assertAlmostEqual(got[2026, 8], 820, places=6)

    def test_a_pension_already_paid(self):
        """800 a month from January 2026, claimed at 62: 821.60 in 2027."""
        spec = household({"birth": "1961-06", "cpp": {"pension_paid_monthly": 800, "claim_age": 62}}, end=2027)
        got = paid(spec)[2]["Pat"]
        self.assertAlmostEqual(got[2026, 1], 800, places=9)
        self.assertAlmostEqual(got[2027, 1], 821.60, places=9)

    def test_the_record_with_the_runs_own_work(self):
        """Maximum earnings since 1979 and through 2026, 65 in December 2026: ESDC's 2027 maximum, 1,578.42."""
        history = {year: 200000 for year in range(1979, 2026)}
        job = {"id": "job", "company": "Example Analytics", "salary_annual": 100000}
        spec = household(
            {"birth": "1961-12", "cpp": {"earnings_history": history, "claim_age": 65}, "jobs": [job]}, end=2027
        )
        model, _, received = paid(spec)
        got = received["Pat"]
        self.assertEqual(min(got), (2027, 1))
        self.assertAlmostEqual(got[2027, 1], 1578.42, delta=0.01)
        record = model.household.people["pat"].profile("CA").pension_records["ca_cpp"]
        self.assertEqual((record.earnings(2025), record.earnings(2026)), (81200, 85000))  # each year's maximum

    def test_work_while_receiving(self):
        """Maximum earnings while receiving since before the run, 65 in December 2025. From January 2027, for 2026: ESDC's
        maximum post-retirement benefit at 65, 56.58, x 1.084 for the 12 months past 65 = 61.33. In 2028 the pension and
        that benefit rise by 2%, and 2027's work adds another, at 24 months past 65 (x 1.168)."""
        job = {"id": "job", "company": "Example Analytics", "salary_annual": 100000}
        spec = household(
            {"birth": "1960-12", "cpp": {"pension_paid_monthly": 1000, "claim_age": 65}, "jobs": [job]}, end=2028
        )
        got = paid(spec)[2]["Pat"]
        self.assertAlmostEqual(got[2026, 12], 1000, places=6)
        self.assertAlmostEqual(got[2027, 1], 1027 + 61.33, delta=0.01)
        # 2028's average: YMPE 76,700 x 1.02 = 78,200 (to 100), so (78,200 + 76,700 + 74,600 + 71,300 + 68,500) / 5 =
        # 73,860. 73,860 x (0.833% + 10,700 / 76,700 x 0.833%) / 12 = 58.42, x 1.168 = 68.23.
        self.assertAlmostEqual(got[2028, 1], 1088.33 * 1.02 + 68.23, delta=0.02)

    def test_work_in_the_year_someone_turns_70(self):
        """70 in June 2026, receiving 1,000 since 65, with a salary of 150,000: contributions are for January to June, on
        75,000 and half the year's maximums (s.17). Base: 74,600 / 2 = 37,300. Second: 85,000 / 2 - 37,300 = 5,200. From January
        2027: 71,540 x (0.5 x (0.625% + 0.208%) + 5,200 / 74,600 x 0.833%) x 1.42 / 12 = 40.17. In 2028 it is only
        indexed."""
        job = {"id": "job", "company": "Example Analytics", "salary_annual": 150000}
        spec = household(
            {
                "birth": "1956-06",
                "cpp": {"pension_paid_monthly": 1000, "claim_age": 65},
                "jobs": [job],
                "retirement_age": 75,
            },
            end=2028,
        )
        got = paid(spec)[2]["Pat"]
        self.assertAlmostEqual(got[2027, 1], 1027 + 40.17, delta=0.005)
        self.assertAlmostEqual(got[2028, 1], (1027 + 40.17) * 1.02, delta=0.01)

    def test_the_adjustment_follows_the_year_the_pension_started(self):
        """Canada Pension Plan Regulations, ss.78.3 and 78.4, for 60 months early (at 60) and late (at 70), first paid in
        February: early 0.50% a month in 2011 (x 0.70), 0.52% in 2012, 0.54%, 0.56%, 0.58%, and 0.60% from 2016 (x 0.64);
        late 0.57% in 2011 (x 1.342), 0.64% in 2012 (x 1.384) and 0.70% from 2013 (x 1.42). Before 2011, 0.5% both ways
        (x 0.70 and x 1.30)."""
        early = {2005: 0.7, 2011: 0.7, 2012: 0.688, 2013: 0.676, 2014: 0.664, 2015: 0.652, 2016: 0.64, 2020: 0.64}
        late = {2005: 1.3, 2010: 1.3, 2011: 1.342, 2012: 1.384, 2013: 1.42, 2025: 1.42, 2026: 1.42}
        for age, factors in ((60, early), (70, late)):
            for year, factor in factors.items():
                spec = household(
                    {"birth": f"{year - age}-01", "cpp": {"pension_paid_monthly": 700, "claim_age": age}}, end=2026
                )
                if year == 2026:  # first paid in the run, in February
                    spec["people"][0]["public_pensions"][0] = {
                        "program": "ca_cpp",
                        "statement_at_65_monthly": 700,
                        "claim_age": age,
                    }
                with self.subTest(age=age, year=year):
                    model, _ = run(spec)
                    claim = model.household.people["pat"].public_pension("ca_cpp")
                    self.assertAlmostEqual(CA_CPP.adjustment(claim), factor, places=9)

    def test_a_record_first_paid_in_the_runs_first_month(self):
        """65 in December 2025, with maximum earnings since 1979: ESDC's 2026 maximum, 1,507.65, from January."""
        history = {year: 200000 for year in range(1979, 2026)}
        spec = household({"birth": "1960-12", "cpp": {"earnings_history": history, "claim_age": 65}}, end=2026)
        self.assertNotIn("pension_in_payment_mismatch", codes(spec))
        self.assertAlmostEqual(paid(spec)[2]["Pat"][2026, 1], 1507.65, delta=0.01)
        spec["people"][0]["birth"] = "1960-11"  # first paid in December 2025
        self.assertIn("pension_in_payment_mismatch", codes(spec))

    def test_who_never_contributed_has_none(self):
        claim = {"action": "claim_public_pension", "program": "ca_cpp", "person": "pat", "at": {"age": 65}}
        spec = household({"birth": "1961-06"}, end=2027, events=[claim])
        self.assertEqual(paid(spec)[2], {})
        spec["meta"]["accepted_warnings"].remove("cpp_record_not_given")
        self.assertIn("cpp_record_not_given", codes(spec))


class TestADeath(unittest.TestCase):
    def test_a_survivor_under_65_then_65(self):
        """Pat dies in June 2026, receiving 1,000 claimed at 65. Robin is 65 in March 2027 and has no pension: from July
        238.17 + 375 = 613.17; in January 2027 244.60 + 375 x 1.027 = 629.73; from April 60% x 1,027 = 616.20. The
        death benefit is 2,500 (Pat had a pension), on Robin's line 13000."""
        spec = household(
            {"birth": "1960-06", "cpp": {"pension_paid_monthly": 1000, "claim_age": 65}},
            {"birth": "1962-03"},
            end=2027,
            events=[{**DIES, "at": {"year": 2026}}],
            married=True,
        )
        model, result, received = paid(spec)
        self.assertEqual(max(received["Pat"]), (2026, 6))
        got = received["Robin"]
        self.assertEqual(min(got), (2026, 7))
        for when, amount in (((2026, 7), 613.17), ((2027, 1), 629.725), ((2027, 3), 629.725), ((2027, 4), 616.20)):
            self.assertAlmostEqual(got[when], amount, places=6)
        lines = returned(result, model, "robin", 2026).detail.lines
        self.assertAlmostEqual(lines["T1:13000"], 2500, places=6)
        self.assertAlmostEqual(lines["T1:11400"], 6 * 613.17, places=6)

    def test_a_survivor_with_a_pension_of_their_own(self):
        """Pat dies in June 2026 before claiming, with a statement of 1,000. Robin receives 512 claimed at 60 (800 before
        the reduction of 36%), and is over 65: 60% of 1,000 = 600, less 40% of 600 = 360 (under the maximum: 1,441.25 -
        800). What it lost, 240, is not reduced for the early start: (800 - 240) x 0.64 + 240 = 598.40. In all 958.40."""
        spec = household(
            {"birth": "1964-06", "cpp": {"statement_at_65_monthly": 1000}},
            {"birth": "1959-03", "cpp": {"pension_paid_monthly": 512, "claim_age": 60}},
            end=2026,
            events=[{**DIES, "at": {"year": 2026}}],
            married=True,
        )
        got = paid(spec)[2]["Robin"]
        self.assertAlmostEqual(got[2026, 6], 512, places=6)
        self.assertAlmostEqual(got[2026, 7], 958.40, places=6)

    def test_the_combined_maximum(self):
        """Both at 1,300 a month at 65: 60% is 780, less 312 = 468; but the base part of the two stops at 1,441.25, so
        141.25."""
        spec = household(
            {"birth": "1960-06", "cpp": {"pension_paid_monthly": 1300, "claim_age": 65}},
            {"birth": "1960-03", "cpp": {"pension_paid_monthly": 1300, "claim_age": 65}},
            end=2026,
            events=[{**DIES, "at": {"year": 2026}}],
            married=True,
        )
        self.assertAlmostEqual(paid(spec)[2]["Robin"][2026, 7], 1441.25, places=6)

    def test_post_retirement_benefits_are_not_in_a_survivors_pension(self):
        """Pat dies in June 2026, Robin is over 65. Robin's own: 1,450, of which 250 are post-retirement benefits; Pat had
        1,000. 60% is 600, less 40% of it = 360, but no more than 1,441.25 - 1,200 = 241.25: 1,691.25 from July, all
        indexed in 2027. Pat's own: 1,000, of which 250: Robin, without a pension, receives 60% of 750 = 450."""
        mine = {"pension_paid_monthly": 1450, "post_retirement_paid_monthly": 250, "claim_age": 65}
        theirs = {"pension_paid_monthly": 1000, "claim_age": 65}
        for pat, robin, before, after in (
            (theirs, mine, 1450, 1691.25),
            ({**theirs, "post_retirement_paid_monthly": 250}, None, None, 450),
        ):
            spec = household(
                {"birth": "1960-06", "cpp": pat},
                {"birth": "1959-03", "cpp": robin},
                end=2027,
                events=[{**DIES, "at": {"year": 2026}}],
                married=True,
            )
            with self.subTest(pat=pat):
                received = paid(spec)[2]
                self.assertAlmostEqual(received["Pat"][2026, 6], 1000, places=6)
                self.assertEqual(received["Robin"].get((2026, 6)), before)
                self.assertAlmostEqual(received["Robin"][2026, 7], after, places=6)
                self.assertAlmostEqual(received["Robin"][2027, 1], after * 1.027, places=6)

    def test_post_retirement_benefits_beside_a_survivors_pension_paid_since_before(self):
        """What is paid stays what was stated: 512 + 100 + 360 = 972, x 1.027 in 2027."""
        entry = {
            "pension_paid_monthly": 612,
            "post_retirement_paid_monthly": 100,
            "claim_age": 60,
            "survivor_pension_monthly": 360,
        }
        got = paid(household({"birth": "1959-03", "cpp": entry}, end=2027))[2]["Pat"]
        self.assertAlmostEqual(got[2026, 1], 972, places=6)
        self.assertAlmostEqual(got[2027, 1], 972 * 1.027, places=6)

    def test_a_survivors_pension_on_one_claimed_before_the_rates_changed(self):
        """Pat claimed at 60 in January of 2011, 2014 or 2016 and receives 1,000 less 60 months at that year's rate: 700,
        664 or 640. Robin, over 65 without a pension, receives 60% of 1,000 from July."""
        for year, amount in ((2011, 700), (2014, 664), (2016, 640)):
            spec = household(
                {"birth": f"{year - 60}-01", "cpp": {"pension_paid_monthly": amount, "claim_age": 60}},
                {"birth": "1958-03"},
                end=2026,
                events=[{**DIES, "at": {"year": 2026, "month": 6}}],
                married=True,
            )
            with self.subTest(year=year):
                received = paid(spec)[2]
                self.assertAlmostEqual(received["Pat"][2026, 6], amount, places=6)
                self.assertAlmostEqual(received["Robin"][2026, 7], 600, places=6)

    def test_years_raising_a_child_leave_the_test_of_the_record(self):
        """Pat, born June 1978, dies in June 2026 with 8 years of contributions (2018 to 2025). The period touches 1996 to
        2026 = 31 years, a third is 10.3. Children born in January 1999 and January 2004 exclude February 1999 to January 2011
        (s.49(d)): the years 2000 to 2010 leave whole and 20 are left, a third 6.7. With the first child alone (to January
        2006), 2000 to 2005 leave: 25, a third 8.3."""
        history = {year: 40000 for year in range(2018, 2026)}
        for children, pays in (([], False), (["1999-01"], False), (["1999-01", "2004-01"], True)):
            spec = household(
                {"birth": "1978-06", "cpp": {"earnings_history": history, "children_raised": children}},
                {"birth": "1978-03"},
                end=2026,
                events=[{**DIES, "at": {"year": 2026}}],
                married=True,
            )
            with self.subTest(children=children):
                model, result, received = paid(spec)
                self.assertEqual("Robin" in received, pays)
                lines = returned(result, model, "robin", 2026).detail.lines
                self.assertAlmostEqual(lines.get("T1:13000", 0), 2500 if pays else 0, places=6)

    def test_a_contributor_who_dies_young(self):
        """Pat dies in June 2026 at 40 (born June 1986), with the YMPE every year from 2006 (18 in June 2004): the period
        is July 2004 to June 2026 = 264 months, less 17% (44.88, so 45) = 219, all of them at the maximum: 1,441.25.
        2004's half year and 2005 (18 months) are among those dropped. First additional: the 90 months from 2019 count
        (0.15 + 0.3 + 0.5 + 0.75 + 1 + 1 + 1 + 0.5) x 12 = 62.4 / 480 of 5,765 at 8.33% = 62.43. Robin, 40, receives
        238.17 + 37.5% x 1,503.68 = 802.05."""
        history = {year: HISTORY.ympe[year] for year in range(2006, 2026)}
        job = {"id": "job", "company": "Example Analytics", "salary_annual": 74600}
        spec = household(
            {"birth": "1986-06", "cpp": {"earnings_history": history}, "jobs": [job]},
            {"birth": "1986-03"},
            end=2026,
            events=[{**DIES, "at": {"year": 2026}}],
            married=True,
        )
        self.assertAlmostEqual(paid(spec)[2]["Robin"][2026, 7], 802.05, delta=0.01)

    def test_a_short_record_gives_no_survivors_pension(self):
        """Born June 1966, dead at 60: 43 calendar years in the period (1984 to 2026), of which 9 with contributions."""
        history = {year: 50000 for year in range(2010, 2019)}
        for years, pays in ((history, False), ({**history, 2019: 50000}, True)):
            spec = household(
                {"birth": "1966-06", "cpp": {"earnings_history": years}},
                {"birth": "1966-03"},
                end=2026,
                events=[{**DIES, "at": {"year": 2026}}],
                married=True,
            )
            with self.subTest(years=len(years)):
                self.assertEqual("Robin" in paid(spec)[2], pays)

    def test_the_top_up_goes_to_the_estate_of_someone_single_who_never_had_a_pension(self):
        """An heir who is not the spouse: 2,500 + 2,500 on a statement not claimed; 2,500 on a pension in payment."""
        for cpp, amount in (
            ({"statement_at_65_monthly": 900}, 5000),
            ({"pension_paid_monthly": 900, "claim_age": 65}, 2500),
        ):
            spec = household(
                {"birth": "1960-06", "cpp": cpp},
                {"birth": "1990-03"},
                end=2026,
                events=[{**DIES, "at": {"year": 2026}}],
            )
            with self.subTest(cpp=cpp):
                model, result, _ = paid(spec)
                lines = returned(result, model, "robin", 2026).detail.lines
                self.assertAlmostEqual(lines["T1:13000"], amount, places=6)

    def test_a_survivors_pension_paid_since_before_the_run(self):
        """Robin, 64 until March 2026, receives 613.17: 238.17 + 37.5% of 1,000. From April (65): 600. With 512 of their
        own claimed at 60, 360 is what they say is paid beside it: both stay what they are, x 1.027 in 2027."""
        spec = household({"birth": "1961-03", "cpp": {"survivor_pension_monthly": 613.17}}, end=2026)
        got = paid(spec)[2]["Pat"]
        self.assertAlmostEqual(got[2026, 1], 613.17, places=6)
        self.assertAlmostEqual(got[2026, 4], 600, places=6)
        entry = {"pension_paid_monthly": 512, "claim_age": 60, "survivor_pension_monthly": 360}
        got = paid(household({"birth": "1959-03", "cpp": entry}, end=2027))[2]["Pat"]
        self.assertAlmostEqual(got[2026, 1], 872, places=6)
        self.assertAlmostEqual(got[2027, 1], 872 * 1.027, places=6)


class TestTheSpec(unittest.TestCase):
    def test_what_an_entry_must_say(self):
        """One source for the pension; what is paid already needs its claim age."""
        for entry in (
            {},
            {"claim_age": 65},
            {"statement_at_65_monthly": 900, "earnings_history": {2025: 50000}},
            {"pension_paid_monthly": 900},
            {"statement_at_65_monthly": 900, "post_retirement_paid_monthly": 100},
            {"pension_paid_monthly": 900, "post_retirement_paid_monthly": 901, "claim_age": 65},
        ):
            with self.subTest(entry=entry):
                self.assertTrue([f for f in validate_spec(household({"birth": "1961-06", "cpp": entry}))])

    def test_findings(self):
        for birth, entry, code in (
            ("1961-06", {"statement_at_65_monthly": 900, "claim_age": 59}, "claim_age_out_of_range"),
            ("1961-06", {"pension_paid_monthly": 900, "claim_age": 65}, "pension_in_payment_mismatch"),
            ("1958-06", {"earnings_history": {2020: 50000}, "claim_age": 65}, "pension_in_payment_mismatch"),
            ("1961-06", {"statement_at_65_monthly": 1600, "claim_age": 65}, "cpp_statement_above_maximum"),
            ("1957-06", {"statement_at_65_monthly": 900}, "public_pension_not_claimed"),
            (
                "1980-06",
                {"earnings_history": {2020: 50000}, "children_raised": ["2015-03"], "claim_age": 65},
                "cpp_child_credit_not_modeled",
            ),
        ):
            with self.subTest(code=code, birth=birth):
                self.assertIn(code, codes(household({"birth": birth, "cpp": entry})))
        clean = household({"birth": "1961-06", "cpp": {"statement_at_65_monthly": 900, "claim_age": 65}})
        self.assertEqual([c for c in codes(clean) if "cpp" in c or "pension" in c], [])

    def test_the_statements_maximum_is_the_start_years(self):
        """1,560 is over 2026's maximum at 65 (1,507.65) and under 2027's (1,578.42)."""
        for start, stated, found in ((2026, 1560, True), (2027, 1560, False), (2027, 1580, True)):
            spec = household(
                {"birth": "1963-06", "cpp": {"statement_at_65_monthly": stated, "claim_age": 65}}, end=2028
            )
            spec["meta"]["start_year"] = start
            spec["people"][0]["age"] = start - 1 - 1963
            with self.subTest(start=start, stated=stated):
                self.assertEqual("cpp_statement_above_maximum" in codes(spec), found)

    def test_the_years_of_a_record(self):
        """From the plan's first year, 1966, to the run's first; that one only for the months before the run."""
        for year, start, code in (
            (1965, "2026-01", "cpp_record_year_out_of_range"),
            (2027, "2026-01", "cpp_record_year_out_of_range"),
            (2026, "2026-01", "cpp_record_counted_twice"),
            (2026, "2026-07", None),
            (1966, "2026-01", None),
            (2025, "2026-01", None),
        ):
            spec = household({"birth": "1948-01", "cpp": {"earnings_history": {2000: 30000, year: 3000}}}, end=2027)
            spec["meta"]["start"] = start
            with self.subTest(year=year, start=start):
                self.assertEqual([f for f in validate_spec(spec) if f.path.startswith("meta")], [])
                self.assertEqual([c for c in codes(spec) if c.startswith("cpp_record")], [code] if code else [])

    def test_a_run_can_be_written_back(self):
        from ..spec import spec_from_model

        paid = {"pension_paid_monthly": 900.0, "post_retirement_paid_monthly": 100.0, "claim_age": 65}
        # What is paid in January 2027, after the increase of 2.7%.
        paid_then = paid | {"pension_paid_monthly": 924.3, "post_retirement_paid_monthly": 102.7}
        to_come = {"earnings_history": {2024: 50000}, "children_raised": ["1990-05"], "claim_age": 65}
        for birth, entry, then in (("1962-06", to_come, to_come), ("1958-06", paid, paid_then)):
            with self.subTest(entry=entry):
                model, _ = run(household({"birth": birth, "cpp": entry}, end=2026))
                (written,) = spec_from_model(model).people[0].public_pensions
                dumped = {
                    name: round(value, 6) if isinstance(value, float) else value
                    for name, value in written.model_dump(exclude_none=True).items()
                }
                self.assertEqual(dumped, {"program": "ca_cpp", **then})


if __name__ == "__main__":
    unittest.main()
