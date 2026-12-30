# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The one money formatter: ``format_money`` and the U.S. strings it renders.

The goldens in ``goldens/money_strings/`` were captured before the formatters were merged into
:func:`~life_model.currency.format_money`: each example's CLI ``run`` text, its ``explain()`` for a
few years and every event message, plus a CLI ``compare``, a CLI ``montecarlo`` and a ``reconcile``
report. A U.S. run must render them byte for byte. Rewrite them (``python -m
life_model.tests.test_money_strings``) only for a deliberate output change, and review the diff.
"""

import contextlib
import io
import unittest
import warnings
from collections.abc import Callable
from pathlib import Path

from .. import cli
from ..currency import (
    Currency,
    format_money,
    get_currency,
    register_currency,
    unit_name,
    unregister_currency,
)

GOLDENS = Path(__file__).resolve().parent / "goldens" / "money_strings"
EXAMPLES = ("single_renter", "married_homeowners", "retiree_couple", "self_employed")
SEED = "1"
RETIRE_AT_50 = "people[john].retirement_age=50"


def _cli(*argv: str) -> str:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        code = cli.main(list(argv))
    if code != 0:
        raise AssertionError(f"life-model {' '.join(argv)} exited {code}: {err.getvalue()}")
    return out.getvalue()


def _explain_years(start: int, end: int) -> list[int]:
    return sorted({y for y in (start, start + 4, start + 14, start + 24) if y <= end})


def render_example(name: str) -> str:
    """The CLI run text, ``explain()`` for a few years and every event message of example ``name``."""
    from .. import api

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = api.run(api.example_spec(name), seed=int(SEED))
    years = [int(y) for y in result.model_frame["Year"]]
    parts = [f"## life-model run --example {name} --seed {SEED}", _cli("run", "--example", name, "--seed", SEED)]
    for year in _explain_years(years[0], years[-1]):
        parts += [f"## explain {year}", result.explain(year)]
    parts.append("## events")
    parts += [f"{e.year}-{e.month:02d} {e.message}" for e in result.events.itertuples(index=False)]
    return "\n".join(parts) + "\n"


def render_commands() -> str:
    """A CLI ``compare``, a CLI ``montecarlo`` and a ``reconcile`` report with differences of both signs."""
    from ..countries.us.reconcile.reconciliation import form_1040_lines, reconcile, run_for_reconciliation
    from ..spec import load_example
    from ..spec.actuals import ActualRecords

    parts = [
        "## compare",
        _cli("compare", "--example", "married_homeowners", "--seed", SEED, "--years", "10", "--set", RETIRE_AT_50),
        "## montecarlo",
        _cli("montecarlo", "--example", "married_homeowners", "--scenario", "stochastic", "--n", "3", "--seed", "5"),
    ]
    year = 2026
    spec = load_example("married_homeowners")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        lines = form_1040_lines(run_for_reconciliation(spec, year).model.tax_returns[year])
        # Every third line over, every third under, the rest exact (differences of both signs, in cents).
        offsets = (123.45, -67.89, 0.0)
        nudged = {line: round(value) + offsets[i % 3] for i, (line, value) in enumerate(lines.items())}
        records = ActualRecords(
            documents=[
                {"form": "1040", "lines": nudged},
                {
                    "form": "W-2",
                    "person": "john",
                    "employer": "Pizza Papa",
                    "boxes": {"1": 43000, "3": 50500, "5": 50500, "2": 4000},
                },
            ],
            spending={"living_annual": 24000},
        )
        report = reconcile(spec, year, actuals=records)
    parts += ["## reconcile", report.to_markdown()]
    return "\n".join(parts).rstrip("\n") + "\n"


def _renders() -> dict[str, Callable[[], str]]:
    renders = {name: (lambda n=name: render_example(n)) for name in EXAMPLES}
    renders["commands"] = render_commands
    return renders


class TestUSStringsUnchanged(unittest.TestCase):
    def test_goldens(self):
        for name, render in _renders().items():
            with self.subTest(name):
                expected = (GOLDENS / f"{name}.txt").read_text(encoding="utf-8")
                self.assertEqual(render(), expected)


class TestFormatMoney(unittest.TestCase):
    # The formatters format_money replaced, for the values they were called with.
    LEGACY_WHOLE = staticmethod(lambda v: f"{'-' if v < 0 else ''}${abs(v):,.0f}")  # cli / results
    LEGACY_CENTS = staticmethod(lambda v: f"{'-' if v < 0 else ''}${abs(v):,.2f}")  # reconciliation
    LEGACY_INLINE = staticmethod(lambda v: f"${v:,.0f}")  # FMT_MONEY and the f"${...}" messages
    LEGACY_ROUNDED = staticmethod(lambda v: f"${round(v):,}")
    VALUES = (0, 0.4, 0.5, 1.5, 2.5, 999.5, 1000, 1234.5678, 99999.99999999999, 1e9 + 0.5, 12345678.9, 7)

    def test_matches_the_formatters_it_replaced(self):
        for v in self.VALUES:
            for value in (v, -v):
                self.assertEqual(format_money(value), self.LEGACY_WHOLE(value), value)
                self.assertEqual(format_money(value, cents=True), self.LEGACY_CENTS(value), value)
                self.assertEqual(
                    format_money(value, signed=True), ("+" if value > 0 else "") + self.LEGACY_WHOLE(value)
                )
            self.assertEqual(format_money(v), self.LEGACY_INLINE(v), v)
            self.assertEqual(format_money(v), self.LEGACY_ROUNDED(v), v)

    def test_examples(self):
        self.assertEqual(format_money(1234.5), "$1,234")
        self.assertEqual(format_money(-1234.5), "-$1,234")
        self.assertEqual(format_money(-1234.567, cents=True), "-$1,234.57")
        self.assertEqual(format_money(12, signed=True), "+$12")
        self.assertEqual(format_money(-12, signed=True), "-$12")
        self.assertEqual(format_money(0, signed=True), "$0")
        self.assertEqual(format_money(5, "USD"), format_money(5, get_currency("USD")))

    def test_currency_symbol_decimals_and_position(self):
        self.assertEqual(format_money(1234.5, "CAD", cents=True), "CA$1,234.50")
        stub = register_currency(Currency("ZZD", "zz", 3, symbol_first=False), test_only=True)
        try:
            self.assertEqual(format_money(-1234.5678, stub, cents=True), "-1,234.568 zz")
            self.assertEqual(format_money(2, "ZZD", signed=True), "+2 zz")
        finally:
            unregister_currency("ZZD")

    def test_unknown_currency_is_an_error(self):
        from ..currency import UnknownCurrencyError

        with self.assertRaises(UnknownCurrencyError):
            format_money(1, "usd")


class TestUnitNames(unittest.TestCase):
    """Prose names a currency's amounts by its ``unit_name``, else by its code."""

    def test_dollars_or_the_code(self):
        self.assertEqual((unit_name("USD"), unit_name("CAD"), unit_name()), ("dollars", "dollars", "dollars"))
        stub = register_currency(Currency("ZZD", "Z$", 2), test_only=True)
        self.addCleanup(unregister_currency, "ZZD")
        self.assertIsNone(stub.unit_name)
        self.assertEqual(unit_name(stub), "ZZD")

    def test_the_cli_names_the_summarys_currency(self):
        register_currency(Currency("ZZD", "Z$", 2), test_only=True)
        self.addCleanup(unregister_currency, "ZZD")
        extreme = {"nominal": {"amount": 5.0, "year": 2030}, "real": {"amount": 4.0, "year": 2030}}
        summary = {
            "household": "h",
            "years": [2026, 2030],
            "seed": 1,
            "dollars": "nominal",
            "currency": "ZZD",
            "final_year": 2030,
            "final_net_worth": 10.0,
            "totals": {},
            "net_worth_peak": extreme,
        }
        text = cli._summary_text(summary)
        self.assertIn("h: 2026-2030, seed 1, nominal ZZD", text)
        self.assertIn("Z$4 in 2030 (start-year ZZD)", text)
        self.assertIn("(checked in nominal ZZD)", text)
        self.assertNotIn("dollars", text)
        del summary["currency"]
        self.assertIn("seed 1, nominal dollars", cli._summary_text(summary))


if __name__ == "__main__":  # pragma: no cover - rewrites the goldens
    GOLDENS.mkdir(parents=True, exist_ok=True)
    for golden, render in _renders().items():
        (GOLDENS / f"{golden}.txt").write_text(render(), encoding="utf-8")
        print(f"wrote {GOLDENS / f'{golden}.txt'}")
