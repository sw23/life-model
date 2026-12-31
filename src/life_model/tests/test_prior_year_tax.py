# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Last year's tax for the estimated tax rules when not the same people file this year's return.

2025 Instructions for Form 2210, line 8: a joint return after separate ones adds both taxes; a separate return after a
joint one takes the filer's share of the joint tax, which is the tax they would have paid on a separate return over
the two together (Treas. Reg. §1.6654-2(e)(1); Pub. 505, chapter 2)."""

import unittest
from dataclasses import replace

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.prior_year_tax import last_year_for_estimates
from ..countries.us.profile import SEPARATE_RETURNS, us_profile
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.payments import EstimatedPayments
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import HouseholdSpec, build_household, spec_from_model
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


class _Couple:
    """Kim and Lee of 45 in Texas, each with a business (``profits``, then ``raises`` percent more a year), who pay by the
    safe harbor."""

    def __init__(self, profits, *, raises=0.0, married=True, end_year=2027, start_month=1, prior=(20_000, 20_000)):
        config = FinancialConfig()
        config.apply_scenario("flat", {"economy": {"inflation": 0.0}})
        self.model = LifeModel(
            start_year=2025, start_month=start_month, end_year=end_year, config=config, checks="strict"
        )
        family = Family(self.model)
        people = []
        for name, profit, tax in zip(("Kim", "Lee"), profits, prior, strict=True):
            person = Person(family, name, 45, 100, Spending(self.model, 0), state="TX")
            BankAccount(person, company="Bank", balance=900_000, interest_pct=0)
            salary = Salary(self.model, base_annual=profit, raise_pct=raises)
            Job(person, company=f"{name}'s", role="Owner", salary=salary, pay=BusinessProfit())
            us_profile(person).estimated_payments = EstimatedPayments(
                policy="safe_harbor", prior_year_tax=tax, prior_year_agi=100_000
            )
            people.append(person)
        self.kim, self.lee = people
        if married:
            self.kim.get_married(self.lee)

    def at(self, year: int, event, *args, month: int = 1) -> None:
        LifeEvents(self.model, [LifeEvent(year, "event", event, *args, month=month)])

    def filed(self, person, year):
        return us_profile(person).tax_returns[year]


def _taxes_alone(profits) -> list[float]:
    """The 2026 tax of Kim and of Lee when they are single all along."""
    couple = _Couple(profits, married=False, end_year=2026)
    couple.model.run()
    return [couple.filed(person, 2026).tax_for_estimates for person in (couple.kim, couple.lee)]


class TestAJointReturnAfterSeparateOnes(unittest.TestCase):
    def test_a_marriage_adds_both_taxes(self):
        # Each had an AGI under $150,000 in 2025, so 100% of both taxes, though the two together had more. 90% of the first
        # joint tax is less when the profits stay the same, and far more when they triple.
        for raises in (0, 200):
            with self.subTest(raises=raises):
                couple = _Couple((90_000, 90_000), raises=raises, married=False, end_year=2026)
                couple.at(2026, couple.kim.get_married, couple.lee)
                couple.model.run()
                before = [couple.filed(person, 2025) for person in (couple.kim, couple.lee)]
                joint = couple.filed(couple.kim, 2026)
                self.assertGreater(sum(r.agi for r in before), 150_000)
                harbor = sum(r.tax_for_estimates for r in before)
                self.assertAlmostEqual(
                    joint.required_annual_payment, min(harbor, 0.9 * joint.tax_for_estimates), places=2
                )
                self.assertAlmostEqual(joint.estimated_tax_payments, harbor, places=2)
                self.assertEqual(joint.estimated_tax_penalty, 0)

    def test_a_wedding_in_the_first_year_adds_what_each_paid_before_the_run(self):
        couple = _Couple((200_000, 90_000), married=False, end_year=2025, prior=(9_000, 5_000))
        couple.at(2025, couple.kim.get_married, couple.lee, month=3)
        couple.model.run()
        # The incomes given are 100,000 each: neither is over 150,000.
        self.assertAlmostEqual(couple.filed(couple.kim, 2025).required_annual_payment, 14_000, places=2)

    def test_each_earlier_return_has_its_own_110_percent(self):
        """The test reads "the adjusted gross income shown on the return" (IRC §6654(d)(1)(C)(i)), and what is added is each
        one's tax "as figured earlier" (Instructions for Form 2210, line 8)."""
        couple = _Couple((250_000, 90_000), raises=200, married=False, end_year=2026)
        couple.at(2026, couple.kim.get_married, couple.lee)
        for _ in range(12):
            couple.model.step()
        kim, lee = (couple.filed(person, 2025) for person in (couple.kim, couple.lee))
        self.assertTrue(lee.agi < 150_000 < kim.agi)
        harbor = 1.1 * kim.tax_for_estimates + lee.tax_for_estimates
        couple.model.step_year()
        joint = couple.filed(couple.kim, 2026)
        self.assertAlmostEqual(joint.required_annual_payment, harbor, places=2)
        self.assertAlmostEqual(joint.estimated_tax_payments, harbor, places=2)
        # A household saved in the new year states one return for the couple, which asks for the same payment.
        tax, agi = us_profile(couple.kim).last_year_for_estimates(2026)
        self.assertAlmostEqual(tax * (1.1 if agi > 150_000 else 1.0), harbor, places=2)

    def test_two_incomes_given_before_a_wedding(self):
        couple = _Couple((400_000, 300_000), married=False, end_year=2025, prior=(9_000, 5_000))
        record = us_profile(couple.kim)
        record.estimated_payments = replace(record.estimated_payments, prior_year_agi=160_000)
        couple.at(2025, couple.kim.get_married, couple.lee, month=3)
        couple.model.run()
        required = couple.filed(couple.kim, 2025).required_annual_payment
        self.assertAlmostEqual(required, 1.1 * 9_000 + 5_000, places=2)

    def test_a_couple_from_before_the_run_gave_one_returns_tax_twice(self):
        couple = _Couple((200_000, 90_000), end_year=2025, prior=(14_000, 14_000))
        couple.model.run()
        self.assertAlmostEqual(couple.filed(couple.kim, 2025).required_annual_payment, 14_000, places=2)


class TestASeparateReturnAfterAJointOne(unittest.TestCase):
    def _survivor(self, profits, **options) -> _Couple:
        couple = _Couple(profits, **options)
        couple.at(2026, couple.lee.die, month=12)
        return couple

    def test_a_survivor_takes_their_part(self):
        for profits in ((150_000, 150_000), (200_000, 50_000), (50_000, 200_000)):
            with self.subTest(profits=profits):
                couple = self._survivor(profits)
                couple.model.run()
                kim, lee = _taxes_alone(profits)
                joint = couple.filed(couple.kim, 2026)
                part = kim / (kim + lee) * joint.tax_for_estimates
                self.assertAlmostEqual(
                    couple.filed(couple.kim, 2027).estimated_tax_payments,
                    part * (1.1 if joint.agi > 150_000 else 1.0),
                    delta=0.02 * part,  # (December's profit of the one who died is not earned)
                )

    def test_two_equal_incomes_are_a_half_each(self):
        couple = _Couple((150_000, 150_000))
        us_profile(couple.kim).elect(SEPARATE_RETURNS, first_year=2027)
        couple.model.run()
        joint = couple.filed(couple.kim, 2026)
        for person in (couple.kim, couple.lee):
            own = couple.filed(person, 2027)
            self.assertAlmostEqual(own.estimated_tax_payments, 1.1 * joint.tax_for_estimates / 2, places=2)
            self.assertEqual(own.estimated_tax_penalty, 0)

    def test_the_parts_are_those_of_separate_returns(self):
        couple = _Couple((200_000, 50_000), end_year=2026)
        us_profile(couple.kim).elect(SEPARATE_RETURNS, first_year=2027)
        couple.model.run()
        separate = _Couple((200_000, 50_000), end_year=2026)
        us_profile(separate.kim).elect(SEPARATE_RETURNS)
        separate.model.run()
        kim, lee = (separate.filed(person, 2026).tax_for_estimates for person in (separate.kim, separate.lee))
        joint = couple.filed(couple.kim, 2026)
        tax, agi = last_year_for_estimates([couple.kim], 2027)
        self.assertAlmostEqual(tax, joint.tax_for_estimates * kim / (kim + lee), places=2)
        self.assertEqual(agi, joint.agi)  # the 110% test reads the return's (IRC §6654(d)(1)(C)(i))
        both = tax + last_year_for_estimates([couple.lee], 2027)[0]
        self.assertAlmostEqual(both, joint.tax_for_estimates, places=2)

    def test_a_status_changed_after_the_return_goes_by_the_shares_of_its_tax(self):
        couple = _Couple((150_000, 150_000), end_year=2027)
        for _ in range(24):
            couple.model.step()
        for person in (couple.kim, couple.lee):
            us_profile(person).filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        tax, _ = last_year_for_estimates([couple.kim], 2027)
        self.assertAlmostEqual(tax, couple.filed(couple.kim, 2026).tax_for_estimates / 2, places=2)

    def test_the_part_of_a_year_the_run_began_in(self):
        """The full year's tax is divided, not that of the months of the run."""
        tax = {}
        for start_month in (1, 7):
            couple = _Couple((200_000, 50_000), start_month=start_month, end_year=2026)
            us_profile(couple.kim).elect(SEPARATE_RETURNS, first_year=2026)
            couple.model.step_year()
            tax[start_month], _ = last_year_for_estimates([couple.kim], 2026)
        self.assertAlmostEqual(tax[7], tax[1], places=2)

    def test_figuring_the_parts_changes_nothing_else(self):
        """The year of the joint return is the same whether or not the next one's are separate."""
        frames = []
        for first_year in (2027, 2050):
            couple = _Couple((200_000, 50_000), end_year=2026)
            us_profile(couple.kim).elect(SEPARATE_RETURNS, first_year=first_year)
            frames.append(couple.model.run().model_frame)
        self.assertTrue(frames[0].equals(frames[1]))


class TestASavedHousehold(unittest.TestCase):
    def test_a_survivor_saved_in_the_new_year_pays_the_same(self):
        def person(pid: str, profit: float) -> dict:
            business = {"kind": "self_employed", "business": "Shop", "net_profit_annual": profit, "growth_pct": 0}
            return {
                "id": pid,
                "name": pid.title(),
                "age": 46,
                "birth": "1980-01",
                "gender": "other",
                "retirement_age": 70,
                "spending": {"amount_annual": 0, "growth_pct": "economy"},
                "jobs": [business],
                "accounts": [{"kind": "bank", "company": "Bank", "balance": 400_000, "interest_pct": 0}],
            }

        policy = {"policy": "safe_harbor", "prior_year_tax": 10_000, "prior_year_agi": 60_000}
        spec = {
            "spec_version": 2,
            "meta": {"name": "saved", "start_year": 2026, "end_year": 2030, "default_state": "TX"},
            "people": [person("alex", 200_000), person("lee", 50_000)],
            "relationships": {"marriages": [{"spouses": ["alex", "lee"]}]},
            "estimated_payments": [{"person": "alex", **policy}],
            "events": [{"action": "die", "person": "lee", "at": {"year": 2026, "month": 10}}],
        }
        running = build_household(HouseholdSpec.model_validate(spec))
        for _ in range(12):
            running.model.step()
        saved = spec_from_model(running.model)
        assert saved.estimated_payments is not None
        filed = us_profile(running.people["alex"]).tax_returns[2026]
        self.assertLess(saved.estimated_payments[0].prior_year_tax, 0.99 * filed.tax_for_estimates)
        loaded = build_household(saved)
        paid = []
        for household in (running, loaded):
            household.model.step_year()
            paid.append(us_profile(household.people["alex"]).tax_returns[2027].estimated_tax_payments)
        self.assertAlmostEqual(paid[1], paid[0], places=2)


if __name__ == "__main__":
    unittest.main()
