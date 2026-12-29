# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from enum import Enum
from typing import TYPE_CHECKING

from ....config.financial_config import resolve_financial_config as _fin
from ....tax.brackets import apply_brackets

if TYPE_CHECKING:
    from ....config.financial_config import FinancialConfig


class FilingStatus(Enum):
    SINGLE = 1
    MARRIED_FILING_JOINTLY = 2
    # Derived by TaxUnit.build_units for an unmarried member with a dependent child. Falls back
    # to SINGLE deduction/brackets when the config carries no head_of_household data.
    HEAD_OF_HOUSEHOLD = 3
    # A married person filing their own return (both spouses must opt in by setting this status).
    # Brackets and the standard deduction are half the joint amounts unless configured explicitly.
    MARRIED_FILING_SEPARATELY = 4
    # Qualifying surviving spouse (IRC §2(a)): the two years after the year a spouse died, while keeping a
    # home for a dependent child. Joint brackets, standard deduction, capital-gains
    # breakpoints, NIIT threshold and AMT exemption; the "other" (single) amounts wherever the statute
    # names joint returns only (Additional Medicare Tax, child tax credit and senior deduction phase-outs,
    # the SALT cap, the Social Security base amount).
    QUALIFYING_SURVIVING_SPOUSE = 5

    @property
    def joint_rates(self) -> bool:
        """Whether the status uses the joint rate schedule and standard deduction (MFJ or QSS)."""
        return self in (FilingStatus.MARRIED_FILING_JOINTLY, FilingStatus.QUALIFYING_SURVIVING_SPOUSE)


def get_federal_standard_deduction(filing_status: FilingStatus, config: "FinancialConfig | None" = None) -> float:
    """Get federal standard deduction for filing status"""
    return _fin(config).get_federal_standard_deduction(filing_status)


def get_federal_tax_brackets(filing_status: FilingStatus, config: "FinancialConfig | None" = None) -> list:
    """Get federal tax brackets for filing status"""
    return _fin(config).get_federal_tax_brackets(filing_status)


def federal_income_tax(income: float, filing_status: FilingStatus, config: "FinancialConfig | None" = None) -> float:
    """Calculates federal income tax due.

    Brackets are treated as half-open marginal segments ``[prev_upper, upper)`` where ``upper``
    is each row's second column (the last row uses ``inf``). Using the upper bound as the segment
    boundary — rather than the row's own ``start`` (which is ``prev_upper + 1``) — leaves no $1
    gap between one row's ``end`` and the next row's ``start``. The result is not rounded; callers
    round the final total tax bill once.

    Args:
        income (float): Taxable income.
        filing_status (FilingStatus): Filing status for tax purposes.
        config (FinancialConfig, optional): Per-model config. Defaults to the packaged defaults.

    Returns:
        total_tax: Amount of tax due based on the taxable income.
    """
    brackets = get_federal_tax_brackets(filing_status, config)
    return apply_brackets(income, brackets)


def get_capital_gains_brackets(filing_status: FilingStatus, config: "FinancialConfig | None" = None) -> list:
    """Get the preferential long-term capital gains / qualified dividend brackets."""
    return _fin(config).get_capital_gains_brackets(filing_status)


def capital_gains_tax(
    ordinary_income: float,
    preferential_income: float,
    filing_status: FilingStatus,
    config: "FinancialConfig | None" = None,
) -> float:
    """Tax on preferential income, stacked on top of ordinary income.

    Reproduces the Qualified Dividends and Capital Gain Tax Worksheet as a difference of two
    bracket applications: ordinary income fills the 0%/15% bands first, and the gain is taxed only
    in whatever band space remains above it. Computing it this way means the shared bracket engine
    needs no special case. The tax is never more than the same income would pay at the ordinary rates
    (the worksheet's last line, IRC §1(h)(1)): the 15% rate starts a little below the end of the 12% bracket.

    Both arguments are post-deduction figures. Preferential income is clamped at zero — a net
    capital loss is handled by the ordinary offset and carryforward at settlement, and letting a
    negative through here would corrupt the subtraction.

    Args:
        ordinary_income: Taxable income taxed at ordinary rates.
        preferential_income: Taxable long-term gains and qualified dividends.
        filing_status: Filing status of the unit.
        config: Per-model config. Defaults to the packaged defaults.
    """
    gains = max(0.0, preferential_income)
    if gains <= 0:
        return 0.0
    ordinary = max(0.0, ordinary_income)
    brackets = get_capital_gains_brackets(filing_status, config)
    preferential_tax = apply_brackets(ordinary + gains, brackets) - apply_brackets(ordinary, brackets)
    at_ordinary_rates = federal_income_tax(ordinary + gains, filing_status, config) - federal_income_tax(
        ordinary, filing_status, config
    )
    return min(preferential_tax, at_ordinary_rates)


def capital_loss_limit(filing_status: FilingStatus, config: "FinancialConfig | None" = None) -> float:
    """The net capital loss a return deducts against other income in a year (IRC §1211(b)(1), Schedule D line 21):
    half as much on a separate return."""
    limit = _fin(config).tax.federal.capital_loss_ordinary_offset
    return limit / 2 if filing_status == FilingStatus.MARRIED_FILING_SEPARATELY else limit


def net_investment_income_tax(
    net_investment_income: float,
    magi: float,
    filing_status: FilingStatus,
    config: "FinancialConfig | None" = None,
) -> float:
    """Net investment income surtax (IRC §1411).

    Levied at a flat rate on the lesser of net investment income and the amount by which modified
    AGI exceeds the filing-status threshold. The thresholds have never been inflation-indexed, so
    they are held fixed even when the rest of the tax parameters are projected forward — the real
    fiscal drag that creates is a genuine feature of the statute, not a modeling shortcut.

    Args:
        net_investment_income: Interest, dividends and capital gains for the year, less the net capital loss deducted.
        magi: Modified adjusted gross income (a pre-deduction figure).
        filing_status: Filing status of the unit.
        config: Per-model config. Defaults to the packaged defaults.
    """
    if net_investment_income <= 0:
        return 0.0
    niit = _fin(config).tax.federal.niit
    threshold = niit.threshold_for(filing_status)
    excess = max(0.0, magi - threshold)
    return min(net_investment_income, excess) * (niit.rate / 100)


def max_tax_rate(filing_status: FilingStatus, config: "FinancialConfig | None" = None) -> float:
    """Get maximum tax rate for filing status"""
    return _fin(config).get_max_tax_rate(filing_status)
