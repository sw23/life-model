# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian part of a person: :class:`CAProfile` (``person.profile("CA")``), the pack's ``profile_factory``.

It holds what Canada keeps about a person across years, and stays with them after they leave:

* ``rooms``, ``pension_records`` and ``spec_block`` (from :class:`~life_model.people.country_profile.CountryProfile`):
  the room under each Canadian account kind, the CPP and OAS records, and the person's ``people[].canada`` block
  from the household spec (a ``CanadaPerson``, or None), which the features read;
* :attr:`CAProfile.payments`: what was paid toward each tax year during it (income tax withheld, instalments,
  payroll contributions), recorded as it is paid;
* :attr:`CAProfile.returns`: each settled year's ``TaxResult``;
* :attr:`CAProfile.acb_pools`: the adjusted cost base of each security the person holds outside registered plans,
  pooled across all of their accounts (:class:`ACBPool`). This is the Canadian tax system's own record of basis:
  the engine's lots stay the engine's record, and a gain on a sale is figured from the pool.

The ACB pool's rules (the average cost on each purchase, the gain on a disposition, reinvested distributions, the
superficial-loss rule) are the ``non_registered_acb`` feature's. Until it is filled in, recording anything raises
:class:`~life_model.countries.ca.features.CountryFeatureMissing`. A pool is keyed by a security id; until lots carry
one, use :func:`pool_key` (one pooled fund per account), so holding one fund in two accounts gives two pools.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...people.country_profile import CountryProfile
from .features import missing

if TYPE_CHECKING:
    from ...people.person import Person

__all__ = ["ACBPool", "ACBPools", "CAPayments", "CAProfile", "ca_profile", "pool_key"]


@dataclass
class ACBPool:
    """One security's adjusted cost base for one person, in CAD: the ``units`` held and their total ``cost``."""

    security: str
    units: float = 0.0
    cost: float = 0.0

    @property
    def cost_per_unit(self) -> float:
        """The average cost of one unit (0.0 for an empty pool)."""
        return self.cost / self.units if self.units else 0.0

    def record_purchase(self, units: float, cost: float, month: tuple[int, int]) -> None:
        """Add ``units`` bought in ``month`` for ``cost`` (CAD, with the costs of acquiring them) to the pool.

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``non_registered_acb``
        feature is filled in."""
        raise missing("non_registered_acb")

    def record_disposition(self, units: float, proceeds: float, month: tuple[int, int]) -> float:
        """Remove ``units`` sold in ``month`` for ``proceeds`` (CAD, net of selling costs) and return the gain
        (negative for a loss), after the superficial-loss rule.

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``non_registered_acb``
        feature is filled in."""
        raise missing("non_registered_acb")

    def record_reinvested_distribution(self, units: float, amount: float, month: tuple[int, int]) -> None:
        """Add a distribution of ``amount`` reinvested in ``units`` in ``month``.

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``non_registered_acb``
        feature is filled in."""
        raise missing("non_registered_acb")


class ACBPools(dict):
    """A person's :class:`ACBPool` by security id."""

    def pool(self, security: str) -> ACBPool:
        """The pool of ``security``, created empty the first time."""
        found = self.get(security)
        if found is None:
            found = self[security] = ACBPool(security)
        return found


def pool_key(account: Any, security: str | None = None) -> str:
    """The pool id of a holding: ``security`` when the holding names one, else one pooled fund per account."""
    return security if security is not None else f"account:{account.unique_id}"


@dataclass
class CAPayments:
    """What was paid toward one tax year during it, in CAD: income tax withheld, instalments, and the payroll
    contributions withheld by item name (with the wages each was figured on)."""

    withheld: float = 0.0
    instalments: float = 0.0
    contributions: dict[str, float] = field(default_factory=dict)
    contribution_wages: dict[str, float] = field(default_factory=dict)


class CAProfile(CountryProfile):
    """A person's Canadian record (see the module docstring)."""

    def __init__(self, person: "Person", country: str = "CA"):
        super().__init__(person, country)
        #: What was paid toward each tax year, by year.
        self.payments: dict[int, CAPayments] = {}
        #: Each settled year's ``TaxResult``, by year.
        self.returns: dict[int, Any] = {}
        #: The adjusted cost base of each security held outside registered plans.
        self.acb_pools = ACBPools()

    def payments_for(self, year: int) -> CAPayments:
        """The payments toward tax year ``year`` (created empty the first time)."""
        found = self.payments.get(year)
        if found is None:
            found = self.payments[year] = CAPayments()
        return found


def ca_profile(person: "Person") -> CAProfile:
    """``person``'s Canadian profile, connecting Canada to them if it is not yet."""
    return person.connect_country("CA")
