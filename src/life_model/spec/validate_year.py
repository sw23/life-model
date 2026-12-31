# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The validator's checks of what a household says of the time before its start: the ``year_to_date`` blocks of a first year
under way (:func:`check_year_to_date`), the returns of people who died in it (:func:`check_final_returns`), and the dates and
amounts of what came before (:func:`check_before_the_start`).

Each takes the validator's checker (``spec``, ``start``, ``start_month``, ``error()``, ``warn()``). A country checks the rest of
its own block (the U.S.: :mod:`life_model.countries.us.validate_year`)."""

from collections.abc import Iterator
from typing import Any, get_args, get_origin

from ..countries import UnknownCountryError, get_country
from ..currency import format_money
from . import fragments
from . import schema as s
from .firing import event_items
from .year_to_date import BLOCKS, YearToDate, blocks_of, contributed_by_plan, total_of

__all__ = ["check_before_the_start", "check_final_returns", "check_year_to_date", "month_keyed", "written_blocks"]

#: Two amounts that differ by less than this are taken to agree.
CENT = 0.01


def check_year_to_date(checker: Any) -> None:
    """The ``year_to_date`` blocks are for a start after January, cover months before it, name what the person has, and do
    not contradict each other."""
    spec, meta, start = checker.spec, checker.spec.meta, checker.start_month
    first = meta.year_to_date_from or 1
    _check_events(checker)
    if not blocks_of(spec):
        if meta.year_to_date_from is not None:
            checker.error(
                "meta.year_to_date_from", "there is no year_to_date block it could be about.", "leave it out."
            )
        return
    if first >= start:
        checker.error(
            "meta.start",
            f"a year_to_date block says what happened before the start in the start's own year, and the run starts in "
            f"{checker.start}-{start:02d}" + (f", its figures in month {first}." if first > 1 else "."),
            "set meta.start to the first month to simulate (YYYY-MM), or remove the year_to_date blocks.",
            "year_to_date_without_months",
        )
        return
    late = [final.person for final in spec.relationships.final_returns or ()]
    people = [(f"people[{i}]", person) for i, person in enumerate(spec.people)]
    people += [(f"relationships.final_returns[{i}].person", person) for i, person in enumerate(late)]
    written = {item.id for _, person in people for item in _items(person) if getattr(item, "id", None) is not None}
    for path, person in people:
        _check_months(checker, path, person, first)
        if person.year_to_date is None:
            checker.warn(
                f"{path}.year_to_date",
                f"{person.name} has none, while somebody or something in the household has: the first year is taken as a "
                f"whole one, in which {person.name} had no income before {checker.start}-{start:02d} but the pay of a job "
                "with a year_to_date.",
                "give the person's income of the year so far, or {} when there was none.",
                "year_to_date_missing",
            )
        _check_income(checker, path, person, written)
        for k, job in enumerate(person.jobs):
            _check_pay(checker, f"{path}.jobs[{k}]", job)
        _check_contributions(checker, path, person)


def _items(person: Any) -> list[Any]:
    """What a person's income can name."""
    sold = (None if person.year_to_date is None else person.year_to_date.homes_sold) or ()
    return [*person.jobs, *person.accounts, *person.insurance, *person.housing, *person.debts, *sold]


def _check_events(checker: Any) -> None:
    """What an event brings has no year before the start."""
    for i, event in enumerate(checker.spec.events):
        for _, item in event_items(event):
            for path, _ in written_blocks(item, ""):
                checker.error(
                    f"events[{i}].{_field_of(event, item)}{path}",
                    "a year_to_date block says what happened before the start, and this comes with the event, after it.",
                    "remove it.",
                    "year_to_date_in_event",
                )


def _field_of(event: Any, item: Any) -> str:
    return next(name for name in type(event).model_fields if getattr(event, name) is item)


def written_blocks(value: Any, path: str) -> "Iterator[tuple[str, YearToDate]]":
    """Each ``year_to_date`` block in ``value``, with its path."""
    if isinstance(value, list):
        for k, item in enumerate(value):
            yield from written_blocks(item, f"{path}[{k}]")
    elif isinstance(value, s.SpecModel):
        for name in type(value).model_fields:
            held = getattr(value, name)
            if name == "year_to_date" and held is not None:
                yield f"{path}.{name}", held
            else:
                yield from written_blocks(held, f"{path}.{name}")


def month_keyed(annotation: Any) -> bool:
    """Whether a field of this type holds amounts by month of the year (``dict[Month, ...]``)."""
    if get_origin(annotation) is dict:
        key = get_args(annotation)[0]
        return any(getattr(limit, "le", None) == 12 for info in get_args(key)[1:] for limit in info.metadata)
    return any(month_keyed(part) for part in get_args(annotation))


def _check_months(checker: Any, path: str, person: Any, first: int) -> None:
    """Every month in a block is one of the year's before the start."""
    start = checker.start_month
    ruled = set(range(first, start))

    def check(model: Any, where: str) -> None:
        for name, info in type(model).model_fields.items():
            value = getattr(model, name)
            if isinstance(value, s.SpecModel):
                check(value, f"{where}.{name}")
            elif isinstance(value, list):
                for k, item in enumerate(value):
                    if isinstance(item, s.SpecModel):
                        check(item, f"{where}.{name}[{k}]")
            elif isinstance(value, dict) and month_keyed(info.annotation):
                for month in sorted(value.keys() - ruled - {0}):
                    refuse(month, f"{where}.{name}")
            elif name == "month" and isinstance(value, int) and value not in ruled:
                refuse(value, f"{where}.{name}")

    def refuse(month: int, where: str) -> None:
        checker.error(
            where,
            f"month {month} is not one of the year's months before the start"
            + (": the run simulates it." if month >= start else "."),
            f"use months from {first} to {start - 1}"
            + (", or leave it out for income paid evenly over them." if where.endswith("].month") else "."),
            "year_to_date_month",
        )

    for where, block in written_blocks(person, path):
        check(block, where)


def _check_income(checker: Any, path: str, person: Any, written: set[str]) -> None:
    """The person's income names what they have, and says what a job's pay stub does not contradict."""
    income = (None if person.year_to_date is None else person.year_to_date.income) or ()
    for k, entry in enumerate(income):
        where = f"{path}.year_to_date.income[{k}]"
        if entry.item is not None and entry.item not in written:
            checker.error(
                f"{where}.item",
                f"unknown item {entry.item!r} (the id of a job, an account or a policy)",
                "leave it out for something the household no longer has.",
                "unknown_reference",
            )
    jobs = {job.id: (k, job) for k, job in enumerate(person.jobs) if job.id is not None}
    for job_id, (k, job) in jobs.items():
        wages = [entry for entry in income if entry.item == job_id and entry.type == "wages"]
        gross = getattr(job.year_to_date, "gross_pay", None)
        if wages and gross is None:
            checker.warn(
                f"{path}.jobs[{k}].year_to_date",
                f"{person.name}'s income has wages of this job this year, and the job has no pay so far: its plan, its match "
                "and the taxes withheld would start the year again.",
                "give year_to_date: {gross_pay: ...} (the wages then need no entry of their own in the income).",
                "wages_without_pay_stub",
            )
        paid = sum(
            entry.payroll_wages or entry.amount or 0.0 for entry in wages if (entry.source or "wages") == "wages"
        )
        if gross is not None and paid > gross + CENT:
            checker.error(
                f"{path}.jobs[{k}].year_to_date.gross_pay",
                f"the income has {format_money(paid, job.currency, cents=True)} of wages of this job, more than its gross pay "
                f"of {format_money(gross, job.currency, cents=True)}.",
                "correct one of them, or leave the job's wages out of the income: they follow from the pay stub.",
                "wages_over_gross_pay",
            )


def _check_pay(checker: Any, path: str, job: Any) -> None:
    """A pay stub's items are known ones, and with the bonus parts of the gross pay."""
    stub = job.year_to_date
    if stub is None or not hasattr(stub, "items"):
        return
    known = [name for fragment in fragments.fragments() for name in fragment.pay_items]
    for name in stub.items or {}:
        if name not in known:
            checker.error(
                f"{path}.year_to_date.items.{name}",
                f"unknown pay item {name!r}.",
                f"use one of {', '.join(known)}; leave out what the model does not have.",
                "unknown_pay_item",
            )
    gross, bonus = stub.gross_pay or 0.0, stub.bonus or 0.0
    employers = {name for fragment in fragments.fragments() for name in fragment.employer_pay_items}
    taken = sum(amount for name, amount in (stub.items or {}).items() if name not in employers)
    for amount, what, where in ((bonus, "the bonus", "bonus"), (taken, "what was taken out of the pay", "items")):
        if amount > gross + CENT:
            checker.error(
                f"{path}.year_to_date.{where}",
                f"{what}, {format_money(amount, job.currency, cents=True)}, is more than the gross pay, "
                f"{format_money(gross, job.currency, cents=True)}.",
                "gross_pay is all of the year's pay so far, bonuses included, before anything is taken out.",
                "pay_stub_over_gross",
            )


def _check_contributions(checker: Any, path: str, person: Any) -> None:
    """What the contribution plans have put in is a part of what their accounts took in, and a yearly amount says how much of
    it is done."""
    accounts = {account.id: (k, account) for k, account in enumerate(person.accounts) if account.id is not None}
    by_account: dict[str, float] = {}
    for k, plan in enumerate(person.contribution_plans or ()):
        if plan.account not in accounts or plan.source != "bank" or plan.profit_pct is not None:
            continue
        _, account = accounts[plan.account]
        given = plan.year_to_date is not None and plan.year_to_date.contributed is not None
        done = contributed_by_plan(person, plan)
        by_account[plan.account] = by_account.get(plan.account, 0.0) + done
        if plan.amount_annual and not given and not done and _runs_now(plan, checker):
            checker.warn(
                f"{path}.contribution_plans[{k}].year_to_date",
                f"the plan has put nothing in {plan.account} this year, so all of its "
                f"{format_money(plan.amount_annual, account.currency)} goes in from {checker.start}-{checker.start_month:02d} on.",
                "give year_to_date: {contributed: ...}, what it has put in by now (0 for nothing).",
                "plan_year_to_date_missing",
            )
    for account_id, done in by_account.items():
        k, account = accounts[account_id]
        block = account.year_to_date if hasattr(account, "year_to_date") else None
        limited = "contributed" in getattr(BLOCKS.get(type(account).__name__), "model_fields", {})
        if limited and done > total_of(getattr(block, "contributed", None)) + CENT:
            checker.error(
                f"{path}.accounts[{k}].year_to_date.contributed",
                f"the contribution plans have put {format_money(done, account.currency, cents=True)} in this account this year, "
                "more than it says it took in: its limit goes by what it took in.",
                "give the account year_to_date: {contributed: ...} with all that went in this year.",
                "plan_over_account",
            )


def _runs_now(plan: Any, checker: Any) -> bool:
    """Whether the plan pays in the start's year, and did not begin with it."""
    if plan.start is None:
        return True
    year, _, month = str(plan.start).partition("-")
    return (int(year), int(month or 1)) < (checker.start, checker.start_month)


# --- somebody who died in the year ---------------------------------------------------------------


def check_final_returns(checker: Any) -> None:
    """The people whose last returns are still to be settled died in the first year before the start, are nobody else's id,
    and have nothing: what they had is the heir's."""
    spec = checker.spec
    seen = {person.id for person in spec.people}
    finals = spec.relationships.final_returns or ()
    for i, final in enumerate(finals):
        path = f"relationships.final_returns[{i}]"
        checker.check_person_ref(final.settled_by, f"{path}.settled_by")
        year, month = (int(part) for part in final.died.split("-"))
        first = spec.meta.year_to_date_from or 1
        if year != checker.start or not first <= month < checker.start_month or not blocks_of(spec):
            checker.error(
                f"{path}.died",
                f"a last return is settled in the year of the death, and {final.died} is not one of the months that the "
                f"household's year_to_date blocks cover before {checker.start}-{checker.start_month:02d}.",
                "leave the entry out; a spouse who died earlier is a relationships.widowed entry.",
                "final_return_not_of_the_year",
            )
        if final.person.id in seen:
            checker.error(f"{path}.person.id", f"duplicate person id {final.person.id!r}", "give another id.")
        seen.add(final.person.id)
        for name in _LEFT_TO_THE_HEIR:
            if getattr(final.person, name, None):
                checker.error(
                    f"{path}.person.{name}",
                    f"{final.person.name} has died: what they had is somebody else's by the start.",
                    f"give it to whoever has it now, and leave {name} out here.",
                    "final_return_with_belongings",
                )
    for i, final in enumerate(finals):
        if final.spouse is not None and (final.spouse not in seen or final.spouse == final.person.id):
            checker.error(
                f"relationships.final_returns[{i}].spouse",
                f"unknown person {final.spouse!r}",
                "name a person of the household, or of another of the final_returns.",
                "unknown_reference",
            )


#: What somebody who has died does not have any more, and what they had standing for it.
_LEFT_TO_THE_HEIR = (
    "accounts",
    "jobs",
    "debts",
    "housing",
    "public_pensions",
    "children",
    "dependents",
    "contribution_plans",
    "savings_policy",
    "roth_conversion",
)


# --- the time before the start -------------------------------------------------------------------


def check_before_the_start(checker: Any) -> None:
    """What the household says of the time before the start is dated before it, and names countries and settings there are."""
    spec, now = checker.spec, (checker.start, checker.start_month)
    economy = spec.economy
    if economy is not None:
        if economy.cost_tables_year is not None and economy.cost_tables_year > checker.start:
            _after(checker, "economy.cost_tables_year", str(economy.cost_tables_year), "the start year or before")
        blocks = {"economy": economy, **{f"economy.currencies.{c}": b for c, b in (economy.currencies or {}).items()}}
        for path, block in blocks.items():
            for name, years in (block.earlier_years or {}).items():
                for year in (year for year in sorted(years) if year >= checker.start):
                    _after(checker, f"{path}.earlier_years.{name}", str(year), "years before the start year")
    for i, person in enumerate(spec.people):
        path = f"people[{i}]"
        if person.main_home_sold_in is not None and _month(person.main_home_sold_in) > now:
            _after(checker, f"{path}.main_home_sold_in", person.main_home_sold_in, "a month by the start")
        _check_order(checker, path, person)
        _check_tax_balances(checker, path, person)
        _check_policies(checker, path, person)
        _check_care(checker, path, person)
        for k, account in enumerate(person.accounts):
            unvested, balance = getattr(account, "unvested_match", None), getattr(account, "pretax_balance", 0.0)
            if unvested is not None and unvested > balance + CENT:
                checker.error(
                    f"{path}.accounts[{k}].unvested_match",
                    f"{format_money(unvested, account.currency, cents=True)} is more than pretax_balance, "
                    f"{format_money(balance, account.currency, cents=True)}, which it is a part of.",
                    "give the employer's money that is not vested yet, and all of the pre-tax money as pretax_balance.",
                    "unvested_over_balance",
                )


def _month(text: str) -> tuple[int, int]:
    return int(text[:4]), int(text[5:])


def _after(checker: Any, path: str, given: str, wanted: str) -> None:
    checker.error(
        path,
        f"{given} is after what this is about: the run starts in {checker.start}-{checker.start_month:02d}.",
        f"use {wanted}, or leave it out.",
        "after_the_start",
    )


def _check_order(checker: Any, path: str, person: Any) -> None:
    """``account_order`` names all of the person's accounts, or debts, of each kind it names one of."""
    named = person.account_order or ()
    kinds = {item.id: item.kind for item in (*person.accounts, *person.debts) if item.id is not None}
    for one in named:
        if one not in kinds:
            checker.error(f"{path}.account_order", f"unknown account {one!r}", None, "unknown_reference")
    for kind in dict.fromkeys(kinds[one] for one in named if one in kinds):
        left = [item.id for item in (*person.accounts, *person.debts) if item.kind == kind and item.id not in named]
        if left:
            checker.error(
                f"{path}.account_order",
                f"it leaves out {len(left)} of {person.name}'s items of kind {kind}: {', '.join(str(one) for one in left)}.",
                "name all of a kind, or none.",
                "account_order_incomplete",
            )


def _check_tax_balances(checker: Any, path: str, person: Any) -> None:
    seen = set()
    for k, balance in enumerate(person.tax_balances or ()):
        where = f"{path}.tax_balances[{k}]"
        try:
            code = get_country(balance.country).code
        except UnknownCountryError as error:
            checker.error(f"{where}.country", str(error), "use the code of a country with a pack.", "unknown_country")
            continue
        if balance.due and balance.refund:
            checker.error(where, "a return has a balance due or a refund, not both.", "give one.", "due_and_refund")
        if code in seen:
            checker.error(where, f"{person.name} has two balances for {code}.", "add them up.", "duplicate_entry")
        seen.add(code)


def _check_policies(checker: Any, path: str, person: Any) -> None:
    now = checker.start * 12 + checker.start_month
    for k, policy in enumerate(person.insurance):
        where = f"{path}.insurance[{k}]"
        began, claim = getattr(policy, "began_in", None), getattr(policy, "claim", None)
        if began is not None and began > checker.start:
            _after(checker, f"{where}.began_in", str(began), "the year the policy began")
        if claim is not None:
            year, month = _month(claim.paid_from)
            waits = policy.elimination_months
            if year * 12 + month > now + (12 if waits is None else waits):
                checker.error(
                    f"{where}.claim.paid_from",
                    f"{claim.paid_from} is later than an elimination period under way at the start can end.",
                    "give the first month the benefit is paid for; a disability to come is not a claim.",
                    "after_the_start",
                )


def _check_care(checker: Any, path: str, person: Any) -> None:
    care = None if person.healthcare is None else person.healthcare.care
    if care is None or care.setting is None:
        return
    country = checker.residences(person)[0].country
    costs = checker.cost_part(country, "long_term_care")
    known = [] if costs is None else [setting.name for setting in costs.settings]
    if known and care.setting not in known:
        checker.error(
            f"{path}.healthcare.care.setting",
            f"{care.setting!r} is no setting of long-term care in {country}.",
            f"use one of {', '.join(known)}.",
            "unknown_care_setting",
        )
