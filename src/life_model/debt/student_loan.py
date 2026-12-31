# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import html
import math
from collections.abc import Mapping
from dataclasses import dataclass, fields
from enum import Enum
from typing import ClassVar

from ..base_classes import Loan
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import Event
from ..people.person import Person
from ..tax.income import IncomeType
from ..tax_system import ReturnHousehold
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


#: Loans that are not federal, or not known to be: they cannot be on the Repayment Assistance Plan and are not part of
#: the debt that spouses share its payment by.
_NOT_FEDERAL = (StudentLoanType.PRIVATE, StudentLoanType.UNKNOWN)


@dataclass(frozen=True)
class _BillPart:
    """One loan's part of its borrower's payment for a month."""

    month: tuple[int, int | None]
    #: What the borrower pays, and the government's principal match.
    interest: float
    principal: float
    match: float


class RepaymentAssistance(Amortizing):
    """The income-driven Repayment Assistance Plan: a payment that follows the borrower's income in place of the
    standard schedule's (which the loan keeps), and forgiveness once the horizon is reached.

    There is one payment a month for all of a borrower's loans on the plan (20 U.S.C. 1087e(q)(1)(A)). It is worked out
    for all of them together when the month's first one is paid, and each loan then pays its part.

    Extra principal is paid with it. The borrower is taken to have opted out of advancing the due date (34 CFR
    685.209(o)(3)), so that every month keeps a payment due, with its waived interest and principal match."""

    #: The borrower's payment for this year, for all their loans on the plan (figured with the year's first payment, from
    #: the last return or an estimate of the year's income), and whose it is.
    _year_payment: float | None = None
    _year_borrower: Person | None = None
    #: This loan's part of the month's payment, until it is paid.
    _part: _BillPart | None = None

    @classmethod
    def replacing(cls, schedule: Amortizing) -> "RepaymentAssistance":
        """The plan for a loan on the standard ``schedule``."""
        return cls(**{field.name: getattr(schedule, field.name) for field in fields(Amortizing)})

    def start_year(self) -> None:
        self._year_payment = None

    def pay_month(self) -> float:
        """The loan's part of the borrower's payment for the month, then forgiveness once the horizon is reached.

        The month counts toward forgiveness for every loan the payment is for, even one that none of it reaches.
        Returns the cash the borrower paid.
        """
        loan: StudentLoan = self.debt
        if loan.principal <= 0:
            return 0.0
        cfg = loan._rap_config()
        month = (loan.model.year, loan.model.month)
        part, self._part = self._part, None
        if part is None or part.month != month:
            part = self._divide_payment(month)
        reduction = min(loan.principal, part.principal + part.match)
        loan.principal -= reduction
        loan.stat_principal_payment_history.append(part.principal)
        loan.stat_interest_payment_history.append(part.interest)
        loan._record_month(reduction, part.interest)
        loan.qualifying_payments += 1
        if loan.principal > 0 and loan.qualifying_payments >= 12 * cfg.forgiveness_years:
            loan.forgive(taxable=cfg.forgiveness_taxable)
        return part.interest + part.principal

    def _divide_payment(self, month: tuple[int, int | None]) -> _BillPart:
        """Divide the borrower's payment for ``month`` between their loans in repayment on the plan: leave each of the
        others its part, and return this loan's.

        The payment covers the interest due on every loan before the principal of any (20 U.S.C. 1087e(q)(1)(B)).
        Interest it does not cover is waived (never capitalized), and the principal match tops up a month in which their
        total principal fell by less than the match amount (government money, not the borrower's). The law does not say
        how each of these is divided between the loans: here interest is by the interest due on each, principal and the
        match by balance, so loans at one rate are repaid as one loan of their total would be.

        The loans' extra principal is part of the payment: it too goes to the interest due first, also interest that
        would be waived (34 CFR 685.211(a)), and what reaches principal takes the place of the match."""
        loan: StudentLoan = self.debt
        others = [
            plan
            for plan in loan._plans(loan.person)
            if plan is not self and plan.payment_due and plan.debt.principal > 0 and not plan.debt.in_deferment
        ]
        plans = [self, *others]
        yearly = self._year_payment
        if yearly is None or any(
            plan._year_payment is None or plan._year_borrower is not loan.person for plan in plans
        ):
            yearly = self._figure_year()
        interest = [plan.debt.principal * plan.debt.monthly_interest_rate for plan in plans]
        owed, due = math.fsum(plan.debt.principal for plan in plans), math.fsum(interest)
        extra = math.fsum(plan.extra_principal_monthly for plan in plans)
        payment = min(yearly / 12 + extra, owed + due)
        to_interest = min(payment, due)
        to_principal = payment - to_interest
        match = max(0.0, min(loan._rap_config().principal_match_monthly, payment) - to_principal)
        paid_off = payment == owed + due
        parts = []
        for plan, its_interest in zip(plans, interest, strict=True):
            balance = plan.debt.principal
            parts.append(
                _BillPart(
                    month,
                    interest=to_interest * (its_interest / due) if due else 0.0,
                    principal=balance if paid_off else to_principal * (balance / owed),
                    match=match * (balance / owed),
                )
            )
        for plan, part in zip(others, parts[1:], strict=True):
            plan._part = part
        return parts[0]

    def _figure_year(self) -> float:
        """Figure the year's payment of the borrower (returned), and of a spouse on the same return: the spouses' shares
        of their debt are then of the same balances, whoever pays first."""
        loan: StudentLoan = self.debt
        household = loan._return_household()
        for filer in household.filers:
            plans = loan._plans(filer)
            if filer is not loan.person and plans and plans[0].debt._return_household() == household:
                _set_year(plans, filer, plans[0].debt.rap_annual_payment())
        payment = loan.rap_annual_payment()
        _set_year(loan._plans(loan.person), loan.person, payment)
        return payment


def _set_year(plans: list[RepaymentAssistance], borrower: Person, payment: float) -> None:
    """Record ``borrower``'s ``payment`` for the year on each of their loans' ``plans``."""
    for plan in plans:
        plan._year_payment, plan._year_borrower = payment, borrower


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
                Plan (federal loans only), whose payment follows the borrower's AGI. The plan has one payment
                for all of a borrower's loans on it, divided between them, with any extra principal
                (:class:`RepaymentAssistance`).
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
        #: Whoever took the loan out. Somebody who inherits it pays it, but it is not a loan of theirs.
        self.borrower = owner
        self.loan_type = loan_type
        self.school_name = school_name
        self.deferment_until = deferment_until
        if deferment_until is not None:
            in_deferment = deferment_until >= self.model.year
        self.in_deferment = in_deferment
        if repayment_plan is StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN and loan_type in _NOT_FEDERAL:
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

    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {**Loan.YEAR_FIGURES, "deferred_interest": "deferred_interest"}

    @property
    def repayment_plan(self) -> StudentLoanRepaymentPlan:
        """How the loan is repaid."""
        if isinstance(self.repayment, RepaymentAssistance):
            return StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN
        return StudentLoanRepaymentPlan.STANDARD

    @property
    def owed(self) -> float:
        return self.principal + self.deferred_interest

    def service_year(self) -> float:
        """Service the loan for one year (twelve monthly payments, then the year-end
        capitalization of deferred interest). For direct callers; the engine services it monthly."""
        self.on_year_start()
        paid = sum(self._service_due_month() for _ in range(12))
        self.on_year_end()
        return paid

    def _service_due_month(self) -> float:
        """Make this month's payment, unless the loan is in deferment.

        In deferment no borrower payment is made (no interest is *paid*); unsubsidized interest
        accrues (simple, on the principal) and capitalizes at year end, and the government pays a
        ``FEDERAL_SUBSIDIZED`` loan's interest.
        """
        if self.in_deferment:
            if self.loan_type is not StudentLoanType.FEDERAL_SUBSIDIZED:
                self.deferred_interest += self.get_interest_amount("month")
            return 0.0
        return super()._service_due_month()

    def scheduled_payment(self) -> float | None:
        """None for a loan in deferment, or whose payment goes by the borrower's income."""
        by_income = self.repayment_plan is not StudentLoanRepaymentPlan.STANDARD
        return None if self.in_deferment or by_income else super().scheduled_payment()

    def on_year_end(self):
        if self.deferred_interest:
            # Unsubsidized interest accrued during deferment capitalizes onto the principal.
            self.principal += self.deferred_interest
            capitalized = f"interest capitalized: {self.school_name}"
            self.model.ledger.post(
                self.deferred_interest,
                FlowKind.DEBT_SERVICE,
                from_account=self,
                sink=capitalized,
                cause=capitalized,
                agent=self.person,
            )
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

    def discharge_at_death(self) -> None:
        """The borrower has died: a federal loan is discharged, with its unpaid interest (20 U.S.C. 1087(a)(1), 34 CFR
        685.212(a)); no income to anyone (IRC §108(f)(5)). A private loan, or one not known to be federal, stays a debt of
        the estate."""
        if self.loan_type in _NOT_FEDERAL or self.principal <= 0:
            return
        discharged = self.principal
        self.model.ledger.post(
            discharged,
            FlowKind.FORFEIT,
            to_account=self,
            source="lender / loan program relief",
            cause=f"{self.person.name}'s federal student loan discharged at death",
            agent=self.person,
        )
        self.principal = self.deferred_interest = 0.0
        self.model.event_log.add(
            Event(
                f"{self.person.name}'s federal student loan discharged at death: {self.model.format_money(discharged)}"
            )
        )

    def _rap_config(self):
        return self.model.config.debt.student_loan.repayment_assistance_plan

    def _loans_in_country(self, borrower: Person) -> "list[StudentLoan]":
        """``borrower``'s student loans of this loan's country."""
        return [loan for loan in borrower.student_loans if loan.jurisdiction.country == self.jurisdiction.country]

    def _plans(self, borrower: Person) -> list[RepaymentAssistance]:
        """The Repayment Assistance Plan of each of ``borrower``'s loans that one payment is for: those on it in this
        loan's country and currency."""
        return [
            loan.repayment
            for loan in self._loans_in_country(borrower)
            if isinstance(loan.repayment, RepaymentAssistance) and loan.currency == self.currency
        ]

    def _eligible_debt(self, borrower: Person) -> float:
        """What ``borrower`` owes on federal loans, in this loan's currency. A loan counts whatever plan it is on (34 CFR
        685.209(b)(5)); a PLUS loan counts as a graduate student's (a parent's would not, nor be allowed on the plan)."""
        return math.fsum(
            self.model.fx.convert(loan.owed, loan.currency, self.currency)
            for loan in self._loans_in_country(borrower)
            if loan.loan_type not in _NOT_FEDERAL
        )

    def _country_tax_system(self):
        from ..countries import get_country

        return get_country(self.jurisdiction.country).tax_system

    def _borrower_agi(self) -> float:
        """The borrower's income the plan measures, in the loan's currency: the adjusted income
        (``TaxSystem.adjusted_income``, in the system's currency, converted at this month's rate when the loan's
        differs) the loan's country's tax system reports, from the most recent filed return, else its estimate for a
        full year from this year's so far."""
        system = self._country_tax_system()
        income = None if system is None else system.adjusted_income(self.person, self.model.year)
        if income is None:
            raise ValueError(
                f"{self.person.name}'s Repayment Assistance Plan needs the adjusted income of "
                f"{self.jurisdiction.country}'s tax system, which reports none"
            )
        return self.model.fx.convert(income, system.currency, self.currency)

    def _return_household(self) -> ReturnHousehold:
        """Who is on the return that income is from, and their dependents (``TaxSystem.return_household``)."""
        system = self._country_tax_system()
        if system is None:
            return ReturnHousehold((self.person,))
        return system.return_household(self.person, self.model.year)

    def rap_annual_payment(self, agi: float | None = None) -> float:
        """The borrower's required yearly payment under the Repayment Assistance Plan, for all their loans on it.

        Each dependent on the borrower's return takes the plan's credit off. When the return is a couple's, so are the
        income and the dependents, and the borrower's payment is their share of it by what each spouse owes on federal
        loans (34 CFR 685.209(g)(3)(i))."""
        cfg = self._rap_config()
        agi = self._borrower_agi() if agi is None else agi
        if agi <= cfg.income_step:
            base = cfg.minimum_annual
        else:
            # Each step is "more than" its threshold. To the cent, so that rounding error in a sum is not above one.
            steps = math.ceil(round(agi, 2) / cfg.income_step) - 1
            rate = min(steps * cfg.rate_step_percent, cfg.max_rate_percent)
            base = agi * rate / 100
        household = self._return_household()
        payment = base - 12 * cfg.dependent_credit_monthly * household.dependents
        couple = math.fsum(self._eligible_debt(filer) for filer in household.filers)
        share = self._eligible_debt(self.person) / couple if couple > 0 else 1.0
        return max(payment * share, 12 * cfg.minimum_monthly)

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
