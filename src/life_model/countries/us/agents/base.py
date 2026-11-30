# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The bases of the U.S. tax-advantaged account classes.

:class:`TaxAdvantagedAccount` (the IRAs and the HSA) and :class:`RetirementAccount` (the 401(k)) are kinded
investments (:class:`~life_model.account.rules.KindedAccount`): their limits come from their kind's rules and whether
they can be drawn without a penalty (``is_useable``) from their kind's U.S. treatment. :class:`TaxTreatment` names
the U.S. treatment each class has (:data:`~life_model.countries.us.treatment.BY_TAX_TREATMENT`).
``life_model.base_classes`` re-exports all three under their legacy import path.
"""

from abc import ABC
from enum import Enum
from typing import TYPE_CHECKING, ClassVar, Optional

from ....account.rules import KindedAccount
from ....base_classes import Investment
from ....ledger import FlowKind

if TYPE_CHECKING:
    from ....jurisdiction import Jurisdiction
    from ....people.person import Person

__all__ = ["RetirementAccount", "TaxAdvantagedAccount", "TaxTreatment"]


class TaxTreatment(Enum):
    """How a tax-advantaged account's contributions and withdrawals are taxed: the U.S. classes' convenience, each
    value one of the U.S. treatments (``countries.us.treatment.BY_TAX_TREATMENT``)."""

    PRETAX = "pretax"  # Traditional 401k/IRA: deduct on contribute, ordinary income on withdraw.
    ROTH = "roth"  # Roth 401k/IRA: no deduction; qualified withdrawals tax/penalty-free.
    HSA = "hsa"  # HSA: deduct on contribute; tax-free for medical, taxed + penalty otherwise.


class TaxAdvantagedAccount(KindedAccount, Investment, ABC):
    """Base class for tax-advantaged accounts (IRAs, HSA).

    Adds a year-indexed contribution limit (its kind's ``rules.room``, an
    :class:`~life_model.account.rules.AnnualLimit`, unless overridden), year-to-date contribution tracking (reset at
    the year end, after the year's return is settled from it), contribution-vs-earnings basis tracking (for Roth
    withdrawal ordering and HSA/529 penalty math), a :class:`TaxTreatment` and an RMD participation flag. Whether it
    can be drawn without a penalty (``is_useable``) is the kind's treatment's.
    """

    # The contribution counter resets with the person's yearly resets (20): after the tax settlement (0)
    # reads it (the IRA phase-outs, the saver's credit) and after the year-end sweep (15), whatever the
    # construction order.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 20}

    #: How this account is taxed. Subclasses set this.
    tax_treatment: TaxTreatment = TaxTreatment.ROTH
    #: Whether the account participates in required minimum distributions.
    is_rmd_eligible: bool = False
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
        basis: float | None = None,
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
        # Cumulative contribution basis still in the account. Without ``basis`` (the statement's
        # contribution total) the opening balance is treated as basis rather than earnings;
        # growth accrues to earnings, not basis.
        if basis is not None and not 0 <= basis <= balance + 1e-9:
            raise ValueError(f"basis {basis:,.2f} must be between 0 and the balance {balance:,.2f}")
        self.contribution_basis = float(balance) if basis is None else float(basis)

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
        """
        if amount <= 0:
            return 0.0
        ledger = self.model.ledger
        if ledger.converts(from_account, self):
            actual = min(amount, ledger.source_amount_for(self.remaining_contribution_room(), from_account, self))
            if actual > 0:
                arrived = ledger.post_transfer(actual, from_account, self, FlowKind.CONTRIBUTION, agent=self.person)
                self.balance += arrived
                self.contributions_ytd += arrived
                self.contribution_basis += arrived
            return actual
        actual = min(amount, self.remaining_contribution_room())
        if actual > 0:
            self.balance += actual
            self.contributions_ytd += actual
            self.contribution_basis += actual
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
        """Portion of the balance that is investment earnings (balance minus basis)."""
        return max(0.0, self.balance - self.contribution_basis)

    def withdraw(self, amount: float) -> float:
        """Withdraw, drawing down contribution basis before earnings (Roth ordering)."""
        withdrawn = super().withdraw(amount)
        self.contribution_basis -= min(self.contribution_basis, withdrawn)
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
