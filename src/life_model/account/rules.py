# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Account kinds and their product rules.

An account's *kind* is a country's product: a U.S. traditional IRA, a Canadian TFSA. Each country declares its
kinds as :class:`AccountKind` ``(code, country, rules)``, and :class:`AccountRules` describes the product, not
its taxation:

* ``room``: the contribution room, one of four :class:`RoomModel`\\ s:

  - :class:`AnnualLimit`: a yearly limit with age catch-ups, shared by the kinds in one ``limit_group`` (the U.S.
    401(k), IRA and HSA);
  - :class:`EarnedIncomeRoom`: a percentage of the prior year's earned income up to a yearly maximum, with the
    unused room carried forward (the Canadian RRSP);
  - :class:`CumulativeRoom`: room that accrues each year the residence condition holds, carried forward, and
    restored by a withdrawal on the next January 1 (the TFSA);
  - :class:`AnnualAndLifetime`: a yearly limit inside a lifetime limit (the FHSA; the U.S. 529);

* ``eligibility``: whether the owner can contribute now, as an :class:`Eligibility` (age, residence, earned
  income in the country, an employer plan);
* ``required_withdrawals``: the minimum yearly withdrawal (:class:`RequiredWithdrawals`; the U.S. RMD table);
* ``conversions``: a forced change of kind at an age (:class:`Conversion`; an RRSP becomes a RRIF);
* ``successor``: what happens at the owner's death (:class:`Successor`);
* ``currencies``: the currencies the kind may hold.

How a kind is taxed is each tax system's answer, ``TaxSystem.treatment(kind, person, year)`` (an
:class:`~life_model.tax_system.AccountTreatment`); a product's penalty for an early or non-qualified withdrawal
belongs to the treatment.

A kind's per-person room lives in the owner's profile for the kind's country (``person.profile(cc).rooms``, a
:class:`RoomState` keyed by the room's ``limit_group`` or the kind's code), so it follows the person
across accounts and years. The U.S. classes keep their own per-account counters and read only the limits from
their rules (:mod:`life_model.countries.us.accounts`).

This module is neutral: it reaches a country only through the registry (:func:`account_kinds`).
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol, runtime_checkable

__all__ = [
    "ELIGIBLE",
    "ESTATE",
    "HEIRS_INCOME",
    "INHERITED",
    "ROLLOVER",
    "SUCCESSOR_HOLDER",
    "AccountKind",
    "AccountRules",
    "AnnualAndLifetime",
    "AnnualLimit",
    "CatchUp",
    "Conversion",
    "CumulativeRoom",
    "EarnedIncomeRoom",
    "Eligibility",
    "KindedAccount",
    "PayrollContribution",
    "RequiredWithdrawals",
    "RoomModel",
    "RoomState",
    "Successor",
    "Transfer",
    "UnknownAccountKindError",
    "account_kinds",
    "all_of",
    "always_eligible",
    "close_person_rooms",
    "find_kind",
    "kind_for",
    "min_age",
    "resident_in_year",
    "resident_of",
    "room_state",
    "track_excess",
]

#: A number, or ``(person, year) -> number``.
Amount = float | Callable[[Any, int], float]


def _value(amount: Any, person: Any, year: int) -> Any:
    return amount(person, year) if callable(amount) else amount


# --------------------------------------------------------------------------------------------------
# Eligibility
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Eligibility:
    """Whether the owner may contribute, and why not (``reason``, for an event or a validator message)."""

    eligible: bool = True
    reason: str | None = None

    def __bool__(self) -> bool:
        return self.eligible


#: Eligible, with no reason.
ELIGIBLE = Eligibility()


def always_eligible(person: Any, year: int) -> Eligibility:
    """The default rule: anyone may contribute."""
    return ELIGIBLE


def resident_of(country: str) -> Callable[[Any, int], Eligibility]:
    """Eligible while the owner lives in ``country`` this month (the TFSA's and the RRSP's residence rule)."""

    def check(person: Any, year: int) -> Eligibility:
        if person.residence.country == country:
            return ELIGIBLE
        return Eligibility(False, f"not resident in {country}")

    return check


def min_age(age: float) -> Callable[[Any, int], Eligibility]:
    """Eligible from the age reached by the end of the year (``person.age_in(year)``)."""

    def check(person: Any, year: int) -> Eligibility:
        if person.age_in(year) >= age:
            return ELIGIBLE
        return Eligibility(False, f"under {age:g}")

    return check


def all_of(*checks: Callable[[Any, int], Eligibility]) -> Callable[[Any, int], Eligibility]:
    """Eligible when every check is; otherwise the first failing check's answer."""

    def check(person: Any, year: int) -> Eligibility:
        for rule in checks:
            answer = rule(person, year)
            if not answer:
                return answer
        return ELIGIBLE

    return check


def resident_in_year(country: str) -> Callable[[Any, int], bool]:
    """True for a year in which the owner lives in ``country`` in at least one month (their declared residence
    timeline): the TFSA's condition for a year's room to accrue."""

    def check(person: Any, year: int) -> bool:
        return any(place.country == country for place in person.jurisdictions_in_year(year))

    return check


# --------------------------------------------------------------------------------------------------
# Contribution room
# --------------------------------------------------------------------------------------------------


@dataclass
class RoomState:
    """One person's room under one room model, for ``year`` (rolled forward one January 1 at a time).

    ``available`` is the room at January 1 of ``year`` (after the year's accrual, carry-forward and restored
    withdrawals); ``contributed`` and ``withdrawn`` are the year's so far; ``lifetime`` is every contribution
    ever recorded; ``earned`` is the earned income recorded when each year closed (:class:`EarnedIncomeRoom`);
    ``accrued`` is the year's new room inside ``available`` (what a move re-checks, :meth:`RoomModel.reaccrue`).
    """

    year: int
    available: float = 0.0
    contributed: float = 0.0
    withdrawn: float = 0.0
    lifetime: float = 0.0
    accrued: float = 0.0
    earned: dict[int, float] = field(default_factory=dict)
    #: The highest excess (:meth:`RoomModel.excess`) in each month of ``year`` with a contribution or withdrawal,
    #: and the excess each such month ended with (:func:`track_excess`); :meth:`highest_excess` fills in the others.
    excess_by_month: dict[int, float] = field(default_factory=dict)
    excess_after: dict[int, float] = field(default_factory=dict)
    #: The excess at January 1 of ``year`` (an over-contribution carried in), then after the latest change.
    excess_now: float = 0.0
    excess_carried: float = 0.0

    def highest_excess(self, month: int) -> float:
        """The highest excess at any time in ``month`` of :attr:`year`: the month's own record, else what the latest
        earlier month ended with, else the excess carried into the year."""
        if month in self.excess_by_month:
            return self.excess_by_month[month]
        for earlier in range(month - 1, 0, -1):
            if earlier in self.excess_after:
                return self.excess_after[earlier]
        return self.excess_carried

    #: The figures of :meth:`so_far` and :meth:`resume`.
    FIGURES: ClassVar[frozenset[str]] = frozenset({"room_contributed", "room_withdrawn", "room_excess"})

    def so_far(self, month: int) -> dict[str, Any]:
        """What the year has used of the room before ``month``, those figures that are not empty."""
        excess = {earlier: self.highest_excess(earlier) for earlier in range(1, month)}
        figures = {
            "room_contributed": self.contributed,
            "room_withdrawn": self.withdrawn,
            "room_excess": {when: amount for when, amount in excess.items() if amount > 0},
        }
        return {name: value for name, value in figures.items() if value}

    def resume(
        self,
        *,
        room_contributed: float = 0.0,
        room_withdrawn: float = 0.0,
        room_excess: "Mapping[int, float] | None" = None,
    ) -> None:
        """Go on with the year from :meth:`so_far`'s figures."""
        self.contributed, self.withdrawn = room_contributed, room_withdrawn
        self.lifetime += room_contributed
        self.excess_by_month = dict(room_excess or {})
        self.excess_after = dict(self.excess_by_month)


@runtime_checkable
class RoomModel(Protocol):
    """A kind's contribution room. Every amount is in the account's currency."""

    #: Kinds of one owner with the same non-None group share one room.
    limit_group: str | None

    def open(self, person: Any, year: int, opening: float | None = None) -> RoomState:
        """A new state for ``person`` at January 1 of ``year``; ``opening`` overrides the room then (a
        statement's figure, such as the TFSA room the government reports)."""
        ...

    def roll(self, state: RoomState, person: Any, year: int) -> None:
        """Advance ``state`` to ``year``, one January 1 at a time (nothing when it is already there)."""
        ...

    def remaining(self, state: RoomState, person: Any, year: int) -> float:
        """The room left this year (never negative)."""
        ...

    def remaining_for_another(self, state: RoomState, person: Any, year: int) -> float:
        """The room left this year for ``person``'s contribution to somebody else's account of the kind: :meth:`remaining`,
        less any room that only their own accounts can use."""
        ...

    def excess(self, state: RoomState, person: Any, year: int) -> float:
        """The over-contribution beyond the room (and any allowance): what a country's rule may penalize. With the
        model's ``withdrawals_reduce_excess``, the year's withdrawals reduce it (they restore no room until the
        next year)."""
        ...

    def record_contribution(self, state: RoomState, amount: float) -> None: ...

    def record_withdrawal(self, state: RoomState, amount: float) -> None: ...

    def close_year(self, state: RoomState, person: Any, year: int) -> None:
        """Record what the next year's room depends on, while the year's income is still on the books."""
        ...

    def reaccrue(self, state: RoomState, person: Any, year: int) -> None:
        """Re-figure ``year``'s new room after the owner's residence timeline changed (a move): the
        room accrued at January 1 read the timeline as it was declared then."""
        ...


class _Room:
    """The bookkeeping every room model shares: a year's contributions against its January 1 room.

    Two rule flags every model takes: ``withdrawals_reduce_excess`` (a withdrawal in the year reduces the excess at
    once, though it restores no room until a later January 1: the TFSA) and ``accrues_without_account`` (the person
    accrues the room in every year they live in the kind's country whether or not they hold an account of it, so
    the year-end ledger opens and closes their room, :func:`close_person_rooms`: the RRSP's earned income)."""

    limit_group: str | None
    #: The over-contribution tolerated before it is an excess.
    allowance: float = 0.0
    withdrawals_reduce_excess: bool = False
    accrues_without_account: bool = False

    def open(self, person: Any, year: int, opening: float | None = None) -> RoomState:
        state = RoomState(year)
        state.accrued = self.new_room(state, person, year)
        state.available = state.accrued if opening is None else float(opening)
        state.excess_now = state.excess_carried = self.excess(state, person, year)
        return state

    def roll(self, state: RoomState, person: Any, year: int) -> None:
        while state.year < year:
            state.year += 1
            state.accrued = self.new_room(state, person, state.year)
            state.available = self.carried(state) + state.accrued
            state.contributed = 0.0
            state.withdrawn = 0.0
            state.excess_by_month = {}
            state.excess_after = {}
            state.excess_now = state.excess_carried = self.excess(state, person, state.year)

    def reaccrue(self, state: RoomState, person: Any, year: int) -> None:
        """Re-figure the year's new room (only a room whose accrual reads the residence changes): ``available`` moves
        by the difference from what accrued at January 1."""
        self.roll(state, person, year)
        accrued = self.new_room(state, person, year)
        state.available += accrued - state.accrued
        state.accrued = accrued

    def carried(self, state: RoomState) -> float:
        """What last year's room carries into the next (none by default)."""
        return 0.0

    def new_room(self, state: RoomState, person: Any, year: int) -> float:
        raise NotImplementedError

    def remaining(self, state: RoomState, person: Any, year: int) -> float:
        return max(0.0, state.available - state.contributed)

    def remaining_for_another(self, state: RoomState, person: Any, year: int) -> float:
        return self.remaining(state, person, year)

    def excess(self, state: RoomState, person: Any, year: int) -> float:
        withdrawn = state.withdrawn if self.withdrawals_reduce_excess else 0.0
        return max(0.0, state.contributed - withdrawn - state.available - self.allowance)

    def record_contribution(self, state: RoomState, amount: float) -> None:
        state.contributed += amount
        state.lifetime += amount

    def record_withdrawal(self, state: RoomState, amount: float) -> None:
        state.withdrawn += amount

    def close_year(self, state: RoomState, person: Any, year: int) -> None:
        return None


@dataclass(frozen=True)
class CatchUp:
    """An addition to an :class:`AnnualLimit` from ``age`` (reached by the end of the year), through ``until_age``
    when given. Each value is a number or ``(person, year) -> value``; ``amount`` may answer None (no catch-up
    that year). When several apply, the largest is added."""

    age: Amount
    amount: Callable[[Any, int], float | None] | float
    until_age: Amount | None = None

    def applies(self, person: Any, year: int, age: float) -> bool:
        if age < _value(self.age, person, year):
            return False
        return self.until_age is None or age <= _value(self.until_age, person, year)


@dataclass(frozen=True)
class AnnualLimit(_Room):
    """A yearly limit with age catch-ups; unused room does not carry forward.

    ``base`` is a number or ``(person, year, account) -> number``; ``account`` is the account asked about, or None
    for a limit shared across every plan of the owner (the U.S. 402(g) elective-deferral limit).
    """

    base: float | Callable[[Any, int, Any], float]
    catch_ups: tuple[CatchUp, ...] = ()
    limit_group: str | None = None
    withdrawals_reduce_excess: bool = False
    accrues_without_account: bool = False

    def limit(self, person: Any, year: int, account: Any = None) -> float:
        """The year's limit for ``person`` (and ``account``): the base plus the largest catch-up that applies."""
        base = self.base(person, year, account) if callable(self.base) else self.base
        if not self.catch_ups:
            return base
        age = person.age_in(year)
        best = None
        for catch_up in self.catch_ups:
            if catch_up.applies(person, year, age):
                amount = _value(catch_up.amount, person, year)
                if amount is not None and (best is None or amount > best):
                    best = amount
        return base if best is None else base + best

    def new_room(self, state: RoomState, person: Any, year: int) -> float:
        return self.limit(person, year)


@dataclass(frozen=True)
class EarnedIncomeRoom(_Room):
    """Room earned as ``rate_pct`` of the prior year's earned income, up to the year's ``maximum``, less the prior
    year's ``adjustment`` (a pension adjustment); unused room carries forward and a withdrawal does not restore it.

    ``earned_income(person, year)`` is the country's definition, read when the year closes (:meth:`close_year`).
    A contribution beyond the room by more than ``allowance`` is an excess.
    """

    rate_pct: float
    maximum: Amount
    earned_income: Callable[[Any, int], float]
    adjustment: Amount = 0.0
    allowance: float = 0.0
    limit_group: str | None = None
    withdrawals_reduce_excess: bool = False
    accrues_without_account: bool = False

    def carried(self, state: RoomState) -> float:
        return state.available - state.contributed

    def new_room(self, state: RoomState, person: Any, year: int) -> float:
        earned = state.earned.get(year - 1, 0.0)
        room = min(earned * self.rate_pct / 100, _value(self.maximum, person, year))
        return max(0.0, room - _value(self.adjustment, person, year - 1))

    def close_year(self, state: RoomState, person: Any, year: int) -> None:
        if year not in state.earned:
            state.earned[year] = self.earned_income(person, year)


@dataclass(frozen=True)
class CumulativeRoom(_Room):
    """Room that accrues ``annual`` each year ``accrues(person, year)`` holds (the residence condition; every year
    when None), carries forward, and is restored by a withdrawal on the next January 1. A contribution beyond the
    room by more than ``allowance`` is an excess."""

    annual: Amount
    accrues: Callable[[Any, int], bool] | None = None
    allowance: float = 0.0
    limit_group: str | None = None
    withdrawals_reduce_excess: bool = False
    accrues_without_account: bool = False

    def carried(self, state: RoomState) -> float:
        return state.available - state.contributed + state.withdrawn

    def new_room(self, state: RoomState, person: Any, year: int) -> float:
        if self.accrues is not None and not self.accrues(person, year):
            return 0.0
        return _value(self.annual, person, year)


@dataclass(frozen=True)
class AnnualAndLifetime(_Room):
    """A yearly limit inside a lifetime limit. Up to ``carry_forward_max`` of a year's unused room carries into the
    next (none by default); a withdrawal restores nothing."""

    annual: Amount
    lifetime: Amount
    carry_forward_max: float = 0.0
    limit_group: str | None = None
    withdrawals_reduce_excess: bool = False
    accrues_without_account: bool = False

    def annual_limit(self, person: Any, year: int) -> float:
        return _value(self.annual, person, year)

    def lifetime_limit(self, person: Any, year: int) -> float:
        return _value(self.lifetime, person, year)

    @staticmethod
    def available(annual: float, contributed_this_year: float, lifetime: float, contributed_lifetime: float) -> float:
        """The room left under both limits (negative when one is already exceeded)."""
        return min(annual - contributed_this_year, lifetime - contributed_lifetime)

    def carried(self, state: RoomState) -> float:
        return min(max(0.0, state.available - state.contributed), self.carry_forward_max)

    def new_room(self, state: RoomState, person: Any, year: int) -> float:
        return _value(self.annual, person, year)

    def remaining(self, state: RoomState, person: Any, year: int) -> float:
        lifetime = _value(self.lifetime, person, year)
        return max(0.0, self.available(state.available, state.contributed, lifetime, state.lifetime))

    def excess(self, state: RoomState, person: Any, year: int) -> float:
        lifetime = _value(self.lifetime, person, year)
        return max(0.0, -self.available(state.available, state.contributed, lifetime, state.lifetime))


# --------------------------------------------------------------------------------------------------
# Withdrawals, conversions and successors
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RequiredWithdrawals:
    """A minimum yearly withdrawal from the age ``start_age(person, year)``: the balance at the start of the year
    over ``divisor(person, year, age)`` (the U.S. Uniform Lifetime Table), for the age reached this year.

    ``spouse_divisor(person, spouse, year, age)`` replaces it for an account that would pass whole to the owner's
    spouse (the U.S. Joint and Last Survivor Table); None when the rule makes no difference."""

    start_age: Callable[[Any, int], float]
    divisor: Callable[[Any, int, int], float]
    spouse_divisor: Callable[[Any, Any, int, int], float] | None = None

    def amount(self, person: Any, balance: float, year: int, *, spouse: Any = None) -> float:
        """The year's required withdrawal from ``balance`` (0 before the start age). ``spouse`` is the owner's spouse
        when they are the account's sole beneficiary (:func:`~life_model.account.required.spouse_beneficiary`)."""
        age = person.age_in(year)
        if age < self.start_age(person, year):
            return 0
        if spouse is not None and self.spouse_divisor is not None:
            return balance / self.spouse_divisor(person, spouse, year, age)
        return balance / self.divisor(person, year, age)


@dataclass(frozen=True)
class Transfer:
    """A direct transfer the kind allows to an account of ``to_kind`` (a code) of the same owner: the money moves
    without a withdrawal's income or withholding (an FHSA to an RRSP). ``uses_room`` charges the target's room (else
    it is room-free); ``allowed(source, target, year) -> bool`` is the rule's condition (None: always)."""

    to_kind: str
    uses_room: bool = False
    allowed: Callable[[Any, Any, int], bool] | None = None


@dataclass(frozen=True)
class Conversion:
    """The kind becomes ``to_kind`` (a code of the same country) by the end of the year the owner reaches ``by_age``
    (an RRSP becomes a RRIF at 71). The engine does not apply a conversion: the rule is data only."""

    to_kind: str
    by_age: float


#: A surviving spouse takes the account over as their own.
ROLLOVER = "rollover"
#: A surviving spouse continues the account as successor holder (the TFSA).
SUCCESSOR_HOLDER = "successor_holder"
#: The heir receives an inherited account that is empty after ``distribution_years``.
INHERITED = "inherited"
#: The balance passes through the estate.
ESTATE = "estate"
#: The account ends, and its value is the heir's income for the year of the death (the U.S. HSA).
HEIRS_INCOME = "heirs_income"


@dataclass(frozen=True)
class Successor:
    """What happens at the owner's death: ``spouse`` for a surviving spouse, ``others`` for any other heir."""

    spouse: str = ROLLOVER
    others: str = ESTATE
    #: The inherited account's payout window, in years (U.S. SECURE Act: 10), for ``others == INHERITED``.
    distribution_years: int | None = None


# --------------------------------------------------------------------------------------------------
# Kinds
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AccountRules:
    """A kind's product rules. ``currencies`` None means the kind's country's currency only."""

    room: RoomModel | None = None
    eligibility: Callable[[Any, int], Eligibility] = always_eligible
    required_withdrawals: RequiredWithdrawals | None = None
    conversions: tuple[Conversion, ...] = ()
    successor: Successor | None = None
    currencies: tuple[str, ...] | None = None
    #: ``(account, amount, year) -> None``: the country's rule for an explicit contribution made while ineligible
    #: (a penalty tax, say). None records nothing beyond the contribution.
    ineligible_contribution: Callable[[Any, float, int], None] | None = None
    #: The direct transfers the kind allows to another kind (:class:`Transfer`; none by default).
    transfers: tuple["Transfer", ...] = ()
    #: ``(account, contributor, year) -> Eligibility``: whether someone other than the owner may contribute (their
    #: own room is charged: a spousal RRSP). None: the owner only.
    contributors: Callable[[Any, Any, int], Eligibility] | None = None
    #: ``(account, amount, year) -> {person: amount}``: the part of a withdrawal of ``amount`` whose income is
    #: another person's (a spousal RRSP's recent contributions are the contributor's). None: all the owner's.
    attribution: Callable[[Any, float, int], dict] | None = None
    #: Whether an employer pension's lump sum may be rolled directly into an account of the kind, untaxed
    #: (``Pension(rollover_account=)``).
    accepts_rollovers: bool = False


@dataclass(frozen=True)
class PayrollContribution:
    """How a kind takes a planned contribution out of its owner's pay (``ContributionPlan(source="payroll")``).

    Either the plan sets an election on the account (``elective``: a percent of plan pay per bucket, which the
    employer plan on the account's job then defers from each paycheck), or a pay part books the plan's amount on the
    paychecks of the job paying it (``part``).
    """

    #: Whether a plan sets the account's deferral election (``account.set_election(bucket, percent)``) rather than an
    #: amount; such an account takes contributions only while it has a job (``account.job``).
    elective: bool = False
    #: The buckets an elective plan names, the first being the default (empty: a plan names none).
    buckets: tuple[str, ...] = ()
    #: ``(job) -> pay part``: the part of ``job``'s pay (:class:`~life_model.work.employer_plan.PayPart`) that books
    #: a plan's amount, for a kind that is not elective.
    part: Callable[[Any], Any] | None = None


@dataclass(frozen=True)
class AccountKind:
    """A country's account product: ``code`` (unique among all registered countries' kinds) and its rules."""

    code: str
    country: str
    rules: AccountRules
    #: Display name (``"Traditional IRA"``).
    name: str = ""
    #: The kind's class for another country's tax system (``"pension"``, ``"tax_free_savings"``, ``"education"``;
    #: ``countries.treaties.ACCOUNT_CLASSES``), which a treaty can recognize as deferred; None: none.
    account_class: str | None = None
    #: Where the kind's money is drawn within each waterfall class it falls in: a person's accounts of a class are
    #: drawn by rank, lowest first (``account.classes.class_draws``). None ranks after every kind with a rank.
    draw_rank: int | None = None
    #: Whether the kind's money is drawn before any other money of its waterfall class, whoever of the household holds
    #: it: money that never carries a penalty and has to be paid out by a certain year (a U.S. inherited account).
    drawn_first: bool = False
    #: How the kind takes planned contributions through payroll (:class:`PayrollContribution`); None: it takes none.
    payroll: PayrollContribution | None = None

    def currencies(self) -> tuple[str, ...]:
        """The currencies the kind may hold (its country's currency unless the rules list others)."""
        if self.rules.currencies is not None:
            return self.rules.currencies
        from ..countries import get_country

        return (get_country(self.country).currency.code,)

    def room_key(self) -> str:
        """The key of the owner's :class:`RoomState` (the room's ``limit_group``, else the code)."""
        room = self.rules.room
        group = room.limit_group if room is not None else None
        return group if group is not None else self.code

    def on_owner_moved(self, person: Any, accounts: "list[Any]", old: str, new: str, month: tuple[int, int]) -> list:
        """``person``, who owns ``accounts`` of this kind, moved from country ``old`` to ``new`` in ``month``
        (their residence is already the new one).

        Re-figures the year's room when one exists (its accrual may read the residence), then the eligibility; while
        ineligible, every planned contribution (``ContributionPlan``) into these accounts is closed. Returns
        ``[(plan, reason), ...]`` for the plans closed (the move posts a ``contribution_stopped`` event for each).
        """
        year = month[0]
        room = self.rules.room
        if room is not None and self.country in person.profiles:
            state = person.profile(self.country).rooms.get(self.room_key())
            if state is not None:
                room.reaccrue(state, person, year)
        eligible = self.rules.eligibility(person, year)
        if eligible:
            return []
        reason = eligible.reason or "not eligible"
        stopped = [(plan, reason) for plan in person.contribution_plans if any(plan.account is a for a in accounts)]
        for plan, _ in stopped:
            person.remove_contribution_plan(plan)
        return stopped


class KindedAccount:
    """Mixin for an account of a kind: ``kind`` (an :class:`AccountKind`), its ``rules``, and its ``treatment`` by
    the kind's own country's tax system. The U.S. classes set ``kind`` on the class; ``RegisteredAccount`` per
    instance."""

    kind: "AccountKind | None" = None

    @property
    def rules(self) -> AccountRules:
        """The kind's product rules."""
        return self.kind.rules  # type: ignore[union-attr]

    def _register_kind(self) -> None:
        """Add the account to ``registries.accounts_by_kind`` (called once its ``kind`` is set)."""
        if self.kind is not None:
            self.model.registries.accounts_by_kind.register(self)  # type: ignore[attr-defined]

    def minimum_base(self) -> float:
        """What the kind's required minimum withdrawal applies to, now."""
        return self.balance  # type: ignore[attr-defined]

    def withdrawn_so_far(self) -> float:
        """What was withdrawn from the account this year as far as counts toward its minimum."""
        return 0.0

    def contributed_so_far(self) -> float:
        """What went into the account this year."""
        return getattr(self, "contributions_ytd", 0.0)

    def shares_room_with(self, other: Any) -> bool:
        """Whether what ``other`` takes uses this account's contribution room: the owner's accounts under one room key do."""
        kind, theirs = self.kind, getattr(other, "kind", None)
        return (
            theirs is not None
            and other.person is self.person  # type: ignore[attr-defined]
            and (kind.country, kind.room_key()) == (theirs.country, theirs.room_key())  # type: ignore[union-attr]
        )

    def planned_room(self, planned: "Iterable[tuple[Any, float]]" = ()) -> float:
        """What the account can take now from its owner's contribution plan, in its currency, once the amounts ``planned``
        (``(account, amount)``) are in the accounts they are for."""
        used = sum(amount for account, amount in planned if self.shares_room_with(account))
        return max(0.0, self.remaining_contribution_room() - used)  # type: ignore[attr-defined]

    def treatment(self, year: int | None = None) -> Any:
        """How the kind's country taxes this account for its owner in ``year`` (this year when None): an
        ``AccountTreatment``, or None when that system has no view of it. The waterfall class comes from every system
        that taxes the owner (:meth:`classes`)."""
        from ..countries import get_country

        kind = self.kind
        system = get_country(kind.country).tax_system  # type: ignore[union-attr]
        if system is None:
            return None
        return system.treatment(kind, self.person, self.model.year if year is None else year)  # type: ignore[attr-defined]

    @property
    def is_useable(self) -> bool:
        """Whether the account can be drawn now without a penalty: the owner has reached the penalty-free age of the
        kind's treatment (:meth:`~life_model.tax_system.AccountTreatment.penalty_free_age`, at the exact age). An
        account whose kind's country has no view of it is useable."""
        treatment = self.treatment()
        if treatment is None:
            return True
        person = self.person  # type: ignore[attr-defined]
        return person.age_years_fractional >= treatment.penalty_free_age(person, self.model.year)  # type: ignore[attr-defined]

    def classes(self, year: int | None = None) -> tuple[str, ...]:
        """The waterfall classes this account falls in for its owner now: every system taxing the owner votes and
        the most-taxed treatment wins (:func:`~life_model.account.classes.account_classes`)."""
        from .classes import account_classes

        return account_classes(self, year)


class UnknownAccountKindError(ValueError):
    """An account kind that is not one of its country's kinds."""


def account_kinds(country: str) -> tuple[AccountKind, ...]:
    """``country``'s account kinds (``Country.account_kinds``: a tuple, or a zero-argument callable giving one)."""
    from ..countries import get_country

    kinds = get_country(country).account_kinds
    if kinds is None:
        return ()
    return tuple(kinds() if callable(kinds) else kinds)


def kind_for(country: str, code: str) -> AccountKind:
    """``country``'s kind ``code``.

    Raises:
        UnknownAccountKindError: ``country`` has no such kind (the message names the country's kinds).
    """
    kinds = account_kinds(country)
    for kind in kinds:
        if kind.code == code:
            return kind
    known = ", ".join(kind.code for kind in kinds) or "none"
    raise UnknownAccountKindError(f"{country} has no account kind {code!r} (its kinds: {known})")


def has_room(kind: AccountKind) -> bool:
    """Whether accounts of ``kind`` have a contribution room (a yearly or lifetime limit a plan can max out)."""
    return kind.rules.room is not None


def shared_room(country: str, code: str) -> tuple[str, str] | None:
    """What identifies the room of ``country``'s kind ``code``: one owner's accounts with the same one share it
    (:meth:`AccountKind.room_key`). None for a kind that is not known or has no room."""
    from ..countries import UnknownCountryError

    try:
        kind = kind_for(country, code)
    except (UnknownAccountKindError, UnknownCountryError):
        return None
    return (country, kind.room_key()) if has_room(kind) else None


def takes_cash_contributions(kind: AccountKind) -> bool:
    """Whether accounts of ``kind`` take a contribution of cash charged to their room (``account.contribute``): the kind
    has a room and does not take its contributions only as payroll elections (an IRA, an HSA, a 529, a TFSA; not a
    401(k))."""
    payroll = kind.payroll
    return has_room(kind) and not (payroll is not None and payroll.elective)


def find_kind(code: str) -> AccountKind | None:
    """The registered kind ``code`` of any known country, or None."""
    from ..countries import known_countries

    for country in known_countries():
        for kind in account_kinds(country.code):
            if kind.code == code:
                return kind
    return None


def contributed_to_room(person: Any, kind: AccountKind) -> float:
    """What the accounts of ``person`` that share the room of ``kind`` took in this year."""
    held = person.model.registries.registered_accounts.get_items(person)
    key = (kind.country, kind.room_key())
    return sum(one.contributions_ytd for one in held if (one.kind.country, one.kind.room_key()) == key)


def track_excess(room: Any, state: RoomState, person: Any, year: int, month: int) -> None:
    """Record ``state``'s excess after a contribution or withdrawal in ``month``: the month's highest excess is the
    larger of what it already held (the excess it started with) and the excess now
    (:meth:`RoomState.highest_excess`)."""
    now = room.excess(state, person, year)
    before = state.excess_by_month.get(month, state.excess_now)
    state.excess_by_month[month] = max(before, now)
    state.excess_after[month] = now
    state.excess_now = now


def close_person_rooms(person: Any, year: int) -> None:
    """Close ``year`` for each of ``person``'s rooms, whether or not they hold an account of its kind: every room
    state in their country profiles, and a new one for each kind of a country they lived in during ``year`` whose
    room ``accrues_without_account``. Run at the year end while the year's income is still on the books."""
    lived = None
    for country, profile in list(getattr(person, "profiles", {}).items()):
        for kind in account_kinds(country):
            room = kind.rules.room
            if room is None:
                continue
            state = profile.rooms.get(kind.room_key())
            if state is None:
                if not getattr(room, "accrues_without_account", False):
                    continue
                if lived is None:
                    lived = {place.country for place in person.jurisdictions_in_year(year)}
                if country not in lived:
                    continue
            state = room_state(person, kind, year)
            room.close_year(state, person, year)


def room_state(person: Any, kind: AccountKind, year: int, opening: float | None = None) -> RoomState:
    """``person``'s room for ``kind``, rolled to ``year``: kept in ``person.profile(kind.country).rooms`` and created
    on first use (``opening`` is its room then)."""
    room = kind.rules.room
    if room is None:
        raise ValueError(f"account kind {kind.code} has no contribution room")
    rooms = person.profile(kind.country).rooms
    key = kind.room_key()
    state = rooms.get(key)
    if state is None:
        state = rooms[key] = room.open(person, year, opening)
    else:
        room.roll(state, person, year)
    return state
