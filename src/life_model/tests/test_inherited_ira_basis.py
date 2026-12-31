# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The basis in IRAs that pass on at a death: whose Form 8606 recovers it.

* What somebody other than the spouse inherits has a form of its own, apart from the heir's IRAs (Form 8606 instructions,
  "More than one Form 8606 required"; Pub. 590-B, "IRA with basis"). As on the owner's own form, the untaxed share of
  the year's distributions is the basis (line 3) over the value at the year end with those distributions (line 9).
* A surviving spouse takes the late spouse's IRAs over as their own, with the basis that the form of the late spouse's last
  year leaves (line 14): the same dollar is not recovered twice.
* The form of somebody who died goes by the value at the date of death (Pub. 590-B, "IRA with basis")."""

import random
import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..countries.us.policies import convert_to_roth
from ..invariants import check_model
from ..ledger import account_label
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary


class _Case(unittest.TestCase):
    def start(self, end_year=2026):
        self.model = LifeModel(start_year=2026, end_year=end_year, checks="strict")
        self.family = Family(self.model)
        self.events = []

    def person(self, name, wages=0, *, age=60, covered=False, cash=200_000, spending=0) -> Person:
        person = Person(self.family, name, age, 95, Spending(self.model, spending), state="TX")
        BankAccount(person, company=f"{name}'s bank", balance=cash, interest_pct=0)
        if wages:
            salary = Salary(self.model, base_annual=wages, raise_pct=0)
            job = Job(person, company=f"{name} Co", role="Clerk", salary=salary)
            if covered:
                Job401kAccount(job, after_tax_contrib_pct=1, growth_pct=0)
        return person

    def at(self, month, do, year=2026):
        self.events.append(LifeEvent(year, "event", do, month=month))

    def finish(self):
        LifeEvents(self.model, self.events)
        self.model.run()
        self.assertEqual(check_model(self.model), [])

    def agi(self, name, year=2026):
        (filed,) = [r for r in self.model.tax_returns.for_year(year) if name in r.member_names]
        return filed.agi

    def inherited(self) -> "list[InheritedPretaxAccount]":
        return [agent for agent in self.model.agents if isinstance(agent, InheritedPretaxAccount)]


class TestAnHeirWithIRAsOfTheirOwn(_Case):
    def test_each_has_its_own_basis(self):
        # Bo's own IRA: 10,000 of basis in 100,000, and 20,000 out a year. 2026: 20,000 x 10,000 / 100,000 = 2,000 untaxed;
        # 2027: 20,000 x 8,000 / 80,000; 2028: 20,000 x 6,000 / 60,000. Alex's: 50,000 of basis in 100,000, and 10,000 out in
        # 2027 and in 2028, half of it untaxed.
        self.start(2028)
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=100_000, nondeductible_basis=50_000, growth_pct=0)
        own = TraditionalIRA(bo, balance=100_000, nondeductible_basis=10_000, growth_pct=0)
        self.at(1, alex.die)
        for year in (2026, 2027, 2028):
            self.at(6, lambda: withdraw_from_traditional_iras(bo, 20_000), year)
        self.finish()
        self.assertAlmostEqual(self.agi("Bo", 2026), 18_000)
        self.assertAlmostEqual(self.agi("Bo", 2027), 18_000 + 5_000)
        self.assertAlmostEqual(self.agi("Bo", 2028), 18_000 + 5_000)
        self.assertAlmostEqual(own.nondeductible_basis, 4_000)
        (inherited,) = self.inherited()
        self.assertAlmostEqual(inherited.basis, 40_000)


class TestASurvivorWhoConverts(_Case):
    def couple(self):
        """300,000 of wages in the year, which allow a couple in workplace plans no deduction: Alex's 7,500 are basis."""
        self.start()
        alex = self.person("Alex", 400_000, age=45, covered=True)
        bo = self.person("Bo", 200_000, age=45, covered=True)
        alex.get_married(bo)
        self.alexs, self.bos = TraditionalIRA(alex, growth_pct=0), TraditionalIRA(bo, balance=50_000, growth_pct=0)
        for person in (alex, bo):
            RothIRA(person, growth_pct=0)
        self.alexs.contribute(7_500)
        self.at(3, alex.die)
        self.at(6, lambda: convert_to_roth(bo, 10_000, source=self.bos))
        return alex

    def test_the_late_spouse_has_used_the_basis(self):
        # Alex's form: 7,500 converted, all of it basis. Nothing is left for Bo's 10,000.
        alex = self.couple()
        self.at(2, lambda: convert_to_roth(alex, 7_500, source=self.alexs))
        self.finish()
        self.assertAlmostEqual(self.agi("Bo"), 300_000 + 10_000)
        self.assertAlmostEqual(self.alexs.nondeductible_basis + self.bos.nondeductible_basis, 0)

    def test_the_late_spouse_has_left_it(self):
        # Bo's form: 7,500 over the 47,500 left and the 10,000 converted.
        self.couple()
        self.finish()
        untaxed = 10_000 * 7_500 / 57_500
        self.assertAlmostEqual(self.agi("Bo"), 300_000 + 10_000 - untaxed)
        self.assertAlmostEqual(self.alexs.nondeductible_basis + self.bos.nondeductible_basis, 7_500 - untaxed)


class TestTheFormOfAnInheritedIRA(_Case):
    def test_the_year_end_value(self):
        # 100,000 with 23,780 of basis pays a tenth on January 1. The 90,000 left grow 21% to 108,900 by December 31. Line 6:
        # 108,900; line 7: 10,000; line 9: 118,900; line 10: 23,780 / 118,900 = 0.2; line 12: 2,000 untaxed; line 14: 21,780.
        self.start()
        bo = self.person("Bo", age=50)
        account = InheritedPretaxAccount(bo, 100_000, "Alex", basis=23_780, first_year=2026, growth_pct=21)
        self.finish()
        self.assertAlmostEqual(account.balance, 108_900, places=2)
        self.assertAlmostEqual(self.agi("Bo"), 8_000, places=2)
        self.assertAlmostEqual(account.basis, 21_780, places=2)

    def test_two_owners_have_two_forms(self):
        self.start()
        bo = self.person("Bo", age=50)
        with_basis = InheritedPretaxAccount(bo, 100_000, "Alex", basis=50_000, first_year=2026, growth_pct=0)
        InheritedPretaxAccount(bo, 100_000, "Casey", first_year=2026, growth_pct=0)
        self.finish()
        self.assertAlmostEqual(self.agi("Bo"), 5_000 + 10_000)
        self.assertAlmostEqual(with_basis.basis, 45_000)

    def test_a_spent_account_returns_all_of_its_basis(self):
        # What the heir takes out while the account grows is half basis; the year returns all 50,000 of it.
        self.start()
        bo = self.person("Bo", age=50)
        InheritedPretaxAccount(bo, 90_000, "Alex", basis=50_000, first_year=2027, growth_pct=21)
        paid = []
        for month in (6, 12):
            self.at(month, lambda: paid.append(InheritedPretaxAccount.withdraw_for(bo, 60_000)))
        self.finish()
        self.assertLess(sum(paid), 120_000)
        self.assertAlmostEqual(self.agi("Bo"), sum(paid) - 50_000)

    def test_the_contributions_of_the_last_year_are_in_it(self):
        # Alex earned 25,000 a month in a workplace plan: nothing of the 7,500 is deductible, which the last return finds in
        # December. With the 1% of four months' pay that went after tax into the workplace plan, 8,500 of the 16,000 are
        # basis. Bo has drawn 5,000 by then: 5,000 x 8,500 / 16,000 = 2,656.25 untaxed.
        self.start()
        alex, bo = self.person("Alex", 300_000, age=45, covered=True), self.person("Bo", age=22)
        TraditionalIRA(alex, balance=7_500, growth_pct=0).contribute(7_500)
        self.at(4, alex.die)
        self.at(6, lambda: InheritedPretaxAccount.withdraw_for(bo, 5_000))
        self.finish()
        self.assertAlmostEqual(self.agi("Alex"), 100_000)
        self.assertAlmostEqual(self.agi("Bo"), 5_000 - 2_656.25)
        self.assertAlmostEqual(sum(account.basis for account in self.inherited()), 8_500 - 2_656.25)


class TestTwoDeathsInAYear(_Case):
    def test_an_heir_who_dies_too(self):
        # Alex, 200,000 with 40,000 of basis, takes 20,000 in January and dies in March, when the 180,000 have grown. Bo has
        # the money and takes 60,000, and dies in September; Casey takes 30,000. Each form begins with the basis the one
        # before leaves, over the value at the death.
        self.start()
        people = alex, bo, casey = [self.person(name, age=50) for name in ("Alex", "Bo", "Casey")]
        ira = TraditionalIRA(alex, balance=200_000, nondeductible_basis=40_000, growth_pct=21)
        values = []

        def dies(person):
            accounts = [a for a in (ira, *self.inherited()) if a.balance > 0]
            values.append(sum(a.balance for a in accounts))
            person.die()

        self.at(1, lambda: withdraw_from_traditional_iras(alex, 20_000))
        self.at(3, lambda: dies(alex))
        self.at(6, lambda: InheritedPretaxAccount.withdraw_for(bo, 60_000))
        self.at(9, lambda: dies(bo))
        self.at(11, lambda: InheritedPretaxAccount.withdraw_for(casey, 30_000))
        self.finish()
        (account,) = self.inherited()
        self.assertIs(account.person, casey)
        basis = 40_000.0
        for person, out, value in zip(people, (20_000, 60_000, 30_000), [*values, account.balance], strict=True):
            untaxed = out * basis / (value + out)
            basis -= untaxed
            self.assertAlmostEqual(self.agi(person.name), out - untaxed, msg=person.name)
        self.assertAlmostEqual(account.basis, basis)

    def test_both_spouses(self):
        # The same for a couple: Bo takes Alex's IRA over, and Casey inherits it from Bo.
        self.start()
        alex, bo, casey = [self.person(name, age=62) for name in ("Alex", "Bo", "Casey")]
        alex.get_married(bo)
        ira = TraditionalIRA(alex, balance=200_000, nondeductible_basis=40_000, growth_pct=21)
        values = []

        def dies(person):
            values.append(ira.balance)
            person.die()

        self.at(1, lambda: withdraw_from_traditional_iras(alex, 20_000))
        self.at(3, lambda: dies(alex))
        self.at(6, lambda: withdraw_from_traditional_iras(bo, 60_000))
        self.at(9, lambda: dies(bo))
        self.finish()
        first = 20_000 * 40_000 / (values[0] + 20_000)
        second = 60_000 * (40_000 - first) / (values[1] + 60_000)
        (account,) = self.inherited()
        self.assertIs(account.person, casey)
        self.assertAlmostEqual(account.basis, 40_000 - first - second)


class TestAgainstTheForm(_Case):
    """Random years of a death: the basis left, by whose form it is on, against Form 8606 figured from its lines."""

    @staticmethod
    def line_14(basis, contributed, nondeductible, value, out):
        """The basis left (line 14) with ``out`` distributed (line 7) and ``value`` in the IRAs (line 6); of the year's
        ``contributed``, ``nondeductible`` are basis (line 1)."""
        if out <= 0:
            return basis + nondeductible
        untaxed = out * min(1.0, (basis + nondeductible) / (value + out))
        if 0 < nondeductible:
            # Pub. 590-B, Worksheet 1-1: the untaxed part with all the year's contributions as basis, up to the basis.
            worksheet = out * min(1.0, (basis + contributed) / (value + out))
            untaxed = worksheet if basis + nondeductible >= worksheet else untaxed
        return basis + nondeductible - untaxed

    def compare(self, seed):
        draw = random.Random(seed)
        self.start(2027)
        married, covered = draw.random() < 0.5, draw.random() < 0.7
        people = alex, bo = [
            self.person(
                name,
                draw.choice([0, 120_000, 400_000]),
                age=draw.choice([45, 62, 76]),
                covered=covered,
                cash=draw.choice([3_000, 200_000]),
                spending=draw.choice([0, 40_000]),
            )
            for name in ("Alex", "Bo")
        ]
        if married:
            alex.get_married(bo)
        iras = []
        for person in people:
            balance = draw.choice([0, 50_000, 200_000])
            basis = balance * draw.choice([0, 0.1, 0.5])
            iras.append(
                TraditionalIRA(person, balance=balance, nondeductible_basis=basis, growth_pct=draw.choice([-15, 0, 21]))
            )
            RothIRA(person)
        contributor = draw.choice([0, 1, None])
        if contributor is not None:
            iras[contributor].contribute(6_000)
        start = [ira.nondeductible_basis for ira in iras]
        labels = [account_label(ira) for ira in iras]
        at_death = {}

        def dies():
            at_death.update(value=iras[0].balance, seq=len(self.model.ledger.entries))
            alex.die()

        def take(do, person, amount):
            if not person.is_deceased:
                do(person, amount)

        self.at(draw.choice([2, 4, 8, 12]), dies)
        for person in people:
            for _ in range(draw.choice([1, 2])):
                do = draw.choice([convert_to_roth, withdraw_from_traditional_iras])
                amount = draw.choice([1_000, 9_000, 30_000])
                self.at(draw.randint(1, 12), lambda do=do, person=person, amount=amount: take(do, person, amount))
        LifeEvents(self.model, self.events)
        for _ in range(12):
            self.model.step()

        entries = [entry for entry in self.model.ledger.entries if entry.year == 2026]
        if any("contribution returned" in (entry.cause or "") for entry in entries):
            return 0  # the year's value and contributions are not these

        def out(label, first, last):
            kinds = ("withdrawal", "rmd", "transfer")
            return sum(
                e.amount for e in entries if e.from_account == label and first <= e.seq < last and e.kind in kinds
            )

        seq, end = at_death["seq"], len(self.model.ledger.entries)
        contributed, nondeductible = [0, 0], [0.0, 0.0]
        if contributor is not None:
            name = people[contributor].name
            (filed,) = [r for r in self.model.tax_returns.for_year(2026) if name in r.member_names]
            contributed[contributor] = 6_000
            nondeductible[contributor] = 6_000 - filed.adjustments.get("ira_deduction", 0)
        left = self.line_14(start[0], contributed[0], nondeductible[0], at_death["value"], out(labels[0], 0, seq))
        if married:
            taken = out(labels[1], 0, end) + out(labels[0], seq, end)
            value = sum(ira.balance for ira in iras)
            expected = self.line_14(start[1] + left, contributed[1], nondeductible[1], value, taken)
            self.assertAlmostEqual(sum(ira.nondeductible_basis for ira in iras), expected, places=1)
            return 1
        expected = self.line_14(start[1], contributed[1], nondeductible[1], iras[1].balance, out(labels[1], 0, end))
        self.assertAlmostEqual(iras[1].nondeductible_basis, expected, places=1)
        inherited = iras[0].passed_to
        if inherited is None or out(account_label(inherited), 0, end) > 0:
            return 1
        self.assertAlmostEqual(inherited.basis, left, places=1)
        return 2

    def test_random_households(self):
        compared = 0
        for seed in range(60):
            with self.subTest(seed=seed):
                compared += self.compare(seed)
        self.assertGreater(compared, 50)


if __name__ == "__main__":
    unittest.main()
