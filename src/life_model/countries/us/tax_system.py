# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. tax system (Plan 37-D1): today's federal and state return behind the neutral protocol.

:class:`USTaxSystem` is the U.S. pack's ``Country.tax_system``. For now :meth:`USTaxSystem.compute` is a
wrapper: a U.S. :class:`~life_model.tax_system.FilingUnit` carries the engine's
:class:`~life_model.people.tax_unit.TaxUnit` as its ``state`` (:meth:`USTaxSystem.filing_unit`), and the
return is the one the unit's December settlement figures (``TaxUnit.get_income_taxes_due``, the Form 2210
of a unit that pays as it goes, ``build_tax_return``). Plan 37.3 moves the return code into a U.S. filing
unit, builds the filing units here and routes the engine through the coordinator; until then nothing in
the simulation calls this module.

``compute`` reads the unit's ledgers as they stand and records nothing. Like ``get_income_taxes_due``, it
re-records the taxable share of Social Security for the income it taxes (hypothetical additions
included), so a caller previewing a hypothetical computes again without one afterwards, as the
waterfall does today. It does not net capital gains and losses: that is a settlement step.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...tax.income import IncomeType
from ...tax.return_record import TaxReturn, build_tax_return
from ...tax.tax import TaxesDue
from ...tax_system import (
    Disposition,
    FilingUnit,
    Gain,
    Instalment,
    PayrollItem,
    Segment,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
)
from .calendar import US_TAX_CALENDAR

if TYPE_CHECKING:
    from ...people.tax_unit import TaxUnit

__all__ = ["HYPOTHETICAL_KEYWORDS", "US_TAX_SYSTEM", "USReturn", "USTaxSystem"]

#: The income types a hypothetical addition may have, and the ``TaxUnit.get_income_taxes_due`` keyword
#: each one adds to: a pre-tax draw's taxable amount, and a sale's long- and short-term gains.
HYPOTHETICAL_KEYWORDS: dict[IncomeType, str] = {
    IncomeType.PRETAX_DISTRIBUTION: "additional_income",
    IncomeType.LONG_TERM_CAPITAL_GAIN: "additional_preferential",
    IncomeType.SHORT_TERM_CAPITAL_GAIN: "additional_short_term",
}


@dataclass(frozen=True)
class USReturn:
    """The U.S. figures behind one :class:`~life_model.tax_system.TaxResult`.

    * ``taxes``: the unit's ``TaxesDue`` (with the Form 2210 penalty in ``estimated_tax_penalty``).
    * ``payments``: the year's payments toward the return (``TaxUnit._payments_summary``).
    * ``tax_return``: the year's :class:`~life_model.tax.return_record.TaxReturn`, or None for a computation
      with hypothetical additions (a return records the ledger, which does not hold them).
    """

    taxes: TaxesDue
    payments: dict[str, Any]
    tax_return: TaxReturn | None


class USTaxSystem(TaxSystemDefaults):
    """The United States federal and state income tax, with payroll tax settled on the return."""

    country = "US"
    currency = "USD"
    calendar = US_TAX_CALENDAR

    # ----------------------------------------------------------------------------------------------
    # Filing units
    # ----------------------------------------------------------------------------------------------

    def filing_unit(self, tax_unit: "TaxUnit") -> FilingUnit:
        """The :class:`~life_model.tax_system.FilingUnit` for the engine's ``tax_unit`` this year.

        ``kind`` is the unit's filing status in lowercase (``"married_filing_jointly"``) and ``state`` is
        ``tax_unit`` itself. Until Plan 37.3 a U.S. filing unit wraps the engine's ``TaxUnit``.
        """
        return FilingUnit(
            system=self.country,
            year=tax_unit.members[0].model.year,
            members=tuple(tax_unit.members),
            kind=tax_unit.filing_status.name.lower(),
            state=tax_unit,
        )

    def filing_units(self, people: Any, year: int, household: Any) -> list[FilingUnit]:
        raise NotImplementedError("USTaxSystem.filing_units arrives with the filing-unit split (Plan 37.3)")

    def connections(self, person: Any, year: int) -> list[Segment]:
        raise NotImplementedError(
            "USTaxSystem.connections needs the residence and citizenship accessors (Plan 36.5); it arrives in Plan 37.3"
        )

    # ----------------------------------------------------------------------------------------------
    # The return
    # ----------------------------------------------------------------------------------------------

    def compute(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> TaxResult:
        """``unit``'s return for ``year`` (the model's current year) as a neutral result in dollars.

        ``detail`` is the year's ``TaxReturn``, None with hypothetical additions. See :meth:`result` for the
        field mapping.
        """
        return self.result(unit, self.us_return(unit, year, inputs))

    def us_return(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> USReturn:
        """The U.S. figures :meth:`compute` summarizes: today's ``get_income_taxes_due`` and, without
        hypothetical additions, the year's payments, Form 2210 and ``TaxReturn``, as December settlement
        figures them for a return built now.

        ``inputs.hypothetical`` entries are summed by income type onto ``get_income_taxes_due``'s
        keywords (:data:`HYPOTHETICAL_KEYWORDS`). Each entry's member must be on the return; the
        early-withdrawal penalty of a hypothetical pre-tax draw is split across members in the order the
        waterfall draws, as today. With hypothetical additions there is no Form 2210 (the waterfall's
        previews have none) and no ``TaxReturn``.
        """
        tax_unit = self._tax_unit(unit, year)
        if inputs.foreign_tax:
            raise NotImplementedError("the U.S. foreign tax credit is not modeled yet (Plan 40)")
        if inputs.elections:
            raise NotImplementedError("U.S. elections come from the filing units (Plan 37.3)")
        additions = self._additions(tax_unit, inputs)
        taxes = tax_unit.get_income_taxes_due(**additions)
        if additions:
            return USReturn(taxes, tax_unit._payments_summary(taxes, None), None)
        if tax_unit.pays_during_year:
            _, estimated_q4, form2210 = tax_unit._estimated_tax_figures(taxes)
            taxes.estimated_tax_penalty = form2210.penalty
            payments = tax_unit._payments_summary(taxes, form2210, estimated_q4)
        else:
            payments = tax_unit._payments_summary(taxes, None)
        return USReturn(taxes, payments, build_tax_return(tax_unit, taxes, payments))

    def result(self, unit: FilingUnit, figures: USReturn) -> TaxResult:
        """The neutral :class:`~life_model.tax_system.TaxResult` for ``figures``, ``unit``'s U.S. figures.

        * ``income_tax_national``: federal income tax before credits (regular tax, Form 8814 tax, AMT and
          the excess advance premium tax credit repaid): ``TaxesDue.federal`` less the additional taxes.
        * ``income_tax_regional``: the state income tax.
        * ``payroll_employee``: Social Security, Medicare (with the Additional Medicare Tax) and
          self-employment tax. The model's return settles all payroll tax, and ``withheld`` includes what
          the employers withheld of it.
        * ``credits_nonrefundable_used`` / ``credits_refundable``: the credits applied (no foreign tax credit).
        * ``other_taxes``: the net investment income tax and the additional taxes on distributions
          (early-withdrawal and similar penalties).
        * ``total``: ``TaxesDue.total``, exactly the float the waterfall sizes against; it leaves out the
          Form 2210 penalty, which is paid with the balance due.
        * ``withheld``: federal and state income tax, Social Security and Medicare withheld.
        * ``instalments_paid``: the estimated payments toward the year (with the January installment
          settlement decides).
        * ``balance_due``: ``total`` plus the Form 2210 penalty, less ``withheld`` and ``instalments_paid``.
        * ``marginal_rate``: the rate of the last taxable ordinary dollar, in percent (as ``TaxReturn``).
        * ``by_member``: each member's dollars of ``total``, split by their share of the return's income as
          the frames split income taxes.
        * ``detail``: the ``TaxReturn``.

        The components add up to ``total`` to within floating-point rounding; ``total`` is authoritative.
        """
        taxes, payments = figures.taxes, figures.payments
        tax_unit = unit.state
        total = taxes.total
        withheld = (
            payments["federal_income_tax_withheld"]
            + payments["social_security_withheld"]
            + payments["medicare_withheld"]
            + payments["state_withheld"]
        )
        instalments = payments["estimated_tax_payments"]
        if len(tax_unit.members) > 1:
            shares = tax_unit._member_shares()
        else:
            shares = {tax_unit.members[0].unique_id: 1.0}
        reached = [row for row in taxes.ordinary_brackets if row[3] > 0]
        return TaxResult(
            system=self.country,
            year=unit.year,
            currency=self.currency,
            income_tax_national=taxes.federal - taxes.penalties,
            income_tax_regional=taxes.state,
            payroll_employee=taxes.ss + taxes.medicare + taxes.se_tax,
            credits_nonrefundable_used=taxes.nonrefundable_credits,
            credits_refundable=taxes.refundable_credits,
            foreign_tax_credit=0.0,
            other_taxes=taxes.niit + taxes.penalties,
            total=total,
            withheld=withheld,
            instalments_paid=instalments,
            balance_due=total + taxes.estimated_tax_penalty - withheld - instalments,
            marginal_rate=reached[-1][2] if reached else 0.0,
            by_member={uid: share * total for uid, share in shares.items()},
            detail=figures.tax_return,
        )

    def _tax_unit(self, unit: FilingUnit, year: int) -> "TaxUnit":
        if unit.system != self.country:
            raise ValueError(f"USTaxSystem cannot compute a {unit.system!r} filing unit")
        tax_unit = unit.state
        if tax_unit is None or not hasattr(tax_unit, "get_income_taxes_due"):
            raise TypeError("a U.S. filing unit's state must be the engine's TaxUnit (USTaxSystem.filing_unit)")
        current = tax_unit.members[0].model.year
        if not year == unit.year == current:
            raise ValueError(
                f"USTaxSystem computes the model's current year ({current}), not {year} (filing unit for {unit.year})"
            )
        return tax_unit

    @staticmethod
    def _additions(tax_unit: "TaxUnit", inputs: TaxInputs) -> dict[str, float]:
        """``inputs.hypothetical`` as ``get_income_taxes_due`` keywords (only those given)."""
        additions: dict[str, float] = {}
        for member, entry in inputs.hypothetical:
            if not any(member is m for m in tax_unit.members):
                raise ValueError(f"hypothetical income for {member!r}, who is not on this return")
            keyword = HYPOTHETICAL_KEYWORDS.get(entry.income_type)
            if keyword is None:
                raise NotImplementedError(
                    f"USTaxSystem.compute previews only {sorted(t.value for t in HYPOTHETICAL_KEYWORDS)} "
                    f"income, not {entry.income_type.value!r} (Plan 37.3)"
                )
            additions[keyword] = additions.get(keyword, 0.0) + entry.amount
        return additions

    # ----------------------------------------------------------------------------------------------
    # Later tasks
    # ----------------------------------------------------------------------------------------------

    def treatment(self, kind: str, person: Any, year: int) -> Any:
        raise NotImplementedError("account treatments arrive in Plan 38")

    def capital_gain(self, disposition: Disposition, person: Any) -> Gain:
        raise NotImplementedError("capital gains through the tax system arrive in Plan 38 (Plan 35 D8)")

    def payroll(self, job: Any, pay: Any) -> list[PayrollItem]:
        raise NotImplementedError("payroll through the tax system arrives in Plan 37.4")

    def withholding(self, job: Any, pay: Any) -> float:
        raise NotImplementedError("withholding through the tax system arrives in Plan 37.4")

    def instalments(self, unit: FilingUnit, year: int, prior: TaxResult | None) -> list[Instalment]:
        raise NotImplementedError("estimated payments through the tax system arrive in Plan 37.4")


#: The U.S. pack's tax system.
US_TAX_SYSTEM = USTaxSystem()
