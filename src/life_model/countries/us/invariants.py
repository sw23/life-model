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
* ``taxes_non_negative``: no tax line is negative, and federal tax is negative only by refundable credits;
* ``deduction_choice``: every return deducts the larger of the standard and the itemized deductions, or the smaller
  one where that lowers the total tax (plus the deductions taken on top of either);
* ``return_identities``: the Form 1040 identities of each :class:`~life_model.countries.us.tax.return_record.TaxReturn`.

The last three run in that order after ``rmd_minimum``.
"""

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


def _contributions_by(ctx: YearContext) -> dict[str, dict[int | None, float]]:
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


def _over_compensation(
    ctx: YearContext, ira: "dict[int | None, float]", accounts: "dict[int | None, list[Any]]"
) -> list[Violation]:
    """The returns whose members put more in IRAs (``ira``, by person), after what was taken out again at the year end, than
    their compensation (IRC §219(b)(1)(B), (c)): wages, and each business's profit less the deductions for half the
    self-employment tax and the owner's plan. Left out are:

    * the year a run starts within, whose earlier pay the model does not know;
    * a return that excludes foreign earned income, which does not show the compensation left;
    * the contributions of somebody who died (an heir has the account);
    * those of somebody who has nothing left in the ``accounts`` they went to, nor of the year's conversions from them in a
      Roth IRA (there was nothing more to take out)."""
    from .compensation import compensation_known
    from .cross_border import EXCLUSION_SOURCE
    from .tax.returned_contributions import RETURNED_IRA_CONTRIBUTIONS

    if not compensation_known(ctx.model, ctx.year):
        return []
    people = ctx.people()
    returned: dict[int | None, float] = {}
    for entry in ctx.entries:
        if entry.cause in RETURNED_IRA_CONTRIBUTIONS and entry.from_account is not None:
            returned[entry.agent_id] = returned.get(entry.agent_id, 0.0) + entry.amount
    violations = []
    for r in ctx.returns:
        holders = [
            m
            for m in r.member_ids
            if m in people and not people[m].is_deceased and _still_holds(ctx, accounts.get(m, []))
        ]
        kept = sum(ira.get(member, 0.0) - returned.get(member, 0.0) for member in holders)
        if kept <= MONEY_TOLERANCE or EXCLUSION_SOURCE in r.other_income_by_source:
            continue
        business = sum(max(0.0, line.self_employment_income) for line in r.fica)
        business -= r.self_employment_tax_deduction + r.adjustments.get("self_employed_plan", 0.0)
        compensation = r.wages + max(0.0, business)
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


def _still_holds(ctx: YearContext, accounts: "list[Any]") -> bool:
    """Whether the IRAs ``accounts`` that took the year's contributions have money left, or a Roth IRA has some of what was
    converted from them after a contribution."""
    from ...ledger import account_label
    from .tax.returned_contributions import conversions_after_contributions

    if any(account.balance > MONEY_TOLERANCE for account in accounts):
        return True
    agents = ctx.agents_by_label()
    converted_to = conversions_after_contributions(ctx.entries, {account_label(a) for a in accounts})
    conversions = [getattr(agents.get(label), "conversions", None) for label in converted_to]
    return any(c is not None and c.of_year(ctx.year) > MONEY_TOLERANCE for c in conversions)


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
    ira_accounts: dict[int | None, list[Any]] = {}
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

    for label, by_person in _contributions_by(ctx).items():
        account = agents.get(label)
        for person_id, amount in by_person.items():
            if isinstance(account, Job401kAccount):
                add_to_plan(label, person_id, amount, 0.0)
                deferrals[person_id] = deferrals.get(person_id, 0.0) + amount
            elif isinstance(account, (TraditionalIRA, RothIRA)):
                ira[person_id] = ira.get(person_id, 0.0) + amount
                ira_accounts.setdefault(person_id, []).append(account)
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
    return violations + _over_compensation(ctx, ira, ira_accounts)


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
    401(k) and traditional IRA, which are IRAs, and the age this year of a spouse who is the account's beneficiary. For a run
    that goes on with a year, ``"opening"`` is what each one held at the start of the year, ``"before"`` what was paid of its
    minimum before the run, and ``"given"`` the minimum where the household states it."""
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
    snapshot: dict[str, Any] = {"pretax": pretax, "iras": iras, "spouses": spouses}
    if model.year_in_progress and model.year == model.start_year:
        # The year's first months are from before the run: the balance it started with, and what was paid by now.
        minimums = {
            account_label(agent): agent.minimum
            for agent in model.agents
            if isinstance(agent, (Job401kAccount, TraditionalIRA))
        }
        snapshot["opening"] = {label: minimum.balance for label, minimum in minimums.items()}
        snapshot["before"] = {label: minimum.taken + minimum.other for label, minimum in minimums.items()}
        snapshot["given"] = {label: minimum.amount for label, minimum in minimums.items() if minimum.due_as_given}
    return snapshot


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
    # A year under way is a whole one, of which the snapshot has the first months.
    opening, given, before = (ctx.snapshot.get(name, {}) for name in ("opening", "given", "before"))
    share = 1.0 if "opening" in ctx.snapshot else ctx.model.simulated_months_in(ctx.year) / 12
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
            given[each]
            if each in given
            else required_min_distrib(
                age, opening.get(each, balance), config=ctx.model.config, start_age=start, spouse_age=spouses.get(each)
            )
            for each, _, balance in accounts
        )
        taken = sum(paid.get(each, 0.0) + before.get(each, 0.0) for each, _, _ in accounts)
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
    ("taxes_non_negative", taxes_non_negative, "rmd_minimum"),
    ("deduction_choice", deduction_choice, "taxes_non_negative"),
    ("return_identities", return_identities, "deduction_choice"),
)
