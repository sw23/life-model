# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Canadian household that is saved during a run (``spec_from_model``) keeps the adjusted cost base of its holdings (Income Tax
Act, s.47(1): the average cost of identical properties) and the age the minimum of a RRIF taken over from a spouse goes by
(s.146.3(1), "minimum amount", B; Income Tax Regulations, s.7308(4))."""

import unittest

import yaml

from ..api import build
from ..spec import dumps, loads, spec_from_model
from ..spec.validate import validate_spec
from .test_ca_acb import BANK, buy, fund, household, pools, sell
from .test_ca_accounts import account, built
from .test_ca_death import household as dying_household
from .test_ca_first_home import saver

#: Two lots of one fund: 100,000 that cost 10,000 and 100,000 that cost 100,000.
LOTS = [
    {"value": 100000, "cost_basis": 10000, "acquired_year": 2010, "acquired_month": 1},
    {"value": 100000, "cost_basis": 100000, "acquired_year": 2020, "acquired_month": 1},
]


def errors(spec) -> list:
    return [(one.path, one.code) for one in validate_spec(spec) if one.level == "error"]


def saved(model):
    """``model`` as a saved file gives it back."""
    spec = loads(dumps(spec_from_model(model)))
    assert errors(spec) == [], errors(spec)
    return spec


def until(model, year: int, month: int = 1):
    while not model.is_finished and (model.year, model.month) < (year, month):
        model.step()
    return model


def line(model, name: str, year: int, who: str = "pat") -> float:
    return model.household.people[who].profile("CA").returns[year].detail.lines.get(name, 0.0)


def seller(*accounts, end: int = 2028) -> str:
    """Pat, who lives on sales of ``accounts``, as YAML."""
    spec = saver(*accounts, end=end, birth="1970-03")
    spec["people"][0]["accounts"][0] = {**BANK, "balance": 1000}
    spec["people"][0]["spending"]["amount_annual"] = 60000
    return yaml.safe_dump(spec)


class TestTheAdjustedCostBase(unittest.TestCase):
    def test_the_gains_go_on_from_the_pool(self):
        """59,000 of 200,000 is sold in 2026: the pool of 110,000 keeps 77,550 for the 141,000 left, though the lots left cost
        4,100 and 100,000 (the first lot is sold first)."""
        text = seller(fund("fund", 0, 0) | {"lots": LOTS})
        straight = until(build(text, seed=1), 2029)
        for last in ((2027, 1), (2026, 8), (2027, 7), (2028, 1)):
            with self.subTest(saved_in=last):
                spec = saved(until(build(text, seed=1), *last))
                (held,) = [one for one in spec.people[0].accounts if one.kind == "brokerage"]
                if last == (2027, 1):
                    self.assertAlmostEqual(held.canada.adjusted_cost_base, 77550, places=6)
                    self.assertEqual([round(lot.cost_basis, 6) for lot in held.lots], [4100, 100000])
                after = until(build(spec, seed=1), 2029)
                held = built(after, "fund")
                self.assertAlmostEqual(pools(after).cost(held) / held.balance, 0.55, places=6)
                # (A save part-way through a year starts that year's return, and the benefits it sets, again: its later sales
                # are of other amounts.)
                for year in range(last[0], 2029) if last[1] == 1 else ():
                    self.assertAlmostEqual(line(after, "T1:12700", year), line(straight, "T1:12700", year), places=2)

    def test_a_pool_that_is_the_cost_of_the_lots_is_not_written(self):
        spec = saved(until(build(seller(fund("fund", 200000, 110000)), seed=1), 2027))
        self.assertIsNone(spec.people[0].accounts[1].canada)

    def test_accounts_of_one_security(self):
        model = household(fund("a", 10000, 4000, security="XYZ"), fund("b", 10000, 8000, security="XYZ"))
        model.step()
        sell(model, "b", 5000)  # 9,000 is left for the 15,000: 6,000 for a, 3,000 for b
        spec = saved(model)
        given = {one.id: one.canada.adjusted_cost_base for one in spec.people[0].accounts if one.kind == "brokerage"}
        self.assertAlmostEqual(given["a"], 6000, places=6)
        self.assertAlmostEqual(given["b"], 3000, places=6)
        after = build(spec, seed=1)
        self.assertAlmostEqual(sum(pools(after).cost(built(after, key)) for key in ("a", "b")), 9000, places=6)

    def test_a_denied_loss_stays_in_the_cost_of_a_joint_account(self):
        model = household(fund("fund", 10000, 15000, joint=True), spouse=(fund("small", 100, 100),))
        model.step()
        sell(model, "fund", 4000)
        buy(model, "fund", 1000)  # 9,000 + 1,000 and the 500 denied
        after = build(saved(model), seed=1)
        self.assertAlmostEqual(pools(after).cost(built(after, "fund")), 10500, places=6)

    def test_a_holding_in_another_currency(self):
        """10,000 USD that cost 5,000 when a dollar was 1.30, so 6,500. A dollar is more by the time it is saved."""
        spec = saver(fund("fund", 10000, 5000, currency="USD"), end=2028)
        rates = {"mode": "path", "rate": 1.3, "paths": {2026: 1.3, 2027: 1.4, 2028: 1.4}}
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": rates}}}
        model = until(build(yaml.safe_dump(spec), seed=1), 2027)
        self.assertGreater(model.fx.convert(1, "USD", "CAD"), 1.35)
        self.assertAlmostEqual(pools(model).cost(built(model, "fund")), 6500, places=6)
        after = build(saved(model), seed=1)
        self.assertAlmostEqual(pools(after).cost(built(after, "fund")), 6500, places=6)

    def test_it_can_be_given_beside_the_lots(self):
        """An adjusted cost base of 120,000 for a fund of 200,000 whose lots cost 110,000: 50,000 sold has a gain of 20,000."""
        model = household(fund("fund", 0, 0, canada={"adjusted_cost_base": 120000}) | {"lots": LOTS})
        model.step()
        sell(model, "fund", 50000)
        self.assertAlmostEqual(line(until(model, 2027), "T1:12700", 2026), 10000, places=6)

    def test_it_can_be_given_for_an_account_opened_in_the_run(self):
        """The same fund as at the start, brought in in February."""
        fields = fund("fund", 0, 0, canada={"adjusted_cost_base": 120000}) | {"lots": LOTS}
        opening = {"action": "add_account", "person": "pat", "at": {"year": 2026, "month": 2}, "account": fields}
        model = until(build(yaml.safe_dump(saver(events=[opening])), seed=1), 2026, 3)
        self.assertAlmostEqual(pools(model).cost(built(model, "fund")), 120000, places=6)
        sell(model, "fund", 50000)
        self.assertAlmostEqual(line(until(model, 2027), "T1:12700", 2026), 10000, places=6)

    def test_an_account_opened_in_the_run_of_a_security_held_already(self):
        """10,000 that cost 4,000, sold from in January, and 10,000 that cost 8,000, or 9,000 by the figure given."""
        for given, cost in ((None, 8000), ({"adjusted_cost_base": 9000}, 9000)):
            with self.subTest(given=given):
                later = fund("b", 10000, 8000, security="XYZ", canada=given)
                opening = {"action": "add_account", "person": "pat", "at": {"year": 2026, "month": 3}, "account": later}
                spec = saver(fund("a", 10000, 4000, security="XYZ"), events=[opening], end=2027)
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                model.step()
                sell(model, "a", 5000)  # half of the cost of 4,000
                until(model, 2026, 4)
                held = [built(model, key) for key in ("a", "b")]
                self.assertAlmostEqual(sum(pools(model).cost(one) for one in held), 2000 + cost, places=6)
                sell(model, "b", 3000)  # a fifth of what the two are worth, so of the cost of both
                self.assertAlmostEqual(sum(pools(model).cost(one) for one in held), (2000 + cost) * 0.8, places=6)

    def test_it_is_canadas(self):
        spec = saver(fund("fund", 1000, 1000, canada={"adjusted_cost_base": 900}))
        self.assertEqual(errors(spec), [])
        spec["people"][0]["residency"] = [{"country": "US", "state": "NY"}]
        self.assertIn(("people[0].accounts[1].canada", "country_data_incomplete"), errors(spec))


class TestARRIFTakenOver(unittest.TestCase):
    """Pat, born in 1946, leaves a RRIF of 500,000 to Robin, born in 1968."""

    def left(self, *elections) -> str:
        spec = dying_household(account("rrif", balance=500000), married=True, end=2030, birth="1946-06")
        spec["people"][1] |= {"birth": "1968-03", "age": 57}
        spec["tax_elections"] = list(elections)
        return yaml.safe_dump(spec)

    def test_the_minimum_and_the_pension_income_go_on(self):
        elected = {"election": "rrif_spouse_age", "person": "pat"}
        for elections, birth_year in (((), 1946), ((elected,), 1968)):
            text = self.left(*elections)
            straight = until(build(text, seed=1), 2031)
            self.assertGreater(line(straight, "T1:11500", 2027, "robin"), 0)
            for last in ((2027, 1), (2028, 1), (2026, 9), (2028, 5)):
                with self.subTest(birth_year=birth_year, saved_in=last):
                    spec = saved(until(build(text, seed=1), *last))
                    (theirs,) = [one for one in spec.people[0].accounts if one.kind == "rrif"]
                    self.assertEqual(theirs.canada.taken_over_birth_year, birth_year)
                    # Saved again a year after it is loaded.
                    after = until(build(saved(until(build(spec, seed=1), 2029)), seed=1), 2031)
                    for name in ("T1:11500", "T1:13000", "T1:31400"):
                        expected, found = (line(one, name, 2030, "robin") for one in (straight, after))
                        # A save part-way through a year starts the year's minimum again, so the balance differs a little.
                        self.assertAlmostEqual(found, expected, delta=0.01 if last[1] == 1 else 0.05 * expected)

    def test_the_field_is_a_rrifs_of_the_start(self):
        block = {"taken_over_birth_year": 1950}
        code = "taken_over_birth_year_misplaced"
        self.assertEqual(errors(saver(account("rrif", balance=1000, canada=block))), [])
        for kind in ("rrsp", "tfsa"):
            spec = saver(account(kind, balance=1000, opening_room=0, canada=block))
            self.assertEqual(errors(spec), [("people[0].accounts[1].canada.taken_over_birth_year", code)])
        opening = {"action": "add_account", "person": "pat", "at": {"year": 2026, "month": 3}}
        opening["account"] = account("rrif", balance=1000, canada=block)
        self.assertEqual(errors(saver(events=[opening])), [("events[0].account.canada.taken_over_birth_year", code)])


if __name__ == "__main__":
    unittest.main()
