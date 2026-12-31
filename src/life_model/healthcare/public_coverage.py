# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's public health coverage, charged by the health system of where they live.

``PublicHealthCoverage`` is an opt-in per-person agent. Each month it asks the person's active health system (their
residence country's, :func:`~life_model.health_system.active_health_system`) for their
:meth:`~life_model.health_system.HealthSystem.coverage`; in a covered month it charges a twelfth of the system's
:meth:`~life_model.health_system.HealthSystem.annual_premium` through ``person.spending.add_expense`` (converted
from the system's currency to the spending's), so it settles with every other bill. A month without coverage (too
young for it, or living in a country with no public health model) charges nothing. After a move the new country's
system answers, so the same agent follows the person.

In a model with more than one country, a move into a system's waiting period leaves the person uncovered for those
months unless the old system covers abroad (:func:`~life_model.health_system.coverage_now`). A move can buy a
:class:`BridgeCoverage` plan for the gap.

The U.S. spelling is :class:`~life_model.countries.us.agents.medicare.Medicare`, whose U.S. system covers a U.S. resident
from the Medicare eligibility age and charges Part B and Part D with IRMAA.
"""

from collections.abc import Mapping
from typing import ClassVar, cast

from ..health_system import active_health_system, coverage_now
from ..model import LifeModel, LifeModelAgent, snap_money
from ..people.person import Person


class PublicHealthCoverage(LifeModelAgent):
    """Public health coverage premiums, charged a twelfth of the active system's yearly premium each covered month."""

    STATS_OWNED = frozenset({"stat_medical_costs"})
    #: Each month's cost is converted as it is charged: a move changes the currency it is charged in.
    STATS_IN_REPORTING_CURRENCY = True

    def __init__(self, person: Person):
        """Model a person's public health coverage.

        Args:
            person: The person covered (by the health system of the country they live in each month).
        """
        super().__init__(cast(LifeModel, person.model))
        self.model: LifeModel = cast(LifeModel, self.model)
        self.person = person
        self.stat_medical_costs = 0.0
        #: This year's premiums (``stat_medical_costs``, which is in the reporting currency) by the currency each was
        #: booked in, for a tax system that deducts them in its own currency.
        self.costs_by_currency: dict[str, float] = {}
        # The last month's premium, as ``(period, amount, currency, spending category)``.
        self._month_charge: tuple | None = None

    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {"costs": "costs_by_currency"}

    def resume_year(self, figures) -> None:
        super().resume_year({"costs": dict(figures.get("costs", {}))})
        self.stat_medical_costs = sum(self.person.in_reporting(v, code) for code, v in self.costs_by_currency.items())

    def on_year_start(self):
        self.costs_by_currency = {}

    def settle_at_death(self) -> None:
        """Take off this month's premium when it is not paid: it dies with the person's bills of the month."""
        if self._month_charge is None:
            return
        period, premium, currency, category = self._month_charge
        if period == self.model.period and self.person.spending.owes(category):
            self._month_charge = None
            unpaid = self.person.in_reporting(premium, currency)
            self.stat_medical_costs = max(0.0, snap_money(self.stat_medical_costs - unpaid))
            self.costs_by_currency[currency] = max(0.0, self.costs_by_currency[currency] - premium)

    def pre_step(self):
        person = self.person
        if person.is_deceased:
            return
        model = self.model
        if model.multi_country:
            system, coverage = coverage_now(person, model.year, model.month)
        else:
            system = active_health_system(person)
            coverage = system.coverage(person, model.year, model.month)
        if coverage is None:
            return
        system.on_covered(person, coverage, (model.year, model.month))
        premium = system.annual_premium(person, model.year) / 12
        # Into the spending's currency, which its bills are paid in (a move restates it).
        currency = person.spending.currency or person.currency
        if system.currency != currency:
            premium = model.fx.convert(premium, system.currency, currency)
        self.stat_medical_costs = snap_money(self.stat_medical_costs + person.in_reporting(premium, currency))
        self.costs_by_currency[currency] = self.costs_by_currency.get(currency, 0.0) + premium
        self._month_charge = (model.period, premium, currency, coverage.premium_category)
        person.spending.add_expense(premium, category=coverage.premium_category)


class BridgeCoverage(LifeModelAgent):
    """A private health plan bought at a move for a coverage gap: ``monthly_premium`` (in ``currency``) charged to the
    person's spending under ``bridge_health_premium`` for ``months`` months, from the month it is bought (that month's
    charged at once, the rest in each month's ``pre_step``)."""

    STATS_OWNED = frozenset({"stat_medical_costs"})
    #: Each month's cost is converted as it is charged: a move changes the currency it is charged in.
    STATS_IN_REPORTING_CURRENCY = True

    def __init__(self, person: Person, *, months: int, monthly_premium: float, currency: str):
        super().__init__(cast(LifeModel, person.model))
        if months < 1 or monthly_premium < 0:
            raise ValueError("a bridge plan needs at least one month and a non-negative premium")
        self.person = person
        self.months = months
        self.monthly_premium = monthly_premium
        self.currency = currency
        #: The months charged so far.
        self.charged = 0
        self.stat_medical_costs = 0.0
        self._last: tuple[int, int] | None = None
        self._charge()

    def pre_step(self):
        self._charge()

    def _charge(self) -> None:
        person = self.person
        now = (self.model.year, self.model.month)
        if self.charged >= self.months or person.is_deceased or self._last == now:
            return
        self._last = now
        premium = self.monthly_premium
        currency = person.spending.currency or person.currency
        if currency != self.currency:
            premium = self.model.fx.convert(premium, self.currency, currency)
        self.stat_medical_costs = snap_money(self.stat_medical_costs + person.in_reporting(premium, currency))
        person.spending.add_expense(premium, category="bridge_health_premium")
        self.charged += 1
