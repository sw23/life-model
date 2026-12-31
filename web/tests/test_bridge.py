# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The web app's Python bridge: ``python -m pytest web/tests``."""

import ast
import importlib.util
import json
import unittest
from pathlib import Path

from life_model import api
from life_model.config.financial_config import FinancialConfig
from life_model.countries import known_countries

BRIDGE = Path(__file__).resolve().parents[1] / "src" / "engine" / "bridge.py"


#: Someone in Ontario, with a CPP pension of 900 a month and OAS.
CANADIAN = {
    "spec_version": 2,
    "meta": {"name": "Test", "start_year": 2026, "end_year": 2028, "default_country": "CA"},
    "people": [
        {
            "id": "pat",
            "name": "Pat",
            "age": 70,
            "birth": "1956-01",
            "retirement_age": 65,
            "residency": [{"country": "CA", "province": "ON"}],
            "prior_residence": [{"country": "CA", "years": 52}],
            "spending": {"amount_annual": 30000, "growth_pct": "economy"},
            "accounts": [
                {"kind": "bank", "balance": 10000},
                {"kind": "rrsp", "country": "CA", "balance": 400000},
            ],
            "public_pensions": [
                {"program": "ca_cpp", "claim_age": 65, "pension_paid_monthly": 900},
                {"program": "ca_oas", "claim_age": 65},
            ],
        }
    ],
}


def load_bridge():
    spec = importlib.util.spec_from_file_location("web_bridge", BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestBridge(unittest.TestCase):
    def setUp(self):
        self.bridge = load_bridge()

    def call(self, method, *args):
        return json.loads(self.bridge.call(method, json.dumps(args)))

    def test_every_example_runs_with_the_package_numbers(self):
        for row in self.call("catalog")["value"]["examples"]:
            with self.subTest(row["name"]):
                household = self.call("example", row["name"])["value"]
                outcome = self.call("run", household)["value"]
                seed = household["meta"].get("seed", self.bridge.DEFAULT_SEED)
                expected = api.summarize(api.run(api.example_spec(row["name"]), seed=seed))
                benefits = [row.pop("Benefits") for row in outcome["nominal"]["yearly"]]
                self.assertEqual(outcome["nominal"], json.loads(json.dumps(expected)))
                self.assertGreater(max(benefits), 0)  # every example reaches retirement
                self.assertEqual(outcome["real"]["dollars"], "real")

    def test_the_usual_growth_rates_are_also_the_averages_when_they_vary(self):
        # The form shows the same usual rates either way.
        varying = FinancialConfig().economy.stochastic
        rates = self.call("catalog")["value"]["rates"]
        self.assertEqual(rates["equity_return"], varying.equity_mean)
        for name in ("inflation", "wage_growth", "home_appreciation", "cash_yield"):
            self.assertEqual(rates[name], getattr(varying, f"{name}_mean"), name)

    def test_the_regions_are_those_that_can_be_simulated(self):
        regions = self.call("catalog")["value"]["regions"]
        self.assertEqual(set(regions), {country.code for country in known_countries() if country.simulated})
        self.assertEqual(regions["CA"], ["ON"])
        self.assertIn("NY", regions["US"])
        self.assertNotIn("DEFAULT", regions["US"])

    def test_deaths(self):
        household = self.call("example", "retiree_couple")["value"]
        deaths = self.call("run", household)["value"]["deaths"]
        self.assertEqual([death["message"].split(" at ")[0] for death in deaths], ["Lee died", "Pat died"])
        for person in household["people"]:
            person.pop("mortality")
        self.assertEqual(self.call("run", household)["value"]["deaths"], [])

    def test_yaml_round_trip(self):
        household = self.call("example", "married_homeowners")["value"]
        text = self.call("toYaml", household)["value"]
        self.assertEqual(self.call("parse", text)["value"], {"household": household, "findings": []})

    def test_a_change_names_list_items_by_id(self):
        household = self.call("example", "single_renter")["value"]
        person = household["people"][0]
        patch = {
            "people": {
                person["id"]: {
                    "retirement_age": 61,
                    "debts+": [{"kind": "car", "balance": 9000, "rate_pct": 5, "payment_monthly": 300}],
                }
            }
        }
        changed = self.call("change", household, patch)["value"]["household"]["people"][0]
        self.assertEqual(changed["retirement_age"], 61)
        self.assertEqual(len(changed["debts"]), len(person["debts"]) + 1)

    def test_a_change_that_does_not_fit_says_why(self):
        household = self.call("example", "single_renter")["value"]
        for patch, message in (
            ({"people": {"nobody": {"age": 3}}}, "no item with id 'nobody'"),
            ({"meta": {"end_yaer": 2050}}, "Extra inputs are not permitted"),
        ):
            with self.subTest(patch):
                changed = self.call("change", household, patch)["value"]
                self.assertIsNone(changed["household"])
                self.assertIn(message, changed["findings"][0]["message"])

    def test_a_canadian_household_has_its_pensions_and_currency(self):
        household = json.loads(json.dumps(CANADIAN))
        outcome = self.call("run", household)["value"]
        self.assertEqual([finding["code"] for finding in outcome["findings"]], ["supplement_not_paid"])
        self.assertEqual(outcome["real"]["currency"], "CAD")
        self.assertGreater(outcome["real"]["yearly"][-1]["Benefits"], 12 * 900)

    def test_what_the_simulator_warns_of_while_it_runs_is_a_finding(self):
        (finding,) = self.call("run", CANADIAN)["value"]["findings"]
        self.assertEqual(finding["level"], "warning")
        self.assertIn("Pat's income is low enough in at least one year for the Guaranteed Income", finding["message"])
        benefit = "the Guaranteed Income Supplement or the Allowance"
        self.assertEqual(finding["details"], {"names": "Pat", "benefit": benefit})
        well_off = json.loads(json.dumps(CANADIAN))
        well_off["people"][0]["public_pensions"][0]["pension_paid_monthly"] = 3000
        self.assertEqual(self.call("run", well_off)["value"]["findings"], [])

    def test_a_warning_from_the_validator_is_a_finding_once(self):
        household = json.loads(json.dumps(CANADIAN))
        household["people"][0]["accounts"].append({"kind": "bank", "balance": 1})
        messages = [finding["message"] for finding in self.call("run", household)["value"]["findings"]]
        self.assertEqual(sum("2 bank accounts" in message for message in messages), 1)

    def test_spouses_in_different_states_are_a_finding_with_the_state_that_taxes_them(self):
        household = self.call("example", "married_homeowners")["value"]
        household["meta"]["end_year"] = household["meta"]["start_year"] + 1
        for first, taxed_in in (({"residency": [{"state": "NY"}]}, "NY"), ({"residency": None}, "Other")):
            with self.subTest(taxed_in):
                household["people"][0] |= first
                household["people"][1]["residency"] = [{"state": "CA"}]
                findings = self.call("run", household)["value"]["findings"]
                (finding,) = [each for each in findings if each["code"] == "spouses_in_different_regions"]
                self.assertEqual(finding["details"], {"region": taxed_in})

    def test_an_event_after_the_last_year_is_a_finding_once(self):
        household = self.call("example", "single_renter")["value"]
        household["events"] = [
            {"person": household["people"][0]["id"], "action": "one_time_expense", "at": {"year": 2150}, "amount": 1}
        ]
        (finding,) = self.call("run", household)["value"]["findings"]
        self.assertEqual((finding["code"], finding["path"]), ("event_after_end", "events[0].at"))
        self.assertEqual(finding["details"], {"year": "2150", "end": str(household["meta"]["end_year"])})

    def test_every_warning_of_a_run_has_a_code(self):
        # For one more, add its code to _CODES in bridge.py and its text to FORM_MESSAGES in findingText.ts.
        package = Path(api.__file__).parent
        warned = set()
        for path in package.rglob("*.py"):
            if "tests" in path.relative_to(package).parts:
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and ast.unparse(node.func) in ("warnings.warn", "warn"):
                    given = [*node.args[1:2], *(word.value for word in node.keywords if word.arg == "category")]
                    if not given or ast.unparse(given[0]) == "UserWarning":
                        warned.add(path.relative_to(package).as_posix())
        coded = {
            "lifeevents.py",  # event_out_of_run
            "countries/us/regions.py",  # spouses_in_different_regions
            "countries/ca/supplements.py",  # supplement_not_paid
        }
        self.assertEqual(warned, coded)

    def test_canadian_taxes_are_those_of_the_golden_household(self):
        golden = BRIDGE.parents[3] / "src/life_model/tests/goldens/households/ca_employee_2026"
        household = self.call("parse", (golden / "spec.yaml").read_text())["value"]["household"]
        outcome = self.call("run", household)["value"]
        payable = json.loads((golden / "expected.json").read_text())["lines"]["pat"]["T1:43500"]
        contributions = 3519.45 + 711 + 216 + 1123.07  # CPP, CPP2 and EI, from its worksheet.md
        self.assertAlmostEqual(outcome["nominal"]["yearly"][0]["Taxes"], payable + contributions, delta=0.02)
        american = self.call("run", self.call("example", "single_renter")["value"])["value"]
        self.assertEqual(set(outcome["real"]["yearly"][0]), set(american["real"]["yearly"][0]))

    def test_the_household_format(self):
        top = self.call("householdFormat", None)["value"]
        self.assertIn("people (list of Person, required): ", top)
        self.assertIn("CarLoan", top.splitlines()[-1])
        self.assertIn("rate_pct (number, required): APR.", self.call("householdFormat", "CarLoan")["value"])
        self.assertIn("There is no section 'Boat'", self.call("householdFormat", "Boat")["error"])

    def test_a_household_saved_in_an_older_format_still_opens(self):
        current = self.call("example", "single_renter")["value"]
        self.assertEqual(self.call("upgrade", current)["value"], current)
        state = current["people"][0]["residency"][0]["state"]
        older = json.loads(json.dumps(current))
        del older["people"][0]["residency"]
        older["people"][0]["state"] = state  # as the app saved it at first
        self.assertEqual(self.call("run", older)["value"]["findings"][0]["code"], "schema.outdated_spec")
        self.assertEqual(self.call("upgrade", older)["value"]["people"][0]["residency"], [{"state": state}])
        self.assertEqual(self.call("parse", json.dumps(older))["value"], {"household": current, "findings": []})

    def test_errors_come_back_as_findings(self):
        household = self.call("example", "single_renter")["value"]
        household["people"][0]["age"] = 50  # no longer matches the birth month
        outcome = self.call("run", household)["value"]
        self.assertIsNone(outcome["nominal"])
        self.assertIn("birth_age_mismatch", [finding["code"] for finding in outcome["findings"]])

    def test_last_year_before_the_first(self):
        household = self.call("example", "single_renter")["value"]
        household["meta"]["end_year"] = household["meta"]["start_year"] - 1
        outcome = self.call("run", household)["value"]
        self.assertIsNone(outcome["nominal"])
        self.assertEqual(outcome["findings"][-1]["path"], "meta.end_year")

    def test_unreadable_text(self):
        for text in ("a: [1", "just words", "", "people: 3", "meta: text", "meta: [1]\npeople: []"):
            with self.subTest(text):
                parsed = self.call("parse", text)["value"]
                self.assertIsNone(parsed["household"])
                self.assertTrue(parsed["findings"])

    def test_explain_uses_the_last_run(self):
        self.assertIn("Nothing has been simulated", self.call("explain", 2030)["error"])
        self.call("run", self.call("example", "retiree_couple")["value"])
        self.assertTrue(self.call("explain", 2030)["value"].startswith("# 2030"))
        self.assertIn("outside the simulated years", self.call("explain", 1990)["error"])

    def test_a_run_aside_is_not_the_one_explained(self):
        household = self.call("example", "single_renter")["value"]
        other = self.call("example", "married_homeowners")["value"]
        self.call("run", household)
        explained = self.call("explain", 2030)
        self.assertEqual(self.call("run", other, False), self.call("run", other, False))
        self.assertEqual(self.call("explain", 2030), explained)
        self.assertNotEqual(self.call("run", other), self.call("run", household))


if __name__ == "__main__":
    unittest.main()
