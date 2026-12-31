# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two spouses' ``contribution_plans`` in a month whose cash cannot pay for them all: each uses their own money first, the two
divide a joint account in proportion to what each still wants, and each one's share goes to their plans in the order listed. The
result is the same whichever spouse is listed first."""

import random
import unittest
import warnings

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan, SavingsPolicy
from ..spec import build_household, spec_from_model
from ..work.job import Job, Salary
from .spec_helpers import fixture_config, minimal, spec_of


def _bank(name: str, balance: float, **fields) -> dict:
    return {"kind": "bank", "id": name, "company": name, "balance": balance, "interest_pct": 0, **fields}


def _couple(
    joint: float,
    *,
    plans: dict,
    marriage: tuple[str, str] = ("alex", "sam"),
    listed: int = 1,
    owner: str = "alex",
    accounts: dict | None = None,
    wages: dict | None = None,
    by_event: str | None = None,
) -> dict:
    """Alex and Sam with a joint account of ``joint``, titled to ``owner``, and by name the ``plans`` (the account and what it
    takes a month), more ``accounts`` and ``wages``. ``by_event``: whose plan an event starts."""
    data = minimal()
    data["meta"]["end_year"] = 2027
    people, events = [], []
    for name in ("alex", "sam"):
        held = [{"kind": "brokerage", "id": f"{name}_taxable", "balance": 0, "growth_pct": 0}]
        held += [{"kind": "roth_ira", "id": f"{name}_roth", "balance": 0, "growth_pct": 0}]
        held += [{"kind": "traditional_ira", "id": f"{name}_ira", "balance": 0, "growth_pct": 0}]
        held += (accounts or {}).get(name, [])
        if name == owner:
            held.append(_bank("joint", joint, joint=True))
        wanted = [{"account": account, "amount_annual": 12 * monthly} for account, monthly in plans.get(name, ())]
        person = {
            **data["people"][0],
            "id": name,
            "name": name.title(),
            "jobs": [],
            "spending": {"amount_annual": 0, "growth_pct": 0},
            "accounts": held,
        }
        if wage := (wages or {}).get(name):
            person["jobs"] = [{"id": f"{name}_job", "company": "Example Co", "salary_annual": wage, "raise_pct": 0}]
        if name == by_event:
            events += [{"action": "change_contribution", "person": name, "at": "2026-01", **plan} for plan in wanted]
        elif wanted:
            person["contribution_plans"] = wanted
        people.append(person)
    data |= {
        "people": people[::listed],
        "relationships": {"marriages": [{"spouses": list(marriage)}]},
        "events": events,
    }
    return data


def _built(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_household(spec_of(data), config=fixture_config(), seed=1)


def _balances(built, months: int = 1) -> dict:
    for _ in range(months):
        built.model.step()
    return {name: round(item.balance, 2) for name, item in built.items.items() if getattr(item, "balance", 0)}


BOTH = {"alex": [("alex_taxable", 2500)], "sam": [("sam_taxable", 2500)]}
ORDERS = (("alex", "sam"), ("sam", "alex"))
ORDERED = (("Alex", "Sam"), ("Sam", "Alex"))


class TestTheJointAccountIsDivided(unittest.TestCase):
    def test_whoever_is_first(self):
        """3,000 for two plans of 2,500: 1,500 each. For 2,500 and 500 it is 2,500 and 500 (enough), and for 2,000 and 4,000 it
        is 1,000 and 2,000."""
        for sums, given in (((2500, 2500), (1500, 1500)), ((2500, 500), (2500, 500)), ((2000, 4000), (1000, 2000))):
            plans = {"alex": [("alex_taxable", sums[0])], "sam": [("sam_taxable", sums[1])]}
            for marriage in ORDERS:
                for listed in (1, -1):
                    for owner in ("alex", "sam"):
                        for by_event in (None, "alex", "sam"):
                            with self.subTest(sums=sums, marriage=marriage, listed=listed, owner=owner, event=by_event):
                                data = _couple(
                                    3000, plans=plans, marriage=marriage, listed=listed, owner=owner, by_event=by_event
                                )
                                self.assertEqual(
                                    _balances(_built(data)), {"alex_taxable": given[0], "sam_taxable": given[1]}
                                )

    def test_each_uses_their_own_money_first(self):
        """Alex's own 1,000 leaves 1,500 of 2,500 wanted, and Sam wants 2,500: the joint 2,000 goes 750 and 1,250. With 4,000 of
        their own Alex wants none of it, and keeps what is over."""
        for own, balances in (
            (1000, {"alex_taxable": 1750, "sam_taxable": 1250}),
            (4000, {"alex_taxable": 2500, "sam_taxable": 2000, "own": 1500}),
        ):
            for marriage in ORDERS:
                for owner in ("alex", "sam"):  # (whose title decides which account Alex would draw on first)
                    data = _couple(
                        2000, plans=BOTH, marriage=marriage, owner=owner, accounts={"alex": [_bank("own", own)]}
                    )
                    with self.subTest(own=own, marriage=marriage, owner=owner):
                        self.assertEqual(_balances(_built(data)), balances)

    def test_savings_that_a_plan_pays_into_are_ones_own_money(self):
        """Sam's brokerage plan is paid from Sam's savings of 5,000, into which another plan puts 100 a month from the joint account:
        of 3,000 Alex has the 2,500 they want, and of 1,100 the part 2,500 / 2,600."""
        savings = {"sam": [_bank("savings", 5000)]}
        for joint, alex in ((3000, 2500), (1100, 1100 * 2500 / 2600)):
            plans = {"alex": [("alex_taxable", 2500)], "sam": [("sam_taxable", 500), ("savings", 100)]}
            for marriage in ORDERS:
                for owner in ("alex", "sam"):
                    with self.subTest(joint=joint, marriage=marriage, owner=owner):
                        data = _couple(joint, plans=plans, marriage=marriage, owner=owner, accounts=savings)
                        found = _balances(_built(data))
                        self.assertEqual(found["sam_taxable"], 500)
                        self.assertAlmostEqual(found["alex_taxable"], alex, delta=0.01)

    def test_an_account_wants_no_more_than_it_takes(self):
        """Sam's 529 has room for 600 of 1,500, so Sam can use 1,100 with the 500 of a brokerage account, and Alex 1,000: the joint
        1,000 goes 476.19 to Alex and 523.81 to Sam. Two IRAs share one limit: with 1,000 of it left, Sam uses 1,000 of the
        1,500 and 1,500 their IRAs want, and has half of the joint 1,000."""
        college = {"kind": "529", "id": "college", "balance": 0, "growth_pct": 0, "contribution_limit_annual": 600}
        for sam, limit, alex, balances in (
            ([("college", 1500), ("sam_taxable", 500)], None, 1000 * 1000 / 2100, {"college": 1000 * 1100 / 2100}),
            ([("sam_ira", 1500), ("sam_roth", 1500)], 1000, 500, {"sam_ira": 500}),
        ):
            for marriage in ORDERS:
                with self.subTest(sam=sam, marriage=marriage):
                    plans = {"alex": [("alex_taxable", 1000)], "sam": sam}
                    data = _couple(1000, plans=plans, marriage=marriage, accounts={"sam": [college]})
                    if limit:
                        data["people"][1]["jobs"] = [
                            {"id": "job", "company": "Example Co", "salary_annual": 0.01, "raise_pct": 0}
                        ]
                    built = _built(data)
                    if limit:
                        for account in ("sam_ira", "sam_roth"):
                            built.items[account]._contribution_limit_override = limit
                    found = _balances(built)
                    self.assertAlmostEqual(found["alex_taxable"], alex, delta=0.02)
                    for account, balance in balances.items():
                        self.assertAlmostEqual(found[account], balance, delta=0.02)

    def test_a_share_goes_to_the_plans_in_their_order(self):
        """Alex wants 400 and 2,600, Sam 1,500: of 3,000 Alex has 2,000, the first plan's 400 whole."""
        first, second = ("fund", 400), ("alex_taxable", 2600)
        fund = {"alex": [{"kind": "brokerage", "id": "fund", "balance": 0, "growth_pct": 0}]}
        for listed, balances in (
            ([first, second], {"fund": 400, "alex_taxable": 1600, "sam_taxable": 1000}),
            ([second, first], {"alex_taxable": 2000, "sam_taxable": 1000}),
        ):
            for marriage in ORDERS:
                plans = {"alex": listed, "sam": [("sam_taxable", 1500)]}
                with self.subTest(listed=listed, marriage=marriage):
                    built = _built(_couple(3000, plans=plans, marriage=marriage, accounts=fund))
                    self.assertEqual(_balances(built), balances)

    def test_what_an_account_does_not_take_goes_to_the_other(self):
        for marriage in ORDERS:
            plans = {"alex": [("college", 2500)], "sam": [("sam_taxable", 2500)]}
            college = {"kind": "529", "id": "college", "balance": 0, "growth_pct": 0, "contribution_limit_annual": 100}
            built = _built(_couple(3000, plans=plans, marriage=marriage, accounts={"alex": [college]}))
            self.assertEqual(_balances(built), {"college": 100, "sam_taxable": 2500, "joint": 400})

    def test_a_plan_into_a_savings_account(self):
        """It is not paid from that account, which the owner's other plans draw on last."""
        for marriage in ORDERS:
            plans = {"alex": [("saved", 1000), ("alex_taxable", 1000)], "sam": [("sam_taxable", 2000)]}
            data = _couple(2000, plans=plans, marriage=marriage, accounts={"alex": [_bank("saved", 0)]})
            self.assertEqual(_balances(_built(data)), {"alex_taxable": 1000, "sam_taxable": 1000})

    def test_the_tax_of_the_year_is_kept_back(self):
        """The couple's wages owe tax in December: a month of plans leaves it in the bank, the same for either order."""
        plans = {
            "alex": [("alex_ira", 500), ("alex_taxable", 9000)],
            "sam": [("sam_roth", 500), ("sam_taxable", 4000)],
        }
        wages = {"alex": 90000, "sam": 40000}
        found = [
            _balances(_built(_couple(6000, plans=plans, marriage=marriage, listed=k, wages=wages)), months=14)
            for marriage in ORDERS
            for k in (1, -1)
        ]
        for other in found[1:]:
            self.assertEqual(other, found[0])
        self.assertEqual(found[0]["alex_ira"], 7000)

    def test_cash_that_neither_needs_covers_the_tax(self):
        """Sam's own 50,000 is more than the year's tax, so the joint account can go into Alex's plan whole."""
        plans = {"alex": [("alex_taxable", 20000)], "sam": [("sam_taxable", 500)]}
        for marriage in ORDERS:
            data = _couple(
                2000,
                plans=plans,
                marriage=marriage,
                accounts={"sam": [_bank("own", 50000)]},
                wages={"alex": 30000, "sam": 90000},
            )
            data["people"][0]["accounts"][-1]["primary"] = True  # (which has the pay of both: 10,000)
            self.assertEqual(_balances(_built(data)), {"own": 49500, "alex_taxable": 12000, "sam_taxable": 500})

    def test_a_saved_household_goes_on_the_same(self):
        for marriage in ORDERS:
            built = _built(_couple(7000, plans=BOTH, marriage=marriage))
            self.assertEqual(_balances(built), {"alex_taxable": 2500, "sam_taxable": 2500, "joint": 2000})
            again = _built(spec_from_model(built.model).model_dump(mode="json", by_alias=True, exclude_none=True))
            self.assertEqual(_balances(again), {"alex_taxable": 3500, "sam_taxable": 3500})


class TestAMonthWithEnoughCash(unittest.TestCase):
    """Each plan is paid whole, and nothing tells the month from one of people who share no cash."""

    def test_the_spouse_listed_first_is_posted_first(self):
        for marriage in ORDERS:
            built = _built(_couple(5000, plans=BOTH, marriage=marriage))
            built.model.step()
            posted = [entry for entry in built.model.ledger.entries if entry.cause == "contribution plan"]
            with self.subTest(marriage=marriage):
                self.assertEqual([entry.agent_id for entry in posted], [built.people[k].unique_id for k in marriage])
                self.assertEqual([entry.amount for entry in posted], [2500, 2500])

    def test_sweeps_of_accounts_apart_go_in_the_order_listed(self):
        for marriage in ORDERS:
            data = _couple(0, plans={}, marriage=marriage, accounts={n: [_bank(f"{n}_own", 5000)] for n in ORDERS[0]})
            for person in data["people"]:
                person["savings_policy"] = {"cash_floor": 1000, "sweep_to": f"{person['id']}_taxable"}
            built = _built(data)
            for _ in range(12):
                built.model.step()
            posted = [entry.agent_id for entry in built.model.ledger.entries if entry.cause == "savings sweep"]
            with self.subTest(marriage=marriage):
                self.assertEqual(posted, [built.people[name].unique_id for name in marriage])

    def test_the_first_account_pays_first(self):
        """Alex's own account comes before the joint one that Sam owns, so it pays, and the joint account pays Sam."""
        for marriage in ORDERS:
            data = _couple(2500, plans=BOTH, marriage=marriage, owner="sam", accounts={"alex": [_bank("own", 3000)]})
            self.assertEqual(_balances(_built(data)), {"alex_taxable": 2500, "sam_taxable": 2500, "own": 500})


class TestTheOrderDoesNotCount(unittest.TestCase):
    def test_random_couples(self):
        """Accounts, plans and wages of all kinds, in a short run, however the couple is listed."""
        for seed in range(12):
            r = random.Random(seed)
            plans, accounts, wages = {}, {}, {}
            for name in ("alex", "sam"):
                held = [_bank(f"{name}_own", r.choice([300, 2000])), _bank(f"{name}_saved", r.choice([0, 900]))]
                accounts[name] = r.sample(held, r.choice([0, 1, 2]))
                into = [f"{name}_{kind}" for kind in ("taxable", "roth", "ira")]
                into += [a["id"] for a in accounts[name] if a["id"].endswith("saved")]
                plans[name] = [(one, r.choice([100, 500, 3000])) for one in r.sample(into, r.choice([1, 2, 3]))]
                wages[name] = r.choice([0, 9000, 60000])
            joint, owner = r.choice([500, 3000]), r.choice(["alex", "sam"])
            found = [
                _balances(
                    _built(
                        _couple(joint, plans=plans, marriage=m, listed=k, owner=owner, accounts=accounts, wages=wages)
                    ),
                    months=14,
                )
                for m, k in ((ORDERS[0], 1), (ORDERS[1], -1), (ORDERS[1], 1))
            ]
            with self.subTest(seed=seed):
                for other in found[1:]:
                    self.assertEqual(other.keys(), found[0].keys())
                    for name, balance in found[0].items():
                        self.assertAlmostEqual(other[name], balance, delta=0.02, msg=name)

    def test_a_contribution_that_adds_to_the_tax_kept_back(self):
        """In February 14,745 of the 19,000 in the bank can go into plans, 10 more than the couple wants. Alex's Roth contribution
        takes room that a deductible one would have used, which adds 25 to the tax: one of them lacks 15, the same one in
        either order."""
        plans = {"alex": [("alex_roth", 500), ("alex_ira", 500)], "sam": [("sam_taxable", 13735)]}
        found = []
        for marriage in ORDERS:
            data = _couple(0, plans=plans, marriage=marriage, wages={"alex": 60000, "sam": 60000})
            data["people"][1]["contribution_plans"][0]["start"] = "2026-02"
            found.append(_balances(_built(data), months=2))
        self.assertEqual(found[0], found[1])
        self.assertAlmostEqual(
            found[0]["alex_roth"] + found[0]["alex_ira"] + found[0]["sam_taxable"], 15720, delta=0.02
        )

    def test_random_couples_with_separate_returns(self):
        """Each pays their own bills and tax and has a return, whose tax a share of the joint cash keeps back."""
        for seed in range(12):
            r = random.Random(seed)
            plans = {
                name: [
                    (f"{name}_{kind}", r.choice([300, 1000, 4000])) for kind in r.sample(["taxable", "roth", "ira"], 2)
                ]
                for name in ("alex", "sam")
            }
            accounts = {name: [_bank(f"{name}_own", r.choice([300, 2000]))] for name in ("alex", "sam")}
            wages = {name: r.choice([30000, 60000, 120000]) for name in ("alex", "sam")}
            joint, owner = r.choice([500, 3000]), r.choice(["alex", "sam"])
            found = []
            for marriage in ORDERS:
                for listed in (1, -1):
                    data = _couple(
                        joint,
                        plans=plans,
                        marriage=marriage,
                        listed=listed,
                        owner=owner,
                        accounts=accounts,
                        wages=wages,
                    )
                    for person in data["people"]:  # (bills that each pays, from the joint account too)
                        person["spending"]["amount_annual"] = {"alex": 20000, "sam": 50000}[person["id"]]
                    data["tax_elections"] = [{"election": "married_filing_separately", "person": "alex"}]
                    found.append(_balances(_built(data), months=14))
            with self.subTest(seed=seed):
                for other in found[1:]:
                    self.assertEqual(other.keys(), found[0].keys())
                    for name, balance in found[0].items():
                        self.assertAlmostEqual(other[name], balance, delta=0.02, msg=name)

    def _constructed(self, names: tuple, planned: tuple, titled: str, **policy) -> dict:
        """Alex and Sam made in the order ``names``, with a joint account titled to ``titled``, and given their plans, or a
        savings policy, in the order ``planned``; a year of it, with the wages of both."""
        model = LifeModel(start_year=2026, end_year=2026, config=fixture_config())
        family = Family(model)
        people = {n: Person(family, n, 40, 65, spending=Spending(model, base_annual=6000)) for n in names}
        people["Alex"].get_married(people["Sam"])
        other = {"Alex": "Sam", "Sam": "Alex"}[titled]
        joint = BankAccount(people[titled], company="B", balance=9000, interest_pct=0, joint_owner=people[other])
        BankAccount(people["Sam"], company="Own", balance=500, interest_pct=0)
        taxable = {n: BrokerageAccount(people[n], company="S", balance=0, growth_pct=0) for n in names}
        for n in names:
            Job(
                people[n], company="Co", role="Work", salary=Salary(model, base_annual={"Alex": 90000, "Sam": 40000}[n])
            )
        for n in planned:
            if policy:
                people[n].savings_policy = SavingsPolicy(sweep_to=taxable[n], **policy)
            else:
                monthly = {"Alex": 6000, "Sam": 9000}[n]
                people[n].add_contribution_plan(ContributionPlan(taxable[n], amount_annual=12 * monthly))
        model.checks = "strict"
        for _ in range(12):
            model.step()
        return {"joint": round(joint.balance, 2)} | {n: round(taxable[n].balance, 2) for n in ("Alex", "Sam")}

    def test_people_constructed_in_either_order(self):
        """Without a spec: whoever is made or has a plan first. A yearly sweep of the joint account goes by
        name when both sweep it."""
        for policy in ({}, {"cash_floor": 1000}):
            for titled in ("Alex", "Sam"):  # (whose title it is can decide the account that Sam's pay goes to)
                found = [
                    self._constructed(names, planned, titled, **policy) for names in ORDERED for planned in ORDERED
                ]
                with self.subTest(policy=policy, titled=titled):
                    self.assertGreater(found[0]["Alex"], 0)
                    self.assertEqual([one for one in found if one != found[0]], [])

    def test_the_same_couple_built_from_a_spec_in_both_orders(self):
        """With the people and the marriage the other way round, and the wages' tax to keep back."""
        plans = {"alex": [("alex_roth", 500), ("alex_taxable", 7000)], "sam": [("sam_taxable", 6000)]}
        for owner in ("alex", "sam"):
            found = [
                _balances(
                    _built(
                        _couple(
                            4000,
                            plans=plans,
                            marriage=marriage,
                            listed=listed,
                            owner=owner,
                            wages={"alex": 90000, "sam": 40000},
                            accounts={"sam": [_bank("own", 700)]},
                        )
                    ),
                    months=24,
                )
                for marriage in ORDERS
                for listed in (1, -1)
            ]
            with self.subTest(owner=owner):
                self.assertEqual([other for other in found if other != found[0]], [])


if __name__ == "__main__":
    unittest.main()
