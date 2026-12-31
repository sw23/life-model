# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Who of a couple is paid the Canada Child Benefit and the Ontario Child Benefit, and the family's other benefits.

The CRA's page "Before you apply" for the Canada child benefit, "Who should apply when both parents live together": "the female parent is
presumed to be primarily responsible for the care and upbringing of all the children in the home ... However, if the other parent is
primarily responsible, they should apply ... If the child resides with same-sex parents, only one parent should apply for all the
children in the home." It is one payment, of the same amount whoever has it."""

import itertools
import unittest

import yaml

from ..account.bank import BankAccount
from ..api import build
from ..dependents.child import Child
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..people.types import GenderAtBirth
from ..spec import HouseholdSpec, dumps, spec_from_model, validate_spec
from .test_ca_benefits import parent

CHILD = ("ccb", "ontario_child_benefit")
FAMILY = ("gst_credit", "trillium")
MAN, WOMAN = GenderAtBirth.MALE, GenderAtBirth.FEMALE


def elect(person: str) -> dict:
    return {"election": "child_benefit_recipient", "person": person}


def paid_to(model, names: dict) -> dict:
    """``{benefit: {who was paid it}}`` in the run."""
    who: dict = {}
    for entry in model.ledger.entries:
        if entry.source and entry.source.startswith("CA: "):
            who.setdefault(entry.source[4:], set()).add(names[entry.agent_id])
    return who


class TestInPython(unittest.TestCase):
    def ran(self, genders: dict, order: tuple, *, pooled: bool, named: "str | None" = None):
        """Kim and Lee, built in this ``order``, and the child of whoever is first; who is paid what in 2027."""
        model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", default_country="CA")
        family = Family(model, shared_waterfall=pooled)
        people = {}
        for name in order:
            budget, home = Spending(model, base_annual=5000), Jurisdiction("CA", "ON")
            person = people[name] = Person(family, name, 40, 39, budget, jurisdiction=home, gender=genders[name])
            BankAccount(person, company="Bank", balance=90000, interest_pct=0)
        if named is not None:
            people[named].profile("CA").elect("child_benefit_recipient")
        people[order[0]].get_married(people[order[1]], log_event=False)
        Child(people[order[0]], "Ann", 2020, cost_annual=1000, college_cost_annual=0)
        model.run()
        entries = [e for e in model.ledger.entries if e.source and e.source.startswith("CA: ")]
        total = round(sum(e.amount for e in entries), 2)
        return paid_to(model, {person.unique_id: name for name, person in people.items()}), total

    def assertPaid(self, genders: dict, child: str, **more) -> None:
        """The child benefits are ``child``'s and the others Kim's, the first by name, in every order and for one waterfall or two."""
        totals = set()
        for order, pooled in itertools.product((("Kim", "Lee"), ("Lee", "Kim")), (True, False)):
            with self.subTest(genders=genders, order=order, pooled=pooled):
                who, total = self.ran(genders, order, pooled=pooled, **more)
                self.assertEqual(who, {key: {child} for key in CHILD} | {key: {"Kim"} for key in FAMILY})
                totals.add(total)
        self.assertEqual(len(totals), 1)

    def test_a_mother_and_a_father(self):
        self.assertPaid({"Kim": WOMAN, "Lee": MAN}, "Kim")
        self.assertPaid({"Kim": MAN, "Lee": WOMAN}, "Lee")

    def test_two_of_one_sex(self):
        for gender in (WOMAN, MAN):
            self.assertPaid({"Kim": gender, "Lee": gender}, "Kim")

    def test_the_one_who_is_named(self):
        self.assertPaid({"Kim": WOMAN, "Lee": MAN}, "Lee", named="Lee")
        self.assertPaid({"Kim": WOMAN, "Lee": WOMAN}, "Lee", named="Lee")


class TestInASpec(unittest.TestCase):
    def spec(
        self, genders: tuple = ("male", "male"), spouses: tuple = ("pat", "robin"), named: "list | None" = None
    ) -> dict:
        """Pat and Robin, of these ``genders``, with a child of Pat's, married as ``spouses``."""
        spec = parent({"id": "ann", "name": "Ann", "birth_year": 2020, "cost_override_annual": 0}, end=2027)
        pat = spec["people"][0]
        pat["gender"] = genders[0]
        bank = {"kind": "bank", "id": "robin_bank", "company": "Credit Union", "balance": 1000, "interest_pct": 0}
        spec["people"].append(
            {**pat, "id": "robin", "name": "Robin", "gender": genders[1], "children": [], "accounts": [bank]}
        )
        spec["relationships"] = {"marriages": [{"spouses": list(spouses)}]}
        if named is not None:
            spec["tax_elections"] = [elect(one) for one in named]
        return spec

    def paid(self, text: str) -> set:
        model = build(text, seed=1)
        model.run()
        ids = {person.unique_id: key for key, person in model.household.people.items()}
        return paid_to(model, ids)["ccb"]

    def test_the_first_spouse_of_the_marriage_or_the_mother_or_who_is_named(self):
        for given, who in (
            ({}, "pat"),
            ({"spouses": ("robin", "pat")}, "robin"),
            ({"genders": ("male", "female")}, "robin"),
            ({"genders": ("female", "male"), "named": ["robin"]}, "robin"),
            ({"named": ["robin"]}, "robin"),
        ):
            with self.subTest(given=given):
                self.assertEqual(self.paid(yaml.safe_dump(self.spec(**given))), {who})

    def test_a_saved_household(self):
        model = build(yaml.safe_dump(self.spec(named=["robin"])), seed=1)
        for _ in range(12):
            model.step()
        text = dumps(spec_from_model(model))
        self.assertEqual(yaml.safe_load(text)["tax_elections"], [elect("robin")])
        self.assertEqual(self.paid(text), {"robin"})
        plain = build(yaml.safe_dump(self.spec()), seed=1)
        self.assertNotIn("child_benefit_recipient", dumps(spec_from_model(plain)))

    def test_what_a_spec_may_not_say(self):
        for named, code in ((["lee"], "unknown_reference"), (["pat", "robin"], "child_benefit_recipient")):
            with self.subTest(named=named):
                found = validate_spec(HouseholdSpec.model_validate(self.spec(named=named)))
                codes = [(one.path, one.code) for one in found if one.level == "error"]
                self.assertEqual(codes, [(f"tax_elections[{len(named) - 1}].person", code)])


if __name__ == "__main__":
    unittest.main()
