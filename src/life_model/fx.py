# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Exchange rates between a model's currencies.

The economy owns one :class:`FxService` (``model.fx``, ``model.economy.fx``). It answers
``rate(base, quote, year, month)``: units of ``quote`` per unit of ``base`` during that month. The series
are configured in ``economy.fx.pairs`` (``{"USD/CAD": {"mode": "fixed", "rate": 1.37}}``); the inverse
pair is derived (``CAD/USD`` is ``1 / USD/CAD``). A currency's rate to itself is exactly 1 and creates no
series, so a one-currency model never builds one.

**Cross rates.** Two currencies with no pair of their own convert through the reporting currency, and only through
it: ``rate(ZYD, ZZD)`` is ``rate(ZYD, R) * rate(R, ZZD)`` in the same month, each leg its own pair (or its inverse).
A direct pair, when configured, always wins. So a model whose every currency has a pair to the reporting currency
(what the spec validator requires) converts between any two of them. A cross rate draws nothing of its own: a
stochastic leg walks on its own pair's generator.

Modes (see :class:`~life_model.config.models.FxPairConfig`): ``fixed``, ``path`` (listed year or month
levels), ``realized`` (the packaged history, :func:`realized_fx`: ``config/data/realized_fx.yaml`` and each country
pack's ``Country.realized_fx``) and ``stochastic`` (a monthly log random
walk whose drift is the two currencies' inflation difference, drawn from the pair's child generator
``model.rng_for("fx:USD/CAD")``, never from the model's main stream).

Like the economy, a series resolves a whole year (twelve months) at a time and caches it. In the start
year, the months up to the model's first month are at the configured ``rate``; a stochastic walk moves
from there.
"""

import math
from functools import cache
from importlib.resources import files
from typing import TYPE_CHECKING

import yaml

from .currency import get_currency
from .economy import path_month_key

if TYPE_CHECKING:
    from .config.models import FxConfig, FxPairConfig
    from .economy import EconomyModel


class MissingFxPairError(ValueError):
    """No ``economy.fx.pairs`` series converts between two currencies (in either direction)."""


#: Where the neutral history lives (the tables no country pack supplies).
_NEUTRAL_SOURCE = "config/data/realized_fx.yaml"


@cache
def _realized_fx_tables() -> dict:
    text = (files("life_model.config") / "data" / "realized_fx.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text) or {}


#: The country packs' tables, ``(registry generation, {pair: (table, pack code)})``.
_PACK_TABLES: "tuple[int, dict[str, tuple[dict, str]]]" = (-1, {})


def _pack_fx_tables() -> "dict[str, list[tuple[dict, str]]]":
    """Every registered pack's ``Country.realized_fx`` tables, by pair, each with the pack's code (read again after
    the registry changes)."""
    global _PACK_TABLES
    from .countries import known_countries, registry_generation

    generation = registry_generation()
    if _PACK_TABLES[0] != generation:
        found: dict[str, list[tuple[dict, str]]] = {}
        for country in known_countries():
            tables = country.realized_fx() if callable(country.realized_fx) else country.realized_fx
            for pair, table in (tables or {}).items():
                found.setdefault(pair, []).append((table, country.code))
        _PACK_TABLES = (generation, found)
    return _PACK_TABLES[1]


def _packaged_table(base: str, quote: str) -> "tuple[dict, bool] | None":
    """The one packaged table of ``base/quote`` or its inverse, with whether it is the inverse; None without one.

    Raises:
        ValueError: two sources (the neutral file, a pack) give the pair or its inverse.
    """
    sources = [(_realized_fx_tables(), _NEUTRAL_SOURCE)]
    sources += [
        ({pair: table}, f"the {code} pack's realized_fx")
        for pair, tables in _pack_fx_tables().items()
        for table, code in tables
    ]
    found = [
        (tables[pair], pair != f"{base}/{quote}", source)
        for tables, source in sources
        for pair in (f"{base}/{quote}", f"{quote}/{base}")
        if pair in tables
    ]
    if len(found) > 1:
        raise ValueError(f"the FX history of {base}/{quote} is given twice: in {found[0][2]} and in {found[1][2]}")
    return (found[0][0], found[0][1]) if found else None


def realized_fx(base: str, quote: str) -> "dict[str, dict] | None":
    """The packaged FX history of ``base/quote`` (``config/data/realized_fx.yaml`` or a registered pack's
    ``Country.realized_fx``), or None when none has a table for the pair or its inverse.

    The result has ``monthly`` (``{"YYYY-MM": rate}``) and ``annual_average`` (``{year: rate}``), in units of
    ``quote`` per ``base`` (a table stored for the inverse pair is inverted).

    Raises:
        ValueError: two sources give the pair or its inverse.
    """
    packaged = _packaged_table(base, quote)
    if packaged is None:
        return None
    table, invert = packaged

    def level(value) -> float:
        return 1 / float(value) if invert else float(value)

    monthly = {}
    for key, value in (table.get("monthly") or {}).items():
        year, month = str(key).split("-")
        monthly[path_month_key(int(year), int(month))] = level(value)
    annual = {int(year): level(value) for year, value in (table.get("annual_average") or {}).items()}
    return {"monthly": monthly, "annual_average": annual}


class FxSeries:
    """One configured pair's monthly levels (units of quote per base), resolved a year at a time."""

    def __init__(self, economy: "EconomyModel", base: str, quote: str, config: "FxPairConfig"):
        self.economy = economy
        self.base = base
        self.quote = quote
        self.config = config
        #: year -> the twelve monthly levels, January first.
        self.levels_by_year: dict[int, list[float]] = {}
        self._realized = None
        if config.mode == "realized":
            self._realized = realized_fx(base, quote)
            if self._realized is None:
                raise ValueError(
                    f"fx pair {base}/{quote} is in realized mode, but no packaged history has it (neither "
                    f"{_NEUTRAL_SOURCE} nor a country pack's realized_fx)"
                )

    @property
    def name(self) -> str:
        return f"{self.base}/{self.quote}"

    def level(self, year: int, month: int) -> float:
        return self.levels(year)[month - 1]

    def levels(self, year: int) -> list[float]:
        """The twelve monthly levels of ``year``, January first."""
        levels = self.levels_by_year.get(year)
        if levels is not None:
            return levels
        if self.config.mode != "stochastic":
            levels = self.levels_by_year[year] = [self._listed_level(year, month) for month in range(1, 13)]
            return levels
        # A walk: resolve every year from the first unresolved one, in order, so the draws do not depend on
        # which year was asked for first.
        start = self.economy.model.start_year
        if year < start:
            levels = self.levels_by_year[year] = [self.config.rate] * 12
            return levels
        first = start
        while first in self.levels_by_year:
            first += 1
        for y in range(first, year + 1):
            self.levels_by_year[y] = self._walk_year(y)
        return self.levels_by_year[year]

    def _listed_level(self, year: int, month: int) -> float:
        key = path_month_key(year, month)
        if self.config.mode == "path":
            table = self.config.paths
            return table.get(key, table.get(year, self.config.rate))
        if self.config.mode == "realized":
            history = self._realized
            return history["monthly"].get(key, history["annual_average"].get(year, self.config.rate))
        return self.config.rate

    def _walk_year(self, year: int) -> list[float]:
        model = self.economy.model
        economy = self.economy
        if year == model.start_year:
            first_moving = model.start_month + 1
            level = self.config.rate
        else:
            first_moving = 1
            level = self.levels_by_year[year - 1][11]
        sigma = self.config.volatility / 100 / math.sqrt(12)
        base_inflation = economy.monthly_rates("inflation", year, currency=self.base)
        quote_inflation = economy.monthly_rates("inflation", year, currency=self.quote)
        equity = [
            (rho, economy.series(code).equity_shocks.get(year)) for code, rho in self.config.equity_correlation.items()
        ]
        if any(shocks is None for _, shocks in equity):
            # The shocks exist once the currency's year is resolved in stochastic mode.
            for code in self.config.equity_correlation:
                economy.rate("equity_return", year, currency=code)
            equity = [
                (rho, economy.series(code).equity_shocks.get(year))
                for code, rho in self.config.equity_correlation.items()
            ]
        correlated = [(rho, shocks) for rho, shocks in equity if shocks is not None]
        own_weight = math.sqrt(max(0.0, 1 - sum(rho * rho for rho, _ in correlated)))
        rng = model.rng_for(f"fx:{self.name}")
        levels = []
        for month in range(1, 13):
            if month >= first_moving:
                # Relative purchasing power: the quote currency loses value at its inflation over the base's.
                drift = math.log1p(quote_inflation[month - 1] / 100) - math.log1p(base_inflation[month - 1] / 100)
                z = own_weight * rng.gauss(0, 1) + sum(rho * shocks[month - 1] for rho, shocks in correlated)
                level *= math.exp(drift + sigma * z)
            levels.append(level)
        return levels


class FxService:
    """Exchange rates between the model's currencies (``model.fx``).

    ``rate(base, quote, year, month)`` is the number of ``quote`` units one ``base`` unit buys that month.
    """

    def __init__(self, economy: "EconomyModel"):
        self.economy = economy
        # Configured series, created on first use (keyed by their configured "BASE/QUOTE").
        self._series: dict[str, FxSeries] = {}
        # (base, quote) -> the series that convert them (one direct pair, or two legs through the reporting currency).
        self._routes: dict[tuple[str, str], tuple[tuple[FxSeries, bool], ...]] = {}

    @property
    def config(self) -> "FxConfig":
        return self.economy.config.fx

    @property
    def cost_pct(self) -> float:
        """The spread a conversion costs, percent of the amount (``economy.fx.cost_pct``)."""
        return self.config.cost_pct

    def _when(self, year: int | None, month: int | None) -> tuple[int, int]:
        model = self.economy.model
        return (model.year if year is None else year), (model.month if month is None else month)

    def _pair(self, base: str, quote: str) -> "tuple[FxSeries, bool]":
        """The configured series converting ``base`` and ``quote``, and whether it is the inverse pair."""
        for key, inverse in ((f"{base}/{quote}", False), (f"{quote}/{base}", True)):
            series = self._series.get(key)
            if series is None and key in self.config.pairs:
                first, second = key.split("/")
                series = self._series[key] = FxSeries(self.economy, first, second, self.config.pairs[key])
            if series is not None:
                return series, inverse
        raise MissingFxPairError(
            f"no exchange rate between {base} and {quote}: add economy.fx.pairs['{base}/{quote}'] (or '{quote}/{base}')"
        )

    def _legs(self, base: str, quote: str) -> "tuple[tuple[FxSeries, bool], ...]":
        """The series that convert ``base`` to ``quote``, each with whether it is the inverse pair: the direct pair,
        else the two legs through the reporting currency (``base`` to it, then it to ``quote``)."""
        legs = self._routes.get((base, quote))
        if legs is not None:
            return legs
        try:
            legs = (self._pair(base, quote),)
        except MissingFxPairError:
            reporting = self.economy.reporting_currency
            if reporting in (base, quote):
                raise
            try:
                legs = (self._pair(base, reporting), self._pair(reporting, quote))
            except MissingFxPairError:
                raise MissingFxPairError(
                    f"no exchange rate between {base} and {quote}: add economy.fx.pairs['{base}/{quote}'] (or "
                    f"'{quote}/{base}'), or a pair from each to the reporting currency, {reporting}, to convert "
                    "through it"
                ) from None
        self._routes[(base, quote)] = legs
        return legs

    def rate(self, base: str, quote: str, year: int | None = None, month: int | None = None) -> float:
        """Units of ``quote`` per unit of ``base`` in ``month`` of ``year`` (the model's current month by
        default). ``rate(c, c)`` is exactly ``1.0``. Two currencies with no pair of their own convert through the
        reporting currency (the product of the two legs' rates that month).

        Raises :class:`~life_model.currency.UnknownCurrencyError` for an unregistered code and
        :class:`MissingFxPairError` when no pair converts the two, directly or through the reporting currency.
        """
        get_currency(base)
        get_currency(quote)
        if base == quote:
            return 1.0
        year, month = self._when(year, month)
        if not 1 <= month <= 12:
            raise ValueError(f"month must be 1-12, got {month}")
        legs = self._legs(base, quote)
        if len(legs) == 1:
            ((series, inverse),) = legs
            level = series.level(year, month)
            return 1 / level if inverse else level
        rate = 1.0
        for series, inverse in legs:
            level = series.level(year, month)
            rate *= 1 / level if inverse else level
        return rate

    def convert(self, amount: float, base: str, quote: str, *, when: "tuple[int, int] | str | None" = None) -> float:
        """``amount`` of ``base`` in ``quote`` at the month ``when`` (``(year, month)`` or ``"YYYY-MM"``;
        the model's current month by default). The same currency returns ``amount`` unchanged."""
        if base == quote:
            get_currency(base)
            return amount
        if when is None:
            year, month = None, None
        elif isinstance(when, str):
            from .model import parse_year_month

            year, month = parse_year_month(when)
        else:
            year, month = when
        return amount * self.rate(base, quote, year, month)

    def annual_average(self, base: str, quote: str, year: int) -> float:
        """The mean of ``year``'s twelve monthly ``base/quote`` rates (in that direction, so the inverse
        pair's average is the mean of the inverted rates, not the inverse of the mean)."""
        get_currency(base)
        get_currency(quote)
        if base == quote:
            return 1.0
        return sum(self.rate(base, quote, year, month) for month in range(1, 13)) / 12
