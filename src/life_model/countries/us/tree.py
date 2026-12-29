# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. config tree on a model, under its legacy names (U.S. alias entries, ``countries/us/aliases.py``).

The model keeps its :class:`~life_model.config.financial_config.FinancialConfig` as ``model.financial_config``, whose
tree is the U.S. one (:class:`~life_model.countries.us.config.USConfigModel`), and caches every country's year config in
its config set (``model.year_config_for(code, year)``). These functions read the U.S. tree through them:

* ``model.config``: :func:`model_config` (writable: :func:`set_model_config`);
* ``model.config_for_year(year)``: :func:`config_for_year`, the year's view;
* ``model.year_config``: :func:`year_config`, the current year's;
* ``model.tax_params_for_year(year)``: :func:`tax_params_for_year`, the year's tax parameters;
* ``ctx.config`` (an invariant's :class:`~life_model.invariants.YearContext`): :func:`context_config`;
* ``config.tax_year(year, inflation_factor=1.0)`` (a ``FinancialConfig``): :func:`config_tax_year`.
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ...config.financial_config import FinancialConfig
    from ...invariants import YearContext
    from ...model import LifeModel

__all__ = [
    "config_for_year",
    "config_tax_year",
    "context_config",
    "model_config",
    "set_model_config",
    "tax_params_for_year",
    "year_config",
]

#: The U.S. pack's country code.
US = "US"


def model_config(model: "LifeModel") -> "FinancialConfig":
    """The model's config (``model.financial_config``): the neutral base, the U.S. sections and the ``tax_years``
    table, loaded when read."""
    return model.financial_config


def set_model_config(model: "LifeModel", config: "FinancialConfig") -> None:
    """Give the model ``config`` as its config (its config set is rebuilt around it)."""
    model.financial_config = config


def config_for_year(model: "LifeModel", year: int) -> "FinancialConfig":
    """The model's config with ``year``'s tax parameters and contribution limits in effect.

    Built from :func:`tax_params_for_year` (published values, else the projection rule) and cached per year. Tax and
    contribution-limit code reads this instead of the static config so a multi-decade run applies each year's
    brackets, deductions, wage base and limits.
    """
    return model.year_config_for(US, year)


def year_config(model: "LifeModel") -> "FinancialConfig":
    """:func:`config_for_year` for the current simulated year."""
    return model.year_config_for(US, model.year)


def tax_params_for_year(model: "LifeModel", year: int) -> Any:
    """The U.S. tax parameters for ``year``, inflation-projected past the published table.

    For years beyond the last published tax year, the dollar-denominated parameters are indexed by the economy's
    realized cumulative inflation from the last published year to ``year`` (so a 50-year simulation doesn't apply
    frozen present-day brackets in 2050). Years within the published table are returned unchanged.
    """
    return model.financial_config.model.tax_year(year, inflation_factor=model.inflation_factor_for(US, year))


def context_config(ctx: "YearContext") -> "FinancialConfig":
    """The U.S. year config of the invariant context's year (:func:`config_for_year`)."""
    return ctx.model.year_config_for(US, ctx.year)


def config_tax_year(config: "FinancialConfig", year: int, inflation_factor: float = 1.0) -> Any:
    """The tax parameters applicable to calendar ``year`` of ``config``'s tree.

    Years present in the table return their published values. Years outside the table are projected by the
    documented rule: years before the earliest published year use the earliest entry, years after the latest
    published year are frozen at the latest entry, and gaps within the range use the most recent published year at
    or before the requested year. The Social Security wage base is the exception: it is the year's own in every year since
    1951 (``social_security.wage_base``). The returned object has ``year`` stamped with the requested year.

    For years beyond the last published year, pass ``inflation_factor`` (the cumulative price growth from the last
    published year to ``year``, e.g. ``1.34`` for +34%) to index the dollar-denominated parameters (bracket
    thresholds, standard deduction, and contribution limits) instead of freezing them. Values are rounded with
    IRS-style conventions (see :meth:`USConfigModel.project_tax_params
    <life_model.countries.us.config.USConfigModel.project_tax_params>`). The default ``1.0`` reproduces the
    frozen-at-latest behavior.
    """
    return config.model.tax_year(year, inflation_factor=inflation_factor)
