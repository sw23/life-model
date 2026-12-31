# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrating a file that already has some of the current format's fields: what the old fields hold joins what is there, and
a value given both ways is an error (:mod:`life_model.spec.migrate`)."""

import copy
import unittest

import yaml

from ..spec.migrate import MigrationError, migrate_data, migrate_text
from .spec_helpers import minimal

SOCIAL_SECURITY = {"claim_age": 67, "pia_override_monthly": 2400}
OAS = {"program": "ca_oas", "claim_age": 65}


def _person(**fields) -> dict:
    """A format 1 file of one person with ``fields`` at the end, in the order given."""
    data = copy.deepcopy(minimal())
    data["spec_version"] = 1
    data["people"][0].update(fields)
    return data


class TestPensions(unittest.TestCase):
    def _programs(self, data: dict) -> list[str]:
        return sorted(entry["program"] for entry in data["people"][0]["public_pensions"])

    def test_both_entries_are_kept_whichever_key_comes_first(self):
        fields = {"social_security": SOCIAL_SECURITY, "public_pensions": [OAS]}
        for order in (list(fields), list(reversed(fields))):
            data = _person(**{key: fields[key] for key in order})
            with self.subTest(order=order):
                migrated, _ = migrate_data(data)
                self.assertEqual(self._programs(migrated), ["ca_oas", "social_security"])
                text = migrate_text(yaml.safe_dump(data, sort_keys=False)).text
                self.assertEqual(yaml.safe_load(text), migrated)

    def test_a_block_of_the_us_or_canada_joins_them_too(self):
        blocks = {
            "social_security": {"us": {"social_security": SOCIAL_SECURITY}},
            "ca_cpp": {"canada": {"cpp": {"statement_at_65_monthly": 900}}},
        }
        for program, block in blocks.items():
            for fields in ({**block, "public_pensions": [OAS]}, {"public_pensions": [OAS], **block}):
                with self.subTest(fields=list(fields)):
                    self.assertEqual(self._programs(migrate_data(_person(**fields))[0]), sorted(["ca_oas", program]))

    def test_an_unset_list_after_the_block_does_not_replace_it(self):
        migrated, _ = migrate_data(_person(social_security=SOCIAL_SECURITY, public_pensions=None))
        self.assertEqual(self._programs(migrated), ["social_security"])

    def test_one_program_both_ways_is_an_error(self):
        entry = {"program": "social_security", "claim_age": 70}
        fields = {"social_security": SOCIAL_SECURITY, "public_pensions": [entry]}
        for order in (list(fields), list(reversed(fields))):
            with self.subTest(order=order), self.assertRaisesRegex(MigrationError, "social_security twice.*keep one"):
                migrate_data(_person(**{key: fields[key] for key in order}))

    def test_an_unset_field_after_the_us_block_does_not_replace_it(self):
        migrated, _ = migrate_data(_person(us={"healthcare": {"medicare": True}}, healthcare=None))
        self.assertEqual(migrated["people"][0]["healthcare"], {"medicare": True})


class TestFieldsGivenBothWays(unittest.TestCase):
    """The old field moves to a name that already holds a value: neither may be dropped."""

    def test_each_is_an_error(self):
        job = {"id": "j", "company": "Works", "salary_annual": 50000}
        home = {"kind": "home", "id": "h", "purchase_price": 300000, "expenses": {}}
        loan = {"original_amount": 200000, "rate_pct": 5, "term_years": 30}
        schedule = {"original_amount": 200000, "rate_pct": 5, "payment_monthly": 1074, "term_months": 360}
        policy = {"kind": "disability", "premium_annual": 100}
        cases = {
            "espp": {
                "jobs": [{**job, "stock_plan": {"espp_contribution_pct": 5}, "espp": {"contribution_pct": 10}}],
            },
            "original_schedule": {
                "housing": [{**home, "mortgage": {**loan, "renewal_state": schedule, "original_schedule": schedule}}],
            },
            "acquisition_debt": {
                "housing": [
                    {
                        **home,
                        "mortgage": {
                            **loan,
                            "renewal_state": {**schedule, "origination": "2020-01", "acquisition_cap": 1},
                            "acquisition_debt": 2,
                        },
                    }
                ],
            },
            "premiums_pretax": {"insurance": [{**policy, "benefits_taxable": True, "premiums_pretax": False}]},
            "qualified_charity": {
                "giving": [{"amount_annual": 10, "tax_deductible": True, "qualified_charity": False}],
            },
        }
        for name, fields in cases.items():
            with self.subTest(name), self.assertRaisesRegex(MigrationError, f"{name} is given.*keep one"):
                migrate_data(_person(**fields))

    def test_the_buyers_block_of_a_home_joins_that_of_the_event(self):
        data = _person()
        home = {"kind": "home", "id": "h", "purchase_price": 300000, "expenses": {}}
        event = {"action": "buy_home", "person": "alex", "at": {"year": 2026}, "home": home}
        home["canada"] = {"first_time_buyer": True}
        data["events"] = [{**event, "canada": {"municipality": "Toronto"}}]
        moved = migrate_data(data)[0]["events"][0]
        self.assertEqual((moved["home"]["municipality"], moved["first_time_buyer"]), ("Toronto", True))
        self.assertNotIn("canada", moved)
        data["events"][0]["canada"] = {"first_time_buyer": False}
        with self.assertRaisesRegex(MigrationError, "canada.first_time_buyer is given.*keep one"):
            migrate_data(data)

    def test_an_agreement_of_the_job_is_kept(self):
        job = {"id": "j", "company": "Works", "salary_annual": 50000, "country": "CA", "covered_by_agreement": ["CA"]}
        data = _person(jobs=[job], us={"section_3121l_affiliates": ["CA"]})
        migrated, _ = migrate_data(data)
        self.assertEqual(migrated["people"][0]["jobs"][0]["covered_by_agreement"], ["CA", "US"])
        text = migrate_text(yaml.safe_dump(data, sort_keys=False)).text
        self.assertEqual(yaml.safe_load(text), migrated)
        self.assertEqual(text.count("covered_by_agreement"), 1)


if __name__ == "__main__":
    unittest.main()
