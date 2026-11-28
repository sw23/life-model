# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Currencies: ISO 4217 codes with the display details a money formatter needs.

A :class:`Currency` is plain metadata. Amounts stay plain floats in their holder's currency; a
currency code (``"USD"``) travels with the agent or entry that holds the amount. The table holds the
currencies the model supports (USD, CAD). Tests register stub currencies (``ZZD``) with
:func:`register_currency` and remove them with :func:`unregister_currency`.
"""

from dataclasses import dataclass
from typing import Final

__all__ = [
    "Currency",
    "UnknownCurrencyError",
    "get_currency",
    "known_currencies",
    "register_currency",
    "unregister_currency",
]


class UnknownCurrencyError(ValueError):
    """A currency code with no entry in the currency table (an error, never a silent fallback)."""


@dataclass(frozen=True)
class Currency:
    """An ISO 4217 currency and how its amounts are displayed."""

    #: The three-letter ISO 4217 code (``"USD"``).
    code: str
    #: The display symbol (``"$"``).
    symbol: str
    #: Minor-unit digits (2 for cents).
    decimals: int
    #: Whether the symbol precedes the amount (``$1`` rather than ``1 $``).
    symbol_first: bool = True

    def __post_init__(self) -> None:
        if not (isinstance(self.code, str) and len(self.code) == 3 and self.code.isascii() and self.code.isupper()):
            raise ValueError(f"a currency code is three uppercase letters (ISO 4217), got {self.code!r}")
        if not self.symbol:
            raise ValueError(f"currency {self.code} needs a symbol")
        if not (isinstance(self.decimals, int) and 0 <= self.decimals <= 4):
            raise ValueError(f"currency {self.code} decimals must be an integer 0-4, got {self.decimals!r}")

    def __str__(self) -> str:
        return self.code


#: The currencies the model supports, by code. ``CA$`` is the unambiguous international symbol; how
#: ``explain()`` writes CAD amounts is an open question for the Canadian work (Plan 35).
_BUILT_IN: Final = (
    Currency("USD", "$", 2),
    Currency("CAD", "CA$", 2),
)

_CURRENCIES: dict[str, Currency] = {c.code: c for c in _BUILT_IN}
_TEST_ONLY: set[str] = set()


def get_currency(code: "str | Currency") -> Currency:
    """The :class:`Currency` for an ISO 4217 ``code`` (or a :class:`Currency`); raises :class:`UnknownCurrencyError` otherwise.

    Codes are case-sensitive: ``"usd"`` is an error whose message names ``"USD"``.
    """
    if isinstance(code, Currency):
        code = code.code
    found = _CURRENCIES.get(code)
    if found is not None:
        return found
    hint = ""
    if isinstance(code, str) and code.upper() in _CURRENCIES:
        hint = f"; did you mean {code.upper()!r}? Codes are uppercase"
    raise UnknownCurrencyError(f"unknown currency {code!r} (known: {', '.join(_CURRENCIES)}{hint})")


def known_currencies() -> tuple[Currency, ...]:
    """Every registered currency, in registration order (the built-in ones first)."""
    return tuple(_CURRENCIES.values())


def register_currency(currency: Currency, *, test_only: bool = False) -> Currency:
    """Add ``currency`` to the table and return it.

    Registering an equal currency again is a no-op; a different currency under a known code is an
    error. ``test_only`` marks a stub that :func:`unregister_currency` may remove.
    """
    existing = _CURRENCIES.get(currency.code)
    if existing is not None:
        if existing == currency:
            return existing
        raise ValueError(f"currency {currency.code} is already registered as {existing!r}")
    _CURRENCIES[currency.code] = currency
    if test_only:
        _TEST_ONLY.add(currency.code)
    return currency


def unregister_currency(code: str) -> None:
    """Remove a currency registered with ``test_only=True`` (built-in currencies cannot be removed)."""
    if code not in _TEST_ONLY:
        raise ValueError(f"only a test-only currency can be unregistered, not {code!r}")
    _TEST_ONLY.discard(code)
    del _CURRENCIES[code]
