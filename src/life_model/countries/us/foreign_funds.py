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
* somebody who becomes a U.S. person starts from the value on the first day of that year if it is greater than the basis (§1296(l), 26 CFR
  §1.1296-1(d)(5)(i)), at the exchange rate of the year's first month in the run. It is so "solely for purposes of this section": a sale is
  figured on the basis without it, and the rise from before is a capital gain then (its (d)(5)(ii) Example), :attr:`Mark.before`;
* a gift takes its part of both along, with no loss: §1296 allows one at a year's end and on a sale or other disposition with a loss. Given to
  a charity, it is deducted at its value less the gain that a sale would have as ordinary income (§170(e)(1)(A); :func:`deductible`);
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
bought. The spec has them in ``accounts[].lots[].us`` (:func:`lots_to_save`). Who is a U.S. person is
:func:`~life_model.countries.us.cross_border.is_us_person`'s to say: whoever the U.S. taxes on worldwide income.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Any

from ...tax.income import IncomeEntry, IncomeType
from .income_rules import FUND_SALE_SOURCE, US_TAX_CURRENCY

__all__ = ["Mark", "deductible", "inclusion", "is_foreign_fund", "leave", "lots_to_save", "marks", "record", "sold"]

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
    #: What of the basis is the rise from before the owner was a U.S. person (§1296(l)), in dollars.
    before: float = 0.0
    #: The last year with an inclusion, or with a death that gave the owner this part (None: neither).
    year: int | None = None

    def of(self, lot: Any) -> "Mark":
        """The mark of what ``lot`` still has of it."""
        part = lot.kept / self.kept if self.kept else 0.0
        if part == 1.0:
            return self
        return replace(
            self, basis=self.basis * part, inclusions=self.inclusions * part, before=self.before * part, kept=lot.kept
        )


def is_foreign_fund(account: Any) -> bool:
    """Whether the U.S. marks ``account`` to market for an owner who is a U.S. person: a taxable account with lots, in another
    country."""
    return hasattr(account, "lots") and account.jurisdiction.country != US


def marks(account: Any, lot: Any, owner: Any, share: float) -> tuple[Mark, ...]:
    """The marks of ``owner``'s part of ``lot`` (``share`` of it, for one without any so far): the spec's, else its cost; with the value
    on the first day of the year in which they become a U.S. person (§1296(l))."""
    from ...cross_border.moves import lot_cost

    held, given = lot.country_records.get(US, {}).get(owner.unique_id), None
    if held is not None:
        found = tuple(mark.of(lot) for mark in held)
    else:
        basis, included, before = lot_cost(account, lot, US_TAX_CURRENCY), 0.0, 0.0
        given = _given(account, lot, owner)
        if given is not None:
            # (The block is of the lot as it was then, the cost of what is left of it.)
            included, before = given.included * lot.kept, given.gain_before_us_person * lot.kept
            basis = basis + included + before if given.adjusted_basis is None else given.adjusted_basis * lot.kept
        found = (Mark(share, basis * share, included * share, lot.kept, before * share),)
    year = owner.model.year
    if all(mark.year is not None and mark.year >= year - 1 for mark in found):
        return found
    first = _first_day(account, lot, owner, given=given is not None)
    if first is None:
        return found
    return tuple(
        replace(mark, basis=first * mark.share, before=mark.before + first * mark.share - mark.basis)
        if first * mark.share > mark.basis and (mark.year is None or mark.year < year - 1)
        else mark
        for mark in found
    )


def _given(account: Any, lot: Any, owner: Any) -> Any:
    """What the spec says of ``owner``'s part of ``lot`` (None: nothing). Without a word on the joint owner's half, it is about
    each owner who is a U.S. person at some time."""
    from .cross_border import ever_us_person

    block = lot.country_blocks.get(US)
    if block is None:
        return None
    if block.joint_owner is not None:
        return block.joint_owner if owner is account.joint_owner else block
    return block if ever_us_person(owner) else None


def _first_day(account: Any, lot: Any, owner: Any, *, given: bool) -> float | None:
    """What ``lot`` (as much of it as is left) was worth in dollars on the first day of this year, if ``owner`` had it then and becomes a
    U.S. person in the year (else None). Figures ``given`` for a run that starts later in a year have it already."""
    from .cross_border import is_us_person

    model = owner.model
    year, first = model.year, (model.year, model.first_month_of_year)
    if lot.year_opening is None or lot.year_opening[0] != year or (lot.valued or (0, 0))[0] == year:
        return None
    if given and first[1] != 1:
        return None
    if is_us_person(owner, year - 1, 12):
        return None
    if not is_us_person(owner, year, model.month) and (owner.is_deceased or not is_us_person(owner, year, 12)):
        return None
    _, value, kept = lot.year_opening
    return _dollars(account, value * (lot.kept / kept if kept else 0.0), first)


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
    for lot in account.lots:
        value, after = _dollars(account, lot.value), []
        for mark in marks(account, lot, owner, share):
            change, year = _change(mark, value), owner.model.year
            included = max(0.0, mark.inclusions + change)
            after.append(replace(mark, basis=mark.basis + change, inclusions=included, year=year))
        if US in lot.country_blocks:
            # The other owner's figures of the spec, if they have none of their own yet, before it is done with.
            for who, part in account.income_owners():
                if who is not owner and who.unique_id not in lot.country_records.get(US, {}):
                    _keep(lot, who, marks(account, lot, who, part))
            _done_with_spec(lot)
        _keep(lot, owner, tuple(after))


def sold(owner: Any) -> "Iterator[IncomeEntry]":
    """The year's sales of ``owner``'s foreign funds as the U.S. books them, in dollars: the ordinary gain or loss of each, the capital
    gain from before they were a U.S. person, and the capital loss beyond the unreversed inclusions. That one has no source country: only the part a return deducts against other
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
                capital[term] += gain - allowed + mark.before
        details = {"source": FUND_SALE_SOURCE, "month": sale.month[1], "currency": US_TAX_CURRENCY}
        country = sale.account.jurisdiction.country
        if ordinary:
            yield IncomeEntry(IncomeType.ORDINARY, ordinary, source_country=country, origin=sale.account, **details)
        for term, amount in capital.items():
            if amount:
                source = country if amount > 0 else None
                yield IncomeEntry(term, amount, source_country=source, origin=sale.account, **details)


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
    # Somebody who was a U.S. person earlier in the holding period (an election as a resident that is over) was no non-resident alien
    # "at all times" in it either (§1291(e)(2)).
    since = min((lot.acquired_year for lot in account.lots), default=model.year)
    marked = is_us_person(decedent, model.year, model.month) or any(
        is_us_person(decedent, year, 12) for year in range(since, model.year)
    )
    taker = decedent._taker_of(account)
    if taker is not None and (marked or joint):
        for lot, theirs in zip(account.lots, held, strict=True):
            value = _dollars(account, lot.value)
            left = tuple(_left(m, value * m.share if marked else m.basis, model.year) for m in theirs)
            own = marks(account, lot, taker, 1.0 - share) if joint else ()
            if marked and joint and is_community_property(account):
                own = tuple(replace(m, basis=value * m.share, before=0.0) for m in own)
            _keep(lot, decedent, theirs)  # (asked again before the engine's basis moves, the answer is the same)
            _keep(lot, taker, own + left)
            _done_with_spec(lot)
    return marked or not joint


def deductible(owner: Any, gift: Any) -> float:
    """What a U.S. return may deduct, in dollars, of ``owner``'s part of the shares of a foreign fund given to a charity (a
    :class:`~life_model.account.brokerage.LotSale`): the value less "the amount of gain which would not have been long-term capital gain" on a
    sale (§170(e)(1)(A)), so at most the adjusted basis. Nothing of the part of somebody who is no U.S. person, which is their gift."""
    from .cross_border import is_us_person

    if not is_us_person(owner, *gift.month):
        return 0.0
    return sum(
        min(_dollars(gift.account, lot.value, gift.month) * mark.share, mark.basis)
        for lot, _ in gift.lots
        for mark in marks(gift.account, lot, owner, gift.share)
    )


def _left(mark: Mark, value: float, year: int) -> Mark:
    """What the taker of a part worth ``value`` goes on from: each of its bases, that of §1296 and that of a sale, or the value if less."""
    basis = min(mark.basis, value)
    sale = min(mark.basis - mark.before, value)
    return replace(mark, basis=basis, inclusions=0.0, before=basis - sale, year=year)


def lots_to_save(account: Any, tax_lots: "Callable[[Any], list[Any]]") -> "list[Any] | None":
    """The spec's lots of ``account`` (``tax_lots(account)``) with the U.S. figures of its owners, if one is a U.S. person at some time
    (``accounts[].lots[].us``), or None when a run from now finds the same without them. The figures are of the whole lot, as the
    owners' part of it has them, with the joint owner's own when the two differ. A lot whose halves have histories of their own is
    written as a lot for each."""
    from .cross_border import ever_us_person

    owners = account.income_owners() if is_foreign_fund(account) else []
    ever = [ever_us_person(who) for who, _ in owners]
    if not any(ever):
        return None
    out, found = [], False
    for lot, written in zip(account.lots, tax_lots(account), strict=True):
        held = [marks(account, lot, who, share) for who, share in owners]
        for pieces in [[mark] for mark in held[0]] if len(owners) == 1 else [[_whole(theirs) for theirs in held]]:
            part = pieces[0].share if len(owners) == 1 else 1.0
            figures = [_figures(account, lot, mark, part) for mark in pieces]
            block = _block(figures, ever, titled=0 if owners[0][0] is account.person else 1)
            found = found or block is not None
            changed = {"value": lot.value * part, "cost_basis": lot.cost_basis * part, "us": block}
            out.append(written.model_copy(update=changed))
    return out if found else None


def _whole(theirs: "tuple[Mark, ...]") -> Mark:
    """One owner's ``theirs`` as one mark."""
    if len(theirs) == 1:
        return theirs[0]
    basis, inclusions, before = (sum(getattr(m, name) for m in theirs) for name in ("basis", "inclusions", "before"))
    return replace(theirs[0], share=sum(m.share for m in theirs), basis=basis, inclusions=inclusions, before=before)


def _figures(account: Any, lot: Any, mark: Mark, part: float) -> "dict[str, float | None]":
    """The spec's figures of ``part`` of ``lot``, if all of it were as ``mark``'s; none of them for its cost alone."""
    basis, included, before = (amount * part / mark.share for amount in (mark.basis, mark.inclusions, mark.before))
    # In another currency a run from now would read the cost at another month's rate.
    at_cost = (
        account.currency == US_TAX_CURRENCY and abs(basis - lot.cost_basis * part - included - before) < _HALF_CENT
    )
    given = {"adjusted_basis": None if at_cost else basis, "included": included, "gain_before_us_person": before}
    return {name: amount for name, amount in given.items() if amount}


def _block(figures: "list[dict[str, float | None]]", ever: "list[bool]", titled: int) -> Any:
    """The ``us`` block of a lot with these ``figures`` of each owner (None: it needs none). One without a joint owner's is about each
    owner who is ``ever`` a U.S. person."""
    from .spec import tax_lot_block, tax_lot_half

    if not any(figures):
        return None
    theirs = [one for one, us_person in zip(figures, ever, strict=True) if one or us_person]
    if len(theirs) == 1 and any(ever) or len(theirs) == 2 and all(ever) and _same(*theirs):
        return tax_lot_block()(**theirs[0])
    return tax_lot_block()(**figures[titled], joint_owner=tax_lot_half()(**figures[1 - titled]))


def _same(one: "dict[str, float | None]", two: "dict[str, float | None]") -> bool:
    return all(abs((one.get(name) or 0.0) - (two.get(name) or 0.0)) < _HALF_CENT for name in {*one, *two})
