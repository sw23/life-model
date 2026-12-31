# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What of a gift straight from an IRA to a charity is taxed, recovers basis and is deductible (IRC §408(d)(8)).

* (B), last sentence, and (D): it is a qualified charitable distribution up to what would be taxed had all the IRAs been
  distributed in the year; the rest returns basis, and can be deducted (Pub. 590-B, "Qualified charitable distributions",
  the example of Amy).
* (A): the exclusion is less by the IRA contributions deducted for the years in which the person was 70½ or older, as far as
  they have not reduced it before (Pub. 590-B, "Offset of QCDs by amounts contributed after age 70½", the example of Jim, and
  the worksheet of Appendix D). What is taxed so can be deducted ((E))."""

import unittest

from ..account.bank import BankAccount
from ..charity.donation import Donation, DonationType
from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import RothConversionPolicy
from ..countries.us.profile import us_profile
from ..invariants import check_model
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import HouseholdSpec, build_model, dumps, loads, validate_spec
from ..spec.extract import spec_from_model
from ..work.job import Job, Salary


class _Case(unittest.TestCase):
    def start(self, year, end_year=None, *, age, wages=0, covered=False):
        self.model = LifeModel(start_year=year, end_year=end_year or year, checks="strict")
        self.amy = self.person("Amy", age)
        if wages:
            job = Job(self.amy, company="Acme", role="Clerk", salary=Salary(self.model, base_annual=wages, raise_pct=0))
            if covered:
                Job401kAccount(job, after_tax_contrib_pct=1, growth_pct=0)

    def person(self, name, age):
        person = Person(Family(self.model), name, age, 99, Spending(self.model, 0), state="TX")
        BankAccount(person, company=f"{name}'s bank", balance=200_000, interest_pct=0)
        return person

    def ira(self, *, growth_pct=0, **position):
        self.account = TraditionalIRA(self.amy, growth_pct=growth_pct, **position)
        return self.account

    def give(self, amount, year, *, kind=DonationType.QCD, **terms):
        return Donation(self.amy, "Charity", amount, kind, start_year=year, end_year=year, **terms)

    def finish(self):
        while not self.model.is_finished:
            self.model.step()
        self.assertEqual(check_model(self.model), [])

    def filed(self, year):
        (filed,) = [r for r in self.model.tax_returns.for_year(year) if "Amy" in r.member_names]
        return filed


class TestMoreThanWouldBeTaxed(_Case):
    """Amy, 75, gives 25,000 of an IRA of 30,000 with 10,000 of basis."""

    def gift(self, *, growth_pct=0, wages=0):
        self.start(2025, age=75, wages=wages)
        self.ira(balance=30_000, nondeductible_basis=10_000, growth_pct=growth_pct)
        self.give(25_000, 2025)

    def test_the_publication_s_example(self):
        self.gift(wages=40_000)
        self.finish()
        filed = self.filed(2025)
        self.assertAlmostEqual(filed.ira_distributions_gross, 25_000)  # line 4a
        self.assertAlmostEqual(filed.ira_distributions_taxable, 0)  # line 4b
        self.assertAlmostEqual(self.account.nondeductible_basis, 5_000)
        self.assertAlmostEqual(self.account.balance, 5_000)
        self.assertAlmostEqual(filed.itemized_components["charity"], 5_000)

    def test_at_once(self):
        # The basis is right for whatever comes out or is saved before the year end.
        self.gift()
        self.model.step()
        self.assertAlmostEqual(self.account.nondeductible_basis, 5_000)

    def test_the_value_at_the_year_end(self):
        # The IRA earns 1,050 on the 5,000 left, so 21,050 of all that is in it is taxable and only 3,950 of the gift is not.
        self.gift(growth_pct=21)
        self.finish()
        self.assertAlmostEqual(self.account.balance, 6_050)
        self.assertAlmostEqual(self.account.nondeductible_basis, 10_000 - 3_950)
        self.assertAlmostEqual(self.filed(2025).itemized_components["charity"], 0)  # no income, no deduction

    def test_a_death_in_the_year(self):
        self.gift()
        ben = self.person("Ben", 40)
        self.amy.estate_beneficiary = ben
        LifeEvents(self.model, [LifeEvent(2025, "death", self.amy.die, month=6)])
        self.finish()
        (inherited,) = self.model.registries.inherited_pretax_accounts.get_items(ben)
        self.assertIsInstance(inherited, InheritedPretaxAccount)
        self.assertAlmostEqual(inherited.basis, 5_000)

    def test_a_gift_to_nobody_who_is_a_charity(self):
        # (B)(i): it comes from the bank, and nothing of it is deducted.
        self.gift(wages=40_000)
        for gift in self.amy.donations:
            gift.qualified_charity = False
        self.finish()
        self.assertAlmostEqual(self.account.nondeductible_basis, 10_000 * (1 - 30_000 / 24.6 / 30_000))  # the minimum
        self.assertAlmostEqual(self.filed(2025).itemized_components["charity"], 0)


class TestContributionsDeductedSince70(_Case):
    def test_the_publication_s_example(self):
        # Jim, 70½ in 2023, deducts 5,000 for 2024 and for 2025, and gives 6,000 in 2025 and 6,500 in 2026: nothing of the first
        # is excluded, and 2,500 of the second.
        self.start(2024, 2026, age=71, wages=50_000)
        self.ira(balance=100_000)
        self.account.contribute(5_000)
        LifeEvents(self.model, [LifeEvent(2025, "contribution", lambda: self.account.contribute(5_000))])
        self.give(6_000, 2025)
        self.give(6_500, 2026)
        self.finish()
        self.assertEqual([self.filed(year).ira_distributions_gross for year in (2024, 2025, 2026)], [0, 6_000, 6_500])
        taxed = [self.filed(year).ira_distributions_taxable for year in (2024, 2025, 2026)]
        self.assertEqual([round(amount, 2) for amount in taxed], [0, 6_000, 4_000])
        self.assertEqual(us_profile(self.amy).deducted_after_70_half, 0)

    def test_the_year_s_own_deduction(self):
        # 50,000 of wages less 5,000, and 5,000 of the 6,000 given, which an itemizer deducts (after the floor of 0.5% of the
        # AGI in 2026, 250).
        self.start(2026, age=71, wages=50_000)
        self.ira(balance=100_000).contribute(5_000)
        self.give(6_000, 2026)
        self.finish()
        self.assertAlmostEqual(self.filed(2026).agi, 50_000)
        self.assertAlmostEqual(self.filed(2026).itemized_components["charity"], 5_000 - 250)

    def test_a_deduction_from_before_70_does_not_count(self):
        # Born in July 1955, Amy is 70½ in January 2026: a contribution for 2025 does not count, one for 2026 does.
        for year, counted in ((2025, 0), (2026, 5_000)):
            with self.subTest(year=year):
                self.start(2025, 2026, age=0, wages=50_000)
                self.amy.birth_year, self.amy.birth_month = 1955, 7
                self.ira(balance=100_000)
                LifeEvents(self.model, [LifeEvent(year, "contribution", lambda: self.account.contribute(5_000))])
                self.finish()
                self.assertAlmostEqual(us_profile(self.amy).deducted_after_70_half, counted)

    def test_a_deduction_that_the_income_limits(self):
        # The income that limits the deduction leaves the deduction itself out (§219(g)(3)(A)(ii)), so only what earlier years
        # have left, 2,000, is taxed in it: 84,000 + 2,000 = 86,000, half of the range from 81,000 to 91,000, and 4,300 of 8,600
        # deducted. In all 6,300 of the 7,000 given is then taxed.
        self.start(2026, age=71, wages=84_000, covered=True)
        self.ira(balance=100_000).contribute(8_600)
        us_profile(self.amy).deducted_after_70_half = 2_000
        self.give(7_000, 2026)
        self.finish()
        filed = self.filed(2026)
        self.assertAlmostEqual(filed.adjustments["ira_deduction"], 4_300)
        self.assertAlmostEqual(filed.ira_distributions_taxable, 6_300)
        self.assertAlmostEqual(filed.agi, 84_000 + 6_300 - 4_300)

    def test_a_conversion_to_the_top_of_a_bracket_counts_it(self):
        self.start(2026, age=71, wages=84_000, covered=True)
        self.ira(balance=900_000, nondeductible_basis=90_000, growth_pct=6).contribute(8_600)
        us_profile(self.amy).deducted_after_70_half = 2_000
        RothIRA(self.amy)
        self.give(9_000, 2026)
        self.amy.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=24)
        self.finish()
        self.assertAlmostEqual(self.filed(2026).taxable_ordinary_income, 201_775, delta=1)


class TestTheSpec(unittest.TestCase):
    def spec(self, *, age=73, iras=1, **history):
        data = {
            "spec_version": 2,
            "meta": {"name": "A gift", "start_year": 2026, "end_year": 2028, "default_state": "TX"},
            "people": [
                {
                    "id": "alex",
                    "name": "Alex",
                    "age": age,
                    "retirement_age": 75,
                    "spending": {"amount_annual": 0},
                    "accounts": [
                        {"kind": "bank", "id": "bank", "balance": 50_000, "interest_pct": 0},
                        *(
                            {"kind": "traditional_ira", "id": f"ira{i}", "balance": 100_000, "growth_pct": 0}
                            for i in range(iras)
                        ),
                    ],
                    **({"tax_history": {"us": history}} if history else {}),
                    "giving": [
                        {"kind": "donation", "charity": "Food Bank", "amount_annual": 6_000, "donation_type": "qcd"}
                    ],
                }
            ],
        }
        return HouseholdSpec.model_validate(data)

    def excluded(self, model):
        model.run()
        returns = model.tax_returns.values()
        return {r.year: round(r.ira_distributions_gross - r.ira_distributions_taxable) for r in returns}

    def test_what_earlier_years_deducted(self):
        self.assertEqual(self.excluded(build_model(self.spec())), {2026: 6_000, 2027: 6_000, 2028: 6_000})
        model = build_model(self.spec(ira_deducted_after_70_half=9_000))
        self.assertEqual(self.excluded(model), {2026: 0, 2027: 3_000, 2028: 6_000})

    def test_it_is_the_person_s(self):
        # The offset is the taxpayer's (IRC §408(d)(8)(A)), however many IRAs they have, and none of them takes it.
        model = build_model(self.spec(iras=2, ira_deducted_after_70_half=9_000))
        self.assertEqual(self.excluded(model), {2026: 0, 2027: 3_000, 2028: 6_000})
        data = self.spec().model_dump(mode="json")
        data["people"][0]["accounts"][1]["deducted_after_70_half"] = 9_000
        with self.assertRaisesRegex(ValueError, "deducted_after_70_half"):
            HouseholdSpec.model_validate(data)

    def test_saved_without_an_ira(self):
        model = build_model(self.spec(iras=0, ira_deducted_after_70_half=9_000))
        self.assertIn("ira_deducted_after_70_half: 9000", dumps(spec_from_model(model)))

    def test_saved(self):
        model = build_model(self.spec(ira_deducted_after_70_half=9_000))
        self.assertIn("ira_deducted_after_70_half: 9000", dumps(spec_from_model(model)))
        model.step_year()
        text = dumps(spec_from_model(model))
        self.assertIn("ira_deducted_after_70_half: 3000", text)
        self.assertEqual(self.excluded(build_model(loads(text))), {2027: 3_000, 2028: 6_000})
        model.step_year()
        self.assertNotIn("tax_history", dumps(spec_from_model(model)))

    def test_somebody_who_is_too_young(self):
        spec = self.spec(age=65, ira_deducted_after_70_half=9_000)
        found = [f.path for f in validate_spec(spec) if f.code == "deducted_before_70_half"]
        self.assertEqual(found, ["people[0].tax_history.us.ira_deducted_after_70_half"])


if __name__ == "__main__":
    unittest.main()
