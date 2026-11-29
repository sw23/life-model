# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The SLM adviser refuses a household in a jurisdiction it was not trained on (Plan 38-D7)."""

import unittest

from life_model.tests.spec_helpers import minimal, spec_of
from life_model.tests.stub_residence import register_stubland
from life_model.tools import UnsupportedJurisdictionError
from slm.schema import HouseholdProfile


class TestJurisdictionGuard(unittest.TestCase):
    def test_a_us_spec_projects_onto_a_profile(self):
        profile = HouseholdProfile.from_household_spec(spec_of(minimal()))
        self.assertEqual(profile.person_start_age, 40)

    def test_another_country_is_refused(self):
        register_stubland(self)
        spec = spec_of(minimal(country="ZZ", district="N"))
        with self.assertRaisesRegex(UnsupportedJurisdictionError, r"the SLM adviser supports only US households"):
            HouseholdProfile.from_household_spec(spec)


if __name__ == "__main__":
    unittest.main()
