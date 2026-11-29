# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. tax system (Plan 37-D1): the federal and state return behind the neutral protocol.

:class:`USTaxSystem` is the U.S. pack's ``Country.tax_system``. It says whom the U.S. taxes
(:meth:`USTaxSystem.connections`), groups them into returns with their filing statuses
(:meth:`USTaxSystem.filing_units`), and a U.S. :class:`~life_model.tax_system.FilingUnit` carries a
:class:`~life_model.countries.us.filing_unit.USFilingUnit` as its ``state``, which figures the return
(``USFilingUnit.get_income_taxes_due``, the Form 2210 of a unit that pays as it goes, ``build_tax_return``).
The engine reaches it through each payment unit's :class:`~life_model.tax_coordinator.TaxCoordinator`.

``compute`` and ``preview`` read the unit's ledgers as they stand and record nothing. Like
``get_income_taxes_due``, they re-record the taxable share of Social Security for the income they tax
(hypothetical additions included), so a caller previewing a hypothetical computes again without one
afterwards, as the waterfall does. ``compute`` does not net capital gains and losses: that is a settlement
step (:meth:`USTaxSystem.realize_gains`); ``preview`` of a sale nets the previewed gains as settlement will.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...tax.income import IncomeType
from ...tax.return_record import TaxReturn, build_tax_return
from ...tax.tax import TaxesDue
from ...tax_system import (
    NONRESIDENT,
    RESIDENT,
    Disposition,
    FilingUnit,
    Gain,
    Instalment,
    PayrollItem,
    Segment,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
    YearEndSettlement,
)
from .calendar import US_TAX_CALENDAR

if TYPE_CHECKING:
    from .filing_unit import USFilingUnit

__all__ = ["HYPOTHETICAL_KEYWORDS", "US_TAX_SYSTEM", "USReturn", "USTaxSystem"]

#: The income types a hypothetical addition may have, and the ``USFilingUnit.get_income_taxes_due`` keyword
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
    * ``payments``: the year's payments toward the return (``USFilingUnit._payments_summary``).
    * ``tax_return``: the year's :class:`~life_model.tax.return_record.TaxReturn`, or None for a computation
      with hypothetical additions (a return records the ledger, which does not hold them).
    """

    taxes: TaxesDue
    payments: dict[str, Any]
    tax_return: TaxReturn | None


#: The hypothetical income types of a previewed sale (``USFilingUnit.taxes_with_sale``).
_SALE_TYPES = (IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN)

#: The citizenship kinds the U.S. taxes on worldwide income wherever the person lives.
_US_PERSON_KINDS = ("citizen", "permanent_resident")


class USTaxSystem(TaxSystemDefaults):
    """The United States federal and state income tax, with payroll tax settled on the return."""

    country = "US"
    currency = "USD"
    calendar = US_TAX_CALENDAR

    # ----------------------------------------------------------------------------------------------
    # Who the U.S. taxes, and their returns
    # ----------------------------------------------------------------------------------------------

    def connections(self, person: Any, year: int) -> list[Segment]:
        """The months of ``year`` the U.S. taxes ``person``.

        A U.S. citizen or permanent resident (in that month) is ``RESIDENT``: taxed on worldwide income. Plan 40B
        tags the months such a person lives abroad ``CITIZEN_ABROAD``; until then they are ``RESIDENT`` too,
        as the return has always taxed them. Anyone else is ``RESIDENT`` in the months they live in the U.S.
        and ``NONRESIDENT`` (taxed on U.S.-source income only) otherwise. A person without a residence
        timeline is a full-year resident.
        """
        if not hasattr(person, "residence_at"):
            return [Segment(RESIDENT)]
        citizenships = [c for c in getattr(person, "citizenships", ()) if c.country == self.country]
        kinds = []
        for month in range(1, 13):
            if (
                any(c.kind in _US_PERSON_KINDS and c.held_at(year, month) for c in citizenships)
                or person.residence_at(year, month).country == self.country
            ):
                kinds.append(RESIDENT)
            else:
                kinds.append(NONRESIDENT)
        segments = []
        start = 1
        for month in range(2, 14):
            if month == 13 or kinds[month - 1] is not kinds[start - 1]:
                segments.append(Segment(kinds[start - 1], start, month - 1))
                start = month
        return segments

    def filing_units(self, people: Any, year: int, household: Any) -> list[FilingUnit]:
        """``people``'s U.S. returns for ``year`` (:func:`~life_model.countries.us.filing_unit.us_filing_units`):
        joint or separate, head of household, qualifying surviving spouse. ``household`` is the family the
        people were grouped from, or None for people filing one return as given (first person's status)."""
        from .filing_unit import us_filing_units

        return us_filing_units(people, year, household)

    def filing_unit(self, unit: Any) -> FilingUnit:
        """The :class:`~life_model.tax_system.FilingUnit` of a payment unit (``TaxUnit``) holding one U.S. return,
        or of a :class:`~life_model.countries.us.filing_unit.USFilingUnit`.

        ``kind`` is the return's filing status in lowercase (``"married_filing_jointly"``) and ``state`` is the
        ``USFilingUnit``.
        """
        coordinator = getattr(unit, "coordinator", None)
        if coordinator is not None:
            return coordinator.filing_unit(self.country)
        if hasattr(unit, "filing_unit") and hasattr(unit, "get_income_taxes_due"):
            return unit.filing_unit(unit.members[0].model.year)
        raise TypeError(f"{unit!r} is neither a payment unit nor a U.S. filing unit")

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
        self._check_inputs(inputs)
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

    # ----------------------------------------------------------------------------------------------
    # The payment unit's questions
    # ----------------------------------------------------------------------------------------------

    def preview(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> float:
        """The year's total U.S. tax with ``inputs.hypothetical`` added: ``get_income_taxes_due``'s total, the
        float the waterfall sizes against. A previewed sale (long- and short-term gains only) is netted as
        settlement will net it (``USFilingUnit.taxes_with_sale``); other additions map onto the keywords as in
        :meth:`us_return`."""
        tax_unit = self._tax_unit(unit, year)
        self._check_inputs(inputs)
        hypothetical = inputs.hypothetical
        if hypothetical and all(entry.income_type in _SALE_TYPES for _, entry in hypothetical):
            return tax_unit.taxes_with_sale(hypothetical)
        return tax_unit.get_income_taxes_due(**self._additions(tax_unit, inputs)).total

    def prepare_year_end(self, unit: FilingUnit, year: int) -> None:
        """The year-end adjustments posted once before the waterfall (``USFilingUnit.prepare_year_end``)."""
        self._tax_unit(unit, year).prepare_year_end()

    def realize_gains(self, unit: FilingUnit, year: int) -> None:
        """Capital-loss netting and carryforwards (``USFilingUnit._apply_capital_loss_netting``)."""
        self._tax_unit(unit, year)._apply_capital_loss_netting()

    def settle(self, unit: FilingUnit, year: int, inputs: TaxInputs, *, paid_as_you_go: bool) -> YearEndSettlement:
        """The year's return, recorded, and its tax lines (``USFilingUnit.settle``)."""
        tax_unit = self._tax_unit(unit, year)
        self._check_inputs(inputs)
        return tax_unit.settle(paid_as_you_go=paid_as_you_go)

    def expected_unpaid(self, unit: FilingUnit, year: int) -> float:
        """The projected year's tax accrued so far, less withholding and estimates paid
        (``USFilingUnit.expected_unpaid_tax``)."""
        return self._tax_unit(unit, year).expected_unpaid_tax()

    @staticmethod
    def _check_inputs(inputs: TaxInputs) -> None:
        if inputs.foreign_tax:
            raise NotImplementedError("the U.S. foreign tax credit is not modeled yet (Plan 40)")
        if inputs.elections:
            raise NotImplementedError(
                "U.S. elections are the members' filing statuses, read by the filing units (Plan 37.3), "
                "not TaxInputs.elections"
            )

    def _tax_unit(self, unit: FilingUnit, year: int) -> "USFilingUnit":
        if unit.system != self.country:
            raise ValueError(f"USTaxSystem cannot compute a {unit.system!r} filing unit")
        tax_unit = unit.state
        if tax_unit is None or not hasattr(tax_unit, "get_income_taxes_due"):
            raise TypeError("a U.S. filing unit's state must be a USFilingUnit (USTaxSystem.filing_units)")
        current = tax_unit.members[0].model.year
        if not year == unit.year == current:
            raise ValueError(
                f"USTaxSystem computes the model's current year ({current}), not {year} (filing unit for {unit.year})"
            )
        return tax_unit

    @staticmethod
    def _additions(tax_unit: "USFilingUnit", inputs: TaxInputs) -> dict[str, float]:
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
