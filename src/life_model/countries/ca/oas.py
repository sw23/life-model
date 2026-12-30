# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The arithmetic of Old Age Security (feature ``oas``), on one person's years in Canada.

:class:`~life_model.countries.ca.pensions.OldAgeSecurity` applies it to a person. Months are counted from year 0
(``year * 12 + month - 1``). ``residence(month)`` is the months a person has lived in Canada since the counting age,
through ``month``; whole years count (Old Age Security Act, s.3(4)). References are to that Act.

* :func:`first_qualified`: the first month from a given one that a person has the years for a pension in.
* :func:`pension_share`: the part of the full pension someone gets, with the increase for deferring it (ss.3 and 7.1).
* :func:`supplement_income`: a person's income for the income-tested benefits (s.2, "income").
"""

from collections.abc import Callable

from .config import CAPensionsYear
from .t1 import pct

__all__ = ["first_qualified", "pension_share", "supplement_income", "whole_years"]

MONTHS = 12


def whole_years(months: float) -> int:
    """The whole years in ``months`` (a stated number of years may be a fraction of a month off)."""
    return int(round(months, 6) // MONTHS)


def first_qualified(
    residence: Callable[[int], float], *, years: int, first: int, last: int, lives: Callable[[int], bool] | None = None
) -> int | None:
    """The first month from ``first`` through ``last`` by which the person has lived in Canada for ``years``, or None.
    ``lives(month)``, when given, must be true of it too."""
    for month in range(first, last + 1):
        if whole_years(residence(month)) >= years and (lives is None or lives(month)):
            return month
    return None


def pension_share(residence: Callable[[int], float], *, birth: int, approved: int, law: CAPensionsYear) -> float:
    """The pension of someone whose application is approved in the month ``approved``, as a part of the full one: the
    greatest (s.7.1(3)) of

    * the full pension, increased for each month since they had the years for it;
    * the partial pension they qualified for first, increased for each month since;
    * the partial pension on the years they have now, without an increase.

    Years lived in Canada later never raise it (s.3(5))."""
    of_age = birth + law.oas_earliest_age * MONTHS
    since_year, since_month = law.oas_deferral_from
    limit = min(approved, birth + law.oas_latest_age * MONTHS)

    def share(month: int) -> float:
        return min(whole_years(residence(month)), law.oas_full_years) / law.oas_full_years

    shares = [share(approved)]
    for years in (law.oas_minimum_years, law.oas_full_years):
        qualified = first_qualified(residence, years=years, first=of_age, last=approved)
        if qualified is not None:
            deferred = limit - max(qualified, since_year * MONTHS + since_month - 2)
            shares.append(share(qualified) * (1 + pct(law.oas_deferral_increase_pct_per_month) * max(0, deferred)))
    return max(shares)


def supplement_income(net_income: float, *, left_out: float, earnings: float, law: CAPensionsYear) -> float:
    """``net_income`` for the Guaranteed Income Supplement and the Allowance: without what is ``left_out`` of it (the OAS
    pension, the CPP death benefit) and the exempt part of ``earnings`` (from work, after CPP and EI contributions)."""
    earnings = max(0.0, earnings)
    exempt = min(earnings, law.gis_earnings_exempt)
    exempt += min((earnings - exempt) / 2, law.gis_earnings_half_exempt_max)
    return max(0.0, net_income - left_out - exempt)
