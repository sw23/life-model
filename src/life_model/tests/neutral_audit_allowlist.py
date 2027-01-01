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
    ("debt/student_loan.py", "StudentLoan", "config", "model.config", 1, "a product rule the U.S. tax system reads: the Repayment Assistance Plan"),
)
# fmt: on

#: Names in a pack's alias table that neutral classes also define for themselves, so the Tier B scan cannot tell a
#: neutral use from the legacy spelling by the name alone: ``{name: reason}``. Each must be an alias name that a neutral
#: class defines (the audit checks both).
TIER_B_SHARED = {
    "estimated_payments": "HouseholdSpec.estimated_payments, the spec's list; the person's spelling is the pack's alias",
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
