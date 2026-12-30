# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The treatment-class waterfall: class names and aliases, the classification rule, the 59.5 rule in
the U.S. treatment."""

import unittest
from pathlib import Path

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..account.classes import (
    SOURCE_ALIASES,
    account_classes,
    canonical_source,
    combine_classes,
    floor_class,
    kind_classes,
    kind_treatments,
    legacy_source_name,
)
from ..checks import assert_conservation
from ..config.financial_config import FinancialConfig
from ..countries.us import treatment as us_treatment
from ..countries.us.accounts import US_ROTH_IRA
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax_unit import (
    DEFAULT_WITHDRAWAL_ORDER,
    WITHDRAWAL_FLOOR_SOURCES,
    TaxUnit,
    validate_withdrawal_floors,
    validate_withdrawal_order,
)
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax_system import CAPITAL_GAIN, EXEMPT, ORDINARY, TREATMENT_CLASSES, AccountTreatment, WithdrawalTax

LEGACY_DEFAULT = ("bank", "fixed_income", "brokerage", "roth_basis", "pretax", "roth_earnings", "reserve")


def _config() -> FinancialConfig:
    return FinancialConfig(config_file=str(Path(__file__).parent / "fixtures" / "test_config.yaml"))


def _treatment(classes, earnings=ORDINARY, qualified=None) -> AccountTreatment:
    return AccountTreatment(
        system="T",
        kind="k",
        treatment_classes=classes,
        contribution_deductible=False,
        growth_taxed_annually=False,
        withdrawal=WithdrawalTax(basis=EXEMPT, earnings=earnings, qualified=qualified),
    )


class _Viewer:
    """A tax system stand-in whose ``treatment`` answers a fixed treatment (or raises)."""

    def __init__(self, answer):
        self.answer = answer

    def treatment(self, kind, person, year):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class TestNamesAndAliases(unittest.TestCase):
    def test_the_default_order_is_the_treatment_classes(self):
        self.assertEqual(DEFAULT_WITHDRAWAL_ORDER, TREATMENT_CLASSES)
        self.assertEqual(
            DEFAULT_WITHDRAWAL_ORDER,
            ("cash", "fixed_income", "taxable", "tax_free_basis", "tax_deferred", "tax_free_earnings", "reserve"),
        )

    def test_aliases_validate_to_the_classes(self):
        self.assertEqual(validate_withdrawal_order(LEGACY_DEFAULT), DEFAULT_WITHDRAWAL_ORDER)
        self.assertEqual(
            validate_withdrawal_order(["bank", "pretax", "taxable", "roth_basis", "tax_free_earnings"]),
            ("cash", "fixed_income", "tax_deferred", "taxable", "tax_free_basis", "tax_free_earnings", "reserve"),
        )
        for alias, cls in SOURCE_ALIASES.items():
            self.assertEqual(canonical_source(alias), cls)
            self.assertEqual(legacy_source_name(cls), alias)
        for bad in (
            ("cash", "bank", "taxable", "tax_free_basis", "tax_deferred", "tax_free_earnings"),  # cash twice
            ("taxable", "cash", "tax_free_basis", "tax_deferred", "tax_free_earnings"),  # cash not first
            ("cash", "taxable", "tax_deferred"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_withdrawal_order(bad)

    def test_unit_and_family_keep_the_spelling_and_draw_the_classes(self):
        model = LifeModel(start_year=2026, end_year=2026, config=_config())
        family = Family(model, withdrawal_order=("bank", "pretax", "brokerage", "roth_basis", "roth_earnings"))
        person = Person(family, "Pat", 50, 65, Spending(model, base_annual=0))
        unit = TaxUnit.for_member(person)
        self.assertEqual(
            unit.withdrawal_order,
            ("bank", "fixed_income", "pretax", "brokerage", "roth_basis", "roth_earnings", "reserve"),
        )
        self.assertEqual(
            unit.draw_order,
            ("cash", "fixed_income", "tax_deferred", "taxable", "tax_free_basis", "tax_free_earnings", "reserve"),
        )

    def test_floors_accept_classes_and_aliases(self):
        self.assertEqual(
            WITHDRAWAL_FLOOR_SOURCES[:5], ("fixed_income", "taxable", "tax_deferred", "tax_free", "reserve")
        )
        self.assertEqual(
            validate_withdrawal_floors({"tax_free": 5_000, "taxable": 10_000}),
            {"tax_free": 5_000.0, "taxable": 10_000.0},
        )
        for bad in ({"brokerage": 1, "taxable": 2}, {"roth": 1, "tax_free": 1}, {"cash": 1}, {"tax_free_basis": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_withdrawal_floors(bad)
        self.assertEqual(floor_class("roth_basis"), "tax_free")
        self.assertEqual(floor_class("tax_free_earnings"), "tax_free")
        self.assertEqual(floor_class("brokerage"), "taxable")

    def test_aliased_and_class_spellings_run_identically(self):
        def run(order, floors):
            model = LifeModel(start_year=2026, end_year=2027, config=_config(), collect="month")
            family = Family(model, withdrawal_order=order, withdrawal_floors=floors)
            person = Person(family, "Pat", 50, 65, Spending(model, base_annual=60_000))
            BankAccount(owner=person, company="Bank", balance=1_000, interest_pct=0)
            BrokerageAccount(owner=person, company="Broker", balance=40_000, growth_pct=0, dividend_yield_pct=0)
            TraditionalIRA(owner=person, balance=50_000, growth_pct=0)
            RothIRA(owner=person, balance=30_000, growth_pct=0)
            model.run()
            assert_conservation(model)
            events = [
                (e.kind, e.amount, getattr(e, "details", {}).get("source"), e.message) for e in model.event_log.list
            ]
            return (
                model.datacollector.get_agent_vars_dataframe().to_csv(),
                model.datacollector.get_model_vars_dataframe().to_csv(),
                events,
            )

        legacy = run(
            ("bank", "pretax", "brokerage", "roth_basis", "roth_earnings"), {"brokerage": 5_000, "roth": 2_000}
        )
        classes = run(
            ("cash", "tax_deferred", "taxable", "tax_free_basis", "tax_free_earnings"),
            {"taxable": 5_000, "tax_free": 2_000},
        )
        self.assertEqual(legacy, classes)
        # The draw events keep the older source names.
        sources = {source for kind, _amount, source, _message in legacy[2] if kind == EventKind.PRETAX_WITHDRAWAL}
        self.assertEqual(sources, {"pretax"})


class TestClassificationRule(unittest.TestCase):
    def test_most_taxed_treatment_wins(self):
        roth = _treatment(("tax_free_basis", "tax_free_earnings"))
        earnings_only = _treatment(("tax_free_earnings",))
        deferred = _treatment(("tax_deferred",))
        taxable = _treatment(("taxable",), earnings=CAPITAL_GAIN)
        cases = [
            ([roth], ("tax_free_basis", "tax_free_earnings")),
            ([roth, deferred], ("tax_deferred",)),
            ([taxable, roth], ("taxable",)),
            ([taxable, deferred], ("tax_deferred",)),
            ([roth, roth], ("tax_free_basis", "tax_free_earnings")),
            ([roth, earnings_only], ("tax_free_earnings",)),
            ([roth, _treatment(())], ()),
            ([], ()),
        ]
        for treatments, expected in cases:
            with self.subTest(expected=expected, n=len(treatments)):
                self.assertEqual(combine_classes(treatments, None, 2026), expected)

    def test_qualified_withdrawals_have_no_basis_class(self):
        model = LifeModel(start_year=2026, end_year=2026, config=_config())
        young = Person(Family(model), "Young", 40, 65, Spending(model, base_annual=0))
        old = Person(Family(model), "Old", 62, 65, Spending(model, base_annual=0))
        roth = us_treatment.ROTH_IRA_TREATMENT
        self.assertEqual(roth.classes_for(young, 2026), ("tax_free_basis", "tax_free_earnings"))
        self.assertEqual(roth.classes_for(old, 2026), ("tax_free_earnings",))
        self.assertEqual(kind_classes(US_ROTH_IRA, young, 2026), ("tax_free_basis", "tax_free_earnings"))
        self.assertEqual(kind_classes(US_ROTH_IRA, old, 2026), ("tax_free_earnings",))
        self.assertEqual(account_classes(RothIRA(owner=old, balance=1_000)), ("tax_free_earnings",))
        self.assertEqual(account_classes(TraditionalIRA(owner=young, balance=1_000)), ("tax_deferred",))

    def test_systems_without_a_view_do_not_vote(self):
        model = LifeModel(start_year=2026, end_year=2026, config=_config())
        person = Person(Family(model), "Pat", 40, 65, Spending(model, base_annual=0))
        roth = us_treatment.ROTH_IRA_TREATMENT
        deferred = _treatment(("tax_deferred",))
        self.assertEqual(kind_treatments(US_ROTH_IRA, person, 2026, systems=[_Viewer(None), _Viewer(roth)]), [roth])
        both = [_Viewer(roth), _Viewer(NotImplementedError("not modeled")), _Viewer(deferred)]
        self.assertEqual(kind_classes(US_ROTH_IRA, person, 2026, systems=both), ("tax_deferred",))
        # No taxing system has a view: the kind's own country's treatment decides.
        self.assertEqual(kind_treatments(US_ROTH_IRA, person, 2026, systems=[_Viewer(None)]), [roth])
        self.assertEqual(kind_treatments(US_ROTH_IRA, person, 2026, systems=[]), [roth])

    def test_401k_buckets_have_their_own_treatments(self):
        self.assertEqual(us_treatment.us_401k_bucket_treatment("pretax").treatment_classes, ("tax_deferred",))
        self.assertEqual(us_treatment.us_401k_bucket_treatment("after_tax").treatment_classes, ("tax_deferred",))
        self.assertEqual(us_treatment.us_401k_bucket_treatment("roth").treatment_classes, ("tax_free_earnings",))
        with self.assertRaises(ValueError):
            us_treatment.us_401k_bucket_treatment("hsa")


class TestTheUSRulesLiveInTheTreatment(unittest.TestCase):
    def test_person_penalties_are_the_treatments(self):
        model = LifeModel(start_year=2026, end_year=2026, config=_config())
        for age in (40, 59, 60, 70):
            person = Person(Family(model), f"P{age}", age, 65, Spending(model, base_annual=0))
            with self.subTest(age=age):
                for amount in (0.0, 100.0, 1234.56):
                    self.assertEqual(
                        person.early_withdrawal_penalty(amount),
                        us_treatment.early_distribution_penalty(amount, person, 2026),
                    )
                rates = [rate for _balance, _fraction, rate in person._pretax_draw_sources()]
                expected = us_treatment.early_distribution_penalty_rate(person)
                self.assertEqual(rates[:3], [expected] * 3)

    def test_the_payment_unit_names_no_us_rule(self):
        source = (Path(__file__).parents[1] / "people" / "payment_unit.py").read_text(encoding="utf-8")
        for name in ("federal_retirement_age", "_under_retirement_age", "59.5"):
            self.assertNotIn(name, source)


if __name__ == "__main__":
    unittest.main()
