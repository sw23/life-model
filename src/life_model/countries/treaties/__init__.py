# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tax treaties between two countries, looked up by the pair.

A :class:`Treaty` is data only: the tax systems, their components (:mod:`life_model.cross_border`) and the
coordinator read it, and there is no treaty-specific code. With no treaty there is no tie-breaker: a resident of
both countries is taxed as a resident by both, and each credits source-country tax under its own rules.

What reads each field:

* :attr:`Treaty.ordering`: the tax coordinator, which runs the two systems in that order.
* :attr:`Treaty.articles`: :class:`~life_model.cross_border.NonresidentWithholding` (the source country's rate is
  capped by the article, or nothing when only the residence country may tax), the coordinator's treaty-rate
  credit for a residence system when the other country taxes its citizen (:attr:`Treaty.resourcing`), and the
  residence systems' inclusion of the income (:func:`~life_model.cross_border.residence_inclusion`).
* :attr:`Treaty.deferral_recognition`: :func:`~life_model.cross_border.foreign_treatment`, the foreign-account
  rule.
* :attr:`Treaty.resourcing`: the coordinator's re-sourcing for a citizenship system after a residence system.
* :attr:`Treaty.totalization`: the public pensions (:mod:`life_model.public_pension`).
* :attr:`Treaty.tie_breaker` and :attr:`Treaty.estate`: validated, read by the country packs that use them.

Every treaty is checked when it is built (:func:`check_treaty`): the pair, the ordering, each article's income
category and its numbers (an article only the source country taxes is refused), the recognized account classes and
the resourcing categories. The registry starts
empty; tests register stub treaties with ``test_only=True`` and remove them with :func:`unregister_treaty`.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from ...jurisdiction import Jurisdiction

__all__ = [
    "ACCOUNT_CLASSES",
    "BOTH",
    "INCOME_CATEGORIES",
    "RESIDENCE",
    "SOURCE",
    "Article",
    "Recognition",
    "Resourcing",
    "Treaty",
    "check_treaty",
    "known_treaties",
    "register_treaty",
    "treaty_for",
    "unregister_treaty",
]

#: The income categories a treaty article (and a system's withholding and relief) is keyed by. An income entry's
#: category is :func:`life_model.cross_border.income_category`.
INCOME_CATEGORIES = (
    "wages",
    "pension",
    "pension_lump_sum",
    "public_pension",
    "dividends",
    "interest",
    "capital_gains",
    "capital_gains_real_property",
    "other",
)

#: The foreign account classes a treaty can recognize as deferred (an account kind's ``account_class``).
ACCOUNT_CLASSES = ("pension", "tax_free_savings", "education")

#: Who may tax an income category under an article.
RESIDENCE = "residence"
SOURCE = "source"
BOTH = "both"
_TAXED_BY = (RESIDENCE, SOURCE, BOTH)


@dataclass(frozen=True)
class Article:
    """How a treaty shares one income category between the source and the residence country.

    * ``taxed_by``: who may tax it: ``"residence"`` (the source country may not) or ``"both"``. ``"source"`` (the
      residence country exempts it) is refused: an exemption is ``"both"`` with ``residence_inclusion_pct=0``;
    * ``source_cap_pct``: the most the source country may levy, percent of the gross (None: no cap);
    * ``residence_inclusion_pct``: the share of the income the residence country includes, percent (a treaty
      that exempts part of a benefit includes less than 100), read by the residence systems through
      :func:`~life_model.cross_border.residence_inclusion`.
    """

    taxed_by: str = BOTH
    source_cap_pct: float | None = None
    residence_inclusion_pct: float = 100.0

    def __post_init__(self) -> None:
        problems = _article_problems("Article", self)
        if problems:
            raise ValueError("; ".join(problems))

    def source_rate(self, rate_pct: float) -> float:
        """The source country's ``rate_pct`` under this article: 0 when only the residence country may tax, else
        capped at :attr:`source_cap_pct`."""
        if self.taxed_by == RESIDENCE:
            return 0.0
        if self.source_cap_pct is None:
            return rate_pct
        return min(rate_pct, self.source_cap_pct)


@dataclass(frozen=True)
class Recognition:
    """A foreign account class a country treats as deferred under the treaty (``account_class``, one of
    :data:`ACCOUNT_CLASSES`), when the owner made the election ``requires_election`` (None: automatic). The
    election is read from the owner's profile for that country (``profile.elections``)."""

    account_class: str
    requires_election: str | None = None

    def __post_init__(self) -> None:
        if self.account_class not in ACCOUNT_CLASSES:
            raise ValueError(f"Recognition.account_class must be one of {ACCOUNT_CLASSES}, got {self.account_class!r}")


@dataclass(frozen=True)
class Resourcing:
    """The re-sourcing rule for a citizenship system computed after a residence system.

    Income sourced in the citizenship country that the residence system taxed (net of its credit for the
    citizenship country's tax, at most the article's cap) is treated by the citizenship system as foreign-source in
    the same category, so it credits the residence system's tax on it. Only a category an article caps is re-sourced
    (an article only the residence country may tax caps it at 0): for any other the residence system credits the
    citizenship country's whole tax. ``categories`` limits the rule to those income categories (None: every
    category).
    """

    categories: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if self.categories is not None:
            categories = frozenset(self.categories)
            unknown = sorted(categories - set(INCOME_CATEGORIES))
            if unknown:
                raise ValueError(f"Resourcing.categories: unknown income categories {unknown}")
            object.__setattr__(self, "categories", categories)

    def covers(self, category: str) -> bool:
        """Whether income of ``category`` is re-sourced."""
        return self.categories is None or category in self.categories


@dataclass(frozen=True)
class Treaty:
    """The treaty between the two countries in ``pair``."""

    #: The two country codes.
    pair: frozenset[str]
    #: The order the coordinator runs the two systems in, overriding its default; None keeps
    #: the default.
    ordering: tuple[str, ...] | None = None
    #: The residence tie-breaker tests, in the order they apply; None means no tie-breaker.
    tie_breaker: tuple[str, ...] | None = None
    #: Income category (:data:`INCOME_CATEGORIES`) -> its :class:`Article` (a mapping of an article's fields is
    #: accepted and made one).
    articles: Mapping[str, Any] | None = None
    #: Country code -> the foreign account classes it treats as deferred: :class:`Recognition` records (a bare class
    #: name is an automatic one).
    deferral_recognition: Mapping[str, tuple[Any, ...]] | None = None
    #: The re-sourcing rule for a citizenship system after a residence system, a :class:`Resourcing`; None: none.
    resourcing: Any | None = None
    #: The totalization agreement linking the two countries' public pensions, a
    #: :class:`~life_model.public_pension.Totalization`: a program short of its own minimum counts a linked
    #: program's periods for eligibility, and its benefit is prorated.
    totalization: Any | None = None
    #: The estate-tax article (the country packs' own record).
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
        if self.tie_breaker is not None:
            object.__setattr__(self, "tie_breaker", tuple(self.tie_breaker))
        if self.articles is not None:
            articles = {key: _article(value) for key, value in dict(self.articles).items()}
            object.__setattr__(self, "articles", MappingProxyType(articles))
        if self.deferral_recognition is not None:
            recognized = {
                country: tuple(_recognition(item) for item in items)
                for country, items in dict(self.deferral_recognition).items()
            }
            object.__setattr__(self, "deferral_recognition", MappingProxyType(recognized))
        problems = check_treaty(self)
        if problems:
            raise ValueError(f"Treaty {' and '.join(sorted(pair))}: " + "; ".join(problems))

    def article(self, category: str) -> Article | None:
        """The article for income ``category``, or None when the treaty has none for it."""
        if self.articles is None:
            return None
        return self.articles.get(category)

    def other(self, country: str) -> str:
        """The pair's other country."""
        (other,) = self.pair - {country}
        return other

    def recognized(self, country: str) -> tuple[Recognition, ...]:
        """The foreign account classes ``country`` treats as deferred under the treaty."""
        if self.deferral_recognition is None:
            return ()
        return tuple(self.deferral_recognition.get(country, ()))


def _article(value: Any) -> Article:
    if isinstance(value, Article):
        return value
    if isinstance(value, Mapping):
        return Article(**dict(value))
    raise TypeError(f"a treaty article must be an Article or a mapping of its fields, got {value!r}")


def _recognition(value: Any) -> Recognition:
    if isinstance(value, Recognition):
        return value
    if isinstance(value, str):
        return Recognition(value)
    raise TypeError(f"a deferral recognition must be a Recognition or an account class name, got {value!r}")


def _article_problems(where: str, article: Article) -> list[str]:
    problems = []
    if article.taxed_by not in _TAXED_BY:
        problems.append(f"{where}.taxed_by must be one of {_TAXED_BY}, got {article.taxed_by!r}")
    elif article.taxed_by == SOURCE:
        problems.append(
            f"{where}.taxed_by: an article that only the source country taxes (the residence country exempting the "
            f"income) is not modeled; use {BOTH!r} with residence_inclusion_pct=0"
        )
    cap = article.source_cap_pct
    if cap is not None and not 0 <= cap <= 100:
        problems.append(f"{where}.source_cap_pct must be 0-100, got {cap!r}")
    if not 0 <= article.residence_inclusion_pct <= 100:
        problems.append(f"{where}.residence_inclusion_pct must be 0-100, got {article.residence_inclusion_pct!r}")
    if article.taxed_by == RESIDENCE and cap not in (None, 0):
        problems.append(f"{where}: an article only the residence country taxes cannot cap the source country's tax")
    return problems


def check_treaty(treaty: Treaty) -> list[str]:
    """The problems with ``treaty``'s data (an empty list for a valid one): unknown income categories, an article's
    numbers, recognitions for a country outside the pair, and a resourcing rule that is not a :class:`Resourcing`.
    The constructor raises ``ValueError`` with them."""
    problems: list[str] = []
    for category, article in (treaty.articles or {}).items():
        if category not in INCOME_CATEGORIES:
            problems.append(f"articles: unknown income category {category!r} (known: {', '.join(INCOME_CATEGORIES)})")
        problems += _article_problems(f"articles[{category!r}]", article)
    for country in treaty.deferral_recognition or {}:
        if country not in treaty.pair:
            problems.append(f"deferral_recognition: {country!r} is not one of the pair")
    if treaty.resourcing is not None and not isinstance(treaty.resourcing, Resourcing):
        problems.append(f"resourcing must be a Resourcing, got {treaty.resourcing!r}")
    if treaty.tie_breaker is not None and not all(isinstance(test, str) for test in treaty.tie_breaker):
        problems.append("tie_breaker must list the tests by name")
    return problems


_TREATIES: dict[frozenset[str], Treaty] = {}
_TEST_ONLY: set[frozenset[str]] = set()


def treaty_for(a: str, b: str) -> Treaty | None:
    """The treaty between countries ``a`` and ``b`` (in either order), or None when there is none."""
    if a == b:
        return None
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
