# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Fields of the neutral models that only some countries' rules read, given where none of those countries is concerned.

Each country's fragment says which fields its rules read and for whom or what (``SpecFragment.fields``,
:class:`~life_model.spec.fragments.CountryField`). :func:`check_country_fields` finds each one that the spec gives a value, and
says so when no country that reads it is concerned: the municipality of a home in a country without a municipal transfer tax, a
term of one country's tax law on a job in another. That is a warning (``unused_field``), or an error where the engine would use the
term and give a wrong result."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any

from pydantic import BaseModel

from ..countries import UnknownCountryError, get_country
from .fragments import CountryField, account_country, fragments
from .schema import SITUS_MODELS, Home, Person

__all__ = ["check_country_fields", "drop_unread_terms"]

#: The field of an event that creates an item of each of a person's lists.
_CREATED = {"accounts": "account", "jobs": "new_job", "housing": "home"}


@dataclass(frozen=True)
class _Place:
    """A part of the spec on the way to a field: its path, whose it is, and the job, account, loan, policy or home it is or is in."""

    path: str
    holder: Any
    person: "Person | None" = None
    item: Any = None


def _named(country: str) -> str:
    return f"{get_country(country).name} ({country})"


def _states(holder: Any, name: str) -> Any:
    """What ``holder`` gives its field ``name``, or None for its default or an empty block."""
    value, info = getattr(holder, name), type(holder).model_fields[name]
    if not info.is_required() and value == info.get_default(call_default_factory=True):
        return None
    if isinstance(value, BaseModel) and not value.model_dump(exclude_none=True):
        return None
    return value


class _CountryFields:
    """The check of one spec (``checker``: the validator's)."""

    def __init__(self, checker: Any):
        self.checker = checker
        self.spec = checker.spec

    @cached_property
    def country_of(self) -> dict[int, str]:
        """The country of each item, by its ``id()``: the one it names, else where its owner lives when they get it."""
        found = {}
        for path, item, first in self.checker._situs_items():
            country = item.country
            if country is None and path.startswith("events[") and account_country(item) is None:
                event = self.spec.events[int(path[len("events[") : path.index("]")])]
                owner, month = self.checker.people.get(event.person), self.checker.month_of(event)
                country = first if owner is None or month is None else self.checker.country_in(owner, month)
            found[id(item)] = country or first
        return found

    @cached_property
    def homes(self) -> dict[str, Any]:
        """Each home of the spec with an id, by it."""
        items = (item for _, item, _ in self.checker._situs_items())
        return {item.id: item for item in items if isinstance(item, Home) and item.id is not None}

    def places(self, path: str) -> Iterator[_Place]:
        """Every part of the spec that has the field at ``path``, given or not."""
        *way, name = path.split(".")
        ways = [way]
        if len(way) > 1 and way[0] == "people[]" and (created := _CREATED.get(way[1].removesuffix("[]"))):
            ways.append(["events[]", created, *way[2:]])
        for tokens in ways:
            for place in self._along(_Place("", self.spec), tokens):
                if name in type(place.holder).model_fields:
                    yield place

    def _along(self, place: _Place, way: list[str]) -> Iterator[_Place]:
        if not way:
            yield place
            return
        name = way[0].removesuffix("[]")
        inner = getattr(place.holder, name, None)
        if inner is None:
            return
        prefix = f"{place.path}.{name}" if place.path else name
        found = [(f"{prefix}[{k}]", item) for k, item in enumerate(inner)] if way[0] != name else [(prefix, inner)]
        for path, holder in found:
            if isinstance(holder, BaseModel):
                yield from self._along(self._into(replace(place, path=path, holder=holder)), way[1:])

    def _into(self, place: _Place) -> _Place:
        """``place`` with whose it is and the item it is in, when its holder says."""
        holder = place.holder
        if isinstance(holder, Person):
            return replace(place, person=holder)
        if type(holder).__name__ in SITUS_MODELS:
            return replace(place, item=holder)
        if place.person is None and isinstance(getattr(holder, "person", None), str):
            home = getattr(holder, "home", None) or getattr(holder, "debt", None)
            home = (
                self.homes.get(home) if isinstance(home, str) else home
            )  # (a purchase has the home itself, a refinance its id)
            return replace(place, person=self.checker.people.get(holder.person), item=home)
        return place

    def reads(self, country: str, read_for: str | None, place: _Place) -> bool:
        """Whether ``country``, which reads a field for ``read_for``, reads it at ``place`` (also when that cannot be told)."""
        checker, person = self.checker, place.person
        if read_for is None:
            return True
        if read_for == "item":
            return place.item is None or self.country_of.get(id(place.item), country) == country
        if read_for == "resident":
            people = self.spec.people if person is None else [person]
            return any(country in checker.lived_in(one) for one in people)
        if person is None:
            return True
        couple = checker.couple_of(person)
        if any(checker.taxed_by(country, one) for one in couple):
            return True
        return read_for == "tied" and not checker.have_items(country).isdisjoint(one.id for one in couple)

    def why(self, field: CountryField, place: _Place) -> str:
        """Why no country reads ``field`` at ``place``."""
        if field.read_for == "item":
            return f"the {type(place.item).SITUS_NOUN} is in {_named(self.country_of[id(place.item)])}"
        if place.person is None:
            return "nobody in the household lives there"
        name = place.person.name
        if field.read_for == "resident":
            return f"{name} does not live there"
        return f"that country does not tax {name}"

    def check(self) -> None:
        read: dict[str, list[tuple[str, CountryField]]] = {}
        for fragment in fragments():
            for field in fragment.fields:
                read.setdefault(field.path, []).append((str(fragment.country), field))
        for path, readers in read.items():
            name = path.rpartition(".")[2]
            for place in self.places(path):
                value = _states(place.holder, name)
                concerned = [(c, field) for c, field in readers if not field.values or value in field.values]
                if value is None or not concerned:
                    continue
                try:
                    if any(self.reads(country, field.read_for, place) for country, field in concerned):
                        continue
                    self.report(place, name, value, concerned)
                except UnknownCountryError:
                    continue  # (reported by the checks of the countries)

    def drop(self) -> None:
        """Take out each term of a country's own law that nobody reads (:func:`drop_unread_terms`)."""
        for fragment in fragments():
            for field in fragment.fields:
                if not field.own or field.values:
                    continue
                name = field.path.rpartition(".")[2]
                for place in list(self.places(field.path)):
                    stated = _states(place.holder, name) is not None
                    if place.path.startswith("events["):
                        continue  # (an event to come is as the household wrote it)
                    if stated and not self.reads(str(fragment.country), field.read_for, place):
                        default = type(place.holder).model_fields[name].get_default(call_default_factory=True)
                        setattr(place.holder, name, default)
        for person in self.spec.people:
            if person.tax_history is not None and not person.tax_history.model_dump(exclude_none=True):
                person.tax_history = None

    def report(self, place: _Place, name: str, value: Any, readers: list[tuple[str, CountryField]]) -> None:
        field, checker = readers[0][1], self.checker
        said = f"{name}: {value}" if field.values else name
        countries, why = " and ".join(_named(country) for country, _ in readers), self.why(field, place)
        where, more = f"{place.path}.{name}" if place.path else name, f" {field.otherwise}" if field.otherwise else ""
        if field.refused is not None:
            message = f"{said} is a term of the law of {countries}, and {why}.{more}"
            checker.error(where, message, field.fix, field.refused)
        else:
            message = f"{said} is not used: only the rules of {countries} read it, and {why}.{more}"
            checker.warn(where, message, field.fix, "unused_field")


def drop_unread_terms(spec: Any, config: Any) -> None:
    """Leave out of ``spec``, a household saved during a run, what it says in the terms of a country's own law that is not concerned
    with it: a refinanced mortgage knows what part of it is the U.S.'s acquisition debt, wherever the home is."""
    from .validate import _SpecChecker

    _CountryFields(_SpecChecker(spec, config)).drop()


def check_country_fields(checker: Any) -> None:
    """Report each field that the spec of the validator ``checker`` gives and no country reads there (see the module docstring)."""
    _CountryFields(checker).check()
