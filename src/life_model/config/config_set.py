# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The config set: the neutral base plus one config per country.

Every model has one base, :class:`~life_model.config.models.BaseFinancialConfigModel` (``model.base_config``):
the economy, the bank and brokerage sections, the insurance products, credit cards and unpaid bills, the neutral
housing keys, stock compensation, payroll timing and medical inflation. It stands alone: the U.S. tree
(:class:`~life_model.countries.us.config.USConfigModel`, the tree of ``model.financial_config``) is loaded only when
something reads it, and once loaded it carries the base (the same objects), so a scenario patch is seen by both.

Each other country's config is an instance of its pack's ``Country.config_model`` (a
:class:`~life_model.config.models.CountryConfigModel`): the version a scenario's ``countries:`` block
patched (``FinancialConfig.country_models``), else the pack's packaged defaults, loaded the first time
the country is asked for. Nothing is loaded for a model that only reads the U.S. tree.
"""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ..countries import Country, get_country, known_countries, on_register, registry_generation
from .models import BaseFinancialConfigModel, CostLevels, CountryConfigModel

if TYPE_CHECKING:
    from .financial_config import FinancialConfig

__all__ = ["ConfigSet", "MissingCountryConfigError", "is_tree_model"]


class MissingCountryConfigError(ValueError):
    """A registered country whose pack has no config model (``Country.config_model`` is None)."""


def is_tree_model(config_model: "type | None") -> bool:
    """Whether ``config_model`` is a ``FinancialConfig`` tree's: a config model that extends the neutral base
    (:class:`~life_model.config.models.BaseFinancialConfigModel`), so its tree carries the base's sections. One
    registered pack's may: registering a second is refused."""
    return isinstance(config_model, type) and issubclass(config_model, BaseFinancialConfigModel)


def _one_tree(country: Country) -> None:
    """Refuse ``country`` when its config model extends the neutral base and another registered country's does: the
    ``FinancialConfig`` tree (``model.config``) is one pack's, and a second would silently stand in for it."""
    if not is_tree_model(country.config_model):
        return
    for other in known_countries():
        if other.code != country.code and is_tree_model(other.config_model):
            raise ValueError(
                f"{country.name} ({country.code})'s config model {country.config_model.__name__} extends "
                f"BaseFinancialConfigModel, as {other.name} ({other.code})'s {other.config_model.__name__} does: only "
                "one pack's config model may (it is the FinancialConfig tree behind model.config). Extend "
                "CountryConfigModel instead, read the shared neutral sections from model.base_config, and reuse or "
                "extend the neutral section models (BaseHousingConfig, BaseInsuranceConfig, ...) for your own sections."
            )


on_register(_one_tree)


class ConfigSet:
    """The base config plus one config per country, keyed by ISO 3166-1 code.

    ``config_set.country(cc)`` is the :class:`~life_model.config.financial_config.FinancialConfig` itself for the
    country whose config model is its tree (:meth:`tree_country`, the U.S.); any other code returns its pack's config
    model instance. :meth:`for_year` caches every country's per-year projection the same way.
    """

    def __init__(self, us: "FinancialConfig"):
        #: The model's ``FinancialConfig`` (``model.financial_config``): the base, and the tree of :meth:`tree_country`.
        self.us = us
        self._defaults: dict[str, CountryConfigModel] = {}
        self._year_configs: dict[tuple[str, int, int], Any] = {}
        self._cost_levels: dict[tuple[str, int], CostLevels | None] = {}
        # What was last answered by code (and year), valid while the registry and the config's revision are the ones
        # in ``_stamp`` (see ``_current``): a hit costs a dict lookup, with no registry or config read.
        self._recent_years: dict[tuple[str, int], Any] = {}
        self._recent_levels: dict[str, CostLevels | None] = {}
        self._stamp: tuple[int, int] = (-1, -1)

    def _current(self) -> None:
        """Forget the answers kept by code when a country was registered or removed, or the config's tree or country
        configs were replaced, since they were kept."""
        stamp = (registry_generation(), self.us.revision)
        if stamp != self._stamp:
            self._stamp = stamp
            self._recent_years.clear()
            self._recent_levels.clear()

    @property
    def base(self) -> BaseFinancialConfigModel:
        """The neutral sections every country shares (``FinancialConfig.base``; reading them loads no tree)."""
        return self.us.base

    @staticmethod
    def tree_country() -> Country | None:
        """The registered country whose config model is the ``FinancialConfig`` tree's (:func:`is_tree_model`: the
        model that extends the neutral base, the U.S. pack's), or None when no registered pack owns it."""
        for country in known_countries():
            if is_tree_model(country.config_model):
                return country
        return None

    @classmethod
    def tree_country_or_raise(cls) -> Country:
        """:meth:`tree_country`; raises :class:`MissingCountryConfigError` when no registered pack owns the tree."""
        country = cls.tree_country()
        if country is None:
            raise MissingCountryConfigError("no registered country's config model is the FinancialConfig tree")
        return country

    @classmethod
    def tree_code(cls) -> str:
        """:meth:`tree_country`'s code; raises :class:`MissingCountryConfigError` when no registered pack owns the
        tree."""
        return cls.tree_country_or_raise().code

    def country(self, code: str) -> "FinancialConfig | CountryConfigModel":
        """Country ``code``'s config: the U.S. ``FinancialConfig`` for ``"US"``, else the pack's model.

        Raises :class:`~life_model.countries.UnknownCountryError` for an unregistered code and
        :class:`MissingCountryConfigError` for a country whose pack has no config model.
        """
        country = get_country(code)
        if is_tree_model(country.config_model):
            return self.us
        # A scenario's patched config wins; it is looked up on every call, so applying a scenario to
        # ``model.config`` later takes effect (the year cache is keyed on the model's identity).
        model = self.us.country_models.get(country.code)
        if model is None:
            model = self._defaults.get(country.code)
            if model is None:
                if country.config_model is None:
                    raise MissingCountryConfigError(f"{country.name} ({country.code}) has no config model")
                model = self._defaults[country.code] = country.config_model.load_defaults()
        return model

    def cost_levels(self, code: str) -> CostLevels | None:
        """Country ``code``'s cost levels (``CountryConfigModel.cost_levels()`` of its config), None for a country
        that publishes none or has no config model; cached per config. A pack whose cost levels are not filled in
        may raise from its hook (Canada's ``CountryFeatureMissing``)."""
        self._current()
        recent = self._recent_levels
        if code in recent:
            return recent[code]
        try:
            model = self.country_model(code)
        except MissingCountryConfigError:
            return None
        key = (code, id(model))
        if key not in self._cost_levels:
            self._cost_levels[key] = model.cost_levels()
        found = recent[code] = self._cost_levels[key]
        return found

    def country_model(self, code: str) -> CountryConfigModel:
        """Country ``code``'s validated config model: the tree's model (``FinancialConfig.model``, loaded on first use)
        for :meth:`tree_country`, else :meth:`country`. It publishes the country's year table
        (``published_years``, ``indexes_unpublished_years``)."""
        config = self.country(code)
        return config.model if config is self.us else config

    def for_year(self, code: str, year: int, inflation_factor: Callable[[], float]) -> Any:
        """Country ``code``'s config for ``year`` (its config's ``for_year``: a ``FinancialConfig`` view for the
        tree's country, a config model for any other), projected with ``inflation_factor()`` and cached by year and
        validated model (a scenario that replaces the model starts a new entry). ``inflation_factor`` is called only
        when the year is not cached."""
        found = self.recent_year(code, year)
        if found is not None:
            return found
        config = self.country(code)
        model = config.model if config is self.us else config
        key = (code, year, id(model))
        cached = self._year_configs.get(key)
        if cached is None:
            cached = self._year_configs[key] = config.for_year(year, inflation_factor())
        self._recent_years[(code, year)] = cached
        return cached

    def recent_year(self, code: str, year: int) -> Any:
        """Country ``code``'s config for ``year`` when :meth:`for_year` has made it for the registry and config of now,
        else None."""
        stamp = self._stamp
        if stamp[0] != registry_generation() or stamp[1] != self.us.revision:
            self._current()
            return None
        return self._recent_years.get((code, year))
