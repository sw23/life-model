# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Children in a Canadian household: who counts at what age, and what a child changes on the return.

A child's own costs are the household's to enter (feature ``cost_levels``, :func:`require_costs`). On the return:

* **The amount for an eligible dependant** (T1 line 30400, Ontario's line 58160): a person without a spouse claims it for
  one child under 18 at some time in the year, at the basic personal amount less the child's own net income. The claim is
  for the child with the least income. In the year of a spouse's death the survivor has it or the spouse amount, the larger;
  in the year of a marriage the couple has the spouse amount.
* **The deduction for child care expenses** (Form T778, line 21400): the care the household paid
  (``children[].care_expenses_annual``, to the 13th birthday), limited by child and by a fraction of earned income. In a
  couple the one with the lower net income claims it. In the year a parent dies each return claims as the only one
  supporting the children (Form T778, "Other situations"): the last return the care paid through the month of the death,
  a surviving spouse's what that return does not claim of the year's, and the return of an heir who takes the children
  the care paid after the death.
* **Ontario's child care tax credit** (CARE, Schedule ON479-A, line 63050): a refundable percent of that deduction, by
  family income.
* **The Ontario tax reduction** for each dependant (:mod:`~life_model.countries.ca.on428`).

The rest a child can bring to a return is not claimed: the Canada caregiver amount and the disability amounts and limits (the
model has no infirmity of a child), and the T778 exceptions for a parent who studies, is ill or is in prison. An employer
withholds without the eligible dependant amount and the deduction (Form TD1 and T1213 claims), so they come back as a refund.
"""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ...config.models import MissingCostLevelsError
from .config import CAFederalYear, CAOntarioYear

__all__ = [
    "age_at_start",
    "child_care_deduction",
    "child_care_expenses",
    "child_care_limit",
    "child_care_rate",
    "children_of",
    "dependants",
    "eligible_dependant_income",
    "leave_children",
    "missing_costs",
    "require_costs",
    "resume_children_left",
]

_MONTHS = 12


def children_of(people: Iterable[Any]) -> list:
    """The children of ``people``, each once."""
    found = {id(child): child for person in people if person is not None for child in person.children}
    return list(found.values())


def _household(member: Any, year: int) -> list:
    """The children ``member``'s return for ``year`` may claim: theirs and their spouse's. The children of a person who died
    in the year without a spouse are on that person's last return, not the heir's."""
    found = children_of((member, getattr(member, "spouse", None)))
    theirs = member.profile("CA").children_left
    return [*theirs, *(child for child in found if _left_in(child, year) is None)]


@dataclass(frozen=True)
class _Left:
    """What a child remembers of a parent who died without a spouse: the year, and what had been paid for its care in
    it."""

    year: int
    care_paid: float


def _left_in(child: Any, year: int) -> _Left | None:
    """The record of a parent of ``child`` who died in ``year`` without a spouse, or None."""
    left = child.country_records.get("CA")
    return left if left is not None and left.year == year else None


def _care_since(child: Any, year: int) -> float:
    """What has been paid in ``year``, the current one, for the care of ``child`` since a parent left it to an heir, or
    in all."""
    left = _left_in(child, year)
    return child.care_expenses_this_year - (0.0 if left is None else left.care_paid)


def leave_children(person: Any) -> None:
    """Keep what the last return of ``person``, who dies, says of children: the care the household had paid by now, and,
    without a spouse, their own children, which note it before the heir has them."""
    profile, year = person.profile("CA"), person.model.year
    profile.care_paid = tuple((child, _care_since(child, year)) for child in children_of((person, person.spouse)))
    if person.spouse is not None and not person.spouse.is_deceased:
        return
    profile.children_left = tuple(person.children)
    for child in person.children:
        child.country_records["CA"] = _Left(year, child.care_expenses_this_year)


def resume_children_left(person: Any, care_paid: "Mapping[str, float]", left: "Collection[str]") -> None:
    """Take over what :func:`leave_children` kept of ``person``, who died before the run in its first year: the care paid by then
    for the children named in ``care_paid``, and the children ``left`` to an heir. They are somebody else's by now."""
    profile, model = person.profile("CA"), person.model
    known = {child.name: child for child in model.registries.children.get_all_items()}
    profile.care_paid = tuple((known[name], paid) for name, paid in care_paid.items() if name in known)
    profile.children_left = tuple(known[name] for name in left if name in known)
    for child in profile.children_left:
        child.country_records["CA"] = _Left(model.year, care_paid.get(child.name, 0.0))


def age_at_start(child: Any, when: tuple[int, int]) -> int:
    """The age ``child`` had reached when the month ``when`` began, which the benefits go by: a birthday, or a birth
    (negative before it), counts from the next month. A birth month that is not given is January."""
    year, month = when
    return ((year - child.birth_year) * _MONTHS + month - (child.birth_month or 1) - 1) // _MONTHS


def dependants(member: Any, year: int, age: int) -> int:
    """The couple's (or the person's) children under ``age`` on December 31 of ``year``."""
    return sum(0 <= year - child.birth_year < age for child in _household(member, year))


def _in_cad(child: Any, amount: float) -> float:
    currency = child.person.currency
    return amount if currency == "CAD" or not amount else child.model.fx.convert(amount, currency, "CAD")


def eligible_dependant_income(member: Any, year: int, law: CAFederalYear) -> float | None:
    """The net income of the child ``member`` would claim as an eligible dependant for ``year`` (the least of the children's),
    or None without a child under the age at some time in the year. A child's dividends are eligible ones."""
    gross_up = 1 + law.eligible_dividend_gross_up_pct / 100
    incomes = [
        _in_cad(child, child.interest_annual + child.dividends_annual * gross_up)
        for child in _household(member, year)
        if 0 <= year - child.birth_year <= law.eligible_dependant_age
    ]
    return min(incomes, default=None)


def _care_paid(member: Any, year: int) -> list[tuple[Any, float]]:
    """The children whose care ``member``'s return for ``year`` may claim, each with what was paid for it: by the death
    for somebody who died in the year, and since the death for a child taken over from a parent who died without a
    spouse."""
    if member.death_period is not None and member.death_period[0] == year:
        return list(member.profile("CA").care_paid)
    found = children_of((member, getattr(member, "spouse", None)))
    return [(child, _care_since(child, year)) for child in found]


def child_care_expenses(member: Any, year: int) -> float:
    """What ``member``'s return for ``year``, the current one, may claim of the care the household has paid for, in CAD
    (:func:`_care_paid`)."""
    if year != member.model.year:
        return 0.0
    return sum(_in_cad(child, paid) for child, paid in _care_paid(member, year))


def child_care_limit(member: Any, year: int, law: CAFederalYear) -> float:
    """The most child care expenses the children allow for ``year`` (Form T778, Part B): each one's by the age at its end."""
    total = 0.0
    for child, _ in _care_paid(member, year):
        age = year - child.birth_year
        if age >= 0:
            total += next((amount for up_to, amount in law.child_care_limits if age <= up_to), 0.0)
    return total


def child_care_deduction(expenses: float, limit: float, earned_income: float, law: CAFederalYear) -> float:
    """The deduction (line 21400): the least of the expenses, the children's limit and the fraction of earned income."""
    if not expenses:
        return 0.0
    numerator, denominator = law.child_care_income_fraction
    return min(expenses, limit, max(0.0, earned_income) * numerator / denominator)


def child_care_rate(family_income: float, law: CAOntarioYear) -> float:
    """The percent of the deduction Ontario's child care tax credit gives at ``family_income``."""
    rate = law.child_care_credit_rates[0][1]
    for above, percent in law.child_care_credit_rates:
        if family_income > above:
            rate = percent
    return rate


def require_costs(people: Iterable[Any], year: int) -> None:
    """Raise :class:`~life_model.config.models.MissingCostLevelsError` when a child of ``people`` is at an age that costs
    something in the months of ``year`` run and has no cost entered: Canada publishes none, and a child must not be free by
    omission."""
    for child in children_of(people):
        first = child.model.start_month if year == child.model.start_year else 1
        if missing_costs(
            child, child.bands, child.cost_annual, child.college_cost_annual, (year, first), (year, _MONTHS)
        ):
            raise MissingCostLevelsError("CA", "children")


def missing_costs(
    child: Any, bands: Any, yearly: Any, college: Any, first: tuple[int, int], last: tuple[int, int]
) -> tuple[bool, ...]:
    """Whether ``child`` (built, or of a spec) needs a yearly and a college cost in the months ``first`` to ``last`` and has
    none (``yearly`` and ``college``: what was entered); empty when nothing is missing."""
    born = child.birth_year * _MONTHS + (child.birth_month or 1)
    start, end = (year * _MONTHS + month for year, month in (first, last))

    def lacks(entered: Any, from_age: int, to_age: int) -> bool:
        return entered is None and born + from_age * _MONTHS <= end and start < born + to_age * _MONTHS

    found = (
        lacks(yearly, 0, bands.adult_age),
        lacks(college, bands.college_start_age, bands.college_start_age + bands.college_years),
    )
    return found if any(found) else ()
