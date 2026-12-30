# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canada Pension Plan's arithmetic (feature ``cpp``), on plain numbers.

Section numbers are the Canada Pension Plan's (R.S.C. 1985, c. C-8). A benefit has three parts (:class:`Parts`): the
base plan's, the first additional's (earnings up to the YMPE since 2019) and the second additional's (earnings between
the YMPE and the YAMPE since 2024). Months are counted from year 0 (``year * 12 + month - 1``).

* :func:`retirement_parts`: the pension at the normal age from a record of earnings (ss.46 to 53.2), with the
  child-rearing drop-out, the months after the normal age and the general drop-out;
* :func:`age_factor`: the early and late adjustment;
* :func:`post_retirement`: the benefit a year of work adds to a pension in payment (s.59.1);
* :func:`survivor_amount`: the survivor's pension, alone or with a retirement pension (s.58);
* :func:`qualifies`: whether a contributor's record gives a survivor's pension and a death benefit (s.44(3)).

A person reaches an age, for the plan, the month after their birthday (s.2(2)).

**Not modeled:** the disability pension and the months it excludes, the children's benefits, credit splitting after a
separation, pension sharing, and the earnings credited for child-rearing years in the two additional parts (ss.53.3 and
53.4).
"""

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .config import CAPensionsYear
from .t1 import pct

__all__ = [
    "NOTHING",
    "CPPYears",
    "Parts",
    "age_factor",
    "month_reached",
    "post_retirement",
    "qualifies",
    "retirement_parts",
    "survivor_amount",
]

MONTHS = 12


@dataclass(frozen=True)
class Parts:
    """A monthly amount by part of the plan: base, first additional and second additional."""

    base: float = 0.0
    first: float = 0.0
    second: float = 0.0

    @property
    def total(self) -> float:
        return self.base + self.first + self.second

    def times(self, factor: float) -> "Parts":
        return Parts(self.base * factor, self.first * factor, self.second * factor)

    def plus(self, other: "Parts") -> "Parts":
        return Parts(self.base + other.base, self.first + other.first, self.second + other.second)


NOTHING = Parts()


@dataclass(frozen=True)
class CPPYears:
    """The plan's yearly figures, each a function of the year."""

    #: The year's maximum pensionable earnings.
    ympe: Callable[[int], float]
    #: The year's additional maximum (None before the second additional part began).
    yampe: Callable[[int], "float | None"]
    basic_exemption: Callable[[int], float]
    #: The part of the year's earnings the first additional part counts (0 before it began, 1 once it was phased in).
    first_counted: Callable[[int], float]
    #: The plan's first year.
    first_year: int

    def average_ympe(self, year: int, years: int) -> float:
        """The Maximum Pensionable Earnings Average for ``year``: the YMPE's average over it and the ones before."""
        return sum(self.ympe(year - before) for before in range(years)) / years


@dataclass(frozen=True)
class _Year:
    """One year of the contributory period: its months in it, and the earnings counted for each part (s.53)."""

    year: int
    months: range
    base: float
    first: float
    second: float


def month_reached(birth: int, age: int) -> int:
    """The month a person born in month ``birth`` reaches ``age`` for the plan: the one after their birthday."""
    return birth + age * MONTHS + 1


def _raising_a_child(month: int, children: "tuple[int, ...]", law: CAPensionsYear) -> bool:
    """Whether ``month`` is one with a child for the drop-out: from the month after a birth to the month of the birthday it
    ends at."""
    return any(born < month <= born + law.cpp_child_rearing_age * MONTHS for born in children)


def _period(
    earnings: Mapping[int, float], birth: int, end: int, years: CPPYears, first_age: int, last_age: int
) -> list[_Year]:
    """The contributory period (s.49), from ``first_age`` or the plan's start to the month before ``end`` or
    ``last_age``, with each year's unadjusted pensionable earnings. A year in the period in part has part of its
    maximums and exemption."""
    start = max(years.first_year * MONTHS, month_reached(birth, first_age))
    end = min(end, month_reached(birth, last_age))
    found = []
    for year in range(start // MONTHS, (end - 1) // MONTHS + 1):
        months = range(max(start, year * MONTHS), min(end, (year + 1) * MONTHS))
        if not months:
            continue
        share = len(months) / MONTHS
        earned, ympe = earnings.get(year, 0.0), years.ympe(year) * share
        base = min(earned, ympe) if earned > years.basic_exemption(year) * share else 0.0
        yampe = years.yampe(year)
        second = 0.0 if yampe is None else max(0.0, min(earned, yampe * share) - ympe)
        found.append(_Year(year, months, base, base * years.first_counted(year), second))
    return found


def retirement_parts(
    earnings: Mapping[int, float],
    *,
    birth: int,
    end: int,
    reference_year: int,
    years: CPPYears,
    law: CAPensionsYear,
    ages: tuple[int, int],
    children: "tuple[int, ...]" = (),
    fewest_months: int | None = None,
) -> Parts:
    """The monthly pension at the normal age, in ``reference_year``'s money, from ``earnings`` by year.

    ``end`` is the first month after the contributory period (the pension's first month, or the one after a death),
    ``ages`` the first and last ages contributions are made at, and ``children`` the birth months of the children the
    person received the child benefit or the family allowance for. ``fewest_months`` is the least the earnings are
    averaged over (the basic number without it)."""
    average = years.average_ympe(reference_year, law.cpp_earnings_average_years)
    period = _period(earnings, birth, end, years, *ages)

    def in_todays_money(amount: float, one: _Year) -> float:
        return amount / len(one.months) * average / years.ympe(one.year)

    def raising_a_child(month: int) -> bool:
        return _raising_a_child(month, children, law)

    normal = month_reached(birth, law.cpp_normal_age)
    basic = law.cpp_basic_months
    fewest = basic if fewest_months is None else fewest_months
    # (earnings, raising a child, after the normal age) for each month, without the child-rearing months of a year with
    # no earnings (s.49(d))
    months = [
        (in_todays_money(one.base, one), raising_a_child(month), month >= normal)
        for one in period
        for month in one.months
        if one.base > 0 or not raising_a_child(month)
    ]
    mean = sum(value for value, _, _ in months) / max(len(months), fewest)
    # The child-rearing drop-out (s.48(2)): the months with a child below the average.
    lower = sorted(value for value, child, _ in months if child and value < mean)
    lower = lower[: max(0, len(months) - fewest)]
    left = sorted(value for value, _, _ in months)
    for value in lower:
        left.remove(value)
    # A month worked after the normal age replaces the lowest one (s.48(3)).
    late = sum(after and not (child and value < mean) for value, child, after in months)
    left = left[min(late, max(0, len(left) - basic)) :]
    # The general drop-out (s.48(4)), a part of a month counting as one.
    dropped = math.ceil(round(pct(law.cpp_drop_out_pct) * len(left), 9))
    left = left[min(dropped, max(0, len(left) - basic)) :]

    most = law.cpp_additional_months

    def additional(values: "list[float]") -> float:
        return sum(sorted(values, reverse=True)[:most]) / most

    return Parts(
        pct(law.cpp_base_benefit_pct) * sum(left) / max(len(left), fewest),
        pct(law.cpp_first_additional_benefit_pct)
        * additional([in_todays_money(one.first, one) for one in period for _ in one.months]),
        pct(law.cpp_second_additional_benefit_pct)
        * additional([in_todays_money(one.second, one) for one in period for _ in one.months]),
    )


def qualifies(
    earnings: Mapping[int, float],
    *,
    birth: int,
    end: int,
    years: CPPYears,
    law: CAPensionsYear,
    ages: tuple[int, int],
    children: "tuple[int, ...]" = (),
) -> bool:
    """Whether the contributions are enough for a survivor's pension and a death benefit (s.44(3)): for one year in
    three of the contributory period and no fewer than three, or for ten. A year after the one of the normal age counts
    only when it was worked, and so does one spent raising a child: its months are not in the period (s.49(d))."""
    normal_year = (birth + law.cpp_normal_age * MONTHS) // MONTHS

    def counts(one: _Year) -> bool:
        if one.base > 0:
            return True
        return one.year <= normal_year and not all(_raising_a_child(month, children, law) for month in one.months)

    period = [one for one in _period(earnings, birth, end, years, *ages) if counts(one)]
    worked = sum(one.base > 0 for one in period)
    if worked >= law.cpp_qualifying_years:
        return True
    return worked >= max(law.cpp_qualifying_years_minimum, len(period) / law.cpp_qualifying_years_one_in)


def age_factor(months: int, law: CAPensionsYear) -> float:
    """The adjustment of a pension that starts ``months`` after the month the normal age is reached (negative: before
    it), for no more than the months to the earliest and the latest age (Canada Pension Plan Regulations, ss.78.3 and
    78.4)."""
    most = (law.cpp_latest_age - law.cpp_normal_age) * MONTHS
    if months >= 0:
        return 1 + pct(law.cpp_late_increase_pct_per_month) * min(months, most)
    fewest = (law.cpp_normal_age - law.cpp_earliest_age) * MONTHS
    return 1 - pct(law.cpp_early_reduction_pct_per_month) * min(-months, fewest)


def post_retirement(
    earned: float,
    year: int,
    *,
    birth: int,
    months_before: int,
    years: CPPYears,
    law: CAPensionsYear,
    months: int = MONTHS,
) -> float:
    """The monthly post-retirement benefit ``earned`` in ``year`` gives from January of the next one, in that one's money
    (s.59.1). ``months_before`` is the months of ``year`` before the pension started: the earnings up to their part of the
    maximums went to the pension. ``months`` is how many of the year's are pensionable: the year contributions end in has
    that part of its maximums and exemption (s.17). ``law`` is the next year's."""
    share = months / MONTHS
    ympe, yampe = years.ympe(year), years.yampe(year)
    base = min(earned, ympe * share) if earned > years.basic_exemption(year) * share else 0.0
    second = 0.0 if yampe is None else max(0.0, min(earned, yampe * share) - ympe * share)
    before = months_before / MONTHS
    base = max(0.0, base - ympe * before)
    second = second if yampe is None else max(0.0, second - yampe * before)
    average = years.average_ympe(year + 1, law.cpp_earnings_average_years)
    factor = age_factor((year + 1) * MONTHS - month_reached(birth, law.cpp_normal_age), law)
    rates = law.cpp_post_retirement_pct
    earnings = (base, base * years.first_counted(year), second)
    accrued = sum(amount * pct(rate) for amount, rate in zip(earnings, rates, strict=True))
    return accrued / ympe * average * factor / MONTHS


def survivor_amount(
    contributor: Parts, own: "Parts | None", *, from_normal_age: bool, most: float, law: CAPensionsYear
) -> tuple[float, float]:
    """The monthly survivor's pension (s.58), and how much of it a retirement pension took away.

    ``contributor`` is the deceased's pension at the normal age and ``own`` the survivor's (before their early or late
    adjustment), or None without one; ``most`` is the maximum base pension of the year the two were first both paid.
    Every amount is in the same year's money."""
    share = pct(law.cpp_survivor_pct_from_65 if from_normal_age else law.cpp_survivor_pct_before_65)
    flat = 0.0 if from_normal_age else law.cpp_survivor_flat_monthly
    full = contributor.times(share)
    if own is None:
        return flat + full.total, 0.0
    lost = pct(law.cpp_combined_reduction_pct)

    def reduced(amount: float, mine: float) -> float:
        return amount - lost * min(amount, mine)

    base = min(reduced(full.base, own.base), max(0.0, most - own.base))
    paid = base + reduced(full.first, own.first) + reduced(full.second, own.second)
    return flat + paid, full.total - paid
