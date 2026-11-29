# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Asset classes and their markets (Plan 36-D7).

An asset-class key is ``"equity"``, ``"bond"`` or ``"cash"``, meaning that class in the home market of the
account's currency, or ``"<class>:<country>"`` (``"equity:US"``, ``"bond:CA"``), meaning the class in that
country's market. A market is identified by its country's currency, whose economy series
(``economy.currencies``) drive its returns.

A market in the account's own currency earns the economy's rate unchanged. A market in another currency
earns, in the account's currency, ``(1 + r_market) * (fx_t / fx_{t-1}) - 1`` a month, where ``r_market`` is the
market currency's monthly rate and ``fx`` is the number of account-currency units one market-currency unit
buys this month (``t``) and last month (``t-1``). A Canadian holding an S&P 500 fund in a CAD account therefore
gets the U.S. return plus the currency move.
"""

from typing import TYPE_CHECKING

from .countries import get_country

if TYPE_CHECKING:
    from .fx import FxService
    from .model import LifeModel

#: Maps an asset class to the economy rate that drives its return.
ASSET_CLASS_RATES: dict[str, str] = {
    "equity": "equity_return",
    "bond": "bond_return",
    "cash": "cash_yield",
}


def split_asset_class(key: str) -> tuple[str, str | None]:
    """Split an asset-class key into its class and its market's country code.

    ``"equity"`` gives ``("equity", None)`` (the home market); ``"equity:US"`` gives ``("equity", "US")``.

    Raises ValueError for an unknown class or a malformed key, and
    :class:`~life_model.countries.UnknownCountryError` (a ValueError) for an unregistered country.
    """
    asset_class, sep, market = key.partition(":")
    if asset_class not in ASSET_CLASS_RATES or (sep and not market):
        raise ValueError(
            f"Unknown asset class {key!r}; expected one of {list(ASSET_CLASS_RATES)}, optionally with a market "
            "country ('equity:US')"
        )
    if not sep:
        return asset_class, None
    get_country(market)
    return asset_class, market


def market_currency(market: str | None, account_currency: str) -> str:
    """The currency of a market country (None: the home market, so ``account_currency``)."""
    return account_currency if market is None else get_country(market).currency.code


def resolve_asset_class(key: str, account_currency: str) -> tuple[str, str]:
    """``(economy rate name, market currency)`` of an asset-class key held in ``account_currency``."""
    asset_class, market = split_asset_class(key)
    return ASSET_CLASS_RATES[asset_class], market_currency(market, account_currency)


def market_monthly_rate(model: "LifeModel", rate_name: str, market: str, account_currency: str) -> float:
    """This month's return (percent), in ``account_currency``, of the ``rate_name`` class in the market whose
    currency is ``market``: the economy's monthly rate in the home market, else that rate with this month's
    exchange-rate move (:func:`cross_market_rate`)."""
    rate = model.economy.monthly_rate(rate_name, currency=market)
    if market == account_currency:
        return rate
    year, month = model.year, model.month
    before = (year, month - 1) if month > 1 else (year - 1, 12)
    return cross_market_rate(rate, model.fx, market, account_currency, (year, month), before)


def market_annual_rate(model: "LifeModel", rate_name: str, market: str, account_currency: str, year: int) -> float:
    """``year``'s return (percent), in ``account_currency``, of the class in ``market``: the compound of the
    year's :func:`market_monthly_rate`, so the market's annual rate with the December-to-December move."""
    rate = model.economy.rate(rate_name, year, currency=market)
    if market == account_currency:
        return rate
    return cross_market_rate(rate, model.fx, market, account_currency, (year, 12), (year - 1, 12))


def cross_market_rate(
    rate: float, fx: "FxService", market: str, account_currency: str, now: tuple[int, int], before: tuple[int, int]
) -> float:
    """A market return ``rate`` (percent) seen from ``account_currency``:
    ``(1 + rate) * (fx_now / fx_before) - 1``, with ``fx`` in account-currency units per market-currency unit
    at the months ``now`` and ``before`` (``(year, month)``)."""
    ratio = fx.rate(market, account_currency, *now) / fx.rate(market, account_currency, *before)
    return ((1 + rate / 100) * ratio - 1) * 100
