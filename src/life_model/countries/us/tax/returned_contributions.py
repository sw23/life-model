# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An IRA contribution over the year's limit, taken out again before the return is due (IRC §408(d)(4)).

:func:`return_excess_roth` and :func:`return_excess_traditional` move it to the owner's bank at the year end, with its
net income (§408(d)(4)(C)): the pro rata share of what the IRA earned while it held the contribution, negative after a
loss (Treas. Reg. §1.408-11; Pub. 590-A, Worksheet 1-4). The year's last contributions come back first
(§1.408-11(c)(2)). The model's ledger says when the contributions went in and what the IRA earned since
(:class:`_IRAYear`).

* The contribution counts as never made: no deduction, no basis, no use of the year's limit.
* The net income is ordinary income of the year (§408(d)(4), last sentence), without the 10% additional tax
  (§72(t)(2)(A)(ix)). A loss is not deducted.
* What of a traditional IRA's contribution was converted to a Roth IRA in the meantime comes out of that one, and that part
  of the conversion counts as never made too. What was drawn from the IRA already cannot be returned.

Each return is two ledger entries: the contribution, with one of the :data:`RETURNED_IRA_CONTRIBUTIONS` causes, and its net
income (negative after a loss), with :data:`RETURNED_INCOME`.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from ....ledger import FlowKind, account_label
from ....tax.income import IncomeType
from ..income_rules import OTHER_UNTAXED_DISTRIBUTIONS, US_TAX_CURRENCY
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
    "moved_so_far",
    "return_excess_roth",
    "return_excess_traditional",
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
    """The current year's ledger entries of one IRA, in order, and what they say of its contributions."""

    def __init__(self, ira: Any):
        self.ira = ira
        self.label = account_label(ira)
        entries = []
        for entry in reversed(ira.model.ledger.entries):
            if entry.year != ira.model.year:
                break
            if self.label in (entry.from_account, entry.to_account) and entry.kind != FlowKind.FX_REVALUATION.value:
                entries.append(entry)
        self.entries = [*_before_the_run(ira, self.label), *entries[::-1]]

    def held_since(self, amount: float) -> int:
        """The position in the ledger of the first of the last contributions that make up ``amount``, without what was
        returned already."""
        from ..agents.roth_ira import RothIRA
        from ..employer_plans import SELF_EMPLOYED_EMPLOYER_CAUSE

        returned = _ROTH_CAUSES if isinstance(self.ira, RothIRA) else {EXCESS_TRADITIONAL_OVER_COMPENSATION}
        left = amount + sum(e.amount for e in self.entries if e.from_account == self.label and e.cause in returned)
        since = self.entries[0].seq if self.entries else 0
        for entry in reversed(self.entries):
            contributed = entry.kind == FlowKind.CONTRIBUTION.value and entry.to_account == self.label
            if contributed and entry.cause != SELF_EMPLOYED_EMPLOYER_CAUSE:
                since = entry.seq
                left -= entry.amount
                if left <= _NOTHING:
                    break
        return since

    def earned(self, since: int, until: "int | None" = None) -> float:
        """The net income of a dollar that went in with the entry at ``since``, up to the entry at ``until`` (None: now):
        (adjusted closing balance - adjusted opening balance) / adjusted opening balance (Treas. Reg. §1.408-11(a))."""
        balance = self.ira.balance
        earnings = taken_out = 0.0
        for entry in reversed(self.entries):
            if entry.seq < since:
                break
            into = entry.to_account == self.label
            if until is not None and entry.seq >= until:
                balance += -entry.amount if into else entry.amount
            elif into and entry.kind in _EARNINGS:
                earnings += entry.amount
            elif not into:
                taken_out += entry.amount
        opening = balance + taken_out - earnings
        return max(-1.0, earnings / opening) if opening > 0 else 0.0

    def returnable(self, amount: float) -> tuple[float, float]:
        """How much of ``amount`` of the last contributions the IRA still holds with its net income, and the net income of
        a dollar of it."""
        rate = 0.0
        for _ in range(2):  # fewer contributions were held for less time
            rate = self.earned(self.held_since(amount))
            amount = min(amount, self.ira.balance / (1 + rate)) if rate > -1 else 0.0
        return amount, rate

    def conversions(self, since: int) -> "list[tuple[Any, Any]]":
        """The conversions to the owner's Roth IRAs after the entry at ``since``, the last first: ``(entry, Roth IRA)``."""
        roths = {account_label(roth): roth for roth in self.ira.person.roth_iras}
        return [
            (entry, roths[entry.to_account])
            for entry in reversed(self.entries)
            if entry.seq > since and entry.from_account == self.label and entry.to_account in roths
        ]


class _Movement(NamedTuple):
    """What went into or out of an IRA in a month before the run, as far as a ledger entry says it."""

    seq: int
    kind: str
    from_account: "str | None"
    to_account: "str | None"
    amount: float
    cause: "str | None" = None


def _before_the_run(ira: Any, label: "str | None") -> "list[_Movement]":
    """The year's movements of ``ira`` in the months before a run that goes on with the year (``TaxAdvantagedAccount.moved_before``),
    in the order of a month: what was taken out, what it earned, what was contributed."""
    if ira.model.year != ira.model.start_year:
        return []
    kinds = (
        ("withdrawn", FlowKind.WITHDRAWAL.value, True),
        ("earned", FlowKind.GROWTH.value, False),
        ("contributed", FlowKind.CONTRIBUTION.value, False),
    )
    found = [
        (month, order, kind, out, amount)
        for order, (name, kind, out) in enumerate(kinds)
        for month, amount in ira.moved_before.get(name, {}).items()
    ]
    return [
        _Movement(seq - len(found), kind, label if out else None, None if out else label, amount)
        for seq, (_, _, kind, out, amount) in enumerate(sorted(found))
    ]


def moved_so_far(ira: Any) -> "dict[str, dict[int, float]]":
    """The year's movements of ``ira`` by month, for a household saved during the year: ``contributed``, ``earned`` and
    ``withdrawn``. Empty without a contribution, which alone can be returned."""
    year, model = _IRAYear(ira), ira.model
    names = {FlowKind.CONTRIBUTION.value: "contributed", **dict.fromkeys(_EARNINGS, "earned")}
    found = {name: dict(months) for name, months in ira.moved_before.items()} if model.year == model.start_year else {}
    for entry in year.entries:
        if isinstance(entry, _Movement):
            continue
        name = "withdrawn" if entry.from_account == year.label else names.get(entry.kind)
        if name is not None:
            months = found.setdefault(name, {})
            months[entry.month] = months.get(entry.month, 0.0) + entry.amount
    return found if found.get("contributed") else {}


def ira_year_so_far(ira: Any, figures: "dict[str, Any]") -> "dict[str, Any]":
    """``figures`` of the year with the months of its contributions (``contributed``, unless they came evenly) and what the
    IRA has earned and paid out in each (``by_month``)."""
    from ..agents.base import contributions_to_say

    moved = moved_so_far(ira)
    if not moved or "contributed" not in figures:
        return figures
    contributed = contributions_to_say(ira.model, figures["contributed"], moved.pop("contributed"))
    return {**figures, "contributed": contributed, **({"by_month": moved} if moved else {})}


def resume_ira_months(ira: Any, figures: "Mapping[str, Any]") -> "dict[str, Any]":
    """Take over the months of :func:`ira_year_so_far`'s ``figures`` and return the others, with the year's total."""
    from ..agents.base import contributions_by_month

    contributed = contributions_by_month(ira.model, figures.get("contributed", 0.0))
    by_month = figures.get("by_month")
    ira.moved_before = {"contributed": contributed, **({} if by_month is None else by_month.figures())}
    kept = {name: value for name, value in figures.items() if name not in ("by_month", "contributed")}
    return {**kept, "contributed": sum(contributed.values())} if contributed else kept


def conversions_after_contributions(entries: "list[Any]", labels: "set[str | None]") -> "set[str | None]":
    """The labels of the accounts to which the IRAs with ``labels`` transferred money after a contribution to them, among a
    year's ledger ``entries``."""
    contributed: set[str | None] = set()
    received: set[str | None] = set()
    for entry in entries:
        if entry.kind == FlowKind.CONTRIBUTION.value and entry.to_account in labels:
            contributed.add(entry.to_account)
        elif entry.kind == FlowKind.TRANSFER.value and entry.from_account in contributed:
            received.add(entry.to_account)
    return received - {None}


def _pay_out(member: "Person", ira: Any, amount: float, income: float, cause: str) -> None:
    """Move a contribution of ``amount`` and its net ``income`` from ``ira`` to ``member``'s bank, and post the income."""
    from ....model import snap_money

    ira.balance = max(0.0, snap_money(ira.balance - amount - income))
    destination = member.cash_destination
    post = member.model.ledger.post_transfer
    arrived = post(amount, ira, destination, FlowKind.WITHDRAWAL, cause=cause, agent=member)
    if income:
        arrived += post(income, ira, destination, FlowKind.WITHDRAWAL, cause=RETURNED_INCOME, agent=member)
    member.receive_cash(arrived, post=False)
    if income > 0:
        member.income.add(IncomeType.PRETAX_DISTRIBUTION, income, source=RETURNED_INCOME_SOURCE, origin=ira)


def return_excess_roth(member: "Person", excess: float, cause: str) -> bool:
    """Return ``excess`` of ``member``'s Roth IRA contributions of the year, as far as the IRAs still hold them. ``cause``
    names the limit: :data:`EXCESS_ROTH_OVER_MAGI` or :data:`EXCESS_ROTH_OVER_COMPENSATION`. Returns whether there was net
    income to tax."""
    taxed = False
    for ira in member.roth_iras:
        amount = min(excess, ira.contributions_ytd)
        if amount <= 0 or ira.balance <= 0:
            continue
        amount, rate = _IRAYear(ira).returnable(amount)
        _pay_out(member, ira, amount, amount * rate, cause)
        ira.contributions_ytd -= amount
        ira.basis.contribute(-amount)
        excess -= amount
        taxed = taxed or amount * rate > 0
    return taxed


def return_excess_traditional(member: "Person", excess: float) -> None:
    """Return ``excess`` of ``member``'s traditional IRA contributions of the year (over the compensation), first what the
    traditional IRAs still hold, then what was converted since, from the Roth IRA that has it. What they no longer hold was
    withdrawn already."""
    for ira in member.traditional_iras:
        amount = min(excess, ira.contributions_ytd)
        if amount <= 0 or ira.balance <= 0:
            continue
        amount, rate = _IRAYear(ira).returnable(amount)
        _pay_out(member, ira, amount, amount * rate, EXCESS_TRADITIONAL_OVER_COMPENSATION)
        _contribution_not_made(member, ira, amount)
        excess -= amount
    for ira in member.traditional_iras:
        amount = min(excess, ira.contributions_ytd)
        if amount > _NOTHING:
            excess -= _return_converted(member, ira, amount)


def _contribution_not_made(member: "Person", ira: Any, amount: float) -> None:
    """Take a returned contribution of ``amount`` to a traditional ``ira`` off the year's contributions and deduction."""
    ira.contributions_ytd -= amount
    member.income.add(IncomeType.ORDINARY, amount, source="ira_deduction", currency=US_TAX_CURRENCY)


def _return_converted(member: "Person", ira: Any, excess: float) -> float:
    """Return up to ``excess`` of the year's contributions to the traditional ``ira`` from the Roth IRAs they were converted
    to. The contribution's net income is what it earned in ``ira`` until the conversion and in the Roth IRA since. Returns
    the contributions returned."""
    model = member.model
    year = _IRAYear(ira)
    since = year.held_since(excess)
    returned = 0.0
    for entry, roth in year.conversions(since):
        before = year.earned(since, entry.seq)
        after = _IRAYear(roth).earned(entry.seq)
        whole = (1 + before) * (1 + after)
        converted = min(entry.amount, roth.conversions.of_year(model.year))
        if whole <= 0 or excess - returned <= _NOTHING:
            continue
        amount = min(excess - returned, converted / (1 + before), roth.balance / whole)
        if amount <= _NOTHING:
            continue
        _conversion_not_made(member, ira, roth, amount * (1 + before))
        _pay_out(member, roth, amount, amount * (whole - 1), EXCESS_TRADITIONAL_OVER_COMPENSATION)
        _contribution_not_made(member, ira, amount)
        returned += amount
    return returned


def _conversion_not_made(member: "Person", ira: Any, roth: Any, amount: float) -> None:
    """Take ``amount`` off this year's conversion from ``ira`` to ``roth``: its income, the Roth IRA's conversion basis, and
    the nondeductible basis it recovered that the smaller conversion does not.

    A conversion of C out of IRAs worth V recovers the share r = basis / V of itself (Form 8606, lines 6 to 11). With the
    money never contributed it is C - amount out of V - amount, which recovers r x amount x (V - C) / (V - amount) less. V - C
    is what the traditional IRAs still hold."""
    model = member.model
    converted, share = roth.conversions.of_year(model.year), roth.conversions.untaxed_share(model.year)
    left = sum(other.balance for other in member.traditional_iras)
    worth = left + converted - amount
    basis = share * amount * left / worth if worth > 0 else 0.0
    basis = basis if basis > _NOTHING else 0.0
    roth.conversions.undo(amount, amount - basis, model.year)
    us_profile(member).roth_conversions_ytd -= amount
    member.income.add(
        IncomeType.PRETAX_DISTRIBUTION, basis - amount, source="roth_conversion", currency=member.currency
    )
    if basis > 0:
        ira.form_8606.recover(-basis, model.year)
        member.income.add_memo(OTHER_UNTAXED_DISTRIBUTIONS, -basis)
