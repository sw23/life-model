# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. death rules: the §1014 basis step-up and the federal estate tax.

The U.S. tax system reaches them through ``basis_at_death`` and ``estate_tax``, in the order
:mod:`life_model.death` fixes. The U.S. has no death rule of its own besides the step-up (there is no deemed
disposition, and the decedent's income for the year stays on the survivor's joint return or passes to the heir).
"""

from typing import Any

from ...death import Charge, Estate

__all__ = ["ESTATE_TAX_SINK", "us_basis_at_death", "us_estate_tax"]

#: Where the federal estate tax is paid.
ESTATE_TAX_SINK = "IRS: estate tax"


def us_basis_at_death(asset: Any, *, share: float = 1.0) -> float | None:
    """Reset the basis of an inherited taxable account to fair market value (IRC §1014): ``share`` (the whole
    account, or half of a spouse's joint account under §2040(b)) for a brokerage account, None for any other asset.
    Gifts and trust funding keep carryover basis: only the death transfer steps up."""
    from ...account.brokerage import BrokerageAccount

    return share if isinstance(asset, BrokerageAccount) else None


def us_estate_tax(estate: Estate) -> Charge | None:
    """The federal estate tax on ``estate``'s taxable base in dollars (the gross estate net of the marital share,
    final expenses and debts) above the exemption left after lifetime taxable gifts, at the configured rate; None when
    nothing is due. Documented simplifications: no state estate taxes, and the tax is charged to the residual
    inheritor (no per-beneficiary apportionment of who pays)."""
    decedent = estate.decedent
    federal = decedent.model.config.tax.federal
    exemption = getattr(federal, "estate_tax_exemption", 15000000)
    # Lifetime taxable gifts (e.g. irrevocable trust funding above the annual exclusion) consume the unified
    # exemption.
    exemption = max(0.0, exemption - decedent.estate_exemption_used)
    rate = getattr(federal, "estate_tax_rate", 40.0)
    taxable = max(0.0, estate.taxable_base_in("USD") - exemption)
    tax = taxable * (rate / 100)
    if tax > 0:
        return Charge(tax, "USD", ESTATE_TAX_SINK, "estate tax")
    return None
