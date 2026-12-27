# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The core spec fragment: the account kinds and events every country shares.

The core fragment belongs to no country (``SpecFragment.country`` is None). It registers the neutral accounts
(a bank, a cash reserve, fixed income, a brokerage, a pension, an annuity, a donor-advised fund, a trust) and the
neutral events (``marry``, ``retire``, ``buy_home``, ``move``, ``die``, ...), so the spec has them whichever country
packs are installed. It is registered first: its models come first in the assembled unions, in the order listed here,
and a country fragment places its own models among them with ``SpecFragment.after``.

The schema registers it when it is first imported, after its models are defined.
"""

from typing import Any


def fragment() -> Any:
    """The core :class:`~life_model.spec.fragments.SpecFragment`."""
    from . import schema as s
    from .fragments import SpecFragment

    return SpecFragment(
        country=None,
        accounts=(
            s.BankAccount,
            s.CashReserveAccount,
            s.FixedIncomeAccount,
            s.BrokerageAccount,
            s.Pension,
            s.Annuity,
            s.DonorAdvisedFund,
            s.Trust,
        ),
        events=(
            s.MarryEvent,
            s.DivorceEvent,
            s.RetireEvent,
            s.ChangeJobEvent,
            s.MoveEvent,
            s.BuyHomeEvent,
            s.SellHomeEvent,
            s.StartRentalEvent,
            s.EndRentalEvent,
            s.OneTimeExpenseEvent,
            s.RecurringExpenseEvent,
            s.ChangeSpendingEvent,
            s.AddAccountEvent,
            s.ReserveCashEvent,
            s.ContributeEvent,
            s.StopContributionEvent,
            s.ChangeContributionEvent,
            s.ClaimPublicPensionEvent,
            s.DieEvent,
            s.RefinanceEvent,
            s.MortgageRenewalEvent,
            s.MortgageMaturityEvent,
            s.MortgagePrepaymentEvent,
            s.HelocDrawEvent,
            s.DrawBridgeEvent,
            s.RepayBridgeEvent,
            s.DisabilityEvent,
        ),
    )
