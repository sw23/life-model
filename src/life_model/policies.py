# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Standing savings policies: recurring contributions, a surplus sweep, a standing conversion.

Each policy is a plain object attached to a person; the engine carries it out every period until it is
changed or removed, so a running model can change it between months:

* :class:`ContributionPlan` (``person.add_contribution_plan(plan)``, ``person.contribution_plans``):
  money into an account every month. ``source="payroll"`` into a 401(k) sets the plan's deferral percent
  (``bucket`` pre-tax, Roth or after-tax); into an HSA it is a §125 payroll deferral (excluded from wages
  and FICA). Otherwise (``source="bank"``) it moves money from the owner's bank after the month's bills,
  using spendable cash after the monthly tax holdback, and a tax-advantaged
  account takes at most its remaining room. ``amount_annual`` (a year's amount in the account's currency, or
  ``"max"``: the account's limit) is spread evenly over the plan's ``months``; ``pct_of_pay`` takes that percent of the month's
  gross W-2 pay. ``start`` / ``end`` bound the months a plan contributes in. Change it with :meth:`ContributionPlan.set_rate` / :meth:`ContributionPlan.set_amount`, or
  replace it (``person.add_contribution_plan`` replaces the plan for the same account and bucket). A person's plans are
  paid in the order they were added while the cash and a shared limit last. Two spouses whose cash cannot pay for all their
  plans of a month divide what they hold jointly by what each still wants beyond their own money (:func:`_share_cash`),
  whichever of them is listed or made first. Where one person's policy does go before another's (two sweeps of one joint
  account, two conversions up to the top of one bracket), they go by name.
* :class:`SavingsPolicy` (``person.savings_policy = SavingsPolicy(cash_floor=, sweep_to=)``; None holds
  cash): once a year, after the year's taxes are paid, cash in the owner's banks above ``cash_floor``
  moves to ``sweep_to`` (a brokerage account, a fixed-income holding, a savings account or a
  tax-advantaged account within its room).
* A standing conversion policy (``person.roth_conversion_policy``): every December before the year's taxes the
  runner calls its ``on_year_end(person)``. The U.S. pack's :class:`~life_model.countries.us.policies.RothConversionPolicy`
  converts traditional IRA money to a Roth IRA. This module answers ``RothConversionPolicy``, ``convert_to_roth``,
  ``bracket_top`` and ``conversion_room`` from the U.S. pack (their legacy import path).
"""

import math
from typing import TYPE_CHECKING, ClassVar

from ._aliases import warn_moved_name
from .ledger import FlowKind
from .model import Event, LifeModelAgent

if TYPE_CHECKING:
    from .account.bank import BankAccount
    from .people.payment_unit import PaymentUnit
    from .people.person import Person

#: ``ContributionPlan`` sources.
CONTRIBUTION_SOURCES = ("bank", "payroll")
#: 401(k) buckets a payroll ``ContributionPlan`` can set.
BUCKETS_401K = ("pretax", "roth", "after_tax")
#: ``ContributionPlan(amount_annual=MAX)``: the account's annual limit.
MAX = "max"

#: The U.S. pack's names this module answers (their legacy import path).
_US_POLICIES = frozenset({"RothConversionPolicy", "bracket_top", "conversion_room", "convert_to_roth"})


def __getattr__(name: str):
    """The U.S. Roth conversion names, from the U.S. pack (:mod:`life_model.countries.us.policies`)."""
    if name in _US_POLICIES:
        from .countries.us import policies

        warn_moved_name(__name__, name, "life_model.countries.us.policies")
        return getattr(policies, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _period(value, *, end: bool) -> "tuple[int, int] | None":
    """A plan window bound as ``(year, month)``: ``"YYYY-MM"``, ``(year, month)``, or a year (January for a
    start, December for an end); None passes through."""
    if value is None:
        return None
    if isinstance(value, tuple):
        year, month = int(value[0]), int(value[1])
    elif isinstance(value, int) and not isinstance(value, bool):
        year, month = value, 12 if end else 1
    else:
        from .model import parse_year_month

        text = str(value)
        if text.isdigit():
            year, month = int(text), 12 if end else 1
        else:
            year, month = parse_year_month(text)
    if not 1 <= month <= 12:
        raise ValueError(f"month must be 1-12, got {month}")
    return year, month


def _months(months: "int | list[int] | tuple[int, ...]") -> tuple[int, ...]:
    if isinstance(months, int):
        if not 1 <= months <= 12:
            raise ValueError("months must be 1-12 (the first n months) or a list of months")
        return tuple(range(1, months + 1))
    chosen = tuple(sorted({int(m) for m in months}))
    if not chosen or any(not 1 <= m <= 12 for m in chosen):
        raise ValueError(f"months must be months 1-12, got {months}")
    return chosen


class ContributionPlan:
    """A recurring contribution into ``account`` (see the module docstring)."""

    def __init__(
        self,
        account,
        *,
        amount_annual: "float | str | None" = None,
        pct_of_pay: float | None = None,
        source: str = "bank",
        months: "int | list[int]" = 12,
        bucket: str | None = None,
        start=None,
        end=None,
    ):
        """A recurring contribution.

        Args:
            account: The account receiving the money (a 401(k), IRA, HSA, brokerage, 529, fixed-income
                holding or bank account).
            amount_annual: A year's amount in the account's currency (dollars for a U.S. account), or ``"max"``
                (the account's annual limit; 401(k): the 402(g) limit). Give this or ``pct_of_pay``.
            pct_of_pay: Percent of gross pay (a 401(k)'s deferral percent; for other accounts, of each
                month's gross W-2 pay).
            source: ``"bank"`` (moved from the owner's bank after the month's bills) or ``"payroll"`` (a
                401(k) deferral, or a pre-tax HSA deferral through the owner's first W-2 job).
            months: Contribute in the first ``n`` months of each year (12: monthly), or in the listed months.
            bucket: For a 401(k): ``"pretax"`` (default), ``"roth"`` or ``"after_tax"``.
            start: First month the plan contributes: ``"YYYY-MM"``, ``(year, month)`` or a year (its January).
                None: from now.
            end: Last month the plan contributes (inclusive): ``"YYYY-MM"``, ``(year, month)`` or a year (its
                December). None: until changed or removed. A 401(k) plan with a window sets the deferral
                percent to 0 outside it.
        """
        if source not in CONTRIBUTION_SOURCES:
            raise ValueError(f"source must be one of {CONTRIBUTION_SOURCES}, got {source!r}")
        if (amount_annual is None) == (pct_of_pay is None):
            raise ValueError("give exactly one of amount_annual or pct_of_pay")
        if isinstance(amount_annual, str) and amount_annual != MAX:
            raise ValueError(f"amount_annual must be dollars or {MAX!r}")
        if isinstance(amount_annual, (int, float)) and amount_annual < 0:
            raise ValueError("amount_annual must be non-negative")
        if pct_of_pay is not None and not 0 <= pct_of_pay <= 100:
            raise ValueError("pct_of_pay must be 0-100")
        kind = getattr(account, "kind", None)
        payroll = getattr(kind, "payroll", None)
        elects = payroll is not None and payroll.elective
        if elects:
            if source != "payroll":
                raise ValueError(f"{kind.name} contributions come from payroll (source='payroll')")
            bucket = bucket or payroll.buckets[0]
            if bucket not in payroll.buckets:
                raise ValueError(f"bucket must be one of {payroll.buckets}")
            if account.job is None:
                raise ValueError(f"a standalone (old-employer) {kind.name} takes no contributions")
        elif bucket is not None:
            raise ValueError("bucket is for a plan that sets a payroll election (a 401(k) plan)")
        if source == "payroll" and payroll is None:
            raise ValueError(
                "payroll contributions go to an account whose kind takes them (a 401(k) or an HSA); use source='bank' "
                "for other accounts"
            )
        if amount_annual == MAX and not (elects or _contributes_within_room(account)):
            raise ValueError("amount_annual='max' needs an account with an annual limit")
        self.account = account
        self.amount_annual = amount_annual
        self.pct_of_pay = pct_of_pay
        self.source = source
        self.months = _months(months)
        self.bucket = bucket
        self.start = _period(start, end=False)
        self.end = _period(end, end=True)
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError(f"end {self.end} is before start {self.start}")
        #: Contributed by this plan so far this year (``(year, dollars)``).
        self._ytd: tuple[int, float] = (0, 0.0)
        self.person: Person | None = None

    def __repr__(self) -> str:
        amount = (
            f"pct_of_pay={self.pct_of_pay:g}"
            if self.pct_of_pay is not None
            else f"amount_annual={self.amount_annual!r}"
        )
        bucket = f", bucket={self.bucket!r}" if self.bucket else ""
        window = "".join(
            f", {name}='{value[0]:04d}-{value[1]:02d}'"
            for name, value in (("start", self.start), ("end", self.end))
            if value is not None
        )
        return f"ContributionPlan({type(self.account).__name__}, {amount}, source={self.source!r}{bucket}{window})"

    @property
    def has_window(self) -> bool:
        """Whether the plan has a start or an end month."""
        return self.start is not None or self.end is not None

    def active(self, year: int, month: int) -> bool:
        """Whether the plan contributes in ``(year, month)`` (inside its start/end window)."""
        if self.start is not None and (year, month) < self.start:
            return False
        return self.end is None or (year, month) <= self.end

    # --- changing it ---

    @property
    def elects(self) -> bool:
        """Whether the plan sets the account's payroll deferral election (its kind's ``PayrollContribution`` is
        elective: a 401(k)) rather than moving an amount."""
        payroll = getattr(getattr(self.account, "kind", None), "payroll", None)
        return payroll is not None and payroll.elective

    @property
    def is_401k(self) -> bool:
        """The U.S. spelling of :attr:`elects` (a 401(k) is the elective kind)."""
        return self.elects

    def set_rate(self, pct_of_pay: float) -> None:
        """Contribute ``pct_of_pay`` percent of pay from now on."""
        if not 0 <= pct_of_pay <= 100:
            raise ValueError("pct_of_pay must be 0-100")
        self.pct_of_pay, self.amount_annual = pct_of_pay, None
        self.apply_401k_election()

    def set_amount(self, amount_annual: "float | str") -> None:
        """Contribute ``amount_annual`` dollars a year (or ``"max"``) from now on."""
        if isinstance(amount_annual, str) and amount_annual != MAX:
            raise ValueError(f"amount_annual must be dollars or {MAX!r}")
        self.amount_annual, self.pct_of_pay = amount_annual, None
        self.apply_401k_election()

    def apply_401k_election(self) -> None:
        """Write an elective plan's percent onto the account (:attr:`elects`; ``"max"`` and an amount become the
        percent of this year's plan pay that reaches them, ``account.election_percent``)."""
        if not self.elects:
            return
        account = self.account
        if self.pct_of_pay is not None:
            pct = self.pct_of_pay
        else:
            pct = account.election_percent(self.bucket, self.amount_annual)
        account.set_election(self.bucket, pct)

    # --- amounts ---

    def contributed_ytd(self, year: int) -> float:
        return self._ytd[1] if self._ytd[0] == year else 0.0

    def _record(self, year: int, amount: float) -> None:
        self._ytd = (year, self.contributed_ytd(year) + amount)

    def annual_target(self, year: int | None = None) -> float:
        """This year's dollar target (``"max"``: the account's annual limit). With ``year``, a dollar amount
        is prorated to the plan's months inside its start/end window that year."""
        if self.amount_annual == MAX:
            # A method on most accounts; the U.S. 529 plan's is the figure it was given.
            limit = self.account.annual_contribution_limit
            return limit() if callable(limit) else limit
        amount = float(self.amount_annual or 0.0)
        if year is not None and self.has_window:
            amount *= sum(1 for m in self.months if self.active(year, m)) / len(self.months)
        return amount

    def _remaining_months(self, year: int, month: int) -> int:
        """Contribution months left this year, from ``month`` (inside the window)."""
        return sum(1 for m in self.months if m >= month and self.active(year, m))

    def month_amount(self, year: int, month: int, gross_pay: float) -> float:
        """What the plan wants to put in this month (before limits and cash). A dollar plan spreads what
        the year's target leaves over the plan's remaining months this year (inside its window)."""
        if month not in self.months or not self.active(year, month):
            return 0.0
        if self.pct_of_pay is not None:
            return gross_pay * self.pct_of_pay / 100
        remaining_months = self._remaining_months(year, month)
        return max(0.0, self.annual_target(year) - self.contributed_ytd(year)) / max(1, remaining_months)


def _contributes_within_room(account) -> bool:
    """Whether ``account`` takes a contribution through its own ``contribute``, charged to its kind's room: a country's
    registered kind, or a kind that takes cash contributions (``account.rules.takes_cash_contributions``: an IRA, an
    HSA, a 529)."""
    from .account.rules import KindedAccount, takes_cash_contributions

    if _is_registered(account):
        return True
    return isinstance(account, KindedAccount) and account.kind is not None and takes_cash_contributions(account.kind)


def _is_registered(account) -> bool:
    """A country's registered kind (``RegisteredAccount``): contributions go through its room."""
    from .account.registered import RegisteredAccount

    return isinstance(account, RegisteredAccount)


class SavingsPolicy:
    """Invest cash above ``cash_floor`` in ``sweep_to`` once a year, after the year's taxes are paid: at
    the year end into a taxable account; at the start of the next year into a tax-advantaged account or a
    529 (so the contribution is within that year's room and on that year's return)."""

    def __init__(
        self,
        *,
        cash_floor: float,
        sweep_to=None,
        source_bank: "BankAccount | None" = None,
        start_year: int | None = None,
        end_year: int | None = None,
    ):
        """A surplus sweep.

        Args:
            cash_floor: Dollars kept in the named bank, or across the owner's spendable banks.
            sweep_to: Where the surplus goes: a brokerage account, fixed-income holding or bank account
                (swept at the year end), or a tax-advantaged account or 529 (swept at the start of the
                following year, within its room). None keeps the cash (no sweep).
            source_bank: The owner's spendable bank account that alone funds the sweep, when supplied.
                Assigning the policy to a person checks that the person holds it as a non-reserve bank
                account.
            start_year: First transfer year, inclusive.
            end_year: Last transfer year, inclusive.
        """
        if cash_floor < 0:
            raise ValueError("cash_floor must be non-negative")
        if source_bank is not None and source_bank is sweep_to:
            raise ValueError("A savings sweep needs distinct source and destination accounts")
        if start_year is not None and end_year is not None and end_year < start_year:
            raise ValueError("A savings sweep cannot end before it starts")
        self.cash_floor = float(cash_floor)
        self.sweep_to = sweep_to
        self.source_bank = source_bank
        self.start_year = start_year
        self.end_year = end_year

    def __repr__(self) -> str:
        target = type(self.sweep_to).__name__ if self.sweep_to is not None else None
        return f"SavingsPolicy(cash_floor={self.cash_floor:g}, sweep_to={target})"


# ----------------------------------------------------------------------
# The engine
# ----------------------------------------------------------------------


class PolicyRunner(LifeModelAgent):
    """Carries out the people's standing policies (one per model, created when the first is attached).

    * ``on_year_start`` (5): re-derive 401(k) percents of dollar / ``"max"`` plans from the year's limits.
    * ``pre_step`` (-50): a windowed 401(k) plan's percent (0 outside its start/end months), before payroll.
    * ``post_step`` (5): bank-sourced contributions, after the month's bills.
    * ``on_year_end`` (-5): Roth conversions, before the year's taxes (0).
    * ``on_year_end`` (15, via :class:`SweepRunner`): the surplus sweep into a taxable account, after the
      taxes and escalators.
    * ``on_year_start`` (10, via :class:`SweepRunner`): the surplus sweep into a tax-advantaged account.
    """

    STEP_PRIORITY: ClassVar[dict[str, int]] = {
        "on_year_start": 5,
        "pre_step": -50,
        "post_step": 5,
        "on_year_end": -5,
    }

    def __init__(self, model):
        super().__init__(model)
        self.people: list[Person] = []
        self.sweeper = SweepRunner(model, self)

    @classmethod
    def for_model(cls, model) -> "PolicyRunner":
        runner = getattr(model, "_policy_runner", None)
        if runner is None or runner.model is not model:
            runner = cls(model)
            model._policy_runner = runner
        return runner

    def watch(self, person: "Person") -> None:
        if person not in self.people:
            self.people.append(person)

    def _living(self) -> "list[Person]":
        """The living people with a policy, by name: whoever was made, had a policy or is listed in the marriage first."""
        return sorted((p for p in self.people if not p.is_deceased), key=lambda p: (p.name, p.age))

    def on_year_start(self):
        for person in self._living():
            for plan in person.contribution_plans:
                if plan.elects and plan.pct_of_pay is None:
                    plan.apply_401k_election()

    def pre_step(self):
        """A 401(k) plan with a start/end window defers only inside it: before the month's paycheck, set the
        deferral percent (0 outside the window)."""
        year, month = self.model.year, self.model.month
        for person in self._living():
            for plan in person.contribution_plans:
                if not (plan.elects and plan.has_window):
                    continue
                if plan.active(year, month):
                    plan.apply_401k_election()
                else:
                    plan.account.set_election(plan.bucket, 0.0)

    def post_step(self):
        """The month's contributions from the bank: each person's in the order of their plans, and those of two spouses who
        are short of cash together."""
        living = self._living()
        seen: list[Person] = []
        paid: list[Person] = []
        for person in living:
            spouse = person.spouse
            if spouse in living and spouse not in seen and _cash_is_short((person, spouse)):
                _share_cash((person, spouse))
                paid += [person, spouse]
            seen.append(person)
            if person not in paid:
                for plan in _bank_plans(person):
                    _contribute_from_bank(person, plan)

    def on_year_end(self):
        """Each living person's standing conversion policy, carried out by the policy itself
        (``policy.on_year_end(person)``)."""
        for person in self._living():
            policy = person.roth_conversion_policy
            if policy is not None:
                policy.on_year_end(person)


class SweepRunner(LifeModelAgent):
    """The surplus sweep of :class:`SavingsPolicy`, after the year's taxes.

    A sweep into a taxable account (brokerage, fixed income, bank) runs at the year end (15, after the
    settlement and the escalators). A sweep into a tax-advantaged account or a 529 runs at the start of
    the next year instead (10, after the year's RMD is fixed and the plans refreshed): the year-end return
    is already settled and the contribution counters reset by then, so a year-end contribution would
    neither count against the year's room nor be deducted on any return. Made in the new year it is
    within that year's room and on that year's return.
    """

    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_start": 10, "on_year_end": 15}

    def __init__(self, model, runner: PolicyRunner):
        super().__init__(model)
        self.runner = runner

    @staticmethod
    def sweeps_at_year_start(account) -> bool:
        """Whether a sweep into ``account`` is made at the start of the year (a contribution with a
        yearly limit) rather than at the year end."""
        return _contributes_within_room(account)

    def _sweep(self, *, year_start: bool) -> None:
        for person in self.runner._living():
            policy = person.savings_policy
            if policy is None or policy.sweep_to is None:
                continue
            if self.sweeps_at_year_start(policy.sweep_to) == year_start:
                sweep(person, policy)

    def on_year_start(self):
        self._sweep(year_start=True)

    def on_year_end(self):
        self._sweep(year_start=False)


def _gross_pay_this_month(person: "Person") -> float:
    total = 0.0
    for job in person.jobs:
        booked = job._booked_this_month() if not job.self_employed else None
        if booked is not None:
            total += booked.gross
    return total


def available_cash_after_tax(person: "Person", *, refresh_ledger: bool = False) -> float:
    """Cash available for optional payments: the owner's spendable bank balance (their own and the joint
    accounts they hold with a spouse) less their share of the tax the unit still owes. That is the balance
    due on last year's return until April, plus the month's share of this year's tax not yet paid: the
    projected year's tax times the share of the year elapsed, less the withholding and estimated payments so
    far (:meth:`PaymentUnit.expected_unpaid_tax`).

    A pure read: asked between months it changes nothing that follows. ``refresh_ledger=True`` is the engine's
    own path (a contribution plan, a prepayment, a purchase paid in cash): the projection then leaves the members'
    income ledgers as its last tax computation recorded them (:meth:`TaxCoordinator.expected_unpaid_tax
    <life_model.tax_coordinator.TaxCoordinator.expected_unpaid_tax>`), as those callers always have."""
    from .people.payment_unit import PaymentUnit

    unit = PaymentUnit.for_member(person)
    if person.model.multi_currency:
        # In the payment currency, like the unit's bank balance and its holdback.
        cash = sum(
            unit._to_unit(a.balance, getattr(a, "currency", None))
            for a in person.usable_bank_accounts
            if not getattr(a, "reserve", False)
        )
    else:
        cash = person.usable_bank_balance
    reserve = unit_tax_holdback(unit, refresh_ledger=refresh_ledger)
    if reserve > 0:
        bank = unit.bank_account_balance
        share = cash / bank if bank > 0 else 1.0
        cash -= reserve * share
    return max(0.0, cash)


def unit_tax_holdback(unit: "PaymentUnit", *, refresh_ledger: bool = False) -> float:
    """Tax the unit still owes from its bank cash: last year's balance due on every system's return until it is
    paid (the U.S. return's ``taxes_owed`` on ``TaxDue:<id>``, plus each other system's ``TaxDue:<id>:<cc>`` balance
    in ``Person.tax_balances``, each converted from its label's currency to the payment currency) plus this year's
    tax accrued so far and not yet withheld or paid (:meth:`PaymentUnit.expected_unpaid_tax`). A pure read unless
    ``refresh_ledger`` (see :func:`available_cash_after_tax`)."""
    members = unit.living_members
    model = unit.members[0].model
    from .people.payment_unit import tax_balance, tax_due_label

    if model.multi_currency:
        # The two-part label's balance is kept in its label's currency, not the member's.
        owed = sum(
            unit._to_unit(tax_balance(m, tax_due_label(m)), model.ledger.currency_of(tax_due_label(m))) for m in members
        )
    else:
        owed = sum(tax_balance(m, tax_due_label(m)) for m in members)
    for member in members:
        for label, amount in getattr(member, "tax_balances", {}).items():
            if label.startswith("TaxDue:") and amount > 0:
                owed += unit._to_unit(amount, member.model.ledger.currency_of(label))
    return owed + unit.expected_unpaid_tax(refresh_ledger=refresh_ledger)


def _bank_plans(person: "Person") -> list[ContributionPlan]:
    return [plan for plan in person.contribution_plans if plan.source == "bank"]


def _wants(person: "Person") -> dict[ContributionPlan, float]:
    """What each of ``person``'s plans paid from the bank wants this month, in its account's currency."""
    year, month, pay = person.model.year, person.model.month, _gross_pay_this_month(person)
    return {plan: plan.month_amount(year, month, pay) for plan in _bank_plans(person)}


def _spendable_banks(person: "Person") -> "list[BankAccount]":
    return [bank for bank in person.usable_bank_accounts if not bank.reserve]


def _cash_is_short(two: "tuple[Person, Person]") -> bool:
    """Whether one of two spouses who both contribute this month would find too little cash for all their plans after the other's
    are paid (a bank account that a plan pays into left out: :func:`_share_cash`)."""
    from .people.payment_unit import PaymentUnit

    wants = [_wants(person) for person in two]
    if any(sum(want.values()) < 0.005 for want in wants):
        return False
    units = [PaymentUnit.for_member(person) for person in two]
    if units[0].currency != units[1].currency:
        return False
    totals = [
        sum(unit._to_unit(amount, getattr(plan.account, "currency", None)) for plan, amount in want.items())
        for unit, want in zip(units, wants, strict=True)
    ]
    targets = [plan.account for want in wants for plan in want]
    banks = [[b for b in _spendable_banks(person) if not any(b is t for t in targets)] for person in two]
    cash = [sum(unit._to_unit(b.balance, b.currency) for b in held) for unit, held in zip(units, banks, strict=True)]
    if any(total > held for total, held in zip(totals, cash, strict=True)):
        return True
    after_tax = [
        held
        * available_cash_after_tax(person)
        / sum(unit._to_unit(b.balance, b.currency) for b in _spendable_banks(person))
        for person, unit, held in zip(two, units, cash, strict=True)
    ]
    if any(total > left for total, left in zip(totals, after_tax, strict=True)):
        return True
    same_unit = two[1] in units[0].members
    for first, second in ((0, 1), (1, 0)):
        # What the first draws, in the order of their banks, of the accounts that the second can draw on too.
        rest, joint = totals[first], 0.0
        for bank in banks[first]:
            drawn = min(rest, units[first]._to_unit(bank.balance, bank.currency))
            rest -= drawn
            joint += drawn if bank in banks[second] else 0.0
        # The tax kept back is the unit's, of which the second keeps the share that their cash is of the unit's.
        bank_cash = units[second].bank_account_balance
        kept = bank_cash * (1 - after_tax[second] / cash[second])
        bank_cash -= totals[first] if same_unit else joint
        if bank_cash <= 0 or (cash[second] - joint) * (1 - kept / bank_cash) < totals[second]:
            return True
    return False


def _share_cash(two: "tuple[Person, Person]") -> None:
    """Pay the month's bank plans of two spouses who are short of cash, with the same result whichever is first.

    Each pays from their own banks first, and the two divide the joint accounts in proportion to what each still wants beyond
    their own money. When that comes to more than the cash left after the tax kept back (:func:`available_cash_after_tax`), both
    pay the same part of it. A person's money goes to their plans in order. What an account does not take, and the tax that a
    deductible contribution saves, is divided again. A bank account that a plan pays into is drawn on last."""
    wants = [_wants(person) for person in two]
    targets = [plan.account for want in wants for plan in want]
    for last in (False, True):
        banks = [[b for b in _spendable_banks(person) if any(b is t for t in targets) == last] for person in two]
        open_plans = [[plan for plan, amount in want.items() if amount >= 0.005] for want in wants]
        for _ in range(20):
            moved = 0.0
            for person, held, want, plans, cash in zip(
                two, banks, wants, open_plans, _cash_of_each(two, banks, wants, open_plans), strict=True
            ):
                other = banks[1] if held is banks[0] else banks[0]
                sources = ([b for b in held if b not in other], [b for b in held if b in other])
                for plan in list(plans):
                    paid = 0.0
                    for k, source in enumerate(sources):
                        taken, credited = _pay_plan(person, plan, want[plan], cash[k], source)
                        cash[k] -= taken
                        want[plan] -= credited
                        paid += taken
                    if want[plan] < 0.005 or (paid < 0.005 and sum(cash) >= 0.005):
                        plans.remove(plan)  # paid in full, or its account takes no more
                    moved += paid
            if moved < 0.005 or not any(open_plans):
                break


def _cash_of_each(two, banks, wants, open_plans) -> "list[list[float]]":
    """What each of two spouses may spend on ``open_plans``, in the payment currency: of the ``banks`` that only they can draw on,
    and of those both can."""
    from .people.payment_unit import PaymentUnit

    units = [PaymentUnit.for_member(person) for person in two]
    own, wanted, held = [], [], []
    joint = 0.0
    for i, (person, unit) in enumerate(zip(two, units, strict=True)):
        balances = [(unit._to_unit(b.balance, b.currency), b in banks[1 - i]) for b in banks[i]]
        joint = sum(balance for balance, both in balances if both)
        own.append(sum(balance for balance, both in balances if not both))
        wanted.append(
            sum(unit._to_unit(wants[i][plan], getattr(plan.account, "currency", None)) for plan in open_plans[i])
        )
        held.append(sum(unit._to_unit(b.balance, b.currency) for b in _spendable_banks(person)))
    if two[1] in units[0].members:
        both_use = [b for b in _spendable_banks(two[0]) if b in _spendable_banks(two[1])]
        cash = sum(held) - sum(units[0]._to_unit(b.balance, b.currency) for b in both_use)
        spendable = cash - max(0.0, unit_tax_holdback(units[0], refresh_ledger=True))
    else:  # two returns, each with tax of its own to keep back
        kept = [max(0.0, unit_tax_holdback(unit, refresh_ledger=True)) for unit in units]
        wanted = [max(0.0, min(want, have - tax)) for want, have, tax in zip(wanted, held, kept, strict=True)]
        spendable = sum(own) + joint - min(kept)
    missing = [max(0.0, want - have) for want, have in zip(wanted, own, strict=True)]
    share = min(1.0, joint / sum(missing)) if sum(missing) > 0 else 0.0
    spent = [min(want, have) + share * lacks for want, have, lacks in zip(wanted, own, missing, strict=True)]
    part = min(1.0, max(0.0, spendable) / sum(spent)) if sum(spent) > 0 else 0.0
    return [[min(have, part * x), max(0.0, part * x - have)] for x, have in zip(spent, own, strict=True)]


def _pay_plan(
    person: "Person", plan: ContributionPlan, wanted: float, cash: float, banks: "list[BankAccount]"
) -> tuple[float, float]:
    """Pay up to ``wanted`` (in the currency of the plan's account) into ``plan`` from ``banks``, with at most ``cash`` (in the
    payment currency). Returns what left the banks, in the payment currency, and what the account was credited."""
    from .people.payment_unit import PaymentUnit

    model = person.model
    if not banks or min(wanted, cash) < 0.005:
        return 0.0, 0.0
    if model.multi_currency:
        unit = PaymentUnit.for_member(person)
        before = sum(unit._to_unit(b.balance, b.currency) for b in banks)
        with model.ledger.caused_by("contribution plan"):
            credited = _contribute_converting(person, plan.account, wanted, cash=cash, banks=banks)
        taken = before - sum(unit._to_unit(b.balance, b.currency) for b in banks)
    else:
        taken = credited = move_from_bank(
            person, plan.account, min(wanted, cash), cause="contribution plan", banks=banks
        )
    plan._record(model.year, credited)
    return taken, credited


def _contribute_from_bank(person: "Person", plan: ContributionPlan) -> float:
    model = person.model
    wanted = plan.month_amount(model.year, model.month, _gross_pay_this_month(person))
    if model.multi_currency:
        with model.ledger.caused_by("contribution plan"):
            credited = _contribute_converting(person, plan.account, wanted)
        plan._record(model.year, credited)
        return credited
    amount = min(wanted, available_cash_after_tax(person, refresh_ledger=True))
    if amount < 0.005:
        return 0.0
    moved = move_from_bank(person, plan.account, amount, cause="contribution plan")
    plan._record(model.year, moved)
    return moved


def _contribute_converting(
    person: "Person",
    account,
    wanted: float,
    *,
    cash: float | None = None,
    cause: str = "contribution plan",
    banks: "list[BankAccount] | None" = None,
) -> float:
    """A contribution in a multi-currency model: ``wanted`` is in ``account``'s currency. Each of the
    person's non-reserve banks pays what converts into the rest of it (grossed up for the spread), within ``cash`` (in
    the payment currency; None: what a plan can spend, the cash left after tax of :func:`available_cash_after_tax`).
    ``banks`` are those to pay from, in order (None: all). Returns the amount credited, in ``account``'s currency."""
    from .account.cash_reserve import CashReserve
    from .people.payment_unit import PaymentUnit

    if isinstance(account, CashReserve):
        raise TypeError("Cash reserves are funded at creation")
    model = person.model
    ledger = model.ledger
    unit = PaymentUnit.for_member(person)
    if cash is None:
        cash = available_cash_after_tax(person, refresh_ledger=True)
    credited = 0.0
    for bank in person.usable_bank_accounts if banks is None else banks:
        if bank.reserve or bank is account or bank.balance <= 0:
            continue
        if wanted - credited < 0.005 or cash < 0.005:
            break
        currency = getattr(bank, "currency", None) or unit.currency
        want = min(
            ledger.source_amount_for(wanted - credited, bank, account),
            bank.balance,
            model.fx.convert(cash, unit.currency, currency),
        )
        if want <= 0.005:
            continue
        taken, arrived = _pay_into(person, bank, account, want, cause=cause)
        if taken <= 0:
            break
        credited += arrived
        cash -= unit._to_unit(taken, currency)
    return credited


def contribute_once(person: "Person", account, amount: float, *, cause: str) -> float:
    """A single contribution of ``amount``, in ``account``'s currency, from ``person``'s non-reserve banks, each of which
    converts what it pays from its own (:func:`move_from_bank` otherwise). Returns the amount credited."""
    if not person.model.multi_currency:
        return move_from_bank(person, account, amount, cause=cause)
    with person.model.ledger.caused_by(cause):
        return _contribute_converting(person, account, amount, cash=math.inf, cause=cause)


def move_from_bank(
    person: "Person",
    account,
    amount: float,
    *,
    cause: str,
    source_bank: "BankAccount | None" = None,
    banks: "list[BankAccount] | None" = None,
) -> float:
    """Move up to ``amount`` from ``person``'s non-reserve banks into ``account``, posting it: a
    contribution to a tax-advantaged account or 529 (within its room, with its tax treatment), a deposit
    to a brokerage (a new lot), a purchase of a fixed-income holding, or a transfer to a bank account.
    Supply a source bank to restrict funding to that account, or ``banks`` to pay from those, in order. Returns the
    amount moved."""
    if banks is None:
        banks = [b for b in person.usable_bank_accounts if source_bank is None or b is source_bank]
    with person.model.ledger.caused_by(cause):
        return _move_from_bank(person, account, amount, cause=cause, banks=banks)


def _move_from_bank(person: "Person", account, amount: float, *, cause: str, banks: "list[BankAccount]") -> float:
    from .account.cash_reserve import CashReserve

    if isinstance(account, CashReserve):
        raise TypeError("Cash reserves are funded at creation")
    moved = 0.0
    for bank in [b for b in banks if not b.reserve and b is not account and b.balance > 0]:
        want = min(amount - moved, bank.balance)
        if want <= 0.005:
            break
        taken, _ = _pay_into(person, bank, account, want, cause=cause)
        if taken <= 0:
            break
        moved += taken
    return moved


def _pay_into(person: "Person", bank: "BankAccount", account, want: float, *, cause: str) -> "tuple[float, float]":
    """Move ``want`` (in ``bank``'s currency) from ``bank`` into ``account`` and post it: a contribution within the
    account's room, or a deposit or purchase. Returns ``(taken from the bank, credited in the account's currency)``;
    ``(0.0, 0.0)`` when the account takes nothing."""
    from .account.brokerage import BrokerageAccount
    from .account.fixed_income import FixedIncomeHolding

    ledger = person.model.ledger
    if _contributes_within_room(account):
        accepted = account.contribute(want, from_account=bank)
        if accepted <= 0:
            return 0.0, 0.0
        bank.withdraw(accepted)
        return accepted, ledger.received_for(accepted, bank, account)
    bank.withdraw(want)
    kind = FlowKind.CONTRIBUTION if isinstance(account, BrokerageAccount) else FlowKind.TRANSFER
    # What reaches the account, in its currency (the amount itself unless the currencies differ).
    credited = ledger.post_transfer(want, bank, account, kind, cause=cause, agent=person)
    if isinstance(account, FixedIncomeHolding):
        account.buy(credited)
    else:
        account.deposit(credited)
    return want, credited


def sweep(person: "Person", policy: SavingsPolicy) -> float:
    """Move ``person``'s cash above ``policy.cash_floor`` to ``policy.sweep_to``. Returns the amount moved."""
    year = person.model.year
    if (policy.start_year is not None and year < policy.start_year) or (
        policy.end_year is not None and year > policy.end_year
    ):
        return 0.0
    bank = policy.source_bank
    if bank is not None and (bank.person is not person or bank.reserve):
        raise ValueError("A savings sweep's source must be a spendable bank owned by the person")
    if bank is None and person.model.multi_currency:
        return _sweep_converting(person, policy)
    cash = person.usable_bank_balance if bank is None else bank.balance
    surplus = cash - policy.cash_floor
    if surplus < 1.0:
        return 0.0
    moved = move_from_bank(person, policy.sweep_to, surplus, cause="savings sweep", source_bank=bank)
    if moved > 0:
        person.model.event_log.add(Event(f"{person.name} swept {person.model.format_money(moved)} of surplus cash"))
    return moved


def _sweep_converting(person: "Person", policy: SavingsPolicy) -> float:
    """:func:`sweep` from the person's banks in a multi-currency model: ``policy.cash_floor`` is in the person's currency, and
    so is the cash it is compared with. Returns the amount credited, in the currency of ``policy.sweep_to``."""
    from .people.payment_unit import PaymentUnit

    model, own = person.model, person.currency
    cash = sum(
        model.fx.convert(bank.balance, bank.currency, own) for bank in person.usable_bank_accounts if not bank.reserve
    )
    surplus = cash - policy.cash_floor
    if surplus < 1.0:
        return 0.0
    surplus = model.fx.convert(surplus, own, PaymentUnit.for_member(person).currency)
    with model.ledger.caused_by("savings sweep"):
        moved = _contribute_converting(person, policy.sweep_to, math.inf, cash=surplus, cause="savings sweep")
    if moved > 0:
        money = model.format_money(person.in_reporting(moved, policy.sweep_to.currency))
        model.event_log.add(Event(f"{person.name} swept {money} of surplus cash"))
    return moved
