# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import html
from enum import Enum
from typing import cast

from ..deprecated_names import deprecated_arguments
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import Event, LifeModel, LifeModelAgent
from ..people.person import Person
from ..situs import assign_situs
from .coverage import InsuranceCoverage, InsuranceType, coverage_for

__all__ = ["ClaimStatus", "Insurance", "InsuranceClaim", "InsuranceType"]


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

    What the policy insures, and the terms only that type of policy has, is its :attr:`coverage`
    (:mod:`life_model.insurance.coverage`)."""

    #: The category of the owner's spending a premium is charged under.
    _PREMIUM = "insurance_premium"

    @deprecated_arguments({"insurance_type": "coverage"})
    def __init__(
        self,
        owner: Person,
        coverage: InsuranceCoverage | InsuranceType,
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
            coverage: What the policy insures: a :class:`~life_model.insurance.coverage.HealthCoverage`,
                :class:`~life_model.insurance.coverage.DisabilityCoverage` or
                :class:`~life_model.insurance.coverage.LongTermCareCoverage` with its terms, or an
                :class:`InsuranceType` (a type with terms of its own then has their defaults).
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
        if isinstance(coverage, InsuranceType):
            coverage = coverage_for(coverage)
        coverage.attach(self)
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
        #: What the policy insures, with the terms only that type has.
        self.coverage = coverage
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
        #: The year the last annual premium was charged in, and the premium (a monthly one is not recorded here).
        self.premium_paid_year: tuple[int | None, float] = (None, 0.0)
        # The last premium charged, as ``(period, amount)``.
        self._month_charge: tuple[int | None, float] = (None, 0.0)
        #: The year the policy began: its premium rises after the first whole one.
        self.policy_start_year = self.model.year
        #: The year the coverage amount and the coverage's own amounts were stated in.
        self.terms_year = self.model.year
        self.claims_history: list[InsuranceClaim] = []
        self.claims_this_year = 0

        # Statistics tracking
        self.stat_premiums_paid = 0.0
        self.stat_claims_filed = 0
        self.stat_claims_paid_out = 0.0
        self.stat_deductibles_paid = 0.0

        # Register with model
        self.model.registries.general_insurance_policies.register(person, self)

    def year_so_far(self) -> dict:
        """The premium paid for the year, and what its coverage counts over it."""
        year, premium = self.premium_paid_year
        paid = {"premium_paid": premium} if year == self.model.year and premium else {}
        return {**paid, **self.coverage.year_so_far()}

    def resume_year(self, figures) -> None:
        if figures.get("premium_paid"):
            self.premium_paid_year = (self.model.year, figures["premium_paid"])
        self.coverage.resume_year(figures)

    @property
    def insurance_type(self) -> InsuranceType:
        """What the policy insures (its coverage's type)."""
        return self.coverage.insurance_type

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

        self.charge(self.annual_premium)
        self.premium_paid_year = (self.model.year, self.annual_premium)
        return True

    def charge(self, amount: float) -> None:
        """Add ``amount`` of premium to this month's bills of the owner."""
        self.person.spending.add_expense(amount, category=self._PREMIUM, currency=self.currency)
        self.stat_premiums_paid += amount
        self._month_charge = (self.model.period, amount)

    def settle_owner_death(self, heir: Person | None, *, is_spouse: bool = False) -> None:
        """Pass the policy to ``heir`` at the owner's death, or end it, as its coverage has it
        (:meth:`~life_model.insurance.coverage.InsuranceCoverage.passes_to`); without an heir it ends.

        A policy that passes is in force for the heir at once. A premium charged this month is not paid by the decedent,
        whose bills of the month of the death are not: the heir pays it with a policy that passes, and nobody that of
        one that ends. The rest of a premium paid for the year is not refunded. A policy that ended stays registered to
        the decedent, so the return of the year finds what they paid.
        """
        owner = self.person
        period, amount = self._month_charge
        shared = heir is not None and heir.spending is owner.spending  # one budget for two, which the heir still pays
        unpaid = period == self.model.period and owner.spending.owes(self._PREMIUM) and not shared
        if heir is not None and self.coverage.passes_to(heir, is_spouse=is_spouse):
            if owner.age >= self.coverage_start_age:
                self.coverage_start_age = min(self.coverage_start_age, heir.age)
            registry = self.model.registries.general_insurance_policies
            registry.unregister(owner, self)
            registry.register(heir, self)
            self.person = heir
            if unpaid:
                heir.spending.add_expense(amount, category=self._PREMIUM, currency=self.currency)
            return
        if unpaid:
            self.stat_premiums_paid -= amount
            self.premium_paid_year = (None, 0.0)
            self.coverage.drop_unpaid_month()
        if self.is_active:
            self.is_active = False
            self.model.event_log.add(
                Event(f"{owner.name}'s {self.insurance_type.value} insurance with {self.company} ended at the death")
            )
        self.remove()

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
        limit = self.coverage.claim_limit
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
        """The month's premium and benefits, as the coverage has them: by default the annual premium in the first month
        of each year (January, or the start month)."""
        self.coverage.charge_premium()
        self.coverage.pay_benefits()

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
