# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. rules about one person and one household: return helpers, the waterfall's U.S. draws and successors.

Each function takes the person (or payment unit, or family) it is about. The U.S. alias table
(:mod:`life_model.countries.us.aliases`) installs them on ``Person``, ``Family`` and ``PaymentUnit`` under their
legacy names (``person.itemized_deductions(...)``, ``person.withdraw_from_pretax_401ks(...)``,
``family.filing_status``, ...); U.S. code calls them here.

* **Return helpers** (Schedule A and the standard deduction for one person's share of a return): charity, medical
  expenses above the AGI floor, SALT, mortgage interest (:func:`qualified_residence_interest`, IRC §163(h)(3)) and
  mortgage insurance, the itemized and federal deductions and the person's AGI.
* **Contribution room**: the 401(k) elective-deferral room shared across plans (IRC §402(g)) and the year's IRA
  contributions.
* **The waterfall's U.S. draws**: the named draws from 401(k) buckets, IRAs and HSAs, the pre-tax sources the
  return sizes a draw with (:func:`_pretax_draw_sources`) and the early-withdrawal penalty (IRC §72(t)).
* **HSA medical reimbursement** (:func:`reimburse_medical`, the U.S. health system's ``reimburse_medical``): this
  year's medical costs paid tax-free from HSAs before the waterfall draws anything.
* **Inherited accounts** (:func:`inherit_deferred`, the U.S. tax system's ``inherit_deferred``): a 401(k), an IRA or an
  HSA passing to someone other than the spouse: the rest of the year's required minimum to the heir, the pre-tax and
  after-tax money under ``estate.inherited_pretax_mode`` (the SECURE Act ten-year account or a lump sum), the Roth money
  into an inherited Roth account, and an HSA's value into the heir's income and bank.
* **The retirement-age event** (:func:`retirement_event_age`, ``Country.retirement_event_age``): the federal
  retirement age, 59.5.
"""

from typing import TYPE_CHECKING, Any, NamedTuple

from ...ledger import FlowKind
from ...tax.income import IncomeType
from ...tax_system import EXEMPT
from .accounts import US_401K, died_with_minimums_due, federal_retirement_age
from .income_rules import (
    OTHER_UNTAXED_DISTRIBUTIONS,
    US_TAX_CURRENCY,
    ledger_fica_wages,
    ledger_ordinary_taxable,
    ledger_preferential_income,
)
from .ira_year import contributed_iras, own_iras
from .profile import us_profile, us_record
from .tax.deductions import (
    booked_in_dollars,
    deductible_charity,
    deductible_insurance_premiums,
    deductible_mortgage_insurance,
    in_dollars,
    salt_cap,
    senior_deduction,
)
from .tax.federal import FilingStatus, get_federal_standard_deduction

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ...death import PaidThrough, PaidWhileOwned
    from ...debt.base import Debt
    from ...debt.lien import HomeLien
    from ...housing.home import Home
    from ...people.family import Family
    from ...people.payment_unit import PaymentUnit
    from ...people.person import Person
    from .tax.tax import TaxesDue


def charitable_deductions(person: "Person") -> float:
    """Calculate total charitable deductions for the year, in dollars

    Includes:
    - Direct donations (deductible at time of donation)
    - DAF contributions (deductible at time of contribution, not distribution)

    - What of the gifts straight from an IRA the return does not leave out of the income

    Each is converted from the currency it was given in at the year's average rate.
    """
    from .ira_year import gifts_to_deduct

    model = person.model
    # Sum deductions from direct donations
    donation_deductions = sum(
        in_dollars(model, d.get_tax_deduction_amount(), getattr(d, "cash_currency", None)) for d in person.donations
    )

    # Sum deductions from DAF contributions (tracked in stat_contributions_this_year)
    # DAF contributions are deductible when contributed, not when distributed
    daf_contribution_deductions = sum(
        booked_in_dollars(model, daf.stat_contributions_this_year, getattr(daf, "contributions_by_currency", None))
        for daf in person.donor_advised_funds
    )

    total = donation_deductions + daf_contribution_deductions
    from_iras = gifts_to_deduct(person)
    return total + from_iras if from_iras else total


def unreimbursed_medical_expenses(
    person: "Person", year_over_months: float = 1.0, *, looks_ahead: bool = False
) -> float:
    """This year's unreimbursed medical spend from the healthcare agents, in dollars.

    Sums the ``stat_medical_costs`` stamped in ``pre_step`` by the person's opt-in healthcare
    agents: age-curve costs (MedicalCosts), Medicare premiums (deductible per IRS Pub. 502),
    and net-of-insurance long-term-care costs, plus long-term care insurance premiums up to the
    §213(d)(10) age limit. With more than one currency in the model the stat is in the reporting currency, so each
    agent's costs are converted from the currencies they were booked in (``costs_by_currency``) at the year's average
    rate.

    For somebody who died this year: what they paid before the death, and the medical costs their estate pays
    (:func:`medical_costs_paid_by_estate`).

    ``year_over_months`` multiplies what is paid month by month: the agents' costs, less what an HSA reimbursed. When it
    ``looks_ahead`` to months to come, costs that need not go on count once: those of long-term care, whose end is not
    known and whose insurance pays at the year end, and medical costs that a health policy caps for the year.
    """
    model = person.model

    def paid(agents) -> float:
        return sum(
            booked_in_dollars(model, agent.stat_medical_costs, getattr(agent, "costs_by_currency", None))
            for agent in agents
        )

    # Costs reimbursed tax-free from an HSA can't also be deducted (IRC §213 / §223(f)(1)).
    record = us_record(person)
    costs = paid([*person.medical_costs, *person.medicare, *person.long_term_care])
    costs -= 0.0 if record is None else record.hsa_medical_reimbursed
    monthly = costs * year_over_months
    if looks_ahead:
        once = paid([*person.long_term_care, *(a for a in person.medical_costs if a.health_coverage() is not None)])
        monthly = costs + max(0.0, costs - once) * (year_over_months - 1)
    return max(0.0, monthly + deductible_insurance_premiums(person) + medical_costs_paid_by_estate(person))


def medical_costs_paid_by_estate(person: "Person") -> float:
    """The final medical costs a decedent's estate pays, in dollars: treated as paid by the decedent when incurred, for
    those paid within a year of the death (IRC §213(c)(1)). None of them for an estate that owes estate tax: it deducts
    them there (§2053), and they cannot be deducted twice (§213(c)(2)). A funeral is no medical cost."""
    if not person.is_deceased:
        return 0.0
    record = us_record(person)
    if record is not None and record.estate_tax_due:
        return 0.0
    return sum(in_dollars(person.model, *medical.final_cost) for medical in person.medical_costs)


def reimburse_medical_from_hsas(person: "Person", amount: float) -> float:
    """Reimburse up to ``amount`` of this year's medical costs tax-free from HSAs into the bank.

    Limited to the year's not-yet-reimbursed medical costs. Returns the amount reimbursed.
    """
    amount = min(amount, unreimbursed_medical_expenses(person))
    if amount <= 0:
        return 0.0
    withdrawn = person._draw_to_bank(
        [(hsa, hsa.withdraw_medical) for hsa in person.hsas],
        amount,
        FlowKind.WITHDRAWAL,
        "qualified medical reimbursement (tax-free)",
    )
    us_profile(person).hsa_medical_reimbursed += withdrawn
    return withdrawn


def medical_expense_deduction_with(person: "Person", additional_income: float = 0.0) -> float:
    """Itemizable unreimbursed medical on this person's own return: the excess over the AGI floor
    (:func:`deductible_medical`). A joint return has one floor for both spouses
    (``USFilingUnit.medical_deduction``).

    Args:
        additional_income: Prospective income not yet in the ledger (e.g. a 401k withdrawal
            being sized), which is part of the AGI the floor is measured on.
    """
    return deductible_medical([person], agi(person, additional_income))


def deductible_medical(
    members: "Sequence[Person]", agi: float, year_over_months: float = 1.0, *, looks_ahead: bool = False
) -> float:
    """The medical costs of a return's ``members`` above the floor, a percentage of the return's ``agi``
    (IRC §213(a), Schedule A lines 1 to 4). AGI comes before the itemized deductions, so this is not circular.
    ``year_over_months`` and ``looks_ahead``: see :func:`unreimbursed_medical_expenses`."""
    medical = sum(unreimbursed_medical_expenses(m, year_over_months, looks_ahead=looks_ahead) for m in members)
    if medical <= 0:
        return 0.0
    floor_pct = members[0].model.config.healthcare.medical_deduction_agi_floor
    return max(0.0, medical - max(0.0, agi) * floor_pct / 100)


def medical_expense_deduction(person: "Person") -> float:
    """Itemizable unreimbursed medical with no prospective income (see the ``_with`` method)."""
    return medical_expense_deduction_with(person, 0.0)


def salt_paid(person: "Person", state_income_tax_paid: float = 0.0) -> float:
    """State and local taxes paid this year before the cap: property tax on the person's homes
    (:func:`_property_tax_in_dollars`) plus ``state_income_tax_paid``."""
    return state_income_tax_paid + sum(_property_tax_in_dollars(home, person) for home in _homes(person))


def _joint_decedent(person: "Person") -> "Person | None":
    """The spouse who died this year and is on a joint return with ``person``."""
    if person.spouse is not None or us_profile(person).filing_status != FilingStatus.MARRIED_FILING_JOINTLY:
        return None
    return getattr(person, "deceased_spouse_this_year", None)


def _left_this_year(person: "Person") -> "list[PaidWhileOwned]":
    """What left ``person`` this year and is still on their return: the homes they sold, and what passed on at their death
    when their last return is their own. On a joint return with the survivor, the survivor's figures for what passed on
    are the whole year's."""
    survivor = person.spouse
    if not person.is_deceased or (survivor is not None and _joint_decedent(survivor) is person):
        return [person.paid_on_sold_homes]
    return [person.paid_on_sold_homes, person.paid_in_last_year]


def _homes(person: "Person") -> "list[Home]":
    """The homes whose costs this year are on ``person``'s return."""
    return [*person.homes, *(home for left in _left_this_year(person) for home in left.homes)]


def _paid_by_others(person: "Person", item: "Home | Debt") -> "PaidThrough | None":
    """How far the year's payments on ``item`` had come when ``person`` took it over from somebody who died this year:
    the part on another return (IRC §§163(a), 164(a) and 691(b): whoever pays, deducts). None when all of the year is on
    this return."""
    partner = _joint_decedent(person)
    return next((paid for paid in reversed(item.paid_through) if paid.owner is not partner), None)


def _property_tax_in_dollars(home: "Home", person: "Person") -> float:
    """``home``'s property tax for the year on the return of ``person`` in dollars: a home in another currency has it
    converted at the year's average rate (the rate the qualified residence interest converts a debt's interest at).
    Somebody who sold the home or died has what they paid before it, and whoever bought or took it over the rest: each
    has the tax of the months they owned it (IRC §164(d))."""
    tax = home.property_tax_paid_this_year if person.is_deceased else home.property_tax_while_owned
    before = _paid_by_others(person, home)
    if before is not None:
        tax -= before.amount
    currency = getattr(home, "currency", US_TAX_CURRENCY)
    if currency == US_TAX_CURRENCY:
        return tax
    model = home.model
    return tax * model.fx.annual_average(currency, US_TAX_CURRENCY, model.year)


def unrecovered_annuity_basis(person: "Person") -> float:
    """The year's deduction for an annuity or pension whose payments ended with a life before they returned the after-tax
    money paid for it (IRC §72(b)(3); Schedule A line 16, not a miscellaneous deduction, §67(b)(10))."""
    record = us_record(person)
    return 0.0 if record is None else record.unrecovered_annuity_basis.get(person.model.year, 0.0)


def itemized_deductions(
    person: "Person",
    state_income_tax_paid: float = 0.0,
    additional_income: float = 0.0,
    *,
    include_charitable: bool = True,
    include_salt: bool = True,
    include_medical: bool = True,
    include_mortgage: bool = True,
) -> float:
    """Calculate total itemized deductions.

    Includes:

    - Charitable contributions
    - Mortgage interest (capped to the first $750k of acquisition debt, TCJA) and, from 2026, mortgage insurance premiums
    - State and local taxes: property tax (in dollars) plus ``state_income_tax_paid``, capped at the SALT
      limit. ``state_income_tax_paid`` defaults to 0 (property tax only) for callers that do
      not thread state income tax.
    - The after-tax money an annuity or pension had not paid back when it ended with a life
      (:func:`unrecovered_annuity_basis`)
    - Unreimbursed medical expenses above the 7.5%-of-AGI floor;
      ``additional_income`` (a prospective 401k withdrawal being sized) raises that floor so
      sized taxes equal settled taxes.

    ``include_charitable=False`` leaves charity out so a return can add it back capped at its AGI
    limit (see :mod:`life_model.countries.us.tax.deductions`); ``include_salt=False`` leaves SALT out so a joint
    return can cap the members' combined SALT once (the cap is per return, not per person), and
    ``include_medical=False`` leaves medical out so it can apply one floor, on the return's AGI;
    ``include_mortgage=False`` leaves mortgage interest and insurance out so it can apply one debt limit
    (:func:`residence_interest`) and one phase-out.
    """
    itemized = charitable_deductions(person) if include_charitable else 0.0
    if include_medical:
        itemized += medical_expense_deduction_with(person, additional_income)

    # Mortgage (and home-improvement HELOC) interest actually paid this year, within the
    # acquisition-debt limits (IRC §163(h)(3); a separate return gets half of the limits).
    if include_mortgage:
        itemized += qualified_residence_interest(person)
        itemized += mortgage_insurance_deduction(person, additional_income=additional_income)
    itemized += unrecovered_annuity_basis(person)
    paid = salt_paid(person, state_income_tax_paid)

    if include_salt:
        # SALT deduction (property tax + state income tax) is capped (the year's cap and phase-down).
        cap = salt_cap(us_profile(person).filing_status, agi(person, additional_income), person.model.year_config)
        itemized += min(paid, cap)

    return itemized


def itemized_deduction_components(
    person: "Person", state_income_tax_paid: float = 0.0, additional_income: float = 0.0
) -> dict[str, float]:
    """The non-charity parts of :func:`itemized_deductions` by line, for the tax return record:
    ``mortgage_interest`` (limited to the acquisition-debt cap), ``mortgage_insurance`` (after its phase-out),
    ``salt`` (after the cap), ``medical`` (above the floor on the person's own AGI) and ``unrecovered_annuity_basis``.
    Charity is added per return (it is capped at the return's AGI)."""
    mortgage_interest = qualified_residence_interest(person)
    cap = salt_cap(us_profile(person).filing_status, agi(person, additional_income), person.model.year_config)
    return {
        "mortgage_interest": mortgage_interest,
        "mortgage_insurance": mortgage_insurance_deduction(person, additional_income=additional_income),
        "salt": min(salt_paid(person, state_income_tax_paid), cap),
        "medical": medical_expense_deduction_with(person, additional_income),
        "unrecovered_annuity_basis": unrecovered_annuity_basis(person),
    }


def total_itemized_deductions_with(person: "Person", additional_income: float = 0.0) -> float:
    """Total itemized deductions with ``additional_income`` raising the medical floor.

    Property-only SALT (no state income tax threaded); see ``itemized_deductions``.
    """
    return itemized_deductions(person, additional_income=additional_income)


def total_itemized_deductions(person: "Person") -> float:
    """Itemized deductions with no prospective income and property-only SALT."""
    return itemized_deductions(person)


def federal_deductions_with_state_tax(
    person: "Person", state_income_tax_paid: float, additional_income: float = 0.0
) -> float:
    """Greater of the standard deduction or itemized deductions including state income tax in SALT.

    ``additional_income`` (a prospective 401k withdrawal being sized) raises the medical-expense
    floor so sized taxes equal settled taxes.
    """
    income = agi(person, additional_income)
    itemized = itemized_deductions(person, state_income_tax_paid, additional_income, include_charitable=False)
    itemized += deductible_charity([person], income, person.model.year_config)
    senior = senior_deduction(
        [person], us_profile(person).filing_status, income, person.model.year, person.model.year_config
    )
    return max(standard_deduction(person), itemized) + senior


def agi(person: "Person", additional_income: float = 0.0) -> float:
    """Adjusted gross income on this person's own return (ordinary income is already net of
    above-the-line deductions), with an optional prospective ordinary amount."""
    return max(taxable_income(person) + preferential_income(person) + additional_income, 0.0)


def get_income_taxes_due(person: "Person", additional_income: float = 0) -> "TaxesDue":
    """Income taxes due this year on this person's own return, at their filing status.

    A thin view over the one tax path: it is the U.S. filing unit's ``get_income_taxes_due`` for a one-person payment
    unit (state pack, SALT, Child Tax Credit, Social Security provisional income, early-withdrawal penalties), so it
    can never disagree with settlement for a one-person unit. FICA is on the person's own wages;
    ``additional_income`` (e.g. a prospective pre-tax 401k withdrawal) is ordinary income but not FICA wages. A married
    person's joint liability comes from their actual unit, ``PaymentUnit.for_member(person)``.
    """
    from ...people.payment_unit import PaymentUnit

    return PaymentUnit([person]).coordinator.filing_unit("US").state.get_income_taxes_due(additional_income)


def federal_deductions(person: "Person") -> float:
    """Get federal deductions - use greater of standard or itemized (property-only SALT)"""
    return federal_deductions_with_state_tax(person, 0.0)


def standard_deduction(person: "Person") -> float:
    """This year's standard deduction for the person's filing status.

    Zero for a separate filer whose spouse itemizes: if one spouse itemizes on a separate
    return, the other must too (IRC §63(c)(6)(A)).
    """
    if us_profile(person).filing_status == FilingStatus.MARRIED_FILING_SEPARATELY and _spouse_itemizes_separately(
        person
    ):
        return 0.0
    return get_federal_standard_deduction(us_profile(person).filing_status, person.model.year_config)


def _spouse_itemizes_separately(person: "Person") -> bool:
    """Whether this person's living spouse files separately and itemizes (property-only SALT)."""
    spouse = person.spouse
    if (
        spouse is None
        or spouse.is_deceased
        or us_profile(spouse).filing_status != FilingStatus.MARRIED_FILING_SEPARATELY
    ):
        return False
    own_standard = get_federal_standard_deduction(us_profile(spouse).filing_status, spouse.model.year_config)
    return total_itemized_deductions(spouse) > own_standard


def student_loan_interest(person: "Person") -> float:
    """The student loan interest ``person`` paid this year on loans they took out themselves (IRC §221(d)(1)): the
    deduction is for somebody with a legal obligation to pay it (26 CFR §1.221-1(b)(1)), which an inheritor who goes on
    paying the loan does not have. Somebody who died has what they paid before the death."""
    loans = [*person.student_loans, *person.paid_in_last_year.student_loans]
    return sum(loan.interest_paid_this_year for loan in loans if loan.borrower is person)


def remaining_401k_elective_room(person: "Person") -> float:
    """Remaining 402(g) elective-deferral room this year, aggregated across all jobs (the 401(k) kind's
    ``rules.room``, a limit shared across plans)."""
    # Catch-up eligibility is by the age reached by the end of the year (IRC §414(v)).
    limit = US_401K.rules.room.limit(person, person.model.year)
    return max(0.0, limit - elective_deferrals_ytd(person))


def elective_deferrals_ytd(person: "Person") -> float:
    """Elective 401k deferrals recorded so far this year (all jobs, pre-tax + Roth)."""
    record = us_record(person)
    return 0.0 if record is None else record.elective_deferrals_ytd


def record_401k_elective_deferral(person: "Person", amount: float) -> None:
    """Record an elective 401k deferral against this year's aggregated 402(g) room."""
    us_profile(person).elective_deferrals_ytd += amount


def ira_contributions_ytd(person: "Person") -> float:
    """Total contributions made to all of this person's IRAs (Roth + Traditional) this year.

    Used to enforce the single IRA contribution limit shared across account types.
    """
    iras = (*contributed_iras(person, "roth"), *contributed_iras(person, "traditional"))
    return sum(ira.contributions_of(person) for ira in iras)


def taxable_income(person: "Person") -> float:
    """Ordinary taxable income accumulated this year (income tax base)."""
    return ledger_ordinary_taxable(person.income)


def preferential_income(person: "Person") -> float:
    """Long-term capital gains and qualified dividends accumulated this year."""
    return ledger_preferential_income(person.income)


def fica_wages(person: "Person") -> float:
    """Earned income subject to FICA this year (payroll tax base)."""
    return ledger_fica_wages(person.income)


def deduct_from_pretax_401ks(person: "Person", amount: float) -> float:
    """Deducts money from pre-tax 401ks.

    Args:
        amount (float): Amount to deduct.

    Returns:
        float: Amount that could not be deducted.
    """
    return person._withdraw_sequence((account.distribute_pretax for account in person.all_retirement_accounts), amount)


def deduct_from_roth_401ks(person: "Person", amount: float) -> float:
    """Deducts money from roth 401ks.

    Args:
        amount (float): Amount to deduct.

    Returns:
        float: Amount that could not be deducted.
    """
    return person._withdraw_sequence((account.deduct_roth for account in person.all_retirement_accounts), amount)


def deduct_from_roth_iras(person: "Person", amount: float) -> float:
    """Deducts money from Roth IRAs, taking only what can come out tax-free.

    This runs on the bill-payment path, after the year's taxes are computed, so it must not
    create taxable income: before 59.5 only contribution basis is drawn; from 59.5 the whole
    balance is a qualified, tax-free distribution.

    Args:
        amount (float): Amount to deduct.

    Returns:
        float: Amount that could not be deducted.
    """
    withdrawers = (
        (lambda remaining, a=account: a.withdraw(min(remaining, a.tax_free_withdrawable())))
        for account in person.roth_iras
    )
    return person._withdraw_sequence(withdrawers, amount)


def withdraw_tax_free_from_roth_iras(person: "Person", amount: float) -> float:
    """Withdraw up to ``amount`` of tax-free Roth IRA money (basis before 59.5, everything from
    59.5) into the bank. Returns the amount withdrawn."""
    draws = [
        (account, lambda remaining, a=account: a.withdraw(min(remaining, a.tax_free_withdrawable())))
        for account in person.roth_iras
    ]
    return person._draw_to_bank(draws, amount, FlowKind.WITHDRAWAL, "tax-free Roth IRA withdrawal")


def withdraw_from_pretax_401ks(person: "Person", amount: float) -> float:
    """Withdraws money from pre-tax 401ks into the bank account.

    The amount actually withdrawn is added to taxable income and deposited into the bank.

    Args:
        amount (float): Amount to withdraw.

    Returns:
        float: Amount actually withdrawn (may be less than requested if funds are short).
    """
    accounts = person.all_retirement_accounts
    before = [account.pretax_balance if account.is_solo else 0.0 for account in accounts]
    withdrawn = person._draw_to_bank(
        [(account, account.distribute_pretax) for account in accounts],
        amount,
        FlowKind.WITHDRAWAL,
        "pre-tax 401k withdrawal",
    )
    # Pre-tax 401k distributions are ordinary income but are NOT FICA wages. What a solo plan paid is an entry of its own: to
    # a state it can be another kind of income (:func:`~.income_rules.employer_plan_income`).
    rest = withdrawn
    for account, held in zip(accounts, before, strict=True):
        part = min(rest, person._in_bank_currency(held - account.pretax_balance, account)) if held > 0 else 0.0
        if part > 0:
            person.income.add(
                IncomeType.PRETAX_DISTRIBUTION, part, source="401k", origin=account, currency=person.currency
            )
            rest -= part
    person.income.add(IncomeType.PRETAX_DISTRIBUTION, rest, source="401k", currency=person.currency)
    _charge_early_withdrawal_penalty(person, withdrawn)
    return withdrawn


def pretax_account_balance(person: "Person") -> float:
    """Combined balance of the taxable-on-withdrawal sources settlement draws: 401k pre-tax
    sub-balances (and after-tax buckets), Traditional IRAs, and HSAs (non-medical use)."""
    return sum(balance for balance, _fraction, _penalty in _pretax_draw_sources(person))


def pretax_taxable_capacity(person: "Person") -> float:
    """The taxable income draining every pre-tax source would produce (balances less basis)."""
    return sum(balance * fraction for balance, fraction, _penalty in _pretax_draw_sources(person))


def prospective_taxable(person: "Person", amount: float) -> float:
    """The taxable income a pre-tax draw of ``amount`` would produce, walking the sources in the
    order :func:`withdraw_from_pretax_accounts` drains them (side-effect free). Equal to ``amount``
    unless a source holds basis (after-tax 401(k) money, nondeductible IRA contributions)."""
    taxable = 0.0
    remaining = amount
    for balance, fraction, _penalty in _pretax_draw_sources(person):
        if remaining <= 0:
            break
        take = min(remaining, balance)
        taxable += take * fraction
        remaining -= take
    return taxable + max(0.0, remaining)


def _pretax_sources(person: "Person") -> list[tuple[float, float]]:
    """``(taxable capacity, penalty_rate)`` for each taxable source, in draw order (see
    :func:`_pretax_draw_sources`)."""
    return [(balance * fraction, penalty) for balance, fraction, penalty in _pretax_draw_sources(person)]


def _pretax_draw_sources(person: "Person") -> list[tuple[float, float, float]]:
    """``(balance, taxable_fraction, penalty_rate)`` for each pre-tax source, in draw order: inherited
    accounts (:func:`_inherited_draw_sources`), pre-tax 401ks, after-tax 401k buckets (the earnings share is taxable),
    Traditional IRAs (pro rata to basis; 10% before 59.5), then HSAs as non-medical distributions (20% before 65)."""
    hsas = person.hsas
    hsa_penalty = person._kind_penalty_rate(type(hsas[0]).kind) if hsas else 0.0
    sources = [*_draw_sources_before_hsas(person), (sum(a.balance for a in hsas), 1.0, hsa_penalty)]
    # Then each registered account the waterfall draws as tax-deferred, by its own country's treatment.
    for account in person.registered_in("tax_deferred"):
        sources.append(_registered_source(account, person, person.model.year))
    return sources


def _draw_sources_before_hsas(person: "Person") -> list[tuple[float, float, float]]:
    """The sources of :func:`_pretax_draw_sources` that are drawn before the HSAs."""
    from .agents.traditional_ira import ira_basis_ratio

    # Each source's penalty rate is its kind's treatment's (the U.S.: §72(t) before 59.5, §223(f)(4) before 65).
    retirement_penalty = person._kind_penalty_rate(US_401K)
    accounts = person.all_retirement_accounts
    iras = person.traditional_iras
    ira_penalty = person._kind_penalty_rate(type(iras[0]).kind) if iras else retirement_penalty
    after_tax = sum(a.after_tax_balance for a in accounts)
    after_tax_earnings = sum(a.after_tax_balance * a.after_tax_earnings_fraction for a in accounts)
    return [
        *_inherited_draw_sources(person),
        (sum(a.pretax_balance for a in accounts), 1.0, retirement_penalty),
        (after_tax, after_tax_earnings / after_tax if after_tax > 0 else 0.0, retirement_penalty),
        (sum(a.balance for a in iras), 1.0 - ira_basis_ratio(person), ira_penalty),
    ]


def _inherited_draw_sources(person: "Person") -> list[tuple[float, float, float]]:
    """:func:`_pretax_draw_sources` for the person's inherited pre-tax accounts: drawn before any other pre-tax money of
    the household, without a penalty."""
    from .agents.inherited import InheritedPretaxAccount

    accounts = person.model.registries.inherited_pretax_accounts.get_items(person)
    return [(balance, fraction, 0.0) for balance, fraction in InheritedPretaxAccount.draw_sources(accounts)]


def inherited_taxable_capacity(person: "Person") -> float:
    """The part of :func:`pretax_taxable_capacity` in the person's inherited accounts."""
    return sum(balance * fraction for balance, fraction, _penalty in _inherited_draw_sources(person))


def prospective_employer_plan_draw(person: "Person", amount: float) -> float:
    """The part of a settlement draw producing ``amount`` of taxable income that would come from the 401(k)s of the person's
    employers (:func:`~.income_rules.employer_plan_income`): all of theirs but a solo one."""
    accounts = person.all_retirement_accounts
    if not accounts:
        return 0.0
    *inherited, pretax, after_tax, _iras = _draw_sources_before_hsas(person)
    before = sum(balance * fraction for balance, fraction, _penalty in inherited)
    held = sum(balance * fraction for balance, fraction, _penalty in (pretax, after_tax))
    drawn = min(held, max(0.0, amount - before))
    if not any(account.is_solo for account in accounts):
        return drawn
    # The pre-tax money of each plan in turn, then the after-tax money.
    sources = [(account, account.pretax_balance) for account in accounts]
    sources += [(account, account.after_tax_balance * account.after_tax_earnings_fraction) for account in accounts]
    from_employers = 0.0
    for account, taxable in sources:
        part = min(drawn, taxable)
        drawn -= part
        from_employers += 0.0 if account.is_solo else part
    return from_employers


def prospective_hsa_draw(person: "Person", amount: float) -> float:
    """The part of a settlement draw producing ``amount`` of taxable income that would come from the person's HSAs."""
    held = sum(account.balance for account in person.hsas)
    if held <= 0:
        return 0.0
    before = sum(balance * fraction for balance, fraction, _penalty in _draw_sources_before_hsas(person))
    return min(held, max(0.0, amount - before))


def prospective_penalty(person: "Person", amount: float) -> float:
    """Additional tax a settlement draw producing ``amount`` of taxable income would incur, walking
    the sources' taxable capacity in the order :func:`withdraw_from_pretax_accounts` drains them
    (side-effect free)."""
    penalty = 0.0
    remaining = amount
    for balance, rate in _pretax_sources(person):
        if remaining <= 0:
            break
        take = min(remaining, balance)
        penalty += take * rate / 100
        remaining -= take
    return penalty


def withdraw_from_pretax_accounts(person: "Person", amount: float) -> float:
    """Withdraw from inherited accounts, then pre-tax 401ks, then Traditional IRAs, then HSAs (non-medical), into the
    bank.

    This is the order the tax unit's settlement solver assumes when it sizes a pre-tax draw.

    Returns:
        float: Amount actually withdrawn.
    """
    from .agents.inherited import InheritedPretaxAccount

    withdrawn = InheritedPretaxAccount.withdraw_for(person, amount)
    if amount - withdrawn > 0:
        withdrawn += withdraw_from_pretax_401ks(person, amount - withdrawn)
    if amount - withdrawn > 0:
        withdrawn += withdraw_from_after_tax_401ks(person, amount - withdrawn)
    if amount - withdrawn > 0:
        withdrawn += withdraw_from_traditional_iras(person, amount - withdrawn)
    if amount - withdrawn > 0:
        withdrawn += withdraw_from_hsas(person, amount - withdrawn)
    if amount - withdrawn > 0 and person.registered_accounts:
        withdrawn += person.withdraw_from_registered("tax_deferred", amount - withdrawn)
    return withdrawn


def early_withdrawal_penalty(person: "Person", amount: float) -> float:
    """Additional tax a pre-tax distribution of ``amount`` would incur at this person's age.

    The pre-tax 401(k) kind's treatment's penalty (the U.S.: IRC §72(t), the configured additional
    tax before the federal retirement age, 59.5, ``countries.us.treatment.early_distribution_penalty``).
    """
    treatment = person._kind_treatment(US_401K)
    return 0.0 if treatment is None else treatment.penalty(amount, person, person.model.year)


def _charge_early_withdrawal_penalty(person: "Person", amount: float) -> None:
    """Record the early-withdrawal additional tax for a pre-tax distribution on the ledger."""
    person.income.add_penalty(early_withdrawal_penalty(person, amount))


def withdraw_from_roth_401ks(person: "Person", amount: float) -> float:
    """Withdraws money from Roth 401ks into the bank account.

    Qualified distributions (age 59.5 and over) are tax-free. Before 59.5, an account that tracks
    its contribution basis (``roth_basis``) posts the earnings share as ordinary income plus the
    10% additional tax; an account without a tracked basis is treated as all basis (tax-free).

    Returns:
        float: Amount actually withdrawn.
    """
    return person._draw_to_bank(
        [(account, account.distribute_roth) for account in person.all_retirement_accounts],
        amount,
        FlowKind.WITHDRAWAL,
        "Roth 401k withdrawal",
    )


def withdraw_from_traditional_iras(person: "Person", amount: float) -> float:
    """Withdraws money from Traditional IRAs into the bank account.

    Traditional IRA distributions are ordinary income (no FICA), exactly like pre-tax 401k
    distributions; the ledger entry is settled by the tax unit at year end.

    Returns:
        float: Amount actually withdrawn.
    """
    # Each account posts the taxable share (pro rata to Form 8606 basis) and the penalty itself.
    return person._draw_to_bank(
        [(acct, acct.distribute) for acct in person.traditional_iras],
        amount,
        FlowKind.WITHDRAWAL,
        "Traditional IRA withdrawal",
    )


def withdraw_from_after_tax_401ks(person: "Person", amount: float) -> float:
    """Withdraw from 401(k) after-tax buckets into the bank: the contributions come back tax-free,
    the earnings share is ordinary income (plus the 10% additional tax before 59.5). Returns the
    amount withdrawn."""
    return person._draw_to_bank(
        [(acct, acct.distribute_after_tax) for acct in person.all_retirement_accounts if acct.after_tax_balance > 0],
        amount,
        FlowKind.WITHDRAWAL,
        "after-tax 401k withdrawal",
    )


def withdraw_from_roth_iras(person: "Person", amount: float) -> float:
    """Withdraws money from Roth IRAs into the bank account.

    Basis comes out first, tax-free; earnings withdrawn before 59.5 are taxed and penalized by
    the account itself (see :meth:`~life_model.countries.us.agents.roth_ira.RothIRA.withdraw`).

    Returns:
        float: Amount actually withdrawn.
    """
    return person._draw_to_bank(
        [(acct, acct.withdraw) for acct in person.roth_iras], amount, FlowKind.WITHDRAWAL, "Roth IRA withdrawal"
    )


def withdraw_from_hsas(person: "Person", amount: float) -> float:
    """Withdraws money from HSAs into the bank account as a non-medical distribution.

    Cash moved to the bank is not tied to a medical bill (the simulation pays medical costs
    through spending), so it is ordinary income plus the 20% additional tax before 65.

    Returns:
        float: Amount actually withdrawn.
    """
    return person._draw_to_bank(
        [(acct, acct.withdraw_non_medical) for acct in person.hsas],
        amount,
        FlowKind.WITHDRAWAL,
        "non-medical HSA withdrawal",
    )


def _registered_source(account, person: "Person", year: int) -> tuple[float, float, float]:
    """A registered account as a tax-deferred draw source: ``(balance, taxable fraction, penalty rate)`` by its own
    country's treatment (the whole balance taxable when the basis is; else the earnings share)."""
    balance = account.balance
    treatment = account.treatment(year)
    if treatment is None:
        return balance, 1.0, 0.0
    if treatment.withdrawal.basis == EXEMPT:
        fraction = account.earnings / balance if balance > 0 else 0.0
    else:
        fraction = 1.0
    return balance, fraction, treatment.penalty_rate_pct(person, year)


def qualified_residence_interest(person: "Person", home: "Home | None" = None) -> float:
    """The person's part of the qualified residence interest on their return (:func:`residence_interest`): all of it on
    a return of their own, and on a joint return what is left of the interest on their own debts after the couple's one
    limit. With ``home``, the part of it on that home's mortgage and lines.

    This is the U.S. rule behind ``USTaxSystem.housing_items``.
    """
    return residence_interest(*_on_return_of(person), of=person, home=home)


def mortgage_insurance_deduction(person: "Person", home: "Home | None" = None, additional_income: float = 0.0) -> float:
    """The person's part of their return's deduction for mortgage insurance premiums, on their own mortgages (with
    ``home``, on that home's): :func:`mortgage_insurance_premiums` after the phase-out by the return's AGI."""
    members, status = _on_return_of(person)
    premiums = mortgage_insurance_premiums(members, status, of=person, home=home)
    if not premiums:
        return 0.0
    income = sum(agi(member) for member in members) + additional_income
    return deductible_mortgage_insurance(premiums, status, income, person.model.year_config)


def _on_return_of(person: "Person") -> "tuple[list[Person], FilingStatus]":
    """The people on ``person``'s return, and its filing status."""
    status = us_profile(person).filing_status
    members = [person]
    if status == FilingStatus.MARRIED_FILING_JOINTLY:
        spouse = person.spouse or getattr(person, "deceased_spouse_this_year", None)
        if spouse is not None:
            members.append(spouse)
    return members, status


def residence_interest(
    members: "Sequence[Person]", status: FilingStatus, *, of: "Person | None" = None, home: "Home | None" = None
) -> float:
    """A return's deductible home mortgage interest this year (IRC §163(h)(3), IRS Pub. 936).

    Interest on acquisition debt (mortgages, refinanced up to the old balance, and the part of a home
    equity line or cash-out used to improve the home) is deductible within the debt limit: $750,000
    ($375,000 married filing separately), reduced by any debt incurred on or before 2017-12-15, which
    has its own $1,000,000 ($500,000) limit. The limit is the return's, over the debts of all its ``members``. When
    the average acquisition balance is over it, the interest is scaled by limit / balance (Pub. 936's worksheet with
    average balances). Interest on home-equity debt not used for the home is not deductible, and neither is interest on a
    third home (:func:`_qualified_home_debts`).

    The limit is on what is owed "for any period" (§163(h)(3)(B)(ii)), so months with loans on other homes are figured
    apart: a loan repaid when a home is sold does not count against the loan on the next one.

    ``of`` and ``home`` give the part of it on one member's debts and on one home's (the limit is still figured over every
    debt). The result is in dollars: a debt in another currency has its interest and balances converted at the year's
    average rate before the dollar limits apply.

    In the year of a death or a sale, interest paid before it is on the return of whoever died or sold, and interest paid
    after a death on that of whoever took the loan over with the home, each with the average balance of their own
    months. A joint return has all of it.
    """
    return _interest_in_periods(_qualified_home_debts(members, status), status, of, home)


def mortgage_insurance_premiums(
    members: "Sequence[Person]",
    status: FilingStatus,
    *,
    of: "Person | None" = None,
    home: "Home | None" = None,
    loans_year_over_months: float = 1.0,
    year_over_months: float = 1.0,
    looks_ahead: bool = False,
) -> float:
    """The mortgage insurance premiums a return can deduct like home mortgage interest, in dollars, before the phase-out by
    its AGI (:func:`~life_model.countries.us.tax.deductions.deductible_mortgage_insurance`; IRC §163(h)(3)(E), Schedule A
    line 8d). None before ``mortgage_insurance.first_year``.

    They are the premiums paid in the year on the homes whose interest counts, by the same people as the interest, for
    U.S. contracts issued since 2007 (§163(h)(3)(E)(iii), (4)(E)). A premium on a loan that only partly bought or improved
    the home counts for that part. The debt limit does not cut it: the worksheet for line 8d has no such step, and Pub. 936
    applies the limit's fraction to interest and points only. A premium paid at once when the loan was made, in cash or by
    the loan, counts by the months it is for (§163(h)(4)(F);
    :func:`~life_model.countries.us.property.upfront_insurance_premium`).

    ``of`` and ``home`` give the part of it on one member's mortgages and on one home's. ``loans_year_over_months`` scales
    the monthly premiums to a year that is not over or that the run began within, and ``year_over_months`` and
    ``looks_ahead`` the ones paid at once."""
    from .property import upfront_insurance_premium

    rules = members[0].model.year_config.tax.federal.mortgage_insurance
    if members[0].model.year < rules.first_year:
        return 0.0
    total = 0.0
    for borrower, debt in _qualified_home_debts(members, status):
        premium = debt.insurance_paid_this_year * loans_year_over_months
        premium += upfront_insurance_premium(debt, year_over_months=year_over_months, looks_ahead=looks_ahead)
        if not premium or (of is not None and borrower is not of) or (home is not None and _home_of(debt) is not home):
            continue
        issued = getattr(debt, "borrowed", None)
        if _home_of(debt).jurisdiction.country != "US" or (issued and issued[0] < rules.contracts_from_year):
            continue
        balance = debt.average_balance_this_year
        premium *= _secured_by(debt).average_home_debt_this_year / balance if balance > 0 else 1.0
        total += in_dollars(debt.model, premium, debt.currency)
    return total


def _home_debts(person: "Person") -> "list[Debt]":
    """The debts whose interest and insurance this year are home mortgage interest on ``person``'s return, each with the
    payments that are on it."""
    debts: list[Debt] = [home.mortgage for home in _homes(person) if home.mortgage is not None]
    lines = [*person.home_equity_lines]
    for left in _left_this_year(person):
        lines += left.home_equity_lines
    debts += [line for line in lines if line.lien.tracks_use]
    debts = [debt.paid_since(_paid_by_others(person, debt)) for debt in debts]
    return [
        debt
        for debt in debts
        if debt.interest_paid_this_year
        or debt.insurance_paid_this_year
        or getattr(debt, "upfront_insurance", None) is not None
    ]


def home_loans_year_over_paid(members: "Sequence[Person]") -> float:
    """What the loans on the members' homes cost this year if they go on as they have, over what they have cost so far:
    for each payment still to come this year, the average of those made. A loan that is repaid, or on a home that is sold,
    has none to come."""
    paid = to_come = 0.0
    for person in members:
        for debt in _home_debts(person):
            months = [start.month for start in _secured_by(debt).month_starts]
            cost = in_dollars(debt.model, debt.interest_paid_this_year + debt.insurance_paid_this_year, debt.currency)
            paid += cost
            if months and debt.principal > 0 and not (_home_of(debt).sold or person.is_deceased):
                to_come += cost * (12 - months[-1]) / len(months)
    return 1.0 + to_come / paid if paid > 0 else 1.0


def _secured_by(debt: "Debt") -> "HomeLien":
    """The lien of one of :func:`_home_debts`: each has one."""
    assert debt.lien is not None
    return debt.lien


def _home_of(debt: "Debt") -> "Home":
    """The home that secures one of :func:`_home_debts`."""
    home = _secured_by(debt).home
    assert home is not None
    return home


def _qualified_home_debts(members: "Sequence[Person]", status: FilingStatus) -> "list[tuple[Person, Debt]]":
    """The home debts of a return with who owes each, on its qualified residences: the main home and one other that the
    taxpayer chooses each year (IRC §163(h)(4)(A)(i)).

    The first home is taken to be the main one, with or without a debt on it (:attr:`Person.homes_in_order`; a couple's are
    the homes of the first spouse in the family, then the other's), and the other is the one with the most interest to deduct.
    A married couple filing separately is "treated as 1 taxpayer" with one home each or, if both agree, both one spouse's
    ((ii)): the two are the couple's main home and one other, and the spouses are taken to agree when one owns both.

    When the first home is sold, the next is the main one from that month on, or a home bought within a year of the sale from
    its purchase (:meth:`Person.main_home_sold`; bought in the year before that of the sale, it is still another home on that
    year's return). A home bought or sold in the year can change the other one from that month on too; a loan paid off can
    not (Pub. 936, "More than one second home")."""
    people = list(members)
    if status == FilingStatus.MARRIED_FILING_SEPARATELY:
        spouse = people[0].spouse or getattr(people[0], "deceased_spouse_this_year", None)
        if spouse is not None:
            people.append(spouse)
    debts = [(person, debt) for person in people for debt in _home_debts(person)]
    homes = [(person, home) for person in people for home in _homes(person)]
    if len({home.unique_id for _, home in homes} | {_home_of(debt).unique_id for _, debt in debts}) > 2:
        held = _months_held(people, homes)
        for _, debt in debts:
            held.setdefault(_home_of(debt).unique_id, set(range(1, 13)))  # a line on a home of somebody else
        debts = _on_two_homes(debts, held, status)
    return [(person, debt) for person, debt in debts if person in members]


def _months_held(people: "list[Person]", homes: "list[tuple[Person, Home]]") -> dict[int, set[int]]:
    """The months of this year in which each of ``homes``, with whose of ``people`` (one person or a couple) it is, was
    theirs, by the home's ``unique_id``, the main one first. A home that passed from one to the other is one home."""
    if any(person.is_deceased for person in people):
        whose = dict.fromkeys(people, 0)  # the homes of the two are in one order since the death
    else:
        whose = {person: person.family.members.index(person) for person in people}
    held: dict[int, set[int]] = {}
    for person, home in sorted(homes, key=lambda one: (whose[one[0]], one[1].rank)):
        bought = home.purchase_period
        first = bought[1] if bought is not None and bought[0] == home.model.year else 1
        end = home.left_in or (home.model.month if person.is_deceased else 13)
        held.setdefault(home.unique_id, set()).update(range(first, end))
    return held


def _on_two_homes(
    debts: "list[tuple[Person, Debt]]", held: dict[int, set[int]], status: FilingStatus
) -> "list[tuple[Person, Debt]]":
    """``debts`` on the main home, the first of ``held``, and on the other home with the most interest to deduct (on separate
    returns together), chosen again when the homes held change; a debt is divided by those months."""
    groups: dict[tuple[int, ...], set[int]] = {}
    for month in range(1, 13):
        groups.setdefault(tuple(home for home, months in held.items() if month in months), set()).add(month)

    def deducted(part: "list[tuple[Person, Debt]]") -> float:
        if status != FilingStatus.MARRIED_FILING_SEPARATELY:
            return _interest_in_periods(part, status, None, None)
        returns: dict[int, list[tuple[Person, Debt]]] = {}
        for person, debt in part:
            returns.setdefault(id(person), []).append((person, debt))
        return sum(_interest_in_periods(own, status, None, None) for own in returns.values())

    chosen: dict[int, set[int]] = {home: set() for home in held}
    for homes, months in groups.items():
        main, others = homes[:1], homes[1:]
        if len(others) > 1:
            part = [(person, debt.paid_in(months)) for person, debt in debts]
            best = max(
                others,
                key=lambda other: deducted([(p, d) for p, d in part if _home_of(d).unique_id in (*main, other)]),
            )
            others = (best,)
        for home in main + others:
            chosen[home] |= months
    # One part a debt: two parts of the same debt would count against the limit as if both were owed at once.
    return [
        (person, debt if chosen[home] >= held[home] else debt.paid_in(chosen[home]))
        for person, debt in debts
        if chosen[home := _home_of(debt).unique_id]
    ]


def _interest_in_periods(
    debts: "list[tuple[Person, Debt]]", status: FilingStatus, of: "Person | None", home: "Home | None"
) -> float:
    """The deductible interest of the year on ``debts``, with the debt limit figured apart for months with loans on other
    homes (:func:`residence_interest`)."""
    debts = [(person, debt) for person, debt in debts if debt.interest_paid_this_year]
    total = 0.0
    for months in _periods([debt for _, debt in debts]):
        part = debts if months is None else [(person, debt.paid_in(months)) for person, debt in debts]
        total += _interest_within_limit(part, status, of, home)
    return total


def _periods(debts: "list[Debt]") -> "list[set[int] | None]":
    """The year's months grouped by which homes had something owed on them, or None for the whole year when they did not
    change."""
    liens = [debt.lien for debt in debts if debt.lien is not None]
    homes: dict[int, set[int]] = {}
    for lien in liens:
        for start in lien.month_starts:
            homes.setdefault(start.month, set()).add(id(lien.home))
    groups: dict[frozenset[int], set[int]] = {}
    for month, owed_on in homes.items():
        groups.setdefault(frozenset(owed_on), set()).add(month)
    if len(groups) < 2 or not all(lien.month_starts for lien in liens):
        return [None]
    return list(groups.values())


def _interest_within_limit(
    debts: "list[tuple[Person, Debt]]", status: FilingStatus, of: "Person | None", home: "Home | None"
) -> float:
    """The deductible interest of one period on ``debts``, or its part ``of`` one borrower and on one ``home``
    (:func:`residence_interest`)."""
    interest = acquisition = grandfathered = 0.0
    for borrower, debt in debts:
        debt_interest = debt.interest_paid_this_year
        if not debt_interest:
            continue
        model = debt.model
        average = debt.average_balance_this_year
        acq, old = debt.acquisition_split("US")
        part = debt_interest * (acq / average if average > 0 else 1.0)
        currency = getattr(debt, "currency", US_TAX_CURRENCY)
        if currency != US_TAX_CURRENCY:
            rate = model.fx.annual_average(currency, US_TAX_CURRENCY, model.year)
            part, acq, old = part * rate, acq * rate, old * rate
        if (of is None or borrower is of) and (home is None or getattr(debt, "home", None) is home):
            interest += part
        acquisition += acq
        grandfathered += old
    if acquisition <= 0:
        return interest
    federal = debts[0][0].model.year_config.tax.federal
    share = 0.5 if status == FilingStatus.MARRIED_FILING_SEPARATELY else 1.0
    old_allowed = min(grandfathered, federal.mortgage_interest_grandfathered_debt_limit * share)
    new_limit = max(0.0, federal.mortgage_interest_debt_limit * share - old_allowed)
    allowed = old_allowed + min(acquisition - grandfathered, new_limit)
    if allowed < acquisition:
        interest *= allowed / acquisition
    return interest


def retirement_event_age(person: "Person") -> float:
    """The age the U.S. marks with the retirement-age event: the federal retirement age (59.5,
    ``retirement.federal_retirement_age``)."""
    return federal_retirement_age(person.model.config)


# --------------------------------------------------------------------------------------------------
# HSA medical reimbursement
# --------------------------------------------------------------------------------------------------


def reimburse_medical(unit: "PaymentUnit", shortfall: float) -> float:
    """When bills exceed the bank by ``shortfall``, first reimburse this year's medical costs from the members' HSAs;
    returns the amount raised.

    A qualified medical distribution is entirely tax-free, so it is the cheapest money to spend:
    it comes before brokerage sales and pre-tax withdrawals. Bounded by the shortfall, each
    member's medical costs, and their HSA balances. (With enough cash the HSA is left to grow.)
    """
    from ...people.payment_unit import members_in_draw_order

    remaining = shortfall
    for member in members_in_draw_order(unit.members, "hsa"):
        if remaining <= 0:
            break
        remaining -= reimburse_medical_from_hsas(member, remaining)
    return shortfall - remaining


# --------------------------------------------------------------------------------------------------
# Inherited accounts
# --------------------------------------------------------------------------------------------------


class Bequest(NamedTuple):
    """Money leaving one of a decedent's accounts for an heir: the ``amount``, the after-tax contributions in it, and the
    part of it that is the rest of the year's required minimum (:func:`_with_minimums`)."""

    account: Any
    amount: float
    basis: float = 0.0
    minimum: float = 0.0


def divide_ira_basis(decedent: "Person") -> None:
    """Give each of the decedent's traditional IRAs the part of their nondeductible contributions that its value is of all: they
    are one contract with one Form 8606 (IRC §408(d)(2); the form's lines 2 and 6), and the basis remains with the IRA that a
    beneficiary inherits (Pub. 590-B, "IRA with basis"). So each heir has the basis of their part of the money, and one that is
    empty passes none. With no money in any, the basis stays where it is."""
    iras = own_iras(decedent)  # not those they had from somebody else, whose form is another
    basis, value = sum(ira.nondeductible_basis for ira in iras), sum(ira.balance for ira in iras)
    if len(iras) < 2 or basis <= 0 or value <= 0:
        return
    for ira in iras:
        ira.nondeductible_basis = basis * ira.balance / value


def inherit_deferred(decedent: "Person", beneficiary: "Person", accounts: "list[Any]") -> None:
    """Pass the money of ``accounts`` (the decedent's U.S. accounts going to ``beneficiary``, who is not the surviving
    spouse) on: retirement money under the SECURE Act 10-year rule. The accounts pass with nothing left in them.

    * Pre-tax money, a traditional IRA's or a 401(k)'s, goes the way of ``estate.inherited_pretax_mode``
      (:func:`distribute_inherited_pretax`), with the nondeductible contributions (Form 8606) and the 401(k)'s after-tax
      bucket.
    * Roth money, a Roth IRA's or a 401(k)'s Roth bucket, goes to an
      :class:`~life_model.countries.us.agents.inherited.InheritedRothAccount` in either mode.
    * An HSA ends, and its value is the beneficiary's income (:func:`_end_hsa`).

    What is left of the year's required minimum is paid to the beneficiary at once (:func:`_with_minimums`). Any other
    account (one the decedent had inherited) passes as it is.
    """
    from .agents.hsa import HealthSavingsAccount
    from .agents.inherited import InheritedRothAccount
    from .agents.job401k import Job401kAccount
    from .agents.roth_ira import RothIRA
    from .agents.traditional_ira import TraditionalIRA

    us_profile(decedent).note_death()
    divide_ira_basis(decedent)
    pretax: list[Bequest] = []
    roth: list[Bequest] = []
    for account in accounts:
        if isinstance(account, (Job401kAccount, TraditionalIRA, RothIRA)):
            account.left_to_heir = True
        if isinstance(account, Job401kAccount):
            after_tax, earnings = account.after_tax.take(account.after_tax_balance)
            pretax.append(
                Bequest(account, account.deduct_pretax(account.pretax_balance) + after_tax, after_tax - earnings)
            )
            roth.append(Bequest(account, account.deduct_roth(account.roth_balance)))
        elif isinstance(account, TraditionalIRA):
            pretax.append(Bequest(account, account.balance, account.nondeductible_basis))
            if account.balance > 0:  # the basis goes with the money
                account.balance = account.nondeductible_basis = 0.0
        elif isinstance(account, RothIRA):
            roth.append(Bequest(account, account.empty()))
        elif isinstance(account, HealthSavingsAccount):
            _end_hsa(decedent, beneficiary, account)
    pretax = _with_minimums(decedent, beneficiary, pretax)
    distribute_inherited_pretax(decedent, sum(b.amount for b in pretax), beneficiary, pretax)
    for account, amount, *_ in roth:
        if amount > 0:
            inherited = InheritedRothAccount.pass_on(account, beneficiary, decedent, amount)
            account.passed_to = inherited
            _post_bequest(decedent, account, amount, inherited, beneficiary)


def _end_hsa(decedent: "Person", beneficiary: "Person", account: Any) -> None:
    """End the decedent's HSA ``account``, left to someone other than the spouse: its value on the day of the death is the
    beneficiary's ordinary income for the year (IRC §223(f)(8)(B)(i)), without the 20% additional tax
    (§223(f)(4)(B)), and the money goes to their bank. (Not modeled: the reduction for the decedent's medical bills that
    the beneficiary pays within a year, §223(f)(8)(B)(ii)(I).)"""
    amount = account.withdraw(account.balance)
    if amount > 0:
        beneficiary.income.add(IncomeType.PRETAX_DISTRIBUTION, amount, source="hsa", origin=account)
        arrived = _post_bequest(decedent, account, amount, beneficiary.cash_destination, beneficiary)
        beneficiary.receive_cash(arrived, source=f"HSA inherited from {decedent.name}", post=False)
    registries = decedent.model.registries
    registries.accounts_by_kind.unregister(account)
    registries.hsa_accounts.unregister(decedent, account)
    account.remove()


def _with_minimums(decedent: "Person", beneficiary: "Person", bequests: "list[Bequest]") -> "list[Bequest]":
    """``bequests``, each with its part of what is left of the year's required minimum, which has to be paid to the
    ``beneficiary`` in the year of the death (Treas. Reg. §1.401(a)(9)-5(c)(1), §1.408-8(e)(4)).

    Whether anything is due depends on the death of the owner it was figured for, who is not the decedent when a spouse
    had taken the account over earlier in the year."""

    def share_left(bequest: Bequest) -> float:
        started_with = bequest.account.minimum.balance
        return bequest.amount / started_with if started_with > 0 else 0.0

    parts = {}
    # The account with the least left of what it started the year with goes first: the others make up what it cannot pay.
    for account, amount, *_ in sorted(bequests, key=share_left):
        owner = account.minimum.owner
        due = owner is not None and died_with_minimums_due(owner, *(owner.death_period or decedent.model.period))
        parts[account] = account.minimum.settle_at_death(beneficiary, amount, due=due)
    return [bequest._replace(minimum=parts[bequest.account]) for bequest in bequests]


def distribute_inherited_pretax(
    decedent: "Person", amount: float, beneficiary: "Person", sources: "Sequence[tuple[Any, ...]]"
) -> None:
    """Pass ``amount`` of the decedent's pre-tax money to a non-spouse ``beneficiary`` per the configured
    ``estate.inherited_pretax_mode``. ``sources`` are the bequests it is made of (:class:`Bequest`, or ``(account,
    amount)`` pairs).

    Under ``"ten_year"`` (default) the money of each account moves into an
    :class:`~life_model.countries.us.agents.inherited.InheritedPretaxAccount`, which pays the rest of the year's required
    minimum at once and spreads what is left (and its tax) over the ten years after the death. Under ``"lump_sum"``
    everything is distributed to the beneficiary in the year of the death, the minimum included, and taxed, less the
    after-tax contributions (a simplification, kept as an option to compare against).
    """
    if amount <= 0:
        return
    from .agents.inherited import InheritedPretaxAccount

    bequests = [bequest for bequest in (Bequest(*source) for source in sources) if bequest.amount > 0]
    if decedent.model.config.estate.inherited_pretax_mode == "lump_sum":
        _pay_lump_sum(decedent, beneficiary, bequests)
        return
    minimums = []
    for account, taken, basis, minimum in bequests:
        inherited = InheritedPretaxAccount.pass_on(account, beneficiary, decedent, taken, basis=basis)
        account.passed_to = inherited
        _post_bequest(decedent, account, taken, inherited, beneficiary)
        minimums.append((inherited, minimum))
    # Once every account is there, since their after-tax money comes back over all of them.
    for inherited, minimum in minimums:
        inherited.pay_owners_minimum(minimum)


def _pay_lump_sum(decedent: "Person", beneficiary: "Person", bequests: "list[Bequest]") -> None:
    """Pay the beneficiary ``bequests`` in cash: income but for the after-tax contributions, which come back over all of
    them pro rata. In a model with more than one currency each account's income is in its own currency and the cash
    arrives converted."""
    total = sum(bequest.amount for bequest in bequests)
    taxable = 1.0 - min(1.0, sum(bequest.basis for bequest in bequests) / total)
    if not decedent.model.multi_currency:
        beneficiary.income.add(
            IncomeType.PRETAX_DISTRIBUTION, total * taxable, source="inherited", currency=decedent.currency
        )
        for bequest in bequests:
            bequest.account.paid_out = (beneficiary, beneficiary.income.entries[-1])
    beneficiary.income.add_memo(OTHER_UNTAXED_DISTRIBUTIONS, total * (1.0 - taxable))
    destination = beneficiary.cash_destination
    arrived = 0.0
    for account, amount, *_ in bequests:
        if decedent.model.multi_currency:
            beneficiary.income.add(IncomeType.PRETAX_DISTRIBUTION, amount * taxable, source="inherited", origin=account)
            account.paid_out = (beneficiary, beneficiary.income.entries[-1])
        arrived += _post_bequest(decedent, account, amount, destination, beneficiary)
    beneficiary.receive_cash(arrived, source=f"inherited retirement from {decedent.name}", post=False)


def _post_bequest(decedent: "Person", account: Any, amount: float, destination: Any, beneficiary: "Person") -> float:
    """Post ``amount`` moving from the decedent's ``account`` to ``destination``. Returns what arrives."""
    return decedent.model.ledger.post_transfer(
        amount, account, destination, FlowKind.INHERITANCE, cause=f"estate of {decedent.name}", agent=beneficiary
    )


# --------------------------------------------------------------------------------------------------
# The household's U.S. spellings
# --------------------------------------------------------------------------------------------------


def unit_withdraw_from_pretax_401ks(unit: "PaymentUnit", amount: float) -> float:
    """Withdraw ``amount`` from members' pre-tax 401ks. Returns the amount not withdrawn."""
    for member in unit._members_for("tax_deferred"):
        if amount <= 0:
            break
        amount -= withdraw_from_pretax_401ks(member, amount)
    return amount


def unit_withdraw_from_pretax_accounts(unit: "PaymentUnit", amount: float) -> float:
    """``withdraw_from_class("tax_deferred", amount)``: the members' inherited accounts, pre-tax 401(k)s, then after-tax 401(k)
    buckets, traditional IRAs, HSAs and any other tax-deferred money. Returns the amount not withdrawn."""
    return unit.withdraw_from_class("tax_deferred", amount)


def family_filing_status(family: "Family") -> FilingStatus:
    """The first member's U.S. filing status (single for a family with no members)."""
    if not family.members:
        return FilingStatus.SINGLE
    return us_profile(family.members[0]).filing_status


def family_total_itemized_deductions(family: "Family") -> float:
    """The members' itemized deductions added together (property-only SALT)."""
    return sum(total_itemized_deductions(member) for member in family.members)


def family_federal_deductions(family: "Family") -> float:
    """The greater of the family's standard deduction (by :func:`family_filing_status`) and its itemized
    deductions."""
    standard = get_federal_standard_deduction(family_filing_status(family), family.model.year_config)
    itemized = family_total_itemized_deductions(family)
    return max(standard, itemized)


def family_combined_taxable_income(family: "Family") -> float:
    """The members' taxable incomes added together (:func:`taxable_income`)."""
    return sum(taxable_income(member) for member in family.members)


def family_withdraw_from_pretax_401ks(family: "Family", amount: float) -> float:
    """Withdraw ``amount`` from the members' pre-tax 401ks in member order. Returns the amount not withdrawn."""
    for member in family.members:
        if amount <= 0:
            break
        amount -= withdraw_from_pretax_401ks(member, amount)
    return amount
