# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The exchange rates and economy series a model needs, and the validator errors when a spec lacks them.

**The U.S. table without the U.S.** Every model builds the U.S. config each year (it carries the neutral sections),
projected past the last published U.S. year by inflation. While the model involves the U.S. that is the dollar's
inflation; a household with no U.S. connection projects it with the reporting currency's, so it runs without a USD
series. With top-level (reporting, ZZD) inflation of 3% and a USD series of 1%, three years past the table the factor
is 1.03^3 = **1.092727** for a ZZ household and 1.01^3 = **1.030301** once the U.S. is involved.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries


def _config(**economy) -> FinancialConfig:
    config = FinancialConfig()
    if economy:
        config.apply_scenario("coverage", {"economy": economy})
    return config


class TestTheUSTableWithoutTheUS(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _zz_household(self, config: FinancialConfig, years_past: int) -> LifeModel:
        last = max(config.model.tax_years)
        model = LifeModel(
            start_year=last,
            end_year=last + years_past,
            seed=1,
            checks="strict",
            config=config,
            reporting_currency="ZZD",
        )
        ann = Person(Family(model), "Ann", 40, 65, Spending(model, base_annual=24_000), country="ZZ")
        BankAccount(ann, company="ZZ Bank", balance=50_000, interest_pct=0.0)
        Job(ann, company="ZZ Local", salary=Salary(model, base_annual=60_000))
        return model

    def test_a_zz_household_reporting_in_zzd_runs_past_the_us_table(self):
        model = self._zz_household(_config(), 1)
        self.assertNotIn("USD", model.config.model.economy.currencies)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
        self.assertFalse(model.running)

    def test_the_us_table_follows_the_reporting_cpi_until_the_us_is_involved(self):
        model = self._zz_household(_config(inflation=3.0, currencies={"USD": {"inflation": 1.0}}), 3)
        last = max(model.config.model.tax_years)
        self.assertAlmostEqual(model._tax_projection_factor(last + 3), 1.03**3)
        before = model.config_for_year(last + 3)
        model.register_country("US")
        self.assertAlmostEqual(model._tax_projection_factor(last + 3), 1.01**3)
        self.assertIsNot(model.config_for_year(last + 3), before)


if __name__ == "__main__":
    unittest.main()
