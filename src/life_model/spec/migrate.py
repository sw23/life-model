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
``canada.oas``                                            ``public_pensions[]``, ``program: ca_oas``
``canada.rrsp_room``, ``canada.tfsa_room``                ``accounts[].opening_room`` of the rrsp or tfsa account
``us.feie``                                               ``tax_elections[]``, ``foreign_earned_income_exclusion``
``us.us_joint_election``                                  ``tax_elections[]``, ``nonresident_spouse_as_resident``
``canada.pension_split``                                  ``tax_elections[]``, ``pension_split`` with its ``share``
``us.section_3121l_affiliates``                           ``jobs[].covered_by_agreement: [US]`` of the jobs there
``us.widowed_year`` and the other U.S. person fields      the same field of the person
========================================================  =====================================================
"""

import copy
import json
import re
from collections.abc import Mapping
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
_CA_PENSIONS = {"cpp": "ca_cpp", "oas": "ca_oas"}
#: The ``people[].canada`` rooms, by the account kind whose ``opening_room`` holds them.
_CA_ROOMS = {"rrsp_room": "rrsp", "tfsa_room": "tfsa"}
#: The person fields format 2 no longer has, with where they went.
_MOVED = {
    "social_security": "is now an entry of public_pensions (program: social_security)",
    "us": "is gone: its fields are the person's own, its elections are in tax_elections",
    "canada": "is gone: cpp and oas are entries of public_pensions, pension_split is in tax_elections and the rooms "
    "are the accounts' opening_room",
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


class _TextMigration:
    """Edits the text of a format 1 YAML file into ``migrated``'s, line by line. The caller checks the result, so
    a layout this gets wrong costs the comments, never the data."""

    def __init__(self, text: str, migrated: dict):
        self.lines = text.split("\n")
        self.migrated = migrated
        if any(isinstance(token, (yaml.AnchorToken, yaml.AliasToken)) for token in yaml.scan(text)):
            raise _Unhandled  # an alias's text is where its anchor is
        self.root = yaml.compose(text, Loader=yaml.SafeLoader)
        #: Replacement lines by ``(first, last)`` line (``last`` = ``first - 1``: an insertion before ``first``).
        self.edits: list[tuple[int, int, list[str]]] = []
        #: The text of the new ``tax_elections`` items.
        self.elections: list[str] = []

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

    # -- writing --

    def field_lines(self, entry: _Entry, column: int) -> list[str]:
        """The entry's lines, comments included, moved to ``column``."""
        by = column - entry.column
        return [_shift(line, by) for line in self.lines[entry.lead : entry.last + 1]]

    def item_lines(self, entry: _Entry, column: int, program: str) -> list[str]:
        """The entry as a ``- program: ...`` list item whose dash is at ``column``."""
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
            return [*lead, f"{pad}- {{program: {program}{comma}{inner}", *(_shift(line, 2) for line in body)]
        if rest and not rest.startswith("#"):
            raise _Unhandled
        by = column + 2 - node.value[0][0].start_mark.column
        body = [_shift(line, by) for line in self.lines[entry.first + 1 : entry.last + 1]]
        return [*lead, f"{pad}- program: {program}" + (f"  {rest}" if rest else ""), *body]

    def comments(self, entry: _Entry) -> "tuple[list[str], str]":
        """A one-line entry's comments: the lines above it, and the one after its value."""
        above = [line.strip() for line in self.lines[entry.lead : entry.first]]
        found = re.search(r"\s(#.*)$", self.lines[entry.last][entry.node.end_mark.column :])
        return above, f"  {found.group(1)}" if found and entry.last == entry.node.end_mark.line else ""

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
        if "tax_elections" in top:
            raise _Unhandled
        people = top["people"].node
        if people.flow_style:
            raise _Unhandled
        for node, migrated in zip(people.value, self.migrated["people"], strict=True):
            self.person(node, migrated)
        if self.elections:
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
                    pensions += self.item_lines(part, column + 2, program)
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
