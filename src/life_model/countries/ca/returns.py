# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The records of a Canadian return: the income it starts from, its parts and the return itself.

* :class:`CAIncome` is one person's year of income as the Canadian return reads it: every income entry, converted
  into CAD at the rate of its own month (:meth:`CATaxSystem.income
  <life_model.countries.ca.tax_system.CATaxSystem.income>`).
* :class:`TaxPart` is what one part of the return computes: the federal tax (feature ``federal_tax``), a
  province's tax (``ontario_tax``) or the payroll contributions settled on the return (``payroll``).
* :class:`CAReturn` is the return (``TaxResult.detail`` of the Canadian system): the income, the parts, and the
  form lines the parts report (``"T1:15000"``), which the household goldens compare and ``explain()`` prints.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ...currency import format_money
from ...tax.income import IncomeEntry, IncomeType

__all__ = ["NO_PART", "CAIncome", "CAIncomeItem", "CAReturn", "TaxPart"]


@dataclass(frozen=True)
class CAIncomeItem:
    """One income entry of the year: the entry, the month it belongs to, and in CAD its ``amount`` (what was
    received: a public pension benefit's gross; less Canada's part of what each country's system excludes) and
    ``gross``."""

    entry: IncomeEntry
    month: int
    amount: float
    gross: float = 0.0

    @property
    def income_type(self) -> IncomeType:
        return self.entry.income_type


@dataclass(frozen=True)
class CAIncome:
    """One person's income for a tax year, in CAD: the year's entries, then any hypothetical additions the
    coordinator passed (a prospective draw or sale)."""

    year: int
    items: tuple[CAIncomeItem, ...] = ()

    def total(self, *types: IncomeType) -> float:
        """The ``amount`` of the items of ``types`` (every item when none is given)."""
        return sum(item.amount for item in self.items if not types or item.income_type in types)

    def by_type(self) -> dict[IncomeType, float]:
        """The ``amount`` summed by income type, in the order each type first appears."""
        out: dict[IncomeType, float] = {}
        for item in self.items:
            out[item.income_type] = out.get(item.income_type, 0.0) + item.amount
        return out


@dataclass(frozen=True)
class TaxPart:
    """What one part of a Canadian return computes, in CAD.

    * ``tax``: the part's income tax after its non-refundable credits (``credits_nonrefundable``, reported
      separately for the neutral totals);
    * ``other_taxes``: taxes the part levies that are not income tax (the OAS recovery tax, the Ontario Health
      Premium);
    * ``credits_refundable``: refundable credits, which reduce the total and may make it negative;
    * ``marginal_rate``: the part's marginal rate, percent;
    * ``lines``: the form lines the part fills, by ``"<form>:<line>"`` (``"T1:26000"``, ``"ON428:61500"``);
    * ``detail``: the part's own record, for the parts and the settlement that read it (the federal part's
      :class:`~life_model.countries.ca.t1.T1Return`).

    The part's contribution to the year's tax is :attr:`total`.
    """

    tax: float = 0.0
    credits_nonrefundable: float = 0.0
    credits_refundable: float = 0.0
    other_taxes: float = 0.0
    marginal_rate: float = 0.0
    lines: Mapping[str, float] = field(default_factory=dict)
    detail: Any = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "lines", MappingProxyType(dict(self.lines)))

    @property
    def total(self) -> float:
        """``tax + other_taxes - credits_refundable``."""
        return self.tax + self.other_taxes - self.credits_refundable


#: A part that computes nothing (a person with no Canadian pay has no payroll part).
NO_PART = TaxPart()


@dataclass(frozen=True)
class CAReturn:
    """One person's Canadian return for ``year`` (the Canadian ``TaxResult.detail``), in CAD."""

    person_id: int
    year: int
    province: str
    income: CAIncome
    federal: TaxPart
    provincial: TaxPart
    payroll: TaxPart = NO_PART
    withheld: float = 0.0
    instalments: float = 0.0
    #: The taxes on over-contributions to registered plans, on returns of their own (not part of the T1's lines).
    registered: TaxPart = NO_PART
    #: What a last return's gifts give back of the year before's tax (a T1 adjustment, not part of this T1's lines).
    year_before: TaxPart = NO_PART

    @property
    def lines(self) -> dict[str, float]:
        """Every form line the parts report (the federal part's first), then the return's own: total payable (43500), tax
        deducted (43700), instalments (47600), provincial credits (47900) and the balance owing or refund (48500), then the
        taxes with returns of their own (T1-OVP, RC243) and the adjustment of the return of the year before."""
        credits = self.provincial.credits_refundable
        payable = self.federal.total + self.provincial.total + credits + self.payroll.other_taxes
        balance = payable - self.payroll.credits_refundable - self.withheld - self.instalments - credits
        out = {**self.federal.lines, **self.provincial.lines, **self.payroll.lines, "T1:43500": payable}
        if self.withheld:
            out["T1:43700"] = self.withheld
        if self.instalments:
            out["T1:47600"] = self.instalments
        if credits:
            out["T1:47900"] = credits
        out["T1:48500"] = balance
        out.update(self.registered.lines)
        out.update(self.year_before.lines)
        return out

    def explain_lines(self) -> list[str]:
        """The detail ``explain()`` prints under the return's neutral totals: the parts, then the form lines."""
        money = _cad
        out = [
            f"- Federal tax {money(self.federal.total)}; {self.province} tax {money(self.provincial.total)}"
            + (f"; payroll on the return {money(self.payroll.total)}" if self.payroll.lines else "")
            + (f"; over-contributions {money(self.registered.total)}" if self.registered is not NO_PART else "")
            + (
                f"; gifts claimed on the year before's return {money(self.year_before.total)}"
                if self.year_before.lines
                else ""
            )
        ]
        out += [f"- {key}: {money(value)}" for key, value in self.lines.items()]
        return out

    def to_dict(self) -> dict[str, Any]:
        """The return as JSON-ready data (the form lines and the parts' totals)."""
        return {
            "person_id": self.person_id,
            "year": self.year,
            "province": self.province,
            "income": {income_type.value: amount for income_type, amount in self.income.by_type().items()},
            "federal": self.federal.total,
            "provincial": self.provincial.total,
            "payroll": self.payroll.total,
            "registered": self.registered.total,
            **({"year_before": self.year_before.total} if self.year_before.lines else {}),
            "withheld": self.withheld,
            "instalments": self.instalments,
            "lines": self.lines,
        }


def _cad(value: float) -> str:
    """``value`` to the cent, without the sign of a negative amount that rounds to nothing."""
    return format_money(round(value, 2) or 0.0, "CAD", cents=True)
