# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple who pay separately and own accounts jointly: either can use such an account, and nothing depends on which of them
was built first or holds the title.

A joint account's money goes first to what each cannot pay from their own, in proportion to those needs
(``people/shared_settlement.py``). So nobody borrows or draws a retirement account while there is money left in it, and the
year's tax is the same in every construction order.
"""

import random
import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.fixed_income import FixedIncomeHolding
from ..account.registered import RegisteredAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.federal import FilingStatus
from ..debt.car_loan import CarLoan
from ..jurisdiction import Jurisdiction
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..people.shared_settlement import share_out
from ..work.job import Job, Salary

OTHER = {"pat": "robin", "robin": "pat"}


class Household:
    """Pat and Robin, 55, who pay separately (in New York on separate returns; in Ontario by the household's rule), and Casey,
    25, when they spend anything. ``build`` gets each account's builder, called with the people, in the order to use."""

    def __init__(
        self, spending: dict, accounts: list, *, seed=None, years=2, country="US", floors=None, retired=("pat", "robin")
    ):
        rng = random.Random(seed)
        self.model = LifeModel(
            start_year=2026, end_year=2025 + years, seed=1, checks="strict", default_country=country, collect="month"
        )
        family = Family(self.model, withdrawal_floors=floors, shared_waterfall=None if country == "US" else False)
        place = Jurisdiction(country, "NY" if country == "US" else "ON")
        people, steps = list(spending), list(accounts)
        if seed is not None:
            rng.shuffle(people)
            rng.shuffle(steps)
        self.people = {}
        for name in people:
            budget = Spending(self.model, base_annual=spending[name])
            age, retires = (55, 50 if name in retired else 65) if name in OTHER else (25, 65)
            self.people[name] = Person(
                family, name.title(), age=age, retirement_age=retires, spending=budget, jurisdiction=place
            )
        first = next(name for name in people if name in OTHER)
        self.people[first].get_married(self.people[OTHER[first]])
        if country == "US":
            for name in OTHER:
                self.people[name].filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        self.accounts = {}
        for key, step in steps:
            self.accounts[key] = step(self.people)

    def run(self):
        """Run to the end, noting any month in which one of the couple borrowed, or drew their retirement account, while there
        was money in a joint account."""
        self.passed_over = []
        couple = {self.people[name].unique_id for name in OTHER}
        while not self.model.is_finished:
            seen, when = len(self.model.event_log.list), (self.model.year, self.model.month)
            self.model.step()
            for event in self.model.event_log.list[seen:]:
                if event.kind not in (EventKind.SHORTFALL_DEBT, EventKind.PRETAX_WITHDRAWAL):
                    continue
                reserves = event.kind is EventKind.SHORTFALL_DEBT
                left = sum(
                    a.balance
                    for a in self.accounts.values()
                    if getattr(a, "joint_owner", None) is not None and (reserves or not getattr(a, "reserve", False))
                )
                if event.person_id in couple and left > 0.05:
                    self.passed_over.append((when, event.kind.value, round(event.amount, 2), round(left, 2)))
        self.frame = self.model.datacollector.get_model_vars_dataframe()
        return self

    @property
    def borrowed(self) -> float:
        return sum(one.amount for one in self.model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT)

    def taxes(self) -> dict:
        names = {person.unique_id: name for name, person in self.people.items()}
        return {names[one.unit_id]: one.total_tax for one in self.model.tax_returns.values()}


def bank(owner, balance, *, joint=False, rate=0, reserve=False):
    def build(people):
        spouse = people[OTHER[owner]] if joint else None
        company = f"{owner} {'joint' if joint else 'own'} {'reserve' if reserve else 'bank'}"
        return BankAccount(
            people[owner], company=company, balance=balance, interest_pct=rate, reserve=reserve, joint_owner=spouse
        )

    return build


def fund(owner, value, cost, *, joint=True, growth=0):
    def build(people):
        lots = [Lot(value=value, cost_basis=cost, acquired=2010)]
        spouse = people[OTHER[owner]] if joint else None
        return BrokerageAccount(
            people[owner], company="Broker", lots=lots, growth_pct=growth, dividend_yield_pct=0, joint_owner=spouse
        )

    return build


def ira(owner, balance=300000, growth=0):
    return lambda people: TraditionalIRA(people[owner], balance=balance, growth_pct=growth)


def rrsp(owner, balance=300000):
    return lambda people: RegisteredAccount(people[owner], "rrsp", country="CA", balance=balance, growth_pct=0)


def job(owner, salary):
    return lambda people: Job(
        people[owner],
        company=f"Example {owner}",
        role="Clerk",
        salary=Salary(people[owner].model, base_annual=salary),
    )


def loan(owner):
    return lambda people: CarLoan(people[owner], original_amount=30000, term_years=5, rate_pct=6)


def cd(owner):
    return lambda people: FixedIncomeHolding(
        people[owner],
        kind="cd",
        face=30000,
        rate_pct=4,
        maturity="2030-06",
        early_withdrawal_penalty_months=6,
        reserve=True,
    )


#: Each household's spending, accounts and options.
HOUSEHOLDS = {
    "a joint bank that starts with money": (
        {"pat": 60000, "robin": 110000},
        {
            "joint": bank("pat", 40000, joint=True, rate=1),
            "own": bank("robin", 9000, rate=2),
            "pats": fund("pat", 175000, 10000, joint=False),
            "robins": fund("robin", 900000, 100000, joint=False),
            "ira": ira("pat"),
        },
        {},
    ),
    "a joint bank that fills from wages": (
        {"pat": 80000, "robin": 80000},
        {
            "joint": bank("robin", 0, joint=True),
            "pats": fund("pat", 2000, 200),
            "robins": fund("robin", 600000, 60000),
            "ira": ira("pat"),
            "pats job": job("pat", 90000),
            "robins job": job("robin", 90000),
        },
        {"retired": ()},
    ),
    "one who works and one who does not": (
        {"pat": 70000, "robin": 50000},
        {
            "joint": bank("pat", 5000, joint=True),
            "job": job("robin", 120000),
            "ira": ira("pat", 80000),
            "loan": loan("pat"),
            "cd": cd("robin"),
        },
        {"retired": ("pat",), "years": 3},
    ),
    "three who pay": (
        {"pat": 60000, "robin": 90000, "casey": 40000},
        {
            "joint": bank("pat", 20000, joint=True),
            "caseys": bank("casey", 1000),
            "caseys fund": lambda people: BrokerageAccount(
                people["casey"], company="Broker", balance=300000, growth_pct=3
            ),
            "pats": fund("pat", 90000, 10000),
            "robins": fund("robin", 400000, 40000, joint=False),
            "ira": ira("robin"),
        },
        {},
    ),
    "floors": (
        {"pat": 60000, "robin": 90000, "casey": 40000},
        {
            "joint": bank("pat", 20000, joint=True),
            "caseys": bank("casey", 1000),
            "caseys fund": lambda people: BrokerageAccount(
                people["casey"], company="Broker", balance=300000, growth_pct=3
            ),
            "pats": fund("pat", 90000, 10000),
            "robins": fund("robin", 250000, 40000),
            "ira": ira("robin"),
            "pats ira": ira("pat"),
        },
        {"floors": {"brokerage": 250000, "pretax": 50000}},
    ),
    "a joint reserve": (
        {"pat": 40000, "robin": 60000},
        {
            "own": bank("pat", 1000),
            "robins": bank("robin", 1000),
            "reserve": bank("robin", 60000, joint=True, reserve=True, rate=1),
            "fund": fund("robin", 80000, 20000),
            "cd": cd("pat"),
        },
        {},
    ),
    "a fund at a loss": (
        {"pat": 90000, "robin": 90000},
        {
            "pats bank": bank("pat", 1000),
            "robins bank": bank("robin", 1000),
            "pats": fund("pat", 300000, 100000),
            "pats own": fund("pat", 200000, 20000, joint=False),
            "robins": fund("robin", 300000, 400000),
            "robins second": fund("robin", 500000, 50000),
            "ira": ira("pat", 50000),
        },
        {"years": 3},
    ),
}


def household(name: str, seed=None) -> Household:
    spending, accounts, options = HOUSEHOLDS[name]
    return Household(spending, list(accounts.items()), seed=seed, **options).run()


class TestConstructionOrder(unittest.TestCase):
    def assert_same(self, one, other, label):
        self.assertEqual(list(one.frame.columns), list(other.frame.columns))
        for column in one.frame.columns:
            for row, (x, y) in enumerate(zip(one.frame[column], other.frame[column], strict=True)):
                self.assertAlmostEqual(float(x), float(y), delta=0.005, msg=(label, column, row))

    def test_every_household(self):
        for name in HOUSEHOLDS:
            declared = household(name)
            self.assertEqual(declared.passed_over, [], name)
            for seed in range(1, 7):
                with self.subTest(name, seed=seed):
                    shuffled = household(name, seed)
                    self.assert_same(declared, shuffled, name)
                    self.assertEqual(shuffled.passed_over, [])

    def test_a_canadian_couple(self):
        accounts = {
            "joint": bank("pat", 15000, joint=True),
            "own": bank("robin", 500),
            "pats": fund("pat", 60000, 10000),
            "robins": fund("robin", 400000, 60000),
            "rrsp": rrsp("pat"),
        }
        made = [
            Household({"pat": 50000, "robin": 80000}, list(accounts.items()), seed=seed, country="CA").run()
            for seed in (None, 1, 2, 3)
        ]
        for one in made:
            self.assertEqual(one.passed_over, [])
            self.assertEqual(one.accounts["rrsp"].balance, 300000)
            self.assert_same(made[0], one, "Canada")


class TestTheTwoAreAlike(unittest.TestCase):
    """Swapping everything the two have (and so their names) swaps their results."""

    def test_swapped(self):
        for name, title in (("pat", "pat"), ("pat", "robin")):
            with self.subTest(short=name, title=title):
                found = []
                for swapped in (False, True):
                    who = (lambda key: OTHER[key]) if swapped else (lambda key: key)
                    short, long = who("pat"), who("robin")
                    accounts = {
                        "joint": bank(who(title), 20000, joint=True),
                        "small": fund(short, 5000, 500),
                        "large": fund(long, 700000, 70000, joint=False),
                        "ira": ira(short),
                    }
                    spending = {short: 50000, long: 90000}
                    made = Household(spending, list(accounts.items())).run()
                    found.append(
                        [made.taxes()[short], made.taxes()[long]] + [a.balance for a in made.accounts.values()]
                    )
                for one, other in zip(*found, strict=True):
                    self.assertAlmostEqual(one, other, delta=0.02)


class TestWhoPaysWhat(unittest.TestCase):
    def test_wages_in_a_joint_bank_pay_half_of_each_ones_tax(self):
        """Both earn 90,000 and spend 80,000, so each owes the same tax and the joint bank holds half of what each needs. The
        two joint funds pay the rest, with half of the gain on each return, and Pat's IRA is whole."""
        spending, accounts, options = HOUSEHOLDS["a joint bank that fills from wages"]
        made = Household(spending, list(accounts.items()), **{**options, "years": 1}).run()
        taxes = made.taxes()
        self.assertAlmostEqual(taxes["pat"], taxes["robin"], delta=0.01)
        self.assertEqual(made.accounts["ira"].balance, 300000)
        self.assertEqual(made.borrowed, 0)
        sold = 602000 - made.accounts["pats"].balance - made.accounts["robins"].balance
        self.assertAlmostEqual(sold, sum(taxes.values()) - 20000, delta=0.05)

    def test_one_with_nothing_of_their_own_sells_the_joint_fund(self):
        """Pat has no money and no fund; Robin holds the title of the joint one. Pat's half of its gain is taxed on Pat's
        return, and the fund pays that tax, whether or not Pat has an IRA."""
        for retirement in (True, False):
            for own_banks in (True, False):
                with self.subTest(ira=retirement, own_banks=own_banks):
                    accounts = {"fund": fund("robin", 900000, 100000)}
                    if own_banks:
                        accounts |= {"pats": bank("pat", 0), "robins": bank("robin", 0)}
                    else:
                        accounts["joint"] = bank("robin", 0, joint=True)
                    if retirement:
                        accounts["ira"] = ira("pat")
                    made = Household({"pat": 0, "robin": 150000}, list(accounts.items()), years=1).run()
                    taxes = made.taxes()
                    self.assertGreater(taxes["pat"], 1000)
                    self.assertAlmostEqual(taxes["pat"], taxes["robin"], delta=0.01)
                    self.assertEqual(made.borrowed, 0)
                    if retirement:
                        self.assertEqual(made.accounts["ira"].balance, 300000)
                    sold = 900000 - made.accounts["fund"].balance
                    self.assertAlmostEqual(sold, 150000 + sum(taxes.values()), delta=0.05)

    def test_the_sale_is_logged_for_the_one_who_sold(self):
        accounts = {
            "pats": bank("pat", 0),
            "robins": bank("robin", 500000),
            "fund": fund("robin", 400000, 400000),
        }
        made = Household({"pat": 24000, "robin": 24000}, list(accounts.items()), years=1).run()
        sales = [one for one in made.model.event_log.list if one.kind is EventKind.FORCED_SALE]
        self.assertEqual({one.person_id for one in sales}, {made.people["pat"].unique_id})
        self.assertAlmostEqual(sum(one.amount for one in sales), 24000, places=2)
        self.assertAlmostEqual(made.accounts["fund"].balance, 376000, places=2)

    def test_ones_own_fund_is_sold_before_the_joint_one(self):
        accounts = {
            "pats": bank("pat", 0),
            "robins": bank("robin", 500000),
            "joint": fund("robin", 400000, 400000),
            "own": fund("pat", 20000, 20000, joint=False),
        }
        made = Household({"pat": 24000, "robin": 24000}, list(accounts.items()), years=1).run()
        self.assertAlmostEqual(made.accounts["own"].balance, 0, places=2)
        self.assertAlmostEqual(made.accounts["joint"].balance, 396000, places=2)

    def test_a_purchase_sells_the_joint_fund_too(self):
        from ..people.payment_unit import PaymentUnit

        accounts = {
            "pats": bank("pat", 1000),
            "robins": bank("robin", 0),
            "fund": fund("robin", 400000, 400000),
        }
        made = Household({"pat": 0, "robin": 0}, list(accounts.items()))
        unpaid = PaymentUnit.for_member(made.people["pat"]).pay_bills(31000, sink="a boat")
        self.assertEqual(unpaid, 0)
        self.assertAlmostEqual(made.accounts["fund"].balance, 370000, places=2)

    def test_a_couple_who_share_one_waterfall_sell_it_once(self):
        """On a joint return the account is the titled spouse's in the one waterfall."""
        accounts = {"bank": bank("pat", 0, joint=True), "fund": fund("robin", 900000, 100000)}
        made = Household({"pat": 60000, "robin": 60000}, list(accounts.items()), years=1)
        for person in made.people.values():
            person.filing_status = FilingStatus.MARRIED_FILING_JOINTLY
        made.run()
        sales = [one for one in made.model.event_log.list if one.kind is EventKind.FORCED_SALE]
        self.assertEqual({one.person_id for one in sales}, {made.people["robin"].unique_id})
        self.assertAlmostEqual(sum(one.amount for one in sales), 900000 - made.accounts["fund"].balance, places=2)


class TestShareOut(unittest.TestCase):
    """What each of two units may take of an account both can use (``share_out``), as a fraction of it."""

    def shares(self, needs, *accounts):
        return [one["joint"] for one in share_out(list(needs), list(accounts))]

    def test_in_proportion_to_the_needs(self):
        self.assertEqual(self.shares((300, 100), ("joint", 200.0, (0, 1))), [0.75, 0.25])

    def test_ones_own_money_counts_first(self):
        # The first has 250 of their own, so they lack 50 and the second 100.
        found = self.shares((300, 100), ("joint", 120.0, (0, 1)), ("own", 250.0, (0,)))
        self.assertAlmostEqual(found[0], 1 / 3)
        self.assertAlmostEqual(found[1], 2 / 3)

    def test_what_nobody_lacks_goes_to_what_each_would_rather_take_from_it(self):
        # Neither lacks any of it; the first would take 300 from it before their own, the second 100.
        accounts = (("joint", 200.0, (0, 1)), ("a", 300.0, (0,)), ("b", 100.0, (1,)))
        self.assertEqual(self.shares((300, 100), *accounts), [0.75, 0.25])

    def test_all_of_it_when_there_is_enough(self):
        found = self.shares((300, 100), ("joint", 1000.0, (0, 1)))
        self.assertAlmostEqual(sum(found), 1.0)
        self.assertGreaterEqual(found[0], 0.3)
        self.assertGreaterEqual(found[1], 0.1)

    def test_nothing_needed_or_nothing_there(self):
        self.assertEqual(self.shares((0, 0), ("joint", 1000.0, (0, 1))), [0.5, 0.5])
        self.assertEqual(self.shares((10, 10), ("joint", 0.0, (0, 1))), [0.0, 0.0])


if __name__ == "__main__":
    unittest.main()
