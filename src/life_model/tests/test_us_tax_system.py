# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. tax system as a wrapper over today's return (Plan 37.2).

The key test runs every household golden and the four examples with a spy on the settlement's
``build_tax_return`` call: at that moment the members' ledgers hold exactly what the year's ``TaxesDue``
was computed from, so ``USTaxSystem.compute`` on the same unit must produce an equal ``TaxesDue`` and an
equal ``TaxReturn``. Computing again could disturb the state settlement reads next (the taxable share of
Social Security is re-recorded on every computation), so each household also runs a second time without
the spy, and the two runs' returns, frames and ledgers must be identical.
"""

import enum
import unittest
import warnings
from dataclasses import fields, is_dataclass
from pathlib import Path
from unittest import mock

from ..countries import get_country
from ..countries.us.calendar import US_TAX_CALENDAR
from ..countries.us.tax_system import US_TAX_SYSTEM, USTaxSystem
from ..people import tax_unit as tax_unit_module
from ..people.family import Family
from ..people.tax_unit import TaxUnit
from ..spec import build_model, load
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import FilingUnit, TaxInputs, TaxResult, TaxSystem

TESTS = Path(__file__).parent
GOLDENS = TESTS / "goldens" / "households"
EXAMPLES = TESTS.parent / "spec" / "examples"
EXAMPLE_NAMES = ("single_renter", "married_homeowners", "retiree_couple", "self_employed")


def snapshot(value):
    """A comparable copy of ``value``: plain objects and dataclasses as ``(type, fields)``, recursively."""
    if value is None or isinstance(value, (bool, int, float, str, enum.Enum)):
        return value
    if isinstance(value, dict):
        return {key: snapshot(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [snapshot(item) for item in value]
    if is_dataclass(value):
        return (type(value).__name__, {f.name: snapshot(getattr(value, f.name)) for f in fields(value)})
    return (type(value).__name__, {key: snapshot(item) for key, item in vars(value).items()})


def households() -> list[tuple[str, Path]]:
    goldens = sorted(path for path in GOLDENS.iterdir() if (path / "spec.yaml").is_file())
    return [(path.name, path / "spec.yaml") for path in goldens] + [
        (name, EXAMPLES / f"{name}.yaml") for name in EXAMPLE_NAMES
    ]


def run(spec_path: Path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_model(load(spec_path), seed=1).run()


def families(model) -> list[Family]:
    return [agent for agent in model.agents if isinstance(agent, Family)]


class TestUSTaxSystem(unittest.TestCase):
    def test_is_the_us_packs_tax_system(self):
        system = get_country("US").tax_system
        self.assertIs(system, US_TAX_SYSTEM)
        self.assertIsInstance(system, USTaxSystem)
        self.assertIsInstance(system, TaxSystem)
        self.assertEqual((system.country, system.currency), ("US", "USD"))
        self.assertIs(system.calendar, US_TAX_CALENDAR)

    def test_later_tasks_are_explicit(self):
        unit = FilingUnit("US", 2030, (object(),), "single")
        for call, task in (
            (lambda: US_TAX_SYSTEM.connections(object(), 2030), "37.3"),
            (lambda: US_TAX_SYSTEM.filing_units([], 2030, None), "37.3"),
            (lambda: US_TAX_SYSTEM.payroll(None, None), "37.4"),
            (lambda: US_TAX_SYSTEM.withholding(None, None), "37.4"),
            (lambda: US_TAX_SYSTEM.instalments(unit, 2030, None), "37.4"),
            (lambda: US_TAX_SYSTEM.treatment("ira", object(), 2030), "Plan 38"),
        ):
            with self.subTest(task=task), self.assertRaisesRegex(NotImplementedError, task):
                call()
        self.assertEqual(US_TAX_SYSTEM.benefits(unit, 2030), [])


class TestComputeMatchesSettlement(unittest.TestCase):
    """Every settled return of every household golden and example, recomputed through ``USTaxSystem``."""

    def test_compute_equals_the_settled_return(self):
        real = tax_unit_module.build_tax_return
        compared = 0
        for name, spec_path in households():
            with self.subTest(household=name):
                mismatches: list[str] = []
                seen: list[tuple[int, int]] = []

                def spy(unit, taxes, payments, mismatches=mismatches, seen=seen):
                    reference = real(unit, taxes, payments)
                    filing = US_TAX_SYSTEM.filing_unit(unit)
                    where = f"{reference.year} unit {reference.unit_id}"
                    figures = US_TAX_SYSTEM.us_return(filing, filing.year, TaxInputs())
                    if snapshot(figures.taxes) != snapshot(taxes):
                        mismatches.append(f"{where}: TaxesDue differs")
                    if figures.payments != payments:
                        mismatches.append(f"{where}: payments differ")
                    if figures.tax_return != reference:
                        mismatches.append(f"{where}: TaxReturn differs")
                    result = US_TAX_SYSTEM.compute(filing, filing.year, TaxInputs())
                    if result.detail != reference or result.total != taxes.total:
                        mismatches.append(f"{where}: compute's TaxResult differs")
                    seen.append((reference.year, reference.unit_id))
                    return reference

                with mock.patch.object(tax_unit_module, "build_tax_return", side_effect=spy):
                    spied = run(spec_path)
                plain = run(spec_path)
                self.assertEqual(mismatches, [])
                self.assertTrue(seen, "no return was settled")
                self.assertEqual(sorted(seen), sorted(plain.tax_returns))
                # Computing through the wrapper left the run unchanged.
                self.assertEqual(dict(spied.tax_returns), dict(plain.tax_returns))
                self.assertTrue(spied.model_frame.equals(plain.model_frame))
                self.assertTrue(spied.agent_frame.equals(plain.agent_frame))
                self.assertTrue(spied.ledger.equals(plain.ledger))
                compared += len(seen)
        # Every golden settles at least one return, the examples one per year lived.
        self.assertGreater(compared, len(households()))


class TestComputeFields(unittest.TestCase):
    """The neutral fields and the hypothetical additions, mid-year in the retiree couple example."""

    @classmethod
    def setUpClass(cls):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls.model = build_model(load(EXAMPLES / "retiree_couple.yaml"), seed=1)
            for _ in range(12 * 3 + 6):  # June of the fourth year
                cls.model.step()

    def units(self) -> list[TaxUnit]:
        return [unit for family in families(self.model) for unit in TaxUnit.build_units(family)]

    def test_hypothetical_additions_map_onto_get_income_taxes_due(self):
        year = self.model.year
        cases = (
            {},
            {"additional_income": 25_000.0},
            {"additional_preferential": 12_000.0},
            {"additional_short_term": 3_000.0},
            {"additional_income": 8_000.0, "additional_preferential": 4_000.0, "additional_short_term": 1_500.0},
        )
        types = {
            "additional_income": IncomeType.PRETAX_DISTRIBUTION,
            "additional_preferential": IncomeType.LONG_TERM_CAPITAL_GAIN,
            "additional_short_term": IncomeType.SHORT_TERM_CAPITAL_GAIN,
        }
        for unit in self.units():
            filing = US_TAX_SYSTEM.filing_unit(unit)
            self.assertEqual(filing.members, tuple(unit.members))
            self.assertEqual(filing.kind, unit.filing_status.name.lower())
            for kwargs in cases:
                with self.subTest(unit=unit.members[0].name, **kwargs):
                    expected = unit.get_income_taxes_due(**kwargs)
                    hypothetical = tuple(
                        (unit.members[-1], IncomeEntry(types[key], amount)) for key, amount in kwargs.items()
                    )
                    figures = US_TAX_SYSTEM.us_return(filing, year, TaxInputs(hypothetical=hypothetical))
                    self.assertEqual(snapshot(figures.taxes), snapshot(expected))
                    result = US_TAX_SYSTEM.compute(filing, year, TaxInputs(hypothetical=hypothetical))
                    self.assertEqual(result.total, expected.total)
                    if kwargs:
                        self.assertIsNone(result.detail)
            # Leave the ledgers as settlement expects them (no prospective income).
            unit.get_income_taxes_due()

    def test_split_hypothetical_entries_sum(self):
        unit = self.units()[0]
        filing = US_TAX_SYSTEM.filing_unit(unit)
        head = unit.members[0]
        split = TaxInputs(
            hypothetical=(
                (head, IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 6_000.0)),
                (head, IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 4_000.0)),
            )
        )
        self.assertEqual(
            US_TAX_SYSTEM.compute(filing, self.model.year, split).total,
            unit.get_income_taxes_due(10_000.0).total,
        )
        unit.get_income_taxes_due()

    def test_result_fields(self):
        for unit in self.units():
            filing = US_TAX_SYSTEM.filing_unit(unit)
            figures = US_TAX_SYSTEM.us_return(filing, self.model.year, TaxInputs())
            taxes, payments = figures.taxes, figures.payments
            result = US_TAX_SYSTEM.result(filing, figures)
            self.assertIsInstance(result, TaxResult)
            self.assertEqual((result.system, result.year, result.currency), ("US", self.model.year, "USD"))
            self.assertEqual(result.total, taxes.total)
            self.assertEqual(result.income_tax_regional, taxes.state)
            self.assertEqual(result.credits_nonrefundable_used, taxes.nonrefundable_credits)
            self.assertEqual(result.credits_refundable, taxes.refundable_credits)
            self.assertEqual(result.foreign_tax_credit, 0.0)
            self.assertAlmostEqual(
                result.income_tax_national
                + result.income_tax_regional
                + result.payroll_employee
                + result.other_taxes
                - result.credits_nonrefundable_used
                - result.credits_refundable,
                result.total,
                places=6,
            )
            withheld = (
                payments["federal_income_tax_withheld"]
                + payments["social_security_withheld"]
                + payments["medicare_withheld"]
                + payments["state_withheld"]
            )
            self.assertEqual(result.withheld, withheld)
            self.assertEqual(result.instalments_paid, payments["estimated_tax_payments"])
            self.assertAlmostEqual(
                result.balance_due,
                result.total + taxes.estimated_tax_penalty - result.withheld - result.instalments_paid,
                places=6,
            )
            self.assertEqual(set(result.by_member), {m.unique_id for m in unit.members})
            self.assertAlmostEqual(sum(result.by_member.values()), result.total, places=6)
            self.assertEqual(result.marginal_rate, figures.tax_return.marginal_rate)
            self.assertEqual(result.detail, figures.tax_return)
            self.assertEqual(result.foreign_tax_paid_out, {})

    def test_rejections(self):
        unit = self.units()[0]
        filing = US_TAX_SYSTEM.filing_unit(unit)
        year = self.model.year
        stranger = object()
        with self.assertRaises(ValueError):
            US_TAX_SYSTEM.compute(filing, year - 1, TaxInputs())
        with self.assertRaises(ValueError):
            US_TAX_SYSTEM.compute(FilingUnit("CA", year, filing.members, "individual", unit), year, TaxInputs())
        with self.assertRaises(TypeError):
            US_TAX_SYSTEM.compute(FilingUnit("US", year, filing.members, "single"), year, TaxInputs())
        with self.assertRaises(ValueError):
            US_TAX_SYSTEM.compute(
                filing, year, TaxInputs(hypothetical=((stranger, IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 1.0)),))
            )
        with self.assertRaisesRegex(NotImplementedError, "wages"):
            US_TAX_SYSTEM.compute(
                filing, year, TaxInputs(hypothetical=((unit.members[0], IncomeEntry(IncomeType.WAGES, 1.0)),))
            )
        with self.assertRaisesRegex(NotImplementedError, "Plan 40"):
            US_TAX_SYSTEM.compute(filing, year, TaxInputs(foreign_tax={("CA", "pension"): 10.0}))
        with self.assertRaisesRegex(NotImplementedError, "37.3"):
            US_TAX_SYSTEM.compute(filing, year, TaxInputs(elections={"joint": True}))


if __name__ == "__main__":
    unittest.main()
