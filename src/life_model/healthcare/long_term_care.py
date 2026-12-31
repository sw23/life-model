# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Long-term-care need as a seeded monthly hazard plus a care state.

``LongTermCare`` is an opt-in per-person agent. From a configured start age it draws care need each
month from an age-banded annual hazard table (converted to a monthly one). The draws come from the
agent's own random stream, seeded from the model seed and the person's name, birth month and gender, so a
seeded run is reproducible and does not depend on the order agents were constructed in. On onset the person enters a
care episode in a setting drawn from the configured entry shares (home care, assisted living, a
nursing home), lasting a whole number of months drawn from a geometric distribution with the
configured mean. While in care, a twelfth of the setting's annual cost (indexed by medical inflation)
is charged each month through ``person.spending.add_expense``, and the setting's mortality multiplier
raises the person's death hazard (see :meth:`Person.annual_mortality_chance`). A facility's fee replaces
part of the resident's living spending: each month there, their base and essential spending lines are cut
by the setting's ``spending_offset_pct`` (or the person's ``facility_spending_offset_pct``; home care cuts
nothing), see :meth:`Spending.offset_month`. A spouse at home keeps their own spending.

Active policies with a :class:`~life_model.insurance.coverage.LongTermCareCoverage` reimburse the year's care cost at the year end (or at
death): the care months after the policy's elimination period (met once, counted over every episode),
up to the year's benefit (the issued benefit grown by any inflation rider) and the policy's remaining
lifetime maximum. With ``medicaid=True`` (the switch's legacy name), the means-tested long-term-care program of
the person's residence country (:meth:`~life_model.health_system.HealthSystem.long_term_care_program`, a
:class:`~life_model.health_system.MeansTestedCare`) is asked each care month whether it pays and what share the
person pays; it pays the rest. A facility resident whose care the program pays pays none of their living spending on
top of their share (the program's allowance is what they keep). A country without a program pays nothing, and the
unpaid cost becomes debt. The U.S. program is Medicaid (:mod:`life_model.countries.us.medicaid`).

Documented simplifications:

* At most one episode is active at a time; the setting is fixed for the episode (no move from home care
  to a facility).
* Housing (a home's costs and mortgage, rent), debts and one-time bills continue unchanged while in care;
  the facility offset cuts only the ``Spending`` base and essential lines. Home care cuts nothing, with a
  program paying too.
"""

import math
import random
from collections.abc import Mapping
from typing import Any, ClassVar, cast

from ..health_system import active_health_system
from ..insurance.coverage import LongTermCareCoverage
from ..model import Event, LifeModel, LifeModelAgent, snap_money
from ..mortality_table import monthly_hazard
from ..people.country_profile import accepts_aliases
from ..people.person import Person
from .inflation import medical_table_factor


class LongTermCare(LifeModelAgent):
    """Long-term-care need and costs: an episode may start in any month (a monthly hazard); while in care
    a twelfth of the setting's annual cost is charged each month, and at the year end (or at death) the
    year's cost is claimed against LTC insurance."""

    STATS_OWNED = frozenset({"stat_medical_costs"})
    #: Each month's cost is converted as it is charged: a move changes the currency it is charged in.
    STATS_IN_REPORTING_CURRENCY = True
    # The year's claim runs before the tax settlement (0), which deducts the net medical cost.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": -5}

    def __init__(self, person: Person, *, medicaid: bool = False, facility_spending_offset_pct: float | None = None):
        """Model long-term-care need and costs for a person.

        Args:
            person: The person at risk of needing long-term care.
            medicaid: The residence country's means-tested long-term-care program (U.S. Medicaid) pays care once
                the person passes its means test (keyword-only; off by default: an unpaid care cost becomes debt).
            facility_spending_offset_pct: Percent of the person's living spending a facility's fee replaces,
                instead of each facility setting's configured ``spending_offset_pct`` (keyword-only; None: the
                configured offsets). Home care (a setting configured with no offset) is never cut.
        """
        super().__init__(cast(LifeModel, person.model))
        self.model: LifeModel = cast(LifeModel, self.model)
        self.person = person
        # The residence country's long-term care costs and hazards when the agent is created.
        self.config = self.model.cost_level(person, "long_term_care")
        self.medicaid = medicaid
        if facility_spending_offset_pct is not None and not 0 <= facility_spending_offset_pct <= 100:
            raise ValueError(f"facility_spending_offset_pct must be 0-100, got {facility_spending_offset_pct}")
        self.facility_spending_offset_pct = facility_spending_offset_pct
        self._stream: random.Random | None = None
        self.in_care = False
        self.care_months_remaining = 0
        self._setting = None
        self.episodes_started = 0
        #: ``(year, month)`` each episode started in.
        self.episode_starts: list[tuple[int, int]] = []
        #: Care months charged over every episode (the elimination period counts these).
        self.care_months_total = 0
        # This year's care months as ``(care month number, amount charged to the person, its currency)``.
        self._months_this_year: list[tuple[int, float, str]] = []
        self._charged_period = None
        self._gross_charged_total = 0.0
        #: What the means-tested programs keep about this agent between months, each under its name
        #: (:class:`~life_model.health_system.MeansTestedCare`).
        self.program_state: dict[str, Any] = {}
        #: Care cost the means-tested program paid this year.
        self.program_paid_this_year = 0.0
        # Net (after insurance) care cost the person incurred this year; feeds the "Medical Costs"
        # stat (in the reporting currency) and the unreimbursed-medical itemized deduction.
        self.stat_medical_costs = 0.0
        #: ``stat_medical_costs`` by the currency each charge was booked in (the spending's), for a tax system that
        #: deducts it in its own currency.
        self.costs_by_currency: dict[str, float] = {}
        self.model.registries.long_term_care.register(person, self)

    # --- state ---

    @property
    def care_years_remaining(self) -> int:
        """The care months left, in whole years (rounded up)."""
        return math.ceil(self.care_months_remaining / 12)

    @care_years_remaining.setter
    def care_years_remaining(self, years: int) -> None:
        self.care_months_remaining = int(years) * 12

    @property
    def setting(self):
        """The current episode's care setting (the nursing home when care was set without one)."""
        if self._setting is not None:
            return self._setting
        return self._setting_named("nursing_home") or self.config.settings[-1]

    def _setting_named(self, name: str):
        return next((setting for setting in self.config.settings if setting.name == name), None)

    @property
    def spending_offset_pct(self) -> float:
        """Percent of living spending the current setting's fee replaces: the person's override for a facility
        (a setting configured with an offset), else the setting's configured offset; 0 out of care."""
        if not self.in_care:
            return 0.0
        configured = self.setting.spending_offset_pct
        if configured > 0 and self.facility_spending_offset_pct is not None:
            return float(self.facility_spending_offset_pct)
        return configured

    @property
    def spending_offset_this_year(self) -> float:
        """Living spending this year that facility fees replaced (the cut on the person's ``Spending``)."""
        return self.person.spending.facility_offset_this_year

    @property
    def mortality_multiplier(self) -> float:
        """The hazard ratio on the person's mortality: the setting's while in care, else 1."""
        return self.setting.mortality_multiplier if self.in_care else 1.0

    def receiving_benefits(self, elimination_months: int) -> bool:
        """Whether the person is in care with a policy's elimination period already met."""
        return self.in_care and self.care_months_total >= elimination_months

    # --- draws ---

    @property
    def _rng(self) -> random.Random:
        """The agent's own random stream (not ``model.random``, so which person draws first does not change
        the outcome): keyed by the model seed and the person, or drawn from the model RNG at the first draw
        in an unseeded run."""
        if self._stream is None:
            seed = self.model.initial_seed
            if seed is None:
                self._stream = random.Random(self.model.random.getrandbits(64))
            else:
                person = self.person
                key = (
                    f"{seed}|long_term_care|{person.name}|{person.birth_year}-{person.birth_month}|{person.gender.name}"
                )
                self._stream = random.Random(key)
        return self._stream

    def _annual_hazard(self, age: int) -> float:
        """Annual probability of a care episode starting at the given age."""
        if age < self.config.start_age:
            return 0.0
        bands = self.config.hazard_bands
        for band in bands:
            if age <= band.max_age:
                return band.annual_hazard
        return bands[-1].annual_hazard if bands else 0.0

    def _draw_episode_months(self) -> int:
        """Episode length in whole months: geometric with the configured mean (the ceiling of an
        exponential draw whose rate makes the rounded-up mean exact)."""
        mean_months = self.config.mean_duration_years * 12
        if mean_months <= 1:
            return 1
        rate = -math.log(1 - 1 / mean_months)
        return max(1, math.ceil(self._rng.expovariate(rate)))

    def _draw_setting(self):
        """The setting an episode starts in, by the configured entry shares."""
        draw = self._rng.random()
        cumulative = 0.0
        for setting in self.config.settings:
            cumulative += setting.entry_share
            if draw < cumulative:
                return setting
        return self.config.settings[-1]

    def _medical_inflation_factor(self) -> float:
        """Cumulative medical price level (CPI + premium) from the year the costs are in."""
        return medical_table_factor(self.model, self.model.year)

    def start_episode(self, setting: str | None = None, *, months: int | None = None) -> None:
        """Start a care episode now in ``setting`` (drawn when None) lasting ``months`` (drawn when None)."""
        chosen = self._draw_setting() if setting is None else self._setting_named(setting)
        if chosen is None:
            raise ValueError(f"unknown long-term-care setting {setting!r}")
        self._setting = chosen
        self.in_care = True
        self.care_months_remaining = self._draw_episode_months() if months is None else int(months)
        self.episodes_started += 1
        self.episode_starts.append((self.model.year, self.model.month))
        offset = self.spending_offset_pct
        cut = f"; living spending cut {offset:g}% while there" if offset else ""
        self.model.event_log.add(
            Event(
                f"{self.person.name} entered long-term care ({chosen.name.replace('_', ' ')}) at age "
                f"{self.person.age} ({self.care_months_remaining} month(s) expected{cut})"
            )
        )

    def resume_care(
        self,
        setting: str | None,
        *,
        months_left: int,
        months_so_far: int,
        program_records: "Mapping[str, Mapping[str, float]] | None" = None,
    ) -> None:
        """Go on with the care of before the run: in ``setting`` for ``months_left`` (None: out of care), after
        ``months_so_far`` over every episode. ``program_records`` are what the means-tested programs kept
        (:attr:`program_state`)."""
        if setting is not None:
            self._setting = self._setting_named(setting)
            if self._setting is None:
                raise ValueError(f"unknown long-term-care setting {setting!r}")
        self.in_care = setting is not None and months_left > 0
        self.care_months_remaining = months_left if self.in_care else 0
        self.care_months_total = months_so_far
        self.program_state = {name: dict(kept) for name, kept in (program_records or {}).items()}

    def year_so_far(self) -> dict[str, Any]:
        """The year's care months with what each was charged (``charged``, by the month's number over every episode, in the
        spending's currency), the costs
        by currency (``costs``) and what the means-tested program paid."""
        figures = {
            "charged": {
                number: self._converted(charged, currency, self._spending_currency)
                for number, charged, currency in self._months_this_year
            },
            "costs": dict(self.costs_by_currency),
            "program_paid": self.program_paid_this_year,
        }
        return {name: value for name, value in figures.items() if value}

    def resume_year(self, figures) -> None:
        currency = self._spending_currency
        self._months_this_year = [
            (number, charged, currency) for number, charged in sorted(figures.get("charged", {}).items())
        ]
        self.costs_by_currency = dict(figures.get("costs", {}))
        self.program_paid_this_year = figures.get("program_paid", 0.0)
        self._gross_charged_total = sum(charged for _, charged, _ in self._months_this_year)
        self.stat_medical_costs = sum(self.person.in_reporting(v, code) for code, v in self.costs_by_currency.items())

    # --- the means-tested program ---

    def means_tested_program(self):
        """The means-tested long-term-care program of the person's active health system, or None."""
        return active_health_system(self.person).long_term_care_program(self.person)

    def program_eligible(self) -> bool:
        """Whether the residence country's means-tested program would pay this month (its
        :meth:`~life_model.health_system.MeansTestedCare.eligible`); False without a program."""
        program = self.means_tested_program()
        return program is not None and program.eligible(self)

    def patient_pay(self, cost: float, **inputs: Any) -> float:
        """The person's share of a care month's ``cost`` under the residence country's means-tested program
        (:meth:`~life_model.health_system.MeansTestedCare.patient_pay`), with the program's own ``inputs`` in place of
        what it recorded (U.S. Medicaid's are ``monthly_income`` and ``spouse_monthly_income``); the whole cost
        without a program."""
        program = self.means_tested_program()
        return cost if program is None else program.patient_pay(self, cost, **inputs)

    # --- charging and claiming ---

    def _charge_care_month(self):
        """Charge this month's care cost (a twelfth of the setting's year) through the bill path, less
        what the means-tested program pays."""
        setting = self.setting
        annual = self.config.annual_cost if setting.annual_cost is None else setting.annual_cost
        gross = annual * self._medical_inflation_factor() / 12
        charged = gross
        paid = 0.0
        offset_pct = self.spending_offset_pct
        program = self.means_tested_program() if self.medicaid else None
        if program is not None and program.eligible(self):
            charged = program.patient_pay(self, gross)
            paid = gross - charged
            if paid > 0 and self.program_paid_this_year == 0:
                self.model.event_log.add(Event(f"{program.name} began paying {self.person.name}'s long-term care"))
            self.program_paid_this_year = snap_money(self.program_paid_this_year + paid)
        # The facility's fee replaces the resident's living spending this month (charged with this month's
        # bills, after this stage). A facility resident whose care the program pays keeps only the program's
        # allowance, so none of their living spending is paid on top of their share.
        program_pays = paid > 0 and setting.spending_offset_pct > 0
        if program_pays or offset_pct > 0:
            self.person.spending.offset_month(100.0 if program_pays else offset_pct, all_lines=program_pays)
        self.care_months_total += 1
        self._charged_period = self.model.period
        currency = self._spending_currency
        self._months_this_year.append((self.care_months_total, charged, currency))
        self._gross_charged_total += charged
        self.stat_medical_costs = snap_money(self.stat_medical_costs + self.person.in_reporting(charged, currency))
        self._book(charged)
        if charged > 0:
            self.person.spending.add_expense(charged, category="long_term_care")
        self.care_months_remaining -= 1
        if self.care_months_remaining <= 0:
            self.in_care = False
            self.model.event_log.add(Event(f"{self.person.name} left long-term care at age {self.person.age}"))

    def _claim_care_year(self):
        """Claim the year's care months against active LTC policies.

        The cost was already charged through the bill path, so the claim only credits the payout
        (``charge_loss=False``). Each policy covers the months after its elimination period, up to its
        benefit for the year and its remaining lifetime maximum; a deductible reduces the payout per
        the claim machinery's single-deductible convention. A claim is in the policy's currency.
        """
        months, self._months_this_year = self._months_this_year, []
        if not months:
            return
        payouts: list[tuple[float, str]] = []
        for policy in self.model.registries.general_insurance_policies.get_items(self.person):
            coverage = policy.coverage
            if not isinstance(coverage, LongTermCareCoverage) or not policy.is_coverage_active:
                continue
            currency = policy.currency
            eligible = sum(
                self._converted(charged, booked, currency)
                for number, charged, booked in months
                if number > coverage.elimination_months
            )
            claimable = min(eligible, coverage.claim_limit, coverage.lifetime_benefit_remaining)
            if claimable <= 0:
                continue
            claim = policy.file_claim(claimable, "Long-term care", charge_loss=False)
            if claim is not None:
                payouts.append((claim.payout_amount, currency))
        paid = sum(self.person.in_reporting(amount, currency) for amount, currency in payouts)
        self.stat_medical_costs = max(0.0, self.stat_medical_costs - paid)
        for amount, currency in payouts:
            self._book(-amount, currency)

    def settle_at_death(self) -> None:
        """Claim the year's care months before the estate is valued (the agent is then retired). A death in
        pre_step comes after this month's charge, which dies unpaid with the person's bills: it is not
        claimed."""
        unpaid = self._charged_period == self.model.period and self.person.spending.owes("long_term_care")
        if unpaid and self._months_this_year:
            _, charged, currency = self._months_this_year.pop()
            self._gross_charged_total -= charged
            dropped = self.person.in_reporting(charged, currency)
            self.stat_medical_costs = max(0.0, self.stat_medical_costs - dropped)
            self._book(-charged, currency)
        self._claim_care_year()

    # --- stages ---

    @property
    def _spending_currency(self) -> str:
        """The currency care is charged in."""
        return self.person.spending.currency or self.person.currency

    def _converted(self, amount: float, currency: str, into: str) -> float:
        return amount if currency == into else self.model.fx.convert(amount, currency, into)

    def _book(self, amount: float, currency: str | None = None) -> None:
        """Add ``amount`` of ``currency`` (None: the spending's) to this year's costs in it, or take a payout off them:
        what they do not hold comes off the costs in the other currencies."""
        if amount == 0:
            return
        costs, currency = self.costs_by_currency, currency or self._spending_currency
        booked = costs.get(currency, 0.0) + amount
        costs[currency] = max(0.0, booked)
        if booked < 0:
            for other in [code for code in costs if code != currency]:
                left = costs[other] + self._converted(booked, currency, other)
                costs[other] = max(0.0, left)
                booked = self._converted(min(0.0, left), other, currency)

    def on_year_start(self):
        self._months_this_year = []
        self.program_paid_this_year = 0.0
        self.costs_by_currency = {}

    def pre_step(self):
        if self.person.is_deceased:
            return
        if not self.in_care:
            age = self.person.age
            if age >= self.config.start_age and self._rng.random() <= monthly_hazard(self._annual_hazard(age)):
                self.start_episode()
            else:
                return
        self._charge_care_month()

    def post_step(self):
        if self.person.is_deceased or not self.medicaid:
            return
        program = self.means_tested_program()
        if program is not None:
            program.after_month(self)

    def on_year_end(self):
        if self.person.is_deceased:
            return
        self._claim_care_year()

    def _repr_html_(self):
        return (
            "<b>Long-Term Care</b><ul>"
            f"<li>Person: {self.person.name}</li>"
            f"<li>In care: {self.in_care}</li>"
            f"<li>Episodes: {self.episodes_started}</li>"
            f"<li>This year's net cost: {self.model.format_money(self.stat_medical_costs)}</li>"
            "</ul>"
        )


# A pack's legacy spellings on LongTermCare (the U.S. ``medicaid_eligible()``, ``medicaid_paid_this_year``): its alias
# table.
accepts_aliases(LongTermCare)
