# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test pack: the stub country **ZZ** (currency ZZD) and its tax system.

The tax, per person (individual returns), on the income booked each month, converted into ZZD at that month's rate:

* in a month the person lives in ZZ, :data:`ZZ_RESIDENT_PCT` (10%) of every entry's taxable amount, less the year's
  contributions to the ZZ kinds ZZ deducts (``zz_rsp``, :mod:`.treatments`);
* in a month they do not, :data:`ZZ_NONRESIDENT_PCT` (15%) of the ``PENSION`` and ``PRETAX_DISTRIBUTION`` income
  sourced in ZZ (:data:`ZZ_NONRESIDENT_TYPES`): a final tax, reported to the next system as foreign tax paid
  (``TaxResult.foreign_tax_paid_out[("general", "ZZ")]``). Other non-resident income is not taxed;
* on top, the ``zz_rsp`` penalty, 10% of a withdrawal's taxable part before 60 (the treatment's ``penalty``),
  reported as ``other_taxes``.

The tax year is the calendar year and settles in March (:data:`ZZ_CALENDAR`). By default the year's tax is accrued
in December to ``TaxDue:<id>:ZZ`` (in ZZD) and paid in March of the next year
(``ZZTaxSystem(settles_next_year=False)`` pays it with December's bills instead). ZZ withholds no income tax from
pay and has no instalments. **Withholding at payment**: a withdrawal from a ``zz_rsp`` or ``zz_rif`` by someone not
living in ZZ that month has the 15% non-resident tax withheld (``withdrawal_withholding``), credited on the return,
so the final tax leaves nothing due.

**The ZZ pension**, :data:`ZZ_PENSION` (``"zz_pension"``), is a coverage pension: every ZZ job's pay is covered. A
job with a withholding policy pays a :data:`ZZ_PENSION_CONTRIBUTION_PCT` (5%) contribution, a payroll item naming
the program; without one nothing is taken from pay, and the coverage comes from ZZ's covered-wage rule
(``ZZTaxSystem.covered_programs``). The benefit, from age 60 to 70 with a year of coverage, is :data:`ZZ_PENSION_PCT`
(1%) of the covered earnings for each year of coverage, a year (``1% x total covered earnings / 12`` a month), in
ZZD. With ``payroll_maximum`` (wages, ZZD) each employer takes the contribution only on the first
``payroll_maximum`` of a year's wages; a person whose employers together took more than 5% of ``payroll_maximum``
gets the excess back on the return (``credits_refundable``, out of the balance due).

**Basis.** ZZ figures gains on the engine's lots. With ``steps_up_on_arrival``, a person who becomes resident gets
each brokerage lot's ZZ basis set to its value that month (ZZ's own lot record, ``keeps_basis``), so a later sale's
ZZ gain is the gain since the arrival; the engine's lots, and the other systems, keep their basis.

**Health and mortality**: :data:`ZZ_HEALTH_SYSTEM` covers every resident of ZZ, at every age, for a flat
:data:`ZZ_HEALTH_PREMIUM` (1,200 ZZD) a year, charged under ``zz_health_premium``; it has no out-of-pocket curve and no
long-term-care program. :data:`ZZ_MORTALITY_TABLE` is a stub table: ``q`` is :data:`ZZ_MORTALITY_Q` (1%) for men and
half that for women below age 80, and 1.0 from 80 (a resident of 80 dies in the first month). ZZ has no property rules.

``register_zz(case)`` registers the country for one test; ``zz_country(system)`` is its registry entry;
:func:`full_zz_system` is the system with every optional rule on (the two-country exit test's).
"""

import unittest
from dataclasses import dataclass, field

from ...account.rules import find_kind
from ...countries import Country, register_country, unregister_country
from ...currency import Currency
from ...health_system import Coverage, HealthSystemDefaults
from ...ledger import FlowKind
from ...mortality_table import PeriodLifeTable
from ...people.country_profile import CountryProfile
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
from ._common import booked, deductible_contributions, money_lines, resident_months, segments
from .accounts import ZZ_ACCOUNT_KINDS, stub_fragment
from .treatments import zz_treatment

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
    "ZZ_PAYROLL_MAXIMUM",
    "ZZ_PENSION",
    "ZZ_PENSION_CONTRIBUTION_PCT",
    "ZZ_PENSION_PCT",
    "ZZ_RESIDENT_PCT",
    "ZZCoveragePension",
    "ZZHealthSystem",
    "ZZProfile",
    "ZZReturn",
    "ZZTaxSystem",
    "full_zz_system",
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
#: The full pack's yearly wage maximum for the pension contribution, ZZD (per employer; refunded across employers).
ZZ_PAYROLL_MAXIMUM = 40_000.0
#: The ZZ kinds whose withdrawals by a non-resident have the non-resident tax withheld.
_WITHHELD_KINDS = frozenset({"zz_rsp", "zz_rif"})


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


class ZZProfile(CountryProfile):
    """A person's ZZ state: what ZZ withheld from their withdrawals and took as pension contributions, by year
    (ZZD)."""

    def __init__(self, person, country):
        super().__init__(person, country)
        #: Non-resident tax withheld from withdrawals, by year.
        self.withheld: dict[int, float] = {}
        #: Pension contributions taken from pay, by year (every employer together).
        self.contributions: dict[int, float] = {}


@dataclass(frozen=True)
class ZZReturn:
    """One person's ZZ return (``TaxResult.detail``), in ZZD."""

    #: Income booked in the months the person lived in ZZ, the deductible contributions and the 10% tax.
    resident_income: float = 0.0
    resident_tax: float = 0.0
    #: ZZ-source pension and pre-tax income booked while not living in ZZ, and the 15% final tax on it.
    nonresident_income: float = 0.0
    nonresident_tax: float = 0.0
    deduction: float = 0.0
    #: The ``zz_rsp`` early-withdrawal penalty.
    penalty: float = 0.0
    #: Tax withheld from withdrawals, and the pension contributions refunded (beyond the yearly maximum).
    withheld: float = 0.0
    payroll_refund: float = 0.0
    #: How far ZZ's own lot basis moved the year's resident gains from the engine's.
    gain_adjustment: float = 0.0

    def explain_lines(self) -> list[str]:
        return money_lines(
            "ZZD",
            [
                ("resident income", self.resident_income),
                ("contributions deducted", self.deduction),
                ("ZZ's gain adjustment", self.gain_adjustment),
                ("resident tax (10%)", self.resident_tax),
                ("non-resident income", self.nonresident_income),
                ("non-resident tax (15%)", self.nonresident_tax),
                ("early-withdrawal penalty", self.penalty),
                ("withheld from withdrawals", self.withheld),
                ("pension contributions refunded", self.payroll_refund),
            ],
        )


@dataclass(eq=False)
class ZZTaxSystem(TaxSystemDefaults):
    """ZZ's tax system (see the module docstring).

    ``settles_next_year`` (default True) accrues the year's tax in December and pays it in March; False pays it
    with December's bills. ``log``, when given, gets ``("ZZ", "settle", year, person id)`` for each settlement,
    so a test can see the order the coordinator runs the systems in. ``settled`` keeps each settlement's
    ``(year, person id) -> (TaxResult, TaxInputs)``. ``moves`` records each ``on_emigrate`` / ``on_immigrate`` call
    as ``(hook, (year, month), person id)`` (``log`` gets ``("ZZ", hook, (year, month), person id)``).
    ``payroll_maximum`` caps the pension contribution's wages per employer (None: no maximum);
    ``steps_up_on_arrival`` gives an arriving resident's lots a ZZ basis at their value.
    """

    settles_next_year: bool = True
    log: "list | None" = None
    settled: dict = field(default_factory=dict)
    moves: list = field(default_factory=list)
    payroll_maximum: float | None = None
    steps_up_on_arrival: bool = False
    #: ZZ's own basis of lots it stepped up: ``id(lot) -> [lot, basis]``.
    lot_basis: dict = field(default_factory=dict)
    #: ``(person id, year) -> [(month, ZZ gain - engine gain), ...]`` for sales of those lots.
    gain_adjustments: dict = field(default_factory=dict)

    country = "ZZ"
    currency = "ZZD"
    calendar = ZZ_CALENDAR
    keeps_basis = True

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
        resident = nonresident = penalty = 0.0
        for item in booked(member, unit, inputs, self.currency):
            entry = item.entry
            if item.month in months:
                resident += item.amount
            elif entry.source_country == self.country and entry.income_type in ZZ_NONRESIDENT_TYPES:
                nonresident += item.amount
            if entry.income_type == IncomeType.PRETAX_DISTRIBUTION and entry.source is not None:
                penalty += self._penalty(entry.source, item.amount, member, year)
        adjustment = sum(
            delta for month, delta in self.gain_adjustments.get((member.unique_id, year), ()) if month in months
        )
        resident += adjustment
        deduction = min(max(0.0, resident), deductible_contributions(member, self, year)) if months else 0.0
        profile = member.profiles.get(self.country)
        withheld = profile.withheld.get(year, 0.0) if isinstance(profile, ZZProfile) else 0.0
        refund = 0.0
        if self.payroll_maximum is not None and isinstance(profile, ZZProfile):
            allowed = self.payroll_maximum * ZZ_PENSION_CONTRIBUTION_PCT / 100
            refund = max(0.0, profile.contributions.get(year, 0.0) - allowed)
        return ZZReturn(
            resident_income=resident,
            resident_tax=(resident - deduction) * ZZ_RESIDENT_PCT / 100,
            nonresident_income=nonresident,
            nonresident_tax=nonresident * ZZ_NONRESIDENT_PCT / 100,
            deduction=deduction,
            penalty=penalty,
            withheld=withheld,
            payroll_refund=refund,
            gain_adjustment=adjustment,
        )

    def _penalty(self, code: str, amount: float, member, year: int) -> float:
        kind = find_kind(code)
        if kind is None or kind.country != self.country:
            return 0.0
        treatment = zz_treatment(kind, member, year)
        return 0.0 if treatment is None else treatment.penalty(amount, member, year)

    def compute(self, unit, year, inputs):
        (member,) = unit.members
        figures = self.figures(unit, year, inputs)
        income_tax = figures.resident_tax + figures.nonresident_tax
        total = income_tax + figures.penalty
        paid_out = {(FOREIGN_TAX_CATEGORY, self.country): figures.nonresident_tax} if figures.nonresident_tax else {}
        months = resident_months(member, year, self.country)
        rate = ZZ_RESIDENT_PCT if member.model.month in months else ZZ_NONRESIDENT_PCT
        return TaxResult(
            self.country,
            year,
            self.currency,
            income_tax_national=income_tax,
            credits_refundable=figures.payroll_refund,
            other_taxes=figures.penalty,
            total=total,
            withheld=figures.withheld,
            balance_due=total - figures.withheld - figures.payroll_refund,
            marginal_rate=rate,
            by_member={member.unique_id: total},
            foreign_tax_paid_out=paid_out,
            detail=figures,
        )

    def treatment(self, kind, person, year):
        return zz_treatment(kind, person, year)

    def capital_gain(self, disposition, person):
        return None

    # -- the year end ---------------------------------------------------------------------------------

    def pays_during_year(self, unit, year):
        return self.settles_next_year

    def settle(self, unit, year, inputs, *, paid_as_you_go):
        (member,) = unit.members
        result = self.compute(unit, year, inputs)
        self.settled[(year, member.unique_id)] = (result, inputs)
        if self.log is not None:
            self.log.append((self.country, "settle", year, member.unique_id))
        line = BillLine(result.balance_due, FlowKind.TAX, member, f"{year} ZZ income tax", sink="ZZ: revenue")
        return YearEndSettlement(self.currency, result.balance_due, [line], result=result)

    # -- pay ------------------------------------------------------------------------------------------

    def withholds_from(self, job):
        """A job with a withholding policy pays the ZZ pension contribution."""
        return job.withholding is not None

    def payroll(self, job, pay):
        """The ZZ pension contribution on the payment's payroll wages (up to the employer's yearly maximum)."""
        wages = pay.payroll_wages
        if self.payroll_maximum is not None:
            wages = max(0.0, min(wages, self.payroll_maximum - pay.prior_payroll_wages))
        contribution = wages * ZZ_PENSION_CONTRIBUTION_PCT / 100
        return [
            PayrollItem(
                "pension",
                contribution,
                program=ZZ_PENSION.program,
                system=self.country,
                sink="ZZ: pension fund",
                description="ZZ pension contribution withheld",
                wages=wages,
            )
        ]

    def record_withholding(self, job, items):
        """Keep the year's pension contributions (from pay) and non-resident tax (from withdrawals)."""
        owner = getattr(job, "owner", None) or job.person
        profile = owner.connect_country(self.country)
        if not isinstance(profile, ZZProfile):
            return
        year = owner.model.year
        for item in items:
            book = profile.contributions if item.name == "pension" else profile.withheld
            book[year] = book.get(year, 0.0) + item.employee

    def withdrawal_withholding(self, account, amount, *, required=False):
        """The 15% non-resident tax on a ``zz_rsp`` or ``zz_rif`` withdrawal by someone not living in ZZ this month."""
        person = account.person
        model = person.model
        if account.kind.code not in _WITHHELD_KINDS or person.residence_at(model.year, model.month).country == "ZZ":
            return []
        tax = amount * ZZ_NONRESIDENT_PCT / 100
        return [
            PayrollItem(
                "nonresident_tax",
                tax,
                system=self.country,
                sink="ZZ: revenue",
                description="ZZ non-resident tax withheld",
            )
        ]

    def covered_programs(self, job):
        """Every ZZ job is covered by the ZZ pension (the rule for pay that carries no contribution item)."""
        return (ZZ_PENSION.program,)

    def withholding(self, job, pay):
        return WithheldTax()

    def instalments(self, unit, year, month):
        return []

    # -- basis ----------------------------------------------------------------------------------------

    def record_basis(self, change):
        """Move ZZ's basis of the lots it stepped up along with a sale, a gift or a step-up of the engine's, and keep
        each sale's ZZ gain less the engine's for the seller's return."""
        if not self.lot_basis:
            return
        if change.kind == "stepped_up":
            for lot in change.account.lots:
                held = self.lot_basis.get(id(lot))
                if held is not None:
                    if change.fraction >= 1.0:
                        del self.lot_basis[id(lot)]
                    else:
                        held[1] += (lot.value - held[1]) * change.fraction
            return
        delta = 0.0
        for lot, take, value, basis in change.lots:
            held = self.lot_basis.get(id(lot))
            if held is None or value <= 0:
                continue
            ours = held[1] * take / value
            delta += basis * take / value - ours
            held[1] -= ours
            if take >= value - 1e-9:
                del self.lot_basis[id(lot)]
        if change.kind == "disposed" and delta:
            year, month = change.month
            key = (change.account.person.unique_id, year)
            if change.currency != self.currency:
                delta = change.account.model.fx.convert(delta, change.currency, self.currency, when=change.month)
            self.gain_adjustments.setdefault(key, []).append((month, delta))

    # -- moves (the departure and arrival rules record the call; an arriving resident's lots may be stepped up) ---

    def on_emigrate(self, person, month):
        self._record_move("emigrate", person, month)

    def on_immigrate(self, person, month):
        self._record_move("immigrate", person, month)
        if self.steps_up_on_arrival:
            for account in person.brokerage_accounts:
                for lot in account.lots:
                    self.lot_basis[id(lot)] = [lot, lot.value]

    def _record_move(self, hook, person, month):
        self.moves.append((hook, tuple(month), person.unique_id))
        if self.log is not None:
            self.log.append((self.country, hook, tuple(month), person.unique_id))


def full_zz_system(**kwargs) -> ZZTaxSystem:
    """ZZ's system with every optional rule on: the payroll maximum and the step-up on arrival."""
    kwargs.setdefault("payroll_maximum", ZZ_PAYROLL_MAXIMUM)
    kwargs.setdefault("steps_up_on_arrival", True)
    return ZZTaxSystem(**kwargs)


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
        profile_factory=ZZProfile,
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
