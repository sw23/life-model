# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import copy
from typing import Any

import yaml
from pydantic import ValidationError

from .._aliases import warn_moved_name
from ..people.country_profile import accepts_aliases
from .models import (
    BaseDebtConfig,
    BaseFinancialConfigModel,
    BaseHealthcareConfig,
    BaseInsuranceConfig,
    CountryConfigModel,
    EconomyConfig,
    EquityCompConfig,
    PayrollConfig,
    base_defaults_data,
    deep_merge,
    split_neutral,
)

__all__ = [
    "YEAR_ONLY_FEDERAL_FIELDS",  # noqa: F822 - from the module __getattr__
    "FinancialConfig",
    "default_financial_config",
    "resolve_financial_config",
]


def __getattr__(name: str) -> Any:
    """``YEAR_ONLY_FEDERAL_FIELDS`` under its legacy import path, from the U.S. pack's config (imported on first
    use)."""
    if name == "YEAR_ONLY_FEDERAL_FIELDS":
        from ..countries.us.config import YEAR_ONLY_FEDERAL_FIELDS

        warn_moved_name(__name__, name, "life_model.countries.us.config")
        return YEAR_ONLY_FEDERAL_FIELDS
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def tree_model() -> type[BaseFinancialConfigModel]:
    """The config model of the tree a :class:`FinancialConfig` holds: the config model of the registered country
    whose model extends :class:`~life_model.config.models.BaseFinancialConfigModel` (the U.S. pack's). Raises
    :class:`~life_model.config.config_set.MissingCountryConfigError` when no registered pack has one."""
    from .config_set import ConfigSet

    return ConfigSet.tree_country_or_raise().config_model  # type: ignore[return-value]


class FinancialConfig:
    """Configuration for financial parameters, limits, and rates.

    The validated Pydantic model (the tree: :func:`tree_model`, the U.S. pack's
    :class:`~life_model.countries.us.config.USConfigModel`) is *the* runtime
    object: domain code reads typed attributes via the ``tax``/``retirement``/...
    properties instead of navigating an untyped dict. Each :class:`~life_model.model.LifeModel`
    owns its own instance (``model.financial_config``); module-level helpers that take an optional
    ``config`` fall back to :func:`default_financial_config`. The U.S. pack's alias table adds its legacy spelling
    ``tax_year(year, inflation_factor=1.0)``, the tree's tax parameters of a year.

    The U.S. tree is validated the first time it is read (:attr:`model` or a section), so a config that is
    only asked for its neutral sections (:attr:`base`) never loads it. A config file is read at construction.
    """

    def __init__(self, config_file: str | None = None, scenario: str | None = None):
        """Initialize financial configuration from YAML file

        Args:
            config_file: Path to configuration file. If None, uses packaged defaults.
            scenario: Optional scenario name to apply after loading defaults.
        """
        self.config_file = config_file
        self.scenario: str | None = None
        self._country_models: dict[str, CountryConfigModel] = {}
        # The U.S. tree, validated on first use (a config file is read at once); the base that stands alone
        # until then (see ``base``).
        self._model: Any = None
        self._base: BaseFinancialConfigModel | None = None
        # Scenario patches of neutral keys applied to the base before the tree was loaded, replayed onto it at load.
        self._pending: list[tuple[str, dict[str, Any]]] = []
        #: A counter that changes whenever the tree or the scenario's country configs are replaced (a key for caching
        #: what is read from them, such as the config set's year configs).
        self.revision = 0
        if config_file is not None:
            self._load()
        if scenario is not None:
            from .scenarios import get_scenario

            self.apply_scenario(scenario, get_scenario(scenario))

    def _load(self) -> Any:
        """Load and validate the configuration file (packaged defaults when no file is given)."""
        tree = tree_model()
        try:
            if self.config_file is None:
                model = tree.load_defaults()
            else:
                with open(self.config_file, "r") as f:
                    model = tree(**yaml.safe_load(f))
        except ValidationError as e:
            source = self.config_file or "packaged defaults"
            raise ValueError(f"Invalid configuration in {source}: {e}")
        self._model = model
        self._base = None
        self.revision += 1
        pending, self._pending = self._pending, []
        for scenario, overrides in pending:
            self._apply_to_tree(scenario, overrides)
        return self._model

    def reset_to_defaults(self) -> None:
        """Reload the configuration file, discarding any applied scenario."""
        self._model = None
        self._base = None
        self._pending = []
        if self.config_file is not None:
            self._load()
        self.scenario = None
        self.country_models = {}
        self.revision += 1

    # ------------------------------------------------------------------
    # Typed access to the validated configuration model
    # ------------------------------------------------------------------
    @property
    def model(self) -> Any:
        """The validated configuration model (the U.S. tree), loaded on first use."""
        model = self._model
        if model is None:
            model = self._load()
        return model

    @property
    def country_models(self) -> dict[str, CountryConfigModel]:
        """Other countries' configs patched by a scenario's ``countries:`` block, by country code. A country without an
        entry uses its pack's packaged defaults (see :class:`~life_model.config.config_set.ConfigSet`). Setting it
        replaces them (and moves :attr:`revision`); change it by setting a new dict, not in place."""
        return self._country_models

    @country_models.setter
    def country_models(self, models: dict[str, CountryConfigModel]) -> None:
        self._country_models = models
        self.revision += 1

    @property
    def loaded(self) -> bool:
        """Whether the U.S. tree has been loaded (:attr:`model` was read, or a config file or scenario needed it)."""
        return self._model is not None

    @property
    def base(self) -> BaseFinancialConfigModel:
        """The neutral sections (:class:`~life_model.config.models.BaseFinancialConfigModel`).

        Once the U.S. tree is loaded it is the tree's own model (the same objects, so a scenario patch is seen by
        both); until then a base validated from ``config/data/base_defaults.yaml`` alone, so reading the neutral
        sections never loads the U.S. tree.
        """
        if self._model is not None:
            return self._model
        base = self._base
        if base is None:
            base = self._base = BaseFinancialConfigModel(**base_defaults_data())
        return base

    @property
    def tax(self) -> Any:
        model = self._model
        return (self._load() if model is None else model).tax

    @property
    def retirement(self) -> Any:
        model = self._model
        return (self._load() if model is None else model).retirement

    @property
    def social_security(self) -> Any:
        model = self._model
        return (self._load() if model is None else model).social_security

    @property
    def accounts(self) -> Any:
        model = self._model
        return (self._load() if model is None else model).accounts

    @property
    def insurance(self) -> BaseInsuranceConfig:
        model = self._model
        return (self._load() if model is None else model).insurance

    @property
    def debt(self) -> BaseDebtConfig:
        model = self._model
        return (self._load() if model is None else model).debt

    @property
    def housing(self) -> Any:
        model = self._model
        return (self._load() if model is None else model).housing

    @property
    def estate(self) -> Any:
        model = self._model
        return (self._load() if model is None else model).estate

    @property
    def economy(self) -> EconomyConfig:
        model = self._model
        return (self._load() if model is None else model).economy

    @property
    def healthcare(self) -> BaseHealthcareConfig:
        model = self._model
        return (self._load() if model is None else model).healthcare

    @property
    def dependents(self) -> Any:
        model = self._model
        return (self._load() if model is None else model).dependents

    @property
    def equity_comp(self) -> EquityCompConfig:
        model = self._model
        return (self._load() if model is None else model).equity_comp

    @property
    def payroll(self) -> PayrollConfig:
        model = self._model
        return (self._load() if model is None else model).payroll

    def for_year(self, year: int, inflation_factor: float = 1.0) -> "FinancialConfig":
        """This config for one simulated year: a :meth:`year_view` of the tree's year (its config model's
        ``for_year``: the year's table, projected with ``inflation_factor`` past the last published year). What
        ``LifeModel.year_config_for`` caches for the tree's country."""
        return self._view(self.model.for_year(year, inflation_factor))

    def year_view(self, params: Any, inflation_factor: float = 1.0) -> "FinancialConfig":
        """A config for one simulated year: this config with ``params``' values swapped in.

        The year-table values replace the static ones everywhere the model reads them: the federal
        standard deduction and brackets, the Social Security wage base (FICA and AIME share it), and
        the 401k (402(g) and, when the table has it, 415(c)), IRA and HSA contribution limits. Preferential capital-gains brackets are not in the
        year table; past the last published year they are scaled by ``inflation_factor`` (the same
        factor the table values were projected with), otherwise left as configured.

        The view is a shallow copy that shares every other sub-model with this config, so it must be
        treated as read-only.
        """
        return self._view(self.model.year_model(params, inflation_factor))

    def _view(self, model: Any) -> "FinancialConfig":
        """A read-only copy of this config holding ``model`` as its tree."""
        view = object.__new__(FinancialConfig)
        view.config_file = self.config_file
        view.scenario = self.scenario
        view._country_models = self._country_models
        view._model = model
        view._base = None
        view._pending = []
        view.revision = self.revision
        return view

    # ------------------------------------------------------------------
    # Convenience methods (typed, read from the model)
    # ------------------------------------------------------------------
    def get_federal_standard_deduction(self, filing_status: Any) -> float:
        """Get federal standard deduction for filing status.

        HEAD_OF_HOUSEHOLD uses its own configured value when present and falls back to
        ``single`` when the config carries no head_of_household data (documented behavior).
        """
        deduction = self.model.tax.federal.standard_deduction
        # A qualifying surviving spouse uses the joint amounts (IRC §1(a), §63(c)(2)(A)).
        if filing_status.value in (2, 5):
            return deduction.married_filing_jointly
        if filing_status.value == 3 and deduction.head_of_household is not None:
            return deduction.head_of_household
        if filing_status.value == 4:
            if deduction.married_filing_separately is not None:
                return deduction.married_filing_separately
            return deduction.married_filing_jointly / 2
        return deduction.single

    def get_federal_tax_brackets(self, filing_status: Any) -> list:
        """Get federal tax brackets for filing status (HEAD_OF_HOUSEHOLD falls back to single)."""
        brackets = self.model.tax.federal.tax_brackets
        if filing_status.value in (2, 5):
            return brackets.married_filing_jointly
        if filing_status.value == 3 and brackets.head_of_household is not None:
            return brackets.head_of_household
        if filing_status.value == 4:
            return self._separate_brackets(brackets)
        return brackets.single

    def get_capital_gains_brackets(self, filing_status: Any) -> list:
        """Get preferential capital-gains brackets for filing status (HEAD_OF_HOUSEHOLD falls back
        to single)."""
        brackets = self.model.tax.federal.capital_gains
        if filing_status.value in (2, 5):
            return brackets.married_filing_jointly
        if filing_status.value == 3 and brackets.head_of_household is not None:
            return brackets.head_of_household
        if filing_status.value == 4:
            return self._separate_brackets(brackets)
        return brackets.single

    @staticmethod
    def _separate_brackets(brackets: Any) -> list:
        """Married-filing-separately brackets: configured, else the joint thresholds halved."""
        if brackets.married_filing_separately is not None:
            return brackets.married_filing_separately
        return [[low / 2, high / 2, rate] for low, high, rate in brackets.married_filing_jointly]

    def get_job_401k_contrib_limit(self, age: int) -> int:
        """Get 401k contribution limit based on age"""
        limit = self.model.retirement.job_401k_contrib_limit
        if age < limit.catch_up_age:
            return limit.base
        low, high = limit.super_catch_up_ages
        if limit.super_catch_up_amount is not None and low <= age <= high:
            return limit.base + max(limit.catch_up_amount, limit.super_catch_up_amount)
        return limit.base + limit.catch_up_amount

    def get_job_401k_annual_additions_limit(self) -> int:
        """Get the 415(c) overall annual-additions limit (employee + employer, per plan)."""
        return self.model.retirement.job_401k_contrib_limit.annual_additions_limit

    def get_max_tax_rate(self, filing_status: Any) -> float:
        """Get maximum tax rate for filing status"""
        brackets = self.get_federal_tax_brackets(filing_status)
        return brackets[-1][2] if brackets else 0.0

    # ------------------------------------------------------------------
    # Scenario application (re-validated through Pydantic)
    # ------------------------------------------------------------------
    def with_scenario(self, scenario: str) -> "FinancialConfig":
        """A copy of this config with the named scenario applied (:meth:`apply_scenario`); this one is unchanged."""
        from .scenarios import get_scenario

        config = copy.copy(self)  # (applying a scenario replaces what the copy shares, and changes none of it)
        config._pending = list(self._pending)
        config.apply_scenario(scenario, get_scenario(scenario))
        return config

    def apply_scenario(self, scenario: str, overrides: dict[str, Any]) -> None:
        """Apply scenario overrides, re-validating the merged config.

        Overrides are deep-merged into the current configuration and re-validated
        through the tree's model (:func:`tree_model`), so a misspelled key or an
        out-of-range value in a scenario raises an error instead of silently
        creating a dead branch.

        Neutral top-level keys (:func:`~life_model.config.models.split_neutral`) patch the base; the U.S.
        tree's own top-level keys patch the U.S. tree (its legacy spelling), loading it. While the tree is
        not loaded, neutral keys alone patch the standalone base and are replayed onto the tree, in order,
        when it loads, so the result is the same as patching it at once. A ``countries:`` block
        (``countries: {CA: {...}}``) patches a country's config: each entry is merged into that country's
        current config (its pack's defaults the first time) and validated against the pack's config model
        (``Country.config_model``) before anything is applied. ``countries: {US: {...}}`` is the U.S. tree's
        equal spelling: it holds only the tree's own keys (a neutral key there is an error: it goes at the
        top level) and is merged over the top-level keys.
        """
        countries = None
        if "countries" in overrides:
            countries, tree_block = self._country_overlays(scenario, overrides["countries"])
            overrides = {key: value for key, value in overrides.items() if key != "countries"}
            if tree_block:
                overrides = self._deep_merge(overrides, tree_block)
        neutral, country_only = split_neutral(overrides)
        if self._model is None and not country_only:
            # Neutral keys alone patch the base without loading the U.S. tree; the tree replays them when it loads.
            try:
                self._base = BaseFinancialConfigModel(**self._deep_merge(self.base.model_dump(), neutral))
            except ValidationError as e:
                raise ValueError(f"Invalid scenario '{scenario}': {e}")
            self._pending.append((scenario, overrides))
        else:
            self._apply_to_tree(scenario, overrides)
        if countries:
            self.country_models = {**self.country_models, **countries}
        self.scenario = scenario
        self.revision += 1

    def _apply_to_tree(self, scenario: str, overrides: dict[str, Any]) -> None:
        """Merge ``overrides`` into the U.S. tree (loading it first) and re-validate it."""
        merged = self._deep_merge(self.model.model_dump(), overrides)
        self._propagate_to_tax_years(merged, overrides)
        try:
            self._model = tree_model()(**merged)
        except ValidationError as e:
            raise ValueError(f"Invalid scenario '{scenario}': {e}")
        self._base = None
        self.revision += 1

    def _country_overlays(self, scenario: str, blocks: Any) -> tuple[dict[str, CountryConfigModel], dict[str, Any]]:
        """Validate a scenario's ``countries:`` block: each country's patched config, by code, and the block of the
        country whose config is the U.S. tree (empty when there is none), which patches the tree."""
        from ..countries import UnknownCountryError, get_country
        from .config_set import is_tree_model

        if not isinstance(blocks, dict):
            # A malformed scenario is a ValueError, like every other scenario error.
            raise ValueError(f"Invalid scenario '{scenario}': 'countries' maps country codes to blocks")  # noqa: TRY004
        patched: dict[str, CountryConfigModel] = {}
        tree_block: dict[str, Any] = {}
        for code, block in blocks.items():
            where = f"Invalid scenario '{scenario}': countries.{code}"
            try:
                country = get_country(code)
            except UnknownCountryError as e:
                raise ValueError(f"{where}: {e}")
            if country.config_model is None:
                raise ValueError(f"{where}: {country.name} has no config")
            if not isinstance(block, dict):
                raise ValueError(f"{where}: expected a mapping of config keys")  # noqa: TRY004
            if is_tree_model(country.config_model):
                neutral, _ = split_neutral(block)
                if neutral:
                    raise ValueError(
                        f"{where}: {', '.join(_paths(neutral))} patch the neutral base; write them at the top level"
                    )
                tree_block = self._deep_merge(tree_block, block)
                continue
            current = self.country_models.get(code)
            if current is None:
                current = country.config_model.load_defaults()
            try:
                patched[code] = country.config_model(**deep_merge(current.model_dump(), block))
            except ValidationError as e:
                raise ValueError(f"{where}: {e}")
        return patched, tree_block

    #: Static config paths whose values the per-year table also carries, mapped to the year-entry
    #: field. Simulated years read the year table, so a scenario that overrides one of these static
    #: values is applied to every year entry too (see :meth:`_propagate_to_tax_years`).
    _YEAR_TABLE_FIELDS = (
        (("tax", "federal", "standard_deduction"), "standard_deduction"),
        (("tax", "federal", "tax_brackets"), "tax_brackets"),
        (("tax", "fica", "social_security_max_income"), "ss_wage_base"),
        (("retirement", "job_401k_contrib_limit", "base"), "limit_401k_base"),
        (("retirement", "job_401k_contrib_limit", "catch_up_amount"), "limit_401k_catch_up"),
        (("retirement", "ira", "contribution_limit"), "limit_ira"),
        (("accounts", "hsa", "contribution_limit"), "limit_hsa_self"),
        (("accounts", "hsa", "contribution_limit_family"), "limit_hsa_family"),
        (("tax", "federal", "capital_gains"), "capital_gains"),
        (("tax", "federal", "niit"), "niit"),
        (("tax", "federal", "estate_tax_exemption"), "estate_tax_exemption"),
        (("tax", "federal", "salt_deduction_cap"), "salt.cap"),
        (("tax", "federal", "salt_phaseout_threshold"), "salt.phaseout_threshold"),
        (("tax", "federal", "senior_deduction", "amount"), "senior_deduction_amount"),
        (("dependents", "ctc_per_child"), "ctc_per_child"),
        (("dependents", "ctc_refundable_max"), "ctc_refundable_max"),
    )

    @classmethod
    def _propagate_to_tax_years(cls, merged: dict[str, Any], overrides: dict[str, Any]) -> None:
        """Copy scenario overrides of static year-table fields into every ``tax_years`` entry.

        Without this, a scenario such as ``high_tax`` that sets ``tax.federal.tax_brackets`` would
        change only the static fallback while every simulated year kept the published table. Dict
        values (per-filing-status deductions and brackets) are merged per status, so overriding
        ``single`` alone leaves the other statuses' year values intact. Explicit ``tax_years``
        entries in the same scenario were merged first and are overwritten by the static override.
        """
        for path, field in cls._YEAR_TABLE_FIELDS:
            node: Any = overrides
            for key in path:
                if not isinstance(node, dict) or key not in node:
                    break
                node = node[key]
            else:
                for entry in merged.get("tax_years", {}).values():
                    if "." in field:  # a field of a nested year entry (``salt.cap``)
                        outer, inner = field.split(".", 1)
                        if isinstance(entry.get(outer), dict):
                            entry[outer] = {**entry[outer], inner: node}
                        continue
                    if isinstance(node, dict) and isinstance(entry.get(field), dict):
                        entry[field] = cls._deep_merge(entry[field], node)
                    else:
                        entry[field] = node
                if field == "ss_wage_base" and "social_security" in merged:
                    # The bases of the years without an entry would otherwise win in those years.
                    merged["social_security"]["wage_base"] = {}
        medicare = (overrides.get("healthcare") or {}).get("medicare") or {}
        if "years" not in medicare and medicare.keys() - {"eligibility_age"} and "tax_years" in merged:
            # Medicare amounts the scenario sets hold from the start year on: the published ones would win from theirs.
            merged["healthcare"]["medicare"]["years"] = {}

    _deep_merge = staticmethod(deep_merge)

    # Social Security historical tables (typed helpers) -----------------
    def get_avg_wage_index_table(self) -> dict[int, float]:
        """Get the full average wage index table."""
        return self.model.social_security.avg_wage_index

    def get_cost_of_living_adj_table(self) -> dict[int, float]:
        """Get the full cost-of-living adjustment table."""
        return self.model.social_security.cost_of_living_adj

    def get_bend_points_table(self) -> dict[int, list[int]]:
        """Get the full bend-points table."""
        return self.model.social_security.bend_points


def _paths(data: dict[str, Any], prefix: str = "") -> list[str]:
    """The dotted paths of ``data``'s leaves (``{"economy": {"inflation": 1}}`` -> ``["economy.inflation"]``)."""
    found = []
    for key, value in data.items():
        path = f"{prefix}{key}"
        found += _paths(value, f"{path}.") if isinstance(value, dict) and value else [path]
    return found


_default_config: FinancialConfig | None = None


def default_financial_config() -> FinancialConfig:
    """Return the shared packaged-defaults config, loading it on first use.

    This is the fallback for module-level helpers called without a ``config``. Models never
    use it: each :class:`~life_model.model.LifeModel` builds its own instance. Loading is lazy
    so that ``import life_model`` performs no file I/O.
    """
    global _default_config
    if _default_config is None:
        _default_config = FinancialConfig()
    return _default_config


def resolve_financial_config(config: FinancialConfig | None) -> FinancialConfig:
    """Return ``config`` if given, else the packaged defaults (see :func:`default_financial_config`)."""
    return config if config is not None else default_financial_config()


accepts_aliases(FinancialConfig)
