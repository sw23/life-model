# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Medicare premiums with IRMAA income surcharges.

``Medicare`` is an opt-in per-person agent. From the configured eligibility age (65) it charges
Part B and Part D premiums each year through ``person.spending.add_expense`` so they settle with
every other bill. The premium tier is selected by IRMAA: the person's modified adjusted gross
income with a **two-year lookback** (the year's AGI, from
:func:`~life_model.countries.us.earlier_income.agi_by_year`) is compared against the configured MAGI thresholds for the
filing status of the same return (42 USC 1395r(i); 20 CFR 418.1115-1135). A widow(er)'s first two years after the death
rest on joint returns, so they keep the joint thresholds; a couple's first two years of marriage rest on the single
returns they filed before it.

Documented simplifications:

* Part A is premium-free (assumes sufficient work history).
* MAGI is approximated by AGI (no tax-exempt-interest add-back — the model has none).
* IRMAA thresholds are indexed by CPI from the configured amounts and rounded to $1,000 (:func:`irmaa_thresholds`; the
  law's index runs from the 2019 amounts, so a projected one can be $1,000 off); premiums are indexed by
  medical inflation (CPI + the configured premium) from the model start year, since the configured
  premiums are start-year dollars like every other config dollar value.
* A request to use a more recent year is not modeled. After a life-changing event (a spouse's death, a marriage or
  divorce, less work: 20 CFR 418.1205) a person may ask SSA, on form SSA-44, to read a later year's income, with that
  year's filing status. SSA grants it only when it lowers the surcharge (418.1201, 418.1215) and never does it unasked,
  so without a request the return of two years before decides. A person whose income falls at the event may
  pay less in reality for up to two years.
* Employer coverage before 65 is not modeled.
* Coverage is the U.S. health system's (:mod:`life_model.countries.us.health`): Medicare covers a
  person while they live in the U.S. The enrolment is recorded in the U.S. profile (``profile("US").health``),
  so it is logged once and kept across a move abroad and back.
* Prescription-drug coverage is modeled only through the Part D premium (one configured base premium
  plus the IRMAA surcharge; no plan-specific premiums or drug costs).
"""

import math

from ....healthcare.inflation import medical_table_factor
from ....healthcare.public_coverage import PublicHealthCoverage
from ....people.person import Person
from ..earlier_income import agi_by_year, estimated_agi
from ..health import medicare_from
from ..profile import us_profile
from ..tax.federal import FilingStatus

__all__ = [
    "Medicare",
    "irmaa_thresholds",
    "medicare_amounts",
    "medicare_annual_premium",
    "medicare_lookback_magi",
    "medicare_lookback_status",
    "medicare_price_factor",
    "medicare_tier",
]

#: The first year the top tier's threshold follows the CPI.
# vintage: statutory, source: 42 USC 1395r(i)(5)(C); 20 CFR 418.1115(e)(2)
TOP_TIER_INDEXED_FROM = 2028


def _lookback_year(person: Person, year: int | None) -> int | None:
    """The year whose return decides the surcharge of ``year`` (the model's by default): two years before it, or the
    earliest one filed when there is none; None before the first return."""
    history = agi_by_year(person)
    if not history:
        return None
    two_before = (person.model.year if year is None else year) - 2
    return two_before if two_before in history else min(history)


def medicare_lookback_magi(person: Person, year: int | None = None) -> float:
    """MAGI for IRMAA: the person's AGI from two years before ``year`` (the model's year by default).

    A run has no return for the two years before it: they read the earliest year's AGI, and, until
    a return is filed, a year's income at the current rate
    (:func:`~life_model.countries.us.earlier_income.estimated_agi`).
    """
    lookback_year = _lookback_year(person, year)
    return estimated_agi(person) if lookback_year is None else agi_by_year(person)[lookback_year]


def medicare_lookback_status(person: Person, year: int | None = None) -> FilingStatus:
    """The filing status on the return :func:`medicare_lookback_magi` reads; before the first return, the one the
    person files under now."""
    record = us_profile(person)
    lookback_year = _lookback_year(person, year)
    if lookback_year is None:
        return record.filing_status
    tax_return = record.tax_returns.get(lookback_year)
    if tax_return is None:
        return record.earlier_filing_status.get(lookback_year, record.filing_status)
    return FilingStatus[tax_return.filing_status]


def medicare_amounts(model, year: int):
    """``(amounts, base)``: the latest Medicare amounts published by ``year``, and the year they are projected from: the
    year they were published for or, when that is before the run, the year its cost tables are in."""
    amounts, published = model.config.healthcare.medicare.published(year)
    first = model.economy.cost_tables_year
    return amounts, first if published is None else max(published, first)


def medicare_price_factor(model, year: int) -> float:
    """What the premiums of :func:`medicare_amounts` are multiplied by in ``year``: medical prices since their year."""
    _, base = medicare_amounts(model, year)
    return medical_table_factor(model, year) / medical_table_factor(model, base)


def _indexed(threshold: float, factor: float) -> float:
    """A threshold times ``factor``, to the nearest $1,000 (42 USC 1395r(i)(5)(B))."""
    return threshold if factor == 1 else math.floor(round(threshold * factor / 1000, 6) + 0.5) * 1000


def irmaa_thresholds(model, status: FilingStatus, year: int | None = None) -> list[float]:
    """The MAGI each tier after the first starts from in ``year`` for a return of ``status``, one per tier.

    The single amounts of the latest published year follow the CPI from it, rounded to $1,000 (the top one from 2028); a joint return's
    are the configured multiple of them (twice, and one and a half times for the top one). For a separate return only
    the last two tiers exist: the lower starts from the first single amount, and the top one at the top single amount
    less the first (42 USC 1395r(i)(3)(C), (5))."""
    year = model.year if year is None else year
    amounts, base = medicare_amounts(model, year)
    tiers = amounts.irmaa_tiers[1:]
    if not tiers:
        return []
    inflation = model.economy.table_price_level
    cpi = inflation(year) / inflation(base)
    top_cpi = inflation(year) / inflation(max(base, min(year, TOP_TIER_INDEXED_FROM - 1)))
    single = [_indexed(tier.magi_min_single, cpi) for tier in tiers[:-1]]
    single.append(_indexed(tiers[-1].magi_min_single, top_cpi))
    if status == FilingStatus.MARRIED_FILING_JOINTLY:
        return [
            amount * tier.magi_min_married_filing_jointly / tier.magi_min_single if tier.magi_min_single else amount
            for amount, tier in zip(single, tiers, strict=True)
        ]
    if status == FilingStatus.MARRIED_FILING_SEPARATELY and len(tiers) >= 2:
        moved = (single[-1] - tiers[-1].magi_min_single) - (single[0] - tiers[0].magi_min_single)
        return [single[0]] * (len(tiers) - 1) + [amounts.irmaa_mfs_top_threshold + moved]
    return single


def medicare_tier(person: Person, magi: float, year: int | None = None):
    """The IRMAA tier of this MAGI in ``year``, by the filing status on the return it comes from
    (:func:`medicare_lookback_status`): the last whose threshold (:func:`irmaa_thresholds`) it exceeds, or, for the top
    one, reaches."""
    year = person.model.year if year is None else year
    tiers = medicare_amounts(person.model, year)[0].irmaa_tiers
    thresholds = irmaa_thresholds(person.model, medicare_lookback_status(person, year), year)
    if thresholds and magi >= thresholds[-1]:
        return tiers[-1]
    return tiers[sum(magi > threshold for threshold in thresholds[:-1])]


def medicare_annual_premium(person: Person, year: int | None = None) -> float:
    """The year's total Medicare premium (Part B + Part D base + Part D IRMAA surcharge)."""
    model = person.model
    year = model.year if year is None else year
    amounts, _ = medicare_amounts(model, year)
    tier = medicare_tier(person, medicare_lookback_magi(person, year), year)
    monthly = tier.part_b_monthly + amounts.part_d_base_monthly_premium + tier.part_d_monthly_surcharge
    return monthly * 12 * medicare_price_factor(model, year)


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
        """Whether the person has reached the Medicare eligibility age (:func:`~life_model.countries.us.health.medicare_from`)."""
        return (self.model.year, self.model.month) >= medicare_from(self.person)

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
        """Cumulative medical price level (CPI + premium) from the year the cost tables are in."""
        return medical_table_factor(self.model, self.model.year)

    def annual_premium(self) -> float:
        """This year's total Medicare premium (:func:`medicare_annual_premium`)."""
        return medicare_annual_premium(self.person)

    def _repr_html_(self):
        return (
            "<b>Medicare</b><ul>"
            f"<li>Person: {self.person.name}</li>"
            f"<li>Eligible: {self.is_eligible}</li>"
            f"<li>This year's premiums: {self.model.format_money(self.stat_medical_costs)}</li>"
            "</ul>"
        )
