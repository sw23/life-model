# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import math
import warnings
from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING, ClassVar

from ....account.basis import Bucket, opening_basis
from ....account.required import YearlyMinimum
from ....jurisdiction import Jurisdiction
from ....ledger import FlowKind
from ....model import Event
from ....parts import PartAttribute
from ....tax.income import IncomeType
from ....work.employer_match import EmployerMatch
from ..accounts import US_401K
from ..income_rules import UNTAXED_PLAN_DISTRIBUTIONS
from ..person_rules import (
    elective_deferrals_ytd,
    withdraw_from_after_tax_401ks,
    withdraw_from_pretax_401ks,
    withdraw_from_roth_401ks,
)
from .base import RetirementAccount, distributed_so_far

if TYPE_CHECKING:
    from ....people.person import Person
    from ....work.job import Job


class Job401kAccount(RetirementAccount):
    """A 401k whose balance is derived from separate pre-tax and Roth sub-balances.

    Timing:

    * ``on_year_start``: the year's required minimum distribution is set from the balance at the
      start of the year (the prior December 31 balance, as the IRS rule works) and the owner's age
      at the end of the year.
    * ``pre_step`` (priority -10), monthly: a twelfth of the year's RMD is distributed, at most what it still lacks
      after the year's other pre-tax withdrawals.
    * The job deposits each paycheck's contributions in its own ``pre_step`` (and trues them up at
      step priority -30 after a mid-month change).
    * ``step`` (priority -10, before the month's bills): the month's growth.
    """

    STATS_OWNED = frozenset({"stat_401k_balance", "stat_required_min_distrib"})

    kind = US_401K
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -10, "step": -10}

    #: The year's required minimum distribution.
    rmd_for_year = PartAttribute("minimum", "amount")

    #: Each kind of money's balance, and the share of it that is earnings.
    pretax_balance = PartAttribute("pretax", "balance")
    roth_balance = PartAttribute("roth", "balance")
    after_tax_balance = PartAttribute("after_tax", "balance")
    roth_earnings_fraction = PartAttribute("roth", "earnings_share")
    after_tax_earnings_fraction = PartAttribute("after_tax", "earnings_share")

    #: The terms of the employer's match, and what has not vested.
    match_tiers = PartAttribute("match", "tiers")
    match_true_up = PartAttribute("match", "true_up")
    match_vesting_years = PartAttribute("match", "vesting_years")
    company_match_percent = PartAttribute("match", "legacy_percent")
    unvested_match = PartAttribute("match", "unvested")

    def __init__(
        self,
        job: "Job | None" = None,
        *,
        owner: "Person | None" = None,
        pretax_balance: float = 0,
        roth_balance: float = 0,
        after_tax_balance: float = 0,
        pretax_contrib_pct: float = 0,
        roth_contrib_pct: float = 0,
        after_tax_contrib_pct: float = 0,
        growth_pct: float | None = None,
        company_match_percent: float = 0,
        match_tiers: "Sequence[tuple[float, float]] | None" = None,
        bonus_is_plan_pay: bool = False,
        match_vesting_years: int = 0,
        match_true_up: bool = True,
        roth_basis: float | None = None,
        after_tax_basis: float | None = None,
        in_plan_roth_conversion: bool = False,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """401k Account

        Args:
            job (Job, optional): Job offering the plan. None for a standalone plan (an old employer's
                401(k)): pass ``owner``; it grows, pays RMDs and is drawn by the waterfall
                but receives no contributions.
            owner (Person, optional): The participant, for a standalone plan (defaults to ``job.owner``).
            pretax_balance (float, optional): Initial pre-tax balance of account. Defaults to 0.
            roth_balance (float, optional): Initial roth balance of account. Defaults to 0.
            after_tax_balance (float, optional): After-tax (non-Roth) bucket: contributions plus their
                earnings, which are pre-tax money. Defaults to 0.
            pretax_contrib_pct (float, optional): Pre-tax deferral, percent of plan pay. Defaults to 0.
            roth_contrib_pct (float, optional): Roth deferral, percent of plan pay. Defaults to 0.
            after_tax_contrib_pct (float, optional): After-tax (non-Roth) contributions, percent of plan
                pay: out of take-home pay, outside the 402(g) limit but inside 415(c), where the deferrals and
                the match come first. Defaults to 0.
            growth_pct (float, optional): Annual growth rate (percent). Defaults to None, which defers to the economy's equity return.
            company_match_percent (float, optional): **Deprecated.** The legacy formula: a match of
                this percent *of the employee's deferral*, capped at this percent of salary (so
                ``6`` with a 6% deferral on $100k is $360). Warns with the equivalent
                ``match_tiers``. Defaults to 0. Mutually exclusive with ``match_tiers``.
            match_tiers (sequence of (match_percent, pay_percent), optional): The employer formula as
                plan documents state it, tier by tier over the employee's deferral rate:
                ``[(100, 3), (50, 2)]`` is "100% of the first 3% of pay deferred plus 50% of the
                next 2%" (4% of pay at a 5% or higher deferral).
            bonus_is_plan_pay (bool, optional): Whether the plan's definition of compensation ("plan
                pay") includes the bonus. A plan document defines compensation once and uses it for both
                the deferral election and the match formula, so when True the deferral percentages *and*
                the match tiers apply to salary + bonus (the deferral is withheld from the bonus check
                too); when False (default) both apply to base salary only.
            match_vesting_years (int, optional): Cliff vesting for employer money: the match vests
                after this many years of service at the job, and unvested match is forfeited when the
                job ends before then. 0 (default) means immediately vested.
            match_true_up (bool, optional): The match is paid per paycheck on that paycheck's
                deferral; with a true-up (default True) the December paycheck tops it up to the plan
                formula on the year's totals, so front-loading deferrals (reaching the 402(g) limit
                before December) loses no match. False models a plan without a true-up.
            roth_basis (float, optional): Roth contributions in ``roth_balance``. A Roth 401(k)
                distribution before 59.5 is taxed and penalized on its earnings share, pro rata (IRC §72).
                None (default) treats the whole Roth balance as basis (no earnings tracked).
            after_tax_basis (float, optional): After-tax contributions in ``after_tax_balance`` (defaults to
                the whole bucket).
            in_plan_roth_conversion (bool, optional): Convert each after-tax contribution to Roth as it is
                made (the "mega backdoor" in-plan conversion): it lands in the Roth bucket as basis.

        Every argument after ``job`` is keyword-only.
        """
        if job is None and owner is None:
            raise ValueError("Job401kAccount needs a job, or an owner for a standalone plan")
        if job is not None and owner is not None and owner is not job.owner:
            raise ValueError("owner must be the job's owner")
        participant = owner if owner is not None else job.owner
        # Balance is derived from the buckets; growth via growth_pct (monthly).
        super().__init__(
            participant,
            growth_rate=growth_pct,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.job: Job | None = job
        #: The pre-tax money: all of it is taxed when it comes out.
        self.pretax = Bucket(pretax_balance, 0.0)
        #: The Roth money (without a ``roth_basis`` its basis is not tracked, and none of it counts as earnings).
        self.roth = Bucket(
            roth_balance, None if roth_basis is None else opening_basis(roth_balance, roth_basis, "roth_basis")
        )
        #: The after-tax (non-Roth) money: its earnings are pre-tax money.
        self.after_tax = Bucket(after_tax_balance, opening_basis(after_tax_balance, after_tax_basis, "after_tax_basis"))
        self.model.ledger.post_opening(self, pretax_balance + roth_balance + after_tax_balance)
        self.pretax_contrib_percent = pretax_contrib_pct
        self.roth_contrib_percent = roth_contrib_pct
        self.after_tax_contrib_percent = after_tax_contrib_pct
        self.in_plan_roth_conversion = in_plan_roth_conversion
        if company_match_percent and match_tiers is not None:
            raise ValueError("Pass either match_tiers or the deprecated company_match_percent, not both")
        if company_match_percent:
            warnings.warn(
                f"company_match_percent={company_match_percent:g} is deprecated. It means a "
                f"{company_match_percent:g}% match on every deferred dollar, capped at "
                f"{company_match_percent:g}% of salary: match_tiers=[({company_match_percent:g}, 100)] "
                "with that cap. A plan that matches dollar-for-dollar up to "
                f"{company_match_percent:g}% of pay is match_tiers=[(100, {company_match_percent:g})].",
                DeprecationWarning,
                stacklevel=2,
            )
        self.bonus_is_plan_pay = bonus_is_plan_pay
        #: What the employer adds, and the part of it (in the pre-tax money) that has not vested.
        self.match = EmployerMatch(
            match_tiers,
            legacy_percent=company_match_percent,
            true_up=match_true_up,
            vesting_years=match_vesting_years,
        )

        self.stat_required_min_distrib = 0
        self.stat_401k_balance = 0
        #: The year's required minimum distribution (of the pre-tax money); the year's other pre-tax withdrawals count
        #: toward it.
        self.minimum = YearlyMinimum(self)
        #: What the year's distributions of after-tax and Roth money had free of tax, by year (Form 1099-R, box 1 less
        #: box 2a).
        self.untaxed_distributions: dict[int, float] = {}

        if job is not None:
            job.retirement_account = self
        self.model.registries.job_401k_accounts.register(participant, self)

    def year_so_far(self) -> dict:
        """The year's required minimum."""
        return self.minimum.so_far()

    def resume_year(self, figures) -> None:
        self.minimum.resume(**figures)

    def minimum_base(self) -> float:
        """The pre-tax money: Roth money has no required minimum."""
        return self.pretax_balance

    def withdrawn_so_far(self) -> float:
        return distributed_so_far(self)

    def contributed_so_far(self) -> float:
        """The pre-tax deferrals and the employer's money of the year."""
        items = {} if self.job is None else self.job.year_to_date.items
        return items.get("pretax", 0.0) + items.get("match", 0.0)

    @property
    def roth_basis(self) -> float | None:
        """Roth contributions still in the Roth money, or None when they are not tracked."""
        return self.roth.basis.amount

    @property
    def after_tax_basis(self) -> float:
        """After-tax contributions still in the after-tax money."""
        return self.after_tax.basis.amount or 0.0

    @property
    def is_standalone(self) -> bool:
        """Whether this is a plan without a job (an old employer's 401(k))."""
        return self.job is None

    def pretax_contrib(self, salary: float):
        return salary * (self.pretax_contrib_percent / 100)

    def roth_contrib(self, salary: float):
        return salary * (self.roth_contrib_percent / 100)

    @property
    def match_on_bonus(self) -> bool:
        """Deprecated name of :attr:`bonus_is_plan_pay` (it also controls the deferral on the bonus)."""
        return self.bonus_is_plan_pay

    @match_on_bonus.setter
    def match_on_bonus(self, value: bool) -> None:
        self.bonus_is_plan_pay = value

    def plan_compensation(self, salary: float, bonus: float) -> float:
        """Plan pay, which the deferral percentages and the match apply to (``bonus_is_plan_pay`` adds the
        bonus)."""
        return salary + bonus if self.bonus_is_plan_pay else salary

    def employer_plan(self, job: "Job"):
        """The plan through which ``job`` contributes to this 401(k): a W-2 job's :class:`US401kPlan
        <life_model.countries.us.employer_plans.US401kPlan>`, or a self-employed job's solo 401(k)
        (:class:`USSelfEmployedPlan <life_model.countries.us.employer_plans.USSelfEmployedPlan>`)."""
        from ..employer_plans import US401kPlan, USSelfEmployedPlan

        if job.self_employed:
            return USSelfEmployedPlan(self, job)
        return US401kPlan(self)

    def set_election(self, bucket: str, percent: float) -> None:
        """Defer ``percent`` of plan pay into ``bucket`` (``"pretax"``, ``"roth"`` or ``"after_tax"``) from each
        paycheck (a planned payroll contribution's election)."""
        setattr(self, f"{bucket}_contrib_percent", percent)

    def election_percent(self, bucket: str, amount_annual: "float | str | None") -> float:
        """The percent of plan pay that reaches ``amount_annual`` dollars in ``bucket``, rounded up to a hundredth of a
        percent and at most 100; 0 without plan pay. The job's 402(g) room check stops the deferral at the limit.

        A dollar amount is a percent of the year's plan pay. ``"max"`` is the year's room left before this month's
        paycheck (the 402(g) limit with the owner's catch-up less the elective deferrals already made this year, or for
        the after-tax bucket what the 415(c) limit leaves after this plan's annual additions so far and the deferrals and
        match expected in the rest of the year) over the plan pay of the job's
        paychecks left this year, this month's included (:meth:`~life_model.work.job.Job.pay_months_left`): set in
        January it is the limit over the year's pay, set later it still reaches the limit by December when pay allows,
        as a ``max`` IRA or HSA plan spreads its remaining room over the remaining months."""
        job = self.job
        if job is None:
            return 0.0
        if amount_annual != "max":
            pay = self.plan_compensation(job.salary.base, job.salary.bonus)
            target = float(amount_annual or 0.0)
            return min(100.0, math.ceil(target / pay * 10000) / 100) if pay > 0 else 0.0
        owner = self.person
        year_config = owner.model.year_config
        # This month's paycheck is re-booked at the new election when it was already booked (a true-up), so what it
        # deferred is room again.
        booked = job._booked_this_month()
        if bucket == "after_tax":
            from ....work.job import Payroll
            from ..employer_plans import US401kPlan

            room = US401kPlan(self).after_tax_room(job, booked or Payroll())
        else:
            deferred = elective_deferrals_ytd(owner) - (booked.pretax + booked.roth if booked is not None else 0.0)
            room = year_config.get_job_401k_contrib_limit(owner.age_in(owner.model.year)) - deferred
        months = job.pay_months_left()
        bonus = job.salary.bonus if job.salary.bonus_month in months else 0.0
        pay = self.plan_compensation(job.salary.base * (len(months) / 12), bonus)
        return min(100.0, math.ceil(max(0.0, room) / pay * 10000) / 100) if pay > 0 else 0.0

    @property
    def years_of_service(self) -> float:
        """The participant's years at the job that offers the plan (0 for a plan without a job)."""
        return self.job.years_of_service if self.job is not None else 0

    def receive_match(self, amount: float) -> None:
        """Deposit employer match (pre-tax money)."""
        self.pretax.add(amount, basis=False)
        if self.job is not None:
            self.match.paid(amount, self.years_of_service)

    def forfeit_unvested_match(self) -> float:
        """Forfeit unvested employer money when the job ends. Returns the amount forfeited."""
        forfeited, _taxed = self.pretax.take(self.match.forfeit())
        if forfeited > 0:
            self.model.ledger.post(
                forfeited,
                FlowKind.FORFEIT,
                from_account=self,
                sink=self.job.company if self.job is not None else "employer",
                cause="unvested 401k match forfeited",
                agent=self.person,
            )
            self.model.event_log.add(
                Event(
                    f"{self.person.name} forfeited {self.model.format_money(forfeited)} of unvested 401k match "
                    "on leaving"
                )
            )
        return forfeited

    @property
    def average_growth(self) -> float:
        """Annual growth rate (percent); an alias of ``growth_rate`` kept for backward compatibility."""
        return self.growth_rate

    @average_growth.setter
    def average_growth(self, value: float) -> None:
        self.growth_rate = value

    @property
    def balance(self):
        return self.pretax_balance + self.roth_balance + self.after_tax_balance

    def class_balances(self, year: int | None = None) -> dict[str, float]:
        """The balance by waterfall class, for the model frame's neutral columns: the pre-tax and after-tax buckets in
        the account's classes (``tax_deferred`` for a U.S. 401(k)), the Roth bucket ``tax_free_earnings`` (its U.S.
        treatment, whatever other systems tax the owner)."""
        from ....account.classes import account_classes

        classes = account_classes(self, year)
        if not classes:
            return {}
        deferred = classes[0] if len(classes) == 1 else "tax_deferred"
        parts = {deferred: self.pretax_balance + self.after_tax_balance}
        parts["tax_free_earnings"] = parts.get("tax_free_earnings", 0.0) + self.roth_balance
        return parts

    @balance.setter
    def balance(self, value):
        # Balance is derived from the buckets: a direct write raises rather than being silently discarded.
        raise AttributeError(
            "Job401kAccount.balance is derived from pretax_balance + roth_balance + after_tax_balance; "
            "set those directly instead of assigning balance."
        )

    def deposit(self, amount: float) -> bool:
        """Deposit amount into account. Returns success status"""
        if amount < 0:
            raise ValueError("Deposit amount cannot be negative")
        # For 401k, deposits go to pretax by default
        self.pretax_balance += amount
        return True

    def withdraw(self, amount: float) -> float:
        """Withdraw amount from account. Returns actual amount withdrawn"""
        if amount <= 0:
            return 0.0
        # Withdraw from pretax first, then roth
        total_withdrawn = 0.0

        if self.pretax_balance > 0:
            taken = self.distribute_pretax(amount)
            total_withdrawn += taken
            amount -= taken

        if amount > 0 and self.after_tax_balance > 0:
            taken, _taxed = self.after_tax.take(amount)
            total_withdrawn += taken
            amount -= taken

        if amount > 0 and self.roth_balance > 0:
            taken, _taxed = self.roth.take(amount)
            total_withdrawn += taken

        return total_withdrawn

    def _repr_html_(self):
        company = self.job.company if self.job is not None else "a former employer"
        return f"401k at {company} balance: ${self.balance:,}"

    def apply_growth(self):
        """Grow the pre-tax and roth sub-balances by the month's rate.

        Uses the same monthly growth as every other ``Investment`` so accounts with the same rate
        grow identically.
        """
        rate = self.monthly_growth_rate / 100
        growth = self.pretax.grow(rate) + self.roth.grow(rate) + self.after_tax.grow(rate)
        self.match.grow(rate)
        self.match.limit_to(self.pretax_balance)
        self.stat_growth_history.append(growth)
        self._post_growth(growth)
        self._drift_allocation()
        return growth

    def on_year_start(self):
        # The year's RMD from the balance at the start of the year (the prior year-end balance).
        self.minimum.start_year(self.pretax_balance)

    def pre_step(self):
        # A twelfth of the year's RMD, before Social Security computes provisional income.
        self.minimum.pay_month()

    def collect_stats(self):
        super().collect_stats()
        self.stat_401k_balance = self.balance

    def on_year_end(self):
        super().on_year_end()
        self.minimum.close_year()

    def pay_required_withdrawal(self, amount: float) -> float:
        """Distribute up to ``amount`` of the pre-tax money as the year's required minimum (ordinary income, not FICA
        wages). The still-working exception is not modelled."""
        paid = self.deduct_pretax(amount)
        self.person.deposit_into_bank_account(
            paid,
            kind=FlowKind.RMD,
            from_account=self,
            cause=f"{self.model.year} required minimum distribution",
        )
        self.person.income.add(IncomeType.PRETAX_DISTRIBUTION, paid, source="rmd", origin=self)
        return paid

    def distribute_pretax(self, amount: float) -> float:
        """Take up to ``amount`` of the pre-tax money out of the plan. It counts toward the year's required minimum, as
        everything the plan distributes in the year does (Treas. Reg. §1.401(a)(9)-5). Returns the amount withdrawn (the
        caller books its tax, and moves and posts the cash)."""
        taken = self.deduct_pretax(amount)
        self.minimum.count(taken)
        return taken

    def deduct_pretax(self, amount: float):
        """Deduct from pre-tax balance (a primitive: money that is converted, or paid as the year's required minimum,
        does not count as another withdrawal; see :meth:`distribute_pretax`).

        Args:
            amount (float): Amount to deduct.

        Returns:
            float: Amount deducted. Will not be less than the account balance.
        """
        amount_deducted, _taxed = self.pretax.take(amount)
        self.match.limit_to(self.pretax_balance)
        return amount_deducted

    def deduct_roth(self, amount: float) -> float:
        """Deduct from roth balance (a primitive: no tax). Tracked Roth basis is reduced pro rata.

        Args:
            amount (float): Amount to deduct.

        Returns:
            float: Amount deducted. Will not be less than the account balance.
        """
        taken, _earnings = self.roth.take(amount)
        return taken

    def distribute_roth(self, amount: float) -> float:
        """A Roth 401(k) distribution of up to ``amount``. Before 59.5 it is non-qualified: the earnings
        share (pro rata, IRC §72(e)(8)) is ordinary income plus the 10% additional tax. Qualified (59.5+;
        the five-year rule is not modeled) and untracked-basis distributions are tax-free. Returns the
        amount withdrawn (the caller moves and posts the cash)."""
        qualified = self.is_useable
        taken, earnings = self.roth.take(amount)
        taxable = 0.0 if qualified else earnings
        self._note_untaxed(taken - taxable)
        if taxable > 0:
            self.person.income.add(IncomeType.PRETAX_DISTRIBUTION, taxable, source="roth_401k_earnings", origin=self)
            self.person.income.add_penalty(
                self.treatment().penalty(taxable, self.person, self.model.year), source="roth_401k_earnings"
            )
        return taken

    def _note_untaxed(self, amount: float) -> None:
        """Note ``amount`` of a distribution as free of tax: on the owner's income, and in :attr:`untaxed_distributions`."""
        self.person.income.add_memo(UNTAXED_PLAN_DISTRIBUTIONS, amount)
        year = self.model.year
        self.untaxed_distributions[year] = self.untaxed_distributions.get(year, 0.0) + amount

    def receive_roth(self, amount: float, *, basis: bool = True) -> None:
        """Credit ``amount`` to the Roth bucket (a Roth deferral or conversion: basis when ``basis``)."""
        self.roth.add(amount, basis=basis)

    def distribute_after_tax(self, amount: float) -> float:
        """Distribute up to ``amount`` from the after-tax bucket: the contributions come back tax-free and
        the earnings share (pro rata) is ordinary income, plus the 10% additional tax before 59.5. Returns
        the amount withdrawn (the caller moves and posts the cash)."""
        taken, taxable = self.after_tax.take(amount)
        self._note_untaxed(taken - taxable)
        if taxable > 0:
            self.person.income.add(IncomeType.PRETAX_DISTRIBUTION, taxable, source="401k", origin=self)
            self.person.income.add_penalty(self.treatment().penalty(taxable, self.person, self.model.year))
        return taken

    def receive_after_tax(self, amount: float) -> None:
        """Credit an after-tax (non-Roth) contribution: to the Roth bucket as basis when converted in plan
        (no earnings yet, so the conversion is tax-free), else to the after-tax bucket."""
        if self.in_plan_roth_conversion:
            self.receive_roth(amount)
        else:
            self.after_tax.add(amount)

    def after_tax_contrib(self, salary: float) -> float:
        return salary * (self.after_tax_contrib_percent / 100)

    def convert_pretax_to_roth(self, amount: float) -> float:
        """In-plan Roth rollover of up to ``amount`` of pre-tax money (IRC §402A(c)(4)): ordinary income
        this year (no 10% additional tax), credited to the Roth bucket as basis. Returns the amount
        converted; posts nothing (the caller records the year's conversion)."""
        taken = self.deduct_pretax(amount)
        if taken > 0:
            self.person.income.add(IncomeType.PRETAX_DISTRIBUTION, taken, source="roth_conversion", origin=self)
            self.receive_roth(taken)
        return taken

    @classmethod
    def waterfall_draws(cls, person: "Person", accounts: list, treatment_class: str) -> list:
        """The household waterfall's steps in ``treatment_class`` for ``person``'s 401(k)s (``accounts``): in
        ``tax_deferred`` the pre-tax buckets, then the after-tax buckets; in ``tax_free_earnings`` (and ``tax_free``)
        the Roth buckets."""
        from ....account.classes import ClassDraw, DrawSource, draw_rank, kind_penalty_rate

        rank = draw_rank(cls.kind)
        if treatment_class == "tax_deferred":
            year = person.model.year

            def pretax() -> list:
                penalty = kind_penalty_rate(cls.kind, person, year)
                return [DrawSource(sum(a.pretax_balance for a in accounts), 1.0, penalty)]

            def after_tax() -> list:
                penalty = kind_penalty_rate(cls.kind, person, year)
                balance = sum(a.after_tax_balance for a in accounts)
                earnings = sum(a.after_tax_balance * a.after_tax_earnings_fraction for a in accounts)
                return [DrawSource(balance, earnings / balance if balance > 0 else 0.0, penalty)]

            return [
                ClassDraw(
                    (rank, 0),
                    partial(withdraw_from_pretax_401ks, person),
                    lambda: accounts,
                    lambda: [source.balance for source in pretax()],
                    pretax,
                    lambda: [(a.pretax_balance + a.after_tax_balance, a.currency) for a in accounts],
                ),
                ClassDraw(
                    (rank, 1),
                    partial(withdraw_from_after_tax_401ks, person),
                    lambda: accounts,
                    lambda: [source.balance for source in after_tax()],
                    after_tax,
                ),
            ]
        if treatment_class in ("tax_free_earnings", "tax_free"):
            return [
                ClassDraw(
                    (rank, 0),
                    partial(withdraw_from_roth_401ks, person),
                    lambda: accounts,
                    lambda: [sum(a.roth_balance for a in accounts)],
                    held=lambda: [(a.roth_balance, a.currency) for a in accounts],
                )
            ]
        return []
