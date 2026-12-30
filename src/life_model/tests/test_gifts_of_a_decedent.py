# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's recurring gifts when they die.

The gifts are the giver's own: an heir takes over none of them, and a surviving spouse goes on with the couple's giving.
What was given in the year before the death is on the giver's return of that year (IRC §170(a)(1): the deduction is for a
contribution paid within the taxable year; 26 CFR §1.170A-1(b): it is made when it is delivered).

Worked figures for 2026, by hand, for a person with $120,000 of income who gives $40,000 in January and dies in July at 71:

* cash: 40,000 is under 60% of 120,000. Less 0.5% of 120,000, 600 (IRC §170(b)(1)(I)): 39,400 is deducted.
* on a single return: the senior deduction is 6,000 less 6% of (120,000 - 75,000), 3,300. 120,000 - 39,400 - 3,300 =
  77,300: 1,240 on 12,400, 12% of 38,000, 4,560, and 22% of 26,900, 5,918, make 11,718.
* $30,000 of shares held for years, under 30% of 120,000: 29,400 is deducted.
"""

import unittest

from ..account.brokerage import BrokerageAccount, Lot
from ..charity.daf import DonorAdvisedFund
from ..charity.donation import Donation, DonationType
from ..checks import assert_conservation
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..lifeevents import LifeEvent
from ..model import EventKind
from ..tax.income import IncomeType
from .test_costs_of_a_decedent import _Household


class _Giving(_Household):
    def given(self) -> dict[int, float]:
        """The gifts made, by year."""
        made: dict[int, float] = {}
        for entry in self.model.ledger.entries:
            if entry.sink == "Shelter":
                made[entry.year] = made.get(entry.year, 0) + entry.amount
        return made

    def filed(self, name: str):
        """The 2026 return ``name`` is on."""
        (found,) = [r for r in self.returns if r.year == 2026 and name in r.member_names]
        return found

    def run_with(self, heir, *, kind=DonationType.CASH, amount=40_000, separate=False, qualified=True, **options):
        kim, lee = self.household(heir=heir, end=2028, **options)
        if separate:
            for person in (kim, lee):
                us_profile(person).filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        if kind is DonationType.STOCK:
            shares = Lot(200_000, 50_000, 2015)
            BrokerageAccount(kim, company="Broker", lots=[shares], growth_pct=0, dividend_yield_pct=0)
        if kind is DonationType.QCD:
            TraditionalIRA(kim, balance=300_000, growth_pct=0)
        self.gift = Donation(kim, "Shelter", amount, donation_type=kind, qualified_charity=qualified)
        kim.income.add(IncomeType.ORDINARY, 120_000)
        self.returns = list(self.run_model().tax_returns.values())
        assert_conservation(self.model)
        return kim, lee


class TestTheGiving(_Giving):
    def test_ends_with_the_giver_when_somebody_else_inherits(self):
        for heir in ("child", None):
            for kind in (DonationType.CASH, DonationType.STOCK, DonationType.QCD):
                for qualified in (True, False):
                    with self.subTest(heir=heir, kind=kind.name, qualified=qualified):
                        kim, lee = self.run_with(heir, kind=kind, qualified=qualified)
                        self.assertEqual(self.given(), {2026: 40_000})
                        self.assertEqual(kim.donations, [self.gift])
                        self.assertNotIn(self.gift, list(self.model.agents))
                        if lee is not None:
                            self.assertEqual(lee.donations, [])

    def test_goes_on_with_a_surviving_spouse(self):
        for separate in (False, True):
            with self.subTest(separate=separate):
                _kim, lee = self.run_with("spouse", separate=separate)
                self.assertEqual(self.given(), {2026: 40_000, 2027: 40_000, 2028: 40_000})
                self.assertEqual(lee.donations, [self.gift])
                self.assertEqual(self.gift.stat_total_donated, 120_000)
                charity = self.model.datacollector.get_model_vars_dataframe().set_index("Year")["Charity"]
                self.assertEqual(list(charity), [40_000] * 3)

    def test_ends_at_the_death_of_the_second_spouse(self):
        kim, lee = self.household(end=2028)
        Donation(kim, "Shelter", 40_000)
        self.events.append(LifeEvent(2027, "death", lee.die, month=7))
        self.run_model()
        self.assertEqual(self.given(), {2026: 40_000, 2027: 40_000})

    def test_a_death_in_january_before_the_gift(self):
        for heir, given in (("child", {}), ("spouse", {2026: 40_000, 2027: 40_000, 2028: 40_000})):
            with self.subTest(heir=heir):
                kim, _lee = self.household(heir=heir, end=2028)
                Donation(kim, "Shelter", 40_000)
                kim.die()
                self.events = []
                self.run_model()
                self.assertEqual(self.given(), given)


class TestTheGiftOfTheYear(_Giving):
    def test_is_on_the_final_return_of_the_giver(self):
        _kim, lee = self.run_with("child")
        filed = self.filed("Kim")
        self.assertEqual(filed.member_names, ("Kim",))
        self.assertAlmostEqual(filed.itemized_components["charity"], 39_400)
        self.assertAlmostEqual(filed.federal_tax, 11_718)
        self.assertEqual(self.filed("Lee").charitable_deduction_non_itemizer, 0)
        self.assertEqual(us_profile(lee).charitable_carryforwards, [])

    def test_of_shares_is_on_the_final_return_too(self):
        _kim, lee = self.run_with("child", kind=DonationType.STOCK, amount=30_000)
        self.assertAlmostEqual(self.filed("Kim").itemized_components["charity_noncash"], 29_400)
        self.assertEqual(us_profile(lee).charitable_property_carryforwards, [])

    def test_from_an_ira_is_on_the_final_return_and_not_deducted(self):
        self.run_with("child", kind=DonationType.QCD)
        filed = self.filed("Kim")
        self.assertEqual((filed.ira_distributions_gross, filed.ira_distributions_taxable), (40_000, 0))
        self.assertEqual(filed.itemized_components.get("charity", 0), 0)

    def test_that_is_no_charity_is_on_no_return(self):
        self.run_with("child", qualified=False)
        self.assertEqual([r.itemized_components.get("charity", 0) for r in self.returns], [0] * len(self.returns))

    def test_is_on_the_joint_return_with_a_surviving_spouse(self):
        for kind, amount, line, deducted in (
            (DonationType.CASH, 40_000, "charity", 39_400),
            (DonationType.STOCK, 30_000, "charity_noncash", 29_400),
        ):
            with self.subTest(kind=kind.name):
                self.run_with("spouse", kind=kind, amount=amount)
                filed = self.filed("Kim")
                self.assertEqual(set(filed.member_names), {"Kim", "Lee"})
                self.assertAlmostEqual(filed.itemized_components[line], deducted)

    def test_is_on_the_givers_own_return_when_the_couple_files_separately(self):
        _kim, lee = self.run_with("spouse", separate=True)
        self.assertAlmostEqual(self.filed("Kim").itemized_components["charity"], 39_400)
        self.assertEqual(self.filed("Lee").itemized_components.get("charity", 0), 0)
        self.assertNotIn(2026, [year for year, _amount in us_profile(lee).charitable_carryforwards])

    def test_above_the_limit_is_not_carried_to_an_heir(self):
        # 60% of 120,000 is deducted (less the floor); the rest ends with the final return.
        _kim, lee = self.run_with("child", amount=200_000)
        self.assertAlmostEqual(self.filed("Kim").itemized_components["charity"], 71_400)
        self.assertEqual(us_profile(lee).charitable_carryforwards, [])


class TestADonorAdvisedFund(_Giving):
    """Kim contributes $40,000 in January. The money is the sponsoring charity's from then on (IRC §4966(d)(2)(A)(ii)):
    the deduction is Kim's, and the fund is in nobody's estate. Whoever inherits advises it."""

    def contribute(self, heir, *, separate=False, **options):
        kim, lee = self.household(heir=heir, end=2028, **options)
        if separate:
            for person in (kim, lee):
                us_profile(person).filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        self.fund = DonorAdvisedFund(kim, "Fund", 0, growth_rate=0, management_fee=0, distribution_rate=10)
        kim.income.add(IncomeType.ORDINARY, 120_000)
        self.events.insert(0, LifeEvent(2026, "contribution", self.fund.contribute, 40_000, month=1))
        self.returns = list(self.run_model().tax_returns.values())
        assert_conservation(self.model)
        return kim, lee

    def test_the_contribution_is_on_the_givers_own_return(self):
        for heir, separate, tax in (("child", False, 11_718), (None, False, 11_718), ("spouse", True, 12_444)):
            with self.subTest(heir=heir):
                kim, lee = self.contribute(heir, separate=separate)
                self.assertAlmostEqual(self.filed("Kim").itemized_components["charity"], 39_400)
                self.assertAlmostEqual(self.filed("Kim").federal_tax, tax)
                self.assertEqual(us_profile(kim).charitable_carryforwards, [])
                if lee is not None:
                    self.assertEqual(self.filed("Lee").itemized_components.get("charity", 0), 0)
                    self.assertEqual(us_profile(lee).charitable_carryforwards, [])

    def test_the_contribution_is_on_the_joint_return_once(self):
        self.contribute("spouse")
        self.assertAlmostEqual(self.filed("Kim").itemized_components["charity"], 39_400)

    def test_whoever_inherits_advises_the_fund(self):
        for heir in ("child", "spouse"):
            with self.subTest(heir=heir):
                _kim, lee = self.contribute(heir)
                self.assertEqual(lee.donor_advised_funds, [self.fund])
                frame = self.model.datacollector.get_model_vars_dataframe().set_index("Year")
                self.assertEqual([round(x, 2) for x in frame["DAF Balance"]], [36_000, 32_400, 29_160])
                self.assertEqual([round(x, 2) for x in frame["Charity"]], [4_000, 3_600, 3_240])

    def test_the_fund_ends_when_nobody_inherits(self):
        kim, _lee = self.contribute(None)
        self.assertEqual(kim.donor_advised_funds, [self.fund])
        self.assertNotIn(self.fund, list(self.model.agents))

    def test_a_contribution_of_the_heir_is_the_heirs(self):
        kim, lee = self.household(heir="child")
        fund = DonorAdvisedFund(kim, "Fund", 10_000, growth_rate=0, management_fee=0, distribution_rate=0)
        lee.income.add(IncomeType.ORDINARY, 120_000)
        self.events.append(LifeEvent(2026, "contribution", fund.contribute, 40_000, month=9))
        self.returns = list(self.run_model().tax_returns.values())
        self.assertAlmostEqual(self.filed("Lee").itemized_components["charity"], 39_400)
        self.assertEqual(self.filed("Kim").itemized_components.get("charity", 0), 0)

    def test_the_fund_is_not_in_the_estate(self):
        # $1,000,000 in the bank is all of the estate, under an exemption of the same amount.
        config = FinancialConfig()
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 1_000_000}}})
        kim, _lee = self.household(heir="child", config=config)
        DonorAdvisedFund(kim, "Fund", 500_000)
        self.run_model()
        self.assertEqual([e for e in self.model.ledger.entries if "estate tax" in str(e.sink)], [])
        (inherited,) = [e for e in self.model.event_log.list if e.kind == EventKind.INHERITANCE]
        self.assertEqual(inherited.amount, 1_000_000)


if __name__ == "__main__":
    unittest.main()
