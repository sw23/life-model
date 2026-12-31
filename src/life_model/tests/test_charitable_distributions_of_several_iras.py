# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A qualified charitable distribution (IRC §408(d)(8)) of somebody with several IRAs comes from them in the order of their
list: their own, then those a late spouse left, whichever was built first and whoever is listed first in the marriage."""

import unittest

from ..account.bank import BankAccount
from ..charity.donation import Donation, DonationType
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


class TestTheOrder(unittest.TestCase):
    def test_a_survivors_own_ira_comes_first(self):
        """Kim leaves Lee an IRA in 2026. Of Lee's gift of 5,000 in 2027, 3,000 are in Lee's own; the rest comes from Kim's."""
        for built_first in ("Kim", "Lee"):
            for head in ("Kim", "Lee"):
                with self.subTest(built_first=built_first, head=head):
                    model = LifeModel(start_year=2026, end_year=2027, checks="strict")
                    family = Family(model)
                    names = ("Kim", "Lee") if built_first == "Kim" else ("Lee", "Kim")
                    people, iras = {}, {}
                    for name in names:
                        person = people[name] = Person(family, name, 71, 65, Spending(model, 0))
                        BankAccount(person, company="Bank", balance=50_000, interest_pct=0)
                    for name in names:
                        iras[name] = TraditionalIRA(
                            people[name],
                            balance=40_000 if name == "Kim" else 3_000,
                            growth_pct=5 if name == "Kim" else 0,
                        )
                    lee, kim = people["Lee"], people["Kim"]
                    (kim if head == "Kim" else lee).get_married(lee if head == "Kim" else kim)
                    gift = Donation(lee, "Food Bank", 5_000, donation_type=DonationType.QCD)
                    gift.annual_amount = 0
                    LifeEvents(
                        model,
                        [
                            LifeEvent(2026, "death", kim.die, month=6),
                            LifeEvent(2026, "gift", lambda one=gift: setattr(one, "annual_amount", 5_000), month=7),
                        ],
                    )
                    model.run()
                    given = {
                        entry.from_account: entry.amount
                        for entry in model.ledger.entries
                        if entry.year == 2027 and entry.kind == "gift"
                    }
                    labels = {name: f"TraditionalIRA:{ira.unique_id}" for name, ira in iras.items()}
                    self.assertEqual(given, {labels["Lee"]: 3_000, labels["Kim"]: 2_000})

    def test_every_ira_starts_the_year_with_its_basis(self):
        """The gift recovers basis when the IRAs have nothing else to give (§408(d)(8)(D)): line 2 of the year's form is what
        they had before it."""
        model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        alex = Person(Family(model), "Alex", 72, 65, Spending(model, 0))
        BankAccount(alex, company="Bank", balance=50_000, interest_pct=0)
        iras = [TraditionalIRA(alex, balance=3_000, nondeductible_basis=3_000, growth_pct=0) for _ in range(2)]
        Donation(alex, "Food Bank", 3_000, donation_type=DonationType.QCD)
        model.run()
        self.assertEqual([ira.basis_at_year_start[2026] for ira in iras], [3_000, 3_000])
        self.assertAlmostEqual(sum(ira.nondeductible_basis for ira in iras), 3_000)


if __name__ == "__main__":
    unittest.main()
