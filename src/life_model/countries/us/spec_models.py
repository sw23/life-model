# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. blocks of the household spec: what a person's year under way has of the U.S. taxes (``people[].year_to_date.us``),
and the earnings test of a widow(er)'s benefit (``relationships.widowed[].us``).

The models derive from the spec schema's classes, and the schema assembles every pack's fragment while it is first
imported, so they are built the first time the fragment is asked for, never at this module's import.
"""

from functools import cache
from typing import Annotated, Any

from pydantic import Field

__all__ = ["widowed_block", "year_to_date_block"]


@cache
def year_to_date_block() -> Any:
    """The U.S. block of a person's year under way (``people[].year_to_date.us``)."""
    from ...spec import schema as s
    from ...spec.year_to_date import YearToDate

    class WithheldByEmployer(YearToDate):
        """The U.S. taxes an employer has withheld this year (the year-to-date column of its last pay stub)."""

        employer: str = s.spec_field(description="The employer (jobs[].company); also one whose job has ended.")
        federal: s.NonNegativeMoney | None = s.spec_field(None, description="Federal income tax.", unit="money")
        federal_on_regular: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The part of federal on regular wages, for an employer that has withheld on bonuses or stock vests alone "
            "(0): the flat rate on those is for one that withholds from regular wages too. Unset: all of federal.",
            unit="money",
        )
        social_security: s.NonNegativeMoney | None = s.spec_field(
            None, description="Social Security tax.", unit="money"
        )
        medicare: s.NonNegativeMoney | None = s.spec_field(
            None, description="Medicare tax, with the Additional Medicare Tax.", unit="money"
        )
        state: s.NonNegativeMoney | None = s.spec_field(None, description="State income tax.", unit="money")

    class USYearToDate(YearToDate):
        """What the U.S. return and limits of a year under way have of its months before the start
        (people[].year_to_date.us)."""

        withheld: list[WithheldByEmployer] | None = s.spec_field(
            None, description="Taxes withheld from pay so far, by employer.", core="TaxPayments"
        )
        additional_medicare_withheld: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The part of the Medicare tax withheld that is the Additional Medicare Tax. Unset: 0.9% of what each of "
            "the person's jobs has paid over $200,000 (jobs[].year_to_date); needed for a job that has ended.",
            unit="money",
            core="TaxPayments.additional_medicare_withheld",
        )
        estimated_payments: dict[Annotated[int, Field(ge=1, le=4)], s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="Federal estimated tax paid for the year so far, by installment (1: April, 2: June, 3: September).",
            unit="money",
            core="TaxPayments.estimated",
        )
        estimated_agi: float | None = s.spec_field(
            None,
            description="The year's adjusted gross income as estimated for Medicare's surcharges or a student loan plan, for "
            "somebody with no earlier return in tax_history.",
            unit="money",
            core="USProfile.agi_estimate",
        )
        elective_deferrals: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Pre-tax and Roth 401(k) deferrals so far, over all jobs of the year: the 402(g) limit is the person's. "
            "Unset: those of the person's jobs (pretax and roth of jobs[].year_to_date.items); needed for a job that has ended.",
            unit="money",
            core="USProfile.elective_deferrals_ytd",
        )
        workplace_plan: bool | None = s.spec_field(
            None,
            description="They or an employer put money in a workplace retirement plan of theirs this year (box 13 of a W-2), which "
            "limits the deduction of IRA contributions. Unset: as the pay stubs of the person's jobs say; needed for a job that "
            "has ended.",
            core="USProfile.workplace_plan_year",
        )
        roth_conversions: s.NonNegativeMoney | None = s.spec_field(
            None, description="Converted to a Roth IRA so far.", unit="money", core="USProfile.roth_conversions_ytd"
        )
        hsa_reimbursed: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Medical costs an HSA has reimbursed so far.",
            unit="money",
            core="USProfile.hsa_medical_reimbursed",
        )
        education_kept_for_credit: dict[str, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="College costs that were not taken from 529 plans so that they earn the American opportunity credit, by "
            "the child's name.",
            unit="money",
            core="StudentRecord.aotc_reserve",
        )
        student_loan_interest: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="For somebody who died this year (relationships.final_returns): the interest they had paid on student "
            "loans of their own (Form 1098-E). A living person's is on the loan.",
            unit="money",
            core="Person.paid_in_last_year",
        )
        main_homes_sold: list[s.Identifier] | None = s.spec_field(
            None,
            description="The ids of the homes_sold whose sale met the tests of a main home (IRC §121): a state can tax their gain "
            "apart.",
            core="USProfile.main_homes_sold",
        )
        qualified_charitable_distributions: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Given straight from the person's IRAs so far.",
            unit="money",
            core="USProfile.charitable_distributions_ytd",
        )

    return USYearToDate


@cache
def widowed_block() -> Any:
    """The U.S. block of a late spouse's entry (``relationships.widowed[].us``)."""
    from ...spec import schema as s
    from ...spec.year_to_date import Month, YearToDate

    class SurvivorsEarningsTest(YearToDate):
        """What the earnings test has done so far to the widow(er)'s benefit of somebody without a social_security entry of
        their own, which has the same fields (relationships.widowed[].us). After several marriages it is on the last."""

        months_charged: dict[s.Year, list[Month]] | None = s.spec_field(
            None,
            description="The months whose benefit was withheld for the person's earnings, in full or in part, by year.",
            core="SocialSecurity.months_charged",
        )
        withholding_due: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Benefits overpaid because of their earnings that SSA still has to withhold from the next checks.",
            unit="money",
            core="SocialSecurity.withholding_due",
        )
        grace_year: s.Year | None = s.spec_field(
            None,
            description="The year the monthly earnings test was used in.",
            unit="year",
            core="SocialSecurity.grace_year",
        )
        benefits: dict[Month, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="For a start part-way through a year: the benefit of each month so far, before any withholding. Unset: "
            "what was received.",
            unit="money",
            core="SocialSecurity.monthly_benefit",
        )

    return SurvivorsEarningsTest
