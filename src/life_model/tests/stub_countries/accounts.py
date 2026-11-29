# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The stub countries' account kinds (Plan 38.1; Plan 38.7 adds the rest), for ``RegisteredAccount`` tests.

* **ZZ ``zz_tfsa``** ("Zedland tax-free savings", ZZD): a :class:`~life_model.account.rules.CumulativeRoom` of
  :data:`ZZ_TFSA_ANNUAL` a year, accruing only for a year the owner lives in ZZ in at least one month, a withdrawal
  restored on the next January 1; contributions only while resident in ZZ; a surviving spouse is successor holder.
* **ZY ``zy_rrsp``** ("Whyland retirement savings", ZYD): an :class:`~life_model.account.rules.EarnedIncomeRoom` of
  :data:`ZY_RRSP_RATE_PCT` of the prior year's ZY wages (:func:`zy_earned_income`) up to :data:`ZY_RRSP_MAXIMUM`,
  carried forward, with a :data:`ZY_RRSP_ALLOWANCE` over-contribution allowance; anyone may contribute.

:func:`stub_fragment` is a stub country's spec fragment naming its registered kinds, for the generic
``{kind: <code>, country: <cc>}`` spec entry.
"""

from ...account.rules import (
    SUCCESSOR_HOLDER,
    AccountKind,
    AccountRules,
    CumulativeRoom,
    EarnedIncomeRoom,
    Successor,
    resident_in_year,
    resident_of,
)
from ...tax.income import IncomeType

__all__ = [
    "ZY_ACCOUNT_KINDS",
    "ZY_RRSP",
    "ZY_RRSP_ALLOWANCE",
    "ZY_RRSP_MAXIMUM",
    "ZY_RRSP_RATE_PCT",
    "ZZ_ACCOUNT_KINDS",
    "ZZ_TFSA",
    "ZZ_TFSA_ANNUAL",
    "stub_fragment",
    "zy_earned_income",
]

#: The ZZ tax-free savings room a year, ZZD.
ZZ_TFSA_ANNUAL = 5_000.0

ZZ_TFSA = AccountKind(
    "zz_tfsa",
    "ZZ",
    AccountRules(
        room=CumulativeRoom(annual=ZZ_TFSA_ANNUAL, accrues=resident_in_year("ZZ")),
        eligibility=resident_of("ZZ"),
        successor=Successor(spouse=SUCCESSOR_HOLDER),
    ),
    name="Zedland tax-free savings",
)
ZZ_ACCOUNT_KINDS = (ZZ_TFSA,)

#: The ZY retirement-savings room: this percent of the prior year's ZY wages, up to the year's maximum (ZYD), with an
#: over-contribution allowance (ZYD).
ZY_RRSP_RATE_PCT = 18.0
ZY_RRSP_MAXIMUM = 20_000.0
ZY_RRSP_ALLOWANCE = 2_000.0


def zy_earned_income(person, year: int) -> float:
    """The person's wages booked in ``year``, in ZYD (each entry at its own month's rate)."""
    fx = person.model.fx
    return sum(entry.amount_in("ZYD", fx) for entry in person.income.entries if entry.income_type == IncomeType.WAGES)


ZY_RRSP = AccountKind(
    "zy_rrsp",
    "ZY",
    AccountRules(
        room=EarnedIncomeRoom(
            rate_pct=ZY_RRSP_RATE_PCT,
            maximum=ZY_RRSP_MAXIMUM,
            earned_income=zy_earned_income,
            allowance=ZY_RRSP_ALLOWANCE,
        )
    ),
    name="Whyland retirement savings",
)
ZY_ACCOUNT_KINDS = (ZY_RRSP,)


def stub_fragment(country: str):
    """``country``'s (ZZ's or ZY's) test spec fragment: its registered account kinds only."""
    from ...spec.fragments import SpecFragment

    kinds = {"ZZ": ZZ_ACCOUNT_KINDS, "ZY": ZY_ACCOUNT_KINDS}[country]
    return SpecFragment(country=country, account_kinds=tuple(kind.code for kind in kinds))
