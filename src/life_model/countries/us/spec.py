# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The United States spec fragment (Plan 36-D1a).

The U.S. contributes today's spec in its *legacy placement*: its fields stay where they are, at the
top level (``people[].state``, ``social_security``, ``filing_status``, ...), and every account kind and
event of the schema is registered here in schema order, so the assembled unions, the JSON Schema and
``docs/household-spec.md`` are what they were. Its residence entry is ``{from, country: US, state}``
(Plan 36.5); it has no person block.

The schema imports this lazily (``Country.spec_fragment``), after its models are defined.
"""

from typing import Any

#: The U.S. fields placed outside a country block, by spec path (documentation and the docs section).
LEGACY_FIELDS = (
    "meta.default_state",
    "people[].state",
    "people[].residency",
    "people[].widowed_year",
    "people[].estimated_payments",
    "people[].social_security",
    "people[].healthcare",
    "people[].self_employment",
    "people[].roth_conversion",
    "relationships.marriages[].filing_status",
)


def fragment() -> Any:
    """The U.S. :class:`~life_model.spec.fragments.SpecFragment`."""
    from ...spec import schema as s
    from ...spec.fragments import SpecFragment

    return SpecFragment(
        country="US",
        residence=s.USResidence,
        accounts=(
            s.BankAccount,
            s.CashReserveAccount,
            s.FixedIncomeAccount,
            s.BrokerageAccount,
            s.Job401k,
            s.TraditionalIRA,
            s.RothIRA,
            s.HealthSavingsAccount,
            s.Plan529,
            s.InheritedPretaxAccount,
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
            s.OneTimeExpenseEvent,
            s.RecurringExpenseEvent,
            s.ChangeSpendingEvent,
            s.AddAccountEvent,
            s.ReserveCashEvent,
            s.ContributeEvent,
            s.StopContributionEvent,
            s.ChangeContributionEvent,
            s.ConvertToRothEvent,
            s.ClaimSocialSecurityEvent,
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
        legacy_fields=LEGACY_FIELDS,
    )
