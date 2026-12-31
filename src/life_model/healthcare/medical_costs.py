# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Age-related out-of-pocket medical cost curve.

``MedicalCosts`` is an opt-in per-person agent. Each year it looks up the person's age band in the
configured cost curve, indexes it by cumulative *medical* inflation (CPI plus a health-spending
premium), and charges the result through ``person.spending.add_expense`` so it settles with every
other bill. The curve captures chronic-care and general medical spend inside a single age band
rather than modeling each condition separately (a documented simplification).

The curve is the health system's of the country the person lives in that month
(:meth:`~life_model.health_system.HealthSystem.out_of_pocket_bands`; the U.S.: the configured
``healthcare.medical_cost_bands``). A country without a curve charges nothing unless the person has their own
``annual_cost``.
"""

from collections.abc import Mapping
from typing import ClassVar, cast

from ..health_system import active_health_system
from ..model import LifeModel, LifeModelAgent, snap_money
from ..people.person import Person
from .inflation import medical_inflation_factor, medical_table_factor


class MedicalCosts(LifeModelAgent):
    """Age-banded out-of-pocket medical costs, charged a twelfth of the year's cost each month."""

    STATS_OWNED = frozenset({"stat_medical_costs"})
    #: Each month's cost is converted as it is charged: a move changes the currency it is charged in.
    STATS_IN_REPORTING_CURRENCY = True

    def __init__(self, person: Person, *, annual_cost: float | None = None):
        """Model age-related medical costs for a person.

        Args:
            person: The person who incurs these costs.
            annual_cost: The person's own yearly medical cost in the person's currency (start-year terms) instead of the
                configured age bands (keyword-only), indexed by medical inflation.

        A policy with a :class:`~life_model.insurance.coverage.HealthCoverage` with an out-of-pocket
        maximum or coinsurance caps the charge: the cost is then what the plan covers, and the person
        pays the deductible, the coinsurance share above it and nothing past the out-of-pocket maximum
        (tracked over the calendar year).
        """
        super().__init__(cast(LifeModel, person.model))
        self.model: LifeModel = cast(LifeModel, self.model)
        self.person = person
        self.annual_cost_override = annual_cost
        self.stat_medical_costs = 0.0
        #: This year's charges (``stat_medical_costs``, which is in the reporting currency) by the currency each was
        #: booked in, for a tax system that deducts them in its own currency.
        self.costs_by_currency: dict[str, float] = {}
        #: This year's costs before cost sharing, and the share charged under a health policy.
        self.gross_costs_ytd = 0.0
        self.oop_ytd = 0.0
        # This month's charge as ``(period, gross, share under a health policy, amount charged, its currency)``.
        self._month_charge: tuple = (None, 0.0, 0.0, 0.0, None)
        #: The person's share of the rest of their final year's cost, which the estate pays (:meth:`final_year_cost`),
        #: and its currency.
        self.final_cost: tuple[float, str | None] = (0.0, None)
        self.model.registries.medical_costs.register(person, self)

    #: ``costs`` are this year's charges by currency, ``gross_costs`` what they were before a health policy's cost sharing, and
    #: ``under_policy`` the person's share of them under it.
    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {
        "costs": "costs_by_currency",
        "gross_costs": "gross_costs_ytd",
        "under_policy": "oop_ytd",
    }

    def year_so_far(self) -> dict:
        """The year's costs, and at a death the final ones that the estate pays (``final_costs``, by currency)."""
        amount, currency = self.final_cost
        figures = super().year_so_far()
        if abs(figures.get("gross_costs", 0.0) - self._charged()) < 1e-6:
            figures.pop("gross_costs", None)  # (nothing was shared with a policy)
        return {**figures, **({"final_costs": {currency: amount}} if amount and currency else {})}

    def _charged(self) -> float:
        """The year's charges, in the currency of the last."""
        return next(reversed(self.costs_by_currency.values()), 0.0)

    def resume_year(self, figures) -> None:
        figures = dict(figures)
        for currency, amount in figures.pop("final_costs", {}).items():
            self.final_cost = (amount, currency)
        self.costs_by_currency = dict(figures.get("costs", {}))
        super().resume_year({"gross_costs": self._charged(), **figures, "costs": self.costs_by_currency})
        self.stat_medical_costs = sum(self.person.in_reporting(v, code) for code, v in self.costs_by_currency.items())

    def _band_cost(self, age: int) -> float:
        """The annual cost for a person of the given age: their own, in start-year money, else the health system's band, in the
        money of the year the cost tables are in."""
        if self.annual_cost_override is not None:
            return self.annual_cost_override
        bands = active_health_system(self.person).out_of_pocket_bands(self.model)
        if not bands:
            return 0.0
        for band in bands:
            if age <= band.max_age:
                return band.annual_cost
        # Above the last band's max_age: use the last (highest) band.
        return bands[-1].annual_cost if bands else 0.0

    def _medical_inflation_factor(self, year: int) -> float:
        """Cumulative medical price level from the start year through ``year``.

        Each year compounds ``(CPI inflation + medical_inflation_premium)``, so medical costs
        outpace ordinary CPI by the configured premium. The start year has a factor of 1.0.
        Cached per model+year (see healthcare.inflation).
        """
        return medical_inflation_factor(self.model, year)

    def annual_cost(self, year: int | None = None) -> float:
        """This person's nominal medical cost for ``year`` (defaults to the current model year).

        Computed (not charged): the age-band base cost indexed by cumulative medical inflation.
        """
        year = self.model.year if year is None else year
        own = self.annual_cost_override is not None
        factor = self._medical_inflation_factor(year) if own else medical_table_factor(self.model, year)
        return self._band_cost(self.person.age) * factor

    def health_coverage(self):
        """The coverage of the person's active health policy with cost sharing, if any."""
        from ..insurance.coverage import HealthCoverage

        for policy in self.model.registries.general_insurance_policies.get_items(self.person):
            coverage = policy.coverage
            if isinstance(coverage, HealthCoverage) and coverage.caps_medical_costs and policy.is_coverage_active:
                return coverage
        return None

    def _share_of(self, gross: float) -> float:
        """Record ``gross`` covered costs this year and return the person's share: all of it, or with a
        health policy the cost sharing (deductible, coinsurance, out-of-pocket maximum) on the year's total."""
        coverage = self.health_coverage()
        total = self.gross_costs_ytd + gross
        self.gross_costs_ytd = total
        if coverage is None:
            return gross
        charged = coverage.out_of_pocket(total) - self.oop_ytd
        self.oop_ytd += charged
        return charged

    def final_year_cost(self, multiplier: float) -> float:
        """The person's share of the rest of a final year's medical cost at death: ``multiplier`` times the
        year's cost in total, less the costs already incurred this year (after any health policy's cost
        sharing)."""
        period, gross, oop, charged, currency = self._month_charge
        if period == self.model.period and (not charged or self.person.spending.owes("medical")):
            # A death in pre_step comes after this month's charge, which dies unpaid with the person's bills.
            self.gross_costs_ytd -= gross
            self.oop_ytd -= oop
            if charged:
                unpaid = self.person.in_reporting(charged, currency)
                self.stat_medical_costs = max(0.0, snap_money(self.stat_medical_costs - unpaid))
                self.costs_by_currency[currency] = max(0.0, self.costs_by_currency[currency] - charged)
            self._month_charge = (None, 0.0, 0.0, 0.0, None)
        remaining = max(0.0, multiplier * self.annual_cost() - self.gross_costs_ytd)
        share = self._share_of(remaining)
        self.final_cost = (share, self._cost_currency())
        return share

    def _cost_currency(self) -> str:
        """The currency of the costs: the active health system's for its bands, the spending's for an entered cost."""
        currency = None
        if self.annual_cost_override is None:
            currency = getattr(active_health_system(self.person), "currency", None)
        return currency or self.person.spending.currency or self.person.currency

    def on_year_start(self):
        self.gross_costs_ytd = 0.0
        self.oop_ytd = 0.0
        self.costs_by_currency = {}

    def pre_step(self):
        if self.person.is_deceased:
            return
        gross = self.annual_cost() / 12
        cost = self._share_of(gross)
        currency = self._cost_currency()
        share = cost if self.health_coverage() is not None else 0.0
        self._month_charge = (self.model.period, gross, share, max(0.0, cost), currency)
        if cost <= 0:
            return
        self.stat_medical_costs = snap_money(self.stat_medical_costs + self.person.in_reporting(cost, currency))
        self.costs_by_currency[currency] = self.costs_by_currency.get(currency, 0.0) + cost
        self.person.spending.add_expense(cost, category="medical", currency=currency)

    def _repr_html_(self):
        return (
            "<b>Medical Costs</b><ul>"
            f"<li>Person: {self.person.name}</li>"
            f"<li>This year: {self.model.format_money(self.stat_medical_costs)}</li>"
            "</ul>"
        )
