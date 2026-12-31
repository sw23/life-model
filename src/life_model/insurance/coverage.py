# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What an insurance policy covers: the terms, and the claim in progress, of one type of policy.

An :class:`~life_model.insurance.general_insurance.Insurance` policy is the same thing whatever it insures: a company, a
premium, a coverage amount and claims against it. What differs by type is its **coverage**, an object the policy holds
(``policy.coverage``) and asks four things:

* :meth:`InsuranceCoverage.charge_premium`: what is due for the premium this month;
* :meth:`InsuranceCoverage.pay_benefits`: what the policy pays this month without a claim being filed;
* :attr:`InsuranceCoverage.claim_limit`: the most one claim can be for;
* :meth:`InsuranceCoverage.passes_to`: whether the policy goes on for the heir when its owner dies.

:class:`InsuranceCoverage` itself has no terms of its own (auto, home, renters, umbrella, flood, earthquake). A type that
has some is a subclass: :class:`HealthCoverage`, :class:`DisabilityCoverage` and :class:`LongTermCareCoverage`. A new
type needs an :class:`InsuranceType`, and a coverage when it has terms; the policy does not change.
"""

import math
from collections.abc import Mapping
from enum import Enum
from typing import TYPE_CHECKING, Any

from ..health_system import health_system_for
from ..ledger import FlowKind
from ..model import Event, month_index, snap_money
from ..tax.income import IncomeType

if TYPE_CHECKING:
    from ..people.person import Person
    from .general_insurance import Insurance

__all__ = [
    "DisabilityCoverage",
    "HealthCoverage",
    "InsuranceCoverage",
    "InsuranceType",
    "LongTermCareCoverage",
    "coverage_for",
]


class InsuranceType(Enum):
    """Types of insurance coverage"""

    AUTO = "Auto"
    HOME = "Home"
    HEALTH = "Health"
    DISABILITY = "Disability"
    UMBRELLA = "Umbrella"
    RENTERS = "Renters"
    FLOOD = "Flood"
    EARTHQUAKE = "Earthquake"
    LONG_TERM_CARE = "Long Term Care"


class InsuranceCoverage:
    """The coverage of one policy (see the module docstring): of a type with no terms of its own, unless a subclass."""

    #: The policy that has this coverage, set when the policy is made.
    policy: "Insurance"

    def __init__(self, insurance_type: InsuranceType):
        """InsuranceCoverage

        Args:
            insurance_type: What the policy insures (a type without a coverage class of its own).
        """
        own = _OWN_COVERAGE.get(insurance_type)
        if own is not None and not isinstance(self, own):
            raise ValueError(f"the coverage of a {insurance_type.name} policy is a {own.__name__}")
        self.insurance_type = insurance_type

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.insurance_type.name})"

    def attach(self, policy: "Insurance") -> None:
        """Make this ``policy``'s coverage. A coverage holds its policy's claim, so it belongs to one policy."""
        if getattr(self, "policy", None) is not None:
            raise ValueError("a coverage belongs to one policy: make another for the second")
        self.policy = policy

    @property
    def claim_limit(self) -> float:
        """The most one claim can be for: the policy's coverage amount."""
        return self.policy.coverage_amount

    def charge_premium(self) -> None:
        """Charge what is due this month: the year's premium in the year's first month."""
        if self.policy.model.is_year_start and self.policy.is_coverage_active:
            self.policy.pay_premium()

    def pay_benefits(self) -> None:
        """Pay the month's benefits of a claim in progress (none by default: claims are filed for a loss)."""

    def year_so_far(self) -> dict[str, Any]:
        """What the coverage counts over a year, by figure (none by default; :meth:`Insurance.year_so_far
        <life_model.insurance.general_insurance.Insurance.year_so_far>`)."""
        return {}

    def resume_year(self, figures: "Mapping[str, Any]") -> None:
        """Take over the year from :meth:`year_so_far`'s figures."""

    def passes_to(self, heir: "Person", *, is_spouse: bool) -> bool:
        """Whether the policy goes on for ``heir`` when its owner dies. It does when it covers what the heir takes over
        (a car, a home, the household's liability); a coverage of the owner's own life or health ends."""
        return True

    def drop_unpaid_month(self) -> None:
        """Forget what this month's premium was recorded for: the owner died before it was paid."""


class HealthCoverage(InsuranceCoverage):
    """The coverage of a health policy the person pays for themselves (a job's premiums are payroll deductions)."""

    def __init__(
        self,
        *,
        oop_max_annual: float | None = None,
        coinsurance_pct: float | None = None,
        marketplace: Any = None,
    ):
        """HealthCoverage

        Args:
            oop_max_annual: The out-of-pocket maximum per year. With it or ``coinsurance_pct`` the policy caps the
                person's ``MedicalCosts``: they pay the year's costs up to the policy's ``deductible``, then
                ``coinsurance_pct`` of the rest, at most ``oop_max_annual``.
            coinsurance_pct: The person's share of costs above the deductible (100 when unset).
            marketplace: A subsidy from the health system of the country the policy is in, such as the U.S. ACA
                marketplace's :class:`~life_model.countries.us.tax.ptc.MarketplaceCoverage`: the premium is paid a
                twelfth a month while coverage is active, net of the system's advance subsidy
                (:meth:`~life_model.health_system.HealthSystem.advance_premium_credit`; the U.S. figures the
                year's premium tax credit on the return, Form 8962).
        """
        super().__init__(InsuranceType.HEALTH)
        self.oop_max_annual = oop_max_annual
        self.coinsurance_pct = coinsurance_pct
        self.marketplace = marketplace
        #: This year's covered months as the subsidy's health system records them (the U.S.: ``(enrollment premium,
        #: SLCSP premium, advance credit)``, Form 1095-A).
        self.ptc_months: list[tuple[float, float, float]] = []
        #: The subsidy's yearly estimate ``(year, monthly amount)``, kept by its health system.
        self._advance_estimate: tuple[int, float] | None = None

    def year_so_far(self) -> dict[str, Any]:
        """The months of subsidized coverage and the year's advance subsidy."""
        year, advance = self._advance_estimate or (None, 0.0)
        figures = {"covered_months": list(self.ptc_months)} if self.ptc_months else {}
        return {**figures, "advance_monthly": advance} if year == self.policy.model.year else figures

    def resume_year(self, figures: "Mapping[str, Any]") -> None:
        self.ptc_months = [tuple(month) for month in figures.get("covered_months", ())]
        if figures.get("advance_monthly") is not None:
            self._advance_estimate = (self.policy.model.year, figures["advance_monthly"])

    @property
    def caps_medical_costs(self) -> bool:
        """Whether the coverage has cost sharing that limits the person's medical costs."""
        return self.oop_max_annual is not None or self.coinsurance_pct is not None

    def out_of_pocket(self, gross: float) -> float:
        """The person's share of ``gross`` covered costs in a year: the deductible, then coinsurance,
        capped at the out-of-pocket maximum."""
        deductible = self.policy.deductible
        share = 1.0 if self.coinsurance_pct is None else self.coinsurance_pct / 100
        paid = min(gross, deductible) + share * max(0.0, gross - deductible)
        return paid if self.oop_max_annual is None else min(paid, self.oop_max_annual)

    def charge_premium(self) -> None:
        """The year's premium in its first month, or, for subsidized coverage, a twelfth of it each covered month: the
        policy's health system pays its advance subsidy toward it
        (:meth:`~life_model.health_system.HealthSystem.advance_premium_credit`) and the person pays the rest."""
        if self.marketplace is None:
            super().charge_premium()
            return
        policy = self.policy
        if policy.model.is_year_start:
            self.ptc_months = []
        if policy.person.is_deceased or not policy.is_coverage_active:
            return
        premium = policy.annual_premium / 12
        advance = health_system_for(policy.jurisdiction.country).advance_premium_credit(policy, premium)
        policy.charge(premium - advance)

    def passes_to(self, heir: "Person", *, is_spouse: bool) -> bool:
        """A policy covers its owner and ends with them. Marketplace coverage can be a couple's (its benchmark premium is
        for "the people covered"), so it goes on for a surviving spouse, unless the spouse has a health policy too."""
        if self.marketplace is None or not is_spouse:
            return False
        policies = heir.model.registries.general_insurance_policies.get_items(heir)
        return not any(policy.is_active and isinstance(policy.coverage, HealthCoverage) for policy in policies)

    def drop_unpaid_month(self) -> None:
        """The month is not one of coverage for the premium tax credit (26 CFR 1.36B-3(c)(1)(ii): its premium is paid)."""
        self.ptc_months = self.ptc_months[:-1]


class DisabilityCoverage(InsuranceCoverage):
    """The coverage of a disability policy: it replaces part of the person's pay once they are disabled."""

    def __init__(
        self,
        *,
        benefit_pct: float | None = None,
        benefit_max_monthly: float | None = None,
        elimination_months: int = 3,
        benefit_end_age: float | None = None,
        premiums_pretax: bool = False,
    ):
        """DisabilityCoverage

        Args:
            benefit_pct: The share of pre-disability pay replaced (e.g. 60).
            benefit_max_monthly: The monthly benefit cap.
            elimination_months: Months from the disability before benefits start.
            benefit_end_age: Age benefits stop (the policy's ``coverage_end_age``, else 65, when unset).
            premiums_pretax: True when the premiums were paid by the employer or pre-tax (benefits are then taxable
                income, IRC §104(a)(3), §105(a)); False (default): an individually paid policy, whose benefits are
                tax-free.
        """
        super().__init__(InsuranceType.DISABILITY)
        self.benefit_pct = benefit_pct
        self.benefit_max_monthly = benefit_max_monthly
        self.elimination_months = elimination_months
        self.benefit_end_age = benefit_end_age
        self.premiums_pretax = premiums_pretax
        #: The claim's ``(month index it pays from, monthly benefit)`` once disabled.
        self.claim: tuple[int, float] | None = None
        #: Every benefit paid so far.
        self.benefits_paid = 0.0

    def open_claim(self, monthly_pay: float | None = None) -> float:
        """Open a claim now: the benefit (``benefit_pct`` of ``monthly_pay``, default the person's current base pay, up
        to ``benefit_max_monthly``) is paid monthly from the end of the elimination period. Returns the monthly benefit
        (0 for a policy without one, or not in force)."""
        policy = self.policy
        if not self.benefit_pct or not policy.is_coverage_active:
            return 0.0
        if monthly_pay is None:
            monthly_pay = sum(job.salary.base for job in policy.person.jobs if not job.retired) / 12
        benefit = monthly_pay * self.benefit_pct / 100
        if self.benefit_max_monthly is not None:
            benefit = min(benefit, self.benefit_max_monthly)
        model = policy.model
        self.claim = (month_index(model.year, model.month) + self.elimination_months, benefit)
        model.event_log.add(
            Event(
                f"{policy.person.name} filed a disability claim with {policy.company}: "
                f"{model.format_money(benefit)}/month after "
                f"{self.elimination_months} months"
            )
        )
        return benefit

    def charge_premium(self) -> None:
        """The year's premium in its first month (none once a claim is open)."""
        if self.claim is None:
            super().charge_premium()

    def pay_benefits(self) -> None:
        """An open claim's monthly benefit, from the end of the elimination period to the age benefits stop."""
        policy = self.policy
        person = policy.person
        if self.claim is None or person.is_deceased:
            return
        start, benefit = self.claim
        end_age = self.benefit_end_age if self.benefit_end_age is not None else (policy.coverage_end_age or 65)
        if month_index(policy.model.year, policy.model.month) < start or person.age_years_fractional >= end_age:
            return
        if self.premiums_pretax:
            person.income.add(IncomeType.ORDINARY, benefit, source="disability_benefits", origin=policy)
        person.receive_cash(
            benefit,
            source=f"{policy.company} (disability insurance)",
            kind=FlowKind.BENEFIT,
            cause="disability benefit",
            currency=policy.currency,
        )
        self.benefits_paid = snap_money(self.benefits_paid + benefit)

    def passes_to(self, heir: "Person", *, is_spouse: bool) -> bool:
        """No: the policy, and the benefits of an open claim, replace the owner's own pay."""
        return False


class LongTermCareCoverage(InsuranceCoverage):
    """The coverage of a long-term care policy: its ``coverage_amount`` is the yearly benefit while the person needs
    care."""

    def __init__(
        self,
        *,
        elimination_months: int = 3,
        benefit_growth_pct: float = 0.0,
        lifetime_benefit_max: float | None = None,
        waive_premium_in_claim: bool = True,
    ):
        """LongTermCareCoverage

        Args:
            elimination_months: Care months before benefits start, met once over every episode.
            benefit_growth_pct: An inflation rider: the annual benefit (the policy's ``coverage_amount``) and the
                lifetime maximum grow by this percent a year, compounded from the policy's first year.
            lifetime_benefit_max: The policy's lifetime benefit pool (None: unlimited).
            waive_premium_in_claim: No premium is due for a year that starts while benefits are being paid
                (default True).
        """
        super().__init__(InsuranceType.LONG_TERM_CARE)
        self.elimination_months = elimination_months
        self.benefit_growth_pct = benefit_growth_pct
        self.lifetime_benefit_max = lifetime_benefit_max
        self.waive_premium_in_claim = waive_premium_in_claim

    @property
    def benefit_growth_factor(self) -> float:
        """The inflation rider's growth of the benefit since the year its amounts are in (1 without a rider)."""
        return (1 + self.benefit_growth_pct / 100) ** max(0, self.policy.model.year - self.policy.terms_year)

    @property
    def claim_limit(self) -> float:
        """The most one claim can be for: the coverage amount, grown by any inflation rider."""
        return self.policy.coverage_amount * self.benefit_growth_factor

    @property
    def lifetime_benefit_remaining(self) -> float:
        """What the lifetime maximum (grown by any inflation rider) has left (infinite when unlimited)."""
        if self.lifetime_benefit_max is None:
            return math.inf
        return max(0.0, self.lifetime_benefit_max * self.benefit_growth_factor - self.policy.stat_claims_paid_out)

    @property
    def premium_waived(self) -> bool:
        """Whether no premium is due because the policy is paying benefits."""
        if not self.waive_premium_in_claim or self.lifetime_benefit_remaining <= 0:
            return False
        return any(care.receiving_benefits(self.elimination_months) for care in self.policy.person.long_term_care)

    def charge_premium(self) -> None:
        """The year's premium in its first month, unless it is waived."""
        policy = self.policy
        if policy.model.is_year_start and policy.is_coverage_active and self.premium_waived:
            policy.model.event_log.add(
                Event(f"{policy.person.name}'s {policy.company} long-term-care premium is waived during the claim")
            )
        else:
            super().charge_premium()

    def passes_to(self, heir: "Person", *, is_spouse: bool) -> bool:
        """No: the policy pays for the owner's own care."""
        return False


#: The coverage class of each type of insurance that has terms of its own.
_OWN_COVERAGE: dict[InsuranceType, Any] = {
    InsuranceType.HEALTH: HealthCoverage,
    InsuranceType.DISABILITY: DisabilityCoverage,
    InsuranceType.LONG_TERM_CARE: LongTermCareCoverage,
}


def coverage_for(insurance_type: InsuranceType, **terms: Any) -> InsuranceCoverage:
    """A coverage of ``insurance_type`` with ``terms``, the arguments of the type's own coverage class (a type without
    one takes none)."""
    own = _OWN_COVERAGE.get(insurance_type)
    return InsuranceCoverage(insurance_type, **terms) if own is None else own(**terms)
