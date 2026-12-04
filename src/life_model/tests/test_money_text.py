# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Money in neutral text is written in its own currency: the validator's mortgage findings and a loan's term errors
(a home sale's event is checked with the stub default country's household in ``test_equal_footing``)."""

import unittest
import warnings

from ..countries import default_country_as
from ..currency import Currency, format_amount, register_currency, unregister_currency
from ..debt.terms import LoanTermsError, resolve_loan_terms
from ..spec import schema as s
from ..spec.validate import validate_spec
from .stub_countries import register_stub_countries
from .test_equal_footing import household

#: A stated payment far above the principal and interest of 240,000 at 5% over 30 years (about 1,288 a month).
MORTGAGE = {"original_amount": 240000, "rate_pct": 5.0, "term_years": 30, "payment_monthly": 2500}


class TestFormatAmount(unittest.TestCase):
    def test_a_symbol_first_currency_is_the_f_string(self):
        for value in (0.0, 1234.5, 2.5, 1_000_000.0, -5.0, -1234.567):
            for spec in (",.0f", ",.2f"):
                with self.subTest(value=value, spec=spec):
                    self.assertEqual(format_amount(value, "USD", spec), f"${value:{spec}}")
        self.assertEqual(format_amount(-5.0, "USD", ",.2f"), "$-5.00")

    def test_a_symbol_after_the_amount(self):
        register_currency(Currency("ZKR", "kr", 2, symbol_first=False), test_only=True)
        self.addCleanup(unregister_currency, "ZKR")
        self.assertEqual(format_amount(1234.5, "ZKR"), "1,234 kr")

    def test_the_default_is_the_default_country_s(self):
        register_stub_countries(self)
        with default_country_as("ZZ"):
            self.assertEqual(format_amount(1234.0), "Z$1,234")


class TestLoanTermsError(unittest.TestCase):
    def test_amounts_are_in_the_loan_s_currency(self):
        register_stub_countries(self)
        for currency, symbol in ((None, "$"), ("USD", "$"), ("ZZD", "Z$")):
            with self.subTest(currency=currency), self.assertRaises(LoanTermsError) as raised:
                resolve_loan_terms(
                    rate_pct=6.5,
                    current_balance=470376.60,
                    remaining_months=339,
                    monthly_payment=2500,
                    currency=currency,
                )
            self.assertIn(f"{symbol}2,500.00 does not pay {symbol}470,376.60 off in 339 months", str(raised.exception))


class TestMortgageFindings(unittest.TestCase):
    def _payment_finding(self, data: dict) -> str:
        data["people"][0]["housing"].append(
            {
                "kind": "home",
                "id": "old_home",
                "purchase_price": 300000,
                "value_growth_pct": 2,
                "expenses": {"property_tax_pct": 1.0, "insurance_pct": 0.5},
                "mortgage": MORTGAGE,
            }
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            findings = validate_spec(s.HouseholdSpec.model_validate(data))
        (message,) = [f.message for f in findings if f.path.endswith("mortgage.payment_monthly")]
        return message

    def test_a_us_mortgage_s_payment_finding(self):
        self.assertTrue(
            self._payment_finding(household("US")).startswith("payment $2,500/mo differs from the $1,288/mo")
        )

    def test_a_zz_mortgage_s_payment_finding_is_in_zzd(self):
        register_stub_countries(self, fragments=True)
        with default_country_as("ZZ"):
            message = self._payment_finding(household())
        self.assertTrue(message.startswith("payment Z$2,500/mo differs from the Z$1,288/mo"), message)


if __name__ == "__main__":
    unittest.main()
