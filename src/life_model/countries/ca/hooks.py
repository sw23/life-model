# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canada's country hooks: the health system, the property rules and the mortality table.

* :class:`CAHealthSystem` (``Country.health_system``) is the public health coverage of a Canadian resident: OHIP,
  the Ontario Drug Benefit, out-of-pocket costs and long-term care co-payments (feature ``health``). Its long-term-care
  program is :class:`CALongTermCare`: provincial long-term care plugs in there.
* :class:`CAPropertyRules` (``Country.property_rules``) are the rules of a home in Canada: CMHC mortgage-default
  insurance and Ontario land transfer tax (feature ``housing``), and the Ontario Estate Administration Tax on an
  estate (feature ``death``).
* :class:`CAMortalityTable` (``Country.mortality_table``) is the Statistics Canada life table (feature
  ``life_table``).

Each method that needs a rule raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until its
feature is filled in. Moving into or out of the health system records nothing.
"""

from typing import TYPE_CHECKING, Any

from ...health_system import HealthSystemDefaults
from ...property_rules import PropertyRulesDefaults
from .facts import year_law
from .features import missing
from .profile import ca_profile
from .property import insurance_premium, is_toronto, land_transfer_tax
from .provinces import require_pack

if TYPE_CHECKING:
    from ...death import Charge, EstateInCountry
    from ...health_system import Coverage

__all__ = [
    "CA_HEALTH_SYSTEM",
    "CA_LONG_TERM_CARE",
    "CA_MORTALITY_TABLE",
    "CA_PROPERTY_RULES",
    "CAHealthSystem",
    "CALongTermCare",
    "CAMortalityTable",
    "CAPropertyRules",
]


#: Who is paid the land transfer taxes and the Estate Administration Tax.
_ONTARIO = "CA: Ontario Ministry of Finance"


def _first_year() -> Any:
    """The first published year of the packaged table."""
    from .config import CAConfigModel

    config = CAConfigModel.load_defaults()
    return config.tax_years[min(config.tax_years)]


class CALongTermCare:
    """Ontario's long-term care (a :class:`~life_model.health_system.MeansTestedCare`): the province funds the care in a
    long-term care home, and the resident pays the accommodation co-payment, reduced for a resident whose income is
    too low to pay it (the rate reduction).

    Each method raises until the ``health`` feature is filled in."""

    name = "Ontario long-term care"

    def eligible(self, care: Any) -> bool:
        """Whether the province pays ``care``'s month (a resident of a long-term care home).

        Raises until the ``health`` feature is filled in."""
        raise missing("health")

    def patient_pay(self, care: Any, cost: float, **inputs: Any) -> float:
        """The resident's co-payment for the month, after the rate reduction (from the income it records).

        Raises until the ``health`` feature is filled in."""
        raise missing("health")

    def after_month(self, care: Any) -> None:
        """Record what the rate reduction reads (the resident's income).

        Raises until the ``health`` feature is filled in."""
        raise missing("health")


class CAHealthSystem(HealthSystemDefaults):
    """Canada's public health coverage (see the module docstring)."""

    country = "CA"
    currency = "CAD"

    def coverage(self, person: Any, year: int, month: int) -> "Coverage | None":
        """Raises until the ``health`` feature is filled in."""
        raise missing("health")

    def annual_premium(self, person: Any, year: int) -> float:
        """Raises until the ``health`` feature is filled in."""
        raise missing("health")

    def out_of_pocket_bands(self, model: Any):
        """Raises until the ``health`` feature is filled in."""
        raise missing("health")

    def long_term_care_program(self, person: Any) -> CALongTermCare:
        """Ontario's long-term care (:data:`CA_LONG_TERM_CARE`), whose methods raise until the ``health`` feature is
        filled in."""
        return CA_LONG_TERM_CARE


class CAPropertyRules(PropertyRulesDefaults):
    """The rules of a home in Canada (see the module docstring)."""

    country = "CA"
    currency = "CAD"

    def mortgage_insurance(self, home: Any, year: int) -> float:
        """None: CMHC insurance is a premium added to the principal at purchase (:meth:`financed_premium`)."""
        return 0.0

    def transfer_tax(self, home: Any, price: float) -> "Charge | None":
        """Ontario land transfer tax, with Toronto's municipal tax and the first-time-buyer refunds
        (:func:`~life_model.countries.ca.property.land_transfer_tax`). The purchase's ``canada`` block has the
        ``municipality`` and ``first_time_buyer``, and Toronto's rates are those of the month. The engine asks without a ``home`` when it sizes a down payment from
        bank cash: the answer is then Ontario's tax in the first published year, with no refund."""
        from ...death import Charge
        from .. import item_block

        if home is None:
            law = _first_year()
            block = None
        else:
            require_pack(home.jurisdiction.region)
            law = year_law(home, home.model.year)
            block = item_block(home.purchase, "CA")
        tax = land_transfer_tax(
            price if home is None or home.currency == "CAD" else home.model.fx.convert(price, home.currency, "CAD"),
            law.housing,
            toronto=is_toronto(getattr(block, "municipality", None)),
            first_time=bool(getattr(block, "first_time_buyer", None)),
            month=1 if home is None else home.model.month,
        )
        return Charge(tax, "CAD", _ONTARIO, "land transfer tax")

    def financed_premium(self, home: Any, price: float, loan: float) -> "Charge | None":
        """CMHC mortgage-default insurance on a loan above the uninsured loan-to-value, added to the principal at closing,
        with the surcharge on a longer amortization (:func:`~life_model.countries.ca.property.insurance_premium`)."""
        from ...death import Charge

        fx, currency = home.model.fx, home.currency
        rate = 1.0 if currency == "CAD" else fx.rate(currency, "CAD")
        law = year_law(home, home.model.year).housing
        premium = insurance_premium(price * rate, loan * rate, home.mortgage.length_years, law)
        return Charge(premium, "CAD", "CA: CMHC", "mortgage default insurance") if premium else None

    def probate(self, estate_in_country: "EstateInCountry") -> "Charge | None":
        """Ontario's Estate Administration Tax on what passed by the decedent's will
        (:func:`~life_model.countries.ca.estate.estate_administration_tax`)."""
        from ...death import Charge
        from .estate import estate_administration_tax

        decedent = estate_in_country.estate.decedent
        value = ca_profile(decedent).probate_value
        if value is None:
            raise missing("cross_border")
        tax = estate_administration_tax(value, year_law(decedent, decedent.model.year).death)
        return Charge(tax, "CAD", _ONTARIO, "Estate Administration Tax") if tax else None


class CAMortalityTable:
    """The Statistics Canada period life table (see the module docstring)."""

    name = "Statistics Canada period life table"

    def annual_probability(self, age: int, gender: Any) -> float:
        """Raises until the ``life_table`` feature is filled in."""
        raise missing("life_table")

    def __repr__(self) -> str:
        return "CAMortalityTable()"


#: Ontario's long-term care, Canada's long-term-care program.
CA_LONG_TERM_CARE = CALongTermCare()
#: Canada's health system.
CA_HEALTH_SYSTEM = CAHealthSystem()
#: The rules of a home in Canada.
CA_PROPERTY_RULES = CAPropertyRules()
#: Canada's mortality table.
CA_MORTALITY_TABLE = CAMortalityTable()
