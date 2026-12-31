# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The standard deduction of a U.S. citizen whose spouse is a non-resident alien: a joint return is not open to them (IRC
§6013(a)(1)), so they have the one of a separate return (§63(c)(2)(C), "in any other case"), not a couple's."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.tax.federal import FilingStatus, get_federal_standard_deduction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config


class TestTheStandardDeduction(unittest.TestCase):
    def test_it_is_that_of_a_separate_return(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2026, seed=1, config=stub_fx_config())
        family = Family(model)
        sam = Person(family, "Sam", 50, 67, Spending(model, 0), country="ZY", citizenships=["US"], birth="1976-01")
        kim = Person(family, "Kim", 50, 67, Spending(model, 0), country="ZY", citizenships=["ZY"], birth="1976-01")
        BankAccount(sam, company="ZY Bank", balance=500_000, interest_pct=0.0)
        Job(sam, company="ZY Works", role="R", salary=Salary(model, base_annual=1_000_000))
        sam.get_married(kim)
        model.run()
        filed = model.tax_returns[(2026, sam.unique_id)]
        self.assertEqual(filed.filing_status, FilingStatus.MARRIED_FILING_SEPARATELY.name)
        separate, joint = (
            get_federal_standard_deduction(status, model.config_for_year(2026))
            for status in (FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.MARRIED_FILING_JOINTLY)
        )
        self.assertEqual(filed.standard_deduction, separate)
        self.assertEqual(joint, 2 * separate)


if __name__ == "__main__":
    unittest.main()
