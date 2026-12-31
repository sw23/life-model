# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test pack: the stub country **ZZ** (currency ZZD) and its tax system.

The tax, per person (individual returns), on the income booked each month, converted into ZZD at that month's rate:

* in a month the person lives in ZZ, :data:`ZZ_RESIDENT_PCT` (10%) of every entry's taxable amount (of foreign
  income, the share a treaty has ZZ include, ``cross_border.residence_inclusion``), less the year's contributions to
  the ZZ kinds ZZ deducts (``zz_rsp``, :mod:`.treatments`);
* in a month they do not, :data:`ZZ_NONRESIDENT_PCT` (15%) of the ``PENSION`` and ``PRETAX_DISTRIBUTION`` income
  sourced in ZZ (:data:`ZZ_NONRESIDENT_TYPES`): a final tax, reported to the next system as foreign tax paid by
  income category (``TaxResult.foreign_tax_paid_out[("pension", "ZZ")]``). Other non-resident income is not taxed;
* on top, the ``zz_rsp`` penalty, 10% of a withdrawal's taxable part before 60 (the treatment's ``penalty``),
  reported as ``other_taxes``.

The tax year is the calendar year and settles in March (:data:`ZZ_CALENDAR`). By default the year's tax is accrued
in December to ``TaxDue:<id>:ZZ`` (in ZZD) and paid in March of the next year
(``ZZTaxSystem(settles_next_year=False)`` pays it with December's bills instead). ZZ withholds no income tax from
pay and has no instalments. **Withholding at payment**: a withdrawal from a ``zz_rsp`` or ``zz_rif`` by someone not
living in ZZ that month has the 15% non-resident tax withheld (``withdrawal_withholding``), credited on the return,
so the final tax leaves nothing due. The non-resident tax is ``ZZTaxSystem.nonresident``, a
:class:`~life_model.cross_border.NonresidentWithholding` (:func:`zz_nonresident`): its rates are capped by a treaty,
and it can withhold from ZZ pensions and public pensions paid abroad too (``at_payment``).

**Options** (off by default and in :func:`full_zz_system`): ``foreign_tax_credit`` (a
:class:`~life_model.cross_border.ForeignTaxCredit`) credits foreign tax against the resident tax, counting a citizenship
country's tax on its own source income at the treaty's cap, and reports the resident tax by source
(``TaxResult.taxed_by_source``; a deemed gain and ZZ's gain adjustments are capital gains sourced where each account
is situated); ``departure`` (a :class:`~life_model.cross_border.DeemedDisposition`) deems an
emigrant's brokerage accounts sold at their value, the gain over ZZ's basis taxed as resident income of the year.

**The ZZ pension**, :data:`ZZ_PENSION` (``"zz_pension"``), is a coverage pension: every ZZ job's pay is covered. A
job with a withholding policy pays a :data:`ZZ_PENSION_CONTRIBUTION_PCT` (5%) contribution, a payroll item naming
the program; without one nothing is taken from pay, and the coverage comes from ZZ's covered-wage rule
(``ZZTaxSystem.covered_programs``). The benefit, from age 60 to 70 with a year of coverage, is :data:`ZZ_PENSION_PCT`
(1%) of the covered earnings for each year of coverage, a year (``1% x total covered earnings / 12`` a month), in
ZZD. With ``payroll_maximum`` (wages, ZZD) each employer takes the contribution only on the first
``payroll_maximum`` of a year's wages; a person whose employers together took more than 5% of ``payroll_maximum``
gets the excess back on the return (``credits_refundable``, out of the balance due).

**Basis.** ZZ figures gains on the engine's lots. With ``steps_up_on_arrival``, a person who becomes resident gets
each brokerage lot's ZZ basis set to its value that month (a :class:`~life_model.cross_border.BasisReset` on ZZ's own
:class:`~life_model.cross_border.LotBasis` record, ``keeps_basis``), so a later sale's ZZ gain is the gain since the
arrival; the engine's lots, and the other systems, keep their basis.

``zz_country`` / ``register_zz`` take another public pension program or health system in place of ZZ's (a test's
variant: a waiting period, a totalized pension).

**Health and mortality**: :data:`ZZ_HEALTH_SYSTEM` covers every resident of ZZ, at every age, for a flat
:data:`ZZ_HEALTH_PREMIUM` (1,200 ZZD) a year, charged under ``zz_health_premium``; it has no out-of-pocket curve. Its
long-term-care program, :data:`ZZ_CARE_AID` (a :class:`ZZCareAid`), pays a care month of a resident whose cash and bank
balances are at most :data:`ZZ_CARE_AID_LIMIT` (50,000 ZZD), less the resident's :data:`ZZ_CARE_AID_COPAY_PCT` (25%)
co-payment. A private health policy bought in ZZ with a :class:`ZZSubsidy` (``HealthCoverage(marketplace=)``) has its stated
share of each covered month's premium paid in advance by ZZ. :data:`ZZ_MORTALITY_TABLE` is a stub table: ``q`` is
:data:`ZZ_MORTALITY_Q` (1%) for men and half that for women below age 80, and 1.0 from 80 (a resident of 80 dies in the
first month). ZZ has no property rules.

**Cost levels**: :data:`~._common.STUB_COST_LEVELS` in ZZD, through ZZ's config model
(:class:`~._common.StubConfigModel`, which holds nothing else).

**Dependents and gifts**: a ZZ qualifying relative has under :data:`ZZ_DEPENDENT_INCOME_LIMIT` (5,000 ZZD) of gross
income, and an irrevocable gift above :data:`ZZ_GIFT_EXCLUSION` (10,000 ZZD) a recipient a year by a ZZ resident uses
the donor's lifetime exemption, kept on their ZZ record (``ZZProfile.gift_exemption_used``).

**Invariant**: :func:`zz_taxes_non_negative` (no ZZ return has a negative resident or non-resident tax), run after
``payroll_maximums`` for a model that involves ZZ. **Tools**: ZZ declares a tool of its own, ``zz_statement``, which
supports a household that involves ZZ alone.

**Further options and records** (off or empty by default): ``instalment`` (ZZD paid by a resident each June 30,
credited on the return), ``holds_back`` (``expected_unpaid``: the balance due on the income so far) and
``separate_spouses`` (``pays_separately``: a married resident keeps their own waterfall); with
:class:`JointZZTaxSystem`, whose couples file one return, ``each_owes_their_own`` (``part_of_joint_balance``); ``year_end``,
``inherited`` and ``payment_units`` record the coordinator's year-end steps, the successor-rule calls and the payment
units built. ZZ's ``preview`` is its figures' total, its ``explain_section`` the neutral paragraph with a line of its
rates, ``load_return`` rebuilds a :class:`ZZReturn` from its fields, and ``payroll_checks`` checks the pension
contribution against the wages it was taken from.

``register_zz(case)`` registers the country for one test; ``zz_country(system)`` is its registry entry;
:func:`full_zz_system` is the system with every optional rule on (the two-country exit test's).
"""

import datetime
import unittest
from dataclasses import dataclass, field

from ...account.rules import find_kind
from ...countries import Country, register_country, unregister_country
from ...cross_border import (
    BasisReset,
    DeemedDisposition,
    ForeignTaxCredit,
    LotBasis,
    NonresidentWithholding,
    SeenEntry,
    income_category,
    residence_inclusion,
    tax_by_source,
)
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
    Instalment,
    PayrollCheck,
    PayrollItem,
    ReturnHousehold,
    StockPurchaseLimits,
    TaxCalendar,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
    WithheldTax,
    YearEndSettlement,
    neutral_explain_section,
)
from ._common import (
    StubConfigModel,
    booked,
    deductible_contributions,
    in_system_currency,
    money_lines,
    resident_months,
    segments,
)
from .accounts import ZZ_ACCOUNT_KINDS, ZZ_RSP_PENALTY_AGE, stub_fragment
from .treatments import zz_treatment

__all__ = [
    "FOREIGN_TAX_CATEGORY",
    "ZZ_CALENDAR",
    "ZZ_CARE_AID",
    "ZZ_CARE_AID_COPAY_PCT",
    "ZZ_CARE_AID_LIMIT",
    "ZZ_CURRENCY",
    "ZZ_DEPENDENT_INCOME_LIMIT",
    "ZZ_GIFT_EXCLUSION",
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
    "JointZZTaxSystem",
    "ZZCareAid",
    "ZZCoveragePension",
    "ZZHealthSystem",
    "ZZProfile",
    "ZZReturn",
    "ZZTaxSystem",
    "full_zz_system",
    "register_zz",
    "zz_country",
    "zz_taxes_non_negative",
]

ZZ_CURRENCY = Currency("ZZD", "Z$", 2)
#: The flat tax on residents' income, percent.
ZZ_RESIDENT_PCT = 10.0
#: The final tax on the ZZ-source income of non-residents, percent, and the income types it applies to.
ZZ_NONRESIDENT_PCT = 15.0
ZZ_NONRESIDENT_TYPES = frozenset({IncomeType.PENSION, IncomeType.PRETAX_DISTRIBUTION})
#: The credit category of ZZ's own foreign tax credit when it has the one-category default.
FOREIGN_TAX_CATEGORY = "general"
#: December year-end, settlement on March 31; an instalment (``ZZTaxSystem.instalment``) is due on June 30.
ZZ_CALENDAR = TaxCalendar(tax_year_end_month=12, settlement_month=3, settlement_day=31, instalment_dates=((0, 6, 30),))
#: The ZZ pension: the yearly benefit per year of coverage (percent of the covered earnings), and the contribution
#: taken from the pay of a job with a withholding policy (percent of payroll wages).
ZZ_PENSION_PCT = 1.0
ZZ_PENSION_CONTRIBUTION_PCT = 5.0
#: The full pack's yearly wage maximum for the pension contribution, ZZD (per employer; refunded across employers).
ZZ_PAYROLL_MAXIMUM = 40_000.0
#: ZZ's qualifying-relative income test: a dependent with this gross income or more (ZZD a year) does not qualify.
ZZ_DEPENDENT_INCOME_LIMIT = 5_000.0
#: What an employee stock purchase plan of a ZZ job can give: a discount of 20%, on 1,000 ZZD of stock a year.
ZZ_STOCK_PURCHASE_LIMITS = StockPurchaseLimits(discount_pct=20.0, value_annual=1_000.0, source="ZZ law")
#: ZZ's gift tax: the gifts to one recipient a year (ZZD) that use none of the donor's lifetime exemption.
ZZ_GIFT_EXCLUSION = 10_000.0
#: The ZZ kinds whose withdrawals by a non-resident have the non-resident tax withheld.
_WITHHELD_KINDS = frozenset({"zz_rsp", "zz_rif"})


def zz_nonresident(**kwargs) -> NonresidentWithholding:
    """ZZ's tax on non-residents: :data:`ZZ_NONRESIDENT_PCT` on periodic and lump-sum pension income sourced in ZZ,
    final, withheld at payment from ``zz_rsp`` and ``zz_rif`` withdrawals (``kwargs`` override, e.g. ``at_payment``
    to withhold from pensions and public pensions too, or ``rates_pct``)."""
    kwargs.setdefault("rates_pct", {"pension": ZZ_NONRESIDENT_PCT, "pension_lump_sum": ZZ_NONRESIDENT_PCT})
    kwargs.setdefault("kinds", _WITHHELD_KINDS)
    kwargs.setdefault("description", "ZZ non-resident tax withheld")
    return NonresidentWithholding("ZZ", **kwargs)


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


@dataclass(frozen=True)
class ZZSubsidy:
    """ZZ's subsidy on a private health policy: ZZ pays ``pct`` percent of each covered month's premium."""

    pct: float


#: The cash and bank balances (ZZD) at or below which ZZ's care aid pays, and the resident's co-payment (percent of
#: a care month's cost).
ZZ_CARE_AID_LIMIT = 50_000.0
ZZ_CARE_AID_COPAY_PCT = 25.0


class ZZCareAid:
    """ZZ's means-tested long-term-care program: a care month of a resident whose cash and bank balances are at most
    :data:`ZZ_CARE_AID_LIMIT` is paid by ZZ, less a :data:`ZZ_CARE_AID_COPAY_PCT` co-payment. It records nothing
    between months."""

    name = "ZZ care aid"

    def eligible(self, care) -> bool:
        person = care.person
        return person.cash + sum(account.balance for account in person.bank_accounts) <= ZZ_CARE_AID_LIMIT

    def patient_pay(self, care, cost, **inputs) -> float:
        return cost * ZZ_CARE_AID_COPAY_PCT / 100

    def after_month(self, care) -> None:
        return None


#: ZZ's long-term-care program.
ZZ_CARE_AID = ZZCareAid()


class ZZHealthSystem(HealthSystemDefaults):
    """ZZ's public health system: every resident is covered, for a flat :data:`ZZ_HEALTH_PREMIUM` a year; its care
    aid (:data:`ZZ_CARE_AID`) pays long-term care; a private policy with a :class:`ZZSubsidy` has its share of the
    premium paid in advance."""

    country = "ZZ"
    currency = "ZZD"

    def coverage(self, person, year, month):
        return ZZ_COVERAGE if person.residence_at(year, month).country == self.country else None

    def annual_premium(self, person, year):
        return ZZ_HEALTH_PREMIUM

    def long_term_care_program(self, person):
        return ZZ_CARE_AID

    def advance_premium_credit(self, policy, premium):
        return premium * policy.coverage.marketplace.pct / 100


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
        #: Pension contributions taken from pay, by year (every employer together), and the wages they were taken
        #: from.
        self.contributions: dict[int, float] = {}
        self.payroll_wages: dict[int, float] = {}
        #: Instalments paid toward each year's tax (``ZZTaxSystem.instalment``).
        self.instalments: dict[int, float] = {}
        #: The lifetime gift exemption used: gifts above :data:`ZZ_GIFT_EXCLUSION` a recipient a year (ZZD).
        self.gift_exemption_used: float = 0.0


@dataclass(frozen=True)
class ZZReturn:
    """One person's ZZ return (``TaxResult.detail``), in ZZD."""

    #: Income booked in the months the person lived in ZZ, the deductible contributions and the 10% tax.
    resident_income: float = 0.0
    resident_tax: float = 0.0
    #: ZZ-source pension and pre-tax income booked while not living in ZZ, and the 15% final tax on it.
    nonresident_income: float = 0.0
    nonresident_tax: float = 0.0
    #: The non-resident tax by income category (what the next system is passed as foreign tax).
    nonresident_by_category: object = None
    deduction: float = 0.0
    #: The ``zz_rsp`` early-withdrawal penalty.
    penalty: float = 0.0
    #: Tax withheld from withdrawals, and the pension contributions refunded (beyond the yearly maximum).
    withheld: float = 0.0
    payroll_refund: float = 0.0
    #: How far ZZ's own lot basis moved the year's resident gains from the engine's.
    gain_adjustment: float = 0.0
    #: The departure rule's deemed gain (in ``resident_income``).
    deemed_gain: float = 0.0
    #: With a foreign tax credit: the credit against the resident tax, and the excess carried back (refunded).
    foreign_tax_credit: float = 0.0
    credit_carried_back: float = 0.0
    #: The credit's figures by category (``cross_border.CreditFigures``), and the resident tax by source.
    credit_figures: object = None
    taxed_by_source: object = None

    def explain_lines(self) -> list[str]:
        return money_lines(
            "ZZD",
            [
                ("resident income", self.resident_income),
                ("contributions deducted", self.deduction),
                ("ZZ's gain adjustment", self.gain_adjustment),
                ("deemed disposition gain", self.deemed_gain),
                ("resident tax (10%)", self.resident_tax),
                ("non-resident income", self.nonresident_income),
                ("foreign tax credit", self.foreign_tax_credit),
                ("foreign tax carried back", self.credit_carried_back),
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
    ``steps_up_on_arrival`` gives an arriving resident's lots a ZZ basis at their value (a
    :class:`~life_model.cross_border.BasisReset`); ``departure`` (a :class:`~life_model.cross_border.DeemedDisposition`)
    deems an emigrant's brokerage accounts sold at their value, the gain over ZZ's basis taxed as resident income of
    the year; ``wages_at_gross`` taxes a paycheck's gross pay (its wage entry's ``"gross"`` attribute), excluding no
    other country's pre-tax deferral or benefit.
    """

    settles_next_year: bool = True
    log: "list | None" = None
    settled: dict = field(default_factory=dict)
    moves: list = field(default_factory=list)
    payroll_maximum: float | None = None
    steps_up_on_arrival: bool = False
    #: Tax a paycheck's gross pay (its wage entry's ``"gross"`` attribute) rather than the entry's amount: ZZ excludes
    #: no other country's pre-tax deferral or benefit from wages.
    wages_at_gross: bool = False
    #: The departure rule (None: none).
    departure: "DeemedDisposition | None" = None
    #: ZZ's tax on non-residents (:func:`zz_nonresident`).
    nonresident: NonresidentWithholding = field(default_factory=zz_nonresident)
    #: A foreign tax credit against the resident tax (None: none).
    foreign_tax_credit: "ForeignTaxCredit | None" = None
    #: The percent of a ZZ pension's payment withheld from a resident when it is paid, credited on the return (None:
    #: none).
    resident_withholding_pct: float | None = None
    #: What a resident pays toward the year's tax each June 30 (ZZD), credited on the return (None: no instalments).
    instalment: float | None = None
    #: Hold back the year's tax owed so far from optional payments funded from the bank (``expected_unpaid``).
    holds_back: bool = False
    #: Keep a married resident's money apart from their spouse's (``pays_separately``).
    separate_spouses: bool = False
    #: What each person has paid toward the tax of a joint return, by ``unique_id`` (:class:`JointZZTaxSystem`).
    paid: dict = field(default_factory=dict)
    #: Each spouse on a joint return owes their own tax less what they paid (``part_of_joint_balance``); False: the
    #: default, what is left in proportion to each one's tax.
    each_owes_their_own: bool = False
    #: The year-end steps the coordinator asked for, ``(step, year, person id)`` (``prepare_year_end``,
    #: ``realize_gains``).
    year_end: list = field(default_factory=list)
    #: Each successor-rule call: ``(decedent id, beneficiary id, account kind codes)``.
    inherited: list = field(default_factory=list)
    #: The member ids of each payment unit built while ZZ is registered.
    payment_units: list = field(default_factory=list)
    #: Each annuity withdrawal ZZ was told of: ``(owner id, taxable part)``.
    annuity_withdrawals: list = field(default_factory=list)
    #: Each contract whose payments ended before they recovered its basis: ``(recipient id, amount)``.
    unrecovered: list = field(default_factory=list)
    #: The untaxed share of a ZZ annuity's payments for one life (None: the engine's own figure).
    annuity_share: float | None = None

    country = "ZZ"
    currency = "ZZD"
    calendar = ZZ_CALENDAR
    keeps_basis = True

    # -- the run's own records (kept per model: the system is shared by every model) ----------------------

    def basis(self, model) -> LotBasis:
        """ZZ's own basis record on the engine's lots in ``model`` (the lots it reset, and each sale's gain
        adjustment), kept in ``model.country_state("ZZ")``."""
        return model.country_state(self.country).setdefault("basis", LotBasis(self.currency))

    def deemed(self, model) -> dict:
        """``(person id, year) -> [(month, gain, source country), ...]``: the departure rule's deemed gains in
        ``model``, each with the country the account is situated in."""
        return model.country_state(self.country).setdefault("deemed", {})

    # -- who and how --------------------------------------------------------------------------------

    def connections(self, person, year):
        """For a person tied to ZZ (a ZZ profile: a ZZ residence, citizenship or something situated in ZZ), resident
        in the months they live in ZZ and non-resident (taxed on ZZ-source income) otherwise; nothing for anyone
        else."""
        if self.country not in person.profiles:
            return []
        months = resident_months(person, year, self.country)
        return segments([RESIDENT if m in months else NONRESIDENT for m in range(1, 13)])

    def filing_units(self, people, year, household):
        return [FilingUnit(self.country, year, (person,), "individual") for person in people]

    def figures(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> ZZReturn:
        (member,) = unit.members
        months = resident_months(member, year, self.country)
        resident = nonresident = penalty = 0.0
        sourced: list = []
        by_source: dict = {}
        for item in booked(member, unit, inputs, self.currency):
            entry = item.entry
            if item.month in months:
                wages = self._gross_pay(item, member, year) if self.wages_at_gross else item.amount
                amount = wages * residence_inclusion(self.country, entry)
                resident += amount
                if self.foreign_tax_credit is not None:
                    key = (income_category(entry), entry.source_country or self.country)
                    by_source[key] = by_source.get(key, 0.0) + amount
            elif entry.source_country == self.country:
                category = income_category(entry)
                amount = item.amount
                if entry.income_type == IncomeType.SS_BENEFIT:  # a public pension is taxed on its gross
                    amount = entry.amount_in(self.currency, member.model.fx, field="gross")
                if category in self.nonresident.rates_pct:
                    nonresident += amount
                sourced.append((SeenEntry(entry, item.month, NONRESIDENT, category), amount))
            if entry.income_type == IncomeType.PRETAX_DISTRIBUTION and entry.source is not None:
                penalty += self._penalty(entry.source, item.amount, member, year)
        adjustments = self.basis(member.model).gains_by_source(member, year, months)
        adjustment = sum(adjustments.values())
        resident += adjustment
        deemed = sum(gain for _, gain, _ in self.deemed(member.model).get((member.unique_id, year), ()))
        resident += deemed
        if self.foreign_tax_credit is not None and months:
            gains = list(adjustments.items())
            gains += [(source, gain) for _, gain, source in self.deemed(member.model).get((member.unique_id, year), ())]
            for source, amount in gains:
                key = ("capital_gains", source or self.country)
                by_source[key] = by_source.get(key, 0.0) + amount
        deduction = min(max(0.0, resident), deductible_contributions(member, self, year)) if months else 0.0
        profile = member.profiles.get(self.country)
        withheld = 0.0
        if isinstance(profile, ZZProfile):
            withheld = profile.withheld.get(year, 0.0)
            if year in profile.instalments:
                withheld += profile.instalments[year]
        refund = 0.0
        if self.payroll_maximum is not None and isinstance(profile, ZZProfile):
            allowed = self.payroll_maximum * ZZ_PENSION_CONTRIBUTION_PCT / 100
            refund = max(0.0, profile.contributions.get(year, 0.0) - allowed)
        resident_tax = (resident - deduction) * ZZ_RESIDENT_PCT / 100
        credit = carried_back = 0.0
        figures = taxed = None
        if self.foreign_tax_credit is not None and months:
            figures, taxed = self._credit(member, year, inputs, resident_tax, resident - deduction, by_source)
            credit, carried_back = figures.credit, figures.carried_back
        levied = self.nonresident.tax_on(sourced, member, year)
        return ZZReturn(
            resident_income=resident,
            resident_tax=resident_tax,
            nonresident_income=nonresident,
            nonresident_tax=levied.total,
            nonresident_by_category=dict(levied.tax),
            deduction=deduction,
            penalty=penalty,
            withheld=withheld,
            payroll_refund=refund,
            gain_adjustment=adjustment,
            deemed_gain=deemed,
            foreign_tax_credit=credit,
            credit_carried_back=carried_back,
            credit_figures=figures,
            taxed_by_source=taxed,
        )

    def _credit(self, member, year, inputs, tax, income, by_source):
        """The foreign tax credit against the resident ``tax`` on ``income`` (``by_source``: the resident income by
        ``(income category, source country)``): the foreign tax passed in, and a citizenship country's tax on its own
        source income at the treaty's cap; and the resident tax by source after the credit."""
        ftc = self.foreign_tax_credit
        foreign_income: dict = {}
        foreign_tax: dict = {}
        tax_by_key: dict = {}
        for (category, source), amount in by_source.items():
            if source != self.country:
                basket = ftc.category_of(category)
                foreign_income[basket] = foreign_income.get(basket, 0.0) + amount
        for (country, category), amount in inputs.foreign_tax.items():
            basket = ftc.category_of(category)
            foreign_tax[basket] = foreign_tax.get(basket, 0.0) + amount
            tax_by_key[(basket, country)] = tax_by_key.get((basket, country), 0.0) + amount
        for (country, category), cap in inputs.source_caps.items():
            amount = by_source.get((category, country), 0.0) * cap / 100
            basket = ftc.category_of(category)
            foreign_tax[basket] = foreign_tax.get(basket, 0.0) + amount
            tax_by_key[(basket, country)] = tax_by_key.get((basket, country), 0.0) + amount
        figures = ftc.figure(
            tax=tax,
            income=income,
            foreign_income=foreign_income,
            foreign_tax=foreign_tax,
            profile=member.profiles.get(self.country),
            year=year,
        )
        credits = {}
        for (basket, country), paid in tax_by_key.items():
            whole = foreign_tax.get(basket, 0.0)
            if whole > 0:
                credits[(basket, country)] = figures.category(basket).credit * paid / whole
        return figures, tax_by_source(tax, by_source, credits, ftc.category_of)

    def _gross_pay(self, item, member, year: int) -> float:
        """A paycheck's gross pay in ZZD (its wage entry's ``"gross"`` attribute, at the entry's month), or the
        booked amount of any other entry."""
        entry = item.entry
        gross = (entry.attributes or {}).get("gross")
        if gross is None or entry.income_type != IncomeType.WAGES:
            return item.amount
        currency = entry.currency or self.currency
        if currency == self.currency:
            return gross
        return member.model.fx.convert(gross, currency, self.currency, when=(year, item.month))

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
        total = income_tax + figures.penalty - figures.foreign_tax_credit
        paid_out = {
            (category, self.country): amount for category, amount in figures.nonresident_by_category.items() if amount
        }
        months = resident_months(member, year, self.country)
        rate = ZZ_RESIDENT_PCT if member.model.month in months else ZZ_NONRESIDENT_PCT
        return TaxResult(
            self.country,
            year,
            self.currency,
            income_tax_national=income_tax,
            credits_refundable=figures.payroll_refund + figures.credit_carried_back,
            foreign_tax_credit=figures.foreign_tax_credit,
            other_taxes=figures.penalty,
            total=total,
            withheld=figures.withheld,
            balance_due=total - figures.withheld - figures.payroll_refund - figures.credit_carried_back,
            marginal_rate=rate,
            by_member={member.unique_id: total},
            foreign_tax_paid_out=paid_out,
            detail=figures,
            taxed_by_source=figures.taxed_by_source or {},
        )

    def preview(self, unit, year, inputs):
        """The year's total from ZZ's figures (the resident and non-resident tax and the penalty, less the credit),
        without building a :class:`TaxResult`."""
        figures = self.figures(unit, year, inputs)
        return figures.resident_tax + figures.nonresident_tax + figures.penalty - figures.foreign_tax_credit

    def explain_section(self, result, names):
        """The neutral paragraph, then ZZ's rates."""
        lines = neutral_explain_section(
            result, names, country_name="Zedland", settlement_month=self.calendar.settlement_month
        )
        lines.append(
            f"- ZZ taxes residents at {ZZ_RESIDENT_PCT:.0f}% and non-residents' ZZ pensions at "
            f"{ZZ_NONRESIDENT_PCT:.0f}%"
        )
        return lines

    def load_return(self, data):
        """A :class:`ZZReturn` from its fields."""
        return ZZReturn(**data)

    def treatment(self, kind, person, year):
        return zz_treatment(kind, person, year)

    def capital_gain(self, disposition, person):
        """ZZ's gain on a disposition of a brokerage account: its value less ZZ's basis of its lots (None for anything
        else)."""
        if disposition.holding is None:
            return None
        return self.basis(person.model).gain(disposition, person)

    def lot_basis(self, model) -> dict:
        """ZZ's own basis of the lots it reset in ``model``: ``id(lot) -> [lot, basis]`` (the basis record's)."""
        return self.basis(model).held

    # -- dependents and gifts -------------------------------------------------------------------------

    def dependent_income_limit(self, dependent, year):
        """A ZZ qualifying relative has under :data:`ZZ_DEPENDENT_INCOME_LIMIT` of gross income."""
        return ZZ_DEPENDENT_INCOME_LIMIT

    def gift_exclusion(self, donor, year):
        """Gifts above :data:`ZZ_GIFT_EXCLUSION` a recipient a year use the lifetime exemption of a donor who lives in
        ZZ that year (None for anyone else: ZZ's gift tax is its residents')."""
        return ZZ_GIFT_EXCLUSION if resident_months(donor, year, self.country) else None

    def record_taxable_gift(self, donor, year, amount):
        """Count the excess on the donor's ZZ record (``ZZProfile.gift_exemption_used``)."""
        donor.connect_country(self.country).gift_exemption_used += amount

    def annuity_withdrawal(self, annuity, taxable):
        """Record the call: ZZ levies nothing more on an annuity's withdrawal."""
        self.annuity_withdrawals.append((annuity.person.unique_id, taxable))

    def unrecovered_basis(self, contract, amount):
        """Record the call: ZZ allows no deduction for it."""
        self.unrecovered.append((contract.person.unique_id, amount))

    def annuity_exclusion_ratio(self, annuity):
        """:attr:`annuity_share`, whoever owns the contract."""
        return self.annuity_share

    def adjusted_income(self, person, year):
        """The income (resident and non-resident) on the person's last ZZ return before ``year``; 0.0 before one."""
        results = person.model.tax_returns.results
        filed = [y for system, y, unit in results if system == self.country and unit == person.unique_id and y < year]
        if not filed:
            return 0.0
        figures = results[(self.country, max(filed), person.unique_id)].detail
        return figures.resident_income + figures.nonresident_income

    def stock_purchase_limits(self, year):
        """:data:`ZZ_STOCK_PURCHASE_LIMITS`."""
        return ZZ_STOCK_PURCHASE_LIMITS

    def return_household(self, person, year):
        """ZZ taxes each person alone and counts their children, whatever their age, as dependents."""
        return ReturnHousehold((person,), len(person.children))

    # -- the year end ---------------------------------------------------------------------------------

    def pays_during_year(self, unit, year):
        return self.settles_next_year

    def prepare_year_end(self, unit, year):
        """Record the step (ZZ posts nothing before the waterfall)."""
        self.year_end.append(("prepare_year_end", year, unit.members[0].unique_id))

    def realize_gains(self, unit, year):
        """Record the step (ZZ nets no gains)."""
        self.year_end.append(("realize_gains", year, unit.members[0].unique_id))

    def expected_unpaid(self, unit, year, inputs=None):
        """With :attr:`holds_back`, the year's balance due on the income so far (never below zero); else nothing."""
        if not self.holds_back:
            return 0.0
        return max(0.0, self.compute(unit, year, inputs or TaxInputs()).balance_due)

    def balance_labels(self, person):
        """``TaxDue:<id>:ZZ`` and ``TaxRefund:<id>:ZZ``, in ZZD."""
        return f"TaxDue:{person.unique_id}:ZZ", f"TaxRefund:{person.unique_id}:ZZ"

    def pays_separately(self, person, year):
        """With :attr:`separate_spouses`, a married person living in ZZ in ``year`` keeps their own waterfall."""
        return self.separate_spouses and person.spouse is not None and bool(resident_months(person, year, self.country))

    def part_of_joint_balance(self, person, spouse, result, balance):
        """With :attr:`each_owes_their_own`, the person's own tax less what they paid."""
        if not self.each_owes_their_own:
            return None
        return result.by_member[person.unique_id] - self.paid.get(person.unique_id, 0.0)

    def on_payment_unit(self, unit):
        """Record the unit's member ids."""
        self.payment_units.append(tuple(member.unique_id for member in unit.members))

    def inherit_deferred(self, decedent, beneficiary, accounts):
        """Record the call: ZZ's accounts pass as they are."""
        self.inherited.append(
            (decedent.unique_id, beneficiary.unique_id, tuple(account.kind.code for account in accounts))
        )

    def end_deferred(self, decedent, accounts):
        """Record the call: the estate keeps ZZ's accounts as they are."""
        self.inherited.append((decedent.unique_id, None, tuple(account.kind.code for account in accounts)))

    def payroll_checks(self, model, year):
        """Each person's ZZ pension contribution: exactly :data:`ZZ_PENSION_CONTRIBUTION_PCT` of the wages it was
        taken from (not checked with a payroll maximum, whose excess the return refunds)."""
        if self.payroll_maximum is not None:
            return []
        checks = []
        for agent in model.agents:
            profile = getattr(agent, "profiles", {}).get(self.country)
            if isinstance(profile, ZZProfile) and year in profile.contributions:
                checks.append(
                    PayrollCheck(
                        self.country,
                        "pension",
                        "ZZ pension contribution",
                        agent.unique_id,
                        agent.name,
                        profile.payroll_wages.get(year, 0.0),
                        profile.contributions[year],
                        ZZ_PENSION_CONTRIBUTION_PCT,
                    )
                )
        return checks

    def settle(self, unit, year, inputs, *, paid_as_you_go):
        (member,) = unit.members
        result = self.compute(unit, year, inputs)
        self.settled[(year, member.unique_id)] = (result, inputs)
        if self.log is not None:
            self.log.append((self.country, "settle", year, member.unique_id))
        if result.detail.credit_figures is not None:
            self.foreign_tax_credit.record(member.connect_country(self.country), year, result.detail.credit_figures)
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
        """Keep the year's pension contributions (from pay) and non-resident tax (from withdrawals and payments), in
        ZZD: each item is in the payer's currency, converted at this month's rate."""
        owner = getattr(job, "owner", None) or job.person
        profile = owner.connect_country(self.country)
        if not isinstance(profile, ZZProfile):
            return
        year = owner.model.year
        for item in items:
            book = profile.contributions if item.name == "pension" else profile.withheld
            book[year] = book.get(year, 0.0) + in_system_currency(self, job, item.employee)
            if item.name == "pension":
                wages = profile.payroll_wages
                wages[year] = wages.get(year, 0.0) + in_system_currency(self, job, item.wages)

    def withdrawal_withholding(self, account, amount, *, required=False):
        """The non-resident tax (:attr:`nonresident`, 15%) on a ``zz_rsp`` or ``zz_rif`` withdrawal by someone not
        living in ZZ this month: a required minimum is a periodic payment, any other a lump sum."""
        if not self.nonresident.withholds_kind(account.kind.code):
            return []
        category = "pension" if required else "pension_lump_sum"
        return self.nonresident.withhold(self, "account", account.person, amount, category)

    def withholds_at_payment(self, payer, person, category):
        """ZZ is asked about every payment by a ZZ payer: its non-resident tax, and with
        :attr:`resident_withholding_pct` a resident's pension."""
        return True

    def payment_withholding(self, payer, person, amount, category):
        """The non-resident tax on a ZZ pension's or public pension's payment, when :attr:`nonresident` withholds from
        that payer at payment; with :attr:`resident_withholding_pct`, that percent of a pension's payment to a
        resident."""
        model = person.model
        resident = person.residence_at(model.year, model.month).country == self.country
        if self.resident_withholding_pct is not None and category != "public_pension" and resident:
            return [
                PayrollItem(
                    "income_tax",
                    amount * self.resident_withholding_pct / 100,
                    system=self.country,
                    sink="ZZ: revenue",
                    description="ZZ tax withheld at payment",
                )
            ]
        kind = "public_pension" if category == "public_pension" else "pension"
        return self.nonresident.withhold(self, kind, person, amount, category)

    def covered_programs(self, job):
        """Every ZZ job is covered by the ZZ pension (the rule for pay that carries no contribution item)."""
        return (ZZ_PENSION.program,)

    def withholding(self, job, pay):
        return WithheldTax()

    def pays_instalments(self, person):
        """With :attr:`instalment`."""
        return self.instalment is not None

    def instalments(self, unit, year, month):
        """With :attr:`instalment`, a June payment toward the year's tax by a member living in ZZ, recorded on their
        ZZ record so the return credits it."""
        if self.instalment is None or month != 6:
            return []
        (member,) = unit.members
        if month not in resident_months(member, year, self.country):
            return []
        profile = member.connect_country(self.country)
        profile.instalments[year] = profile.instalments.get(year, 0.0) + self.instalment
        return [
            Instalment(
                year,
                datetime.date(year, 6, 30),
                self.instalment,
                member=member,
                sink="ZZ: revenue",
                description=f"{year} ZZ instalment",
            )
        ]

    # -- basis ----------------------------------------------------------------------------------------

    def record_basis(self, change):
        """Move ZZ's basis of the lots it reset along with a sale, a gift or a step-up of the engine's, and keep each
        sale's ZZ gain less the engine's for the seller's return (:class:`~life_model.cross_border.LotBasis`)."""
        self.basis(change.account.model).record(change)

    # -- moves (the departure and arrival rules record the call; an arriving resident's lots may be stepped up) ---

    def on_emigrate(self, person, month):
        """Record the call; with ``departure``, deem the person's brokerage accounts sold at their value."""
        self._record_move("emigrate", person, month)
        if self.departure is not None:
            for account, gain in self.departure.apply(self, person, month, self.basis(person.model)):
                place = getattr(account, "jurisdiction", None)
                source = None if place is None else place.country
                deemed = self.deemed(person.model)
                deemed.setdefault((person.unique_id, month[0]), []).append((month[1], gain.amount, source))

    def on_immigrate(self, person, month):
        """Record the call; with ``steps_up_on_arrival``, reset ZZ's basis of each lot to its value."""
        self._record_move("immigrate", person, month)
        if self.steps_up_on_arrival:
            BasisReset().apply(person, month, self.basis(person.model))

    def _record_move(self, hook, person, month):
        self.moves.append((hook, tuple(month), person.unique_id))
        if self.log is not None:
            self.log.append((self.country, hook, tuple(month), person.unique_id))


class JointZZTaxSystem(ZZTaxSystem):
    """ZZ where the members of a payment unit file one return: the tax is the sum of each one's own, less what each has
    paid (:attr:`paid`)."""

    def filing_units(self, people, year, household):
        return [FilingUnit(self.country, year, tuple(people), "joint")]

    def _alone(self, unit, year):
        return [FilingUnit(self.country, year, (member,), "individual") for member in unit.members]

    def preview(self, unit, year, inputs):
        return sum(super(JointZZTaxSystem, self).preview(one, year, inputs) for one in self._alone(unit, year))

    def compute(self, unit, year, inputs):
        results = [super(JointZZTaxSystem, self).compute(one, year, inputs) for one in self._alone(unit, year)]
        split = {who: tax for result in results for who, tax in result.by_member.items()}
        total, paid = sum(split.values()), sum(self.paid.get(who, 0.0) for who in split)
        return TaxResult(
            self.country,
            year,
            self.currency,
            income_tax_national=total,
            total=total,
            withheld=paid,
            balance_due=total - paid,
            by_member=split,
        )


def full_zz_system(**kwargs) -> ZZTaxSystem:
    """ZZ's system with every optional rule on: the payroll maximum and the step-up on arrival."""
    kwargs.setdefault("payroll_maximum", ZZ_PAYROLL_MAXIMUM)
    kwargs.setdefault("steps_up_on_arrival", True)
    return ZZTaxSystem(**kwargs)


def zz_taxes_non_negative(ctx) -> list:
    """ZZ's invariant: no ZZ return has a negative resident or non-resident tax."""
    from ...invariants import MONEY_TOLERANCE, Violation

    violations = []
    for system, unit_id, result in ctx.model.tax_returns.results_for_year(ctx.year):
        if system != "ZZ" or not isinstance(result.detail, ZZReturn):
            continue
        for name in ("resident_tax", "nonresident_tax"):
            value = getattr(result.detail, name)
            if value < -MONEY_TOLERANCE:
                violations.append(
                    Violation(ctx.year, "zz_taxes_non_negative", f"unit {unit_id}: {name} {value:,.2f}", value, unit_id)
                )
    return violations


def zz_reconcile(spec, year: int, *, actuals, seed=None, checks: str = "off") -> dict:
    """ZZ's reconciler (``Country.reconciler``): a report naming the household, the year and the records it compared,
    without running the household."""
    return {"country": "ZZ", "household": spec.meta.name, "year": year, "actuals": actuals, "checks": checks}


def zz_retirement_event_age(person) -> float:
    """The age ZZ marks with the retirement-age event: its plan's penalty-free age (60)."""
    return float(ZZ_RSP_PENALTY_AGE)


def zz_country(system: "ZZTaxSystem | None" = None, *, pension=None, health_system=None) -> Country:
    """ZZ's registry entry, with ``system`` (or a fresh :class:`ZZTaxSystem`), and ``pension`` and ``health_system``
    in place of :data:`ZZ_PENSION` and :data:`ZZ_HEALTH_SYSTEM` when given."""
    return Country(
        code="ZZ",
        name="Zedland",
        currency=ZZ_CURRENCY,
        tax_system=system or ZZTaxSystem(),
        account_kinds=ZZ_ACCOUNT_KINDS,
        public_pensions=(pension or ZZ_PENSION,),
        health_system=health_system or ZZ_HEALTH_SYSTEM,
        mortality_table=ZZ_MORTALITY_TABLE,
        profile_factory=ZZProfile,
        config_model=StubConfigModel,
        invariants=(("zz_taxes_non_negative", zz_taxes_non_negative, "payroll_maximums"),),
        supported_tools=frozenset({"zz_statement"}),
        reconciler=zz_reconcile,
        retirement_event_age=zz_retirement_event_age,
        spec_fragment=_zz_fragment,
    )


def _zz_fragment():
    """ZZ's test spec fragment (``Country.spec_fragment``: :func:`~.accounts.stub_fragment`)."""
    return stub_fragment("ZZ")


def register_zz(
    case: unittest.TestCase,
    *,
    system: "ZZTaxSystem | None" = None,
    fragment: bool = False,
    pension=None,
    health_system=None,
) -> Country:
    """Register ZZ until ``case`` cleans up; with ``fragment``, the spec fragment its ``Country.spec_fragment`` gives
    too (its registered account kinds, :func:`~.accounts.stub_fragment`)."""
    country = register_country(zz_country(system, pension=pension, health_system=health_system), test_only=True)
    case.addCleanup(unregister_country, "ZZ")
    if fragment:
        from ...spec import fragments

        fragments.register_fragment(country.spec_fragment(), test_only=True)
        case.addCleanup(fragments.unregister_fragment, "ZZ")
    return country
