# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A schema error is at a path of the file, which ``--set`` takes: without the kind of an item or the type of a field, which
Pydantic puts in its own paths. An id is given once, a dependent's too."""

import copy
import unittest

from ..spec import SpecValidationError, build_household, validate_spec
from ..spec.live import apply_event
from .spec_helpers import fixture_config, minimal, spec_of

#: By the wrong field's path: the collection, and the item with the field.
ITEMS = {
    "people[0].accounts[1].blance": ("accounts", {"kind": "bank", "blance": 5}),
    "people[0].accounts[1].interest_pct": ("accounts", {"kind": "bank", "interest_pct": "much"}),
    "people[0].accounts[1].country": ("accounts", {"kind": "tfsa", "balance": 5}),
    "people[0].jobs[1].salary_annual": ("jobs", {"company": "Next", "salary_annual": -1}),
    "people[0].jobs[1].busines": (
        "jobs",
        {"kind": "self_employed", "business": "A", "net_profit_annual": 1, "busines": 1},
    ),
    "people[0].debts[0].home": ("debts", {"kind": "heloc", "credit_limit": 5, "rate_pct": 6}),
    "people[0].housing[0].rent_monthly": ("housing", {"kind": "rental"}),
    "people[0].insurance[0]": (
        "insurance",
        {"kind": "life", "policy": "term", "death_benefit": 5, "premium_monthly": 5, "premium_increase_pct": 5},
    ),
    "people[0].giving[0].charity": ("giving", {"kind": "donation", "amount_annual": 5}),
    "people[0].public_pensions[0].claims": ("public_pensions", {"program": "social_security", "claims": 5}),
    "people[0].children[0].float": ("children", {"name": "Kid", "birth_year": 2020, "float": 5}),
    "events[0].amount": ("events", {"action": "one_time_expense", "person": "alex", "at": 2027}),
    "events[0].account.balnce": (
        "events",
        {"action": "add_account", "person": "alex", "at": 2027, "account": {"kind": "roth_ira", "balnce": 4}},
    ),
    "events[0].account": ("events", {"action": "contribute", "person": "alex", "at": 2027, "amount": 5}),
    "events[0].new_job.company": (
        "events",
        {"action": "change_job", "person": "alex", "at": 2027, "new_job": {"salary_annual": 5}},
    ),
    "tax_elections[0].until": (
        "tax_elections",
        {"election": "married_filing_separately", "person": "alex", "until": "never"},
    ),
}


class TestThePathOfASchemaError(unittest.TestCase):
    def test_it_is_in_the_file(self):
        for path, (collection, item) in ITEMS.items():
            data = copy.deepcopy(minimal())
            holder = data if collection in ("events", "tax_elections") else data["people"][0]
            holder[collection] = [*holder.get(collection, []), item]
            with self.subTest(path):
                self.assertEqual({f.path for f in validate_spec(data)}, {path})

    def test_in_a_list_in_a_field_of_two_types(self):
        data = minimal(contribution_plans=[{"account": "a", "amount_annual": 5, "months": [1, 13]}])
        self.assertIn("people[0].contribution_plans[0].months[1]", [f.path for f in validate_spec(data)])

    def test_of_an_event_applied_to_a_running_model(self):
        built = build_household(spec_of(minimal()), config=fixture_config())
        with self.assertRaises(SpecValidationError) as caught:
            apply_event(built.model, {"action": "one_time_expense", "person": "alex", "amount": -5})
        self.assertEqual([f.path for f in caught.exception.findings], ["events[0].amount"])


class TestTheIdsOfDependents(unittest.TestCase):
    def test_one_id_twice(self):
        for other in ({"id": "robin", "name": "Lee"}, {"id": "alex", "name": "Lee"}):
            data = minimal(dependents=[{"id": "robin", "name": "Robin"}, other])
            found = [(f.code, f.path) for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
            self.assertEqual(
                found, [("duplicate_id", "people[0].dependents[1].id" if other["id"] == "robin" else found[0][1])]
            )
            self.assertIn("dependents", found[0][1])


if __name__ == "__main__":
    unittest.main()
