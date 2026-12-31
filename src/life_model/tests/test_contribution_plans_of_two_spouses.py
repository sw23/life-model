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
