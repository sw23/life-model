# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a spec's events add and need, and the order the events of one day fire in: the compiler
(:mod:`life_model.spec.events`) and the validator read the same order here."""

import functools
from collections.abc import Callable, Iterable, Mapping
from typing import Any, cast

from .fragments import event_account_fields
from .schema import (
    AddAccountEvent,
    BuyHomeEvent,
    ChangeContributionEvent,
    ChangeJobEvent,
    ContributeEvent,
    EndRentalEvent,
    Job401k,
    MortgageMaturityEvent,
    MortgagePrepaymentEvent,
    MortgageRenewalEvent,
    Pension,
    RefinanceEvent,
    ReserveCashEvent,
    SellHomeEvent,
    StartRentalEvent,
    StopContributionEvent,
)

__all__ = ["ADDED", "FiringOrder", "account_targets", "along", "event_items", "event_targets"]

#: What the collections an event can add to hold.
ADDED = {"housing": "home", "accounts": "account", "jobs": "job"}


def along(event: Any, by_id: Mapping[str, Any], known: dict[int, Any], figure: Callable[[Any, Any], Any]) -> Any:
    """``figure(event, that of its anchor)``: a fact of an ``event`` that can be timed relative to another, its anchor, which can be
    too. The anchor's is None for an event with a date of its own, for an anchor there is not, and where a chain goes round a
    circle. ``known`` keeps the fact of each event by its ``id()``, so a chain is walked once (and without recursion:
    it can be long)."""

    def anchor(event: Any) -> Any:
        return None if event.at.relative is None else by_id.get(event.at.relative.after)

    chain: dict[int, Any] = {}
    here = event
    while here is not None and id(here) not in known and id(here) not in chain:
        chain[id(here)] = here
        here = anchor(here)
    for key, each in reversed(chain.items()):
        known[key] = figure(each, known.get(id(anchor(each))))
    return known[id(event)]


def event_items(event: Any) -> list[tuple[str, Any]]:
    """Items an event creates (with the collection they join)."""
    items: list[tuple[str, Any]] = []
    if isinstance(event, ChangeJobEvent) and event.new_job is not None:
        items.append(("jobs", event.new_job))
    if isinstance(event, StartRentalEvent):
        items.append(("housing", event.rental))
    if isinstance(event, BuyHomeEvent):
        items.append(("housing", event.home))
    if isinstance(event, AddAccountEvent):
        items.append(("accounts", event.account))
    return items


def event_targets(event: Any) -> list[tuple[str, str]]:
    """The ``(field, id)`` of each home, account and job an event needs to be there."""
    found: list[tuple[str, str | None]] = []
    if isinstance(event, MortgageRenewalEvent | MortgageMaturityEvent | MortgagePrepaymentEvent | SellHomeEvent):
        found = [("home", event.home)]
    elif isinstance(event, RefinanceEvent):
        found = [("debt", event.debt)]
    elif isinstance(event, EndRentalEvent):
        found = [("rental", event.rental)]
    elif isinstance(event, ContributeEvent | StopContributionEvent | ChangeContributionEvent):
        found = [("account", event.account)]
    elif isinstance(event, ReserveCashEvent):
        found = [("bank", event.bank)]
    elif isinstance(event, ChangeJobEvent):
        found = [("job", event.job)]
    elif isinstance(event, AddAccountEvent):
        found = [(f"account.{field}", target) for field, target in account_targets(event.account)]
    else:  # a country's own event says which of its fields name accounts
        found = [(field, getattr(event, field)) for field in event_account_fields(event.action)]
    return [(field, target) for field, target in found if target is not None]


def account_targets(account: Any) -> list[tuple[str, str | None]]:
    """The job a 401(k) or a pension is of, and the account a pension's lump sum goes to."""
    if isinstance(account, Job401k):
        return [("job", account.job)]
    if isinstance(account, Pension):
        return [("job", account.job), ("rollover_account", account.rollover_account)]
    return []


class FiringOrder:
    """The order the ``events`` fire in. ``natural`` gives an event's day (whatever tells two days, or two stages of one,
    apart) and its sort key among the events, a tuple that no other event's starts with (None: its date does not resolve).

    On one day an event fires after the event that adds the account or the job it names, and after the one it is timed
    relative to, whatever the natural keys say; otherwise the natural order stands. (A home is bought and then sold or
    refinanced in the natural order, which ids can change.)"""

    def __init__(self, events: Iterable[Any], natural: Callable[[Any], tuple[Any, tuple] | None]):
        self.natural = natural
        self._events = events = list(events)
        self._by_id = {event.id: event for event in events if event.id is not None}
        self._added_by = {
            item.id: event
            for event in events
            for collection, item in event_items(event)
            if item.id is not None and collection != "housing"
        }

    def _before(self, event: Any) -> list[Any]:
        """The events that ``event`` follows when they are of its day, each once."""
        found = [self._added_by.get(target) for _, target in event_targets(event)]
        if event.at.relative is not None:
            found.append(self._by_id.get(event.at.relative.after))
        return list({id(other): other for other in found if other is not None and other is not event}.values())

    @functools.cached_property
    def _keys(self) -> dict[int, tuple]:
        """The key of each dated event, by its ``id()``. Every event is placed once, after those it follows (a walk without
        recursion: a chain can be long). Of events that follow one another round a circle, the first to fire by the
        natural order goes after the rest."""
        placed = {id(event): self.natural(event) for event in self._events}
        dated = [(found, event) for event in self._events if (found := placed[id(event)]) is not None]
        keys: dict[int, tuple] = {}
        for _, event in sorted(dated, key=lambda item: item[0][1]):
            waiting = [] if id(event) in keys else [event]
            begun: dict[int, list[Any]] = {}
            while waiting:
                current = waiting[-1]
                day, natural = cast(tuple, placed[id(current)])
                if id(current) not in begun:
                    same_day = [other for other in self._before(current) if (at := placed[id(other)]) and at[0] == day]
                    begun[id(current)] = same_day
                    waiting += [other for other in same_day if id(other) not in keys and id(other) not in begun]
                    continue
                waiting.pop()
                if id(current) in keys:
                    continue
                after = [(*keys[id(other)], 1, *natural) for other in begun[id(current)] if id(other) in keys]
                keys[id(current)] = max((natural, *after))
        return keys

    def key(self, event: Any) -> tuple | None:
        """The sort key of ``event`` (None: its date does not resolve). It is the natural one, or that of the last event it
        follows with ``1`` and its own after it."""
        return self._keys.get(id(event))
