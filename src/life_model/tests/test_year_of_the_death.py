# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What an heir other than the spouse receives in the year of the death: an HSA's value (IRC §223(f)(8)(B)) and the rest
of the year's required minimum (Treas. Reg. §1.401(a)(9)-5(c)(1), §1.408-8(e)(4)).

Worked figures, by hand:

* An HSA of 100,000 left to a child with no other income in 2026: 100,000 less the standard deduction of 16,100 is 83,900,
  taxed 12,400 at 10%, 38,000 at 12% and 33,500 at 22%: 1,240 + 4,560 + 7,370 = 13,170.
* An owner of 80 with 1,000,000 owes 1,000,000 / 20.2 = 49,504.95 for the year (Uniform Lifetime Table), a twelfth of
  which is 4,125.41. Dying in January, they leave 45,379.54 of it to the heir.
* The regulation's own example: an owner of 75 dies in 2024 with IRAs that began the year at 100,000 and 50,000. The
  minimum is 150,000 / 24.6 = 6,097.56. The owner took 3,000, all of it from the second. Of the 3,097.56 that is left,
  two thirds, 2,065.04, falls on the first and 1,032.52 on the second.
"""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.accounts import died_with_minimums_due
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..ledger import FlowKind
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending

DUE = 1_000_000 / 20.2


def _model(*, mode=None, start=2026, end=2026) -> LifeModel:
    config = FinancialConfig()
    config.model.economy.equity_return = 0.0
    if mode is not None:
        config.model.estate.inherited_pretax_mode = mode
    return LifeModel(start_year=start, end_year=end, config=config, checks="strict")


def _person(family, name, birth, *, dies=None) -> Person:
    model = family.model
    year, month = int(birth[:4]), int(birth[5:])
    age = model.start_year - year - (month > 1)
    death = {} if dies is None else {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": dies}
    person = Person(family, name, age, 45, Spending(model, 0), birth=birth, state="FL", **death)
    BankAccount(person, company="Bank", balance=0, interest_pct=0)
    return person


def _household(month=1, *, born=1946, dies=2026, **options):
    """A model with a child, Kim, and an owner, Pat, who dies in ``month`` of the year ``dies``."""
    model = _model(**options)
    family = Family(model)
    kim = _person(family, "Kim", "1980-01")
    return model, kim, _person(family, "Pat", f"{born}-{month:02d}", dies=dies - born)


def _minimums(model, person=None) -> float:
    """The required minimums paid (to ``person``)."""
    return sum(
        e.amount
        for e in model.ledger.entries
        if e.kind == FlowKind.RMD and (person is None or e.agent_id == person.unique_id)
    )


def _return(model, person, year=2026):
    (found,) = [r for r in model.run().tax_returns.values() if r.year == year and person.name in r.member_names]
    return found


def _inherited(model, person):
    return model.registries.inherited_pretax_accounts.get_items(person)


def _until(model, month):
    while (model.year, model.month) != (2026, month):
        model.step()


class TestAnHSA(unittest.TestCase):
    def test_is_the_heirs_income_for_the_year_and_no_hsa_after(self):
        model, kim, pat = _household()
        HealthSavingsAccount(pat, balance=100_000, growth_pct=0)
        filed = _return(model, kim)
        self.assertAlmostEqual(filed.agi, 100_000)
        self.assertAlmostEqual(filed.other_income_by_source["hsa"], 100_000)
        self.assertAlmostEqual(filed.federal_tax, 13_170)
        self.assertEqual(sum(filed.penalties.values()), 0)
        self.assertEqual(model.registries.hsa_accounts.get_all_items(), [])
        self.assertFalse(any(isinstance(agent, HealthSavingsAccount) for agent in model.agents))
        self.assertEqual(model.registries.accounts_by_kind.get_items(HealthSavingsAccount.kind), [])
        self.assertEqual(model.run().model_frame["HSA Balance"].iloc[-1], 0)
        self.assertAlmostEqual(kim.bank_account_balance, 100_000 - 13_170)

    def test_gets_no_more_employer_money(self):
        model, kim, pat = _household(end=2028)
        HealthSavingsAccount(pat, balance=10_000, employer_contribution_annual=1_000, growth_pct=0)
        model.run()
        self.assertAlmostEqual(kim.bank_account_balance, 11_000)  # January's 1,000 came before the death

    def test_leaves_the_heirs_own_alone(self):
        model, kim, pat = _household()
        own = HealthSavingsAccount(kim, balance=5_000, growth_pct=0)
        HealthSavingsAccount(pat, balance=10_000, growth_pct=0)
        model.run()
        self.assertEqual((kim.hsas, own.balance), ([own], 5_000))

    def test_an_empty_one_ends_too(self):
        model, kim, pat = _household()
        HealthSavingsAccount(pat, balance=0, growth_pct=0)
        model.run()
        self.assertEqual((kim.hsas, kim.bank_account_balance), ([], 0))

    def test_a_spouse_takes_it_over_but_not_one_left_to_a_child(self):
        model, kim, pat = _household()
        lee = _person(kim.family, "Lee", "1950-01")
        pat.get_married(lee)
        taken_over = HealthSavingsAccount(pat, balance=30_000, growth_pct=0)
        left_to_kim = HealthSavingsAccount(pat, balance=20_000, growth_pct=0)
        left_to_kim.beneficiary = kim
        self.assertAlmostEqual(_return(model, kim).agi, 20_000)
        self.assertEqual(_return(model, lee).agi, 0)
        self.assertEqual((lee.hsas, taken_over.balance, kim.hsas), ([taken_over], 30_000, []))
        amounts = [e.amount for e in model.event_log.list if "designated" in (e.cause or "")]
        self.assertEqual(amounts, [20_000])


class TestTheRestOfTheYearsMinimum(unittest.TestCase):
    def test_goes_to_the_heir_as_their_income(self):
        for month in (1, 6, 12):
            for make in (
                lambda pat: TraditionalIRA(pat, balance=1_000_000, growth_pct=0),
                lambda pat: Job401kAccount(owner=pat, pretax_balance=1_000_000, growth_pct=0),
            ):
                with self.subTest(month=month, account=make.__code__.co_names[0]):
                    model, kim, pat = _household(month)
                    make(pat)
                    filed = _return(model, kim)
                    left = DUE * (12 - month) / 12
                    self.assertAlmostEqual(_minimums(model), DUE)
                    self.assertAlmostEqual(_minimums(model, kim), left)
                    self.assertAlmostEqual(filed.ira_distributions_taxable, left)
                    (account,) = _inherited(model, kim)
                    self.assertAlmostEqual(account.balance, 1_000_000 - DUE)

    def test_is_reported_as_a_minimum(self):
        model, _kim, pat = _household(6)
        TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
        frame = model.run().model_frame
        self.assertAlmostEqual(frame["RMDs"].iloc[-1], DUE, places=2)
        events = {e.person_name: e.amount for e in model.event_log.list if e.kind == EventKind.RMD}
        self.assertEqual(set(events), {"Pat", "Kim"})
        self.assertAlmostEqual(events["Kim"], DUE / 2)

    def test_the_ten_years_start_with_what_is_left(self):
        model, kim, pat = _household(end=2027)
        TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
        self.assertAlmostEqual(_return(model, kim, 2027).ira_distributions_taxable, (1_000_000 - DUE) / 10)

    def test_nothing_before_the_required_beginning_date(self):
        # April 1 of the year after the owner reaches 73. The months before the death stay paid.
        for born, month, paid in ((1953, 6, 6), (1952, 3, 3), (1952, 4, 12)):
            with self.subTest(born=born, month=month):
                model, kim, pat = _household(month, born=born)
                TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
                model.run()
                year = 1_000_000 / {1953: 26.5, 1952: 25.5}[born]
                self.assertAlmostEqual(_minimums(model), year * paid / 12)
                self.assertAlmostEqual(_minimums(model, kim), year * (paid - month) / 12)

    def test_the_date_by_birth_year(self):
        # 72 for those born in 1950, 73 for 1951 to 1959, 75 from 1960.
        for born, year, month, due in (
            (1950, 2023, 3, False),
            (1950, 2023, 4, True),
            (1951, 2025, 3, False),
            (1951, 2025, 4, True),
            (1960, 2035, 12, False),
            (1960, 2036, 3, False),
            (1960, 2036, 4, True),
            (1940, 2026, 1, True),
        ):
            with self.subTest(born=born, year=year, month=month):
                owner = _person(Family(_model()), "Pat", f"{born}-01")
                self.assertEqual(died_with_minimums_due(owner, year, month), due)

    def test_the_date_of_those_who_reached_70_and_a_half_before_2020(self):
        # 26 CFR 1.401(a)(9)-2(b)(2)(ii): born before July 1949, 70 1/2 is the age, reached in 2019 at the latest. Born in
        # July or later, it is 72, reached in 2021.
        for born, year, month, due in (
            ("1949-06", 2022, 1, True),
            ("1949-07", 2022, 3, False),
            ("1949-07", 2022, 4, True),
            ("1949-06", 2020, 3, False),
            ("1948-07", 2020, 3, False),
            ("1948-06", 2020, 3, True),
        ):
            with self.subTest(born=born, year=year, month=month):
                owner = _person(Family(_model()), "Pat", born)
                self.assertEqual(died_with_minimums_due(owner, year, month), due)

    def test_an_owner_of_73_who_dies_in_february_2022(self):
        # The heir gets the rest of the year's 1,000,000 / 26.5, ten of its twelve months.
        model, kim, pat = _household(2, born=1949, dies=2022, start=2022, end=2022)
        TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
        model.run()
        self.assertAlmostEqual(_minimums(model, kim), 1_000_000 / 26.5 * 10 / 12)

    def test_what_the_owner_took_counts(self):
        # Pat takes 20,000 more in March; the year still pays 49,504.95 in all.
        model, _kim, pat = _household(6)
        TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
        _until(model, 4)
        withdraw_from_traditional_iras(pat, 20_000)
        model.run()
        self.assertAlmostEqual(_minimums(model) + 20_000, DUE)

    def test_nothing_when_the_owner_took_it_all(self):
        model, kim, pat = _household(6)
        TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
        _until(model, 4)
        withdraw_from_traditional_iras(pat, 60_000)
        model.run()
        self.assertEqual(_minimums(model, kim), 0)

    def test_the_after_tax_share_is_free(self):
        # 400,000 of the 1,000,000 is after-tax money: 60% of each payment is income.
        model, kim, pat = _household()
        TraditionalIRA(pat, balance=1_000_000, nondeductible_basis=400_000, growth_pct=0)
        filed = _return(model, kim)
        self.assertAlmostEqual(filed.ira_distributions_taxable, 0.6 * DUE * 11 / 12)
        self.assertAlmostEqual(filed.ira_distributions_gross, DUE * 11 / 12)
        (account,) = _inherited(model, kim)
        self.assertAlmostEqual(account.basis, 400_000 - 0.4 * DUE)

    def test_a_lump_sum_already_covers_it(self):
        model, kim, pat = _household(mode="lump_sum")
        TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
        filed = _return(model, kim)
        self.assertAlmostEqual(filed.ira_distributions_taxable, 1_000_000 - DUE / 12)
        self.assertEqual(_inherited(model, kim), [])
        self.assertAlmostEqual(model.run().model_frame["RMDs"].iloc[-1], DUE, places=2)

    def test_a_spouse_still_gets_it_month_by_month(self):
        model, kim, pat = _household(6)
        kim.get_married(pat)
        ira = TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
        _until(model, 8)
        self.assertAlmostEqual(_minimums(model), ira.rmd_for_year * 7 / 12)
        model.run()
        self.assertAlmostEqual(_minimums(model), ira.rmd_for_year)
        self.assertEqual((ira.person, _inherited(model, kim)), (kim, []))


class TestSeveralAccounts(unittest.TestCase):
    def test_the_regulations_example(self):
        model = _model(start=2024, end=2024)
        family = Family(model)
        pat = _person(family, "Pat", "1949-01")
        kim, lee = _person(family, "Kim", "1980-01"), _person(family, "Lee", "1982-01")
        first = TraditionalIRA(pat, balance=100_000, growth_pct=0)
        second = TraditionalIRA(pat, balance=50_000, growth_pct=0)
        for ira in (first, second):
            ira.on_year_start()
        second.distribute(3_000)
        self.assertAlmostEqual(first.minimum.settle_at_death(kim, first.balance, due=True), 2_065.04, places=2)
        self.assertAlmostEqual(second.minimum.settle_at_death(lee, second.balance, due=True), 1_032.52, places=2)
        self.assertEqual([ira.minimum.remaining() for ira in (first, second)], [0, 0])

    def test_the_total_whoever_inherits(self):
        # The owner's IRAs owe one total. A 401(k) owes its own.
        for heirs in (("Kim", "Kim"), ("Kim", "Lee"), ("Lee", "Kim")):
            for drawn in (0, 20_000):
                with self.subTest(heirs=heirs, drawn=drawn):
                    model, kim, pat = _household(6)
                    lee = _person(kim.family, "Lee", "1982-01")
                    for heir, balance in zip(heirs, (600_000, 400_000)):
                        TraditionalIRA(pat, balance=balance, growth_pct=0).beneficiary = {"Kim": kim, "Lee": lee}[heir]
                    Job401kAccount(owner=pat, pretax_balance=202_000, growth_pct=0)
                    _until(model, 4)
                    withdraw_from_traditional_iras(pat, drawn)
                    model.run()
                    self.assertAlmostEqual(_minimums(model) + drawn, DUE + 10_000, places=2)

    def test_a_spouse_and_a_child(self):
        for drawn in (0, 20_000):
            with self.subTest(drawn=drawn):
                model, kim, pat = _household(6)
                lee = _person(kim.family, "Lee", "1950-01")
                pat.get_married(lee)
                TraditionalIRA(pat, balance=400_000, growth_pct=0).beneficiary = kim
                TraditionalIRA(pat, balance=600_000, growth_pct=0)
                _until(model, 4)
                withdraw_from_traditional_iras(pat, drawn)
                model.run()
                # What Pat left of the total falls on each account by its balance at the start of the year.
                left = DUE - _minimums(model, pat) - drawn
                self.assertAlmostEqual(_minimums(model, kim), 0.4 * left, places=2)
                self.assertAlmostEqual(_minimums(model, lee), 0.6 * left, places=2)

    def test_an_account_that_cannot_pay_its_part(self):
        # The small IRA was emptied, so the other pays all that is left.
        model, _kim, pat = _household(6)
        TraditionalIRA(pat, balance=10_000, growth_pct=0)
        TraditionalIRA(pat, balance=990_000, growth_pct=0)
        _until(model, 4)
        withdraw_from_traditional_iras(pat, 10_000)
        model.run()
        self.assertAlmostEqual(_minimums(model) + 10_000, DUE, places=2)

    def test_a_widow_who_dies_in_the_same_year(self):
        # Pat dies in March, Lee (66) in September with Pat's IRA: Kim gets the rest of Pat's year, unless Pat died
        # before a minimum was due.
        for born, months in ((1946, 12), (1953, 9)):
            with self.subTest(born=born):
                model, kim, pat = _household(3, born=born)
                lee = _person(kim.family, "Lee", "1960-09", dies=66)
                pat.get_married(lee)
                ira = TraditionalIRA(pat, balance=1_000_000, growth_pct=0)
                _until(model, 2)
                year = ira.rmd_for_year
                model.run()
                self.assertAlmostEqual(_minimums(model), year * months / 12)
                self.assertAlmostEqual(_minimums(model, kim), year * (months - 9) / 12)


if __name__ == "__main__":
    unittest.main()
