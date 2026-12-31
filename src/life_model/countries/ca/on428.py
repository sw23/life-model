# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Ontario part of a Canadian return (feature ``ontario_tax``): Form ON428 as arithmetic.

:func:`ontario_return` figures the form from the federal part (:class:`~life_model.countries.ca.t1.T1Return`), the
person's :class:`~life_model.countries.ca.t1.T1Facts` and :class:`~life_model.countries.ca.t1.CoupleTerms`, and the
year's :class:`~life_model.countries.ca.config.CAOntarioYear`, in the form's order: tax and non-refundable credits, the
minimum tax carryover, the surtax (figured before the dividend tax credit), the dividend tax credit, the additional tax
for minimum tax purposes, the Ontario tax reduction, the low-income (LIFT) credit and the Ontario Health Premium. Form
ON479's refundable child care tax credit (CARE) is figured with it.

Line keys are the form's own numbers where a line has one (``ON428:61500``) and a name where it has not
(``ON428:surtax``)."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from ...tax.brackets import apply_brackets
from .children import child_care_rate
from .config import CAOntarioYear
from .t1 import CoupleTerms, T1Facts, T1Return, claims_dependant, pct, reduced_amount, rows, statutory_rate

__all__ = ["OntarioReturn", "health_premium", "ontario_return", "surtax"]


@dataclass(frozen=True)
class OntarioReturn:
    """The Ontario part of a return."""

    #: Ontario tax without the health premium.
    tax: float
    #: The Ontario Health Premium.
    health_premium: float
    #: The non-refundable credits, the dividend credit, the reduction and the LIFT credit that reduced the tax.
    credits_used: float
    #: The statutory rate of the next dollar with the surtax on it, percent (0 when no tax is payable).
    marginal_rate: float
    #: The refundable child care tax credit (CARE).
    child_care_credit: float = 0.0
    lines: Mapping[str, float] = field(default_factory=dict)


def surtax(tax: float, law: CAOntarioYear) -> float:
    """The surtax on Ontario ``tax`` (lines 66 to 68): each tier's percent of the tax above its threshold."""
    return sum(pct(rate) * max(0.0, tax - above) for above, rate in law.surtax_tiers)


def health_premium(taxable_income: float, law: CAOntarioYear) -> float:
    """The Ontario Health Premium (line 89): each step rises from its base by its percent of the income above its
    start, to its maximum."""
    premium = 0.0
    for start, base, rate, maximum in law.health_premium:
        if taxable_income > start:
            premium = min(maximum, base + pct(rate) * (taxable_income - start))
    return premium


def ontario_age_amount(facts: T1Facts, net_income: float, senior_age: int, law: CAOntarioYear) -> float:
    """Ontario's age amount (line 58080)."""
    if facts.age < senior_age:
        return 0.0
    return reduced_amount(law.age_amount, net_income, law.age_amount_threshold, law.age_amount_reduction_pct)


def ontario_return(
    facts: T1Facts, terms: CoupleTerms, federal: T1Return, senior_age: int, law: CAOntarioYear
) -> OntarioReturn:
    """The Ontario part of the return (see the module docstring)."""
    net_income, taxable_income = federal.net_income, federal.taxable_income
    amounts = {
        "58040": law.basic_personal_amount,
        "58080": ontario_age_amount(facts, net_income, senior_age, law),
        "58120": _spouse_amount(terms.spouse_amount_income, law),
        "58160": _spouse_amount(facts.eligible_dependant_income if claims_dependant(facts, terms) else None, law),
        "contributions": federal.contribution_credit_base,
        "58360": min(law.pension_income_amount, federal.eligible_pension),
        "58640": terms.ontario_transferred,
    }
    credit_base = sum(amounts.values())
    gift_credit = federal.gifts_first_tier * pct(law.charitable_first_tier_rate_pct) + federal.gifts_above * pct(
        law.charitable_top_rate_pct
    )
    credits = credit_base * pct(law.lowest_rate_pct) + gift_credit
    dividend_credit = federal.eligible_dividends * pct(
        law.eligible_dividend_credit_pct
    ) + federal.other_dividends * pct(law.non_eligible_dividend_credit_pct)

    gross_tax = apply_brackets(taxable_income, rows(law.brackets))
    after_credits = max(0.0, gross_tax - credits)
    carryover = min(
        max(0.0, after_credits - dividend_credit), pct(law.amt_pct_of_federal) * federal.minimum_tax_applied
    )
    base = after_credits - carryover
    base_surtax = surtax(base, law)
    after_dividends = max(0.0, base + base_surtax - dividend_credit)
    additional = pct(law.amt_pct_of_federal) * federal.minimum_tax_excess
    if additional:
        # The surtax the additional tax brings (Worksheet ON428, line 72).
        additional += surtax(base + additional, law) - base_surtax
    before_reduction = after_dividends + additional

    reduction = 0.0
    if not additional:
        dependants = facts.dependants if terms.claims_dependants else 0
        reduction_base = law.tax_reduction_basic + dependants * law.tax_reduction_per_dependant
        reduction = min(before_reduction, max(0.0, 2 * reduction_base - before_reduction))
    after_reduction = before_reduction - reduction
    lift = min(after_reduction, _lift_credit(facts, terms, net_income, law))
    tax = after_reduction - lift
    premium = health_premium(taxable_income, law)
    # Schedule ON479-A, lines 1 to 5: for each of the two, net income before the child care deduction and the OAS
    # repayment.
    family_income = net_income + federal.child_care + federal.recovery_tax
    family_income += (terms.spouse_net_income or 0.0) + terms.spouse_repayment
    care_credit = pct(child_care_rate(family_income, law)) * federal.child_care

    lines = {"ON428:tax_on_taxable_income": gross_tax}
    lines.update({f"ON428:{line}": amount for line, amount in amounts.items() if amount})
    lines["ON428:58800"] = credit_base
    lines["ON428:61500"] = credits
    named = {
        "58969": gift_credit,
        "61540": carryover,
        "surtax": base_surtax,
        "61520": dividend_credit,
        "additional_minimum_tax": additional,
        "tax_reduction": reduction,
        "62140": lift,
        "health_premium": premium,
    }
    lines.update({f"ON428:{line}": amount for line, amount in named.items() if amount})
    lines["T1:42800"] = tax + premium
    if care_credit:
        lines["ON479:63050"] = care_credit
    rate = 0.0
    if tax > 0:
        on_surtax = sum(tier for above, tier in law.surtax_tiers if base > above)
        rate = statutory_rate(taxable_income, law.brackets) * (1 + pct(on_surtax))
    return OntarioReturn(
        tax=tax,
        health_premium=premium,
        credits_used=max(0.0, gross_tax + base_surtax + additional - tax),
        marginal_rate=rate,
        child_care_credit=care_credit,
        lines=lines,
    )


def _spouse_amount(income: float | None, law: CAOntarioYear) -> float:
    """The spouse amount (line 58120), or the equal amount for an eligible dependant (58160), for one with net ``income``;
    None: nobody is claimed."""
    if income is None:
        return 0.0
    return min(law.spouse_amount, max(0.0, law.spouse_amount + law.spouse_amount_threshold - income))


def _lift_credit(facts: T1Facts, terms: CoupleTerms, net_income: float, law: CAOntarioYear) -> float:
    """The low-income individuals and families tax credit (Schedule ON428-A) before it is limited to the tax: a percent
    of employment income to a maximum, less a percent of the larger excess of the person's or the couple's income."""
    credit = min(law.lift_maximum, pct(law.lift_employment_income_rate_pct) * max(0.0, facts.employment))
    excess = max(0.0, net_income - law.lift_individual_threshold)
    if terms.spouse_net_income is not None:
        excess = max(excess, net_income + terms.spouse_net_income - law.lift_family_threshold)
    return max(0.0, credit - pct(law.lift_reduction_pct) * excess)
