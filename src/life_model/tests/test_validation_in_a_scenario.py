# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The validator checks a household against the config its run has: the scenario's brackets, ages and limits, whether the spec
names the scenario or the caller does."""

import tempfile
import unittest
import warnings
from pathlib import Path

from .. import api
from ..config.financial_config import FinancialConfig, default_financial_config
from ..config.scenarios import set_scenario_directory
from ..spec import SpecValidationError, validate_spec
from .spec_helpers import minimal


def _filling(bracket: float, scenario: str | None = None, event: bool = False) -> dict:
    data = minimal(age=60, retirement_age=64)
    data["meta"]["end_year"] = 2027
    if scenario is not None:
        data["meta"]["scenario"] = scenario
    person = data["people"][0]
    person["accounts"] += [{"kind": "traditional_ira", "balance": 500000}, {"kind": "roth_ira", "balance": 0}]
    if event:
        convert = {"action": "convert_to_roth", "person": "alex", "at": 2027, "fill_bracket_pct": bracket}
        data["events"] = [convert]
    else:
        person["roth_conversion"] = {"fill_bracket_pct": bracket}
    return data


def _run(data: dict, **options):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return api.run(data, seed=1, **options)


def _errors(data: dict, **options) -> list[str]:
    return [f.code for f in api.validate(data, **options) if f.level == "error"]


#: The brackets of each scenario, the top one last (None: the published ones).
BRACKETS = {
    None: (10, 12, 22, 24, 32, 35, 37),
    "high_tax": (15, 25, 30, 35, 40, 45, 50),
    "low_tax": (5, 10, 15, 20, 25, 28),
    "tax_reform": (10, 12, 22, 24, 32, 35, 39),
}


class TestTheBracketToFill(unittest.TestCase):
    def test_what_is_accepted_runs_and_what_is_refused_would_not(self):
        rates = sorted({rate for brackets in BRACKETS.values() for rate in brackets})
        for scenario, brackets in BRACKETS.items():
            for rate in rates:
                with self.subTest(scenario=scenario, rate=rate):
                    accepted = rate in brackets[:-1]
                    self.assertEqual(_errors(_filling(rate, scenario)), [] if accepted else ["unknown_bracket"])
                    if accepted:
                        _run(_filling(rate, scenario))
                    else:
                        with self.assertRaises(ValueError):
                            _run(_filling(rate, scenario), checks="off")

    def test_the_brackets_of_the_filing_status(self):
        """``high_tax`` gives brackets for single and joint returns; a head of household's stay the published ones."""

        def parent(rate: float, born: int, **conversion) -> dict:
            data = _filling(rate, "high_tax")
            data["people"][0]["children"] = [{"name": "Kid", "birth_year": born, "cost_override_annual": 0}]
            data["people"][0]["roth_conversion"] |= conversion
            return data

        for rate, born, conversion, refused in (
            (22, 2015, {}, False),
            (25, 2015, {}, True),
            (22, 2002, {}, True),  # (grown up)
            (25, 2002, {}, False),
        ):
            data = parent(rate, born, **conversion)
            with self.subTest(rate=rate, born=born):
                self.assertEqual(_errors(data), ["unknown_bracket"] if refused else [])
                if refused:
                    with self.assertRaisesRegex(ValueError, "bracket for this return"):
                        _run(data, checks="off")
                else:
                    _run(data)
        (finding,) = [f for f in api.validate(parent(25, 2015)) if f.level == "error"]
        self.assertIn("(filing status: head of household)", finding.message)

    def test_a_couple(self):
        data = _filling(25, "high_tax")
        spouse = {"id": "sam", "name": "Sam", "age": 50, "retirement_age": 65}
        spouse |= {"spending": {"amount_annual": 0, "growth_pct": 0}, "accounts": [{"kind": "bank", "balance": 0}]}
        data["people"].append(spouse)
        data["relationships"] = {"marriages": [{"spouses": ["alex", "sam"]}]}
        self.assertEqual(_errors(data), [])
        _run(data)
        data["people"][0]["roth_conversion"]["fill_bracket_pct"] = 22
        self.assertEqual(_errors(data), ["unknown_bracket"])
        data["tax_elections"] = [{"election": "married_filing_separately", "person": "alex"}]
        self.assertEqual(_errors(data), ["unknown_bracket"])
        data["people"][0]["roth_conversion"]["fill_bracket_pct"] = 25  # (half the joint brackets)
        self.assertEqual(_errors(data), [])
        _run(data)

    def test_a_surviving_spouse(self):
        """With a child, the two years after the death have the joint brackets (IRC §2(a)), then those of a head of household."""

        def widowed(rate: float, died: int, child: bool = True, start: int = 2026) -> dict:
            data = _filling(rate, "joint_only")
            data["meta"] |= {"start_year": start, "end_year": start}
            data["relationships"] = {"widowed": [{"person": "alex", "year": died, "month": 3}]}
            if child:
                data["people"][0]["children"] = [{"name": "Kid", "birth_year": 2015, "cost_override_annual": 0}]
            return data

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        rows = "[[0, 50000, 11], [50001, .inf, 33]]"
        Path(folder.name, "joint_only.yaml").write_text(
            f"tax: {{federal: {{tax_brackets: {{married_filing_jointly: {rows}}}}}}}"
        )
        set_scenario_directory(folder.name)
        self.addCleanup(set_scenario_directory, None)
        for died, child, joint in ((2025, True, True), (2024, True, True), (2023, True, False), (2025, False, False)):
            for rate, accepted in ((11, joint), (12, not joint)):
                with self.subTest(died=died, child=child, rate=rate):
                    data = widowed(rate, died, child)
                    self.assertEqual(_errors(data), [] if accepted else ["unknown_bracket"])
                    if accepted:
                        _run(data)
                    else:
                        with self.assertRaisesRegex(ValueError, "bracket for this return"):
                            _run(data, checks="off")
        (finding,) = [f for f in api.validate(widowed(12, 2025)) if f.level == "error"]
        self.assertIn("(filing status: qualifying surviving spouse)", finding.message)

    def test_an_event_too(self):
        self.assertEqual(_errors(_filling(25, "high_tax", event=True)), [])
        self.assertEqual(_errors(_filling(22, "high_tax", event=True)), ["unknown_bracket"])

    def test_the_message_offers_the_scenarios_brackets_without_the_top_one(self):
        (finding,) = [f for f in validate_spec(_filling(22, "high_tax")) if f.level == "error"]
        self.assertIn("ones with a top are 15, 25, 30, 35, 40, 45 (filing status: single).", finding.message)
        (top,) = [f for f in validate_spec(_filling(37)) if f.level == "error"]
        self.assertIn("37% is the top bracket, which has no top to fill to", top.message)
        self.assertIn("10, 12, 22, 24, 32, 35", top.fix or "")

    def test_the_top_bracket_in_a_run_without_the_validator(self):
        with self.assertRaisesRegex(ValueError, "37% bracket is the top one"):
            _run(_filling(37), checks="off")

    def test_a_scenario_that_the_caller_names(self):
        """It replaces the spec's: for ``validate`` and for the validation before a run."""
        self.assertEqual(_errors(_filling(25), scenario="high_tax"), [])
        self.assertEqual(_errors(_filling(25, "high_tax"), scenario="tax_reform"), ["unknown_bracket"])
        _run(_filling(25), scenario="high_tax")
        with self.assertRaises(SpecValidationError):
            _run(_filling(22), scenario="high_tax")


class TestTheOtherChecks(unittest.TestCase):
    """A scenario of the user's own with other ages and limits."""

    SCENARIO = """
social_security: {min_early_retirement_age: 60}
healthcare: {medicare: {eligibility_age: 60}}
"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        Path(folder.name, "earlier.yaml").write_text(self.SCENARIO)
        Path(folder.name, "broken.yaml").write_text("tax: {federal: {standard_deduction: {single: nothing}}}")
        set_scenario_directory(folder.name)
        self.addCleanup(set_scenario_directory, None)

    def test_the_claim_age(self):
        data = minimal(age=58, retirement_age=61)
        data["people"][0]["public_pensions"] = [{"program": "social_security", "claim_age": 61}]
        self.assertEqual(_errors(data), ["ss_claim_too_early"])
        self.assertEqual(_errors(data, scenario="earlier"), [])

    def test_the_age_of_medicare(self):
        data = minimal(age=58, retirement_age=61)
        codes = {f.code for f in api.validate(data)}
        self.assertIn("no_health_coverage", codes)
        self.assertNotIn("no_health_coverage", {f.code for f in api.validate(data, scenario="earlier")})

    def test_the_configs_are_left_as_they_were(self):
        config = FinancialConfig()
        config.model  # noqa: B018 (loads it)
        for given in (None, config):
            data = _filling(25, "high_tax")
            self.assertEqual([f.code for f in validate_spec(data, config=given) if f.level == "error"], [])
        for left in (config, default_financial_config()):
            self.assertIsNone(left.scenario)
            self.assertEqual(left.tax.federal.tax_brackets.single[0][2], 10)

    def test_a_scenario_the_config_refuses_is_no_crash(self):
        self.assertEqual(_errors(minimal(), scenario="broken"), ["invalid_scenario"])


if __name__ == "__main__":
    unittest.main()
