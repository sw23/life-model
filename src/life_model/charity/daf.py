# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import copy
import html
from typing import TYPE_CHECKING, cast

from ..base_classes import Investment
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import Event, LifeModel

if TYPE_CHECKING:
    from ..people.person import Person


class DonorAdvisedFund(Investment):
    STATS_OWNED = frozenset({"stat_charitable_donations", "stat_daf_balance"})
    BALANCE_STAT = "stat_daf_balance"

    def __init__(
        self,
        person: "Person",
        fund_name: str,
        balance: float = 0,
        growth_rate: float = 7.0,
        management_fee: float = 0.6,
        distribution_rate: float = 5.0,
        *,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Models a donor advised fund for a person

        Args:
            person: The person to which this fund belongs
            fund_name: Name of the donor advised fund
            balance: Current balance in the fund
            growth_rate: Expected annual growth rate percentage (default 7%)
            management_fee: Annual management fee percentage (default 0.6%)
            distribution_rate: Percentage of balance to distribute to charity annually (default 5%)
        """
        super().__init__(person, balance, growth_rate, jurisdiction=jurisdiction, currency=currency)
        self.fund_name = fund_name
        self.management_fee = management_fee
        self.distribution_rate = distribution_rate

        # Track stats
        self.stat_charitable_donations = 0  # Distributions to charity this year
        self.stat_total_donated = 0  # Total distributed to charity over lifetime
        self.stat_contributions_this_year = 0  # Contributions made this year (for tax deductions)
        #: This year's contributions by the currency each left the donor's banks in (the donor's), for a tax system
        #: that deducts them in its own currency.
        self.contributions_by_currency: dict[str, float] = {}
        self.stat_total_contributions = 0  # Total contributed to DAF over lifetime
        self.stat_management_fees_paid = 0  # Total management fees paid over lifetime

        # Register with the model registry
        model = cast(LifeModel, person.model)
        model.registries.donor_advised_funds.register(person, self)

    def calculate_growth(self) -> float:
        """Calculate investment growth based on growth rate"""
        return self.balance * (self.growth_rate / 100)

    def get_balance(self) -> float:
        return self.balance

    def deposit(self, amount: float) -> bool:
        """Add funds directly to the DAF balance.

        This does NOT create a tax deduction: only a cash contribution from the person's bank
        account (see :meth:`contribute`) is deductible. Depositing without cash leaving the
        person's accounts must not reduce their taxes.

        Args:
            amount: Amount to add to the balance.

        Returns:
            True if successful, False otherwise.
        """
        if amount <= 0:
            return False
        self.balance += amount
        return True

    def withdraw(self, amount: float) -> float:
        """Withdraw amount from DAF (not typically used - distributions go to charity)

        Args:
            amount: Amount to withdraw

        Returns:
            Actual amount withdrawn
        """
        actual_withdrawal = min(amount, self.balance)
        self.balance -= actual_withdrawal
        return actual_withdrawal

    def year_so_far(self) -> dict:
        """What was contributed this year, in the donor's currency."""
        given = self.contributions_by_currency.items()
        contributed = sum(self._converted(amount, currency, self.person.currency) for currency, amount in given)
        return {"contributed": contributed} if contributed else {}

    def resume_year(self, figures) -> None:
        contributed = figures.get("contributed", 0.0)
        self.stat_contributions_this_year = contributed
        self.contributions_by_currency = {self.person.currency: contributed} if contributed else {}

    #: The fund's money has been given to the sponsoring charity: it is not the household's.
    IN_NET_WORTH = False

    def settle_donor_death(self, successor: "Person | None") -> None:
        """Go on with ``successor`` (the surviving spouse, or whoever inherits) as the fund's adviser: the money is the
        sponsoring charity's (IRC §4966(d)(2)(A)(ii)), so it passes outside the estate. With nobody to advise it, the
        fund leaves the simulation.

        What was contributed this year stays registered to the donor, for the return of the year: the joint one, or
        their own.
        """
        if successor is None:
            self.remove()
            return
        donor, funds = self.person, cast(LifeModel, self.person.model).registries.donor_advised_funds
        funds.unregister(donor, self)
        funds.register(donor, copy.copy(self))
        self.person = successor
        self.stat_contributions_this_year = 0
        self.contributions_by_currency = {}
        funds.register(successor, self)

    def _converted(self, amount: float, currency: str, into: str) -> float:
        """``amount`` of ``currency`` in ``into`` at this month's rate."""
        return amount if currency == into else cast(LifeModel, self.person.model).fx.convert(amount, currency, into)

    def contribute(self, amount: float) -> float:
        """Contribute to DAF from person's bank account (creates tax deduction). The exchange spread of a bank in
        another currency than the fund's is a cost beside the gift.

        Args:
            amount: Amount to contribute, in the donor's currency

        Returns:
            Amount actually contributed, in the donor's currency
        """
        model, currency = cast(LifeModel, self.person.model), self.person.currency
        # Where a conversion costs a spread, the banks pay the fund in its own currency, so that each converts only what
        # it has in another one. Without a spread it is the same money in either, and the donor's needs no rounding.
        paid_in = self.currency if model.multi_currency and model.fx.cost_pct else currency
        wanted = self._converted(amount, currency, paid_in)
        # Withdraw from person's bank account
        # Note: deduct_from_bank_accounts returns amount that COULD NOT be deducted
        remaining_balance = self.person.deduct_from_bank_accounts(
            wanted,
            kind=FlowKind.GIFT,
            sink=f"{self.fund_name} donor-advised fund",
            cause="DAF contribution",
            currency=paid_in,
        )
        amount_withdrawn = amount - self._converted(remaining_balance, paid_in, currency)

        if amount_withdrawn > 0:
            # The deduction keys off cash actually leaving the person's accounts.
            self.balance += self._converted(amount_withdrawn, currency, self.currency)
            self.stat_contributions_this_year += amount_withdrawn
            self.contributions_by_currency[currency] = (
                self.contributions_by_currency.get(currency, 0.0) + amount_withdrawn
            )
            self.stat_total_contributions += amount_withdrawn
            money = model.format_money(self.person.in_reporting(amount_withdrawn, currency))
            model.event_log.add(Event(f"{self.person.name} contributed {money} to {self.fund_name} DAF"))

        return amount_withdrawn

    def distribute_to_charity(self, amount: float) -> float:
        """Distribute funds to charity (no additional tax deduction)

        Args:
            amount: Amount to distribute

        Returns:
            Amount actually distributed
        """
        actual_distribution = min(amount, self.balance)
        if actual_distribution <= 0:
            return 0.0

        self.balance -= actual_distribution
        self.stat_charitable_donations += actual_distribution
        self.stat_total_donated += actual_distribution

        # Log distribution event
        model = cast(LifeModel, self.person.model)
        model.event_log.add(
            Event(
                f"{self.fund_name} DAF distributed "
                f"{model.format_money(self.person.in_reporting(actual_distribution, self.currency))} to charity"
            )
        )

        return actual_distribution

    def apply_management_fee(self) -> float:
        """Apply annual management fee to the fund

        Returns:
            Fee amount charged
        """
        fee = self.balance * (self.management_fee / 100)
        self.balance -= fee
        self.stat_management_fees_paid += fee
        return fee

    def make_automatic_distribution(self) -> float:
        """Make automatic distribution based on distribution_rate

        Returns:
            Amount distributed
        """
        distribution_amount = self.balance * (self.distribution_rate / 100)
        return self.distribute_to_charity(distribution_amount)

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Fund Name: {html.escape(self.fund_name)}</li>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Growth Rate: {self.growth_rate}%</li>"
        desc += f"<li>Management Fee: {self.management_fee}%</li>"
        desc += f"<li>Distribution Rate: {self.distribution_rate}%</li>"
        desc += f"<li>Total Contributed: ${self.stat_total_contributions:,.2f}</li>"
        desc += f"<li>Total Distributed: ${self.stat_total_donated:,.2f}</li>"
        desc += "</ul>"
        return desc

    def on_year_start(self):
        """Reset stats before the year begins"""
        # Reset this year's stats
        self.stat_charitable_donations = 0
        self.stat_contributions_this_year = 0
        self.contributions_by_currency = {}

    def step(self):
        """No monthly work: the fund is not the household's money, so it is grown once a year."""

    def apply_growth(self):
        """Apply a year of growth at the annual rate (the fund is updated once a year)."""
        growth = self.calculate_growth()
        self.balance += growth
        self.stat_growth_history.append(growth)
        self._post_growth(growth)
        return growth

    def on_year_end(self):
        """Execute annual DAF logic at year end: apply growth, fees, and distributions."""
        # Apply growth first
        self.apply_growth()

        # Then apply management fee on the grown balance
        self.apply_management_fee()

        # Then make automatic distribution from the fee-adjusted balance
        self.make_automatic_distribution()

        # Track balance history (same as parent Investment.step() does)
        self.stat_balance_history.append(self.balance)
