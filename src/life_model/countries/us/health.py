# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. health system (Plan 38-D4): Medicare with IRMAA, the ACA marketplace and Medicaid's long-term care.

:data:`US_HEALTH_SYSTEM` is the U.S. pack's ``Country.health_system``. It wraps the existing U.S. code:

* **coverage**: Medicare from the configured eligibility age (65) while the person lives in the U.S.
  (``Coverage("US", "medicare", "medicare_premium")``); before that age there is no public coverage. Marketplace
  coverage is private insurance with a tax credit: :meth:`USHealthSystem.marketplace` is the person's
  ``MarketplaceCoverage`` (Form 1095-A), and :meth:`USHealthSystem.premium_tax_credit` is
  :func:`life_model.tax.ptc.premium_tax_credit` (Form 8962), which the U.S. return applies;
* **premiums**: Part B and Part D with the IRMAA surcharge from the two-year MAGI lookback
  (:func:`~life_model.healthcare.medicare.medicare_annual_premium`);
* **out-of-pocket bands**: the configured age-banded cost curve (``healthcare.medical_cost_bands``);
* **long-term care**: Medicaid (:data:`US_MEDICAID`), the #261 asset test and patient pay of
  :class:`~life_model.healthcare.long_term_care.LongTermCare`.

The Medicare enrolment month is kept in the U.S. profile (``profile("US").health["medicare_enrolled"]``), so a move
abroad and back finds it again (Plan 40 adds the Part B late-enrolment penalty on top of it).
"""

from typing import Any

from ...health_system import Coverage, HealthSystemDefaults

__all__ = ["MEDICARE", "US_HEALTH_SYSTEM", "US_MEDICAID", "USHealthSystem", "USMedicaid"]

#: Medicare coverage (its premiums are charged under the ``medicare_premium`` spending category).
MEDICARE = Coverage("US", "medicare", "medicare_premium")


class USMedicaid:
    """Medicaid's long-term care: the asset test (with the community spouse resource allowance) and patient pay (with
    the personal needs and spouse maintenance allowances), as :class:`~life_model.healthcare.long_term_care.LongTermCare`
    figures them."""

    name = "Medicaid"

    def eligible(self, care: Any) -> bool:
        return care.medicaid_eligible()

    def patient_pay(self, care: Any, cost: float) -> float:
        spouse = care._community_spouse()
        spouse_income = care._last_spouse_income if spouse is not None else None
        return care.patient_pay(cost, monthly_income=care._last_month_income, spouse_monthly_income=spouse_income)


#: U.S. Medicaid's long-term care.
US_MEDICAID = USMedicaid()


class USHealthSystem(HealthSystemDefaults):
    """The U.S. health system (see the module docstring)."""

    country = "US"
    currency = "USD"

    def coverage(self, person: Any, year: int, month: int) -> Coverage | None:
        """Medicare from the eligibility age (exact age), while living in the U.S."""
        if person.age_years_fractional < person.model.config.healthcare.medicare.eligibility_age:
            return None
        if person.residence_at(year, month).country != self.country:
            return None
        return MEDICARE

    def annual_premium(self, person: Any, year: int) -> float:
        """The year's Medicare premium (Part B + Part D + IRMAA)."""
        from ...healthcare.medicare import medicare_annual_premium

        return medicare_annual_premium(person, year)

    def on_covered(self, person: Any, coverage: Coverage, month: tuple[int, int]) -> None:
        """Log the Medicare enrolment the first month it is charged, and record it in the U.S. profile."""
        from .profile import us_profile

        state = us_profile(person).health
        if "medicare_enrolled" not in state:
            from ...model import Event

            state["medicare_enrolled"] = month
            person.model.event_log.add(Event(f"{person.name} enrolled in Medicare at age {person.age}"))

    def out_of_pocket_bands(self, model: Any):
        return model.config.healthcare.medical_cost_bands

    def long_term_care_program(self, person: Any) -> USMedicaid:
        return US_MEDICAID

    @staticmethod
    def marketplace(person: Any) -> Any:
        """The person's ACA marketplace coverage (a ``MarketplaceCoverage`` on an active health policy), or None."""
        for policy in person.model.registries.general_insurance_policies.get_items(person):
            found = getattr(policy, "marketplace", None)
            if found is not None and policy.is_coverage_active:
                return found
        return None

    @staticmethod
    def premium_tax_credit(*args: Any, **kwargs: Any) -> Any:
        """The premium tax credit (Form 8962): :func:`life_model.tax.ptc.premium_tax_credit`."""
        from ...tax.ptc import premium_tax_credit

        return premium_tax_credit(*args, **kwargs)


#: The U.S. pack's health system.
US_HEALTH_SYSTEM = USHealthSystem()
