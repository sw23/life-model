# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The model frame's neutral columns and each country's own columns (Plan 35 D14, Plan 38-D6).

**Neutral columns** (:data:`NEUTRAL_COLUMNS`) describe any country's household, in the reporting currency:

* ``Income Tax``: the year's income tax on every system's returns (each :class:`~life_model.tax_system.TaxResult`'s
  ``total`` less its ``payroll_employee``: national and regional tax, other taxes, net of credits);
* ``Payroll Contributions``: the payroll contributions on the returns (``payroll_employee``) plus those withheld from
  pay for a system that does not settle them on the return (:attr:`TaxSystemDefaults.payroll_on_return
  <life_model.tax_system.TaxSystemDefaults.payroll_on_return>` False);
* ``Foreign Tax Credit``: the credits for foreign tax on the returns;
* ``Tax-Deferred Balance`` and ``Tax-Free Balance``: the year-end balances of the kinded accounts in the waterfall's
  ``tax_deferred`` class and in its tax-free classes, by the classification rule (``account.classes``; a U.S. 401(k)
  splits by bucket: the Roth bucket is tax-free).

Tax amounts convert at the year's average exchange rate, balances at December's. The columns are figured from what
:func:`capture_year_end` records at each year end and the returns in ``model.tax_returns``, so every model has them in
memory (:func:`neutral_frame`). By the output-shape rule they are written to the model frame only when the model
involves more than one country or currency (:func:`writes_neutral_columns`): a U.S.-only model's frame, JSON, CSV and
Parquet are unchanged.

**Country columns.** Each country registers its own columns as ``Country.frame_columns``: a tuple (or a zero-argument
callable returning one) whose entries are either the title of a column already in the model frame (the U.S. keeps
every current column, ``countries/us/frame.py``) or a :class:`FrameColumn` with a ``capture`` function, collected at
each year end of a model that involves the country and appended after the neutral columns.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pandas as pd

if TYPE_CHECKING:
    from .model import LifeModel

__all__ = [
    "NEUTRAL_COLUMNS",
    "FrameColumn",
    "capture_year_end",
    "column_country",
    "country_columns",
    "neutral_frame",
    "writes_neutral_columns",
]


@dataclass(frozen=True)
class FrameColumn:
    """A model-frame column that is not an agent stat: a neutral column, or a country's own (``capture`` set)."""

    title: str
    description: str
    #: A flow over the year (taxes) rather than a balance read at the year end.
    flow: bool = False
    #: The country that registered it; None for a neutral column.
    country: str | None = None
    #: ``(model) -> value`` read at each year end, for a country's own column (None for a neutral column).
    capture: Callable[["LifeModel"], Any] | None = None
    #: Whether the value is money in the reporting currency (deflated by ``RunResult.real_terms``).
    money: bool = True


#: The neutral columns, in frame order (see the module docstring).
NEUTRAL_COLUMNS: tuple[FrameColumn, ...] = (
    FrameColumn(
        "Income Tax",
        "Income tax on every system's returns for the year (national, regional and other taxes, net of credits), in "
        "the reporting currency.",
        flow=True,
    ),
    FrameColumn(
        "Payroll Contributions",
        "Payroll contributions for the year (on the returns, or withheld from pay), in the reporting currency.",
        flow=True,
    ),
    FrameColumn(
        "Foreign Tax Credit",
        "Credits for foreign tax on the year's returns, in the reporting currency.",
        flow=True,
    ),
    FrameColumn(
        "Tax-Deferred Balance",
        "Year-end balances of the accounts the waterfall draws as tax_deferred, in the reporting currency.",
    ),
    FrameColumn(
        "Tax-Free Balance",
        "Year-end balances of the accounts in the waterfall's tax-free classes, in the reporting currency.",
    ),
)

_DEFERRED, _FREE = "Tax-Deferred Balance", "Tax-Free Balance"


def country_columns(code: str) -> tuple:
    """Country ``code``'s registered columns (``Country.frame_columns``): titles of core columns it owns, and
    :class:`FrameColumn` objects of its own."""
    from .countries import get_country

    columns = get_country(code).frame_columns
    if callable(columns):
        columns = columns()
    return tuple(columns or ())


def column_country(title: str) -> str | None:
    """The country that registered model-frame column ``title`` (``"US"`` for ``"401k Balance"``), or None for a
    neutral or unregistered column."""
    from .countries import known_countries

    for country in known_countries():
        for column in country_columns(country.code):
            if column == title or getattr(column, "title", None) == title:
                return country.code
    return None


def _own_columns(model: "LifeModel") -> list[FrameColumn]:
    """The :class:`FrameColumn` objects of the countries the model involves, in country order."""
    found = []
    for code in model.countries:
        try:
            columns = country_columns(code)
        except ValueError:  # a stub country a test has since unregistered
            continue
        found.extend(c for c in columns if isinstance(c, FrameColumn))
    return found


def writes_neutral_columns(model: "LifeModel") -> bool:
    """Whether the model frame carries the neutral and country columns: the model involves more than one country
    or holds more than one currency (the output-shape rule)."""
    return model.multi_country or model.multi_currency


def class_balances(account: Any, year: int) -> dict[str, float]:
    """``account``'s balance by waterfall class, in its currency: its own ``class_balances(year)`` when it has one
    (a 401(k)'s buckets), else the whole balance in its classes' most-taxed class (``{}`` for none)."""
    own = getattr(account, "class_balances", None)
    if own is not None:
        return own(year)
    from .account.classes import account_classes

    classes = account_classes(account, year)
    if not classes:
        return {}
    return {classes[0] if len(classes) == 1 else "tax_free_earnings": account.balance}


def capture_year_end(model: "LifeModel") -> None:
    """Record what the year's neutral and country columns need (called at each year end of a collecting model):
    the kinded accounts' balances by class, in the reporting currency at December's rate, and each involved
    country's own columns."""
    year, reporting = model.year, model.reporting_currency
    deferred = free = 0.0
    rates: dict[str, float] = {}
    for account in model.registries.accounts_by_kind.get_all_items():
        parts = class_balances(account, year)
        if not parts:
            continue
        rate = 1.0
        currency = getattr(account, "currency", reporting) or reporting
        if model.multi_currency and currency != reporting:
            rate = rates.get(currency)
            if rate is None:
                rate = rates[currency] = model.fx.rate(currency, reporting, year, model.month)
        for cls, amount in parts.items():
            if cls == "tax_deferred":
                deferred += amount * rate
            elif cls in ("tax_free_basis", "tax_free_earnings"):
                free += amount * rate
    marks: dict[str, Any] = {_DEFERRED: deferred, _FREE: free}
    for column in _own_columns(model):
        if column.capture is not None:
            marks[column.title] = column.capture(model)
    model.neutral_marks[year] = marks


def _tax_columns(model: "LifeModel", year: int) -> tuple[float, float, float]:
    """``(income tax, payroll contributions, foreign tax credit)`` for ``year``, in the reporting currency."""
    reporting = model.reporting_currency
    income = payroll = credit = 0.0
    for _system, _unit, result in model.tax_returns.results_for_year(year):
        rate = 1.0
        if result.currency != reporting:
            rate = model.fx.annual_average(result.currency, reporting, year)
        income += (result.total - result.payroll_employee) * rate
        payroll += result.payroll_employee * rate
        credit += result.foreign_tax_credit * rate
    return income, payroll + model.payroll_withheld.get(year, 0.0), credit


def neutral_frame(model: "LifeModel") -> pd.DataFrame:
    """The neutral columns and the involved countries' own columns, one row per collected year (``Year`` first):
    the model frame's extra columns, in memory whether or not the frame writes them."""
    own = _own_columns(model)
    titles = [c.title for c in NEUTRAL_COLUMNS] + [c.title for c in own]
    rows = []
    for year, marks in model.neutral_marks.items():
        income, payroll, credit = _tax_columns(model, year)
        row = {"Year": year, "Income Tax": income, "Payroll Contributions": payroll, "Foreign Tax Credit": credit}
        row[_DEFERRED], row[_FREE] = marks[_DEFERRED], marks[_FREE]
        for column in own:
            row[column.title] = marks.get(column.title)
        rows.append(row)
    return pd.DataFrame(rows, columns=["Year", *titles])


def money_titles(model: "LifeModel") -> list[str]:
    """The titles of the money columns :func:`neutral_frame` adds for ``model``."""
    return [c.title for c in (*NEUTRAL_COLUMNS, *_own_columns(model)) if c.money]
