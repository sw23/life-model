# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test pack: the stub country **ZY** (currency ZYD) and its tax system (Plan 37.6; Plan 38.7 extends it).

The tax, per person (individual returns), on the income booked in the months the person lives in ZY (worldwide
income), converted into ZYD at each entry's own month's rate: the brackets :data:`ZY_BRACKETS`, 10% up to 10,000
ZYD and 30% above. ZY does not tax non-residents.

**The foreign tax credit (one category).** The foreign tax earlier systems levied on the income
(``TaxInputs.foreign_tax``, already in ZYD) is credited up to the ZY tax on the same income: the ZY tax on the
whole income less the ZY tax without the foreign-source part (entries whose ``source_country`` is neither ZY nor
unknown), so foreign income is taxed as the top slice. ::

    tax    = brackets(income)
    limit  = tax - brackets(income - foreign income)
    credit = min(foreign tax, limit)
    total  = tax - credit

The tax year is the calendar year and settles in May (:data:`ZY_CALENDAR`): by default the year's balance is
accrued in December to ``TaxDue:<id>:ZY`` (in ZYD) and paid in May of the next year. ZY takes nothing from pay and
has no instalments.

**The ZY pension** (Plan 38.3), :data:`ZY_PENSION` (``"zy_pension"``), is a residence pension like OAS: from age
65, with :attr:`ZYResidencePension.minimum_years` (10) of residence after age 18, it pays 1/40 of
:data:`ZY_PENSION_FULL_ANNUAL` (12,000 ZYD a year) for each whole year of ZY residence after 18 counted through the
claim month (at most 40), monthly, in ZYD. The record is a :class:`~life_model.public_pension.ResidenceRecord` from
the residence timeline (``prior_years`` holds residence before the run).

**Country hooks** (Plan 38.4): ZY has no public health model and no mortality table (the validator warns
``no_public_health_model`` and ``no_mortality_table``). Its property rules (:class:`ZYPropertyRules`) levy a
:data:`ZY_TRANSFER_TAX_PCT` (2%) transfer tax on a purchase, paid at closing, and a :data:`ZY_PROBATE_PCT` (1.5%)
probate fee on the part of an estate in ZY. ZY's death rules step every brokerage account's basis up to its value
(a stand-in for a deemed disposition), and ZY levies no estate tax. With a ``log``, the tax system records
``("ZY", "on_death" | "basis_at_death" | "estate_tax", ...)`` and the property rules ``("ZY", "probate", value)``,
so a test can see the order the death hooks run in.

``register_zy(case)`` registers the country for one test; ``zy_country(system)`` is its registry entry.
"""

import math
import unittest
from dataclasses import dataclass, field

from ...countries import Country, register_country, unregister_country
from ...currency import Currency
from ...death import Charge
from ...ledger import FlowKind
from ...people.payment_unit import BillLine
from ...property_rules import PropertyRulesDefaults
from ...public_pension import PublicPensionDefaults, ResidenceRecord
from ...tax.brackets import apply_brackets
from ...tax_system import (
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
from .accounts import ZY_ACCOUNT_KINDS, stub_fragment

__all__ = [
    "ZY_BRACKETS",
    "ZY_CALENDAR",
    "ZY_CURRENCY",
    "ZY_PENSION",
    "ZY_PENSION_FULL_ANNUAL",
    "ZY_PENSION_FULL_YEARS",
    "ZY_PROBATE_PCT",
    "ZY_TRANSFER_TAX_PCT",
    "ZYPropertyRules",
    "ZYResidencePension",
    "ZYReturn",
    "ZYTaxSystem",
    "register_zy",
    "zy_country",
]

ZY_CURRENCY = Currency("ZYD", "Y$", 2)
#: ``(lower, upper, rate percent)`` in ZYD: 10% up to 10,000 and 30% above.
ZY_BRACKETS = ((0.0, 10000.0, 10.0), (10000.0, math.inf, 30.0))
#: December year-end, settlement on May 31.
ZY_CALENDAR = TaxCalendar(tax_year_end_month=12, settlement_month=5, settlement_day=31)
#: The ZY pension's full yearly benefit (ZYD) and the years of residence after 18 that earn it in full.
ZY_PENSION_FULL_ANNUAL = 12000.0
ZY_PENSION_FULL_YEARS = 40


class ZYResidencePension(PublicPensionDefaults):
    """The ZY pension (see the module docstring): 1/40 of the full amount per year of ZY residence after 18."""

    program = "zy_pension"
    country = "ZY"
    currency = "ZYD"
    name = "ZY pension"
    minimum_years = 10.0
    earliest_claim_age = 65.0
    latest_claim_age = 70.0

    def new_record(self, person) -> ResidenceRecord:
        return ResidenceRecord(self.program, self.country, person, from_age=18)

    def benefit(self, claim) -> float:
        years = min(ZY_PENSION_FULL_YEARS, math.floor(self.record_for(claim.person).years(claim.claim_period)))
        return ZY_PENSION_FULL_ANNUAL * years / ZY_PENSION_FULL_YEARS / 12


#: ZY's one public pension program.
ZY_PENSION = ZYResidencePension()


def zy_tax(income: float) -> float:
    """The bracket tax on ``income`` ZYD (nothing below zero)."""
    return apply_brackets(max(0.0, income), [list(row) for row in ZY_BRACKETS])


@dataclass(frozen=True)
class ZYReturn:
    """One person's ZY return (``TaxResult.detail``), in ZYD."""

    income: float = 0.0
    #: The part of ``income`` sourced outside ZY.
    foreign_income: float = 0.0
    #: The bracket tax on ``income``, before the credit.
    tax: float = 0.0
    #: The foreign tax available (every category together) and the credit's limit and amount.
    foreign_tax: float = 0.0
    credit_limit: float = 0.0
    credit: float = 0.0


@dataclass(eq=False)
class ZYTaxSystem(TaxSystemDefaults):
    """ZY's tax system (see the module docstring).

    ``settles_next_year``, ``log``, ``settled`` and ``moves`` are as for :class:`~.zz.ZZTaxSystem`.
    """

    settles_next_year: bool = True
    log: "list | None" = None
    settled: dict = field(default_factory=dict)
    moves: list = field(default_factory=list)

    country = "ZY"
    currency = "ZYD"
    calendar = ZY_CALENDAR

    def connections(self, person, year):
        """Resident in the months the person lives in ZY; not connected otherwise."""
        months = resident_months(person, year, self.country)
        return segments([RESIDENT if m in months else None for m in range(1, 13)])

    def filing_units(self, people, year, household):
        return [FilingUnit(self.country, year, (person,), "individual") for person in people]

    def figures(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> ZYReturn:
        (member,) = unit.members
        months = resident_months(member, year, self.country)
        income = foreign = 0.0
        for item in booked(member, unit, inputs, self.currency):
            if item.month not in months:
                continue
            income += item.amount
            if item.entry.source_country not in (None, self.country):
                foreign += item.amount
        tax = zy_tax(income)
        limit = tax - zy_tax(income - foreign)
        foreign_tax = sum(inputs.foreign_tax.values())
        return ZYReturn(
            income=income,
            foreign_income=foreign,
            tax=tax,
            foreign_tax=foreign_tax,
            credit_limit=limit,
            credit=min(foreign_tax, max(0.0, limit)),
        )

    def compute(self, unit, year, inputs):
        (member,) = unit.members
        figures = self.figures(unit, year, inputs)
        total = figures.tax - figures.credit
        rate = next(rate for low, high, rate in ZY_BRACKETS if figures.income < high)
        return TaxResult(
            self.country,
            year,
            self.currency,
            income_tax_national=figures.tax,
            foreign_tax_credit=figures.credit,
            total=total,
            balance_due=total,
            marginal_rate=rate,
            by_member={member.unique_id: total},
            detail=figures,
        )

    def pays_during_year(self, unit, year):
        return self.settles_next_year

    def settle(self, unit, year, inputs, *, paid_as_you_go):
        (member,) = unit.members
        result = self.compute(unit, year, inputs)
        self.settled[(year, member.unique_id)] = (result, inputs)
        if self.log is not None:
            self.log.append((self.country, "settle", year, member.unique_id))
        line = BillLine(result.total, FlowKind.TAX, member, f"{year} ZY income tax", sink="ZY: revenue")
        return YearEndSettlement(self.currency, result.total, [line], result=result)

    def withholds_from(self, job):
        return False

    def payroll(self, job, pay):
        return []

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

    # -- death ----------------------------------------------------------------------------------------

    def on_death(self, person, month):
        if self.log is not None:
            self.log.append((self.country, "on_death", person.unique_id, month))

    def basis_at_death(self, asset, *, share=1.0):
        from ...account.brokerage import BrokerageAccount

        if not isinstance(asset, BrokerageAccount):
            return None
        if self.log is not None:
            self.log.append((self.country, "basis_at_death", asset.company, share))
        return share

    def estate_tax(self, estate):
        if self.log is not None:
            self.log.append((self.country, "estate_tax", estate.decedent.unique_id, estate.gross_value))


#: ZY's transfer tax at closing and its probate fee, percent (of the price, and of the estate in ZY).
ZY_TRANSFER_TAX_PCT = 2.0
ZY_PROBATE_PCT = 1.5


@dataclass(eq=False)
class ZYPropertyRules(PropertyRulesDefaults):
    """ZY's property rules (see the module docstring): no mortgage insurance, a 2% transfer tax and 1.5% probate."""

    log: "list | None" = None

    country = "ZY"
    currency = "ZYD"

    def transfer_tax(self, home, price):
        return Charge(price * ZY_TRANSFER_TAX_PCT / 100, self.currency, "ZY: land transfer tax", "ZY transfer tax")

    def probate(self, estate_in_country):
        if self.log is not None:
            self.log.append((self.country, "probate", estate_in_country.value))
        fee = estate_in_country.value * ZY_PROBATE_PCT / 100
        return Charge(fee, self.currency, "ZY: probate court", "ZY probate fee") if fee > 0 else None


def zy_country(system: "ZYTaxSystem | None" = None, property_rules: "ZYPropertyRules | None" = None) -> Country:
    """ZY's registry entry, with ``system`` (or a fresh :class:`ZYTaxSystem`) and ``property_rules`` (or fresh
    :class:`ZYPropertyRules`)."""
    return Country(
        code="ZY",
        name="Whyland",
        currency=ZY_CURRENCY,
        tax_system=system or ZYTaxSystem(),
        account_kinds=ZY_ACCOUNT_KINDS,
        public_pensions=(ZY_PENSION,),
        property_rules=property_rules or ZYPropertyRules(),
    )


def register_zy(
    case: unittest.TestCase,
    *,
    system: "ZYTaxSystem | None" = None,
    fragment: bool = False,
    property_rules: "ZYPropertyRules | None" = None,
) -> Country:
    """Register ZY until ``case`` cleans up; with ``fragment``, its spec fragment too (its registered account kinds,
    :func:`~.accounts.stub_fragment`)."""
    country = register_country(zy_country(system, property_rules), test_only=True)
    case.addCleanup(unregister_country, "ZY")
    if fragment:
        from ...spec import fragments

        fragments.register_fragment(stub_fragment("ZY"), test_only=True)
        case.addCleanup(fragments.unregister_fragment, "ZY")
    return country
