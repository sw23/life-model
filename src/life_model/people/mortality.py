# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. mortality functions under their legacy import path.

They read the SSA period life table and live in :mod:`life_model.countries.us.mortality`; these are the same
objects. A person's mortality and an annuity's pricing read the table of the country the person lives in
(``Country.mortality_table``, :mod:`life_model.mortality_table`).
"""

from ..countries.us.mortality import (
    get_blended_chance_of_mortality,
    get_chance_of_mortality,
    get_random_mortality,
    monthly_hazard,
    mortality_rates,
)

__all__ = [
    "get_blended_chance_of_mortality",
    "get_chance_of_mortality",
    "get_random_mortality",
    "monthly_hazard",
    "mortality_rates",
]
