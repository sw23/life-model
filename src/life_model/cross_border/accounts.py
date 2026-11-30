# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How a tax system treats another country's account kinds: :func:`foreign_treatment`.

A system asked for its treatment of a foreign kind (``TaxSystem.treatment``) answers, in order:

1. its own rule for the kind, when it has one;
2. otherwise, when the treaty between the two countries recognizes the kind's ``account_class`` for this country
   (:attr:`~life_model.countries.treaties.Treaty.deferral_recognition`, with the owner's election when the
   recognition needs one), a deferred treatment (:data:`TREATY_DEFERRED`: growth not taxed, withdrawals of
   earnings ordinary income);
3. otherwise its :class:`ForeignAccountDefault`, when it declares one: growth taxed each year, and withdrawals of
   the already-taxed amounts free.

:func:`annual_growth` is the year's growth of an account a system taxes under its default. The validator warns
``foreign_account_default_treatment`` once per kind a system treats by its default
(``TaxSystemDefaults.treatment_source``).
"""

from dataclasses import dataclass
from typing import Any

from ..tax_system import EXEMPT, ORDINARY, AccountTreatment, WithdrawalTax

__all__ = ["TREATY_DEFERRED", "ForeignAccountDefault", "annual_growth", "foreign_treatment"]

#: The withdrawal of an account a treaty makes deferred: the contributions come out free, the earnings as income.
TREATY_DEFERRED = WithdrawalTax(basis=EXEMPT, earnings=ORDINARY)
_FREE = WithdrawalTax(basis=EXEMPT, earnings=EXEMPT)


@dataclass(frozen=True)
class ForeignAccountDefault:
    """A system's treatment of a foreign account it has no rule for and no treaty recognizes: growth taxed each year
    as ordinary income, withdrawals free (a taxable account in the waterfall)."""

    def treatment(self, system: str, kind: Any) -> AccountTreatment:
        return AccountTreatment(
            system,
            kind.code,
            ("taxable",),
            contribution_deductible=False,
            growth_taxed_annually=True,
            withdrawal=_FREE,
        )


def _treaty_deferred(system: str, kind: Any) -> AccountTreatment:
    return AccountTreatment(
        system,
        kind.code,
        ("tax_deferred",),
        contribution_deductible=False,
        growth_taxed_annually=False,
        withdrawal=TREATY_DEFERRED,
    )


def foreign_treatment(
    system: str, kind: Any, person: Any, own: "AccountTreatment | None", default: "ForeignAccountDefault | None"
) -> "tuple[AccountTreatment | None, str | None]":
    """System ``system``'s treatment of ``kind`` for ``person`` and where it comes from (``"own"``, ``"treaty"``,
    ``"default"``, or None with no view): ``own`` (the system's own rule, or None), the treaty's recognition, then
    ``default``. A kind of the system's own country is only its own rule."""
    if own is not None:
        return own, "own"
    if kind.country == system:
        return None, None
    from ..countries.treaties import treaty_for

    treaty = treaty_for(system, kind.country)
    account_class = getattr(kind, "account_class", None)
    if treaty is not None and account_class is not None:
        for recognition in treaty.recognized(system):
            if recognition.account_class != account_class:
                continue
            if recognition.requires_election is not None and not _elected(person, system, recognition):
                continue
            return _treaty_deferred(system, kind), "treaty"
    if default is not None:
        return default.treatment(system, kind), "default"
    return None, None


def _elected(person: Any, system: str, recognition: Any) -> bool:
    profiles = getattr(person, "profiles", None)
    profile = profiles.get(system) if profiles is not None else None
    return bool(profile is not None and profile.elections.get(recognition.requires_election))


def annual_growth(account: Any) -> float:
    """The account's growth so far this year: its balance less its balance at the year's start (its opening balance,
    for an account opened during the year), plus the year's withdrawals, less the year's contributions (in the
    account's currency)."""
    start = getattr(account, "balance_at_year_start", account.balance)
    return account.balance - start + account.withdrawals_ytd - account.contributions_ytd
