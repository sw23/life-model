# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian config model, :class:`CAConfigModel` (``Country.config_model`` of the CA pack).

Its packaged defaults are ``countries/ca/data/financial_defaults.yaml``. The model is the *shape* of the Canadian
data: every section a feature fills, typed and documented, with nothing filled in. Every value is optional, so the
empty file is a valid config; a feature's code reads its section and its tests prove the values are there.

The data is year-keyed: ``tax_years.<year>`` holds one :class:`CATaxYear` per published tax year, with one section
per area (``federal``, ``ontario``, ``payroll``, ``accounts``, ``pensions``, ``benefits``, ``ontario_benefits``,
``housing``, ``death``, ``health``). Each section's docstring names the feature that fills it and the primary source its values come from.
``earlier_years`` holds what returns from before the first year
still determine: the benefits paid in its first months. Years are appended, never overwritten, and every value carries a ``# vintage:`` comment in the YAML.

Neutral code reads the config through ``model.country_config("CA")`` and ``model.year_config_for("CA", year)``;
the year view is the model with :attr:`CAConfigModel.year` and :attr:`CAConfigModel.this_year` set
(:meth:`CAConfigModel.for_year`). A scenario patches it under ``countries: {CA: ...}``.

A feature may rename a field or add one within its own section; keep the descriptions current.
"""

import math
from collections.abc import Callable
from functools import cache
from typing import Any

from pydantic import Field

from ...config.models import ChildCostLevels, CostLevels, CountryConfigModel, StrictModel
from .features import missing

__all__ = [
    "BracketRow",
    "CAAccountsYear",
    "CABenefitsYear",
    "CACPPHistory",
    "CAChildBands",
    "CAConfigModel",
    "CADeathYear",
    "CAEarlierRates",
    "CAFederalYear",
    "CAHealthYear",
    "CAHousingYear",
    "CAIndexation",
    "CAOntarioBenefitsYear",
    "CAOntarioYear",
    "CAPayrollYear",
    "CAPensionsYear",
    "CATaxYear",
]

#: One bracket: ``(lower bound, upper bound or None for no upper bound, rate in percent)``, in CAD.
BracketRow = tuple[float, float | None, float]


def _field(description: str):
    return Field(None, description=description)


# --------------------------------------------------------------------------------------------------
# Federal and Ontario income tax
# --------------------------------------------------------------------------------------------------


class CAFederalYear(StrictModel):
    """One year's federal T1 parameters (feature ``federal_tax``; ``non_registered_acb`` reads the capital-gain
    inclusion). Source: the CRA (the T1 General, Schedule 1, the indexation release each November)."""

    brackets: list[BracketRow] | None = _field("The federal tax brackets.")
    lowest_rate_pct: float | None = _field(
        "The rate non-refundable credits are worth (a blended rate in a year the lowest bracket rate changes)."
    )
    top_up_rate_pct: float | None = _field(
        "The rate the top-up tax credit keeps for the credits on amounts above the first bracket (None: no credit)."
    )
    top_up_last_year: int | None = _field("The last tax year with the top-up tax credit.")
    basic_personal_amount: float | None = _field(
        "The basic personal amount at its maximum. It is also the spouse or common-law partner amount before the "
        "partner's net income is taken off."
    )
    basic_personal_amount_minimum: float | None = _field("The basic personal amount after its full phase-down.")
    bpa_phase_down_start: float | None = _field("Net income at which the basic personal amount starts to fall.")
    bpa_phase_down_end: float | None = _field("Net income at which it reaches its minimum.")
    senior_age: int | None = _field(
        "The age, reached by December 31, from which the age amount applies and RRIF income is eligible pension income."
    )
    age_amount: float | None = _field("The age amount.")
    age_amount_threshold: float | None = _field("Net income above which the age amount is reduced.")
    age_amount_reduction_pct: float | None = _field("The reduction, percent of net income above the threshold.")
    pension_income_amount: float | None = _field("The maximum pension income amount.")
    pension_split_max_pct: float | None = _field("The most eligible pension income a couple may split, percent.")
    home_buyers_amount: float | None = _field("The home buyers' amount, for a first home bought in the year.")
    home_buyers_years: int | None = _field(
        "How many calendar years before the purchase, besides its own, a first-time buyer has not lived in an owned home."
    )
    canada_employment_amount: float | None = _field("The maximum Canada employment amount.")
    medical_expense_threshold: float | None = _field("The dollar cap of the medical-expense threshold.")
    medical_expense_threshold_pct: float | None = _field("The threshold as a percent of net income.")
    charitable_first_tier: float | None = _field("Gifts credited at the lowest rate.")
    charitable_top_rate_pct: float | None = _field("The credit rate on gifts above the first tier.")
    charitable_high_income_rate_pct: float | None = _field(
        "The higher credit rate on gifts above the first tier to the extent of taxable income in the top bracket."
    )
    charitable_income_limit_pct: float | None = _field("The most gifts a year may claim, percent of net income.")
    charitable_final_income_limit_pct: float | None = _field("The same limit in the year of death.")
    charitable_carryforward_years: int | None = _field("The years an unclaimed gift may be carried forward.")
    eligible_dividend_gross_up_pct: float | None = _field("The gross-up of eligible dividends.")
    eligible_dividend_credit_pct: float | None = _field("The federal dividend tax credit on eligible dividends.")
    non_eligible_dividend_gross_up_pct: float | None = _field("The gross-up of other than eligible dividends.")
    non_eligible_dividend_credit_pct: float | None = _field("The federal credit on other than eligible dividends.")
    capital_gain_inclusion_pct: float | None = _field("The share of a capital gain included in income.")
    amt_exemption: float | None = _field("The federal AMT exemption (the start of the fourth bracket).")
    amt_rate_pct: float | None = _field("The federal AMT rate.")
    amt_deduction_disallowed_pct: float | None = _field(
        "The share of the CPP and other listed deductions added back to the AMT base."
    )
    amt_credit_pct: float | None = _field("The share of the non-refundable credits allowed against the minimum amount.")
    amt_charitable_credit_pct: float | None = _field("The share of the donations credit allowed against it.")
    amt_carryforward_years: int | None = _field("The years minimum tax may be carried forward against regular tax.")
    eligible_dependant_age: int | None = _field(
        "The age a child is under at some time in the year for the amount for an eligible dependant."
    )
    child_care_limits: list[tuple[int, float]] | None = _field(
        "The most child care expenses deducted per child: ``(age at the end of the year up to, CAD)`` rows."
    )
    child_care_income_fraction: tuple[int, int] | None = _field(
        "The fraction of earned income child care expenses are limited to, as (numerator, denominator)."
    )


class CAOntarioYear(StrictModel):
    """One year's Ontario ON428 parameters (feature ``ontario_tax``). Source: the CRA (ON428 and its worksheet) and
    the Ontario Ministry of Finance."""

    brackets: list[BracketRow] | None = _field("The Ontario tax brackets.")
    basic_personal_amount: float | None = _field("The Ontario basic personal amount.")
    surtax_tiers: list[tuple[float, float]] | None = _field(
        "The surtax: ``(Ontario tax above, percent)`` tiers on the basic Ontario tax."
    )
    health_premium: list[tuple[float, float, float, float]] | None = _field(
        "The Ontario Health Premium: ``(taxable income from, premium at that income, percent of the income above it, "
        "maximum premium)`` rows."
    )
    lowest_rate_pct: float | None = _field("The rate Ontario's non-refundable credits are worth.")
    age_amount: float | None = _field("The Ontario age amount.")
    age_amount_threshold: float | None = _field("Net income above which the Ontario age amount is reduced.")
    age_amount_reduction_pct: float | None = _field("Its reduction, percent of net income above the threshold.")
    pension_income_amount: float | None = _field("The maximum Ontario pension income amount.")
    spouse_amount: float | None = _field("The Ontario spouse or common-law partner amount at its maximum.")
    spouse_amount_threshold: float | None = _field("The partner's net income above which the spouse amount falls.")
    medical_expense_threshold: float | None = _field("The dollar cap of the Ontario medical-expense threshold.")
    charitable_first_tier: float | None = _field("Gifts credited at Ontario's lower donation rate.")
    charitable_first_tier_rate_pct: float | None = _field("The Ontario credit rate on the first tier of gifts.")
    charitable_top_rate_pct: float | None = _field("The Ontario credit rate on gifts above the first tier.")
    lift_maximum: float | None = _field(
        "The Low-income Individuals and Families Tax (LIFT) credit's maximum, per person."
    )
    lift_employment_income_rate_pct: float | None = _field("The LIFT credit as a percent of employment income.")
    lift_individual_threshold: float | None = _field("Adjusted net income above which a single person's LIFT falls.")
    lift_family_threshold: float | None = _field("Adjusted family net income above which a couple's LIFT falls.")
    lift_reduction_pct: float | None = _field("The LIFT reduction, percent of income above the threshold.")
    tax_reduction_basic: float | None = _field("The Ontario tax reduction's basic amount.")
    tax_reduction_per_dependant: float | None = _field("The reduction's amount per eligible dependant.")
    tax_reduction_dependant_age: int | None = _field("The age, on December 31, under which a child is a dependant.")
    eligible_dividend_credit_pct: float | None = _field("The Ontario credit on eligible dividends.")
    non_eligible_dividend_credit_pct: float | None = _field("The Ontario credit on other than eligible dividends.")
    amt_pct_of_federal: float | None = _field(
        "Ontario's additional tax for minimum tax purposes, and its carryover, percent of the federal amounts."
    )
    child_care_credit_rates: list[tuple[float, float]] | None = _field(
        "The Ontario child care tax credit (CARE): ``(family income above, percent of the child care expenses "
        "deducted)`` rows."
    )


# --------------------------------------------------------------------------------------------------
# Payroll
# --------------------------------------------------------------------------------------------------


class CAPayrollYear(StrictModel):
    """One year's CPP, CPP2 and EI parameters and the withholding and instalment rules (feature ``payroll``).
    Source: the CRA (T4127 payroll deductions formulas, the CPP and EI rates page) and ESDC (EI premium rates)."""

    cpp_basic_exemption: float | None = _field("The CPP basic exemption.")
    cpp_ympe: float | None = _field("The year's maximum pensionable earnings (YMPE).")
    cpp_base_rate_pct: float | None = _field("The employee's base CPP rate.")
    cpp_first_additional_rate_pct: float | None = _field("The employee's first additional CPP rate.")
    cpp2_yampe: float | None = _field("The year's additional maximum pensionable earnings (YAMPE).")
    cpp2_rate_pct: float | None = _field("The employee's CPP2 rate on earnings between the YMPE and the YAMPE.")
    cpp_first_age: int | None = _field("CPP is contributed from the month after this birthday.")
    cpp_last_age: int | None = _field("CPP is contributed through the month of this birthday.")
    ei_max_insurable_earnings: float | None = _field("EI's maximum insurable earnings.")
    ei_employee_rate_pct: float | None = _field("The employee's EI premium rate (outside Quebec).")
    ei_refund_earnings: float | None = _field(
        "The year's insurable earnings up to which EI premiums are refunded in full; just above, in part (Form T2204)."
    )
    ei_employer_multiple: float | None = _field("The employer's premium as a multiple of the employee's.")
    lump_sum_withholding: list[BracketRow] | None = _field(
        "Withholding on a lump sum from a pension plan, an RRSP or a RRIF (outside Quebec): the rate its row gives, on "
        "the whole payment."
    )
    instalment_threshold: float | None = _field("Net tax owing above which instalments are required.")


# --------------------------------------------------------------------------------------------------
# Registered accounts
# --------------------------------------------------------------------------------------------------


class CARRSPYear(StrictModel):
    """RRSP room (feature ``rrsp``). Source: the CRA's "MP, DB, RRSP, DPSP, ALDA, TFSA limits, YMPE and the YAMPE"
    page."""

    earned_income_pct: float | None = _field("The percent of the previous year's earned income that becomes room.")
    dollar_limit: float | None = _field("The year's RRSP dollar limit.")
    next_dollar_limit: float | None = _field(
        "The next year's RRSP dollar limit, where it is published before the rest of that year's values."
    )
    over_contribution_allowance: float | None = _field("The over-contribution tolerated before the monthly tax.")
    over_contribution_allowance_age: int | None = _field(
        "The age the person must have reached in an earlier year for the allowance."
    )
    over_contribution_tax_pct_per_month: float | None = _field("The tax on the excess, percent a month.")


class CARRIFYear(StrictModel):
    """RRIF conversion and minimums (feature ``rrif``). Source: the CRA (RRIF minimum amount factors)."""

    conversion_age: int | None = _field("The age by the end of which an RRSP must become a RRIF.")
    minimum_pct_by_age: dict[int, float] | None = _field(
        "The minimum withdrawal, percent of January 1 value, by age then (the last one applies to every later age)."
    )
    minimum_divisor_age: int | None = _field(
        "Below the table's first age the minimum is the January 1 value over this less the age."
    )


class CATFSAYear(StrictModel):
    """TFSA room (feature ``tfsa``). Source: the CRA's limits page."""

    annual_limit: float | None = _field("The year's TFSA dollar limit.")
    annual_limit_before_rounding: float | None = _field(
        "The amount the limit is rounded from: what a later year's limit is indexed from."
    )
    eligibility_age: int | None = _field("The age from which room accrues.")
    over_contribution_tax_pct_per_month: float | None = _field("The tax on an excess, percent a month.")


class CAFHSAYear(StrictModel):
    """First Home Savings Account rules (feature ``fhsa``). Source: the CRA's First Home Savings Account pages."""

    annual_limit: float | None = _field("The annual participation room.")
    lifetime_limit: float | None = _field("The lifetime limit.")
    carry_forward_max: float | None = _field("The most unused room carried to the next year.")
    first_opening_year: int | None = _field("The year the first accounts could be opened in.")
    opening_age: int | None = _field("The age from which an account can be opened.")
    maximum_participation_years: int | None = _field("Years after opening by which the account must close.")
    closing_age: int | None = _field("The age by the end of whose year the account must close.")
    closing_years_after_withdrawal: int | None = _field(
        "Years after the first qualifying withdrawal by the end of which the account must close."
    )
    over_contribution_tax_pct_per_month: float | None = _field("The tax on an excess, percent a month.")
    first_home_years: int | None = _field(
        "The calendar years before the current one in which a first-time buyer did not live in a home they owned."
    )
    first_home_grace_days: int | None = _field(
        "The days before a qualifying withdrawal in which the buyer may already own the home."
    )
    purchase_deadline_month: int | None = _field(
        "The home must be bought before this month of the year after a qualifying withdrawal."
    )


class CAHBPYear(StrictModel):
    """The Home Buyers' Plan (feature ``hbp``). Source: the CRA's Home Buyers' Plan pages."""

    withdrawal_limit: float | None = _field("The most a person can withdraw.")
    repayment_years: int | None = _field("The repayment period, in years.")
    repayment_start_delay_years: int | None = _field("Years after the first withdrawal in which repayment starts.")
    relief_first_year: int | None = _field("The first year of withdrawals with the temporary repayment relief.")
    relief_last_year: int | None = _field("The last year of withdrawals with the temporary repayment relief.")
    relief_start_delay_years: int | None = _field(
        "Years after a first withdrawal with the relief in which repayment starts."
    )
    recent_contribution_days: int | None = _field(
        "The days before a withdrawal whose contributions may not be deductible."
    )
    first_home_years: int | None = _field(
        "The calendar years before the current one in which a first-time buyer did not live in a home that they or "
        "their spouse owned."
    )
    first_home_grace_days: int | None = _field("The days before a withdrawal in which the buyer may own the home.")
    purchase_deadline_month: int | None = _field(
        "The home must be bought before this month of the year after the withdrawal."
    )


class CAAccountsYear(StrictModel):
    """One year's registered-account rules, one section per feature."""

    rrsp: CARRSPYear | None = None
    rrif: CARRIFYear | None = None
    tfsa: CATFSAYear | None = None
    fhsa: CAFHSAYear | None = None
    hbp: CAHBPYear | None = None


# --------------------------------------------------------------------------------------------------
# Public pensions and benefits
# --------------------------------------------------------------------------------------------------


class CAPensionsYear(StrictModel):
    """CPP and OAS amounts (features ``cpp`` and ``oas``). Source: ESDC and Service Canada (CPP and OAS payment
    amounts; OAS amounts change each quarter)."""

    cpp_maximum_monthly_at_65: float | None = _field("The maximum CPP retirement pension at 65, a month.")
    cpp_indexation_pct: float | None = _field(
        "The increase of CPP benefits in payment in January of the year, percent."
    )
    cpp_base_benefit_pct: float | None = _field("The base pension, percent of average monthly pensionable earnings.")
    cpp_first_additional_benefit_pct: float | None = _field(
        "The first additional pension, percent of the average of the earnings up to the YMPE since 2019."
    )
    cpp_second_additional_benefit_pct: float | None = _field(
        "The second additional pension, percent of the average of the earnings above the YMPE since 2024."
    )
    cpp_earnings_average_years: int | None = _field("The years whose YMPE a new benefit is figured on (their average).")
    cpp_drop_out_pct: float | None = _field("The general drop-out: the percent of the months left out, the lowest.")
    cpp_basic_months: int | None = _field("The fewest months a retirement pension is averaged over.")
    cpp_basic_months_at_death: int | None = _field("The fewest months a survivor's pension is averaged over.")
    cpp_additional_months: int | None = _field("The months the additional pensions are averaged over.")
    cpp_child_rearing_age: int | None = _field("The age a child reaches when the child-rearing drop-out ends.")
    cpp_earliest_age: int | None = _field("The earliest age of the retirement pension.")
    cpp_normal_age: int | None = _field("The age of the unadjusted pension.")
    cpp_latest_age: int | None = _field("The age from which waiting adds nothing.")
    cpp_early_reduction_pct_per_month: float | None = _field("The reduction per month the pension starts early.")
    cpp_late_increase_pct_per_month: float | None = _field("The increase per month it starts late.")
    cpp_post_retirement_pct: tuple[float, float, float] | None = _field(
        "The post-retirement benefit a year of work adds, percent of its earnings: base, first and second additional."
    )
    cpp_survivor_flat_monthly: float | None = _field("The flat part of a survivor's pension before 65, a month.")
    cpp_survivor_pct_before_65: float | None = _field("The survivor's share of the contributor's pension before 65.")
    cpp_survivor_pct_from_65: float | None = _field("The survivor's share of the contributor's pension from 65.")
    cpp_combined_reduction_pct: float | None = _field(
        "What a survivor with a retirement pension loses: this percent of the smaller of the two."
    )
    cpp_qualifying_years: int | None = _field("Years of contributions that always give a survivor's pension.")
    cpp_qualifying_years_minimum: int | None = _field("The fewest years of contributions that can.")
    cpp_qualifying_years_one_in: int | None = _field("The years in the contributory period for each one needed.")
    cpp_death_benefit: float | None = _field("The CPP death benefit (a lump sum).")
    cpp_death_benefit_top_up: float | None = _field(
        "What is added to it for someone who never received a pension and leaves no survivor's pension."
    )
    oas_full_monthly_by_quarter: dict[int, float] | None = _field(
        "The full OAS pension a month before the later age, by quarter (1-4) of the year; a quarter not published yet "
        "is left out and projected."
    )
    oas_earliest_age: int | None = _field("The earliest age of the OAS pension.")
    oas_latest_age: int | None = _field("The age from which deferring adds nothing.")
    oas_residence_from_age: int | None = _field("The age from which years lived in Canada count.")
    oas_full_years: int | None = _field("The years in Canada of a full pension.")
    oas_minimum_years: int | None = _field("The fewest years in Canada of any pension, for someone living there.")
    oas_deferral_increase_pct_per_month: float | None = _field("The increase per month of deferral.")
    oas_deferral_from: tuple[int, int] | None = _field("The first month deferring counts from, ``(year, month)``.")
    oas_later_age: int | None = _field("The age after which the pension is higher.")
    oas_later_age_increase_pct: float | None = _field("The increase from the later age.")
    oas_abroad_years: int | None = _field("The years in Canada that let the pension be paid abroad for good.")
    oas_abroad_months: int | None = _field("The months it is paid abroad with fewer, after the month of leaving.")
    oas_recovery_threshold: float | None = _field("Net income above which OAS is recovered.")
    oas_recovery_rate_pct: float | None = _field("The recovery rate on income above the threshold.")
    gis_income_limit_single: float | None = _field(
        "The yearly income, without OAS, from which a single pensioner gets no Guaranteed Income Supplement."
    )
    gis_income_limit_spouse_without_oas: float | None = _field("The couple's, when the spouse gets no OAS.")
    gis_income_limit_spouse_with_oas: float | None = _field("The couple's, when both get OAS.")
    allowance_income_limit: float | None = _field(
        "The couple's from which no Allowance is paid (and no GIS beside it)."
    )
    survivor_allowance_income_limit: float | None = _field("A survivor's from which no Allowance is paid.")
    allowance_earliest_age: int | None = _field("The earliest age of the Allowance (it ends at the OAS age).")
    gis_earnings_exempt: float | None = _field("Earnings the income test leaves out in full.")
    gis_earnings_half_exempt_max: float | None = _field("The most it leaves out of the rest, at half of it.")


class CABenefitsYear(StrictModel):
    """The Canada Child Benefit and the GST/HST credit for the benefit year this tax year's return determines (features
    ``ccb`` and ``gst_credit``): under ``tax_years.<Y>`` go the amounts paid from July of ``Y + 1`` to June of ``Y + 2``.
    Source: the CRA (the indexation page's columns for July ``Y + 1``, the CCB and GST/HST credit pages and guides).
    From July 2026 the credit is called the Canada Groceries and Essentials Benefit."""

    ccb_under_6_max: float | None = _field("The maximum CCB a year per child under the school age.")
    ccb_6_to_17_max: float | None = _field("The maximum CCB a year per child from the school age.")
    ccb_school_age: int | None = _field("The age from which a child has the lower amount.")
    ccb_end_age: int | None = _field("The age a child stops being eligible at.")
    ccb_first_threshold: float | None = _field("Adjusted family net income above which the CCB falls.")
    ccb_second_threshold: float | None = _field("Adjusted family net income above which it falls at the second rate.")
    ccb_phase_out: list[tuple[int, float, float, float]] | None = _field(
        "The phase-out by number of children (the last row is for that many or more): ``(children, percent of the "
        "income between the thresholds, reduction at the second threshold, percent of the income above it)`` rows."
    )
    ccb_least_monthly: float | None = _field("A smaller monthly CCB is paid at once for the benefit year.")
    gst_adult_amount: float | None = _field(
        "The credit per adult a year, and for the first child of a single parent (any increase included)."
    )
    gst_child_amount: float | None = _field("The credit per child a year (any increase included).")
    gst_single_supplement: float | None = _field("The single supplement's maximum (any increase included).")
    gst_single_supplement_threshold: float | None = _field("Net income above which the single supplement phases in.")
    gst_single_supplement_rate_pct: float | None = _field("The supplement's phase-in, percent of income above it.")
    gst_phase_out_threshold: float | None = _field("Adjusted family net income above which the credit falls.")
    gst_phase_out_rate_pct: float | None = _field("The phase-out rate.")
    gst_adult_age: int | None = _field(
        "The age from which a person without a spouse or a child has the credit, and at which a child stops counting."
    )
    gst_least_quarterly: float | None = _field("A smaller quarterly credit is paid at once for the benefit year.")
    gst_increase_pct: float | None = _field("A temporary increase that the three amounts include, percent.")
    gst_increase_last_base_year: int | None = _field("The last tax year whose return has the increase.")
    gst_top_up_pct: float | None = _field("A one-time payment on this return, percent of the year's credit.")
    gst_top_up_month: tuple[int, int] | None = _field("The ``(year, month)`` it is paid in.")


class CAOntarioBenefitsYear(StrictModel):
    """Ontario's benefits for the benefit year this tax year's return determines, under the same key as
    :class:`CABenefitsYear`: the Ontario Child Benefit (feature ``ccb``, paid with the CCB) and the Ontario Trillium
    Benefit's sales tax credit and energy and property tax credit (feature ``trillium``). Source: the CRA, which pays them
    for Ontario (the "Province of Ontario" page and the calculation sheets)."""

    child_benefit: float | None = _field("The Ontario Child Benefit a year per child.")
    child_benefit_threshold: float | None = _field("Adjusted family net income above which it falls.")
    child_benefit_reduction_pct: float | None = _field("Its reduction, percent of the income above the threshold.")
    child_benefit_end_age: int | None = _field("The age a child stops being eligible at.")
    sales_tax_credit: float | None = _field("The Ontario sales tax credit a year per adult and child.")
    sales_tax_credit_threshold: float | None = _field("Its income threshold for a single person without a child.")
    sales_tax_credit_family_threshold: float | None = _field("Its threshold for a couple or a single parent.")
    sales_tax_credit_senior_family_threshold: float | None = _field("The same with a senior in the couple.")
    sales_tax_credit_reduction_pct: float | None = _field("Its reduction, percent of the income above the threshold.")
    child_age: int | None = _field("The age under which a child counts for the two credits.")
    sales_tax_credit_adult_age: int | None = _field(
        "The age, at the start of a month, from which a person without a spouse or a child has the sales tax credit for it,"
    )
    property_credit_adult_age: int | None = _field("and the energy and property tax credit.")
    senior_age: int | None = _field("The age, on December 31 of the tax year, of the seniors' amounts.")
    energy_amount: float | None = _field("The most of the energy part of the energy and property tax credit.")
    property_tax_pct: float | None = _field("Its property tax part: this percent of the occupancy cost, to a maximum,")
    property_tax_max: float | None = _field("the maximum,")
    property_tax_flat: float | None = _field("and this amount more (in all, at most the occupancy cost).")
    senior_property_tax_max: float | None = _field("The maximum for a senior.")
    senior_property_tax_flat: float | None = _field("The amount added for a senior.")
    rent_pct: float | None = _field("The part of rent that is occupancy cost (property tax counts in full).")
    property_credit_threshold: float | None = _field("The credit's income threshold for a single person.")
    property_credit_family_threshold: float | None = _field("For a couple, a single parent or a single senior.")
    property_credit_senior_family_threshold: float | None = _field("For a senior with a spouse or a child.")
    property_credit_reduction_pct: float | None = _field("Its reduction, percent of the income above the threshold.")
    single_payment_max: float | None = _field("A Trillium Benefit up to this a year is paid at once.")
    least_payment: float | None = _field("A Trillium Benefit up to this a year is not paid.")
    smallest_payment: float | None = _field("A smaller one than this a year is raised to it.")


# --------------------------------------------------------------------------------------------------
# Housing, death and health
# --------------------------------------------------------------------------------------------------


class CAEarlierRates(StrictModel):
    """The rates of a tax that changed during the year, as they were before."""

    through_month: int = Field(description="The last month they applied to.", ge=1, le=12)
    brackets: list[BracketRow] = Field(description="The brackets.")


class CAHousingYear(StrictModel):
    """Mortgage insurance and land transfer tax (feature ``housing``). Source: CMHC (premium schedule) and the
    Ontario Ministry of Finance (land transfer tax), the City of Toronto (municipal land transfer tax)."""

    cmhc_premiums: list[tuple[float, float]] | None = _field(
        "The CMHC premium by loan-to-value: ``(loan-to-value up to, percent; premium, percent of the loan)`` rows."
    )
    insured_price_cap: float | None = _field("The purchase price from which a mortgage cannot be insured.")
    uninsured_loan_to_value_pct: float | None = _field("The highest loan-to-value without mortgage insurance, percent.")
    minimum_down_payment: list[BracketRow] | None = _field(
        "The least down payment on an insured mortgage, as brackets on the price."
    )
    cmhc_long_amortization_surcharge_pct: float | None = _field(
        "The premium surcharge for an amortization above the standard (percent of the loan, added to the premium)."
    )
    cmhc_standard_amortization_years: int | None = _field("The longest amortization without the surcharge.")
    ontario_land_transfer_tax: list[BracketRow] | None = _field("Ontario land transfer tax brackets on the price.")
    toronto_land_transfer_tax: list[BracketRow] | None = _field(
        "Toronto's municipal land transfer tax brackets, at the end of the year."
    )
    toronto_land_transfer_tax_earlier: CAEarlierRates | None = _field(
        "Toronto's brackets before a change during the year (None: they did not change)."
    )
    ontario_first_time_buyer_refund_max: float | None = _field("The most Ontario refunds a first-time buyer.")
    toronto_first_time_buyer_rebate_max: float | None = _field("The most Toronto rebates a first-time buyer.")


class CADeathYear(StrictModel):
    """The Ontario Estate Administration Tax (feature ``death``). Source: the Ontario Ministry of Finance."""

    estate_administration_tax_exempt: float | None = _field("The estate value on which no tax is charged.")
    estate_administration_tax_pct: float | None = _field("The tax on the value above it, percent.")
    estate_administration_tax_step: float | None = _field("The multiple the value above it is rounded up to.")


class CAHealthYear(StrictModel):
    """Public health costs in Ontario (feature ``health``). Source: the Ontario Ministry of Health (the Ontario Drug
    Benefit) and the Ontario Ministry of Long-Term Care (co-payment rates)."""

    odb_deductible: float | None = _field("The Ontario Drug Benefit's yearly deductible (above its income threshold).")
    odb_copay: float | None = _field("The co-payment per prescription.")
    ltc_basic_monthly: float | None = _field("The long-term care co-payment for a basic room, a month.")
    ltc_private_monthly: float | None = _field("The co-payment for a private room, a month.")
    out_of_pocket_bands: list[tuple[int, float]] | None = _field(
        "Out-of-pocket health costs by age: ``(up to age, CAD a year)`` rows, in the first year's money."
    )


class CATaxYear(StrictModel):
    """One tax year of Canadian data, one section per area. A section a feature has not filled is None."""

    federal: CAFederalYear | None = None
    ontario: CAOntarioYear | None = None
    payroll: CAPayrollYear | None = None
    accounts: CAAccountsYear | None = None
    pensions: CAPensionsYear | None = None
    benefits: CABenefitsYear | None = None
    ontario_benefits: CAOntarioBenefitsYear | None = None
    housing: CAHousingYear | None = None
    death: CADeathYear | None = None
    health: CAHealthYear | None = None


class CACPPHistory(StrictModel):
    """The CPP's figures of the years before ``tax_years`` starts, by year: what a contributory record is figured on
    (feature ``cpp``). Source: the CRA (CPP and CPP2 maximums) and the Canada Pension Plan."""

    ympe: dict[int, float] | None = _field("The year's maximum pensionable earnings.")
    basic_exemption: dict[int, float] | None = _field("The year's basic exemption.")
    yampe: dict[int, float] | None = _field("The year's additional maximum pensionable earnings.")
    first_additional_counted_pct: dict[int, float] | None = _field(
        "The part of the year's earnings the first additional pension counts (all of it in later years)."
    )
    early_reduction_pct_per_month: dict[int, float] | None = _field(
        "The reduction per month of a pension that started early, by the first year each rate is for (none before them)."
    )
    late_increase_pct_per_month: dict[int, float] | None = _field(
        "The increase per month of a pension that started late, by the first year each rate is for (none before them)."
    )

    def rate_in(self, rates: dict[int, float], year: int) -> float:
        """The one of ``rates`` (by the first year each is for) in effect in ``year``; 0 before the first."""
        return rates[max(first for first in rates if first <= year)] if year >= min(rates) else 0.0


# --------------------------------------------------------------------------------------------------
# Indexation
# --------------------------------------------------------------------------------------------------


class CAIndexation(StrictModel):
    """What grows with prices past the last published year (feature ``indexation``).

    ``rounding`` maps a section of :class:`CATaxYear` (a nested one with a dot, ``"accounts.tfsa"``) to its indexed
    fields, each with the multiple it is rounded to. In a list of rows, every amount (a column that is not a rate) is
    indexed. ``fixed_brackets`` lists, by section, the bracket thresholds the statute does not index. A field not named
    here keeps its last published value."""

    rounding: dict[str, dict[str, float]] = Field(
        default_factory=dict, description="The indexed fields by section, each with its rounding multiple."
    )
    fixed_brackets: dict[str, list[float]] = Field(
        default_factory=dict, description="The bracket thresholds that are not indexed, by section."
    )


def _rounded(amount: float, multiple: float) -> float:
    """``amount`` to the nearest ``multiple``, halves up."""
    return math.floor(amount / multiple + _HALF) * multiple


def _indexed(section: StrictModel, rounding: "dict[str, float]", fixed: "list[float]", factor: float) -> StrictModel:
    """``section`` with each field of ``rounding`` grown by ``factor`` and rounded to its multiple: from the amount before its
    own rounding where the section has it (``<field>_before_rounding``) and a scenario has not changed the field."""

    def grow(amount: float | None, multiple: float) -> float | None:
        if amount is None or amount in fixed:
            return amount
        return _rounded(amount * factor, multiple)

    changes: dict[str, Any] = {}
    for name, multiple in rounding.items():
        value = getattr(section, name)
        exact = getattr(section, f"{name}_before_rounding", None)
        if exact is not None and _rounded(exact, multiple) == value:
            value, changes[f"{name}_before_rounding"] = exact, exact * factor
        if name == "brackets":
            value = [(grow(low, multiple), grow(high, multiple), rate) for low, high, rate in value]
        elif name == "surtax_tiers":
            value = [(grow(above, multiple), rate) for above, rate in value]
        elif name == "ccb_phase_out":
            value = [(children, first, grow(base, multiple), second) for children, first, base, second in value]
        else:
            value = grow(value, multiple)
        changes[name] = value
    return section.model_copy(update=changes)


#: Half a multiple: an amount is rounded to the nearest one, halves up.
_HALF = 1 / 2


# --------------------------------------------------------------------------------------------------
# The model
# --------------------------------------------------------------------------------------------------


class CAChildBands(StrictModel):
    """The ages of a child's cost bands (feature ``cost_levels``). Canada publishes no cost of a child by these bands, so the
    household spec enters each child's costs."""

    adult_age: int = Field(ge=0, description="The age a child's yearly cost ends at.")
    college_start_age: int = Field(ge=0, description="The age the years of college or university start at.")
    college_years: int = Field(ge=0, description="How many years they last.")


class CAConfigModel(CountryConfigModel):
    """The Canadian config: the year table and, in a year view, the year in effect (see the module docstring)."""

    data_package = "life_model.countries.ca"

    tax_years: dict[int, CATaxYear] = Field(default_factory=dict, description="The published years, by tax year.")
    earlier_years: dict[int, CATaxYear] = Field(
        default_factory=dict,
        description="Tax years before the first in tax_years, for what their returns still determine in a run: the "
        "benefits paid from July of the year after.",
    )
    cost_bands: CAChildBands | None = Field(None, description="The ages of a child's cost bands.")
    cpp_history: CACPPHistory | None = _field("The CPP's figures of the years before the table.")
    indexation: CAIndexation = Field(
        default_factory=lambda: CAIndexation(), description="What is indexed past the last published year, and how."
    )
    #: The year this view is for (set by :meth:`for_year`; None on the packaged config).
    year: int | None = None
    #: That year's table entry, or None when the table has none for it (set by :meth:`for_year`).
    this_year: CATaxYear | None = None

    def published_years(self) -> tuple[int, ...]:
        return tuple(sorted(self.tax_years))

    def indexes_unpublished_years(self) -> bool:
        """Federal and Ontario amounts are indexed to the CAD CPI, so years past the table are projected."""
        return True

    def cost_levels(self):
        """Canada's cost levels: the ages of a child's cost bands (:attr:`cost_bands`), with no cost in them. Canada publishes
        none, so the validator and the return ask for each child's own
        (:func:`~life_model.countries.ca.children.require_costs`). The long-term care and end-of-life costs are not
        published here (feature ``cost_levels``).

        Raises:
            CountryFeatureMissing: the config has no :attr:`cost_bands`.
        """
        if self.cost_bands is None:
            raise missing("cost_levels")
        ages = self.cost_bands.model_dump()
        return CostLevels(
            children=ChildCostLevels(childcare_annual_cost=0, school_age_annual_cost=0, college_annual_cost=0, **ages)
        )

    def benefits_for(self, base_year: int, section: str, growth: Callable[[int, int], float]) -> Any:
        """The ``section`` (``benefits`` or ``ontario_benefits``) that the return for ``base_year`` determines: the published
        one, else the last published before it, with the amounts :attr:`indexation` names grown by ``growth(first, last)``,
        the growth of the CAD consumer price index over the years ``first`` to ``last``, and rounded.

        The federal and the Ontario amounts are published at different times, so each is projected from its own last year.

        Raises:
            LookupError: nothing is published for that year or an earlier one.
        """
        tables = {
            year: found
            for year, entry in {**self.earlier_years, **self.tax_years}.items()
            if (found := getattr(entry, section)) is not None
        }
        if base_year in tables:
            return tables[base_year]
        last = max((year for year in tables if year < base_year), default=None)
        if last is None:
            raise LookupError(f"Canada's {section} table has nothing for the {base_year} return or an earlier one")
        law = tables[last]
        if getattr(law, "gst_increase_pct", None) and base_year > law.gst_increase_last_base_year:
            names = ("gst_adult_amount", "gst_child_amount", "gst_single_supplement")
            share = 1 + law.gst_increase_pct / 100
            law = law.model_copy(update={name: getattr(law, name) / share for name in names})
        return _indexed(law, self.indexation.rounding.get(section, {}), [], growth(last + 1, base_year))

    def for_year(self, year: int, inflation_factor: float = 1.0) -> "CAConfigModel":
        """The config with ``year`` in effect: its table entry, None for a year before the first one, or for a year
        after the last one, that one's entry with the amounts :attr:`indexation` names grown by ``inflation_factor``
        (the growth of the CAD consumer price index since the last published year) and rounded.

        The statutes index each amount from the year before; growing the last published amount by the whole factor
        differs from that by the rounding only. A limit published ahead of its year (:meth:`_published_ahead`) replaces the
        projected one. One price index is used for the federal and the Ontario amounts."""
        published = self.published_years()
        entry = self.tax_years.get(year)
        if published and year > published[-1]:
            last = self.tax_years[published[-1]]
            entry = self._published_ahead(
                self._projected(last, inflation_factor), last, year - published[-1], inflation_factor
            )
            federal = entry.federal
            if federal is not None and federal.top_up_last_year is not None and year > federal.top_up_last_year:
                entry = entry.model_copy(update={"federal": federal.model_copy(update={"top_up_rate_pct": None})})
        return self.model_copy(update={"year": year, "this_year": entry})

    def _projected(self, last: CATaxYear, factor: float) -> CATaxYear:
        projected = last
        for path, rounding in self.indexation.rounding.items():
            fixed = self.indexation.fixed_brackets.get(path, [])
            names = path.split(".")
            sections: list = [projected]
            for name in names:
                sections.append(None if sections[-1] is None else getattr(sections[-1], name))
            if sections[-1] is None:
                continue
            section = _indexed(sections[-1], rounding, fixed, factor)
            for parent, name in zip(reversed(sections[:-1]), reversed(names), strict=True):
                section = parent.model_copy(update={name: section})
            projected = section
        return projected

    def _published_ahead(self, entry: CATaxYear, last: CATaxYear, past: int, factor: float) -> CATaxYear:
        """``entry``, projected ``past`` years after the ``last`` published one by ``factor``, with the RRSP dollar limit that
        is published ahead of the others: as it is in the first year, and in later ones grown from there at the yearly
        average of ``factor``. A limit of the last year that a scenario has changed is projected from itself, unless the scenario
        gives the next one too."""
        given = None if last.accounts is None else last.accounts.rrsp
        ahead = None if given is None else given.next_dollar_limit
        if ahead is None or entry.accounts is None or entry.accounts.rrsp is None:
            return entry
        packaged = _packaged_rrsp(self.published_years()[-1])
        if packaged is not None and ahead == packaged.next_dollar_limit and given.dollar_limit != packaged.dollar_limit:
            return entry
        multiple = self.indexation.rounding.get("accounts.rrsp", {}).get("dollar_limit")
        limit = ahead if past == 1 or multiple is None else _rounded(ahead * factor ** ((past - 1) / past), multiple)
        rrsp = entry.accounts.rrsp.model_copy(update={"dollar_limit": limit, "next_dollar_limit": None})
        return entry.model_copy(update={"accounts": entry.accounts.model_copy(update={"rrsp": rrsp})})


@cache
def _packaged_rrsp(year: int) -> CARRSPYear | None:
    """The packaged RRSP section of ``year``, which no scenario has changed; None for a year the table does not have."""
    entry = CAConfigModel.load_defaults().tax_years.get(year)
    return None if entry is None or entry.accounts is None else entry.accounts.rrsp
