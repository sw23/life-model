# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Size home closings funded from the household's available bank cash."""

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import TYPE_CHECKING, Any

from ..model import snap_money
from ..people.payment_unit import PaymentUnit

if TYPE_CHECKING:
    from ..people.person import Person
    from .home import HomePurchase


_CENT = Decimal("0.01")


class ClosingShortfall(ValueError):
    """Additional bank cash needed to close on the stated terms.

    ``required`` is the down payment the terms demand and ``available`` the bank cash left for it after
    closing costs and the retained floor, when the shortfall comes from sizing a down payment.
    """

    def __init__(self, amount: Decimal, *, required: Decimal | None = None, available: Decimal | None = None):
        self.amount = amount
        self.required = required
        self.available = available
        super().__init__(f"Home closing requires {amount:.2f} in additional bank cash")


def _money(value: Decimal | float, name: str) -> Decimal:
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0 or amount != amount.quantize(_CENT):
        raise ValueError(f"{name} must be a nonnegative amount in whole cents")
    return amount


def _bank_cash(owner: "Person") -> Decimal:
    balance = snap_money(PaymentUnit.for_member(owner).bank_account_balance)
    return Decimal(str(balance)).quantize(_CENT, rounding=ROUND_DOWN)


def _bank_cash_after_tax(owner: "Person") -> Decimal:
    """The household's bank cash less the tax it still owes this year and from last year's return."""
    from ..policies import unit_tax_holdback

    unit = PaymentUnit.for_member(owner)
    balance = snap_money(max(0.0, unit.bank_account_balance - unit_tax_holdback(unit, refresh_ledger=True)))
    return Decimal(str(balance)).quantize(_CENT, rounding=ROUND_DOWN)


def check_cash_purchase(
    owner: "Person",
    *,
    price: float,
    down_payment: float,
    principal: float,
    closing_costs: float,
    current_value: float | None,
    transfer_tax: float = 0.0,
) -> None:
    """Check purchase funding before registering a home or a mortgage (``transfer_tax``: the home's country's tax
    at closing, :func:`closing_transfer_tax`)."""
    price_amount = _money(price, "price")
    down = _money(down_payment, "down_payment")
    mortgage = _money(principal, "principal")
    if price_amount <= 0 or down + mortgage != price_amount or current_value not in (None, price):
        raise ValueError("A cash-funded purchase needs a positive price covered by the down payment and mortgage")
    shortfall = down + _money(closing_costs, "closing_costs") - _bank_cash(owner)
    if transfer_tax:
        shortfall += _money(transfer_tax, "transfer_tax")
    if shortfall > 0:
        raise ClosingShortfall(shortfall)


def cash_funded_down_payment(
    owner: "Person",
    *,
    price: Decimal | float,
    closing_costs: Decimal | float,
    cash_floor: Decimal | float,
    minimum_down_payment: Decimal | float,
    mortgage_limit: Decimal | float,
    down_payment_fraction: Decimal | float = Decimal(1),
    extra_down_payment: Decimal | float = Decimal(0),
    transfer_tax: Decimal | float = Decimal(0),
) -> Decimal:
    """Calculate a closing down payment from bank cash without moving balances or creating a loan.

    The required down payment (the minimum, or what the mortgage limit leaves) may use all bank cash
    above the closing costs and floor. The optional share above it (``down_payment_fraction`` and
    ``extra_down_payment``) comes only from cash left after the year's unpaid tax, so an optional
    payment doesn't leave that tax to forced sales. ``transfer_tax`` (the home's country's tax at closing,
    :func:`closing_transfer_tax`) is paid with the closing costs.
    """
    price = _money(price, "price")
    costs = _money(closing_costs, "closing_costs")
    if transfer_tax:
        costs += _money(transfer_tax, "transfer_tax")
    retained = _money(cash_floor, "cash_floor")
    minimum = _money(minimum_down_payment, "minimum_down_payment")
    limit = _money(mortgage_limit, "mortgage_limit")
    extra = _money(extra_down_payment, "extra_down_payment")
    fraction = Decimal(str(down_payment_fraction))
    if price <= 0 or minimum > price:
        raise ValueError("Price must be positive and the minimum down payment cannot exceed it")
    if not fraction.is_finite() or not 0 <= fraction <= 1:
        raise ValueError("down_payment_fraction must be between zero and one")

    available = _bank_cash(owner) - costs - retained
    required = max(minimum, price - limit)
    if available < required:
        raise ClosingShortfall(required - available, required=required, available=available)
    optional = max(Decimal(0), min(available, _bank_cash_after_tax(owner) - costs - retained))
    preferred = min(optional, (optional * fraction + extra).quantize(_CENT, rounding=ROUND_DOWN))
    return min(price, max(required, preferred))


@dataclass(frozen=True)
class ProspectiveHome:
    """A home about to be bought, as the transfer tax reads one (:meth:`~life_model.property_rules.PropertyRules.transfer_tax`)
    before it is built."""

    model: Any
    person: Any
    purchase: "HomePurchase | None"
    purchase_price: float
    jurisdiction: Any
    currency: str
    municipality: str | None = None


def closing_transfer_tax(
    owner: "Person",
    price: float,
    *,
    jurisdiction=None,
    currency: str | None = None,
    purchase: "HomePurchase | None" = None,
    municipality: str | None = None,
) -> float:
    """The transfer tax at closing on a home bought by ``owner`` for ``price``, in whole cents of the owner's payment
    currency: the :meth:`~life_model.property_rules.PropertyRules.transfer_tax` of the home's country (its
    ``jurisdiction``, by default the owner's residence) on a home in ``currency`` (the country's, if None) and in
    ``municipality``, bought by the terms of ``purchase`` (which say whether the buyer is a first-time buyer). 0.0 for a country
    without one (the U.S.)."""
    from ..countries import get_country
    from ..model import round_money
    from ..situs import resolve_situs

    place, held_in = resolve_situs(owner, jurisdiction=jurisdiction, currency=currency)
    rules = get_country(place.country).property_rules
    home = ProspectiveHome(owner.model, owner, purchase, price, place, held_in, municipality)
    charge = None if rules is None else rules.transfer_tax(home, price)
    if charge is None or charge.amount <= 0:
        return 0.0
    amount = charge.amount
    currency = PaymentUnit.for_member(owner).currency
    if charge.currency != currency:
        amount = owner.model.fx.convert(amount, charge.currency, currency)
    return round_money(amount)
