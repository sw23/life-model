# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the shipped state packs tax: federal deductions a state does not allow, exemptions, subtractions and the amounts
of a qualifying surviving spouse.

Each expected figure is worked by hand from the state's own form or statute, beside it. The packs are read for a past
year (2025 and 2026), whose amounts an annual refresh does not change.
"""

import unittest
import warnings
from dataclasses import replace

import life_model

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.config import StateTaxPack
from ..countries.us.income_rules import EMPLOYER_HSA_MEMO, federal_deductions_by_month
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.payments import state_withholding_monthly
from ..countries.us.tax.state import StateHousehold, StateMember, part_year_state_tax_detail, state_income_tax_detail
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax.income import IncomeEntry, IncomeLedger
from ..tax.income import IncomeType as T

SINGLE, JOINT = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY
SEPARATE, HEAD = FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.HEAD_OF_HOUSEHOLD
SURVIVOR = FilingStatus.QUALIFYING_SURVIVING_SPOUSE
CONFIGS = {year: FinancialConfig().for_year(year) for year in (2025, 2026)}


def member(age=40, *, year=2025, deductions=None, payroll_tax=0.0, **income):
    """A member of ``age`` with ``income`` by type name, from which the federal ``deductions`` have been taken."""
    totals = {T[name]: float(amount) for name, amount in income.items()}
    retirement = totals.get(T.PENSION, 0.0) + totals.get(T.PRETAX_DISTRIBUTION, 0.0)
    return StateMember(
        age, retirement, year - age, income=totals, federal_deductions=deductions or {}, payroll_tax=payroll_tax
    )


def state_return(state, *members, status=None, year=2025, children=0, others=0, senior=0.0):
    totals = {t: 0.0 for t in T}
    for m in members:
        for income_type, amount in m.income.items():
            totals[income_type] += amount
    agi = sum(totals.values()) - totals[T.TAX_EXEMPT_INTEREST]
    household = StateHousehold(agi, children, others, members, federal_senior_deduction=senior)
    status = status or (JOINT if len(members) == 2 else SINGLE)
    return state_income_tax_detail(totals, status, state, agi, CONFIGS[year], household=household, year=year)


def run(state, *people, year=2025, end_year=None, widowed=False, children=(), **sections):
    """A run of ``people`` (spec fields, each with a checking account) and its returns."""
    spec = {
        "spec_version": 2,
        "meta": {"name": "synthetic", "as_of": f"{year}-01", "start_year": year, "end_year": end_year or year, "seed": 1,
                 "default_state": state},
        "people": [], **sections,
    }  # fmt: skip
    for i, fields in enumerate(people):
        fields = dict(fields)
        bank = {
            "kind": "bank",
            "id": f"bank{i}",
            "company": "Bank",
            "balance": 90000,
            "interest_pct": 0,
            "primary": True,
        }
        accounts = [bank, *fields.pop("accounts", [])]
        person = {"id": f"p{i}", "name": f"P{i}", "retirement_age": 100, "spending": {"amount_annual": 0}}
        spec["people"].append({**person, "accounts": accounts, **fields})
    if len(people) == 2:
        spec["relationships"] = {"marriages": [{"spouses": ["p0", "p1"]}]}
    if widowed:
        spec["relationships"] = {"widowed": [{"person": "p0", "year": year - 1}]}
    if children:
        spec["people"][0]["children"] = [
            {"id": f"c{i}", "name": f"C{i}", "birth_year": year - age} for i, age in enumerate(children)
        ]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return life_model.run(spec, seed=1)


def returned(state, *people, year=2025, **kwargs):
    (tax_return,) = [r for r in run(state, *people, year=year, **kwargs).tax_returns.values() if r.year == year]
    return tax_return


def worker(salary, **fields):
    return {"age": 45, "jobs": [{"id": "job", "company": "Works", "salary_annual": salary}], **fields}


def owner(profit, **fields):
    business = {"kind": "self_employed", "id": "studio", "business": "Studio", "net_profit_annual": profit}
    return {"age": 45, "jobs": [business], **fields}


class TestFederalDeductionsKept(unittest.TestCase):
    """What a state does not allow is added back. 61 Pa. Code 101.6 (elective deferrals are compensation); 2025 PA-40
    instructions, line 10 (the only deductions, and no loss against another class of income); 2025 NJ-1040 instructions,
    lines 15 and 30-38; G.L. c. 62 s. 2(d)(1)(D), (F), (K) and Schedule B line 20; 2025 Schedule CA (540), lines 1h and
    13."""

    def taxable(self, state, wages, **deductions):
        """The taxable income of ``wages`` after federal ``deductions``."""
        (kind, amount), *_ = deductions.items()
        kind = kind.lstrip("_")
        pay = {"WAGES": wages - amount} if kind == "401k_deferral" else {"WAGES": wages, "ORDINARY": -amount}
        return state_return(state, member(deductions={kind: amount}, **pay)).taxable_income

    def test_a_401k_deferral_in_pennsylvania(self):
        detail = state_return("PA", member(WAGES=70000, deductions={"401k_deferral": 20000.0}))
        self.assertEqual((detail.income, detail.subtractions, detail.taxable_income), (90000, 0, 90000))
        self.assertAlmostEqual(detail.tax, 2763.00)  # 3.07%
        self.assertEqual(self.taxable("NJ", 90000, _401k_deferral=20000), 69000)
        self.assertEqual(self.taxable("MA", 90000, _401k_deferral=20000), 65600)

    def test_deductions_from_wages(self):
        # Of $60,000: NJ's exemption 1,000, MA's 4,400, CA's standard deduction 5,706.
        allowed, not_allowed = False, True
        for kind, amount, expected in (
            ("ira", 6000, {"PA": not_allowed, "NJ": not_allowed, "MA": not_allowed, "CA": allowed}),
            ("hsa", 4000, {"PA": allowed, "NJ": not_allowed, "MA": allowed, "CA": not_allowed}),
            ("employer_hsa", 0, {"PA": allowed, "MA": allowed, "CA": not_allowed}),
            ("self_employment_tax", 4239, {"PA": not_allowed, "NJ": not_allowed, "MA": not_allowed, "CA": allowed}),
            ("sep_ira", 9000, {"PA": not_allowed, "NJ": not_allowed, "MA": not_allowed, "CA": allowed}),
            ("solo_401k", 9000, {"PA": not_allowed, "NJ": allowed, "MA": not_allowed, "CA": allowed}),
            ("student_loan_interest", 2500, {"PA": allowed, "NJ": not_allowed, "MA": allowed, "CA": allowed}),
            ("capital_loss", 3000, {"PA": not_allowed, "NJ": not_allowed, "MA": not_allowed, "CA": allowed}),
        ):
            for state, added_back in expected.items():
                with self.subTest(kind=kind, state=state):
                    fixed = {"PA": 0, "NJ": 1000, "MA": 4400, "CA": 5706}[state]
                    self.assertEqual(
                        self.taxable(state, 60000, **{kind: amount}), 60000 - fixed - (0 if added_back else amount)
                    )

    def test_a_loss_offsets_2000_of_interest_and_dividends_in_massachusetts(self):
        for interest, dividends, offset in ((0, 0, 0), (500, 700, 1200), (1500, 9000, 2000)):
            with self.subTest(interest=interest, dividends=dividends):
                filer = member(
                    WAGES=60000, INTEREST=interest, QUALIFIED_DIVIDEND=dividends, ORDINARY=-3000,
                    deductions={"capital_loss": 3000},
                )  # fmt: skip
                self.assertEqual(state_return("MA", filer).taxable_income, 60000 + interest + dividends - offset - 4400)

    def test_new_jerseys_other_income_exclusion_is_each_spouses_own(self):
        # Worksheet D: only the income of the filer of 62 or over counts; the younger's added-back IRA deduction does
        # not. 40,000 of interest, all excluded; 7,000 - 7,000 + 7,000 of the spouse's left, under the exemptions.
        older = member(70, INTEREST=40000)
        younger = member(50, INTEREST=7000, ORDINARY=-7000, deductions={"ira": 7000})
        detail = state_return("NJ", older, younger)
        self.assertEqual((detail.income, detail.subtractions), (47000, 40000))

    def test_payroll_in_a_run(self):
        deferral = {"kind": "401k", "id": "k", "job": "job", "pretax_contrib_pct": 20}
        found = returned("PA", worker(90000, accounts=[deferral]))
        self.assertAlmostEqual(found.agi, 72000)
        self.assertAlmostEqual(found.state_return.taxable_income, 90000)
        self.assertAlmostEqual(found.state_tax, 2763.00)

    def test_health_savings_in_a_run(self):
        # $2,400 by payroll and $1,200 from the employer: both are wages in California, the first in New Jersey.
        hsa = {"kind": "hsa", "id": "hsa", "balance": 0}
        job = {"id": "job", "company": "Works", "salary_annual": 60000}
        job["payroll"] = {"hsa_employee_annual": 2400, "hsa_employer_annual": 1200}
        for state, expected in (("CA", 61200 - 5706), ("NJ", 59000), ("PA", 57600)):
            with self.subTest(state=state):
                found = returned(state, {"age": 45, "jobs": [job], "accounts": [hsa]})
                self.assertAlmostEqual(found.agi, 57600)
                self.assertAlmostEqual(found.state_return.taxable_income, expected)

    def test_a_yearly_employer_contribution(self):
        hsa = {"kind": "hsa", "id": "hsa", "balance": 0, "employer_contribution_annual": 1000}
        found = returned("CA", worker(60000, accounts=[hsa]))
        self.assertAlmostEqual(found.state_return.taxable_income, 61000 - 5706)

    def test_a_sole_proprietor_in_a_run(self):
        # $60,000 of net profit. Schedule SE: 15.3% x 0.9235 x 60,000 = 8,477.73, half of it 4,238.87. A SEP of 20% of
        # what is left: 11,152.23. Massachusetts: $2,000 of the tax (line 11) and the 4,400 exemption.
        for state, plain, sep, solo in (
            ("PA", 60000, 60000, 60000),
            ("NJ", 59000, 59000, 59000 - 11152.23),
            ("MA", 53600, 53600, 53600),
            ("CA", 50055.13, 50055.13 - 11152.23, 50055.13 - 11152.23),
        ):
            plans = {
                "none": ([], plain),
                "SEP": ([{"kind": "traditional_ira", "id": "plan", "balance": 0}], sep),
                "solo": ([{"kind": "401k", "id": "plan", "job": "studio", "growth_pct": 0}], solo),
            }
            for name, (accounts, expected) in plans.items():
                with self.subTest(state=state, plan=name):
                    extra = {"contribution_plans": [{"account": "plan", "profit_pct": 25}]} if accounts else {}
                    found = returned(state, owner(60000, accounts=accounts, **extra))
                    self.assertAlmostEqual(found.state_return.taxable_income, expected, delta=0.01)

    def test_student_loan_interest_in_a_run(self):
        loan = {"kind": "student", "id": "loan", "balance": 40000, "rate_pct": 6, "remaining_months": 240,
                "loan_type": "federal_unsubsidized"}  # fmt: skip
        for state, allowed in (("NJ", False), ("PA", True)):
            found = returned(state, worker(60000, debts=[loan]))
            interest = found.adjustments["student_loan_interest"]
            self.assertGreater(interest, 2000)
            fixed = 1000 if state == "NJ" else 0
            self.assertAlmostEqual(
                found.state_return.taxable_income, 60000 - fixed - (interest if allowed else 0), msg=state
            )

    def test_a_year_in_two_states(self):
        # Six months in each: Pennsylvania taxes half of the year's 90,000, deferral included.
        half = {T.WAGES: 35000.0}
        household = StateHousehold(70000, members=(member(WAGES=70000, deductions={"401k_deferral": 20000}),))
        detail = part_year_state_tax_detail(
            {"PA": dict(half), "TX": dict(half)}, SINGLE, 70000, CONFIGS[2025], household=household,
            federal_deductions={"PA": {"401k_deferral": 10000}, "TX": {"401k_deferral": 10000}},
        )  # fmt: skip
        self.assertAlmostEqual(detail.tax, 0.0307 * 45000)

    def test_a_move_in_a_run(self):
        deferral = {"kind": "401k", "id": "k", "job": "job", "pretax_contrib_pct": 20}
        home = [{"state": "PA"}, {"from": "2025-07", "state": "TX"}]
        found = returned("PA", worker(90000, accounts=[deferral], residency=home))
        self.assertAlmostEqual(found.state_tax, 0.0307 * 45000)

    def test_withholding_on_a_deferral(self):
        # A $7,500 paycheck, $1,500 of it deferred: Pennsylvania withholds on it all, New Jersey on the $6,000.
        def withheld(state, wages, deferred):
            return state_withholding_monthly(wages, 0.0, SINGLE, state, CONFIGS[2025], deferred=deferred)

        self.assertAlmostEqual(withheld("PA", 6000, 1500), 0.0307 * 7500)
        self.assertAlmostEqual(withheld("NJ", 6000, 1500), withheld("NJ", 6000, 0))

    def test_withholding_covers_the_tax_in_a_run(self):
        deferral = {"kind": "401k", "id": "k", "job": "job", "pretax_contrib_pct": 20}
        filer = worker(90000, accounts=[deferral])
        filer["jobs"][0]["payroll"] = {"withholding": "w4_default"}
        found = returned("PA", filer)
        self.assertAlmostEqual(found.state_tax, 2763.00)
        self.assertAlmostEqual(found.state_withheld, 2763.00)

    def test_withholding_counts_the_payroll_tax_deduction(self):
        # Massachusetts: G.L. c. 62B s. 2 (withholding equivalent to the tax), c. 62 s. 3(B)(a)(3) (up to $2,000). On
        # $60,000, 5% of 60,000 - 4,400 - 2,000; on $18,000, all of its 7.65%, 1,377, is deducted.
        def withheld(wages):
            return state_withholding_monthly(wages / 12, 0.0, SINGLE, "MA", CONFIGS[2025]) * 12

        self.assertAlmostEqual(withheld(60000), 2680.00)
        self.assertAlmostEqual(withheld(18000), 611.15)
        filer = worker(60000)
        filer["jobs"][0]["payroll"] = {"withholding": "w4_default"}
        found = returned("MA", filer)
        self.assertAlmostEqual(found.state_tax, 2680.00)
        self.assertAlmostEqual(found.state_withheld, 2680.00)


class TestCapitalLossesOfEarlierYears(unittest.TestCase):
    """2025 PA-40 instructions, "PA Income Classes": "You cannot carry forward or carry back gains or losses to other tax
    years." NJ-1040 instructions, "Reporting Losses": "No carryback or carryover of losses is allowed"."""

    def household(self, state, gain, carried, second=None):
        """Someone with ``gain`` and $60,000 of wages after a loss of ``carried``, and a spouse with a gain of
        ``second``."""
        model = LifeModel(start_year=2025, end_year=2025)
        people = []
        for i, own in enumerate([gain] if second is None else [gain, second]):
            person = Person(Family(model), f"P{i}", 45, 65, Spending(model, 0), state=state)
            BankAccount(person, company="Bank", balance=90000, interest_pct=0)
            if own:
                person.income.add(T.LONG_TERM_CAPITAL_GAIN, own)
            people.append(person)
        people[0].income.add(T.WAGES, 60000)
        people[0].capital_loss_carryforward = carried
        if second is not None:
            people[0].get_married(people[1])
        return model, people[0]

    def taxed(self, state, gain, carried, second=None):
        """The state return of :meth:`household`'s year."""
        _, head = self.household(state, gain, carried, second)
        unit = PaymentUnit.for_member(head).coordinator.filing_unit("US").state
        with unit.capital_losses_netted():
            return unit.get_income_taxes_due().state_detail

    def test_the_years_gain_is_taxed_in_full(self):
        for gain, carried in ((30000, 20000), (30000, 30000), (30000, 80000)):
            with self.subTest(carried=carried):
                self.assertAlmostEqual(self.taxed("PA", gain, carried).tax, 0.0307 * 90000)
                self.assertAlmostEqual(self.taxed("NJ", gain, carried).taxable_income, 89000)

    def test_without_a_gain(self):
        self.assertAlmostEqual(self.taxed("PA", 0, 80000).tax, 0.0307 * 60000)
        self.assertAlmostEqual(self.taxed("PA", -10000, 80000).tax, 0.0307 * 60000)

    def test_a_couple(self):
        # Pennsylvania taxes the 30,000: neither the earlier losses nor the spouse's reduce it.
        self.assertAlmostEqual(self.taxed("PA", 30000, 80000, second=-10000).tax, 0.0307 * 90000)

    def test_other_states_allow_them(self):
        # Illinois starts from federal AGI: 60,000 + 10,000, and 60,000 - 3,000.
        self.assertAlmostEqual(self.taxed("IL", 30000, 20000).tax, 0.0495 * (70000 - 2850))
        self.assertAlmostEqual(self.taxed("IL", 30000, 80000).tax, 0.0495 * (57000 - 2850))

    def test_the_settled_return(self):
        # Pennsylvania taxes the 30,000 of gains, the federal return none of them and 3,000 less of the wages.
        model, head = self.household("PA", 30000, 80000)
        (found,) = [r for r in model.run().tax_returns.values() if r.year == 2025]
        self.assertAlmostEqual(found.agi, 57000)
        self.assertAlmostEqual(found.capital_loss_carryforward_used, 30000)
        self.assertAlmostEqual(found.state_tax, 0.0307 * 90000)
        self.assertAlmostEqual(head.capital_loss_carryforward, 47000)


class TestOneSpousesLoss(unittest.TestCase):
    """2025 PA-40 instructions, "Joint Income - Joint Returns": "The income and losses of a taxpayer and spouse must be
    determined separately. You may not offset the income of the taxpayer with a loss from the spouse and vice versa"."""

    def couple(self, state, *gains, year=2025, residency=None):
        """A couple with the ``gains`` of each: (income type, amount) pairs."""
        model = LifeModel(start_year=year, end_year=year)
        people = []
        for i, own in enumerate(gains):
            where = {"residency": residency} if residency else {"state": state}
            person = Person(Family(model), f"P{i}", 45, 65, Spending(model, 0), **where)
            BankAccount(person, company="Bank", balance=90000, interest_pct=0)
            for kind, amount in own:
                person.income.add(kind, amount)
            people.append(person)
        people[0].get_married(people[1])
        return model, people

    def taxed(self, state, *gains):
        _, people = self.couple(state, *gains)
        unit = PaymentUnit.for_member(people[0]).coordinator.filing_unit("US").state
        with unit.capital_losses_netted():
            return unit.get_income_taxes_due().state_detail

    def test_the_forms_example(self):
        # "Line 5": stock at a gain of 9,000 (Mary's), stock at a loss of 3,000 (Ben's), a joint store at a loss of 6,000:
        # "Since Ben's separate loss may not reduce Mary's gain, they report a gain of $6,000 on Line 5."
        long = T.LONG_TERM_CAPITAL_GAIN
        mary, ben = [(long, 9000), (long, -3000)], [(long, -3000), (long, -3000)]
        for couple in ((mary, ben), (ben, mary)):
            self.assertAlmostEqual(self.taxed("PA", *couple).tax, 0.0307 * 6000)

    def test_a_net_gain_and_a_net_loss_of_the_return(self):
        short, long = T.SHORT_TERM_CAPITAL_GAIN, T.LONG_TERM_CAPITAL_GAIN
        for gain, loss in ((50000, 30000), (20000, 50000), (30000, 30000)):
            for kinds in ((long, long), (short, long), (long, short)):
                with self.subTest(gain=gain, loss=loss, kinds=kinds):
                    own, other = [(kinds[0], gain), (T.WAGES, 60000)], [(kinds[1], -loss)]
                    self.assertAlmostEqual(self.taxed("PA", own, other).tax, 0.0307 * (60000 + gain))
                    self.assertAlmostEqual(self.taxed("PA", other, own).tax, 0.0307 * (60000 + gain))

    def test_two_losses_or_two_gains(self):
        long = T.LONG_TERM_CAPITAL_GAIN
        self.assertAlmostEqual(self.taxed("PA", [(long, -5000), (T.WAGES, 60000)], [(long, -9000)]).tax, 1842)
        self.assertAlmostEqual(self.taxed("PA", [(long, 5000)], [(long, 9000)]).tax, 0.0307 * 14000)

    def test_a_spouses_own_losses_count(self):
        long, short = T.LONG_TERM_CAPITAL_GAIN, T.SHORT_TERM_CAPITAL_GAIN
        self.assertAlmostEqual(self.taxed("PA", [(long, 50000), (short, -30000)], []).tax, 0.0307 * 20000)

    def test_other_states_net_the_couples(self):
        long = T.LONG_TERM_CAPITAL_GAIN
        self.assertAlmostEqual(self.taxed("IL", [(long, 50000)], [(long, -30000)]).tax, 0.0495 * (20000 - 5700))

    def test_a_previewed_sale_is_taxed_as_the_settled_one(self):
        # The second spouse has a loss of 30,000; the first is about to sell at a gain of 50,000.
        long = T.LONG_TERM_CAPITAL_GAIN
        _, people = self.couple("PA", [(T.WAGES, 60000)], [(long, -30000)])
        unit = PaymentUnit.for_member(people[0]).coordinator.filing_unit("US").state
        for member, amount in ((people[0], 50000), (people[1], 50000)):
            with self.subTest(member=member.name):
                sale = unit.taxes_with_sale([(member, IncomeEntry(long, amount))])
                entries = len(member.income.entries)
                member.income.add(long, amount)
                with unit.capital_losses_netted():
                    settled = unit.get_income_taxes_due()
                self.assertAlmostEqual(sale, settled.total)
                taxed = 50000 if member is people[0] else 20000
                self.assertAlmostEqual(settled.state, 0.0307 * (60000 + taxed))
                del member.income.entries[entries:]
                member.income.touch()

    def test_the_settled_return(self):
        long = T.LONG_TERM_CAPITAL_GAIN
        model, _ = self.couple("PA", [(long, 50000), (T.WAGES, 60000)], [(long, -30000)])
        (found,) = [r for r in model.run().tax_returns.values() if r.year == 2025]
        self.assertAlmostEqual(found.agi, 80000)
        self.assertAlmostEqual(found.state_tax, 0.0307 * 110000)

    def test_a_part_year(self):
        # Entries booked in January, in Pennsylvania; Texas from July. All of the year's income is Pennsylvania's.
        long = T.LONG_TERM_CAPITAL_GAIN
        model, _ = self.couple(
            None, [(long, 50000)], [(long, -30000)], residency=[("2025-01", "PA"), ("2025-07", "TX")]
        )
        (found,) = [r for r in model.run().tax_returns.values() if r.year == 2025]
        self.assertAlmostEqual(found.state_tax, 0.0307 * 50000)


class TestFederalDeductionsByMonth(unittest.TestCase):
    """The ledger's record of what the federal return left out."""

    def ledger(self, *entries, **memos):
        ledger = IncomeLedger()
        for entry in entries:
            ledger.append(entry)
        for name, amount in memos.items():
            ledger.add_memo(name, amount)
        return ledger

    def test_kinds(self):
        pay = IncomeEntry(
            T.WAGES, 4000.0, 4700.0, source="wages", month=3,
            attributes={"gross": 5000.0, "deferral:401k": 700.0, "section_125:hsa": 200.0, "section_125:premiums": 100.0},
        )  # fmt: skip
        found = federal_deductions_by_month(
            self.ledger(
                pay,
                IncomeEntry(T.ORDINARY, -900.0, source="ira_deduction", month=3),
                IncomeEntry(T.ORDINARY, 400.0, source="ira_deduction", month=12),  # the part that was not deductible
                IncomeEntry(T.ORDINARY, -50.0, source="early_withdrawal_penalty", month=3),
                IncomeEntry(T.INTEREST, 10.0, source="bank_interest", month=3),
            )
        )
        self.assertEqual(found, {3: {"401k_deferral": 700.0, "hsa": 200.0, "ira": 900.0}, 12: {"ira": -400.0}})
        # A converted or scaled copy of the paycheck counts at its own size.
        self.assertAlmostEqual(
            federal_deductions_by_month(self.ledger(replace(pay, amount=3000.0)))[3]["401k_deferral"], 525.0
        )

    def test_a_paycheck_wholly_deferred(self):
        pay = IncomeEntry(
            T.WAGES, 0.0, 900.0, source="wages", month=1, attributes={"gross": 900.0, "deferral:401k": 900.0}
        )
        self.assertEqual(federal_deductions_by_month(self.ledger(pay)), {1: {"401k_deferral": 900.0}})

    def test_the_employers_hsa_contributions_are_spread_over_the_year(self):
        found = federal_deductions_by_month(self.ledger(**{EMPLOYER_HSA_MEMO: 1200.0}))
        self.assertEqual(found, {month: {"employer_hsa": 100.0} for month in range(1, 13)})


class TestMassachusetts(unittest.TestCase):
    """2025 Form 1 instructions: exemptions (lines 2a-2c), payroll tax (line 11), short-term gains (line 23a) and the
    excess exemptions worksheet; G.L. c. 62 s. 3(A)(b)."""

    def test_exemptions_and_payroll_tax(self):
        fica = 0.0765 * 60000
        # 60,000 - 6,800 - 2 x 1,000 - 2,000 = 49,200.
        parent = member(WAGES=60000, payroll_tax=fica)
        self.assertAlmostEqual(state_return("MA", parent, status=HEAD, children=2).tax, 2460.00)
        # 60,000 - 4,400 - 700 - 2,000 = 52,900.
        older = member(67, WAGES=60000, payroll_tax=fica)
        detail = state_return("MA", older)
        self.assertEqual((detail.exemptions, detail.deduction), (700, 7100))
        self.assertAlmostEqual(detail.tax, 2645.00)

    def test_the_payroll_tax_limit_is_each_spouses(self):
        detail = state_return("MA", member(WAGES=90000, payroll_tax=6885), member(WAGES=5000, payroll_tax=382.5))
        self.assertAlmostEqual(detail.taxable_income, 95000 - 8800 - 2000 - 382.5)

    def test_short_term_gains(self):
        # 53,600 at 5% and 15,000 at 8.5%.
        detail = state_return("MA", member(WAGES=60000, SHORT_TERM_CAPITAL_GAIN=15000, payroll_tax=4590))
        self.assertAlmostEqual(detail.taxable_income, 68600)
        self.assertAlmostEqual(detail.tax, 3955.00)

    def test_what_exemptions_are_used_against(self):
        # 1,000 of interest, then 10,000 of short-term gain, then the long-term gain: 6,600 of the first gain is left.
        filer = member(INTEREST=1000, SHORT_TERM_CAPITAL_GAIN=10000, LONG_TERM_CAPITAL_GAIN=20000)
        self.assertAlmostEqual(state_return("MA", filer).tax, 0.05 * 26600 + 0.035 * 6600)
        # Nothing taxable, nothing extra.
        self.assertEqual(state_return("MA", member(SHORT_TERM_CAPITAL_GAIN=4000)).tax, 0)
        self.assertEqual(state_return("MA", member(SHORT_TERM_CAPITAL_GAIN=9000, SELF_EMPLOYMENT=-20000)).tax, 0)

    def test_separate_filers(self):
        filer = member(INTEREST=20000, TREASURY_INTEREST=5000)
        self.assertAlmostEqual(state_return("MA", filer, status=SEPARATE).tax, 1000.00)  # no exemption: 20,000 x 5%
        self.assertAlmostEqual(state_return("MA", filer).tax, 780.00)  # a single filer's 4,400 reaches it
        filer = member(WAGES=30000, INTEREST=20000, ORDINARY=-1500, deductions={"capital_loss": 1500})
        self.assertAlmostEqual(state_return("MA", filer, status=SEPARATE).taxable_income, 25600 + 18500)

    def test_a_worker_in_a_run(self):
        found = returned("MA", worker(60000))
        self.assertAlmostEqual(found.state_return.taxable_income, 60000 - 4400 - 2000)
        found = returned("MA", worker(20000))
        self.assertAlmostEqual(found.state_return.taxable_income, 20000 - 4400 - 1530)


class TestMissouri(unittest.TestCase):
    def test_qualified_dividends_are_taxed(self):
        """RSMo 143.121.3(14)(a) and MO-A line 18: capital gains on Form 1040 line 7a, which dividends never reach."""
        plain = state_return("MO", member(WAGES=60000)).tax
        found = state_return("MO", member(WAGES=60000, QUALIFIED_DIVIDEND=12000, LONG_TERM_CAPITAL_GAIN=5000))
        self.assertEqual(found.subtractions, 5000)
        self.assertAlmostEqual(found.tax - plain, 564.00)  # 4.7% of 12,000

    def test_the_additional_deduction_at_65(self):
        """RSMo 143.131.2 (the allowable federal standard deduction); 2025 MO-1040 instructions, line 14."""
        self.assertEqual(state_return("MO", member(66, WAGES=60000)).deduction, 17750)
        self.assertEqual(state_return("MO", member(66, WAGES=60000), member(66, WAGES=60000)).deduction, 34700)
        self.assertEqual(state_return("MO", member(66, WAGES=60000), member(60)).deduction, 33100)
        self.assertEqual(state_return("MO", member(66, WAGES=60000), status=HEAD).deduction, 27025)
        self.assertEqual(state_return("MO", member(66, WAGES=60000), status=SEPARATE).deduction, 17350)
        self.assertEqual(state_return("MO", member(66, year=2026, WAGES=60000), year=2026).deduction, 18150)


class TestArizona(unittest.TestCase):
    """A.R.S. 43-1022(22)(c) and (35); 2025 Form 140 lines 20-24; IRC 151(d)(5)(C)."""

    def test_a_quarter_of_a_long_term_gain(self):
        detail = state_return("AZ", member(WAGES=60000, LONG_TERM_CAPITAL_GAIN=40000, SHORT_TERM_CAPITAL_GAIN=1000))
        self.assertEqual((detail.subtractions, detail.taxable_income), (10000, 91000 - 15750))

    def test_the_federal_deduction_for_seniors(self):
        detail = state_return("AZ", member(67, WAGES=60000), senior=6000)
        self.assertAlmostEqual(detail.tax, 0.025 * (60000 - 6000 - 15750 - 2100))
        self.assertEqual(state_return("VA", member(60, WAGES=60000), senior=6000).subtractions, 0)
        self.assertEqual(state_return("AZ", member(67, WAGES=4000), senior=6000).subtractions, 4000)

    def test_a_senior_in_a_run(self):
        # $95,000 of wages: 6,000 less 6% of the 20,000 over 75,000.
        found = returned("AZ", {**worker(95000), "age": 67})
        self.assertAlmostEqual(found.state_return.subtractions, 4800)
        found = returned("AZ", {**worker(60000), "age": 67}, year=2026)
        self.assertAlmostEqual(found.state_return.subtractions, 6000)


class TestIllinois(unittest.TestCase):
    """2025 IL-1040 instructions, lines 2, 10a, 10b and 10d; Publication 101."""

    def test_exemptions(self):
        family = state_return("IL", member(WAGES=90000), member(), children=2, others=1)
        self.assertEqual(family.deduction, 14250)
        self.assertEqual(state_return("IL", member(67, WAGES=60000)).deduction, 3850)

    def test_municipal_interest(self):
        filer = member(WAGES=60000, TAX_EXEMPT_INTEREST=9000, TREASURY_INTEREST=500)
        self.assertEqual(state_return("IL", filer).subtractions, 500)
        self.assertEqual(state_return("IL", filer).taxable_income, 69000 - 2850)
        self.assertEqual(state_return("PA", filer).subtractions, 9500)


class TestSurvivingSpouse(unittest.TestCase):
    """The two years after a spouse's death, with a child at home: each state's own amounts."""

    def test_amounts_by_state(self):
        # $90,000 of wages, one child of 10, 2025. Deductions and exemptions, then the tax.
        for state, deduction, tax in (
            ("GA", 12000 + 4000, 0.0519 * 74000),  # IT-511: "Qualifying surviving spouse $12,000"
            ("VA", 8750 + 2 * 930, 720 + 0.0575 * (79390 - 17000)),  # "must use Filing Status 1"
            ("AZ", 23625, 0.025 * 66375 - 100),  # Form 140 box 5: head of household
            ("MO", 31500 + 1400, 256.04 + 0.047 * (57100 - 9191)),  # lines 14 and 15; one person's chart
            ("IL", 2 * 2850, 0.0495 * 84300),  # line 10a: "Widowed" counts one
            ("MA", 6800 + 1000 + 2000, 0.05 * 80200),  # line 2a, head of household
            ("MI", 2 * 5800, 0.0425 * 78400),  # line 7: files as single
        ):
            with self.subTest(state=state):
                found = returned(state, worker(90000), widowed=True, children=(10,))
                self.assertEqual(found.filing_status, "QUALIFYING_SURVIVING_SPOUSE")
                self.assertAlmostEqual(found.state_return.deduction, deduction)
                self.assertAlmostEqual(found.state_tax, tax, delta=0.02)

    def test_states_with_the_joint_amounts(self):
        survivor = member(WAGES=90000)
        for state, deduction in (("CA", 11412), ("NY", 16050 + 1000), ("NC", 25500 + 1500), ("MD", 6700 + 2 * 3200)):
            detail = state_return(state, survivor, status=SURVIVOR, children=1)
            self.assertEqual(detail.deduction, deduction, state)

    def test_californias_two_personal_credits(self):
        # Form 540 line 7: "If you checked box 2 or 5, enter 2".
        self.assertEqual(state_return("CA", member(WAGES=90000), status=SURVIVOR, children=1).credits, 2 * 153 + 475)
        older = member(70, year=2026, WAGES=90000)
        self.assertEqual(state_return("CA", older, status=SURVIVOR, children=1, year=2026).credits, 3 * 158 + 491)

    def test_pension_limits(self):
        # NJ-1040 line 28a: $75,000, and the single filer's shares; the joint schedule. MI Form 4884: $49,423.
        self.assertEqual(state_return("NJ", member(66, PENSION=90000), status=SURVIVOR).subtractions, 75000)
        self.assertEqual(state_return("NJ", member(66, PENSION=120000), status=SURVIVOR).subtractions, 45000)
        wages = member(WAGES=90000)
        self.assertEqual(
            state_return("NJ", wages, status=SURVIVOR).tax, state_return("NJ", wages, status=HEAD).tax
        )  # one filer's exemption each, on the same schedule
        self.assertEqual(state_return("MI", member(66, PENSION=90000), status=SURVIVOR).subtractions, 49423)

    def test_age_65(self):
        # Virginia's worksheet starts at $50,000 of income: 12,000 - 10,000. Missouri: $1,600.
        self.assertEqual(state_return("VA", member(66, WAGES=60000), status=SURVIVOR).subtractions, 2000)
        self.assertEqual(state_return("MO", member(66, WAGES=60000), status=SURVIVOR).deduction, 34500)

    def test_a_pack_that_does_not_say_gives_the_joint_amounts(self):
        pack = StateTaxPack(flat_rate=5.0, standard_deduction={"single": 1000, "married_filing_jointly": 2000})
        self.assertEqual(pack.surviving_spouse_files_as, "married_filing_jointly")


if __name__ == "__main__":
    unittest.main()
