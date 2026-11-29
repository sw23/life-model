# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How the United States taxes its own account kinds (Plan 38-D1): ``USTaxSystem.treatment(kind, person, year)``.

A treatment says whether contributions are deductible, whether growth is taxed each year, how a withdrawal's basis
and earnings are taxed (with the qualification test), and the additional tax on an early or non-qualified
withdrawal. The penalties of the U.S. classes are these treatments' :meth:`~AccountTreatment.penalty`:

* pre-tax money (401(k), traditional IRA): IRC §72(t), the configured rate before the federal retirement age
  (59.5); exceptions (age-55 separation, SEPP, disability) are not modeled;
* Roth IRA earnings and young conversions: the same additional tax, before 59.5;
* HSA non-medical distributions: IRC §223(f)(4), 20% before 65;
* 529 non-qualified earnings: IRC §529(c)(6), 10% at any age;
* inherited pre-tax money: none (the death exception).

``TaxTreatment`` (``PRETAX``, ``ROTH``, ``HSA``) stays as the U.S. classes' convenience; :data:`BY_TAX_TREATMENT`
maps it to these treatments. Foreign kinds' U.S. treatment is Plan 40.
"""

from typing import Any

from ...tax_system import EXEMPT, ORDINARY, AccountTreatment, WithdrawalTax
from .accounts import federal_retirement_age

__all__ = [
    "BY_TAX_TREATMENT",
    "HSA_TREATMENT",
    "INHERITED_PRETAX_TREATMENT",
    "PLAN_529_TREATMENT",
    "PRETAX_401K_TREATMENT",
    "ROTH_IRA_TREATMENT",
    "TRADITIONAL_IRA_TREATMENT",
    "US_TREATMENTS",
    "early_distribution_penalty",
    "hsa_non_medical_penalty",
    "plan_529_penalty",
    "roth_ira_penalty",
    "us_treatment",
]


def early_distribution_penalty(amount: float, person: Any, year: int | None = None) -> float:
    """Additional tax a pre-tax distribution of ``amount`` would incur at ``person``'s exact age now.

    IRC §72(t): distributions before the federal retirement age (59.5) carry the configured
    additional tax. Exceptions (age-55 separation, SEPP, disability, ...) are not modeled.
    """
    config = person.model.config
    if amount <= 0 or person.age_years_fractional >= federal_retirement_age(config):
        return 0.0
    return amount * config.retirement.early_withdrawal_penalty_rate / 100


def roth_qualified(person: Any, year: int | None = None) -> bool:
    """Whether a Roth IRA distribution is qualified now (exact age 59.5; the five-year rule is not modeled)."""
    return person.age_years_fractional >= federal_retirement_age(person.model.config)


def roth_ira_penalty(amount: float, person: Any, year: int | None = None) -> float:
    """The additional tax on ``amount`` of Roth IRA earnings (or of a young conversion's taxable part) taken before
    59.5 (IRC §72(t), §408A(d)(3)(F))."""
    if roth_qualified(person, year):
        return 0.0
    return amount * (person.model.config.retirement.early_withdrawal_penalty_rate / 100)


def hsa_non_medical_penalty(amount: float, person: Any, year: int | None = None) -> float:
    """The 20% additional tax on a non-medical HSA distribution before 65 (IRC §223(f)(4))."""
    hsa_config = person.model.config.accounts.hsa
    if person.age_years_fractional >= hsa_config.non_medical_penalty_age:
        return 0.0
    return amount * hsa_config.non_medical_penalty_rate / 100


def plan_529_penalty(amount: float, person: Any, year: int | None = None) -> float:
    """The 10% additional tax on the earnings of a non-qualified 529 withdrawal (IRC §529(c)(6))."""
    return amount * (person.model.config.accounts.plan_529.qualified_expense_penalty / 100)


_PRETAX_WITHDRAWAL = WithdrawalTax(basis=EXEMPT, earnings=ORDINARY)

#: A traditional IRA: deductible (phased out at settlement for a covered worker), deferred, §72(t) before 59.5.
TRADITIONAL_IRA_TREATMENT = AccountTreatment(
    system="US",
    kind="traditional_ira",
    treatment_classes=("tax_deferred",),
    contribution_deductible=True,
    growth_taxed_annually=False,
    withdrawal=_PRETAX_WITHDRAWAL,
    penalty_rule=early_distribution_penalty,
)
#: A 401(k), as its pre-tax bucket: deferred, §72(t) before 59.5. Its Roth bucket's earnings carry the same penalty
#: (``Job401kAccount.distribute_roth``); 38.2 classifies the buckets separately.
PRETAX_401K_TREATMENT = AccountTreatment(
    system="US",
    kind="401k",
    treatment_classes=("tax_deferred",),
    contribution_deductible=True,
    growth_taxed_annually=False,
    withdrawal=_PRETAX_WITHDRAWAL,
    penalty_rule=early_distribution_penalty,
)
#: A Roth IRA: not deductible; contributions come out tax-free, earnings are ordinary income plus the additional tax
#: before 59.5 and tax-free from 59.5.
ROTH_IRA_TREATMENT = AccountTreatment(
    system="US",
    kind="roth_ira",
    treatment_classes=("tax_free_basis", "tax_free_earnings"),
    contribution_deductible=False,
    growth_taxed_annually=False,
    withdrawal=WithdrawalTax(basis=EXEMPT, earnings=ORDINARY, qualified=roth_qualified, qualified_earnings=EXEMPT),
    penalty_rule=roth_ira_penalty,
)
#: An HSA, as the waterfall draws it (non-medical): deductible, and every distribution ordinary income plus 20%
#: before 65. A qualified medical distribution is tax-free (``withdraw_medical``).
HSA_TREATMENT = AccountTreatment(
    system="US",
    kind="hsa",
    treatment_classes=("tax_deferred",),
    contribution_deductible=True,
    growth_taxed_annually=False,
    withdrawal=WithdrawalTax(basis=ORDINARY, earnings=ORDINARY),
    penalty_rule=hsa_non_medical_penalty,
)
#: A 529 plan: not federally deductible; a non-qualified withdrawal's earnings are ordinary income plus 10%. Not a
#: household waterfall source.
PLAN_529_TREATMENT = AccountTreatment(
    system="US",
    kind="529",
    treatment_classes=(),
    contribution_deductible=False,
    growth_taxed_annually=False,
    withdrawal=WithdrawalTax(basis=EXEMPT, earnings=ORDINARY),
    penalty_rule=plan_529_penalty,
)
#: Inherited pre-tax money: each distribution is ordinary income, with no additional tax (the death exception).
INHERITED_PRETAX_TREATMENT = AccountTreatment(
    system="US",
    kind="inherited_pretax",
    treatment_classes=("tax_deferred",),
    contribution_deductible=False,
    growth_taxed_annually=False,
    withdrawal=_PRETAX_WITHDRAWAL,
)

#: The U.S. treatment of each U.S. kind, by code.
US_TREATMENTS: dict[str, AccountTreatment] = {
    treatment.kind: treatment
    for treatment in (
        PRETAX_401K_TREATMENT,
        TRADITIONAL_IRA_TREATMENT,
        ROTH_IRA_TREATMENT,
        HSA_TREATMENT,
        PLAN_529_TREATMENT,
        INHERITED_PRETAX_TREATMENT,
    )
}

#: ``TaxTreatment`` value -> its U.S. treatment.
BY_TAX_TREATMENT: dict[str, AccountTreatment] = {
    "pretax": TRADITIONAL_IRA_TREATMENT,
    "roth": ROTH_IRA_TREATMENT,
    "hsa": HSA_TREATMENT,
}


def us_treatment(kind: Any) -> AccountTreatment:
    """The U.S. treatment of the U.S. ``kind`` (an ``AccountKind`` or its code).

    Raises:
        NotImplementedError: a foreign kind (the U.S. treatment of foreign kinds is Plan 40).
        ValueError: an unknown U.S. kind.
    """
    code = getattr(kind, "code", kind)
    country = getattr(kind, "country", "US")
    if country != "US":
        raise NotImplementedError(f"the U.S. treatment of {country} account kinds ({code}) arrives in Plan 40")
    try:
        return US_TREATMENTS[code]
    except KeyError:
        raise ValueError(f"unknown U.S. account kind {code!r} (known: {', '.join(US_TREATMENTS)})") from None
