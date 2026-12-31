# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canada's employer plans on a job: a group RRSP or a defined-contribution registered pension plan.

:class:`CAGroupPlan` is the plan's structure, attached with ``Job.add_plan`` like any country's employer plan
(:mod:`life_model.work.employer_plan`): an employee contribution and an employer contribution, each a percent of the
paycheque's gross pay, into the employee's ``rrsp`` (a group RRSP) or ``rpp_dc`` account. Its items are ``ca_employee``
and ``ca_employer``; the employee's part leaves the take-home pay.

What the law decides is part of the ``group_plans`` feature (:mod:`~life_model.countries.ca.features`) and raises
:class:`~life_model.countries.ca.features.CountryFeatureMissing` until it is filled in: each paycheque's contributions
within the room (the RRSP room; an RPP's money purchase limit), whether the employer's group RRSP contribution is a
taxable benefit, the deduction and the withholding relief at source, and the pension adjustment the plan reports for
the next year's RRSP room.
"""

from typing import Any

from ...work.employer_plan import EmployerPlan
from .features import missing

__all__ = ["CA_PLAN_KINDS", "CAGroupPlan"]

#: The account kinds a Canadian employer plan contributes to: a group RRSP's and a DC RPP's.
CA_PLAN_KINDS = ("rrsp", "rpp_dc")


class CAGroupPlan(EmployerPlan):
    """A group RRSP or a DC RPP on a job (see the module docstring)."""

    ITEMS = ("ca_employee", "ca_employer")

    def __init__(self, account: Any, *, employee_pct: float, employer_pct: float = 0.0):
        code = account.kind.code
        if code not in CA_PLAN_KINDS:
            raise ValueError(f"a Canadian employer plan contributes to one of {CA_PLAN_KINDS}, not a {code}")
        if employee_pct < 0 or employer_pct < 0:
            raise ValueError("employee_pct and employer_pct must be non-negative")
        super().__init__(account)
        self.employee_pct = employee_pct
        self.employer_pct = employer_pct

    def on_paycheck(self, job: Any, paycheck: Any, booked: Any) -> Any:
        """The paycheque's contributions within the room: the ``group_plans`` feature."""
        raise missing("group_plans")

    def deductions(self, paycheck: Any) -> tuple[float, ...]:
        return (paycheck.ca_employee,)

    def contributions(self, paycheck: Any) -> tuple[float, float]:
        return (paycheck.ca_employee, paycheck.ca_employer)

    def apply(self, job: Any, delta: Any, pay_to: Any) -> None:
        """The contributions into the account, the deduction and the pension adjustment: the ``group_plans`` feature."""
        raise missing("group_plans")
