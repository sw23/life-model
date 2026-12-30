# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The First Home Savings Account (feature ``fhsa``).

**The room** (:class:`FHSARoom`, one :class:`FHSAState` a person). A year's room is the annual limit and up to the
carry-forward maximum of last year's unused room, inside the lifetime limit. It starts when the person opens their
first FHSA: nothing accrues before. A contribution and a transfer from an RRSP use it, and a transfer above it is as
much an excess as a contribution. A taxable withdrawal takes back an excess of its year, whichever came first, and what
is left of it is added to the next year's room (it can go in again without using the lifetime limit); a qualifying
withdrawal and a transfer to an RRSP or a RRIF add nothing. An excess uses the next January's room first. What is put in
again in the place of a withdrawal can be more than the year's limit without being an excess: it is still to be deducted
under a later year's limit, and nothing of that limit carries forward until it is (s.146.6(1), "FHSA carryforward").

**The deduction** (:func:`fhsa_deduction`, line 20805). Contributions are deductible within the year's limit (the annual
limit and carry-forward, less transfers from an RRSP), and in any later year when not claimed. Those above the
limit wait for a later year's. An excess withdrawn as income waits too, though it is no excess any more: so the
carry-forward in the deduction limit can be less than the room's. A contribution made after the first qualifying withdrawal is never deductible, a transfer
from an RRSP never is, and the lifetime limit holds for both together. Everything deductible is claimed at once,
unless the ``fhsa_deduction`` election gives the year a maximum.

**The end** (:func:`last_year`). The accounts close by the end of the fifteenth year after the first was opened, of the
year the holder turns 71, or of the year after the first qualifying withdrawal, whichever is first. What is left is
taken to go to the holder's RRSP, or to a RRIF once they are too old for one, which uses no RRSP room and is no income
(:func:`close_ended`). An excess cannot go that way: it is income and a new RRSP contribution (:func:`closing_excess`), and
so no excess any more. One that the accounts do not hold stays, and the later years' limits take from it.

What the household had before the run is on the account's ``canada`` block (``opened``, ``contributed`` and so on),
read the first time the room is asked for after the account is built. Accounts that have closed leave it on the RRSP or
RRIF they became: what was not deducted still can be, and no other FHSA can be opened.
"""

import math
from dataclasses import dataclass, field
from typing import Any

from ...account.rules import Eligibility, RoomState, _Room, kind_for, room_state, track_excess
from .first_home import cannot_open, has_started, month_number, owned_homes, owned_recently
from .payroll import MONTHS

__all__ = [
    "FHSARoom",
    "FHSAState",
    "PassedExcess",
    "close_ended",
    "closing_excess",
    "count_passed",
    "fhsa_deduction",
    "fhsa_eligible",
    "fhsa_record",
    "fhsa_state",
    "last_year",
    "opening_refusal",
    "take_from_rrsp",
]


def _law(person: Any, year: int) -> Any:
    from .facts import year_law

    return year_law(person, year).accounts.fhsa


@dataclass(frozen=True)
class PassedExcess:
    """The excess in the TFSAs or FHSAs a person took over from a spouse who died in ``month`` (``(year, month)``): their own
    contribution at the start of the next month."""

    month: tuple[int, int]
    amount: float


def count_passed(room: Any, state: Any, person: Any) -> None:
    """Count the excess ``state`` has from a spouse who died, once the month of the death is over."""
    model, passed = person.model, state.passed
    if passed is None or state.year < passed.month[0] or (model.year, model.month) <= passed.month:
        return
    first = passed.month[1] + 1 if state.year == passed.month[0] else 1
    if first > MONTHS:
        return  # it counts from January, once the state is in that year
    state.passed = None
    state.contributed += passed.amount
    track_excess(room, state, person, state.year, first)


@dataclass
class FHSAState(RoomState):
    """A person's FHSA room and deductions (see the module docstring). ``available`` is the year's regular room and the
    room restored by taxable withdrawals, less an excess carried in."""

    #: When the first account was opened: year and month.
    opened: tuple[int, int] = (0, 1)
    #: Whether the account's ``canada`` block was read, and whether the statement gave the first year's room.
    history_read: bool = False
    given: bool = False
    #: The carry-forward in the year's deduction limit (the CRA's figure).
    carry_forward: float = 0.0
    #: The year's room for contributions before the lifetime limit and within it, the room earlier taxable withdrawals
    #: restored and the excess carried into the year.
    before_lifetime: float = 0.0
    regular: float = 0.0
    restored: float = 0.0
    over: float = 0.0
    #: Contributions above earlier years' limits that were no excess: they were put in where a withdrawal had restored room.
    refilled: float = 0.0
    #: What the lifetime limit counts, before this year: what was within each year's deduction limit.
    used: float = 0.0
    #: The year of the first qualifying withdrawal, and whether the withdrawal being made is one.
    first_qualifying: int | None = None
    qualifying: bool = False
    #: The RRSP a transfer is coming from, with its balance before it.
    source: tuple[Any, float] | None = None
    #: The year's deductible contributions and its transfers from an RRSP.
    fresh: float = 0.0
    transferred: float = 0.0
    #: Contributions, and transfers, above earlier years' limits.
    waiting: float = 0.0
    transfers_waiting: float = 0.0
    #: Contributions within earlier years' limits not deducted yet, and what was deducted and transferred in before this year.
    undeducted: float = 0.0
    deducted: float = 0.0
    transferred_before: float = 0.0
    #: The excess of a spouse who died that is to count in the room.
    passed: PassedExcess | None = None
    #: Why the account could not be opened (None: it could), once asked.
    refusal: str | None = field(default="", repr=False)


@dataclass(frozen=True)
class FHSARoom(_Room):
    """The FHSA participation room (see the module docstring)."""

    limit_group: str | None = "fhsa"
    withdrawals_reduce_excess: bool = True

    def new_room(self, state: RoomState, person: Any, year: int) -> float:
        return _law(person, year).annual_limit

    def open(self, person: Any, year: int, opening: float | None = None) -> FHSAState:
        room = _law(person, year).annual_limit
        available = room if opening is None else float(opening)
        state = FHSAState(year, available=available, accrued=room, opened=(year, person.model.month))
        state.given = opening is not None
        # An account opened in the run has none, unless earlier ones have closed.
        state.history_read = has_started(person.model) and history_block(person) is None
        state.regular = state.before_lifetime = max(0.0, available)
        state.over = state.waiting = max(0.0, -available)
        state.carry_forward = max(0.0, state.regular - room)
        state.excess_now = state.excess_carried = state.over
        return state

    def _read_history(self, state: FHSAState, person: Any) -> None:
        """Take what the accounts' ``canada`` block says of the years before the run."""
        block = history_block(person)
        if block is None:
            return
        law = _law(person, state.year)
        state.history_read = True
        state.opened = (block.opened, 1)
        state.refusal = None
        state.used = block.contributed
        state.undeducted = block.undeducted
        state.deducted = max(0.0, block.contributed - block.transferred_from_rrsp - block.undeducted)
        state.first_qualifying = block.first_qualifying_withdrawal
        state.restored = block.restored_room
        left = max(0.0, law.lifetime_limit - state.used)
        if not state.given:
            carried = block.carry_forward or 0.0
            excess = max(0.0, (block.above_limits or 0.0) - block.above_limits_withdrawn)
            state.available = min(law.annual_limit + carried, left) + state.restored - excess
        room = state.available - state.restored
        state.regular = state.before_lifetime = max(0.0, room)
        state.over = max(0.0, -room)
        derived = max(0.0, state.regular - law.annual_limit)
        state.carry_forward = derived if block.carry_forward is None else block.carry_forward
        above = state.over if block.above_limits is None else block.above_limits
        state.transfers_waiting = min(above, block.above_limits_transferred)
        state.transferred_before = block.transferred_from_rrsp + state.transfers_waiting
        state.waiting = above - state.transfers_waiting
        # The room given is already less the excess in ``above``: what it lacks of a year's room.
        lacking = min(above, max(0.0, min(law.annual_limit, left) - room))
        state.refilled = max(0.0, above - lacking - block.above_limits_withdrawn)
        state.excess_now = state.excess_carried = self.excess(state, person, state.year)

    def roll(self, state: RoomState, person: Any, year: int) -> None:
        assert isinstance(state, FHSAState)
        if not state.history_read:
            self._read_history(state, person)
            state.history_read = state.history_read or has_started(person.model)
        while state.year < year:
            self._next_year(state, person)
            count_passed(self, state, person)
        count_passed(self, state, person)

    def _next_year(self, state: FHSAState, person: Any) -> None:
        self._settle_deduction(state, person, _law(person, state.year))
        # The room the year used: the regular room first, then what taxable withdrawals restored.
        taken = state.contributed + state.over
        regular = min(taken, state.regular)
        again = min(taken - regular, state.restored)
        # A withdrawal takes back an excess of its own year, one made after it too, and is not restored for that part.
        taken_back = min(taken - regular - again, state.withdrawn)
        state.over = taken - regular - again - taken_back
        state.restored += state.withdrawn - taken_back - again
        # What carries forward is the room that neither the year's contributions nor those above earlier limits used.
        counted = taken + state.refilled
        unused = max(0.0, state.before_lifetime - counted)
        state.refilled = max(0.0, counted - state.before_lifetime - state.over)

        state.year += 1
        # The room goes on after the accounts closed, for an excess that is still there (s.207.01(1), "excess FHSA amount", D
        # has no end); nothing can be put in.
        law = _law(person, state.year)
        state.accrued = law.annual_limit
        state.before_lifetime = law.annual_limit + min(law.carry_forward_max, unused)
        state.regular = min(state.before_lifetime, max(0.0, law.lifetime_limit - state.used))
        state.available = state.regular + state.restored - state.over
        state.contributed = state.withdrawn = 0.0
        state.excess_by_month, state.excess_after = {}, {}
        state.excess_now = state.excess_carried = self.excess(state, person, state.year)

    def _settle_deduction(self, state: FHSAState, person: Any, law: Any) -> None:
        """Close the year's deduction: what was not claimed, and what was above the limit, wait, and what neither used of the
        limit carries forward."""
        within, limit = _year_limit(state, person, law)
        claimed = fhsa_deduction(state, person, state.year)
        contributions = state.fresh + state.waiting
        transfers = state.transferred + state.transfers_waiting
        state.used += within + min(transfers, limit)
        state.carry_forward = min(law.carry_forward_max, max(0.0, limit - contributions - transfers))
        state.undeducted += within - claimed
        state.waiting = contributions - within
        state.transfers_waiting = max(0.0, transfers - limit)
        state.transferred_before += state.transferred
        state.deducted += claimed
        state.fresh = state.transferred = 0.0

    def reaccrue(self, state: RoomState, person: Any, year: int) -> None:
        """The room does not depend on the residence: it belongs to an account that is open."""
        self.roll(state, person, year)

    def record_contribution(self, state: RoomState, amount: float) -> None:
        assert isinstance(state, FHSAState)
        state.contributed += amount
        state.lifetime += amount
        source, state.source = state.source, None
        if source is not None and math.isclose(source[1] - source[0].balance, amount, abs_tol=1 / 100):
            state.transferred += amount
        elif state.first_qualifying is None:
            state.fresh += amount

    def record_withdrawal(self, state: RoomState, amount: float) -> None:
        assert isinstance(state, FHSAState)
        if state.qualifying:
            return
        cured = min(amount, max(0.0, state.contributed - state.withdrawn - state.available))
        state.contributed -= cured
        state.withdrawn += amount - cured


def fhsa_accounts(person: Any) -> list:
    """``person``'s FHSAs."""
    accounts = person.model.registries.registered_accounts.get_items(person)
    return [one for one in accounts if one.kind.country == "CA" and one.kind.code == "fhsa"]


def history_block(person: Any) -> Any:
    """The ``canada`` block that says what ``person``'s FHSAs had before the run, or None."""
    from .. import item_block

    for account in person.model.registries.registered_accounts.get_items(person):
        block = item_block(account, "CA")
        if block is not None and block.opened is not None:
            return block
    return None


def fhsa_record(person: Any) -> FHSAState | None:
    """``person``'s FHSA record as it is, also of accounts that closed before the run; None for somebody who never had one."""
    state = person.profile("CA").rooms.get("fhsa")
    if state is None and history_block(person) is not None:
        state = room_state(person, kind_for("CA", "fhsa"), person.model.start_year)
    return state


def fhsa_state(person: Any, year: int) -> FHSAState | None:
    """``person``'s FHSA record in ``year``; None for somebody who never had an account."""
    state = fhsa_record(person)
    if state is None:
        return None
    if state.year <= year:
        FHSARoom().roll(state, person, year)
    return state if state.year == year else None


def last_year(state: FHSAState, person: Any, law: Any) -> int:
    """The year by whose end the person's FHSAs close."""
    ends = [state.opened[0] + law.maximum_participation_years, person.birth_year + law.closing_age]
    if state.first_qualifying is not None:
        ends.append(state.first_qualifying + law.closing_years_after_withdrawal)
    return min(ends)


# --------------------------------------------------------------------------------------------------
# The deduction
# --------------------------------------------------------------------------------------------------


def _year_limit(state: FHSAState, person: Any, law: Any) -> tuple[float, float]:
    """What the year adds to the deductible contributions, and its limit before transfers."""
    if state.year > last_year(state, person, law):
        return 0.0, 0.0
    limit = law.annual_limit + state.carry_forward
    left = max(0.0, limit - state.transferred - state.transfers_waiting)
    return min(state.fresh + state.waiting, left), limit


def fhsa_deduction(state: FHSAState, person: Any, year: int) -> float:
    """The FHSA deduction (line 20805) of ``state``'s ``year``, for the contributions made so far."""
    law = _law(person, year)
    within, _ = _year_limit(state, person, law)
    lifetime = law.lifetime_limit - state.deducted - state.transferred_before - state.transferred
    most = person.profile("CA").election("fhsa_deduction", year)
    claimed = max(0.0, min(state.undeducted + within, lifetime))
    return claimed if most is None else min(claimed, most)


# --------------------------------------------------------------------------------------------------
# Opening, transfers and the end
# --------------------------------------------------------------------------------------------------


def opening_refusal(person: Any, year: int, month: int) -> str | None:
    """Why ``person`` could not open an FHSA in ``year``-``month``, or None."""
    law = _law(person, year)
    age = (month_number(year, month) - month_number(person.birth_year, person.birth_month)) // 12
    owned = owned_recently(owned_homes(person), year, month, law, own_only=False, grace=False)
    resident = person.residence_at(year, month).country == "CA"
    return cannot_open(age, person.age_in(year), resident, owned, law)


def fhsa_eligible(person: Any, year: int) -> Eligibility:
    """Whether a planned contribution goes in: the person could open the account, its time is not over, and no
    qualifying withdrawal was made (a contribution after one is not deductible)."""
    state = fhsa_state(person, year)
    if state is None:
        reason = opening_refusal(person, year, person.model.month)
        return Eligibility(reason is None, reason)
    if state.refusal == "":
        state.refusal = opening_refusal(person, *state.opened)
    if state.refusal is not None:
        return Eligibility(False, f"cannot open an FHSA: {state.refusal}")
    if year > last_year(state, person, _law(person, year)):
        return Eligibility(False, "the FHSAs had to close")
    if state.first_qualifying is not None:
        return Eligibility(False, "a contribution after a qualifying withdrawal is not deductible")
    return Eligibility()


def take_from_rrsp(source: Any, target: Any, year: int) -> bool:
    """The condition of a transfer from an RRSP to an FHSA: the FHSAs are still open. (It also tells the room that what
    comes next is a transfer.)"""
    state = target.room_state()
    if year > last_year(state, target.person, _law(target.person, year)):
        return False
    state.source = (source, source.balance)
    return True


def closing_excess(person: Any, year: int) -> float:
    """The excess left in the FHSAs that close at the end of ``year``: it is income (line 12905) and an RRSP contribution of
    the year, because only the rest may go to an RRSP or a RRIF untaxed."""
    if person.is_deceased or person.model.month != MONTHS or year != person.model.year:
        return 0.0
    state = fhsa_state(person, year)
    if state is None or year != last_year(state, person, _law(person, year)):
        return 0.0
    held = sum(account.balance for account in fhsa_accounts(person))
    return min(held, FHSARoom().excess(state, person, year))


def close_ended(person: Any) -> None:
    """At the end of the FHSAs' last year, make what is left an RRSP, or a RRIF for an owner too old for an RRSP, and stop
    the contributions planned into it."""
    from .accounts import convert, rrsp_eligible

    year = person.model.year
    accounts = fhsa_accounts(person)
    if not accounts:
        return
    state = fhsa_state(person, year)
    if state is None or year < last_year(state, person, _law(person, year)):
        return
    excess = closing_excess(person, year)
    if excess:
        kind = kind_for("CA", "rrsp")
        kind.rules.room.record_contribution(room_state(person, kind, year), excess)  # type: ignore[union-attr]
        # As income it is no longer an excess (s.207.01(1), "excess FHSA amount", E and F).
        FHSARoom().record_withdrawal(state, excess)
    for account in accounts:
        for plan in [one for one in person.contribution_plans if one.account is account]:
            person.remove_contribution_plan(plan)
        # From next January an owner who reached the last age for an RRSP this year needs a RRIF.
        convert(account, "rrsp" if rrsp_eligible(person, year + 1) else "rrif")
