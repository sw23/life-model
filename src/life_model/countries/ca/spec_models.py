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
    ChildBenefitRecipient: Any
    DesignatedYears: Any
    LastOwnHome: Any
    CanadaHousehold: Any
    CanadaHomePurchase: Any
    CanadaJob: Any
    CanadaAccount: Any
    CanadaBrokerage: Any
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

        VALUE_FIELD = "share_pct"

        election: Literal["pension_split"]
        share_pct: PensionSplit = s.spec_field(
            description="auto (the split, in whole percent, that gives the couple the lowest tax), none, or the "
            "percent of eligible pension income to split (0 to 50).",
            unit="percent",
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
        gst_credit and trillium), in CAD."""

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

    class ChildBenefitRecipient(s.SpecModel):
        """The one of a couple who is primarily responsible for the care and upbringing of the children (feature ccb)."""

        person: s.Identifier = s.spec_field(description="Who it is.")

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

        _OMIT_WHEN_NONE = ("child_benefit_recipients", "designated_years", "last_lived_in_own_home")

        earlier_returns: list[EarlierReturn] = s.spec_field(
            default_factory=list,
            description="The people's returns from before the run. The Canada Child Benefit, the GST/HST credit and the "
            "Ontario benefits are paid from July of one year to June of the next on the return of the year before. "
            "Without these nothing is paid until July of the second year.",
        )
        child_benefit_recipients: list[ChildBenefitRecipient] | None = s.spec_field(
            None,
            description="Who of a couple is paid the Canada Child Benefit and the Ontario Child Benefit, one entry for each couple. "
            "Unset: the mother, when exactly one of the two is female (people[].gender), as the CRA presumes; else the first "
            "spouse of the marriage. The amounts are the same.",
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
            description="The part of hbp_balance that a spouse who died left to be repaid, at most what one person can "
            "withdraw.",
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

    class CanadaBrokerage(s.SpecModel):
        """Canadian fields of a brokerage account (accounts[].canada). A household saved during a run has them."""

        adjusted_cost_base: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The adjusted cost base of what the account holds, in CAD whatever the account's currency (the broker's "
            "statement, or the owner's record; for a security held in several accounts, this account's part of the average cost "
            "by value). Canada's gains are figured on it in place of the cost of the lots. Unset: the lots' cost, each at the "
            "exchange rate of the month it was acquired, or of the run's first month for one from before it. Read by the "
            "non_registered_acb feature.",
            unit="money",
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
        ChildBenefitRecipient,
        DesignatedYears,
        LastOwnHome,
        CanadaHousehold,
        CanadaHomePurchase,
        CanadaJob,
        CanadaAccount,
        CanadaBrokerage,
        ConvertRrspToRrifEvent,
        HbpWithdrawalEvent,
        FhsaWithdrawalEvent,
        FhsaTransferEvent,
    )
