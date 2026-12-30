# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian config model, :class:`CAConfigModel` (``Country.config_model`` of the CA pack).

Its packaged defaults are ``countries/ca/data/financial_defaults.yaml``. The model is the *shape* of the Canadian
data: every section a feature fills, typed and documented, with nothing filled in. Every value is optional, so the
empty file is a valid config; a feature's code reads its section and its tests prove the values are there.

The data is year-keyed: ``tax_years.<year>`` holds one :class:`CATaxYear` per published tax year, with one section
per area (``federal``, ``ontario``, ``payroll``, ``accounts``, ``pensions``, ``benefits``, ``housing``, ``death``,
``health``). Each section's docstring names the feature that fills it and the primary source its values come from.
Years are appended, never overwritten, and every value carries a ``# vintage:`` comment in the YAML.

Neutral code reads the config through ``model.country_config("CA")`` and ``model.year_config_for("CA", year)``;
the year view is the model with :attr:`CAConfigModel.year` and :attr:`CAConfigModel.this_year` set
(:meth:`CAConfigModel.for_year`). A scenario patches it under ``countries: {CA: ...}``.

A feature may rename a field or add one within its own section; keep the descriptions current.
"""

import math

from pydantic import Field

from ...config.models import CountryConfigModel, StrictModel
from .features import missing

__all__ = [
    "BracketRow",
    "CAAccountsYear",
    "CABenefitsYear",
    "CACPPHistory",
    "CAConfigModel",
    "CADeathYear",
    "CAFederalYear",
    "CAHealthYear",
    "CAHousingYear",
    "CAIndexation",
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
    over_contribution_allowance: float | None = _field("The over-contribution tolerated before the monthly tax.")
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
    eligibility_age: int | None = _field("The age from which room accrues.")
    over_contribution_tax_pct_per_month: float | None = _field("The tax on an excess, percent a month.")


class CAFHSAYear(StrictModel):
    """FHSA limits (feature ``fhsa``). Source: the CRA (FHSA guide)."""

    annual_limit: float | None = _field("The annual participation room.")
    lifetime_limit: float | None = _field("The lifetime limit.")
    carry_forward_max: float | None = _field("The most unused room carried to the next year.")
    maximum_participation_years: int | None = _field("Years after opening by which the account must close.")
    closing_age: int | None = _field("The age by the end of whose year the account must close.")


class CAHBPYear(StrictModel):
    """The Home Buyers' Plan (feature ``hbp``). Source: the CRA (Guide RC4135)."""

    withdrawal_limit: float | None = _field("The most that can be withdrawn.")
    repayment_years: int | None = _field("The repayment period, in years.")
    repayment_start_delay_years: int | None = _field("Years after the withdrawal before repayment starts.")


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
    """The Canada Child Benefit and the GST/HST credit for the benefit year this tax year determines (features
    ``ccb`` and ``gst_credit``): under ``tax_years.<Y>`` go the amounts paid July of ``Y + 1`` to June of ``Y + 2``,
    from the release of July ``Y + 1``. Source: the CRA (CCB and GST/HST credit calculation sheets, updated each
    July)."""

    ccb_under_6_max: float | None = _field("The maximum CCB a year per child under 6.")
    ccb_6_to_17_max: float | None = _field("The maximum CCB a year per child 6 to 17.")
    ccb_phase_out: list[tuple[int, float, float, float, float]] | None = _field(
        "The phase-out by number of children: ``(children, first threshold, first rate percent, second threshold, "
        "second rate percent)`` rows."
    )
    gst_adult_amount: float | None = _field("The GST/HST credit per adult a year.")
    gst_child_amount: float | None = _field("The credit per child a year.")
    gst_single_supplement: float | None = _field("The single supplement's maximum.")
    gst_single_supplement_threshold: float | None = _field("Net income above which the single supplement phases in.")
    gst_single_supplement_rate_pct: float | None = _field("The supplement's phase-in, percent of income above it.")
    gst_phase_out_threshold: float | None = _field("Adjusted family net income above which the credit falls.")
    gst_phase_out_rate_pct: float | None = _field("The phase-out rate.")


# --------------------------------------------------------------------------------------------------
# Housing, death and health
# --------------------------------------------------------------------------------------------------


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
    toronto_land_transfer_tax: list[BracketRow] | None = _field("Toronto's municipal land transfer tax brackets.")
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


def _indexed(section: StrictModel, rounding: "dict[str, float]", fixed: "list[float]", factor: float) -> StrictModel:
    """``section`` with each field of ``rounding`` grown by ``factor`` and rounded to its multiple."""

    def grow(amount: float | None, multiple: float) -> float | None:
        if amount is None or amount in fixed:
            return amount
        return math.floor(amount * factor / multiple + _HALF) * multiple

    changes = {}
    for name, multiple in rounding.items():
        value = getattr(section, name)
        if name == "brackets":
            value = [(grow(low, multiple), grow(high, multiple), rate) for low, high, rate in value]
        elif name == "surtax_tiers":
            value = [(grow(above, multiple), rate) for above, rate in value]
        else:
            value = grow(value, multiple)
        changes[name] = value
    return section.model_copy(update=changes)


#: Half a multiple: an amount is rounded to the nearest one, halves up.
_HALF = 1 / 2


# --------------------------------------------------------------------------------------------------
# The model
# --------------------------------------------------------------------------------------------------


class CAConfigModel(CountryConfigModel):
    """The Canadian config: the year table and, in a year view, the year in effect (see the module docstring)."""

    data_package = "life_model.countries.ca"

    tax_years: dict[int, CATaxYear] = Field(default_factory=dict, description="The published years, by tax year.")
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
        """Canada's cost levels.

        Raises:
            CountryFeatureMissing: always (feature ``cost_levels``: the Canadian cost data is not filled in yet).
        """
        raise missing("cost_levels")

    def for_year(self, year: int, inflation_factor: float = 1.0) -> "CAConfigModel":
        """The config with ``year`` in effect: its table entry, None for a year before the first one, or for a year
        after the last one, that one's entry with the amounts :attr:`indexation` names grown by ``inflation_factor``
        (the growth of the CAD consumer price index since the last published year) and rounded.

        The statutes index each amount from the year before; growing the last published amount by the whole factor
        differs from that by the rounding only. One price index is used for the federal and the Ontario amounts."""
        published = self.published_years()
        entry = self.tax_years.get(year)
        if published and year > published[-1]:
            entry = self._projected(self.tax_years[published[-1]], inflation_factor)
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
