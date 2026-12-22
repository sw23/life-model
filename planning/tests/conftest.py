# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Pytest configuration for the planning tests.

Makes the source tree and the repo root importable regardless of the pytest rootdir or the launch
directory:

* repo root so ``import planning`` resolves,
* ``src/`` (prepended first so it wins) so ``life_model`` resolves from source.
"""

import os
import sys

_HERE = os.path.dirname(__file__)
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))

sys.path.insert(0, _ROOT)  # `import planning`
sys.path.insert(0, os.path.join(_ROOT, "src"))  # `life_model` from source (wins)
