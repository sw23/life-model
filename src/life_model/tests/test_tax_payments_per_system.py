# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Payroll, withholding, instalments and tax balances per tax system (Plan 37.4, 37-D4 and D7).

A stub country, Paystub (``ZZ``, currency ``ZZD``), has its own tax system: a flat 10% income tax on wages,
withheld from pay at a chosen rate; a 5% pension contribution on each employer's wages up to 40,000 ZZD a year
(:class:`PaystubSystem`); a June instalment; and settlement in March. A Paystub resident's job asks it for the
payroll and the withholding, the year's balance is accrued to ``TaxDue:<id>:ZZ`` (or ``TaxRefund:<id>:ZZ``) in
ZZD, and it is settled in March. A U.S. household keeps its bare labels and April timing.
"""

import datetime
import unittest
import warnings

from ..account.bank import BankAccount
from ..countries import Country, register_country, unregister_country
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..currency import Currency
from ..invariants import check_model
from ..ledger import FlowKind, household_balance_sheet
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import BillLine
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from ..tax_system import (
    RESIDENT,
    FilingUnit,
    Instalment,
    Pay,
    PayrollCheck,
    PayrollItem,
    Segment,
    TaxCalendar,
    TaxResult,
    TaxSystemDefaults,
    WithheldTax,
    YearEndSettlement,
)
from ..work.job import Job, Salary
from ..work.payroll import PayrollDeductions
from .stub_currency_household import stub_config

#: Paystub's pension contribution: 5% of each employer's wages up to 40,000 ZZD a year.
PENSION_PCT, PENSION_MAX = 5.0, 40000.0
#: Its income tax: 10% of the year's wages.
INCOME_TAX_PCT = 10.0


class PaystubSystem(TaxSystemDefaults):
    """Paystub's tax system (see the module docstring). It records what it withholds and the instalments paid."""

    country = "ZZ"
    currency = "ZZD"
    calendar = TaxCalendar(settlement_month=3, settlement_day=31, instalment_dates=((0, 6, 30),))

    def __init__(self, *, withholding_pct: float, instalment: float = 0.0):
        self.withholding_pct = withholding_pct
        self.instalment = instalment
        #: ``(year, person id) -> {"wages", "pension", "income_tax", "instalments"}``.
        self.paid: dict[tuple[int, int], dict[str, float]] = {}

    def _book(self, year: int, person) -> dict[str, float]:
        return self.paid.setdefault(
            (year, person.unique_id), {"wages": 0.0, "pension": 0.0, "income_tax": 0.0, "instalments": 0.0}
        )

    def connections(self, person, year):
        resident = any(person.residence_at(year, month).country == self.country for month in range(1, 13))
        return [Segment(RESIDENT)] if resident else []

    def filing_units(self, people, year, household):
        return [FilingUnit(self.country, year, (p,), "individual") for p in people]

    def _tax(self, unit) -> float:
        wages = sum(e.amount for m in unit.members for e in m.income.entries if e.income_type is IncomeType.WAGES)
        return wages * INCOME_TAX_PCT / 100

    def compute(self, unit, year, inputs):
        return TaxResult(self.country, year, self.currency, total=self._tax(unit))

    def treatment(self, kind, person, year):
        return None

    def capital_gain(self, disposition, person):
        return None

    def payroll(self, job, pay):
        prior, wages = pay.prior_payroll_wages, pay.payroll_wages
        covered = min(PENSION_MAX, prior + wages) - min(PENSION_MAX, prior)
        contribution = covered * PENSION_PCT / 100
        return [
            PayrollItem(
                "pension",
                contribution,
                contribution,
                program="zz_pension",
                system=self.country,
                sink="ZZ: pension fund",
                description="pension contribution withheld",
                wages=covered,
            )
        ]

    def withholding(self, job, pay):
        amount = (pay.regular + pay.supplemental) * self.withholding_pct / 100
        return WithheldTax(national=PayrollItem("income_tax", amount, system=self.country, sink="ZZ: revenue"))

    def record_withholding(self, job, items):
        book = self._book(job.model.year, job.owner)
        for item in items:
            if item.name == "pension":
                book["pension"] += item.employee
                book["wages"] += item.wages
            else:
                book["income_tax"] += item.employee

    def pays_during_year(self, unit, year):
        return any(self._book(year, m)["income_tax"] or self._book(year, m)["instalments"] for m in unit.members)

    def pays_instalments(self, person):
        return self.instalment > 0

    def instalments(self, unit, year, month):
        found = []
        for member in unit.members:
            self._book(year, member)["instalments"] += self.instalment
            found.append(
                Instalment(
                    year,
                    datetime.date(year, 6, 30),
                    self.instalment,
                    member=member,
                    sink="ZZ: revenue",
                    description=f"{year} ZZ instalment",
                )
            )
        return found

    def settle(self, unit, year, inputs, *, paid_as_you_go):
        (member,) = unit.members
        tax = self._tax(unit)
        book = self._book(year, member)
        owed = tax - book["income_tax"] - book["instalments"] if paid_as_you_go else tax
        line = BillLine(owed, FlowKind.TAX, member, "ZZ income tax", sink="ZZ: revenue")
        return YearEndSettlement(self.currency, tax, [line], result=self.compute(unit, year, inputs))

    def payroll_checks(self, model, year):
        return [
            PayrollCheck(self.country, "pension", "pension contribution", uid, str(uid), book["wages"],
                         book["pension"], PENSION_PCT, PENSION_MAX)
            for (y, uid), book in self.paid.items()
            if y == year and book["wages"]
        ]  # fmt: skip


def _register(case: unittest.TestCase, system: PaystubSystem) -> None:
    register_country(
        Country(code="ZZ", name="Paystub", currency=Currency("ZZD", "Z$", 2), tax_system=system), test_only=True
    )
    case.addCleanup(unregister_country, "ZZ")


def _run(case: unittest.TestCase, system: PaystubSystem, *, salary: float = 120000.0):
    """A Paystub resident with a job and a ZZD bank, run 2026-2027 in a USD-reporting model."""
    _register(case, system)
    model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=stub_config())
    person = Person(Family(model), "Zed", 40, 65, Spending(model, base_annual=30000), country="ZZ")
    job = Job(person, company="Paystub Works", salary=Salary(model, base_annual=salary))
    bank = BankAccount(person, company="Paystub Bank", balance=20000, interest_pct=0.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()
    return model, person, job, bank


def _entries(model, **where):
    frame = model.ledger.to_frame()
    for column, value in where.items():
        frame = frame[frame[column] == value]
    return frame


class TestStubPayroll(unittest.TestCase):
    def test_payroll_and_withholding_come_from_the_work_and_residence_system(self):
        model, _, job, _ = _run(self, PaystubSystem(withholding_pct=8.0))
        self.assertEqual((job.currency, job.jurisdiction.country), ("ZZD", "ZZ"))
        pension = _entries(model, sink="ZZ: pension fund", year=2026)
        # 10,000 ZZD a month: the 40,000 maximum is reached in April, so January to April pay 500 each.
        self.assertEqual(sorted(pension.month), [1, 2, 3, 4])
        self.assertAlmostEqual(pension.amount.sum(), PENSION_MAX * PENSION_PCT / 100, places=6)
        self.assertEqual(set(pension.currency), {"ZZD"})
        withheld = _entries(model, sink="ZZ: revenue", year=2026)
        withheld = withheld[withheld.cause.str.contains("income_tax")]
        self.assertAlmostEqual(withheld.amount.sum(), 120000 * 0.08, places=6)
        # Nothing goes to the IRS, and the U.S. taxes nobody here.
        self.assertFalse(model.ledger.to_frame().sink.fillna("").str.startswith("IRS").any())
        self.assertEqual(len(model.tax_returns), 0)

    def test_the_payroll_maximum_is_checked_per_system(self):
        system = PaystubSystem(withholding_pct=8.0)
        model, person, _, _ = _run(self, system)
        self.assertEqual(check_model(model, only=["payroll_maximums"]), [])
        system.paid[(2026, person.unique_id)]["pension"] += 10.0
        found = check_model(model, only=["payroll_maximums"])
        self.assertEqual(
            [(v.year, v.invariant, v.person_id) for v in found], [(2026, "payroll_maximums", person.unique_id)]
        )
        self.assertIn("pension contribution 2,010.00 on wages 40,000.00; expected 2,000.00", found[0].message)


class TestStubBalances(unittest.TestCase):
    def test_a_balance_due_settles_in_march_in_zzd(self):
        model, person, _, _ = _run(self, PaystubSystem(withholding_pct=8.0))
        due, refund = f"TaxDue:{person.unique_id}:ZZ", f"TaxRefund:{person.unique_id}:ZZ"
        self.assertEqual(PaystubSystem(withholding_pct=0).balance_labels(person), (due, refund))
        accrued = _entries(model, from_account=due)
        self.assertEqual(set(zip(accrued.year, accrued.month, strict=True)), {(2026, 12), (2027, 12)})
        self.assertAlmostEqual(accrued[accrued.year == 2026].amount.sum(), 120000 * 0.02, places=2)
        paid = _entries(model, to_account=due, kind="tax")
        self.assertEqual(list(zip(paid.year, paid.month, paid.cause, strict=True)), [(2027, 3, "2026 balance due")])
        self.assertAlmostEqual(paid.amount.sum(), 2400.0, places=2)
        self.assertEqual(model.ledger.currency_of(due), "ZZD")
        self.assertEqual(set(paid.currency), {"ZZD"})
        # 2027's balance is still owed at the end of the run: a ZZD liability on the balance sheet.
        self.assertAlmostEqual(person.tax_balances[due], 2400.0, places=2)
        self.assertEqual((person.taxes_owed, person.tax_refund_due), (0.0, 0.0))
        sheet = household_balance_sheet(model, by_currency=True)
        self.assertAlmostEqual(sheet["ZZD"].lines[due], -2400.0, places=2)
        self.assertNotIn(due, sheet["USD"].lines if "USD" in sheet else {})
        self.assertNotIn(f"TaxDue:{person.unique_id}", model.ledger.to_frame().to_account.fillna("").tolist())

    def test_a_refund_arrives_in_march_in_zzd(self):
        model, person, _, bank = _run(self, PaystubSystem(withholding_pct=15.0))
        refund = f"TaxRefund:{person.unique_id}:ZZ"
        # December accrues the overpayment as a negative tax line from the receivable, as U.S. refunds are.
        accrued = _entries(model, from_account=refund, year=2026, month=12)
        self.assertAlmostEqual(accrued.amount.sum(), -120000 * 0.05, places=2)
        received = _entries(model, from_account=refund, kind="tax")
        received = received[received.amount > 0]
        self.assertEqual(list(zip(received.year, received.month, strict=True)), [(2027, 3)])
        self.assertEqual(list(received.to_account), [f"BankAccount:{bank.unique_id}"])
        self.assertAlmostEqual(received.amount.sum(), 6000.0, places=2)
        self.assertEqual(set(received.currency), {"ZZD"})

    def test_instalments_are_paid_to_the_system_in_its_month(self):
        model, person, _, _ = _run(self, PaystubSystem(withholding_pct=0.0, instalment=3000.0))
        paid = _entries(model, sink="ZZ: revenue", cause="2026 ZZ instalment")
        self.assertEqual(list(zip(paid.year, paid.month, strict=True)), [(2026, 6)])
        self.assertAlmostEqual(paid.amount.sum(), 3000.0, places=6)
        # The year's 12,000 tax less the instalment is due in March.
        due = _entries(model, to_account=f"TaxDue:{person.unique_id}:ZZ", kind="tax")
        self.assertAlmostEqual(due.amount.sum(), 9000.0, places=2)
        self.assertEqual(set(due.month), {3})


class TestUSUnchanged(unittest.TestCase):
    def test_fica_items_name_their_programs(self):
        model = LifeModel(start_year=2026, end_year=2026)
        person = Person(Family(model), "Alex", 40, 65, Spending(model, base_annual=30000), state="TX")
        job = Job(
            person,
            company="Co",
            salary=Salary(model, base_annual=120000),
            payroll=PayrollDeductions(withholding="w4_default"),
        )
        items = US_TAX_SYSTEM.payroll(job, Pay(10000.0, 0.0, 10000.0, 0.0))
        self.assertEqual([(i.name, i.program, i.system) for i in items], [
            ("social_security", "social_security", "US"), ("medicare", "medicare", "US")
        ])  # fmt: skip
        self.assertAlmostEqual(items[0].employee, 620.0)
        withheld = US_TAX_SYSTEM.withholding(job, Pay(10000.0, 0.0, 10000.0, 0.0))
        self.assertEqual((withheld.national.name, withheld.regional.name), ("federal_income_tax", "state_income_tax"))
        self.assertFalse(
            US_TAX_SYSTEM.withholds_from(Job(person, company="Other", salary=Salary(model, base_annual=1000)))
        )

    def test_a_us_household_keeps_its_labels_and_april(self):
        model = LifeModel(start_year=2025, end_year=2026, checks="strict")
        person = Person(Family(model), "Alex", 40, 65, Spending(model, base_annual=30000), state="TX")
        BankAccount(person, company="Bank", balance=20000, interest_pct=0.0)
        Job(
            person,
            company="Co",
            salary=Salary(model, base_annual=96000, bonus_pct=10),
            payroll=PayrollDeductions(withholding="w4_default"),
        )
        model.run()
        frame = model.ledger.to_frame()
        labels = set(frame.from_account.dropna()) | set(frame.to_account.dropna())
        self.assertFalse([label for label in labels if label.startswith("Tax") and label.count(":") > 1])
        own = {f"TaxDue:{person.unique_id}", f"TaxRefund:{person.unique_id}"}
        settled = frame[(frame.kind == "tax") & (frame.to_account.isin(own) | frame.from_account.isin(own))]
        self.assertEqual(set(settled[settled.cause.str.contains("2025 balance due|2025 tax refund")].month), {4})
        self.assertEqual(person.tax_balances, {})
        self.assertEqual(US_TAX_SYSTEM.balance_labels(person), tuple(sorted(own)))
        # The old invariant name still selects the payroll check.
        self.assertEqual(check_model(model, only=["fica_wage_base"]), [])


if __name__ == "__main__":
    unittest.main()
