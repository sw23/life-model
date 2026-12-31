# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A death in Ontario: the final return, what a spouse takes over, and the Estate Administration Tax, by hand."""

import copy
import itertools
import random
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

from ..account.bank import BankAccount
from ..api import build
from ..countries import Jurisdiction
from ..countries.ca.accounts import convert
from ..countries.ca.config import CAConfigModel
from ..countries.ca.estate import estate_administration_tax
from ..countries.ca.facts import age_on_return
from ..countries.ca.property import designate_years
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return
from ..housing.home import Home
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


class TestARRIF(unittest.TestCase):
    """A RRIF at a death: its value is other income, and what a surviving spouse is paid from it is pension income."""

    def survivor(self, kind: str, *, own: bool = False):
        """Pat, who dies in June 2026 and leaves a plan of 1,000,000, and Robin, who is 61 that year."""
        spec = household(account(kind, balance=1000000), married=True, end=2027, birth="1953-06")
        spec["people"][1] |= {"birth": "1965-03", "age": 60}
        if own:
            spec["people"][1]["accounts"].append({**account("rrif", balance=600000), "id": "own"})
        return ran(spec)

    def test_the_minimum_stays_on_the_first_annuitants_age(self):
        """Pat, born in June 1960, dies in June 2026 with a RRIF of 100,000. Regulation 7308(4) goes by the age Pat would have
        been on January 1: 65, 66 and 67."""
        for elections, minimums in (
            # 1/25 of 100,000, 1/24 of the 96,000 left, 1/23 of 92,000. (At Robin's age, 64, 2027 would be 1/26.)
            ((), (4000, 4000, 4000)),
            # Pat had chosen Robin's age, 63, 64 and 65: 1/27, 1/26 and 1/25, which take the same amount each year.
            (({"election": "rrif_spouse_age", "person": "pat"},), (100000 / 27,) * 3),
        ):
            for end, minimum in zip((2026, 2027, 2028), minimums, strict=True):
                with self.subTest(end=end, elected=bool(elections)):
                    spec = household(account("rrif", balance=100000), married=True, end=end)
                    model, _, robin = ran({**spec, "tax_elections": list(elections)})
                    taken_over = model.household.items["rrif"]
                    self.assertIs(taken_over.person, robin)
                    self.assertAlmostEqual(taken_over.minimum.amount, minimum, places=6)

    def test_a_second_spouse_goes_on_at_the_first_annuitants_age(self):
        # Robin marries Kim in 2027 and dies in March 2027: in 2028 the 92,000 left is over 90 - 67.
        spec = household(account("rrif", balance=100000), married=True, end=2028)
        kim = {**spec["people"][1], "id": "kim", "name": "Kim", "birth": "1970-03", "age": 55}
        kim["accounts"] = [{**kim["accounts"][0], "id": "kims", "company": "Third Bank"}]
        spec["people"].append(kim)
        spec["events"] += [
            {"action": "marry", "person": "robin", "spouse": "kim", "at": {"year": 2027, "month": 1}},
            {"action": "die", "person": "robin", "at": {"year": 2027}},
        ]
        model, _, _ = ran(spec)
        taken_over = model.household.items["rrif"]
        self.assertIs(taken_over.person, model.household.people["kim"])
        self.assertAlmostEqual(taken_over.minimum.amount, 4000, places=6)

    def test_a_surviving_spouses_payments_are_pension_income_before_65(self):
        # Robin is 61 in 2026 and 62 in 2027. The amount is the most of it, 2,000, in both years.
        _, _, robin = self.survivor("rrif")
        for year in (2026, 2027):
            with self.subTest(year=year):
                lines = final_return(robin, year).detail.lines
                self.assertAlmostEqual(lines["T1:31400"], 2000, places=6)
                self.assertNotIn("T1:13000", {line for line, amount in lines.items() if amount})
                self.assertGreater(lines["T1:11500"], 2000)

    def test_only_from_the_rrif_taken_over(self):
        # The payments of Robin's own RRIF are other income until 65: 600,000 / (90 - 60), the age on January 1, 2026.
        _, _, robin = self.survivor("rrif", own=True)
        lines = final_return(robin).detail.lines
        self.assertAlmostEqual(lines["T1:13000"], 20000, places=6)
        self.assertAlmostEqual(lines["T1:31400"], 2000, places=6)

    def test_not_from_an_rrsp_the_survivor_converts(self):
        spec = household(account("rrsp", balance=300000), married=True, end=2027, birth="1965-06")
        spec["people"][1] |= {"birth": "1965-03", "age": 60}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        while model.month != 9:
            model.step()
        convert(model.household.items["rrsp"], "rrif")
        model.run()
        robin = model.household.people["robin"]
        lines = final_return(robin, 2027).detail.lines
        self.assertGreater(lines["T1:13000"], 0)
        self.assertEqual(lines.get("T1:31400", 0), 0)

    def test_the_value_at_death_is_other_income(self):
        # 72 on January 1: 5.40% of 60,000 is 3,240, a twelfth a month: 810 for January to March. The other 59,190 is income
        # at the death, not pension income.
        model, pat = alone(account("rrif", balance=60000), birth="1953-03")
        model.run()
        lines = final_return(pat).detail.lines
        self.assertAlmostEqual(lines["T1:11500"], 810, places=6)
        self.assertAlmostEqual(lines["T1:13000"], 59190, places=6)
        self.assertAlmostEqual(lines["T1:31400"], 810, places=6)
        self.assertAlmostEqual(lines["T1:15000"], 60000, places=6)

    def test_an_rrsps_value_at_death_is_rrsp_income(self):
        model, pat = alone(account("rrsp", balance=60000), birth="1960-03")
        model.run()
        self.assertAlmostEqual(final_return(pat).detail.lines["T1:12900"], 60000, places=6)

    def test_the_value_at_death_is_not_split_with_the_spouse(self):
        # The RRIF goes to Kim by name. Only the payments of January to June, 6/12 of 5.40% of 400,000 = 10,800, can be split:
        # at most half.
        spec = household(account("rrif", balance=400000), married=True, birth="1953-06")
        kim = {**spec["people"][1], "id": "kim", "name": "Kim", "birth": "1990-03", "age": 35}
        kim["accounts"] = [{**BANK, "id": "kims", "company": "Third Bank"}]
        spec["people"].append(kim)
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.household.items["rrif"].beneficiary = model.household.people["kim"]
        model.run()
        lines = final_return(model.household.people["pat"]).detail.lines
        self.assertAlmostEqual(lines["T1:11500"], 10800, places=6)
        self.assertAlmostEqual(lines["T1:13000"], 389200, places=6)
        self.assertLessEqual(lines.get("T1:21000", 0), 5400 + 1e-6)
        self.assertGreater(lines["T1:21000"], 0)


def alone(*accounts, **options):
    """Pat of :func:`household`, with nobody to inherit."""
    spec = household(*accounts, married=False, **options)
    del spec["people"][1]
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    return model, model.household.people["pat"]


def house(key: str, value: float, cost: float, year: int = 2016) -> dict:
    home = {"kind": "home", "id": key, "purchase_price": cost, "current_value": value, "purchase_year": year}
    return {**home, "value_growth_pct": 0, "expenses": {"property_tax_pct": 0, "insurance_pct": 0}}


def line(home: str, balance: float) -> dict:
    """A line of credit on ``home`` with twice as much to draw."""
    return {"kind": "heloc", "id": "line", "home": home, "balance": balance, "rate_pct": 0, "credit_limit": 2 * balance}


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
        # The bank's 90,000, the RRSP, the TFSA and the fund, less the tax and 170 x 15 of Estate Administration Tax.
        entries = model.ledger.entries
        self.assertAlmostEqual(
            sum(e.amount for e in entries if e.sink == "dissolved estate"), 220000 - 11440.42 - 2550, delta=0.01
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


def by_brute_force(homes, taken) -> float:
    """The most gain any designation exempts: every free year to every home owned in it, or to none."""
    years = sorted(set().union(*(owned for owned, _ in homes)) - taken)
    choices = [[None, *(i for i, (owned, _) in enumerate(homes) if year in owned)] for year in years]
    return max(
        sum(gain * exempt_part(given.count(i), len(owned)) for i, (owned, gain) in enumerate(homes))
        for given in itertools.product(*choices)
    )


def exempt_part(designated: int, owned: int) -> float:
    """What the exemption covers of a gain: nothing without a year designated (S1-F3-C2, 2.13 and 2.17)."""
    return min(1.0, (1 + designated) / owned) if designated else 0.0


class TestTwoHomes(unittest.TestCase):
    """One home a year is the family's principal residence. At a death the years go where they exempt the most."""

    def taxed(self, *housing, events=(), heir: bool = False) -> float:
        """Pat's taxable capital gains on the last return, the same whichever home's id sorts first."""
        found = []
        for keys in ("ab", "ba"):
            homes = [{**one, "id": key} for key, one in zip(keys, housing, strict=True)]
            spec = household(married=False, housing=homes)
            if not heir:
                del spec["people"][1]
            spec["events"] += events
            model = build(yaml.safe_dump(spec), seed=1, checks="strict")
            model.run()
            found.append(final_return(model.household.people["pat"]).detail.lines["T1:12700"])
        self.assertAlmostEqual(found[0], found[1], places=6)
        return found[0]

    def test_the_exemption_covers_one_home(self):
        # Both owned for the 11 years from 2016. The one that gained 220,000 takes ten of them, and one more is given:
        # exempt in full. The other has the one left and the one given: 2/11 of 198,000 is exempt, and half of 162,000 is
        # taxed.
        homes = (house("", 520000, 300000), house("", 498000, 300000))
        for heir in (False, True):
            with self.subTest(heir=heir):
                self.assertAlmostEqual(self.taxed(*homes, heir=heir), 81000, places=6)

    def test_homes_owned_for_different_years(self):
        # The one owned for 11 years gained 220,000, or 20,000 a year; the one owned for the 21 from 2006 gained more,
        # 315,000, but 15,000 a year. The first takes 2016 to 2025 and is exempt in full. The second has 2006 to 2015 and
        # 2026: 12/21 is exempt, and half of 135,000 is taxed. (The other way round, half of 180,000 would be.)
        homes = (house("", 520000, 300000), house("", 615000, 300000, 2006))
        self.assertAlmostEqual(self.taxed(*homes), 67500, places=6)

    def test_years_an_earlier_sale_used(self):
        # A flat sold in February takes 2016 to 2025. Only 2026 is left in June: 2/11 of 220,000 is exempt and nothing of
        # the other home's gain, and half of 180,000 + 198,000 is taxed.
        sale = {"action": "sell_home", "person": "pat", "at": {"year": 2026, "month": 2}, "home": "flat"}
        found = []
        for keys in ("ab", "ba"):
            homes = [house(keys[0], 520000, 300000), house(keys[1], 498000, 300000), house("flat", 250000, 200000)]
            spec = household(married=False, housing=homes)
            del spec["people"][1]
            spec["events"].append({**sale, "selling_cost_pct": 0})
            model = build(yaml.safe_dump(spec), seed=1, checks="strict")
            model.run()
            found.append(final_return(model.household.people["pat"]).detail.lines["T1:12700"])
        for one in found:
            self.assertAlmostEqual(one, 189000, places=6)

    def test_the_first_year_of_a_home_exempts_the_most(self):
        # Only 2025 and 2026 are left. With one each, 2/11 of both gains is exempt: 40,000 and 36,000. (Both to the first
        # would exempt 3/11 of its gain, 60,000.)
        homes = [(range(2016, 2027), 220000.0), (range(2016, 2027), 198000.0)]
        given = designate_years(homes, range(2016, 2025))
        self.assertEqual([len(years) for years in given], [1, 1])

    def couple(self, *housing, sold=()) -> float:
        """The taxable gains on the return of Robin, who inherits Pat's homes in 2026 and dies in June 2027."""
        spec = household(married=True, housing=housing, end=2027)
        spec["events"] += [
            {
                "action": "sell_home",
                "person": "pat",
                "at": {"year": 2026, "month": 2},
                "home": key,
                "selling_cost_pct": 0,
            }
            for key in sold
        ]
        spec["events"].append({"action": "die", "person": "robin", "at": {"year": 2027, "month": 6}})
        _, pat, robin = ran(spec)
        self.assertEqual(final_return(pat).detail.lines["T1:15000"], 0)
        return final_return(robin, 2027).detail.lines["T1:12700"]

    def test_what_passes_to_a_spouse_uses_no_years(self):
        # Both owned for 12 years when Robin dies. 11 of them exempt the 240,000 gain, and 2/12 of the 120,000 is exempt.
        homes = (house("a", 420000, 300000), house("b", 540000, 300000))
        self.assertAlmostEqual(self.couple(*homes), 50000, places=6)

    def test_years_the_spouse_who_died_first_had_used(self):
        # Pat's sale took 2016 to 2025. 2026 and 2027 are left for the home Robin takes over: 3/12 of 120,000 is exempt.
        homes = (house("a", 420000, 300000), house("flat", 250000, 200000))
        self.assertAlmostEqual(self.couple(*homes, sold=["flat"]), 45000, places=6)

    def test_half_of_a_joint_home(self):
        # What counts is the decedent's share of the gain. (A joint home is taxed when the spouse lives abroad; here Pat is
        # given half of one.) Half of 300,000 is less than 200,000, so 2/11 of 150,000 is exempt, and half of the other
        # 122,727.27 is taxed.
        for joint, own in ("ab", "ba"):
            with self.subTest(joint=joint):
                model, pat = alone(housing=[house(joint, 600000, 300000), house(own, 500000, 300000)])
                shares = {id(model.household.items[joint]): 0.5}
                with mock.patch.object(Home, "share_of", lambda home, person, shares=shares: shares.get(id(home), 1.0)):
                    model.run()
                self.assertAlmostEqual(final_return(pat).detail.lines["T1:12700"], 61363.64, places=2)

    def test_no_other_designation_exempts_more(self):
        """Against every designation there is, for two and three homes owned up to 7 years, some years used before."""
        chance = random.Random(1)
        for case in range(300):
            homes = [
                (range(2026 - chance.randrange(7), 2027), chance.choice((0, chance.randrange(1, 400) * 1000)))
                for _ in range(chance.choice((2, 2, 3)))
            ]
            taken = {year for year in range(2020, 2027) if chance.random() < 0.2}
            given = designate_years(homes, taken)
            with self.subTest(case=case, homes=homes, taken=taken):
                used = [year for years in given for year in years]
                self.assertEqual(len(used), len(set(used)))
                self.assertFalse(taken & set(used))
                for (owned, _), years in zip(homes, given, strict=True):
                    self.assertLessEqual(years, set(owned))
                exempt = sum(
                    gain * exempt_part(len(years), len(owned))
                    for (owned, gain), years in zip(homes, given, strict=True)
                )
                self.assertAlmostEqual(exempt, by_brute_force(homes, taken), places=4)


class TestProbateWhenNobodyInherits(unittest.TestCase):
    """The Estate Administration Tax is the estate's, as beside an heir."""

    def charges(self, model) -> list:
        found = [e for e in model.ledger.entries if e.sink == "CA: Ontario Ministry of Finance"]
        self.assertEqual({(e.kind, e.cause) for e in found}, {("tax", "Estate Administration Tax on Pat's estate")})
        return found

    def test_it_is_the_one_beside_an_heir(self):
        # 90,000 in the bank after five months of spending, 100,000, 20,000 and 50,000: 210 x 15 = 3,150.
        beside, pat, _ = ran(household(*ESTATE, married=False))
        model, _ = alone(*ESTATE)
        result = model.run()
        for one in (beside, model):
            self.assertAlmostEqual(sum(e.amount for e in self.charges(one)), 3150, places=2)
        left = sum(e.amount for e in model.ledger.entries if e.sink == "dissolved estate")
        self.assertAlmostEqual(left, 260000 - 3150 - final_return(pat).total, places=2)
        self.assertTrue(all(record.ok for record in result.conservation()))

    def test_two_homes(self):
        """The golden ``ca_two_homes_2026``: 1,175 x 15, and the tax of the last return."""
        spec = yaml.safe_load((GOLDENS / "ca_two_homes_2026" / "spec.yaml").read_text(encoding="utf-8"))
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        self.assertAlmostEqual(sum(e.amount for e in self.charges(model)), 17625, places=2)
        left = sum(e.amount for e in model.ledger.entries if e.sink == "dissolved estate")
        self.assertAlmostEqual(left, 1225000 - 17625 - 10627.73, delta=0.01)

    def test_a_home_less_its_mortgage(self):
        # 90,000 + 500,000 - 200,000 - 50,000 = 340,000 (what is paid on a loan without interest leaves the total as it was).
        home = house("house", 500000, 300000)
        home["mortgage"] = {"balance": 200000, "original_amount": 200000, "rate_pct": 0, "remaining_months": 300}
        model, _ = alone(housing=[home])
        model.run()
        self.assertAlmostEqual(sum(e.amount for e in self.charges(model)), 5100, places=2)

    def test_a_home_less_what_is_owed_on_its_line_of_credit(self):
        # What is owed, not the limit: 90,000 + 500,000 - 100,000 = 490,000, so 440 x 15.
        spec = household(married=False, housing=[house("house", 500000, 300000)])
        for heir in (True, False):
            with self.subTest(heir=heir):
                self.assertAlmostEqual(self.charged(spec, line("house", 100000), heir=heir), 6600, places=2)

    def test_a_home_that_is_worth_less_than_its_debts(self):
        # 500,000 - 450,000 - 120,000 is less than nothing, and counts: 200,000 + 90,000 - 70,000 = 220,000, so 170 x 15.
        owned = house("house", 500000, 300000)
        owned["mortgage"] = {"balance": 450000, "original_amount": 450000, "rate_pct": 0, "remaining_months": 300}
        spec = household(fund("fund", 200000, 200000), married=False, housing=[owned])
        self.assertAlmostEqual(self.charged(spec, line("house", 120000), heir=False), 2550, places=2)

    def test_a_home_owned_with_the_spouse_is_not_counted_nor_its_line(self):
        # The bank only, less five months of both budgets: 80,000, so 30 x 15.
        spec = household(married=True, housing=[house("house", 500000, 300000)])
        self.assertAlmostEqual(self.charged(spec, line("house", 100000), heir=True), 450, places=2)

    def charged(self, spec, debt, *, heir: bool) -> float:
        spec = copy.deepcopy(spec)
        spec["people"][0]["debts"] = [debt]
        if not heir:
            del spec["people"][1]
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        return sum(e.amount for e in self.charges(model))

    def test_a_small_estate_pays_none(self):
        spec = household(married=False)
        del spec["people"][1]
        spec["people"][0]["accounts"][0] = {**BANK, "balance": 60000}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        self.assertFalse([e for e in model.ledger.entries if e.sink == "CA: Ontario Ministry of Finance"])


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
        spec["tax_elections"] = [{"election": "pension_split", "person": "robin", "share_pct": 50}]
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
