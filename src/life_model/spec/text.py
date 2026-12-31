# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Read the text of a YAML or JSON file as plain data, refusing a mapping that gives one key twice (the parsers keep the last
value and drop the others without a word) and data nested past :data:`MAX_NESTING`, which the code that reads it could not
follow to the end."""

import json
import re
from collections.abc import Iterator, Mapping
from typing import Any

import yaml

__all__ = ["MAX_NESTING", "DuplicateKeyError", "NestedTooDeepError", "check_nesting", "read_text"]

#: The most lists and mappings inside one another. A household, a change or a file of records has about ten.
MAX_NESTING = 100


class DuplicateKeyError(ValueError):
    """A mapping gives one key twice: ``path`` is where (``people[0].accounts``), ``first`` and ``second`` the lines."""

    def __init__(self, path: str, key: str, first: int, second: int):
        self.path, self.key, self.first, self.second = path, key, first, second
        super().__init__(
            f"{key!r} is given twice in one place, on line {first} and on line {second}, and only the last would count"
        )


class NestedTooDeepError(ValueError):
    """Data has more than :data:`MAX_NESTING` lists and mappings inside one another, or one that holds itself."""

    def __init__(self) -> None:
        super().__init__(f"nested too deep: more than {MAX_NESTING} lists and mappings inside one another")


def check_nesting(data: Any) -> None:
    """Raise :class:`NestedTooDeepError` for plain ``data`` nested past :data:`MAX_NESTING`."""
    level = [data]
    for _ in range(MAX_NESTING):
        # The lists and mappings one level down, each once however many hold it.
        level = list({id(held): held for one in level for held in _held(one)}.values())
        if not level:
            return
    raise NestedTooDeepError


def _held(one: Any) -> "Iterator[Any]":
    """The lists and mappings directly in ``one``."""
    values = one.values() if isinstance(one, Mapping) else one if isinstance(one, (list, tuple)) else ()
    return (value for value in values if isinstance(value, (Mapping, list, tuple)))


def read_text(text: str, fmt: str) -> Any:
    """The data of ``text`` (``fmt``: ``"yaml"`` or ``"json"``). Raises :class:`DuplicateKeyError`,
    :class:`NestedTooDeepError`, or the parser's own error for text that is not of the format."""
    try:
        data = _parse(text, fmt)
    except RecursionError:  # the parsers follow the nesting by calling themselves
        raise NestedTooDeepError from None
    check_nesting(data)
    return data


def _parse(text: str, fmt: str) -> Any:
    if fmt == "json":
        data = json.loads(text)
        _check(_json_keys(text))
        return data
    loader = yaml.SafeLoader(text)
    try:
        node = loader.get_single_node()
        if node is None:
            return None
        _check(_yaml_keys(node, "", set(), loader))
        return loader.construct_document(node)
    finally:
        loader.dispose()


#: A key: the mapping it is in, what makes it equal to another key there, its path, its text and its line.
_Key = tuple[int, Any, str, str, int]


def _check(keys: "Iterator[_Key]") -> None:
    seen: dict[tuple[int, Any], int] = {}
    for mapping, identity, path, key, line in keys:
        if (mapping, identity) in seen:
            raise DuplicateKeyError(path, key, seen[mapping, identity], line)
        seen[mapping, identity] = line


def _field(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _yaml_keys(node: yaml.Node, path: str, visited: set[int], loader: yaml.SafeLoader) -> "Iterator[_Key]":
    """The keys of the mappings in ``node`` (an anchored one is read once), each by the value the ``loader`` reads it as:
    ``1`` and ``1.0`` are one key. A key that a merge (``<<``) brings in may be given beside it, which replaces it; the
    merge key itself is a key like the others, of which the parser reads the last."""
    if id(node) in visited:
        return
    visited.add(id(node))
    if isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            yield from _yaml_keys(item, f"{path}[{index}]", visited, loader)
    elif isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            name = key.value if isinstance(key, yaml.ScalarNode) else "?"
            if isinstance(key, yaml.ScalarNode):
                merge = key.tag == "tag:yaml.org,2002:merge"
                identity = (merge, name if merge else loader.construct_object(key))
                yield id(node), identity, _field(path, name), name, key.start_mark.line + 1
            yield from _yaml_keys(value, _field(path, name), visited, loader)


#: The strings and the marks of JSON text; numbers, words and spaces are passed over.
_JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"(\s*:)?|[{}\[\],]')


def _json_keys(text: str) -> "Iterator[_Key]":
    """The keys of the mappings in ``text``, which is valid JSON."""
    #: The open mappings and lists: a number of its own, its path, and the key or the index being read.
    open_: list[list[Any]] = []
    line, at, count = 1, 0, 0
    for found in _JSON_TOKEN.finditer(text):
        token = found.group()
        if token in "{[":
            path = "" if not open_ else _inside(*open_[-1][1:])
            count += 1
            open_.append([count, path, None if token == "{" else 0])
        elif token in "}]":
            open_.pop()
        elif token == ",":
            if isinstance(open_[-1][2], int):
                open_[-1][2] += 1
        elif found.group(1):
            key = json.loads(token[: -len(found.group(1))])
            line += text.count("\n", at, found.start())
            at = found.start()
            open_[-1][2] = key
            yield open_[-1][0], key, _field(open_[-1][1], key), key, line


def _inside(path: str, position: "str | int") -> str:
    return f"{path}[{position}]" if isinstance(position, int) else _field(path, position)
