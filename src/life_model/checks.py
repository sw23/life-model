# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Money-conservation checks; :mod:`life_model.invariants` runs them with the other yearly invariants.

**Money conservation.** For every simulated year, the change in household net worth (assets minus
liabilities, measured independently of the ledger by
:func:`~life_model.ledger.household_balance_sheet`) must equal the year's net external flow on the
cash-flow ledger (inflows minus outflows; transfers between household accounts net to zero), to
within a dollar (or, past ten trillion, to within the rounding of floating-point amounts that large:
:data:`ROUNDING_SHARE`). A residual is money the simulation created or destroyed without recording why.

The model records an opening and a closing balance sheet around each simulated year and each
simulated month (when it collects data), along with the range of ledger entries posted during it,
so the check also works on a finished run. The monthly check (``monthly=True``) is the finer guard:
every month's change in net worth must equal that month's ledger flows.

**Currencies.** In a model with more than one currency, money is conserved in each currency on
its own (that currency's balance-sheet lines against its entries, an ``fx_conversion`` leg counting as an
external flow) and in the reporting currency (every entry converted at its month's rate, plus the
``fx_revaluation`` entries that carry the rate changes). ``currency=`` selects one currency's records.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .ledger import BalanceSheet, LedgerEntry
    from .model import LifeModel

#: Default tolerance of the conservation check, in dollars per year.
CONSERVATION_TOLERANCE = 1.0
#: The share of the largest amount added up that is taken as rounding where it is more than the tolerance (from ten
#: trillion): a few hundred times the precision of a float, for a year's few hundred additions.
ROUNDING_SHARE = 1e-13


@dataclass(frozen=True)
class YearBalances:
    """Balance sheets around one ``step()`` and the ledger entries posted during it."""

    year: int
    opening: "BalanceSheet"
    closing: "BalanceSheet"
    #: ``[ledger_start, ledger_end)`` is the slice of ``model.ledger`` posted during the step.
    ledger_start: int
    ledger_end: int


@dataclass(frozen=True)
class MonthBalances:
    """Balance sheets around one simulated month and the ledger entries posted during it."""

    year: int
    month: int
    opening: "BalanceSheet"
    closing: "BalanceSheet"
    ledger_start: int
    ledger_end: int


@dataclass(frozen=True)
class ConservationRecord:
    """One year (or, with ``month`` set, one month) of the conservation check."""

    year: int
    opening_net_worth: float
    closing_net_worth: float
    inflows: float
    outflows: float
    #: The month (1-12) of a monthly record; None for a year.
    month: int | None = None

    @property
    def change(self) -> float:
        """Closing minus opening net worth."""
        return self.closing_net_worth - self.opening_net_worth

    @property
    def net_flow(self) -> float:
        """Ledger inflows minus outflows."""
        return self.inflows - self.outflows

    @property
    def residual(self) -> float:
        """Net-worth change the ledger does not explain (0 when money is conserved)."""
        return self.change - self.net_flow

    def ok(self, tolerance: float = CONSERVATION_TOLERANCE) -> bool:
        """Whether the residual is within ``tolerance``, or within the rounding of the amounts it is the difference of."""
        largest = max(abs(self.opening_net_worth), abs(self.closing_net_worth), abs(self.inflows), abs(self.outflows))
        return abs(self.residual) <= max(tolerance, ROUNDING_SHARE * largest)


class ConservationError(AssertionError):
    """Raised by :func:`assert_conservation` when a year's net worth changed by more (or less) than
    the ledger's net flow."""


_REVALUATION = "fx_revaluation"


def entry_value(model: "LifeModel", entry: "LedgerEntry") -> float:
    """``entry.amount`` in the reporting currency, at the rate of the entry's month."""
    reporting = model.reporting_currency
    if entry.currency == reporting:
        return entry.amount
    return model.fx.convert(entry.amount, entry.currency, reporting, when=(entry.year, entry.month))


def flows(model: "LifeModel", entries: "list[LedgerEntry]", currency: str | None = None) -> tuple[float, float]:
    """``(inflows, outflows)`` of ``entries``: in the reporting currency (``currency=None``; in a model with
    more than one currency, every entry converted at its month's rate, revaluation included), or in one
    ``currency`` (that currency's entries only, revaluation excluded)."""
    if currency is None and not model.multi_currency:
        return sum(e.amount for e in entries if e.is_inflow), sum(e.amount for e in entries if e.is_outflow)
    if currency is None:
        return (
            sum(entry_value(model, e) for e in entries if e.is_inflow),
            sum(entry_value(model, e) for e in entries if e.is_outflow),
        )
    mine = [e for e in entries if e.currency == currency and e.kind != _REVALUATION]
    return sum(e.amount for e in mine if e.is_inflow), sum(e.amount for e in mine if e.is_outflow)


def net_worth_in(sheet: "BalanceSheet", currency: str | None) -> float:
    """``sheet``'s net worth in the reporting currency (``currency=None``), or of one currency's lines."""
    if currency is None:
        return sheet.net_worth
    part = sheet.by_currency().get(currency)
    return 0.0 if part is None else part.net_worth


def currencies_checked(model: "LifeModel") -> "list[str | None]":
    """The conservation passes a model needs: the reporting currency (None), then, in a model with more than
    one currency, each currency on its own."""
    return [None, *model.currencies] if model.multi_currency else [None]


def record_between(
    model: "LifeModel",
    year: int,
    opening: "BalanceSheet",
    closing: "BalanceSheet",
    entries: "list[LedgerEntry]",
    *,
    month: int | None = None,
    currency: str | None = None,
) -> ConservationRecord:
    """The record of ``entries`` against the change from ``opening`` to ``closing``, in the reporting currency or in
    ``currency``."""
    inflows, outflows = flows(model, entries, currency)
    return ConservationRecord(
        year=year,
        month=month,
        opening_net_worth=net_worth_in(opening, currency),
        closing_net_worth=net_worth_in(closing, currency),
        inflows=inflows,
        outflows=outflows,
    )


def _record(model: "LifeModel", balances, month: int | None = None, currency: str | None = None) -> ConservationRecord:
    entries = model.ledger.between(balances.ledger_start, balances.ledger_end)
    return record_between(
        model, balances.year, balances.opening, balances.closing, entries, month=month, currency=currency
    )


def conservation_records(
    model: "LifeModel", *, monthly: bool = False, currency: str | None = None
) -> list[ConservationRecord]:
    """One :class:`ConservationRecord` per simulated year, or per simulated month with ``monthly=True``
    (requires a model that collected data). Amounts are in the reporting currency, or in ``currency`` for that
    currency's own conservation."""
    if monthly:
        return [_record(model, balances, balances.month, currency) for balances in model.month_balance_sheets.values()]
    return [_record(model, balances, currency=currency) for balances in model.balance_sheets.values()]


def check_conservation(
    model: "LifeModel", *, tolerance: float = CONSERVATION_TOLERANCE, monthly: bool = False, currency: str | None = None
) -> list[ConservationRecord]:
    """The years (or months, with ``monthly=True``) whose residual exceeds ``tolerance`` dollars and the rounding of
    their amounts (empty when money is conserved), in the reporting currency or in ``currency``."""
    return [
        record for record in conservation_records(model, monthly=monthly, currency=currency) if not record.ok(tolerance)
    ]


def account_residuals(
    model: "LifeModel", year: int, *, tolerance: float = 0.01, month: int | None = None
) -> dict[str, float]:
    """Per-account diagnostic for ``year`` (or one ``month`` of it): each balance-sheet line's change
    minus the ledger's net posting to that label, for lines where they differ by more than
    ``tolerance``.
    """
    balances = model.balance_sheets[year] if month is None else model.month_balance_sheets[(year, month)]
    entries = model.ledger.between(balances.ledger_start, balances.ledger_end)
    posted: dict[str, float] = {}
    for entry in entries:
        if entry.kind == _REVALUATION:  # a reporting-currency measure, not a movement of the line's money
            continue
        if entry.from_account is not None:
            posted[entry.from_account] = posted.get(entry.from_account, 0.0) - entry.amount
        if entry.to_account is not None:
            posted[entry.to_account] = posted.get(entry.to_account, 0.0) + entry.amount
    labels = set(balances.opening.lines) | set(balances.closing.lines) | set(posted)
    residuals = {}
    for label in sorted(labels):
        change = balances.closing.lines.get(label, 0.0) - balances.opening.lines.get(label, 0.0)
        residual = change - posted.get(label, 0.0)
        if abs(residual) > tolerance:
            residuals[label] = residual
    return residuals


def assert_conservation(
    model: "LifeModel", *, tolerance: float = CONSERVATION_TOLERANCE, monthly: bool = False
) -> None:
    """Raise :class:`ConservationError` naming every year (every month with ``monthly=True``), and the
    accounts, where net worth moved without a matching ledger flow."""
    if not model.balance_sheets and not model.month_balance_sheets:
        raise ConservationError("No balance sheets were recorded (build the model with collect_data=True and run it)")
    failures = [
        (currency, record)
        for currency in currencies_checked(model)
        for record in check_conservation(model, tolerance=tolerance, monthly=monthly, currency=currency)
    ]
    if not failures:
        return
    lines = []
    for currency, record in failures[:10]:
        when = f"{record.year}-{record.month:02d}" if record.month is not None else f"{record.year}"
        if currency is not None:
            when += f" ({currency})"
        lines.append(
            f"{when}: net worth changed {record.change:,.2f} but the ledger's net flow is "
            f"{record.net_flow:,.2f} (residual {record.residual:,.2f})"
        )
        for label, residual in account_residuals(model, record.year, month=record.month).items():
            name = model.ledger.describe(label)
            lines.append(f"    {name} [{label}]: {residual:,.2f}")
    raise ConservationError("Money was not conserved:\n" + "\n".join(lines))
