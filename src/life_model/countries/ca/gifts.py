# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How much of the gifts to charities a return claims (T1 line 34900).

A person chooses what to claim, and what they leave can be claimed on the next five returns (Pamphlet P113, "Carrying forward
tax credits"). :func:`claimed_gifts` is the least that brings the year's federal and Ontario tax as low as all of the gifts
would: a gift that saves nothing this year is left for a later one.

After a death there is no later return. The last one claims gifts up to the whole net income, and "any excess can be claimed on
the return for the preceding year up to 100% of the deceased individual's net income for that year" (P113, "Gifts in the year of
death"): :func:`saved_the_year_before` is what that gives back.
"""

from dataclasses import replace

from .config import CATaxYear
from .on428 import ontario_return
from .t1 import CoupleTerms, T1Facts, federal_return, pct

__all__ = ["claimed_gifts", "saved_the_year_before"]

#: How close the search comes to the claim: a hundredth of a cent.
_CLOSE = pct(1) / 100


def _tax(facts: T1Facts, terms: CoupleTerms, law: CATaxYear, gifts: float) -> float:
    """The federal and Ontario tax of the return of ``facts`` when it claims ``gifts``."""
    claimed = replace(facts, gifts=gifts)
    federal = federal_return(claimed, terms, law.federal, law.pensions)
    return federal.tax + ontario_return(claimed, terms, federal, law.federal.senior_age, law.ontario).tax


def claimed_gifts(facts: T1Facts, terms: CoupleTerms, law: CATaxYear) -> float:
    """What the return of ``facts`` on ``terms`` claims of ``facts.gifts``."""

    def tax(gifts: float) -> float:
        return _tax(facts, terms, law, gifts)

    if facts.gifts <= 0:
        return 0.0
    whole = federal_return(facts, terms, law.federal, law.pensions)
    most = whole.gifts_first_tier + whole.gifts_above  # the income limit
    least_tax = tax(most)
    if least_tax > 0 or most <= 0:
        return most  # the last of it saves tax too: the credit has no end but a tax of zero
    if tax(0.0) <= least_tax:
        return 0.0
    below, enough = 0.0, most
    while enough - below > _CLOSE:
        middle = (below + enough) / 2
        if tax(middle) <= least_tax:
            enough = middle
        else:
            below = middle
    return enough


def saved_the_year_before(facts: T1Facts, terms: CoupleTerms, law: CATaxYear, left: float) -> float:
    """The tax that ``left``, the gifts the last return does not claim, takes off the return of the year before: the one of
    ``facts``, whose ``gifts`` are what it claimed, on ``terms`` and that year's ``law``. (Where the claim makes that return's
    minimum tax larger, what it adds to the minimum tax carried into the last return is not used.)"""
    if left <= 0:
        return 0.0
    whole = replace(facts, gifts_to_whole_income=True)
    return max(0.0, _tax(facts, terms, law, facts.gifts) - _tax(whole, terms, law, facts.gifts + left))
