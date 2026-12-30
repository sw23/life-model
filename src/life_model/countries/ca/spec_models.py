# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian spec models: the public pension entries, the tax election, the blocks on the household, homes and jobs, and the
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
from typing import Annotated, Any, ClassVar, Literal, NamedTuple

from pydantic import Field

__all__ = ["CASpecModels", "PensionSplit", "models"]

#: A pension-split election: ``auto``, ``none``, or the percent of eligible pension income to split (0 to 50).
PensionSplit = Literal["auto", "none"] | Annotated[float, Field(ge=0, le=50)]


class CASpecModels(NamedTuple):
    """The Canadian spec models, by name."""

    CanadaCPP: Any
    PensionSplitElection: Any
    RrifSpouseAgeElection: Any
    EarlierReturn: Any
    CanadaHousehold: Any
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
        """The person's standing in the Canada Pension Plan (feature cpp)."""

        program: Literal["ca_cpp"]
        statement_at_65_monthly: s.NonNegativeMoney = s.spec_field(
            description="The CPP retirement pension at 65 on the person's Statement of Contributions (My Service "
            "Canada Account). Read by the cpp feature.",
            unit="money/month",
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

    class CanadaHousehold(s.SpecModel):
        """Canadian fields of the household (canada, at the top level)."""

        earlier_returns: list[EarlierReturn] = s.spec_field(
            default_factory=list,
            description="The people's returns from before the run. The Canada Child Benefit, the GST/HST credit and the "
            "Ontario benefits are paid from July of one year to June of the next on the return of the year before. "
            "Without these nothing is paid until July of the second year.",
        )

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

        ACTS_ON: ClassVar[str | None] = "account"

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
        PensionSplitElection,
        RrifSpouseAgeElection,
        EarlierReturn,
        CanadaHousehold,
        CanadaHome,
        CanadaHomePurchase,
        CanadaJob,
        ConvertRrspToRrifEvent,
        HbpWithdrawalEvent,
    )
