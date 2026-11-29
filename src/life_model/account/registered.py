# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``RegisteredAccount``: the generic account of a country's registered kind (Plan 38-D1, Plan 35 D17).

A new country needs no account classes: an RRSP, a TFSA or an FHSA is a ``RegisteredAccount(owner,
kind=...)`` whose behavior comes from its :class:`~life_model.account.rules.AccountKind`'s rules:

* **Situs and currency.** The account belongs to its kind's country (a TFSA is Canadian wherever its owner
  lives), and holds one of the kind's currencies (the country's unless the rules list others).
* **Room.** A contribution is limited to the room the kind's room model leaves the owner this year, kept in the
  owner's profile for the kind's country and shared by every account in the room's group
  (:func:`~life_model.account.rules.room_state`). A withdrawal is reported to the room model (a TFSA withdrawal
  is restored the next January 1). An *explicit* contribution (an event, ``explicit=True``) may exceed the room
  or be made while ineligible: the excess is what :meth:`excess_contributions` reports, and the kind's
  ``ineligible_contribution`` rule applies to an ineligible one.
* **Eligibility.** A planned contribution while the rules say the owner is ineligible is refused (0.0).
* **Required withdrawals.** The year's minimum (``rules.required_withdrawals``) is figured at the year start as
  :attr:`rmd_for_year`; paying it out, and the income of every draw, come with the treatment-class waterfall
  (Plan 38.2) and the country packs (Plans 38.7 and 39).
* **Taxation** is the tax systems' (``TaxSystem.treatment``): a registered account books no income itself.

Growth is the :class:`~life_model.base_classes.Investment` growth in the account's currency.
"""

import math
from typing import TYPE_CHECKING, ClassVar, Optional

from ..base_classes import Investment
from ..ledger import FlowKind
from .rules import AccountKind, KindedAccount, RoomState, kind_for, room_state

if TYPE_CHECKING:
    from ..jurisdiction import Jurisdiction
    from ..people.person import Person

__all__ = ["RegisteredAccount"]


class RegisteredAccount(KindedAccount, Investment):
    """An account of a country's registered kind, assembled from its rules (see the module docstring)."""

    # The year-end close (room records, counter reset) runs after the tax settlement (0) and the year-end sweep
    # (15) read the year's contributions, and before the owner's income ledger is cleared (20).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 16}

    def __init__(
        self,
        owner: "Person",
        kind: "AccountKind | str",
        *,
        country: str | None = None,
        balance: float = 0.0,
        basis: float | None = None,
        growth_pct: float | None = None,
        asset_class: str = "equity",
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        opening_room: float | None = None,
        beneficiary: Optional["Person"] = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Create an account of ``kind``.

        Args:
            owner: The account holder.
            kind: An :class:`~life_model.account.rules.AccountKind`, or a kind code of ``country``.
            country: The kind's country, for a kind given by its code (default: the jurisdiction's country, else
                the owner's residence).
            balance: Opening balance (in the account's currency).
            basis: Contributions in ``balance`` (the whole balance when None).
            growth_pct: Annual return in percent; None follows the economy's return for ``asset_class`` in the
                account currency's market.
            asset_class: The asset class, optionally with a market (``"equity:US"``).
            allocation: Target allocation in percent by asset class, rebalanced yearly.
            expense_ratio_pct: Fund expense ratio (percent a year).
            opening_room: The owner's room this year under the kind's room model, when this account creates it (a
                statement's figure); None figures it from the rules. Ignored when the owner already has the room
                (another account of the same group).
            beneficiary: A designated beneficiary.
            jurisdiction: The account's situs: the kind's country (or a region of it); default the kind's country.
            currency: One of the kind's currencies; default the kind's country's currency.

        Raises:
            UnknownAccountKindError: ``kind`` is not a kind of its country.
            ValueError: the jurisdiction is another country than the kind's, the currency is not one the kind may
                hold, or ``basis`` is outside 0 to the balance.
        """
        kind = _resolve_kind(owner, kind, country, jurisdiction)
        situs_country = jurisdiction if isinstance(jurisdiction, str) else getattr(jurisdiction, "country", None)
        if situs_country is not None and situs_country != kind.country:
            raise ValueError(f"a {kind.code} account belongs to {kind.country}, not {situs_country}")
        allowed = kind.currencies()
        if currency is not None and currency not in allowed:
            raise ValueError(f"a {kind.code} account holds {', '.join(allowed)}, not {currency}")
        if basis is not None and not 0 <= basis <= balance + 1e-9:
            raise ValueError(f"basis {basis:,.2f} must be between 0 and the balance {balance:,.2f}")
        super().__init__(
            owner,
            balance,
            growth_pct,
            asset_class,
            beneficiary=beneficiary,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=kind.country if jurisdiction is None else jurisdiction,
            currency=allowed[0] if currency is None else currency,
        )
        self.kind = kind
        #: Contributions and withdrawals this year (reset at the year end).
        self.contributions_ytd = 0.0
        self.withdrawals_ytd = 0.0
        #: Contributions still in the account (withdrawals take basis first).
        self.contribution_basis = float(balance) if basis is None else float(basis)
        #: The year's required minimum withdrawal (figured at the year start; 0.0 without required withdrawals).
        self.rmd_for_year = 0.0
        if kind.rules.room is not None:
            room_state(owner, kind, self.model.year, opening_room)
        self.model.registries.registered_accounts.register(owner, self)
        self._register_kind()

    # --- room ---------------------------------------------------------------------------------------

    def room_state(self) -> RoomState | None:
        """The owner's room under the kind this year (None for a kind without a room model)."""
        if self.rules.room is None:
            return None
        return room_state(self.person, self.kind, self.model.year)

    def remaining_contribution_room(self) -> float:
        """The room the owner has left this year (shared with their other accounts of the room's group; infinite
        for a kind without a room model)."""
        state = self.room_state()
        if state is None:
            return math.inf
        return self.rules.room.remaining(state, self.person, self.model.year)  # type: ignore[union-attr]

    def annual_contribution_limit(self) -> float:
        """What this account can take this year in all: its contributions so far plus the room left (a
        ``ContributionPlan``'s ``"max"``)."""
        return self.contributions_ytd + self.remaining_contribution_room()

    def excess_contributions(self) -> float:
        """The owner's over-contribution under the kind this year (beyond the room and any allowance)."""
        state = self.room_state()
        if state is None:
            return 0.0
        return self.rules.room.excess(state, self.person, self.model.year)  # type: ignore[union-attr]

    def eligibility(self, year: int | None = None):
        """Whether the owner may contribute now (``rules.eligibility``)."""
        return self.rules.eligibility(self.person, self.model.year if year is None else year)

    # --- money in and out -----------------------------------------------------------------------------

    def contribute(
        self,
        amount: float,
        *,
        from_account=None,
        source: str = "contribution from outside the model",
        explicit: bool = False,
    ) -> float:
        """Contribute up to the room left (all of ``amount`` when ``explicit``). Returns the amount contributed.

        A planned contribution (``explicit=False``) while the owner is ineligible is refused. The money comes from
        ``from_account`` (a household account in the same currency, already debited by the caller) when given;
        otherwise it is posted as new money from ``source``.

        Raises:
            NotImplementedError: ``from_account`` holds another currency (converted contributions arrive with the
                currency-aware waterfall, Plan 38.2).
        """
        if amount <= 0:
            return 0.0
        source_currency = getattr(from_account, "currency", None)
        if source_currency is not None and source_currency != self.currency:
            raise NotImplementedError(
                f"contributing {source_currency} to a {self.currency} {self.kind.code} account arrives with Plan 38.2"
            )
        year = self.model.year
        eligible = self.eligibility(year)
        if not eligible and not explicit:
            return 0.0
        actual = amount if explicit else min(amount, self.remaining_contribution_room())
        if actual <= 0:
            return 0.0
        self.balance += actual
        self.contributions_ytd += actual
        self.contribution_basis += actual
        state = self.room_state()
        if state is not None:
            self.rules.room.record_contribution(state, actual)  # type: ignore[union-attr]
        self.model.ledger.post_transfer(
            actual,
            from_account,
            self,
            FlowKind.CONTRIBUTION,
            source=None if from_account is not None else source,
            agent=self.person,
        )
        rule = self.rules.ineligible_contribution
        if not eligible and rule is not None:
            rule(self, actual, year)
        return actual

    @property
    def earnings(self) -> float:
        """The balance beyond the contribution basis."""
        return max(0.0, self.balance - self.contribution_basis)

    def withdraw(self, amount: float) -> float:
        """Withdraw up to ``amount`` (basis first), reporting it to the room model. Returns the amount withdrawn;
        the caller moves and posts the cash. No income is booked (see the module docstring)."""
        withdrawn = super().withdraw(amount)
        if withdrawn <= 0:
            return withdrawn
        self.contribution_basis -= min(self.contribution_basis, withdrawn)
        self.withdrawals_ytd += withdrawn
        state = self.room_state()
        if state is not None:
            self.rules.room.record_withdrawal(state, withdrawn)  # type: ignore[union-attr]
        return withdrawn

    # --- the year ------------------------------------------------------------------------------------

    def on_year_start(self):
        """Figure the year's required minimum withdrawal from the balance at the start of the year."""
        required = self.rules.required_withdrawals
        self.rmd_for_year = 0.0 if required is None else required.amount(self.person, self.balance, self.model.year)

    def on_year_end(self):
        """Track the balance, rebalance, close the year's room and reset the year's counters."""
        super().on_year_end()
        state = self.room_state()
        if state is not None:
            self.rules.room.close_year(state, self.person, self.model.year)  # type: ignore[union-attr]
        self.contributions_ytd = 0.0
        self.withdrawals_ytd = 0.0

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Kind: {self.kind.name or self.kind.code} ({self.kind.country})</li>"
        desc += f"<li>Balance: {self.balance:,.2f} {self.currency}</li>"
        desc += f"<li>Contributions This Year: {self.contributions_ytd:,.2f}</li>"
        desc += "</ul>"
        return desc


def _resolve_kind(owner: "Person", kind: "AccountKind | str", country: str | None, jurisdiction) -> AccountKind:
    if isinstance(kind, AccountKind):
        if country is not None and country != kind.country:
            raise ValueError(f"account kind {kind.code} is {kind.country}'s, not {country}'s")
        return kind
    if country is None:
        if isinstance(jurisdiction, str):
            country = jurisdiction
        elif jurisdiction is not None:
            country = jurisdiction.country
        else:
            country = owner.residence.country
    return kind_for(country, kind)
