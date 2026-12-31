# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A projection of the year's tax counts the HSA contributions still to come, and a couple's HSA limit can depend on the cash
that tax leaves (:mod:`life_model.countries.us.hsa_limit`): neither waits for the other's answer.

On the published 2026 year of the packaged ``tax_years`` table: 8,750 for a couple with family coverage."""

import unittest

from ..countries.us.agents.hsa import HealthSavingsAccount, HSAType
from ..countries.us.profile import us_profile
from ..countries.us.tax.payments import EstimatedPayments
from ..invariants import check_model
from ..people.family import Family
from ..policies import ContributionPlan, available_cash_after_tax
from .test_projected_ira_year import _job, _model, _person


class TestACouplesHSAs(unittest.TestCase):
    """Two spouses with family coverage who each contribute the most they can from the bank."""

    def contributions(self, *, order=(0, 1), asks=False, estimates=False):
        model = _model()
        family = Family(model)
        people = [_person(family, name) for name in ("Alex", "Blake")]
        people[0].get_married(people[1])
        for index in order:
            _job(people[index], 90_000, business=estimates)
            if estimates:
                us_profile(people[index]).estimated_payments = EstimatedPayments(policy="current_year")
            hsa = HealthSavingsAccount(
                people[index], hsa_type=HSAType.FAMILY, growth_pct=0, employer_contribution_annual=0
            )
            people[index].add_contribution_plan(ContributionPlan(hsa, amount_annual="max", source="bank"))
        while not model.is_finished:
            model.step()
            if asks and not model.is_finished:
                for person in people:
                    available_cash_after_tax(person)
        self.assertEqual(check_model(model), [])
        return [
            sum(e.amount for e in model.ledger.entries if e.kind == "contribution" and e.agent_id == person.unique_id)
            for person in people
        ]

    def test_half_each(self):
        for terms in ({}, {"order": (1, 0)}, {"asks": True}, {"estimates": True}):
            with self.subTest(**terms):
                for amount in self.contributions(**terms):
                    self.assertAlmostEqual(amount, 8_750 / 2)


if __name__ == "__main__":
    unittest.main()
