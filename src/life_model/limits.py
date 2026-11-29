# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. contribution limits, required minimum distributions and federal retirement age, under their old names.

They are U.S. account rules (Plan 38-D1) and live in :mod:`life_model.countries.us.accounts`; these are the same
objects.
"""

from .countries.us.accounts import (
    federal_retirement_age,
    get_rmd_distribution_periods,
    job_401k_annual_additions_limit,
    job_401k_contrib_limit,
    required_min_distrib,
    required_rmd_for_year,
    rmd_start_age,
)

__all__ = [
    "federal_retirement_age",
    "get_rmd_distribution_periods",
    "job_401k_annual_additions_limit",
    "job_401k_contrib_limit",
    "required_min_distrib",
    "required_rmd_for_year",
    "rmd_start_age",
]
