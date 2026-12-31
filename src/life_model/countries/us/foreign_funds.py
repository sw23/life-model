# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A U.S. person's funds outside the U.S. (passive foreign investment companies), marked to market each year (IRC §1296).

The model takes a U.S. person's taxable brokerage account in another country for shares of such a fund, and the election of
§1296(k) for made from the first year. Each lot stands for itself (26 CFR §1.1296-1(c)(5) and its Example 6), with a U.S. adjusted basis in
dollars and the inclusions not yet reversed (§1296(d)), which :class:`Mark` keeps for one owner's part of it:

* at a year's end the value above the basis is ordinary income, and the value below it an ordinary deduction, at most the
  unreversed inclusions; the basis moves with both (§1296(a), (b); :func:`inclusion`, :func:`record`);
* a sale's gain over that basis is ordinary, its loss an ordinary one up to the unreversed inclusions of what is sold, and a
  capital loss beyond (§1296(c)(1); 26 CFR §1.1296-1(c)(4); :func:`sold`);
* a gift takes its part of both along, with no deduction: §1296 allows one at a year's end and on a sale or other disposition with a loss;
* at a death (:func:`leave`) nothing is included (a reading of the statute: §1296(a) asks who owns the stock at the close of the
  taxable year, the decedent's ends with the death, and §1296(i) passes the rest of the gain on). The taker of a
  U.S. person's fund has the decedent's adjusted basis, or the value if that is less (§1296(i), 26 CFR §1.1296-1(d)(4)), and no unreversed inclusions,
  which are those "of the taxpayer". The words are "bequest, devise, or inheritance"; the survivor's taking of the decedent's half of a joint
  account is read as one of them.
* What a non-resident alien leaves by will or intestacy has its value for its basis (§1014(a), (b)(1); §1291(e)(2)). The half of a joint
  account that passes to the survivor has not: §1014(b)(9) asks that it be in the U.S. gross estate, which has none of a
  non-resident alien's property abroad (§2103; 26 CFR §1.1014-2(b)(2)), so the survivor goes on from its cost. It is the same for the two
  halves of community property (§1014(b)(6), (9)). When a U.S. person dies, the survivor's own half of community property has its value
  for its basis (§1014(b)(6); §1296(i) is about what is acquired from the decedent), and keeps its unreversed inclusions.

The marks are kept with the lots (``TaxLot.country_records``). A lot without one has its cost for its basis, at the exchange rate of the month it was
bought. The spec has them in ``accounts[].lots[].us`` (:func:`lots_to_save`).
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from ...tax.income import IncomeEntry, IncomeType
from .income_rules import FUND_SALE_SOURCE, US_TAX_CURRENCY

__all__ = ["Mark", "inclusion", "is_foreign_fund", "leave", "lots_to_save", "marks", "record", "sold"]

US = "US"
_HALF_CENT = 0.005


@dataclass(frozen=True)
class Mark:
    """The U.S. figures of one owner's part of a lot, or of a piece of that part with a history of its own (half of a lot
    that was joint has another basis than the half that came from the late spouse)."""

    #: How much of the lot's value it is.
    share: float
    #: The adjusted basis and the unreversed inclusions, in dollars.
    basis: float
    inclusions: float
    #: The lot's ``kept`` when the figures were right.
    kept: float

    def of(self, lot: Any) -> "Mark":
        """The mark of what ``lot`` still has of it."""
        part = lot.kept / self.kept if self.kept else 0.0
        return self if part == 1.0 else Mark(self.share, self.basis * part, self.inclusions * part, lot.kept)


def is_foreign_fund(account: Any) -> bool:
    """Whether the U.S. marks ``account`` to market for an owner who is a U.S. person: a taxable account with lots, in another
    country."""
    return hasattr(account, "lots") and account.jurisdiction.country != US


def marks(account: Any, lot: Any, owner: Any, share: float) -> tuple[Mark, ...]:
    """The marks of ``owner``'s part of ``lot`` (``share`` of it, for one without any so far): the spec's for a U.S. person, else its
    cost."""
    from ...cross_border.moves import lot_cost
    from .cross_border import is_us_person

    held = lot.country_records.get(US, {}).get(owner.unique_id)
    if held is not None:
        return tuple(mark.of(lot) for mark in held)
    basis, included = lot_cost(account, lot, US_TAX_CURRENCY), 0.0
    given, model = lot.country_blocks.get(US), owner.model
    if given is not None and is_us_person(owner, model.year, model.month):
        # (The block is of the lot as it was then, the cost of what is left of it.)
        included = given.included * lot.kept
        basis = basis + included if given.adjusted_basis is None else given.adjusted_basis * lot.kept
    return (Mark(share, basis * share, included * share, lot.kept),)


def _keep(lot: Any, owner: Any, held: "tuple[Mark, ...]") -> None:
    ours = {**lot.country_records.get(US, {}), owner.unique_id: held}
    lot.country_records = {**lot.country_records, US: ours}


def _done_with_spec(lot: Any) -> None:
    lot.country_blocks = {country: block for country, block in lot.country_blocks.items() if country != US}


def _dollars(account: Any, amount: float, when: "tuple[int, int] | None" = None) -> float:
    return account.model.fx.convert(amount, account.currency, US_TAX_CURRENCY, when=when)


def _change(mark: Mark, value: float) -> float:
    """The year-end inclusion of ``mark`` in a lot worth ``value`` dollars, or the deduction (negative)."""
    return max(value * mark.share - mark.basis, -mark.inclusions)


def inclusion(account: Any, owner: Any, share: float) -> float:
    """What a year that ends now has of ``owner``'s ``share`` of a fund: each lot's inclusion or deduction, in dollars."""
    return sum(
        _change(mark, _dollars(account, lot.value))
        for lot in account.lots
        for mark in marks(account, lot, owner, share)
    )


def record(account: Any, owner: Any, share: float) -> None:
    """Move the marks of ``owner``'s ``share`` of a fund by the year's :func:`inclusion`."""
    from .cross_border import is_us_person

    model = owner.model
    for lot in account.lots:
        value, after = _dollars(account, lot.value), []
        for mark in marks(account, lot, owner, share):
            change = _change(mark, value)
            after.append(Mark(mark.share, mark.basis + change, max(0.0, mark.inclusions + change), mark.kept))
        _keep(lot, owner, tuple(after))
        if lot.country_blocks:
            waiting = (who for who, _ in account.income_owners() if who.unique_id not in lot.country_records[US])
            if not any(is_us_person(who, model.year, model.month) for who in waiting):
                _done_with_spec(lot)


def sold(owner: Any) -> "Iterator[IncomeEntry]":
    """The year's sales of ``owner``'s foreign funds as the U.S. books them, in dollars: the ordinary gain or loss of each, and the
    capital loss beyond the unreversed inclusions. That one has no source country: only the part a return deducts against other
    income, at most $3,000 a year, would lower its foreign income (§904(b)(2))."""
    for sale in owner.income.lot_sales:
        if not is_foreign_fund(sale.account):
            continue
        ordinary = 0.0
        capital = {IncomeType.LONG_TERM_CAPITAL_GAIN: 0.0, IncomeType.SHORT_TERM_CAPITAL_GAIN: 0.0}
        for lot, long_term in sale.lots:
            proceeds = _dollars(sale.account, lot.value, sale.month)
            for mark in marks(sale.account, lot, owner, sale.share):
                gain = proceeds * mark.share - mark.basis
                allowed = max(gain, -mark.inclusions)
                ordinary += allowed
                term = IncomeType.LONG_TERM_CAPITAL_GAIN if long_term else IncomeType.SHORT_TERM_CAPITAL_GAIN
                capital[term] += gain - allowed
        details = {"source": FUND_SALE_SOURCE, "month": sale.month[1], "currency": US_TAX_CURRENCY}
        country = sale.account.jurisdiction.country
        if ordinary:
            yield IncomeEntry(IncomeType.ORDINARY, ordinary, source_country=country, origin=sale.account, **details)
        for term, loss in capital.items():
            if loss < 0:
                yield IncomeEntry(term, loss, origin=sale.account, **details)


def leave(decedent: Any, account: Any, share: float) -> bool:
    """Give whoever takes ``decedent``'s ``share`` of ``account``, before the engine's basis moves, the U.S. basis they go on from (see the
    module docstring; nothing for an account that is no foreign fund). Whether §1014 lets the basis of any of it move to its
    value."""
    from ...property_rules import is_community_property
    from .cross_border import is_us_person

    if not is_foreign_fund(account):
        return True
    model, joint = decedent.model, share < 1.0
    held = [marks(account, lot, decedent, share) for lot in account.lots]
    # Somebody with inclusions, whose election as a resident is over, was no non-resident alien at all times either (§1291(e)(2)).
    marked = is_us_person(decedent, model.year, model.month) or any(m.inclusions for lot in held for m in lot)
    taker = decedent._taker_of(account)
    if taker is not None and (marked or joint):
        for lot, theirs in zip(account.lots, held, strict=True):
            value = _dollars(account, lot.value)
            left = tuple(
                Mark(m.share, min(m.basis, value * m.share) if marked else m.basis, 0.0, m.kept) for m in theirs
            )
            own = marks(account, lot, taker, 1.0 - share) if joint else ()
            if marked and joint and is_community_property(account):
                own = tuple(Mark(m.share, value * m.share, m.inclusions, m.kept) for m in own)
            _keep(lot, decedent, theirs)  # (asked again before the engine's basis moves, the answer is the same)
            _keep(lot, taker, own + left)
            _done_with_spec(lot)
    return marked or not joint


def lots_to_save(account: Any, tax_lots: "Callable[[Any], list[Any]]") -> "list[Any] | None":
    """The spec's lots of ``account`` (``tax_lots(account)``) with the U.S. figures of its owners who are U.S. persons (``accounts[].lots[].us``), or None
    when a run from now finds the same without them. The figures are of the whole lot, as the owners' part of it has them. A lot whose
    halves have histories of their own is written as a lot for each."""
    from .cross_border import is_us_person
    from .spec import tax_lot_block

    if not is_foreign_fund(account):
        return None
    model = account.model
    owners = [(who, share) for who, share in account.income_owners() if is_us_person(who, model.year, model.month)]
    if not owners:
        return None
    out, found = [], False
    for lot, written in zip(account.lots, tax_lots(account), strict=True):
        pieces = [mark for who, share in owners for mark in marks(account, lot, who, share)]
        whole = sum(mark.share for mark in pieces)
        if len(owners) > 1:
            both = Mark(whole, sum(mark.basis for mark in pieces), sum(mark.inclusions for mark in pieces), lot.kept)
            pieces = [both]
        for mark in pieces:
            part, basis, included = mark.share / whole, mark.basis / whole, mark.inclusions / whole
            # In another currency a run from now would read the cost at another month's rate.
            at_cost = account.currency == US_TAX_CURRENCY and abs(basis - lot.cost_basis * part - included) < _HALF_CENT
            us = tax_lot_block()(adjusted_basis=None if at_cost else basis, included=included)
            found = found or not at_cost or included > 0
            out.append(
                written.model_copy(
                    update={
                        "value": lot.value * part,
                        "cost_basis": lot.cost_basis * part,
                        "us": us if included > 0 or not at_cost else None,
                    }
                )
            )
    return out if found else None
