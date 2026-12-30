# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The packaged config data: the neutral base's file and the U.S. pack's.

``config/data/base_defaults.yaml`` holds the neutral sections and validates as the base model on its own; the U.S.
pack's ``countries/us/data/financial_defaults.yaml`` holds the rest of the U.S. tree; the two share no leaf. The
merged U.S. tree is compared leaf by leaf with ``fixtures/us_config_leaves.txt``, the snapshot of every leaf (one
``path = value`` line each, the value in its JSON spelling, so ``2`` and ``2.0`` differ). A change to the packaged data changes the snapshot in the
same commit, so every changed value is reviewed; regenerate it with
``python -c "from life_model.tests.test_config_data import write_snapshot; write_snapshot()"``.
"""

import json
import unittest
from importlib.resources import files
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

from ..config.financial_config import FinancialConfig
from ..config.models import (
    BaseDebtConfig,
    BaseFinancialConfigModel,
    BaseHealthcareConfig,
    BaseInsuranceConfig,
    BasePensionConfig,
    base_defaults_data,
)
from ..countries.us.config import DebtConfig, HealthcareConfig, InsuranceConfig, PensionConfig, USConfigModel

SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "us_config_leaves.txt"


def tree_leaves(data: Any, path: str = "") -> dict[str, str]:
    """Every leaf of a config tree, by path, as its JSON spelling (a list is one leaf; a non-string key is
    written ``[key]``)."""
    if not isinstance(data, dict):
        return {path: json.dumps(data, sort_keys=True)}
    leaves: dict[str, str] = {}
    for key, value in data.items():
        step = f".{key}" if isinstance(key, str) else f"[{key!r}]"
        leaves.update(tree_leaves(value, (path + step).lstrip(".")))
    return leaves


def us_data_files() -> dict[str, Any]:
    """The U.S. pack's data files, by name, loaded."""
    directory = files("life_model.countries.us") / "data"
    return {
        entry.name: yaml.safe_load(entry.read_text(encoding="utf-8"))
        for entry in sorted(directory.iterdir(), key=lambda e: e.name)
        if entry.name.endswith(".yaml")
    }


def snapshot_text(data: Any) -> str:
    """A config tree's leaves as the snapshot spells them: one ``path = value`` line each, in the tree's order."""
    return "".join(f"{path} = {value}\n" for path, value in tree_leaves(data).items())


def read_snapshot() -> dict[str, str]:
    """The snapshot's leaves, by path."""
    lines = SNAPSHOT.read_text(encoding="utf-8").splitlines()
    return dict(line.split(" = ", 1) for line in lines)


def write_snapshot() -> None:
    """Write the merged U.S. tree's leaves to the snapshot."""
    SNAPSHOT.write_text(snapshot_text(USConfigModel.packaged_data()), encoding="utf-8")


class TestPackagedData(unittest.TestCase):
    def test_every_leaf_of_the_us_tree_matches_the_snapshot(self):
        snapshot = read_snapshot()
        leaves = tree_leaves(USConfigModel.packaged_data())
        self.assertEqual(sorted(set(snapshot) - set(leaves)), [], "leaves missing from the packaged data")
        self.assertEqual(sorted(set(leaves) - set(snapshot)), [], "leaves not in the snapshot")
        changed = {path: (snapshot[path], value) for path, value in leaves.items() if snapshot[path] != value}
        self.assertEqual(changed, {}, "changed leaves (snapshot, packaged); see the module docstring")

    def test_the_base_and_the_us_files_share_no_leaf(self):
        base = set(tree_leaves(base_defaults_data()))
        for name, data in us_data_files().items():
            with self.subTest(file=name):
                self.assertEqual(base & set(tree_leaves(data)), set())

    def test_the_base_file_is_the_base_model(self):
        base = BaseFinancialConfigModel(**base_defaults_data())
        self.assertEqual(set(base_defaults_data()), set(BaseFinancialConfigModel.model_fields))
        self.assertEqual(base.economy, FinancialConfig().model.economy)
        self.assertEqual(base.insurance.annuity, FinancialConfig().model.insurance.annuity)

    def test_the_packaged_tree_is_what_a_model_reads(self):
        self.assertEqual(FinancialConfig().model, USConfigModel(**USConfigModel.packaged_data()))
        self.assertEqual(USConfigModel.load_defaults(), FinancialConfig().model)

    def test_a_packaged_file_is_parsed_once(self):
        USConfigModel.packaged_data()
        with mock.patch("life_model.config.models.yaml.safe_load", side_effect=AssertionError("parsed again")):
            USConfigModel.packaged_data()
            base_defaults_data()

    def test_changing_the_data_does_not_change_the_next_read(self):
        for read in (USConfigModel.packaged_data, base_defaults_data):
            with self.subTest(read=read.__qualname__):
                before = snapshot_text(read())
                data = read()
                data["economy"].clear()
                data["accounts"]["bank"] = None
                self.assertEqual(snapshot_text(read()), before)


class TestBaseSections(unittest.TestCase):
    def test_the_base_holds_the_neutral_insurance_debt_and_healthcare_keys(self):
        self.assertEqual(set(BaseInsuranceConfig.model_fields), {"life", "annuity", "general", "pension"})
        self.assertEqual(set(BasePensionConfig.model_fields), {"lump_sum_interest_rate"})
        self.assertEqual(set(BaseDebtConfig.model_fields), {"credit_card", "unpaid_balance_interest_rate"})
        self.assertEqual(set(BaseHealthcareConfig.model_fields), {"medical_inflation_premium"})
        self.assertIs(BaseFinancialConfigModel.model_fields["insurance"].annotation, BaseInsuranceConfig)
        self.assertIs(BaseFinancialConfigModel.model_fields["debt"].annotation, BaseDebtConfig)
        self.assertIs(BaseFinancialConfigModel.model_fields["healthcare"].annotation, BaseHealthcareConfig)

    def test_the_us_sections_extend_them_and_answer_every_old_path(self):
        for us, base in (
            (InsuranceConfig, BaseInsuranceConfig),
            (PensionConfig, BasePensionConfig),
            (DebtConfig, BaseDebtConfig),
            (HealthcareConfig, BaseHealthcareConfig),
        ):
            with self.subTest(us=us.__name__):
                self.assertTrue(issubclass(us, base))
        for section, us in (("insurance", InsuranceConfig), ("debt", DebtConfig), ("healthcare", HealthcareConfig)):
            with self.subTest(section=section):
                self.assertIs(USConfigModel.model_fields[section].annotation, us)
        self.assertIs(InsuranceConfig.model_fields["pension"].annotation, PensionConfig)
        config = FinancialConfig()
        self.assertEqual(config.debt.student_loan.interest_deduction_limit, 2500)
        self.assertEqual(config.insurance.pension.lump_sum_interest_rate, 5.0)
        self.assertEqual(config.insurance.pension.simplified_method_single[0], [55, 360])
        self.assertEqual(config.healthcare.medical_inflation_premium, 2.0)
        self.assertEqual(config.equity_comp.default_vesting_years, 4)

    def test_the_base_has_no_us_only_key(self):
        base = BaseFinancialConfigModel(**base_defaults_data())
        self.assertFalse(hasattr(base.debt, "student_loan"))
        self.assertFalse(hasattr(base.insurance.pension, "simplified_method_single"))
        self.assertFalse(hasattr(base.healthcare, "medicare"))


if __name__ == "__main__":
    unittest.main()
