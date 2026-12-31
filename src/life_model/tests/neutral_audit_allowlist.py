# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The violations of the neutral audit (``test_neutral_audit``) that are still allowed.

One line per violation: ``(module, scope, kind, target, count, reason)``, where ``scope`` is the module-level function
or class the violation sits in (``<module>`` for module-level code) and ``count`` how many times it occurs there. The
list only shrinks: a violation not listed here fails the audit, and so does a line that no longer matches what the
code holds. When a change removes a violation, lower its count or delete its line.
"""

# fmt: off
ALLOWLIST = (
    ("__init__.py", "__getattr__", "import", "life_model.countries.us.tax.federal", 1, "a lazy legacy re-export"),
    ("account/hsa.py", "<module>", "import", "life_model.countries.us.agents.hsa", 1, "an alias module: the legacy import path"),
    ("account/inherited.py", "<module>", "import", "life_model.countries.us.agents.inherited", 1, "an alias module: the legacy import path"),
    ("account/job401k.py", "<module>", "import", "life_model.countries.us.agents.job401k", 1, "an alias module: the legacy import path"),
    ("account/roth_IRA.py", "<module>", "import", "life_model.countries.us.agents.roth_ira", 1, "an alias module: the legacy import path"),
    ("account/traditional_IRA.py", "<module>", "import", "life_model.countries.us.agents.traditional_ira", 1, "an alias module: the legacy import path"),
    ("base_classes.py", "__getattr__", "import", "life_model.countries.us.agents.base", 1, "lazy legacy re-export of the U.S. account bases"),
    ("config/financial_config.py", "__getattr__", "import", "life_model.countries.us.config", 1, "a lazy legacy re-export"),
    ("config/models.py", "__getattr__", "import", "life_model.countries.us.config", 1, "lazy legacy re-export of the U.S. config models"),
    ("debt/student_loan.py", "StudentLoan", "config", "model.config", 1, "a product rule the U.S. tax system reads: the Repayment Assistance Plan"),
    ("dependents/__init__.py", "__getattr__", "import", "life_model.countries.us.agents.plan529", 1, "a lazy legacy re-export"),
    ("dependents/plan529.py", "<module>", "import", "life_model.countries.us.agents.plan529", 1, "an alias module: the legacy import path"),
    ("healthcare/__init__.py", "__getattr__", "import", "life_model.countries.us.agents.medicare", 1, "a lazy legacy re-export"),
    ("healthcare/medicare.py", "<module>", "import", "life_model.countries.us.agents.medicare", 1, "an alias module: the legacy import path"),
    ("housing/home.py", "__getattr__", "import", "life_model.countries.us.person_rules", 1, "a lazy legacy re-export"),
    ("insurance/social_security.py", "<module>", "import", "life_model.countries.us.agents.social_security", 1, "an alias module: the legacy import path"),
    ("limits.py", "<module>", "import", "life_model.countries.us.accounts", 1, "an alias module: the legacy import path"),
    ("people/mortality.py", "<module>", "import", "life_model.countries.us.mortality", 1, "an alias module: the legacy import path"),
    ("people/tax_unit.py", "<module>", "import", "life_model.countries.us.tax_unit", 1, "an alias module: the legacy import path"),
    ("policies.py", "__getattr__", "import", "life_model.countries.us.policies", 1, "a lazy legacy re-export"),
    ("reconciliation.py", "<module>", "import", "life_model.countries.us.reconcile.reconciliation", 1, "an alias module: the legacy import path"),
    ("services/payment_service.py", "<module>", "import", "life_model.countries.us.services.payment_service", 1, "an alias module: the legacy import path"),
    ("services/tax_calculation_service.py", "<module>", "import", "life_model.countries.us.services.tax_calculation_service", 1, "an alias module: the legacy import path"),
    ("tax/amt.py", "<module>", "import", "life_model.countries.us.tax.amt", 1, "an alias module: the legacy import path"),
    ("tax/credits.py", "<module>", "import", "life_model.countries.us.tax.credits", 1, "an alias module: the legacy import path"),
    ("tax/deductions.py", "<module>", "import", "life_model.countries.us.tax.deductions", 1, "an alias module: the legacy import path"),
    ("tax/federal.py", "<module>", "import", "life_model.countries.us.tax.federal", 1, "an alias module: the legacy import path"),
    ("tax/fica.py", "<module>", "import", "life_model.countries.us.tax.fica", 1, "an alias module: the legacy import path"),
    ("tax/household.py", "<module>", "import", "life_model.countries.us.tax.household", 1, "an alias module: the legacy import path"),
    ("tax/income.py", "__getattr__", "import", "life_model.countries.us.income_rules", 1, "a lazy legacy re-export"),
    ("tax/payments.py", "<module>", "import", "life_model.countries.us.tax.payments", 1, "an alias module: the legacy import path"),
    ("tax/ptc.py", "<module>", "import", "life_model.countries.us.tax.ptc", 1, "an alias module: the legacy import path"),
    ("tax/qbi.py", "<module>", "import", "life_model.countries.us.tax.qbi", 1, "an alias module: the legacy import path"),
    ("tax/return_record.py", "<module>", "import", "life_model.countries.us.tax.return_record", 1, "an alias module: the legacy import path"),
    ("tax/self_employment.py", "<module>", "import", "life_model.countries.us.tax.self_employment", 1, "an alias module: the legacy import path"),
    ("tax/state.py", "<module>", "import", "life_model.countries.us.tax.state", 1, "an alias module: the legacy import path"),
    ("tax/tax.py", "<module>", "import", "life_model.countries.us.tax.tax", 1, "an alias module: the legacy import path"),
    ("work/payroll.py", "<module>", "import", "life_model.countries.us.payroll_deductions", 1, "an alias module: the legacy import path"),
)
# fmt: on

#: Names in a pack's alias table that neutral classes also define for themselves, so the Tier B scan cannot tell a
#: neutral use from the legacy spelling by the name alone: ``{name: reason}``. Each must be an alias name that a neutral
#: class defines (the audit checks both).
TIER_B_SHARED = {
    "estimated_payments": "HouseholdSpec.estimated_payments, the spec's list; the person's spelling is the pack's alias",
    "fica_wages": "IncomeEntry.fica_wages, the payroll wages of an entry; the ledger's spelling is the pack's alias",
    "pay_bills": "PaymentUnit.pay_bills, the household's payment; the person's spelling is the pack's alias",
    "social_security": "a section of the U.S. config tree; the person's spelling is the pack's alias",
    "state": "FilingUnit.state, a system's own record of a filing unit; the payment unit's spelling is the pack's alias",
    "tax_returns": "LifeModel.tax_returns and RunResult.tax_returns, every system's returns",
    "wages": "the wages field of a payroll item and of a payroll check",
}

#: The uses of a pack's alias name (Tier B) in neutral code that are still allowed: ``(module, scope, name, count,
#: reason)``, as :data:`ALLOWLIST`. The list only shrinks.
# fmt: off
TIER_B_ALLOWLIST = (
    ("config/financial_config.py", "FinancialConfig", "standard_deduction", 1, "the tree's own config field, read by the container's legacy helper"),
)
# fmt: on
