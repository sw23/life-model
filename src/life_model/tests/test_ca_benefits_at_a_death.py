# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian family benefits around a death (``countries/ca/benefits.py``).

* Booklet RC4210, "If the recipient has died": "If the recipient died before the month in which the CRA makes a payment, any more
  payments cannot be made in that person's name or to that person's estate", and "Since Jessie was alive on the 1st day of the
  month in which the CRA issued the payment, the estate is eligible for the July 2026 payment".
* Ontario Trillium Benefit questions and answers, 23: "The 2026 OTB payment for a particular month would be made if the date of
  death is on or after the first day of that month".
* Canada Child Benefit, "Keep getting your payments": "Your entitlement to benefit payments stops the month after the child is no
  longer in your care"; Booklet T4114: "You are eligible to receive the CCB in the month following the month you become an eligible
  individual", and an overpayment is kept from the future payments of the person who had it ("If you were overpaid").
* A small benefit is paid for the year at once. The Trillium questions and answers, 24: "If an estate receives an OTB payment for
  a month after the date of death, they must return the payment"; RC4210, example 2: "The estate is not eligible for the CGEB for
  periods after Pat's death".
"""

import unittest

from .test_ca_benefits import dies, kit, paid, parent, ran, returns, with_robin

JULY = (2026, 7)


def from_july(model, kind: str) -> dict:
    """What is paid of the benefit year from July 2026, to the cent."""
    return {when: round(sum_, 2) for when, sum_ in sorted(paid(model, kind).items()) if JULY <= when <= (2027, 6)}


def payees(model, when: tuple) -> dict:
    """``{(benefit, id): amount}`` of the month ``when``."""
    names = {person.unique_id: name for name, person in model.household.people.items()}
    found = {}
    for entry in model.ledger.entries:
        if (entry.year, entry.month) == when and entry.kind == "benefit" and (entry.source or "").startswith("CA: "):
            key = (entry.source[4:], names[entry.agent_id])
            found[key] = round(found.get(key, 0.0) + entry.amount, 2)
    return found


class TestAPaymentThatWasPlannedAndNeverMade(unittest.TestCase):
    """Below 500 a year the Trillium Benefit is one payment in July. One that a change of the family cancels before it is made
    does not come off what is due later."""

    def test_a_couple_married_from_the_start(self):
        """165,000 and 15,000 have no credit together. The survivor alone has 378 a year: 31.50 for each of the 8 months from
        November, at once."""
        spec = with_robin(parent(end=2027, canada=returns(y2024=165000, y2025=165000)), canada=returns(y2025=15000))
        spec["canada"]["earlier_returns"].append({"person": "robin", "year": 2024, "net_income": 15000})
        self.assertEqual(from_july(ran(dies(spec, "pat", 2026, 10)), "trillium"), {(2026, 11): 252.0})

    def test_a_couple_with_a_child(self):
        # The survivor and the child: 63 a month from November, 504 for the 8 months and 756 for the year: monthly.
        spec = parent(kit(2020), end=2027, canada=returns(y2024=165000, y2025=165000))
        spec = with_robin(spec, canada=returns(y2024=15000, y2025=15000))
        months = [(2026, 11), (2026, 12), *((2027, month) for month in range(1, 7))]
        self.assertEqual(from_july(ran(dies(spec, "pat", 2026, 10)), "trillium"), dict.fromkeys(months, 63.0))

    def test_a_marriage_to_somebody_whose_income_is_not_known(self):
        """Pat's payment of July is cancelled in March, since nobody knows Robin's income, and is no reason to pay less when
        Robin has died."""
        spec = parent(end=2027, canada=returns(y2024=15000, y2025=15000))
        spec = dies(with_robin(spec, year=2026, month=3), "robin", 2026, 10)
        self.assertEqual(from_july(ran(spec), "trillium"), {(2026, 11): 252.0})

    def test_a_payment_that_was_made_still_counts(self):
        """Pat's 378 of July 2026 was paid. After a marriage in March 2027 and the spouse's death in April nothing is due."""
        spec = parent(end=2027, canada=returns(y2024=15000, y2025=15000))
        spec = with_robin(spec, year=2027, month=3, canada=returns(y2024=165000, y2025=165000))
        self.assertEqual(from_july(ran(dies(spec, "robin", 2027, 4)), "trillium"), {JULY: 378.0})


class TestTheHeirWhoTakesAChild(unittest.TestCase):
    """Pat, single, 195,000, has 171.10 a year for a child of 6: one payment in July. Robin, the heir, 165,000, has 94.26 a month."""

    def ccb(self, month: int) -> dict:
        spec = parent(kit(2020), end=2027, canada=returns(y2024=195000, y2025=195000))
        spec = with_robin(spec, married=False, canada=returns(y2024=165000, y2025=165000))
        return from_july(ran(dies(spec, "pat", 2026, month)), "ccb")

    def test_what_the_parent_was_paid_ahead_is_not_the_heirs(self):
        # 6,883 - 3,123 - 3.2% x (165,000 - 82,847) = 1,131.10 a year. (195,000: 171.10.)
        for month in (7, 8, 9):
            with self.subTest(month=month):
                found = self.ccb(month)
                self.assertEqual(found.pop(JULY), 171.10)
                self.assertEqual(min(found), (2026, month + 1))
                self.assertEqual(set(found.values()), {94.26})

    def test_a_death_before_the_payment(self):
        found = self.ccb(6)
        self.assertEqual((min(found), set(found.values())), (JULY, {94.26}))


class TestTheMonthOfADeath(unittest.TestCase):
    def test_the_credit_of_a_single_person(self):
        """445 + 2% x (20,000 - 11,564) = 613.72 a year: the estate has October's 153.43 for a death in October, and nothing after."""
        for month, months in ((9, [7]), (10, [7, 10]), (11, [7, 10])):
            with self.subTest(month=month):
                spec = dies(parent(end=2027, canada=returns(y2024=20000, y2025=20000)), "pat", 2026, month)
                model = ran(spec)
                self.assertEqual(from_july(model, "gst_credit"), {(2026, one): 153.43 for one in months})
                self.assertFalse([when for when in model.scheduled_benefits if when > (2026, month)])

    def test_the_monthly_benefits_of_a_single_parent(self):
        """The parent's estate has the month of the death, and the heir who takes the child the months after."""
        spec = parent(kit(2020), end=2027, canada=returns(y2024=0, y2025=0))
        spec = with_robin(spec, married=False, canada=returns(y2024=45000, y2025=45000))
        model = ran(dies(spec, "pat", 2026, 9))
        # 6,883 / 12; Ontario's child benefit; and 2 x 378 / 12 of sales tax credit.
        september = payees(model, (2026, 9))
        self.assertEqual(september[("ccb", "pat")], 573.58)
        self.assertEqual(september[("trillium", "pat")], 63.0)
        self.assertIn(("ontario_child_benefit", "pat"), september)
        self.assertNotIn("robin", [who for _, who in september])
        self.assertEqual({who for _, who in payees(model, (2026, 10))}, {"robin"})

    def test_the_heir_inherits_it(self):
        """The money is part of the estate."""

        def worth(year: int) -> float:
            spec = parent(end=2026, canada=returns(y2024=20000, y2025=year))
            spec = with_robin(spec, married=False, canada=returns(y2024=165000, y2025=165000))
            model = ran(dies(spec, "pat", 2026, 10))
            return model.household.people["robin"].bank_account_balance

        # With 62,000 in 2025 there is no Trillium Benefit, and the credit is 679 - 5% x 15,568 < 0: nothing from July. The Estate
        # Administration Tax is 15 for each 1,000 of the estate begun, and this begins one more. Of the 378 of July, 8 months of
        # 31.50 are repaid.
        self.assertAlmostEqual(worth(20000) - worth(62000), 378 - 252 + 2 * 153.43 - 15, places=1)

    def repaid(self, model) -> dict:
        found = [entry for entry in model.ledger.entries if entry.kind == "benefit_repaid"]
        return {(entry.sink, (entry.year, entry.month)): round(entry.amount, 2) for entry in found}

    def test_what_was_paid_ahead_is_repaid(self):
        """The year's 378 of Trillium Benefit was paid in July, 31.50 for each month: the estate of somebody who dies in July
        keeps one month of it, and in June the whole year."""
        for year, month, left in ((2026, 7, 11), (2026, 10, 8), (2027, 5, 1), (2027, 6, 0)):
            with self.subTest(year=year, month=month):
                spec = parent(end=2027, canada=returns(y2024=20000, y2025=20000))
                model = ran(dies(spec, "pat", year, month))
                self.assertEqual(from_july(model, "trillium"), {JULY: 378.0})
                due = {("CA: trillium", (year, month)): round(31.5 * left, 2)} if left else {}
                self.assertEqual(self.repaid(model), due)

    def test_a_childs_benefit_and_the_credit_paid_ahead(self):
        """At 195,000 the child benefit is 171.10 a year, paid in July. In September 9 of its 12 months are left; the heir's family
        has its own for them. A credit of 679 - 5% x (57,900 - 46,432) = 105.60 a year is 26.40 a quarter: in October 2 are left."""
        spec = parent(kit(2020), end=2027, canada=returns(y2024=195000, y2025=195000))
        spec = with_robin(spec, married=False, canada=returns(y2024=165000, y2025=165000))
        self.assertEqual(self.repaid(ran(dies(spec, "pat", 2026, 9)))[("CA: ccb", (2026, 9))], 128.33)
        spec = parent(end=2027, canada=returns(y2024=57900, y2025=57900))
        model = ran(dies(spec, "pat", 2026, 10))
        whole = from_july(model, "gst_credit")[JULY]
        self.assertLess(whole, 200)
        self.assertAlmostEqual(self.repaid(model)[("CA: gst_credit", (2026, 10))], whole / 2, places=1)

    def test_a_surviving_spouse_repays_nothing(self):
        """What the couple was paid ahead comes off the survivor's own benefit."""
        spec = with_robin(parent(end=2027, canada=returns(y2024=0, y2025=20000)), canada=returns(y2024=0, y2025=0))
        self.assertEqual(self.repaid(ran(dies(spec, "pat", 2026, 10))), {})

    def test_the_one_time_payment_of_june(self):
        """Made in June 2026: to the estate of somebody who dies in June, not of one who died in May."""
        for month, due in ((5, {}), (6, {("gst_credit", "pat"): 261.13})):
            with self.subTest(month=month):
                model = ran(dies(parent(canada=returns(y2024=20000, y2025=20000)), "pat", 2026, month))
                found = {key: amount for key, amount in payees(model, (2026, 6)).items() if key[0] == "gst_credit"}
                self.assertEqual(found, due)

    def test_a_surviving_spouse_is_paid(self):
        spec = with_robin(parent(canada=returns(y2024=0, y2025=20000)), canada=returns(y2024=0, y2025=0))
        for one, other in (("pat", "robin"), ("robin", "pat")):
            with self.subTest(dies=one):
                model = ran(dies({**spec, "events": []}, one, 2026, 10))
                self.assertEqual({who for _, who in payees(model, (2026, 10))}, {other})

    def test_both_die_in_the_month(self):
        """It is due to the estate of the second."""
        spec = with_robin(parent(canada=returns(y2024=0, y2025=20000)), canada=returns(y2024=0, y2025=0))
        model = ran(dies(dies(spec, "robin", 2026, 10), "pat", 2026, 10))
        last = model.event_log.of_kind("died")[-1].person_name.lower()
        # 890 and 2 x 378 a year for the couple at 20,000.
        self.assertEqual(payees(model, (2026, 10)), {("gst_credit", last): 222.5, ("trillium", last): 63.0})


if __name__ == "__main__":
    unittest.main()
