# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Declarative household specification (``HouseholdSpec``).

A ``HouseholdSpec`` is plain data (YAML or JSON) describing a household: its people, their jobs,
accounts, debts, housing, insurance, Social Security, healthcare, giving, children and spending,
the marriages between them, and dated life events. :func:`life_model.spec.builder.build_model`
turns a spec into a ready-to-run :class:`~life_model.model.LifeModel`; the core constructors stay
the low-level API underneath.

Conventions (enforced by the field types and :mod:`life_model.spec.validate`):

* **Units.** Every rate field ends in ``_pct`` and is a percentage: ``4.5`` means 4.5%. A value
  between -1 and 1 on a field whose typical magnitude is above 1 produces a "did you mean 4.5?" warning (another limit
  where smaller percents are real, or 1 is implausible too).
* **Periods.** Every flow states its period: ``*_annual`` (per year) or ``*_monthly`` (per month).
  Balances, prices and one-time amounts are plain amounts in the holder's currency at the as-of date.
* **Signs.** Money is never negative: debts are entered as positive balances.
* **Growth.** Fields typed ``GrowthPct`` take a percentage or the string ``"economy"``, which
  follows the simulation economy (inflation, wage growth, the account's asset-class return or home
  appreciation) and therefore varies under stochastic and path economies.
* **Strictness.** Every model forbids unknown keys, so a typo fails loudly.
* **Not yet supported.** Fields marked ``x-not-yet-supported`` in the JSON Schema (and "NOT YET
  SUPPORTED" in their description) are declared so statements can be written down today, but the
  engine cannot simulate them yet; the validator rejects a spec that sets one. Supporting such a
  field means removing its marker and teaching the builder and extractor to map it.
"""

import warnings
from calendar import monthrange
from datetime import date
from decimal import Decimal
from functools import reduce
from operator import or_
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    SerializerFunctionWrapHandler,
    Tag,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_core import PydanticCustomError

#: Version of the spec format written by :func:`life_model.spec.io.dump`.
SPEC_VERSION = 2

#: JSON Schema keys carried in ``json_schema_extra`` (also read by the validator and docs script).
NYS_KEY = "x-not-yet-supported"
UNIT_KEY = "x-unit"
CORE_KEY = "x-core"
ABOVE_ONE_KEY = "x-typical-above-one"
FRACTION_LIMIT_KEY = "x-fraction-up-to"


def spec_field(
    default: Any = ...,
    *,
    description: str,
    unit: str | None = None,
    core: str | None = None,
    not_yet_supported: str | None = None,
    typical_above_one: bool = False,
    fraction_up_to: float | None = None,
    **kwargs: Any,
) -> Any:
    """A ``pydantic.Field`` carrying the spec metadata (unit, core mapping, support status).

    Args:
        default: Field default (``...`` for required).
        description: Human/LLM-facing description; should state unit and period.
        unit: Unit label (``percent``, ``money``, ``money/year``, ``money/month``, ``year``, ``age``...).
            Money units are currency-neutral: the amount is in its holder's currency. The docs generator
            shows ``money`` on a neutral model and the owning country's currency (``USD/year``) on a model a
            country's fragment owns.
        core: The core constructor argument the field maps to (``Class.argument``).
        not_yet_supported: When set, a short reason the engine cannot simulate the field yet (e.g.
            ``"employer group life is not modeled"``). The validator rejects any non-default value
            for the field while the marker is present.
        typical_above_one: For percents whose real-world values are normally above 1 (growth, contribution, interest
            rates): a value between -1 and 1, other than 0, triggers a warning that it looks like a fraction.
        fraction_up_to: The same with another limit (inclusive), for a percent that is normally much more than 1 (a
            share of something, 1: the value 1 can be meant as all of it; a multiple, 2) or can well be less. A yearly
            growth or a loan's rate is above 0.25 when it is a percent, small ones included (0.5% a year), and below when it
            is a fraction (0.25 for 25%); a single year's raise and a home's appreciation, 0.5 (a fall of 0.3 for 30%); a
            property tax, 0.05.
    """
    extra: dict[str, Any] = {}
    if unit is not None:
        extra[UNIT_KEY] = unit
    if core is not None:
        extra[CORE_KEY] = core
    if not_yet_supported is not None:
        extra[NYS_KEY] = not_yet_supported
        description = f"{description} NOT YET SUPPORTED ({not_yet_supported}): rejected by the validator."
    if typical_above_one:
        extra[ABOVE_ONE_KEY] = True
    if fraction_up_to is not None:
        extra[FRACTION_LIMIT_KEY] = fraction_up_to
    return Field(default, description=description, json_schema_extra=extra or None, **kwargs)


class SpecModel(BaseModel):
    """Base for every spec model: unknown keys are errors, and assignment re-validates."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    #: Set on a model class that the engine cannot simulate yet: a short reason (e.g. "divorce is not modeled").
    NOT_YET_SUPPORTED: ClassVar[str | None] = None
    #: The core class this model is built into (documentation only).
    CORE_CLASS: ClassVar[str | None] = None
    #: Fields serialized only when set (the output-shape rule: an unset field is not written, so a spec that does not
    #: use a field dumps the same whether or not the schema has it, and so does ``RunResult.to_json``).
    _OMIT_WHEN_NONE: ClassVar[tuple[str, ...]] = ()
    #: Field name -> its spec key, for a key that is not a Python name (``from_`` is written ``from``). The
    #: field declares the key as its ``alias``; a dump writes the key even without ``by_alias``.
    _KEYS: ClassVar[dict[str, str]] = {}

    @model_serializer(mode="wrap")
    def _omit_unset_fields(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if self._OMIT_WHEN_NONE and isinstance(data, dict):
            for name in self._OMIT_WHEN_NONE:
                for key in (name, self._KEYS.get(name, name)):  # (the key it has in a dump by alias)
                    if data.get(key, "") is None:
                        del data[key]
        if self._KEYS and isinstance(data, dict):
            data = {self._KEYS.get(name, name): value for name, value in data.items()}
        return data


# --- Unit types ---------------------------------------------------------------------------------

#: A percentage (4.5 = 4.5%).
Percent = Annotated[float, Field(ge=-100, le=1000)]
#: A non-negative percentage.
NonNegativePercent = Annotated[float, Field(ge=0, le=1000)]
#: A percentage or ``"economy"`` (follow the simulation economy's matching rate).
GrowthPct = Percent | Literal["economy"]
#: Dollars; never negative (debts are entered as positive balances).
NonNegativeMoney = Annotated[float, Field(ge=0)]
#: An age in whole years.
Age = Annotated[int, Field(ge=0, le=119)]
#: A (possibly fractional) age such as a retirement age of 59.5.
AgeFloat = Annotated[float, Field(ge=0, le=119)]
#: The longest term, in years and in months, that a loan, a contract or a record of the past can have.
MAX_YEARS = 100
MAX_MONTHS = 12 * MAX_YEARS
#: A calendar year.
Year = Annotated[int, Field(ge=1900, le=2200)]
#: A spec identifier (referenced by other entries).
# (Character class written so docutils does not read "..._]" as a hyperlink reference.)
Identifier = Annotated[str, Field(pattern=r"^[-0-9A-Z_a-z]+$", min_length=1, max_length=64)]
#: A ``YYYY-MM`` calendar month.
YearMonth = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


def _id_field(what: str) -> Any:
    return spec_field(
        None,
        description=f"Optional identifier for this {what}, unique across the spec. Required when another entry "
        "references it (a 401k's job, an event's target, a relative event's anchor).",
    )


#: Spec models that take the optional ``country`` / ``currency`` pair, by class name.
SITUS_MODELS: list[str] = []


def situs_fields(what: str, *, foreign_currency_ok: bool = False):
    """Class decorator: append the optional ``country`` and ``currency`` fields to an item model.

    Both are omitted from the dump when unset (the output-shape rule). ``foreign_currency_ok`` marks a kind
    whose currency may differ from its country's (the validator's ``currency_mismatch`` rule).
    """

    def decorate(model: type[BaseModel]) -> type[BaseModel]:
        model.FOREIGN_CURRENCY_OK = foreign_currency_ok  # type: ignore[attr-defined]
        currency_rule = (
            "may be another currency than the country's (an account held abroad or in a foreign-currency deposit)"
            if foreign_currency_ok
            else "must be the country's currency (only bank, brokerage and fixed-income accounts may hold another)"
        )
        model.__pydantic_fields__["country"] = FieldInfo.from_annotated_attribute(
            str | None,
            spec_field(
                None,
                description=f"Country (ISO 3166-1 alpha-2) whose rules govern this {what}; default: the owner's "
                "country of residence when it is created. Fixed after.",
            ),
        )
        model.__pydantic_fields__["currency"] = FieldInfo.from_annotated_attribute(
            str | None,
            spec_field(
                None,
                description=f"Currency (ISO 4217) of the {what}'s amounts; default: the country's currency. It "
                f"{currency_rule}.",
            ),
        )
        model._OMIT_WHEN_NONE = (*model._OMIT_WHEN_NONE, "country", "currency")
        model.model_rebuild(force=True)
        SITUS_MODELS.append(model.__name__)
        return model

    return decorate


# --- Meta and economy ---------------------------------------------------------------------------


class Meta(SpecModel):
    """Run metadata: the simulated period, seed, named scenario and state defaults."""

    CORE_CLASS = "LifeModel"

    name: str = spec_field(description="Short name of the household.", min_length=1)
    description: str | None = spec_field(None, description="Free-text description.")
    as_of: str | None = spec_field(
        None,
        description="Date the balances were read from statements (YYYY-MM or YYYY-MM-DD). Informational.",
        pattern=r"^\d{4}-(0[1-9]|1[0-2])(-\d{2})?$",
    )
    start_year: Year = spec_field(description="First simulated year.", unit="year", core="LifeModel.start_year")
    end_year: Year | None = spec_field(
        None,
        description="Last simulated year (inclusive). Defaults to start_year + 50.",
        unit="year",
        core="LifeModel.end_year",
    )
    start: YearMonth | None = spec_field(
        None,
        description="First simulated month (YYYY-MM), in start_year: a model started in October simulates "
        "three months of its first year. Defaults to January of start_year.",
        unit="YYYY-MM",
        core="LifeModel.start",
    )
    year_to_date_from: Annotated[int, Field(ge=1, le=11)] | None = spec_field(
        None,
        description="The first month (1-11) of the first year that the year_to_date blocks cover, for a household that itself "
        "began part-way through that year; default 1 (January).",
        unit="month",
        core="LifeModel.year_known_from",
    )
    seed: int | None = spec_field(
        None, description="Random seed (stochastic economy and mortality draws).", core="LifeModel.seed"
    )
    scenario: str | None = spec_field(
        None,
        description="Named economic/regulatory scenario from life_model.config.scenarios (e.g. 'recession').",
        core="LifeModel.scenario",
    )
    default_state: str | None = spec_field(
        None,
        description="Two-letter state of residence for people without a residency. Must have a state "
        "tax pack (unknown codes are errors, never a silent flat 6%).",
        core="config.tax.state.default_state",
    )
    default_country: str | None = spec_field(
        None,
        description="ISO 3166-1 alpha-2 code of the country that supplies the household's defaults: the "
        "reporting currency and the country of a residence given without one. Defaults to US. An unknown code is an "
        "error. 'state' keeps meaning a U.S. state whatever the default.",
    )
    reporting_currency: str | None = spec_field(
        None,
        description="ISO 4217 code of the currency the results are reported in. Defaults to the default "
        "country's currency (USD). An unknown code is an error.",
        core="LifeModel.reporting_currency",
    )
    accepted_warnings: list[Annotated[str, Field(pattern=r"^[a-z_.]+(@\S+)?$")]] | None = spec_field(
        None,
        description="Validator warning codes the household keeps on purpose (e.g. [default_child_costs, "
        "cash_not_invested]): the validator drops them, so they do not fail --checks strict. code@path accepts the "
        "warning of one place, by the path the validator shows, or with ids in it: "
        "fraction_percent@people[alex].jobs[main].raise_pct (what is in the brackets is an id before it is a number). "
        "A saved household has the ids. Record why with the assumptions you report. Errors cannot be accepted, a code that no "
        "warning has is an error, and a path that no warning can have is a warning.",
    )

    @field_validator("accepted_warnings")
    @classmethod
    def _sorted_codes(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else sorted(set(value))

    _OMIT_WHEN_NONE = ("year_to_date_from", "default_country", "reporting_currency")


class StochasticEconomy(SpecModel):
    """Distribution parameters for ``mode: stochastic`` (all optional; percentages).

    A mean is the average of single years, not a long-run compound growth rate: money typically grows by less, at a 15%
    volatility by about 1.2 points a year (docs/configuration.md, "Average return and growth").
    """

    CORE_CLASS = "config.economy.stochastic"

    equity_mean_pct: Percent | None = spec_field(
        None,
        description="Mean equity return: the average of single years. When your figure is a long-run compound growth "
        "rate, enter more: 8.2 for 7% a year at the packaged 15% volatility.",
        unit="percent",
        fraction_up_to=0.25,
    )
    equity_vol_pct: NonNegativePercent | None = spec_field(
        None, description="Equity volatility.", unit="percent", typical_above_one=True
    )
    bond_mean_pct: Percent | None = spec_field(
        None, description="Mean bond return.", unit="percent", fraction_up_to=0.25
    )
    bond_vol_pct: NonNegativePercent | None = spec_field(
        None, description="Bond volatility.", unit="percent", fraction_up_to=0.25
    )
    inflation_mean_pct: Percent | None = spec_field(
        None, description="Mean inflation.", unit="percent", fraction_up_to=0.25
    )
    inflation_vol_pct: NonNegativePercent | None = spec_field(
        None, description="Inflation volatility.", unit="percent", fraction_up_to=0.05
    )
    cash_yield_mean_pct: Percent | None = spec_field(
        None, description="Mean cash yield.", unit="percent", fraction_up_to=0.05
    )
    cash_yield_vol_pct: NonNegativePercent | None = spec_field(
        None, description="Cash yield volatility.", unit="percent", fraction_up_to=0.05
    )
    home_appreciation_mean_pct: Percent | None = spec_field(
        None, description="Mean home appreciation.", unit="percent", fraction_up_to=0.5
    )
    home_appreciation_vol_pct: NonNegativePercent | None = spec_field(
        None, description="Home appreciation volatility.", unit="percent", typical_above_one=True
    )
    wage_growth_mean_pct: Percent | None = spec_field(
        None, description="Mean wage growth.", unit="percent", fraction_up_to=0.25
    )
    wage_growth_vol_pct: NonNegativePercent | None = spec_field(
        None, description="Wage growth volatility.", unit="percent", fraction_up_to=0.05
    )
    equity_bond_correlation: float | None = spec_field(
        None,
        description="Equity/bond correlation of the monthly shocks (-1..1, unitless). The three correlations must "
        "fit together, the packaged ones left in place included (validator: impossible_correlations).",
        ge=-1,
        le=1,
    )
    equity_inflation_correlation: float | None = spec_field(
        None, description="Equity/inflation correlation (-1..1, unitless).", ge=-1, le=1
    )
    bond_inflation_correlation: float | None = spec_field(
        None, description="Bond/inflation correlation (-1..1, unitless).", ge=-1, le=1
    )


EconomyRate = Literal[
    "inflation_pct",
    "wage_growth_pct",
    "equity_return_pct",
    "bond_return_pct",
    "cash_yield_pct",
    "home_appreciation_pct",
]


class _EconomySeries(SpecModel):
    """One currency's economic series (the fields :class:`Economy` and :class:`CurrencyEconomy` share)."""

    mode: Literal["fixed", "path", "stochastic"] | None = spec_field(
        None,
        description="'fixed' constants every year, 'path' per-year overrides, 'stochastic' seeded random draws.",
    )
    inflation_pct: Percent | None = spec_field(
        None, description="Annual inflation.", unit="percent", fraction_up_to=0.25
    )
    wage_growth_pct: Percent | None = spec_field(
        None, description="Annual wage growth.", unit="percent", fraction_up_to=0.25
    )
    equity_return_pct: Percent | None = spec_field(
        None, description="Annual equity return.", unit="percent", fraction_up_to=0.5
    )
    bond_return_pct: Percent | None = spec_field(
        None, description="Annual bond return.", unit="percent", fraction_up_to=0.25
    )
    cash_yield_pct: Percent | None = spec_field(
        None, description="Annual cash yield.", unit="percent", fraction_up_to=0.05
    )
    home_appreciation_pct: Percent | None = spec_field(
        None, description="Annual home appreciation.", unit="percent", fraction_up_to=0.5
    )
    paths: dict[EconomyRate, dict[int, float]] | None = spec_field(
        None,
        description="Path mode: per-rate, per-year percentages, e.g. {equity_return_pct: {2027: -10}}.",
    )
    stochastic: StochasticEconomy | None = spec_field(None, description="Stochastic-mode distribution overrides.")
    earlier_years: dict[Literal["inflation_pct", "wage_growth_pct"], dict[Year, float]] | None = spec_field(
        None,
        description="What prices and wages did in years before start_year, percent by year, e.g. {inflation_pct: {2027: "
        "2.9}}: for what is indexed from the last published year on (tax brackets, Social Security). A year without one "
        "takes the long-run assumption of what is indexed.",
    )

    _OMIT_WHEN_NONE = ("earlier_years",)


class CurrencyEconomy(_EconomySeries):
    """Overrides of another currency's economic series (config ``economy.currencies.<CODE>``): the
    inflation that grows a budget in that currency and the returns of its home market. Same fields as
    :class:`Economy`'s series; unset fields keep the config's (or the packaged defaults)."""

    CORE_CLASS = "config.economy.currencies"


class FxPair(SpecModel):
    """One exchange-rate series ``BASE/QUOTE`` (config ``economy.fx.pairs``): units of the quote currency per unit of
    the base (``USD/CAD: {rate: 1.37}``: one U.S. dollar buys 1.37 Canadian dollars). The inverse pair is derived
    as 1/rate, so list each pair once."""

    CORE_CLASS = "config.economy.fx.pairs"

    mode: Literal["fixed", "path", "realized", "stochastic"] | None = spec_field(
        None,
        description="'fixed' (the core default) every month at rate, 'path' listed years or months, 'realized' the "
        "packaged FX history, 'stochastic' a monthly random walk from rate.",
    )
    rate: Annotated[float, Field(gt=0)] = spec_field(
        description="Units of the quote currency per unit of the base (the fixed level, or where a path, history or "
        "walk starts).",
        unit="rate",
    )
    paths: dict[int | str, Annotated[float, Field(gt=0)]] | None = spec_field(
        None, description="Path mode: the level of listed years (2027) or months ('2027-03')."
    )
    volatility_pct: NonNegativePercent | None = spec_field(
        None, description="Stochastic mode: annual volatility of the log rate.", unit="percent", typical_above_one=True
    )
    equity_correlation: dict[str, Annotated[float, Field(ge=-1, le=1)]] | None = spec_field(
        None,
        description="Stochastic mode: the correlation of the rate's shock with each currency's equity shock "
        "(-1..1, unitless), by currency code.",
    )


class Fx(SpecModel):
    """Exchange rates between the model's currencies (config ``economy.fx``); unset fields keep the config's."""

    CORE_CLASS = "config.economy.fx"

    cost_pct: Annotated[float, Field(ge=0, lt=100)] | None = spec_field(
        None, description="The spread a currency conversion costs, percent of the amount converted.", unit="percent"
    )
    pairs: dict[str, FxPair] | None = spec_field(
        None, description="'BASE/QUOTE' -> its series, e.g. {USD/CAD: {rate: 1.37}}."
    )


class Economy(_EconomySeries):
    """Overrides of the packaged economy (config ``economy``); unset fields keep the defaults.

    Same shape as the config block, with ``_pct`` names for the rates. The top-level series are the reporting
    currency's; ``currencies`` overrides another currency's series and ``fx`` the exchange rates.
    """

    CORE_CLASS = "config.economy"

    currencies: dict[str, CurrencyEconomy] | None = spec_field(
        None,
        description="Another currency's series, by currency code (e.g. {CAD: {inflation_pct: 2}}): what a budget in "
        "that currency grows with and its home market returns.",
    )
    fx: Fx | None = spec_field(None, description="Exchange rates between the model's currencies.")

    _OMIT_WHEN_NONE = ("earlier_years", "currencies", "fx", "cost_tables_year")

    cost_tables_year: Year | None = spec_field(
        None,
        description="The year whose money the model's own cost tables are in: a child's cost bands, medical costs by age, "
        "long-term care, funerals, and the amounts of public coverage after the last published ones. They grow with the prices "
        "from then on (earlier_years, else the long-run assumption). Default: start_year.",
        unit="year",
        core="EconomyModel.cost_tables_year",
    )


# --- Timing -------------------------------------------------------------------------------------


class Relative(SpecModel):
    """A time relative to another event."""

    after: Identifier = spec_field(description="Id of the anchor event.")
    years: int = spec_field(0, description="Years after the anchor event (may be 0).", unit="years", ge=0, le=300)


class At(SpecModel):
    """When an event happens: exactly one of ``year``, ``age`` or ``relative``, plus an optional
    ``month``. With an explicit year and month, ``day`` orders events within the same stage.
    For example, ``at: {year: 2030, month: 7, day: 20}``.

    Shorthand: an integer is a year (``at: 2030``); ``"2030-07"`` is July 2030.

    Age timing resolves through ``Person.get_year_at_age`` (the engine's own age semantics), so
    the builder needs no age arithmetic of its own; see :mod:`life_model.spec.events`.
    """

    year: Year | None = spec_field(None, description="Calendar year.", unit="year")
    age: Age | None = spec_field(None, description="Age (whole years) of the event's person.", unit="age")
    person: Identifier | None = spec_field(
        None, description="Whose age 'age' refers to. Defaults to the event's person."
    )
    relative: Relative | None = spec_field(None, description="Relative to another event.")
    month: int | None = spec_field(
        None,
        description="Month (1-12) the event happens in, within the resolved year. Defaults to the first simulated "
        "month of that year (January), or for 'age' to the month the person reaches that age (their birth month). A "
        "public pension claim and 'die' without a month happen in the birth month however they are timed.",
        unit="month",
        core="LifeEvent.month",
        ge=1,
        le=12,
    )
    day: int | None = spec_field(
        None,
        description="Calendar day for ordering events within their stage. Requires an explicit year and month. "
        "An unspecified day sorts as day 1. A relative event in its anchor's year and month follows the anchor's day.",
        unit="day",
        core="LifeEvent.day",
        ge=1,
        le=31,
    )

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        if isinstance(data, bool):
            return data
        if isinstance(data, int):
            return {"year": data}
        if isinstance(data, str):
            parts = data.split("-")
            if len(parts) == 2 and all(p.isdigit() for p in parts):
                return {"year": int(parts[0]), "month": int(parts[1])}
            if data.isdigit():
                return {"year": int(data)}
        return data

    @model_validator(mode="after")
    def _exactly_one(self) -> "At":
        chosen = [name for name in ("year", "age", "relative") if getattr(self, name) is not None]
        if len(chosen) != 1:
            raise ValueError(f"'at' needs exactly one of year, age or relative (got {chosen or 'none'})")
        if self.person is not None and self.age is None:
            raise ValueError("'at.person' is only meaningful with 'at.age'")
        if self.day is not None:
            if self.year is None or self.month is None:
                raise ValueError("'at.day' requires an explicit calendar year and month")
            date(self.year, self.month, self.day)
        return self


# --- Spending, jobs ------------------------------------------------------------------------------


class SpendingCategory(SpecModel):
    """A categorized spending line: a yearly or monthly amount in the person's currency (start-year terms), grown
    every year, paid in the years ``start_year`` through ``end_year`` (a multi-year expense)."""

    amount_annual: NonNegativeMoney | None = spec_field(
        None, description="Amount per year (or amount_monthly).", unit="money/year", core="SpendingLine.amount"
    )
    amount_monthly: NonNegativeMoney | None = spec_field(
        None, description="Amount per month (or amount_annual).", unit="money/month", core="SpendingLine.amount"
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual growth; 'economy' follows inflation.",
        unit="percent",
        core="SpendingLine.growth_pct",
        fraction_up_to=0.25,
    )
    essential: bool = spec_field(
        True, description="Essential (vs discretionary) spending.", core="SpendingLine.essential"
    )
    start_year: Year | None = spec_field(
        None, description="First year paid (the start when unset).", unit="year", core="SpendingLine.start_year"
    )
    end_year: Year | None = spec_field(
        None, description="Last year paid (inclusive; open when unset).", unit="year", core="SpendingLine.end_year"
    )

    @model_validator(mode="after")
    def _one_amount(self) -> "SpendingCategory":
        if (self.amount_annual is None) == (self.amount_monthly is None):
            raise ValueError("a spending category needs exactly one of amount_annual or amount_monthly")
        if self.start_year is not None and self.end_year is not None and self.end_year < self.start_year:
            raise ValueError("end_year is before start_year")
        return self


class Spending(SpecModel):
    """A person's living spending: everything except housing, debts, taxes, insurance premiums, payroll
    deductions and the costs the model adds itself (children's cost bands and care, healthcare, events). It is
    per person and adds across the household (two spouses with 30,000 each spend 60,000 together)."""

    CORE_CLASS = "Spending"

    amount_annual: NonNegativeMoney = spec_field(
        description="Base living spending per year (this person's share of the household budget: the amounts of "
        "all people add up). Excludes modeled child costs (see Child).",
        unit="money/year",
        core="Spending.base",
    )
    growth_pct: GrowthPct = spec_field(
        0.0,
        description="Yearly increase; 'economy' follows inflation. The core default 0 means spending never "
        "rises (the validator warns).",
        unit="percent",
        core="Spending.yearly_increase",
        fraction_up_to=0.25,
    )
    categories: dict[str, SpendingCategory] | None = spec_field(
        None,
        description="Categorized spending lines on top of amount_annual (then the uncategorized remainder), "
        "each paid with the month's bills under its name.",
        core="Spending.categories",
    )
    schedule: list[tuple[AgeFloat, NonNegativePercent]] | None = spec_field(
        None,
        description="(age, percent of prior spending) steps: in the month the person reaches each age, the base "
        "and every category become that percent of what they were, e.g. a retirement spending smile [[75, 80], "
        "[85, 87.5]] (80% from 75, 70% of the original from 85). Ages already reached at the start count as "
        "applied.",
        core="Spending.schedule",
        fraction_up_to=2,
    )
    survivor_pct: Annotated[float, Field(ge=0, le=100)] = spec_field(
        0.0,
        description="Percent of this person's living budget that joins the surviving spouse's budget when this "
        "person dies (0 to 100; 0 passes nothing; nothing passes without a surviving spouse). What passes is the "
        "budget as it stands in the month of death (after growth, the schedule steps reached and change_spending "
        "events): that share of amount_annual joins the spouse's, and that share of each category not yet ended is "
        "copied to the spouse with its own period, growth, years and essential flag (added to a spouse's category "
        "of the same name and terms, else kept as '<name> (<deceased's name>)'). One-time expenses do not pass. "
        "The passed share then belongs to the spouse's budget: it grows at the spouse's growth_pct, and the "
        "spouse's schedule steps and change_spending events apply to it; the deceased's later schedule steps never "
        "apply and their later change_spending events are skipped. A budget in another currency than the spouse's "
        "is converted at the month's rate. Two spouses at 40 who spend the same: the survivor spends 70% of what "
        "the couple did.",
        unit="percent",
        core="Spending.survivor_pct",
        fraction_up_to=1,
    )


class W4Spec(SpecModel):
    """A Form W-4 (2020 or later): the inputs of IRS Pub. 15-T's percentage method."""

    CORE_CLASS = "W4"

    filing_status: Literal["single", "married_filing_jointly", "head_of_household"] | None = spec_field(
        None,
        description="Step 1(c) filing status (married filing separately checks 'single'); unset: the return's status.",
        core="W4.filing_status",
    )
    multiple_jobs: bool = spec_field(
        False,
        description="Step 2(c): the two-jobs checkbox (half the standard deduction and brackets).",
        core="W4.multiple_jobs",
    )
    dependents_annual: NonNegativeMoney = spec_field(
        0.0, description="Step 3: credits for dependents.", unit="money/year", core="W4.dependents_annual"
    )
    other_income_annual: NonNegativeMoney = spec_field(
        0.0, description="Step 4(a): other income.", unit="money/year", core="W4.other_income_annual"
    )
    deductions_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Step 4(b): deductions beyond the standard deduction.",
        unit="money/year",
        core="W4.deductions_annual",
    )
    extra_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="Step 4(c): extra withholding each (monthly) paycheck.",
        unit="money/month",
        core="W4.extra_monthly",
    )


class Withholding(SpecModel):
    """A paycheck withholding policy: a W-4, a percent of taxable wages, or a fixed monthly amount (exactly one)."""

    CORE_CLASS = "W4 | FlatWithholding"

    w4: W4Spec | None = spec_field(None, description="A Form W-4 (Pub. 15-T percentage method).")
    wages_pct: NonNegativePercent | None = spec_field(
        None,
        description="Federal withholding as a percent of each paycheck's taxable wages.",
        unit="percent",
        core="FlatWithholding.pct",
        typical_above_one=True,
    )
    amount_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="Federal withholding in dollars each month.",
        unit="money/month",
        core="FlatWithholding.amount_monthly",
    )

    @model_validator(mode="after")
    def _exactly_one(self) -> "Withholding":
        if sum(v is not None for v in (self.w4, self.wages_pct, self.amount_monthly)) != 1:
            raise ValueError("withholding: give exactly one of w4, wages_pct or amount_monthly")
        return self


class Payroll(SpecModel):
    """Pre-tax payroll deductions from the pay stub (see :mod:`life_model.countries.us.payroll_deductions`)."""

    CORE_CLASS = "PayrollDeductions"

    health_premium_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="Employee share of the health premium out of each paycheck (pre-tax §125: excluded from "
        "wages and FICA).",
        unit="money/month",
        core="PayrollDeductions.health_premium_monthly",
    )
    dental_vision_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="Dental and vision premiums out of each paycheck (pre-tax §125).",
        unit="money/month",
        core="PayrollDeductions.dental_vision_monthly",
    )
    fsa_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Health FSA election (pre-tax, up to the year's §125(i) limit; it pays medical bills the "
        "spending already carries, so take-home cash is unchanged).",
        unit="money/year",
        core="PayrollDeductions.fsa_annual",
    )
    dependent_care_fsa_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Dependent-care FSA election (W-2 box 10): excluded from wages and FICA up to the Form 2441 "
        "limit ($5,000; $7,500 from 2026), and it reduces the expenses the dependent care credit can use.",
        unit="money/year",
        core="PayrollDeductions.dependent_care_fsa_annual",
    )
    hsa_employee_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Employee HSA contributions through payroll (pre-tax §125, W-2 box 12 W) into the person's "
        "first HSA, within the HSA limit.",
        unit="money/year",
        core="PayrollDeductions.hsa_employee_annual",
    )
    hsa_employer_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Employer HSA contributions (never wages), paid a twelfth a month while the job pays. The "
        "preferred place for employer HSA money: leave the HSA account's employer_contribution_annual unset (both "
        "set is a validation error).",
        unit="money/year",
        core="PayrollDeductions.hsa_employer_annual",
    )
    commuter_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="Transit / parking through payroll, excluded from wages and FICA up to the year's §132(f) "
        "monthly limit.",
        unit="money/month",
        core="PayrollDeductions.commuter_monthly",
    )
    withholding: Literal["w4_default"] | Withholding | None = spec_field(
        None,
        description="Tax withholding: 'w4_default' (a W-4 with no entries), or {w4: {...}} / {wages_pct} / "
        "{amount_monthly}. Federal (Pub. 15-T; bonuses and RSU vests as supplemental wages), Social Security, "
        "Medicare and state tax are withheld from each paycheck, and the household's balance due or refund is "
        "settled in April of the next year. Unset: no withholding, the year's taxes paid as a December lump.",
        core="PayrollDeductions.withholding",
    )


class StockGrant(SpecModel):
    """An existing (already granted, partly unvested) equity grant. Vests before the start are
    taken as done (a vest happens in January; a run starting later in the year has had that year's)."""

    CORE_CLASS = "StockGrant"

    grant_year: Year = spec_field(description="Year granted.", unit="year", core="StockGrant.grant_year")
    value: NonNegativeMoney = spec_field(
        description="Grant value at grant (the award's value, in the job's currency).",
        unit="money",
        core="StockGrant.value_at_grant",
    )
    vesting_schedule_pct: list[NonNegativePercent] = spec_field(
        description="Percent vesting 1, 2, ... years after the grant year (must sum to 100).",
        unit="percent",
        core="StockGrant.schedule",
    )
    unvested_value: NonNegativeMoney | None = spec_field(
        None,
        description="Current market value of the still-unvested shares, from the equity statement (revalues the "
        "grant); unset keeps it at its grant value.",
        unit="money",
        core="StockGrant.unvested_value",
    )

    @field_validator("vesting_schedule_pct")
    @classmethod
    def _sums_to_100(cls, value: list[float]) -> list[float]:
        if not value or abs(sum(value) - 100.0) > 1e-4:
            raise ValueError(f"vesting schedule must sum to 100 percent, got {sum(value) if value else 0}")
        return value


class StockOption(SpecModel):
    """A stock option exercised in a planned year: an NSO's spread is wages, withheld on when the job has
    ``payroll.withholding``; an ISO exercised and held puts its spread into AMT (Form 6251 line 2i), and the minimum tax
    credit follows in later years. Nothing is withheld on an ISO."""

    CORE_CLASS = "StockOption"

    kind: Literal["iso", "nso"] = spec_field(description="Incentive (ISO) or nonqualified (NSO) option.")
    exercise_year: Year = spec_field(description="Year the option is exercised.", unit="year")
    exercise_cost: NonNegativeMoney = spec_field(
        description="Strike price times shares (cash paid at exercise).", unit="money", core="StockOption.exercise_cost"
    )
    value: NonNegativeMoney = spec_field(
        description="Market value of the shares at the start year; revalued by the plan's stock growth to the "
        "exercise year (set growth_pct 0 to exercise at exactly this value).",
        unit="money",
        core="StockOption.value",
    )
    sell_at_exercise: bool = spec_field(
        False,
        description="Cashless same-day sale (for an ISO a disqualifying disposition: ordinary income, no AMT). "
        "Otherwise the shares, less those sold for an NSO's withholding, are held in the person's first brokerage "
        "account.",
        core="StockOption.sell_at_exercise",
    )


class StockPlan(SpecModel):
    """RSU compensation attached to a job."""

    CORE_CLASS = "StockPlan"

    signon_value: NonNegativeMoney = spec_field(
        0.0, description="Sign-on grant issued in the plan's first year.", unit="money", core="StockPlan.signon_value"
    )
    refresher_value: NonNegativeMoney = spec_field(
        0.0, description="Each annual refresher grant.", unit="money", core="StockPlan.refresher_value"
    )
    refresher_start_year: int = spec_field(
        1,
        description="Years after the plan starts before the first refresher.",
        unit="years",
        core="StockPlan.refresher_start_year",
        ge=0,
        le=MAX_YEARS,
    )
    refresher_growth_pct: Percent = spec_field(
        0.0,
        description="Yearly growth of the refresher value.",
        unit="percent",
        core="StockPlan.refresher_growth_percent",
        fraction_up_to=0.25,
    )
    vesting_schedule_pct: list[NonNegativePercent] | None = spec_field(
        None,
        description="Percent of each refresher grant vesting 1, 2, ... years after grant (must sum to 100). "
        "Defaults to the configured preset.",
        unit="percent",
        core="StockPlan.schedule",
    )
    signon_vesting_schedule_pct: list[NonNegativePercent] | None = spec_field(
        None,
        description="Vesting schedule of the sign-on grant (defaults to vesting_schedule_pct).",
        unit="percent",
        core="StockPlan.signon_schedule",
    )
    disposition: Literal["sell", "hold"] = spec_field(
        "sell",
        description="Sell vested shares, or hold them in the first brokerage account.",
        core="StockPlan.disposition",
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Company stock growth; 'economy' follows the equity return.",
        unit="percent",
        core="StockPlan.growth_rate",
        fraction_up_to=0.25,
    )
    existing_grants: list[StockGrant] | None = spec_field(
        None,
        description="Grants made before the start year with unvested shares (their real grant years).",
        core="StockPlan.existing_grants",
    )
    options: list[StockOption] = spec_field(
        default_factory=list, description="Stock options (ISO / NSO) to exercise.", core="StockPlan.options"
    )

    @field_validator("vesting_schedule_pct", "signon_vesting_schedule_pct")
    @classmethod
    def _sums_to_100(cls, value: list[float] | None) -> list[float] | None:
        if value is not None and (not value or abs(sum(value) - 100.0) > 1e-4):
            raise ValueError(f"vesting schedule must sum to 100 percent, got {sum(value) if value else 0}")
        return value


class EmployeeStockPurchasePlan(SpecModel):
    """An employee stock purchase plan (ESPP) of a job: pay withheld after tax buys the employer's stock at a discount,
    within the $25,000-a-year limit of IRC §423(b)(8). The discount is W-2 income (not FICA). The stock grows as
    ``stock_plan.growth_pct`` says (the economy's equity return without a stock plan)."""

    CORE_CLASS = "ESPP"
    _OMIT_WHEN_NONE = ("set_aside", "offering_price_pct", "bought_this_year")

    contribution_pct: Annotated[Percent, Field(gt=0)] = spec_field(
        description="Contribution, percent of gross pay (after tax).",
        unit="percent",
        core="ESPP.contribution_pct",
        le=100,
        typical_above_one=True,
    )
    discount_pct: NonNegativePercent = spec_field(
        15.0,
        description="Purchase discount (at most 15, IRC §423(b)(6)).",
        unit="percent",
        core="ESPP.discount_pct",
        le=15,
        typical_above_one=True,
    )
    purchase_months: list[Annotated[int, Field(ge=1, le=12)]] = spec_field(
        default_factory=lambda: [6, 12], description="Months the plan buys in.", core="ESPP.purchase_months"
    )
    lookback: bool = spec_field(
        False,
        description="The price uses the lower of the offering-start and purchase prices.",
        core="ESPP.lookback",
    )
    disposition: Literal["sell", "hold"] = spec_field(
        "sell",
        description="Sell the shares at purchase, or hold them in the first brokerage account.",
        core="ESPP.disposition",
    )
    set_aside: NonNegativeMoney | None = spec_field(
        None,
        description="Pay set aside since the last purchase, for the next one.",
        unit="money",
        core="ESPP.set_aside",
    )
    offering_price_pct: NonNegativePercent | None = spec_field(
        None,
        description="The stock's price when the offering under way began, percent of its price at the start, for an offering that "
        "began before it (lookback, and the $25,000 limit, go by that price). Default: the offering begins with the start.",
        unit="percent",
        core="ESPP.offering_price_pct",
        typical_above_one=True,
    )
    bought_this_year: NonNegativeMoney | None = spec_field(
        None,
        description="Stock bought in the start's calendar year before it, at the price its offering began with: the $25,000 "
        "limit counts it.",
        unit="money",
        core="ESPP.bought_this_year",
    )


@situs_fields("job")
class Job(SpecModel):
    """A W-2 job: base salary, raises and bonus. A 401k is a separate ``kind: 401k`` account."""

    CORE_CLASS = "Job + Salary"
    _OMIT_WHEN_NONE = (
        "espp",
        "remote_from",
        "detached",
        "covered_by_agreement",
        "years_of_service",
        "last_year_payroll_wages",
    )

    id: Identifier | None = _id_field("job")
    company: str = spec_field(
        description="Employer name. A person's jobs with the same name in the same country are one employer: payroll "
        "maximums, such as the Social Security wage base, count their pay together.",
        core="Job.company",
    )
    role: str = spec_field("Employee", description="Job title.", core="Job.role")
    salary_annual: NonNegativeMoney = spec_field(description="Base salary.", unit="money/year", core="Salary.base")
    raise_pct: GrowthPct = spec_field(
        0.0,
        description="Yearly raise; 'economy' follows wage growth. The core default 0 means the salary never "
        "rises (the validator warns).",
        unit="percent",
        core="Salary.yearly_increase",
        fraction_up_to=0.25,
    )
    bonus_pct: NonNegativePercent = spec_field(
        0.0,
        description="Yearly bonus as a percent of base salary.",
        unit="percent",
        core="Salary.yearly_bonus",
        typical_above_one=True,
    )
    stock_plan: StockPlan | None = spec_field(None, description="RSU plan attached to this job.")
    years_of_service: Annotated[int, Field(ge=0, le=MAX_YEARS)] | None = spec_field(
        None,
        description="Calendar years the person has been paid by this job before the start, for the vesting of the employer's "
        "money (match_vesting_years); a first year with a year_to_date counts. Default: none.",
        unit="years",
        core="Job.years_of_service",
    )
    last_year_payroll_wages: NonNegativeMoney | None = spec_field(
        None,
        description="The payroll wages this employer paid the person last year (in the U.S. box 5 of the W-2), by which somebody "
        "of 50 or more can have to make their catch-up contributions as Roth ones. Unset: not known, and they need not.",
        unit="money",
        core="Job.payroll_wages_in",
    )
    espp: EmployeeStockPurchasePlan | None = spec_field(
        None, description="Employee stock purchase plan of this job.", core="StockPlan.espp"
    )
    start_year: Year | YearMonth | None = spec_field(
        None,
        description="First year (or YYYY-MM month) the job pays; unset: from the start.",
        unit="year",
        core="Job.start_year",
    )
    end_year: Year | YearMonth | None = spec_field(
        None,
        description="Last year (its December, or the YYYY-MM month) the job pays; then the job ends (no more pay, "
        "match or vests; unvested match is forfeited).",
        unit="year",
        core="Job.end_year",
    )
    bonus_fixed_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Fixed yearly bonus in the job's currency (added to any bonus_pct target).",
        unit="money/year",
        core="Bonus.fixed_annual",
    )
    bonus_range_pct: tuple[NonNegativePercent, NonNegativePercent] | None = spec_field(
        None,
        description="Payout range of the bonus as percents of target, e.g. [50, 150]: each year's multiplier is "
        "drawn between them (seeded).",
        unit="percent",
        core="Bonus.range_pct",
        fraction_up_to=2,
    )
    signon_bonus: NonNegativeMoney = spec_field(
        0.0, description="One-time sign-on bonus with the first paycheck.", unit="money", core="Bonus.signon"
    )
    raises: list[tuple[int, float]] | None = spec_field(
        None,
        description="(year, raise percent) pairs: the raise taking effect in each listed year (raise_pct applies to "
        "the others).",
        core="Salary.raises",
        fraction_up_to=0.5,
    )
    payroll: Payroll | None = spec_field(None, description="Pre-tax payroll deductions.", core="Job.payroll")
    remote_from: list[str] | None = spec_field(
        None,
        description="Countries (ISO 3166-1 alpha-2) the job can be worked from remotely: a move to one keeps the job, "
        "a move to any other country ends it. Its pay is converted into the bank's currency. The work is done where "
        "the person lives when that is one of them, else in the job's country.",
        core="Job.remote_from",
    )
    detached: bool | None = spec_field(
        None,
        description="The employer sent the person to work in another country for a while (a detached worker): a "
        "totalization agreement keeps the employer's country's social security for its period.",
        core="Job.detached",
    )
    covered_by_agreement: list[str] | None = spec_field(
        None,
        description="Countries (ISO 3166-1 alpha-2) whose social security covers this job because the employer agreed "
        "to it with them, though the job is in another country. For the U.S.: a foreign affiliate of an American "
        "employer with a section 3121(l) agreement, whose U.S. citizens and residents pay FICA.",
        core="Job.covered_by_agreement",
    )


# --- Accounts ------------------------------------------------------------------------------------

#: An asset class in a named country's market: "equity:US", "bond:CA".
MarketAssetClass = Annotated[str, Field(pattern=r"^(equity|bond|cash):[A-Z]{2}$")]
#: An asset class: "equity", "bond" or "cash" in the home market of the account's currency, or
#: "<class>:<country>" for that class in a country's market.
AssetClass = Literal["equity", "bond", "cash"] | MarketAssetClass

_MARKET_DESC = (
    "A class alone is in the home market of the account's currency; '<class>:<country>' (equity:US, bond:CA) is "
    "that country's market, which earns its currency's economy return plus the month's exchange-rate move."
)
_ALLOCATION_DESC = (
    "Asset allocation in percent by asset class (equity, bond, cash; sums to 100), e.g. {equity: 70, bond: 30}: "
    "the account grows at the blend of the economy's returns, rebalanced yearly. A numeric growth_pct overrides it. "
    + _MARKET_DESC
)
_BROKERAGE_ALLOCATION_DESC = (
    _ALLOCATION_DESC + " In a brokerage account the yearly rebalancing shows no taxable gain: the account is taxed as "
    "one balanced fund, whose capital gain distributions are left out. For separate funds, enter one account per fund, "
    "each at 100% of its asset class (e.g. {bond: 100}): each fund's gains are then taxed from its own lots when it is "
    "sold, and nothing rebalances between the accounts."
)
_EXPENSE_DESC = "Fund expense ratio (percent a year), netted out of the return."


class MatchTier(SpecModel):
    """One tier of an employer match: ``match_pct`` of deferrals on the next ``up_to_pay_pct`` of pay."""

    match_pct: NonNegativePercent = spec_field(
        description="Employer dollars per 100 deferred.", unit="percent", fraction_up_to=2
    )
    up_to_pay_pct: NonNegativePercent = spec_field(
        description="Width of the tier, percent of pay.", unit="percent", fraction_up_to=0.25
    )


@situs_fields("account", foreign_currency_ok=True)
class BankAccount(SpecModel):
    """A checking or savings account. Income is deposited into the person's primary bank account."""

    CORE_CLASS = "BankAccount"

    kind: Literal["bank"]
    id: Identifier | None = _id_field("account")
    company: str = spec_field("Bank", description="Bank name.", core="BankAccount.company")
    type: str = spec_field(
        "Checking", description="Account type label (Checking, Savings, ...).", core="BankAccount.type"
    )
    balance: NonNegativeMoney = spec_field(
        0.0, description="Balance at the as-of date.", unit="money", core="BankAccount.balance"
    )
    interest_pct: Annotated[float, Field(ge=0, le=1000)] | Literal["economy"] = spec_field(
        "economy",
        description="Annual interest rate (APR, compounded per 'compounding'); 'economy' (the core default) "
        "earns the economy's cash yield in the account's currency, an effective annual rate (APY). Enter 0 for a "
        "checking account that pays nothing. Interest is taxed as ordinary income.",
        unit="percent",
        core="BankAccount.interest_rate",
    )
    primary: bool = spec_field(
        False,
        description="Receives income and pays bills first. Exactly one per person when they have several "
        "bank accounts; otherwise the first in canonical order is primary.",
    )
    compounding: Literal["monthly", "annual"] | None = spec_field(
        None,
        description="How a stated interest_pct compounds: 'monthly' (an APR) or 'annual' (enter an APY). Defaults to "
        "the configured convention. The economy's yield does not use it.",
        core="BankAccount.compounding",
    )
    reserve: bool = spec_field(
        False,
        description="An emergency reserve: income is not deposited here and the waterfall draws it only after every "
        "other source.",
        core="BankAccount.reserve",
    )
    joint: bool = spec_field(
        False,
        description="Owned jointly with this person's spouse (a marriage in relationships in effect at the start). "
        "List the account once, under either spouse. Either spouse's income can be paid in: the spouse's lands "
        "here when they have no bank account of their own, or always when this account is primary (primary for "
        "both). Either spouse can pay from it (a spouse needs no bank account of their own; a couple who pay "
        "separately share what cannot cover both by what each still needs), its interest is split "
        "half and half between their returns (it matters filing separately), and it passes to the survivor at a "
        "death, outside the estate.",
        core="BankAccount.joint_owner",
    )


@situs_fields("account")
class CashReserveAccount(SpecModel):
    """Cash already earmarked at the start, held outside the payment waterfall until release."""

    CORE_CLASS = "CashReserve"

    kind: Literal["cash_reserve"]
    id: Identifier | None = _id_field("account")
    name: str = spec_field("Earmarked cash", description="Label used on the ledger.")
    balance: NonNegativeMoney = spec_field(
        description="Starting earmarked balance.", unit="money", gt=0, allow_inf_nan=False
    )
    release_on: date = spec_field(description="Calendar date when the balance becomes available.")
    interest_pct: NonNegativePercent = spec_field(
        0.0,
        description=(
            "Annual interest rate accrued using actual days/365 (compounded at calendar month ends and "
            "booked through release_on); taxed as ordinary interest."
        ),
        unit="percent",
        allow_inf_nan=False,
    )


@situs_fields("holding", foreign_currency_ok=True)
class FixedIncomeAccount(SpecModel):
    """A CD, Treasury, I bond or bond fund holding (see :mod:`life_model.account.fixed_income`).

    A bank account named "Bonds" is spent like checking; this keeps the instrument's own rules: a CD's
    interest and early-withdrawal penalty, a Treasury's state-exempt coupon and maturity, an I bond's
    composite rate, lock and tax deferral, a bond fund's distributions and average-cost basis.
    """

    CORE_CLASS = "FixedIncomeHolding"

    kind: Literal["fixed_income"]
    id: Identifier | None = _id_field("account")
    instrument: Literal["cd", "treasury", "i_bond", "bond_fund"] = spec_field(
        description="Instrument type.", core="FixedIncomeHolding.kind"
    )
    name: str | None = spec_field(None, description="Issuer or fund name.", core="FixedIncomeHolding.name")
    face: NonNegativeMoney = spec_field(
        description="Current value on the statement (a Treasury's face). An I bond's value with all its interest: "
        "TreasuryDirect shows a bond less than five years old without the last three months of interest, so add them.",
        unit="money",
        core="FixedIncomeHolding.face",
    )
    rate_pct: Percent = spec_field(
        description="A CD's APR, a Treasury's coupon, an I bond's fixed rate, or a fund's distribution yield.",
        unit="percent",
        core="FixedIncomeHolding.rate_pct",
        fraction_up_to=0.099,
    )
    maturity: YearMonth | None = spec_field(
        None,
        description="Maturity month (unset: never; an I bond's is 30 years).",
        unit="YYYY-MM",
        core="FixedIncomeHolding.maturity",
    )
    purchased: YearMonth | None = spec_field(
        None,
        description="Purchase / issue month (an I bond's lock, penalty and rate resets; a fund's holding period). "
        "Defaults to the first simulated month.",
        unit="YYYY-MM",
        core="FixedIncomeHolding.purchased",
    )
    state_tax_exempt: bool | None = spec_field(
        None,
        description="Interest exempt from state tax (default: true for Treasuries and I bonds).",
        core="FixedIncomeHolding.state_tax_exempt",
    )
    tax_exempt: bool = spec_field(
        False, description="Interest exempt from federal tax (a municipal fund).", core="FixedIncomeHolding.tax_exempt"
    )
    early_withdrawal_penalty_months: int = spec_field(
        0,
        description="CD penalty in months of interest.",
        ge=0,
        le=MAX_MONTHS,
        core="FixedIncomeHolding.early_withdrawal_penalty_months",
    )
    reserve: bool = spec_field(
        True,
        description="Not drawn by the waterfall unless all else is exhausted (false: drawn right after the bank).",
        core="FixedIncomeHolding.reserve",
    )
    accrued_interest: NonNegativeMoney = spec_field(
        0.0,
        description="An I bond's interest included in face (taxed at redemption; cashing the bond within five "
        "years forfeits the last three months of it). A CD's interest earned before the "
        "start that face (the statement's principal) leaves out, e.g. from the purchase month to the start: added "
        "to the value and taxed when paid (at maturity).",
        unit="money",
        core="FixedIncomeHolding.accrued_interest",
    )
    cost_basis: NonNegativeMoney | None = spec_field(
        None,
        description="A bond fund's cost basis (defaults to face). It moves to the fund's value at the owner's death.",
        unit="money",
        core="FixedIncomeHolding.cost_basis",
    )


class TaxLot(SpecModel):
    """One brokerage tax lot."""

    value: NonNegativeMoney = spec_field(description="Market value at the as-of date.", unit="money")
    cost_basis: NonNegativeMoney = spec_field(description="Cost basis.", unit="money")
    acquired_year: Year | None = spec_field(
        None, description="Year acquired (long-term once held a year). Defaults to the start year.", unit="year"
    )
    acquired_month: Annotated[int, Field(ge=1, le=12)] | None = spec_field(
        None,
        description="Month acquired (defaults to January of an earlier year, else the first simulated month). Lots "
        "are sold in order of year and month, so give the month of lots bought in one year.",
    )


@situs_fields("account", foreign_currency_ok=True)
class BrokerageAccount(SpecModel):
    """A taxable brokerage account.

    Enter either ``balance`` (one lot with no embedded gain) or ``lots`` (the statement's tax lots with
    their basis and acquisition dates, ``BrokerageAccount(lots=)``).
    """

    CORE_CLASS = "BrokerageAccount"
    _OMIT_WHEN_NONE = ("security", "community_property")

    kind: Literal["brokerage"]
    id: Identifier | None = _id_field("account")
    company: str = spec_field("Brokerage", description="Brokerage name.", core="BrokerageAccount.company")
    balance: NonNegativeMoney | None = spec_field(
        None,
        description="Balance, seeded as one lot with basis equal to the balance (no embedded gain). Mutually "
        "exclusive with lots.",
        unit="money",
        core="BrokerageAccount.balance",
    )
    lots: list[TaxLot] | None = spec_field(
        None,
        description="Opening tax lots (value, cost basis, acquired year and month), in any order: a sale takes the "
        "earliest acquired first (first in, first out), and lots of one month in the order listed.",
        core="BrokerageAccount.lots",
    )
    security: str | None = spec_field(
        None,
        description="The security the account holds (a fund's ticker), carried by its lots: a tax system that pools "
        "identical property (Canada's adjusted cost base) pools the person's accounts that name the same security. "
        "Unset: the account is its own fund.",
        core="BrokerageAccount.security",
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Total annual return; 'economy' follows the equity return (and varies under stochastic runs).",
        unit="percent",
        core="BrokerageAccount.growth_pct",
        fraction_up_to=0.25,
    )
    dividend_yield_pct: NonNegativePercent | None = spec_field(
        None,
        description="Qualified-dividend yield carved out of the total return (the rest is untaxed price growth). "
        "Unset: the configured accounts.brokerage.dividend_yield, which is 0 in the packaged defaults (pure price "
        "appreciation, no dividends); enter the fund's yield from the statement.",
        unit="percent",
        core="BrokerageAccount.dividend_yield_pct",
        fraction_up_to=0.05,
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_BROKERAGE_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )
    reinvest_dividends: bool = spec_field(
        True, description="False pays dividends to the bank instead.", core="BrokerageAccount.reinvest_dividends"
    )
    joint: bool = spec_field(
        False,
        description="Owned jointly with this person's spouse (a marriage in relationships in effect at the start); "
        "list it once, under either spouse. The household's waterfall sells it; a couple who pay separately can both "
        "sell it, each after the accounts titled to them, and share what it cannot cover for both by what each still "
        "needs. Dividends and realized gains are split half and half between the spouses' returns, and at a death it "
        "passes to the survivor outside the estate with the decedent's half of the basis moved to its value, or all of it when it is community_property. "
        "An account that is not joint is taken as its owner's separate property, in every state.",
        core="BrokerageAccount.joint_owner",
    )
    community_property: bool | None = spec_field(
        None,
        description="Whether a joint account is community property: the whole basis moves to its value at the first "
        "death, not half. Unset: true when the couple lived in Arizona, California, Idaho, Louisiana, Nevada, New "
        "Mexico, Texas, Washington or Wisconsin at the start (or when the account was opened); a later move does not "
        "change it. Set false for property owned before the marriage, inherited or brought from another state; true "
        "for a couple who chose it where the law lets them (Alaska, Florida, Kentucky, South Dakota, Tennessee), or "
        "whose state is DEFAULT.",
        core="BrokerageAccount.community_property",
    )

    @model_validator(mode="after")
    def _balance_or_lots(self) -> "BrokerageAccount":
        if self.balance is not None and self.lots is not None:
            raise ValueError("give either 'balance' or 'lots', not both")
        if self.community_property and not self.joint:
            raise ValueError("community_property: true is for an account that both spouses own: set joint: true")
        return self


@situs_fields("plan")
class Job401k(SpecModel):
    """A 401(k) at one of the person's jobs (pre-tax and Roth buckets)."""

    CORE_CLASS = "Job401kAccount"
    _OMIT_WHEN_NONE = ("unvested_match",)

    kind: Literal["401k"]
    id: Identifier | None = _id_field("account")
    job: Identifier | None = spec_field(
        None,
        description="Id of the person's job offering the plan. Unset: a standalone (old-employer) plan, which grows, "
        "pays RMDs and is drawn by the waterfall but takes no contributions.",
        core="Job401kAccount.job",
    )
    pretax_balance: NonNegativeMoney = spec_field(
        0.0, description="Pre-tax balance.", unit="money", core="Job401kAccount.pretax_balance"
    )
    roth_balance: NonNegativeMoney = spec_field(
        0.0, description="Roth balance.", unit="money", core="Job401kAccount.roth_balance"
    )
    pretax_contrib_pct: NonNegativePercent = spec_field(
        0.0,
        description="Pre-tax deferral, percent of plan pay (base salary, plus the bonus with bonus_is_plan_pay).",
        unit="percent",
        core="Job401kAccount.pretax_contrib_pct",
        typical_above_one=True,
    )
    roth_contrib_pct: NonNegativePercent = spec_field(
        0.0,
        description="Roth deferral, percent of plan pay (base salary, plus the bonus with bonus_is_plan_pay).",
        unit="percent",
        core="Job401kAccount.roth_contrib_pct",
        typical_above_one=True,
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the equity return.",
        unit="percent",
        core="Job401kAccount.growth_pct",
        fraction_up_to=0.25,
    )
    match_tiers: list[MatchTier] | None = spec_field(
        None,
        description="The employer match as the plan states it, tier by tier over the deferral rate: "
        "[{match_pct: 100, up_to_pay_pct: 3}, {match_pct: 50, up_to_pay_pct: 2}] is 100% of the first 3% of pay "
        "deferred plus 50% of the next 2%.",
        core="Job401kAccount.match_tiers",
    )
    bonus_is_plan_pay: bool = spec_field(
        False,
        description="The plan's compensation (plan pay) includes the bonus. A plan document defines compensation "
        "once, for both the deferral election and the match: true withholds the deferral percentages from the "
        "bonus too and applies the match tiers to salary + bonus; false (default) applies both to base salary "
        "only. Check the plan's definition of compensation (many include bonuses).",
        core="Job401kAccount.bonus_is_plan_pay",
    )
    match_vesting_years: int = spec_field(
        0,
        description="Cliff vesting of employer money (0 = immediately vested); unvested match is forfeited if "
        "the job ends first.",
        unit="years",
        core="Job401kAccount.match_vesting_years",
        ge=0,
        le=MAX_YEARS,
    )
    unvested_match: NonNegativeMoney | None = spec_field(
        None,
        description="The part of pretax_balance that is employer money not vested yet (the statement's vested balance leaves it "
        "out).",
        unit="money",
        core="EmployerMatch.unvested",
    )
    after_tax_balance: NonNegativeMoney | None = spec_field(
        None,
        description="After-tax (non-Roth) bucket: contributions plus their earnings (pre-tax money).",
        unit="money",
        core="Job401kAccount.after_tax_balance",
    )
    after_tax_basis: NonNegativeMoney | None = spec_field(
        None,
        description="After-tax contributions in after_tax_balance (defaults to all of it; more than it after a loss).",
        unit="money",
        core="Job401kAccount.after_tax_basis",
    )
    after_tax_contrib_pct: NonNegativePercent = spec_field(
        0.0,
        description="After-tax (non-Roth) contributions, percent of plan pay (outside 402(g); inside 415(c), after "
        "the deferrals and the match).",
        unit="percent",
        core="Job401kAccount.after_tax_contrib_pct",
        typical_above_one=True,
    )
    in_plan_roth_conversion: bool = spec_field(
        False,
        description="Convert each after-tax contribution to Roth as it is made (the mega backdoor).",
        core="Job401kAccount.in_plan_roth_conversion",
    )
    roth_basis: NonNegativeMoney | None = spec_field(
        None,
        description="Roth contributions in roth_balance: a Roth distribution before 59.5 is taxed and penalized on "
        "its earnings share. After a loss it can be more than roth_balance. Unset treats the whole Roth balance as basis.",
        unit="money",
        core="Job401kAccount.roth_basis",
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )


@situs_fields("account")
class TraditionalIRA(SpecModel):
    """A traditional IRA (pre-tax; RMDs apply)."""

    CORE_CLASS = "TraditionalIRA"

    kind: Literal["traditional_ira"]
    id: Identifier | None = _id_field("account")
    balance: NonNegativeMoney = spec_field(0.0, description="Balance.", unit="money", core="TraditionalIRA.balance")
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the equity return.",
        unit="percent",
        core="TraditionalIRA.growth_rate",
        fraction_up_to=0.25,
    )
    contribution_limit_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Override of the annual contribution limit (shared across IRAs).",
        unit="money/year",
        core="TraditionalIRA.contribution_limit",
    )
    nondeductible_basis: NonNegativeMoney | None = spec_field(
        None,
        description="Form 8606 basis (line 14 of the last filed 8606): distributions and conversions recover it pro "
        "rata across the person's traditional IRAs. After a loss it can be more than the balance.",
        unit="money",
        core="TraditionalIRA.nondeductible_basis",
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )


class RothConversionLot(SpecModel):
    """What is left in a Roth IRA of the money converted in one year."""

    CORE_CLASS = "ConversionLot"

    year: Year = spec_field(description="The year of the conversion.", unit="year", core="ConversionLot.year")
    amount: NonNegativeMoney = spec_field(
        description="What is left of it in the account.", unit="money", core="ConversionLot.amount"
    )
    taxable: NonNegativeMoney | None = spec_field(
        None,
        description="The part of amount that was taxed when it was converted (Form 8606 line 18). Unset: all of it.",
        unit="money",
        core="ConversionLot.taxable",
    )

    _OMIT_WHEN_NONE = ("taxable",)

    @model_validator(mode="after")
    def _part(self) -> "RothConversionLot":
        if self.taxable is not None and self.taxable > self.amount + 0.005:
            raise ValueError("taxable is a part of amount")
        return self


@situs_fields("account")
class RothIRA(SpecModel):
    """A Roth IRA. Withdrawals follow the Roth ordering: contributions, then conversions, then earnings."""

    CORE_CLASS = "RothIRA"
    _OMIT_WHEN_NONE = ("recent_conversions",)

    kind: Literal["roth_ira"]
    id: Identifier | None = _id_field("account")
    balance: NonNegativeMoney = spec_field(0.0, description="Balance.", unit="money", core="RothIRA.balance")
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the equity return.",
        unit="percent",
        core="RothIRA.growth_rate",
        fraction_up_to=0.25,
    )
    contribution_limit_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Override of the annual contribution limit (shared across IRAs).",
        unit="money/year",
        core="RothIRA.contribution_limit",
    )
    contribution_basis: NonNegativeMoney | None = spec_field(
        None,
        description="Regular contributions not yet withdrawn (withdrawable tax- and penalty-free any time). After a loss "
        "they can be more than the balance: enter them as they are. Unset: the whole balance less conversion_basis (no "
        "earnings).",
        unit="money",
        core="RothIRA.contribution_basis",
    )
    conversion_basis: NonNegativeMoney | None = spec_field(
        None,
        description="Converted amounts not yet withdrawn (assumed more than five years old, so tax- and penalty-free, but for "
        "recent_conversions). After a loss they can be more than the balance.",
        unit="money",
        core="RothIRA.conversion_basis",
    )
    recent_conversions: list[RothConversionLot] | None = spec_field(
        None,
        description="The part of conversion_basis converted in the last five years, by year: before 59.5 the taxable part of "
        "one that comes out within five years carries the 10% additional tax, e.g. [{year: 2024, amount: 20000}].",
        core="RothIRA.recent_conversions",
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )


@situs_fields("account")
class HealthSavingsAccount(SpecModel):
    """A health savings account."""

    CORE_CLASS = "HealthSavingsAccount"
    _OMIT_WHEN_NONE = ("hdhp_start", "hdhp_end")

    kind: Literal["hsa"]
    id: Identifier | None = _id_field("account")
    coverage: Literal["individual", "family"] = spec_field(
        "individual",
        description="HDHP coverage tier (sets the limit). The limit is one for all of a person's HSAs, and spouses of whom "
        "either has family coverage share one family limit: half each, or what the other does not plan to use.",
        core="HealthSavingsAccount.hsa_type",
    )
    balance: NonNegativeMoney = spec_field(
        0.0, description="Balance.", unit="money", core="HealthSavingsAccount.balance"
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the equity return.",
        unit="percent",
        core="HealthSavingsAccount.growth_rate",
        fraction_up_to=0.25,
    )
    employer_contribution_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Employer contribution per year, deposited at each year start while the person has an active "
        "job. Prefer the job's payroll.hsa_employer_annual (paid per paycheck, as on the pay stub) and leave this "
        "unset: unset adds only the configured accounts.hsa.default_employer_contribution, which is 0 in the "
        "packaged defaults, so nothing is counted twice. Giving both is a validation error (hsa_employer_twice).",
        unit="money/year",
        core="HealthSavingsAccount.employer_contribution",
    )
    contribution_limit_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Override of this account's annual contribution limit, whatever the person's other HSAs and their "
        "spouse's take.",
        unit="money/year",
        core="HealthSavingsAccount.contribution_limit",
    )
    hdhp_start: YearMonth | None = spec_field(
        None,
        description="First month of HDHP coverage (YYYY-MM). The year's limit and catch-up are a twelfth for each "
        "month covered (the last-month rule is not modelled). Unset: covered from before the run.",
        unit="YYYY-MM",
        core="HealthSavingsAccount.hdhp_start",
    )
    hdhp_end: YearMonth | None = spec_field(
        None,
        description="Last month of HDHP coverage, inclusive (YYYY-MM). Unset: covered from then on.",
        unit="YYYY-MM",
        core="HealthSavingsAccount.hdhp_end",
    )
    basis: NonNegativeMoney | None = spec_field(
        None,
        description="Contribution basis (informational: HSA distributions are tax-free for medical costs). After a loss it "
        "can be more than the balance.",
        unit="money",
        core="HealthSavingsAccount.basis",
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )


@situs_fields("plan")
class Plan529(SpecModel):
    """A 529 education savings plan."""

    CORE_CLASS = "Plan529"

    kind: Literal["529"]
    id: Identifier | None = _id_field("account")
    beneficiary: Identifier | None = spec_field(
        None, description="Id of one of the owner's children.", core="Plan529.beneficiary"
    )
    balance: NonNegativeMoney = spec_field(0.0, description="Balance.", unit="money", core="Plan529.balance")
    plan_state: str = spec_field("NY", description="Sponsoring state (informational in core).", core="Plan529.state")
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the equity return.",
        unit="percent",
        core="Plan529.growth_rate",
        fraction_up_to=0.25,
    )
    contribution_limit_annual: NonNegativeMoney | None = spec_field(
        None, description="Annual limit override.", unit="money/year", core="Plan529.annual_contribution_limit"
    )
    lifetime_contribution_limit: NonNegativeMoney | None = spec_field(
        None, description="Lifetime limit override.", unit="money", core="Plan529.lifetime_contribution_limit"
    )
    basis: NonNegativeMoney | None = spec_field(
        None,
        description="Contributions in the balance; the rest is earnings, taxed and penalized pro rata on a "
        "non-qualified withdrawal. After a loss it can be more than the balance. Unset: the whole balance.",
        unit="money",
        core="Plan529.basis",
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )


_DECEDENT_DESC = (
    "Name of the owner who died. Accounts with the same name count as inherited from one person, whose after-tax money "
    "comes back over all of them."
)
_FIRST_YEAR_DESC = (
    "First of the `years`: the year after the death. It may be before the run. Unset: the run's first year, so `years` "
    "are the years that are left."
)


@situs_fields("account")
class InheritedPretaxAccount(SpecModel):
    """A traditional IRA or 401(k) inherited from someone other than a spouse, paid out over ten years (SECURE Act 10-year
    rule): an even slice each January, and more when the household's bills need it, without the 10% penalty. Every heir
    gets the ten years unless `years` says otherwise: a slice can be less than the legal minimum of an heir of 82 or over,
    and an heir who may take longer (the owner's minor child, someone disabled, chronically ill or not more than ten years
    younger than the owner) is taxed sooner than the law requires."""

    CORE_CLASS = "InheritedPretaxAccount"
    _OMIT_WHEN_NONE = ("basis", "first_year", "allocation_pct", "expense_ratio_pct")

    kind: Literal["inherited_pretax"]
    id: Identifier | None = _id_field("account")
    balance: NonNegativeMoney = spec_field(description="Balance.", unit="money", core="InheritedPretaxAccount.balance")
    decedent_name: str = spec_field(description=_DECEDENT_DESC, core="InheritedPretaxAccount.decedent_name")
    years: int = spec_field(
        10,
        description="Years over which the balance is paid out.",
        unit="years",
        core="InheritedPretaxAccount.years",
        ge=1,
        le=MAX_YEARS,
    )
    first_year: Year | None = spec_field(
        None, description=_FIRST_YEAR_DESC, unit="year", core="InheritedPretaxAccount.first_year"
    )
    basis: NonNegativeMoney | None = spec_field(
        None,
        description="After-tax money in the balance: the owner's nondeductible IRA contributions (Form 8606, line 14) and "
        "after-tax 401(k) contributions. Each payment returns a share of it untaxed. Unset: 0.",
        unit="money",
        core="InheritedPretaxAccount.basis",
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the equity return.",
        unit="percent",
        core="InheritedPretaxAccount.growth_pct",
        fraction_up_to=0.25,
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )


@situs_fields("account")
class InheritedRothAccount(SpecModel):
    """A Roth IRA or Roth 401(k) inherited from someone other than a spouse (SECURE Act 10-year rule): free of tax and
    penalty at any age, drawn when the household's bills need it, and paid into the bank at the end of the last year."""

    CORE_CLASS = "InheritedRothAccount"
    _OMIT_WHEN_NONE = ("first_year", "allocation_pct", "expense_ratio_pct")

    kind: Literal["inherited_roth"]
    id: Identifier | None = _id_field("account")
    balance: NonNegativeMoney = spec_field(description="Balance.", unit="money", core="InheritedRothAccount.balance")
    decedent_name: str = spec_field(
        description="Name of the owner who died.", core="InheritedRothAccount.decedent_name"
    )
    years: int = spec_field(
        10,
        description="Years by whose end the account is empty.",
        unit="years",
        core="InheritedRothAccount.years",
        ge=1,
        le=MAX_YEARS,
    )
    first_year: Year | None = spec_field(
        None, description=_FIRST_YEAR_DESC, unit="year", core="InheritedRothAccount.first_year"
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the equity return.",
        unit="percent",
        core="InheritedRothAccount.growth_pct",
        fraction_up_to=0.25,
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )


@situs_fields("pension")
class Pension(SpecModel):
    """A defined-benefit pension: a flat benefit, or the accrual formula (multiplier x service x salary)."""

    CORE_CLASS = "Pension"
    _OMIT_WHEN_NONE = ("payout_start",)

    kind: Literal["pension"]
    id: Identifier | None = _id_field("account")
    company: str = spec_field(description="Plan sponsor.", core="Pension.company")
    vesting_years: int = spec_field(
        description="Years of service to vest.", unit="years", core="Pension.vesting_years", ge=0, le=MAX_YEARS
    )
    benefit_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Flat annual benefit (ignored when the formula is given).",
        unit="money/year",
        core="Pension.benefit_amount",
    )
    start_age: AgeFloat | None = spec_field(
        None,
        description="Benefit start age (defaults to the retirement age; for a pension already paying, to the age at "
        "payout_start).",
        unit="age",
        core="Pension.start_age",
    )
    cola_pct: NonNegativePercent = spec_field(
        0.0,
        description="Annual cost-of-living adjustment once in pay.",
        unit="percent",
        core="Pension.cola_percent",
        fraction_up_to=0.1,
    )
    survivor_pct: NonNegativePercent = spec_field(
        0.0,
        description="Share continued to a surviving spouse (50 = joint-and-50%).",
        unit="percent",
        core="Pension.survivor_percent",
        fraction_up_to=1,
        le=100,
    )
    years_of_service: int | None = spec_field(
        None,
        description="Credited service (defaults to vesting_years).",
        unit="years",
        core="Pension.years_of_service",
        ge=0,
        le=MAX_YEARS,
    )
    benefit_multiplier_pct: NonNegativePercent | None = spec_field(
        None,
        description="Percent of final salary accrued per year of service (with final_salary_annual).",
        unit="percent",
        core="Pension.benefit_multiplier",
        fraction_up_to=0.1,
    )
    final_salary_annual: NonNegativeMoney | None = spec_field(
        None, description="Final(-average) salary for the formula.", unit="money/year", core="Pension.final_salary"
    )
    job: Identifier | None = spec_field(
        None,
        description="Id of the owner's sponsoring job. Defaults to the owner's job whose company equals 'company' "
        "(if any).",
        core="Pension.job",
    )
    accrues_service: bool = spec_field(
        True,
        description="A year of service (and vesting) accrues for each year the sponsoring job books payroll; a "
        "formula benefit's final salary follows that job.",
        core="Pension.accrues_service",
    )
    salary_history_annual: dict[int, NonNegativeMoney] | None = spec_field(
        None,
        description="Covered pay by year from the plan statement (the formula's final salary comes from it when "
        "final_salary_annual is unset; the sponsoring job's pay is added as service accrues).",
        unit="money/year",
        core="Pension.salary_history",
    )
    final_average_years: int | None = spec_field(
        None,
        description="Final-average-pay window: the highest average of this many consecutive years.",
        unit="years",
        core="Pension.final_average_years",
        ge=1,
        le=MAX_YEARS,
    )
    normal_retirement_age: AgeFloat | None = spec_field(
        None, description="The plan's normal retirement age.", unit="age", core="Pension.normal_retirement_age"
    )
    early_retirement_reduction_pct: NonNegativePercent | None = spec_field(
        None,
        description="Reduction per year the benefit starts before normal_retirement_age (prorated by month). A pension "
        "already paying started at its payout_start, else at its start_age: leave this out when benefit_annual is what it "
        "pays now.",
        unit="percent",
        core="Pension.early_reduction_pct_per_year",
        typical_above_one=True,
    )
    survivor_reduction_pct: Annotated[float, Field(ge=0, le=100)] | Literal["actuarial"] | None = spec_field(
        None,
        description="How the survivor election reduces the retiree's own benefit: the plan's percent (10 = a 90% "
        "joint-and-survivor factor) or 'actuarial' (equal present value with the spouse's age, cola_pct included). "
        "Unset: no reduction. A lump sum is not reduced.",
        unit="percent",
        core="Pension.survivor_reduction",
        typical_above_one=True,
    )
    employee_basis: NonNegativeMoney = spec_field(
        0.0,
        description="After-tax employee contributions, recovered tax-free over the Simplified Method's payments. For a "
        "pension already paying: all of them with payout_start, else the part not recovered yet. Without payout_start "
        "the number of payments goes by the age at the start of the run, where the law keeps the monthly amount fixed "
        "when the payments began.",
        unit="money",
        core="Pension.employee_basis",
    )
    lump_sum_option: bool = spec_field(
        False, description="Take the benefit as a lump sum at the start age.", core="Pension.lump_sum"
    )
    lump_sum_amount: NonNegativeMoney | None = spec_field(
        None,
        description="The plan's stated lump sum (else the present value of the life annuity at lump_sum_rate_pct, with "
        "cola_pct). A U.S. plan figures its minimum with the IRS's interest rates and mortality table (IRC 417(e)(3)), "
        "which the model does not have: enter the plan's figure when you have it. "
        "Of one still to be paid when the owner dies, a surviving spouse gets survivor_pct percent.",
        unit="money",
        core="Pension.lump_sum_amount",
    )
    lump_sum_rate_pct: NonNegativePercent | None = spec_field(
        None,
        description="Interest rate for the lump sum's present value (configured default when unset).",
        unit="percent",
        core="Pension.lump_sum_rate_pct",
        fraction_up_to=0.25,
    )
    rollover_account: Identifier | None = spec_field(
        None,
        description="Id of the owner's traditional_ira the lump sum rolls into (untaxed); else it is paid to the "
        "bank and taxed.",
        core="Pension.rollover_account",
    )
    payout_start: YearMonth | None = spec_field(
        None,
        description="Already paying: month of the first payment (the annuity starting date). The tax-free part of each "
        "payment goes by the whole after-tax contribution (employee_basis) and the owner's age then (with survivor_pct, "
        "also the spouse's), and what the payments before the run recovered is taken off. Without it, the tax-free part "
        "is figured as if payments began with the run. Not with lump_sum_option; for a pension continued to a survivor "
        "leave it out and give the employee_basis that is left.",
        unit="YYYY-MM",
        core="Pension.payout_start",
    )

    @model_validator(mode="after")
    def _formula_pair(self) -> "Pension":
        final_salary = self.final_salary_annual is not None or bool(self.salary_history_annual)
        if (self.benefit_multiplier_pct is not None) != final_salary:
            raise ValueError(
                "benefit_multiplier_pct and final_salary_annual (or salary_history_annual) must be given together"
            )
        if self.early_retirement_reduction_pct and self.normal_retirement_age is None:
            raise ValueError("early_retirement_reduction_pct needs normal_retirement_age")
        return self


@situs_fields("annuity")
class Annuity(SpecModel):
    """An annuity contract."""

    CORE_CLASS = "Annuity"
    _OMIT_WHEN_NONE = ("payout_start",)

    kind: Literal["annuity"]
    id: Identifier | None = _id_field("account")
    annuity_type: Literal["fixed", "variable", "immediate", "deferred"] = spec_field(
        description="Contract type.", core="Annuity.annuity_type"
    )
    balance: NonNegativeMoney = spec_field(
        0.0, description="Contract value.", unit="money", core="Annuity.initial_balance"
    )
    interest_pct: Percent | None = spec_field(
        None,
        description="Crediting rate; defaults to the configured rate.",
        unit="percent",
        core="Annuity.interest_rate",
        fraction_up_to=0.25,
    )
    payout_type: Literal["life_only", "life_with_period_certain", "joint_and_survivor", "lump_sum"] = spec_field(
        "life_only",
        description="Payout option. 'lump_sum' is not one payment: the contract's value is paid monthly over the "
        "owner's life expectancy, and after a death the heir gets the payments that are left.",
        core="Annuity.payout_type",
    )
    payout_start_age: Age | None = spec_field(
        None,
        description="Age the contract annuitizes. Unset: an immediate annuity pays now, a deferred one at the "
        "configured age, and a fixed or variable one stays in accumulation.",
        unit="age",
        core="Annuity.payout_start_age",
    )
    payout_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="Fixed monthly payout (computed when unset).",
        unit="money/month",
        core="Annuity.monthly_payout",
    )
    period_certain_years: int | None = spec_field(
        None,
        description="Guaranteed years for period certain.",
        unit="years",
        core="Annuity.period_certain_years",
        ge=0,
        le=MAX_YEARS,
    )
    surrender_charge_years: int | None = spec_field(
        None,
        description="Years surrender charges apply.",
        unit="years",
        core="Annuity.surrender_charge_years",
        ge=0,
        le=MAX_YEARS,
    )
    surrender_charge_pct: NonNegativePercent | None = spec_field(
        None,
        description="Surrender charge rate.",
        unit="percent",
        core="Annuity.surrender_charge_rate",
        fraction_up_to=0.25,
    )
    joint_annuitant: Identifier | None = spec_field(
        None, description="Person id of the second life (joint_and_survivor).", core="Annuity.joint_annuitant"
    )
    survivor_pct: NonNegativePercent = spec_field(
        100.0,
        description="Share continued to the joint annuitant.",
        unit="percent",
        core="Annuity.survivor_percent",
        le=100,
        fraction_up_to=1,
    )
    basis: NonNegativeMoney | None = spec_field(
        None,
        description="Cost basis of an existing contract (after-tax money paid in; defaults to balance). For a contract "
        "already paying: the whole cost with payout_start, else the part its payments have not returned untaxed yet.",
        unit="money",
        core="Annuity.basis",
    )
    purchase_year: Year | None = spec_field(
        None,
        description="Year purchased (the surrender-charge clock and, without payout_start, the period-certain guarantee "
        "count from it). Defaults to the year of payout_start, else the start year.",
        unit="year",
        core="Annuity.purchase_year",
    )
    qualified: bool = spec_field(
        False,
        description="Held in a qualified plan or IRA (pre-tax money): no basis, every payout taxable.",
        core="Annuity.qualified",
    )
    in_payout: bool = spec_field(
        False,
        description="Already paying (an existing SPIA): payout_monthly is paid for life by the insurer (no "
        "reserve on the balance sheet; balance must be 0). A lump_sum contract pays for payments_left months.",
        core="Annuity.in_payout",
    )
    payments_left: int | None = spec_field(
        None,
        description="In payout: monthly payments still guaranteed (life_with_period_certain; default: the period "
        "certain less the time since payout_start or purchase_year) or still to come (lump_sum; default: the owner's life "
        "expectancy).",
        unit="months",
        core="Annuity.remaining_period_certain_payments",
        ge=0,
        le=MAX_MONTHS,
    )
    annuitant_deceased: bool = spec_field(
        False,
        description="A life_with_period_certain contract in payout whose annuitant has died: this person gets the "
        "payments left of the guarantee and no more.",
        core="Annuity.annuitant_deceased",
    )
    exclusion_pct: NonNegativePercent | None = spec_field(
        None,
        description="Untaxed share of each payout, fixed when the payments began (until the basis is recovered); "
        "defaults to the basis over the payouts expected from payout_start (without it, from the start of the run), "
        "for a U.S. contract for one life by the Treasury's tables.",
        unit="percent",
        core="Annuity.exclusion_pct",
        le=100,
        fraction_up_to=1,
    )
    payout_start: YearMonth | None = spec_field(
        None,
        description="In payout: month of the first payment (the annuity starting date). The untaxed share goes by the "
        "owner's age, the whole cost (basis) and the guarantee then, and what the payments before the run returned of "
        "the basis is taken off. Without it, the share is figured as if payments began with the run, which is too "
        "high for a contract that has paid for years. Not with annuitant_deceased.",
        unit="YYYY-MM",
        core="Annuity.payout_start",
    )
    cola_pct: NonNegativePercent = spec_field(
        0.0,
        description="Yearly payout increase in payout (a COLA rider). A computed payout is priced with it: it starts "
        "lower than a level one.",
        unit="percent",
        core="Annuity.cola_percent",
        fraction_up_to=0.1,
    )


@situs_fields("fund")
class DonorAdvisedFund(SpecModel):
    """A donor-advised fund."""

    CORE_CLASS = "DonorAdvisedFund"

    kind: Literal["daf"]
    id: Identifier | None = _id_field("account")
    name: str = spec_field("DAF", description="Fund name.", core="DonorAdvisedFund.fund_name")
    balance: NonNegativeMoney = spec_field(0.0, description="Balance.", unit="money", core="DonorAdvisedFund.balance")
    growth_pct: Percent = spec_field(
        7.0, description="Annual return.", unit="percent", core="DonorAdvisedFund.growth_rate", fraction_up_to=0.25
    )
    management_fee_pct: NonNegativePercent = spec_field(
        0.6, description="Annual fee.", unit="percent", core="DonorAdvisedFund.management_fee"
    )
    distribution_pct: NonNegativePercent = spec_field(
        5.0,
        description="Share granted to charity each year.",
        unit="percent",
        core="DonorAdvisedFund.distribution_rate",
        typical_above_one=True,
    )


@situs_fields("trust")
class Trust(SpecModel):
    """A revocable or irrevocable trust; the owning person is the grantor."""

    CORE_CLASS = "Trust"

    kind: Literal["trust"]
    id: Identifier | None = _id_field("account")
    trust_type: Literal["revocable", "irrevocable"] = spec_field(description="Trust type.", core="Trust.trust_type")
    beneficiaries: list[Identifier] = spec_field(
        default_factory=list, description="Person ids of the beneficiaries.", core="Trust.beneficiaries"
    )
    name: str = spec_field("Trust", description="Display name.", core="Trust.name")
    balance: NonNegativeMoney = spec_field(
        0.0, description="Initial corpus (not a gift).", unit="money", core="Trust.balance"
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the asset class.",
        unit="percent",
        core="Trust.growth_rate",
        fraction_up_to=0.25,
    )
    asset_class: AssetClass = spec_field("equity", description="Asset class. " + _MARKET_DESC, core="Trust.asset_class")


class RegisteredAccount(SpecModel):
    """An account of a country's registered kind, such as a Canadian RRSP or TFSA, written `{kind: <code>, country:
    <country>}`. Its contribution room, eligibility, required withdrawals and successor rules are the kind's, and how
    it is taxed is each tax system's. A country lists its registered kinds in its fragment (see Countries); this
    entry is one of the account kinds only while some registered country has one. Amounts are in the account's
    currency."""

    CORE_CLASS = "RegisteredAccount"
    #: The kind's own currencies are checked by the validator (``currency_not_allowed``), not ``currency_mismatch``.
    FOREIGN_CURRENCY_OK: ClassVar[bool] = True
    _OMIT_WHEN_NONE = ("currency",)

    kind: str = spec_field(description="The kind's code: one of `country`'s registered account kinds.")
    country: str = spec_field(
        description="Country (ISO 3166-1 alpha-2) of the kind: the account's situs, wherever the owner lives."
    )
    id: Identifier | None = _id_field("account")
    balance: NonNegativeMoney = spec_field(
        0.0, description="Balance, in the account's currency.", unit="money", core="RegisteredAccount.balance"
    )
    basis: NonNegativeMoney | None = spec_field(
        None,
        description="Contributions in the balance (more than it after a loss). Unset: the whole balance.",
        unit="money",
        core="RegisteredAccount.contribution_basis",
    )
    opening_room: float | None = spec_field(
        None,
        description="The owner's contribution room under the kind in the first simulated year, as the country "
        "reports it (negative for an over-contribution). Unset: figured from the kind's rules. Shared by the owner's "
        "accounts of the kind; give it on one of them.",
        unit="money",
        core="RegisteredAccount.opening_room",
    )
    growth_pct: GrowthPct = spec_field(
        "economy",
        description="Annual return; 'economy' follows the asset class's return in the account currency's market.",
        unit="percent",
        core="RegisteredAccount.growth_rate",
        fraction_up_to=0.25,
    )
    allocation_pct: dict[AssetClass, float] | None = spec_field(
        None, description=_ALLOCATION_DESC, unit="percent", core="Investment.allocation"
    )
    expense_ratio_pct: NonNegativePercent | None = spec_field(
        None, description=_EXPENSE_DESC, unit="percent", core="Investment.expense_ratio_pct"
    )
    currency: str | None = spec_field(
        None,
        description="Currency (ISO 4217) of the account's amounts: one the kind may hold. Default: the country's "
        "currency.",
    )


# Its ``country`` and ``currency`` are checked with the other items' (``check_situs``).
SITUS_MODELS.append("RegisteredAccount")


# ``Account``, the union of every account kind discriminated by ``kind``, is assembled from the country
# fragments at the end of this module (``_assemble``).


def _string_kind(item: Any) -> Any:
    """YAML reads ``kind: 529`` as an integer; the discriminator needs the string."""
    if isinstance(item, dict) and isinstance(item.get("kind"), int) and not isinstance(item.get("kind"), bool):
        return {**item, "kind": str(item["kind"])}
    return item


# --- Debts ---------------------------------------------------------------------------------------

_LOAN_STATEMENT = (
    "Enter a loan the way its statement shows it: the original amount and term with an "
    "origination month (or payments_made) give today's balance and payment with no other input; or give the "
    "current balance with the months remaining (or the payment). Any three of balance / months remaining / "
    "payment determine the fourth; inputs that contradict each other are a validation error naming the field. "
    "The first payment is in the month after origination, also when that is the first month of the run (a loan "
    "without an origination is owed already, and pays in the first month); a balance below the original schedule is "
    "a prepaid loan (it pays off early at the contract payment). A balance above it (a loan behind on its payments) "
    "needs schedule: statement."
)


class _LoanTerms(SpecModel):
    """Statement fields shared by every amortizing loan."""

    original_amount: NonNegativeMoney | None = spec_field(
        None,
        description="Amount originally borrowed (may be omitted with balance and remaining_months, which set the "
        "payment unless the term, origination or payments_made is given too).",
        unit="money",
        core="Loan.loan_amount",
    )
    balance: NonNegativeMoney | None = spec_field(
        None,
        description="Current principal (defaults to the original schedule's balance: original_amount for a new loan).",
        unit="money",
        core="Loan.principal",
    )
    rate_pct: NonNegativePercent = spec_field(
        description="APR.", unit="percent", core="Loan.yearly_interest_rate", fraction_up_to=0.25
    )
    term_years: int | None = spec_field(
        None,
        description="Original term in whole years (or term_months).",
        unit="years",
        core="Loan.length_years",
        ge=0,
        le=MAX_YEARS,
    )
    term_months: int | None = spec_field(
        None,
        description="Original term in months (66, 75, 360, ...).",
        unit="months",
        core="Loan.term_months",
        ge=0,
        le=MAX_MONTHS,
    )
    payment_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="Principal and interest per month (computed when unset).",
        unit="money/month",
        core="Loan.monthly_payment",
    )
    origination: YearMonth | None = spec_field(
        None, description="Origination month.", unit="YYYY-MM", core="Loan.origination"
    )
    payments_made: int | None = spec_field(
        None,
        description="Payments made before the start (instead of origination).",
        core="Loan.payments_made",
        ge=0,
        le=MAX_MONTHS,
    )
    remaining_months: int | None = spec_field(
        None,
        description="Payments left to maturity on the statement.",
        unit="months",
        core="Loan.remaining_months",
        ge=0,
        le=MAX_MONTHS,
    )
    extra_principal_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="Extra principal paid with every payment (paid with the month's bills).",
        unit="money/month",
        core="Loan.extra_principal_monthly",
    )
    schedule: Literal["contract", "statement"] = spec_field(
        "contract",
        description="Which inputs to trust. 'contract' (default): the original terms define the schedule and the "
        "statement must agree (a balance above the original schedule is an error). 'statement': the loan is "
        "behind its original schedule (late payments, a deferral, a forbearance) and the statement's balance is "
        "right: it amortizes from balance at payment_monthly, else over remaining_months, else at the contract "
        "payment of original_amount over the term (paying off after the original maturity); original_amount, "
        "term and origination are then kept for the record. Needs balance.",
        core="Loan.schedule",
    )

    @model_validator(mode="after")
    def _term(self) -> "_LoanTerms":
        if self.term_years is not None and self.term_months is not None and self.term_years * 12 != self.term_months:
            raise ValueError("term_years and term_months disagree (give one)")
        if self.original_amount is None and self.balance is None and self.payment_monthly is None:
            raise ValueError("give original_amount, or the balance (with remaining_months or payment_monthly)")
        return self


@situs_fields("loan")
class CarLoan(_LoanTerms):
    __doc__ = f"An auto loan. {_LOAN_STATEMENT}"

    CORE_CLASS = "CarLoan"

    kind: Literal["car"]
    id: Identifier | None = _id_field("debt")
    name: str = spec_field("Car", description="Vehicle (make/model).", core="CarLoan.name")


@situs_fields("loan")
class StudentLoan(_LoanTerms):
    __doc__ = f"A student loan. {_LOAN_STATEMENT}"

    CORE_CLASS = "StudentLoan"
    _OMIT_WHEN_NONE = ("inherited",)

    kind: Literal["student"]
    id: Identifier | None = _id_field("debt")
    loan_type: Literal["federal_subsidized", "federal_unsubsidized", "private", "plus", "unknown"] = spec_field(
        "unknown",
        description="Loan program. 'unknown' (the default, when the statement does not say federal or private): "
        "repaid like any loan on the standard plan, interest accrues and capitalizes during deferment (no "
        "subsidy), and the repayment_assistance_plan (federal only) is not allowed. The type only matters for "
        "deferment, that plan (where a plus loan is a graduate student's, not a parent's) and the borrower's death: a "
        "federal loan is then discharged, a private or unknown one is a debt of the estate.",
        core="StudentLoan.loan_type",
    )
    school: str = spec_field("School", description="School name.", core="StudentLoan.school_name")
    in_deferment: bool = spec_field(False, description="In deferment (no payments).", core="StudentLoan.in_deferment")
    repayment_plan: Literal["standard", "repayment_assistance_plan"] = spec_field(
        "standard",
        description="Standard amortization or the income-driven RAP (federal only). The RAP has one payment for all "
        "of a person's loans on it; spouses on a joint return share it by their federal student debt. Extra principal "
        "is paid with it, to the interest due first.",
        core="StudentLoan.repayment_plan",
    )
    deferment_until: Year | None = spec_field(
        None,
        description="Last deferment year (inclusive): no payments through that December (unsubsidized interest "
        "capitalizes), then repayment over the months left.",
        unit="year",
        core="StudentLoan.deferment_until",
    )
    qualifying_payments: int = spec_field(
        0,
        description="Forgiveness-qualifying payments already made under an income-driven plan.",
        core="StudentLoan.qualifying_payments",
        ge=0,
        le=MAX_MONTHS,
    )
    inherited: bool | None = spec_field(
        None,
        description="It was taken out by somebody who has died, whose heir the person is: they go on paying it, and cannot deduct "
        "its interest, since the debt is not their own.",
        core="StudentLoan.borrower",
    )


@situs_fields("card")
class CreditCard(SpecModel):
    """A credit card (revolving debt). ``spending_charged_pct`` routes part of the owner's monthly living
    spending through the card."""

    CORE_CLASS = "CreditCard"

    kind: Literal["credit_card"]
    id: Identifier | None = _id_field("debt")
    name: str = spec_field("Card", description="Card issuer.", core="CreditCard.card_name")
    credit_limit: NonNegativeMoney = spec_field(
        description="Credit limit.", unit="money", core="CreditCard.credit_limit"
    )
    balance: NonNegativeMoney = spec_field(
        0.0, description="Current balance owed.", unit="money", core="CreditCard.current_balance"
    )
    rate_pct: NonNegativePercent | None = spec_field(
        None,
        description="APR (configured default when unset).",
        unit="percent",
        core="CreditCard.yearly_interest_rate",
        fraction_up_to=0.5,
    )
    minimum_payment_pct: NonNegativePercent | None = spec_field(
        None,
        description="Minimum payment, percent of balance.",
        unit="percent",
        core="CreditCard.minimum_payment_percent",
        fraction_up_to=0.25,
    )
    card_type: Literal["visa", "mastercard", "american_express", "discover", "store_card"] | None = spec_field(
        None, description="Card network.", core="CreditCard.card_type"
    )
    payment_strategy: Literal["minimum", "full_balance", "fixed"] = spec_field(
        "minimum", description="How the balance is paid down each month.", core="CreditCard.payment_strategy"
    )
    payment_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="Monthly payment for the 'fixed' strategy.",
        unit="money/month",
        core="CreditCard.fixed_payment",
    )
    spending_charged_pct: NonNegativePercent = spec_field(
        0.0,
        description="Percent of the owner's monthly living spending charged to the card (up to the available "
        "credit) instead of paid from the bank; 'full_balance' then pays it each month with no interest.",
        unit="percent",
        core="CreditCard.spending_charge_pct",
        le=100,
        fraction_up_to=1,
    )


class HomeEquityLine(SpecModel):
    """A home equity line of credit secured by one of the person's homes. Interest on the part
    of the balance used to improve the home is deductible acquisition-debt interest; the rest is not."""

    CORE_CLASS = "HomeEquityLine"

    kind: Literal["heloc"]
    id: Identifier | None = _id_field("debt")
    home: Identifier = spec_field(description="Id of the home securing the line.", core="HomeEquityLine.home")
    name: str | None = spec_field(None, description="Display name.", core="HomeEquityLine.name")
    credit_limit: NonNegativeMoney = spec_field(
        description="Credit limit.", unit="money", core="HomeEquityLine.credit_limit"
    )
    balance: NonNegativeMoney = spec_field(
        0.0, description="Current balance.", unit="money", core="HomeEquityLine.balance"
    )
    rate_pct: NonNegativePercent = spec_field(
        description="APR.", unit="percent", core="HomeEquityLine.yearly_interest_rate", fraction_up_to=0.25
    )
    improvement_balance: NonNegativeMoney = spec_field(
        0.0,
        description="Part of the balance that paid for improvements to the home.",
        unit="money",
        core="HomeEquityLine.improvement_balance",
    )
    payment_strategy: Literal["interest_only", "minimum", "full_balance", "fixed"] = spec_field(
        "interest_only", description="How the balance is paid down each month.", core="HomeEquityLine.payment_strategy"
    )
    payment_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="Monthly payment for the 'fixed' strategy.",
        unit="money/month",
        core="HomeEquityLine.fixed_payment",
    )

    @model_validator(mode="after")
    def _improvements(self) -> "HomeEquityLine":
        if self.improvement_balance > self.balance:
            raise ValueError("improvement_balance is larger than the balance")
        return self


#: Interest accrual and servicing mode of a bridge line (``debt.bridge.BridgeInterestMode``).
BridgeInterestMode = Literal["simple", "compound_monthly", "monthly_interest"]


class BridgeLine(SpecModel):
    """Approved credit secured by the borrower's home with actual-days/365 interest.

    ``interest_mode`` controls whether interest accrues simply on drawn principal (``"simple"``),
    capitalizes into the interest-bearing balance at each calendar month end
    (``"compound_monthly"``), or is billed monthly through the household payment waterfall
    (``"monthly_interest"``).
    """

    CORE_CLASS = "DatedBridgeLine"

    kind: Literal["bridge_line"]
    id: Identifier | None = _id_field("debt")
    home: Identifier = spec_field(description="Id of the home securing the line.", core="DatedBridgeLine.home")
    name: str | None = spec_field(None, description="Display name.")
    credit_limit: NonNegativeMoney = spec_field(
        description="Maximum drawn principal plus capitalized interest in whole cents.",
        unit="money",
        multiple_of=0.01,
        allow_inf_nan=False,
    )
    rate_pct: NonNegativePercent = spec_field(description="Annual interest rate.", unit="percent", fraction_up_to=0.25)
    interest_mode: BridgeInterestMode = spec_field(
        "simple",
        description=(
            "How actual-days/365 interest is handled: 'simple' accrues on drawn principal only, "
            "'compound_monthly' capitalizes unpaid interest at each calendar month end (counting "
            "capitalized interest toward credit_limit headroom), and 'monthly_interest' bills accrued "
            "interest monthly through the household waterfall."
        ),
    )
    drawn_principal: NonNegativeMoney = spec_field(
        0.0, description="Opening drawn principal in whole cents.", unit="money", multiple_of=0.01, allow_inf_nan=False
    )
    capitalized_interest: NonNegativeMoney = spec_field(
        0.0,
        description=(
            "Opening interest already capitalized into the interest-bearing balance in whole cents "
            "(only valid for 'compound_monthly' with drawn principal)."
        ),
        unit="money",
        multiple_of=0.01,
        allow_inf_nan=False,
    )
    accrued_interest: NonNegativeMoney = spec_field(
        0.0,
        description="Opening unpaid interest, which can include fractional cents.",
        unit="money",
        allow_inf_nan=False,
    )
    accrued_through: date | None = spec_field(None, description="Date through which opening interest was calculated.")
    maturity: date | None = spec_field(
        None,
        description=(
            "Date everything owed is due: it is repaid from spendable cash, any gap is carried as unpaid bills, and the "
            "line closes. Omit it for a line repaid by a repay_bridge event or the home's sale."
        ),
        core="DatedBridgeLine.maturity",
    )

    @model_validator(mode="after")
    def _opening(self) -> "BridgeLine":
        if self.drawn_principal > self.credit_limit:
            raise ValueError("Opening bridge principal exceeds the approved limit")
        if (self.drawn_principal > 0) != (self.accrued_through is not None):
            raise ValueError("Supply an accrued-through date exactly when there is opening principal")
        if self.accrued_interest and not self.drawn_principal:
            raise ValueError("Opening bridge interest requires drawn principal")
        if self.capitalized_interest and (self.interest_mode != "compound_monthly" or not self.drawn_principal):
            raise ValueError(
                "Opening capitalized bridge interest requires interest_mode='compound_monthly' and drawn principal"
            )
        return self


class UnpaidBills(SpecModel):
    """Bills the person owes at the start, in the person's currency: paid with the first month's, and carried as debt
    while the household cannot pay them."""

    kind: Literal["unpaid_bills_debt"]
    id: Identifier | None = _id_field("debt")
    balance: NonNegativeMoney = spec_field(
        description="Amount owed.", unit="money", core="Person.unpaid_bills_debt", allow_inf_nan=False
    )


Debt = Annotated[
    CarLoan | StudentLoan | CreditCard | HomeEquityLine | BridgeLine | UnpaidBills, Field(discriminator="kind")
]


# --- Housing -------------------------------------------------------------------------------------


#: Compounding convention of a quoted mortgage rate (``debt.terms.MortgageRateCompounding``).
MortgageRateCompounding = Literal["monthly", "semiannual"]
#: What was paid at once for a mortgage's insurance (``housing.home.UpfrontInsuranceKind``).
UpfrontInsuranceKind = Literal["premium", "guarantee_fee"]


class OriginalSchedule(SpecModel):
    """The payment schedule a renewed mortgage was taken out on. A renewal reprices the loan and starts a new schedule;
    the end of its mortgage insurance still follows the original one."""

    CORE_CLASS = "OriginalSchedule"

    original_amount: NonNegativeMoney = spec_field(description="Amount borrowed.", unit="money")
    rate_pct: NonNegativePercent = spec_field(
        description="Annual rate on a monthly compounding basis.", unit="percent", fraction_up_to=0.25
    )
    payment_monthly: NonNegativeMoney = spec_field(description="Scheduled principal and interest.", unit="money/month")
    term_months: int = spec_field(description="Full term.", unit="month", ge=0, le=MAX_MONTHS)
    payments_made: int = spec_field(
        description="Payments made across all renewal terms.", unit="month", ge=0, le=MAX_MONTHS
    )
    origination: YearMonth | None = spec_field(None, description="Month the loan was taken out, when known.")


class MortgagePrepaymentPrivilege(SpecModel):
    """Annual cap on lump-sum principal payments."""

    anniversary: date = spec_field(description="First eligible date and annual reset anniversary.")
    annual_limit_pct: NonNegativePercent = spec_field(
        description="Percentage of the fixed contract basis allowed per contract year.",
        unit="percent",
        le=100,
        typical_above_one=True,
    )
    basis_amount: NonNegativeMoney | None = spec_field(
        None,
        description="Fixed contract amount. Defaults to the original mortgage or the balance at renewal.",
        unit="money",
        gt=0,
        allow_inf_nan=False,
    )
    used: NonNegativeMoney = spec_field(
        0.0, description="Amount already used in the opening contract year.", unit="money", allow_inf_nan=False
    )


_UPFRONT_INSURANCE_KIND_DESC = (
    "'premium' (unset): for the months after it, deducted over 84 months from the month of the loan, or its term when that is "
    "shorter (the FHA's, or private insurance). 'guarantee_fee': a VA funding fee or a USDA guarantee fee, deducted in the "
    "year it is paid."
)


def _check_upfront_insurance(loan: "Mortgage | RefinanceEvent") -> None:
    if loan.upfront_insurance_kind is not None and loan.upfront_insurance is None:
        raise ValueError("upfront_insurance_kind needs upfront_insurance, the amount")


class Mortgage(_LoanTerms):
    __doc__ = (
        "The mortgage on a home. "
        + _LOAN_STATEMENT
        + " With escrow_monthly, payment_monthly is the statement's total payment and the escrow (property tax "
        "and insurance, paid through the home's expenses) is subtracted. A mortgage originated on or before "
        "2017-12 keeps the $1,000,000 acquisition-debt limit."
    )

    CORE_CLASS = "Mortgage"
    _OMIT_WHEN_NONE = ("upfront_insurance", "upfront_insurance_kind")

    rate_compounding: MortgageRateCompounding = spec_field(
        "monthly",
        description="Compounding of the quoted annual rate. Semiannual quotes are converted to the monthly equivalent.",
        core="Mortgage.rate_compounding",
    )
    original_schedule: OriginalSchedule | None = spec_field(
        None,
        description="On a renewed mortgage, the schedule before its first renewal (the other fields are the current "
        "term's).",
        core="Mortgage.original_schedule",
    )
    acquisition_debt: NonNegativeMoney | None = spec_field(
        None,
        description="The part of the balance borrowed to buy, build or improve the home, when that is not all of it (a "
        "refinance took cash out for something else).",
        unit="money",
        core="Mortgage.acquisition_debt",
    )
    grandfathered_debt: NonNegativeMoney | None = spec_field(
        None,
        description="The part of the balance still under an earlier interest-deduction limit, on a loan refinanced or "
        "renewed since. Unset: figured from the month the loan was taken out.",
        unit="money",
        core="Mortgage.grandfathered_debt",
    )
    prepayment_privilege: MortgagePrepaymentPrivilege | None = spec_field(
        None, description="Optional contract cap on lump sums.", core="Mortgage.prepayment_privilege"
    )

    escrow_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="Escrow included in payment_monthly (subtracted: the home's expenses pay tax and insurance).",
        unit="money/month",
        core="Mortgage.escrow_monthly",
    )

    pmi: bool = spec_field(
        True,
        description="False: the loan carries no private mortgage insurance (already cancelled, lender-paid). A "
        "refinance event keeps it false unless its own pmi is true.",
        core="Mortgage.pmi",
    )
    pmi_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="The statement's PMI premium (instead of the configured rate times the balance). PMI ends at "
        "80% of the home's original value (by request; see appraised_value), 78% by the original schedule, or the term's midpoint. "
        "A refinance event ends this premium: the new loan's is the configured rate.",
        unit="money/month",
        core="Mortgage.pmi_monthly",
    )
    upfront_insurance: NonNegativeMoney | None = spec_field(
        None,
        description="What was paid at once for the loan's insurance when it was made, in cash or added to the loan (in the "
        "U.S. the FHA's upfront premium, private insurance paid at closing, or a VA or USDA fee). It moves no money: a U.S. "
        "return that itemizes deducts it from 2026, as upfront_insurance_kind says. Unset on a purchase whose loan pays its "
        "own fee: a fee at the rate of a program (FHA, VA or USDA) is deducted as mortgage insurance. 0: the fee is a "
        "charge of the lender, which is not.",
        unit="money",
        core="Mortgage.upfront_insurance",
    )
    upfront_insurance_kind: UpfrontInsuranceKind | None = spec_field(
        None, description=_UPFRONT_INSURANCE_KIND_DESC, core="Mortgage.upfront_insurance_kind"
    )
    appraised_value: NonNegativeMoney | None = spec_field(
        None,
        description="What the home was appraised at for this loan, when it refinanced an earlier one: PMI is measured "
        "against it instead of purchase_price. A refinance event sets it to the home's value.",
        unit="money",
        core="Mortgage.appraised_value",
    )

    @model_validator(mode="after")
    def _kind_of_insurance(self) -> "Mortgage":
        _check_upfront_insurance(self)
        return self

    @model_validator(mode="after")
    def _lump_sums(self) -> "Mortgage":
        if self.prepayment_privilege is not None and self.extra_principal_monthly:
            raise ValueError("A lump-sum privilege cannot be combined with automatic extra principal")
        return self


class HomeExpenses(SpecModel):
    """Recurring costs of owning a home, in the home's currency. Property tax is a fixed bill (property_tax_annual),
    a percent of an assessed value, or a percent of the market value; insurance a fixed premium or a percent of the
    market value."""

    CORE_CLASS = "HomeExpenses"

    property_tax_pct: NonNegativePercent = spec_field(
        0.0,
        description="Property tax per year, percent of the assessed value when given, else of the market value.",
        unit="percent",
        core="HomeExpenses.property_tax_percent",
        fraction_up_to=0.05,
    )
    insurance_pct: NonNegativePercent = spec_field(
        0.0,
        description="Homeowner's insurance per year, percent of market value.",
        unit="percent",
        core="HomeExpenses.home_insurance_percent",
        fraction_up_to=0.05,
    )
    property_tax_annual: NonNegativeMoney | None = spec_field(
        None,
        description="The property tax bill (replaces property_tax_pct).",
        unit="money/year",
        core="HomeExpenses.property_tax_annual",
    )
    property_tax_growth_pct: GrowthPct = spec_field(
        "economy",
        description="Yearly growth of property_tax_annual; 'economy' follows inflation.",
        unit="percent",
        core="HomeExpenses.property_tax_growth_pct",
        fraction_up_to=0.25,
    )
    assessed_value: NonNegativeMoney | None = spec_field(
        None,
        description="Assessed value property_tax_pct applies to (grows with the home, up to the cap).",
        unit="money",
        core="HomeExpenses.assessed_value",
    )
    assessment_growth_cap_pct: NonNegativePercent | None = spec_field(
        None,
        description="Cap on the assessed value's yearly growth (e.g. 2 for California).",
        unit="percent",
        core="HomeExpenses.assessment_growth_cap_pct",
        fraction_up_to=0.25,
    )
    insurance_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Homeowner's insurance premium (replaces insurance_pct).",
        unit="money/year",
        core="HomeExpenses.insurance_annual",
    )
    insurance_growth_pct: GrowthPct = spec_field(
        "economy",
        description="Yearly growth of insurance_annual; 'economy' follows inflation.",
        unit="percent",
        core="HomeExpenses.insurance_growth_pct",
        fraction_up_to=0.25,
    )
    maintenance_annual: NonNegativeMoney = spec_field(
        0.0, description="Maintenance.", unit="money/year", core="HomeExpenses.maintenance_amount"
    )
    maintenance_growth_pct: GrowthPct = spec_field(
        0.0,
        description="Yearly increase of maintenance; 'economy' follows inflation.",
        unit="percent",
        core="HomeExpenses.maintenance_increase",
        fraction_up_to=0.25,
    )
    improvement_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Improvements (added to cost basis).",
        unit="money/year",
        core="HomeExpenses.improvement_amount",
    )
    improvement_growth_pct: GrowthPct = spec_field(
        0.0,
        description="Yearly increase of improvements; 'economy' follows inflation.",
        unit="percent",
        core="HomeExpenses.improvement_increase",
        fraction_up_to=0.25,
    )
    hoa_monthly: NonNegativeMoney = spec_field(
        0.0,
        description="HOA dues per month (core stores the annual amount).",
        unit="money/month",
        core="HomeExpenses.hoa_amount",
    )
    hoa_growth_pct: GrowthPct = spec_field(
        0.0,
        description="Yearly increase of HOA dues; 'economy' follows inflation.",
        unit="percent",
        core="HomeExpenses.hoa_increase",
        fraction_up_to=0.25,
    )


@situs_fields("home")
class Home(SpecModel):
    """An owned home (optionally with a mortgage). One in ``housing`` is owned when the run starts; a ``buy_home`` event
    buys one, and has what the purchase costs."""

    CORE_CLASS = "Home"
    _OMIT_WHEN_NONE = ("community_property", "inherited_from", "main_since")

    kind: Literal["home"]
    id: Identifier | None = _id_field("home")
    name: str = spec_field("Home", description="Name of the house.", core="Home.name")
    purchase_price: NonNegativeMoney = spec_field(
        description="Purchase price (the original value PMI is measured against, unless the mortgage has an "
        "appraised_value; the market value and cost basis unless current_value / cost_basis are given).",
        unit="money",
        core="Home.purchase_price",
    )
    value_growth_pct: GrowthPct = spec_field(
        "economy",
        description="Yearly appreciation; 'economy' follows home appreciation.",
        unit="percent",
        core="Home.value_yearly_increase",
        fraction_up_to=0.5,
    )
    mortgage: Mortgage | None = spec_field(None, description="The mortgage, if any.")
    expenses: HomeExpenses = spec_field(description="Recurring ownership costs.")
    current_value: NonNegativeMoney | None = spec_field(
        None,
        description="Market value today (defaults to purchase_price).",
        unit="money",
        core="Home.current_value",
    )
    cost_basis: NonNegativeMoney | None = spec_field(
        None,
        description="Section 121 cost basis: price plus improvements so far (defaults to purchase_price). For a home in "
        "a buy_home event of a buyer taxed by Canada, the default adds the land transfer tax and the closing costs (not for "
        "a buyer the U.S. taxes too, a U.S. citizen in Canada: a home has one cost, and the U.S. rule makes it the price).",
        unit="money",
        core="Home.cost_basis",
    )
    purchase_year: Year | YearMonth | None = spec_field(
        None,
        description="Year purchased, or its YYYY-MM month (a year alone counts from January). Give the month of a home "
        "bought in the last few years. In the U.S. a sale less than two years later gets no Section 121 exclusion (unset for a "
        "home owned before the start: the test passes), and for a home that becomes the main one later, the gain is divided "
        "by the time since then (unset: since the start). In Canada a home sold within twelve months of its purchase has no "
        "exemption. The home of a buy_home event is bought in the event's month: leave this out there.",
        unit="year",
        core="Home.purchase_year",
    )
    joint: bool = spec_field(
        True,
        description="While this person is married, the home belongs to both spouses, whichever of them lists it: half of "
        "its cost basis moves to its value when either dies. False: it is this person's alone; all of the basis moves at "
        "their death, none at the spouse's. An unmarried owner's home moves whole either way. On separate U.S. returns each "
        "spouse has half of the gain on a sale of a joint home; its costs are paid, and deducted, by the spouse who lists it.",
        core="Home.joint",
    )
    community_property: bool | None = spec_field(
        None,
        description="Whether a joint home is community property: the whole basis moves at the first death, not half. "
        "Unset: true when the couple lived in one of the nine community property states (see a brokerage account's "
        "community_property) at the start, or when they bought it in the run. Set it for a home in another state than "
        "the one they lived in.",
        core="Home.community_property",
    )
    inherited_from: Literal["late_spouse", "other"] | None = spec_field(
        None,
        description="Who left this person the home at their death. In the U.S. a gain on it is then long-term, however soon "
        "it is sold. 'other': somebody other than a spouse; purchase_year is the month of that death, cost_basis the value "
        "then, and joint: false says that it is not a spouse's too. 'late_spouse': a spouse whose own it was, or with whom it "
        "was community property; purchase_year stays the month it was bought (a joint home that was not community property "
        "leaves this unset). A household saved during a run has it. Unset: this person bought the home.",
        core="Home.inherited_from",
    )
    main_since: YearMonth | None = spec_field(
        None,
        description="The month (YYYY-MM) since when this home is the owner's main one, for one that was a second home before. In "
        "the U.S. the exclusion of a gain needs two years of that, and leaves out the part of the time before. Unset: the "
        "main home (the first one) has been that since it was bought.",
        core="Person.main_homes",
    )

    @model_validator(mode="after")
    def _community_property_is_joint(self) -> "Home":
        if self.community_property and not self.joint:
            raise ValueError("community_property: true is for a home that both spouses own: remove joint: false")
        return self


@situs_fields("rental")
class Rental(SpecModel):
    """A rented apartment."""

    CORE_CLASS = "Apartment"

    kind: Literal["rental"]
    id: Identifier | None = _id_field("rental")
    name: str = spec_field("Apartment", description="Name of the rental.", core="Apartment.name")
    rent_monthly: NonNegativeMoney = spec_field(
        description="Monthly rent.", unit="money/month", core="Apartment.monthly_rent"
    )
    rent_growth_pct: GrowthPct = spec_field(
        5.0,
        description="Yearly rent increase; 'economy' follows inflation. The core default is 5 (the validator warns "
        "when it is left unset).",
        unit="percent",
        core="Apartment.yearly_increase",
        fraction_up_to=0.25,
    )
    kept_by_heir: bool = spec_field(
        False,
        description="Whether an heir other than a surviving spouse goes on renting it after this person's death: set it "
        "when somebody who inherits lives there. False: the rent ends at the death. A surviving spouse always goes on "
        "with it.",
        core="Apartment.kept_by_heir",
    )


Housing = Annotated[Home | Rental, Field(discriminator="kind")]


# --- Insurance -----------------------------------------------------------------------------------


@situs_fields("policy")
class LifeInsurance(SpecModel):
    """A term or whole life policy (``premium_schedule`` maps to ``PremiumIncreaseType``)."""

    CORE_CLASS = "LifeInsurance"

    kind: Literal["life"]
    id: Identifier | None = _id_field("policy")
    policy: Literal["term", "whole"] = spec_field(description="Policy type.", core="LifeInsurance.policy_type")
    death_benefit: NonNegativeMoney = spec_field(
        description="Death benefit.", unit="money", core="LifeInsurance.death_benefit"
    )
    premium_monthly: NonNegativeMoney = spec_field(
        description="Monthly premium.", unit="money/month", core="LifeInsurance.monthly_premium"
    )
    term_years: int | None = spec_field(
        None,
        description="Term length (term policies).",
        unit="years",
        core="LifeInsurance.term_years",
        ge=1,
        le=MAX_YEARS,
    )
    premium_schedule: Literal["level", "age_banded", "yearly_increase"] = spec_field(
        "level",
        description="'level' fixed premium; 'age_banded' core's configured age multipliers; 'yearly_increase' "
        "grows by premium_increase_pct.",
        core="LifeInsurance.premium_increase_rate",
    )
    premium_increase_pct: NonNegativePercent | None = spec_field(
        None,
        description="Yearly premium increase for premium_schedule 'yearly_increase'.",
        unit="percent",
        core="LifeInsurance.premium_increase_rate",
        fraction_up_to=0.25,
    )
    cash_value_growth_pct: Percent | None = spec_field(
        None,
        description="Whole-life cash value growth.",
        unit="percent",
        core="LifeInsurance.cash_value_growth_rate",
        fraction_up_to=0.25,
    )
    loan_interest_pct: NonNegativePercent | None = spec_field(
        None,
        description="Policy loan interest.",
        unit="percent",
        core="LifeInsurance.loan_interest_rate",
        fraction_up_to=0.25,
    )
    max_missed_payments: int | None = spec_field(
        None, description="Missed payments before lapse.", core="LifeInsurance.max_missed_payments", ge=0
    )
    beneficiary: Identifier | None = spec_field(
        None,
        description="Person id of the designated beneficiary. Unset, or if that person died first: the surviving "
        "spouse, then the first person of the household with a bank account, then the estate.",
        core="LifeInsurance.beneficiary",
    )
    issue_year: Year | None = spec_field(
        None,
        description="Year issued (a term policy expires term_years after it; defaults to the start year).",
        unit="year",
        core="LifeInsurance.issue_year",
    )
    issue_month: Annotated[int, Field(ge=1, le=12)] | None = spec_field(
        None,
        description="Month issued (1-12). The policy year then runs from it: the year's premium (12 x "
        "premium_monthly) is charged on each anniversary instead of every January, and a term policy's coverage "
        "ends at the start of its last anniversary month (issue_year + term_years) instead of that December.",
        unit="month",
        core="LifeInsurance.issue_month",
    )
    cash_value: NonNegativeMoney | None = spec_field(
        None, description="Existing whole-life cash value.", unit="money", core="LifeInsurance.cash_value"
    )
    loan_balance: NonNegativeMoney | None = spec_field(
        None, description="Existing policy loan.", unit="money", core="LifeInsurance.loan_balance"
    )
    premiums_paid: NonNegativeMoney | None = spec_field(
        None,
        description="Premiums paid so far: the policy's cost basis on a surrender (defaults to cash_value).",
        unit="money",
        core="LifeInsurance.premiums_paid",
    )
    group: bool = spec_field(
        False, description="Employer group life.", not_yet_supported="employer group life is not modeled"
    )

    @model_validator(mode="after")
    def _schedule(self) -> "LifeInsurance":
        if self.premium_schedule == "yearly_increase" and not self.premium_increase_pct:
            raise ValueError("premium_schedule 'yearly_increase' needs a positive premium_increase_pct")
        if self.premium_schedule != "yearly_increase" and self.premium_increase_pct is not None:
            raise ValueError("premium_increase_pct is only used with premium_schedule 'yearly_increase'")
        return self


class Marketplace(SpecModel):
    """ACA marketplace coverage (Form 1095-A): the premium tax credit's inputs."""

    CORE_CLASS = "MarketplaceCoverage"

    slcsp_monthly: NonNegativeMoney = spec_field(
        description="Second-lowest-cost silver plan premium for the people covered (1095-A column B), start-year "
        "dollars (grows with the premium).",
        unit="money/month",
        core="MarketplaceCoverage.slcsp_monthly",
    )
    advance_monthly: NonNegativeMoney | Literal["estimate"] | None = spec_field(
        None,
        description="Advance premium tax credit paid to the insurer (1095-A column C): dollars a month, 'estimate' "
        "(from the last return's income; in the first simulated year, from a year's income at the current rate), or "
        "unset (none: the whole credit on the return).",
        unit="money/month",
        core="MarketplaceCoverage.advance_monthly",
    )


class InsurancePolicy(SpecModel):
    """What every policy but life insurance has."""

    CORE_CLASS = "Insurance"
    _OMIT_WHEN_NONE = ("began_in",)

    kind: str
    id: Identifier | None = _id_field("policy")
    company: str = spec_field("Insurer", description="Insurer.", core="Insurance.company")
    premium_annual: NonNegativeMoney = spec_field(
        description="Annual premium.", unit="money/year", core="Insurance.annual_premium"
    )
    coverage_amount: NonNegativeMoney = spec_field(
        description="Coverage limit (long-term care: the yearly benefit).",
        unit="money",
        core="Insurance.coverage_amount",
    )
    deductible: NonNegativeMoney = spec_field(0.0, description="Deductible.", unit="money", core="Insurance.deductible")
    coverage_start_age: Age | None = spec_field(
        None, description="Coverage start age (immediate when unset).", unit="age", core="Insurance.coverage_start_age"
    )
    coverage_end_age: Age | None = spec_field(
        None, description="Coverage end age (lifetime when unset).", unit="age", core="Insurance.coverage_end_age"
    )
    premium_increase_pct: NonNegativePercent | None = spec_field(
        None,
        description="Yearly premium increase (configured default when unset).",
        unit="percent",
        core="Insurance.premium_increase_rate",
        fraction_up_to=0.25,
    )
    max_claims_per_year: int | None = spec_field(
        None, description="Claims allowed per year.", core="Insurance.max_claims_per_year", ge=0
    )
    began_in: Year | None = spec_field(
        None,
        description="The year the policy began: its premium rises (premium_increase_pct) from the second January after. Default: "
        "the start year, so the premium stays level for the first two.",
        unit="year",
        core="Insurance.policy_start_year",
    )


@situs_fields("policy")
class HealthInsurance(InsurancePolicy):
    """A health policy the person pays for themselves (a job's premiums are ``jobs[].payroll``)."""

    CORE_CLASS = "Insurance + HealthCoverage"

    kind: Literal["health"]
    oop_max_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Out-of-pocket maximum. With it or coinsurance_pct the policy caps the person's "
        "medical costs (healthcare.medical_costs): the deductible, then coinsurance, at most this a year.",
        unit="money/year",
        core="HealthCoverage.oop_max_annual",
    )
    coinsurance_pct: NonNegativePercent | None = spec_field(
        None,
        description="The person's share of costs above the deductible (100 when unset).",
        unit="percent",
        core="HealthCoverage.coinsurance_pct",
        le=100,
        fraction_up_to=1,
    )
    marketplace: Marketplace | None = spec_field(
        None,
        description="Bought on the ACA marketplace (premium paid monthly while covered, net of any advance "
        "credit; the premium tax credit on the return).",
        core="HealthCoverage.marketplace",
    )


class DisabilityClaim(SpecModel):
    """A disability claim open at the start."""

    CORE_CLASS = "DisabilityCoverage.claim"

    benefit_monthly: NonNegativeMoney = spec_field(description="The benefit.", unit="money/month")
    paid_from: YearMonth = spec_field(
        description="The first month it is paid for (YYYY-MM): the month after the elimination period."
    )


@situs_fields("policy")
class DisabilityInsurance(InsurancePolicy):
    """A disability policy: it replaces pay after a ``disability`` event."""

    CORE_CLASS = "Insurance + DisabilityCoverage"
    _OMIT_WHEN_NONE = ("began_in", "claim")

    kind: Literal["disability"]
    benefit_pct: NonNegativePercent | None = spec_field(
        None,
        description="Share of pre-disability pay replaced (paid after a 'disability' event).",
        unit="percent",
        core="DisabilityCoverage.benefit_pct",
        le=100,
        fraction_up_to=1,
    )
    benefit_max_monthly: NonNegativeMoney | None = spec_field(
        None, description="Monthly benefit cap.", unit="money/month", core="DisabilityCoverage.benefit_max_monthly"
    )
    elimination_months: int = spec_field(
        3,
        description="Months before benefits start.",
        unit="months",
        core="DisabilityCoverage.elimination_months",
        ge=0,
        le=MAX_MONTHS,
    )
    benefit_end_age: AgeFloat | None = spec_field(
        None,
        description="Age benefits stop (coverage_end_age, else 65, when unset).",
        unit="age",
        core="DisabilityCoverage.benefit_end_age",
    )
    premiums_pretax: bool = spec_field(
        False,
        description="The premiums were paid by the employer or with pre-tax pay, so the benefits are taxable (else "
        "tax-free).",
        core="DisabilityCoverage.premiums_pretax",
    )
    claim: DisabilityClaim | None = spec_field(
        None,
        description="The claim of somebody who was disabled before the start: the benefit goes on to benefit_end_age, and no "
        "premium is due.",
        core="DisabilityCoverage.claim",
    )


@situs_fields("policy")
class LongTermCareInsurance(InsurancePolicy):
    """A long-term care policy: ``coverage_amount`` is the yearly benefit while the person needs care
    (``healthcare.long_term_care``)."""

    CORE_CLASS = "Insurance + LongTermCareCoverage"
    _OMIT_WHEN_NONE = ("began_in", "lifetime_benefit_paid")

    kind: Literal["ltc"]
    elimination_months: int = spec_field(
        3,
        description="Care months before benefits start (met once).",
        unit="months",
        core="LongTermCareCoverage.elimination_months",
        ge=0,
        le=MAX_MONTHS,
    )
    benefit_growth_pct: NonNegativePercent = spec_field(
        0.0,
        description="Inflation rider; the annual benefit (coverage_amount) and the lifetime maximum grow by this "
        "percent a year, compounded.",
        unit="percent",
        core="LongTermCareCoverage.benefit_growth_pct",
        fraction_up_to=0.25,
    )
    lifetime_benefit_max: NonNegativeMoney | None = spec_field(
        None,
        description="The policy's lifetime benefit pool (unlimited when unset).",
        unit="money",
        core="LongTermCareCoverage.lifetime_benefit_max",
    )
    lifetime_benefit_paid: NonNegativeMoney | None = spec_field(
        None,
        description="What the policy has paid of lifetime_benefit_max before the start.",
        unit="money",
        core="Insurance.stat_claims_paid_out",
    )
    waive_premium_in_claim: bool = spec_field(
        True,
        description="No premium for a year that starts while benefits are being paid.",
        core="LongTermCareCoverage.waive_premium_in_claim",
    )


@situs_fields("policy")
class GeneralInsurance(InsurancePolicy):
    """A property or liability policy (premium-only in core except for claims)."""

    kind: Literal["umbrella", "auto", "home", "renters", "flood", "earthquake"]


Insurance = Annotated[
    LifeInsurance | HealthInsurance | DisabilityInsurance | LongTermCareInsurance | GeneralInsurance,
    Field(discriminator="kind"),
]


# --- Social Security, healthcare, giving, children ---------------------------------------------


class SocialSecurity(SpecModel):
    """A person's U.S. Social Security retirement benefits, from an earnings record."""

    CORE_CLASS = "SocialSecurity"
    _OMIT_WHEN_NONE = (
        "survivor_claim_age",
        "benefit_start",
        "months_charged",
        "spousal_months_charged",
        "withholding_due",
        "grace_year",
        "statement_year",
    )

    program: Literal["social_security"]

    claim_age: AgeFloat | None = spec_field(
        None,
        description="Claiming age (62-70); defaults to the retirement age, which must then be at least 62.",
        unit="age",
        core="SocialSecurity.withdrawal_start_age",
    )
    earnings_history: dict[int, NonNegativeMoney] | None = spec_field(
        None,
        description="Covered earnings by year from the SSA statement, e.g. {2019: 47000, 2020: 48000}; from 1978 "
        "on (the validator refuses earlier years: credits before 1978 were earned per calendar quarter). A year over "
        "its wage base counts up to the base.",
        unit="money/year",
        core="SocialSecurity.income_history",
    )
    assumed_career_start_age: Age | None = spec_field(
        None,
        description="Synthesize the earnings record instead: a flat real career at the first job's salary from "
        "this age to the year before start_year, indexed by the average wage index and capped at each year's "
        "wage base (years before 1978 dropped). Mutually exclusive with earnings_history.",
        unit="age",
    )
    pia_override_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="The benefit at full retirement age from the SSA statement, in today's dollars (wage-indexed "
        "to age 62, then COLAs), instead of computing it from the earnings record. SSA's estimate assumes work "
        "until full retirement age at the latest earnings: give earnings_history too (the statement's earnings "
        "record) and the override is scaled for the years the run does not work, by the PIA recomputed from the "
        "record plus the simulated wages (zeros after retiring) over the PIA of the statement's assumption. "
        "Without earnings_history the override is used as is, which overstates the benefit of someone retiring "
        "before full retirement age (the validator warns).",
        unit="money/month",
        core="SocialSecurity.pia_override",
    )
    statement_year: Year | None = spec_field(
        None,
        description="The year of the SSA statement that pia_override_monthly is from, in whose dollars it then is. The "
        "statement's record is the earnings_history of the years before it; later years there are what was earned since. "
        "Default: the start year (for a late spouse, the year of the death).",
        core="SocialSecurity.statement_year",
    )
    spousal_benefit: bool = spec_field(
        False,
        description="Pay the spousal benefit once both spouses claim and a year after the wedding: half the spouse's PIA "
        "less the person's own (with its delayed credits), reduced for each month from its start to full retirement age. "
        "A remarried widow(er) gets the larger of it and the survivor's benefit.",
        core="SocialSecurity.spousal_benefit",
    )
    fra_from_birth_year: bool = spec_field(
        False,
        description="Full retirement age by birth year (66 and 6 months for 1957, ...) instead of the configured "
        "67 (the validator warns for births before 1960).",
        core="SocialSecurity.fra_from_birth_year",
    )
    earnings_test: bool = spec_field(
        True,
        description="Withhold benefits claimed before full retirement age while earnings exceed the year's exempt "
        "amount ($1 per $2; $1 per $3 in the year of FRA), recomputing the reduction at FRA without the months charged. "
        "In the run's first year with a month of benefits and little or no work, only the months of work are charged: "
        "those with wages over a twelfth of the exempt amount, or with a business. A spouse's spousal_benefit on this "
        "record is withheld with it.",
        core="SocialSecurity.earnings_test",
    )
    survivor_claim_age: AgeFloat | None = spec_field(
        None,
        ge=60,
        description="Age to start a widow(er)'s benefit at if the spouse dies (60 or later). Unset: as soon as it can be "
        "paid, the month after the death or at 60, with up to 28.5% off for good before full retirement age. The own "
        "benefit still starts at claim_age, and the larger is paid.",
        unit="age",
        core="SocialSecurity.survivor_claim_age",
    )
    benefit_start: YearMonth | None = spec_field(
        None,
        description="The first month (YYYY-MM) of a benefit already in payment that began after claim_age, because the "
        "person was not fully insured before. Unset: the month of claim_age, or of the last credit on the record.",
        core="SocialSecurity.benefit_start",
    )
    months_charged: dict[Year, list[Annotated[int, Field(ge=1, le=12)]]] | None = spec_field(
        None,
        description="The months whose benefit the earnings test has withheld so far, in full or in part, by year (SSA's "
        "letters say them), e.g. {2027: [1, 2, 3]}: at full retirement age they stop counting as months of early "
        "retirement.",
        core="SocialSecurity.months_charged",
    )
    spousal_months_charged: dict[Year, list[Annotated[int, Field(ge=1, le=12)]]] | None = spec_field(
        None,
        description="The same for the person's spousal benefit: the months withheld for the earnings of the spouse it is "
        "paid on.",
        core="SocialSecurity.spousal_months_charged",
    )
    withholding_due: NonNegativeMoney | None = spec_field(
        None,
        description="Benefits overpaid because of earnings that SSA still has to withhold from the next checks. On a late "
        "spouse's entry: those withheld from the survivor's benefit.",
        unit="money",
        core="SocialSecurity.withholding_due",
    )
    grace_year: Year | None = spec_field(
        None,
        description="The year the monthly earnings test was used in: the first one with a month of benefits and little or no "
        "work. It is used once.",
        unit="year",
        core="SocialSecurity.grace_year",
    )

    @field_validator("earnings_history")
    @classmethod
    def _sorted_history(cls, value: dict[int, float] | None) -> dict[int, float] | None:
        return None if value is None else dict(sorted(value.items()))

    @model_validator(mode="after")
    def _one_history(self) -> "SocialSecurity":
        given = [self.earnings_history is not None, self.assumed_career_start_age is not None]
        if sum(given) > 1:
            raise ValueError("give either earnings_history or assumed_career_start_age, not both")
        if self.pia_override_monthly is not None and self.assumed_career_start_age is not None:
            raise ValueError(
                "pia_override_monthly comes from the SSA statement: give it with the statement's earnings_history "
                "(or alone), not with a synthesized assumed_career_start_age record"
            )
        if self.statement_year is not None and self.pia_override_monthly is None:
            raise ValueError("statement_year is the year of the statement that pia_override_monthly is from: give both")
        return self


class ElectionBase(SpecModel):
    """What every tax election has: who makes it, and the tax years it is in effect."""

    _KEYS = {"from_": "from"}
    _OMIT_WHEN_NONE = ("from_", "until")
    #: The field holding what the election chooses; None for one that is only made or not made.
    VALUE_FIELD: ClassVar[str | None] = None

    person: Identifier = spec_field(description="Who makes the election.")
    from_: Year | None = spec_field(
        None, alias="from", description="First tax year it is in effect (default: from the start of the run)."
    )
    until: Year | None = spec_field(None, description="Last tax year it is in effect (default: to the end of the run).")

    @model_validator(mode="after")
    def _in_order(self) -> "ElectionBase":
        if self.from_ is not None and self.until is not None and self.until < self.from_:
            raise ValueError(f"until ({self.until}) is before from ({self.from_})")
        return self

    @property
    def value(self) -> Any:
        """What the election chooses (True for one that is only made)."""
        return True if self.VALUE_FIELD is None else getattr(self, self.VALUE_FIELD)


class CareNeed(SpecModel):
    """The long-term care a person has had by the start."""

    CORE_CLASS = "LongTermCare"
    _OMIT_WHEN_NONE = ("setting", "program_records")

    setting: str | None = spec_field(
        None,
        description="Where they are cared for at the start: home_care, assisted_living or nursing_home (the settings of the "
        "country's cost levels). Unset: they are not in care.",
        core="LongTermCare.setting",
    )
    months_left: int = spec_field(
        0,
        description="The months the care still lasts.",
        unit="months",
        core="LongTermCare.care_months_remaining",
        ge=0,
        le=MAX_MONTHS,
    )
    months_so_far: int = spec_field(
        0,
        description="The care months before the start, over every episode: a policy's elimination_months count them.",
        unit="months",
        core="LongTermCare.care_months_total",
        ge=0,
        le=MAX_MONTHS,
    )
    program_records: dict[str, dict[str, float]] | None = spec_field(
        None,
        description="What a means-tested program goes by from month to month, by the program's name (Medicaid: last month's "
        "income and spouse_income).",
        core="LongTermCare.program_state",
    )


class Healthcare(SpecModel):
    """Opt-in healthcare cost agents."""

    _OMIT_WHEN_NONE = ("care",)

    medical_costs: bool = spec_field(False, description="Age-banded out-of-pocket medical costs.", core="MedicalCosts")
    medical_costs_annual: NonNegativeMoney | None = spec_field(
        None,
        description="The person's own yearly medical cost (in the person's currency, start-year terms, medical "
        "inflation) instead of the configured age bands; implies medical_costs.",
        unit="money/year",
        core="MedicalCosts.annual_cost",
    )
    medicare: bool = spec_field(
        False, description="Medicare premiums and IRMAA from the eligibility age.", core="Medicare"
    )
    long_term_care: bool = spec_field(
        False,
        description="Long-term-care need: a monthly onset hazard from the configured start age, an episode in home "
        "care, assisted living or a nursing home (each with its cost and a higher death hazard), claimed against "
        "any ltc insurance.",
        core="LongTermCare",
    )
    medicaid: bool = spec_field(
        False,
        description="Medicaid pays long-term care once countable assets are spent down to the limit (a spouse at "
        "home keeps the resource allowance); the person pays their income above the personal needs allowance. "
        "Without it an unpaid care cost becomes debt. Needs long_term_care.",
        core="LongTermCare.medicaid",
    )
    facility_spending_offset_pct: Annotated[float, Field(ge=0, le=100)] | None = spec_field(
        None,
        description="Percent of the person's living spending (the base and essential spending lines) an assisted "
        "living or nursing home fee replaces, cut for each month there, instead of each facility's configured "
        "offset (assisted living 55.1%, nursing home 70.5%; home care is never cut). A spouse at home keeps their "
        "own spending. Needs long_term_care.",
        unit="percent",
        core="LongTermCare.facility_spending_offset_pct",
        fraction_up_to=1,
    )
    care: CareNeed | None = spec_field(
        None,
        description="The long-term care the person is in, or has had, at the start. Needs long_term_care.",
        core="LongTermCare",
    )

    @model_validator(mode="after")
    def _medicaid_needs_care(self) -> "Healthcare":
        if self.medicaid and not self.long_term_care:
            raise ValueError("medicaid needs long_term_care: true (Medicaid here pays long-term care)")
        if self.facility_spending_offset_pct is not None and not self.long_term_care:
            raise ValueError("facility_spending_offset_pct needs long_term_care: true")
        if self.care is not None and not self.long_term_care:
            raise ValueError("care needs long_term_care: true")
        return self


class Donation(SpecModel):
    """A recurring charitable donation. It ends when the person dies, or goes on with a surviving spouse."""

    CORE_CLASS = "Donation"

    kind: Literal["donation"]
    id: Identifier | None = _id_field("donation")
    charity: str = spec_field(description="Charity name.", core="Donation.charity_name")
    amount_annual: NonNegativeMoney = spec_field(
        description="Amount given each time (every frequency_years).", unit="money/year", core="Donation.annual_amount"
    )
    donation_type: Literal["cash", "stock", "property", "other", "qcd"] = spec_field(
        "cash",
        description="What is given: 'cash'; 'stock' (appreciated long-term shares from the person's brokerage "
        "accounts, deducted at fair market value up to 30% of AGI with no capital gain; any shortfall in cash); "
        "'qcd' (a qualified charitable distribution from the person's traditional IRAs from age 70½, up to the "
        "year's limit: not income, counts toward the RMD, not deductible; cash before then); 'property' and "
        "'other' are deducted like cash.",
        core="Donation.donation_type",
    )
    qualified_charity: bool = spec_field(
        True,
        description="The recipient is a charity gifts to which can be deducted (in the U.S. an IRC §170(c) "
        "organization). False: a person or another cause, whose gifts no return deducts.",
        core="Donation.qualified_charity",
    )
    frequency_years: int = spec_field(
        1, description="Give every N years.", unit="years", core="Donation.frequency_years", ge=1, le=MAX_YEARS
    )
    start_year: Year | None = spec_field(
        None, description="First year (defaults to start).", unit="year", core="Donation.start_year"
    )
    end_year: Year | None = spec_field(
        None, description="Last year (defaults to model end).", unit="year", core="Donation.end_year"
    )


Giving = Annotated[Donation, Field(discriminator="kind")]


class Dependent(SpecModel):
    """A dependent other than a child: a qualifying relative such as a parent the person supports.
    Gives the credit for other dependents ($500) while the dependent's gross income is under the year's
    limit, and head of household to an unmarried supporter (a parent need not live with them)."""

    CORE_CLASS = "Dependent"

    id: Identifier | None = _id_field("dependent")
    name: str = spec_field(description="The dependent's name.", core="Dependent.name")
    relationship: Literal[
        "parent", "grandparent", "sibling", "adult_child", "other_relative", "member_of_household"
    ] = spec_field("parent", description="Relationship to the person.", core="Dependent.relationship")
    birth_year: Year | None = spec_field(None, description="Birth year.", unit="year", core="Dependent.birth_year")
    gross_income_annual: NonNegativeMoney = spec_field(
        0.0,
        description="The dependent's own gross income (Social Security does not count), in the person's currency "
        "(start-year terms).",
        unit="money/year",
        core="Dependent.gross_income_annual",
    )
    support_annual: NonNegativeMoney = spec_field(
        0.0,
        description="What the person spends supporting the dependent, in the person's currency (start-year "
        "terms; paid monthly).",
        unit="money/year",
        core="Dependent.support_annual",
    )
    lives_with: bool = spec_field(
        False,
        description="Lives with the person (needed for head of household unless a parent).",
        core="Dependent.lives_with",
    )


class EstimatedPayments(SpecModel):
    """Federal estimated tax payments (Form 1040-ES): fixed quarterly amounts or a safe-harbor policy."""

    CORE_CLASS = "EstimatedPayments"

    person: Identifier = spec_field(description="Who pays them.")
    quarterly: list[NonNegativeMoney] | NonNegativeMoney | None = spec_field(
        None,
        description="The four installments (April, June, September, January of the next year), or one amount each.",
        unit="money",
        core="EstimatedPayments.quarterly",
    )
    policy: Literal["safe_harbor", "current_year"] | None = spec_field(
        None,
        description="'safe_harbor': last year's tax (110% when last year's AGI was over $150,000); 'current_year': 90% "
        "of this year's tax, projected from the income and the deductible costs of the year so far; each less the "
        "withholding expected, a quarter per installment.",
        core="EstimatedPayments.policy",
    )
    prior_year_tax: NonNegativeMoney | None = spec_field(
        None,
        description="Last year's tax (Form 2210 line 8 base) for the first simulated year: the whole year's, also when "
        "the run starts mid-year; for two people who marry in that year, each one's own. A household saved during a run has "
        "that of its last return.",
        unit="money",
        core="EstimatedPayments.prior_year_tax",
    )
    prior_year_agi: NonNegativeMoney | None = spec_field(
        None, description="Last year's AGI (the 110% test).", unit="money", core="EstimatedPayments.prior_year_agi"
    )

    @model_validator(mode="after")
    def _one(self) -> "EstimatedPayments":
        if (self.quarterly is None) == (self.policy is None):
            raise ValueError("estimated_payments: give exactly one of quarterly or policy")
        if isinstance(self.quarterly, list) and len(self.quarterly) != 4:
            raise ValueError("estimated_payments.quarterly: four amounts (or one)")
        return self


class TaxBalance(SpecModel):
    """What is still to be settled of the last return a person filed: a balance due or a refund, until the month its country
    settles in (the U.S. and Canada: April)."""

    country: str = spec_field(description="The country of the return (ISO 3166-1 alpha-2).")
    due: NonNegativeMoney = spec_field(0.0, description="The balance still to pay.", unit="money")
    refund: NonNegativeMoney = spec_field(0.0, description="The refund still to come.", unit="money")


#: The filing status of an earlier U.S. return.
EarlierFilingStatus = Literal[
    "single",
    "married_filing_jointly",
    "married_filing_separately",
    "head_of_household",
    "qualifying_surviving_spouse",
]


class PastReturn(SpecModel):
    """What later years read of a U.S. return a person filed before the start."""

    _OMIT_WHEN_NONE = ("tax", "filing_status", "dependents", "retirement_distributions")

    year: Year = spec_field(description="The tax year.", unit="year")
    agi: float = spec_field(
        description="Adjusted gross income (Form 1040 line 11) of the return the person was on, with a spouse's on a joint "
        "one. Medicare's surcharges go by it two years later, and income-driven student loan payments the next year.",
        unit="money",
        core="USProfile.agi_history",
    )
    tax: NonNegativeMoney | None = spec_field(
        None,
        description="The year's tax for the next year's estimated tax (Form 2210 line 8).",
        unit="money",
        core="USProfile.full_year_tax",
    )
    filing_status: EarlierFilingStatus | None = spec_field(
        None, description="Its filing status; default: today's.", core="USProfile.earlier_filing_status"
    )
    dependents: Annotated[int, Field(ge=0, le=100)] | None = spec_field(
        None, description="How many dependents it claimed.", core="USProfile.return_households"
    )
    retirement_distributions: NonNegativeMoney | None = spec_field(
        None,
        description="The person's own withdrawals from retirement plans and IRAs that year, which lower the saver's credit for "
        "two years.",
        unit="money",
        core="USProfile.retirement_distribution_history",
    )


class CharitableCarryover(SpecModel):
    """Gifts of one year above its limits, still to be deducted (a U.S. return carries them five years)."""

    year: Year = spec_field(description="The year of the gift.", unit="year")
    cash: NonNegativeMoney = spec_field(0.0, description="In cash.", unit="money")
    property: NonNegativeMoney = spec_field(0.0, description="In appreciated property.", unit="money")


class TaxHistory(SpecModel):
    """What a person's earlier U.S. returns leave for later ones: amounts carried forward, and what later rules look back
    at."""

    _OMIT_WHEN_NONE = (
        "returns",
        "paid_during_year",
        "capital_loss",
        "net_operating_loss",
        "qualified_business_loss",
        "minimum_tax_credit",
        "charitable_gifts",
        "unrecovered_annuity_basis",
        "estate_exemption_used",
        "last_excluded_home_sale",
        "january_estimate",
        "american_opportunity_years",
    )

    returns: list[PastReturn] | None = spec_field(None, description="The returns of the last three years.")
    paid_during_year: Literal["withholding", "estimates"] | None = spec_field(
        None,
        description="How the person paid tax during an earlier year, for somebody who pays none that way now: tax withheld "
        "from the pay of a job that has ended, or estimated payments. The balance of each return is then settled in "
        "April. Unset: in the December of a year without withholding or estimates.",
        core="USProfile.paid_before_the_run",
    )
    capital_loss: NonNegativeMoney | None = spec_field(
        None,
        description="Capital losses carried to this year (Schedule D's carryover worksheet); a couple's may be on one of "
        "them.",
        unit="money",
        core="USProfile.capital_loss_carryforward",
    )
    net_operating_loss: NonNegativeMoney | None = spec_field(
        None,
        description="Net operating losses carried to this year.",
        unit="money",
        core="USProfile.net_operating_loss_carryforward",
    )
    qualified_business_loss: NonNegativeMoney | None = spec_field(
        None,
        description="Qualified business losses carried to this year (Form 8995 line 3).",
        unit="money",
        core="USProfile.qbi_loss_carryforward",
    )
    minimum_tax_credit: NonNegativeMoney | None = spec_field(
        None,
        description="Minimum tax credit carried to this year (Form 8801 line 26).",
        unit="money",
        core="USProfile.amt_credit_carryforward",
    )
    charitable_gifts: list[CharitableCarryover] | None = spec_field(
        None, description="Gifts above the yearly limits, by the year given.", core="USProfile.charitable_carryforwards"
    )
    unrecovered_annuity_basis: dict[Year, NonNegativeMoney] | None = spec_field(
        None,
        description="After-tax money that an annuity or a pension ending with a life had not paid back, by the year it is "
        "deducted in.",
        unit="money",
        core="USProfile.unrecovered_annuity_basis",
    )
    estate_exemption_used: NonNegativeMoney | None = spec_field(
        None,
        description="The part of the estate tax exemption that taxable gifts have used (Form 709).",
        unit="money",
        core="USProfile.estate_exemption_used",
    )
    last_excluded_home_sale: YearMonth | None = spec_field(
        None,
        description="The month (YYYY-MM) of the last sale of a home whose gain was excluded: another one's is not for two "
        "years.",
        core="USProfile.last_excluded_home_sale",
    )
    january_estimate: NonNegativeMoney | None = spec_field(
        None,
        description="For a start in January: last year's fourth estimated tax installment, paid that month.",
        unit="money",
        core="USProfile.estimated_q4",
    )
    american_opportunity_years: dict[str, Annotated[int, Field(ge=0, le=4)]] | None = spec_field(
        None,
        description="In how many years the American opportunity credit was claimed for each of the person's children, by the "
        "child's name: four at most.",
        unit="years",
        core="StudentRecord.aotc_years_claimed",
    )


class Child(SpecModel):
    """A child dependent: age-banded costs, the Child Tax Credit, 529 beneficiary.

    Unless overridden, a child costs the configured bands (childcare, school age, college; amounts in the
    'Child cost bands' table of docs/household-spec.md) on top of the person's ``spending``: spending
    excludes modeled child costs. The validator warns about every band a child gets by default.
    """

    CORE_CLASS = "Child"

    id: Identifier | None = _id_field("child")
    name: str = spec_field(description="Child's name.", core="Child.name")
    birth_year: Year = spec_field(
        description="Birth year (future years are planned births).", unit="year", core="Child.birth_year"
    )
    birth_month: Annotated[int, Field(ge=1, le=12)] | None = spec_field(
        None,
        description="Birth month (1-12). The cost bands, the college months and the end of care_expenses_annual "
        "follow the child's exact age: they change in the birthday month (care stops at the 13th birthday). "
        "Unset: January is assumed, so they change in January of the birthday year.",
        unit="month",
        core="Child.birth_month",
    )
    cost_override_annual: NonNegativeMoney | None = spec_field(
        None,
        description="This child's yearly cost while a dependent (birth to 18), in the parent's currency "
        "(start-year terms), instead of the configured childcare and school-age bands (see 'Child cost bands' "
        "below for their amounts). These costs are added on top of spending.amount_annual, which excludes modeled "
        "child costs: if the household budget already includes the child, set 0. Not counted as dependent care: "
        "use care_expenses_annual.",
        unit="money/year",
        core="Child.cost_annual",
    )
    college_cost_annual: NonNegativeMoney | None = spec_field(
        None,
        description="This child's yearly college cost (in the parent's currency, start-year terms) instead of the "
        "configured college band (see 'Child cost bands' below), paid from the child's 529 plans first. 0: no "
        "college costs.",
        unit="money/year",
        core="Child.college_cost_annual",
    )
    care_expenses_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Dependent care (after-school care, day camp) paid until the child's 13th birthday (the month "
        "of it with birth_month; January of that year without), on top of the age-band cost, in the parent's "
        "currency (start-year terms). The childcare band's cost (under 6) already counts as care expenses for the "
        "dependent care credit.",
        unit="money/year",
        core="Child.care_expenses_annual",
    )
    interest_annual: NonNegativeMoney = spec_field(
        0.0,
        description="The child's own interest income (a custodial account, not part of the household's "
        "balances), reported by the parents on Form 8814 (kiddie tax).",
        unit="money/year",
        core="Child.interest_annual",
    )
    dividends_annual: NonNegativeMoney = spec_field(
        0.0,
        description="The child's own qualified dividends (same as interest_annual).",
        unit="money/year",
        core="Child.dividends_annual",
    )


# --- Person-level policies -----------------------------------------------------------------------


class ContributionPlan(SpecModel):
    """A recurring contribution (``life_model.policies.ContributionPlan``)."""

    CORE_CLASS = "ContributionPlan"

    account: Identifier = spec_field(
        description="Target account id (a 401k, IRA, HSA, brokerage, 529, bank or fixed income)."
    )
    amount_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Amount per year in the account's currency, spread over the months.",
        unit="money/year",
        core="ContributionPlan.amount_annual",
    )
    max_out: bool = spec_field(
        False,
        description="Contribute the account's annual limit (instead of amount_annual / pay_pct).",
        core="ContributionPlan.amount_annual",
    )
    pay_pct: NonNegativePercent | None = spec_field(
        None,
        description="Percent of gross pay.",
        unit="percent",
        core="ContributionPlan.pct_of_pay",
        le=100,
        typical_above_one=True,
    )
    profit_pct: Annotated[float, Field(gt=0, le=100)] | None = spec_field(
        None,
        description="Percent of the net profit of the person's own business, which contributes it as the employer with "
        "December's profit. The account is the business's plan: in the U.S. a traditional_ira (a SEP) or the 401k whose "
        "job is the business (its profit sharing), at most 25, and the contribution is rate / (1 + rate) of net profit "
        "less half of SE tax (Pub. 560), within the year's limits. The contribution events change the person's own "
        "contributions, not this.",
        unit="percent",
        core="BusinessProfit.plan_contribution_percent",
        typical_above_one=True,
    )
    source: Literal["bank", "payroll"] = spec_field(
        "bank",
        description="'bank' (moved after the month's bills, never more than the bank holds) or 'payroll' (a 401k "
        "deferral, or a pre-tax HSA deferral).",
        core="ContributionPlan.source",
    )
    bucket: Literal["pretax", "roth", "after_tax"] | None = spec_field(
        None, description="For a 401k: which bucket (default pretax).", core="ContributionPlan.bucket"
    )
    months: Annotated[int, Field(ge=1, le=12)] | list[Annotated[int, Field(ge=1, le=12)]] = spec_field(
        12,
        description="Contribute in the first n months of each year (12: monthly), or in the listed months.",
        core="ContributionPlan.months",
    )
    start: Year | YearMonth | None = spec_field(
        None,
        description="First month of contributions (YYYY-MM, or a year: its January). Unset: from the start.",
        unit="YYYY-MM",
        core="ContributionPlan.start",
    )
    end: Year | YearMonth | None = spec_field(
        None,
        description="Last month of contributions, inclusive (YYYY-MM, or a year: its December). Unset: until an "
        "event stops or changes it, except a 529 plan for a child beneficiary, which stops the month before the "
        "child's college months start (set end to keep contributing through college).",
        unit="YYYY-MM",
        core="ContributionPlan.end",
    )
    until_age: AgeFloat | None = spec_field(
        None,
        description="Stop once the owner reaches this age: the last contribution is the month before that "
        "birthday. Exclusive with end.",
        unit="age",
        core="ContributionPlan.end",
    )

    @model_validator(mode="after")
    def _one_amount(self) -> "ContributionPlan":
        given = [self.amount_annual is not None, self.pay_pct is not None, self.profit_pct is not None, self.max_out]
        if sum(given) != 1:
            raise ValueError("give exactly one of amount_annual, pay_pct, profit_pct or max_out")
        if self.profit_pct is not None:
            timing = {"source", "bucket", "months", "start", "end", "until_age"}
            given_too = sorted(name for name in timing if getattr(self, name) != type(self).model_fields[name].default)
            if given_too:
                raise ValueError(f"profit_pct is contributed with each December's profit: leave out {given_too}")
        if self.end is not None and self.until_age is not None:
            raise ValueError("give end or until_age, not both")
        return self


class SavingsPolicy(SpecModel):
    """Surplus sweep above a cash floor, once a year after the taxes are paid: at the year end into a taxable
    account, at the start of the next year into a tax-advantaged account or 529 (within that year's room)."""

    CORE_CLASS = "SavingsPolicy"

    cash_floor: NonNegativeMoney = spec_field(
        description="Cash kept in the named source bank, or across the person's non-reserve bank accounts.",
        unit="money",
        core="SavingsPolicy.cash_floor",
    )
    sweep_to: Identifier = spec_field(
        description="Account receiving the surplus (brokerage, fixed income, bank, or a tax-advantaged account "
        "within its room).",
        core="SavingsPolicy.sweep_to",
    )
    source_bank: Identifier | None = spec_field(
        None,
        description="Opening bank account of the person that funds the sweep. It must be spendable.",
        core="SavingsPolicy.source_bank",
    )
    start_year: Year | None = spec_field(
        None, description="First transfer year, inclusive.", unit="year", core="SavingsPolicy.start_year"
    )
    end_year: Year | None = spec_field(
        None, description="Last transfer year, inclusive.", unit="year", core="SavingsPolicy.end_year"
    )

    @model_validator(mode="after")
    def _source_and_window(self) -> "SavingsPolicy":
        if self.source_bank == self.sweep_to:
            raise ValueError("A savings sweep needs distinct source and destination accounts")
        if self.start_year is not None and self.end_year is not None and self.end_year < self.start_year:
            raise ValueError("A savings sweep cannot end before it starts")
        return self


class RothConversion(SpecModel):
    """A standing Roth conversion every December before the year's taxes."""

    CORE_CLASS = "RothConversionPolicy"

    fill_bracket_pct: Percent | None = spec_field(
        None,
        description="Convert enough to fill the return's ordinary taxable income to the top of this bracket (12, "
        "22, ...).",
        unit="percent",
        core="RothConversionPolicy.fill_bracket_pct",
        fraction_up_to=1,
    )
    amount_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Or convert this many dollars a year.",
        unit="money/year",
        core="RothConversionPolicy.amount_annual",
    )
    source: Identifier | None = spec_field(
        None, description="Source account id (a traditional IRA, or a 401k in plan); default every traditional IRA."
    )
    target: Identifier | None = spec_field(None, description="Roth IRA id (default the first, opened if needed).")
    until_age: Age | None = spec_field(None, description="Stop converting once the person reaches this age.")

    @model_validator(mode="after")
    def _one_of(self) -> "RothConversion":
        if (self.fill_bracket_pct is None) == (self.amount_annual is None):
            raise ValueError("give exactly one of fill_bracket_pct or amount_annual")
        return self


class SelfEmployment(SpecModel):
    """A business of the person's own (``kind: self_employed`` in ``jobs``): a sole proprietorship, built as
    a ``Job`` paying ``BusinessProfit``. A person has at most one.

    The net profit (gross receipts less expenses) is paid to the bank like wages, taxed as Schedule C income
    with self-employment tax (Schedule SE, sharing the Social Security wage base with W-2 wages), half of it
    deducted, the SEP / solo 401(k) contribution deducted, and the qualified business income deduction.
    Nothing is withheld from the profit: the household's ``estimated_payments`` prepay its tax, and any balance is
    paid when the year's tax is settled.
    A ``kind: 401k`` account whose ``job`` is this entry's ``id`` is a solo 401(k). What the business contributes to
    its owner's plan is a ``contribution_plans`` entry with ``profit_pct``.
    """

    CORE_CLASS = "Job + Salary + BusinessProfit"

    kind: Literal["self_employed"]
    id: Identifier | None = _id_field("business (a solo 401k account names it as its job)")
    business: str = spec_field(description="Business name.", core="Job.company")
    net_profit_annual: NonNegativeMoney | None = spec_field(
        None,
        description="Schedule C net profit (line 31). Give it, or gross_receipts_annual and expenses_annual.",
        unit="money/year",
        core="Salary.base",
    )
    gross_receipts_annual: NonNegativeMoney | None = spec_field(
        None, description="Gross receipts (Schedule C line 1).", unit="money/year", core="Salary.base"
    )
    expenses_annual: NonNegativeMoney = spec_field(
        0.0,
        description="Business expenses (Schedule C line 28); they grow with the receipts.",
        unit="money/year",
        core="BusinessProfit.expenses_annual",
    )
    growth_pct: GrowthPct = spec_field(
        0.0,
        description="Yearly growth of the receipts; 'economy' follows wage growth.",
        unit="percent",
        fraction_up_to=0.25,
    )
    sstb: bool = spec_field(
        False, description="A specified service trade or business (§199A(d)(2)).", core="BusinessProfit.sstb"
    )

    @model_validator(mode="after")
    def _profit_or_receipts(self) -> "SelfEmployment":
        if (self.net_profit_annual is None) == (self.gross_receipts_annual is None):
            raise ValueError("give either net_profit_annual, or gross_receipts_annual (with expenses_annual)")
        if self.net_profit_annual is not None and self.expenses_annual:
            raise ValueError("expenses_annual goes with gross_receipts_annual, not net_profit_annual")
        return self

    @property
    def receipts(self) -> float:
        return self.net_profit_annual if self.net_profit_annual is not None else float(self.gross_receipts_annual or 0)


def _work_kind(item: Any) -> str:
    """Which model an item of ``jobs`` is: ``self_employed`` by its ``kind``, else a W-2 job."""
    kind = item.get("kind") if isinstance(item, dict) else getattr(item, "kind", None)
    return "self_employed" if kind == "self_employed" else "job"


#: An item of ``people[].jobs``: a W-2 :class:`Job` (no ``kind``), or a :class:`SelfEmployment`.
Work = Annotated[
    Annotated[Job, Tag("job")] | Annotated[SelfEmployment, Tag("self_employed")], Discriminator(_work_kind)
]


# --- People --------------------------------------------------------------------------------------


class Residence(SpecModel):
    """Where a person lives from a month on, in any country: {from: YYYY-MM, country: XX, <region field>: ...}, an item
    of people[].residency. The region goes in the country's own field (see Countries); another country's is an error."""

    # ``_assemble`` adds each country's region field.
    _KEYS = {"from_": "from"}
    _OMIT_WHEN_NONE = ("from_", "country")

    from_: YearMonth | None = spec_field(
        None,
        alias="from",
        description="The month the residence starts (YYYY-MM). Only the first residence may leave it out: the person "
        "already lives there when the run starts.",
        unit="YYYY-MM",
    )
    country: str | None = spec_field(
        None,
        description="Country of residence (ISO 3166-1 alpha-2); unset is meta.default_country (the United States unless "
        "set), and unset with 'state' is the United States, whose region field is 'state'. A U.S. state with another "
        "country is an error.",
        core="Person.country",
    )

    @model_validator(mode="after")
    def _names_a_place(self) -> "Residence":
        if self.country is None and not _fragments.region_values(self):
            fields = ", ".join(("country", *_fragments.region_fields()))
            raise ValueError(f"a residence needs a place: give one of {fields}")
        return self


class PriorResidence(SpecModel):
    """How long a person lived in a country before the run. A residence-based pension counts these years (Canada's Old
    Age Security)."""

    country: str = spec_field(description="ISO 3166-1 alpha-2 country code (uppercase).")
    years: float = spec_field(
        description="Years lived there after age 18 and before the first simulated month.",
        unit="years",
        ge=0,
        le=MAX_YEARS,
    )


class Citizenship(SpecModel):
    """A citizenship, or a permanent residence (a U.S. green card), held from a month on."""

    _KEYS = {"from_": "from"}

    country: str = spec_field(description="ISO 3166-1 alpha-2 country code (uppercase).", core="Citizenship.country")
    kind: Literal["citizen", "permanent_resident"] = spec_field(
        "citizen", description="A citizenship, or a permanent residence.", core="Citizenship.kind"
    )
    from_: YearMonth | None = spec_field(
        None,
        alias="from",
        description="The month it is acquired (naturalization); unset: held from before the run.",
        unit="YYYY-MM",
        core="Citizenship.start",
    )


class Person(SpecModel):
    """A person and everything they own."""

    CORE_CLASS = "Person"
    _OMIT_WHEN_NONE = (
        "residency",
        "citizenship",
        "birth_day",
        "prior_residence",
        "account_order",
        "main_home_sold_in",
        "tax_balances",
        "tax_history",
    )

    id: Identifier = spec_field(description="Unique person id (referenced by relationships, events, trusts).")
    name: str = spec_field(description="Display name.", core="Person.name")
    age: Age = spec_field(
        description="Age (completed years) in the first simulated month (meta.start, else January of start_year). "
        "Without birth the birth month is taken to be January, so the person is age for the rest of the first "
        "year and age + 1 the year after.",
        unit="age",
        core="Person.age",
    )
    birth: YearMonth | None = spec_field(
        None,
        description="Birth month (YYYY-MM) for exact ages: 59.5, the retirement month, Social Security and "
        "Medicare start in the right month. Must agree with age. When missing, January is assumed (the "
        "validator warns).",
        unit="YYYY-MM",
        core="Person.birth",
    )
    birth_day: int | None = spec_field(
        None,
        description="Day of the month of birth (needs birth). A person attains an age the day before the birthday: "
        "Social Security retirement benefits can start in the first month the person is 62 throughout, the birth "
        "month for a birthday on the 1st or 2nd, else the month after (unset: the month after); a birthday on the 1st "
        "reaches full retirement age and 70 a month before the birth month, and January 1st takes the previous birth "
        "year's full retirement age. Medicare starts a month earlier for a birthday on the 1st, and a U.S. return counts "
        "a person born on January 1st as 65 the year before.",
        core="Person.birth_day",
        ge=1,
        le=31,
    )
    gender: Literal["male", "female", "other"] = spec_field(
        "other", description="Gender at birth for the mortality table ('other' blends).", core="Person.gender"
    )
    retirement_age: AgeFloat = spec_field(
        description="Age at which every job stops.", unit="age", core="Person.retirement_age"
    )
    residency: list[Residence] | None = spec_field(
        None,
        description="Where the person lives, in order: the residence when the run starts, then each move, such as "
        "[{state: CA}, {from: 2027-07, state: NY}]. Before the first 'from' (and without residency) the person lives "
        "in meta.default_state or meta.default_country. A year with a move files part-year state returns: wages by the "
        "months worked in each state, other income by residence when received.",
        core="Person.residency",
    )
    prior_residence: list[PriorResidence] | None = spec_field(
        None,
        description="Years lived in each country before the run, one entry a country.",
        core="Person.prior_residence",
    )
    citizenship: list[str | Citizenship] | None = spec_field(
        None,
        description="Citizenships: country codes, or {country, kind, from} entries. Unset: a citizen of the first "
        "residence country only (the validator warns when the household involves more than one country).",
        core="Person.citizenships",
    )
    mortality: Literal["immortal", "stochastic", "fixed_age"] = spec_field(
        "immortal", description="How death is decided each year.", core="Person.mortality_mode"
    )
    death_age: Age | None = spec_field(
        None, description="Age of death for mortality 'fixed_age'.", unit="age", core="Person.death_age"
    )
    spending: Spending | None = spec_field(
        None,
        description="This person's living spending. Spending is per person and adds across the household: the "
        "household's budget is the sum of every person's amount_annual, so give the whole household budget on one "
        "spouse (and leave the other spouse's spending out, or 0) or split it between them, never the full "
        "budget on each. Required for a person without a spouse (relationships.marriages) whose spending holds "
        "the budget; a spouse who leaves it out spends nothing of their own.",
    )
    jobs: list[Work] = spec_field(
        default_factory=list,
        description="The person's work: W-2 jobs, and a business of their own (kind: self_employed).",
    )
    accounts: list["Account"] = spec_field(default_factory=list, description="Accounts, discriminated by 'kind'.")
    debts: list[Debt] = spec_field(
        default_factory=list, description="Debts (car, student, credit_card, heloc, bridge_line, unpaid_bills_debt)."
    )
    housing: list[Housing] = spec_field(
        default_factory=list,
        description="Homes and rentals. The first home is the main one: the U.S. return excludes the gain on a sale of the "
        "main home only, and with more than two homes deducts mortgage interest on the main one and one other. A home "
        "bought within a year before or after the main one is sold takes its place.",
    )
    insurance: list[Insurance] = spec_field(default_factory=list, description="Insurance policies.")
    public_pensions: list["PublicPension"] = spec_field(
        default_factory=list,
        description="The person's standing in each public pension program they have contributed to or lived under, "
        "discriminated by 'program'; one entry a program, kept wherever they live.",
    )
    healthcare: Healthcare | None = spec_field(None, description="Opt-in healthcare cost agents.")
    giving: list[Giving] = spec_field(default_factory=list, description="Charitable giving.")
    children: list[Child] = spec_field(default_factory=list, description="Child dependents.")
    dependents: list[Dependent] = spec_field(
        default_factory=list, description="Dependents other than children (e.g. a supported parent)."
    )
    account_order: list[Identifier] | None = spec_field(
        None,
        description="The ids of accounts, or debts, of one kind in the order they are drawn or paid, where it is not that of "
        "their ids: in a household saved during a run, one that was inherited or opened since comes after those there were. "
        "It names all of a kind.",
        core="ModelRegistries.arrange",
    )
    main_home_sold_in: YearMonth | None = spec_field(
        None,
        description="The month (YYYY-MM) the person's main home was sold, in the year before the start: a home bought within a year "
        "of it takes its place as the main one.",
        core="Person.main_home_sold_in",
    )
    tax_balances: list[TaxBalance] | None = spec_field(
        None,
        description="The balance due or the refund of the last return, by country, for a start before it is settled.",
        core="Person.tax_balances",
    )
    tax_history: TaxHistory | None = spec_field(
        None,
        description="What the person's earlier U.S. returns leave for later ones: income that later rules look back at, "
        "losses and credits carried forward.",
        core="USProfile",
    )
    contribution_plans: list[ContributionPlan] | None = spec_field(
        None,
        description="Recurring contributions (person.add_contribution_plan), the most important first: each month those paid "
        "from the bank are made in the order listed, while the month's spendable cash lasts, and what is left of a yearly "
        "limit that two of them share (a traditional and a Roth IRA). Two spouses whose cash cannot pay for all their plans "
        "each use their own money first and divide a joint account by what each still wants, up to what its account can take. "
        "Plans never use the cash that the year's tax still owed needs: when that leaves less than the two would take, both "
        "take the same part of it. Money to be kept from the plans needs a bank account with reserve: true. One plan an "
        "account (and bucket of a 401k).",
        core="ContributionPlan",
    )
    savings_policy: SavingsPolicy | None = spec_field(
        None, description="Surplus sweep above a cash floor (person.savings_policy).", core="SavingsPolicy"
    )
    roth_conversion: RothConversion | None = spec_field(
        None,
        description="A standing yearly Roth conversion (person.roth_conversion_policy).",
        core="RothConversionPolicy",
    )

    @model_validator(mode="before")
    @classmethod
    def _account_kinds(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("accounts"), list):
            return {**data, "accounts": [_string_kind(item) for item in data["accounts"]]}
        return data

    @model_validator(mode="after")
    def _death_age(self) -> "Person":
        if self.mortality == "fixed_age" and self.death_age is None:
            raise ValueError("mortality 'fixed_age' needs death_age")
        return self

    @model_validator(mode="after")
    def _one_entry_a_program(self) -> "Person":
        seen: set[str] = set()
        for entry in self.public_pensions:
            if entry.program in seen:
                raise PydanticCustomError(
                    "duplicate_public_pension",
                    "public_pensions has two {program} entries: give one entry a program",
                    {"program": entry.program},
                )
            seen.add(entry.program)
        return self

    @model_validator(mode="after")
    def _one_business(self) -> "Person":
        if sum(isinstance(job, SelfEmployment) for job in self.jobs) > 1:
            raise ValueError("jobs has two self_employed entries: a person has at most one (add their profits)")
        return self

    @model_validator(mode="after")
    def _residency_in_order(self) -> "Person":
        starts = [place.from_ for place in self.residency or ()]
        for k, start in enumerate(starts[1:], start=1):
            if start is None:
                raise ValueError(f"residency[{k}] needs a 'from': only the first residence may leave it out")
            before = starts[k - 1]
            if before is not None and start <= before:
                raise ValueError(f"residency[{k}] starts in {start}, not after the one before it ({before})")
        return self

    @model_validator(mode="after")
    def _one_prior_residence_a_country(self) -> "Person":
        countries = [entry.country for entry in self.prior_residence or ()]
        if len(countries) != len(set(countries)):
            raise ValueError("prior_residence has two entries for one country: add their years")
        return self

    @property
    def wage_jobs(self) -> "list[tuple[int, Job]]":
        """The W-2 jobs of ``jobs``, each with its index there."""
        return [(k, job) for k, job in enumerate(self.jobs) if isinstance(job, Job)]

    @property
    def business(self) -> "tuple[int, SelfEmployment] | None":
        """The self-employed entry of ``jobs`` with its index there, or None."""
        return next(((k, job) for k, job in enumerate(self.jobs) if isinstance(job, SelfEmployment)), None)

    def public_pension(self, program: str) -> Any:
        """The person's ``public_pensions`` entry for ``program``, or None."""
        return next((entry for entry in self.public_pensions if entry.program == program), None)


# --- Relationships -------------------------------------------------------------------------------


class Marriage(SpecModel):
    """A marriage. The first spouse listed is the head of the joint tax unit."""

    _OMIT_WHEN_NONE = ("month",)

    spouses: tuple[Identifier, Identifier] = spec_field(description="The two person ids; the first is the head.")
    year: Year | None = spec_field(
        None,
        description="Year married. Unset or <= start_year: married from the start. Later years become a 'marry' event. "
        "In the U.S. a Social Security spousal_benefit starts no sooner than a year after the wedding.",
        unit="year",
    )
    month: Annotated[int, Field(ge=1, le=12)] | None = spec_field(
        None,
        description="The month of the wedding in year (1-12), for one from before the run or in its first month; a later "
        "wedding with a month is a 'marry' event. Unset: January.",
        unit="month",
    )


class Widowed(SpecModel):
    """A marriage that ended with a spouse's death before the run (the spouse is not one of ``people``). In the U.S. the
    survivor files as a qualifying surviving spouse for the two following years while a dependent child lives with
    them, and gets a widow(er)'s Social Security benefit on the record that ``public_pensions`` gives."""

    _OMIT_WHEN_NONE = ("month", "birth", "birth_day", "public_pensions", "remarried_until")

    person: Identifier = spec_field(description="The surviving spouse.")
    year: Year = spec_field(
        description="The year the spouse died: at the latest the run's first, which then starts without them whatever the month.",
        unit="year",
        core="Person.spouse_death_year",
    )
    month: Annotated[int, Field(ge=1, le=12)] | None = spec_field(
        None,
        description="The month the spouse died (1-12). In the U.S. the main home sold up to two years after the death still "
        "gets a couple's $500,000 exclusion; without the month the two years count from January.",
        unit="month",
        core="Person.spouse_death_month",
    )
    birth: YearMonth | None = spec_field(
        None,
        description="The late spouse's birth month (YYYY-MM), which public_pensions needs.",
        core="LateSpouse.birth",
    )
    birth_day: Annotated[int, Field(ge=1, le=31)] | None = spec_field(
        None, description="The late spouse's day of birth (1-31).", core="LateSpouse.birth_day"
    )
    public_pensions: list["PublicPension"] | None = spec_field(
        None,
        description="The late spouse's own public pension, on whose record the survivor is paid: a social_security entry, "
        "as the person's own would be written, with the earnings_history to the death or a pia_override_monthly in the "
        "dollars of the year of the death, and the claim_age if the benefit had started. The survivor's own entry has "
        "their survivor_claim_age.",
        core="SocialSecurity.survivor_benefits",
    )
    remarried_until: YearMonth | None = spec_field(
        None,
        description="The last month (YYYY-MM) of a later marriage made before 60 that has ended: the widow(er)'s benefit is "
        "not paid while such a marriage lasts.",
        core="SurvivorBenefit.start_period",
    )

    @model_validator(mode="after")
    def _born(self) -> "Widowed":
        if self.birth is None and (self.public_pensions or self.birth_day is not None):
            raise ValueError("a late spouse's public_pensions and birth_day need their birth (YYYY-MM)")
        return self


class FinalReturn(SpecModel):
    """Somebody who died in the first year before the start, for a household that starts part-way through it: their last
    return is still to be settled in December, by whoever settles their estate."""

    died: YearMonth = spec_field(description="The month of the death (YYYY-MM).", core="Person.death_period")
    settled_by: Identifier = spec_field(
        description="Who settles the return: the surviving spouse, else the heir.", core="Person.final_returns"
    )
    spouse: Identifier | None = spec_field(
        None,
        description="Their spouse at the death: one of the people, or somebody else in the list who died later in the year. In "
        "the U.S. the two file a joint return for the year.",
        core="Person.deceased_spouse_this_year",
    )
    person: "Person" = spec_field(
        description="The person, with their year_to_date and tax_history. What they had is the heir's already, so they have "
        "no accounts, jobs or budget here; giving, insurance and healthcare hold what they gave and paid this year."
    )


class Relationships(SpecModel):
    """Relationships between people."""

    _OMIT_WHEN_NONE = ("widowed", "final_returns")

    marriages: list[Marriage] = spec_field(default_factory=list, description="Marriages.")
    widowed: list[Widowed] | None = spec_field(None, description="Spouses who died before the run.")
    final_returns: list[FinalReturn] | None = spec_field(
        None, description="People who died in the first year before the start, whose returns are still to be settled."
    )


# --- Events --------------------------------------------------------------------------------------


class EventBase(SpecModel):
    """Common event fields."""

    #: The field with the id of the item the event acts on, when it does so for whoever has the item by then, after its
    #: person's death too. None: the event is its person's own act, and nothing happens after their death.
    ACTS_ON: ClassVar[str | None] = None

    id: Identifier | None = spec_field(None, description="Event id (needed to anchor relative events).")
    at: At = spec_field(description="When the event happens: {year}, {age} or {relative: {after, years}}.")
    person: Identifier = spec_field(description="Person the event applies to.")
    name: str | None = spec_field(None, description="Description shown in the event list.")


class MarryEvent(EventBase):
    """Marry another person in the household (``person`` becomes the head)."""

    action: Literal["marry"]
    spouse: Identifier = spec_field(description="Person id of the spouse.")


class DivorceEvent(EventBase):
    """Divorce from a spouse in the household."""

    NOT_YET_SUPPORTED = "divorce is not modeled"

    action: Literal["divorce"]
    spouse: Identifier = spec_field(description="Person id of the spouse.")


class RetireEvent(EventBase):
    """Retire: every job stops and the retirement age becomes the current age."""

    action: Literal["retire"]


class ChangeJobEvent(EventBase):
    """Change a job: new salary, stop (quit / layoff with optional severance), or start a new job."""

    action: Literal["change_job"]
    job: Identifier | None = spec_field(None, description="Id of the existing job to change or stop.")
    salary_annual: NonNegativeMoney | None = spec_field(None, description="New base salary.", unit="money/year")
    stop: bool = spec_field(False, description="Stop the job (quit or layoff).")
    severance: NonNegativeMoney = spec_field(
        0.0, description="One-time severance paid as wages on stopping.", unit="money"
    )
    new_job: Job | None = spec_field(None, description="A job that starts at this time.")


class MoveEvent(EventBase):
    """Move: change state (or country) of residence. What happens to the homes is its own event (``sell_home``,
    ``buy_home``, ``end_rental``, ``start_rental``). A move to another country also runs the move's country rules
    (departure and arrival, account eligibility, the health system, the spending budget's currency, jobs that end or
    stay remote; see Countries)."""

    _OMIT_WHEN_NONE = ("country", "new_spending")

    action: Literal["move"]
    country: str | None = spec_field(
        None,
        description="New country of residence (ISO 3166-1 alpha-2; applies to the person and their spouse); unset "
        "with 'state' is the United States, unset with another region field meta.default_country. Its region goes in "
        "its own field (see Countries).",
    )
    new_spending: Spending | None = spec_field(
        None,
        description="On a move to another country: the mover's new living spending, in the new country's currency "
        "(replacing their budget; the spouse's is converted). Unset, the budget is converted at that month's "
        "exchange rate (the validator warns) and grows with the new currency's inflation after the move.",
        core="Person.move",
    )


ClosingMoney = Annotated[NonNegativeMoney, Field(multiple_of=0.01, allow_inf_nan=False)]


class HomeCashFunding(SpecModel):
    """Size a purchase from available bank cash after protecting cash and paying costs."""

    closing_costs: ClosingMoney = spec_field(
        description="Total cash cost of closing. For a buyer taxed by Canada, and not by the U.S. too, it joins the "
        "home's cost: leave out prepaid property tax and the costs of the mortgage.",
        unit="money",
    )
    cash_floor: ClosingMoney = spec_field(description="Bank cash to retain at closing.", unit="money")
    minimum_down_payment: ClosingMoney = spec_field(description="Minimum cash down payment.", unit="money")
    mortgage_limit: ClosingMoney = spec_field(description="Maximum financing available at closing.", unit="money")
    rate_pct: NonNegativePercent = spec_field(
        description="Mortgage APR for the new loan.", unit="percent", fraction_up_to=0.25
    )
    rate_compounding: MortgageRateCompounding = spec_field(
        "monthly", description="Compounding of the quoted rate (semiannual quotes convert to the monthly equivalent)."
    )
    term_years: int = spec_field(description="Mortgage amortization in years.", unit="years", ge=1, le=MAX_YEARS)
    cash_pct: Annotated[float, Field(ge=0, le=100)] = spec_field(
        100.0,
        description="Percent of the bank cash left after the closing costs, cash_floor and the year's unpaid tax to put "
        "down (not a percent of the price). minimum_down_payment is put down in any case.",
        unit="percent",
        fraction_up_to=1,
    )
    extra_down_payment: ClosingMoney = spec_field(
        0.0, description="Cash to put down on top of cash_pct, subject to available funds.", unit="money"
    )
    pmi: bool = spec_field(
        True,
        description="False: the new loan carries no private mortgage insurance (lender-paid).",
        core="Mortgage.pmi",
    )
    pmi_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="The new loan's PMI premium, in the home's currency (instead of the configured rate times the "
        "balance). It ends as a mortgage's pmi_monthly does.",
        unit="money/month",
        core="Mortgage.pmi_monthly",
    )


class BuyHomeEvent(EventBase):
    """Buy a home: the down payment and closing costs are paid from the household's accounts. The mortgage's first
    payment is in the month after."""

    action: Literal["buy_home"]
    home: Home = spec_field(description="The home bought, with the mortgage that pays for the rest of the price.")
    down_payment: NonNegativeMoney | None = spec_field(
        None,
        description="Down payment, in the home's currency: with the mortgage it adds up to the price. Unset: the price "
        "less the mortgage, so all of it without one. State it for a loan that also pays its own upfront fee: the loan is "
        "then larger than the rest of the price by the fee.",
        unit="money",
        core="HomePurchase.down_payment",
    )
    closing_cost_pct: NonNegativePercent | None = spec_field(
        None,
        description="Closing costs, percent of the price (configured default when unset). For a buyer taxed by Canada, "
        "and not by the U.S. too, they join the home's cost: leave out prepaid property tax and the costs of the mortgage.",
        unit="percent",
        core="HomePurchase.closing_cost_pct",
        fraction_up_to=0.1,
    )
    cash_funding: HomeCashFunding | None = spec_field(
        None, description="Optional rule that sets the down payment, closing costs and mortgage from bank cash."
    )

    @model_validator(mode="after")
    def _check_cash_funding(self) -> "BuyHomeEvent":
        funding = self.cash_funding
        if funding is None:
            return self
        if self.down_payment or self.home.mortgage is not None or self.closing_cost_pct is not None:
            raise ValueError("cash_funding supplies down_payment, closing_cost_pct and home.mortgage")
        price = Decimal(str(self.home.purchase_price))
        if not price.is_finite() or price <= 0 or price != price.quantize(Decimal("0.01")):
            raise ValueError("A cash-funded purchase needs a positive price in whole cents")
        if funding.minimum_down_payment > price:
            raise ValueError("minimum_down_payment cannot exceed the purchase price")
        if self.home.current_value not in (None, self.home.purchase_price):
            raise ValueError("The home value at a cash-funded closing must match the purchase price")
        return self


class SellHomeEvent(EventBase):
    """Sell a home: pay off the mortgage, realize the equity, tax the gain above the exclusion (in the U.S.
    for the main home only)."""

    ACTS_ON: ClassVar[str | None] = "home"

    action: Literal["sell_home"]
    home: Identifier = spec_field(description="Id of the home.")
    selling_cost_pct: NonNegativePercent | None = spec_field(
        None, description="Selling costs (configured default when unset).", unit="percent", fraction_up_to=0.25
    )


class StartRentalEvent(EventBase):
    """Start renting a home."""

    action: Literal["start_rental"]
    rental: Rental = spec_field(description="The rental that starts.")


class EndRentalEvent(EventBase):
    """Stop renting a home."""

    ACTS_ON: ClassVar[str | None] = "rental"

    action: Literal["end_rental"]
    rental: Identifier = spec_field(description="Id of the rental that ends.")


class OneTimeExpenseEvent(EventBase):
    """A one-time expense added to that year's spending."""

    action: Literal["one_time_expense"]
    amount: NonNegativeMoney = spec_field(description="Amount (one time).", unit="money")


class RecurringExpenseEvent(EventBase):
    """An expense added every year from ``at`` through ``until`` (inclusive).

    The calendar day must exist in each year the expense runs. A February 29 expense can run
    once when its recurrence ends in the starting year.
    """

    action: Literal["recurring_expense"]
    amount_annual: NonNegativeMoney = spec_field(description="Amount per year.", unit="money/year")
    until: At | None = spec_field(
        None, description="Last year (inclusive, whatever the month); the end of the simulation when unset."
    )


class ChangeSpendingEvent(EventBase):
    """Change base spending: a new annual amount, or a percent change."""

    action: Literal["change_spending"]
    amount_annual: NonNegativeMoney | None = spec_field(None, description="New base spending.", unit="money/year")
    change_pct: Percent | None = spec_field(
        None, description="Percent change (-20 = cut by a fifth).", unit="percent", typical_above_one=True
    )

    @model_validator(mode="after")
    def _one_of(self) -> "ChangeSpendingEvent":
        if (self.amount_annual is None) == (self.change_pct is None):
            raise ValueError("change_spending needs exactly one of amount_annual or change_pct")
        return self


class AddAccountEvent(EventBase):
    """Open an account."""

    action: Literal["add_account"]
    account: "Account" = spec_field(description="The account opened.")

    @model_validator(mode="before")
    @classmethod
    def _account_kind(cls, data: Any) -> Any:
        if isinstance(data, dict) and "account" in data:
            return {**data, "account": _string_kind(data["account"])}
        return data


class ReserveCashEvent(EventBase):
    """Move cash from an owned bank into an earmark until its scheduled release."""

    ACTS_ON: ClassVar[str | None] = "bank"

    action: Literal["reserve_cash"]
    bank: Identifier = spec_field(description="Id of the owner's funding bank.")
    amount: NonNegativeMoney = spec_field(
        description="Cash to earmark (less when the bank's cash after the year's unpaid tax falls short).",
        unit="money",
        gt=0,
        allow_inf_nan=False,
    )
    release_on: date = spec_field(description="Release date in a later month, before ordinary events that day.")
    interest_pct: NonNegativePercent = spec_field(
        0.0,
        description=(
            "Annual interest rate accrued using actual days/365 (compounded at calendar month ends and "
            "booked through release_on); taxed as ordinary interest."
        ),
        unit="percent",
        allow_inf_nan=False,
    )

    @model_validator(mode="after")
    def _release_after_funding(self) -> "ReserveCashEvent":
        if self.at.year is None or self.at.month is None or self.at.day is None:
            raise ValueError("reserve_cash needs an explicit calendar day")
        if (self.release_on.year, self.release_on.month) <= (self.at.year, self.at.month):
            raise ValueError("release_on must be in a later month than funding")
        return self


class ContributeEvent(EventBase):
    """A one-time contribution from the bank into an account.

    Tax-advantaged accounts take at most their remaining annual room (the rest stays in the bank);
    the tax treatment is whatever the account's own ``contribute()`` applies. Recurring
    contributions are ``contribution_plans``.
    """

    action: Literal["contribute"]
    account: Identifier = spec_field(description="Target account id.")
    amount: NonNegativeMoney = spec_field(description="Amount (one time), in the account's currency.", unit="money")


class StopContributionEvent(EventBase):
    """Stop the person's recurring contributions into an account from this month: its contribution plans
    (for a 401k, the bucket's plan, or every bucket when unset) are removed, and a 401k's deferral percent for
    the bucket (or every bucket) drops to 0."""

    action: Literal["stop_contribution"]
    account: Identifier = spec_field(description="Account id (one of the person's accounts).")
    bucket: Literal["pretax", "roth", "after_tax"] | None = spec_field(
        None, description="For a 401k: which bucket (unset: every bucket)."
    )


class ChangeContributionEvent(EventBase):
    """Change (or start) the person's recurring contribution into an account from this month: its plan for
    the account (and 401k bucket; with ``source``, its plan from that source) gets the new amount; without one a plan
    starts (a 401k: payroll deferral; other accounts: from the bank, or from payroll with ``source: payroll`` for an
    HSA)."""

    _OMIT_WHEN_NONE = ("source",)

    action: Literal["change_contribution"]
    account: Identifier = spec_field(description="Account id (one of the person's accounts).")
    bucket: Literal["pretax", "roth", "after_tax"] | None = spec_field(
        None, description="For a 401k: which bucket (default pretax)."
    )
    amount_annual: NonNegativeMoney | None = spec_field(
        None, description="New amount per year, in the account's currency.", unit="money/year"
    )
    pay_pct: NonNegativePercent | None = spec_field(
        None, description="New percent of gross pay.", unit="percent", le=100, typical_above_one=True
    )
    max_out: bool = spec_field(False, description="Contribute the account's annual limit.")
    source: Literal["bank", "payroll"] | None = spec_field(
        None,
        description="Which plan the event changes or starts: 'payroll' (an HSA: a pre-tax payroll deferral, as a "
        "contribution_plans entry with source: payroll; the person needs a W-2 job) or 'bank'. Unset: the account's "
        "plan whatever its source, or a new one from payroll for a 401k and from the bank otherwise.",
        core="ContributionPlan.source",
    )

    @model_validator(mode="after")
    def _one_amount(self) -> "ChangeContributionEvent":
        if sum([self.amount_annual is not None, self.pay_pct is not None, self.max_out]) != 1:
            raise ValueError("give exactly one of amount_annual, pay_pct or max_out")
        return self


class ConvertToRothEvent(EventBase):
    """Convert pre-tax money to a Roth IRA (``life_model.policies.convert_to_roth``): pro rata to the traditional
    IRAs' Form 8606 basis, the taxable part is ordinary income this year (no 10% additional tax). A
    ``fill_bracket_pct`` conversion happens in December of the event's year (it needs the year's income)."""

    action: Literal["convert_to_roth"]
    amount: NonNegativeMoney | None = spec_field(None, description="Amount converted.", unit="money")
    fill_bracket_pct: Percent | None = spec_field(
        None,
        description="Or convert enough to fill ordinary taxable income to the top of this bracket.",
        unit="percent",
        fraction_up_to=1,
    )
    source: Identifier | None = spec_field(
        None,
        description="Source account id (a traditional IRA, or a 401k: an in-plan rollover); default every "
        "traditional IRA.",
    )
    target: Identifier | None = spec_field(None, description="Roth IRA id (default the first, opened if needed).")

    @model_validator(mode="after")
    def _one_of(self) -> "ConvertToRothEvent":
        if (self.amount is None) == (self.fill_bracket_pct is None):
            raise ValueError("convert_to_roth needs exactly one of amount or fill_bracket_pct")
        return self


class RefinanceEvent(EventBase):
    """Refinance a mortgage (``debt`` is the home's id) or a car or student loan: a new loan
    for the balance (plus any cash-out, and the costs when financed) at the new rate and term. A mortgage
    refinance without ``rate_pct`` takes the economy's market mortgage rate of the event's month
    (``economy.mortgage_rate``)."""

    _OMIT_WHEN_NONE = ("rate_pct", "pmi", "upfront_insurance", "upfront_insurance_kind")

    ACTS_ON: ClassVar[str | None] = "debt"

    action: Literal["refinance"]
    debt: Identifier = spec_field(description="Id of the home (its mortgage) or of the car / student loan.")
    rate_pct: NonNegativePercent | None = spec_field(
        None,
        description="New APR. Unset for a mortgage: the economy's market mortgage rate in the event's month "
        "(rounded to a thousandth of a percent); a car or student loan needs one.",
        unit="percent",
        fraction_up_to=0.25,
    )
    rate_compounding: MortgageRateCompounding = spec_field(
        "monthly",
        description="Compounding of a mortgage's new quoted rate. Semiannual quotes are converted to the monthly "
        "equivalent. Car and student loans use monthly.",
    )
    term_years: int | None = spec_field(None, description="New term in years.", unit="years", ge=1, le=MAX_YEARS)
    term_months: int | None = spec_field(None, description="New term in months.", unit="months", ge=1, le=MAX_MONTHS)
    costs: NonNegativeMoney = spec_field(0.0, description="Closing costs.", unit="money")
    finance_costs: bool = spec_field(False, description="Roll the costs into the new loan (else paid in cash).")
    cash_out: NonNegativeMoney = spec_field(0.0, description="Cash taken out above the balance.", unit="money")
    cash_out_for_improvements: bool = spec_field(
        False,
        description="The cash-out pays for improvements to the home (acquisition debt: its interest is deductible).",
    )
    pmi: bool | None = spec_field(
        None,
        description="Whether a mortgage's new loan carries private mortgage insurance while it is over 80% of the home's "
        "value. Unset: as the old loan (its pmi). Set true when the old loan's PMI had been cancelled "
        "(pmi: false) and the new one needs it; false for a lender-paid policy.",
    )
    upfront_insurance: NonNegativeMoney | None = spec_field(
        None,
        description="The part of costs paid at once for the insurance of a mortgage's new loan (in the U.S. the FHA's upfront "
        "premium, or the VA's 0.5% on a loan that lowers the rate). Unset: none of the costs is insurance.",
        unit="money",
    )
    upfront_insurance_kind: UpfrontInsuranceKind | None = spec_field(None, description=_UPFRONT_INSURANCE_KIND_DESC)

    @model_validator(mode="after")
    def _one_term(self) -> "RefinanceEvent":
        if (self.term_years is None) == (self.term_months is None):
            raise ValueError("refinance needs exactly one of term_years or term_months")
        _check_upfront_insurance(self)
        if (self.upfront_insurance or 0.0) > self.costs:
            raise ValueError("a refinance's upfront_insurance is a part of its costs, so at most costs")
        return self


class MortgageRenewalEvent(EventBase):
    """Renew a mortgage before the specified month's payment, with no new borrowing or fees."""

    ACTS_ON: ClassVar[str | None] = "home"

    action: Literal["renew_mortgage"]
    at: At = spec_field(description="Effective month as YYYY-MM or {year, month, day: 1}.")
    home: Identifier = spec_field(description="Id of the borrower's home with the mortgage.")
    rate_pct: NonNegativePercent = spec_field(
        description="New quoted annual rate.", unit="percent", fraction_up_to=0.25
    )
    rate_compounding: MortgageRateCompounding = spec_field(
        "monthly", description="Compounding of the quoted annual rate."
    )
    amortization_months: int | None = spec_field(
        None,
        description="Number of new monthly payments. By default, keep the scheduled number of payments remaining.",
        unit="months",
        ge=1,
        le=MAX_MONTHS,
    )
    prepayment_privilege: MortgagePrepaymentPrivilege | Literal["uncapped"] | None = spec_field(
        None,
        description="New cap starting at zero usage. Omit to retain the existing cap, or use 'uncapped' to remove it.",
    )

    @model_validator(mode="after")
    def _new_usage(self) -> "MortgageRenewalEvent":
        if isinstance(self.prepayment_privilege, MortgagePrepaymentPrivilege) and self.prepayment_privilege.used:
            raise ValueError("A renewal's new prepayment privilege starts with zero usage")
        return self

    @model_validator(mode="after")
    def _first_day(self) -> "MortgageRenewalEvent":
        when = self.at
        if when.year is None or when.month is None or when.day not in (None, 1):
            raise ValueError("A mortgage renewal requires the first day of an explicit calendar month")
        return self


class MortgageMaturityEvent(EventBase):
    """Pay the live principal and quoted final interest on the contractual maturity date supplied by the caller.

    The engine accepts the supplied date and bypasses prepayment caps and fees. Any funding gap becomes unpaid-bills debt.
    """

    ACTS_ON: ClassVar[str | None] = "home"

    action: Literal["pay_mortgage_at_maturity"]
    home: Identifier = spec_field(description="Id of the borrower's home with the mortgage.")
    interest_due: NonNegativeMoney = spec_field(
        description="Lender's quoted interest due at payoff.", unit="money", allow_inf_nan=False
    )
    cash_floor: NonNegativeMoney = spec_field(
        0.0, description="Spendable bank cash protected from payoff withdrawals.", unit="money", allow_inf_nan=False
    )
    bridge: Identifier | None = spec_field(
        None, description="Borrower's approved bridge line. Draw up to its headroom to fund the payoff and cash floor."
    )

    @model_validator(mode="after")
    def _full_date(self) -> "MortgageMaturityEvent":
        if self.at.day is None:
            raise ValueError("A mortgage maturity payoff requires a full calendar date")
        return self


class MortgagePrepaymentEvent(EventBase):
    """Apply surplus bank cash to mortgage principal after bills, reserving cash for taxes."""

    ACTS_ON: ClassVar[str | None] = "home"

    action: Literal["prepay_mortgage"]
    home: Identifier = spec_field(description="Id of the borrower's home with the mortgage.")
    cash_pct: Annotated[float, Field(ge=0, le=100)] = spec_field(
        100.0,
        description="Percent of the bank cash above the tax holdback and cash_floor to pay.",
        unit="percent",
        fraction_up_to=1,
    )
    cash_floor: NonNegativeMoney = spec_field(
        0.0, description="Spendable cash to retain in addition to the tax holdback.", unit="money", allow_inf_nan=False
    )

    @model_validator(mode="after")
    def _month_end(self) -> "MortgagePrepaymentEvent":
        when = self.at
        if when.year is None or when.month is None or when.day != monthrange(when.year, when.month)[1]:
            raise ValueError("A mortgage prepayment requires the last day of an explicit calendar month")
        return self


class HelocDrawEvent(EventBase):
    """Draw on a home equity line: to the bank, or spent on improvements to the home securing it."""

    ACTS_ON: ClassVar[str | None] = "heloc"

    action: Literal["heloc_draw"]
    heloc: Identifier = spec_field(description="Id of the home equity line (a 'heloc' debt).")
    amount: NonNegativeMoney = spec_field(description="Amount drawn (up to the available credit).", unit="money")
    for_improvements: bool = spec_field(
        False, description="Spent on improvements (cost basis; deductible interest) instead of paid to the bank."
    )


class BridgeEvent(EventBase):
    ACTS_ON: ClassVar[str | None] = "bridge"

    bridge: Identifier = spec_field(description="Id of the borrower's approved bridge line.")

    @model_validator(mode="after")
    def _full_date(self) -> "BridgeEvent":
        if self.at.day is None:
            raise ValueError("A bridge transaction requires a full calendar date")
        return self


class DrawBridgeEvent(BridgeEvent):
    """Deposit a dated draw from approved secured credit into bank cash."""

    action: Literal["draw_bridge"]
    amount: NonNegativeMoney = spec_field(
        description="Required draw in whole cents.", unit="money", gt=0, multiple_of=0.01, allow_inf_nan=False
    )


class RepayBridgeEvent(BridgeEvent):
    """Repay the bridge from spendable cash, carrying any gap as unpaid-bills debt."""

    action: Literal["repay_bridge"]
    cash_floor: NonNegativeMoney = spec_field(
        0.0, description="Spendable cash protected from repayment.", unit="money", multiple_of=0.01, allow_inf_nan=False
    )


class DisabilityEvent(EventBase):
    """The person becomes disabled: every job stops and each disability policy with a benefit_pct opens a
    claim (benefits from the end of its elimination period to its benefit end age)."""

    action: Literal["disability"]


class ClaimSocialSecurityEvent(EventBase):
    """Claim Social Security from the event's month (the claiming age is the person's exact age then); without a month,
    from the month the person reaches the year's age. The person needs a social_security entry in public_pensions."""

    action: Literal["claim_social_security"]

    @property
    def claimed_program(self) -> str:
        """The public pension program claimed."""
        return "social_security"


class ClaimPublicPensionEvent(EventBase):
    """Claim a public pension program, from the month claim_social_security would. The neutral spelling of that event:
    program social_security is the same event (the person needs its public_pensions entry); any other registered program
    gives the person a claim on it."""

    action: Literal["claim_public_pension"]
    program: Identifier = spec_field(
        description="The program claimed: social_security (U.S. Social Security; the person needs its public_pensions entry), "
        "or another country's registered program (ca_cpp, ca_oas)."
    )

    @property
    def claimed_program(self) -> str:
        """The public pension program claimed."""
        return self.program


class DieEvent(EventBase):
    """Death in the event's month, before that year's birthday or after it; without a month, in the person's birth
    month. Until then the person does not die (it replaces their ``mortality``)."""

    action: Literal["die"]


# ``Event``, the union of every event discriminated by ``action``, and ``EVENT_ACTIONS`` are assembled from
# the country fragments at the end of this module (``_assemble``).


#: Payment sources of the household waterfall: the treatment classes (``people.payment_unit.DEFAULT_WITHDRAWAL_ORDER``)
#: and their legacy names (``account.classes.SOURCE_ALIASES``).
WithdrawalSource = Literal[
    "cash",
    "fixed_income",
    "taxable",
    "tax_free_basis",
    "tax_deferred",
    "tax_free_earnings",
    "reserve",
    "bank",
    "brokerage",
    "roth_basis",
    "pretax",
    "roth_earnings",
]

#: Non-bank waterfall sources that accept a balance floor (``people.payment_unit.WITHDRAWAL_FLOOR_SOURCES``).
WithdrawalFloorSource = Literal[
    "fixed_income", "taxable", "tax_deferred", "tax_free", "reserve", "brokerage", "pretax", "roth"
]


# --- Top level -----------------------------------------------------------------------------------

from . import actuals as _actuals  # (imported here: the records read the unit types above)
from . import year_to_date as _year_to_date  # (the same)
from .actuals import ActualsByYear
from .year_to_date import PersonYearToDate

_year_to_date.add_blocks(globals())
Home.model_rebuild(force=True)  # (its mortgage took a block after it was built)


class HouseholdSpec(SpecModel):
    """A complete household: metadata, optional economy overrides, people, relationships, events."""

    _OMIT_WHEN_NONE = ("estimated_payments",)

    spec_version: Literal[2] = spec_field(SPEC_VERSION, description="Spec format version.")
    meta: Meta = spec_field(description="Run metadata.")
    economy: Economy | None = spec_field(None, description="Economy overrides.")
    people: list[Person] = spec_field(description="The people in the household (one family).", min_length=1)
    relationships: Relationships = spec_field(default_factory=Relationships, description="Marriages.")
    withdrawal_order: list[WithdrawalSource] | None = spec_field(
        None,
        description="Household payment waterfall: the order the treatment classes are drawn to pay bills and taxes, "
        "across every member. Each source exactly once, starting with 'cash'. Defaults to cash, fixed_income, taxable, "
        "tax_free_basis, tax_deferred, tax_free_earnings, reserve (fixed_income and reserve may be left out: they then "
        "take those places). The legacy names bank, brokerage, roth_basis, pretax and roth_earnings are aliases of "
        "cash, taxable, tax_free_basis, tax_deferred and tax_free_earnings.",
        core="Family.withdrawal_order",
    )
    withdrawal_floors: dict[WithdrawalFloorSource, NonNegativeMoney] | None = spec_field(
        None,
        description="Household-wide minimum combined balance to keep in each named non-bank waterfall source, in the "
        "reporting currency (an account in another currency counts at the month's exchange rate) "
        "('tax_free', or 'roth', covers both tax-free classes against the combined Roth balance; 'brokerage' and "
        "'pretax' are aliases of 'taxable' and 'tax_deferred'). Waterfall draws "
        "for bills and taxes stop at each floor and spill to the next source; statutory RMDs, HSA medical "
        "reimbursements, Roth conversions, contribution plans and explicit events still run. For cash floors, "
        "use a reserve bank account or SavingsPolicy.cash_floor.",
        unit="money",
        core="Family.withdrawal_floors",
    )
    tax_elections: list["Election"] = spec_field(
        default_factory=list,
        description="Choices made on a country's tax return, each by one person for some tax years, discriminated by "
        "'election'.",
    )
    estimated_payments: list[EstimatedPayments] | None = spec_field(
        None,
        description="Federal estimated tax payments, one entry for each person who pays them.",
        core="Person.estimated_payments",
    )
    events: list["Event"] = spec_field(default_factory=list, description="Dated life events.")
    actuals: ActualsByYear | None = spec_field(
        None,
        description="What the household's real documents say, by tax year (the filed return, the forms behind it, "
        "statement balances): read by 'life-model reconcile' and the backtest, ignored by the builder. Keep real "
        "documents in my-models/ (git-ignored).",
    )

    @model_validator(mode="before")
    @classmethod
    def _current_format(cls, data: Any) -> Any:
        """Refuse a spec of another format, saying to upgrade life-model for a later one, or how to migrate an earlier
        one (:mod:`life_model.spec.migrate`)."""
        from .migrate import newer, outdated

        reason = newer(data)
        if reason is not None:
            raise PydanticCustomError("newer_spec", "{reason}", {"reason": reason})
        reason = outdated(data)
        if reason is not None:
            raise PydanticCustomError("outdated_spec", "{reason}", {"reason": reason})
        return data

    @field_validator("withdrawal_order")
    @classmethod
    def _valid_order(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            from ..people.payment_unit import validate_withdrawal_order

            validate_withdrawal_order(value)
        return value

    @field_validator("withdrawal_floors", mode="before")
    @classmethod
    def _valid_floors(cls, value: Any) -> dict[str, float] | None:
        if value is not None:
            from ..people.payment_unit import validate_withdrawal_floors

            try:
                return validate_withdrawal_floors(value) or None
            except TypeError as error:  # (Pydantic makes an error of the field of a ValueError only)
                raise ValueError(str(error)) from None
        return value

    def person(self, person_id: str) -> Person:
        """The person with ``person_id`` (``KeyError`` when absent)."""
        for person in self.people:
            if person.id == person_id:
                return person
        raise KeyError(person_id)


def json_schema() -> dict[str, Any]:
    """The JSON Schema of :class:`HouseholdSpec` (for tool-use definitions)."""
    return HouseholdSpec.model_json_schema()


# --- Country fragments ---------------------------------------------------------------------------
#
# The unions below are built from the registered fragments (``spec.fragments``): the core fragment's neutral
# account kinds and events first, then each country's in registration order of the known countries, placed among
# them where the country's fragment says (``SpecFragment.after``). Registering a test fragment later reassembles
# them and rebuilds the models that hold them.

from . import fragments as _fragments

#: Every account kind (``Person.accounts``, ``AddAccountEvent.account``), discriminated by ``kind``.
Account: Any = None
#: Every event (``HouseholdSpec.events``), discriminated by ``action``.
Event: Any = None
#: Every country's tax election (``HouseholdSpec.tax_elections``), discriminated by ``election``.
Election: Any = None
#: Every public pension entry (``Person.public_pensions``), discriminated by ``program``.
PublicPension: Any = None
#: Every country's tax document (``ActualRecords.documents``), discriminated by ``form``.
Document: Any = None
#: Every event action name, in schema order.
EVENT_ACTIONS: tuple[str, ...] = ()
#: The country blocks the schema added to neutral item models: ``(model, field name)``.
_ITEM_BLOCKS: tuple[tuple[type, str], ...] = ()
#: Every model a country block was ever added to (rebuilt at each assembly, so a removed block is gone too).
_ITEM_BLOCK_MODELS: dict[type, None] = {}
#: The region fields ``_assemble`` added to ``Residence`` and ``MoveEvent``: every country's.
_REGION_FIELDS: tuple[str, ...] = ()


def _union(models: list[type[BaseModel]], key: str) -> Any:
    if not models:
        return None
    if len(models) == 1:
        return models[0]
    return Annotated[reduce(or_, models), Field(discriminator=key)]


def _set_annotation(model: type[BaseModel], name: str, annotation: Any) -> None:
    # The first build resolves the class's own forward reference ("Account"); a rebuild re-reads the field the
    # way Pydantic reads a class annotation (an ``Annotated`` union's discriminator moves into the field).
    if model.__pydantic_complete__:
        model.__pydantic_fields__[name] = FieldInfo.from_annotated_attribute(
            annotation, model.__pydantic_fields__[name]
        )


def _region_field_info(name: str, countries: list[str], what: str) -> FieldInfo:
    codes = ", ".join(countries)
    notes = [f"{what} with country {codes}: the {name} code (see Countries)."]
    notes += [note for country in countries if (note := _fragments.fragment_for(country).region_help)]
    return FieldInfo.from_annotated_attribute(str | None, spec_field(None, description=" ".join(notes)))


def _assemble_regions(found: tuple) -> None:
    """Give ``Residence`` and ``MoveEvent`` every country's region field, in place of the previous assembly's; each is
    written only when set."""
    global _REGION_FIELDS
    regions: dict[str, list[str]] = {}
    for fragment in found:
        name = None if fragment.country is None else _fragments.region_field(fragment.country)
        if name is not None:
            regions.setdefault(name, []).append(fragment.country)
    for model, what in ((Residence, "Region of residence"), (MoveEvent, "New region of residence")):
        for name in _REGION_FIELDS:
            model.__pydantic_fields__.pop(name)
        own = tuple(name for name in model._OMIT_WHEN_NONE if name not in _REGION_FIELDS)
        for name, countries in regions.items():
            if name in model.__pydantic_fields__:
                raise _fragments.FragmentRegistrationError(
                    f"region field {name!r} of {', '.join(countries)} is already a {model.__name__} field"
                )
            model.__pydantic_fields__[name] = _region_field_info(name, countries, what)
        model._OMIT_WHEN_NONE = (*own, *regions)
    _REGION_FIELDS = tuple(regions)


def _set_registered_kinds(codes: tuple[str, ...]) -> None:
    """Type ``RegisteredAccount.kind`` as the registered codes (``str`` while there are none) and rebuild it."""
    annotation = Literal[codes] if codes else str  # type: ignore[valid-type]
    info = RegisteredAccount.__pydantic_fields__["kind"]
    RegisteredAccount.__pydantic_fields__["kind"] = FieldInfo.from_annotated_attribute(annotation, info)
    RegisteredAccount.model_rebuild(force=True)


def _assemble() -> None:
    """Build the fragment unions and region fields, and rebuild the models that hold them."""
    global Account, Event, Election, PublicPension, Document, EVENT_ACTIONS
    found = _fragments.fragments()
    events = _fragments.union_members("events", "action")
    accounts = _fragments.union_members("accounts", "kind")
    registered = tuple(code for fragment in found for code in fragment.account_kinds)
    # The generic registered-account entry, with the registered kinds' codes as its ``kind`` literal.
    _set_registered_kinds(registered)
    if registered:
        accounts.append(RegisteredAccount)
    Account = _union(accounts, "kind")
    Event = _union(events, "action")
    Election = _union([model for fragment in found for model in fragment.elections], "election")
    PublicPension = _union([model for fragment in found for model in fragment.public_pensions], "program")
    Document = _actuals.Document = _union([model for fragment in found for model in fragment.documents], "form")
    EVENT_ACTIONS = tuple(action for model in events for action in _fragments.discriminator_values(model, "action"))
    _set_annotation(Person, "accounts", list[Account])
    _set_annotation(AddAccountEvent, "account", Account)
    _set_annotation(HouseholdSpec, "events", list[Event])
    _set_annotation(HouseholdSpec, "tax_elections", list[Election])
    _set_annotation(Person, "public_pensions", list[PublicPension])
    _set_annotation(Widowed, "public_pensions", list[PublicPension] | None)
    _set_annotation(_actuals.ActualRecords, "documents", list[Document])
    _assemble_item_blocks(found)
    _assemble_regions(found)
    containers = (
        Residence,
        ChangeJobEvent,
        BuyHomeEvent,
        PersonYearToDate,
        Person,
        Widowed,
        FinalReturn,
        Relationships,
        MoveEvent,
        AddAccountEvent,
        _actuals.ActualRecords,
        HouseholdSpec,
    )
    for model in (*_ITEM_BLOCK_MODELS, *containers):
        model.model_rebuild(force=True)


def _assemble_item_blocks(found) -> None:
    """Add each fragment's blocks on neutral items (``SpecFragment.item_blocks``) to their models, after removing the
    previous assembly's."""
    global _ITEM_BLOCKS
    for model, name in _ITEM_BLOCKS:
        model.__pydantic_fields__.pop(name, None)
        model._OMIT_WHEN_NONE = tuple(field for field in model._OMIT_WHEN_NONE if field != name)
    _ITEM_BLOCKS = ()
    for fragment in found:
        for model_name, block in fragment.item_blocks.items():
            target = globals().get(model_name)
            if not (isinstance(target, type) and issubclass(target, SpecModel)):
                raise _fragments.FragmentRegistrationError(
                    f"fragment {fragment.country}: no spec model {model_name!r} to add its block to"
                )
            name = fragment.block_field
            if name in target.__pydantic_fields__:
                raise _fragments.FragmentRegistrationError(
                    f"fragment {fragment.country}: {name!r} is already a field of {model_name}"
                )
            target.__pydantic_fields__[name] = FieldInfo.from_annotated_attribute(
                block | None, spec_field(None, description=_fragments.item_block_description(fragment, model_name))
            )
            target._OMIT_WHEN_NONE = (*target._OMIT_WHEN_NONE, name)
            _ITEM_BLOCKS += ((target, name),)
            _ITEM_BLOCK_MODELS[target] = None


def __getattr__(name: str) -> Any:
    """The residence models of 0.6.0, now the one :class:`Residence`: their base (``ResidenceEntry``) and each country's
    (its code before ``Residence``). Deprecated, and removed one release later."""
    from ..countries import known_countries

    if name == "ResidenceEntry" or name in {f"{country.code}Residence" for country in known_countries()}:
        warnings.warn(f"{__name__}.{name} is deprecated; use Residence", DeprecationWarning, stacklevel=2)
        return Residence
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


from . import core_fragment as _core_fragment  # (imported here: its fragment holds the models defined above)

_fragments.register_fragment(_core_fragment.fragment())
_fragments.load_pack_fragments()
_assemble()
_fragments.on_change(_assemble)
