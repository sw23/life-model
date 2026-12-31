# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. return's section of ``explain()`` (:meth:`USTaxSystem.explain_section
<life_model.countries.us.tax_system.USTaxSystem.explain_section>`): the return form by form, from its ``TaxReturn``."""

import calendar
from typing import TYPE_CHECKING

from ...currency import format_money

if TYPE_CHECKING:
    from ...tax_system import TaxResult


def us_explain_section(result: "TaxResult", settlement_month: int) -> list[str]:
    """The Markdown lines of one U.S. return (``result.detail`` is its ``TaxReturn``): the filers, income and AGI,
    the deduction (and why, when it is the smaller one) and taxable income, the federal tax, the state and payroll taxes, the rates and, for a return
    settled in ``settlement_month`` of the next year, what was paid during the year and what is due."""
    r = result.detail

    def money(value: float) -> str:
        return format_money(value, result.currency)

    # (A citizen living abroad files in no state.)
    filed = ", ".join(filter(None, (r.filing_status.replace("_", " ").lower(), r.state)))
    lines = [f"### {', '.join(r.member_names)} ({filed})"]
    lines.append(
        f"- total income {money(r.total_income)}, adjustments {money(r.total_adjustments)}, AGI {money(r.agi)}"
    )
    lines.append(f"- {r.deduction_taken} deduction {money(r.deduction)} → taxable income {money(r.taxable_income)}")
    if r.deduction_choice_saving > 0:
        saving = money(r.deduction_choice_saving)
        if r.filing_status == "MARRIED_FILING_SEPARATELY":
            why = f"both spouses must take the same kind, and this one lowers their total tax by {saving}"
        else:
            standard = r.standard_deduction + r.charitable_deduction_non_itemizer
            why = (
                f"the smaller of the two (standard {money(standard)}, itemized {money(r.itemized_deductions)}), which "
                f"lowers the total tax by {saving}"
            )
        lines.append(f"- why the {r.deduction_taken} deduction: {why}")
    credits = ", ".join(f"{k.replace('_', ' ')} {money(v)}" for k, v in r.credits.items()) or "none"
    penalties = ", ".join(f"{k.replace('_', ' ')} {money(v)}" for k, v in r.penalties.items()) or "none"
    lines.append(
        f"- federal: ordinary {money(r.ordinary_tax)} + preferential {money(r.preferential_tax)} + NIIT "
        f"{money(r.niit)} − credits ({credits}) + penalties ({penalties}) = {money(r.federal_tax)}"
    )
    lines.append(
        f"- state {money(r.state_tax)}, Social Security {money(r.social_security_tax)}, Medicare "
        f"{money(r.medicare_tax)}; total {money(r.total_tax)}"
    )
    lines.append(f"- marginal rate {r.marginal_rate:.0f}%, effective federal rate {r.effective_rate:.1f}%")
    if getattr(r, "settled_in_april", False):
        due = (
            f"balance due {money(r.amount_owed)}"
            if r.amount_owed
            else f"refund {money(r.overpayment)}"
            if r.overpayment
            else "nothing due"
        )
        penalty = f" (with a {money(r.estimated_tax_penalty)} estimated tax penalty)" if r.estimated_tax_penalty else ""
        settled = f"in {calendar.month_name[settlement_month]} {r.year + 1}"
        if getattr(r, "settled_by_estate", False):
            settled = "by the estate at the death"
        lines.append(
            f"- paid during the year: federal withholding {money(r.federal_income_tax_withheld)}, estimated "
            f"payments {money(r.estimated_tax_payments)}; {due}{penalty}, settled {settled}"
        )
    return lines
