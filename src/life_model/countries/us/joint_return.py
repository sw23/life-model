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

Some of the tax settled with the return is each spouse's own, whatever the other earns: Social Security and Medicare tax on
wages, which is on no joint return, and self-employment tax, which is on it (Schedule 2) but is figured on each one's own profit
(IRC §1401; Schedule SE is one per person). The rule divides the rest. The Additional Medicare Tax goes by the couple's pay
together (Form 8959), so it is divided with the income tax. State income tax is divided in the same way, by what each would owe
the state on a separate return.
"""

from typing import TYPE_CHECKING, NamedTuple

from .profile import us_profile
from .tax.federal import FilingStatus
from .tax.payments import payments_of

if TYPE_CHECKING:
    from ...people.person import Person
    from ...tax_system import TaxResult
    from .filing_unit import USFilingUnit
    from .tax.tax import TaxesDue

__all__ = ["SeparateTax", "part_of_joint_balance", "record_separate_taxes"]


class SeparateTax(NamedTuple):
    """What a spouse would owe for a year on a separate return: ``federal_tax``, ``state_tax``, and ``own_tax``, the Social
    Security, Medicare and self-employment tax on their own work."""

    federal_tax: float
    state_tax: float
    own_tax: float


def _taxes(people: "list[Person]", status: FilingStatus) -> "TaxesDue":
    """The tax on a return of ``people``, on the income of the year so far. Their income ledgers are put back."""
    from .filing_unit import USFilingUnit, _with_abroad

    unit = USFilingUnit(people, status)
    _with_abroad(unit, people[0].model.year, people[0].model.multi_country)
    with unit.capital_losses_netted():
        return unit.get_income_taxes_due()


def _separate_tax(person: "Person") -> SeparateTax:
    """``person``'s tax on a separate return, on the income of the year so far."""
    taxes = _taxes([person], FilingStatus.MARRIED_FILING_SEPARATELY)
    own = taxes.ss + taxes.medicare - taxes.additional_medicare + taxes.se_tax
    return SeparateTax(max(0.0, taxes.total - own - taxes.state), max(0.0, taxes.state), own)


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


def _joint_state_tax(person: "Person", spouse: "Person", result: "TaxResult") -> float:
    """The state income tax on the couple's return ``result``; this year's is figured with the gains and losses so far netted,
    as the balance is."""
    if result.year != person.model.year:
        return result.income_tax_regional
    order = list(result.by_member)  # the head, whose state it is, first
    couple = sorted((person, spouse), key=lambda one: order.index(one.unique_id))
    return _taxes(couple, FilingStatus.MARRIED_FILING_JOINTLY).state


def _part(mine: float, theirs: float, otherwise: float) -> float:
    """``mine`` as a part (0 to 1) of the two, ``otherwise`` when neither owes any."""
    return mine / (mine + theirs) if mine + theirs > 0 else otherwise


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
    joint_tax = balance + to_come + sum(paid) - mine.own_tax - theirs.own_tax
    state_tax = _joint_state_tax(person, spouse, result)
    share = _part(mine.federal_tax, theirs.federal_tax, 0.5)
    state_share = _part(mine.state_tax, theirs.state_tax, share)
    part = mine.own_tax + share * (joint_tax - state_tax) + state_share * state_tax
    # What this person paid of the spouse's part is no refund: only what the two overpaid comes back.
    return max(part - paid[0], min(0.0, balance + to_come))
