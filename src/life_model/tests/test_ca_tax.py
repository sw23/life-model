# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The federal and Ontario parts of a Canadian return, against amounts worked by hand.

Each expected amount is worked in the test's comment from the 2026 values in the CRA's documents (cited in
``countries/ca/data/financial_defaults.yaml``), not read back from the code.
"""

import unittest

from ..countries.ca.config import CAConfigModel
from ..countries.ca.couple import couple_terms, settle_couple
from ..countries.ca.facts import NO_CARRYFORWARDS, Carryforwards, carry_forward
from ..countries.ca.on428 import health_premium, ontario_return, surtax
from ..countries.ca.t1 import SINGLE, CoupleTerms, T1Facts, federal_return

CONFIG = CAConfigModel.load_defaults()
LAW = CONFIG.for_year(2026).this_year


def figure(facts: T1Facts, terms: CoupleTerms = SINGLE, law=LAW):
    federal = federal_return(facts, terms, law.federal)
    return federal, ontario_return(facts, terms, federal, law.federal.senior_age, law.ontario)


class TestTheYearTable(unittest.TestCase):
    def test_brackets_are_continuous_and_end_open(self):
        for year in CONFIG.published_years():
            entry = CONFIG.for_year(year).this_year
            for section in (entry.federal, entry.ontario):
                with self.subTest(year=year, section=type(section).__name__):
                    self.assertEqual(section.brackets[0][0], 0)
                    self.assertIsNone(section.brackets[-1][1])
                    for row, following in zip(section.brackets, section.brackets[1:], strict=False):
                        self.assertEqual(row[1], following[0])
                        self.assertLess(row[2], following[2])

    def test_the_credits_are_figured_at_the_lowest_rate(self):
        for year in CONFIG.published_years():
            entry = CONFIG.for_year(year).this_year
            for section in (entry.federal, entry.ontario):
                self.assertEqual(section.lowest_rate_pct, section.brackets[0][2])

    def test_a_year_past_the_table_is_projected(self):
        """2% on the 2027 amounts, to the dollar; Ontario's two top thresholds, the health premium and the rates stay."""
        last, later = CONFIG.for_year(2027).this_year, CONFIG.for_year(2028, 1.02).this_year
        self.assertEqual(later.federal.basic_personal_amount, 17217)  # 16,879 x 1.02 = 17,216.58
        self.assertEqual(later.federal.brackets[0], (0, 61245, 14.0))  # 60,044 x 1.02 = 61,244.88
        self.assertEqual(later.ontario.brackets[1][:2], (56123, 112250))  # 55,023 and 110,049 x 1.02
        self.assertEqual([row[0] for row in later.ontario.brackets[-2:]], [150000, 220000])
        self.assertEqual(later.ontario.surtax_tiers, [(6059, 20.0), (7755, 36.0)])  # 6,058.80 and 7,755.06
        self.assertEqual(later.ontario.health_premium, last.ontario.health_premium)
        self.assertEqual(later.federal.pension_income_amount, last.federal.pension_income_amount)
        self.assertEqual(last.federal.basic_personal_amount, 16879)  # the published entry is untouched

    def test_no_inflation_leaves_the_amounts_unchanged(self):
        """All but the RRSP dollar limit, which is published a year ahead (``test_ca_projected_limits.py``)."""
        later, last = (CONFIG.for_year(year, 1.0).this_year.model_dump() for year in (2030, 2027))
        for entry in (later, last):
            for name in ("dollar_limit", "next_dollar_limit"):
                del entry["accounts"]["rrsp"][name]
        self.assertEqual(later, last)

    def test_a_year_before_the_table_has_no_entry(self):
        self.assertIsNone(CONFIG.for_year(2025).this_year)


class TestFederalTax(unittest.TestCase):
    def test_a_single_person_under_the_first_threshold(self):
        # (30,000 - 16,452) x 14% = 1,896.72. Ontario (30,000 - 12,989) x 5.05% = 859.0555, premium 300.
        federal, ontario = figure(T1Facts(age=60, other_income=30000))
        self.assertAlmostEqual(federal.tax, 1896.72, places=2)
        self.assertAlmostEqual(ontario.tax, 859.06, places=2)
        self.assertEqual(ontario.health_premium, 300)
        self.assertEqual((federal.lines["T1:23600"], federal.lines["T1:30000"]), (30000, 16452))

    def test_the_second_bracket(self):
        # 58,523 x 14% + 41,477 x 20.5% = 8,193.22 + 8,502.785 = 16,696.005; less 16,452 x 14% = 2,303.28.
        federal, _ = figure(T1Facts(age=60, other_income=100000))
        self.assertAlmostEqual(federal.tax, 14392.725, places=6)
        self.assertEqual(federal.marginal_rate, 20.5)

    def test_the_basic_personal_amount_falls_over_the_fourth_bracket(self):
        # Halfway from 181,440 to 258,482 is 219,961; (16,452 + 14,829) / 2 = 15,640.50.
        for income, amount in ((181440, 16452), (219961, 15640.5), (258482, 14829), (400000, 14829)):
            federal, _ = figure(T1Facts(age=60, other_income=income))
            self.assertAlmostEqual(federal.lines["T1:30000"], amount, places=6)

    def test_the_age_and_pension_amounts(self):
        # Fund payments of 40,000 at 71: 16,452 + 9,208 + 2,000 = 27,660; (40,000 - 27,660) x 14% = 1,727.60.
        # Ontario: 40,000 - 12,989 - 6,342 - 1,796 = 18,873 x 5.05% = 953.0865.
        federal, ontario = figure(T1Facts(age=71, fund_payments=40000))
        self.assertAlmostEqual(federal.tax, 1727.60, places=6)
        self.assertAlmostEqual(ontario.tax, 953.0865, places=6)
        self.assertEqual(ontario.health_premium, 450)
        # Age amount at 60,000: 9,208 - 15% x (60,000 - 46,432) = 7,172.80.
        self.assertAlmostEqual(figure(T1Facts(age=70, interest=60000))[0].lines["T1:30100"], 7172.80, places=6)

    def test_what_is_eligible_pension_income_before_the_senior_age(self):
        """A pension plan's payments are at any age (line 11500); a RRIF's are other income before 65."""
        plan, _ = figure(T1Facts(age=60, pension=30000))
        fund, _ = figure(T1Facts(age=60, fund_payments=30000))
        self.assertEqual((plan.lines["T1:11500"], plan.lines["T1:31400"]), (30000, 2000))
        self.assertEqual(fund.lines["T1:13000"], 30000)
        self.assertNotIn("T1:31400", fund.lines)

    def test_eligible_dividends(self):
        # 40,000 x 1.38 = 55,200 taxable; tax 7,728; credits 2,303.28 and 55,200 x 15.0198% = 8,290.93: none left.
        federal, ontario = figure(T1Facts(age=50, eligible_dividends=40000))
        self.assertAlmostEqual(federal.lines["T1:12000"], 55200, places=6)
        self.assertAlmostEqual(federal.lines["T1:40425"], 8290.9296, places=4)
        self.assertEqual((federal.tax, ontario.tax), (0, 0))
        # Other than eligible, 10,000 with 60,000 of interest: 11,500 taxable, credit 9.0301% = 1,038.4615.
        federal, _ = figure(T1Facts(age=50, interest=60000, other_dividends=10000))
        self.assertAlmostEqual(federal.lines["T1:12010"], 11500, places=6)
        self.assertAlmostEqual(federal.lines["T1:40425"], 1038.4615, places=4)

    def test_half_of_a_capital_gain_is_taxed_and_a_loss_waits(self):
        federal, _ = figure(T1Facts(age=50, capital_gains=20000, interest=30000))
        self.assertEqual((federal.lines["T1:12700"], federal.taxable_income), (10000, 40000))
        facts = T1Facts(age=50, capital_gains=-8000, interest=30000)
        loss, _ = figure(facts)
        self.assertEqual(loss.taxable_income, 30000)
        carried = carry_forward(2026, facts, loss, NO_CARRYFORWARDS, LAW)
        self.assertEqual(carried.capital_losses, 8000)
        # The next year's gain of 6,000 (3,000 taxable) uses 6,000 of the loss.
        facts = T1Facts(age=51, capital_gains=6000, interest=30000, capital_losses_carried=8000)
        used, _ = figure(facts)
        self.assertEqual((used.lines["T1:25300"], used.taxable_income), (3000, 30000))
        self.assertEqual(carry_forward(2027, facts, used, carried, LAW).capital_losses, 2000)

    def test_a_carried_loss_is_deducted_from_any_income_in_the_year_of_death(self):
        facts = T1Facts(age=80, interest=50000, capital_losses_carried=30000)
        self.assertEqual(figure(facts)[0].taxable_income, 50000)
        final = T1Facts(age=80, interest=50000, capital_losses_carried=30000, final=True)
        self.assertEqual(figure(final)[0].taxable_income, 35000)

    def test_the_top_up_credit(self):
        # Credits on 68,523 of amounts: 9,593.22; 10,000 x 14% = 1,400 above the first bracket's 8,193.22, x (15/14 - 1)
        # = 100: the 10,000 is credited at 15%.
        extra = 68523 - 16452
        federal, _ = figure(T1Facts(age=50, interest=180000, ei_credit_base=extra))
        self.assertAlmostEqual(federal.lines["T1:34990"], 100, places=6)


class TestGifts(unittest.TestCase):
    def test_the_two_tiers_and_the_top_bracket(self):
        # 200 x 14% + 4,800 x 29% = 28 + 1,392.
        federal, ontario = figure(T1Facts(age=50, interest=100000, gifts=5000))
        self.assertAlmostEqual(federal.lines["T1:34900"], 1420, places=6)
        # Ontario 200 x 5.05% + 4,800 x 11.16% = 10.10 + 535.68.
        self.assertAlmostEqual(ontario.lines["ON428:58969"], 545.78, places=6)
        # At 260,482 taxable, 2,000 of the gift is at 33%: 28 + 660 + 2,800 x 29% = 1,500.
        federal, _ = figure(T1Facts(age=50, interest=260482, gifts=5000))
        self.assertAlmostEqual(federal.lines["T1:34900"], 1500, places=6)

    def test_the_income_limit_and_the_five_year_carryforward(self):
        facts = T1Facts(age=50, interest=20000, gifts=18000)
        federal, _ = figure(facts)
        self.assertEqual(federal.gifts_first_tier + federal.gifts_above, 15000)  # 75% of net income
        left = carry_forward(2026, facts, federal, NO_CARRYFORWARDS, LAW)
        self.assertEqual(left.gifts, ((2026, 3000),))
        nothing = T1Facts(age=55, gifts=3000)
        after = carry_forward(2030, nothing, figure(nothing)[0], left, LAW)
        self.assertEqual(after.gifts, ((2026, 3000),))  # 2031 is the fifth year after the gift
        self.assertEqual(carry_forward(2031, nothing, figure(nothing)[0], after, LAW).gifts, ())

    def test_the_final_return_may_claim_all_of_net_income(self):
        federal, _ = figure(T1Facts(age=80, interest=20000, gifts=25000, final=True))
        self.assertEqual(federal.gifts_first_tier + federal.gifts_above, 20000)


class TestMinimumTax(unittest.TestCase):
    def test_a_large_gain_pays_the_minimum_amount(self):
        # Gain 900,000. Taxable 450,000: 8,193.22 + 58,522 x 20.5% + 64,395 x 26% + 77,042 x 29% + 191,518 x 33%
        # = 8,193.22 + 11,997.01 + 16,742.70 + 22,342.18 + 63,200.94 = 122,476.05; less 14,829 x 14% = 2,076.06:
        # 120,399.99. Minimum: (900,000 - 181,440) x 20.5% - 1,038.03 = 146,266.77. Excess 25,866.78.
        facts = T1Facts(age=50, capital_gains=900000)
        federal, ontario = figure(facts)
        self.assertAlmostEqual(federal.tax, 146266.77, places=2)
        self.assertAlmostEqual(federal.minimum_tax_excess, 25866.78, places=2)
        # Ontario: 24.63% of it is 6,370.99, with 56% surtax on it (both tiers are passed): 9,938.74.
        self.assertAlmostEqual(ontario.lines["ON428:additional_minimum_tax"], 25866.78 * 0.2463 * 1.56, places=1)
        carried = carry_forward(2026, facts, federal, NO_CARRYFORWARDS, LAW)
        self.assertEqual(carried.minimum_tax[0][0], 2026)

    def test_the_carryover_reduces_a_later_regular_tax(self):
        # Interest of 250,000: the minimum is (250,000 - 181,440) x 20.5% less half the credits, far below regular tax.
        plain, ontario_plain = figure(T1Facts(age=50, interest=250000))
        facts = T1Facts(age=50, interest=250000, minimum_tax_carried=5000)
        later, ontario_later = figure(facts)
        self.assertAlmostEqual(plain.tax - later.tax, 5000, places=6)
        self.assertAlmostEqual(ontario_later.lines["ON428:61540"], 1231.5, places=6)  # 24.63% x 5,000
        # Ontario tax falls by it and the 56% surtax on it.
        self.assertAlmostEqual(ontario_plain.tax - ontario_later.tax, 1231.5 * 1.56, places=6)
        carried = Carryforwards(minimum_tax=((2026, 5000),))
        self.assertEqual(carry_forward(2027, facts, later, carried, LAW).minimum_tax, ())

    def test_none_in_the_year_of_death(self):
        self.assertEqual(figure(T1Facts(age=50, capital_gains=900000, final=True))[0].minimum_tax_excess, 0)


class TestOntarioTax(unittest.TestCase):
    def test_the_surtax_tiers(self):
        self.assertEqual(surtax(5818, LAW.ontario), 0)
        self.assertAlmostEqual(surtax(7446, LAW.ontario), 325.60, places=6)  # 1,628 x 20%
        self.assertAlmostEqual(surtax(10000, LAW.ontario), 1755.84, places=6)  # 4,182 x 20% + 2,554 x 36%

    def test_the_health_premium_steps(self):
        steps = ((20000, 0), (22500, 150), (25000, 300), (36000, 300), (37000, 360), (48000, 450), (48200, 500))
        steps += ((60000, 600), (72400, 700), (150000, 750), (200200, 800), (201000, 900))
        for income, premium in steps:
            with self.subTest(income=income):
                self.assertAlmostEqual(health_premium(income, LAW.ontario), premium, places=6)

    def test_the_tax_reduction_and_a_dependant(self):
        # 20,000 of interest: (20,000 - 12,989) x 5.05% = 354.0555; 2 x 300 - 354.06 = 245.94: 108.111 left.
        self.assertAlmostEqual(figure(T1Facts(age=50, interest=20000))[1].tax, 108.111, places=6)
        # A child, on 30,000: tax 859.0555; 2 x (300 + 554) - 859.0555 = 848.9445: 10.111 left.
        self.assertAlmostEqual(figure(T1Facts(age=50, interest=30000, dependants=1))[1].tax, 10.111, places=6)
        lower = CoupleTerms(claims_dependants=False)
        without = figure(T1Facts(age=50, interest=30000, dependants=1), lower)[1].tax
        self.assertAlmostEqual(without, 859.0555, places=6)

    def test_the_low_income_credit(self):
        # Pay of 33,500: tax (33,500 - 12,989) x 5.05% = 1,035.8055, reduction 0 (above 600). Credit: 875 less 5% of
        # the 1,000 above 32,500 = 825.
        _, ontario = figure(T1Facts(age=30, employment=33500))
        self.assertAlmostEqual(ontario.lines["ON428:62140"], 825, places=6)
        self.assertAlmostEqual(ontario.tax, 210.8055, places=6)
        # A spouse with 50,000: the couple's 83,500 is 18,500 above 65,000, x 5% = 925: none.
        _, ontario = figure(T1Facts(age=30, employment=33500), CoupleTerms(spouse_net_income=50000))
        self.assertNotIn("ON428:62140", ontario.lines)
        # It is a credit on employment income only.
        self.assertNotIn("ON428:62140", figure(T1Facts(age=30, interest=33500))[1].lines)


class TestACouple(unittest.TestCase):
    def test_the_spouse_amount_and_transferred_amounts(self):
        # The lower income, 10,000 at 67, needs none of its age amount: 9,208 and Ontario's 6,342 move.
        facts = (T1Facts(age=70, interest=60000), T1Facts(age=67, interest=10000))
        settled = couple_terms(facts, 0, 0.0, LAW)
        higher, lower = settled.terms
        self.assertEqual((higher.spouse_amount_income, lower.spouse_amount_income), (10000, None))
        self.assertEqual((higher.transferred, higher.ontario_transferred), (9208, 6342))
        federal, ontario = figure(facts[0], higher)
        self.assertEqual(federal.lines["T1:30300"], 6452)  # 16,452 - 10,000
        self.assertEqual(ontario.lines["ON428:58120"], 2132)  # 11,029 + 1,103 - 10,000

    def test_a_partly_needed_age_amount_moves_in_part(self):
        # 20,000 at 67: 16,452 covers all but 3,548, so 9,208 - 3,548 = 5,660 moves; Ontario 6,342 - 7,011 < 0.
        facts = (T1Facts(age=70, interest=60000), T1Facts(age=67, interest=20000))
        terms = couple_terms(facts, 0, 0.0, LAW).terms[0]
        self.assertAlmostEqual(terms.transferred, 5660, places=6)
        self.assertEqual(terms.ontario_transferred, 0)

    def test_the_higher_income_can_have_the_unused_amounts(self):
        # Schedule 2 does not compare the incomes. 26,000 of pension at 72 needs all but 11,208 - (26,000 - 16,452) =
        # 1,660. With it, 25,000 of interest at 60 is taxed (25,000 - 16,452 - 1,660) x 14% = 964.32.
        facts = (T1Facts(age=72, pension=26000), T1Facts(age=60, interest=25000))
        for order in ((0, 1), (1, 0)):
            with self.subTest(order=order):
                settled = couple_terms((facts[order[0]], facts[order[1]]), 0, 0.0, LAW)
                pat, robin = settled.terms[order[0]], settled.terms[order[1]]
                self.assertAlmostEqual(robin.transferred, 1660, places=6)
                self.assertEqual((robin.ontario_transferred, robin.spouse_amount_income), (0, None))
                self.assertEqual((pat.transferred, pat.spouse_amount_income), (0, 25000))
                federal, ontario = figure(facts[1], robin)
                self.assertAlmostEqual(federal.tax, 964.32, places=6)
                # The couple's tax counts it: Pat owes no tax on 26,000 but Ontario's.
                own = [figure(facts[0], pat), (federal, ontario)]
                total = sum(f.tax + o.tax + o.health_premium for f, o in own)
                self.assertAlmostEqual(settled.tax, total, places=6)

    def test_ontarios_unused_amounts_move_to_the_lower_income_too(self):
        # 20,200 of pension at 72: 6,342 + 1,796 - (20,200 - 12,989) = 927 is unused. 20,000 of interest at 60:
        # (20,000 - 12,989 - 927) x 5.05% = 307.242, and the reduction 600 - 307.242 = 292.758 leaves 14.484.
        facts = (T1Facts(age=72, pension=20200), T1Facts(age=60, interest=20000))
        robin = couple_terms(facts, 0, 0.0, LAW).terms[1]
        self.assertAlmostEqual(robin.ontario_transferred, 927, places=6)
        federal, ontario = figure(facts[1], robin)
        self.assertEqual(federal.tax, 0)
        self.assertAlmostEqual(ontario.tax, 14.484, places=6)

    def test_two_spouses_with_unused_amounts_owe_no_federal_tax(self):
        facts = (T1Facts(age=70, pension=20000), T1Facts(age=70, pension=19000))
        settled = couple_terms(facts, 0, 0.0, LAW)
        for own, terms in zip(facts, settled.terms, strict=True):
            self.assertGreater(terms.transferred, 0)
            self.assertEqual(figure(own, terms)[0].tax, 0)

    def test_auto_splits_a_pension_to_the_lowest_combined_tax(self):
        facts = (T1Facts(age=70, pension=100000), T1Facts(age=68, interest=5000))
        none = settle_couple(facts, ("none", "auto"), LAW)
        auto = settle_couple(facts, ("auto", "auto"), LAW)
        self.assertEqual(none.terms[0].split_out, 0)
        self.assertLess(auto.tax, none.tax)
        by_hand = min(couple_terms(facts, 0, 100000 * share / 100, LAW).tax for share in range(51))
        self.assertAlmostEqual(auto.tax, by_hand, places=2)
        self.assertEqual(auto.terms[0].split_out, auto.terms[1].split_in)

    def test_a_stated_percent_is_used_even_when_it_costs_more(self):
        facts = (T1Facts(age=70, pension=20000), T1Facts(age=68, interest=90000))
        settled = settle_couple(facts, (30, "auto"), LAW)
        self.assertEqual((settled.terms[0].split_out, settled.terms[1].split_in), (6000, 6000))
        # The 10% that auto takes is worth it: it gives the receiver a 2,000 pension income amount.
        auto = settle_couple(facts, ("auto", "auto"), LAW)
        self.assertEqual(auto.terms[0].split_out, 2000)
        self.assertLess(auto.tax, settled.tax)

    def test_a_receiver_under_the_senior_age_has_a_pension_amount_only_from_a_pension_plan(self):
        fund = (T1Facts(age=70, fund_payments=80000), T1Facts(age=60))
        plan = (T1Facts(age=70, pension=80000), T1Facts(age=60))
        for facts, amount in ((fund, 0), (plan, 2000)):
            terms = couple_terms(facts, 0, 40000, LAW).terms[1]
            federal, _ = figure(facts[1], terms)
            self.assertEqual(federal.lines["T1:11600"], 40000)
            self.assertEqual(federal.lines.get("T1:31400", 0), amount)


if __name__ == "__main__":
    unittest.main()
