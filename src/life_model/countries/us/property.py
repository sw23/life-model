# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. property rules and the U.S. tax rules for a home.

:data:`US_PROPERTY_RULES` is the U.S. pack's ``Country.property_rules``:

* **mortgage default insurance** is private mortgage insurance (PMI): a year's premium (a twelfth paid each month)
  while ``Home.pmi_active()`` (the Homeowners Protection Act cancellation and termination loan-to-value percents,
  ``mortgage_insurance_ltv``), the statement's ``pmi_monthly`` or the configured ``housing.pmi_rate`` of the balance;
* a new mortgage can lend the upfront fee of its government program (:data:`FINANCED_FEE_PCT`), which is mortgage
  insurance (:meth:`USPropertyRules.upfront_insurance_months`);
* there is **no transfer tax** at closing (state and local transfer taxes are left in the closing costs) and **no
  probate fee** modeled;
* what spouses acquire while living in one of the nine :data:`COMMUNITY_PROPERTY_STATES` is **community property**.

The tax side is the U.S. system's :meth:`~life_model.countries.us.tax_system.USTaxSystem.housing_items`
(:func:`us_housing_items`): the qualified residence interest of IRC §163(h)(3)
(:func:`~life_model.countries.us.person_rules.qualified_residence_interest`), the deduction of the PMI premiums from 2026
(:func:`~life_model.countries.us.person_rules.mortgage_insurance_deduction`, with :func:`upfront_insurance_premium` for
what was paid at once) and the §121 exclusion on the main home
(:func:`home_sale_exclusion`).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...property_rules import HomeSaleShare, HousingItems, PropertyRulesDefaults
from .profile import us_filing_status, us_profile, us_record
from .tax.federal import FilingStatus

if TYPE_CHECKING:
    from ...housing.home import UpfrontInsurance
    from ...people.person import Person

__all__ = [
    "COMMUNITY_PROPERTY_STATES",
    "FINANCED_FEE_PCT",
    "US_PROPERTY_RULES",
    "HomeSaleExclusion",
    "USPropertyRules",
    "home_sale_exclusion",
    "mortgage_grandfathered_cap",
    "section_121_exclusion",
    "set_mortgage_grandfathered_cap",
    "upfront_insurance_premium",
    "us_home_sale_shares",
    "us_housing_items",
]

#: The two years of IRC §121, in months.
TWO_YEARS = 24


#: The states whose law makes what spouses acquire community property. Alaska, Florida, Kentucky, South Dakota and
#: Tennessee let a couple choose it (by an agreement or a trust), so there it takes the household to say so.
# vintage: 2025, source: IRS Publication 555, "Community Property Laws"
COMMUNITY_PROPERTY_STATES = frozenset({"AZ", "CA", "ID", "LA", "NV", "NM", "TX", "WA", "WI"})


#: The highest upfront fee that a mortgage program charges on a purchase and lets the loan pay, in percent of the loan
#: before it: the VA funding fee on a veteran's later loans with less than 5% down until June 8, 2034 (2.15% on the first).
#: The FHA's upfront mortgage insurance premium is 1.75%, the USDA's guarantee fee 1%.
# vintage: 2026, source: 38 U.S.C. 3729(b)(2) (April 7, 2023 to June 8, 2034); HUD Mortgagee Letter 2023-05 and Handbook
# 4000.1, Appendix 1.0; 7 CFR 3555.107 and USDA HB-1-3555, chapter 16 (fiscal year 2026)
FINANCED_FEE_PCT = 3.3

#: The FHA's upfront premium, in percent of the loan before it, and the USDA's guarantee fee.
# vintage: 2026, source: HUD Handbook 4000.1, Appendix 1.0; 7 CFR 3555.107 (1% for fiscal year 2026)
FHA_PREMIUM_PCT = 1.75
USDA_FEE_PCT = 1.0

#: The VA's funding fees on a purchase by the first month they are charged from, in percent of the loan before them: the
#: first loan and later ones with less than 5% down, 5% down and 10% down. The second set is for loans closed on or after June
#: 9, 2034: the model closes a loan on the first of its month. The 0.5% of an interest rate reduction refinancing loan (row
#: (E)) is not charged on a purchase: a refinance states what it pays (``Mortgage.refinance``).
# vintage: 2026, source: 38 U.S.C. 3729(b)(2), rows (A) to (D) (law.cornell.edu/uscode/text/38/3729)
VA_FEES_PCT = {(2023, 4): (2.15, 3.3, 1.5, 1.25), (2034, 7): (1.4, 1.25, 0.75, 0.5)}

#: The most months a prepaid premium is deducted over (Treas. Reg. §1.163-11(a)(1)(ii)).
PREPAID_INSURANCE_MONTHS = 84


class USPropertyRules(PropertyRulesDefaults):
    """The U.S. property rules (see the module docstring)."""

    country = "US"
    currency = "USD"
    financed_fee_pct = FINANCED_FEE_PCT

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

    def upfront_insurance_months(self, fee: float, loan: float, made: "tuple[int, int]") -> int | None:
        """84 for the FHA's upfront premium, 1 for the fees of the VA and the USDA, which are deducted when paid (IRC
        §163(h)(4)(F)), told apart by their rates. A fee at none of these rates is a charge of the lender and not insurance
        (§163(h)(4)(E))."""
        rate = fee / loan * 100 if loan > 0 else 0.0
        va_fees = VA_FEES_PCT[max((since for since in VA_FEES_PCT if since <= made), default=min(VA_FEES_PCT))]
        if any(abs(rate - known) < 0.05 for known in (USDA_FEE_PCT, *va_fees)):
            return 1
        return PREPAID_INSURANCE_MONTHS if abs(rate - FHA_PREMIUM_PCT) < 0.05 else None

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


@dataclass(frozen=True)
class HomeSaleExclusion:
    """What IRC §121 excludes of the gain on a sale of a home now: at most ``limit`` dollars, and at most the ``share`` of
    the gain that is not allocated to nonqualified use (§121(b)(5)). ``sellers`` are the people whose exclusion it is."""

    limit: float
    share: float = 1.0
    sellers: "tuple[Person, ...]" = ()

    def of(self, gain: float) -> float:
        """The part of ``gain``, in dollars, that is excluded."""
        return min(self.limit, max(0.0, gain) * self.share)


def home_sale_exclusion(home: Any, person: Any) -> HomeSaleExclusion:
    """The §121 exclusion of ``person``, selling ``home`` now.

    * The home was owned, and was the main home, for two of the last five years (§121(a)). The main home is the first one
      (:attr:`Person.main_homes`); the first at the start of the run counts as that since it was bought. A home owned before
      the run with no purchase year passes the ownership test.
    * No other gain was excluded in the two years before (§121(b)(3)).
    * On separate returns each spouse who owns the home has the exclusion of a single person, on their own part of the gain
      (26 CFR 1.121-2(a)(2), :func:`_sellers`), and only their own time in the home and their own last sale count.
    * On a joint return it is enough that either spouse owned the home. The couple's maximum needs both to meet the other
      two tests; when one does, the maximum is that of a single person (§121(b)(2), (d)(1)).
    * A surviving spouse who has not married again counts the months the home was the deceased's main one (§121(d)(2)), and
      keeps the couple's maximum for two years (:func:`_keeps_couples_maximum`). Another heir's ownership and use begin at
      the death.
    * The gain of the time from 2009 on before the home was the main one is not excluded (:func:`_qualified_share`).

    The reduced exclusion of §121(c) is not modeled, and neither is the choice not to exclude a gain (§121(f))."""
    from .person_rules import _on_return_of

    now = _month((home.model.year, home.model.month))
    members = [person] if _files_apart(person) else _on_return_of(person)[0]
    for one in (*members, person.spouse):
        if one is not None:
            one.note_main_home()
    if not _owned_two_years(home, now):
        return HomeSaleExclusion(0.0)
    sellers = tuple(one for one in members if _qualifies(one, home, now, late=one.late_spouse))
    if not sellers:
        return HomeSaleExclusion(0.0)
    maximum = home.model.config.housing.section_121_exclusion
    couple = len(sellers) == 2 or _keeps_couples_maximum(person, home, now)
    limit = maximum.married_filing_jointly if couple else maximum.single
    return HomeSaleExclusion(limit, _qualified_share(home, person, now), sellers)


def _month(period: "tuple[int, int]") -> int:
    """``(year, month)`` as an absolute month number."""
    from ...model import month_index

    return month_index(*period)


def _owned_two_years(home: Any, at: int) -> bool:
    return home.purchase_period is None or at - _month(home.purchase_period) >= TWO_YEARS


def _qualifies(person: Any, home: Any, at: int, late: Any = None) -> bool:
    """Whether ``person``, with the time of their ``late`` spouse, used ``home`` as the main one for two of the five years
    before the month ``at``, and excluded no other gain in the last two."""
    if len(_months_as_main([person, late], home, at - 5 * 12, at)) < TWO_YEARS:
        return False
    last = us_profile(person).last_excluded_home_sale
    return last is None or at - _month(last) >= TWO_YEARS


def _keeps_couples_maximum(person: Any, home: Any, now: int) -> bool:
    """Whether ``person`` sells ``home`` with a couple's maximum as a surviving spouse (IRC §121(b)(4)): unmarried, at most
    two years after the death, when both spouses met the tests just before it. A death known only by its year counts as in
    January, so the larger amount never runs too long."""
    if person.spouse is not None or person.spouse_death_year is None:
        return False
    death = _month((person.spouse_death_year, person.spouse_death_month or 1))
    couple = [one for one in (person, person.late_spouse) if one is not None]
    return (
        now - death <= TWO_YEARS
        and _owned_two_years(home, death)
        and all(_qualifies(one, home, death) for one in couple)
    )


def _months_as_main(people: "list[Person | None]", home: Any, since: int, until: int) -> set[int]:
    """The months from ``since`` to before ``until`` in which ``home`` was the main one of any of ``people``."""
    months: set[int] = set()
    for person in people:
        if person is None:
            continue
        starts = [since if start is None else _month(start) for start, _ in person.main_homes]
        for (_, main), start, end in zip(person.main_homes, starts, [*starts[1:], until], strict=True):
            if main is home:
                months.update(range(max(since, start), min(until, end)))
    return months


def _qualified_share(home: Any, person: Any, now: int) -> float:
    """The share of the gain that is not allocated to nonqualified use (IRC §121(b)(5)): the months from 2009 on when
    ``home`` was not the main one of ``person`` or a spouse, over all the months owned. The months after it last was that do
    not count. A home whose purchase date is not known counts as bought when the run began."""
    model = home.model
    bought = _month(home.purchase_period or (model.start_year, model.start_month))
    used = _months_as_main([person, person.spouse, person.late_spouse], home, bought, now)
    if not used:
        return 1.0
    nonqualified = set(range(max(bought, _month((2009, 1))), max(used))) - used
    return 1.0 - len(nonqualified) / (now - bought)


def _taxed_on_gains(person: Any) -> bool:
    """Whether the U.S. taxes ``person`` on a home sold now: not a non-resident alien."""
    from ...tax_system import NONRESIDENT
    from .cross_border import us_kinds

    model = person.model
    return not model.multi_country or us_kinds(person, model.year)[model.month - 1] is not NONRESIDENT


def _files_apart(person: Any) -> bool:
    """Whether ``person`` and their spouse are on separate returns this year: by election, or because one is a non-resident
    alien. Two people the U.S. does not tax on the sale are not told apart."""
    from .cross_border import joint_filing_allowed

    spouse = person.spouse
    if spouse is None:
        return False
    if any(us_filing_status(one) != FilingStatus.MARRIED_FILING_JOINTLY for one in (person, spouse) if us_record(one)):
        return True
    return (
        person.model.multi_country
        and not joint_filing_allowed(person, spouse, person.model.year)
        and any(_taxed_on_gains(one) for one in (person, spouse))
    )


def _sellers(home: Any, person: Any) -> "list[tuple[Person, float]]":
    """Whose returns the gain on a sale of ``home`` by ``person`` now is on, with the share of each: all on that of
    ``person``, or on separate returns each owner's part (``Home.share_of``). The part of a non-resident alien is on
    none."""
    if not _files_apart(person):
        return [(person, 1.0)]
    owners = [(one, home.share_of(one)) for one in (person, person.spouse) if _taxed_on_gains(one)]
    return [(one, share) for one, share in owners if share > 0] or [(person, 1.0)]


def section_121_exclusion(home: Any, person: Any) -> float:
    """The most a sale of ``home`` by ``person`` now can exclude, in dollars (:func:`home_sale_exclusion`): the maximum of
    their return, or of the two when both own it and file separately, and 0 when the tests are not met. It is less for a home
    that became the main one after it was bought, or when only one of two separate returns has an exclusion, by its gain
    before any selling costs."""
    found = [(home_sale_exclusion(home, seller), part) for seller, part in _sellers(home, person)]
    limit = sum(exclusion.limit for exclusion, _ in found)
    if not limit:
        return 0.0
    if sum(part for _, part in found) == 1.0 and all(one.limit and one.share == 1.0 for one, _ in found):
        return limit
    gain = home.home_value - home.cost_basis - home.total_improvements
    gain = home.model.fx.convert(gain, home.currency, "USD")
    return sum(exclusion.of(gain * part) for exclusion, part in found)


def us_home_sale_shares(home: Any, gain: float) -> list[HomeSaleShare]:
    """The ``gain`` on a sale of ``home`` now, in its currency, on the return of the owner it is listed under, or on separate
    returns each owner's part on their own (:func:`_sellers`), less the exclusion of that return. An exclusion that is used
    counts against the other sales of the next two years."""
    model = home.model
    shares = []
    for owner, part in _sellers(home, home.person):
        exclusion = home_sale_exclusion(home, owner)
        theirs = gain * part
        excluded = model.fx.convert(exclusion.of(model.fx.convert(theirs, home.currency, "USD")), "USD", home.currency)
        if excluded > 0:
            for seller in exclusion.sellers:
                us_profile(seller).last_excluded_home_sale = (model.year, model.month)
            us_profile(owner).main_homes_sold.append((home, model.year))
        shares.append(HomeSaleShare(owner, theirs, excluded))
    return shares


def upfront_insurance_premium(debt: Any, *, year_over_months: float = 1.0, looks_ahead: bool = False) -> float:
    """The part of ``debt``'s mortgage insurance paid at once (:class:`~life_model.housing.home.UpfrontInsurance`) that
    counts as paid this year, in its currency: its share for each month from the one it was paid in, while the loan is
    owed, over at most 84 months or the loan's term (IRC §163(h)(4)(F); Treas. Reg. §1.163-11). What is left when the loan
    is repaid is never deducted. With ``looks_ahead``, the year's months to come count
    too; ``year_over_months`` is that of a year the run began within (``USFilingUnit.year_over_months``)."""
    total, premium = 0.0, getattr(debt, "upfront_insurance", None)
    while premium is not None:
        total += _premium_of_this_year(debt, premium, year_over_months, looks_ahead)
        premium = premium.replaced
    return total


def _premium_of_this_year(debt: Any, premium: "UpfrontInsurance", year_over_months: float, looks_ahead: bool) -> float:
    """:func:`upfront_insurance_premium` for one ``premium``: the loan's own, or that of a loan it replaced."""
    paid = premium.paid or debt.borrowed
    if paid is None:
        return 0.0
    term = premium.term_months or debt.term_months or PREPAID_INSURANCE_MONTHS
    spread = min(premium.months or PREPAID_INSURANCE_MONTHS, term)
    year = debt.model.year
    owed = [start.month for start in debt.lien.month_starts]
    if paid[0] == year and (not owed or min(owed) == paid[1] + 1):
        owed.insert(0, paid[1])  # the first payment comes the month after the loan is made
    if looks_ahead and owed and debt.principal > 0 and not debt.home.sold and not debt.person.is_deceased:
        owed.extend(range(max(owed) + 1, 13))
    first = _month(paid)
    end = first + spread
    if premium.ended is not None:
        end = min(end, _month(premium.ended))
    months = float(sum(first <= _month((year, month)) < end for month in owed))
    if paid[0] < year and not looks_ahead:
        months = min(12.0, end - _month((year, 1)), months * year_over_months)
    return premium.amount / spread * max(0.0, months)


def us_housing_items(home: Any, person: Any, year: int) -> HousingItems:
    """The U.S. items for ``home`` (None: every home ``person`` owns): its qualified residence interest this year
    (IRC §163(h)(3), within the acquisition-debt limits figured over all the person's debts), its mortgage insurance
    premiums (§163(h)(3)(E)) and, for a home, the §121 exclusion on a sale now."""
    from .person_rules import mortgage_insurance_deduction, qualified_residence_interest

    interest = qualified_residence_interest(person, home=home)
    insurance = mortgage_insurance_deduction(person, home=home)
    exclusion = 0.0 if home is None else section_121_exclusion(home, person)
    return HousingItems(deductible_interest=interest, sale_exclusion=exclusion, deductible_insurance=insurance)
