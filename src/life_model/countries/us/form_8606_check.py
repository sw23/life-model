# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A year's Forms 8606 figured again from its records, for the ``ira_basis`` invariant
(:func:`~life_model.countries.us.invariants.ira_basis`).

:mod:`~life_model.countries.us.ira_year` figures a form with the income ledger as the year goes on. This module figures it
once the year is over, from what the year left behind: the basis each account started the year with (the year-start
snapshot), the money ledger's distributions, conversions, contributions and gifts, and what the accounts held at the year end
or at a death (:func:`misfigured_forms`). It takes from the notes of the year who had an account when, the nondeductible
contributions, and what the forms recovered and taxed, which is what it compares.

The gifts straight from the IRAs to charities are figured with the form: how much of them the contributions deducted since the
age of 70½ have taxed (IRC §408(d)(8)(A)), and how much of those contributions is left for later years.

The forms are figured in the order of the deaths, then those of the living: whoever gets an account has the basis that the
form of the person who left it leaves in it.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from ...invariants import MONEY_TOLERANCE
from ...ledger import FlowKind, account_label

if TYPE_CHECKING:
    from ...invariants import YearContext

__all__ = ["Misfigured", "MisfiguredGifts", "misfigured_forms"]

#: What leaves an account and is a distribution of the form (lines 7 and 8), unless a contribution is returned with it.
_DISTRIBUTIONS = frozenset({FlowKind.WITHDRAWAL.value, FlowKind.RMD.value, FlowKind.TRANSFER.value})
#: A form is right to within this and half a cent for each distribution: a smaller change of one is not posted.
_TOLERANCE = 0.05
#: After every entry of the ledger.
_END = float("inf")


class Misfigured(NamedTuple):
    """A form that is not what the year's records make of it."""

    person_id: int
    #: Whose IRAs it is for: the person's own (None) or the name of who left them.
    left_by: str | None
    #: What it recovered of the basis and what it taxed, and what it should have.
    recovered: float
    taxed: float
    should_recover: float
    should_tax: float

    @property
    def message(self) -> str:
        whose = "their own IRAs" if self.left_by is None else f"what {self.left_by} left them"
        return (
            f"Form 8606 for {whose}: {self.recovered:,.2f} of basis recovered and {self.taxed:,.2f} taxed, where the "
            f"year's records make {self.should_recover:,.2f} and {self.should_tax:,.2f}"
        )

    @property
    def off(self) -> float:
        off = self.taxed - self.should_tax
        return off if abs(off) > MONEY_TOLERANCE else self.recovered - self.should_recover


class MisfiguredGifts(NamedTuple):
    """Somebody's gifts straight from their IRAs to charities that are not taxed as the year's records make them, or
    contributions deducted since the age of 70½ that are not left for later years as they are."""

    person_id: int
    #: What is taxed of the gifts, and should be.
    taxed: float
    should_tax: float
    #: The deducted contributions left, and what should be. The same for somebody who died.
    left: float
    should_leave: float

    @property
    def message(self) -> str:
        return (
            f"the contributions deducted since the age of 70½ tax {self.taxed:,.2f} of the charitable distributions and "
            f"{self.left:,.2f} of them are left, where the year's records make {self.should_tax:,.2f} and "
            f"{self.should_leave:,.2f}"
        )

    @property
    def off(self) -> float:
        off = self.taxed - self.should_tax
        return off if abs(off) > MONEY_TOLERANCE else self.left - self.should_leave


@dataclass
class _Books:
    """The year's records: what the ledger has of each account, and the basis in it as the forms are figured."""

    ctx: "YearContext"
    #: By account label: the entries that took money out of it or brought some in, in order.
    entries: "dict[str, list[Any]]"
    #: The basis in each account (``id``) as far as the forms are figured.
    basis: dict[int, float] = field(default_factory=dict)
    #: By ``unique_id``: the contributions deducted since the age of 70½ that had not offset a gift at the year's start, and
    #: at its end.
    offsets: "tuple[dict[int, float], dict[int, float]]" = field(default_factory=lambda: ({}, {}))
    #: The accounts whose basis came with a split of the late owner's among several forms (by the value of each IRA at the
    #: death: :func:`~.person_rules.divide_ira_basis`), which is not figured here.
    split: "set[int]" = field(default_factory=set)

    def of(self, account: Any, since: float, until: float) -> "Iterator[tuple[Any, bool]]":
        """The entries of ``account`` from ``since`` until ``until``, each with whether it is money out."""
        label = account_label(account)
        for entry in self.entries.get(label, ()):
            if since <= entry.seq < until:
                yield entry, entry.from_account == label

    def value(self, account: Any, until: float) -> float:
        """What ``account`` held before the entry at ``until``: at the year end less what came in since."""
        value = self.ctx.balances.closing.lines.get(account_label(account), 0.0)
        return value + sum(entry.amount if out else -entry.amount for entry, out in self.of(account, until, _END))


def misfigured_forms(
    ctx: "YearContext",
    start: "dict[int, float]",
    early: "dict[Any, float]",
    offsets: "tuple[dict[int, float], dict[int, float]]",
) -> "list[Misfigured | MisfiguredGifts]":
    """The year's Forms 8606 that are not what the records make of them. ``start``: the basis at the year's start by account
    (``id``); ``early``: what a note of the year had added to it by then; ``offsets``: :attr:`_Books.offsets`."""
    from .invariants import noted_ira_year

    people = {person_id: (person, noted_ira_year(person, ctx.year)) for person_id, person in ctx.people().items()}
    forms = [(person, note) for person, note in people.values() if note is not None]
    if not any(accounts for person, note in forms for _, _, accounts in _forms_of(person, note)):
        return []
    dead = ctx.model.deceased_people
    late = sorted((p for p in forms if p[0].is_deceased), key=lambda form: dead.index(form[0]))
    books = _Books(ctx, _entries_by_account(ctx), dict(start), offsets)
    found: list[Misfigured | MisfiguredGifts] = []
    taken_over: dict[int, int] = {}  # when an account came to who has it, by its ``id``: a position in the ledger
    for person, note in [*late, *(form for form in forms if not form[0].is_deceased)]:
        until = _END if note.at_death is None else note.at_death.seq
        filed = ctx.year in _profile(person).tax_returns
        for left_by, form, accounts in _forms_of(person, note):
            for account in accounts:
                # An account opened in the year, or a 401(k)'s money that an heir got.
                books.basis.setdefault(id(account), account.form_8606.opened_with)
            wrong = _compare(books, person, left_by, form, accounts, taken_over, until, early.get(form, 0.0))
            if filed:
                found += wrong
        if note.at_death is not None:
            _pass_on(books, person, note, taken_over)
    return found


def _profile(person: Any) -> Any:
    from .profile import us_profile

    return us_profile(person)


def _entries_by_account(ctx: "YearContext") -> "dict[str, list[Any]]":
    """The year's ledger entries by account, those of before the year's first month included."""
    first = 0 if ctx.previous is None else ctx.previous.ledger_end
    by_account: dict[str, list[Any]] = {}
    for entry in ctx.model.ledger.between(first, ctx.balances.ledger_end):
        for label in {entry.from_account, entry.to_account} - {None}:
            by_account.setdefault(label, []).append(entry)
    return by_account


def _forms_of(person: Any, note: Any) -> "Iterator[tuple[str | None, Any, list[Any]]]":
    """The forms of ``person``'s year: whose IRAs each is for, its note, and its accounts."""
    from .ira_year import Form8606

    yield None, note, Form8606(person, note).iras
    for (left_by, _), form in note.inherited.items():
        yield left_by, form, form.accounts


def _compare(
    books: _Books,
    person: Any,
    left_by: str | None,
    form: Any,
    accounts: "list[Any]",
    taken_over: "dict[int, int]",
    until: float,
    early: float,
) -> "list[Misfigured | MisfiguredGifts]":
    """Figure the form for ``accounts``, which ``person`` had from when they took each over ``until``, take what it recovers
    off the basis, and return how it is misfigured (nothing: it is right)."""
    own = left_by is None
    out, given, paid_in = _year_of(books, person, accounts, taken_over, until)
    contributed = (
        sum(paid_in) - sum(e.amount for e in books.ctx.entries if _returns_traditional(e, person)) if own else 0.0
    )
    returned_later = own and any(form.returned.values()) and form.at_death is not None
    if own and _shrunk(books, form, accounts):
        out = sum(
            d.amount for d in form.distributions
        )  # a returned contribution was in a conversion, which is less by it
    nondeductible = form.nondeductible if own else 0.0
    in_each = [books.basis[id(account)] for account in accounts]
    left = nondeductible
    for index, amount in enumerate(paid_in):
        in_each[index] += min(left, amount)
        left -= min(left, amount)
    basis = sum(in_each) - early
    if any(id(account) in books.split for account in accounts):
        # How it was divided is not figured here: what the form had, when the accounts still show it.
        if until < _END:
            if not own:
                return []
            basis = form.at_death.basis + nondeductible + form.recovered
        else:
            basis = sum(account.form_8606.amount for account in accounts) + form.recovered
    # Line 6. (What a later return of contributions took out was not in the IRAs of somebody who died.)
    value = (
        max(0.0, form.at_death.value) if returned_later else sum(books.value(account, until) for account in accounts)
    )

    # A gift is a qualified charitable distribution up to what would be taxed of everything (IRC §408(d)(8)(D)).
    not_qualified = max(0.0, given - max(0.0, value + out + given - basis)) if given > 0 else 0.0
    line_9 = value + out + not_qualified
    ways = [out * min(1.0, basis / line_9) if out > 0 and line_9 > 0 else 0.0]
    if nondeductible > 0.005 and out > 0:
        # Pub. 590-B, Worksheet 1-1, when it was the income that limited the deduction: every contribution of the year is
        # basis, and the gifts are among the distributions.
        before = basis - nondeductible
        line_8 = min(out, (out + given) * min(1.0, (before + contributed) / (value + out + given)))
        if basis >= line_8:
            if _within_the_compensation(books.ctx, person):
                ways.clear()  # else the compensation can have limited it, to which the worksheet does not apply
            ways.insert(0, line_8)
    taxed = sum(distribution.income for distribution in form.distributions)

    def off(untaxed: float) -> float:
        return max(abs(form.recovered - untaxed - not_qualified), abs(taxed - (out - untaxed)))

    untaxed = min(ways, key=off)
    recovered = untaxed + not_qualified
    if basis > 0:
        kept = max(0.0, basis - recovered) / sum(in_each) if sum(in_each) > 0 else 0.0
        for account, amount in zip(accounts, in_each, strict=True):
            books.basis[id(account)] = amount * kept
    wrong: list[Misfigured | MisfiguredGifts] = []
    if off(untaxed) > _TOLERANCE + 0.005 * len(form.distributions):
        wrong.append(Misfigured(person.unique_id, left_by, form.recovered, taxed, recovered, out - untaxed))
    if own:
        gifts = _gifts(books, person, form, given - not_qualified, contributed - nondeductible)
        if max(abs(gifts.taxed - gifts.should_tax), abs(gifts.left - gifts.should_leave)) > _TOLERANCE:
            wrong.append(gifts)
    return wrong


def _gifts(books: _Books, person: Any, form: Any, qualified: float, deducted: float) -> MisfiguredGifts:
    """What the year makes of ``person``'s ``qualified`` charitable distributions (Pub. 590-B, Appendix D): the contributions
    deducted for earlier years since the age of 70½ (line 1) and the ``deducted`` ones of this year (line 2) are taxed first."""
    from .ira_year import QCD_AGE

    start, end = books.offsets
    last = person.death_period if person.is_deceased else (books.ctx.year, 12)
    since_70_half = person.get_period_at_age(QCD_AGE) <= last
    offset = start.get(person.unique_id, 0.0) + (max(0.0, deducted) if since_70_half else 0.0)
    should_tax = min(qualified, offset)
    left = offset - should_tax
    taxed = sum(gift.amount for gift in form.gifts)
    return MisfiguredGifts(
        person.unique_id, taxed, should_tax, left if person.is_deceased else end.get(person.unique_id, 0.0), left
    )


def _within_the_compensation(ctx: "YearContext", person: Any) -> bool:
    """Whether the IRA contributions left on ``person``'s return are no more than its compensation, so that only the income
    can have limited their deduction."""
    from .agents.roth_ira import RothIRA
    from .agents.traditional_ira import TraditionalIRA
    from .compensation import compensation_known
    from .invariants import contributions_by, return_compensation
    from .tax.returned_contributions import RETURNED_IRA_CONTRIBUTIONS

    filed = next((r for r in ctx.returns if person.unique_id in r.member_ids), None)
    if filed is None:
        return False
    if not compensation_known(ctx.model, ctx.year):
        return True  # there is no limit by a compensation nobody knows
    agents = ctx.agents_by_label()
    left = sum(
        amount
        for label, by_person in contributions_by(ctx).items()
        if isinstance(agents.get(label), (TraditionalIRA, RothIRA))
        for contributor, amount in by_person.items()
        if contributor in filed.member_ids
    )
    returned = [e for e in ctx.entries if e.cause in RETURNED_IRA_CONTRIBUTIONS and e.agent_id in filed.member_ids]
    return left - sum(entry.amount for entry in returned) <= return_compensation(filed) + _TOLERANCE


def _year_of(
    books: _Books, person: Any, accounts: "list[Any]", taken_over: "dict[int, int]", until: float
) -> "tuple[float, float, list[float]]":
    """What came out of the ``accounts`` while ``person`` had them, what of it went straight to charities, and what they
    contributed to each."""
    from .employer_plans import SELF_EMPLOYED_EMPLOYER_CAUSE
    from .tax.returned_contributions import RETURNED_INCOME, RETURNED_IRA_CONTRIBUTIONS

    returned = RETURNED_IRA_CONTRIBUTIONS | {RETURNED_INCOME}
    out = given = 0.0
    contributed = [0.0] * len(accounts)
    for index, account in enumerate(accounts):
        for entry, leaves in books.of(account, taken_over.get(id(account), 0), until):
            if leaves and entry.kind == FlowKind.GIFT.value:
                given += entry.amount
            elif leaves and entry.kind in _DISTRIBUTIONS and entry.cause not in returned:
                out += entry.amount
            elif not leaves and entry.kind == FlowKind.CONTRIBUTION.value:
                contributed[index] += 0.0 if entry.cause == SELF_EMPLOYED_EMPLOYER_CAUSE else entry.amount
    return out, given, contributed


def _returns_traditional(entry: Any, person: Any) -> bool:
    from .tax.returned_contributions import EXCESS_TRADITIONAL_OVER_COMPENSATION

    return entry.cause == EXCESS_TRADITIONAL_OVER_COMPENSATION and entry.agent_id == person.unique_id


def _shrunk(books: _Books, form: Any, accounts: "list[Any]") -> bool:
    """Whether the form has conversions, and a contribution of the year was returned from another account than its IRAs, or
    what has their money: from a Roth IRA that it had been converted to."""
    from .ira_year import money_of
    from .tax.returned_contributions import EXCESS_TRADITIONAL_OVER_COMPENSATION

    if not any(distribution.transfers for distribution in form.distributions):
        return False
    held = {account_label(money_of(account)) for account in accounts}
    entries = books.ctx.entries
    return any(e.cause == EXCESS_TRADITIONAL_OVER_COMPENSATION and e.from_account not in held for e in entries)


def _pass_on(books: _Books, person: Any, note: Any, taken_over: "dict[int, int]") -> None:
    """Give the basis that the forms of ``person``, who died, leave to whoever has the accounts next."""
    from .ira_year import later_owners

    iras, when = note.at_death.iras, note.at_death.seq
    # A spouse who died later in the year has them among their own.
    by_a_spouse = {id(ira) for owner in later_owners(person, iras) for ira in _profile(owner).ira_year.at_death.iras}
    holders = set()  # the spouse, an heir, or nobody (of an IRA that was empty)
    split = set()
    for ira in iras:
        taken_over[id(ira)] = when
        if id(ira) in by_a_spouse or not ira.left_to_heir:
            holders.add("spouse")
            split.add(id(ira))
        elif ira.passed_to is None:
            holders.add(None)
        else:
            heirs = ira.passed_to
            holders.add((heirs.left_by[1] if len(heirs.left_by) > 1 else heirs.person).unique_id)
            split.add(id(heirs))
            taken_over[id(heirs)] = when
            books.basis[id(heirs)] = books.basis[id(ira)]
    if len(holders) > 1 and any(books.basis[id(ira)] > 0 for ira in iras):
        books.split |= split
    for form in note.inherited.values():
        # These pass on as they are; what an account that has ended had left is in the others.
        going_on = [account for account in form.accounts if books.value(account, when) > 0]
        for account in form.accounts:
            taken_over[id(account)] = when
            if going_on and account not in going_on:
                books.basis[id(going_on[0])] += books.basis[id(account)]
                books.basis[id(account)] = 0.0
