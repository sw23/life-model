# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Medicare premiums with IRMAA income surcharges.

``Medicare`` is an opt-in per-person agent. From the configured eligibility age (65) it charges
Part B and Part D premiums each year through ``person.spending.add_expense`` so they settle with
every other bill. The premium tier is selected by IRMAA: the person's modified adjusted gross
income with a **two-year lookback** (the year's AGI, from
:func:`~life_model.countries.us.earlier_income.agi_by_year`) is compared against the configured MAGI thresholds for the person's
filing status.

Documented simplifications:

* Part A is premium-free (assumes sufficient work history).
* MAGI is approximated by AGI (no tax-exempt-interest add-back — the model has none).
* IRMAA thresholds are indexed by CPI (they are CPI-U indexed in law); premiums are indexed by
  medical inflation (CPI + the configured premium) from the model start year, since the configured
  premiums are start-year dollars like every other config dollar value.
* The threshold column follows the person's *current* filing status. This produces a real-world
  IRMAA cliff for recent widow(er)s: after the survivor switches to SINGLE filing, the two-year
  lookback still holds joint-era AGI, now measured against the (roughly half-sized) single
  thresholds — premiums can jump on identical income history. SSA's "life-changing event"
  reassessment (form SSA-44), which can soften this in reality, is not modeled. This behavior is
  intentional and pinned by a test.
* Employer coverage before 65 is not modeled.
* Coverage is the U.S. health system's (:mod:`life_model.countries.us.health`): Medicare covers a
  person while they live in the U.S. The enrolment is recorded in the U.S. profile (``profile("US").health``),
  so it is logged once and kept across a move abroad and back.
* Prescription-drug coverage is modeled only through the Part D premium (one configured base premium
  plus the IRMAA surcharge; no plan-specific premiums or drug costs).
"""

from ....healthcare.inflation import medical_inflation_factor
from ....healthcare.public_coverage import PublicHealthCoverage
from ....people.person import Person
from ..earlier_income import agi_by_year, estimated_agi
from ..profile import us_profile
from ..tax.federal import FilingStatus

__all__ = ["Medicare", "medicare_annual_premium", "medicare_lookback_magi", "medicare_tier"]


def medicare_lookback_magi(person: Person, year: int | None = None) -> float:
    """MAGI for IRMAA: the person's AGI from two years before ``year`` (the model's year by default).

    A run has no return for the two years before it: they read the earliest year's AGI, and, until
    a return is filed, a year's income at the current rate
    (:func:`~life_model.countries.us.earlier_income.estimated_agi`).
    """
    history = agi_by_year(person)
    if not history:
        return estimated_agi(person)
    lookback_year = (person.model.year if year is None else year) - 2
    if lookback_year in history:
        return history[lookback_year]
    return history[min(history)]


def medicare_tier(person: Person, magi: float, year: int | None = None):
    """The IRMAA tier whose (CPI-indexed) MAGI lower bound this MAGI exceeds."""
    model = person.model
    config = model.config.healthcare.medicare
    mfj = us_profile(person).filing_status == FilingStatus.MARRIED_FILING_JOINTLY
    cpi = model.economy.cumulative_inflation(model.year if year is None else year)
    tiers = config.irmaa_tiers
    if us_profile(person).filing_status == FilingStatus.MARRIED_FILING_SEPARATELY and len(tiers) >= 3:
        # Separate filers skip the middle tiers (SSA POMS HI 01101.020).
        if magi <= tiers[1].magi_min_single * cpi:
            return tiers[0]
        if magi < config.irmaa_mfs_top_threshold * cpi:
            return tiers[-2]
        return tiers[-1]
    selected = tiers[0]
    for tier in tiers[1:]:
        threshold = tier.magi_min_married_filing_jointly if mfj else tier.magi_min_single
        if magi > threshold * cpi:
            selected = tier
    return selected


def medicare_annual_premium(person: Person, year: int | None = None) -> float:
    """The year's total Medicare premium (Part B + Part D base + Part D IRMAA surcharge)."""
    model = person.model
    year = model.year if year is None else year
    config = model.config.healthcare.medicare
    tier = medicare_tier(person, medicare_lookback_magi(person, year), year)
    monthly = tier.part_b_monthly + config.part_d_base_monthly_premium + tier.part_d_monthly_surcharge
    return monthly * 12 * medical_inflation_factor(model, year)


class Medicare(PublicHealthCoverage):
    """Medicare premiums (Part B, Part D, IRMAA), charged a twelfth of the year's premium each month
    from the month the person reaches the eligibility age, while they live in the U.S.: the U.S. spelling of
    :class:`~life_model.healthcare.public_coverage.PublicHealthCoverage`."""

    def __init__(self, person: Person):
        """Model Medicare enrollment and premiums for a person.

        Args:
            person: The person enrolled in Medicare (from the configured eligibility age).
        """
        super().__init__(person)
        self.config = self.model.config.healthcare.medicare
        self.model.registries.medicare.register(person, self)

    @property
    def is_eligible(self) -> bool:
        """Whether the person has reached the Medicare eligibility age (exact age)."""
        return self.person.age_years_fractional >= self.config.eligibility_age

    @property
    def _enrollment_logged(self) -> bool:
        """Whether the person's Medicare enrolment was logged (kept in their U.S. profile)."""
        return "medicare_enrolled" in us_profile(self.person).health

    def lookback_magi(self) -> float:
        """MAGI for IRMAA (:func:`medicare_lookback_magi`)."""
        return medicare_lookback_magi(self.person)

    def _tier(self, magi: float):
        """The IRMAA tier for ``magi`` (:func:`medicare_tier`)."""
        return medicare_tier(self.person, magi)

    def _medical_inflation_factor(self) -> float:
        """Cumulative medical price level (CPI + premium) from the start year (cached per model)."""
        return medical_inflation_factor(self.model, self.model.year)

    def annual_premium(self) -> float:
        """This year's total Medicare premium (:func:`medicare_annual_premium`)."""
        return medicare_annual_premium(self.person)

    def _repr_html_(self):
        return (
            "<b>Medicare</b><ul>"
            f"<li>Person: {self.person.name}</li>"
            f"<li>Eligible: {self.is_eligible}</li>"
            f"<li>This year's premiums: ${self.stat_medical_costs:,.0f}</li>"
            "</ul>"
        )
