# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from collections.abc import Mapping

from ..model import LifeModel, LifeModelAgent
from .country_profile import accepts_aliases
from .payment_unit import DEFAULT_WITHDRAWAL_ORDER, PaymentUnit, validate_withdrawal_floors, validate_withdrawal_order
from .shared_settlement import settle_month, settle_year


class Family(LifeModelAgent):
    """A household: one or more payment units (see :class:`~life_model.people.payment_unit.PaymentUnit`).

    Each month the family's payment units pay the month's bills through the household waterfall
    (``step``); in December, after the month's bills, they settle the year's taxes
    (``on_year_end``).
    """

    STATS_OWNED = frozenset({"stat_debt"})
    #: The members' debts, each converted from its currency (:meth:`collect_stats`).
    STATS_IN_REPORTING_CURRENCY = True

    def __init__(
        self,
        model: LifeModel,
        *args,
        withdrawal_order: "tuple[str, ...] | None" = None,
        withdrawal_floors: "Mapping[str, float] | None" = None,
        shared_waterfall: bool | None = None,
    ):
        """Family

        Args:
            model (LifeModel): LifeModel.
            args (Person): Family members.
            withdrawal_order (tuple[str, ...], optional): The household payment waterfall its tax
                units use (see :data:`~life_model.people.payment_unit.DEFAULT_WITHDRAWAL_ORDER`, the
                default: bank, fixed_income, brokerage, roth_basis, pretax, roth_earnings, reserve).
                Keyword-only.
            withdrawal_floors (Mapping[str, float], optional): Household-wide minimum combined
                balance to keep in each named non-bank waterfall source, in the reporting currency (an
                account in another currency counts at the month's exchange rate; ``"roth"`` covers both
                ``"roth_basis"`` and ``"roth_earnings"``). Waterfall draws stop at each floor and
                spill to the next source; statutory RMDs, HSA medical reimbursements, Roth
                conversions, contribution plans and explicit events still run. Keyword-only.
            shared_waterfall (bool, optional): How married members pay (the household's grouping into payment
                units): True, a couple always shares one waterfall; False, every member pays from their own
                (joint accounts stay usable by both); None (the default), a couple shares one unless an election of a
                tax system covering them keeps their money apart (``TaxSystem.pays_separately``: the U.S.
                married-filing-separately election). Keyword-only.
        """
        super().__init__(model)
        self.members = list(args)
        # Kept as given (an order may leave out the fixed_income / reserve sources); each tax unit
        # normalizes it.
        validate_withdrawal_order(withdrawal_order)
        self.withdrawal_order = DEFAULT_WITHDRAWAL_ORDER if withdrawal_order is None else tuple(withdrawal_order)
        self._withdrawal_floors: dict[str, float] = {}
        self.withdrawal_floors = withdrawal_floors
        if shared_waterfall is not None and not isinstance(shared_waterfall, bool):
            raise TypeError(f"shared_waterfall must be True, False or None; got {shared_waterfall!r}")
        self.shared_waterfall = shared_waterfall

    def shares_waterfall(self, member) -> bool:
        """Whether married ``member`` pays through one waterfall with their spouse (:attr:`shared_waterfall`; by
        default unless a tax system of a country the model involves says that an election covering either of the two keeps
        their money apart). The answer is the same for both spouses. Independent of any one tax system."""
        if self.shared_waterfall is not None:
            return self.shared_waterfall
        from ..tax_coordinator import involved_tax_systems

        year = member.model.year
        # An election is a tie of one of them alone when the other has none to the system's country.
        couple = [member] if member.spouse is None else [member, member.spouse]
        return not any(
            system.pays_separately(one, year) for system in involved_tax_systems(member.model) for one in couple
        )

    @property
    def withdrawal_floors(self) -> dict[str, float]:
        """Household-wide minimum combined balance to keep in each named non-bank waterfall source."""
        return dict(self._withdrawal_floors)

    @withdrawal_floors.setter
    def withdrawal_floors(self, value: "Mapping[str, float] | None") -> None:
        self._withdrawal_floors = validate_withdrawal_floors(value)

    @property
    def bank_account_balance(self) -> float:
        return sum(x.bank_account_balance for x in self.members)

    @property
    def debt(self) -> float:
        return sum(x.debt for x in self.members)

    @property
    def combined_spending(self) -> float:
        """This year's spending across members: base spending plus the year's one-time expenses."""
        return sum(x.spending.get_yearly_spending() for x in self.members)

    def __getitem__(self, key):
        matches = {x.name: x for x in self.members}
        return matches[key]

    def _repr_html_(self):
        return "<b>Family:</b><ul>" + "".join(f"<li>{x._repr_html_()}</li>" for x in self.members) + "</ul>"

    def pay_bills(self, spending_balance: float) -> float:
        """Pay ``spending_balance`` now, through each payment unit's household waterfall in turn.

        Args:
            spending_balance (float): Amount of spending left to pay.

        Returns:
            float: Balance remaining after paying bills.
        """
        units = PaymentUnit.build(self)
        PaymentUnit.allocate_floor_budgets(units)
        for unit in units:
            if spending_balance <= 0:
                return 0
            spending_balance = unit.pay_bills(spending_balance)
        return spending_balance

    # NOTE: Family deliberately has no get_income_taxes_due. Tax math happens exclusively in the
    # payment units' tax systems (the U.S. filing unit is state-pack- and SALT-aware); a family-level
    # computation would silently use the DEFAULT flat state rate and ignore both. Use
    # PaymentUnit.build(family) and the units' get_income_taxes_due if unit taxes are needed.

    def step(self):
        # Family performs no tax math. It groups its members into payment units and lets each
        # payment unit pay the month's bills (spending, one-time expenses, carried debt).
        units = PaymentUnit.build(self)
        PaymentUnit.allocate_floor_budgets(units)
        settle_month(units)

    def on_year_end(self):
        # After December's bills: each payment unit settles the year's taxes.
        units = PaymentUnit.build(self)
        PaymentUnit.allocate_floor_budgets(units)
        settle_year(units)

    def collect_stats(self):
        # Debt stat reflects the unpaid-bills carryover plus outstanding balances on registered
        # debts and mortgages, so serviced debt is visible in net-worth reporting.
        if self.model.multi_currency:
            self.stat_debt = sum(m.debt_in_reporting() for m in self.members)
        else:
            self.stat_debt = self.debt + sum(m.outstanding_debt_balance for m in self.members)


# A pack's legacy spellings on Family (the U.S. ``filing_status``, ``federal_deductions``, ...): its alias table.
accepts_aliases(Family)
