# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Old Age Security (feature ``oas``): the arithmetic, the pensions a household receives, the recovery tax on the return
and withheld from the payments, and what is not paid. Every amount is worked in a comment."""

import unittest
import warnings

from ..countries.ca.couple import couple_terms, settle_couple
from ..countries.ca.oas import first_qualified, pension_share, supplement_income
from ..countries.ca.pensions import CA_OAS
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return, recovery_tax
from ..insurance.public_pension import PublicPensionClaim
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .test_ca_cpp import CONFIG, DIES, LAW, codes, household, month, paid, returned

PENSIONS = LAW[2026]
BORN = month(1961, 6)  # 65 in June 2026


def pensioner(birth: str = "1961-06", *, lived: float = 45, claim_age: float = 65, stated=None, **person) -> dict:
    """A person who claims OAS at ``claim_age``, with ``lived`` years in Canada before the run."""
    entry = {"program": "ca_oas", "claim_age": claim_age}
    if stated is not None:
        entry["residence_years_at_claim"] = stated
    return {
        "birth": birth,
        "public_pensions": [entry, *person.pop("others", ())],
        "prior_residence": [{"country": "CA", "years": lived}],
        **person,
    }


def plan(amount: float) -> dict:
    """Accounts with a lifetime pension of ``amount`` a year."""
    return {
        "accounts": [
            {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 100000, "interest_pct": 0},
            {
                "kind": "pension",
                "id": "plan",
                "company": "Example Consulting LLC",
                "vesting_years": 0,
                "benefit_annual": amount,
                "start_age": 55,
            },
        ]
    }


class TestTheShare(unittest.TestCase):
    """What part of the full pension someone gets, from the years they have when they turn 65 (June 2026)."""

    def share(self, years_at_65: float, claim_age: float = 65, birth: int = BORN) -> float:
        of_age = birth + 65 * 12
        return pension_share(
            lambda when: years_at_65 * 12 + when - of_age,
            birth=birth,
            approved=birth + int(claim_age * 12),
            law=PENSIONS,
        )

    def test_whole_years_out_of_forty(self):
        self.assertEqual(self.share(47), 1)
        self.assertEqual(self.share(40), 1)
        self.assertAlmostEqual(self.share(27 + 11 / 12), 27 / 40, places=9)

    def test_deferring(self):
        """0.6% a month: 12 months 1.072, 60 months 1.36, and nothing for a later month."""
        self.assertAlmostEqual(self.share(47, 66), 1.072, places=9)
        self.assertAlmostEqual(self.share(47, 70), 1.36, places=9)
        self.assertAlmostEqual(self.share(47, 71), 1.36, places=9)

    def test_the_greatest_of_the_partial_pensions(self):
        """Ten years at 65 and claiming at 70: 10 / 40 x 1.36 = 0.34, less than the fifteen years then: 0.375. With
        thirty: 30 / 40 x 1.36 = 1.02, more than 35 / 40."""
        self.assertAlmostEqual(self.share(10, 70), 0.375, places=9)
        self.assertAlmostEqual(self.share(30, 70), 1.02, places=9)

    def test_a_full_pension_reached_while_deferring(self):
        """39 years at 65, so 40 at 66: claiming at 70, the full pension deferred for 48 months is 1.288, and the
        partial one for 60 is 39 / 40 x 1.36 = 1.326: the greater."""
        self.assertAlmostEqual(self.share(39, 70), 1.326, places=9)

    def test_deferring_counts_from_july_2013(self):
        """65 in June 2012, claiming in June 2014: July 2013 to June 2014 is 12 months, 1.072."""
        self.assertAlmostEqual(self.share(47, 67, birth=month(1947, 6)), 1.072, places=9)

    def test_who_reaches_ten_years_after_65(self):
        """Eight years at 65: ten at 67, in June 2028, and 10 / 40 of the pension whenever it is claimed before 11."""

        def residence(when):
            return 96 + when - (BORN + 780)

        found = first_qualified(residence, years=10, first=BORN + 780, last=BORN + 900)
        self.assertEqual(found, month(2028, 6))
        self.assertAlmostEqual(pension_share(residence, birth=BORN, approved=found, law=PENSIONS), 0.25, places=9)


class TestTheRecoveryTax(unittest.TestCase):
    def test_the_income_that_gives_it_all_back(self):
        """Canada.ca prints the income from which the whole pension of 2026 is recovered: 155,320 (75 and over: 161,320).
        A year of it is 3 x (742.31 + 743.05 + 751.97 + 762.50) = 8,999.49, and 8,999.49 / 15% + 95,323 = 155,319.60.
        75 and over: 3 x (816.54 + 817.36 + 827.17 + 838.75) = 9,899.46, and 161,319.40."""
        for pension, income in ((8999.49, 155320), (9899.46, 161320)):
            self.assertEqual(recovery_tax(pension, income, PENSIONS), pension)
            self.assertLess(recovery_tax(pension, income - 1, PENSIONS), pension)
        self.assertEqual(recovery_tax(8999.49, 95323, PENSIONS), 0)

    def test_the_return(self):
        """8,999.49 of OAS and a pension of 100,000: income 108,999.49, 13,676.49 over the threshold. 15% is 2,051.47,
        deducted (23500) and payable (42200): net income 106,948.02. The federal tax is on that."""
        facts = T1Facts(age=66, oas_pension=8999.49, pension=100000)
        found = federal_return(facts, SINGLE, CONFIG.tax_years[2026].federal, PENSIONS)
        for line, amount in (
            ("11300", 8999.49),
            ("15000", 108999.49),
            ("23400", 108999.49),
            ("23500", 2051.4735),
            ("23600", 106948.0165),
            ("42200", 2051.4735),
            # 8,193.22 + (106,948.0165 - 58,523) x 20.5%
            ("40400", 18120.348383),
        ):
            with self.subTest(line=line):
                self.assertAlmostEqual(found.lines[f"T1:{line}"], amount, places=5)
        self.assertAlmostEqual(found.recovery_tax, 2051.4735, places=6)

    def test_a_low_income_has_no_repayment_lines(self):
        found = federal_return(T1Facts(age=66, oas_pension=8999.49), SINGLE, CONFIG.tax_years[2026].federal, PENSIONS)
        self.assertEqual({"T1:23400", "T1:23500", "T1:42200"} & set(found.lines), set())
        # OAS is not eligible pension income: no pension income amount.
        self.assertNotIn("T1:31400", found.lines)
        self.assertAlmostEqual(found.lines["T1:30100"], 9208, places=6)

    def test_a_couple(self):
        """OAS counts as the spouse's net income (16,452 - 8,999.49 = 7,452.51 of spouse amount) and cannot be split. Moving
        plan income to the spouse saves the recovery too: from 2 x 8,999.49 and 120,000, half each is 68,999.49."""
        law = CONFIG.tax_years[2026]
        facts = (T1Facts(age=70, oas_pension=8999.49, pension=50000), T1Facts(age=70, oas_pension=8999.49))
        terms = couple_terms(facts, 0, 0.0, law).terms[0]
        found = federal_return(facts[0], terms, law.federal, law.pensions)
        self.assertAlmostEqual(found.lines["T1:30300"], 7452.51, places=6)
        only_oas = (T1Facts(age=70, oas_pension=8999.49, other_income=90000), T1Facts(age=70))
        self.assertEqual(settle_couple(only_oas, ("auto", "auto"), law).terms[0].split_out, 0)
        rich = (T1Facts(age=70, oas_pension=8999.49, pension=120000), T1Facts(age=70, oas_pension=8999.49))
        alone = couple_terms(rich, 0, 0.0, law)
        split = settle_couple(rich, ("auto", "auto"), law)
        self.assertGreater(split.terms[0].split_out, 120000 + 8999.49 - 95323)
        self.assertLess(split.tax, alone.tax - 0.15 * (128999.49 - 95323))

    def test_a_return_with_oas_needs_the_law(self):
        with self.assertRaises(ValueError):
            federal_return(T1Facts(age=66, oas_pension=1), SINGLE, CONFIG.tax_years[2026].federal)


class TestThePension(unittest.TestCase):
    def test_from_the_month_after_65_by_quarter(self):
        """65 in June 2026: 751.97 from July, 762.50 from October, 765.55 from January 2027 (published). Then 2% a year of
        inflation, a quarter at a time: 765.55 x 1.02^(1/4) = 769.35, then 773.17, 777.01, and 780.87 in January 2028.
        Line 11300 of 2026 is 3 x 751.97 + 3 x 762.50 = 4,543.41."""
        model, result, received = paid(household(pensioner()))
        got = received["Pat"]
        self.assertEqual(min(got), (2026, 7))
        for when, amount in (
            ((2026, 7), 751.97),
            ((2026, 10), 762.50),
            ((2027, 1), 765.55),
            ((2027, 4), 769.35),
            ((2027, 7), 773.17),
            ((2027, 12), 777.01),
            ((2028, 1), 780.87),
        ):
            with self.subTest(when=when):
                self.assertAlmostEqual(got[when], amount, places=6)
        self.assertAlmostEqual(returned(result, model, "pat", 2026).detail.lines["T1:11300"], 4543.41, places=6)

    def test_it_never_falls(self):
        got = paid(household(pensioner(), inflation=-3.0))[2]["Pat"]
        self.assertEqual(got[2028, 12], 765.55)

    def test_ten_percent_more_after_75(self):
        """75 in March 2026: 742.31 to March, then 743.05 x 1.1 = 817.355."""
        got = paid(household(pensioner("1951-03", lived=55), end=2026))[2]["Pat"]
        self.assertAlmostEqual(got[2026, 3], 742.31, places=9)
        self.assertAlmostEqual(got[2026, 4], 817.355, places=9)

    def test_deferred_before_the_run(self):
        """Claimed at 68 in December 2023: 36 months, x 1.216: 902.65 in January 2026."""
        got = paid(household(pensioner("1955-12", lived=50, claim_age=68), end=2026))[2]["Pat"]
        self.assertAlmostEqual(got[2026, 1], 742.31 * 1.216, places=9)

    def test_deferred_in_the_run_by_an_event(self):
        """65 in January 2026 and claiming in January 2027: 12 months, 765.55 x 1.072 = 820.67 from February."""
        person = pensioner("1961-01")
        person["public_pensions"] = [{"program": "ca_oas"}]
        event = {
            "action": "claim_public_pension",
            "program": "ca_oas",
            "person": "pat",
            "at": {"year": 2027, "month": 1},
        }
        got = paid(household(person, events=[event], end=2027))[2]["Pat"]
        self.assertEqual(min(got), (2027, 2))
        self.assertAlmostEqual(got[2027, 2], 765.55 * 1.072, places=9)

    def test_partial_pensions(self):
        """20 years before 2026 are 20.5 in June: 20 / 40 of 751.97 = 375.985. The six months more of a stay do not add to it
        later. Claimed at 65 in January 2021 with 25 years by the end of 2025: 300 - 59 months = 241, 20 years then. With 40
        years stated at the claim, the full pension."""
        got = paid(household(pensioner(lived=20)))[2]["Pat"]
        self.assertAlmostEqual(got[2026, 7], 375.985, places=9)
        self.assertAlmostEqual(got[2027, 1], 382.775, places=9)
        for stated, amount in ((None, 371.155), (40, 742.31)):
            got = paid(household(pensioner("1956-01", lived=25, stated=stated), end=2026))[2]["Pat"]
            self.assertAlmostEqual(got[2026, 1], amount, places=9)

    def test_ten_years_reached_after_the_claim(self):
        """8 years before 2026 are ten in December 2027: 10 / 40 of 780.87 from January 2028."""
        got = paid(household(pensioner(lived=8)))[2]["Pat"]
        self.assertEqual(min(got), (2028, 1))
        self.assertAlmostEqual(got[2028, 1], 780.87 / 4, places=9)

    def test_a_death(self):
        """Paid through the month of the death, and nothing passes to the survivor, who keeps their own."""
        spec = household(
            pensioner("1955-05", lived=50),
            pensioner("1957-02", lived=20),
            married=True,
            end=2027,
            events=[{**DIES, "at": {"year": 2026}}],
        )
        received = paid(spec)[2]
        self.assertEqual(max(received["Pat"]), (2026, 5))
        self.assertAlmostEqual(received["Robin"][2026, 12], received["Robin"][2026, 10], places=9)
        self.assertEqual(max(received["Robin"]), (2027, 12))
        before = household(pensioner("1961-06"), end=2026, events=[{**DIES, "at": {"year": 2026}}])
        self.assertEqual(paid(before)[2], {})  # dies in the birth month, before the first payment

    def test_beside_cpp(self):
        cpp = {"program": "ca_cpp", "pension_paid_monthly": 800, "claim_age": 65}
        model, result, received = paid(household(pensioner("1958-06", others=[cpp]), end=2026))
        self.assertAlmostEqual(received["Pat"][2026, 1], 1542.31, places=6)
        lines = returned(result, model, "pat", 2026).detail.lines
        self.assertAlmostEqual(lines["T1:11300"], 8999.49, places=6)
        self.assertAlmostEqual(lines["T1:11400"], 9600, places=6)


class TestWithholding(unittest.TestCase):
    def test_the_recovery_is_withheld_by_an_earlier_return(self):
        """A pension of 120,000 and OAS. 2026: 128,999.49 of income gives back 15% x 33,676.49 = 5,051.47, all paid on the
        return: the one of 2025 is before the run. It is withheld from July 2027 to June 2028, 420.96 a month, and from July
        2028 by the return of 2027: OAS 3 x (765.55 + 769.35 + 773.17 + 777.01) = 9,255.24, 15% x (129,255.24 - 97,801) / 12 =
        393.18."""
        model, result, _ = paid(household(pensioner("1958-06", lived=50, **plan(120000))))
        self.assertAlmostEqual(returned(result, model, "pat", 2026).other_taxes, 5051.4735 + 750, places=4)
        # The plan withholds the same tax each month of a year: what is above it is the recovery's.
        profile = model.household.people["pat"].profile("CA")
        self.assertAlmostEqual(CA_OAS.full_pension(model, 2028, 1), 780.87, places=9)
        lines = {year: profile.returns[year].detail.lines for year in (2026, 2027, 2028)}
        self.assertAlmostEqual(lines[2026]["T1:42200"], 5051.4735, places=6)
        self.assertAlmostEqual(lines[2027]["T1:42200"], 4718.136, places=6)
        recovered = {}
        for flow in model.ledger.entries:
            if "OAS recovery tax" in str(flow):
                recovered[flow.year, flow.month] = flow.amount
        self.assertEqual(min(recovered), (2027, 7))
        self.assertAlmostEqual(recovered[2028, 6], 420.956125, places=6)
        self.assertAlmostEqual(recovered[2028, 7], 393.178, places=6)

    def test_no_more_than_the_payment(self):
        """400,000 of pension: a twelfth of 15% of the excess is more than the payment, so nothing is left of it."""
        model, result, _ = paid(household(pensioner("1958-06", lived=50, **plan(400000)), end=2027))
        lines = returned(result, model, "pat", 2027).detail.lines
        self.assertAlmostEqual(lines["T1:42200"], lines["T1:11300"], places=6)


class TestPaymentAbroad(unittest.TestCase):
    """The rule itself: a household with a Canadian pensioner abroad needs the cross_border feature."""

    def payable(self, years: float, moves_in: int | None) -> list[int]:
        """The months of 2026 the pension is payable in to someone with ``years`` in Canada before the run who leaves in
        the month ``moves_in`` (None: before the run)."""
        model = LifeModel(start_year=2026, end_year=2027)
        where = Jurisdiction("US", "TX") if moves_in is None else Jurisdiction("CA", "ON")
        leaves = [] if moves_in is None else [(f"2026-{moves_in:02d}", Jurisdiction("US", "TX"))]
        person = Person(
            Family(model),
            "Pat",
            age=70,
            retirement_age=65,
            spending=Spending(model, 0),
            residency=[("2026-01", where), *leaves],
        )
        person.prior_residence = {"CA": years}
        PublicPensionClaim(person, "ca_oas", claim_age=65)
        found = []
        for number in range(1, 13):
            model.month = number
            if person.residence_at(2026, number).country == "CA" or CA_OAS.payable_abroad(person, 2026):
                found.append(number)
        return found

    def test_twenty_years_or_six_months(self):
        everything = list(range(1, 13))
        self.assertEqual(self.payable(20, 3), everything)
        self.assertEqual(self.payable(19, 3), list(range(1, 10)))  # leaves in March: paid for April to September
        self.assertEqual(self.payable(20, None), everything)
        self.assertEqual(self.payable(19, None), [])


class TestWhatIsNotPaid(unittest.TestCase):
    def test_the_income_of_the_test(self):
        """12,000 of earnings: 5,000 and half of the other 7,000 are left out; of 20,000: 5,000 and at most 5,000."""
        self.assertAlmostEqual(supplement_income(21000, left_out=9000, earnings=12000, law=PENSIONS), 3500, places=9)
        self.assertAlmostEqual(supplement_income(29000, left_out=9000, earnings=20000, law=PENSIONS), 10000, places=9)

    def missed(self, *people, **options) -> list[str]:
        """The warnings of a run about the income-tested benefits, which its event log repeats."""
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            model, _, _ = paid(household(*people, end=options.pop("end", 2026), **options))
        found = [str(w.message) for w in caught if "Guaranteed Income Supplement" in str(w.message)]
        noted = [e for e in model.event_log.list if "Guaranteed Income Supplement" in str(getattr(e, "message", ""))]
        self.assertEqual(len(noted), len(found))
        return found

    def test_a_single_pensioner(self):
        """22,000 of pension is under the 22,488 of a single person, OAS left out, and 23,000 is not."""
        old = {"birth": "1958-06", "lived": 50}
        self.assertEqual(len(self.missed(pensioner(**old, **plan(22000)), end=2028)), 1)
        self.assertEqual(self.missed(pensioner(**old, **plan(23000))), [])

    def test_couples(self):
        """Both pensioners: 29,712. A spouse of 62 (the Allowance): 41,616. One of 58: 53,904."""
        for birth, claims, limit in (("1958-01", True, 29712), ("1964-01", False, 41616), ("1968-01", False, 53904)):
            spouse = pensioner(birth, lived=50) if claims else {"birth": birth}
            for amount, warned in ((limit - 100, 1), (limit + 100, 0)):
                with self.subTest(spouse=birth, amount=amount):
                    pat = pensioner("1958-06", lived=50, **plan(amount))
                    self.assertEqual(len(self.missed(pat, dict(spouse), married=True)), warned)

    def test_a_survivor_of_62(self):
        """The Allowance for the Survivor, under 30,312: in the year after the death too."""
        spec = {"married": True, "events": [{**DIES, "at": {"year": 2026}}], "end": 2027}
        self.assertEqual(len(self.missed({"birth": "1962-06"}, {"birth": "1964-01", **plan(30000)}, **spec)), 1)
        self.assertEqual(self.missed({"birth": "1962-06"}, {"birth": "1964-01", **plan(40000)}, **spec), [])

    def test_nobody_of_those_ages(self):
        self.assertEqual(self.missed({"birth": "1970-01"}), [])


class TestTheSpec(unittest.TestCase):
    def test_findings(self):
        never = {"birth": "1957-06", "prior_residence": [{"country": "CA", "years": 40}]}
        unknown = pensioner()
        del unknown["prior_residence"]
        for name, person, code in (
            ("early", pensioner(claim_age=64), "claim_age_out_of_range"),
            ("late", pensioner(claim_age=71), "claim_age_out_of_range"),
            ("unknown", unknown, "oas_residence_not_given"),
            ("short", pensioner(lived=3), "oas_residence_too_short"),
            ("never", never, "public_pension_not_claimed"),
        ):
            with self.subTest(name=name):
                self.assertIn(code, codes(household(person)))
        self.assertEqual([c for c in codes(household(pensioner())) if "oas" in c or "pension" in c], [])
        dies = household(dict(never), events=[{**DIES, "at": {"year": 2026}}])
        self.assertNotIn("public_pension_not_claimed", codes(dies))
        newcomer = {"birth": "1957-06", "prior_residence": [{"country": "CA", "years": 3}]}
        self.assertNotIn("public_pension_not_claimed", codes(household(newcomer)))

    def test_a_run_can_be_written_back(self):
        from ..spec import spec_from_model

        model, _, _ = paid(household(pensioner("1956-01", lived=25, stated=22), end=2026))
        person = spec_from_model(model).people[0]
        (written,) = person.public_pensions
        self.assertEqual(
            written.model_dump(exclude_none=True),
            {"program": "ca_oas", "claim_age": 65, "residence_years_at_claim": 22},
        )


if __name__ == "__main__":
    unittest.main()
