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
  the contributor's income (Form T2205, :func:`spousal_attribution`).
* **RRIF**: takes no contributions, and pays each year at least a percent of its value on January 1, by the owner's age
  then, from the year after it is set up. The owner can elect to use a younger spouse's age
  (the ``rrif_spouse_age`` election).
* **TFSA** (:class:`TFSARoom`): the year's limit from the eligibility age, carried forward, with a withdrawal restored on
  the next January 1. ``opening_room`` is the CRA's figure; without it the first year has that year's limit only.
* **FHSA**: its room, deduction and end are :mod:`~life_model.countries.ca.fhsa`'s. The **Home Buyers' Plan**
  (:mod:`~life_model.countries.ca.hbp`) takes repayments out of the year's RRSP contributions: they use no room.
* An over-contribution is taxed each month (:func:`excess_tax`): on what an RRSP's exceeds the allowance at the month's
  end, and on a TFSA's or an FHSA's highest excess in the month.

The other kinds belong to a feature that is not filled in (:data:`KIND_FEATURES`), and their rules raise
:class:`~life_model.countries.ca.features.CountryFeatureMissing`: the room (:class:`MissingRoom`), the eligibility
rule. So opening an account of an unfilled
kind fails at once rather than running with no limits.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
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
    resident_in_year,
    resident_of,
)
from ...tax_system import EXEMPT, ORDINARY, AccountTreatment, WithdrawalTax
from .features import missing
from .fhsa import FHSARoom, fhsa_eligible, take_from_rrsp

__all__ = [
    "CA_ACCOUNT_KINDS",
    "CA_TREATMENTS",
    "KIND_FEATURES",
    "MissingRoom",
    "RRSPRoom",
    "TFSARoom",
    "attributable",
    "convert",
    "excess_tax",
    "missing_rule",
    "rrsp_deduction",
    "rrsp_eligible",
    "spousal_attribution",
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
    """The pension adjustments of the jobs that paid ``person`` in ``year`` (``jobs[].canada``), in CAD."""
    from .. import item_block

    total = 0.0
    for job in person.jobs:
        block = item_block(job, "CA")
        if block is not None and block.pension_adjustment and job.payroll_wages_in(year) > 0:
            total += block.pension_adjustment
    return total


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

    def remaining(self, state: RoomState, person: Any, year: int) -> float:
        plan = person.profile("CA").hbp
        return max(0.0, state.available - state.contributed + self._outside(person, year, plan.most_designated(year)))

    def excess(self, state: RoomState, person: Any, year: int) -> float:
        allowance = _accounts_law(person, year).rrsp.over_contribution_allowance
        outside = self._outside(person, year, person.profile("CA").hbp.designated(year))
        return max(0.0, state.contributed - outside - state.available - allowance)

    @staticmethod
    def _outside(person: Any, year: int, repayments: float) -> float:
        """The contributions that use no room: ``repayments`` of the Home Buyers' Plan, and those it keeps from being
        deducted."""
        return repayments + person.profile("CA").hbp.not_deductible.get(year, 0.0)

    def close_year(self, state: RoomState, person: Any, year: int) -> None:
        if year not in state.earned:
            state.earned[year] = self.earned_income(person, year)
            person.profile("CA").pension_adjustments[year] = pension_adjustment(person, year)
            state.contributed -= person.profile("CA").hbp.close_year(year)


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
        return _conversion_age()


@cache
def _conversion_age() -> int:
    from .config import CAConfigModel

    config = CAConfigModel.load_defaults()
    return config.tax_years[config.published_years()[-1]].accounts.rrif.conversion_age


def convert(account: Any, to_kind: str) -> None:
    """Make ``account`` an account of ``to_kind`` now, as the engine does at the conversion age: the balance and the
    contributions stay, and the change is logged."""
    from ...account.rules import kind_for
    from ...model import Event, EventKind

    old = account.kind
    account.model.registries.accounts_by_kind.unregister(account)
    account.kind = kind_for(old.country, to_kind)
    account._register_kind()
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


def taxable_withdrawal(account: Any, amount: float) -> float:
    """Withdraw ``amount`` (before tax) from ``account``: it is income, tax is withheld at the lump-sum rate for it, and the
    rest goes to the owner's bank. Returns what was withdrawn."""
    from ...ledger import FlowKind
    from .tax_system import CA_TAX_SYSTEM

    gross = account.distribute(min(amount, account.balance))
    if gross <= 0:
        return 0.0
    items = [item for item in account.withholding_on(gross) if item.employee > 0]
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


def attributable(contributed: Mapping[int, float], attributed: Mapping[int, float], year: int) -> float:
    """What the contributor still has to report of withdrawals in ``year`` (Form T2205, line 6 less line 7): the
    contributions ``contributed`` (by year) of ``year`` and the two years before, less the part of those that
    withdrawals of earlier years (``attributed``, by year) were already applied to, oldest contribution first."""
    left = dict(contributed)
    for when in sorted(y for y in attributed if y < year):
        used = attributed[when]
        for vintage in range(when - 2, when + 1):
            taken = min(used, left.get(vintage, 0.0))
            if taken > 0:
                left[vintage] -= taken
                used -= taken
    return sum(left.get(vintage, 0.0) for vintage in range(year - 2, year + 1))


def _attributed_income(contributor: Any, owner: Any) -> float:
    """What ``contributor`` has already been given this year of ``owner``'s withdrawals, in CAD."""
    return sum(
        entry.amount
        for entry in contributor.income.entries
        if getattr(entry.origin, "kind", None) is not None and entry.origin.person is owner
    )


def spousal_attribution(account: Any, amount: float, year: int) -> dict:
    """The part of a withdrawal of ``amount`` that is the contributor's income (Form T2205): up to their contributions to
    every spousal plan of the owner in the year and the two before that no earlier withdrawal was applied to. From a
    RRIF only what is above the year's minimum counts. A contributor who has died, is no longer the spouse or
    lives outside Canada reports nothing."""
    owner = account.person
    contributor = owner.spouse
    if contributor is None or contributor.is_deceased or "CA" not in contributor.profiles:
        return {}
    contributed: dict[int, float] = {}
    for plan in owner.model.registries.registered_accounts.get_items(owner):
        for when, given in plan.contributions_by.get(contributor, {}).items():
            contributed[when] = contributed.get(when, 0.0) + given
    if not contributed or owner.residence.country != "CA" or contributor.residence.country != "CA":
        return {}
    this_year = _attributed_income(contributor, owner)
    available = attributable(contributed, contributor.profile("CA").attributed, year) - this_year
    if account.kind.code == "rrif":
        available = min(available, account.withdrawals_ytd - account.minimum.amount - this_year)
    part = min(amount, available)
    return {contributor: part} if part > 0 else {}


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


@dataclass(frozen=True)
class TFSARoom(CumulativeRoom):
    """The TFSA contribution room (see the module docstring). A withdrawal takes back an excess at once, and only what is
    left of it is restored to the room on the next January 1."""

    annual: Any = _tfsa_limit
    accrues: Any = _tfsa_accrues
    accrues_without_account: bool = True

    def record_withdrawal(self, state: RoomState, amount: float) -> None:
        cured = min(amount, max(0.0, state.contributed - state.available))
        state.contributed -= cured
        state.withdrawn += amount - cured


# --------------------------------------------------------------------------------------------------
# Over-contributions
# --------------------------------------------------------------------------------------------------


def excess_tax(person: Any, year: int) -> dict[str, float]:
    """The tax on ``person``'s over-contributions in ``year`` by the return it is reported on, in CAD: a percent a month of
    the excess at the end of each month for the RRSP (Form T1-OVP), and of the highest excess in the month for the
    TFSA (Form RC243) and the FHSA (Form RC728; through the month of a death). The months are those simulated so far."""
    rooms = person.profile("CA").rooms
    law = None
    out: dict[str, float] = {}
    months = range(1, (person.model.month if year == person.model.year else 12) + 1)
    for key, form in (("rrsp", "T1-OVP"), ("tfsa", "RC243"), ("fhsa", "RC728")):
        state = rooms.get(key)
        if state is None or state.year != year:
            continue
        if not (state.excess_carried or state.excess_by_month):
            continue
        law = law or _accounts_law(person, year)
        if key == "fhsa" and person.death_period is not None:
            months = range(1, person.death_period[1] + 1)
        base = sum(_month_end_excess(state, m) if key == "rrsp" else state.highest_excess(m) for m in months)
        if base > 0:
            out[form] = base * getattr(law, key).over_contribution_tax_pct_per_month / 100
    return out


def _month_end_excess(state: RoomState, month: int) -> float:
    """The excess at the end of ``month``: what the latest change up to it left, else what was carried into the year."""
    changed = [m for m in state.excess_after if m <= month]
    return state.excess_after[max(changed)] if changed else state.excess_carried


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
    transfers=(Transfer("rrif"),),
)

#: Every Canadian account kind, in the order the spec lists them.
CA_ACCOUNT_KINDS = (
    AccountKind("rrsp", "CA", _RRSP, name="Registered Retirement Savings Plan"),
    AccountKind(
        "spousal_rrsp",
        "CA",
        # A spousal plan's money keeps its contributions' years, so it moves only by its own conversion.
        replace(_RRSP, contributors=_spouse_contributes, attribution=spousal_attribution, transfers=()),
        name="Spousal RRSP",
    ),
    AccountKind("rrif", "CA", _RRIF, name="Registered Retirement Income Fund"),
    AccountKind(
        "tfsa", "CA", AccountRules(room=TFSARoom(), eligibility=_tfsa_eligible), name="Tax-Free Savings Account"
    ),
    AccountKind(
        "fhsa",
        "CA",
        AccountRules(room=FHSARoom(), eligibility=fhsa_eligible, transfers=_FHSA_TRANSFERS),
        name="First Home Savings Account",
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
