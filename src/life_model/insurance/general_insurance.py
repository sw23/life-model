# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import html
import math
from enum import Enum
from typing import cast

from ..health_system import health_system_for
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import Event, LifeModel, LifeModelAgent, month_index, snap_money
from ..people.person import Person
from ..situs import assign_situs
from ..tax.income import IncomeType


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


class ClaimStatus(Enum):
    """Status of insurance claims"""

    PENDING = "Pending"
    APPROVED = "Approved"
    DENIED = "Denied"
    SETTLED = "Settled"


class InsuranceClaim:
    """Represents an insurance claim"""

    def __init__(self, claim_id: str, amount: float, description: str, claim_date: int, deductible: float = 0.0):
        self.claim_id = claim_id
        self.amount = amount
        self.description = description
        self.claim_date = claim_date
        self.deductible = deductible
        self.status = ClaimStatus.PENDING
        self.payout_amount = 0.0
        self.settlement_date: int | None = None


class Insurance(LifeModelAgent):
    """A policy other than life insurance: a yearly premium, and claims for covered losses up to the coverage amount
    less the deductible.

    Health, disability and long-term care policies have terms of their own, so each is a class:
    :class:`HealthInsurance`, :class:`DisabilityInsurance` and :class:`LongTermCareInsurance`. ``Insurance`` itself is
    any other type (auto, home, renters, umbrella, flood, earthquake)."""

    def __init__(
        self,
        owner: Person,
        insurance_type: InsuranceType,
        company: str,
        premium_annual: float,
        coverage_amount: float,
        deductible: float = 0,
        coverage_start_age: int | None = None,
        coverage_end_age: int | None = None,
        premium_increase_pct: float | None = None,
        max_claims_per_year: int | None = None,
        *,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Insurance

        Args:
            owner: The person who owns this insurance
            insurance_type: Type of insurance (one without a class of its own)
            company: Insurance company name
            premium_annual: Annual premium cost
            coverage_amount: Coverage amount/limit
            deductible: Insurance deductible amount
            coverage_start_age: Age when coverage starts (None for immediate)
            coverage_end_age: Age when coverage ends (None for lifetime)
            premium_increase_pct: Annual premium increase percentage. Configured default if None.
            max_claims_per_year: Maximum claims allowed per year. Configured default if None.
            jurisdiction, currency: The policy's country (default: the owner's residence) and its currency.
        """
        own = _OWN_CLASSES.get(insurance_type)
        if own is not None and not isinstance(self, own):
            raise ValueError(f"a {insurance_type.name} policy is a {own.__name__}, not an Insurance")
        person, annual_premium, premium_increase_rate = owner, premium_annual, premium_increase_pct
        super().__init__(cast(LifeModel, person.model))
        assign_situs(self, person, jurisdiction=jurisdiction, currency=currency)
        self.model: LifeModel = cast("LifeModel", self.model)
        general_config = self.model.base_config.insurance.general
        if premium_increase_rate is None:
            premium_increase_rate = general_config.default_premium_increase_rate
        if max_claims_per_year is None:
            max_claims_per_year = general_config.default_max_claims_per_year
        self.person = person
        self.insurance_type = insurance_type
        self.company = company
        self.annual_premium = annual_premium
        self.base_annual_premium = annual_premium
        self.coverage_amount = coverage_amount
        self.deductible = deductible
        self.coverage_start_age = coverage_start_age or person.age
        self.coverage_end_age = coverage_end_age
        self.premium_increase_rate = premium_increase_rate
        self.max_claims_per_year = max_claims_per_year

        # State tracking
        self.is_active = True
        self.policy_start_year = self.model.year
        self.claims_history: list[InsuranceClaim] = []
        self.claims_this_year = 0

        # Statistics tracking
        self.stat_premiums_paid = 0.0
        self.stat_claims_filed = 0
        self.stat_claims_paid_out = 0.0
        self.stat_deductibles_paid = 0.0

        # Register with model
        self.model.registries.general_insurance_policies.register(person, self)

    @property
    def is_coverage_active(self) -> bool:
        """Check if coverage is currently active based on age"""
        if not self.is_active:
            return False
        if self.person.age < self.coverage_start_age:
            return False
        return not (self.coverage_end_age and self.person.age > self.coverage_end_age)

    @property
    def years_active(self) -> int:
        """Years the policy has been active"""
        return self.model.year - self.policy_start_year

    @property
    def claim_limit(self) -> float:
        """The most one claim can be for: the coverage amount."""
        return self.coverage_amount

    def pay_premium(self) -> bool:
        """Charge the annual premium through the tax unit's bill path (once a year, in the first
        month of the year).

        The premium is added to the person's spending (``spending.add_expense``) so it is paid with
        that month's bills through the household waterfall — a cash-poor retiree draws a 401k to
        cover it — and it is reflected in ``stat_money_spent``.

        Solvency is resolved at settlement: a unit-wide shortfall becomes debt (as with any other
        bill). A single missed payment does not lapse the policy — an always-paid-if-solvent
        simplification (documented).

        Returns True when the premium was charged (coverage active), else False.
        """
        if not self.is_coverage_active:
            return False

        self.person.spending.add_expense(self.annual_premium, category="insurance_premium", currency=self.currency)
        self.stat_premiums_paid += self.annual_premium
        self.premium_paid_year = (self.model.year, self.annual_premium)
        return True

    def file_claim(self, claim_amount: float, description: str, *, charge_loss: bool = True) -> InsuranceClaim | None:
        """File an insurance claim.

        Args:
            claim_amount: The size of the covered loss being claimed.
            description: Description of the claim.
            charge_loss: When True (default) the person incurs the loss from their bank at claim
                time (single-deductible convention). Pass False when the loss has already been
                charged elsewhere (e.g. LTC care costs routed through the bill path)
                so only the payout is credited.
        """
        if not self.is_coverage_active:
            return None

        if self.claims_this_year >= self.max_claims_per_year:
            self.model.event_log.add(
                Event(f"{self.person.name} cannot file more claims this year ({self.insurance_type.value})")
            )
            return None

        # Create claim
        claim_id = f"{self.insurance_type.value}_{self.model.year}_{len(self.claims_history) + 1}"
        claim = InsuranceClaim(
            claim_id=claim_id,
            amount=claim_amount,
            description=description,
            claim_date=self.model.year,
            deductible=self.deductible,
        )

        self.claims_history.append(claim)
        self.claims_this_year += 1
        self.stat_claims_filed += 1

        # Process claim automatically (simplified)
        self.process_claim(claim, charge_loss=charge_loss)

        self.model.event_log.add(
            Event(
                f"{self.person.name} filed {self.insurance_type.value} claim for "
                f"{self.model.format_money(claim_amount)}"
            )
        )
        return claim

    def process_claim(self, claim: InsuranceClaim, *, charge_loss: bool = True) -> bool:
        """Process an insurance claim (see :meth:`file_claim` for ``charge_loss``)."""
        if claim.status != ClaimStatus.PENDING:
            return False

        # Check if claim is within coverage limits
        limit = self.claim_limit
        if claim.amount > limit + 1e-9:
            claim.status = ClaimStatus.DENIED
            self.model.event_log.add(Event(f"{self.person.name}'s claim denied - exceeds coverage limit"))
            return False

        # Calculate payout (simplified approval logic)
        if claim.amount > claim.deductible:
            claim.payout_amount = min(claim.amount - claim.deductible, limit)
            claim.status = ClaimStatus.APPROVED
            claim.settlement_date = self.model.year

            # Single-deductible convention: the person incurs the loss (the full claim amount)
            # and the insurer reimburses it net of the deductible. The net cash effect on the
            # person is therefore exactly the deductible. When the loss was already charged
            # through another path (charge_loss=False), only the payout is credited.
            if charge_loss:
                self.person.deduct_from_bank_accounts(
                    claim.amount,
                    kind=FlowKind.SPENDING,
                    sink=f"insured loss: {claim.description}",
                    cause=f"{self.insurance_type.value} claim",
                )
            self.person.receive_cash(
                claim.payout_amount,
                source=f"{self.company} ({self.insurance_type.value} insurance)",
                kind=FlowKind.BENEFIT,
                cause=f"{self.insurance_type.value} claim payout",
                currency=self.currency,
            )
            self.stat_deductibles_paid += claim.deductible
            self.stat_claims_paid_out += claim.payout_amount

            self.model.event_log.add(
                Event(f"{self.person.name} received {self.model.format_money(claim.payout_amount)} insurance payout")
            )
            return True
        else:
            claim.status = ClaimStatus.DENIED
            self.model.event_log.add(Event(f"{self.person.name}'s claim denied - below deductible"))
            return False

    def cancel_policy(self):
        """Cancel the insurance policy"""
        self.is_active = False
        self.model.event_log.add(Event(f"{self.person.name} cancelled {self.insurance_type.value} insurance"))

    def update_coverage(self, new_coverage_amount: float, new_deductible: float | None = None):
        """Update coverage amount and optionally deductible"""
        old_coverage = self.coverage_amount
        self.coverage_amount = new_coverage_amount

        if new_deductible is not None:
            self.deductible = new_deductible

        # Adjust premium based on coverage change. Scale the *current* premium (which may have
        # compounded from step() increases) rather than the base, so accumulated increases are
        # preserved.
        coverage_ratio = new_coverage_amount / old_coverage
        self.annual_premium *= coverage_ratio
        self.base_annual_premium *= coverage_ratio

        self.model.event_log.add(
            Event(
                f"{self.person.name} updated {self.insurance_type.value} coverage to "
                f"{self.model.format_money(new_coverage_amount)}"
            )
        )

    def get_claim_history(self, year: int | None = None) -> list[InsuranceClaim]:
        """Get claims history, optionally filtered by year"""
        if year is None:
            return self.claims_history.copy()
        return [claim for claim in self.claims_history if claim.claim_date == year]

    def get_total_claims_amount(self, year: int | None = None) -> float:
        """Get total amount of claims filed, optionally for a specific year"""
        claims = self.get_claim_history(year)
        return sum(claim.amount for claim in claims)

    def get_total_payouts(self, year: int | None = None) -> float:
        """Get total payouts received, optionally for a specific year"""
        claims = self.get_claim_history(year)
        return sum(claim.payout_amount for claim in claims if claim.status == ClaimStatus.APPROVED)

    def on_year_end(self):
        """Year end: reset the year's claim count and apply the premium increase for next year."""
        if not self.is_active:
            return

        # Reset yearly claim counter
        self.claims_this_year = 0

        # Apply premium increases
        if self.years_active > 0:
            self.annual_premium *= 1 + self.premium_increase_rate / 100

    def pre_step(self):
        """Pay the annual premium in the first month of each year (January, or the start month)."""
        if self.model.is_year_start and self.is_coverage_active:
            self.pay_premium()

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Type: {self.insurance_type.value}</li>"
        desc += f"<li>Company: {html.escape(self.company)}</li>"
        desc += f"<li>Annual Premium: ${self.annual_premium:,.2f}</li>"
        desc += f"<li>Coverage: ${self.coverage_amount:,.2f}</li>"
        desc += f"<li>Deductible: ${self.deductible:,.2f}</li>"
        desc += f"<li>Status: {'Active' if self.is_coverage_active else 'Inactive'}</li>"
        desc += f"<li>Claims Filed: {self.stat_claims_filed}</li>"
        desc += f"<li>Total Payouts: ${self.stat_claims_paid_out:,.2f}</li>"
        desc += "</ul>"
        return desc


class HealthInsurance(Insurance):
    """A health policy the person pays for themselves (a job's premiums are payroll deductions)."""

    def __init__(
        self,
        owner: Person,
        company: str,
        premium_annual: float,
        coverage_amount: float,
        deductible: float = 0,
        coverage_start_age: int | None = None,
        coverage_end_age: int | None = None,
        premium_increase_pct: float | None = None,
        max_claims_per_year: int | None = None,
        *,
        oop_max_annual: float | None = None,
        coinsurance_pct: float | None = None,
        marketplace=None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """HealthInsurance

        The arguments every policy has are :class:`Insurance`'s.

        Args:
            oop_max_annual: The out-of-pocket maximum per year. With it or ``coinsurance_pct`` the policy caps the
                person's ``MedicalCosts``: they pay the year's costs up to ``deductible``, then
                ``coinsurance_pct`` of the rest, at most ``oop_max_annual``.
            coinsurance_pct: The person's share of costs above the deductible (100 when unset).
            marketplace: A subsidy from the health system of the country the policy is in, such as the U.S. ACA
                marketplace's :class:`~life_model.countries.us.tax.ptc.MarketplaceCoverage`: the premium is paid a
                twelfth a month while coverage is active, net of the system's advance subsidy
                (:meth:`~life_model.health_system.HealthSystem.advance_premium_credit`; the U.S. figures the
                year's premium tax credit on the return, Form 8962).
        """
        super().__init__(
            owner,
            InsuranceType.HEALTH,
            company,
            premium_annual,
            coverage_amount,
            deductible,
            coverage_start_age,
            coverage_end_age,
            premium_increase_pct,
            max_claims_per_year,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.oop_max_annual = oop_max_annual
        self.coinsurance_pct = coinsurance_pct
        self.marketplace = marketplace
        #: This year's covered months as the subsidy's health system records them (the U.S.: ``(enrollment premium,
        #: SLCSP premium, advance credit)``, Form 1095-A).
        self.ptc_months: list[tuple[float, float, float]] = []
        #: The subsidy's yearly estimate ``(year, monthly amount)``, kept by its health system.
        self._advance_estimate: tuple[int, float] | None = None

    @property
    def caps_medical_costs(self) -> bool:
        """Whether the policy has cost sharing that limits the person's medical costs."""
        return self.oop_max_annual is not None or self.coinsurance_pct is not None

    def out_of_pocket(self, gross: float) -> float:
        """The person's share of ``gross`` covered costs in a year: the deductible, then coinsurance,
        capped at the out-of-pocket maximum."""
        share = 1.0 if self.coinsurance_pct is None else self.coinsurance_pct / 100
        paid = min(gross, self.deductible) + share * max(0.0, gross - self.deductible)
        return paid if self.oop_max_annual is None else min(paid, self.oop_max_annual)

    def pre_step(self):
        """Pay the year's premium in its first month, or, for subsidized coverage, a twelfth of it each covered
        month, net of the advance subsidy."""
        if self.marketplace is not None:
            self._marketplace_month()
        else:
            super().pre_step()

    def _marketplace_month(self) -> None:
        """A covered month of a subsidized policy: the policy's health system pays its advance subsidy toward the
        month's premium (:meth:`~life_model.health_system.HealthSystem.advance_premium_credit`) and the person pays
        the rest."""
        if self.model.is_year_start:
            self.ptc_months = []
        if self.person.is_deceased or not self.is_coverage_active:
            return
        premium = self.annual_premium / 12
        advance = health_system_for(self.jurisdiction.country).advance_premium_credit(self, premium)
        self.person.spending.add_expense(premium - advance, category="insurance_premium", currency=self.currency)
        self.stat_premiums_paid += premium - advance


class DisabilityInsurance(Insurance):
    """A disability policy: it replaces part of the person's pay once they are disabled."""

    def __init__(
        self,
        owner: Person,
        company: str,
        premium_annual: float,
        coverage_amount: float,
        deductible: float = 0,
        coverage_start_age: int | None = None,
        coverage_end_age: int | None = None,
        premium_increase_pct: float | None = None,
        max_claims_per_year: int | None = None,
        *,
        benefit_pct: float | None = None,
        benefit_max_monthly: float | None = None,
        elimination_months: int = 3,
        benefit_end_age: float | None = None,
        premiums_pretax: bool = False,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """DisabilityInsurance

        The arguments every policy has are :class:`Insurance`'s.

        Args:
            benefit_pct: The share of pre-disability pay replaced (e.g. 60).
            benefit_max_monthly: The monthly benefit cap.
            elimination_months: Months from the disability before benefits start.
            benefit_end_age: Age benefits stop (``coverage_end_age``, else 65, when unset).
            premiums_pretax: True when the premiums were paid by the employer or pre-tax (benefits are then taxable
                income, IRC §104(a)(3), §105(a)); False (default): an individually paid policy, whose benefits are
                tax-free.
        """
        super().__init__(
            owner,
            InsuranceType.DISABILITY,
            company,
            premium_annual,
            coverage_amount,
            deductible,
            coverage_start_age,
            coverage_end_age,
            premium_increase_pct,
            max_claims_per_year,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.benefit_pct = benefit_pct
        self.benefit_max_monthly = benefit_max_monthly
        self.elimination_months = elimination_months
        self.benefit_end_age = benefit_end_age
        self.premiums_pretax = premiums_pretax
        #: The claim's ``(month index it pays from, monthly benefit)`` once disabled.
        self.disability_claim: tuple[int, float] | None = None
        self.stat_disability_benefits = 0.0

    def start_disability_claim(self, monthly_pay: float | None = None) -> float:
        """Open a disability claim now: the benefit (``benefit_pct`` of ``monthly_pay``, default the
        person's current base pay, up to ``benefit_max_monthly``) is paid monthly from the end of the
        elimination period. Returns the monthly benefit (0 for a policy without one, or not in force)."""
        if not self.benefit_pct or not self.is_coverage_active:
            return 0.0
        if monthly_pay is None:
            monthly_pay = sum(job.salary.base for job in self.person.jobs if not job.retired) / 12
        benefit = monthly_pay * self.benefit_pct / 100
        if self.benefit_max_monthly is not None:
            benefit = min(benefit, self.benefit_max_monthly)
        self.disability_claim = (month_index(self.model.year, self.model.month) + self.elimination_months, benefit)
        self.model.event_log.add(
            Event(
                f"{self.person.name} filed a disability claim with {self.company}: "
                f"{self.model.format_money(benefit)}/month after "
                f"{self.elimination_months} months"
            )
        )
        return benefit

    def _pay_disability_benefit(self) -> None:
        if self.disability_claim is None or self.person.is_deceased:
            return
        start, benefit = self.disability_claim
        end_age = self.benefit_end_age if self.benefit_end_age is not None else (self.coverage_end_age or 65)
        if month_index(self.model.year, self.model.month) < start or self.person.age_years_fractional >= end_age:
            return
        if self.premiums_pretax:
            self.person.income.add(IncomeType.ORDINARY, benefit, source="disability_benefits", origin=self)
        self.person.receive_cash(
            benefit,
            source=f"{self.company} (disability insurance)",
            kind=FlowKind.BENEFIT,
            cause="disability benefit",
            currency=self.currency,
        )
        self.stat_disability_benefits = snap_money(self.stat_disability_benefits + benefit)

    def pre_step(self):
        """Pay the year's premium in its first month (none once a claim is open), and receive an open claim's
        monthly benefit."""
        if self.disability_claim is None:
            super().pre_step()
        self._pay_disability_benefit()


class LongTermCareInsurance(Insurance):
    """A long-term care policy: ``coverage_amount`` is the yearly benefit while the person needs care."""

    def __init__(
        self,
        owner: Person,
        company: str,
        premium_annual: float,
        coverage_amount: float,
        deductible: float = 0,
        coverage_start_age: int | None = None,
        coverage_end_age: int | None = None,
        premium_increase_pct: float | None = None,
        max_claims_per_year: int | None = None,
        *,
        elimination_months: int = 3,
        benefit_growth_pct: float = 0.0,
        lifetime_benefit_max: float | None = None,
        waive_premium_in_claim: bool = True,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """LongTermCareInsurance

        The arguments every policy has are :class:`Insurance`'s.

        Args:
            elimination_months: Care months before benefits start, met once over every episode.
            benefit_growth_pct: An inflation rider: the annual benefit (``coverage_amount``) and the lifetime
                maximum grow by this percent a year, compounded from the policy's first year.
            lifetime_benefit_max: The policy's lifetime benefit pool (None: unlimited).
            waive_premium_in_claim: No premium is due for a year that starts while benefits are being paid
                (default True).
        """
        super().__init__(
            owner,
            InsuranceType.LONG_TERM_CARE,
            company,
            premium_annual,
            coverage_amount,
            deductible,
            coverage_start_age,
            coverage_end_age,
            premium_increase_pct,
            max_claims_per_year,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.elimination_months = elimination_months
        self.benefit_growth_pct = benefit_growth_pct
        self.lifetime_benefit_max = lifetime_benefit_max
        self.waive_premium_in_claim = waive_premium_in_claim

    @property
    def benefit_growth_factor(self) -> float:
        """The inflation rider's growth of the benefit since the policy's first year (1 without a rider)."""
        return (1 + self.benefit_growth_pct / 100) ** max(0, self.years_active)

    @property
    def claim_limit(self) -> float:
        """The most one claim can be for: the coverage amount, grown by any inflation rider."""
        return self.coverage_amount * self.benefit_growth_factor

    @property
    def lifetime_benefit_remaining(self) -> float:
        """What the lifetime maximum (grown by any inflation rider) has left (infinite when unlimited)."""
        if self.lifetime_benefit_max is None:
            return math.inf
        return max(0.0, self.lifetime_benefit_max * self.benefit_growth_factor - self.stat_claims_paid_out)

    @property
    def premium_waived(self) -> bool:
        """Whether no premium is due because the policy is paying benefits."""
        if not self.waive_premium_in_claim or self.lifetime_benefit_remaining <= 0:
            return False
        return any(care.receiving_benefits(self.elimination_months) for care in self.person.long_term_care)

    def pre_step(self):
        """Pay the year's premium in its first month, unless it is waived."""
        if self.model.is_year_start and self.is_coverage_active and self.premium_waived:
            self.model.event_log.add(
                Event(f"{self.person.name}'s {self.company} long-term-care premium is waived during the claim")
            )
        else:
            super().pre_step()


#: The types of insurance with a class of their own.
_OWN_CLASSES: dict[InsuranceType, type[Insurance]] = {
    InsuranceType.HEALTH: HealthInsurance,
    InsuranceType.DISABILITY: DisabilityInsurance,
    InsuranceType.LONG_TERM_CARE: LongTermCareInsurance,
}
