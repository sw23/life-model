# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. property rules and the U.S. tax rules for a home.

:data:`US_PROPERTY_RULES` is the U.S. pack's ``Country.property_rules``:

* **mortgage default insurance** is private mortgage insurance (PMI): a year's premium (a twelfth paid each month)
  while ``Home.pmi_active()`` (the Homeowners Protection Act cancellation and termination loan-to-value percents,
  ``mortgage_insurance_ltv``), the statement's ``pmi_monthly`` or the configured ``housing.pmi_rate`` of the balance;
* there is **no transfer tax** at closing (state and local transfer taxes are left in the closing costs) and **no
  probate fee** modeled;
* what spouses acquire while living in one of the nine :data:`COMMUNITY_PROPERTY_STATES` is **community property**.

The tax side is the U.S. system's :meth:`~life_model.countries.us.tax_system.USTaxSystem.housing_items`
(:func:`us_housing_items`): the qualified residence interest of IRC §163(h)(3)
(:func:`~life_model.housing.home.qualified_residence_interest`), the deduction of the PMI premiums from 2026
(:func:`~life_model.countries.us.person_rules.mortgage_insurance_deduction`) and the §121 exclusion
(:func:`section_121_exclusion`), and its
:meth:`~life_model.countries.us.tax_system.USTaxSystem.home_sale_shares` (:func:`separate_home_sale_shares`).
"""

from typing import Any

from ...property_rules import HomeSaleShare, HousingItems, PropertyRulesDefaults
from .profile import us_profile

__all__ = [
    "COMMUNITY_PROPERTY_STATES",
    "US_PROPERTY_RULES",
    "USPropertyRules",
    "mortgage_grandfathered_cap",
    "section_121_exclusion",
    "separate_home_sale_shares",
    "set_mortgage_grandfathered_cap",
    "us_housing_items",
]


#: The states whose law makes what spouses acquire community property. Alaska, Florida, Kentucky, South Dakota and
#: Tennessee let a couple choose it (by an agreement or a trust), so there it takes the household to say so.
# vintage: 2025, source: IRS Publication 555, "Community Property Laws"
COMMUNITY_PROPERTY_STATES = frozenset({"AZ", "CA", "ID", "LA", "NV", "NM", "TX", "WA", "WI"})


class USPropertyRules(PropertyRulesDefaults):
    """The U.S. property rules (see the module docstring)."""

    country = "US"
    currency = "USD"

    def mortgage_insurance(self, home: Any, year: int) -> float:
        """The year's PMI premium on ``home`` (0 once it is cancelled or terminated)."""
        if not home.pmi_active():
            return 0.0
        if home.mortgage.pmi_monthly is not None:
            return home.mortgage.pmi_monthly * 12
        return home.mortgage.principal * (home.model.config.housing.pmi_rate / 100)

    def mortgage_insurance_ltv(self, home: Any) -> "tuple[float, float]":
        """The Homeowners Protection Act's (12 U.S.C. 4901-4902) cancellation and automatic-termination
        loan-to-value percents: ``housing.pmi_ltv_threshold`` (80) and ``housing.pmi_termination_ltv`` (78)."""
        housing = home.model.config.housing
        return housing.pmi_ltv_threshold, housing.pmi_termination_ltv

    def community_property(self, region: str | None) -> bool:
        """Whether ``region`` is one of the :data:`COMMUNITY_PROPERTY_STATES`."""
        return region in COMMUNITY_PROPERTY_STATES


#: The U.S. pack's property rules.
US_PROPERTY_RULES = USPropertyRules()


def mortgage_grandfathered_cap(mortgage: Any) -> float:
    """The most of ``mortgage``'s balance the U.S. grandfathers under the $1,000,000 limit
    (``Mortgage.grandfathered_cap_for("US")``; ``mortgage.grandfathered_cap`` is this function)."""
    return mortgage.grandfathered_cap_for("US")


def set_mortgage_grandfathered_cap(mortgage: Any, value: float) -> None:
    mortgage.set_grandfathered_cap("US", value)


def _sells_as_surviving_spouse(home: Any, person: Any) -> bool:
    """Whether ``person``, selling ``home`` now, gets a couple's maximum as a surviving spouse (IRC §121(b)(4)):
    unmarried, at most two years after the death, with the two years of ownership (by either spouse) already met just
    before it. The use test is assumed met. A death known only by its year counts as in January, so the larger amount
    never runs too long."""
    from ...debt.terms import months_between

    if person.spouse is not None or person.spouse_death_year is None:
        return False
    death = (person.spouse_death_year, person.spouse_death_month or 1)
    if months_between(death, (home.model.year, home.model.month)) > 24:
        return False
    return home.purchase_period is None or months_between(home.purchase_period, death) >= 24


def section_121_exclusion(home: Any, person: Any) -> float:
    """The §121 exclusion available on a sale of ``home`` now: the filing status's maximum (a couple's also for a
    surviving spouse within two years of the death, §121(b)(4)), or 0 when the home was bought less than two years ago
    (the ownership test, IRC §121(a); the use test is assumed met, and the reduced exclusion of §121(c) is not
    modeled). A home owned before the run with no purchase year passes. A home inherited from someone other than a
    spouse counts as bought at the death; a surviving spouse's ownership includes the deceased's (§121(d)(2))."""
    from .tax.federal import FilingStatus

    model = home.model
    housing = model.config.housing
    joint_return = us_profile(person).filing_status == FilingStatus.MARRIED_FILING_JOINTLY
    if joint_return or _sells_as_surviving_spouse(home, person):
        exclusion = housing.section_121_exclusion.married_filing_jointly
    else:
        exclusion = housing.section_121_exclusion.single
    if home.purchase_period is not None:
        from ...debt.terms import months_between

        if months_between(home.purchase_period, (model.year, model.month)) < 24:
            return 0.0
    return exclusion


def separate_home_sale_shares(home: Any, gain: float) -> list[HomeSaleShare] | None:
    """Both owners' parts of the ``gain`` on a joint ``home`` sold now by spouses who elect separate returns: half each, each
    less their own §121 exclusion. (A non-resident spouse is taxed on their half only for a home in the U.S., like any
    income of theirs.) None for any other sale."""
    from .tax.federal import FilingStatus

    seller, spouse = home.person, home.person.spouse
    if spouse is None or home.share_of(spouse) <= 0:
        return None
    if us_profile(seller).filing_status != FilingStatus.MARRIED_FILING_SEPARATELY:
        return None
    shares = []
    for owner in (seller, spouse):
        exclusion = section_121_exclusion(home, owner)
        if home.currency != US_PROPERTY_RULES.currency:
            exclusion = home.model.fx.convert(exclusion, US_PROPERTY_RULES.currency, home.currency)
        shares.append(HomeSaleShare(owner, gain * home.share_of(owner), exclusion))
    return shares


def us_housing_items(home: Any, person: Any, year: int) -> HousingItems:
    """The U.S. items for ``home`` (None: every home ``person`` owns): its qualified residence interest this year
    (IRC §163(h)(3), within the acquisition-debt limits figured over all the person's debts), its mortgage insurance
    premiums (§163(h)(3)(E)) and, for a home, the §121 exclusion on a sale now."""
    from .person_rules import mortgage_insurance_deduction, qualified_residence_interest

    interest = qualified_residence_interest(person, home=home)
    insurance = mortgage_insurance_deduction(person, home=home)
    exclusion = 0.0 if home is None else section_121_exclusion(home, person)
    return HousingItems(deductible_interest=interest, sale_exclusion=exclusion, deductible_insurance=insurance)
