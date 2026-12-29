# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import html
import math
from dataclasses import fields
from enum import Enum

from ..base_classes import Loan
from ..jurisdiction import Jurisdiction
from ..model import Event
from ..people.person import Person
from ..tax.income import IncomeType
from .repayment import Amortizing
from .terms import amortizing_payment


class StudentLoanType(Enum):
    """Enum for student loan types"""

    FEDERAL_SUBSIDIZED = "Federal Subsidized"
    FEDERAL_UNSUBSIDIZED = "Federal Unsubsidized"
    PRIVATE = "Private"
    PLUS = "PLUS"
    #: The statement does not say whether the loan is federal or private. Repaid like any loan on the
    #: standard plan; interest accrues and capitalizes during deferment (no subsidy); not eligible for the
    #: Repayment Assistance Plan (federal only). The interest deduction applies as to any qualified loan.
    UNKNOWN = "Unknown"


class StudentLoanRepaymentPlan(Enum):
    """How a student loan is repaid."""

    STANDARD = "Standard"  # Fixed amortizing payment over the loan term.
    # Income-driven Repayment Assistance Plan (federal loans only); see RepaymentAssistancePlanConfig.
    REPAYMENT_ASSISTANCE_PLAN = "Repayment Assistance Plan"


class RepaymentAssistance(Amortizing):
    """The income-driven Repayment Assistance Plan: a payment that follows the borrower's income in place of the
    standard schedule's (which the loan keeps), and forgiveness once the horizon is reached."""

    #: This year's payment (figured with its first month, from the last return or an estimate of the year's income).
    _year_payment: float | None = None

    @classmethod
    def replacing(cls, schedule: Amortizing) -> "RepaymentAssistance":
        """The plan for a loan on the standard ``schedule``."""
        return cls(**{field.name: getattr(schedule, field.name) for field in fields(Amortizing)})

    def start_year(self) -> None:
        self._year_payment = None

    def pay_month(self) -> float:
        """One income-driven monthly payment, then forgiveness once the horizon is reached.

        Interest the payment doesn't cover is waived (never capitalized); the principal match tops
        up a month in which principal fell by less than the match amount (government money, not the
        borrower's). Returns the cash the borrower paid.
        """
        loan: StudentLoan = self.debt
        if loan.principal <= 0:
            return 0.0
        cfg = loan._rap_config()
        if self._year_payment is None:
            self._year_payment = loan.rap_annual_payment()
        interest = loan.principal * loan.monthly_interest_rate
        payment = min(self._year_payment / 12, loan.principal + interest)
        to_interest = min(payment, interest)
        to_principal = payment - to_interest
        match = max(0.0, min(cfg.principal_match_monthly, payment) - to_principal)
        reduction = min(loan.principal, to_principal + match)
        loan.principal -= reduction
        loan.stat_principal_payment_history.append(to_principal)
        loan.stat_interest_payment_history.append(to_interest)
        loan._record_month(reduction, to_interest)
        loan.qualifying_payments += 1
        if loan.principal > 0 and loan.qualifying_payments >= 12 * cfg.forgiveness_years:
            loan.forgive(taxable=cfg.forgiveness_taxable)
        return payment


class StudentLoan(Loan):
    def __init__(
        self,
        owner: Person,
        *,
        loan_type: StudentLoanType,
        original_amount: float | None = None,
        rate_pct: float | None = None,
        term_years: float | None = None,
        school_name: str = "School",
        current_balance: float | None = None,
        payment_monthly: float | None = None,
        in_deferment: bool = False,
        repayment_plan: StudentLoanRepaymentPlan = StudentLoanRepaymentPlan.STANDARD,
        term_months: int | None = None,
        origination=None,
        payments_made: int | None = None,
        remaining_months: int | None = None,
        extra_principal_monthly: float = 0.0,
        schedule: str = "contract",
        deferment_until: int | None = None,
        qualifying_payments: int = 0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Models a student loan for a person

        Args:
            owner: The person to which this loan belongs
            loan_type: Type of student loan (``UNKNOWN`` when the statement does not say: no deferment
                subsidy and no Repayment Assistance Plan)
            original_amount: Original amount of the loan
            rate_pct: Annual interest rate percentage
            term_years: Length of loan in years, or ``term_months``
            school_name: Name of the educational institution
            current_balance: Current principal balance (defaults to the schedule's)
            payment_monthly: Monthly payment amount (calculated if not provided)
            in_deferment: Whether the loan is currently in deferment (no scheduled payments).
                For ``FEDERAL_SUBSIDIZED`` loans the government pays the interest during deferment
                (the balance does not grow); for other types interest accrues and capitalizes.
            repayment_plan: ``STANDARD`` amortization, or the income-driven Repayment Assistance
                Plan (federal loans only), whose payment follows the borrower's AGI.
            term_months, origination, payments_made, remaining_months, extra_principal_monthly, schedule: The
                loan from its statement, as for every :class:`~life_model.base_classes.Loan`.
            deferment_until: Last year of deferment (inclusive): the loan is in deferment through that
                December and repays from the January after. Implies ``in_deferment``.
            qualifying_payments: Forgiveness-qualifying payments already made under an income-driven
                plan (counts toward the RAP forgiveness horizon).

        Every argument after the owner is keyword-only.

        Raises:
            ValueError: If a private loan is put on the Repayment Assistance Plan.
        """
        super().__init__(
            owner,
            original_amount=original_amount,
            rate_pct=rate_pct,
            term_years=term_years,
            current_balance=current_balance,
            payment_monthly=payment_monthly,
            term_months=term_months,
            origination=origination,
            payments_made=payments_made,
            remaining_months=remaining_months,
            extra_principal_monthly=extra_principal_monthly,
            schedule=schedule,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.loan_type = loan_type
        self.school_name = school_name
        self.deferment_until = deferment_until
        if deferment_until is not None:
            in_deferment = deferment_until >= self.model.year
        self.in_deferment = in_deferment
        if repayment_plan is StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN and loan_type in (
            StudentLoanType.PRIVATE,
            StudentLoanType.UNKNOWN,
        ):
            raise ValueError(
                "Only federal student loans are eligible for the Repayment Assistance Plan (an UNKNOWN loan type "
                "is not known to be federal)"
            )
        if repayment_plan is StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN:
            self.repayment = RepaymentAssistance.replacing(self.repayment).attach(self)
        # Monthly payments made under an income-driven plan (counts toward forgiveness).
        if qualifying_payments < 0:
            raise ValueError("qualifying_payments must not be negative")
        self.qualifying_payments = int(qualifying_payments)
        self.forgiven_amount = 0.0
        # Unsubsidized interest accrued during deferment this year (capitalized at year end).
        self.deferred_interest = 0.0
        self.model.registries.student_loans.register(owner, self)

    @property
    def repayment_plan(self) -> StudentLoanRepaymentPlan:
        """How the loan is repaid."""
        if isinstance(self.repayment, RepaymentAssistance):
            return StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN
        return StudentLoanRepaymentPlan.STANDARD

    def service_year(self) -> float:
        """Service the loan for one year (twelve :meth:`service_month` payments, then the year-end
        capitalization of deferred interest). For direct callers; the engine services it monthly."""
        self.on_year_start()
        paid = sum(self.service_month() for _ in range(12))
        self.on_year_end()
        return paid

    def service_month(self) -> float:
        """Make this month's payment, unless the loan is in deferment.

        In deferment no borrower payment is made (no interest is *paid*); unsubsidized interest
        accrues (simple, on the principal) and capitalizes at year end, and the government pays a
        ``FEDERAL_SUBSIDIZED`` loan's interest.
        """
        if self.in_deferment:
            if self.loan_type is not StudentLoanType.FEDERAL_SUBSIDIZED:
                self.deferred_interest += self.get_interest_amount("month")
            return 0.0
        return super().service_month()

    def on_year_end(self):
        if self.deferred_interest:
            # Unsubsidized interest accrued during deferment capitalizes onto the principal.
            self.principal += self.deferred_interest
            self.deferred_interest = 0.0
        if self.in_deferment and self.deferment_until is not None and self.model.year >= self.deferment_until:
            # Deferment ends: repayment starts in January, the payment re-amortizing the (capitalized)
            # balance over the months left.
            self.in_deferment = False
            self.monthly_payment = self.get_monthly_payment_for_remaining()
        super().on_year_end()

    def get_monthly_payment_for_remaining(self) -> float:
        """The level payment that retires today's balance over the remaining term (at least a month)."""
        return amortizing_payment(self.principal, self.yearly_interest_rate, max(1, self.remaining_months))

    def forgive(self, *, taxable: bool) -> None:
        """Forgive the rest of the balance under the plan (income when it is ``taxable``)."""
        self.forgiven_amount = self.principal
        self.principal = 0.0
        if taxable:
            self.person.income.add(IncomeType.ORDINARY, self.forgiven_amount, source="debt_forgiveness", origin=self)
        self.model.event_log.add(
            Event(
                f"{self.person.name}'s student loan forgiven: "
                f"{self.model.format_money(self.forgiven_amount)} after RAP payments"
            )
        )

    def _rap_config(self):
        return self.model.config.debt.student_loan.repayment_assistance_plan

    def _borrower_agi(self) -> float:
        """The borrower's income the plan measures, in the loan's currency: the adjusted income
        (``TaxSystem.adjusted_income``, in the system's currency, converted at this month's rate when the loan's
        differs) the loan's country's tax system reports, from the most recent filed return, else its estimate for a
        full year from this year's so far."""
        from ..countries import get_country

        system = get_country(self.jurisdiction.country).tax_system
        income = None if system is None else system.adjusted_income(self.person, self.model.year)
        if income is None:
            raise ValueError(
                f"{self.person.name}'s Repayment Assistance Plan needs the adjusted income of "
                f"{self.jurisdiction.country}'s tax system, which reports none"
            )
        return self.model.fx.convert(income, system.currency, self.currency)

    def rap_annual_payment(self, agi: float | None = None) -> float:
        """Required yearly payment under the Repayment Assistance Plan."""
        cfg = self._rap_config()
        agi = self._borrower_agi() if agi is None else agi
        if agi <= cfg.income_step:
            base = cfg.minimum_annual
        else:
            # Each step is "more than" its threshold. To the cent, so that rounding error in a sum is not above one.
            steps = math.ceil(round(agi, 2) / cfg.income_step) - 1
            rate = min(steps * cfg.rate_step_percent, cfg.max_rate_percent)
            base = agi * rate / 100
        adult_age = self.model.config.dependents.adult_age
        dependents = sum(1 for child in self.person.children if 0 <= child.age < adult_age)
        return max(base - 12 * cfg.dependent_credit_monthly * dependents, 12 * cfg.minimum_monthly)

    def get_monthly_payment(self) -> float:
        """Calculate monthly payment using standard loan formula"""
        return self.calculate_monthly_payment()

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Loan Type: {self.loan_type.value}</li>"
        desc += f"<li>School: {html.escape(self.school_name)}</li>"
        desc += f"<li>Loan Amount: ${self.loan_amount:,.2f}</li>"
        desc += f"<li>Principal Balance: ${self.principal:,.2f}</li>"
        desc += f"<li>Monthly Payment: ${self.monthly_payment:,.2f}</li>"
        desc += f"<li>Interest Rate: {self.yearly_interest_rate}%</li>"
        desc += "</ul>"
        return desc
