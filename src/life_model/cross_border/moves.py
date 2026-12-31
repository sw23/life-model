# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Departure and arrival rules, and the basis records they write.

**Basis records.** A tax system that keeps its own basis of taxable accounts (``keeps_basis``) holds one of these per
model (in ``model.country_state(cc)`` or a person's profile, never on the shared system object):

* :class:`LotBasis`: the engine's lots, with the system's own basis for the lots it has reset (the rest keep the
  engine's basis);
* :class:`PoolBasis`: one average-cost pool per account.

Both keep the system's basis in the system's own currency: a lot's cost in another currency is converted at the rate
of the month it was acquired (the run's first month for a lot acquired before the run), and a value or a purchase at
the month it is recorded, so a gain includes the currency's move. Both are told of every purchase, sale, gift and
step-up (:meth:`record`, from
:meth:`~life_model.tax_system.TaxSystem.record_basis`), keep the year's gains that differ from the engine's, and
answer :meth:`gain` for a :class:`~life_model.tax_system.Disposition` (the system's
:meth:`~life_model.tax_system.TaxSystem.capital_gain`). The engine's own lots never change.

**The rules.** :class:`DeemedDisposition` (run in ``on_emigrate`` or ``on_death``) treats each account in its scope,
not exempt, as sold at its market value: the system's gain over its own basis (``capital_gain``) is returned for its
return, and the basis is reset to the value. :class:`BasisReset` (run in ``on_immigrate``) resets the system's basis
of each account in its scope to its market value, so a later sale's gain is the gain since arrival. Exemptions are
predicates ``(account, person, month) -> bool``; :func:`short_term_resident` reads the residence timeline and
:func:`situated_in` the account's situs.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from ..tax_system import Disposition, Gain

__all__ = [
    "BasisReset",
    "DeemedDisposition",
    "LotBasis",
    "PoolBasis",
    "brokerage_accounts",
    "short_term_resident",
    "situated_in",
]

YearMonth = tuple[int, int]
Predicate = Callable[[Any, Any, YearMonth], bool]


def brokerage_accounts(person: Any) -> list:
    """The person's taxable brokerage accounts: the default holdings of a rule."""
    return list(person.brokerage_accounts)


def _every(account: Any, person: Any) -> bool:
    return True


def _convert(account: Any, amount: float, currency: str, month: "YearMonth | None") -> float:
    if account.currency == currency:
        return amount
    return account.model.fx.convert(amount, account.currency, currency, when=None if month is None else tuple(month))


def _acquired(account: Any, lot: Any) -> YearMonth:
    """The month whose rate the cost of ``lot`` is read at: the one it was acquired in, or got its value for its cost in
    (``TaxLot.valued``), or the run's first month for one from before it."""
    model = account.model
    return max(lot.valued or (lot.acquired_year, lot.acquired_month), (model.start_year, model.start_month))


def lot_cost(account: Any, lot: Any, currency: str) -> float:
    """The engine's basis of ``lot`` of ``account`` in ``currency``, at the rate of the month it is a value of."""
    return _cost(account, lot, lot.cost_basis, currency)


def _cost(account: Any, lot: Any, basis: float, currency: str) -> float:
    """``basis`` of ``lot`` (in the account's currency) in ``currency``, at the rate of the lot's acquisition month."""
    if account.currency == currency:
        return basis
    return _convert(account, basis, currency, _acquired(account, lot))


class _BasisRecord:
    """What both records share: the system's currency and the year's gains that differ from the engine's."""

    def __init__(self, currency: str):
        #: The system's currency, which the record's basis is kept in.
        self.currency = currency
        #: ``(person id, year) -> [(month, amount, source country), ...]``: the record's gain adjustments (LotBasis)
        #: or gains (PoolBasis), in the system's currency, each with the country the account is situated in (None:
        #: no situs).
        self.gains: dict[tuple[int, int], list[tuple[int, float, str | None]]] = {}

    def gains_in(self, person: Any, year: int, months: "Iterable[int] | None" = None) -> float:
        """The year's recorded amounts for ``person`` (in ``months`` when given)."""
        return sum(self.gains_by_source(person, year, months).values())

    def gains_by_source(
        self, person: Any, year: int, months: "Iterable[int] | None" = None
    ) -> "dict[str | None, float]":
        """The year's recorded amounts for ``person`` (in ``months`` when given) by the country each account is
        situated in."""
        allowed = None if months is None else set(months)
        found: dict[str | None, float] = {}
        for month, amount, source in self.gains.get((person.unique_id, year), ()):
            if allowed is None or month in allowed:
                found[source] = found.get(source, 0.0) + amount
        return found

    def _book(self, account: Any, month: YearMonth, amount: float, owners: "Iterable | None" = None) -> None:
        """Keep ``amount`` of ``account`` for the returns of its owners, each their share (``owners``: ``(person, share)``
        pairs; the account's own ``income_owners`` when None, half each for a couple's joint account)."""
        year, m = month
        place = getattr(account, "jurisdiction", None)
        source = None if place is None else place.country
        for person, share in account.income_owners() if owners is None else owners:
            self._gains_of(person).setdefault((person.unique_id, year), []).append((m, amount * share, source))

    def _gains_of(self, person: Any) -> "dict[tuple[int, int], list[tuple[int, float, str | None]]]":
        """The :attr:`gains` that ``person``'s return reads: this record's, or another's for a system that keeps one for
        each person."""
        return self.gains

    def gain(self, disposition: Disposition, person: Any) -> Gain:
        """The system's gain on ``disposition`` of an account it records: the proceeds at the disposal month's rate
        less the account's basis in this record."""
        account = disposition.holding
        proceeds = _convert(account, disposition.proceeds, self.currency, disposition.disposed)
        return Gain(proceeds - self.cost(account, disposition.disposed), "capital_gain", self.currency)

    def cost(self, account: Any, month: "YearMonth | None" = None) -> float:  # pragma: no cover - overridden
        raise NotImplementedError


class LotBasis(_BasisRecord):
    """A system's basis on the engine's lots: its own basis for the lots it reset (``held``), the engine's for the
    rest (at the rate of each lot's acquisition month, for an account in another currency). A sale's gain adjustment
    (the system's gain less the engine's, which the engine's income entries carry at the sale month's rate) is kept by
    owner and year, half each for a joint account."""

    def __init__(self, currency: str):
        super().__init__(currency)
        #: ``id(lot) -> [lot, basis]``, the basis in the system's currency.
        self.held: dict[int, list] = {}

    def reset(self, account: Any, month: YearMonth) -> None:
        """Reset each of ``account``'s lots to its value (at ``month``'s rate)."""
        for lot in account.lots:
            self.held[id(lot)] = [lot, _convert(account, lot.value, self.currency, month)]

    def cost(self, account: Any, month: "YearMonth | None" = None) -> float:
        """The account's basis: each held lot's own, each other lot's engine basis (at the rate of its acquisition
        month)."""
        total = 0.0
        for lot in account.lots:
            held = self.held.get(id(lot))
            total += held[1] if held is not None else _cost(account, lot, lot.cost_basis, self.currency)
        return total

    def record(self, change: Any) -> None:
        """Move the held lots' basis along with a sale, a gift or a step-up of the engine's, and keep each sale's
        adjustment for the seller's return. In an account in another currency every lot differs from the engine's
        (its cost is at its acquisition month's rate), so a sale books an adjustment and a step-up holds the lot."""
        account = change.account
        foreign = account.currency != self.currency
        if not self.held and not foreign:
            return
        if change.kind == "stepped_up":
            for lot in account.lots:
                held = self.held.get(id(lot))
                if held is None and not foreign:
                    continue
                if change.fraction >= 1.0 and not foreign:
                    del self.held[id(lot)]
                    continue
                ours = held[1] if held is not None else _cost(account, lot, lot.cost_basis, self.currency)
                value = _convert(account, lot.value, self.currency, change.month)
                self.held[id(lot)] = [lot, ours + (value - ours) * change.fraction]
            return
        delta = 0.0
        for lot, take, value, basis in change.lots:
            held = self.held.get(id(lot))
            if (held is None and not foreign) or value <= 0:
                continue
            ours = (
                held[1] * take / value if held is not None else _cost(account, lot, basis * take / value, self.currency)
            )
            delta += _convert(account, basis * take / value, self.currency, change.month) - ours
            if held is not None:
                held[1] -= ours
                if take >= value - 1e-9:
                    del self.held[id(lot)]
        if change.kind == "disposed" and delta:
            self._book(account, change.month, delta)


class PoolBasis(_BasisRecord):
    """A system's average-cost pool per account: a sale of ``x`` from an account worth ``V`` with pool cost ``C``
    uses ``C x / V``. A pool starts at the engine's basis of the account's lots when the account is first seen, each
    lot's at the rate of its acquisition month. Each sale's gain is kept by owner and year, half each for a joint account
    (whose pool is with the one it is titled to).

    With ``by_security``, an account that names its ``security`` shares one pool with the owner's other accounts of
    the same security (identical property pooled across accounts): ``V`` is the value of all of them, in one currency, and a pool
    has the engine's basis of each from when it is first seen. An account without a security is its own
    pool."""

    def __init__(self, currency: str, *, by_security: bool = False):
        super().__init__(currency)
        #: Whether accounts of one owner and one security share a pool.
        self.by_security = by_security
        #: pool key -> ``[account, cost]``, the cost in the system's currency (the key is ``id(account)``, or
        #: ``(owner id, security)`` for a pooled security; the account is the first one seen).
        self.pools: dict[Any, list] = {}
        #: key of a shared pool -> ``id(account) -> account``: the accounts whose cost is in it.
        self._counted: dict[Any, dict[int, Any]] = {}

    def _members(self, account: Any) -> list:
        """The accounts sharing ``account``'s pool (itself alone unless pooled by security)."""
        security = getattr(account, "security", None) if self.by_security else None
        if security is None:
            return [account]
        return [other for other in account.person.brokerage_accounts if getattr(other, "security", None) == security]

    def _key(self, account: Any) -> Any:
        security = getattr(account, "security", None) if self.by_security else None
        return id(account) if security is None else (account.person.unique_id, security)

    def _pool(self, account: Any, basis: float, month: "YearMonth | None") -> list:
        """``account``'s pool. The cost of an account that shares one joins it when the account is first seen, which can be
        after the pool was started (an account opened later)."""
        key = self._key(account)
        pool = self.pools.get(key)
        if key == id(account):
            if pool is None:
                pool = self.pools[key] = [account, self._seed(account, basis, month)]
            return pool
        if pool is None:
            pool = self.pools[key] = [account, 0.0]
        counted = self._counted.setdefault(key, {})
        for member in self._members(account):
            if id(member) not in counted:
                counted[id(member)] = member
                pool[1] += self._seed(member, member.cost_basis, month)
        return pool

    def _value(self, account: Any, value: float, month: "YearMonth | None" = None) -> float:
        """The value a sale from ``account`` is a fraction of, in its currency: ``value`` (the account's, before the
        change) plus the other accounts sharing its pool (at ``month``'s rate)."""
        others = [member for member in self._members(account) if member is not account]
        return value + sum(_convert(other, other.balance, account.currency, month) for other in others)

    def _seed(self, account: Any, basis: float, month: "YearMonth | None") -> float:
        """The account's engine basis in the system's currency: its lots' at the rate of each one's acquisition month
        (``basis`` at ``month``'s rate for an account without lots)."""
        lots = getattr(account, "lots", None)
        if lots is None:
            return _convert(account, basis, self.currency, month)
        if account.currency == self.currency:
            return sum(lot.cost_basis for lot in lots)
        by_month: dict[YearMonth, float] = {}
        for lot in lots:
            when = _acquired(account, lot)
            by_month[when] = by_month.get(when, 0.0) + lot.cost_basis
        return sum(_convert(account, amount, self.currency, when) for when, amount in by_month.items())

    def reset(self, account: Any, month: YearMonth) -> None:
        """Reset the account's cost to its value (at ``month``'s rate): its pool's, or its share of a shared pool."""
        pool = self._pool(account, account.cost_basis, month)
        value = _convert(account, account.balance, self.currency, month)
        if len(self._members(account)) == 1:
            pool[1] = value
        else:
            pool[1] += value - self.cost(account, month)

    def cost(self, account: Any, month: "YearMonth | None" = None) -> float:
        """The account's share of its pool's cost (the engine's basis when first seen): all of it for an account with
        its own pool, else the part its value is of the pool's."""
        cost = self._pool(account, account.cost_basis, month)[1]
        total = self._value(account, account.balance, month)
        return cost if total <= 0 or total == account.balance else cost * account.balance / total

    def prospective_gain(self, account: Any, amount: float) -> float:
        """The gain a sale of ``amount`` from ``account`` would have now, in the system's currency (the answer to
        :meth:`~life_model.tax_system.TaxSystem.prospective_gain`)."""
        now = (account.model.year, account.model.month)
        used = self.cost(account, now) * amount / account.balance
        return _convert(account, amount, self.currency, now) - used

    def record(self, change: Any) -> float | None:
        """Keep the account's pool through a purchase, a step-up, a sale or a gift. Returns the gain on a sale (None for
        anything else), in the system's currency."""
        account = change.account
        pool = self._pool(account, change.basis_before, change.month)
        if change.kind == "acquired":
            pool[1] += _convert(account, change.cost_basis, self.currency, change.month)
        elif change.kind == "stepped_up":
            value = _convert(account, change.value_before, self.currency, change.month)
            share = self.cost(account, change.month)
            pool[1] += (value - share) * change.fraction
        elif change.value_before > 0:
            used = pool[1] * change.amount / self._value(account, change.value_before, change.month)
            pool[1] -= used
            if change.kind == "disposed":
                gain = _convert(account, change.amount, self.currency, change.month) - used
                self._book(account, change.month, gain)
                return gain
        return None


def situated_in(country: str) -> Predicate:
    """An exemption for an account situated in ``country`` (its ``jurisdiction``)."""

    def exempt(account: Any, person: Any, month: YearMonth) -> bool:
        place = getattr(account, "jurisdiction", None)
        return place is not None and place.country == country

    return exempt


def short_term_resident(country: str, *, months: int = 60, within_years: int = 10) -> Predicate:
    """An exemption for a person who lived in ``country`` at most ``months`` months in the ``within_years`` years
    before ``month`` (from the residence timeline; months before the run count as its first residence)."""

    def exempt(account: Any, person: Any, month: YearMonth) -> bool:
        year, m = month
        lived = 0
        for back in range(1, within_years * 12 + 1):
            index = year * 12 + (m - 1) - back
            if person.residence_at(index // 12, index % 12 + 1).country == country:
                lived += 1
                if lived > months:
                    return False
        return True

    return exempt


@dataclass(frozen=True)
class DeemedDisposition:
    """Each account in ``scope`` (``(account, person) -> bool``, from ``holdings(person)``) and not exempt is deemed
    sold at its market value (``at="market"``) in the month (see the module docstring)."""

    scope: Callable[[Any, Any], bool] = _every
    at: str = "market"
    exemptions: tuple[Predicate, ...] = ()
    holdings: Callable[[Any], list] = brokerage_accounts

    def __post_init__(self) -> None:
        if self.at != "market":
            raise ValueError(f"DeemedDisposition.at: only 'market' is modeled, got {self.at!r}")
        object.__setattr__(self, "exemptions", tuple(self.exemptions))

    def apply(self, system: Any, person: Any, month: YearMonth, record: Any) -> "list[tuple[Any, Gain]]":
        """Deem ``person``'s accounts sold in ``month`` under ``system`` (its ``capital_gain``) and reset ``record``'s
        basis of each to its value; ``[(account, gain), ...]`` for the system's return."""
        month = tuple(month)
        found = []
        for account in self.holdings(person):
            if not self.scope(account, person) or any(rule(account, person, month) for rule in self.exemptions):
                continue
            place = getattr(account, "jurisdiction", None)
            disposition = Disposition(
                "brokerage_account",
                proceeds=account.balance,
                cost_basis=account.cost_basis,
                currency=account.currency,
                disposed=month,
                source_country=None if place is None else place.country,
                holding=account,
            )
            gain = system.capital_gain(disposition, person)
            if gain is not None:
                found.append((account, gain))
            record.reset(account, month)
        return found


@dataclass(frozen=True)
class BasisReset:
    """Reset the system's basis of each account in ``scope`` to its market value (``to="market"``), on arrival."""

    scope: Callable[[Any, Any], bool] = _every
    to: str = "market"
    holdings: Callable[[Any], list] = brokerage_accounts

    def __post_init__(self) -> None:
        if self.to != "market":
            raise ValueError(f"BasisReset.to: only 'market' is modeled, got {self.to!r}")

    def apply(self, person: Any, month: YearMonth, record: Any) -> list:
        """Reset ``record``'s basis of ``person``'s accounts in scope in ``month``; the accounts reset."""
        month = tuple(month)
        done = []
        for account in self.holdings(person):
            if self.scope(account, person):
                record.reset(account, month)
                done.append(account)
        return done
