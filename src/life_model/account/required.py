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
"""

from typing import TYPE_CHECKING, Any, Protocol

from ..model import Event, EventKind, snap_money

if TYPE_CHECKING:
    from ..people.person import Person

__all__ = ["MinimumPayer", "YearlyMinimum"]

#: What is still due below this is float residue, not a payment.
_DUST = 0.005


class MinimumPayer(Protocol):
    """What a :class:`YearlyMinimum` needs of its account."""

    person: "Person"
    model: Any
    rules: Any
    currency: str
    stat_required_min_distrib: float

    def pay_required_withdrawal(self, amount: float) -> float:
        """Withdraw up to ``amount`` as (part of) the year's required minimum, book its tax and move the money to the
        owner's bank. Returns the amount withdrawn, before any withholding."""
        ...


class YearlyMinimum:
    """The required minimum withdrawal of ``account`` this year, in the account's currency.

    The account calls :meth:`start_year` at the year start, :meth:`pay_month` each month and :meth:`close_year` at the
    year end, and :meth:`count` for a withdrawal that counts toward the minimum without being part of it.
    """

    def __init__(self, account: MinimumPayer):
        self.account = account
        #: The year's minimum (0 when none is due), for the months of the year simulated.
        self.amount = 0.0
        self._months = 12
        #: What has been paid of it.
        self.taken = 0.0
        #: The year's other withdrawals, where they count toward the minimum.
        self.other = 0.0
        #: Whether the rest was paid before its months (:meth:`pay_rest`).
        self.taken_early = False
        # What each person received this year, in the reporting currency (an account can change hands mid-year).
        self._received: dict[Person, float] = {}

    def start_year(self, balance: float, *, other: float = 0.0) -> None:
        """Figure the year's minimum from ``balance``, what the rule applies to at the start of the year. ``other`` is
        what was already withdrawn that counts toward it."""
        account = self.account
        required = account.rules.required_withdrawals
        model = account.model
        self._months = model.months_in_year(model.year)
        amount = 0.0 if required is None else required.amount(account.person, balance, model.year)
        self.amount = amount if self._months == 12 else amount * self._months / 12
        self.taken = 0.0
        self.other = other
        self.taken_early = False

    def reduce(self, amount: float) -> None:
        """Take ``amount`` off the year's minimum: it was met before the monthly payments were set."""
        self.amount = max(0.0, self.amount - amount)

    def count(self, amount: float) -> None:
        """Count another withdrawal of ``amount`` toward the year's minimum."""
        self.other += amount

    def remaining(self) -> float:
        """What the year's minimum still lacks (0 when none is due)."""
        return max(0.0, self.amount - self.taken - self.other) if self.amount > 0 else 0.0

    def pay_month(self) -> float:
        """Pay this month's twelfth. Once other withdrawals count toward the minimum, or the rest was paid early, a
        month pays at most what it still lacks. Returns the amount withdrawn."""
        if self.amount <= 0:
            return 0.0
        due = self.amount / self._months
        if self.other > 0 or self.taken_early:
            due = min(due, self.remaining())
            if due < _DUST:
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

    def _pay(self, amount: float) -> float:
        account = self.account
        person = account.person
        paid = account.pay_required_withdrawal(amount)
        if paid > 0:
            self.taken += paid
            account.stat_required_min_distrib = snap_money(account.stat_required_min_distrib + paid)
            self._received[person] = self._received.get(person, 0.0) + person.in_reporting(paid, account.currency)
        return paid

    def close_year(self) -> None:
        """Log one event for each person who received any of the year's minimum, with their total in the reporting
        currency (each payment at its month's rate)."""
        for person, amount in self._received.items():
            self.account.model.event_log.add(Event(EventKind.RMD, person=person, amount=amount, account=self.account))
        self._received = {}
