# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The health-system hook: a country's public health coverage.

Public health coverage belongs to the country of residence. A country pack supplies a
:class:`HealthSystem` as ``Country.health_system``; the person's *active* system is their residence country's that
month (:func:`active_health_system`). It answers:

* :meth:`~HealthSystem.coverage`: the public program covering the person this month (by age and residence), or None;
* :meth:`~HealthSystem.annual_premium`: that coverage's premium for the year, in the system's currency, which the
  person's coverage agent (:class:`~life_model.healthcare.public_coverage.PublicHealthCoverage`) charges a twelfth
  of each covered month;
* :meth:`~HealthSystem.out_of_pocket_bands`: the age-banded out-of-pocket cost curve
  (:class:`~life_model.healthcare.medical_costs.MedicalCosts`), or None for no curve;
* :meth:`~HealthSystem.long_term_care_program`: the means-tested program that pays long-term care
  (:class:`MeansTestedCare`: its means test, the person's share and what it records each month;
  :class:`~life_model.healthcare.long_term_care.LongTermCare` asks it), or None;
* :meth:`~HealthSystem.advance_premium_credit`: the subsidy the system pays in advance toward a month's premium of
  a private health policy bought with its subsidy (``HealthCoverage(marketplace=...)``, bought in the system's country);
  the person pays the rest.
* :meth:`~HealthSystem.reimburse_medical`: money the system lets a household spend first, tax-free, on the year's
  medical costs when the month's bills exceed its bank (the U.S.: HSA qualified medical distributions).

A country that defines no health system has none: :class:`NoHealthSystem` covers nobody and charges nothing, and
the validator warns ``no_public_health_model`` once per such country.

**State and moves.** What a system remembers about a person (an enrolment month, for example) lives
in the person's profile for its country (``person.profile(cc).health``), so it is kept after a move and found again
on a return. :func:`switch_health_system` is the switch a move runs: the old system's
:meth:`~HealthSystem.on_leave`, then the new one's :meth:`~HealthSystem.on_enter`.

**Gaps.** A system declares ``waiting_period_months`` (how long a new resident waits for its coverage) and
``covers_abroad`` (whether it keeps covering a resident who moves away, through the next system's wait). A move into
a waiting period leaves the person uncovered for those months, counted from the first month of the new residence on
the residence timeline (:func:`coverage_now`: no premium is charged), unless the old system covers abroad, which then
charges its premium. The validator warns ``health_coverage_gap`` for such a
move; a move can carry a bridge plan instead (``Person.move(bridge_coverage=)``, a
:class:`~life_model.healthcare.public_coverage.BridgeCoverage` charged monthly for its months).

The U.S. system (:mod:`life_model.countries.us.health`) wraps Medicare with IRMAA, the ACA marketplace and Medicaid's
long-term care (:mod:`life_model.countries.us.medicaid`).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

__all__ = [
    "Coverage",
    "HealthSystem",
    "HealthSystemDefaults",
    "MeansTestedCare",
    "NoHealthSystem",
    "active_health_system",
    "coverage_gap_months",
    "coverage_now",
    "health_system_for",
    "switch_health_system",
]

#: ``(year, month)``.
YearMonth = tuple[int, int]


@dataclass(frozen=True)
class Coverage:
    """A person's public health coverage in one month: the system's country, its program and the spending category
    its premium is charged under."""

    country: str
    program: str
    premium_category: str = "public_health_premium"


@runtime_checkable
class MeansTestedCare(Protocol):
    """A means-tested program that pays long-term care (:meth:`HealthSystem.long_term_care_program`).

    A :class:`~life_model.healthcare.long_term_care.LongTermCare` agent that opts into the program (``medicaid=True``,
    the switch's legacy name) asks the program of the person's residence country each care month whether it pays
    (:meth:`eligible`) and the person's share (:meth:`patient_pay`); the program pays the rest. At each month's end it
    calls :meth:`after_month`, so the program can record what its next test reads. What a program keeps about an agent
    lives in ``care.program_state`` under the program's :attr:`name`, not on the program (one program serves every
    resident).
    """

    #: The name its payments show in events, and its key in ``care.program_state``.
    name: str

    def eligible(self, care: Any) -> bool:
        """Whether the program pays ``care``'s month (a ``LongTermCare`` agent): its means test."""
        ...

    def patient_pay(self, care: Any, cost: float, **inputs: Any) -> float:
        """The person's share of ``cost`` (a care month's cost) under the program; the program pays the rest.
        ``inputs`` are the program's own inputs given in place of what it recorded (a test's or a what-if's)."""
        ...

    def after_month(self, care: Any) -> None:
        """Called at the end of each month, in care or not, for an agent that opts into the program while the person
        lives in the program's country: record what the next month's test reads."""
        ...


@runtime_checkable
class HealthSystem(Protocol):
    """A country's public health system. Packs implement it with plain classes."""

    #: The country code and the currency its premiums are in.
    country: str
    currency: str

    def coverage(self, person: Any, year: int, month: int) -> Coverage | None:
        """The public program covering ``person`` in ``year``-``month`` while they live here, or None."""
        ...

    def annual_premium(self, person: Any, year: int) -> float:
        """The year's premium for ``person``'s coverage, in :attr:`currency`."""
        ...

    def on_covered(self, person: Any, coverage: Coverage, month: YearMonth) -> None:
        """Called each month ``coverage`` is charged, before its premium (the U.S. logs the Medicare enrolment once)."""
        ...

    def out_of_pocket_bands(self, model: Any) -> "Sequence[Any] | None":
        """The age bands of out-of-pocket costs (``max_age``, ``annual_cost`` in start-year money), or None."""
        ...

    def long_term_care_program(self, person: Any) -> MeansTestedCare | None:
        """The means-tested program that pays ``person``'s long-term care, or None."""
        ...

    def advance_premium_credit(self, policy: Any, premium: float) -> float:
        """The subsidy paid in advance toward ``premium``, this month's premium of ``policy`` (a HEALTH ``Insurance``
        bought here with this system's subsidy, ``policy.coverage.marketplace``), in the policy's currency. Called once for
        each covered month; the system records on the policy what its return needs."""
        ...

    def reimburse_medical(self, unit: Any, shortfall: float) -> float:
        """When the month's bills exceed the payment unit ``unit``'s bank by ``shortfall`` (the payment currency), pay
        this year's medical costs tax-free from the accounts the system lets pay them, before the waterfall draws
        anything; returns the amount raised. Asked of every country the model involves."""
        ...

    def on_enter(self, person: Any, month: YearMonth) -> None:
        """Called when this becomes ``person``'s active system (a move here)."""
        ...

    def on_leave(self, person: Any, month: YearMonth) -> None:
        """Called when ``person`` stops being covered here (a move away); the profile's state is kept."""
        ...


class HealthSystemDefaults:
    """The protocol's defaults, for a health system class to inherit: no coverage, no premium, no out-of-pocket
    curve, no long-term-care program and no premium subsidy; nothing to record on coverage or a move; no waiting period on arrival and no
    coverage abroad."""

    #: Months a new resident waits before the system covers them.
    waiting_period_months: int = 0
    #: Whether the system keeps covering a resident who moves abroad, until the next system covers them.
    covers_abroad: bool = False

    def coverage(self, person: Any, year: int, month: int) -> Coverage | None:
        return None

    def annual_premium(self, person: Any, year: int) -> float:
        return 0.0

    def on_covered(self, person: Any, coverage: Coverage, month: YearMonth) -> None:
        return None

    def out_of_pocket_bands(self, model: Any) -> "Sequence[Any] | None":
        return None

    def long_term_care_program(self, person: Any) -> MeansTestedCare | None:
        return None

    def advance_premium_credit(self, policy: Any, premium: float) -> float:
        return 0.0

    def reimburse_medical(self, unit: Any, shortfall: float) -> float:
        return 0.0

    def on_enter(self, person: Any, month: YearMonth) -> None:
        return None

    def on_leave(self, person: Any, month: YearMonth) -> None:
        return None


class NoHealthSystem(HealthSystemDefaults):
    """The health system of a country that defines none: it covers nobody (the ``no_public_health_model`` warning)."""

    def __init__(self, country: str, currency: str):
        self.country = country
        self.currency = currency

    def __repr__(self) -> str:
        return f"NoHealthSystem({self.country!r})"


_NONE: dict[str, NoHealthSystem] = {}


def health_system_for(country: str) -> HealthSystem:
    """``country``'s health system: ``Country.health_system``, or a :class:`NoHealthSystem` for a country without one."""
    from .countries import get_country

    pack = get_country(country)
    if pack.health_system is not None:
        return pack.health_system
    found = _NONE.get(country)
    if found is None or found.currency != pack.currency.code:
        found = _NONE[country] = NoHealthSystem(country, pack.currency.code)
    return found


def active_health_system(person: Any) -> HealthSystem:
    """The health system of ``person``'s residence this month."""
    return health_system_for(person.residence.country)


def switch_health_system(person: Any, old: str, new: str, month: YearMonth) -> None:
    """Switch ``person`` from country ``old``'s health system to ``new``'s in ``month`` (a move): the old
    system's :meth:`~HealthSystem.on_leave`, then the new one's :meth:`~HealthSystem.on_enter`. Each system's state
    stays in the person's profile for its country, so a return finds it again. A waiting period is read from the
    residence timeline (:func:`coverage_now`)."""
    if old == new:
        return
    health_system_for(old).on_leave(person, month)
    health_system_for(new).on_enter(person, month)


def coverage_gap_months(old: str, new: str) -> int:
    """The months a move from ``old`` to ``new`` leaves a person without public health coverage: ``new``'s waiting
    period, unless ``old``'s system covers abroad."""
    if old == new or getattr(health_system_for(old), "covers_abroad", False):
        return 0
    return getattr(health_system_for(new), "waiting_period_months", 0)


#: The coverage name of a system that covers a former resident abroad during the next system's wait.
COVERAGE_ABROAD = "coverage_abroad"


def coverage_now(person: Any, year: int, month: int) -> "tuple[HealthSystem, Coverage | None]":
    """The health system that covers ``person`` in ``year``-``month`` and its coverage (None: not covered): the
    residence country's, except during its waiting period after a move (the first ``waiting_period_months`` of the
    residence on the timeline), when nobody covers them unless the old system covers abroad."""
    system = health_system_for(person.residence_at(year, month).country)
    waiting = getattr(system, "waiting_period_months", 0)
    if waiting > 0:
        before = _arrived_from(person, system.country, year, month, waiting)
        if before is not None:
            old = health_system_for(before)
            if getattr(old, "covers_abroad", False):
                return old, Coverage(old.country, COVERAGE_ABROAD)
            return system, None
    return system, system.coverage(person, year, month)


def _arrived_from(person: Any, country: str, year: int, month: int, months: int) -> "str | None":
    """The country ``person`` lived in before their residence in ``country`` began, when it began in the last ``months``
    months up to ``year``-``month`` (this month included); None when they have lived there longer (months before the
    run count as the timeline's first residence)."""
    index = year * 12 + month - 1
    for back in range(1, months + 1):
        earlier = index - back
        place = person.residence_at(earlier // 12, earlier % 12 + 1).country
        if place != country:
            return place
    return None
