# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Income categories and what each tax system sees of a person's income.

**Categories.** :func:`income_category` names the treaty category of an income entry
(:data:`~life_model.countries.treaties.INCOME_CATEGORIES`): wages, a pension or plan payment (periodic or lump sum,
from the entry's ``attributes``), a public pension, dividends, interest, capital gains (of real property when the
entry says so) and other income. Treaty articles, non-resident withholding rates and the foreign tax credit's
categories are keyed by it.

**Segments.** A tax system's connection to a person is a list of month segments (``RESIDENT``, ``NONRESIDENT``,
``CITIZEN_ABROAD``). :func:`entries_seen` filters the person's entries by them: in a resident month a system sees
every entry, in a non-resident month only the entries sourced in its own country, in a citizen-abroad month every
entry (the system's relief for foreign tax then applies), and in a month it has no connection nothing. How a
part-year return prorates its credits is the system's rule; :func:`months_by_kind` gives it the month counts.

**The residence country's inclusion.** A treaty article can have the residence country include only part of a
category of income sourced in the other country (``Article.residence_inclusion_pct``): :func:`residence_inclusion`
is the share of an entry a residence system includes.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import CITIZEN_ABROAD, NONRESIDENT, RESIDENT, ConnectionKind, Segment

__all__ = [
    "SeenEntry",
    "entries_for",
    "entries_seen",
    "income_category",
    "kind_by_month",
    "months_by_kind",
    "residence_inclusion",
]

_WAGES = frozenset({IncomeType.WAGES, IncomeType.SELF_EMPLOYMENT})
_PENSIONS = frozenset({IncomeType.PENSION, IncomeType.PRETAX_DISTRIBUTION})
_INTEREST = frozenset({IncomeType.INTEREST, IncomeType.TREASURY_INTEREST, IncomeType.TAX_EXEMPT_INTEREST})
_GAINS = frozenset({IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN})
_DIVIDEND_SOURCES = frozenset({"dividend", "dividends"})


def income_category(entry: IncomeEntry) -> str:
    """The treaty income category of ``entry`` (:data:`~life_model.countries.treaties.INCOME_CATEGORIES`).

    A pension or pre-tax plan payment is ``"pension"`` unless its ``attributes`` say ``{"payment": "lump_sum"}``
    (``"pension_lump_sum"``); a capital gain is ``"capital_gains_real_property"`` when its ``attributes`` say
    ``{"asset": "real_property"}``; an ordinary entry booked from dividends is ``"dividends"``.
    """
    kind = entry.income_type
    attributes = entry.attributes or {}
    if kind in _WAGES:
        return "wages"
    if kind in _PENSIONS:
        return "pension_lump_sum" if attributes.get("payment") == "lump_sum" else "pension"
    if kind == IncomeType.SS_BENEFIT:
        return "public_pension"
    if kind == IncomeType.QUALIFIED_DIVIDEND or entry.source in _DIVIDEND_SOURCES:
        return "dividends"
    if kind in _INTEREST:
        return "interest"
    if kind in _GAINS:
        return "capital_gains_real_property" if attributes.get("asset") == "real_property" else "capital_gains"
    return "other"


def kind_by_month(segments: Iterable[Segment]) -> "dict[int, ConnectionKind]":
    """``{month: connection kind}`` for the months the segments cover."""
    return {month: segment.kind for segment in segments for month in range(segment.start_month, segment.end_month + 1)}


def months_by_kind(segments: Iterable[Segment]) -> "dict[ConnectionKind, int]":
    """The number of months of each connection kind (``{RESIDENT: 6, NONRESIDENT: 6}``)."""
    counts: dict[ConnectionKind, int] = {}
    for segment in segments:
        counts[segment.kind] = counts.get(segment.kind, 0) + segment.months
    return counts


@dataclass(frozen=True)
class SeenEntry:
    """One income entry as a system sees it: the month it belongs to, the connection kind of that month and its
    category; ``hypothetical`` for a prospective addition (a draw being sized)."""

    entry: IncomeEntry
    month: int
    kind: ConnectionKind
    category: str
    hypothetical: bool = False

    @property
    def sourced_in(self) -> "str | None":
        """The country the income arises in (None: unknown)."""
        return self.entry.source_country


def entries_for(country: str, entries: Iterable[IncomeEntry], model: Any) -> list[IncomeEntry]:
    """``entries`` without those that the return of another country ``model`` involves posted for itself
    (``TaxSystem.return_sources``): what of a person's income ledger the system of ``country`` has to do with."""
    from ..tax_coordinator import involved_tax_systems

    others = {
        source
        for system in involved_tax_systems(model)
        if system.country != country
        for source in getattr(system, "return_sources", ())
    }
    return [entry for entry in entries if entry.source not in others]


def entries_seen(
    country: str,
    segments: Iterable[Segment],
    entries: Iterable[IncomeEntry],
    hypothetical: Iterable[IncomeEntry] = (),
    *,
    current_month: int,
    model: Any = None,
) -> Iterator[SeenEntry]:
    """The ``entries`` (then the ``hypothetical`` additions) that system ``country`` sees under its ``segments``, in
    order: every entry of a ``RESIDENT`` or ``CITIZEN_ABROAD`` month, and the entries of a ``NONRESIDENT`` month
    sourced in ``country``; with the ``model``, none that another country's return posted for itself (:func:`entries_for`). An entry
    without a month (a hypothetical addition) belongs to ``current_month``."""
    kinds = kind_by_month(segments)
    if model is not None:
        entries = entries_for(country, entries, model)
    for items, is_hypothetical in ((entries, False), (hypothetical, True)):
        for entry in items:
            month = entry.month if entry.month is not None else current_month
            kind = kinds.get(month)
            if kind is None:
                continue
            if kind is NONRESIDENT and entry.source_country != country:
                continue
            yield SeenEntry(entry, month, kind, income_category(entry), is_hypothetical)


def residence_inclusion(country: str, entry: IncomeEntry) -> float:
    """The share (0 to 1) of ``entry`` that ``country``'s system includes in the income of a person resident there
    when it was booked: the treaty article's ``residence_inclusion_pct`` for the entry's category, under the treaty
    between ``country`` and the country the entry is sourced in; all of it for income sourced in ``country`` (or
    nowhere known) and without a treaty or an article for the category."""
    source = entry.source_country
    if source is None or source == country:
        return 1.0
    from ..countries.treaties import treaty_for

    treaty = treaty_for(country, source)
    article = treaty.article(income_category(entry)) if treaty is not None else None
    return 1.0 if article is None else article.residence_inclusion_pct / 100


def is_resident_kind(kind: Any) -> bool:
    """Whether a month of ``kind`` taxes worldwide income (``RESIDENT`` or ``CITIZEN_ABROAD``)."""
    return kind is RESIDENT or kind is CITIZEN_ABROAD
