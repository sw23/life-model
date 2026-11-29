# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The health-system hook (Plan 38-D4): a country's public health coverage.

Public health coverage belongs to the country of residence (Plan 35 D3). A country pack supplies a
:class:`HealthSystem` as ``Country.health_system``; the person's *active* system is their residence country's that
month (:func:`active_health_system`). It answers:

* :meth:`~HealthSystem.coverage`: the public program covering the person this month (by age and residence), or None;
* :meth:`~HealthSystem.annual_premium`: that coverage's premium for the year, in the system's currency, which the
  person's coverage agent (:class:`~life_model.healthcare.public_coverage.PublicHealthCoverage`) charges a twelfth
  of each covered month;
* :meth:`~HealthSystem.out_of_pocket_bands`: the age-banded out-of-pocket cost curve
  (:class:`~life_model.healthcare.medical_costs.MedicalCosts`), or None for no curve;
* :meth:`~HealthSystem.long_term_care_program`: the means-tested program that pays long-term care
  (:class:`MeansTestedCare`; :class:`~life_model.healthcare.long_term_care.LongTermCare` asks it), or None.

A country that defines no health system has none: :class:`NoHealthSystem` covers nobody and charges nothing, and
the validator warns ``no_public_health_model`` once per such country.

**State and moves.** What a system remembers about a person (an enrolment, for a later late-enrolment penalty) lives
in the person's profile for its country (``person.profile(cc).health``), so it is kept after a move and found again
on a return. :func:`switch_health_system` is the switch a move runs (Plan 38.5): the old system's
:meth:`~HealthSystem.on_leave`, then the new one's :meth:`~HealthSystem.on_enter`.

The U.S. system (:mod:`life_model.countries.us.health`) wraps Medicare with IRMAA, the ACA marketplace and Medicaid's
long-term care.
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
    """A means-tested program that pays long-term care (U.S. Medicaid)."""

    #: The name its payments show (``"Medicaid"``).
    name: str

    def eligible(self, care: Any) -> bool:
        """Whether the program pays ``care``'s month (a ``LongTermCare`` agent): the means test."""
        ...

    def patient_pay(self, care: Any, cost: float) -> float:
        """The person's share of ``cost`` (a care month's cost) under the program; the program pays the rest."""
        ...


@runtime_checkable
class HealthSystem(Protocol):
    """A country's public health system (Plan 38-D4). Packs implement it with plain classes (Plan 35 D17)."""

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

    def on_enter(self, person: Any, month: YearMonth) -> None:
        """Called when this becomes ``person``'s active system (a move here)."""
        ...

    def on_leave(self, person: Any, month: YearMonth) -> None:
        """Called when ``person`` stops being covered here (a move away); the profile's state is kept."""
        ...


class HealthSystemDefaults:
    """The protocol's defaults, for a health system class to inherit: no coverage, no premium, no out-of-pocket
    curve and no long-term-care program; nothing to record on coverage or a move."""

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
    """Switch ``person`` from country ``old``'s health system to ``new``'s in ``month`` (a move, Plan 38.5): the old
    system's :meth:`~HealthSystem.on_leave`, then the new one's :meth:`~HealthSystem.on_enter`. Each system's state
    stays in the person's profile for its country, so a return finds it again."""
    if old == new:
        return
    health_system_for(old).on_leave(person, month)
    health_system_for(new).on_enter(person, month)
