# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``RegisteredAccount``: the generic account of a country's registered kind.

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
* **Withdrawals** (:meth:`pay_out`): the household waterfall draws the account in the classes its treatments give
  it (:meth:`~life_model.account.rules.KindedAccount.classes`), and the year's required minimum
  (``rules.required_withdrawals``, figured at the year start as :attr:`rmd_for_year`) is paid in monthly twelfths.
  Each withdrawal books its income by the kind's own country's treatment (:meth:`distribute`: the basis and the
  earnings, each exempt, ordinary income or a capital gain, sourced in the kind's country) and pays the tax that
  country's system withholds from it (``TaxSystem.withdrawal_withholding``) before the rest reaches the owner's bank.
* **Conversions.** At the end of the year the owner reaches a conversion's age (``rules.conversions``), the account
  becomes the conversion's kind (an RRSP becoming a RRIF), with an ``account_converted`` event; the new kind's rules
  apply from the next year.
* **Taxation** is the tax systems' (``TaxSystem.treatment``): the income booked is what each system taxes by its
  own rules.

Growth is the :class:`~life_model.base_classes.Investment` growth in the account's currency.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Optional

from ..base_classes import Investment
from ..ledger import FlowKind
from ..parts import PartAttribute
from .basis import ContributionsFirst, opening_basis
from .required import YearlyMinimum
from .rules import AccountKind, KindedAccount, RoomState, kind_for, room_state, track_excess

if TYPE_CHECKING:
    from ..jurisdiction import Jurisdiction
    from ..people.person import Person

__all__ = ["Distribution", "RegisteredAccount"]

#: How a withdrawal's income entries describe it: the year's required minimum is a periodic payment, any other a
#: lump sum.
_PERIODIC = MappingProxyType({"payment": "periodic"})
_LUMP_SUM = MappingProxyType({"payment": "lump_sum"})


@dataclass(frozen=True)
class Distribution:
    """One withdrawal from a registered account this year, in the account's currency: the month, the amount, the
    part of it that came out of contributions (``basis``; the rest is earnings), whether it was the year's
    required minimum, and the account's kind when it was made (``kind``, an
    :class:`~life_model.account.rules.AccountKind`; None: the account's kind). A system that taxes the kind
    differently from the kind's own country books its income from these
    (:func:`~life_model.cross_border.withdrawal_entries`)."""

    month: int
    amount: float
    basis: float
    required: bool = False
    kind: Any = None

    @property
    def earnings(self) -> float:
        """The part of the withdrawal beyond its contributions."""
        return self.amount - self.basis


class RegisteredAccount(KindedAccount, Investment):
    """An account of a country's registered kind, assembled from its rules (see the module docstring)."""

    # The month's required minimum is paid before the month's bills, like a traditional IRA's (-10). The year-end
    # close (room records, conversions, counter reset) runs after the tax settlement (0) and the year-end sweep (15)
    # read the year's contributions, and before the owner's income ledger is cleared (20).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -10, "on_year_end": 16}
    STATS_OWNED = frozenset({"stat_required_min_distrib"})

    #: The year's required minimum withdrawal.
    rmd_for_year = PartAttribute("minimum", "amount")
    #: Contributions still in the account.
    contribution_basis = PartAttribute("basis", "amount")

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
                hold, or ``basis`` is negative.
        """
        kind = _resolve_kind(owner, kind, country, jurisdiction)
        situs_country = jurisdiction if isinstance(jurisdiction, str) else getattr(jurisdiction, "country", None)
        if situs_country is not None and situs_country != kind.country:
            raise ValueError(f"a {kind.code} account belongs to {kind.country}, not {situs_country}")
        allowed = kind.currencies()
        if currency is not None and currency not in allowed:
            raise ValueError(f"a {kind.code} account holds {', '.join(allowed)}, not {currency}")
        contributions = ContributionsFirst(opening_basis(balance, basis))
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
        #: The year's direct transfers in less transfers out (:meth:`transfer_to`; reset at the year end).
        self.transferred_ytd = 0.0
        #: Contributions by someone other than the owner, ``{person: {year: amount}}`` (kept for good: a kind's
        #: attribution rule reads them).
        self.contributions_by: dict = {}
        #: The balance the year's growth is measured from: the balance at the start of the year, or the opening
        #: balance for an account opened during it (in the account's currency).
        self.balance_at_year_start = float(balance)
        #: The year's withdrawals with their contribution and earnings parts (reset at the year end).
        self.distributions: list[Distribution] = []
        #: Contributions still in the account (withdrawals take them first).
        self.basis = contributions
        #: The year's required minimum withdrawal (none without required withdrawals); every other withdrawal counts
        #: toward it.
        self.minimum = YearlyMinimum(self)
        #: The required minimum paid this year, in the account's currency (the model frame's RMDs column).
        self.stat_required_min_distrib = 0.0
        if kind.rules.room is not None:
            room_state(owner, kind, self.model.year, opening_room)
        self.model.registries.registered_accounts.register(owner, self)
        self._register_kind()

    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {
        "opening_balance": "balance_at_year_start",
        "contributed": "contributions_ytd",
        "withdrawn": "withdrawals_ytd",
        "transferred": "transferred_ytd",
    }

    def year_so_far(self) -> dict:
        """The year's opening balance, contributions, withdrawals and required minimum. (The room is the owner's:
        :meth:`RoomState.so_far <life_model.account.rules.RoomState.so_far>`.) In a model of several countries, each
        withdrawal besides, for a system that taxes the kind by another treatment (:attr:`distributions`)."""
        minimum, figures = self.minimum.so_far(), super().year_so_far()
        if not minimum and not self.model.multi_country:
            figures.pop("opening_balance", None)  # (another country can tax the growth of the year by it)
        figures = {**minimum, **figures}
        if self.model.multi_country and self.distributions:
            figures["withdrawals"] = [
                {"month": one.month, "amount": one.amount, "contributions": one.basis, "required": one.required or None}
                for one in self.distributions
            ]
        return figures

    def resume_year(self, figures) -> None:
        own = {name: value for name, value in figures.items() if name in self.YEAR_FIGURES}
        made = figures.get("withdrawals", ())
        super().resume_year({"opening_balance": self.balance, **own})
        self.minimum.resume(**{name: value for name, value in figures.items() if name in self.minimum.FIGURES})
        self.distributions = [
            Distribution(one.month, one.amount, one.contributions or 0.0, bool(one.required), self.kind) for one in made
        ]
        room = {name: value for name, value in figures.items() if name in RoomState.FIGURES}
        state = self.room_state() if room else None
        if state is not None:
            state.resume(**room)
            state.excess_now = self.excess_contributions()

    def withdrawn_so_far(self) -> float:
        return self.withdrawals_ytd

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

    def planned_room(self, planned=()) -> float:
        """See :meth:`KindedAccount.planned_room`: nothing while the owner may not contribute (:meth:`eligibility`)."""
        return super().planned_room(planned) if self.eligibility() else 0.0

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
        contributor: "Person | None" = None,
    ) -> float:
        """Contribute up to the room left (all of ``amount`` when ``explicit``). Returns the amount contributed.

        A planned contribution (``explicit=False``) while the owner is ineligible is refused. The money comes from
        ``from_account`` (a household account, already debited by the caller) when given; otherwise it is posted as
        new money from ``source``. ``amount`` and the return are in ``from_account``'s currency: from an account in
        another currency, the room is converted and the account is credited with what ``post_transfer`` delivers.
        ``contributor`` (default the owner) is whose room is charged, under the kind's room key; someone other than
        the owner needs the kind's ``contributors`` rule to allow it. Each contribution is kept by contributor and
        year (:attr:`contributions_by`).

        Raises:
            ValueError: the kind does not let ``contributor`` contribute.
        """
        if amount <= 0:
            return 0.0
        year = self.model.year
        payer = self.person if contributor is None else contributor
        if payer is not self.person:
            rule = self.rules.contributors
            allowed = rule(self, payer, year) if rule is not None else None
            if not allowed:
                reason = "only the owner may contribute" if allowed is None else allowed.reason
                raise ValueError(f"{payer.name} cannot contribute to this {self.kind.code} account: {reason}")
        eligible = self.eligibility(year)
        if not eligible and not explicit:
            return 0.0
        ledger = self.model.ledger
        converts = from_account is not None and ledger.converts(from_account, self)
        left = self.remaining_contribution_room() if payer is self.person else self._room_left(payer, year)
        if explicit:
            actual = amount
        elif converts:
            actual = min(amount, ledger.source_amount_for(left, from_account, self))
        else:
            actual = min(amount, left)
        if actual <= 0:
            return 0.0
        arrived = ledger.post_transfer(
            actual,
            from_account,
            self,
            FlowKind.CONTRIBUTION,
            source=None if from_account is not None else source,
            agent=self.person,
        )
        credited = arrived if converts else actual
        self.balance += credited
        self.contributions_ytd += credited
        self.basis.contribute(credited)
        if payer is not self.person:
            by_year = self.contributions_by.setdefault(payer, {})
            by_year[year] = by_year.get(year, 0.0) + credited
        state = self.room_state() if payer is self.person else self._payer_room(payer, year)
        if state is not None:
            self.rules.room.record_contribution(state, credited)  # type: ignore[union-attr]
            track_excess(self.rules.room, state, payer, year, self.model.month)
        rule = self.rules.ineligible_contribution
        if not eligible and rule is not None:
            rule(self, credited, year)
        return actual

    def _payer_room(self, payer: "Person", year: int) -> RoomState | None:
        """``payer``'s room under the kind's room key (None for a kind without a room model)."""
        return None if self.rules.room is None else room_state(payer, self.kind, year)

    def _room_left(self, payer: "Person", year: int) -> float:
        state = self._payer_room(payer, year)
        if state is None:
            return math.inf
        return self.rules.room.remaining_for_another(state, payer, year)  # type: ignore[union-attr]

    @property
    def earnings(self) -> float:
        """The balance beyond the contribution basis."""
        return self.basis.earnings(self.balance)

    def withdraw(self, amount: float) -> float:
        """Withdraw up to ``amount`` (basis first), reporting it to the room model. Returns the amount withdrawn;
        the caller moves and posts the cash. No income is booked (:meth:`distribute` books it)."""
        withdrawn = super().withdraw(amount)
        if withdrawn <= 0:
            return withdrawn
        self.basis.withdraw(withdrawn)
        self.withdrawals_ytd += withdrawn
        state = self.room_state()
        if state is not None:
            self.rules.room.record_withdrawal(state, withdrawn)  # type: ignore[union-attr]
            track_excess(self.rules.room, state, self.person, self.model.year, self.model.month)
        return withdrawn

    def distribute(self, amount: float, *, required: bool = False) -> float:
        """Withdraw up to ``amount`` and book its income on the owner's ledger by the kind's own country's treatment
        (``withdrawal``: the basis part, then the earnings, each ``ORDINARY`` as a pre-tax distribution,
        ``CAPITAL_GAIN`` as a long-term gain, ``EXEMPT`` not at all), sourced in the account's country with the kind's
        code as the entry's source and described as a periodic payment (``required``, the year's minimum) or a lump
        sum (``IncomeEntry.attributes``). A kind its country has no view of books nothing. Each withdrawal is also
        kept with its contribution and earnings parts (:attr:`distributions`), for the systems that tax the kind by
        another treatment. Returns the amount withdrawn; the caller moves and posts the cash."""
        basis = self.contribution_basis
        withdrawn = self.withdraw(amount)
        if withdrawn <= 0:
            return withdrawn
        from_basis = min(basis, withdrawn)
        self.distributions.append(Distribution(self.model.month, withdrawn, from_basis, required, self.kind))
        if not required:
            self.minimum.count(withdrawn)
        treatment = self.treatment()
        if treatment is None:
            return withdrawn
        from ..tax.income import IncomeType
        from ..tax_system import CAPITAL_GAIN, ORDINARY

        parts = (
            (treatment.withdrawal.basis, from_basis),
            (treatment.withdrawal.earnings_tax(self.person, self.model.year), withdrawn - from_basis),
        )
        booked: dict[str, float] = {}
        for tax, part in parts:
            if part > 0 and tax in (ORDINARY, CAPITAL_GAIN):
                booked[tax] = booked.get(tax, 0.0) + part
        types = {ORDINARY: IncomeType.PRETAX_DISTRIBUTION, CAPITAL_GAIN: IncomeType.LONG_TERM_CAPITAL_GAIN}
        attributes = _PERIODIC if required else _LUMP_SUM
        shares = self._attributed(withdrawn)
        owner_share = 1.0 - sum(shares.values())
        for tax, part in booked.items():
            if not shares:
                self.person.income.add(types[tax], part, source=self.kind.code, origin=self, attributes=attributes)
                continue
            for who, share in ((self.person, owner_share), *shares.items()):
                if part * share > 0:
                    who.income.add(types[tax], part * share, source=self.kind.code, origin=self, attributes=attributes)
        return withdrawn

    def _attributed(self, withdrawn: float) -> dict:
        """``{person: share}`` of a withdrawal's income that the kind's ``attribution`` rule gives someone other than
        the owner (empty without a rule)."""
        rule = self.rules.attribution
        if rule is None or withdrawn <= 0:
            return {}
        shares = {}
        for who, amount in rule(self, withdrawn, self.model.year).items():
            if who is not self.person and amount > 0:
                shares[who] = min(1.0, amount / withdrawn)
        total = sum(shares.values())
        return {who: share / total for who, share in shares.items()} if total > 1.0 else shares

    def transfer_to(self, other: "RegisteredAccount", amount: float) -> float:
        """Move up to ``amount`` (in this account's currency) directly into ``other``, an account of the same owner,
        under the kind's :class:`~life_model.account.rules.Transfer` to ``other``'s kind: no income is booked and
        nothing withheld, the contributions move with their share of the balance, and ``other``'s room is charged
        only when the rule ``uses_room``. Returns the amount moved.

        Raises:
            ValueError: ``other`` is another owner's, the kind allows no transfer to ``other``'s kind, or the rule's
                condition refuses it.
        """
        if other.person is not self.person:
            raise ValueError("a registered account transfers only to another account of the same owner")
        year = self.model.year
        rule = next((t for t in self.rules.transfers if t.to_kind == other.kind.code), None)
        if rule is None:
            raise ValueError(f"a {self.kind.code} account cannot be transferred to a {other.kind.code} account")
        if rule.allowed is not None and not rule.allowed(self, other, year):
            raise ValueError(f"this {self.kind.code} account cannot be transferred to a {other.kind.code} now")
        moved = min(max(0.0, amount), self.balance)
        if moved <= 0:
            return 0.0
        basis = self.contribution_basis * moved / self.balance
        self.balance -= moved
        self.contribution_basis -= basis
        self.transferred_ytd -= moved
        cause = f"transfer from {self.kind.code} to {other.kind.code}"
        arrived = self.model.ledger.post_transfer(moved, self, other, FlowKind.TRANSFER, cause=cause, agent=self.person)
        other.balance += arrived
        other.contribution_basis += basis * arrived / moved
        other.transferred_ytd += arrived
        state = other.room_state() if rule.uses_room else None
        if state is not None:
            other.rules.room.record_contribution(state, arrived)  # type: ignore[union-attr]
            track_excess(other.rules.room, state, self.person, year, self.model.month)
        return moved

    def withholding_on(self, amount: float, *, required: bool = False) -> list:
        """The tax the kind's country's system withholds from a withdrawal of ``amount``: its ``PayrollItem`` records,
        in the account's currency (none without a system)."""
        from ..countries import get_country

        system = get_country(self.kind.country).tax_system
        if system is None or amount <= 0:
            return []
        return list(system.withdrawal_withholding(self, amount, required=required))

    def gross_for(self, net: float, *, required: bool = False) -> float:
        """The withdrawal (at most the balance) that leaves ``net`` after the withholding on it."""
        gross = min(net, self.balance)
        withheld = 0.0
        for _ in range(50):
            withheld = sum(item.employee for item in self.withholding_on(gross, required=required))
            wanted = min(self.balance, net + withheld)
            if abs(wanted - gross) < 1e-9:
                break
            gross = wanted
        if withheld > 0 and gross < self.balance:
            # The fixed point is approached from below: a hair more makes sure ``net`` arrives in full, so the
            # waterfall does not draw float residue from the next account.
            gross = min(self.balance, gross + 1e-9)
        return gross

    def pay_out(self, net: float, *, required: bool = False) -> float:
        """Distribute what leaves ``net`` (in the account's currency) after the withholding, pay the withholding to its
        sinks and record it with the withholding system. Returns what is left for the owner (at most ``net``); the
        caller moves and posts it into the owner's bank."""
        gross = self.distribute(self.gross_for(net, required=required) if net > 0 else 0.0, required=required)
        if gross <= 0:
            return 0.0
        items = self.withholding_on(gross, required=required)
        withheld = 0.0
        if items:
            from ..countries import get_country

            ledger = self.model.ledger
            for item in items:
                if item.employee <= 0:
                    continue
                ledger.post_transfer(
                    item.employee, self, None, FlowKind.TAX, sink=item.paid_to, cause=item.cause, agent=self.person
                )
                withheld += item.employee
            get_country(self.kind.country).tax_system.record_withholding(self, tuple(items))
        return gross - withheld

    # --- the year ------------------------------------------------------------------------------------

    def on_year_start(self):
        """Figure the year's required minimum withdrawal from the balance at the start of the year, and keep that
        balance (a system that taxes the year's growth reads it). Money put in or taken out before the first year's
        start (the year's counters are not yet reset) is not part of the starting balance, so an account funded
        before the first step measures its growth from its opening balance."""
        self.balance_at_year_start = self.balance - self.contributions_ytd + self.withdrawals_ytd
        self.minimum.start_year(self.balance, other=sum(d.amount for d in self.distributions))

    def pre_step(self):
        """Pay this month's twelfth of the year's required minimum."""
        super().pre_step()
        if not self.person.is_deceased:
            self.minimum.pay_month()

    def pay_required_withdrawal(self, amount: float) -> float:
        """Withdraw up to ``amount`` as the year's required minimum and pay what is left after the withholding into the
        owner's bank."""
        gross = min(amount, self.balance)
        if gross <= 0:
            return 0.0
        withheld = sum(item.employee for item in self.withholding_on(gross, required=True))
        net = self.pay_out(gross - withheld, required=True)
        if net > 0:
            self.person.receive_cash(
                net,
                kind=FlowKind.RMD,
                from_account=self,
                cause=f"{self.model.year} required minimum withdrawal",
            )
        return gross

    def on_year_end(self):
        """Track the balance, rebalance, close the year's room, convert the account when its owner reached a
        conversion's age this year, and reset the year's counters."""
        super().on_year_end()
        state = self.room_state()
        if state is not None:
            self.rules.room.close_year(state, self.person, self.model.year)  # type: ignore[union-attr]
        self.minimum.close_year()
        self._convert_if_due()
        self.contributions_ytd = 0.0
        self.withdrawals_ytd = 0.0
        self.transferred_ytd = 0.0
        self.distributions = []

    def _convert_if_due(self) -> None:
        """Become the first conversion's kind whose age the owner reaches this year (``rules.conversions``)."""
        year = self.model.year
        for conversion in self.rules.conversions:
            if self.person.age_in(year) < conversion.by_age:
                continue
            old = self.kind
            new = kind_for(old.country, conversion.to_kind)
            registry = self.model.registries.accounts_by_kind
            registry.unregister(self)
            self.kind = new
            self._register_kind()
            from ..model import Event, EventKind

            self.model.event_log.add(
                Event(
                    EventKind.ACCOUNT_CONVERTED,
                    person=self.person,
                    amount=self.balance,
                    account=self,
                    from_kind=old.code,
                    to_kind=new.code,
                )
            )
            return

    # --- the household waterfall --------------------------------------------------------------------

    def draw_source(self, year: int):
        """The account as a ``tax_deferred`` sizing source (:class:`~life_model.account.classes.DrawSource`): its
        balance, the taxable fraction and penalty rate by its own country's treatment (the whole balance taxable when
        the basis is; else the earnings share), and the entries a draw books (:meth:`prospective_entries`)."""
        from ..tax_system import EXEMPT
        from .classes import DrawSource

        balance = self.balance
        treatment = self.treatment(year)
        if treatment is None:
            return DrawSource(balance, 1.0, 0.0, self.prospective_entries, self.currency)
        if treatment.withdrawal.basis == EXEMPT:
            fraction = self.earnings / balance if balance > 0 else 0.0
        else:
            fraction = 1.0
        penalty = treatment.penalty_rate_pct(self.person, year)
        return DrawSource(balance, fraction, penalty, self.prospective_entries, self.currency)

    def prospective_entries(self, net: float) -> list:
        """The ``(person, IncomeEntry)`` pairs a waterfall draw leaving ``net`` after withholding would book, as
        :meth:`pay_out` and :meth:`distribute` book them (side-effect free): the basis part, then the earnings, by the
        kind's own country's treatment, with the kind's code as the source, the account's country and currency, each
        person's share by the kind's attribution, and the prospective withdrawal (with the tax withheld from it) as the
        ``origin``
        (:class:`~life_model.cross_border.accounts.ProspectiveWithdrawal`), so a system that taxes the kind by another
        treatment can book it its own way. A withdrawal its country does not tax books one entry of 0.0."""
        from ..cross_border.accounts import ProspectiveWithdrawal
        from ..tax.income import IncomeEntry, IncomeType
        from ..tax_system import CAPITAL_GAIN, ORDINARY

        gross = self.gross_for(net) if net > 0 else 0.0
        if gross <= 0:
            return []
        from_basis = min(self.contribution_basis, gross)
        withheld = sum(item.employee for item in self.withholding_on(gross))
        origin = ProspectiveWithdrawal(self, gross, from_basis, withheld)
        treatment = self.treatment()
        booked: dict[str, float] = {}
        if treatment is not None:
            parts = (
                (treatment.withdrawal.basis, from_basis),
                (treatment.withdrawal.earnings_tax(self.person, self.model.year), gross - from_basis),
            )
            for tax, part in parts:
                if part > 0 and tax in (ORDINARY, CAPITAL_GAIN):
                    booked[tax] = booked.get(tax, 0.0) + part
        types = {ORDINARY: IncomeType.PRETAX_DISTRIBUTION, CAPITAL_GAIN: IncomeType.LONG_TERM_CAPITAL_GAIN}
        place = self.jurisdiction.country
        shares = self._attributed(gross)
        owners = ((self.person, 1.0 - sum(shares.values())), *shares.items()) if shares else ((self.person, 1.0),)

        def entry(income_type, amount):
            return IncomeEntry(
                income_type,
                amount,
                source=self.kind.code,
                currency=self.currency,
                source_country=place,
                attributes=_LUMP_SUM,
                origin=origin,
            )

        if not booked:
            return [(self.person, entry(IncomeType.PRETAX_DISTRIBUTION, 0.0))]
        return [
            (who, entry(types[tax], part * share if shares else part))
            for tax, part in booked.items()
            for who, share in owners
            if not shares or part * share > 0
        ]

    @classmethod
    def waterfall_draws(cls, person: "Person", accounts: list, treatment_class: str) -> list:
        """The household waterfall's steps in ``treatment_class`` for ``person``'s registered accounts (``accounts``):
        one per draw rank of their kinds, each drawing the accounts of that rank its classes put in the class now
        (:meth:`~life_model.account.rules.KindedAccount.classes`), paying out each one's withholding."""
        from .classes import ClassDraw, draw_rank

        def step(rank: int) -> ClassDraw:
            def members() -> list:
                return [a for a in person.registered_in(treatment_class) if draw_rank(a.kind) == rank]

            def draw(amount: float) -> float:
                if treatment_class == "tax_free":
                    return 0.0
                drawn = [a for a in members() if a.balance > 0]
                if not drawn or amount <= 0:
                    return 0.0
                draws = [(a, lambda request, a=a: a.pay_out(request)) for a in drawn]
                cause = f"{treatment_class.replace('_', '-')} withdrawal"
                return person._draw_to_bank(draws, amount, FlowKind.WITHDRAWAL, cause)

            def sources() -> list:
                if treatment_class != "tax_deferred":
                    return []
                year = person.model.year
                return [a.draw_source(year) for a in members()]

            def balances() -> list:
                if treatment_class == "tax_deferred":
                    return [source.balance for source in sources()]
                return [sum(a.balance for a in members())]

            return ClassDraw(
                (rank, 0),
                draw,
                members,
                balances,
                sources,
                lambda: [(a.balance, a.currency) for a in members()],
            )

        return [step(rank) for rank in sorted({draw_rank(a.kind) for a in accounts})]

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
