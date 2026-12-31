# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The TFSA and RRSP dollar limits of the years after the last published one."""

import unittest

from ..countries.ca.config import CAConfigModel

LAW = CAConfigModel.load_defaults()
#: The upper limit of the first federal bracket for 2009 (Budget 2009, Annex 5), indexed since like the TFSA's 5,000.
FIRST_BRACKET_2009 = 40726


def tfsa(year: int, factor: float = 1.0) -> float:
    return LAW.for_year(year, factor).this_year.accounts.tfsa.annual_limit


def rrsp(year: int, factor: float = 1.0) -> float:
    return LAW.for_year(year, factor).this_year.accounts.rrsp.dollar_limit


class TestTheTFSALimit(unittest.TestCase):
    """Income Tax Act, s.207.01(1), "TFSA dollar limit": 5,000 adjusted for each year after 2009 as section 117.1 does, and then
    rounded to the nearest 500 (up when equidistant)."""

    def test_the_amount_before_rounding_is_5000_indexed_since_2009(self):
        for year in (2026, 2027):
            with self.subTest(year=year):
                law = LAW.tax_years[year]
                indexed = 5000 * law.federal.brackets[0][1] / FIRST_BRACKET_2009
                self.assertAlmostEqual(law.accounts.tfsa.annual_limit_before_rounding, indexed, delta=0.5)
                self.assertEqual(int(indexed / 500 + 0.5) * 500, law.accounts.tfsa.annual_limit)

    def test_a_later_years_limit_is_rounded_once(self):
        # 7,372 x 1.04 = 7,667 (from the rounded 7,500 it would be 7,800, so 8,000).
        self.assertEqual(tfsa(2029, 1.04), 7500)
        # 7,750 / 7,372 = 1.0513.
        self.assertEqual(tfsa(2030, 1.051), 7500)
        self.assertEqual(tfsa(2030, 1.0514), 8000)

    def test_a_limit_patched_by_a_scenario_is_projected_from_itself(self):
        tables = dict(LAW.tax_years)
        accounts = tables[2027].accounts
        patched = accounts.model_copy(update={"tfsa": accounts.tfsa.model_copy(update={"annual_limit": 10000})})
        tables[2027] = tables[2027].model_copy(update={"accounts": patched})
        law = LAW.model_copy(update={"tax_years": tables})
        self.assertEqual(law.for_year(2028, 1.02).this_year.accounts.tfsa.annual_limit, 10000)
        self.assertEqual(law.for_year(2030, 1.06).this_year.accounts.tfsa.annual_limit, 10500)


class TestTheRRSPLimit(unittest.TestCase):
    """The CRA publishes the RRSP dollar limit a year ahead of the others (the money purchase limit of the year before): 36,390
    for 2028 ("MP, DB, RRSP, DPSP, ALDA, TFSA limits, YMPE and the YAMPE", page of 2026-12-01)."""

    def test_the_first_year_past_the_table_has_the_published_limit(self):
        self.assertEqual(rrsp(2027), 35390)
        for factor in (1.0, 1.02, 1.05):
            self.assertEqual(rrsp(2028, factor), 36390)

    def test_the_years_after_it_grow_from_it(self):
        # 2% a year since 2027: 36,390 x 1.02 = 37,117.8 and x 1.02^2 = 37,860.2, to the nearest 10.
        self.assertEqual(rrsp(2029, 1.02**2), 37120)
        self.assertEqual(rrsp(2030, 1.02**3), 37860)

    def patched(self, **limits):
        """The table with ``limits`` in place of 2027's."""
        tables = dict(LAW.tax_years)
        accounts = tables[2027].accounts
        accounts = accounts.model_copy(update={"rrsp": accounts.rrsp.model_copy(update=limits)})
        tables[2027] = tables[2027].model_copy(update={"accounts": accounts})
        return LAW.model_copy(update={"tax_years": tables})

    def test_a_limit_patched_by_a_scenario_is_projected_from_itself(self):
        for published in ({}, {"next_dollar_limit": None}):
            law = self.patched(dollar_limit=50000, **published)
            self.assertEqual(law.for_year(2028, 1.02).this_year.accounts.rrsp.dollar_limit, 51000)
            self.assertEqual(law.for_year(2030, 1.02**3).this_year.accounts.rrsp.dollar_limit, 53060)

    def test_a_scenario_can_give_the_next_limit_itself(self):
        for mine in ({}, {"dollar_limit": 50000}):
            law = self.patched(next_dollar_limit=60000, **mine)
            self.assertEqual(law.for_year(2028, 1.02).this_year.accounts.rrsp.dollar_limit, 60000)


if __name__ == "__main__":
    unittest.main()
