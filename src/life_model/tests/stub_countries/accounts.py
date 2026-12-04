# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The stub countries' account kinds, for ``RegisteredAccount`` tests.

* **ZZ ``zz_tfsa``** ("Zedland tax-free savings", ZZD): a :class:`~life_model.account.rules.CumulativeRoom` of
  :data:`ZZ_TFSA_ANNUAL` a year, accruing only for a year the owner lives in ZZ in at least one month, a withdrawal
  restored on the next January 1; contributions only while resident in ZZ; a surviving spouse is successor holder.
* **ZZ ``zz_rsp``** ("Zedland retirement savings plan", ZZD): a deferred plan with an
  :class:`~life_model.account.rules.AnnualLimit` of :data:`ZZ_RSP_LIMIT` a year, contributions only while resident in
  ZZ, a :data:`ZZ_RSP_PENALTY_PCT` (10%) penalty on the taxable part of a withdrawal before
  :data:`ZZ_RSP_PENALTY_AGE` (60), and a spousal rollover; it may be transferred to a ``zz_rif`` room-free. It becomes a ``zz_rif`` at the end of the year its owner
  turns :data:`ZZ_RIF_CONVERSION_AGE` (71).
* **ZZ ``zz_rif``** ("Zedland retirement income fund", ZZD): takes no contributions and pays a yearly minimum from
  :data:`ZZ_RIF_START_AGE` (72): the balance at the start of the year over ``90 - age`` (:func:`zz_rif_divisor`).
* **ZY ``zy_rrsp``** ("Whyland retirement savings", ZYD): an :class:`~life_model.account.rules.EarnedIncomeRoom` of
  :data:`ZY_RRSP_RATE_PCT` of the prior year's ZY wages (:func:`zy_earned_income`) up to :data:`ZY_RRSP_MAXIMUM`,
  carried forward, with a :data:`ZY_RRSP_ALLOWANCE` over-contribution allowance; anyone may contribute. The room
  accrues in every year the person lives in ZY, whether or not they hold one (``accrues_without_account``).
* **ZY ``zy_spousal_rrsp``** ("Whyland spousal retirement savings", ZYD): the owner's spouse contributes from their
  own ``zy_rrsp`` room, and a withdrawal is the spouse's income up to their contributions in the withdrawal's year
  and the two before (:data:`ZY_SPOUSAL_ATTRIBUTION_YEARS`). It is not among ZY's registered kinds: a test passes
  the kind itself.

How each system taxes the kinds is in :mod:`.treatments`. :func:`stub_fragment` is a stub country's spec fragment
naming its registered kinds, for the generic ``{kind: <code>, country: <cc>}`` spec entry.
"""

from ...account.rules import (
    ROLLOVER,
    SUCCESSOR_HOLDER,
    AccountKind,
    AccountRules,
    AnnualLimit,
    Conversion,
    CumulativeRoom,
    EarnedIncomeRoom,
    Eligibility,
    RequiredWithdrawals,
    Successor,
    Transfer,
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
    "ZY_SPOUSAL_ATTRIBUTION_YEARS",
    "ZY_SPOUSAL_RRSP",
    "ZZ_ACCOUNT_KINDS",
    "ZZ_RIF",
    "ZZ_RIF_CONVERSION_AGE",
    "ZZ_RIF_START_AGE",
    "ZZ_RSP",
    "ZZ_RSP_LIMIT",
    "ZZ_RSP_PENALTY_AGE",
    "ZZ_RSP_PENALTY_PCT",
    "ZZ_TFSA",
    "ZZ_TFSA_ANNUAL",
    "stub_fragment",
    "zy_earned_income",
    "zz_rif_divisor",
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
    account_class="tax_free_savings",
)

#: The ZZ retirement savings plan's yearly limit (ZZD), its early-withdrawal penalty (percent of the taxable part)
#: and the age it stops at, and the age the plan becomes a retirement income fund (at that year's end).
ZZ_RSP_LIMIT = 10_000.0
ZZ_RSP_PENALTY_PCT = 10.0
ZZ_RSP_PENALTY_AGE = 60
ZZ_RIF_CONVERSION_AGE = 71
#: The age a ZZ retirement income fund's yearly minimum starts at (the year after the conversion).
ZZ_RIF_START_AGE = 72


def zz_rif_divisor(person, year: int, age: int) -> float:
    """The ZZ fund's minimum is the balance at the start of the year over ``90 - age`` (at least 1)."""
    return max(1.0, 90.0 - age)


def _no_contributions(person, year: int) -> Eligibility:
    return Eligibility(False, "a Zedland retirement income fund takes no contributions")


ZZ_RSP = AccountKind(
    "zz_rsp",
    "ZZ",
    AccountRules(
        room=AnnualLimit(ZZ_RSP_LIMIT),
        eligibility=resident_of("ZZ"),
        conversions=(Conversion("zz_rif", ZZ_RIF_CONVERSION_AGE),),
        successor=Successor(spouse=ROLLOVER),
        transfers=(Transfer("zz_rif"),),
    ),
    name="Zedland retirement savings plan",
    account_class="pension",
)
ZZ_RIF = AccountKind(
    "zz_rif",
    "ZZ",
    AccountRules(
        eligibility=_no_contributions,
        required_withdrawals=RequiredWithdrawals(lambda person, year: ZZ_RIF_START_AGE, zz_rif_divisor),
        successor=Successor(spouse=ROLLOVER),
    ),
    name="Zedland retirement income fund",
    account_class="pension",
)
ZZ_ACCOUNT_KINDS = (ZZ_TFSA, ZZ_RSP, ZZ_RIF)

#: The ZY retirement-savings room: this percent of the prior year's ZY wages, up to the year's maximum (ZYD), with an
#: over-contribution allowance (ZYD).
ZY_RRSP_RATE_PCT = 18.0
ZY_RRSP_MAXIMUM = 20_000.0
ZY_RRSP_ALLOWANCE = 2_000.0


def zy_earned_income(person, year: int) -> float:
    """The person's wages booked in ``year``, in ZYD (each entry at its own month's rate)."""
    fx = person.model.fx
    return sum(entry.amount_in("ZYD", fx) for entry in person.income.entries if entry.income_type == IncomeType.WAGES)


_ZY_RRSP_ROOM = EarnedIncomeRoom(
    rate_pct=ZY_RRSP_RATE_PCT,
    maximum=ZY_RRSP_MAXIMUM,
    earned_income=zy_earned_income,
    allowance=ZY_RRSP_ALLOWANCE,
    limit_group="zy_rrsp",
    accrues_without_account=True,
)

ZY_RRSP = AccountKind(
    "zy_rrsp",
    "ZY",
    AccountRules(room=_ZY_RRSP_ROOM),
    name="Whyland retirement savings",
    account_class="pension",
)

#: The years of a spouse's contributions to a ``zy_spousal_rrsp`` whose withdrawals are the spouse's income: the
#: year of the withdrawal and the two before.
ZY_SPOUSAL_ATTRIBUTION_YEARS = 3


def _spouse_contributes(account, contributor, year: int) -> Eligibility:
    if account.person.spouse is contributor:
        return Eligibility()
    return Eligibility(False, "only the owner's spouse")


def _spousal_attribution(account, amount: float, year: int) -> dict:
    """The contributor's contributions in the withdrawal's year and the two before, up to ``amount``."""
    out = {}
    for contributor, by_year in account.contributions_by.items():
        recent = sum(by_year.get(y, 0.0) for y in range(year - ZY_SPOUSAL_ATTRIBUTION_YEARS + 1, year + 1))
        if recent > 0:
            out[contributor] = min(amount, recent)
    return out


ZY_SPOUSAL_RRSP = AccountKind(
    "zy_spousal_rrsp",
    "ZY",
    AccountRules(room=_ZY_RRSP_ROOM, contributors=_spouse_contributes, attribution=_spousal_attribution),
    name="Whyland spousal retirement savings",
    account_class="pension",
)
ZY_ACCOUNT_KINDS = (ZY_RRSP,)


def stub_fragment(country: str):
    """``country``'s (ZZ's or ZY's) test spec fragment: its registered account kinds only."""
    from ...spec.fragments import SpecFragment

    kinds = {"ZZ": ZZ_ACCOUNT_KINDS, "ZY": ZY_ACCOUNT_KINDS}[country]
    return SpecFragment(country=country, account_kinds=tuple(kind.code for kind in kinds))
