# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""When a person attains an age under U.S. law.

An age is attained the day before the birthday (Social Security, 20 CFR 404.2(c)(4); Medicare, 42 CFR 407.10(a)(2)(i);
the age of 65 on a return, Treas. Reg. §1.151-1(c)(2)), which matters for a birthday on the 1st of a month
(``Person.birth_day``). Rules that go by the birthday itself, or by the age a person reaches or would reach in a year,
read ``Person.age_in``: required minimum distributions, catch-up contributions and a child's age. The states differ
(``StateTaxPack.age_attained_day_before_birthday``).
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ...people.person import Person

__all__ = ["age_at_year_end", "attained_age", "attained_period"]


def attained_period(person: "Person", age: float) -> tuple[int, int]:
    """``(year, month)`` the person attains ``age``: the month the exact age reaches it, or the month before for a
    birthday on the 1st."""
    year, month = person.get_period_at_age(age)
    if getattr(person, "birth_day", None) == 1:
        return (year - 1, 12) if month == 1 else (year, month - 1)
    return year, month


def age_at_year_end(person: "Person", year: int) -> int:
    """The age of the last birthday by the end of ``year``, or by the death of somebody who died in it."""
    return person.age if person.is_deceased else person.age_in(year)


def attained_age(person: "Person", year: int) -> int:
    """The age attained by the end of ``year``, as a return counts the filers' 65 years (Treas. Reg. §1.151-1(c)(2);
    IRS Pub. 501): a birth on January 1 counts for the year before, and somebody who died in the year has the age reached
    by then, not the one they would have reached."""
    first_of_january = person.birth_month == 1 and person.birth_day == 1
    return age_at_year_end(person, year) + (1 if first_of_january and not person.is_deceased else 0)
