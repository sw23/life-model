# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian spec models: the residence entry, the ``people[].canada`` block and the Canadian events.

They declare the *shape* of a Canadian household's inputs. Each field and event says which feature reads it; the
validator refuses a spec that uses a field or event whose feature is not filled in (``country_data_incomplete``).
A feature may rename a field or add one within its own part of the block; regenerate ``docs/household-spec.md``
after a change (``scripts/generate_household_spec_docs.py``).

The models derive from the spec schema's classes, and the schema assembles every pack's fragment while it is first
imported, so they are built by :func:`models` the first time the fragment is asked for (from inside the schema's
import, or after it), never at this module's import. Read them as ``models().CanadaPerson``.
"""

from functools import cache
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import Field

__all__ = ["CASpecModels", "PensionSplit", "models"]

#: A pension-split election: ``auto``, ``none``, or the percent of eligible pension income to split (0 to 50).
PensionSplit = Literal["auto", "none"] | Annotated[float, Field(ge=0, le=50)]


class CASpecModels(NamedTuple):
    """The Canadian spec models, by name."""

    CAResidence: Any
    CanadaCPP: Any
    CanadaOAS: Any
    CanadaPerson: Any
    CanadaHome: Any
    CanadaJob: Any
    ConvertRrspToRrifEvent: Any
    HbpWithdrawalEvent: Any


@cache
def models() -> CASpecModels:
    """The Canadian spec models (built once)."""
    from ...spec import schema as s

    class CAResidence(s.ResidenceEntry):
        """A residence in Canada: {from: YYYY-MM, country: CA, province: XX}."""

        country: Literal["CA"] = s.spec_field(description="Canada.")
        province: str | None = s.spec_field(
            None,
            description="Two-letter province or territory code. Any of the 13 validates, but a Canadian residence "
            "needs a province with a tax pack: Ontario (ON).",
        )

    class CanadaCPP(s.SpecModel):
        """The person's Canada Pension Plan statement (feature cpp)."""

        statement_at_65_monthly: s.NonNegativeMoney = s.spec_field(
            description="The CPP retirement pension at 65 on the person's Statement of Contributions (My Service "
            "Canada Account). Read by the cpp feature.",
            unit="money/month",
        )

    class CanadaOAS(s.SpecModel):
        """The person's Old Age Security residence before the run (feature oas)."""

        residence_years_before_run: float = s.spec_field(
            description="Years lived in Canada after age 18 before the first simulated month (OAS counts residence "
            "years). Read by the oas feature.",
            unit="years",
            ge=0,
        )

    class CanadaPerson(s.SpecModel):
        """Canadian fields of a person (people[].canada). Each is read by the feature it names; a spec that sets one
        is refused (country_data_incomplete) until that feature is filled in."""

        cpp: CanadaCPP | None = s.spec_field(None, description="The CPP statement. Read by the cpp feature.")
        oas: CanadaOAS | None = s.spec_field(None, description="OAS residence before the run. Read by the oas feature.")
        tfsa_room: float | None = s.spec_field(
            None,
            description="Unused TFSA contribution room at January 1 of the first simulated year, from CRA My Account "
            "(negative for an over-contribution). Unset: figured from the person's history. Read by the tfsa "
            "feature.",
            unit="money",
        )
        rrsp_room: float | None = s.spec_field(
            None,
            description="The RRSP deduction limit for the first simulated year, from the latest Notice of Assessment "
            "(negative for an over-contribution). Unset: figured from the person's history. Read by the rrsp "
            "feature.",
            unit="money",
        )
        pension_split: PensionSplit | None = s.spec_field(
            None,
            description="The pension income splitting election with a spouse: auto (the split, in whole percent, "
            "that gives the couple the lowest tax), none, or the percent of eligible pension income to split (0 to "
            "50). Unset: auto. Read by the federal_tax feature.",
        )

    class CanadaHome(s.SpecModel):
        """Canadian fields of a home (housing[].canada, and a buy_home event's home.canada). Read by the housing
        feature; a spec that sets one is refused (country_data_incomplete) until it is filled in."""

        first_time_buyer: bool | None = s.spec_field(
            None,
            description="The buyer qualifies as a first-time home buyer (the land transfer tax refunds). Read by the "
            "housing feature.",
        )
        municipality: str | None = s.spec_field(
            None,
            description="The municipality the home is in, for a municipal land transfer tax (Toronto's). Read by the "
            "housing feature.",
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
        CAResidence,
        CanadaCPP,
        CanadaOAS,
        CanadaPerson,
        CanadaHome,
        CanadaJob,
        ConvertRrspToRrifEvent,
        HbpWithdrawalEvent,
    )
