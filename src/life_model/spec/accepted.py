# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The entries of ``meta.accepted_warnings`` that name one place, ``code@path``: which warning's path one is for
(:func:`accepted_place`), and the same place in another order of the household's lists (:func:`with_ids`)."""

import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from .schema import HouseholdSpec

__all__ = ["Place", "accepted_place", "with_ids"]

#: A field's name, or what is in the brackets after one.
_STEP = re.compile(r"(\w+)|\[([^\]]*)\]")


class Place(NamedTuple):
    """An entry's place in a household."""

    code: str
    #: The path as the validator shows it, each item by its number; ``""`` for an entry without one.
    path: str
    #: The path with the id of each item that has one, in the household it was looked up for; None when that has not all of it.
    named: str | None
    #: Whether the household has the place.
    exists: bool


def _number(items: Sequence, key: str) -> int | None:
    """Which of ``items`` the ``key`` in brackets names: the one with that id, else the one with that number."""
    ids = [getattr(item, "id", None) for item in items]
    if key in ids:
        return ids.index(key)
    return int(key) if key.isdigit() and int(key) < len(items) else None


def _same(items: Any, item: Any, k: int, count: int) -> int | None:
    """Where ``item``, the one with the number ``k`` of ``count``, is in the list ``items`` of another state of the household."""
    if not isinstance(items, Sequence):
        return None
    name = getattr(item, "id", None)
    for j, other in enumerate(items):
        if getattr(other, "id", None) == name if name is not None else other == item:
            return j
    return k if name is None and len(items) == count else None


def _field(holder: Any, name: str) -> tuple[Any, bool]:
    """The field ``name`` (as a file writes it) of ``holder``, and whether there is one."""
    if isinstance(holder, Mapping):
        return holder.get(name), name in holder
    fields = getattr(type(holder), "model_fields", {})
    known = next((field for field, info in fields.items() if name in (field, info.alias)), None)
    return (None, False) if known is None else (getattr(holder, known), True)


def _look_up(entry: str, spec: "HouseholdSpec", other: "HouseholdSpec") -> Place:
    code, _, path = entry.partition("@")
    here: Any = spec
    there: Any = other
    exists = kept = True

    def step(part: re.Match) -> tuple[str, str]:
        nonlocal here, there, exists, kept
        name, key = part.groups()
        if key is None:
            here, found = _field(here, name)
            there, _ = _field(there, name)
            exists = exists and found
            return part[0], part[0]
        if isinstance(here, Mapping):
            key = key.strip("'\"")
            exists = exists and key in here
            here = here.get(key)
            there = there.get(key) if isinstance(there, Mapping) else None
            return part[0], part[0]
        k = _number(here, key) if isinstance(here, Sequence) and not isinstance(here, str) else None
        if k is None:
            exists = kept = False
            here = there = None
            return part[0], part[0]
        item = here[k]
        j = _same(there, item, k, len(here))
        kept = kept and j is not None
        here, there = item, None if j is None else there[j]
        return f"[{k}]", f"[{getattr(item, 'id', None) or j}]"

    shown, named, end = "", "", 0
    for part in _STEP.finditer(path):
        gap = path[end : part.start()]
        number, by_id = step(part)
        shown, named, end = shown + gap + number, named + gap + by_id, part.end()
    return Place(code, shown + path[end:], named + path[end:] if exists and kept else None, exists)


def accepted_place(entry: str, spec: "HouseholdSpec") -> Place:
    """The place of ``entry`` in ``spec``. A key in brackets is an id before it is a number: with a person whose id is ``1``,
    ``people[1]`` is that person."""
    return _look_up(entry, spec, spec)


def with_ids(spec: "HouseholdSpec", saved: "HouseholdSpec") -> "HouseholdSpec":
    """``saved``, a later state or another order of ``spec``, with the entries of ``spec`` that name a place naming the same one in
    it: items by their id, those without one by their number in ``saved``. An entry whose item ``saved`` no longer has is
    left out; one for no place in ``spec`` stays as it is."""
    given = spec.meta.accepted_warnings
    if not any("@" in entry for entry in given or ()):
        return saved
    kept = []
    for entry in given or ():
        place = _look_up(entry, spec, saved)
        if place.path and place.exists:
            entry = None if place.named is None else f"{place.code}@{place.named}"
        kept.append(entry)
    entries = sorted({entry for entry in kept if entry is not None}) or None
    return saved.model_copy(update={"meta": saved.meta.model_copy(update={"accepted_warnings": entries})})
