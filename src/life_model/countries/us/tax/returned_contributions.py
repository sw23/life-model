# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An IRA contribution over the year's limit, taken out again before the return is due (IRC §408(d)(4)).

:func:`return_excess_roth` and :func:`return_excess_traditional` (and :func:`take_back_traditional`, within the year) move it to the owner's bank at the year end, with its
net income (§408(d)(4)(C)): the pro rata share of what the IRA earned while it held the contribution, negative after a
loss (Treas. Reg. §1.408-11; Pub. 590-A, Worksheet 1-4). The year's last contributions come back first
(§1.408-11(c)(2)). The model's ledger says when the contributions went in and what the IRA earned since
(:class:`_IRAYear`).

* The contribution counts as never made: no deduction, no basis, no use of the year's limit.
* The net income is ordinary income of the year (§408(d)(4), last sentence), without the 10% additional tax
  (§72(t)(2)(A)(ix)). A loss is not deducted.
* What of a traditional IRA's contribution was converted to a Roth IRA in the meantime comes out of that one, and that part
  of the conversion counts as never made too. What was drawn from the IRA already cannot be returned.
* What somebody contributed before their death comes out of the account that has the money now
  (:func:`~life_model.countries.us.ira_year.money_of`), to whoever holds it, and the net income is that person's (§408(d)(1):
  the payee's).

Each return is two ledger entries: the contribution, with one of the :data:`RETURNED_IRA_CONTRIBUTIONS` causes, and its net
income (negative after a loss), with :data:`RETURNED_INCOME`.
"""

from typing import TYPE_CHECKING, Any

from ....ledger import FlowKind, account_label
from ....tax.income import IncomeType
from ..income_rules import US_TAX_CURRENCY
from ..ira_year import ReturnedContribution, contributed_iras, from_dollars, in_dollars, later_owners, money_of
from ..profile import us_profile

if TYPE_CHECKING:
    from ....people.person import Person

__all__ = [
    "EXCESS_ROTH_OVER_COMPENSATION",
    "EXCESS_ROTH_OVER_MAGI",
    "EXCESS_TRADITIONAL_OVER_COMPENSATION",
    "RETURNED_INCOME",
    "RETURNED_INCOME_SOURCE",
    "RETURNED_IRA_CONTRIBUTIONS",
    "conversions_after_contributions",
    "return_excess_roth",
    "return_excess_traditional",
    "returned_roth_income",
    "take_back_traditional",
]

#: Ledger causes of an IRA contribution taken out again at the year end, by the limit it was over.
EXCESS_TRADITIONAL_OVER_COMPENSATION = "excess traditional IRA contribution returned (over compensation)"
EXCESS_ROTH_OVER_COMPENSATION = "excess Roth IRA contribution returned (over compensation)"
EXCESS_ROTH_OVER_MAGI = "excess Roth IRA contribution returned (MAGI over the limit)"
_ROTH_CAUSES = frozenset({EXCESS_ROTH_OVER_COMPENSATION, EXCESS_ROTH_OVER_MAGI})
RETURNED_IRA_CONTRIBUTIONS = _ROTH_CAUSES | {EXCESS_TRADITIONAL_OVER_COMPENSATION}
#: Ledger cause of the net income that comes out with it.
RETURNED_INCOME = "net income of the excess IRA contribution returned"
#: The income entry's source of that net income.
RETURNED_INCOME_SOURCE = "returned_ira_contribution_income"

#: Less than half a cent is nothing to return.
_NOTHING = 0.005
_EARNINGS = frozenset({FlowKind.GROWTH.value, FlowKind.INTEREST.value, FlowKind.DIVIDEND.value})


class _IRAYear:
    """The current year's ledger entries of one account, in order, and what they say of its contributions."""

    def __init__(self, account: Any):
        self.account = account
        self.label = account_label(account)
        entries = []
        for entry in reversed(account.model.ledger.entries):
            if entry.year != account.model.year:
                break
            if self.label in (entry.from_account, entry.to_account) and entry.kind != FlowKind.FX_REVALUATION.value:
                entries.append(entry)
        self.entries = entries[::-1]

    def held_since(self, member: "Person", amount: float) -> int:
        """The position in the ledger of the first of ``member``'s last contributions that make up ``amount``."""
        from ..employer_plans import SELF_EMPLOYED_EMPLOYER_CAUSE

        left = amount
        since = self.entries[0].seq if self.entries else 0
        for entry in reversed(self.entries):
            contributed = entry.kind == FlowKind.CONTRIBUTION.value and entry.to_account == self.label
            if contributed and entry.agent_id == member.unique_id and entry.cause != SELF_EMPLOYED_EMPLOYER_CAUSE:
                since = entry.seq
                left -= entry.amount
                if left <= _NOTHING:
                    break
        return since

    def balance_before(self, seq: int) -> float:
        """What the account held before the entry at ``seq``."""
        balance = self.account.balance
        for entry in reversed(self.entries):
            if entry.seq < seq:
                break
            balance += -entry.amount if entry.to_account == self.label else entry.amount
        return balance

    def last_received(self) -> int:
        """The position in the ledger of the last entry that brought money in, without earnings (-1: none)."""
        received = (e.seq for e in reversed(self.entries) if e.to_account == self.label and e.kind not in _EARNINGS)
        return next(received, -1)

    def earned(self, since: int, until: "int | None" = None, coming: float = 0.0) -> float:
        """The net income of a dollar that went in with the entry at ``since``, up to the entry at ``until`` (None: now, after
        a transfer of ``coming`` to the account): (adjusted closing balance - adjusted opening balance) / adjusted opening
        balance (Treas. Reg. §1.408-11(a))."""
        earnings = taken_out = 0.0
        for entry in self.entries:
            if entry.seq < since or (until is not None and entry.seq >= until):
                continue
            into = entry.to_account == self.label
            if into and entry.kind in _EARNINGS:
                earnings += entry.amount
            elif not into:
                taken_out += entry.amount
        closing = self.account.balance if until is None else self.balance_before(until)
        opening = closing + coming + taken_out - earnings
        return max(-1.0, earnings / opening) if opening > 0 else 0.0

    def grown(self, since: int) -> float:
        """What a dollar that the entry at ``since`` brought in has become."""
        balance, grown = self.balance_before(since), 1.0
        for entry in self.entries:
            if entry.seq < since:
                continue
            into = entry.to_account == self.label
            if into and entry.kind in _EARNINGS and balance > 0:
                grown *= max(0.0, 1 + entry.amount / balance)
            balance += entry.amount if into else -entry.amount
        return grown

    def worth(self, since: int, until: int) -> float:
        """What a dollar put in from the entry at ``since`` on was worth at the entry at ``until``, on average: what was
        taken out in between took its share of the dollars and of what they had earned, a returned contribution its own."""
        balance = put_in = self.balance_before(since)
        for entry in self.entries:
            if entry.seq < since:
                continue
            if entry.seq >= until:
                break
            if entry.to_account != self.label:
                if entry.cause in RETURNED_IRA_CONTRIBUTIONS:
                    put_in -= entry.amount
                elif entry.cause != RETURNED_INCOME and balance > 0:
                    put_in -= put_in * min(1.0, entry.amount / balance)
                balance -= entry.amount
                continue
            balance += entry.amount
            if entry.kind not in _EARNINGS:
                put_in += entry.amount
        return balance / put_in if put_in > 0 else 0.0

    def conversions(self, since: int) -> "list[tuple[Any, Any]]":
        """The conversions to Roth IRAs after the entry at ``since``, the last first: ``(entry, Roth IRA)``."""
        roths = {account_label(roth): roth for roth in self.account.model.registries.roth_iras.get_all_items()}
        return [
            (entry, roths[entry.to_account])
            for entry in reversed(self.entries)
            if entry.seq > since and entry.from_account == self.label and entry.to_account in roths
        ]


def _passed_on(ira: Any) -> "tuple[_IRAYear, int] | None":
    """The inherited account that has the money of ``ira``, whose owner died, with the ledger entry that brought it; None
    while ``ira`` has it."""
    holder = money_of(ira)
    if holder is ira:
        return None
    year = _IRAYear(holder)
    label = account_label(ira)
    came = next((entry.seq for entry in year.entries if entry.from_account == label), None)
    if came is None:
        raise RuntimeError(
            f"the money of {label} is said to be in {year.label} (its owner died and left it to {holder.person.name}), but no "
            f"entry of the {ira.model.year} ledger brought it there"
        )
    return year, came


def _earned_since(ira: Any, since: int, coming: float = 0.0) -> float:
    """The net income of a dollar that went into ``ira`` at ``since``, up to now, wherever it is. ``coming``: see
    :meth:`_IRAYear.earned`."""
    passed = _passed_on(ira)
    if passed is None:
        return _IRAYear(ira).earned(since, coming=coming)
    heirs, seq = passed
    return (1 + _IRAYear(ira).earned(since, seq)) * (1 + heirs.earned(seq)) - 1


def _grown_since(ira: Any, since: int) -> float:
    """What a dollar that the entry at ``since`` brought into ``ira`` has become, wherever it is."""
    passed = _passed_on(ira)
    if passed is None:
        return _IRAYear(ira).grown(since)
    heirs, seq = passed
    return _IRAYear(ira).grown(since) * heirs.grown(seq)


def _returnable(member: "Person", ira: Any, excess: float, coming: float = 0.0) -> tuple[float, float]:
    """How much of ``excess`` of ``member``'s last contributions to ``ira`` can still come out with its net income, and
    that income. ``coming``: as it will be after a conversion of so much to ``ira``.

    What comes out with an earlier return of this month is figured with it, as one return of them all: its period begins
    before the first of the contributions returned (Treas. Reg. §1.408-11(b)(3)). After a conversion to the IRA in between
    they are two distributions, each with a period up to its own removal: the later one's net income is figured by itself,
    with the conversion in the opening balance (§1.408-11(b)(1))."""
    returned = us_profile(member).ira_year.returned.get(ira.unique_id, [])
    earlier = sum(r.amount for r in returned)
    held = money_of(ira).balance + coming
    received = _IRAYear(money_of(ira)).last_received()
    together = [r for r in returned if r.period == ira.model.period and r.seq > received and not coming]
    before, income_before = sum(r.amount for r in together), sum(r.income for r in together)

    def most(amount: float) -> tuple[float, float]:
        """The rate for a return of ``amount``, and what the account can pay at it."""
        rate = _earned_since(ira, _IRAYear(ira).held_since(member, earlier + amount), coming)
        return rate, max(0.0, (held + income_before - rate * before) / (1 + rate)) if rate > -1 else 0.0

    amount = excess
    for _ in range(5):  # fewer contributions were held for less time
        rate, payable = most(amount)
        if abs(min(excess, payable) - amount) < _NOTHING:
            break
        amount = min(excess, payable)
    rate, payable = most(amount)
    amount = min(amount, payable)
    return amount, rate * (before + amount) - income_before


def conversions_after_contributions(entries: "list[Any]", labels: "set[str]") -> "list[Any]":
    """The transfers from the IRAs with ``labels`` that came after a contribution to them, among a year's ledger
    ``entries``."""
    contributed: set[str | None] = set()
    moved = []
    for entry in entries:
        if entry.kind == FlowKind.CONTRIBUTION.value and entry.to_account in labels:
            contributed.add(entry.to_account)
        elif entry.kind == FlowKind.TRANSFER.value and entry.from_account in contributed:
            moved.append(entry)
    return moved


def _pay_out(member: "Person", ira: Any, amount: float, income: float, cause: str) -> float:
    """Move a contribution of ``member``'s of ``amount`` and its net ``income`` from ``ira``, or the account that has its
    money, to the bank of whoever holds it, and post the income. Returns what arrived there."""
    from ....model import snap_money

    account = money_of(ira)
    holder = account.person
    account.balance = max(0.0, snap_money(account.balance - amount - income))
    destination = holder.cash_destination
    post = member.model.ledger.post_transfer
    arrived = post(amount, account, destination, FlowKind.WITHDRAWAL, cause=cause, agent=member)
    if income:
        arrived += post(income, account, destination, FlowKind.WITHDRAWAL, cause=RETURNED_INCOME, agent=member)
    holder.receive_cash(arrived, post=False)
    if income > 0:
        # An heir whose own return of the year is filed already leaves it on the return of the person who died.
        payee = member if member.model.year in us_profile(holder).tax_returns else holder
        payee.income.add(IncomeType.PRETAX_DISTRIBUTION, income, source=RETURNED_INCOME_SOURCE, origin=account)
    return arrived


def return_excess_roth(member: "Person", excess: float, cause: str) -> bool:
    """Return ``excess`` of ``member``'s Roth IRA contributions of the year, as far as the money is still there. ``cause``
    names the limit: :data:`EXCESS_ROTH_OVER_MAGI` or :data:`EXCESS_ROTH_OVER_COMPENSATION`. Returns whether there was net
    income to tax."""
    taxed = False
    for ira in contributed_iras(member, "roth"):
        amount = min(from_dollars(ira.model, excess, ira.currency), ira.contributions_of(member))
        if amount <= _NOTHING or money_of(ira).balance <= 0:
            continue
        amount, income = _returnable(member, ira, amount)
        if amount <= _NOTHING:
            continue
        _pay_out(member, ira, amount, income, cause)
        taxed = taxed or income > 0
        _note_returned(member, ira, amount, income)
        if money_of(ira) is ira:
            ira.basis.contribute(-amount)
        excess -= in_dollars(ira.model, amount, ira.currency)
    return taxed


def returned_roth_income(member: "Person", excess: float, converted: float = 0.0, target: Any = None) -> float:
    """The net income, in dollars, that :func:`return_excess_roth` would bring out with ``excess`` after a conversion of
    ``converted`` dollars to the Roth IRA ``target``. Nothing moves."""
    total = 0.0
    for ira in contributed_iras(member, "roth"):
        amount = min(from_dollars(ira.model, excess, ira.currency), ira.contributions_of(member))
        coming = from_dollars(ira.model, converted, ira.currency) if ira is target else 0.0
        if amount <= _NOTHING or money_of(ira).balance + coming <= 0:
            continue
        amount, income = _returnable(member, ira, amount, coming)
        total += in_dollars(ira.model, max(0.0, income), ira.currency)
        excess -= in_dollars(ira.model, amount, ira.currency)
    return total


def _note_returned(member: "Person", ira: Any, amount: float, income: float) -> None:
    """Take a returned contribution of ``amount`` to ``ira`` off ``member``'s contributions of the year."""
    ira.take_back_contribution(member, amount)
    returned = ReturnedContribution(ira.model.period, amount, income, len(ira.model.ledger.entries))
    us_profile(member).ira_year.returned.setdefault(ira.unique_id, []).append(returned)


def return_excess_traditional(member: "Person", excess: float) -> None:
    """Return ``excess`` of ``member``'s traditional IRA contributions of the year (over the compensation), first what the
    traditional IRAs still hold, then what was converted since, from the Roth IRA that has it. What they no longer hold was
    withdrawn already."""
    record = us_profile(member).ira_year
    iras = contributed_iras(member, "traditional")
    for ira in iras:
        amount = min(from_dollars(ira.model, excess, ira.currency), ira.contributions_of(member))
        if amount <= _NOTHING or money_of(ira).balance <= 0:
            continue
        since = _IRAYear(ira).held_since(member, amount)
        amount, income = _returnable(member, ira, amount)
        if amount <= _NOTHING:
            continue
        if record.at_death is not None:
            grown = 1 + _IRAYear(ira).earned(since, record.at_death.seq)
            record.at_death.value -= in_dollars(ira.model, amount * grown, ira.currency)
        _pay_out(member, ira, amount, income, EXCESS_TRADITIONAL_OVER_COMPENSATION)
        _note_returned(member, ira, amount, income)
        _deduction_not_made(member, ira, amount)
        excess -= in_dollars(ira.model, amount, ira.currency)
    for ira in iras:
        amount = min(from_dollars(ira.model, excess, ira.currency), ira.contributions_of(member))
        if amount > _NOTHING:
            excess -= in_dollars(ira.model, _return_converted(member, ira, amount), ira.currency)


def take_back_traditional(member: "Person", cash: float) -> float:
    """Return what of ``member``'s traditional IRA contributions of the year brings ``cash`` (in the currency of their bank)
    with its net income, as far as the IRAs still hold them: before there is any compensation for them they are over the
    limit. Returns the cash raised."""
    ledger = member.model.ledger
    raised = 0.0
    for ira in contributed_iras(member, "traditional"):
        if ira.person is not member or cash - raised <= _NOTHING:
            continue
        wanted = ledger.source_amount_for(cash - raised, ira, member.cash_destination)
        amount = ira.contributions_of(member)
        for _ in range(3):  # what comes out with its net income is the cash wanted
            amount, income = _returnable(member, ira, amount)
            if amount <= 0 or amount + income <= wanted + _NOTHING:
                break
            amount *= wanted / (amount + income)
        amount, income = _returnable(member, ira, amount)
        if amount > _NOTHING:
            raised += _pay_out(member, ira, amount, income, EXCESS_TRADITIONAL_OVER_COMPENSATION)
            _note_returned(member, ira, amount, income)
            _deduction_not_made(member, ira, amount)
    return raised


def _deduction_not_made(member: "Person", ira: Any, amount: float) -> None:
    """Take a returned contribution of ``amount`` to a traditional ``ira`` off the deduction."""
    amount = in_dollars(ira.model, amount, ira.currency)
    member.income.add(IncomeType.ORDINARY, amount, source="ira_deduction", currency=US_TAX_CURRENCY)


def _return_converted(member: "Person", ira: Any, excess: float) -> float:
    """Return up to ``excess`` of the year's contributions to the traditional ``ira`` from the Roth IRAs they were converted
    to. The contribution's net income is what it earned in ``ira`` until the conversion and in the Roth IRA since, each
    conversion's part by itself. Returns the contributions returned."""
    record = us_profile(member).ira_year
    # A surviving spouse may have converted what somebody put in before they died, and have died this year too.
    later = [] if record.at_death is None else later_owners(member, record.at_death.iras)
    owners = {member, *later, ira.person}
    conversions = [d for who in owners for d in us_profile(who).ira_year.distributions if d.transfers]
    year = _IRAYear(ira)
    since = year.held_since(member, excess + sum(r.amount for r in record.returned.get(ira.unique_id, [])))
    returned = 0.0
    for entry, roth in year.conversions(since):
        conversion = next((d for d in conversions if entry.seq in d.transfers), None)
        if conversion is None or excess - returned <= _NOTHING:
            continue
        before = year.worth(since, entry.seq)
        whole = before * _grown_since(roth, entry.seq)
        if whole <= 0:
            continue
        converted = min(entry.amount, conversion.lot.amount)
        amount = min(excess - returned, converted / before, money_of(roth).balance / whole)
        if amount <= _NOTHING:
            continue
        conversion.shrink(amount * before)
        roth.conversions.drop_spent()
        us_profile(conversion.person).roth_conversions_ytd -= amount * before
        _pay_out(member, roth, amount, amount * (whole - 1), EXCESS_TRADITIONAL_OVER_COMPENSATION)
        ira.take_back_contribution(member, amount)
        _deduction_not_made(member, ira, amount)
        returned += amount
    return returned
