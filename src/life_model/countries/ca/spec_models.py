# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian spec models: the public pension entries, the tax elections, the blocks on the household, home purchases,
jobs and accounts, and the Canadian events.

They declare the *shape* of a Canadian household's inputs. Each field and event says which feature reads it; the
validator refuses a spec that uses a field or event whose feature is not filled in (``country_data_incomplete``).
A feature may rename a field or add one within its own part of the block; regenerate ``docs/household-spec.md``
after a change (``scripts/generate_household_spec_docs.py``).

The models derive from the spec schema's classes, and the schema assembles every pack's fragment while it is first
imported, so they are built by :func:`models` the first time the fragment is asked for (from inside the schema's
import, or after it), never at this module's import. Read them as ``models().CanadaCPP``.
"""

from functools import cache
from typing import Annotated, Any, ClassVar, Literal, NamedTuple

from pydantic import Field, model_validator

__all__ = ["CASpecModels", "PensionSplit", "models"]

#: A pension-split election: ``auto``, ``none``, or the percent of eligible pension income to split (0 to 50).
PensionSplit = Literal["auto", "none"] | Annotated[float, Field(ge=0, le=50)]


class CASpecModels(NamedTuple):
    """The Canadian spec models, by name."""

    CanadaCPP: Any
    CanadaOAS: Any
    PensionSplitElection: Any
    RrifSpouseAgeElection: Any
    HbpRepaymentElection: Any
    FhsaDeductionElection: Any
    EarlierReturn: Any
    DesignatedYears: Any
    LastOwnHome: Any
    CanadaHousehold: Any
    CanadaMarriage: Any
    CanadaHomePurchase: Any
    CanadaJob: Any
    CanadaAccount: Any
    CanadaBrokerage: Any
    CanadaBenefits: Any
    CanadaPaidAtOnce: Any
    CanadaCarryover: Any
    CanadaLoss: Any
    CanadaPay: Any
    CanadaGain: Any
    CanadaYearToDate: Any
    ConvertRrspToRrifEvent: Any
    HbpWithdrawalEvent: Any
    FhsaWithdrawalEvent: Any
    FhsaTransferEvent: Any


@cache
def models() -> CASpecModels:
    """The Canadian spec models (built once)."""
    from ...spec import schema as s

    class CanadaCPP(s.SpecModel):
        """The person's standing in the Canada Pension Plan (feature cpp). The pension is figured on one of three: what is
        paid already (pension_paid_monthly), the statement's estimate (statement_at_65_monthly) or the record of earnings
        (earnings_history, with the simulated work). It starts the month after the person reaches claim_age, or the month
        after a claim_public_pension event."""

        _OMIT_WHEN_NONE = (
            "statement_at_65_monthly",
            "earnings_history",
            "children_raised",
            "claim_age",
            "pension_paid_monthly",
            "post_retirement_paid_monthly",
            "survivor_pension_monthly",
        )

        program: Literal["ca_cpp"]
        statement_at_65_monthly: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The CPP retirement pension at 65 on the person's Statement of Contributions (My Service "
            "Canada Account), in the first year's money. It grows with the average of the yearly maximums until the "
            "pension starts, and is adjusted for the claim age. The run's work before the pension starts is taken to be "
            "in it already.",
            unit="money/month",
        )
        earnings_history: dict[int, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="Pensionable earnings by year before the run, from the Statement of Contributions, e.g. "
            "{2024: 61000, 2025: 63000}; a year left out had none. The simulated work is added, and the pension is "
            "figured by the plan's formula.",
            unit="money/year",
        )
        children_raised: list[s.YearMonth] | None = s.spec_field(
            None,
            description="Birth months of the children the person received the child benefit or the family allowance for "
            "(the child-rearing drop-out). Read with earnings_history.",
        )
        claim_age: s.AgeFloat | None = s.spec_field(
            None,
            description="The age the pension is claimed at (60 to 70), past or to come. A claim_public_pension event "
            "replaces it; without either it is never claimed.",
            unit="age",
        )
        pension_paid_monthly: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The retirement pension already paid when the run starts, before tax, with its post-retirement "
            "benefits and without any survivor's pension. Needs claim_age, the age it was claimed at.",
            unit="money/month",
        )
        post_retirement_paid_monthly: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The part of pension_paid_monthly that is post-retirement benefits, from work done while "
            "receiving the pension. A survivor's pension is not figured on it, so give it for someone who is married or "
            "has a survivor's pension. Without it, all of pension_paid_monthly is taken as the retirement pension.",
            unit="money/month",
        )
        survivor_pension_monthly: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The CPP survivor's pension already paid when the run starts, before tax.",
            unit="money/month",
        )

        @model_validator(mode="after")
        def _one_source(self) -> "CanadaCPP":
            sources = ("pension_paid_monthly", "statement_at_65_monthly", "earnings_history")
            given = [name for name in sources if getattr(self, name) is not None]
            if len(given) > 1:
                raise ValueError(f"give one of {' and '.join(given)}: the pension is figured on one of them")
            if not given and self.survivor_pension_monthly is None:
                raise ValueError("give statement_at_65_monthly, earnings_history or pension_paid_monthly")
            if self.pension_paid_monthly is not None and self.claim_age is None:
                raise ValueError("pension_paid_monthly needs claim_age, the age the pension was claimed at")
            if (self.post_retirement_paid_monthly or 0) > (self.pension_paid_monthly or 0):
                raise ValueError("post_retirement_paid_monthly is a part of pension_paid_monthly: it cannot be more")
            return self

    class CanadaOAS(s.SpecModel):
        """The person's Old Age Security pension (feature oas). It is figured on the years they lived in Canada after age 18:
        those of prior_residence and those of the run. It starts the month after the person reaches claim_age, or the month
        after a claim_public_pension event."""

        _OMIT_WHEN_NONE = ("claim_age", "residence_years_at_claim")

        program: Literal["ca_oas"]
        claim_age: s.AgeFloat | None = s.spec_field(
            None,
            description="The age the pension is claimed at (65 to 70), past or to come. A claim_public_pension event "
            "replaces it; without either it is never claimed.",
            unit="age",
        )
        residence_years_at_claim: float | None = s.spec_field(
            None,
            description="The years in Canada after age 18 on the claim's date, when prior_residence does not give them: 40 "
            "for a pension paid in full. Without it they are counted back from prior_residence, as if the person had "
            "lived in Canada since the claim.",
            unit="years",
            ge=0,
            le=s.MAX_YEARS,
        )

    class PensionSplitElection(s.ElectionBase):
        """Split eligible pension income with a spouse (Form T1032). Made by the spouse who received the pension.
        Without it the split is auto. Read by the federal_tax feature."""

        VALUE_FIELD = "share"

        election: Literal["pension_split"]
        share: PensionSplit = s.spec_field(
            description="auto (the split, in whole percent, that gives the couple the lowest tax), none, or the "
            "percent of eligible pension income to split (0 to 50).",
            fraction_up_to=1,
        )

    class RrifSpouseAgeElection(s.ElectionBase):
        """Figure the minimum withdrawals of the person's RRIFs on their spouse's age, when the spouse is younger. In law
        the choice is made when a RRIF is set up and is final. Read by the rrif feature."""

        election: Literal["rrif_spouse_age"]

    class HbpRepaymentElection(s.ElectionBase):
        """Repay another amount to the Home Buyers' Plan than the year's share: that much of the person's own RRSP
        contributions is designated as a repayment (Schedule 7), which is not deductible and uses no room. Less than
        the share leaves the rest as income. Without it the contributions are designated up to the year's share. Read by the
        hbp feature."""

        VALUE_FIELD = "amount"

        election: Literal["hbp_repayment"]
        amount: s.NonNegativeMoney = s.spec_field(
            description="The most to designate as a repayment in each of the years.", unit="money"
        )

    class FhsaDeductionElection(s.ElectionBase):
        """Deduct no more than an amount of FHSA contributions in the years, and keep the rest for a later one. Without it
        everything deductible is deducted at once. Read by the fhsa feature."""

        VALUE_FIELD = "amount"

        election: Literal["fhsa_deduction"]
        amount: s.NonNegativeMoney = s.spec_field(description="The most to deduct in each of the years.", unit="money")

    class EarlierReturn(s.SpecModel):
        """What the benefits of the run's first months are figured on, of a person's return from before it (features ccb,
        gst_credit and trillium), in CAD. The last three fields are for the taxes paid during a year."""

        _OMIT_WHEN_NONE = ("housing_with", "net_income_before_repayment", "net_tax_owing", "cpp_payable")

        person: s.Identifier = s.spec_field(description="Whose return it is.")
        year: int = s.spec_field(
            description="The tax year: the one before the run's first year, and the one before that for a run that starts "
            "by June. A run that starts after January needs its first year's too (the whole year's, as expected)."
        )
        net_income: s.NonNegativeMoney = s.spec_field(
            description="Net income, line 23600 of the return (on the notice of assessment).", unit="money"
        )
        rent_annual: s.NonNegativeMoney = s.spec_field(
            0,
            description="Rent paid in the year for the home in Ontario, for the Ontario Trillium Benefit. A couple gives it "
            "on one of the two.",
            unit="money/year",
        )
        property_tax_annual: s.NonNegativeMoney = s.spec_field(
            0, description="Property tax paid in the year for the home in Ontario, the same way.", unit="money/year"
        )
        housing_with: s.Identifier | None = s.spec_field(
            None,
            description="The spouse whose entry of the year has the rent and property tax, when they were the couple's: they then "
            "also count for this person if they are the one who survives.",
        )
        net_income_before_repayment: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Net income before adjustments, line 23400, for somebody paid Old Age Security: the recovery tax "
            "withheld from its payments goes by it. Unset: nothing is withheld for it.",
            unit="money",
        )
        net_tax_owing: float | None = s.spec_field(
            None,
            description="Net tax owing: the federal and Ontario tax less the tax withheld (the CRA's instalment calculation). "
            "Instalments are due when it is above the threshold in either of the last two years. Unset: none are.",
            unit="money",
        )
        cpp_payable: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="CPP contributions payable on business income, line 42100, which the instalments have besides.",
            unit="money",
        )

    class CanadaBenefits(s.SpecModel):
        """The payments of one benefit still to come to one person, in CAD, as its notice lists them."""

        person: s.Identifier = s.spec_field(description="Who is paid.")
        benefit: Literal["ccb", "ontario_child_benefit", "gst_credit", "trillium"] = s.spec_field(
            description="The Canada Child Benefit, the Ontario Child Benefit, the GST/HST credit or the Ontario Trillium Benefit."
        )
        payments: dict[s.YearMonth, s.NonNegativeMoney] = s.spec_field(
            description="Each payment, by its month.", unit="money"
        )

    class CanadaPaidAtOnce(s.SpecModel):
        """A small benefit that is one payment for the rest of a benefit year, in CAD. When the family changes, what it had for the
        months to come is taken off the new amounts."""

        person: s.Identifier = s.spec_field(description="Who is paid.")
        benefit: Literal["ccb", "ontario_child_benefit", "gst_credit", "trillium"] = s.spec_field(
            description="The benefit, as in benefits."
        )
        tax_year: s.Year = s.spec_field(description="The year of the return that set it.", unit="year")
        months: dict[s.YearMonth, s.NonNegativeMoney] = s.spec_field(
            description="What the payment, made in the first of the months, has for each of them.", unit="money"
        )

    class CanadaCarryover(s.SpecModel):
        """What a person's returns from before the run leave for later ones, in CAD (feature federal_tax)."""

        _OMIT_WHEN_NONE = ("capital_losses", "gifts", "minimum_tax")

        person: s.Identifier = s.spec_field(description="Whose returns they are.")
        capital_losses: s.NonNegativeMoney | None = s.spec_field(
            None, description="Capital losses not used yet, in full (before the inclusion rate).", unit="money"
        )
        gifts: dict[s.Year, s.NonNegativeMoney] | None = s.spec_field(
            None, description="Charitable gifts not claimed yet, by the year given.", unit="money"
        )
        minimum_tax: dict[s.Year, s.NonNegativeMoney] | None = s.spec_field(
            None, description="Minimum tax not recovered yet, by the year paid.", unit="money"
        )

    class DesignatedYears(s.SpecModel):
        """The years a person can no longer designate a home as their principal residence for (feature housing)."""

        person: s.Identifier = s.spec_field(description="Whose years they are.")
        years: list[s.Year] = s.spec_field(
            description="The years designated for homes sold before the run (Form T2091(IND)), by the person or, for a year "
            "they were married throughout, by their spouse. Each of a couple gives theirs: the spouse's entry is not "
            "read for the person."
        )

    class LastOwnHome(s.SpecModel):
        """When a person last lived in a home they owned that is not in the spec: one sold before the run (features fhsa, hbp and
        federal_tax)."""

        person: s.Identifier = s.spec_field(description="Whose home it was. Each owner of a joint one has an entry.")
        year: s.Year = s.spec_field(description="The last year they lived in it.", unit="year")

    class CanadaHousehold(s.SpecModel):
        """Canadian fields of the household (canada, at the top level)."""

        _OMIT_WHEN_NONE = ("designated_years", "last_lived_in_own_home", "benefits", "paid_at_once", "carryovers")

        earlier_returns: list[EarlierReturn] = s.spec_field(
            default_factory=list,
            description="The people's returns from before the run. The Canada Child Benefit, the GST/HST credit and the "
            "Ontario benefits are paid from July of one year to June of the next on the return of the year before. "
            "Without these nothing is paid until July of the second year.",
        )
        designated_years: list[DesignatedYears] | None = s.spec_field(
            None,
            description="The years the principal residence exemption of homes sold before the run used: no other home can "
            "have them. Unset: none.",
        )
        last_lived_in_own_home: list[LastOwnHome] | None = s.spec_field(
            None,
            description="The last year each person lived in a home they owned that was sold before the run. Read by the tests of a "
            "first-time buyer (opening an FHSA, a withdrawal from one, the Home Buyers' Plan, the home buyers' amount), the "
            "person's and their spouse's. Unset: none.",
        )
        benefits: list[CanadaBenefits] | None = s.spec_field(
            None,
            description="The benefit payments still to come on returns from before the run, in place of those figured from "
            "earlier_returns (which a later change of the family still reads). Unset: they are figured.",
        )
        paid_at_once: list[CanadaPaidAtOnce] | None = s.spec_field(
            None,
            description="Beside benefits: the small ones that are one payment for several months, made or to come.",
        )
        carryovers: list[CanadaCarryover] | None = s.spec_field(
            None, description="Capital losses, gifts and minimum tax carried to the run's first year. Unset: none."
        )

    class CanadaMarriage(s.SpecModel):
        """What Canada reads of the date of a marriage from before the run (relationships.marriages[].canada)."""

        apart_before: bool = s.spec_field(
            False,
            description="The two count apart in the time before the wedding (year and month): each has a principal residence of "
            "their own for the years before, and a marriage in the first year gives a pension the spouse's income splitting for "
            "its months only. Otherwise they are taken to have been a couple all along.",
        )

    class CanadaHomePurchase(s.SpecModel):
        """Canadian fields of a home purchase (a buy_home event's canada)."""

        municipality: str | None = s.spec_field(
            None,
            description="The municipality the home is in, for a municipal land transfer tax (Toronto's).",
        )

        first_time_buyer: bool | None = s.spec_field(
            None,
            description="The buyer qualifies as a first-time home buyer (the land transfer tax refunds).",
        )

    class CanadaJob(s.SpecModel):
        """Canadian fields of a job (jobs[].canada). Read by the feature each names; a spec that sets one is refused
        (country_data_incomplete) until that feature is filled in."""

        pension_adjustment: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The pension adjustment a year (box 52 of the T4) of the job's registered pension plan, which "
            "reduces the next year's RRSP room. Read by the rrsp feature.",
            unit="money",
        )

    class CanadaAccount(s.SpecModel):
        """Canadian fields of a registered account (accounts[].canada): what its owner had under a plan before the run. Give
        each on one account of the person. The fhsa fields go on an fhsa account (on the rrsp or rrif it became, once the
        FHSAs had to close), the hbp fields on an rrsp, spousal_rrsp or rrif account, and taken_over_birth_year on the rrif it
        is about. The account is one held at the start of the run, not one an add_account event opens. A household saved during a run has them."""

        _OMIT_WHEN_NONE = ("spouse_contributions", "recent_contributions")

        opened: s.Year | None = s.spec_field(
            None,
            description="The year the owner opened their first FHSA, for one opened before the run. Unset: it opens when the "
            "run starts, or in an add_account event. Read by the fhsa feature.",
        )
        contributed: s.NonNegativeMoney = s.spec_field(
            0,
            description="Contributions and transfers from an RRSP to the owner's FHSAs before the run that count against the "
            "lifetime limit: those within each year's limit. The rest is above_limits.",
            unit="money",
        )
        transferred_from_rrsp: s.NonNegativeMoney = s.spec_field(
            0, description="The part of contributed that was transferred from an RRSP.", unit="money"
        )
        undeducted: s.NonNegativeMoney = s.spec_field(
            0,
            description="The part of contributed that was within the limits and has not been deducted yet.",
            unit="money",
        )
        above_limits: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="What was put in above the limits of the years before the run, contributions and transfers, and is not in "
            "contributed. It uses the next years' limits, and the contributions are deducted then. Unset: the excess of a "
            "negative opening_room.",
            unit="money",
        )
        above_limits_transferred: s.NonNegativeMoney = s.spec_field(
            0, description="The part of above_limits that was transferred from an RRSP.", unit="money"
        )
        above_limits_withdrawn: s.NonNegativeMoney = s.spec_field(
            0,
            description="The part of above_limits that was withdrawn again as income. It is still deducted, but uses no more "
            "room.",
            unit="money",
        )
        carry_forward: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The FHSA carryforward in the first year's deduction limit (Schedule 15). Unset: what opening_room has "
            "above a year's limit, less restored_room.",
            unit="money",
        )
        restored_room: s.NonNegativeMoney = s.spec_field(
            0,
            description="The part of opening_room that taxable withdrawals before the run gave back. It does not raise the "
            "deduction limit.",
            unit="money",
        )
        first_qualifying_withdrawal: s.Year | None = s.spec_field(
            None, description="The year of the owner's first qualifying FHSA withdrawal, when it was before the run."
        )
        hbp_first_withdrawal: s.Year | None = s.spec_field(
            None,
            description="The year of the first withdrawal of a Home Buyers' Plan participation still being repaid. Read "
            "by the hbp feature.",
        )
        hbp_balance: s.NonNegativeMoney = s.spec_field(
            0, description="What is still to be repaid to the Home Buyers' Plan at the start of the run.", unit="money"
        )
        hbp_withdrawn: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="What was withdrawn in all. Unset: hbp_balance (nothing was repaid early). It sets the "
            "first repayment.",
            unit="money",
        )
        hbp_from_spouse: s.NonNegativeMoney = s.spec_field(
            0,
            description="The part of hbp_balance that a spouse who died left to be repaid. It is not held to the limit of what "
            "one person can withdraw.",
            unit="money",
        )
        taken_over_birth_year: s.Year | None = s.spec_field(
            None,
            description="For a rrif that the owner took over from a spouse who died: the birth year its minimum goes on by, that "
            "of the spouse who died, or the owner's when the spouse had chosen the owner's younger age. What the fund pays is "
            "then pension income at any age (the pension income amount, and pension splitting). Unset: a RRIF of the owner's "
            "own. Read by the rrif feature.",
            unit="year",
        )
        spouse_contributions: dict[s.Year, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="What the owner's spouse put into this spousal plan (or the plans it was made of) in the run's first year "
            "so far and in each of the two before, less what a withdrawal has made the spouse report since: a withdrawal within "
            "two years of it is the spouse's income (Form T2205). Read by the rrsp feature.",
            unit="money",
        )
        recent_contributions: dict[s.YearMonth, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="For an RRSP, in a year under way at the start: the contributions of the last three months, by the month "
            "that began next. A withdrawal under the Home Buyers' Plan within 89 days keeps them from being deducted. Read by the "
            "hbp feature.",
            unit="money",
        )

    class CanadaLoss(s.SpecModel):
        """A sale at a loss in the month before the start: buying the same security again denies it (a superficial loss)."""

        month: s.YearMonth = s.spec_field(description="The month of the sale.")
        sold: s.NonNegativeMoney = s.spec_field(
            description="What was sold and not bought again yet, at its price, in CAD.", unit="money"
        )
        loss: s.NonNegativeMoney = s.spec_field(description="The loss on that, in CAD.", unit="money")

    class CanadaBrokerage(s.SpecModel):
        """Canadian fields of a brokerage account (accounts[].canada). A household saved during a run has them."""

        _OMIT_WHEN_NONE = ("recent_purchases", "recent_losses")

        adjusted_cost_base: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The adjusted cost base of what the account holds, in CAD whatever the account's currency (the broker's "
            "statement, or the owner's record; for a security held in several accounts, this account's part of the average cost "
            "by value). Canada's gains are figured on it in place of the cost of the lots. Unset: the lots' cost, each at the "
            "exchange rate of the month it was acquired, or of the run's first month for one from before it. Read by the "
            "non_registered_acb feature.",
            unit="money",
        )
        recent_purchases: dict[s.YearMonth, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="What was bought of the security in the month before the start, in CAD: a sale at a loss in the first "
            "month is a superficial loss for that part.",
            unit="money",
        )
        recent_losses: list[CanadaLoss] | None = s.spec_field(
            None, description="The sales at a loss in the month before the start, for a purchase in the first month."
        )

    class CanadaPay(s.SpecModel):
        """What an employer in Canada has paid a person this year and withheld for CPP and EI, in CAD (the year-to-date column
        of the last pay stub)."""

        _OMIT_WHEN_NONE = ("wages", "cpp", "cpp_wages", "cpp2", "cpp2_wages", "ei", "ei_wages")

        employer: str = s.spec_field(description="The employer (jobs[].company).")
        wages: dict[Annotated[int, Field(ge=1, le=12)], s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="The pay that contributions are figured on, by month. Unset: that of the person's jobs there "
            "(jobs[].year_to_date); needed for a job that has ended.",
            unit="money",
        )
        cpp: s.NonNegativeMoney | None = s.spec_field(None, description="CPP contributions withheld.", unit="money")
        cpp_wages: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The pay they are the rate of: above the exemption, up to the maximum. Unset: what was withheld, over the year's rate.",
            unit="money",
        )
        cpp2: s.NonNegativeMoney | None = s.spec_field(None, description="CPP2 contributions withheld.", unit="money")
        cpp2_wages: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The pay above the first maximum that they are the rate of. Unset: what was withheld, over the year's rate.",
            unit="money",
        )
        ei: s.NonNegativeMoney | None = s.spec_field(None, description="EI premiums withheld.", unit="money")
        ei_wages: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The pay they are the rate of, up to the maximum. Unset: what was withheld, over the year's rate.",
            unit="money",
        )

    class CanadaGain(s.SpecModel):
        """A capital gain or loss of the year so far on holdings outside registered plans."""

        _OMIT_WHEN_NONE = ("country",)

        month: Annotated[int, Field(ge=1, le=12)] = s.spec_field(description="The month of the sale.", unit="month")
        amount: float = s.spec_field(description="The gain, or a loss below zero, in CAD.", unit="money")
        country: str | None = s.spec_field(None, description="The country it arises in, when it has one.")

    class CanadaYearToDate(s.SpecModel):
        """What the Canadian return and benefits of a year under way have of its months before the start, in CAD
        (people[].year_to_date.canada)."""

        _OMIT_WHEN_NONE = (
            "income_tax_withheld",
            "instalments",
            "pay",
            "pensionable_earnings",
            "lump_sums",
            "capital_gains",
            "rent_paid",
            "property_tax_paid",
            "rrsp_contributed",
            "rrsp_contributed_own",
            "rrsp_deduction_limit",
            "fhsa_contributed",
            "fhsa_transferred",
            "hbp_not_deductible",
            "hbp_not_deductible_from",
            "hbp_not_deductible_in_spouses",
            "hbp_taken_over",
            "child_care_paid",
            "children_left",
        )

        income_tax_withheld: s.NonNegativeMoney | None = s.spec_field(
            None, description="Income tax withheld from pay, pensions and withdrawals so far.", unit="money"
        )
        instalments: s.NonNegativeMoney | None = s.spec_field(
            None, description="Tax paid in instalments for the year so far.", unit="money"
        )
        pay: list[CanadaPay] | None = s.spec_field(None, description="Pay and contributions, by employer.")
        pensionable_earnings: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Earnings of the year so far for the Canada Pension Plan, where a year of earnings_history does not say "
            "it: somebody who works while the pension is paid gets a post-retirement benefit for them next January. Unset: the "
            "person's wages and business profit of the year so far.",
            unit="money",
        )
        lump_sums: dict[s.Identifier, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="Lump sums paid by a pension so far, by the id of its account: the rate withheld from the next one goes "
            "by them together.",
            unit="money",
        )
        capital_gains: list[CanadaGain] | None = s.spec_field(
            None, description="Capital gains and losses on holdings outside registered plans."
        )
        rent_paid: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Rent paid so far, for the Ontario Trillium Benefit. Unset: that of the rentals the person has, for each "
            "month.",
            unit="money",
        )
        property_tax_paid: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Property tax paid so far, for the same benefit. Unset: that of the homes the person has "
            "(housing[].year_to_date).",
            unit="money",
        )
        rrsp_contributed: dict[Annotated[int, Field(ge=1, le=12)], s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="RRSP contributions of the year by the end of each month that had one: the person's, a spouse's plan "
            "included.",
            unit="money",
        )
        rrsp_contributed_own: dict[Annotated[int, Field(ge=1, le=12)], s.NonNegativeMoney] | None = s.spec_field(
            None, description="The part of them in the person's own plans. Unset: all of it.", unit="money"
        )
        rrsp_deduction_limit: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="For somebody who died this year (relationships.final_returns): their RRSP deduction limit of the year, "
            "from the notice of assessment. A living person's is the opening_room of an RRSP.",
            unit="money",
        )
        fhsa_contributed: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Deductible FHSA contributions so far. Unset: what the person's FHSAs took in (accounts[].year_to_date), "
            "less fhsa_transferred.",
            unit="money",
        )
        fhsa_transferred: s.NonNegativeMoney | None = s.spec_field(
            None, description="Transferred from an RRSP to an FHSA so far.", unit="money"
        )
        hbp_not_deductible: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="RRSP contributions of the year that a withdrawal under the Home Buyers' Plan within 89 days keeps from "
            "being deducted.",
            unit="money",
        )
        hbp_not_deductible_from: Annotated[int, Field(ge=1, le=12)] | None = s.spec_field(
            None, description="The month of the first of them.", unit="month"
        )
        hbp_not_deductible_in_spouses: s.NonNegativeMoney | None = s.spec_field(
            None, description="The part of them made to a spouse's plan.", unit="money"
        )
        hbp_taken_over: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The part of the Home Buyers' Plan balance taken over from a spouse who died this year: no share of it "
            "is due until the next.",
            unit="money",
        )
        child_care_paid: dict[str, s.NonNegativeMoney] | None = s.spec_field(
            None,
            description="For somebody who died this year (relationships.final_returns): what the household had paid by then for the "
            "care of each child, by the child's name, in the currency of the child's parent.",
            unit="money",
        )
        children_left: list[str] | None = s.spec_field(
            None,
            description="For somebody who died this year without a spouse: the names of their children, who are on their last "
            "return, not on the heir's.",
        )

    class ConvertRrspToRrifEvent(s.EventBase):
        """Convert an RRSP to a RRIF in the event's month (feature rrif)."""

        ACTS_ON: ClassVar[str | None] = "account"

        action: Literal["convert_rrsp_to_rrif"]
        account: s.Identifier | None = s.spec_field(
            None, description="The rrsp or spousal_rrsp account to convert. Unset: every RRSP of the person."
        )

    class HbpWithdrawalEvent(s.EventBase):
        """Withdraw from an RRSP under the Home Buyers' Plan (feature hbp): untaxed, and repaid over fifteen years. The money is
        in the bank when the event is over: date it before the buy_home event."""

        action: Literal["hbp_withdrawal"]
        account: s.Identifier = s.spec_field(description="The rrsp or spousal_rrsp account withdrawn from.")
        amount: s.NonNegativeMoney = s.spec_field(description="The amount withdrawn.", unit="money")
        home: s.Identifier = s.spec_field(
            description="The qualifying home (the id of the home a buy_home event of the person or their spouse buys)."
        )

    class FhsaWithdrawalEvent(s.EventBase):
        """Withdraw from an FHSA (feature fhsa): untaxed for a first home, else income with tax withheld. The money is in the
        bank when the event is over: date it before the buy_home event."""

        action: Literal["fhsa_withdrawal"]
        account: s.Identifier = s.spec_field(description="The fhsa account withdrawn from.")
        amount: s.NonNegativeMoney | None = s.spec_field(
            None, description="The amount withdrawn, before tax. Unset: all of it.", unit="money"
        )
        home: s.Identifier | None = s.spec_field(
            None,
            description="The qualifying home (the id of the home a buy_home event of the person or their spouse buys). "
            "Unset: the withdrawal is taxable.",
        )

    class FhsaTransferEvent(s.EventBase):
        """Move money directly between an FHSA and another registered account of the person (feature fhsa), untaxed: an FHSA to an
        RRSP, a RRIF or another FHSA uses no room, and an RRSP to an FHSA uses FHSA room and gives no deduction."""

        action: Literal["fhsa_transfer"]
        account: s.Identifier = s.spec_field(description="The account the money leaves: an fhsa or an rrsp.")
        to: s.Identifier = s.spec_field(
            description="The account it goes to: an rrsp, rrif or fhsa from an fhsa, an fhsa from an rrsp."
        )
        amount: s.NonNegativeMoney | None = s.spec_field(
            None, description="The amount moved. Unset: all of it.", unit="money"
        )

    return CASpecModels(
        CanadaCPP,
        CanadaOAS,
        PensionSplitElection,
        RrifSpouseAgeElection,
        HbpRepaymentElection,
        FhsaDeductionElection,
        EarlierReturn,
        DesignatedYears,
        LastOwnHome,
        CanadaHousehold,
        CanadaMarriage,
        CanadaHomePurchase,
        CanadaJob,
        CanadaAccount,
        CanadaBrokerage,
        CanadaBenefits,
        CanadaPaidAtOnce,
        CanadaCarryover,
        CanadaLoss,
        CanadaPay,
        CanadaGain,
        CanadaYearToDate,
        ConvertRrspToRrifEvent,
        HbpWithdrawalEvent,
        FhsaWithdrawalEvent,
        FhsaTransferEvent,
    )
