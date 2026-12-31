# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a couple's two Canadian returns settle between them (feature ``federal_tax``, the household pass).

Each spouse files their own return, but six things cross between the two: eligible pension income split by election
(Form T1032), the spouse amount (line 30300), the unused age and pension amounts (Schedule 2 and Ontario's), who claims the
children's amounts and care, the home buyers' amount, and the tests on the couple's income. :func:`couple_terms` settles them for one split, and :func:`settle_couple` picks the split:
the one the couple elected, or, for ``auto``, the whole percent (from either spouse) that gives the lowest combined tax.

In the year one of them dies the pension split, the spouse amount and the transfers are still a couple's, but Ontario's credits
take each of the two as single (Form ON428, the tax reduction; Schedule ON428-A; Schedule ON479-A, whose supporting person is one
who lived with the claimant in the next year): the low-income and child care credits go by the person's own income, and either
one, not both, may claim the reduction for the children. The one whose tax it reduces more does.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace

from .config import CATaxYear
from .home_buyers import share
from .on428 import ontario_age_amount, ontario_return
from .t1 import (
    CoupleTerms,
    T1Facts,
    eligible_at_any_age,
    eligible_pension_income,
    federal_return,
    pct,
    transferable_amount,
)

__all__ = ["CoupleReturns", "couple_terms", "settle_couple"]

#: Combined taxes closer than half a cent are the same: the smaller split is kept.
_SAME_TAX = pct(1) / 2


@dataclass(frozen=True)
class CoupleReturns:
    """The two spouses' terms for one split, and the combined tax they give."""

    terms: tuple[CoupleTerms, CoupleTerms]
    tax: float


def couple_terms(facts: "tuple[T1Facts, T1Facts]", giver: int, amount: float, law: CATaxYear) -> CoupleReturns:
    """The terms of both spouses when the one at index ``giver`` moves ``amount`` of eligible pension income to the
    other, with the combined federal and Ontario tax, OAS repaid included."""
    receiver = 1 - giver
    eligible = amount
    if facts[receiver].age < law.federal.senior_age:
        # Only what is eligible at any age supports the pension income amount of a younger receiver (T1032, note 1).
        supports = eligible_at_any_age(facts[giver]) * facts[giver].split_share
        eligible = min(amount, pct(law.federal.pension_split_max_pct) * supports)
    split = [CoupleTerms(), CoupleTerms()]
    if amount:
        split[giver] = CoupleTerms(split_out=amount)
        split[receiver] = CoupleTerms(split_in=amount, split_in_eligible=eligible)
    # Neither claims an eligible dependant, and the lower net income before the deduction claims child care expenses.
    split = [
        replace(one, claims_eligible_dependant=False, claims_child_care=False, home_buyers_claim=0.0) for one in split
    ]
    first = [federal_return(facts[i], split[i], law.federal, law.pensions) for i in (0, 1)]
    higher = 0 if first[0].net_income >= first[1].net_income else 1
    lower = 1 - higher
    if facts[lower].child_care_expenses:
        split[lower] = replace(split[lower], claims_child_care=True)
        first[lower] = federal_return(facts[lower], split[lower], law.federal, law.pensions)

    # Either spouse may claim what the other does not need, whoever has more income. What a spouse needs does not depend
    # on what they receive, so the two do not go around in a circle.
    unused = [_unused_amounts(facts[i], first[i], law) for i in (0, 1)]
    ended = facts[0].final or facts[1].final
    terms = [
        replace(
            split[i],
            spouse_net_income=None if ended else first[1 - i].net_income,
            claims_dependants=i == higher,
            transferred=unused[1 - i][0],
            ontario_transferred=unused[1 - i][1],
        )
        for i in (0, 1)
    ]
    # Only one of the two may claim the spouse amount.
    terms[higher] = replace(terms[higher], spouse_amount_income=first[lower].net_income)
    # A survivor has the larger of the spouse amount and the amount for an eligible dependant in the year of the death.
    for i in (0, 1):
        child, spouse = facts[i].eligible_dependant_income, terms[i].spouse_amount_income
        if facts[i].widowed and child is not None and (spouse is None or child < spouse):
            terms[i] = replace(terms[i], spouse_amount_income=None, claims_eligible_dependant=True)
    amounts = (facts[0].home_buyers_amount, facts[1].home_buyers_amount)
    if any(amounts):
        rate = pct(law.federal.lowest_rate_pct)
        taxes = [federal_return(facts[i], terms[i], law.federal, law.pensions).tax for i in (0, 1)]
        claims = share(amounts, (taxes[0] / rate, taxes[1] / rate), higher)
        terms = [replace(terms[i], home_buyers_claim=claims[i]) for i in (0, 1)]
    best = _figured(facts, terms, law)
    if ended and facts[0].dependants:
        survivor = 1 if facts[0].final else 0
        for who in (survivor, 1 - survivor):
            found = _figured(facts, [replace(terms[i], claims_dependants=i == who) for i in (0, 1)], law)
            if who == survivor or found.tax < best.tax - _SAME_TAX:
                best = found
    return best


def _figured(facts: "tuple[T1Facts, T1Facts]", terms: "list[CoupleTerms]", law: CATaxYear) -> CoupleReturns:
    """The two returns on ``terms``, with their combined tax."""
    tax = 0.0
    for one, own in zip(facts, terms, strict=True):
        federal = federal_return(one, own, law.federal, law.pensions)
        ontario = ontario_return(one, own, federal, law.federal.senior_age, law.ontario)
        tax += federal.tax + federal.recovery_tax
        tax += ontario.tax + ontario.health_premium - ontario.child_care_credit
    return CoupleReturns((terms[0], terms[1]), tax)


def _unused_amounts(facts: T1Facts, federal, law: CATaxYear) -> tuple[float, float]:
    """The federal and Ontario age and pension amounts a spouse does not need (Schedule 2, line 13)."""
    lines = federal.lines
    amounts = lines.get("T1:30100", 0.0) + lines.get("T1:31400", 0.0)
    own = lines["T1:30000"] + federal.contribution_credit_base + lines.get("T1:31260", 0.0)
    ontario = law.ontario
    ontario_amounts = ontario_age_amount(facts, federal.net_income, law.federal.senior_age, ontario) + min(
        ontario.pension_income_amount, federal.eligible_pension
    )
    ontario_own = ontario.basic_personal_amount + federal.contribution_credit_base
    return (
        transferable_amount(amounts, federal.taxable_income, own),
        transferable_amount(ontario_amounts, federal.taxable_income, ontario_own),
    )


def settle_couple(facts: "tuple[T1Facts, T1Facts]", elections: tuple, law: CATaxYear) -> CoupleReturns:
    """The couple's terms under their ``pension_split`` ``elections`` (one value per spouse, for the pension that spouse
    received: ``"auto"``, ``"none"`` or the percent to split). Only one of the two may split in a year, so a stated
    percent leaves out the other direction."""
    best = couple_terms(facts, 0, 0.0, law)
    for giver, amount in _splits(facts, elections, law):
        found = couple_terms(facts, giver, amount, law)
        if found.tax < best.tax - _SAME_TAX or elections[giver] not in ("auto", "none"):
            best = found
    return best


def _splits(facts, elections, law: CATaxYear) -> "Iterator[tuple[int, float]]":
    """The splits to try besides none, as ``(giver, amount)``."""
    stated = [i for i in (0, 1) if elections[i] not in ("auto", "none")]
    if stated:
        giver = stated[0]
        share = min(float(elections[giver]), law.federal.pension_split_max_pct)
        yield giver, pct(share) * eligible_pension_income(facts[giver], law.federal) * facts[giver].split_share
        return
    for giver in (0, 1):
        pension = eligible_pension_income(facts[giver], law.federal) * facts[giver].split_share
        if elections[giver] == "none" or pension <= 0:
            continue
        for share in range(1, int(law.federal.pension_split_max_pct) + 1):
            yield giver, pct(share) * pension
