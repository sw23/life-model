# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Payment-unit grouping as a household rule (``Family(shared_waterfall=)``) and draw sizing across
several returns.

**Grouping.** By default a married couple shares one waterfall unless an election of a tax system covering them keeps
their money apart (``TaxSystem.pays_separately``): the U.S. married-filing-separately election, so U.S. couples filing
separately still pay separately. A couple in ZY, which files everyone individually and has no such election, shares
one. ``shared_waterfall=True`` / ``False`` overrides the default.

**Sizing.** ZY taxes each spouse alone: 10% of income up to 10,000 ZYD, 30% above. Ann has a 24,000 ZYD pension a
year, Bob none. By July 2026 Ann has booked 14,000 ZYD of it, above the 10,000 bracket, and Bob nothing. A
tax-deferred draw of 5,000 taken from Ann's account is Ann's income: it costs 30% x 5,000 = **1,500 ZYD**. Named
on the head (Bob), as the waterfall did before, it would have cost 10% x 5,000 = 500.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.federal import FilingStatus
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax.income import IncomeEntry, IncomeType
from .stub_countries import ZYTaxSystem, register_stub_countries, stub_fx_config


def _us_couple(*, shared=None, separate=False):
    model = LifeModel(start_year=2026, end_year=2026, config=FinancialConfig())
    family = Family(model, shared_waterfall=shared)
    pat = Person(family, "Pat", 50, 65, Spending(model, base_annual=0), state="TX")
    sam = Person(family, "Sam", 50, 65, Spending(model, base_annual=0), state="TX")
    pat.get_married(sam)
    if separate:
        pat.filing_status = sam.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
    return model, family, pat, sam


class TestGrouping(unittest.TestCase):
    def test_us_couples_keep_todays_grouping_by_default(self):
        _, family, pat, sam = _us_couple()
        self.assertEqual([u.members for u in PaymentUnit.build(family)], [[pat, sam]])
        _, family, pat, sam = _us_couple(separate=True)
        self.assertEqual([u.members for u in PaymentUnit.build(family)], [[pat], [sam]])

    def test_the_household_rule_overrides_the_default(self):
        _, family, pat, sam = _us_couple(shared=True, separate=True)
        self.assertEqual([u.members for u in PaymentUnit.build(family)], [[pat, sam]])
        _, family, pat, sam = _us_couple(shared=False)
        self.assertEqual([u.members for u in PaymentUnit.build(family)], [[pat], [sam]])
        with self.assertRaises(TypeError):
            Family(LifeModel(start_year=2026, end_year=2026), shared_waterfall="yes")

    def test_a_zy_couple_shares_one_waterfall(self):
        register_stub_countries(self, zy=ZYTaxSystem())
        model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=stub_fx_config())
        family = Family(model)
        ann = Person(family, "Ann", 70, 65, Spending(model, base_annual=12_000), country="ZY")
        bob = Person(family, "Bob", 70, 65, Spending(model, base_annual=12_000), country="ZY")
        ann.get_married(bob)
        # No U.S. election covers them: even a separate status left on their (unconnected) U.S. profile is ignored.
        ann.filing_status = bob.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        BankAccount(ann, company="ZY Bank", balance=100_000, interest_pct=0.0, currency="ZYD")
        (unit,) = PaymentUnit.build(family)
        self.assertEqual(unit.members, [ann, bob])
        self.assertEqual(len(unit.coordinator.filing_units("ZY")), 2)  # ZY files them individually
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
        # Bob has no bank: the shared waterfall paid his spending from Ann's, so he never borrowed.
        self.assertEqual((ann.debt, bob.debt), (0, 0))
        self.assertAlmostEqual(ann.bank_accounts[0].balance, 100_000 - 4 * 12_000, places=2)


class TestSizingAcrossReturns(unittest.TestCase):
    def test_each_members_share_of_a_draw_is_taxed_on_their_own_return(self):
        register_stub_countries(self, zy=ZYTaxSystem())
        model = LifeModel(start_year=2026, end_year=2026, seed=1, config=stub_fx_config())
        family = Family(model)
        bob = Person(family, "Bob", 70, 65, Spending(model, base_annual=0), country="ZY")
        ann = Person(family, "Ann", 70, 65, Spending(model, base_annual=0), country="ZY")
        bob.get_married(ann)
        BankAccount(bob, company="ZY Bank", balance=1_000, interest_pct=0.0, currency="ZYD")
        TraditionalIRA(owner=ann, balance=100_000, growth_pct=0, currency="ZYD")
        Pension(ann, company="ZY Fund", vesting_years=0, benefit_annual=24_000, jurisdiction="ZY", currency="ZYD")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(7):
                model.step()  # January through July
        (unit,) = PaymentUnit.build(family)
        self.assertEqual(unit.members[0], bob)
        coordinator = unit.coordinator
        self.assertFalse(coordinator.single_return())
        entries = unit._prospective_entries(5_000.0)
        self.assertEqual([member for member, _ in entries], [ann])
        base = coordinator.tax_with()
        self.assertAlmostEqual(coordinator.tax_with(entries) - base, 1_500.0, places=6)
        on_head = ((bob, IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 5_000.0, currency="ZYD")),)
        self.assertAlmostEqual(coordinator.tax_with(on_head) - base, 500.0, places=6)

    def test_us_households_keep_the_single_entry(self):
        _, family, _pat, _sam = _us_couple()
        (unit,) = PaymentUnit.build(family)
        self.assertTrue(unit.coordinator.single_return())


if __name__ == "__main__":
    unittest.main()
