# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrate a household spec file of an earlier format to the current one (``life-model migrate``).

:func:`migrate_data` migrates plain data (what ``yaml.safe_load`` gives) and lists what it changed; :func:`migrate_text`
migrates the text of a file, editing it in place so its comments and layout stay. The text it returns always parses to
exactly what :func:`migrate_data` gives: a file whose layout the editor does not handle (a person written on one line,
anchors) is written out again instead, without its comments, and says so.

**Format 1 to 2** (0.7.0). A person holds only what is theirs; the ``us`` and ``canada`` blocks of a person are gone:

========================================================  =====================================================
Format 1 (``people[]``)                                   Format 2
========================================================  =====================================================
``social_security``, ``us.social_security``               ``public_pensions[]``, ``program: social_security``
``canada.cpp``                                            ``public_pensions[]``, ``program: ca_cpp``
``canada.oas``                                            ``prior_residence[]``: years by country
``canada.rrsp_room``, ``canada.tfsa_room``                ``accounts[].opening_room`` of the rrsp or tfsa account
``us.feie``                                               ``tax_elections[]``, ``foreign_earned_income_exclusion``
``us.us_joint_election``                                  ``tax_elections[]``, ``nonresident_spouse_as_resident``
``canada.pension_split``                                  ``tax_elections[]``, ``pension_split``: ``share_pct``
``us.section_3121l_affiliates``                           ``jobs[].covered_by_agreement: [US]`` of the jobs there
``widowed_year``, ``us.widowed_year``                     ``relationships.widowed[]``
``estimated_payments``, ``us.estimated_payments``         the household's ``estimated_payments[]``
``self_employment``, ``us.self_employment``               ``jobs[]``, ``kind: self_employed``
``us.healthcare``, ``us.roth_conversion``                 the same field of the person
``jobs[].stock_plan.espp_*``                              ``jobs[].espp``
``jobs[].stock_plan.refresher_start_year``                ``refresher_delay_years``
``housing[].pmi``, ``housing[].pmi_monthly``              the same field of the home's ``mortgage``, or of the
                                                          event's ``cash_funding`` when that makes the loan
``housing[].mortgage.start_year``                         ``origination``, where it had an effect
``housing[]`` with ``purchase: true``                     a ``buy_home`` event in the first month
``home.down_payment``, ``home.closing_cost_pct``          the same field of the ``buy_home`` event
``home.canada.municipality``                              ``municipality`` of the home
``home.canada.first_time_buyer``                          ``first_time_buyer`` of the ``buy_home`` event
``housing[].canada.municipality``                         ``municipality`` of the home
``housing[].canada.first_time_buyer``                     dropped (it set nothing)
``cash_funding.down_payment_fraction``                    ``cash_pct``, a percent
``prepay_mortgage`` event's ``cash_fraction``             ``cash_pct``, a percent
``accounts[].company_match_pct``                          ``match_tiers``
``accounts[].match_on_bonus``                             ``bonus_is_plan_pay``
``insurance[]`` fields of another kind of policy          dropped (they set nothing)
``insurance[].coverage_amount``                           ``benefit_annual`` of an ``ltc`` policy, else dropped (it set
                                                          nothing)
``insurance[].deductible``, ``max_claims_per_year``       dropped where they set nothing: the first except on ``health``
                                                          and ``ltc``, the second except on ``ltc``
``insurance[].benefits_taxable``                          ``premiums_pretax``
``giving[].tax_deductible``                               ``qualified_charity``
``unpaid_bills_debt``                                     ``debts[]``, ``kind: unpaid_bills_debt``
``state``, ``country``, ``province``                      ``residency[]``, its first entry
``residency[]`` as ``[YYYY-MM, state]``                   ``residency[]`` as ``{from, state}``
``jobs[].sep_ira_contrib_pct``, ``jobs[].sep_account``    ``contribution_plans[]``: ``account``, ``profit_pct``
``housing[].mortgage.renewal_state``                      ``original_schedule``
``renewal_state.acquisition_cap``                         the mortgage's ``acquisition_debt``
``renewal_state.grandfathered_cap``                       the mortgage's ``grandfathered_debt``
``meta.accepted_warnings: [warning]``                     ``[event_after_end]``, the warning that had that code
========================================================  =====================================================

The marriages' ``filing_status: separate`` is a ``tax_elections[]`` item, ``married_filing_separately``; ``joint`` is what
a marriage files without one. A ``move`` event that also ends a rental, sells or buys a home or starts a rental becomes
one event for each (:func:`_plan_moves`), and the filed forms of ``actuals`` are its ``documents``
(:func:`_plan_actuals`); a file of actual records alone is migrated too.

**Earlier spellings of format 2.** A file with ``spec_version: 2`` can have fields under a name that format 2 no longer has:
the two shares of cash, ``home.canada``, the ``refresher_start_year`` of a stock plan and the limits of the insurance
policies above, and these, which no longer have a place:

=======================================================  ======================================================
An earlier spelling of format 2                          Now
=======================================================  ======================================================
``canada.earlier_returns[]``, by person                  ``people[].tax_history.canada.returns[]``
``canada.designated_years[]``, by person                 ``people[].tax_history.canada.designated_years``
``canada.last_lived_in_own_home[]``, by person           ``people[].last_lived_in_own_home``
``accounts[].canada.last_lived_in_own_home``             the same, on the account's owner
``people[].tax_history.canada.last_lived_in_own_home``   the same, on the person
``canada.child_benefit_recipients[]``                    ``tax_elections[]``, ``child_benefit_recipient``
``people[].tax_history.ira_deducted_after_70_half``      the same field of ``people[].tax_history.us``
``canada.home_purchases[]``                              the month in the home's ``purchase_year``
``canada.municipality`` of a ``buy_home`` event          ``home.municipality`` of the event
``canada.first_time_buyer`` of a ``buy_home`` event      ``first_time_buyer`` of the event
``tax_elections[].share`` of a ``pension_split``         ``share_pct``
``estimated_payments[].prior_year_tax``                  ``people[].tax_history.us.returns[]``, ``tax``, last year's
``estimated_payments[].prior_year_agi``                  the same item's ``agi``
=======================================================  ======================================================

Households that the web app saved in a browser have them. They are moved like those of format 1.

**Defaults.** Some fields have another default than in format 1 (:func:`changed_defaults`). A migration does not write them
down: it lists the ones a file leaves out.

The first pass (:func:`_migrate_person`, :class:`_TextMigration`) takes the country blocks apart. The second plans the
other moves from the data, a stage at a time (:data:`_STAGES`), as steps that the data and the text each apply
(:func:`_apply`, :func:`_apply_to_text`).
"""

import copy
import functools
import json
import re
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Any

import yaml

from .text import DuplicateKeyError, NestedTooDeepError, read_text

__all__ = [
    "Change",
    "ChangedDefault",
    "MigratedText",
    "MigrationError",
    "changed_defaults",
    "migrate_data",
    "migrate_text",
    "newer",
    "outdated",
    "outdated_records",
]

#: The format this module migrates to.
CURRENT = 2

#: The ``people[].us`` fields that are the person's field of the same name.
_PERSON_FIELDS = ("widowed_year", "estimated_payments", "healthcare", "self_employment", "roth_conversion")
#: The ``people[].us`` switches that are tax elections.
_US_ELECTIONS = {
    "us_joint_election": "nonresident_spouse_as_resident",
    "feie": "foreign_earned_income_exclusion",
}
#: The ``people[].canada`` blocks that are public pension entries.
_CA_PENSIONS = {"cpp": "ca_cpp"}
#: The field of the ``people[].canada.oas`` block.
_OAS_YEARS = "residence_years_before_run"
#: The ``people[].canada`` rooms, by the account kind whose ``opening_room`` holds them.
_CA_ROOMS = {"rrsp_room": "rrsp", "tfsa_room": "tfsa"}
#: The person fields format 2 no longer has, with where they went.
_MOVED = {
    "social_security": "is now an entry of public_pensions (program: social_security)",
    "us": "is gone: its fields are the person's own, its elections are in tax_elections",
    "canada": "is gone: cpp is an entry of public_pensions, oas is prior_residence, pension_split is in "
    "tax_elections and the rooms are the accounts' opening_room",
}
_GUIDE = "docs/migrating-specs.md"
_RUN_IT = f"Run 'life-model migrate FILE' to update the file (see {_GUIDE})"


def _country(program: str) -> str:
    """The country of a public pension program: how this module names the countries of the format 1 blocks."""
    from ..public_pension import get_public_pension

    return get_public_pension(program).country


def _block_country(block: str) -> str:
    """The country of the person block ``us`` or ``canada``."""
    return _country("social_security" if block == "us" else "ca_cpp")


class MigrationError(ValueError):
    """A spec that cannot be migrated as written: the message says what to settle by hand."""


@dataclass(frozen=True)
class Change:
    """One thing a migration moved: from ``old`` (a path in the old spec) to ``new``."""

    old: str
    new: str

    def __str__(self) -> str:
        return f"{self.old} -> {self.new}"


@dataclass(frozen=True)
class ChangedDefault:
    """A field that a spec leaves out and whose default is another one than in format 1."""

    #: Its path in the migrated spec, and what it is about.
    path: str
    about: str
    was: Any
    now: Any

    def __str__(self) -> str:
        was, now = (str(value).lower() if isinstance(value, bool) else value for value in (self.was, self.now))
        return f"{self.path} ({self.about}): {now}, was {was}"


@dataclass(frozen=True)
class MigratedText:
    """A migrated spec file."""

    text: str
    #: What moved, in file order (empty: the file already was in the current format).
    changes: list[Change]
    #: Whether the file was edited in place. False: it was written out again, and its comments are lost.
    comments_kept: bool = True
    #: The defaults that are not format 1's, for a file of that format which leaves them to the default.
    defaults: list[ChangedDefault] = field(default_factory=list)


def newer(data: Any) -> str | None:
    """Why raw spec ``data`` is of a later format than this version reads and what to do, or None."""
    version = data.get("spec_version") if isinstance(data, Mapping) else None
    if not isinstance(version, int) or version <= CURRENT:
        return None
    return (
        f"this spec is in format {version}, which a newer version of life-model wrote; this one reads format {CURRENT}. "
        "Upgrade life-model to read it."
    )


def outdated(data: Any) -> str | None:
    """Why raw spec ``data`` is not of the current format and what to do, or None when nothing says it is not."""
    if not isinstance(data, Mapping):
        return None
    version = data.get("spec_version", CURRENT)
    if isinstance(version, int) and version < CURRENT:
        return (
            f"this spec is in format {version}, and this version of life-model reads format {CURRENT}: run "
            f"'life-model migrate FILE' to update it (see {_GUIDE})"
        )
    people = data.get("people")
    for i, person in enumerate(people if isinstance(people, (list, tuple)) else ()):
        for name, moved in _MOVED.items():
            if isinstance(person, Mapping) and name in person:
                return f"people[{i}].{name} {moved}. {_RUN_IT}"
    for stage in _STAGES:
        move = _first(lambda stage=stage: stage(data))
        if move is not None:
            return f"{move.old} is not a field of format {CURRENT}: {_ends_at(data, move)}. {_RUN_IT}"
    return None


def _ends_at(data: Any, move: "_Move") -> str:
    """Where a migration of raw ``data`` puts what ``move``, its first, moves (a later one can move it on)."""
    try:
        changes = migrate_data(data)[1]
    except (MigrationError, TypeError, AttributeError, KeyError, IndexError):
        return move.new
    return next((change.new for change in changes if change.old == move.old), move.new)


def outdated_records(records: Any) -> str | None:
    """:func:`outdated` for one year's actual records."""
    if not isinstance(records, Mapping):
        return None
    move = _first(lambda: _plan_records((), records))
    if move is None:
        return None
    return (
        f"{move.old} is not a field of format {CURRENT}: {move.new}: run 'life-model migrate FILE' to update the file "
        f"(see {_GUIDE})"
    )


def _first(plan: "Callable[[], Iterator[_Move]]") -> "_Move | None":
    """The first move of a plan of raw data, or None. Data of the wrong shape (text where a list goes) is the
    schema's to refuse, which it does with the path."""
    try:
        return next(plan(), None)
    except (TypeError, AttributeError, KeyError, IndexError):
        return None


def is_records(data: Any) -> bool:
    """Whether raw ``data`` is a file of actual records, not a household spec."""
    return isinstance(data, Mapping) and "people" not in data and bool(_record_paths(data))


# --- Data ------------------------------------------------------------------------------------------


@dataclass
class _PersonMoves:
    """What format 1 kept on one person, sorted by where format 2 keeps it. Each value has its path under the
    person (``("us", "feie")``)."""

    pensions: list[tuple[tuple[str, ...], str, Any]] = field(default_factory=list)
    elections: list[tuple[tuple[str, ...], dict]] = field(default_factory=list)
    rooms: list[tuple[tuple[str, ...], str, float]] = field(default_factory=list)
    fields: list[tuple[tuple[str, ...], str, Any]] = field(default_factory=list)
    affiliates: list[str] = field(default_factory=list)


def _moves(person: Mapping, where: str) -> _PersonMoves:
    moves = _PersonMoves()
    pid = person.get("id")
    for name, value in person.items():
        if name == "social_security" and value is not None:
            moves.pensions.append(((name,), "social_security", value))
        if name not in ("us", "canada") or value is None:
            continue
        if not isinstance(value, Mapping):
            raise MigrationError(f"{where}.{name} is not a mapping")
        for key, inner in value.items():
            path = (name, key)
            if inner is None:
                continue
            if name == "us" and key == "social_security":
                moves.pensions.append((path, "social_security", inner))
            elif name == "us" and key in _PERSON_FIELDS:
                if person.get(key) is not None:
                    raise MigrationError(f"{where} gives {key} twice, as {key} and as us.{key}: keep one")
                moves.fields.append((path, key, inner))
            elif name == "us" and key in _US_ELECTIONS:
                if inner:
                    moves.elections.append((path, {"election": _US_ELECTIONS[key], "person": pid}))
            elif name == "us" and key == "section_3121l_affiliates":
                moves.affiliates = list(inner)
            elif name == "canada" and key in _CA_PENSIONS:
                moves.pensions.append((path, _CA_PENSIONS[key], inner))
            elif name == "canada" and key == "oas":
                if person.get("prior_residence") is not None or set(inner) != {_OAS_YEARS}:
                    raise MigrationError(f"{where} gives canada.oas and prior_residence: keep one")
                lived = {"country": _block_country(name), "years": inner[_OAS_YEARS]}
                moves.fields.append((path, "prior_residence", [lived]))
            elif name == "canada" and key in _CA_ROOMS:
                moves.rooms.append((path, _CA_ROOMS[key], inner))
            elif name == "canada" and key == "pension_split":
                moves.elections.append((path, {"election": "pension_split", "person": pid, "share_pct": inner}))
            else:
                raise MigrationError(f"{where}.{name}.{key} is not a field of format 1")
    given = {entry.get("program"): f"public_pensions[{k}]" for k, entry in _items(person, "public_pensions")}
    for path, program, _ in moves.pensions:
        if program in given:
            raise MigrationError(
                f"{where} gives {program} twice, as {given[program]} and as {'.'.join(path)}: keep one"
            )
        given[program] = ".".join(path)
    if moves.elections and pid is None:
        raise MigrationError(f"{where} has tax elections and no id: give the person an id first")
    return moves


def _account_of_kind(person: Mapping, kind: str) -> int | None:
    """The index of the person's first account of the Canadian ``kind``."""
    country = _block_country("canada")
    for k, account in enumerate(person.get("accounts") or ()):
        if isinstance(account, Mapping) and account.get("kind") == kind and account.get("country") == country:
            return k
    return None


def _affiliate_jobs(person: Mapping, affiliates: list[str]) -> list[int]:
    """The person's jobs in a country of ``affiliates`` (a job without a country is in the person's)."""
    return [
        k
        for k, job in enumerate(person.get("jobs") or ())
        if isinstance(job, Mapping) and (job.get("country") or person.get("country")) in affiliates
    ]


def _replaced(mapping: Mapping, old: set[str], inserted: "dict[str, dict]") -> dict:
    """``mapping`` without the ``old`` keys, each of ``inserted``'s fields put where its key was, in place of a field of
    that name ``mapping`` has (what it held is in the inserted one)."""
    made = {name for fields in inserted.values() for name in fields}
    out: dict = {}
    for key, value in mapping.items():
        out.update(inserted.get(key, {}))
        if key not in old and key not in made:
            out[key] = value
    return out


def migrate_data(data: Any) -> "tuple[dict, list[Change]]":
    """Raw spec ``data``, or a file of actual records, in the current format, and what moved (``data`` is not
    changed). Raises
    :class:`MigrationError` for a spec it cannot migrate."""
    if not isinstance(data, Mapping):
        raise MigrationError("not a household spec (the file is not a mapping)")
    spec = copy.deepcopy(dict(data))
    if is_records(spec):
        found: list[Change] = []
        _run_stages(spec, found)
        return spec, found
    version = spec.get("spec_version", 1)
    if newer(spec) is not None:
        raise MigrationError(
            f"spec_version {version!r} is not a format this version of life-model knows: a newer version of life-model "
            "wrote the file, so upgrade life-model"
        )
    if version not in (1, CURRENT):
        raise MigrationError(f"spec_version {version!r} is not a format this version of life-model knows")
    if not isinstance(spec.get("people"), list):
        raise MigrationError(
            "not a household spec (no list of people); a change file is migrated by hand, see " + _GUIDE
        )
    changes = []
    if spec.get("spec_version") == 1:
        spec["spec_version"] = CURRENT
        changes.append(Change("spec_version: 1", f"spec_version: {CURRENT}"))
    elections = list(spec.get("tax_elections") or ())
    before = len(elections)
    for i, person in enumerate(spec["people"]):
        if isinstance(person, Mapping):
            spec["people"][i] = _migrate_person(person, f"people[{i}]", elections, changes)
    if len(elections) > before:
        if "tax_elections" not in spec and "events" in spec:
            spec = _replaced(spec, set(), {"events": {"tax_elections": elections}})
        else:
            spec["tax_elections"] = elections
    _run_stages(spec, changes)
    return spec, changes


def changed_defaults(data: Any) -> list[ChangedDefault]:
    """What the raw spec ``data`` leaves to a default that is not format 1's: no move changes those fields, so the results
    follow the new default unless the file gives the old value. None for a spec that says it is of the current format, or
    for actual records."""
    if not isinstance(data, Mapping) or is_records(data) or data.get("spec_version") == CURRENT:
        return []
    spec, _ = migrate_data(data)
    found = []

    def left_out(path: _Path, holder: Mapping, about: str, fields: Mapping[str, tuple[Any, Any]]) -> None:
        for name, (was, now) in fields.items():
            if holder.get(name) is None:
                found.append(ChangedDefault(_text((*path, name)), about, was, now))

    for path, entry in _placed(spec, "public_pensions", {}):
        if entry.get("program") == "social_security":
            left_out(
                path, entry, "Social Security", dict.fromkeys(("spousal_benefit", "fra_from_birth_year"), (False, True))
            )
    for path, account in _placed(spec, "accounts", {"add_account": ("account",)}):
        if account.get("kind") == "daf":
            left_out(path, account, "donor-advised fund", {"growth_pct": (7, "economy")})
    for path, home in _placed(spec, "housing", {"buy_home": ("home",)}):
        expenses = home.get("expenses")
        if isinstance(expenses, Mapping):
            amounts = {"maintenance": "maintenance_annual", "improvement": "improvement_annual", "hoa": "hoa_monthly"}
            grown = {f"{part}_growth_pct": (0, "economy") for part, amount in amounts.items() if expenses.get(amount)}
            left_out((*path, "expenses"), expenses, "costs of a home", grown)
    return found


def _run_stages(spec: dict, changes: list[Change]) -> None:
    """Make every move of the second pass in ``spec``."""
    for stage in _STAGES:
        for move in stage(spec):
            for step in move.steps:
                _check_free(spec, step, move)
                _apply(spec, step)
            came_from = next((k for k, change in enumerate(changes) if change.new == move.old), None)
            if came_from is None:
                changes.append(Change(move.old, move.new))
            else:  # an earlier pass brought it here
                changes[came_from] = Change(changes[came_from].old, move.new)


def _migrate_person(person: Mapping, where: str, elections: list, changes: list[Change]) -> dict:
    moves = _moves(person, where)
    old = {name for name in _MOVED if name in person}
    if not old:
        return dict(person)

    def moved(path: tuple[str, ...], new: str) -> None:
        changes.append(Change(".".join((where, *path)), new))

    inserted: dict[str, dict] = {name: {} for name in old}
    if moves.pensions:
        entries = list(person.get("public_pensions") or ())
        for path, program, block in moves.pensions:
            moved(path, f"{where}.public_pensions[{len(entries)}] (program: {program})")
            entries.append({"program": program, **block})
        inserted[moves.pensions[0][0][0]]["public_pensions"] = entries
    for path, name, value in moves.fields:
        moved(path, f"{where}.{name}")
        inserted[path[0]][name] = value
    out = _replaced(person, old, inserted)
    for path, made in moves.elections:
        moved(path, f"tax_elections[{len(elections)}] (election: {made['election']})")
        elections.append(made)
    for path, kind, room in moves.rooms:
        k = _account_of_kind(out, kind)
        if k is None:
            accounts = out["accounts"] = [
                *(out.get("accounts") or ()),
                {"kind": kind, "country": _block_country("canada")},
            ]
            k = len(accounts) - 1
        account = out["accounts"][k]
        if account.get("opening_room", room) != room:
            raise MigrationError(f"{where} gives {'.'.join(path)} and {where}.accounts[{k}].opening_room: keep one")
        account["opening_room"] = room
        moved(path, f"{where}.accounts[{k}].opening_room ({kind})")
    if moves.affiliates:
        jobs = _affiliate_jobs(out, moves.affiliates)
        for k in jobs:
            job, country = out["jobs"][k], _block_country("us")
            given = job.get("covered_by_agreement") or []
            job["covered_by_agreement"] = given if country in given else [*given, country]
        moved(
            ("us", "section_3121l_affiliates"),
            ", ".join(f"{where}.jobs[{k}].covered_by_agreement" for k in jobs)
            or "dropped: the person has no job in those countries (set covered_by_agreement on one when they do)",
        )
    empty = [name for name in sorted(old) if not any(c.old.startswith(f"{where}.{name}") for c in changes)]
    changes.extend(Change(f"{where}.{name}", "dropped: it sets nothing") for name in empty)
    return out


# --- The moves after the country blocks --------------------------------------------------------------

#: Where a value sits: the keys and indexes from the top of the spec.
_Path = tuple[Any, ...]


@dataclass(frozen=True)
class _Remove:
    """Delete ``key`` from the mapping at ``path``. ``dropped``: its comments stay where they were. Otherwise those that
    did not move with the value do."""

    path: _Path
    key: str
    dropped: bool = False


@dataclass(frozen=True)
class _Add:
    """Give the mapping at ``path`` the field ``key``. ``sources``: the fields it is made of, whose comments it takes."""

    path: _Path
    key: str
    value: Any
    sources: tuple[_Path, ...] = ()


@dataclass(frozen=True)
class _Rename:
    """Call the field ``key`` of the mapping at ``path`` ``new``, where it is."""

    path: _Path
    key: str
    new: str


@dataclass(frozen=True)
class _Set:
    """Give the field ``key`` of the mapping at ``path``, a plain value, the value ``value``."""

    path: _Path
    key: str
    value: str


@dataclass(frozen=True)
class _Replace:
    """Put the field ``new: value`` where the field ``key`` of the mapping at ``path`` is. ``sources``: the other fields
    it is made of, whose comments it takes."""

    path: _Path
    key: str
    new: str
    value: Any
    sources: tuple[_Path, ...] = ()


@dataclass(frozen=True)
class _Insert:
    """Put ``item`` after item ``after`` (-1: first) of the list ``key`` of the mapping at ``path``. ``sources``: as for
    :class:`_Add`."""

    path: _Path
    key: str
    after: int
    item: dict
    sources: tuple[_Path, ...] = ()


@dataclass(frozen=True)
class _Cut:
    """Delete item ``index``, one of several, from the list ``key`` of the mapping at ``path``: its comments moved with
    it."""

    path: _Path
    key: str
    index: int


@dataclass(frozen=True)
class _Append:
    """Add ``item`` to the list ``key`` of the mapping at ``path``, making the list (and the mapping) if needed.
    ``source``: the field it is made of (None: of nothing the file has), a mapping when ``head`` is the ``(key, value)`` put before its fields."""

    path: _Path
    key: str
    item: dict
    source: _Path | None
    head: tuple[str, str] | None = None


@dataclass(frozen=True)
class _Move:
    """One change of the second pass, and the steps that make it."""

    old: str
    new: str
    steps: tuple[Any, ...]


#: The fields only some kinds of policy have, under their name in the earlier file.
_POLICY_FIELDS = {
    "oop_max_annual": ("health",),
    "coinsurance_pct": ("health",),
    "marketplace": ("health",),
    "benefit_pct": ("disability",),
    "benefit_max_monthly": ("disability",),
    "benefit_end_age": ("disability",),
    "benefits_taxable": ("disability",),
    "elimination_months": ("disability", "ltc"),
    "benefit_growth_pct": ("ltc",),
    "lifetime_benefit_max": ("ltc",),
    "waive_premium_in_claim": ("ltc",),
    "coverage_amount": ("ltc",),
    "deductible": ("health", "ltc"),
    "max_claims_per_year": ("ltc",),
}


def _text(path: _Path) -> str:
    """``("people", 0, "jobs")`` as ``people[0].jobs``."""
    out = ""
    for part in path:
        out += f"[{part}]" if isinstance(part, int) else f".{part}" if out else str(part)
    return out


def _items(holder: Any, key: str) -> "Iterator[tuple[int, Mapping]]":
    """The mappings in the list ``holder[key]``, with their indexes."""
    found = holder.get(key) if isinstance(holder, Mapping) else None
    for k, item in enumerate(found if isinstance(found, (list, tuple)) else ()):
        if isinstance(item, Mapping):
            yield k, item


def _placed(data: Mapping, collection: str, events: Mapping[str, tuple[str, ...]]) -> "Iterator[tuple[_Path, Mapping]]":
    """Each item of the people's ``collection``, and each that an event creates (``events``: its fields, by action)."""
    for i, person in _items(data, "people"):
        for k, item in _items(person, collection):
            yield ("people", i, collection, k), item
    for i, event in _items(data, "events"):
        for name in events.get(str(event.get("action")), ()):
            if isinstance(event.get(name), Mapping):
                yield ("events", i, name), event[name]


def _drop(path: _Path, key: str, why: str) -> _Move:
    return _Move(_text((*path, key)), f"dropped: {why}", (_Remove(path, key, dropped=True),))


def _rename(path: _Path, key: str, new: str) -> _Move:
    return _Move(_text((*path, key)), _text((*path, new)), (_Rename(path, key, new),))


def _percent(share: Any) -> Any:
    """``share``, a part of one, in percent, figured in decimal; what is not a number as it is, for the schema to refuse."""
    try:
        percent = Decimal(str(share)) * 100
    except InvalidOperation:
        return share
    if isinstance(share, bool) or not percent.is_finite():
        return share
    return int(percent) if percent == int(percent) else float(percent)


#: The codes of ``meta.accepted_warnings`` that a warning had under another name (None: no warning has it any more).
_WARNING_CODES = {
    "warning": "event_after_end",
    "country_feature_not_modeled": None,
    "municipal_tax_not_in_closing_cash": None,
    "ss_fra_by_birth_year": None,
}


def _plan_warning_codes(data: Mapping) -> "Iterator[_Move]":
    """The entries of ``meta.accepted_warnings``, ``code`` or ``code@path``, whose code has another name now, or none."""

    def renamed(entry: str) -> str | None:
        code, at, place = entry.partition("@")
        new = _WARNING_CODES.get(code, code)
        return new and new + at + place

    meta = data.get("meta")
    given = meta.get("accepted_warnings") if isinstance(meta, Mapping) else None
    given = given if isinstance(given, list) and all(isinstance(entry, str) for entry in given) else []
    old = [entry for entry in given if renamed(entry) != entry]
    if not old:
        return
    named = dict.fromkeys(renamed(entry) for entry in given)
    kept = [code for code in named if code is not None]
    path = _text(("meta", "accepted_warnings"))
    for k, code in enumerate(old, 1):
        new = renamed(code)
        steps = (_Replace(("meta",), "accepted_warnings", "accepted_warnings", kept),) if k == len(old) else ()
        yield _Move(f"{path} ({code})", f"{path} ({new})" if new else "dropped: no warning has this code", steps)


def _plan_cash_percents(data: Mapping) -> "Iterator[_Move]":
    """The shares of the bank cash that a purchase or a prepayment uses."""
    for i, event in _items(data, "events"):
        for path, holder, key in (
            (("events", i, "cash_funding"), event.get("cash_funding"), "down_payment_fraction"),
            (("events", i), event, "cash_fraction"),
        ):
            if not isinstance(holder, Mapping) or key not in holder:
                continue
            if holder.get("cash_pct") is not None:
                raise MigrationError(
                    f"{_text((*path, 'cash_pct'))} is given, and {_text((*path, key))} goes there too: keep one"
                )
            percent = _percent(holder[key])
            steps = (_Replace(path, key, "cash_pct", percent),)
            yield _Move(_text((*path, key)), f"{_text((*path, 'cash_pct'))} ({percent})", steps)


def _plan_pension_split(data: Mapping) -> "Iterator[_Move]":
    """The percent of a pension that an election splits."""
    for i, election in _items(data, "tax_elections"):
        if election.get("election") == "pension_split" and "share" in election:
            yield _rename(("tax_elections", i), "share", "share_pct")


def _plan_homes_sold_before(data: Mapping) -> "Iterator[_Move]":
    """The last year somebody lived in a home sold before the run, which any registered account of theirs had: the household's
    ``canada`` block has it by person."""
    field_name = "last_lived_in_own_home"
    household = data.get("canada")
    given = [entry.get("person") for _, entry in _items(household, field_name)]
    made = len(given)
    for i, person in _items(data, "people"):
        found = [
            (("people", i, "accounts", k), dict(account["canada"]))
            for k, account in _items(person, "accounts")
            if isinstance(account.get("canada"), Mapping) and field_name in account["canada"]
        ]
        years = {account: int(year) for account, block in found if str(year := block[field_name]).isdigit()}
        kept = max(years, key=lambda account: years[account], default=None)
        for account, block in found:
            path = (*account, "canada")
            whole = len(block) == 1
            remove = _Remove(account, "canada") if whole else _Remove(path, field_name)
            old = _text((*path, field_name))
            if account != kept:
                later = f"{_text(kept)} gives a later year" if account in years else "it is no year"
                why = "it is unset" if block[field_name] is None else later
                yield _Move(old, f"dropped: {why}", (replace(remove, dropped=True),))
                continue
            pid = person.get("id")
            if pid in given:
                raise MigrationError(
                    f"{old} and canada.{field_name} both say when {pid} last lived in a home of theirs: keep one"
                )
            item = {"person": pid, "year": years[account]}
            source = path if whole else (*path, field_name)  # (a block that goes takes all its comments along)
            steps = (_Append(("canada",), field_name, item, source), remove)
            yield _Move(old, f"canada.{field_name}[{made}] (person: {pid})", steps)
            made += 1


def _plan_purchase_months(data: Mapping) -> "Iterator[_Move]":
    """The household's list of the months its homes were bought in: each is the home's ``purchase_year``."""
    household = data.get("canada")
    if not isinstance(household, Mapping) or "home_purchases" not in household:
        return
    whole = len(household) == 1
    homes = {
        home["id"]: (("people", i, "housing", k), "purchase_year" in home)
        for i, person in _items(data, "people")
        for k, home in _items(person, "housing")
        if home.get("id") is not None
    }
    remove = _Remove((), "canada", dropped=True) if whole else _Remove(("canada",), "home_purchases", dropped=True)
    moves: list[tuple[str, str, tuple]] = []
    said: dict[Any, tuple[str, str]] = {}  # by home, where a month was given and the month
    for k, bought in _items(household, "home_purchases"):
        old, month = f"canada.home_purchases[{k}] (home: {bought.get('home')})", str(bought.get("month"))
        if bought.get("home") not in homes:
            moves.append((old, "dropped: the household has no such home at the start", ()))
            continue
        path, dated = homes[bought["home"]]
        given = data["people"][path[1]]["housing"][path[3]].get("purchase_year")
        for where, date in ((_text((*path, "purchase_year")), given), said.get(bought["home"], ("", None))):
            if date is not None and str(date) not in (month, month[:4]):
                raise MigrationError(f"{old} says {month} and {where} {date}: keep one")
        if bought["home"] in said:
            moves.append((old, "dropped: it is there twice", ()))
            continue
        said[bought["home"]] = (old, month)
        step = _Set(path, "purchase_year", month) if dated else _Add(path, "purchase_year", month)
        moves.append((old, f"{_text((*path, 'purchase_year'))} ({month})", (step,)))
    for k, (old, new, steps) in enumerate(moves or [("canada.home_purchases", "dropped: it is empty", ())], 1):
        yield _Move(old, new, (*steps, remove) if k >= len(moves) else steps)


#: The field of ``tax_history`` that is one of its ``us`` block.
_US_HISTORY = "ira_deducted_after_70_half"


def _plan_us_history(data: Mapping) -> "Iterator[_Move]":
    """What a person's earlier U.S. returns leave, which was directly in ``tax_history``."""
    for i, person in _items(data, "people"):
        history, path = person.get("tax_history"), ("people", i, "tax_history")
        if not isinstance(history, Mapping) or _US_HISTORY not in history:
            continue
        if history[_US_HISTORY] is None:
            remove = _Remove(path[:-1], path[-1]) if len(history) == 1 else _Remove(path, _US_HISTORY)
            why = "dropped: it is unset"
            yield _Move(_text((*path, _US_HISTORY)), why, (replace(remove, dropped=True),))
            continue
        new, given = (*path, "us"), history.get("us") or {}
        if _US_HISTORY in given:
            raise MigrationError(f"{_text((*path, _US_HISTORY))} goes to {_text(new)}, which has one: keep one")
        block = {**given, _US_HISTORY: history[_US_HISTORY]}
        sources = (new,) if "us" in history else ()
        steps = (_Replace(path, _US_HISTORY, "us", block, sources),)
        yield _Move(_text((*path, _US_HISTORY)), _text((*new, _US_HISTORY)), steps)


#: The lists of the household's ``canada`` block, each of entries by person, with the field of ``people[].tax_history.canada``
#: that has a person's (None: a ``tax_elections`` item).
_CA_LISTS = {
    "earlier_returns": "returns",
    "designated_years": "designated_years",
    "last_lived_in_own_home": "last_lived_in_own_home",
    "child_benefit_recipients": None,
}


def _entries_by_person(data: Mapping, block: Mapping, name: str) -> "Iterator[tuple[int, int, Mapping]]":
    """``(k, i, entry)`` of each entry of the block's list ``name``, about the person ``people[i]``."""
    entries = block.get(name) or ()
    if not isinstance(entries, (list, tuple)) or not all(isinstance(entry, Mapping) for entry in entries):
        raise MigrationError(f"canada.{name} is no list of entries by person")
    index = {person.get("id"): i for i, person in _items(data, "people")}
    for k, entry in enumerate(entries):
        if entry.get("person") not in index:
            raise MigrationError(
                f"canada.{name}[{k}] names {entry.get('person')!r}, who is no person of the household: correct it, or "
                "remove the entry"
            )
        yield k, index[entry["person"]], entry


def _plan_household_block(data: Mapping) -> "Iterator[_Move]":
    """The household's ``canada`` block, whose lists said something of one person in each entry: what their returns from before
    the run leave is on the person, and who is paid the child benefits is their election."""
    block = data.get("canada")
    known = [name for name in _CA_LISTS if name in block] if isinstance(block, Mapping) else []
    if "canada" not in data or not (known or not block):
        return
    histories: dict[int, dict] = {}
    sources: dict[int, list[_Path]] = {}
    moves: list[tuple[str, str]] = []
    elected: list[tuple[dict, _Path]] = []
    elections = len(list(_items(data, "tax_elections")))
    for name in known:
        field_name = _CA_LISTS[name]
        for k, i, entry in _entries_by_person(data, block, name):
            pid = entry["person"]
            old = f"canada.{name}[{k}] (person: {pid})"
            if field_name is None:
                new = f"tax_elections[{elections + len(elected)}] (election: child_benefit_recipient)"
                elected.append(({"election": "child_benefit_recipient", "person": pid}, ("canada", name, k)))
                moves.append((old, new))
                continue
            history = histories.setdefault(i, {})
            sources.setdefault(i, []).append(("canada", name, k))
            new = _text(("people", i, "tax_history", "canada", field_name))
            if field_name == "returns":
                held = history.setdefault(field_name, [])
                new += f"[{len(held)}]"
                held.append({key: value for key, value in entry.items() if key != "person"})
            elif field_name in history:
                raise MigrationError(f"canada.{name}[{k}] is {pid}'s second: keep one")
            else:
                history[field_name] = entry.get("years" if field_name == "designated_years" else "year")
            moves.append((old, new))
        if not block[name]:
            moves.append((f"canada.{name}", "dropped: it is empty"))
    if len(histories) == 1:  # every comment of the block is about the one person
        sources = {i: [("canada",)] for i in histories}
    steps = [step for i, history in histories.items() for step in _history_steps(data, i, history, tuple(sources[i]))]
    steps += [_Append((), "tax_elections", election, source) for election, source in elected]
    if len(known) == len(block or ()):
        steps.append(_Remove((), "canada"))
    else:  # what else it has is the schema's to refuse
        steps += [_Remove(("canada",), name) for name in known]
    for k, (old, new) in enumerate(moves or [("canada", "dropped: it is empty")], 1):
        yield _Move(old, new, tuple(steps) if k >= len(moves) else ())


def _history_steps(
    data: Mapping, i: int, history: dict, sources: tuple[_Path, ...], block: str = "canada"
) -> "Iterator[_Add]":
    """The steps that give ``people[i]`` the ``history`` as the ``block`` of their ``tax_history``, beside what they have there."""
    path: _Path = ("people", i, "tax_history")
    given = data["people"][i].get("tax_history")
    if not isinstance(given, Mapping):
        yield _Add(path[:-1], path[-1], {block: history}, sources)
    elif not isinstance(given.get(block), Mapping):
        yield _Add(path, block, history, sources)
    else:
        for k, (name, value) in enumerate(history.items()):
            yield _Add((*path, block), name, value, () if k else sources)


def _plan_earlier_home(data: Mapping) -> "Iterator[_Move]":
    """When somebody last lived in a home of theirs that was sold before the run: a fact of the person, which the ``canada`` block of
    their ``tax_history`` had (where the earlier stages put it too)."""
    field_name = "last_lived_in_own_home"
    for i, person in _items(data, "people"):
        path: _Path = ("people", i)
        history = person.get("tax_history")
        block = history.get("canada") if isinstance(history, Mapping) else None
        if not isinstance(block, Mapping) or field_name not in block:
            continue
        # The outermost block that held nothing else goes with it.
        holder: _Path = path if len(history) == len(block) == 1 else (*path, "tax_history")
        key = "tax_history" if holder == path else "canada"
        if len(block) > 1:
            holder, key = (*holder, "canada"), field_name
        source, unset = (*path, "tax_history", "canada", field_name), block[field_name] is None
        remove = _Remove(holder, key, dropped=unset)
        if unset:
            yield _Move(_text(source), "dropped: it is unset", (remove,))
            continue
        add = _Add(path, field_name, block[field_name], ((*holder, key),))
        yield _Move(_text(source), _text((*path, field_name)), (add, remove))


#: What an ``estimated_payments`` entry said of last year's return, with the field of an item of ``tax_history.us.returns``.
_LAST_RETURN = {"prior_year_tax": "tax", "prior_year_agi": "agi"}


def _plan_last_returns(data: Mapping) -> "Iterator[_Move]":
    """Last year's tax and AGI, which the policy of whoever pays estimated tax had: the return of the year before the run in
    their ``tax_history``. Of two policies with other figures for a couple's joint return, the run went by the first spouse's."""
    index = {person.get("id"): i for i, person in _items(data, "people")}
    found: dict[int, dict] = {}
    for k, paid in list(_items(data, "estimated_payments")):
        for key in [key for key in _LAST_RETURN if key in paid and paid[key] is None]:
            yield _drop(("estimated_payments", k), key, "it is unset")
        figures = {name: paid[key] for key, name in _LAST_RETURN.items() if paid.get(key) is not None}
        if not figures:
            continue
        pid = paid.get("person")
        if pid not in index:
            raise MigrationError(
                f"estimated_payments[{k}] names {pid!r}, who is no person of the household: correct it, or remove the entry"
            )
        found[k] = figures
    if not found:
        return
    start = _start_year(data)
    if start is None:
        raise MigrationError("meta gives no start_year, which says of what year the prior_year_tax is")
    year = start - 1
    payers = {data["estimated_payments"][k]["person"]: k for k in reversed(found)}
    joint = {}  # each payer whose figures the run did not read, and the spouse whose it did
    for couple in _joint_couples(data, start):
        both = [pid for pid in couple if pid in payers]
        if len(both) == 2 and found[payers[both[0]]] != found[payers[both[1]]]:
            read = next((pid for pid in both if "tax" in found[payers[pid]]), both[0])
            joint |= {pid: read for pid in both if pid != read}
    for k, figures in found.items():
        path: _Path = ("estimated_payments", k)
        pid = data["estimated_payments"][k]["person"]
        keys = [key for key, name in _LAST_RETURN.items() if name in figures]
        old = f"{_text(path)} (person: {pid}): {', '.join(keys)}"
        if pid in joint:
            why = f"dropped: the couple has one joint return, and the run went by {joint[pid]}'s figures"
            yield _Move(old, why, tuple(_Remove(path, key, dropped=True) for key in keys))
            continue
        i = index[pid]
        where: _Path = ("people", i, "tax_history", "us", "returns")
        history = data["people"][i].get("tax_history")
        block = history.get("us") if isinstance(history, Mapping) else None
        returns = list(_items(block, "returns"))
        new = f"{_text((*where, len(returns)))} (year: {year})"
        gone = tuple(_Remove(path, key) for key in keys)
        same = next(((n, filed) for n, filed in returns if filed.get("year") == year), None)
        if same is not None:
            n, filed = same
            if any(filed.get(name) != value for name, value in figures.items()):
                raise MigrationError(f"{old} and {_text((*where, n))} are both of {year}, and differ: keep one")
            yield _Move(
                old, f"dropped: {_text((*where, n))} says the same", tuple(replace(s, dropped=True) for s in gone)
            )
            continue
        item, sources = {"year": year, **figures}, tuple((*path, key) for key in keys)
        steps: tuple[Any, ...]
        if returns:
            steps = (_Append(where[:-1], where[-1], item, sources[0]),)
        elif isinstance(block, Mapping) and "returns" in block:
            steps = (_Replace(where[:-1], "returns", "returns", [item], sources),)
        else:
            steps = tuple(_history_steps(data, i, {"returns": [item]}, sources, "us"))
        yield _Move(old, new, (*steps, *gone))


def _joint_couples(data: Mapping, year: int) -> "Iterator[tuple]":
    """The spouses, the first one first, of each marriage in effect at the start who file a joint return for ``year``."""
    separate = {
        item.get("person")
        for _, item in _items(data, "tax_elections")
        if item.get("election") == "married_filing_separately"
        and (item.get("from") is None or item["from"] <= year)
        and (item.get("until") is None or year <= item["until"])
    }
    for _, marriage in _items(data.get("relationships"), "marriages"):
        couple = tuple(marriage.get("spouses") or ())
        since = marriage.get("year")
        if (since is None or since <= year) and len(couple) == 2 and separate.isdisjoint(couple):
            yield couple


#: What a format 1 ``move`` event did besides moving, in the order it did it: its field, the action that does it now and
#: that event's field.
_MOVE_ACTIONS = (
    ("end_rental", "end_rental", "rental"),
    ("sell_home", "sell_home", "home"),
    ("buy_home", "buy_home", "home"),
    ("new_rental", "start_rental", "rental"),
)


def _plan_moves(data: Mapping) -> "Iterator[_Move]":
    """``move`` events that also change a home: an event for each change, right after the move and in its order. A move
    to nowhere becomes its first change."""
    added = 0
    taken = {event.get("id") for _, event in _items(data, "events")}
    for before, event in list(_items(data, "events")):
        fields = [entry for entry in _MOVE_ACTIONS if entry[0] in event]
        if event.get("action") != "move" or not fields:
            continue
        i = before + added
        path: _Path = ("events", i)
        for name, _, _ in [entry for entry in fields if event[entry[0]] is None]:
            yield _drop(path, name, "it is unset")
        todo = [(entry, event[entry[0]]) for entry in fields if event.get(entry[0]) is not None]
        if not todo:
            continue
        common = {"id", "at", "person", "name", "action", *(name for name, _, _ in _MOVE_ACTIONS)}
        first = todo[0][0]
        eid = event.get("id")
        if not any(value is not None for key, value in event.items() if key not in common):
            todo = todo[1:]
            old = f"{_text(path)}.{first[0]} (of a move to nowhere)"
            steps = (_Set(path, "action", first[1]), _Rename(path, first[0], first[2]))
            made: list[Any] = [_Move(old, f"the event itself, action: {first[1]}", steps)]
        else:
            made = []
        named: tuple[Any, ...] = ()
        if todo and eid is None:
            eid = next(name for n in range(len(taken) + 1) if (name := f"move_{n + 1}") not in taken)
            taken.add(eid)
            named = (_Add(path, "id", eid),)
        yield from made
        anchor, last = eid, i
        for (name, action, target), value in todo:
            new_id = next(
                found
                for n in range(len(taken) + 1)
                if (found := f"{eid}_{action}{f'_{n + 1}' if n else ''}") not in taken
            )
            taken.add(new_id)
            item = {
                "id": new_id,
                "at": {"relative": {"after": anchor, "years": 0}},
                "person": event.get("person"),
                "action": action,
                target: value,
            }
            steps = (*named, _Insert((), "events", last, item, ((*path, name),)), _Remove(path, name))
            new = f"events[{last + 1}] (id: {new_id}, action: {action})"
            if named:
                new += f", after events[{i}] (id: {eid})"
            named = ()
            yield _Move(_text((*path, name)), new, steps)
            anchor, last, added = new_id, last + 1, added + 1


def _plan_business_plans(data: Mapping) -> "Iterator[_Move]":
    """What a business contributes to its owner's plan: a contribution plan of the person."""
    for i, person in _items(data, "people"):
        for k, job in _items(person, "jobs"):
            old = [key for key in ("sep_ira_contrib_pct", "sep_account") if key in job]
            if job.get("kind") != "self_employed" or not old:
                continue
            path: _Path = ("people", i, "jobs", k)
            percent = job.get("sep_ira_contrib_pct")
            if not percent:
                for key in old:
                    yield _drop(path, key, "the business contributes nothing")
                continue
            steps: list[Any] = []
            account = _business_account(person, ("people", i), job, steps)
            plans = person.get("contribution_plans")
            n = len(plans) if isinstance(plans, list) else 0
            item = {"account": account, "profit_pct": percent}
            source = (*path, "sep_ira_contrib_pct")
            steps.append(_Append(("people", i), "contribution_plans", item, source))
            named = job.get("sep_account")
            unused = named is not None and named != account  # (its line says so, and removes it)
            steps += [
                _Remove(path, key, dropped=key == "sep_account") for key in old if key != "sep_account" or not unused
            ]
            yield _Move(_text(source), f"people[{i}].contribution_plans[{n}] (into {account})", tuple(steps))
            if unused:
                yield _drop(
                    path, "sep_account", f"the business contributes to its solo 401(k), {account}, not to {named}"
                )


def _business_account(person: Mapping, path: _Path, job: Mapping, steps: list) -> str:
    """The id of the account a format 1 business contributed to; ``steps`` gets what makes one, or names it."""
    accounts = list(_items(person, "accounts"))
    taken = {account.get("id") for _, account in accounts}
    new_id = next(
        name for n in range(len(taken) + 1) if (name := f"{person.get('id')}_plan{n + 1 if n else ''}") not in taken
    )
    solo = [
        (k, a)
        for k, a in accounts
        if a.get("kind") == "401k" and a.get("job") is not None and a["job"] == job.get("id")
    ]
    if not solo and job.get("sep_account") is not None:
        return job["sep_account"]
    found = solo or [(k, a) for k, a in accounts if a.get("kind") == "traditional_ira"]
    if not found:
        made = {"kind": "traditional_ira", "id": new_id, "balance": 0}
        steps.append(_Append(path, "accounts", made, None))
        return new_id
    if len(found) == 1 and found[0][1].get("id") is None:
        steps.append(_Add((*path, "accounts", found[0][0]), "id", new_id))
        return new_id
    if any(account.get("id") is None for _, account in found):
        raise MigrationError(
            f"{_text(path)} has several accounts their business could contribute to: give each an id, and the business "
            "the sep_account it contributes to"
        )
    return min(account["id"] for _, account in found)


#: The fields of a year's actual records: format 1's forms, and those of both formats.
_FORM_FIELDS = ("form_1040", "schedules", "state_return", "returns", "w2", "form_1099")
_RECORD_FIELDS = {*_FORM_FIELDS, "documents", "paystub", "balances", "spending", "notes"}


def _record_paths(data: Mapping) -> list[_Path]:
    """Where each year's actual records are in a spec, or in a file of them: ``{year: records}``, the same under
    ``actuals``, or one year's."""
    if "people" not in data and data and set(data) <= _RECORD_FIELDS:
        return [()]
    years, path = (data["actuals"], ("actuals",)) if "actuals" in data else (data, ())
    if not isinstance(years, Mapping):
        return []
    return [(*path, year) for year, records in years.items() if str(year).isdigit() and isinstance(records, Mapping)]


def _plan_actuals(data: Mapping) -> "Iterator[_Move]":
    """The filed forms of the actual records."""
    for path in _record_paths(data):
        records: Any = data
        for part in path:
            records = records[part]
        yield from _plan_records(path, records)


def _plan_records(path: _Path, records: Mapping) -> "Iterator[_Move]":
    """One year's forms: its ``documents``."""
    where = "".join(f"{part}." for part in path)
    old = [key for key in _FORM_FIELDS if key in records]
    given = [key for key in old if records[key]]
    if given and records.get("documents"):
        raise MigrationError(f"{where}documents and {where}{given[0]} are both given: keep one")
    documents: list[dict] = []
    alone = {key: records[key] for key in _FORM_FIELDS[:3] if key in given}
    for filed in [*([alone] if alone else []), *(records.get("returns") or ())]:
        if not isinstance(filed, Mapping):
            raise MigrationError(f"{where}returns holds something that is not a return")
        names = {"form_1040": "lines"}
        documents.append({"form": "1040", **{names.get(key, key): value for key, value in filed.items()}})
    documents += [{"form": "W-2", **form} for form in records.get("w2") or ()]
    documents += [dict(form) for form in records.get("form_1099") or ()]
    if documents:
        sources = tuple((*path, key) for key in given)
        steps = (_Add(path, "documents", documents, sources), *(_Remove(path, key) for key in old))
        yield _Move(", ".join(where + key for key in given), f"{where}documents", steps)
        return
    for key in old:
        yield _Move(where + key, "dropped: it is empty", (_Remove(path, key, dropped=True),))


def _plan(data: Mapping) -> "Iterator[_Move]":
    """The moves of whole fields and items, once no person has a country block."""
    yield from _plan_people(data)
    yield from _plan_jobs(data)
    yield from _plan_accounts(data)
    yield from _plan_homes(data)
    for path, policy in _placed(data, "insurance", {}):
        for key, kinds in _POLICY_FIELDS.items():
            if key in policy and policy.get("kind") not in kinds:
                yield _drop(path, key, f"it sets nothing on {policy.get('kind')} insurance")
        if "benefits_taxable" in policy and policy.get("kind") == "disability":
            yield _rename(path, "benefits_taxable", "premiums_pretax")
        if "coverage_amount" in policy and policy.get("kind") == "ltc":
            yield _rename(path, "coverage_amount", "benefit_annual")
    for i, person in _items(data, "people"):
        for k, _ in ((k, item) for k, item in _items(person, "giving") if "tax_deductible" in item):
            yield _rename(("people", i, "giving", k), "tax_deductible", "qualified_charity")
    yield from _plan_filing_status(data)


def _plan_people(data: Mapping) -> "Iterator[_Move]":
    relationships = data.get("relationships")
    widowed = len(list(_items(relationships, "widowed")))
    paid = len(list(_items(data, "estimated_payments")))
    for i, person in _items(data, "people"):
        path: _Path = ("people", i)
        pid = person.get("id")
        for key in ("widowed_year", "estimated_payments", "self_employment"):
            if key not in person:
                continue
            value, source = person[key], (*path, key)
            if value is None:
                yield _drop(path, key, "it is unset")
                continue
            if key == "widowed_year":
                item: dict = {"person": pid, "year": value}
                step = _Append(("relationships",), "widowed", item, source)
                new, widowed = f"relationships.widowed[{widowed}]", widowed + 1
            elif not isinstance(value, Mapping):
                raise MigrationError(f"{_text(source)} is not a mapping")
            elif key == "estimated_payments":
                step = _Append((), key, {"person": pid, **value}, source, ("person", str(pid)))
                new, paid = f"estimated_payments[{paid}]", paid + 1
            else:
                step = _Append(path, "jobs", {"kind": "self_employed", **value}, source, ("kind", "self_employed"))
                jobs = person.get("jobs")
                new = f"{_text(path)}.jobs[{len(jobs) if isinstance(jobs, list) else 0}] (kind: self_employed)"
            yield _Move(_text(source), new, (step, _Remove(path, key)))
        if "unpaid_bills_debt" in person:
            if not person["unpaid_bills_debt"]:
                yield _drop(path, "unpaid_bills_debt", "no debt")
                continue
            source = (*path, "unpaid_bills_debt")
            debts = person.get("debts")
            item = {"kind": "unpaid_bills_debt", "balance": person["unpaid_bills_debt"]}
            new = f"{_text(path)}.debts[{len(debts) if isinstance(debts, list) else 0}] (kind: unpaid_bills_debt)"
            yield _Move(_text(source), new, (_Append(path, "debts", item, source), _Remove(path, source[-1])))


def _plan_residency(data: Mapping) -> "Iterator[_Move]":
    """Where each person lives, which format 1 kept in ``state`` / ``country`` / a region field and ``residency``: one
    ``residency``, the first residence first."""
    from ..countries import known_countries
    from .residence import start_month

    place_fields = {"country", *(c.region_field for c in known_countries() if c.region_field is not None)}
    for i, person in _items(data, "people"):
        path: _Path = ("people", i)
        old = [key for key in person if key in place_fields]
        given = {key: person[key] for key in old if person[key] is not None}
        dated = person.get("residency") or []
        if not old and not any(isinstance(entry, (list, tuple)) for entry in dated):
            continue
        if not given and not dated:
            for key in old:
                yield _drop(path, key, "it is unset")
            continue
        entries = [{"from": e[0], "state": e[1]} if isinstance(e, (list, tuple)) else dict(e) for e in dated]
        if any("from" not in entry for entry in entries):
            raise MigrationError(f"{_text(path)} gives {old[0]} and a residency without a 'from': keep one")
        meta = data.get("meta") or {}
        if meta.get("start") is None and meta.get("start_year") is None:
            raise MigrationError("meta gives no start_year, which says where each person lives when the run starts")
        first = start_month(SimpleNamespace(start=meta.get("start"), start_year=meta.get("start_year")))
        start = f"{first // 12:04d}-{first % 12 + 1:02d}"
        # As format 1 read it: the residence at the start, replaced by an entry of that very month; entries before it
        # did nothing, and of two for one month the later one counted.
        timeline = {start: given} if given else {}
        timeline.update({entry["from"]: entry for entry in entries if entry["from"] >= start})
        value = [timeline[when] for when in sorted(timeline)]
        sources = [key for key in person if key in old or key == "residency"]
        if not value:
            yield _drop(path, "residency", "it ends before the run starts")
            continue
        anchor, *others = sources
        steps = [_Replace(path, anchor, "residency", value, tuple((*path, key) for key in others))]
        yield _Move(
            ", ".join(_text((*path, key)) for key in sources),
            _text((*path, "residency")) + (f"[0] to [{len(value) - 1}]" if len(value) > 1 else "[0]"),
            (*steps, *(_Remove(path, key) for key in others if key != "residency")),
        )


def _plan_jobs(data: Mapping) -> "Iterator[_Move]":
    for path, job in _placed(data, "jobs", {"change_job": ("new_job",)}):
        plan = job.get("stock_plan")
        if not isinstance(plan, Mapping):
            continue
        if "refresher_start_year" in plan:
            yield _rename((*path, "stock_plan"), "refresher_start_year", "refresher_delay_years")
        old = [key for key in plan if str(key).startswith("espp_")]
        if not old:
            continue
        where = (*path, "stock_plan")
        espp = {key.removeprefix("espp_"): plan[key] for key in old if plan[key] is not None}
        # What is left of the plan; with nothing, the plan was only there to hold the ESPP.
        rest = [_Remove(where, key) for key in old] if len(old) < len(plan) else [_Remove(path, "stock_plan")]
        if not espp.get("contribution_pct"):
            why = "dropped: without a contribution the plan buys nothing"
            yield _Move(f"{_text(where)}.espp_*", why, tuple(rest))
            continue
        made = _Add(path, "espp", espp, tuple((*where, key) for key in old))
        yield _Move(f"{_text(where)}.espp_*", f"{_text(path)}.espp", (made, *rest))


def _plan_accounts(data: Mapping) -> "Iterator[_Move]":
    for path, account in _placed(data, "accounts", {"add_account": ("account",)}):
        percent = account.get("company_match_pct")
        if "company_match_pct" in account and not percent:
            yield _drop(path, "company_match_pct", "no match")
        elif percent:
            if account.get("match_tiers"):
                raise MigrationError(f"{_text(path)} gives match_tiers and company_match_pct: keep one")
            source = (*path, "company_match_pct")
            tiers = [{"match_pct": percent, "up_to_pay_pct": 100}]
            unset = [_Remove(path, "match_tiers")] if "match_tiers" in account else []
            steps = (*unset, _Add(path, "match_tiers", tiers, (source,)), _Remove(path, "company_match_pct"))
            yield _Move(_text(source), f"{_text(path)}.match_tiers ({percent:g}% of every dollar deferred)", steps)
        if "match_on_bonus" in account:
            if "bonus_is_plan_pay" in account:
                if account["bonus_is_plan_pay"] != account["match_on_bonus"]:
                    raise MigrationError(f"{_text(path)} gives bonus_is_plan_pay and match_on_bonus: keep one")
                yield _drop(path, "match_on_bonus", "bonus_is_plan_pay says the same")
                continue
            source = (*path, "match_on_bonus")
            made = _Add(path, "bonus_is_plan_pay", account["match_on_bonus"], (source,))
            yield _Move(_text(source), f"{_text(path)}.bonus_is_plan_pay", (made, _Remove(path, "match_on_bonus")))


def _start_year(data: Mapping) -> int | None:
    """The first simulated year."""
    meta = data.get("meta")
    if not isinstance(meta, Mapping):
        return None
    year = meta.get("start_year") or str(meta.get("start") or "")[:4]
    return int(year) if str(year).isdigit() else None


def _plan_homes(data: Mapping) -> "Iterator[_Move]":
    start = _start_year(data)
    for path, home in _placed(data, "housing", {"buy_home": ("home",), "move": ("buy_home",)}):
        mortgage = home.get("mortgage")
        loan = (*path, "mortgage")
        funding = data["events"][path[1]].get("cash_funding") if path[0] == "events" else None
        # The loan the insurance is on: the home's mortgage, or the one its purchase makes.
        insured, terms = (loan, mortgage) if mortgage is not None else ((*path[:-1], "cash_funding"), funding)
        for key in ("pmi", "pmi_monthly"):
            if key not in home:
                continue
            if not isinstance(terms, Mapping):
                yield _drop(path, key, "the home has no mortgage")
            elif key in terms:
                other = "its mortgage" if insured is loan else "the event's cash_funding"
                raise MigrationError(f"{_text(path)} gives {key} on the home and on {other}: keep one")
            else:
                steps = (_Add(insured, key, home[key], ((*path, key),)), _Remove(path, key))
                yield _Move(_text((*path, key)), _text((*insured, key)), steps)
        if not isinstance(mortgage, Mapping):
            continue
        if "renewal_state" in mortgage:
            yield from _plan_renewal(loan, mortgage["renewal_state"])
        if "start_year" not in mortgage:
            continue
        year = mortgage["start_year"]
        known = any(mortgage.get(key) is not None for key in ("balance", "payments_made", "origination"))
        bought = data["events"][path[1]].get("at") if path[0] == "events" else None
        now = (bought.get("year") if isinstance(bought, Mapping) else None) or start
        if year is None or known or now is None or year >= now:
            why = "it set nothing here; give origination (YYYY-MM) if the statement has it"
            yield _drop(loan, "start_year", why)
            continue
        source = (*loan, "start_year")
        steps = (_Add(loan, "origination", f"{year}-01", (source,)), _Remove(loan, "start_year"))
        yield _Move(_text(source), f"{_text(loan)}.origination ({year}-01)", steps)


#: What a format 1 home said of its purchase, with the value that said nothing.
_PURCHASE_FIELDS = {"down_payment": 0, "closing_cost_pct": None}


def _plan_purchases(data: Mapping) -> "Iterator[_Move]":
    """What was paid for a home: the ``buy_home`` event has it. A home in ``housing`` is one that is owned already."""
    for path, home in _placed(data, "housing", {"buy_home": ("home",)}):
        bought = path[0] == "events"
        if not bought and home.get("purchase"):
            continue  # :func:`_plan_start_purchases`
        for key, nothing in _PURCHASE_FIELDS.items():
            if key not in home:
                continue
            if home[key] is None:
                yield _drop(path, key, "it is unset")
            elif home[key] == nothing:
                unpaid = "it is 0: without one the event pays the price less the mortgage"
                yield _drop(path, key, unpaid if bought else "it is 0, as without it")
            elif not bought:
                yield _drop(path, key, "it was paid before the run, and set nothing")
            elif data["events"][path[1]].get(key) is not None:
                raise MigrationError(f"{_text(path)} gives {key} on the event and on its home: keep one")
            else:
                event = path[:-1]
                steps = (_Add(event, key, home[key], ((*path, key),)), _Remove(path, key))
                yield _Move(_text((*path, key)), _text((*event, key)), steps)
        if "purchase" in home:
            yield _drop(path, "purchase", "the event buys it" if bought else "a home in housing is owned already")
        if "canada" in home:
            yield from _plan_purchase_block(data, path, home["canada"])


def _plan_purchase_block(data: Mapping, path: _Path, block: Any) -> "Iterator[_Move]":
    """The ``canada`` block of the home at ``path``: what it says is about the purchase, so the ``buy_home`` event has it."""
    where = (*path, "canada")
    fields = dict(block) if isinstance(block, Mapping) else {}
    bought = path[0] == "events"
    event = path[:-1]
    given = data["events"][path[1]].get("canada") if bought else None
    given = given if isinstance(given, Mapping) else None
    moved, here, moves = {}, {}, []
    for key, value in fields.items():
        old, new = _text((*where, key)), _text((*event, "canada", key))
        if value is None:
            moves.append((old, "dropped: it is unset"))
        elif not bought and key == "municipality":
            here[key] = value
            moves.append((old, _text((*path, key))))
        elif not bought:
            moves.append((old, "dropped: the home was bought before the run"))
        elif key == "municipality" and given is not None and given.get(key) is not None:
            moves.append((old, "dropped: the purchase gives its own"))
        else:
            moved[key] = value
            moves.append((old, new))
    steps: list[Any] = []
    # The first step takes the comments of the whole block along.
    if moved and given is None:
        steps = [_Add(event, "canada", moved, (where,))]
    elif moved:
        steps = [
            _Add((*event, "canada"), key, value, () if k else (where,)) for k, (key, value) in enumerate(moved.items())
        ]
    steps += [_Add(path, key, value, (where,)) for key, value in here.items()]
    steps.append(_Remove(path, "canada", dropped=not (moved or here)))
    for k, (old, new) in enumerate(moves or [(_text(where), "dropped: it is empty")]):
        yield _Move(old, new, tuple(steps) if k == 0 else ())


#: The fields of a ``buy_home`` event's ``canada`` block, facts of a purchase in any country: whether the home has it, or the
#: event.
_PURCHASE_FACTS = {"municipality": True, "first_time_buyer": False}


def _plan_purchase_facts(data: Mapping) -> "Iterator[_Move]":
    """The ``canada`` block of a ``buy_home`` event: its municipality is the home's, and whether it is a first purchase the
    event's."""
    for i, event in _items(data, "events"):
        if event.get("action") != "buy_home" or "canada" not in event:
            continue
        path: _Path = ("events", i)
        block = event["canada"]
        if not block:
            yield _drop(path, "canada", "it is empty")
            continue
        known = [key for key in _PURCHASE_FACTS if isinstance(block, Mapping) and key in block]
        if not isinstance(event.get("home"), Mapping):
            continue  # the schema's to refuse
        for k, key in enumerate(known, 1):
            whole = k == len(known) == len(block)  # (else what is left of it is the schema's to refuse)
            source = (*path, "canada", key)
            new = (*path, "home") if _PURCHASE_FACTS[key] else path
            unset = block[key] is None
            steps: list[Any] = (
                [] if unset else [_Add(new, key, block[key], (source[:-1] if len(block) == 1 else source,))]
            )
            if k == len(known):
                gone = [_Remove(path, "canada")] if whole else [_Remove(source[:-1], name) for name in known]
                steps += [replace(step, dropped=unset and len(known) == 1) for step in gone]
            yield _Move(_text(source), "dropped: it is unset" if unset else _text((*new, key)), tuple(steps))


def _plan_start_purchases(data: Mapping) -> "Iterator[_Move]":
    """A home in ``housing`` bought at the start (``purchase: true``): a ``buy_home`` event in the first month."""
    found = [
        (i, k, person, home)
        for i, person in _items(data, "people")
        for k, home in _items(person, "housing")
        if home.get("kind") == "home" and home.get("purchase")
    ]
    if not found:
        return
    meta = data.get("meta") or {}
    first = meta.get("start_year") if meta.get("start") is None else meta["start"]
    if first is None:
        raise MigrationError("meta gives no start_year, which is when a home with 'purchase: true' is bought")
    at = dict(zip(("year", "month"), (int(part) for part in str(first).split("-")), strict=False))
    left = {i: len(person["housing"]) for i, _, person, _ in found}
    gone = dict.fromkeys(left, 0)
    some = bool(data.get("events"))
    for n, (i, k, person, home) in enumerate(found):
        hid = home.get("id")
        for j, other in _items(data, "people"):
            for m, debt in _items(other, "debts"):
                if hid is not None and debt.get("home") == hid:
                    raise MigrationError(
                        f"people[{i}].housing[{k}] is bought at the start and secures people[{j}].debts[{m}]: a line on "
                        "a home that an event buys cannot be there before it. Write the home as already owned"
                    )
        where: _Path = ("people", i, "housing", k - gone[i])
        moved = {"purchase", *_PURCHASE_FIELDS}
        kept = {key: value for key, value in home.items() if key not in moved}
        event = {"at": at, "person": person.get("id"), "action": "buy_home", "home": kept}
        event |= {key: home[key] for key, nothing in _PURCHASE_FIELDS.items() if home.get(key) not in (None, nothing)}
        # Its country block is about the purchase (:func:`_plan_purchase_block`).
        block = {key: value for key, value in (kept.pop("canada", None) or {}).items() if value is not None}
        if block:
            event["canada"] = block
        left[i] -= 1
        cut = _Cut(("people", i), "housing", k - gone[i]) if left[i] else _Remove(("people", i), "housing")
        gone[i] += 1
        sources = tuple((*where, key) for key in home)
        if n or some:
            step: Any = _Insert((), "events", n - 1, event, sources)
        elif "events" in data:
            step = _Replace((), "events", "events", [event], sources)
        else:
            step = _Add((), "events", [event], sources)
        yield _Move(f"people[{i}].housing[{k}] (purchase: true)", f"events[{n}] (action: buy_home)", (step, cut))


def _plan_renewal(loan: _Path, state: Any) -> "Iterator[_Move]":
    """A mortgage's ``renewal_state``: the schedule it was taken out on, and two limits that are the loan's own."""
    if state is None:
        yield _drop(loan, "renewal_state", "it is unset")
        return
    if not isinstance(state, Mapping):
        raise MigrationError(f"{_text(loan)}.renewal_state is not a mapping")
    path = (*loan, "renewal_state")
    for key, new in (("acquisition_cap", "acquisition_debt"), ("grandfathered_cap", "grandfathered_debt")):
        # Without a grandfathered_debt it is figured from the month the loan was taken out; format 1 took 0.
        early = new == "grandfathered_debt" and str(state.get("origination") or "9999") <= "2017-12"
        value = state.get(key)
        if value is None and not early:
            if key in state:
                yield _drop(path, key, "it is unset")
            continue
        if not value and new == "grandfathered_debt" and not early:
            yield _drop(path, key, "a loan this recent has none")
            continue
        source = (*path, key)
        given = key in state
        steps = (_Add(loan, new, value or 0, (source,) if given else ()), *([_Remove(path, key)] if given else []))
        yield _Move(_text(source) if given else f"{_text(path)} without {key}", _text((*loan, new)), steps)
    yield _rename(loan, "renewal_state", "original_schedule")


def _plan_filing_status(data: Mapping) -> "Iterator[_Move]":
    """``filing_status`` of the marriages and ``marry`` events: separate returns are an election one spouse makes."""
    couples: list[tuple[_Path, Mapping, tuple]] = []
    for i, marriage in _items(data.get("relationships"), "marriages"):
        couples.append((("relationships", "marriages", i), marriage, tuple(marriage.get("spouses") or ())))
    for i, event in _items(data, "events"):
        if event.get("action") == "marry":
            couples.append((("events", i), event, (event.get("person"), event.get("spouse"))))
    statuses: dict[Any, set] = {}
    for _, item, spouses in couples:
        for pid in spouses:
            statuses.setdefault(pid, set()).add(item.get("filing_status") or "joint")
    made = len(list(_items(data, "tax_elections")))
    elected: set = set()
    for path, item, spouses in couples:
        if "filing_status" not in item:
            continue
        if item["filing_status"] != "separate":
            yield _drop(path, "filing_status", "a married couple files jointly without an election")
            continue
        if any(len(statuses[pid]) > 1 for pid in spouses):
            raise MigrationError(
                f"{_text(path)}: a spouse files separately in one marriage and jointly in another: remove filing_status "
                "and add a married_filing_separately item to tax_elections with its 'from' and 'until' years"
            )
        source = (*path, "filing_status")
        if spouses[0] in elected:
            yield _drop(path, "filing_status", f"{spouses[0]} already elects separate returns")
            continue
        elected.add(spouses[0])
        election = {"election": "married_filing_separately", "person": spouses[0]}
        steps = (_Append((), "tax_elections", election, source), _Remove(path, "filing_status"))
        yield _Move(_text(source), f"tax_elections[{made}] (election: married_filing_separately)", steps)
        made += 1


#: The second pass, a stage at a time: each plans its moves from the data as the stages before it left them.
_STAGES: "tuple[Callable[[Mapping], Iterator[_Move]], ...]" = (
    _plan_warning_codes,
    _plan_cash_percents,
    _plan_pension_split,
    _plan_homes_sold_before,
    _plan_purchase_months,
    _plan_us_history,
    _plan_household_block,
    _plan_earlier_home,
    _plan_moves,
    _plan,
    _plan_last_returns,
    _plan_purchases,
    _plan_start_purchases,
    _plan_purchase_facts,
    _plan_business_plans,
    _plan_residency,
    _plan_actuals,
)


def _check_free(spec: dict, step: Any, move: _Move) -> None:
    """Refuse a step that would put a value where the file already has one."""
    name = step.key if isinstance(step, _Add) else step.new if isinstance(step, _Rename) else None
    holder: Any = spec
    for part in step.path if name is not None else ():
        holder = holder[part]
    if name is not None and holder.get(name) is not None:
        raise MigrationError(f"{_text((*step.path, name))} is given, and {move.old} goes there too: keep one")


def _apply(spec: dict, step: Any) -> None:
    """Make one step of a move in the data."""
    holder: Any = spec
    for part in step.path:
        if isinstance(step, _Append) and isinstance(holder, dict) and holder.get(part) is None:
            holder[part] = {}
        holder = holder[part]
    if isinstance(step, _Remove):
        del holder[step.key]
    elif isinstance(step, _Add):
        holder[step.key] = copy.deepcopy(step.value)
    elif isinstance(step, _Set):
        holder[step.key] = step.value
    elif isinstance(step, _Rename):
        renamed = {step.new if key == step.key else key: value for key, value in holder.items()}
        holder.clear()
        holder.update(renamed)
    elif isinstance(step, _Replace):
        replaced = {}
        for key, value in holder.items():
            if key == step.key:
                replaced[step.new] = copy.deepcopy(step.value)
            elif key != step.new:
                replaced[key] = value
        holder.clear()
        holder.update(replaced)
    elif isinstance(step, _Insert):
        holder[step.key].insert(step.after + 1, copy.deepcopy(step.item))
    elif isinstance(step, _Cut):
        del holder[step.key][step.index]
    else:
        holder[step.key] = [*(holder.get(step.key) or ()), copy.deepcopy(step.item)]


# --- Text ------------------------------------------------------------------------------------------


class _Unhandled(Exception):
    """A layout the text editor does not handle."""


def migrate_text(text: str, fmt: str | None = None) -> MigratedText:
    """The text of a spec file (``fmt``: ``"yaml"`` or ``"json"``; JSON when unset and it starts with ``{``) in the
    current format, with its comments and layout. A file that needs no change is returned as it is."""
    if fmt is None:
        fmt = "json" if text.lstrip().startswith("{") else "yaml"
    try:
        data = read_text(text, fmt)
    except DuplicateKeyError as error:
        raise MigrationError(f"{error.path}: {error}: keep one, or join what they hold") from None
    except NestedTooDeepError as error:
        raise MigrationError(str(error)) from None
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise MigrationError(f"not readable as {fmt.upper()}: {error}") from None
    migrated, changes = migrate_data(data)
    defaults = changed_defaults(data)
    if not changes:
        return MigratedText(text, [], defaults=defaults)
    if fmt == "json":
        return MigratedText(json.dumps(migrated, indent=2) + "\n", changes, defaults=defaults)
    try:
        edited = _TextMigration(text, migrated).run()
        for stage in _STAGES:
            for move in list(stage(yaml.safe_load(edited))):
                for step in move.steps:
                    edited = _apply_to_text(edited, step)
        # A comment whose place is gone, with nothing else to stand by, goes to the end.
        lost = _missing(_YamlText(text).all_comments(), _YamlText(edited).all_comments())
        if lost:
            edited = "\n".join([edited.rstrip("\n"), *lost, ""])
        if read_text(edited, "yaml") == migrated:
            return MigratedText(edited, changes, defaults=defaults)
    except (_Unhandled, yaml.YAMLError, DuplicateKeyError):
        pass
    plain = yaml.safe_dump(migrated, sort_keys=False, allow_unicode=True, default_flow_style=False, width=100)
    return MigratedText(plain, changes, comments_kept="#" not in text, defaults=defaults)


def _column(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_comment(line: str) -> bool:
    return line.lstrip(" ").startswith("#")


def _missing(comments: list[str], kept: list[str]) -> list[str]:
    """Those of ``comments`` that ``kept`` does not have, each counted as often as it is there."""
    left = Counter(kept)
    left.subtract(comments)
    missing = []
    for comment in reversed(comments):
        if left[comment] < 0:
            left[comment] += 1
            missing.append(comment)
    return missing[::-1]


def _shift(line: str, by: int) -> str:
    """``line`` indented ``by`` more columns (fewer when negative; never past its first character)."""
    if not line.strip():
        return ""
    return " " * max(0, _column(line) + by) + line.lstrip(" ")


@dataclass
class _Entry:
    """One ``key: value`` of a block mapping, by its lines: ``lead`` the comment lines directly above it, ``first`` and
    ``last`` its own (the comments indented under it included)."""

    key: str
    node: Any
    lead: int
    first: int
    last: int
    column: int


class _YamlText:
    """The text of a YAML file with its parsed nodes: how both passes read it."""

    def __init__(self, text: str):
        self.text = text
        self.lines = text.split("\n")
        self.root = yaml.compose(text, Loader=yaml.SafeLoader)

    # -- reading --

    def end_line(self, node: Any) -> int:
        """The last line of ``node``'s own text (a block collection's end mark is where the next token starts)."""
        if isinstance(node, yaml.ScalarNode) or node.flow_style:
            last = node.end_mark.line
            if node.end_mark.column == 0 and last > node.start_mark.line:  # a block scalar ends on the next line
                last -= 1
            while last > node.start_mark.line and not self.lines[last].strip():
                last -= 1
            return last
        children = [value for _, value in node.value] if isinstance(node, yaml.MappingNode) else node.value
        return max((self.end_line(child) for child in children), default=node.start_mark.line)

    def entries(self, node: Any) -> list[_Entry]:
        """The entries of a block mapping."""
        if not isinstance(node, yaml.MappingNode) or node.flow_style:
            raise _Unhandled
        found = []
        for key, value in node.value:
            first, column = key.start_mark.line, key.start_mark.column
            last = max(first, self.end_line(value))
            while last + 1 < len(self.lines) and self.under(last + 1, column):
                last += 1
            lead = first
            if _column(self.lines[first]) == column:
                while lead > 0 and _is_comment(self.lines[lead - 1]) and _column(self.lines[lead - 1]) == column:
                    lead -= 1
            found.append(_Entry(key.value, value, lead, first, last, column))
        return found

    def under(self, line: int, column: int) -> bool:
        """Whether ``line`` is a comment indented under an entry at ``column``."""
        return _is_comment(self.lines[line]) and _column(self.lines[line]) > column

    def after_colon(self, entry: _Entry) -> str:
        """What the entry's first line has after ``key:``."""
        return self.lines[entry.first][entry.column :].split(":", 1)[1].strip()

    def field_lines(self, entry: _Entry, column: int) -> list[str]:
        """The entry's lines, comments included, moved to ``column``."""
        by = column - entry.column
        return [_shift(line, by) for line in self.lines[entry.lead : entry.last + 1]]

    def item_lines(self, entry: _Entry, column: int, head: str) -> list[str]:
        """The entry, a mapping, as a list item whose dash is at ``column`` and whose first field is ``head``
        (``program: social_security``)."""
        pad = " " * column
        lead = [_shift(line, column - entry.column) for line in self.lines[entry.lead : entry.first]]
        rest = self.after_colon(entry)
        node = entry.node
        if not isinstance(node, yaml.MappingNode) or rest.startswith("!"):
            raise _Unhandled
        if node.flow_style:
            if not rest.startswith("{"):
                raise _Unhandled
            inner = rest[1:].lstrip()
            comma = "" if inner.startswith("}") else ", "
            body = self.lines[entry.first + 1 : entry.last + 1]
            return [*lead, f"{pad}- {{{head}{comma}{inner}", *(_shift(line, 2) for line in body)]
        if rest and not rest.startswith("#"):
            raise _Unhandled
        by = column + 2 - node.value[0][0].start_mark.column
        body = [_shift(line, by) for line in self.lines[entry.first + 1 : entry.last + 1]]
        return [*lead, f"{pad}- {head}" + (f"  {rest}" if rest else ""), *body]

    @functools.cached_property
    def scalars(self) -> dict[int, list[yaml.ScalarToken]]:
        """The scalars of the file by each line they are on."""
        found: dict[int, list[yaml.ScalarToken]] = {}
        for token in yaml.scan(self.text):
            if isinstance(token, yaml.ScalarToken):
                for line in range(token.start_mark.line, token.end_mark.line + 1):
                    found.setdefault(line, []).append(token)
        return found

    def comment_on(self, line: int) -> list[str]:
        """The comment on ``line`` of the text, if any (a ``#`` in a quoted value is not one)."""
        text = self.text.split("\n")[line]
        for found in re.finditer(r"(?:^|(?<=\s))#", text):
            at = (line, found.start())
            if not any(
                (t.start_mark.line, t.start_mark.column) <= at < (t.end_mark.line, t.end_mark.column)
                for t in self.scalars.get(line, ())
            ):
                return [text[found.start() :].rstrip()]
        return []

    def all_comments(self) -> list[str]:
        """Every comment of the text, in its order."""
        return [comment for line in range(len(self.lines)) for comment in self.comment_on(line)]

    def comments(self, entry: _Entry) -> "tuple[list[str], str]":
        """A one-line entry's comments: the lines above it, and the one after its value."""
        above = [line.strip() for line in self.lines[entry.lead : entry.first]]
        found = re.search(r"\s(#.*)$", self.lines[entry.last][entry.node.end_mark.column :])
        return above, f"  {found.group(1)}" if found and entry.last == entry.node.end_mark.line else ""


class _TextMigration(_YamlText):
    """The first pass: edits the text of a format 1 YAML file into ``migrated``'s, line by line. The caller checks the
    result, so a layout this gets wrong costs the comments, never the data."""

    def __init__(self, text: str, migrated: dict):
        if any(isinstance(token, (yaml.AnchorToken, yaml.AliasToken)) for token in yaml.scan(text)):
            raise _Unhandled  # an alias's text is where its anchor is
        super().__init__(text)
        self.migrated = migrated
        #: Replacement lines by ``(first, last)`` line (``last`` = ``first - 1``: an insertion before ``first``).
        self.edits: list[tuple[int, int, list[str]]] = []
        #: The text of the new ``tax_elections`` items.
        self.elections: list[str] = []

    def add_key(self, node: Any, key: str, value: str, above: list[str], after: str) -> None:
        """Add ``key: value`` at the end of a mapping (an item of ``accounts`` or ``jobs``)."""
        if node.flow_style:
            line, column = node.end_mark.line, node.end_mark.column - 1
            text = self.lines[line]
            if text[column] != "}" or above or any(edit[0] <= line <= edit[1] for edit in self.edits):
                raise _Unhandled
            head = text[:column].rstrip()
            self.edits.append((line, line, [f"{head}, {key}: {value}{text[column:]}{after}"]))
            return
        last = self.entries(node)[-1]
        pad = " " * last.column
        self.edits.append((last.last + 1, last.last, [*(pad + c for c in above), f"{pad}{key}: {value}{after}"]))

    # -- the migration --

    def run(self) -> str:
        top = {entry.key: entry for entry in self.entries(self.root)}
        version = top.get("spec_version")
        if version is not None:
            line = self.lines[version.first]
            changed = re.sub(r"(spec_version\s*:\s*)1\b", rf"\g<1>{CURRENT}", line, count=1)
            self.edits.append((version.first, version.first, [changed]))
        if "people" in top:  # else a file of actual records
            people = top["people"].node
            if people.flow_style:
                raise _Unhandled
            for node, migrated in zip(people.value, self.migrated["people"], strict=True):
                self.person(node, migrated)
        if self.elections:
            if "tax_elections" in top:
                raise _Unhandled
            events = top.get("events")
            block = ["tax_elections:", *self.elections]
            if events is not None:
                self.edits.append((events.lead, events.lead - 1, block))
            else:
                last = max(entry.last for entry in top.values())
                self.edits.append((last + 1, last, block))
        # From the bottom up, so the lines above keep their numbers; insertions at one line keep their order.
        ordered = sorted(enumerate(self.edits), key=lambda item: (item[1][0], item[0]), reverse=True)
        for _, (first, last, lines) in ordered:
            self.lines[first : last + 1] = lines
        return "\n".join(self.lines)

    def person(self, node: Any, migrated: dict) -> None:
        if not isinstance(node, yaml.MappingNode):
            raise _Unhandled
        if not any(key.value in _MOVED for key, _ in node.value):
            return
        entries = {entry.key: entry for entry in self.entries(node)}
        if "public_pensions" in entries:
            raise _Unhandled
        old = [entry for entry in entries.values() if entry.key in _MOVED]
        column = old[0].column
        if any(_column(self.lines[entry.first]) != column for entry in old):  # the first key, beside the dash
            raise _Unhandled
        pensions: list[str] = []
        fields: dict[str, list[str]] = {entry.key: [] for entry in old}
        pension_home = None
        before = len(self.elections), len(self.edits)
        for entry in old:
            for part, key, program in self.parts(entry):
                if program is not None:
                    pension_home = pension_home or entry.key
                    pensions += self.item_lines(part, column + 2, f"program: {program}")
                elif key == "oas":
                    fields[entry.key] += self.prior_residence(part, column)
                elif key in _PERSON_FIELDS:
                    fields[entry.key] += self.field_lines(part, column)
                else:
                    self.elsewhere(part, key, node, entries, migrated)
        moved = [*pensions, *self.elections[before[0] :], *(line for new in fields.values() for line in new)]
        moved += [line for _, _, new in self.edits[before[1] :] for line in new]
        for entry in old:
            lines: list[str] = []
            # A comment on a block that is gone stays where it was, and so does one in it that nothing took along.
            if entry.key in ("us", "canada"):
                lines += self.lines[entry.lead : entry.first]
                inside = [comment for line in range(entry.first, entry.last + 1) for comment in self.comment_on(line)]
                lines += [" " * column + comment for comment in inside if not any(comment in line for line in moved)]
            if entry.key == pension_home:
                lines += [" " * column + "public_pensions:", *pensions]
            self.edits.append((entry.lead, entry.last, lines + fields[entry.key]))

    def prior_residence(self, part: _Entry, column: int) -> list[str]:
        """The ``canada.oas`` block as the person's ``prior_residence``."""
        pad = " " * column
        years = part.node.value[0][1].value
        above = [line.strip() for line in self.lines[part.lead : part.first]]
        after = ""
        if not part.node.flow_style:
            inner, after = self.comments(self.entries(part.node)[0])
            above += inner
        item = f"{pad}  - {{country: {_block_country('canada')}, years: {years}}}{after}"
        return [*(pad + comment for comment in above), f"{pad}prior_residence:", item]

    def parts(self, entry: _Entry) -> "list[tuple[_Entry, str, str | None]]":
        """``(entry, key, pension program)`` of each field an old person entry holds (nulls left out)."""
        if entry.node.tag == "tag:yaml.org,2002:null":
            return []
        if entry.key == "social_security":
            return [(entry, entry.key, "social_security")]
        found: list[tuple[_Entry, str, str | None]] = []
        for part in self.entries(entry.node):
            if part.node.tag == "tag:yaml.org,2002:null":
                continue
            program = _CA_PENSIONS.get(part.key) if entry.key == "canada" else None
            found.append((part, part.key, "social_security" if part.key == "social_security" else program))
        return found

    def elsewhere(self, part: _Entry, key: str, node: Any, entries: dict[str, _Entry], migrated: dict) -> None:
        """Write a field that leaves the person's own fields: an election, an account's room or a job's agreement."""
        above, after = self.comments(part)
        value = yaml.safe_load(self.lines[part.first][part.column :]) if part.first == part.last else None
        if value is None:
            raise _Unhandled
        value = value[part.key]
        if key in _US_ELECTIONS or key == "pension_split":
            if value is False:
                return
            name = _US_ELECTIONS.get(key, key)
            share = f", share_pct: {value}" if key == "pension_split" else ""
            self.elections += [f"  {line}" for line in above]
            self.elections.append(f"  - {{election: {name}, person: {migrated['id']}{share}}}{after}")
        elif key in _CA_ROOMS:
            self.room(_CA_ROOMS[key], value, above, after, entries, migrated)
        elif key == "section_3121l_affiliates":
            jobs = entries["jobs"].node.value if "jobs" in entries else []
            for job, new in zip(jobs, migrated.get("jobs") or (), strict=True):
                if any(key.value == "covered_by_agreement" for key, _ in job.value):
                    raise _Unhandled
                if "covered_by_agreement" in new:
                    countries = ", ".join(new["covered_by_agreement"])
                    self.add_key(job, "covered_by_agreement", f"[{countries}]", above, after)
        else:
            raise _Unhandled

    def room(
        self, kind: str, value: Any, above: list[str], after: str, entries: dict[str, _Entry], migrated: dict
    ) -> None:
        accounts = entries.get("accounts")
        k = _account_of_kind(migrated, kind)
        if accounts is not None and k is not None and k < len(accounts.node.value):
            self.add_key(accounts.node.value[k], "opening_room", str(value), above, after)
            return
        if accounts is None or accounts.node.flow_style or not accounts.node.value:
            raise _Unhandled
        dash = " " * (accounts.node.value[0].start_mark.column - 2)
        item = f"{dash}- {{kind: {kind}, country: {_block_country('canada')}, opening_room: {value}}}{after}"
        self.edits.append((accounts.last + 1, accounts.last, [*(dash + c for c in above), item]))


def _flow(value: Any) -> str:
    """``value`` as YAML on one line."""
    text = yaml.safe_dump(value, default_flow_style=True, sort_keys=False, allow_unicode=True, width=float("inf"))
    return text.removesuffix("\n").removesuffix("\n...")


#: The width a value is written on one line within.
_WIDTH = 100


def _field(key: Any, value: Any, column: int) -> list[str]:
    """The lines of ``key: value`` at ``column``: on one line where it fits, and a block otherwise."""
    line = f"{' ' * column}{_flow(key)}: {_flow(value)}"
    if not value or not isinstance(value, (Mapping, list)) or len(line) <= _WIDTH:
        return [line]
    head = f"{' ' * column}{_flow(key)}:"
    if isinstance(value, Mapping):
        return [head, *(line for name, inner in value.items() for line in _field(name, inner, column + 2))]
    return [head, *(line for inner in value for line in _item(inner, column + 2))]


def _item(value: Any, column: int) -> list[str]:
    """The lines of a list item whose dash is at ``column``, written as :func:`_field` does."""
    line = f"{' ' * column}- {_flow(value)}"
    if not isinstance(value, Mapping) or not value or len(line) <= _WIDTH:
        return [line]
    lines = [line for name, inner in value.items() for line in _field(name, inner, column + 2)]
    return [f"{' ' * column}- {lines[0].lstrip(' ')}", *lines[1:]]


def _apply_to_text(text: str, step: Any) -> str:
    """Make one step of a move in the text of the file."""
    editor = _StepText(text)
    if isinstance(step, _Remove):
        return editor.remove(step)
    if isinstance(step, _Add):
        return editor.add(step)
    if isinstance(step, _Rename):
        return editor.rename(step)
    if isinstance(step, _Set):
        return editor.set(step)
    if isinstance(step, _Replace):
        return editor.replace(step)
    if isinstance(step, _Insert):
        return editor.insert(step)
    if isinstance(step, _Cut):
        return editor.cut(step)
    return editor.append(step)


class _StepText(_YamlText):
    """The second pass: the text of the file, for making one step of a move in it."""

    def node(self, path: _Path) -> Any:
        """The node at ``path``, or None."""
        found = self.root
        for part in path:
            if isinstance(found, yaml.SequenceNode):
                found = found.value[part]
            else:  # (a year is a key)
                found = next((value for key, value in found.value if key.value == str(part)), None)
            if found is None or found.tag == "tag:yaml.org,2002:null":
                return None
        return found

    def entry(self, path: _Path) -> _Entry:
        """The entry at ``path``, a field of a block mapping."""
        return next(entry for entry in self.entries(self.node(path[:-1])) if entry.key == path[-1])

    def spliced(self, first: int, last: int, lines: list[str]) -> str:
        """The text with lines ``first`` to ``last`` replaced."""
        return "\n".join([*self.lines[:first], *lines, *self.lines[last + 1 :]])

    def in_flow(self, path: _Path) -> bool:
        return bool(self.node(path[:-1]).flow_style)

    def source_comments(self, sources: tuple[_Path, ...]) -> "tuple[list[str], str]":
        """The comments of the fields a new one is made of: the lines above it, and the one after it (only one field's
        can stay there)."""
        above: list[str] = []
        after: list[str] = []
        for source in sources:
            if isinstance(source[-1], int):  # an item of a list: every comment in it, and those above it
                above += [] if self.in_flow(source) else self.item_comments(source)
            elif not self.in_flow(source):
                entry = self.entry(source)
                if entry.last > entry.first:  # every comment in it: its lines are not kept
                    above += [
                        comment for line in range(entry.lead, entry.last + 1) for comment in self.comment_on(line)
                    ]
                    continue
                over, beside = self.comments(entry)
                above += over
                after += [beside] if beside else []
        if len(sources) == 1 and after:
            return above, after[0]
        return above + [comment.strip() for comment in after], ""

    def item_comments(self, path: _Path) -> list[str]:
        """The comments of the item at ``path`` of a block list: the lines above it, and those in it."""
        items = self.node(path[:-1]).value
        first, last = items[path[-1]].start_mark.line, self.end_line(items[path[-1]])
        while _is_comment(self.lines[first - 1]):
            first -= 1
        return [comment for line in range(first, last + 1) for comment in self.comment_on(line)]

    # -- steps --

    def remove(self, step: _Remove) -> str:
        node = self.node(step.path)
        if node.flow_style:
            pairs = node.value
            k = next(k for k, (key, _) in enumerate(pairs) if key.value == step.key)
            if k + 1 < len(pairs):
                start, end = pairs[k][0].start_mark.index, pairs[k + 1][0].start_mark.index
            else:
                start = pairs[k - 1][1].end_mark.index if k else pairs[k][0].start_mark.index
                end = pairs[k][1].end_mark.index
            if "#" in self.text[start:end]:
                raise _Unhandled
            return self.text[:start] + self.text[end:]
        entries = self.entries(node)
        if len(entries) == 1:
            raise _Unhandled  # the mapping would be left empty
        k = next(k for k, entry in enumerate(entries) if entry.key == step.key)
        entry = entries[k]
        found = [comment for line in range(entry.lead, entry.last + 1) for comment in self.comment_on(line)]
        if not step.dropped:  # what moved with the value is somewhere else by now
            outside = (*range(entry.lead), *range(entry.last + 1, len(self.lines)))
            found = _missing(found, [comment for line in outside for comment in self.comment_on(line)])
        kept = [" " * entry.column + comment for comment in found]
        if _column(self.lines[entry.first]) != entry.column:  # the first field, beside its item's dash
            following = entries[k + 1]
            lines = self.lines[entry.last + 1 : following.first + 1]
            dash = self.lines[entry.first][: entry.column]
            lines[-1] = dash + lines[-1][entry.column :]
            before = [" " * _column(dash) + line.strip() for line in (*kept, *lines[:-1]) if line.strip()]
            return self.spliced(entry.first, following.first, [*before, lines[-1]])
        return self.spliced(entry.lead, entry.last, kept)

    def add(self, step: _Add) -> str:
        above, after = self.source_comments(step.sources)
        node = self.node(step.path)
        if isinstance(step.value, (Mapping, list)) and not node.flow_style:
            last = self.entries(node)[-1]
            lines = _field(step.key, step.value, last.column)
            if len(lines) > 1:
                comments = [*above, *([after.strip()] if after else [])]
                return self.spliced(last.last + 1, last.last, [*(" " * last.column + c for c in comments), *lines])
        if node.flow_style:
            text = self.add_field(node, step.key, _flow(step.value), [], "")
            return self.commented(text, step.path, [*above, *([after.strip()] if after else [])])
        return self.add_field(node, step.key, _flow(step.value), above, after)

    def commented(self, text: str, path: _Path, comments: list[str]) -> str:
        """``text``, this file with the field at ``path`` edited, with ``comments`` above that field."""
        if not comments:
            return text
        if not path or isinstance(path[-1], int) or self.in_flow(path):
            raise _Unhandled
        entry = self.entry(path)
        if _column(self.lines[entry.first]) != entry.column:
            raise _Unhandled
        lines = text.split("\n")
        above = [" " * entry.column + comment for comment in comments]
        return "\n".join([*lines[: entry.first], *above, *lines[entry.first :]])

    def rename(self, step: _Rename) -> str:
        key = next(key for key, _ in self.node(step.path).value if key.value == step.key)
        return self.text[: key.start_mark.index] + step.new + self.text[key.end_mark.index :]

    def set(self, step: _Set) -> str:
        value = next(value for key, value in self.node(step.path).value if key.value == step.key)
        return self.text[: value.start_mark.index] + _flow(step.value) + self.text[value.end_mark.index :]

    def replace(self, step: _Replace) -> str:
        node = self.node(step.path)
        key, value = next((key, value) for key, value in node.value if key.value == step.key)
        # An old field of the new name goes first, from the bottom up, so the lines above it stay.
        same = next((source for source in step.sources if source[-1] == step.new), None)
        if node.flow_style:
            if step.sources and "#" in self.text[node.start_mark.index : node.end_mark.index]:
                raise _Unhandled
            text = (
                f"{self.text[: key.start_mark.index]}{step.new}: {_flow(step.value)}{self.text[value.end_mark.index :]}"
            )
            return (
                text
                if same is None
                else _StepText(self.remove(_Remove(step.path, step.new))).replace(
                    _Replace(step.path, step.key, step.new, step.value)
                )
            )
        entry = self.entry((*step.path, step.key))
        above, after = self.source_comments(step.sources)
        above += [after.strip()] if after else []
        beside = ""
        if entry.first == entry.last:
            beside = self.comments(entry)[1]
        else:  # a block: every comment in it, as its lines are not kept
            above = [c for line in range(entry.first, entry.last + 1) for c in self.comment_on(line)] + above
        lines = _field(step.new, step.value, entry.column)
        if len(lines) == 1:
            lines[0] += beside
        elif beside:
            above.append(beside.strip())
        head = self.lines[entry.first][: entry.column]
        pad = " " * _column(head) if head.strip() else head  # the first field, beside its item's dash
        lines[0] = head + lines[0][entry.column :]
        lines = [*(pad + comment for comment in above), *lines]
        if same is None:
            return self.spliced(entry.first, entry.last, lines)
        gone = self.entry(same)
        if _column(self.lines[gone.first]) != gone.column:
            raise _Unhandled
        kept = list(self.lines)
        for first, last, new in sorted([(entry.first, entry.last, lines), (gone.lead, gone.last, [])], reverse=True):
            kept[first : last + 1] = new
        return "\n".join(kept)

    def insert(self, step: _Insert) -> str:
        items = self.node((*step.path, step.key))
        if items.flow_style:
            raise _Unhandled
        if step.after < 0:
            last = self.entry((*step.path, step.key)).first
        else:
            node = items.value[step.after]
            last = self.end_line(node) if node.flow_style else self.entries(node)[-1].last
        above, after = self.source_comments(step.sources)
        pad = " " * (items.value[0].start_mark.column - 2)
        comments = [*above, *([after.strip()] if after else [])]
        return self.spliced(last + 1, last, [*(pad + c for c in comments), *_item(step.item, len(pad))])

    def cut(self, step: _Cut) -> str:
        items = self.node((*step.path, step.key))
        if items.flow_style:
            raise _Unhandled
        node = items.value[step.index]
        first = node.start_mark.line
        if first and _is_comment(self.lines[first - 1]):
            raise _Unhandled  # above the item's dash: whose it is cannot be told
        last = self.end_line(node) if node.flow_style else self.entries(node)[-1].last
        return self.spliced(first, last, [])

    def add_field(self, node: Any, key: str, value: str, above: list[str], after: str) -> str:
        """The text with ``key: value`` added at the end of the mapping ``node``."""
        if node.flow_style:
            end = node.end_mark.index - 1
            if self.text[end] != "}" or above or after:
                raise _Unhandled
            head = self.text[:end].rstrip()
            return f"{head}{', ' if node.value else ''}{key}: {value}{self.text[end:]}"
        last = self.entries(node)[-1]
        pad = " " * last.column
        lines = [*(pad + comment for comment in above), f"{pad}{key}: {value}{after}"]
        return self.spliced(last.last + 1, last.last, lines)

    def append(self, step: _Append) -> str:
        holder = self.node(step.path)
        sources = () if step.source is None else (step.source,)
        if holder is None:  # relationships, of a household without a marriage
            ((key,), item) = step.path, _Append((), step.path[0], {}, step.source)
            if key in {entry.key for entry in self.entries(self.root)}:
                raise _Unhandled
            above, after = self.source_comments(sources)
            return self.insert_top([*above, f"{item.key}:", f"  {step.key}:", f"    - {_flow(step.item)}{after}"])
        old = self.node((*step.path, step.key))
        if old is not None and old.flow_style and old.value:
            above, after = self.source_comments(sources)
            comments = above + ([after.strip()] if after else [])
            end = old.end_mark.index - 1
            text = f"{self.text[:end].rstrip()}, {_flow(step.item)}{self.text[end:]}"
            return self.commented(text, (*step.path, step.key), comments)
        if holder.flow_style:
            if old is not None:
                raise _Unhandled
            above, after = self.source_comments(sources)
            text = self.add_field(holder, step.key, _flow([step.item]), [], "")
            return self.commented(text, step.path, [*above, *([after.strip()] if after else [])])
        entries = {entry.key: entry for entry in self.entries(holder)}
        if old is not None and not old.flow_style:
            column = old.value[0].start_mark.column - 2
            last = entries[step.key].last
            return self.spliced(last + 1, last, self.new_item(step, column))
        column = 0 if holder is self.root else next(iter(entries.values())).column
        block = [f"{' ' * column}{step.key}:", *self.new_item(step, column + 2)]
        if step.key in entries:  # an empty list: write the block in its place
            entry = entries[step.key]
            above = self.lines[entry.lead : entry.first]
            if entry.first == entry.last:
                block[0] += self.comments(entry)[1]
            return self.spliced(entry.lead, entry.last, [*above, *block])
        if holder is self.root:
            return self.insert_top(block)
        last = max(entry.last for entry in entries.values())
        return self.spliced(last + 1, last, block)

    def new_item(self, step: _Append, column: int) -> list[str]:
        """The lines of the new item, its dash at ``column``: the source's own lines when it is a mapping."""
        pad = " " * column
        if step.source is None or self.in_flow(step.source):
            return [f"{pad}- {_flow(step.item)}"]
        if step.head is not None:
            return self.item_lines(self.entry(step.source), column, ": ".join(step.head))
        above, after = self.source_comments((step.source,))
        return [*(pad + comment for comment in above), f"{pad}- {_flow(step.item)}{after}"]

    def insert_top(self, lines: list[str]) -> str:
        """The text with ``lines`` put before the events, or at the end."""
        entries = self.entries(self.root)
        events = next((entry for entry in entries if entry.key == "events"), None)
        at = events.lead if events is not None else max(entry.last for entry in entries) + 1
        return self.spliced(at, at - 1, lines)
