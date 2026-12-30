# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian spec models: the public pension entries, the tax election, the blocks on homes and jobs, and the
Canadian events.

They declare the *shape* of a Canadian household's inputs. Each field and event says which feature reads it; the
validator refuses a spec that uses a field or event whose feature is not filled in (``country_data_incomplete``).
A feature may rename a field or add one within its own part of the block; regenerate ``docs/household-spec.md``
after a change (``scripts/generate_household_spec_docs.py``).

The models derive from the spec schema's classes, and the schema assembles every pack's fragment while it is first
imported, so they are built by :func:`models` the first time the fragment is asked for (from inside the schema's
import, or after it), never at this module's import. Read them as ``models().CanadaCPP``.
"""

from functools import cache
from typing import Annotated, Any, Literal, NamedTuple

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
    CanadaHome: Any
    CanadaHomePurchase: Any
    CanadaJob: Any
    ConvertRrspToRrifEvent: Any
    HbpWithdrawalEvent: Any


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
        )

    class PensionSplitElection(s.ElectionBase):
        """Split eligible pension income with a spouse (Form T1032). Made by the spouse who received the pension.
        Without it the split is auto. Read by the federal_tax feature."""

        VALUE_FIELD = "share"

        election: Literal["pension_split"]
        share: PensionSplit = s.spec_field(
            description="auto (the split, in whole percent, that gives the couple the lowest tax), none, or the "
            "percent of eligible pension income to split (0 to 50)."
        )

    class RrifSpouseAgeElection(s.ElectionBase):
        """Figure the minimum withdrawals of the person's RRIFs on their spouse's age, when the spouse is younger. In law
        the choice is made when a RRIF is set up and is final. Read by the rrif feature."""

        election: Literal["rrif_spouse_age"]

    class CanadaHome(s.SpecModel):
        """Canadian fields of a home (housing[].canada, and a buy_home event's home.canada). They describe the home; the
        land transfer tax on a purchase reads the municipality of the event's own canada block."""

        municipality: str | None = s.spec_field(
            None,
            description="The municipality the home is in (a record: a buy_home event's canada.municipality is what a "
            "municipal land transfer tax reads).",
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

    class ConvertRrspToRrifEvent(s.EventBase):
        """Convert an RRSP to a RRIF in the event's month (feature rrif)."""

        action: Literal["convert_rrsp_to_rrif"]
        account: s.Identifier | None = s.spec_field(
            None, description="The rrsp or spousal_rrsp account to convert. Unset: every RRSP of the person."
        )

    class HbpWithdrawalEvent(s.EventBase):
        """Withdraw from an RRSP under the Home Buyers' Plan (feature hbp)."""

        action: Literal["hbp_withdrawal"]
        account: s.Identifier = s.spec_field(description="The rrsp or spousal_rrsp account withdrawn from.")
        amount: s.NonNegativeMoney = s.spec_field(description="The amount withdrawn.", unit="money")
        home: s.Identifier | None = s.spec_field(
            None, description="The qualifying home (the id of the home a buy_home event buys)."
        )

    return CASpecModels(
        CanadaCPP,
        CanadaOAS,
        PensionSplitElection,
        RrifSpouseAgeElection,
        CanadaHome,
        CanadaHomePurchase,
        CanadaJob,
        ConvertRrspToRrifEvent,
        HbpWithdrawalEvent,
    )
