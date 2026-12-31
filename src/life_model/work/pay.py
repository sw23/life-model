# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How a job pays: an employer's wages, or the profit of a business of one's own.

A :class:`~life_model.work.job.Job` runs the same month whatever the work is: it figures the month's pay, has its pay
parts and tax systems take theirs, pays the rest into the bank and trues the month up when something changes later in it.
What differs is its **pay arrangement**, an object the job holds (``job.pay``) and asks:

* :meth:`PayArrangement.this_month`: the month's gross pay;
* :attr:`PayArrangement.has_withholding`: whether tax systems withhold from it;
* :meth:`PayArrangement.post_gross`: the ledger entries that bring the gross pay in;
* :meth:`PayArrangement.book_income` and :meth:`PayArrangement.record_coverage`: what the pay is for income tax and for
  the public pensions.

:class:`Wages` is an employee's pay, and :class:`BusinessProfit` a sole proprietor's.
"""

from typing import TYPE_CHECKING, Any, ClassVar

from ..ledger import FlowKind
from ..tax.income import IncomeType

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .job import Job, Payroll

__all__ = ["BusinessProfit", "PayArrangement", "Wages"]


class PayArrangement:
    """How one job pays (see the module docstring)."""

    #: Whether the owner works for themselves.
    self_employed: ClassVar[bool] = False
    #: The owner's title when the job names none.
    default_role: ClassVar[str]
    #: What a month's payment is called in the ledger's causes.
    payment: ClassVar[str]
    #: Whether tax systems withhold from the pay.
    has_withholding: ClassVar[bool] = True

    #: The job paid this way, set when the job is made.
    job: "Job"

    def attach(self, job: "Job") -> None:
        """Make this how ``job`` pays (an arrangement belongs to one job)."""
        self.job = job

    def this_month(self) -> "Payroll":
        """The month's gross pay (and the bonus within it), before anything is taken out."""
        raise NotImplementedError

    def post_gross(self, delta: "Payroll", pay_to: Any, cause: str) -> None:
        """Post ``delta``'s gross pay into ``pay_to``."""
        raise NotImplementedError

    def book_income(self, delta: "Payroll") -> None:
        """Add ``delta`` to the owner's income ledger."""
        raise NotImplementedError

    #: The ``source`` of the pay's income entries.
    source: ClassVar[str]

    def income_of(self, paid: "Payroll") -> dict[str, Any]:
        """The income entry of ``paid`` (:meth:`IncomeLedger.add <life_model.tax.income.IncomeLedger.add>`'s arguments), for a
        run that goes on with a year."""
        raise NotImplementedError

    def by_month(self, paid: "Payroll", months: "Sequence[int]") -> "dict[int, Payroll]":
        """``paid`` in the ``months`` of a year under way as a job pays: evenly, but a bonus in its month (else the last)
        with what the plans took of it."""
        from .job import Payroll

        bonus_month = self.job.salary.bonus_month if self.job.salary.bonus_month in months else months[-1]
        plans = [part for part in paid.parts if part.by_pay]
        of_pay = {name for plan in plans for name in plan.ITEMS}
        whole = self.job.plan_pay_of(paid)
        found = {}
        for month in months:
            bonus = paid.bonus if month == bonus_month else 0.0
            paycheck = Payroll((paid.gross - paid.bonus) / len(months) + bonus, bonus, parts=paid.parts)
            share = self.job.plan_pay_of(paycheck) / whole if whole else 0.0
            items = {
                name: amount * share if name in of_pay else amount / len(months) for name, amount in paid.items.items()
            }
            found[month] = Payroll(paycheck.gross, bonus, items, parts=paid.parts)
        return found

    def one_time(self) -> float:
        """The part of this month's gross pay that is not a twelfth of the year's: the salary's bonus, in its
        ``bonus_month``."""
        salary = self.job.salary
        return salary.bonus if self.job.model.month == salary.bonus_month else 0.0

    def record_coverage(self, delta: "Payroll") -> None:
        """Write ``delta``'s public pension coverage (:meth:`Job.record_coverage
        <life_model.work.job.Job.record_coverage>`)."""
        raise NotImplementedError


class Wages(PayArrangement):
    """An employee's pay: a twelfth of the base salary a month, plus the bonus in the salary's ``bonus_month`` and any
    sign-on bonus with the first paycheck."""

    default_role = "Employee"
    payment = "payroll"
    source = "wages"

    def this_month(self) -> "Payroll":
        from .job import Payroll

        job = self.job
        salary = job.salary
        base = salary.base / 12
        bonus = self.one_time()
        return Payroll(gross=base + bonus, bonus=bonus)

    def one_time(self) -> float:
        return super().one_time() + self.job.signon_this_month()

    def post_gross(self, delta: "Payroll", pay_to: Any, cause: str) -> None:
        job = self.job
        ledger, source, owner = job.model.ledger, job.company, job.owner
        ledger.post(
            delta.gross - delta.bonus, FlowKind.WAGE, to_account=pay_to, source=source, cause=cause, agent=owner
        )
        ledger.post(delta.bonus, FlowKind.BONUS, to_account=pay_to, source=source, cause=cause, agent=owner)

    def book_income(self, delta: "Payroll") -> None:
        """The wages: taxable wages are the gross pay less the parts' deferrals and exclusions, payroll wages the gross
        less the exclusions (a pre-tax deferral stays payroll wages), and the attributes carry the gross pay and each
        part's pre-tax items, so another system can characterize the pay by its own rules. Income tax is settled at the
        year end."""
        self.job.owner.income.add(
            IncomeType.WAGES,
            delta.taxable_wages,
            delta.payroll_wages,
            source=self.source,
            origin=self.job,
            attributes=delta.breakdown(),
        )

    def income_of(self, paid: "Payroll") -> dict[str, Any]:
        return {
            "income_type": IncomeType.WAGES,
            "amount": paid.taxable_wages,
            "fica_wages": paid.payroll_wages,
            "attributes": {name: amount for name, amount in paid.breakdown().items() if amount},
        }

    def record_coverage(self, delta: "Payroll") -> None:
        self.job.record_coverage(delta.payroll_wages, items=delta.withheld_items)


class BusinessProfit(PayArrangement):
    """The pay of a business of the owner's own, a sole proprietorship: its net profit, a twelfth a month.

    The job's salary is the business's gross receipts (its raises and bonus percentage grow and add to them), and the
    profit is the receipts less the expenses. It is paid to the bank like wages, but it is business income (Schedule
    C): the U.S. return charges self-employment tax on Schedule SE (sharing the Social Security wage base with the
    person's wages), deducts half of it and allows the qualified business income deduction. Nothing is withheld: the tax
    is settled with the year's return, less any estimated payments the owner makes.
    """

    self_employed = True
    default_role = "Owner"
    payment = "business profit"
    source = "schedule_c"
    has_withholding = False

    def __init__(
        self,
        *,
        expenses_annual: float = 0.0,
        sep_account: Any = None,
        plan_contribution_percent: float = 0.0,
        sstb: bool = False,
    ):
        """BusinessProfit

        Args:
            expenses_annual: Business expenses, in start-year money; they scale with the receipts so the margin is
                constant.
            sep_account: The account receiving the owner's own plan contribution (a U.S. traditional IRA as a SEP): it
                attaches its plan to the job (``sep_account.employer_plan(job)``).
            plan_contribution_percent: The owner's own plan rate (the SEP's, or a solo 401(k)'s profit sharing), which
                the plan reads (the U.S. self-employment plans: at most 25%, figured with Pub. 560's self-employed
                rate on the year's net earnings, with December's payment).
            sstb: The business is a specified service trade or business (§199A(d)(2)).

        Every argument is keyword-only.
        """
        self.expenses_annual = expenses_annual
        self.plan_contribution_percent = plan_contribution_percent
        self.sstb = sstb
        self._sep_account = sep_account
        self._receipts_at_start = 0.0

    def attach(self, job: "Job") -> None:
        super().attach(job)
        self._receipts_at_start = job.salary.base
        if self._sep_account is not None:
            job.attach_account(None, self._sep_account)

    @property
    def sep_account(self):
        """The account receiving the owner's own plan contribution (a U.S. SEP IRA), or None. Setting it attaches the
        account's plan to the job (``account.employer_plan(job)``)."""
        return self._sep_account

    @sep_account.setter
    def sep_account(self, account) -> None:
        old = self._sep_account
        if account is old:
            return
        self._sep_account = account
        if getattr(self, "job", None) is not None:
            self.job.attach_account(old, account)

    @property
    def expenses_this_year(self) -> float:
        """The year's expenses at the current receipts."""
        receipts = self._receipts_at_start
        return self.expenses_annual * (self.job.salary.base / receipts if receipts > 0 else 1.0)

    @property
    def net_profit(self) -> float:
        """This year's net profit at the current receipts (Schedule C line 31): the receipts (base plus bonus) less
        the expenses."""
        salary = self.job.salary
        return salary.base + salary.bonus - self.expenses_this_year

    def this_month(self) -> "Payroll":
        """A twelfth of the receipts less a twelfth of the expenses, plus the bonus (extra receipts) in the salary's
        ``bonus_month``. It has no bonus part of its own: it is all profit."""
        from .job import Payroll

        return Payroll(gross=(self.job.salary.base - self.expenses_this_year) / 12 + self.one_time())

    def post_gross(self, delta: "Payroll", pay_to: Any, cause: str) -> None:
        job = self.job
        job.model.ledger.post(
            delta.gross, FlowKind.BUSINESS_INCOME, to_account=pay_to, source=job.company, cause=cause, agent=job.owner
        )

    def book_income(self, delta: "Payroll") -> None:
        # The month's first booking carries the extra receipts; a later one in the month only trues it up.
        bonus = self.one_time() if self.job._booked_this_month() is None else 0.0
        self.job.owner.income.add(
            IncomeType.SELF_EMPLOYMENT,
            delta.gross,
            source=self.source,
            origin=self.job,
            attributes={"bonus": bonus} if bonus else None,
        )

    def income_of(self, paid: "Payroll") -> dict[str, Any]:
        return {"income_type": IncomeType.SELF_EMPLOYMENT, "amount": paid.gross}

    def record_coverage(self, delta: "Payroll") -> None:
        self.job.record_coverage(delta.gross, kind="self_employment")
