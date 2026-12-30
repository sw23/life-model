# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The public-pension protocol: programs, coverage and residence records, claims.

Worksheet (the stub programs, ``tests/stub_countries``; every run 2026-2027 with strict checks):

* **ZZ coverage pension** (``zz_pension``, ZZD): 1% of covered ZZ earnings a year per year of coverage. A ZZ worker
  earning 60,000 ZZD a year has 60,000 covered in 2026 and in 2027, with or without a withholding policy (with one,
  5% of pay, 3,000 ZZD a year, goes to the ZZ pension fund as a payroll item naming the program). A ZZ resident born
  1962-01 with 30 prior years of 40,000 ZZD (1,200,000) and a 48,000 ZZD job in 2026 claims at 65, 2027-01: the
  benefit is 1% x 1,248,000 = 12,480 ZZD a year, 1,040 a month, 12,480 in 2027.
* **ZY residence pension** (``zy_pension``, ZYD): 1/40 of 12,000 ZYD a year per whole year of ZY residence after 18,
  through the claim month. A ZY resident born 1962-01 with 30 prior years claims at 65, 2027-01: 30 + 13 months of
  the run = 31.08 years, 31 whole years, 12,000 x 31 / 40 = 9,300 ZYD a year, 775 a month. With no prior years
  (13 months) the 10-year minimum is not met and nothing is paid, unless a totalization agreement with ZZ adds the
  person's ZZ coverage years.
* **U.S. Social Security** (``social_security``): unchanged. The record is the same with and without a withholding
  policy, ``claim_public_pension("social_security")`` is ``claim_social_security``, and the spec event
  ``claim_public_pension`` with ``program: social_security`` builds the same model as ``claim_social_security``.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..countries import get_country
from ..countries.treaties import Treaty, register_treaty, unregister_treaty
from ..countries.us.agents.social_security import Income, SocialSecurity, taxable_social_security
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.profile import us_profile
from ..countries.us.social_security import US_SOCIAL_SECURITY, USSocialSecurity
from ..insurance.public_pension import PublicPensionClaim
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..public_pension import (
    CoverageRecord,
    CoveredYear,
    PublicPension,
    ResidenceRecord,
    Totalization,
    UnknownPublicPensionError,
    get_public_pension,
    public_pension_programs,
)
from ..spec import build_model, load_example
from ..spec import schema as s
from ..spec.extract import spec_from_model
from ..spec.validate import validate_spec
from ..tax.income import IncomeType
from ..tax_system import CoveredEarnings, PayrollItem, TaxSystemDefaults
from ..work.job import Job, Salary
from .stub_countries import ZY_PENSION, ZZ_PENSION, register_stub_countries, stub_fx_config


def _run(model: LifeModel):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return model.run()


def _model() -> LifeModel:
    return LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=stub_fx_config())


def _benefits(model: LifeModel, person: Person, year: int):
    frame = model.ledger.to_frame()
    return frame[(frame.kind == FlowKind.BENEFIT.value) & (frame.year == year) & (frame.agent_id == person.unique_id)]


class TestRecords(unittest.TestCase):
    def test_a_coverage_record_adds_by_year_and_clamps_to_its_cap(self):
        record = CoverageRecord("p", "ZZ", cap=lambda year: 100.0)
        record.add(60.0, 2026)
        record.add(60.0, 2026)
        record.add(30.0, 2027, months=4)
        record.add(-10.0, 2027, months=10)
        self.assertEqual(record.by_year(), {2026: 100.0, 2027: 20.0})
        self.assertEqual(record.years_covered(), 2)
        self.assertEqual(record.years_covered(through=2026), 1)
        self.assertEqual(record.total(), 120.0)
        self.assertEqual(record.contribution_months(), 12)
        self.assertIsInstance(record.entries[0], CoveredYear)

    def test_a_residence_record_is_the_residence_timeline(self):
        register_stub_countries(self)
        model = _model()
        person = Person(Family(model), "Yve", 30, 65, Spending(model, base_annual=1), country="ZY")
        record = ResidenceRecord("zy_pension", "ZY", person, from_age=18, prior_years=2.0)
        self.assertEqual(record.years(), 2.0 + 1 / 12)  # the model's first month
        self.assertEqual(record.years((2026, 12)), 3.0)
        self.assertEqual(person.residence_years("ZY", through=(2027, 6)), 1.5)
        self.assertEqual(ZY_PENSION.record_for(person).years(), 1 / 12)
        self.assertIs(ZY_PENSION.record_for(person), person.profile("ZY").pension_records["zy_pension"])


class TestTheRegistry(unittest.TestCase):
    def test_the_us_program_is_registered_and_is_a_public_pension(self):
        self.assertEqual(get_country("US").public_pensions, (US_SOCIAL_SECURITY,))
        self.assertIsInstance(US_SOCIAL_SECURITY, PublicPension)
        self.assertIs(get_public_pension("social_security"), US_SOCIAL_SECURITY)
        self.assertEqual([p.program for p in public_pension_programs()], ["social_security", "ca_cpp", "ca_oas"])
        with self.assertRaises(UnknownPublicPensionError):
            get_public_pension("zz_pension")

    def test_the_stub_programs_register_with_their_countries(self):
        register_stub_countries(self)
        self.assertEqual(
            [p.program for p in public_pension_programs()],
            ["social_security", "ca_cpp", "ca_oas", "zz_pension", "zy_pension"],
        )
        self.assertIs(get_public_pension("zz_pension"), ZZ_PENSION)

    def test_a_pension_of_another_country_is_refused(self):
        from ..countries import Country
        from ..currency import Currency

        with self.assertRaisesRegex(ValueError, "is 'US''s"):
            Country(code="ZQ", name="Q", currency=Currency("ZQD", "Q$", 2), public_pensions=(US_SOCIAL_SECURITY,))

    def test_benefit_taxation_is_the_us_systems(self):
        from ..countries.us import social_security as us_ss

        self.assertIs(taxable_social_security, us_ss.taxable_social_security)


class TestZZCoverage(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _worker(self, *, withholding):
        model = _model()
        person = Person(Family(model), "Zed", 40, 65, Spending(model, base_annual=12000), country="ZZ")
        BankAccount(person, company="ZZ Bank", balance=20000, interest_pct=0.0)
        payroll = PayrollDeductions(withholding="w4_default") if withholding else None
        Job(person, company="ZZ Works", salary=Salary(model, base_annual=60000), payroll=payroll)
        _run(model)
        return model, person

    def test_coverage_is_written_without_a_withholding_policy(self):
        model, person = self._worker(withholding=False)
        record = person.profile("ZZ").pension_records["zz_pension"]
        self.assertEqual(record.by_year(), {2026: 60000.0, 2027: 60000.0})
        frame = model.ledger.to_frame()
        self.assertFalse((frame.sink == "ZZ: pension fund").any())
        # A ZZ job writes no U.S. coverage.
        self.assertNotIn("social_security", us_profile(person).pension_records)

    def test_coverage_is_written_from_the_payroll_items_with_a_withholding_policy(self):
        model, person = self._worker(withholding=True)
        record = person.profile("ZZ").pension_records["zz_pension"]
        self.assertEqual(record.by_year(), {2026: 60000.0, 2027: 60000.0})
        frame = model.ledger.to_frame()
        contributions = frame[(frame.sink == "ZZ: pension fund") & (frame.year == 2026)]
        self.assertAlmostEqual(contributions.amount.sum(), 3000.0, places=6)
        self.assertEqual(set(contributions.currency), {"ZZD"})

    def test_the_items_program_is_used_when_the_pay_carries_one(self):
        class Fixed(TaxSystemDefaults):
            country, currency = "ZZ", "ZZD"

        item = PayrollItem("pension", 5.0, program="zz_pension", system="ZZ", wages=100.0)
        other = PayrollItem("health", 1.0, program="not_a_pension", system="ZZ", wages=7.0)
        self.assertEqual(Fixed().covered_earnings(None, 999.0, (other, item)), [CoveredEarnings("zz_pension", 100.0)])
        self.assertEqual(Fixed().covered_earnings(None, 999.0, ()), [])  # no covered-wage rule by default

    def test_the_coverage_pension_pays_one_percent_per_year_of_coverage(self):
        model = _model()
        person = Person(Family(model), "Zia", 64, 70, Spending(model, base_annual=12000), country="ZZ", birth="1962-01")
        BankAccount(person, company="ZZ Bank", balance=20000, interest_pct=0.0)
        Job(person, company="ZZ Works", salary=Salary(model, base_annual=48000), end_year=2026)
        record = ZZ_PENSION.record_for(person)
        for year in range(1996, 2026):
            record.add(40000.0, year)
        claim = PublicPensionClaim(person, "zz_pension", claim_age=65)
        self.assertEqual(claim.claim_period, (2027, 1))
        self.assertIs(person.public_pension("zz_pension"), claim)
        _run(model)
        self.assertEqual(record.total(), 1248000.0)
        self.assertTrue(_benefits(model, person, 2026).empty)
        paid = _benefits(model, person, 2027)
        self.assertEqual(len(paid), 12)
        self.assertAlmostEqual(paid.amount.sum(), 12480.0, places=6)
        self.assertEqual(set(paid.currency), {"ZZD"})
        entries = [e for e in person.income.entries if e.income_type == IncomeType.SS_BENEFIT]
        self.assertTrue(all(e.source_country == "ZZ" and e.currency == "ZZD" for e in entries))

    def test_a_claim_outside_the_range_is_refused_and_claiming_now_sets_the_age(self):
        model = _model()
        person = Person(Family(model), "Zia", 64, 70, Spending(model, base_annual=1), country="ZZ", birth="1962-01")
        with self.assertRaisesRegex(ValueError, "from age 60.0 to 70.0"):
            PublicPensionClaim(person, "zz_pension", claim_age=55)
        claim = PublicPensionClaim(person, "zz_pension", claim_age=70)
        person.claim_public_pension("zz_pension")
        self.assertEqual(claim.claim_age, person.age_years_fractional)
        with self.assertRaisesRegex(ValueError, "no zy_pension claim"):
            person.claim_public_pension("zy_pension")


class TestZYResidence(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _claimant(self, prior_years: float):
        model = _model()
        person = Person(Family(model), "Yan", 64, 65, Spending(model, base_annual=6000), country="ZY", birth="1962-01")
        BankAccount(person, company="ZY Bank", balance=50000, interest_pct=0.0)
        ZY_PENSION.record_for(person).prior_years = prior_years
        PublicPensionClaim(person, "zy_pension", claim_age=65)
        return model, person

    def test_the_residence_pension_pays_a_fortieth_per_year_of_residence(self):
        model, person = self._claimant(30.0)
        _run(model)
        paid = _benefits(model, person, 2027)
        self.assertEqual(len(paid), 12)
        self.assertAlmostEqual(paid.amount.sum(), 9300.0, places=6)
        self.assertEqual(set(paid.amount.round(6)), {775.0})
        self.assertEqual(set(paid.currency), {"ZYD"})

    def test_a_benefit_is_booked_by_its_program_at_its_gross(self):
        """Each payment is an entry whose ``source`` is the program and ``origin`` the claim, with the benefit as
        its ``gross``: what any tax system reads (``received``). ``amount`` is the U.S. return's taxable share."""
        model, person = self._claimant(30.0)
        while (model.year, model.month) < (2027, 3):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model.step()
        claim = person.public_pension("zy_pension")
        entries = [e for e in person.income.entries if e.income_type == IncomeType.SS_BENEFIT]
        self.assertEqual(len(entries), 2)
        for entry in entries:
            self.assertEqual(
                (entry.source, entry.origin, entry.currency, entry.source_country), ("zy_pension", claim, "ZYD", "ZY")
            )
            self.assertAlmostEqual(entry.gross, 775.0, places=6)
            self.assertAlmostEqual(entry.received, 775.0, places=6)
            self.assertEqual(entry.amount, 0.0)

    def test_too_few_years_pay_nothing(self):
        model, person = self._claimant(0.0)
        _run(model)
        self.assertTrue(_benefits(model, person, 2027).empty)
        self.assertFalse(person.public_pension("zy_pension").eligible)

    def test_a_totalization_agreement_counts_the_linked_programs_periods(self):
        model, person = self._claimant(0.0)
        record = ZZ_PENSION.record_for(person)
        for year in range(2010, 2020):
            record.add(10000.0, year)
        register_treaty(
            Treaty(
                frozenset({"ZZ", "ZY"}), totalization=Totalization(frozenset({frozenset({"zz_pension", "zy_pension"})}))
            ),
            test_only=True,
        )
        self.addCleanup(unregister_treaty, "ZZ", "ZY")
        self.assertTrue(ZY_PENSION.eligible(person, 2027))
        _run(model)
        # Eligible through ZZ's ten years; the benefit is ZY's own: 1 whole year of residence, 300 ZYD a year.
        self.assertAlmostEqual(_benefits(model, person, 2027).amount.sum(), 300.0, places=6)

    def test_without_an_agreement_no_periods_are_added(self):
        _, person = self._claimant(0.0)
        record = ZZ_PENSION.record_for(person)
        for year in range(2010, 2020):
            record.add(10000.0, year)
        self.assertFalse(ZY_PENSION.eligible(person, 2027))


class TestUSSocialSecurity(unittest.TestCase):
    def _worker(self, *, withholding: bool):
        model = LifeModel(start_year=2026, end_year=2027, seed=1)
        person = Person(Family(model), "Sam", 40, 65, Spending(model, base_annual=12000))
        BankAccount(person, company="Bank", balance=20000, interest_pct=0.0)
        payroll = PayrollDeductions(withholding="w4_default") if withholding else None
        Job(person, company="Works", salary=Salary(model, base_annual=200000), payroll=payroll)
        ss = SocialSecurity(person, claim_age=67, earnings_history=[(2020, 50000.0)])
        _run(model)
        return ss

    def test_the_record_is_the_same_with_and_without_a_withholding_policy(self):
        plain, withheld = self._worker(withholding=False), self._worker(withholding=True)
        self.assertEqual(
            [(i.year, i.amount) for i in plain.income_history], [(i.year, i.amount) for i in withheld.income_history]
        )
        base = plain.model.config_for_year(2026).tax.fica.social_security_max_income
        self.assertEqual(plain.income_history[1].amount, base)

    def test_the_record_lives_in_the_us_profile_and_the_histories_are_views(self):
        ss = self._worker(withholding=False)
        record = us_profile(ss.person).pension_records["social_security"]
        self.assertIs(ss.record, record)
        self.assertIs(US_SOCIAL_SECURITY.record_for(ss.person), record)
        self.assertIs(ss.income_history, record.entries)
        self.assertIs(ss.earnings_history, record.entries)
        self.assertTrue(all(isinstance(i, Income) for i in record.entries))
        self.assertIs(ss.person.public_pension("social_security"), ss)
        self.assertEqual(ss.statement_estimate, ss.pia_override)
        self.assertIsInstance(ss.pension, USSocialSecurity)

    def test_the_program_reads_the_claims_numbers(self):
        model = LifeModel(start_year=2026, end_year=2027, seed=1)
        person = Person(Family(model), "Ann", 66, 66, Spending(model, base_annual=1), birth="1960-01")
        ss = SocialSecurity(person, claim_age=62, earnings_history=[(y, 60000.0) for y in range(1985, 2025)])
        self.assertEqual(US_SOCIAL_SECURITY.benefit(ss), ss.get_pia())
        self.assertEqual(
            US_SOCIAL_SECURITY.adjustment(ss) * ss.primary_insurance_amount(),
            ss.get_early_delayed_pia(ss.primary_insurance_amount()),
        )
        # Claimed at 62, 60 months early (70%): a widow(er) gets at least 82.5% of the PIA.
        self.assertEqual(US_SOCIAL_SECURITY.survivor(ss), int(0.825 * ss.primary_insurance_amount()))
        self.assertEqual(US_SOCIAL_SECURITY.spousal(ss), 0.0)
        self.assertTrue(US_SOCIAL_SECURITY.eligible(person, 2026))
        self.assertEqual(US_SOCIAL_SECURITY.claim_range(person), (62.0, 70.0))
        self.assertIsNone(US_SOCIAL_SECURITY.statement_estimate(ss))
        self.assertEqual(US_SOCIAL_SECURITY.indexation(2020, model=model), 1.3)

    def test_claim_public_pension_is_claim_social_security(self):
        def claimed(how):
            model = LifeModel(start_year=2026, end_year=2027, seed=1)
            person = Person(Family(model), "Ann", 63, 66, Spending(model, base_annual=1), birth="1962-07")
            ss = SocialSecurity(person, claim_age=70)
            ss._pia_by_year[2026] = 1.0
            how(person)
            return ss.withdrawal_start_age, dict(ss._pia_by_year)

        self.assertEqual(
            claimed(lambda p: p.claim_social_security()), claimed(lambda p: p.claim_public_pension("social_security"))
        )
        self.assertEqual(claimed(lambda p: p.claim_social_security())[1], {})
        self.assertEqual(claimed(lambda p: p.claim_public_pension("social_security", age=64))[0], 64)


class TestTheSpecEvent(unittest.TestCase):
    EXAMPLE = "married_homeowners"

    def _spec(self, action: dict):
        spec = load_example(self.EXAMPLE).model_dump(mode="json", exclude_none=True)
        spec["events"] = [*spec.get("events", []), action]
        return s.HouseholdSpec.model_validate(spec)

    def test_claim_public_pension_builds_the_same_model_as_claim_social_security(self):
        at = {"age": 63}
        neutral = self._spec(
            {"action": "claim_public_pension", "program": "social_security", "person": "john", "at": at}
        )
        legacy = self._spec({"action": "claim_social_security", "person": "john", "at": at})
        frames = []
        for spec in (neutral, legacy):
            model = build_model(spec, seed=1)
            self.assertEqual(model.household.people["john"].social_security.withdrawal_start_age, 63)
            extracted = spec_from_model(model)
            self.assertIn(spec.events[-1], extracted.events)
            self.assertEqual(extracted.person("john").public_pension("social_security").claim_age, 67.0)
            frames.append(_run(model).model_frame)
        self.assertTrue(frames[0].equals(frames[1]))

    def test_an_unknown_program_is_an_error_and_another_registered_one_is_claimed(self):
        unknown = validate_spec(
            self._spec({"action": "claim_public_pension", "program": "nope", "person": "john", "at": {"age": 66}})
        )
        self.assertIn("unknown_public_pension", [f.code for f in unknown])
        register_stub_countries(self)
        spec = self._spec(
            {"action": "claim_public_pension", "program": "zz_pension", "person": "john", "at": {"age": 66}}
        )
        found = [f.code for f in validate_spec(spec)]
        self.assertNotIn("unknown_public_pension", found)
        self.assertNotIn("unknown_reference", found)
        john = build_model(spec, seed=1).household.people["john"]
        self.assertEqual(
            (john.public_pension("zz_pension").claim_age, john.social_security.withdrawal_start_age), (66, 67)
        )

    def test_a_claim_outside_the_programs_claim_ages_is_an_error(self):
        """The validator checks a claim against the program's claim ages (``claim_ages``, read from the config
        alone): ZZ's pension is claimed from 60 to 70, so 58 is refused before the build raises, and a year-dated
        claim is checked at the person's age that year."""
        register_stub_countries(self)
        early = self._spec(
            {"action": "claim_public_pension", "program": "zz_pension", "person": "john", "at": {"age": 58}}
        )
        (finding,) = [f for f in validate_spec(early) if f.code == "claim_age_out_of_range"]
        self.assertEqual(finding.path, f"events[{len(early.events) - 1}].at")
        self.assertIn("60 to 70", finding.message)
        john_age = next(p for p in early.people if p.id == "john").age
        late = self._spec(
            {
                "action": "claim_public_pension",
                "program": "zz_pension",
                "person": "john",
                "at": {"year": early.meta.start_year + 71 - john_age},
            }
        )
        self.assertIn("claim_age_out_of_range", [f.code for f in validate_spec(late)])
        self.assertEqual(ZZ_PENSION.claim_ages(early_config()), (60.0, 70.0))


def early_config():
    from ..config.financial_config import FinancialConfig

    return FinancialConfig()
