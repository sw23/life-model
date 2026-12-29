# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Treasury's actuarial tables for one life, which give the untaxed share of an annuity's payments (IRC §72(b)(1)
and (c)(3)(A): the expected return is figured "with reference to actuarial tables prescribed by the Secretary").

:func:`exclusion_ratio` is what the U.S. tax system answers for a contract (``TaxSystem.annuity_exclusion_ratio``). The
tables do not depend on sex, and are for money paid in after June 30, 1986. Joint contracts have tables of their own
(VI), which are not here.
"""

import math
from typing import Any

from ...insurance.annuity import AnnuityPayoutType, PayoutTerms

__all__ = [
    "EXPECTED_RETURN_MULTIPLES",
    "exclusion_ratio",
    "expected_return_multiple",
    "refund_feature_percent",
    "temporary_multiple",
]

#: The first and last ages of the tables.
_FIRST_AGE, _LAST_AGE = 5, 115

#: Table V, "Ordinary Life Annuities One Life - Expected Return Multiples", by age from 5: the years of payments expected.
# vintage: T.D. 8115 (1986), in force in the eCFR of 2026-12-01, source: Treas. Reg. §1.72-9, Table V
# (https://www.ecfr.gov/current/title-26/section-1.72-9)
# fmt: off
EXPECTED_RETURN_MULTIPLES = (
    76.6, 75.6, 74.7, 73.7, 72.7, 71.7, 70.7, 69.7, 68.8, 67.8,  # 5
    66.8, 65.8, 64.8, 63.9, 62.9, 61.9, 60.9, 59.9, 59.0, 58.0,  # 15
    57.0, 56.0, 55.1, 54.1, 53.1, 52.2, 51.2, 50.2, 49.3, 48.3,  # 25
    47.3, 46.4, 45.4, 44.4, 43.5, 42.5, 41.5, 40.6, 39.6, 38.7,  # 35
    37.7, 36.8, 35.9, 34.9, 34.0, 33.1, 32.2, 31.3, 30.4, 29.5,  # 45
    28.6, 27.7, 26.8, 25.9, 25.0, 24.2, 23.3, 22.5, 21.6, 20.8,  # 55
    20.0, 19.2, 18.4, 17.6, 16.8, 16.0, 15.3, 14.6, 13.9, 13.2,  # 65
    12.5, 11.9, 11.2, 10.6, 10.0, 9.5, 8.9, 8.4, 7.9, 7.4,  # 75
    6.9, 6.5, 6.1, 5.7, 5.3, 5.0, 4.7, 4.4, 4.1, 3.9,  # 85
    3.7, 3.4, 3.2, 3.0, 2.8, 2.7, 2.5, 2.3, 2.1, 1.9,  # 95
    1.8, 1.6, 1.4, 1.3, 1.1, 1.0, 0.9, 0.8, 0.7, 0.6,  # 105
    0.5,  # 115
)

#: The survivors at each age from 5 of the 1,000,000 alive at 5, on which the tables rest.
# vintage: T.D. 8115 (1986), in force in the eCFR of 2026-12-01, source: Treas. Reg. §1.72-7(c)(1), the table of l(x)
# (https://www.ecfr.gov/current/title-26/section-1.72-7)
_SURVIVORS = (
    1000000.0, 999729.0, 999493.0, 999284.0, 999069.0, 998849.0, 998620.0, 998382.0,  # 5
    998135.0, 997876.0, 997606.0, 997322.0, 997025.0, 996714.0, 996387.0, 996044.0,  # 13
    995684.0, 995304.0, 994905.0, 994484.0, 994041.0, 993573.0, 993080.0, 992563.0,  # 21
    992024.0, 991461.0, 990876.0, 990269.0, 989638.0, 988984.0, 988303.0, 987593.0,  # 29
    986846.0, 986055.0, 985210.0, 984298.0, 983310.0, 982230.0, 981046.0, 979742.0,  # 37
    978302.0, 976709.0, 974945.0, 972992.0, 970832.0, 968447.0, 966000.0, 963313.0,  # 45
    960375.0, 957175.0, 953705.0, 949954.0, 945912.0, 941568.0, 936908.0, 931903.0,  # 53
    926451.0, 920540.0, 914090.0, 907011.0, 899221.0, 890428.0, 880797.0, 870298.0,  # 61
    858904.0, 846565.0, 832316.0, 816861.0, 800078.0, 781837.0, 762012.0, 740743.0,  # 69
    717689.0, 692780.0, 665977.0, 637260.0, 607339.0, 575531.0, 541919.0, 506647.0,  # 77
    469931.0, 432459.0, 394138.0, 355393.0, 316712.0, 278663.0, 242020.0, 207150.0,  # 85
    174602.0, 144828.0, 118151.0, 94871.7, 74863.6, 58042.2, 44176.1, 32956.4,  # 93
    24044.8, 17104.1, 11815.5, 7886.75, 5054.94, 3086.95, 1778.82, 955.465,  # 101
    470.955, 208.668, 80.7899, 26.234, 6.6962, 1.19385, 0.11146,  # 109
)
# fmt: on

#: The one entry of Table VII that differs from the figure :func:`refund_feature_percent` works out, by age and years.
_TABLE_VII_AS_PRINTED = {(51, 19): 4}


def _tabulated_age(age: int) -> int:
    return min(max(age, _FIRST_AGE), _LAST_AGE)


def expected_return_multiple(age: int) -> float:
    """Table V's multiple: the years of monthly payments expected for one life of ``age``."""
    return EXPECTED_RETURN_MULTIPLES[_tabulated_age(age) - _FIRST_AGE]


def temporary_multiple(age: int, years: float) -> float:
    """The years of payments expected within the next ``years``: what Table VIII gives, to a tenth, for a temporary
    annuity."""

    def alive(at: int) -> float:
        return _SURVIVORS[at - _FIRST_AGE] if at <= _LAST_AGE else 0.0

    age, lived = _tabulated_age(age), 0.0
    for at in range(age, min(age + math.ceil(years), _LAST_AGE + 1)):
        part = min(1.0, age + years - at)
        lived += part * alive(at) + part**2 / 2 * (alive(at + 1) - alive(at))
    return lived / alive(age)


def refund_feature_percent(age: int, years: int) -> int:
    """Table VII's percent value of a refund feature: the part of ``years`` of guaranteed payments expected to fall after
    the death of an annuitant of ``age`` (the formula of Treas. Reg. §1.72-7(c)(1) for one life, which gives the table's
    printed figures)."""
    if years <= 0:
        return 0
    age = _tabulated_age(age)
    printed = _TABLE_VII_AS_PRINTED.get((age, years))
    return round(100 * (1 - temporary_multiple(age, years) / years)) if printed is None else printed


def exclusion_ratio(annuity: Any) -> float | None:
    """The untaxed share of each payment of ``annuity`` when it pays for one life (None otherwise): the investment in the
    contract over the expected return, both as of the annuity starting date (IRC §72(b)(1); ``annuity.payout_terms``).

    * **Expected return** (§1.72-5(a)): a year's payments times Table V's multiple at the age at the nearest birthday.
      The multiple is not adjusted, as payments come more often than quarterly ((a)(2)(i)). Yearly increases count for
      the years they are expected to be paid ((a)(5)).
    * **Investment** (§1.72-7(b)): the after-tax money paid in, less the value of a guarantee: a percentage, for the
      guaranteed years to the nearest whole one, of the smaller of the investment and the guaranteed payments. Payments
      guaranteed for a number of years are such a refund feature; the model has no contract that refunds its price.
    * **After the annuitant's death** the guaranteed payments left are untaxed until they have recovered the rest of the
      investment (§1.72-11(c)(1)): all of each payment, as long as there is basis.
    """
    if annuity.payout_type not in (AnnuityPayoutType.LIFE_ONLY, AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN):
        return None
    if annuity.annuitant_deceased:
        return 1.0
    terms = annuity.payout_terms
    age = math.floor(terms.age + 0.5)
    payments = 12 * expected_return_multiple(age) * _relative_size(terms, age)
    guaranteed = terms.payments_certain
    value = refund_feature_percent(age, math.floor(guaranteed / 12 + 0.5)) / 100
    investment = terms.basis - value * min(terms.basis, terms.payout * terms.payments_in(guaranteed))
    return min(1.0, investment / (terms.payout * payments))


def _relative_size(terms: PayoutTerms, age: int) -> float:
    """The average payment expected, in units of the first: 1 without yearly increases."""
    if not terms.cola_percent:
        return 1.0
    end = _LAST_AGE + 1 - _tabulated_age(age)
    total, before = 0.0, 0.0
    growth, until = 1.0, terms.payments_before_increase / 12
    while before < end:
        lived = temporary_multiple(age, min(until, end))
        total += growth * (lived - temporary_multiple(age, before))
        before, until, growth = until, until + 1, growth * (1 + terms.cola_percent / 100)
    return total / temporary_multiple(age, end)
