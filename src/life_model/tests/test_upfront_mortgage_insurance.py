# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The deduction for mortgage insurance paid at once when a loan is made, from 2026.

IRC §163(h)(4)(F) and Treas. Reg. §1.163-11: the FHA's premium and private insurance are deducted "ratably over the shorter
of the stated term of the mortgage or a period of 84 months, beginning with the month in which the insurance was obtained",
"whether ... paid in cash or ... financed", and what is left when the loan is repaid is not deducted. The fees of the VA
and the USDA are deducted in the year they are paid. IRS Pub. 936 (2021) has the worked example: $9,240 paid in May is
$110 a month, $880 in that year and $1,320 in the next.

The phase-out by income is that of the monthly premiums (§163(h)(3)(E)(ii))."""

import unittest

from ..countries.us.profile import us_profile
from ..countries.us.property import US_PROPERTY_RULES
from ..countries.us.tax.payments import EstimatedPayments, payments_of
from ..housing.home import Home, HomeExpenses, HomePurchase, Mortgage
from ..spec import SpecValidationError, build_household, spec_from_model, validate_spec
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit
from .spec_helpers import fixture_config, spec_of
from .stub_countries.zy import register_zy
from .test_home_interest_and_insurance import _Homes
from .test_home_purchase_price import LOAN, _household


class _Insured(_Homes):
    def buy(self, owner, rate_pct, *, month=5, loan=400_000, **terms):
        """Buy a home in ``month`` with a loan of ``loan`` and a fee of ``rate_pct`` of it, which the loan pays too."""
        fee = loan * rate_pct / 100

        def bought():
            expenses = HomeExpenses(self.model, property_tax_annual=0, property_tax_growth_pct=0)
            mortgage = Mortgage(original_amount=loan + fee, **{"term_years": 30, "rate_pct": 6, "pmi": False, **terms})
            purchase = HomePurchase(down_payment=100_000, closing_cost_pct=0)
            self.house = Home(
                owner,
                "New",
                loan + 100_000,
                value_growth_pct=0,
                mortgage=mortgage,
                expenses=expenses,
                purchase=purchase,
            )

        self.at(month, bought)

    def by_year(self, *years) -> list[float]:
        self.file()
        found = {
            r.year: r.itemized_components.get("mortgage_insurance", 0.0)
            for r in self.returns
            if "Kim" in r.member_names
        }
        return [round(found[year], 2) for year in years]


class TestAFeeTheLoanPays(_Insured):
    def test_the_fhas_premium_by_month(self):
        # 1.75% of 400,000 is 7,000, 83.33 a month: May to December, five whole years and the last sixteen months.
        self.buy(self.people(years=9), 1.75)
        found = self.by_year(*range(2026, 2035))
        self.assertEqual(found[:7], [666.67, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000])
        self.assertEqual(found[7:], [333.33, 0])
        self.assertAlmostEqual(sum(found), 7_000, places=1)

    def test_the_vas_and_the_usdas_when_paid(self):
        for rate, fee in ((2.15, 8_600), (3.3, 13_200), (1.5, 6_000), (1.25, 5_000), (1.0, 4_000)):
            for month in (5, 12):
                with self.subTest(rate=rate, month=month):
                    self.buy(self.people(years=2), rate, month=month)
                    self.assertEqual(self.by_year(2026, 2027), [fee, 0])

    def test_another_charge_of_the_lender_is_not_insurance(self):
        self.buy(self.people(years=2), 0.5)
        self.assertEqual(self.by_year(2026, 2027), [0, 0])

    def test_a_short_loan(self):
        # Five years: 7,000 over 60 months.
        self.buy(self.people(), 1.75, term_years=5)
        self.assertEqual(self.by_year(2026), [round(7_000 / 60 * 8, 2)])

    def test_the_phase_out(self):
        # An income of 103,500: 40% less.
        self.buy(self.people(income=103_500), 2.15)
        self.assertEqual(self.by_year(2026), [5_160])

    def test_a_charge_of_the_lender_at_a_programs_rate(self):
        # 1% is the USDA's rate and also an ordinary origination charge, which is not insurance (§163(h)(4)(E)).
        for rate in (1.0, 1.5, 1.75):
            with self.subTest(rate=rate):
                self.buy(self.people(years=2), rate, upfront_insurance=0)
                self.assertEqual(self.by_year(2026, 2027), [0, 0])


class TestWhatIsLeft(_Insured):
    def test_a_sale(self):
        self.buy(self.people(years=2), 1.75, month=2)
        self.at(9, lambda: self.house.sell())
        # February to August: the loan was owed at the start of September's month no more.
        self.assertEqual(self.by_year(2026, 2027), [round(7_000 / 84 * 7, 2), 0])

    def test_a_refinance(self):
        self.buy(self.people(years=2), 1.75, month=2)
        self.at(9, lambda: self.house.mortgage.refinance(5, term_years=30))
        self.assertEqual(self.by_year(2026, 2027), [round(7_000 / 84 * 7, 2), 0])

    def test_a_refinance_of_a_loan_from_before_the_run(self):
        # January to August of the old loan's 84 months, also when the new loan is for five years.
        kim = self.people(years=2)
        house = self.home(kim, 300_000, origination="2024-10", pmi=False, upfront_insurance=8_400)
        self.at(9, lambda: house.mortgage.refinance(5, term_years=5))
        self.assertEqual(self.by_year(2026, 2027), [800, 0])

    def test_a_refinance_with_a_premium_of_its_own(self):
        # 100 a month for the old loan to August; from September 50 a month for the new one, or its fee at once.
        for kind, expected in ((None, [800 + 200, 600]), ("guarantee_fee", [800 + 4_200, 0])):
            with self.subTest(kind=kind):
                kim = self.people(years=2)
                house = self.home(kim, 300_000, origination="2024-10", pmi=False, upfront_insurance=8_400)
                terms = {"costs": 4_200, "upfront_insurance": 4_200, "upfront_insurance_kind": kind}
                self.at(9, lambda house=house, terms=terms: house.mortgage.refinance(5, term_years=30, **terms))
                self.assertEqual(self.by_year(2026, 2027), expected)

    def test_an_heir_did_not_pay_it(self):
        kim, _ = self.people(names=("Kim", "Lee"), years=2, married=False)
        self.buy(kim, 1.75, month=2)
        self.at(9, kim.die)
        filed = self.file()
        self.assertAlmostEqual(filed["Kim"].itemized_components["mortgage_insurance"], 7_000 / 84 * 7, places=2)
        lees = [r.itemized_components.get("mortgage_insurance", 0) for r in self.returns if r.member_names == ("Lee",)]
        self.assertEqual(lees, [0, 0])

    def test_a_surviving_spouse_goes_on(self):
        kim, _ = self.people(names=("Kim", "Lee"), years=2, income=40_000)
        self.buy(kim, 1.75, month=2)
        self.at(9, kim.die)
        self.file()
        found = {r.year: r.itemized_components["mortgage_insurance"] for r in self.returns}
        self.assertAlmostEqual(found[2026], 7_000 / 84 * 11, places=2)
        self.assertAlmostEqual(found[2027], 1_000, places=2)


class TestAStatedPremium(_Insured):
    """``upfront_insurance`` on a mortgage: the premium of a loan made before the run, or paid in cash."""

    def test_the_example_of_the_publication(self):
        # Pub. 936 (2021): a loan of 15 years in May, with $9,240 paid at the closing.
        self.buy(self.people(years=2), 0, term_years=15, upfront_insurance=9_240)
        self.assertEqual(self.by_year(2026, 2027), [880, 1_320])

    def test_a_loan_from_before_the_run(self):
        # From October 2022 to September 2029; 2026 is the first year with the deduction.
        kim = self.people(years=5)
        self.home(kim, 300_000, origination="2022-10", pmi=False, upfront_insurance=8_400)
        self.assertEqual(self.by_year(2026, 2027, 2028, 2029, 2030), [1_200, 1_200, 1_200, 900, 0])

    def test_a_fee_of_the_va_in_its_year(self):
        # 2.15% of 500,000 is 10,750, all in the year it is paid (§163(h)(4)(F)), in cash as when it is lent.
        self.buy(
            self.people(years=2), 0, loan=500_000, upfront_insurance=10_750, upfront_insurance_kind="guarantee_fee"
        )
        self.assertEqual(self.by_year(2026, 2027), [10_750, 0])

    def test_a_fee_of_the_va_from_before_the_run(self):
        kim = self.people()
        fee = {"upfront_insurance": 10_750, "upfront_insurance_kind": "guarantee_fee"}
        self.home(kim, 500_000, origination="2025-10", pmi=False, **fee)
        self.assertEqual(self.by_year(2026), [0])

    def test_none_before_2026(self):
        kim = self.people(year=2025, years=2)
        self.home(kim, 300_000, origination="2022-10", pmi=False, upfront_insurance=8_400)
        self.assertEqual(self.by_year(2025, 2026), [0, 1_200])

    def test_beside_the_monthly_premiums(self):
        kim = self.people()
        self.insured(kim, origination="2024-12", upfront_insurance=8_400)
        self.assertEqual(self.part("mortgage_insurance"), {"Kim": 200 * 12 + 1_200})


class TestAYearThatIsNotOver(_Insured):
    """The estimated tax goes by a projected year (§6654(d)): the months to come count, a fee deducted at once does not
    come again."""

    def _installments(self, start_month=1):
        kim = self.people(income=0, month=start_month)
        salary = Salary(self.model, base_annual=80_000, raise_pct=0)
        Job(kim, company="Studio", role="Owner", salary=salary, pay=BusinessProfit())
        us_profile(kim).estimated_payments = EstimatedPayments(policy="current_year")
        return kim

    def test_a_projection_has_the_premium_of_the_whole_year(self):
        for name, terms in (("before the run", {"upfront_insurance": 8_400}), ("monthly", {"pmi_monthly": 100})):
            with self.subTest(name):
                kim = self._installments()
                insured = "pmi_monthly" in terms
                self.home(kim, 600_000, price=660_000, origination="2025-12", pmi=insured, **terms)
                filed = self.file()["Kim"]
                self.assertAlmostEqual(filed.itemized_components["mortgage_insurance"], 1_200, places=2)
                for _, paid in payments_of(kim, 2026).estimated:
                    self.assertAlmostEqual(paid, 0.9 * filed.tax_for_estimates / 4, delta=5)

    def test_a_fee_paid_once_counts_once(self):
        kim = self._installments()
        self.buy(kim, 2.15, month=1, loan=600_000)
        filed = self.file()["Kim"]
        self.assertAlmostEqual(filed.itemized_components["mortgage_insurance"], 12_900, places=2)
        first = payments_of(kim, 2026).estimated[0][1]
        self.assertAlmostEqual(first, 0.9 * filed.tax_for_estimates / 4, delta=15)

    def test_the_full_year_of_a_run_that_begins_in_july(self):
        tax = {}
        for start_month in (1, 7):
            kim = self._installments(start_month)
            self.home(kim, 600_000, price=660_000, origination="2025-12", pmi=False, upfront_insurance=42_000)
            self.file()
            record = us_profile(kim)
            tax[start_month] = record.full_year_tax.get(2026, record.tax_returns[2026].tax_for_estimates)
        self.assertAlmostEqual(tax[7], tax[1], delta=25)  # (the interest falls a little over the year)


class TestTheRules(unittest.TestCase):
    def test_the_rates(self):
        months = {1.75: 84, 1.0: 1, 1.25: 1, 1.5: 1, 2.15: 1, 3.3: 1, 0.3: None, 2.6: None}
        for rate, expected in months.items():
            with self.subTest(rate=rate):
                # A lender rounds the fee to the dollar.
                fee = round(289_500 * rate / 100)
                self.assertEqual(US_PROPERTY_RULES.upfront_insurance_months(fee, 289_500, (2026, 5)), expected)

    def test_the_vas_rates_from_june_9_2034(self):
        """38 U.S.C. 3729(b)(2), rows (A) to (D): 1.40, 1.25, 0.75 and 0.50% for loans closed on or after June 9, 2034, in
        place of 2.15, 3.30, 1.50 and 1.25%. An event is on the first of its month."""
        for made, rates in (((2034, 6), (2.15, 3.3, 1.5, 1.25)), ((2034, 7), (1.4, 1.25, 0.75, 0.5))):
            found = [r for r in (0.5, 0.75, 1.25, 1.4, 1.5, 2.15, 3.3) if self._months(r, made) == 1]
            with self.subTest(made=made):
                self.assertEqual(found, sorted(rates))
                self.assertEqual((self._months(1.0, made), self._months(1.75, made)), (1, 84))

    def _months(self, rate, made):
        return US_PROPERTY_RULES.upfront_insurance_months(round(289_500 * rate / 100), 289_500, made)

    def test_each_country_says_what_its_fees_are(self):
        register_zy(self, fragment=True)
        for amount, months in ((203_900, 24), (201_000, None)):
            data = _household({**LOAN, "original_amount": amount}, down_payment=100_000)
            data["meta"]["default_country"] = "ZY"
            data["people"][0]["residency"] = [{"country": "ZY", "province": "N"}]
            with self.subTest(amount=amount):
                built = build_household(spec_of(data))
                built.model.step()
                premium = built.items["house"].mortgage.upfront_insurance
                self.assertEqual(None if premium is None else (premium.amount, premium.months), months and (3_900, 24))


class TestASavedHousehold(unittest.TestCase):
    def _saved(self, amount: float, months: int):
        """The mortgage of a household that borrowed ``amount`` for a home of 300,000 with 50,000 down, saved after
        ``months``."""
        data = _household({**LOAN, "original_amount": amount, "pmi": False}, down_payment=50_000)
        built = build_household(spec_of(data))
        for _ in range(months):
            built.model.step()
        saved = spec_from_model(built.model)
        (home,) = saved.people[0].housing
        return built, saved, home.mortgage

    def test_the_fhas_premium_goes_on(self):
        built, saved, mortgage = self._saved(254_375, 24)
        self.assertEqual(mortgage.upfront_insurance, 4_375)
        loaded = build_household(saved)
        found = []
        for household in (built, loaded):
            household.model.step_year()
            (filed,) = [r for r in household.model.tax_returns.values() if r.year == household.model.year - 1]
            found.append(filed.itemized_components["mortgage_insurance"])
        self.assertAlmostEqual(found[0], found[1], places=2)

    def test_a_fee_deducted_when_paid_is_over(self):
        *_, mortgage = self._saved(255_375, 24)
        self.assertIsNone(mortgage.upfront_insurance)

    def test_a_mortgage_without_it_does_not_name_it(self):
        """The output-shape rule: a household that does not use the fields has neither in its saved spec."""
        for months in (0, 12):
            built = build_household(spec_of(_with_home(origination="2025-06")))
            for _ in range(months):
                built.model.step()
            text = spec_from_model(built.model).model_dump_json()
            self.assertIn('"mortgage"', text)
            self.assertNotIn("upfront_insurance", text)

    def test_what_a_loan_from_before_the_run_states_is_kept(self):
        for fields in (
            {"upfront_insurance": 0.0},
            {"upfront_insurance": 4_375.0},
            {"upfront_insurance": 5_375.0, "upfront_insurance_kind": "guarantee_fee"},
        ):
            data = _with_home(origination="2026-01", **fields)
            with self.subTest(fields=fields):
                (home,) = spec_from_model(build_household(spec_of(data)).model).people[0].housing
                stated = home.mortgage.model_dump()
                self.assertEqual({name: stated[name] for name in stated if name.startswith("upfront")}, fields)


def _with_home(start="2026-03", **mortgage) -> dict:
    """A household that has a home of 300,000 when the run starts."""
    data = _household({**LOAN, "original_amount": 250_000, "pmi": False, **mortgage}, down_payment=50_000)
    data["people"][0]["housing"] = [data["events"].pop()["home"]]
    data["meta"]["start"] = start
    return data


class TestTheSpec(unittest.TestCase):
    def _codes(self, data: dict) -> list:
        return [f.path for f in validate_spec(data, config=fixture_config()) if f.level == "error"]

    def _refinance(self, **fields) -> dict:
        data = _with_home(origination="2025-06")
        event = {
            "action": "refinance",
            "person": "alex",
            "debt": "house",
            "at": "2026-09",
            "rate_pct": 5,
            "term_years": 30,
        }
        data["events"].append({**event, **fields})
        return data

    def test_the_warning_says_how_to_state_a_lenders_charge(self):
        def fix(amount: float, **mortgage) -> str:
            data = _household({**LOAN, "original_amount": amount, "pmi": False, **mortgage}, down_payment=50_000)
            (found,) = [f for f in validate_spec(data, config=fixture_config()) if f.code == "financed_fee"]
            return found.fix

        self.assertIn("upfront_insurance: 0", fix(252_500))  # 1%, the USDA's rate
        self.assertNotIn("upfront_insurance: 0", fix(252_000))  # no program's rate: not deducted
        self.assertNotIn("upfront_insurance: 0", fix(252_500, upfront_insurance=0))

    def test_a_refinance_event_can_state_it(self):
        data = self._refinance(costs=1_250, upfront_insurance=1_250, upfront_insurance_kind="guarantee_fee")
        self.assertEqual(self._codes(data), [])
        built = build_household(spec_of(data))
        for _ in range(8):
            built.model.step()
        premium = built.items["house"].mortgage.upfront_insurance
        self.assertEqual((premium.amount, premium.paid, premium.months), (1_250, (2026, 9), 1))

    def test_a_kind_needs_an_amount(self):
        for data in (
            self._refinance(upfront_insurance_kind="premium"),
            _with_home(origination="2025-06", upfront_insurance_kind="premium"),
        ):
            with self.assertRaisesRegex((ValueError, SpecValidationError), "upfront_insurance_kind needs"):
                spec_of(data)

    def test_only_a_mortgage_has_it(self):
        data = self._refinance(costs=1_000, upfront_insurance=1_000)
        car = {"kind": "car", "id": "car", "original_amount": 20_000, "rate_pct": 6, "term_years": 5}
        data["people"][0]["debts"] = [{**car, "origination": "2025-06"}]
        data["events"][-1]["debt"] = "car"
        self.assertEqual(self._codes(data), [f"events[{len(data['events']) - 1}].upfront_insurance"])


if __name__ == "__main__":
    unittest.main()
