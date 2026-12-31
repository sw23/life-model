# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Household spec data for the output tests: an Ontario employee, the same person with a U.S.-dollar bank account
(1.4 CAD per USD in 2026, 1.5 from July 2027), and that person with U.S. citizenship too (returns in both countries)."""

import warnings

from .. import api

#: CAD per USD: 1.4, then 1.5 from July 2027.
FX_PATH = {2026: 1.4, "2027-07": 1.5}


def ontario(**meta) -> dict:
    return {
        "spec_version": 2,
        "meta": {"name": "Ontario", "start_year": 2026, "end_year": 2028, "default_country": "CA", "seed": 3, **meta},
        "people": [
            {
                "id": "pat",
                "name": "Pat",
                "birth": "1970-03",
                "age": 55,
                "retirement_age": 62,
                "residency": [{"country": "CA", "province": "ON"}],
                "spending": {"amount_annual": 48000, "growth_pct": 2},
                "accounts": [
                    {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 30000, "interest_pct": 1},
                    {"kind": "brokerage", "id": "brok", "company": "Example Broker", "balance": 90000, "growth_pct": 5},
                ],
                "jobs": [{"id": "job", "company": "Example Analytics", "salary_annual": 95000, "raise_pct": 2}],
            }
        ],
    }


def two_currencies(**meta) -> dict:
    data = ontario(**meta)
    accounts = data["people"][0]["accounts"]
    accounts[0]["primary"] = True
    accounts.append(
        {
            "kind": "bank",
            "id": "usbank",
            "company": "US Example Bank",
            "balance": 20000,
            "interest_pct": 2,
            "currency": "USD",
        }
    )
    data["economy"] = {
        "fx": {"pairs": {"USD/CAD": {"mode": "path", "rate": 1.4, "paths": FX_PATH}}},
        "currencies": {"USD": {"inflation_pct": 2}},
    }
    return data


def us_citizen(**meta) -> dict:
    data = two_currencies(**meta)
    data["people"][0]["citizenship"] = ["US", "CA"]
    return data


def quiet_run(spec, **kwargs):
    """``api.run`` without the validator's warnings."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return api.run(spec, **kwargs)
