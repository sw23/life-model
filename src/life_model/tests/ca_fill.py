# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test-only fills of Canadian features, with stub numbers.

:func:`fill` marks features done and swaps in a part for each, on the real CA pack, until a test cleans up. The
stub parts here tax every dollar of income at a flat rate: :data:`STUB_FEDERAL_PCT` federally and
:data:`STUB_ONTARIO_PCT` in Ontario. They are obviously not Canadian law; they exist to prove the wiring (the
validator lets a filled feature through, the tax system calls the part, the result is settled and paid).

:data:`MINIMAL_SPEC` is the smallest household the fills run: a retired Ontario resident with a 24,000 CAD pension,
a bank account paying no interest and 12,000 CAD of spending, for 2026. Its features are :data:`MINIMAL_FEATURES`
(the pension's payer withholding is the ``payroll`` feature's; the stub withholds nothing).
"""

import unittest
from dataclasses import replace
from unittest import mock

from ..countries.ca import features
from ..countries.ca.returns import TaxPart
from ..countries.ca.tax_system import CATaxSystem

__all__ = [
    "MINIMAL_FEATURES",
    "MINIMAL_SPEC",
    "STUB_FEDERAL_PCT",
    "STUB_ONTARIO_PCT",
    "fill",
    "stub_federal_tax",
    "stub_ontario_tax",
]

#: The stub federal and Ontario rates, percent of all income.
STUB_FEDERAL_PCT = 10.0
STUB_ONTARIO_PCT = 5.0


def stub_federal_tax(self, member, year, income, inputs) -> TaxPart:
    """A stub federal part: :data:`STUB_FEDERAL_PCT` of all income, reported on two T1 lines."""
    taxable = income.total()
    tax = taxable * STUB_FEDERAL_PCT / 100
    return TaxPart(tax=tax, marginal_rate=STUB_FEDERAL_PCT, lines={"T1:26000": taxable, "T1:42000": tax})


def stub_household_pass(self, units, year, inputs):
    """A stub household pass: no interactions between a couple's returns."""
    return


def stub_ontario_tax(self, member, year, income, federal, inputs) -> TaxPart:
    """A stub Ontario part: :data:`STUB_ONTARIO_PCT` of all income."""
    tax = income.total() * STUB_ONTARIO_PCT / 100
    return TaxPart(tax=tax, marginal_rate=STUB_ONTARIO_PCT, lines={"ON428:ontario_tax": tax})


def stub_gst_credit(self, units, year, household) -> list:
    """A stub GST/HST credit: none."""
    return []


def stub_payment_withholding(self, payer, person, amount, category) -> list:
    """A stub payer's withholding: none."""
    return []


#: The stub parts by feature: the :class:`CATaxSystem` method of the same name, or ``{method name: part}``.
STUB_PARTS = {
    "federal_tax": {"federal_tax": stub_federal_tax, "household_pass": stub_household_pass},
    "ontario_tax": stub_ontario_tax,
    "gst_credit": stub_gst_credit,
    "payroll": {"payment_withholding": stub_payment_withholding},
}


def fill(case: unittest.TestCase, *codes: str, **parts) -> None:
    """Mark ``codes`` (and every feature in ``parts``) done until ``case`` cleans up, and make each part in
    ``parts`` (feature -> a :class:`CATaxSystem` method) that feature's method; a code without a part gets its
    :data:`STUB_PARTS` stub when there is one."""
    done = set(codes) | set(parts)
    for code in done:
        features.feature(code)  # a KeyError names an unknown feature
    replaced = tuple(replace(f, status=features.DONE) if f.code in done else f for f in features.FEATURES)
    patcher = mock.patch.object(features, "FEATURES", replaced)
    patcher.start()
    case.addCleanup(patcher.stop)
    for code in done:
        method = parts.get(code, STUB_PARTS.get(code))
        methods = method if isinstance(method, dict) else {code: method} if method is not None else {}
        for name, part in methods.items():
            patcher = mock.patch.object(CATaxSystem, name, part)
            patcher.start()
            case.addCleanup(patcher.stop)


#: The features :data:`MINIMAL_SPEC` needs.
MINIMAL_FEATURES = ("federal_tax", "ontario_tax", "gst_credit", "payroll")

MINIMAL_SPEC = """
meta: {name: ca-minimal, start_year: 2026, end_year: 2026, default_country: CA, accepted_warnings: [zero_growth, public_pension_not_claimed]}
people:
  - id: rae
    name: Rae
    age: 70
    birth: '1956-01'
    retirement_age: 65
    residency: [{country: CA, province: 'ON'}]
    spending: {amount_annual: 12000, growth_pct: 0}
    accounts:
      - {kind: bank, id: bank, company: Lakeshore Bank, balance: 50000, interest_pct: 0}
      - {kind: pension, id: pension, company: Lakeshore Co, vesting_years: 0, benefit_annual: 24000, start_age: 65}
"""
