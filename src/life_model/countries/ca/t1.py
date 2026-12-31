# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The federal part of a Canadian return (feature ``federal_tax``), as arithmetic on one person's facts.

:func:`federal_return` figures the T1 (total, net and taxable income, the non-refundable credits, the dividend tax
credit, the top-up tax credit and the alternative minimum tax of Form T691) from a person's :class:`T1Facts`, what the
household pass decided for them (:class:`CoupleTerms`) and the year's :class:`~life_model.countries.ca.config.CAFederalYear`.
It reads no agent and changes nothing, so the household pass can try elections with it.

Line numbers are the T1's, Schedule 2's (amounts transferred from a spouse), Schedule 9's (gifts), Form T1032's
(pension splitting) and Form T691's. The OAS repayment is a tax of its own beside net federal tax, and is deducted from
net income; the minimum tax does not add it back (Income Tax Act, s.127.52(1)). Amounts are not rounded: the forms work to the cent.

**Not on the return:** medical expenses (feature ``health``), the income-tested benefits beside the OAS pension (line 14600;
none is paid), the disability, caregiver, tuition and student-loan amounts, the Canada workers benefit, and carrying a net
capital loss back to an earlier year. What a child changes is in :mod:`~life_model.countries.ca.children`. Every dividend from a Canadian source is an eligible one unless its
entry says otherwise (``attributes={"eligible": False}``); a foreign dividend is taxed like interest.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from ...tax.brackets import apply_brackets
from .children import child_care_deduction
from .config import CAFederalYear, CAPensionsYear

__all__ = [
    "SINGLE",
    "CoupleTerms",
    "T1Facts",
    "T1Return",
    "claims_dependant",
    "eligible_at_any_age",
    "eligible_pension_income",
    "federal_return",
    "pct",
    "recovery_tax",
    "reduced_amount",
    "rows",
    "statutory_rate",
    "transferable_amount",
]


def pct(rate: float) -> float:
    """``rate`` percent as a fraction."""
    return rate / 100


def rows(brackets) -> list:
    """Bracket rows with an open last row's end as infinity (what :func:`~life_model.tax.brackets.apply_brackets`
    reads)."""
    return [(low, math.inf if high is None else high, rate) for low, high, rate in brackets]


def statutory_rate(income: float, brackets) -> float:
    """The bracket rate, percent, of the next dollar over ``income``."""
    return next(rate for _, high, rate in brackets if high is None or income < high)


@dataclass(frozen=True)
class T1Facts:
    """One person's year, in CAD: what the slips and the earlier returns say. Every amount defaults to none."""

    #: Age on December 31 (or at death).
    age: int
    #: Employment income, after what the pay system leaves out of it (line 10100).
    employment: float = 0.0
    #: The Old Age Security pension (line 11300).
    oas_pension: float = 0.0
    #: Canada Pension Plan benefits (line 11400).
    cpp_benefits: float = 0.0
    #: A registered pension plan's lifetime payments: eligible pension income at any age (line 11500).
    pension: float = 0.0
    #: RRIF and life income fund payments: eligible pension income from the senior age (line 11500, before it 13000).
    fund_payments: float = 0.0
    #: Payments of a fund taken over from a spouse who died: eligible pension income at any age (line 11500).
    survivor_fund_payments: float = 0.0
    #: Withdrawals from an RRSP, and Home Buyers' Plan repayments not made (line 12900).
    rrsp_income: float = 0.0
    #: The holder's taxable withdrawals from an FHSA (line 12905), and what a beneficiary receives at a holder's death
    #: (line 12906).
    fhsa_income: float = 0.0
    fhsa_death_income: float = 0.0
    #: Eligible and other than eligible dividends as paid, before the gross-up (lines 12000 and 12010).
    eligible_dividends: float = 0.0
    other_dividends: float = 0.0
    #: Interest and foreign investment income (line 12100).
    interest: float = 0.0
    #: The year's capital gains less its losses, before the inclusion rate (line 12700).
    capital_gains: float = 0.0
    #: Other income (line 13000).
    other_income: float = 0.0
    #: Net business income (line 13500).
    self_employment: float = 0.0
    #: Deductible RRSP contributions (line 20800).
    rrsp_deduction: float = 0.0
    #: Deductible FHSA contributions (line 20805).
    fhsa_deduction: float = 0.0
    #: Deductions for CPP: the employer's half on business income (line 22200) and the enhanced contributions (22215).
    self_employed_cpp_deduction: float = 0.0
    enhanced_cpp_deduction: float = 0.0
    #: Amounts the lowest rate is credited on: base CPP on pay (30800) and on business income (31000), EI (31200).
    cpp_credit_base: float = 0.0
    self_employed_cpp_credit_base: float = 0.0
    ei_credit_base: float = 0.0
    #: The home buyers' amount this person could claim alone, for a first home bought in the year (line 31270).
    home_buyers_amount: float = 0.0
    #: Gifts to registered charities that may be claimed this year, unclaimed earlier ones included.
    gifts: float = 0.0
    #: Whether they may be claimed up to the whole net income on a return that is not the last: the one before it.
    gifts_to_whole_income: bool = False
    #: Net capital losses of earlier years, before the inclusion rate.
    capital_losses_carried: float = 0.0
    #: Minimum tax of earlier years still available (Form T691, Part 8).
    minimum_tax_carried: float = 0.0
    #: Children under Ontario's age limit on December 31 (Form ON428, line 75).
    dependants: int = 0
    #: The net income of the child who can be claimed as an eligible dependant (line 30400); None without one.
    eligible_dependant_income: float | None = None
    #: What the household paid for child care that this return may claim, and the most the children allow (Form T778,
    #: Parts A and B). A last return's is what was paid by the death.
    child_care_expenses: float = 0.0
    child_care_limit: float = 0.0
    #: Whether this is the return of the year of death.
    final: bool = False
    #: The part of the year's eligible pension income that can be split: the months of marriage in it (Form T1032, line 18).
    split_share: float = 1.0
    #: Whether the person's spouse died in the year.
    widowed: bool = False


@dataclass(frozen=True)
class CoupleTerms:
    """What a couple's two returns settle between them, for one of the two (the household pass's answer; the default is a
    single person's)."""

    #: Pension income moved to the spouse (line 21000) and from the spouse (line 11600).
    split_out: float = 0.0
    split_in: float = 0.0
    #: The part of ``split_in`` that is eligible pension income in this person's hands (Form T1032, line 33).
    split_in_eligible: float = 0.0
    #: The spouse's net income, for the one who claims the spouse amount (line 30300); None for the other.
    spouse_amount_income: float | None = None
    #: The spouse's unused age and pension amounts: federal (line 32600) and Ontario (Form ON428, line 34).
    transferred: float = 0.0
    ontario_transferred: float = 0.0
    #: The spouse's net income, for a test on the couple's (Ontario's low-income and child care credits); None for a single
    #: person, and for both of a couple in the year one of them dies.
    spouse_net_income: float | None = None
    #: The OAS pension that spouse repays (line 23500), which the child care credit's test adds to their net income.
    spouse_repayment: float = 0.0
    #: Whether this person may claim the dependants of the Ontario tax reduction (the higher net income of a couple; one of
    #: the two in the year of a death).
    claims_dependants: bool = True
    #: Whether this person claims a child as an eligible dependant (a person without a spouse).
    claims_eligible_dependant: bool = True
    #: Whether this person deducts the household's child care expenses (the lower net income of a couple; both of them
    #: in the year one dies).
    claims_child_care: bool = True
    #: The most of those expenses this person can claim, in the year of a death: what the other's return leaves. None:
    #: all.
    child_care_left: float | None = None
    #: What this person claims of the home buyers' amount, which a couple shares; None: all they could.
    home_buyers_claim: float | None = None


#: The terms of a single person.
SINGLE = CoupleTerms()


@dataclass(frozen=True)
class T1Return:
    """The federal part of a return: the figures later steps read, and the form's ``lines``."""

    net_income: float
    taxable_income: float
    #: Net income before the deduction of the OAS repayment (line 23400), and the repayment (lines 23500 and 42200): the
    #: recovery tax, which is payable besides :attr:`tax`.
    net_income_before_repayment: float
    recovery_tax: float
    #: Eligible pension income after a split (what the pension income amounts are figured on).
    eligible_pension: float
    #: Employment income (the Ontario low-income credit's base).
    employment: float
    #: CPP and EI contributions in the credit base (lines 30800, 31000 and 31200).
    contribution_credit_base: float
    #: Gifts claimed: the first tier, and the rest.
    gifts_first_tier: float
    gifts_above: float
    #: Taxable dividends (grossed up): eligible, and other than eligible.
    eligible_dividends: float
    other_dividends: float
    #: Net federal tax (line 42000).
    tax: float
    #: The non-refundable credits, the dividend credit and the carryover that reduced it.
    credits_used: float
    #: The statutory rate of the next dollar, percent (0 when no tax is payable), without the OAS recovery tax.
    marginal_rate: float
    #: The minimum tax carryover applied (line 40427), and the additional tax of Form T691: the excess over the regular
    #: tax (Part 5, line 11), which is carried forward.
    minimum_tax_applied: float
    minimum_tax_excess: float
    #: Net capital losses of earlier years applied, before the inclusion rate.
    capital_losses_applied: float
    #: Child care expenses deducted (line 21400).
    child_care: float = 0.0
    lines: Mapping[str, float] = field(default_factory=dict)


def basic_personal_amount(net_income: float, law: CAFederalYear) -> float:
    """The basic personal amount (line 30000): its maximum, falling in a line to its minimum over the fourth bracket."""
    fall = law.basic_personal_amount - law.basic_personal_amount_minimum
    span = law.bpa_phase_down_end - law.bpa_phase_down_start
    over = min(max(0.0, net_income - law.bpa_phase_down_start), span)
    return law.basic_personal_amount - fall * over / span


def reduced_amount(amount: float, net_income: float, threshold: float, reduction_pct: float) -> float:
    """``amount`` less ``reduction_pct`` of the net income above ``threshold`` (an age amount), not below zero."""
    return max(0.0, amount - pct(reduction_pct) * max(0.0, net_income - threshold))


def eligible_pension_income(facts: T1Facts, law: CAFederalYear) -> float:
    """Eligible pension income (line 31400's worksheet): a pension plan's payments, a RRIF's from the senior age, and at any
    age those of a RRIF taken over from a spouse who died."""
    return eligible_at_any_age(facts) + (facts.fund_payments if facts.age >= law.senior_age else 0.0)


def eligible_at_any_age(facts: T1Facts) -> float:
    """The part of a person's pension income that is eligible before the senior age (Income Tax Act, s.118(7), "qualified
    pension income")."""
    return facts.pension + facts.survivor_fund_payments


def claims_dependant(facts: T1Facts, terms: CoupleTerms) -> bool:
    """Whether the return claims a child as an eligible dependant (T1 line 30400, and Ontario's 58160)."""
    return terms.claims_eligible_dependant and facts.eligible_dependant_income is not None


def recovery_tax(pension: float, income: float, law: CAPensionsYear | None) -> float:
    """What a year's ``income`` (net income before the repayment) gives back of the OAS ``pension`` received in it (Income
    Tax Act, s.180.2(1) and (2))."""
    if not pension:
        return 0.0
    if law is None:
        raise ValueError("a return with an OAS pension needs the year's recovery threshold and rate")
    return min(pension, pct(law.oas_recovery_rate_pct) * max(0.0, income - law.oas_recovery_threshold))


def federal_return(
    facts: T1Facts, terms: CoupleTerms, law: CAFederalYear, pensions: CAPensionsYear | None = None
) -> T1Return:
    """The federal part of the return (see the module docstring). ``pensions`` has the recovery tax's rate and threshold,
    which the return of someone with an OAS pension needs."""
    senior = facts.age >= law.senior_age
    inclusion = pct(law.capital_gain_inclusion_pct)
    lowest = pct(law.lowest_rate_pct)

    # Total income
    pension = eligible_pension_income(facts, law)
    eligible_dividends = facts.eligible_dividends * (1 + pct(law.eligible_dividend_gross_up_pct))
    other_dividends = facts.other_dividends * (1 + pct(law.non_eligible_dividend_gross_up_pct))
    gains = max(0.0, facts.capital_gains) * inclusion
    other = facts.other_income + (0.0 if senior else facts.fund_payments)
    income = {
        "10100": facts.employment,
        "11300": facts.oas_pension,
        "11400": facts.cpp_benefits,
        "11500": pension,
        "11600": terms.split_in,
        "12000": eligible_dividends + other_dividends,
        "12010": other_dividends,
        "12100": facts.interest,
        "12700": gains,
        "12900": facts.rrsp_income,
        "12905": facts.fhsa_income,
        "12906": facts.fhsa_death_income,
        "13000": other,
        "13500": facts.self_employment,
    }
    total_income = sum(amount for line, amount in income.items() if line != "12010")

    # Net and taxable income
    child_care = 0.0
    if terms.claims_child_care:
        earned = facts.employment + max(0.0, facts.self_employment)
        expenses = facts.child_care_expenses
        if terms.child_care_left is not None:
            expenses = min(expenses, terms.child_care_left)
        child_care = child_care_deduction(expenses, facts.child_care_limit, earned, law)
    deductions = {
        "20800": facts.rrsp_deduction,
        "20805": facts.fhsa_deduction,
        "21000": terms.split_out,
        "21400": child_care,
        "22200": facts.self_employed_cpp_deduction,
        "22215": facts.enhanced_cpp_deduction,
    }
    before_repayment = max(0.0, total_income - sum(deductions.values()))
    repayment = recovery_tax(facts.oas_pension, before_repayment, pensions)
    net_income = before_repayment - repayment
    # An earlier year's net capital loss reduces taxable gains; in the year of death it, and the year's, any income.
    losses = facts.capital_losses_carried + (max(0.0, -facts.capital_gains) if facts.final else 0.0)
    loss_limit = net_income if facts.final else min(gains, net_income)
    loss_deduction = min(losses * inclusion, loss_limit)
    taxable_income = net_income - loss_deduction

    # Non-refundable credits
    basic = basic_personal_amount(net_income, law)
    age = (
        reduced_amount(law.age_amount, net_income, law.age_amount_threshold, law.age_amount_reduction_pct)
        if senior
        else 0.0
    )
    spouse = 0.0 if terms.spouse_amount_income is None else max(0.0, basic - terms.spouse_amount_income)
    dependant = max(0.0, basic - facts.eligible_dependant_income) if claims_dependant(facts, terms) else 0.0
    employment_amount = min(law.canada_employment_amount, max(0.0, facts.employment))
    eligible = pension - terms.split_out + terms.split_in_eligible
    pension_amount = min(law.pension_income_amount, max(0.0, eligible))
    contributions = facts.cpp_credit_base + facts.self_employed_cpp_credit_base + facts.ei_credit_base
    amounts = {
        "30000": basic,
        "30100": age,
        "30300": spouse,
        "30400": dependant,
        "30800": facts.cpp_credit_base,
        "31000": facts.self_employed_cpp_credit_base,
        "31200": facts.ei_credit_base,
        "31260": employment_amount,
        "31270": facts.home_buyers_amount if terms.home_buyers_claim is None else terms.home_buyers_claim,
        "31400": pension_amount,
        "32600": terms.transferred,
    }
    credit_base = sum(amounts.values())
    amount_credit = credit_base * lowest
    first_tier, above, gift_credit, first_credit = _gifts(facts, net_income, taxable_income, law)
    top_up = _top_up(amount_credit + first_credit, law)
    credits = amount_credit + gift_credit + top_up
    dividend_credit = eligible_dividends * pct(law.eligible_dividend_credit_pct) + other_dividends * pct(
        law.non_eligible_dividend_credit_pct
    )

    # Federal tax, and the minimum tax (Form T691)
    gross_tax = apply_brackets(taxable_income, rows(law.brackets))
    before_carryover = max(0.0, gross_tax - credits - dividend_credit)
    minimum = _minimum_amount(
        taxable_income,
        untaxed_gains=max(0.0, facts.capital_gains) * (1 - inclusion),
        deductions=child_care + facts.self_employed_cpp_deduction + facts.enhanced_cpp_deduction,
        gross_ups=eligible_dividends - facts.eligible_dividends + other_dividends - facts.other_dividends,
        amount_credit=amount_credit,
        gift_credit=gift_credit,
        law=law,
    )
    if facts.final:
        minimum = 0.0
    applied = min(facts.minimum_tax_carried, max(0.0, before_carryover - minimum))
    regular = before_carryover - applied
    excess = max(0.0, minimum - regular)
    tax = regular + excess

    lines = {"T1:15000": total_income, "T1:23600": net_income, "T1:26000": taxable_income}
    lines.update({f"T1:{line}": amount for line, amount in {**income, **deductions}.items() if amount})
    if repayment:
        lines["T1:23400"] = before_repayment
        lines["T1:23500"] = lines["T1:42200"] = repayment
    if loss_deduction:
        lines["T1:25300"] = loss_deduction
    lines.update({f"T1:{line}": amount for line, amount in amounts.items() if amount})
    lines["T1:33500"] = credit_base
    lines["T1:33800"] = amount_credit
    if gift_credit:
        lines["T1:34900"] = gift_credit
    if top_up:
        lines["T1:34990"] = top_up
    lines["T1:35000"] = credits
    lines["T1:40400"] = gross_tax
    if dividend_credit:
        lines["T1:40425"] = dividend_credit
    if applied:
        lines["T1:40427"] = applied
    lines["T1:42900"] = regular
    if excess:
        lines["T1:41700"] = tax
    lines["T1:42000"] = tax
    return T1Return(
        net_income=net_income,
        taxable_income=taxable_income,
        net_income_before_repayment=before_repayment,
        recovery_tax=repayment,
        eligible_pension=max(0.0, eligible),
        employment=facts.employment,
        contribution_credit_base=contributions,
        gifts_first_tier=first_tier,
        gifts_above=above,
        eligible_dividends=eligible_dividends,
        other_dividends=other_dividends,
        tax=tax,
        credits_used=gross_tax - regular,
        marginal_rate=statutory_rate(taxable_income, law.brackets) if tax > 0 else 0.0,
        minimum_tax_applied=applied,
        minimum_tax_excess=excess,
        capital_losses_applied=loss_deduction / inclusion if loss_deduction else 0.0,
        child_care=child_care,
        lines=dict(sorted(lines.items())),
    )


def _gifts(facts: T1Facts, net_income: float, taxable_income: float, law: CAFederalYear):
    """Schedule 9: the first tier of gifts claimed, the rest, the credit on both, and the credit on the first tier.

    The claim is limited to a share of net income. Above the first tier the higher rate applies to the extent of
    taxable income in the top bracket."""
    whole = facts.final or facts.gifts_to_whole_income
    limit = law.charitable_final_income_limit_pct if whole else law.charitable_income_limit_pct
    claimed = min(facts.gifts, pct(limit) * net_income)
    first_tier = min(claimed, law.charitable_first_tier)
    above = claimed - first_tier
    top_bracket = law.brackets[-1][0]
    at_high_rate = min(above, max(0.0, taxable_income - top_bracket))
    first_credit = first_tier * pct(law.lowest_rate_pct)
    credit = (
        first_credit
        + at_high_rate * pct(law.charitable_high_income_rate_pct)
        + (above - at_high_rate) * pct(law.charitable_top_rate_pct)
    )
    return first_tier, above, credit, first_credit


def _top_up(credit: float, law: CAFederalYear) -> float:
    """The top-up tax credit (line 34990): keeps the credits on amounts above the first bracket at the rate they had
    before the lowest rate fell. ``credit`` is line 33800 and the credit on the first tier of gifts."""
    if law.top_up_rate_pct is None:
        return 0.0
    first_bracket = law.brackets[0][1] * pct(law.lowest_rate_pct)
    return max(0.0, credit - first_bracket) * (law.top_up_rate_pct / law.lowest_rate_pct - 1)


def _minimum_amount(
    taxable_income: float,
    *,
    untaxed_gains: float,
    deductions: float,
    gross_ups: float,
    amount_credit: float,
    gift_credit: float,
    law: CAFederalYear,
) -> float:
    """The minimum amount (Form T691, Part 1): a flat rate on adjusted taxable income above the exemption, less part of
    the credits. Capital gains count in full, dividends as paid, and part of the listed ``deductions`` (child care and
    CPP: lines 21400, 22200 and 22215 of the return) is added back."""
    adjusted = taxable_income + untaxed_gains + pct(law.amt_deduction_disallowed_pct) * deductions - gross_ups
    tax = pct(law.amt_rate_pct) * max(0.0, adjusted - law.amt_exemption)
    credits = pct(law.amt_credit_pct) * amount_credit + pct(law.amt_charitable_credit_pct) * gift_credit
    return max(0.0, tax - credits)


def transferable_amount(unused_from: float, taxable_income: float, own_amounts: float) -> float:
    """Schedule 2 and Ontario's: the age and pension amounts (``unused_from``) a spouse does not need, given their
    taxable income (or its first-bracket equivalent) and the amounts they use first."""
    return max(0.0, unused_from - max(0.0, taxable_income - own_amounts))
