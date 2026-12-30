# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The stub packs use every slot and tax-system hook the U.S. pack uses, each with a simple rule.

ZZ: its preview is its figures' total; it records the year-end steps, the successor-rule calls, the payment units
built and the annuity withdrawals; its adjusted income is its last return's; it rebuilds a return from its fields; it
checks the pension contribution against the wages it was taken from; its explain section adds its rates; its balance
labels carry its code; and behind options it holds back the tax owed so far, takes a June instalment and keeps a
married resident's money apart.

ZY: no pay is covered (its pension counts residence); its region packs are the head's provinces; a pension recovers
the basis over 240 payments; behind an option a home sale exempts part of its gain; it reports no adjusted income; it
refuses a province it does not simulate; and a model that involves it gains a resident count column. Both supply their
spec fragments through ``Country.spec_fragment``.
"""

import dataclasses
import unittest
import warnings

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..account.registered import RegisteredAccount
from ..countries import get_country, register_country, unregister_country
from ..countries.us.payroll_deductions import PayrollDeductions
from ..debt.student_loan import StudentLoan, StudentLoanRepaymentPlan, StudentLoanType
from ..insurance.annuity import Annuity, AnnuityType
from ..invariants import check_model
from ..jurisdiction import Jurisdiction
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..results import RunResult
from ..spec import fragments
from ..tax_system import FilingUnit, PayrollItem, RegionPack, TaxInputs
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, register_zz, stub_fx_config, zy_country, zz_country
from .stub_countries.accounts import ZZ_RSP, stub_fragment
from .stub_countries.zy import (
    ZY_HOME_EXEMPTION,
    ZY_PENSION_RECOVERY_PAYMENTS,
    ZY_SURTAX_PCT,
    ZYTaxSystem,
)
from .stub_countries.zz import (
    ZZ_NONRESIDENT_PCT,
    ZZ_PENSION_CONTRIBUTION_PCT,
    ZZ_RESIDENT_PCT,
    ZZReturn,
    ZZTaxSystem,
    full_zz_system,
)


def _model(**kwargs) -> LifeModel:
    return LifeModel(start_year=2026, end_year=kwargs.pop("end_year", 2027), seed=1, config=stub_fx_config(), **kwargs)


def _person(model: LifeModel, name: str = "Zed", country: str = "ZZ", family: Family | None = None, **kwargs):
    if "jurisdiction" not in kwargs:
        kwargs["country"] = country
    return Person(family or Family(model), name, 40, 65, Spending(model, base_annual=12_000), **kwargs)


def _worker(model: LifeModel, *, withholding: bool = False, **kwargs) -> Person:
    person = _person(model, **kwargs)
    BankAccount(person, company="ZZ Bank", balance=20_000, interest_pct=0.0, currency="ZZD")
    payroll = PayrollDeductions(withholding="w4_default") if withholding else None
    Job(person, company="ZZ Works", salary=Salary(model, base_annual=60_000), payroll=payroll)
    return person


def _run(model: LifeModel) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()


def _zz_unit(person: Person) -> FilingUnit:
    (unit,) = PaymentUnit.for_member(person).coordinator.filing_units("ZZ")
    return unit


class TestZZ(unittest.TestCase):
    def _register(self, **options) -> ZZTaxSystem:
        system, _ = register_stub_countries(self, zz=ZZTaxSystem(**options))
        return system

    def test_the_preview_is_the_return_s_total(self):
        system = self._register()
        model = _model()
        person = _worker(model)
        for _ in range(6):
            model.step()
        unit = _zz_unit(person)
        total = system.compute(unit, model.year, TaxInputs()).total
        self.assertGreater(total, 0)
        self.assertEqual(system.preview(unit, model.year, TaxInputs()), total)

    def test_the_year_end_steps_payment_units_and_explain_section(self):
        # A year paid in December runs the whole waterfall, with its gain netting.
        system = self._register(settles_next_year=False)
        model = _model(checks="strict")
        person = _worker(model)
        _run(model)
        uid = person.unique_id
        for year in (2026, 2027):
            steps = [step for step, y, who in system.year_end if y == year and who == uid]
            self.assertIn("prepare_year_end", steps)
            self.assertLess(steps.index("prepare_year_end"), steps.index("realize_gains"))
        self.assertIn((uid,), system.payment_units)
        text = RunResult.from_model(model).explain(2026)
        self.assertIn(
            f"- ZZ taxes residents at {ZZ_RESIDENT_PCT:.0f}% and non-residents' ZZ pensions at "
            f"{ZZ_NONRESIDENT_PCT:.0f}%",
            text,
        )

    def test_the_balance_is_accrued_and_paid_under_zz_s_labels(self):
        system = self._register()
        model = _model()
        person = _worker(model)
        _run(model)
        due, refund = system.balance_labels(person)
        self.assertEqual((due, refund), (f"TaxDue:{person.unique_id}:ZZ", f"TaxRefund:{person.unique_id}:ZZ"))
        frame = model.ledger.to_frame()
        accrued = frame[(frame.from_account == due) & (frame.year == 2026)]
        paid = frame[(frame.to_account == due) & (frame.year == 2027) & (frame.month == 3)]
        self.assertAlmostEqual(accrued.amount.sum(), paid.amount.sum(), places=6)
        self.assertGreater(paid.amount.sum(), 0)

    def test_a_deferred_account_passes_through_zz_s_successor_rule(self):
        system = self._register()
        model = _model()
        person = _person(model)
        child = _person(model, "Kid")
        account = RegisteredAccount(person, ZZ_RSP)
        bank = BankAccount(person, company="ZZ Bank", balance=1_000, interest_pct=0.0, currency="ZZD")
        person._inherit_deferred(child, [account, bank])
        self.assertEqual(system.inherited, [(person.unique_id, child.unique_id, ("zz_rsp",))])

    def test_an_annuity_withdrawal_is_reported_to_zz(self):
        system = self._register()
        model = _model()
        person = _person(model)
        BankAccount(person, company="ZZ Bank", balance=1_000, interest_pct=0.0, currency="ZZD")
        annuity = Annuity(person, annuity_type=AnnuityType.DEFERRED, balance=10_000, rate_pct=3.0, basis=4_000)
        annuity.withdraw(2_000)
        ((owner, taxable),) = system.annuity_withdrawals
        self.assertEqual(owner, person.unique_id)
        self.assertGreater(taxable, 0)

    def test_basis_that_a_life_contract_did_not_recover_is_reported_to_zz(self):
        system = self._register()
        model = _model()
        person = _person(model)
        BankAccount(person, company="ZZ Bank", balance=0, interest_pct=0.0, currency="ZZD")
        Annuity(
            person, annuity_type=AnnuityType.IMMEDIATE, payout_monthly=1_000, basis=100_000, in_payout=True,
            exclusion_pct=40, currency="ZZD",
        ).make_payout()  # fmt: skip
        person.die()
        self.assertEqual(system.unrecovered, [(person.unique_id, 100_000 - 400)])

    def test_an_annuity_s_untaxed_share_is_its_country_s(self):
        system = self._register()
        for share in (None, 0.25):
            system.annuity_share = share
            model = _model()
            for owner, contract in (("ZZ", "ZZ"), ("US", "ZZ"), ("ZZ", "US")):
                with self.subTest(share=share, owner=owner, contract=contract):
                    annuity = Annuity(
                        _person(model, country=owner), annuity_type=AnnuityType.IMMEDIATE, payout_monthly=1_000,
                        basis=100_000, in_payout=True, jurisdiction=contract, currency=f"{contract}D",
                    )  # fmt: skip
                    if contract == "US":
                        # Treas. Reg. §1.72-9, Table V: 42.5 years at 40.
                        self.assertAlmostEqual(annuity.exclusion_ratio, 100_000 / (12_000 * 42.5), places=12)
                    elif share is None:
                        expected = 100_000 / (1_000 * annuity._expected_payout_months())
                        self.assertAlmostEqual(annuity.exclusion_ratio, expected, places=12)
                    else:
                        self.assertEqual(annuity.exclusion_ratio, share)

    def test_the_adjusted_income_is_the_last_zz_return_s(self):
        system = self._register(settles_next_year=False)
        model = _model()
        person = _worker(model)
        _run(model)
        self.assertEqual(system.adjusted_income(person, 2026), 0.0)
        figures = model.tax_returns.results[("ZZ", 2026, person.unique_id)].detail
        self.assertGreater(figures.resident_income, 0)
        self.assertEqual(system.adjusted_income(person, 2027), figures.resident_income + figures.nonresident_income)

    def test_the_us_books_an_early_annuity_withdrawal_in_dollars(self):
        self._register()
        model = _model()
        person = _person(model, country="US")
        annuity = Annuity(
            person, annuity_type=AnnuityType.DEFERRED, balance=10_000, rate_pct=3.0, basis=4_000, currency="ZZD"
        )
        annuity._tax_distribution(1_000.0)
        dollars = model.fx.convert(1_000.0, "ZZD", "USD")
        self.assertNotAlmostEqual(dollars, 1_000.0)
        self.assertAlmostEqual(person.income.penalties_by_source["annuity_early_distribution"], 0.10 * dollars)

    def test_an_income_driven_plan_converts_the_adjusted_income_into_the_loan_s_currency(self):
        system = self._register(settles_next_year=False)
        model = _model()
        person = _worker(model)
        loan = StudentLoan(
            person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=20_000,
            rate_pct=5.0,
            term_years=10,
            school_name="ZZ U",
            repayment_plan=StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN,
            currency="USD",
        )
        _run(model)
        income = system.adjusted_income(person, model.year)
        self.assertGreater(income, 0)
        self.assertAlmostEqual(loan._borrower_agi(), model.fx.convert(income, "ZZD", "USD"))

    def test_an_income_driven_plan_counts_the_dependents_its_country_reports(self):
        self._register(settles_next_year=False)
        model = _model()
        person = _worker(model)
        loan = StudentLoan(
            person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=20_000,
            rate_pct=5.0,
            term_years=10,
            repayment_plan=StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN,
        )
        self.assertAlmostEqual(loan.rap_annual_payment(60_000), 3_000)
        person.add_child("Kid", birth_year=1990)
        self.assertAlmostEqual(loan.rap_annual_payment(60_000), 2_400)

    def test_a_return_is_rebuilt_from_its_fields(self):
        system = ZZTaxSystem()
        saved = ZZReturn(resident_income=60_000.0, resident_tax=6_000.0, withheld=500.0)
        self.assertEqual(system.load_return(dataclasses.asdict(saved)), saved)

    def test_the_pension_contribution_is_checked_against_its_wages(self):
        system = self._register()
        model = _model(checks="strict")
        person = _worker(model, withholding=True)
        _run(model)
        (check,) = system.payroll_checks(model, 2026)
        self.assertEqual((check.system, check.item, check.person_id), ("ZZ", "pension", person.unique_id))
        self.assertAlmostEqual(check.wages, 60_000.0, places=6)
        self.assertAlmostEqual(check.contribution, 3_000.0, places=6)
        self.assertEqual(check.rate_pct, ZZ_PENSION_CONTRIBUTION_PCT)
        self.assertEqual(check_model(model, only=["payroll_maximums"]), [])
        person.profile("ZZ").contributions[2026] += 100.0
        (violation,) = check_model(model, only=["payroll_maximums"])
        self.assertEqual((violation.year, violation.invariant), (2026, "payroll_maximums"))
        # With a payroll maximum the return refunds the excess: nothing is checked.
        self.assertEqual(full_zz_system().payroll_checks(model, 2026), [])

    def test_with_holds_back_the_tax_owed_so_far_is_held_back(self):
        for holds_back in (False, True):
            with self.subTest(holds_back=holds_back):
                self._register(holds_back=holds_back)
                model = _model()
                person = _worker(model)
                for _ in range(6):
                    model.step()
                unpaid = PaymentUnit.for_member(person).expected_unpaid_tax()
                if holds_back:
                    self.assertGreater(unpaid, 0)
                else:
                    self.assertEqual(unpaid, 0.0)
                self.doCleanups()

    def test_with_an_instalment_a_resident_pays_in_june_and_the_return_credits_it(self):
        system = self._register(instalment=1_000.0)
        model = _model(checks="strict")
        person = _worker(model)
        _run(model)
        frame = model.ledger.to_frame()
        paid = frame[(frame.sink == "ZZ: revenue") & (frame.cause == "2026 ZZ instalment")]
        self.assertAlmostEqual(paid.amount.sum(), 1_000.0, places=6)
        self.assertEqual(person.profile("ZZ").instalments, {2026: 1_000.0, 2027: 1_000.0})
        result, _ = system.settled[(2026, person.unique_id)]
        self.assertEqual(result.withheld, 1_000.0)
        self.assertAlmostEqual(result.balance_due, result.total - 1_000.0, places=6)

    def test_with_separate_spouses_a_married_resident_keeps_their_own_waterfall(self):
        for separate in (False, True):
            with self.subTest(separate=separate):
                self._register(separate_spouses=separate)
                model = _model()
                family = Family(model)
                ann, bob = _person(model, "Ann", family=family), _person(model, "Bob", family=family)
                ann.get_married(bob)
                self.assertEqual(family.shares_waterfall(ann), not separate)
                self.assertEqual(len(PaymentUnit.build(family)), 2 if separate else 1)
                self.doCleanups()


class TestZY(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.system = get_country("ZY").tax_system

    def test_no_pay_is_covered(self):
        item = PayrollItem("pension", 10.0, program="zy_pension", system="ZY", wages=1_000.0)
        self.assertEqual(self.system.covered_earnings(None, 1_000.0, (item,)), [])

    def test_the_region_packs_are_the_head_s_provinces(self):
        model = _model()
        person = _person(model, jurisdiction=Jurisdiction("ZY", "N"), residency=[("2026-07", Jurisdiction("ZY", "S"))])
        unit = FilingUnit("ZY", 2026, (person,), "individual")
        self.assertEqual(
            self.system.region_packs(unit, 2026),
            [
                RegionPack("ZY", "N", (1, 2, 3, 4, 5, 6), ZY_SURTAX_PCT["N"]),
                RegionPack("ZY", "S", (7, 8, 9, 10, 11, 12), 0.0),
            ],
        )

    def test_a_pension_recovers_the_basis_over_240_payments(self):
        model = _model(end_year=2026)
        person = Person(Family(model), "Pat", 62, 60, Spending(model, base_annual=0), country="ZY")
        pension = Pension(person, company="Co", vesting_years=0, benefit_annual=24_000, employee_basis=24_000)
        pension._commence()
        self.assertEqual(pension.monthly_exclusion, 24_000 / ZY_PENSION_RECOVERY_PAYMENTS)

    def test_with_home_exemption_a_sale_exempts_part_of_the_gain(self):
        self.assertEqual(self.system.housing_items("home", None, 2026).sale_exclusion, 0.0)
        exempting = ZYTaxSystem(home_exemption=True)
        self.assertEqual(exempting.housing_items("home", None, 2026).sale_exclusion, ZY_HOME_EXEMPTION)
        self.assertEqual(exempting.housing_items(None, None, 2026).sale_exclusion, 0.0)

    def test_a_province_zy_does_not_simulate_is_refused(self):
        model = _model()
        _person(model, jurisdiction=Jurisdiction("ZY", "S"))
        with self.assertRaisesRegex(ValueError, "ZY province 'W' is not simulated"):
            _person(model, "Wes", jurisdiction=Jurisdiction("ZY", "W"))

    def test_an_income_driven_plan_needs_its_country_s_adjusted_income(self):
        model = _model()
        person = _person(model, country="ZY")
        loan = StudentLoan(
            person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=20_000,
            rate_pct=5.0,
            term_years=10,
            school_name="ZY U",
            repayment_plan=StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN,
        )
        with self.assertRaisesRegex(ValueError, "ZY's tax system, which reports none"):
            loan.rap_annual_payment()

    def test_a_model_that_involves_zy_counts_its_residents(self):
        model = _model(end_year=2026)
        family = Family(model)
        for name in ("Ann", "Bob"):
            person = _person(model, name, country="ZY", family=family)
            BankAccount(person, company="ZY Bank", balance=50_000, interest_pct=0.0, currency="ZYD")
        _run(model)
        frame = RunResult.from_model(model).model_frame.set_index("Year")
        self.assertEqual(frame.loc[2026, "ZY Residents"], 2)
        zz_model = _model(end_year=2026)
        BankAccount(_person(zz_model), company="ZZ Bank", balance=50_000, interest_pct=0.0, currency="ZZD")
        _run(zz_model)
        self.assertNotIn("ZY Residents", RunResult.from_model(zz_model).model_frame.columns)


class TestLegacySlots(unittest.TestCase):
    """A stub exercises each legacy-output slot once: its own frame standing in for the neutral columns, and its
    returns answering the two-part keys."""

    def test_a_country_s_frame_replaces_the_neutral_columns(self):
        from ..frame_columns import writes_neutral_columns

        for replaces in (False, True):
            with self.subTest(replaces=replaces):
                register_country(dataclasses.replace(zz_country(), frame_replaces_neutral=replaces), test_only=True)
                try:
                    model = _model(end_year=2026, default_country="ZZ")
                    _person(model)
                    self.assertEqual(writes_neutral_columns(model), not replaces)
                finally:
                    unregister_country("ZZ")

    def test_the_first_country_with_two_part_keys_owns_them(self):
        from unittest import mock

        from .. import countries
        from ..tax_returns import legacy_return_system

        zz = dataclasses.replace(zz_country(), legacy_return_keys=True)
        us = dataclasses.replace(get_country("US"), legacy_return_keys=False)
        with mock.patch.object(countries, "known_countries", return_value=(us, zz)):
            self.assertEqual(legacy_return_system(), "ZZ")
        self.assertEqual(legacy_return_system(), "US")


class TestSpecFragments(unittest.TestCase):
    def test_each_stub_supplies_its_fragment(self):
        for country in (zz_country(), zy_country()):
            with self.subTest(country=country.code):
                fragment = country.spec_fragment()
                self.assertEqual(fragment, stub_fragment(country.code))

    def test_registering_with_a_fragment_registers_the_slot_s(self):
        country = register_zz(self, fragment=True)
        self.assertEqual(fragments.fragment_for("ZZ"), country.spec_fragment())

    def test_the_schema_leaves_a_test_only_country_s_fragment_to_its_test(self):
        register_zz(self)
        fragments.load_pack_fragments()
        self.assertIsNone(fragments.fragment_for("ZZ"))


if __name__ == "__main__":
    unittest.main()
