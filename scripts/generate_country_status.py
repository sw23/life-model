#!/usr/bin/env python3
# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Write the support matrix and each country pack's feature status table into docs/countries.md.

The support matrix lists every registered pack, in registry order: its currency and region field, whether a person
may live there (``Country.simulated``), the protocol parts it supplies, how much of its law is in, and which tools
support a household there (``Country.supported_tools``, through :func:`life_model.tools.tool_countries`). A pack that
is filled in feature by feature has a ``features`` module with ``FEATURES`` and ``status_table()``: the matrix counts
its features by status, and its table replaces the text between the two marker comments named after the country
(``<!-- BEGIN: Canada feature status ... -->``). A pack without a ``features`` module has no part waiting for its
law, and the matrix calls it complete. Each block sits between its own markers, so the docs cannot drift from the
packs. Run it after changing a pack's slots, its tools or a feature; ``--check`` fails while any block is stale, and
so does ``tests/test_agent_docs.py`` (the pack's own tests also check its feature table).

Usage (from the repo root)::

    python scripts/generate_country_status.py            # rewrite the tables in docs/countries.md
    python scripts/generate_country_status.py --check    # exit 1 if any is stale
"""

import argparse
import importlib
import importlib.util
import re
import sys
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "countries.md"

#: The comments around the support matrix.
MATRIX_MARKERS = (
    "<!-- BEGIN: support matrix (scripts/generate_country_status.py writes this table) -->",
    "<!-- END: support matrix -->",
)


def markers(name: str) -> tuple[str, str]:
    """The comments around country ``name``'s table."""
    return (
        f"<!-- BEGIN: {name} feature status (scripts/generate_country_status.py writes this table) -->",
        f"<!-- END: {name} feature status -->",
    )


def _features(country):
    """The pack's ``features`` module, or None for a pack without one."""
    from life_model import countries

    module = f"{countries.__name__}.{country.code.lower()}.features"
    return importlib.import_module(module) if importlib.util.find_spec(module) is not None else None


def _parts(country) -> str:
    """The protocol parts ``country``'s pack supplies, in the order of the ``Country`` slots."""
    parts = []
    if country.tax_system is not None:
        parts.append("tax system")
    parts.extend(f"`{pension.program}`" for pension in country.public_pensions or ())
    for slot, name in (
        ("health_system", "health"),
        ("property_rules", "property"),
        ("mortality_table", "life table"),
        ("account_kinds", "account kinds"),
        ("spec_fragment", "spec fragment"),
    ):
        if getattr(country, slot) is not None:
            parts.append(name)
    return ", ".join(parts) or "none"


def _law(country) -> str:
    """How much of ``country``'s law is in: complete, or its features counted by status."""
    features = _features(country)
    if features is None:
        return "complete"
    counts = {status: sum(1 for found in features.FEATURES if found.status == status) for status in features.STATUSES}
    filled = f"{counts[features.DONE]} of {len(features.FEATURES)} features done"
    if counts[features.PARTIAL]:
        filled += f", {counts[features.PARTIAL]} partial"
    anchor = re.sub(r"[^a-z0-9-]", "", country.name.lower().replace(" ", "-"))
    return f"in progress: {filled} (see [{country.name}](#{anchor}))"


def support_matrix() -> str:
    """The support matrix: what each registered pack models, then which tools support a household in it."""
    from life_model import countries
    from life_model.tools import tool_countries

    packs = [country for country in countries.known_countries() if not countries.is_test_only(country.code)]
    rows = [
        "| Country | Currency | Region field | Can be lived in | Parts | Law and data |",
        "|---|---|---|---|---|---|",
    ]
    for country in packs:
        region = f"`{country.region_field}`" if country.region_field else "none"
        lived = "yes" if country.simulated else "no"
        rows.append(
            f"| {country.name} (`{country.code}`) | {country.currency.code} | {region} | {lived} | {_parts(country)} "
            f"| {_law(country)} |"
        )
    rows += ["", "| Tool | " + " | ".join(f"`{country.code}`" for country in packs) + " |"]
    rows.append("|---|" + "---|" * len(packs))
    for tool, allowed in tool_countries().items():
        cells = ["yes" if allowed is None or country.code in allowed else "no" for country in packs]
        rows.append(f"| `{tool}` | " + " | ".join(cells) + " |")
    return "\n".join(rows) + "\n"


def status_tables() -> list[tuple[str, str]]:
    """``(country name, table)`` for every registered pack with a ``features`` module, in registry order."""
    from life_model import countries

    tables = []
    for country in countries.known_countries():
        features = _features(country)
        if features is not None:
            tables.append((country.name, features.status_table()))
    return tables


def _replace(text: str, begin: str, end: str, table: str) -> str:
    """``text`` with ``table`` between the markers ``begin`` and ``end``."""
    head, found, rest = text.partition(begin)
    if not found or end not in rest:
        raise SystemExit(f"{DOC} has no {begin!r} ... {end!r} block")
    _, _, tail = rest.partition(end)
    return f"{head}{begin}\n\n{table}\n{end}{tail}"


def render(text: str) -> str:
    """``text`` (the doc) with the support matrix and every pack's table between their markers regenerated."""
    text = _replace(text, *MATRIX_MARKERS, support_matrix())
    for name, table in status_tables():
        text = _replace(text, *markers(name), table)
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
