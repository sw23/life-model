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
withholds no income tax and has no instalments.

**The ZZ pension** (Plan 38.3), :data:`ZZ_PENSION` (``"zz_pension"``), is a coverage pension: every ZZ job's pay is
covered. A job with a withholding policy pays a :data:`ZZ_PENSION_CONTRIBUTION_PCT` (5%) contribution, a payroll
item naming the program; without one nothing is taken from pay, and the coverage comes from ZZ's covered-wage rule
(``ZZTaxSystem.covered_programs``). The benefit, from age 60 to 70 with a year of coverage, is
:data:`ZZ_PENSION_PCT` (1%) of the covered earnings for each year of coverage, a year (``1% x total covered
earnings / 12`` a month), in ZZD.

**Health and mortality** (Plan 38.4): :data:`ZZ_HEALTH_SYSTEM` covers every resident of ZZ, at every age, for a flat
:data:`ZZ_HEALTH_PREMIUM` (1,200 ZZD) a year, charged under ``zz_health_premium``; it has no out-of-pocket curve and no
long-term-care program. :data:`ZZ_MORTALITY_TABLE` is a stub table: ``q`` is :data:`ZZ_MORTALITY_Q` (1%) for men and
half that for women below age 80, and 1.0 from 80 (a resident of 80 dies in the first month). ZZ has no property rules.

``register_zz(case)`` registers the country for one test; ``zz_country(system)`` is its registry entry.
"""

import unittest
from dataclasses import dataclass, field

from ...countries import Country, register_country, unregister_country
from ...currency import Currency
from ...health_system import Coverage, HealthSystemDefaults
from ...ledger import FlowKind
from ...mortality_table import PeriodLifeTable
from ...people.payment_unit import BillLine
from ...public_pension import PublicPensionDefaults
from ...tax.income import IncomeType
from ...tax_system import (
    NONRESIDENT,
    RESIDENT,
    FilingUnit,
    PayrollItem,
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
    "ZZ_HEALTH_PREMIUM",
    "ZZ_HEALTH_SYSTEM",
    "ZZ_MORTALITY_Q",
    "ZZ_MORTALITY_TABLE",
    "ZZ_NONRESIDENT_PCT",
    "ZZ_NONRESIDENT_TYPES",
    "ZZ_PENSION",
    "ZZ_PENSION_CONTRIBUTION_PCT",
    "ZZ_PENSION_PCT",
    "ZZ_RESIDENT_PCT",
    "ZZCoveragePension",
    "ZZHealthSystem",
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
#: The ZZ pension: the yearly benefit per year of coverage (percent of the covered earnings), and the contribution
#: taken from the pay of a job with a withholding policy (percent of payroll wages).
ZZ_PENSION_PCT = 1.0
ZZ_PENSION_CONTRIBUTION_PCT = 5.0


class ZZCoveragePension(PublicPensionDefaults):
    """The ZZ pension (see the module docstring): a :class:`~life_model.public_pension.CoverageRecord` of ZZ
    covered earnings, paying 1% of them a year per year of coverage."""

    program = "zz_pension"
    country = "ZZ"
    currency = "ZZD"
    name = "ZZ pension"
    minimum_years = 1.0
    earliest_claim_age = 60.0
    latest_claim_age = 70.0

    def benefit(self, claim) -> float:
        record = self.record_for(claim.person)
        return record.total() * ZZ_PENSION_PCT / 100 / 12


#: ZZ's one public pension program.
ZZ_PENSION = ZZCoveragePension()

#: ZZ's flat yearly public health premium (ZZD), and its coverage.
ZZ_HEALTH_PREMIUM = 1200.0
ZZ_COVERAGE = Coverage("ZZ", "zz_health", "zz_health_premium")


class ZZHealthSystem(HealthSystemDefaults):
    """ZZ's public health system: every resident is covered, for a flat :data:`ZZ_HEALTH_PREMIUM` a year."""

    country = "ZZ"
    currency = "ZZD"

    def coverage(self, person, year, month):
        return ZZ_COVERAGE if person.residence_at(year, month).country == self.country else None

    def annual_premium(self, person, year):
        return ZZ_HEALTH_PREMIUM


#: ZZ's health system.
ZZ_HEALTH_SYSTEM = ZZHealthSystem()

#: The ZZ table's male ``q`` below age 80 (women: half), and the age from which ``q`` is 1.0.
ZZ_MORTALITY_Q = 0.01
ZZ_MORTALITY_TABLE = PeriodLifeTable(
    "ZZ stub table",
    [[age, ZZ_MORTALITY_Q, ZZ_MORTALITY_Q / 2] if age < 80 else [age, 1.0, 1.0] for age in range(81)],
)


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
    ``(year, person id) -> (TaxResult, TaxInputs)``. ``moves`` records each ``on_emigrate`` / ``on_immigrate`` call
    as ``(hook, (year, month), person id)`` (``log`` gets ``("ZZ", hook, (year, month), person id)``).
    """

    settles_next_year: bool = True
    log: "list | None" = None
    settled: dict = field(default_factory=dict)
    moves: list = field(default_factory=list)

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
        """A job with a withholding policy pays the ZZ pension contribution."""
        return job.withholding is not None

    def payroll(self, job, pay):
        """The ZZ pension contribution on the payment's payroll wages."""
        contribution = pay.payroll_wages * ZZ_PENSION_CONTRIBUTION_PCT / 100
        return [
            PayrollItem(
                "pension",
                contribution,
                program=ZZ_PENSION.program,
                system=self.country,
                sink="ZZ: pension fund",
                description="ZZ pension contribution withheld",
                wages=pay.payroll_wages,
            )
        ]

    def covered_programs(self, job):
        """Every ZZ job is covered by the ZZ pension (the rule for pay that carries no contribution item)."""
        return (ZZ_PENSION.program,)

    def withholding(self, job, pay):
        return WithheldTax()

    def instalments(self, unit, year, month):
        return []

    # -- moves (Plan 38.5; the departure and arrival rules are Plan 40A's, so these only record the call) ---------

    def on_emigrate(self, person, month):
        self._record_move("emigrate", person, month)

    def on_immigrate(self, person, month):
        self._record_move("immigrate", person, month)

    def _record_move(self, hook, person, month):
        self.moves.append((hook, tuple(month), person.unique_id))
        if self.log is not None:
            self.log.append((self.country, hook, tuple(month), person.unique_id))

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
        public_pensions=(ZZ_PENSION,),
        health_system=ZZ_HEALTH_SYSTEM,
        mortality_table=ZZ_MORTALITY_TABLE,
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
