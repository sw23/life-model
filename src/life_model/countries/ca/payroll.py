# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canadian payroll (feature ``payroll``), as arithmetic: the contributions on a payment, what the return settles of them
(Schedule 8), and the income tax a payer withholds (the CRA's T4127 formulas, option 1).

* :func:`contributions_on`: CPP (base and first additional), CPP2 and EI on one payment, after what the same employer
  paid and withheld earlier in the year. The basic exemption is a twelfth a month, on all that the employer pays the
  person in the month: two positions at one employer share it, as they share the yearly maximums.
* :func:`settle_contributions`: the year's contributions as the return sees them: an employee's over-contribution (two
  employers, or an exemption not used in full) is refunded, and a self-employed person pays both halves.
* :func:`paycheque_tax`, :func:`pension_tax` and :func:`lump_sum_tax`: the withholding. A periodic payment is taxed as a
  twelfth of the tax on twelve of them, with the credits Form TD1 lets the payee claim from their own age and income (no
  spouse amount, no low-income credit), at one payer (:mod:`~life_model.countries.ca.td1`); a bonus, at the tax it adds
  to the year's. The CPP and EI credited are never less than the employer has withheld.
"""

from dataclasses import dataclass, replace
from math import isclose

from .config import CAPayrollYear, CATaxYear
from .on428 import ontario_return
from .t1 import SINGLE, T1Facts, federal_return, pct

__all__ = [
    "CPP",
    "CPP2",
    "EI",
    "MONTHS",
    "Contributions",
    "PaidEarlier",
    "ReturnContributions",
    "contributions_on",
    "lump_sum_tax",
    "paycheque_tax",
    "pension_tax",
    "pensionable_months",
    "settle_contributions",
]

MONTHS = 12
#: A refund of less than this is the rounding of the arithmetic.
_HALF_CENT = 0.005
#: The names of the contributions withheld from pay.
CPP, CPP2, EI = "cpp", "cpp2", "ei"


@dataclass(frozen=True)
class PaidEarlier:
    """What an employer paid and withheld on earlier in the year."""

    #: The wages contributions are figured on, all of them insurable.
    wages: float = 0.0
    #: The wages CPP was withheld on (after the exemption).
    cpp_wages: float = 0.0
    #: Whether this month's share of the exemption is already used (a payment beside the month's paycheque).
    exemption_used: bool = False
    #: The part of ``wages`` paid earlier in this month, which the month's share of the exemption was used on.
    month_wages: float = 0.0
    #: The part of ``wages`` paid in months CPP applies to (T4127, factor PIYTD); None: all of them.
    pensionable_wages: float | None = None


@dataclass(frozen=True)
class Contributions:
    """The employee's contributions on one payment, with the wages each is figured on."""

    cpp_wages: float
    cpp2_wages: float
    ei_wages: float
    #: Base CPP, and the first additional.
    cpp_base: float
    cpp_additional: float
    cpp2: float
    ei: float

    @property
    def cpp(self) -> float:
        return self.cpp_base + self.cpp_additional

    @property
    def enhanced(self) -> float:
        """The part that is deducted, not credited (line 22215)."""
        return self.cpp_additional + self.cpp2


def pensionable_months(birth_year: int, birth_month: int, year: int, law: CAPayrollYear) -> range:
    """The months (1 to 12) of ``year`` CPP applies to: after the month of the first age's birthday, through the month of
    the last age's (Schedule 8, Part 2)."""
    first = (birth_year + law.cpp_first_age) * MONTHS + birth_month  # the month after the birthday, from 0
    last = (birth_year + law.cpp_last_age) * MONTHS + birth_month - 1
    start = year * MONTHS
    low, high = max(first, start), min(last, start + MONTHS - 1)
    return range(low - start + 1, high - start + 2) if low <= high else range(0)


def contributions_on(
    wages: float, earlier: PaidEarlier, law: CAPayrollYear, *, months: int = MONTHS, pensionable: bool = True
) -> Contributions:
    """The contributions on a payment of ``wages``. ``months`` is how many of the year's are pensionable (the yearly
    amounts are prorated), and ``pensionable`` whether this one is."""
    share = months / MONTHS
    before = earlier.wages
    cpp_wages = cpp2_wages = 0.0
    if pensionable and wages > 0:
        exemption = 0.0 if earlier.exemption_used else max(0.0, law.cpp_basic_exemption / MONTHS - earlier.month_wages)
        room = (law.cpp_ympe - law.cpp_basic_exemption) * share - earlier.cpp_wages
        cpp_wages = min(max(0.0, wages - exemption), max(0.0, room))
        low, high = law.cpp_ympe * share, law.cpp2_yampe * share
        so_far = before if earlier.pensionable_wages is None else earlier.pensionable_wages
        cpp2_wages = max(0.0, min(so_far + wages, high) - max(so_far, low))
    ei_wages = max(0.0, min(before + wages, law.ei_max_insurable_earnings) - before) if wages > 0 else 0.0
    return Contributions(
        cpp_wages=cpp_wages,
        cpp2_wages=cpp2_wages,
        ei_wages=ei_wages,
        cpp_base=cpp_wages * pct(law.cpp_base_rate_pct),
        cpp_additional=cpp_wages * pct(law.cpp_first_additional_rate_pct),
        cpp2=cpp2_wages * pct(law.cpp2_rate_pct),
        ei=ei_wages * pct(law.ei_employee_rate_pct),
    )


# --------------------------------------------------------------------------------------------------
# The return
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReturnContributions:
    """The year's contributions on the return."""

    #: An employee's: credited (lines 30800 and 31200), deducted (22215) and refunded (44800 and 45000).
    cpp_credit_base: float = 0.0
    ei_credit_base: float = 0.0
    enhanced_deduction: float = 0.0
    cpp_refund: float = 0.0
    ei_refund: float = 0.0
    #: A self-employed person's: payable (42100), credited (31000) and deducted (22200).
    self_employed_payable: float = 0.0
    self_employed_credit_base: float = 0.0
    self_employed_deduction: float = 0.0


def settle_contributions(
    *,
    slips: "tuple[float, ...]",
    cpp: float,
    cpp2: float,
    ei: float,
    profit: float,
    law: CAPayrollYear,
    months: int = MONTHS,
    insurable: float | None = None,
    profit_share: float = 1.0,
) -> ReturnContributions:
    """Schedule 8 and the EI overpayment: ``slips`` are each employer's pensionable wages (box 26: those paid in a month CPP
    applies to) and ``insurable`` the year's insurable wages (the slips' by default), ``cpp``, ``cpp2`` and ``ei`` what was
    withheld, and ``profit`` the net business income. For a year CPP applies to in part (``months``), the maximums and the
    exemption are prorated (Schedule 8, Part 2), and the wages are not. ``profit_share`` is the part of ``profit`` that
    counts: it is prorated for the ages CPP starts and ends at, not for a death (Parts 4 and 5, notes 1 and 2). EI premiums on
    small earnings are refunded (Form T2204)."""
    share = months / MONTHS
    ympe, yampe = law.cpp_ympe * share, law.cpp2_yampe * share
    exemption = law.cpp_basic_exemption * share
    base_rate, additional_rate = pct(law.cpp_base_rate_pct), pct(law.cpp_first_additional_rate_pct)
    second_rate = pct(law.cpp2_rate_pct)
    both = base_rate + additional_rate

    # Part 3: employment
    pensionable = min(yampe, sum(min(slip, law.cpp2_yampe) for slip in slips))
    second_wages = max(0.0, pensionable - ympe)
    wages = max(0.0, pensionable - second_wages - exemption)
    required = (wages * base_rate, wages * additional_rate, second_wages * second_rate)
    actual = (cpp * base_rate / both, cpp * additional_rate / both, cpp2)
    refund = _owed_back(sum(actual) - sum(required))
    base, additional, second = required if refund else actual

    # Part 5 (Part 4 when there is no employment): self-employment, on the earnings employment left
    earned = max(0.0, profit) * profit_share
    unused_exemption = max(0.0, exemption - pensionable)
    ceiling = ympe - exemption
    first_wages = min(earned, max(0.0, ceiling - (base + additional) / both))
    first_wages = max(0.0, first_wages - max(0.0, unused_exemption - max(0.0, earned - ceiling)))
    own_second = 0.0
    if earned + pensionable > ympe:
        left = yampe - ympe - second / second_rate
        own_second = max(0.0, min(left, earned - unused_exemption - first_wages))
    own_base = 2 * base_rate * first_wages
    own_enhanced = 2 * additional_rate * first_wages + 2 * second_rate * own_second

    insured = min(law.ei_max_insurable_earnings, sum(slips) if insurable is None else insurable)
    ei_required = insured * pct(law.ei_employee_rate_pct)
    # Form T2204: what is above the required premium, or above the earnings over the refund level if that is more.
    ei_refund = min(ei, _owed_back(max(ei - ei_required, ei - max(0.0, insured - law.ei_refund_earnings))))
    return ReturnContributions(
        cpp_credit_base=base,
        ei_credit_base=ei - ei_refund,
        enhanced_deduction=additional + second,
        cpp_refund=refund,
        ei_refund=ei_refund,
        self_employed_payable=own_base + own_enhanced,
        self_employed_credit_base=own_base / 2,
        self_employed_deduction=own_base / 2 + own_enhanced,
    )


def _owed_back(over: float) -> float:
    """What comes back of contributions that are ``over`` the required ones by so much (negative: under them)."""
    return over if over >= _HALF_CENT else 0.0


# --------------------------------------------------------------------------------------------------
# Withholding
# --------------------------------------------------------------------------------------------------


def _annual_tax(facts: T1Facts, law: CATaxYear) -> tuple[float, float]:
    """The federal and Ontario tax on a payee's annualized pay. The low-income (LIFT) credit is claimed on the return
    only."""
    federal = federal_return(facts, SINGLE, law.federal)
    ontario = ontario_return(facts, SINGLE, federal, law.federal.senior_age, law.ontario)
    return federal.tax, ontario.tax + ontario.lines.get("ON428:62140", 0.0) + ontario.health_premium


def _credited_to_date(before: float, regular: float, bonus: float, most: float) -> tuple[float, float]:
    """The least wages a contribution is credited on for the year (T4127, the notes under factor K2), without a ``bonus``
    and with it: those the employer withheld it on ``before`` this payment, or the yearly maximum (``most``) once this
    payment reaches it. ``regular`` and ``bonus`` are this payment's."""

    def at_least(paid: float, credited: float) -> float:
        return most if paid > most or isclose(paid, most) else credited

    return at_least(before + regular, before), at_least(before + regular + bonus, before + bonus)


def paycheque_tax(
    *,
    age: int,
    regular: float,
    bonus: float,
    earlier_bonuses: float,
    paid: Contributions,
    earlier: PaidEarlier,
    law: CATaxYear,
    beside: bool = False,
    months: int = MONTHS,
) -> tuple[float, float]:
    """The federal and Ontario tax withheld from a month's paycheque: ``regular`` taxable pay and a ``bonus``, with the
    contributions ``paid`` on the two together and what the same employer paid and withheld ``earlier`` in the year.
    ``beside`` is a payment made apart from the paycheque (a vest): ``regular`` is then only what the month's paycheque
    was, and tax is withheld on the bonus alone.

    The year's CPP and EI are credited as if every month were like this one, but on no less than was withheld by now
    (:func:`_credited_to_date`): after a fall in pay or a large bonus, that is more."""
    payroll = law.payroll
    year = MONTHS * regular
    exemption = payroll.cpp_basic_exemption * months / MONTHS
    ceiling = (payroll.cpp_ympe - payroll.cpp_basic_exemption) * months / MONTHS

    taxable = bonus if beside else regular + bonus
    of_bonus = bonus / taxable if taxable > 0 else 0.0
    of_regular = 1 - of_bonus
    most_insurable = payroll.ei_max_insurable_earnings
    cpp_so_far = _credited_to_date(earlier.cpp_wages, paid.cpp_wages * of_regular, paid.cpp_wages * of_bonus, ceiling)
    ei_so_far = _credited_to_date(
        min(earlier.wages, most_insurable), paid.ei_wages * of_regular, paid.ei_wages * of_bonus, most_insurable
    )

    def credits(pay: float, *, with_bonus: bool = False) -> dict:
        pensionable = max(min(max(0.0, pay * months / MONTHS - exemption), ceiling), cpp_so_far[with_bonus])
        insurable = max(min(pay, most_insurable), ei_so_far[with_bonus])
        return {
            "cpp_credit_base": pensionable * pct(payroll.cpp_base_rate_pct),
            "ei_credit_base": insurable * pct(payroll.ei_employee_rate_pct),
        }

    base = T1Facts(
        age=age, employment=year, enhanced_cpp_deduction=MONTHS * paid.enhanced * of_regular, **credits(year)
    )
    federal = ontario = 0.0
    if not beside:
        whole = _annual_tax(base, law)
        federal, ontario = whole[0] / MONTHS, whole[1] / MONTHS
    if bonus > 0:
        without, added = year + earlier_bonuses, year + earlier_bonuses + bonus
        low = _annual_tax(replace(base, employment=without, **credits(without)), law)
        high = _annual_tax(
            replace(
                base,
                employment=added,
                enhanced_cpp_deduction=base.enhanced_cpp_deduction + paid.enhanced * of_bonus,
                **credits(added, with_bonus=True),
            ),
            law,
        )
        federal += high[0] - low[0]
        ontario += high[1] - low[1]
    return max(0.0, federal), max(0.0, ontario)


def pension_tax(*, age: int, amount: float, law: CATaxYear) -> tuple[float, float]:
    """The federal and Ontario tax a pension plan withholds from a monthly payment."""
    federal, ontario = _annual_tax(T1Facts(age=age, pension=MONTHS * amount), law)
    return federal / MONTHS, ontario / MONTHS


def lump_sum_tax(amount: float, law: CAPayrollYear, *, earlier: float = 0.0) -> float:
    """The tax withheld from a lump sum: the rate for the year's lump sums from the payer with this one (``earlier``
    ones included), on this payment. The bands are of whole cents: a payment that a rounding error puts above the edge
    of one is still in it."""
    total = round(earlier + amount, 2)
    rate = next(rate for _, high, rate in law.lump_sum_withholding if high is None or total <= high)
    return amount * pct(rate)
