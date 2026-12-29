# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How the shipped state packs treat retirement income: pensions, early distributions and seniors' deductions.

Each expected figure is worked by hand from the state's own form or statute, beside it. The packs are read for a past
year (2025 and 2026), whose amounts an annual refresh does not change.
"""

import unittest
import warnings

import life_model

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.income_rules import early_distributions
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.state import StateHousehold, StateMember, part_year_state_tax_detail, state_income_tax_detail
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from ..tax.income import IncomeEntry
from ..tax.income import IncomeType as T

SINGLE, JOINT = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY
SEPARATE, HEAD = FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.HEAD_OF_HOUSEHOLD
CONFIGS = {year: FinancialConfig().for_year(year) for year in (2025, 2026, 2028, 2029)}


def member(age, year, *, early=None, special=None, **income):
    """A member of ``age`` at the end of ``year`` with ``income`` by type name."""
    totals = {T[name]: float(amount) for name, amount in income.items()}
    retirement = totals.get(T.PENSION, 0.0) + totals.get(T.PRETAX_DISTRIBUTION, 0.0)
    return StateMember(age, retirement, year - age, income=totals, early_distributions=early or {},
                       special_distributions=special or {})  # fmt: skip


def state_return(state, *members, status=None, year=2025, children=0):
    """The state return of ``members`` (:func:`member`), whose incomes are the return's."""
    totals = {t: 0.0 for t in T}
    for m in members:
        for income_type, amount in m.income.items():
            totals[income_type] += amount
    agi = sum(totals.values()) - totals[T.TAX_EXEMPT_INTEREST]
    household = StateHousehold(agi, children, 0, members)
    status = status or (JOINT if len(members) == 2 else SINGLE)
    return state_income_tax_detail(totals, status, state, agi, CONFIGS[year], household=household, year=year)


def run_spec(state, *people, year=2025, end_year=None, **meta):
    """A run of ``people``: dicts of age and spec fields, each with a checking account."""
    spec = {
        "spec_version": 2,
        "meta": {
            "name": "synthetic", "as_of": f"{year}-01", "start_year": year, "end_year": end_year or year, "seed": 1,
            "default_state": state, **meta,
        },
        "people": [],
    }  # fmt: skip
    for i, fields in enumerate(people):
        accounts = [
            {"kind": "bank", "id": f"bank{i}", "company": "Bank", "balance": fields.pop("cash", 90000),
             "interest_pct": 0.0, "primary": True}
        ]  # fmt: skip
        accounts += fields.pop("accounts", [])
        person = {"id": f"p{i}", "name": f"P{i}", "retirement_age": min(fields["age"], 65), "accounts": accounts}
        spec["people"].append({**person, "spending": {"amount_annual": 12000}, **fields})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return life_model.run(spec, seed=1)


def state_tax(result, year=2025):
    (tax_return,) = [r for r in result.tax_returns.values() if r.year == year]
    return tax_return.state_tax


def pension(amount, start_age):
    return {"kind": "pension", "id": "pension", "company": "Works", "vesting_years": 0, "benefit_annual": amount,
            "start_age": start_age, "cola_pct": 0}  # fmt: skip


def ira(balance):
    return {"kind": "traditional_ira", "id": "ira", "balance": balance, "growth_pct": 0}


class TestEmployerPensions(unittest.TestCase):
    """IL-1040 line 5 subtracts qualified employee benefit plans; PA-40 line 1a leaves out payments from an employer's
    plan once retired under it (61 Pa. Code 101.6)."""

    def test_no_tax_on_a_pension(self):
        for state in ("IL", "PA"):
            for age in (55, 70):
                with self.subTest(state=state, age=age):
                    detail = state_return(state, member(age, 2025, PENSION=48000))
                    self.assertEqual((detail.subtractions, detail.tax), (48000, 0))

    def test_no_tax_on_a_pension_in_a_run(self):
        for state in ("IL", "PA"):
            for age, start in ((70, 65), (56, 55)):
                with self.subTest(state=state, age=age):
                    result = run_spec(state, {"age": age, "accounts": [pension(48000, start)]})
                    self.assertEqual(state_tax(result), 0)

    def test_other_income_is_still_taxed(self):
        # 3.07% of 10,000 of interest beside the pension.
        self.assertAlmostEqual(state_return("PA", member(70, 2025, PENSION=48000, INTEREST=10000)).tax, 307.0)


class TestEarlyDistributions(unittest.TestCase):
    """PA-40 instructions, "Individual Retirement Accounts" and Form 1099-R codes 1 and 2: taxable before 59 1/2, a
    rollover to a Roth IRA and a death distribution not. MCL 206.30(8)(a)(ii): an IRA's distributions are retirement
    benefits once the owner is 59 1/2."""

    def test_an_early_withdrawal_is_taxed(self):
        early = {"withdrawal": 30000}
        owner = member(50, 2025, early=early, PRETAX_DISTRIBUTION=30000)
        self.assertAlmostEqual(state_return("PA", owner).tax, 921.00)  # 3.07% x 30,000
        self.assertEqual(state_return("IL", owner).tax, 0)  # IL-1040 line 5 has no age condition
        owner = member(50, 2026, early=early, PRETAX_DISTRIBUTION=30000)
        self.assertAlmostEqual(state_return("MI", owner, year=2026).tax, 1024.25)  # 4.25% x (30,000 - 5,900)

    def test_a_conversion_is_taxed_in_michigan_only(self):
        early = {"conversion": 30000}
        self.assertEqual(state_return("PA", member(50, 2025, early=early, PRETAX_DISTRIBUTION=30000)).tax, 0)
        owner = member(50, 2026, early=early, PRETAX_DISTRIBUTION=30000)
        self.assertAlmostEqual(state_return("MI", owner, year=2026).tax, 1024.25)

    def test_an_annuity_for_life_is_taxed_in_pennsylvania_only(self):
        # Pennsylvania has no exception for equal periodic payments; Michigan has (IRC 72(t)(2)(A)(iv)).
        early = {"annuity": 30000}
        self.assertAlmostEqual(state_return("PA", member(50, 2025, early=early, PENSION=30000)).tax, 921.00)
        self.assertEqual(state_return("MI", member(50, 2026, early=early, PENSION=30000), year=2026).tax, 0)

    def test_only_the_early_part_of_a_couples_income(self):
        older = member(66, 2025, PRETAX_DISTRIBUTION=40000, PENSION=20000)
        younger = member(56, 2025, early={"withdrawal": 10000}, PRETAX_DISTRIBUTION=10000)
        self.assertAlmostEqual(state_return("PA", older, younger).tax, 307.0)

    def test_an_early_retiree_in_a_run(self):
        # December's draw is sized for the state tax it brings: nothing is left over in the bank, and nothing owed.
        for state in ("PA", "MI"):
            with self.subTest(state=state):
                person = {"age": 50, "cash": 0, "accounts": [ira(800000)], "spending": {"amount_annual": 40000}}
                result = run_spec(state, person, year=2026)
                (tax_return,) = result.tax_returns.values()
                drawn = tax_return.agi
                self.assertGreater(drawn, 40000)
                expected = 0.0307 * drawn if state == "PA" else 0.0425 * (drawn - 5900)
                self.assertAlmostEqual(tax_return.state_tax, expected, places=2)
                self.assertNotIn("shortfall_debt", set(result.events["kind"]))
                self.assertAlmostEqual(result.model_frame["Bank Balance"].iloc[-1], 0, places=2)

    def test_a_part_year_return_taxes_the_early_part_of_its_share(self):
        # Six months in each state, 15,000 of early withdrawals in each: Pennsylvania taxes its half.
        half = {T.PRETAX_DISTRIBUTION: 15000.0}
        household = StateHousehold(
            30000, members=(member(50, 2025, early={"withdrawal": 30000}, PRETAX_DISTRIBUTION=30000),)
        )
        detail = part_year_state_tax_detail(
            {"PA": half, "TX": dict(half)}, SINGLE, 30000, CONFIGS[2025], household=household
        )
        self.assertAlmostEqual(detail.tax, 460.50)


class TestEarlyDistributionsOnTheLedger(unittest.TestCase):
    """Which entries of a person's ledger were distributed before 59 1/2, by the month of each."""

    def _person(self, birth):
        model = LifeModel(start_year=2025, end_year=2025)
        age = 2025 - int(birth[:4])
        person = Person(Family(model), "P", age, 55, Spending(model, 0), birth=birth, state="PA")
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        return person

    def _book(self, person, source, amount=1000.0, month=1, income_type=T.PRETAX_DISTRIBUTION, origin=None):
        person.income.append(IncomeEntry(income_type, amount, source=source, month=month, origin=origin))

    def test_the_year_the_owner_reaches_59_and_a_half(self):
        # Born in January 1966: 59 1/2 in July 2025. $2,000 a month: 12,000 before, 12,000 after.
        person = self._person("1966-01")
        for month in range(1, 13):
            self._book(person, "ira", 2000.0, month)
        self.assertEqual(early_distributions(person), {"withdrawal": 12000.0})
        self.assertAlmostEqual(person.get_income_taxes_due().state, 368.40)  # 3.07% x 12,000

    def test_what_kind_each_is(self):
        class Annuity:
            is_annuitized = True

        person = self._person("1975-01")
        self._book(person, "401k")
        self._book(person, "roth_ira_earnings", 200.0)
        self._book(person, "roth_conversion", 5000.0)
        self._book(person, "inherited", 7000.0)  # the death exception
        self._book(person, "pension", 9000.0, income_type=T.PENSION)
        self._book(person, "annuity", 300.0, income_type=T.PENSION, origin=Annuity())
        self._book(person, "annuity", 40.0, income_type=T.PENSION)
        self._book(person, "wages", 50000.0, income_type=T.WAGES)
        self.assertEqual(early_distributions(person), {"withdrawal": 1240.0, "conversion": 5000.0, "annuity": 300.0})

    def test_a_prospective_draw_is_early_too(self):
        person = self._person("1975-01")
        TraditionalIRA(person, balance=100000)
        self.assertAlmostEqual(person.get_income_taxes_due(30000).state, 921.00)
        older = self._person("1955-01")
        TraditionalIRA(older, balance=100000)
        self.assertEqual(older.get_income_taxes_due(30000).state, 0)


class TestHealthSavingsAccounts(unittest.TestCase):
    """What the federal return taxes of an HSA (IRC 223(f)) is no retirement income. 35 ILCS 5/203(a)(2)(F) subtracts
    amounts under IRC 402, 403 and 406-408 only; 72 P.S. 7303(a)(6) and PA Schedule A line 14 tax it as interest; MCL
    206.30(8) does not list it. 2025 Schedule CA (540), line 8f: "not taxable for California purposes"."""

    def test_no_state_takes_it_for_retirement_income(self):
        for state, expected in (
            ("IL", 0.0495 * (20000 - 3850)),  # 2,850 and 1,000 at 65
            ("PA", 0.0307 * 20000),
            ("GA", 0.0519 * (20000 - 12000)),
        ):
            with self.subTest(state=state):
                owner = member(66, 2025, special={"hsa": 20000}, PRETAX_DISTRIBUTION=50000)
                without = member(66, 2025, PRETAX_DISTRIBUTION=30000)
                self.assertEqual(state_return(state, without).tax, 0)
                self.assertAlmostEqual(state_return(state, owner).tax, expected)

    def test_a_state_that_taxed_the_contributions_does_not_tax_it(self):
        for state in ("CA", "NJ"):
            with self.subTest(state=state):
                owner = member(61, 2025, special={"hsa": 20000}, PRETAX_DISTRIBUTION=20000, WAGES=60000)
                expected = state_return(state, member(61, 2025, WAGES=60000))
                self.assertAlmostEqual(state_return(state, owner).taxable_income, expected.taxable_income)

    def test_in_two_states(self):
        # Half of the year's 30,000, a third of it from the HSA, in Illinois: 5,000 of its 10,000 base.
        half = {T.PRETAX_DISTRIBUTION: 15000.0}
        owner = member(66, 2025, special={"hsa": 10000}, PRETAX_DISTRIBUTION=30000)
        detail = part_year_state_tax_detail(
            {"IL": dict(half), "TX": dict(half)}, SINGLE, 30000, CONFIGS[2025],
            household=StateHousehold(30000, members=(owner,)),
        )  # fmt: skip
        self.assertAlmostEqual(detail.tax, 0.0495 * (10000 - 3850) / 2)

    def test_withdrawn_for_the_bills(self):
        # The draw is sized for the state's tax too: nothing is left unpaid.
        hsa = {"kind": "hsa", "id": "hsa", "balance": 200000, "growth_pct": 0}
        for state, rate, exempt in (("IL", 0.0495, 3850), ("PA", 0.0307, 0)):
            with self.subTest(state=state):
                result = run_spec(state, {"age": 67, "cash": 0, "accounts": [ira(10000), hsa],
                                          "spending": {"amount_annual": 60000}})  # fmt: skip
                (found,) = result.tax_returns.values()
                drawn = found.other_income_by_source["hsa"]
                self.assertGreater(drawn, 50000)
                self.assertAlmostEqual(found.state_tax, rate * (drawn - exempt))
                self.assertLess(result.model_frame["Debt"].max(), 1.0)

    def test_an_heirs_income_from_an_hsa(self):
        # The account ends at the death and is the heir's income (IRC 223(f)(8)(B)): 3.07% of 100,000 at any age.
        for age in (45, 70):
            with self.subTest(age=age):
                model = LifeModel(start_year=2026, end_year=2026)
                family = Family(model)
                heir = Person(family, "Kim", age, 100, Spending(model, 0), state="PA")
                owner = Person(family, "Pat", 80, 60, Spending(model, 0), birth="1946-01", state="PA",
                               mortality_mode=MortalityMode.FIXED_AGE, death_age=80)  # fmt: skip
                for person in (heir, owner):
                    BankAccount(person, company="Bank", balance=0, interest_pct=0)
                HealthSavingsAccount(owner, balance=100000, growth_pct=0)
                (found,) = [r for r in model.run().tax_returns.values() if "Kim" in r.member_names]
                self.assertAlmostEqual(found.other_income_by_source["hsa"], 100000)
                self.assertAlmostEqual(found.state_tax, 3070.00)


class TestInheritedAccountsInMichigan(unittest.TestCase):
    """MCL 206.30(8)(c): benefits "received by a surviving spouse" qualify; those "received by a surviving child are not
    deductible"."""

    def test_no_subtraction(self):
        # 4.25% of 40,000 less the exemption: 5,800 in 2025, 5,900 in 2026. The heir's own IRA is still subtracted.
        for year, exemption in ((2025, 5800), (2026, 5900)):
            with self.subTest(year=year):
                heir = member(64, year, special={"inherited": 40000}, PRETAX_DISTRIBUTION=55000)
                self.assertAlmostEqual(state_return("MI", heir, year=year).tax, 0.0425 * (40000 - exemption))

    def test_other_states_exempt_it(self):
        # PA-40 instructions: paid "to the ... designated beneficiary ... because of the participant's death".
        for state in ("IL", "PA"):
            heir = member(45, 2025, special={"inherited": 40000}, PRETAX_DISTRIBUTION=40000)
            self.assertEqual(state_return(state, heir).tax, 0)

    def test_in_a_run(self):
        inherited = {"kind": "inherited_pretax", "id": "i", "balance": 400000, "decedent_name": "Q", "growth_pct": 0}
        result = run_spec("MI", {"age": 64, "accounts": [inherited]}, year=2026)
        self.assertAlmostEqual(state_tax(result, 2026), 0.0425 * (40000 - 5900))

    def test_a_draw_on_it_for_the_bills(self):
        inherited = {"kind": "inherited_pretax", "id": "i", "balance": 400000, "decedent_name": "Q", "growth_pct": 0}
        result = run_spec("MI", {"age": 64, "cash": 0, "accounts": [inherited],
                                 "spending": {"amount_annual": 60000}}, year=2026)  # fmt: skip
        (found,) = result.tax_returns.values()
        self.assertGreater(found.agi, 60000)
        self.assertAlmostEqual(found.state_tax, 0.0425 * (found.agi - 5900))
        self.assertLess(result.model_frame["Debt"].max(), 1.0)


class TestIncomeTests(unittest.TestCase):
    """NJ-1040 lines 27 and 28a, and ORC 5747.025 with 5747.01(II): the state's own income, without Social Security."""

    def test_new_jersey_pension_exclusion(self):
        # Line 27 is 120,000 with or without benefits: half of the pensions, 60,000, is excluded. 120,000 - 60,000 -
        # 4,000 of exemptions = 56,000: 280 + 525 + 2.45% x 6,000 = 952.
        for benefits in (0, 42500):
            with self.subTest(benefits=benefits):
                detail = state_return(
                    "NJ", member(70, 2025, PENSION=80000, SS_BENEFIT=benefits), member(70, 2025, PENSION=40000)
                )
                self.assertEqual(detail.subtractions, 60000 + benefits)
                self.assertAlmostEqual(detail.tax, 952.00)

    def test_new_jersey_exclusion_by_income(self):
        # The chart at line 28a: the full cap to $100,000, a share of line 20a to $125,000 and $150,000, then none.
        for status, income, excluded in (
            (SINGLE, 100000, 75000), (SINGLE, 100001, 37500.375), (SINGLE, 125001, 23437.6875),
            (HEAD, 150000, 28125), (SINGLE, 150001, 0), (SEPARATE, 100000, 50000), (SEPARATE, 120000, 30000),
            (SEPARATE, 140000, 17500),
        ):  # fmt: skip
            with self.subTest(status=status, income=income):
                detail = state_return("NJ", member(70, 2025, PENSION=income), status=status)
                self.assertAlmostEqual(detail.subtractions, excluded)

    def test_ohio_exemption(self):
        # Ohio AGI is the 35,000 pension; federal AGI, 57,350, would be in the 2,150 band.
        detail = state_return("OH", member(70, 2025, PENSION=35000, SS_BENEFIT=22350))
        self.assertEqual(detail.deduction, 2400)

    def test_maryland_still_reads_federal_agi(self):
        # Exemption Chart 10A is by federal AGI: 101,000 is in the 1,600 band.
        detail = state_return("MD", member(50, 2025, WAGES=80000, SS_BENEFIT=21000))
        self.assertEqual(detail.exemptions, 1600)


class TestNewJerseyOtherIncome(unittest.TestCase):
    """NJ-1040 line 28b and Worksheet D: the exclusion pensions do not use covers other income."""

    def test_investment_income_is_excluded(self):
        owner = member(70, 2025, INTEREST=20000, QUALIFIED_DIVIDEND=20000, LONG_TERM_CAPITAL_GAIN=20000)
        self.assertEqual(state_return("NJ", owner).tax, 0)

    def test_the_cap(self):
        # 99,800 - 75,000 - 1,000 = 23,800: 280 + 1.75% x 3,800.
        self.assertAlmostEqual(state_return("NJ", member(62, 2025, INTEREST=99800)).tax, 346.50)

    def test_the_part_pensions_leave(self):
        detail = state_return("NJ", member(70, 2025, PENSION=50000, INTEREST=40000))
        self.assertEqual(detail.subtractions, 75000)

    def test_the_share_by_income(self):
        # 37.5% of line 27, 120,000, is 45,000: 15,000 for the pension of 40,000 (line 28a), the rest on line 28b.
        self.assertEqual(state_return("NJ", member(70, 2025, INTEREST=120000)).subtractions, 45000)
        self.assertEqual(state_return("NJ", member(70, 2025, PENSION=40000, INTEREST=80000)).subtractions, 45000)
        self.assertEqual(state_return("NJ", member(70, 2025, INTEREST=150001)).subtractions, 0)

    def test_no_more_than_3000_of_earnings(self):
        for wages, profit, excluded in ((3000, 0, 63000), (3001, 0, 0), (2000, 1001, 0)):
            with self.subTest(wages=wages, profit=profit):
                owner = member(70, 2025, INTEREST=60000, WAGES=wages, SELF_EMPLOYMENT=profit)
                self.assertEqual(state_return("NJ", owner).subtractions, excluded)

    def test_only_the_income_of_the_spouse_of_62(self):
        older, younger = member(64, 2025, INTEREST=30000), member(60, 2025, INTEREST=25000, PENSION=5000)
        self.assertEqual(state_return("NJ", older, younger).subtractions, 30000)

    def test_nobody_is_62(self):
        self.assertEqual(state_return("NJ", member(61, 2025, INTEREST=60000)).subtractions, 0)


class TestMichiganSeniorDeduction(unittest.TestCase):
    """2025 MI-1040 book, Schedule 1 lines 25, 26 and 28 and Worksheet 2; MCL 206.30(9)."""

    def test_against_wages(self):
        # Born 1957: 20,000 - 5,800. Born 1955, joint: 40,000 - 11,600. Born 1950: not reduced.
        for members, deduction, tax in (
            ((member(68, 2025, WAGES=60000),), 14200, 1700.00),
            ((member(70, 2025, WAGES=90000), member(70, 2025)), 28400, 2125.00),
            ((member(75, 2025, WAGES=60000),), 20000, 1453.50),
            ((member(66, 2025, WAGES=60000),), 0, 2303.50),
        ):
            with self.subTest(deduction=deduction):
                detail = state_return("MI", *members)
                self.assertEqual(detail.subtractions, deduction)
                self.assertAlmostEqual(detail.tax, tax)

    def test_in_a_run(self):
        worker = {"age": 68, "retirement_age": 70, "jobs": [{"id": "job", "company": "Works", "salary_annual": 60000}]}
        self.assertAlmostEqual(state_tax(run_spec("MI", worker)), 1700.00)

    def test_the_larger_of_it_and_the_retirement_subtraction(self):
        small = state_return("MI", member(75, 2025, PENSION=12000, WAGES=50000))
        self.assertEqual(small.subtractions, 20000)
        large = state_return("MI", member(75, 2025, PENSION=30000, WAGES=50000))
        self.assertEqual(large.subtractions, 30000)

    def test_social_security_reduces_it_except_2026_to_2028(self):
        # Worksheet 2 line 8: 20,000 - 5,800 - 8,000. 2025 PA 24 drops the line for 2026 to 2028: 20,000 - 5,900.
        for year, deduction in ((2025, 6200), (2026, 14100), (2028, 14100), (2029, 6100)):
            with self.subTest(year=year):
                detail = state_return("MI", member(68, year, WAGES=40000, SS_BENEFIT=8000), year=year)
                self.assertEqual(detail.subtractions - 8000, deduction)

    def test_investment_income_of_those_born_before_1946(self):
        # Line 28: 14,688 less the retirement subtraction (5,000). 45,000 - 14,688 - 5,800 = 24,512 at 4.25%.
        detail = state_return("MI", member(82, 2025, PRETAX_DISTRIBUTION=5000, INTEREST=40000))
        self.assertAlmostEqual(detail.tax, 1041.76)
        # Not against wages, and nothing is left beside a larger pension.
        self.assertEqual(state_return("MI", member(82, 2025, WAGES=30000, INTEREST=1000)).subtractions, 1000)
        self.assertEqual(state_return("MI", member(82, 2025, PENSION=20000, INTEREST=15000)).subtractions, 20000)

    def test_a_couple_goes_by_the_older_spouse(self):
        # Form 4884: the older spouse, born 1957, gives both the 98,846 limit, whenever the younger was born.
        detail = state_return("MI", member(68, 2025, PENSION=20000), member(57, 2025, PENSION=30000))
        self.assertEqual(detail.subtractions, 50000)


if __name__ == "__main__":
    unittest.main()
