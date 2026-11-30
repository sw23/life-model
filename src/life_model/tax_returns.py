# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Every settled return of a run, by tax system: :class:`TaxReturns` (``model.tax_returns``, ``RunResult.tax_returns``).

Each return is keyed ``(system, year, unit_id)``, where ``unit_id`` is the ``unique_id`` of the filing unit's first
member. A system's record is its :class:`~life_model.tax_system.TaxResult`, whose ``detail`` is the system's own
record when it keeps one; :meth:`TaxReturns.result`, :meth:`~TaxReturns.results_for_year`,
:meth:`~TaxReturns.system_keys` and :meth:`~TaxReturns.units_for_year` read every system's returns the same way.

**Two-part keys.** A pack that sets ``Country.legacy_return_keys`` (the U.S.) keeps its returns under the two-part
key ``(year, unit_id)`` as well: they are the dict's own items, so iteration, ``len``, ``returns[(year, unit_id)]``,
``returns[year]`` (a year with one such return) and :meth:`~TaxReturns.for_year` mean that system's records. Its
pack stores each record under its two-part key, and the record answers ``neutral_result()`` (its
:class:`~life_model.tax_system.TaxResult`). Every other system's results are recorded by the tax coordinator
(:meth:`~TaxReturns.record`) and kept in :attr:`~TaxReturns.results`.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .tax_system import TaxResult

__all__ = ["ReturnUnit", "TaxReturns", "legacy_return_system"]


# The registry (``life_model.countries``), bound on first use: the packs import this module while it discovers them.
_REGISTRY: Any = None
# The answer of ``legacy_return_system`` and what it was read from: the registry's generation and its listing function
# (a test may stand in another).
_LEGACY_GENERATION = -1
_LEGACY_LISTING: Any = None
_LEGACY_CODE: str | None = None


def legacy_return_system() -> str | None:
    """The code of the registered country whose returns also answer to the two-part ``(year, unit_id)`` key (the
    first, in registry order, whose pack sets ``Country.legacy_return_keys``), or None. Kept until the registry
    changes."""
    global _REGISTRY, _LEGACY_GENERATION, _LEGACY_LISTING, _LEGACY_CODE
    registry = _REGISTRY
    if registry is None:
        from . import countries as registry

        _REGISTRY = registry
    listing = registry.known_countries
    generation = registry.registry_generation()
    if generation != _LEGACY_GENERATION or listing is not _LEGACY_LISTING:
        _LEGACY_CODE = next((country.code for country in listing() if country.legacy_return_keys), None)
        _LEGACY_GENERATION, _LEGACY_LISTING = generation, listing
    return _LEGACY_CODE


@dataclass(frozen=True)
class ReturnUnit:
    """The people one return was filed for: the system, the year, the unit's id and its members' ids and names."""

    system: str
    year: int
    unit_id: int
    member_ids: tuple[int, ...]
    member_names: tuple[str, ...]


class TaxReturns(dict):
    """Every settled return, by system (see the module docstring).

    As a dict it is ``{(year, unit_id): record}``: the returns of the system with the two-part keys
    (:func:`legacy_return_system`), each its own record. ``returns[(system, year, unit_id)]`` is any system's record
    (the :class:`~life_model.tax_system.TaxResult`'s ``detail``, or the result itself when the system keeps none).
    """

    def __init__(
        self,
        *args,
        results: "dict[tuple[str, int, int], TaxResult] | None" = None,
        members: "dict[tuple[str, int, int], tuple[tuple[int, str], ...]] | None" = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        #: The results of the systems without two-part keys, ``{(system, year, unit_id): TaxResult}``, in the order
        #: they were settled.
        self.results: dict[tuple[str, int, int], TaxResult] = dict(results or {})
        #: The members each of those results was filed for, ``{(system, year, unit_id): ((id, name), ...)}``.
        self.members: dict[tuple[str, int, int], tuple[tuple[int, str], ...]] = dict(members or {})

    def __getitem__(self, key):
        if isinstance(key, int):
            matches = self.for_year(key)
            if len(matches) == 1:
                return matches[0]
            if not matches:
                raise KeyError(key)
            raise KeyError(f"{len(matches)} returns were filed in {key}; index by (year, unit_id) or use for_year()")
        if isinstance(key, tuple) and len(key) == 3:
            system, year, unit_id = key
            if system == legacy_return_system():
                return super().__getitem__((year, unit_id))
            result = self.results[key]
            return result.detail if result.detail is not None else result
        return super().__getitem__(key)

    def __contains__(self, key) -> bool:
        if isinstance(key, tuple) and len(key) == 3:
            system, year, unit_id = key
            if system == legacy_return_system():
                return super().__contains__((year, unit_id))
            return key in self.results
        return super().__contains__(key)

    def get(self, key, default=None):
        if isinstance(key, tuple) and len(key) == 3:
            return self[key] if self.__contains__(key) else default
        return super().get(key, default)

    def for_year(self, year: int) -> list[Any]:
        """The two-part-key system's returns filed for ``year`` (one per filing unit), in unit order."""
        return [record for (y, _), record in sorted(self.items()) if y == year]

    def record(self, system: str, unit_id: int, result: "TaxResult", *, members: "tuple[Any, ...]" = ()) -> None:
        """Record ``system``'s ``result`` for the filing unit whose first member is ``unit_id``, filed for ``members``
        (the people; their ids and names are kept). The two-part-key system's pack stores its own records instead."""
        key = (system, result.year, unit_id)
        self.results[key] = result
        if members:
            self.members[key] = tuple((member.unique_id, member.name) for member in members)

    def system_keys(self) -> "list[tuple[str, int, int]]":
        """Every return's ``(system, year, unit_id)``: the two-part-key system's first, then the others, each
        sorted."""
        legacy = legacy_return_system()
        own = [(legacy, y, u) for y, u in sorted(self)] if legacy is not None else []
        return own + sorted(self.results)

    def result(self, key: "tuple[str, int, int]") -> "TaxResult":
        """The neutral :class:`~life_model.tax_system.TaxResult` of the return ``key`` (``(system, year, unit_id)``)."""
        system, year, unit_id = key
        if system == legacy_return_system():
            return super().__getitem__((year, unit_id)).neutral_result()
        return self.results[key]

    def results_for_year(self, year: int) -> "list[tuple[str, int, TaxResult]]":
        """``(system, unit_id, TaxResult)`` for every return filed for ``year``: the two-part-key system's first, then
        the others in the order they were settled."""
        legacy = legacy_return_system()
        found = [(legacy, u, r.neutral_result()) for (y, u), r in sorted(self.items()) if y == year]
        found += [(sy, u, r) for (sy, y, u), r in self.results.items() if y == year]
        return found

    def units_for_year(self, year: int) -> list[ReturnUnit]:
        """Who every return filed for ``year`` was filed for, in the order of :meth:`results_for_year`. A record that
        names its members (``member_ids`` and ``member_names``) gives them; another system's result gives the
        members it was recorded with, else its ``by_member`` ids."""
        legacy = legacy_return_system()
        units = []
        for (y, unit_id), record in sorted(self.items()):
            if y == year:
                ids = tuple(getattr(record, "member_ids", ()) or (unit_id,))
                names = tuple(getattr(record, "member_names", ()) or (str(i) for i in ids))
                units.append(ReturnUnit(legacy or "", year, unit_id, ids, names))
        for key, result in self.results.items():
            system, y, unit_id = key
            if y != year:
                continue
            members = self.members.get(key)
            if members:
                ids, names = tuple(i for i, _ in members), tuple(n for _, n in members)
            else:
                ids = tuple(result.by_member) or (unit_id,)
                names = tuple(str(i) for i in ids)
            units.append(ReturnUnit(system, year, unit_id, ids, names))
        return units
