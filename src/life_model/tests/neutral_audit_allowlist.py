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
    ("account/pension.py", "Pension", "config", "model.config", 1, "reads the U.S. Simplified Method tables"),
    ("account/pension.py", "Pension", "import", "life_model.account.job401k", 1, "uses a U.S. account class"),
    ("account/pension.py", "Pension", "import", "life_model.account.traditional_IRA", 1, "uses a U.S. account class"),
    ("account/roth_IRA.py", "<module>", "import", "life_model.countries.us.agents.roth_ira", 1, "an alias module: the legacy import path"),
    ("account/traditional_IRA.py", "<module>", "import", "life_model.countries.us.agents.traditional_ira", 1, "an alias module: the legacy import path"),
    ("api.py", "load_actuals", "import", "life_model.countries.us.reconcile.actuals", 1, "reconciles with the U.S. forms"),
    ("backtest.py", "realized_paths", "literal", "USD", 1, "the realized series are in dollars"),
    ("backtest.py", "realized_series", "literal", "USD", 1, "the realized series are in dollars"),
    ("backtest.py", "realized_series_by_currency", "literal", "USD", 1, "the realized series are in dollars"),
    ("base_classes.py", "__getattr__", "import", "life_model.countries.us.agents.base", 1, "lazy legacy re-export of the U.S. account bases"),
    ("config/financial_config.py", "<module>", "import", "life_model.tax.federal", 1, "uses the U.S. return engine"),
    ("config/financial_config.py", "FinancialConfig", "config", "tax_year", 1, "reads the U.S. year table"),
    ("config/models.py", "__getattr__", "import", "life_model.countries.us.config", 1, "lazy legacy re-export of the U.S. config models"),
    ("debt/student_loan.py", "StudentLoan", "config", "model.config", 2, "reads the U.S. config tree"),
    ("dependents/__init__.py", "__getattr__", "import", "life_model.countries.us.agents.plan529", 1, "a lazy legacy re-export"),
    ("dependents/dependent.py", "Dependent", "config", "tax_params_for_year", 1, "reads the U.S. tax parameters"),
    ("dependents/plan529.py", "<module>", "import", "life_model.countries.us.agents.plan529", 1, "an alias module: the legacy import path"),
    ("estate/trust.py", "Trust", "config", "tax_params_for_year", 1, "reads the U.S. tax parameters"),
    ("healthcare/__init__.py", "__getattr__", "import", "life_model.countries.us.agents.medicare", 1, "a lazy legacy re-export"),
    ("healthcare/medicare.py", "<module>", "import", "life_model.countries.us.agents.medicare", 1, "an alias module: the legacy import path"),
    ("housing/home.py", "Home", "config", "model.config", 1, "reads the U.S. mortgage insurance keys"),
    ("housing/home.py", "Mortgage", "config", "config.tax", 1, "reads the U.S. tax section"),
    ("housing/home.py", "__getattr__", "import", "life_model.countries.us.person_rules", 1, "a lazy legacy re-export"),
    ("insurance/social_security.py", "<module>", "import", "life_model.countries.us.agents.social_security", 1, "an alias module: the legacy import path"),
    ("invariants.py", "YearContext", "config", "config_for_year", 1, "reads the U.S. year config"),
    ("limits.py", "<module>", "import", "life_model.countries.us.accounts", 1, "an alias module: the legacy import path"),
    ("model.py", "LifeModel", "config", "config_for_year", 2, "reads the U.S. year config"),
    ("model.py", "LifeModel", "config", "model.config", 8, "reads the U.S. config tree"),
    ("model.py", "LifeModel", "config", "tax_year", 2, "reads the U.S. year table"),
    ("model.py", "LifeModel", "config", "year_config", 1, "reads the U.S. year config"),
    ("people/mortality.py", "<module>", "import", "life_model.countries.us.mortality", 1, "an alias module: the legacy import path"),
    ("people/payment_unit.py", "PaymentUnit", "config", "tax_year", 2, "reads the U.S. year table"),
    ("people/tax_unit.py", "<module>", "import", "life_model.countries.us.tax_unit", 1, "an alias module: the legacy import path"),
    ("policies.py", "__getattr__", "import", "life_model.countries.us.policies", 1, "a lazy legacy re-export"),
    ("policies.py", "_is_529", "import", "life_model.dependents.plan529", 1, "uses the 529 plan"),
    ("reconciliation.py", "<module>", "import", "life_model.countries.us.reconcile.reconciliation", 1, "an alias module: the legacy import path"),
    ("results.py", "<module>", "import", "life_model.countries.us.tax.return_record", 1, "uses the U.S. return engine"),
    ("services/payment_service.py", "<module>", "import", "life_model.countries.us.services.payment_service", 1, "an alias module: the legacy import path"),
    ("services/tax_calculation_service.py", "<module>", "import", "life_model.countries.us.services.tax_calculation_service", 1, "an alias module: the legacy import path"),
    ("spec/actuals.py", "<module>", "import", "life_model.countries.us.reconcile.actuals", 1, "an alias module: the legacy import path"),
    ("spec/builder.py", "_college_end", "import", "life_model.dependents.plan529", 1, "uses the 529 plan"),
    ("spec/builder.py", "populate_model", "config", "model.config", 1, "passes the model's config to the validator"),
    ("spec/events.py", "_change_contribution", "import", "life_model.account.job401k", 1, "uses a U.S. account class"),
    ("spec/events.py", "_stop_contribution", "import", "life_model.account.job401k", 1, "uses a U.S. account class"),
    ("spec/extract.py", "_Extractor", "config", "model.config", 1, "reads the scenario name, and the U.S. tree for a U.S. account's defaults only"),
    ("spec/extract.py", "_Extractor", "import", "life_model.account.inherited", 1, "uses a U.S. account class"),
    ("spec/extract.py", "_Extractor", "import", "life_model.tax.federal", 1, "uses the U.S. return engine"),
    ("spec/extract.py", "_withholding_spec", "import", "life_model.tax.payments", 1, "uses the U.S. return engine"),
    ("spec/schema.py", "<module>", "import", "life_model.countries.us.reconcile.actuals", 1, "the U.S. legacy-placement spec models: the filed-records field"),
    ("spec/validate.py", "_SpecChecker", "config", "tax_years", 1, "reads the U.S. year table"),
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
