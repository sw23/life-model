# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. alias table: the legacy U.S. spellings on the neutral classes (``Country.aliases``).

Each name reads U.S. state, so the neutral classes hold none of it:

* ``Person``: the U.S. record's attributes (``filing_status``, ``agi_history``, the carryforwards, ...), read and
  written through :func:`~life_model.countries.us.profile.us_profile`;
* ``PaymentUnit``: the U.S. return's lines and methods (``agi()``, ``get_income_taxes_due()``, ``state``, ...), read
  from the unit's U.S. filing unit (:class:`~life_model.countries.us.filing_unit.USFilingUnit`);
* ``IncomeLedger``: the U.S. groupings of a person's income (``ordinary_taxable``, ``fica_wages``, ...,
  :mod:`life_model.countries.us.income_rules`).

They are permanent legacy spellings (documented in ``docs/countries.md``). Code in the U.S. pack reads the profile,
the filing unit and the functions directly; code outside it uses the neutral API.
"""

from typing import TYPE_CHECKING

from ...people.country_profile import Alias, AliasTable
from ...tax.income import IncomeLedger
from .income_rules import (
    add_deduction,
    ledger_fica_wages,
    ledger_net_investment_income,
    ledger_ordinary_taxable,
    ledger_preferential_income,
    ledger_retirement_income,
    ledger_self_employment_income,
    ledger_social_security_benefits,
    ledger_tax_exempt_interest,
    ledger_taxable_social_security,
    ledger_wages,
    set_taxable_social_security,
    totals_by_type_and_month,
)

if TYPE_CHECKING:
    from ...people.payment_unit import PaymentUnit

__all__ = ["US_ALIASES"]

#: The ``Person`` names over the U.S. record (:class:`~life_model.countries.us.profile.USProfile`).
PROFILE_NAMES = (
    "filing_status",
    "estimated_payments",
    "tax_payments",
    "taxes_owed",
    "tax_refund_due",
    "agi_history",
    "tax_returns",
    "charitable_carryforwards",
    "charitable_property_carryforwards",
    "capital_loss_carryforward",
    "retirement_distribution_history",
    "amt_credit_carryforward",
)

#: The ``PaymentUnit`` names over the U.S. filing unit's properties.
FILING_UNIT_PROPERTIES = (
    "filing_status",
    "taxable_income",
    "preferential_income",
    "net_investment_income",
    "total_itemized_deductions",
    "federal_deductions",
    "num_qualifying_children",
)

#: The ``PaymentUnit`` names over the U.S. filing unit's methods.
FILING_UNIT_METHODS = (
    "federal_deductions_combined",
    "charitable",
    "salt_deduction",
    "itemized_components",
    "agi",
    "state_income_tax_due",
    "taxable_social_security",
    "get_income_taxes_due",
    "projected_taxes",
    "projected_tax_for_estimates",
    "_apply_capital_loss_netting",
)


def unit_state(unit: "PaymentUnit") -> "str | None":
    """The head's U.S. state, which the U.S. return files in (``USFilingUnit.state``; None while the head lives
    outside the U.S.)."""
    return unit.members[0].state


def _person() -> dict[str, Alias]:
    return {name: Alias.profile(name) for name in PROFILE_NAMES}


def _payment_unit() -> dict[str, Alias]:
    aliases = {"state": Alias.function(unit_state)}
    aliases.update({name: Alias.filing_unit(name) for name in FILING_UNIT_PROPERTIES})
    aliases.update({name: Alias.filing_unit(name, method=True) for name in FILING_UNIT_METHODS})
    return aliases


def _income_ledger() -> dict[str, Alias]:
    return {
        "ordinary_taxable": Alias.function(ledger_ordinary_taxable),
        "preferential_income": Alias.function(ledger_preferential_income),
        "net_investment_income": Alias.function(ledger_net_investment_income),
        "tax_exempt_interest": Alias.function(ledger_tax_exempt_interest),
        "fica_wages": Alias.function(ledger_fica_wages),
        "self_employment_income": Alias.function(ledger_self_employment_income),
        "retirement_income": Alias.function(ledger_retirement_income),
        "wages": Alias.function(ledger_wages),
        "social_security_benefits": Alias.function(ledger_social_security_benefits),
        "taxable_social_security": Alias.function(ledger_taxable_social_security),
        "set_taxable_social_security": Alias.function(set_taxable_social_security, method=True),
        "add_deduction": Alias.function(add_deduction, method=True),
        "usd_entries": Alias.function(IncomeLedger.legacy_entries, method=True),
        "totals_by_type_and_month": Alias.function(totals_by_type_and_month, method=True),
    }


#: The U.S. pack's alias table.
US_ALIASES = AliasTable({"Person": _person(), "PaymentUnit": _payment_unit(), "IncomeLedger": _income_ledger()})
