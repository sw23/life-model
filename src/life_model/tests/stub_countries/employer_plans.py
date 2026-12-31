# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The stub country ZZ's employer plan, attached to a job with ``Job.add_plan`` like any country's.

**ZZ group plan** (:class:`ZZGroupPlan`): a group retirement plan on the employee's ``zz_rsp``. Each paycheck the
employee contributes ``employee_pct`` of the gross pay out of the take-home pay and the employer adds
``employer_pct``, both within what the year's ``zz_rsp`` room leaves (the employee's part first). The pay stays taxable
wages and payroll wages: ZZ deducts every ``zz_rsp`` contribution on its return (:mod:`.treatments`), so the
employer's part is a taxable benefit, booked as wages (``source="zz_group_plan"``) that are not payroll wages. A
negative change to a month's paycheck (a mid-month pay cut) contributes nothing back.
"""

from typing import Any

from ...tax.income import IncomeType
from ...work.employer_plan import EmployerPlan

__all__ = ["ZZGroupPlan"]


class ZZGroupPlan(EmployerPlan):
    """A ZZ group plan on a ``zz_rsp`` (see the module docstring): items ``zz_employee`` and ``zz_employer``."""

    ITEMS = ("zz_employee", "zz_employer")

    def __init__(self, account: Any, *, employee_pct: float, employer_pct: float = 0.0):
        if account.kind.code != "zz_rsp":
            raise ValueError(f"a ZZ group plan contributes to a zz_rsp, not a {account.kind.code}")
        super().__init__(account)
        self.employee_pct = employee_pct
        self.employer_pct = employer_pct

    def on_paycheck(self, job: Any, paycheck: Any, booked: Any) -> Any:
        room = self.account.remaining_contribution_room() + booked.zz_employee + booked.zz_employer
        employee = min(paycheck.gross * self.employee_pct / 100, room)
        employer = min(paycheck.gross * self.employer_pct / 100, room - employee)
        return paycheck.with_items(self, zz_employee=employee, zz_employer=employer)

    def deductions(self, paycheck: Any) -> tuple[float, ...]:
        return (paycheck.zz_employee,)

    def contributions(self, paycheck: Any) -> tuple[float, float]:
        return (paycheck.zz_employee, paycheck.zz_employer)

    def apply(self, job: Any, delta: Any, pay_to: Any) -> None:
        self.account.contribute(delta.zz_employee, from_account=pay_to, explicit=True)
        self.account.contribute(delta.zz_employer, source=job.company, explicit=True)

    def book(self, job: Any, delta: Any) -> None:
        if delta.zz_employer:
            job.owner.income.add(IncomeType.WAGES, delta.zz_employer, source="zz_group_plan", origin=job)
