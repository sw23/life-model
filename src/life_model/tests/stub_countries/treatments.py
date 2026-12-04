# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How the stub systems tax the stub account kinds (``TaxSystem.treatment``).

* **ZZ's views** of its own kinds: ``zz_rsp`` and ``zz_rif`` are ``tax_deferred`` (contributions deducted,
  withdrawals ordinary income); a ``zz_rsp`` withdrawal before :data:`~.accounts.ZZ_RSP_PENALTY_AGE` carries the
  :data:`~.accounts.ZZ_RSP_PENALTY_PCT` penalty on its taxable part (so it is penalty-free from that age). ``zz_tfsa`` is tax-free (no deduction, nothing
  taxed on the way out). ZZ has no view of ZY's kinds.
* **ZY's views**: its own ``zy_rrsp`` is ``tax_deferred`` (contributions deducted); a ZY resident's ``zz_rsp`` and
  ``zz_rif`` are ``tax_deferred`` too (withdrawals ordinary income, contributions not deducted in ZY). ZY has no view
  of ``zz_tfsa``.

A system with a view of a kind votes on the waterfall class of the accounts of the people it taxes (the most-taxed
treatment wins); the treatment of the kind's own country books each withdrawal's income, and ZY books a withdrawal
from a ZZ kind it taxes differently by its own treatment (``cross_border.withdrawal_entries``).
"""

from ...tax_system import EXEMPT, ORDINARY, AccountTreatment, WithdrawalTax
from .accounts import ZZ_RSP_PENALTY_AGE, ZZ_RSP_PENALTY_PCT

__all__ = ["zy_treatment", "zz_treatment"]

_DEFERRED = WithdrawalTax(basis=ORDINARY, earnings=ORDINARY)
_TAX_FREE = WithdrawalTax(basis=EXEMPT, earnings=EXEMPT)


def _rsp_penalty_rate(person, year: int) -> float:
    """The ZZ plan's penalty rate (percent) on a withdrawal by ``person`` in ``year``: 10% before 60."""
    return ZZ_RSP_PENALTY_PCT if person.age_in(year) < ZZ_RSP_PENALTY_AGE else 0.0


def _rsp_penalty(amount: float, person, year: int) -> float:
    return amount * _rsp_penalty_rate(person, year) / 100


def _rsp_penalty_free_age(person, year: int) -> float:
    """The age from which a ZZ plan withdrawal carries no penalty (60)."""
    return float(ZZ_RSP_PENALTY_AGE)


def _deferred(system: str, code: str, *, deductible: bool, penalized: bool = False) -> AccountTreatment:
    return AccountTreatment(
        system,
        code,
        ("tax_deferred",),
        contribution_deductible=deductible,
        growth_taxed_annually=False,
        withdrawal=_DEFERRED,
        penalty_rule=_rsp_penalty if penalized else None,
        penalty_rate_rule=_rsp_penalty_rate if penalized else None,
        penalty_free_age_rule=_rsp_penalty_free_age if penalized else None,
    )


_ZZ_VIEWS = {
    "zz_rsp": _deferred("ZZ", "zz_rsp", deductible=True, penalized=True),
    "zz_rif": _deferred("ZZ", "zz_rif", deductible=False),
    "zz_tfsa": AccountTreatment(
        "ZZ",
        "zz_tfsa",
        ("tax_free_basis", "tax_free_earnings"),
        contribution_deductible=False,
        growth_taxed_annually=False,
        withdrawal=_TAX_FREE,
    ),
}
_ZY_VIEWS = {
    "zy_rrsp": _deferred("ZY", "zy_rrsp", deductible=True),
    "zy_spousal_rrsp": _deferred("ZY", "zy_spousal_rrsp", deductible=True),
    "zz_rsp": _deferred("ZY", "zz_rsp", deductible=False),
    "zz_rif": _deferred("ZY", "zz_rif", deductible=False),
}


def zz_treatment(kind, person, year: int) -> "AccountTreatment | None":
    """ZZ's view of ``kind`` (see the module docstring), or None."""
    return _ZZ_VIEWS.get(kind.code)


def zy_treatment(kind, person, year: int) -> "AccountTreatment | None":
    """ZY's view of ``kind`` (see the module docstring), or None."""
    return _ZY_VIEWS.get(kind.code)
