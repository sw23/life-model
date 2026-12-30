# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. death rules: the §1014 basis step-up and the federal estate tax.

The U.S. tax system reaches them through ``basis_at_death`` and ``estate_tax``, in the order
:mod:`life_model.death` fixes. The U.S. has no death rule of its own besides the step-up (there is no deemed
disposition, and the decedent's income for the year is on the survivor's joint return or on a final return of their
own, which the heir pays).

**Whose estate.** A citizen, or a person domiciled in the U.S. at death (living there in the death month; a green card
or the joint-filing election alone does not make one, Treas. Reg. §20.0-1(b)), is taxed on the worldwide estate,
valued in dollars at the death month's rate. Anyone else is taxed only on the estate situated in the
U.S. (:func:`nonresident_estate_tax`): the tax of IRC §2001(c) less a credit of $13,000 (§2102(b)(1), which shelters
$60,000), or under a treaty with a prorated credit (``Treaty.estate``, :func:`prorated_unified_credit`) the citizen's
credit times the U.S. share of the gross estate (§2102(b)(3)) when that is larger. The U.S. taxes a non-resident's
estate as the country of the property (``taxes_nonresident_estates``). Insurance on a non-resident's life is not property
in the U.S. (§2105(a)); it counts in the whole estate that the prorated credit is measured by (§2103).

**Life insurance** on the decedent is in the gross estate, whoever gets it: paid to the estate it is part of what the
estate holds (§2042(1)), and paid to somebody else it is the insured's while they own the policy (§2042(2)), as they
always do here.

**The marital deduction** is allowed only for a surviving spouse who is a U.S. citizen at the death (IRC §2056(d)(1),
and through §2106(a)(3) for a non-resident's estate): the value passing to a spouse who is not (a green-card holder,
say) is taxed, in any model. A qualified domestic trust (§2056(d)(2)) and a spouse naturalized before the return is
filed (§2056(d)(4)) are not modeled.
"""

from collections.abc import Mapping
from typing import Any

from ...death import Charge, Estate
from .profile import us_record

__all__ = [
    "ESTATE_TAX_SCHEDULE",
    "ESTATE_TAX_SINK",
    "NONRESIDENT_ESTATE_CREDIT",
    "nonresident_estate_tax",
    "prorated_unified_credit",
    "tentative_tax",
    "us_basis_at_death",
    "us_estate_tax",
]

#: Where the federal estate tax is paid.
ESTATE_TAX_SINK = "IRS: estate tax"

#: The estate tax rate schedule, ``(over, tax on that amount, percent on the excess)``.
# vintage: statutory (2013 on), source: IRC §2001(c)
ESTATE_TAX_SCHEDULE = (
    (0.0, 0.0, 18.0),
    (10_000.0, 1_800.0, 20.0),
    (20_000.0, 3_800.0, 22.0),
    (40_000.0, 8_200.0, 24.0),
    (60_000.0, 13_000.0, 26.0),
    (80_000.0, 18_200.0, 28.0),
    (100_000.0, 23_800.0, 30.0),
    (150_000.0, 38_800.0, 32.0),
    (250_000.0, 70_800.0, 34.0),
    (500_000.0, 155_800.0, 37.0),
    (750_000.0, 248_300.0, 39.0),
    (1_000_000.0, 345_800.0, 40.0),
)
#: The unified credit of a non-resident alien's estate (the tax on $60,000).
# vintage: statutory, source: IRC §2102(b)(1)
NONRESIDENT_ESTATE_CREDIT = 13_000.0


def tentative_tax(amount: float) -> float:
    """The §2001(c) tax on ``amount`` dollars."""
    if amount <= 0:
        return 0.0
    over, base, rate = next(row for row in reversed(ESTATE_TAX_SCHEDULE) if amount > row[0])
    return base + (amount - over) * rate / 100


def prorated_unified_credit(treaty: Any) -> bool:
    """Whether ``treaty``'s estate article (``Treaty.estate``: a mapping or a record with the field) gives a
    resident of the other country the prorated unified credit (``prorated_unified_credit``)."""
    article = getattr(treaty, "estate", None)
    if article is None:
        return False
    if isinstance(article, Mapping):
        return bool(article.get("prorated_unified_credit", False))
    return bool(getattr(article, "prorated_unified_credit", False))


def _us_estate(estate: Estate) -> bool:
    """Whether the U.S. taxes ``estate``'s worldwide value: the decedent is a U.S. citizen or is domiciled in the U.S.
    (lives there) in the death month."""
    decedent = estate.decedent
    year, month = estate.month
    return decedent.is_citizen("US", year, month) or decedent.residence_at(year, month).country == "US"


def _taxable_base(estate: Estate) -> float:
    """``estate``'s taxable base in dollars: with the marital deduction only for a spouse who is a U.S. citizen at the
    death (a person given no citizenship is a citizen of the country of first residence)."""
    decedent = estate.decedent
    if estate.marital_share > 0:
        spouse = estate.inheritor if estate.is_spouse else getattr(decedent, "spouse", None)
        if spouse is None or not spouse.is_citizen("US", *estate.month):
            return estate.base_without_marital_share_in("USD")
    return estate.taxable_base_in("USD")


def us_basis_at_death(asset: Any, *, share: float = 1.0) -> float | None:
    """How far the basis of a brokerage account, a bond fund or a home moves to its fair market value, up or down, at a
    death (IRC §1014(a)(1)); None for any other asset. It is the decedent's ``share``: all of their own property, half of what
    spouses own jointly (§1014(b)(9), §2040(b)). Of community property the survivor's half moves too (§1014(b)(6)), so
    all of it does: :func:`~life_model.property_rules.is_community_property`. Gifts and trust funding keep carryover
    basis: only the death transfer steps up. Simplification: half also for a surviving spouse who is not a citizen,
    whose joint property §2056(d)(1)(B) counts in the estate by who paid for it."""
    from ...account.brokerage import BrokerageAccount
    from ...account.fixed_income import FixedIncomeHolding
    from ...housing.home import Home
    from ...property_rules import is_community_property

    if isinstance(asset, FixedIncomeHolding):
        # One owner's, always: a holding cannot be joint. Other kinds than a fund carry no gain, only interest (§1014(c)).
        return share if asset.kind == "bond_fund" else None
    if not isinstance(asset, (BrokerageAccount, Home)):
        return None
    return 1.0 if share < 1.0 and is_community_property(asset) else share


def us_estate_tax(estate: Estate) -> Charge | None:
    """The federal estate tax on ``estate``'s taxable base in dollars (the gross estate net of the marital share,
    final expenses and debts) above the exemption left after lifetime taxable gifts, at the configured rate; None when
    nothing is due. Documented simplifications: no state estate taxes, and the tax is charged to the residual
    inheritor (no per-beneficiary apportionment of who pays)."""
    decedent = estate.decedent
    if decedent.model.multi_country and not _us_estate(estate):
        return nonresident_estate_tax(estate)
    federal = decedent.model.config_for_year(estate.month[0]).tax.federal
    exemption = getattr(federal, "estate_tax_exemption", 15000000)
    # Lifetime taxable gifts (e.g. irrevocable trust funding above the annual exclusion) consume the unified
    # exemption.
    record = us_record(decedent)
    exemption = max(0.0, exemption - (0.0 if record is None else record.estate_exemption_used))
    rate = getattr(federal, "estate_tax_rate", 40.0)
    taxable = max(0.0, _taxable_base(estate) - exemption)
    tax = taxable * (rate / 100)
    if tax > 0:
        return Charge(tax, "USD", ESTATE_TAX_SINK, "estate tax")
    return None


def nonresident_estate_tax(estate: Estate) -> Charge | None:
    """The U.S. estate tax of a non-resident alien (see the module docstring): on the estate situated in the U.S. (in
    dollars), less its share of the marital share, final expenses and debts (prorated by the U.S. share of the gross
    estate), the §2001(c) tax less the §2102(b) credit; None when nothing is due."""
    decedent = estate.decedent
    model = decedent.model
    situs = estate.by_country.get("US", 0.0)
    if situs <= 0:
        return None

    def share_of(gross: float) -> float:
        """The U.S. property's share of ``gross``."""
        if estate.currency not in (None, "USD"):
            gross = model.fx.convert(gross, estate.currency, "USD", when=estate.month)
        return min(1.0, situs / gross) if gross > 0 else 1.0

    uninsured = estate.without_insurance()
    taxable = _taxable_base(uninsured) * share_of(uninsured.gross_value)
    credit = NONRESIDENT_ESTATE_CREDIT
    from ..treaties import treaty_for

    year, month = estate.month
    treaty = treaty_for("US", decedent.residence_at(year, month).country)
    if treaty is not None and prorated_unified_credit(treaty):
        exemption = getattr(model.config_for_year(year).tax.federal, "estate_tax_exemption", 15000000)
        credit = max(credit, tentative_tax(exemption) * share_of(estate.gross_value))
    tax = max(0.0, tentative_tax(taxable) - credit)
    if tax > 0:
        return Charge(tax, "USD", ESTATE_TAX_SINK, "estate tax")
    return None
