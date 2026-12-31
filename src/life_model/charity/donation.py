# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import copy
import html
from enum import Enum
from typing import TYPE_CHECKING, ClassVar, cast

from ..ledger import FlowKind
from ..model import Event, LifeModel, LifeModelAgent

if TYPE_CHECKING:
    from ..account.brokerage import LotSale, TaxLot
    from ..people.person import Person


class DonationType(Enum):
    """Enum for donation types"""

    CASH = "Cash"
    #: Appreciated long-term shares given in kind from the donor's brokerage accounts: deducted at fair
    #: market value (30%-of-AGI limit) with no capital gain; any part the accounts can't cover is cash.
    STOCK = "Stock"
    PROPERTY = "Property"
    OTHER = "Other"
    #: A qualified charitable distribution from the donor's traditional IRAs (70½+, up to the year's
    #: limit): excluded from income, counts toward the RMD, not deductible. Before 70½ (or without an
    #: IRA) it is given in cash.
    QCD = "Qualified charitable distribution"


class Donation(LifeModelAgent):
    """A recurring gift: the year's donation is made once a year, in the first month of the year,
    from the donor's bank (deductible on that year's return). It ends with the donor, unless a spouse survives
    them (:meth:`settle_donor_death`)."""

    STATS_OWNED = frozenset({"stat_charitable_donations"})

    # Donate in pre_step after the month's income is deposited (jobs run at the default priority 0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": 10}

    def __init__(
        self,
        person: "Person",
        charity_name: str,
        annual_amount: float,
        donation_type: DonationType = DonationType.CASH,
        qualified_charity: bool = True,
        frequency_years: int = 1,
        start_year: int | None = None,
        end_year: int | None = None,
    ):
        """Models a charitable donation for a person

        Args:
            person: The person making the donation
            charity_name: Name of the charity receiving the donation
            annual_amount: Amount to donate (per frequency_years), in the donor's currency
            donation_type: Type of donation (cash, stock, property, etc.)
            qualified_charity: Whether the recipient is a charity gifts to which can be deducted (in the U.S. an
                IRC §170(c) organization), rather than a person or another cause
            frequency_years: How often to make donation (1=yearly, 2=every 2 years, etc.)
            start_year: First year to make donation (defaults to current year)
            end_year: Last year to make donation (defaults to model end)
        """
        super().__init__(person.model)
        self.person = person
        self.charity_name = charity_name
        self.annual_amount = annual_amount
        self.donation_type = donation_type
        self.qualified_charity = qualified_charity
        self.frequency_years = frequency_years
        model = cast(LifeModel, person.model)
        self.start_year = start_year if start_year is not None else model.year
        self.end_year = end_year if end_year is not None else model.end_year

        # Track donation stats
        self.stat_charitable_donations = 0  # Donations made this year
        self.stat_total_donated = 0  # Total donated over lifetime
        #: This year's gift split by how it is deducted: cash (60% limit), appreciated long-term property
        #: at fair market value (30% limit), and a QCD (excluded from income instead). In the donor's currency.
        self.cash_given_this_year = 0.0
        self.property_given_this_year = 0.0
        #: The currency of the cash gift (the donor's, which their banks pay it in) and the property gift by the
        #: currency of the account each share came from, in it, for a tax system that deducts them in its own currency.
        self.cash_currency: str | None = None
        self.property_by_currency: dict[str, float] = {}
        #: The shares given this year with each owner whose they were (one entry per owner of a joint account, with their share of
        #: it): what a tax system needs that does not deduct their whole value. Only a model with more than one country has it.
        self.shares_given: tuple[tuple[Person, LotSale], ...] = ()
        #: ``(year, amount)`` last given straight from an account (:meth:`give_from`), in the donor's currency.
        self.given_from_accounts: tuple[int, float] = (0, 0.0)

        # Register with the model registry
        model.registries.donations.register(person, self)

    def settle_donor_death(self, spouse: "Person | None") -> None:
        """Pass the giving to a surviving ``spouse``, who goes on with it as the couple's, or end it: another heir takes
        over none of it.

        What was given this year stays registered to the donor, for the return of the year: the joint one, or their own.
        """
        if spouse is None:
            self.remove()
            return
        donor, donations = self.person, self.model.registries.donations
        donations.unregister(donor, self)
        donations.register(donor, copy.copy(self))
        self.person = spouse
        self.cash_given_this_year = 0.0
        self.property_given_this_year = 0.0
        self.property_by_currency = {}
        self.shares_given = ()
        donations.register(spouse, self)

    def should_donate_this_year(self) -> bool:
        """Check if a donation should be made this year"""
        model = cast(LifeModel, self.person.model)
        current_year = model.year
        if current_year < self.start_year or current_year > self.end_year:
            return False
        years_since_start = current_year - self.start_year
        return years_since_start % self.frequency_years == 0

    def make_donation(self) -> float:
        """Process donation payment from person's bank account

        Returns:
            Amount actually donated (may be less than requested if insufficient funds)
        """
        if not self.should_donate_this_year():
            return 0.0
        model = cast(LifeModel, self.person.model)
        year, given = self.given_from_accounts
        if year == model.year:
            return given  # the year's gift was made straight from an account

        wanted = self.annual_amount
        given_in_kind = 0.0
        self.property_by_currency = {}
        self.shares_given = ()
        if self.donation_type == DonationType.STOCK:
            given_in_kind = self._give_shares(wanted)
            self.property_given_this_year = given_in_kind
        # The rest in cash. Note: deduct_from_bank_accounts returns the amount that COULD NOT be deducted.
        remaining_balance = self.person.deduct_from_bank_accounts(
            wanted - given_in_kind, kind=FlowKind.GIFT, sink=self.charity_name, cause="charitable donation"
        )
        cash = wanted - given_in_kind - remaining_balance
        self.cash_given_this_year = cash
        self.cash_currency = self.person.currency
        amount_withdrawn = cash + given_in_kind

        if amount_withdrawn > 0:
            self.stat_charitable_donations = amount_withdrawn
            self.stat_total_donated += amount_withdrawn

            # Log the donation event
            model = cast(LifeModel, self.person.model)
            money = model.format_money(self.person.in_reporting(amount_withdrawn, self.person.currency))
            model.event_log.add(Event(f"{self.person.name} donated {money} to {self.charity_name}"))

        return amount_withdrawn

    def _converted(self, amount: float, currency: str, into: str) -> float:
        """``amount`` of ``currency`` in ``into`` at this month's rate."""
        return amount if currency == into else self.person.model.fx.convert(amount, currency, into)

    def _give_shares(self, amount: float) -> float:
        """Transfer up to ``amount`` (in the donor's currency) of long-term appreciated lots from the donor's brokerage
        accounts to the charity (no sale, so no gain). Returns the fair market value given, in the donor's currency."""
        from ..account.brokerage import LotSale

        own = self.person.currency
        given = 0.0
        for account in self.person.brokerage_accounts:
            if given >= amount:
                break
            currency = account.currency
            left = amount - given
            wanted = self._converted(left, own, currency)
            lots: list[TaxLot] = []
            value = account.transfer_long_term_in_kind(wanted, taken=lots)
            if value > 0:
                model = cast(LifeModel, self.person.model)
                if model.multi_country:
                    parts, now = tuple((lot, True) for lot in lots), (model.year, model.month)
                    self.shares_given += tuple(
                        (owner, LotSale(account, now, share, parts)) for owner, share in account.income_owners()
                    )
                self.person.model.ledger.post(
                    value,
                    FlowKind.GIFT,
                    from_account=account,
                    sink=self.charity_name,
                    cause="charitable donation of appreciated shares",
                    agent=self.person,
                )
                given += left if value == wanted else self._converted(value, currency, own)
                self.property_by_currency[currency] = self.property_by_currency.get(currency, 0.0) + value
        return given

    def give_from(self, account, room: float, *, cause: str) -> float:
        """Make this year's gift straight from ``account``, up to ``room`` and what is left of the gift, before the
        month's :meth:`make_donation` (which then makes none). Several accounts may each give a part. The caller books
        what the withdrawal means for the donor's taxes. ``room`` and the amount given, which is returned, are in the
        account's currency."""
        model = cast(LifeModel, self.person.model)
        if not self.should_donate_this_year():
            return 0.0
        year, given = self.given_from_accounts
        if year != model.year:
            given = 0.0
            self.given_from_accounts = (model.year, given)
            self.stat_charitable_donations = 0
        own, currency = self.person.currency, account.currency
        left = self.annual_amount - given
        wanted = self._converted(left, own, currency)
        amount = min(wanted, room, account.balance)
        if amount <= 0:
            return 0.0
        taken = account.withdraw(amount)
        model.ledger.post(
            taken, FlowKind.GIFT, from_account=account, sink=self.charity_name, cause=cause, agent=self.person
        )
        part = left if taken == wanted else self._converted(taken, currency, own)
        self.given_from_accounts = (model.year, given + part)
        self.stat_charitable_donations += part
        self.stat_total_donated += part
        return taken

    def get_tax_deduction_amount(self) -> float:
        """This year's deductible cash gift (QCDs are excluded from income instead; appreciated shares are
        :meth:`get_property_deduction_amount`)."""
        if not self.qualified_charity:
            return 0.0
        return self.cash_given_this_year

    def get_property_deduction_amount(self) -> float:
        """This year's gift of appreciated long-term shares, deductible at fair market value (30% limit), in the donor's
        currency (:attr:`property_by_currency` has it in the accounts')."""
        if not self.qualified_charity:
            return 0.0
        return self.property_given_this_year

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Charity: {html.escape(self.charity_name)}</li>"
        desc += f"<li>Annual Amount: ${self.annual_amount:,.2f}</li>"
        desc += f"<li>Type: {self.donation_type.value}</li>"
        desc += f"<li>Qualified Charity: {self.qualified_charity}</li>"
        desc += f"<li>Frequency: Every {self.frequency_years} year(s)</li>"
        desc += f"<li>Total Donated: ${self.stat_total_donated:,.2f}</li>"
        desc += "</ul>"
        return desc

    def pre_step(self):
        """Make this year's donation in the first month of the year (January, or the start month).

        Donations run in ``pre_step`` (after the month's income is deposited, priority 10); the
        charitable deduction is on the year's return, settled in December.
        """
        if not self.model.is_year_start:
            return
        # Reset this year's donation stat, then make the donation so the deduction is current. A gift
        # made straight from an account this year (in the year-start stage) keeps its figures.
        year = self.person.model.year
        self.cash_given_this_year = 0.0
        self.property_given_this_year = 0.0
        self.property_by_currency = {}
        self.shares_given = ()
        if self.given_from_accounts[0] != year:
            self.stat_charitable_donations = 0
        if self.person.is_deceased:
            return
        self.make_donation()

    def step(self):
        """No-op: donations are made in pre_step (the year's first month)."""

    def post_step(self):
        """No-op: donation cash movement happens in pre_step."""
