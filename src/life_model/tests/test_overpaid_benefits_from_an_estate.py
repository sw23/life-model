# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Social Security benefits a worker was overpaid before their death, when no benefit on the same record is left to withhold:
the estate owes them (42 U.S.C. 404(a)(1)(A): "shall require such overpaid person or his estate to refund the amount"; 20 CFR
404.502(b)(1)).

Alex is the worker of :mod:`.test_earnings_test_at_death`: a benefit of 2,250 a month from July 2026 and 120,000 a year of
pay, who dies in June 2027. The six checks of 2026 were charged and withheld from those of January to June 2027; the excess
earnings of 2027 are charged to its six checks. Blake is born in March 1957."""

import unittest
from unittest import mock

from life_model.countries.us.agents.social_security import SocialSecurity, earnings_test_exempt_amounts
from life_model.invariants import check_model
from life_model.people.person import Person
from life_model.tests.test_social_security_marriage import FRA_1957, _built, _checks
from life_model.tests.test_survivor_benefits import _death, _person

COUPLE = ({"spouses": ["a", "b"]},)


class TestTheEstateOwesIt(unittest.TestCase):
    def run_with(self, *, marriages, events=(), survivor=None, record=True, **alex):
        worker = _person("a", "1963-07", 63, pia=3000, job=120_000, earnings_test=True)
        worker.update(alex)
        other = _person("b", "1957-03", FRA_1957, **(survivor or {"pia": 1000}))
        if not record:
            del other["public_pensions"]
        self.model = _built([worker, other], 2028, *events, _death(2027, 6), marriages=marriages)
        self.model.checks = "strict"
        self.result = self.model.run()
        self.assertEqual(check_model(self.model), [])
        return _checks(self.result)

    @property
    def due(self) -> float:
        """The excess earnings of the five months of 10,000 before June's, at most six checks."""
        ledger = self.result.ledger
        wages = ledger[(ledger["kind"].astype(str) == "wage") & (ledger["year"] == 2027)]["amount"].sum()
        lower, _ = earnings_test_exempt_amounts(2027, self.model.config, economy=self.model.economy)
        return min(6 * 2250, int((wages - lower) / 2))

    def repaid(self):
        ledger = self.result.ledger
        rows = ledger[ledger["kind"].astype(str) == "benefit_repaid"]
        self.assertTrue(all((y, m) == (2027, 6) for y, m in zip(rows["year"], rows["month"])))
        return rows

    def test_the_survivor_s_own_benefit_is_the_larger(self):
        # 2,600 of Blake's own against 82.5% of 3,000: nothing is paid on Alex's record, and Blake's checks go on.
        checks = self.run_with(marriages=COUPLE, survivor={"pia": 2600})
        self.assertAlmostEqual(self.repaid()["amount"].sum(), self.due)
        self.assertEqual({checks["b", year, m] for year in (2027, 2028) for m in range(7, 13)}, {2600})

    def test_the_survivor_was_married_for_too_short_a_time(self):
        checks = self.run_with(
            marriages=(), events=[{"action": "marry", "person": "a", "spouse": "b", "at": {"year": 2027, "month": 1}}]
        )
        self.assertAlmostEqual(self.repaid()["amount"].sum(), self.due)
        self.assertEqual(checks["b", 2027, 7], 1000)

    def test_a_survivor_without_a_social_security_record(self):
        # Blake never worked: there is no claim to ask, and no widow(er)'s benefit after five months of marriage.
        wedding = {"action": "marry", "person": "a", "spouse": "b", "at": {"year": 2027, "month": 1}}
        checks = self.run_with(marriages=(), events=[wedding], record=False)
        self.assertAlmostEqual(self.repaid()["amount"].sum(), self.due)
        self.assertNotIn(("b", 2027, 7), checks)

    def test_a_widow_er_without_a_social_security_record_is_paid_less(self):
        # Married long enough: what was overpaid is withheld from the widow(er)'s benefit, not repaid by the estate.
        checks = self.run_with(marriages=COUPLE, record=False)
        self.assertEqual(self.repaid()["amount"].sum(), 0)
        self.assertGreater(checks["b", 2028, 12], 0)
        self.assertNotIn(("b", 2027, 7), checks)

    def test_an_estate_without_the_cash(self):
        # Everything Alex earns is spent, and the estate is 200,000 of investments: Blake, who inherits it, has the debt.
        accounts = [
            {"kind": "bank", "company": "Bank", "balance": 0, "primary": True},
            {"kind": "brokerage", "company": "Broker", "balance": 200_000, "growth_pct": 0},
        ]
        self.run_with(marriages=(), accounts=accounts, spending={"amount_annual": 115_000})
        repaid = self.repaid()
        self.assertAlmostEqual(repaid["amount"].sum(), self.due)
        self.assertTrue(any(str(label).startswith("Debt:") for label in repaid["from_account"]))

    def test_it_is_off_the_estate_s_value(self):
        # What the estate repays, or leaves owing, is no part of what it is worth (IRC §2053(a)(3)).
        wedding = {"action": "marry", "person": "a", "spouse": "b", "at": {"year": 2027, "month": 1}}
        invested = [
            {"kind": "bank", "company": "Bank", "balance": 0, "primary": True},
            {"kind": "brokerage", "company": "Broker", "balance": 200_000, "growth_pct": 0},
        ]
        cases = {
            "a larger benefit of the survivor's own": {"marriages": COUPLE, "survivor": {"pia": 2600}},
            "a short marriage": {"marriages": (), "events": [wedding]},
            "a debt": {"marriages": (), "accounts": invested, "spending": {"amount_annual": 115_000}},
        }
        worth: list[float] = []
        value = Person._value_estate

        def valued(person, *args, **kwargs):
            estate = value(person, *args, **kwargs)
            worth.append(estate.gross_value - estate.deductions)
            return estate

        for name, household in cases.items():
            with self.subTest(name), mock.patch.object(Person, "_value_estate", valued):
                worth.clear()
                self.run_with(**household)
                self.assertGreater(self.due, 10_000)
                with mock.patch.object(SocialSecurity, "_repay_from_estate", lambda *_: None):
                    self.run_with(**household)
                self.assertAlmostEqual(worth[1] - worth[0], self.due, places=2)

    def test_an_estate_worth_less(self):
        # All there is to leave is June's pay.
        accounts = [{"kind": "bank", "company": "Bank", "balance": 0, "primary": True}]
        self.run_with(marriages=(), accounts=accounts, spending={"amount_annual": 120_000})
        self.assertGreater(self.due, 10_000)
        self.assertAlmostEqual(self.repaid()["amount"].sum(), 10_000)


if __name__ == "__main__":
    unittest.main()
