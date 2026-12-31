# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Fields the spec keeps on what they describe: separate returns as an election, a business among the jobs, the
household's estimated payments, a spouse who died, earlier residence, a job's stock purchase plan, a mortgage's
insurance and each kind of policy's own fields."""

import copy
import unittest
import warnings

from pydantic import ValidationError

from .. import api
from ..countries.us.tax.federal import FilingStatus
from ..spec import build_household, dumps, spec_from_model, validate_spec
from ..spec.builder import canonical
from ..spec.schema import ContributionPlan
from .spec_helpers import fixture_config, minimal, spec_of

BUSINESS = {"kind": "self_employed", "id": "shop", "business": "Alex Shop", "net_profit_annual": 50000}


def couple(*elections: dict, **alex) -> dict:
    data = minimal(**alex)
    bo = copy.deepcopy(minimal()["people"][0])
    bo.update(id="bo", name="Bo")
    bo["jobs"][0]["id"] = "bo_job"
    data["people"].append(bo)
    data["relationships"] = {"marriages": [{"spouses": ["alex", "bo"]}]}
    data["tax_elections"] = [{"election": "married_filing_separately", **election} for election in elections]
    return data


def build(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        built = build_household(spec_of(data), config=fixture_config())
    built.model.checks = "strict"
    return built


def codes(data) -> list[tuple[str, str]]:
    return [(f.code, f.path) for f in validate_spec(data, config=fixture_config())]


def statuses(model) -> dict[int, list[str]]:
    years = range(model.start_year, model.end_year + 1)
    return {year: sorted(r.filing_status for r in model.tax_returns.for_year(year)) for year in years}


JOINT, SEPARATE = ["MARRIED_FILING_JOINTLY"], ["MARRIED_FILING_SEPARATELY"] * 2


class TestSeparateReturns(unittest.TestCase):
    def test_a_couple_files_separately_only_in_the_years_elected(self):
        for person in ("alex", "bo"):
            with self.subTest(person=person):
                model = build(couple({"person": person, "from": 2027, "until": 2028})).model
                model.run()
                self.assertEqual(
                    statuses(model), {2026: JOINT, 2027: SEPARATE, 2028: SEPARATE, 2029: JOINT, 2030: JOINT}
                )

    def test_a_household_resumed_midway_keeps_the_election(self):
        data = couple({"person": "bo", "from": 2028})
        whole, first = build(data).model, build(data).model
        whole.run()
        first.step_year()
        resumed_spec = spec_from_model(first)
        (election,) = resumed_spec.tax_elections
        self.assertEqual((election.person, election.from_, election.until), ("bo", 2028, None))
        resumed = build(resumed_spec.model_dump(mode="json", by_alias=True, exclude_none=True)).model
        resumed.run()
        self.assertEqual(statuses(resumed), {year: s for year, s in statuses(whole).items() if year > 2026})

    def test_the_election_holds_in_the_year_either_spouse_dies(self):
        for person in ("alex", "bo"):
            with self.subTest(elected_by=person):
                data = couple({"person": person}, mortality="fixed_age", death_age=42)  # Alex dies in 2028
                model = build(data).model
                model.run()
                self.assertIn("MARRIED_FILING_SEPARATELY", statuses(model)[2028])
                self.assertNotIn("MARRIED_FILING_JOINTLY", statuses(model)[2028])
                self.assertEqual(statuses(model)[2029], ["SINGLE"])

    def test_it_applies_to_a_marriage_during_the_run(self):
        data = couple({"person": "alex"})
        data["relationships"] = {}
        data["events"] = [{"action": "marry", "person": "alex", "spouse": "bo", "at": {"year": 2028}}]
        model = build(data).model
        model.run()
        self.assertEqual((statuses(model)[2027], statuses(model)[2028]), (["SINGLE"] * 2, SEPARATE))
        self.assertNotIn("election_without_marriage", [code for code, _ in codes(data)])

    def test_a_status_set_in_python_extracts_as_the_election(self):
        built = build(couple())
        for person in built.people.values():
            person.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        elections = spec_from_model(built.model).tax_elections
        self.assertEqual({e.election for e in elections}, {"married_filing_separately"})

    def test_an_election_by_someone_who_never_marries_is_warned(self):
        data = minimal()
        data["tax_elections"] = [{"election": "married_filing_separately", "person": "alex"}]
        self.assertIn(("election_without_marriage", "tax_elections[0]"), codes(data))
        self.assertNotIn("election_without_marriage", [code for code, _ in codes(couple({"person": "bo"}))])


class TestABusinessIsAJob(unittest.TestCase):
    def test_it_is_built_beside_the_jobs_and_reads_back(self):
        account = {"kind": "401k", "id": "solo", "job": "shop", "pretax_balance": 10}
        data = minimal(jobs=[BUSINESS, *minimal()["people"][0]["jobs"]])
        data["people"][0]["accounts"].append(account)
        spec = spec_of(data)
        self.assertEqual([k for k, _ in spec.people[0].wage_jobs], [1])
        self.assertEqual((spec.people[0].business[0], spec.people[0].business[1].id), (0, "shop"))
        built = build(data)
        self.assertEqual([job.self_employed for job in built.people["alex"].jobs].count(True), 1)
        self.assertEqual(built.items["solo"].job.company, "Alex Shop")
        self.assertEqual(dumps(spec_from_model(built.model)), dumps(canonical(spec)))
        built.model.run()

    def test_a_person_has_at_most_one(self):
        with self.assertRaises(ValidationError):
            spec_of(minimal(jobs=[BUSINESS, {**BUSINESS, "id": "second"}]))

    def test_change_job_cannot_name_it(self):
        data = minimal(jobs=[BUSINESS])
        data["events"] = [
            {"action": "change_job", "person": "alex", "at": {"year": 2028}, "job": "shop", "salary_annual": 5}
        ]
        errors = [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
        self.assertTrue(any("business of the person's own" in f.message for f in errors), errors)

    def test_a_mistake_in_a_job_is_named_by_its_path_in_the_file(self):
        data = minimal(jobs=[{"company": "Co", "salary_annual": 1, "salry": 2}, {**BUSINESS, "salary_annual": 2}])
        paths = [f.path for f in validate_spec(data)]
        self.assertIn("people[0].jobs[0].salry", paths)
        self.assertIn("people[0].jobs[1].salary_annual", paths)

    def test_a_job_takes_a_country_and_a_currency(self):
        job = spec_of(minimal(jobs=[{"company": "Co", "salary_annual": 1, "country": "CA"}])).people[0].jobs[0]
        self.assertEqual((job.country, job.currency), ("CA", None))


class TestTheHouseholdsRecords(unittest.TestCase):
    def test_estimated_payments_name_who_pays(self):
        data = couple()
        data["estimated_payments"] = [
            {"person": "bo", "quarterly": 500},
            {"person": "alex", "policy": "safe_harbor"},
        ]
        data["people"][0]["tax_history"] = {"us": {"returns": [{"year": 2025, "tax": 9000}]}}
        built = build(data)
        self.assertEqual(built.people["alex"].estimated_payments.policy, "safe_harbor")
        self.assertEqual(dumps(spec_from_model(built.model)), dumps(canonical(spec_of(data))))
        changed = spec_of(api.set_path(data, "estimated_payments[bo].quarterly", 700))
        self.assertEqual({p.person: p.quarterly for p in changed.estimated_payments}["bo"], 700)

    def test_each_record_is_one_persons_of_the_household(self):
        data = minimal()
        data["estimated_payments"] = [{"person": who, "quarterly": 1} for who in ("alex", "alex", "nobody")]
        data["relationships"] = {"widowed": [{"person": who, "year": 2024} for who in ("alex", "alex", "nobody")]}
        found = codes(data)
        for where in ("estimated_payments", "relationships.widowed"):
            self.assertIn(("duplicate_entry", f"{where}[1]"), found)
            self.assertIn(("unknown_reference", f"{where}[2].person"), found)

    def test_a_spouse_who_died_before_the_run(self):
        data = minimal(children=[{"name": "Kit", "birth_year": 2016}])
        data["relationships"] = {"widowed": [{"person": "alex", "year": 2025}]}
        built = build(data)
        self.assertEqual(dumps(spec_from_model(built.model)), dumps(canonical(spec_of(data))))
        built.model.run()
        self.assertEqual(statuses(built.model)[2027], ["QUALIFYING_SURVIVING_SPOUSE"])
        self.assertEqual(statuses(built.model)[2028], ["HEAD_OF_HOUSEHOLD"])

    def test_earlier_residence(self):
        data = minimal(prior_residence=[{"country": "CA", "years": 12}])
        self.assertEqual(dumps(spec_from_model(build(data).model)), dumps(canonical(spec_of(data))))
        with self.assertRaisesRegex(ValidationError, "two entries for one country"):
            spec_of(minimal(prior_residence=[{"country": "CA", "years": 1}, {"country": "CA", "years": 2}]))
        found = codes(minimal(prior_residence=[{"country": "QQ", "years": 60}]))
        self.assertIn(("unknown_country", "people[0].prior_residence[0].country"), found)
        self.assertIn(("prior_residence_too_long", "people[0].prior_residence"), found)


class TestOnWhatTheyDescribe(unittest.TestCase):
    def test_a_match_percent_set_in_python_extracts_as_tiers(self):
        data = minimal()
        data["people"][0]["accounts"].append({"kind": "401k", "id": "plan", "job": "job", "pretax_contrib_pct": 10})
        built = build(data)
        built.items["plan"].company_match_percent = 50
        account = next(a for a in spec_from_model(built.model).people[0].accounts if a.kind == "401k")
        self.assertEqual([(t.match_pct, t.up_to_pay_pct) for t in account.match_tiers], [(50, 100)])
        self.assertEqual(built.items["plan"].match.on(1000, 100000), 500)

    def test_a_refinanced_mortgage_stays_without_insurance(self):
        home = {"kind": "home", "id": "house", "purchase_price": 400000, "expenses": {"property_tax_pct": 1}}
        loan = {"original_amount": 390000, "rate_pct": 6, "term_years": 30, "pmi": False}
        data = minimal(housing=[{**home, "mortgage": loan}])
        data["people"][0]["accounts"][0]["balance"] = 500000
        data["events"] = [
            {
                "action": "refinance",
                "person": "alex",
                "at": {"year": 2027},
                "debt": "house",
                "rate_pct": 4,
                "term_years": 30,
            }
        ]
        built = build(data)
        built.model.run()
        house = built.items["house"]
        self.assertEqual((house.mortgage.yearly_interest_rate, house.pmi_active()), (4, False))

    def test_a_stock_purchase_plan_needs_no_stock_plan(self):
        data = minimal()
        job = data["people"][0]["jobs"][0]
        job["espp"] = {"contribution_pct": 5, "lookback": True}
        built = build(data)
        self.assertEqual(dumps(spec_from_model(built.model)), dumps(canonical(spec_of(data))))
        built.model.run()
        job["espp"] = {"contribution_pct": 0}
        with self.assertRaises(ValidationError):
            spec_of(data)

    def test_mortgage_insurance_is_the_mortgages(self):
        home = {"kind": "home", "id": "house", "purchase_price": 400000, "expenses": {"property_tax_pct": 1}}
        loan = {"original_amount": 390000, "rate_pct": 6, "term_years": 30, "pmi_monthly": 120}
        data = minimal(housing=[{**home, "mortgage": loan}])
        built = build(data)
        self.assertEqual(built.items["house"].mortgage.pmi_monthly, 120)
        self.assertEqual(dumps(spec_from_model(built.model)), dumps(canonical(spec_of(data))))
        with self.assertRaises(ValidationError):
            spec_of(minimal(housing=[{**home, "pmi": True}]))

    def test_a_policy_takes_only_its_own_kinds_fields(self):
        policy = {"premium_annual": 900, "coverage_amount": 1000}
        own = {"health": {"oop_max_annual": 5000}, "disability": {"benefit_pct": 60}, "ltc": {"benefit_growth_pct": 3}}
        for kind in (*own, "auto"):
            for owner, fields in own.items():
                with self.subTest(kind=kind, fields=owner):
                    data = minimal(insurance=[{"kind": kind, **policy, **fields}])
                    if kind == owner:
                        self.assertEqual(spec_of(data).people[0].insurance[0].kind, kind)
                    else:
                        with self.assertRaises(ValidationError):
                            spec_of(data)


class TestABusinessContributesToAPlan(unittest.TestCase):
    """``contribution_plans[].profit_pct``: what the person's business puts in its owner's plan."""

    def _data(self, *accounts, plans, jobs=None):
        jobs = [BUSINESS] if jobs is None else jobs
        return couple(jobs=jobs, accounts=[{"kind": "bank", "balance": 50000}, *accounts], contribution_plans=plans)

    def test_it_goes_to_a_sep_or_the_solo_401k(self):
        for kind, fields in (("traditional_ira", {"balance": 0}), ("401k", {"job": "shop"})):
            with self.subTest(kind=kind):
                plan = {"account": "plan", "profit_pct": 20}
                built = build(self._data({"kind": kind, "id": "plan", **fields}, plans=[plan]))
                (job,) = built.people["alex"].jobs
                account = built.items["plan"]
                self.assertIs(account, job.pay.sep_account if kind == "traditional_ira" else job.retirement_account)
                (extracted,) = spec_from_model(built.model).person("alex").contribution_plans
                self.assertEqual((extracted.account, extracted.profit_pct), ("plan", 20))
                built.model.step_year()
                self.assertGreater(account.balance if kind == "traditional_ira" else account.pretax_balance, 7000)

    def test_a_plan_no_business_can_have_is_refused(self):
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 0}
        solo = {"kind": "401k", "id": "solo", "job": "shop"}
        roth = {"kind": "roth_ira", "id": "roth", "balance": 0}
        employed = [{"id": "shop", "company": "C", "salary_annual": 50000}]
        for data, path in (
            (self._data(ira, solo, plans=[{"account": "ira", "profit_pct": 20}]), "contribution_plans[0].account"),
            (self._data(roth, plans=[{"account": "roth", "profit_pct": 20}]), "contribution_plans[0].account"),
            (self._data(ira, plans=[{"account": "ira", "profit_pct": 26}]), "contribution_plans[0].profit_pct"),
            (self._data(ira, plans=[{"account": "ira", "profit_pct": 5}] * 2), "contribution_plans[1].profit_pct"),
            (
                self._data(ira, plans=[{"account": "ira", "profit_pct": 5}], jobs=employed),
                "contribution_plans[0].profit_pct",
            ),
        ):
            with self.subTest(path=path, data=data["people"][0]["contribution_plans"]):
                self.assertIn(f"people[0].{path}", [f.path for f in validate_spec(data) if f.level == "error"])

    def test_it_takes_no_other_amount_or_dates(self):
        for extra in ({"pay_pct": 5}, {"start": 2027}, {"source": "payroll"}):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "exactly one of|leave out"):
                ContributionPlan(account="ira", profit_pct=5, **extra)


class TestAMoveIsOnlyAMove(unittest.TestCase):
    def test_a_move_needs_somewhere_to_go(self):
        data = couple()
        data["events"] = [{"action": "move", "person": "alex", "at": {"year": 2027}}]
        self.assertIn(("move_without_destination", "events[0]"), codes(data))

    def test_a_rental_starts_and_ends_by_its_own_events(self):
        data = couple()
        flat = {"kind": "rental", "id": "flat", "rent_monthly": 1000}
        data["events"] = [
            {"id": "in", "action": "start_rental", "person": "alex", "at": {"year": 2027}, "rental": flat},
            {"id": "out", "action": "end_rental", "person": "alex", "at": {"year": 2028}, "rental": "flat"},
        ]
        built = build(data)
        alex = built.people["alex"]
        rents = []
        for _ in range(3):
            built.model.step_year()
            rents.append(len(alex.apartments))
        self.assertEqual(rents, [0, 1, 0])
        data["events"][1]["rental"] = "nope"
        self.assertIn("events[1].rental", [f.path for f in validate_spec(data) if f.level == "error"])


if __name__ == "__main__":
    unittest.main()
