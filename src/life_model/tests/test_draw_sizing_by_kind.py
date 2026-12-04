# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Sizing a tax-deferred draw with every taxing system's view of the account it comes from.

Worksheets (stub countries, ``tests/stub_countries``; ZZD/ZYD at 2.0 in 2030):

**A ZZ resident of 50 drawing a ``zz_rsp``.** ZZ taxes a resident 10% and adds the plan's 10% penalty before 60. A
draw of 10,000 ZZD books 10,000 of pre-tax income with the kind's code, so ZZ sizes 1,000 of tax and 1,000 of
penalty: 2,000. (Sized as one plain pre-tax entry, as before, ZZ saw no kind and sized 1,000.) Bills of 8,000 with an
empty bank need ``g = 8,000 + 0.2 g``: 10,000.

**A ZY resident of 65 drawing a ``zz_rsp``.** 10,000 ZYD reaching the bank is 5,000 ZZD, grossed up for ZZ's 15%
non-resident tax withheld at payment: ``5,000 / 0.85`` = 5,882.35 ZZD, sourced in ZZ. ZZ, connected as a source
country with nothing booked yet, joins the question: 15% is 882.35 ZZD (1,764.71 ZYD). ZY taxes 11,764.71 ZYD: 10% of
10,000 plus 30% of 1,764.71 = 1,529.41, all of it credited against the foreign tax. The year's tax rises by 1,764.71
ZYD, all withheld from the draw itself, so bills of 10,000 ZYD need a draw of exactly 10,000. (Before, ZY taxed a
plain entry of 10,000 ZYD as domestic income, 1,000 ZYD, and the draw was sized at 11,000 for tax nobody owed.)

**A system that taxes a foreign kind differently** rebooks a prospective withdrawal by its own treatment: of a
10,000 withdrawal with 6,000 of contributions, a treatment that exempts the contributions taxes the 4,000 of
earnings.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.registered import RegisteredAccount
from ..cross_border.accounts import TREATY_DEFERRED, ProspectiveWithdrawal, prospective_entries_for
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import AccountTreatment
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZZ_RSP


def _unit(country: str, age: float, bank_currency: str):
    model = LifeModel(start_year=2030, end_year=2030, seed=1, config=stub_fx_config())
    family = Family(model)
    person = Person(family, "Zoe", age, 65, Spending(model, base_annual=0), country=country)
    BankAccount(person, company="Bank", balance=0.0, interest_pct=0.0, currency=bank_currency)
    plan = RegisteredAccount(person, ZZ_RSP, balance=100_000, opening_room=0.0, growth_pct=0.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.step()  # January
    (unit,) = PaymentUnit.build(family)
    return unit, person, plan


class TestAZZResidentsPenaltyIsSized(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_the_entries_carry_the_kind_and_zz_sizes_its_penalty(self):
        unit, person, plan = _unit("ZZ", 50, "ZZD")
        entries = unit._prospective_entries(10_000.0)
        self.assertEqual(len(entries), 1)
        who, entry = entries[0]
        self.assertIs(who, person)
        self.assertEqual(
            (entry.income_type, entry.source, entry.source_country, entry.currency),
            (IncomeType.PRETAX_DISTRIBUTION, "zz_rsp", "ZZ", "ZZD"),
        )
        self.assertAlmostEqual(entry.amount, 10_000.0, places=6)
        self.assertIsInstance(entry.origin, ProspectiveWithdrawal)
        self.assertIs(entry.origin.account, plan)
        coordinator = unit.coordinator
        base = coordinator.tax_with()
        self.assertAlmostEqual(coordinator.tax_with(entries) - base, 2_000.0, places=6)
        plain = ((person, IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, 10_000.0)),)
        self.assertAlmostEqual(coordinator.tax_with(plain) - base, 1_000.0, places=6)

    def test_the_draw_is_sized_for_the_penalty(self):
        unit, _person, _plan = _unit("ZZ", 50, "ZZD")
        self.assertAlmostEqual(unit._size_gross_withdrawal(8_000.0), 10_000.0, places=2)


class TestASourceCountrysWithholdingIsSized(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_zz_joins_the_question_and_its_withholding_is_paid_by_the_draw(self):
        unit, person, _plan = _unit("ZY", 65, "ZYD")
        coordinator = unit.coordinator
        self.assertEqual([system.country for system in coordinator.systems()], ["ZY"])
        entries = unit._prospective_entries(10_000.0)
        ((who, entry),) = entries
        gross = 5_000.0 / 0.85
        self.assertIs(who, person)
        self.assertEqual((entry.source, entry.source_country, entry.currency), ("zz_rsp", "ZZ", "ZZD"))
        self.assertAlmostEqual(entry.amount, gross, places=6)
        self.assertAlmostEqual(entry.origin.withheld, gross * 0.15, places=6)
        zz_tax = gross * 0.15 * 2.0
        self.assertAlmostEqual(coordinator.tax_with(entries) - coordinator.tax_with(), zz_tax, places=4)
        self.assertAlmostEqual(unit._withheld_from(entries), zz_tax, places=6)
        self.assertAlmostEqual(unit._size_gross_withdrawal(10_000.0), 10_000.0, places=2)


class _Rebooker:
    """A system of a third country taxing ``zz_rsp`` withdrawals' earnings only (a treaty's deferral)."""

    country = "ZX"

    def treatment(self, kind, person, year):
        return AccountTreatment("ZX", kind.code, ("tax_deferred",), False, False, TREATY_DEFERRED)


class TestASystemRebooksAForeignKindByItsOwnTreatment(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_the_earnings_alone_are_booked(self):
        model = LifeModel(start_year=2030, end_year=2030, seed=1, config=stub_fx_config())
        person = Person(Family(model), "Zoe", 65, 65, Spending(model, base_annual=0), country="ZZ")
        plan = RegisteredAccount(person, ZZ_RSP, balance=20_000, basis=6_000, opening_room=0.0, growth_pct=0.0)
        entries = plan.prospective_entries(10_000.0)
        self.assertAlmostEqual(sum(entry.amount for _, entry in entries), 10_000.0, places=6)
        ((who, rebooked),) = prospective_entries_for(_Rebooker(), entries)
        self.assertIs(who, person)
        self.assertEqual((rebooked.source, rebooked.source_country), ("zz_rsp", "ZZ"))
        self.assertAlmostEqual(rebooked.amount, 4_000.0, places=6)
        # ZZ, the kind's own country, keeps its entries; so does ZY, which taxes the kind alike.
        self.assertIs(prospective_entries_for(model_system("ZZ"), entries), entries)
        self.assertIs(prospective_entries_for(model_system("ZY"), entries), entries)


def model_system(code: str):
    from ..countries import get_country

    return get_country(code).tax_system


if __name__ == "__main__":
    unittest.main()
