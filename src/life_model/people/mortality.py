# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Mortality functions on the U.S. table (their earlier home).

The SSA period life table is the U.S. pack's (:mod:`life_model.countries.us.mortality`, Plan 38-D4): a person's
mortality is read from their country of residence's ``Country.mortality_table``. :data:`mortality_rates` is
re-exported here, and these functions read the U.S. table. :func:`monthly_hazard` is
:func:`life_model.mortality_table.monthly_hazard`.
"""

import random

from ..countries.us.mortality import US_MORTALITY_TABLE, mortality_rates
from ..mortality_table import monthly_hazard
from .types import GenderAtBirth

__all__ = [
    "get_blended_chance_of_mortality",
    "get_chance_of_mortality",
    "get_random_mortality",
    "monthly_hazard",
    "mortality_rates",
]


def get_chance_of_mortality(age: int, gender: GenderAtBirth) -> float:
    """Get the chance of mortality for a given age and gender (the U.S. table; ``OTHER`` reads the female rates)"""
    return US_MORTALITY_TABLE.rate(age, gender)


def get_blended_chance_of_mortality(age: int) -> float:
    """Chance of mortality averaged across the male and female tables (the U.S. table).

    Used when a person's gender is unspecified (or ``OTHER``) so mortality does not silently
    default to a single table.
    """
    return US_MORTALITY_TABLE.annual_probability(age, GenderAtBirth.OTHER)


def get_random_mortality(age: int, gender: GenderAtBirth, rng=None) -> bool:
    """Get a random chance of mortality for a given age and gender.

    Args:
        age: Person's age.
        gender: Person's gender at birth.
        rng: Random source with a ``random()`` method (e.g. ``mesa.Model.random``). When provided,
            draws are reproducible under a seeded model. Falls back to the module-level ``random``
            when omitted.
    """
    draw = rng.random() if rng is not None else random.random()
    return draw <= get_chance_of_mortality(age, gender)
