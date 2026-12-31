# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrating spec files of an earlier format (:mod:`life_model.spec.migrate`, ``life-model migrate``)."""

import copy
import json
import re
import tempfile
import unittest
from pathlib import Path

import yaml

from .. import cli
from ..spec import HouseholdSpec, loads, validate_spec
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from .test_cli import invoke, invoke_json

#: A format 1 household that uses everything format 2 moved, with a comment at every place one can go.
OLD = """\
# A synthetic household.
spec_version: 1  # the format
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  # The first person.
  - id: alex
    name: Alex
    age: 60
    # From the statement.
    social_security:  # as of 2025
      claim_age: 67  # full retirement age
      # Covered earnings.
      earnings_history:
        2020: 50000
      # Nothing after 2020.

    retirement_age: 65
    spending: {amount_annual: 30000}
    jobs:
      - id: office
        company: Works
        salary_annual: 50000
        country: CA   # abroad
      - {id: shop, company: Shop, salary_annual: 100}
    accounts:
      - kind: bank
        balance: 100
      - {kind: tfsa, country: CA, balance: 5}  # opened in 2020
    us:
      # Worth it above the credit.
      feie: true  # Form 2555
      us_joint_election: false
      section_3121l_affiliates: [CA]
      healthcare:
        medicare: true  # at 65
    canada:
      cpp: {statement_at_65_monthly: 900}
      oas:
        residence_years_before_run: 3
      tfsa_room: 700
      rrsp_room: 50  # notice of assessment
      pension_split: auto
  - id: bo
    name: Bo
    age: 58
    retirement_age: 65
    spending: {amount_annual: 0}
    social_security: {claim_age: 70,
      earnings_history: {2020: 40000}}
# What happens.
events:
  - {action: retire, person: bo, at: {year: 2027}}
"""

NEW = """\
# A synthetic household.
spec_version: 2  # the format
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  # The first person.
  - id: alex
    name: Alex
    age: 60
    public_pensions:
      # From the statement.
      - program: social_security  # as of 2025
        claim_age: 67  # full retirement age
        # Covered earnings.
        earnings_history:
          2020: 50000
        # Nothing after 2020.
      - {program: ca_cpp, statement_at_65_monthly: 900}

    retirement_age: 65
    spending: {amount_annual: 30000}
    jobs:
      - id: office
        company: Works
        salary_annual: 50000
        country: CA   # abroad
        covered_by_agreement: [US]
      - {id: shop, company: Shop, salary_annual: 100}
    accounts:
      - kind: bank
        balance: 100
      - {kind: tfsa, country: CA, balance: 5, opening_room: 700}  # opened in 2020
      - {kind: rrsp, country: CA, opening_room: 50}  # notice of assessment
    healthcare:
      medicare: true  # at 65
    prior_residence:
      - {country: CA, years: 3}
  - id: bo
    name: Bo
    age: 58
    retirement_age: 65
    spending: {amount_annual: 0}
    public_pensions:
      - {program: social_security, claim_age: 70,
        earnings_history: {2020: 40000}}
tax_elections:
  # Worth it above the credit.
  - {election: foreign_earned_income_exclusion, person: alex}  # Form 2555
  - {election: pension_split, person: alex, share_pct: auto}
# What happens.
events:
  - {action: retire, person: bo, at: {year: 2027}}
"""


#: What format 1 kept away from what it describes, in block and flow layouts.
OLD_FIELDS = """\
# A synthetic couple.
spec_version: 1
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  - id: alex
    name: Alex
    age: 60
    # The shop.
    self_employment:  # since 2010
      id: shop
      # From the last Schedule C.
      net_profit_annual: 50000  # line 31
      business: Alex Shop
    # Vouchers.
    estimated_payments: {policy: safe_harbor}  # Form 1040-ES
    widowed_year: 2020  # in May
    retirement_age: 65
    spending: {amount_annual: 30000}
    jobs:
      - id: office
        company: Works
        salary_annual: 50000
        stock_plan:
          refresher_value: 1000
          # The purchase plan.
          espp_contribution_pct: 10  # of pay
          espp_lookback: true
      - {id: other, company: Other, salary_annual: 9, stock_plan: {espp_contribution_pct: 5}}
    accounts:
      - kind: bank
        balance: 100
      - kind: 401k
        job: office
        company_match_pct: 50  # half of it
        match_on_bonus: true
    housing:
      - kind: home
        id: house
        purchase_price: 400000
        pmi: true  # until 78%
        pmi_monthly: 120
        mortgage:
          original_amount: 390000
          rate_pct: 6
          term_years: 30
          start_year: 2024  # the deed
        expenses: {property_tax_pct: 1}
      - pmi: false
        kind: home
        purchase_price: 100000
        expenses: {property_tax_pct: 1}
    insurance:
      - {kind: auto, premium_annual: 900, coverage_amount: 1000, oop_max_annual: 5}
      - kind: ltc
        premium_annual: 900
        # Not a benefit of this policy.
        benefit_pct: 60  # wrong
        coverage_amount: 1000
  - id: bo
    name: Bo
    age: 58
    retirement_age: 65
    spending: {amount_annual: 0}
    accounts: [{kind: bank, balance: 1}]
relationships:
  marriages:
    # Married in 2022.
    - spouses: [alex, bo]
      filing_status: separate  # for the loan plan
# What happens.
events:
  - {action: buy_home, person: alex, at: {year: 2027}, home: {kind: home, purchase_price: 5, pmi: false, mortgage: {original_amount: 4, rate_pct: 6, term_years: 30, start_year: 2027}, expenses: {}}}
"""

NEW_FIELDS = """\
# A synthetic couple.
spec_version: 2
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  - id: alex
    name: Alex
    age: 60
    retirement_age: 65
    spending: {amount_annual: 30000}
    jobs:
      - id: office
        company: Works
        salary_annual: 50000
        stock_plan:
          refresher_value: 1000
        # The purchase plan.
        # of pay
        espp: {contribution_pct: 10, lookback: true}
      - {id: other, company: Other, salary_annual: 9, espp: {contribution_pct: 5}}
      # The shop.
      - kind: self_employed  # since 2010
        id: shop
        # From the last Schedule C.
        net_profit_annual: 50000  # line 31
        business: Alex Shop
    accounts:
      - kind: bank
        balance: 100
      - kind: 401k
        job: office
        match_tiers: [{match_pct: 50, up_to_pay_pct: 100}]  # half of it
        bonus_is_plan_pay: true
    housing:
      - kind: home
        id: house
        purchase_price: 400000
        mortgage:
          original_amount: 390000
          rate_pct: 6
          term_years: 30
          pmi: true  # until 78%
          pmi_monthly: 120
          origination: 2024-01  # the deed
        expenses: {property_tax_pct: 1}
      - kind: home
        purchase_price: 100000
        expenses: {property_tax_pct: 1}
    insurance:
      - {kind: auto, premium_annual: 900}
      - kind: ltc
        premium_annual: 900
        # Not a benefit of this policy.
        # wrong
        benefit_annual: 1000
  - id: bo
    name: Bo
    age: 58
    retirement_age: 65
    spending: {amount_annual: 0}
    accounts: [{kind: bank, balance: 1}]
relationships:
  marriages:
    # Married in 2022.
    - spouses: [alex, bo]
  widowed:
    - {person: alex, year: 2020}  # in May
estimated_payments:
  # Vouchers.
  - {person: alex, policy: safe_harbor}  # Form 1040-ES
tax_elections:
  - {election: married_filing_separately, person: alex}  # for the loan plan
# What happens.
events:
  - {action: buy_home, person: alex, at: {year: 2027}, home: {kind: home, purchase_price: 5, mortgage: {original_amount: 4, rate_pct: 6, term_years: 30, pmi: false}, expenses: {}}}
"""


OLD_ITEMS = """\
spec_version: 1
meta: {name: old, start_year: 2026, end_year: 2030}
people:
  - id: alex
    name: Alex
    age: 60
    retirement_age: 65
    spending: {amount_annual: 30000}
    # From the card.
    unpaid_bills_debt: 1200  # in March
    jobs:
      - kind: self_employed
        id: shop
        business: Alex Shop
        net_profit_annual: 50000
        sep_ira_contrib_pct: 20  # the broker's form
    accounts:
      - {kind: bank, balance: 90000}
      - kind: traditional_ira  # mine
        balance: 5000
    housing:
      - {kind: rental, id: flat, rent_monthly: 900}
      - kind: home
        id: house
        purchase_price: 400000
        mortgage:
          balance: 200000
          remaining_months: 200
          rate_pct: 4
          renewal_state:  # renewed in 2023
            original_amount: 300000
            rate_pct: 3
            payment_monthly: 1264.81
            term_months: 360
            payments_made: 120
            origination: 2013-01
            acquisition_cap: 190000  # less the car
            grandfathered_cap: 180000
        expenses: {property_tax_pct: 1}
    insurance:
      - {kind: disability, premium_annual: 900, coverage_amount: 0, benefit_pct: 60, benefits_taxable: true}
    giving:
      - kind: donation
        charity: A club
        amount_annual: 50
        tax_deductible: false  # no 501(c)(3)
events:
  # The big one.
  - id: go
    action: move
    person: alex
    at: {year: 2027, month: 6}
    state: TX
    end_rental: flat  # end of lease
    sell_home: house
  - action: move
    person: alex
    at: {year: 2028}
    # By the sea.
    new_rental:
      kind: rental
      id: beach
      rent_monthly: 1500  # with water
actuals:
  2026:
    # As filed.
    form_1040: {"1a": 0, "9": 50000}
    w2: []
    form_1099:
      - {form: 1099-INT, person: alex, boxes: {"1": 12}}  # the bank
    notes: x
"""

NEW_ITEMS = """\
spec_version: 2
meta: {name: old, start_year: 2026, end_year: 2030}
people:
  - id: alex
    name: Alex
    age: 60
    retirement_age: 65
    spending: {amount_annual: 30000}
    jobs:
      - kind: self_employed
        id: shop
        business: Alex Shop
        net_profit_annual: 50000
    accounts:
      - {kind: bank, balance: 90000}
      - kind: traditional_ira  # mine
        balance: 5000
        id: alex_plan
    housing:
      - {kind: rental, id: flat, rent_monthly: 900}
      - kind: home
        id: house
        purchase_price: 400000
        mortgage:
          balance: 200000
          remaining_months: 200
          rate_pct: 4
          original_schedule:  # renewed in 2023
            original_amount: 300000
            rate_pct: 3
            payment_monthly: 1264.81
            term_months: 360
            payments_made: 120
            origination: 2013-01
          acquisition_debt: 190000  # less the car
          grandfathered_debt: 180000
        expenses: {property_tax_pct: 1}
    insurance:
      - {kind: disability, premium_annual: 900, benefit_pct: 60, premiums_pretax: true}
    giving:
      - kind: donation
        charity: A club
        amount_annual: 50
        qualified_charity: false  # no 501(c)(3)
    debts:
      # From the card.
      - {kind: unpaid_bills_debt, balance: 1200}  # in March
    contribution_plans:
      - {account: alex_plan, profit_pct: 20}  # the broker's form
events:
  # The big one.
  - id: go
    action: move
    person: alex
    at: {year: 2027, month: 6}
    state: TX
  # end of lease
  - id: go_end_rental
    at: {relative: {after: go, years: 0}}
    person: alex
    action: end_rental
    rental: flat
  - id: go_sell_home
    at: {relative: {after: go_end_rental, years: 0}}
    person: alex
    action: sell_home
    home: house
  - action: start_rental
    person: alex
    at: {year: 2028}
    # By the sea.
    rental:
      kind: rental
      id: beach
      rent_monthly: 1500  # with water
actuals:
  2026:
    notes: x
    # As filed.
    # the bank
    documents:
      - {form: '1040', lines: {1a: 0, '9': 50000}}
      - {form: 1099-INT, person: alex, boxes: {'1': 12}}
"""


def _person(**fields) -> dict:
    return {
        "spec_version": 1,
        "meta": {"name": "x", "start_year": 2026},
        "people": [
            {"id": "alex", "name": "Alex", "age": 40, "retirement_age": 65, "spending": {"amount_annual": 1}, **fields}
        ],
    }


class TestTheText(unittest.TestCase):
    def test_every_move_keeps_its_comments(self):
        result = migrate_text(OLD)
        self.assertEqual(result.text, NEW)
        self.assertTrue(result.comments_kept)
        self.assertEqual(yaml.safe_load(result.text), migrate_data(yaml.safe_load(OLD))[0])
        self.assertEqual(
            [str(change) for change in result.changes],
            [
                "spec_version: 1 -> spec_version: 2",
                "people[0].social_security -> people[0].public_pensions[0] (program: social_security)",
                "people[0].canada.cpp -> people[0].public_pensions[1] (program: ca_cpp)",
                "people[0].us.healthcare -> people[0].healthcare",
                "people[0].canada.oas -> people[0].prior_residence",
                "people[0].us.feie -> tax_elections[0] (election: foreign_earned_income_exclusion)",
                "people[0].canada.pension_split -> tax_elections[1] (election: pension_split)",
                "people[0].canada.tfsa_room -> people[0].accounts[1].opening_room (tfsa)",
                "people[0].canada.rrsp_room -> people[0].accounts[2].opening_room (rrsp)",
                "people[0].us.section_3121l_affiliates -> people[0].jobs[0].covered_by_agreement",
                "people[1].social_security -> people[1].public_pensions[0] (program: social_security)",
            ],
        )

    def test_every_field_moves_to_what_it_describes_with_its_comments(self):
        result = migrate_text(OLD_FIELDS)
        self.assertEqual(result.text, NEW_FIELDS)
        self.assertTrue(result.comments_kept)
        self.assertEqual(yaml.safe_load(result.text), migrate_data(yaml.safe_load(OLD_FIELDS))[0])
        self.assertEqual([f for f in validate_spec(yaml.safe_load(result.text)) if f.level == "error"], [])
        changes = [str(change) for change in result.changes]
        for expected in (
            "people[0].self_employment -> people[0].jobs[2] (kind: self_employed)",
            "people[0].widowed_year -> relationships.widowed[0]",
            "people[0].housing[1].pmi -> dropped: the home has no mortgage",
            "people[0].insurance[0].oop_max_annual -> dropped: it sets nothing on auto insurance",
        ):
            self.assertIn(expected, changes)

    def test_every_item_moves_to_what_it_describes_with_its_comments(self):
        loan = "people[0].housing[1].mortgage"
        result = migrate_text(OLD_ITEMS)
        self.assertEqual(result.text, NEW_ITEMS)
        self.assertTrue(result.comments_kept)
        self.assertEqual(yaml.safe_load(result.text), migrate_data(yaml.safe_load(OLD_ITEMS))[0])
        self.assertEqual([f for f in validate_spec(yaml.safe_load(result.text)) if f.level == "error"], [])
        self.assertEqual(
            [str(change) for change in result.changes],
            [
                "spec_version: 1 -> spec_version: 2",
                "events[0].end_rental -> events[1] (id: go_end_rental, action: end_rental)",
                "events[0].sell_home -> events[2] (id: go_sell_home, action: sell_home)",
                "events[3].new_rental (of a move to nowhere) -> the event itself, action: start_rental",
                "people[0].unpaid_bills_debt -> people[0].debts[0] (kind: unpaid_bills_debt)",
                f"{loan}.renewal_state.acquisition_cap -> {loan}.acquisition_debt",
                f"{loan}.renewal_state.grandfathered_cap -> {loan}.grandfathered_debt",
                f"{loan}.renewal_state -> {loan}.original_schedule",
                "people[0].insurance[0].coverage_amount -> dropped: it sets nothing on disability insurance",
                "people[0].insurance[0].benefits_taxable -> people[0].insurance[0].premiums_pretax",
                "people[0].giving[0].tax_deductible -> people[0].giving[0].qualified_charity",
                "people[0].jobs[0].sep_ira_contrib_pct -> people[0].contribution_plans[0] (into alex_plan)",
                "actuals.2026.form_1040, actuals.2026.form_1099 -> actuals.2026.documents",
            ],
        )

    def test_a_file_of_actual_records(self):
        records = "form_1040: {'1a': 5}  # filed\nw2:\n  - person: a  # her\n    boxes: {'1': 5}\n"
        documents = [{"form": "1040", "lines": {"1a": 5}}, {"form": "W-2", "person": "a", "boxes": {"1": 5}}]
        indented = "".join(f"  {line}\n" for line in records.splitlines())
        for text, read in (
            (records, lambda data: data),
            ("2025:\n" + indented, lambda data: data[2025]),
            ("actuals:\n  2025:\n" + indented.replace("  ", "    ", 1).replace("\n  ", "\n    "), None),
        ):
            with self.subTest(text=text):
                result = migrate_text(text)
                data = yaml.safe_load(result.text)
                self.assertEqual((read or (lambda data: data["actuals"][2025]))(data), {"documents": documents})
                self.assertEqual((result.comments_kept, result.text.count("#")), (True, 2))
                self.assertEqual(migrate_text(result.text).changes, [])

    def test_each_layout_reads_back_as_the_migrated_data(self):
        """Lists that are missing, empty or on one line, and a field beside its item's dash."""
        head = "spec_version: 1\nmeta: {name: x, start_year: 2026}\n"
        person = "people:\n  - id: a\n    age: 40\n"
        business = "    self_employment:  # mine\n      business: B\n      net_profit_annual: 5\n"
        for name, text in {
            "no jobs": head + person + business,
            "empty jobs": head + person + "    jobs: []\n" + business,
            "jobs on one line": head + person + "    jobs: [{company: C, salary_annual: 1}]\n" + business,
            "block fields": head + person + "    us:\n      # when\n      widowed_year: 2020  # May\n" + business,
            "a marriage on one line": head
            + person
            + "    widowed_year: 2020\nrelationships: {marriages: [{spouses: [b, c], filing_status: separate}]}\n",
            "empty relationships": head + person + "    widowed_year: 2020\nrelationships: {}\n",
            "elections before": head
            + person
            + "tax_elections:\n  - {election: x, person: a}\nevents:\n"
            + "  - action: marry  # soon\n    person: a\n    spouse: b\n    filing_status: separate\n",
            "a job event": head
            + person
            + "events:\n  - action: change_job\n    person: a\n    new_job:\n      company: C\n"
            + "      stock_plan:\n        espp_contribution_pct: 5  # all of it\n      salary_annual: 9\n",
            "an account event": head
            + person
            + "events:\n  - {action: add_account, person: a, account: {kind: 401k, company_match_pct: 50}}\n",
            "a move on one line": head
            + person
            + "events:\n  # Go.\n  - {action: move, person: a, state: TX, sell_home: h, end_rental: r}\n"
            + "  - {action: retire, person: a}\n",
            "moves on one line": head + person + "events: [{action: move, person: a, state: TX, sell_home: h}]\n",
            "several returns": head
            + person
            + "actuals:\n  2026:\n    returns:\n      - filer: a  # hers\n        form_1040: {'1a': 5}\n"
            + "    w2: []\n",
            "a business without an IRA": head
            + person
            + "    jobs:\n      - {kind: self_employed, business: B, sep_ira_contrib_pct: 5}\n",
            "beside the dash": head + person + "    housing:\n      - pmi: true  # yes\n        mortgage:\n"
            "          rate_pct: 6\n",
        }.items():
            with self.subTest(layout=name):
                result = migrate_text(text)
                migrated = migrate_data(yaml.safe_load(text))[0]
                self.assertEqual(yaml.safe_load(result.text), migrated)
                self.assertIsNone(outdated(migrated))
                if result.comments_kept:
                    self.assertEqual(result.text.count("#"), text.count("#"))
                again = migrate_text(result.text)
                self.assertEqual((again.text, again.changes), (result.text, []))

    def test_where_a_person_lives_is_one_list(self):
        head = "spec_version: 2\nmeta: {name: x, start_year: 2026}\npeople:\n"
        for old, new in {
            "  - id: a\n    # Home.\n    state: CA  # west\n    age: 40\n": (
                "  - id: a\n    # Home.\n    residency: [{state: CA}]  # west\n    age: 40\n"
            ),
            "  - id: a\n    state: CA  # west\n    age: 40\n    residency:\n      - ['2027-07', NY]  # work\n    jobs: []\n": (
                "  - id: a\n    # work\n    residency: [{state: CA}, {from: 2027-07, state: NY}]  # west\n    age: 40\n"
                "    jobs: []\n"
            ),
            "  - state: CA\n    residency: [['2027-07', NY]]\n    id: a\n": (
                "  - residency: [{state: CA}, {from: 2027-07, state: NY}]\n    id: a\n"
            ),
            "  - {id: a, country: CA, province: BC, residency: [{from: 2028-01, country: US}]}\n": (
                "  - {id: a, residency: [{country: CA, province: BC}, {from: 2028-01, country: US}]}\n"
            ),
            # As format 1 read it: an entry of the first month replaces the state, and one before it did nothing.
            "  - {id: a, state: CA, residency: [['2028-01', TX], ['2026-01', NY], ['2020-01', NJ]]}\n": (
                "  - {id: a, residency: [{from: 2026-01, state: NY}, {from: 2028-01, state: TX}]}\n"
            ),
            "  - {id: a, state: null, age: 40}\n": "  - {id: a, age: 40}\n",
        }.items():
            with self.subTest(old=old):
                result = migrate_text(head + old)
                self.assertEqual((result.text, result.comments_kept), (head + new, True))
                self.assertIsNotNone(outdated(yaml.safe_load(head + old)))
                self.assertIsNone(outdated(yaml.safe_load(result.text)))

    def test_the_result_is_a_spec(self):
        spec = loads(migrate_text(OLD).text)
        self.assertEqual(spec.person("alex").public_pension("social_security").claim_age, 67)
        self.assertEqual(spec.tax_elections[0].election, "foreign_earned_income_exclusion")
        self.assertEqual(spec.person("alex").jobs[0].covered_by_agreement, ["US"])

    def test_a_current_file_is_left_alone(self):
        again = migrate_text(NEW)
        self.assertEqual((again.text, again.changes), (NEW, []))

    def test_a_layout_the_editor_does_not_handle_is_written_out_again(self):
        one_line = yaml.safe_dump(_person(social_security={"claim_age": 67}), default_flow_style=True)
        anchored = OLD.replace("social_security:  #", "social_security: &ss  #")
        first_key = "spec_version: 1\nmeta: {name: x, start_year: 2026}\npeople:\n- social_security: {claim_age: 67}\n"
        for text, kept in ((one_line, True), (anchored, False), (first_key + "  id: a  # me\n", False)):
            with self.subTest(text=text[:60]):
                result = migrate_text(text, "yaml")
                self.assertEqual(yaml.safe_load(result.text), migrate_data(yaml.safe_load(text))[0])
                self.assertEqual(result.comments_kept, kept)

    def test_json(self):
        data = yaml.safe_load(OLD)
        data["people"] = json.loads(json.dumps(data["people"]))
        result = migrate_text(json.dumps(data))
        self.assertEqual(json.loads(result.text), migrate_data(data)[0])

    def test_unreadable_text(self):
        with self.assertRaisesRegex(MigrationError, "not readable as YAML"):
            migrate_text("a: [")


class TestTheData(unittest.TestCase):
    def test_the_input_is_not_changed(self):
        data = yaml.safe_load(OLD)
        before = copy.deepcopy(data)
        migrate_data(data)
        self.assertEqual(data, before)

    def test_the_us_block_spelling_of_a_field_is_the_persons_field(self):
        block = {"social_security": {"claim_age": 67}, "widowed_year": 2020, "us_joint_election": True}
        spec, _ = migrate_data(_person(us=block))
        (person,) = spec["people"]
        self.assertNotIn("us", person)
        self.assertEqual(person["public_pensions"], [{"program": "social_security", "claim_age": 67}])
        self.assertEqual(spec["relationships"], {"widowed": [{"person": "alex", "year": 2020}]})
        self.assertEqual(spec["tax_elections"], [{"election": "nonresident_spouse_as_resident", "person": "alex"}])

    def test_what_sets_nothing_is_dropped_and_said(self):
        spec, changes = migrate_data(_person(us={"feie": False}, social_security=None))
        self.assertNotIn("tax_elections", spec)
        self.assertEqual(set(spec["people"][0]) & {"us", "social_security", "public_pensions"}, set())
        self.assertEqual(
            [str(change) for change in changes[1:]],
            ["people[0].social_security -> dropped: it sets nothing", "people[0].us -> dropped: it sets nothing"],
        )

    def test_a_field_of_the_us_block_goes_straight_to_its_place(self):
        business = {"business": "B", "net_profit_annual": 5}
        _, changes = migrate_data(_person(us={"self_employment": business, "estimated_payments": {"quarterly": 1}}))
        self.assertEqual(
            [str(change) for change in changes[1:]],
            [
                "people[0].us.self_employment -> people[0].jobs[0] (kind: self_employed)",
                "people[0].us.estimated_payments -> estimated_payments[0]",
            ],
        )

    def test_a_mortgages_start_year_is_its_origination_only_where_it_was_read(self):
        def mortgage(**fields):
            home = {"kind": "home", "mortgage": {"original_amount": 5, "start_year": 2020, **fields}}
            return migrate_data(_person(housing=[home]))[0]["people"][0]["housing"][0]["mortgage"]

        self.assertEqual(mortgage(), {"original_amount": 5, "origination": "2020-01"})
        self.assertEqual(mortgage(balance=4), {"original_amount": 5, "balance": 4})
        self.assertEqual(mortgage(origination="2020-06"), {"original_amount": 5, "origination": "2020-06"})
        self.assertEqual(mortgage(start_year=2026), {"original_amount": 5})

    def test_a_business_contributes_to_the_account_it_did(self):
        def migrated(*accounts, **business):
            job = {"kind": "self_employed", "id": "biz", "business": "B", "sep_ira_contrib_pct": 10, **business}
            (person,) = migrate_data(_person(jobs=[job], accounts=list(accounts)))[0]["people"]
            self.assertEqual(set(person["jobs"][0]), {"kind", "id", "business"})
            return person["accounts"], person.get("contribution_plans")

        ira = {"kind": "traditional_ira", "id": "ira", "balance": 5}
        solo = {"kind": "401k", "id": "solo", "job": "biz"}
        for accounts, business, into in (
            ([ira, solo], {}, "solo"),
            ([ira, {**ira, "id": "sep"}], {"sep_account": "sep"}, "sep"),
            ([ira, {**ira, "id": "a_first"}], {}, "a_first"),  # the order the accounts were built in
            ([], {}, "alex_plan"),
        ):
            with self.subTest(into=into):
                found, plans = migrated(*accounts, **business)
                self.assertEqual(plans, [{"account": into, "profit_pct": 10}])
                self.assertIn(into, [account["id"] for account in found])
        self.assertEqual(migrated(ira, sep_ira_contrib_pct=0, sep_account="ira"), ([ira], None))

    def test_a_renewed_loans_grandfathered_debt_stays_what_it_was(self):
        def mortgage(**state):
            home = {"kind": "home", "mortgage": {"renewal_state": state}}
            return migrate_data(_person(housing=[home]))[0]["people"][0]["housing"][0]["mortgage"]

        early, late = {"origination": "2015-06"}, {"origination": "2019-06"}
        self.assertEqual(mortgage(**early), {"original_schedule": early, "grandfathered_debt": 0})
        self.assertEqual(mortgage(**late, grandfathered_cap=0), {"original_schedule": late})
        self.assertEqual(
            mortgage(**late, grandfathered_cap=5, acquisition_cap=None),
            {"original_schedule": late, "grandfathered_debt": 5},
        )

    def test_affiliates_without_a_job_there_are_reported(self):
        _, changes = migrate_data(_person(us={"section_3121l_affiliates": ["CA"]}))
        self.assertIn("dropped: the person has no job in those countries", str(changes[-1]))

    def test_what_it_cannot_settle_is_an_error(self):
        ss = {"claim_age": 67}
        room = [{"kind": "tfsa", "country": "CA", "opening_room": 1}]
        for data, message in (
            (_person(social_security=ss, us={"social_security": ss}), "gives social_security twice"),
            (_person(widowed_year=2020, us={"widowed_year": 2020}), "gives widowed_year twice"),
            (_person(accounts=room, canada={"tfsa_room": 2}), "keep one"),
            (_person(accounts=[{"kind": "401k", "company_match_pct": 5, "match_tiers": [{}]}]), "match_tiers and comp"),
            (_person(accounts=[{"match_on_bonus": True, "bonus_is_plan_pay": False}]), "bonus_is_plan_pay and match"),
            (_person(housing=[{"pmi": True, "mortgage": {"pmi": False}}]), "on the home and on its mortgage"),
            (_person(self_employment=5), "self_employment is not a mapping"),
            (_person(state="CA", residency=[{"state": "NY"}]), "gives state and a residency without a 'from'"),
            ({**_person(state="CA"), "meta": {"name": "x"}}, "meta gives no start_year"),
            (
                _person(
                    jobs=[{"kind": "self_employed", "sep_ira_contrib_pct": 5}],
                    accounts=[{"kind": "traditional_ira"}, {"kind": "traditional_ira"}],
                ),
                "several accounts their business could contribute to",
            ),
            (
                {**_person(), "actuals": {2026: {"w2": [{"person": "a"}], "documents": [{"form": "1040"}]}}},
                "are both given",
            ),
            (
                {
                    **_person(),
                    "relationships": {"marriages": [{"spouses": ["alex", "bo"], "filing_status": "separate"}]},
                    "events": [{"action": "marry", "person": "alex", "spouse": "cy"}],
                },
                "files separately in one marriage and jointly in another",
            ),
            (_person(us={"nope": 1}), "us.nope is not a field of format 1"),
            ({**_person(), "spec_version": 9}, "spec_version 9 is not a format"),
            ({"people": {"alex": {"social_security": ss}}}, "a change file is migrated by hand"),
            ([], "not a mapping"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(MigrationError, message):
                migrate_data(data)


class TestAnOldSpecIsRefused(unittest.TestCase):
    def test_a_format_1_file_says_how_to_migrate_it(self):
        (finding,) = validate_spec(yaml.safe_load(OLD))
        self.assertEqual(finding.code, "schema.outdated_spec")
        self.assertIn("life-model migrate", finding.message)

    def test_a_moved_field_says_where_it_went(self):
        for name, value in (("social_security", {}), ("us", {}), ("canada", {}), ("widowed_year", 2020)):
            data = _person(**{name: value})
            del data["spec_version"]
            with self.subTest(name=name):
                self.assertTrue(outdated(data).startswith(f"people[0].{name} is "))
                with self.assertRaisesRegex(ValueError, re.escape(f"people[0].{name} is ")):
                    HouseholdSpec.model_validate(data)

    def test_data_of_the_wrong_shape_is_the_schemas_to_refuse(self):
        for fields in ({"jobs": "x"}, {"unpaid_bills_debt": 5, "debts": 3}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                HouseholdSpec.model_validate({**_person(**fields), "spec_version": 2})
        data = {
            **_person(),
            "spec_version": 2,
            "actuals": {2026: {"w2": "x"}},
            "events": [{"id": [], "action": "move"}],
        }
        self.assertIsNone(outdated({**data, "events": 5}))
        with self.assertRaises(ValueError):
            HouseholdSpec.model_validate(data)

    def test_the_guide_the_messages_name_exists(self):
        root = Path(__file__).resolve().parents[3]
        if not (root / "docs").is_dir():
            self.skipTest("the docs are not installed")
        guide = (root / "docs" / "migrating-specs.md").read_text(encoding="utf-8")
        for old in ("feie", "us_joint_election", "section_3121l_affiliates", "pension_split", "tfsa_room", "rrsp_room"):
            self.assertIn(old, guide)
        for old in (
            "widowed_year",
            "self_employment",
            "estimated_payments",
            "filing_status",
            "pmi_monthly",
            "start_year",
        ):
            self.assertIn(old, guide)
        for old in ("espp_", "company_match_pct", "match_on_bonus", "coinsurance_pct"):
            self.assertIn(old, guide)
        for old in ("end_rental", "sell_home", "buy_home", "new_rental", "sep_ira_contrib_pct", "sep_account"):
            self.assertIn(old, guide)
        for old in ("unpaid_bills_debt", "tax_deductible", "benefits_taxable", "renewal_state", "acquisition_cap"):
            self.assertIn(old, guide)
        for old in ("grandfathered_cap", "form_1040", "schedules", "state_return", "returns", "w2", "form_1099"):
            self.assertIn(old, guide)


class TestTheCommand(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.path = self.tmp / "house.yaml"
        self.path.write_text(OLD)

    def test_it_reports_and_writes_nothing_by_default(self):
        code, out, _ = invoke("migrate", str(self.path))
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("people[0].us.feie -> tax_elections[0]", out)
        self.assertIn("nothing written", out)
        self.assertEqual(self.path.read_text(), OLD)

    def test_write_keeps_the_original(self):
        current = self.tmp / "current.yaml"
        current.write_text(NEW)
        code, payload = invoke_json("migrate", str(self.path), str(current), "--write")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(self.path.read_text(), NEW)
        self.assertEqual((self.tmp / "house.yaml.bak").read_text(), OLD)
        self.assertFalse((self.tmp / "current.yaml.bak").exists())
        self.assertEqual([row["written"] for row in payload["files"]], [str(self.path), None])
        self.assertEqual(payload["files"][0]["findings"], [])

    def test_it_never_replaces_a_backup_or_an_output(self):
        backup = self.tmp / "house.yaml.bak"
        backup.write_text("mine")
        self.assertEqual(invoke("migrate", str(self.path), "--write")[0], cli.EXIT_INVALID)
        self.assertEqual(invoke("migrate", str(self.path), "--output", str(backup))[0], cli.EXIT_INVALID)
        self.assertEqual((backup.read_text(), self.path.read_text()), ("mine", OLD))

    def test_a_file_of_actual_records(self):
        path = self.tmp / "2026-actuals.yaml"
        path.write_text("2026:\n  form_1040: {'1a': 5}\n  nope: 1\n")
        code, out, _ = invoke("migrate", str(path), "--write")
        self.assertEqual(code, 0)
        self.assertIn("2026.form_1040 -> 2026.documents", out)
        self.assertIn("nope", out)  # still not valid
        self.assertIn("documents:", path.read_text())

    def test_output(self):
        target = self.tmp / "new.yaml"
        self.assertEqual(invoke("migrate", str(self.path), "--output", str(target))[0], cli.EXIT_OK)
        self.assertEqual((target.read_text(), self.path.read_text()), (NEW, OLD))
        code = invoke("migrate", str(self.path), str(target), "--output", str(self.tmp / "x.yaml"))[0]
        self.assertEqual(code, cli.EXIT_INVALID)

    def test_one_bad_file_leaves_every_file_alone(self):
        bad = self.tmp / "bad.yaml"
        bad.write_text("spec_version: 1\n")
        code, _, err = invoke("migrate", str(self.path), str(bad), "--write")
        self.assertEqual(code, cli.EXIT_INVALID)
        self.assertIn("bad.yaml: not a household spec", err)
        self.assertEqual(self.path.read_text(), OLD)

    def test_what_is_still_wrong_is_reported(self):
        self.path.write_text(OLD.replace("age: 58", "age: old"))
        code, out, _ = invoke("migrate", str(self.path))
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("still not valid", out)
        self.assertIn("people[1].age", out)


if __name__ == "__main__":
    unittest.main()
