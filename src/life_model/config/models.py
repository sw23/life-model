# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The config models every country shares.

:class:`BaseFinancialConfigModel` is the neutral base (``model.base_config``): the economy and exchange rates, the
bank and brokerage sections, the insurance products, credit cards and unpaid bills, the neutral housing keys, stock
compensation, payroll timing and medical inflation. :class:`CountryConfigModel` is the base of a country pack's config
model (``Country.config_model``), and :class:`CostLevels` a country's cost levels. :class:`StrictModel` is the base of
every config model.

The U.S. config models (the U.S. tree, ``USConfigModel``, and its sections, ``US_STATE_CODES``,
``UnknownStateError``...) are the U.S. pack's (:mod:`life_model.countries.us.config`); this module answers their names
too, under their legacy import path, importing the pack on first use.
"""

import pickle
from functools import cache
from importlib.resources import files
from typing import Any, ClassVar, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .._aliases import warn_moved_name
from ..correlation import CORRELATION_NAMES, correlation_problem

#: The U.S. config models this module answers under their legacy import path (:mod:`life_model.countries.us.config`).
_US_MODELS = frozenset(
    {
        "DEFAULT_STATE_KEY",
        "STATE_BRACKET_STATUSES",
        "US_STATE_CODES",
        "YEAR_ONLY_FEDERAL_FIELDS",
        "AMTYear",
        "AccountsConfig",
        "AdditionalStandardDeduction",
        "CTCPhaseoutStartConfig",
        "CharitableConfig",
        "CreditStatuteConfig",
        "DebtConfig",
        "DependentCareYear",
        "DependentsConfig",
        "EITCYear",
        "EarningsTestConfig",
        "EducationCreditsConfig",
        "ElderlyCreditConfig",
        "EstateConfig",
        "EstimatedTaxConfig",
        "FICATaxConfig",
        "FederalTaxConfig",
        "FinancialConfigModel",
        "HSAAccountConfig",
        "HealthcareConfig",
        "HousingConfig",
        "IRAConfig",
        "IRAPhaseoutsYear",
        "InsuranceConfig",
        "Job401kContribLimitConfig",
        "KiddieTaxYear",
        "LTCPremiumLimit",
        "MedicaidLTCConfig",
        "MedicalCostBandConfig",
        "MedicareConfig",
        "MedicareIRMAATierConfig",
        "MedicareYear",
        "MedicareThresholdConfig",
        "MortgageInsuranceConfig",
        "NIITConfig",
        "PensionConfig",
        "Phaseout",
        "Plan529Config",
        "PovertyLine",
        "PremiumTaxCreditYear",
        "QBIYear",
        "RepaymentAssistancePlanConfig",
        "RetirementConfig",
        "SaltCapStatuteConfig",
        "SaltCapYear",
        "SaversCreditYear",
        "Section121ExclusionConfig",
        "SelfEmploymentTaxConfig",
        "SeniorDeductionConfig",
        "SocialSecurityBenefitTaxationConfig",
        "SocialSecurityConfig",
        "StandardDeductionConfig",
        "StateCreditPhaseout",
        "StateFilerAge",
        "StateRetirementExclusion",
        "StateSeniorDeduction",
        "StateStandardDeductionConfig",
        "StateTaxConfig",
        "StateTaxPack",
        "StudentLoanConfig",
        "StudentLoanPhaseoutYear",
        "TaxBracketsConfig",
        "TaxConfig",
        "USConfigModel",
        "USLongTermCareConfig",
        "UnknownStateError",
        "WithholdingTable",
        "WithholdingYear",
        "YearlyTaxParameters",
    }
)


def __getattr__(name: str) -> Any:
    """The U.S. config models (``USConfigModel``, ``US_STATE_CODES``, ``UnknownStateError``...), imported from the U.S.
    pack (:mod:`life_model.countries.us.config`) on first use."""
    if name in _US_MODELS:
        from ..countries.us import config

        warn_moved_name(__name__, name, "life_model.countries.us.config")
        return getattr(config, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class StrictModel(BaseModel):
    """Base for all configuration models.

    ``extra='forbid'`` on every nested model means a misspelled or unknown key
    anywhere in the defaults or in a scenario override raises a ``ValidationError``
    at load time instead of being silently dropped.
    """

    model_config = ConfigDict(extra="forbid")


class BankAccountConfig(StrictModel):
    compound_rate: int = Field(ge=1)


class BrokerageAccountConfig(StrictModel):
    # Share of the growth rate paid out as qualified dividends rather than accruing as untaxed
    # price appreciation. Defaults to 0 so accounts are pure-appreciation unless opted in.
    dividend_yield: float = Field(default=0.0, ge=0)
    # How often dividends are paid: "quarterly" (March, June, September, December) or
    # "monthly"; each payment is the yield's share of the balance (a quarter or a twelfth).
    dividend_frequency: Literal["quarterly", "monthly"] = "quarterly"


class BaseAccountsConfig(StrictModel):
    """The country-neutral account sections (:class:`BaseFinancialConfigModel`): bank and brokerage."""

    bank: BankAccountConfig
    brokerage: BrokerageAccountConfig


class SurrenderPercentagesConfig(StrictModel):
    early: float = Field(ge=0, le=1)
    standard: float = Field(ge=0, le=1)


class LifeInsuranceConfig(StrictModel):
    default_loan_interest_rate: float = Field(ge=0)
    default_cash_value_growth_rate: float = Field(ge=0)
    default_max_missed_payments: int = Field(ge=0)
    surrender_percentages: SurrenderPercentagesConfig
    # Fraction of the yearly premium that funds cash value for whole-life policies.
    cash_value_premium_fraction_first_year: float = Field(ge=0, le=1)
    cash_value_premium_fraction_later: float = Field(ge=0, le=1)
    # Maximum fraction of available cash value that can be borrowed against.
    loan_to_value_ratio: float = Field(ge=0, le=1)
    # Default term-life premium multipliers by attained age (premium = base x multiplier, linearly
    # interpolated between ages). A modeling assumption shaped like level-term rate curves, not a
    # published table.
    term_age_multipliers: dict[int, float] = Field(
        default_factory=lambda: {
            20: 1.0,
            25: 1.1,
            30: 1.3,
            35: 1.6,
            40: 2.1,
            45: 2.8,
            50: 3.8,
            55: 5.2,
            60: 7.1,
            65: 10.0,
            70: 15.0,
            75: 23.0,
            80: 35.0,
            85: 55.0,
        }
    )


class AnnuityConfig(StrictModel):
    default_interest_rate: float = Field(ge=0)
    default_payout_start_age: int = Field(ge=0)
    default_surrender_charge_years: int = Field(ge=0)
    default_surrender_charge_rate: float = Field(ge=0)
    default_period_certain_years: int = Field(ge=0)
    # Actuarial projection horizon and survival cutoff used by the annuity-factor integration.
    max_projection_age: int = Field(ge=0)
    survival_probability_cutoff: float = Field(gt=0, le=1)


class GeneralInsuranceConfig(StrictModel):
    default_premium_increase_rate: float = Field(ge=0)
    default_max_claims_per_year: int = Field(ge=0)


class BasePensionConfig(StrictModel):
    """The country-neutral defined-benefit pension parameters (:class:`BaseInsuranceConfig`)."""

    # Interest rate (percent) for a lump sum's present value and the actuarial survivor reduction when a
    # plan does not state them (a modeling assumption, not the §417(e) segment rates).
    lump_sum_interest_rate: float = Field(default=5.0, ge=0)


class BaseInsuranceConfig(StrictModel):
    """The country-neutral insurance sections (:class:`BaseFinancialConfigModel`): life insurance, annuities,
    general insurance and the pension's neutral parameters."""

    life: LifeInsuranceConfig
    annuity: AnnuityConfig
    general: GeneralInsuranceConfig
    pension: BasePensionConfig = Field(default_factory=BasePensionConfig)


class CreditCardConfig(StrictModel):
    default_interest_rate: float = Field(ge=0)
    default_minimum_payment_percent: float = Field(ge=0, le=100)
    # Dollar floor on the monthly minimum payment (defaults keep existing configs loadable).
    default_minimum_payment_floor: float = Field(default=25.0, ge=0)


class BaseDebtConfig(StrictModel):
    """The country-neutral debt section (:class:`BaseFinancialConfigModel`): credit cards and unpaid bills."""

    credit_card: CreditCardConfig
    # Annual interest (percent) on bills a household could not pay, carried into the next year as
    # ``Person.debt``. None means the credit-card rate: an unpaid shortfall is effectively financed
    # on a card.
    unpaid_balance_interest_rate: float | None = Field(default=None, ge=0)

    @property
    def effective_unpaid_balance_interest_rate(self) -> float:
        """The configured unpaid-balance rate, or the credit-card rate when unset."""
        if self.unpaid_balance_interest_rate is not None:
            return self.unpaid_balance_interest_rate
        return self.credit_card.default_interest_rate


class BaseHousingConfig(StrictModel):
    """The country-neutral housing keys (:class:`BaseFinancialConfigModel`): transaction costs.

    Home appreciation defaults live in the economy section.
    """

    closing_cost_percent: float = Field(default=2.0, ge=0)  # percent of purchase price at buy
    selling_cost_percent: float = Field(default=6.0, ge=0)  # percent of sale price at sell


class StochasticEconomyConfig(StrictModel):
    """Distribution parameters for the ``stochastic`` economy mode.

    Monthly returns are drawn as correlated normals (equity/bond/inflation share a
    correlation matrix); the remaining series are drawn independently. Means and
    volatilities are annual percentages: each month draws around the monthly equivalent of the
    mean (``(1 + mean)^(1/12) - 1``) with ``vol / sqrt(12)``. Defaults reproduce the
    ``fixed``-mode means with historically typical volatilities. ``autocorrelation`` adds an
    AR(1) term per series (``{"equity_return": 0.1}``; default none), since independent monthly
    draws understate how bad months cluster. The three correlations are those of the monthly shocks and must fit
    together (a positive semidefinite matrix); 1 and -1 are allowed. Series with different autocorrelations correlate
    less than their shocks do.
    """

    equity_mean: float = 7.0
    equity_vol: float = Field(default=15.0, ge=0)
    bond_mean: float = 3.0
    bond_vol: float = Field(default=5.0, ge=0)
    inflation_mean: float = 3.0
    inflation_vol: float = Field(default=1.5, ge=0)
    cash_yield_mean: float = 3.0
    cash_yield_vol: float = Field(default=0.5, ge=0)
    home_appreciation_mean: float = 4.0
    home_appreciation_vol: float = Field(default=6.0, ge=0)
    wage_growth_mean: float = 3.0
    wage_growth_vol: float = Field(default=1.0, ge=0)
    equity_bond_correlation: float = Field(default=0.1, ge=-1, le=1)
    equity_inflation_correlation: float = Field(default=-0.1, ge=-1, le=1)
    bond_inflation_correlation: float = Field(default=-0.2, ge=-1, le=1)
    autocorrelation: dict[str, float] = Field(default_factory=dict)

    @field_validator("autocorrelation")
    @classmethod
    def _stationary(cls, value: dict[str, float]) -> dict[str, float]:
        for name, phi in value.items():
            if not -1 < phi < 1:
                raise ValueError(f"autocorrelation of {name!r} must be in (-1, 1), got {phi}")
        return value

    @model_validator(mode="after")
    def _correlations_fit(self) -> Self:
        problem = correlation_problem(
            [getattr(self, name) for name in CORRELATION_NAMES], packaged=self.packaged_correlations()
        )
        if problem is not None:
            raise ValueError(str(problem))
        return self

    @classmethod
    def packaged_correlations(cls) -> tuple[float, float, float]:
        """The packaged values of the three correlations, in the order of ``CORRELATION_NAMES``."""
        equity_bond, equity_inflation, bond_inflation = (cls.model_fields[name].default for name in CORRELATION_NAMES)
        return equity_bond, equity_inflation, bond_inflation


class MortgageRateConfig(StrictModel):
    """The market mortgage rate (``mortgage_rate``), derived from the bond series in every mode (no draw of its own).

    The long rate is the yield the bond series implies: its level is the bond series' long-run return (``bond_return``
    in fixed and path modes, ``stochastic.bond_mean`` in stochastic mode), and each month the bond return's surprise
    against that level moves it by ``-surprise / bond_duration`` (a bond's return is about its yield less its duration
    times the change in yield), while its gap from the level decays by ``persistence``. The mortgage rate is the long
    rate plus ``spread``, at least ``floor``; a path's ``mortgage_rate`` entries replace it.

    The defaults are modeling assumptions, not published figures: ``spread`` about the long-run average of the 30-year
    fixed mortgage rate over the 10-year Treasury yield, ``bond_duration`` an aggregate bond index's, ``persistence``
    a half-life of about three years. All rates are annual percentages.
    """

    spread: float = 1.7
    floor: float = Field(default=2.5, ge=0)
    bond_duration: float = Field(default=6.0, gt=0)
    persistence: float = Field(default=0.98, ge=0, lt=1)


def _normalize_period_keys(series: dict, what: str, owner: str | None = None) -> dict:
    """``series`` with year keys as ints and month keys as ``"YYYY-MM"`` (zero-padded); anything else is an
    error naming ``what`` (and the ``owner`` series)."""
    out: dict = {}
    for key, value in series.items():
        text = str(key)
        if text.isdigit():
            out[int(text)] = value
            continue
        parts = text.split("-")
        if len(parts) == 2 and all(p.isdigit() for p in parts) and 1 <= int(parts[1]) <= 12:
            out[f"{int(parts[0]):04d}-{int(parts[1]):02d}"] = value
            continue
        where = f" for {owner!r}" if owner is not None else ""
        raise ValueError(f"{what} key {key!r}{where} must be a year or 'YYYY-MM'")
    return out


def _is_currency_code(code: object) -> bool:
    """True for a string of three uppercase ASCII letters (the shape of an ISO 4217 code)."""
    return isinstance(code, str) and len(code) == 3 and code.isascii() and code.isalpha() and code.isupper()


class CurrencyEconomyConfig(StrictModel):
    """One currency's economic series: inflation (its CPI), wage growth, and the returns on equities, bonds,
    cash and homes, with the mode that resolves them, and the market mortgage rate derived from the bond series
    (``mortgage``).

    The top level of ``economy`` is the reporting currency's block; ``economy.currencies`` holds one of
    these per other currency the model uses. In ``fixed`` mode every year returns these constants; in
    ``path`` mode the ``paths`` table overrides individual years or months; in ``stochastic`` mode rates
    are drawn from ``stochastic``. All rates are percentages.
    """

    mode: Literal["fixed", "path", "stochastic"] = "fixed"
    inflation: float = 3.0
    wage_growth: float = 3.0
    equity_return: float = 7.0
    bond_return: float = 3.0
    cash_yield: float = 3.0
    home_appreciation: float = 4.0
    # PATH mode: per-rate overrides, e.g. {"equity_return": {2027: -10.0, 2028: -4.0}}. A year key is
    # that year's annual percent; a "YYYY-MM" key is one month's own return (percent for the month).
    # Periods absent from a rate's table fall back to the year's entry, then the fixed constant above.
    paths: dict[str, dict[int | str, float]] = Field(default_factory=dict)
    # What inflation and wage growth were in years before the run's first, e.g. {"inflation": {2027: 2.9}}, in every mode:
    # for amounts indexed from a published year. A year without one takes the long-run assumption of what is indexed.
    earlier_years: dict[Literal["inflation", "wage_growth"], dict[int, float]] = Field(default_factory=dict)
    stochastic: StochasticEconomyConfig = Field(default_factory=StochasticEconomyConfig)
    mortgage: MortgageRateConfig = Field(default_factory=MortgageRateConfig)

    @field_validator("paths")
    @classmethod
    def _path_keys(cls, value: dict[str, dict]) -> dict[str, dict]:
        """Year keys become ints and month keys ``"YYYY-MM"`` (zero-padded); anything else is an error."""
        return {name: _normalize_period_keys(series, "economy path", name) for name, series in value.items()}


class FxPairConfig(StrictModel):
    """One exchange-rate series, ``BASE/QUOTE``: units of the quote currency per unit of the base
    (``USD/CAD: {rate: 1.37}`` means one U.S. dollar buys 1.37 Canadian dollars).

    * ``fixed``: every month is ``rate``.
    * ``path``: ``paths`` sets the level of listed years (``{2027: 1.40}``) or months (``{"2027-03": 1.41}``);
      unlisted months fall back to the year's entry, then ``rate``.
    * ``realized``: the packaged FX history (``config/data/realized_fx.yaml``), month then annual average,
      falling back to ``rate`` where the history ends.
    * ``stochastic``: a monthly log random walk from ``rate`` at the model's first month. Each month's log
      change is the inflation difference of the two currencies that month (relative purchasing power, so
      the real exchange rate has no drift) plus ``volatility / sqrt(12)`` times a standard normal shock
      correlated with each currency's equity shock by ``equity_correlation`` (by currency code; only
      currencies whose economy is stochastic contribute).

    The inverse pair (``CAD/USD``) is derived as ``1 / rate``; list each pair once.
    """

    mode: Literal["fixed", "path", "realized", "stochastic"] = "fixed"
    rate: float = Field(gt=0)
    paths: dict[int | str, float] = Field(default_factory=dict)
    # Annual volatility of the log exchange rate, percent (stochastic mode).
    volatility: float = Field(default=0.0, ge=0)
    equity_correlation: dict[str, float] = Field(default_factory=dict)

    @field_validator("paths")
    @classmethod
    def _path_keys(cls, value: dict) -> dict:
        normalized = _normalize_period_keys(value, "fx path")
        for key, level in normalized.items():
            if not level > 0:
                raise ValueError(f"fx path level for {key!r} must be positive, got {level}")
        return normalized

    @field_validator("equity_correlation")
    @classmethod
    def _correlations(cls, value: dict[str, float]) -> dict[str, float]:
        for code, rho in value.items():
            if not _is_currency_code(code):
                raise ValueError(f"equity_correlation key {code!r} must be a currency code such as 'USD'")
            if not -1 <= rho <= 1:
                raise ValueError(f"equity_correlation of {code} must be in [-1, 1], got {rho}")
        if sum(rho * rho for rho in value.values()) > 1:
            raise ValueError("the squared equity correlations of an FX pair must sum to at most 1")
        return value


class FxConfig(StrictModel):
    """Exchange rates between the model's currencies (:class:`~life_model.fx.FxService`, ``model.fx``).

    A one-currency model needs none: ``rate(c, c)`` is exactly 1 and creates no series.
    """

    # The spread a currency conversion costs, percent of the converted amount (posted as an FX cost).
    cost_pct: float = Field(default=0.0, ge=0, lt=100)
    # "BASE/QUOTE" -> the series, e.g. {"USD/CAD": {"mode": "fixed", "rate": 1.37}}.
    pairs: dict[str, FxPairConfig] = Field(default_factory=dict)

    @field_validator("pairs")
    @classmethod
    def _pair_keys(cls, value: dict[str, FxPairConfig]) -> dict[str, FxPairConfig]:
        for key in value:
            parts = key.split("/") if isinstance(key, str) else []
            if len(parts) != 2 or not all(_is_currency_code(p) for p in parts):
                raise ValueError(f"fx pair {key!r} must be 'BASE/QUOTE' currency codes, such as 'USD/CAD'")
            if parts[0] == parts[1]:
                raise ValueError(f"fx pair {key!r} converts a currency to itself (that rate is always 1)")
            if f"{parts[1]}/{parts[0]}" in value:
                raise ValueError(f"fx pairs {key!r} and its inverse are both listed; list one (the other is 1/rate)")
        return value


class EconomyConfig(CurrencyEconomyConfig):
    """Economy-wide rates that drive account returns, wage growth, and inflation.

    A single :class:`~life_model.economy.EconomyModel` per simulation reads this section
    and answers per-year rate queries. In ``fixed`` mode every year returns these constants;
    in ``path`` mode the ``paths`` table overrides individual years; in ``stochastic`` mode
    rates are drawn from ``stochastic``. All rates are percentages. The defaults are long-run
    assumptions (in ``fixed`` mode every account grows at them unless it sets its own rate).

    The top-level series are the reporting currency's. ``currencies`` adds the series of other
    currencies (``{"CAD": {...}}``, each a :class:`CurrencyEconomyConfig`), and ``fx`` the exchange rates
    between them.
    """

    # The year whose money the model's own cost tables are in (what a child, care, medical costs or a funeral cost by the
    # country's levels), None for the run's first: a year before it, for a household that goes on from an earlier run.
    cost_tables_year: int | None = None
    currencies: dict[str, CurrencyEconomyConfig] = Field(default_factory=dict)
    fx: FxConfig = Field(default_factory=FxConfig)

    @field_validator("currencies")
    @classmethod
    def _currency_keys(cls, value: dict[str, CurrencyEconomyConfig]) -> dict[str, CurrencyEconomyConfig]:
        for code in value:
            if not _is_currency_code(code):
                raise ValueError(f"economy.currencies key {code!r} must be a currency code such as 'CAD'")
        return value


class LTCHazardBandConfig(StrictModel):
    """One age band of the annual long-term-care onset hazard."""

    max_age: int = Field(ge=0)
    annual_hazard: float = Field(ge=0, le=1)


class CareSettingConfig(StrictModel):
    """One long-term-care setting: what a care month there costs, how often an episode starts there and how
    much it raises the death hazard."""

    name: str
    #: Annual cost (start-year dollars, medical inflation); None: the long-term-care ``annual_cost``.
    annual_cost: float | None = Field(default=None, ge=0)
    #: Share of care episodes that start in this setting (the settings' shares sum to 1).
    entry_share: float = Field(ge=0, le=1)
    #: Hazard ratio on the mortality table while in care here: the annual death probability q becomes
    #: ``1 - (1 - q) ** mortality_multiplier``.
    mortality_multiplier: float = Field(default=1.0, ge=0)
    #: Percent of the resident's living spending (the base and essential categorized lines) the setting's fee
    #: replaces, cut for each care month there; 0 (home care) keeps it all. A setting with an offset above 0 is
    #: a facility: while a means-tested program pays the resident's care there, all of their living spending is cut.
    spending_offset_pct: float = Field(default=0.0, ge=0, le=100)


def _default_care_settings() -> "list[CareSettingConfig]":
    # Costs: vintage: 2025, source: CareScout 2025 Cost of Care Survey national medians. Entry shares and the
    # nursing-home hazard ratio are derived from ASPE 2022 and Kelly et al. 2010 (see the U.S. pack's
    # financial_defaults.yaml).
    return [
        CareSettingConfig(name="home_care", annual_cost=80080, entry_share=0.29, mortality_multiplier=1.0),
        CareSettingConfig(name="assisted_living", annual_cost=74400, entry_share=0.28, mortality_multiplier=1.0),
        CareSettingConfig(name="nursing_home", annual_cost=None, entry_share=0.43, mortality_multiplier=2.5),
    ]


class LongTermCareConfig(StrictModel):
    start_age: int = Field(default=65, ge=0)
    # Annual hazard of a paid care episode starting, by age band: calibrated with mean_duration_years to
    # ASPE 2022 (45.3% of 65-year-olds ever use paid LTSS, 0.8 paid years on average); see the YAML.
    hazard_bands: list[LTCHazardBandConfig] = Field(
        default_factory=lambda: [
            LTCHazardBandConfig(max_age=74, annual_hazard=0.01),
            LTCHazardBandConfig(max_age=84, annual_hazard=0.04),
            LTCHazardBandConfig(max_age=200, annual_hazard=0.12),
        ]
    )
    # vintage: 2025, source: CareScout 2025 Cost of Care Survey (semi-private nursing home, national median).
    annual_cost: float = Field(default=114975, ge=0)
    # Mean episode length in years (drawn in whole months, geometric with this mean); calibrated with
    # hazard_bands.
    mean_duration_years: float = Field(default=1.33, gt=0)
    #: Care settings an episode can start in (a setting without a cost costs ``annual_cost``).
    settings: list[CareSettingConfig] = Field(default_factory=_default_care_settings)

    @model_validator(mode="after")
    def _settings_valid(self) -> "LongTermCareConfig":
        if not self.settings:
            raise ValueError("long_term_care.settings needs at least one setting")
        names = [setting.name for setting in self.settings]
        if len(set(names)) != len(names):
            raise ValueError("long_term_care.settings names must be unique")
        total = sum(setting.entry_share for setting in self.settings)
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"long_term_care.settings entry shares must sum to 1 (got {total:g})")
        return self


class BaseHealthcareConfig(StrictModel):
    """The country-neutral healthcare key (:class:`BaseFinancialConfigModel`): medical inflation."""

    # Percentage points that medical inflation runs above CPI.
    # vintage: 2025, source: CMS NHE Projections 2025-2034 (per-capita out-of-pocket growth less CPI-U).
    medical_inflation_premium: float = Field(default=2.0, ge=0)


class ChildCostLevels(StrictModel):
    """A country's child cost bands (:class:`CostLevels`): the yearly cost of a child by age band, in start-year
    money of the country's currency, and the band ages. The childcare band ends at
    :attr:`Child.CHILDCARE_END_AGE <life_model.dependents.child.Child.CHILDCARE_END_AGE>`."""

    childcare_annual_cost: float = Field(ge=0)
    school_age_annual_cost: float = Field(ge=0)
    college_annual_cost: float = Field(ge=0)
    college_start_age: int = Field(ge=0)
    college_years: int = Field(ge=0)
    #: The age a child stops costing the childcare and school-age bands (and an entered ``cost_annual``).
    adult_age: int = Field(ge=0)


class EndOfLifeCosts(StrictModel):
    """A country's end-of-life costs (:class:`CostLevels`): the funeral cost (start-year money of the country's
    currency) and the final-year medical cost as a multiple of the person's yearly medical cost."""

    funeral_cost: float = Field(ge=0)
    final_year_medical_multiplier: float = Field(ge=0)


class CostLevels(StrictModel):
    """A country's cost levels, in its currency: what a household there costs unless the spec enters its own.

    ``CountryConfigModel.cost_levels()`` returns one (or None when the pack publishes none), and neutral code reads
    the residence country's through ``model.cost_level(person, part)``. Each part is None when the country does not
    publish it; a household that relies on a missing part is a validator error (``missing_cost_levels``). The
    out-of-pocket medical curve is not a part: it is the residence country's health system's
    (``HealthSystem.out_of_pocket_bands``).
    """

    #: The parts and how errors name them.
    PARTS: ClassVar[dict[str, str]] = {
        "children": "child cost bands",
        "long_term_care": "long-term care costs",
        "end_of_life": "end-of-life costs",
    }

    children: ChildCostLevels | None = None
    long_term_care: "LongTermCareConfig | None" = None
    end_of_life: EndOfLifeCosts | None = None


class MissingCostLevelsError(LookupError):
    """A country publishes no cost levels of a part a household relies on (``country`` and ``part`` say which)."""

    def __init__(self, country: str, part: str):
        self.country = country
        self.part = part
        super().__init__(
            f"{country} publishes no {CostLevels.PARTS.get(part, part)}: enter the costs in the spec, or add them to "
            "the country pack's cost levels (CountryConfigModel.cost_levels)"
        )


class EquityCompConfig(StrictModel):
    """Defaults for stock compensation.

    These are modeling conventions rather than published figures, so they carry no ``vintage``
    stamp. Every field is defaulted so configs that omit the section still load.
    """

    # Named preset used when a stock plan does not specify a vesting schedule.
    default_schedule: str = "four_year"
    # Vesting length used to build an even schedule when ``default_schedule`` is "even".
    default_vesting_years: int = Field(default=4, ge=1)


class PayrollConfig(StrictModel):
    """Payroll timing. Modeling conventions, not published figures: no ``vintage`` stamp.
    Every field is defaulted so configs that omit the section still load."""

    # Month (1-12) a yearly bonus is paid in (a Salary's bonus_month overrides it).
    bonus_month: int = Field(default=3, ge=1, le=12)


def deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``overrides`` into a copy of ``base`` (dicts only; anything else replaces)."""
    result = dict(base)
    for key, value in overrides.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def split_neutral(
    overrides: dict[str, Any], model: "type[BaseModel] | None" = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Split config ``overrides`` into ``(neutral, country)``: the keys :class:`BaseFinancialConfigModel` (or
    ``model``) has, and the rest (a country tree's own keys, or a misspelled key its validation will report).

    A key whose field is a section is split again by the section's fields (``insurance.life`` is neutral,
    ``insurance.pension.simplified_method_single`` the U.S. tree's); any other value goes whole to the side its key
    is on.
    """
    if model is None:
        model = BaseFinancialConfigModel
    neutral: dict[str, Any] = {}
    country: dict[str, Any] = {}
    for key, value in overrides.items():
        field = model.model_fields.get(key)
        if field is None:
            country[key] = value
            continue
        section = field.annotation
        if isinstance(section, type) and issubclass(section, BaseModel) and isinstance(value, dict):
            inner_neutral, inner_country = split_neutral(value, section)
            if inner_neutral:
                neutral[key] = inner_neutral
            if inner_country:
                country[key] = inner_country
        else:
            neutral[key] = value
    return neutral, country


#: The package whose ``data/base_defaults.yaml`` holds the neutral base's packaged defaults.
BASE_DATA_PACKAGE = "life_model.config"


@cache
def _pickled_yaml(text: str) -> bytes:
    return pickle.dumps(yaml.safe_load(text) or {})


def _packaged_yaml(text: str) -> dict[str, Any]:
    """The data of a packaged YAML file's ``text``. Parsing the U.S. defaults takes longer than building a model, so
    each text is parsed once per process; every call returns its own copy, which the caller may change."""
    return pickle.loads(_pickled_yaml(text))


def base_defaults_data() -> dict[str, Any]:
    """The neutral base's packaged defaults (``config/data/base_defaults.yaml``), not yet validated."""
    data_file = files(BASE_DATA_PACKAGE) / "data" / "base_defaults.yaml"
    return _packaged_yaml(data_file.read_text(encoding="utf-8"))


class BaseFinancialConfigModel(StrictModel):
    """The country-neutral config sections: what neutral code may read.

    The economy (home appreciation defaults included), the bank and brokerage account sections, the
    insurance products (life, annuity, general, the pension's lump-sum rate), credit cards and unpaid
    bills, the neutral housing keys, stock compensation, payroll timing and medical inflation. There is
    no money-rounding section: amounts round by their currency's decimals. The packaged values are
    ``config/data/base_defaults.yaml`` (:func:`base_defaults_data`). Every model has one base, carried by
    the U.S. tree (:class:`~life_model.countries.us.config.USConfigModel` extends this class and its packaged
    data is the base merged with the U.S. pack's), so ``model.config.economy`` and the other neutral paths are
    unchanged. Other
    countries' configs (:class:`CountryConfigModel`) hold only their own sections.
    """

    accounts: BaseAccountsConfig
    insurance: BaseInsuranceConfig
    debt: BaseDebtConfig
    housing: BaseHousingConfig = Field(default_factory=BaseHousingConfig)
    equity_comp: EquityCompConfig = Field(default_factory=EquityCompConfig)
    payroll: PayrollConfig = Field(default_factory=PayrollConfig)
    economy: EconomyConfig = Field(default_factory=EconomyConfig)
    healthcare: BaseHealthcareConfig = Field(default_factory=BaseHealthcareConfig)


class CountryConfigModel(StrictModel):
    """Base for a country pack's config model (``Country.config_model``).

    A country config holds the country's own sections and year-keyed table, and says how a simulated
    year is projected: which years are published, whether the years after the last one are indexed by
    the country's own inflation, and how a year's view is built (each country rounds the way its own
    statutes do). The defaults describe a config without a year table: every year is the config itself.
    ``LifeModel.year_config_for(code, year)`` drives these hooks and caches the result.
    """

    #: The package whose ``data/*.yaml`` files hold the pack's packaged defaults (merged in file-name
    #: order, as ``countries/<cc>/data/``), or None when every field has a default.
    data_package: ClassVar[str | None] = None

    @classmethod
    def packaged_data(cls) -> dict[str, Any]:
        """The pack's packaged defaults, merged and not yet validated."""
        data: dict[str, Any] = {}
        if cls.data_package is not None:
            directory = files(cls.data_package) / "data"
            for entry in sorted(directory.iterdir(), key=lambda e: e.name):
                if entry.name.endswith(".yaml"):
                    data = deep_merge(data, _packaged_yaml(entry.read_text(encoding="utf-8")))
        return data

    @classmethod
    def load_defaults(cls) -> Self:
        """The pack's packaged defaults, validated."""
        return cls(**cls.packaged_data())

    def published_years(self) -> tuple[int, ...]:
        """The years the config's table publishes, ascending (none by default)."""
        return ()

    def indexes_unpublished_years(self) -> bool:
        """Whether years after the last published one are indexed by inflation (else frozen)."""
        return False

    def for_year(self, year: int, inflation_factor: float = 1.0) -> Self:
        """The config in effect in ``year``. ``inflation_factor`` is the cumulative price growth of the
        country's currency from the last published year to ``year`` (1.0 inside the table)."""
        return self

    def cost_levels(self) -> CostLevels | None:
        """The country's cost levels in its currency (:class:`CostLevels`: child cost bands, long-term care, the
        funeral cost and the final-year multiplier), or None when the pack publishes none (the default)."""
        return None
