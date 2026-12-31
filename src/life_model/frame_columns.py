# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The model frame's neutral columns and each country's own columns.

**Neutral columns** (:data:`NEUTRAL_COLUMNS`) describe any country's household, in the reporting currency:

* ``Income Tax``: the year's income tax on every system's returns (each :class:`~life_model.tax_system.TaxResult`'s
  ``total`` less its ``payroll_employee``, with its ``underpayment_penalty``: national and regional tax, other taxes,
  net of credits);
* ``Payroll Contributions``: the payroll contributions on the returns (``payroll_employee``) plus those withheld from
  pay for a system that does not settle them on the return (:attr:`TaxSystemDefaults.payroll_on_return
  <life_model.tax_system.TaxSystemDefaults.payroll_on_return>` False);
* ``Foreign Tax Credit``: the credits for foreign tax on the returns;
* ``Tax-Deferred Balance`` and ``Tax-Free Balance``: the year-end balances of the kinded accounts in the waterfall's
  ``tax_deferred`` class and in its tax-free classes, by the classification rule (``account.classes``; a U.S. 401(k)
  splits by bucket: the Roth bucket is tax-free).

Tax amounts convert at the year's average exchange rate, balances at December's. The columns are figured from what
:func:`capture_year_end` records at each year end and the returns in ``model.tax_returns``, so every model has them in
memory (:func:`neutral_frame`). They are written to the model frame unless every country in ``LifeModel.money_countries``
sets ``Country.frame_replaces_neutral``, and always when the model holds more than one currency
(:func:`writes_neutral_columns`): a model whose only country is the U.S. writes the U.S. columns instead.

**Country columns.** Each country registers its own columns as ``Country.frame_columns``: a tuple (or a zero-argument
callable returning one) of :class:`FrameColumn` objects. A column with a ``stat`` is an agent stat like the core ones
(the U.S. columns, ``countries/us/frame.py``): every model collects it, in its place after the column ``after`` names
(:class:`StatList`, ``LifeModel.STATS`` and ``EXTRA_STATS``). A column with a ``capture`` function is collected at
each year end of a model that involves the country and appended after the neutral columns. A model's frames
(``RunResult.model_frame``, ``agent_frame``, ``monthly_frame``) carry a country's columns only when the model involves
the country (:func:`frame_countries`). An entry may also be the title of a core column the country owns. A stat column
names the neutral agent classes that report it (``owners``: ``Person`` reports the U.S. ``Federal Taxes``), so the
neutral classes declare only neutral stats and each country's stats join their ``STATS_OWNED`` when it registers
(:func:`reports_country_stats`).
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
    "StatList",
    "capture_year_end",
    "column_country",
    "country_columns",
    "frame_countries",
    "neutral_frame",
    "reports_country_stats",
    "uninvolved_titles",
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
    #: The agent stat (a :class:`~life_model.model.Stat`) the column aggregates, for a country column collected like
    #: the core ones (None for a neutral or captured column).
    stat: Any = None
    #: The title of the column a stat column follows (a core column or an earlier one of the country's); None: last.
    after: str | None = None
    #: Whether a stat column is one of ``get_yearly_stat_df``'s default columns (``LifeModel.STATS``) rather than in
    #: ``EXTRA_STATS``.
    default_column: bool = False
    #: The names of the neutral agent classes that report a stat column (``"Person"``): each one that takes country
    #: stats (:func:`reports_country_stats`) owns the stat (``STATS_OWNED``) while the country is registered. A pack's
    #: own agent classes declare the stats they report themselves.
    owners: tuple[str, ...] = ()

    @classmethod
    def of_stat(
        cls, stat: Any, *, after: str | None = None, default_column: bool = False, owners: tuple[str, ...] = ()
    ) -> "FrameColumn":
        """The column of agent stat ``stat`` (its title, description, flow, country and whether it is money), placed
        after the column ``after`` names and reported by the neutral agent classes ``owners`` names."""
        from .model import MoneyStat

        return cls(
            stat.title,
            stat.description,
            flow=stat.flow,
            country=stat.country,
            money=isinstance(stat, MoneyStat),
            stat=stat,
            after=after,
            default_column=default_column,
            owners=tuple(owners),
        )


#: The neutral columns, in frame order (see the module docstring).
NEUTRAL_COLUMNS: tuple[FrameColumn, ...] = (
    FrameColumn(
        "Income Tax",
        "Income tax on every system's returns for the year (national, regional and other taxes and penalties, net of "
        "credits), in the reporting currency.",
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


#: Each country's columns as last built, by code: ``(the Country.frame_columns value they came from, the columns)``.
_COLUMNS: dict[str, tuple[Any, tuple]] = {}


def country_columns(code: str) -> tuple:
    """Country ``code``'s registered columns (``Country.frame_columns``): titles of core columns it owns, and
    :class:`FrameColumn` objects of its own. A callable slot is called once and its columns kept until the country
    registers another value."""
    from .countries import get_country

    columns = get_country(code).frame_columns
    kept = _COLUMNS.get(code)
    if kept is not None and kept[0] is columns:
        return kept[1]
    found = tuple((columns() if callable(columns) else columns) or ())
    _COLUMNS[code] = (columns, found)
    return found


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
    """The captured :class:`FrameColumn` objects (those without a ``stat``) of the countries the model involves, in
    country order."""
    found = []
    for code in model.countries:
        try:
            columns = country_columns(code)
        except ValueError:  # a stub country a test has since unregistered
            continue
        found.extend(c for c in columns if isinstance(c, FrameColumn) and c.stat is None)
    return found


def frame_countries(model: "LifeModel") -> tuple[str, ...]:
    """The countries whose columns the model's frames carry: the countries it involves, or every registered country
    when it involves none (a model with no people)."""
    if model.countries:
        return tuple(model.countries)
    from .countries import known_countries

    return tuple(country.code for country in known_countries())


def writes_neutral_columns(model: "LifeModel") -> bool:
    """Whether the model frame carries the neutral and captured country columns: unless every country that may tax or
    hold money in the model (``LifeModel.money_countries``) sets ``Country.frame_replaces_neutral`` (a U.S.-only model), and
    always when it holds more than one currency."""
    if model.multi_currency:
        return True
    from .countries import UnknownCountryError, get_country

    for code in model.money_countries:
        try:
            if not get_country(code).frame_replaces_neutral:
                return True
        except UnknownCountryError:  # a stub country a test has since unregistered
            return True
    return False


def _stat_columns(countries: "tuple[Any, ...]") -> list[FrameColumn]:
    """The stat columns of ``countries`` (registry entries), in country order."""
    found = []
    for country in countries:
        columns = country.frame_columns
        if callable(columns):
            columns = columns()
        found.extend(c for c in columns or () if isinstance(c, FrameColumn) and c.stat is not None)
    return found


def _place(core: list, extra: list, columns: list[FrameColumn]) -> tuple[list, list]:
    """``core`` and ``extra`` (the core stat lists) with each column's stat placed after the column its ``after``
    names (and after another country's columns already placed there; last when the title is unknown or None), in
    ``STATS`` or ``EXTRA_STATS`` as its ``default_column`` says."""
    order: list = [(stat, True, None) for stat in core] + [(stat, False, None) for stat in extra]
    for column in columns:
        position = len(order)
        titles = [entry[0].title for entry in order]
        if column.after in titles:
            position = titles.index(column.after) + 1
            while position < len(order) and order[position][2] not in (None, column.country):
                position += 1
        order.insert(position, (column.stat, column.default_column, column.country))
    return [stat for stat, default, _ in order if default], [stat for stat, default, _ in order if not default]


#: The placed lists, by ``(class, ids of the countries)``: ``(core list, countries, (STATS, EXTRA_STATS))``.
_PLACED: dict = {}


def _placed(owner: type, countries: "tuple[Any, ...]") -> tuple[list, list]:
    key = (owner, tuple(id(country) for country in countries))
    found = _PLACED.get(key)
    if found is None or found[0] is not owner.CORE_STATS:
        placed = _place(list(owner.CORE_STATS), list(owner.CORE_EXTRA_STATS), _stat_columns(countries))
        # The entry holds the countries, so the ids in its key stay theirs.
        found = _PLACED[key] = (owner.CORE_STATS, countries, placed)
    return found[2]


class StatList:
    """``LifeModel.STATS`` / ``EXTRA_STATS``: the core stats (``CORE_STATS`` / ``CORE_EXTRA_STATS``) with the
    registered countries' stat columns in their places. On the class, every registered country's (what the data
    collector collects); on a model, those of the countries its frames carry (:func:`frame_countries`)."""

    def __init__(self, extra: bool):
        self.extra = extra

    def __get__(self, model: "LifeModel | None", owner: type) -> list:
        from .countries import known_countries

        countries = known_countries()
        if model is not None and hasattr(model, "countries"):
            carried = set(frame_countries(model))
            countries = tuple(c for c in countries if c.code in carried)
        return list(_placed(owner, countries)[1 if self.extra else 0])


def _add_owned_stats(cls: type, country: Any) -> None:
    """Add the stats of ``country``'s stat columns that name ``cls`` (by its name) among their owners to the
    ``STATS_OWNED`` of ``cls`` and of every subclass of it."""
    names = frozenset(column.stat.name for column in _stat_columns((country,)) if cls.__name__ in column.owners)
    if not names:
        return
    pending = [cls]
    while pending:
        klass = pending.pop()
        klass.STATS_OWNED = klass.STATS_OWNED | names
        pending.extend(klass.__subclasses__())


def reports_country_stats(cls: type) -> type:
    """Let every registered country, and each one registered later, make ``cls`` an owner of the stat columns that
    name it (``FrameColumn.owners``): their stats join ``cls.STATS_OWNED`` (and its subclasses'). Called once a
    neutral agent class is defined; returns ``cls``. The stats stay after a test-only country is removed."""
    from .countries import on_register

    on_register(lambda country: _add_owned_stats(cls, country))
    return cls


def uninvolved_titles(model: "LifeModel") -> list[str]:
    """The titles of the registered countries' stat columns that the model's frames do not carry (those of the
    countries it does not involve)."""
    from .countries import known_countries

    carried = set(frame_countries(model))
    return [column.title for column in _stat_columns(tuple(c for c in known_countries() if c.code not in carried))]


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
        income += (result.total - result.payroll_employee + result.underpayment_penalty) * rate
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
    """The titles of the money columns :func:`neutral_frame` adds for ``model`` (the neutral and captured ones)."""
    return [c.title for c in (*NEUTRAL_COLUMNS, *_own_columns(model)) if c.money]
