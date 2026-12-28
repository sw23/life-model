# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Qualified business income deduction (IRC §199A; Forms 8995 and 8995-A).

The model's businesses are sole proprietorships with no W-2 employees and no qualified property
(UBIA), so above the threshold the wage/UBIA limit is $0: a business's deduction phases down to $0
over the phase-in range (Form 8995-A Part III). The income of a specified service trade or business
(SSTB) itself phases out over the same range too (Schedule A).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .federal import FilingStatus

if TYPE_CHECKING:
    from ..config import QBIYear


@dataclass(frozen=True)
class QBIDeduction:
    """The deduction and the lines it was figured from."""

    #: The income that counts: an SSTB's after its phase-out, less the losses carried in (Form 8995 line 4). A
    #: negative amount is carried to the next year (§199A(c)(2)).
    qbi: float = 0.0
    #: 20% of QBI after the above-threshold limits (Form 8995 line 5 / 8995-A line 15).
    component: float = 0.0
    #: Taxable income before the QBI deduction (line 11) and the income limit (line 14).
    taxable_income_before: float = 0.0
    income_limit: float = 0.0
    deduction: float = 0.0


def _threshold(params: "QBIYear", filing_status: FilingStatus) -> tuple[float, float]:
    if filing_status == FilingStatus.MARRIED_FILING_JOINTLY:
        return params.threshold_joint, params.phase_in_joint
    if filing_status == FilingStatus.MARRIED_FILING_SEPARATELY:
        return params.threshold_separate, params.phase_in_single
    return params.threshold_single, params.phase_in_single


def qbi_deduction(
    qbi: float,
    taxable_income_before: float,
    net_capital_gain: float,
    filing_status: FilingStatus,
    params: "QBIYear | None",
    *,
    sstb_qbi: float = 0.0,
    loss_carryforward: float = 0.0,
) -> QBIDeduction:
    """The §199A deduction for one return.

    With the wage/UBIA limit at $0 for every business, only the sum of the businesses' counted income matters: a loss
    in one offsets the others' income (Form 8995-A Schedule C).

    Args:
        qbi: Qualified business income of all the return's businesses: net profit less the deductible part of
            SE tax and the self-employed retirement-plan deductions.
        taxable_income_before: Taxable income before the QBI deduction (Form 8995 line 11).
        net_capital_gain: Net capital gain plus qualified dividends (line 12).
        filing_status: The return's status (selects the threshold).
        params: The year's §199A parameters (None: the deduction is off).
        sstb_qbi: The part of ``qbi`` from specified service trades or businesses.
        loss_carryforward: The qualified loss of earlier years (Form 8995 line 3), a positive amount.
    """
    if params is None:
        return QBIDeduction(qbi=qbi, taxable_income_before=taxable_income_before)
    rate = params.rate / 100
    threshold, phase_in = _threshold(params, filing_status)
    excess = max(0.0, taxable_income_before - threshold)
    applicable = min(1.0, excess / phase_in) if phase_in > 0 else (1.0 if excess > 0 else 0.0)
    # Form 8995-A Schedule A: an SSTB counts only (1 - applicable percentage) of its income or loss. Above the range it
    # is not a qualified trade or business at all (§199A(d)(1)(A)), so it can't earn the minimum deduction either.
    qbi -= sstb_qbi * applicable + loss_carryforward
    if qbi <= 0:
        return QBIDeduction(qbi=qbi, taxable_income_before=taxable_income_before)
    # Form 8995-A Part III: the reduction is the applicable percentage of the excess over the $0 limit.
    tentative = rate * qbi
    component = tentative - tentative * applicable
    income_limit = max(0.0, taxable_income_before - max(0.0, net_capital_gain)) * rate
    deduction = max(0.0, min(component, income_limit))
    if params.minimum_deduction and qbi >= params.minimum_qbi:
        # §199A(i) (OBBBA, 2026+): at least the minimum for active QBI of at least ``minimum_qbi``.
        deduction = max(deduction, params.minimum_deduction)
    return QBIDeduction(
        qbi=qbi,
        component=component,
        taxable_income_before=taxable_income_before,
        income_limit=income_limit,
        deduction=deduction,
    )
