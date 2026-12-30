# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The payment unit, the U.S. filing units and the tax coordinator.

The golden-wide test runs every household golden and the four examples once, with spies:

* each month, the family's payment units and the U.S. filing units of all its members are the same sets of
  people;
* at each settlement's ``build_tax_return`` (the moment the ledgers hold exactly what the year was computed
  from, as in ``test_us_tax_system``), the coordinator's one U.S. filing unit is the return being settled, its
  ``tax_with()`` is the settled ``TaxesDue.total``, and computing through the coordinator gives an equal
  ``TaxesDue`` and ``TaxReturn``.
"""

import unittest
import warnings
from collections import Counter
from unittest import mock

from ..countries import Country, register_country, unregister_country
from ..countries.treaties import Treaty, register_treaty, unregister_treaty
from ..countries.us import filing_unit as filing_unit_module
from ..countries.us.filing_unit import USFilingUnit, us_filing_units
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..countries.us.tax_unit import TaxUnit
from ..currency import Currency
from ..jurisdiction import Citizenship, Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..spec import build_model, load
from ..tax.income import IncomeEntry, IncomeType
from ..tax_coordinator import TaxCoordinator
from ..tax_system import (
    CITIZEN_ABROAD,
    NONRESIDENT,
    RESIDENT,
    FilingUnit,
    Segment,
    TaxCalendar,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
    YearEndSettlement,
)
from .stub_residence import register_stubland
from .test_us_tax_system import EXAMPLES, households, run, snapshot

ZZ_N = Jurisdiction("ZZ", "N")


def _person(model: LifeModel, name: str = "Alex", **kwargs) -> Person:
    return Person(Family(model), name, age=40, retirement_age=65, spending=Spending(model, 0), **kwargs)


class TestPaymentUnitIsTaxUnit(unittest.TestCase):
    def test_same_class_and_old_names(self):
        self.assertIs(TaxUnit, PaymentUnit)
        self.assertEqual(PaymentUnit.build_units, PaymentUnit.build)

    def test_us_connections(self):
        register_stubland(self)
        model = LifeModel(start_year=2030, end_year=2031)
        full_year = [Segment(RESIDENT, 1, 12)]
        abroad = [Segment(CITIZEN_ABROAD, 1, 12)]
        cases = {
            "citizen in the U.S.": (_person(model), full_year),
            # A U.S. person's months abroad are CITIZEN_ABROAD: taxed on worldwide income, after the residence country.
            "citizen abroad": (_person(model, jurisdiction=ZZ_N, citizenships=["US"]), abroad),
            "permanent resident abroad": (
                _person(model, jurisdiction=ZZ_N, citizenships=["ZZ", Citizenship("US", kind="permanent_resident")]),
                abroad,
            ),
            "non-citizen who leaves in July": (
                _person(model, state="CA", citizenships=["ZZ"], residency=[("2030-07", ZZ_N)]),
                [Segment(RESIDENT, 1, 6), Segment(NONRESIDENT, 7, 12)],
            ),
            "naturalized in June while abroad": (
                _person(model, jurisdiction=ZZ_N, citizenships=["ZZ", Citizenship("US", start="2030-06")]),
                [Segment(NONRESIDENT, 1, 5), Segment(CITIZEN_ABROAD, 6, 12)],
            ),
            "non-citizen abroad": (_person(model, jurisdiction=ZZ_N), [Segment(NONRESIDENT, 1, 12)]),
        }
        for name, (person, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(US_TAX_SYSTEM.connections(person, 2030), expected)

    def test_build_groups_by_marriage_and_statuses_come_from_the_us(self):
        model = LifeModel(start_year=2030, end_year=2031)
        family = Family(model)
        a = Person(family, "A", age=40, retirement_age=65, spending=Spending(model, 0))
        b = Person(family, "B", age=40, retirement_age=65, spending=Spending(model, 0))
        c = Person(family, "C", age=70, retirement_age=65, spending=Spending(model, 0))
        a.get_married(b)
        units = PaymentUnit.build(family)
        self.assertEqual([[m.name for m in u.members] for u in units], [["A", "B"], ["C"]])
        self.assertEqual([u.household for u in units], [family, family])
        filing = us_filing_units(family.members, model.year, family)
        self.assertEqual([[m.name for m in f.members] for f in filing], [["A", "B"], ["C"]])
        self.assertEqual([f.kind for f in filing], ["married_filing_jointly", "single"])
        self.assertIsInstance(filing[0].state, USFilingUnit)
        self.assertIs(filing[0].state.record, filing[0])
        # A unit built directly files as its head does, with no head-of-household search.
        direct = TaxUnit([c])
        self.assertIsNone(direct.household)
        self.assertEqual(direct.coordinator.filing_unit("US").members, (c,))


class TestGoldens(unittest.TestCase):
    """Payment units and U.S. filing units coincide, and the coordinator computes the settled return."""

    def test_every_golden(self):
        real_build_return = filing_unit_module.build_tax_return
        real_settle = TaxCoordinator.settle
        real_step = Family.step
        compared = 0
        for name, spec_path in households():
            with self.subTest(household=name):
                problems: list[str] = []
                settled: list[int] = []
                current: list[TaxCoordinator] = []

                def step(family, problems=problems):
                    model = family.model
                    payment = sorted(sorted(m.unique_id for m in u.members) for u in PaymentUnit.build(family))
                    filing = sorted(
                        sorted(m.unique_id for m in f.members)
                        for f in us_filing_units(family.members, model.year, family)
                    )
                    if payment != filing:
                        problems.append(f"{model.year}-{model.month}: payment units {payment} != filing {filing}")
                    return real_step(family)

                def settle(coordinator, *, paid_as_you_go, current=current):
                    current.append(coordinator)
                    try:
                        return real_settle(coordinator, paid_as_you_go=paid_as_you_go)
                    finally:
                        current.pop()

                def spy(unit, taxes, payments, problems=problems, settled=settled, current=current):
                    reference = real_build_return(unit, taxes, payments)
                    coordinator = current[-1]
                    where = f"{reference.year} unit {reference.unit_id}"
                    systems = [system.country for system in coordinator.systems()]
                    filing = coordinator.filing_unit("US")
                    if systems != ["US"] or filing.state is not unit:
                        problems.append(
                            f"{where}: systems {systems}, filing unit is the return: {filing.state is unit}"
                        )
                    if {m.unique_id for m in coordinator.unit.members} != {m.unique_id for m in filing.members}:
                        problems.append(f"{where}: payment and filing members differ")
                    if coordinator.tax_with() != taxes.total:
                        problems.append(f"{where}: tax_with() != TaxesDue.total")
                    figures = US_TAX_SYSTEM.us_return(filing, filing.year, TaxInputs())
                    if snapshot(figures.taxes) != snapshot(taxes):
                        problems.append(f"{where}: TaxesDue differs")
                    (result,) = coordinator.results()
                    if result.detail != reference or result.total != taxes.total:
                        problems.append(f"{where}: the coordinator's TaxResult differs")
                    settled.append(reference.unit_id)
                    return reference

                with (
                    mock.patch.object(Family, "step", step),
                    mock.patch.object(TaxCoordinator, "settle", settle),
                    mock.patch.object(filing_unit_module, "build_tax_return", side_effect=spy),
                ):
                    run(spec_path)
                self.assertEqual(problems, [])
                self.assertTrue(settled, "no return was settled")
                compared += len(settled)
        self.assertGreater(compared, len(households()))


class TestComputeCount(unittest.TestCase):
    """The coordinator computes the U.S. return no more often than ``TaxUnit`` did."""

    #: U.S. tax computations per year in the retiree couple example as ``TaxUnit`` made them (counted on
    #: ``b10cbd7``: calls to ``TaxUnit.get_income_taxes_due``, all of them in December).
    BEFORE = {year: 7 for year in range(2026, 2044)} | {2044: 12}

    def test_retiree_couple(self):
        counts: Counter = Counter()
        months: set[int] = set()
        real = USFilingUnit.get_income_taxes_due

        def counted(unit, *args, **kwargs):
            model = unit.members[0].model
            counts[model.year] += 1
            months.add(model.month)
            return real(unit, *args, **kwargs)

        with mock.patch.object(USFilingUnit, "get_income_taxes_due", counted):
            run(EXAMPLES / "retiree_couple.yaml")
        # The last survivor's return is figured once, at the death.
        self.assertEqual((counts.pop(2045), months), (1, {12, 1}))
        self.assertEqual(set(counts), set(self.BEFORE))
        for year, before in self.BEFORE.items():
            with self.subTest(year=year):
                self.assertLessEqual(counts[year], before)


class StubSystem(TaxSystemDefaults):
    """A tax system whose connections are given per person name, with a flat 10% preview."""

    calendar = TaxCalendar()

    def __init__(self, country: str, currency: str, segments: dict, calendar: TaxCalendar | None = None):
        self.country = country
        self.currency = currency
        self.segments = segments
        if calendar is not None:
            self.calendar = calendar

    def connections(self, person, year):
        return list(self.segments.get(person.name, ()))

    def filing_units(self, people, year, household):
        return [FilingUnit(self.country, year, (p,), "individual") for p in people]

    def compute(self, unit, year, inputs):
        return TaxResult(self.country, year, self.currency, total=0.0)

    def treatment(self, kind, person, year):
        return None

    def capital_gain(self, disposition, person):
        return None

    def payroll(self, job, pay):
        return []

    def withholding(self, job, pay):
        return 0.0

    def instalments(self, unit, year, prior):
        return []


class TestOrdering(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2030, end_year=2031)
        self.alex = _person(self.model)

    def register(self, code: str, currency: str, segments, **kwargs) -> StubSystem:
        system = StubSystem(code, currency, {"Alex": segments}, **kwargs)
        register_country(
            Country(code=code, name=code, currency=Currency(currency, "S$", 2), tax_system=system), test_only=True
        )
        self.addCleanup(unregister_country, code)
        # The person is tied to the country (its system connects them), so the model involves it.
        self.model.register_country(code)
        return system

    def order(self) -> list[str]:
        return [system.country for system in TaxUnit([self.alex]).coordinator.systems()]

    def test_source_then_residence_then_citizenship(self):
        self.register("ZY", "ZYD", [Segment(CITIZEN_ABROAD)])
        self.register("ZZ", "ZZD", [Segment(NONRESIDENT)])
        # A source-only system without income sourced there is dropped.
        self.assertEqual(self.order(), ["US", "ZY"])
        self.alex.income.add(IncomeType.PENSION, 1000.0, source_country="ZZ")
        self.assertEqual(self.order(), ["ZZ", "US", "ZY"])

    def test_residence_systems_by_first_month_of_residence(self):
        self.register("ZZ", "ZZD", [Segment(NONRESIDENT, 1, 3), Segment(RESIDENT, 4, 12)])
        self.alex.income.add(IncomeType.PENSION, 1000.0, source_country="ZZ")
        self.assertEqual(self.order(), ["US", "ZZ"])

    def test_a_treaty_overrides_the_default(self):
        self.register("ZZ", "ZZD", [Segment(NONRESIDENT)])
        self.alex.income.add(IncomeType.PENSION, 1000.0, source_country="ZZ")
        self.assertEqual(self.order(), ["ZZ", "US"])
        register_treaty(Treaty(pair=frozenset({"US", "ZZ"}), ordering=("US", "ZZ")), test_only=True)
        self.addCleanup(unregister_treaty, "US", "ZZ")
        self.assertEqual(self.order(), ["US", "ZZ"])

    def test_a_non_calendar_tax_year_is_refused(self):
        self.register("ZZ", "ZZD", [Segment(RESIDENT)], calendar=TaxCalendar(tax_year_end_month=3, settlement_month=6))
        with self.assertRaisesRegex(NotImplementedError, "only calendar-year tax systems are supported"):
            self.order()

    def test_a_system_without_settlement_is_explicit(self):
        system = self.register("ZZ", "ZZD", [Segment(RESIDENT)])
        unit = FilingUnit("ZZ", 2030, (self.alex,), "individual")
        with self.assertRaisesRegex(NotImplementedError, r"does not implement settle\(\)"):
            system.settle(unit, 2030, TaxInputs(), paid_as_you_go=False)
        self.assertEqual(system.preview(unit, 2030, TaxInputs()), 0.0)
        self.assertEqual(system.expected_unpaid(unit, 2030), 0.0)


class _SelfRecordingSystem(StubSystem):
    """A source system that keeps its own records, as the U.S. does: its settlement returns no result and records the
    year's carryover, which its ``compute`` reads (a return figured after the settlement would differ)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.carryover = 0.0

    def compute(self, unit, year, inputs):
        return TaxResult(
            self.country,
            year,
            self.currency,
            total=100.0,
            foreign_tax_paid_out={("pension", self.country): 100.0 + self.carryover},
        )

    def settle(self, unit, year, inputs, *, paid_as_you_go):
        self.carryover = 900.0
        return YearEndSettlement(currency=self.currency, total=100.0)


class TestSettlement(unittest.TestCase):
    def test_a_system_without_a_result_passes_on_its_return_as_settled(self):
        """What a system with no settlement result passes to the next system is its return before the settlement
        records the year's carryovers: 100, not the 1,000 a return figured after it would give."""
        from ..currency import get_currency

        model = LifeModel(start_year=2030, end_year=2031)
        alex = _person(model)
        source = _SelfRecordingSystem("ZZ", "USD", {"Alex": [Segment(NONRESIDENT)]})
        register_country(Country(code="ZZ", name="ZZ", currency=get_currency("USD"), tax_system=source), test_only=True)
        self.addCleanup(unregister_country, "ZZ")
        model.register_country("ZZ")
        alex.income.add(IncomeType.PENSION, 1_000.0, source_country="ZZ")
        coordinator = TaxUnit([alex]).coordinator
        self.assertEqual([system.country for system in coordinator.systems()], ["ZZ", "US"])

        passed = []

        def settle(system, unit, year, inputs, *, paid_as_you_go):
            passed.append(dict(inputs.foreign_tax))
            return YearEndSettlement(currency="USD", total=0.0)

        with mock.patch.object(type(US_TAX_SYSTEM), "settle", settle):
            coordinator.settle(paid_as_you_go=False)
        self.assertEqual(passed, [{("ZZ", "pension"): 100.0}])
        self.assertEqual(source.carryover, 900.0)


class TestTaxQuestions(unittest.TestCase):
    """``tax_with`` and ``marginal_cost`` on the retiree couple in June of the fourth year."""

    @classmethod
    def setUpClass(cls):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls.model = build_model(load(EXAMPLES / "retiree_couple.yaml"), seed=1)
            for _ in range(12 * 3 + 6):
                cls.model.step()

    def unit(self) -> PaymentUnit:
        family = next(agent for agent in self.model.agents if isinstance(agent, Family))
        (unit,) = PaymentUnit.build(family)
        return unit

    def tearDown(self):
        self.unit().get_income_taxes_due()  # leave the ledgers as settlement expects them

    def test_one_system_is_asked_directly(self):
        unit = self.unit()
        coordinator = unit.coordinator
        self.assertEqual(len(coordinator.systems()), 1)
        self.assertEqual(coordinator.tax_with(), unit.get_income_taxes_due().total)
        head = unit.members[0]
        draw = ((head, IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 12_345.0)),)
        self.assertEqual(coordinator.tax_with(draw), unit.get_income_taxes_due(12_345.0).total)
        sale = (
            (head, IncomeEntry(IncomeType.LONG_TERM_CAPITAL_GAIN, 4_000.0)),
            (head, IncomeEntry(IncomeType.SHORT_TERM_CAPITAL_GAIN, 500.0)),
        )
        expected = unit.get_income_taxes_due(additional_preferential=4_000.0, additional_short_term=500.0).total
        self.assertEqual(coordinator.tax_with(sale), expected)
        self.assertEqual(
            coordinator.expected_unpaid_tax(),
            US_TAX_SYSTEM.expected_unpaid(coordinator.filing_unit("US"), self.model.year),
        )

    def test_marginal_cost_caches_the_base_until_the_ledger_moves(self):
        unit = self.unit()
        coordinator = unit.coordinator
        head = unit.members[0]
        draw = [IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 150_000.0)]
        calls = []
        real = type(US_TAX_SYSTEM).preview

        def preview(system, filing, year, inputs):
            calls.append(len(inputs.hypothetical))
            return real(system, filing, year, inputs)

        with mock.patch.object(type(US_TAX_SYSTEM), "preview", preview):
            cost = coordinator.marginal_cost(head, draw)
            self.assertEqual(calls, [0, 1])
            self.assertEqual(cost, coordinator.tax_with(tuple((head, e) for e in draw)) - coordinator.tax_with())
            calls.clear()
            self.assertAlmostEqual(coordinator.marginal_cost(head, draw), cost, places=6)
            self.assertEqual(calls, [1])  # the base came from the cache
            calls.clear()
            head.income.add(IncomeType.ORDINARY, 1_000.0, source="test")
            try:
                self.assertGreater(coordinator.marginal_cost(head, draw), 0.0)
                self.assertEqual(calls, [0, 1])  # a new entry dropped the cached base
            finally:
                del head.income.entries[-1]
                head.income.touch()
        self.assertGreater(cost, 0.0)


if __name__ == "__main__":
    unittest.main()
