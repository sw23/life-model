# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import html
from typing import ClassVar

from ..jurisdiction import Jurisdiction
from ..model import LifeModelAgent
from ..people.person import Person
from ..situs import assign_situs


class Apartment(LifeModelAgent):
    """A rental: ``monthly_rent`` paid with each month's bills, raised at year end."""

    # The rent escalator runs at year end, after the year's taxes (0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 10}

    def __init__(
        self,
        owner: Person,
        name: str,
        rent_monthly: float,
        rent_growth_pct: float | None = 5,
        *,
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
        """
        super().__init__(owner.model)
        assign_situs(self, owner, jurisdiction=jurisdiction, currency=currency)
        self.name = name
        self.monthly_rent = rent_monthly
        self._yearly_increase_override = rent_growth_pct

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

    def on_year_end(self):
        # Rent escalator runs after the year's rent has been paid (consume-then-advance).
        self.monthly_rent += self.monthly_rent * (self.yearly_increase / 100)
