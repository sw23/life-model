# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Actual records for a simulated year: what the household's real documents say.

``HouseholdSpec.actuals`` maps a tax year to an :class:`ActualRecords`: the tax documents of the year, representative
paystubs, year-end statement balances and a few spending totals. The builder ignores them; ``life-model reconcile``
compares them with the simulated year, and the backtest scores the balances. Real documents belong in ``my-models/``
(git-ignored), never in a tracked file.

A tax document is a country's: its spec fragment supplies the models (``SpecFragment.documents``, discriminated by
``form``), and its reconciler (``Country.reconciler``) reads them. The U.S. ones are in
:mod:`life_model.countries.us.reconcile.actuals`.
"""

from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from .schema import Identifier, NonNegativeMoney, SpecModel, spec_field

#: Every country's tax document, discriminated by ``form`` (set when the schema assembles the fragments).
Document: Any = None


class Paystub(SpecModel):
    """A representative paystub, converted to monthly amounts."""

    person: Identifier | None = spec_field(None, description="Employee's person id.")
    employer: str | None = spec_field(None, description="Employer name.")
    gross_monthly: NonNegativeMoney | None = spec_field(None, description="Gross pay.", unit="money/month")
    pretax_deductions_monthly: dict[str, NonNegativeMoney] = spec_field(
        default_factory=dict,
        description="Pre-tax deductions by name: 401k, roth_401k, health, dental_vision, hsa, fsa, dependent_care_fsa, "
        "commuter.",
        unit="money/month",
    )
    federal_withholding_monthly: NonNegativeMoney | None = spec_field(
        None, description="Federal withholding.", unit="money/month"
    )
    net_monthly: NonNegativeMoney | None = spec_field(None, description="Net pay.", unit="money/month")


class SpendingActuals(SpecModel):
    """Year totals from bank/card statements, for calibration against the model's assumptions."""

    living_annual: NonNegativeMoney | None = spec_field(None, description="Living spending.", unit="money/year")
    medical_out_of_pocket_annual: NonNegativeMoney | None = spec_field(
        None, description="Out-of-pocket medical.", unit="money/year"
    )
    medicare_premiums_annual: NonNegativeMoney | None = spec_field(
        None, description="Medicare premiums.", unit="money/year"
    )
    dependent_costs_annual: NonNegativeMoney | None = spec_field(
        None, description="Child and dependent costs.", unit="money/year"
    )
    housing_annual: NonNegativeMoney | None = spec_field(
        None, description="Rent / mortgage / property costs.", unit="money/year"
    )


class ActualRecords(SpecModel):
    """What the household's documents say about one tax year (``actuals[year]``)."""

    documents: list["Document"] = spec_field(
        default_factory=list,
        description="The year's tax documents, discriminated by 'form': each filed return and the forms behind it.",
    )
    paystub: list[Paystub] = spec_field(default_factory=list, description="Representative paystubs.")
    balances: dict[Identifier, NonNegativeMoney] = spec_field(
        default_factory=dict,
        description="Year-end (December 31) statement balances by spec account or debt id (debts as positive balances).",
        unit="money",
    )
    spending: SpendingActuals | None = spec_field(None, description="Spending totals for calibration.")
    notes: str | None = spec_field(None, description="Free text.")

    @model_validator(mode="before")
    @classmethod
    def _current_format(cls, data: Any) -> Any:
        """Refuse records of an earlier format, saying how to migrate them (:mod:`life_model.spec.migrate`)."""
        from .migrate import outdated_records

        reason = outdated_records(data)
        if reason is not None:
            raise PydanticCustomError("outdated_spec", "{reason}", {"reason": reason})
        return data

    @field_validator("documents", mode="before")
    @classmethod
    def _form_as_text(cls, value: Any) -> Any:
        """A form named by a number (``form: 1040``) is read by YAML as one."""
        if not isinstance(value, list):
            return value
        return [
            {**item, "form": str(item["form"])}
            if isinstance(item, dict) and isinstance(item.get("form"), int)
            else item
            for item in value
        ]


#: ``HouseholdSpec.actuals`` value type: tax year -> records.
ActualsByYear = dict[Annotated[int, Field(ge=1900, le=2200)], ActualRecords]
