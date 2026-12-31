# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The spousal RRSP and RRIF: who reports a withdrawal (Form T2205; Income Tax Act, s.146(8.3) to (8.7) and s.146.3(5.1)
to (5.5)).

The contributor, not the owner, reports the least of the withdrawal, of what they put into any spousal plan of the owner
in the year or the two before and has not been reported yet (the oldest first), and, from a RRIF, of what the year's
withdrawals from it so far are above its minimum. It holds only while the two are married and live in Canada at the
withdrawal, and never in the year the contributor dies. The withheld tax stays the owner's.

A withdrawal is split when it is made, by what is known then (:func:`spousal_attribution`). The year is figured again
before the returns (:func:`settle_attribution`), because a contribution made later in the year counts too, and at a death
of either spouse (:func:`settle_at_death`): what the owner's death ends stands, and the contributor's death gives the year's
withdrawals back to the owner. The withdrawals of a month count in the month's order of accounts, and one in the
month of the marriage as after it.
"""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ...ledger import account_label
from .first_home import married_since, month_number

__all__ = [
    "attributable",
    "contributed_by",
    "is_spousal",
    "settle_at_death",
    "settle_attribution",
    "spousal_attribution",
    "spousal_transfer",
    "unreported",
]

_SPOUSAL, _FUND = "spousal_rrsp", "rrif"


def is_spousal(account: Any) -> bool:
    """Whether ``account`` is a spousal plan: a spousal RRSP, or the RRIF one was made or moved into."""
    from ...model import EventKind

    if account.kind.code == _SPOUSAL or account.contributions_by:
        return True
    if any(one is account for one in account.person.profile("CA").spousal_funds):
        return True
    return account.kind.code == _FUND and any(
        event.kind == EventKind.ACCOUNT_CONVERTED
        and event.account == account_label(account)
        and event.details.get("from_kind") == _SPOUSAL
        for event in account.model.event_log.list
    )


def spousal_transfer(source: Any, target: Any, year: int) -> bool:
    """The condition of a transfer between RRIFs: always met. The RRIF that receives a spousal one's money is spousal too."""
    if is_spousal(source) and not is_spousal(target):
        target.person.profile("CA").spousal_funds.append(target)
    return True


def attributable(contributed: Mapping[int, float], attributed: Mapping[int, float], year: int) -> float:
    """What the contributor still has to report of withdrawals in ``year`` (Form T2205, line 6 less line 7): the
    contributions ``contributed`` (by year) of ``year`` and the two years before, less the part of those that
    withdrawals of earlier years (``attributed``, by year) were already applied to, oldest contribution first."""
    return sum(unreported(contributed, attributed, year).values())


def unreported(contributed: Mapping[int, float], attributed: Mapping[int, float], year: int) -> dict[int, float]:
    """The contributions of ``year`` and of the two years before (``contributed``, by year) that the withdrawals of earlier years
    (:func:`attributable`) have not been applied to."""
    left = dict(contributed)
    for when in sorted(y for y in attributed if y < year):
        used = attributed[when]
        for vintage in range(when - 2, when + 1):
            taken = min(used, left.get(vintage, 0.0))
            if taken > 0:
                left[vintage] -= taken
                used -= taken
    return {vintage: left.get(vintage, 0.0) for vintage in range(year - 2, year + 1)}


def contributed_by(contributor: Any, owner: Any) -> dict[int, float]:
    """What ``contributor`` has put into the plans of ``owner``, by year."""
    contributed: dict[int, float] = {}
    for plan in owner.model.registries.registered_accounts.get_items(owner):
        for when, given in plan.contributions_by.get(contributor, {}).items():
            contributed[when] = contributed.get(when, 0.0) + given
    return contributed


def _pool(owner: Any, contributor: Any, year: int) -> float:
    """What withdrawals of ``owner`` in ``year`` can make ``contributor`` report, in CAD."""
    contributed = contributed_by(contributor, owner)
    return attributable(contributed, contributor.profile("CA").attributed, year) if contributed else 0.0


def _entries(person: Any, owner: Any) -> list:
    """The entries in ``person``'s ledger that are withdrawals from ``owner``'s plans."""
    from .facts import of_plan

    return [one for one in person.income.entries if of_plan(one) and getattr(one.origin, "person", None) is owner]


def spousal_attribution(account: Any, amount: float, year: int) -> dict:
    """The part of a withdrawal of ``amount`` that is the contributor's income, by the contributions made so far (the kinds'
    ``attribution`` rule). It is asked about a withdrawal being sized as well as one just made, so what the year's
    withdrawals come to is read from the income booked for the others."""
    owner = account.person
    contributor = owner.spouse
    if contributor is None or contributor.is_deceased or "CA" not in contributor.profiles or not is_spousal(account):
        return {}
    if owner.residence.country != "CA" or contributor.residence.country != "CA":
        return {}
    part = min(amount, _pool(owner, contributor, year) - sum(one.amount for one in _entries(contributor, owner)))
    if part > 0 and account.kind.code == _FUND:
        earlier = [one for who in (owner, contributor) for one in _entries(who, owner) if one.origin is account]
        part = min(part, sum(one.amount for one in earlier) + amount - account.minimum.amount)
    return {contributor: part} if part > 0 else {}


def settle_attribution(owner: Any, year: int) -> None:
    """Figure again who reports each withdrawal ``owner`` made from spousal plans in ``year``, by all of the year's
    contributions, and move the difference between the two spouses' income."""
    contributor = owner.spouse
    if contributor is None or "CA" not in contributor.profiles:
        return
    theirs = _entries(contributor, owner)
    pool = 0.0 if contributor.is_deceased else _pool(owner, contributor, year)
    if pool <= 0 and not theirs:
        return
    married = married_since(owner)
    payments: dict[tuple[int, int, str], tuple[list, list]] = {}
    for side, entries in enumerate((_entries(owner, owner), theirs)):
        for one in entries:
            payments.setdefault((one.month, one.origin.unique_id, one.source), ([], []))[side].append(one)
    paid: dict[int, float] = {}
    for (month, account_id, source), (own, reported) in sorted(payments.items(), key=lambda item: item[0][:2]):
        account = (own + reported)[0].origin
        if not is_spousal(account):
            continue
        amount = sum(one.amount for one in own + reported)
        part = min(amount, pool)
        if source == _FUND:
            paid[account_id] = paid.get(account_id, 0.0) + amount
            part = min(part, max(0.0, paid[account_id] - account.minimum.amount))
        together = married is None or month_number(year, month) >= married
        if not together or any(who.residence_at(year, month).country != "CA" for who in (owner, contributor)):
            part = 0.0
        pool -= part
        template = (own + reported)[0]
        _set(contributor, reported, part, template)
        _set(owner, own, amount - part, template)


def _set(person: Any, entries: list, wanted: float, template: Any) -> None:
    """Make ``entries`` of ``person``'s ledger, a month's from one plan, come to ``wanted``."""
    held = sum(one.amount for one in entries)
    if round(wanted - held, 9) == 0:
        return
    if held > 0:
        for one in entries:
            one.amount *= wanted / held
        if wanted <= 0:
            gone = {id(one) for one in entries}
            person.income.entries[:] = [one for one in person.income.entries if id(one) not in gone]
        person.income.touch()
    else:
        person.income.append(replace(template, amount=wanted))


def settle_at_death(person: Any, year: int) -> None:
    """Settle ``year``'s withdrawals from spousal plans at ``person``'s death, before anything passes. Those of ``person``
    stand as they are by the contributions so far. Those ``person`` contributed to are the owner's: the spouse's, and
    those of a spouse who died earlier in the year."""
    spouse = person.spouse
    if spouse is not None and not spouse.is_deceased:
        settle_attribution(person, year)
        if "CA" in spouse.profiles:
            person.profile("CA").reported_by_spouse = [(spouse, one) for one in _entries(spouse, person)]
            settle_attribution(spouse, year)
    earlier = person.deceased_spouse_this_year
    if earlier is None or "CA" not in earlier.profiles:
        return
    for contributor, entry in earlier.profile("CA").reported_by_spouse:
        if contributor is person:
            earlier.income.append(replace(entry))
            _set(person, [entry], 0.0, entry)
