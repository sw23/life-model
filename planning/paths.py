# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Where this package keeps its local files: datasets, checkpoints and scratch reports, all git-ignored but the sample."""

from pathlib import Path

__all__ = ["CHECKPOINTS", "DATA", "PACKAGE", "REPO", "REPORTS"]

PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parent
DATA = PACKAGE / "data"
CHECKPOINTS = PACKAGE / "checkpoints"
REPORTS = PACKAGE / "reports" / "tmp"
