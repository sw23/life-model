# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The tax-system protocol's records, the U.S. calendar and the treaty registry."""

import dataclasses
import datetime
import unittest

from ..countries import Country, get_country
from ..countries.treaties import Treaty, known_treaties, register_treaty, treaty_for, unregister_treaty
from ..countries.us.calendar import US_TAX_CALENDAR
from ..countries.us.tax import payments
from ..currency import Currency
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import (
    CITIZEN_ABROAD,
    NONRESIDENT,
    RESIDENT,
    ConnectionKind,
    Disposition,
    FilingUnit,
    Gain,
    Instalment,
    PayrollItem,
    ScheduledPayment,
    Segment,
    TaxCalendar,
    TaxConnection,
    TaxInputs,
    TaxResult,
    TaxSystem,
    TaxSystemDefaults,
)


class StubTaxSystem(TaxSystemDefaults):
    """A minimal system that satisfies the protocol (its methods are never called here)."""

    country = "ZZ"
    currency = "ZZD"
    calendar = TaxCalendar(settlement_month=3, settlement_day=31)

    def connections(self, person, year):
        return [Segment(RESIDENT)]

    def filing_units(self, people, year, household):
        return [FilingUnit("ZZ", year, (p,), "individual") for p in people]

    def compute(self, unit, year, inputs):
        return TaxResult("ZZ", year, "ZZD")

    def treatment(self, kind, person, year):
        return None

    def capital_gain(self, disposition, person):
        return Gain(disposition.proceeds - disposition.cost_basis, "capital", "ZZD")

    def payroll(self, job, pay):
        return []

    def withholding(self, job, pay):
        return 0.0

    def instalments(self, unit, year, prior):
        return []


class TestSegmentsAndConnections(unittest.TestCase):
    def test_connection_kinds(self):
        self.assertEqual([k.value for k in ConnectionKind], ["resident", "nonresident", "citizen_abroad"])
        self.assertIs(RESIDENT, ConnectionKind.RESIDENT)
        self.assertIs(Segment("nonresident").kind, NONRESIDENT)

    def test_segment_defaults_to_the_whole_year(self):
        segment = Segment(RESIDENT)
        self.assertEqual((segment.start_month, segment.end_month, segment.months), (1, 12, 12))
        self.assertIn(6, segment)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            segment.kind = NONRESIDENT

    def test_segment_validation(self):
        for start, end in ((0, 5), (3, 13), (7, 6), (1.0, 3), (True, 3)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                Segment(RESIDENT, start, end)
        with self.assertRaises(ValueError):
            Segment("visitor")

    def test_connection_months(self):
        person = object()
        conn = TaxConnection("ZZ", person, 2030, [Segment(RESIDENT, 1, 4), Segment(CITIZEN_ABROAD, 7, 12)])
        self.assertIsInstance(conn.segments, tuple)
        self.assertIs(conn.person, person)
        self.assertEqual(conn.months_of(RESIDENT), 4)
        self.assertEqual(conn.months_of(CITIZEN_ABROAD), 6)
        self.assertEqual(conn.months_of(NONRESIDENT), 0)
        self.assertIs(conn.kind_in(2), RESIDENT)
        self.assertIsNone(conn.kind_in(5))
        self.assertIs(conn.kind_in(12), CITIZEN_ABROAD)

    def test_connection_rejects_overlapping_or_unordered_segments(self):
        for segments in (
            [Segment(RESIDENT, 1, 6), Segment(NONRESIDENT, 6, 12)],
            [Segment(RESIDENT, 7, 12), Segment(RESIDENT, 1, 3)],
        ):
            with self.subTest(segments=segments), self.assertRaises(ValueError):
                TaxConnection("ZZ", object(), 2030, segments)
        with self.assertRaises(TypeError):
            TaxConnection("ZZ", object(), 2030, [(1, 12)])


class TestUnitsInputsAndResults(unittest.TestCase):
    def test_filing_unit(self):
        a, b = object(), object()
        unit = FilingUnit("US", 2030, [a, b], "married_filing_jointly")
        self.assertEqual(unit.members, (a, b))
        self.assertIsNone(unit.state)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            unit.kind = "single"
        with self.assertRaises(ValueError):
            FilingUnit("US", 2030, [], "single")

    def test_tax_inputs_defaults_and_frozen_mappings(self):
        empty = TaxInputs()
        self.assertEqual((empty.hypothetical, dict(empty.foreign_tax), dict(empty.elections)), ((), {}, {}))
        member = object()
        entry = IncomeEntry(IncomeType.PENSION, 1000.0)
        foreign = {("ZZ", "pension"): 150.0}
        inputs = TaxInputs(hypothetical=[(member, entry)], foreign_tax=foreign, elections={"joint": True})
        self.assertEqual(inputs.hypothetical, ((member, entry),))
        foreign[("ZZ", "wages")] = 1.0  # the inputs keep their own copy
        self.assertEqual(dict(inputs.foreign_tax), {("ZZ", "pension"): 150.0})
        with self.assertRaises(TypeError):
            inputs.elections["joint"] = False
        with self.assertRaises(dataclasses.FrozenInstanceError):
            inputs.foreign_tax = {}

    def test_tax_result(self):
        result = TaxResult(
            "ZY",
            2030,
            "ZYD",
            income_tax_national=300.0,
            foreign_tax_credit=150.0,
            total=150.0,
            withheld=200.0,
            balance_due=-50.0,
            by_member={1: 150.0},
            foreign_tax_paid_out={("pension", "ZY"): 0.0},
            detail="record",
        )
        self.assertEqual((result.system, result.year, result.currency), ("ZY", 2030, "ZYD"))
        self.assertEqual(result.income_tax_regional, 0.0)
        self.assertEqual(dict(result.by_member), {1: 150.0})
        self.assertEqual(result.detail, "record")
        with self.assertRaises(TypeError):
            result.by_member[2] = 1.0
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.total = 0.0


class TestTaxCalendar(unittest.TestCase):
    def test_defaults(self):
        cal = TaxCalendar()
        self.assertEqual((cal.tax_year_end_month, cal.settlement_month, cal.settlement_day), (12, 4, 15))
        self.assertEqual((cal.instalment_dates, cal.benefit_years, cal.instalment_months), ((), (), ()))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            cal.settlement_month = 5

    def test_tax_year_end_month_must_be_a_month(self):
        for month in (0, 13, -1, 12.0, True, None):
            with self.subTest(month=month), self.assertRaises(ValueError):
                TaxCalendar(tax_year_end_month=month)
        for month in (1, 3, 6, 12):  # any month is valid here; the engine asserts 12 when it loads a system
            self.assertEqual(TaxCalendar(tax_year_end_month=month).tax_year_end_month, month)

    def test_settlement_and_instalment_validation(self):
        for kwargs in (
            {"settlement_month": 0},
            {"settlement_month": 4, "settlement_day": 31},
            {"settlement_day": 0},
            {"instalment_dates": [(0, 13, 1)]},
            {"instalment_dates": [(0, 2, 30)]},
            {"instalment_dates": [(-1, 1, 15)]},
            {"instalment_dates": [(0, 4)]},
            {"instalment_dates": [(0, 6, 15), (0, 4, 15)]},
            {"instalment_dates": [(0, 4, 15), (0, 4, 15)]},
            {"benefit_years": [(7, 0)]},
            {"benefit_years": [(13, 12)]},
            {"benefit_years": [(7,)]},
        ):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                TaxCalendar(**kwargs)
        cal = TaxCalendar(instalment_dates=[[0, 2, 29]], benefit_years=[[7, 12]])
        self.assertEqual((cal.instalment_dates, cal.benefit_years), (((0, 2, 29),), ((7, 12),)))

    def test_settlement_date_follows_the_year_end(self):
        self.assertEqual(TaxCalendar().settlement_date(2030), datetime.date(2031, 4, 15))
        june = TaxCalendar(tax_year_end_month=6, settlement_month=10, settlement_day=31)
        self.assertEqual(june.settlement_date(2030), datetime.date(2030, 10, 31))

    def test_us_calendar(self):
        cal = US_TAX_CALENDAR
        self.assertEqual((cal.tax_year_end_month, cal.settlement_month, cal.settlement_day), (12, 4, 15))
        self.assertEqual(cal.benefit_years, ())
        self.assertEqual(cal.instalment_months, (4, 6, 9, 1))
        self.assertEqual(
            cal.instalment_due_dates(2025),
            [
                datetime.date(2025, 4, 15),
                datetime.date(2025, 6, 15),
                datetime.date(2025, 9, 15),
                datetime.date(2026, 1, 15),
            ],
        )
        self.assertEqual(cal.settlement_date(2025), datetime.date(2026, 4, 15))

    def test_payments_reexports_keep_their_values(self):
        self.assertEqual(payments.SETTLEMENT_MONTH, 4)
        self.assertEqual(payments.ESTIMATED_TAX_MONTHS, (4, 6, 9, 1))
        self.assertEqual(payments.DUE_DATES, ((0, 4, 15), (0, 6, 15), (0, 9, 15), (1, 1, 15)))
        self.assertEqual([payments.installment_index(m) for m in (1, 4, 6, 9, 12)], [3, 0, 1, 2, None])


class TestScheduledAmounts(unittest.TestCase):
    def test_instalment(self):
        due = datetime.date(2030, 6, 15)
        self.assertEqual(Instalment(2030, due, 250.0).due, due)
        with self.assertRaises(ValueError):
            Instalment(2030, due, -1.0)

    def test_scheduled_payment(self):
        payment = ScheduledPayment("ccb", (2030, 7), 500.0, recipient=3)
        self.assertEqual((payment.when, payment.recipient), ((2030, 7), 3))
        for when, amount in (((2030, 13), 1.0), ((2030,), 1.0), ((2030, 7), -1.0)):
            with self.subTest(when=when, amount=amount), self.assertRaises(ValueError):
                ScheduledPayment("ccb", when, amount)

    def test_disposition_and_gain(self):
        sale = Disposition("brokerage_lot", 1500.0, 1000.0, "USD", disposed=(2031, 3), acquired=(2029, 11))
        self.assertEqual(sale.holding_months, 16)
        self.assertIsNone(Disposition("home", 1.0, 1.0, "USD", disposed=(2031, 3)).holding_months)
        with self.assertRaises(ValueError):
            Disposition("home", 1.0, 1.0, "USD", disposed=(2031, 3), acquired=(2031, 4))
        with self.assertRaises(ValueError):
            Disposition("home", 1.0, 1.0, "USD", disposed=(2031, 0))
        with self.assertRaises(ValueError):
            Disposition("home", 1.0, 1.0, "USD", disposed=(2031, 3), selling_costs=-5.0)
        gain = Gain(500.0, "long_term", "USD")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            gain.amount = 0.0

    def test_payroll_item(self):
        item = PayrollItem("social_security", 62.0, 62.0)
        self.assertEqual((item.name, item.employee, item.employer), ("social_security", 62.0, 62.0))
        self.assertEqual(PayrollItem("medicare", 14.5).employer, 0.0)


class TestProtocol(unittest.TestCase):
    def test_a_plain_class_satisfies_the_protocol(self):
        system = StubTaxSystem()
        self.assertIsInstance(system, TaxSystem)
        self.assertNotIsInstance(object(), TaxSystem)
        self.assertIsNone(system.on_emigrate(object(), (2030, 6)))
        self.assertIsNone(system.on_immigrate(object(), (2030, 6)))
        self.assertEqual(system.benefits(FilingUnit("ZZ", 2030, (object(),), "individual"), 2030), [])

    def test_country_tax_system_slot(self):
        self.assertIsInstance(get_country("US").tax_system, TaxSystem)  # see test_us_tax_system.py
        currency = Currency("ZZD", "Z$", 2)
        stub = Country(code="ZZ", name="Stubland", currency=currency, tax_system=StubTaxSystem())
        self.assertIsInstance(stub.tax_system, TaxSystem)
        with self.assertRaises(TypeError):
            Country(code="ZZ", name="Stubland", currency=currency, tax_system=object())
        with self.assertRaises(ValueError):
            Country(code="ZY", name="Other", currency=Currency("ZYD", "Y$", 2), tax_system=StubTaxSystem())
        with self.assertRaises(ValueError):
            Country(code="ZZ", name="Stubland", currency=Currency("ZYD", "Y$", 2), tax_system=StubTaxSystem())


class TestTreaties(unittest.TestCase):
    def test_the_registry_starts_empty(self):
        self.assertEqual(known_treaties(), ())
        self.assertIsNone(treaty_for("US", "CA"))

    def test_lookup_in_either_order(self):
        treaty = register_treaty(Treaty(frozenset({"ZZ", "ZY"}), ordering=("ZZ", "ZY")), test_only=True)
        self.addCleanup(unregister_treaty, "ZY", "ZZ")
        self.assertIs(treaty_for("ZZ", "ZY"), treaty)
        self.assertIs(treaty_for("ZY", "ZZ"), treaty)
        self.assertEqual(known_treaties(), (treaty,))
        with self.assertRaises(ValueError):
            register_treaty(Treaty({"ZY", "ZZ"}), test_only=True)

    def test_treaty_validation_and_placeholders(self):
        treaty = Treaty({"ZZ", "ZY"}, articles={"pension": {"source_cap_pct": 15}})
        self.assertEqual(treaty.pair, frozenset({"ZZ", "ZY"}))
        self.assertIsNone(treaty.ordering)
        for name in ("tie_breaker", "deferral_recognition", "resourcing", "totalization", "estate"):
            self.assertIsNone(getattr(treaty, name))
        with self.assertRaises(TypeError):
            treaty.articles["wages"] = {}
        with self.assertRaises(dataclasses.FrozenInstanceError):
            treaty.ordering = ("ZZ", "ZY")
        for pair, ordering in (
            ({"ZZ"}, None),
            ({"ZZ", "ZY", "ZX"}, None),
            ({"zz", "ZY"}, None),
            ({"ZZ", "ZY"}, ("ZZ", "US")),
        ):
            with self.subTest(pair=pair, ordering=ordering), self.assertRaises(ValueError):
                Treaty(pair, ordering=ordering)

    def test_only_test_treaties_can_be_unregistered(self):
        register_treaty(Treaty({"ZZ", "ZY"}))
        try:
            with self.assertRaises(ValueError):
                unregister_treaty("ZZ", "ZY")
        finally:
            from ..countries import treaties

            del treaties._TREATIES[frozenset({"ZZ", "ZY"})]


if __name__ == "__main__":
    unittest.main()
