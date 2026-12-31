# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What one employer pays a person in a year (:class:`EmployerPay`), payment by payment.

A payroll maximum or threshold goes by what an employer has paid the person so far in the year, whichever job it was paid
for: a yearly maximum starts again with another employer, not with another job at the same one. So a person's jobs
with the same company name in the same country are one employer and share one record (:attr:`Job.employer_pay
<life_model.work.job.Job.employer_pay>`). A business of the person's own is no employer and shares with nobody. Nor
does a job they inherited: its pay was another worker's.

The payments stay in the order they were first made, and a paycheck trued up later in its month keeps its place. What was
paid *before* a payment is therefore the same however often it is figured: never the payment itself, nor anything paid
after it.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from .job import Job

__all__ = ["EmployerPay", "EmployerPayment", "MonthBefore", "PaidBefore", "employer_pay_for"]


@dataclass(eq=False)
class EmployerPayment:
    """One payment for ``job`` in the month ``period``, in the job's currency: its taxable ``regular`` and
    ``supplemental`` wages, and the ``payroll_wages`` payroll contributions are figured on."""

    job: "Job"
    period: int
    regular: float = 0.0
    supplemental: float = 0.0
    payroll_wages: float = 0.0


class PaidBefore(NamedTuple):
    """What an employer paid earlier in the year."""

    payroll_wages: float
    supplemental: float


class MonthBefore(NamedTuple):
    """What an employer paid earlier in the month, for whichever job."""

    regular: float
    supplemental: float
    payroll_wages: float


class EmployerPay:
    """An employer's payments to one person, ``worker``, in the current year, in the order they were made."""

    def __init__(self, model: Any, worker: Any = None):
        self.model = model
        #: Who is paid. A job that passes to an heir with the rest of an estate keeps the record of the one who worked.
        self.worker = worker
        self._year: int | None = None
        self._payments: list[EmployerPayment] = []

    def _this_year(self) -> list[EmployerPayment]:
        if self._year != self.model.year:
            self._year = self.model.year
            self._payments = []
        return self._payments

    def add(self, payment: EmployerPayment) -> EmployerPayment:
        """Record ``payment``, made now. Its amounts may be changed later in the month (a paycheck's true-up)."""
        self._this_year().append(payment)
        return payment

    @property
    def payments(self) -> tuple[EmployerPayment, ...]:
        """The year's payments so far."""
        return tuple(self._this_year())

    def _earlier(
        self, payment: EmployerPayment | None, currency: str | None
    ) -> "Iterator[tuple[EmployerPayment, float]]":
        """The year's payments made before ``payment``, each with the rate into ``currency`` this month."""
        for earlier in self._this_year():
            if earlier is payment:
                break
            paid_in = earlier.job.currency
            yield earlier, 1.0 if currency is None or paid_in == currency else self.model.fx.rate(paid_in, currency)

    def before(self, payment: EmployerPayment | None = None, *, currency: str | None = None) -> PaidBefore:
        """The year's payments made before ``payment`` (all of them when it is None or not recorded this year), in
        ``currency`` at this month's rate (default: as paid)."""
        payroll_wages = supplemental = 0.0
        for earlier, rate in self._earlier(payment, currency):
            payroll_wages += earlier.payroll_wages * rate
            supplemental += earlier.supplemental * rate
        return PaidBefore(payroll_wages, supplemental)

    def month_before(self, payment: EmployerPayment | None = None, *, currency: str | None = None) -> MonthBefore:
        """The payments of :meth:`before` that were made this month."""
        regular = supplemental = payroll_wages = 0.0
        for earlier, rate in self._earlier(payment, currency):
            if earlier.period == self.model.period:
                regular += earlier.regular * rate
                supplemental += earlier.supplemental * rate
                payroll_wages += earlier.payroll_wages * rate
        return MonthBefore(regular, supplemental, payroll_wages)

    def this_month(self, job: "Job") -> list[EmployerPayment]:
        """The payments made for ``job`` this month."""
        return [p for p in self._this_year() if p.job is job and p.period == self.model.period]


def employer_pay_for(job: "Job") -> EmployerPay:
    """The record ``job`` shares with the other jobs its owner has worked at the same employer, or a new one."""
    if not job.self_employed:
        for other in job.owner.jobs:
            if (
                other is not job
                and other.employer_pay.worker is job.owner
                and not other.self_employed
                and other.company == job.company
                and other.jurisdiction.country == job.jurisdiction.country
            ):
                return other.employer_pay
    return EmployerPay(job.model, job.owner)
