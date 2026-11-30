#!/usr/bin/env python3
# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Write the Canadian feature status table into docs/countries.md.

The table is rendered from ``life_model.countries.ca.features.FEATURES`` (``status_table()``) and replaces the text
between the two marker comments in the "Canada" section, so the docs cannot drift from the pack. Run it after
changing a feature's status, description or needs; ``test_ca_pack`` fails while the committed table is stale.

Usage (from the repo root)::

    python scripts/generate_country_status.py            # rewrite the table in docs/countries.md
    python scripts/generate_country_status.py --check    # exit 1 if it is stale
"""

import argparse
import sys
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "countries.md"
BEGIN = "<!-- BEGIN: Canada feature status (scripts/generate_country_status.py writes this table) -->"
END = "<!-- END: Canada feature status -->"


def render(text: str) -> str:
    """``text`` (the doc) with the table between the markers regenerated."""
    from life_model.countries.ca.features import status_table

    head, found, rest = text.partition(BEGIN)
    if not found or END not in rest:
        raise SystemExit(f"{DOC} has no {BEGIN!r} ... {END!r} block")
    _, _, tail = rest.partition(END)
    return f"{head}{BEGIN}\n\n{status_table()}\n{END}{tail}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the table is stale")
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
