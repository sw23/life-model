# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tax treaties between two countries, looked up by the pair (Plan 37-D3).

A :class:`Treaty` is data only: the tax systems and the coordinator read it, and there is no
treaty-specific code. With no treaty there is no tie-breaker: a resident of both countries is taxed as a
resident by both, and each credits source-country tax under its own rules.

Plan 37 reads :attr:`Treaty.ordering`, and the public pensions (Plan 38.3) :attr:`Treaty.totalization`.
The other fields are typed placeholders that Plan 40A (40A-D1) fills in. The registry starts empty; tests
register stub treaties with ``test_only=True`` and remove them with :func:`unregister_treaty`.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from ...jurisdiction import Jurisdiction

__all__ = ["Treaty", "known_treaties", "register_treaty", "treaty_for", "unregister_treaty"]


@dataclass(frozen=True)
class Treaty:
    """The treaty between the two countries in ``pair``."""

    #: The two country codes.
    pair: frozenset[str]
    #: The order the coordinator runs the two systems in, overriding its default (Plan 37-D3); None keeps
    #: the default.
    ordering: tuple[str, ...] | None = None
    #: Plan 40A: the residence tie-breaker tests, in the order they apply; None means no tie-breaker.
    tie_breaker: tuple[str, ...] | None = None
    #: Plan 40A: income category -> its article (who may tax it, the source cap, the residence inclusion).
    articles: Mapping[str, Any] | None = None
    #: Plan 40A: country code -> the foreign account classes it treats as deferred.
    deferral_recognition: Mapping[str, tuple[str, ...]] | None = None
    #: Plan 40A: the re-sourcing rule for a citizenship system after a residence system.
    resourcing: Any | None = None
    #: The totalization agreement linking the two countries' public pensions, a
    #: :class:`~life_model.public_pension.Totalization` (Plan 38.3 reads it, Plan 40A fills it in): a program short
    #: of its own minimum counts a linked program's periods for eligibility.
    totalization: Any | None = None
    #: Plan 40A: the estate-tax article.
    estate: Any | None = None

    def __post_init__(self) -> None:
        pair = frozenset(self.pair)
        if len(pair) != 2:
            raise ValueError(f"Treaty.pair must be two different country codes, got {sorted(pair)}")
        for code in pair:
            Jurisdiction(code)  # validates the code's shape
        object.__setattr__(self, "pair", pair)
        if self.ordering is not None:
            ordering = tuple(self.ordering)
            if len(ordering) != 2 or frozenset(ordering) != pair:
                raise ValueError(f"Treaty.ordering must list the pair's two countries, got {ordering}")
            object.__setattr__(self, "ordering", ordering)
        for name in ("articles", "deferral_recognition"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, MappingProxyType(dict(value)))


_TREATIES: dict[frozenset[str], Treaty] = {}
_TEST_ONLY: set[frozenset[str]] = set()


def treaty_for(a: str, b: str) -> Treaty | None:
    """The treaty between countries ``a`` and ``b`` (in either order), or None when there is none."""
    return _TREATIES.get(frozenset((a, b)))


def known_treaties() -> tuple[Treaty, ...]:
    """Every registered treaty, in registration order."""
    return tuple(_TREATIES.values())


def register_treaty(treaty: Treaty, *, test_only: bool = False) -> Treaty:
    """Register ``treaty`` and return it. A pair can have one treaty."""
    if treaty.pair in _TREATIES:
        raise ValueError(f"a treaty between {' and '.join(sorted(treaty.pair))} is already registered")
    _TREATIES[treaty.pair] = treaty
    if test_only:
        _TEST_ONLY.add(treaty.pair)
    return treaty


def unregister_treaty(a: str, b: str) -> None:
    """Remove the treaty between ``a`` and ``b``, which must have been registered with ``test_only=True``."""
    pair = frozenset((a, b))
    if pair not in _TEST_ONLY:
        raise ValueError(f"only a test-only treaty can be unregistered, not {' and '.join(sorted(pair))}")
    _TEST_ONLY.discard(pair)
    del _TREATIES[pair]
