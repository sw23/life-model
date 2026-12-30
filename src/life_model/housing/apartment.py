# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import html
from typing import ClassVar

from ..jurisdiction import Jurisdiction
from ..model import Event, LifeModelAgent
from ..people.person import Person
from ..situs import assign_situs


class Apartment(LifeModelAgent):
    """A rental: ``monthly_rent`` paid with each month's bills, raised at year end. After the renter's death it goes on
    for a surviving spouse, and for another heir only with ``kept_by_heir`` (:meth:`settle_owner_death`)."""

    # The rent escalator runs at year end, after the year's taxes (0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 10}

    def __init__(
        self,
        owner: Person,
        name: str,
        rent_monthly: float,
        rent_growth_pct: float | None = 5,
        *,
        kept_by_heir: bool = False,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Apartment

        Args:
            owner (Person): Primary resident or person paying apartment rent.
            name (string): Apartment Name.
            rent_monthly (float): Amount of rent charged monthly.
            rent_growth_pct (float, optional): Percentage of rent increase every year. Pass None to
                increase with the economy's inflation each year. Defaults to 5.
            kept_by_heir (bool): Whether an heir other than a surviving spouse goes on renting it after the renter's
                death, as somebody who lives there would. By default the rent ends at the death.
        """
        super().__init__(owner.model)
        assign_situs(self, owner, jurisdiction=jurisdiction, currency=currency)
        self.name = name
        self.monthly_rent = rent_monthly
        self._yearly_increase_override = rent_growth_pct
        self.kept_by_heir = kept_by_heir

        # Register with the model registry
        self.model.registries.apartments.register(owner, self)

    @property
    def yearly_increase(self) -> float:
        """Yearly percentage rent increase: the explicit override if set, else the economy's inflation."""
        if self._yearly_increase_override is not None:
            return self._yearly_increase_override
        return self.model.economy.inflation(self.model.year)

    @yearly_increase.setter
    def yearly_increase(self, value: float | None) -> None:
        self._yearly_increase_override = value

    @property
    def yearly_rent(self):
        return self.monthly_rent * 12

    def _repr_html_(self):
        return f"{html.escape(self.name)}, monthly rent ${self.monthly_rent:,}"

    def settle_owner_death(self, renter: Person, heir: Person | None, *, is_spouse: bool = False) -> None:
        """End the rental at the death of ``renter``, unless ``heir`` is the surviving spouse or it is
        :attr:`kept_by_heir`: then it passes with the estate.

        The renter's bills of the month of the death are not paid, so the last rent of one that ends is the month
        before's. Whoever takes a rental over pays from the month of the death.
        """
        if heir is not None and (is_spouse or self.kept_by_heir):
            return
        self.model.registries.apartments.unregister(renter, self)
        self.remove()
        if heir is not None:  # else it is one more thing dissolved with the estate
            self.model.event_log.add(Event(f"the rent for {self.name} ended at {renter.name}'s death"))

    def on_year_end(self):
        # Rent escalator runs after the year's rent has been paid (consume-then-advance).
        self.monthly_rent += self.monthly_rent * (self.yearly_increase / 100)
