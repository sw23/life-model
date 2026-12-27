# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canada's public pensions: the Canada Pension Plan (``ca_cpp``) and Old Age Security (``ca_oas``).

Both are :class:`~life_model.public_pension.PublicPension` programs paid in CAD through the generic
``PublicPensionClaim``.

* **CPP** is a coverage pension: its record is a :class:`~life_model.public_pension.CoverageRecord` of pensionable
  earnings (with contribution months), which jobs in Canada write through the tax system's payroll items. The
  benefit rules (the statement estimate, the formula, the early and late adjustments, survivors, indexation) are
  the ``cpp`` feature's.
* **OAS** is a residence pension: its record is a :class:`~life_model.public_pension.ResidenceRecord` of years
  lived in Canada, with the years before the run (``Person.prior_residence``) as ``prior_years``. Its record and
  benefit rules are the ``oas`` feature's; the recovery tax is figured on the return (the ``federal_tax`` part).

Each method that needs a rule raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until its
feature is filled in.
"""

from typing import Any

from ...public_pension import CoverageRecord, PublicPensionDefaults
from .features import missing

__all__ = ["CA_CPP", "CA_OAS", "CanadaPensionPlan", "OldAgeSecurity"]


class _MissingRules(PublicPensionDefaults):
    """The protocol's rule methods, each raising until the program's ``feature`` is filled in."""

    feature: str

    def eligible(self, person: Any, year: int) -> bool:
        raise missing(self.feature)

    def claim_range(self, person: Any) -> tuple[float, float]:
        raise missing(self.feature)

    def claim_ages(self, config: Any) -> tuple[float, float] | None:
        raise missing(self.feature)

    def adjustment(self, claim: Any) -> float:
        raise missing(self.feature)

    def benefit(self, claim: Any) -> float:
        raise missing(self.feature)

    def spousal(self, claim: Any) -> float:
        raise missing(self.feature)

    def survivor(self, deceased: Any) -> float:
        raise missing(self.feature)

    def indexation(self, year: int, currency: str | None = None, *, model: Any = None) -> float:
        raise missing(self.feature)


class CanadaPensionPlan(_MissingRules):
    """The Canada Pension Plan (see the module docstring)."""

    program = "ca_cpp"
    country = "CA"
    currency = "CAD"
    name = "Canada Pension Plan"
    feature = "cpp"

    def new_record(self, person: Any) -> CoverageRecord:
        """A coverage record of pensionable earnings by year (its yearly cap is the ``cpp`` feature's)."""
        return CoverageRecord(self.program, self.country)


class OldAgeSecurity(_MissingRules):
    """Old Age Security (see the module docstring)."""

    program = "ca_oas"
    country = "CA"
    currency = "CAD"
    name = "Old Age Security"
    feature = "oas"

    def new_record(self, person: Any) -> Any:
        """The residence record (from the age residence starts counting, plus the years before the run).

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``oas`` feature is filled
        in."""
        raise missing(self.feature)


#: The Canada Pension Plan.
CA_CPP = CanadaPensionPlan()
#: Old Age Security.
CA_OAS = OldAgeSecurity()
