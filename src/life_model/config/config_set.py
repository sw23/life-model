# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The config set (Plan 36-D8): the neutral base plus one config per country.

Every model has one base, :class:`~life_model.config.models.BaseFinancialConfigModel`: the economy, the
bank and brokerage sections, debt, the neutral housing keys and payroll timing. The U.S. tree
(:class:`~life_model.config.models.USConfigModel`, ``model.config``) carries it, so the base is always
the U.S. tree's neutral sections, even in a model with no U.S. connection.

Each other country's config is an instance of its pack's ``Country.config_model`` (a
:class:`~life_model.config.models.CountryConfigModel`): the version a scenario's ``countries:`` block
patched (``FinancialConfig.country_models``), else the pack's packaged defaults, loaded the first time
the country is asked for. Nothing is loaded for a model that only reads the U.S. tree.
"""

from typing import TYPE_CHECKING

from ..countries import get_country
from ..countries.us import US
from .models import BaseFinancialConfigModel, CountryConfigModel

if TYPE_CHECKING:
    from .financial_config import FinancialConfig

__all__ = ["ConfigSet", "MissingCountryConfigError"]


class MissingCountryConfigError(ValueError):
    """A registered country whose pack has no config model (``Country.config_model`` is None)."""


class ConfigSet:
    """The base config plus one config per country, keyed by ISO 3166-1 code.

    ``config_set.country("US")`` is the U.S. :class:`~life_model.config.financial_config.FinancialConfig`
    itself; any other code returns its pack's config model instance. :meth:`year_config` caches the
    per-year projection of a non-U.S. country (the U.S. one stays on ``LifeModel.config_for_year``).
    """

    def __init__(self, us: "FinancialConfig"):
        #: The U.S. config (``model.config``), which carries the base.
        self.us = us
        self._defaults: dict[str, CountryConfigModel] = {}
        self._year_configs: dict[tuple[str, int, int], CountryConfigModel] = {}

    @property
    def base(self) -> BaseFinancialConfigModel:
        """The neutral sections every country shares (the U.S. tree's validated model)."""
        return self.us.model

    def country(self, code: str) -> "FinancialConfig | CountryConfigModel":
        """Country ``code``'s config: the U.S. ``FinancialConfig`` for ``"US"``, else the pack's model.

        Raises :class:`~life_model.countries.UnknownCountryError` for an unregistered code and
        :class:`MissingCountryConfigError` for a country whose pack has no config model.
        """
        country = get_country(code)
        if country.code == US.code:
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

    def year_config(self, code: str, year: int, inflation_factor: float) -> CountryConfigModel:
        """Non-U.S. country ``code``'s config for ``year``, projected with ``inflation_factor`` and cached."""
        model = self.country(code)
        if not isinstance(model, CountryConfigModel):
            raise TypeError("the U.S. year config is LifeModel.config_for_year(year)")
        key = (code, year, id(model))
        cached = self._year_configs.get(key)
        if cached is None:
            cached = model.for_year(year, inflation_factor)
            self._year_configs[key] = cached
        return cached
