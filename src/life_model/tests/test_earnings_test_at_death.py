# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Social Security earnings test of a worker's last year, and who gives the overpaid benefits back.

The excess earnings of the year of a death are figured with a whole year's exempt amount (42 U.S.C. 403(f)(3)). No later
benefit is paid on the same record until what was overpaid is recovered, from the estate or by withholding the benefits of
others on that record (42 U.S.C. 404(a)(1)(A); 20 CFR 404.502(b)).

Prices and wages are constant. Alex, born in July 1963 (full retirement age 67, July 2030), claims a primary insurance
amount of 3,000 at 63, in July 2026: 48 months early, 20% + 12 x 5/12% = 25% off, 2,250. The exempt amount of 2027 is the
fixture run's own (``earnings_test_exempt_amounts``)."""

import unittest

import life_model
from life_model.countries.us.agents.social_security import earnings_test_exempt_amounts
from life_model.tests.test_social_security_marriage import FRA_1957, _built, _checks
from life_model.tests.test_survivor_benefits import _death, _person


class TestDeathOfAWorker(unittest.TestCase):
    def _run(self, *others, death, job=120_000, end_year=2029, marriages=({"spouses": ["a", "b"]},), **alex):
        worker = _person("a", "1963-07", 63, pia=3000, job=job, **{"earnings_test": True, **alex})
        model = _built([worker, *others], end_year, _death(*death), marriages=marriages)
        model.checks = "strict"
        return model, model.run()

    def _excess(self, model, earned):
        lower, _ = earnings_test_exempt_amounts(2027, model.config, economy=model.economy)
        return int((earned - lower) / 2)

    def _survivor(self, **own):
        return _person("b", "1957-03", FRA_1957, **{"pia": 0, "spousal_benefit": False, **own})

    def test_the_survivors_checks_are_withheld_until_it_is_recovered(self):
        # Six checks of 2026 (all but the grace year's months without work) were charged in December 2026 and withheld in
        # January to June 2027. Alex dies in June 2027, after five more months at 10,000. The survivor's benefit is 82.5%
        # of 3,000.
        model, result = self._run(self._survivor(), death=(2027, 6))
        checks = _checks(result)
        self.assertFalse([key for key in checks if key[0] == "a" and key[1] == 2027 and key[2] < 6])
        paid = [checks.get(("b", year, m), 0) for year in (2027, 2028, 2029) for m in range(1, 13)][6:]
        excess = self._excess(model, sum(self._wages(result, 2027)))
        charged = min(excess, 6 * 2250)
        self.assertEqual(sum(paid), len(paid) * 2475 - charged)
        whole = charged // 2475
        self.assertEqual(paid[:whole], [0] * int(whole))
        self.assertEqual(paid[-1], 2475)

    @staticmethod
    def _wages(result, year):
        ledger = result.ledger
        kind = ledger["kind"].astype(str)
        return list(ledger[(kind == "wage") & (ledger["year"] == year)]["amount"])

    def test_nothing_is_withheld_under_the_whole_years_exempt_amount(self):
        # 4,000 a month for five months is under the year's exempt amount, though over a twelfth of it a month.
        _, result = self._run(self._survivor(), death=(2027, 6), job=48_000, end_year=2027)
        checks = _checks(result)
        self.assertEqual(checks["b", 2027, 7], 2475)

    def test_only_the_benefit_on_that_record_is_withheld(self):
        # The survivor's own 1,000 goes on; the 1,475 that Alex's record adds is withheld.
        _, result = self._run(self._survivor(pia=1000), death=(2027, 6), end_year=2027)
        checks = _checks(result)
        self.assertEqual({checks["b", 2027, m] for m in range(1, 9)}, {1000})

    def test_without_the_test_nothing_is_withheld(self):
        _, result = self._run(self._survivor(), death=(2027, 6), end_year=2027, earnings_test=False)
        self.assertEqual(_checks(result)["b", 2027, 7], 2475)

    def test_the_estate_repays_what_no_surviving_spouse_can(self):
        model, result = self._run(self._survivor(pia=1000), death=(2027, 6), end_year=2028, marriages=())
        ledger = result.ledger
        repaid = ledger[ledger["kind"].astype(str) == "benefit_repaid"]
        self.assertEqual([(y, m) for y, m in zip(repaid["year"], repaid["month"])], [(2027, 6)])
        self.assertEqual(sum(repaid["amount"]), min(6 * 2250, self._excess(model, sum(self._wages(result, 2027)))))
        # The last return has the year's benefits less the repayment (IRC §86(d)(2)(A)), at least nothing.
        checks = _checks(result)
        last = [r for (year, _), r in result.tax_returns.items() if year == 2027 and r.wages > 0]
        self.assertEqual((last[0].social_security_gross, last[0].social_security_taxable), (0, 0))
        self.assertEqual(checks["b", 2028, 1], 1000)

    def test_a_repayment_is_not_a_benefit(self):
        # Of 2027 Alex was paid nothing (all withheld) and Blake 12,000: the repayment concerns the benefits of 2026.
        model, result = self._run(self._survivor(pia=1000), death=(2027, 6), end_year=2028, marriages=())
        ledger = result.ledger
        benefits = ledger[(ledger["kind"].astype(str) == "benefit") & (ledger["year"] == 2027)]
        self.assertEqual((benefits["amount"].sum(), benefits["to_name"].isna().any()), (12_000, False))
        income = dict(zip(result.model_frame["Year"], result.model_frame["SS Income"]))
        self.assertEqual(income[2027], 12_000)
        returns = [r.social_security_gross for (year, _), r in result.tax_returns.items() if year == 2027]
        self.assertEqual(sum(returns), income[2027])
        repaid = min(6 * 2250, self._excess(model, sum(self._wages(result, 2027))))
        text = life_model.explain(result, 2027)
        self.assertIn(f"- benefit repaid: Social Security: ${repaid:,.0f}", text)
        self.assertNotIn("- benefit: ", text)

    def test_social_security_income_is_never_negative(self):
        # Alex, alone, dies in January 2028: the year's benefits are 0, and all of the excess of 2027 is repaid.
        _, result = self._run(death=(2028, 1), marriages=())
        self.assertTrue((result.ledger["kind"].astype(str) == "benefit_repaid").any())
        self.assertGreaterEqual(result.model_frame["SS Income"].min(), 0)

    def test_a_repayment_within_the_years_benefits_lowers_them(self):
        # Alex claims in July 2026, earns 40,000 a year and dies in December 2026.
        _, result = self._run(death=(2026, 12), job=40_000, marriages=(), end_year=2027)
        ledger = result.ledger
        kind = ledger["kind"].astype(str)
        received, repaid = (ledger[kind == name]["amount"].sum() for name in ("benefit", "benefit_repaid"))
        self.assertGreater(repaid, 0)
        self.assertGreater(received, repaid)
        self.assertAlmostEqual(result.model_frame["SS Income"].iloc[0], received - repaid)

    def test_no_other_household_has_the_kind(self):
        _, result = self._run(self._survivor(), death=(2027, 6), end_year=2028)
        self.assertNotIn("benefit_repaid", set(result.ledger["kind"].astype(str)))


if __name__ == "__main__":
    unittest.main()
