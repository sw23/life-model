# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test pack: the stub country **ZY** (currency ZYD) and its tax system.

The tax, per person (individual returns), on the income booked in the months the person lives in ZY (worldwide
income; of foreign income, the share a treaty has ZY include, ``cross_border.residence_inclusion``), converted into
ZYD at each entry's own month's rate, less the year's contributions to the kinds ZY deducts
(``zy_rrsp``, :mod:`.treatments`): the brackets :data:`ZY_BRACKETS`, 10% up to 10,000 ZYD and 30% above. ZY does not
tax non-residents. With ``taxes_citizens_abroad`` (off by default and in :func:`full_zy_system`), a ZY citizen living
abroad is connected ``CITIZEN_ABROAD`` in those months and taxed on worldwide income, as a resident is; the
coordinator then runs ZY after the residence system and passes it the residence tax as foreign tax.

**The foreign tax credit (one category, by default).** The foreign tax earlier systems levied on the person's income
(``TaxInputs.foreign_tax``, already in ZYD) is credited up to the ZY tax on the same income: the ZY tax on the
whole income less the ZY tax without the foreign-source part (entries whose ``source_country`` is neither ZY nor
unknown), so foreign income is taxed as the top slice. ::

    tax    = brackets(income - deduction)
    limit  = tax - brackets(income - deduction - foreign income)
    after  = tax - personal credit
    credit = min(foreign tax, limit, after)
    total  = after - credit + regional surtax + other taxes

With ``foreign_tax_credit`` (a :class:`~life_model.cross_border.ForeignTaxCredit`) the credit is that component's
instead: by category, the proportional limit on the tax after the personal credit, with carryback and carryforward
in the person's ZY profile; the income a treaty re-sources (``TaxInputs.resourced``) counts as foreign-source, and an
excess carried back is refunded on the return (``credits_refundable``). With ``foreign_income_exclusion`` (a
:class:`~life_model.cross_border.ForeignIncomeExclusion`) a person who made its election in ZY has their foreign wages
excluded up to its limit (prorated by the months abroad), the rest taxed with stacking. Both are off by default and
in :func:`full_zy_system`.

The optional rules (off by default, all on in :func:`full_zy_system`):

* ``personal_credit``: a non-refundable credit (ZYD) against the national tax. ZY files spouses individually, and its
  **household pass** (``household_pass``) moves the part of one spouse's credit their tax cannot use to the other.
* **A regional surtax** (always on): a resident whose last ZY residence of the year is in a region of
  :data:`ZY_SURTAX_PCT` (``N``, 10%) pays that percent of the national tax after the personal credit and the
  foreign tax credit, as ``income_tax_regional``.
* ``taxes_public_pensions``: public pension benefits are income (their gross).
* ``pension_recovery`` ``(threshold, percent)``: the ZY pension is recovered through the tax at ``percent`` of the
  income above ``threshold``, at most the year's ZY pension (``other_taxes``).
* ``child_benefit`` ``(a year per child under 18, threshold, percent)``: a benefit paid through the return, figured
  from the year's family income (both spouses' ZY income) and paid monthly over the benefit year that starts the
  next July (:data:`ZY_CALENDAR`'s ``benefit_years``), to the spouse with the lower id.
* ``average_cost``: gains on an **average-cost pool** per account, ZY's own basis record (``keeps_basis``) in place
  of the engine's lots: a sale of ``x`` from an account worth ``V`` with ZY cost ``C`` uses ``C x / V``. Accounts of
  one owner that name the same ``security`` share one pool (``V`` and ``C`` are theirs together). A December sale that
  pays the year's tax is sized on the pool's gain (``prospective_gain``).
* ``departure_tax_pct``: on **emigration** every brokerage account is deemed sold at its value, the gain over ZY's
  cost taxed at this percent (``other_taxes``), and on **immigration** ZY's cost of every brokerage account steps up
  to its value (a :class:`~life_model.cross_border.DeemedDisposition` and a
  :class:`~life_model.cross_border.BasisReset` on ZY's :class:`~life_model.cross_border.PoolBasis`; both read ZY's
  own record, so they need nothing else on).

Further options, off by default and in :func:`full_zy_system`: ``steps_up_on_arrival`` (the arrival step-up without a
departure tax); ``prorate_part_year`` (the personal credit times the months ZY taxes the person over 12);
``foreign_account_default`` (a :class:`~life_model.cross_border.ForeignAccountDefault`: a foreign kind ZY has no view
of and no treaty recognizes has its growth taxed each year, prorated by the months taxed, and its withdrawals left
untaxed); ``fx_conversion`` (a :class:`~life_model.cross_border.FxConversion`); ``fx_gain_rule`` (a
:class:`~life_model.cross_border.FxGainRule` on the exchange gain of repaying a loan in another currency: the year's
principal repaid, a payoff at a sale and the old loan at a refinance included, at the rate when borrowed less the
year's average rate). ``zy_country`` / ``register_zy`` take extra public pension programs (``pensions``).

**Withholding** (always on): ZY withholds :data:`ZY_WITHHOLDING_PCT` (20%) from a ``zy_rrsp`` withdrawal that is
not a required minimum, credited on the return (``withheld``, out of the balance due).

The tax year is the calendar year and settles in May (:data:`ZY_CALENDAR`): by default the year's balance is
accrued in December to ``TaxDue:<id>:ZY`` (in ZYD) and paid in May of the next year. ZY takes nothing from pay and
has no instalments.

**The ZY pension**, :data:`ZY_PENSION` (``"zy_pension"``), is a residence pension like OAS: from age 65, with
:attr:`ZYResidencePension.minimum_years` (10) of residence after age 18, it pays 1/40 of
:data:`ZY_PENSION_FULL_ANNUAL` (12,000 ZYD a year) for each whole year of ZY residence after 18 counted through the
claim month (at most 40), monthly, in ZYD. At a death the surviving spouse has at least :data:`ZY_SURVIVOR_PCT` (50%) of the
deceased's from 65; a spouse without a claim is given one (``survivor_claim``). The record is a :class:`~life_model.public_pension.ResidenceRecord` from
the residence timeline (``prior_years`` holds residence before the run).

**Country hooks**: ZY has no public health model and no mortality table (the validator warns
``no_public_health_model`` and ``no_mortality_table``). Its property rules (:class:`ZYPropertyRules`) levy a
:data:`ZY_TRANSFER_TAX_PCT` (2%) transfer tax on a purchase, paid at closing, a :data:`ZY_PROBATE_PCT` (1.5%)
probate fee on the part of an estate in ZY, and a mortgage default insurance premium of
:data:`ZY_MORTGAGE_INSURANCE_PCT` (4%) of a ZY mortgage whose down payment is under 20%, added to its principal at
closing; a new mortgage can also lend a lender's fee of up to :data:`ZY_FINANCED_FEE_PCT` (2%) of the rest of it, which
insures it for two years from 1% on;
its mortgage insurance (if a test's rules charge one) ends at :data:`ZY_MORTGAGE_INSURANCE_LTV` (75% and
70%). A ZY resident's mortgage originated by :data:`ZY_GRANDFATHER_MONTH` (2010-06) keeps its balance grandfathered.
ZY's death rules step every brokerage account's basis up to its value (a stand-in for a deemed
disposition), and ZY levies no estate tax. With a ``log``, the tax system records ``("ZY", "on_death" |
"basis_at_death" | "estate_tax", ...)`` and the property rules ``("ZY", "probate", value)``, so a test can see the
order the death hooks run in.

**Cost levels**: :data:`~._common.STUB_COST_LEVELS` in ZYD, through ZY's config model
(:class:`~._common.StubConfigModel`).

**Further rules**: ZY's pension counts residence, so no pay is covered (``covered_earnings``); its region packs are
the head's provinces with their months and surtax; an employer pension recovers the employee's basis over
:data:`ZY_PENSION_RECOVERY_PAYMENTS` (240) payments; with ``home_exemption`` (off by default) a home sale exempts up to
:data:`ZY_HOME_EXEMPTION` (250,000 ZYD) of its gain, and with ``split_home_gains`` each spouse reports half. Province ``W`` is listed but not simulated (``check_region``
refuses it), and the model frame of a model that involves ZY gains a ``ZY Residents`` count.

``register_zy(case)`` registers the country for one test; ``zy_country(system)`` is its registry entry.
"""

import math
import unittest
from dataclasses import dataclass, field
from itertools import chain

from ...countries import Country, register_country, unregister_country
from ...cross_border import (
    BasisReset,
    DeemedDisposition,
    ForeignAccountDefault,
    ForeignIncomeExclusion,
    ForeignTaxCredit,
    FxConversion,
    FxGainRule,
    PoolBasis,
    annual_growth,
    foreign_treatment,
    income_category,
    residence_inclusion,
    tax_by_source,
    withdrawal_entries,
)
from ...currency import Currency
from ...death import Charge
from ...frame_columns import FrameColumn
from ...insurance.public_pension import PublicPensionClaim
from ...ledger import FlowKind
from ...people.country_profile import Alias, AliasTable, CountryProfile
from ...people.payment_unit import BillLine
from ...property_rules import HomeSaleShare, HousingItems, PropertyRulesDefaults
from ...public_pension import PublicPensionDefaults, ResidenceRecord
from ...tax.brackets import apply_brackets
from ...tax.income import IncomeType
from ...tax_system import (
    CITIZEN_ABROAD,
    RESIDENT,
    FilingUnit,
    PayrollItem,
    RegionPack,
    ScheduledPayment,
    TaxCalendar,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
    WithheldTax,
    YearEndSettlement,
)
from ._common import (
    StubConfigModel,
    booked,
    booked_entries,
    deductible_contributions,
    in_system_currency,
    money_lines,
    resident_months,
    segments,
)
from .accounts import ZY_ACCOUNT_KINDS, stub_fragment
from .treatments import zy_treatment

__all__ = [
    "ZY_BRACKETS",
    "ZY_CALENDAR",
    "ZY_CHILD_BENEFIT",
    "ZY_CURRENCY",
    "ZY_DEPARTURE_TAX_PCT",
    "ZY_FRAME_COLUMNS",
    "ZY_GRANDFATHER_MONTH",
    "ZY_HOME_EXEMPTION",
    "ZY_MORTGAGE_INSURANCE_LTV",
    "ZY_MORTGAGE_INSURANCE_PCT",
    "ZY_PENSION",
    "ZY_PENSION_FULL_ANNUAL",
    "ZY_PENSION_FULL_YEARS",
    "ZY_PENSION_RECOVERY",
    "ZY_PENSION_RECOVERY_PAYMENTS",
    "ZY_PERSONAL_CREDIT",
    "ZY_PROBATE_PCT",
    "ZY_REGIONS",
    "ZY_SURTAX_PCT",
    "ZY_TRANSFER_TAX_PCT",
    "ZY_UNSIMULATED_REGIONS",
    "ZY_WITHHOLDING_PCT",
    "ZYProfile",
    "ZYPropertyRules",
    "ZYResidencePension",
    "ZYReturn",
    "ZYTaxSystem",
    "full_zy_system",
    "register_zy",
    "zy_check_region",
    "zy_country",
    "zy_residents",
]

ZY_CURRENCY = Currency("ZYD", "Y$", 2)
#: ``(lower, upper, rate percent)`` in ZYD: 10% up to 10,000 and 30% above.
ZY_BRACKETS = ((0.0, 10000.0, 10.0), (10000.0, math.inf, 30.0))
#: December year-end, settlement on May 31; the child benefit's year runs July to June.
ZY_CALENDAR = TaxCalendar(tax_year_end_month=12, settlement_month=5, settlement_day=31, benefit_years=((7, 12),))
#: The ZY pension's full yearly benefit (ZYD) and the years of residence after 18 that earn it in full.
ZY_PENSION_FULL_ANNUAL = 12000.0
ZY_PENSION_FULL_YEARS = 40
#: ZY's regions (the spec's ``province``), and the surtax on the national tax in each that has one, percent. ``W`` is
#: listed but not simulated: ZY's region check refuses a residence there (:data:`ZY_UNSIMULATED_REGIONS`).
ZY_REGIONS = frozenset({"N", "S", "W"})
ZY_SURTAX_PCT = {"N": 10.0}
ZY_UNSIMULATED_REGIONS = frozenset({"W"})
#: The number of monthly payments over which a ZY employer pension recovers the employee's after-tax basis.
ZY_PENSION_RECOVERY_PAYMENTS = 240
#: The gain on a home sale ZY exempts with ``home_exemption`` (ZYD).
ZY_HOME_EXEMPTION = 250_000.0
#: The withholding on a ``zy_rrsp`` withdrawal that is not a required minimum, percent.
ZY_WITHHOLDING_PCT = 20.0
#: The full pack's optional rules: the personal credit (ZYD); the pension recovery ``(threshold ZYD, percent)``;
#: the child benefit ``(ZYD a year per child under 18, threshold ZYD, percent of family income above it)``; the
#: departure tax on a deemed disposition, percent.
ZY_PERSONAL_CREDIT = 1_000.0
ZY_PENSION_RECOVERY = (40_000.0, 15.0)
ZY_CHILD_BENEFIT = (2_400.0, 30_000.0, 10.0)
ZY_DEPARTURE_TAX_PCT = 30.0
#: The share of the deceased's ZY pension a surviving spouse has at least.
ZY_SURVIVOR_PCT = 50.0
#: The kinds ZY withholds from.
_WITHHELD_KINDS = frozenset({"zy_rrsp"})
#: The engine's capital gain types, which ZY's own pool replaces under ``average_cost``.
_GAIN_TYPES = frozenset({IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN})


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

    def eligible(self, person, year) -> bool:
        claim = person.public_pension_claims.get(self.program)
        return super().eligible(person, year) or (claim is not None and claim.survivor_floor > 0)

    def survivor(self, deceased) -> float:
        return ZY_SURVIVOR_PCT / 100 * self.benefit(deceased)

    def survivor_claim(self, survivor, deceased) -> PublicPensionClaim:
        age = max(self.earliest_claim_age, min(survivor.age_years_fractional, self.latest_claim_age))
        return PublicPensionClaim(survivor, self, claim_age=age)

    def benefit(self, claim) -> float:
        if not super().eligible(claim.person, claim.model.year):
            return 0.0
        years = min(ZY_PENSION_FULL_YEARS, math.floor(self.record_for(claim.person).years(claim.claim_period)))
        return ZY_PENSION_FULL_ANNUAL * years / ZY_PENSION_FULL_YEARS / 12


#: ZY's one public pension program.
ZY_PENSION = ZYResidencePension()


def zy_tax(income: float) -> float:
    """The bracket tax on ``income`` ZYD (nothing below zero)."""
    return apply_brackets(max(0.0, income), [list(row) for row in ZY_BRACKETS])


class ZYProfile(CountryProfile):
    """A person's ZY state: the tax ZY withheld from their withdrawals, by year (ZYD)."""

    def __init__(self, person, country):
        super().__init__(person, country)
        #: Tax withheld from withdrawals, by year.
        self.withheld: dict[int, float] = {}


#: ZY's alias table: ``person.zy_withheld`` is the person's ZY record's ``withheld`` (a stub's use of the mechanism
#: the U.S. pack keeps its legacy spellings with).
ZY_ALIASES = AliasTable({"Person": {"zy_withheld": Alias.profile("withheld")}})


@dataclass(frozen=True)
class ZYReturn:
    """One person's ZY return (``TaxResult.detail``), in ZYD."""

    income: float = 0.0
    #: The part of ``income`` sourced outside ZY.
    foreign_income: float = 0.0
    #: The bracket tax on ``income`` less ``deduction``, before the credits.
    tax: float = 0.0
    #: The foreign tax available (every category together) and the credit's limit and amount.
    foreign_tax: float = 0.0
    credit_limit: float = 0.0
    credit: float = 0.0
    #: The contributions ZY deducts.
    deduction: float = 0.0
    #: The personal credit used (with what the household pass moved in from a spouse).
    personal_credit: float = 0.0
    credit_transferred_in: float = 0.0
    #: The region of the year's last ZY residence and its surtax.
    region: str | None = None
    surtax: float = 0.0
    #: The ZY pension recovered through the tax.
    pension_recovery: float = 0.0
    #: The deemed disposition on emigration: its gain over ZY's cost and the departure tax.
    deemed_gain: float = 0.0
    departure_tax: float = 0.0
    #: The year's gains on ZY's average-cost pools (in ``income``), and what was withheld from withdrawals.
    pool_gains: float = 0.0
    withheld: float = 0.0
    #: The foreign income an elected exclusion left out, the foreign tax carried back (refunded) and the credit's
    #: figures by category (with a foreign tax credit component).
    excluded: float = 0.0
    credit_carried_back: float = 0.0
    credit_figures: object = None
    #: The income by ``(income category, source country)`` (with a foreign tax credit or an exclusion; else None).
    by_source: object = None

    @property
    def other_taxes(self) -> float:
        return self.pension_recovery + self.departure_tax

    def taxed_by_source(self, category_of) -> dict:
        """The national tax after the personal credit, by ``(income category, source country)``, less the foreign
        tax credit on each credit category's foreign income (``category_of``: the credit's categories)."""
        if not self.by_source:
            return {}
        credits: dict = {}
        if self.credit_figures is not None:
            foreign: dict = {}
            for (category, source), amount in self.by_source.items():
                if source != "ZY" and amount > 0:
                    key = (category_of(category), source)
                    foreign[key] = foreign.get(key, 0.0) + amount
            for (basket, source), amount in foreign.items():
                figures = self.credit_figures.category(basket)
                if figures.foreign_income > 0:
                    credits[(basket, source)] = (
                        (figures.credit + figures.carryforward_used) * amount / figures.foreign_income
                    )
        return tax_by_source(self.tax - self.personal_credit, self.by_source, credits, category_of)

    def explain_lines(self) -> list[str]:
        return money_lines(
            "ZYD",
            [
                ("income", self.income),
                ("of which foreign", self.foreign_income),
                ("gains on ZY's average-cost pools", self.pool_gains),
                ("contributions deducted", self.deduction),
                ("bracket tax", self.tax),
                ("personal credit used", self.personal_credit),
                ("of which moved from a spouse", self.credit_transferred_in),
                ("foreign income excluded", self.excluded),
                ("foreign tax credit", self.credit),
                ("foreign tax carried back", self.credit_carried_back),
                (f"surtax in region {self.region}", self.surtax),
                ("ZY pension recovered", self.pension_recovery),
                ("deemed disposition gain", self.deemed_gain),
                ("departure tax", self.departure_tax),
                ("withheld from withdrawals", self.withheld),
            ],
        )


@dataclass(eq=False)
class ZYTaxSystem(TaxSystemDefaults):
    """ZY's tax system (see the module docstring).

    ``settles_next_year``, ``log``, ``settled`` and ``moves`` are as for :class:`~.zz.ZZTaxSystem`; the optional rules
    are fields.
    """

    settles_next_year: bool = True
    log: "list | None" = None
    settled: dict = field(default_factory=dict)
    moves: list = field(default_factory=list)
    personal_credit: float = 0.0
    taxes_public_pensions: bool = False
    pension_recovery: "tuple[float, float] | None" = None
    child_benefit: "tuple[float, float, float] | None" = None
    average_cost: bool = False
    departure_tax_pct: float | None = None
    #: Tax a ZY citizen living abroad on worldwide income (``CITIZEN_ABROAD`` months), crediting the residence tax.
    taxes_citizens_abroad: bool = False
    #: A foreign tax credit by category with carryovers, in place of the one-category credit (None: the latter).
    foreign_tax_credit: "ForeignTaxCredit | None" = None
    #: An elected exclusion of foreign earned income (None: none).
    foreign_income_exclusion: "ForeignIncomeExclusion | None" = None
    #: ZY's treatment of a foreign account kind it has no rule for and no treaty recognizes (None: no view).
    foreign_account_default: "ForeignAccountDefault | None" = None
    #: How ZY converts income in another currency (None: at each entry's month's rate).
    fx_conversion: "FxConversion | None" = None
    #: How ZY taxes the exchange gain on repaying a loan in another currency (None: not at all).
    fx_gain_rule: "FxGainRule | None" = None
    #: Reset ZY's basis of an arriving resident's brokerage accounts to their value (with or without a departure tax).
    steps_up_on_arrival: bool = False
    #: Prorate the personal credit by the months of the year ZY taxes the person (a part-year return).
    prorate_part_year: bool = False
    #: Exempt up to :data:`ZY_HOME_EXEMPTION` of the gain on a home sale (``housing_items``).
    home_exemption: bool = False
    #: Put half of a couple's gain on a home sale on each return, each with half of that exemption (``home_sale_shares``).
    split_home_gains: bool = False

    country = "ZY"
    currency = "ZYD"
    calendar = ZY_CALENDAR

    def basis(self, model) -> PoolBasis:
        """ZY's average-cost pool per account in ``model`` (``cross_border.PoolBasis``, in ZYD), kept in
        ``model.country_state("ZY")``: the system is shared by every model."""
        return model.country_state(self.country).setdefault("basis", PoolBasis(self.currency, by_security=True))

    def deemed(self, model) -> dict:
        """``(person id, year) -> [(month, gain), ...]``: the deemed dispositions on emigration in ``model``."""
        return model.country_state(self.country).setdefault("deemed", {})

    @property
    def keeps_basis(self) -> bool:
        """ZY keeps its own basis record with ``average_cost``, a departure tax or a step-up on arrival."""
        return self.average_cost or self.departure_tax_pct is not None or self.steps_up_on_arrival

    def connections(self, person, year):
        """Resident in the months the person lives in ZY; with ``taxes_citizens_abroad``, a ZY citizen abroad in the
        other months; not connected otherwise."""
        months = resident_months(person, year, self.country)
        abroad = CITIZEN_ABROAD if self.taxes_citizens_abroad else None
        return segments(
            [
                RESIDENT if m in months else (abroad if abroad and person.is_citizen(self.country, year, m) else None)
                for m in range(1, 13)
            ]
        )

    def _taxed_months(self, person, year) -> frozenset:
        """The months ZY taxes ``person``'s worldwide income: resident, or a citizen abroad."""
        if not self.taxes_citizens_abroad:
            return resident_months(person, year, self.country)
        return frozenset(
            m for segment in self.connections(person, year) for m in range(segment.start_month, segment.end_month + 1)
        )

    def filing_units(self, people, year, household):
        return [FilingUnit(self.country, year, (person,), "individual") for person in people]

    # -- the return -----------------------------------------------------------------------------------

    def _income(self, member, unit, inputs, year, by_source=None) -> "tuple[float, float, float, float]":
        """``(income, foreign part, ZY pension gross, pool gains)`` booked in the months ZY taxes ``member``'s
        worldwide income (with ``by_source``, a dict, the income is also summed into it by ``(income category,
        source country)``)."""
        months = self._taxed_months(member, year)
        resident = resident_months(member, year, self.country)
        income = foreign = pension = 0.0
        fx = member.model.fx
        growth = self._default_growth(member, year, months)
        replaced, withdrawals = withdrawal_entries(self, member, year) if months else (frozenset(), [])
        items = booked(member, unit, inputs, self.currency, self.fx_conversion)
        kept = (item for item in items if item.entry.source not in replaced)
        for item in chain(kept, booked_entries(member, withdrawals, self.currency, self.fx_conversion, self.country)):
            if item.month not in months:
                continue
            entry = item.entry
            if self.average_cost and entry.income_type in _GAIN_TYPES and entry.source == "brokerage_sale":
                continue
            amount = item.amount
            if entry.income_type == IncomeType.SS_BENEFIT and self.taxes_public_pensions:
                gross = entry.amount_in(self.currency, fx, field="gross")
                amount = gross
                if entry.source_country == self.country:
                    pension += gross
            if item.month in resident:
                amount *= residence_inclusion(self.country, entry)
            income += amount
            if entry.source_country not in (None, self.country):
                foreign += amount
            if by_source is not None:
                key = (income_category(entry), entry.source_country or self.country)
                by_source[key] = by_source.get(key, 0.0) + amount
        fx_gain = self.fx_gain(member, year) if self.fx_gain_rule is not None and months else 0.0
        if fx_gain:
            income += fx_gain
            if by_source is not None:
                by_source[("other", self.country)] = by_source.get(("other", self.country), 0.0) + fx_gain
        for country, amount in growth.items():
            income += amount
            foreign += amount
            if by_source is not None:
                by_source[("other", country)] = by_source.get(("other", country), 0.0) + amount
        gains = 0.0
        if self.average_cost:
            for country, amount in self.basis(member.model).gains_by_source(member, year, months).items():
                gains += amount
                income += amount
                if country not in (None, self.country):
                    foreign += amount
                if by_source is not None:
                    key = ("capital_gains", country or self.country)
                    by_source[key] = by_source.get(key, 0.0) + amount
        return income, foreign, pension, gains

    def figures(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> ZYReturn:
        (member,) = unit.members
        by_source = {} if self.foreign_tax_credit is not None or self.foreign_income_exclusion is not None else None
        income, foreign, pension, gains = self._income(member, unit, inputs, year, by_source)
        deduction = min(max(0.0, income), deductible_contributions(member, self, year))
        taxable = income - deduction
        excluded = self._excluded(member, year, by_source)
        if excluded:
            tax = self.foreign_income_exclusion.tax(zy_tax, taxable - excluded, excluded)
        else:
            tax = zy_tax(taxable)
        limit = tax - zy_tax(taxable - foreign)
        transferred = float(inputs.household.get("credit_transfer_in", 0.0)) if inputs.household else 0.0
        own = self.personal_credit
        if own and self.prorate_part_year:
            own = own * len(self._taxed_months(member, year)) / 12
        personal = min(tax, own + transferred) if self.personal_credit else 0.0
        after = tax - personal
        foreign_tax = sum(inputs.foreign_tax.values())
        figures = None
        if self.foreign_tax_credit is not None:
            figures = self._credit(member, year, inputs, after, taxable - excluded, by_source, excluded)
            limit, credit = figures.limit, figures.credit
        else:
            credit = min(foreign_tax, max(0.0, min(limit, after)))
        region = self._region(member, year)
        surtax = max(0.0, after - credit) * ZY_SURTAX_PCT[region] / 100 if region in ZY_SURTAX_PCT else 0.0
        recovery = 0.0
        if self.pension_recovery is not None and pension > 0:
            threshold, pct = self.pension_recovery
            recovery = min(pension, max(0.0, income - threshold) * pct / 100)
        deemed = sum(gain for _, gain in self.deemed(member.model).get((member.unique_id, year), ()))
        departure = max(0.0, deemed) * self.departure_tax_pct / 100 if self.departure_tax_pct is not None else 0.0
        profile = member.profiles.get(self.country)
        withheld = profile.withheld.get(year, 0.0) if isinstance(profile, ZYProfile) else 0.0
        return ZYReturn(
            income=income,
            foreign_income=foreign,
            tax=tax,
            foreign_tax=foreign_tax,
            credit_limit=limit,
            credit=credit,
            deduction=deduction,
            personal_credit=personal,
            credit_transferred_in=min(transferred, max(0.0, personal - self.personal_credit)),
            region=region,
            surtax=surtax,
            pension_recovery=recovery,
            deemed_gain=deemed,
            departure_tax=departure,
            pool_gains=gains,
            withheld=withheld,
            excluded=excluded,
            credit_carried_back=0.0 if figures is None else figures.carried_back,
            credit_figures=figures,
            by_source=by_source,
        )

    def _excluded(self, member, year: int, by_source) -> float:
        """The foreign earned income the elected exclusion leaves out (0 without the election)."""
        exclusion = self.foreign_income_exclusion
        if exclusion is None or not exclusion.elected(member, self.country, year):
            return 0.0
        earned = sum(
            amount
            for (category, source), amount in by_source.items()
            if category in exclusion.categories and source != self.country
        )
        abroad = sum(s.months for s in self.connections(member, year) if s.kind is CITIZEN_ABROAD)
        return exclusion.excluded(earned, year, abroad)

    def _credit(self, member, year, inputs, tax, income, by_source, excluded):
        """The foreign tax credit against ``tax`` (after the personal credit) on ``income``: foreign-source income by
        category (less the excluded wages), with the income a treaty re-sources, against the foreign tax passed in and
        a citizenship country's tax on its own source income at the treaty's cap (``TaxInputs.source_caps``)."""
        ftc = self.foreign_tax_credit
        foreign_income: dict = {}
        for (category, source), amount in by_source.items():
            if source != self.country:
                basket = ftc.category_of(category)
                foreign_income[basket] = foreign_income.get(basket, 0.0) + amount
        if excluded:
            basket = ftc.category_of("wages")
            foreign_income[basket] = foreign_income.get(basket, 0.0) - excluded
        for category, amount in inputs.resourced.items():
            basket = ftc.category_of(category)
            foreign_income[basket] = foreign_income.get(basket, 0.0) + amount
        paid = [(category, amount) for (_country, category), amount in inputs.foreign_tax.items()]
        for (country, category), cap in inputs.source_caps.items():
            paid.append((category, by_source.get((category, country), 0.0) * cap / 100))
        if excluded:
            before: dict = {}
            for (category, source), amount in by_source.items():
                if source != self.country:
                    before[category] = before.get(category, 0.0) + amount
            paid = self.foreign_income_exclusion.creditable(paid, before, excluded, ftc.category_of)
        foreign_tax = ftc.by_category(paid)
        return ftc.figure(
            tax=tax,
            income=income,
            foreign_income=foreign_income,
            foreign_tax=foreign_tax,
            profile=member.profiles.get(self.country),
            year=year,
        )

    def _region(self, member, year: int) -> "str | None":
        """The region of ``member``'s last month living in ZY this year (None: none, or not a region)."""
        months = resident_months(member, year, self.country)
        if not months:
            return None
        return member.residence_at(year, max(months)).region

    def compute(self, unit, year, inputs):
        (member,) = unit.members
        figures = self.figures(unit, year, inputs)
        total = figures.tax - figures.personal_credit - figures.credit + figures.surtax + figures.other_taxes
        rate = next(rate for low, high, rate in ZY_BRACKETS if figures.income - figures.deduction < high)
        return TaxResult(
            self.country,
            year,
            self.currency,
            income_tax_national=figures.tax,
            income_tax_regional=figures.surtax,
            credits_nonrefundable_used=figures.personal_credit,
            foreign_tax_credit=figures.credit,
            other_taxes=figures.other_taxes,
            credits_refundable=figures.credit_carried_back,
            total=total,
            withheld=figures.withheld,
            balance_due=total - figures.withheld - figures.credit_carried_back,
            marginal_rate=rate,
            by_member={member.unique_id: total},
            detail=figures,
            taxed_by_source=figures.taxed_by_source(self._category_of),
        )

    def _category_of(self, category: str) -> str:
        return self.foreign_tax_credit.category_of(category) if self.foreign_tax_credit is not None else "general"

    def household_pass(self, units, year, inputs):
        """Move the part of one spouse's personal credit their own tax cannot use to the other spouse."""
        if not self.personal_credit or len(units) != 2:
            return None
        (first,), (second,) = units[0].members, units[1].members
        if first.spouse is not second:
            return None
        unused = []
        for unit, unit_inputs in zip(units, inputs, strict=True):
            (member,) = unit.members
            income = self._income(member, unit, unit_inputs, year)[0]
            taxable = income - min(max(0.0, income), deductible_contributions(member, self, year))
            unused.append(max(0.0, self.personal_credit - zy_tax(taxable)))
        return [{"credit_transfer_in": unused[1]}, {"credit_transfer_in": unused[0]}]

    def pays_during_year(self, unit, year):
        return self.settles_next_year

    def settle(self, unit, year, inputs, *, paid_as_you_go):
        (member,) = unit.members
        result = self.compute(unit, year, inputs)
        self.settled[(year, member.unique_id)] = (result, inputs)
        if self.log is not None:
            self.log.append((self.country, "settle", year, member.unique_id))
        if result.detail.credit_figures is not None:
            self.foreign_tax_credit.record(member.connect_country(self.country), year, result.detail.credit_figures)
        line = BillLine(result.balance_due, FlowKind.TAX, member, f"{year} ZY income tax", sink="ZY: revenue")
        return YearEndSettlement(self.currency, result.balance_due, [line], result=result)

    def household_benefits(self, units, year, household):
        """The child benefit for ``year`` (see the module docstring), once per family: twelve monthly payments from
        next July to the parent with the lower id, on both parents' ZY income."""
        payments = []
        for unit in units:
            payments += self._child_benefit(unit, year)
        return payments

    def benefit_recipient(self, payment, recipient, when):
        """A payment is made only while the family lives in ZY that month; after the recipient's death, to the
        surviving spouse."""
        payee = recipient
        if payee.is_deceased:
            payee = getattr(recipient, "spouse", None)
        if payee is None or payee.is_deceased or payee.residence_at(*when).country != self.country:
            return None
        return payee

    def _child_benefit(self, unit, year):
        if self.child_benefit is None:
            return []
        (member,) = unit.members
        if 12 not in resident_months(member, year, self.country):
            return []
        spouse = member.spouse if member.spouse is not None and not member.spouse.is_deceased else None
        if spouse is not None and spouse.unique_id < member.unique_id:
            return []
        parents = [member] if spouse is None else [member, spouse]
        children = {id(child): child for parent in parents for child in parent.children}
        under_18 = sum(1 for child in children.values() if year - child.birth_year < 18)
        if not under_18:
            return []
        per_child, threshold, pct = self.child_benefit
        family = sum(self._income(parent, unit, TaxInputs(), year)[0] for parent in parents)
        annual = max(0.0, per_child * under_18 - max(0.0, family - threshold) * pct / 100)
        if annual <= 0:
            return []
        start, length = self.calendar.benefit_years[0]
        payments = []
        for offset in range(length):
            index = (start - 1) + offset
            when = (year + 1 + index // 12, index % 12 + 1)
            payments.append(ScheduledPayment("zy_child_benefit", when, annual / length, member.unique_id))
        return payments

    # -- pay and withdrawals ----------------------------------------------------------------------------

    def withholds_from(self, job):
        return False

    def payroll(self, job, pay):
        return []

    def withholding(self, job, pay):
        return WithheldTax()

    def instalments(self, unit, year, month):
        return []

    def withdrawal_withholding(self, account, amount, *, required=False):
        """20% of a ``zy_rrsp`` withdrawal that is not a required minimum."""
        if required or account.kind.code not in _WITHHELD_KINDS:
            return []
        tax = amount * ZY_WITHHOLDING_PCT / 100
        return [PayrollItem("withholding", tax, system=self.country, sink="ZY: revenue", description="ZY tax withheld")]

    def record_withholding(self, job, items):
        """Keep the tax withheld from withdrawals, by year, for the return, in ZYD: each item is in the payer's
        currency, converted at this month's rate."""
        owner = getattr(job, "owner", None) or job.person
        profile = owner.connect_country(self.country)
        if not isinstance(profile, ZYProfile):
            return
        year = owner.model.year
        withheld = in_system_currency(self, job, sum(item.employee for item in items))
        profile.withheld[year] = profile.withheld.get(year, 0.0) + withheld

    def treatment(self, kind, person, year):
        """ZY's own view (:mod:`.treatments`), else a treaty's recognition of the kind's class, else the foreign
        account default when configured."""
        return self.treatment_and_source(kind, person, year)[0]

    def treatment_and_source(self, kind, person, year):
        return foreign_treatment(
            self.country, kind, person, zy_treatment(kind, person, year), self.foreign_account_default
        )

    def treatment_source(self, kind, person, year):
        return self.treatment_and_source(kind, person, year)[1]

    def fx_gains(self, member, year: int) -> list:
        """The year's exchange gains, in ZYD, on repaying each of ``member``'s loans in another currency: the year's
        principal repaid (with a payoff at a sale, and the old loan at a refinance) at the rate of the month it was
        borrowed less at the year's average rate."""
        from ...base_classes import Loan

        model = member.model
        gains = []
        for agent in model.agents:
            if not isinstance(agent, Loan) or agent.person is not member or agent.currency == self.currency:
                continue
            repaid = [
                (when, principal) for when, principal in agent.principal_repaid_by_origination.items() if principal > 0
            ]
            if not repaid:
                continue
            average = model.fx.annual_average(agent.currency, self.currency, year)
            gain = 0.0
            for when, principal in repaid:
                borrowed = when or (model.start_year, model.start_month)
                gain += principal * (model.fx.rate(agent.currency, self.currency, *tuple(borrowed)) - average)
            gains.append(gain)
        return gains

    def fx_gain(self, member, year: int) -> float:
        """The year's taxable exchange gain (negative: a deductible loss) under :attr:`fx_gain_rule`."""
        return self.fx_gain_rule.taxable_amount(self.fx_gains(member, year))

    def _default_growth(self, member, year, months) -> dict:
        """The year's growth of ``member``'s accounts ZY taxes by its foreign-account default (prorated by the months
        ZY taxes them), in ZYD by the account's country."""
        if self.foreign_account_default is None or not months:
            return {}
        growth: dict = {}
        for account in member.registered_accounts:
            if self.treatment_source(account.kind, member, year) != "default":
                continue
            amount = annual_growth(account) * len(months) / 12
            if account.currency != self.currency:
                amount = member.model.fx.convert(amount, account.currency, self.currency)
            growth[account.kind.country] = growth.get(account.kind.country, 0.0) + amount
        return growth

    def capital_gain(self, disposition, person):
        """ZY's gain on a disposition of a brokerage account: its value less its average-cost pool (None for anything
        else)."""
        if disposition.holding is None:
            return None
        return self.basis(person.model).gain(disposition, person)

    def pools(self, model) -> dict:
        """ZY's average-cost pools in ``model``, ``id(account) -> [account, cost]`` in ZYD (the basis record's)."""
        return self.basis(model).pools

    # -- basis ----------------------------------------------------------------------------------------

    def record_basis(self, change):
        """Keep ZY's average-cost pool of the account (created at the engine's basis when first seen;
        :class:`~life_model.cross_border.PoolBasis`)."""
        self.basis(change.account.model).record(change)

    def prospective_gain(self, account, amount):
        """The gain a sale of ``amount`` would have on the account's pool, with ``average_cost`` (None without it: ZY taxes
        the engine's gain)."""
        return self.basis(account.model).prospective_gain(account, amount) if self.average_cost else None

    # -- moves ----------------------------------------------------------------------------------------

    def on_emigrate(self, person, month):
        """Record the call; with a departure tax, deem every brokerage account sold at its value
        (:class:`~life_model.cross_border.DeemedDisposition`)."""
        self._record_move("emigrate", person, month)
        if self.departure_tax_pct is None:
            return
        deemed = self.deemed(person.model)
        for _account, gain in DeemedDisposition().apply(self, person, month, self.basis(person.model)):
            deemed.setdefault((person.unique_id, month[0]), []).append((month[1], gain.amount))

    def on_immigrate(self, person, month):
        """Record the call; with a departure tax or ``steps_up_on_arrival``, reset ZY's cost of every brokerage account
        to its value (:class:`~life_model.cross_border.BasisReset`)."""
        self._record_move("immigrate", person, month)
        if self.departure_tax_pct is None and not self.steps_up_on_arrival:
            return
        BasisReset().apply(person, month, self.basis(person.model))

    def _record_move(self, hook, person, month):
        self.moves.append((hook, tuple(month), person.unique_id))
        if self.log is not None:
            self.log.append((self.country, hook, tuple(month), person.unique_id))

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

    def covered_earnings(self, job, wages, items=(), *, kind="wages"):
        """None: the ZY pension counts years of residence, not earnings."""
        return []

    def region_packs(self, unit, year):
        """The head's ZY provinces this year, each with its months and its surtax percent (0 for none) as the pack."""
        head = unit.members[0]
        months: dict[str, list[int]] = {}
        for month in sorted(resident_months(head, year, self.country)):
            region = head.residence_at(year, month).region
            if region is not None:
                months.setdefault(region, []).append(month)
        return [
            RegionPack(self.country, region, tuple(found), ZY_SURTAX_PCT.get(region, 0.0))
            for region, found in months.items()
        ]

    def housing_items(self, home, person, year):
        """With :attr:`home_exemption`, a sale of ``home`` exempts up to :data:`ZY_HOME_EXEMPTION` of its gain; ZY
        allows no mortgage interest."""
        if not self.home_exemption or home is None:
            return HousingItems()
        return HousingItems(sale_exclusion=ZY_HOME_EXEMPTION)

    def home_sale_shares(self, home, gain, year):
        """With :attr:`split_home_gains`, half of a couple's ``gain`` and of the exemption for each spouse."""
        whole = super().home_sale_shares(home, gain, year)
        if not self.split_home_gains or home.person.spouse is None:
            return whole
        return [HomeSaleShare(who, gain / 2, whole[0].exclusion / 2) for who in (home.person, home.person.spouse)]

    def pension_exclusion(self, pension):
        """The employee's basis recovered evenly over :data:`ZY_PENSION_RECOVERY_PAYMENTS` payments."""
        return pension.employee_basis / ZY_PENSION_RECOVERY_PAYMENTS

    def mortgage_grandfather_month(self, mortgage):
        """:data:`ZY_GRANDFATHER_MONTH`."""
        return ZY_GRANDFATHER_MONTH

    def estate_tax(self, estate):
        if self.log is not None:
            self.log.append((self.country, "estate_tax", estate.decedent.unique_id, estate.gross_value))


def full_zy_system(**kwargs) -> ZYTaxSystem:
    """ZY's system with every optional rule on (the module docstring's full-pack values)."""
    kwargs.setdefault("personal_credit", ZY_PERSONAL_CREDIT)
    kwargs.setdefault("taxes_public_pensions", True)
    kwargs.setdefault("pension_recovery", ZY_PENSION_RECOVERY)
    kwargs.setdefault("child_benefit", ZY_CHILD_BENEFIT)
    kwargs.setdefault("average_cost", True)
    kwargs.setdefault("departure_tax_pct", ZY_DEPARTURE_TAX_PCT)
    return ZYTaxSystem(**kwargs)


#: ZY's transfer tax at closing and its probate fee, percent (of the price, and of the estate in ZY).
ZY_TRANSFER_TAX_PCT = 2.0
ZY_PROBATE_PCT = 1.5
#: ZY's mortgage default insurance: this percent of the loan, added to its principal, when the down payment is under
#: 20% of the price.
ZY_MORTGAGE_INSURANCE_PCT = 4.0
#: The most a ZY lender's own fee, which a new mortgage can lend with the price, is, in percent of the rest of the loan.
ZY_FINANCED_FEE_PCT = 2.0
#: The loan-to-value percents (of the original value) at which ZY's mortgage insurance is cancelled and terminated.
ZY_MORTGAGE_INSURANCE_LTV = (75.0, 70.0)
#: A ZY mortgage originated in or before this month keeps its balance grandfathered (``Mortgage.grandfathered_cap``).
ZY_GRANDFATHER_MONTH = (2010, 6)


@dataclass(eq=False)
class ZYPropertyRules(PropertyRulesDefaults):
    """ZY's property rules (see the module docstring): a 2% transfer tax, 1.5% probate and a 4% mortgage insurance
    premium added to the principal below 20% down."""

    log: "list | None" = None

    country = "ZY"
    currency = "ZYD"
    financed_fee_pct = ZY_FINANCED_FEE_PCT

    def transfer_tax(self, home, price):
        return Charge(price * ZY_TRANSFER_TAX_PCT / 100, self.currency, "ZY: land transfer tax", "ZY transfer tax")

    def financed_premium(self, home, price, loan):
        """4% of ``loan`` when the down payment (``price - loan``) is under 20% of ``price``."""
        if loan <= 0 or price - loan >= price * 0.2:
            return None
        premium = loan * ZY_MORTGAGE_INSURANCE_PCT / 100
        return Charge(premium, self.currency, "ZY: mortgage insurer", "ZY mortgage insurance premium")

    def upfront_insurance_months(self, fee, loan, made):
        """A lender's fee of 1% or more insures the loan for two years."""
        return 24 if fee >= loan * 0.01 else None

    def mortgage_insurance_ltv(self, home):
        """:data:`ZY_MORTGAGE_INSURANCE_LTV`."""
        return ZY_MORTGAGE_INSURANCE_LTV

    def probate(self, estate_in_country):
        if self.log is not None:
            self.log.append((self.country, "probate", estate_in_country.value))
        fee = estate_in_country.value * ZY_PROBATE_PCT / 100
        return Charge(fee, self.currency, "ZY: probate court", "ZY probate fee") if fee > 0 else None


def zy_country(
    system: "ZYTaxSystem | None" = None, property_rules: "ZYPropertyRules | None" = None, *, pensions=None
) -> Country:
    """ZY's registry entry, with ``system`` (or a fresh :class:`ZYTaxSystem`) and ``property_rules`` (or fresh
    :class:`ZYPropertyRules`); ``pensions`` are public pension programs listed after :data:`ZY_PENSION`."""
    return Country(
        code="ZY",
        name="Whyland",
        currency=ZY_CURRENCY,
        region_field="province",
        regions=ZY_REGIONS,
        tax_system=system or ZYTaxSystem(),
        account_kinds=ZY_ACCOUNT_KINDS,
        public_pensions=(ZY_PENSION, *(pensions or ())),
        property_rules=property_rules or ZYPropertyRules(),
        profile_factory=ZYProfile,
        config_model=StubConfigModel,
        aliases=ZY_ALIASES,
        check_region=zy_check_region,
        frame_columns=ZY_FRAME_COLUMNS,
        spec_fragment=_zy_fragment,
    )


def zy_check_region(model, region: str) -> None:
    """Refuse a residence in a province ZY lists but does not simulate (:data:`ZY_UNSIMULATED_REGIONS`)."""
    if region in ZY_UNSIMULATED_REGIONS:
        raise ValueError(f"ZY province {region!r} is not simulated")


def zy_residents(model) -> int:
    """The people living in ZY at the year end (the ``ZY Residents`` column)."""
    from ...people.person import Person

    return sum(
        1
        for agent in model.agents
        if isinstance(agent, Person) and not agent.is_deceased and agent.residence.country == "ZY"
    )


#: ZY's own model-frame column: a count captured at each year end of a model that involves ZY.
ZY_FRAME_COLUMNS = (
    FrameColumn(
        "ZY Residents", "People living in ZY at the year end.", country="ZY", capture=zy_residents, money=False
    ),
)


def _zy_fragment():
    """ZY's test spec fragment (``Country.spec_fragment``: :func:`~.accounts.stub_fragment`)."""
    return stub_fragment("ZY")


def register_zy(
    case: unittest.TestCase,
    *,
    system: "ZYTaxSystem | None" = None,
    fragment: bool = False,
    property_rules: "ZYPropertyRules | None" = None,
    pensions=None,
) -> Country:
    """Register ZY until ``case`` cleans up; with ``fragment``, the spec fragment its ``Country.spec_fragment`` gives
    too (its registered account kinds, :func:`~.accounts.stub_fragment`)."""
    country = register_country(zy_country(system, property_rules, pensions=pensions), test_only=True)
    case.addCleanup(unregister_country, "ZY")
    if fragment:
        from ...spec import fragments

        fragments.register_fragment(country.spec_fragment(), test_only=True)
        case.addCleanup(fragments.unregister_fragment, "ZY")
    return country
