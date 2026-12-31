# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian part of a person: :class:`CAProfile` (``person.profile("CA")``), the pack's ``profile_factory``.

It holds what Canada keeps about a person across years, and stays with them after they leave:

* ``rooms``, ``pension_records``, ``pension_inputs`` and ``elections`` (from :class:`~life_model.people.country_profile.CountryProfile`):
  the room under each Canadian account kind, the CPP and OAS records, the person's CPP and OAS
  entries from the household spec and their pension-split elections, which the features read;
* :attr:`CAProfile.payments`: what was paid toward each tax year during it (income tax withheld, instalments,
  payroll contributions), recorded as it is paid;
* :attr:`CAProfile.returns`: each settled year's ``TaxResult``;
* :attr:`CAProfile.carryforwards`: the gifts, net capital losses and minimum tax each settled return left for later
  ones;
* :attr:`CAProfile.pension_adjustments` and :attr:`CAProfile.attributed`: what the RRSP room and the spousal RRSP's
  attribution read of earlier years;
* :attr:`CAProfile.cpp` and :attr:`CAProfile.oas`: what the person's CPP and OAS are figured on besides their records
  (:class:`CPPStanding`, :class:`OASStanding`);
* :attr:`CAProfile.earlier_returns` and :attr:`CAProfile.housing`: the returns from before the run and the rent and property
  tax of each year, which the benefits are figured on (:mod:`~life_model.countries.ca.benefits`);
* :attr:`CAProfile.hbp`: the Home Buyers' Plan's record (:class:`~life_model.countries.ca.hbp.HomeBuyersPlan`);
* :attr:`CAProfile.residences`: the years each home was designated a principal residence for, with
  :attr:`CAProfile.designated_before` for homes sold before the run and :attr:`CAProfile.married_in`, since when a couple
  shares them;
* :attr:`CAProfile.acb_pools`: the adjusted cost base of the person's holdings outside registered plans, in CAD
  (:class:`ACBPools`): one pool per security across all of their accounts (the accounts naming the same
  ``security``; an account without one is its own pool). This is the Canadian tax system's own record of basis
  (``keeps_basis``): the tax system routes every purchase, sale, gift and step-up to it by value
  (``CATaxSystem.record_basis``, a :class:`~life_model.tax_system.BasisChange`), the engine's lots stay the
  engine's record, and the return books the pool's gains in place of the engine's.

The pool's rules are the neutral :class:`~life_model.cross_border.PoolBasis`'s (the average cost in CAD at each
transaction's rate, by value) and the superficial-loss rule, which the pools add: a loss is denied for the part sold
that the person or their spouse also bought within 30 days before or after the sale and still holds, and the denied
loss is added to the cost of what was bought. The model has months, not days: a purchase in the month of the sale, the
one before or the one after counts. The part is by value, where the CRA counts units (its administrative position, document
2023-0972451E5): the two differ when the price moved between the sale and the purchase in another month. A purchase in
January cannot deny a loss of the December before, whose year is settled.
"""

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from ...cross_border import PoolBasis
from ...people.country_profile import CountryProfile
from ...tax_system import ACQUIRED, DISPOSED
from .benefits import EarlierReturn, HousingPaid, family_of, refigure
from .facts import NO_CARRYFORWARDS, Carryforwards
from .first_home import has_started
from .hbp import HomeBuyersPlan
from .payroll import MONTHS

if TYPE_CHECKING:
    from ...people.person import Person

__all__ = ["ACBPools", "CAPayments", "CAProfile", "CPPSpouse", "CPPStanding", "OASStanding", "Withheld", "ca_profile"]


@dataclass
class _Loss:
    """A sale at a loss, while a purchase can still deny part of it: its month (counted from year 0), what of the value
    sold is not matched with a purchase yet, the loss for each dollar of it, the account and its owners."""

    month: int
    value: float
    rate: float
    account: Any
    #: Whose loss it is, with their shares (``FinancialAccount.income_owners`` at the sale).
    owners: list[tuple[Any, float]]


class ACBPools(PoolBasis):
    """A person's adjusted cost base by security, in CAD (see the module docstring): a
    :class:`~life_model.cross_border.PoolBasis` pooled by security across the person's accounts. ``gains`` keeps
    each disposition's gain by year for the return (``gains_by_source``). A couple's joint account is in the pools of the
    spouse it is titled to, and half of its gains (and of a denied loss) is in the other's ``gains``."""

    def __init__(self) -> None:
        super().__init__("CAD", by_security=True)
        #: ``pool key -> [[month, value], ...]``: recent purchases not matched with a loss yet, in CAD.
        self._bought: dict[Any, list[list[float]]] = {}
        self._losses: dict[Any, list[_Loss]] = {}
        #: The accounts that left the pools at the owner's death (:meth:`pass_on`), by ``id``. They are the owner's a little
        #: longer, until the estate passes.
        self._passed: dict[int, Any] = {}

    def _members(self, account: Any) -> list:
        """The accounts sharing ``account``'s pool, without those that left it at the owner's death."""
        return [other for other in super()._members(account) if other is account or id(other) not in self._passed]

    def _seed(self, account: Any, basis: float, month: "tuple[int, int] | None") -> float:
        """The account's cost when it is first seen: the household's figure (``accounts[].canada.adjusted_cost_base``), else its
        lots'."""
        from .. import item_block

        block = item_block(account, "CA")
        given = None if block is None else block.adjusted_cost_base
        return super()._seed(account, basis, month) if given is None else given

    def record(self, change: Any) -> float | None:
        """Keep the pool of ``change``'s account through a purchase (cost in CAD at the transaction's rate), a
        reinvested distribution, a sale (the average cost of the part sold, and the gain after the superficial-loss
        rule), a gift to a charity (no gain: listed securities) and a step-up."""
        account = change.account
        if id(account) in self._passed:
            return None  # the step-up at the death: the heir's pools have the new cost
        year, m = change.month
        month = year * 12 + m
        cad = _convert(account, 1.0, "CAD", change.month)
        gain = super().record(change)
        if change.kind == ACQUIRED:
            self._deny_earlier_losses(account, change.amount * cad, month)
        elif change.kind == DISPOSED and gain is not None and gain < 0:
            self._deny_loss(account, change, change.amount * cad, -gain, month, cad)
        return gain

    def _gains_of(self, person: Any) -> "dict[tuple[int, int], list[tuple[int, float, str | None]]]":
        return person.profile("CA").acb_pools.gains if "CA" in person.profiles else self.gains

    def _deny_loss(self, account: Any, change: Any, sold: float, loss: float, month: int, cad: float) -> None:
        """Deny the part of a ``loss`` on ``sold`` matched by earlier purchases still held, and keep the rest open for
        purchases to come."""
        open_loss = _Loss(month, sold, loss / sold, account, account.income_owners())
        for pools, key, holder in self._affiliated(account):
            if pools is self:
                held = self._value(account, change.value_before - change.amount, change.month) * cad
            else:
                held = _convert(holder, holder.balance, "CAD", change.month)
            for purchase in pools._bought.get(key, ()):
                if month - purchase[0] <= 1:
                    matched = min(open_loss.value, purchase[1], held)
                    held -= matched
                    purchase[1] -= matched
                    self._deny(open_loss, matched, pools, key)
        self._losses.setdefault(self._key(account), []).append(open_loss)

    def keep_loss(self, account: Any, month: int, sold: float, loss: float) -> None:
        """Keep a sale of ``account``'s from before the run open for a purchase that makes it a superficial loss: ``loss`` on what
        was ``sold`` in ``month``."""
        kept = _Loss(month, sold, loss / sold, account, account.income_owners())
        self._losses.setdefault(self._key(account), []).append(kept)

    def _deny_earlier_losses(self, account: Any, bought: float, month: int) -> None:
        """Deny the open losses of the person, and of their spouse, that a purchase of ``bought`` follows."""
        key = self._key(account)
        purchase = [month, bought]
        for pools, other_key, _ in self._affiliated(account):
            for loss in pools._losses.get(other_key, ()):
                same_year = (loss.month - 1) // 12 == (month - 1) // 12
                if month - loss.month <= 1 and same_year:
                    matched = min(loss.value, purchase[1])
                    purchase[1] -= matched
                    pools._deny(loss, matched, self, key)
        kept = [one for one in self._bought.get(key, ()) if month - one[0] <= 1]
        self._bought[key] = [*kept, purchase]
        self._losses[key] = [loss for loss in self._losses.get(key, ()) if month - loss.month <= 1]

    def _deny(self, loss: _Loss, matched: float, buyer: "ACBPools", key: Any) -> None:
        """Take the part of ``loss`` on ``matched`` out of the year's gains and add it to the ``buyer``'s cost."""
        if matched <= 0:
            return
        loss.value -= matched
        denied = matched * loss.rate
        self._book(loss.account, ((loss.month - 1) // 12, (loss.month - 1) % 12 + 1), denied, loss.owners)
        buyer.pools[key][1] += denied

    def pass_on(self, account: Any, heir: Any, month: tuple[int, int], *, sold: bool) -> None:
        """Move ``account``'s share of its pool to ``heir``'s pools at its owner's death: at the value when it is deemed
        ``sold`` (the gain is booked, and a loss is not a superficial one), else at its cost. ``heir`` is None for one Canada
        keeps no pools for, and for an estate nobody inherits."""
        value = _convert(account, account.balance, "CAD", month)
        cost = self.cost(account, month)
        if sold:
            self._book(account, month, value - cost)
        self.pools[self._key(account)][1] -= cost
        self._passed[id(account)] = account
        if heir is not None:
            ca_profile(heir).acb_pools._receive(account, heir, value if sold else cost, month)

    def _receive(self, account: Any, heir: Any, cost: float, month: tuple[int, int]) -> None:
        """Add an inherited ``account`` with ``cost`` to the pools of ``heir``, who does not own it yet: to the one they
        have of its security, which another inherited account may have started."""
        security = getattr(account, "security", None)
        if security is None:
            self.pools[id(account)] = [account, cost]
            return
        key = (heir.unique_id, security)
        if key not in self.pools:
            same = [other for other in heir.brokerage_accounts if other.security == security and other is not account]
            self.pools[key] = self._pool(same[0], same[0].cost_basis, month) if same else [account, 0.0]
        self.pools[key][1] += cost
        self._counted.setdefault(key, {})[id(account)] = account

    def _affiliated(self, account: Any) -> "list[tuple[ACBPools, Any, Any]]":
        """``(pools, pool key, account)`` of the holders whose purchases of ``account``'s security count: the owner, and a
        spouse holding the same named security."""
        found = [(self, self._key(account), account)]
        spouse = account.person.spouse
        security = getattr(account, "security", None)
        if security is not None and spouse is not None and "CA" in spouse.profiles:
            theirs = [other for other in spouse.brokerage_accounts if getattr(other, "security", None) == security]
            pools = spouse.profile("CA").acb_pools
            if theirs and pools._key(theirs[0]) in pools.pools:
                found.append((pools, pools._key(theirs[0]), theirs[0]))
        return found


@dataclass(frozen=True)
class Withheld:
    """One contribution an employer withheld (``employer``: the record its jobs share) from a payment for ``job``, in CAD: its
    item ``name``, the ``month``, the ``amount`` and the ``wages`` it was figured on."""

    employer: Any
    job: Any
    month: int
    name: str
    amount: float
    wages: float


@dataclass
class CAPayments:
    """What was paid toward one tax year during it, in CAD: income tax withheld, instalments, and the payroll
    contributions withheld by item name (with the wages each was figured on, and by employer)."""

    withheld: float = 0.0
    instalments: float = 0.0
    contributions: dict[str, float] = field(default_factory=dict)
    contribution_wages: dict[str, float] = field(default_factory=dict)
    by_employer: list[Withheld] = field(default_factory=list)
    #: Lump sums each payer paid (a pension plan or an account), by its ``unique_id``: the rate withheld is on the total.
    lump_sums: dict[int, float] = field(default_factory=dict)

    def employer_wages(self, employer: Any, name: str, months: range) -> float:
        """The wages ``employer`` withheld the contribution ``name`` on in ``months``."""
        return sum(w.wages for w in self.by_employer if w.employer is employer and w.name == name and w.month in months)

    def wages(self, model: Any, year: int) -> list[dict[int, float]]:
        """What each employer that withheld a contribution paid in ``year``, the current one: its payroll wages by month, in
        CAD at the rate of each month. A job counts when something was withheld from its pay for this person, so whoever
        inherits the job of somebody who dies has none of its wages."""
        if year != model.year:
            return []
        jobs = {id(one.job) for one in self.by_employer}
        paid = []
        for employer in {id(one.employer): one.employer for one in self.by_employer}.values():
            by_month: dict[int, float] = {}
            for payment in employer.payments:
                if id(payment.job) in jobs:
                    month = model.month - (model.period - payment.period)
                    wages = model.fx.convert(payment.payroll_wages, payment.job.currency, "CAD", when=(year, month))
                    by_month[month] = by_month.get(month, 0.0) + wages
            paid.append(by_month)
        return paid


@dataclass
class CPPSpouse:
    """A deceased spouse's CPP, which a survivor's pension is figured on: their pension at the normal age (``parts``, a
    :class:`~life_model.countries.ca.cpp.Parts`) in the money of ``year``, and the ``first`` month the survivor's pension
    is paid for (counted from year 0). For one paid since before the run, ``least_maximum`` keeps the maximum on both
    pensions from lowering what was stated."""

    parts: Any
    year: int
    first: int
    least_maximum: float = 0.0


@dataclass
class CPPStanding:
    """What a person's Canada Pension Plan benefits are figured on besides their record of earnings."""

    #: The statement's pension at 65, a month, in the money of the run's first year.
    statement_monthly: float | None = None
    #: The retirement pension paid since before the run, a month, in the money of the run's first year, without the
    #: post-retirement benefits paid with it when they were stated apart.
    paid_monthly: float | None = None
    #: Those benefits, a month, in the same money.
    post_retirement_paid_monthly: float = 0.0
    #: The birth months (counted from year 0) of the children the person raised, for the child-rearing drop-out.
    children: tuple[int, ...] = ()
    #: The spouses who died, for the survivor's pension (one is paid: the larger).
    spouses: list[CPPSpouse] = field(default_factory=list)
    #: The pension at the normal age, by what it was figured for (``CanadaPensionPlan.at_normal_age``).
    figured: dict[Any, Any] = field(default_factory=dict)


@dataclass
class OASStanding:
    """What a person's Old Age Security pension is figured on besides the years they lived in Canada."""

    #: The years in Canada after the counting age when the pension was (or will be) claimed, when stated.
    years_at_claim: float | None = None
    #: The month the application was approved (counted from year 0) and the part of the full pension it gave, by the month
    #: claimed (``OldAgeSecurity.award``).
    awards: dict[int, tuple[int, float]] = field(default_factory=dict)


class CAProfile(CountryProfile):
    """A person's Canadian record (see the module docstring)."""

    def __init__(self, person: "Person", country: str = "CA"):
        super().__init__(person, country)
        #: What was paid toward each tax year, by year.
        self.payments: dict[int, CAPayments] = {}
        #: Each settled year's ``TaxResult``, by year.
        self.returns: dict[int, Any] = {}
        #: What each settled return left for later ones, by the first year it is for (:meth:`carried_into`).
        self.carryforwards: dict[int, Carryforwards] = {}
        #: The pension adjustments of each closed year (they reduce the next year's RRSP room).
        self.pension_adjustments: dict[int, float] = {}
        #: What the person reported of a spouse's withdrawals from spousal plans, by year (Form T2205).
        self.attributed: dict[int, float] = {}
        #: The RRIFs the person took over from a spouse who died.
        self.funds_taken_over: list[Any] = []
        #: The person's RRIFs that a spousal RRIF's money was moved into.
        self.spousal_funds: list[Any] = []
        #: At the person's death: who reports which of the year's withdrawals from their plans, ``(contributor, entry)``.
        self.reported_by_spouse: list[tuple[Any, Any]] = []
        #: The years the exemption covered of each home sold or asked about, ``id(home) -> (home, years, settled)``.
        self.residences: dict[int, tuple[Any, frozenset[int], bool]] = {}
        #: The years that homes sold before the run took of the person's, their spouse's homes included.
        self.designated_before: frozenset[int] = frozenset()
        #: The last year the person lived in a home of theirs that was sold before the run (None: none is given).
        self.last_lived_in_own_home: int | None = None
        #: The year the person married their spouse, None for a marriage from before the run.
        self.married_in: int | None = None
        #: The year and month of that marriage, None for one from before the run.
        self.married_on: tuple[int, int] | None = None
        #: The Canada Pension Plan: the statement, the pension in payment, children raised and spouses who died.
        self.cpp = CPPStanding()
        #: Old Age Security: the years stated and the pension awarded.
        self.oas = OASStanding()
        #: The homes the person sold, by ledger label (whether a home of an earlier year was theirs, and since when).
        self.homes: dict[str, Any] = {}
        #: The person's participation in the Home Buyers' Plan.
        self._hbp = HomeBuyersPlan(person)
        #: FHSA balances left to an estate that nobody inherits: the estate's income, in CAD.
        self.estate_income = 0.0
        #: The value of the estate that passes by the will, set at the person's death.
        self.probate_value: float | None = None
        #: The children the person left to an heir, for their last return (``children.leave_children``).
        self.children_left: tuple[Any, ...] = ()
        #: What the household had paid for the care of each of its children in the year by the person's death, for the
        #: same.
        self.care_paid: tuple[tuple[Any, float], ...] = ()
        #: The homes of spouses who died, with the month of the death (``first_home.keep_homes``).
        self.late_spouses_homes: tuple[tuple[int, Any], ...] = ()
        #: Which payer was given the person's personal amounts on Form TD1, ``(month, {id(payer): whether it was})``.
        self.td1: tuple[int, dict[int, bool]] = (-1, {})
        #: Returns from before the run, by year (:meth:`add_earlier_return`).
        self.earlier_returns: dict[int, EarlierReturn] = {}
        #: What the household paid for its homes in each settled year. A couple's record is one that both hold.
        self.housing: dict[int, HousingPaid] = {}
        #: What the person had paid for homes by the start of a run that goes on with a year, ``(year, paid)``.
        self.housing_so_far: tuple[int, HousingPaid] = (0, HousingPaid())
        #: The small benefits paid as one amount, ``(kind, tax year) -> [{month: what the payment had for it}, ...]``. Each was paid
        #: in its first month.
        self.paid_at_once: dict[tuple[str, int], list[dict[tuple[int, int], float]]] = {}
        #: The adjusted cost base of the holdings outside registered plans, by security.
        self.acb_pools = ACBPools()

    @property
    def hbp(self) -> HomeBuyersPlan:
        """The person's participation in the Home Buyers' Plan, with what the spec says of it before the run."""
        self._hbp.read_history()
        return self._hbp

    def on_year_end(self) -> None:
        """The FHSAs that have to close by now become RRSPs or RRIFs, and nothing goes on being saved into an RRSP that became a
        RRIF."""
        from .accounts import stop_saving_into_rrifs
        from .fhsa import close_ended

        close_ended(self.person)
        stop_saving_into_rrifs(self.person)

    def carried_into(self, year: int) -> Carryforwards:
        """The gifts, capital losses and minimum tax that returns before ``year`` left it."""
        first = max((since for since in self.carryforwards if since <= year), default=None)
        return NO_CARRYFORWARDS if first is None else self.carryforwards[first]

    def add_earlier_return(
        self, year: int, net_income: float, *, rent: float = 0.0, property_tax: float = 0.0
    ) -> EarlierReturn:
        """Record the person's return for ``year`` from before the run, in CAD: its net income (line 23600), and the rent and
        property tax they paid in the year (one of a couple has the couple's). The benefits of the first months are figured
        on it (:mod:`~life_model.countries.ca.benefits`). Before the run starts only."""
        if self.person.model.simulated_years:
            raise ValueError("an earlier return is recorded before the run starts")
        found = self.earlier_returns[year] = EarlierReturn(net_income, HousingPaid(rent, property_tax))
        refigure(family_of(self.person))
        return found

    def share_earlier_housing(self, year: int, spouse: "Person") -> None:
        """Take the rent and property tax of ``year``, from before the run, from the return of ``spouse``: they are the
        couple's, one record that both hold, and still count for whichever of the two survives."""
        given = ca_profile(spouse).earlier_returns.get(year)
        if given is not None:
            self.earlier_returns[year] = replace(self.earlier_returns[year], housing=given.housing)

    def net_income(self, year: int) -> float | None:
        """Line 23600 of the person's return for ``year``: the one entered, else the run's when it has the whole year; None when
        neither is known."""
        if year in self.earlier_returns:
            return self.earlier_returns[year].net_income
        model = self.person.model
        if year not in self.returns or model.months_in_year(year) < MONTHS:
            return None
        federal = self.returns[year].detail.federal.detail
        return None if federal is None else federal.net_income

    def housing_paid(self, year: int) -> HousingPaid | None:
        """What the household paid for its homes in ``year``, entered or settled in the run; None when neither is known."""
        entered = self.earlier_returns.get(year)
        return self.housing.get(year) if entered is None else entered.housing

    def on_marriage(self, spouse: "Person") -> None:
        """Keep the year of a marriage in the run. The couple's benefits are figured on both incomes from the next month (once
        both are married: the engine tells each in turn)."""
        model = self.person.model
        self.married_on = (model.year, model.month) if has_started(model) else None
        self.married_in = None if self.married_on is None else self.married_on[0]
        if spouse.spouse is self.person and self.country in spouse.profiles:
            refigure(family_of(self.person))

    def payments_for(self, year: int) -> CAPayments:
        """The payments toward tax year ``year`` (created empty the first time)."""
        found = self.payments.get(year)
        if found is None:
            found = self.payments[year] = CAPayments()
        return found


def _convert(account: Any, amount: float, currency: str, month: tuple[int, int]) -> float:
    """``amount`` in ``account``'s currency, in ``currency`` at ``month``'s rate."""
    if account.currency == currency:
        return amount
    return account.model.fx.convert(amount, account.currency, currency, when=month)


def ca_profile(person: "Person") -> CAProfile:
    """``person``'s Canadian profile, connecting Canada to them if it is not yet."""
    return person.connect_country("CA")
