# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The minimum an account must pay out each year (:class:`YearlyMinimum`), the part of an account that keeps it.

How much is required is the kind's rule (``rules.required_withdrawals``, a
:class:`~life_model.account.rules.RequiredWithdrawals`), and how a payment is taxed and reaches the owner is the
account's (:meth:`MinimumPayer.pay_required_withdrawal`). The schedule is the same for every account: figured at the
year start, paid in monthly twelfths, with the year's total in one event for each person who received any. A run that
starts mid-year takes the twelfths of the months it simulates: the earlier ones are taken to have been paid.

Where the rule lets an owner take the total of several accounts from any of them (a U.S. owner's traditional IRAs), each
account still figures its own and pays its own twelfths, and what any of them pays beyond them counts for all.

An heir who does not go on with the account gets the rest of the year's minimum at once where the kind's country's
successor rule says that it is still due (:meth:`YearlyMinimum.settle_at_death`).
"""

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, Protocol

from ..model import Event, EventKind, snap_money

if TYPE_CHECKING:
    from ..people.person import Person

__all__ = ["MinimumPayer", "YearlyMinimum", "spouse_beneficiary"]

#: What is still due below this is float residue, not a payment.
_DUST = 0.005
#: Two amounts closer than this are the same.
_SAME = 1e-6


class MinimumPayer(Protocol):
    """What a :class:`YearlyMinimum` needs of its account."""

    person: "Person"
    model: Any
    rules: Any
    currency: str
    stat_required_min_distrib: float

    def minimum_base(self) -> float:
        """What the minimum applies to, now."""
        ...

    def withdrawn_so_far(self) -> float:
        """What the owner's income of the year has of withdrawals from the account."""
        ...

    def contributed_so_far(self) -> float:
        """What went into the account this year."""
        ...

    def pay_required_withdrawal(self, amount: float) -> float:
        """Withdraw up to ``amount`` as (part of) the year's required minimum, book its tax and move the money to the
        owner's bank. Returns the amount withdrawn, before any withholding."""
        ...


def spouse_beneficiary(account: Any) -> "Person | None":
    """The owner's spouse when ``account`` would pass whole to them, else None: a living spouse inherits an account
    unless it is designated to someone else who is alive."""
    spouse = account.person.spouse
    if spouse is None or spouse.is_deceased:
        return None
    designated = getattr(account, "beneficiary", None)
    return spouse if designated is None or designated is spouse or getattr(designated, "is_deceased", False) else None


class YearlyMinimum:
    """The required minimum withdrawal of ``account`` this year, in the account's currency.

    The account calls :meth:`start_year` at the year start, :meth:`pay_month` each month and :meth:`close_year` at the
    year end, and :meth:`count` for a withdrawal that counts toward the minimum without being part of it.

    ``combined_with`` gives the minimums whose total can be paid from any of their accounts, this one included. Those
    figured for another owner or in another currency are left out: an account that passes to a spouse during the year
    keeps the minimum of the owner who died apart from the spouse's own, and together with the owner's other accounts,
    whoever has them now.
    """

    def __init__(self, account: MinimumPayer, *, combined_with: "Callable[[], Iterable[YearlyMinimum]] | None" = None):
        self.account = account
        self._combined_with = combined_with
        #: Whom the year's minimum was figured for (None before the first year).
        self.owner: Person | None = None
        #: The balance it was figured from.
        self.balance = 0.0
        #: The year's minimum (0 when none is due), for the months of the year simulated.
        self.amount = 0.0
        self._months = 12
        # In a year under way, a month's payment; None: the month's part of the minimum.
        self._monthly: float | None = None
        # What :meth:`resume` was given.
        self._given: dict[str, Any] | None = None
        #: What has been paid of it.
        self.taken = 0.0
        #: The year's other withdrawals, where they count toward the minimum.
        self.other = 0.0
        #: Whether the rest was paid before its months (:meth:`pay_rest`).
        self.taken_early = False
        #: Whether the account passed to an heir who does not go on with it (:meth:`settle_at_death`).
        self.settled = False
        # What each person received this year, in the reporting currency (an account can change hands mid-year).
        self._received: dict[Person, float] = {}

    def start_year(self, balance: float, *, other: float = 0.0) -> None:
        """Figure the year's minimum from ``balance``, what the rule applies to at the start of the year. ``other`` is
        what was already withdrawn that counts toward it."""
        account = self.account
        required = account.rules.required_withdrawals
        model = account.model
        self.owner = account.person
        self.balance = balance
        self._given = None
        self._months = model.months_in_year(model.year)
        amount = 0.0
        if required is not None:
            amount = required.amount(account.person, balance, model.year, spouse=spouse_beneficiary(account))
        self.amount = amount if self._months == 12 else amount * self._months / 12
        self._monthly = None
        self.taken = 0.0
        self.other = other
        self.taken_early = self.settled = False

    #: The figures of :meth:`so_far` and :meth:`resume`.
    FIGURES = frozenset(
        {"opening_balance", "minimum_due", "minimum_paid", "minimum_met_by_others", "minimum_paid_early"}
    )

    def so_far(self) -> dict[str, Any]:
        """The year's minimum so far, as far as it does not follow (:meth:`resume`): the balance it is figured from and what was
        met of it. Empty when none is due."""
        balance = self.balance if self.amount > 0 else self._opening_balance()
        due = self._figure(balance)
        if max(self.amount, due) <= 0:
            return {}
        paid, other = self._split(self.amount)
        said: dict[str, Any] = {"opening_balance": balance}
        for name, amount, follows in (
            ("minimum_due", self.amount, due),
            ("minimum_paid", self.taken, paid),
            ("minimum_met_by_others", self.other, other),
        ):
            if abs(amount - follows) > _SAME:
                said[name] = amount
        return {**said, **({"minimum_paid_early": True} if self.taken_early else {})}

    def resume(self, **given: Any) -> None:
        """Go on with the minimum of a year under way: ``opening_balance``, what it is figured from (default: today's balance
        with what the year's withdrawals took and without its contributions), ``minimum_due`` for the year (default: the
        rule's; less what a gift straight from the account met), ``minimum_paid`` of it and ``minimum_met_by_others``, other
        withdrawals that count toward it (default: the owner's income from the account, as much as is due and the rest), and
        ``minimum_paid_early``: the rest was paid before its months (:meth:`pay_rest`).

        What is not given is figured when the household is complete (:meth:`complete`): the rule can go by a spouse."""
        self._given = given
        self.complete()

    def complete(self) -> None:
        """Figure what :meth:`resume` was not given of the minimum of a year under way."""
        given = self._given
        if given is None:
            return
        model = self.account.model
        self.owner = self.account.person
        self.balance = given.get("opening_balance", self._opening_balance())
        self.amount = given.get("minimum_due", self._figure(self.balance))
        paid, other = self._split(self.amount)
        self.taken = given.get("minimum_paid", paid)
        self.other = given.get("minimum_met_by_others", other)
        self.taken_early = given.get("minimum_paid_early", False)
        self._months = model.months_in_year()
        # What the months before the run did not pay is paid in those left.
        months_left = 13 - model.month
        self._monthly = max(self.amount / self._months, (self.amount - self.taken - self.other) / months_left)

    @property
    def due_as_given(self) -> bool:
        """Whether the minimum of a year under way was given, not figured by the rule."""
        return self._given is not None and "minimum_due" in self._given

    def _figure(self, balance: float) -> float:
        """The year's whole minimum, figured from ``balance``."""
        account = self.account
        required = account.rules.required_withdrawals
        if required is None:
            return 0.0
        return required.amount(account.person, balance, account.model.year, spouse=spouse_beneficiary(account))

    def _split(self, due: float) -> tuple[float, float]:
        """What the owner has withdrawn from the account this year, as their income has it: as much as the minimum ``due``,
        and the rest."""
        withdrawn = self.account.withdrawn_so_far()
        paid = min(due, withdrawn)
        return paid, withdrawn - paid if due > 0 else 0.0

    def _opening_balance(self) -> float:
        """What the account must have held at the start of the year: what the minimum applies to of it now, with what was
        withdrawn since and without what was contributed."""
        account = self.account
        return max(0.0, account.minimum_base() + account.withdrawn_so_far() - account.contributed_so_far())

    def reduce(self, amount: float) -> None:
        """Take ``amount`` off the year's minimum: it was met before the monthly payments were set. Any more than the
        minimum counts as another withdrawal."""
        self.other += max(0.0, amount - self.amount)
        self.amount = max(0.0, self.amount - amount)

    def count(self, amount: float) -> None:
        """Count another withdrawal of ``amount`` toward the year's minimum."""
        self.other += amount

    def _combined(self) -> "list[YearlyMinimum]":
        """The minimums whose total can be paid from any of their accounts (this one alone when they are not
        combined)."""
        if self._combined_with is None:
            return [self]
        currency = self.account.currency
        others = [
            m
            for m in self._combined_with()
            if m is not self and m.owner is self.owner and m.account.currency == currency
        ]
        return [self, *others]

    def total_remaining(self) -> float:
        """What the total of the combined minimums still lacks (this one's, when they are not combined)."""
        return max(0.0, sum(m.amount - m.taken - m.other for m in self._combined()))

    def remaining(self) -> float:
        """What the year's minimum still lacks (0 when none is due), at most what the combined total does."""
        if self.amount <= 0 or self.settled:
            return 0.0
        return min(max(0.0, self.amount - self.taken - self.other), self.total_remaining())

    def pay_month(self) -> float:
        """Pay this month's twelfth. Once other withdrawals count toward the minimum, a month pays at most what the
        (combined) minimum still lacks; once the rest was paid early, nothing. Returns the amount withdrawn."""
        if self.amount <= 0 or self.settled:
            return 0.0
        monthly = self.amount / self._months if self._monthly is None else self._monthly
        due = monthly
        if self.taken_early:
            due = min(due, self.remaining())
        elif any(m.other > 0 for m in self._combined()):
            due = min(due, self.total_remaining())
        if due < monthly and due < _DUST:
            return 0.0
        return self._pay(due)

    def pay_rest(self) -> float:
        """Pay now what the year's minimum still lacks, and no more twelfths this year (what a conversion must do
        first: a required withdrawal cannot be converted). Returns the amount withdrawn."""
        remaining = self.remaining()
        if remaining < _DUST:
            return 0.0
        self.taken_early = True
        return self._pay(remaining)

    def settle_at_death(self, heir: "Person", available: float, *, due: bool) -> float:
        """End the year's minimum of an account that passes to ``heir``, who does not go on with it: no more twelfths.
        Returns what the heir has to be paid of it now, at most ``available``, and records it as paid (the caller pays
        it).

        ``due`` says whether the owner's death leaves the rest of the year due. If so, what the combined minimums still
        lack falls on their accounts in proportion to the balances they were figured from, whichever of them the owner
        had drawn on (the U.S.: Treas. Reg. §1.408-8(e)(4)); an account settled before has had its part."""
        part = 0.0
        if due:
            balances = sum(m.balance for m in self._combined() if not m.settled)
            if balances > 0:
                part = min(available, self.total_remaining() * self.balance / balances)
        else:
            # Nobody owes the rest, so the owner's other accounts do not make up for it either.
            self.amount = min(self.amount, self.taken + self.other)
        self.settled = True
        if part < _DUST:
            return 0.0
        self._record(heir, part)
        return part

    def _pay(self, amount: float) -> float:
        paid = self.account.pay_required_withdrawal(amount)
        if paid > 0:
            self._record(self.account.person, paid)
        return paid

    def _record(self, person: "Person", paid: float) -> None:
        account = self.account
        self.taken += paid
        account.stat_required_min_distrib = snap_money(account.stat_required_min_distrib + paid)
        self._received[person] = self._received.get(person, 0.0) + person.in_reporting(paid, account.currency)

    def close_year(self) -> None:
        """Log one event for each person who received any of the year's minimum, with their total in the reporting
        currency (each payment at its month's rate)."""
        for person, amount in self._received.items():
            self.account.model.event_log.add(Event(EventKind.RMD, person=person, amount=amount, account=self.account))
        self._received = {}
