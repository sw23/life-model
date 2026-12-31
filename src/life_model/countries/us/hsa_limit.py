# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year's HSA contribution limit of a person (IRC §223(b)): one limit for all of their HSAs, employer money included.

Each month of HDHP coverage gives a twelfth of the self-only or of the family limit (§223(b)(1)-(2)), by the coverage
that the HSAs opened for the person state (``HealthSavingsAccount.hsa_type``). An HSA inherited from a spouse is the
survivor's own (§223(f)(8)(A)) and can take their contributions, but the coverage it was opened with was the late spouse's.
In a month in which both spouses are eligible individuals and
either has family coverage, both count as having it and the family limit is one for the two (§223(b)(5); IRS Pub. 969,
"Rules for married people"). The age-55 catch-up is each person's own and goes to their own HSA (§223(b)(3)).

The law divides a couple's family limit equally unless the spouses agree on another division. Here each spouse's half is
kept for them as far as their employers, paychecks and standing policies can use it (:func:`planned_contributions`), and
the other spouse may put in the rest: a couple who both contribute the most they can have half each, and one spouse alone
has it all. A spouse whose plan has put in less than planned so far, for want of cash, is taken to go on at that pace, and
what that leaves is the other's as far as their plan wants it. The division of a month goes by the contributions before
it, and what a spouse has left to the other they do not also keep, so it does not depend on which spouse's come first.
In the last month a plan paid from the bank can pay in, what the bank has decides instead: what it cannot pay is the
other's, so a couple who both contribute the most they can use the whole limit however late in the year the cash comes.

An account's own override (``contribution_limit_annual``) is taken as given: what the plans put in under it, also beyond
half, comes off what the other spouse may put in. If its cash comes only after the couple's other accounts have used what
it could not pay, it takes only what they have left of the limits (:func:`override_room`). Only overrides that together are
more than the limits can take a person or a couple over them, and the invariant checker reports that.

What a plan puts in within its limit can still depend on which spouse's comes first when cash is short: a plan paid from the
bank holds back the tax the couple still owes (:func:`~life_model.policies.available_cash_after_tax`), which is less once the
other spouse's contribution of the month is in. Among random couples short of cash that moves about 5 in 100, mostly by less
than 5 dollars a year (46 at most in 900 couples).
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .ira_year import in_dollars

if TYPE_CHECKING:
    from .agents.hsa import HealthSavingsAccount

__all__ = [
    "HSAMonths",
    "catch_up_twelfths",
    "contributed",
    "hsa_limit",
    "hsa_months",
    "override_room",
    "planned_contributions",
]

#: ``(year, month)``.
Period = tuple[int, int]


def _died(person: Any, known: Period | None) -> Period | None:
    """The month of the person's death, if they have died (by ``known``, when given)."""
    died = person.death_period if person.is_deceased else None
    return None if died is not None and known is not None and died > known else died


def _spouse_in(person: Any, month: Period, known: Period | None) -> Any:
    """Whom the person was married to as ``month`` began (coverage goes by a month's first day): a marriage counts from the
    month after the wedding through that of a death. See :func:`hsa_months` for ``known``."""
    from .profile import us_record

    record = us_record(person)
    marriages = [] if record is None else record.marriages
    if person.spouse is not None and all(spouse is not person.spouse for spouse, _ in marriages):
        marriages = [*marriages, (person.spouse, None)]  # before the person had a U.S. record
    for spouse, wedding in marriages:
        if wedding is not None and (month <= wedding or (known is not None and wedding > known)):
            continue
        if all(died is None or month <= died for died in (_died(person, known), _died(spouse, known))):
            return spouse
    return None


def _covers_family(person: Any, year: int, month: int) -> bool | None:
    """Whether ``person``'s coverage in the month is a family's; None when they are not an eligible individual."""
    from .profile import us_record

    record = us_record(person)
    opened = [] if record is None else record.hsas_opened
    covering = [account for account in opened if account.is_eligible_month(year, month)]
    return any(account.is_family for account in covering) if covering else None


@dataclass(frozen=True)
class HSAMonths:
    """The eligible months of a person in a year, by what they give."""

    #: Months with a self-only limit of the person's own.
    self_only: int = 0
    #: Months with a family limit of the person's own.
    family: int = 0
    #: Months whose family limit is shared with a spouse, by spouse.
    shared: dict[Any, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return self.self_only + self.family + sum(self.shared.values())

    def own_twelfths(self, law: Any) -> float:
        """Twelve times what the months that are not shared give, without the catch-up."""
        return self.self_only * law.contribution_limit + self.family * law.contribution_limit_family

    def shared_with(self, spouse: Any, law: Any) -> float:
        """The family limit shared with ``spouse``."""
        return law.contribution_limit_family * self.shared.get(spouse, 0) / 12


def hsa_months(person: Any, year: int, known: Period | None = None) -> HSAMonths:
    """The person's eligible months of ``year``, by the coverage of their HSAs and of their spouse's in the month. Those of
    somebody who died end with the month of the death. With ``known``, as it was to be expected in that month: without the
    weddings and deaths after it."""
    self_only = family = 0
    shared: dict[Any, int] = {}
    died = _died(person, known)
    for month in range(1, 13):
        if died is not None and (year, month) > died:
            break
        covers_family = _covers_family(person, year, month)
        if covers_family is None:
            continue
        spouse = _spouse_in(person, (year, month), known)
        spouses = None if spouse is None else _covers_family(spouse, year, month)
        if spouses is not None and (covers_family or spouses):
            shared[spouse] = shared.get(spouse, 0) + 1
        elif covers_family:
            family += 1
        else:
            self_only += 1
    return HSAMonths(self_only, family, shared)


def catch_up_twelfths(person: Any, year: int, months: HSAMonths, law: Any) -> float:
    """Twelve times the person's own age-55 catch-up for their eligible months."""
    return law.catch_up_amount * months.total if person.age_in(year) >= law.catch_up_age else 0.0


def _accounts(person: Any) -> list:
    """The HSAs that may have taken a contribution for the person this year, whoever holds them now."""
    from .profile import us_record

    record = us_record(person)
    held = person.model.registries.hsa_accounts.get_all_items()
    return list({id(a): a for a in [*held, *(() if record is None else record.hsas_opened)]}.values())


def contributed(person: Any) -> float:
    """What went into the person's HSAs this year, the employers' money included."""
    return sum(account.contributed_ytd_by.get(person.unique_id, 0.0) for account in _accounts(person))


def _contributed_before(person: Any, month: int) -> float:
    """What of :func:`contributed` went in before ``month`` (0: the start of the year)."""
    paid = [item for a in _accounts(person) for item in a.contributed_by.get(person.unique_id, {}).items()]
    return sum(amount for when, amount in paid if when < month)


def _payers(person: Any, month: Period) -> list:
    """The person's W-2 jobs that pay in ``month``."""
    return [
        job
        for job in person.jobs
        if not (job.self_employed or job.retired)
        and (job.start is None or job.start <= month)
        and (job.end is None or month <= job.end)
    ]


def planned_contributions(person: Any, year: int, most: float, *, overridden: bool = False) -> list[float]:
    """What the person's employers, paychecks and standing policies are to put into their HSAs in ``year``: at its start
    (index 0), then in each month. A plan of the maximum, and a savings sweep into an HSA, fill up to ``most``; a payroll
    plan pays only in the months of a paycheck, into the person's first HSA; and an account takes no more than its
    override. Whether the bank has the cash is not looked at. ``overridden``: only what goes into accounts with one."""
    from ...policies import MAX
    from .payroll_deductions import PayrollDeductions

    planned = [0.0] * 13
    hsas = [] if person.is_deceased else person.hsas
    if not hsas:
        return planned
    model = person.model
    paid_into = model.registries.hsa_accounts.first(person)
    simulated = range(model.start_month if year == model.start_year else 1, 13)
    by_account = {id(account): [0.0] * 13 for account in hsas}
    #: Plans up to a limit: the account, the months they spread it over, and those in which they pay.
    fills: list[tuple[HealthSavingsAccount, list[int], list[int]]] = []

    for account in hsas:
        by_account[id(account)][0] += account.employer_contribution_in(year)
    payers = {month: _payers(person, (year, month)) for month in simulated}
    for month, jobs in payers.items():
        for job in jobs:
            if isinstance(job.payroll, PayrollDeductions):
                a_year = job.payroll.hsa_employee_annual + job.payroll.hsa_employer_annual
                by_account[id(paid_into)][month] += a_year / 12
    for plan in person.contribution_plans:
        payroll = plan.source == "payroll"
        if id(plan.account) not in by_account or (payroll and plan.account is not paid_into):
            continue
        active = [month for month in plan.months if month in simulated and plan.active(year, month)]
        paying = [month for month in active if payers[month]] if payroll else active
        if plan.amount_annual == MAX:
            fills.append((plan.account, active, paying))
            continue
        for month in paying:
            if plan.pct_of_pay is not None:
                jobs = payers[month][:1] if payroll else payers[month]
                pay = sum(j.salary.base / 12 + (j.salary.bonus if month == j.salary.bonus_month else 0) for j in jobs)
                amount = plan.pct_of_pay / 100 * pay
            elif payroll:
                amount = float(plan.amount_annual or 0.0) / len(plan.months)
            else:
                amount = plan.annual_target(year) / len(active)
            by_account[id(plan.account)][month] += amount
    policy = person.savings_policy
    if policy is not None and id(policy.sweep_to) in by_account and not fills:
        first, last = policy.start_year or year, policy.end_year or year
        fills += [(policy.sweep_to, [0], [0])] if first <= year <= last else []

    for account, spread, paying in fills:
        limit = account.own_override
        left = most - sum(map(sum, by_account.values())) if limit is None else limit - sum(by_account[id(account)])
        for position, when in enumerate(spread):
            if when in paying and left > 0:
                part = left / (len(spread) - position)
                by_account[id(account)][when] += part
                left -= part
    for account in hsas:
        amounts, limit = by_account[id(account)], account.own_override
        if overridden and limit is None:
            continue
        total = sum(amounts)
        share = 1.0 if limit is None or total <= limit else limit / total
        planned = [before + amount * share for before, amount in zip(planned, amounts, strict=True)]
    return planned


def _apart_from(person: Any, spouse: Any, year: int, law: Any) -> float:
    """The person's limit without the family limit shared with ``spouse``: their own months, their catch-up, and what is
    left of a limit shared with another spouse they had this year."""
    months = hsa_months(person, year)
    limit = (months.own_twelfths(law) + catch_up_twelfths(person, year, months, law)) / 12
    for other in months.shared:
        if other is not spouse:
            shared = months.shared_with(other, law)
            limit += shared - min(shared, max(0.0, contributed(other) - _apart_from(other, person, year, law)))
    return limit


@dataclass(frozen=True)
class _Claim:
    """A spouse's claim on the family limit shared with the other."""

    #: What their plans can use of it this year, at most half or what an override lets them.
    share: float
    #: The part of :attr:`share` that they are not going to use, at the pace so far or for want of cash.
    unused: float
    #: What their plans would use if it were all theirs.
    wants: float
    #: What they have used.
    used: float


def _overridden(person: Any, spouse: Any, year: int, shared: float, law: Any) -> float:
    """What the person's plans put into accounts with an override of the limit ``shared`` with ``spouse``, however it is
    divided."""
    if all(account.own_override is None for account in person.hsas):
        return 0.0
    apart = _apart_from(person, spouse, year, law)
    return min(shared, max(0.0, sum(planned_contributions(person, year, apart + shared, overridden=True)) - apart))


def _paid_in_last_month(person: Any, now: int, planned: list[float], needed: float) -> float | None:
    """What the person puts in in the month ``now`` (0: at the start of the year) when it is the last of the year for a
    plan or sweep paid from the bank: what has gone in this month and what the bank can still pay, up to the ``needed`` rest
    of the year's plan. None in any other month."""
    if sum(planned[now + 1 :]) >= 0.005:
        return None
    from ...policies import available_cash_after_tax

    model, hsas = person.model, person.hsas
    policy = person.savings_policy
    if now == 0:
        if policy is None or not any(policy.sweep_to is account for account in hsas):
            return None
        bank = policy.source_bank
        cash = max(0.0, (person.usable_bank_balance if bank is None else bank.balance) - policy.cash_floor)
    else:
        plans = [
            plan
            for plan in person.contribution_plans
            if plan.source == "bank"
            and any(plan.account is account for account in hsas)
            and now in plan.months
            and plan.active(model.year, now)
        ]
        if not plans:
            return None
        if all(plan.pct_of_pay is not None for plan in plans):
            needed = min(needed, planned[now])  # a share of pay does not catch up
        cash = available_cash_after_tax(person)
        if model.multi_currency:
            from ...people.payment_unit import PaymentUnit

            cash = in_dollars(model, cash, PaymentUnit.for_member(person).currency)
    paid = sum(account.contributed_by.get(person.unique_id, {}).get(now, 0.0) for account in _accounts(person))
    return min(needed, paid + cash)


def _claim(person: Any, spouse: Any, year: int, shared: float, law: Any, ask_bank: bool) -> _Claim:
    """The person's :class:`_Claim` on the limit ``shared`` with ``spouse`` (``ask_bank``: see :func:`hsa_limit`)."""
    model = person.model
    apart = _apart_from(person, spouse, year, law)
    left = shared - _overridden(spouse, person, year, shared, law)
    most = max(min(shared / 2, left), _overridden(person, spouse, year, shared, law))
    now = 0 if model.current_stage == "on_year_start" else model.month
    before = _contributed_before(person, now)
    planned = planned_contributions(person, year, apart + most)
    due, to_come = sum(planned[:now]), sum(planned[now:])
    pace = min(1.0, max(0.0, before / due)) if due > 0 else 1.0
    share = min(most, max(0.0, due + to_come - apart))
    expected = _paid_in_last_month(person, now, planned, share + apart - before) if ask_bank else None
    if expected is None:
        expected = pace * to_come
    unused = share - min(share, max(0.0, before + expected - apart))
    return _Claim(
        share,
        unused if unused >= 0.005 else 0.0,
        max(0.0, sum(planned_contributions(person, year, apart + shared)) - apart),
        max(0.0, contributed(person) - apart),
    )


def _passed_on(giver: _Claim, taker: _Claim, shared: float) -> float:
    """What ``taker`` gets of what ``giver`` is not going to use: as far as their own plans want more than the limit
    leaves them. Two spouses who are both behind each pass on what they are behind."""
    return min(giver.unused, max(0.0, taker.wants - (shared - giver.share)))


def hsa_limit(person: Any, *, ask_bank: bool = True) -> float:
    """The most that can go into the person's HSAs this year, whoever pays it: their own months' limit and catch-up, and of
    the family limit shared with a spouse what the spouse has not used or keeps (see the module docstring).

    What the bank has in the last month of a plan is what the tax the year still owes leaves of it. A projection of that
    tax, which counts the contributions to come, asks without it (``ask_bank=False``): the plans go on at the pace so far."""
    model, year = person.model, person.model.year
    law = model.year_config.accounts.hsa
    spouse = person.spouse
    limit = _apart_from(person, spouse, year, law)
    shared = 0.0 if spouse is None else hsa_months(person, year).shared_with(spouse, law)
    if not shared:
        return limit
    mine = _claim(person, spouse, year, shared, law, ask_bank)
    theirs = _claim(spouse, person, year, shared, law, ask_bank)
    received, given = _passed_on(theirs, mine, shared), _passed_on(mine, theirs, shared)
    divided = shared - theirs.share + received - given
    if given:
        # What the person has given up is the spouse's for the month, whichever of the two contributes first in it.
        divided = min(divided, shared - min(theirs.wants, shared - mine.share + given - received))
    return limit + max(0.0, min(divided, shared - theirs.used))


def override_room(account: "HealthSavingsAccount", *, ask_bank: bool = True) -> float:
    """What can still go into ``account``, which has an override of its limit: the rest of the override, but no more than
    what the person and the spouse have left of their limits, or of their overrides when those are more (``ask_bank``: see
    :func:`hsa_limit`)."""
    person, override = account.person, account.own_override or 0.0
    room = max(0.0, override - account.contributions_ytd)
    model, year = person.model, person.model.year
    law = model.year_config.accounts.hsa
    spouse = person.spouse
    limit = _apart_from(person, spouse, year, law)
    shared = 0.0 if spouse is None else hsa_months(person, year).shared_with(spouse, law)
    given = sum(other.own_override or 0.0 for other in person.hsas)
    used = contributed(person)
    if shared:
        apart = _apart_from(spouse, person, year, law)
        given += max(0.0, sum(other.own_override or 0.0 for other in spouse.hsas) - apart)
        used += max(0.0, contributed(spouse) - apart)
    left = max(limit + shared, given) - used
    if shared and given <= limit + shared and sum(planned_contributions(person, year, limit + shared, overridden=True)):
        # A plan pays in under the division, so that the month's contributions do not depend on whose comes first.
        left = min(left, hsa_limit(person, ask_bank=ask_bank) - contributed(person))
    return min(room, max(0.0, left))
