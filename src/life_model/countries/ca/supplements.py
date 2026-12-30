# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The warning for a household that would get the Guaranteed Income Supplement or an Allowance.

The model does not pay these income-tested benefits (Old Age Security Act, Parts II and III). After each year's returns,
:func:`warn_missed` compares a family's income with the published incomes from which they stop: an OAS pensioner's
supplement, the Allowance of a pensioner's spouse from 60 to 64, and the Allowance for a survivor of those ages. A family
under its limit is warned once a run, with a note in the event log for the year. The test is a close one, not an
entitlement: it takes the year's own income, and does not ask how long someone lived in Canada.
"""

import warnings
from typing import Any

from .config import CAPensionsYear
from .oas import supplement_income
from .profile import ca_profile
from .returns import CAReturn

__all__ = ["MISSED", "missed_benefit", "warn_missed"]

#: What the warning says is missing.
MISSED = "the Guaranteed Income Supplement or the Allowance"


def _income(member: Any, year: int, law: CAPensionsYear) -> float:
    """``member``'s income for the income test, from their settled return."""
    result: CAReturn = ca_profile(member).returns[year].detail
    lines = result.lines
    left_out = lines.get("T1:11300", 0.0)
    left_out += sum(item.amount for item in result.income.items if item.entry.source == "cpp_death_benefit")
    earnings = lines.get("T1:10100", 0.0) + lines.get("T1:13500", 0.0)
    if earnings:
        # The contributions are taken off the earnings (s.2). The return deducted the enhanced and the employer's parts.
        paid = lines.get("T1:42100", 0.0) + sum(ca_profile(member).payments_for(year).contributions.values())
        paid -= lines.get("T1:44800", 0.0) + lines.get("T1:45000", 0.0)
        deducted = lines.get("T1:22200", 0.0) + lines.get("T1:22215", 0.0)
        left_out += max(0.0, paid - deducted)
        earnings -= paid
    return supplement_income(lines["T1:23600"], left_out=left_out, earnings=earnings, law=law)


def missed_benefit(members: "list[Any]", year: int, law: CAPensionsYear) -> tuple[float, float] | None:
    """The family's income for the test and the limit it is under, or None: ``members`` are the one or two spouses alive at
    the end of ``year``, with their returns settled."""
    pensions = [ca_profile(member).returns[year].detail.lines.get("T1:11300", 0.0) > 0 for member in members]
    ages = [member.age_in(year) for member in members]
    allowance = [law.allowance_earliest_age <= age < law.oas_earliest_age for age in ages]
    if len(members) == 1:
        widowed = members[0].spouse_death_year is not None
        if pensions[0]:
            limit = law.gis_income_limit_single
        elif allowance[0] and widowed:
            limit = law.survivor_allowance_income_limit
        else:
            return None
    elif all(pensions):
        limit = law.gis_income_limit_spouse_with_oas
    elif not any(pensions):
        return None
    elif allowance[pensions.index(False)]:
        limit = law.allowance_income_limit
    else:
        limit = law.gis_income_limit_spouse_without_oas
    income = sum(_income(member, year, law) for member in members)
    return (income, limit) if income < limit else None


def warn_missed(members: "list[Any]", year: int, law: "CAPensionsYear | None") -> None:
    """Warn once a run, and note in the event log, that a family would get what is not paid (see the module docstring)."""
    from ...model import Event

    if not members or law is None or law.gis_income_limit_single is None:
        return
    model = members[0].model
    warned = model.country_state("CA").setdefault("supplements_missed", set())
    if any(member.unique_id in warned for member in members):
        return
    found = missed_benefit(members, year, law)
    if found is None:
        return
    warned.update(member.unique_id for member in members)
    names = " and ".join(member.name for member in members)
    model.event_log.add(
        Event(
            f"{names} may qualify for {MISSED}, which is not modeled: income of {found[0]:,.0f} CAD in {year} is under "
            f"{found[1]:,.0f}"
        )
    )
    warnings.warn(
        f"{names}'s income is low enough in at least one year for {MISSED}, which the model does not pay: "
        "the run leaves out income the household could apply for (the event log names the year).",
        UserWarning,
        stacklevel=1,
    )
