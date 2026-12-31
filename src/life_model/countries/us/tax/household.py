# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Return-level pieces of a U.S. return's federal computation.

:class:`~life_model.countries.us.filing_unit.USFilingUnit` figures the return (``unit`` below); the
return-level rules it applies live here so they stay with the rest of the tax code:

* :func:`plan_deductions`: standard (with §63(f)) or itemized (after the charitable floor and the §68
  2/37 limit), the non-itemizer charitable deduction, the senior deduction and the QBI deduction;
* :func:`finish_federal`: the Form 8814 tax, AMT (Form 6251, with the minimum tax credit it generates)
  and every credit (``credits.apply_credits``), recorded on the ``TaxesDue``;
* :func:`post_year_end_adjustments`: the adjustments settled once a year before the waterfall (half of
  self-employment tax, taxable dependent care benefits, the Form 8814 inclusion, the IRA deduction and
  Roth contribution phase-outs, the student loan interest deduction and its phase-out), and
  :func:`return_with_conversion`, the return with them that a conversion to the top of a bracket is sized against;
* :func:`record_year_end`: the carryforwards and counters a settled return leaves for later years
  (minimum tax credit, charitable property carryover, AOTC years, saver's-credit distributions).

MAGI for the IRA, Roth and student-loan phase-outs is the return's AGI at the start of settlement,
before the year's waterfall draws (a draw sized later in the year does not move these deductions), with the
capital gains and losses realized by then netted and at most the year's limit of a net loss deducted
(``USFilingUnit.capital_losses_netted``). The IRA and Roth MAGIs include the taxable part of the year's Social
Security benefits, figured in the order of Pub. 590-A's Appendix B worksheets (:func:`_apply_ira_phaseouts`).
"""

from contextlib import nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ....tax.income import IncomeType, preserved_income
from ..ages import age_at_year_end, attained_age
from ..compensation import compensation_known
from ..income_rules import (
    RETIREMENT_INCOME_TYPES,
    STUDENT_LOAN_INTEREST_SOURCE,
    UNTAXED_DISTRIBUTIONS,
    UNTAXED_PLAN_DISTRIBUTIONS,
    US_TAX_CURRENCY,
    ledger_fica_wages,
    ledger_self_employment_income,
    ledger_social_security_benefits,
    ledger_tax_exempt_interest,
    ledger_taxable_social_security,
    ledger_wages,
)
from ..ira_year import (
    Form8606,
    add_nondeductible,
    attained_70_half,
    contributed_iras,
    from_dollars,
    in_dollars,
    in_order_of_their_forms,
)
from ..profile import student_record, us_profile
from .amt import AMTInputs, alternative_minimum_tax, minimum_tax_credit_generated
from .credits import ReturnFacts, Student, apply_credits, excluded_dependent_care_benefits
from .deductions import itemized_limitation, settle_property_carryforwards
from .federal import FilingStatus
from .net_operating_loss import SOURCE as NET_OPERATING_LOSS_SOURCE
from .net_operating_loss import net_operating_loss
from .qbi import QBIDeduction, qbi_deduction
from .returned_contributions import (
    EXCESS_ROTH_OVER_COMPENSATION,
    EXCESS_ROTH_OVER_MAGI,
    RETURNED_INCOME_SOURCE,
    return_excess_roth,
    return_excess_traditional,
    returned_roth_income,
)
from .self_employment import self_employment_tax

if TYPE_CHECKING:
    from collections.abc import Callable

    from ....dependents.dependent import Dependent
    from ....people.person import Person
    from ..filing_unit import USFilingUnit
    from .tax import TaxesDue

#: Ledger sources of the year-end adjustments posted by :func:`post_year_end_adjustments`.
SE_DEDUCTION_SOURCE = "se_tax_deduction"
#: What is business income for a net operating loss: an employee's wages count too (Form 172 instructions).
_BUSINESS_TYPES = (IncomeType.WAGES, IncomeType.SELF_EMPLOYMENT)
SELF_EMPLOYED_PLAN_SOURCE = "self_employed_plan"
FORM_8814_SOURCE = "form_8814"
TAXABLE_CARE_BENEFITS_SOURCE = "taxable_dependent_care_benefits"


# --------------------------------------------------------------------------------------------------
# Facts about members and children
# --------------------------------------------------------------------------------------------------


def _children(unit: "USFilingUnit"):
    return [child for member in unit.members for child in member.children if child.age >= 0]


def _is_student(child) -> bool:
    return bool(getattr(child, "in_college_band", False))


def _is_dependent_child(child, dep) -> bool:
    """A qualifying child (IRC §152(c)(3)): under 19 at year end, or a student under 24."""
    age = child.age
    return 0 <= age and (
        age < dep.dependent_age_limit or (_is_student(child) and age < dep.student_dependent_age_limit)
    )


def has_dependent_child(member: "Person") -> bool:
    """Whether ``member`` has a dependent child this year (a qualifying child)."""
    dep = member.model.config.dependents
    return any(_is_dependent_child(child, dep) for child in member.children)


def qualifying_relatives(unit: "USFilingUnit") -> list:
    """The unit's qualifying relatives this year (a supported parent): under the U.S. income limit
    (``Dependent.qualifies`` with the U.S. system's ``dependent_income_limit``)."""
    year = unit.members[0].model.year
    return [d for m in unit.members for d in getattr(m, "qualifying_relatives", ()) if d.qualifies(year, "US")]


def qualifies_for_head_of_household(dependent: "Dependent") -> bool:
    """A head-of-household qualifying person this year (IRC §2(b)(1)): a U.S. qualifying relative who is a parent
    wherever they live, anyone else only when living with the supporter (``dependent.qualifies_for_head_of_household``
    is this function)."""
    return dependent.qualifies(dependent.model.year, "US") and (
        dependent.relationship == "parent" or dependent.lives_with
    )


def dependent_counts(unit: "USFilingUnit") -> dict[str, int]:
    """Children by the credit they qualify for: ``ctc`` (under 17), ``other`` (credit for other
    dependents: 17-18, a student under 24, or a qualifying relative), ``eitc`` (under 19, or a student
    under 24), ``care`` (every child under 13, when any of them had care expenses this year: §21(c) counts the
    qualifying children, not those with costs) and ``relatives`` (qualifying relatives, a supported parent: in
    ``other``, not EITC children)."""
    dep = unit.config.dependents
    ctc = other = eitc = under_13 = 0
    care_paid = False
    for child in _children(unit):
        age = child.age
        dependent = _is_dependent_child(child, dep)
        if age <= dep.ctc_qualifying_age_max:
            ctc += 1
        elif dependent:
            other += 1
        if dependent:
            eitc += 1
        if age < 13:
            under_13 += 1
            care_paid = care_paid or getattr(child, "care_expenses_this_year", 0.0) > 0
    care = under_13 if care_paid else 0
    relatives = len(qualifying_relatives(unit))
    return {"ctc": ctc, "other": other + relatives, "eitc": eitc, "care": care, "relatives": relatives}


def care_expenses(unit: "USFilingUnit") -> float:
    """The year's care costs of the members' children under 13. A final return of someone's own counts the children who
    passed to the heir, for the exclusion of the benefits that paid for their care. For a year the run began within, see
    ``USFilingUnit.year_over_months``."""
    children = _children(unit)
    heir = getattr(unit.members[0], "settled_by", None)
    if heir is not None:
        children += [child for child in heir.children if child.age >= 0]
    paid = sum(getattr(child, "care_expenses_this_year", 0.0) for child in children if child.age < 13)
    return paid * unit.year_over_months


def students(unit: "USFilingUnit") -> list[Student]:
    """Dependent students in college this year with expenses not paid by tax-free 529 withdrawals."""
    out = []
    for child in _children(unit):
        if not _is_student(child):
            continue
        expenses = getattr(child, "education_expenses_this_year", 0.0) - getattr(child, "education_paid_by_529", 0.0)
        if expenses > 0:
            goes_on = not unit.looks_ahead or child.in_college_band_now
            expenses *= unit.year_over_months if goes_on else 1.0
            out.append(Student(expenses, student_record(child).aotc_years_claimed))
    return out


def se_profits(unit: "USFilingUnit") -> list[float]:
    """Each member's Schedule SE profit: the self-employment income the SECA tax applies to (on a return abroad,
    :meth:`~life_model.countries.us.cross_border.USIncomeView.self_employment_covered`)."""
    if getattr(unit, "abroad", None) is not None:
        return [_se_profit(m) for m in unit.members]
    return [ledger_self_employment_income(m.income) for m in unit.members]


def _se_profit(member: "Person") -> float:
    from ..cross_border import view_of

    view = view_of(member)
    return view.self_employment_covered() if view is not None else ledger_self_employment_income(member.income)


def ss_wages(unit: "USFilingUnit") -> list[float]:
    """Each member's W-2 Social Security wages (FICA wages capped at the wage base)."""
    base = unit.config.tax.fica.social_security_max_income
    return [min(max(0.0, ledger_fica_wages(m.income)), base) for m in unit.members]


def earned_incomes(unit: "USFilingUnit", taxes: "TaxesDue | None" = None) -> list[float]:
    """Earned income per member (EIC / Schedule 8812 / Form 2441): W-2 box 1 wages plus net profit less
    the deductible half of SE tax."""
    out = []
    for index, member in enumerate(unit.members):
        se_half = 0.0
        if taxes is not None and index < len(taxes.se_by_worker):
            se_half = taxes.se_by_worker[index].deduction
        out.append(ledger_wages(member.income) + ledger_self_employment_income(member.income) - se_half)
    return out


def investment_income(unit: "USFilingUnit", additional_preferential: float = 0.0, additional_short_term: float = 0.0):
    """§32(i) disqualified income: interest (incl. tax-exempt), dividends and net capital gain."""
    total = additional_preferential + additional_short_term
    gains = 0.0
    for member in unit.members:
        totals = member.income.totals_by_type()
        total += (
            totals[IncomeType.INTEREST]
            + totals[IncomeType.TREASURY_INTEREST]
            + totals[IncomeType.TAX_EXEMPT_INTEREST]
            + totals[IncomeType.QUALIFIED_DIVIDEND]
        )
        gains += totals[IncomeType.SHORT_TERM_CAPITAL_GAIN] + totals[IncomeType.LONG_TERM_CAPITAL_GAIN]
    return total + max(0.0, gains)


def nontaxable_social_security(unit: "USFilingUnit") -> float:
    """The untaxed part of the members' Social Security benefits, at the taxable share last recorded."""
    return sum(
        ledger_social_security_benefits(m.income) - ledger_taxable_social_security(m.income) for m in unit.members
    )


def elderly_filers(unit: "USFilingUnit") -> int:
    """How many of the filers may take the credit for the elderly (IRC §22): those of 65 or older.

    A married person needs a joint return unless the spouses lived apart all year (§22(e)(1)). The model's spouses share
    a household, so there is none on a separate return, nor for a head of household married to a non-resident alien
    (still married under §7703). None either on a return with a non-resident alien month (§22(f))."""
    params = unit.config.tax.federal.credits.elderly
    if params is None or unit.filing_status is FilingStatus.MARRIED_FILING_SEPARATELY:
        return 0
    joint = unit.filing_status is FilingStatus.MARRIED_FILING_JOINTLY
    if not joint and any(m.spouse is not None for m in unit.members):
        return 0
    abroad = getattr(unit, "abroad", None)
    if abroad is not None and abroad.dual_status:
        return 0
    # Schedule R instructions, "Age 65".
    return sum(attained_age(m, m.model.year) >= params.age for m in unit.members)


def amt_credit_carryforward(member: "Person") -> float:
    return us_profile(member).amt_credit_carryforward


#: Sources of pre-tax distributions that the saver's credit does not count (:func:`retirement_distributions`).
_NOT_SAVERS_DISTRIBUTIONS = frozenset({"hsa", "roth_conversion", "inherited", RETURNED_INCOME_SOURCE})


def _distribution_history(member: "Person") -> dict:
    return us_profile(member).retirement_distribution_history


def retirement_distributions(member: "Person") -> float:
    """The year's distributions, taxed or not, from retirement plans and IRAs (Form 8880 line 4; IRC §25B(d)(2)): 401(k)
    and IRA withdrawals, Roth ones included, and pensions and qualified annuities. An HSA is not such a plan; conversions
    (§25B(d)(2)(C)(ii)), a returned contribution's net income (§25B(d)(2)(C)(i)) and accounts inherited from somebody other
    than a spouse are left out, as the form says, and so is a plan of another country. A military pension would be left
    out too, but a pension does not say that it is one."""
    taxed = sum(
        # A pension's payment can hold the employee's own after-tax money.
        e.received if e.income_type is IncomeType.PENSION else e.amount
        for e in member.income.legacy_entries()
        if e.income_type in RETIREMENT_INCOME_TYPES
        and e.source not in _NOT_SAVERS_DISTRIBUTIONS
        and e.source_country in (None, "US")
    )
    memos = member.income.memos
    return taxed + memos.get(UNTAXED_DISTRIBUTIONS, 0.0) + memos.get(UNTAXED_PLAN_DISTRIBUTIONS, 0.0)


def savers_contributions(unit: "USFilingUnit", additional_distribution: float = 0.0) -> list[float]:
    """Form 8880 line 5 per member: elective deferrals and IRA contributions less the distributions of
    the testing period (this year and the two before; both spouses' on a joint return). The law's period runs on to the
    due date of the return (§25B(d)(2)(B)(iii)); the return is figured in December, before those months are known.
    ``additional_distribution`` is a withdrawal being sized; what it takes from inherited accounts does not count."""
    from .. import person_rules

    year = unit.members[0].model.year
    distributions = additional_distribution
    if additional_distribution > 0:
        distributions -= sum(unit.prospective_inherited_allocation(additional_distribution).values())
    for member in unit.members:
        history = _distribution_history(member)
        distributions += retirement_distributions(member) + history.get(year - 1, 0.0) + history.get(year - 2, 0.0)
    # Joint filers count both spouses' distributions against each spouse's contributions (Form 8880).
    return [
        max(
            0.0,
            person_rules.elective_deferrals_ytd(member) * unit.year_over_months
            + person_rules.ira_contributions_ytd(member)
            - distributions,
        )
        for member in unit.members
    ]


# --------------------------------------------------------------------------------------------------
# Deductions
# --------------------------------------------------------------------------------------------------


@dataclass
class DeductionPlan:
    """The return's deductions (Form 1040 lines 12e-14)."""

    standard: float
    additional_standard: float
    itemized_before_limit: float
    itemized: float
    itemized_limitation: float
    non_itemizer_charitable: float
    senior: float
    qbi: QBIDeduction
    itemize: bool
    charitable: Any = None

    @property
    def total(self) -> float:
        base = self.itemized if self.itemize else self.standard + self.non_itemizer_charitable
        return base + self.senior + self.qbi.deduction


def _top_bracket_start(unit: "USFilingUnit") -> float:
    brackets = unit.config.get_federal_tax_brackets(unit.filing_status)
    return float(brackets[-2][1]) if len(brackets) > 1 else float("inf")


def _qbi_amounts(unit: "USFilingUnit") -> tuple[float, float]:
    """Qualified business income: net profit less the deductible half of SE tax and the self-employed plan deduction
    (both already on the ledger as adjustments). Returns the return's total and the part from specified service
    businesses."""
    profit = sum(ledger_self_employment_income(m.income) for m in unit.members)
    adjustments = sum(
        -e.amount
        for m in unit.members
        for e in m.income.legacy_entries()
        if e.income_type == IncomeType.ORDINARY and e.source in (SE_DEDUCTION_SOURCE, SELF_EMPLOYED_PLAN_SOURCE)
    )
    return profit - adjustments, sum(_sstb_qbi(m) for m in unit.members)


def _sstb_qbi(member: "Person") -> float:
    """The member's qualified business income from specified service businesses: each one's profit and plan deduction,
    and its share, by profit, of the SE tax deduction (Reg. §1.199A-3(b)(1)(vi))."""
    entries = member.income.legacy_entries()
    profits: dict[int, float] = {}
    service: set[int] = set()
    for e in entries:
        if e.income_type == IncomeType.SELF_EMPLOYMENT:
            profits[id(e.origin)] = profits.get(id(e.origin), 0.0) + e.amount
            if _is_sstb(e.origin):
                service.add(id(e.origin))
    if not service:
        return 0.0
    total = sum(p for p in profits.values() if p > 0)
    share = sum(p for key, p in profits.items() if p > 0 and key in service) / total if total > 0 else 0.0
    qbi = sum(profits[key] for key in service)
    for e in entries:
        if e.income_type == IncomeType.ORDINARY and e.source == SE_DEDUCTION_SOURCE:
            qbi += e.amount * share
        elif e.income_type == IncomeType.ORDINARY and e.source == SELF_EMPLOYED_PLAN_SOURCE and _is_sstb(e.origin):
            qbi += e.amount
    return qbi


def _is_sstb(business: object) -> bool:
    return bool(getattr(getattr(business, "pay", None), "sstb", False))


def plan_deductions(
    unit: "USFilingUnit",
    agi: float,
    standard: float,
    itemized: float,
    senior: float,
    preferential: float,
    additional_standard: float = 0.0,
    charitable=None,
    itemize: bool | None = None,
) -> DeductionPlan:
    """The standard or the itemized deduction (``itemize``; None: the larger one), and the deductions taken on top of
    either. Which one the return takes is the filing unit's choice (``USFilingUnit.get_income_taxes_due``).

    The non-itemizer charitable deduction (2026+) rides with the standard deduction; QBI is figured on
    taxable income before it and without §68 (§199A(e)(1)); §68 then cuts the itemized deductions by
    2/37 of the lesser of them and the income above the 37% bracket start. The itemized deductions are the
    larger ones when, after that cut, they beat the standard deduction plus the non-itemizer deduction.
    """
    year = unit.members[0].model.year
    non_itemizer = charitable.non_itemizer if charitable is not None else 0.0
    params = unit.config.tax.federal.qbi
    business, service_business = _qbi_amounts(unit)
    carried_loss = sum(us_profile(m).qbi_loss_carryforward for m in unit.members)

    def qbi_for(itemize_now: bool) -> QBIDeduction:
        before = agi - (itemized if itemize_now else standard + non_itemizer) - senior
        return qbi_deduction(
            business,
            max(0.0, before),
            preferential,
            unit.filing_status,
            params,
            sstb_qbi=service_business,
            loss_carryforward=carried_loss,
        )

    first = itemized > standard + non_itemizer if itemize is None else itemize
    qbi = qbi_for(first)
    limitation = itemized_limitation(
        itemized, agi - senior - qbi.deduction, _top_bracket_start(unit), year, unit.config
    )
    itemized_after = itemized - limitation
    final = itemized_after > standard + non_itemizer if itemize is None else itemize
    if final != first:
        qbi = qbi_for(final)
    return DeductionPlan(
        standard=standard,
        additional_standard=additional_standard,
        itemized_before_limit=itemized,
        itemized=itemized_after,
        itemized_limitation=limitation,
        non_itemizer_charitable=0.0 if final else non_itemizer,
        senior=senior,
        qbi=qbi,
        itemize=final,
        charitable=charitable,
    )


# --------------------------------------------------------------------------------------------------
# Kiddie tax (Form 8814, the parents' election)
# --------------------------------------------------------------------------------------------------


def _child_unearned(child) -> tuple[float, float]:
    return getattr(child, "interest_annual", 0.0), getattr(child, "dividends_annual", 0.0)


def _form_8814_children(unit: "USFilingUnit"):
    """``(child, interest, dividends, base)`` for each child whose income the parents report (Form 8814:
    under 19 or a student under 24, interest and dividends only, gross under 10 x the base amount)."""
    params = unit.config.tax.federal.kiddie_tax
    if params is None:
        return []
    dep = unit.config.dependents
    out = []
    for child in _children(unit):
        interest, dividends = _child_unearned(child)
        gross = interest + dividends
        young = child.age < dep.dependent_age_limit or (
            _is_student(child) and child.age < dep.student_dependent_age_limit
        )
        if gross > 0 and young and gross < 10 * params.base_amount:
            out.append((child, interest, dividends, params.base_amount))
    return out


def form_8814_tax(unit: "USFilingUnit") -> float:
    """Form 8814 Part II: 10% of each child's income over the base amount, at most 10% of the base."""
    return sum(min(0.10 * max(0.0, i + d - base), 0.10 * base) for _c, i, d, base in _form_8814_children(unit))


def _post_form_8814(unit: "USFilingUnit") -> None:
    """Form 8814 lines 5-12: the child's income over twice the base goes on the head's return, the
    qualified-dividend share as qualified dividends (line 3a), the rest on Schedule 1 line 8z."""
    head = unit.members[0]
    for _child, interest, dividends, base in _form_8814_children(unit):
        gross = interest + dividends
        included = gross - 2 * base
        if included <= 0:
            continue
        qualified = included * dividends / gross
        if qualified > 0:
            head.income.add(IncomeType.QUALIFIED_DIVIDEND, qualified, source=FORM_8814_SOURCE, currency=US_TAX_CURRENCY)
        if included - qualified > 0:
            head.income.add(
                IncomeType.ORDINARY, included - qualified, source=FORM_8814_SOURCE, currency=US_TAX_CURRENCY
            )


def marketplace_months(unit: "USFilingUnit") -> "list[tuple[float, float, float]]":
    """The unit's marketplace coverage months this year, summed across its members' policies by month. For a year the run
    began within (``USFilingUnit.year_over_months``), more months like the first stand for those before the run; for one
    that is projected (``USFilingUnit.looks_ahead``), more like the last, while a policy is in force, for those to come."""
    months: list[tuple[float, float, float]] = []
    in_force = False
    for member in unit.members:
        for policy in member.model.registries.general_insurance_policies.get_items(member):
            if getattr(policy.coverage, "marketplace", None) is None:
                continue
            in_force = in_force or policy.is_coverage_active
            for index, month in enumerate(policy.coverage.ptc_months):
                if index < len(months):
                    months[index] = tuple(a + b for a, b in zip(months[index], month, strict=True))
                else:
                    months.append(month)
    if unit.looks_ahead:
        return months + months[-1:] * (12 - unit.members[0].model.month if in_force else 0)
    before_the_run = round(len(months) * (unit.year_over_months - 1))
    return months[:1] * before_the_run + months


def premium_tax_credit_figures(unit: "USFilingUnit", agi: float, counts: dict) -> "dict[str, float] | None":
    """Form 8962 for the unit's marketplace coverage (None without any): household income is AGI plus
    tax-exempt interest and the nontaxable part of Social Security; the family is the filers and their
    dependents."""
    from .ptc import premium_tax_credit

    params = unit.config.tax.federal.premium_tax_credit
    months = marketplace_months(unit)
    if params is None or not months:
        return None
    exempt = sum(ledger_tax_exempt_interest(m.income) for m in unit.members)
    household_income = max(0.0, agi + exempt + nontaxable_social_security(unit))
    abroad = getattr(unit, "abroad", None)
    if abroad is not None and abroad.excluded > 0:
        household_income += abroad.excluded  # §36B(d)(2)(B)(i)
    filers = 2 if unit.filing_status.name == "MARRIED_FILING_JOINTLY" else 1
    size = filers + counts["ctc"] + counts["other"]
    return premium_tax_credit(household_income, size, months, unit.filing_status, params)


# --------------------------------------------------------------------------------------------------
# AMT, kiddie tax and credits on the TaxesDue
# --------------------------------------------------------------------------------------------------


def finish_federal(
    unit: "USFilingUnit",
    taxes: "TaxesDue",
    agi: float,
    plan: DeductionPlan,
    salt: float,
    *,
    additional_income: float = 0.0,
    additional_preferential: float = 0.0,
    additional_short_term: float = 0.0,
) -> None:
    """Add the Form 8814 tax, the excess advance premium credit repaid and AMT to ``taxes.federal``, then apply every
    credit. ``additional_income`` is the prospective pre-tax withdrawal in ``agi``."""
    config = unit.config
    status = unit.filing_status
    kiddie = form_8814_tax(unit)
    taxes.kiddie_tax = kiddie
    taxes.federal += kiddie
    counts = dependent_counts(unit)
    ptc = premium_tax_credit_figures(unit, agi, counts)
    if ptc is not None:
        taxes.ptc_detail = dict(ptc)
        taxes.excess_advance_ptc = ptc["repayment"]
        taxes.federal += ptc["repayment"]
    # Form 1040 line 16 plus Schedule 2 line 1z, the excess advance premium credit repaid (Form 8962 line 29): the
    # regular tax of Form 6251 line 10, Form 8801 lines 14 and 22 and Form 1116 line 20.
    regular_tax = taxes.ordinary_tax + taxes.preferential_tax + kiddie + taxes.excess_advance_ptc

    abroad = getattr(unit, "abroad", None)

    def foreign_credit_against(tax: float) -> float:
        if abroad is None:
            return 0.0
        figures = abroad.credit_against(tax, taxes.total_income)
        return 0.0 if figures is None else min(figures.credit, tax)

    params = config.tax.federal.amt
    carryforward = sum(amt_credit_carryforward(m) for m in unit.members)
    tentative = 0.0
    if params is not None:
        iso = sum(m.income.memos.get("iso_spread", 0.0) for m in unit.members)
        inputs = AMTInputs(
            taxable_income=agi - plan.total,
            senior_deduction=plan.senior,
            deduction_addback=salt if plan.itemize else plan.standard,
            iso_adjustment=iso,
            itemized_limitation=plan.itemized_limitation if plan.itemize else 0.0,
            preferential_income=max(0.0, unit.preferential_income + additional_preferential),
            regular_taxable_ordinary=taxes.taxable_ordinary,
            regular_tax=regular_tax,
        )
        brackets = config.get_capital_gains_brackets(status)
        result = alternative_minimum_tax(inputs, status, params, brackets)
        taxes.amt_detail = result
        taxes.amt = result.amt
        tentative = result.tentative_minimum_tax
        taxes.federal += result.amt
        if result.amt > 0 and iso > 0:
            exclusion = alternative_minimum_tax(inputs, status, params, brackets, include_deferral_items=False)
            taxes.amt_credit_generated = minimum_tax_credit_generated(
                result, exclusion, regular_tax, None if abroad is None else foreign_credit_against
            )
        if abroad is not None and carryforward > 0:
            tentative -= foreign_credit_against(tentative)

    # Form 1116 (Schedule 3 line 1): the first nonrefundable credit, limited by the regular tax and the AMT; the
    # other credits are limited by what it leaves.
    foreign_credit = carried_back = 0.0
    if abroad is not None:
        figures = abroad.foreign_tax_credit(regular_tax + taxes.amt, taxes.total_income)
        if figures is not None:
            foreign_credit = min(figures.credit, regular_tax + taxes.amt)
            carried_back = figures.carried_back
    earned = earned_incomes(unit, taxes)
    taxes.earned_income = sum(earned)
    benefits = sum(m.income.memos.get("dependent_care_benefits", 0.0) for m in unit.members) * unit.year_over_months
    expenses = care_expenses(unit)
    excluded = excluded_dependent_care_benefits(benefits, expenses, earned, status, config.tax.federal.dependent_care)
    facts = ReturnFacts(
        year=unit.members[0].model.year,
        filing_status=status,
        agi=agi,
        tax_before_credits=(regular_tax + taxes.amt - foreign_credit if foreign_credit else regular_tax + taxes.amt),
        regular_tax=max(0.0, regular_tax - foreign_credit) if foreign_credit else regular_tax,
        tentative_minimum_tax=tentative,
        earned_income=earned,
        ages=[attained_age(m, m.model.year) for m in unit.members],
        birthday_ages=[age_at_year_end(m, m.model.year) for m in unit.members],
        investment_income=investment_income(unit, additional_preferential, additional_short_term),
        ctc_children=counts["ctc"],
        other_dependents=counts["other"],
        eitc_children=counts["eitc"],
        care_persons=counts["care"],
        care_expenses=expenses,
        excluded_care_benefits=excluded,
        elderly_filers=elderly_filers(unit),
        nontaxable_social_security=nontaxable_social_security(unit),
        students=students(unit),
        savers_contributions=savers_contributions(unit, additional_income),
        payroll_taxes_withheld=sum(taxes.ss_by_worker) + sum(taxes.medicare_by_worker),
        se_tax_deduction=sum(se.deduction for se in taxes.se_by_worker),
        amt_credit_carryforward=carryforward,
        ptc=ptc,
    )
    if abroad is not None:
        facts.eitc_allowed = abroad.eitc_allowed()
        facts.refundable_ctc_allowed = abroad.excluded <= 0
        facts.foreign_income_excluded = abroad.excluded
    for line in apply_credits(facts, config):
        taxes.credits += line.total
        taxes.nonrefundable_credits += line.nonrefundable
        taxes.refundable_credits += line.refundable
        taxes.credits_detail[line.name] = taxes.credits_detail.get(line.name, 0.0) + line.total
        if line.nonrefundable:
            taxes.credits_nonrefundable[line.name] = line.nonrefundable
        if line.refundable:
            taxes.credits_refundable[line.name] = line.refundable
        taxes.credit_details[line.name] = dict(line.detail)
    if foreign_credit or carried_back:
        taxes.foreign_tax_credit = foreign_credit
        taxes.credits += foreign_credit + carried_back
        taxes.nonrefundable_credits += foreign_credit
        taxes.refundable_credits += carried_back
        taxes.credits_detail["foreign_tax_credit"] = foreign_credit + carried_back
        if foreign_credit:
            taxes.credits_nonrefundable["foreign_tax_credit"] = foreign_credit
        if carried_back:
            taxes.credits_refundable["foreign_tax_credit"] = carried_back


# --------------------------------------------------------------------------------------------------
# Year-end adjustments (posted once, before the waterfall)
# --------------------------------------------------------------------------------------------------


def _round_ira_limit(amount: float, *, floor_200: bool = True) -> float:
    """§219(g)(2)(C) / §408A(c)(3)(A): a phased-down limit is rounded up to the next $10, and is at
    least $200 while not fully phased out. The amount is taken to the cent first, so that floating-point residue does
    not round a multiple of $10 up."""
    amount = round(amount, 2)
    if amount <= 0:
        return 0.0
    rounded = -(-amount // 10) * 10
    return max(rounded, 200.0) if floor_200 else rounded


def active_participant(member: "Person") -> bool:
    """Whether ``member`` was an active participant in a workplace plan for any part of this year (IRC §219(g)(5); Pub.
    590-A, "For Which Year(s) Are You Covered?").

    * Defined contribution plans: a job or business, also one that has ended in the year, that put money in its 401(k)
      or self-employed plan, or a business that will with December's payment. A plan that takes nothing in the year covers
      nobody.
    * Defined benefit plans: a pension whose job paid them in the year, vested or not, since whoever is eligible to
      participate is covered.

    An heir has the jobs and pensions of somebody who died in the year: they cover the one who died only."""
    from ..employer_plans import USSelfEmployedPlan

    record = us_profile(member)
    if record.covered_at_death is not None:
        return record.covered_at_death
    passed_on = _passed_on_to(member)
    jobs = [job for job in member.jobs if not any(job is other for other in passed_on)]
    if any(sum(paid.contributions()) + paid.after_tax > 0 for paid in (job.year_to_date for job in jobs)):
        return True
    if any(
        plan.contributes_in_december() for job in jobs for plan in job.plans if isinstance(plan, USSelfEmployedPlan)
    ):
        return True
    year = member.model.year
    return any(
        pension.accrues_service and getattr(pension.sponsoring_job(), "_booked_year", None) == year
        for pension in member.pensions
        if not any(pension is other for other in passed_on)
    )


def _passed_on_to(member: "Person") -> "list[Any]":
    """The jobs and pensions ``member`` has from people who died this year."""
    late = [*member.final_returns, getattr(member, "deceased_spouse_this_year", None)]
    return [item for person in late if person is not None for item in us_profile(person).work_at_death]


def _ira_contributions(member: "Person", kind: str) -> float:
    """What ``member`` put in ``kind`` of IRA this year, whoever has the accounts now, in dollars."""
    iras = contributed_iras(member, kind)
    return sum(in_dollars(ira.model, ira.contributions_of(member), ira.currency) for ira in iras)


def _ira_deducted(member: "Person") -> float:
    """The traditional IRA contributions deducted on ``member``'s ledger."""
    return sum(
        -e.amount
        for e in member.income.legacy_entries()
        if e.income_type == IncomeType.ORDINARY and e.source == "ira_deduction"
    )


def _agi_before_ira_deduction(unit: "USFilingUnit") -> tuple[float, float]:
    """AGI without the IRA deduction and the taxable Social Security, and the benefits taxable on it (Pub. 590-A,
    Appendix B, Worksheet 1)."""
    deducted = sum(_ira_deducted(m) for m in unit.members)
    # Without whatever taxable share of the benefits a last computation recorded; the traditional phase-out's add-backs
    # leave it unchanged.
    base = unit.agi() - sum(ledger_taxable_social_security(m.income) for m in unit.members) + deducted
    return base, unit.taxable_social_security(additional_income=deducted)


def _compensation(member: "Person") -> float:
    """``member``'s compensation for the year (§219(b)(1)(B) and (f)(1); Pub. 590-A, "What Is Compensation?"): wages, and
    self-employment earnings less the deductions for half the self-employment tax and the owner's own plan contributions
    (a loss is not taken off the wages), without the foreign earned income the return excludes (§911(d)(9))."""
    from ..cross_border import view_of

    business = ledger_self_employment_income(member.income) + sum(
        e.amount for e in member.income.legacy_entries() if e.source in (SE_DEDUCTION_SOURCE, "self_employed_plan")
    )
    view = view_of(member) if member.model.multi_country else None
    excluded = view.excluded if view is not None else 0.0
    return max(0.0, ledger_wages(member.income) + max(0.0, business) - excluded)


def ira_compensation_limit(unit: "USFilingUnit", member: "Person") -> float:
    """The most ``member`` may put in IRAs for the year by the compensation test: their own compensation (§219(b)(1)(B))
    or, on a joint return when the spouse's is larger, that plus the spouse's less the spouse's own IRA contributions,
    traditional and Roth (§219(c)(1)). No limit in a year whose compensation is not known (:func:`_compensation_test`)."""
    if not _compensation_test(unit):
        return float("inf")
    own = _compensation(member)
    if unit.filing_status != FilingStatus.MARRIED_FILING_JOINTLY:
        return own
    for spouse in unit.members:
        if spouse is not member and _compensation(spouse) > own:
            contributed = _ira_contributions(spouse, "traditional") + _ira_contributions(spouse, "roth")
            return own + max(0.0, _compensation(spouse) - contributed)
    return own


def _compensation_test(unit: "USFilingUnit") -> bool:
    """Whether the return holds IRA contributions to the year's compensation: not in a run's part first year
    (:mod:`~life_model.countries.us.compensation`), unless the return excludes foreign earned income, which leaves none of
    the pay excluded for an IRA in any month."""
    abroad = getattr(unit, "abroad", None)
    return compensation_known(unit.members[0].model) or (abroad is not None and abroad.excluded > 0)


def _return_contributions_over_compensation(unit: "USFilingUnit") -> None:
    """Take out what the members put in IRAs above the compensation test, before the return is due (§408(d)(4)). A Roth
    IRA may take what the limit leaves after the contributions to other IRAs (§408A(c)(2)), so its money goes first."""
    if not _compensation_test(unit):
        return
    for member in in_order_of_their_forms(unit.members):
        traditional = _ira_contributions(member, "traditional")
        if traditional + _ira_contributions(member, "roth") <= 0:
            continue
        limit = ira_compensation_limit(unit, member)
        roth_excess = _roth_over_the_compensation(unit, member)
        if roth_excess > 0.005:
            return_excess_roth(member, roth_excess, EXCESS_ROTH_OVER_COMPENSATION)
        if traditional - limit > 0.005:
            return_excess_traditional(member, traditional - limit)


def _roth_over_the_compensation(unit: "USFilingUnit", member: "Person") -> float:
    """What ``member`` has in Roth IRAs this year over what the compensation test leaves after their traditional ones."""
    roth = _ira_contributions(member, "roth")
    if roth <= 0:
        return 0.0
    left = ira_compensation_limit(unit, member) - _ira_contributions(member, "traditional")
    return max(0.0, roth - max(0.0, left))


def _spouse_covered(unit: "USFilingUnit", member: "Person") -> bool:
    """Whether ``member``'s spouse was an active participant this year: the other person on the return or, on a separate
    return, the spouse who files their own (one who died this year included). The model's spouses share a household, so
    the exception for a couple who lived apart all year (§219(g)(4)) never applies."""
    if unit.filing_status == FilingStatus.MARRIED_FILING_SEPARATELY:
        spouse = member.spouse or getattr(member, "deceased_spouse_this_year", None)
        return spouse is not None and active_participant(spouse)
    return any(active_participant(m) for m in unit.members if m is not member)


def _ira_deduction_range(unit: "USFilingUnit", member: "Person"):
    """The income range that phases out ``member``'s traditional IRA deduction (§219(g)), None when nothing does: neither
    they nor their spouse is covered by a workplace plan, or the year's parameters have no phase-outs."""
    params, status = unit.config.tax.federal.ira_phaseouts, unit.filing_status
    if params is None:
        return None
    if active_participant(member):
        if status == FilingStatus.MARRIED_FILING_SEPARATELY:
            return params.separate
        return params.traditional_joint if status.joint_rates else params.traditional_single
    if status == FilingStatus.MARRIED_FILING_JOINTLY and _spouse_covered(unit, member):
        return params.traditional_spouse_covered
    if status == FilingStatus.MARRIED_FILING_SEPARATELY and _spouse_covered(unit, member):
        return params.separate
    return None


def ira_deduction_can_be_cut(unit: "USFilingUnit", member: "Person") -> bool:
    """Whether ``member`` has put money in a traditional IRA this year whose deduction the return's income limits."""
    return _ira_contributions(member, "traditional") > 0 and _ira_deduction_range(unit, member) is not None


def _ira_deduction_allowed(
    unit: "USFilingUnit", member: "Person", contributed: float, limit: float, magi: float
) -> float:
    """The part of ``member``'s traditional IRA contributions deductible at ``magi`` (§219(g)), ``limit`` being the most
    they may contribute."""
    range_ = _ira_deduction_range(unit, member)
    if range_ is None:
        return contributed
    fraction = range_.fraction_allowed(magi)
    return min(contributed, _round_ira_limit(limit * fraction)) if fraction > 0 else 0.0


def _not_deductible(contributed: float, allowed: float) -> float:
    """What of ``contributed`` is nondeductible (Form 8606, line 1) when ``allowed`` can be deducted. Less than half a cent is
    nothing: the two are sums of a year's months, so what is deducted in full can differ from its limit in binary, and
    any nondeductible contribution makes Pub. 590-B, Worksheet 1-1, apply (:meth:`Form8606.untaxed`)."""
    left = contributed - allowed
    return left if left > 0.005 else 0.0


def _apply_ira_phaseouts(unit: "USFilingUnit") -> None:
    """Traditional IRA deduction (§219(g)) and Roth contribution (§408A(c)(3)) phase-outs, and the year's Form 8606.

    The two MAGIs differ in the taxable Social Security they include (Pub. 590-A, Appendix B, which breaks the
    circularity between the deduction and the taxable benefits by its order): the traditional IRA deduction's MAGI
    (Worksheet 1-1, §219(g)(3)(A)) is AGI figured without the IRA deduction, with the benefits taxable before it
    (Appendix B Worksheet 1); the deduction is then figured for every member, and the Roth MAGI (Worksheet 2-1,
    §408A(c)(3)(B)) is the return's AGI, with the benefits taxable after the allowed deduction (Worksheet 3), plus the
    traditional IRA deduction, less the income of the year's conversions to a Roth IRA (§408A(c)(3)(B)(i); Worksheet
    2-1, line 2: an in-plan 401(k) Roth rollover is not one). Neither includes the student loan interest deduction,
    posted after these.

    What was put in over the year's compensation is taken out first, with or without phase-outs in the year's
    parameters. A contribution is taken out with its net income (:mod:`.returned_contributions`), which the MAGIs include.
    The deduction's phase-out then reduces the dollar limit (Worksheet 1-2, lines 4 and 5), and the Roth limit's the lesser
    of the dollar limit and the compensation (Worksheet 2-2, line 6).

    The year's distributions and conversions from traditional IRAs are taxed by Form 8606 with the year's nondeductible
    contributions in the basis (:class:`~life_model.countries.us.ira_year.Form8606`). Their taxable part is in the MAGI that
    limits the deduction, so for somebody whose deduction it can limit it is figured for that with all the year's
    contributions as basis (Pub. 590-B, Worksheet 1-1).
    """
    _return_contributions_over_compensation(unit)
    for member in in_order_of_their_forms(unit.members):
        if member.is_deceased and _has_ira_year(member):
            Form8606(member).make_way()
        for inherited in us_profile(member).ira_year.inherited.values():
            inherited.figure()
    # The net income of a Roth contribution returned here is in both MAGIs too, so the limits are read again after it.
    while _apply_ira_income_limits(unit):
        pass


def _has_ira_year(member: "Person") -> bool:
    """Whether the year end has something to figure for the IRAs that ``member``, who died this year, left or had inherited:
    contributions of the year, or distributions with basis."""
    record = us_profile(member).ira_year
    if record.at_death is None:
        return False
    if _ira_contributions(member, "traditional") + _ira_contributions(member, "roth") > 0:
        return True
    if any(inherited.distributions and inherited.basis > 0 for inherited in record.inherited.values()):
        return True
    return bool(record.distributions or record.gifts) and record.at_death.basis + record.recovered > 0


def _left_iras_to(members: "list[Person]") -> "list[Person]":
    """The people who died this year, have a last return that is still to be settled, and left IRAs with something to figure
    (:func:`_has_ira_year`) to one of ``members``: the return of those has to wait for theirs."""
    late: dict[int, Person] = {}
    for member in members:
        registries = member.model.registries
        accounts = [
            *registries.inherited_pretax_accounts.get_items(member),
            *registries.inherited_roth_accounts.get_items(member),
        ]
        accounts += [a for form in us_profile(member).ira_year.inherited.values() for a in form.accounts]
        # Those who had it before the member, when the member died too.
        left_by = [
            person
            for account in accounts
            for person in account.left_by[: account.left_by.index(member) if member in account.left_by else None]
        ]
        for person in [*left_by, *member.final_returns, getattr(member, "deceased_spouse_this_year", None)]:
            if person is not None and person not in members:
                late[person.unique_id] = person
    year = members[0].model.year
    return [
        person
        for person in in_order_of_their_forms(late.values())
        if person.is_deceased
        and person.death_period[0] == year
        and year not in us_profile(person).tax_returns
        and _has_ira_year(person)
    ]


def adjust_returns_of_ira_owners(unit: "USFilingUnit") -> None:
    """Make the year-end adjustments (:func:`post_year_end_adjustments`) on the last returns of whoever left IRAs to the
    ``unit``'s members this year, ahead of their turn."""
    from ....people.payment_unit import PaymentUnit
    from ..filing_unit import us_filing_units

    for late in _left_iras_to(unit.members):
        settled_by = getattr(late, "settled_by", None) or late
        returns = PaymentUnit.for_member(settled_by).coordinator.filing_units("US")
        if not any(late in filed.members for filed in returns):
            # Whoever settles it died too, with nobody to inherit: their estate makes the returns, each by itself.
            returns = us_filing_units([late], late.model.year, late.family)
        own = next(filed.state for filed in returns if late in filed.members)
        if _adjusted(own):
            continue
        post_year_end_adjustments(own)
        for member in own.members:
            death = us_profile(member).ira_year.at_death
            if death is not None:
                death.adjusted = True


def _adjusted(unit: "USFilingUnit") -> bool:
    """Whether the year-end adjustments were made on this return ahead of its turn (:func:`adjust_returns_of_ira_owners`)."""
    deaths = [us_profile(member).ira_year.at_death for member in unit.members]
    return any(death is not None and death.adjusted for death in deaths)


def _apply_ira_income_limits(unit: "USFilingUnit") -> bool:
    """:func:`_apply_ira_phaseouts` at the return's income as it stands: post what of the traditional contributions is not
    deductible, beyond what was posted before (``IRAYear.nondeductible``), tax the year's IRA distributions, and return the
    Roth contributions over the limit. Returns whether that added income to the return."""
    params = unit.config.tax.federal.ira_phaseouts
    forms = {member.unique_id: Form8606(member) for member in in_order_of_their_forms(unit.members)}
    contributions = {member.unique_id: _ira_contributions(member, "traditional") for member in unit.members}
    limited = {member.unique_id: ira_deduction_can_be_cut(unit, member) for member in unit.members}
    for key, form in forms.items():
        # The income that limits the deduction leaves this year's out (§219(g)(3)(A)(ii)), so it is not offset either.
        form.tax_gifts()
        if limited[key]:
            form.figure_before_the_deduction(contributions[key])
        else:
            form.figure()
    if params is None:
        for form in forms.values():
            form.finish()
            _offset_gifts(form)
        return False
    with unit.capital_losses_netted():
        base, benefits_before = _agi_before_ira_deduction(unit)
    from ..agents.traditional_ira import ira_contribution_limit

    base += _excluded_abroad(unit)
    magi = base + benefits_before
    for member in in_order_of_their_forms(unit.members):
        # The phase-out reduces the member's own limit, the age-50 catch-up included (Pub. 590-A worksheets).
        limit = ira_contribution_limit(member, member.model.year)
        contributed = contributions[member.unique_id]
        if contributed > 0:
            eligible = min(contributed, ira_compensation_limit(unit, member))
            total = _not_deductible(contributed, _ira_deduction_allowed(unit, member, eligible, limit, magi))
            more = total - forms[member.unique_id].record.nondeductible
            if more > 0:
                member.income.add(IncomeType.ORDINARY, more, source="ira_deduction", currency=US_TAX_CURRENCY)
                add_nondeductible(member, more)
    before = sum(_ira_distribution_income(member) + forms[member.unique_id].gifts_taxed for member in unit.members)
    for key, form in forms.items():
        form.figure(contributed=contributions[key] if limited[key] else None)
        form.finish()
        _offset_gifts(form)
    if not any(_ira_contributions(member, "roth") > 0 for member in unit.members):
        return False
    after = sum(_ira_distribution_income(member) + forms[member.unique_id].gifts_taxed for member in unit.members)
    base += after - before
    with unit.capital_losses_netted():
        benefits_after = unit.taxable_social_security()  # Worksheet 3
    roth_magi = base + benefits_after - _roth_ira_conversion_income(unit)  # Worksheet 2-1
    taxed = False
    for member, excess in _roth_over_the_income_limit(unit, roth_magi):
        taxed = return_excess_roth(member, excess, EXCESS_ROTH_OVER_MAGI) or taxed
    return taxed


def _offset_gifts(form: Form8606) -> None:
    """Tax what this year's IRA deduction, as the ledger has it, and those of earlier years offset of the year's qualified
    charitable distributions, and note the deduction for later ones (§408(d)(8)(A))."""
    deducted = form.record.deducted_after_70_half = ira_deducted_after_70_half(form.person)
    form.tax_gifts(deducted)


def ira_deducted_after_70_half(member: "Person") -> float:
    """The IRA deduction on ``member``'s ledger, for a year in which they attain the age of 70½."""
    return max(0.0, _ira_deducted(member)) if attained_70_half(member) else 0.0


def _roth_over_the_income_limit(unit: "USFilingUnit", magi: float) -> "list[tuple[Person, float]]":
    """The members with more in Roth IRAs this year than the return's ``magi`` allows (§408A(c)(3)), and how much more."""
    from ..agents.traditional_ira import ira_contribution_limit

    if unit.config.tax.federal.ira_phaseouts is None:
        return []
    over = []
    for member in unit.members:
        roth = _ira_contributions(member, "roth")
        if roth <= 0:
            continue
        limit = min(ira_contribution_limit(member, member.model.year), ira_compensation_limit(unit, member))
        excess = roth - _roth_limit_at(unit, limit, magi)
        if excess > 0.005:
            over.append((member, excess))
    return over


def _excluded_abroad(unit: "USFilingUnit") -> float:
    """The foreign earned income the return excludes, which the MAGIs of the IRA limits have (§219(g)(3)(A)(ii), and
    §408A(c)(3)(B)(i) through it)."""
    abroad = getattr(unit, "abroad", None)
    return 0.0 if abroad is None else max(0.0, abroad.excluded)


def _roth_limit_at(unit: "USFilingUnit", limit: float, magi: float) -> float:
    """What the income limit leaves at ``magi`` of the ``limit`` on somebody's Roth contributions (§408A(c)(3))."""
    params, status = unit.config.tax.federal.ira_phaseouts, unit.filing_status
    range_ = (
        params.separate
        if status == FilingStatus.MARRIED_FILING_SEPARATELY
        else params.roth_joint
        if status.joint_rates
        else params.roth_single
    )
    fraction = range_.fraction_allowed(magi)
    return _round_ira_limit(limit * fraction) if fraction > 0 else 0.0


def _post_ira_year(unit: "USFilingUnit", member: "Person", gross: float, target: Any = None) -> None:
    """Post on the ledgers what :func:`_apply_ira_phaseouts` makes of the year with a conversion of ``gross`` more dollars
    from ``member``'s traditional IRAs to the Roth IRA ``target``: its taxable part, what it takes off the members' IRA
    deductions, what the year's Form 8606 makes of the earlier distributions, and the net income of the Roth contributions
    that then come out. Only the ledgers change."""
    income = {person.unique_id: _ira_distribution_income(person) for person in unit.members}
    arriving: dict[int, float] = {}
    returned = 0.0
    while True:
        _post_ira_income(unit, member, gross, income, arriving)
        with unit.capital_losses_netted():
            base, _ = _agi_before_ira_deduction(unit)
            magi = base + _excluded_abroad(unit) + unit.taxable_social_security() - _roth_ira_conversion_income(unit)
        over = {person: _roth_over_the_compensation(unit, person) for person in unit.members}
        for person, excess in _roth_over_the_income_limit(unit, magi):
            over[person] = max(over[person], excess)
        more = sum(returned_roth_income(person, excess, gross, target) for person, excess in over.items()) - returned
        if more <= 0.005:
            return
        # It is in the income that sets the limits.
        returned += more
        member.income.add(IncomeType.PRETAX_DISTRIBUTION, more, source=RETURNED_INCOME_SOURCE, currency=US_TAX_CURRENCY)


def _post_ira_income(
    unit: "USFilingUnit", member: "Person", gross: float, posted: "dict[int, float]", arriving: "dict[int, float]"
) -> None:
    """The part of :func:`_post_ira_year` about traditional IRAs. By ``unique_id``, and kept up to date: ``posted`` is the
    income of the year's distributions as the ledgers have it, and ``arriving`` what the form of a late spouse adds to the
    basis in the IRAs that the survivor has from them (:attr:`Form8606.arriving`)."""
    from ..agents.traditional_ira import ira_contribution_limit

    people = []
    counted = -sum(posted.values())
    for person in in_order_of_their_forms(unit.members):
        form, more = Form8606(person), gross if person is member else 0.0
        form.arriving = arriving.get(person.unique_id, 0.0)
        form.tax_gifts()
        contributed = _ira_contributions(person, "traditional")
        range_ = _ira_deduction_range(unit, person) if contributed > 0 else None
        out = form.distributed + more
        if range_ is None:
            counted += out - form.untaxed(more=more)
        else:
            counted += out - form.untaxed_before_the_deduction(contributed, more)
        people.append((person, form, more, contributed if range_ is not None else None, out))
    with unit.capital_losses_netted():
        base, _ = _agi_before_ira_deduction(unit)
        added = sum(_ira_deducted(m) for m in unit.members) + counted
        magi = base + counted + _excluded_abroad(unit) + unit.taxable_social_security(additional_income=added)
    for person, form, more, contributed, out in people:
        form.arriving = arriving.get(person.unique_id, 0.0)
        nondeductible = None
        if contributed is not None:
            limit = ira_contribution_limit(person, person.model.year)
            eligible = min(contributed, ira_compensation_limit(unit, person))
            allowed = _ira_deduction_allowed(unit, person, eligible, limit, magi)
            nondeductible = _not_deductible(contributed, allowed)
            change = _ira_deducted(person) - allowed
            person.income.add(IncomeType.ORDINARY, change, source="ira_deduction", currency=US_TAX_CURRENCY)
        form.tax_gifts(ira_deducted_after_70_half(person), nondeductible=nondeductible)
        untaxed = form.untaxed(contributed=contributed, nondeductible=nondeductible, more=more)
        if person.is_deceased:
            survivors = [ira for ira in form.iras if not ira.left_to_heir]
            for ira_owner in {ira.person for ira in survivors}:
                share = form.record.at_death.share_of(survivors)
                arriving[ira_owner.unique_id] = form.leaves(untaxed, nondeductible) * share
        income = out - untaxed
        source = "roth_conversion" if more > 0 else "ira"
        change = income - posted[person.unique_id]
        person.income.add(IncomeType.PRETAX_DISTRIBUTION, change, source=source, currency=US_TAX_CURRENCY)
        posted[person.unique_id] = income


def _ira_distribution_income(member: "Person") -> float:
    """The taxable part of the year's distributions and conversions from ``member``'s traditional IRAs, in dollars, without
    the gifts to charities."""
    return sum(d.income for d in us_profile(member).ira_year.distributions)


def _roth_ira_conversion_income(unit: "USFilingUnit") -> float:
    """The year's income from conversions to a Roth IRA on the return (taxable ``roth_conversion`` distributions not
    made inside a 401(k))."""
    from ..agents.job401k import Job401kAccount

    return sum(
        e.amount
        for m in unit.members
        for e in m.income.legacy_entries()
        if e.income_type == IncomeType.PRETAX_DISTRIBUTION
        and e.source == "roth_conversion"
        and not isinstance(e.origin, Job401kAccount)
    )


def _student_loan_deduction(unit: "USFilingUnit", *, losses_netted: bool = False) -> None:
    """§221: student loan interest paid, at most the cap per return, phased out by MAGI; not allowed on a
    separate return. The MAGI (Form 1040 instructions, Student Loan Interest Deduction Worksheet; §221(b)(2)(C)) is
    the AGI before this deduction, with the taxable Social Security of the return (whose worksheet leaves this
    deduction out), plus the foreign earned income excluded. ``losses_netted``: the ledgers already hold the return's
    netted capital losses."""
    if unit.filing_status == FilingStatus.MARRIED_FILING_SEPARATELY:
        return
    from ..person_rules import student_loan_interest

    to_come = unit.year_over_months if unit.looks_ahead else 1.0
    interest = {m.unique_id: student_loan_interest(m) * to_come for m in unit.members}
    total = sum(interest.values())
    if total <= 0:
        return
    cap = unit.config.debt.student_loan.interest_deduction_limit
    deduction = min(total, cap)
    params = unit.config.tax.federal.student_loan_phaseout
    if params is not None:
        range_ = params.joint if unit.filing_status == FilingStatus.MARRIED_FILING_JOINTLY else params.single
        with nullcontext() if losses_netted else unit.capital_losses_netted():
            recorded = sum(ledger_taxable_social_security(m.income) for m in unit.members)
            magi = unit.agi() - recorded + unit.taxable_social_security()
        abroad = getattr(unit, "abroad", None)
        if abroad is not None and abroad.excluded > 0:
            magi += abroad.excluded
        # Student Loan Interest Deduction Worksheet (Form 1040 instructions): the reduction fraction is
        # rounded to at least three places (three here).
        reduced = round(1.0 - range_.fraction_allowed(magi), 3)
        deduction -= deduction * reduced
    if deduction <= 0:
        return
    for member in unit.members:
        share = deduction * interest[member.unique_id] / total
        if share > 0:
            member.income.add(
                IncomeType.ORDINARY, -share, source=STUDENT_LOAN_INTEREST_SOURCE, currency=US_TAX_CURRENCY
            )


def _post_self_employment_deductions(unit: "USFilingUnit") -> None:
    """Post each member's deduction for half the self-employment tax on the profit in their ledger, less what the ledger
    already has of it."""
    config = unit.config
    base = config.tax.fica.social_security_max_income
    for member, profit in zip(unit.members, se_profits(unit), strict=True):
        if profit > 0:
            se = self_employment_tax(profit, min(max(0.0, ledger_fica_wages(member.income)), base), config)
            posted = -sum(e.amount for e in member.income.legacy_entries() if e.source == SE_DEDUCTION_SOURCE)
            if se.deduction != posted:
                member.income.add(
                    IncomeType.ORDINARY, posted - se.deduction, source=SE_DEDUCTION_SOURCE, currency=US_TAX_CURRENCY
                )


def _post_taxable_care_benefits(unit: "USFilingUnit") -> None:
    """Dependent care benefits over the exclusion (Form 2441, Part III)."""
    benefits = sum(m.income.memos.get("dependent_care_benefits", 0.0) for m in unit.members)
    if benefits <= 0:
        return
    earned = [ledger_wages(m.income) + ledger_self_employment_income(m.income) for m in unit.members]
    excluded = excluded_dependent_care_benefits(
        benefits, care_expenses(unit), earned, unit.filing_status, unit.config.tax.federal.dependent_care
    )
    taxable = benefits - excluded
    if taxable > 0:
        # Form 2441 line 26 -> Form 1040 line 1e: wages for income tax (FICA was already withheld
        # only on the excluded part's complement, which the model does not track).
        unit.members[0].income.add(
            IncomeType.WAGES, taxable, 0.0, source=TAXABLE_CARE_BENEFITS_SOURCE, currency=US_TAX_CURRENCY
        )


def post_year_end_adjustments(unit: "USFilingUnit") -> None:
    """Post the year's settlement-time adjustments to the members' ledgers before the waterfall
    (:func:`_post_adjustments`). A conversion to the top of a bracket has them posted as they are without it
    (:func:`return_with_conversion` figures them with it); the settlement then posts them again.

    The last return of somebody who left IRAs to a member of this one is adjusted first: the basis in them, and what comes
    out of them, depend on it.
    """
    if _adjusted(unit):
        return
    adjust_returns_of_ira_owners(unit)
    _post_adjustments(unit, _apply_ira_phaseouts)


def _post_adjustments(unit: "USFilingUnit", settle_iras: "Callable[[USFilingUnit], None]") -> None:
    """Every adjustment of the year end, in the order of the forms: half of SE tax (Schedule 1 line 15), taxable
    dependent care benefits (line 1e), the Form 8814 inclusion, the net operating loss deduction (Schedule 1 line 8a,
    figured again with every later tax computation), the IRA deduction and Roth phase-outs (MAGI before the student loan
    deduction), then the student loan interest deduction (MAGI after the IRA deduction).

    ``settle_iras`` does what the year end does about the IRAs, :func:`_apply_ira_phaseouts`, or figures it for a conversion
    that is being sized (:func:`return_with_conversion`). It sees to what it posted before; what the other steps posted
    before is taken off first, so a step added here counts once, and counts in a conversion's size."""
    for member in unit.members:
        record = us_profile(member)
        if record.year_end_adjustments:
            posted = {id(entry) for entry in record.year_end_adjustments}
            member.income.entries[:] = [entry for entry in member.income.entries if id(entry) not in posted]
            member.income.touch()
        record.year_end_adjustments = []

    def post(step: "Callable[[USFilingUnit], None]") -> None:
        before = [len(member.income.entries) for member in unit.members]
        step(unit)
        for member, count in zip(unit.members, before, strict=True):
            us_profile(member).year_end_adjustments += member.income.entries[count:]

    post(_post_self_employment_deductions)
    post(_post_taxable_care_benefits)
    post(_post_form_8814)
    unit.post_net_operating_loss()
    settle_iras(unit)
    post(_student_loan_deduction)


def return_with_conversion(
    unit: "USFilingUnit", member: "Person", gross: float, plan: Any = None, target: Any = None
) -> "TaxesDue":
    """The return as the year end will figure it on the income so far when ``member`` converts ``gross`` more dollars from
    their traditional IRAs to the Roth IRA ``target`` (None: a new one), or in a 401(k) ``plan``: with every
    adjustment of the year end (:func:`_post_adjustments`) and the year's capital losses netted. Nothing changes."""
    records = [us_profile(person) for person in unit.members]
    posted = [record.year_end_adjustments for record in records]
    try:
        with preserved_income(unit.members):
            from_iras = gross
            if plan is not None:
                from_iras = 0.0
                amount = from_dollars(plan.model, gross, plan.currency)
                member.income.add(IncomeType.PRETAX_DISTRIBUTION, amount, source="roth_conversion", origin=plan)
            _post_adjustments(unit, lambda unit: _post_ira_year(unit, member, from_iras, target))
            with unit.capital_losses_netted():
                return unit.get_income_taxes_due()
    finally:
        for record, entries in zip(records, posted, strict=True):
            record.year_end_adjustments = entries


def post_projected_deductions(unit: "USFilingUnit") -> None:
    """Post the deductions from the income of a projected year (:meth:`USFilingUnit._projected_year
    <life_model.countries.us.filing_unit.USFilingUnit._projected_year>`) that :func:`post_year_end_adjustments` figures at
    the year end and that move no money: half the self-employment tax and student loan interest."""
    _post_self_employment_deductions(unit)
    _student_loan_deduction(unit)


class _ProjectedIRAYear:
    """The year's distributions and conversions from ``member``'s traditional IRAs on the ledgers of a projected year, where
    their income stands for the whole year's (:attr:`USFilingUnit.year_over_months
    <life_model.countries.us.filing_unit.USFilingUnit.year_over_months>`), taxed as the year end will
    (:func:`_apply_ira_income_limits`). Only the ledger changes."""

    def __init__(self, unit: "USFilingUnit", member: "Person", to_come: "dict[int, float]"):
        self.member = member
        self.form = Form8606(member)
        self.to_come = to_come.get(member.unique_id, 0.0)
        contributed = _ira_contributions(member, "traditional") + self.to_come
        self.contributed = min(contributed, ira_compensation_limit(unit, member))
        self.limited = self.contributed > 0 and _ira_deduction_range(unit, member) is not None
        self.distributed = self.form.distributed * unit.year_over_months
        self.more = self.distributed - self.form.distributed
        #: Their income as the ledger has it.
        self.income = _ira_distribution_income(member) * unit.year_over_months

    def tax_before_the_deduction(self) -> None:
        """With all the year's contributions as basis, for the income that limits their deduction."""
        if self.limited:
            self._post(self.form.untaxed_before_the_deduction(self.contributed, self.more, self.to_come))
        else:
            self._post(self.form.untaxed(more=self.more, to_come=self.to_come))

    def tax(self, nondeductible: float) -> None:
        """With the ``nondeductible`` part of the contributions as basis."""
        if self.limited:
            self._post(
                self.form.untaxed(
                    contributed=self.contributed, nondeductible=nondeductible, more=self.more, to_come=self.to_come
                )
            )

    def _post(self, untaxed: float) -> None:
        change = self.distributed - untaxed - self.income
        if abs(change) >= 0.005 and not self.member.is_deceased:
            self.member.income.add(IncomeType.PRETAX_DISTRIBUTION, change, source="ira", currency=US_TAX_CURRENCY)
            self.income += change


def refigure_income_limited_deductions(
    unit: "USFilingUnit", *, settled: bool, ira_to_come: "dict[int, float] | None" = None
) -> None:
    """Figure again, on the members' ledgers as they stand, the deductions the return's income limits: the IRA deduction
    and, on ledgers with the year-end adjustments (``settled``), half the self-employment tax, the net operating loss and
    student loan interest.

    For ledgers that stand for another income than the return's (a full year's, :meth:`USFilingUnit.annual_agi
    <life_model.countries.us.filing_unit.USFilingUnit.annual_agi>`) and are put back afterwards. Only the ledgers change:
    no contribution is returned and no basis recorded, as :func:`post_year_end_adjustments` did on the return.
    ``ira_to_come``, for a projected year, is what the ledgers deduct for traditional IRA contributions that the rest of
    the year will bring, by ``unique_id``: the limits apply to them with those made, and the year's Form 8606 has what they
    leave in the basis of its distributions."""
    if settled:
        _post_self_employment_deductions(unit)
        for member in unit.members:
            interest = sum(e.amount for e in member.income.legacy_entries() if e.source == STUDENT_LOAN_INTEREST_SOURCE)
            if interest:
                member.income.add(
                    IncomeType.ORDINARY, -interest, source=STUDENT_LOAN_INTEREST_SOURCE, currency=US_TAX_CURRENCY
                )
        unit.post_net_operating_loss()
    if unit.config.tax.federal.ira_phaseouts is not None:
        from ..agents.traditional_ira import ira_contribution_limit

        members = in_order_of_their_forms(unit.members)
        projected = [_ProjectedIRAYear(unit, m, ira_to_come) for m in members] if ira_to_come is not None else []
        for member in members:
            Form8606(member).tax_gifts()
        for year in projected:
            year.tax_before_the_deduction()
        magi = sum(_agi_before_ira_deduction(unit))
        abroad = getattr(unit, "abroad", None)
        if abroad is not None:
            magi += abroad.excluded
        nondeductible = {}
        for member in members:
            contributed = _ira_contributions(member, "traditional") + (ira_to_come or {}).get(member.unique_id, 0.0)
            if contributed <= 0:
                continue
            limit = ira_contribution_limit(member, member.model.year)
            contributed = min(contributed, ira_compensation_limit(unit, member))
            allowed = _ira_deduction_allowed(unit, member, contributed, limit, magi)
            nondeductible[member.unique_id] = _not_deductible(contributed, allowed)
            change = _ira_deducted(member) - allowed
            if change:
                member.income.add(IncomeType.ORDINARY, change, source="ira_deduction", currency=US_TAX_CURRENCY)
        for year in projected:
            year.tax(nondeductible.get(year.member.unique_id, 0.0))
        for member in members:
            to_come = (ira_to_come or {}).get(member.unique_id, 0.0)
            Form8606(member).tax_gifts(
                ira_deducted_after_70_half(member), nondeductible=nondeductible.get(member.unique_id), to_come=to_come
            )
    if settled:
        _student_loan_deduction(unit, losses_netted=True)


# --------------------------------------------------------------------------------------------------
# After the return is settled
# --------------------------------------------------------------------------------------------------


def _new_net_operating_loss(
    unit: "USFilingUnit", taxes: "TaxesDue", business: float, business_deductions: float = 0.0
) -> float:
    """The net operating loss of the return's year (Form 172 Part I), from its ``business`` income less the
    ``business_deductions`` among its itemized ones. Net capital losses are left out: they have their own
    carryforward."""
    business -= business_deductions
    if business >= 0:
        return 0.0
    nonbusiness = 0.0
    adjustments = 0.0
    for member in unit.members:
        for entry in member.income.legacy_entries():
            if entry.income_type in _BUSINESS_TYPES or entry.income_type is IncomeType.TAX_EXEMPT_INTEREST:
                continue
            if entry.source in (SE_DEDUCTION_SOURCE, NET_OPERATING_LOSS_SOURCE, "capital_loss_deduction"):
                continue
            if entry.income_type is IncomeType.ORDINARY and entry.amount < 0:
                adjustments -= entry.amount
            else:
                nonbusiness += entry.amount
    personal = adjustments + taxes.deductions - taxes.qbi_deduction - business_deductions
    return net_operating_loss(business, nonbusiness, personal)


def _business_income(member: "Person") -> float:
    """The member's wages and business profits and losses, less the deductible half of self-employment tax."""
    return sum(
        e.amount
        for e in member.income.legacy_entries()
        if e.income_type in _BUSINESS_TYPES or e.source == SE_DEDUCTION_SOURCE
    )


def _carry_business_losses(unit: "USFilingUnit", taxes: "TaxesDue") -> None:
    """Carry the return's business losses to the next year, each spouse their own part (a loss ends with its owner):
    the net operating losses the year did not deduct, with its new one, and the qualified business loss. An itemized
    deduction for an annuity's unrecovered basis counts as a business's (IRC §72(b)(3)(C)): an heir carries what is over
    the year's income, and the annuitant's own ends with them."""
    from ..person_rules import unrecovered_annuity_basis

    business = {m.unique_id: _business_income(m) for m in unit.members}
    annuities = {m.unique_id: unrecovered_annuity_basis(m) if taxes.itemize else 0.0 for m in unit.members}
    new = _new_net_operating_loss(unit, taxes, sum(business.values()), sum(annuities.values()))
    losses = {key: max(0.0, annuities[key] - amount) for key, amount in business.items()}
    total = sum(losses.values())
    for member in unit.members:
        record = us_profile(member)
        deducted = -sum(e.amount for e in member.income.legacy_entries() if e.source == NET_OPERATING_LOSS_SOURCE)
        record.net_operating_loss_carryforward = max(0.0, record.net_operating_loss_carryforward - deducted)
        if new > 0:
            record.net_operating_loss_carryforward += new * losses[member.unique_id] / total

    if unit.config.tax.federal.qbi is None or taxes.qbi_detail is None:
        return
    carried = max(0.0, -taxes.qbi_detail.qbi)
    parts = {
        m.unique_id: us_profile(m).qbi_loss_carryforward + max(0.0, -ledger_self_employment_income(m.income))
        for m in unit.members
    }
    total = sum(parts.values())
    for member in unit.members:
        us_profile(member).qbi_loss_carryforward = carried * parts[member.unique_id] / total if total > 0 else 0.0


def _carry_minimum_tax_credit(unit: "USFilingUnit", taxes: "TaxesDue") -> None:
    """Carry the return's minimum tax credit to the next year, each spouse their own part (a credit ends with its owner).

    The credit is for the minimum tax "imposed" on the taxpayer in earlier years (IRC §53(b)(1)), and a surviving spouse
    has none for the tax of the spouse who died (Vichich v. Commissioner, 146 T.C. 163 (2016)). No rule says how to divide
    the credit of a joint return: the year's new credit goes by each spouse's own incentive stock option spread, the item
    that makes it, and what the return used comes off each spouse's part alike."""
    used = taxes.credits_nonrefundable.get("minimum_tax_credit", 0.0)
    carried = sum(amt_credit_carryforward(m) for m in unit.members)
    spreads = {m.unique_id: max(0.0, m.income.memos.get("iso_spread", 0.0)) for m in unit.members}
    total = sum(spreads.values())
    for member in unit.members:
        own = amt_credit_carryforward(member)
        left = max(0.0, own - used * (own / carried)) if carried > 0 else 0.0
        new = taxes.amt_credit_generated * (spreads[member.unique_id] / total) if total > 0 else 0.0
        us_profile(member).amt_credit_carryforward = left + new


def record_year_end(unit: "USFilingUnit", taxes: "TaxesDue", agi: float) -> None:
    """Carry the year's results forward: the business losses, the minimum tax credit, charitable carryovers, the AOTC
    years claimed per student and each member's retirement distributions (for later saver's credits)."""
    from .deductions import settle_charitable_carryforwards

    _carry_business_losses(unit, taxes)
    year = unit.members[0].model.year
    _carry_minimum_tax_credit(unit, taxes)

    charity = taxes.charitable
    if charity is not None:
        settle_charitable_carryforwards(unit.members, agi, year, unit.config, floor_disallowed=charity.floor_cash)
        settle_property_carryforwards(
            unit.members, charity.property_allowed, year, unit.config, floor_disallowed=charity.floor_property
        )
    else:
        settle_charitable_carryforwards(unit.members, agi, year, unit.config)

    education = taxes.credit_details.get("education_credits", {})
    edu = unit.config.tax.federal.credits.education
    if edu is not None and education.get("american_opportunity", 0.0) > 0:
        for child in _children(unit):
            if _is_student(child) and student_record(child).aotc_years_claimed < edu.aotc_max_years:
                expenses = getattr(child, "education_expenses_this_year", 0.0) - getattr(
                    child, "education_paid_by_529", 0.0
                )
                if expenses > 0:
                    student_record(child).aotc_years_claimed += 1

    for member in unit.members:
        history = _distribution_history(member)
        history[year] = retirement_distributions(member)
        for old in [y for y in history if y < year - 2]:
            del history[old]
