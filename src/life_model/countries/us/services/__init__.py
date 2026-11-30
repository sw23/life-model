# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. single-person services: paying a person's bills from their bank, brokerage, Roth 401(k) and Roth IRA
money in turn (:mod:`.payment_service`), and sizing a pre-tax 401(k) withdrawal with the U.S. return
(:mod:`.tax_calculation_service`).

``person.tax_service`` and ``person.payment_service`` (U.S. aliases on ``Person``) are each person's services, made
when first read (:func:`person_tax_service`, :func:`person_payment_service`); ``person.pay_bills`` pays through the
payment service (:func:`pay_bills`).
"""

from typing import Any

__all__ = ["pay_bills", "person_payment_service", "person_tax_service", "set_payment_service", "set_tax_service"]


def person_tax_service(person: Any) -> Any:
    """``person``'s :class:`~.tax_calculation_service.TaxCalculationService` (made on the first read)."""
    service = person.__dict__.get("_us_tax_service")
    if service is None:
        from .tax_calculation_service import TaxCalculationService

        service = person.__dict__["_us_tax_service"] = TaxCalculationService(person)
    return service


def set_tax_service(person: Any, service: Any) -> None:
    """Give ``person`` another tax calculation service."""
    person.__dict__["_us_tax_service"] = service


def person_payment_service(person: Any) -> Any:
    """``person``'s :class:`~.payment_service.PaymentService` (made on the first read)."""
    service = person.__dict__.get("_us_payment_service")
    if service is None:
        from .payment_service import PaymentService

        service = person.__dict__["_us_payment_service"] = PaymentService(person)
    return service


def set_payment_service(person: Any, service: Any) -> None:
    """Give ``person`` another payment service (another draw order)."""
    person.__dict__["_us_payment_service"] = service


def pay_bills(person: Any, spending_balance: float) -> float:
    """Pay ``spending_balance`` of bills from ``person``'s own accounts with their payment service, returning what
    could not be paid.

    Person-level only (bank, brokerage, Roth 401k, tax-free Roth IRA). The engine pays through the household
    waterfall instead (``PaymentUnit.pay_bills``, via ``PaymentUnit.for_member``), which uses a spouse's bank before
    anyone's brokerage and can draw pre-tax money.
    """
    return person_payment_service(person).pay_bills_with_prioritization(spending_balance)
