# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two spouses who each inherited a pre-tax account from the same person, and one of them dies: the survivor then has both
accounts on one Form 8606 (accounts inherited from one person are figured together: Form 8606 instructions, "More than one Form
8606 required"; Pub. 590-B, "IRA with basis"), after the late spouse's own form, which has theirs alone.

Worksheet: Kim has 100,000 from Pat with 40,000 of after-tax money, Lee 50,000 with 10,000, and nothing grows. In January 2026
each account pays a tenth, 10,000 and 5,000. Lee dies in July.

* Lee's form: 10,000 / (45,000 + 5,000) = 0.2, so 1,000 of the 5,000 is not taxed, and 9,000 of basis is left.
* Kim's form: (40,000 + 9,000) / (90,000 + 45,000 + 10,000) = 0.337931, so 3,379.31 of the 10,000 is not taxed.
* On the joint return: 15,000 - 1,000 - 3,379.31 = 10,620.69 taxed. 45,620.69 of basis is left in the 135,000."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.profile import us_profile
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .spec_helpers import fixture_config


class TestTheTwoForms(unittest.TestCase):
    def test_the_late_spouses_comes_first(self):
        for first in ("Kim", "Lee"):
            with self.subTest(first=first):
                model = LifeModel(start_year=2026, end_year=2026, config=fixture_config(), checks="strict")
                family = Family(model)
                kim, lee = (Person(family, name, 50, 67, Spending(model, 0)) for name in ("Kim", "Lee"))
                for person in (kim, lee):
                    BankAccount(person, company="Bank", balance=50_000, interest_pct=0)
                accounts = [
                    InheritedPretaxAccount(who, balance, "Pat", basis=basis, first_year=2026, growth_pct=0)
                    for who, balance, basis in ((kim, 100_000, 40_000), (lee, 50_000, 10_000))
                ]
                (kim if first == "Kim" else lee).get_married(lee if first == "Kim" else kim)
                LifeEvents(model, [LifeEvent(2026, "death", lee.die, month=7)])
                model.run()
                (filed,) = model.tax_returns.values()
                self.assertAlmostEqual(filed.ira_distributions_gross, 15_000)
                self.assertAlmostEqual(filed.ira_distributions_taxable, 10_620.69, places=2)
                years = [us_profile(lee).ira_year, us_profile(kim).last_ira_year[1]]
                recovered = [form.recovered for year in years for form in year.inherited.values()]
                self.assertEqual([round(amount, 2) for amount in recovered], [1_000, 3_379.31])
                self.assertAlmostEqual(sum(account.basis for account in accounts), 45_620.69, places=2)


if __name__ == "__main__":
    unittest.main()
