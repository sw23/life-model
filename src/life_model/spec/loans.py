# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a spec's loan owes, and what a home purchase leaves its buyer to pay."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..debt.terms import LoanTerms
    from .schema import BuyHomeEvent

__all__ = ["down_payment", "loan_terms"]

#: Core argument names (as :func:`~life_model.debt.terms.resolve_loan_terms` reports them) to spec fields.
_FIELD_NAMES = {
    "original_amount": "original_amount",
    "current_balance": "balance",
    "monthly_payment": "payment_monthly",
    "rate_pct": "rate_pct",
    "term_months": "term_months",
    "origination": "origination",
    "payments_made": "payments_made",
    "remaining_months": "remaining_months",
}


def loan_terms(loan: Any, as_of: tuple[int, int] | None, *, currency: str | None = None) -> "LoanTerms":
    """The terms of a spec ``loan`` (a mortgage, or a car or student loan) that enters the run in the month ``as_of``, as
    the builder resolves them (None: an unknown month, which a loan with an ``origination`` needs); ``currency`` writes the amounts of an error. Raises
    :class:`~life_model.debt.terms.LoanTermsError`, naming the spec field, when its inputs disagree or are too few."""
    from ..debt.terms import mortgage_rate_on_monthly_basis, resolve_loan_terms

    payment, escrow = loan.payment_monthly, getattr(loan, "escrow_monthly", None)
    if payment is not None and escrow is not None:
        payment -= escrow
    term = loan.term_months
    if term is None and loan.term_years is not None:
        term = loan.term_years * 12
    return resolve_loan_terms(
        rate_pct=mortgage_rate_on_monthly_basis(loan.rate_pct, getattr(loan, "rate_compounding", "monthly")),
        as_of=as_of,
        original_amount=loan.original_amount,
        term_months=term,
        origination=loan.origination,
        payments_made=loan.payments_made,
        remaining_months=loan.remaining_months,
        current_balance=loan.balance,
        monthly_payment=payment,
        names=_FIELD_NAMES,
        schedule=loan.schedule,
        currency=currency,
    )


def down_payment(event: "BuyHomeEvent", as_of: tuple[int, int] | None = None) -> float | None:
    """What the buyer pays of the price in a ``buy_home`` ``event`` without ``cash_funding``: its ``down_payment``, or
    unset the price less what the mortgage owes in the month of the purchase, ``as_of``. None when the mortgage's terms do
    not say what it owes (one with an ``origination`` does not without ``as_of``)."""
    from ..debt.terms import LoanTermsError

    if event.down_payment is not None:
        return event.down_payment
    if event.home.mortgage is None:
        return event.home.purchase_price
    try:
        terms = loan_terms(event.home.mortgage, as_of)
    except LoanTermsError:
        return None
    return max(0.0, event.home.purchase_price - terms.current_balance)
