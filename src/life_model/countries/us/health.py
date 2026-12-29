# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. health system: Medicare with IRMAA, the ACA marketplace and Medicaid's long-term care.

:data:`US_HEALTH_SYSTEM` is the U.S. pack's ``Country.health_system``. It wraps the existing U.S. code:

* **coverage**: Medicare from the configured eligibility age (65) while the person lives in the U.S.
  (``Coverage("US", "medicare", "medicare_premium")``); before that age there is no public coverage. Marketplace
  coverage is private insurance with a tax credit: :meth:`USHealthSystem.marketplace` is the person's
  ``MarketplaceCoverage`` (Form 1095-A), :meth:`USHealthSystem.advance_premium_credit` is each covered month's
  advance credit (:mod:`life_model.countries.us.agents.marketplace`), and :meth:`USHealthSystem.premium_tax_credit`
  is :func:`life_model.countries.us.tax.ptc.premium_tax_credit` (Form 8962), which the U.S. return applies;
* **premiums**: Part B and Part D with the IRMAA surcharge from the two-year MAGI lookback
  (:func:`~life_model.countries.us.agents.medicare.medicare_annual_premium`);
* **out-of-pocket bands**: the configured age-banded cost curve (``healthcare.medical_cost_bands``);
* **long-term care**: Medicaid (:data:`US_MEDICAID`, :mod:`life_model.countries.us.medicaid`): its asset test and
  patient pay.

The Medicare enrolment month is kept in the U.S. profile (``profile("US").health["medicare_enrolled"]``), so a move
abroad and back finds it again.

**Moving abroad.** Medicare does not cover care abroad (``covers_abroad`` is False), and a person on Medicare who
moves abroad is taken to drop Part B: no premium is charged there. A person who returns at 65 or later after a full
12 months or more abroad pays the Part B late-enrolment penalty for life: 10% of the standard Part B premium for each
full 12 months they were 65 or older and abroad (42 CFR 408.22). Medicare has no waiting period on a return
(``waiting_period_months`` is 0; the general enrolment period's wait is not modeled). ACA marketplace coverage needs
U.S. residence, so a marketplace policy ends when the person leaves the U.S.
"""

from typing import Any

from ...health_system import Coverage, HealthSystemDefaults
from .ages import attained_period
from .medicaid import US_MEDICAID, USMedicaid

__all__ = ["MEDICARE", "US_HEALTH_SYSTEM", "US_MEDICAID", "USHealthSystem", "USMedicaid", "medicare_from"]

#: Medicare coverage (its premiums are charged under the ``medicare_premium`` spending category).
MEDICARE = Coverage("US", "medicare", "medicare_premium")


def medicare_from(person: Any) -> tuple[int, int]:
    """``(year, month)`` Medicare starts: the month the person attains the eligibility age, 65, which for a birthday on
    the 1st is the month before (42 CFR 407.10(a)(2)(i))."""
    return attained_period(person, person.model.config.healthcare.medicare.eligibility_age)


class USHealthSystem(HealthSystemDefaults):
    """The U.S. health system (see the module docstring)."""

    country = "US"
    currency = "USD"
    #: Medicare does not pay for care abroad.
    covers_abroad = False
    #: A resident is covered from the month they arrive (the general enrolment period's wait is not modeled).
    waiting_period_months = 0
    #: The Part B late-enrolment penalty, percent of the standard premium per full 12 months without Part B.
    # vintage: statutory, source: 42 CFR 408.22 (Social Security Act §1839(b))
    part_b_penalty_pct = 10.0

    def on_leave(self, person: Any, month: tuple[int, int]) -> None:
        """Note the month a person leaves the U.S. (the Part B penalty counts from it, or from 65), and end their ACA
        marketplace coverage (it needs U.S. residence)."""
        from .profile import us_profile

        us_profile(person).health["left"] = tuple(month)
        for policy in person.model.registries.general_insurance_policies.get_items(person):
            if getattr(policy.coverage, "marketplace", None) is not None and policy.is_active:
                policy.cancel_policy()

    def on_enter(self, person: Any, month: tuple[int, int]) -> None:
        """On a return, add the Part B penalty for the full 12 months spent abroad at 65 or older."""
        from .profile import us_profile

        health = us_profile(person).health
        left = health.pop("left", None)
        if left is None:
            return
        start = max(tuple(left), medicare_from(person))
        months = (month[0] * 12 + month[1]) - (start[0] * 12 + start[1])
        periods = months // 12 if months > 0 else 0
        if periods:
            health["part_b_penalty_pct"] = health.get("part_b_penalty_pct", 0.0) + self.part_b_penalty_pct * periods

    def coverage(self, person: Any, year: int, month: int) -> Coverage | None:
        """Medicare from the month of the eligibility age (:func:`medicare_from`), while living in the U.S."""
        if (year, month) < medicare_from(person):
            return None
        if person.residence_at(year, month).country != self.country:
            return None
        return MEDICARE

    def annual_premium(self, person: Any, year: int) -> float:
        """The year's Medicare premium (Part B + Part D + IRMAA), with the Part B late-enrolment penalty of a person
        who returned from abroad."""
        from .agents.medicare import medicare_annual_premium

        premium = medicare_annual_premium(person, year)
        penalty = _part_b_penalty_pct(person)
        if penalty:
            from ...healthcare.inflation import medical_inflation_factor

            config = person.model.config.healthcare.medicare
            premium += (
                config.part_b_base_monthly_premium * 12 * penalty / 100 * medical_inflation_factor(person.model, year)
            )
        return premium

    def on_covered(self, person: Any, coverage: Coverage, month: tuple[int, int]) -> None:
        """Log the Medicare enrolment the first month it is charged, and record it in the U.S. profile."""
        from .profile import us_profile

        state = us_profile(person).health
        if "medicare_enrolled" not in state:
            from ...model import Event

            state["medicare_enrolled"] = month
            age = max(person.age, person.model.config.healthcare.medicare.eligibility_age)
            person.model.event_log.add(Event(f"{person.name} enrolled in Medicare at age {age}"))

    def out_of_pocket_bands(self, model: Any):
        return model.config.healthcare.medical_cost_bands

    def long_term_care_program(self, person: Any) -> USMedicaid:
        return US_MEDICAID

    @staticmethod
    def marketplace(person: Any) -> Any:
        """The person's ACA marketplace coverage (a ``MarketplaceCoverage`` on an active health policy), or None."""
        for policy in person.model.registries.general_insurance_policies.get_items(person):
            found = getattr(policy.coverage, "marketplace", None)
            if found is not None and policy.is_coverage_active:
                return found
        return None

    def reimburse_medical(self, unit: Any, shortfall: float) -> float:
        """HSA qualified medical distributions: this year's unreimbursed medical costs, paid tax-free from the members'
        HSAs (:func:`~life_model.countries.us.person_rules.reimburse_medical`)."""
        from .person_rules import reimburse_medical

        return reimburse_medical(unit, shortfall)

    def advance_premium_credit(self, policy: Any, premium: float) -> float:
        """A marketplace policy's advance premium tax credit for the month, recorded on its coverage for Form 8962
        (:func:`~life_model.countries.us.agents.marketplace.advance_premium_credit`)."""
        from .agents.marketplace import advance_premium_credit

        return advance_premium_credit(policy, premium)

    @staticmethod
    def premium_tax_credit(*args: Any, **kwargs: Any) -> Any:
        """The premium tax credit (Form 8962): :func:`life_model.countries.us.tax.ptc.premium_tax_credit`."""
        from .tax.ptc import premium_tax_credit

        return premium_tax_credit(*args, **kwargs)


def _part_b_penalty_pct(person: Any) -> float:
    profile = person.profiles.get("US")
    return profile.health.get("part_b_penalty_pct", 0.0) if profile is not None else 0.0


#: The U.S. pack's health system.
US_HEALTH_SYSTEM = USHealthSystem()
