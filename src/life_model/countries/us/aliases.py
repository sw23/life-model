# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. alias table: the legacy U.S. spellings on the neutral classes (``Country.aliases``).

Each name reads U.S. state, so the neutral classes hold none of it:

* ``Person``: the U.S. record's attributes (``filing_status``, ``agi_history``, the carryforwards, ...), read and
  written through :func:`~life_model.countries.us.profile.us_profile`;
* ``PaymentUnit``: the U.S. return's lines and methods (``agi()``, ``get_income_taxes_due()``, ``state``, ...), read
  from the unit's U.S. filing unit (:class:`~life_model.countries.us.filing_unit.USFilingUnit`);
* ``IncomeLedger``: the U.S. groupings of a person's income (``ordinary_taxable``, ``fica_wages``, ...,
  :mod:`life_model.countries.us.income_rules`);
* ``Person``, ``Family`` and ``PaymentUnit``: the U.S. return helpers and the waterfall's U.S. draws
  (``itemized_deductions()``, ``agi()``, ``withdraw_from_pretax_401ks()``, ``family.filing_status``, ...,
  :mod:`life_model.countries.us.person_rules`);
* ``LifeModel``, ``YearContext`` and ``FinancialConfig``: the U.S. config tree (``model.config``,
  ``model.config_for_year(year)``, ``model.year_config``, ``model.tax_params_for_year(year)``, ``ctx.config``,
  ``config.tax_year(year)``, :mod:`life_model.countries.us.tree`);
* ``Dependent``: whether a qualifying relative makes the supporter a head of household
  (``qualifies_for_head_of_household``, IRC §2(b));
* ``Mortgage``: the balance the U.S. grandfathers under the $1,000,000 limit (``grandfathered_cap``,
  ``grandfathered_cap_for("US")``); ``Person``: ``estate_exemption_used``, the U.S. record's.

They are permanent legacy spellings (documented in ``docs/countries.md``). Code in the U.S. pack reads the profile,
the filing unit and the functions directly; code outside it uses the neutral API.
"""

from typing import TYPE_CHECKING, Any

from ...people.country_profile import Alias, AliasTable
from ...tax.income import IncomeLedger
from .income_rules import (
    add_deduction,
    ledger_fica_wages,
    ledger_net_investment_income,
    ledger_ordinary_taxable,
    ledger_preferential_income,
    ledger_retirement_income,
    ledger_self_employment_income,
    ledger_social_security_benefits,
    ledger_tax_exempt_interest,
    ledger_taxable_social_security,
    ledger_wages,
    set_taxable_social_security,
    totals_by_type_and_month,
)
from .person_rules import (
    _charge_early_withdrawal_penalty,
    _pretax_draw_sources,
    _pretax_sources,
    _spouse_itemizes_separately,
    agi,
    charitable_deductions,
    deduct_from_pretax_401ks,
    deduct_from_roth_401ks,
    deduct_from_roth_iras,
    early_withdrawal_penalty,
    elective_deferrals_ytd,
    family_combined_taxable_income,
    family_federal_deductions,
    family_filing_status,
    family_total_itemized_deductions,
    family_withdraw_from_pretax_401ks,
    federal_deductions,
    federal_deductions_with_state_tax,
    fica_wages,
    get_income_taxes_due,
    ira_contributions_ytd,
    itemized_deduction_components,
    itemized_deductions,
    medical_expense_deduction,
    medical_expense_deduction_with,
    preferential_income,
    pretax_account_balance,
    pretax_taxable_capacity,
    prospective_penalty,
    prospective_taxable,
    record_401k_elective_deferral,
    reimburse_medical_from_hsas,
    remaining_401k_elective_room,
    salt_paid,
    standard_deduction,
    taxable_income,
    total_itemized_deductions,
    total_itemized_deductions_with,
    unit_withdraw_from_pretax_401ks,
    unit_withdraw_from_pretax_accounts,
    unreimbursed_medical_expenses,
    withdraw_from_after_tax_401ks,
    withdraw_from_hsas,
    withdraw_from_pretax_401ks,
    withdraw_from_pretax_accounts,
    withdraw_from_roth_401ks,
    withdraw_from_roth_iras,
    withdraw_from_traditional_iras,
    withdraw_tax_free_from_roth_iras,
)
from .property import mortgage_grandfathered_cap, set_mortgage_grandfathered_cap
from .services import pay_bills, person_payment_service, person_tax_service, set_payment_service, set_tax_service
from .tax.household import qualifies_for_head_of_household
from .tree import (
    config_for_year,
    config_tax_year,
    context_config,
    model_config,
    set_model_config,
    tax_params_for_year,
    year_config,
)

if TYPE_CHECKING:
    from ...people.payment_unit import PaymentUnit

__all__ = ["US_ALIASES"]

#: The ``Person`` names over the U.S. record (:class:`~life_model.countries.us.profile.USProfile`).
PROFILE_NAMES = (
    "filing_status",
    "estimated_payments",
    "tax_payments",
    "taxes_owed",
    "tax_refund_due",
    "agi_history",
    "tax_returns",
    "charitable_carryforwards",
    "charitable_property_carryforwards",
    "capital_loss_carryforward",
    "retirement_distribution_history",
    "amt_credit_carryforward",
    "estate_exemption_used",
    "roth_conversions_ytd",
    "hsa_medical_reimbursed",
)

#: The ``PaymentUnit`` names over the U.S. filing unit's properties.
FILING_UNIT_PROPERTIES = (
    "filing_status",
    "taxable_income",
    "preferential_income",
    "net_investment_income",
    "total_itemized_deductions",
    "federal_deductions",
    "num_qualifying_children",
)

#: The ``PaymentUnit`` names over the U.S. filing unit's methods.
FILING_UNIT_METHODS = (
    "federal_deductions_combined",
    "charitable",
    "salt_deduction",
    "itemized_components",
    "agi",
    "state_income_tax_due",
    "taxable_social_security",
    "get_income_taxes_due",
    "projected_taxes",
    "projected_tax_for_estimates",
    "_apply_capital_loss_netting",
)


def care_medicaid_paid_this_year(care: Any) -> float:
    """Care cost Medicaid (the residence country's means-tested program) paid this year (``program_paid_this_year``)."""
    return care.program_paid_this_year


def set_care_medicaid_paid_this_year(care: Any, amount: float) -> None:
    care.program_paid_this_year = amount


def care_medicaid_eligible(care: Any) -> bool:
    """Whether Medicaid (the residence country's means-tested program) would pay this month
    (``LongTermCare.program_eligible``)."""
    return care.program_eligible()


def unit_state(unit: "PaymentUnit") -> "str | None":
    """The head's U.S. state, which the U.S. return files in (``USFilingUnit.state``; None while the head lives
    outside the U.S.)."""
    return unit.members[0].state


#: The ``Person`` properties that are U.S. functions of the person (:mod:`~life_model.countries.us.person_rules`),
#: each under its own name.
PERSON_PROPERTIES = (
    charitable_deductions,
    unreimbursed_medical_expenses,
    medical_expense_deduction,
    total_itemized_deductions,
    federal_deductions,
    standard_deduction,
    elective_deferrals_ytd,
    ira_contributions_ytd,
    taxable_income,
    preferential_income,
    fica_wages,
    pretax_account_balance,
    pretax_taxable_capacity,
)

#: The ``Person`` methods that are U.S. functions of the person, each under its own name.
PERSON_METHODS = (
    reimburse_medical_from_hsas,
    medical_expense_deduction_with,
    salt_paid,
    itemized_deductions,
    itemized_deduction_components,
    total_itemized_deductions_with,
    federal_deductions_with_state_tax,
    agi,
    get_income_taxes_due,
    _spouse_itemizes_separately,
    remaining_401k_elective_room,
    record_401k_elective_deferral,
    deduct_from_pretax_401ks,
    deduct_from_roth_401ks,
    deduct_from_roth_iras,
    withdraw_tax_free_from_roth_iras,
    withdraw_from_pretax_401ks,
    withdraw_from_after_tax_401ks,
    withdraw_from_roth_401ks,
    withdraw_from_traditional_iras,
    withdraw_from_roth_iras,
    withdraw_from_hsas,
    withdraw_from_pretax_accounts,
    prospective_taxable,
    prospective_penalty,
    early_withdrawal_penalty,
    _charge_early_withdrawal_penalty,
    _pretax_sources,
    _pretax_draw_sources,
)


def social_security_claim(person: Any) -> Any:
    """The person's Social Security agent (``person.public_pension("social_security")``), or None."""
    return person.public_pension_claims.get("social_security")


def set_social_security_claim(person: Any, claim: Any) -> None:
    if claim is None:
        person.public_pension_claims.pop("social_security", None)
    else:
        person.public_pension_claims["social_security"] = claim


def _person() -> dict[str, Alias]:
    aliases = {name: Alias.profile(name) for name in PROFILE_NAMES}
    aliases.update({function.__name__: Alias.function(function) for function in PERSON_PROPERTIES})
    aliases.update({function.__name__: Alias.function(function, method=True) for function in PERSON_METHODS})
    aliases["social_security"] = Alias.function(social_security_claim, setter=set_social_security_claim)
    aliases["tax_service"] = Alias.function(person_tax_service, setter=set_tax_service)
    aliases["payment_service"] = Alias.function(person_payment_service, setter=set_payment_service)
    aliases["pay_bills"] = Alias.function(pay_bills, method=True)
    return aliases


def _family() -> dict[str, Alias]:
    return {
        "filing_status": Alias.function(family_filing_status),
        "combined_taxable_income": Alias.function(family_combined_taxable_income),
        "federal_deductions": Alias.function(family_federal_deductions),
        "total_itemized_deductions": Alias.function(family_total_itemized_deductions),
        "withdraw_from_pretax_401ks": Alias.function(family_withdraw_from_pretax_401ks, method=True),
    }


def _payment_unit() -> dict[str, Alias]:
    aliases = {"state": Alias.function(unit_state)}
    aliases.update({name: Alias.filing_unit(name) for name in FILING_UNIT_PROPERTIES})
    aliases.update({name: Alias.filing_unit(name, method=True) for name in FILING_UNIT_METHODS})
    aliases["withdraw_from_pretax_401ks"] = Alias.function(unit_withdraw_from_pretax_401ks, method=True)
    aliases["withdraw_from_pretax_accounts"] = Alias.function(unit_withdraw_from_pretax_accounts, method=True)
    return aliases


def _income_ledger() -> dict[str, Alias]:
    return {
        "ordinary_taxable": Alias.function(ledger_ordinary_taxable),
        "preferential_income": Alias.function(ledger_preferential_income),
        "net_investment_income": Alias.function(ledger_net_investment_income),
        "tax_exempt_interest": Alias.function(ledger_tax_exempt_interest),
        "fica_wages": Alias.function(ledger_fica_wages),
        "self_employment_income": Alias.function(ledger_self_employment_income),
        "retirement_income": Alias.function(ledger_retirement_income),
        "wages": Alias.function(ledger_wages),
        "social_security_benefits": Alias.function(ledger_social_security_benefits),
        "taxable_social_security": Alias.function(ledger_taxable_social_security),
        "set_taxable_social_security": Alias.function(set_taxable_social_security, method=True),
        "add_deduction": Alias.function(add_deduction, method=True),
        "usd_entries": Alias.function(IncomeLedger.legacy_entries, method=True),
        "totals_by_type_and_month": Alias.function(totals_by_type_and_month, method=True),
    }


def _long_term_care() -> dict[str, Alias]:
    return {
        "medicaid_paid_this_year": Alias.function(
            care_medicaid_paid_this_year, setter=set_care_medicaid_paid_this_year
        ),
        "medicaid_eligible": Alias.function(care_medicaid_eligible, method=True),
    }


def _life_model() -> dict[str, Alias]:
    return {
        "config": Alias.function(model_config, setter=set_model_config),
        "config_for_year": Alias.function(config_for_year, method=True),
        "year_config": Alias.function(year_config),
        "tax_params_for_year": Alias.function(tax_params_for_year, method=True),
    }


#: The U.S. pack's alias table.
US_ALIASES = AliasTable(
    {
        "Person": _person(),
        "Family": _family(),
        "PaymentUnit": _payment_unit(),
        "IncomeLedger": _income_ledger(),
        "LongTermCare": _long_term_care(),
        "LifeModel": _life_model(),
        "YearContext": {"config": Alias.function(context_config)},
        "FinancialConfig": {"tax_year": Alias.function(config_tax_year, method=True)},
        "Dependent": {"qualifies_for_head_of_household": Alias.function(qualifies_for_head_of_household)},
        "Mortgage": {
            "grandfathered_cap": Alias.function(mortgage_grandfathered_cap, setter=set_mortgage_grandfathered_cap)
        },
    }
)
