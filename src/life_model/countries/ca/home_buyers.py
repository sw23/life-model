# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The home buyers' amount (T1 line 31270; Income Tax Act, s.118.05): who can claim it for a home bought in the year.

The home must be in Canada, and the person or their spouse buys it. The person must be a first-time buyer: in no month from
the start of the fourth calendar year before to the one before the purchase did they live in a home that they, or their spouse
during the marriage, owned: the spouse at the purchase, so a home that only a late spouse owned counts for one bought
before the death and not after it. The test is by the homes of :mod:`~life_model.countries.ca.first_home`, where one
that is owned is taken to be lived in, and one sold before the run is known only from
``canada.last_lived_in_own_home``.

The amount is for the home, so a couple who both qualify share one (s.118.05(4)): :func:`share` divides it so that it reduces
the most tax.
"""

from typing import Any

from .first_home import Owned, month_number, owned_homes

__all__ = ["bought_first_home", "share"]


def _couple(member: Any) -> list:
    """``member`` and the spouse they had in the year: the living one, or one who died in it."""
    spouse = member.spouse if member.spouse is not None else member.deceased_spouse_this_year
    return [who for who in (member, spouse) if who is not None]


def _homes(person: Any) -> list:
    """The homes ``person`` owns, those they sold, and, for somebody who died, those that passed on, as they were."""
    sold = person.profile("CA").homes.values() if "CA" in person.profiles else ()
    return [*person.homes, *sold, *person.paid_in_last_year.homes]


def _owned(member: Any, month: int) -> list[Owned]:
    """The homes that count against ``member`` for one bought in ``month`` (:func:`month_number`): with those of
    somebody who died as they were at the death, and those of a spouse who died after ``month``."""
    left = [
        Owned(None if home.purchase_period is None else month_number(*home.purchase_period))
        for home in member.paid_in_last_year.homes
    ]
    late = [home for died, home in member.profile("CA").late_spouses_homes if month <= died]
    return [*owned_homes(member), *left, *late]


def bought_first_home(member: Any, year: int, years: int) -> bool:
    """Whether ``member`` can claim the amount for a home bought in ``year`` of the run, or in the months before the run of a year
    it goes on with. ``years`` is how many calendar years before it the test of a first-time buyer goes back."""
    from ...ledger import account_label
    from ...model import EventKind

    couple = _couple(member)
    buyers = {who.unique_id for who in couple}
    last = 12 if member.death_period is None or member.death_period[0] != year else member.death_period[1]
    homes = {account_label(home): home for who in couple for home in _homes(who)}
    model = member.model
    purchases = [
        (label, home.purchase_period[1])
        for label, home in homes.items()
        if model.year_in_progress and home.purchase_period is not None and home.purchase_period[0] == year
        if year == model.start_year and home.purchase_period[1] < model.start_month
    ]
    for event in reversed(member.model.event_log.list):
        if event.year < year:
            break
        in_time = event.year == year and event.month <= last
        if event.kind == EventKind.HOME_BOUGHT and in_time and event.person_id in buyers:
            purchases.append((event.account, event.month))
    if not purchases:
        return False
    in_canada = {label for label, home in homes.items() if home.jurisdiction.country == "CA"}
    first = month_number(year - years, 1)

    def is_first(month: int) -> bool:
        return not any(home.overlaps(first, month - 1) for home in _owned(member, month))

    return any(label in in_canada and is_first(month_number(year, month)) for label, month in purchases)


def share(amounts: "tuple[float, float]", useful: "tuple[float, float]", first: int) -> tuple[float, float]:
    """What each of a couple claims of one home's amount: ``amounts`` is what each could claim alone (0 for one who does not
    qualify), ``useful`` the most that reduces each one's tax. The one at index ``first`` claims before the other."""
    left = max(amounts)
    claims = [0.0, 0.0]
    for who in (first, 1 - first):
        claims[who] = min(left, amounts[who], useful[who])
        left -= claims[who]
    return claims[0], claims[1]
