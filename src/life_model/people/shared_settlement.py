# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How the payment units of a household settle, and how those that can use the same account settle together.

A couple who pay separately are two payment units (:class:`~life_model.people.payment_unit.PaymentUnit`), and an account
they own jointly is usable by both: either can pay from the bank account, sell the brokerage account or draw the emergency
reserve, whoever holds the title. So that it does not matter who of them is built first, or who holds the title, such units
(:func:`units_together`) take the steps of the waterfall together, and before each one an account they share is divided
between them (:func:`share_out`):

* first, what a unit needs beyond what it has of its own for that step, in proportion to those needs when the account
  cannot cover them all;
* then the rest, in proportion to what each still wants of it.

A unit uses its share and no more. So while one of them still has a need at a step, nothing usable at that step is left, and
neither borrows or goes on to an account taxed more while there is money in a joint one. What a unit raises is its own,
also when it arrives in a shared bank account.

In December spouses in separate units settle together even when they share no account: a return may go by the income of both
(a state's deduction), and what each draws to pay the tax is income too. So both have raised their cash before either return
is figured. A sale of a joint account puts half of its gain on the other's return, so the sales are sized together
(:func:`_sell_together`), each with what the other's plan adds to the tax or takes off it, before anything is sold. Units
that settle a December lump come first, so that all of it is booked before a unit that has paid during the year figures its
return.

Every other unit settles by itself (:meth:`PaymentUnit.settle_month`, :meth:`PaymentUnit.settle_year`).
"""

import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .payment_unit import PaymentUnit, Seller

__all__ = ["settle_month", "settle_year", "share_out", "units_together"]

#: Less than this is float residue, not a need or a draw.
_DUST = 0.005

#: How often a December step is repeated while it raises anything, and a plan of sales is refined.
_ROUNDS = 20


def share_out(needs: list[float], accounts: "list[tuple[Any, float, tuple[int, ...]]]") -> "list[dict[Any, float]]":
    """Divide the accounts that several units can use (the module docstring has the rule).

    ``needs`` is what each unit has to pay; ``accounts`` are ``(account, value, users)`` in the order they are drawn, the
    ``users`` by their place in ``needs``: an account of one unit's own is one that only it can use. Returns, for each
    unit, its fraction of each shared account."""
    left = list(needs)
    own = [math.fsum(value for _, value, users in accounts if users == (i,)) for i in range(len(needs))]
    shares: list[dict[Any, float]] = [{} for _ in needs]
    for account, value, users in accounts:
        if len(users) == 1:
            own[users[0]] -= value
            left[users[0]] = max(0.0, left[users[0]] - value)
            continue
        if value <= 0:
            for i in users:
                shares[i][account] = 0.0
            continue
        beyond = [max(0.0, left[i] - own[i]) for i in users]
        total = math.fsum(beyond)
        if total >= value:
            taken = [value * need / total for need in beyond]
        else:
            wanted = [left[i] - need for i, need in zip(users, beyond, strict=True)]
            asked = math.fsum(wanted)
            part = min(1.0, (value - total) / asked) if asked > 0 else 0.0
            taken = [need + part * want for need, want in zip(beyond, wanted, strict=True)]
        # Nobody needs the rest now. It goes with the needs, for one that turns out to be a little larger.
        rest = max(0.0, value - math.fsum(taken))
        weight = math.fsum(needs[i] for i in users)
        for i, take in zip(users, taken, strict=True):
            left[i] -= take
            shares[i][account] = (take + rest * (needs[i] / weight if weight > 0 else 1 / len(users))) / value
    return shares


def _joint(unit: "PaymentUnit") -> "list[tuple[str, Any]]":
    """The accounts ``unit`` can use beside another unit, each with the waterfall step that draws it."""
    found = []
    for account in unit._unit_bank_accounts():
        if _outside(unit, account):
            found.append(("reserve" if getattr(account, "reserve", False) else "cash", account))
    for member in unit.members:
        found += [("taxable", account) for account in unit._brokerage_of(member) if _outside(unit, account)]
    return found


def _outside(unit: "PaymentUnit", account: Any) -> bool:
    joint = account.joint_owner
    return joint is not None and not (joint in unit.members and account.person in unit.members)


def units_together(units: "list[PaymentUnit]", *, spouses: bool = False) -> "list[list[PaymentUnit]]":
    """``units`` in groups that settle together, in order: those that can use the same account and, with ``spouses``, those
    of a married couple; else a unit alone."""
    if len(units) == 1:
        return [units]
    groups: list[list[PaymentUnit]] = []
    reach: list[set[int]] = []
    for unit in units:
        linked = {id(account) for _, account in _joint(unit)}
        if spouses:
            linked |= {id(who) for member in unit.members for who in (member, member.spouse) if who is not None}
        found = next((i for i, held in enumerate(reach) if held & linked), None)
        if found is None:
            groups.append([unit])
            reach.append(linked)
        else:
            groups[found].append(unit)
            reach[found] |= linked
    return groups


def _draw_order(units: "list[PaymentUnit]", source: str) -> "list[tuple[Any, float, tuple[int, ...]]]":
    """What ``units`` can draw at the ``source`` step, for :func:`share_out`: values in the first one's payment currency,
    after the floors each keeps."""
    value_of = units[0]._to_unit
    users: dict[Any, list[int]] = {}
    if source == "cash":
        banks = {}
        for i, unit in enumerate(units):
            for account in unit._cash_held():
                users[account] = [i]
            for account in unit._bank_accounts_in_draw_order():
                banks.setdefault(account, []).append(i)
        currency = units[0].currency
        ordered = sorted(units[0].in_draw_order(banks), key=lambda account: account.currency != currency)
        users.update((account, banks[account]) for account in ordered)
        return [(account, value_of(account.balance, account.currency), tuple(who)) for account, who in users.items()]

    own: list[tuple[Any, float, tuple[int, ...]]] = []
    shared: list[tuple[Any, float, tuple[int, ...]]] = []
    for i, unit in enumerate(units):
        spare = unit._available_for(source)
        room = math.inf if spare is None else value_of(spare, unit.currency)
        titled = []
        held = 0.0
        for member in unit._members_for(source):
            if source == "taxable":
                accounts = list(member.brokerage_accounts)
            else:
                accounts = [account for account in member.bank_accounts if getattr(account, "reserve", False)]
                held += sum(value_of(h.redeemable, h.currency) for h in member.fixed_income_holdings if h.reserve)
            titled += [account for account in accounts if _outside(unit, account)]
            held += sum(value_of(a.balance, a.currency) for a in accounts if not _outside(unit, a))
        own.append((unit, min(held, room), (i,)))
        room -= min(held, room)
        for account in titled:
            value = min(value_of(account.balance, account.currency), room)
            room -= value
            who = tuple(k for k, one in enumerate(units) if any(account is mine for _, mine in _joint(one)))
            shared.append((account, value, who))
    return own + sorted(shared, key=lambda one: one[0].person.name)


def _share(units: "list[PaymentUnit]", source: str, needs: list[float]) -> None:
    """Give each of ``units`` its share of the accounts they can all use at the ``source`` step, for ``needs`` (in the
    first one's payment currency)."""
    accounts = _draw_order(units, source)
    values = {id(account): value for account, value, _ in accounts}
    for unit, shares in zip(units, share_out(needs, accounts), strict=True):
        for account, fraction in shares.items():
            # What the floors leave of the account, in its currency.
            held = units[0]._to_unit(account.balance, account.currency)
            usable = account.balance * (values[id(account)] / held) if held > 0 else 0.0
            unit._shares[account] = usable * fraction


def _in_order(units: "list[PaymentUnit]") -> "list[PaymentUnit]":
    """``units`` in an order that does not depend on how they were built: whoever holds the title of a joint brokerage
    account first, then by name."""

    def key(unit):
        titled = any(_outside(unit, account) for member in unit.members for account in member.brokerage_accounts)
        return not titled, sorted((member.name, member.age) for member in unit.members)

    return sorted(units, key=key)


def settle_month(units: "list[PaymentUnit]") -> None:
    """Pay the month's bills of every one of ``units``."""
    for group in units_together(units):
        if len(group) == 1:
            group[0].settle_month()
        else:
            _settle_month_together(group)


def _settle_month_together(units: "list[PaymentUnit]") -> None:
    payments = [unit.paying_month() for unit in units]
    # Every unit's bills are known, and its money of the month received, before any is paid.
    waiting = {i: next(payment) for i, payment in enumerate(payments)}
    while waiting:
        place = min(draw.place for draw in waiting.values())
        source = next(draw.source for draw in waiting.values() if draw.place == place)
        if source in ("cash", "taxable", "reserve"):
            needs = [
                units[0]._to_unit(waiting[i].needed, unit.currency)
                if i in waiting and waiting[i].place == place
                else 0.0
                for i, unit in enumerate(units)
            ]
            _share(units, source, needs)
        for i in [i for i, draw in waiting.items() if draw.place == place]:
            following = next(payments[i], None)
            if following is None:
                del waiting[i]
            else:
                waiting[i] = following
    for unit in units:
        unit._shares.clear()


def settle_year(units: "list[PaymentUnit]") -> None:
    """Settle the tax year of every one of ``units``, in December, after the month's bills."""
    for group in units_together(units, spouses=True):
        if len(group) == 1:
            group[0].settle_year()
        else:
            _settle_year_together(group)


def _settle_year_together(units: "list[PaymentUnit]") -> None:
    """Settle the tax year of ``units``, who settle it together: the returns of those that settle a December lump are figured
    first, then of those that have paid during the year, each in the order of :func:`_in_order`. Benefits that go by the
    income of both spouses (Canada's) are known with the last of the returns and paid to the spouse whose return that is,
    whoever was built first."""
    in_order = _in_order(units)
    for unit in in_order:
        unit._prepare_year_end()
    lump = [unit for unit in in_order if not unit.pays_during_year]
    if len(lump) > 1:
        _fund_together(lump)
    # A unit that has paid during the year only figures its return, with every gain of the others' sales on it.
    settling = {id(unit): unit.settling_year() for unit in in_order}
    for unit in lump + [unit for unit in in_order if unit not in lump]:
        next(settling[id(unit)])
    # The money is raised and divided and the returns are figured by now, so the order they are paid in only orders the
    # entries: the household's.
    for unit in sorted(units, key=lambda unit: unit not in lump):
        for _ in settling[id(unit)]:
            pass
    for unit in units:
        unit._shares.clear()


def _tax_needs(units: "list[PaymentUnit]") -> list[float]:
    """The year's tax of each of ``units`` so far, in the first one's payment currency."""
    return [max(0.0, units[0]._to_unit(unit.coordinator.tax_with(), unit.currency)) for unit in units]


def _gaps(units: "list[PaymentUnit]") -> list[float]:
    """What of the year's tax the banks of each of ``units`` do not cover, in the first one's payment currency."""
    cash = [units[0]._to_unit(unit.bank_account_balance, unit.currency) for unit in units]
    return [max(0.0, tax - held) for tax, held in zip(_tax_needs(units), cash, strict=True)]


def _fund_together(units: "list[PaymentUnit]") -> None:
    """Raise the cash each of ``units`` needs for the year's tax, step by step, until no sale or withdrawal of one adds to
    what another needs."""
    _share(units, "cash", _tax_needs(units))
    for _ in range(_ROUNDS):
        raised = 0.0
        for source in units[0].draw_order[1:]:
            for _ in range(_ROUNDS):
                if source == "taxable":
                    arrived = _sell_together(units)
                else:
                    if source == "reserve":
                        _share(units, source, _gaps(units))
                    arrived = sum(unit.raise_for_tax(source) for unit in units)
                raised += arrived
                if source not in ("taxable", "reserve") or arrived < _DUST:
                    break
        if raised < _DUST:
            break
    for unit in units:
        unit._funded = True


def _sell_together(units: "list[PaymentUnit]") -> float:
    """Sell what each of ``units`` still needs for the year's tax, sized together: what one sells of a joint account books
    half of its gain or loss on the other's return. Returns the cash raised."""
    _share(units, "taxable", _gaps(units))
    sellers: list[list[Seller]] = [unit._sellers() for unit in units]
    planned = [(0.0, 0.0) for _ in units]
    for _ in range(_ROUNDS):
        moved = 0.0
        for i, unit in enumerate(units):
            unit.expect_gains_of([(units[k], planned[k][0], sellers[k]) for k in range(len(units)) if k != i])
            size = unit._size_sale(0.0, sellers[i])
            moved = max(moved, abs(size[0] - planned[i][0]))
            planned[i] = size
        if moved < _DUST:
            break
    raised = 0.0
    for unit, (gross, surplus) in zip(units, planned, strict=True):
        unit._expected_gains = []
        if gross >= _DUST:
            unit.sell_for_tax(gross, surplus)
            raised += gross
    return raised
