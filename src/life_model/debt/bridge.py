# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Secured short-term credit with dated cash payments and configurable actual-days/365 interest."""

import html
from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import TYPE_CHECKING, ClassVar

from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import snap_money
from ..parts import PartAttribute
from .base import Debt
from .interest import ActualDaysInterest, ActualDaysMode, to_cents
from .lien import HomeLien
from .repayment import DatedRepayment

if TYPE_CHECKING:
    from ..housing.home import Home
    from ..people.person import Person

BridgeInterestMode = ActualDaysMode

_CENT = Decimal("0.01")
_ZERO = Decimal(0)


class DatedBridgeLine(Debt):
    """Approved credit secured by the borrower's home, drawn and repaid on dates.

    Accrued interest counts as a liability. The credit limit applies to drawn principal plus any
    capitalized interest. ``interest_mode`` controls whether actual-days/365 interest accrues
    simply on drawn principal (``"simple"``), capitalizes into the interest-bearing balance at
    each calendar month end (``"compound_monthly"``), or is billed monthly through the household
    payment waterfall (``"monthly_interest"``). Everything owed is due on ``maturity``, when the line closes; without one it
    is owed until it is repaid or the home is sold.
    """

    interest_sink = "bridge interest"
    # The month's dated draws, repayments and home sales come before the maturity.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"events": 5}

    #: The home securing the line.
    home = PartAttribute("lien")
    interest_mode = PartAttribute("interest", "mode")
    accrued_interest = PartAttribute("interest", "accrued")
    accrued_through = PartAttribute("interest")
    capitalized_interest = PartAttribute("interest", "capitalized")
    maturity = PartAttribute("repayment")

    def __init__(
        self,
        owner: "Person",
        *,
        home: "Home",
        credit_limit: float,
        rate_pct: float,
        name: str | None = None,
        drawn_principal: float = 0.0,
        accrued_interest: float | Decimal = _ZERO,
        accrued_through: date | None = None,
        interest_mode: BridgeInterestMode = "simple",
        capitalized_interest: float | Decimal = _ZERO,
        maturity: date | None = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        if home.person is not owner or home.sold:
            raise ValueError("A bridge line must be secured by the borrower's active home")
        interest = ActualDaysInterest(
            rate_pct,
            mode=interest_mode,
            accrued=accrued_interest,
            accrued_through=accrued_through,
            capitalized=capitalized_interest,
        )
        limit, principal = Decimal(str(credit_limit)), Decimal(str(drawn_principal))
        if (
            not limit.is_finite()
            or not principal.is_finite()
            or not 0 <= principal <= limit
            or limit != to_cents(limit)
            or principal != to_cents(principal)
        ):
            raise ValueError("Opening principal and approved credit must be non-negative cents, within the limit")
        if (interest.accrued or interest.capitalized) and not principal:
            raise ValueError("Opening bridge interest requires drawn principal")
        if (principal > 0) != (accrued_through is not None):
            raise ValueError("Supply an accrued-through date exactly when there is opening principal")
        if accrued_through is not None and accrued_through > date(owner.model.year, owner.model.month, 1):
            raise ValueError("Opening interest cannot be accrued past the simulation start")
        if maturity is not None and maturity < date(owner.model.year, owner.model.month, 1):
            raise ValueError("A bridge line cannot mature before the simulation starts")
        # A line secured by a home sits where the home does, in its currency.
        super().__init__(
            owner,
            jurisdiction=home.jurisdiction if jurisdiction is None else jurisdiction,
            currency=home.currency if currency is None else currency,
        )
        self.name = name or f"Bridge on {home.name}"
        self.credit_limit = credit_limit
        #: The part of the balance that was drawn (the rest is interest), in whole cents.
        self.drawn_principal = principal
        self.interest: ActualDaysInterest = interest
        self.repayment = DatedRepayment(maturity).attach(self)
        self.lien = HomeLien(home).attach(self)
        self._balance_changed()
        self.model.registries.home_equity_lines.register(owner, self)
        self.model.ledger.post_opening(self, self.principal, liability=True)

    @property
    def balance(self) -> float:
        """Everything owed: the drawn principal and the interest on it (:attr:`principal`)."""
        return self.principal

    def _balance_changed(self) -> None:
        self.principal = float(self.drawn_principal + self.interest.owed)

    def get_available_credit(self) -> float:
        return (
            0.0
            if self.home.sold
            else float(max(_ZERO, Decimal(str(self.credit_limit)) - self.drawn_principal - self.interest.capitalized))
        )

    def next_month(self) -> date:
        """The first of the month after the simulated one: the date a month's interest runs to."""
        year, month = self.model.year, self.model.month
        return date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)

    def bring_current(self, when: date) -> None:
        """Book interest through ``when``: it is charged, and counted in the interest stats, as it accrues."""
        charged = float(self.interest.accrue(self.drawn_principal, when))
        self._balance_changed()
        self.interest_paid_this_year += charged
        self.person.stat_interest_paid = snap_money(
            self.person.stat_interest_paid + self.person.in_reporting(charged, getattr(self, "currency", None))
        )
        self.model.ledger.post(
            charged,
            FlowKind.DEBT_SERVICE,
            from_account=self,
            sink=self.interest_sink,
            cause=f"Bridge interest accrued through {when.isoformat()}",
            agent=self.person,
        )

    def _check_month(self, when: date) -> None:
        if (self.model.year, self.model.month) != (when.year, when.month):
            raise ValueError("A bridge transaction must execute in its scheduled month")

    def draw(self, amount: float, *, when: date) -> float:
        """Draw whole cents into the borrower's bank account on ``when``, within the available credit. Returns the amount
        drawn."""
        self._check_month(when)
        if self.maturity is not None and when > self.maturity:
            raise ValueError("A bridge draw cannot come after the line matures")
        bank = self.person.primary_bank_account
        if bank is None or bank.reserve:
            raise ValueError("A bridge draw requires a spendable bank account")
        requested = Decimal(str(amount))
        capacity = Decimal(str(self.get_available_credit()))
        if not requested.is_finite() or not 0 < requested <= capacity or requested != to_cents(requested):
            raise ValueError("Bridge draw must be positive whole cents within available approved credit")
        self.bring_current(when)
        drawn = float(requested)
        cause = f"draw on {self.name}"
        self.drawn_principal += requested
        self.interest.accrued_through = when
        self._balance_changed()
        self.person.receive_cash(drawn, source=cause, kind=FlowKind.BORROW, from_account=self, cause=cause)
        return drawn

    def events(self) -> None:
        """At maturity, repay everything owed (:meth:`repay`) and close the line."""
        due = self.maturity
        if due is None or (due.year, due.month) != (self.model.year, self.model.month) or self.person.is_deceased:
            return
        self.repay(due)
        self.credit_limit = 0.0

    def post_step(self) -> None:
        # A line still owned by a decedent was discharged with an estate that had no heir (an heir or
        # surviving spouse takes the line over); like the estate's other debts, it is frozen.
        if self.drawn_principal and not self.person.is_deceased:
            self.bring_current(self.next_month())
            if self.interest.mode == "compound_monthly":
                self.interest.capitalize()
                self._balance_changed()

    def repay(self, when: date, *, cash_floor: float = 0.0) -> None:
        """Repay from spendable cash above the floor and carry any gap as debt due next month."""
        self._check_month(when)
        floor = Decimal(str(cash_floor))
        if not floor.is_finite() or floor < 0 or floor != to_cents(floor):
            raise ValueError("The cash floor must be a non-negative amount in whole cents")
        if not self.drawn_principal:
            return
        self.bring_current(when)
        payoff = self.drawn_principal + self.interest.owed
        cash = Decimal(str(snap_money(self.person.usable_bank_balance))).quantize(_CENT, rounding=ROUND_DOWN)
        cash_payment = min(payoff, max(_ZERO, cash - floor))
        cause = f"Repay bridge on {when.isoformat()}"
        undrawn = self.person.deduct_from_bank_accounts(
            float(cash_payment), kind=FlowKind.DEBT_SERVICE, to_account=self, include_reserve=False, cause=cause
        )
        self.person.add_debt(
            snap_money(float(payoff - cash_payment) + undrawn),
            kind=FlowKind.DEBT_SERVICE,
            to_account=self,
            cause=cause,
            defer_until_next_month=True,
        )
        self._clear()

    def _clear(self) -> None:
        if self.drawn_principal:
            self.stat_principal_payment_history.append(float(self.drawn_principal))
            interest_paid = float(self.interest.owed)
            if self.interest.mode != "monthly_interest" or interest_paid > 0:
                self.stat_interest_payment_history.append(interest_paid)
        self.drawn_principal = _ZERO
        self.interest.clear()
        self._balance_changed()

    def payoff_amount(self, when: date) -> float:
        interest = self.interest
        return float(
            self.drawn_principal + interest.capitalized + to_cents(interest.accrued_at(self.drawn_principal, when))
        )

    def close(self, paid: float) -> None:
        self._clear()
        self.credit_limit = 0.0

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Bridge: {html.escape(self.name)}</li>"
        desc += f"<li>Credit Limit: ${self.credit_limit:,.2f}</li>"
        desc += f"<li>Balance: ${self.principal:,.2f} (interest ${float(self.interest.owed):,.2f})</li>"
        desc += f"<li>Interest Rate: {self.yearly_interest_rate}%</li>"
        desc += "</ul>"
        return desc
