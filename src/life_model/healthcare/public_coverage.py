# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's public health coverage, charged by the health system of where they live (Plan 38-D4).

``PublicHealthCoverage`` is an opt-in per-person agent. Each month it asks the person's active health system (their
residence country's, :func:`~life_model.health_system.active_health_system`) for their
:meth:`~life_model.health_system.HealthSystem.coverage`; in a covered month it charges a twelfth of the system's
:meth:`~life_model.health_system.HealthSystem.annual_premium` through ``person.spending.add_expense`` (converted
from the system's currency to the spending's), so it settles with every other bill. A month without coverage (too
young for it, or living in a country with no public health model) charges nothing. After a move the new country's
system answers, so the same agent follows the person.

The U.S. spelling is :class:`~life_model.healthcare.medicare.Medicare`, whose U.S. system covers a U.S. resident
from the Medicare eligibility age and charges Part B and Part D with IRMAA.
"""

from typing import cast

from ..health_system import active_health_system
from ..model import LifeModel, LifeModelAgent, snap_money
from ..people.person import Person


class PublicHealthCoverage(LifeModelAgent):
    """Public health coverage premiums, charged a twelfth of the active system's yearly premium each covered month."""

    STATS_OWNED = frozenset({"stat_medical_costs"})

    def __init__(self, person: Person):
        """Model a person's public health coverage.

        Args:
            person: The person covered (by the health system of the country they live in each month).
        """
        super().__init__(cast(LifeModel, person.model))
        self.model: LifeModel = cast(LifeModel, self.model)
        self.person = person
        self.stat_medical_costs = 0.0

    def pre_step(self):
        person = self.person
        if person.is_deceased:
            return
        model = self.model
        system = active_health_system(person)
        coverage = system.coverage(person, model.year, model.month)
        if coverage is None:
            return
        system.on_covered(person, coverage, (model.year, model.month))
        premium = system.annual_premium(person, model.year) / 12
        # Into the spending's currency, which its bills are paid in (a move restates it, Plan 38-D5).
        currency = person.spending.currency or person.currency
        if system.currency != currency:
            premium = model.fx.convert(premium, system.currency, currency)
        self.stat_medical_costs = snap_money(self.stat_medical_costs + premium)
        person.spending.add_expense(premium, category=coverage.premium_category)
