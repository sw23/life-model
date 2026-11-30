# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Departure and arrival rules, and the basis records they write.

**Basis records.** A tax system that keeps its own basis of taxable accounts (``keeps_basis``) holds one of:

* :class:`LotBasis`: the engine's lots, with the system's own basis for the lots it has reset (the rest keep the
  engine's basis);
* :class:`PoolBasis`: one average-cost pool per account.

Both keep the system's basis in the system's own currency (an amount in another currency is converted at the
month it is recorded), are told of every purchase, sale, gift and step-up (:meth:`record`, from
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


class _BasisRecord:
    """What both records share: the system's currency and the year's gains that differ from the engine's."""

    def __init__(self, currency: str):
        #: The system's currency, which the record's basis is kept in.
        self.currency = currency
        #: ``(person id, year) -> [(month, amount), ...]``: the record's gain adjustments (LotBasis) or gains
        #: (PoolBasis), in the system's currency.
        self.gains: dict[tuple[int, int], list[tuple[int, float]]] = {}

    def gains_in(self, person: Any, year: int, months: "Iterable[int] | None" = None) -> float:
        """The year's recorded amounts for ``person`` (in ``months`` when given)."""
        allowed = None if months is None else set(months)
        return sum(
            amount
            for month, amount in self.gains.get((person.unique_id, year), ())
            if allowed is None or month in allowed
        )

    def _book(self, person: Any, month: YearMonth, amount: float) -> None:
        year, m = month
        self.gains.setdefault((person.unique_id, year), []).append((m, amount))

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
    rest. A sale's gain adjustment (the system's gain less the engine's, which the engine's income entries carry) is
    kept by seller and year."""

    def __init__(self, currency: str):
        super().__init__(currency)
        #: ``id(lot) -> [lot, basis]``, the basis in the system's currency.
        self.held: dict[int, list] = {}

    def reset(self, account: Any, month: YearMonth) -> None:
        """Reset each of ``account``'s lots to its value (at ``month``'s rate)."""
        for lot in account.lots:
            self.held[id(lot)] = [lot, _convert(account, lot.value, self.currency, month)]

    def cost(self, account: Any, month: "YearMonth | None" = None) -> float:
        """The account's basis: each held lot's own, each other lot's engine basis (at ``month``'s rate)."""
        total = 0.0
        for lot in account.lots:
            held = self.held.get(id(lot))
            total += held[1] if held is not None else _convert(account, lot.cost_basis, self.currency, month)
        return total

    def record(self, change: Any) -> None:
        """Move the held lots' basis along with a sale, a gift or a step-up of the engine's, and keep each sale's
        adjustment for the seller's return."""
        if not self.held:
            return
        account = change.account
        if change.kind == "stepped_up":
            for lot in account.lots:
                held = self.held.get(id(lot))
                if held is not None:
                    if change.fraction >= 1.0:
                        del self.held[id(lot)]
                    else:
                        value = _convert(account, lot.value, self.currency, change.month)
                        held[1] += (value - held[1]) * change.fraction
            return
        delta = 0.0
        for lot, take, value, basis in change.lots:
            held = self.held.get(id(lot))
            if held is None or value <= 0:
                continue
            ours = held[1] * take / value
            delta += _convert(account, basis * take / value, self.currency, change.month) - ours
            held[1] -= ours
            if take >= value - 1e-9:
                del self.held[id(lot)]
        if change.kind == "disposed" and delta:
            self._book(account.person, change.month, delta)


class PoolBasis(_BasisRecord):
    """A system's average-cost pool per account: a sale of ``x`` from an account worth ``V`` with pool cost ``C``
    uses ``C x / V``. A pool starts at the engine's basis when the account is first seen. Each sale's gain is kept
    by seller and year."""

    def __init__(self, currency: str):
        super().__init__(currency)
        #: ``id(account) -> [account, cost]``, the cost in the system's currency.
        self.pools: dict[int, list] = {}

    def _pool(self, account: Any, basis: float, month: "YearMonth | None") -> list:
        pool = self.pools.get(id(account))
        if pool is None:
            pool = self.pools[id(account)] = [account, _convert(account, basis, self.currency, month)]
        return pool

    def reset(self, account: Any, month: YearMonth) -> None:
        """Reset the account's pool to its value (at ``month``'s rate)."""
        self._pool(account, account.cost_basis, month)[1] = _convert(account, account.balance, self.currency, month)

    def cost(self, account: Any, month: "YearMonth | None" = None) -> float:
        """The account's pool cost (the engine's basis when first seen)."""
        return self._pool(account, account.cost_basis, month)[1]

    def record(self, change: Any) -> None:
        """Keep the account's pool through a purchase, a step-up, a sale or a gift."""
        account = change.account
        pool = self._pool(account, change.basis_before, change.month)
        if change.kind == "acquired":
            pool[1] += _convert(account, change.cost_basis, self.currency, change.month)
        elif change.kind == "stepped_up":
            value = _convert(account, change.value_before, self.currency, change.month)
            pool[1] += (value - pool[1]) * change.fraction
        elif change.value_before > 0:
            used = pool[1] * change.amount / change.value_before
            pool[1] -= used
            if change.kind == "disposed":
                self._book(
                    account.person, change.month, _convert(account, change.amount, self.currency, change.month) - used
                )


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
