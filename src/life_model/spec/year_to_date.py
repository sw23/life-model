# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What happened in the first year before the run starts, for a household that starts part-way through a year
(``meta.start``): the ``year_to_date`` block of the people and of what they have.

A pay stub's year-to-date column, the interest a lender has charged so far, what has gone into an IRA: facts that somebody
who describes a household in July has, and that a household saved in July has too. With a block on anyone or anything, the
first year is a whole one (``LifeModel.year_in_progress``): its return covers all of it, its limits count what was
contributed, and what is done once a year in January is done. Without any, the first year is the months simulated.

Each model's fields are the figures its engine class counts over a year (``LifeModelAgent.year_so_far``, by the same names),
which :mod:`~life_model.spec.extract` writes and :mod:`~life_model.spec.builder` hands back (``resume_year``).
:data:`BLOCKS` says which spec models take which block.
"""

from typing import Annotated, Any, ClassVar, Literal

from pydantic import Field
from pydantic.fields import FieldInfo

from ..tax.income import IncomeType
from .schema import (
    MAX_MONTHS,
    Identifier,
    NonNegativeMoney,
    SpecModel,
    UpfrontInsuranceKind,
    YearMonth,
    spec_field,
)

__all__ = [
    "BLOCKS",
    "DEFAULT_SOURCES",
    "IncomeSoFar",
    "PersonYearToDate",
    "add_blocks",
    "blocks_of",
    "contributed_by_plan",
]

#: A month of the first year before the start (1-12).
Month = Annotated[int, Field(ge=1, le=12)]
#: An amount that can be negative (a loss, an adjustment).
Money = float


class YearToDate(SpecModel):
    """Base of the blocks: every figure is optional, and written only when set."""

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        cls._OMIT_WHEN_NONE = tuple(name for name, info in cls.model_fields.items() if not info.is_required())

    def figures(self) -> dict[str, Any]:
        """The figures given, by name, as the engine takes them."""
        return {name: value for name in type(self).model_fields if (value := getattr(self, name)) is not None}


class IncomeSoFar(YearToDate):
    """Income of one kind that one payer paid in the months of the year before the start, or in one of them. The pay of a job
    with a year_to_date of its own, and the profit of a business with one, need no entry."""

    type: Literal[tuple(kind.value for kind in IncomeType)] = spec_field(  # type: ignore[valid-type]
        description="The kind of income.", core="IncomeEntry.income_type"
    )
    month: Month | None = spec_field(
        None,
        description="The month it was paid in. Unset: it was paid evenly over the months of the year before the start. The month "
        "matters for somebody who moved this year, for the earnings test of a pension, and for an exchange rate.",
        unit="month",
        core="IncomeEntry.month",
    )
    amount: Money | None = spec_field(
        None,
        description="The taxable amount: for wages, box 1 of the W-2 (the pay less pre-tax deductions). Negative for a "
        "deduction from income.",
        unit="money",
        core="IncomeEntry.amount",
    )
    payroll_wages: Money | None = spec_field(
        None,
        description="For wages, the pay that payroll taxes are figured on (boxes 3 and 5 of a W-2, before the wage base).",
        unit="money",
        core="IncomeEntry.fica_wages",
    )
    received: Money | None = spec_field(
        None,
        description="What was received, when not all of it is taxable: a public pension benefit, which the return taxes in "
        "part, or a gift straight from an IRA.",
        unit="money",
        core="IncomeEntry.gross",
    )
    source: str | None = spec_field(
        None,
        description="What it was, for the line of the return it goes on: rmd, ira or 401k for a withdrawal, rsu_vest or espp for "
        "wages in stock, home_sale, annuity, disability_benefits, ... Unset: wages, schedule_c (a business's profit), "
        "bank_interest, pension or social_security, by type.",
        core="IncomeEntry.source",
    )
    item: Identifier | None = spec_field(
        None, description="The id of the job, account or policy that paid it.", core="IncomeEntry.origin"
    )
    currency: str | None = spec_field(
        None, description="Its currency (ISO 4217); default: the person's.", core="IncomeEntry.currency"
    )
    country: str | None = spec_field(
        None,
        description="The country it arises in (ISO 3166-1 alpha-2); default: that of item, else the person's.",
        core="IncomeEntry.source_country",
    )
    details: dict[str, float | str | bool | dict[str, float]] | None = spec_field(
        None,
        description="What a tax system reads of it besides, by name. Of wages: gross (the gross pay; default: payroll_wages), bonus "
        "(the bonus in it), deferral:401k (a pre-tax deferral), and the benefits left out of wages (section_125:premiums, "
        "section_125:hsa, section_125:health_fsa, section_125:dependent_care_fsa, section_132:commuter). Of a pension or a "
        "withdrawal: payment (periodic or lump_sum) and excluded (the part each country leaves untaxed, by its code). Of "
        "wages for work in another country: employer_country, posted and covered_by_agreement.",
        core="IncomeEntry.attributes",
    )


class JobYearToDate(YearToDate):
    """What a job has paid this year before the start: the year-to-date column of its last pay stub. The person's income of it
    follows, evenly over the months, unless their income has entries for the job. The taxes withheld are in the person's
    block, with those of jobs that have ended."""

    gross_pay: NonNegativeMoney | None = spec_field(
        None, description="Gross pay, bonuses included.", unit="money", core="Payroll.gross"
    )
    bonus: NonNegativeMoney | None = spec_field(
        None, description="The bonuses in gross_pay.", unit="money", core="Payroll.bonus"
    )
    items: dict[str, Money] | None = spec_field(
        None,
        description="What was taken out of the pay or added by the employer, by name: pretax, roth, after_tax and match (a "
        "401(k)'s deferrals, after-tax contributions and employer match), hsa and hsa_employer, premiums, health_fsa, fsa "
        "(dependent care) and commuter.",
        unit="money",
        core="Payroll.items",
    )
    plan_pay: NonNegativeMoney | None = spec_field(
        None,
        description="The pay that the retirement plan's percentages apply to (its December true-up reads it). Unset: gross_pay, "
        "less the bonuses when the plan leaves them out.",
        unit="money",
        core="Job.plan_pay_before_this_paycheck",
    )
    payroll_wages: NonNegativeMoney | None = spec_field(
        None,
        description="The pay that payroll taxes are figured on (Social Security and Medicare wages, before the wage base). "
        "Unset: gross_pay less the pre-tax benefits of items, with the job's stock vests among the person's income.",
        unit="money",
        core="EmployerPay.payroll_wages",
    )
    supplemental_wages: NonNegativeMoney | None = spec_field(
        None,
        description="Taxable wages paid as bonuses and stock vests, which have their own withholding. Unset: the bonus, with "
        "those vests.",
        unit="money",
        core="EmployerPay.supplemental",
    )


class BusinessYearToDate(YearToDate):
    """What a business has made this year before the start."""

    net_profit: Money | None = spec_field(
        None,
        description="Net profit: the receipts less the expenses, negative for a loss (Schedule C line 31, so far).",
        unit="money",
        core="Payroll.gross",
    )


class _Contributed(YearToDate):
    #: Whether all that is contributed is the owner's (an employer pays into some accounts too).
    BY_THE_OWNER: ClassVar[bool] = True

    contributed: NonNegativeMoney | None = spec_field(
        None,
        description="Contributed for this year so far, which its limit counts.",
        unit="money",
        core="TaxAdvantagedAccount.contributions_ytd",
    )


class ContributedYearToDate(_Contributed):
    """What has gone into an account this year before the start."""


class IraByMonth(YearToDate):
    """What an IRA with contributions earned and paid out in each month of the year before the start: a contribution over the
    year's limit is returned in December with what it earned since it went in."""

    earned: dict[Month, Money] | None = spec_field(None, description="Growth, interest and dividends.", unit="money")
    withdrawn: dict[Month, NonNegativeMoney] | None = spec_field(
        None, description="Withdrawals and conversions.", unit="money"
    )


class _ContributedToIra(YearToDate):
    BY_THE_OWNER: ClassVar[bool] = True

    contributed: NonNegativeMoney | dict[Month, NonNegativeMoney] | None = spec_field(
        None,
        description="Contributed for this year so far, which its limit counts: the total, or by month ({2: 3000, 5: 1000}), which "
        "matters for a contribution that is returned. A deductible one is deducted on the year's return.",
        unit="money",
        core="TaxAdvantagedAccount.contributions_ytd",
    )


class RothIraYearToDate(_ContributedToIra):
    """What has gone into a Roth IRA this year before the start."""

    by_month: IraByMonth | None = spec_field(
        None, description="Its months, for a contribution that is returned.", core="TaxAdvantagedAccount.moved_before"
    )


class HsaYearToDate(YearToDate):
    """What has gone into a health savings account this year before the start, the employer's money included."""

    contributed: NonNegativeMoney | dict[Annotated[int, Field(ge=0, le=12)], NonNegativeMoney] | None = spec_field(
        None,
        description="Contributed for this year so far, which its limit counts: the total, or by month with 0 for a yearly "
        "contribution of the employer ({0: 1000, 3: 250}): spouses who share a family limit divide it by them. What did not come "
        "out of the pay of the person's jobs is deducted on the year's return.",
        unit="money",
        core="HealthSavingsAccount.contributed_by",
    )


class _Minimum(YearToDate):
    opening_balance: NonNegativeMoney | None = spec_field(
        None,
        description="The balance at the start of the year (the statement of December 31), from which the required minimum "
        "distribution is figured. Unset: today's, with what was withdrawn this year and without what was contributed.",
        unit="money",
        core="YearlyMinimum.balance",
    )
    minimum_due: NonNegativeMoney | None = spec_field(
        None,
        description="The year's required minimum distribution, less what a gift straight from the account met. Unset: figured from "
        "opening_balance; 0 for none, as for somebody whose account came to them this year.",
        unit="money",
        core="YearlyMinimum.amount",
    )
    minimum_paid: NonNegativeMoney | None = spec_field(
        None,
        description="What has been paid of it. Unset: what the person's income has of withdrawals from the account. The rest is "
        "paid in the months left.",
        unit="money",
        core="YearlyMinimum.taken",
    )
    minimum_met_by_others: NonNegativeMoney | None = spec_field(
        None,
        description="Other withdrawals of the year from the account, which count toward the minimum too. Unset: those above it.",
        unit="money",
        core="YearlyMinimum.other",
    )
    minimum_paid_early: bool | None = spec_field(
        None,
        description="The rest of the minimum was paid at once, before a conversion.",
        core="YearlyMinimum.taken_early",
    )


class EmployerPlanYearToDate(_Minimum):
    """The year's required minimum distribution of a 401(k) so far."""


class IraYearToDate(_ContributedToIra, _Minimum):
    """The year of a traditional IRA before the start: its contributions, required minimum distribution and Form 8606."""

    basis_at_year_start: NonNegativeMoney | None = spec_field(
        None,
        description="The nondeductible basis at the start of the year (Form 8606 line 2); default: today's.",
        unit="money",
        core="Form8606Basis.at_year_start",
    )
    basis_recovered: NonNegativeMoney | None = spec_field(
        None,
        description="The part of the year's distributions and conversions that was basis (line 13).",
        unit="money",
        core="Form8606Basis.recovered",
    )
    by_month: IraByMonth | None = spec_field(
        None, description="Its months, for a contribution that is returned.", core="TaxAdvantagedAccount.moved_before"
    )


class WithdrawalSoFar(YearToDate):
    """A withdrawal from a registered account in the months of the year before the start."""

    month: Month = spec_field(description="Its month.", unit="month", core="Distribution.month")
    amount: NonNegativeMoney = spec_field(description="The amount.", unit="money", core="Distribution.amount")
    contributions: NonNegativeMoney | None = spec_field(
        None, description="The part that was contributions.", unit="money", core="Distribution.basis"
    )
    required: bool | None = spec_field(
        None, description="It was paid as the year's required minimum.", core="Distribution.required"
    )


class RegisteredYearToDate(_Contributed, _Minimum):
    """The year of a registered account before the start."""

    withdrawn: NonNegativeMoney | None = spec_field(
        None, description="Withdrawn so far.", unit="money", core="RegisteredAccount.withdrawals_ytd"
    )
    transferred: Money | None = spec_field(
        None,
        description="Moved in directly from other registered accounts so far, less what was moved out.",
        unit="money",
        core="RegisteredAccount.transferred_ytd",
    )
    withdrawals: list[WithdrawalSoFar] | None = spec_field(
        None,
        description="Each withdrawal, for a person whom another country taxes too: it can tax the account by its own rules.",
        core="RegisteredAccount.distributions",
    )
    room_contributed: NonNegativeMoney | None = spec_field(
        None,
        description="What counts of the year's contributions against opening_room, over all accounts that share the room and "
        "those of a spouse that the person paid into. On one of the accounts, as opening_room is. Unset: what the person's "
        "accounts of the room have contributed.",
        unit="money",
        core="RoomState.contributed",
    )
    room_withdrawn: NonNegativeMoney | None = spec_field(
        None,
        description="The year's withdrawals from those accounts, where the kind gives their room back the next year.",
        unit="money",
        core="RoomState.withdrawn",
    )
    room_excess: dict[Month, NonNegativeMoney] | None = spec_field(
        None,
        description="The highest amount above the room in each month that had one.",
        unit="money",
        core="RoomState.excess_by_month",
    )


class LoanYearToDate(YearToDate):
    """What has been paid on a debt this year before the start (the lender's Form 1098, so far)."""

    interest_paid: NonNegativeMoney | None = spec_field(
        None,
        description="Interest. Unset: a loan has been paid as its schedule goes, and its interest is figured back from today's "
        "balance; nothing for a card, a line of credit, or a student loan whose payment goes by the income.",
        unit="money",
        core="Debt.interest_paid_this_year",
    )
    insurance_paid: NonNegativeMoney | None = spec_field(
        None,
        description="Mortgage insurance paid by the month (Form 1098 box 5, so far).",
        unit="money",
        core="Debt.insurance_paid_this_year",
    )


class StudentLoanYearToDate(LoanYearToDate):
    """What has been paid on a student loan this year before the start (the lender's Form 1098-E, so far)."""

    deferred_interest: NonNegativeMoney | None = spec_field(
        None,
        description="Interest that a deferment has left unpaid this year: it is added to the balance at the year's end.",
        unit="money",
        core="StudentLoan.deferred_interest",
    )


class HomeLoanYearToDate(LoanYearToDate):
    """What has been paid this year before the start on a debt that a home secures, and the balances that its interest
    deduction goes by."""

    balances: dict[Month, NonNegativeMoney] | None = spec_field(
        None,
        description="The balance at the start of each month so far, before its payment (the deduction limit goes by the year's "
        "average). Unset: for a loan as its schedule goes, else none.",
        unit="money",
        core="HomeLien.month_starts",
    )
    home_debt: dict[Month, NonNegativeMoney] | None = spec_field(
        None,
        description="The part of each month's balance that bought, built or improved the home. Unset: as today's, "
        "and all of it for a loan that a sale repaid.",
        unit="money",
        core="HomeLien.home_debt",
    )


class EndedInsurance(YearToDate):
    """Mortgage insurance paid for at once (mortgage.upfront_insurance) that a refinance or a death ended this year: the months
    until then still count."""

    amount: NonNegativeMoney = spec_field(description="What was paid.", unit="money", core="UpfrontInsurance.amount")
    paid: YearMonth | None = spec_field(
        None, description="When (YYYY-MM); default: when the loan was made.", core="UpfrontInsurance.paid"
    )
    ended: YearMonth = spec_field(
        description="The first month it was for nobody any more (YYYY-MM).", core="UpfrontInsurance.ended"
    )
    kind: UpfrontInsuranceKind | None = spec_field(
        None, description="As mortgage.upfront_insurance_kind.", core="UpfrontInsurance.months"
    )
    term_months: Annotated[int, Field(ge=1, le=MAX_MONTHS)] | None = spec_field(
        None, description="The term of the loan it was paid for.", unit="months", core="UpfrontInsurance.term_months"
    )


class MortgageYearToDate(HomeLoanYearToDate):
    """What has been paid this year before the start on a mortgage, and the balances that its interest deduction goes by."""

    ended_insurance: list[EndedInsurance] | None = spec_field(
        None,
        description="Insurance paid for at once that ended this year, the last first.",
        core="Mortgage.upfront_insurance",
    )


class SoldHomeLoan(HomeLoanYearToDate):
    """A mortgage or a line of credit that the sale of its home repaid this year: what was paid on it until then, as the
    lender's Form 1098 has it."""

    taken_out: YearMonth | None = spec_field(
        None,
        description="The month (YYYY-MM) the debt was borrowed: an older one has the higher debt limit of its time.",
        core="Mortgage.borrowed",
    )
    grandfathered_debt: NonNegativeMoney | None = spec_field(
        None,
        description="The part of the balance under that limit when the loan replaced an older one (as "
        "mortgage.grandfathered_debt).",
        unit="money",
        core="PurchaseLien.grandfathered_debt",
    )
    upfront_insurance: NonNegativeMoney | None = spec_field(
        None,
        description="Mortgage insurance paid for at once when the loan was made (as mortgage.upfront_insurance).",
        unit="money",
        core="Mortgage.upfront_insurance",
    )
    upfront_insurance_kind: UpfrontInsuranceKind | None = spec_field(
        None, description="As mortgage.upfront_insurance_kind.", core="UpfrontInsurance.months"
    )
    term_months: Annotated[int, Field(ge=1, le=MAX_MONTHS)] | None = spec_field(
        None, description="The loan's term, for upfront_insurance.", unit="months", core="Mortgage.term_months"
    )
    ended_insurance: list[EndedInsurance] | None = spec_field(
        None,
        description="Insurance paid for at once that a refinance ended this year before the sale, the last first.",
        core="Mortgage.upfront_insurance",
    )


class HomeSoldSoFar(YearToDate):
    """A home sold in a month of the year before the start: its mortgage interest and property tax are on the year's return.
    The gain is an entry of the person's income (source home_sale) that names the home."""

    month: Month = spec_field(description="The month of the sale.", unit="month", core="Home.left_in")
    id: Identifier | None = spec_field(
        None, description="An id, for income and year_to_date.us.main_homes_sold to name it.", core="IncomeEntry.origin"
    )
    name: str | None = spec_field(None, description="A name for it.", core="Home.name")
    main: bool | None = spec_field(
        None,
        description="It was the main home until the sale, for somebody with other homes: the interest on that and on one other "
        "home is deductible.",
        core="Home.rank",
    )
    joint: bool | None = spec_field(
        None, description="It was both spouses' (as home.joint). Unset: yes, for a married person.", core="Home.joint"
    )
    bought: YearMonth | None = spec_field(
        None, description="The month (YYYY-MM) it was bought, for one bought this year.", core="Home.purchase_period"
    )
    property_tax_paid: NonNegativeMoney | None = spec_field(
        None,
        description="Property tax paid this year until the sale.",
        unit="money",
        core="Home.property_tax_paid_this_year",
    )
    mortgage: SoldHomeLoan | None = spec_field(None, description="Its mortgage.", core="Home.mortgage")
    lines: list[SoldHomeLoan] | None = spec_field(
        None,
        description="The lines of credit on it that the sale repaid. home_debt says how much was used for the home, unless all.",
        core="Person.home_equity_lines",
    )
    country: str | None = spec_field(
        None, description="Its country (ISO 3166-1 alpha-2); default: the person's.", core="Home.jurisdiction"
    )
    currency: str | None = spec_field(
        None, description="Its currency (ISO 4217); default: that of its country.", core="Home.currency"
    )


class PersonYearToDate(YearToDate):
    """The year so far of a person whose household starts part-way through it: their income, the taxes paid on it, and what
    counts toward the year's limits. Give an empty block ({}) for somebody who had none, so that the first year is a whole
    one all the same."""

    income: list[IncomeSoFar] | None = spec_field(
        None, description="The income of the months before the start.", core="Person.income"
    )
    homes_sold: list[HomeSoldSoFar] | None = spec_field(
        None, description="Homes sold in the months before the start.", core="Person.paid_on_sold_homes"
    )
    penalties: dict[str, NonNegativeMoney] | None = spec_field(
        None,
        description="Additional taxes incurred, by what for (early_withdrawal, hsa_non_medical).",
        unit="money",
        core="IncomeLedger.penalties_by_source",
    )
    other_amounts: dict[str, Money] | None = spec_field(
        None,
        description="Amounts that are not income but that the return reads, by name (dependent_care_benefits, iso_spread, "
        "untaxed_retirement_distributions, ...).",
        unit="money",
        core="IncomeLedger.memos",
    )


class HomeYearToDate(YearToDate):
    """What has been paid on a home this year before the start."""

    property_tax_paid: NonNegativeMoney | None = spec_field(
        None,
        description="Property tax. Unset: a twelfth of the year's for each month the home was the person's.",
        unit="money",
        core="Home.property_tax_paid_this_year",
    )


class PolicyYearToDate(YearToDate):
    """What has been paid for a policy this year before the start."""

    premium_paid: NonNegativeMoney | None = spec_field(
        None, description="The premium paid for the year.", unit="money", core="Insurance.premium_paid_year"
    )


class HealthPolicyYearToDate(PolicyYearToDate):
    """What has been paid for a health policy this year before the start, and its months of marketplace coverage."""

    covered_months: list[tuple[float, float, float]] | None = spec_field(
        None,
        description="Each month of marketplace coverage so far as Form 1095-A has it: the enrollment premium, the "
        "second-lowest-cost silver plan premium and the advance credit.",
        unit="money",
        core="HealthCoverage.ptc_months",
    )
    advance_monthly: NonNegativeMoney | None = spec_field(
        None,
        description="The advance credit a month estimated for the year (marketplace.advance_monthly: estimate).",
        unit="money/month",
        core="HealthCoverage.advance_estimate",
    )


class HealthcareYearToDate(YearToDate):
    """What a person has paid for their health this year before the start."""

    medical_costs: dict[str, NonNegativeMoney] | None = spec_field(
        None,
        description="Out-of-pocket medical costs, by currency (ISO 4217).",
        unit="money",
        core="MedicalCosts.costs_by_currency",
    )
    gross_medical_costs: NonNegativeMoney | None = spec_field(
        None,
        description="Medical costs before a health policy's cost sharing, which its deductible and out-of-pocket maximum "
        "count. Unset: medical_costs, without a policy.",
        unit="money",
        core="MedicalCosts.gross_costs_ytd",
    )
    costs_under_policy: NonNegativeMoney | None = spec_field(
        None,
        description="The person's share of them under a policy with cost sharing.",
        unit="money",
        core="MedicalCosts.oop_ytd",
    )
    final_medical_costs: dict[str, NonNegativeMoney] | None = spec_field(
        None,
        description="For somebody who died this year (relationships.final_returns): the medical costs of the end of life that "
        "their estate paid, by currency (ISO 4217).",
        unit="money",
        core="MedicalCosts.final_cost",
    )
    care_months: dict[Annotated[int, Field(ge=1, le=MAX_MONTHS)], NonNegativeMoney] | None = spec_field(
        None,
        description="What the person was charged for each long-term care month of the year, by its number over every episode "
        "(healthcare.care.months_so_far is the last one): claimed against an ltc policy in December.",
        unit="money",
        core="LongTermCare.year_so_far",
    )
    care_costs: dict[str, NonNegativeMoney] | None = spec_field(
        None,
        description="Long-term care costs, by currency (ISO 4217).",
        unit="money",
        core="LongTermCare.costs_by_currency",
    )
    care_paid_by_program: NonNegativeMoney | None = spec_field(
        None,
        description="What a means-tested program (Medicaid) paid for long-term care.",
        unit="money",
        core="LongTermCare.program_paid_this_year",
    )
    public_premiums: dict[str, NonNegativeMoney] | None = spec_field(
        None,
        description="Premiums for public coverage (Medicare), by currency (ISO 4217).",
        unit="money",
        core="PublicHealthCoverage.costs_by_currency",
    )


class ChildYearToDate(YearToDate):
    """What has been paid for a child this year before the start."""

    care_expenses: NonNegativeMoney | None = spec_field(
        None,
        description="Child care (the dependent care credit counts it).",
        unit="money",
        core="Child.care_expenses_this_year",
    )
    education_expenses: NonNegativeMoney | None = spec_field(
        None,
        description="College costs (the education credits count them).",
        unit="money",
        core="Child.education_expenses_this_year",
    )
    education_paid_by_529: NonNegativeMoney | None = spec_field(
        None,
        description="The part of education_expenses that tax-free 529 withdrawals paid.",
        unit="money",
        core="Child.education_paid_by_529",
    )


class DonationYearToDate(YearToDate):
    """What has been given this year before the start."""

    cash_given: NonNegativeMoney | None = spec_field(
        None, description="In cash.", unit="money", core="Donation.cash_given_this_year"
    )
    property_given: dict[str, NonNegativeMoney] | None = spec_field(
        None,
        description="In appreciated shares, at their value, by currency (ISO 4217).",
        unit="money",
        core="Donation.property_by_currency",
    )


class DonorAdvisedFundYearToDate(YearToDate):
    """What has gone into a donor-advised fund this year before the start."""

    contributed: NonNegativeMoney | None = spec_field(
        None,
        description="Contributed so far, in the person's currency: deductible as a gift this year.",
        unit="money",
        core="DonorAdvisedFund.contributions_by_currency",
    )


class PensionBenefitYearToDate(YearToDate):
    """The Social Security benefits of the year before the start, which its earnings test goes by."""

    benefits: dict[Month, NonNegativeMoney] | None = spec_field(
        None,
        description="The benefit of each month, before any withholding for earnings. Unset: what was received (an entry of type "
        "ss_benefit in the person's income), which is less in a month with withholding.",
        unit="money",
        core="SocialSecurity.monthly_benefit",
    )
    spousal_benefits: dict[Month, NonNegativeMoney] | None = spec_field(
        None,
        description="The part of them that was a spousal benefit.",
        unit="money",
        core="SocialSecurity.spousal_amount",
    )


class PlanYearToDate(YearToDate):
    """What a contribution plan has put in this year before the start."""

    contributed: NonNegativeMoney | None = spec_field(
        None,
        description="Contributed by this plan so far: a yearly amount goes on with what is left of it. Unset: what the account's "
        "year_to_date has contributed, for the only plan that pays into it from a bank account; else nothing.",
        unit="money",
        core="ContributionPlan.contributed_ytd",
    )


#: The ``source`` of income without one, by its type.
DEFAULT_SOURCES = {
    IncomeType.WAGES: "wages",
    IncomeType.SELF_EMPLOYMENT: "schedule_c",
    IncomeType.INTEREST: "bank_interest",
    IncomeType.PENSION: "pension",
    IncomeType.SS_BENEFIT: "social_security",
}

#: The block each spec model takes, by the model's name.
BLOCKS: dict[str, type[YearToDate]] = {
    "Person": PersonYearToDate,
    "Job": JobYearToDate,
    "SelfEmployment": BusinessYearToDate,
    "Job401k": EmployerPlanYearToDate,
    "TraditionalIRA": IraYearToDate,
    "RothIRA": RothIraYearToDate,
    "HealthSavingsAccount": HsaYearToDate,
    "Plan529": ContributedYearToDate,
    "RegisteredAccount": RegisteredYearToDate,
    "CarLoan": LoanYearToDate,
    "StudentLoan": StudentLoanYearToDate,
    "CreditCard": LoanYearToDate,
    "HomeEquityLine": HomeLoanYearToDate,
    "BridgeLine": HomeLoanYearToDate,
    "Mortgage": MortgageYearToDate,
    "Home": HomeYearToDate,
    "HealthInsurance": HealthPolicyYearToDate,
    "DisabilityInsurance": PolicyYearToDate,
    "LongTermCareInsurance": PolicyYearToDate,
    "GeneralInsurance": PolicyYearToDate,
    "Healthcare": HealthcareYearToDate,
    "Child": ChildYearToDate,
    "Donation": DonationYearToDate,
    "DonorAdvisedFund": DonorAdvisedFundYearToDate,
    "SocialSecurity": PensionBenefitYearToDate,
    "ContributionPlan": PlanYearToDate,
}


def contributed_by_plan(person: Any, plan: Any) -> float:
    """What the contribution ``plan`` of the spec ``person`` has put in this year: as given, or what its account has when no
    other plan pays into it."""
    if plan.year_to_date is not None and plan.year_to_date.contributed is not None:
        return plan.year_to_date.contributed
    others = [one for one in person.contribution_plans if one.account == plan.account and one is not plan]
    account = next((one for one in person.accounts if one.id == plan.account), None)
    block = getattr(account, "year_to_date", None)
    if others or plan.source != "bank" or not getattr(block, "BY_THE_OWNER", False):
        return 0.0
    return total_of(block.contributed)


def total_of(contributed: "float | dict[int, float] | None") -> float:
    """An account's contributions of the year, given as a total or by month."""
    return sum(contributed.values()) if isinstance(contributed, dict) else contributed or 0.0


def blocks_of(spec: Any) -> bool:
    """Whether anything in the household ``spec`` has a ``year_to_date`` block, so that its first year is under way."""

    def found(value: Any) -> bool:
        if isinstance(value, YearToDate):
            return True
        if isinstance(value, list):
            return any(found(item) for item in value)
        return isinstance(value, SpecModel) and any(found(getattr(value, name)) for name in type(value).model_fields)

    return any(found(person) for person in spec.people)


def add_blocks(models: dict[str, Any]) -> None:
    """Add the optional ``year_to_date`` field to each model of :data:`BLOCKS`, looked up in ``models`` (the schema module's
    names). It is written only when set."""
    for name, block in BLOCKS.items():
        model = models[name]
        what = block.__doc__.split("\n\n")[0].replace("\n    ", " ")
        info = spec_field(
            None, description=f"For a start part-way through a year (meta.start): {what[0].lower()}{what[1:]}"
        )
        model.__pydantic_fields__["year_to_date"] = FieldInfo.from_annotated_attribute(block | None, info)
        model._OMIT_WHEN_NONE = (*model._OMIT_WHEN_NONE, "year_to_date")
        model.model_rebuild(force=True, raise_errors=False)  # (one that waits for the fragments is built with them)
