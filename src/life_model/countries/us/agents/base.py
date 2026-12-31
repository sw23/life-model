# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The bases of the U.S. tax-advantaged account classes.

:class:`TaxAdvantagedAccount` (the IRAs and the HSA) and :class:`RetirementAccount` (the 401(k)) are kinded
investments (:class:`~life_model.account.rules.KindedAccount`): their limits come from their kind's rules and whether
they can be drawn without a penalty (``is_useable``) from their kind's U.S. treatment.
``life_model.base_classes`` re-exports both under their legacy import path.
"""

from abc import ABC
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, ClassVar, Optional

from ....account.basis import ContributionsFirst
from ....account.rules import KindedAccount
from ....base_classes import Investment
from ....ledger import FlowKind
from ..accounts import US_IRA_LIMIT
from ..compensation import may_have_compensation

if TYPE_CHECKING:
    from ....jurisdiction import Jurisdiction
    from ....people.person import Person

__all__ = [
    "RetirementAccount",
    "TaxAdvantagedAccount",
    "contributions_by_month",
    "contributions_to_say",
    "distributed_so_far",
]


def distributed_so_far(account: Any) -> float:
    """What the owner's income of the year has of distributions from a plan or an IRA that count toward its required minimum
    (a conversion does not)."""
    entries = account.person.income.entries
    return sum(one.amount for one in entries if one.origin is account and one.source in _DISTRIBUTIONS)


#: The ``source`` of the distributions that count toward a required minimum.
_DISTRIBUTIONS = frozenset({"rmd", "ira", "401k"})


def contributions_by_month(model: Any, contributed: "float | Mapping[int, float]") -> dict[int, float]:
    """What was contributed in each month of a year under way before the run (0: at the start of the year): as given, or an
    amount spread evenly over the months."""
    if isinstance(contributed, Mapping):
        return dict(contributed)
    months = range(model.first_month_of_year, model.month)
    return {month: contributed / len(months) for month in months} if contributed else {}


def contributions_to_say(model: Any, total: float, by_month: Mapping[int, float]) -> "float | dict[int, float]":
    """The year's contributions for a household saved during the year: by month, or their ``total`` when they came evenly
    (or the months do not add up to it)."""
    months = {month: amount for month, amount in by_month.items() if amount}
    even = contributions_by_month(model, total)
    if abs(sum(months.values()) - total) > _SAME:
        return total
    if months.keys() == even.keys() and all(abs(amount - even[month]) <= _SAME for month, amount in months.items()):
        return total
    return months


#: Two amounts closer than this are the same.
_SAME = 1e-6


class TaxAdvantagedAccount(KindedAccount, Investment, ABC):
    """Base class for tax-advantaged accounts (IRAs, HSA).

    Adds a year-indexed contribution limit (its kind's ``rules.room``, an
    :class:`~life_model.account.rules.AnnualLimit`, unless overridden), year-to-date contribution tracking (reset at
    the year end, after the year's return is settled from it), and the contributions still in the account
    (:attr:`basis`), for a class whose withdrawals take them first. Whether it can be drawn without a penalty (``is_useable``) is the
    kind's treatment's.
    """

    # The contribution counter resets with the person's yearly resets (20): after the tax settlement (0)
    # reads it (the IRA phase-outs, the saver's credit) and after the year-end sweep (15), whatever the
    # construction order.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 20}

    #: Accounts of the same owner with the same non-None group share one annual contribution limit
    #: (e.g. "ira": Roth and Traditional IRAs share the single IRA limit).
    limit_group: ClassVar[str | None] = None

    def __init__(
        self,
        person: "Person",
        balance: float = 0,
        growth_rate: float | None = None,
        asset_class: str = "equity",
        *,
        beneficiary: Optional["Person"] = None,
        basis: ContributionsFirst | None = None,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        super().__init__(
            person,
            balance,
            growth_rate,
            asset_class,
            beneficiary=beneficiary,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        # Contributions made this year (reset at year end).
        self.contributions_ytd = 0.0
        #: An override of the kind's annual limit (``contribution_limit_annual``), or None.
        self._contribution_limit_override: float | None = None
        self._register_kind()
        #: Contributions still in the account, for a class whose withdrawals take them first (None otherwise).
        self.basis = basis

        #: What went in and out in the months before a run that goes on with its first year, by month: ``contributed``,
        #: ``earned`` and ``withdrawn`` (what a contribution returned at the year end earned is figured on them).
        self.moved_before: Mapping[str, Mapping[int, float]] = {}

    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {"contributed": "contributions_ytd"}

    def annual_contribution_limit(self) -> float:
        """The contribution limit for the owner this year (year- and age-indexed): the override, else the kind's
        limit (``rules.room.limit``)."""
        if self._contribution_limit_override is not None:
            return self._contribution_limit_override
        return self.rules.room.limit(self.person, self.model.year, self)

    def remaining_contribution_room(self) -> float:
        """Contribution room left this year (net of any contributions to sibling accounts that
        share the same limit, e.g. Roth + Traditional IRA)."""
        used = self.contributions_ytd + self.sibling_contributions_ytd()
        return max(0.0, self.annual_contribution_limit() - used)

    def shares_room_with(self, other) -> bool:
        """See :meth:`KindedAccount.shares_room_with`: by ``limit_group``."""
        return self is other or (self.limit_group is not None and super().shares_room_with(other))

    def planned_room(self, planned=()) -> float:
        """See :meth:`KindedAccount.planned_room`: nothing for an IRA whose owner cannot have compensation."""
        return super().planned_room(planned) if self._takes_household_money() else 0.0

    def _takes_household_money(self) -> bool:
        """Whether the account takes a contribution from a household account this year: an IRA only while its owner may have
        compensation (:func:`~life_model.countries.us.compensation.may_have_compensation`)."""
        return self.limit_group != US_IRA_LIMIT.limit_group or may_have_compensation(self.person)

    def sibling_contributions_ytd(self) -> float:
        """Contributions made this year to the owner's other accounts in the same ``limit_group``.

        Zero when the account's limit is not shared (``limit_group`` is None).
        """
        if self.limit_group is None:
            return 0.0
        return sum(
            account.contributions_ytd
            for account in self.person.all_tax_advantaged_accounts
            if account is not self and account.limit_group == self.limit_group
        )

    def contribute(
        self, amount: float, *, from_account=None, source: str = "contribution from outside the model"
    ) -> float:
        """Contribute up to the remaining annual limit. Returns the amount actually contributed.

        The money comes from ``from_account`` (a household account label or agent, already debited
        by the caller) when given; otherwise it is posted as new money from ``source``. ``amount`` and the return
        are in ``from_account``'s currency: from an account in another currency, the room is converted and the
        account is credited with what ``post_transfer`` delivers.

        An IRA takes nothing from a household account (a contribution plan, a sweep, a dated contribution) in a year in
        which its owner cannot have compensation (:func:`~life_model.countries.us.compensation.may_have_compensation`).
        """
        if amount <= 0:
            return 0.0
        if from_account is not None and not self._takes_household_money():
            return 0.0
        ledger = self.model.ledger
        if ledger.converts(from_account, self):
            actual = min(amount, ledger.source_amount_for(self.remaining_contribution_room(), from_account, self))
            if actual > 0:
                arrived = ledger.post_transfer(actual, from_account, self, FlowKind.CONTRIBUTION, agent=self.person)
                self.balance += arrived
                self.contributions_ytd += arrived
                self._add_basis(arrived)
            return actual
        actual = min(amount, self.remaining_contribution_room())
        if actual > 0:
            self.balance += actual
            self.contributions_ytd += actual
            self._add_basis(actual)
            self.model.ledger.post_transfer(
                actual,
                from_account,
                self,
                FlowKind.CONTRIBUTION,
                source=None if from_account is not None else source,
                agent=self.person,
            )
        return actual

    @property
    def earnings(self) -> float:
        """The part of the balance that is not contributions (all of it, for a class that does not take them first)."""
        return self.balance if self.basis is None else self.basis.earnings(self.balance)

    def _add_basis(self, amount: float) -> None:
        if self.basis is not None:
            self.basis.contribute(amount)

    def withdraw(self, amount: float) -> float:
        """Withdraw, taking contributions before earnings where the class does."""
        withdrawn = super().withdraw(amount)
        if self.basis is not None:
            self.basis.withdraw(withdrawn)
        return withdrawn

    def reset_annual_contributions(self):
        """Reset annual contribution tracking (called at year end)."""
        self.contributions_ytd = 0.0

    def on_year_end(self):
        """Track the year-end balance and reset the annual contribution counter (after the year's return
        was settled: see ``STEP_PRIORITY``)."""
        super().on_year_end()
        self.reset_annual_contributions()


class RetirementAccount(KindedAccount, Investment, ABC):
    """Abstract base class for retirement accounts (401k)."""

    STATS_OWNED = frozenset({"stat_useable_balance"})

    def __init__(
        self,
        person: "Person",
        balance: float = 0,
        growth_rate: float | None = None,
        asset_class: str = "equity",
        *,
        beneficiary: Optional["Person"] = None,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        super().__init__(
            person,
            balance,
            growth_rate,
            asset_class,
            beneficiary=beneficiary,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.stat_useable_balance = 0
        self._register_kind()

    def collect_stats(self):
        """Year-end useable balance (re-read every year, so it never goes stale)."""
        super().collect_stats()
        self.stat_useable_balance = self.balance if self.is_useable else 0
