# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import copy
import html
import math
from calendar import monthrange
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from .._aliases import warn_moved_name
from ..base_classes import _SAME_AMOUNT, Loan
from ..countries import get_country
from ..currency import format_amount
from ..death import PaidThrough
from ..debt.interest import MonthlyInterest
from ..debt.lien import PurchaseLien
from ..debt.terms import MortgageRateCompounding, parse_origination, scheduled_balance
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import Event, EventKind, LifeModel, LifeModelAgent, month_index, parse_year_month, round_money, snap_money
from ..parts import PartAttribute
from ..people.country_profile import accepts_aliases
from ..people.person import Person
from ..situs import assign_situs
from ..tax.income import IncomeType
from .prepayment import MortgagePrepaymentPrivilege

if TYPE_CHECKING:
    from ..debt.bridge import DatedBridgeLine
    from ..tax_system import TaxSystem


def _bridge_draw_amount(gap: float) -> float:
    """Smallest whole-cent draw that covers the gap."""
    return float(Decimal(str(gap)).quantize(Decimal("0.01"), rounding=ROUND_CEILING))


@dataclass
class HomePurchase:
    """Buying a home: what is paid on the day, besides what the mortgage lends. A :class:`Home` built with one is bought
    then, and its mortgage first paid the month after; one built without is already owned.

    ``down_payment`` is the amount, and ``closing_cost_pct`` the closing costs in percent of the price (the configured
    default when None). ``cash_only`` requires bank cash for both: too little raises
    :class:`~life_model.housing.closing.ClosingShortfall` before the home is registered. ``country_blocks`` are the
    countries' own facts about the purchase, by country code (:func:`life_model.countries.item_block`)."""

    down_payment: float = 0.0
    closing_cost_pct: float | None = None
    cash_only: bool = False
    country_blocks: dict[str, Any] = field(default_factory=dict)

    def closing_costs(self, model: LifeModel, price: float) -> float:
        """The closing costs on a home of ``price``."""
        rate = (
            model.base_config.housing.closing_cost_percent if self.closing_cost_pct is None else self.closing_cost_pct
        )
        return price * (rate / 100)


@dataclass(frozen=True)
class OriginalSchedule:
    """The payment schedule a renewed mortgage was taken out on: its mortgage insurance ends by it."""

    original_amount: float
    rate_pct: float
    payment_monthly: float
    term_months: int
    payments_made: int
    origination: str | None


def _purchase_month(value: "int | str | None") -> "tuple[int, int] | None":
    """The ``(year, month)`` of a year (its January) or a ``"YYYY-MM"`` month."""
    if value is None:
        return None
    if isinstance(value, str) and not value.isdigit():
        return parse_year_month(value)
    return int(value), 1


class Home(LifeModelAgent):
    """A home: paid for monthly (a twelfth of the year's property tax, insurance, upkeep, HOA and PMI,
    plus one mortgage payment) with the household's bills, appreciated once a year at year end
    (property tax is assessed on the value through the year)."""

    STATS_OWNED = frozenset({"stat_home_value", "stat_home_equity"})
    # Appreciation at year end, after the year's taxes (0) read the year's property tax.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 10}

    def __init__(
        self,
        owner: Person,
        name: str,
        purchase_price: float,
        *,
        value_growth_pct: float | None = None,
        mortgage: "Mortgage | None" = None,
        expenses: "HomeExpenses",
        purchase: HomePurchase | None = None,
        current_value: float | None = None,
        cost_basis: float | None = None,
        purchase_year: int | str | None = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
        joint: bool = True,
        community_property: bool | None = None,
        inherited_from: Literal["late_spouse", "other"] | None = None,
    ):
        """Home

        Args:
            owner (Person): Primary resident or person that pays the bills.
            name (string): Name of the house or neighborhood.
            purchase_price (float): Purchase price of the home (its :attr:`original_value` for PMI, unless its
                mortgage refinanced an earlier one).
            value_growth_pct (float): Percentage of yearly home value appreciation. Pass None to
                appreciate with the economy's home-appreciation rate each year.
            mortgage (Mortgage, optional): Mortgage associated with the home.
            expenses (HomeExpenses): Home expenses associated with the home.
            purchase (HomePurchase, optional): The home is being bought now: the down payment and
                closing costs are withdrawn from the household's accounts. Defaults to None (the
                home is already owned, so no cash changes hands).
            current_value (float, optional): Market value today, for a home bought before the run
                (keyword-only). Defaults to ``purchase_price``.
            cost_basis (float, optional): The §121 cost basis (price plus improvements so far).
                Defaults to ``purchase_price``, plus the costs of buying it now where the buyer's tax system counts them
                (:attr:`~life_model.tax_system.TaxSystemDefaults.home_costs_in_basis`; the U.S. does not).
            purchase_year (int | str, optional): Year bought, or its ``"YYYY-MM"`` month (a year alone is taken as its
                January), for the §121 two-year ownership test. Unknown (None) for a home owned before the run passes
                the test, and counts from the start of the run where the time as a second home matters (§121(b)(5)); a
                home bought in the run uses its purchase month.
            joint (bool, optional): While the owner is married, the home belongs to both spouses, so half of its
                basis moves to its value when either dies (IRC §1014(b)(9), §2040(b)). False: it is the owner's
                alone, and all of it moves at the owner's death, none at the spouse's. On separate U.S. returns it also
                decides whose the gain on a sale is.
            community_property (bool, optional): Whether a joint home is community property, whose whole basis moves
                at the first death (IRC §1014(b)(6)). None: by the law of the state in its ``jurisdiction``
                (:func:`~life_model.property_rules.is_community_property`).
            inherited_from (str, optional): Who left it to the owner at their death, so that a gain on it is long-term
                however soon it is sold (IRC §1223(9)). ``"late_spouse"``: the owner's spouse, whose own it was, or with
                whom it was community property; ``purchase_year`` is when the couple bought it. ``"other"``: somebody
                else; ``purchase_year`` is the month of that death. None: the owner bought it.
        """
        if inherited_from not in (None, "late_spouse", "other"):
            raise ValueError(f"Home inherited_from must be 'late_spouse', 'other' or None, not {inherited_from!r}")
        if inherited_from is not None and purchase is not None:
            raise ValueError("A home that is being bought (purchase=) is not inherited: leave inherited_from out")
        if purchase is not None and not isinstance(purchase, HomePurchase):
            instead = (
                "for a home already owned, leave it out"
                if purchase is False
                else "for a home being bought now, write purchase=HomePurchase(down_payment=..., closing_cost_pct=...)"
            )
            raise TypeError(f"Home purchase must be a HomePurchase or None, not {purchase!r}: {instead}")
        person = owner
        if purchase is not None and purchase.cash_only:
            from .closing import check_cash_purchase, closing_transfer_tax

            check_cash_purchase(
                owner,
                price=purchase_price,
                down_payment=purchase.down_payment,
                principal=mortgage.principal if mortgage is not None else 0,
                closing_costs=round_money(purchase.closing_costs(owner.model, purchase_price)),
                current_value=current_value,
                transfer_tax=closing_transfer_tax(owner, purchase_price, jurisdiction=jurisdiction),
            )
        super().__init__(person.model)
        assign_situs(self, person, jurisdiction=jurisdiction, currency=currency)
        #: The home's country's :class:`~life_model.property_rules.PropertyRules` (None: the country has none).
        self.property_rules = get_country(self.jurisdiction.country).property_rules
        self.person = person
        self.name = name
        self.purchase_price = purchase_price
        self._value_yearly_increase_override = value_growth_pct
        #: What was paid when it was bought (None: it was not bought in the run).
        self.purchase = purchase
        self.mortgage = mortgage
        self.expenses = expenses
        self.expenses.home = self
        self.home_value: float = self.purchase_price if current_value is None else float(current_value)

        # Cost basis for the §121 capital-gains calculation on sale: purchase price plus the
        # cumulative cost of improvements made while owned.
        self.cost_basis: float = self.purchase_price if cost_basis is None else float(cost_basis)
        self.total_improvements: float = 0.0
        self.joint = joint
        self.community_property = community_property
        self.sold: bool = False
        #: Its place among its owner's homes, the lowest first (:attr:`Person.homes_in_order`).
        self.rank: int = person.next_home_rank()
        #: On a copy kept for the return of whoever no longer has it (:meth:`pass_on`), the month it left them.
        self.left_in: int | None = None
        #: ``(year, month)`` the home was bought (None: owned before the run, date unknown).
        self.purchase_period: tuple[int, int] | None = _purchase_month(purchase_year)
        if purchase is not None:
            self.purchase_period = (self.model.year, self.model.month)
        #: Whose death all of its basis was set at, so that it counts as held for over a year (IRC §1223(9)): the owner's
        #: spouse's (``"late_spouse"``), or that of somebody they, or their late spouse, inherited it from (``"other"``), whose
        #: month is then the :attr:`purchase_period`. None: it was bought.
        self.inherited_from: Literal["late_spouse", "other"] | None = inherited_from
        self.expenses._init_assessment()

        #: The last housing payment by line (see :meth:`make_monthly_payment` and
        #: :meth:`make_yearly_payment`).
        self.year_payment: dict[str, float] = {}
        #: The property tax paid with this year's monthly payments so far.
        self.property_tax_paid_this_year = 0.0
        #: The months of this year before it was bought or the run began: their property tax was paid by a seller (IRC
        #: §164(d)) or before the run.
        self.months_before = self.model.month - 1
        #: How far the year's payments had come when it left each owner of this year.
        self.paid_through: list[PaidThrough] = []

        # Bind the mortgage to this owner (a Mortgage is constructed before its Home, so it defers
        # agent registration until the Home adopts it).
        if self.mortgage is not None:
            self.mortgage.home = self
            self.mortgage._attach(person)

        # Register with the model registry
        self.model.registries.homes.register(person, self)

        if purchase is not None:
            person.home_bought(self)
            costs = self.buy(purchase)
            if cost_basis is None and self._costs_join_basis():
                self.cost_basis += costs
        else:
            # A home that simply appears mid-run (not bought) brings its value and its mortgage.
            self.model.ledger.post_opening(self, self.home_value)
            if self.mortgage is not None:
                self.model.ledger.post_opening(self.mortgage, self.mortgage.principal, liability=True)

    def bought_within(self, months: int) -> bool:
        """Whether the home was bought in the last ``months``, by its owner or their late spouse, and not inherited from
        anybody else."""
        if self.purchase_period is None or self.inherited_from == "other":
            return False
        return month_index(self.model.year, self.model.month) - month_index(*self.purchase_period) <= months

    @property
    def held_over_a_year(self) -> bool:
        """Whether a gain on a sale now is long-term (IRC §1222): bought twelve months ago or more, as for a tax lot, or from
        a decedent (§1223(9)). A purchase known only by its year counts from January, and one with no date is long ago. A
        surviving spouse who had half of a joint home of their own before the death keeps the date it was bought."""
        if self.purchase_period is None or self.inherited_from is not None:
            return True
        return month_index(self.model.year, self.model.month) - month_index(*self.purchase_period) >= 12

    @property
    def value_yearly_increase(self) -> float:
        """Yearly appreciation percent: the explicit override if set, else the economy's rate."""
        if self._value_yearly_increase_override is not None:
            return self._value_yearly_increase_override
        return self.model.economy.home_appreciation(self.model.year)

    @value_yearly_increase.setter
    def value_yearly_increase(self, value: float | None) -> None:
        self._value_yearly_increase_override = value

    @property
    def yearly_expenses_due(self) -> float:
        mortgage_due = self.mortgage.get_payment_due_for_year() if self.mortgage is not None else 0.0
        return self.expenses.get_yearly_spending() + mortgage_due

    @property
    def property_tax_for_year(self) -> float:
        """Property tax for the whole year: see :meth:`HomeExpenses.property_tax_for_year`."""
        return self.expenses.property_tax_for_year()

    @property
    def property_tax_while_owned(self) -> float:
        """The year's property tax without the months before the home was bought or the run began, or after it was sold
        (deductible as SALT)."""
        if self.sold:
            return self.property_tax_paid_this_year
        tax = self.property_tax_for_year
        return tax * (12 - self.months_before) / 12 if self.months_before else tax

    @property
    def original_value(self) -> float:
        """The value PMI's loan-to-value is measured against (the Homeowners Protection Act's "original value", 12 U.S.C.
        4901(12)): the purchase price or, for a mortgage that refinanced an earlier one, the appraisal it was approved
        on (``Mortgage.appraised_value``)."""
        appraised = None if self.mortgage is None else self.mortgage.appraised_value
        return float(self.purchase_price if appraised is None else appraised)

    @property
    def loan_to_value(self) -> float:
        """Loan-to-value ratio as a percentage of the :attr:`original_value`."""
        if self.mortgage is None or self.original_value <= 0:
            return 0.0
        return self.mortgage.principal / self.original_value * 100

    def pmi_active(self) -> bool:
        """Whether mortgage insurance is still charged: while the mortgage has a balance, until the loan-to-value
        percents of the home's property rules end it
        (:meth:`~life_model.property_rules.PropertyRules.mortgage_insurance_ltv`): once the balance reaches the
        cancellation LTV (by actual payments: the borrower is assumed to request cancellation), once the original
        schedule reaches the termination LTV, or at the midpoint of the term (final termination). For the U.S. these
        are the Homeowners Protection Act's (12 U.S.C. 4901-4902) 80% and 78%. Without property rules, or rules that
        give none, it runs while the loan does."""
        mortgage = self.mortgage
        if mortgage is None or not mortgage.pmi or mortgage.principal <= 0 or self.original_value <= 0:
            return False
        rules = self.property_rules
        limits = None if rules is None else rules.mortgage_insurance_ltv(self)
        if limits is None:
            return True
        cancel, terminate = limits
        if self.loan_to_value <= cancel:
            return False
        return not mortgage.pmi_termination_reached(self.original_value, terminate)

    def _pmi_for_year(self) -> float:
        """Mortgage default insurance charged this year (a year's premium; a twelfth is paid monthly): the home's
        country's :meth:`~life_model.property_rules.PropertyRules.mortgage_insurance` (U.S. PMI), none without
        property rules."""
        rules = self.property_rules
        return 0.0 if rules is None else rules.mortgage_insurance(self, self.model.year)

    def sale_exclusions(self) -> dict[str, float]:
        """The gain a sale now excludes under each system taxing the owner this year
        (:func:`~life_model.account.classes.taxing_systems`, registry order), by country code: the ``sale_exclusion``
        of each system's :meth:`~life_model.tax_system.TaxSystem.housing_items`, in the system's currency, returned in
        the home's at this month's rate. For the U.S. it is the §121 exclusion: at most the filing status's maximum, for a
        home owned and used as the main one for two of the last five years, once in two years
        (:func:`~life_model.countries.us.property.home_sale_exclusion`). Of a home that spouses who file separately both
        own, it is what the two exclude together."""
        from ..account.classes import taxing_systems

        systems = taxing_systems(self.person, self.model.year)
        return {system.country: self.sale_exclusion(system) for system in systems}

    def sale_exclusion(self, system: "TaxSystem") -> float:
        """``system``'s part of :meth:`sale_exclusions`."""
        exclusion = system.housing_items(self, self.person, self.model.year).sale_exclusion
        if exclusion and system.currency != self.currency:
            exclusion = self.model.fx.convert(exclusion, system.currency, self.currency)
        return exclusion

    def section_121_exclusion(self) -> float:
        """The gain a sale now excludes under the first system taxing the owner (registry order; the U.S. for a U.S.
        taxpayer): the first of :meth:`sale_exclusions`, in the home's currency; 0 when no system taxes the owner."""
        return next(iter(self.sale_exclusions().values()), 0.0)

    def _book_gain(self, gain: float) -> float:
        """Book a sale's ``gain`` (after the selling costs, in the home's currency) as a capital gain, long-term or
        short-term (:attr:`held_over_a_year`), of whoever each taxing system puts it on
        (:meth:`~life_model.tax_system.TaxSystem.home_sale_shares`), less that system's own exclusion (at most the seller's
        gain). When every system excludes the same part of a seller's gain, the entry is the gain less that part (none when
        nothing is left); otherwise it is booked at the gross gain with each system's part
        (:meth:`~life_model.tax.income.IncomeLedger.add_excluding`), so each system taxes the gain less its own part: what
        a system puts on the other owner's return is excluded here under it. A loss is not booked: it is not deductible on
        a home somebody lives in. Returns the gain taxable under the first taxing system (registry order)."""
        from ..account.classes import taxing_systems

        year = self.model.year
        shares = {
            system.country: {share.person: share for share in system.home_sale_shares(self, gain, year)}
            for system in taxing_systems(self.person, year)
        }
        if gain <= 0:
            return 0.0
        term = IncomeType.LONG_TERM_CAPITAL_GAIN if self.held_over_a_year else IncomeType.SHORT_TERM_CAPITAL_GAIN
        taxable = 0.0
        for seller in dict.fromkeys([self.person, *(person for found in shares.values() for person in found)]):
            theirs = {country: found.get(seller) for country, found in shares.items()}
            gross = max((share.gain for share in theirs.values() if share is not None), default=gain)
            parts = {
                country: gross if share is None else min(share.exclusion, share.gain) + (gross - share.gain)
                for country, share in theirs.items()
            }
            first = next(iter(parts.values()), 0.0)
            taxable += gross - first
            if any(part != first for part in parts.values()):
                excluded = {country: part for country, part in parts.items() if part > 0}
                seller.income.add_excluding(term, gross, excluded, source="home_sale", origin=self)
            elif gross - first > 0:
                seller.income.add(term, gross - first, source="home_sale", origin=self)
        return taxable

    def buy(self, purchase: HomePurchase) -> float:
        """Withdraw the down payment and closing costs from the owner's household. Returns the closing costs and the transfer
        tax, in the home's currency.

        Used when a home is bought during the simulation (``purchase=``). The cash comes
        through the household waterfall (:meth:`PaymentUnit.pay_bills`): both spouses' banks, then
        brokerage, Roth basis, pre-tax accounts and the remaining Roth money; the gains, ordinary
        income and penalties it creates are taxed when the year settles. Any amount the household
        can't cover becomes debt on the owner.
        """
        from ..people.payment_unit import PaymentUnit

        closing_costs = purchase.closing_costs(self.model, self.purchase_price)
        if purchase.cash_only:
            closing_costs = round_money(closing_costs)
        cash_needed = purchase.down_payment + closing_costs
        # A transfer tax at closing is the home's country's (the U.S. has none).
        transfer = None if self.property_rules is None else self.property_rules.transfer_tax(self, self.purchase_price)
        if transfer is not None and transfer.amount > 0:
            cash_needed += self._transfer_tax_amount(transfer)
        ledger = self.model.ledger
        cause = f"purchase of {self.name}"
        unit = PaymentUnit.for_member(self.person)

        def pay(amount: float, **post: Any) -> float:
            if purchase.cash_only:
                # Bank cash was checked to the cent before the purchase, so only float residue can remain.
                return snap_money(unit.pay_from_banks(amount, **post))
            return unit.pay_bills(amount, **post)

        # The down payment buys equity (a transfer into the home); the mortgage lends the rest of
        # the price (borrowed into the home) and, when it is larger, its own fee; closing costs are spent. Anything left unpaid is
        # carried as debt.
        transfer_tax = 0.0
        with ledger.caused_by(cause):
            unpaid = pay(purchase.down_payment, kind=FlowKind.HOUSING, to_account=self, cause=cause)
            self.person.add_debt(unpaid, to_account=self, cause=cause)
            unpaid = pay(closing_costs, kind=FlowKind.HOUSING, sink="closing costs", cause=cause)
            self.person.add_debt(unpaid, kind=FlowKind.HOUSING, sink="closing costs", cause=cause)
            if transfer is not None and transfer.amount > 0:
                tax = self._transfer_tax_amount(transfer)
                transfer_tax = self.model.fx.convert(tax, unit.currency, self.currency)
                unpaid = pay(tax, kind=FlowKind.TAX, sink=transfer.sink, cause=cause)
                self.person.add_debt(unpaid, kind=FlowKind.TAX, sink=transfer.sink, cause=cause)
        principal = lent = self.mortgage.principal if self.mortgage is not None else 0.0
        if self.mortgage is not None:
            # What it lends beyond the rest of the price pays a fee of the loan (an upfront premium, a funding fee).
            beyond = purchase.down_payment + principal - self.purchase_price
            fee = min(principal, beyond) if beyond > 0.005 else 0.0
            lent = principal - fee
            ledger.post_transfer(lent, self.mortgage, self, FlowKind.BORROW, cause=cause, agent=self.person)
            ledger.post_transfer(
                fee, self.mortgage, None, FlowKind.HOUSING, sink="loan fee", cause=cause, agent=self.person
            )
            if fee and self.mortgage.upfront_insurance is None and self.property_rules is not None:
                paid = (self.model.year, self.model.month)
                months = self.property_rules.upfront_insurance_months(fee, lent, paid)
                if months is not None:
                    self.mortgage.upfront_insurance = UpfrontInsurance(fee, paid, months)
            self._finance_premium(self.mortgage, cause)
        # A price not covered by the down payment plus the mortgage is value from outside the model.
        gap = self.home_value - purchase.down_payment - lent
        if abs(gap) > 0.005:
            ledger.post(
                gap,
                FlowKind.OPENING_BALANCE,
                to_account=self,
                source="price not covered by down payment and mortgage",
                cause=cause,
                agent=self.person,
            )
        self.model.event_log.add(
            Event(
                EventKind.HOME_BOUGHT,
                person=self.person,
                amount=self.purchase_price,
                account=self,
                cause=cause,
                message=f"{self.person.name} bought {self.name} for "
                f"{self.model.format_money(self.purchase_price)} (down + closing "
                f"{self.model.format_money(cash_needed)})",
            )
        )
        return closing_costs + transfer_tax

    def _costs_join_basis(self) -> bool:
        """Whether the costs of buying are in the cost basis: the first system taxing the owner decides."""
        from ..account.classes import taxing_systems

        systems = taxing_systems(self.person, self.model.year)
        return bool(systems) and getattr(systems[0], "home_costs_in_basis", False)

    def _finance_premium(self, mortgage: "Mortgage", cause: str) -> None:
        """Add the home's country's mortgage default insurance premium at closing to the ``mortgage``'s principal
        (:meth:`~life_model.property_rules.PropertyRules.financed_premium`), re-amortized over its term: the premium is
        borrowed from the mortgage and paid to the insurer."""
        rules = self.property_rules
        premium = None if rules is None else rules.financed_premium(self, self.purchase_price, mortgage.principal)
        if premium is None or premium.amount <= 0:
            return
        amount = premium.amount
        if premium.currency != mortgage.currency:
            amount = self.model.fx.convert(amount, premium.currency, mortgage.currency)
        mortgage.principal += amount
        mortgage.loan_amount += amount
        mortgage.monthly_payment = mortgage.calculate_monthly_payment()
        self.model.ledger.post_transfer(
            amount, mortgage, None, FlowKind.HOUSING, sink=premium.sink, cause=premium.label, agent=self.person
        )

    def _transfer_tax_amount(self, transfer) -> float:
        """A closing transfer tax (a :class:`~life_model.death.Charge`) in the payment unit's currency."""
        from ..people.payment_unit import PaymentUnit

        amount = transfer.amount
        currency = PaymentUnit.for_member(self.person).currency
        if transfer.currency != currency:
            amount = self.model.fx.convert(amount, transfer.currency, currency)
        return round_money(amount) if self.purchase is not None and self.purchase.cash_only else amount

    def sell(self, selling_cost_percent: float | None = None, *, when: date | None = None) -> float:
        """Sell the home: pay off the mortgage, realize equity to cash, and tax the gain.

        The gain is added to the owner's income (the owners', where a tax system splits it) less each taxing system's
        exclusion (:meth:`_book_gain`; the U.S. §121 exclusion, for the main home). Net proceeds (sale price − selling costs − mortgage payoff)
        are credited to the owner's bank account. Returns the net proceeds. The sale date defaults
        to the first of the simulated month and is used for dated credit secured by the home.
        """
        if self.sold:
            return 0.0
        sale_date = when if when is not None else date(self.model.year, self.model.month, 1)
        if (sale_date.year, sale_date.month) != (self.model.year, self.model.month):
            raise ValueError("A home sale must execute in its scheduled month")
        housing = self.model.base_config.housing
        if selling_cost_percent is None:
            selling_cost_percent = housing.selling_cost_percent

        sale_price = self.home_value
        selling_costs = sale_price * (selling_cost_percent / 100)
        lines = [line for line in self.person.home_equity_lines if line.home is self]
        payoffs = sum(line.payoff_amount(sale_date) for line in lines)
        mortgage_payoff = self.mortgage.principal if self.mortgage is not None else 0.0

        cost_basis = self.cost_basis + self.total_improvements
        gain = sale_price - selling_costs - cost_basis
        taxable_gain = self._book_gain(gain)
        self._keep_what_was_paid(lines)

        net_proceeds = sale_price - selling_costs - mortgage_payoff - payoffs
        ledger = self.model.ledger
        cause = f"sale of {self.name}"
        for line in lines:
            line.lien.pay_off(f"{cause}: {line.name} payoff", when=sale_date)
        # The home's value leaves the balance sheet: selling costs are spent, the mortgage is paid
        # off from the price, and the rest arrives as cash.
        ledger.post(
            selling_costs, FlowKind.HOUSING, from_account=self, sink="selling costs", cause=cause, agent=self.person
        )
        if self.mortgage is not None:
            self.mortgage.lien.pay_off(f"{cause}: mortgage payoff", when=sale_date)
        if net_proceeds > 0:
            self.person.receive_cash(net_proceeds, source=cause, kind=FlowKind.SALE, from_account=self, cause=cause)
        elif net_proceeds < 0:
            # Underwater: the sale price doesn't cover the payoff and selling costs. The owner brings
            # the difference to closing (through the household waterfall; whatever can't be raised
            # becomes debt) instead of the lender writing it off.
            from ..people.payment_unit import PaymentUnit

            shortfall = -net_proceeds
            unpaid = PaymentUnit.for_member(self.person).pay_bills(
                shortfall, kind=FlowKind.HOUSING, to_account=self, cause=f"{cause}: underwater payoff"
            )
            self.person.add_debt(unpaid, to_account=self, cause=f"{cause}: underwater payoff")

        was_main = self.person.main_home is self
        self.sold = True
        self.model.registries.homes.unregister(self.person, self)
        if was_main:
            self.person.main_home_sold()
        self.model.event_log.add(
            Event(
                EventKind.HOME_SOLD,
                person=self.person,
                amount=sale_price,
                account=self,
                cause=cause,
                message=f"{self.person.name} sold {self.name} for {format_amount(sale_price, self.currency)} "
                f"(net {format_amount(net_proceeds, self.currency)}, "
                f"taxable gain {format_amount(taxable_gain, self.currency)})",
                net_proceeds=net_proceeds,
                taxable_gain=taxable_gain,
            )
        )
        return net_proceeds

    def sold_before_the_run(self, month: int, lines: list) -> None:
        """Take the home out of a run that goes on with a year (:meth:`LifeModel.resume_year
        <life_model.model.LifeModel.resume_year>`) in whose earlier ``month`` its owner sold it: what was paid on it, its
        mortgage and its equity ``lines`` until then is on the return of the year."""
        self._keep_as_it_stands(lines, month)
        for debt in (self.mortgage, *lines):
            if debt is not None:
                debt.remove()
        self.sold = True
        self.model.registries.homes.unregister(self.person, self)
        for line in lines:
            self.model.registries.home_equity_lines.unregister(self.person, line)

    def _keep_what_was_paid(self, lines: list) -> None:
        """Keep the home, its mortgage and its equity ``lines`` as they stand before a sale repays them: the mortgage
        interest and property tax paid on them this year are on the seller's return."""
        if self.model.current_stage is None and self.model.period == 0:
            return  # before the first month: nothing has been paid
        self._keep_as_it_stands(lines, self.model.month)

    def _keep_as_it_stands(self, lines: list, month: int) -> None:
        kept = self.person.paid_on_sold_homes
        as_it_stood = self.pass_on()
        as_it_stood.sold, as_it_stood.left_in = True, month
        kept.homes.append(as_it_stood)
        kept.home_equity_lines.extend(line.pass_on() for line in lines)

    def share_of(self, person: Person) -> float:
        """The part of the home ``person`` owns: a :attr:`joint` home of a married couple is half each spouse's,
        whichever of them it is listed under; any other is all its owner's. (While a death is settled the spouses are
        still each other's.)"""
        spouse = self.person.spouse
        if self.joint and spouse is not None:
            return 0.5 if person in (self.person, spouse) else 0.0
        return 1.0 if person is self.person else 0.0

    def step_up_basis_at_death(self, fraction: float = 1.0, *, decedent: Person | None = None) -> None:
        """Move the basis (with the improvements made so far) ``fraction`` of the way to the home's value, up or down,
        at an owner's death (IRC §1014). What is owed on the home does not matter."""
        before = self.cost_basis + self.total_improvements
        self.cost_basis = before + (self.home_value - before) * fraction
        self.total_improvements = 0.0
        if self.inherited_from is None and fraction >= 1.0:
            self.inherited_from = "late_spouse"
        if self.cost_basis != before:
            whose = "an owner" if decedent is None else decedent.name
            self.model.event_log.add(
                Event(
                    f"{self.name}'s cost basis moved from {format_amount(before, self.currency)} to "
                    f"{format_amount(self.cost_basis, self.currency)} at {whose}'s death"
                )
            )

    def pass_to_heir(self) -> None:
        """Start the ownership of an heir who is not the surviving spouse, now: theirs alone (an inheritance is separate
        property), with none of the time the deceased owned it."""
        self.joint = False
        self.community_property = None
        self.purchase_period = (self.model.year, self.model.month)
        self.inherited_from = "other"
        if self.mortgage is not None:
            self.mortgage.end_upfront_insurance()

    def pass_on(self) -> "Home":
        """The home is leaving its owner, at their death or a sale: return it as it stands, with the property tax and the
        mortgage interest the owner paid this year, and note here how far that came. The copy is only to read."""
        as_it_stood = copy.copy(self)
        as_it_stood.paid_through = list(self.paid_through)
        as_it_stood.left_in = self.model.month
        if self.mortgage is not None:
            as_it_stood.mortgage = self.mortgage.pass_on()
        self.paid_through.append(PaidThrough(self.person, self.property_tax_paid_this_year))
        return as_it_stood

    def paid_since(self, start: PaidThrough) -> "Home":
        """The home with only the property tax paid this year after ``start``, to read."""
        part = copy.copy(self)
        part.property_tax_paid_this_year -= start.amount
        return part

    def make_monthly_payment(self) -> float:
        """Pay this month's housing costs: a twelfth of the year's home expenses and PMI, and one
        mortgage payment (PMI and the mortgage from the month after the loan is made). Improvement spending accrues to the cost basis. ``year_payment`` holds the
        month's lines. Returns the cash paid."""
        if self.sold:
            self.year_payment = {}
            return 0.0
        lines = {name: amount / 12 for name, amount in self.expenses.year_lines().items()}
        self.total_improvements += self.expenses.improvement_amount / 12
        mortgage = self.mortgage if self.mortgage is not None and self.mortgage.payment_due else None
        pmi = self._pmi_for_year() / 12 if mortgage is not None else 0.0
        if mortgage is not None and pmi:
            lines["pmi"] = pmi
            mortgage.insurance_paid_this_year += pmi
        total = sum(lines.values())
        if mortgage is not None:
            before = mortgage.principal
            interest_before = mortgage.interest_paid_this_year
            paid = mortgage.service_month()
            if before > 0:
                lines["mortgage"] = paid
                lines["mortgage_interest"] = mortgage.interest_paid_this_year - interest_before
                lines["mortgage_principal_before"] = before
            total += paid
        self.year_payment = lines
        self.property_tax_paid_this_year += lines.get("property_tax", 0.0)
        return total

    YEAR_FIGURES: ClassVar[Mapping[str, str]] = {"property_tax_paid": "property_tax_paid_this_year"}

    def year_so_far(self) -> dict:
        """The property tax paid this year, when it is not a twelfth of the year's for each month (:meth:`resume_year`)."""
        paid = self.property_tax_paid_this_year
        return {} if abs(paid - self._property_tax_so_far()) <= _SAME_AMOUNT else {"property_tax_paid": paid}

    def resume_year(self, figures) -> None:
        self.months_before = self._first_month_owned() - 1
        super().resume_year({"property_tax_paid": self._property_tax_so_far(), **figures})

    def _first_month_owned(self) -> int:
        """The first month of this year, as far as the run knows it, in which the home was the owner's."""
        bought, first = self.purchase_period, self.model.first_month_of_year
        return max(first, bought[1]) if bought is not None and bought[0] == self.model.year else first

    def _property_tax_so_far(self) -> float:
        """The property tax of the months before this one, a twelfth of the year's each."""
        months = max(0, self.model.month - self._first_month_owned())
        return self.expenses.year_lines().get("property_tax", 0.0) / 12 * months

    def on_year_start(self):
        self.property_tax_paid_this_year = 0.0
        self.months_before = self.model.month - 1
        self.paid_through = []

    def make_yearly_payment(self, extra_to_principal: float = 0) -> float:
        """Pay a year of housing costs at once: home expenses, PMI, and the mortgage (twelve
        payments). For direct callers; the engine pays housing monthly (:meth:`make_monthly_payment`).
        Improvement spending accrues to the cost basis. Returns the total cash paid.
        """
        if self.sold:
            return 0.0
        expenses_paid = self.expenses.get_yearly_spending()
        # Improvements add to the home's cost basis.
        self.total_improvements += self.expenses.improvement_amount
        pmi_paid = self._pmi_for_year()
        mortgage_paid = 0.0
        self.year_payment = self.expenses.year_lines()
        if self.mortgage is not None and pmi_paid:
            self.year_payment["pmi"] = pmi_paid
            self.mortgage.insurance_paid_this_year = pmi_paid
        if self.mortgage is not None:
            principal_before = self.mortgage.principal
            mortgage_paid = self.mortgage.make_yearly_payment(self.mortgage.monthly_payment, extra_to_principal)
            self.year_payment["mortgage"] = mortgage_paid
            self.year_payment["mortgage_interest"] = self.mortgage.interest_paid_this_year
            self.year_payment["mortgage_principal_before"] = principal_before
        return expenses_paid + pmi_paid + mortgage_paid

    def _repr_html_(self):
        monthly = self.mortgage.monthly_payment if self.mortgage is not None else 0.0
        return f"{html.escape(self.name)}, purchase price ${self.purchase_price:,}, " + f"monthly mortgage ${monthly:,}"

    def collect_stats(self):
        """Year-end value and equity (0 once sold, or when left behind by a decedent with no heir)."""
        if self.sold or self.person.is_deceased:
            self.stat_home_value = self.stat_home_equity = 0.0
            return
        self.stat_home_value = self.home_value
        principal = self.mortgage.principal if self.mortgage is not None else 0.0
        self.stat_home_equity = self.home_value - principal

    def on_year_end(self):
        # Appreciate at year end (consume-then-advance): property tax for the year is assessed
        # on the value through the year.
        if self.sold or self.person.is_deceased:
            # A home left behind by a decedent with no heir is off every balance sheet.
            return
        appreciation = self.home_value * (self.value_yearly_increase / 100)
        self.home_value += appreciation
        self.model.ledger.post(
            appreciation, FlowKind.GROWTH, to_account=self, source="housing market", agent=self.person
        )


class HomeExpenses(LifeModelAgent):
    """The recurring costs of owning a home: property tax, homeowner's insurance, maintenance,
    improvements and HOA dues (a year's amounts; a twelfth is paid each month).

    Property tax is, in order of preference: a dollar amount (``property_tax_annual``, grown by
    ``property_tax_growth_pct``); a percent of an assessed value (``assessed_value``, grown by the
    home's appreciation, capped at ``assessment_growth_cap_pct`` — e.g. California's 2%); or a percent
    of the market value. Insurance is a dollar premium (``insurance_annual``) or a percent of the market
    value. A growth rate of None follows the economy's inflation (``inflation=True`` makes that the
    default for maintenance, improvements and HOA dues).
    """

    # Escalators at year end, after the year's taxes (0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 10}

    def __init__(
        self,
        model: LifeModel,
        property_tax_pct: float = 0.0,
        insurance_pct: float = 0.0,
        maintenance_annual: float = 0.0,
        maintenance_growth_pct: float | None = 0.0,
        improvement_annual: float = 0.0,
        improvement_growth_pct: float | None = 0.0,
        hoa_annual: float = 0.0,
        hoa_growth_pct: float | None = 0.0,
        *,
        property_tax_annual: float | None = None,
        property_tax_growth_pct: float | None = None,
        assessed_value: float | None = None,
        assessment_growth_cap_pct: float | None = None,
        insurance_annual: float | None = None,
        insurance_growth_pct: float | None = None,
        inflation: bool = False,
    ):
        """Home Expenses

        Args:
            property_tax_pct (float): Property tax percentage paid yearly, of the assessed value when
                given, else of the home value.
            insurance_pct (float): Yearly home insurance cost as percentage of home value.
            maintenance_annual (float): Yearly cost of home maintenance.
            maintenance_growth_pct (float): Yearly percentage increase of maintenance costs (None: inflation).
            improvement_annual (float): Yearly cost of improvements.
            improvement_growth_pct (float): Yearly percentage increase of improvement costs (None: inflation).
            hoa_annual (float): Yearly HOA dues.
            hoa_growth_pct (float): Yearly percentage increase of HOA dues (None: inflation).
            property_tax_annual (float, optional): The tax bill in dollars per year (keyword-only;
                replaces ``property_tax_pct``).
            property_tax_growth_pct (float, optional): Yearly growth of ``property_tax_annual`` (None:
                inflation).
            assessed_value (float, optional): The assessor's value the percent applies to.
            assessment_growth_cap_pct (float, optional): Cap on the assessed value's yearly growth (it
                otherwise follows the home's appreciation).
            insurance_annual (float, optional): The homeowner's insurance premium in dollars per year
                (replaces ``insurance_pct``).
            insurance_growth_pct (float, optional): Yearly growth of ``insurance_annual`` (None: inflation).
            inflation (bool, optional): True: maintenance, improvements and HOA dues grow with the
                economy's inflation (their growth arguments are ignored).
        """
        super().__init__(model)
        self.property_tax_percent = property_tax_pct
        self.home_insurance_percent = insurance_pct
        self.maintenance_amount = maintenance_annual
        self.improvement_amount = improvement_annual
        self.hoa_amount = hoa_annual
        if inflation:
            maintenance_growth_pct = improvement_growth_pct = hoa_growth_pct = None
        self._maintenance_increase = maintenance_growth_pct
        self._improvement_increase = improvement_growth_pct
        self._hoa_increase = hoa_growth_pct
        self.inflation = inflation
        self.property_tax_annual = property_tax_annual
        self.property_tax_growth_pct = property_tax_growth_pct
        self.assessed_value = assessed_value
        self.assessment_growth_cap_pct = assessment_growth_cap_pct
        self.insurance_annual = insurance_annual
        self.insurance_growth_pct = insurance_growth_pct
        self.home: Home | None = None

    def _init_assessment(self) -> None:
        """Called by the home once attached (nothing to do yet: the assessed value is given)."""

    def _growth(self, override: float | None) -> float:
        return self.model.economy.inflation(self.model.year) if override is None else override

    @property
    def maintenance_increase(self) -> float:
        return self._growth(self._maintenance_increase)

    @maintenance_increase.setter
    def maintenance_increase(self, value: float | None) -> None:
        self._maintenance_increase = value

    @property
    def improvement_increase(self) -> float:
        return self._growth(self._improvement_increase)

    @improvement_increase.setter
    def improvement_increase(self, value: float | None) -> None:
        self._improvement_increase = value

    @property
    def hoa_increase(self) -> float:
        return self._growth(self._hoa_increase)

    @hoa_increase.setter
    def hoa_increase(self, value: float | None) -> None:
        self._hoa_increase = value

    def property_tax_for_year(self) -> float:
        """This year's property tax: the dollar bill, a percent of the assessed value, or a percent of
        the home's market value."""
        if self.property_tax_annual is not None:
            return self.property_tax_annual
        base = self.assessed_value
        if base is None:
            base = self.home.home_value if self.home is not None else 0.0
        return base * (self.property_tax_percent / 100)

    def insurance_for_year(self) -> float:
        """This year's homeowner's insurance: the dollar premium, or a percent of the market value."""
        if self.insurance_annual is not None:
            return self.insurance_annual
        if self.home is None:
            return 0.0
        return self.home.home_value * (self.home_insurance_percent / 100)

    def get_yearly_spending(self):
        return sum(self.year_lines().values())

    def year_lines(self) -> dict[str, float]:
        """:meth:`get_yearly_spending` by line (property tax, insurance, maintenance, improvements, HOA)."""
        lines = {}
        if self.home is not None or self.property_tax_annual is not None:
            lines["property_tax"] = self.property_tax_for_year()
        if self.home is not None or self.insurance_annual is not None:
            lines["home_insurance"] = self.insurance_for_year()
        lines["maintenance"] = self.maintenance_amount
        lines["improvements"] = self.improvement_amount
        lines["hoa"] = self.hoa_amount
        return {name: amount for name, amount in lines.items() if amount}

    def on_year_end(self):
        # Escalators run after the year's expenses have been paid (consume-then-advance).
        self.maintenance_amount += self.maintenance_amount * (self.maintenance_increase / 100)
        self.improvement_amount += self.improvement_amount * (self.improvement_increase / 100)
        self.hoa_amount += self.hoa_amount * (self.hoa_increase / 100)
        if self.property_tax_annual is not None:
            self.property_tax_annual *= 1 + self._growth(self.property_tax_growth_pct) / 100
        if self.insurance_annual is not None:
            self.insurance_annual *= 1 + self._growth(self.insurance_growth_pct) / 100
        if self.assessed_value is not None and self.home is not None:
            growth = self.home.value_yearly_increase
            if self.assessment_growth_cap_pct is not None:
                growth = min(growth, self.assessment_growth_cap_pct)
            self.assessed_value *= 1 + growth / 100


#: What was paid at once for a mortgage's insurance: a premium for the months after it, or a government program's guarantee
#: fee, which counts when it is paid.
UpfrontInsuranceKind = Literal["premium", "guarantee_fee"]


@dataclass(frozen=True)
class UpfrontInsurance:
    """Mortgage insurance paid for at once when a loan was made, in cash or by the loan itself. A tax system can deduct it
    over the months it is for (the U.S.: :func:`~life_model.countries.us.property.upfront_insurance_premium`)."""

    amount: float
    #: ``(year, month)`` it was paid (None: when the debt was borrowed, :attr:`Mortgage.borrowed`).
    paid: "tuple[int, int] | None" = None
    #: The months it is for, from that one (:meth:`~life_model.property_rules.PropertyRules.upfront_insurance_months` for a
    #: fee that the loan paid). None: as many as the law spreads a prepaid premium over.
    months: int | None = None
    #: The first month it is for nobody any more: the loan was refinanced, or passed to an heir who did not pay it.
    ended: "tuple[int, int] | None" = None
    #: The term in months of the loan it was paid for, once that is over (None: the debt's).
    term_months: int | None = None
    #: The insurance of the loan that a refinance replaced with this one's.
    replaced: "UpfrontInsurance | None" = None


def _upfront_insurance(
    amount: float | None, kind: UpfrontInsuranceKind | None = None, paid: "tuple[int, int] | None" = None
) -> UpfrontInsurance | None:
    """The insurance of a loan that states the ``amount`` paid at once for it (None: not stated): a premium, or a guarantee fee,
    which counts when it is paid. An ``amount`` of 0 says that no fee of the loan is for insurance."""
    if amount is None:
        if kind is not None:
            raise ValueError("upfront_insurance_kind needs upfront_insurance, the amount")
        return None
    return UpfrontInsurance(float(amount), paid, 1 if kind == "guarantee_fee" else None)


# https://www.nerdwallet.com/mortgages/mortgage-calculator/calculate-mortgage-payment
# https://www.valuepenguin.com/mortgages/mortgage-payments-calculator
# https://www.investopedia.com/calculate-principal-and-interest-5211981
class Mortgage(Loan):
    """A home mortgage.

    A Mortgage is an amortizing :class:`~life_model.base_classes.Loan`, so it shares the ABC's
    monthly amortization (with clamps and a zero-rate guard). Because a Mortgage is constructed
    *before* its :class:`Home` (which supplies the owning person/model), it initializes its loan data
    eagerly and defers agent registration until the Home adopts it via :meth:`_attach`.

    Entering a mortgage from its statement: ``origination`` (``"YYYY-MM"``) with the
    original amount and term gives the balance and payment today with no other input; or give the
    current balance (``principal``) and ``remaining_months``. ``monthly_payment`` is principal and
    interest; with ``escrow_monthly`` it is the statement's total payment and the escrow (property tax
    and insurance, which the home's expenses pay) is subtracted. Inputs that contradict each other
    raise :class:`~life_model.debt.terms.LoanTermsError` naming the field. A mortgage originated on or
    before a tax system's grandfather month (:meth:`~life_model.tax_system.TaxSystem.mortgage_grandfather_month`,
    asked of a system only when its return reads the cap) keeps its balance under that system's earlier
    interest-deduction limit (:meth:`grandfathered_cap_for`; the U.S.: on or before 2017-12-15, the $1,000,000
    acquisition-debt limit of IRC §163(h)(3)(F)(i)(IV)).
    """

    STATS_OWNED = frozenset({"stat_mortgage_principal"})

    quoted_rate_pct = PartAttribute("interest")
    rate_compounding = PartAttribute("interest", "compounding")

    #: The home it bought, and how much of the balance counts as home debt.
    lien: PurchaseLien
    home = PartAttribute("lien")
    acquisition_cap = PartAttribute("lien")
    acquisition_split = PartAttribute("lien")
    average_balance_this_year = PartAttribute("lien")
    grandfathered_cap_for = PartAttribute("lien")
    set_grandfathered_cap = PartAttribute("lien")
    grandfathered_caps = PartAttribute("lien")

    def __init__(
        self,
        *,
        original_amount: float | None = None,
        start_year: int | None = None,
        term_years: float | None = None,
        rate_pct: float | None = None,
        current_balance: float | None = None,
        payment_monthly: float | None = None,
        term_months: int | None = None,
        origination=None,
        payments_made: int | None = None,
        remaining_months: int | None = None,
        escrow_monthly: float | None = None,
        extra_principal_monthly: float = 0.0,
        schedule: str = "contract",
        rate_compounding: MortgageRateCompounding = "monthly",
        original_schedule: OriginalSchedule | None = None,
        acquisition_debt: float | None = None,
        grandfathered_debt: float | None = None,
        prepayment_privilege: MortgagePrepaymentPrivilege | None = None,
        pmi: bool = True,
        pmi_monthly: float | None = None,
        appraised_value: float | None = None,
        upfront_insurance: float | None = None,
        upfront_insurance_kind: UpfrontInsuranceKind | None = None,
    ):
        """Mortgage

        Every argument is keyword-only.

        Args:
            original_amount (float): Amount originally borrowed (may be omitted when the current balance
                and months remaining are given).
            start_year (int): Year the loan started. Without a ``current_balance``, a start year before
                the run is taken as an origination in January of that year (the balance is then the
                schedule's); prefer ``origination``.
            term_years (float): Original term in years (e.g. 30, 15); or ``term_months``.
            rate_pct (float): Quoted annual mortgage rate, percent.
            rate_compounding (str, optional): Compounding convention of the quoted rate, monthly
                by default. Semiannual quotes are converted to an equivalent monthly rate.
            prepayment_privilege (MortgagePrepaymentPrivilege, optional): Annual cap on lump sums.
            current_balance (float, optional): Current balance. Defaults to the schedule's (the original
                amount for a new loan).
            payment_monthly (float, optional): Principal and interest per month (computed when None);
                the statement's total when ``escrow_monthly`` is given.
            term_months (int, optional): Original term in months.
            origination (str, optional): Origination month ``"YYYY-MM"``.
            payments_made (int, optional): Payments made before the run (instead of ``origination``).
            remaining_months (int, optional): Months to maturity on the statement.
            escrow_monthly (float, optional): Escrow included in ``payment_monthly``.
            extra_principal_monthly (float, optional): Extra principal paid every month.
            schedule (str, optional): ``"contract"`` (default) or ``"statement"`` (trust a current balance
                above the original schedule; see :mod:`life_model.debt.terms`).
            original_schedule (OriginalSchedule, optional): On a renewed loan, the schedule before its first
                renewal, which the end of the mortgage insurance follows.
            acquisition_debt (float, optional): The part of the balance borrowed to buy, build or improve the home
                (:attr:`acquisition_cap`). Defaults to all of it.
            grandfathered_debt (float, optional): The part of the balance under an earlier interest-deduction limit
                on a loan refinanced or renewed since, given to every tax system with a grandfather month. Defaults
                to the balance when the loan was taken out by a system's grandfather month.
            pmi (bool, optional): False: the loan carries no private mortgage insurance (e.g. it was cancelled
                already, or a lender-paid or piggyback loan). Defaults to True.
            pmi_monthly (float, optional): The statement's monthly PMI premium instead of the configured rate
                times the balance.
            appraised_value (float, optional): What the home was appraised at for this loan, when it refinanced an
                earlier one: PMI is measured against it instead of the purchase price. :meth:`refinance` sets it.
            upfront_insurance (float, optional): The premium paid at once for the loan's insurance when it was made
                (:class:`UpfrontInsurance`), in cash or added to the loan. It changes only what a tax return deducts. 0: a
                fee that the loan pays is a charge of the lender, whatever its rate.
            upfront_insurance_kind (str, optional): ``"premium"`` (the default) for the months after it, or
                ``"guarantee_fee"``, a government program's fee that counts in the year it is paid.
        """
        if prepayment_privilege is not None and extra_principal_monthly:
            raise ValueError("A lump-sum privilege cannot be combined with automatic extra principal")
        self.prepayment_privilege = prepayment_privilege
        # Intentionally does NOT call Loan.__init__ (no person/model yet); resolve the loan data
        # directly and register as an agent later in _attach.
        self.person = None
        self.start_date = start_year
        self.lien = PurchaseLien(acquisition_debt=acquisition_debt, grandfathered_debt=grandfathered_debt).attach(self)
        self.pmi = pmi
        self.pmi_monthly = pmi_monthly
        self.appraised_value = appraised_value
        #: The mortgage insurance paid for at once (:meth:`Home.buy` records a fee that the loan paid).
        self.upfront_insurance = _upfront_insurance(upfront_insurance, upfront_insurance_kind)
        self.escrow_monthly = escrow_monthly
        if escrow_monthly is not None and payment_monthly is not None:
            if escrow_monthly > payment_monthly:
                raise ValueError("escrow_monthly is larger than the monthly payment it is part of")
            payment_monthly = payment_monthly - escrow_monthly
        self._term_inputs = {
            "loan_amount": original_amount,
            "interest": None if rate_pct is None else MonthlyInterest(rate_pct, rate_compounding),
            "length_years": term_years,
            "principal": current_balance,
            "monthly_payment": payment_monthly,
            "term_months": term_months,
            "origination": origination,
            "payments_made": payments_made,
            "remaining_months": remaining_months,
            "extra_principal_monthly": extra_principal_monthly,
            "schedule": schedule,
        }
        # Until the mortgage is attached (and knows the as-of month) an origination date is not applied.
        self._set_terms(as_of=None, **{**self._term_inputs, "origination": None})
        self._renewal_baseline = original_schedule
        self._renewal_opening_payments = self.payments_made if original_schedule is not None else 0

        # Interest charged this year, accumulated payment by payment from each year start (the
        # itemized mortgage-interest deduction reads it). Until the first year starts it holds the
        # year's simple-interest estimate; a mortgage taken out mid-run starts at zero (_attach).
        self._open_books()
        self.interest_paid_this_year = self.get_interest_for_year()

    def _origination_input(self, as_of: tuple[int, int]):
        """The origination to apply at attach: explicit, else a past ``start_date`` year without a balance."""
        explicit = self._term_inputs["origination"]
        if explicit is not None:
            return explicit
        start = self.start_date
        inputs = self._term_inputs
        if (
            start is not None
            and inputs["principal"] is None
            and inputs["payments_made"] is None
            and int(start) < as_of[0]
        ):
            return (int(start), 1)
        return None

    def _apply_origination(self, as_of: tuple[int, int]) -> None:
        """Resolve the terms against the as-of month once the model is known."""
        origination = self._origination_input(as_of)
        if origination is not None:
            self._set_terms(as_of=as_of, **{**self._term_inputs, "origination": origination})
            if not self._run_started:
                self.interest_paid_this_year = self.get_interest_for_year()
        baseline = self._renewal_baseline
        bought_now = self.home is not None and self.home.purchase is not None
        if origination is None and bought_now and baseline is None and self.payments_made == 0:
            # The loan is made to buy the home, not taken over with payments behind it.
            self.repayment.origination = self.repayment.made_in = as_of
        if baseline is not None:
            self._renewal_opening_payments = self.payments_made
        self.lien.opened(self.borrowed)

    def pay_at_maturity(
        self, when: date, *, interest_due: float, cash_floor: float = 0.0, bridge: "DatedBridgeLine | None" = None
    ) -> None:
        """Discharge the live principal and quoted final interest before scheduled bills.

        An approved bridge draws up to the lesser of the whole cents needed and available credit.
        Draw spendable cash above the floor and carry any remaining gap as debt due next month.
        """
        if (when.year, when.month) != (self.model.year, self.model.month):
            raise ValueError("A mortgage payoff must execute in its scheduled month")
        if any(not math.isfinite(amount) or amount < 0 for amount in (interest_due, cash_floor)):
            raise ValueError("Final interest and cash floor must be finite and non-negative")
        if self.principal <= 0:
            return
        person = self.person
        if bridge is not None and bridge.person is not person:
            raise ValueError("The borrower must own the approved bridge line")
        principal = self.principal
        payoff = principal + interest_due
        bridge_draw = 0.0
        if bridge is not None:
            bank = person.primary_bank_account
            bank_cash = person.usable_bank_balance
            gap = snap_money(payoff + cash_floor - bank_cash)
            if gap > 0 and bank is not None and not bank.reserve:
                requested = min(_bridge_draw_amount(gap), bridge.get_available_credit())
                if requested > 0:
                    bridge_draw = bridge.draw(requested, when=when)

        cash_available = max(0.0, snap_money(person.usable_bank_balance - cash_floor))
        shortfall = 0.0
        for amount, account, sink, cause in (
            (principal, self, None, "mortgage payoff principal"),
            (interest_due, None, "mortgage interest", "mortgage payoff interest"),
        ):
            cash_requested = min(amount, cash_available)
            undrawn = person.deduct_from_bank_accounts(
                cash_requested, kind=FlowKind.HOUSING, to_account=account, sink=sink, cause=cause, include_reserve=False
            )
            cash_paid = cash_requested - undrawn
            cash_available = max(0.0, snap_money(cash_available - cash_paid))
            unpaid = snap_money(amount - cash_paid)
            person.add_debt(
                unpaid, kind=FlowKind.HOUSING, to_account=account, sink=sink, cause=cause, defer_until_next_month=True
            )
            shortfall += unpaid
        self.lien.start_month()  # the payoff takes the place of the month's payment
        self.principal = 0.0
        self.payments_made += 1
        self.stat_principal_payment_history.append(principal)
        self.stat_interest_payment_history.append(interest_due)
        self._record_month(principal, interest_due)
        currency = getattr(self, "currency", None)
        person.stat_housing_costs = snap_money(person.stat_housing_costs + person.in_reporting(payoff, currency))
        person.stat_interest_paid = snap_money(person.stat_interest_paid + person.in_reporting(interest_due, currency))
        event = Event(
            EventKind.MORTGAGE_PAID_AT_MATURITY,
            person=person,
            account=self,
            amount=payoff,
            cause="mortgage payoff",
            date=when.isoformat(),
            principal=principal,
            interest_due=interest_due,
            cash_floor=cash_floor,
            shortfall_debt=snap_money(shortfall),
        )
        if bridge is not None:
            event.details["bridge_draw"] = bridge_draw
        self.model.event_log.add(event)

    def prepay_surplus(self, when: date, *, cash_fraction: float = 1.0, cash_floor: float = 0.0) -> float:
        """Pay a fraction of cash above the tax holdback and cash floor after the month's bills."""
        from ..policies import available_cash_after_tax

        if (when.year, when.month) != (self.model.year, self.model.month) or self.model.current_stage != "post_step":
            raise ValueError("A surplus prepayment must execute after bills in its scheduled month")
        if when.day != monthrange(when.year, when.month)[1]:
            raise ValueError("A surplus prepayment must be dated on the last day of the month")
        if not 0 <= cash_fraction <= 1:
            raise ValueError("The prepayment cash fraction must be between zero and one")
        if not math.isfinite(cash_floor) or cash_floor < 0:
            raise ValueError("The prepayment cash floor must be finite and non-negative")
        if self.principal <= 0:
            return 0.0

        person = self.person
        cash_before = person.usable_bank_balance
        cash_after_tax = available_cash_after_tax(person, refresh_ledger=True)
        surplus = max(0.0, snap_money(cash_after_tax - cash_floor))
        wanted = Decimal(str(surplus)) * Decimal(str(cash_fraction))
        requested = float(wanted.quantize(Decimal("0.01"), rounding=ROUND_DOWN))
        paid = min(self.principal, requested)
        privilege = self.prepayment_privilege
        limit = privilege.remaining(when) if privilege is not None else None
        if limit is not None:
            paid = min(paid, float(limit))
        if paid:
            paid -= person.deduct_from_bank_accounts(
                paid, kind=FlowKind.HOUSING, to_account=self, cause="mortgage prepayment", include_reserve=False
            )
            self.principal -= paid
            self._record_month(paid, 0.0)
            if self.stat_principal_payment_history:
                self.stat_principal_payment_history[-1] += paid
            person.stat_housing_costs = snap_money(
                person.stat_housing_costs + person.in_reporting(paid, getattr(self, "currency", None))
            )
            if privilege is not None:
                privilege.record(when, Decimal(str(snap_money(paid))))
        event = Event(
            EventKind.MORTGAGE_PREPAYMENT,
            person=person,
            account=self,
            amount=paid,
            cause="month-end surplus",
            date=when.isoformat(),
            cash_before=cash_before,
            cash_floor=cash_floor,
            tax_holdback=snap_money(cash_before - cash_after_tax),
            cash_fraction=cash_fraction,
            requested=requested,
        )
        if limit is not None:
            event.details["limit_remaining"] = float(limit)
        self.model.event_log.add(event)
        return paid

    @property
    def borrowed(self) -> "tuple[int, int] | None":
        """``(year, month)`` the outstanding debt was borrowed: a renewed mortgage's is the origination of the
        schedule it renewed (:attr:`original_schedule`), since a renewal borrows nothing; otherwise the origination."""
        baseline = self._renewal_baseline
        if baseline is None:
            return self.origination
        return parse_origination(baseline.origination)

    @property
    def original_schedule(self) -> OriginalSchedule | None:
        """On a renewed loan, the schedule before its first renewal with the payments made since; None on any other."""
        baseline = self._renewal_baseline
        if baseline is None:
            return None
        return replace(
            baseline,
            payments_made=baseline.payments_made + self.payments_made - self._renewal_opening_payments,
        )

    def pmi_termination_reached(self, home_value: float, termination_ltv: float) -> bool:
        """Whether the PMI schedule reached its midpoint or the scheduled termination balance."""
        baseline = self._renewal_baseline
        if baseline is None:
            amount, rate, payment = self.loan_amount, self.yearly_interest_rate, self.monthly_payment
            term, made = self.term_months, self.payments_made
        else:
            amount, rate, payment = baseline.original_amount, baseline.rate_pct, baseline.payment_monthly
            term = baseline.term_months
            made = baseline.payments_made + self.payments_made - self._renewal_opening_payments
        if term and made * 2 >= term:
            return True
        return scheduled_balance(amount, rate, payment, made) / home_value * 100 <= termination_ltv

    def renew(
        self,
        *,
        rate_pct: float,
        rate_compounding: MortgageRateCompounding = "monthly",
        amortization_months: int | None = None,
        prepayment_privilege: MortgagePrepaymentPrivilege | Literal["uncapped"] | None = None,
    ) -> None:
        """Reprice the outstanding principal before the current month's payment.

        Use the remaining scheduled months unless a new amortization is given.
        The balance, acquisition debt classification and payment history carry forward.
        Omit the privilege to keep the cap and usage, pass new terms to reset them, or use
        ``"uncapped"`` to remove the cap.
        """
        if self.principal <= 0:
            return
        remaining = self.remaining_months if amortization_months is None else amortization_months
        if remaining <= 0:
            raise ValueError("A mortgage renewal requires a positive amortization in months")
        if not math.isfinite(rate_pct) or rate_pct < 0:
            raise ValueError("A mortgage renewal requires a finite, non-negative rate")
        if isinstance(prepayment_privilege, MortgagePrepaymentPrivilege):
            if prepayment_privilege.used:
                raise ValueError("A renewal's new prepayment privilege starts with zero usage")
            if self.extra_principal_monthly:
                raise ValueError("A lump-sum privilege cannot be combined with automatic extra principal")
        interest = MonthlyInterest(rate_pct, rate_compounding)
        effective_date = date(self.model.year, self.model.month, 1)
        origin = self.origination
        self._renewal_baseline = self.original_schedule or OriginalSchedule(
            original_amount=self.loan_amount,
            rate_pct=self.yearly_interest_rate,
            payment_monthly=self.monthly_payment,
            term_months=self.term_months,
            payments_made=self.payments_made,
            origination=None if origin is None else f"{origin[0]}-{origin[1]:02d}",
        )
        # Payment one is in this month; snapshots use the actual count of payments made.
        self._restart(self.principal, interest, remaining)
        self._renewal_opening_payments = 0
        if prepayment_privilege is not None:
            self.prepayment_privilege = None if prepayment_privilege == "uncapped" else prepayment_privilege
        self.model.event_log.add(
            Event(
                EventKind.MORTGAGE_RENEWED,
                person=self.person,
                amount=self.principal,
                account=self,
                cause="mortgage renewal",
                date=effective_date.isoformat(),
                rate_pct=rate_pct,
                rate_compounding=rate_compounding,
                amortization_months=remaining,
                monthly_payment=self.monthly_payment,
                message=f"{self.person.name} renewed the mortgage at {rate_pct:g}% for {remaining} payments "
                f"({self.model.format_money(self.monthly_payment, cents=True)}/month)",
            )
        )

    def refinance(
        self,
        rate_pct: float,
        *,
        term_months: int | None = None,
        term_years: float | None = None,
        costs: float = 0.0,
        finance_costs: bool = False,
        cash_out: float = 0.0,
        cash_out_for_improvements: bool = False,
        rate_compounding: MortgageRateCompounding = "monthly",
        pmi: bool | None = None,
        upfront_insurance: float | None = None,
        upfront_insurance_kind: UpfrontInsuranceKind | None = None,
    ) -> float:
        """Refinance (see :meth:`Loan.refinance`). A cash-out beyond the old balance is home-equity
        debt (its interest not deductible after 2017) unless ``cash_out_for_improvements`` (it then
        adds to the home's cost basis as an improvement and is acquisition debt). ``rate_compounding``
        is the new quote's convention; a semiannual quote is converted to the monthly equivalent. The lender's
        appraisal is the home's value now (:attr:`appraised_value`). ``pmi`` is whether the new loan carries mortgage
        insurance while its loan-to-value calls for it (None: as the old loan did). ``upfront_insurance`` is the part of
        the ``costs`` paid for the new loan's insurance, of the kind ``upfront_insurance_kind`` (as in the constructor)."""
        insured = _upfront_insurance(upfront_insurance, upfront_insurance_kind, (self.model.year, self.model.month))
        old_insurance = self._upfront_insurance_to_now()
        self._cash_out_for_improvements = cash_out_for_improvements
        new_principal = self._refinance(
            MonthlyInterest(rate_pct, rate_compounding),
            term_months=term_months,
            term_years=term_years,
            costs=costs,
            finance_costs=finance_costs,
            cash_out=cash_out,
        )
        self._renewal_baseline = None
        self._renewal_opening_payments = 0
        self.prepayment_privilege = None  # A refinance creates a new loan with a new contract.
        if pmi is not None:
            self.pmi = pmi
        self.pmi_monthly = None  # The old loan's premium: the new one's is the configured rate of its balance.
        self.upfront_insurance = old_insurance if insured is None else replace(insured, replaced=old_insurance)
        if self.home is not None:
            self.appraised_value = self.home.home_value
        return new_principal

    def year_so_far(self) -> dict:
        """The year's payments, and what was paid at once for insurance that this year ended (``ended_insurance``)."""
        ended, premium = [], self.upfront_insurance
        while premium is not None:
            if premium.ended is not None and premium.ended[0] == self.model.year:
                ended.append(replace(premium, replaced=None))
            premium = premium.replaced
        return {**super().year_so_far(), **({"ended_insurance": ended} if ended else {})}

    def resume_year(self, figures) -> None:
        figures = dict(figures)
        ended = None
        for premium in reversed(figures.pop("ended_insurance", ())):
            ended = replace(premium, replaced=ended)
        if ended is not None:
            own = self.upfront_insurance
            self.upfront_insurance = ended if own is None else replace(own, replaced=ended)
        super().resume_year(figures)

    def end_upfront_insurance(self) -> None:
        """From this month on, what is left of the insurance paid for at once (:attr:`upfront_insurance`) is nobody's."""
        self.upfront_insurance = self._upfront_insurance_to_now()

    def _upfront_insurance_to_now(self) -> UpfrontInsurance | None:
        """:attr:`upfront_insurance` as it is when this month ends it."""
        insurance = self.upfront_insurance
        if insurance is None or insurance.ended is not None:
            return insurance
        now = (self.model.year, self.model.month)
        return replace(insurance, paid=insurance.paid or self.borrowed, term_months=self.term_months, ended=now)

    def _pay_cash_out(self, amount: float, cause: str) -> None:
        home = self.home
        if not getattr(self, "_cash_out_for_improvements", False) or home is None:
            super()._pay_cash_out(amount, cause)
            return
        # Spent on the home: an improvement (cost basis), borrowed from the mortgage.
        home.total_improvements += amount
        self.model.ledger.post(
            amount,
            FlowKind.BORROW,
            from_account=self,
            sink=f"improvements: {home.name}",
            cause=cause,
            agent=self.person,
        )

    def _on_refinance(self, old_principal: float, new_principal: float) -> None:
        self.lien.refinanced(
            old_principal, new_principal, for_improvements=getattr(self, "_cash_out_for_improvements", False)
        )

    def close(self, paid: float) -> None:
        super().close(paid)
        self.model.registries.mortgages.unregister(self.person, self)

    def collect_stats(self):
        self.stat_mortgage_principal = 0.0 if self.person.is_deceased else self.principal

    def _attach(self, person: Person) -> None:
        """Bind this mortgage to its owner and register it as a model agent."""
        self.person = person
        LifeModelAgent.__init__(self, person.model)
        # A mortgage sits where its home does, in its currency.
        home = self.home
        if home is not None:
            self.jurisdiction, self.currency = home.jurisdiction, home.currency
            self.model.register_currency(self.currency, self)
        else:
            assign_situs(self, person)
        self._apply_origination((self.model.year, self.model.month))
        if self._run_started:
            self.interest_paid_this_year = 0.0  # taken out mid-run: this year's payments accumulate
        self.model.registries.mortgages.register(person, self)

    def get_monthly_payment(self) -> float:
        """Fully-amortizing monthly payment (guards the 0% case via the Loan ABC)."""
        return self.calculate_monthly_payment()

    def get_interest_for_year(self) -> float:
        """A full year's simple interest on the current principal."""
        return self.get_interest_amount("year")

    def get_payment_due_for_year(self) -> float:
        """Approximate cash due this year (a year of scheduled payments, capped at payoff)."""
        yearly_payment = self.monthly_payment * 12
        return min(yearly_payment, self.principal + self.get_interest_amount("year"))


def __getattr__(name: str):
    """``qualified_residence_interest`` under its legacy import path (the U.S. rule,
    :func:`life_model.countries.us.person_rules.qualified_residence_interest`)."""
    if name == "qualified_residence_interest":
        from ..countries.us.person_rules import qualified_residence_interest

        warn_moved_name(__name__, name, "life_model.countries.us.person_rules")
        return qualified_residence_interest
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


accepts_aliases(Mortgage)
