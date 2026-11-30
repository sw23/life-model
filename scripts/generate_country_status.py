#!/usr/bin/env python3
# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Write each country pack's feature status table into docs/countries.md.

A pack that is filled in feature by feature has a ``features`` module with ``status_table()``. Its table replaces
the text between the two marker comments named after the country (``<!-- BEGIN: Canada feature status ... -->``), so
the docs cannot drift from the pack. Run it after changing a feature's status, description or needs; the pack's tests
fail while the committed table is stale.

Usage (from the repo root)::

    python scripts/generate_country_status.py            # rewrite the tables in docs/countries.md
    python scripts/generate_country_status.py --check    # exit 1 if any is stale
"""

import argparse
import importlib
import importlib.util
import sys
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "countries.md"


def markers(name: str) -> tuple[str, str]:
    """The comments around country ``name``'s table."""
    return (
        f"<!-- BEGIN: {name} feature status (scripts/generate_country_status.py writes this table) -->",
        f"<!-- END: {name} feature status -->",
    )


def status_tables() -> list[tuple[str, str]]:
    """``(country name, table)`` for every registered pack with a ``features`` module, in registry order."""
    from life_model import countries

    tables = []
    for country in countries.known_countries():
        module = f"{countries.__name__}.{country.code.lower()}.features"
        if importlib.util.find_spec(module) is not None:
            tables.append((country.name, importlib.import_module(module).status_table()))
    return tables


def render(text: str) -> str:
    """``text`` (the doc) with every pack's table between its markers regenerated."""
    for name, table in status_tables():
        begin, end = markers(name)
        head, found, rest = text.partition(begin)
        if not found or end not in rest:
            raise SystemExit(f"{DOC} has no {begin!r} ... {end!r} block")
        _, _, tail = rest.partition(end)
        text = f"{head}{begin}\n\n{table}\n{end}{tail}"
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if a table is stale")
    args = parser.parse_args()
    text = DOC.read_text(encoding="utf-8")
    new = render(text)
    if args.check:
        if new != text:
            print(f"{DOC} is stale: run python scripts/generate_country_status.py", file=sys.stderr)
            return 1
        return 0
    DOC.write_text(new, encoding="utf-8")
    print(f"wrote {DOC}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
