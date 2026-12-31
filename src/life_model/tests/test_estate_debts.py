# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a decedent owed comes off the estate that is taxed: claims against the estate (IRC §2053(a)(3)) and mortgages
(§2053(a)(4)), with the interest accrued by the death (Treas. Reg. §20.2053-7).

**By hand.** Pat dies in January 2026 with $18,000,000 in the bank and a $3,000,000 home, all left to a child. The
exemption is $15,000,000 and the rate 40%, so with no debt the tax is (21,000,000 - 15,000,000) x 40% = **$2,400,000**.
A debt of $1,000,000 leaves (20,000,000 - 15,000,000) x 40% = **$2,000,000**, whatever kind of debt it is.

What a surviving spouse's share has to pay is no gift to the spouse: the marital deduction is for the net value (IRC
§2056(b)(4)(B), Treas. Reg. §20.2056(b)-4). With $18,000,000 of the bank going to the child by designation and
the rest to the spouse, the child's (18,000,000 - 15,000,000) x 40% = **$1,200,000** is due with or without the debt.

The balance due on a return for a year before the death is a debt too, and a refund is property (Treas. Reg.
§20.2053-6(f)). Of a joint return's, the decedent's part is what the tax on their income is of the couple's.
"""

import unittest
import warnings
from datetime import date
from unittest import mock

from ..account.bank import BankAccount
from ..countries import get_country
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import FlatWithholding
from ..debt.bridge import DatedBridgeLine
from ..debt.car_loan import CarLoan
from ..debt.credit_card import CreditCard
from ..debt.heloc import HomeEquityLine
from ..debt.student_loan import StudentLoan, StudentLoanType
from ..fx import FxService
from ..housing.home import Home, HomeExpenses, Mortgage
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import set_tax_balance
from ..people.person import MortalityMode, Person, Spending
from ..work.job import Job, Salary
from .spec_helpers import fixture_config
from .stub_countries import register_stub_countries, stub_fx_config

EXEMPTION, RATE_PCT = 15_000_000, 40.0
MILLION = 1_000_000


class EstateCase(unittest.TestCase):
    def setUp(self):
        self._start(fixture_config())

    def _start(self, config, birth: str = "1946-01", death_age: int = 80) -> None:
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": EXEMPTION}}})
        config.model.tax.federal.estate_tax_rate = RATE_PCT
        self.model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=config)
        self.family = Family(self.model)
        self.pat = self._person("Pat", None, birth=birth, mortality_mode=MortalityMode.FIXED_AGE, death_age=death_age)
        self.kid = self._person("Kid", 50)
        self.bank = BankAccount(self.pat, company="Bank", balance=18 * MILLION, interest_pct=0.0)
        BankAccount(self.kid, company="Kid Bank", balance=10 * MILLION, interest_pct=0.0)

    def _person(self, name: str, age: int | None, retires: int = 65, **kwargs) -> Person:
        return Person(self.family, name, age, retires, Spending(self.model, base_annual=0), **kwargs)

    def _home(self, mortgage: float = 0.0, value: float = 3 * MILLION) -> Home:
        loan = Mortgage(original_amount=mortgage, term_years=30, rate_pct=6.0) if mortgage else None
        return Home(self.pat, "House", value, expenses=HomeExpenses(self.model), mortgage=loan, value_growth_pct=0.0)

    def _on_last_return(self, person: Person, due: float = 0.0, refund: float = 0.0, country: str = "US") -> None:
        """Give ``person`` a balance due or a refund on last year's return in ``country``, settled in April."""
        labels = get_country(country).tax_system.balance_labels(person)
        for label, amount, liability in zip(labels, (due, refund), (True, False), strict=True):
            if amount:
                set_tax_balance(person, label, amount)
                self.model.ledger.name_label(label, label, currency=get_country(country).currency.code)
                self.model.ledger.post_opening(label, amount, liability=liability)

    def _tax(self) -> float:
        """Run the year: the estate tax paid."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.run()
        self.assertTrue(self.pat.is_deceased)
        return sum(entry.amount for entry in self.model.ledger.entries if entry.sink == "IRS: estate tax")


class TestDebtsLeftToAnHeir(EstateCase):
    def _owe(self, kind: str) -> None:
        home = self._home(mortgage=MILLION if kind == "mortgage" else 0.0)
        pat = self.pat
        if kind == "home equity line":
            HomeEquityLine(pat, home=home, balance=MILLION, credit_limit=MILLION, rate_pct=8)
        elif kind == "bridge":
            DatedBridgeLine(
                pat, home=home, credit_limit=MILLION, rate_pct=0, drawn_principal=MILLION,
                accrued_through=date(2026, 1, 1),
            )  # fmt: skip
        elif kind == "card":
            CreditCard(pat, name="Card", balance=MILLION, credit_limit=MILLION, rate_pct=20)
        elif kind == "car loan":
            CarLoan(pat, original_amount=MILLION, term_years=5, rate_pct=6)
        elif kind == "unpaid bills":
            pat.debt = MILLION
        elif kind.endswith("student loan"):
            federal = kind.startswith("federal")
            loan_type = StudentLoanType.FEDERAL_UNSUBSIDIZED if federal else StudentLoanType.PRIVATE
            StudentLoan(pat, loan_type=loan_type, original_amount=MILLION, term_years=10, rate_pct=6)

    def test_each_debt_that_passes_to_the_heir_is_deducted(self):
        for kind, tax in (
            ("none", 2_400_000),
            ("mortgage", 2_000_000),
            ("unpaid bills", 2_000_000),
            ("home equity line", 2_000_000),
            ("bridge", 2_000_000),
            ("card", 2_000_000),
            ("car loan", 2_000_000),
            ("private student loan", 2_000_000),
            # Discharged by the death (20 U.S.C. 1087(a)(1)): nobody owes it.
            ("federal student loan", 2_400_000),
        ):
            with self.subTest(debt=kind):
                self.setUp()
                self._owe(kind)
                self.assertAlmostEqual(self._tax(), tax, places=2)

    def test_a_mortgage_above_the_homes_value_is_deducted_in_full(self):
        # 18,000,000 + a home of 1,000,000 less a mortgage of 2,000,000: (17,000,000 - 15,000,000) x 40%.
        self._home(mortgage=2 * MILLION, value=MILLION)
        self.assertAlmostEqual(self._tax(), 800_000, places=2)

    def test_the_heirs_own_debts_are_not(self):
        self._home()
        CreditCard(self.kid, name="Card", balance=MILLION, credit_limit=MILLION, rate_pct=20)
        self.assertAlmostEqual(self._tax(), 2_400_000, places=2)

    def test_a_deferred_loans_interest_up_to_the_death_is_deducted(self):
        # Pat dies in July: six months at 6% simple on 1,000,000 are owed too, 12,000 less tax.
        self._start(fixture_config(), birth="1945-07", death_age=81)
        self._home()
        StudentLoan(
            self.pat, loan_type=StudentLoanType.PRIVATE, original_amount=MILLION, term_years=10, rate_pct=6,
            in_deferment=True,
        )  # fmt: skip
        self.assertAlmostEqual(self._tax(), 1_988_000, places=2)
        self.assertEqual(self.pat.death_period, (2026, 7))

    def test_the_tax_due_on_last_years_return_is_deducted(self):
        self._home()
        self._on_last_return(self.pat, due=MILLION)
        with mock.patch.object(FxService, "convert", side_effect=AssertionError("one currency")):
            self.assertAlmostEqual(self._tax(), 2_000_000, places=2)
        self.assertTrue(any(e.cause == "2025 balance due" for e in self.model.ledger.entries))  # paid by Kid, in April

    def test_a_refund_due_on_last_years_return_is_in_the_estate(self):
        # 22,000,000 with the refund: (22,000,000 - 15,000,000) x 40%.
        self._home()
        self._on_last_return(self.pat, refund=MILLION)
        with mock.patch.object(FxService, "convert", side_effect=AssertionError("one currency")):
            self.assertAlmostEqual(self._tax(), 2_800_000, places=2)

    def test_the_heirs_own_tax_is_not_deducted(self):
        self._home()
        self._on_last_return(self.kid, due=MILLION)
        self.assertAlmostEqual(self._tax(), 2_400_000, places=2)

    def test_another_countrys_tax_balance_is_converted(self):
        # 4,000,000 ZZD is 1,000,000 dollars. The account in ZZD is Kid's, and empty.
        register_stub_countries(self)
        for balance, tax in (("due", 2_000_000), ("refund", 2_800_000)):
            with self.subTest(balance=balance):
                self._start(stub_fx_config())
                self._home()
                BankAccount(self.kid, company="ZZ Bank", balance=0, interest_pct=0.0, currency="ZZD")
                self._on_last_return(self.pat, country="ZZ", **{balance: 4 * MILLION})
                self.assertAlmostEqual(self._tax(), tax, places=2)

    def test_a_debt_in_another_currency_is_converted(self):
        # 4,000,000 ZZD is 1,000,000 dollars.
        register_stub_countries(self)
        self._start(stub_fx_config())
        self._home()
        CreditCard(self.pat, name="Card", balance=4 * MILLION, credit_limit=4 * MILLION, rate_pct=20, currency="ZZD")
        self.assertAlmostEqual(self._tax(), 2_000_000, places=2)


class TestDebtsLeftToASpouse(EstateCase):
    def setUp(self):
        super().setUp()
        self.sam = self._person("Sam", 78)
        BankAccount(self.sam, company="Sam Bank", balance=5 * MILLION, interest_pct=0.0)
        self.pat.get_married(self.sam, log_event=False)

    def test_an_estate_left_to_the_spouse_pays_no_tax(self):
        self._home()
        CreditCard(self.pat, name="Card", balance=MILLION, credit_limit=MILLION, rate_pct=20)
        self.assertEqual(self._tax(), 0)
        self.assertNotIn("Estate tax", " | ".join(e.message for e in self.model.event_log.list))

    def test_a_debt_the_spouses_share_pays_does_not_lower_the_childs_tax(self):
        for owed in (0, MILLION):
            with self.subTest(owed=owed):
                self.setUp()
                self.bank.beneficiary = self.kid
                self._home()
                if owed:
                    CreditCard(self.pat, name="Card", balance=owed, credit_limit=owed, rate_pct=20)
                self.assertAlmostEqual(self._tax(), 1_200_000, places=2)

    def test_only_the_decedents_own_return_counts_when_each_filed_one(self):
        # The bank goes to Kid, and nothing is left to pay with: (18 - 1 - 15) million x 40% when Pat owes it.
        for owes, tax in (("pat", 800_000), ("sam", 1_200_000)):
            with self.subTest(owes=owes):
                self.setUp()
                self.bank.beneficiary = self.kid
                self._on_last_return(getattr(self, owes), due=MILLION)
                self.assertAlmostEqual(self._tax(), tax, places=2)

    def test_what_the_spouses_share_cannot_pay_is_deducted_from_the_rest(self):
        # The home of 3,000,000 left to Sam pays 3,000,000 of the 4,000,000 owed; (18 - 1 - 15) million x 40%.
        self.bank.beneficiary = self.kid
        self._home()
        CreditCard(self.pat, name="Card", balance=4 * MILLION, credit_limit=4 * MILLION, rate_pct=20)
        self.assertAlmostEqual(self._tax(), 800_000, places=2)


class TestTheTaxOfAJointReturn(EstateCase):
    """Pat dies in February 2027, before April's settlement of the couple's 2026 return. Pat's bank goes to Kid by name,
    and nothing else is left, so Pat's part of the balance lowers the tax."""

    def _couple(self, pat_pay: float, sam_pay: float, *, sam_first: bool, withheld_pct: float) -> None:
        config = fixture_config()
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": EXEMPTION}}})
        config.model.tax.federal.estate_tax_rate = RATE_PCT
        self.model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=config)
        self.family = Family(self.model)
        dies = {"birth": "1946-02", "mortality_mode": MortalityMode.FIXED_AGE, "death_age": 81}
        if sam_first:
            self.sam = self._person("Sam", 60)
        self.pat = self._person("Pat", None, retires=90, **dies)
        if not sam_first:
            self.sam = self._person("Sam", 60)
        self.kid = self._person("Kid", 50)
        self.sam.get_married(self.pat, log_event=False)
        self.bank = BankAccount(self.pat, company="Bank", balance=18 * MILLION, interest_pct=0.0)
        self.bank.beneficiary = self.kid
        for person in (self.sam, self.kid):
            BankAccount(person, company=f"{person.name} Bank", balance=10 * MILLION, interest_pct=0.0)
        payroll = lambda: PayrollDeductions(withholding=FlatWithholding(pct=withheld_pct))
        for person, pay in ((self.pat, pat_pay), (self.sam, sam_pay)):
            if pay:
                Job(
                    person, company="Acme", salary=Salary(self.model, base_annual=pay), end_year=2026, payroll=payroll()
                )

    def test_the_estate_owes_the_part_of_the_tax_on_the_decedents_income(self):
        for pat_pay, sam_pay, part in ((400_000, 0, 1), (0, 400_000, 0), (200_000, 200_000, 0.5)):
            for sam_first in (False, True):  # whoever the return's balance is recorded with
                with self.subTest(pat=pat_pay, sam=sam_pay, sam_first=sam_first):
                    self._couple(pat_pay, sam_pay, sam_first=sam_first, withheld_pct=1)
                    for _ in range(13):
                        self.model.step()
                    bank = self.bank.balance
                    tax = self._tax()
                    self.assertEqual(self.pat.death_period, (2027, 2))
                    (due,) = (e.amount for e in self.model.ledger.entries if e.cause == "2026 balance due")
                    exemption = self.model.config_for_year(2027).tax.federal.estate_tax_exemption
                    self.assertAlmostEqual(tax, (bank - part * due - exemption) * RATE_PCT / 100, places=2)

    def test_the_same_part_of_a_refund_is_in_the_estate(self):
        # It passes to Sam with the rest of the estate, untaxed, so it is read off the estate's value.
        for sam_first in (False, True):
            with self.subTest(sam_first=sam_first):
                self._couple(200_000, 200_000, sam_first=sam_first, withheld_pct=50)
                for _ in range(13):
                    self.model.step()
                refund = self.pat._gross_estate_value() - self.bank.balance
                self._tax()
                (whole,) = (e.amount for e in self.model.ledger.entries if e.cause == "2026 tax refund")
                self.assertGreater(whole, 10_000)
                self.assertAlmostEqual(refund, whole / 2, places=2)

    def test_what_a_spouse_inherits_pays_the_tax_due(self):
        self._couple(400_000, 0, sam_first=False, withheld_pct=1)
        self.bank.beneficiary = None
        self.assertEqual(self._tax(), 0)


if __name__ == "__main__":
    unittest.main()
