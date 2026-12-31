# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Last year's tax, as the estimated tax rules read it (IRC §6654(d)(1)(B)(ii); Form 2210, line 8).

It is the tax on the return for the year before when the same people file this year's. When they do not (Treas. Reg.
§1.6654-2(e); 2025 Instructions for Form 2210, line 8; Pub. 505, chapter 2, "Married Taxpayers"):

* **A joint return after separate ones** (a marriage, or a year without the election of separate returns) goes by both
  spouses' taxes added together. The $150,000 test of the 110% rule reads the income "shown on the return"
  (§6654(d)(1)(C)(i)), and what the regulation and the instructions add is the taxes "as figured earlier", so 100% or 110%
  applies to each earlier return by its own income (:func:`~life_model.countries.us.tax.payments.required_for_last_year`).
* **A return without the spouse after a joint one** (after the spouse's death, or with separate returns elected) goes by the
  filer's part of the joint tax: what they would have paid on a separate return, over what the two would have paid. The
  $150,000 test reads the income on the joint return. A qualifying surviving spouse goes by their part as well: the
  instructions name only single, head of household and married filing separately for the rule, but the regulation applies it
  to "a taxpayer filing a separate return", which the surviving spouse's is.

The part is figured when the joint return is settled (:func:`parts_of_joint_tax`), while the year's income is at hand,
if next year's returns will be separate by a death or an election already made and somebody on it pays during the year. A
couple who part ways otherwise each have their share of the joint tax by each one's income (``Person._part_of_return``), and a
widow(er) of a couple who paid nothing during the year all of the tax. (An estate goes by separate taxes and by what each has
paid: :mod:`~life_model.countries.us.joint_return`.)
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ...tax.income import preserved_income
from .profile import SEPARATE_RETURNS, us_profile
from .tax.federal import FilingStatus
from .tax.payments import required_for_last_year

if TYPE_CHECKING:
    from ...config.financial_config import FinancialConfig
    from ...people.person import Person
    from .filing_unit import USFilingUnit
    from .tax.return_record import TaxReturn

__all__ = [
    "given_for_joint_return",
    "given_last_year",
    "given_last_years_returns",
    "last_year_for_estimates",
    "last_years_returns",
    "parts_of_joint_tax",
]


def _own_part(person: "Person", last: "TaxReturn", filers: "Sequence[Person]", with_them: "Sequence[Person]") -> float:
    """The part (0 to 1) of ``last``, a return of ``filers``, that is ``person``'s on a return ``with_them``."""
    others = [filer for filer in filers if filer is not person]
    if all(any(other is filer for filer in with_them) for other in others):
        return 1.0
    recorded = us_profile(person).part_of_joint_tax
    if recorded is not None and recorded[0] == last.year:
        return recorded[1]
    if others[0].is_deceased:
        return 1.0
    from .tax_system import US_TAX_SYSTEM

    part = person._part_of_return(US_TAX_SYSTEM, others[0])
    return 1.0 if part is None else part


def given_last_year(person: "Person", year: int) -> "tuple[float | None, float | None]":
    """The tax and the AGI of ``person``'s return of the year before ``year`` as the household gives them, for a run that filed
    none: of their estimated tax policy (``EstimatedPayments.prior_year_tax`` and ``prior_year_agi``), else of their returns from
    before the run (``USProfile.returns_before_run``). None: not known."""
    record = us_profile(person)
    policy = record.estimated_payments
    if policy is not None and policy.prior_year_tax is not None:
        return policy.prior_year_tax, policy.prior_year_agi
    return record.returns_before_run.get(year - 1, (None, None))


def given_last_years_returns(filers: "Sequence[Person]", year: int) -> "list[tuple[float, float | None]]":
    """The tax and the AGI, as the household gives them (:func:`given_last_year`), of each of last year's returns that the
    return of ``filers`` for ``year`` goes by: a couple's joint one, which either spouse can have, or both spouses' when each
    filed their own before a wedding this year."""
    known = [given_last_year(person, year) for person in filers]
    given = [(tax, agi) for tax, agi in known if tax is not None]
    return given if _married_this_year(filers) else given[:1]


def _married_this_year(filers: "Sequence[Person]") -> bool:
    """Whether the two ``filers`` married in this year of the run."""
    model = filers[0].model
    start = (model.start_year, model.start_month)
    return len(filers) == 2 and any(
        spouse is filers[1] and wedding is not None and wedding >= start and wedding[0] == model.year
        for spouse, wedding in us_profile(filers[0]).marriages
    )


def given_for_joint_return(person: "Person", year: int) -> "tuple[float, float | None] | None":
    """The tax and the AGI that the joint return of ``person`` and their spouse for ``year`` goes by, as one return
    (:func:`given_last_years_returns`). None when they file none, or neither has a tax."""
    spouse = person.spouse
    if spouse is None or us_profile(person).filing_status is not FilingStatus.MARRIED_FILING_JOINTLY:
        return None
    couple = sorted((person, spouse), key=lambda one: one.unique_id)  # (as on the return: in construction order)
    return _as_one(given_last_years_returns(couple, year), person.model.config)


def last_years_returns(filers: "Sequence[Person]", year: int) -> list[tuple[float, float]]:
    """The Form 2210 tax and the AGI of each return of the year before that the estimated tax of ``year``'s return of
    ``filers`` goes by, a full year's for a return that covers fewer months. Empty when nobody filed for that year."""
    returns: list[tuple[float, float]] = []
    seen: list[TaxReturn] = []
    for person in filers:
        record = us_profile(person)
        last = record.tax_returns.get(year - 1)
        if last is None or any(last is other for other in seen):
            continue
        seen.append(last)
        household = record.return_households.get(last.year)
        part = 1.0 if household is None else _own_part(person, last, household.filers, filers)
        tax = record.full_year_tax.get(last.year, last.tax_for_estimates)
        returns.append((tax * part, record.full_year_agi.get(last.year, last.agi)))
    return returns if len(returns) < 2 else [(max(0.0, tax), agi) for tax, agi in returns]


def last_year_for_estimates(filers: "Sequence[Person]", year: int) -> tuple[float, float] | None:
    """:func:`last_years_returns` as the tax and the AGI of one return, which a saved household states
    (``EstimatedPayments.prior_year_tax`` and ``prior_year_agi``). For two returns it is the one with the higher AGI of the
    two that asks for the same payment: their taxes added, but when only one of them is over the $150,000 of the 110% rule,
    the other's tax counts for less (1/1.1). None when nobody filed for the year before."""
    return _as_one(last_years_returns(filers, year), filers[0].model.config)


def _as_one(
    returns: "Sequence[tuple[float, float | None]]", config: "FinancialConfig"
) -> "tuple[float, float | None] | None":
    """The one return that asks for the same payment as ``returns``. None without any."""
    if len(returns) < 2:
        return returns[0] if returns else None
    tax, agi = sum(tax for tax, _ in returns), max((agi for _, agi in returns if agi is not None), default=None)
    required = required_for_last_year(returns, separate=False, config=config)
    as_one = required_for_last_year([(tax, agi)], separate=False, config=config)
    return (tax * required / as_one if required < as_one else tax), agi


def _status_next_year(unit: "USFilingUnit") -> FilingStatus | None:
    """The status of the separate returns that the two members of a joint return file next year, None when they file
    jointly again (or nobody is left to)."""
    if len(unit.members) != 2:
        return None
    from .filing_unit import unmarried_status
    from .tax.household import has_dependent_child

    living = unit.living_members
    if len(living) == 1:
        if has_dependent_child(living[0]):
            return FilingStatus.QUALIFYING_SURVIVING_SPOUSE
        return unmarried_status(living[0]) or FilingStatus.SINGLE
    year = unit.members[0].model.year + 1
    if living and any(us_profile(member).election(SEPARATE_RETURNS, year) for member in living):
        return FilingStatus.MARRIED_FILING_SEPARATELY
    return None


def parts_of_joint_tax(unit: "USFilingUnit") -> "dict[int, float] | None":
    """Each member's part of the tax on ``unit``'s joint return, by ``unique_id``, on the members' ledgers as they stand:
    their tax on a separate return with next year's filing status, over the two such taxes (Pub. 505, "2025 joint return
    and 2026 separate returns"). None when the two file together again next year, or nobody on the return pays tax during
    the year. The ledgers are put back."""
    status = _status_next_year(unit) if unit.pays_during_year else None
    if status is None:
        return None
    from .filing_unit import USFilingUnit, tax_for_estimates

    taxes = {}
    with preserved_income(unit.members):
        for member in unit.members:
            alone = USFilingUnit([member], status)
            alone.year_over_months = unit.year_over_months
            taxes[member.unique_id] = max(0.0, tax_for_estimates(alone.get_income_taxes_due()))
    total = sum(taxes.values())
    return {key: tax / total if total > 0 else 0.5 for key, tax in taxes.items()}
