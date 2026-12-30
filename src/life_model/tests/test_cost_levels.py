# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Cost levels come from the residence country: child bands, long-term care and end-of-life costs.

**Worksheet (ZZ).** The stub countries publish the packaged U.S. numbers in their own currency. A ZZ resident's child
born in 2023 is 3 in 2026, in the childcare band: 12,000 ZZD a year, a twelfth a month. With no inflation the child
costs **12,000 ZZD** in 2026 and, at age 6 in 2029, **8,000 ZZD** (each year's ``stat_dependent_costs``).

**A country without cost levels.** A child, long-term care or a death with healthcare costs in a country that
publishes no cost levels is the validator error ``missing_cost_levels`` naming the country and the missing part, and
the engine raises :class:`~life_model.config.models.MissingCostLevelsError`. Canada's cost levels are the ``cost_levels``
feature: its validator reports ``country_data_incomplete`` and its config raises ``CountryFeatureMissing``.
"""

import dataclasses
import unittest
import warnings

from ..config.financial_config import FinancialConfig
from ..config.models import ChildCostLevels, CostLevels, LongTermCareConfig, MissingCostLevelsError
from ..countries import CountryRuleMissing, register_country, unregister_country
from ..countries.us.config import MedicaidLTCConfig, USLongTermCareConfig
from ..dependents.child import Child
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import schema as s
from ..spec.validate import validate_spec
from .stub_countries import register_stub_countries
from .stub_countries._common import STUB_COST_LEVELS
from .stub_countries.zy import zy_country
from .test_equal_footing import household


def _flat_config() -> FinancialConfig:
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"mode": "fixed", "inflation": 0.0}})
    return config


class TestUSCostLevels(unittest.TestCase):
    def test_the_us_cost_levels_are_its_sections(self):
        tree = FinancialConfig().model
        levels = tree.cost_levels()
        self.assertIsInstance(levels, CostLevels)
        for name in ChildCostLevels.model_fields:
            self.assertEqual(getattr(levels.children, name), getattr(tree.dependents, name), name)
        self.assertIs(levels.long_term_care, tree.healthcare.long_term_care)
        self.assertEqual(levels.end_of_life.funeral_cost, tree.healthcare.funeral_cost)
        self.assertEqual(
            levels.end_of_life.final_year_medical_multiplier, tree.healthcare.final_year_medical_multiplier
        )

    def test_a_us_resident_reads_the_us_levels(self):
        model = LifeModel(start_year=2026, end_year=2026)
        ann = Person(Family(model), "Ann", 40, 65, Spending(model, base_annual=0))
        self.assertEqual(model.cost_levels(ann), model.config.model.cost_levels())
        self.assertIs(model.cost_level(ann, "long_term_care"), model.config.model.healthcare.long_term_care)

    def test_the_stub_levels_are_the_us_numbers(self):
        self.assertEqual(STUB_COST_LEVELS.model_dump(), FinancialConfig().model.cost_levels().model_dump())

    def test_medicaid_limits_are_the_us_trees_not_a_cost_level(self):
        """Every country's long-term-care levels are the neutral model; only the U.S. section adds Medicaid's limits
        (at the same path as before)."""
        tree = FinancialConfig().model
        self.assertNotIn("medicaid", LongTermCareConfig.model_fields)
        self.assertIsInstance(tree.healthcare.long_term_care, USLongTermCareConfig)
        self.assertIsInstance(tree.healthcare.long_term_care.medicaid, MedicaidLTCConfig)
        self.assertNotIn("medicaid", tree.cost_levels().model_dump()["long_term_care"])
        self.assertNotIn("medicaid", STUB_COST_LEVELS.long_term_care.model_dump())


class TestResidenceCountryLevels(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _zz_child(self) -> tuple[LifeModel, Child]:
        model = LifeModel(start_year=2026, end_year=2029, seed=1, config=_flat_config(), default_country="ZZ")
        ann = Person(Family(model), "Ann", 35, 65, Spending(model, base_annual=0))
        from ..account.bank import BankAccount

        BankAccount(ann, company="ZZ Bank", balance=200_000, interest_pct=0.0)
        return model, Child(ann, "Kim", 2023)

    def test_a_zz_child_costs_the_zz_bands_in_zzd(self):
        model, kim = self._zz_child()
        self.assertEqual(model.reporting_currency, "ZZD")
        self.assertIs(kim.bands, STUB_COST_LEVELS.children)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.step_year()
            self.assertAlmostEqual(kim.stat_dependent_costs, 12_000.0, places=6)
            for _ in range(3):
                model.step_year()
        self.assertAlmostEqual(kim.stat_dependent_costs, 8_000.0, places=6)  # 2029's, at age 6


def _register_zy_without_levels(case: unittest.TestCase) -> None:
    """ZY, with its fragment, but publishing no cost levels (no config model)."""
    from ..spec import fragments
    from .stub_countries.accounts import stub_fragment

    register_country(dataclasses.replace(zy_country(), config_model=None), test_only=True)
    case.addCleanup(unregister_country, "ZY")
    fragments.register_fragment(stub_fragment("ZY"), test_only=True)
    case.addCleanup(fragments.unregister_fragment, "ZY")


class TestACountryWithoutCostLevels(unittest.TestCase):
    def setUp(self):
        from .stub_countries.zz import register_zz

        register_zz(self, fragment=True)
        _register_zy_without_levels(self)

    def _codes(self, data: dict) -> list[tuple[str, str, str]]:
        findings = validate_spec(s.HouseholdSpec.model_validate(data))
        return [(f.code, f.path, f.message) for f in findings if f.code == "missing_cost_levels"]

    def test_a_child_needs_the_child_bands(self):
        found = self._codes(household("ZY"))
        self.assertEqual([(code, path) for code, path, _ in found], [("missing_cost_levels", "people[0].children")])
        self.assertIn("ZY) publishes no child cost bands", found[0][2])
        self.assertEqual(self._codes(household("ZZ")), [])

    def test_long_term_care_and_a_death_need_their_parts(self):
        data = household("ZY")
        del data["people"][0]["children"]
        data["people"][1].update(mortality="fixed_age", death_age=40, healthcare={"long_term_care": True})
        found = [(path, message.split(", and")[0]) for _, path, message in self._codes(data)]
        self.assertEqual(
            found,
            [
                ("people[1].healthcare.long_term_care", "Whyland (ZY) publishes no long-term care costs"),
                ("people[1].healthcare", "Whyland (ZY) publishes no end-of-life costs"),
            ],
        )

    def test_a_move_into_the_country_needs_them_too(self):
        data = household("ZZ")
        data["events"][1:3] = [{"action": "move", "person": "alex", "at": {"year": 2031}, "country": "ZY"}]
        paths = [path for _, path, _ in self._codes(data)]
        self.assertEqual(paths, ["people[0].children"])

    def test_the_engine_names_the_country_and_part(self):
        model = LifeModel(start_year=2026, end_year=2026, default_country="ZY")
        ann = Person(Family(model), "Ann", 35, 65, Spending(model, base_annual=0))
        self.assertEqual(model.cost_levels(ann), CostLevels())
        with self.assertRaisesRegex(MissingCostLevelsError, "ZY publishes no child cost bands") as raised:
            model.cost_level(ann, "children")
        self.assertEqual((raised.exception.country, raised.exception.part), ("ZY", "children"))


class TestTheChildCostWarning(unittest.TestCase):
    """The default child-cost warning names the bands in the residence country's currency, at start-year prices,
    without assuming dollars."""

    def setUp(self):
        from .stub_countries.zz import register_zz

        register_zz(self, fragment=True)

    def test_a_zz_child_is_warned_in_zzd_at_start_year_prices(self):
        data = household("ZZ")
        del data["people"][0]["children"][0]["cost_override_annual"]
        findings = validate_spec(s.HouseholdSpec.model_validate(data), include_assumptions=True)
        (child,) = [f for f in findings if f.code == "default_child_costs"]
        self.assertEqual(child.path, "people[0].children[0]")
        self.assertIn("at start-year prices", child.message)
        self.assertNotIn("dollars", child.message)
        self.assertIn("childcare Z$12,000/yr (ages 0-5, 2026-2027)", child.message)


class TestCanada(unittest.TestCase):
    """Canada has the ages of a child's bands and no costs, and neither of the other parts."""

    def test_canada_has_the_childrens_ages_only(self):
        from ..countries.ca.config import CAConfigModel
        from ..countries.ca.features import CountryFeatureMissing, feature

        self.assertEqual(feature("cost_levels").status, "partial")
        levels = CAConfigModel.load_defaults().cost_levels()
        bands = levels.children
        self.assertEqual((bands.adult_age, bands.college_start_age, bands.college_years), (18, 18, 4))
        self.assertIsNone(levels.long_term_care)
        self.assertIsNone(levels.end_of_life)
        with self.assertRaises(CountryFeatureMissing) as raised:
            CAConfigModel().cost_levels()
        self.assertEqual(raised.exception.feature, "cost_levels")
        self.assertIsInstance(raised.exception, CountryRuleMissing)

    @staticmethod
    def _spec(**child) -> s.HouseholdSpec:
        data = household()
        for person in data["people"]:
            person["residency"] = [{"country": "CA", "province": "ON"}]
            for one in person.get("children", ()):
                one.update(child)
        data["events"] = []
        return s.HouseholdSpec.model_validate(data)

    def test_a_child_with_costs_is_accepted_and_one_without_refused(self):
        given = [f.code for f in validate_spec(self._spec(cost_override_annual=9000, college_cost_annual=0))]
        for code in ("child_cost_not_given", "missing_cost_levels", "country_data_partial", "default_child_costs"):
            self.assertNotIn(code, given)
        found = [f for f in validate_spec(self._spec(cost_override_annual=None)) if f.code == "child_cost_not_given"]
        self.assertTrue(found)
        self.assertEqual({f.severity if hasattr(f, "severity") else f.level for f in found}, {"error"})

    def test_long_term_care_is_still_refused(self):
        data = self._spec(cost_override_annual=0, college_cost_annual=0).model_dump(mode="json", exclude_none=True)
        data["people"][0]["healthcare"] = {"long_term_care": True}
        found = validate_spec(s.HouseholdSpec.model_validate(data))
        (missing,) = [f for f in found if f.code == "missing_cost_levels" and "long-term care" in f.message]
        self.assertEqual(missing.path, "people[0].healthcare.long_term_care")
        self.assertIn("country_data_incomplete", [f.code for f in found])
        self.assertIn("country_data_partial", [f.code for f in found])


if __name__ == "__main__":
    unittest.main()
