# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canada's account kinds: generic ``RegisteredAccount``\\ s with Canadian rules.

The kinds are ``rrsp``, ``spousal_rrsp``, ``rrif``, ``tfsa``, ``fhsa``, ``lira`` and ``rpp_dc``. There are no
Canadian account classes: a spec account is ``{kind: tfsa, country: CA}`` and the engine builds a
:class:`~life_model.account.registered.RegisteredAccount` of the kind, whose behavior comes from its
:class:`~life_model.account.rules.AccountRules`.

Each kind belongs to one feature (:data:`KIND_FEATURES`), and until that feature is filled in its rules raise
:class:`~life_model.countries.ca.features.CountryFeatureMissing`: the room (:class:`MissingRoom`), the eligibility
rule and, for the kinds with minimum withdrawals, the required withdrawals. So opening an account of an unfilled
kind fails at once rather than running with no limits. Filling a feature in replaces those parts with the real
ones (``account.rules`` has the room models: ``EarnedIncomeRoom`` for the RRSP, ``CumulativeRoom`` for the TFSA,
``AnnualAndLifetime`` for the FHSA), adds the RRSP's ``Conversion`` to a RRIF and the successor rules, and fills in
the kind's treatment in :meth:`CATaxSystem.treatment <life_model.countries.ca.tax_system.CATaxSystem.treatment>`.
"""

from dataclasses import replace
from typing import Any

from ...account.rules import AccountKind, AccountRules, RequiredWithdrawals, RoomState, Transfer
from .features import missing

__all__ = ["CA_ACCOUNT_KINDS", "KIND_FEATURES", "MissingRoom", "missing_rule"]

#: The feature each Canadian account kind belongs to.
KIND_FEATURES = {
    "rrsp": "rrsp",
    "spousal_rrsp": "rrsp",
    "rpp_dc": "rrsp",
    "rrif": "rrif",
    "lira": "rrif",
    "tfsa": "tfsa",
    "fhsa": "fhsa",
}


class MissingRoom:
    """The contribution room of a kind whose feature is not filled in: every question raises
    :class:`~life_model.countries.ca.features.CountryFeatureMissing` naming the feature."""

    limit_group: str | None = None
    #: The room's rule flags (``account.rules``): set by the feature's real room model (the RRSP and TFSA rooms
    #: accrue without an account; a TFSA withdrawal reduces the excess at once).
    withdrawals_reduce_excess: bool = False
    accrues_without_account: bool = False

    def __init__(self, feature: str):
        self.feature = feature

    def __repr__(self) -> str:
        return f"MissingRoom({self.feature!r})"

    def open(self, person: Any, year: int, opening: float | None = None) -> RoomState:
        raise missing(self.feature)

    def roll(self, state: RoomState, person: Any, year: int) -> None:
        raise missing(self.feature)

    def remaining(self, state: RoomState, person: Any, year: int) -> float:
        raise missing(self.feature)

    def excess(self, state: RoomState, person: Any, year: int) -> float:
        raise missing(self.feature)

    def record_contribution(self, state: RoomState, amount: float) -> None:
        raise missing(self.feature)

    def record_withdrawal(self, state: RoomState, amount: float) -> None:
        raise missing(self.feature)

    def close_year(self, state: RoomState, person: Any, year: int) -> None:
        raise missing(self.feature)

    def reaccrue(self, state: RoomState, person: Any, year: int) -> None:
        raise missing(self.feature)


def missing_rule(feature: str):
    """A rule (an eligibility check, a required-withdrawal age or divisor) that raises
    :class:`~life_model.countries.ca.features.CountryFeatureMissing` naming ``feature`` whenever it is asked."""

    def rule(*args: Any, **kwargs: Any) -> Any:
        raise missing(feature)

    return rule


def _rules(feature: str, *, minimum_withdrawals: bool = False, transfers: tuple = ()) -> AccountRules:
    required = None
    if minimum_withdrawals:
        required = RequiredWithdrawals(start_age=missing_rule(feature), divisor=missing_rule(feature))
    return AccountRules(
        room=MissingRoom(feature),
        eligibility=missing_rule(feature),
        required_withdrawals=required,
        transfers=transfers,
    )


#: The direct transfers between Canadian kinds: an FHSA to an RRSP or RRIF without RRSP room, an RRSP to an FHSA
#: using FHSA room. Each condition is its feature's (``allowed`` raises until it is filled in).
_FHSA_TRANSFERS = (
    Transfer("rrsp", allowed=missing_rule("fhsa")),
    Transfer("rrif", allowed=missing_rule("fhsa")),
)
_RRSP_TRANSFERS = (Transfer("fhsa", uses_room=True, allowed=missing_rule("fhsa")),)


#: Every Canadian account kind, in the order the spec lists them.
CA_ACCOUNT_KINDS = (
    AccountKind("rrsp", "CA", _rules("rrsp", transfers=_RRSP_TRANSFERS), name="Registered Retirement Savings Plan"),
    AccountKind(
        "spousal_rrsp",
        "CA",
        replace(_rules("rrsp"), contributors=missing_rule("rrsp"), attribution=missing_rule("rrsp")),
        name="Spousal RRSP",
    ),
    AccountKind("rrif", "CA", _rules("rrif", minimum_withdrawals=True), name="Registered Retirement Income Fund"),
    AccountKind("tfsa", "CA", _rules("tfsa"), name="Tax-Free Savings Account"),
    AccountKind("fhsa", "CA", _rules("fhsa", transfers=_FHSA_TRANSFERS), name="First Home Savings Account"),
    AccountKind("lira", "CA", _rules("rrif"), name="Locked-in Retirement Account"),
    AccountKind("rpp_dc", "CA", _rules("rrsp"), name="Defined-contribution registered pension plan"),
)
