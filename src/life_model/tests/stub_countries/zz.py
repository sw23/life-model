# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test pack: the stub country **ZZ** (currency ZZD) and its tax system (Plan 37.6; Plan 38.7 extends it).

The tax, per person (individual returns), on the income booked each month, converted into ZZD at that month's rate:

* in a month the person lives in ZZ, :data:`ZZ_RESIDENT_PCT` (10%) of every entry's taxable amount;
* in a month they do not, :data:`ZZ_NONRESIDENT_PCT` (15%) of the ``PENSION`` and ``PRETAX_DISTRIBUTION`` income
  sourced in ZZ (:data:`ZZ_NONRESIDENT_TYPES`): a final tax, reported to the next system as foreign tax paid
  (``TaxResult.foreign_tax_paid_out[("general", "ZZ")]``). Other non-resident income is not taxed.

The tax year is the calendar year and settles in March (:data:`ZZ_CALENDAR`). By default the year's tax is accrued
in December to ``TaxDue:<id>:ZZ`` (in ZZD) and paid in March of the next year
(``ZZTaxSystem(settles_next_year=False)`` pays it with December's bills instead). Nothing is withheld during the
year: the final tax on a non-resident's pension is levied with the year's settlement, not from each payment. ZZ
takes nothing from pay (no payroll, no withholding) and has no instalments.

``register_zz(case)`` registers the country for one test; ``zz_country(system)`` is its registry entry.
"""

import unittest
from dataclasses import dataclass, field

from ...countries import Country, register_country, unregister_country
from ...currency import Currency
from ...ledger import FlowKind
from ...people.payment_unit import BillLine
from ...tax.income import IncomeType
from ...tax_system import (
    NONRESIDENT,
    RESIDENT,
    FilingUnit,
    TaxCalendar,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
    WithheldTax,
    YearEndSettlement,
)
from ._common import booked, resident_months, segments
from .accounts import ZZ_ACCOUNT_KINDS, stub_fragment

__all__ = [
    "FOREIGN_TAX_CATEGORY",
    "ZZ_CALENDAR",
    "ZZ_CURRENCY",
    "ZZ_NONRESIDENT_PCT",
    "ZZ_NONRESIDENT_TYPES",
    "ZZ_RESIDENT_PCT",
    "ZZReturn",
    "ZZTaxSystem",
    "register_zz",
    "zz_country",
]

ZZ_CURRENCY = Currency("ZZD", "Z$", 2)
#: The flat tax on residents' income, percent.
ZZ_RESIDENT_PCT = 10.0
#: The final tax on the ZZ-source income of non-residents, percent, and the income types it applies to.
ZZ_NONRESIDENT_PCT = 15.0
ZZ_NONRESIDENT_TYPES = frozenset({IncomeType.PENSION, IncomeType.PRETAX_DISTRIBUTION})
#: The foreign-tax category ZZ reports its non-resident tax in.
FOREIGN_TAX_CATEGORY = "general"
#: December year-end, settlement on March 31.
ZZ_CALENDAR = TaxCalendar(tax_year_end_month=12, settlement_month=3, settlement_day=31)


@dataclass(frozen=True)
class ZZReturn:
    """One person's ZZ return (``TaxResult.detail``), in ZZD."""

    #: Income booked in the months the person lived in ZZ, and the 10% tax on it.
    resident_income: float = 0.0
    resident_tax: float = 0.0
    #: ZZ-source pension and pre-tax income booked while not living in ZZ, and the 15% final tax on it.
    nonresident_income: float = 0.0
    nonresident_tax: float = 0.0


@dataclass(eq=False)
class ZZTaxSystem(TaxSystemDefaults):
    """ZZ's tax system (see the module docstring).

    ``settles_next_year`` (default True) accrues the year's tax in December and pays it in March; False pays it
    with December's bills. ``log``, when given, gets ``("ZZ", "settle", year, person id)`` for each settlement,
    so a test can see the order the coordinator runs the systems in. ``settled`` keeps each settlement's
    ``(year, person id) -> (TaxResult, TaxInputs)``.
    """

    settles_next_year: bool = True
    log: "list | None" = None
    settled: dict = field(default_factory=dict)

    country = "ZZ"
    currency = "ZZD"
    calendar = ZZ_CALENDAR

    # -- who and how --------------------------------------------------------------------------------

    def connections(self, person, year):
        """Resident in the months the person lives in ZZ, non-resident (taxed on ZZ-source income) otherwise."""
        months = resident_months(person, year, self.country)
        return segments([RESIDENT if m in months else NONRESIDENT for m in range(1, 13)])

    def filing_units(self, people, year, household):
        return [FilingUnit(self.country, year, (person,), "individual") for person in people]

    def figures(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> ZZReturn:
        (member,) = unit.members
        months = resident_months(member, year, self.country)
        resident = nonresident = 0.0
        for item in booked(member, unit, inputs, self.currency):
            if item.month in months:
                resident += item.amount
            elif item.entry.source_country == self.country and item.entry.income_type in ZZ_NONRESIDENT_TYPES:
                nonresident += item.amount
        return ZZReturn(
            resident_income=resident,
            resident_tax=resident * ZZ_RESIDENT_PCT / 100,
            nonresident_income=nonresident,
            nonresident_tax=nonresident * ZZ_NONRESIDENT_PCT / 100,
        )

    def compute(self, unit, year, inputs):
        (member,) = unit.members
        figures = self.figures(unit, year, inputs)
        total = figures.resident_tax + figures.nonresident_tax
        paid_out = {(FOREIGN_TAX_CATEGORY, self.country): figures.nonresident_tax} if figures.nonresident_tax else {}
        months = resident_months(member, year, self.country)
        rate = ZZ_RESIDENT_PCT if member.model.month in months else ZZ_NONRESIDENT_PCT
        return TaxResult(
            self.country,
            year,
            self.currency,
            income_tax_national=total,
            total=total,
            balance_due=total,
            marginal_rate=rate,
            by_member={member.unique_id: total},
            foreign_tax_paid_out=paid_out,
            detail=figures,
        )

    # -- the year end ---------------------------------------------------------------------------------

    def pays_during_year(self, unit, year):
        return self.settles_next_year

    def settle(self, unit, year, inputs, *, paid_as_you_go):
        (member,) = unit.members
        result = self.compute(unit, year, inputs)
        self.settled[(year, member.unique_id)] = (result, inputs)
        if self.log is not None:
            self.log.append((self.country, "settle", year, member.unique_id))
        line = BillLine(result.total, FlowKind.TAX, member, f"{year} ZZ income tax", sink="ZZ: revenue")
        return YearEndSettlement(self.currency, result.total, [line], result=result)

    # -- pay ------------------------------------------------------------------------------------------

    def withholds_from(self, job):
        return False

    def payroll(self, job, pay):
        return []

    def withholding(self, job, pay):
        return WithheldTax()

    def instalments(self, unit, year, month):
        return []

    def treatment(self, kind, person, year):
        return None

    def capital_gain(self, disposition, person):
        return None


def zz_country(system: "ZZTaxSystem | None" = None) -> Country:
    """ZZ's registry entry, with ``system`` (or a fresh :class:`ZZTaxSystem`)."""
    return Country(
        code="ZZ",
        name="Zedland",
        currency=ZZ_CURRENCY,
        tax_system=system or ZZTaxSystem(),
        account_kinds=ZZ_ACCOUNT_KINDS,
    )


def register_zz(case: unittest.TestCase, *, system: "ZZTaxSystem | None" = None, fragment: bool = False) -> Country:
    """Register ZZ until ``case`` cleans up; with ``fragment``, its spec fragment too (its registered account kinds,
    :func:`~.accounts.stub_fragment`)."""
    country = register_country(zz_country(system), test_only=True)
    case.addCleanup(unregister_country, "ZZ")
    if fragment:
        from ...spec import fragments

        fragments.register_fragment(stub_fragment("ZZ"), test_only=True)
        case.addCleanup(fragments.unregister_fragment, "ZZ")
    return country
