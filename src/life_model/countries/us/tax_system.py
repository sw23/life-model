# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. tax system: the federal and state return behind the neutral protocol.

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
step (:meth:`USTaxSystem.realize_gains`); ``preview`` nets them as settlement will, a previewed sale's included.
"""

import datetime
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ...tax.income import IncomeType, entry_in
from ...tax_system import (
    NONRESIDENT,
    RESIDENT,
    Disposition,
    FilingUnit,
    Gain,
    Instalment,
    Pay,
    PayrollCheck,
    PayrollItem,
    ReturnHousehold,
    Segment,
    StockPurchaseLimits,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
    WithheldTax,
    YearEndSettlement,
)
from . import payroll, regions
from .calendar import US_TAX_CALENDAR
from .income_rules import RETURN_SOURCES
from .profile import us_profile, us_record
from .tax.federal import FilingStatus
from .tax.return_record import TaxReturn, build_tax_return
from .tax.tax import TaxesDue

if TYPE_CHECKING:
    from ...tax_system import CoveredEarnings, RegionPack
    from .filing_unit import USFilingUnit

__all__ = ["HYPOTHETICAL_KEYWORDS", "US_TAX_SYSTEM", "USReturn", "USTaxSystem"]

#: The income types a hypothetical addition may have, and the ``USFilingUnit.get_income_taxes_due`` keyword
#: each one adds to: a pre-tax draw's taxable amount, and a sale's long- and short-term gains.
HYPOTHETICAL_KEYWORDS: dict[IncomeType, str] = {
    IncomeType.PRETAX_DISTRIBUTION: "additional_income",
    IncomeType.LONG_TERM_CAPITAL_GAIN: "additional_preferential",
    IncomeType.SHORT_TERM_CAPITAL_GAIN: "additional_short_term",
}

#: The first ``(year, month)`` of pension payments that the config's Simplified Method tables are for: those of an annuity
#: starting date after November 18, 1996. Earlier dates have a table of their own, which the config does not hold.
# vintage: statutory, source: Pub. L. 104-188 §1403(b); IRS Pub. 575 (2025), Worksheet A, Table 1
FIRST_SIMPLIFIED_METHOD_MONTH = (1996, 12)

#: The first month from which two lives count by their combined ages (Table 2); before it, by the pensioner's age alone.
# vintage: statutory, source: Pub. L. 105-34 §1075, which added IRC §72(d)(1)(B)(iv); IRS Pub. 575 (2025),
# "Multiple-lives annuity": "if your annuity starting date is before 1998, don't use Table 2"
FIRST_COMBINED_AGES_MONTH = (1998, 1)


def older_table_message(payout_start: str) -> str:
    """Why a pension's after-tax contributions are refused with a ``payout_start`` before the tables' first month."""
    return (
        f"payout_start {payout_start} is before December 1996: after-tax contributions are then recovered over an older "
        "table (IRS Pub. 575), which the model does not have. It gives 300 payments at most: leave employee_basis out "
        "if they are over, else give what is left of it without payout_start."
    )


@dataclass(frozen=True)
class USReturn:
    """The U.S. figures behind one :class:`~life_model.tax_system.TaxResult`.

    * ``taxes``: the unit's ``TaxesDue`` (with the Form 2210 penalty in ``estimated_tax_penalty``).
    * ``payments``: the year's payments toward the return (``USFilingUnit._payments_summary``).
    * ``tax_return``: the year's :class:`~life_model.countries.us.tax.return_record.TaxReturn`, or None for a computation
      with hypothetical additions (a return records the ledger, which does not hold them).
    """

    taxes: TaxesDue
    payments: dict[str, Any]
    tax_return: TaxReturn | None


#: The hypothetical income types of a previewed sale (``USFilingUnit.taxes_with_sale``).
_SALE_TYPES = (IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN)


#: An employee stock purchase plan's: a price of at least 85% of the stock's value (IRC §423(b)(6)), and at most $25,000 of
#: stock, valued when the option is granted (the offering date), accruing in a calendar year (§423(b)(8)).
# vintage: statutory, source: 26 U.S.C. §423(b)(6) and (8) (Cornell LII, fetched 2026-10-18)
STOCK_PURCHASE_LIMITS = StockPurchaseLimits(discount_pct=15.0, value_annual=25_000.0, source="IRC §423(b)(6)")


class USTaxSystem(TaxSystemDefaults):
    """The United States federal and state income tax, with payroll tax settled on the return (and withheld from
    pay under a job's withholding policy), Form 1040-ES estimated tax and the April balance due or refund."""

    country = "US"
    currency = "USD"
    calendar = US_TAX_CALENDAR
    #: The return settles all payroll tax, withheld or not (``TaxReturn.neutral_result``).
    payroll_on_return = True
    #: The U.S. return credits foreign tax (Form 1116): the coordinator passes it the other systems' source tax and,
    #: for a citizen abroad, the residence system's tax.
    credits_foreign_tax = True
    #: A U.S. citizen or permanent resident is taxed on worldwide income wherever they live (``connections``).
    taxes_citizens_abroad = True
    #: The U.S. taxes a non-resident alien's estate situated in the U.S. (``estate_tax``).
    taxes_nonresident_estates = True
    #: The netting and the deduction of capital losses, and the deductions and inclusions the return figures itself.
    return_sources = RETURN_SOURCES

    # ----------------------------------------------------------------------------------------------
    # Who the U.S. taxes, and their returns
    # ----------------------------------------------------------------------------------------------

    def connections(self, person: Any, year: int) -> list[Segment]:
        """The months of ``year`` the U.S. taxes ``person`` (:func:`~life_model.countries.us.cross_border.us_kinds`).

        A U.S. citizen or permanent resident (in that month) is ``RESIDENT`` in the months they live in the U.S. and
        ``CITIZEN_ABROAD`` in the others: taxed on worldwide income, after the residence country. Anyone else is
        ``RESIDENT`` in the months they live in the U.S. and ``NONRESIDENT`` (taxed on U.S.-source income only)
        otherwise, unless the joint-filing election makes them a U.S. person for the year. A person without a
        residence timeline is a full-year resident.
        """
        if not hasattr(person, "residence_at"):
            return [Segment(RESIDENT)]
        from .cross_border import us_kinds

        kinds = us_kinds(person, year)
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
        """The U.S. figures :meth:`compute` summarizes: the filing unit's ``get_income_taxes_due`` and, without
        hypothetical additions, the year's payments, Form 2210 and ``TaxReturn``, as December settlement
        figures them for a return built now.

        ``inputs.hypothetical`` entries are summed by income type onto ``get_income_taxes_due``'s
        keywords (:data:`HYPOTHETICAL_KEYWORDS`). Each entry's member must be on the return; the
        early-withdrawal penalty of a hypothetical pre-tax draw is split across members in the order the
        waterfall draws. With hypothetical additions there is no Form 2210 (the waterfall's
        previews have none) and no ``TaxReturn``.
        """
        tax_unit = self._tax_unit(unit, year)
        inputs = self._in_dollars(inputs)
        self._check_inputs(inputs, tax_unit)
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
        * ``underpayment_penalty``: the Form 2210 penalty.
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
            credits_nonrefundable_used=(
                taxes.nonrefundable_credits - taxes.foreign_tax_credit
                if taxes.foreign_tax_credit
                else taxes.nonrefundable_credits
            ),
            credits_refundable=taxes.refundable_credits,
            foreign_tax_credit=taxes.foreign_tax_credit,
            other_taxes=taxes.niit + taxes.penalties,
            total=total,
            foreign_tax_paid_out={
                (category, self.country): amount for category, amount in taxes.nonresident_by_category.items() if amount
            },
            withheld=withheld,
            instalments_paid=instalments,
            balance_due=total + taxes.estimated_tax_penalty - withheld - instalments,
            underpayment_penalty=taxes.estimated_tax_penalty,
            marginal_rate=reached[-1][2] if reached else 0.0,
            by_member={uid: share * total for uid, share in shares.items()},
            detail=figures.tax_return,
            taxed_by_source=self._taxed_by_source(tax_unit, taxes),
        )

    @staticmethod
    def _taxed_by_source(tax_unit: "USFilingUnit", taxes: TaxesDue) -> dict:
        """A return abroad's federal income tax by income category and source, after its foreign tax credit (for a
        citizenship system's relief); empty otherwise."""
        if tax_unit.abroad is None:
            return {}
        before = taxes.ordinary_tax + taxes.preferential_tax + taxes.kiddie_tax + taxes.amt
        return tax_unit.abroad.taxed_by_source(before)

    # ----------------------------------------------------------------------------------------------
    # The payment unit's questions
    # ----------------------------------------------------------------------------------------------

    def preview(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> float:
        """The year's total U.S. tax with ``inputs.hypothetical`` added, the float the waterfall sizes against: the
        year's gains and losses, a previewed sale's included, are netted as settlement will net them
        (``USFilingUnit.taxes_with_sale``), and a sale of a foreign fund, which the U.S. taxes on its change in value, is
        previewed as settlement will find it (``USReturnAbroad.with_foreign_sale``); other additions map onto the keywords as in :meth:`us_return`."""
        tax_unit = self._tax_unit(unit, year)
        inputs = self._in_dollars(inputs)
        self._check_inputs(inputs, tax_unit)
        sale = [(member, entry) for member, entry in inputs.hypothetical if entry.income_type in _SALE_TYPES]
        additional_income = self._additions(tax_unit, inputs).get("additional_income", 0.0)
        if tax_unit.abroad is None or not sale:
            return tax_unit.taxes_with_sale(sale, additional_income=additional_income)
        with tax_unit.abroad.with_foreign_sale(sale) as rest:
            return tax_unit.taxes_with_sale(rest, additional_income=additional_income)

    def prepare_year_end(self, unit: FilingUnit, year: int) -> None:
        """The year-end adjustments posted once before the waterfall (``USFilingUnit.prepare_year_end``)."""
        self._tax_unit(unit, year).prepare_year_end()

    def realize_gains(self, unit: FilingUnit, year: int) -> None:
        """Capital-loss netting and carryforwards (``USFilingUnit._apply_capital_loss_netting``)."""
        self._tax_unit(unit, year)._apply_capital_loss_netting()

    def settle(self, unit: FilingUnit, year: int, inputs: TaxInputs, *, paid_as_you_go: bool) -> YearEndSettlement:
        """The year's return, recorded, and its tax lines (``USFilingUnit.settle``); a return abroad records its
        foreign tax credit carryovers, and leaves the gains the residence country's return reported
        (``USReturnAbroad.recorded_once``)."""
        tax_unit = self._tax_unit(unit, year)
        self._check_inputs(inputs, tax_unit)
        settlement = tax_unit.settle(paid_as_you_go=paid_as_you_go)
        if tax_unit.abroad is not None:
            tax_unit.abroad.record(year)
            if settlement.finish is not None:
                settlement.finish = tax_unit.abroad.recorded_once(settlement.finish)
        return settlement

    def expected_unpaid(self, unit: FilingUnit, year: int, inputs: "TaxInputs | None" = None) -> float:
        """The projected year's tax accrued so far, less withholding and estimates paid
        (``USFilingUnit.expected_unpaid_tax``). It leaves the ledgers as the projection recorded them: the
        coordinator, which asks, decides whether they are put back."""
        return self._tax_unit(unit, year).expected_unpaid_tax(refresh_ledger=True)

    def _in_dollars(self, inputs: TaxInputs) -> TaxInputs:
        """``inputs`` with the hypothetical entries in dollars (the payment unit gives them in its own currency)."""
        if all(entry.currency in (None, self.currency) for _, entry in inputs.hypothetical):
            return inputs
        entries = tuple((who, entry_in(entry, self.currency, who.model.fx)) for who, entry in inputs.hypothetical)
        return replace(inputs, hypothetical=entries)

    @staticmethod
    def _check_inputs(inputs: TaxInputs, tax_unit: "USFilingUnit | None" = None) -> None:
        """Refuse inputs the U.S. return does not read, and hand the cross-border inputs (foreign tax, re-sourced
        income) to the return's :class:`~life_model.countries.us.cross_border.USReturnAbroad`."""
        abroad = getattr(tax_unit, "abroad", None)
        if abroad is not None:
            abroad.inputs = inputs
        elif inputs.foreign_tax or inputs.resourced:
            raise NotImplementedError("foreign tax reaches a U.S. return only in a model with more than one country")
        if inputs.elections:
            raise NotImplementedError(
                "U.S. elections are the members' filing statuses, read by the filing units, not TaxInputs.elections"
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
                    f"income, not {entry.income_type.value!r}"
                )
            additions[keyword] = additions.get(keyword, 0.0) + entry.amount
        return additions

    # ----------------------------------------------------------------------------------------------
    # Payroll and payments during the year
    # ----------------------------------------------------------------------------------------------

    def withholds_from(self, job: Any) -> bool:
        """A job withholds U.S. tax only under a withholding policy (``PayrollDeductions(withholding=...)``):
        without one its FICA and income tax are settled on the return."""
        return payroll.withholds_from(job)

    def payroll(self, job: Any, pay: Pay) -> list[PayrollItem]:
        """FICA withheld from ``pay`` (``countries.us.payroll.fica``): Social Security, paying into Social
        Security, and Medicare with the Additional Medicare Tax as its part."""
        return payroll.fica(job, pay)

    def withholding(self, job: Any, pay: Pay) -> WithheldTax:
        """Federal income tax by Pub. 15-T (national) and state income tax (regional) withheld from ``pay``."""
        return payroll.income_tax_withheld(job, pay)

    def record_withholding(self, job: Any, items: "tuple[PayrollItem, ...]") -> None:
        """Add the withheld ``items`` to the owner's payments for the year (``TaxPayments``): a job's FICA and income
        tax, or the non-resident alien tax a U.S. pension withheld (credited as federal withholding)."""
        if items and all(item.name == "nonresident_tax" for item in items):
            from .tax.payments import payments_for

            person = getattr(job, "owner", None) or job.person
            amount = sum(item.employee for item in items)
            if job.currency not in (None, self.currency):
                amount = person.model.fx.convert(amount, job.currency, self.currency)
            payments_for(person, person.model.year).add_withholding(job.company, federal=amount)
            return
        payroll.record(job, items)

    def withholds_at_payment(self, payer: Any, person: Any, category: str) -> bool:
        """Only in a model with more than one country: the U.S. withholds at payment only from a non-resident alien,
        who lives in another country."""
        return person.model.multi_country

    def payment_withholding(self, payer: Any, person: Any, amount: float, category: str) -> "list[PayrollItem]":
        """The tax on a non-resident alien withheld when a U.S. pension pays them: 30% of the payment, or the treaty's
        cap (:data:`~life_model.countries.us.cross_border.US_NONRESIDENT`)."""
        from ...account.pension import Pension
        from .cross_border import US_NONRESIDENT

        kind = "pension" if isinstance(payer, Pension) else "public_pension"
        return US_NONRESIDENT.withhold(self, kind, person, amount, category)

    def covered_earnings(
        self, job: Any, wages: float, items: "tuple[PayrollItem, ...]" = (), *, kind: str = "wages"
    ) -> "list[CoveredEarnings]":
        """Social Security coverage: the payment's FICA wages, or net earnings from self-employment, on
        every payment (``countries.us.social_security.covered_earnings``; the FICA items, present only under a
        withholding policy, name the same program)."""
        from .social_security import covered_earnings

        return covered_earnings(job, wages, kind=kind)

    def pays_during_year(self, unit: FilingUnit, year: int) -> bool:
        """A return whose members withhold, pay estimates or have paid tax toward a year settles its balance in
        April; otherwise the year's tax is a December lump."""
        from .filing_unit import _pays_during_year

        return any(_pays_during_year(member) for member in unit.members)

    def balance_labels(self, person: Any) -> tuple[str, str]:
        """``TaxDue:<id>`` and ``TaxRefund:<id>``: the U.S. balance labels carry no country code."""
        from ...people.payment_unit import tax_due_label, tax_refund_label

        return tax_due_label(person), tax_refund_label(person)

    def pays_instalments(self, person: Any) -> bool:
        """A person with an estimated tax policy (``person.estimated_payments``)."""
        return getattr(us_record(person), "estimated_payments", None) is not None

    def instalments(self, unit: FilingUnit, year: int, month: int) -> list[Instalment]:
        """The Form 1040-ES installments ``unit``'s living members pay in ``month``, each recorded on the payer's
        payments for its tax year as it is figured: a spouse's later installment counts it
        (``USFilingUnit.estimated_payers``).

        April, June and September pay this year's: the policy's fixed quarter, or the share of the year's
        required payment due by now less the withholding expected and the estimates already paid
        (``USFilingUnit._installment``). January pays the previous year's fourth installment, decided at
        December's settlement on the year's actual tax; its return is accrued, so the payment unit applies it to
        the balance due. Installments under half a cent are not paid."""
        from .tax.payments import installment_index, payments_for

        index = installment_index(month)
        if index is None:
            return []
        tax_unit = self._tax_unit(unit, year)
        tax_year = year - 1 if index == 3 else year
        due = self.calendar.instalment_due_dates(tax_year)[index]
        found = []
        for member, policy in tax_unit.estimated_payers():
            if index == 3:
                profile = us_profile(member)
                stashed, profile.estimated_q4 = profile.estimated_q4, None
                amount = stashed[1] if stashed is not None and stashed[0] == tax_year else 0.0
            else:
                amount = tax_unit._installment(member, policy, index)
            if amount < 0.005:
                continue
            payments_for(member, tax_year).estimated.append((index, amount))
            found.append(
                Instalment(
                    tax_year,
                    due,
                    amount,
                    member=member,
                    sink="IRS: federal income tax",
                    description=f"{tax_year} Q{index + 1} estimated tax",
                )
            )
        return found

    def explain_section(self, result: TaxResult, names: str) -> list[str]:
        """The return form by form, from its ``TaxReturn`` (:func:`~life_model.countries.us.explain.us_explain_section`)."""
        from .explain import us_explain_section

        return us_explain_section(result, self.calendar.settlement_month)

    def pension_exclusion(self, pension: Any) -> float:
        """The Simplified Method (IRS Pub. 575): the employee's basis over the number of anticipated payments, by the
        pensioner's age (Table 1), or the two ages added together for a benefit with a survivor (Table 2), both at the
        ``payout_start`` of a pension that has one (IRC §72(d)(1)(B): "as of the annuity starting date")."""
        from ...model import parse_year_month

        cfg = pension.model.config.insurance.pension
        person, spouse = pension.person, pension.person.spouse
        started = None if pension.payout_start is None else parse_year_month(pension.payout_start)
        if started is not None and started < FIRST_SIMPLIFIED_METHOD_MONTH:
            raise ValueError(older_table_message(pension.payout_start))
        age = pension.age_at_payout_start(person)
        two_lives = started is None or started >= FIRST_COMBINED_AGES_MONTH
        if pension.survivor_percent and spouse is not None and two_lives:
            combined = age + pension.age_at_payout_start(spouse)
            payments = next(n for limit, n in cfg.simplified_method_joint if combined <= limit)
        else:
            payments = next(n for limit, n in cfg.simplified_method_single if age <= limit)
        return pension.employee_basis / payments

    def load_return(self, data: dict) -> TaxReturn:
        """A U.S. return from its saved record (:meth:`TaxReturn.from_dict
        <life_model.countries.us.tax.return_record.TaxReturn.from_dict>`)."""
        return TaxReturn.from_dict(data)

    def payroll_checks(self, model: Any, year: int) -> list[PayrollCheck]:
        """Each worker's Social Security and Medicare tax on the year's returns (``payroll.payroll_checks``)."""
        return payroll.payroll_checks(model, year)

    # ----------------------------------------------------------------------------------------------
    # Region packs
    # ----------------------------------------------------------------------------------------------

    def region_packs(self, unit: FilingUnit, year: int) -> "list[RegionPack]":
        """The state packs that apply to ``unit``'s return for ``year``
        (:func:`~life_model.countries.us.regions.region_packs`): the head's states of residence with their months,
        each with its :class:`~life_model.countries.us.config.StateTaxPack`."""
        return regions.region_packs(self._tax_unit(unit, year), year)

    def on_payment_unit(self, unit: Any) -> None:
        """Warn once (per head, per run) when a payment unit's members declare differing U.S. states
        (:func:`~life_model.countries.us.regions.warn_if_mixed_states`)."""
        regions.warn_if_mixed_states(unit.members)

    def part_of_joint_balance(self, person: Any, spouse: Any, result: TaxResult, balance: float) -> float | None:
        """By the tax each spouse would owe on a separate return, less what each has paid (Treas. Reg. §20.2053-6(f);
        :mod:`~life_model.countries.us.joint_return`)."""
        from .joint_return import part_of_joint_balance

        return part_of_joint_balance(person, spouse, result, balance)

    def pays_separately(self, person: Any, year: int) -> bool:
        """A married person whose U.S. filing election is not joint (married filing separately) keeps a separate
        waterfall from their spouse, when the U.S. taxes them as a resident or citizen this year (the election
        covers them only then; a non-resident files no joint or separate return)."""
        profile = us_record(person)
        if profile is None or profile.filing_status == FilingStatus.MARRIED_FILING_JOINTLY:
            return False  # a person without a U.S. record has no U.S. tie, so no election
        return any(segment.kind is not NONRESIDENT for segment in self.connections(person, year))

    # ----------------------------------------------------------------------------------------------
    # Account treatments and gains
    # ----------------------------------------------------------------------------------------------

    def treatment(self, kind: Any, person: Any, year: int) -> Any:
        """The U.S. treatment of an account kind: a U.S. kind's own (:func:`~life_model.countries.us.treatment.us_treatment`);
        another country's kind, for a person the U.S. taxes on worldwide income in some month of ``year``, deferred
        when a treaty recognizes its class for the U.S., else the foreign-account default
        (:data:`~life_model.countries.us.cross_border.US_FOREIGN_ACCOUNT_DEFAULT`: growth taxed each year as ordinary
        income, withdrawals free); none for a non-resident alien all year."""
        return self.treatment_and_source(kind, person, year)[0]

    def treatment_and_source(self, kind: Any, person: Any, year: int) -> Any:
        from ...cross_border import foreign_treatment
        from .cross_border import US_FOREIGN_ACCOUNT_DEFAULT
        from .treatment import us_treatment

        if getattr(kind, "country", self.country) == self.country:
            own = us_treatment(kind)
            return own, ("own" if own is not None else None)
        if person is not None and hasattr(person, "residence_at"):
            from .cross_border import us_kinds

            if all(k is NONRESIDENT for k in us_kinds(person, year)):
                return None, None  # a non-resident alien's foreign account is foreign-source: no U.S. view
        return foreign_treatment(self.country, kind, person, None, US_FOREIGN_ACCOUNT_DEFAULT)

    def treatment_source(self, kind: Any, person: Any, year: int) -> "str | None":
        """Where the U.S. treatment of ``kind`` comes from: ``"own"``, ``"treaty"`` or ``"default"``."""
        return self.treatment_and_source(kind, person, year)[1]

    def capital_gain(self, disposition: Disposition, person: Any) -> Gain:
        raise NotImplementedError("the U.S. return figures capital gains itself (realize_gains), not capital_gain")

    # ----------------------------------------------------------------------------------------------
    # Death, estate and housing
    # ----------------------------------------------------------------------------------------------

    def on_death(self, person: Any, month: tuple[int, int]) -> None:
        """Note what the person's last return needs of what passes on (``USProfile.note_death``). The last earnings test of
        the person's Social Security, and the repayment of what it finds overpaid
        (:meth:`~life_model.countries.us.agents.social_security.SocialSecurity.settle_at_death`); the end of the interest
        in last year's underpayment penalty (:func:`~life_model.countries.us.tax.payments.end_penalty_at_death`); the basis
        in their IRAs divided before any passes on (:func:`~life_model.countries.us.person_rules.divide_ira_basis`); the
        U.S. basis that the takers of their foreign funds go on from
        (:func:`~life_model.countries.us.foreign_funds.leave`; of joint ones, which have passed by now, in
        :meth:`basis_at_death`)."""
        from .person_rules import divide_ira_basis
        from .tax.payments import end_penalty_at_death

        us_profile(person).note_death()
        divide_ira_basis(person)
        if person.model.multi_country:
            from .foreign_funds import leave

            for account in person.brokerage_accounts:
                leave(person, account, 1.0)
        end_penalty_at_death(person, datetime.date(*month, 1))
        claim = person.public_pension("social_security")
        if claim is not None:
            claim.settle_at_death()

    def inherit_deferred(self, decedent: Any, beneficiary: Any, accounts: list) -> None:
        """A 401(k), an IRA and an HSA passing to someone other than the spouse: the rest of the year's required minimum
        goes to the heir, the pre-tax and after-tax money under ``estate.inherited_pretax_mode`` (the SECURE Act
        ten-year account, or a lump sum), the Roth money into an inherited Roth account, and an HSA ends as the heir's
        income (:func:`~life_model.countries.us.person_rules.inherit_deferred`)."""
        from .person_rules import inherit_deferred

        inherit_deferred(decedent, beneficiary, accounts)

    def end_deferred(self, decedent: Any, accounts: list) -> None:
        """An HSA left to the estate is income of the last return (IRC §223(f)(8)(B)(i)(II)), without the 20% additional
        tax (§223(f)(4)(B)). An IRA or a 401(k) is not: it is income of the estate or its takers (§691(a)(1))."""
        from .agents.hsa import HealthSavingsAccount

        for account in accounts:
            if isinstance(account, HealthSavingsAccount) and account.balance > 0:
                decedent.income.add(IncomeType.PRETAX_DISTRIBUTION, account.balance, source="hsa", origin=account)

    def basis_at_death(self, asset: Any, *, share: float = 1.0) -> float | None:
        """IRC §1014: the basis of a taxable brokerage account, a bond fund and a home moves to its value at the death:
        half way for what spouses own jointly (§2040(b)), all the way for their community property (§1014(b)(6)). Other assets carry
        nothing to step up, and nor does a joint account abroad of a non-resident alien (§1014(b)(9), §2103;
        :mod:`~life_model.countries.us.foreign_funds`, which has the U.S. basis of a U.S. person's foreign fund)."""
        from .estate import us_basis_at_death

        if asset.model.multi_country and hasattr(asset, "lots"):
            from .foreign_funds import leave

            decedent = asset.person if asset.person.is_deceased else asset.joint_owner
            if not leave(decedent, asset, share):
                return None
        return us_basis_at_death(asset, share=share)

    def estate_tax(self, estate: Any) -> Any:
        """The federal estate tax (:func:`~life_model.countries.us.estate.us_estate_tax`)."""
        from .estate import us_estate_tax

        charge = us_estate_tax(estate)
        record = us_record(estate.decedent)
        if charge is not None and record is not None:
            record.estate_tax_due = True
        return charge

    def housing_items(self, home: Any, person: Any, year: int) -> Any:
        """IRC §163(h)(3) qualified residence interest and the §121 exclusion
        (:func:`~life_model.countries.us.property.us_housing_items`)."""
        from .property import us_housing_items

        return us_housing_items(home, person, year)

    def home_sale_shares(self, home: Any, gain: float, year: int) -> Any:
        """The ``gain`` on the return of the owner the home is listed under, or on separate returns each owner's part on
        their own, less the §121 exclusion of that return
        (:func:`~life_model.countries.us.property.us_home_sale_shares`)."""
        from .property import us_home_sale_shares

        return us_home_sale_shares(home, gain)

    def dependent_income_limit(self, dependent: Any, year: int) -> float | None:
        """The §152(d)(1)(B) exemption amount: the year's ``qualifying_relative_income_limit``, projected past the
        published table (None when the table carries none)."""
        from .tree import tax_params_for_year

        return tax_params_for_year(dependent.model, year).qualifying_relative_income_limit

    def gift_exclusion(self, donor: Any, year: int) -> float | None:
        """The annual gift exclusion (IRC §2503(b)): the year's ``gift_exclusion``, projected past the published
        table, for a donor the U.S. taxes as a resident or citizen this year; None for a non-resident (the gift tax
        on a non-resident's U.S.-situs property is not modeled)."""
        from .tree import tax_params_for_year

        if all(segment.kind is NONRESIDENT for segment in self.connections(donor, year)):
            return None
        return tax_params_for_year(donor.model, year).gift_exclusion

    def record_taxable_gift(self, donor: Any, year: int, amount: float) -> None:
        """The unified estate-tax exemption used by a taxable gift: ``estate_exemption_used`` on the donor's U.S.
        record."""
        us_profile(donor).estate_exemption_used += amount

    def mortgage_grandfather_month(self, mortgage: Any) -> "tuple[int, int] | None":
        """``tax.federal.mortgage_interest_grandfather_date`` (2017-12): acquisition debt incurred by 2017-12-15 keeps
        the $1,000,000 limit (IRC §163(h)(3)(F)(i)(IV))."""
        from ...debt.terms import parse_origination

        return parse_origination(mortgage.model.config.tax.federal.mortgage_interest_grandfather_date)

    def annuity_withdrawal(self, annuity: Any, taxable: float) -> None:
        """The §72(q) additional tax on the taxable part, at the rate and age of the pre-tax 401(k)'s §72(t) penalty
        (``person_rules.early_withdrawal_penalty``), on the owner's ledger, in dollars: an annuity in another currency
        has its taxable part converted at the month of the withdrawal."""
        from .person_rules import early_withdrawal_penalty

        person = annuity.person
        taxable = person.model.fx.convert(taxable, annuity.currency, self.currency)
        person.income.add_penalty(early_withdrawal_penalty(person, taxable), source="annuity_early_distribution")

    def annuity_exclusion_ratio(self, annuity: Any) -> float | None:
        """The exclusion ratio of a contract for one life, by the Treasury's tables
        (:func:`~life_model.countries.us.annuity_tables.exclusion_ratio`); None for any other."""
        from .annuity_tables import exclusion_ratio

        return exclusion_ratio(annuity)

    def unrecovered_basis(self, contract: Any, amount: float) -> None:
        """An itemized deduction of the recipient's for the year (IRC §72(b)(3); for a pension by §72(d)(1)(B)(ii)), in
        dollars at the month's rate: ``USProfile.unrecovered_annuity_basis``."""
        person = contract.person
        deductions = us_profile(person).unrecovered_annuity_basis
        year = person.model.year
        amount = person.model.fx.convert(amount, contract.currency, self.currency)
        deductions[year] = deductions.get(year, 0.0) + amount

    def adjusted_income(self, person: Any, year: int) -> float | None:
        """The AGI of the last year before ``year`` the person filed a return for, else an estimate for a year; also an
        estimate when it was a joint return with a spouse who has died since
        (:func:`~life_model.countries.us.earlier_income.last_agi_and_household`)."""
        from .earlier_income import last_agi_and_household

        return last_agi_and_household(person, year)[0]

    def stock_purchase_limits(self, year: int) -> StockPurchaseLimits:
        """A discount of 15% (IRC §423(b)(6)) and $25,000 of stock a calendar year (§423(b)(8)), by statute the same in every year."""
        return STOCK_PURCHASE_LIMITS

    def return_household(self, person: Any, year: int) -> ReturnHousehold:
        """The filers and dependents of the return :meth:`adjusted_income` reads
        (:func:`~life_model.countries.us.earlier_income.last_agi_and_household`)."""
        from .earlier_income import last_agi_and_household

        return last_agi_and_household(person, year)[1]


#: The U.S. pack's tax system.
US_TAX_SYSTEM = USTaxSystem()
