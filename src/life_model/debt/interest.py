# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a debt's balance costs: the interest part of a :class:`~life_model.debt.base.Debt`.

:class:`MonthlyInterest` charges a twelfth of the annual rate on the balance each month (loans, cards, home equity lines).
:class:`ActualDaysInterest` counts the days between transactions and charges the annual rate over 365 (a bridge).
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from math import isfinite
from typing import Literal

from .terms import MortgageRateCompounding, mortgage_rate_on_monthly_basis

__all__ = ["ActualDaysInterest", "ActualDaysMode", "Interest", "MonthlyInterest", "to_cents"]

ActualDaysMode = Literal["simple", "compound_monthly", "monthly_interest"]
ACTUAL_DAYS_MODES = ("simple", "compound_monthly", "monthly_interest")

_CENT = Decimal("0.01")
_ZERO = Decimal(0)


def to_cents(amount: Decimal) -> Decimal:
    """``amount`` rounded to whole cents, half up."""
    return amount.quantize(_CENT, rounding=ROUND_HALF_UP)


class Interest:
    """What a balance costs at an annual rate (see the module docstring)."""

    def __init__(self, rate_pct: float):
        #: Annual rate, percent.
        self.rate_pct = rate_pct

    def on(self, balance: float, period: str = "month") -> float:
        """Interest on ``balance`` for a ``"month"`` (a twelfth of a year's) or a ``"year"``."""
        annual = balance * (self.rate_pct / 100)
        if period == "year":
            return annual
        if period == "month":
            return annual / 12
        raise ValueError(f"Unknown period {period!r}; expected 'month' or 'year'")


class MonthlyInterest(Interest):
    """Interest charged once a month, at a twelfth of the annual rate.

    A rate quoted with semiannual compounding (a Canadian fixed-rate mortgage) is converted: ``rate_pct`` is the annual
    rate on a monthly basis, and ``quoted_rate_pct`` the lender's.
    """

    def __init__(self, quoted_rate_pct: float, compounding: MortgageRateCompounding = "monthly"):
        super().__init__(mortgage_rate_on_monthly_basis(quoted_rate_pct, compounding))
        self.quoted_rate_pct = quoted_rate_pct
        self.compounding: MortgageRateCompounding = compounding


class ActualDaysInterest(Interest):
    """Interest on the actual days a principal is outstanding, at the annual rate over 365.

    ``mode`` is what happens to it: it accrues on the principal alone (``"simple"``), joins the interest-bearing balance at
    each month end (``"compound_monthly"``), or is billed each month (``"monthly_interest"``). Amounts are exact decimals.
    """

    def __init__(
        self,
        rate_pct: float,
        *,
        mode: ActualDaysMode = "simple",
        accrued: float | Decimal = _ZERO,
        accrued_through: date | None = None,
        capitalized: float | Decimal = _ZERO,
    ):
        """ActualDaysInterest

        Args:
            rate_pct: Annual rate, percent.
            mode: What happens to the interest.
            accrued: Unpaid interest at the start, which can include fractions of a cent.
            accrued_through: The date ``accrued`` was figured to.
            capitalized: Interest that has already joined the balance, in whole cents (``"compound_monthly"``).
        """
        if not isfinite(rate_pct) or rate_pct < 0:
            raise ValueError("A bridge rate must be finite and non-negative")
        if mode not in ACTUAL_DAYS_MODES:
            raise ValueError(f"Bridge interest_mode must be one of {ACTUAL_DAYS_MODES}")
        super().__init__(rate_pct)
        self.mode: ActualDaysMode = mode
        self.accrued = Decimal(str(accrued))
        self.accrued_through = accrued_through
        self.capitalized = Decimal(str(capitalized))
        if not self.accrued.is_finite() or self.accrued < 0:
            raise ValueError("Opening bridge interest must be non-negative and requires drawn principal")
        if (
            not self.capitalized.is_finite()
            or self.capitalized < 0
            or self.capitalized != to_cents(self.capitalized)
            or (self.capitalized and mode != "compound_monthly")
        ):
            raise ValueError(
                "Opening capitalized bridge interest must be non-negative whole cents and requires "
                "compound_monthly with drawn principal"
            )

    @property
    def owed(self) -> Decimal:
        """All the interest owed today, in whole cents."""
        return self.capitalized + to_cents(self.accrued)

    def accrued_at(self, principal: Decimal, when: date) -> Decimal:
        """The interest accrued on ``principal`` by ``when``, less what has been capitalized."""
        if self.accrued_through is None:
            return _ZERO
        days = (when - self.accrued_through).days
        if days < 0:
            raise ValueError("A bridge transaction cannot precede accrued-through")
        rate = Decimal(str(self.rate_pct)) / 100
        return self.accrued + (principal + self.capitalized) * rate * days / 365

    def accrue(self, principal: Decimal, when: date) -> Decimal:
        """Accrue through ``when``. Returns the whole cents this adds to what is owed."""
        accrued = self.accrued_at(principal, when)
        added = to_cents(accrued) - to_cents(self.accrued)
        self.accrued = accrued
        self.accrued_through = when if principal else None
        return added

    @property
    def monthly_fraction(self) -> Decimal:
        """A twelfth of the annual rate, as a fraction."""
        return Decimal(str(self.rate_pct)) / 1200

    def collect(self) -> Decimal:
        """The accrued interest is paid: returns it, in whole cents."""
        paid = to_cents(self.accrued)
        self.accrued = _ZERO
        return paid

    def capitalize(self) -> None:
        """Add the accrued interest, in whole cents, to the interest-bearing balance."""
        self.capitalized += self.collect()

    def clear(self) -> None:
        """Nothing is owed any more."""
        self.capitalized = self.accrued = _ZERO
        self.accrued_through = None
