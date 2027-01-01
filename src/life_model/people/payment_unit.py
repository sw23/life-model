# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The payment unit: who pays a household's bills and taxes, through one waterfall.

A :class:`PaymentUnit` is a single person, or a married couple who pool their money. It pays the month's bills
and, at the year's end, the taxes every tax system that taxes a member figures, through one household
waterfall. Paying is separate from filing: its :class:`~life_model.tax_coordinator.TaxCoordinator` asks each
tax system (through the country registry) to group the members into filing units and compute their returns.
For a U.S. household the payment unit and its U.S. filing unit
(:class:`~life_model.countries.us.filing_unit.USFilingUnit`) hold the same people.

``TaxUnit`` (:mod:`life_model.countries.us.tax_unit`) is an alias of this class. The U.S. return methods it is known by (``agi``,
``get_income_taxes_due``, ``federal_deductions``, ...) are the U.S. pack's aliases: each reads the unit's U.S. filing
unit (:mod:`life_model.people.country_profile`'s alias tables).
"""

import math
from collections import Counter, deque
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, NamedTuple

from ..account.cash import Cash
from ..account.classes import (
    FLOOR_ALIASES,
    FLOOR_CLASSES,
    SOURCE_ALIASES,
    canonical_floor,
    canonical_source,
    class_accounts,
    class_balance,
    class_value,
    draw_penalty,
    draw_turns,
    floor_class,
    legacy_source_name,
    prospective_entries,
    prospective_taxable,
    sizes_as_one_entry,
    steps_arriving,
    steps_balance,
    withdraw_from_class,
)
from ..ledger import FlowKind, cash_label, debt_label
from ..model import Event, EventKind, round_money, snap_money
from ..tax.income import IncomeEntry, IncomeType, preserved_income
from ..tax_coordinator import TaxCoordinator, involved_tax_systems, registered_tax_systems
from ..tax_returns import legacy_return_system
from ..tax_system import TREATMENT_CLASSES
from .country_profile import accepts_aliases

if TYPE_CHECKING:
    from ..cross_border.accounts import ProspectiveSale
    from .family import Family
    from .person import Person

#: The household payment waterfall, in draw order: the treatment classes
#: (:data:`~life_model.tax_system.TREATMENT_CLASSES`). ``cash`` is money already in members' bank accounts
#: (emergency-reserve accounts excluded); ``fixed_income`` redeems non-reserve CDs, Treasuries, I bonds and bond
#: funds; ``taxable`` sells brokerage holdings (gains taxed this year); ``tax_free_basis`` draws the basis of
#: accounts whose earnings are not yet qualified (a U.S. Roth IRA, by its treatment), tax- and penalty-free;
#: ``tax_deferred`` draws money whose withdrawal is ordinary income (401(k) pre-tax and after-tax buckets,
#: traditional IRAs, HSAs as non-medical distributions; plus any penalty); ``tax_free_earnings`` draws the remaining
#: tax-free money (Roth 401(k) buckets, and whole Roth IRAs once qualified); ``reserve`` draws emergency-reserve bank
#: accounts and reserve fixed-income holdings, only once everything else is spent. Each account's class comes from
#: the treatments of the systems taxing its owner (:mod:`life_model.account.classes`). The legacy names (``bank``,
#: ``brokerage``, ``roth_basis``, ``pretax``, ``roth_earnings``) are accepted everywhere as aliases.
DEFAULT_WITHDRAWAL_ORDER: tuple[str, ...] = TREATMENT_CLASSES

#: Sources an order may leave out, and where they go then: ``fixed_income`` right after ``cash``,
#: ``reserve`` (None) last.
_OPTIONAL_SOURCES = {"fixed_income": "cash", "reserve": None}

#: How close a sized year-end draw comes to what it needs (the fixed point's stopping distance).
_SIZING_TOLERANCE = 0.001

#: A fixed-point iteration whose last step still moved more than this did not converge (it cycles).
_SIZING_CYCLE = 0.01


def _covering_draw(need) -> "tuple[float, float]":
    """The draw ``g`` that covers what it needs (``need(g) == g``) with its surplus: the fixed point, or, where the
    iteration cycles because more income lowers the tax, :func:`_smallest_covering_draw`."""
    gross = 0.0
    iterates: list[tuple[float, float]] = []
    for _ in range(100):
        needed = need(gross)
        if abs(needed - gross) < _SIZING_TOLERANCE:
            return needed, 0.0
        iterates.append((gross, needed))
        gross = needed
    if abs(iterates[-1][1] - iterates[-1][0]) > _SIZING_CYCLE:
        found = _smallest_covering_draw(need, iterates)
        if found is not None:
            return found
    return gross, 0.0


def _smallest_covering_draw(need, iterates: "list[tuple[float, float]]") -> "tuple[float, float] | None":
    """The smallest draw ``g`` that covers what it needs (``need(g) <= g``), between the draws a fixed-point iteration
    visited (``iterates``: its ``(g, need(g))`` pairs), found by bisection.

    The fixed point ``g = need(g)`` exists when the tax rises with the draw. Where more income lowers the tax (a credit
    lost below an income threshold, such as the premium tax credit below the poverty line) it may not: every draw
    under the threshold needs more than itself, every draw over it needs less, and the iteration cycles between the
    two sides. The smallest covering draw is then the one that crosses the threshold. Returns it with its surplus
    ``g - need(g)``, the cash it leaves in the bank because any smaller draw would need more, or None when no
    visited draw covers its need.
    """
    covering = [(g, n) for g, n in iterates if n <= g + _SIZING_TOLERANCE]
    if not covering:
        return None
    high, high_need = min(covering)
    low = max((g for g, n in iterates if n > g + _SIZING_TOLERANCE and g < high), default=0.0)
    while high - low > _SIZING_TOLERANCE:
        middle = (low + high) / 2
        middle_need = need(middle)
        if middle_need <= middle + _SIZING_TOLERANCE:
            high, high_need = middle, middle_need
        else:
            low = middle
    return high, max(0.0, high - high_need)


class Draw(NamedTuple):
    """A step a payment is about to take: the waterfall ``source`` (``cash``: the banks) it draws, its place in the
    payment's sequence, and the amount still to pay, in the payment currency. Units that can use the same account take
    their steps together (:mod:`~life_model.people.shared_settlement`)."""

    source: str
    place: tuple[int, int]
    needed: float


#: A member who sells brokerage holdings, with ``(account, the most to take)`` in order (:meth:`PaymentUnit._sellers`).
Seller = tuple["Person", "list[tuple[Any, float]] | None"]


def validate_withdrawal_order(order: "tuple[str, ...] | list[str] | None") -> tuple[str, ...]:
    """Return ``order`` as a tuple of treatment classes, or the default when None.

    A valid order names every source of :data:`DEFAULT_WITHDRAWAL_ORDER` exactly once (by its class or its older
    alias, :data:`~life_model.account.classes.SOURCE_ALIASES`), ``cash`` (``bank``) first (cash on hand is always
    spent before anything is sold or withdrawn). ``fixed_income`` and ``reserve`` may be left out: ``fixed_income``
    then follows ``cash`` and ``reserve`` comes last, so an order that names only the other five sources still works.
    """
    if order is None:
        return DEFAULT_WITHDRAWAL_ORDER
    given = tuple(order)
    order = tuple(canonical_source(source) for source in given)
    if "fixed_income" not in order and order[:1] == ("cash",):
        order = ("cash", "fixed_income", *order[1:])
    if "reserve" not in order:
        order = (*order, "reserve")
    if sorted(order) != sorted(DEFAULT_WITHDRAWAL_ORDER) or order[0] != "cash":
        raise ValueError(
            f"withdrawal_order must list each of {DEFAULT_WITHDRAWAL_ORDER} exactly once (or its alias: "
            f"{', '.join(f'{a}={c}' for a, c in SOURCE_ALIASES.items())}; fixed_income and reserve may be left out), "
            f"starting with 'cash' ('bank'); got {given}"
        )
    return order


def _spelled_order(order) -> tuple[str, ...]:
    """A valid ``order`` in its own spelling, with ``fixed_income`` and ``reserve`` filled in where
    :func:`validate_withdrawal_order` puts them."""
    order = tuple(order)
    if "fixed_income" not in order:
        order = (order[0], "fixed_income", *order[1:])
    if "reserve" not in order:
        order = (*order, "reserve")
    return order


#: Non-bank waterfall sources that accept a per-source balance floor: the floor classes
#: (:data:`~life_model.account.classes.FLOOR_CLASSES`) and their legacy names. ``"tax_free"`` (``"roth"``) covers
#: both ``"tax_free_basis"`` and ``"tax_free_earnings"`` against the combined tax-free balance.
WITHDRAWAL_FLOOR_SOURCES: tuple[str, ...] = (*FLOOR_CLASSES, *FLOOR_ALIASES)


def _floor_key(source: str) -> str:
    return floor_class(source)


def validate_withdrawal_floors(floors: Mapping[str, float] | None) -> dict[str, float]:
    """Return ``floors`` as a normalized ``{source: floor}`` mapping (keyed as given), or ``{}`` when None.

    Keys must name non-bank sources in :data:`WITHDRAWAL_FLOOR_SOURCES` (a class or its legacy name, each class at
    most once); values must be finite and non-negative. Zero floors are omitted.
    """
    if floors is None:
        return {}
    if not isinstance(floors, Mapping):
        raise TypeError(f"withdrawal_floors must be a mapping of source names to dollar floors; got {floors!r}")
    normalized: dict[str, float] = {}
    classes: dict[str, str] = {}
    for source, raw in floors.items():
        if source in ("bank", "cash"):
            raise ValueError(
                "withdrawal_floors applies to non-bank waterfall sources "
                f"{WITHDRAWAL_FLOOR_SOURCES}; use a reserve bank account or SavingsPolicy.cash_floor for cash"
            )
        if source in ("roth_basis", "roth_earnings", "tax_free_basis", "tax_free_earnings"):
            raise ValueError(
                f"Use 'roth' (or 'tax_free') in withdrawal_floors instead of {source!r} "
                "(it covers both tax-free classes, 'roth_basis' and 'roth_earnings', against the combined Roth balance)"
            )
        if source not in WITHDRAWAL_FLOOR_SOURCES:
            raise ValueError(f"Unknown withdrawal floor source {source!r}; expected one of {WITHDRAWAL_FLOOR_SOURCES}")
        floor = canonical_floor(source)
        if floor in classes:
            raise ValueError(f"withdrawal_floors names {floor!r} twice ({classes[floor]!r} and {source!r})")
        classes[floor] = source
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise TypeError(f"withdrawal_floors[{source!r}] must be a finite non-negative number; got {raw!r}")
        amount = float(raw)
        if not math.isfinite(amount) or amount < 0:
            raise ValueError(f"withdrawal_floors[{source!r}] must be a finite non-negative number; got {raw!r}")
        if amount > 0:
            normalized[source] = amount
    return {source: normalized[source] for source in sorted(normalized)}


def members_in_draw_order(members: "list[Person]", source: str) -> "list[Person]":
    """The order members are drawn in by a non-bank waterfall step: canonical (by name), not by who heads the
    unit. Tax-deferred draws take members whose withdrawal carries no penalty first (by the treatment of their
    residence country's first-ranked tax-deferred kind: :func:`~life_model.account.classes.draw_penalty`)."""
    if canonical_source(source) == "tax_deferred":
        return sorted(members, key=lambda m: (draw_penalty(m), m.name, m.age))
    return sorted(members, key=lambda m: (m.name, m.age))


def _shares_waterfall(family, member: "Person") -> bool:
    """Whether married ``member`` pays with their spouse in one unit: the household's rule
    (:meth:`Family.shares_waterfall <life_model.people.family.Family.shares_waterfall>`), sharing for a container
    without one."""
    rule = getattr(family, "shares_waterfall", None)
    return True if rule is None else rule(member)


def _require_one_unit_each(units: "list[PaymentUnit]", members: "list[Person]") -> None:
    """Raise an AssertionError unless each of the family's ``members`` is in one of ``units``, and nobody in two."""
    counts = Counter(member.unique_id for unit in units for member in unit.members)
    missing = [member.name for member in members if member.unique_id not in counts]
    twice = {member.name: None for unit in units for member in unit.members if counts[member.unique_id] > 1}
    if missing or twice:
        raise AssertionError(
            "each person of a family pays in one payment unit: "
            + "; ".join(f"{', '.join(names)} in {what}" for names, what in ((missing, "none"), (twice, "two")) if names)
        )


class PaymentUnit:
    """A payment unit: a single person, or a married couple who pool their money.

    The payment unit pays its members' bills and the taxes their tax systems figure:

      1. Each month (:meth:`settle_month`), gather the month's non-tax bills (spending, housing
         payments, apartment rent, loan payments, and personal debt carried by members) exactly once
         and pay them through one household waterfall (``withdrawal_order``, default
         :data:`DEFAULT_WITHDRAWAL_ORDER`): every member's bank, then fixed income, then every member's
         brokerage, then unqualified Roth basis, then tax-deferred money, then the remaining tax-free
         money, and emergency reserves last. Each step raises only what the previous ones could not
         cover; what a draw makes taxable is on the members' ledgers for the year's return. A shortfall
         becomes debt on the first member.
      2. In December (:meth:`settle_year`), fund the year's taxes through the same waterfall, the taxable
         steps sized against the tax they trigger across every tax system taxing a member
         (:meth:`TaxCoordinator.tax_with <life_model.tax_coordinator.TaxCoordinator.tax_with>`; brokerage: the
         gains, pre-tax: the ordinary income and penalty), then pay each system's settlement from the members'
         combined banks.

    The tax systems group the members into filing units (:attr:`coordinator`); a U.S. household's payment unit
    files one U.S. return with the same people. ``Family`` is only a container/aggregator built on top of
    payment units; it performs no tax math. This single abstraction is what makes married-couple housing,
    family debt, and mixed-filing-status families settle correctly.

    **Head's-state simplification:** the whole unit files in the *head's* state
    (``members[0].state``), and the head is whichever spouse was constructed first (agent order ==
    construction order). A CA-head/TX-spouse couple therefore pays CA tax on the full
    combined income — and swapping the construction order flips that to TX. Spouses residing in
    different states are not modeled; a ``UserWarning`` is emitted (once per head, per run) when
    unit members declare differing states so the order-dependence is visible rather than silent.
    A head who moves during the year files part-year returns (see
    :meth:`USFilingUnit.state_income_tax_due <life_model.countries.us.filing_unit.USFilingUnit.state_income_tax_due>`).
    """

    def __init__(
        self,
        members: list["Person"],
        *,
        withdrawal_order: "tuple[str, ...] | None" = None,
        withdrawal_floors: "Mapping[str, float] | None" = None,
        floor_members: "list[Person] | tuple[Person, ...] | None" = None,
        household: "Family | None" = None,
    ):
        if not members:
            raise ValueError("TaxUnit requires at least one member")
        self.members = members
        #: The waterfall in treatment classes (what the steps draw).
        self.draw_order = validate_withdrawal_order(withdrawal_order)
        #: The waterfall as the caller spelled it (aliases kept; ``fixed_income`` and ``reserve`` filled in).
        self.withdrawal_order = self.draw_order if withdrawal_order is None else _spelled_order(withdrawal_order)
        self.withdrawal_floors = validate_withdrawal_floors(withdrawal_floors)
        # The floors by floor class (``roth`` -> ``tax_free``).
        self._floors = {canonical_floor(source): floor for source, floor in self.withdrawal_floors.items()}
        self._floor_members = None if floor_members is None else tuple(floor_members)
        self._allocated_floors: dict[str, float] | None = None
        #: The family the unit was grouped from (:meth:`build`), or None for a unit built directly. Tax systems
        #: read the members' filing statuses with it (a U.S. head of household is found only in a household).
        self.household = household
        # The year the unit settles: its tax tables are that year's (``config``).
        self._config_year = members[0].model.year
        self._coordinator: TaxCoordinator | None = None
        #: Whether the year-end adjustments were made (:meth:`_prepare_year_end`).
        self._prepared = False
        #: While units that can use the same account settle together (:mod:`~life_model.people.shared_settlement`), how
        #: much of each such account is this unit's to use, in the account's currency.
        self._shares: dict[Any, float] = {}
        #: Entries the other units' planned sales would book for this unit's members, while they are sized together.
        self._expected_gains: list[tuple[Person, IncomeEntry]] = []
        #: Whether the year's tax is funded already, together with the other units' (:meth:`settle_year`).
        self._funded = False
        # Each tax system's checks of the grouping (the U.S. warns when spouses declare different states).
        for system in registered_tax_systems():
            system.on_payment_unit(self)

    @property
    def config(self):
        """The ``FinancialConfig`` tree (the U.S. config) with the unit's year's tables in effect, loaded when the
        code that files with it reads it."""
        model = self.members[0].model
        return model.year_config_for(model.config_set.tree_code(), self._config_year)

    @property
    def coordinator(self) -> TaxCoordinator:
        """The unit's :class:`~life_model.tax_coordinator.TaxCoordinator`: its tax systems, filing units and the
        waterfall's tax questions (built on first use)."""
        if self._coordinator is None:
            self._coordinator = TaxCoordinator(self)
        return self._coordinator

    @property
    def currency(self) -> str:
        """The currency the unit pays in: the head's (``Person.currency``), else the model's default country's."""
        head = self.members[0]
        currency = getattr(head, "currency", None)
        if currency:
            return currency
        from ..countries import default_country, get_country

        code = getattr(getattr(head, "model", None), "default_country", None)
        return get_country(code if isinstance(code, str) else default_country()).currency.code

    @classmethod
    def build(cls, family: "Family") -> list["PaymentUnit"]:
        """Group a family's members into payment units, by marriage, under the household's rule.

        A married member who shares a waterfall with their spouse (when both are in the family; the household's rule,
        :meth:`Family.shares_waterfall <life_model.people.family.Family.shares_waterfall>`: ``shared_waterfall``, by
        default a couple shares one unless an election of a tax system covering them keeps their money apart) forms
        one unit with them; every other member is their own unit. Whoever died this year joins the unit of the spouse or
        heir who settles their final return (``Person.final_returns``), last; they pay no bills. Filing statuses are the tax
        systems' business: each groups a unit's members into filing units (``USTaxSystem.filing_units``: joint or
        separate, head of household, qualifying surviving spouse; a stub system files everyone individually).

        Raises:
            AssertionError: somebody would be in no unit or in two, and their bills be paid never or twice (a rule that
                answers differently for the two spouses).
        """
        units: list[PaymentUnit] = []
        seen = set()
        order = getattr(family, "withdrawal_order", None)
        floors = getattr(family, "withdrawal_floors", None)
        household_members = family.members
        for member in family.members:
            if member.unique_id in seen:
                continue
            spouse = member.spouse
            if spouse is not None and spouse in family.members and _shares_waterfall(family, member):
                units.append(
                    cls(
                        [member, spouse],
                        withdrawal_order=order,
                        withdrawal_floors=floors,
                        floor_members=household_members,
                        household=family,
                    )
                )
                seen.add(member.unique_id)
                seen.add(spouse.unique_id)
            else:
                units.append(
                    cls(
                        [member],
                        withdrawal_order=order,
                        withdrawal_floors=floors,
                        floor_members=household_members,
                        household=family,
                    )
                )
                seen.add(member.unique_id)
        for unit in units:
            unit.members.extend([d for member in unit.members for d in getattr(member, "final_returns", ())])
        _require_one_unit_each(units, household_members)
        return units

    #: ``TaxUnit``'s legacy name for :meth:`build`.
    build_units = build

    @classmethod
    def for_member(cls, person: "Person") -> "PaymentUnit":
        """The payment unit ``person`` belongs to this year (with their spouse when they pool their money).

        Mid-year purchases and other immediate payments go through this unit's :meth:`pay_bills`, so
        they draw on the same household waterfall as the month's bills.
        """
        family = getattr(person, "family", None)
        if family is not None and person in family.members:
            for unit in cls.build(family):
                if person in unit.members:
                    return unit
        return cls(
            [person],
            withdrawal_order=getattr(family, "withdrawal_order", None),
            withdrawal_floors=getattr(family, "withdrawal_floors", None),
            floor_members=None if family is None else family.members,
        )

    @property
    def living_members(self) -> "list[Person]":
        """Members still alive (a spouse who died this year is on the return but pays no bills)."""
        return [m for m in self.members if not m.is_deceased]

    @property
    def bank_account_balance(self) -> float:
        """Cash the unit's bills and taxes are paid from: every member's bank accounts except
        emergency reserves (which the waterfall's ``reserve`` step moves into a spending account), and the cash they
        hold outside any (:attr:`Person.cash`). In the payment
        currency: a bank in another currency counts at this month's rate."""
        model = self.members[0].model
        accounts = [a for a in self._unit_bank_accounts() if not getattr(a, "reserve", False)] + self._cash_held()
        if not model.multi_currency:
            return sum(self._usable(a) for a in accounts)
        target = self.currency
        fx = model.fx
        return sum(fx.convert(self._usable(a), _currency_of(a, target), target) for a in accounts)

    def _to_unit(self, amount: float, currency: str | None) -> float:
        """``amount`` of ``currency`` in the payment currency at this month's rate."""
        target = self.currency
        if currency is None or currency == target:
            return amount
        return self.members[0].model.fx.convert(amount, currency, target)

    def _in_bank_currency(self, amount: float, member: "Person") -> float:
        """``amount`` of the payment currency in that of the bank ``member``'s draws land in, at this month's rate."""
        if not member.model.multi_currency:
            return amount
        landing = _currency_of(member.cash_destination, self.currency)
        return amount if landing == self.currency else member.model.fx.convert(amount, self.currency, landing)

    def _out_of_bank_currency(self, amount: float, member: "Person") -> float:
        """The inverse of :meth:`_in_bank_currency`."""
        if not member.model.multi_currency:
            return amount
        return self._to_unit(amount, _currency_of(member.cash_destination, self.currency))

    def _unit_bank_accounts(self) -> list:
        """Every member's bank accounts, with the joint accounts members hold with a spouse (on separate
        returns the spouse's unit can pay from a joint account too), each once."""
        seen: dict[int, object] = {}
        for member in self.members:
            for account in (*member.bank_accounts, *member.joint_bank_accounts):
                seen.setdefault(id(account), account)
        return list(seen.values())

    def _usable(self, account) -> float:
        """What the unit can take from ``account``: its balance, or the unit's share of it while units that can use the
        same account settle together."""
        share = self._shares.get(account)
        return account.balance if share is None else min(account.balance, share)

    def _withdraw(self, account, amount: float) -> float:
        """Withdraw up to ``amount`` of what the unit can take from the bank ``account``."""
        share = self._shares.get(account)
        if share is None:
            return account.withdraw(amount)
        taken = account.withdraw(min(amount, share))
        self._shares[account] = share - taken
        return taken

    @contextmanager
    def _keeping_arrivals(self) -> "Iterator[None]":
        """What this unit's draws bring into an account it shares is this unit's."""
        before = [(account, account.balance) for account in self._shares]
        yield
        for account, balance in before:
            if account.balance > balance:
                self._shares[account] += account.balance - balance

    def _cash_held(self) -> list[Cash]:
        """The cash members hold outside any bank account, as accounts the unit pays from (none without any), by owner
        name, as bank accounts of one yield go."""
        return [Cash(member) for member in self._by_name() if member.cash > 0]

    def _by_name(self) -> "list[Person]":
        return sorted(self.members, key=lambda member: member.name)

    def _pocket(self) -> "Person":
        """Who gets as cash what the unit is paid when it has no bank account: the last living member by name, who is the
        last of them to pay (:meth:`_cash_held`), whichever of them heads the unit."""
        living = [member for member in self._by_name() if not member.is_deceased]
        return living[-1] if living else self.members[0]

    def withdraw_from_class(self, treatment_class: str, amount: float) -> float:
        """Withdraw ``amount`` (what should reach the banks, in the payment currency) from the members' money in
        ``treatment_class``, turn by turn (:meth:`_turns`),
        each member's accounts by rank (:func:`~life_model.account.classes.withdraw_from_class`). Returns the amount
        not withdrawn. This order is what the sizing of a tax-deferred draw predicts."""
        for member, steps in self._turns(treatment_class):
            if amount <= 0:
                break
            got = withdraw_from_class(member, treatment_class, self._in_bank_currency(amount, member), steps=steps)
            amount -= self._out_of_bank_currency(got, member)
        return amount

    def pay_bills(
        self,
        amount: float,
        *,
        kind: "FlowKind | str" = FlowKind.SPENDING,
        cause: str | None = None,
        sink: str | None = None,
        to_account=None,
        currency: str | None = None,
    ) -> float:
        """Pay ``amount`` now through the household waterfall. Returns the unpaid shortfall.

        The immediate-payment entry point (a home's down payment, an estate tax, any mid-year
        purchase): every member's bank first, then each later source of ``withdrawal_order`` raises
        only what is still unpaid. Gains, pre-tax distributions and penalties this creates are on the
        members' ledgers, so the year's settlement taxes them (and sizes any further draw for that
        tax). Year-end settlement funds its bills with the sized version of the same order.

        What is paid is posted to the ledger as ``kind`` (keyword-only), out to ``sink`` or, for a
        purchase of a household asset, into ``to_account``. The shortfall is not posted: a caller
        that carries it as debt books it with :meth:`Person.add_debt`.

        ``amount`` is in ``currency`` (default: ``to_account``'s, else the payment currency); in a multi-currency
        model the banks in that currency pay first, then the others, converted (:meth:`pay_from_banks`).
        """
        cause = cause or sink or "bill payment"
        post = {"kind": kind, "cause": cause, "sink": sink, "to_account": to_account}
        model = self.members[0].model
        if model.multi_currency:
            post["currency"] = currency = currency or _currency_of(to_account, self.currency)
        with model.ledger.caused_by(f"raise cash for {cause}"):
            remaining = self.pay_from_banks(amount, **post)
            for source in self.draw_order[1:]:
                if remaining <= 0:
                    break
                self._raise_cash(source, self._to_unit(remaining, currency), paying=currency)
                remaining = self.pay_from_banks(remaining, **post)
        return max(0.0, remaining)

    def _bank_accounts_in_draw_order(self) -> list:
        """Every member's bank accounts in the order the household draws them: lowest yield (APY)
        first, so the cash left over earns the most. Ties go by owner name, institution, account type
        and then the larger balance first, none of which depend on construction order or on which
        spouse heads the unit."""
        return self.in_draw_order(a for a in self._unit_bank_accounts() if not getattr(a, "reserve", False))

    @staticmethod
    def in_draw_order(accounts) -> list:
        """Bank ``accounts`` in the order of :meth:`_bank_accounts_in_draw_order`."""

        def key(account):
            return (account.annual_yield, account.person.name, account.company, account.type, -account.balance)

        return sorted(accounts, key=key)

    def _paying_accounts(self) -> list:
        """What a payment draws, in order: cash held outside a bank, then :meth:`_bank_accounts_in_draw_order`."""
        return [*self._cash_held(), *self._bank_accounts_in_draw_order()]

    def _reachable(self, member: "Person", accounts: str) -> list:
        """The joint accounts of ``member`` that are titled to a spouse outside the unit, of the person property
        ``accounts``: the member can use them too. (Titled to a spouse inside it, they are that member's.)"""
        spouse = getattr(member, "spouse", None)
        if spouse is None or any(spouse is one for one in self.members):
            return []
        return [account for account in getattr(spouse, accounts) if account.joint_owner is member]

    def _brokerage_of(self, member: "Person") -> list:
        """The brokerage accounts ``member``'s sales take, in order: those titled to them, then :meth:`_reachable`."""
        return [*member.brokerage_accounts, *self._reachable(member, "brokerage_accounts")]

    def _reserves_of(self, member: "Person") -> list:
        """The emergency-reserve bank accounts ``member`` draws, in order: those titled to them, then the joint ones
        titled to a spouse outside the unit."""
        accounts = [*member.bank_accounts, *self._reachable(member, "bank_accounts")]
        return [account for account in accounts if getattr(account, "reserve", False)]

    def _members_for(self, source: str) -> "list[Person]":
        """The order members are drawn in by a non-bank waterfall step (:func:`members_in_draw_order`)."""
        return members_in_draw_order(self.members, source)

    def _turns(self, source: str) -> list:
        """The ``(member, steps)`` turns of a step that draws kinded accounts: the members in order, after the money
        that is drawn first whoever holds it (:func:`~life_model.account.classes.draw_turns`)."""
        return draw_turns(self._members_for(source), source)

    def pay_from_banks(
        self, amount: float, *, kind=None, sink=None, to_account=None, cause=None, paid_from=None, currency=None
    ) -> float:
        """Pay ``amount`` from the unit's bank accounts in the order of :meth:`_paying_accounts`.
        Returns the shortfall. ``kind`` (with ``sink``/``to_account``, ``cause``) posts the payment
        to the ledger. Supply ``paid_from`` to accumulate actual draws for itemized bill postings.

        In a multi-currency model ``amount`` is in ``currency`` (default: the payment currency): each bank in
        another currency is converted at this month's rate net of the FX spread (it withdraws what converts into the
        amount still due). ``paid_from`` then maps each account to ``(amount covered in currency, amount withdrawn
        in its own)``."""
        model = self.members[0].model
        if model.multi_currency:
            return self._pay_from_banks_converting(
                amount,
                currency or self.currency,
                kind=kind,
                sink=sink,
                to_account=to_account,
                cause=cause,
                paid_from=paid_from,
            )
        for account in self._paying_accounts():
            if amount <= 0:
                return 0.0
            taken = self._withdraw(account, amount)
            amount -= taken
            holder = _holder(account)
            if paid_from is not None and taken > 0:
                paid_from[holder] = paid_from.get(holder, 0.0) + taken
            if kind is not None and taken > 0:
                model.ledger.post_transfer(
                    taken,
                    holder,
                    to_account,
                    kind,
                    sink=None if to_account is not None else (sink or cause),
                    cause=cause,
                    agent=account.person,
                )
        return amount

    def _pay_from_banks_converting(self, amount, currency, *, kind, sink, to_account, cause, paid_from) -> float:
        model = self.members[0].model
        fx = model.fx
        spread = 1 - fx.cost_pct / 100
        # The banks in the bill's currency pay first, each group in its draw order (lowest yield first); a bank in
        # another currency is converted for what is still due.
        accounts = sorted(self._paying_accounts(), key=lambda a: _currency_of(a, currency) != currency)
        for account in accounts:
            if amount <= 0:
                return 0.0
            own = _currency_of(account, currency)
            if own == currency:
                taken = self._withdraw(account, amount)
                covered = taken
            else:
                need = fx.convert(amount, currency, own) / spread
                taken = self._withdraw(account, need)
                covered = amount if taken >= need else fx.convert(taken * spread, own, currency)
            amount -= covered
            holder = _holder(account)
            if paid_from is not None and taken > 0:
                so_far = paid_from.get(holder, (0.0, 0.0))
                paid_from[holder] = (so_far[0] + covered, so_far[1] + taken)
            if kind is not None and taken > 0:
                model.ledger.post_transfer(
                    taken,
                    holder,
                    to_account,
                    kind,
                    sink=None if to_account is not None else (sink or cause),
                    cause=cause,
                    agent=account.person,
                    fx_cost=0.0 if own == currency else taken * fx.cost_pct / 100,
                )
        return amount

    def _payer_in(self, currency: str):
        """The fallback account for ``currency``'s unfunded amounts: the first bank in that currency in draw order,
        else :meth:`_payer_account`."""
        for account in self._bank_accounts_in_draw_order():
            if _currency_of(account, currency) == currency:
                return account
        return self._payer_account()

    def _pay_lines_converting(self, lines: "list[BillLine]", cause: str, debt_cause: str, *, raise_cash: bool) -> None:
        """:meth:`_paying_lines_converting`, from start to end."""
        for _ in self._paying_lines_converting(lines, cause, debt_cause, raise_cash=raise_cash):
            pass

    def _paying_lines_converting(
        self, lines: "list[BillLine]", cause: str, debt_cause: str, *, raise_cash: bool
    ) -> "Iterator[Draw]":
        """Pay ``lines`` in a multi-currency model, currency by currency: each currency's total from the
        banks in draw order, a bank in another currency converted; when ``raise_cash``, each later source of the
        waterfall raises what is still unpaid (in the payment currency). A currency whose lines net to a refund is
        deposited in a bank in that currency (the highest-yield one; else the highest-yield bank, converted). Each
        line is posted from the accounts that funded it; a shortfall becomes debt on the head. Yields before each draw
        (:class:`Draw`)."""
        model = self.members[0].model
        ledger = model.ledger
        totals: dict[str, float] = {}
        for line in lines:
            if line.from_account is None and line.source is None:
                code = line.currency or self.currency
                totals[code] = totals.get(code, 0.0) + line.amount
        funding: dict[str, deque] = {}
        payers: dict[str, object] = {}
        shortfalls: dict[str, float] = {}
        for order, (code, total) in enumerate(totals.items()):
            if total < 0:
                accounts = self._bank_accounts_in_draw_order()
                mine = [a for a in accounts if _currency_of(a, code) == code]
                target = mine[-1] if mine else (accounts[-1] if accounts else None)
                if target is None:
                    payers[code] = self._payer_account()
                    self._pocket().receive_cash(-total, source="refundable tax credits", post=False)
                    continue
                payers[code] = target
                # What the currency's lines post from the bank: a refund line arriving in another currency is
                # converted net of the spread (an inflow), a charge grossed up for it.
                target.balance -= sum(
                    _received_for(model, target, line.amount, code)
                    if line.amount < 0
                    else _source_for(model, target, line.amount, code)
                    for line in lines
                    if line.from_account is None and line.source is None and (line.currency or self.currency) == code
                )
                continue
            paid_from: dict = {}
            with ledger.caused_by(cause):
                remaining = self.pay_from_banks(total, currency=code, paid_from=paid_from)
            if raise_cash:
                for step, source in enumerate(self.draw_order[1:], 1):
                    if remaining < 0.005:
                        break
                    yield Draw(source, (order, step), self._to_unit(remaining, code))
                    with ledger.caused_by(cause):
                        self._raise_cash(source, self._to_unit(remaining, code), paying=code)
                        remaining = self.pay_from_banks(remaining, currency=code, paid_from=paid_from)
            funding[code] = deque(
                (account, covered, taken / covered if covered else 1.0)
                for account, (covered, taken) in paid_from.items()
            )
            payers[code] = self._payer_in(code)
            shortfalls[code] = round_money(max(0.0, remaining))
        for line in lines:
            code = line.currency or self.currency
            line.post_converted(ledger, payers.get(code) or self._payer_in(code), funding.get(code), code)
        head = self.members[0]
        for code, shortfall in shortfalls.items():
            if shortfall > 0:
                payer = payers[code]
                owed = _source_for(model, payer, shortfall, code)
                head.add_debt(
                    ledger.source_amount_for(owed, debt_label(head), payer), to_account=payer, cause=debt_cause
                )

    def _payer_account(self):
        """The fallback cash account for unfunded amounts and single-account settlements."""
        accounts = self._bank_accounts_in_draw_order()
        if accounts:
            return accounts[0]
        return self._pocket().cash_destination

    @classmethod
    def allocate_floor_budgets(cls, units: "list[PaymentUnit]") -> None:
        """Partition each household withdrawal floor across ``units`` in proportion to each unit's
        balance in that source (:meth:`_source_value`) so settlement order does not change which unit gets the spare."""
        if len(units) <= 1 or not units[0]._floors:
            return
        floors = units[0]._floors
        allocated: list[dict[str, float]] = [{} for _ in units]
        for source, floor in floors.items():
            balances = [math.fsum(cls._source_value(m, source) for m in unit.members) for unit in units]
            total = math.fsum(balances)
            for unit_floors, unit_balance in zip(allocated, balances, strict=True):
                unit_floors[source] = unit_balance if total <= floor else floor * (unit_balance / total)
        for unit, unit_floors in zip(units, allocated, strict=True):
            unit._allocated_floors = unit_floors

    def _available_for(self, source: str) -> float | None:
        """Maximum the waterfall may draw from ``source`` above its floor, or None when uncapped. The floor and what is
        held against it (:meth:`_source_value`) are in the reporting currency, the answer in the payment currency."""
        key = _floor_key(source)
        if self._allocated_floors is not None:
            floor = self._allocated_floors.get(key)
            if floor is None:
                return None
            spare = math.fsum(self._source_value(member, source) for member in self.members) - floor
            return 0.0 if spare < 0.005 else self._from_reporting(spare)
        floor = self._floors.get(key, 0.0)
        if floor <= 0:
            return None
        members = self._floor_members if self._floor_members is not None else self.members
        spare = math.fsum(self._source_value(member, source) for member in members) - floor
        return 0.0 if spare < 0.005 else self._from_reporting(spare)

    def drawable(self) -> float:
        """What the waterfall can draw to pay a bill, in the payment currency: the banks and cash, and each later source
        above its floor, less what redeeming fixed income early forfeits, with the joint accounts titled to a spouse
        outside the unit. The tax a draw brings is not taken off."""
        total = self.bank_account_balance
        # The two tax-free steps draw one balance, under one floor.
        for source in dict.fromkeys(_floor_key(source) for source in self.draw_order[1:]):
            held = self._from_reporting(math.fsum(self._held_by(member, source) for member in self.members))
            if source in ("fixed_income", "reserve"):
                with preserved_income(self.members):
                    total += self._preview_redemption(source, held)
                continue
            most = self._available_for(source)
            total += held if most is None else min(held, most)
        return total

    @classmethod
    def drawable_by(cls, person: "Person", currency: str | None = None) -> float:
        """:meth:`drawable` for ``person``'s unit of this month, under its part of the household's floors
        (:meth:`allocate_floor_budgets`), in ``currency`` (the person's by default)."""
        units = cls.build(person.family)
        cls.allocate_floor_budgets(units)
        unit = next(unit for unit in units if person in unit.members)
        amount = unit.drawable()
        if not person.model.multi_currency:
            return amount
        return person.model.fx.convert(amount, unit.currency, currency or person.currency)

    def _from_reporting(self, amount: float) -> float:
        """``amount`` of the reporting currency in the payment currency at this month's rate."""
        model = self.members[0].model
        return self._to_unit(amount, model.reporting_currency) if model.multi_currency else amount

    def _kept(self, landing: str | None, paying: str | None) -> float:
        """What is left of money in a bank in ``landing`` once it has paid a bill in ``paying``, as a fraction: less the FX
        spread when the two differ (1.0 when either is None)."""
        if landing is None or paying is None or landing == paying:
            return 1.0
        return 1 - self.members[0].model.fx.cost_pct / 100

    def _raise_cash(self, source: str, amount: float, *, surplus: float = 0.0, paying: str | None = None) -> float:
        """Move up to ``amount`` from ``source`` (a non-bank waterfall step) into members' banks,
        posting whatever the draw makes taxable. Unsized: the caller accounts for any tax (and says what
        ``surplus`` a sized draw leaves). ``paying``: the currency of the bill it is to pay; what lands in a bank in
        another one is raised with the FX spread that paying from it costs. Returns the amount raised, without that."""
        if source == "taxable":
            return self._raise_by_sale(amount, surplus=surplus, paying=paying)
        available = self._available_for(source)
        if source == "reserve":
            available = self._available_reserves(available)
        if available is not None:
            amount = min(amount, available)
            if amount < 0.005:
                return 0.0
        before = self._source_balances(source)
        raised = 0.0
        remaining_reduction = available
        model = self.members[0].model
        multi = model.multi_currency
        kinded = source in ("tax_deferred", "tax_free_basis", "tax_free_earnings")
        with self._keeping_arrivals():
            for member, steps in self._turns(source) if kinded else [(m, None) for m in self._members_for(source)]:
                if raised >= amount or (remaining_reduction is not None and remaining_reduction < 0.005):
                    break
                want = amount - raised
                # A member's draws land in their own bank: in a multi-currency model, ask (and cap) in its currency.
                landing = _currency_of(member.cash_destination, self.currency) if multi else None
                most = remaining_reduction
                kept = self._kept(landing, paying)
                if kept != 1.0:
                    want = want / kept if most is None else min(want / kept, most)
                if landing is not None and landing != self.currency:
                    want = model.fx.convert(want, self.currency, landing)
                    most = None if most is None else model.fx.convert(most, self.currency, landing)
                got = 0.0
                if kinded:
                    if most is not None and multi:  # what arrives of the most that may leave the accounts
                        want = min(want, most * self._kept_of_draw(member, steps))
                    got = withdraw_from_class(member, source, want, steps=steps)
                elif source in ("fixed_income", "reserve"):
                    member_before = self._held_by(member, source)
                    if source == "fixed_income":
                        got = member.redeem_fixed_income(want, reserve=False, max_reduction=most)
                    else:
                        got = self._draw_reserves(member, want, most)
                    if remaining_reduction is not None:
                        taken = self._from_reporting(member_before - self._held_by(member, source))
                        remaining_reduction = max(0.0, remaining_reduction - taken)
                else:  # pragma: no cover - validated in __init__
                    raise ValueError(f"Unknown withdrawal source {source!r}")
                raised += got if landing is None else self._to_unit(got, landing) * kept
        self._log_draws(source, before, surplus=surplus)
        return raised

    def _raise_by_sale(self, amount: float, *, surplus: float = 0.0, paying: str | None = None) -> float:
        """:meth:`_raise_cash` from the members' brokerage accounts."""
        sellers = self._sellers()
        spare = self._available_for("taxable")
        if spare is not None:
            amount = min(amount, spare if sellers[0][1] is None else self._sale_value(sellers))
            if amount < 0.005:
                return 0.0
        before = self._source_balances("taxable")
        unsold = self._sell(amount, sellers, paying=paying)
        self._log_draws("taxable", before, surplus=surplus)
        return amount - unsold

    def _available_reserves(self, spare: float | None) -> float | None:
        """:meth:`_available_for` the ``reserve`` step (``spare``), with the unit's share of the reserves it can use beside
        another unit: the floors were taken into account when those were shared out."""
        if spare is None or not self._shares:
            return spare
        return spare + sum(
            self._to_unit(self._usable(account), account.currency)
            for member in self.members
            for account in self._reachable(member, "bank_accounts")
            if getattr(account, "reserve", False)
        )

    def _draw_reserves(self, member: "Person", amount: float, most: float | None) -> float:
        """:meth:`Person.draw_reserves` with the reserves ``member`` can use beside the unit's own, each up to the unit's
        share of it."""
        accounts = self._reserves_of(member)
        before = {account: account.balance for account in accounts if account in self._shares}
        limits = [(account, self._usable(account)) for account in accounts]
        got = member.draw_reserves(amount, max_reduction=most, accounts=limits)
        for account, balance in before.items():
            self._shares[account] -= balance - account.balance
        return got

    @staticmethod
    def _source_balance(member: "Person", source: str) -> float:
        """What ``member`` holds in a waterfall source or floor class (to measure what a step drew)."""
        if source == "taxable":
            return member.brokerage_balance
        if source == "tax_deferred":
            return class_balance(member, "tax_deferred")
        if source == "fixed_income":
            return member.fixed_income_balance(reserve=False)
        if source == "reserve":
            return member.reserve_bank_balance() + member.fixed_income_balance(reserve=True)
        return class_balance(member, "tax_free")

    @staticmethod
    def _source_value(member: "Person", source: str) -> float:
        """What ``member`` holds in a waterfall source, in the reporting currency at this month's rates (each account
        converted from its own currency): the measure of what a step drew for the draw events and tallies. The raw
        :meth:`_source_balance` in a one-currency model."""
        if not member.model.multi_currency:
            return PaymentUnit._source_balance(member, source)
        value = member.in_reporting
        if source == "taxable":
            return sum(value(a.balance, a.currency) for a in member.brokerage_accounts)
        if source == "tax_deferred":
            return class_value(member, "tax_deferred", value)
        if source in ("fixed_income", "reserve"):
            reserve = source == "reserve"
            held = [(h.redeemable, h.currency) for h in member.fixed_income_holdings if h.reserve == reserve]
            if reserve:
                held += [(a.balance, a.currency) for a in member.bank_accounts if getattr(a, "reserve", False)]
            return sum(value(balance, currency) for balance, currency in held)
        return class_value(member, "tax_free", value)

    def _held_by(self, member: "Person", source: str) -> float:
        """:meth:`_source_value`, with the joint accounts titled to a spouse outside the unit that ``member``'s draws
        reach."""
        held = self._source_value(member, source)
        if source in ("taxable", "reserve"):
            for account in self._reachable(member, "brokerage_accounts" if source == "taxable" else "bank_accounts"):
                if source == "taxable" or getattr(account, "reserve", False):
                    held += member.in_reporting(account.balance, account.currency)
        return held

    def _source_balances(self, source: str) -> dict[int, float]:
        """Each member's :meth:`_held_by` in ``source`` (the "before" a step's draw events compare against)."""
        return {m.unique_id: self._held_by(m, source) for m in self.members}

    def _log_draws(
        self, source: str, before: dict[int, float], *, target: float | None = None, surplus: float = 0.0
    ) -> None:
        """Log a typed event per member for what a waterfall step drew (a forced brokerage sale, a
        pre-tax withdrawal with the solver's target, or a Roth withdrawal), with the ledger's cause. A step whose
        draw had to leave cash in the bank (``surplus``: any smaller draw raised the tax by more than it saved; see
        :func:`_smallest_covering_draw`) records it on its first event."""
        model = self.members[0].model
        cause = model.ledger.current_cause or "pay bills"
        for member in self.members:
            drawn = before[member.unique_id] - self._held_by(member, source)
            if drawn < 0.005:
                continue
            details = {"target": target} if target is not None else {}
            if surplus > 0:
                details["surplus"] = surplus
                surplus = 0.0
            if source == "taxable":
                kind, accounts = EventKind.FORCED_SALE, self._brokerage_of(member)
            elif source == "tax_deferred":
                kind, accounts = EventKind.PRETAX_WITHDRAWAL, class_accounts(member, "tax_deferred")
            elif source in ("fixed_income", "reserve"):
                kind, accounts = EventKind.WITHDRAWAL, list(member.fixed_income_holdings)
            else:
                kind, accounts = EventKind.WITHDRAWAL, class_accounts(member, "tax_free")
            account = accounts[0] if len(accounts) == 1 else None
            if source == "taxable":
                member.stat_forced_sales += drawn
            elif source == "tax_deferred" and "stat_pretax_withdrawals" in member.STATS_OWNED:
                # A country's column (the U.S. ``Pre-tax Withdrawals``): reported while its pack is registered.
                member.stat_pretax_withdrawals += drawn
            # The event names the source by its legacy name (``brokerage``, ``pretax``, ...), as the outputs do.
            model.event_log.add(
                Event(
                    kind,
                    person=member,
                    amount=drawn,
                    account=account,
                    cause=cause,
                    source=legacy_source_name(source),
                    **details,
                )
            )

    def _fund_bills(self, bills: float) -> None:
        """Move enough money into the members' banks to pay ``bills`` + the year's taxes, walking
        ``withdrawal_order``. The tax systems figure the final returns next (:meth:`settle_year`).

        Taxable steps are sized against the tax they trigger (brokerage: the gains; pre-tax: the
        ordinary income and early-withdrawal penalty); tax-free Roth steps move exactly the
        remaining gap. The year's gains and losses are netted once, after the last step, because any step can
        realize some (a bond fund held as a reserve is sold last); until then every step is sized on
        the tax with that netting previewed (:meth:`TaxCoordinator.tax_with
        <life_model.tax_coordinator.TaxCoordinator.tax_with>`).
        """
        self._raise_for_bills(bills)
        self.coordinator.realize_gains()

    def _raise_for_bills(self, bills: float) -> None:
        """The draws of :meth:`_fund_bills`."""
        for source in self.draw_order[1:]:
            self._raise_from(source, bills)

    def _raise_from(self, source: str, bills: float) -> None:
        """The draw of :meth:`_fund_bills` from ``source``."""
        if source == "taxable":
            self._sell_sized(*self._size_sale(bills))
            return
        if source == "tax_deferred":
            # Size and perform any tax-deferred withdrawal against the tax and penalty it triggers.
            available = self._available_for("tax_deferred")
            if available is not None and self.members[0].model.multi_currency:  # what arrives of it
                available *= min(self._kept_of_draw(member, steps) for member, steps in self._turns("tax_deferred"))
            if available is None or available > 0:
                gross, surplus = self._size_tax_deferred_draw(bills, max_withdrawal=available)
                if gross > 0:
                    before = self._source_balances("tax_deferred")
                    with self._keeping_arrivals():
                        self.withdraw_from_class("tax_deferred", gross)
                    self._log_draws("tax_deferred", before, target=gross, surplus=surplus)
            return
        if source in ("fixed_income", "reserve"):
            amount, surplus = self._size_redemption(source, bills)
            if amount >= 0.005:
                self._raise_cash(source, amount, surplus=surplus)
        # What is still missing: a tax-free draw moves the gap; one that is itself taxable (non-qualified
        # Roth 401(k) earnings) raises the tax, so repeat until the gap closes or the source is exhausted.
        for _ in range(20):
            gap = self._required(source, bills)
            # Sub-cent gaps are fixed-point residue from the sized steps, not a real shortfall.
            if gap < 0.005 or self._raise_cash(source, gap) < 0.005:
                break

    @property
    def brokerage_balance(self) -> float:
        """Combined taxable brokerage balance across the unit's members."""
        return sum(m.brokerage_balance for m in self.members)

    def withdraw_from_brokerage_accounts(self, amount: float) -> float:
        """Sell ``amount`` from members' brokerage accounts (into the bank). Returns the unfilled
        remainder. Members are drained in canonical order (:meth:`_members_for`). ``amount`` is what should reach the
        banks, in the payment currency."""
        return self._sell(amount, self._sellers())

    def _sellers(self) -> "list[Seller]":
        """The members in the order they sell brokerage holdings, each with the accounts their sale takes and the most it
        may take from each, in the account's currency (:meth:`_brokerage_of`): None for all of those titled to them, whose
        total a floor caps."""
        members = self._members_for("taxable")
        spare = self._available_for("taxable")
        # A floor caps what is sold, and a sale can bring more than what it is to pay by the exchange's cost.
        capped = spare is not None and members[0].model.multi_currency and members[0].model.fx.cost_pct > 0
        if not capped and not any(
            account in self._shares or account.person is not member
            for member in members
            for account in self._brokerage_of(member)
        ):
            return [(member, None) for member in members]
        sellers: list[Seller] = []
        for member in members:
            parts = []
            for account in self._brokerage_of(member):
                most = self._usable(account)
                # The floors were taken into account when an account another unit holds the title of was shared out.
                if spare is not None and (account.person is member or account not in self._shares):
                    value = self._to_unit(most, account.currency)
                    if value > spare:
                        most *= spare / value
                    spare -= min(value, spare)
                if most > 0:
                    parts.append((account, most))
            sellers.append((member, parts))
        return sellers

    def _sell(self, amount: float, sellers: "list[Seller]", *, paying: str | None = None) -> float:
        """:meth:`withdraw_from_brokerage_accounts` by ``sellers``."""
        multi = self.members[0].model.multi_currency
        with self._keeping_arrivals():
            for member, parts in sellers:
                if amount <= 0:
                    break
                landing = _currency_of(member.cash_destination, self.currency) if multi else None
                kept = self._kept(landing, paying)
                wanted = self._in_bank_currency(amount if kept == 1.0 else amount / kept, member)
                if parts is None:
                    sold = member.withdraw_from_brokerage_accounts(wanted)
                else:
                    before = {account: account.balance for account, _ in parts if account in self._shares}
                    sold = member.withdraw_from_brokerage_accounts(wanted, accounts=parts)
                    for account, balance in before.items():
                        self._shares[account] -= balance - account.balance
                amount -= sold if landing is None else self._to_unit(sold, landing) * kept
        return amount

    def _value_to(self, member: "Person", parts: "list[tuple[Any, float]] | None") -> float:
        """What selling ``parts`` (``(account, amount)``; None: every brokerage account titled to ``member``) would bring
        into ``member``'s bank, in the payment currency."""
        model = member.model
        if not model.multi_currency:
            return member.brokerage_balance if parts is None else sum(most for _, most in parts)
        if parts is None:
            parts = [(account, account.balance) for account in member.brokerage_accounts]
        bank = member.cash_destination
        received = sum(model.ledger.received_for(most, account, bank) for account, most in parts)
        return self._to_unit(received, _currency_of(bank, self.currency))

    def _sale_value(self, sellers: "list[Seller]") -> float:
        """What everything ``sellers`` can sell would bring into their banks, in the payment currency."""
        return sum(self._value_to(member, parts) for member, parts in sellers)

    def _prospective_sales(
        self, gross: float, sellers: "list[Seller]"
    ) -> "list[tuple[Person, float, ProspectiveSale]]":
        """How a sale of ``gross`` divides among ``sellers``: each one's part, in the payment currency, and the sale."""
        from ..cross_border.accounts import ProspectiveSale

        sales = []
        remaining = gross
        for member, parts in sellers:
            take = min(max(remaining, 0.0), self._value_to(member, parts))
            sales.append((member, take, ProspectiveSale(member, self._in_bank_currency(take, member), parts)))
            remaining -= take
        return sales

    def _required(
        self,
        source: str,
        bills: float,
        entries=(),
        *,
        gross: float = 0.0,
        withheld: float = 0.0,
        bank: float | None = None,
    ) -> float:
        """What a draw from ``source`` has to bring into the banks so that they cover ``bills`` and the year's tax with the
        ``entries`` it books (less the tax ``withheld`` from it): negative when they hold more. ``bank``: what they hold now,
        when it is known.

        When the exchange costs something, paying from a bank in another currency than the tax's does too, so the answer
        depends on where the money is: it is figured by paying each system's tax from the banks, with the ``gross`` of the
        draw being sized in the bank it would land in."""
        model = self.members[0].model
        if not model.multi_currency or model.fx.cost_pct == 0:
            bank = self.bank_account_balance if bank is None else bank
            return bills + self.coordinator.tax_with(entries) - withheld - bank
        taxes: dict[str, float] = {}
        self.coordinator.tax_with(entries, by_currency=taxes)
        taxes[self.currency] = taxes.get(self.currency, 0.0) + bills - withheld
        fx, kept = model.fx, 1 - model.fx.cost_pct / 100
        held: dict[str, float] = {}
        for account in self._paying_accounts():
            currency = _currency_of(account, self.currency)
            held[currency] = held.get(currency, 0.0) + self._usable(account)
        landing = _currency_of(self._members_for(source)[0].cash_destination, self.currency)
        held[landing] = held.get(landing, 0.0) + fx.convert(gross, self.currency, landing)
        lacking = 0.0
        for code, due in taxes.items():
            if due <= 0:
                held[code] = held.get(code, 0.0) - due  # a refund
                continue
            paid = min(due, held.get(code, 0.0))
            if paid > 0:
                held[code] -= paid
            due -= paid
            for currency, amount in list(held.items()):
                if due > 0 and currency != code and amount > 0:
                    taken = min(amount, fx.convert(due, code, currency) / kept)
                    held[currency] -= taken
                    due = max(0.0, due - fx.convert(taken * kept, currency, code))
            if due >= _SIZING_TOLERANCE:  # less is float residue
                lacking += self._to_unit(due, code) / self._kept(landing, code)
        return gross + (lacking or -sum(self._to_unit(amount, currency) for currency, amount in held.items()))

    def _sale_entries(self, gross: float, sellers: "list[Seller]") -> list:
        """The hypothetical entries of a sale of ``gross`` (:meth:`_taxes_with_sale`)."""
        multi = self.members[0].model.multi_currency
        currency = self.currency if multi else None
        entries = []
        for member, take, sale in self._prospective_sales(gross, sellers):
            # A system with its own record of basis figures the gain on the accounts sold from it (the entry's origin).
            if multi or sale.accounts is not None:
                long_term, short_term = self._gains_of(sale)
            else:
                long_term, short_term = member.preview_brokerage_gain(take, self.members) if take > 0 else (0.0, 0.0)
            entries += _gain_entries(member, long_term, short_term, currency, sale)
        return entries + self._expected_gains

    def _taxes_with_sale(self, gross: float, sellers: "list[Seller] | None" = None) -> float:
        """Total taxes due if ``gross`` of brokerage were sold now, after the year's capital-gain netting.

        Each member's share of the sale (in :meth:`withdraw_from_brokerage_accounts`' member order) is previewed
        as long- and short-term gain entries and taxed through the coordinator
        (:meth:`~life_model.tax_coordinator.TaxCoordinator.tax_with`). The U.S. system nets the previewed gains
        as settlement will net them when that netting would change anything
        (``USFilingUnit.taxes_with_sale``). In a multi-currency model the gains are those of the parts the sale takes
        (:meth:`_gains_of`), in the payment currency.
        """
        return self.coordinator.tax_with(self._sale_entries(gross, self._sellers() if sellers is None else sellers))

    def expect_gains_of(self, others: "list[tuple[PaymentUnit, float, list[Seller]]]") -> None:
        """Size this unit's sale with what the sales the ``others`` plan (each unit with the gross and its sellers) would
        book for this unit's members: their part of the gain on a joint account."""
        currency = self.currency if self.members[0].model.multi_currency else None
        self._expected_gains = []
        for other, gross, sellers in others:
            for _, _, sale in other._prospective_sales(gross, sellers):
                for account, amount in sale.parts():
                    for owner, _ in account.income_owners():
                        if owner in self.members and owner not in other.members:
                            one = type(sale)(account.person, amount, [(account, amount)], exact=True)
                            self._expected_gains += _gain_entries(owner, *self._gains_of(one, of=owner), currency, one)

    def _gains_of(self, sale: "ProspectiveSale", of: "Person | None" = None) -> "tuple[float, float]":
        """The members' (or only ``of``'s) ``(long_term, short_term)`` gains on ``sale``, in the payment currency: on each
        account's part, by its own lots, converted from its currency (half of a joint account's when its other owner is not
        in the unit)."""
        owners = self.members if of is None else [of]
        long_term = short_term = 0.0
        for account, amount in sale.parts():
            lot_long, lot_short = account.preview_gain(amount)
            share = sum(part for owner, part in account.income_owners() if owner in owners)
            long_term += self._to_unit(lot_long * share, account.currency)
            short_term += self._to_unit(lot_short * share, account.currency)
        return long_term, short_term

    def _reimburse_medical(self, bills: float) -> None:
        """When bills exceed the bank, first let each involved country's health system pay this year's medical costs
        tax-free (:meth:`~life_model.health_system.HealthSystem.reimburse_medical`; the U.S.: from HSAs), in registry
        order. That money is the cheapest to spend: it comes before brokerage sales and pre-tax withdrawals."""
        shortfall = bills - self.bank_account_balance
        if shortfall <= 0:
            return
        from ..countries import known_countries
        from ..health_system import health_system_for

        involved = self.members[0].model.countries
        for country in known_countries():
            if shortfall <= 0:
                break
            if country.code in involved:
                shortfall -= health_system_for(country.code).reimburse_medical(self, shortfall)

    def _size_sale(self, bills: float, sellers: "list[Seller] | None" = None) -> "tuple[float, float]":
        """The taxable brokerage to sell to cover ``bills`` + the tax the sale triggers, before any
        retirement account is touched, with its surplus (see :func:`_smallest_covering_draw`; 0 when the
        fixed point converges). Nothing is sold.

        The gross to sell is fixed-point sized against a *preview* of the capital gains the sale
        would realize, so the account is sold exactly once: ``gross = bills +
        taxes(gains(gross)) - bank``, capped at what the brokerage accounts would bring. Because the
        marginal rate is below 100% the map is a contraction and converges quickly. Where more income lowers the
        tax the iteration can cycle instead, and the sale is the smallest that covers its need. When the
        brokerage can't cover the whole shortfall it is fully drained and the residual is left for
        the pre-tax 401k solve that follows.

        Gains are netted (losses, prior-year carryforwards) only after the sale, so the tax estimate
        previews that netting (:meth:`_taxes_with_sale`); settled taxes are always computed from
        the real post-sale ledger.
        """
        sellers = self._sellers() if sellers is None else sellers
        spare = self._available_for("taxable")
        available = self._sale_value(sellers)
        if spare is not None and sellers[0][1] is None:
            available = min(spare, available)
        if available <= 0:
            return 0.0, 0.0
        bank = self.bank_account_balance

        def need(gross: float) -> float:
            entries = self._sale_entries(gross, sellers)
            return min(available, max(0.0, self._required("taxable", bills, entries, gross=gross, bank=bank)))

        gross, surplus = _covering_draw(need)
        if gross > 0:
            # Round the draw up to the cent (capped at the balance) so floating-point residue in
            # the tax fixed point can't leak a sub-cent shortfall into the 401k when the brokerage
            # alone can cover the year. The at-most-one-cent over-draw simply stays in the bank.
            gross = min(available, math.ceil(gross * 100) / 100)
        return gross, surplus

    def _sell_sized(self, gross: float, surplus: float) -> None:
        """Make the sale :meth:`_size_sale` sized."""
        before = self._source_balances("taxable")
        if gross > 0:
            self.withdraw_from_brokerage_accounts(gross)
        self._log_draws("taxable", before, surplus=surplus)

    def _size_redemption(self, source: str, bills: float) -> "tuple[float, float]":
        """The cash to ask of the fixed-income holdings of ``source`` (after a reserve's bank accounts) so that the
        banks cover ``bills`` and the year's tax, with its surplus (:func:`_covering_draw`). What a redemption books
        moves the tax either way: a fund's gain and deferred interest raise it, a fund's loss and the interest a CD
        forfeits lower it. The redemption itself takes the forfeited interest off the holdings on top of the cash.
        No money moves."""
        reserve = source == "reserve"
        spare = self._available_for(source)
        if reserve:
            spare = self._available_reserves(spare)
        available = sum(
            self._to_unit(h.redeemable, h.currency)
            for m in self.members
            for h in m.fixed_income_holdings
            if h.reserve == reserve
        )
        if available <= 0:
            return 0.0, 0.0
        if reserve:
            available += sum(
                self._to_unit(self._usable(a), a.currency) for m in self.members for a in self._reserves_of(m)
            )
        if spare is not None:
            available = min(available, spare)
        bank = self.bank_account_balance

        def need(gross: float) -> float:
            with preserved_income(self.members):
                raised = self._preview_redemption(source, gross) if gross > 0 else 0.0
                required = self._required(source, bills, gross=raised, bank=bank)
            # Holdings that run out raise less than they are asked for: then everything they have is needed.
            return min(available, max(0.0, required + (gross - raised)))

        return _covering_draw(need)

    def _preview_redemption(self, source: str, amount: float) -> float:
        """The cash :meth:`_raise_cash` of ``amount`` would raise from ``source``, booking the income on the members'
        ledgers (:meth:`Person.preview_redemption <life_model.people.person.Person.preview_redemption>`)."""
        reserve = source == "reserve"
        room = self._available_for(source)
        if reserve:
            room = self._available_reserves(room)
        raised = 0.0
        for member in self._members_for(source):
            if raised >= amount or (room is not None and room < 0.005):
                break
            landing = _currency_of(member.cash_destination, self.currency)
            fx = self.members[0].model.fx
            want = fx.convert(amount - raised, self.currency, landing)
            most = None if room is None else fx.convert(room, self.currency, landing)
            got = 0.0
            if reserve:
                primary = member.primary_bank_account
                held = sum(
                    self.members[0].model.ledger.received_for(self._usable(a), a, member.cash_destination)
                    for a in self._reserves_of(member)
                    if a is not primary
                )
                got = min(want, held) if most is None else min(want, held, most)
                most = None if most is None else most - got
            if want > got:
                cash, taken = member.preview_redemption(want - got, reserve=reserve, max_reduction=most)
                got += cash
                most = None if most is None else most - taken
            raised += self._to_unit(got, landing)
            room = None if most is None else self._to_unit(most, landing)
        return raised

    # ------------------------------------------------------------------
    # Monthly bills
    # ------------------------------------------------------------------

    def _carried_debt_lines(self, interest_by_member: dict[int, float]) -> "tuple[list[BillLine], float]":
        """Unpaid bills carried as debt are repaid with this month's bills, after a month of interest
        (credit-card-like by default): unpaid bills are a real liability, not a free loan. Removes the
        amount now due from each member's debt (whatever can't be paid is borrowed again)."""
        rate = self.members[0].model.base_config.debt.effective_unpaid_balance_interest_rate / 100 / 12
        lines: list[BillLine] = []
        total = 0.0
        for member in self.members:
            due = member.debt_due_this_month
            if not due:
                continue
            interest = due * rate
            interest_by_member[member.unique_id] = interest_by_member.get(member.unique_id, 0.0) + member.in_reporting(
                interest, member.currency
            )
            carried = due + interest
            total += carried
            lines.append(
                BillLine(
                    carried,
                    FlowKind.DEBT_SERVICE,
                    member,
                    "repay unpaid bills",
                    to_account=debt_label(member),
                    currency=member.currency,
                )
            )
            lines.append(
                BillLine(
                    interest,
                    FlowKind.DEBT_SERVICE,
                    member,
                    "interest on unpaid bills",
                    from_account=debt_label(member),
                    sink="interest on unpaid bills",
                )
            )
            member.debt = snap_money(member.debt - due)
        return lines, total

    def _spending_lines(self, spending_by_member: dict[int, float]) -> "tuple[list[BillLine], float]":
        """This month's living spending (a twelfth of the base) and one-time expenses, by category."""
        lines: list[BillLine] = []
        total = 0.0
        for member in self.living_members:
            currency = _currency_of(member.spending, member.currency)
            month = member.spending.take_month_lines()
            amount = sum(month.values())
            spending_by_member[member.unique_id] = spending_by_member.get(member.unique_id, 0.0) + member.in_reporting(
                amount, currency
            )
            # Cards that take a share of the month's spending are charged; the rest is a bill.
            charged = 0.0
            for card in member.credit_cards:
                take = card.spending_charge(amount - charged)
                if take > 0 and card.charge(take, post=False, grace=True):
                    charged += take
                    lines.append(
                        BillLine(
                            take,
                            FlowKind.SPENDING,
                            member,
                            f"charged to {card.name}",
                            from_account=card,
                            sink="living expenses",
                            currency=currency,
                        )
                    )
            share = 1 - charged / amount if amount > 0 else 1.0
            total += amount - charged
            for category, line_amount in month.items():
                kind = FlowKind.PREMIUM if category.endswith("premium") else FlowKind.SPENDING
                sink = "living expenses" if category == "base" else category.replace("_", " ")
                lines.append(BillLine(line_amount * share, kind, member, sink, sink=sink, currency=currency))
        return lines, total

    def _housing_and_debt_lines(
        self, housing_by_member: dict[int, float], interest_by_member: dict[int, float]
    ) -> "tuple[list[BillLine], float]":
        """This month's housing (home costs and a mortgage payment, rent) and personal-debt payments
        (car loans, credit cards, student loans: one payment each)."""
        lines: list[BillLine] = []
        total = 0.0
        multi = self.members[0].model.multi_currency
        for member in self.living_members:
            uid = member.unique_id
            housing = 0.0
            interest = 0.0
            # The stats' tallies, in the reporting currency (the same floats in a one-currency model).
            housing_stat = interest_stat = 0.0
            for home in member.homes:
                payment = home.make_monthly_payment()
                mortgage_interest = home.year_payment.get("mortgage_interest", 0.0)
                housing += payment
                interest += mortgage_interest
                if multi:
                    home_currency = _currency_of(home, member.currency)
                    housing_stat += member.in_reporting(payment, home_currency)
                    interest_stat += member.in_reporting(mortgage_interest, home_currency)
                lines.extend(self._housing_lines(member, home))
            for apartment in member.apartments:
                housing += apartment.monthly_rent
                if multi:
                    housing_stat += member.in_reporting(
                        apartment.monthly_rent, _currency_of(apartment, member.currency)
                    )
                rent = f"rent: {apartment.name}"
                lines.append(
                    BillLine(
                        apartment.monthly_rent,
                        FlowKind.HOUSING,
                        member,
                        rent,
                        sink=rent,
                        currency=_currency_of(apartment, member.currency),
                    )
                )
            debt_paid = 0.0
            for debt, paid, debt_interest, before, after in member.debt_service.service_month_detail():
                debt_paid += paid
                interest += debt_interest
                if multi:
                    interest_stat += member.in_reporting(debt_interest, _currency_of(debt, member.currency))
                lines.extend(_loan_lines(member, debt, paid, debt_interest, before, after, FlowKind.DEBT_SERVICE))
            if not multi:
                housing_stat, interest_stat = housing, interest
            housing_by_member[uid] = housing_by_member.get(uid, 0.0) + housing_stat
            interest_by_member[uid] = interest_by_member.get(uid, 0.0) + interest_stat
            total += housing + debt_paid
        return lines, total

    def settle_month(self) -> None:
        """Pay this month's bills (:meth:`paying_month`, from start to end)."""
        for _ in self.paying_month():
            pass

    def paying_month(self) -> "Iterator[Draw]":
        """Pay this month's bills (living spending, one-time expenses, housing, debt payments and
        repaying carried debt) through the household waterfall.

        Tax-free qualified HSA reimbursements of medical costs come first, then the members' banks,
        then each later source of ``withdrawal_order`` raises only what is still unpaid (unsized: the
        gains, distributions and penalties a draw creates are on the members' ledgers and are taxed
        when the year settles). Bill postings use the accounts that funded them. A shortfall
        becomes debt on the head, repaid (with interest) with next month's bills.

        Yields before the banks pay and before each later draw (:class:`Draw`), with nothing in between that reads or
        moves what another unit can use.
        """
        model = self.members[0].model
        model.paid_together.setdefault((model.year, model.month), []).append(
            tuple(member.unique_id for member in self.living_members)
        )
        spending_by_member: dict[int, float] = {}
        housing_by_member: dict[int, float] = {}
        interest_by_member: dict[int, float] = {}
        self._receive_refunds()
        if model.scheduled_benefits:
            self._receive_benefits()
        tax_lines, tax_payments = self._tax_payment_lines()
        debt_lines, carried = self._carried_debt_lines(interest_by_member)
        spending_lines, spending = self._spending_lines(spending_by_member)
        housing_lines, housing = self._housing_and_debt_lines(housing_by_member, interest_by_member)
        bill_lines = tax_lines + debt_lines + spending_lines + housing_lines
        bills = tax_payments + carried + spending + housing
        when = f"{model.year}-{model.month:02d}"
        multi, owed = model.multi_currency, bills > 0
        if multi and owed:
            bills = sum(self._to_unit(line.amount, line.currency) for line in bill_lines if line.from_account is None)
        yield Draw("cash", (-1, 0), max(0.0, bills))
        if owed:
            with self._keeping_arrivals():
                self._reimburse_medical(bills)
        cause, debt_cause = f"pay {when} bills", f"unpaid {when} bills"
        if multi:
            if owed:
                yield from self._paying_lines_converting(bill_lines, cause, debt_cause, raise_cash=True)
        elif bills > 0:
            paid_from: dict = {}
            with model.ledger.caused_by(cause):
                remaining = self.pay_from_banks(bills, paid_from=paid_from)
            for step, source in enumerate(self.draw_order[1:], 1):
                if remaining < 0.005:
                    break
                yield Draw(source, (0, step), remaining)
                with model.ledger.caused_by(cause):
                    self._raise_cash(source, remaining)
                    remaining = self.pay_from_banks(remaining, paid_from=paid_from)
            shortfall = round_money(max(0.0, remaining))
            payer = self._payer_account()
            # With one funding account, each bill stays one entry.
            funding = deque(paid_from.items()) if any(account is not payer for account in paid_from) else None
            for line in bill_lines:
                line.post(model.ledger, payer, funding=funding)
            self.members[0].add_debt(shortfall, to_account=payer, cause=debt_cause)
        for member in self.members:
            uid = member.unique_id
            member.stat_money_spent = snap_money(member.stat_money_spent + spending_by_member.get(uid, 0.0))
            member.stat_housing_costs = snap_money(member.stat_housing_costs + housing_by_member.get(uid, 0.0))
            member.stat_interest_paid = snap_money(member.stat_interest_paid + interest_by_member.get(uid, 0.0))

    # ------------------------------------------------------------------
    # Tax payments during the year
    # ------------------------------------------------------------------

    @property
    def pays_during_year(self) -> bool:
        """Whether the unit pays a tax system's tax as it goes (withholding or instalments,
        :meth:`TaxCoordinator.pays_during_year <life_model.tax_coordinator.TaxCoordinator.pays_during_year>`):
        each system's balance due or refund is then settled in its settlement month of the next year instead of
        in December."""
        return self.coordinator.pays_during_year()

    def _receive_refunds(self) -> None:
        """In each tax system's settlement month, last year's refunds on its returns arrive in the highest-yield
        bank (converted when the bank is in another currency)."""
        model = self.members[0].model
        month = model.month
        for system in involved_tax_systems(model):
            if system.calendar.settlement_month != month:
                continue
            for member in self.living_members:
                label = system.balance_labels(member)[1]
                refund = tax_balance(member, label)
                if refund <= 0:
                    continue
                accounts = self._bank_accounts_in_draw_order()
                holder = self._pocket()
                target = accounts[-1] if accounts else holder.cash_destination
                arrived = model.ledger.post_transfer(
                    refund,
                    label,
                    target,
                    FlowKind.TAX,
                    cause=f"{model.year - 1} tax refund",
                    agent=member,
                )
                if isinstance(target, str):
                    holder.cash += arrived
                else:
                    target.balance += arrived
                set_tax_balance(member, label, 0.0)

    def _receive_benefits(self) -> None:
        """This month's benefits the tax systems pay the members through their returns
        (``model.scheduled_benefits``), as a non-taxable benefit into the bank of whom the system says to pay
        (:meth:`~life_model.tax_system.TaxSystem.benefit_recipient`: the recipient, the surviving spouse of one who
        died, or nobody), in the system's currency (converted when the bank is in another). A payment is this
        unit's when its recipient is a member, or died married to one."""
        model = self.members[0].model
        when = (model.year, model.month)
        due = model.scheduled_benefits.get(when)
        if not due:
            return
        mine = {id(member) for member in self.members}
        kept = []
        for system, payment, recipient in due:
            late = recipient.is_deceased and id(getattr(recipient, "spouse", None)) in mine
            if id(recipient) not in mine and not late:
                kept.append((system, payment, recipient))
                continue
            choose = getattr(system, "benefit_recipient", None)
            payee = choose(payment, recipient, when) if choose is not None else recipient
            if payee is None or payee.is_deceased or payment.amount <= 0:
                continue
            payee.receive_cash(
                payment.amount,
                source=f"{system.country}: {payment.kind}",
                kind=FlowKind.BENEFIT,
                cause=f"{system.country} {payment.kind}",
                currency=system.currency,
            )
        if kept:
            model.scheduled_benefits[(model.year, model.month)] = kept
        else:
            del model.scheduled_benefits[(model.year, model.month)]

    def _tax_payment_lines(self) -> "tuple[list[BillLine], float]":
        """This month's tax payments, paid with the month's bills: in each tax system's settlement month the
        balance due on last year's return, then the instalments each system has due this month
        (:meth:`TaxSystem.instalments <life_model.tax_system.TaxSystem.instalments>`; the U.S.: April, June,
        September, and January's for the previous year)."""
        model = self.members[0].model
        year, month = model.year, model.month
        lines: list[BillLine] = []
        total = 0.0
        systems = involved_tax_systems(model)
        for system in systems:
            if system.calendar.settlement_month != month:
                continue
            for member in self.living_members:
                label = system.balance_labels(member)[0]
                owed = tax_balance(member, label)
                if owed > 0:
                    paid = self._in_payment_currency(owed, system.currency)
                    line_amount, currency = self._tax_line_amount(owed, paid, system)
                    lines.append(
                        BillLine(
                            line_amount,
                            FlowKind.TAX,
                            member,
                            f"{year - 1} balance due",
                            to_account=label,
                            on_post=_clear_balance(member, label, owed),
                            currency=currency,
                        )
                    )
                    total += paid
        for system in systems:
            if month not in system.calendar.instalment_months:
                continue
            if any(system.pays_instalments(member) for member in self.living_members):
                total += self._instalment_lines(system, lines)
        return lines, total

    def _instalment_lines(self, system, lines: "list[BillLine]") -> float:
        """Add ``system``'s instalments due this month to ``lines``; their total in the payment currency.

        An instalment for a tax year that has ended was accrued with that year's return: it pays the head's
        balance due on the return first and adds the rest to the refund; several such instalments, from any member,
        share the one balance. In the month the balance itself is settled there is none to add: the balance due already in
        ``lines`` is figured without the instalment, and the two together come to it. Any other is paid to the system."""
        model = self.members[0].model
        year, month = model.year, model.month
        head = self.members[0]
        due_label, refund_label = system.balance_labels(head)
        currency = self._tax_line_currency(system)
        settled = system.calendar.settlement_month == month
        # The balance due, less the instalments added here so far (a line clears its part only when it is posted).
        balance_left = max(0.0, tax_balance(head, due_label))

        def line_amount(amount: float) -> float:
            return amount if currency is not None else self._in_payment_currency(amount, system.currency)

        total = 0.0
        for unit in self.coordinator.filing_units(system.country):
            for instalment in system.instalments(unit, year, month):
                if settled and instalment.tax_year < year:
                    continue
                payer = instalment.member if instalment.member is not None else head
                amount = instalment.amount
                cause = instalment.description or f"{instalment.tax_year} {system.country} instalment"
                if instalment.tax_year < year:
                    owed_part = min(amount, balance_left)
                    balance_left = snap_money(balance_left - owed_part)
                    if owed_part > 0:
                        lines.append(
                            BillLine(
                                line_amount(owed_part),
                                FlowKind.TAX,
                                payer,
                                cause,
                                to_account=due_label,
                                on_post=_clear_balance(head, due_label, owed_part),
                                currency=currency,
                            )
                        )
                    if amount - owed_part > 0:
                        lines.append(
                            BillLine(
                                line_amount(amount - owed_part),
                                FlowKind.TAX,
                                payer,
                                cause,
                                to_account=refund_label,
                                on_post=_add_balance(head, refund_label, amount - owed_part),
                                currency=currency,
                            )
                        )
                else:
                    lines.append(
                        BillLine(
                            line_amount(amount),
                            FlowKind.TAX,
                            payer,
                            cause,
                            sink=instalment.sink or f"{system.country}: income tax instalment",
                            currency=currency,
                        )
                    )
                total += self._in_payment_currency(amount, system.currency)
        return total

    def _tax_line_amount(self, amount: float, paid: float, system) -> "tuple[float, str | None]":
        """A tax line's amount and currency: in a multi-currency model the system's own, else ``paid``
        (``amount`` in the payment currency)."""
        if self.members[0].model.multi_currency:
            return amount, system.currency
        return paid, None

    def _tax_line_currency(self, system) -> "str | None":
        return system.currency if self.members[0].model.multi_currency else None

    def _in_payment_currency(self, amount: float, currency: str) -> float:
        if currency == self.currency:
            return amount
        return self.coordinator.in_payment_currency(amount, currency)

    def expected_unpaid_tax(self, *, refresh_ledger: bool = False) -> float:
        """The tax this year's income so far still owes beyond what has been paid toward it, across every tax
        system (:meth:`TaxCoordinator.expected_unpaid_tax
        <life_model.tax_coordinator.TaxCoordinator.expected_unpaid_tax>`, a pure read unless ``refresh_ledger``).
        Optional payments funded from the bank hold this much back (see :mod:`life_model.policies`)."""
        return self.coordinator.expected_unpaid_tax(refresh_ledger=refresh_ledger)

    # ------------------------------------------------------------------
    # Year-end settlement
    # ------------------------------------------------------------------

    def _prepare_year_end(self) -> None:
        """The year's settlement-time adjustments, once, before anything is sized against the tax (the U.S.:
        half of self-employment tax, taxable dependent care benefits, the Form 8814 inclusion, the IRA and
        Roth phase-outs and the student loan interest deduction; countries/us/tax/household.py)."""
        if not self._prepared:
            self._prepared = True
            self.coordinator.prepare_year_end()

    def raise_for_tax(self, source: str) -> float:
        """Raise what the year's tax still needs from the waterfall ``source``, ahead of :meth:`settle_year`; what reached
        the unit's banks."""
        before = self.bank_account_balance
        with self._funding():
            self._raise_from(source, 0.0)
        return self.bank_account_balance - before

    def sell_for_tax(self, gross: float, surplus: float) -> None:
        """Make the brokerage sale sized for the year's tax (:meth:`_size_sale`), ahead of :meth:`settle_year`."""
        with self._funding():
            self._sell_sized(gross, surplus)

    def _funding(self):
        return self.members[0].model.ledger.caused_by(f"fund {self.members[0].model.year} taxes")

    def settle_year(self):
        """Settle the tax year for this unit (in December, after the month's bills): the year's
        taxes, from the year's income ledger, in every tax system taxing a member.

        The household waterfall (all banks, fixed income, all brokerage, unqualified Roth basis, tax-deferred,
        remaining Roth, emergency reserves) moves into the banks only what the taxes still need, each
        taxable step sized against the tax it triggers. Each system then records its returns and hands back
        its tax lines (:meth:`TaxCoordinator.settle <life_model.tax_coordinator.TaxCoordinator.settle>`). Tax
        postings use the accounts that funded them, falling back to :meth:`_payer_account` for unfunded
        amounts; a shortfall becomes debt.
        """
        for _ in self.settling_year():
            pass

    def settling_year(self) -> "Iterator[None]":
        """:meth:`settle_year`, stopping once when the year's returns are figured and recorded and before anything is paid or
        accrued for them, so that units that settle together can do each part in its own order."""
        model = self.members[0].model
        year = model.year
        coordinator = self.coordinator

        self._prepare_year_end()

        if self.pays_during_year:
            settlements = coordinator.settle(paid_as_you_go=True)
            yield
            self._accrue_returns(settlements, paid_as_you_go=True)
            return

        bills = 0.0
        if self._funded:
            coordinator.realize_gains()
        else:
            with self._funding():
                self._fund_bills(bills)

        # The year's returns, from exactly the taxes about to be paid and the ledger they came from.
        settlements = coordinator.settle(paid_as_you_go=False)
        yield
        bill_lines = [line for settlement in settlements for line in settlement.lines]
        if model.multi_currency:
            # Each system's lines are in its currency; pay them currency by currency.
            for settlement in settlements:
                for line in settlement.lines:
                    if line.currency is None:
                        line.currency = settlement.currency
            self._pay_lines_converting(bill_lines, f"pay {year} taxes", f"unpaid {year} taxes", raise_cash=False)
            _finish(settlements)
            return

        # Pay everything from the combined banks exactly once; a shortfall becomes new debt (every
        # source has already been drawn into the banks as far as it could be). Refundable credits
        # can make the net due negative (a refund): deposit it instead of "paying" a negative bill
        # (which would create negative debt).
        payer = self._payer_account()
        net_due = bills
        for settlement in settlements:
            net_due = net_due + coordinator.in_payment_currency(settlement.total, settlement.currency)
        paid_from: dict = {}
        if net_due >= 0:
            shortfall = round_money(max(0.0, self.pay_from_banks(net_due, paid_from=paid_from)))
            post_payer = payer
            # With one funding account, each tax line stays one entry.
            funding = deque(paid_from.items()) if any(account is not payer for account in paid_from) else None
        else:
            # The refund lands in the highest-yield bank (or, without one, in :meth:`_pocket`).
            accounts = self._bank_accounts_in_draw_order()
            if accounts:
                post_payer = accounts[-1]
                post_payer.balance += -net_due
            else:
                post_payer = payer
                self._pocket().receive_cash(-net_due, source="refundable tax credits", post=False)
            shortfall = 0.0
            funding = None
        for line in bill_lines:
            line.post(model.ledger, post_payer, funding=funding)
        self.members[0].add_debt(shortfall, to_account=payer, cause=f"unpaid {year} taxes")
        _finish(settlements)

    def settle_last_return(self) -> None:
        """Figure the year's returns now, at the death of a member with no one to inherit (the unit holds only people
        who died this year), and accrue the balance due or refund to the head, whose estate settles it
        (``Person._dissolve_estate``). There is no waterfall draw: nothing the estate sells to pay is income here."""
        self.coordinator.prepare_year_end()
        paid_as_you_go = self.pays_during_year
        if not paid_as_you_go:
            self.coordinator.realize_gains()
        self._accrue_returns(self.coordinator.settle(paid_as_you_go=paid_as_you_go), paid_as_you_go=paid_as_you_go)

    def _accrue_returns(self, settlements: list, *, paid_as_you_go: bool) -> None:
        """Accrue the year's returns (``settlements``): each system has figured its return without a waterfall
        draw (nothing is paid now) and handed back what is still owed on each of its lines, net of what was paid
        during the year. Each system's balance due (or refund) is accrued to the head's balance on that system's
        return (:meth:`TaxSystem.balance_labels <life_model.tax_system.TaxSystem.balance_labels>`, in its
        currency) and paid (received) in its settlement month of the next year."""
        from ..countries import get_country

        head = self.members[0]
        by_system: dict = {}
        for settlement in settlements:
            by_system.setdefault(settlement.system, []).extend(settlement.lines)
        for code, lines in by_system.items():
            if paid_as_you_go:
                # Remainders to the cent (withholding was computed exactly; float residue is not a balance).
                for line in lines:
                    line.amount = round(line.amount, 2)
            self._accrue(get_country(code).tax_system, head, lines)
        _finish(settlements)

    def _accrue(self, system, head: "Person", lines: "list[BillLine]") -> None:
        """Accrue ``system``'s remaining ``lines`` (in its currency) to ``head``'s balance on its return. The balance
        labels are in the system's currency; the person's own bare labels register none in a one-currency model."""
        model = self.members[0].model
        ledger = model.ledger
        lines = [line for line in lines if line.amount != 0.0]
        net = snap_money(sum(line.amount for line in lines))
        due_label, refund_label = system.balance_labels(head)
        label = due_label if net >= 0 else refund_label
        own = due_label == tax_due_label(head)
        currency = None if own and not model.multi_currency else system.currency
        what = "" if own else f"{system.country} "
        ledger.name_label(due_label, f"{head.name}'s {what}taxes owed", currency=currency)
        ledger.name_label(refund_label, f"{head.name}'s {what}tax refund due", currency=currency)
        for line in lines:
            line.from_account = label
            line.post(ledger, None)
        if net >= 0:
            set_tax_balance(head, due_label, tax_balance(head, due_label) + net)
        else:
            set_tax_balance(head, refund_label, tax_balance(head, refund_label) + -net)

    def _housing_lines(self, member: "Person", home) -> "list[BillLine]":
        """The ledger lines of a home's last payment (``home.year_payment``: a month's)."""
        lines = []
        payment = dict(home.year_payment)
        mortgage_paid = payment.pop("mortgage", 0.0)
        interest = payment.pop("mortgage_interest", 0.0)
        before = payment.pop("mortgage_principal_before", None)
        currency = _currency_of(home, member.currency)
        for name, amount in payment.items():
            sink = f"{name.replace('_', ' ')}: {home.name}"
            lines.append(BillLine(amount, FlowKind.HOUSING, member, sink, sink=sink, currency=currency))
        if home.mortgage is not None and before is not None:
            lines.extend(
                _loan_lines(
                    member,
                    home.mortgage,
                    mortgage_paid,
                    interest,
                    before,
                    home.mortgage.principal,
                    FlowKind.HOUSING,
                    name=f"mortgage on {home.name}",
                )
            )
        return lines

    def _size_gross_withdrawal(self, bills: float, *, max_withdrawal: float | None = None) -> float:
        """The pre-tax withdrawal needed to cover bills + taxes (:meth:`_size_tax_deferred_draw`'s draw)."""
        return self._size_tax_deferred_draw(bills, max_withdrawal=max_withdrawal)[0]

    def _size_tax_deferred_draw(self, bills: float, *, max_withdrawal: float | None = None) -> "tuple[float, float]":
        """Pure fixed-point solve for the pre-tax withdrawal needed to cover bills + taxes, with its surplus.

        Each step asks the coordinator for the year's tax with the entries the draw would book as hypothetical
        additions (:meth:`~life_model.tax_coordinator.TaxCoordinator.tax_with`): each account's kind and country with
        them, so every system taxing a member sizes its own tax, penalty and non-resident tax on them (the U.S. splits
        its early-withdrawal penalty across members in the order the draw takes them). Penalties scale linearly
        with the draw (the treatment's rate), so the map stays a contraction as long as marginal tax plus penalty
        stays below 100%. Where more income lowers the tax the iteration can cycle instead; the draw is then the
        smallest that covers its need, and the surplus the cash it leaves (:func:`_smallest_covering_draw`; 0 when
        the fixed point converges).

        Side-effect-free: computes the gross amount without moving any money.
        """
        bank = self.bank_account_balance
        coordinator = self.coordinator
        head = self.members[0]
        # One system filing every member on one return (every U.S. household) and a draw sized as plain pre-tax
        # income: one hypothetical entry naming the head, so the floats are the ones it always computed. Otherwise
        # each member's share of the draw is their own entries, so each system (filing members individually, say)
        # sees exactly its members' part, each account's part with its kind and country, and the sizing reads the
        # sum over every system taxing them.
        one_return = coordinator.single_return() and all(sizes_as_one_entry(member) for member in self.members)
        # In a model with more than one currency the draw is in the payment currency (what the banks receive).
        currency = self.currency if head.model.multi_currency else None

        def need(gross: float) -> float:
            if one_return:
                draw = IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, self._prospective_taxable(gross), currency=currency)
                required = self._required("tax_deferred", bills, ((head, draw),), gross=gross, bank=bank)
            else:
                entries = self._prospective_entries(gross)
                # Tax withheld from the draw is paid out of the draw itself (a registered account pays out what is
                # left after it), so the banks need not cover it.
                required = self._required(
                    "tax_deferred", bills, entries, gross=gross, withheld=self._withheld_from(entries), bank=bank
                )
            needed = max(0.0, required)
            if max_withdrawal is not None:
                needed = min(needed, max_withdrawal)
            return needed

        gross = 0.0
        iterates: list[tuple[float, float]] = []
        for _ in range(100):
            needed = need(gross)
            if abs(needed - gross) < _SIZING_TOLERANCE:
                return needed, 0.0
            iterates.append((gross, needed))
            gross = needed
        if abs(iterates[-1][1] - iterates[-1][0]) > _SIZING_CYCLE:
            found = _smallest_covering_draw(need, iterates)
            if found is not None:
                return found
        return gross, 0.0

    def _prospective_entries(self, gross: float) -> "list[tuple[Person, IncomeEntry]]":
        """The entries a tax-deferred draw of ``gross`` would book, as hypothetical additions, member by member in
        the order :meth:`withdraw_from_class` takes it (any part beyond every balance is the head's): each member's
        share of the plain pre-tax sources as one entry, in the payment currency in a multi-currency model (what the
        members' banks receive), and each other source's own entries
        (:func:`~life_model.account.classes.prospective_entries`)."""
        currency = self.currency if self.members[0].model.multi_currency else None
        entries = []
        remaining = beyond = gross  # (a member's accounts bring less than their balance when tax is withheld)
        for member, steps in self._turns("tax_deferred"):
            if remaining <= 0:
                break
            kept = self._kept_of_draw(member, steps)
            take = min(remaining, steps_balance(steps) * kept)
            entries.extend(prospective_entries(member, take / kept, currency=currency, steps=steps))
            remaining -= min(take, steps_arriving(steps, take / kept) * kept)
            beyond -= take
        if beyond > 0:
            entries.append((self.members[0], IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, beyond, currency=currency)))
        return entries

    def _kept_of_draw(self, member: "Person", steps: list) -> float:
        """What of a draw by ``steps`` reaches ``member``'s bank, as a fraction: less the FX spread when the bank is in
        another currency than the accounts."""
        if not member.model.multi_currency:
            return 1.0
        account = next((account for step in steps for account in step.accounts()), None)
        if account is None:
            return 1.0
        return self._kept(_currency_of(member.cash_destination, self.currency), account.currency)

    def _withheld_from(self, entries) -> float:
        """The tax withheld at payment from the prospective withdrawals ``entries`` would book, in the payment
        currency (each withdrawal once)."""
        from ..cross_border.accounts import ProspectiveWithdrawal

        withdrawals = {id(e.origin): e.origin for _, e in entries if isinstance(e.origin, ProspectiveWithdrawal)}
        return sum(self._to_unit(w.withheld, w.account.currency) for w in withdrawals.values() if w.withheld)

    def _prospective_taxable(self, gross: float) -> float:
        """The taxable income a pre-tax draw of ``gross`` would produce across the members, in the order
        :meth:`withdraw_from_class` takes it (``gross`` itself unless a source holds basis)."""
        taxable = 0.0
        remaining = gross
        for member, steps in self._turns("tax_deferred"):
            if remaining <= 0:
                break
            kept = self._kept_of_draw(member, steps)
            take = min(remaining, steps_balance(steps) * kept)
            taxable += prospective_taxable(member, take / kept, steps=steps)
            remaining -= take
        return taxable + max(0.0, remaining)


class BillLine:
    """One bill line, posted from the accounts funding it or the fallback payer.

    ``to_account`` makes it a transfer (a loan's principal, repaying carried debt), ``from_account``
    overrides the payer (a liability charged with capitalized interest), and a line with
    ``source`` is an inflow (a loan reduced by someone else).
    """

    __slots__ = (
        "amount",
        "cause",
        "currency",
        "from_account",
        "kind",
        "member",
        "on_post",
        "sink",
        "source",
        "to_account",
    )

    def __init__(
        self,
        amount,
        kind,
        member,
        cause,
        *,
        sink=None,
        to_account=None,
        from_account=None,
        source=None,
        on_post=None,
        currency=None,
    ):
        self.amount = amount
        #: The bill's currency: the spending's, the home's, the loan's, the tax system's; None is the
        #: payment unit's.
        self.currency = currency
        self.kind = kind
        self.member = member
        self.cause = cause
        self.sink = sink
        self.to_account = to_account
        self.from_account = from_account
        self.source = source
        #: Called after posting (a tax balance the payment settles).
        self.on_post = on_post

    def post(self, ledger, payer, *, funding=None) -> None:
        if self.on_post is not None:
            self.on_post()
        if self.source is not None:
            ledger.post(
                self.amount,
                self.kind,
                to_account=self.to_account,
                source=self.source,
                cause=self.cause,
                agent=self.member,
            )
            return
        if self.from_account is not None or funding is None or self.amount <= 0:
            self._post_cash(ledger, self.from_account if self.from_account is not None else payer, self.amount)
            return
        remaining = self.amount
        while remaining > 0 and funding:
            account, available = funding[0]
            # Fold differences smaller than half a cent into the current split.
            paid = remaining if remaining - available < 0.005 else available
            self._post_cash(ledger, account, paid)
            remaining -= paid
            if available - paid < 0.005:
                funding.popleft()
            else:
                funding[0] = (account, available - paid)
        if remaining > 0:
            # The unfunded portion uses the account paired with the new debt. Splits fold roundoff
            # above, so this is a real amount: a shortfall, or a line arriving after funding ran out.
            self._post_cash(ledger, payer, remaining)

    def post_converted(self, ledger, payer, funding, currency: str) -> None:
        """:meth:`post` in a multi-currency model: ``funding`` holds ``(account, covered in currency, withdrawn per
        unit covered)``, and an account in another currency than the line's posts what it withdrew for it (so a
        transfer's destination receives the line's amount after conversion). ``funding`` is None when the currency's
        lines net to a refund deposited in ``payer``."""
        if self.on_post is not None:
            self.on_post()
        if self.source is not None:
            ledger.post(
                self.amount,
                self.kind,
                to_account=self.to_account,
                source=self.source,
                cause=self.cause,
                agent=self.member,
            )
            return
        model = ledger.model
        if self.from_account is not None:
            self._post_cash(ledger, self.from_account, self.amount)
            return
        if self.amount < 0 and funding is None:
            # A refund line in a currency that nets to a refund: what arrives in the payer's currency, net of the
            # spread.
            self._post_converted_cash(
                ledger, payer, _received_for(model, payer, self.amount, currency), self.amount, currency
            )
            return
        if funding is None or self.amount <= 0:
            # A charge line in a currency that nets to a refund is grossed up for the spread; a refund line in a
            # currency that nets to a charge reduces what the banks converted for it, at the same rate.
            self._post_converted_cash(
                ledger, payer, _source_for(model, payer, self.amount, currency), self.amount, currency
            )
            return
        remaining = self.amount
        while remaining > 0 and funding:
            account, available, ratio = funding[0]
            paid = remaining if remaining - available < 0.005 else available
            self._post_converted_cash(ledger, account, paid if ratio == 1.0 else paid * ratio, paid, currency)
            remaining -= paid
            if available - paid < 0.005:
                funding.popleft()
            else:
                funding[0] = (account, available - paid, ratio)
        if remaining > 0:
            self._post_converted_cash(
                ledger, payer, _source_for(model, payer, remaining, currency), remaining, currency
            )

    def _post_converted_cash(self, ledger, account, amount: float, billed: float, currency: str) -> None:
        """Post the ``amount`` that ``account`` gave for ``billed`` of the line, in ``currency``: what it gave beyond that at
        the month's rate is the spread of the conversion."""
        fx, own = ledger.model.fx, _currency_of(account, currency)
        converts = fx.cost_pct and own != currency
        self._post_cash(ledger, account, amount, amount - fx.convert(billed, currency, own) if converts else 0.0)

    def _post_cash(self, ledger, account, amount: float, fx_cost: float = 0.0) -> None:
        ledger.post_transfer(
            amount,
            account,
            self.to_account,
            self.kind,
            sink=self.sink,
            cause=self.cause,
            agent=self.member,
            fx_cost=fx_cost,
        )


#: The old private name of :class:`BillLine`.
_BillLine = BillLine


def _loan_lines(
    member, loan, paid: float, interest: float, before: float, after: float, kind, name: str | None = None
) -> "list[BillLine]":
    """A loan's year: interest paid (out), principal paid (a transfer into the loan), and any change in
    the balance the payments don't explain: interest capitalized (more debt) or principal relief
    (an income-driven plan's match, forgiveness)."""
    name = name or getattr(loan, "name", None) or getattr(loan, "school_name", None) or type(loan).__name__
    principal_paid = paid - interest
    interest_sink = getattr(loan, "interest_sink", f"interest: {name}")
    currency = getattr(loan, "currency", None)
    lines = [
        BillLine(interest, kind, member, f"interest: {name}", sink=interest_sink, currency=currency),
        BillLine(principal_paid, kind, member, f"principal: {name}", to_account=loan, currency=currency),
    ]
    unexplained = after - (before - principal_paid)
    if unexplained > 0.005:
        lines.append(
            BillLine(
                unexplained,
                kind,
                member,
                f"interest capitalized: {name}",
                from_account=loan,
                sink=f"interest capitalized: {name}",
                currency=currency,
            )
        )
    elif unexplained < -0.005:
        lines.append(
            BillLine(
                -unexplained,
                FlowKind.BENEFIT,
                member,
                f"loan relief: {name}",
                to_account=loan,
                source="lender / loan program relief",
                currency=currency,
            )
        )
    return lines


def _gain_entries(owner, long_term: float, short_term: float, currency: str | None, sale) -> list:
    """The hypothetical entries of a previewed ``sale``'s gains for ``owner``."""
    return [
        (owner, IncomeEntry(IncomeType.LONG_TERM_CAPITAL_GAIN, long_term, currency=currency, origin=sale)),
        (owner, IncomeEntry(IncomeType.SHORT_TERM_CAPITAL_GAIN, short_term, currency=currency)),
    ]


def _holder(account):
    """What the ledger posts for ``account``: the account, or the label of cash held outside one."""
    return cash_label(account.person) if isinstance(account, Cash) else account


def _currency_of(account, default: str) -> str:
    """An account agent's currency (``default`` for a label or an agent without one)."""
    return getattr(account, "currency", None) or default


def _payer_currency(model, account, default: str) -> str:
    """The currency of the account or cash label a bill is posted from (``default`` when it has none)."""
    return (
        model.ledger.currency_of(account) if isinstance(account, str) else _currency_of(account, default)
    ) or default


def _source_for(model, account, amount: float, currency: str) -> float:
    """The amount of ``account``'s currency that converts (net of the FX spread) into ``amount`` of ``currency``."""
    own = _payer_currency(model, account, currency)
    if own == currency:
        return amount
    fx = model.fx
    return fx.convert(amount, currency, own) / (1 - fx.cost_pct / 100)


def _received_for(model, account, amount: float, currency: str) -> float:
    """``amount`` of ``currency`` arriving in ``account``, in its currency, net of the FX spread."""
    own = _payer_currency(model, account, currency)
    if own == currency:
        return amount
    fx = model.fx
    return fx.convert(amount, currency, own) * (1 - fx.cost_pct / 100)


def tax_due_label(person) -> str:
    """Label of a person's own balance due on a filed return (a liability): the return of the system whose returns
    answer to the two-part keys (``USTaxSystem.balance_labels``); other systems' carry their country code
    (``TaxDue:<id>:<cc>``)."""
    return f"TaxDue:{person.unique_id}"


def tax_refund_label(person) -> str:
    """Label of a person's own tax refund receivable (an asset), ``TaxRefund:<id>`` (see :func:`tax_due_label`)."""
    return f"TaxRefund:{person.unique_id}"


def _two_part_record(person, label: str, *, make: bool):
    """``(record, attribute)`` holding ``label``'s balance when it is one of the person's own two-part labels
    (:func:`tax_due_label`, :func:`tax_refund_label`) and a system answers to the two-part keys: the person's record
    for that system (:attr:`CountryProfile.taxes_owed`, ``tax_refund_due``; None without one when ``make`` is False).
    ``(None, None)`` for another system's label (``tax_balances``)."""
    if label.startswith("TaxDue:"):
        attribute, owner = "taxes_owed", label[7:]
    elif label.startswith("TaxRefund:"):
        attribute, owner = "tax_refund_due", label[10:]
    else:
        return None, None
    if owner != str(person.unique_id):
        return None, None
    code = legacy_return_system()
    if code is None:
        return None, None
    record = person._profiles.get(code)
    return (person.country_record(code, make=make) if record is None else record), attribute


def tax_balance(person, label: str) -> float:
    """``person``'s balance (positive) on tax balance label ``label``: a balance due or a refund receivable."""
    record, attribute = _two_part_record(person, label, make=False)
    if attribute is not None:
        return 0.0 if record is None else getattr(record, attribute)
    return person.tax_balances.get(label, 0.0)


def set_tax_balance(person, label: str, amount: float) -> None:
    """Set ``person``'s balance on tax balance label ``label`` (a zero balance on another system's label is dropped)."""
    record, attribute = _two_part_record(person, label, make=True)
    if attribute is not None:
        setattr(record, attribute, amount)
    elif amount:
        person.tax_balances[label] = amount
    else:
        person.tax_balances.pop(label, None)


def _clear_balance(person, label: str, amount: float):
    def apply() -> None:
        set_tax_balance(person, label, snap_money(tax_balance(person, label) - amount))

    return apply


def _add_balance(person, label: str, amount: float):
    def apply() -> None:
        set_tax_balance(person, label, snap_money(tax_balance(person, label) + amount))

    return apply


def _clear_owed(person, amount: float):
    """Clear ``amount`` of the person's own balance due (:func:`tax_due_label`) when posted."""
    return _clear_balance(person, tax_due_label(person), amount)


def _add_refund(person, amount: float):
    """Add ``amount`` to the person's own refund receivable (:func:`tax_refund_label`) when posted."""
    return _add_balance(person, tax_refund_label(person), amount)


def _finish(settlements) -> None:
    for settlement in settlements:
        if settlement.finish is not None:
            settlement.finish()


# A pack's legacy spellings on PaymentUnit (the U.S. ``agi()``, ``get_income_taxes_due()``, ...): its alias table.
accepts_aliases(PaymentUnit)
