# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Provenance helpers: simulator commit and config hash.

Advice provenance must be auditable and staleness must be detectable: the datasheet stamps the
simulator commit and a hash of the financial-config data the scoring ran against, so a dataset
generated against an older simulator (one that priced a different set of household expenses) is
identifiable after the fact (Risks note).
"""

import hashlib
import os
import subprocess
from importlib.resources import files


def simulator_commit() -> str:
    """Current git commit of the simulator, or ``"unknown"`` outside a repo.

    Falls back to the ``SLM_SIMULATOR_COMMIT`` env var (so a packaged/CI run can stamp it
    explicitly) before giving up.
    """
    env = os.environ.get("SLM_SIMULATOR_COMMIT")
    if env:
        return env
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=here, stderr=subprocess.DEVNULL)
        return out.decode().strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def config_hash() -> str:
    """Short SHA-256 of the packaged config data the scoring runs against: the neutral base's file and the U.S.
    pack's data files, in that order."""
    digest = hashlib.sha256()
    digest.update((files("life_model.config") / "data" / "base_defaults.yaml").read_bytes())
    directory = files("life_model.countries.us") / "data"
    for entry in sorted(directory.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".yaml"):
            digest.update(entry.read_bytes())
    return digest.hexdigest()[:16]
