# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Registry item types, referenced only as string type arguments in the registry bases below
    # (ruff does not count those as uses; mypy needs them resolved). A country pack's classes (the U.S. accounts,
    # the 529, Medicare) are typed Any: this module imports nothing from a pack.
    from .account.bank import BankAccount  # noqa: F401
    from .account.brokerage import BrokerageAccount  # noqa: F401
    from .account.fixed_income import FixedIncomeHolding  # noqa: F401
    from .account.pension import Pension  # noqa: F401
    from .account.registered import RegisteredAccount  # noqa: F401
    from .account.rules import AccountKind
    from .charity.daf import DonorAdvisedFund  # noqa: F401
    from .charity.donation import Donation  # noqa: F401
    from .debt.car_loan import CarLoan  # noqa: F401
    from .debt.credit_card import RevolvingDebt  # noqa: F401
    from .debt.heloc import HomeEquityLine  # noqa: F401
    from .debt.student_loan import StudentLoan  # noqa: F401
    from .dependents.child import Child  # noqa: F401
    from .dependents.dependent import Dependent  # noqa: F401
    from .estate.trust import Trust  # noqa: F401
    from .healthcare.long_term_care import LongTermCare  # noqa: F401
    from .healthcare.medical_costs import MedicalCosts  # noqa: F401
    from .housing.apartment import Apartment  # noqa: F401
    from .housing.home import Home, Mortgage  # noqa: F401
    from .insurance.annuity import Annuity  # noqa: F401
    from .insurance.general_insurance import Insurance  # noqa: F401
    from .insurance.life_insurance import LifeInsurance  # noqa: F401
    from .people.person import Person
    from .work.job import Job  # noqa: F401


class Registry[T](ABC):
    """Abstract base class for registries that manage relationships between entities"""

    def __init__(self):
        self._items: dict[str, list[T]] = {}

    @abstractmethod
    def _get_key(self, owner: "Person") -> str:
        """Get the unique key for an owner"""

    def register(self, owner: "Person", item: T) -> None:
        """Register an item for an owner"""
        key = self._get_key(owner)
        if key not in self._items:
            self._items[key] = []
        self._items[key].append(item)

    def unregister(self, owner: "Person", item: T) -> bool:
        """Unregister an item for an owner. Returns True if item was found and removed"""
        key = self._get_key(owner)
        if key in self._items and item in self._items[key]:
            self._items[key].remove(item)
            if not self._items[key]:
                del self._items[key]
            return True
        return False

    def get_items(self, owner: "Person") -> list[T]:
        """Get all items for an owner"""
        key = self._get_key(owner)
        return self._items.get(key, [])

    def clear(self, owner: "Person") -> None:
        """Clear all items for an owner"""
        key = self._get_key(owner)
        if key in self._items:
            del self._items[key]

    def get_all_items(self) -> list[T]:
        """Get all items across all owners"""
        all_items = []
        for items in self._items.values():
            all_items.extend(items)
        return all_items


class PersonRegistry[T](Registry[T]):
    """Registry that uses Person's unique_id as the key"""

    def _get_key(self, owner: "Person") -> str:
        return str(owner.unique_id)


class BankAccountRegistry(PersonRegistry["BankAccount"]):
    """Registry for managing BankAccount relationships"""


class BrokerageAccountRegistry(PersonRegistry["BrokerageAccount"]):
    """Registry for managing BrokerageAccount relationships"""


class HSARegistry(PersonRegistry[Any]):
    """Registry for managing Health Savings Account relationships"""


class RothIRARegistry(PersonRegistry[Any]):
    """Registry for managing Roth IRA relationships"""


class TraditionalIRARegistry(PersonRegistry[Any]):
    """Registry for managing Traditional IRA relationships"""


class Job401kRegistry(PersonRegistry[Any]):
    """Registry for managing 401k account relationships"""


class JobRegistry(PersonRegistry["Job"]):
    """Registry for managing Job relationships"""


class HomeRegistry(PersonRegistry["Home"]):
    """Registry for managing Home relationships"""


class ApartmentRegistry(PersonRegistry["Apartment"]):
    """Registry for managing Apartment relationships"""


class LifeInsuranceRegistry(PersonRegistry["LifeInsurance"]):
    """Registry for managing LifeInsurance policy relationships"""


class GeneralInsuranceRegistry(PersonRegistry["Insurance"]):
    """Registry for managing general Insurance policy relationships"""


class AnnuityRegistry(PersonRegistry["Annuity"]):
    """Registry for managing Annuity relationships"""


class Plan529Registry(PersonRegistry[Any]):
    """Registry for managing 529 Plan relationships"""


class DonationRegistry(PersonRegistry["Donation"]):
    """Registry for managing Donation relationships"""


class DonorAdvisedFundRegistry(PersonRegistry["DonorAdvisedFund"]):
    """Registry for managing DonorAdvisedFund relationships"""


class CarLoanRegistry(PersonRegistry["CarLoan"]):
    """Registry for managing CarLoan relationships"""


class CreditCardRegistry(PersonRegistry["RevolvingDebt"]):
    """Registry for managing credit-card / revolving-debt relationships"""


class StudentLoanRegistry(PersonRegistry["StudentLoan"]):
    """Registry for managing StudentLoan relationships"""


class MortgageRegistry(PersonRegistry["Mortgage"]):
    """Registry for managing Mortgage relationships"""


class HomeEquityLineRegistry(PersonRegistry["HomeEquityLine"]):
    """Registry for home equity lines of credit"""


class MedicalCostsRegistry(PersonRegistry["MedicalCosts"]):
    """Registry for managing per-person MedicalCosts agents"""


class MedicareRegistry(PersonRegistry[Any]):
    """Registry for managing per-person Medicare agents"""


class LongTermCareRegistry(PersonRegistry["LongTermCare"]):
    """Registry for managing per-person LongTermCare agents"""


class ChildRegistry(PersonRegistry["Child"]):
    """Registry for managing Child (dependent) relationships"""


class QualifyingRelativeRegistry(PersonRegistry["Dependent"]):
    """Registry for qualifying relatives (dependents other than children, e.g. a parent)"""


class PensionRegistry(PersonRegistry["Pension"]):
    """Registry for managing Pension (defined-benefit) relationships"""


class FixedIncomeRegistry(PersonRegistry["FixedIncomeHolding"]):
    """Registry for managing fixed-income holdings (CDs, Treasuries, I bonds, bond funds)"""


class TrustRegistry(PersonRegistry["Trust"]):
    """Registry for managing Trust relationships (keyed by the grantor)"""


class RegisteredAccountRegistry(PersonRegistry["RegisteredAccount"]):
    """Registry for generic accounts of a country's registered kind (``RegisteredAccount``)"""


class KindRegistry:
    """Every account of a kind, by ``(country, code)``, in construction order.

    Owner-agnostic: an account changes hands by its ``person`` (death, a designation), which :meth:`get_items` reads,
    so the estate transfer needs no bookkeeping here. It is not one of :meth:`ModelRegistries.iter_registries` (those
    are keyed by owner, and every account here is also in its type's registry).
    """

    def __init__(self):
        self._items: dict[tuple[str, str], list] = {}

    @staticmethod
    def _key(kind: "AccountKind | tuple[str, str]") -> tuple[str, str]:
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

    def get_items(self, kind: "AccountKind | tuple[str, str]", owner: "Person | None" = None) -> list:
        """The accounts of ``kind`` (an ``AccountKind`` or ``(country, code)``), of ``owner`` when given."""
        items = self._items.get(self._key(kind), [])
        if owner is None:
            return list(items)
        return [account for account in items if account.person is owner]

    def get_all_items(self, owner: "Person | None" = None) -> list:
        """Every registered account (of ``owner`` when given), kind by kind."""
        return [account for key in list(self._items) for account in self.get_items(key, owner)]


class ModelRegistries:
    """Container for all registries in a model"""

    def __init__(self):
        self.bank_accounts = BankAccountRegistry()
        self.brokerage_accounts = BrokerageAccountRegistry()
        self.hsa_accounts = HSARegistry()
        self.roth_iras = RothIRARegistry()
        self.traditional_iras = TraditionalIRARegistry()
        self.job_401k_accounts = Job401kRegistry()
        self.jobs = JobRegistry()
        self.homes = HomeRegistry()
        self.apartments = ApartmentRegistry()
        self.life_insurance_policies = LifeInsuranceRegistry()
        self.general_insurance_policies = GeneralInsuranceRegistry()
        self.annuities = AnnuityRegistry()
        self.plan_529s = Plan529Registry()
        self.donations = DonationRegistry()
        self.donor_advised_funds = DonorAdvisedFundRegistry()
        self.car_loans = CarLoanRegistry()
        self.credit_cards = CreditCardRegistry()
        self.student_loans = StudentLoanRegistry()
        self.mortgages = MortgageRegistry()
        self.home_equity_lines = HomeEquityLineRegistry()
        self.medical_costs = MedicalCostsRegistry()
        self.medicare = MedicareRegistry()
        self.long_term_care = LongTermCareRegistry()
        self.children = ChildRegistry()
        self.qualifying_relatives = QualifyingRelativeRegistry()
        self.pensions = PensionRegistry()
        self.fixed_income = FixedIncomeRegistry()
        self.registered_accounts = RegisteredAccountRegistry()
        #: Every account of a kind (the U.S. tax-advantaged classes, 529s, inherited pre-tax and registered accounts),
        #: by kind. Owner-agnostic, so not in :meth:`iter_registries`.
        self.accounts_by_kind = KindRegistry()
        # Trusts are keyed by their grantor. They are deliberately kept out of iter_registries so
        # the generic estate reassignment does not move them; death handling for trusts is explicit
        # (revocable trusts pay out, irrevocable trusts survive) — see Person.die.
        self.trusts = TrustRegistry()

    def clear_all(self, owner: "Person") -> None:
        """Clear all registries for a specific owner"""
        self.bank_accounts.clear(owner)
        self.brokerage_accounts.clear(owner)
        self.hsa_accounts.clear(owner)
        self.roth_iras.clear(owner)
        self.traditional_iras.clear(owner)
        self.job_401k_accounts.clear(owner)
        self.jobs.clear(owner)
        self.homes.clear(owner)
        self.apartments.clear(owner)
        self.life_insurance_policies.clear(owner)
        self.general_insurance_policies.clear(owner)
        self.annuities.clear(owner)
        self.plan_529s.clear(owner)
        self.donations.clear(owner)
        self.donor_advised_funds.clear(owner)
        self.car_loans.clear(owner)
        self.credit_cards.clear(owner)
        self.student_loans.clear(owner)
        self.mortgages.clear(owner)
        self.home_equity_lines.clear(owner)
        self.medical_costs.clear(owner)
        self.medicare.clear(owner)
        self.long_term_care.clear(owner)
        self.children.clear(owner)
        self.qualifying_relatives.clear(owner)
        self.pensions.clear(owner)
        self.fixed_income.clear(owner)
        self.registered_accounts.clear(owner)
        self.trusts.clear(owner)

    def iter_registries(self) -> list[Registry]:
        """All registries in the container, for owner-agnostic bulk operations."""
        return [
            self.bank_accounts,
            self.brokerage_accounts,
            self.hsa_accounts,
            self.roth_iras,
            self.traditional_iras,
            self.job_401k_accounts,
            self.jobs,
            self.homes,
            self.apartments,
            self.life_insurance_policies,
            self.general_insurance_policies,
            self.annuities,
            self.plan_529s,
            self.donations,
            self.donor_advised_funds,
            self.car_loans,
            self.credit_cards,
            self.student_loans,
            self.mortgages,
            self.home_equity_lines,
            self.medical_costs,
            self.medicare,
            self.long_term_care,
            self.children,
            self.qualifying_relatives,
            self.pensions,
            self.fixed_income,
            self.registered_accounts,
        ]

    def held_by(self, owner: "Person") -> list[list]:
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

    def by_treatment_class(self, treatment_class: str, owner: "Person | None" = None, year: int | None = None) -> list:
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

    def transfer_owner(self, old_owner: "Person", new_owner: "Person") -> None:
        """Move every registered item from ``old_owner`` to ``new_owner``.

        Only the registry bookkeeping is updated here; callers are responsible for updating each
        item's own owner reference (``item.person`` / ``item.owner``).
        """
        for reg in self.iter_registries():
            for item in list(reg.get_items(old_owner)):
                reg.unregister(old_owner, item)
                reg.register(new_owner, item)
