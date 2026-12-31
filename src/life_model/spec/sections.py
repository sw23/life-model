# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The JSON Schema of the household spec in parts, for a reader that cannot take all of it at once.

:func:`schema_index` lists the sections with a line for each, in groups: the ``household``'s fields, the fields of
``people`` that hold more than a plain value, the kinds of each list that has several (``accounts.roth_ira``,
``events.retire``, ...) and the other ``parts`` by the name of their model (``Person``, ``Mortgage``).
:func:`schema_section` returns one. Everything is read from :func:`~life_model.spec.schema.json_schema`, so a country's
fields and kinds are in it.
"""

import difflib
import re
from collections.abc import Iterator
from typing import Any

from .schema import json_schema

__all__ = ["UnknownSectionError", "schema_index", "schema_section"]

_REF = "#/$defs/"
_LINE_LENGTH = 110
#: The groups of the index whose sections are named without the group.
_HOUSEHOLD, _PEOPLE, _PARTS = "household", "people", "parts"
#: The model of an item of ``people``.
_PERSON = "Person"
#: The end of a sentence: not that of an abbreviation (``e.g.``, a country's initials).
_SENTENCE = re.compile(r"(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\b[A-Z]\.[A-Z])\.\s+(?=[A-Z`(])")


#: What marks code and cross-references in a docstring.
_MARKUP = re.compile(r"`|:\w+:(?=`)")


class UnknownSectionError(ValueError):
    """A name that is no section of the schema, or of more than one."""


def _line(schema: dict[str, Any], name: str) -> str:
    """The first sentence of a description, cut to a line."""
    text = " ".join(_MARKUP.sub("", schema.get("description") or schema.get("title") or name).split())
    sentence = _SENTENCE.split(text, maxsplit=1)[0]
    if sentence != text:
        sentence += "."
    return sentence if len(sentence) <= _LINE_LENGTH else sentence[: _LINE_LENGTH - 3].rstrip(" ,;:(") + "..."


def _walk(value: Any) -> Iterator[dict[str, Any]]:
    """Every object in ``value``, outermost first."""
    if isinstance(value, dict):
        yield value
        for inner in value.values():
            yield from _walk(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _walk(inner)


def _models(schema: Any) -> list[str]:
    """The names of the models ``schema`` refers to, each once, in order."""
    refs = (part["$ref"] for part in _walk(schema) if isinstance(part.get("$ref"), str))
    return list(dict.fromkeys(ref.removeprefix(_REF) for ref in refs))


def _kinds(schema: Any) -> dict[str, str]:
    """``{kind: model}`` of a field that holds one of several kinds of item (``kind``, ``action``, ...); empty for another
    field."""
    for part in _walk(schema):
        if "discriminator" in part:
            return {kind: ref.removeprefix(_REF) for kind, ref in part["discriminator"]["mapping"].items()}
    return {}


class _Sections:
    """The sections of the current schema."""

    def __init__(self) -> None:
        self.whole = json_schema()
        self.definitions: dict[str, Any] = self.whole["$defs"]
        household = {name: field for name, field in self.whole["properties"].items() if _is_section(field)}
        people = {name: field for name, field in self.definitions[_PERSON]["properties"].items() if _models(field)}
        #: The fields that are sections: the household's and a person's.
        self.fields: dict[str, dict[str, Any]] = {**people, **household}
        #: ``{field: {kind: model}}`` of the fields of several kinds: the groups of the index named by a field.
        self.groups = {name: kinds for name, field in self.fields.items() if (kinds := _kinds(field))}
        in_groups = {model for kinds in self.groups.values() for model in kinds.values()}
        parts = [model for model in self.definitions if model not in in_groups]
        self.index = {
            _HOUSEHOLD: {name: _line(field, name) for name, field in household.items()},
            _PEOPLE: {name: _line(field, name) for name, field in people.items()},
            **{
                name: {kind: self._model_line(model) for kind, model in kinds.items()}
                for name, kinds in self.groups.items()
            },
            _PARTS: {model: self._model_line(model) for model in parts},
        }

    def _model_line(self, model: str) -> str:
        return _line(self.definitions[model], model)

    def find(self, name: str) -> str:
        """The section ``name`` means: a field, ``field.kind``, a kind that is in one list only, or a model; list
        selectors and a leading ``household.``, ``people.`` or ``parts.`` (the groups of the index whose sections are
        named without them) are passed over."""
        wanted = re.sub(r"\[[^\]]*\]", "", name.strip())
        for group in (_HOUSEHOLD, _PEOPLE, _PARTS):
            wanted = wanted.removeprefix(f"{group}.")
        if wanted in self.fields or wanted in self.definitions:
            return wanted
        group, _, kind = wanted.partition(".")
        if kind and kind in self.groups.get(group, {}):
            return wanted
        # A bare kind, or a model in other letters: each meaning once, by the model it names.
        meanings = {kinds[wanted]: f"{field}.{wanted}" for field, kinds in self.groups.items() if wanted in kinds}
        for model in self.definitions:
            if model.lower() == wanted.lower():
                meanings.setdefault(model, model)
        if len(meanings) == 1:
            return next(iter(meanings.values()))
        if meanings:
            raise UnknownSectionError(f"{name!r} names several sections: {', '.join(meanings.values())}")
        known = [
            *self.fields,
            *self.definitions,
            *(f"{f}.{kind}" for f, kinds in self.groups.items() for kind in kinds),
        ]
        close = difflib.get_close_matches(wanted, known, n=3)
        hint = f"did you mean {' or '.join(close)}?" if close else "the index lists the sections"
        raise UnknownSectionError(f"the schema has no section {name!r}: {hint}")

    def section(self, name: str) -> dict[str, Any]:
        name = self.find(name)
        if name in self.fields:
            field = self.fields[name]
            if name in self.groups:
                kinds = {f"{name}.{kind}": line for kind, line in self.index[name].items()}
                return {"section": name, "schema": field, "refers_to": kinds}
            held = {model: self.definitions[model] for model in _models(field)}
            schema = {**field, "$defs": held} if held else field
        else:
            group, _, kind = name.partition(".")
            held = {}
            schema = self.definitions[self.groups[group][kind] if kind else name]
        return {"section": name, "schema": schema, "refers_to": self._refers_to(schema, held)}

    def _refers_to(self, schema: dict[str, Any], held: dict[str, Any]) -> dict[str, str]:
        """The sections with what ``schema`` refers to and does not hold: the list for one of its kinds, else the model."""
        found: dict[str, str] = {}
        for part in _walk(schema):
            for group, kinds in self.groups.items():
                if "discriminator" in part and _kinds(part) == kinds:
                    found[group] = f"One of {', '.join(kinds)}."
        in_lists = {model for group in found for model in self.groups[group].values()}
        for model in _models(schema):
            if model not in held and model not in in_lists:
                found[model] = self._model_line(model)
        return found


def _is_section(field: dict[str, Any]) -> bool:
    """Whether a field of the household is a section: all but the version, which has one value."""
    return "const" not in field


def schema_index() -> dict[str, dict[str, str]]:
    """The sections of the spec's schema, ``{group: {section: what it is, in a line}}``. A section of the groups
    ``household``, ``people`` and ``parts`` is named as it is, one of another group ``group.section``
    (``accounts.roth_ira``)."""
    return _Sections().index


def schema_section(name: str) -> dict[str, Any]:
    """One section of the spec's schema: ``{"section": its name, "schema": ..., "refers_to": {section: line}}``.

    ``schema`` is the JSON Schema of a field (with the models it holds in ``$defs``) or of a model, with every field's
    description and unit (``x-unit``). A ``$ref`` to a model that is not in it is one of the sections in ``refers_to``.

    Raises:
        UnknownSectionError: No section has the name, or several do.
    """
    return _Sections().section(name)
