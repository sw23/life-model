# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from typing import TYPE_CHECKING

from ..person_rules import get_income_taxes_due, withdraw_from_pretax_401ks
from ..tax.tax import TaxesDue

if TYPE_CHECKING:
    from ....people.person import Person


class TaxCalculationService:
    """Single-person pre-tax 401k withdrawal planning.

    Sizing is side-effect free and exact: the gross withdrawal is the fixed point of
    ``gross = expenses + taxes(gross) - bank``, the same solve the tax unit uses at settlement, so it
    needs no max-marginal-rate safety buffer. Execution is a separate step.

    Taxes come from ``Person.get_income_taxes_due``, which is the settlement tax path
    (``TaxUnit([person])``), so this planner and settlement cannot disagree. The engine itself
    sizes withdrawals at the tax-unit level (``TaxUnit.settle_year``); this service is a
    single-person planning helper.
    """

    def __init__(self, person: "Person"):
        self.person = person

    def calculate_pretax_401k_withdrawal_needed(self, total_expenses: float) -> float:
        """Calculate how much needs to be withdrawn from pre-tax 401k accounts

        Args:
            total_expenses: Total expenses including bills and current taxes

        Returns:
            Amount needed from pre-tax 401k (0 if the bank balance and the cash held outside a bank are sufficient)
        """
        return max(0, total_expenses - self.person.bank_account_balance - self.person.cash)

    def calculate_taxes_on_401k_withdrawal(self, withdrawal_amount: float) -> float:
        """Additional taxes (and any early-withdrawal penalty) a pre-tax withdrawal would trigger.

        Args:
            withdrawal_amount: Amount being withdrawn from pre-tax 401k

        Returns:
            The exact increase in this year's taxes due to the withdrawal.
        """
        if withdrawal_amount <= 0:
            return 0.0
        taxes_before = get_income_taxes_due(self.person)
        taxes_after = get_income_taxes_due(self.person, withdrawal_amount)
        return taxes_after.total - taxes_before.total

    def size_401k_withdrawal(self, expenses_without_taxes: float) -> float:
        """Pre-tax withdrawal that covers ``expenses_without_taxes`` plus the taxes it triggers.

        Side-effect free. The map is a contraction because the marginal rate (plus penalty) stays
        below 100%, so it converges in a handful of iterations.
        """
        bank = self.person.bank_account_balance + self.person.cash
        gross = 0.0
        for _ in range(100):
            needed = max(0.0, expenses_without_taxes + get_income_taxes_due(self.person, gross).total - bank)
            if abs(needed - gross) < 0.001:
                return needed
            gross = needed
        return gross

    def calculate_total_401k_withdrawal(self, expenses_without_taxes: float) -> tuple[float, TaxesDue]:
        """Size and perform the pre-tax withdrawal needed to cover expenses plus taxes.

        Args:
            expenses_without_taxes: Total expenses excluding taxes

        Returns:
            Tuple of (total_withdrawal_amount, final_taxes_due)
        """
        total_withdrawal = self.size_401k_withdrawal(expenses_without_taxes)
        if total_withdrawal > 0:
            withdraw_from_pretax_401ks(self.person, total_withdrawal)
        return total_withdrawal, get_income_taxes_due(self.person)
