# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An estate is valued after the tax systems' death rules (``TaxSystem.on_death``), so what they make it repay is off its value,
and what they leave it owing is among its debts (a claim against the estate, IRC §2053(a)(3)).

The U.S. rule here is Social Security's: benefits a worker was overpaid under the earnings test are recovered from the estate
when no survivor's benefit can be withheld (42 U.S.C. §404(a)(1)(A)). The household is ``test_earnings_test_at_death``'s.
"""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..countries import get_country
from ..ledger import FlowKind
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from .spec_helpers import fixture_config
from .test_social_security_marriage import FRA_1957, _built
from .test_survivor_benefits import _death, _person

MILLION = 1_000_000


class TestAnOverpaidBenefit(unittest.TestCase):
    def valued(self, *others) -> tuple:
        """Alex dies in June 2027 owing Social Security, not married: the estate as valued, what Alex's bank account held when
        the estate passed on (or ended), and what was repaid."""
        worker = _person("a", "1963-07", 63, pia=3000, job=120_000, earnings_test=True)
        model = _built([worker, *others], 2027, _death(2027, 6), marriages=())
        model.checks = "strict"
        alex = model.household.people["a"]
        found = {}
        value = alex._value_estate

        def valued(*args, **kwargs):
            found["estate"] = value(*args, **kwargs)
            return found["estate"]

        def passes(name):
            real = getattr(alex, name)
            return lambda *args: found.update(held=alex.bank_account_balance) or real(*args)

        alex._value_estate = valued
        for name in ("_reassign_owned_agents", "_dissolve_estate"):
            setattr(alex, name, passes(name))
        model.run()
        repaid = sum(e.amount for e in model.ledger.entries if e.kind == FlowKind.BENEFIT_REPAID)
        self.assertGreater(repaid, 1000)
        return found["estate"], found["held"], repaid

    def test_an_heir_gets_what_the_estate_was_valued_at(self):
        estate, held, _ = self.valued(_person("b", "1957-03", FRA_1957, pia=1000))
        self.assertAlmostEqual(estate.gross_value, held, places=2)
        self.assertAlmostEqual(estate.by_country["US"], held, places=2)

    def test_an_estate_without_an_heir(self):
        estate, held, _ = self.valued()
        self.assertAlmostEqual(estate.by_country["US"], held, places=2)


class TestWhatADeathRuleTakes(unittest.TestCase):
    """Pat dies in January 2026 with 18,000,000 left to a child; the exemption is 15,000,000 and the rate 40%, so the tax is
    1,200,000 without a debt, and 800,000 when the death rules take or leave owing 1,000,000."""

    def estate_tax(self, rule) -> float:
        config = fixture_config()
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": 15 * MILLION}}})
        config.model.tax.federal.estate_tax_rate = 40.0
        model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=config)
        family = Family(model)
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 80, "birth": "1946-01"}
        pat = Person(family, "Pat", None, 65, Spending(model, base_annual=0), **dies)
        kid = Person(family, "Kid", 50, 65, Spending(model, base_annual=0))
        BankAccount(pat, company="Bank", balance=18 * MILLION, interest_pct=0)
        BankAccount(kid, company="Bank", balance=5 * MILLION, interest_pct=0)
        with mock.patch.object(type(get_country("US").tax_system), "on_death", lambda _, person, month: rule(person)):
            model.run()
        return sum(e.amount for e in model.ledger.entries if e.sink == "IRS: estate tax")

    def test_money_taken_and_money_owed(self):
        repay = {"kind": FlowKind.BENEFIT_REPAID, "sink": "an agency", "cause": "an overpaid benefit"}
        rules = {
            "nothing": (lambda person: None, 1_200_000),
            "repaid at the death": (lambda person: person.deduct_from_bank_accounts(MILLION, **repay), 800_000),
            "still owed": (lambda person: person.add_debt(MILLION, **repay), 800_000),
        }
        for name, (rule, tax) in rules.items():
            with self.subTest(name):
                self.assertAlmostEqual(self.estate_tax(rule), tax, places=2)


if __name__ == "__main__":
    unittest.main()
