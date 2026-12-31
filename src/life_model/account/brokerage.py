# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import html
from bisect import insort
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ..base_classes import Investment
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..people.person import Person
from ..tax.income import IncomeType


@dataclass
class TaxLot:
    """One acquisition of value in a taxable account, tracked for basis and holding period.

    Lots are denominated in dollars of current market value (``value``) rather than share counts —
    the model has no share price — with ``cost_basis`` recording what was paid. Growth raises
    ``value`` and leaves ``cost_basis`` alone, so the unrealized gain is the difference.
    """

    #: Current market value of the lot.
    value: float
    #: What was paid for the lot; the untaxed portion of a sale.
    cost_basis: float
    #: Year the lot was acquired, which (with ``acquired_month``) fixes its holding period.
    acquired_year: int
    #: Month (1-12) the lot was acquired. A lot held 12 months or more is long-term.
    acquired_month: int = 1
    #: The security the lot is a holding of (its account's ``security``; None: the account's own fund). A tax system
    #: that pools identical property across a person's accounts keys its pools by it.
    security: str | None = None
    #: The month ``cost_basis`` is a value of, for a lot whose basis moved to its value at a death: the exchange rate of its cost
    #: is that month's (None: the month acquired).
    valued: tuple[int, int] | None = field(default=None, repr=False, compare=False)
    #: The part of what the lot was at first that is still in it: a sale or a gift of a part takes as much of it as of the value.
    kept: float = field(default=1.0, repr=False, compare=False)
    #: The year under way, what the lot was worth as it began (or as the run did) and what was ``kept`` of it then (None: it was
    #: bought since).
    year_opening: tuple[int, float, float] | None = field(default=None, repr=False, compare=False)
    #: The country blocks of the spec's lot (``SpecFragment.item_blocks``), by country code.
    country_blocks: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)
    #: What the tax systems keep with the lot, by country code. It is replaced, never changed in place, so a copy of the lot
    #: keeps what there was at its time.
    country_records: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def part(self, value: float) -> "TaxLot":
        """The part of the lot worth ``value``, as a lot of its own. The lot itself is as before."""
        share = value / self.value if self.value > 0 else 1.0
        return replace(self, value=value, cost_basis=self.cost_basis * share, kept=self.kept * share)

    @property
    def gain(self) -> float:
        """Unrealized gain (negative when the lot is underwater)."""
        return self.value - self.cost_basis

    def months_held(self, year: int, month: int) -> int:
        """Whole months the lot has been held at ``(year, month)``."""
        return (year * 12 + month) - (self.acquired_year * 12 + self.acquired_month)


@dataclass(frozen=True)
class LotSale:
    """A sale out of a taxable account, on the income ledger of each owner with their ``share`` of it
    (``IncomeLedger.lot_sales``): what a tax system needs to figure the gain lot by lot."""

    account: Any
    #: The year and month of the sale.
    month: tuple[int, int]
    share: float
    #: What was sold of each lot, at the sale (:meth:`TaxLot.part`), and whether the gain on it is long-term.
    lots: tuple[tuple[TaxLot, bool], ...]


@dataclass(frozen=True)
class Lot:
    """An opening tax lot from a brokerage statement: its market value, its cost basis and
    when it was acquired (``"YYYY-MM"``, a year meaning January of it, or None for the first simulated
    month). Pass a list of these as ``BrokerageAccount(lots=)``."""

    value: float
    cost_basis: float
    acquired: "int | str | None" = None
    #: What each country's part of the spec says of the lot, by country code (:attr:`TaxLot.country_blocks`).
    country_blocks: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.value < 0 or self.cost_basis < 0:
            raise ValueError("Lot value and cost_basis must be non-negative")


def basis_keepers(model) -> tuple:
    """The tax systems of the countries ``model`` involves that keep their own basis record (``keeps_basis``;
    :func:`~life_model.tax_coordinator.involved_tax_systems`), found again only when the model involves another
    country."""
    involved = len(model.countries)
    cached = model.__dict__.get("_basis_keepers")
    if cached is None or cached[0] != involved:
        from ..tax_coordinator import involved_tax_systems

        keepers = tuple(system for system in involved_tax_systems(model) if getattr(system, "keeps_basis", False))
        cached = model.__dict__["_basis_keepers"] = (involved, keepers)
    return cached[1]


def keepers_taxing(account) -> tuple:
    """The :func:`basis_keepers` connected this year to ``account``'s owner or joint owner (``connections``): the
    systems told of a change to the account. A system that taxes neither is never asked, so its pack does not
    connect its country to a household it does not tax."""
    keepers = basis_keepers(account.model)
    if not keepers:
        return keepers
    year = account.model.year
    owners = [account.person] + ([account.joint_owner] if getattr(account, "joint_owner", None) is not None else [])
    return tuple(system for system in keepers if any(system.connections(owner, year) for owner in owners))


def acquisition_date(year: int | None, month: int | None, now: tuple[int, int]) -> tuple[int, int]:
    """``(year, month)`` a lot was acquired, with the defaults for what a statement leaves out: the year of ``now``,
    the ``(year, month)`` the lot is entered in, and its month, or January for another year."""
    if year is None:
        year = now[0]
    if month is None:
        month = now[1] if year == now[0] else 1
    return year, month


def _acquired(acquired: "int | str | None") -> "tuple[int | None, int | None]":
    """``(year, month)`` of a lot's ``acquired`` (None for either part means "the default")."""
    if acquired is None:
        return None, None
    if isinstance(acquired, str):
        from ..model import parse_year_month

        if acquired.isdigit():
            return int(acquired), None
        return parse_year_month(acquired)
    return int(acquired), None


class BrokerageAccount(Investment):
    """A taxable brokerage account with FIFO cost-basis tracking.

    Every credit to the account creates a :class:`TaxLot`; withdrawals consume lots oldest-first
    (FIFO, the IRS default when no other method is elected: 26 CFR 1.1012-1(c)(1)(i)) and post the
    realized gain to the owner's income ledger, classified long- or short-term by how long the lot
    was held. The oldest lot is the one with the earliest year and month of acquisition, in whatever
    order the lots were given; lots of one month are sold in the order given. Growth
    accrues to lots pro rata by value and is untaxed until a sale — the realization principle.

    Specific-identification lot selection is not modeled (it needs a per-sale optimizer), and
    wash-sale disallowance (§1091) is not modeled: any tax-loss-harvesting strategy evaluated on
    this model will overstate its benefit.

    An account with an ``allocation`` is taxed as one balanced fund: the yearly rebalancing to the target
    sells no lots and realizes no gain, and the capital gain distributions such a fund would pay out are not
    modeled. Rebalancing between separate funds is a sale of the overweight one, taxed that year (IRC §1001).
    To have each fund's gains taxed from its own lots when it is sold, use one account per fund, each with an
    ``allocation`` of 100% of its asset class. Nothing then rebalances between those accounts, and sales to pay
    bills empty one account before the next.

    Growth is monthly. Dividends (``dividend_yield_pct``, carved out of the month's total return) are
    paid quarterly by default (``accounts.brokerage.dividend_frequency``) and reinvested as new lots, or
    paid to the owner's bank with ``reinvest_dividends=False``; a lot held 12 months or more sells at a
    long-term gain.
    """

    def __init__(
        self,
        owner: Person,
        *,
        company: str = "Brokerage",
        balance: float = 0,
        lots: "Sequence[Lot | TaxLot] | None" = None,
        growth_pct: float | None = None,
        dividend_yield_pct: float | None = None,
        reinvest_dividends: bool = True,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        joint_owner: Person | None = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
        security: str | None = None,
        community_property: bool | None = None,
    ):
        """Models a brokerage/investment account

        Args:
            owner: The person who owns this account.
            company: Brokerage company name.
            balance: Current account balance. Seeded as a single lot with basis equal to the
                balance and acquired in the first simulated month, i.e. an account opened with no
                embedded gain. Mutually exclusive with ``lots``.
            lots: The statement's tax lots (:class:`Lot`: value, cost basis, acquired), in any order, so embedded
                gains and holding periods are what the statement says.
            growth_pct: Expected annual growth rate percentage.
                Defers to the economy's equity return (or the allocation's blend) when None.
            dividend_yield_pct: Percentage of the balance paid out as qualified dividends each year,
                carved *out of* the total return rather than added on top. Defers to the config default when None.
            reinvest_dividends: Reinvest dividends as new lots (default) or pay them to the owner's bank.
            allocation: Target allocation in percent by asset class (``{"equity": 70, "bond": 30}``),
                rebalanced yearly with no taxable gain (see the class description).
            expense_ratio_pct: Fund expense ratio (percent a year), netted out of the return.
            joint_owner: The spouse who owns the account jointly with ``owner``: dividends and realized gains
                are split half and half between their returns, and at a death the account passes to the
                survivor outside the estate with the decedent's half of the basis stepped up (IRC §1014(b)(9),
                §2040(b)), or all of it when it is community property. Spouses who pay separately
                can both sell it (:mod:`~life_model.people.shared_settlement`); a sale books half of the gain on each
                one's return, whoever makes it.
            security: The security the account holds (a fund's ticker), carried by each of its lots, so a tax
                system that pools identical property can pool it across the owner's accounts (None: the account
                is its own fund).
            community_property: Whether a joint account is the spouses' community property, whose whole basis moves to
                its value at the first death (IRC §1014(b)(6)). None: by the law of the state in its
                ``jurisdiction`` (:func:`~life_model.property_rules.is_community_property`).
        """
        if lots is not None and balance:
            raise ValueError("pass either balance or lots, not both")
        opening = [self._opening_lot(lot) for lot in lots] if lots is not None else []
        super().__init__(
            owner,
            sum(lot[0] for lot in opening) if lots is not None else balance,
            growth_pct,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.company = company
        self._dividend_yield_override = dividend_yield_pct
        self.reinvest_dividends = reinvest_dividends
        #: The security the account holds (None: the account is its own fund); every lot carries it.
        self.security = security
        # Basis is tracked per lot; an opening balance is treated as freshly purchased at cost.
        #: The tax lots, earliest acquired first: the order a sale takes them in.
        self.lots: list[TaxLot] = []
        if lots is not None:
            for given, (value, basis, year, month) in zip(lots, opening, strict=True):
                if value > 0:
                    lot = self._lot(value, basis, year, month)
                    lot.country_blocks = getattr(given, "country_blocks", {})
                    self._add_lot(lot)
        elif balance > 0:
            self._add_lot(self._lot(balance, balance))
        self.joint_owner = joint_owner
        self.community_property = community_property
        self.model.registries.brokerage_accounts.register(owner, self)

    @staticmethod
    def _opening_lot(lot) -> "tuple[float, float, int | None, int | None]":
        if isinstance(lot, TaxLot):
            return lot.value, lot.cost_basis, lot.acquired_year, lot.acquired_month
        if isinstance(lot, dict):
            lot = Lot(**lot)
        elif isinstance(lot, tuple):
            lot = Lot(*lot)
        year, month = _acquired(lot.acquired)
        return lot.value, lot.cost_basis, year, month

    def _lot(self, value: float, cost_basis: float, acquired_year: int | None = None, acquired_month=None) -> TaxLot:
        """A lot acquired now (or in ``acquired_year``: in ``acquired_month``, else January of an
        earlier year / the current month of this year)."""
        acquired_year, acquired_month = acquisition_date(
            acquired_year, acquired_month, (self.model.year, self.model.month)
        )
        if (acquired_year, acquired_month) > (self.model.year, self.model.month):
            raise ValueError(
                f"a lot acquired in {acquired_year}-{acquired_month:02d} is not held yet in "
                f"{self.model.year}-{self.model.month:02d}"
            )
        return TaxLot(
            value=value,
            cost_basis=cost_basis,
            acquired_year=acquired_year,
            acquired_month=acquired_month,
            security=getattr(self, "security", None),
        )

    def _add_lot(self, lot: TaxLot) -> None:
        """Put ``lot`` in its place in :attr:`lots`: by year and month acquired, after the lots of the same month."""
        insort(self.lots, lot, key=lambda held: (held.acquired_year, held.acquired_month))

    def _report_basis(self, kind: str, amount: float, cost_basis: float, lots: tuple = (), fraction: float = 0.0):
        """Tell every tax system that keeps its own basis record and taxes the account's owner of a change about to
        be made (a :class:`~life_model.tax_system.BasisChange`; :func:`keepers_taxing`)."""
        keepers = keepers_taxing(self)
        if not keepers:
            return
        from ..tax_system import BasisChange

        change = BasisChange(
            kind,
            self,
            amount,
            cost_basis,
            self.currency,
            self.balance,
            self.cost_basis,
            (self.model.year, self.model.month),
            lots=lots,
            fraction=fraction,
        )
        for system in keepers:
            system.record_basis(change)

    def _lots_taken(self, amount: float, lots: "list[TaxLot]") -> tuple:
        """``(lot, value taken, lot value, lot basis)`` for each of ``lots`` that taking ``amount`` in order would
        draw on, without changing them."""
        taken = []
        remaining = amount
        for lot in lots:
            if remaining <= 0:
                break
            take = min(remaining, lot.value)
            taken.append((lot, take, lot.value, lot.cost_basis))
            remaining -= take
        return tuple(taken)

    def _is_long_term(self, lot: TaxLot) -> bool:
        return lot.months_held(self.model.year, self.model.month) >= 12

    @property
    def dividend_yield(self) -> float:
        """Annual qualified-dividend yield (percent): the explicit override, else the config default."""
        if self._dividend_yield_override is not None:
            return self._dividend_yield_override
        return self.model.base_config.accounts.brokerage.dividend_yield

    @dividend_yield.setter
    def dividend_yield(self, value: float | None) -> None:
        self._dividend_yield_override = value

    @property
    def cost_basis(self) -> float:
        """Total cost basis across all lots."""
        return sum(lot.cost_basis for lot in self.lots)

    @property
    def unrealized_gain(self) -> float:
        """Gain that would be realized if the whole account were sold today."""
        return self.balance - self.cost_basis

    @property
    def is_dividend_month(self) -> bool:
        """Whether dividends are paid this month (every month, or quarter ends)."""
        if self.model.base_config.accounts.brokerage.dividend_frequency == "monthly":
            return True
        return self.model.month % 3 == 0

    def apply_growth(self):
        """Grow the account by the month's return, splitting it into untaxed appreciation and taxable
        dividends in dividend months.

        The dividend slice is carved out of the total return rather than added to it, so total
        return is unchanged by ``dividend_yield`` — only the tax character of that slice changes.
        Price appreciation accrues to existing lots pro rata by value; the dividend (a quarter, or
        a twelfth, of the yield on the balance) is posted as qualified-dividend income and
        reinvested as a new full-basis lot, the reinvestment default.
        """
        payments = 12 if self.model.base_config.accounts.brokerage.dividend_frequency == "monthly" else 4
        dividend_rate = self.dividend_yield / payments if self.lots and self.is_dividend_month else 0.0
        dividend = self.balance * (dividend_rate / 100)
        appreciation = self.balance * ((self.monthly_growth_rate - dividend_rate) / 100)

        self._accrue_to_lots(appreciation)
        self.balance += appreciation
        self._post_growth(appreciation)

        if dividend > 0:
            self.add_income(IncomeType.QUALIFIED_DIVIDEND, dividend, source="dividend")
            if self.reinvest_dividends:
                self.deposit(dividend)
                self.model.ledger.post(
                    dividend, FlowKind.DIVIDEND, to_account=self, source="dividends (reinvested)", agent=self.person
                )
            else:
                self.person.receive_cash(
                    dividend, source=f"{self.company} dividends", kind=FlowKind.DIVIDEND, currency=self.currency
                )

        growth = appreciation + (dividend if self.reinvest_dividends else 0.0)
        self.stat_growth_history.append(growth)
        self._drift_allocation()
        return growth

    def _accrue_to_lots(self, amount: float) -> None:
        """Spread ``amount`` of appreciation across lots in proportion to their current value."""
        total = sum(lot.value for lot in self.lots)
        if total <= 0:
            return
        for lot in self.lots:
            lot.value += amount * (lot.value / total)

    def deposit(self, amount: float) -> bool:
        """Credit ``amount`` to the account as a new full-basis lot acquired this month.

        Every credit path must go through here: a bare ``balance +=`` would silently drive basis
        below balance and manufacture phantom taxable gain on the next sale.
        """
        if amount < 0:
            raise ValueError("Deposit amount cannot be negative")
        if amount == 0:
            return True
        self._report_basis("acquired", amount, amount)
        self.balance += amount
        self._add_lot(self._lot(amount, amount))
        return True

    def deposit_with_basis(
        self,
        amount: float,
        cost_basis: float,
        acquired_year: int | None = None,
        acquired_month: int | None = None,
    ) -> None:
        """Credit ``amount`` as a lot with an explicit basis and acquisition date (default: now; a year
        without a month is January of an earlier year, or this month of the current one).

        Used where the transferred property carries a basis or holding period that differs from a
        fresh purchase (e.g. a basis step-up at death).
        """
        if amount <= 0:
            return
        self._report_basis("acquired", amount, cost_basis)
        self.balance += amount
        self._add_lot(self._lot(amount, cost_basis, acquired_year, acquired_month))

    def withdraw(self, amount: float) -> float:
        """Sell ``amount`` of the account, consuming lots FIFO and posting the realized gain.

        Each consumed lot's gain is classified long-term when the lot has been held 12 months or
        more and short-term otherwise, then posted to the owner's income ledger so the tax unit
        settles it at year end.

        Returns:
            float: Amount actually withdrawn.
        """
        if self.model.multi_country:
            self.note_sale(amount)
        withdrawn, long_term_gain, short_term_gain = self.sell(amount)
        if long_term_gain != 0:
            self.add_income(IncomeType.LONG_TERM_CAPITAL_GAIN, long_term_gain, source="brokerage_sale")
        if short_term_gain != 0:
            self.add_income(IncomeType.SHORT_TERM_CAPITAL_GAIN, short_term_gain, source="brokerage_sale")
        return withdrawn

    def on_year_start(self) -> None:
        super().on_year_start()
        for lot in self.lots:
            lot.year_opening = (self.model.year, lot.value, lot.kept)

    def note_sale(self, amount: float) -> None:
        """Keep the lots that a sale of ``amount`` now takes from on the owners' income ledgers (a :class:`LotSale` each), before
        the sale is made."""
        taken = tuple(
            (lot.part(take), self._is_long_term(lot)) for lot, take, _, _ in self._lots_taken(amount, self.lots)
        )
        if taken:
            for owner, share in self.income_owners():
                owner.income.add_lot_sale(LotSale(self, (self.model.year, self.model.month), share, taken))

    def sell(self, amount: float) -> tuple[float, float, float]:
        """Consume lots FIFO for ``amount`` without posting anything to the income ledger.

        Returns:
            tuple: ``(withdrawn, long_term_gain, short_term_gain)``. Gains may be negative when
            lots are sold at a loss.
        """
        if amount < 0:
            return 0.0, 0.0, 0.0  # Cannot withdraw negative amounts
        actual_withdrawal = min(amount, self.balance)
        if actual_withdrawal > 0 and keepers_taxing(self):
            lots = self._lots_taken(actual_withdrawal, self.lots)
            used = sum(basis * (take / value) if value > 0 else basis for _, take, value, basis in lots)
            self._report_basis("disposed", actual_withdrawal, used, lots)
        self.balance -= actual_withdrawal

        remaining = actual_withdrawal
        long_term_gain = 0.0
        short_term_gain = 0.0
        while remaining > 0 and self.lots:
            lot = self.lots[0]
            take = min(remaining, lot.value)
            # Basis is consumed in the same proportion as value, so a partial sale of a lot
            # realizes a proportional slice of its gain and leaves the rest embedded.
            basis_used = lot.cost_basis * (take / lot.value) if lot.value > 0 else lot.cost_basis
            gain = take - basis_used
            if self._is_long_term(lot):
                long_term_gain += gain
            else:
                short_term_gain += gain
            lot.kept *= 1 - take / lot.value if lot.value > 0 else 0.0
            lot.value -= take
            lot.cost_basis -= basis_used
            remaining -= take
            if lot.value <= 0:
                self.lots.pop(0)

        return actual_withdrawal, long_term_gain, short_term_gain

    def transfer_long_term_in_kind(self, amount: float, *, taken: "list[TaxLot] | None" = None) -> float:
        """Give up to ``amount`` of long-term lots away in kind (a charitable gift of appreciated shares):
        the lots leave the account without a sale, so no gain is realized. The most appreciated lots (by
        gain per dollar) go first. Returns the market value transferred; nothing is posted (the caller
        posts the gift). What is given of each lot is added to ``taken`` (:meth:`TaxLot.part`)."""
        if amount <= 0:
            return 0.0
        candidates = sorted(
            (lot for lot in self.lots if self._is_long_term(lot) and lot.value > 0),
            key=lambda lot: -(lot.gain / lot.value),
        )
        if keepers_taxing(self):
            lots = self._lots_taken(amount, candidates)
            if lots:
                given = sum(take for _, take, _, _ in lots)
                used = sum(basis * (take / value) for _, take, value, basis in lots)
                self._report_basis("given", given, used, lots)
        remaining = amount
        for lot in candidates:
            if remaining <= 0:
                break
            take = min(remaining, lot.value)
            if taken is not None:
                taken.append(lot.part(take))
            lot.cost_basis -= lot.cost_basis * (take / lot.value)
            lot.kept *= 1 - take / lot.value
            lot.value -= take
            remaining -= take
        self.lots = [lot for lot in self.lots if lot.value > 1e-9]
        given = amount - remaining
        self.balance -= given
        return given

    def preview_gain(self, amount: float) -> tuple[float, float]:
        """Preview the gains selling ``amount`` would realize, WITHOUT mutating any lots.

        Walks the same FIFO path as :meth:`sell` but consumes nothing, returning
        ``(long_term_gain, short_term_gain)``. The settlement solver uses this to size a
        brokerage draw — and the capital-gains tax that draw itself triggers — before committing
        the sale, so the account is sold exactly once.
        """
        if amount <= 0:
            return 0.0, 0.0
        remaining = min(amount, self.balance)
        long_term_gain = 0.0
        short_term_gain = 0.0
        for lot in self.lots:
            if remaining <= 0:
                break
            take = min(remaining, lot.value)
            basis_used = lot.cost_basis * (take / lot.value) if lot.value > 0 else lot.cost_basis
            gain = take - basis_used
            if self._is_long_term(lot):
                long_term_gain += gain
            else:
                short_term_gain += gain
            remaining -= take
        return long_term_gain, short_term_gain

    def lots_after(self, amount: float) -> "list[TaxLot]":
        """The lots that would be left after selling ``amount``, as copies (:meth:`sell`'s order and shares). Nothing is
        sold."""
        left = []
        remaining = amount
        for lot in self.lots:
            take = min(max(0.0, remaining), lot.value)
            remaining -= take
            if take <= 0:
                left.append(lot)
            elif take < lot.value:
                kept = 1 - take / lot.value
                left.append(
                    replace(lot, value=lot.value - take, cost_basis=lot.cost_basis * kept, kept=lot.kept * kept)
                )
        return left

    def step_up_basis_at_death(self, fraction: float = 1.0) -> None:
        """Reset basis to fair market value at the owner's death (IRC §1014).

        The lots collapse to a single lot with basis equal to the current balance, so gains that
        accrued during the decedent's lifetime are never taxed to the heir. Inherited property is
        long-term regardless of how long anyone actually held it, which the sentinel acquisition
        date below (twelve months ago) guarantees.

        With more than one country each lot stays, with its value for its cost and the same date: a tax system may have a basis of
        its own for each (:attr:`TaxLot.country_records`), and the exchange rate of the cost is this month's (:attr:`TaxLot.valued`).

        ``fraction`` < 1 steps up only the decedent's share of a joint account (half for spouses, §2040(b), unless it
        is community property): each lot's basis moves that fraction of the way to its value and keeps its date.
        """
        self._report_basis("stepped_up", 0.0, 0.0, fraction=fraction)
        if fraction < 1.0:
            for lot in self.lots:
                lot.cost_basis += (lot.value - lot.cost_basis) * fraction
            return
        if self.model.multi_country:
            for lot in self.lots:
                lot.cost_basis, lot.valued = lot.value, (self.model.year, self.model.month)
                lot.acquired_year, lot.acquired_month = self.model.year - 1, self.model.month
                lot.country_blocks = {}
            return
        self.lots = []
        if self.balance > 0:
            self._add_lot(self._lot(self.balance, self.balance, self.model.year - 1, self.model.month))

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Company: {html.escape(self.company)}</li>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Cost Basis: ${self.cost_basis:,.2f}</li>"
        desc += f"<li>Growth Rate: {self.growth_rate}%</li>"
        desc += "</ul>"
        return desc
