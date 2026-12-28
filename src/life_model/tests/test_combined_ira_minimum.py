# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The required minimum distributions of an owner's traditional IRAs are one total, which can come from any of them
(Treas. Reg. §1.408-8(e)): splitting the money into several IRAs changes nothing. A 401(k)'s minimum stays its own, and so
does a spouse's."""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..charity.donation import Donation, DonationType
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..countries.us.policies import convert_to_roth
from ..invariants import InvariantError
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


def _retiree(*balances: float, start_month: int = 1, family=None, name: str = "Lee"):
    model = (
        family.model if family else LifeModel(start_year=2026, start_month=start_month, end_year=2027, checks="strict")
    )
    lee = Person(family or Family(model), name, 77, 65, Spending(model, 0))
    BankAccount(lee, company="Bank", balance=50_000, interest_pct=0)
    return model, lee, [TraditionalIRA(lee, balance=balance, growth_pct=0) for balance in balances]


def _distributed(model) -> float:
    return sum(e.amount for e in model.ledger.entries if e.kind in ("rmd", "withdrawal", "gift"))


class TestSplittingChangesNothing(unittest.TestCase):
    def _year(self, *balances: float, withdrawal: float, start_month: int = 1) -> tuple[float, float]:
        """What the year distributes with a withdrawal after the third month, and the minimum."""
        model, lee, iras = _retiree(*balances, start_month=start_month)
        for _ in range(3):
            model.step()
        minimum = sum(ira.rmd_for_year for ira in iras)
        withdraw_from_traditional_iras(lee, withdrawal)
        while model.year == 2026:
            model.step()
        return _distributed(model), minimum

    def test_a_large_withdrawal_covers_every_ira(self):
        whole, _ = self._year(800_000, withdrawal=60_000)
        for balances in ((400_000, 400_000), (100_000, 500_000, 200_000), (700_000, 100_000)):
            with self.subTest(balances=balances):
                self.assertAlmostEqual(self._year(*balances, withdrawal=60_000)[0], whole, places=2)

    def test_a_small_withdrawal_leaves_the_total_as_it_was(self):
        for balances in ((800_000,), (400_000, 400_000), (100_000, 500_000, 200_000)):
            for start_month in (1, 7):
                with self.subTest(balances=balances, start_month=start_month):
                    taken, minimum = self._year(*balances, withdrawal=5_000, start_month=start_month)
                    self.assertAlmostEqual(taken, minimum, places=2)

    def test_an_excess_is_counted_once(self):
        # 6,000 is more than the first IRA's own minimum by about 1,633, which the other two share.
        taken, minimum = self._year(100_000, 350_000, 350_000, withdrawal=6_000)
        self.assertAlmostEqual(taken, minimum, places=2)

    def test_without_other_withdrawals_each_pays_its_twelfths(self):
        model, _, iras = _retiree(300_000, 500_000)
        while model.year == 2026:
            model.step()
        for ira, balance in zip(iras, (300_000, 500_000), strict=True):
            self.assertAlmostEqual(balance - ira.balance, balance / 22.9, places=2)


class TestWhatIsNotCombined(unittest.TestCase):
    def test_a_401k_keeps_its_own(self):
        model, lee, _ = _retiree(400_000)
        plan = Job401kAccount(owner=lee, pretax_balance=400_000, growth_pct=0)
        model.step()
        withdraw_from_traditional_iras(lee, 60_000)
        while model.year == 2026:
            model.step()
        self.assertAlmostEqual(400_000 - plan.pretax_balance, 400_000 / 22.9, places=2)

    def test_a_spouse_keeps_their_own(self):
        model, lee, _ = _retiree(400_000)
        _, sam, (theirs,) = _retiree(400_000, family=lee.family, name="Sam")
        lee.get_married(sam)
        model.step()
        withdraw_from_traditional_iras(lee, 60_000)
        while model.year == 2026:
            model.step()
        self.assertAlmostEqual(400_000 - theirs.balance, 400_000 / 22.9, places=2)

    def test_a_deceased_owner_s_minimum_is_not_covered_by_the_heir_s(self):
        model, lee, (his,) = _retiree(400_000)
        _, sam, _ = _retiree(400_000, family=lee.family, name="Sam")
        lee.get_married(sam)
        model.step()
        his.person = sam  # as an inheriting spouse holds it
        model.registries.traditional_iras.unregister(lee, his)
        model.registries.traditional_iras.register(sam, his)
        for ira in sam.traditional_iras:
            if ira is not his:
                ira.distribute(60_000)
        self.assertAlmostEqual(his.minimum.remaining(), his.rmd_for_year * 11 / 12, places=2)


class TestGiftsAndConversions(unittest.TestCase):
    def test_a_charitable_distribution_beyond_one_ira_s_minimum_counts_for_the_others(self):
        model, lee, _ = _retiree(400_000, 400_000)
        Donation(lee, "Charity", 30_000, donation_type=DonationType.QCD)
        while model.year == 2026:
            model.step()
        gift = sum(e.amount for e in model.ledger.entries if e.kind == "gift")
        self.assertEqual(gift, 30_000)
        self.assertAlmostEqual(_distributed(model), 800_000 / 22.9, places=2)

    def test_a_conversion_from_one_ira_first_takes_the_total(self):
        for withdrawal in (0, 60_000):
            with self.subTest(withdrawal=withdrawal):
                model, lee, (first, second) = _retiree(400_000, 400_000)
                RothIRA(lee, balance=0)
                model.step()
                first.distribute(withdrawal)
                before = _distributed(model)
                convert_to_roth(lee, 50_000, source=second)
                due = 0 if withdrawal else 800_000 / 22.9 * 11 / 12
                self.assertAlmostEqual(_distributed(model) - before, due, places=2)

    def test_converting_from_every_ira_takes_the_total_once(self):
        model, lee, _ = _retiree(100_000, 350_000, 350_000)
        model.step()
        withdraw_from_traditional_iras(lee, 6_000)
        convert_to_roth(lee, 50_000)
        while model.year == 2026:
            model.step()
        self.assertAlmostEqual(_distributed(model), 800_000 / 22.9, places=2)


class TestTheStrictCheck(unittest.TestCase):
    def test_a_combined_shortfall_is_reported_once(self):
        model, _, _ = _retiree(400_000, 400_000)
        unpaid = mock.patch.object(TraditionalIRA, "pre_step", lambda self: None)
        with unpaid, self.assertRaises(InvariantError) as raised:
            model.step_year()
        message = str(raised.exception)
        self.assertEqual(message.count("rmd_minimum"), 1)
        self.assertIn(f"required {800_000 / 22.9:,.2f}", message)


if __name__ == "__main__":
    unittest.main()
