# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. groupings of the shared income vocabulary (Plan 35 D7, Plan 37-D5).

:class:`~life_model.tax.income.IncomeType` is every country's vocabulary; how the U.S. groups it is U.S. law
and lives here:

* :data:`PREFERENTIAL_TYPES`: taxed on the capital-gains rate schedule (long-term gains, qualified dividends);
* :data:`NON_TAXABLE_TYPES`: outside both income-tax bases (municipal interest);
* :data:`NET_INVESTMENT_TYPES`: the §1411 net investment income base;
* :data:`RETIREMENT_INCOME_TYPES`: a state's retirement-income exclusion base;
* :data:`STATE_EXEMPT_TYPES` and :func:`state_exempt_interest`: interest no state may tax (U.S. Treasury
  interest, 31 U.S.C. §3124).

The functions below total a list of entries (already in dollars) by those groupings. The
:class:`~life_model.tax.income.IncomeLedger` properties with the same names (``ordinary_taxable``,
``preferential_income``, ``net_investment_income``, ``fica_wages``, ``retirement_income``) delegate to them, for
the U.S. return and its existing callers; ``IncomeLedger.totals_by_type()`` and the raw entries are the neutral
API another tax system reads. ``life_model.tax.income`` re-exports the grouping names.
"""

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from ...tax.income import IncomeType

if TYPE_CHECKING:
    from ...tax.income import IncomeEntry

__all__ = [
    "NET_INVESTMENT_TYPES",
    "NON_TAXABLE_TYPES",
    "PREFERENTIAL_TYPES",
    "RETIREMENT_INCOME_TYPES",
    "STATE_EXEMPT_TYPES",
    "fica_wages",
    "net_investment_income",
    "ordinary_taxable",
    "preferential_income",
    "retirement_income",
    "state_exempt_interest",
]

#: Income types taxed under the preferential capital-gains rate schedule rather than the ordinary
#: brackets. These are excluded from :func:`ordinary_taxable` and surfaced separately as
#: :func:`preferential_income` so the stacking computation can see both bases.
#: Short-term gains are deliberately absent — they are taxed at ordinary rates.
PREFERENTIAL_TYPES = frozenset({IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.QUALIFIED_DIVIDEND})

#: Income types that are not part of either income-tax base (ordinary or preferential). They are
#: still recorded, because some rules look at them (Social Security provisional income).
NON_TAXABLE_TYPES = frozenset({IncomeType.TAX_EXEMPT_INTEREST})

#: Income types that make up net investment income for the §1411 surtax: interest, dividends, and
#: capital gains. Defined by inclusion rather than by subtracting excluded categories, so a new
#: income type is outside the NIIT base until it is deliberately added here. Wages, Social Security,
#: and retirement-plan distributions are statutorily excluded.
NET_INVESTMENT_TYPES = frozenset(
    {
        IncomeType.INTEREST,
        IncomeType.TREASURY_INTEREST,
        IncomeType.QUALIFIED_DIVIDEND,
        IncomeType.SHORT_TERM_CAPITAL_GAIN,
        IncomeType.LONG_TERM_CAPITAL_GAIN,
    }
)

#: Pre-tax retirement distributions and pensions: the base of a state's retirement-income exclusion.
RETIREMENT_INCOME_TYPES = (IncomeType.PRETAX_DISTRIBUTION, IncomeType.PENSION)

#: Interest no state may tax: U.S. Treasury interest (31 U.S.C. §3124). Every state pack excludes it, and the
#: ``DEFAULT`` flat rate subtracts it from the federal base. (Municipal interest, outside the federal base and
#: treated as in-state, is subtracted from a pack's base separately.)
STATE_EXEMPT_TYPES = (IncomeType.TREASURY_INTEREST,)


def ordinary_taxable(entries: "Iterable[IncomeEntry]") -> float:
    """Ordinary taxable income (the ordinary-rate base): everything but preferential and non-taxable income."""
    return sum(
        e.amount for e in entries if e.income_type not in PREFERENTIAL_TYPES and e.income_type not in NON_TAXABLE_TYPES
    )


def preferential_income(entries: "Iterable[IncomeEntry]") -> float:
    """Net long-term capital gains plus qualified dividends (the preferential-rate base), unclamped."""
    return sum(e.amount for e in entries if e.income_type in PREFERENTIAL_TYPES)


def net_investment_income(entries: "Iterable[IncomeEntry]") -> float:
    """Net investment income for the §1411 surtax base (never negative)."""
    return max(0.0, sum(e.amount for e in entries if e.income_type in NET_INVESTMENT_TYPES))


def fica_wages(entries: "Iterable[IncomeEntry]") -> float:
    """FICA-subject wages (the payroll tax base)."""
    return sum(e.fica_wages for e in entries)


def retirement_income(entries: "Iterable[IncomeEntry]") -> float:
    """Pre-tax retirement distributions and pensions (a state's retirement exclusion base)."""
    return sum(e.amount for e in entries if e.income_type in RETIREMENT_INCOME_TYPES)


def state_exempt_interest(totals_by_type: "Mapping[IncomeType, float]") -> float:
    """The interest no state may tax in ``totals_by_type`` (:data:`STATE_EXEMPT_TYPES`: Treasury interest)."""
    return totals_by_type.get(IncomeType.TREASURY_INTEREST, 0.0)
