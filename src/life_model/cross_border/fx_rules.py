# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Currency in the tax base: each system's conversion rule and its rule for foreign-exchange gains.

**Conversion.** :class:`FxConversion` says how a system converts an income entry in another currency into its own:
at the rate of the entry's month (``"spot_month"``) or at the year's average rate (``"annual_average"``), per income
category (:func:`~.income.income_category`).

**Foreign-exchange gains.** :class:`FxGainRule` says how a system taxes a gain or loss that comes only from the
exchange rate, on a disposition of a foreign-currency amount or the repayment of a foreign-currency liability:
whether gains are taxable, whether losses are deductible, and a de-minimis amount exempt per year or per
transaction. :func:`asset_fx_gain` and :func:`liability_fx_gain` measure such a gain in the system's currency against
the rate the amount was acquired or borrowed at. A gain on a foreign-currency asset other than currency (a fund) is
measured in the system's currency against the system's own basis (:mod:`.moves`), so it includes the currency move.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from .income import income_category

__all__ = ["ANNUAL_AVERAGE", "SPOT_MONTH", "FxConversion", "FxGainRule", "asset_fx_gain", "liability_fx_gain"]

SPOT_MONTH = "spot_month"
ANNUAL_AVERAGE = "annual_average"
_RULES = (SPOT_MONTH, ANNUAL_AVERAGE)

YearMonth = tuple[int, int]


@dataclass(frozen=True)
class FxConversion:
    """A system's conversion rule: ``default`` for every category not in ``by_category`` (category -> rule)."""

    default: str = SPOT_MONTH
    by_category: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for rule in (self.default, *self.by_category.values()):
            if rule not in _RULES:
                raise ValueError(f"FxConversion: a rule must be one of {_RULES}, got {rule!r}")
        object.__setattr__(self, "by_category", MappingProxyType(dict(self.by_category)))

    def rule_for(self, category: str) -> str:
        return self.by_category.get(category, self.default)

    def amount(self, entry: Any, currency: str, fx: Any, year: int, *, field: str = "amount") -> float:
        """``entry``'s ``field`` in ``currency`` under the rule for its category (an entry without a year is in
        ``year``)."""
        value = getattr(entry, field)
        if entry.currency is None or entry.currency == currency:
            return value
        if self.rule_for(income_category(entry)) == SPOT_MONTH:
            return entry.amount_in(currency, fx, field=field)
        return value * fx.annual_average(entry.currency, currency, entry.year if entry.year is not None else year)


@dataclass(frozen=True)
class FxGainRule:
    """How a system taxes foreign-exchange gains (see the module docstring). ``per`` is ``"year"`` (the de-minimis
    amount applies to the year's net gain) or ``"transaction"`` (to each gain). By default the de-minimis amount is
    taken off the gain (an exemption); with ``threshold`` a gain at or under it is not taxed and a larger gain is
    taxed in full."""

    taxable: bool = True
    losses_deductible: bool = True
    de_minimis: float = 0.0
    per: str = "year"
    threshold: bool = False

    def __post_init__(self) -> None:
        if self.per not in ("year", "transaction"):
            raise ValueError(f"FxGainRule.per must be 'year' or 'transaction', got {self.per!r}")
        if self.de_minimis < 0:
            raise ValueError("FxGainRule.de_minimis must be non-negative")

    def taxable_amount(self, gains: Iterable[float]) -> float:
        """The year's taxable amount (negative: a deductible loss) from its foreign-exchange ``gains``."""
        if not self.taxable:
            return 0.0
        gains = list(gains)
        if self.per == "transaction":
            total = 0.0
            for gain in gains:
                if gain > 0:
                    total += self._gain(gain)
                elif self.losses_deductible:
                    total += min(0.0, gain + self.de_minimis)
            return total
        net = sum(gains)
        if net > 0:
            return self._gain(net)
        return min(0.0, net + self.de_minimis) if self.losses_deductible else 0.0

    def _gain(self, gain: float) -> float:
        if self.threshold:
            return gain if gain > self.de_minimis else 0.0
        return max(0.0, gain - self.de_minimis)


def asset_fx_gain(
    amount: float, currency: str, system_currency: str, acquired: YearMonth, disposed: YearMonth, fx: Any
) -> float:
    """The exchange gain on disposing of ``amount`` of ``currency`` acquired in ``acquired``, in ``system_currency``:
    its value at the disposal month's rate less its value at the acquisition month's."""
    if currency == system_currency:
        return 0.0
    return fx.convert(amount, currency, system_currency, when=disposed) - fx.convert(
        amount, currency, system_currency, when=acquired
    )


def liability_fx_gain(
    principal: float, currency: str, system_currency: str, borrowed: YearMonth, repaid: YearMonth, fx: Any
) -> float:
    """The exchange gain on repaying ``principal`` of a ``currency`` liability borrowed in ``borrowed``, in
    ``system_currency``: what it was worth when borrowed less what repaying it costs now (a gain when the
    liability's currency has weakened)."""
    if currency == system_currency:
        return 0.0
    return fx.convert(principal, currency, system_currency, when=borrowed) - fx.convert(
        principal, currency, system_currency, when=repaid
    )
