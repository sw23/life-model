# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``TaxUnit``, an alias of the payment unit kept for compatibility.

Paying and filing are separate: paying lives in :mod:`life_model.people.payment_unit`
(:class:`~life_model.people.payment_unit.PaymentUnit`: the waterfall, bills, floors and the cash side of
settlement) and filing in :mod:`life_model.countries.us.filing_unit`
(:class:`~life_model.countries.us.filing_unit.USFilingUnit`: the U.S. return). ``TaxUnit`` is
``PaymentUnit`` itself, and its U.S. return methods (``agi``, ``get_income_taxes_due``, ...) forward to the
unit's U.S. filing unit. New code uses the payment unit and its filing units.
"""

from ..countries.us.filing_unit import _pays_during_year, tax_for_estimates
from .payment_unit import (
    _OPTIONAL_SOURCES,
    DEFAULT_WITHDRAWAL_ORDER,
    WITHDRAWAL_FLOOR_SOURCES,
    BillLine,
    PaymentUnit,
    _add_refund,
    _BillLine,
    _clear_owed,
    _floor_key,
    _loan_lines,
    tax_due_label,
    tax_refund_label,
    validate_withdrawal_floors,
    validate_withdrawal_order,
)

#: The payment unit under its legacy name (the same class).
TaxUnit = PaymentUnit

__all__ = [
    "DEFAULT_WITHDRAWAL_ORDER",
    "WITHDRAWAL_FLOOR_SOURCES",
    "_OPTIONAL_SOURCES",
    "BillLine",
    "PaymentUnit",
    "TaxUnit",
    "_BillLine",
    "_add_refund",
    "_clear_owed",
    "_floor_key",
    "_loan_lines",
    "_pays_during_year",
    "tax_due_label",
    "tax_for_estimates",
    "tax_refund_label",
    "validate_withdrawal_floors",
    "validate_withdrawal_order",
]
