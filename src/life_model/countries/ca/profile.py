# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian part of a person: :class:`CAProfile` (``person.profile("CA")``), the pack's ``profile_factory``.

It holds what Canada keeps about a person across years, and stays with them after they leave:

* ``rooms``, ``pension_records``, ``pension_inputs`` and ``elections`` (from :class:`~life_model.people.country_profile.CountryProfile`):
  the room under each Canadian account kind, the CPP and OAS records, the person's CPP and OAS
  entries from the household spec and their pension-split elections, which the features read;
* :attr:`CAProfile.payments`: what was paid toward each tax year during it (income tax withheld, instalments,
  payroll contributions), recorded as it is paid;
* :attr:`CAProfile.returns`: each settled year's ``TaxResult``;
* :attr:`CAProfile.carryforwards`: the gifts, net capital losses and minimum tax each settled return left for later
  ones;
* :attr:`CAProfile.pension_adjustments` and :attr:`CAProfile.attributed`: what the RRSP room and the spousal RRSP's
  attribution read of earlier years;
* :attr:`CAProfile.acb_pools`: the adjusted cost base of the person's holdings outside registered plans, in CAD
  (:class:`ACBPools`): one pool per security across all of their accounts (the accounts naming the same
  ``security``; an account without one is its own pool). This is the Canadian tax system's own record of basis
  (``keeps_basis``): the tax system routes every purchase, sale, gift and step-up to it by value
  (``CATaxSystem.record_basis``, a :class:`~life_model.tax_system.BasisChange`), the engine's lots stay the
  engine's record, and the return books the pool's gains in place of the engine's.

The pool's rules (the average cost in CAD at each transaction's rate, the gain on a disposition, the superficial-loss
rule) are the ``non_registered_acb`` feature's: until it is filled in, :meth:`ACBPools.record` and
:meth:`ACBPools.gain` raise :class:`~life_model.countries.ca.features.CountryFeatureMissing`. The neutral
:class:`~life_model.cross_border.PoolBasis` they extend already keeps a value-based average-cost pool per security.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...cross_border import PoolBasis
from ...people.country_profile import CountryProfile
from .facts import NO_CARRYFORWARDS, Carryforwards
from .features import missing

if TYPE_CHECKING:
    from ...people.person import Person

__all__ = ["ACBPools", "CAPayments", "CAProfile", "Withheld", "ca_profile"]


class ACBPools(PoolBasis):
    """A person's adjusted cost base by security, in CAD (see the module docstring): a
    :class:`~life_model.cross_border.PoolBasis` pooled by security across the person's accounts. ``gains`` keeps
    each disposition's gain by year for the return (``gains_by_source``)."""

    def __init__(self) -> None:
        super().__init__("CAD", by_security=True)

    def record(self, change: Any) -> None:
        """Keep the pool of ``change``'s account through a purchase (cost in CAD at the transaction's rate), a
        reinvested distribution, a sale (the average cost of the part sold, and the gain after the superficial-loss
        rule), a gift and a step-up.

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``non_registered_acb``
        feature is filled in."""
        raise missing("non_registered_acb")

    def gain(self, disposition: Any, person: Any) -> Any:
        """The gain on ``disposition`` (a deemed disposition) over the pool's cost, in CAD.

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``non_registered_acb``
        feature is filled in."""
        raise missing("non_registered_acb")


@dataclass(frozen=True)
class Withheld:
    """One contribution an employer withheld (``employer``: the record its jobs share), in CAD: its item ``name``, the
    ``month``, the ``amount`` and the ``wages`` it was figured on."""

    employer: Any
    month: int
    name: str
    amount: float
    wages: float


@dataclass
class CAPayments:
    """What was paid toward one tax year during it, in CAD: income tax withheld, instalments, and the payroll
    contributions withheld by item name (with the wages each was figured on, and by employer)."""

    withheld: float = 0.0
    instalments: float = 0.0
    contributions: dict[str, float] = field(default_factory=dict)
    contribution_wages: dict[str, float] = field(default_factory=dict)
    by_employer: list[Withheld] = field(default_factory=list)
    #: Lump sums each payer paid (a pension plan or an account), by its ``unique_id``: the rate withheld is on the total.
    lump_sums: dict[int, float] = field(default_factory=dict)

    def employer_wages(self, employer: Any, name: str, months: range) -> float:
        """The wages ``employer`` withheld the contribution ``name`` on in ``months``."""
        return sum(w.wages for w in self.by_employer if w.employer is employer and w.name == name and w.month in months)


class CAProfile(CountryProfile):
    """A person's Canadian record (see the module docstring)."""

    def __init__(self, person: "Person", country: str = "CA"):
        super().__init__(person, country)
        #: What was paid toward each tax year, by year.
        self.payments: dict[int, CAPayments] = {}
        #: Each settled year's ``TaxResult``, by year.
        self.returns: dict[int, Any] = {}
        #: What each settled return left for later ones, by the first year it is for (:meth:`carried_into`).
        self.carryforwards: dict[int, Carryforwards] = {}
        #: The pension adjustments of each closed year (they reduce the next year's RRSP room).
        self.pension_adjustments: dict[int, float] = {}
        #: What the person reported of a spouse's withdrawals from spousal plans, by year (Form T2205).
        self.attributed: dict[int, float] = {}
        #: The adjusted cost base of the holdings outside registered plans, by security.
        self.acb_pools = ACBPools()

    def carried_into(self, year: int) -> Carryforwards:
        """The gifts, capital losses and minimum tax that returns before ``year`` left it."""
        first = max((since for since in self.carryforwards if since <= year), default=None)
        return NO_CARRYFORWARDS if first is None else self.carryforwards[first]

    def payments_for(self, year: int) -> CAPayments:
        """The payments toward tax year ``year`` (created empty the first time)."""
        found = self.payments.get(year)
        if found is None:
            found = self.payments[year] = CAPayments()
        return found


def ca_profile(person: "Person") -> CAProfile:
    """``person``'s Canadian profile, connecting Canada to them if it is not yet."""
    return person.connect_country("CA")
