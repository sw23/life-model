# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canada's account kinds: generic ``RegisteredAccount``\\ s with Canadian rules.

The kinds are ``rrsp``, ``spousal_rrsp``, ``rrif``, ``tfsa``, ``fhsa``, ``lira`` and ``rpp_dc``. There are no
Canadian account classes: a spec account is ``{kind: tfsa, country: CA}`` and the engine builds a
:class:`~life_model.account.registered.RegisteredAccount` of the kind, whose behavior comes from its
:class:`~life_model.account.rules.AccountRules`. How the tax system taxes each kind is
:data:`CA_TREATMENTS`.

* **RRSP** (:class:`RRSPRoom`): the room is a percent of the previous year's earned income up to the year's dollar limit,
  less the pension adjustment, and carries forward. A resident accrues it whether or not they hold an RRSP. The
  first simulated year's room is the statement's (``opening_room``): the run has no earlier income to figure it from.
  Every contribution is deducted in the year it is made, up to the deduction limit (:func:`rrsp_deduction`); the
  rest waits for later years' room. An RRSP becomes a RRIF at the end of the year its owner reaches the
  conversion age.
* **Spousal RRSP**: the contributor's own room is charged, and a withdrawal within two years of the contributions is
  the contributor's income (Form T2205, :mod:`~life_model.countries.ca.spousal`).
* **RRIF**: takes no contributions, and pays each year at least a percent of its value on January 1, by the owner's age
  then, from the year after it is set up. The owner can elect to use a younger spouse's age
  (the ``rrif_spouse_age`` election). One that a spouse takes over stays on the first owner's age (:func:`taken_over`).
* **TFSA** (:class:`TFSARoom`): the year's limit from the eligibility age, carried forward, with a withdrawal restored on
  the next January 1. ``opening_room`` is the CRA's figure; without it the first year has that year's limit only.
* **FHSA**: its room, deduction and end are :mod:`~life_model.countries.ca.fhsa`'s. The **Home Buyers' Plan**
  (:mod:`~life_model.countries.ca.hbp`) takes repayments out of the year's RRSP contributions: they use no room.
* An over-contribution is taxed each month until it is withdrawn or new room covers it (:func:`excess_tax`): on what an
  RRSP's exceeds the allowance at the month's end, and on a TFSA's or an FHSA's highest excess in the month. The
  allowance is for somebody who was old enough before the year.

The other kinds belong to a feature that is not filled in (:data:`KIND_FEATURES`), and their rules raise
:class:`~life_model.countries.ca.features.CountryFeatureMissing`: the room (:class:`MissingRoom`), the eligibility
rule. So opening an account of an unfilled
kind fails at once rather than running with no limits.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cache
from types import MappingProxyType
from typing import Any

from ...account.classes import DEFAULT_DRAW_RANK
from ...account.rules import (
    AccountKind,
    AccountRules,
    CumulativeRoom,
    EarnedIncomeRoom,
    Eligibility,
    RequiredWithdrawals,
    RoomState,
    Transfer,
    kind_for,
    resident_in_year,
    resident_of,
)
from ...tax_system import EXEMPT, ORDINARY, AccountTreatment, WithdrawalTax
from .features import missing
from .fhsa import FHSARoom, PassedExcess, closing_excess, count_passed, fhsa_eligible, fhsa_record, take_from_rrsp
from .payroll import MONTHS
from .spousal import spousal_attribution, spousal_transfer

__all__ = [
    "CA_ACCOUNT_KINDS",
    "CA_TREATMENTS",
    "KIND_FEATURES",
    "MissingRoom",
    "RRSPRoom",
    "RRSPState",
    "TFSARoom",
    "TFSAState",
    "conversion_age",
    "convert",
    "excess_tax",
    "missing_rule",
    "on_birth_year",
    "plan_income",
    "room_in",
    "rrsp_deduction",
    "rrsp_eligible",
    "stop_saving_into_rrifs",
    "taken_over",
    "taken_over_birth_year",
    "taxable_withdrawal",
]

#: The feature each Canadian account kind belongs to.
KIND_FEATURES = {
    "rrsp": "rrsp",
    "spousal_rrsp": "rrsp",
    "rpp_dc": "group_plans",
    "rrif": "rrif",
    "lira": "group_plans",
    "tfsa": "tfsa",
    "fhsa": "fhsa",
}


def _accounts_law(person: Any, year: int) -> Any:
    """The ``accounts`` section of ``year``'s values."""
    from .facts import year_law

    return year_law(person, year).accounts


# --------------------------------------------------------------------------------------------------
# The RRSP
# --------------------------------------------------------------------------------------------------


def earned_income(person: Any, year: int) -> float:
    """The earned income of ``year`` that makes RRSP room, in CAD: pay and business profit (a loss reduces it)."""
    from ...tax.income import IncomeType

    fx = person.model.fx
    kinds = (IncomeType.WAGES, IncomeType.SELF_EMPLOYMENT)
    return max(0.0, sum(e.amount_in("CAD", fx) for e in person.income.entries if e.income_type in kinds))


def pension_adjustment(person: Any, year: int) -> float:
    """The pension adjustments of the jobs that paid ``person`` in ``year`` (``jobs[].canada``), in CAD: those at the
    employers in the person's own payment records, not a job that was a spouse's who died. (A job has no record of its own
    when its employer had reached the year's maximums.)"""
    from .. import item_block

    payments = person.profile("CA").payments.get(year)
    paid_by = {id(one.employer) for one in payments.by_employer} if payments is not None else set()
    total = 0.0
    for job in person.jobs:
        block = item_block(job, "CA")
        if block is None or not block.pension_adjustment:
            continue
        if id(job.employer_pay) in paid_by and job.payroll_wages_in(year) > 0:
            total += block.pension_adjustment
    return total


@dataclass
class RRSPState(RoomState):
    """A person's RRSP room, and what the monthly tax reads besides (:meth:`RRSPRoom.month_end_excess`): when the year's
    contributions were made, and the withdrawals. ``withdrawn`` is set as the year closes: the plans' income of the year."""

    person: Any = field(default=None, repr=False)
    #: What was contributed by the end of each month of ``year`` with a contribution: in all, and to the person's own plans.
    given: dict[int, tuple[float, float]] = field(default_factory=dict)
    #: The part of the contributions not deducted yet (``available`` below zero) that earlier years' withdrawals took back
    #: for the monthly tax. They can still be deducted.
    taken_back: float = 0.0


@dataclass(frozen=True)
class RRSPRoom(EarnedIncomeRoom):
    """The RRSP deduction room, shared by a person's own plans and those they contribute to for a spouse (see the module
    docstring). The year's pension adjustment is taken off its earned income's room when the year closes, so
    ``RoomState.earned`` keeps the income and :attr:`CAProfile.pension_adjustments
    <life_model.countries.ca.profile.CAProfile.pension_adjustments>` the adjustment."""

    rate_pct: float = 0.0  # each year's own, from the year table
    maximum: float = 0.0
    earned_income: Any = earned_income
    limit_group: str | None = "rrsp"
    accrues_without_account: bool = True

    def new_room(self, state: RoomState, person: Any, year: int) -> float:
        law = _accounts_law(person, year).rrsp
        room = min(state.earned.get(year - 1, 0.0) * law.earned_income_pct / 100, law.dollar_limit)
        return max(0.0, room - person.profile("CA").pension_adjustments.get(year - 1, 0.0))

    def open(self, person: Any, year: int, opening: float | None = None) -> RRSPState:
        state = RRSPState(year, person=person)
        state.accrued = self.new_room(state, person, year)
        state.available = state.accrued if opening is None else float(opening)
        state.excess_now = state.excess_carried = self.excess(state, person, year)
        return state

    def roll(self, state: RoomState, person: Any, year: int) -> None:
        assert isinstance(state, RRSPState)
        while state.year < year:
            waiting = max(0.0, state.contributed - state.available)
            state.taken_back = min(waiting, state.taken_back + state.withdrawn)
            state.given = {}
            super().roll(state, person, state.year + 1)

    def record_contribution(self, state: RoomState, amount: float) -> None:
        assert isinstance(state, RRSPState)
        super().record_contribution(state, amount)
        own = state.contributed - state.person.profile("CA").hbp.given_to_others(state.year)
        state.given[state.person.model.month] = (state.contributed, own)

    def record_withdrawal(self, state: RoomState, amount: float) -> None:
        """Nothing: what a withdrawal lowers is the monthly tax's base, by the income it is and of whoever reports it
        (:func:`plan_income`)."""

    def remaining(self, state: RoomState, person: Any, year: int) -> float:
        plan = person.profile("CA").hbp
        # The contributions that use no room: the Home Buyers' Plan's repayments, and those it keeps from being deducted.
        outside = plan.most_designated(year) + plan.not_deductible.get(year, 0.0)
        return max(0.0, state.available - state.contributed + outside)

    def remaining_for_another(self, state: RoomState, person: Any, year: int) -> float:
        """Without the share of the Home Buyers' Plan still to be repaid: only the person's own plans can repay it."""
        outside = person.profile("CA").hbp.outside_room(year)
        return max(0.0, state.available - state.contributed + outside)

    def excess(self, state: RoomState, person: Any, year: int) -> float:
        """The excess now, above the allowance."""
        month = person.model.month if year == person.model.year else MONTHS
        return self.month_end_excess(state, person, year, month, plan_income(person, year))

    def month_end_excess(
        self, state: RoomState, person: Any, year: int, month: int, income: Mapping[int, float]
    ) -> float:
        """The excess at the end of ``month`` (Form T1-OVP): the contributions not deducted in earlier years and those of
        ``year`` so far, less what was withdrawn so far and is the person's income (``income``, by month; before a
        contribution or after it), the room and the allowance. The Home Buyers' Plan's repayments, and the contributions
        it keeps from being deducted, do not count; its shares in the year's income count as withdrawn."""
        assert isinstance(state, RRSPState)
        plan = person.profile("CA").hbp
        contributed, own = _latest(state.given, month)
        lost = lost_in_own = 0.0
        if plan.not_deductible.get(year):
            # They are those of the 89 days before the withdrawal.
            before, own_before = _latest(state.given, plan.lost_from[year] - 1)
            lost = min(plan.not_deductible[year], contributed - before)
            lost_in_own = min(plan.lost_in_own(year), own - own_before)
        repaid = min(plan.designated(year), max(0.0, own - lost_in_own))
        if month == MONTHS:
            contributed += closing_excess(person, year)
        withdrawn = sum(amount for when, amount in income.items() if when <= month) + plan.income(year)
        law = _accounts_law(person, year).rrsp
        allowed = person.age_in(year - 1) >= law.over_contribution_allowance_age
        allowance = law.over_contribution_allowance if allowed else 0.0
        counted = contributed - lost - repaid - state.taken_back - withdrawn
        return max(0.0, counted - state.available - allowance)

    def close_year(self, state: RoomState, person: Any, year: int) -> None:
        if year not in state.earned:
            state.withdrawn = sum(plan_income(person, year).values()) + person.profile("CA").hbp.income(year)
            state.earned[year] = self.earned_income(person, year)
            person.profile("CA").pension_adjustments[year] = pension_adjustment(person, year)
            state.contributed -= person.profile("CA").hbp.close_year(year)


def _latest(given: Mapping[int, tuple[float, float]], month: int) -> tuple[float, float]:
    """What was contributed by the end of ``month`` (:attr:`RRSPState.given`)."""
    months = [when for when in given if when <= month]
    return given[max(months)] if months else (0.0, 0.0)


def plan_income(person: Any, year: int, income: Any = None) -> dict[int, float]:
    """What ``person`` has as income of RRSPs and RRIFs in ``year`` by month, in CAD: their own withdrawals and those from a
    spouse's plans that they report. ``income`` is the year's :class:`~life_model.countries.ca.returns.CAIncome` when
    there is one to read; else it is what their ledger has so far."""
    from .facts import of_plan

    months: dict[int, float] = {}
    items: Iterable[tuple[int, float]] = ()
    if income is not None:
        items = ((item.month, item.amount) for item in income.items if of_plan(item.entry))
    elif year == person.model.year:
        fx = person.model.fx
        items = ((one.month, one.amount_in("CAD", fx)) for one in person.income.entries if of_plan(one))
    for month, amount in items:
        months[month] = months.get(month, 0.0) + amount
    return months


def room_in(person: Any, key: str, year: int) -> RoomState | None:
    """``person``'s room under the kind ``key`` in ``year``, moved on to it when nothing was put in or taken out in it yet;
    None for somebody without one."""
    state = fhsa_record(person) if key == "fhsa" else person.profile("CA").rooms.get(key)
    if state is None:
        return None
    if year <= person.model.year:
        kind_for("CA", key).rules.room.roll(state, person, year)  # type: ignore[union-attr]
    return state if state.year == year else None


def rrsp_deduction(state: RoomState, outside: float = 0.0) -> float:
    """The RRSP deduction (line 20800) of ``state``'s year: this year's contributions and those of earlier years not yet
    deducted, up to the deduction limit. ``outside`` is the part of the year's that cannot be deducted (the Home Buyers'
    Plan's repayments); it uses no room.

    ``available`` is the unused room less any contributions not deducted; those exist only when there was no room left
    to deduct them. So the deduction limit is the larger of ``available`` and the year's new room, and what is left of
    ``available`` after the year's contributions is what was not used."""
    limit = max(0.0, state.available, state.accrued)
    return limit - max(0.0, state.available - (state.contributed - outside))


def rrsp_eligible(person: Any, year: int) -> Eligibility:
    """Contributions stop after the year the plan's owner reaches the conversion age."""
    age = _accounts_law(person, year).rrif.conversion_age
    if person.age_in(year) <= age:
        return Eligibility()
    return Eligibility(False, f"an RRSP takes no contributions after the year its owner turns {age}")


class RRIFConversion:
    """An RRSP becomes a RRIF at the end of the year its owner reaches the conversion age (a
    :class:`~life_model.account.rules.Conversion` whose age is the packaged table's)."""

    to_kind = "rrif"

    @property
    def by_age(self) -> int:
        return conversion_age()


@cache
def conversion_age() -> int:
    """The age by the end of whose year an RRSP becomes a RRIF, from the packaged table."""
    from .config import CAConfigModel

    config = CAConfigModel.load_defaults()
    return config.tax_years[config.published_years()[-1]].accounts.rrif.conversion_age


def convert(account: Any, to_kind: str) -> None:
    """Make ``account`` an account of ``to_kind`` now, as the engine does at the conversion age: the balance and the
    contributions stay, and the change is logged."""
    from ...model import Event, EventKind

    old = account.kind
    account.model.registries.accounts_by_kind.unregister(account)
    account.kind = kind_for(old.country, to_kind)
    account._register_kind()
    stop_saving_into_rrifs(account.person)
    account.model.event_log.add(
        Event(
            EventKind.ACCOUNT_CONVERTED,
            person=account.person,
            amount=account.balance,
            account=account,
            from_kind=old.code,
            to_kind=to_kind,
        )
    )


def stop_saving_into_rrifs(person: Any) -> None:
    """End ``person``'s contribution plans and savings sweep into accounts that have become RRIFs: they would never pay."""

    def is_rrif(account: Any) -> bool:
        kind = getattr(account, "kind", None)
        return isinstance(kind, AccountKind) and (kind.country, kind.code) == ("CA", "rrif")

    for plan in [one for one in person.contribution_plans if is_rrif(one.account)]:
        person.remove_contribution_plan(plan)
    if person.savings_policy is not None and is_rrif(person.savings_policy.sweep_to):
        person.savings_policy = None


def taxable_withdrawal(account: Any, amount: float) -> float:
    """Withdraw ``amount`` (before tax) from ``account``: it is income, tax is withheld at the lump-sum rate for it, and the
    rest goes to the owner's bank. Returns what was withdrawn."""
    from ...ledger import FlowKind
    from .tax_system import CA_TAX_SYSTEM

    gross = max(0.0, min(amount, account.balance))
    # (Before the money is out: what a RRIF pays toward the year's minimum has nothing withheld.)
    items = [item for item in account.withholding_on(gross) if item.employee > 0]
    gross = account.distribute(gross)
    if gross <= 0:
        return 0.0
    for item in items:
        account.model.ledger.post_transfer(
            item.employee, account, None, FlowKind.TAX, sink=item.paid_to, cause=item.cause, agent=account.person
        )
    if items:
        CA_TAX_SYSTEM.record_withholding(account, tuple(items))
    left = gross - sum(item.employee for item in items)
    cause = f"{account.kind.code} withdrawal"
    account.person.receive_cash(left, kind=FlowKind.WITHDRAWAL, from_account=account, cause=cause)
    return gross


# --------------------------------------------------------------------------------------------------
# The spousal RRSP
# --------------------------------------------------------------------------------------------------


def _spouse_contributes(account: Any, contributor: Any, year: int) -> Eligibility:
    if account.person.spouse is contributor:
        return Eligibility()
    return Eligibility(False, "only the owner's spouse may contribute to a spousal RRSP")


# --------------------------------------------------------------------------------------------------
# The RRIF
# --------------------------------------------------------------------------------------------------


def _rrif_takes_nothing(person: Any, year: int) -> Eligibility:
    return Eligibility(False, "a RRIF takes no contributions")


def _rrif_divisor(person: Any, year: int, age: int) -> float:
    """The January 1 value over this is the year's minimum. ``age`` is the one reached in the year; the table's is the age
    at its start."""
    law = _accounts_law(person, year).rrif
    first = min(law.minimum_pct_by_age)
    at_start = age - 1
    if at_start < first:
        return law.minimum_divisor_age - at_start
    return 100 / law.minimum_pct_by_age[min(at_start, max(law.minimum_pct_by_age))]


@dataclass(frozen=True)
class _FirstAnnuitantsDivisor:
    """The divisor of a RRIF that a spouse took over: at the age somebody born in ``birth_year`` reaches."""

    birth_year: int

    def __call__(self, person: Any, year: int, age: int) -> float:
        return _rrif_divisor(person, year, year - self.birth_year)


def on_birth_year(kind: AccountKind, birth_year: int) -> AccountKind:
    """``kind``, a RRIF's, with its minimum on the age of somebody born in ``birth_year``, whoever holds it."""
    minimum = kind.rules.required_withdrawals
    assert minimum is not None
    minimum = RequiredWithdrawals(minimum.start_age, _FirstAnnuitantsDivisor(birth_year))
    return replace(kind, rules=replace(kind.rules, required_withdrawals=minimum))


def taken_over_birth_year(kind: AccountKind) -> int | None:
    """The birth year the minimum of a RRIF of ``kind`` goes by when it was taken over from a spouse; None for any other
    account."""
    minimum = kind.rules.required_withdrawals
    divisor = None if minimum is None else minimum.divisor
    return divisor.birth_year if isinstance(divisor, _FirstAnnuitantsDivisor) else None


def taken_over(kind: AccountKind, person: Any, spouse: Any) -> AccountKind:
    """``kind``, a RRIF's, for one that ``spouse`` takes over from ``person``, who died: the fund goes on, so its minimum stays
    on the first annuitant's age, or on that of the spouse they elected (Information Circular IC78-18, paragraph 11;
    Income Tax Act, s.146.3(1) "minimum amount", B; Income Tax Regulations, s.7308(4)). One that was taken over before keeps its first annuitant."""
    if taken_over_birth_year(kind) is not None:
        return kind
    elected = person.profile("CA").election("rrif_spouse_age", person.model.year, False)
    return on_birth_year(kind, max(person.birth_year, spouse.birth_year) if elected else person.birth_year)


def _rrif_spouse_divisor(person: Any, spouse: Any, year: int, age: int) -> float:
    """The divisor at a younger spouse's age, for an owner who elected it; else the owner's own."""
    if person.profile("CA").election("rrif_spouse_age", year, False):
        age = min(age, spouse.age_in(year))
    return _rrif_divisor(person, year, age)


# --------------------------------------------------------------------------------------------------
# The TFSA
# --------------------------------------------------------------------------------------------------


def _tfsa_limit(person: Any, year: int) -> float:
    return _accounts_law(person, year).tfsa.annual_limit


_LIVED_IN_CANADA = resident_in_year("CA")
_LIVES_IN_CANADA = resident_of("CA")


def _of_tfsa_age(person: Any, year: int) -> bool:
    return person.age_in(year) >= _accounts_law(person, year).tfsa.eligibility_age


def _tfsa_accrues(person: Any, year: int) -> bool:
    return _LIVED_IN_CANADA(person, year) and _of_tfsa_age(person, year)


def _tfsa_eligible(person: Any, year: int) -> Eligibility:
    resident = _LIVES_IN_CANADA(person, year)
    if resident and not _of_tfsa_age(person, year):
        return Eligibility(False, "too young to open a TFSA")
    return resident


@dataclass
class TFSAState(RoomState):
    """A person's TFSA room, and the excess of a spouse who died that is to count in it
    (:class:`~life_model.countries.ca.fhsa.PassedExcess`)."""

    passed: PassedExcess | None = None


@dataclass(frozen=True)
class TFSARoom(CumulativeRoom):
    """The TFSA contribution room (see the module docstring). A withdrawal takes back an excess at once, and only what is
    left of it is restored to the room on the next January 1."""

    annual: Any = _tfsa_limit
    accrues: Any = _tfsa_accrues
    accrues_without_account: bool = True

    def open(self, person: Any, year: int, opening: float | None = None) -> TFSAState:
        return TFSAState(**vars(super().open(person, year, opening)))

    def roll(self, state: RoomState, person: Any, year: int) -> None:
        assert isinstance(state, TFSAState)
        while state.year < year:
            super().roll(state, person, state.year + 1)
            count_passed(self, state, person)
        count_passed(self, state, person)

    def record_withdrawal(self, state: RoomState, amount: float) -> None:
        cured = min(amount, max(0.0, state.contributed - state.available))
        state.contributed -= cured
        state.withdrawn += amount - cured


# --------------------------------------------------------------------------------------------------
# Over-contributions
# --------------------------------------------------------------------------------------------------


def excess_tax(person: Any, year: int, income: Any = None) -> dict[str, float]:
    """The tax on ``person``'s over-contributions in ``year`` by the return it is reported on, in CAD: a percent a month of
    the excess at the end of each month for the RRSP (Form T1-OVP), and of the highest excess in the month for the
    TFSA (Form RC243) and the FHSA (Form RC728). The months are those simulated so far. The month of a death counts for a
    TFSA and an FHSA (its excess was there at some time in it) but not for an RRSP (nobody has one at its end).
    ``income`` is the year's, for the withdrawals from RRSPs (:func:`plan_income`)."""
    out: dict[str, float] = {}
    first = MONTHS + 1 - person.model.months_in_year(year)
    last = person.model.month if year == person.model.year else MONTHS
    month_ends = last
    if person.death_period is not None and person.death_period[0] <= year:
        last = person.death_period[1] if person.death_period[0] == year else 0
        month_ends = last - 1
    for key, form in (("rrsp", "T1-OVP"), ("tfsa", "RC243"), ("fhsa", "RC728")):
        state = room_in(person, key, year)
        if state is None:
            continue
        if key == "rrsp":
            if state.contributed <= 0 and state.available >= 0 and not closing_excess(person, year):
                continue  # nothing was put in that could be above the room
            room, withdrawn = RRSPRoom(), plan_income(person, year, income)
            base = sum(room.month_end_excess(state, person, year, m, withdrawn) for m in range(first, month_ends + 1))
        else:
            base = sum(state.highest_excess(m) for m in range(first, last + 1))
        if base > 0:
            law = getattr(_accounts_law(person, year), key)
            out[form] = base * law.over_contribution_tax_pct_per_month / 100
    return out


# --------------------------------------------------------------------------------------------------
# The kinds that are not filled in
# --------------------------------------------------------------------------------------------------


class MissingRoom:
    """The contribution room of a kind whose feature is not filled in: every question raises
    :class:`~life_model.countries.ca.features.CountryFeatureMissing` naming the feature."""

    limit_group: str | None = None
    #: The room's rule flags (``account.rules``): set by the feature's real room model (the RRSP and TFSA rooms
    #: accrue without an account; a TFSA withdrawal reduces the excess at once).
    withdrawals_reduce_excess: bool = False
    accrues_without_account: bool = False

    def __init__(self, feature: str):
        self.feature = feature

    def __repr__(self) -> str:
        return f"MissingRoom({self.feature!r})"

    def open(self, person: Any, year: int, opening: float | None = None) -> RoomState:
        raise missing(self.feature)

    def roll(self, state: RoomState, person: Any, year: int) -> None:
        raise missing(self.feature)

    def remaining(self, state: RoomState, person: Any, year: int) -> float:
        raise missing(self.feature)

    def remaining_for_another(self, state: RoomState, person: Any, year: int) -> float:
        raise missing(self.feature)

    def excess(self, state: RoomState, person: Any, year: int) -> float:
        raise missing(self.feature)

    def record_contribution(self, state: RoomState, amount: float) -> None:
        raise missing(self.feature)

    def record_withdrawal(self, state: RoomState, amount: float) -> None:
        raise missing(self.feature)

    def close_year(self, state: RoomState, person: Any, year: int) -> None:
        raise missing(self.feature)

    def reaccrue(self, state: RoomState, person: Any, year: int) -> None:
        raise missing(self.feature)


def missing_rule(feature: str):
    """A rule (an eligibility check, a transfer's condition) that raises
    :class:`~life_model.countries.ca.features.CountryFeatureMissing` naming ``feature`` whenever it is asked."""

    def rule(*args: Any, **kwargs: Any) -> Any:
        raise missing(feature)

    return rule


def _rules(feature: str) -> AccountRules:
    return AccountRules(room=MissingRoom(feature), eligibility=missing_rule(feature))


#: The direct transfers between Canadian kinds: an FHSA to another, to an RRSP or to a RRIF without room, an RRSP to an
#: FHSA using FHSA room (and giving back no RRSP room), and an RRSP to another RRSP or a RRIF.
_FHSA_TRANSFERS = (Transfer("fhsa"), Transfer("rrsp"), Transfer("rrif"))
_RRSP_TRANSFERS = (
    Transfer("fhsa", uses_room=True, allowed=take_from_rrsp),
    Transfer("rrsp"),
    Transfer("rrif"),
)

_RRSP = AccountRules(
    room=RRSPRoom(),
    eligibility=rrsp_eligible,
    conversions=(RRIFConversion(),),  # type: ignore[arg-type]
    transfers=_RRSP_TRANSFERS,
)
_RRIF = AccountRules(
    eligibility=_rrif_takes_nothing,
    required_withdrawals=RequiredWithdrawals(
        start_age=lambda person, year: 0,
        divisor=_rrif_divisor,
        spouse_divisor=_rrif_spouse_divisor,
    ),
    attribution=spousal_attribution,
    transfers=(Transfer("rrif", allowed=spousal_transfer),),
)

#: Every Canadian account kind, in the order the spec lists them.
CA_ACCOUNT_KINDS = (
    AccountKind("rrsp", "CA", _RRSP, name="Registered Retirement Savings Plan", short_name="RRSP"),
    AccountKind(
        "spousal_rrsp",
        "CA",
        # A spousal plan's money keeps its contributions' years, so it moves only by its own conversion.
        replace(_RRSP, contributors=_spouse_contributes, attribution=spousal_attribution, transfers=()),
        name="Spousal RRSP",
    ),
    AccountKind(
        "rrif",
        "CA",
        _RRIF,
        name="Registered Retirement Income Fund",
        short_name="RRIF",
        minimum_name="minimum amount",
    ),
    AccountKind(
        "tfsa",
        "CA",
        AccountRules(room=TFSARoom(), eligibility=_tfsa_eligible),
        name="Tax-Free Savings Account",
        short_name="TFSA",
    ),
    AccountKind(
        "fhsa",
        "CA",
        AccountRules(room=FHSARoom(), eligibility=fhsa_eligible, transfers=_FHSA_TRANSFERS),
        name="First Home Savings Account",
        short_name="FHSA",
        # Kept for the home: a household short of cash draws its RRSPs and RRIFs first.
        draw_rank=DEFAULT_DRAW_RANK + 1,
    ),
    AccountKind("lira", "CA", _rules("group_plans"), name="Locked-in Retirement Account"),
    AccountKind("rpp_dc", "CA", _rules("group_plans"), name="Defined-contribution registered pension plan"),
)


def _treatment(code: str, waterfall: str, tax: str, *, deductible: bool = False) -> AccountTreatment:
    return AccountTreatment(
        "CA",
        code,
        (waterfall,),
        contribution_deductible=deductible,
        growth_taxed_annually=False,
        withdrawal=WithdrawalTax(basis=tax, earnings=tax),
    )


#: How Canada taxes each kind that is filled in: a withdrawal from an RRSP or a RRIF is income in full, one from a TFSA is
#: not income. A withdrawal from an FHSA is income too, unless an ``fhsa_withdrawal`` event makes it a qualifying one.
CA_TREATMENTS: Mapping[str, AccountTreatment] = MappingProxyType(
    {
        "rrsp": _treatment("rrsp", "tax_deferred", ORDINARY, deductible=True),
        "spousal_rrsp": _treatment("spousal_rrsp", "tax_deferred", ORDINARY, deductible=True),
        "rrif": _treatment("rrif", "tax_deferred", ORDINARY),
        "tfsa": _treatment("tfsa", "tax_free_earnings", EXEMPT),
        "fhsa": _treatment("fhsa", "tax_deferred", ORDINARY, deductible=True),
    }
)
