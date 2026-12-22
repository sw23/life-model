# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``python -m planning.adviser SPEC``: advise one household, on this machine."""

import sys

from .advise import main

if __name__ == "__main__":
    sys.exit(main())
