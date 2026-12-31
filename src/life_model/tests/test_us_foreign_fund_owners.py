# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whose U.S. figures a foreign fund has: everybody the U.S. taxes on worldwide income (IRC §7701(a)(30): "a citizen or resident of the United
States"), and in a saved household each owner of a fund that such a person has a part of.

A U.S. dollar is 1.40 Canadian ones in 2026, 1.25 in 2027 and 1.60 in 2028."""

import copy
import unittest
import warnings

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..countries.us.foreign_funds import leave, lots_to_save, marks
from ..countries.us.spec import tax_lot_block
from ..spec import HouseholdSpec, validate_spec
from ..spec import schema as s
from . import test_us_foreign_fund_saved
from .stub_countries import register_stub_countries
from .test_ca_us_citizen_december_sale import fund
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN
from .test_us_cross_border import _model, _person
from .test_us_foreign_fund_lots import moving
from .test_us_foreign_fund_saved import saved, us_blocks


class TestTheOtherOwnersHalf(unittest.TestCase):
    """Pat, a Canadian, dies in June 2027 and leaves their half of a joint fund to Robin, a citizen, who goes on from its cost at the rate
    it was bought at, of 1.40, whatever the rate when the household is saved."""

    def setUp(self):
        self.saved = test_us_foreign_fund_saved.TestASavedFund()

    def test_the_cost_of_the_canadians_half(self):
        spec = self.saved.spec(fund(800000, 100000, joint=True), late=CANADIAN, other=BOTH, died=(2027, 6))
        text = self.saved.assertGoesOn(spec, 1)
        (block,) = us_blocks(text)
        self.assertAlmostEqual(block["adjusted_basis"], 71428.57, places=2)
        self.assertNotIn("included", block)
        self.assertAlmostEqual(block["joint_owner"]["adjusted_basis"], 571428.57, places=2)
        self.assertAlmostEqual(block["joint_owner"]["included"], 500000, places=2)

    def test_the_canadians_half_titled_to_the_citizen(self):
        spec = self.saved.spec(fund(800000, 100000, joint=True), other=CANADIAN, died=(2028, 6))
        spec["events"][0]["person"] = "robin"
        for years in (1, 2):
            with self.subTest(years=years):
                self.saved.assertGoesOn(copy.deepcopy(spec), years)

    def test_somebody_whose_election_is_over(self):
        """Pat was treated as a resident until 2026: their half has the inclusions of that year and Robin's those of 2027 too."""
        spec = self.saved.spec(fund(800000, 100000, joint=True), late=CANADIAN, other=BOTH, died=(2028, 6))
        election = {"election": "nonresident_spouse_as_resident", "person": "robin", "from": 2020, "until": 2026}
        spec["tax_elections"] = [election]
        text = self.saved.assertGoesOn(spec, 2)
        (block,) = us_blocks(text)
        self.assertAlmostEqual(block["included"], 500000, places=2)
        self.assertAlmostEqual(block["joint_owner"]["included"], 568571.43, places=2)

    def test_somebody_who_will_be_a_citizen(self):
        """CAD 980,000, the cost, is $700,000 at 1.40, more than on the first day of 2028: it stays the basis."""
        account = fund(0, 0, lots=[{"value": 800000, "cost_basis": 980000, "acquired_year": 2020}])
        spec = self.saved.spec(account, late=["CA", {"country": "US", "from": "2028-01"}])
        (block,) = us_blocks(saved(spec, 1))
        self.assertEqual(block, {"adjusted_basis": 700000})

    def test_in_us_dollars(self):
        """The cost of the Canadian's half needs no word: the block is about Robin's alone."""
        spec = self.saved.spec(fund(800000, 100000, "USD", joint=True), late=CANADIAN, other=BOTH, died=(2028, 6))
        (block,) = us_blocks(self.saved.assertGoesOn(spec, 1))
        self.assertEqual(list(block), ["included"])


class TestAResidentOfTheUS(unittest.TestCase):
    """Sam lives in the U.S. and is a citizen of the stub country ZY alone, where they have a fund worth 200,000 that cost 100,000."""

    def setUp(self):
        register_stub_countries(self)

    def fund_of_sam(self, block: "dict | None" = None, **more):
        model = _model(2026, 2027)
        sam = _person(model, "Sam", country="US", citizenships=["ZY"], **more)
        BankAccount(sam, balance=900_000, interest_pct=0.0)
        given = {"US": tax_lot_block()(**block)} if block else {}
        account = BrokerageAccount(
            sam,
            lots=[Lot(200_000, 100_000, "2020-01", country_blocks=given)],
            growth_pct=0.0,
            dividend_yield_pct=0.0,
            jurisdiction="ZY",
            currency="USD",
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(12):
                model.step()
        (one,) = (found for found in model.tax_returns.values() if found.year == 2026)
        return sam, account, one.total_income

    def test_figures_from_before_the_run(self):
        """The rise over the basis given, 40,000, or over the cost."""
        for block, hand in ((None, 100000), ({"adjusted_basis": 160000, "included": 60000}, 40000)):
            with self.subTest(block=block):
                _, account, income = self.fund_of_sam(block)
                self.assertAlmostEqual(income, hand, places=2)
                lots = [s.TaxLot(value=200_000, cost_basis=100_000, acquired_year=2020)]
                (written,) = lots_to_save(account, lambda _, lots=lots: lots)
                self.assertAlmostEqual(written.us.included, 100000, places=2)

    def test_what_they_leave(self):
        """Their taker has their adjusted basis (§1296(i)), as from a citizen."""
        sam, account, _ = self.fund_of_sam()
        heir = _person(sam.model, "Alex", citizenships=["US"])
        account.lots[0].value = 250_000
        sam._taker_of = lambda _: heir
        sam.is_deceased = True
        self.assertTrue(leave(sam, account, 1.0))
        (mark,) = marks(account, account.lots[0], heir, 1.0)
        self.assertEqual((mark.basis, mark.inclusions), (200000, 0))

    def test_the_validator(self):
        """The figures of somebody who lives in the U.S., or moves there, are read; those of somebody who never does are not."""
        for residency, found in (
            ([{"country": "US", "state": "TX"}], False),
            ([{"country": "CA", "province": "ON"}, {"country": "US", "state": "TX", "from": "2027-06"}], False),
            ([{"country": "CA", "province": "ON"}], True),
        ):
            with self.subTest(residency=residency):
                spec = moving(fund(800000, 100000), late=CANADIAN, other=CANADIAN)
                spec["people"][0]["residency"] = residency
                spec["meta"]["accepted_warnings"].remove("pfic_simplified")
                account = spec["people"][0]["accounts"][-1]
                account["country"] = "CA"
                account["lots"][0]["us"] = {"included": 400000}
                codes = [one.code for one in validate_spec(HouseholdSpec.model_validate(spec))]
                self.assertEqual("lot_figures_unused" in codes, found)
                self.assertEqual("pfic_simplified" in codes, not found)


if __name__ == "__main__":
    unittest.main()
