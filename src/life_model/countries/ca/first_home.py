# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Who is a first-time home buyer in Canada, for each rule that asks.

The law has four tests, and they differ on purpose:

========================================  =====================  =================================  ============
Rule                                      Whose homes            When                               Grace
========================================  =====================  =================================  ============
Opening an FHSA                           own and the spouse's   this calendar year and the four    none
                                                                 before it
A qualifying withdrawal from an FHSA      own                    the same                           30 days
A Home Buyers' Plan withdrawal            own and the spouse's   the same                           30 days
Refund of the land transfer tax           own and the spouse's   ever, anywhere in the world        none
========================================  =====================  =================================  ============

The first three are figured here from one record of the homes a person and their spouse owned (:class:`Owned`), so that
a run and the validator answer alike. The fourth asks about a whole life, which a household spec does not give:
the ``buy_home`` event's ``canada.first_time_buyer`` states it, and the validator only checks that it does not
contradict the homes in the spec.

A home that is owned is taken to be lived in, as in :mod:`~life_model.countries.ca.property`, and one the spouse owned counts
from the marriage. A home sold before the run is known only from ``accounts[].canada.last_lived_in_own_home``, the person's or
their spouse's. The "grace" is the 30 days before a withdrawal in which the buyer may already own the home: a month in a
model of months.

The home that is bought must be in Canada, and the person who withdraws must get a share of it: they buy it, or their spouse
buys a joint one (s.146.01(1), "qualifying home" and "regular eligible amount" (c), and (2)(a); s.146.6(1), "qualifying home"
and "qualifying withdrawal" (c)). :func:`cannot_be_for` says why one does not qualify.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

__all__ = [
    "DAYS_IN_MONTH",
    "Owned",
    "cannot_be_for",
    "cannot_open",
    "from_the_marriage",
    "has_started",
    "keep_homes",
    "month_number",
    "owned_homes",
    "owned_recently",
    "purchase_in_time",
]

_MONTHS = 12
#: How many days of a rule make a month of the model.
DAYS_IN_MONTH = 30
#: A difference between two amounts of less than this is the rounding of the arithmetic.
HALF_CENT = 0.005


def month_number(year: int, month: int) -> int:
    """``year``-``month`` as one number."""
    return year * _MONTHS + month - 1


@dataclass(frozen=True)
class Owned:
    """The months somebody owned a home (:func:`month_number`; ``since`` None: before anything the run knows, ``until``
    None: still), and whose it was: the person's own (or a joint one), or only their spouse's."""

    since: int | None = None
    until: int | None = None
    own: bool = True

    def overlaps(self, first: int, last: int) -> bool:
        """Whether it was owned in any month from ``first`` to ``last``."""
        return (self.since is None or self.since <= last) and (self.until is None or self.until >= first)


def owned_recently(homes: Iterable[Owned], year: int, month: int, law: Any, *, own_only: bool, grace: bool) -> bool:
    """Whether one of ``homes`` was lived in during the calendar years the test in ``year``-``month`` looks at: ``law``
    (the FHSA's or the Home Buyers' Plan's values) says how many, and the grace period before a withdrawal."""
    first = month_number(year - law.first_home_years, 1)
    last = month_number(year, month)
    if grace:
        last -= 1 + law.first_home_grace_days // DAYS_IN_MONTH
    return any(home.overlaps(first, last) for home in homes if home.own or not own_only)


def purchase_in_time(withdrawn: tuple[int, int], bought: tuple[int, int], law: Any) -> bool:
    """Whether a home bought in ``bought`` (year and month) is in time for a withdrawal in ``withdrawn``: no more than the
    grace period before it, and before the deadline in the next year."""
    first = month_number(*withdrawn) - law.first_home_grace_days // DAYS_IN_MONTH
    return first <= month_number(*bought) < month_number(withdrawn[0] + 1, law.purchase_deadline_month)


def cannot_be_for(country: str, share: bool) -> str | None:
    """Why a home in ``country``, which the person who withdraws gets a ``share`` of or not, does not qualify (None: it
    does)."""
    if country != "CA":
        return "the home is not in Canada"
    return None if share else "the person who withdraws gets no share of the home"


def from_the_marriage(homes: Iterable[Owned], married: int | None) -> Iterable[Owned]:
    """A spouse's ``homes`` as they count for the other: a joint one whole, and one of their own from the month they
    ``married`` (None: before anything known)."""
    for home in homes:
        since = max((one for one in (home.since, married) if one is not None), default=None)
        if home.until is None or since is None or home.until >= since:
            yield home if home.own else Owned(since, home.until, False)


def cannot_open(age: int, turning: int, resident: bool, owned: bool, law: Any) -> str | None:
    """Why somebody of ``age``, who turns ``turning`` this year, cannot open an FHSA (None: they can)."""
    if age < law.opening_age:
        return f"under {law.opening_age}"
    if turning > law.closing_age:
        return f"past the year they turned {law.closing_age}"
    if not resident:
        return "not resident in Canada"
    if owned:
        return f"lived in a home they or their spouse owned this year or in the {law.first_home_years} years before"
    return None


def has_started(model: Any) -> bool:
    """Whether the run is under way: what the household had before it can no longer change."""
    return model.period > 0 or model.current_stage is not None


def married_since(person: Any) -> int | None:
    """The month ``person`` married their spouse, None when that was before the run."""
    from ...model import EventKind

    names = {person.name, person.spouse.name}
    for event in person.model.event_log.list:
        if event.kind == EventKind.MARRIED and {event.person_name, event.details.get("spouse")} == names:
            return month_number(event.year, event.month)
    return None


def _homes_of(owner: Any, own: bool) -> Iterable[Owned]:
    """The homes ``owner`` has or had, for ``owner`` (``own``) or for their spouse."""
    from ...model import EventKind
    from .. import item_block

    profile = owner.profile("CA")
    for home in owner.model.registries.homes.get_items(owner):
        since = None if home.purchase_period is None else month_number(*home.purchase_period)
        yield Owned(since, None, own or home.joint)
    for event in owner.model.event_log.list:
        if event.kind == EventKind.HOME_SOLD and event.person_id == owner.unique_id:
            home = profile.homes.get(event.account)
            bought = None if home is None else home.purchase_period
            since = None if bought is None else month_number(*bought)
            yield Owned(since, month_number(event.year, event.month), own or (home is not None and home.joint))
    last_years = [
        block.last_lived_in_own_home
        for account in owner.model.registries.registered_accounts.get_items(owner)
        if (block := item_block(account, "CA")) is not None and block.last_lived_in_own_home is not None
    ]
    if last_years:
        yield Owned(None, month_number(max(last_years), _MONTHS), own)


def owned_homes(person: Any) -> list[Owned]:
    """The homes ``person`` and their spouse own, or sold, so far (see the module docstring)."""
    found = list(_homes_of(person, True))
    spouse = person.spouse
    if spouse is not None and "CA" in spouse.profiles:
        found.extend(from_the_marriage(_homes_of(spouse, False), married_since(person)))
    found.extend(home for _, home in person.profile("CA").late_spouses_homes if home.own)
    return found


def keep_homes(person: Any) -> None:
    """Keep what the surviving spouse of ``person``, who dies, knows of the homes ``person`` had until now. A joint one
    was the survivor's own and counts against them after the death. One that was only ``person``'s does not: each test
    asks about the homes of the spouse at its time."""
    spouse = person.spouse
    if spouse is None or spouse.is_deceased or "CA" not in spouse.profiles:
        return
    now = month_number(person.model.year, person.model.month)
    homes = from_the_marriage(_homes_of(person, False), married_since(spouse))
    spouse.profile("CA").late_spouses_homes += tuple(
        (now, Owned(home.since, now if home.until is None else home.until, home.own)) for home in homes
    )
