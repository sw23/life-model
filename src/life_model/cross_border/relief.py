# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Relief from double tax: :class:`ForeignTaxCredit` and :class:`ForeignIncomeExclusion`.

**The credit.** A system that credits foreign tax configures a :class:`ForeignTaxCredit` with its categories
(baskets of income categories, :func:`~.income.income_category`), the limitation and its carryover periods. Each
year, per category:

* the **limit** is the system's tax times the category's foreign-source share of the income (``"proportional"``);
* the **credit** is the foreign tax paid on that category (``TaxInputs.foreign_tax``, keyed ``(country, category)``,
  where the category is a credit category or an income category), at most the limit;
* the **carryforward**: foreign tax beyond the limit carries forward ``carryforward`` years, used oldest first in a
  later year's room under the limit;
* the **carryback**: before carrying forward, an excess is carried back ``carryback`` years into the limit those
  years left unused. A carryback refunds that year's tax on this year's return (the earlier return is not
  reopened).

Carryovers live in the person's profile for the system's country (``profile.foreign_tax_carryovers`` and
``profile.foreign_tax_unused_limits``): :meth:`ForeignTaxCredit.figure` only reads them, and
:meth:`ForeignTaxCredit.record` writes a settled year's.

**Treaty credits and re-sourcing.** A residence system credits a citizenship country's tax on income sourced there
at most at the treaty's cap (``TaxInputs.source_caps``: that percent of the income counts as the foreign tax). A
citizenship system treats income its residence country re-sourced (``TaxInputs.resourced``) as foreign-source in
its category, so its limit covers the residence system's tax on it.

**The exclusion.** :class:`ForeignIncomeExclusion` is an election (``profile.elect(name)``): foreign-source
income of its categories up to the year's limit (prorated by the months abroad) is left out of the base; with
``stacking`` the rest is taxed at the rates it would bear on top of the excluded amount. No credit may use the
foreign tax on the excluded income (:meth:`ForeignIncomeExclusion.creditable`).
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

__all__ = [
    "CategoryCredit",
    "CreditFigures",
    "ForeignIncomeExclusion",
    "ForeignTaxCredit",
    "tax_by_source",
]

#: The default credit category: every income category not in another.
OTHER = None


@dataclass(frozen=True)
class CategoryCredit:
    """One credit category's year, in the system's currency."""

    category: str
    foreign_income: float = 0.0
    foreign_tax: float = 0.0
    limit: float = 0.0
    #: The year's foreign tax credited, and the carryforward used in the room left under the limit.
    credit: float = 0.0
    carryforward_used: float = 0.0
    #: The year's foreign tax beyond the limit, what of it was carried back (refunded on this return), and what
    #: carries forward.
    excess: float = 0.0
    carried_back: float = 0.0
    carried_forward: float = 0.0
    #: The limit left after the credit and the carryforward (a later year's carryback room).
    unused_limit: float = 0.0
    #: ``{year: amount}`` of the carryforwards used, oldest first, and the carryback by year.
    used_from: Mapping[int, float] = field(default_factory=dict)
    back_to: Mapping[int, float] = field(default_factory=dict)


@dataclass(frozen=True)
class CreditFigures:
    """A year's foreign tax credit, by category: :attr:`credit` (this year's tax and carryforwards, at most the
    limits) and :attr:`carried_back` (refunded on this return)."""

    categories: tuple[CategoryCredit, ...] = ()

    @property
    def credit(self) -> float:
        return sum(c.credit + c.carryforward_used for c in self.categories)

    @property
    def carried_back(self) -> float:
        return sum(c.carried_back for c in self.categories)

    @property
    def limit(self) -> float:
        return sum(c.limit for c in self.categories)

    def category(self, name: str) -> CategoryCredit:
        return next(c for c in self.categories if c.category == name)


@dataclass(frozen=True)
class ForeignTaxCredit:
    """A tax system's foreign tax credit (see the module docstring).

    ``categories`` maps each credit category to the income categories in it; the one category given ``None`` takes
    every income category no other lists (the default is one category, ``"general"``, for everything).
    """

    categories: Mapping[str, "frozenset[str] | None"] = field(default_factory=lambda: {"general": None})
    limitation: str = "proportional"
    carryback: int = 1
    carryforward: int = 10

    def __post_init__(self) -> None:
        categories = {
            name: (None if members is None else frozenset(members)) for name, members in dict(self.categories).items()
        }
        if sum(1 for members in categories.values() if members is None) != 1:
            raise ValueError("ForeignTaxCredit.categories needs exactly one category for every other income (None)")
        if self.limitation != "proportional":
            raise ValueError(f"ForeignTaxCredit.limitation: only 'proportional' is modeled, got {self.limitation!r}")
        if self.carryback < 0 or self.carryforward < 0:
            raise ValueError("ForeignTaxCredit carryover periods must be non-negative")
        object.__setattr__(self, "categories", MappingProxyType(categories))

    def category_of(self, name: str) -> str:
        """The credit category of ``name``: a credit category itself, or the one an income category is in."""
        if name in self.categories:
            return name
        rest = None
        for category, members in self.categories.items():
            if members is None:
                rest = category
            elif name in members:
                return category
        return rest  # type: ignore[return-value]

    def by_category(self, amounts: "Iterable[tuple[str, float]]") -> dict[str, float]:
        """``(income or credit category, amount)`` pairs summed by credit category."""
        out: dict[str, float] = {}
        for name, amount in amounts:
            category = self.category_of(name)
            out[category] = out.get(category, 0.0) + amount
        return out

    def figure(
        self,
        *,
        tax: float,
        income: float,
        foreign_income: "Mapping[str, float]",
        foreign_tax: "Mapping[str, float]",
        profile: Any = None,
        year: int,
    ) -> CreditFigures:
        """The year's credit: ``tax`` is the system's tax the credit is limited against, ``income`` the whole
        income it is on, ``foreign_income`` and ``foreign_tax`` the foreign-source income and the foreign tax by
        credit category (see :meth:`by_category`), ``profile`` the person's profile for the system's country (its
        carryovers; None: none). Nothing is recorded."""
        carryovers = getattr(profile, "foreign_tax_carryovers", None) or {}
        unused = getattr(profile, "foreign_tax_unused_limits", None) or {}
        results = []
        for category in self.categories:
            share = foreign_income.get(category, 0.0)
            paid = max(0.0, foreign_tax.get(category, 0.0))
            limit = 0.0
            if tax > 0 and income > 0 and share > 0:
                limit = min(tax, tax * share / income)
            credit = min(paid, limit)
            room = limit - credit
            used: dict[int, float] = {}
            for origin in sorted(carryovers.get(category, {})):
                if room <= 0:
                    break
                if origin < year - self.carryforward or origin >= year:
                    continue
                take = min(room, carryovers[category][origin])
                if take > 0:
                    used[origin] = take
                    room -= take
            excess = paid - credit
            back: dict[int, float] = {}
            left = excess
            for prior in range(year - self.carryback, year):
                if left <= 0:
                    break
                take = min(left, unused.get(category, {}).get(prior, 0.0))
                if take > 0:
                    back[prior] = take
                    left -= take
            results.append(
                CategoryCredit(
                    category,
                    foreign_income=share,
                    foreign_tax=paid,
                    limit=limit,
                    credit=credit,
                    carryforward_used=sum(used.values()),
                    excess=excess,
                    carried_back=excess - left,
                    carried_forward=left if self.carryforward else 0.0,
                    unused_limit=room,
                    used_from=MappingProxyType(used),
                    back_to=MappingProxyType(back),
                )
            )
        return CreditFigures(tuple(results))

    def record(self, profile: Any, year: int, figures: CreditFigures) -> None:
        """Write a settled year's carryovers to ``profile``: the carryforwards used and the limits a carryback used
        are taken off, the year's excess carried forward is added under ``year`` and its unused limit kept for a
        later carryback. Carryforwards older than the period are dropped."""
        carryovers = profile.foreign_tax_carryovers
        unused = profile.foreign_tax_unused_limits
        for c in figures.categories:
            book = carryovers.setdefault(c.category, {})
            for origin, amount in c.used_from.items():
                book[origin] = book.get(origin, 0.0) - amount
            for prior, amount in c.back_to.items():
                limits = unused.setdefault(c.category, {})
                limits[prior] = limits.get(prior, 0.0) - amount
            if c.carried_forward > 0:
                book[year] = book.get(year, 0.0) + c.carried_forward
            for origin in [o for o, amount in book.items() if amount <= 1e-9 or o < year - self.carryforward]:
                del book[origin]
            if not book:
                del carryovers[c.category]
            if self.carryback and c.unused_limit > 0:
                unused.setdefault(c.category, {})[year] = c.unused_limit
            limits = unused.get(c.category)
            if limits is not None:
                for prior in [p for p, amount in limits.items() if amount <= 1e-9 or p < year - self.carryback]:
                    del limits[prior]
                if not limits:
                    del unused[c.category]


def tax_by_source(
    tax: float,
    income: "Mapping[tuple[str, str], float]",
    credits: "Mapping[tuple[str, str], float]",
    category_of: "Callable[[str], str]",
) -> dict[tuple[str, str], tuple[float, float]]:
    """A return's ``tax`` (before its foreign tax credit) spread over its income in proportion to each ``(income
    category, source country)``'s amount, less its share of the credit given for its credit category and source
    (``credits``, keyed ``(credit category, country)``; ``category_of`` maps an income category to its credit
    category): ``{key: (income, tax)}``, what a system reports as
    :attr:`~life_model.tax_system.TaxResult.taxed_by_source`."""
    whole = sum(amount for amount in income.values() if amount > 0)
    pools: dict[tuple[str, str], float] = {}
    for (category, source), amount in income.items():
        if amount > 0:
            key = (category_of(category), source)
            pools[key] = pools.get(key, 0.0) + amount
    out = {}
    for (category, source), amount in income.items():
        if amount <= 0:
            continue
        share = tax * amount / whole if whole > 0 else 0.0
        pool = (category_of(category), source)
        credit = credits.get(pool, 0.0) * amount / pools[pool]
        out[(category, source)] = (amount, max(0.0, share - credit))
    return out


@dataclass(frozen=True)
class ForeignIncomeExclusion:
    """An exclusion-style relief the person elects (``profile.elect(election)`` in the system's country).

    Foreign-source income of ``categories`` (income categories) is excluded up to ``limit`` a year (a number in the
    system's currency, or ``(year) -> amount``), prorated by the months of the year the person lived abroad when
    ``prorate``. With ``stacking`` the remaining income is taxed at the rates it would bear on top of the excluded
    amount (``tax(base + excluded) - tax(excluded)``).
    """

    limit: "float | Callable[[int], float]"
    election: str = "foreign_income_exclusion"
    categories: frozenset[str] = frozenset({"wages"})
    stacking: bool = True
    prorate: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "categories", frozenset(self.categories))

    def elected(self, person: Any, country: str, year: int) -> bool:
        """Whether ``person`` made the election in ``country``'s system for ``year``."""
        profile = person.profiles.get(country)
        return bool(profile is not None and profile.election(self.election, year))

    def limit_for(self, year: int, months_abroad: int = 12) -> float:
        """The year's limit, prorated by ``months_abroad`` when ``prorate``."""
        limit = self.limit(year) if callable(self.limit) else float(self.limit)
        return limit * months_abroad / 12 if self.prorate else limit

    def excluded(self, foreign_income: float, year: int, months_abroad: int = 12) -> float:
        """The amount of ``foreign_income`` (of the exclusion's categories) excluded."""
        return max(0.0, min(foreign_income, self.limit_for(year, months_abroad)))

    def tax(self, rates: "Callable[[float], float]", base: float, excluded: float) -> float:
        """The tax on ``base`` (the income left after the exclusion) under ``rates`` (income -> tax)."""
        if self.stacking and excluded > 0:
            return max(0.0, rates(base + excluded) - rates(excluded))
        return rates(base)

    def creditable(
        self,
        foreign_tax: "Iterable[tuple[str, float]]",
        foreign_income: "Mapping[str, float]",
        excluded: float,
        category_of: "Callable[[str], str]",
    ) -> list[tuple[str, float]]:
        """``foreign_tax`` (``(income or credit category, amount)`` pairs) less the part on the excluded income, which
        no credit may use (as IRC §911(d)(6) disallows it). ``foreign_income`` is the foreign-source income by income
        category before the exclusion, and ``excluded`` the amount excluded (spread over the exclusion's categories
        in proportion to their income). A tax of an excluded income category keeps ``1 - excluded / that income``;
        a tax given by credit category (``category_of`` maps an income category to it) keeps ``1 -`` the excluded
        share of that credit category's foreign income."""
        pairs = list(foreign_tax)
        covered = {c: a for c, a in foreign_income.items() if c in self.categories and a > 0}
        whole = sum(covered.values())
        if excluded <= 0 or whole <= 0:
            return pairs
        fraction = min(1.0, excluded / whole)
        in_credit: dict[str, float] = {}
        excluded_in_credit: dict[str, float] = {}
        for category, amount in foreign_income.items():
            if amount > 0:
                basket = category_of(category)
                in_credit[basket] = in_credit.get(basket, 0.0) + amount
                if category in covered:
                    excluded_in_credit[basket] = excluded_in_credit.get(basket, 0.0) + amount * fraction
        out = []
        for name, amount in pairs:
            if name in covered:
                amount = amount * (1 - fraction)
            elif name not in foreign_income and in_credit.get(name, 0.0) > 0:
                amount = amount * (1 - excluded_in_credit.get(name, 0.0) / in_credit[name])
            out.append((name, amount))
        return out
