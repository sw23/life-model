# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Economy-wide rate provider for a simulation.

A single :class:`EconomyModel` agent exists per :class:`~life_model.model.LifeModel`. It answers
queries for the rates that drive the rest of the model — inflation, wage growth, the returns on
cash, bonds, equities, and homes, and a market mortgage rate derived from the bond series — per month (:meth:`EconomyModel.monthly_rate`, what monthly flows
such as account growth use) and per year (:meth:`EconomyModel.rate`, what annual decisions such as
raises, cost-of-living adjustments and tax indexation use). Accounts, salaries, spending, and housing
consult the economy instead of owning their own frozen rate constants, so a whole simulation can be
run under a single coherent economic assumption (fixed, an explicit path, or stochastic draws).

Rates are in **percent**. A year's rate is the compound of its twelve monthly rates, so the two
views always agree: in ``fixed`` and ``path`` modes an annual percentage ``R`` becomes the monthly
rate ``(1 + R)^(1/12) - 1``; in ``stochastic`` mode each month is drawn and the year compounds them.

The economy resolves a whole year at a time (its twelve months, all at once) the first time anything
reads the year, and caches it. That makes stochastic runs reproducible under a fixed seed (every
consumer in a given year sees the same draws, whatever month the model started in) and lets the
deflator be reconstructed for real-dollar reporting. Its ``pre_step`` (run first every month)
resolves the current year before any consumer reads it.

Each currency has its own series. The top-level ``economy`` config is the reporting currency's;
``economy.currencies`` adds the others, and every accessor takes ``currency=`` (the reporting currency
when omitted). The reporting currency's stochastic draws come from the model's main stream
(``model.random``), as they always have; another currency's come from its own child generator
(``model.rng_for("economy:CAD")``), so adding a currency never changes the reporting currency's draws.
Exchange rates are the economy's :class:`~life_model.fx.FxService` (``model.fx``).
"""

import math
import random
from typing import TYPE_CHECKING, ClassVar

from .correlation import CORRELATION_NAMES, correlation_factor, correlation_matrix, correlation_problem
from .currency import get_currency
from .model import LifeModelAgent

if TYPE_CHECKING:
    from .config.models import CurrencyEconomyConfig
    from .model import LifeModel

#: The rates the economy resolves from its configuration (fixed constants, a path, or random draws), in the fixed
#: order used to build correlated draws.
DRAWN_RATE_NAMES = (
    "inflation",
    "wage_growth",
    "equity_return",
    "bond_return",
    "cash_yield",
    "home_appreciation",
)
#: The market mortgage rate: a spread over the long rate the bond series implies (see
#: :meth:`CurrencyEconomy.mortgage_rates`). It draws nothing of its own, so the drawn series are unchanged by it.
MORTGAGE_RATE = "mortgage_rate"
#: The series whose shocks are correlated with each other, in the order of the correlation matrix.
CORRELATED_RATE_NAMES = ("equity_return", "bond_return", "inflation")
#: Every rate the economy provides.
RATE_NAMES = (*DRAWN_RATE_NAMES, MORTGAGE_RATE)


def annual_to_monthly(percent: float) -> float:
    """The monthly rate (percent) that compounds to ``percent`` over twelve months."""
    if percent <= -100:
        return -100.0
    return ((1 + percent / 100) ** (1 / 12) - 1) * 100


def compound_months(monthly_percents) -> float:
    """The annual rate (percent) of a sequence of monthly rates (percent)."""
    factor = 1.0
    for rate in monthly_percents:
        factor *= 1 + rate / 100
    return (factor - 1) * 100


def rescale_months(monthly_percents: list[float], annual_percent: float) -> list[float]:
    """``monthly_percents`` scaled (each month's growth factor by the same multiplier) so they compound
    to ``annual_percent``: the year's within-year shape is kept, its total is replaced."""
    current = compound_months(monthly_percents)
    if current <= -100 or annual_percent <= -100:
        return [annual_to_monthly(annual_percent)] * len(monthly_percents)
    factor = ((1 + annual_percent / 100) / (1 + current / 100)) ** (1 / len(monthly_percents))
    return [((1 + m / 100) * factor - 1) * 100 for m in monthly_percents]


def path_month_key(year: int, month: int) -> str:
    """The ``economy.paths`` key of one month (``"2027-03"``)."""
    return f"{year:04d}-{month:02d}"


class MissingCurrencyEconomyError(ValueError):
    """A currency other than the reporting one that ``economy.currencies`` does not configure."""


class CurrencyEconomy:
    """One currency's rate series (inflation, wage growth, equity, bond, cash, home, and the mortgage rate derived
    from the bond series), resolved a year at a time and cached.

    ``rng`` is None for the reporting currency, which draws from the model's main stream
    (``model.random``); another currency names its child generator (``model.rng_for(rng)``), created
    only when it first draws.
    """

    def __init__(self, model: "LifeModel", code: str, config: "CurrencyEconomyConfig", *, rng: str | None = None):
        self.model = model
        #: ISO 4217 code of the currency.
        self.code = code
        self.config = config
        self._rng_name = rng
        # year -> {rate_name: annual percent}
        self.rates_by_year: dict[int, dict[str, float]] = {}
        # year -> {rate_name: [12 monthly percents, January first]}
        self.monthly_by_year: dict[int, dict[str, list[float]]] = {}
        #: year -> the twelve standardized equity shocks (stochastic mode), for correlated FX draws.
        self.equity_shocks: dict[int, list[float]] = {}
        # The standardized AR(1) state of each autocorrelated series (stochastic mode); empty until the first draw.
        self.ar_state: dict[str, float] = {}
        # The long rate's gap from its level at the end of the last month resolved (see mortgage_rates).
        self.long_rate_gap = 0.0
        # The factors that correlate a month's equity, bond and inflation draws: the first month's, and every later
        # month's (stochastic mode, see _shock_factors).
        self._factors: tuple[list[list[float]], list[list[float]]] | None = None
        self._drawn = False
        # Optional ``(year, annual_rates) -> annual_rates`` hook (see EconomyModel.set_year_adjuster).
        self.year_adjuster = None

    def _random(self) -> random.Random:
        return self.model.random if self._rng_name is None else self.model.rng_for(self._rng_name)

    def ensure_year(self, year: int) -> dict[str, float]:
        """The annual rates of ``year``, resolving (and caching) its twelve months on first use."""
        rates = self.rates_by_year.get(year)
        if rates is None:
            monthly, annual = self._earlier_year(year) or self._compute_year(year)
            if self.year_adjuster is not None:
                monthly, annual = self.adjusted(year, monthly, annual)
            self.monthly_by_year[year] = monthly
            self.rates_by_year[year] = rates = annual
        return rates

    def is_known(self, name: str, year: int) -> bool:
        """Whether the ``name`` rate of ``year`` is what happened: of a year simulated so far, or one before the run that
        ``earlier_years`` gives."""
        if year < self.model.start_year:
            return year in self.config.earlier_years.get(name, {})
        return year <= self.model.year

    def _earlier_year(self, year: int) -> "tuple[dict[str, list[float]], dict[str, float]] | None":
        """The rates of a year before the run of which ``earlier_years`` gives some (the others are the constants), None for
        any other year."""
        given = {name: years[year] for name, years in self.config.earlier_years.items() if year in years}
        if not given or year >= self.model.start_year:
            return None
        annual = {**self._fixed_rates(), **given}
        annual[MORTGAGE_RATE] = max(self.config.mortgage.floor, self._bond_level() + self.config.mortgage.spread)
        return {name: [annual_to_monthly(rate)] * 12 for name, rate in annual.items()}, annual

    def adjusted(self, year: int, monthly: dict, annual: dict) -> "tuple[dict, dict]":
        adjusted = self.year_adjuster(year, dict(annual))
        months = {
            name: (rescale_months(monthly[name], adjusted[name]) if adjusted[name] != annual[name] else monthly[name])
            for name in monthly
        }
        return months, adjusted

    def _compute_year(self, year: int) -> "tuple[dict[str, list[float]], dict[str, float]]":
        mode = self.config.mode
        if mode == "fixed":
            annual = self._fixed_rates()
            monthly = {name: [annual_to_monthly(rate)] * 12 for name, rate in annual.items()}
        elif mode == "path":
            monthly, annual = self._path_rates(year)
        elif mode == "stochastic":
            monthly = self._stochastic_year(year)
            annual = {name: compound_months(months) for name, months in monthly.items()}
        else:
            raise ValueError(f"Unknown economy mode {mode!r}")
        levels = self.mortgage_rates(year, monthly["bond_return"])
        monthly[MORTGAGE_RATE] = [annual_to_monthly(level) for level in levels]
        annual[MORTGAGE_RATE] = levels[0] if len(set(levels)) == 1 else compound_months(monthly[MORTGAGE_RATE])
        return monthly, annual

    def _bond_level(self) -> float:
        """The long rate's level: the bond series' long-run return (a bond held at a constant yield returns its
        yield), ``bond_return`` in fixed and path modes, ``stochastic.bond_mean`` in stochastic mode."""
        return self.config.stochastic.bond_mean if self.config.mode == "stochastic" else self.config.bond_return

    def mortgage_rates(self, year: int, bond_monthly: list[float]) -> list[float]:
        """The year's twelve market mortgage rates (annual percent in force each month), from its bond returns.

        The long rate is the yield the bond series implies: its level (:meth:`_bond_level`), moved each month by the
        bond return's surprise against the level's monthly return through the duration relation (a return of
        ``r ~ y - D * dy``: a month of high bond returns is a month of falling rates), and reverting to the level
        with monthly ``persistence``. The mortgage rate is that long rate plus ``spread``, at least ``floor``
        (``economy.mortgage``). A path's ``mortgage_rate`` entries (an annual rate, for a year or a month) replace
        it. Called once per year, in order, as the year resolves; it draws nothing."""
        cfg = self.config.mortgage
        level = self._bond_level()
        expected = annual_to_monthly(level)
        gap = self.long_rate_gap
        levels = []
        for bond in bond_monthly:
            gap = cfg.persistence * gap - (bond - expected) / cfg.bond_duration
            levels.append(max(cfg.floor, level + gap + cfg.spread))
        self.long_rate_gap = gap
        if self.config.mode == "path":
            series = self.config.paths.get(MORTGAGE_RATE, {})
            if year in series:
                levels = [float(series[year])] * 12
            for month in range(1, 13):
                key = path_month_key(year, month)
                if key in series:
                    levels[month - 1] = float(series[key])
        return levels

    def _fixed_rates(self) -> dict[str, float]:
        c = self.config
        return {
            "inflation": c.inflation,
            "wage_growth": c.wage_growth,
            "equity_return": c.equity_return,
            "bond_return": c.bond_return,
            "cash_yield": c.cash_yield,
            "home_appreciation": c.home_appreciation,
        }

    def _path_rates(self, year: int) -> "tuple[dict[str, list[float]], dict[str, float]]":
        annual = self._fixed_rates()
        monthly: dict[str, list[float]] = {}
        for name in self.config.paths:
            if name not in RATE_NAMES:
                raise ValueError(f"Unknown economy path rate {name!r}; expected one of {RATE_NAMES}")
        for name, base in annual.items():
            series = self.config.paths.get(name, {})
            year_rate = series.get(year, base)
            months = [annual_to_monthly(year_rate)] * 12
            listed = False
            for month in range(1, 13):
                key = path_month_key(year, month)
                if key in series:
                    months[month - 1] = series[key]
                    listed = True
            monthly[name] = months
            # A year with no month entries keeps its annual percent exactly.
            annual[name] = compound_months(months) if listed else year_rate
        return monthly, annual

    def _stochastic_year(self, year: int) -> dict[str, list[float]]:
        s = self.config.stochastic
        phi = dict(s.autocorrelation)
        for name in phi:
            if name not in DRAWN_RATE_NAMES:
                raise ValueError(f"Unknown autocorrelation rate {name!r}; expected one of {DRAWN_RATE_NAMES}")
        rng = self._random()
        if self._factors is None:
            self._factors = self._shock_factors()
        first_factor, factor = self._factors
        sqrt12 = math.sqrt(12)
        params = {
            "inflation": (s.inflation_mean, s.inflation_vol),
            "wage_growth": (s.wage_growth_mean, s.wage_growth_vol),
            "equity_return": (s.equity_mean, s.equity_vol),
            "bond_return": (s.bond_mean, s.bond_vol),
            "cash_yield": (s.cash_yield_mean, s.cash_yield_vol),
            "home_appreciation": (s.home_appreciation_mean, s.home_appreciation_vol),
        }
        monthly: dict[str, list[float]] = {name: [] for name in DRAWN_RATE_NAMES}
        equity_shocks: list[float] = []
        for _month in range(12):
            # Correlated equity/bond/inflation shocks, then the independent series, in a fixed order (the seeded
            # stream is reproducible).
            first = not self._drawn
            self._drawn = True
            equity_z, bond_z, inflation_z = self._correlated_normals(rng, first_factor if first else factor)
            shocks = {
                "equity_return": equity_z,
                "bond_return": bond_z,
                "inflation": inflation_z,
                "cash_yield": rng.gauss(0, 1),
                "wage_growth": rng.gauss(0, 1),
                "home_appreciation": rng.gauss(0, 1),
            }
            for name in DRAWN_RATE_NAMES:
                mean, vol = params[name]
                z = shocks[name]
                rho = phi.get(name, 0.0)
                if rho:
                    # Stationary AR(1) on the standardized shock: the series keeps its volatility
                    # but bad months cluster. The first month is a draw from the stationary distribution.
                    if not first:
                        z = rho * self.ar_state[name] + math.sqrt(1 - rho * rho) * z
                    self.ar_state[name] = z
                if name == "equity_return":
                    equity_shocks.append(z)
                value = annual_to_monthly(mean) + vol / sqrt12 * z
                if name == "cash_yield":
                    value = max(0.0, value)  # a yield can't go negative
                monthly[name].append(value)
        self.equity_shocks[year] = equity_shocks
        return monthly

    def _shock_factors(self) -> "tuple[list[list[float]], list[list[float]]]":
        """``(first month's factor, later months' factor)`` of the equity, bond and inflation draws.

        The configured correlations are those of the monthly shocks. An AR(1) series accumulates its shocks, so two
        series with autocorrelations ``a`` and ``b`` correlate ``r * sqrt((1 - a^2)(1 - b^2)) / (1 - a * b)`` in the
        long run (``r`` when ``a == b``). The first month is drawn from that long-run distribution, so every month has
        the same volatilities and correlations.
        """
        s = self.config.stochastic
        values = [getattr(s, name) for name in CORRELATION_NAMES]
        problem = correlation_problem(values, packaged=s.packaged_correlations())
        if problem is not None:
            raise ValueError(f"economy.stochastic: {problem}")
        shocks = correlation_matrix(values)
        phi = [s.autocorrelation.get(name, 0.0) for name in CORRELATED_RATE_NAMES]
        series = [
            [
                r if a == b else r * math.sqrt((1 - a * a) * (1 - b * b)) / (1 - a * b)
                for b, r in zip(phi, row, strict=True)
            ]
            for a, row in zip(phi, shocks, strict=True)
        ]
        return correlation_factor(series), correlation_factor(shocks)

    @staticmethod
    def _correlated_normals(rng: random.Random, factor: list[list[float]]) -> list[float]:
        """Three correlated standard normals: independent ones drawn from ``rng`` (the series' seeded generator)
        combined through ``factor`` (:func:`~life_model.correlation.correlation_factor`)."""
        z = [rng.gauss(0, 1) for _ in range(3)]
        return [sum(row[j] * z[j] for j in range(3)) for row in factor]


class EconomyModel(LifeModelAgent):
    """Provides per-month and per-year economic rates (percentages) to the rest of the model.

    Query a month via :meth:`monthly_rate` (defaults to the current month), a year via
    ``rate(name, year)`` or the named accessors (:meth:`inflation`, :meth:`equity_return`, ...).
    Every accessor takes a keyword-only ``currency=`` (an ISO 4217 code; the model's reporting currency
    when omitted). The reporting currency reads the top level of ``config.economy``; any other currency
    reads its ``economy.currencies`` block, and one without a block is a
    :class:`MissingCurrencyEconomyError`. Each currency's behavior is governed by its ``mode``:

    * ``fixed`` — every year returns the configured constant (each month its twelfth-root share).
    * ``path`` — the ``economy.paths`` table overrides individual years (``{2027: -20.0}``: the
      year's annual percent, spread evenly over its months) or individual months
      (``{"2027-03": -7.2}``: that month's own return); unlisted periods fall back to the year's
      entry, then the fixed constant.
    * ``stochastic`` — each month is drawn: equity/bond/inflation as correlated normals (the
      configured correlation matrix) and the remaining series independently, with the annual mean
      converted to its monthly equivalent and the annual volatility scaled by ``1/sqrt(12)``, plus an
      optional AR(1) term per series (``economy.stochastic.autocorrelation``) that starts from its long-run
      distribution, using the model's
      seeded RNG so runs are reproducible: the reporting currency draws from the main stream
      (``model.random``), any other currency from its own child generator (``model.rng_for``).

    Exchange rates are :attr:`fx`, a :class:`~life_model.fx.FxService` (also ``model.fx``).
    """

    # Run before every other agent's pre_step so the year's rates are cached before anyone reads
    # them (Person ages at -20, accounts grow at -10; the economy must precede both).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -100}

    def __init__(self, model: "LifeModel"):
        super().__init__(model)
        from .fx import FxService

        self.config = model.base_config.economy
        #: ISO 4217 code of the currency the top-level series describe (the model's reporting currency).
        self.reporting_currency: str = model.reporting_currency
        if self.reporting_currency in self.config.currencies:
            raise ValueError(
                f"economy.currencies lists {self.reporting_currency}, the reporting currency, whose series are "
                "the top level of economy; remove that block"
            )
        self._reporting = CurrencyEconomy(model, self.reporting_currency, self.config)
        # Other currencies' series, created on first use.
        self._currencies: dict[str, CurrencyEconomy] = {}
        # The reporting currency's caches, under their historical names.
        self._rates_by_year = self._reporting.rates_by_year
        self._monthly_by_year = self._reporting.monthly_by_year
        self._ar_state = self._reporting.ar_state
        #: Exchange rates between the model's currencies.
        self.fx = FxService(self)
        # Cache the starting year immediately so consumers constructed before the first step
        # (the usual case) already see coherent rates.
        self._ensure_year(model.year)

    # ------------------------------------------------------------------
    # Per-currency series
    # ------------------------------------------------------------------
    def series(self, currency: str | None = None) -> CurrencyEconomy:
        """The :class:`CurrencyEconomy` of ``currency`` (the reporting currency when None).

        Raises :class:`~life_model.currency.UnknownCurrencyError` for an unregistered code and
        :class:`MissingCurrencyEconomyError` for a currency ``economy.currencies`` does not configure.
        """
        if currency is None or currency == self.reporting_currency:
            return self._reporting
        series = self._currencies.get(currency)
        if series is None:
            get_currency(currency)
            block = self.config.currencies.get(currency)
            if block is None:
                raise MissingCurrencyEconomyError(
                    f"the economy has no series for {currency}: add economy.currencies.{currency} "
                    f"(the top-level series are {self.reporting_currency}'s)"
                )
            series = self._currencies[currency] = CurrencyEconomy(
                self.model, currency, block, rng=f"economy:{currency}"
            )
        return series

    def has_series(self, currency: str) -> bool:
        """Whether the economy has series for ``currency``: the reporting currency, or one ``economy.currencies``
        configures."""
        return currency == self.reporting_currency or currency in self.config.currencies

    # ------------------------------------------------------------------
    # Per-year resolution
    # ------------------------------------------------------------------
    def _ensure_year(self, year: int, currency: str | None = None) -> dict[str, float]:
        return self.series(currency).ensure_year(year)

    def set_year_adjuster(self, adjuster) -> None:
        """Install ``adjuster(year, annual_rates) -> annual_rates``: each year's annual rates (percent,
        by name) as the economy resolves them are replaced by the adjuster's, and the year's monthly
        rates are rescaled to compound to them (keeping their within-year shape). Years already
        resolved are adjusted now. Used by scenario overlays that shift or script a stochastic
        economy. It adjusts the reporting currency's series."""
        series = self._reporting
        series.year_adjuster = adjuster
        for year in list(series.rates_by_year):
            months, annual = series.adjusted(year, series.monthly_by_year[year], series.rates_by_year[year])
            series.monthly_by_year[year] = months
            series.rates_by_year[year] = annual

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def rate(self, name: str, year: int | None = None, *, currency: str | None = None) -> float:
        """Return the ``name`` rate (percent) for ``year`` (defaults to the current model year): the
        compound of its twelve monthly rates."""
        if name not in RATE_NAMES:
            raise ValueError(f"Unknown economy rate {name!r}; expected one of {RATE_NAMES}")
        year = self.model.year if year is None else year
        return self._ensure_year(year, currency)[name]

    def is_known(self, name: str, year: int, *, currency: str | None = None) -> bool:
        """Whether the ``name`` rate of ``year`` is what happened (:meth:`CurrencyEconomy.is_known`), so that reading it does
        not draw a future year's."""
        return self.series(currency).is_known(name, year)

    def monthly_rate(
        self, name: str, year: int | None = None, month: int | None = None, *, currency: str | None = None
    ) -> float:
        """Return the ``name`` rate (percent) for one month (defaults to the model's current month):
        e.g. about 0.565 for a 7% year."""
        if name not in RATE_NAMES:
            raise ValueError(f"Unknown economy rate {name!r}; expected one of {RATE_NAMES}")
        year = self.model.year if year is None else year
        month = self.model.month if month is None else month
        series = self.series(currency)
        series.ensure_year(year)
        return series.monthly_by_year[year][name][month - 1]

    def monthly_rates(self, name: str, year: int | None = None, *, currency: str | None = None) -> list[float]:
        """The twelve monthly ``name`` rates (percent) of ``year``, January first."""
        year = self.model.year if year is None else year
        series = self.series(currency)
        series.ensure_year(year)
        return list(series.monthly_by_year[year][name])

    def inflation(self, year: int | None = None, *, currency: str | None = None) -> float:
        return self.rate("inflation", year, currency=currency)

    def wage_growth(self, year: int | None = None, *, currency: str | None = None) -> float:
        return self.rate("wage_growth", year, currency=currency)

    def equity_return(self, year: int | None = None, *, currency: str | None = None) -> float:
        return self.rate("equity_return", year, currency=currency)

    def bond_return(self, year: int | None = None, *, currency: str | None = None) -> float:
        return self.rate("bond_return", year, currency=currency)

    def cash_yield(self, year: int | None = None, *, currency: str | None = None) -> float:
        return self.rate("cash_yield", year, currency=currency)

    def home_appreciation(self, year: int | None = None, *, currency: str | None = None) -> float:
        return self.rate("home_appreciation", year, currency=currency)

    def mortgage_rate(self, year: int | None = None, month: int | None = None, *, currency: str | None = None) -> float:
        """The market mortgage rate (annual percent): the rate in force in ``month`` of ``year`` when a month is
        given, else the year's (the compound of its months). Defaults to the current year; read a year once it is
        being simulated (asking for a later year resolves it early, as for any series)."""
        if month is None:
            return self.rate(MORTGAGE_RATE, year, currency=currency)
        monthly = self.monthly_rate(MORTGAGE_RATE, year, month, currency=currency)
        return ((1 + monthly / 100) ** 12 - 1) * 100

    def cumulative_inflation(self, year: int, month: int | None = None, *, currency: str | None = None) -> float:
        """Cumulative price level (deflator) of ``currency`` (the reporting currency when None) from the
        start year through ``year`` (and, when given, through the start of ``month`` within it).

        The start year has a deflator of 1.0; each subsequent year multiplies by
        ``1 + inflation(previous year)/100``, and within a year each month by its monthly
        inflation (so month 1 equals the annual value). Dividing a nominal amount in ``year`` by this
        factor expresses it in start-year money.
        """
        factor = 1.0
        for y in range(self.model.start_year, year):
            factor *= 1 + self.inflation(y, currency=currency) / 100
        if month is not None:
            for rate in self.monthly_rates("inflation", year, currency=currency)[: month - 1]:
                factor *= 1 + rate / 100
        return factor

    @property
    def cost_tables_year(self) -> int:
        """The year whose money the model's own cost tables are in: the run's first, or the one before it that
        ``economy.cost_tables_year`` gives."""
        given = self.config.cost_tables_year
        return self.model.start_year if given is None else min(given, self.model.start_year)

    def table_inflation(self, year: int) -> float:
        """The reporting currency's inflation of ``year`` for :meth:`table_price_level`: one before the run that
        ``earlier_years`` does not give is the long-run assumption."""
        if year >= self.model.start_year or self.is_known("inflation", year):
            return self.inflation(year)
        config = self.config
        return config.stochastic.inflation_mean if config.mode == "stochastic" else config.inflation

    def table_price_level(self, year: int) -> float:
        """What an amount of the model's own cost tables is multiplied by in ``year``: :meth:`cumulative_inflation`, from the
        year the tables are in (:attr:`cost_tables_year`)."""
        factor = 1.0
        for y in range(self.cost_tables_year, year):
            factor *= 1 + self.table_inflation(y) / 100
        return factor

    def pre_step(self):
        # Draw / look up this year's rates before any consumer reads them.
        self._ensure_year(self.model.year)
