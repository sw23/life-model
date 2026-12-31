# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The validator checks of what a registered account's owner may have by their age, and of the events that come too late for an
RRSP (among the neutral checks: the CA fragment's ``SpecFragment.check_points``). All are errors:

* ``rrsp_past_conversion_age``: an RRSP held after the year its owner reaches the conversion age (Information Circular
  IC72-22, paragraph 11, on s.146(2)(b.4) of the Income Tax Act);
* ``tfsa_before_eligibility_age``: money in a TFSA before the year its owner reaches the age for one (Information
  Circular IC18-1, paragraph 13, on "qualifying arrangement" in s.146.2(1));
* ``rrif_takes_no_contributions``: a contribution plan into a RRIF, or an event that contributes to one (Information Circular
  IC78-18, paragraph 19, on s.146.3(2)(f): it accepts only what is transferred from another plan);
* ``taken_over_birth_year_misplaced``: the field on an account that is not a RRIF of the start of the run;
* ``event_after_rrsp_became_rrif``: a conversion of an RRSP, a contribution to it, or a Home Buyers' Plan withdrawal or a transfer
  to an FHSA from it, once it is a RRIF: after the conversion age, or after an event that converted it.
"""

from collections.abc import Iterator
from typing import Any

from .accounts import conversion_age

__all__ = ["check_accounts", "late_events", "spent_events"]

CA = "CA"
_RRSP_KINDS = ("rrsp", "spousal_rrsp")
_CONVERT = "convert_rrsp_to_rrif"
#: The events that take an RRSP, named by their ``account``.
_RRSP_EVENTS = (_CONVERT, "hbp_withdrawal", "fhsa_transfer")
#: The events that pay into the account they name, or start to: once, from anybody's bank, or as a plan.
_CONTRIBUTIONS = ("contribute", "change_contribution")


def check_accounts(checker: Any) -> None:
    """Record the findings on the Canadian registered accounts of the validator's ``checker``."""
    held = list(_registered(checker))
    if held:
        checker.findings.extend(
            (*_ages(checker, held), *_taken_over(held), *_plans(checker, held), *_events(checker, held))
        )
    checker.findings.extend(_nothing_to_convert(checker, held))


def _registered(checker: Any) -> Iterator[tuple[str, Any, Any, int | None]]:
    """``(path, owner, account, year)`` of each Canadian registered account of the start (in the run's first year), and of each
    one an event opens (None: a year that does not resolve)."""
    from ...spec import schema as s

    found = [
        (f"people[{i}].accounts[{k}]", person, account, checker.start)
        for i, person in enumerate(checker.spec.people)
        for k, account in enumerate(person.accounts)
    ]
    by_id = _by_id(checker)
    found += [
        (f"events[{i}].account", checker.people[event.person], event.account, _year(checker, event, by_id))
        for i, event in enumerate(checker.spec.events)
        if isinstance(event, s.AddAccountEvent) and event.person in checker.people
    ]
    for path, owner, account, year in found:
        if isinstance(account, s.RegisteredAccount) and account.country == CA:
            yield path, owner, account, year


def _by_id(checker: Any) -> dict:
    return {event.id: event for event in checker.spec.events if event.id is not None}


def _year(checker: Any, event: Any, by_id: dict) -> int | None:
    return checker.resolve(event.at, event.person, by_id)


def _birth_year(checker: Any, person: Any) -> int:
    return int(person.birth.split("-")[0]) if person.birth is not None else checker.start - person.age


def _ages(checker: Any, held: list) -> Iterator:
    from ...spec.validate import ERROR, Finding
    from .validate import first_law

    first = first_law(checker.config)
    law = None if first is None or first.accounts is None else first.accounts.tfsa
    last_age = conversion_age()
    for path, owner, account, year in held:
        if year is None:
            continue
        turning = year - _birth_year(checker, owner)
        if account.kind in _RRSP_KINDS and turning > last_age:
            yield Finding(
                ERROR,
                f"{path}.kind",
                f"{owner.name} cannot hold an RRSP in {year}: it ends by December 31 of the year its owner turns {last_age}.",
                "make it a rrif (kind: rrif), which pays its minimum from the first year.",
                "rrsp_past_conversion_age",
            )
        if account.kind == "tfsa" and account.balance and law is not None and turning < law.eligibility_age:
            yield Finding(
                ERROR,
                f"{path}.balance",
                f"{owner.name} cannot have money in a TFSA in {year}: one can be opened at {law.eligibility_age}.",
                "remove the account, or check the age or birth.",
                "tfsa_before_eligibility_age",
            )


def _taken_over(held: list) -> Iterator:
    from ...spec.validate import ERROR, Finding

    for path, _, account, _ in held:
        since = None if account.canada is None else account.canada.taken_over_birth_year
        if since is not None and (account.kind != "rrif" or path.startswith("events[")):
            yield Finding(
                ERROR,
                f"{path}.canada.taken_over_birth_year",
                "only a RRIF held at the start of the run was taken over from a spouse who died.",
                "give it on that rrif account; a RRIF taken over in the run keeps the age by itself.",
                "taken_over_birth_year_misplaced",
            )


def _plans(checker: Any, held: list) -> Iterator:
    """The contribution plans of each person into a RRIF of theirs, and the events that contribute to a RRIF. (A plan into an
    RRSP ends when it becomes a RRIF.)"""
    from ...spec.validate import ERROR, Finding

    rrifs = {(owner.id, account.id) for _, owner, account, _ in held if account.kind == "rrif"}
    for i, person in enumerate(checker.spec.people):
        for k, plan in enumerate(person.contribution_plans or ()):
            if (person.id, plan.account) in rrifs:
                yield Finding(
                    ERROR,
                    f"people[{i}].contribution_plans[{k}].account",
                    f"{plan.account!r} is a RRIF, which takes no contributions: the plan would never pay.",
                    "remove the plan, or save in an rrsp (up to the year of the conversion age), a tfsa or a brokerage account.",
                    "rrif_takes_no_contributions",
                )
    named = {account for _, account in rrifs if account is not None}
    for i, event in enumerate(checker.spec.events):
        if event.action in _CONTRIBUTIONS and event.account in named:
            yield Finding(
                ERROR,
                f"events[{i}].account",
                f"{event.account!r} is a RRIF, which takes no contributions: the event would do nothing.",
                "remove the event, or name an rrsp (up to the year of the conversion age), a tfsa or a brokerage account.",
                "rrif_takes_no_contributions",
            )


def _events(checker: Any, held: list) -> Iterator:
    """The events on an RRSP that is a RRIF by then."""
    from ...spec.validate import ERROR, Finding

    last_age = conversion_age()
    for i, event, owner, by_age, since in late_events(checker, held):
        what = "the person's RRSPs have been RRIFs" if event.account is None else f"{event.account!r} has been a RRIF"
        how = f"since the end of {by_age}, the year {checker.people[owner].name} turned {last_age}"
        yield Finding(
            ERROR,
            f"events[{i}]",
            f"the event ({event.action!r}) comes too late: {what} {how if since == by_age else f'since the conversion in {since}'}.",
            "remove the event, or date it before the account becomes a RRIF.",
            "event_after_rrsp_became_rrif",
        )


def _nothing_to_convert(checker: Any, held: list) -> Iterator:
    """The ``convert_rrsp_to_rrif`` events that name no account, of somebody who has none to convert."""
    from ...spec.validate import ERROR, Finding

    for i, event in enumerate(checker.spec.events):
        if event.action == _CONVERT and event.account is None and not _can_have_rrsp(checker, held, event):
            yield Finding(
                ERROR,
                f"events[{i}]",
                f"{checker.people[event.person].name} has nothing to convert: neither they nor a spouse have a Canadian RRSP "
                "(rrsp or spousal_rrsp).",
                "remove the event, or add the account: {kind: rrsp, country: CA, ...}.",
                "no_rrsp_account",
            )


def _can_have_rrsp(checker: Any, held: list, event: Any) -> bool:
    """Whether the person of ``event`` has an RRSP at some time in the run: one of theirs, or of a spouse whose death leaves it
    to them, or an FHSA, whose money goes to an RRSP when it closes. (An unknown person is the neutral checks' to report.)"""
    if event.person not in checker.people:
        return True
    couple = {one.id for one in checker.couple_of(checker.people[event.person])}
    return any(owner.id in couple and account.kind in (*_RRSP_KINDS, "fhsa") for _, owner, account, _ in held)


def late_events(checker: Any, held: "list | None" = None) -> Iterator[tuple[int, Any, str, int, int]]:
    """``(index, event, owner, by_age, since)`` of each event on an RRSP that is a RRIF by then: its owner, the year they reach the
    conversion age, and the year it became one in (that, or that of an earlier event). ``held``: :func:`_registered`'s."""
    from ...spec import schema as s

    held = list(_registered(checker)) if held is None else held
    rrsps = {
        account.id: owner.id for _, owner, account, _ in held if account.kind in _RRSP_KINDS and account.id is not None
    }
    #: The RRSPs there are at the date reached.
    there = {account.id for path, _, account, _ in held if path.startswith("people[") and account.id in rrsps}
    by_id = _by_id(checker)
    dated = []
    for i, event in enumerate(checker.spec.events):
        opens = isinstance(event, s.AddAccountEvent) and getattr(event.account, "id", None) in rrsps
        if (opens or event.action in (*_RRSP_EVENTS, *_CONTRIBUTIONS)) and event.person in checker.people:
            order = checker.firing_order(event, by_id, i)
            if order is not None:
                dated.append((order, i, event))
    #: The year each RRSP was converted in by an event.
    converted: dict[str, int] = {}
    for _, i, event in sorted(dated, key=lambda one: one[0]):
        if isinstance(event, s.AddAccountEvent):
            there.add(event.account.id)
            continue
        year, key = _year(checker, event, by_id), event.account
        owner = event.person if key is None else rrsps.get(key)
        if owner is None or (owner != event.person and event.action != "contribute"):
            continue  # an fhsa, or an account that is not the person's (``unknown_reference``)
        by_age = _birth_year(checker, checker.people[owner]) + conversion_age()
        if year > by_age or key in converted:
            yield i, event, owner, by_age, min(by_age, converted.get(key, by_age))
        elif event.action == _CONVERT:
            mine = [one for one, owner in rrsps.items() if owner == event.person] if key is None else [key]
            converted.update(dict.fromkeys(there.intersection(mine), year))


def spent_events(extract: Any) -> list:
    """The events of a household being saved that do nothing by now (the CA fragment's ``events`` extractor): on an account of the
    person's that is no longer of a kind the event takes (an RRSP that became a RRIF, an FHSA that closed), a contribution to a
    RRIF, or that will be a RRIF
    by its date."""
    from ...spec.validate import _SpecChecker
    from .validate import EVENT_ACCOUNTS

    spec = extract.household
    if not any(event.action in EVENT_ACCOUNTS or event.action in _CONTRIBUTIONS for event in spec.events):
        return []
    checker = _SpecChecker(spec, extract.extractor.config)
    held = list(_registered(checker))
    kinds = {(owner.id, account.id): account.kind for _, owner, account, _ in held if account.id is not None}

    rrifs = {account for (_, account), kind in kinds.items() if kind == "rrif"}

    def changed(event: Any) -> bool:
        if event.action == _CONVERT and event.account is None:
            return not _can_have_rrsp(checker, held, event)
        if event.action in _CONTRIBUTIONS:
            return event.account in rrifs
        fields = EVENT_ACCOUNTS.get(event.action, {}).items()
        named = [(kinds.get((event.person, getattr(event, name))), taken) for name, taken in fields]
        if any(kind is not None and kind not in taken for kind, taken in named):
            return True
        # A transfer that had an FHSA at one end.
        return (
            event.action == "fhsa_transfer" and None not in (ends := [kind for kind, _ in named]) and "fhsa" not in ends
        )

    late = [event for _, event, *_ in late_events(checker, held)]
    return late + [event for event in spec.events if changed(event)]
