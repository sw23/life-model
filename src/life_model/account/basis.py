# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Basis: the money in a tax-advantaged account that was already taxed, and how much of it a withdrawal takes.

An account holds the rule its withdrawals follow as a part:

* :class:`ContributionsFirst`: contributions come out before any earnings (a Roth IRA, an HSA, a
  :class:`~life_model.account.registered.RegisteredAccount`).
* :class:`ProRata`: every withdrawal is part contributions and part earnings, in the balance's own proportions (a 529
  plan, the Roth and after-tax money of a 401(k)).

A :class:`Bucket` is a balance with its own :class:`ProRata` basis, for an account that keeps several.

After a loss the basis is more than the balance. Nothing that comes out is then earnings, each withdrawal takes as much of
the basis as it is, and what is left of it covers later growth. The loss itself is never recovered.
"""

from ..model import snap_money

__all__ = ["Bucket", "ContributionsFirst", "ProRata", "opening_basis"]


def opening_basis(balance: float, basis: float | None, name: str = "basis") -> float:
    """The basis of an account opened with ``balance``: ``basis``, or the whole balance when None (no earnings). It can be
    more than the balance, after a loss.

    Raises:
        ValueError: ``basis`` (called ``name`` in the message) is negative.
    """
    if basis is None:
        return float(balance)
    if not basis >= 0:
        raise ValueError(f"{name} {basis:,.2f} must not be negative")
    return float(basis)


class ContributionsFirst:
    """Contributions still in an account whose withdrawals take them before its earnings."""

    def __init__(self, amount: float):
        #: Contributions still in the account.
        self.amount = amount

    def contribute(self, amount: float) -> None:
        """Add a contribution of ``amount`` (negative: one that is taken back)."""
        self.amount = max(0.0, self.amount + amount)

    def withdraw(self, amount: float) -> float:
        """Take a withdrawal of ``amount``. Returns what the contributions did not cover."""
        covered = min(self.amount, amount)
        self.amount -= covered
        return amount - covered

    def earnings(self, balance: float) -> float:
        """The part of ``balance`` that is not contributions."""
        return max(0.0, balance - self.amount)


class ProRata:
    """Contributions still in a balance whose withdrawals take them in proportion. ``amount`` None: the basis is not
    tracked, and nothing counts as earnings."""

    def __init__(self, amount: float | None):
        #: Contributions still in the balance (None: not tracked).
        self.amount = amount

    def contribute(self, amount: float) -> None:
        """Add a contribution of ``amount`` (negative: one that is taken back)."""
        if self.amount is not None:
            self.amount = max(0.0, self.amount + amount)

    def earnings_share(self, balance: float) -> float:
        """The share of ``balance`` that is earnings (0 when the basis is not tracked, or after a loss)."""
        if self.amount is None or balance <= 0:
            return 0.0
        return max(0.0, 1 - self.amount / balance)

    def withdraw(self, amount: float, balance: float) -> float:
        """Take a withdrawal of ``amount`` out of ``balance`` (before it). Returns the earnings in it. The rest of it is
        basis (Form 1099-Q, box 3 is box 1 less box 2; IRC §72(e)(6) for a 401(k)): all of it after a loss. One of the whole
        balance ends the basis with it."""
        if amount <= 0 or balance <= 0:
            return 0.0
        earnings = amount * self.earnings_share(balance)
        if self.amount is not None:
            if self.amount > balance > amount:
                self.amount -= amount
            else:
                self.amount = max(0.0, self.amount * (1 - amount / balance))
        return earnings


class Bucket:
    """Money of one tax treatment inside an account that holds several: a balance and its basis."""

    def __init__(self, balance: float, basis: float | None):
        """``basis``: the contributions in ``balance`` (0: all of it is taxed when it comes out; None: not tracked)."""
        self.balance = balance
        self.basis = ProRata(basis)

    @property
    def earnings_share(self) -> float:
        """The share of the balance that is earnings."""
        return self.basis.earnings_share(self.balance)

    def add(self, amount: float, *, basis: bool = True) -> None:
        """Add ``amount``, as a contribution to the basis unless ``basis`` is False."""
        self.balance = snap_money(self.balance + amount)
        if basis:
            self.basis.contribute(amount)

    def take(self, amount: float) -> tuple[float, float]:
        """Take up to ``amount``. Returns what was taken and the earnings in it."""
        taken = min(self.balance, amount)
        if taken <= 0:
            return 0.0, 0.0
        earnings = self.basis.withdraw(taken, self.balance)
        self.balance -= taken
        return taken, earnings

    def grow(self, rate: float) -> float:
        """Grow by ``rate`` (a fraction). Returns the growth."""
        growth = self.balance * rate
        self.balance += growth
        return growth
