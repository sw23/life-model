# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year's HSA contribution limit of a person (IRC §223(b)): one limit for all of their HSAs, employer money included.

Each month of HDHP coverage gives a twelfth of the self-only or of the family limit (§223(b)(1)-(2)), by the coverage of
the person's HSAs (``HealthSavingsAccount.hsa_type``). In a month in which both spouses are eligible individuals and
either has family coverage, both count as having it and the family limit is one for the two (§223(b)(5); IRS Pub. 969,
"Rules for married people"). The age-55 catch-up is each person's own and goes to their own HSA (§223(b)(3)).

The law divides a couple's family limit equally unless the spouses agree on another division. Here each spouse's half is
kept for them as far as they plan to use it (:func:`planned_contributions`), and the other spouse may put in the rest: a
couple who both contribute the most they can have half each, and one spouse alone has it all.
"""

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agents.hsa import HealthSavingsAccount

__all__ = ["HSAMonths", "contributed", "hsa_limit", "hsa_months", "planned_contributions"]


def _covers_family(accounts: "list[HealthSavingsAccount]", person: Any, year: int, month: int) -> bool | None:
    """Whether ``person``'s coverage in the month is a family's; None when they are not an eligible individual."""
    covering = [account for account in accounts if account.is_eligible_month(year, month, person)]
    return any(account.is_family for account in covering) if covering else None


def _partner(person: Any) -> Any:
    """The person's spouse, or the one who died this year."""
    return person.spouse or person.deceased_spouse_this_year


def _accounts(person: Any, partner: Any) -> "list[HealthSavingsAccount]":
    """The person's HSAs: for somebody who died, those they had paid into this year, which their spouse (``partner``)
    holds."""
    if not person.is_deceased:
        return list(person.hsas)
    return [] if partner is None else [a for a in partner.hsas if person.unique_id in a.contributed_by]


def _married_months(person: Any, partner: Any, year: int) -> range:
    """The months of ``year`` that began with ``person`` and ``partner`` married (coverage goes by a month's first day)."""
    from .profile import us_profile

    wedding = us_profile(person).married_in
    first = 1 if wedding is None or wedding[0] < year else wedding[1] + 1
    died = [p.death_period for p in (person, partner) if p.is_deceased and p.death_period[0] == year]
    return range(first, min([12, *(month for _, month in died)]) + 1)


@dataclass(frozen=True)
class HSAMonths:
    """The eligible months of a person in a year, by what they give."""

    #: Months with a self-only limit of the person's own.
    self_only: int = 0
    #: Months with a family limit of the person's own.
    family: int = 0
    #: Months whose family limit is shared with the spouse.
    shared: int = 0

    @property
    def total(self) -> int:
        return self.self_only + self.family + self.shared

    def own_twelfths(self, law: Any) -> float:
        """Twelve times what the months that are not shared give, without the catch-up."""
        return self.self_only * law.contribution_limit + self.family * law.contribution_limit_family


def hsa_months(
    person: Any, partner: Any, year: int, accounts: Any = _accounts, *, whole_year: bool = False
) -> HSAMonths:
    """The person's eligible months of ``year``, by the coverage of their HSAs and those of ``partner``, their spouse or
    the one a death this year parted them from (``accounts(person, partner)`` gives a person's). Those of somebody who
    died end with the month of the death, unless ``whole_year``."""
    mine = accounts(person, partner)
    theirs = [] if partner is None else accounts(partner, person)
    married = _married_months(person, partner, year) if mine and theirs else ()
    counts = {"self_only": 0, "family": 0, "shared": 0}
    last = 12
    if person.is_deceased and person.death_period[0] == year and not whole_year:
        last = person.death_period[1]
    for month in range(1, last + 1):
        family = _covers_family(mine, person, year, month)
        if family is None:
            continue
        spouses = _covers_family(theirs, partner, year, month) if month in married else None
        if spouses is not None and (family or spouses):
            counts["shared"] += 1
        else:
            counts["family" if family else "self_only"] += 1
    return HSAMonths(**counts)


def catch_up_twelfths(person: Any, year: int, months: HSAMonths, law: Any) -> float:
    """Twelve times the person's own age-55 catch-up for their eligible months."""
    return law.catch_up_amount * months.total if person.age_in(year) >= law.catch_up_age else 0.0


def contributed(person: Any, partner: Any = None) -> float:
    """What went into the person's HSAs this year, the employers' money included (those of somebody who died are their
    ``partner``'s now)."""
    accounts = _accounts(person, partner)
    return sum(account.contributed_by.get(person.unique_id, 0.0) for account in accounts)


def planned_contributions(person: Any, year: int) -> float:
    """What the person's paychecks, employers and standing policies are to put into their HSAs in ``year``: infinite for a
    plan of the maximum, or a savings sweep into an HSA."""
    from ...policies import MAX
    from .agents.hsa import HealthSavingsAccount
    from .payroll_deductions import PayrollDeductions

    if person.is_deceased:
        return 0.0
    jobs = [job for job in person.jobs if not job.self_employed and job.is_active_in(year)]
    planned = sum(account.employer_contribution_in(year) for account in person.hsas)
    planned += sum(
        job.payroll.hsa_employee_annual + job.payroll.hsa_employer_annual
        for job in jobs
        if isinstance(job.payroll, PayrollDeductions)
    )
    for plan in person.contribution_plans:
        if not isinstance(plan.account, HealthSavingsAccount) or not any(plan.active(year, m) for m in plan.months):
            continue
        if plan.amount_annual == MAX:
            return math.inf
        if plan.pct_of_pay is not None:
            planned += plan.pct_of_pay / 100 * sum(job.salary.base + job.salary.bonus for job in jobs)
        else:
            planned += plan.annual_target(year)
    policy = person.savings_policy
    if policy is not None and isinstance(policy.sweep_to, HealthSavingsAccount):
        return math.inf
    return planned


def hsa_limit(person: Any) -> float:
    """The most that can go into the person's HSAs this year, whoever pays it: their own months' limit and catch-up, and of
    the family limit shared with a spouse what the spouse has not used or keeps (see the module docstring)."""
    model, year = person.model, person.model.year
    law = model.year_config.accounts.hsa
    partner = _partner(person)
    months = hsa_months(person, partner, year)
    twelfths = months.own_twelfths(law) + catch_up_twelfths(person, year, months, law)
    if not months.shared:
        return twelfths / 12
    theirs = hsa_months(partner, person, year)
    shared = law.contribution_limit_family * months.shared / 12
    own = theirs.own_twelfths(law) / 12
    catch_up = catch_up_twelfths(partner, year, theirs, law) / 12
    used = contributed(partner, person) - catch_up - own
    kept = min(planned_contributions(partner, year) - catch_up - own, shared / 2)
    return twelfths / 12 + shared - min(shared, max(0.0, used, kept))
