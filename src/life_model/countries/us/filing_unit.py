# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. filing unit: one federal and state return, and the code that figures it.

:class:`USFilingUnit` is a U.S. :class:`~life_model.tax_system.FilingUnit`'s ``state``. It holds the members
on the return (a single filer, a married couple filing jointly, a survivor with a spouse who died this year)
and their filing status, and owns the U.S. return: AGI, the deductions and SALT, the taxable share of Social
Security, the part-year state allocation, capital-loss netting, :meth:`USFilingUnit.get_income_taxes_due`,
the Form 2210 figures and the payments summary, and the year-end records and tax lines settlement pays.

:func:`us_filing_units` groups the people the U.S. taxes into returns with their statuses
(``USTaxSystem.filing_units``). A U.S. household's payment unit
(:class:`~life_model.people.payment_unit.PaymentUnit`) holds exactly the people of its one U.S. filing unit,
and the payment unit's waterfall draws in the order :func:`~life_model.people.payment_unit.members_in_draw_order`
gives, which the prospective penalties here follow.
"""

import datetime
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from dataclasses import replace
from functools import partial, wraps
from typing import TYPE_CHECKING

from ...ledger import FlowKind
from ...model import Event, EventKind
from ...people.payment_unit import BillLine, members_in_draw_order
from ...tax.income import IncomeType, preserved_income
from ...tax_system import FilingUnit, YearEndSettlement
from . import person_rules, regions
from .accounts import federal_retirement_age
from .ages import age_at_year_end, attained_age
from .earlier_income import household_of
from .income_rules import (
    CAPITAL_LOSS_CARRYFORWARD_SOURCE,
    CAPITAL_LOSS_DEDUCTION_SOURCE,
    CAPITAL_LOSS_NETTING_SOURCE,
    CHARITABLE_DISTRIBUTION_SOURCE,
    US_TAX_CURRENCY,
    add_deduction,
    capital_gains_by_month,
    early_distributions,
    employer_plan_income,
    federal_deductions_by_month,
    ledger_benefit_test_income,
    ledger_fica_wages,
    ledger_ordinary_taxable,
    ledger_preferential_income,
    ledger_retirement_income,
    ledger_social_security_benefits,
    ledger_taxable_social_security,
    main_home_gains,
    net_investment_income,
    old_age_benefits,
    set_net_operating_loss,
    set_taxable_social_security,
    special_distributions,
)
from .joint_return import record_separate_taxes
from .prior_year_tax import last_years_returns, parts_of_joint_tax
from .profile import us_profile, us_record
from .tax.deductions import (
    additional_standard_deduction,
    charitable_deduction,
    deductible_mortgage_insurance,
    salt_cap,
    senior_deduction,
)
from .tax.federal import FilingStatus, capital_loss_limit, get_federal_standard_deduction
from .tax.fica import medicare_tax, social_security_tax
from .tax.household import (
    DeductionPlan,
    dependent_counts,
    finish_federal,
    has_dependent_child,
    plan_deductions,
    post_projected_deductions,
    post_year_end_adjustments,
    qualifies_for_head_of_household,
    record_year_end,
    refigure_income_limited_deductions,
    se_profits,
    ss_wages,
)
from .tax.net_operating_loss import SOURCE as NET_OPERATING_LOSS_SOURCE
from .tax.net_operating_loss import net_operating_loss_deduction
from .tax.return_record import TaxReturn, build_tax_return
from .tax.self_employment import self_employment_tax
from .tax.state import StateHousehold, StateMember, StateSpouse, StateTaxDetail
from .tax.tax import TaxesDue, compute_taxes

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from ...people.person import Person
    from .tax.payments import EstimatedPayments, Form2210

__all__ = ["USFilingUnit", "status_alone", "tax_for_estimates", "unmarried_status", "us_filing_units"]


def _pays_during_year(member: "Person") -> bool:
    """A member who withholds (a job with a withholding policy), pays estimates or has paid any tax for a year."""
    record = us_record(member)
    if getattr(record, "estimated_payments", None) is not None or getattr(record, "tax_payments", None):
        return True
    return any(getattr(job, "withholding", None) is not None for job in member.jobs)


def status_alone(year: int, *, child: bool, relative: bool, spouse_death_year: int | None = None) -> FilingStatus:
    """The filing status in ``year`` of somebody unmarried: with a dependent ``child``, a qualifying surviving spouse in the two
    years after the year their spouse died (IRC §2(a)); else, with a child or a ``relative`` who qualifies them, head of household
    (§2(b)); else single."""
    if child and spouse_death_year is not None and spouse_death_year < year <= spouse_death_year + 2:
        return FilingStatus.QUALIFYING_SURVIVING_SPOUSE
    return FilingStatus.HEAD_OF_HOUSEHOLD if child or relative else FilingStatus.SINGLE


def unmarried_status(member: "Person") -> "FilingStatus | None":
    """Qualifying surviving spouse or head of household for an unmarried member (:func:`status_alone`), else None (single).
    A spouse's death counts only when the two could have made a joint return for that year (§2(a)(2)(B))."""
    death_year = getattr(member, "spouse_death_year", None)
    if death_year is not None and not _could_file_jointly(member, getattr(member, "late_spouse", None), death_year):
        death_year = None
    status = status_alone(
        member.model.year,
        child=has_dependent_child(member),
        relative=any(qualifies_for_head_of_household(d) for d in getattr(member, "qualifying_relatives", ())),
        spouse_death_year=death_year,
    )
    return None if status is FilingStatus.SINGLE else status


def _could_file_jointly(member: "Person", spouse: "Person | None", year: int) -> bool:
    """Whether a joint return of ``member`` and their late ``spouse`` could have been made for ``year`` (§2(a)(2)(B); None: a spouse
    who died before the run, taken to be no non-resident alien)."""
    if spouse is None or not member.model.multi_country:
        return True
    from .cross_border import joint_filing_allowed

    return joint_filing_allowed(member, spouse, year)


#: The least a smaller deduction must save to be taken, half a cent: less is floating-point residue.
_LEAST_SAVING = 0.005

#: The ``source`` of the income, besides pay and pensions, that comes every month (a self-employed plan's deduction comes
#: with the month's profit).
_MONTHLY_SOURCES = frozenset({"bank_interest", "disability_benefits", "rmd", "self_employed_plan"})

#: The ``source`` of the income that adds up over the year rather than coming in equal months: withdrawals that pay the
#: bills and required withdrawals (which can be paid early).
_CUMULATIVE_SOURCES = frozenset({"401k", "ira", "rmd"})

#: The ``source`` of the deductions for contributions made at the owner's choice, with the person's accounts that take
#: them: a projection counts on those of the months to come only as far as every month has had one.
_CONTRIBUTION_DEDUCTIONS = {"ira_deduction": "traditional_iras", "hsa_deduction": "hsas"}

#: The income that capital losses are set against.
_CAPITAL_GAIN_TYPES = (IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN)

#: The ``source`` of what a projected year has once: the deductions above, whose months to come are figured apart, a net
#: capital loss after the year's limit, what losses of earlier years take off, and a gift straight from an IRA.
_YEARLY_SOURCES = frozenset(
    {
        *_CONTRIBUTION_DEDUCTIONS,
        CAPITAL_LOSS_DEDUCTION_SOURCE,
        CAPITAL_LOSS_CARRYFORWARD_SOURCE,
        NET_OPERATING_LOSS_SOURCE,
        CHARITABLE_DISTRIBUTION_SOURCE,
    }
)


def regular_share(entry) -> float:
    """The share of an income entry that comes every month: a paycheck or business profit without its bonus, while the
    job lasts, a pension's or annuity's periodic payment, a public pension or disability benefit, a required withdrawal,
    bank interest. 0 for anything else (a stock vest, a severance, a gain, another withdrawal)."""
    attributes = entry.attributes or {}
    if entry.source == "schedule_c" or (entry.source == "wages" and "gross" in attributes):
        gross = attributes.get("gross", entry.amount)
        if not gross or getattr(entry.origin, "retired", False):
            return 0.0
        return 1 - attributes.get("bonus", 0.0) / gross
    if entry.source == "annuity":
        return 1.0 if getattr(entry.origin, "is_annuitized", False) else 0.0
    if entry.income_type is IncomeType.PENSION:
        return 0.0 if attributes.get("payment") == "lump_sum" else 1.0
    return 1.0 if entry.income_type is IncomeType.SS_BENEFIT or entry.source in _MONTHLY_SOURCES else 0.0


def _deductions_to_come(member: "Person", source: str) -> float:
    """The deductions of ``source`` (:data:`_CONTRIBUTION_DEDUCTIONS`) that ``member``'s contributions of the rest of the
    year will bring if they go on as they have: in each month, the least that the months before this one have had (in the
    first month of the year, this one's), within what the year's limit leaves. A contribution made at once has none."""
    model = member.model
    by_month: dict[int | None, float] = {}
    for entry in member.income.legacy_entries():
        if entry.source == source:
            by_month[entry.month] = by_month.get(entry.month, 0.0) - entry.amount
    if not by_month or member.is_deceased:
        return 0.0
    first, month = model.first_month_of_year, model.month
    monthly = min(by_month.get(earlier, 0.0) for earlier in (range(first, month) if month > first else (month,)))
    if monthly <= 0:
        return 0.0
    to_come = monthly * (12 - month) + max(0.0, monthly - by_month.get(month, 0.0))
    room = max(
        (a.projected_contribution_room() for a in getattr(member, _CONTRIBUTION_DEDUCTIONS[source])), default=0.0
    )
    return min(to_come, room)


def us_filing_units(people: "list[Person]", year: int, household=None) -> "list[FilingUnit]":
    """Group ``people`` into U.S. returns for ``year`` (the model's current year), with their filing statuses.

    Without a ``household`` (a payment unit built directly) the people file one return with the first person's
    ``filing_status``. In a household, a married-filing-jointly member and their spouse (when both are among
    ``people``) file one joint return; every other member files their own (the status only — the person's own
    ``filing_status`` is untouched):

    * QUALIFYING_SURVIVING_SPOUSE in the two years after the year their spouse died, while a dependent
      child (a qualifying child: under 19, or a student under 24) lives with them (IRC §2(a));
    * HEAD_OF_HOUSEHOLD with a dependent child or a qualifying relative who qualifies (a supported
      parent wherever they live, another relative living with them; IRC §2(b)), and in a model with more than one
      country for a married member whose spouse is a non-resident alien (treated as unmarried, §2(b)(2)(B));
    * SINGLE otherwise. When the config carries no head_of_household data the deduction/brackets fall
      back to single.

    A spouse who died this year while the survivor files jointly is on the survivor's return, unless either was a non-resident alien
    (IRC §6013(a)(1)): then each has a separate return, as two who live do. Anyone else who died this
    year files a final return of their own (IRC §6012(b)(1)): separate for one who was married, else single, since their
    children live with whoever they passed to at the year's end.

    In a model with more than one country, each person's U.S. view of their income is installed
    (:func:`~life_model.countries.us.cross_border.install_views`), a couple with a non-resident alien spouse files
    separately unless the joint-filing election is made, and a return whose members' year crosses the border carries
    its :class:`~life_model.countries.us.cross_border.USReturnAbroad`.
    """
    people = list(people)
    multi_country = bool(people) and people[0].model.multi_country
    if multi_country:
        from .cross_border import install_views

        install_views(people)
    if household is None:
        return [
            _with_abroad(USFilingUnit(people, us_profile(people[0]).filing_status), year, multi_country).filing_unit(
                year
            )
        ]
    units: list[FilingUnit] = []
    seen = set()
    for member in people:
        if member.unique_id in seen:
            continue
        spouse = member.spouse
        if member.is_deceased and spouse is not None and spouse.unique_id in seen:
            # The survivor (grouped first) files without them: separately, or jointly with a new spouse.
            seen.add(member.unique_id)
            final = USFilingUnit([member], FilingStatus.MARRIED_FILING_SEPARATELY)
            units.append(_with_abroad(final, year, multi_country).filing_unit(year))
            continue
        joint = (
            us_profile(member).filing_status == FilingStatus.MARRIED_FILING_JOINTLY
            and spouse is not None
            and spouse in people
        )
        if joint and multi_country:
            from .cross_border import joint_filing_allowed

            joint = joint_filing_allowed(member, spouse, year)
        if joint:
            members = [member, spouse]
            status = us_profile(member).filing_status
        elif (
            us_profile(member).filing_status == FilingStatus.MARRIED_FILING_JOINTLY
            and spouse is not None
            and spouse in people
        ):
            members = [member]
            status = _apart_from_nonresident(member, year)
        else:
            members = [member]
            status = us_profile(member).filing_status
            if status == FilingStatus.SINGLE:
                status = unmarried_status(member) or status
                if status is not FilingStatus.SINGLE and multi_country:
                    from ...tax_system import NONRESIDENT
                    from .cross_border import us_kinds

                    if NONRESIDENT in us_kinds(member, year):
                        # A dual-status return cannot use the head of household column (Pub. 519).
                        status = FilingStatus.SINGLE
            decedent = getattr(member, "deceased_spouse_this_year", None)
            if (
                decedent is not None
                and decedent.is_deceased
                and us_profile(member).filing_status == FilingStatus.MARRIED_FILING_JOINTLY
                and decedent not in members
            ):
                if _could_file_jointly(member, decedent, year):
                    members.append(decedent)
                else:
                    status = _apart_from_nonresident(member, year)
        seen.update(m.unique_id for m in members)
        units.append(_with_abroad(USFilingUnit(members, status), year, multi_country).filing_unit(year))
    return units


def _apart_from_nonresident(member: "Person", year: int) -> FilingStatus:
    """The status of ``member`` of a married couple who may not file jointly, since one of them is a non-resident alien: separate, or
    for a member who is none, and counts as unmarried (§2(b)(2)(B)), head of household when they qualify."""
    from ...tax_system import NONRESIDENT
    from .cross_border import us_kinds

    if NONRESIDENT not in us_kinds(member, year) and unmarried_status(member) is FilingStatus.HEAD_OF_HOUSEHOLD:
        return FilingStatus.HEAD_OF_HOUSEHOLD
    return FilingStatus.MARRIED_FILING_SEPARATELY


def _with_abroad(unit: "USFilingUnit", year: int, multi_country: bool) -> "USFilingUnit":
    """``unit`` with its :class:`~life_model.countries.us.cross_border.USReturnAbroad` when a member's year crosses
    the border."""
    if multi_country:
        from .cross_border import USReturnAbroad

        unit.abroad = USReturnAbroad.for_unit(unit)
    return unit


def _reading_steady_income(figure):
    """Figure a return with the members' income ledgers under :meth:`~life_model.tax.income.IncomeLedger.steady_view`: it reads them
    many times and changes nothing but their entries."""

    @wraps(figure)
    def figured(self, *args, **kwargs):
        with ExitStack() as reading:
            for member in self.members:
                if member.income.view is not None:
                    reading.enter_context(member.income.steady_view())
            return figure(self, *args, **kwargs)

    return figured


class USFilingUnit:
    """One U.S. return: its members (the head first), its filing status and the code that figures it.

    ``config`` is the year's parameters and ``state`` the head's U.S. state: the whole return files in the
    head's state (part-year when the head moves; see :meth:`state_income_tax_due`).
    """

    def __init__(self, members: "list[Person]", filing_status: FilingStatus):
        if not members:
            raise ValueError("a U.S. filing unit needs at least one member")
        self.members = members
        self.filing_status = filing_status
        # The year's tax parameters (brackets, deductions, wage base) for this return.
        self.config = members[0].model.year_config
        # A return files in the head's state (part-year when the head moves; spouses' states are ignored).
        self.state = members[0].state
        #: The neutral :class:`~life_model.tax_system.FilingUnit` record whose ``state`` this is.
        self.record: FilingUnit | None = None
        #: The number of times :meth:`get_income_taxes_due` has run on this return (the compute-count guard).
        self.computations = 0
        #: The return's cross-border figures (:class:`~life_model.countries.us.cross_border.USReturnAbroad`) when a
        #: member's year crosses the border; None otherwise.
        self.abroad = None
        #: What the costs paid month by month (mortgage interest, property tax, medical and care costs) are multiplied by:
        #: 1, or twelve over the months simulated while :meth:`_full_year_income` stands for a year the run began within, or
        #: the year's months over those so far while :meth:`_projected_year` stands for the rest of it.
        self.year_over_months = 1.0
        #: Whether :attr:`year_over_months` stands for months to come, which a cost that has ended does not have.
        self.looks_ahead = False
        #: The last netting that left a loss (:meth:`_apply_capital_loss_netting`): each member's gains, the losses they
        #: carried in, and what the return deducts. None without one.
        self._netted_loss: tuple[dict[int, dict[IncomeType, float]], dict[int, float], float] | None = None
        #: The settled return's Form 2210 (:func:`~life_model.countries.us.tax.payments.underpayment_penalty`) as a function
        #: of the date of death (``died``), set by :meth:`_estimated_tax_figures`.
        self.form_2210: Callable[..., Form2210] | None = None

    def filing_unit(self, year: int) -> FilingUnit:
        """This return's :class:`~life_model.tax_system.FilingUnit` record for ``year`` (made once)."""
        if self.record is None:
            self.record = FilingUnit(
                system="US",
                year=year,
                members=tuple(self.members),
                kind=self.filing_status.name.lower(),
                state=self,
            )
        return self.record

    @property
    def living_members(self) -> "list[Person]":
        """Members still alive (a spouse who died this year is on the return but pays no bills)."""
        return [m for m in self.members if not m.is_deceased]

    @property
    def pays_during_year(self) -> bool:
        """Whether the members pay as they go (withholding or estimated payments)."""
        return any(_pays_during_year(m) for m in self.members)

    def _members_for(self, source: str) -> "list[Person]":
        return members_in_draw_order(self.members, source)

    @property
    def taxable_income(self) -> float:
        return sum(person_rules.taxable_income(m) for m in self.members)

    @property
    def preferential_income(self) -> float:
        """Combined long-term capital gains and qualified dividends for the unit."""
        return sum(person_rules.preferential_income(m) for m in self.members)

    @property
    def net_investment_income(self) -> float:
        """The return's §1411 net investment income: one member's loss lowers the others' income."""
        return self._net_investment_income()

    def _net_investment_income(self, previewed_gains: float = 0.0) -> float:
        """:attr:`net_investment_income` with the gains of a sale being sized."""
        return net_investment_income((e for m in self.members for e in m.income.legacy_entries()), previewed_gains)

    @property
    def total_itemized_deductions(self) -> float:
        return sum(person_rules.total_itemized_deductions(m) for m in self.members)

    @property
    def federal_deductions(self) -> float:
        """The larger of the standard deduction for the filing status and the combined itemized deductions."""
        return self.federal_deductions_combined(0.0, 0.0)

    def _prospective_withdrawal_allocation(self, amount: float) -> dict[int, float]:
        """Predict how ``withdraw_from_pretax_accounts`` would split ``amount`` across members.

        Mirrors the withdrawal order exactly (the members' inherited accounts, then members in sequence, each up to
        their combined pre-tax 401k + Traditional IRA balance) without moving any money, so income-dependent
        deductions and early-withdrawal penalties can be evaluated during sizing against the same
        per-member amounts settlement will see.
        """
        allocation = self.prospective_inherited_allocation(amount)
        remaining = amount - sum(allocation.values())
        for member in self._members_for("pretax"):
            # ``amount`` is taxable income: walk each member's taxable capacity (the balance less any
            # basis), which is the balance itself unless a source holds basis.
            inherited = allocation[member.unique_id]
            available = person_rules.pretax_taxable_capacity(member)
            if inherited:
                available -= person_rules.inherited_taxable_capacity(member)
            take = min(remaining, available)
            allocation[member.unique_id] = inherited + take
            remaining -= take
        return allocation

    def prospective_inherited_allocation(self, amount: float) -> dict[int, float]:
        """The part of a prospective pre-tax withdrawal of ``amount`` that comes from each member's inherited accounts,
        which are drawn before anybody's own (``AccountKind.drawn_first``)."""
        allocation: dict[int, float] = {}
        remaining = amount
        for member in self._members_for("pretax"):
            take = min(remaining, person_rules.inherited_taxable_capacity(member))
            allocation[member.unique_id] = take
            remaining -= take
        return allocation

    def federal_deductions_combined(self, additional_income: float = 0.0, state_income_tax_paid: float = 0.0) -> float:
        """Federal deductions with both income-dependent itemized adjustments folded in.

        - The 7.5% medical floor is on the return's AGI, so prospective income (``additional_income``:
          a 401k withdrawal, or the gains of a sale) changes the deduction. Leaving it out would make
          sizing over-estimate the medical deduction, and the shortfall would land as phantom
          year-end debt.
        - The unit's state income tax (``state_income_tax_paid``) enters the head's SALT
          bucket (mirrors ``_record_stats``' head convention), capped at the SALT limit per member.

        With both arguments 0 this is the plain standard-vs-itemized comparison, whose larger side the ``DEFAULT`` flat
        state tax is figured on. The federal return can take the smaller one (:meth:`get_income_taxes_due`); state tax
        does not depend on that choice.
        """
        standard_deduction, itemized, senior = self._deduction_parts(additional_income, state_income_tax_paid)
        return max(standard_deduction, itemized) + senior

    def _deduction_parts(
        self, additional_income: float = 0.0, state_income_tax_paid: float = 0.0
    ) -> tuple[float, float, float]:
        """``(standard, itemized, senior)``: the larger deduction is ``max(standard, itemized) + senior``."""
        standard_deduction, itemized = self._deduction_choice(additional_income, state_income_tax_paid)
        agi = self.agi(additional_income)
        year = self.members[0].model.year
        senior = senior_deduction(self.members, self.filing_status, agi, year, self.config)
        return standard_deduction, itemized, senior

    def _standard_deduction(self, spouse_itemizes: "bool | None" = None) -> float:
        """The return's standard deduction with the §63(f) amount for each member 65+. ``spouse_itemizes`` is for a
        separate return, whose standard deduction is then zero (§63(c)(6)(A)); None asks
        ``person_rules.standard_deduction``, which compares the spouse's two deductions, for somebody who elected one."""
        standard_deduction = get_federal_standard_deduction(self.filing_status, self.config)
        if self.filing_status == FilingStatus.MARRIED_FILING_SEPARATELY:
            if spouse_itemizes is None:
                if us_profile(self.members[0]).filing_status == FilingStatus.MARRIED_FILING_SEPARATELY:
                    standard_deduction = person_rules.standard_deduction(self.members[0])
            elif spouse_itemizes:
                standard_deduction = 0.0
        if self.abroad is not None and self.abroad.dual_status:
            # A non-resident alien in any month of the year takes no standard deduction (Pub. 519).
            standard_deduction = 0.0
        if standard_deduction > 0:
            standard_deduction += additional_standard_deduction(self.members, self.filing_status, self.config)
        return standard_deduction

    def _deduction_choice(self, additional_income: float = 0.0, state_income_tax_paid: float = 0.0):
        """``(standard, itemized)`` for the return (:meth:`_standard_deduction`); itemized includes charity after its
        AGI limits (and the 2026+ floor)."""
        standard_deduction = self._standard_deduction()
        itemized = sum(
            person_rules.itemized_deductions(
                m, include_charitable=False, include_salt=False, include_medical=False, include_mortgage=False
            )
            for m in self.members
        )
        itemized += self.mortgage_interest_deduction()
        itemized += self.mortgage_insurance_deduction(additional_income)
        itemized += self.medical_deduction(additional_income)
        itemized += self.salt_deduction(state_income_tax_paid, additional_income)
        itemized += self.charitable(additional_income).itemized
        return standard_deduction, itemized

    def charitable(self, additional_income: float = 0.0):
        """The return's charitable deduction worksheet (:func:`~life_model.countries.us.tax.deductions.charitable_deduction`)."""
        return charitable_deduction(self.members, self.agi(additional_income), self.filing_status, self.config)

    def medical_deduction(self, additional_income: float = 0.0) -> float:
        """The return's medical deduction: the members' costs above one floor, on the return's AGI."""
        return person_rules.deductible_medical(
            self.members, self.agi(additional_income), self.year_over_months, looks_ahead=self.looks_ahead
        )

    @property
    def _loans_year_over_months(self) -> float:
        """:attr:`year_over_months` for what the loans on the members' homes cost: ahead of the year end, by the payments
        each loan still has to come."""
        if self.looks_ahead:
            return person_rules.home_loans_year_over_paid(self.members)
        return self.year_over_months

    def mortgage_interest_deduction(self) -> float:
        """The return's home mortgage interest: on the members' debts together, within one debt limit."""
        return person_rules.residence_interest(self.members, self.filing_status) * self._loans_year_over_months

    def mortgage_insurance_deduction(self, additional_income: float = 0.0) -> float:
        """The return's deduction for mortgage insurance premiums (from 2026), phased out by its AGI."""
        premiums = person_rules.mortgage_insurance_premiums(
            self.members,
            self.filing_status,
            loans_year_over_months=self._loans_year_over_months,
            year_over_months=self.year_over_months,
            looks_ahead=self.looks_ahead,
        )
        if not premiums:
            return 0.0
        return deductible_mortgage_insurance(premiums, self.filing_status, self.agi(additional_income), self.config)

    def salt_deduction(self, state_income_tax_paid: float = 0.0, additional_income: float = 0.0) -> float:
        """The return's SALT deduction: the members' property taxes plus the unit's state income tax,
        capped once per return at the year's cap (phased down by the return's MAGI from 2025)."""
        property_tax = sum(person_rules.salt_paid(m) for m in self.members)
        if not self.looks_ahead:  # a home still owned already has the whole year's
            property_tax *= self.year_over_months
        paid = state_income_tax_paid + property_tax
        return min(paid, salt_cap(self.filing_status, self.agi(additional_income), self.config))

    def itemized_components(self, state_income_tax_paid: float = 0.0) -> dict[str, float]:
        """Itemized deductions by line for the return (state income tax in the head's SALT, charity
        capped at the return's AGI limit). Reporting only: :meth:`_deduction_choice` is the value used."""
        components = {
            "mortgage_interest": self.mortgage_interest_deduction(),
            "mortgage_insurance": self.mortgage_insurance_deduction(),
            "salt": 0.0,
            "medical": 0.0,
            "unrecovered_annuity_basis": sum(person_rules.unrecovered_annuity_basis(m) for m in self.members),
        }
        components["medical"] = self.medical_deduction()
        components["salt"] = self.salt_deduction(state_income_tax_paid)
        charity = self.charitable()
        # Schedule A line 11 (cash) and line 12 (appreciated property at FMV), each after the 2026+ floor.
        components["charity"] = charity.cash_allowed - charity.floor_cash
        components["charity_noncash"] = charity.property_allowed - charity.floor_property
        return components

    def agi(self, additional_income: float = 0.0) -> float:
        """The return's adjusted gross income: ordinary income (already net of above-the-line
        deductions) plus preferential income, with an optional prospective amount."""
        return max(self.taxable_income + self.preferential_income + additional_income, 0.0)

    def _record_agi(self, year: int, agi: float) -> None:
        """Record the settled return's ``agi`` and household on every member, and a full year's AGI and tax when it covers
        fewer months; after a joint return that is the last for now, each member's part of its tax."""
        full = None
        if self.members[0].model.months_in_year(year) < 12:
            # The foreign tax credit that the return leaves for :meth:`USReturnAbroad.record` is the return's own.
            credit = None if self.abroad is None else self.abroad.credit
            with self._full_year_income(settled=True):
                self._choose_deductions()
                full = self.agi(), tax_for_estimates(self.get_income_taxes_due())
                parts = parts_of_joint_tax(self)
            if self.abroad is not None:
                self.abroad.credit = credit
        else:
            parts = parts_of_joint_tax(self)
        household = household_of(self)
        for member in self.members:
            record = us_profile(member)
            record.agi_history[year] = agi
            record.return_households[year] = household
            if full is not None:
                record.full_year_agi[year], record.full_year_tax[year] = full
            if parts is not None:
                record.part_of_joint_tax = (year, parts[member.unique_id])

    def annual_agi(self, *, settled: bool = False) -> float:
        """The return's AGI at this month's rate of income, for a program that measures a year's income when no return
        covers one: twelve times the month's regular income (:func:`regular_share`), plus everything else booked this
        year, once. A pure read.

        At the year end (``settled``), income that adds up over the year (withdrawals for the bills, required
        withdrawals) is scaled from the months simulated to twelve, and the deduction for half the self-employment tax is
        that of the full year's profit. Before it, such withdrawals count once and the deduction is not in it; the year's
        capital losses so far are netted, within the year's limit."""
        with self.capital_losses_netted(), self._full_year_income(settled=settled):
            return self.agi()

    @contextmanager
    def _full_year_income(self, *, settled: bool) -> "Iterator[None]":
        """The members' income ledgers as a full year's (:meth:`annual_agi`), put back afterwards. A deduction that the
        return's income limits is what the full year's income allows of the amount paid.

        At the year end (``settled``) the costs paid month by month that the itemized deductions and the credits count are
        a full year's too (:attr:`year_over_months`). A gift to charity is already the whole year's."""
        model = self.members[0].model
        month = model.month
        year_over_months = 12 / model.months_in_year(model.year)
        with preserved_income(self.members), self._costs_multiplied_by(year_over_months if settled else 1.0):
            for member in self.members:
                extra = []
                for entry in member.income.entries:
                    if settled and entry.source in _CUMULATIVE_SOURCES:
                        factor = year_over_months - 1
                    else:
                        # Twelve of this month's in all, in place of what earlier months paid.
                        factor = regular_share(entry) * (11 if entry.month == month else -1)
                    if factor:
                        extra.append(
                            replace(
                                entry,
                                amount=entry.amount * factor,
                                fica_wages=entry.fica_wages * factor,
                                gross=entry.gross * factor,
                            )
                        )
                member.income.entries.extend(extra)
                member.income.touch()
            refigure_income_limited_deductions(self, settled=settled)
            self._post_taxable_social_security()
            yield

    @contextmanager
    def _costs_multiplied_by(self, factor: float, *, looks_ahead: bool = False) -> "Iterator[None]":
        """The return with :attr:`year_over_months` set to ``factor`` (and :attr:`looks_ahead`), put back afterwards."""
        before = self.year_over_months, self.looks_ahead
        self.year_over_months, self.looks_ahead = factor, looks_ahead
        try:
            yield
        finally:
            self.year_over_months, self.looks_ahead = before

    @property
    def num_qualifying_children(self) -> int:
        """Children of unit members who qualify for the Child Tax Credit this year.

        A child qualifies when their age is between 0 and ``ctc_qualifying_age_max`` (inclusive);
        unborn children (negative age) and adult children do not. Each child is registered to
        exactly one (living) member, so no double-counting is possible.
        """
        max_age = self.config.dependents.ctc_qualifying_age_max
        return sum(1 for member in self.members for child in member.children if 0 <= child.age <= max_age)

    def _state_income_totals(self, additional_income: float) -> "dict[IncomeType, float]":
        """Combined ordinary-taxable amount per income type across members.

        ``additional_income`` (a prospective pre-tax 401k withdrawal) is ordinary income taxed as a
        pre-tax distribution, so states that exempt retirement income exempt it too.
        """
        totals: dict[IncomeType, float] = {income_type: 0.0 for income_type in IncomeType}
        for member in self.members:
            for income_type, amount in member.income.totals_by_type().items():
                totals[income_type] += amount
        totals[IncomeType.PRETAX_DISTRIBUTION] += additional_income
        return totals

    def _state_member(
        self,
        member: "Person",
        year: int,
        draw: float,
        business: float,
        inherited: float = 0.0,
        spouse_loss: float = 0.0,
    ) -> StateMember:
        """``member`` as the state packs read them, with their part of a prospective pre-tax ``draw`` (``inherited`` of
        it from inherited accounts), their ``business`` profit under self-employment tax and the part of their
        capital losses that offsets the other spouse's gains (``spouse_loss``). What of the draw is inherited or from an
        HSA is never an early distribution."""
        income = member.income.totals_by_type()
        early, special = early_distributions(member), special_distributions(member.income)
        from_employer = employer_plan_income(member.income)
        if draw > 0:
            from_employer += person_rules.prospective_employer_plan_draw(member, draw)
            hsa = person_rules.prospective_hsa_draw(member, draw)
            special["hsa"] = special.get("hsa", 0.0) + hsa
            special["inherited"] = special.get("inherited", 0.0) + inherited
            income[IncomeType.PRETAX_DISTRIBUTION] = income.get(IncomeType.PRETAX_DISTRIBUTION, 0.0) + draw
            if member.age_years_fractional < federal_retirement_age(member.model.config):
                early["withdrawal"] = early.get("withdrawal", 0.0) + draw - inherited - hsa
        deductions: dict[str, float] = {}
        for kinds in federal_deductions_by_month(member.income).values():
            for kind, amount in kinds.items():
                deductions[kind] = deductions.get(kind, 0.0) + amount
        if spouse_loss:
            deductions["spouse_capital_loss"] = spouse_loss
        home = main_home_gains(member)
        if home:
            deductions["main_home_gain"] = sum(home.values())
        wages = max(0.0, ledger_fica_wages(member.income))
        payroll_tax = social_security_tax(wages, self.config) + medicare_tax(wages, self.filing_status, self.config)
        if business > 0:
            payroll_tax += self_employment_tax(business, wages, self.config).total
        return StateMember(
            age_at_year_end(member, year),
            ledger_retirement_income(member.income) + draw,
            getattr(member, "birth_year", None),
            income=income,
            early_distributions=early,
            special_distributions=special,
            federal_deductions=deductions,
            payroll_tax=payroll_tax,
            attained_age=attained_age(member, year),
            born_january_1=member.birth_month == 1 and member.birth_day == 1,
            social_security=old_age_benefits(member.income),
            employer_plan_income=from_employer,
        )

    def _separate_state_spouse(self) -> "StateSpouse | None":
        """The spouse of a separate return (one who died this year included), for a state that measures a limit on the
        income of both: what their own return showed when it is settled already, else their income so far, with the
        deductions for half the self-employment tax and student loan interest."""
        member = self.members[0]
        spouse = member.spouse or getattr(member, "deceased_spouse_this_year", None)
        if self.filing_status != FilingStatus.MARRIED_FILING_SEPARATELY or len(self.members) != 1 or spouse is None:
            return None
        year = member.model.year
        other = USFilingUnit([spouse], FilingStatus.MARRIED_FILING_SEPARATELY)
        filed = us_profile(spouse).tax_returns.get(year)
        if filed is not None:
            income = (filed.agi - filed.social_security_taxable) * self.year_over_months
        else:
            full_year: AbstractContextManager[None] = nullcontext()
            if self.looks_ahead:
                full_year = other._projected_year()
            elif self.year_over_months != 1:
                full_year = other._full_year_income(settled=True)
            with preserved_income(other.members), other.capital_losses_netted(), full_year:
                if not self.looks_ahead and self.year_over_months == 1:
                    post_projected_deductions(other)
                income = other.agi() - ledger_taxable_social_security(spouse.income)
        born = StateMember(
            age_at_year_end(spouse, year),
            birth_year=getattr(spouse, "birth_year", None),
            attained_age=attained_age(spouse, year),
            born_january_1=spouse.birth_month == 1 and spouse.birth_day == 1,
        )
        return StateSpouse(born, income, self.config.tax.state.resolve_state_code(other.state))

    def losses_against_the_other_spouse(self) -> "dict[int, dict[int | None, float]]":
        """What each member's net capital loss of the year takes off the other member's net gain on the return, by the
        month of the losses (``spouse_capital_loss``, which a state may not allow)."""
        if len(self.members) < 2:
            return {}
        by_month = {m.unique_id: capital_gains_by_month(m.income) for m in self.members}
        net = {key: sum(months.values()) for key, months in by_month.items()}
        gain = sum(amount for amount in net.values() if amount > 0)
        lost = -sum(amount for amount in net.values() if amount < 0)
        if gain <= 0 or lost <= 0:
            return {}
        share = min(1.0, gain / lost)
        out: dict[int, dict[int | None, float]] = {}
        for key, months in by_month.items():
            if net[key] < 0:
                losses = {month: -amount for month, amount in months.items() if amount < 0}
                scale = share * -net[key] / sum(losses.values())
                out[key] = {month: amount * scale for month, amount in losses.items()}
        return out

    def state_income_tax_due(
        self,
        additional_income: float = 0,
        *,
        additional_preferential: float = 0.0,
        additional_short_term: float = 0.0,
    ) -> float:
        """State income tax for the unit, resolving the head's state pack.

        Computed against the property-only AGI base (``state_income_tax_paid=0``) so it does not
        depend on itself being folded into SALT (avoids circularity). The deduction base *does*
        reflect ``additional_income`` so the income-dependent medical floor is
        consistent between withdrawal sizing and settlement — otherwise the DEFAULT AGI, and
        thus the flat state tax, would differ between the two and leave phantom year-end debt.
        ``DEFAULT`` residents get the flat-rate number exactly when there is no medical deduction.

        ``additional_preferential`` and ``additional_short_term`` are previewed capital gains a
        prospective brokerage sale would realize (long- and short-term); they enter the state base
        the same way the federal one sees them, so a brokerage draw is sized against the state tax
        it triggers too.
        """
        # Gains are part of the state base as much as the federal one, so the DEFAULT flat-rate AGI
        # includes preferential income; the pack path picks it up through totals_by_type.
        return self._state_income_tax_detail(
            additional_income,
            additional_preferential=additional_preferential,
            additional_short_term=additional_short_term,
        ).tax

    def _state_income_tax_detail(
        self,
        additional_income: float = 0,
        *,
        additional_preferential: float = 0.0,
        additional_short_term: float = 0.0,
    ) -> StateTaxDetail:
        """:meth:`state_income_tax_due` with the state computation's lines (the one computation).

        The federal figures the state packs read are figured here; the state return itself is the U.S. region
        packs' (:func:`life_model.countries.us.regions.state_tax_detail`). A year in which the head lived in more
        than one state (the residency timeline) files part-year returns: each income entry belongs to the head's
        state in the month it was booked (wages by the months worked there, investment income by residence at
        receipt), and each state taxes its share by the income-ratio method
        (:func:`~life_model.countries.us.tax.state.part_year_state_tax_detail`). Prospective amounts being sized (a December
        draw) belong to the December state.
        """
        ordinary_bump = additional_income + additional_short_term
        total_income = (
            self.taxable_income
            + self.preferential_income
            + additional_income
            + additional_preferential
            + additional_short_term
        )
        legacy_agi = max(
            total_income - self.federal_deductions_combined(ordinary_bump + additional_preferential, 0.0), 0
        )
        totals = self._state_income_totals(additional_income)
        totals[IncomeType.LONG_TERM_CAPITAL_GAIN] += additional_preferential
        totals[IncomeType.SHORT_TERM_CAPITAL_GAIN] += additional_short_term
        counts = dependent_counts(self)
        year = self.members[0].model.year
        draws = self._prospective_withdrawal_allocation(additional_income) if additional_income > 0 else {}
        inherited = self.prospective_inherited_allocation(additional_income) if additional_income > 0 else {}
        agi = self.agi(ordinary_bump + additional_preferential)
        spouse_losses = self.losses_against_the_other_spouse()
        household = StateHousehold(
            federal_agi=agi,
            children=counts["ctc"],
            other_dependents=counts["other"],
            members=tuple(
                self._state_member(
                    m,
                    year,
                    draws.get(m.unique_id, 0.0),
                    business,
                    inherited.get(m.unique_id, 0.0),
                    sum(spouse_losses.get(m.unique_id, {}).values()),
                )
                for m, business in zip(self.members, se_profits(self), strict=True)
            ),
            federal_senior_deduction=senior_deduction(self.members, self.filing_status, agi, year, self.config),
            separate_spouse=self._separate_state_spouse,
        )
        return regions.state_tax_detail(
            self,
            year,
            totals,
            legacy_agi,
            household,
            additional_income=additional_income,
            additional_preferential=additional_preferential,
            additional_short_term=additional_short_term,
        )

    def taxable_social_security(self, additional_income: float = 0.0, additional_preferential: float = 0.0) -> float:
        """Taxable portion of the unit's Social Security benefits (IRC §86), side-effect free.

        Provisional income is the whole return's: every member's ordinary income (excluding
        Social Security itself) and preferential income, tax-exempt interest, half of every
        member's benefits, plus any prospective ordinary (``additional_income``: a pre-tax draw or
        short-term gain being sized) or preferential income. So a joint return pools the spouse's
        wages, RSU vests and the year's gains count whenever they were booked, and a withdrawal the
        solver sizes raises the taxable share it is sized against (the "tax torpedo"). The foreign earned income
        excluded counts too, and the student loan interest deduction does not lower it (§86(b)(2)(A)).
        """
        from .social_security import taxable_social_security

        benefits = sum(ledger_social_security_benefits(m.income) for m in self.members)
        if benefits <= 0:
            return 0.0
        other_income = additional_income + additional_preferential
        for member in self.members:
            other_income += ledger_benefit_test_income(member.income)
        if self.abroad is not None and self.abroad.excluded:
            other_income += self.abroad.excluded
        return taxable_social_security(benefits, other_income, self.filing_status, self.config)

    def _post_taxable_social_security(self, additional_income: float = 0.0, additional_preferential: float = 0.0):
        """Record :meth:`taxable_social_security` on the members' ledgers (split by gross benefit), so
        every base that reads the ledger (federal, state, AGI, the medical floor) sees it.

        Called at the top of every tax computation with that computation's prospective income, so
        the recorded share always matches the income being taxed; the last computation of
        settlement (no prospective income) leaves the settled value.
        """
        benefits = {m.unique_id: ledger_social_security_benefits(m.income) for m in self.members}
        total = sum(benefits.values())
        if total <= 0:
            # Repaid in full: nothing is taxable (§86(d)(2)(A)), whatever an earlier computation recorded.
            for member in self.members:
                set_taxable_social_security(member.income, 0.0)
            return
        taxable = self.taxable_social_security(additional_income, additional_preferential)
        for member in self.members:
            set_taxable_social_security(member.income, taxable * benefits[member.unique_id] / total)

    def _deduction_plan(
        self, agi: float, prospective: float, preferential: float, state_tax: float, itemize: "bool | None" = None
    ) -> DeductionPlan:
        """The deductions of a return with ``agi``, which includes the ``prospective`` income of every kind, itemized
        or not (``itemize``; None: the larger)."""
        standard, itemized, senior = self._deduction_parts(prospective, state_tax)
        if self._separate_spouse() is not None:
            # The spouses take the same kind (:meth:`_couple_choice`).
            standard = self._standard_deduction(spouse_itemizes=bool(itemize))
        return plan_deductions(
            self,
            agi,
            standard,
            itemized,
            senior,
            preferential,
            additional_standard=(
                additional_standard_deduction(self.members, self.filing_status, self.config) if standard > 0 else 0.0
            ),
            charitable=self.charitable(prospective),
            itemize=itemize,
        )

    def post_net_operating_loss(
        self,
        additional_income: float = 0.0,
        *,
        additional_preferential: float = 0.0,
        additional_short_term: float = 0.0,
        itemize: "bool | None" = None,
    ) -> None:
        """Record the return's net operating loss deduction (Schedule 1 line 8a) on the members' ledgers, split by what
        each carries, so every base that reads the ledger sees it. Its limit is on the taxable income without it, so
        it is figured on a return without it, with the prospective income (:meth:`get_income_taxes_due`) and the
        deduction that return takes (``itemize``; None: the larger)."""
        carried = {m.unique_id: us_profile(m).net_operating_loss_carryforward for m in self.members}
        total = sum(carried.values())
        if total <= 0:
            return
        prospective = additional_income + additional_short_term
        preferential = self.preferential_income + additional_preferential
        for member in self.members:
            set_net_operating_loss(member.income, 0.0)
        self._post_taxable_social_security(prospective, additional_preferential)
        state_tax = self._state_income_tax_detail(
            additional_income,
            additional_preferential=additional_preferential,
            additional_short_term=additional_short_term,
        ).tax
        agi = max(self.taxable_income + prospective + preferential, 0.0)
        plan = self._deduction_plan(agi, prospective + additional_preferential, preferential, state_tax, itemize)
        deduction = net_operating_loss_deduction(total, agi - (plan.total - plan.qbi.deduction))
        for member in self.members:
            set_net_operating_loss(member.income, deduction * carried[member.unique_id] / total)
        # The deduction is in the income that decides the taxable share of the benefits (§86(b)(2)).
        self._post_taxable_social_security(prospective, additional_preferential)

    def get_income_taxes_due(
        self,
        additional_income: float = 0,
        *,
        additional_preferential: float = 0.0,
        additional_short_term: float = 0.0,
    ) -> TaxesDue:
        """The year's taxes, with the deduction, standard or itemized, that gives the lowest total tax.

        A taxpayer may itemize when the total is smaller than the standard deduction, and may take the standard
        deduction when it is the smaller one (IRC §63(b), (e)). Both returns are figured in full (:meth:`_taxes_with`)
        and their totals compared, wherever the smaller deduction can win (:meth:`_smaller_deduction_may_win`); on
        equal totals the return takes the larger one. Spouses filing separately choose together
        (:meth:`_couple_choice`).

        ``additional_income`` is a prospective pre-tax withdrawal, ``additional_preferential`` and
        ``additional_short_term`` the previewed long- and short-term gains of a sale.
        """
        self.computations += 1
        figure = partial(
            self._taxes_with,
            additional_income=additional_income,
            additional_preferential=additional_preferential,
            additional_short_term=additional_short_term,
        )
        spouse = self._separate_spouse()
        if spouse is not None:
            itemize, saving = self._recorded_choice() or self._couple_choice(spouse, figure)
            taxes = figure(itemize)
            taxes.deduction_choice_saving = saving
            return taxes
        taxes = figure(None)
        if not self._smaller_deduction_may_win(taxes):
            return taxes
        other = figure(not taxes.itemize)
        saving = taxes.total - other.total
        if saving > _LEAST_SAVING:
            other.deduction_choice_saving = saving
            return other
        if self.abroad is not None or self._net_operating_loss_carried():
            # The last return figured is the one the ledgers and the foreign tax credit's record hold.
            return figure(taxes.itemize)
        return taxes

    def _net_operating_loss_carried(self) -> bool:
        return any(us_profile(m).net_operating_loss_carryforward > 0 for m in self.members)

    def _smaller_deduction_may_win(self, taxes: TaxesDue) -> bool:
        """Whether the smaller deduction can give a lower total than ``taxes``, figured with the larger one.

        It cannot unless the larger one leaves alternative minimum tax or a minimum tax credit is carried in. The
        smaller deduction leaves a regular tax R at least as high, and the income tax before credits is the larger of
        R and the tentative minimum tax T: with R >= T under the larger deduction, that is R, the lower of the two.
        A credit does not change the order: its amount depends on the income before deductions, its limit rises
        by no more than the tax, and what is refundable does not rise with it. The exception is the minimum tax
        credit, limited to R - T, so that a lower T can be worth more than a lower R.

        A net operating loss deduction and a return that crosses the border have limits of their own that depend on
        taxable income; both returns are always figured for them. A separate return in a model with more than one
        country takes the larger deduction (:meth:`_separate_spouse`)."""
        if self.filing_status == FilingStatus.MARRIED_FILING_SEPARATELY and self.members[0].model.multi_country:
            return False
        return (
            taxes.amt > 0
            or self.abroad is not None
            or any(us_profile(m).amt_credit_carryforward > 0 for m in self.members)
            or self._net_operating_loss_carried()
        )

    def _separate_spouse(self) -> "Person | None":
        """The spouse of a separate return whose own return is separate too (one who died this year included): neither
        has a standard deduction when the other itemizes (§63(c)(6)(A)), so the two choose together. None for any
        other return, and in a model with more than one country, where a separate return's standard deduction follows
        ``person_rules.standard_deduction``."""
        if self.filing_status != FilingStatus.MARRIED_FILING_SEPARATELY or len(self.members) != 1:
            return None
        member = self.members[0]
        spouse = member.spouse or getattr(member, "deceased_spouse_this_year", None)
        if spouse is None or member.model.multi_country:
            return None
        return spouse if us_profile(spouse).filing_status == FilingStatus.MARRIED_FILING_SEPARATELY else None

    def _recorded_choice(self) -> "tuple[bool, float] | None":
        """The year's choice of a couple filing separately, once made (:meth:`_choose_deductions`): the one for the
        return, or for a full year's figures (:attr:`year_over_months`)."""
        member = self.members[0]
        record = us_profile(member)
        choice = record.separate_deduction_choice if self.year_over_months == 1 else record.full_year_deduction_choice
        return choice[1:] if choice is not None and choice[0] == member.model.year else None

    def _couple_choice(self, spouse: "Person", figure) -> "tuple[bool, float]":
        """Whether this return and the separate return of ``spouse`` itemize, and what that saves: the kind of deduction
        that gives the lowest total tax on the two together, this one by ``figure`` and the spouse's on their income so
        far. On equal totals they itemize when either one's itemized deductions are the larger."""
        other = USFilingUnit([spouse], FilingStatus.MARRIED_FILING_SEPARATELY)
        full_year: AbstractContextManager[None] = nullcontext()
        if self.looks_ahead:
            full_year = other._projected_year()
        elif self.year_over_months != 1:
            full_year = other._full_year_income(settled=True)
        with preserved_income(self.members), other.capital_losses_netted(), full_year:
            mine, theirs = figure(None), other._taxes_with(None)
            default = mine.itemize or theirs.itemize
            if mine.itemize == theirs.itemize and not (
                self._smaller_deduction_may_win(mine) or other._smaller_deduction_may_win(theirs)
            ):
                return default, 0.0
            totals = {choice: figure(choice).total + other._taxes_with(choice).total for choice in (True, False)}
        saving = totals[default] - totals[not default]
        return (not default, saving) if saving > _LEAST_SAVING else (default, 0.0)

    @_reading_steady_income
    def _taxes_with(
        self,
        itemize: "bool | None",
        *,
        additional_income: float = 0.0,
        additional_preferential: float = 0.0,
        additional_short_term: float = 0.0,
    ) -> TaxesDue:
        """The complete return with the itemized or the standard deduction (``itemize``; None: the larger one)."""
        # The taxable share of Social Security and the net operating loss deduction depend on everything else on the
        # return, including the prospective amounts being sized, so they are (re)computed first.
        self._post_taxable_social_security(additional_income + additional_short_term, additional_preferential)
        self.post_net_operating_loss(
            additional_income,
            additional_preferential=additional_preferential,
            additional_short_term=additional_short_term,
            itemize=itemize,
        )
        # ``additional_income`` models a prospective pre-tax 401k withdrawal: it is ordinary
        # income but not FICA wages, so it is not added to the per-member wage bases. It does
        # enter the deduction computation — the medical floor is income-dependent
        # and the state income tax it triggers enters SALT.
        #
        # ``additional_preferential`` / ``additional_short_term`` model previewed capital gains a
        # prospective brokerage sale would realize (long- and short-term). Long-term gains and
        # qualified dividends are taxed on the preferential schedule; short-term gains are ordinary
        # income. Both are net investment income for the §1411 surtax. Neither is FICA wages. This
        # lets the settlement solver size a brokerage draw against the tax the sale itself creates.
        ordinary_income = self.taxable_income + additional_income + additional_short_term
        wage_incomes = [person_rules.fica_wages(m) for m in self.members]
        state_detail = self._state_income_tax_detail(
            additional_income,
            additional_preferential=additional_preferential,
            additional_short_term=additional_short_term,
        )
        state_tax = state_detail.tax
        prospective = additional_income + additional_short_term
        preferential = self.preferential_income + additional_preferential
        agi = max(ordinary_income + preferential, 0.0)
        plan = self._deduction_plan(agi, prospective + additional_preferential, preferential, state_tax, itemize)
        taxes = compute_taxes(
            ordinary_income,
            plan.total,
            self.filing_status,
            wage_incomes,
            self.config,
            state_tax=state_tax,
            preferential_income=preferential,
            net_investment_income=self._net_investment_income(additional_preferential + additional_short_term),
            se_incomes=se_profits(self),
            ss_wage_incomes=ss_wages(self),
            magi_addition=self.abroad.excluded if self.abroad is not None else 0.0,
        )
        if self.abroad is not None:
            self.abroad.stack(taxes, self.filing_status, self.config)
        taxes.state_detail = state_detail
        taxes.standard_deduction = plan.standard
        taxes.itemized_deduction = plan.itemized
        taxes.senior_deduction = plan.senior
        taxes.additional_standard_deduction = plan.additional_standard
        taxes.qbi_deduction = plan.qbi.deduction
        taxes.qbi_detail = plan.qbi
        taxes.charitable_non_itemizer = plan.non_itemizer_charitable
        taxes.charitable = plan.charitable
        taxes.itemized_limitation = plan.itemized_limitation
        taxes.itemize = plan.itemize
        # The Form 8814 tax, AMT and every credit (Form 1040 order; countries/us/tax/credits.py). Computed here, the
        # only place with the members, filing status and AGI in scope; because the withdrawal-sizing
        # fixed point consumes this method, credits shrink sized withdrawals automatically.
        finish_federal(
            self,
            taxes,
            agi,
            plan,
            self.salt_deduction(state_tax, prospective + additional_preferential),
            additional_income=additional_income,
            additional_preferential=additional_preferential,
            additional_short_term=additional_short_term,
        )
        # Early-withdrawal penalties are additional federal tax (added after the credit so the
        # nonrefundable CTC cannot offset them): those already on members' ledgers plus the ones a
        # prospective pre-tax draw of ``additional_income`` would trigger, split across members in
        # the order the draw will actually happen.
        taxes.federal += sum(m.income.penalties for m in self.members)
        for member in self.members:
            for source, amount in member.income.penalties_by_source.items():
                taxes.penalties_detail[source] = taxes.penalties_detail.get(source, 0.0) + amount
        if additional_income > 0:
            allocation = self._prospective_withdrawal_allocation(additional_income)
            prospective = sum(
                person_rules.prospective_penalty(m, allocation.get(m.unique_id, 0.0)) for m in self.members
            )
            taxes.federal += prospective
            if prospective > 0:
                taxes.penalties_detail["early_withdrawal (prospective)"] = prospective
        if self.abroad is not None:
            self.abroad.finish(taxes)
        return taxes

    def taxes_with_sale(self, entries, *, additional_income: float = 0.0) -> float:
        """Total taxes due if the previewed sale ``entries`` (``(member, IncomeEntry)`` long- and short-term
        gains, in the waterfall's member order; empty for the gains realized so far) were realized now, after the
        year's capital-gain netting, with ``additional_income`` from a prospective pre-tax withdrawal.

        Settlement nets gains and losses (and applies prior-year carryforwards) only after the waterfall's
        last step. When that netting would change anything (a carryforward, or a net loss of either term), or one
        spouse has a net loss and the other a net gain (which a state may tax apart), the
        sale's previewed gains are booked on a scratch copy of the members' ledgers, netted exactly
        as settlement will net them, taxed, and rolled back. Sizing a step against gains that are not netted would
        tax gains a carryforward is about to cancel, over-selling and leaving the excess in the bank
        (which the invariant checker's ``no_draw_above_cash_floor`` reports), or deduct a loss beyond the year's
        limit, leaving a part of the tax without cash.
        """
        previews: dict[int, tuple[float | None, float | None]] = {}
        long_term = 0
        short_term = 0
        for member, entry in entries:
            if not any(member is m for m in self.members):
                raise ValueError(f"hypothetical income for {member!r}, who is not on this return")
            member_long, member_short = previews.get(member.unique_id, (None, None))
            if entry.income_type is IncomeType.LONG_TERM_CAPITAL_GAIN:
                long_term += entry.amount
                member_long = entry.amount if member_long is None else member_long + entry.amount
            elif entry.income_type is IncomeType.SHORT_TERM_CAPITAL_GAIN:
                short_term += entry.amount
                member_short = entry.amount if member_short is None else member_short + entry.amount
            else:
                raise NotImplementedError(f"a sale preview holds capital gains only, not {entry.income_type.value!r}")
            previews[member.unique_id] = (member_long, member_short)
        carryforward = sum(us_profile(m).capital_loss_carryforward for m in self.members)
        realized = self._unit_gains({m.unique_id: self._capital_gain_totals(m) for m in self.members})
        own = [
            sum(capital_gains_by_month(m.income).values()) + sum(g or 0.0 for g in previews.get(m.unique_id, ()))
            for m in self.members
        ]
        if self._capital_losses_settled() or (
            carryforward == 0
            and not min(own) < 0 < max(own)
            and realized[IncomeType.LONG_TERM_CAPITAL_GAIN] + long_term >= 0
            and realized[IncomeType.SHORT_TERM_CAPITAL_GAIN] + short_term >= 0
        ):
            # Netting will leave the ledger untouched: the plain preview is exact.
            return self.get_income_taxes_due(
                additional_income, additional_preferential=long_term, additional_short_term=short_term
            ).total
        saved = [(m, len(m.income.entries), us_profile(m).capital_loss_carryforward) for m in self.members]
        netted = self._netted_loss
        try:
            for member in self.members:
                member_long, member_short = previews.get(member.unique_id, (None, None))
                if member_long:
                    member.income.add(
                        IncomeType.LONG_TERM_CAPITAL_GAIN, member_long, source="sale preview", currency=US_TAX_CURRENCY
                    )
                if member_short:
                    member.income.add(
                        IncomeType.SHORT_TERM_CAPITAL_GAIN,
                        member_short,
                        source="sale preview",
                        currency=US_TAX_CURRENCY,
                    )
            self._apply_capital_loss_netting()
            return self.get_income_taxes_due(additional_income).total
        finally:
            self._netted_loss = netted
            for member, length, carried in saved:
                del member.income.entries[length:]
                member.income.touch()
                us_profile(member).capital_loss_carryforward = carried

    def _capital_losses_settled(self) -> bool:
        """Whether the year's netting has been posted and left a loss: the carryforward is then next year's."""
        return any(e.source == CAPITAL_LOSS_DEDUCTION_SOURCE for m in self.members for e in m.income.entries)

    @contextmanager
    def capital_losses_netted(self) -> "Iterator[None]":
        """The members' ledgers as the return will read them for the gains and losses realized so far: netted, with at
        most the year's limit of a net loss deducted (IRC §1211(b)) and the net operating loss deduction figured on
        that income. Put back afterwards, with the carryforwards: settlement nets them for good after its last sale. A
        loss that is netted already is not netted again."""
        with self._income_and_losses_preserved():
            if not self._capital_losses_settled():
                self._apply_capital_loss_netting()
            self.post_net_operating_loss()
            yield

    @contextmanager
    def _income_and_losses_preserved(self) -> "Iterator[None]":
        """Run the block, then put back the members' ledgers and capital loss carryforwards."""
        carried = [(us_profile(m), us_profile(m).capital_loss_carryforward) for m in self.members]
        netted = self._netted_loss
        try:
            with preserved_income(self.members):
                yield
        finally:
            self._netted_loss = netted
            for profile, amount in carried:
                profile.capital_loss_carryforward = amount

    def _capital_gain_totals(self, member: "Person") -> "dict[IncomeType, float]":
        """Short- and long-term realized capital gains for ``member`` this year.

        Qualified dividends are excluded: they are taxed at the same preferential rates but are not
        capital gains, so capital losses cannot offset them beyond the ordinary-income allowance.
        """
        totals = member.income.totals_by_type()
        return {
            IncomeType.SHORT_TERM_CAPITAL_GAIN: totals[IncomeType.SHORT_TERM_CAPITAL_GAIN],
            IncomeType.LONG_TERM_CAPITAL_GAIN: totals[IncomeType.LONG_TERM_CAPITAL_GAIN],
        }

    @staticmethod
    def _unit_gains(gains_by_member: "dict[int, dict[IncomeType, float]]") -> "dict[IncomeType, float]":
        """The return's net gain or loss of each term (Schedule D lines 7 and 15, before a carryforward)."""
        return {
            term: sum(gains[term] for gains in gains_by_member.values())
            for term in (IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN)
        }

    def _apply_capital_loss_netting(self) -> None:
        """Net capital gains and losses for the unit, then offset and carry forward the remainder.

        Losses first cancel the year's gains: those of their own term, then the other's, so that only the
        net long-term gain over a net short-term loss gets the preferential rates (IRC §1222(11)). Whatever loss
        remains offsets ordinary income up to the return's annual limit, and anything still left carries forward on
        the members (with what the deduction leaves unused, once the return is figured:
        :meth:`_carry_unused_capital_loss`).

        Both members' carryforwards are applied to the joint netting, and each keeps their own part of what is left
        (:meth:`_own_parts_of_loss`). At a death the deceased's part can still be used on the return of the year, and
        ends with it (Rev. Rul. 74-175): it stays on their own record.

        **Simplification:** a carryforward is a single netted figure with no short/long
        character, and it is applied against short-term (ordinary-rate) gains before long-term
        ones. Character only changes the answer when a carryforward meets a same-year gain of the
        opposite character.
        """
        gains_by_member = {m.unique_id: self._capital_gain_totals(m) for m in self.members}
        raw_net = sum(sum(g.values()) for g in gains_by_member.values())
        carried = {m.unique_id: us_profile(m).capital_loss_carryforward for m in self.members}
        carryforward = sum(carried.values())

        net = raw_net - carryforward
        self._netted_loss = None
        if net >= 0:
            # A net gain. In the overwhelmingly common case there is no loss to net, and nothing is posted.
            self._net_terms(gains_by_member)
            if carryforward > 0:
                # The carryforward is fully absorbed by this year's gains; reduce them by that amount.
                for member in self.members:
                    us_profile(member).capital_loss_carryforward = 0.0
                self._reduce_gains(gains_by_member, carryforward)
            return

        by_id = {m.unique_id: us_profile(m) for m in self.members}
        for profile in by_id.values():
            profile.capital_loss_carryforward = 0.0

        # Everything nets to a loss. Every capital entry leaves the gain bases — the gains are
        # consumed by the loss and the loss itself is recognized only through the allowance below.
        if raw_net > 0:
            # Losses of earlier years cancel the year's own net gain.
            self._reduce_gains(gains_by_member, raw_net)
            self._zero_out_capital_gains({m.unique_id: self._capital_gain_totals(m) for m in self.members})
        else:
            self._zero_out_capital_gains(gains_by_member)
        loss = -net
        offset = min(loss, capital_loss_limit(self.filing_status, self.config))
        if offset > 0:
            self.members[0].income.add(
                IncomeType.ORDINARY, -offset, source=CAPITAL_LOSS_DEDUCTION_SOURCE, currency=US_TAX_CURRENCY
            )

        self._netted_loss = (gains_by_member, carried, offset)
        if loss - offset <= 0:
            return
        for key, part in self._own_parts_of_loss(gains_by_member, carried, offset).items():
            by_id[key].capital_loss_carryforward = part

    def _carry_unused_capital_loss(self, taxes: TaxesDue) -> None:
        """Carry forward, with the rest of the year's net capital loss, the part of its deduction that the return's
        ``taxes`` show to be worth nothing: the deduction uses the loss up only as far as the taxable income without it
        (IRC §1212(b)(2); Schedule D instructions, Capital Loss Carryover Worksheet, lines 1 to 4)."""
        if self._netted_loss is None:
            return
        gains_by_member, carried, deducted = self._netted_loss
        # Line 1: Form 1040 line 15, negative when the deductions are over the income.
        taxable = self.taxable_income + self.preferential_income - taxes.deductions
        used = min(deducted, max(0.0, taxable + deducted))
        if used >= deducted:
            return
        parts = self._own_parts_of_loss(gains_by_member, carried, used)
        for member in self.members:
            us_profile(member).capital_loss_carryforward = parts[member.unique_id]

    @staticmethod
    def _own_parts_of_loss(
        gains_by_member: "dict[int, dict[IncomeType, float]]", carried: "dict[int, float]", deducted: float
    ) -> "dict[int, float]":
        """Each member's part of the loss a return carries forward, after the ``deducted`` part: what is left of the
        return's net short-term loss, and of its net long-term loss, goes to the spouses in proportion to their own net
        losses of that term (26 CFR §1.1212-1(c)(1)(iv)). A loss ``carried`` in is a loss of the year it is carried to
        (IRC §1212(b)(1)), here a short-term one. What is deducted comes off the short-term loss first (§1212(b)(2))."""
        short, long = IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN
        own = {
            short: {key: gains[short] - carried[key] for key, gains in gains_by_member.items()},
            long: {key: gains[long] for key, gains in gains_by_member.items()},
        }
        net = {term: sum(amounts.values()) for term, amounts in own.items()}
        parts = dict.fromkeys(gains_by_member, 0.0)
        for term, other in ((short, long), (long, short)):
            left = max(0.0, -net[term] - max(0.0, net[other]))
            used = min(left, deducted)
            deducted -= used
            losses = {key: max(0.0, -amount) for key, amount in own[term].items()}
            total = sum(losses.values())
            for key, amount in losses.items():
                if left > used:
                    parts[key] += (left - used) * (amount / total)
        return parts

    def _net_terms(self, gains_by_member: "dict[int, dict[IncomeType, float]]") -> None:
        """Set a net loss of one term against the other term's net gain, on the members' ledgers and in
        ``gains_by_member``. The return's gain is unchanged; its split between the terms is not."""
        unit = self._unit_gains(gains_by_member)
        loss_term, gain_term = sorted(unit, key=lambda term: unit[term])
        overlap = min(-unit[loss_term], unit[gain_term])
        if overlap < 0.005:  # none, or what is left of a sale at cost in binary
            return
        for term, sign in ((loss_term, 1), (gain_term, -1)):
            remaining = overlap
            for member in self.members:
                gains = gains_by_member[member.unique_id]
                # Only a loss of the losing term, or a gain of the gaining one, is used up.
                take = min(remaining, max(0.0, -sign * gains[term]))
                if take > 0:
                    member.income.add(term, sign * take, source=CAPITAL_LOSS_NETTING_SOURCE, currency=US_TAX_CURRENCY)
                    gains[term] += sign * take
                    remaining -= take

    def _zero_out_capital_gains(self, gains_by_member: "dict[int, dict[IncomeType, float]]") -> None:
        """Remove every realized capital gain and loss from the members' tax bases."""
        for member in self.members:
            for income_type, amount in gains_by_member[member.unique_id].items():
                if amount != 0:
                    member.income.add(
                        income_type, -amount, source=CAPITAL_LOSS_NETTING_SOURCE, currency=US_TAX_CURRENCY
                    )

    def _reduce_gains(self, gains_by_member: "dict[int, dict[IncomeType, float]]", amount: float) -> None:
        """Post negative ledger entries cancelling ``amount`` of the unit's realized gains.

        Short-term gains are cancelled first because they are taxed at ordinary rates, so a
        taxpayer applying a character-less carryforward would spend it there. The reduction is
        posted as negative entries — the same mechanism the student-loan interest deduction uses —
        rather than by editing entries in place.
        """
        remaining = amount
        for income_type in (IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN):
            for member in self.members:
                if remaining <= 0:
                    return
                available = gains_by_member[member.unique_id][income_type]
                if available <= 0:
                    continue
                take = min(remaining, available)
                member.income.add(income_type, -take, source=CAPITAL_LOSS_CARRYFORWARD_SOURCE, currency=US_TAX_CURRENCY)
                remaining -= take

    def _installment(self, member: "Person", policy, index: int) -> float:
        """The estimated tax installment ``index`` (0-2) ``member``'s policy pays now. In a part-year first year the
        year's payments are spread over the installments due from the start month on."""
        from .tax.payments import payments_of

        if policy.quarterly is not None:
            return float(policy.quarterly[index])
        year = member.model.year
        required = self._required_annual_payment(policy, projected=True)
        simulated = member.model.months_in_year(year)
        months = max(1, simulated - (12 - member.model.month))
        withheld = self._withholding_for_estimates(year) * simulated / months
        paid = sum(payments_of(m, year).estimated_total for m in self.members)
        first = self._first_installment()
        return max(0.0, (index + 1 - first) / (4 - first) * (required - withheld) - paid)

    def estimated_payers(self) -> "list[tuple[Person, EstimatedPayments]]":
        """The living members who have an estimated tax policy, with it, in the order in which their installments are figured:
        those with fixed quarters first, since a policy that goes by the return's tax pays what the others leave of it; then
        by name, whoever heads the return."""
        found = [(m, getattr(us_record(m), "estimated_payments", None)) for m in self.living_members]
        payers = [(m, policy) for m, policy in found if policy is not None]
        return sorted(payers, key=lambda payer: (payer[1].quarterly is None, payer[0].name, payer[0].age))

    def _first_installment(self) -> int:
        """The first of the year's installments (0-3) due in the months simulated: 0 but in a part-year first year."""
        from .tax.payments import first_installment

        return first_installment(self.members[0].model.first_month_of_year)

    def _required_annual_payment(self, policy, *, projected: bool, taxes=None) -> float:
        """What ``policy`` aims to pay for the year (withholding included): last year's tax (100%, 110% over
        the AGI threshold; :func:`~life_model.countries.us.tax.payments.required_for_last_year`) or 90% of this year's tax
        (projected from the year so far, or ``taxes``)."""
        from .tax.payments import required_for_last_year

        rules = self.config.tax.federal.estimated_tax
        if policy.policy == "safe_harbor":
            separate = self.filing_status.name == "MARRIED_FILING_SEPARATELY"
            return required_for_last_year(self._prior_returns(), separate=separate, config=self.config)
        current = (
            tax_for_estimates(taxes) if taxes is not None else self.projected_tax_for_estimates(refresh_ledger=True)
        )
        return current * rules.required_current_pct / 100

    def _prior_returns(self) -> "list[tuple[float, float | None]]":
        """The Form 2210 tax and AGI of each of last year's returns that this one goes by: from the run
        (:func:`~life_model.countries.us.prior_year_tax.last_years_returns`), else the policies' inputs (of both
        spouses, when each filed their own before a wedding this year). In a part-year first year, the tax for the months
        simulated. Empty when it is not known."""
        model = self.members[0].model
        prior = last_years_returns(self.members, model.year)
        if prior:
            return list(prior)
        policies = [getattr(us_record(m), "estimated_payments", None) for m in self.members]
        given = [
            (p.prior_year_tax, p.prior_year_agi) for p in policies if p is not None and p.prior_year_tax is not None
        ]
        if not self._married_this_year():
            given = given[:1]
        return [(tax * model.months_in_year(model.year) / 12, agi) for tax, agi in given]

    def _married_this_year(self) -> bool:
        """Whether the two members married in this year of the run."""
        model = self.members[0].model
        start = (model.start_year, model.start_month)
        return len(self.members) == 2 and any(
            spouse is self.members[1] and wedding is not None and wedding >= start and wedding[0] == model.year
            for spouse, wedding in us_profile(self.members[0]).marriages
        )

    def _withholding_for_estimates(self, year: int) -> float:
        """Withholding that counts as estimated tax so far this year: federal income tax and the Additional
        Medicare Tax withheld (Form 2210 line 6, before any excess Social Security)."""
        from .tax.payments import payments_of

        return sum(
            payments_of(m, year).federal_withheld + payments_of(m, year).additional_medicare_withheld
            for m in self.members
        )

    def projected_taxes(self, *, refresh_ledger: bool = False) -> TaxesDue:
        """The year's taxes projected from the year so far: every income entry, and the costs paid month by month that the
        deductions and credits count, scaled to a full year (12 over the months simulated through this one), taxed, and
        rolled back (:meth:`_projected_year`). A projection for the estimated tax policy and the contribution hold-back;
        settlement always taxes the real ledger.

        A pure read: the members' income ledgers are put back as they were. ``refresh_ledger=True`` leaves them as
        the last computation, on the year's income so far, recorded them (the taxable share of Social Security,
        which the year-end adjustments read): the estimated tax policy asks that way."""
        if not refresh_ledger:
            with preserved_income(self.members):
                return self._projected_taxes()
        return self._projected_taxes()

    def _projected_taxes(self) -> TaxesDue:
        if self.members[0].model.year in us_profile(self.members[0]).tax_returns:
            return self.get_income_taxes_due()  # the return is filed: nothing is left to project
        try:
            with self._projected_year():
                return self.get_income_taxes_due()
        finally:
            self.get_income_taxes_due()

    @contextmanager
    def _projected_year(self) -> "Iterator[None]":
        """The members' income ledgers, and the costs their deductions and credits count, as the year's if it goes on as it
        has so far, put back afterwards.

        Income is scaled from the months so far to the year's, and so are the costs paid month by month
        (:attr:`year_over_months`), with the deductions for half the self-employment tax and for student loan interest
        that the year end figures, and what the year's income allows of the IRA deduction. What does not come again counts
        once: a net capital loss, within the year's limit, and what losses of earlier years take off; an IRA or HSA
        contribution, unless every month has had one (:func:`_deductions_to_come`); a gift to charity, a loan repaid or on
        a home sold, long-term care, medical costs that a health policy caps for the year, a college or marketplace
        coverage that has ended. Property tax is already the whole year's."""
        model = self.members[0].model
        simulated = model.months_in_year(model.year)
        factor = simulated / max(1, simulated - (12 - model.month))
        with self._income_and_losses_preserved(), self._costs_multiplied_by(factor, looks_ahead=True):
            gains = self._unit_gains({m.unique_id: self._capital_gain_totals(m) for m in self.members})
            net_loss = sum(gains.values()) <= 0
            for member in self.members:
                extra = [
                    replace(
                        entry,
                        amount=entry.amount * (factor - 1),
                        fica_wages=entry.fica_wages * (factor - 1),
                        gross=entry.gross * (factor - 1),
                    )
                    for entry in member.income.entries
                    if factor != 1
                    and entry.source not in _YEARLY_SOURCES
                    and not (net_loss and entry.income_type in _CAPITAL_GAIN_TYPES)
                ]
                member.income.entries.extend(extra)
                member.income.touch()
            if not self._capital_losses_settled():
                self._apply_capital_loss_netting()
            self._post_contributions_to_come()
            yield

    def _post_contributions_to_come(self) -> None:
        """Post the deductions of a projected year that depend on the whole of it: half the self-employment tax, student
        loan interest, and those for IRA and HSA contributions, made and to come (:func:`_deductions_to_come`). The income
        limit of the IRA deduction applies to the two together."""
        to_come = {
            source: [(m, amount) for m in self.members if (amount := _deductions_to_come(m, source)) > 0]
            for source in _CONTRIBUTION_DEDUCTIONS
        }
        for source, deductions in to_come.items():
            for member, amount in deductions:
                add_deduction(member.income, amount, source=source)
        ira = {member.unique_id: amount for member, amount in to_come["ira_deduction"]}
        refigure_income_limited_deductions(self, settled=True, ira_to_come=ira)

    def projected_tax_for_estimates(self, *, refresh_ledger: bool = False) -> float:
        """Form 2210's tax on :meth:`projected_taxes` (a pure read unless ``refresh_ledger``)."""
        return tax_for_estimates(self.projected_taxes(refresh_ledger=refresh_ledger))

    def expected_unpaid_tax(self, *, refresh_ledger: bool = False) -> float:
        """The tax this year's income so far still owes beyond what has been paid toward it: the projected
        year's tax (income tax, payroll and state taxes) times the share of the year elapsed, less the year's
        withholding and estimated payments so far. A pure read unless ``refresh_ledger`` (see
        :meth:`projected_taxes`)."""
        from .tax.payments import payments_of

        model = self.members[0].model
        year = model.year
        elapsed = max(1, model.months_in_year(year) - (12 - model.month))
        share = elapsed / model.months_in_year(year)
        accrued = max(0.0, self.projected_taxes(refresh_ledger=refresh_ledger).total) * share
        paid = sum(payments_of(m, year).withheld_total + payments_of(m, year).estimated_total for m in self.members)
        return max(0.0, accrued - paid)

    # ------------------------------------------------------------------
    # Year-end settlement (the payment unit pays the lines)
    # ------------------------------------------------------------------

    def prepare_year_end(self) -> None:
        """The year's settlement-time adjustments, once, before anything is sized against the tax: half
        of self-employment tax, taxable dependent care benefits, the Form 8814 inclusion, the IRA and
        Roth phase-outs and the student loan interest deduction (IRC §221: the interest paid this year,
        capped per return and phased out by MAGI; countries/us/tax/household.py).

        A couple filing separately then chooses its deductions for the year, before the withdrawal that pays the first
        return's tax: the return figured second has to follow the first. The choice is of the lower tax on both, so the
        spouse's adjustments are made before it; their own turn makes them again."""
        post_year_end_adjustments(self)
        spouse = self._separate_spouse()
        if spouse is not None and self._recorded_choice() is None:
            post_year_end_adjustments(USFilingUnit([spouse], FilingStatus.MARRIED_FILING_SEPARATELY))
        self._choose_deductions()

    def _choose_deductions(self) -> None:
        """Record the deductions a couple filing separately chooses for the year, unless the spouse's return has
        (:meth:`_recorded_choice`)."""
        spouse = self._separate_spouse()
        if spouse is None or self._recorded_choice() is not None:
            return
        with self.capital_losses_netted():
            choice = (self.members[0].model.year, *self._couple_choice(spouse, self._taxes_with))
        name = "separate_deduction_choice" if self.year_over_months == 1 else "full_year_deduction_choice"
        for person in (self.members[0], spouse):
            setattr(us_profile(person), name, choice)

    def settle(self, *, paid_as_you_go: bool) -> YearEndSettlement:
        """The year's return, recorded, and the tax lines the payment unit pays (after its waterfall funded the
        year in December, or, for a unit that paid as it went, what is still owed on each line)."""
        if paid_as_you_go:
            return self._settle_paid_as_you_go()
        model = self.members[0].model
        year = model.year
        taxes = self.get_income_taxes_due()

        # The year's return, from exactly the taxes about to be paid and the ledger they came from.
        tax_return = build_tax_return(self, taxes, self._payments_summary(taxes, None))
        model.tax_returns[(tax_return.year, tax_return.unit_id)] = tax_return
        for member in self.members:
            us_profile(member).tax_returns[tax_return.year] = tax_return
        bill_lines = self._tax_lines(taxes)

        # Record this year's AGI on every member. Each member records the AGI of the
        # return they filed — the unit's full AGI, not a per-member split — because Medicare/IRMAA
        # later compares the return's MAGI against filing-status thresholds with a two-year
        # lookback. Recorded after withdrawal solving so 401k distributions are included. AGI is
        # gross income less above-the-line adjustments only: the standard/itemized deductions come
        # after AGI, so subtracting them would understate MAGI and the surcharges.
        agi = self.agi()
        self._record_agi(year, agi)

        # Charity above the AGI limits carries forward (consumed/recorded exactly once), as do the
        # minimum tax credit, AOTC years and the saver's-credit distribution history.
        record_year_end(self, taxes, agi)
        self._carry_unused_capital_loss(taxes)
        itemized_claimed = taxes.itemized_deduction if taxes.itemize else 0.0
        return YearEndSettlement(
            currency=US_TAX_CURRENCY,
            total=taxes.total,
            lines=bill_lines,
            finish=partial(self._record_settled, taxes, tax_return, itemized_claimed),
        )

    def _settle_paid_as_you_go(self) -> YearEndSettlement:
        """The return of a unit that withholds or pays estimates: computed the usual way (no waterfall draw:
        nothing is paid now), with the January installment and the Form 2210 penalty figured. The lines are the
        return's liabilities less the withholding and estimated payments already posted."""
        from .tax.payments import payments_of

        model = self.members[0].model
        year = model.year
        head = self.members[0]
        with model.ledger.caused_by(f"{year} return"):
            self._apply_capital_loss_netting()
            taxes = self.get_income_taxes_due()
        # January's installment (decided now, on the year's actual tax) and the underpayment penalty.
        installments, estimated_q4, form2210 = self._estimated_tax_figures(taxes)
        for member, q4 in installments:
            us_profile(member).estimated_q4 = (year, q4)
        records = [payments_of(m, year) for m in self.members]
        taxes.estimated_tax_penalty = form2210.penalty
        if form2210.penalty > 0:
            for member in self.members:
                us_profile(member).penalty_by_death = (year, self.form_2210)
        tax_return = build_tax_return(self, taxes, self._payments_summary(taxes, form2210, estimated_q4))
        model.tax_returns[(tax_return.year, tax_return.unit_id)] = tax_return
        for member in self.members:
            us_profile(member).tax_returns[tax_return.year] = tax_return
        agi = self.agi()
        self._record_agi(year, agi)
        record_separate_taxes(self)
        record_year_end(self, taxes, agi)
        self._carry_unused_capital_loss(taxes)
        itemized_claimed = taxes.itemized_deduction if taxes.itemize else 0.0

        lines = self._tax_lines(taxes)
        if form2210.penalty > 0:
            lines.append(
                BillLine(
                    form2210.penalty,
                    FlowKind.PENALTY,
                    head,
                    "estimated tax penalty (Form 2210)",
                    sink="IRS: estimated tax penalty",
                )
            )
        self._net_payments(lines, records, head)
        return YearEndSettlement(
            currency=US_TAX_CURRENCY,
            total=taxes.total,
            lines=lines,
            finish=partial(self._record_settled, taxes, tax_return, itemized_claimed),
        )

    def _record_settled(self, taxes: TaxesDue, tax_return: TaxReturn, itemized_claimed: float) -> None:
        """The year's tax stats, once the payment unit has paid the lines."""
        self._record_stats(taxes, tax_return)
        # Which deduction the return took: the itemized amount (split like the income taxes), or 0
        # when it took the standard one.
        shares = self._member_shares() if len(self.members) > 1 else {self.members[0].unique_id: 1.0}
        for member in self.members:
            member.stat_itemized_deductions = _yearly_stat(member, itemized_claimed * shares[member.unique_id])
        self._fold_decedent_stats()

    def _payments_summary(self, taxes: TaxesDue, form2210, estimated_q4: float = 0.0) -> dict:
        """The year's payments toward the return (Form 1040 lines 25-38) for the record."""
        from .tax.payments import payments_of

        year = self.members[0].model.year
        records = [payments_of(m, year) for m in self.members]
        ss_withheld = [r.social_security_withheld for r in records]
        excess_ss = sum(
            max(0.0, withheld - (taxes.ss_by_worker[i] if i < len(taxes.ss_by_worker) else 0.0))
            for i, withheld in enumerate(ss_withheld)
        )
        return {
            "federal_income_tax_withheld": sum(r.federal_withheld for r in records),
            "additional_medicare_tax_withheld": sum(r.additional_medicare_withheld for r in records),
            "social_security_withheld": sum(ss_withheld),
            "medicare_withheld": sum(r.medicare_withheld for r in records),
            "state_withheld": sum(r.state_withheld for r in records),
            "excess_social_security_withheld": excess_ss,
            "estimated_tax_payments": sum(r.estimated_total for r in records) + estimated_q4,
            "estimated_tax_penalty": form2210.penalty if form2210 is not None else 0.0,
            "required_annual_payment": form2210.required_annual_payment if form2210 is not None else 0.0,
            "settled_in_april": form2210 is not None,
            "settled_by_estate": (self.members[0].settled_by or self.members[0]).is_deceased,
        }

    def _estimated_tax_figures(self, taxes: TaxesDue) -> "tuple[list[tuple[Person, float]], float, Form2210]":
        """The year's January installment and Form 2210 for a unit that pays as it goes, from the year's
        ``taxes``, without recording anything: each living member's January installment (those over half a
        cent), their total, and the Form 2210 figured with them. :meth:`_settle_year_paid_as_you_go` records
        the installments; ``USTaxSystem.compute`` reads the same figures for the year's return."""
        from .tax.payments import payments_of, underpayment_penalty

        year = self.members[0].model.year
        installments: list[tuple[Person, float]] = []
        estimated_q4 = 0.0
        for member, policy in self.estimated_payers():
            if policy.quarterly is not None:
                q4 = float(policy.quarterly[3])
            else:
                required = self._required_annual_payment(policy, projected=False, taxes=taxes)
                paid = sum(payments_of(m, year).estimated_total for m in self.members) + estimated_q4
                q4 = max(0.0, required - self._withholding_for_estimates(year) - paid)
            if q4 > 0.005:
                installments.append((member, q4))
                estimated_q4 += q4
        records = [payments_of(m, year) for m in self.members]
        summary = self._payments_summary(taxes, None, estimated_q4)
        estimated = [item for r in records for item in r.estimated]
        if estimated_q4:
            estimated.append((3, estimated_q4))
        (prior_tax, prior_agi), *others = self._prior_returns() or [(None, None)]
        self.form_2210 = partial(
            underpayment_penalty,
            year,
            tax_for_estimates(taxes),
            summary["federal_income_tax_withheld"]
            + summary["additional_medicare_tax_withheld"]
            + summary["excess_social_security_withheld"],
            estimated,
            prior_year_tax=prior_tax,
            prior_year_agi=prior_agi,
            other_prior_returns=others,
            separate=self.filing_status.name == "MARRIED_FILING_SEPARATELY",
            config=self.config,
            first_installment=self._first_installment(),
        )
        return installments, estimated_q4, self.form_2210(died=self._date_of_death())

    def _date_of_death(self) -> "datetime.date | None":
        """The date of death on a return whose members have all died (the later death's: a joint return with a survivor
        is not a decedent's), else None. A death comes before its month's bills, so it is the first of the month."""
        deaths = [m.death_period for m in self.members]
        if any(death is None for death in deaths):
            return None
        return datetime.date(*max(deaths), 1)

    def _net_payments(self, lines: "list[BillLine]", records, head) -> None:
        """Take the year's withholding and in-year estimated payments off the matching tax lines (federal
        income tax, state income tax, each member's Social Security and Medicare)."""
        federal = sum(r.federal_withheld + r.estimated_total for r in records)
        state = sum(r.state_withheld for r in records)
        by_cause = {}
        for line in lines:
            by_cause.setdefault((line.cause, line.member.unique_id), line)
        for line in lines:
            if line.cause == "federal income tax":
                line.amount -= federal
                federal = 0.0
            elif line.cause == "state income tax":
                line.amount -= state
                state = 0.0
        for member, record in zip(self.members, records, strict=True):
            for cause, paid, sink in (
                ("social security tax", record.social_security_withheld, "IRS: social security tax"),
                ("medicare tax", record.medicare_withheld, "IRS: medicare tax"),
            ):
                if not paid:
                    continue
                line = by_cause.get((cause, member.unique_id))
                if line is None:
                    lines.append(BillLine(-paid, FlowKind.TAX, member, cause, sink=sink))
                else:
                    line.amount -= paid
        if federal:
            lines.append(BillLine(-federal, FlowKind.TAX, head, "federal income tax", sink="IRS: federal income tax"))
        if state:
            lines.append(
                BillLine(-state, FlowKind.TAX, head, "state income tax", sink=f"state income tax ({self.state})")
            )

    def _tax_lines(self, taxes: TaxesDue) -> "list[BillLine]":
        """The year's taxes as ledger lines: they sum to ``taxes.total``."""
        head = self.members[0]
        federal = taxes.federal - taxes.penalties - taxes.credits
        lines = [
            BillLine(federal, FlowKind.TAX, head, "federal income tax", sink="IRS: federal income tax"),
            BillLine(
                taxes.niit, FlowKind.TAX, head, "net investment income tax", sink="IRS: net investment income tax"
            ),
            BillLine(taxes.state, FlowKind.TAX, head, "state income tax", sink=f"state income tax ({self.state})"),
        ]
        for member in self.members:
            for source, amount in member.income.penalties_by_source.items():
                cause = f"additional tax: {source.replace('_', ' ')}"
                lines.append(BillLine(amount, FlowKind.PENALTY, member, cause, sink=f"IRS: {cause}"))
                member.model.event_log.add(
                    Event(EventKind.PENALTY, person=member, amount=amount, cause=source.replace("_", " "))
                )
        for index, member in enumerate(self.members):
            if index < len(taxes.ss_by_worker):
                lines.append(
                    BillLine(
                        taxes.ss_by_worker[index],
                        FlowKind.TAX,
                        member,
                        "social security tax",
                        sink="IRS: social security tax",
                    )
                )
            if index < len(taxes.medicare_by_worker):
                lines.append(
                    BillLine(
                        taxes.medicare_by_worker[index], FlowKind.TAX, member, "medicare tax", sink="IRS: medicare tax"
                    )
                )
            if index < len(taxes.se_by_worker) and taxes.se_by_worker[index].total > 0:
                lines.append(
                    BillLine(
                        taxes.se_by_worker[index].total,
                        FlowKind.TAX,
                        member,
                        "self-employment tax",
                        sink="IRS: self-employment tax",
                    )
                )
        if taxes.additional_medicare_se > 0:
            lines.append(
                BillLine(
                    taxes.additional_medicare_se,
                    FlowKind.TAX,
                    head,
                    "additional medicare tax on self-employment income",
                    sink="IRS: medicare tax",
                )
            )
        return lines

    def _member_shares(self) -> dict[int, float]:
        """Each member's share of the unit's income taxes: their own ordinary plus preferential income
        over the unit's (negative contributions count as 0). Equal shares when nobody has income."""
        weights = {
            m.unique_id: max(0.0, ledger_ordinary_taxable(m.income) + ledger_preferential_income(m.income))
            for m in self.members
        }
        total = sum(weights.values())
        if total <= 0:
            return {m.unique_id: 1.0 / len(self.members) for m in self.members}
        return {uid: weight / total for uid, weight in weights.items()}

    def _record_stats(self, taxes: TaxesDue, tax_return: "TaxReturn | None" = None):
        """Record the year's tax stats on every member.

        Tax stats are on **every member**: payroll taxes (Social Security, Medicare) and penalties
        are each member's own; the unit's income taxes (federal, state, NIIT), credits and claimed
        itemized deductions are split pro rata by each member's share of the return's income
        (:meth:`_member_shares`). The shares sum to 1, so model-level totals equal the return's.
        A one-person unit gets the return's figures unchanged. The estimated tax penalty (Form 2210), which the
        return's total tax leaves out, counts as a penalty of the member who pays it.
        """
        for member in self.members:
            totals = member.income.totals_by_type()
            member.stat_capital_gains = _yearly_stat(
                member, totals[IncomeType.SHORT_TERM_CAPITAL_GAIN] + totals[IncomeType.LONG_TERM_CAPITAL_GAIN]
            )

        for member in self.members:
            if tax_return is not None:
                member.stat_marginal_rate = tax_return.marginal_rate
                member.stat_standard_deduction_taken = tax_return.deduction_taken == "standard"

        # (A whole-number 0 without one, so that a column of zeros keeps its type.)
        estimated_penalty = taxes.estimated_tax_penalty or 0
        if len(self.members) == 1:
            head = self.members[0]

            def reported(amount: float) -> float:
                return _yearly_stat(head, amount)

            if tax_return is not None:
                head.stat_agi = reported(tax_return.agi)
                head.stat_taxable_income = reported(tax_return.taxable_income)
            head.stat_taxes_paid = reported(taxes.total + estimated_penalty)
            head.stat_taxes_paid_federal = reported(taxes.federal + estimated_penalty)
            head.stat_taxes_paid_state = reported(taxes.state)
            # Self-employment tax is the self-employed person's Social Security and Medicare tax.
            head.stat_taxes_paid_ss = reported(taxes.ss + sum(se.social_security for se in taxes.se_by_worker))
            head.stat_taxes_paid_medicare = reported(taxes.medicare + sum(se.medicare for se in taxes.se_by_worker))
            head.stat_taxes_paid_niit = reported(taxes.niit)
            head.stat_tax_credits = reported(taxes.credits)
            head.stat_tax_penalties = reported(taxes.penalties + estimated_penalty)
            return

        shares = self._member_shares()
        income_federal = taxes.federal - taxes.penalties
        self._record_member_tax_stats(taxes, tax_return, shares, income_federal)

    _TAX_STATS = (
        "stat_taxes_paid",
        "stat_taxes_paid_federal",
        "stat_taxes_paid_state",
        "stat_taxes_paid_ss",
        "stat_taxes_paid_medicare",
        "stat_taxes_paid_niit",
        "stat_tax_credits",
        "stat_tax_penalties",
        "stat_agi",
        "stat_taxable_income",
        "stat_itemized_deductions",
    )

    def _fold_decedent_stats(self) -> None:
        """Someone who died this year is not reported on their own: their share of the return's stats, and the gains
        they realized, go to the spouse or heir who settles it (whose own return is settled first)."""
        for member in self.members:
            heir = member.settled_by
            if member.is_deceased and heir is not None:
                for name in (*self._TAX_STATS, "stat_capital_gains"):
                    setattr(heir, name, getattr(heir, name, 0) + getattr(member, name, 0))
                    setattr(member, name, 0)

    def _record_member_tax_stats(self, taxes: TaxesDue, tax_return, shares, income_federal) -> None:
        for index, member in enumerate(self.members):
            share = shares[member.unique_id]
            penalties = member.income.penalties
            if index == 0:
                penalties += taxes.estimated_tax_penalty or 0  # the first member pays it (_settle_paid_as_you_go)
            federal = share * income_federal + penalties
            state = share * taxes.state
            niit = share * taxes.niit
            credits = share * taxes.credits
            ss = taxes.ss_by_worker[index]
            medicare = taxes.medicare_by_worker[index]
            if index < len(taxes.se_by_worker):
                se = taxes.se_by_worker[index]
                se_total = sum(other.net_earnings for other in taxes.se_by_worker)
                ss += se.social_security
                medicare += se.medicare
                if se_total > 0:
                    medicare += taxes.additional_medicare_se * se.net_earnings / se_total

            def reported(amount: float, member: "Person" = member) -> float:
                return _yearly_stat(member, amount)

            member.stat_taxes_paid_federal = reported(federal)
            member.stat_taxes_paid_state = reported(state)
            member.stat_taxes_paid_ss = reported(ss)
            member.stat_taxes_paid_medicare = reported(medicare)
            member.stat_taxes_paid_niit = reported(niit)
            member.stat_tax_credits = reported(credits)
            member.stat_tax_penalties = reported(penalties)
            if tax_return is not None:
                member.stat_agi = reported(share * tax_return.agi)
                member.stat_taxable_income = reported(share * tax_return.taxable_income)
            member.stat_taxes_paid = reported(federal + state + ss + medicare + niit - credits)


def _yearly_stat(member: "Person", amount: float) -> float:
    """``amount``, dollars of the year's return, in the reporting currency at the year's average rate, as the neutral
    columns convert the same tax (``amount`` itself in a one-currency model)."""
    model = member.model
    if not model.multi_currency or model.reporting_currency == US_TAX_CURRENCY:
        return amount
    return amount * model.fx.annual_average(US_TAX_CURRENCY, model.reporting_currency, model.year)


def tax_for_estimates(taxes: TaxesDue) -> float:
    """Form 2210 line 4 ("current year tax"): tax after nonrefundable credits, plus self-employment tax, the
    Additional Medicare Tax, NIIT, additional taxes on distributions and excess advance premium tax credit,
    less refundable credits."""
    return taxes.federal + taxes.niit + taxes.se_tax + taxes.additional_medicare - taxes.credits
