# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The parts of a job's pay a country supplies: employer plans and payroll benefit programs.

A :class:`~life_model.work.job.Job` pays gross pay. Everything between the gross and the take-home pay, other than the
taxes withheld, comes from its **pay parts** (:class:`PayPart`):

* its employer plans (:attr:`Job.plans <life_model.work.job.Job.plans>`): :class:`EmployerPlan`\\ s, each a
  retirement plan contributing to an account. An account that takes contributions from a job's pay attaches its plan
  when it becomes the job's ``retirement_account``, or its business's ``sep_account`` (``account.employer_plan(job)``), and any plan
  can be attached with :meth:`Job.add_plan <life_model.work.job.Job.add_plan>`;
* the parts the job's payroll deductions supply (``Job(payroll=...)``: ``payroll.pay_parts(job)``);
* the parts that book the owner's planned payroll contributions (``ContributionPlan(source="payroll")``): the
  account kind's :class:`~life_model.account.rules.PayrollContribution` names the part.

Each month the job asks each part, lowest :attr:`PayPart.order` first, for its items of the paycheck
(:meth:`PayPart.on_paycheck`), has each move its money (:meth:`PayPart.apply`) and then books the wages. A paycheck
(:class:`~life_model.work.job.Payroll`) holds the gross pay, its bonus part, the parts' items by name and the taxes
withheld. Each part says how its items treat the pay:

* :meth:`PayPart.deferred`: excluded from taxable wages only (a pre-tax deferral, which stays payroll wages);
* :meth:`PayPart.excluded`: excluded from taxable wages and payroll wages alike (a cafeteria-plan benefit);
* :meth:`PayPart.deductions`: out of the take-home pay, in the order they are taken;
* :meth:`PayPart.contributions`: the employee's and the employer's plan contributions (the job's columns);
* :meth:`PayPart.breakdown`: its pre-tax items by key, which the wage entry carries with the gross pay
  (``IncomeEntry.attributes``: ``{"gross": 5000.0, "deferral:401k": 500.0}``), so every tax system can characterize
  the pay by its own rules.

The amounts are in the job's currency. A country pack supplies its plans and benefits; the stub countries in the tests
add a group plan with no change here.
"""

import math
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from .job import Job, Payroll

__all__ = ["EmployerPlan", "PayPart"]


class PayPart:
    """A part of a job's pay that a country supplies (see the module docstring). Each method has a do-nothing
    default; a part overrides the ones it uses."""

    #: The part's key, for a part shared by everything that brings it to one job (:meth:`Job.pay_part
    #: <life_model.work.job.Job.pay_part>`); empty for a part attached on its own.
    key: str = ""
    #: Where the part runs among the job's parts, lowest first. A part paid from the cash the earlier parts leave
    #: (:meth:`Payroll.cash_left <life_model.work.job.Payroll.cash_left>`) runs after them.
    order: int = 0
    #: The names of the items the part gives a paycheck.
    ITEMS: ClassVar[tuple[str, ...]] = ()
    #: Whether its items are parts of the pay, so that a bonus has more of them (else the same each month).
    by_pay: ClassVar[bool] = False

    def on_paycheck(self, job: "Job", paycheck: "Payroll", booked: "Payroll") -> "Payroll":
        """``paycheck`` with this part's items for the month (:meth:`Payroll.with_items
        <life_model.work.job.Payroll.with_items>`). ``booked`` is what the job already booked this month: a change
        made later in the month recomputes the whole paycheck and books the difference."""
        return paycheck.with_items(self)

    def deferred(self, paycheck: "Payroll") -> tuple[float, ...]:
        """The part's amounts of ``paycheck`` excluded from taxable wages but not from payroll wages."""
        return ()

    def excluded(self, paycheck: "Payroll") -> tuple[float, ...]:
        """The part's amounts of ``paycheck`` excluded from taxable wages and payroll wages."""
        return ()

    def deductions(self, paycheck: "Payroll") -> tuple[float, ...]:
        """The part's amounts of ``paycheck`` taken out of the take-home pay, in the order they are taken."""
        return ()

    def contributions(self, paycheck: "Payroll") -> "tuple[float, float] | None":
        """``(employee, employer)`` plan contributions of ``paycheck`` for the job's columns (None: not a plan)."""
        return None

    def breakdown(self, paycheck: "Payroll") -> "dict[str, float]":
        """The part's pre-tax items of ``paycheck`` by key (``"deferral:<kind code>"``, ...), for the wage entry's
        attributes."""
        return {}

    def plan_pay(self, job: "Job", paycheck: "Payroll") -> "float | None":
        """The pay the part's formulas apply to in ``paycheck`` (its plan pay), or None for a part without one. The
        job keeps the year's total (:attr:`Job.plan_pay_before_this_paycheck
        <life_model.work.job.Job.plan_pay_before_this_paycheck>`)."""
        return None

    def plan_pay_so_far(self, paid: "Payroll") -> "float | None":
        """The plan pay (:meth:`plan_pay`) of the paychecks of a year under way, added up in ``paid``, for a run that goes on
        with the year; None for a part without one."""
        return None

    def apply(self, job: "Job", delta: "Payroll", pay_to: Any) -> None:
        """Move ``delta``'s money (a paycheck, or the change to the month's booked paycheck): ``pay_to`` is where the
        pay was booked (the owner's bank, or the job's payroll clearing label when the bank holds another
        currency)."""

    def book(self, job: "Job", delta: "Payroll") -> None:
        """Record ``delta``'s income items after the job has booked the pay itself (a deduction, a benefit total)."""

    def after_paycheck(self, job: "Job") -> None:
        """Called once the month's paycheck is booked (a vesting check)."""

    def on_job_end(self, job: "Job") -> None:
        """Called when the job ends (unvested employer money is forfeited)."""


class EmployerPlan(PayPart):
    """An employer retirement plan on a job: contributions out of each paycheck, and the employer's, into
    :attr:`account`. A country's plan subclasses it (the U.S. 401(k), a group plan on a registered account)."""

    order = 10
    by_pay = True

    def __init__(self, account: Any):
        #: The account the plan contributes to.
        self.account = account

    def __repr__(self) -> str:
        return f"{type(self).__name__}({type(self.account).__name__})"

    def elective_room(self, person: Any, year: int) -> float:
        """The room left this year for ``person``'s elective deferrals into the plan (infinite: no limit)."""
        return math.inf
