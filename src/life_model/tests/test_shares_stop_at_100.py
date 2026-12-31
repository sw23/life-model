# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A share of something stops at 100 percent: the fields that say so refuse more."""

import unittest

from ..spec import schema as s

SHARES = (
    (s.Pension, "survivor_pct"),
    (s.Annuity, "survivor_pct"),
    (s.CreditCard, "spending_charged_pct"),
    (s.EmployeeStockPurchasePlan, "contribution_pct"),
    (s.MortgagePrepaymentPrivilege, "annual_limit_pct"),
)


class TestTheLimit(unittest.TestCase):
    def test_the_schema_stops_each_at_100(self):
        for model, name in SHARES:
            with self.subTest(model=model.__name__, field=name):
                limits = [m.le for m in model.model_fields[name].metadata if getattr(m, "le", None) is not None]
                self.assertEqual(set(limits), {100})


if __name__ == "__main__":
    unittest.main()
