# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. pack's invariants: rules a correct U.S. year satisfies, run with the neutral ones in
:mod:`life_model.invariants` for a model that involves the U.S.

* ``contribution_limits`` (after ``no_draw_above_cash_floor``): 401(k) elective deferrals (402(g) + catch-up),
  415(c) annual additions per plan, IRA and HSA contributions stay within the year's limits, and what the IRAs keep
  within the return's compensation;
* ``rmd_minimum`` (after ``payroll_maximums``): from the start age, each pre-tax IRA/401(k) paid out at least the
  prior year-end pre-tax balance over the Uniform Lifetime Table (or joint life) divisor (from the year-start snapshot
  of the pre-tax balances, :func:`pretax_balances`);
* ``ira_basis``: the year's Forms 8606 are what the year's records make of them, and the nondeductible contributions left
  in the IRAs are last year's with the year's, less what those forms left untaxed; so are the charitable distributions that
  the contributions deducted since the age of 70½ tax;
* ``taxes_non_negative``: no tax line is negative, and federal tax is negative only by refundable credits;
* ``deduction_choice``: every return deducts the larger of the standard and the itemized deductions, or the smaller
  one where that lowers the total tax (plus the deductions taken on top of either);
* ``return_identities``: the Form 1040 identities of each :class:`~life_model.countries.us.tax.return_record.TaxReturn`.

The last four run in that order after ``rmd_minimum``.
"""

import math
from typing import TYPE_CHECKING, Any

from ...invariants import MONEY_TOLERANCE, Violation, YearContext, snapshots_at_year_start
from ...ledger import FlowKind

if TYPE_CHECKING:
    from ...model import LifeModel


def _contributor(entry: Any, account: Any) -> int | None:
    """Who had ``account`` when ``entry`` was paid into it: a contribution names them, and a death may have passed the
    account on since. One that names nobody is the account's owner's."""
    if entry.agent_id is not None:
        return entry.agent_id
    return getattr(getattr(account, "person", None), "unique_id", None)


def contributions_by(ctx: YearContext) -> dict[str, dict[int | None, float]]:
    """``{account label: {person_id: dollars}}`` of contributions (employee and employer) this year."""
    from .employer_plans import AFTER_TAX_401K_CAUSE, SELF_EMPLOYED_EMPLOYER_CAUSE

    agents = ctx.agents_by_label()

    out: dict[str, dict[int | None, float]] = {}
    for entry in ctx.entries:
        if entry.kind != FlowKind.CONTRIBUTION.value or entry.to_account is None:
            continue
        if entry.cause in (SELF_EMPLOYED_EMPLOYER_CAUSE, AFTER_TAX_401K_CAUSE):
            continue  # employer money (SEP / profit sharing) or after-tax 401k money: 415(c) only, below
        by_person = out.setdefault(entry.to_account, {})
        person_id = _contributor(entry, agents.get(entry.to_account))
        by_person[person_id] = by_person.get(person_id, 0.0) + entry.amount
    return out


def return_compensation(filed: Any) -> float:
    """The compensation on a return that IRA contributions are held to (IRC §219(b)(1)(B), (c), (f)(1)): wages, and each
    business's profit less the deductions for half the self-employment tax and the owner's plan."""
    business = sum(max(0.0, line.self_employment_income) for line in filed.fica)
    business -= filed.self_employment_tax_deduction + filed.adjustments.get("self_employed_plan", 0.0)
    return filed.wages + max(0.0, business)


def _over_compensation(
    ctx: YearContext, paid_in: "dict[int | None, dict[bool, list[tuple[Any, float]]]]"
) -> list[Violation]:
    """The returns whose members put more in IRAs (``paid_in``: by person and whether to a Roth IRA, the accounts with the
    contributions), after what was taken out again at the year end, than
    their compensation (:func:`return_compensation`). Left out are:

    * the year a run starts within, whose earlier pay the model does not know;
    * a return that excludes foreign earned income, which does not show the compensation left;
    * those to traditional or to Roth IRAs of somebody who has nothing left in them, nor in a Roth IRA of what was converted
      from them (there was nothing more to take out: :func:`_kept`)."""
    from .compensation import compensation_known
    from .cross_border import EXCLUSION_SOURCE
    from .tax.returned_contributions import EXCESS_TRADITIONAL_OVER_COMPENSATION, RETURNED_IRA_CONTRIBUTIONS

    if not compensation_known(ctx.model, ctx.year):
        return []
    people = ctx.people()
    returned: dict[tuple[int | None, bool], dict[str, float]] = {}
    for entry in ctx.entries:
        if entry.cause in RETURNED_IRA_CONTRIBUTIONS and entry.from_account is not None:
            key = entry.agent_id, entry.cause != EXCESS_TRADITIONAL_OVER_COMPENSATION
            by_account = returned.setdefault(key, {})
            by_account[entry.from_account] = by_account.get(entry.from_account, 0.0) + entry.amount
    violations = []
    for r in ctx.returns:
        kept = sum(
            _kept(ctx, accounts, returned.get((member, roth), {}))
            for member in r.member_ids
            if member in people
            for roth, accounts in paid_in.get(member, {}).items()
        )
        if kept <= MONEY_TOLERANCE or EXCLUSION_SOURCE in r.other_income_by_source:
            continue
        compensation = return_compensation(r)
        if kept > compensation + MONEY_TOLERANCE:
            violations.append(
                Violation(
                    ctx.year,
                    "contribution_limits",
                    f"IRA contributions over the year's compensation: {kept:,.2f} contributed, limit {compensation:,.2f}",
                    amount=kept - compensation,
                    person_id=r.member_ids[0],
                )
            )
    return violations


def _kept(ctx: YearContext, accounts: "list[tuple[Any, float]]", returned: "dict[str, float]") -> float:
    """What the IRAs ``accounts``, or whoever has their money, keep of the year's contributions to them, less those
    ``returned`` (by the account they came out of). Of those to an IRA that has money at the year end, all; of those to an empty
    one at most what Roth IRAs still have of what was converted from it after a contribution."""
    from ...ledger import account_label
    from .ira_year import money_of
    from .tax.returned_contributions import (
        EXCESS_TRADITIONAL_OVER_COMPENSATION,
        conversions_after_contributions,
    )

    kept = sum(amount for _, amount in accounts) - sum(returned.values())
    lines = ctx.balances.closing.lines
    holders = {account_label(account): account_label(money_of(account)) for account, _ in accounts}
    held = set(holders.values())
    if all(lines.get(holder, 0.0) > MONEY_TOLERANCE for holder in held):
        return kept
    in_money = 0.0
    empty: dict[str | None, float] = {}  # what was put in each IRA that is empty now, less what came back from it
    for account, amount in accounts:
        label = account_label(account)
        amount -= returned.get(holders[label], 0.0)
        if lines.get(holders[label], 0.0) > MONEY_TOLERANCE:
            in_money += amount
        else:
            empty[label] = max(0.0, amount)
    # Whether Roth IRAs, or what an heir has of them, gave something back.
    gave_back = any(e.cause == EXCESS_TRADITIONAL_OVER_COMPENSATION and e.from_account not in held for e in ctx.entries)
    moved = {entry.seq: entry for entry in ctx.entries if entry.kind == FlowKind.TRANSFER.value}
    after = {entry.seq: entry for entry in conversions_after_contributions(ctx.entries, set(holders))}
    converted = 0.0
    agents = ctx.agents_by_label()

    def holder_of(label: "str | None") -> "str | None":
        """The label of the account that has the money of the one with ``label`` now."""
        agent = agents.get(label)
        return label if getattr(agent, "passed_to", None) is None else account_label(money_of(agent))

    def contributed(entries: "list[Any]", most: float) -> float:
        """At most ``most`` of the contributions that ``entries`` moved out of the empty IRAs, which are counted once."""
        found = 0.0
        for entry in entries:
            part = min(most - found, entry.amount, empty.get(entry.from_account, 0.0))
            if part > 0:
                empty[entry.from_account] -= part
                found += part
        return found

    for conversion in _conversions(ctx):
        transfers = [moved[seq] for seq in conversion.transfers if seq in moved]
        came = [after.pop(entry.seq) for entry in transfers if entry.seq in after]
        if not came:
            continue
        # What the note counts as given back, if the ledger shows any of it, was of the contributions.
        returned_from_it = sum(entry.amount for entry in transfers) - conversion.amount
        total = sum(entry.amount for entry in came)
        if gave_back:
            in_money -= returned_from_it - contributed(came, returned_from_it)
            # An empty Roth IRA has given back what there was.
            there = sum(lines.get(roth, 0.0) for roth in {holder_of(entry.to_account) for entry in came})
            converted += contributed(came, max(0.0, min(total - returned_from_it, conversion.lot.amount, there)))
        else:
            converted += contributed(came, min(total, conversion.lot.amount + returned_from_it))
    if not gave_back:
        # Those of a year whose notes are gone, all of which could have been given back, and no withdrawals.
        roths = {label for label, agent in agents.items() if hasattr(agent, "conversions")}
        converted += contributed([entry for entry in after.values() if entry.to_account in roths], math.inf)
    return min(kept, max(0.0, in_money) + converted)


def _conversions(ctx: YearContext) -> "list[Any]":
    """The conversions to Roth IRAs that people's records note of the year: those of the last year that ended have it."""
    years = [noted_ira_year(person, ctx.year) for person in ctx.people().values()]
    return [d for year in years if year is not None for d in year.distributions if d.transfers and d.lot is not None]


def contribution_limits(ctx: YearContext) -> list[Violation]:
    """Contributions stay within the year's limits: 402(g) elective deferrals (plus the age-50
    catch-up) across a person's 401(k)s, 415(c) annual additions per employer (the dollar limit, without the
    catch-up), the shared IRA limit (plus the age-50 catch-up) and the return's compensation
    (:func:`_over_compensation`), and the HSA limit for the coverage (plus the age-55 catch-up), a twelfth of each for
    every month of HDHP coverage, over a person's HSAs and, for the family limit, over a couple's
    (:func:`_hsa_excess`). What somebody who died had contributed is held to their own limits, whoever has the
    account now."""
    from .accounts import job_401k_catch_up_limit, regular_401k_deferrals
    from .agents.hsa import HealthSavingsAccount
    from .agents.job401k import Job401kAccount
    from .agents.roth_ira import RothIRA
    from .agents.traditional_ira import TraditionalIRA

    config = ctx.model.config_for_year(ctx.year)
    params = ctx.model.tax_params_for_year(ctx.year)
    agents = ctx.agents_by_label()
    people: dict[int | None, Any] = dict(ctx.people().items())
    deferrals: dict[int | None, float] = {}
    ira: dict[int | None, float] = {}
    ira_accounts: dict[int | None, dict[bool, list[tuple[Any, float]]]] = {}
    hsa: dict[int | None, tuple[float, list[Any]]] = {}
    # By employer (a job's employer record, or a plan of its own): the 401(k)s, their deferrals and the other additions,
    # and whose they are.
    additions: dict[int | str, tuple[list[str], float, float, int | None]] = {}

    def add_to_plan(label: str, person_id: int | None, deferred: float, other: float) -> None:
        job = getattr(agents.get(label), "job", None)
        employer = label if job is None else id(job.employer_pay)
        labels, deferrals_there, others_there, worker = additions.get(employer, ([], 0.0, 0.0, person_id))
        labels = labels if label in labels else [*labels, label]
        additions[employer] = (labels, deferrals_there + deferred, others_there + other, worker)

    for label, by_person in contributions_by(ctx).items():
        account = agents.get(label)
        for person_id, amount in by_person.items():
            if isinstance(account, Job401kAccount):
                add_to_plan(label, person_id, amount, 0.0)
                deferrals[person_id] = deferrals.get(person_id, 0.0) + amount
            elif isinstance(account, (TraditionalIRA, RothIRA)):
                ira[person_id] = ira.get(person_id, 0.0) + amount
                by_kind = ira_accounts.setdefault(person_id, {})
                by_kind.setdefault(isinstance(account, RothIRA), []).append((account, amount))
            elif isinstance(account, HealthSavingsAccount):
                paid, accounts = hsa.get(person_id, (0.0, []))
                hsa[person_id] = (paid + amount, [*accounts, account])
    from .employer_plans import AFTER_TAX_401K_CAUSE, SELF_EMPLOYED_EMPLOYER_CAUSE

    for entry in ctx.entries:
        employer = entry.kind == FlowKind.MATCH.value or (
            entry.kind == FlowKind.CONTRIBUTION.value
            and entry.cause in (SELF_EMPLOYED_EMPLOYER_CAUSE, AFTER_TAX_401K_CAUSE)
        )
        if employer and entry.to_account is not None:
            person_id = _contributor(entry, agents.get(entry.to_account))
            add_to_plan(entry.to_account, person_id, 0.0, entry.amount)

    violations = []

    def age_of(person_id: int | None) -> int | None:
        person = people.get(person_id)
        return None if person is None else person.age_in(ctx.year)

    def over(person_id, paid, limit, what, account=None):
        if paid > limit + MONEY_TOLERANCE:
            violations.append(
                Violation(
                    ctx.year,
                    "contribution_limits",
                    f"{what}: {paid:,.2f} contributed, limit {limit:,.2f}",
                    amount=paid - limit,
                    person_id=person_id,
                    account=account,
                )
            )

    for person_id, paid in deferrals.items():
        age = age_of(person_id)
        limit = config.get_job_401k_contrib_limit(age if age is not None else 0)
        over(person_id, paid, limit, "401(k) elective deferrals (402(g))")
    annual_additions = config.get_job_401k_annual_additions_limit()
    for labels, deferred, other, worker in additions.values():
        age = age_of(worker)
        # Catch-up deferrals are outside 415(c).
        catch_up = 0 if age is None else job_401k_catch_up_limit(age, config)
        names = " and ".join(ctx.model.ledger.describe(label) for label in labels)
        over(
            worker,
            regular_401k_deferrals(deferred, catch_up) + other,
            annual_additions,
            f"{names} annual additions (415(c))",
            labels[0] if len(labels) == 1 else None,
        )
    for person_id, paid in ira.items():
        age = age_of(person_id)
        limit = config.retirement.ira.contribution_limit + (params.limit_ira_catch_up if age and age >= 50 else 0)
        over(person_id, paid, limit, "IRA contributions")
    for person_id, paid, limit, what in _hsa_excess(ctx, config.accounts.hsa, people, hsa):
        over(person_id, paid, limit, what)
    return violations + _over_compensation(ctx, ira_accounts)


def _hsa_excess(
    ctx: YearContext, law: Any, people: "dict[int | None, Any]", paid_in: "dict[int | None, tuple[float, list[Any]]]"
) -> "list[tuple[int | None, float, float, str]]":
    """What ``paid_in`` (by person: the year's HSA contributions and the accounts they went to) has over a limit of the
    ``law``, as ``(person, contributed, limit, what)``: a person's own (IRC §223(b)(1)-(3)), and the one family limit of
    two spouses, without the catch-ups (§223(b)(5)).

    What a wedding or a death leaves over is no fault of the plan: the contributions before it are held to the limit as it
    stood then, and those that follow to what the event leaves."""
    from ...ledger import account_label
    from .hsa_limit import catch_up_twelfths, hsa_months
    from .profile import us_profile

    year, labels = ctx.year, {account_label(account) for _, accounts in paid_in.values() for account in accounts}
    owners = ctx.agents_by_label()
    entries = [e for e in ctx.entries if e.kind == FlowKind.CONTRIBUTION.value and e.to_account in labels]
    paid = [(_contributor(e, owners.get(e.to_account)), e.month or 1, e.amount) for e in entries]

    def through(person: Any, month: int) -> float:
        return sum(amount for who, when, amount in paid if who == person.unique_id and when <= month)

    def limits(person: Any, known: tuple[int, int]) -> tuple[float, dict[Any, float]]:
        """The person's own limit and, by spouse, the ones shared, as known in a month."""
        months = hsa_months(person, year, known)
        own = (months.own_twelfths(law) + catch_up_twelfths(person, year, months, law)) / 12
        return own, {spouse: months.shared_with(spouse, law) for spouse in months.shared}

    def of_shared(person: Any, spouse: Any, month: int, known: tuple[int, int]) -> float:
        """What the person's contributions through ``month`` use of the limit shared with ``spouse``."""
        own, shared = limits(person, known)
        return max(0.0, through(person, month) - own - sum(v for other, v in shared.items() if other is not spouse))

    def one(person: Any, before: int, month: int, known: tuple[int, int]) -> tuple[float, float]:
        own, shared = limits(person, known)
        return through(person, month), max(own + sum(shared.values()), through(person, before))

    def couple(person: Any, spouse: Any, before: int, month: int, known: tuple[int, int]) -> tuple[float, float]:
        shared = limits(person, known)[1].get(spouse, 0.0)
        if not shared:
            return 0.0, 0.0
        both = (person, spouse), (spouse, person)
        used, earlier = (sum(of_shared(*pair, m, known) for pair in both) for m in (month, before))
        return used, max(shared, earlier)

    def excess(check: Any, events: "list[tuple[int, int]]") -> tuple[float, float] | None:
        """``(contributed, limit)`` of the first stretch of the year that has too much, or None."""
        # In the month of an event a paycheck comes before it, and a contribution from the bank after it.
        stretches = []
        for month in sorted({month for y, month in events if y == year}):
            stretches += [(month - 1, (month - 1,)), (month, (month - 1, month))]
        before = 0
        for month, knowns in [*stretches, (12, (12,))]:
            stretch = [check(before, month, (year, known)) for known in knowns]
            if all(used > limit + MONEY_TOLERANCE for used, limit in stretch):
                return min(stretch, key=lambda pair: pair[0] - pair[1])
            before = month
        return None

    def weddings_and_deaths(person: Any) -> "list[tuple[int, int]]":
        """Those of the person and of everybody they have been married to."""
        marriages = us_profile(person).marriages
        months = [wedding for _, wedding in marriages if wedding is not None]
        return [*months, *(p.death_period for p in [person, *(s for s, _ in marriages)] if p.is_deceased)]

    found: list[tuple[int | None, float, float, str]] = []
    couples: set[frozenset[int]] = set()
    for person_id in paid_in:
        person = people.get(person_id)
        if person is None:
            continue
        over = excess(lambda *stretch, p=person: one(p, *stretch), weddings_and_deaths(person))
        if over is not None:
            found.append((person_id, *over, "HSA contributions"))
        for spouse, _ in us_profile(person).marriages:
            pair = frozenset((person.unique_id, spouse.unique_id))
            if pair in couples:
                continue
            couples.add(pair)
            events = [*weddings_and_deaths(person), *weddings_and_deaths(spouse)]
            over = excess(lambda *stretch, p=person, s=spouse: couple(p, s, *stretch), events)
            if over is not None:
                found.append((person_id, *over, "HSA contributions of a couple with family coverage"))
    return found


def pretax_balances(model: "LifeModel") -> dict[str, Any]:
    """The year-start snapshot ``rmd_minimum`` reads: ``{"pretax": {account label: (owner id, balance)}, "iras":
    {account label}, "spouses": {account label: age}}``, the prior year-end pre-tax balance of each living owner's
    401(k) and traditional IRA, which are IRAs, and the age this year of a spouse who is the account's beneficiary."""
    from ...account.required import spouse_beneficiary
    from ...ledger import account_label
    from .agents.job401k import Job401kAccount
    from .agents.traditional_ira import TraditionalIRA

    pretax = {}
    iras = set()
    spouses = {}
    for agent in model.agents:
        if isinstance(agent, Job401kAccount):
            balance = agent.pretax_balance
        elif isinstance(agent, TraditionalIRA):
            balance = agent.balance
        else:
            continue
        person = getattr(agent, "person", None)
        if person is not None and not person.is_deceased:
            pretax[account_label(agent)] = (person.unique_id, balance)
            if isinstance(agent, TraditionalIRA):
                iras.add(account_label(agent))
            spouse = spouse_beneficiary(agent)
            if spouse is not None:
                spouses[account_label(agent)] = spouse.age_in(model.year)
    return {"pretax": pretax, "iras": iras, "spouses": spouses}


@snapshots_at_year_start(pretax_balances)
def rmd_minimum(ctx: YearContext) -> list[Violation]:
    """From the RMD start age, each 401(k), and the owner's traditional IRAs together, paid out at least the prior
    year-end pre-tax balance divided by the Uniform Lifetime Table period for the owner's age this year (the joint life
    expectancy with a spouse more than ten years younger who is the beneficiary), times the share of the year simulated
    (needs the year-start snapshot; skipped on a finished run without one)."""
    if not ctx.snapshot:
        return []
    from .accounts import required_min_distrib, rmd_start_age

    paid: dict[str, float] = {}
    for entry in ctx.entries:
        # A qualified charitable distribution (a gift straight from the IRA) counts toward the RMD.
        if entry.from_account is not None and entry.kind in (
            FlowKind.RMD.value,
            FlowKind.WITHDRAWAL.value,
            FlowKind.GIFT.value,
        ):
            paid[entry.from_account] = paid.get(entry.from_account, 0.0) + entry.amount
    people = ctx.people()
    share = ctx.model.months_in_year(ctx.year) / 12
    # What each minimum covers: one 401(k), or all of an owner's IRAs.
    iras = ctx.snapshot.get("iras", ())
    spouses = ctx.snapshot.get("spouses", {})
    groups: dict[Any, list[tuple[str, int, float]]] = {}
    for label, (owner_id, pretax_balance) in ctx.snapshot.get("pretax", {}).items():
        groups.setdefault(("iras", owner_id) if label in iras else label, []).append((label, owner_id, pretax_balance))
    violations = []
    for accounts in groups.values():
        label, owner_id, _ = accounts[0]
        pretax_balance = sum(balance for _, _, balance in accounts)
        person = people.get(owner_id)
        if person is None or person.is_deceased or pretax_balance <= 0:
            continue
        age = person.age_in(ctx.year)
        start = rmd_start_age(ctx.year - age, config=ctx.model.config, year=ctx.year)
        required = share * sum(
            required_min_distrib(age, balance, config=ctx.model.config, start_age=start, spouse_age=spouses.get(each))
            for each, _, balance in accounts
        )
        taken = sum(paid.get(each, 0.0) for each, _, _ in accounts)
        names = " and ".join(ctx.model.ledger.describe(each) for each, _, _ in accounts)
        if required > 0 and taken < required - MONEY_TOLERANCE:
            violations.append(
                Violation(
                    ctx.year,
                    "rmd_minimum",
                    f"{names}: distributed {taken:,.2f}, required {required:,.2f} "
                    f"(prior year-end pre-tax balance {pretax_balance:,.2f}, age {age})",
                    amount=required - taken,
                    person_id=owner_id,
                    account=label if len(accounts) == 1 else None,
                )
            )
    return violations


def ira_bases(model: "LifeModel") -> dict[str, Any]:
    """The year-start snapshot ``ira_basis`` reads: ``{"ira_basis": [(account, basis)], "ira_years": [(note, added)],
    "ira_offsets": {person_id: amount}}`` of the traditional IRAs and the inherited pre-tax accounts, of what the year has
    added to their basis by then (what is done before the year's first month), and of the contributions deducted since the age
    of 70½ that have not offset a charitable distribution."""
    from ...people.person import Person
    from .profile import us_record

    registries = model.registries
    accounts = [*registries.traditional_iras.get_all_items(), *registries.inherited_pretax_accounts.get_all_items()]
    people = [(agent.unique_id, us_record(agent)) for agent in model.agents if isinstance(agent, Person)]
    records = {person_id: record for person_id, record in people if record is not None}
    years = [(form, added) for record in records.values() for _, form, added in _basis_added(record.ira_year) if added]
    return {
        "ira_basis": [(account, account.form_8606.amount) for account in accounts],
        "ira_years": years,
        "ira_offsets": {person_id: record.deducted_after_70_half for person_id, record in records.items()},
    }


def _died_before(person: Any, year: int) -> bool:
    """Whether ``person`` died before ``year``, or before the run."""
    return person.is_deceased and (person.death_period is None or person.death_period[0] < year)


def noted_ira_year(person: Any, year: int) -> Any:
    """What ``person``'s U.S. record noted of their IRAs in ``year`` (:class:`~life_model.countries.us.ira_year.IRAYear`):
    kept for the last year that ended, and for the year of their death. None when there is no note of it."""
    from .profile import us_record

    record = us_record(person)
    if record is None or _died_before(person, year):
        return None
    if person.is_deceased:
        return record.ira_year if person.death_period[0] == year else None
    of, noted = record.last_ira_year or (None, None)
    return noted if of == year else None


def _basis_added(year: Any) -> "list[tuple[list[Any] | None, Any, float]]":
    """For each Form 8606 of a person's ``year`` in the IRAs: its accounts (None for their own IRAs), the note of it, and
    what the year has added to the basis."""
    own = [(None, year, year.nondeductible - year.recovered)]
    return [*own, *((form.accounts, form, -form.recovered) for form in year.inherited.values())]


@snapshots_at_year_start(ira_bases)
def ira_basis(ctx: YearContext) -> list[Violation]:
    """The year's Forms 8606 are what the year's records make of them (:mod:`~life_model.countries.us.form_8606_check`), and
    what they left untaxed is off the basis in the IRAs they are for, and nothing else is (line 14 = line 3 - line 13): the basis at the year's end is that at its start, with what accounts were opened with and the year's
    nondeductible contributions, less what the distributions recovered. Each person's own IRAs, and what they inherited from
    each other person, are held to it apart; a form of somebody who died this year with those of whoever has the money now.
    What the contributions deducted since the age of 70½ tax of the year's charitable distributions, and what of them is left
    for later ones, are checked with the forms.

    It needs the year-start snapshots and what the year noted of the IRAs, which is kept for the last year that ended. Left
    out are a model with more than one currency (the basis is in each account's) and a lump sum paid to an heir, whose basis
    is in the income."""
    from .agents.traditional_ira import TraditionalIRA
    from .form_8606_check import misfigured_forms
    from .ira_year import Form8606, money_of
    from .profile import us_record

    if "ira_basis" not in (ctx.snapshot or {}) or ctx.model.multi_currency:
        return []
    assert ctx.snapshot is not None
    closing = ctx.model._invariant_snapshots.get(ctx.year + 1) or ira_bases(ctx.model)
    if closing["ira_years"]:
        return []  # the next year has already changed what this one left
    early = dict(ctx.snapshot["ira_years"])
    forms: list[tuple[int, list[Any], float]] = []  # whose, the accounts, and what the year adds to their basis
    for person_id, person in ctx.people().items():
        noted = noted_ira_year(person, ctx.year)
        if noted is None:
            if us_record(person) is None or _died_before(person, ctx.year):
                continue
            return []
        for held, form, added in _basis_added(noted):
            forms.append(
                (person_id, Form8606(person, noted).iras if held is None else held, added - early.get(form, 0.0))
            )

    start = {id(account): basis for account, basis in ctx.snapshot["ira_basis"]}
    end = {id(account): basis for account, basis in closing["ira_basis"]}
    known = [account for account, _ in [*ctx.snapshot["ira_basis"], *closing["ira_basis"]]]
    accounts = {id(account): account for account in [*known, *(account for _, held, _ in forms for account in held)]}
    passed = {}
    for account in accounts.values():
        heirs = money_of(account) if isinstance(account, TraditionalIRA) else account
        if heirs is not account and heirs.left_by[0].death_period[0] == ctx.year:
            passed[id(account)] = heirs
    accounts |= {id(heirs): heirs for heirs in passed.values()}
    received = {id(heirs) for heirs in passed.values()}

    def change(account: Any) -> float:
        opened = 0.0 if id(account) in received else account.form_8606.opened_with
        return end.get(id(account), account.form_8606.amount) - start.get(id(account), opened)

    # The accounts that share their basis: those of one form, and those that one's money passed to.
    groups: dict[int, list[Any]] = {key: [account] for key, account in accounts.items()}
    for held in [*(held for _, held, _ in forms), *([accounts[key], heirs] for key, heirs in passed.items())]:
        found = {id(groups[id(account)]): groups[id(account)] for account in held}
        merged = [account for group in found.values() for account in group]
        groups |= {id(account): merged for account in merged}
    violations = []
    for group in {id(group): group for group in groups.values()}.values():
        keys = {id(account) for account in group}
        if any(getattr(account, "paid_out", None) is not None for account in group):
            continue
        ours = [(who, added) for who, held, added in forms if any(id(account) in keys for account in held)]
        off = sum(change(account) for account in group) - sum(added for _, added in ours)
        if abs(off) > MONEY_TOLERANCE:
            violations.append(
                Violation(
                    ctx.year,
                    "ira_basis",
                    f"the basis in the IRAs is {off:+,.2f} off what the year's Forms 8606 leave",
                    amount=off,
                    person_id=ours[0][0] if ours else None,
                )
            )
    wrong = misfigured_forms(ctx, start, early, (ctx.snapshot["ira_offsets"], closing["ira_offsets"]))
    return violations + [
        Violation(ctx.year, "ira_basis", one.message, amount=one.off, person_id=one.person_id) for one in wrong
    ]


def taxes_non_negative(ctx: YearContext) -> list[Violation]:
    """No tax line is negative; federal tax is negative only by refundable credits; nonrefundable
    credits never exceed the income tax they offset."""
    violations = []
    for r in ctx.returns:
        names = ", ".join(r.member_names)
        for name in (
            "ordinary_tax",
            "preferential_tax",
            "niit",
            "amt",
            "state_tax",
            "social_security_tax",
            "medicare_tax",
            "total_penalties",
        ):
            value = getattr(r, name)
            if value < -MONEY_TOLERANCE:
                violations.append(Violation(ctx.year, "taxes_non_negative", f"{names}: {name} {value:,.2f}", value))
        if r.federal_tax < -r.refundable_credits - MONEY_TOLERANCE:
            violations.append(
                Violation(
                    ctx.year,
                    "taxes_non_negative",
                    f"{names}: federal tax {r.federal_tax:,.2f} is below minus the refundable credits "
                    f"({r.refundable_credits:,.2f})",
                    r.federal_tax,
                )
            )
        liability = r.ordinary_tax + r.preferential_tax + r.kiddie_tax + r.amt + r.excess_advance_ptc_repayment
        if r.nonrefundable_credits > liability + MONEY_TOLERANCE:
            violations.append(
                Violation(
                    ctx.year,
                    "taxes_non_negative",
                    f"{names}: nonrefundable credits {r.nonrefundable_credits:,.2f} exceed the income tax {liability:,.2f}",
                    r.nonrefundable_credits - liability,
                )
            )
    return violations


def deduction_choice(ctx: YearContext) -> list[Violation]:
    """Every return deducts the larger of the standard and the itemized deductions, or the smaller one with a saving in
    total tax recorded for it, plus the senior and qualified business income deductions. A separate return can hold the
    smaller one without a saving: the spouses choose once for both, before the withdrawals that pay the year's tax."""
    violations = []
    for r in ctx.returns:
        names = ", ".join(r.member_names)
        standard = r.standard_deduction + r.charitable_deduction_non_itemizer
        base = r.itemized_deductions if r.deduction_taken == "itemized" else standard
        explained = r.deduction_choice_saving > 0 or r.filing_status == "MARRIED_FILING_SEPARATELY"
        if base < max(standard, r.itemized_deductions) - MONEY_TOLERANCE and not explained:
            violations.append(
                Violation(
                    ctx.year,
                    "deduction_choice",
                    f"{names}: took the smaller deduction ({r.deduction_taken} {base:,.2f}) and saves nothing by it",
                    base - max(standard, r.itemized_deductions),
                )
            )
        expected = base + r.senior_deduction + r.qbi_deduction
        if abs(r.deduction - expected) > MONEY_TOLERANCE:
            violations.append(
                Violation(
                    ctx.year,
                    "deduction_choice",
                    f"{names}: deducted {r.deduction:,.2f}, expected {r.deduction_taken} (standard with the non-itemizer "
                    f"charity) + senior + QBI = {expected:,.2f}",
                    r.deduction - expected,
                )
            )
    return violations


def return_identities(ctx: YearContext) -> list[Violation]:
    """The Form 1040 identities of each return (see :mod:`life_model.countries.us.tax.return_record`)."""
    violations = []
    for r in ctx.returns:
        names = ", ".join(r.member_names)
        checks = {
            "agi = max(total income - adjustments, 0)": (r.agi, max(r.total_income - r.total_adjustments, 0.0)),
            "taxable income = max(agi - deduction, 0)": (r.taxable_income, max(r.agi - r.deduction, 0.0)),
            "federal tax = taxes - credits + penalties": (
                r.federal_tax,
                r.ordinary_tax
                + r.preferential_tax
                + r.kiddie_tax
                + r.niit
                + r.amt
                + r.excess_advance_ptc_repayment
                - r.total_credits
                + r.total_penalties,
            ),
            # Form 1040 lines 33-37: the balance due or overpayment, with the Form 2210 penalty.
            "amount owed - overpaid = total tax - payments + penalty": (
                r.amount_owed - r.overpayment,
                r.federal_tax
                + r.refundable_credits
                + r.self_employment_tax
                + r.additional_medicare_tax
                - r.total_payments
                + r.estimated_tax_penalty,
            ),
            "total tax = federal + state + payroll + self-employment": (
                r.total_tax,
                r.federal_tax + r.state_tax + r.social_security_tax + r.medicare_tax + r.self_employment_tax,
            ),
            "credits = nonrefundable + refundable": (
                r.total_credits,
                r.nonrefundable_credits + r.refundable_credits,
            ),
        }
        for what, (value, expected) in checks.items():
            if abs(value - expected) > MONEY_TOLERANCE:
                violations.append(
                    Violation(
                        ctx.year,
                        "return_identities",
                        f"{names}: {what}: {value:,.2f} vs {expected:,.2f}",
                        value - expected,
                    )
                )
    return violations


#: The U.S. invariants as ``(name, check, after)``, placed so a U.S. model reports them in this order among the
#: neutral ones.
US_INVARIANTS = (
    ("contribution_limits", contribution_limits, "no_draw_above_cash_floor"),
    ("rmd_minimum", rmd_minimum, "payroll_maximums"),
    ("ira_basis", ira_basis, "rmd_minimum"),
    ("taxes_non_negative", taxes_non_negative, "ira_basis"),
    ("deduction_choice", deduction_choice, "taxes_non_negative"),
    ("return_identities", return_identities, "deduction_choice"),
)
