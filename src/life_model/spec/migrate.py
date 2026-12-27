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
``canada.pension_split``                                  ``tax_elections[]``, ``pension_split`` with its ``share``
``us.section_3121l_affiliates``                           ``jobs[].covered_by_agreement: [US]`` of the jobs there
``widowed_year``, ``us.widowed_year``                     ``relationships.widowed[]``
``estimated_payments``, ``us.estimated_payments``         the household's ``estimated_payments[]``
``self_employment``, ``us.self_employment``               ``jobs[]``, ``kind: self_employed``
``us.healthcare``, ``us.roth_conversion``                 the same field of the person
``jobs[].stock_plan.espp_*``                              ``jobs[].espp``
``housing[].pmi``, ``housing[].pmi_monthly``              the same field of the home's ``mortgage``
``housing[].mortgage.start_year``                         ``origination``, where it had an effect
``accounts[].company_match_pct``                          ``match_tiers``
``accounts[].match_on_bonus``                             ``bonus_is_plan_pay``
``insurance[]`` fields of another kind of policy          dropped (they set nothing)
========================================================  =====================================================

The marriages' ``filing_status: separate`` is a ``tax_elections[]`` item, ``married_filing_separately``; ``joint`` is what
a marriage files without one.

The first pass (:func:`_migrate_person`, :class:`_TextMigration`) takes the country blocks apart. The second plans the
other moves from the data (:func:`_plan`) as steps that the data and the text each apply (:func:`_apply`,
:func:`_apply_to_text`).
"""

import copy
import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import yaml

__all__ = ["Change", "MigratedText", "MigrationError", "migrate_data", "migrate_text", "outdated"]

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
class MigratedText:
    """A migrated spec file."""

    text: str
    #: What moved, in file order (empty: the file already was in the current format).
    changes: list[Change]
    #: Whether the file was edited in place. False: it was written out again, and its comments are lost.
    comments_kept: bool = True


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
                return f"people[{i}].{name} {moved} (see {_GUIDE})"
    for move in _plan(data):
        return f"{move.old} is not a field of format {CURRENT}: {move.new} (see {_GUIDE})"
    return None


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
                moves.elections.append((path, {"election": "pension_split", "person": pid, "share": inner}))
            else:
                raise MigrationError(f"{where}.{name}.{key} is not a field of format 1")
    programs = [program for _, program, _ in moves.pensions]
    for program in programs:
        if programs.count(program) > 1:
            raise MigrationError(f"{where} gives {program} twice, as {program} and as us.{program}: keep one")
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
    """``mapping`` without the ``old`` keys, each of ``inserted``'s fields put where its key was."""
    out: dict = {}
    for key, value in mapping.items():
        out.update(inserted.get(key, {}))
        if key not in old:
            out[key] = value
    return out


def migrate_data(data: Any) -> "tuple[dict, list[Change]]":
    """Raw spec ``data`` in the current format, and what moved (``data`` is not changed). Raises
    :class:`MigrationError` for a spec it cannot migrate."""
    if not isinstance(data, Mapping):
        raise MigrationError("not a household spec (the file is not a mapping)")
    spec = copy.deepcopy(dict(data))
    version = spec.get("spec_version", 1)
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
    for move in _plan(spec):
        for step in move.steps:
            _apply(spec, step)
        came_from = next((k for k, change in enumerate(changes) if change.new == move.old), None)
        if came_from is None:
            changes.append(Change(move.old, move.new))
        else:  # the first pass brought it here
            changes[came_from] = Change(changes[came_from].old, move.new)
    return spec, changes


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
            out["jobs"][k]["covered_by_agreement"] = [_block_country("us")]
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
    """Delete ``key`` from the mapping at ``path``. ``dropped``: its comments stay where they were (they moved with
    the value otherwise)."""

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
class _Append:
    """Add ``item`` to the list ``key`` of the mapping at ``path``, making the list (and the mapping) if needed.
    ``source``: the field it is made of, a mapping when ``head`` is the ``(key, value)`` put before its fields."""

    path: _Path
    key: str
    item: dict
    source: _Path
    head: tuple[str, str] | None = None


@dataclass(frozen=True)
class _Move:
    """One change of the second pass, and the steps that make it."""

    old: str
    new: str
    steps: tuple[Any, ...]


#: The fields only one kind of policy (two for the elimination period) has.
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


def _plan(data: Mapping) -> "Iterator[_Move]":
    """The moves that take ``data``, whose people have no country blocks, to the current format."""
    yield from _plan_people(data)
    yield from _plan_jobs(data)
    yield from _plan_accounts(data)
    yield from _plan_homes(data)
    for path, policy in _placed(data, "insurance", {}):
        for key, kinds in _POLICY_FIELDS.items():
            if key in policy and policy.get("kind") not in kinds:
                yield _drop(path, key, f"it sets nothing on {policy.get('kind')} insurance")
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


def _plan_jobs(data: Mapping) -> "Iterator[_Move]":
    for path, job in _placed(data, "jobs", {"change_job": ("new_job",)}):
        plan = job.get("stock_plan")
        if not isinstance(plan, Mapping):
            continue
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
        for key in ("pmi", "pmi_monthly"):
            if key not in home:
                continue
            if not isinstance(mortgage, Mapping):
                yield _drop(path, key, "the home has no mortgage")
            elif key in mortgage:
                raise MigrationError(f"{_text(path)} gives {key} on the home and on its mortgage: keep one")
            else:
                steps = (_Add(loan, key, home[key], ((*path, key),)), _Remove(path, key))
                yield _Move(_text((*path, key)), _text((*loan, key)), steps)
        if not isinstance(mortgage, Mapping) or "start_year" not in mortgage:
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
        data = json.loads(text) if fmt == "json" else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise MigrationError(f"not readable as {fmt.upper()}: {error}") from None
    migrated, changes = migrate_data(data)
    if not changes:
        return MigratedText(text, [])
    if fmt == "json":
        return MigratedText(json.dumps(migrated, indent=2) + "\n", changes)
    try:
        edited = _TextMigration(text, migrated).run()
        for move in _plan(yaml.safe_load(edited)):
            for step in move.steps:
                edited = _apply_to_text(edited, step)
        if yaml.safe_load(edited) == migrated:
            return MigratedText(edited, changes)
    except (_Unhandled, yaml.YAMLError):
        pass
    plain = yaml.safe_dump(migrated, sort_keys=False, allow_unicode=True, default_flow_style=False, width=100)
    return MigratedText(plain, changes, comments_kept="#" not in text)


def _column(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_comment(line: str) -> bool:
    return line.lstrip(" ").startswith("#")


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
        for entry in old:
            lines: list[str] = []
            # A comment above a block that is gone stays where it was.
            if entry.key in ("us", "canada"):
                lines += self.lines[entry.lead : entry.first]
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
            share = f", share: {value}" if key == "pension_split" else ""
            self.elections += [f"  {line}" for line in above]
            self.elections.append(f"  - {{election: {name}, person: {migrated['id']}{share}}}{after}")
        elif key in _CA_ROOMS:
            self.room(_CA_ROOMS[key], value, above, after, entries, migrated)
        elif key == "section_3121l_affiliates":
            jobs = entries["jobs"].node.value if "jobs" in entries else []
            for job, new in zip(jobs, migrated.get("jobs") or (), strict=True):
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


def _apply_to_text(text: str, step: Any) -> str:
    """Make one step of a move in the text of the file."""
    if isinstance(step, _Remove):
        return _StepText(text).remove(step)
    if isinstance(step, _Add):
        return _StepText(text).add(step)
    return _StepText(text).append(step)


class _StepText(_YamlText):
    """The second pass: the text of the file, for making one step of a move in it."""

    def node(self, path: _Path) -> Any:
        """The node at ``path``, or None."""
        found = self.root
        for part in path:
            if isinstance(part, int):
                found = found.value[part]
            else:
                found = next((value for key, value in found.value if key.value == part), None)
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
            if not self.in_flow(source):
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

    def comment_on(self, line: int) -> list[str]:
        """The comment on ``line``, if any (a ``#`` in a quoted value is not one)."""
        tokens = (t for t in yaml.scan(self.text) if isinstance(t, yaml.ScalarToken))
        inside = [t for t in tokens if t.start_mark.line <= line <= t.end_mark.line]
        for found in re.finditer(r"(?:^|(?<=\s))#", self.lines[line]):
            at = (line, found.start())
            if not any(
                (t.start_mark.line, t.start_mark.column) <= at < (t.end_mark.line, t.end_mark.column) for t in inside
            ):
                return [self.lines[line][found.start() :].rstrip()]
        return []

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
        kept: list[str] = []
        if step.dropped:
            above, after = self.comments(entry)
            kept = [" " * entry.column + comment for comment in (*above, *([after.strip()] if after else ()))]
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
        return self.add_field(self.node(step.path), step.key, _flow(step.value), above, after)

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
        if holder is None:  # relationships, of a household without a marriage
            ((key,), item) = step.path, _Append((), step.path[0], {}, step.source)
            if key in {entry.key for entry in self.entries(self.root)}:
                raise _Unhandled
            above, after = self.source_comments((step.source,))
            return self.insert_top([*above, f"{item.key}:", f"  {step.key}:", f"    - {_flow(step.item)}{after}"])
        old = self.node((*step.path, step.key))
        if old is not None and old.flow_style and old.value:
            above, after = self.source_comments((step.source,))
            comments = above + ([after.strip()] if after else [])
            end = old.end_mark.index - 1
            text = f"{self.text[:end].rstrip()}, {_flow(step.item)}{self.text[end:]}"
            if not comments:
                return text
            if holder.flow_style:
                raise _Unhandled
            entry = self.entry((*step.path, step.key))  # the comments go above the list
            if _column(self.lines[entry.first]) != entry.column:
                raise _Unhandled
            lines = text.split("\n")
            return "\n".join(
                [*lines[: entry.first], *(" " * entry.column + c for c in comments), *lines[entry.first :]]
            )
        if holder.flow_style:
            if old is not None:
                raise _Unhandled
            return self.add_field(holder, step.key, _flow([step.item]), *self.source_comments((step.source,)))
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
            return self.spliced(entry.lead, entry.last, [*above, *block])
        if holder is self.root:
            return self.insert_top(block)
        last = max(entry.last for entry in entries.values())
        return self.spliced(last + 1, last, block)

    def new_item(self, step: _Append, column: int) -> list[str]:
        """The lines of the new item, its dash at ``column``: the source's own lines when it is a mapping."""
        pad = " " * column
        if self.in_flow(step.source):
            return [f"{pad}- {_flow(step.item)}"]
        entry = self.entry(step.source)
        if step.head is not None:
            return self.item_lines(entry, column, ": ".join(step.head))
        above, after = self.comments(entry)
        return [*(pad + comment for comment in above), f"{pad}- {_flow(step.item)}{after}"]

    def insert_top(self, lines: list[str]) -> str:
        """The text with ``lines`` put before the events, or at the end."""
        entries = self.entries(self.root)
        events = next((entry for entry in entries if entry.key == "events"), None)
        at = events.lead if events is not None else max(entry.last for entry in entries) + 1
        return self.spliced(at, at - 1, lines)
