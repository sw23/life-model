# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The ACA marketplace's side of a marketplace health policy: each covered month's advance premium tax credit.

The :class:`~life_model.insurance.coverage.HealthCoverage` of a policy bought on the marketplace has
``marketplace=MarketplaceCoverage(slcsp_monthly=..., advance_monthly=...)``. Each covered month the policy asks the
U.S. health system for the month's advance credit (:meth:`~life_model.health_system.HealthSystem
.advance_premium_credit`), which is :func:`advance_premium_credit` here: it records the month on the coverage's
``ptc_months`` (Form 1095-A: enrollment premium, second-lowest-cost silver plan premium, advance credit), which the
return's Form 8962 reads, and returns the advance credit; the person pays the rest of the premium.

The advance credit is the policy's ``advance_monthly``: None (no advance payments), a dollar amount (at most the
month's premium), or ``"estimate"``, the marketplace's estimate from the household's last return: the monthly credit
last year's AGI would earn for this coverage, figured once a year (none without a prior return).
"""

from typing import Any

__all__ = ["advance_premium_credit"]


def advance_premium_credit(policy: Any, premium: float) -> float:
    """Record ``policy``'s covered month at ``premium`` (its coverage's ``ptc_months``) and return the month's advance credit.

    The benchmark (second-lowest-cost silver plan) premium grows with the policy's premium.
    """
    growth = policy.annual_premium / policy.base_annual_premium if policy.base_annual_premium else 1.0
    slcsp = policy.coverage.marketplace.slcsp_monthly * growth
    advance = _advance_monthly(policy, premium, slcsp)
    policy.coverage.ptc_months.append((premium, slcsp, advance))
    return advance


def _advance_monthly(policy: Any, premium: float, slcsp: float) -> float:
    """This month's advance premium tax credit (1095-A column C)."""
    coverage = policy.coverage
    advance = coverage.marketplace.advance_monthly
    if advance is None:
        return 0.0
    if advance != "estimate":
        return min(float(advance), premium)
    year = policy.model.year
    if coverage._advance_estimate is None or coverage._advance_estimate[0] != year:
        coverage._advance_estimate = (year, _estimate_advance(policy, premium, slcsp))
    return coverage._advance_estimate[1]


def _estimate_advance(policy: Any, premium: float, slcsp: float) -> float:
    """The marketplace's estimate: the monthly credit last year's household income would earn (no estimate without a
    prior return)."""
    from ....people.payment_unit import PaymentUnit
    from ..profile import us_profile
    from ..tax.household import dependent_counts
    from ..tax.ptc import estimated_advance_monthly

    params = policy.model.year_config.tax.federal.premium_tax_credit
    income = us_profile(policy.person).agi_history.get(policy.model.year - 1)
    if params is None or income is None:
        return 0.0
    unit = PaymentUnit.for_member(policy.person)
    status = unit.coordinator.filing_unit("US").state.filing_status
    counts = dependent_counts(unit)
    size = (2 if status.name == "MARRIED_FILING_JOINTLY" else 1) + counts["ctc"] + counts["other"]
    return estimated_advance_monthly(income, size, premium, slcsp, status, params)
