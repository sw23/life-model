# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import html
from typing import ClassVar

from ..base_classes import FinancialAccount
from ..economy import annual_to_monthly
from ..frame_columns import reports_country_stats
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import compound_interest
from ..people.person import Person
from ..tax.income import IncomeType

#: ``compounding`` choices and the number of compounding periods per year each means.
COMPOUNDING_PERIODS = {"monthly": 12, "annual": 1}


class BankAccount(FinancialAccount):
    """A cash account (checking/savings) paying interest.

    ``interest_pct`` is a nominal annual rate (APR, percent) compounded ``compounding`` times a
    year, so the effective yield (APY) is ``(1 + APR / n) ** n - 1``: a 5% APR compounded monthly
    yields 5.116%; pass ``compounding="annual"`` when the rate you have is an APY. Without one the
    account earns the economy's cash yield, which is an effective yearly rate whatever ``compounding``
    says: 4% on 100,000 is 4,000 in a year, as for the cash of an investment account. The yield is that of the
    account's own currency (``economy.currencies``); an account in a currency the economy has no series for earns
    nothing without a stated rate (the spec validator's ``missing_cash_yield`` warning).

    Interest accrues monthly in the ``step`` stage before the month's bills are paid (priority -10,
    like investment growth): ``APR / 12`` a month when compounded monthly, ``(1 + APY)^(1/12) - 1``
    when the rate is an annual-compounding APY, the economy's own monthly rate without a stated rate. It is posted to the owner's income ledger as ordinary
    :attr:`~life_model.tax.income.IncomeType.INTEREST` income (net investment income for the §1411
    surtax), so it is taxed with the year's return. Year-end statistics are taken in
    ``collect_stats``.
    """

    # Accrue interest before tax-unit settlement (0) so the interest is on this year's return.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"step": -10}

    def __init__(
        self,
        owner: Person,
        *,
        company: str = "Bank",
        type: str = "Bank",
        balance: float = 0,
        interest_pct: float | None = None,
        compounding: str | None = None,
        reserve: bool = False,
        joint_owner: Person | None = None,
        joint_primary: bool = False,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Class modeling bank accounts

        Args:
            owner (Person): Person that owns the Bank Account.
            company (str): Company at which the bank account belongs.
            type (str, optional): Type of account. Defaults to 'Bank'.
            balance (float, optional): Balance of account. Defaults to 0.
            interest_pct (float, optional): Nominal annual interest rate (APR, percent). If None, the account earns
                the economy's cash yield in its own currency, an effective yearly rate: say 0 for a checking account
                that pays nothing.
            compounding (str, optional): ``"monthly"`` or ``"annual"`` compounding of
                ``interest_pct`` (the economy's yield does not use it). Defaults to the configured
                ``accounts.bank.compound_rate`` (monthly).
            reserve (bool, optional): An emergency reserve: income is not deposited here
                and the household waterfall draws it only after every other source (the ``reserve``
                step). Defaults to False.
            joint_owner (Person, optional): The spouse who owns the account jointly with ``owner``. Either
                spouse's income can be paid in (the joint owner's lands here when they have no spending bank
                account of their own, or when ``joint_primary``), the joint owner can pay from it, its interest
                is split half and half between their returns, and it passes to the survivor at a death,
                outside the estate. It stays registered under ``owner``.
            joint_primary (bool, optional): The joint owner's income is paid here even when they have bank
                accounts of their own.

        Every argument after ``owner`` is keyword-only.
        """
        interest_rate = interest_pct
        super().__init__(owner, balance, jurisdiction=jurisdiction, currency=currency)
        self.company = company
        self.type = type
        #: Whether this is an emergency reserve (drawn last by the waterfall, never receives income).
        self.reserve = reserve
        self.joint_owner = joint_owner
        self.joint_primary = joint_primary
        bank_config = self.model.base_config.accounts.bank
        # An explicit interest_rate overrides the economy; None defers to the economy's cash yield in the account's
        # currency, re-read each month.
        self._interest_rate_override = interest_rate
        if compounding is None:
            self.compound_rate = bank_config.compound_rate
        elif compounding in COMPOUNDING_PERIODS:
            self.compound_rate = COMPOUNDING_PERIODS[compounding]
        else:
            raise ValueError(f"Unknown compounding {compounding!r}; expected one of {list(COMPOUNDING_PERIODS)}")

        self.stat_total_interest = 0
        self.stat_useable_balance = 0

        # Register with the model registry
        self.model.registries.bank_accounts.register(owner, self)

    @property
    def interest_rate(self) -> float:
        """Annual interest rate (percent): the account's own rate if set (an APR, compounded ``compound_rate`` times
        a year), else the economy's cash yield in the account's currency this year (an effective rate; 0 when the
        economy has no series for the currency). :attr:`annual_yield` compares the two."""
        if self._interest_rate_override is not None:
            return self._interest_rate_override
        if not self.model.economy.has_series(self.currency):
            return 0.0
        return self.model.economy.cash_yield(self.model.year, currency=self.currency)

    @interest_rate.setter
    def interest_rate(self, value: float | None) -> None:
        self._interest_rate_override = value

    @property
    def stated_rate_pct(self) -> float | None:
        """What a year at the account's own rate earns (APY, percent); None when it earns the economy's cash yield."""
        return None if self._interest_rate_override is None else self.annual_yield

    @property
    def annual_yield(self) -> float:
        """What a year at this rate earns (APY, percent)."""
        if self._interest_rate_override is None or self.compound_rate == 1:
            return self.interest_rate
        return compound_interest(100, self.interest_rate, self.compound_rate)

    def _repr_html_(self):
        return f"{self.type} account at {html.escape(self.company)} balance: ${self.balance:,}"

    @property
    def monthly_interest_rate(self) -> float:
        """This month's interest rate (percent): the economy's rate for the month without a rate of the account's
        own; a twelfth of the APR when compounded monthly; else the monthly equivalent of the annual rate."""
        if self._interest_rate_override is None:
            if not self.model.economy.has_series(self.currency):
                return 0.0
            return self.model.economy.monthly_rate("cash_yield", currency=self.currency)
        if self.compound_rate == 12:
            return self.interest_rate / 12
        return annual_to_monthly(compound_interest(100, self.interest_rate, self.compound_rate))

    def step(self):
        # Apply this month's interest and record it as ordinary income for the year's return.
        interest = self.balance * self.monthly_interest_rate / 100
        self.balance += interest
        self.stat_total_interest += interest
        self.model.ledger.post(interest, FlowKind.INTEREST, to_account=self, source=self.company, agent=self.person)
        if interest != 0:
            self.add_income(IncomeType.INTEREST, interest, source="bank_interest")

    def collect_stats(self):
        # Year-end statistics, after the month's bills and the year's taxes were paid.
        self.stat_useable_balance = self.balance


# A pack's frame columns that a bank account reports (the U.S. ``Useable Balance``).
reports_country_stats(BankAccount)
