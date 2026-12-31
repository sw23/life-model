# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Canadian household saved during a year goes on with the year, its benefits and what its earlier returns leave: the
``year_to_date.canada`` block, the household's ``canada.benefits``, ``paid_at_once`` and ``carryovers``, and the
``accounts[].canada`` blocks (:mod:`life_model.countries.ca.year_so_far`)."""

import copy
import unittest
import warnings
from typing import Any

from ..countries.ca.spousal import unreported
from ..spec import HouseholdSpec, build_model
from ..spec.validate import validate_spec
from .saved_household_helpers import SavedHouseholdCase, bank, event, job, person
from .saved_household_helpers import household as _household


def resident(name: str, birth: str, accounts=(), **fields: Any) -> dict:
    return person(name, birth, accounts, **fields) | {"residency": [{"country": "CA", "province": "ON"}]}


def in_canada(*people: dict, **fields: Any) -> dict:
    spec = _household(*people, **fields)
    spec["meta"] |= {"default_state": None, "default_country": "CA", "reporting_currency": "CAD"}
    return spec


def plan(kind: str, balance: float, **fields: Any) -> dict:
    return {"kind": kind, "country": "CA", "id": kind, "balance": balance, "growth_pct": 5, **fields}


def returned(who: str, year: int, net_income: float) -> dict:
    return {"person": who, "year": year, "net_income": net_income}


KIT = {"id": "kit", "name": "Kit", "birth_year": 2020, "birth_month": 5, "cost_override_annual": 5_000}


class TestTheYearsReturn(SavedHouseholdCase):
    def test_pay_plans_and_a_child(self):
        accounts = [
            bank(20_000),
            plan("rrsp", 40_000, opening_room=20_000),
            plan("tfsa", 10_000, opening_room=20_000),
            plan("fhsa", 8_000, canada={"opened": 2024}),
        ]
        plans = [{"account": kind, "amount_annual": 6_000} for kind in ("rrsp", "tfsa", "fhsa")]
        kit = KIT | {"care_expenses_annual": 6_000}
        pat = resident("Pat", "1988-06", accounts, jobs=[job(70_000)], contribution_plans=plans, children=[kit])
        robin = resident("Robin", "1989-03", jobs=[job(30_000, id="other", company="Bargain Ben")], spend=10_000)
        saved = self.assert_goes_on(in_canada(pat, robin, married=True, end=2029), 1, 6, 11, 18)
        block = saved[6].people[0].year_to_date.canada
        self.assertEqual([slip.employer for slip in block.pay], ["Example Analytics"])
        # The pay by month is the job's, and what each contribution is the rate of follows from it.
        self.assertIsNone(block.pay[0].wages)
        self.assertEqual([block.pay[0].cpp_wages, block.pay[0].ei_wages], [None, None])
        self.assertIsNone(block.fhsa_contributed)  # as the account has it
        rrsp = next(one for one in saved[6].people[0].accounts if one.kind == "rrsp")
        self.assertAlmostEqual(rrsp.year_to_date.contributed, 3_000)
        self.assertIsNone(rrsp.year_to_date.room_contributed)  # the same

    def test_the_plans_of_somebody_who_died_in_the_year(self):
        """What Pat put in an RRSP and an FHSA before the death is deducted on the last return."""
        accounts = [
            bank(40_000),
            plan("rrsp", 40_000, opening_room=9_000),
            plan("fhsa", 8_000, canada={"opened": 2024}),
        ]
        plans = [{"account": kind, "amount_annual": 6_000} for kind in ("rrsp", "fhsa")]
        pat = resident("Pat", "1978-06", accounts, jobs=[job(90_000)], contribution_plans=plans)
        robin = resident("Robin", "1979-03", jobs=[job(30_000, id="other", company="Bargain Ben")], spend=10_000)
        spec = in_canada(pat, robin, married=True, end=2028, events=[event("die", "pat", 2026, 8)])
        self.assert_goes_on(spec, 7, 8, 11)

    def test_the_child_care_of_somebody_who_died_in_the_year(self):
        """The last return, and a couple's, count what the household had paid by the death, and an heir's what it paid since."""
        kit = KIT | {"care_expenses_annual": 9_000}
        pat = resident("Pat", "1988-06", jobs=[job(60_000)], children=[kit])
        robin = resident("Robin", "1989-03", jobs=[job(30_000, id="other", company="Bargain Ben")], spend=10_000)
        for married, dies in ((True, "robin"), (True, "pat"), (False, "pat")):
            spec = in_canada(pat, robin, married=married, end=2028, events=[event("die", dies, 2026, 7)])
            with self.subTest(married=married, dies=dies):
                saved = self.assert_goes_on(spec, 6, 7, 9, 11)
                late = saved[9].relationships.final_returns[0].person.year_to_date.canada
                self.assertEqual(late.child_care_paid, {"Kit": 5_250})  # January to July
                self.assertEqual(late.children_left, None if married else ["Kit"])

    def test_a_wedding_in_the_year(self):
        """A pension is split for the months of the marriage only (Income Tax Act, s. 60.03), and each spouse's own home of
        the years before the wedding keeps its exemption."""
        fund = [bank(50_000), plan("rrif", 400_000)]
        cabin = {
            "kind": "home",
            "id": "cabin",
            "purchase_price": 200_000,
            "purchase_year": 2010,
            "current_value": 500_000,
        }
        house = {
            "kind": "home",
            "id": "house",
            "purchase_price": 300_000,
            "purchase_year": 2010,
            "current_value": 700_000,
        }
        pat = resident("Pat", "1955-06", fund, housing=[cabin | {"expenses": {}, "joint": False}])
        robin = resident("Robin", "1956-03", spend=20_000, housing=[house | {"expenses": {}, "joint": False}])
        wedding = event("marry", "pat", 2026, 8, spouse="robin")
        sales = [event("sell_home", "pat", 2028, 5, home="cabin"), event("sell_home", "robin", 2029, 5, home="house")]
        saved = self.assert_goes_on(in_canada(pat, robin, end=2030, events=[wedding, *sales]), 7, 8, 11, 12, 24, 30)
        (couple,) = saved[24].relationships.marriages
        self.assertEqual((couple.year, couple.month, couple.canada.apart_before), (2026, 8, True))

    def test_a_job_that_ended_earlier_in_the_year(self):
        """Its CPP contributions are still on the year's return, with those of the next one."""
        pat = resident("Pat", "1980-06", jobs=[job(80_000)])
        change = event("change_job", "pat", 2026, 5, new_job={"company": "Bargain Ben", "salary_annual": 70_000})
        saved = self.assert_goes_on(in_canada(pat, events=[change], end=2028), 5, 8, 11)
        slips = saved[8].people[0].year_to_date.canada.pay
        self.assertEqual({slip.employer for slip in slips}, {"Example Analytics", "Bargain Ben"})

    def test_gains_and_a_superficial_loss(self):
        fund = {
            "kind": "brokerage",
            "id": "fund",
            "company": "Example Brokerage",
            "lots": [{"value": 400_000, "cost_basis": 500_000, "acquired_year": 2010}],
            "growth_pct": 0,
            "dividend_yield_pct": 3,
        }
        pat = resident("Pat", "1960-06", [bank(20_000), fund], spend=60_000)
        saved = self.assert_goes_on(in_canada(pat, end=2029), 5, 7, 11, 12, 13)
        self.assertGreater(len(saved[7].people[0].year_to_date.canada.capital_gains), 1)
        held = next(one for one in saved[7].people[0].accounts if one.kind == "brokerage")
        self.assertEqual([loss.month for loss in held.canada.recent_losses], ["2026-07"])

    def test_instalments_and_rent(self):
        """Instalments go by last year's return, and the Trillium Benefit by the year's whole rent."""
        flat = {"kind": "rental", "id": "flat", "rent_monthly": 1_500, "rent_growth_pct": 2}
        business = {"kind": "self_employed", "id": "job", "business": "Example Analytics", "net_profit_annual": 60_000}
        pat = resident("Pat", "1970-06", [bank(80_000)], jobs=[business], housing=[flat])
        saved = self.assert_goes_on(in_canada(pat, end=2029), 6, 12, 18, 24)
        self.assertIsNone(saved[6].people[0].year_to_date.canada)  # the rental tells what was paid
        (filed,) = (one for one in saved[12].canada.earlier_returns if one.year == 2026)
        self.assertGreater(filed.net_tax_owing, 5_000)
        self.assertGreater(filed.cpp_payable, 3_000)
        self.assertGreater(saved[18].people[0].year_to_date.canada.instalments, 0)

    def test_a_first_home(self):
        """The Home Buyers' Plan keeps the contributions of the 89 days before the withdrawal from being deducted, and the
        home buyers' amount is claimed for the year of the purchase."""
        accounts = [bank(200_000), plan("rrsp", 58_000, opening_room=30_000)]
        pat = resident("Pat", "1990-06", accounts, jobs=[job(90_000)])
        pat["contribution_plans"] = [{"account": "rrsp", "amount_annual": 12_000}]
        home = {"kind": "home", "id": "home", "purchase_price": 400_000, "expenses": {"property_tax_pct": 1}}
        home["mortgage"] = {"original_amount": 300_000, "rate_pct": 4, "term_years": 25}
        events = [
            event("hbp_withdrawal", "pat", 2026, 5, account="rrsp", amount=60_000, home="home"),
            event("buy_home", "pat", 2026, 6, home=home),
        ]
        saved = self.assert_goes_on(in_canada(pat, events=events, end=2028), 4, 5, 6, 9, 12)
        rrsp = next(one for one in saved[4].people[0].accounts if one.kind == "rrsp")
        self.assertEqual(sorted(rrsp.canada.recent_contributions), ["2026-03", "2026-04", "2026-05"])
        self.assertGreater(saved[5].people[0].year_to_date.canada.hbp_not_deductible, 0)

    def test_a_retirement_funds_minimum_and_the_oas_recovery(self):
        accounts = [bank(80_000), plan("rrif", 1_800_000)]
        pensions = [
            {"program": "ca_oas", "claim_age": 65},
            {"program": "ca_cpp", "pension_paid_monthly": 1_000, "claim_age": 65},
        ]
        pat = resident(
            "Pat",
            "1950-06",
            accounts,
            spend=60_000,
            public_pensions=pensions,
            prior_residence=[{"country": "CA", "years": 50}],
        )
        saved = self.assert_goes_on(in_canada(pat, end=2029), 6, 11, 12, 18, 30)
        (filed,) = (one for one in saved[12].canada.earlier_returns if one.year == 2026)
        self.assertGreater(filed.net_income_before_repayment, filed.net_income)


class TestWhatEarlierReturnsLeave(SavedHouseholdCase):
    def test_losses_and_gifts(self):
        fund = {
            "kind": "brokerage",
            "id": "fund",
            "company": "Example Brokerage",
            "lots": [{"value": 200_000, "cost_basis": 260_000, "acquired_year": 2010}],
            "growth_pct": 9,
        }
        gift = {"kind": "donation", "charity": "Community Food Bank", "amount_annual": 60_000, "end_year": 2026}
        pat = resident("Pat", "1960-06", [bank(60_000), fund], spend=30_000, giving=[gift])
        saved = self.assert_goes_on(in_canada(pat, end=2031), 12, 18, 36)
        (left,) = saved[12].canada.carryovers
        self.assertGreater(left.capital_losses, 0)

    def test_a_spouses_contributions_to_a_plan(self):
        """What is left of two years' contributions after a withdrawal took the oldest first."""
        self.assertEqual(
            unreported({2024: 5_000, 2025: 5_000, 2026: 2_000}, {2025: 7_000}, 2026),
            {2024: 0, 2025: 3_000, 2026: 2_000},
        )
        pat = resident(
            "Pat", "1960-06", [bank(200_000), plan("rrsp", 40_000, opening_room=60_000)], jobs=[job(120_000)]
        )
        theirs = plan("spousal_rrsp", 60_000, canada={"spouse_contributions": {2025: 9_000}})
        robin = resident("Robin", "1962-03", [bank(1_000), theirs], spend=20_000)
        spec = in_canada(pat, robin, married=True, end=2027)
        model = build_model(HouseholdSpec.model_validate(spec))
        (account,) = (one for one in model.household.items.values() if getattr(one, "contributions_by", None))
        self.assertEqual(account.contributions_by, {model.household.people["pat"]: {2025: 9_000}})


class TestTheBenefits(SavedHouseholdCase):
    def family(self, *events: dict, **fields: Any) -> dict:
        pat = resident("Pat", "1988-06", [bank(200_000)], children=[KIT], spend=20_000)
        robin = resident("Robin", "1989-03", [bank(20_000)], spend=10_000)
        before = [returned(who, year, 20_000) for who in ("pat", "robin") for year in (2024, 2025)]
        return (
            in_canada(pat, robin, married=True, end=2029, events=list(events), canada={"earlier_returns": before})
            | fields
        )

    def test_a_family_saved_during_the_benefit_year(self):
        """The next benefit year goes by the whole year's return, not only by the months after the save."""
        saved = self.assert_goes_on(self.family(), 3, 6, 9, 12, 18)
        listed = {(one.person, one.benefit) for one in saved[9].canada.benefits}
        self.assertIn(("pat", "ccb"), listed)
        self.assertNotIn("earlier_returns_not_given", {one.code for one in validate_spec(saved[9])})

    def test_a_small_benefit_paid_at_once_before_a_death(self):
        """What the payment of July had for the months after the death comes off the survivor's new credit."""
        pat = resident("Pat", "1988-06", [bank(200_000)], spend=20_000)
        robin = resident("Robin", "1989-03", [bank(20_000)], spend=10_000)
        before = [returned("pat", year, 0) for year in (2024, 2025)]
        before += [returned("robin", 2024, 57_000), returned("robin", 2025, 62_000)]
        spec = in_canada(pat, robin, married=True, end=2028, canada={"earlier_returns": before})
        spec["events"] = [event("die", "robin", 2026, 9)]
        _, saved = self.saves(spec, 7, 9)
        self.assertTrue(saved[7].canada.paid_at_once)
        for month in (7, 9):
            with self.subTest(saved_after=month):
                run, loaded = (build_model(one) for one in (HouseholdSpec.model_validate(spec), saved[month]))
                run.run()
                loaded.run()
                self.assertEqual(
                    self.credits(loaded), {when: v for when, v in self.credits(run).items() if when > month}
                )

    def test_the_rent_of_a_couple_after_a_death(self):
        """The rent of the year before was the couple's, so the survivor's Ontario Trillium Benefit still goes by it, whichever
        of the two dies."""
        for who in ("pat", "robin"):
            pat = resident("Pat", "1960-06", [bank(200_000)], spend=20_000)
            pat["housing"] = [{"kind": "rental", "id": "flat", "rent_monthly": 1_800, "rent_growth_pct": 2}]
            robin = resident("Robin", "1961-03", [bank(20_000)], spend=10_000)
            before = [returned(one, year, 12_000) for one in ("pat", "robin") for year in (2024, 2025)]
            dies = event("die", who, 2027, 2)
            spec = in_canada(pat, robin, married=True, end=2029, events=[dies], canada={"earlier_returns": before})
            with self.subTest(dies=who):
                saved = self.assert_goes_on(spec, 11, 12, 13, 14, 15)
                self.assertEqual(
                    [one.housing_with for one in saved[12].canada.earlier_returns if one.year == 2026], [None, "pat"]
                )

    def test_a_couples_rent_is_with_a_return_there_is(self):
        pat, robin = resident("Pat", "1960-06"), resident("Robin", "1961-03")
        rent = returned("pat", 2025, 12_000) | {"rent_annual": 9_000}
        for named, refused in (("pat", False), ("robin", True)):
            before = [rent, returned("robin", 2025, 12_000) | {"housing_with": named}]
            spec = in_canada(pat, robin, married=True, canada={"earlier_returns": before})
            paths = {one.path for one in validate_spec(HouseholdSpec.model_validate(spec)) if one.level == "error"}
            with self.subTest(named=named):
                self.assertEqual("canada.earlier_returns[1].housing_with" in paths, refused)

    @staticmethod
    def credits(model: Any) -> dict[int, float]:
        """The benefits paid from the start of 2026 to June 2027, by month counted from there."""
        found: dict[int, float] = {}
        for entry in model.ledger.entries:
            when = (entry.year - 2026) * 12 + entry.month
            if str(entry.kind) == "benefit" and when <= 18:
                found[when] = round(found.get(when, 0.0) + entry.amount, 2)
        return found


class TestThePensions(SavedHouseholdCase):
    def test_work_while_the_pension_is_paid(self):
        """The whole year's earnings give the post-retirement benefit of the next January (Canada Pension Plan s. 59.1), of an
        employee's pay and of a business's profit."""
        business = {"kind": "self_employed", "id": "shop", "business": "Bargain Ben", "net_profit_annual": 50_000}
        for work in (job(60_000), business):
            for entry in ({"statement_at_65_monthly": 900}, {"pension_paid_monthly": 700}):
                pat = resident("Pat", "1962-06", jobs=[work], retire=68)
                pat["public_pensions"] = [{"program": "ca_cpp", "claim_age": 60, **entry}]
                with self.subTest(work=work.get("kind"), entry=list(entry)):
                    self.assert_goes_on(in_canada(pat, end=2029), 1, 6, 11, 18)

    def test_the_years_lived_in_canada_count_once(self):
        """Old Age Security of somebody who has lived in Canada for 20.2 years by January 2026 is 20 fortieths when they
        claim in September, also when the household is saved in between: whole years only (Old Age Security Act s. 3(3))."""
        pat = resident("Pat", "1961-09", prior_residence=[{"country": "CA", "years": 20.2}])
        pat["public_pensions"] = [{"program": "ca_oas", "claim_age": 65}]
        saved = self.assert_goes_on(in_canada(pat, end=2028), 5, 7, 18)
        ((lived,), (later,)) = saved[5].people[0].prior_residence, saved[18].people[0].prior_residence
        self.assertAlmostEqual(lived.years, 20.2 + 5 / 12)
        self.assertAlmostEqual(later.years, 20.2 + 18 / 12)
        self.assert_goes_on(saved[5].model_dump(mode="json", by_alias=True, exclude_none=True), 1, 6)

    def test_instalments_end_with_a_death(self):
        """Payments due on or after the date of the death do not have to be made (CRA, Payment due dates)."""
        filed = [returned("pat", 2025, 80_000) | {"net_tax_owing": 12_000}, returned("robin", 2025, 20_000)]
        pat = resident("Pat", "1960-06", [bank(200_000)])
        robin = resident("Robin", "1962-03")
        events = [event("die", "pat", 2026, 8)]
        spec = in_canada(pat, robin, married=True, end=2028, events=events, canada={"earlier_returns": filed})
        self.assert_goes_on(spec, 8, 10)
        model, _ = self.saves(spec)
        paid = {e.month: e.amount for e in model.ledger.entries if e.year == 2026 and "instalment" in str(e.cause)}
        self.assertEqual(paid, {3: 3_000, 6: 3_000})


class TestAHouseholdDescribedInJuly(unittest.TestCase):
    def test_a_pay_stub_and_what_went_into_the_plans(self):
        """Pat's T4 slip so far and the statements of an RRSP and an FHSA give the whole year's return."""
        accounts = [
            bank(40_000, interest_pct=0),
            plan("rrsp", 40_000, opening_room=20_000),
            plan("fhsa", 8_000, canada={"opened": 2024}),
        ]
        plans = [{"account": kind, "amount_annual": 6_000} for kind in ("rrsp", "fhsa")]
        pat = resident("Pat", "1988-06", accounts, jobs=[job(72_000)], contribution_plans=plans)
        january = in_canada(pat, end=2027)
        july = copy.deepcopy(january)
        july["meta"]["start"] = "2026-07"
        (person_,) = july["people"]
        person_["age"] = 38
        for account in person_["accounts"][1:]:
            account["balance"] += 3_000
            account["year_to_date"] = {"contributed": 3_000}
        person_["jobs"][0]["year_to_date"] = {"gross_pay": 36_000}
        # 5.95% of 36,000 less half of 3,500; 1.63% of 36,000 (the rates of 2026, canada.ca).
        slip = {"employer": "Example Analytics", "cpp": 2_037.88, "ei": 586.80}
        person_["year_to_date"] = {"canada": {"income_tax_withheld": 4_000, "pay": [slip]}}
        lines = []
        for spec in (january, july):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                result = build_model(HouseholdSpec.model_validate(spec)).run()
            ((key,),) = [[key for key in result.tax_returns.system_keys() if key[1] == 2026]]
            detail = result.tax_returns.result(key).detail.federal.detail
            lines.append({line: detail.lines[line] for line in ("T1:10100", "T1:20800", "T1:20805", "T1:26000")})
        self.assertEqual([lines[0]["T1:20800"], lines[0]["T1:20805"]], [6_000, 6_000])
        for line, amount in lines[0].items():
            self.assertAlmostEqual(lines[1][line], amount, places=0, msg=line)

    def test_the_pay_of_a_job_that_has_ended_is_given(self):
        """Nothing else says what an employer paid that the person does not work for any more."""
        slip = {"employer": "Bargain Ben", "cpp": 1_000}
        pat = resident("Pat", "1988-06", year_to_date={"canada": {"pay": [slip]}})
        spec = in_canada(pat, end=2027)
        spec["meta"]["start"] = "2026-07"
        spec["people"][0]["age"] = 38
        for wages, expected in ((None, ["pay_without_wages"]), ({1: 20_000}, [])):
            slip["wages"] = wages
            found = validate_spec(HouseholdSpec.model_validate(spec))
            self.assertEqual([f.code for f in found if f.level == "error"], expected)

    def test_a_return_for_instalments_alone_is_allowed(self):
        filed = returned("pat", 2025, 80_000) | {"net_tax_owing": 12_000}
        spec = in_canada(resident("Pat", "1970-06", [bank(80_000)]), end=2027, canada={"earlier_returns": [filed]})
        model = build_model(HouseholdSpec.model_validate(spec))
        model.run()
        paid = [e for e in model.ledger.entries if e.year == 2026 and "instalment" in str(e.cause)]
        self.assertAlmostEqual(sum(entry.amount for entry in paid), 12_000)


if __name__ == "__main__":
    unittest.main()
