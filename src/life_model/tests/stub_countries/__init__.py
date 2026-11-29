# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Reusable test packs: two stub countries with their own tax systems (Plan 37.6; Plan 38.7 extends them).

* :mod:`.zz`: **ZZ** (currency ZZD), a flat 10% tax on residents and a 15% final tax on the ``PENSION`` and
  ``PRETAX_DISTRIBUTION`` income non-residents draw from ZZ; settled in March. Its coverage pension
  (``"zz_pension"``) pays 1% of covered ZZ earnings a year per year of coverage.
* :mod:`.zy`: **ZY** (currency ZYD), 10% and 30% brackets, crediting foreign tax up to the ZY tax on the same
  income (one category); settled in May. Its residence pension (``"zy_pension"``) pays 1/40 of a flat amount per
  year of residence after 18.
* :mod:`.accounts`: their account kinds (Plan 38.1): ZZ's ``zz_tfsa`` (cumulative room with a residence condition)
  and ZY's ``zy_rrsp`` (earned-income room), and their spec fragments.

Both systems file individually, tax the income booked in the months the person is connected to them (each entry
converted into the system's currency at the rate of its own month) and, by default, settle the year's balance in
their own settlement month of the next year, in their own currency (``TaxDue:<id>:<cc>``).

``register_stub_countries(case)`` registers both for one test (removed in its cleanup); :func:`stub_fx_config` is
the live config with a fixed exchange-rate path between USD, ZZD and ZYD (:data:`FX`).
"""

import unittest

from ...config.financial_config import FinancialConfig
from .zy import ZY_BRACKETS, ZY_PENSION, ZYTaxSystem, register_zy, zy_country
from .zz import (
    ZZ_NONRESIDENT_PCT,
    ZZ_NONRESIDENT_TYPES,
    ZZ_PENSION,
    ZZ_RESIDENT_PCT,
    ZZTaxSystem,
    register_zz,
    zz_country,
)

__all__ = [
    "FX",
    "ZY_BRACKETS",
    "ZY_PENSION",
    "ZZ_NONRESIDENT_PCT",
    "ZZ_NONRESIDENT_TYPES",
    "ZZ_PENSION",
    "ZZ_RESIDENT_PCT",
    "ZYTaxSystem",
    "ZZTaxSystem",
    "register_stub_countries",
    "register_zy",
    "register_zz",
    "stub_fx_config",
    "zy_country",
    "zz_country",
]

#: The fixed exchange-rate path, ``"BASE/QUOTE": (rate, {period: rate})``: 4 ZZD and 8 ZYD per USD, and 2 ZYD per
#: ZZD except in March 2027 (2.5), so a ZZ balance paid from ZYD in its settlement month shows its own month's rate.
FX = {
    "USD/ZZD": (4.0, {}),
    "USD/ZYD": (8.0, {}),
    "ZZD/ZYD": (2.0, {"2027-03": 2.5}),
}


def stub_fx_config(fx: "dict[str, tuple[float, dict]] | None" = None) -> FinancialConfig:
    """The live config with the stub countries' exchange rates (:data:`FX`, or ``fx`` in the same shape)."""
    pairs = {pair: {"mode": "path", "rate": rate, "paths": dict(paths)} for pair, (rate, paths) in (fx or FX).items()}
    cfg = FinancialConfig()
    cfg.apply_scenario("stub-countries-fx", {"economy": {"fx": {"cost_pct": 0.0, "pairs": pairs}}})
    return cfg


def register_stub_countries(
    case: unittest.TestCase,
    *,
    zz: "ZZTaxSystem | None" = None,
    zy: "ZYTaxSystem | None" = None,
    fragments: bool = False,
) -> "tuple[ZZTaxSystem, ZYTaxSystem]":
    """Register ZZ and ZY (with the given systems, or fresh ones; with ``fragments``, their spec fragments) until
    ``case`` cleans up; their systems."""
    zz = register_zz(case, system=zz, fragment=fragments).tax_system
    zy = register_zy(case, system=zy, fragment=fragments).tax_system
    return zz, zy
