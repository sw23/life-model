# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How much of the gifts to charities a return claims (T1 line 34900).

A person chooses what to claim, and what they leave can be claimed on the next five returns (Pamphlet P113, "Carrying forward
tax credits"). :func:`claimed_gifts` is the least that brings the year's federal and Ontario tax as low as all of the gifts
would: a gift that saves nothing this year is left for a later one.
"""

from dataclasses import replace

from .config import CATaxYear
from .on428 import ontario_return
from .t1 import CoupleTerms, T1Facts, federal_return, pct

__all__ = ["claimed_gifts"]

#: How close the search comes to the claim: a hundredth of a cent.
_CLOSE = pct(1) / 100


def claimed_gifts(facts: T1Facts, terms: CoupleTerms, law: CATaxYear) -> float:
    """What the return of ``facts`` on ``terms`` claims of ``facts.gifts``."""

    def tax(gifts: float) -> float:
        claimed = replace(facts, gifts=gifts)
        federal = federal_return(claimed, terms, law.federal, law.pensions)
        return federal.tax + ontario_return(claimed, terms, federal, law.federal.senior_age, law.ontario).tax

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
