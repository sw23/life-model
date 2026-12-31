# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The property-rules hook: the rules of the country a home is in.

Property rules belong to the property's country. A country pack supplies :class:`PropertyRules` as
``Country.property_rules``; a home reads its country's (``Home.property_rules``, fixed at construction like its
situs). They cover:

* :meth:`~PropertyRules.mortgage_insurance`: the year's mortgage default insurance premium (U.S. PMI, paid a twelfth
  a month), and :meth:`~PropertyRules.mortgage_insurance_ltv`: the loan-to-value percents at which it is cancelled
  and terminated (``Home.pmi_active``);
* :meth:`~PropertyRules.transfer_tax`: a transfer tax paid at closing, as a :class:`~life_model.death.Charge` (the
  closing cash includes it, :func:`~life_model.housing.closing.closing_transfer_tax`);
* :meth:`~PropertyRules.financed_premium`: a mortgage default insurance premium charged once at a purchase and added to
  the mortgage's principal (a Canadian CMHC premium), as a :class:`~life_model.death.Charge`;
* :attr:`~PropertyRules.financed_fee_pct`: how large a fee of its own a new mortgage can lend with the price (the U.S.:
  an FHA upfront premium, a VA funding fee), which a household gives as part of the loan;
* :meth:`~PropertyRules.upfront_insurance_months`: whether such a fee is a premium for mortgage insurance, and for how many
  months;
* :meth:`~PropertyRules.probate`: a probate fee or estate administration tax on the part of an estate in the country
  (:class:`~life_model.death.EstateInCountry`), charged after every estate tax at a death, to the inheritor or, when
  there is none, to the estate;
* :meth:`~PropertyRules.community_property`: whether what spouses acquire in one of its regions is community property,
  which :func:`is_community_property` asks for a jointly owned account or home that does not say.

A country that defines none has none: no insurance, no transfer tax and no probate (the validator warns
``no_property_rules`` once per such country). How a home is *taxed* (a mortgage-interest deduction, a sale
exclusion) is each tax system's: :meth:`~life_model.tax_system.TaxSystem.housing_items`, a :class:`HousingItems`, and
:meth:`~life_model.tax_system.TaxSystem.home_sale_shares`, a :class:`HomeSaleShare` for each owner.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from .death import Charge, EstateInCountry

__all__ = [
    "HomeSaleShare",
    "HousingItems",
    "PropertyRules",
    "PropertyRulesDefaults",
    "adds_premium",
    "is_community_property",
    "property_rules_for",
]


@dataclass(frozen=True)
class HousingItems:
    """What one tax system allows for a home in a year, in its currency.

    * ``deductible_interest``: the year's deductible mortgage interest (the U.S. §163(h)(3) qualified residence
      interest);
    * ``deductible_insurance``: the year's deductible mortgage insurance premiums (the U.S. §163(h)(3)(E), from 2026);
    * ``sale_exclusion``: the gain a sale now excludes (the U.S. §121 exclusion).
    """

    deductible_interest: float = 0.0
    sale_exclusion: float = 0.0
    deductible_insurance: float = 0.0


@dataclass(frozen=True)
class HomeSaleShare:
    """What one tax system puts on ``person``'s return of the gain on a home that is sold: ``gain``, after the selling
    costs, less ``exclusion``, both in the home's currency."""

    person: Any
    gain: float
    exclusion: float


@runtime_checkable
class PropertyRules(Protocol):
    """A country's property rules. Packs implement them with plain classes."""

    #: The country code and the currency its charges are in.
    country: str
    currency: str
    #: The most that a fee added to a new mortgage by its lender can be, in percent of the rest of the loan. 0: the
    #: country's loans have none, or :meth:`financed_premium` adds it.
    financed_fee_pct: float

    def mortgage_insurance(self, home: Any, year: int) -> float:
        """The year's mortgage default insurance premium on ``home`` (a twelfth is paid each month)."""
        ...

    def mortgage_insurance_ltv(self, home: Any) -> "tuple[float, float] | None":
        """``(cancel, terminate)``: the loan-to-value percents of ``home``'s original value at which its mortgage
        insurance ends, once the balance reaches ``cancel`` and once the original schedule reaches ``terminate``
        (``Home.pmi_active``; the U.S.: the Homeowners Protection Act's 80% and 78%); None: it is not ended by the
        loan-to-value."""
        ...

    def transfer_tax(self, home: Any, price: float) -> "Charge | None":
        """The transfer tax on buying ``home`` for ``price``, paid at closing; None for none. It is asked before the purchase too, to
        size a down payment from bank cash, with what is known of the home by then
        (:class:`~life_model.housing.closing.ProspectiveHome`). What it can go by besides the place: the home's ``municipality`` and
        its ``purchase.first_time_buyer``, which a spec gives for a home in any country."""
        ...

    def financed_premium(self, home: Any, price: float, loan: float) -> "Charge | None":
        """The mortgage default insurance premium on buying ``home`` for ``price`` with a mortgage of ``loan``, added to
        the mortgage's principal at closing (in the home's currency); None for none."""
        ...

    def upfront_insurance_months(self, fee: float, loan: float, made: "tuple[int, int]") -> "int | None":
        """The months that a ``fee`` which a new mortgage lends besides ``loan``, in the month ``made`` (``(year, month)``),
        insures it for, as a tax return counts it (``Mortgage.upfront_insurance``): 1 for one that counts at once; None for
        a fee that is not for insurance."""
        ...

    def probate(self, estate_in_country: "EstateInCountry") -> "Charge | None":
        """The probate fee or estate administration tax on the part of an estate in this country; None for none."""
        ...

    def community_property(self, region: str | None) -> bool:
        """Whether what spouses acquire while living in ``region`` is community property by law."""
        ...


class PropertyRulesDefaults:
    """The protocol's defaults, for a property-rules class to inherit: no insurance (nor a loan-to-value that ends
    it), transfer tax, financed premium or fee, probate or community property."""

    financed_fee_pct = 0.0

    def mortgage_insurance(self, home: Any, year: int) -> float:
        return 0.0

    def mortgage_insurance_ltv(self, home: Any) -> "tuple[float, float] | None":
        return None

    def transfer_tax(self, home: Any, price: float) -> "Charge | None":
        return None

    def financed_premium(self, home: Any, price: float, loan: float) -> "Charge | None":
        return None

    def upfront_insurance_months(self, fee: float, loan: float, made: "tuple[int, int]") -> "int | None":
        return None

    def probate(self, estate_in_country: "EstateInCountry") -> "Charge | None":
        return None

    def community_property(self, region: str | None) -> bool:
        return False


def adds_premium(rules: "PropertyRules | None") -> bool:
    """Whether the ``rules`` add a premium to a new mortgage themselves (:meth:`PropertyRules.financed_premium`)."""
    return rules is not None and type(rules).financed_premium is not PropertyRulesDefaults.financed_premium


def property_rules_for(country: str) -> "PropertyRules | None":
    """``country``'s property rules (``Country.property_rules``), or None for a country without them."""
    from .countries import get_country

    return get_country(country).property_rules


def is_community_property(asset: Any) -> bool:
    """Whether ``asset``, which spouses own jointly, is community property: what its ``community_property`` says or,
    when that is None, the law of the place it was acquired in (its ``jurisdiction``, which a later move does not
    change: property keeps the character it had)."""
    given = getattr(asset, "community_property", None)
    if given is not None:
        return bool(given)
    rules = property_rules_for(asset.jurisdiction.country)
    return rules is not None and rules.community_property(asset.jurisdiction.region)
