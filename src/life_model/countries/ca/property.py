# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Buying, owning and selling a home in Canada (feature ``housing``).

* :func:`land_transfer_tax`: Ontario's tax on the price, Toronto's on a home there, and each one's refund to a
  first-time buyer.
* :func:`insurance_premium`: the CMHC premium on a mortgage above the uninsured loan-to-value, which is added to the
  principal. Ontario's retail sales tax on the premium, paid in cash at closing, is not charged.
* :func:`exempt_gain`: the principal residence exemption (Income Tax Folio S1-F3-C2). For each year a family (a person
  and their spouse, for the years they were married throughout) owned more than one home, only one can be designated: the
  home sold first takes the years it needs, and a later one what is left (with none left, nothing is exempt). An owned
  home is taken to be lived in. A home owned before the run with no purchase year counts from the run's first year.
* :func:`designate_at_death`: the same exemption for the homes deemed sold together at a death, whose years go where they
  exempt the most.
* The owners of a joint home each report their share of the gain, less the exemption on it (S1-F3-C2, 2.27). What was paid to buy a
  home, land transfer tax and closing costs, is in its cost (``CATaxSystem.home_costs_in_basis``), except for a buyer the U.S.
  taxes too: a home has one cost, and the U.S. rule makes it the price.
* :func:`is_flipped`: a home sold within twelve months of its purchase has no exemption, and its profit is income in
  full. The exceptions for a life event (a move for work, a separation, a birth) are not modeled, nor are CPP
  contributions on that profit.

Mortgage interest on a home is not deductible.
"""

from collections.abc import Collection, Sequence
from typing import Any

from ...tax.brackets import apply_brackets
from .config import CAHousingYear
from .t1 import pct, rows

__all__ = [
    "designate_at_death",
    "designate_years",
    "exempt_gain",
    "exempt_share",
    "insurance_premium",
    "is_flipped",
    "is_toronto",
    "land_transfer_tax",
    "minimum_down_payment",
    "pass_on_designations",
    "share_at_death",
    "years_used",
]

_MONTHS = 12


def is_toronto(municipality: str | None) -> bool:
    """Whether ``municipality`` names Toronto, which levies its own land transfer tax."""
    return municipality is not None and municipality.strip().casefold() in ("toronto", "city of toronto")


def land_transfer_tax(
    price: float, law: CAHousingYear, *, toronto: bool = False, first_time: bool = False, month: int = _MONTHS
) -> float:
    """The land transfer tax on a home bought for ``price`` in ``month``: Ontario's, and Toronto's for a home there, each
    less its refund to a first-time buyer."""
    taxes = [(law.ontario_land_transfer_tax, law.ontario_first_time_buyer_refund_max)]
    if toronto:
        earlier = law.toronto_land_transfer_tax_earlier
        rates = law.toronto_land_transfer_tax if earlier is None or month > earlier.through_month else earlier.brackets
        taxes.append((rates, law.toronto_first_time_buyer_rebate_max))
    total = 0.0
    for brackets, refund in taxes:
        tax = apply_brackets(price, rows(brackets))
        total += max(0.0, tax - refund) if first_time else tax
    return total


def minimum_down_payment(price: float, law: CAHousingYear) -> float:
    """The least down payment on an insured mortgage; without insurance (at the price cap and above) it is the uninsured
    loan-to-value's."""
    if price >= law.insured_price_cap:
        return price * (1 - pct(law.uninsured_loan_to_value_pct))
    return apply_brackets(price, rows(law.minimum_down_payment))


def insurance_premium(price: float, loan: float, amortization_years: float, law: CAHousingYear) -> float:
    """The CMHC premium on a ``loan`` to buy a home for ``price``: none up to the uninsured loan-to-value, nor for a home at the
    price cap or above, which cannot be insured. A loan above the last row's loan-to-value pays the last rate."""
    if price <= 0 or price >= law.insured_price_cap or loan <= pct(law.uninsured_loan_to_value_pct) * price:
        return 0.0
    ratio = loan / price
    rate = next((rate for up_to, rate in law.cmhc_premiums if ratio <= pct(up_to)), law.cmhc_premiums[-1][1])
    if amortization_years > law.cmhc_standard_amortization_years:
        rate += law.cmhc_long_amortization_surcharge_pct
    return loan * pct(rate)


def is_flipped(home: Any, year: int, month: int) -> bool:
    """Whether a sale of ``home`` in ``year``-``month`` comes less than twelve months after its purchase."""
    if home.purchase_period is None:
        return False
    bought_year, bought_month = home.purchase_period
    return (year - bought_year) * _MONTHS + month - bought_month < _MONTHS


def _years_owned(home: Any, year: int) -> range:
    first = home.model.start_year if home.purchase_period is None else home.purchase_period[0]
    return range(min(first, year), year + 1)


def _share(designated: Collection[int], owned: Collection[int]) -> float:
    """The exempt part of a gain: ``(1 + years designated) / years owned``. A home designated for no year was never the
    principal residence, and nothing is exempt (S1-F3-C2, 2.13 and 2.17)."""
    return min(1.0, (1 + len(designated)) / len(owned)) if designated else 0.0


def _of_the_marriage(person: Any, years: Collection[int]) -> set[int]:
    """Those of ``years`` that ``person`` and their spouse were married all of: every one for a marriage from before the run,
    and those after the calendar year of one in it (``CAProfile.married_in``). Only then are they a family with one principal
    residence between them (S1-F3-C2, 2.13)."""
    married = person.profile("CA").married_in if "CA" in person.profiles else None
    return {year for year in years if married is None or year > married}


def years_used(person: Any, *homes: Any) -> set[int]:
    """The years that no other home of ``person``'s can be designated for: those ``person`` has designated for homes other than
    ``homes``, once each was sold, or before the run (``CAProfile.designated_before``), and those of their spouse's sales in
    the years they were married throughout. What a spouse designated before the run is in ``person``'s own record."""

    def sold(who: Any) -> set[int]:
        taken: set[int] = set()
        for other, years, settled in who.profile("CA").residences.values():
            if not any(other is home for home in homes) and (settled or other.sold):
                taken |= years
        return taken

    taken = set(person.profile("CA").designated_before) | sold(person) if "CA" in person.profiles else set()
    spouse = person.spouse
    if spouse is not None and "CA" in spouse.profiles:
        taken |= _of_the_marriage(person, sold(spouse))
    return taken


def designate_years(homes: "Sequence[tuple[range, float]]", taken: Collection[int]) -> list[frozenset[int]]:
    """The years to designate each of ``homes`` for, given as its years owned (all to the same last year) and its gain, so
    that the most gain is exempt: each year to one home at most, and none of ``taken``.

    A year designated exempts a home's gain over its years owned. The first counts twice, for the one the formula adds, which
    a home owned in one calendar year has no use for; after it come all the years but one. The years go in the order of what
    they exempt, each the earliest it can be: the later a year, the more of the homes were owned in it."""
    wanted = []
    for index, (owned, gain) in enumerate(homes):
        a_year = gain / len(owned)
        wanted.append((a_year * min(2, len(owned)), index))
        wanted += [(a_year, index)] * (len(owned) - 2)
    given: list[set[int]] = [set() for _ in homes]
    used = set(taken)
    for _, index in sorted(wanted, key=lambda one: one[0], reverse=True):
        year = next((year for year in homes[index][0] if year not in used), None)
        if year is not None:
            given[index].add(year)
            used.add(year)
    return [frozenset(years) for years in given]


def exempt_share(home: Any, person: Any, year: int) -> float:
    """The part of a gain on ``home`` in ``year`` that the exemption covers: ``(1 + years designated) / years owned``, at
    most all of it, and nothing with no year left to designate. The years are kept in ``person``'s profile, and count against
    the family's other homes once the home is sold."""
    from .profile import ca_profile

    owned = _years_owned(home, year)
    (designated,) = designate_years([(owned, 0.0)], years_used(person, home))
    ca_profile(person).residences[id(home)] = (home, designated, False)
    return _share(designated, owned)


def designate_at_death(person: Any, homes: Sequence[Any]) -> None:
    """Designate the years of ``homes``, all deemed sold at ``person``'s death, to exempt the most of ``person``'s gains on
    them in CAD (:func:`designate_years`). :func:`share_at_death` reads the result."""
    from .profile import ca_profile

    owned, gains = [], []
    for home in homes:
        model = home.model
        gain = (home.home_value - home.cost_basis - home.total_improvements) * home.share_of(person)
        owned.append(_years_owned(home, model.year))
        gains.append(max(0.0, model.fx.convert(gain, home.currency, "CAD")))
    designated = designate_years(list(zip(owned, gains, strict=True)), years_used(person, *homes))
    for home, years in zip(homes, designated, strict=True):
        ca_profile(person).residences[id(home)] = (home, years, True)


def share_at_death(home: Any, person: Any) -> float:
    """The part of ``person``'s gain on ``home`` at their death that is exempt, by the years of
    :func:`designate_at_death`."""
    from .profile import ca_profile

    _, designated, _ = ca_profile(person).residences[id(home)]
    return _share(designated, _years_owned(home, home.model.year))


def pass_on_designations(person: Any, spouse: Any) -> None:
    """Keep the years ``person``, who died, had designated for homes sold before with the surviving ``spouse``: those of the
    marriage were the couple's, so no other home of the spouse's can have them."""
    from .profile import ca_profile

    kept = ca_profile(spouse).residences
    for key, (home, years, settled) in ca_profile(person).residences.items():
        if settled or home.sold:
            theirs = kept[key][1] if key in kept else frozenset()
            kept[key] = (home, theirs | _of_the_marriage(person, years), True)


def exempt_gain(home: Any, person: Any, gain: float, year: int) -> float:
    """What the exemption covers of ``person``'s ``gain`` on a sale of ``home`` now, their part of it after the selling costs
    (Form T2091(IND), lines 14 to 24). A sale without a gain uses no years."""
    from .profile import ca_profile

    ca_profile(person).homes[f"{type(home).__name__}:{home.unique_id}"] = home
    if gain <= 0 or is_flipped(home, year, home.model.month):
        return 0.0
    return gain * exempt_share(home, person, year)
