# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The RL environment refuses a household in a jurisdiction it was not built for (Plan 38-D7)."""

import unittest
from unittest import mock

from deepqlearning.envs.financial import environment
from deepqlearning.envs.financial.environment import FinancialLifeEnv
from life_model.jurisdiction import Jurisdiction
from life_model.tests.stub_residence import register_stubland
from life_model.tools import UnsupportedJurisdictionError


class TestJurisdictionGuard(unittest.TestCase):
    def test_a_us_episode_resets(self):
        observation, _ = FinancialLifeEnv().reset(seed=1)
        self.assertIsNotNone(observation)

    def test_an_episode_with_another_country_is_refused(self):
        register_stubland(self)
        populate = environment.populate_model

        def populate_abroad(model, spec, **kwargs):
            built = populate(model, spec, **kwargs)
            next(iter(built.people.values())).move_to(Jurisdiction("ZZ", "N"))
            return built

        with (
            mock.patch.object(environment, "populate_model", populate_abroad),
            self.assertRaisesRegex(UnsupportedJurisdictionError, r"the RL environment supports only US households"),
        ):
            FinancialLifeEnv().reset(seed=1)


if __name__ == "__main__":
    unittest.main()
