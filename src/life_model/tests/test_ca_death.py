# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A death in Ontario: the final return, what a spouse takes over, and the Estate Administration Tax, by hand."""

import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml

from ..account.bank import BankAccount
from ..api import build
from ..countries import Jurisdiction
from ..countries.ca.config import CAConfigModel
from ..countries.ca.estate import estate_administration_tax
from ..countries.ca.facts import age_on_return
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return
from ..people.family import Family
from ..people.person import Person, Spending
from .test_ca_acb import BANK, fund, pools
from .test_ca_accounts import account
from .test_ca_payroll import employee

GOLDENS = Path(__file__).parent / "goldens" / "households"
LAW = CAConfigModel.load_defaults().for_year(2026).this_year


def household(*accounts, married: bool, housing=(), end: int = 2026, birth: str = "1960-06") -> dict:
    """Pat, who dies in June 2026 (a die event falls in the birthday's month), leaving ``accounts``, and Robin: Pat's spouse, or else the heir."""
    spec = employee(jobs=[], birth=birth, age=2025 - int(birth[:4]), accounts=[BANK, *accounts], housing=list(housing))
    (pat,) = spec["people"]
    savings = {**BANK, "id": "savings", "company": "Credit Union"}
    robin = {**pat, "id": "robin", "name": "Robin", "accounts": [savings], "housing": []}
    robin |= {"birth": "1962-03", "age": 63}
    spec["people"].append(robin)
    if married:
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["events"] = [{"action": "die", "person": "pat", "at": {"year": 2026}}]
    spec["meta"]["end_year"] = end
    spec["meta"]["accepted_warnings"] += ["opening_room_not_given", "fixed_growth", "unmarried_adults"]
    return spec


ESTATE = (
    account("rrsp", balance=100000),
    account("tfsa", balance=20000),
    fund("fund", 50000, 30000),
)


def ran(spec):
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    model.run()
    return model, model.household.people["pat"], model.household.people["robin"]


def final_return(person, year: int = 2026):
    return person.profile("CA").returns[year]


class TestTheTax(unittest.TestCase):
    def test_estate_administration_tax(self):
        # 15 for each 1,000, or part of one, above 50,000.
        for value, expected in ((50000, 0), (50001, 15), (270000, 3300), (270000.01, 3315)):
            with self.subTest(value=value):
                self.assertAlmostEqual(estate_administration_tax(value, LAW.death), expected, places=6)

    def test_losses_reduce_any_income_on_a_final_return(self):
        facts = {"age": 60, "other_income": 50000, "capital_gains": -10000, "capital_losses_carried": 4000}
        living = federal_return(T1Facts(**facts), SINGLE, LAW.federal)
        self.assertAlmostEqual(living.taxable_income, 50000, places=6)
        # Half of 14,000.
        final = federal_return(T1Facts(**facts, final=True), SINGLE, LAW.federal)
        self.assertAlmostEqual(final.taxable_income, 43000, places=6)


class TestAnHeir(unittest.TestCase):
    def test_everything_is_taxed_on_the_final_return(self):
        _, pat, robin = ran(household(*ESTATE, married=False))
        lines = final_return(pat).detail.lines
        self.assertAlmostEqual(lines["T1:12900"], 100000, places=6)
        self.assertAlmostEqual(lines["T1:12700"], 10000, places=6)  # half of 50,000 - 30,000
        self.assertAlmostEqual(lines["T1:15000"], 110000, places=6)
        self.assertEqual(final_return(robin).total, 0)

    def test_the_heir_has_the_cash_the_plans_and_the_new_cost(self):
        model, pat, robin = ran(household(*ESTATE, married=False))
        held = model.household.items["fund"]
        self.assertIs(held.person, robin)
        self.assertAlmostEqual(pools(model, "robin").cost(held), 50000, places=6)
        self.assertEqual([one for one in robin.model.registries.accounts_by_kind.get_all_items(robin)], [])
        # Two banks of 100,000, the RRSP and the TFSA; Pat's five months of spending come out of the estate first, so it
        # is worth 260,000 and pays 210 x 15 = 3,150. Robin spends 24,000 in the year, and settles the final return.
        cash = sum(bank.balance for bank in robin.bank_accounts)
        expected = 200000 - 10000 - 24000 + 120000 - 3150 - final_return(pat).total
        self.assertAlmostEqual(cash, expected, delta=0.05)

    def test_a_holding_in_another_currency_is_valued_in_cad(self):
        spec = household(fund("fund", 50000, 30000, currency="USD"), married=False)
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
        model, pat, _ = ran(spec)
        # Half of 20,000 x 1.37, and a cost of 50,000 x 1.37.
        self.assertAlmostEqual(final_return(pat).detail.lines["T1:12700"], 13700, places=6)
        self.assertAlmostEqual(pools(model, "robin").cost(model.household.items["fund"]), 68500, places=6)

    def test_a_home_is_exempt_and_passes_at_its_value(self):
        model, pat, _ = ran(household(married=False, housing=[house("house", 500000, 300000)]))
        self.assertEqual(final_return(pat).detail.lines["T1:15000"], 0)
        self.assertAlmostEqual(model.household.items["house"].cost_basis, 500000, places=6)


def alone(*accounts, **options):
    """Pat of :func:`household`, with nobody to inherit."""
    spec = household(*accounts, married=False, **options)
    del spec["people"][1]
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    return model, model.household.people["pat"]


def house(key: str, value: float, cost: float) -> dict:
    home = {"kind": "home", "id": key, "purchase_price": cost, "current_value": value, "purchase_year": 2016}
    return {**home, "value_growth_pct": 0, "expenses": {"property_tax_pct": 0, "insurance_pct": 0}}


class TestNoOneToInherit(unittest.TestCase):
    """The last return is figured at the death, and the estate pays it."""

    def test_the_return_is_the_one_an_heir_would_settle(self):
        """Pat of the golden ``ca_final_return_2026``, without Robin."""
        spec = yaml.safe_load((GOLDENS / "ca_final_return_2026" / "spec.yaml").read_text(encoding="utf-8"))
        del spec["people"][1]
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        result = model.run()
        lines = final_return(model.household.people["pat"]).detail.lines
        self.assertAlmostEqual(lines["T1:12900"], 60000, places=6)
        self.assertAlmostEqual(lines["T1:12700"], 10000, places=6)
        self.assertAlmostEqual(lines["T1:43500"], 11440.42, delta=0.01)
        # The bank's 90,000, the RRSP, the TFSA and the fund, less the tax. There is no Estate Administration Tax.
        entries = model.ledger.entries
        self.assertAlmostEqual(
            sum(e.amount for e in entries if e.sink == "dissolved estate"), 220000 - 11440.42, delta=0.01
        )
        self.assertTrue(all(record.ok for record in result.conservation()))

    def test_a_tfsa_is_not_taxed(self):
        model, pat = alone(account("tfsa", balance=20000))
        model.run()
        self.assertEqual(final_return(pat).detail.lines["T1:15000"], 0)

    def test_a_rrif_is_income(self):
        model, pat = alone(account("rrif", balance=50000), birth="1950-06")
        model.run()
        lines = final_return(pat).detail.lines
        self.assertAlmostEqual(lines["T1:15000"], 50000, places=6)

    def test_a_holding_in_another_currency_is_valued_in_cad(self):
        spec = household(fund("fund", 50000, 30000, currency="USD"), married=False)
        del spec["people"][1]
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        lines = final_return(model.household.people["pat"]).detail.lines
        self.assertAlmostEqual(lines["T1:12700"], 13700, places=6)

    def test_the_exemption_covers_one_home(self):
        # Both owned for the 11 years from 2016. The first (by id) takes ten of them, and one more is given: exempt in
        # full. The second has the one left and the one given: 2/11 of 198,000 is exempt, and half of 162,000 is taxed.
        model, pat = alone(housing=[house("a", 520000, 300000), house("b", 498000, 300000)])
        model.run()
        self.assertAlmostEqual(final_return(pat).detail.lines["T1:12700"], 81000, places=6)

    def test_a_spouse_who_died_the_same_year(self):
        """Pat's plan and fund passed to Robin untaxed in June, and are taxed on Robin's last return in September."""
        spec = household(*ESTATE, married=True)
        spec["events"].append({"action": "die", "person": "robin", "at": {"year": 2026, "month": 9}})
        _, pat, robin = ran(spec)
        self.assertEqual(final_return(pat).detail.lines["T1:15000"], 0)
        self.assertAlmostEqual(final_return(robin).detail.lines["T1:15000"], 110000, places=6)

    def test_an_account_named_for_somebody_is_taxed_once(self):
        """The RRSP is paid to Lee, of another family, and is income of Pat's return; so is the gain on the fund."""
        model, pat = alone(*ESTATE)
        lee = Person(Family(model), "Lee", 40, 100, Spending(model, 0), jurisdiction=Jurisdiction("CA", "ON"))
        cash = BankAccount(lee, company="Bank", balance=0, interest_pct=0)
        model.household.items["rrsp"].beneficiary = lee
        model.run()
        self.assertAlmostEqual(cash.balance + lee.cash, 100000, places=2)
        lines = final_return(pat).detail.lines
        self.assertAlmostEqual(lines["T1:12900"], 100000, places=6)
        self.assertAlmostEqual(lines["T1:12700"], 10000, places=6)


class TestOneSecurityInTwoAccounts(unittest.TestCase):
    """Worth 50,000 and 10,000, of a security that cost 39,000: a gain of 21,000."""

    HELD = (fund("a", 50000, 30000, security="XYZ"), fund("b", 10000, 9000, security="XYZ"))

    def cost(self, model, *keys) -> float:
        return sum(pools(model, "robin").cost(model.household.items[key]) for key in keys)

    def test_to_an_heir(self):
        model, pat, _ = ran(household(*self.HELD, married=False))
        self.assertAlmostEqual(final_return(pat).detail.lines["T1:12700"], 10500, places=6)
        self.assertAlmostEqual(self.cost(model, "a", "b"), 60000, places=6)

    def test_to_an_heir_who_holds_it(self):
        spec = household(*self.HELD, married=False)
        spec["people"][1]["accounts"].append(fund("theirs", 10000, 4000, security="XYZ"))
        model, _, _ = ran(spec)
        self.assertAlmostEqual(self.cost(model, "a", "b", "theirs"), 64000, places=6)

    def test_to_a_spouse(self):
        model, pat, _ = ran(household(*self.HELD, married=True))
        self.assertEqual(final_return(pat).detail.lines["T1:15000"], 0)
        self.assertAlmostEqual(self.cost(model, "a", "b"), 39000, places=6)

    def test_to_nobody(self):
        model, pat = alone(*self.HELD)
        model.run()
        self.assertAlmostEqual(final_return(pat).detail.lines["T1:12700"], 10500, places=6)


class TestASpouse(unittest.TestCase):
    def test_nothing_is_taxed_and_the_cost_passes(self):
        model, pat, robin = ran(household(*ESTATE, married=True))
        self.assertEqual(final_return(pat).detail.lines["T1:15000"], 0)
        self.assertAlmostEqual(pools(model, "robin").cost(model.household.items["fund"]), 30000, places=6)
        for key in ("rrsp", "tfsa"):
            self.assertIs(model.household.items[key].person, robin)
        self.assertAlmostEqual(model.household.items["rrsp"].balance, 100000, places=6)

    def test_a_pooled_security_joins_the_spouses_pool(self):
        spec = household(fund("fund", 50000, 30000, security="XYZ"), married=True)
        spec["people"][1]["accounts"].append(fund("theirs", 10000, 9000, security="XYZ"))
        model, _, _ = ran(spec)
        found = pools(model, "robin")
        total = sum(found.cost(model.household.items[key]) for key in ("fund", "theirs"))
        self.assertAlmostEqual(total, 39000, places=6)

    def test_the_couples_returns_are_settled_together(self):
        """The spouse amount and the pension split, for the months of marriage."""
        rrif = account("rrif", balance=120000)
        # Robin, 66, draws 120,000 / 25 = 4,800 at 65 on January 1. Pat dies in June: half of 4,800 x 6 / 12 may move.
        spec = household(married=True)
        spec["people"][1] |= {"birth": "1960-03", "age": 65}
        spec["people"][1]["accounts"].append(rrif)
        spec["tax_elections"] = [{"election": "pension_split", "person": "robin", "share": 50}]
        _, pat, robin = ran(spec)
        self.assertAlmostEqual(final_return(pat).detail.lines["T1:11600"], 1200, places=6)
        self.assertAlmostEqual(final_return(robin).detail.lines["T1:21000"], 1200, places=6)

    def test_the_age_is_the_one_at_death(self):
        # Born in September 1961 and dead in June 2026: 64, though the year would have made them 65.
        person = SimpleNamespace(age=64, death_period=(2026, 6), age_in=lambda year: year - 1961)
        self.assertEqual(age_on_return(person, 2026), 64)
        person.death_period = None
        self.assertEqual(age_on_return(person, 2026), 65)

    def test_a_later_year_runs(self):
        _, _, robin = ran(household(*ESTATE, married=True, end=2028))
        self.assertIn(2028, robin.profile("CA").returns)


if __name__ == "__main__":
    unittest.main()
