# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test fixture: a U.S. household with one extra bank account in the stub currency ``ZZD`` (Plan 36.6).

Stubland (``ZZ``, currency ``ZZD``) comes from :mod:`.stub_residence`. The exchange rate is a fixed path:
4 ZZD per USD, 5 in June and July 2026, 4.5 through 2027 and 4.2 in March 2027, so a run sees the rate move
both ways. The ZZD account earns 6% and the dollar account nothing, so all the household's interest is in ZZD.
"""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_residence import register_stubland

#: The USD/ZZD path (ZZD per USD).
FX_PATH = {2026: 4.0, "2026-06": 5.0, "2026-07": 5.0, 2027: 4.5, "2027-03": 4.2}


def stub_config(*, cost_pct: float = 0.0) -> FinancialConfig:
    """The live config with the USD/ZZD path (and an optional conversion spread)."""
    cfg = FinancialConfig()
    cfg.apply_scenario(
        "stub-fx",
        {
            "economy": {
                "fx": {"cost_pct": cost_pct, "pairs": {"USD/ZZD": {"mode": "path", "rate": 4.0, "paths": FX_PATH}}}
            }
        },
    )
    return cfg


def stub_household(case: unittest.TestCase, *, checks: str = "strict", cost_pct: float = 0.0, end_year: int = 2027):
    """``(model, person, usd_bank, zzd_bank)``: Alex in Texas, a job, a dollar bank and a ZZD bank."""
    register_stubland(case)
    model = LifeModel(start_year=2026, end_year=end_year, seed=1, checks=checks, config=stub_config(cost_pct=cost_pct))
    person = Person(Family(model), "Alex", 40, 65, Spending(model, base_annual=30000), state="TX")
    Job(person, company="Co", salary=Salary(model, base_annual=80000))
    usd = BankAccount(person, company="Dollar Bank", balance=20000, interest_pct=0.0)
    zzd = BankAccount(person, company="Stub Bank", balance=40000, interest_pct=6.0, currency="ZZD")
    return model, person, usd, zzd
