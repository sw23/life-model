# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Who owns what in a model: one registry per type of thing a person holds, keyed by the person.

:class:`ModelRegistries` is the table of them. A type of thing becomes one a person can hold by a line there: it is then
found by its name (``model.registries.jobs.get_items(person)``), counted among what the person holds and passed on with
their estate.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .account.bank import BankAccount
    from .account.brokerage import BrokerageAccount
    from .account.fixed_income import FixedIncomeHolding
    from .account.pension import Pension
    from .account.registered import RegisteredAccount
    from .account.rules import AccountKind
    from .charity.daf import DonorAdvisedFund
    from .charity.donation import Donation
    from .debt.bridge import DatedBridgeLine
    from .debt.car_loan import CarLoan
    from .debt.credit_card import RevolvingDebt
    from .debt.heloc import HomeEquityLine
    from .debt.student_loan import StudentLoan
    from .dependents.child import Child
    from .dependents.dependent import Dependent
    from .estate.trust import Trust
    from .healthcare.long_term_care import LongTermCare
    from .healthcare.medical_costs import MedicalCosts
    from .housing.apartment import Apartment
    from .housing.home import Home, Mortgage
    from .insurance.annuity import Annuity
    from .insurance.general_insurance import Insurance
    from .insurance.life_insurance import LifeInsurance
    from .people.person import Person
    from .work.job import Job

__all__ = ["KindRegistry", "ModelRegistries", "PersonRegistry"]


class PersonRegistry[T]:
    """The things of one type that people own, by owner (their ``unique_id``), in registration order."""

    def __init__(self):
        self._items: dict[str, list[T]] = {}

    @staticmethod
    def _key(owner: Person) -> str:
        return str(owner.unique_id)

    def register(self, owner: Person, item: T) -> None:
        """Register an item for an owner"""
        self._items.setdefault(self._key(owner), []).append(item)

    def unregister(self, owner: Person, item: T) -> bool:
        """Unregister an item for an owner. Returns True if item was found and removed"""
        key = self._key(owner)
        if key in self._items and item in self._items[key]:
            self._items[key].remove(item)
            if not self._items[key]:
                del self._items[key]
            return True
        return False

    def get_items(self, owner: Person) -> list[T]:
        """Get all items for an owner"""
        return self._items.get(self._key(owner), [])

    def clear(self, owner: Person) -> None:
        """Clear all items for an owner"""
        self._items.pop(self._key(owner), None)

    def get_all_items(self) -> list[T]:
        """Get all items across all owners"""
        return [item for items in self._items.values() for item in items]


class KindRegistry:
    """Every account of a kind, by ``(country, code)``, in construction order.

    Owner-agnostic: an account changes hands by its ``person`` (death, a designation), which :meth:`get_items` reads,
    so the estate transfer needs no bookkeeping here. It is not one of :meth:`ModelRegistries.iter_registries` (those
    are keyed by owner, and every account here is also in its type's registry).
    """

    def __init__(self):
        self._items: dict[tuple[str, str], list] = {}

    @staticmethod
    def _key(kind: AccountKind | tuple[str, str]) -> tuple[str, str]:
        return kind if isinstance(kind, tuple) else (kind.country, kind.code)

    def register(self, account) -> None:
        """Register ``account`` under its ``kind``."""
        self._items.setdefault(self._key(account.kind), []).append(account)

    def unregister(self, account) -> bool:
        """Remove ``account``; True when it was registered."""
        items = self._items.get(self._key(account.kind), [])
        if account in items:
            items.remove(account)
            return True
        return False

    def kinds(self) -> list[tuple[str, str]]:
        """The ``(country, code)`` of every kind with an account, in first-registration order."""
        return [key for key, items in self._items.items() if items]

    def get_items(self, kind: AccountKind | tuple[str, str], owner: Person | None = None) -> list:
        """The accounts of ``kind`` (an ``AccountKind`` or ``(country, code)``), of ``owner`` when given."""
        items = self._items.get(self._key(kind), [])
        if owner is None:
            return list(items)
        return [account for account in items if account.person is owner]

    def get_all_items(self, owner: Person | None = None) -> list:
        """Every registered account (of ``owner`` when given), kind by kind."""
        return [account for key in list(self._items) for account in self.get_items(key, owner)]


#: Field metadata of a registry whose items do not pass to the owner's heir with the rest of what they hold.
_NOT_IN_ESTATE = {"in_estate": False}


@dataclass(eq=False, repr=False)
class ModelRegistries:
    """Every registry of a model, in the order a person's things are listed (see the module docstring).

    A country pack's classes (the U.S. accounts, the 529, Medicare) are typed ``Any``: this module imports nothing from a
    pack.
    """

    bank_accounts: PersonRegistry[BankAccount] = field(default_factory=PersonRegistry)
    brokerage_accounts: PersonRegistry[BrokerageAccount] = field(default_factory=PersonRegistry)
    hsa_accounts: PersonRegistry[Any] = field(default_factory=PersonRegistry)
    roth_iras: PersonRegistry[Any] = field(default_factory=PersonRegistry)
    traditional_iras: PersonRegistry[Any] = field(default_factory=PersonRegistry)
    job_401k_accounts: PersonRegistry[Any] = field(default_factory=PersonRegistry)
    jobs: PersonRegistry[Job] = field(default_factory=PersonRegistry)
    homes: PersonRegistry[Home] = field(default_factory=PersonRegistry)
    apartments: PersonRegistry[Apartment] = field(default_factory=PersonRegistry)
    life_insurance_policies: PersonRegistry[LifeInsurance] = field(default_factory=PersonRegistry)
    #: Policies other than life insurance. At a death each passes or ends by what it covers
    #: (``Insurance.settle_owner_death``); one that ended stays the decedent's, for the return of the year.
    general_insurance_policies: PersonRegistry[Insurance] = field(
        default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE
    )
    annuities: PersonRegistry[Annuity] = field(default_factory=PersonRegistry)
    plan_529s: PersonRegistry[Any] = field(default_factory=PersonRegistry)
    #: Recurring gifts. They end with the giver or go on with a surviving spouse (``Donation.settle_donor_death``); what
    #: was given in the year of the death stays the decedent's, for the return of the year.
    donations: PersonRegistry[Donation] = field(default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE)
    #: Donor-advised funds, by who advises them. The money is the sponsoring charity's, so none is in an estate
    #: (``DonorAdvisedFund.settle_donor_death``); what was contributed in the year of the death stays the decedent's.
    donor_advised_funds: PersonRegistry[DonorAdvisedFund] = field(
        default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE
    )
    car_loans: PersonRegistry[CarLoan] = field(default_factory=PersonRegistry)
    credit_cards: PersonRegistry[RevolvingDebt] = field(default_factory=PersonRegistry)
    student_loans: PersonRegistry[StudentLoan] = field(default_factory=PersonRegistry)
    mortgages: PersonRegistry[Mortgage] = field(default_factory=PersonRegistry)
    home_equity_lines: PersonRegistry[HomeEquityLine | DatedBridgeLine] = field(default_factory=PersonRegistry)
    #: A person's medical costs, Medicare and long-term care end with them and stay theirs: the return of the year of a
    #: death deducts what they paid.
    medical_costs: PersonRegistry[MedicalCosts] = field(default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE)
    medicare: PersonRegistry[Any] = field(default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE)
    long_term_care: PersonRegistry[LongTermCare] = field(default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE)
    children: PersonRegistry[Child] = field(default_factory=PersonRegistry)
    #: Dependents other than children (a parent).
    qualifying_relatives: PersonRegistry[Dependent] = field(default_factory=PersonRegistry)
    pensions: PersonRegistry[Pension] = field(default_factory=PersonRegistry)
    #: Retirement accounts inherited from someone other than a spouse.
    inherited_pretax_accounts: PersonRegistry[Any] = field(default_factory=PersonRegistry)
    inherited_roth_accounts: PersonRegistry[Any] = field(default_factory=PersonRegistry)
    #: CDs, Treasuries, I bonds and bond funds.
    fixed_income: PersonRegistry[FixedIncomeHolding] = field(default_factory=PersonRegistry)
    #: The generic accounts of a country's registered kinds.
    registered_accounts: PersonRegistry[RegisteredAccount] = field(default_factory=PersonRegistry)
    #: Those that ended at their owner's death, paid to an heir: the owner's still, for the returns of the year.
    ended_registered_accounts: PersonRegistry[RegisteredAccount] = field(
        default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE
    )
    #: Trusts, by their grantor. They do not pass with the rest of an estate: a revocable trust pays out and an
    #: irrevocable one survives its grantor (``Person.die``).
    trusts: PersonRegistry[Trust] = field(default_factory=PersonRegistry, metadata=_NOT_IN_ESTATE)
    #: Every account of a kind (the U.S. tax-advantaged classes, 529s, inherited and registered accounts), by
    #: kind. It is not by owner, so not in :meth:`iter_registries`.
    accounts_by_kind: KindRegistry = field(default_factory=KindRegistry)

    def _by_owner(self, *, estate_only: bool = False) -> list[PersonRegistry]:
        return [
            registry
            for f in fields(self)
            if isinstance(registry := getattr(self, f.name), PersonRegistry)
            and not (estate_only and f.metadata.get("in_estate") is False)
        ]

    def clear_all(self, owner: Person) -> None:
        """Clear all registries for a specific owner"""
        for registry in self._by_owner():
            registry.clear(owner)

    def iter_registries(self) -> list[PersonRegistry]:
        """The registries of what passes with a person's estate, for owner-agnostic bulk operations."""
        return self._by_owner(estate_only=True)

    def held_by(self, owner: Person) -> list[list]:
        """The item lists ``owner`` holds, one per registry that holds any, in :meth:`iter_registries` order."""
        registries = self.__dict__.get("_registries")
        if registries is None:
            registries = self._registries = tuple(self.iter_registries())
        key = str(owner.unique_id)  # every registry here is a PersonRegistry
        found = []
        for registry in registries:
            items = registry._items.get(key)
            if items:
                found.append(items)
        return found

    def by_treatment_class(self, treatment_class: str, owner: Person | None = None, year: int | None = None) -> list:
        """The kinded accounts (of ``owner`` when given) whose treatment puts them in ``treatment_class`` (one of
        ``tax_system.TREATMENT_CLASSES``) in ``year`` (the model's year when None), kind by kind.

        Each account's classes come from every tax system taxing its owner, the most-taxed treatment winning
        (:func:`~life_model.account.classes.account_classes`). Bank, brokerage and fixed-income accounts
        have no kind, so they are not listed.
        """
        from .account.classes import account_classes
        from .tax_system import TREATMENT_CLASSES

        if treatment_class not in TREATMENT_CLASSES:
            raise ValueError(f"unknown treatment class {treatment_class!r} (known: {', '.join(TREATMENT_CLASSES)})")
        return [
            account
            for account in self.accounts_by_kind.get_all_items(owner)
            if treatment_class in account_classes(account, year)
        ]

    def transfer_owner(self, old_owner: Person, new_owner: Person) -> None:
        """Move every registered item from ``old_owner`` to ``new_owner``.

        Only the registry bookkeeping is updated here; callers are responsible for updating each
        item's own owner reference (``item.person`` / ``item.owner``).
        """
        for reg in self.iter_registries():
            for item in list(reg.get_items(old_owner)):
                reg.unregister(old_owner, item)
                reg.register(new_owner, item)
