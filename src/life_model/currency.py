# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Currencies: ISO 4217 codes with the display details a money formatter needs.

A :class:`Currency` is plain metadata. Amounts stay plain floats in their holder's currency; a
currency code (``"USD"``) travels with the agent or entry that holds the amount. The table holds the
currencies of the registered country packs: registering a pack's ``Country`` registers its currency. Tests register
stub currencies (``ZZD``) with :func:`register_currency` and remove them with :func:`unregister_currency`.

:func:`format_money` is the one money formatter: every rendered amount (``explain()``, the CLI,
reconciliation reports, event messages, the notebook tables) goes through it.
"""

from dataclasses import dataclass

__all__ = [
    "Currency",
    "UnknownCurrencyError",
    "format_amount",
    "format_money",
    "get_currency",
    "known_currencies",
    "register_currency",
    "unit_name",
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
    #: What prose calls an amount of it (``"dollars"``); None: its code (``"ZZD"``).
    unit_name: str | None = None

    def __post_init__(self) -> None:
        if not (isinstance(self.code, str) and len(self.code) == 3 and self.code.isascii() and self.code.isupper()):
            raise ValueError(f"a currency code is three uppercase letters (ISO 4217), got {self.code!r}")
        if not self.symbol:
            raise ValueError(f"currency {self.code} needs a symbol")
        if not (isinstance(self.decimals, int) and 0 <= self.decimals <= 4):
            raise ValueError(f"currency {self.code} decimals must be an integer 0-4, got {self.decimals!r}")

    def __str__(self) -> str:
        return self.code


#: The registered currencies, by code.
_CURRENCIES: dict[str, Currency] = {}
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
    """Every registered currency, in registration order (the country packs' first)."""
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
    """Remove a currency registered with ``test_only=True`` (a country pack's cannot be removed)."""
    if code not in _TEST_ONLY:
        raise ValueError(f"only a test-only currency can be unregistered, not {code!r}")
    _TEST_ONLY.discard(code)
    del _CURRENCIES[code]


def _default_currency() -> Currency:
    """The default country's currency (:func:`~life_model.countries.default_country`): what an amount with no currency
    of its own is in."""
    from .countries import default_country, get_country  # (countries imports this module)

    return get_country(default_country()).currency


def _default_currency_code() -> str:
    """The default country's currency code (a record's currency when none is given)."""
    return _default_currency().code


def unit_name(currency: "str | Currency | None" = None) -> str:
    """What prose calls amounts in ``currency`` ("All amounts in nominal dollars"): its :attr:`Currency.unit_name`,
    else its code. None is the default country's currency."""
    unit = _default_currency() if currency is None else get_currency(currency)
    return unit.unit_name or unit.code


def format_money(
    value: float, currency: "str | Currency | None" = None, *, cents: bool = False, signed: bool = False
) -> str:
    """``value`` as money in ``currency``: ``format_money(-1234.5)`` is ``"-$1,234"``.

    Args:
        value: The amount, in ``currency``.
        currency: An ISO 4217 code or a :class:`Currency`. None is the default country's currency; a caller with a
            model passes ``model.reporting_currency``.
        cents: Show the currency's minor units (``"$1,234.50"``); otherwise round to a whole unit.
        signed: Prefix a positive amount with ``+`` (a delta: ``"+$12"``). Zero has no sign.

    The sign precedes the symbol (``"-$5"``), thousands are comma-separated, and rounding is
    Python's (round half to even on the binary value). A currency whose symbol follows the amount
    renders ``"-1,234 kr"``.
    """
    unit = _default_currency() if currency is None else get_currency(currency)
    sign = "-" if value < 0 else "+" if signed and value > 0 else ""
    amount = f"{abs(value):,.{unit.decimals if cents else 0}f}"
    return f"{sign}{unit.symbol}{amount}" if unit.symbol_first else f"{sign}{amount} {unit.symbol}"


def format_amount(value: float, currency: "str | Currency | None" = None, spec: str = ",.0f") -> str:
    """``value`` formatted with the format spec ``spec`` beside ``currency``'s symbol: ``format_amount(1234.5, "USD")``
    is ``"$1,234"``, ``format_amount(-5, "USD", ",.2f")`` is ``"$-5.00"``, and a currency whose symbol follows the
    amount renders ``"1,234 kr"``.

    The amount is Python's own formatting of ``value`` (the sign stays with the number), so for a currency whose
    symbol comes first it is ``f"{symbol}{value:{spec}}"`` exactly. Where text shows an amount the way such an f-string
    did, this writes it in any currency; :func:`format_money` is the general form, with the sign before the symbol.
    None is the default country's currency.
    """
    unit = _default_currency() if currency is None else get_currency(currency)
    amount = format(value, spec)
    return f"{unit.symbol}{amount}" if unit.symbol_first else f"{amount} {unit.symbol}"
