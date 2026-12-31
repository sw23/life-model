# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What each spouse owes of the tax on their joint return, as the estate tax sees it when one of them dies.

Treas. Reg. §20.2053-6(f): in the absence of other evidence, a decedent's part of the joint tax is "Decedent's separate tax ÷
Both separate taxes × Joint tax", with what each would have owed on a separate return for the period. The estate deducts it
less "the amounts already contributed by the decedent", and has a refund as far as the decedent's contributions exceed it, up
to "the overpayment" of the return, which is the asset. A person's contributions are what was withheld from their pay and
payments and their own estimated payments.

Social Security and Medicare tax on wages, which the model settles with the return, is the worker's own and on no joint
return; the Additional Medicare Tax is on it (Form 8959).
"""

from typing import TYPE_CHECKING, NamedTuple

from .profile import us_profile
from .tax.federal import FilingStatus
from .tax.payments import payments_of

if TYPE_CHECKING:
    from ...people.person import Person
    from ...tax_system import TaxResult
    from .filing_unit import USFilingUnit

__all__ = ["SeparateTax", "part_of_joint_balance", "record_separate_taxes"]


class SeparateTax(NamedTuple):
    """What a spouse would owe for a year on a separate return: ``income_tax``, and the ``payroll_tax`` on their wages."""

    income_tax: float
    payroll_tax: float


def _separate_tax(person: "Person") -> SeparateTax:
    """``person``'s tax on a separate return, on the income of the year so far. Their income ledger is put back."""
    from .filing_unit import USFilingUnit, _with_abroad

    alone = USFilingUnit([person], FilingStatus.MARRIED_FILING_SEPARATELY)
    _with_abroad(alone, person.model.year, person.model.multi_country)
    with alone.capital_losses_netted():
        taxes = alone.get_income_taxes_due()
    payroll = taxes.ss + taxes.medicare - taxes.additional_medicare
    return SeparateTax(max(0.0, taxes.total - payroll), payroll)


def record_separate_taxes(unit: "USFilingUnit") -> None:
    """Keep each spouse's tax on a separate return with the joint return being settled, until it is paid or refunded next
    year: the income it goes by is gone by then."""
    if len(unit.members) == 2 and len(unit.living_members) == 2:
        for member in unit.members:
            us_profile(member).separate_tax = (member.model.year, _separate_tax(member))


def _tax_of(person: "Person", year: int) -> SeparateTax | None:
    if year == person.model.year:
        return _separate_tax(person)
    recorded = us_profile(person).separate_tax
    return recorded[1] if recorded is not None and recorded[0] == year else None


def part_of_joint_balance(person: "Person", spouse: "Person", result: "TaxResult", balance: float) -> float | None:
    """What ``person`` owes of ``balance``, what is left to pay on the joint return ``result`` with ``spouse``, by the rule
    above; negative when they have paid more than their part, by no more than what the return is overpaid by. None when what
    each would owe on a separate return is not known."""
    mine, theirs = (_tax_of(one, result.year) for one in (person, spouse))
    if mine is None or theirs is None:
        return None
    payments = [payments_of(one, result.year) for one in (person, spouse)]
    paid = [one.withheld_total + one.estimated_total for one in payments]
    # The balance is after the January installment decided in December, which may not be paid yet.
    to_come = result.instalments_paid - sum(one.estimated_total for one in payments)
    joint_tax = balance + to_come + sum(paid) - mine.payroll_tax - theirs.payroll_tax
    separate = mine.income_tax + theirs.income_tax
    share = mine.income_tax / separate if separate > 0 else 0.5
    # What this person paid of the spouse's part is no refund: only what the two overpaid comes back.
    return max(mine.payroll_tax + share * joint_tax - paid[0], min(0.0, balance + to_come))
