# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``Person.add_child`` tells the person's record in each country they have one in (``CountryProfile.on_child``)."""

import unittest
from unittest.mock import patch

from ..model import LifeModel
from ..people.country_profile import CountryProfile
from ..people.family import Family
from ..people.person import Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZYProfile


class TestOnChild(unittest.TestCase):
    def test_each_record_hears_of_it(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2026, config=stub_fx_config())
        ann = Person(Family(model), "Ann", 30, 65, Spending(model, base_annual=0), country="ZY")
        ann.connect_country("ZZ")
        heard = []

        def on_child(profile, child):
            self.assertIn(child, profile.person.children)
            heard.append((profile.country, child.name))

        with patch.object(ZYProfile, "on_child", on_child, create=True):
            ann.add_child("Kit")
        self.assertEqual(heard, [("ZY", "Kit")])
        with patch.object(CountryProfile, "on_child", on_child):
            ann.add_child("Lee")
        self.assertEqual(sorted(heard[1:]), [("ZY", "Lee"), ("ZZ", "Lee")])


if __name__ == "__main__":
    unittest.main()
