# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The retirement earnings test (42 U.S.C. 403(b), (f)) is on unless it is turned off, for a spec and for Python alike."""

import inspect
import unittest

from ..countries.us.agents.social_security import SocialSecurity
from ..spec import schema as s


class TestTheDefault(unittest.TestCase):
    def test_the_spec_and_the_constructor_agree(self):
        self.assertIs(s.SocialSecurity.model_fields["earnings_test"].default, True)
        self.assertIs(inspect.signature(SocialSecurity).parameters["earnings_test"].default, True)


if __name__ == "__main__":
    unittest.main()
