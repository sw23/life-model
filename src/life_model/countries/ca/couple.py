# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a couple's two Canadian returns settle between them (feature ``federal_tax``, the household pass).

Each spouse files their own return, but six things cross between the two: eligible pension income split by election
(Form T1032), the spouse amount (line 30300), the unused age and pension amounts (Schedule 2 and Ontario's), who claims the
children's amounts and care, the home buyers' amount, and the tests on the couple's income. :func:`couple_terms` settles
them for one split, and :func:`settle_couple` picks the split: the one the couple elected, or, for ``auto``, the whole
percent (from either spouse) that gives the lowest combined tax.

In the year one of them dies the pension split, the spouse amount and the transfers are still a couple's, but Ontario's credits
take each of the two as single (Form ON428, the tax reduction; Schedule ON428-A; Schedule ON479-A, whose supporting person is one
who lived with the claimant in the next year): the low-income and child care credits go by the person's own income, and either
one, not both, may claim the reduction for the children. The one whose tax it reduces more does. Child care is claimed
by each of them as the only one supporting the children (Form T778, "Other situations"): the last return has the care
paid by the death, the survivor's the year's, and neither has what the other claims. Whoever claims first is the one
that gives the lower combined tax.

A survivor who marries again in the year has a spouse at its end, the new one, so theirs is a couple's return with that
one, and :func:`settle_after_remarriage` figures what the last return of the one who died can still claim.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace

from .config import CATaxYear
from .home_buyers import share
from .on428 import ontario_age_amount, ontario_return
from .t1 import (
    CoupleTerms,
    T1Facts,
    T1Return,
    eligible_at_any_age,
    eligible_pension_income,
    federal_return,
    pct,
    transferable_amount,
)

__all__ = ["CoupleReturns", "couple_terms", "settle_after_remarriage", "settle_couple"]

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
    # Neither claims an eligible dependant.
    split = [
        replace(one, claims_eligible_dependant=False, claims_child_care=False, home_buyers_claim=0.0) for one in split
    ]
    before = [federal_return(facts[i], split[i], law.federal, law.pensions) for i in (0, 1)]
    higher = 0 if before[0].net_income >= before[1].net_income else 1
    best = None
    for claims in _child_care_claims(facts, split, before, law):
        found = _with_the_rest(facts, claims, before, higher, law)
        if best is None or found.tax < best.tax - _SAME_TAX:
            best = found
    assert best is not None
    return best


def _child_care_claims(
    facts, split: "list[CoupleTerms]", before: "list[T1Return]", law: CATaxYear
) -> "list[list[CoupleTerms]]":
    """The ways to claim the child care expenses. The lower net income does, that before the deduction and the OAS
    repayment (Form T778, "Net income"; ``before``: the returns without the deduction); in the year of a death both do,
    the one or the other first."""
    if not any(one.child_care_expenses for one in facts):
        return [split]
    if not _ended(facts):
        lower = 1 if before[0].net_income_before_repayment >= before[1].net_income_before_repayment else 0
        return [[replace(split[i], claims_child_care=i == lower) for i in (0, 1)]]
    paid = max(one.child_care_expenses for one in facts)
    died = 1 - _survivor(facts)
    ways = []
    for first in (died, 1 - died):
        claims = [replace(one, claims_child_care=True) for one in split]
        claimed = federal_return(facts[first], claims[first], law.federal, law.pensions).child_care
        claims[1 - first] = replace(claims[1 - first], child_care_left=_left_of(paid, claimed))
        ways.append(claims)
    return ways


def _left_of(paid: float, claimed: float) -> float:
    """What is left of ``paid``; less than half a cent is the rounding of the arithmetic."""
    left = paid - claimed
    return left if left >= _SAME_TAX else 0.0


def _ended(facts) -> bool:
    """Whether a death ended the marriage in the year."""
    return facts[0].final or facts[1].final


def _survivor(facts) -> int:
    """The index of the one whose spouse died, in the year of a death (they may have died after them)."""
    return 1 if facts[1].widowed or not facts[1].final else 0


def _with_the_rest(
    facts, split: "list[CoupleTerms]", before: "list[T1Return]", higher: int, law: CATaxYear
) -> CoupleReturns:
    """The terms with the pension ``split`` and the child care claimed, and everything else settled. ``before`` are the
    returns without child care, and ``higher`` the index of the one with the higher net income."""
    lower, ended = 1 - higher, _ended(facts)
    first = [
        federal_return(facts[i], split[i], law.federal, law.pensions) if split[i].claims_child_care else before[i]
        for i in (0, 1)
    ]
    terms = [
        replace(
            split[i],
            spouse_net_income=None if ended else first[1 - i].net_income,
            spouse_repayment=0.0 if ended else first[1 - i].recovery_tax,
            claims_dependants=i == higher,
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

    # Either spouse may claim what the other does not need, whoever has more income. What a spouse needs does not depend
    # on what they receive, so the two do not go around in a circle. The home buyers' amount is among the amounts they
    # use first, so it is claimed before.
    amounts = (facts[0].home_buyers_amount, facts[1].home_buyers_amount)
    if any(amounts):
        useful = [_useful(facts[i], terms[i], law) for i in (0, 1)]
        claims = share(amounts, (useful[0], useful[1]), higher)
        terms = [replace(terms[i], home_buyers_claim=claims[i]) for i in (0, 1)]
    unused = [_unused_amounts(facts[i], first[i], claims, law) for i, claims in enumerate(_home_claims(terms))]
    terms = [replace(terms[i], transferred=unused[1 - i][0], ontario_transferred=unused[1 - i][1]) for i in (0, 1)]
    best = _figured(facts, terms, law)
    if ended and facts[0].dependants:
        survivor = _survivor(facts)
        for who in (survivor, 1 - survivor):
            found = _figured(facts, [replace(terms[i], claims_dependants=i == who) for i in (0, 1)], law)
            if who == survivor or found.tax < best.tax - _SAME_TAX:
                best = found
    return best


def _home_claims(terms: "list[CoupleTerms]") -> "list[float]":
    return [one.home_buyers_claim or 0.0 for one in terms]


def _useful(facts: T1Facts, terms: CoupleTerms, law: CATaxYear) -> float:
    """The most of the home buyers' amount that saves a spouse tax, or leaves the other their age and pension
    amounts."""
    federal = federal_return(facts, terms, law.federal, law.pensions)
    needed = _movable(federal) - _unused_amounts(facts, federal, 0.0, law)[0]
    return federal.tax / pct(law.federal.lowest_rate_pct) + needed


def _movable(federal: T1Return) -> float:
    """The federal amounts that can go to the spouse: age and pension income."""
    return federal.lines.get("T1:30100", 0.0) + federal.lines.get("T1:31400", 0.0)


def _figured(facts: "tuple[T1Facts, T1Facts]", terms: "list[CoupleTerms]", law: CATaxYear) -> CoupleReturns:
    """The two returns on ``terms``, with their combined tax."""
    tax = 0.0
    for one, own in zip(facts, terms, strict=True):
        federal = federal_return(one, own, law.federal, law.pensions)
        ontario = ontario_return(one, own, federal, law.federal.senior_age, law.ontario)
        tax += federal.tax + federal.recovery_tax
        tax += ontario.tax + ontario.health_premium - ontario.child_care_credit
    return CoupleReturns((terms[0], terms[1]), tax)


def _unused_amounts(facts: T1Facts, federal: T1Return, home_claim: float, law: CATaxYear) -> tuple[float, float]:
    """The federal and Ontario age and pension amounts a spouse does not need (Schedule 2, line 13), when they claim
    ``home_claim`` of the home buyers' amount: line 96 of the T1 has it with the contributions and the employment
    amount. Ontario has no such amount."""
    lines, amounts = federal.lines, _movable(federal)
    own = lines["T1:30000"] + federal.contribution_credit_base + lines.get("T1:31260", 0.0) + home_claim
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


def settle_after_remarriage(
    died: "tuple[T1Facts | None, T1Facts | None]", facts: "tuple[T1Facts, T1Facts]", elections: tuple, law: CATaxYear
) -> "tuple[list[CoupleTerms | None], CoupleReturns]":
    """The terms of a couple who married in the year a spouse of theirs ``died`` (each one's, or None), who settle their
    returns as any couple under their ``elections``, and those of the last returns.

    A last return claims the care paid by the death, the spouse amount for the survivor (on their income of the year), the
    survivor's unused amounts unless the new spouse has them, and a home buyers' amount that neither of the couple could claim.
    The survivor claims what lowers their tax more of the late spouse's unused amounts and the new one's (Schedule 2 takes one
    spouse's), and the spouse amount for the late spouse when they claim it for nobody else.

    That the late spouse and the new one may both claim the spouse amount for the survivor follows a CRA letter, document
    2003-0050255 of January 9, 2004, known here from a published summary, which says that it may not be the CRA's current
    position. The CRA's current guide (line 30300) does not address a death and a remarriage in one year. That the survivor may
    choose between the late spouse's unused amounts and the new one's is an inference: the guide's page for the return of
    somebody who died lets the survivor have those amounts and does not mention a remarriage. Pension is split in one marriage only (Form T1032: "only one joint election can be made for a tax year"), the
    one at the end of the year."""
    lasts: list[CoupleTerms | None] = [None, None]
    claimed = 0.0
    for i, one in enumerate(died):
        if one is None:
            continue
        if facts[0].home_buyers_amount or facts[1].home_buyers_amount:
            one = replace(one, home_buyers_amount=0.0)
        last = couple_terms((one, replace(facts[i], child_care_expenses=0.0)), 0, 0.0, law).terms[0]
        claimed += federal_return(one, last, law.federal, law.pensions).child_care
        lasts[i] = replace(last, claims_dependants=False)
    pair = [replace(one, child_care_expenses=_left_of(one.child_care_expenses, claimed)) for one in facts]
    settled = settle_couple((pair[0], pair[1]), elections, law)
    # When one of the couple died too, one's terms already have what the other's return leaves.
    first, second = (
        replace(terms, child_care_left=one.child_care_expenses) if terms.child_care_left is None else terms
        for terms, one in zip(settled.terms, pair, strict=True)
    )
    settled = CoupleReturns((first, second), settled.tax)
    for i, last in enumerate(lasts):
        if last is None:
            continue
        one = died[i]
        assert one is not None
        mine, theirs = settled.terms[i], settled.terms[1 - i]
        left = federal_return(pair[i], mine, law.federal, law.pensions)
        unused = (0.0, 0.0)
        if not theirs.transferred and not theirs.ontario_transferred:
            unused = _unused_amounts(pair[i], left, mine.home_buyers_claim or 0.0, law)
        income = None if last.spouse_amount_income is None else left.net_income
        lasts[i] = replace(last, spouse_amount_income=income, transferred=unused[0], ontario_transferred=unused[1])
        settled = _with_the_late_spouse(settled, i, (pair[0], pair[1]), one, last, law)
    return lasts, settled


def _with_the_late_spouse(
    settled: CoupleReturns,
    i: int,
    facts: "tuple[T1Facts, T1Facts]",
    late: T1Facts,
    last: CoupleTerms,
    law: CATaxYear,
) -> CoupleReturns:
    """``settled``, the terms of a survivor (at index ``i``) and their new spouse, with what the survivor can claim for the
    ``late`` spouse, whose return is on the terms ``last``, where that lowers the tax."""
    figured = federal_return(late, last, law.federal, law.pensions)
    transferred, ontario = _unused_amounts(late, figured, last.home_buyers_claim or 0.0, law)
    mine = settled.terms[i]
    if mine.spouse_amount_income is None and last.spouse_amount_income is None and not mine.claims_eligible_dependant:
        mine = replace(mine, spouse_amount_income=figured.net_income)
    for terms in (mine, replace(mine, transferred=transferred, ontario_transferred=ontario)):
        both = [terms if k == i else settled.terms[k] for k in (0, 1)]
        found = _figured(facts, both, law)
        if found.tax < settled.tax - _SAME_TAX:
            settled = found
    return settled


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
