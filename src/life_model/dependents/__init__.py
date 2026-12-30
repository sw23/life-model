# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from .._aliases import warn_moved_name
from .child import Child

__all__ = ["Child", "Plan529"]


def __getattr__(name: str):
    """``Plan529``, the U.S. 529 plan, from the U.S. pack (imported on first use)."""
    if name == "Plan529":
        from ..countries.us.agents.plan529 import Plan529

        warn_moved_name(__name__, name, "life_model.countries.us.agents.plan529")
        return Plan529
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
