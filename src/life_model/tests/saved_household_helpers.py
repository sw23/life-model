# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Save a household during its run, load it, and compare what comes after with the run that went on."""

import unittest
import warnings
from typing import Any

from ..spec import HouseholdSpec, build_model, dumps, loads, spec_from_model
from ..spec.validate import validate_spec

#: Columns of a balance at the year's end: the others are the year's flows, of which a loaded household has a part.
BALANCES = ("Balance", "Value", "Equity", "Net Worth", "Debt", "Principal", "Unvested")
#: What two runs of the same money may differ by: a saved amount is written to the cent.
CLOSE = 0.05


def person(name: str, birth: str, accounts=(), *, spend: float = 30_000, retire: int = 65, **fields: Any) -> dict:
    """A person of a spec from January 2026, with a bank account unless there are ``accounts``."""
    year, month = (int(part) for part in birth.split("-"))
    return {
        "id": name.lower(),
        "name": name,
        "birth": birth,
        "age": 2025 - year if month > 1 else 2026 - year,
        "retirement_age": retire,
        "mortality": "immortal",
        "spending": {"amount_annual": spend},
        "accounts": list(accounts) or [bank()],
        **fields,
    }


def bank(balance: float = 100_000, **fields: Any) -> dict:
    return {"kind": "bank", "balance": balance, "interest_pct": 1, **fields}


def job(salary: float, **fields: Any) -> dict:
    return {"id": "job", "company": "Example Analytics", "salary_annual": salary, "raise_pct": 2, **fields}


def household(*people: dict, end: int = 2030, married: bool = False, state: str = "TX", **fields: Any) -> dict:
    """A spec of ``people``, the first two of them ``married``."""
    spec = {
        "meta": {"name": "Synthetic", "start_year": 2026, "end_year": end, "seed": 1, "default_state": state},
        "people": list(people),
        **fields,
    }
    if married:
        spec["relationships"] = {"marriages": [{"spouses": [p["id"] for p in people[:2]]}]}
    return spec


def event(action: str, who: str, year: int, month: int | None = None, **fields: Any) -> dict:
    at = {"year": year, **({} if month is None else {"month": month})}
    return {"action": action, "person": who, "at": at, **fields}


class SavedHouseholdCase(unittest.TestCase):
    """Compares a household saved during its run with the run that went on."""

    def setUp(self) -> None:
        quiet = warnings.catch_warnings()
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        warnings.simplefilter("ignore")

    def saves(self, spec: dict, *months: int) -> tuple[Any, dict[int, HouseholdSpec]]:
        """The finished run of ``spec``, and the spec saved after each of ``months``."""
        model = build_model(HouseholdSpec.model_validate(spec))
        saved = {}
        while not model.is_finished:
            if model.period in months:
                saved[model.period] = loads(dumps(spec_from_model(model)))
            model.step()
        self.assertEqual(sorted(saved), sorted(months))
        return model, saved

    def assert_goes_on(self, spec: dict, *months: int) -> dict[int, HouseholdSpec]:
        """The household saved after each of ``months`` is valid and has the future of the run it was saved from. Returns
        what was saved."""
        model, saved = self.saves(spec, *months)
        run, began = _seen(model), model.start_year * 12 + model.start_month - 1
        for month, copy in saved.items():
            with self.subTest(saved_after=month):
                self.assertEqual([(f.path, f.message) for f in validate_spec(copy) if f.level == "error"], [])
                loaded = build_model(copy)
                loaded.run()
                self.assertEqual(_differences(run, _seen(loaded), began + month), [])
        return saved


def _seen(model: Any) -> tuple[Any, Any, dict]:
    result = model.result()
    names = {p.unique_id: p.name for p in (*model.household.people.values(), *model.deceased_people)}
    returns = {
        (system, year, names.get(unit, str(unit))): result.tax_returns.result((system, year, unit))
        for system, year, unit in result.tax_returns.system_keys()
    }
    return result.model_frame.set_index("Year").select_dtypes("number"), result.ledger, returns


def _differences(run: tuple, loaded: tuple, since: int) -> list[tuple]:
    """Where ``loaded``, saved in the month ``since`` (counted from year 0), is not the ``run``: the first few of the year-end
    balances, the later years' columns, the money moved since the save by year and kind, and the returns' tax."""
    found = []
    first = since // 12
    for year in loaded[0].index:
        for column in run[0].columns:
            if year == first and since % 12 and not any(word in column for word in BALANCES):
                continue
            pair = run[0].at[year, column], loaded[0].at[year, column]
            if abs(pair[0] - pair[1]) > CLOSE:
                found.append((int(year), column, *(round(float(amount), 2) for amount in pair)))
    moved = [
        ledger[ledger.year * 12 + ledger.month > since].groupby(["year", "kind"]).amount.sum().to_dict()
        for ledger in (run[1], loaded[1])
    ]
    for key in sorted(moved[0].keys() | moved[1].keys()):
        pair = moved[0].get(key, 0.0), moved[1].get(key, 0.0)
        if abs(pair[0] - pair[1]) > CLOSE:
            found.append((int(key[0]), f"ledger {key[1]}", *(round(float(amount), 2) for amount in pair)))
    for key in sorted(k for k in run[2].keys() | loaded[2].keys() if k[1] >= first):
        pair = tuple(returns[2][key].total if key in returns[2] else None for returns in (run, loaded))
        if None in pair or abs(pair[0] - pair[1]) > CLOSE:
            found.append((key[1], f"tax of {key[2]}", *pair))
    return sorted(found)[:8]
