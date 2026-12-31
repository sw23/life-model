# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Validate a household before it runs.

:func:`validate_spec` checks a :class:`~life_model.spec.schema.HouseholdSpec` (or raw dict / JSON
data, whose schema errors are reported as findings too); :func:`validate_model` runs the same
checks on an already-constructed :class:`~life_model.model.LifeModel` (``LifeModel.validate()``),
so households written in Python get them as well.

Each problem is a :class:`Finding` ``(level, path, message, fix, code)``.

Errors (the builder refuses to build): schema errors, a key given twice in the text of a file, unknown state pack,
person without a bank account, negative balance, a home purchase whose price the mortgage and the down payment do not
cover, event before the start year or before the event that adds what it names, a run, a job or a contribution plan that
ends before it starts, two contribution plans for one account, a wedding to oneself or of somebody with a living spouse,
``retirement_age < age`` for a person who still has a job, Social Security claim age below 62, a ``not_yet_supported``
field set, an accepted warning code that no warning has, duplicate ids and dangling references.

Warnings: fraction-looking percent, two unmarried adults in one family, every investment account
on fixed growth (Monte Carlo becomes a no-op for them), mortgage term/origination/balance
inconsistent, rent left at the 5% core default, spending or salary with 0% growth, a bank account
standing in for bonds/CDs/Treasuries, several bank accounts without a primary, an event after the
end year, a field that another one makes useless or that the rules of no country concerned read, a dependent-care FSA with no child under 13, a child whose income is
over the Form 8814 limit (the child's own return is not modeled). :data:`WARNING_CODES` has the code of each.
"""

import difflib
import functools
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import BaseModel, ValidationError

from ..config.config_set import ConfigSet
from ..config.financial_config import FinancialConfig, default_financial_config
from ..config.models import CostLevels, CurrencyEconomyConfig, StochasticEconomyConfig
from ..correlation import CORRELATION_NAMES, correlation_problem
from ..countries import (
    CountryRuleMissing,
    RegionFieldError,
    UnknownCountryError,
    UnknownRegionError,
    UnsupportedCountryError,
    default_country,
    get_country,
    known_countries,
    parse_jurisdiction,
    require_supported,
)
from ..currency import UnknownCurrencyError, format_amount, format_money, get_currency, known_currencies
from ..health_system import coverage_gap_months
from . import fragments
from . import schema as s
from .accepted import accepted_place
from .country_fields import check_country_fields
from .firing import ADDED, FiringOrder, account_targets, along, event_items, event_targets
from .residence import (
    SpecResidence,
    ambiguous_region,
    default_region_country,
    household_default,
    residence_country,
    residences,
)
from .text import DuplicateKeyError, NestedTooDeepError, check_nesting, read_text
from .unused import unused_fields

if TYPE_CHECKING:
    from ..debt.terms import LoanTerms

Level = Literal["error", "warning"]
ERROR: Level = "error"
WARNING: Level = "warning"

#: Warnings about a costly default the spec leaves in place (an assumption to confirm and report, not a
#: typing mistake): :func:`validate_spec` returns them only with ``include_assumptions=True``, which the
#: command line, ``life_model.validate`` / ``run`` / ``build`` and the MCP tools pass. Library callers that
#: generate specs get every other warning but not these.
ASSUMPTION_CODES = frozenset(
    {
        "default_child_costs",
        "child_birth_month_assumed",
        "no_health_coverage",
        "no_end_of_life_costs",
        "cash_not_invested",
        "ss_estimate_assumes_work",
    }
)

#: The constant of each economic rate, and the field that has its mean in stochastic mode.
_MEANS = {
    "inflation_pct": "inflation_mean_pct",
    "wage_growth_pct": "wage_growth_mean_pct",
    "equity_return_pct": "equity_mean_pct",
    "bond_return_pct": "bond_mean_pct",
    "cash_yield_pct": "cash_yield_mean_pct",
    "home_appreciation_pct": "home_appreciation_mean_pct",
}

#: The codes of the validator's own warnings; a country's are its fragment's (``SpecFragment.warning_codes``). They are what
#: ``meta.accepted_warnings`` can name (:func:`warning_codes`), so one that no warning has any more is renamed or dropped by
#: ``life-model migrate``.
WARNING_CODES = frozenset(
    {
        "allocation_ignored",
        "birth_assumed",
        "bonds_as_bank",
        "bridge_without_repayment",
        "cash_not_invested",
        "child_birth_month_assumed",
        "citizenship_unspecified",
        "contribution_plan_never_runs",
        "default_child_costs",
        "default_rent_growth",
        "event_after_end",
        "event_home_purchase_year",
        "financed_fee",
        "fixed_growth",
        "foreign_account_default_treatment",
        "fraction_percent",
        "health_coverage_gap",
        "inherited_basis_over_balance",
        "ltc_policy_without_care",
        "marriage_after_death",
        "marriage_while_married",
        "missing_cash_yield",
        "missing_fixed_income_series",
        "mortgage_inconsistent",
        "no_disability_policy",
        "no_end_of_life_costs",
        "no_mortality_table",
        "no_primary_bank",
        "no_property_rules",
        "no_public_health_model",
        "opening_room_not_used",
        "prior_residence_too_long",
        "release_after_run",
        "spending_converted_on_move",
        "unmarried_adults",
        "unmatched_accepted_warning",
        "unused_economy",
        "unused_field",
        "unused_withdrawal_floor",
        "zero_growth",
    }
)

#: Adults (for the "two adults not married" warning) are at least this old.
ADULT_AGE = 18
#: Relative difference between an entered mortgage balance and the amortized one that warns.
MORTGAGE_BALANCE_TOLERANCE = 0.15
#: Relative difference between an entered payment and the computed P&I payment that warns.
MORTGAGE_PAYMENT_TOLERANCE = 0.05
#: How far, in units of the home's currency, a mortgage and a stated down payment may be from the price (cents left out).
PURCHASE_PRICE_TOLERANCE = 1.0
#: Bank account names/types that look like a stand-in for a fixed-income holding.
_BOND_LIKE = re.compile(r"\b(bonds?|treasur(y|ies)|t-?bills?|cds?|certificates?|i-?bonds?)\b", re.IGNORECASE)
#: The core account kinds a savings sweep moves cash into (a country's kind takes a sweep when its rules take cash
#: contributions, :func:`~life_model.account.rules.takes_cash_contributions`).
_SWEEP_KINDS = ("brokerage", "fixed_income", "bank")


def _takes_cash(code: str) -> bool:
    """Whether the registered account kind ``code`` takes contributions of cash (False for a code no country has)."""
    from ..account.rules import find_kind, takes_cash_contributions

    kind = find_kind(code)
    return kind is not None and takes_cash_contributions(kind)


#: The household's own accounts whose growth follows the economy when growth_pct is "economy" (the money of a donor-advised
#: fund is not the household's).
_INVESTMENT_KINDS = (
    "brokerage",
    "401k",
    "traditional_ira",
    "roth_ira",
    "hsa",
    "529",
    "trust",
    "inherited_pretax",
    "inherited_roth",
)


@dataclass(frozen=True)
class Finding:
    """One validation finding: ``level`` is ``"error"`` (the household cannot be built as written) or
    ``"warning"``; ``path`` locates it in the spec (e.g. ``people[0].accounts[1].interest_pct``; for
    a model, ``person[Alex].bank_accounts``); ``message`` says what is wrong; ``fix`` how to fix it
    (None when obvious); ``code`` is a stable machine-readable code such as ``not_yet_supported``
    or ``fraction_percent``."""

    level: Level
    path: str
    message: str
    fix: str | None = None
    code: str = "invalid"

    def __str__(self) -> str:
        fix = f" Fix: {self.fix}" if self.fix else ""
        return f"[{self.level}] {self.path}: {self.message}{fix}"


def _claims_social_security(event) -> bool:
    """Whether ``event`` claims Social Security: ``claim_social_security``, or ``claim_public_pension`` with
    ``program: social_security`` (its neutral spelling)."""
    return (
        isinstance(event, s.ClaimSocialSecurityEvent | s.ClaimPublicPensionEvent)
        and event.claimed_program == "social_security"
    )


def errors(findings: list[Finding]) -> list[Finding]:
    """The error-level findings."""
    return [f for f in findings if f.level == ERROR]


def warning_codes() -> frozenset[str]:
    """Every code a warning can have: the validator's own and each registered country's."""
    return WARNING_CODES.union(*(fragment.warning_codes for fragment in fragments.fragments()))


def warnings_of(findings: list[Finding]) -> list[Finding]:
    """The warning-level findings."""
    return [f for f in findings if f.level == WARNING]


# --- Generic walks ---------------------------------------------------------------------------------


def pension_path(person: s.Person, path: str, program: str) -> str:
    """The path of the ``public_pensions`` entry for ``program`` of the spec person at ``path``."""
    index = next(k for k, entry in enumerate(person.public_pensions) if entry.program == program)
    return f"{path}.public_pensions[{index}]"


def _walk(obj: Any, path: str):
    """Yield ``(path, model)`` for every spec model nested in ``obj``."""
    if isinstance(obj, BaseModel):
        yield path, obj
        for name in type(obj).model_fields:
            yield from _walk(getattr(obj, name), f"{path}.{name}" if path else name)
    elif isinstance(obj, (list, tuple)):
        for index, item in enumerate(obj):
            yield from _walk(item, f"{path}[{index}]")
    elif isinstance(obj, dict):
        for key, item in obj.items():
            yield from _walk(item, f"{path}[{key}]")


def _extra(field_info) -> dict:
    extra = field_info.json_schema_extra
    return extra if isinstance(extra, dict) else {}


def not_yet_supported_findings(spec: s.HouseholdSpec) -> list[Finding]:
    """An error for every ``not_yet_supported`` model or field the spec uses."""
    findings: list[Finding] = []
    for path, model in _walk(spec, ""):
        reason = getattr(type(model), "NOT_YET_SUPPORTED", None)
        if reason and not any(f.path == path for f in findings):
            label = getattr(model, "kind", None) or getattr(model, "action", None) or type(model).__name__
            findings.append(
                Finding(
                    ERROR,
                    path,
                    f"'{label}' is not yet supported by the engine ({reason}).",
                    "Remove it, or model it another way.",
                    "not_yet_supported",
                )
            )
        for name, info in type(model).model_fields.items():
            reason = _extra(info).get(s.NYS_KEY)
            if not reason:
                continue
            value = getattr(model, name)
            if value != info.get_default(call_default_factory=True):
                findings.append(
                    Finding(
                        ERROR,
                        f"{path}.{name}" if path else name,
                        f"'{name}' is not yet supported by the engine ({reason}).",
                        "Remove the field (the engine would silently ignore it).",
                        "not_yet_supported",
                    )
                )
    return findings


def _percents(value: Any, path: str) -> list[tuple[str, float]]:
    """The percents in the value of a percent field, each with its path: a number, a range, or the second of each pair of a
    list of them (``raises``, a spending ``schedule``)."""
    if isinstance(value, (list, tuple)):
        pairs = isinstance(value, list)
        items = [(f"{path}[{k}][1]" if pairs else f"{path}[{k}]", x[1] if pairs else x) for k, x in enumerate(value)]
    else:
        items = [(path, value)]
    return [(at, x) for at, x in items if isinstance(x, (int, float)) and not isinstance(x, bool)]


def fraction_percent_findings(spec: s.HouseholdSpec) -> list[Finding]:
    """Warn for percents that look like fractions: a value within the limit of its field (``typical_above_one``, below 1;
    ``fraction_up_to``), and a yearly path of an economic rate that never leaves the limit of the rate."""
    findings: list[Finding] = []

    def looks(value: float, extra: dict) -> bool:
        limit = extra.get(s.FRACTION_LIMIT_KEY)
        if limit is not None:
            return 0 < abs(value) <= limit
        return bool(extra.get(s.ABOVE_ONE_KEY)) and 0 < abs(value) < 1

    for path, model in _walk(spec, ""):
        fields = type(model).model_fields
        for name, info in fields.items():
            extra = _extra(info)
            if extra.get(s.ABOVE_ONE_KEY) or s.FRACTION_LIMIT_KEY in extra:
                for at, value in _percents(getattr(model, name), f"{path}.{name}" if path else name):
                    if looks(value, extra):
                        findings.append(_fraction_finding(at, value))
        if isinstance(model, s.Economy | s.CurrencyEconomy):
            for rate, years in (model.paths or {}).items():
                values = [value for value in years.values() if value]
                if values and all(looks(value, _extra(fields[rate])) for value in values):
                    findings.append(_fraction_finding(f"{path}.paths.{rate}", max(values, key=abs)))
    return findings


def _fraction_finding(path: str, value: float) -> Finding:
    return Finding(
        WARNING,
        path,
        f"{value:g} looks like a {'fraction' if abs(value) <= 1 else 'multiple'}; percent fields take 4.5 for 4.5%, so this is "
        f"{value:g}%.",
        f"did you mean {value * 100:g}?",
        "fraction_percent",
    )


# --- Spec validation -----------------------------------------------------------------------------


#: How Pydantic names a type of a field that takes several (``constrained-float``, ``literal['economy']``).
_TYPE_NAME = re.compile(
    r"(constrained|function|lax|is|json)-|(literal|list|tuple|dict|union|nullable)\[|(int|float|str|bool|date|none)$"
)


def _of_kinds(name: Any) -> bool:
    """Whether the items of the list ``name`` are of several models: Pydantic then puts the one it chose after the index."""
    if name in ("debts", "giving", "housing", "insurance", "jobs"):
        return True
    unions = {
        "accounts": s.Account,
        "documents": s.Document,
        "events": s.Event,
        "public_pensions": s.PublicPension,
        "tax_elections": s.Election,
    }
    return name in unions and not isinstance(unions[name], type)  # (the packs' models: one alone is no union)


def _location(parts: tuple, in_file: bool) -> str:
    """The path in the file of the schema error at Pydantic's ``parts``: without the model it chose for an item
    (``accounts, 0, bank, balance``) or the type it tried for a field (``interest_pct, constrained-float``), which are not keys
    of the file. ``in_file``: whether the last part is a key that the file has (an unknown one)."""
    path = ""
    for i, part in enumerate(parts):
        if isinstance(part, int):
            path += f"[{part}]"
            continue
        if not (in_file and i == len(parts) - 1):
            if i > 1 and isinstance(parts[i - 1], int) and _of_kinds(parts[i - 2]):
                continue
            if parts[i - 1] == "account" and "add_account" in parts[:i] or (i == 0 and part in s.EVENT_ACTIONS):
                continue
            if _TYPE_NAME.match(part) or isinstance(getattr(s, part, None), type):
                continue
        path += f".{part}" if path else part
    return path or "(root)"


def _schema_findings(error: ValidationError) -> list[Finding]:
    findings = []
    for err in error.errors():
        unknown = err["type"] == "extra_forbidden"
        fix = None
        if unknown:
            fix = (
                f"check the spelling of {str(err['loc'][-1])!r} (docs/household-spec.md has the fields), or upgrade "
                "life-model: a later version may have added it."
            )
        findings.append(Finding(ERROR, _location(err["loc"], unknown), err["msg"], fix, f"schema.{err['type']}"))
    return findings


def duplicate_key(error: DuplicateKeyError) -> Finding:
    """The finding for a key that the text of a spec gives twice."""
    fix = "give both in one: <<: [*a, *b]." if error.key == "<<" else "keep one, or join what they hold."
    return Finding(ERROR, error.path, f"{error}.", fix, "duplicate_key")


def _nested_too_deep(error: NestedTooDeepError) -> Finding:
    return Finding(ERROR, "(root)", str(error), None, "unreadable")


def validate_spec(
    spec: s.HouseholdSpec | dict | str,
    *,
    config: FinancialConfig | None = None,
    include_accepted: bool = False,
    include_assumptions: bool = False,
    live_events: int = 0,
) -> list[Finding]:
    """Validate a spec (a ``HouseholdSpec``, a dict, or JSON text); returns every finding.

    Raw data that fails the schema returns the schema errors (the semantic checks need a valid
    spec). ``config`` supplies the state packs, ages and limits (packaged defaults when None), with ``meta.scenario``
    applied, as the run has them. Warnings whose code is in ``meta.accepted_warnings`` are dropped unless
    ``include_accepted``; the assumption warnings (:data:`ASSUMPTION_CODES`) are returned only with
    ``include_assumptions``. The last ``live_events`` of the events are those applied to a running model
    (:mod:`life_model.spec.live`): of the events of one day they fire last, in the order listed.
    """
    if isinstance(spec, str):
        try:
            read_text(spec, "json")
        except DuplicateKeyError as error:
            return [duplicate_key(error)]
        except NestedTooDeepError as error:
            return [_nested_too_deep(error)]
        except ValueError:
            pass  # not JSON: a schema error below
    if not isinstance(spec, s.HouseholdSpec):
        try:
            check_nesting(spec)
            spec = (
                s.HouseholdSpec.model_validate_json(spec)
                if isinstance(spec, str)
                else s.HouseholdSpec.model_validate(spec)
            )
        except NestedTooDeepError as error:
            return [_nested_too_deep(error)]
        except ValidationError as error:
            return _schema_findings(error)
    config, refused = _run_config(spec, config or default_financial_config())
    findings: list[Finding] = []
    findings += not_yet_supported_findings(spec)
    findings += fraction_percent_findings(spec)
    findings += _SpecChecker(spec, config, live_events).run()
    if refused is not None and not any(f.path == "meta.scenario" for f in findings):
        findings.append(Finding(ERROR, "meta.scenario", refused, "correct the scenario's file.", "invalid_scenario"))
    findings += _unknown_codes(spec, {f.code for f in findings if f.level == WARNING})
    findings += _unmatched_places(spec, [f for f in findings if f.level == WARNING])
    if not include_assumptions:
        findings = [f for f in findings if f.code not in ASSUMPTION_CODES]
    if not include_accepted:
        accepted = {accepted_place(entry, spec)[:2] for entry in spec.meta.accepted_warnings or ()}
        findings = [f for f in findings if f.level != WARNING or accepted.isdisjoint({(f.code, ""), (f.code, f.path)})]
    return findings


def _run_config(spec: s.HouseholdSpec, config: FinancialConfig) -> tuple[FinancialConfig, str | None]:
    """The config a run of ``spec`` has: ``config`` with ``meta.scenario`` applied (a copy; the config of a model that is
    built has it already), and why the scenario cannot be applied, if so. An unknown name leaves ``config`` as it is."""
    scenario = spec.meta.scenario
    if scenario is None or scenario == config.scenario:
        return config, None
    try:
        return config.with_scenario(scenario), None
    except (KeyError, FileNotFoundError):
        return config, None  # life_model.api reports it
    except ValueError as error:
        return config, str(error)


def _unknown_codes(spec: s.HouseholdSpec, found: set[str]) -> list[Finding]:
    """An error for each of ``meta.accepted_warnings`` whose code is that of no warning (``found``: those of this spec's
    warnings), which would accept nothing."""
    known = warning_codes()
    unknown = []
    for code in dict.fromkeys(entry.partition("@")[0] for entry in spec.meta.accepted_warnings or ()):
        if code in known or code in found:
            continue
        like = difflib.get_close_matches(code, sorted(known), n=1)
        fix = (
            f"did you mean {like[0]}?"
            if like
            else "remove it, or use a code that 'life-model validate --json' (or the tool validate_household) shows."
        )
        message = f"no warning has the code {code!r} (an error cannot be accepted, only corrected)."
        unknown.append(Finding(ERROR, "meta.accepted_warnings", message, fix, "unknown_warning_code"))
    return unknown


def _unmatched_places(spec: s.HouseholdSpec, warnings: list[Finding]) -> list[Finding]:
    """A warning for each ``code@path`` of ``meta.accepted_warnings`` that accepts nothing: the household has no such place, or the
    warning is of something further down the path. (One whose warning is gone is no mistake.)"""
    unmatched = []
    for entry in spec.meta.accepted_warnings or ():
        place = accepted_place(entry, spec)
        paths = [f.path for f in warnings if f.code == place.code]
        within = [path for path in paths if path.startswith((f"{place.path}.", f"{place.path}["))]
        if not place.path or place.path in paths or (place.exists and not within):
            continue
        why = (
            "names only the start of a warning's path"
            if place.exists
            else "names a place that the household does not have"
        )
        near = within or paths
        fix = (
            f"give the whole path ({', '.join(near[:3])}), or remove it." if near else "correct the path, or remove it."
        )
        message = f"{entry!r} accepts no warning: it {why}."
        unmatched.append(Finding(WARNING, "meta.accepted_warnings", message, fix, "unmatched_accepted_warning"))
    return unmatched


def _reports_adjusted_income(country: str) -> bool:
    """Whether ``country``'s tax system measures an adjusted income (``TaxSystem.adjusted_income``), which an income-driven repayment
    plan needs. A country that is not simulated is reported by itself."""
    from ..tax_system import TaxSystemDefaults

    try:
        system = get_country(country).tax_system
    except UnknownCountryError:
        return True
    measure = getattr(type(system), "adjusted_income", None)
    return measure is not None and measure is not TaxSystemDefaults.adjusted_income


def _taxes_citizens_abroad(country: str) -> bool:
    """Whether ``country``'s tax system taxes its citizens while they live abroad (``taxes_citizens_abroad``)."""
    try:
        system = get_country(country).tax_system
    except UnknownCountryError:
        return False
    return bool(getattr(system, "taxes_citizens_abroad", False))


def _unconverted(a: str, b: str, pairs: set, reporting: str | None) -> "list[frozenset[str]]":
    """The pairs a conversion between ``a`` and ``b`` lacks: none when the two are the same or have a pair of their
    own; else the legs to the reporting currency that have none (the model converts through it,
    :class:`~life_model.fx.FxService`)."""

    def direct(x: str, y: str) -> bool:
        return x == y or f"{x}/{y}" in pairs or f"{y}/{x}" in pairs

    if direct(a, b):
        return []
    if reporting is None or reporting in (a, b):
        return [frozenset((a, b))]
    return [frozenset((code, reporting)) for code in (a, b) if not direct(code, reporting)]


@dataclass(frozen=True)
class _ResidencyMove:
    """A dated ``people[].residency`` entry, as ``check_moves`` reads it: a move of ``person`` alone to ``country``."""

    person: str
    country: str
    path: str


class _SpecChecker:
    def __init__(self, spec: s.HouseholdSpec, config: FinancialConfig, live_events: int = 0):
        self.spec = spec
        self.config = config
        #: The place of each event applied to a running model among them (by ``id()``).
        self.live = {id(event): k for k, event in enumerate(spec.events[len(spec.events) - live_events :])}
        self.findings: list[Finding] = []
        self.start = spec.meta.start_year
        #: The first simulated month (meta.start's month; January when unset).
        self.start_month = int(spec.meta.start.split("-")[1]) if spec.meta.start is not None else 1
        self.end = spec.meta.end_year if spec.meta.end_year is not None else self.start + 50
        self.people = {p.id: p for p in spec.people}
        #: The country of a residence given without one (``meta.default_country`` when registered, else the
        #: registry's; :mod:`life_model.spec.residence`).
        self.default_country = household_default(spec.meta)
        self.person_index = {p.id: i for i, p in enumerate(spec.people)}
        #: The currency pairs already reported ``missing_fx_pair`` (each pair once).
        self.missing_pairs: set[frozenset[str]] = set()
        #: The month of each event asked for (by its ``id()``), of :meth:`event_month`.
        #: What the events' dates resolve to, by their ``id()`` (:func:`~life_model.spec.firing.along`).
        self._years: dict[int, int | None] = {}
        self._months: dict[int, int | None] = {}
        self._days: dict[int, int | None] = {}
        self._depths: dict[int, int] = {}

    def error(self, path: str, message: str, fix: str | None = None, code: str = "invalid") -> None:
        self.findings.append(Finding(ERROR, path, message, fix, code))

    def warn(self, path: str, message: str, fix: str | None = None, code: str = "warning") -> None:
        self.findings.append(Finding(WARNING, path, message, fix, code))

    def run(self) -> list[Finding]:
        self.check_ids()
        self.check_start()
        if self.end < self.start:
            return self.findings  # there are no months to check the rest against
        self.check_countries()
        self.at("run:countries")
        self.check_residence()
        self.check_country_hooks()
        self.check_situs()
        self.check_registered_accounts()
        self.check_opening_rooms()
        self.check_foreign_accounts()
        self.check_economy_blocks()
        self.check_correlations()
        self.check_fx_series()
        self.check_markets()
        self.check_bank_yields()
        self.check_fixed_income_series()
        self.check_acquired()
        self.check_currency_coverage()
        self.check_births()
        self.check_people()
        self.check_marriages()
        self.check_tax_elections()
        self.check_estimated_payments()
        self.check_prior_residence()
        self.check_earlier_home()
        self.check_events()
        self.check_unmarried_adults()
        self.check_growth()
        self.at("run:growth")
        self.check_children()
        self.at("run:children")
        self.check_late_life_costs()
        self.check_cost_levels()
        self.check_cash_sweep()
        self.check_withdrawal_floors()
        self.check_unused_fields()
        check_country_fields(self)
        self.check_unused_economy()
        self.check_fragments()
        return self.findings

    def check_fragments(self) -> None:
        """Each registered country's own checks (``SpecFragment.checks``), in fragment order."""
        for fragment in fragments.fragments():
            for check in fragment.checks:
                self.findings.extend(check(self.spec, self.config))

    def at(self, point: str, *args: Any) -> None:
        """Run every registered fragment's check at ``point`` (``SpecFragment.check_points``), in fragment order,
        with this checker and ``args``."""
        for check in fragments.check_point_functions(point):
            check(self, *args)

    # --- gaps an early retirement or a long run would silently leave out ---

    def _birth(self, person: s.Person) -> tuple[int, int]:
        if person.birth is not None:
            year, month = (int(part) for part in person.birth.split("-"))
            return year, month
        return self.start - person.age, 1

    def _year_at(self, person: s.Person, age: float) -> int:
        year, month = self._birth(person)
        return (year * 12 + month - 1 + round(age * 12)) // 12

    #: A bank yield (APR, percent) below this counts as low for the surplus-cash warning.
    LOW_CASH_YIELD_PCT = 1.0
    #: Runs at least this long get the surplus-cash warning.
    LONG_RUN_YEARS = 10

    @functools.cached_property
    def config_set(self) -> ConfigSet:
        """The countries' configs around the spec's config (for their cost levels)."""
        return ConfigSet(self.config)

    def cost_part(self, country: str, part: str) -> Any:
        """``part`` of ``country``'s cost levels (``CountryConfigModel.cost_levels()``), or None when the country
        publishes none, its pack has not filled them in (that pack's own check reports it) or it is unknown."""
        try:
            levels = self.config_set.cost_levels(country)
        except (CountryRuleMissing, UnknownCountryError):  # reported by the pack's own check, or the residence check
            return None
        return None if levels is None else getattr(levels, part)

    def lived_in(self, person: s.Person) -> list[str]:
        """The countries ``person`` lives in during the run: each of their residences' and each move's
        (a move by the person or by a spouse moves both), in order, once each."""
        countries = [place.country for place in self.residences(person)]
        pairs = [tuple(m.spouses) for m in self.spec.relationships.marriages]
        pairs += [(e.person, e.spouse) for e in self.spec.events if isinstance(e, s.MarryEvent)]
        partners = {b for a, b in pairs if a == person.id} | {a for a, b in pairs if b == person.id}
        for event in self.spec.events:
            if isinstance(event, s.MoveEvent) and (event.person == person.id or event.person in partners):
                country = self.move_country(event)
                if country is not None:
                    countries.append(country)
        return list(dict.fromkeys(countries))

    def couple_of(self, person: s.Person) -> list[s.Person]:
        """``person`` and everyone they are married to at the start or marry in the run."""
        pairs = [tuple(m.spouses) for m in self.spec.relationships.marriages]
        pairs += [(e.person, e.spouse) for e in self.spec.events if isinstance(e, s.MarryEvent)]
        spouses = {other for pair in pairs if person.id in pair for other in pair} - {person.id}
        return [person, *(p for p in self.spec.people if p.id in spouses)]

    def taxed_by(self, country: str, person: s.Person) -> bool:
        """Whether ``country`` taxes ``person`` on all their income: they live there at some time in the run or, for a country
        that taxes its citizens abroad, list its citizenship (without a list it is that of their first residence)."""
        if country in self.lived_in(person):
            return True
        held = [entry if isinstance(entry, str) else entry.country for entry in person.citizenship or ()]
        return country in held and _taxes_citizens_abroad(country)

    def have_items(self, country: str) -> set[str]:
        """The ids of the people with a job, an account or another item in ``country``, of the start or of an event. An account of
        one of its kinds is there without saying so."""
        from ..account.rules import account_kinds

        owners = {f"people[{i}]": p.id for i, p in enumerate(self.spec.people)}
        owners |= {f"events[{i}]": event.person for i, event in enumerate(self.spec.events)}
        codes = {kind.code for kind in account_kinds(country)}
        return {
            owners[path.split(".")[0]]
            for path, item, _ in self._situs_items()
            if item.country == country or (item.country is None and getattr(item, "kind", None) in codes)
        }

    def month_of(self, event: s.EventBase) -> int | None:
        """The month ``event`` fires in (``model.month_index``), None when its date cannot be resolved."""
        return self._event_index(event, {e.id: e for e in self.spec.events if e.id is not None})

    def check_cost_levels(self) -> None:
        """A household that relies on a country's cost levels needs that country to publish them
        (``missing_cost_levels``): every country a person lives in during the run needs its child cost bands for
        their children (the band ages apply even to entered costs), its long-term care costs for
        ``healthcare.long_term_care``, and its end-of-life costs for a person with healthcare who can die in the run.
        A pack whose cost levels are not filled in reports them itself (Canada's ``cost_levels`` feature)."""
        dies_by_event = {e.person for e in self.spec.events if getattr(e, "action", None) == "die"}
        for i, p in enumerate(self.spec.people):
            path = f"people[{i}]"
            care = p.healthcare
            needs = []
            if p.children:
                needs.append(("children", f"{path}.children", "children"))
            if care is not None and care.long_term_care:
                needs.append(("long_term_care", f"{path}.healthcare.long_term_care", "long-term care"))
            dies = (
                p.id in dies_by_event
                or p.mortality == "stochastic"
                or (
                    p.mortality == "fixed_age" and p.death_age is not None and self._year_at(p, p.death_age) <= self.end
                )
            )
            if (
                dies
                and care is not None
                and (
                    care.medical_costs or care.medical_costs_annual is not None or care.medicare or care.long_term_care
                )
            ):
                needs.append(("end_of_life", f"{path}.healthcare", "a death with healthcare costs"))
            for country in self.lived_in(p):
                try:
                    levels = self.config_set.cost_levels(country)
                except (CountryRuleMissing, UnknownCountryError):  # reported elsewhere (see cost_part)
                    continue
                for part, where, why in needs:
                    if levels is None or getattr(levels, part) is None:
                        name = get_country(country).name
                        self.error(
                            where,
                            f"{name} ({country}) publishes no {CostLevels.PARTS[part]}, and {p.name}'s {why} in "
                            f"{country} need them.",
                            f"add the {CostLevels.PARTS[part]} to the {name} pack's cost levels "
                            "(CountryConfigModel.cost_levels), or remove what needs them.",
                            "missing_cost_levels",
                        )

    def check_late_life_costs(self) -> None:
        """Warn when an ltc policy has no care need to pay for, and when a person who can die in the run has
        no healthcare block (the funeral and final-year medical costs are charged only with one)."""
        for i, p in enumerate(self.spec.people):
            path = f"people[{i}]"
            care = p.healthcare
            if any(policy.kind == "ltc" for policy in p.insurance) and (care is None or not care.long_term_care):
                self.warn(
                    f"{path}.healthcare.long_term_care",
                    f"{p.name} has a long-term-care policy but no long-term-care need is modeled, so the policy "
                    "only pays premiums and never a benefit.",
                    "add healthcare: {long_term_care: true} (the care hazard and costs the policy reimburses), or "
                    "remove the policy.",
                    "ltc_policy_without_care",
                )
            dies = p.mortality == "stochastic" or (
                p.mortality == "fixed_age" and p.death_age is not None and self._year_at(p, p.death_age) <= self.end
            )
            has_care = care is not None and (
                care.medical_costs or care.medical_costs_annual is not None or care.medicare or care.long_term_care
            )
            if dies and not has_care:
                self.warn(
                    f"{path}.healthcare",
                    f"{p.name} can die during the run but has no healthcare block, so no funeral or final-year "
                    "medical costs are charged at death.",
                    "add healthcare: {medical_costs: true, medicare: true} (the funeral and a final-year medical "
                    "cost are then charged at death), or accept it (meta.accepted_warnings: [no_end_of_life_costs]).",
                    "no_end_of_life_costs",
                )

    def check_cash_sweep(self) -> None:
        """Warn when nobody sweeps surplus cash and the bank pays a low yield over a long run: income left after
        the bills piles up in checking (the engine never invests it on its own)."""
        if self.end - self.start + 1 < self.LONG_RUN_YEARS:
            return
        if any(p.savings_policy is not None for p in self.spec.people):
            return
        low = []
        for p in self.spec.people:
            for a in p.accounts:
                if a.kind != "bank" or a.reserve:
                    continue
                if a.interest_pct == "economy":
                    held = self._held_currency(a, self.first_country(p))
                    rate = 0.0 if held is None else self._cash_yield(held) or 0.0
                else:
                    rate = float(a.interest_pct)
                if rate < self.LOW_CASH_YIELD_PCT:
                    low.append(f"{p.name}'s {a.company} {a.type} at {rate:g}%")
        if low:
            self.warn(
                "people[*].savings_policy",
                "no one has a savings_policy, so surplus income stays in the bank for the whole run, here "
                + ", ".join(low)
                + ": over a long run it piles up as low-yield cash (net worth and peak-year answers depend on it).",
                "add savings_policy: {cash_floor: <dollars to keep>, sweep_to: <a brokerage, IRA or savings account "
                "id>} to invest cash above the floor every year; or keep it on purpose (meta.accepted_warnings: "
                "[cash_not_invested]) and say so in the assumptions.",
                "cash_not_invested",
            )

    # --- children (default band costs stack on top of spending) ---

    def check_withdrawal_floors(self) -> None:
        """Warn when a withdrawal floor names a source the household has no accounts for."""
        if not self.spec.withdrawal_floors:
            return
        present: set[str] = set()
        accounts = [a for p in self.spec.people for a in p.accounts]
        for event in self.spec.events:
            if isinstance(event, s.AddAccountEvent):
                accounts.append(event.account)
            elif isinstance(event, s.ConvertToRothEvent):
                present.add("roth")
        for person in self.spec.people:
            if person.roth_conversion is not None:
                present.add("roth")
        for account in accounts:
            if account.kind == "brokerage":
                present.add("brokerage")
            elif account.kind in ("traditional_ira", "hsa", "inherited_pretax"):
                present.add("pretax")
            elif account.kind == "401k":
                present.add("pretax")
                present.add("roth")
            elif account.kind in ("roth_ira", "inherited_roth"):
                present.add("roth")
            elif account.kind == "fixed_income":
                present.add("reserve" if account.reserve else "fixed_income")
            elif account.kind == "bank" and account.reserve:
                present.add("reserve")
        from ..account.classes import canonical_floor

        for source in self.spec.withdrawal_floors:
            if canonical_floor(source) not in {canonical_floor(name) for name in present}:
                self.warn(
                    f"withdrawal_floors.{source}",
                    f"withdrawal_floors sets a floor on {source!r}, but the household has no {source} accounts.",
                    "remove the unused floor or add a matching account.",
                    "unused_withdrawal_floor",
                )

    def check_unused_fields(self) -> None:
        """Warn of each field that is given and changes nothing (``unused_field``; :mod:`life_model.spec.unused`)."""
        for path, item in _walk(self.spec, ""):
            for field, message, fix in unused_fields(item):
                self.warn(path if field is None else f"{path}.{field}", message, fix, "unused_field")
        for i, p in enumerate(self.spec.people):
            care = p.healthcare
            if care is None or not (care.medical_costs or care.medical_costs_annual is not None):
                self.check_cost_sharing(p, f"people[{i}]")
            for path, account, _ in self.accounts_of(p):
                if isinstance(account, s.Job401k) and account.job is not None:
                    self.check_401k_terms(account, p, path)
                if isinstance(account, s.Pension) and account.payout_start is None and account.normal_retirement_age:
                    starts = account.start_age
                    if starts is None or not p.age < starts < account.normal_retirement_age:
                        continue  # (one already paying can state it: benefit_annual is what it pays)
                    if not account.early_retirement_reduction_pct:
                        self.warn(
                            f"{path}.normal_retirement_age",
                            "normal_retirement_age is not used: without early_retirement_reduction_pct a benefit that starts "
                            f"before it, at {starts:g}, is paid in full.",
                            "give early_retirement_reduction_pct, or leave normal_retirement_age out when benefit_annual is "
                            f"what the pension pays from {starts:g}.",
                            "unused_field",
                        )

    def check_cost_sharing(self, p: s.Person, path: str) -> None:
        """Warn of the cost sharing of the health policies of ``p``, whose medical costs are not simulated."""
        for k, policy in enumerate(p.insurance):
            if not isinstance(policy, s.HealthInsurance):
                continue
            for field in ("oop_max_annual", "coinsurance_pct"):
                if getattr(policy, field) is not None:
                    self.warn(
                        f"{path}.insurance[{k}].{field}",
                        f"{field} is not used: it limits {p.name}'s medical costs, and healthcare does not simulate them.",
                        "set healthcare: {medical_costs: true}, or leave it out.",
                        "unused_field",
                    )

    def check_401k_terms(self, account: s.Job401k, p: s.Person, path: str) -> None:
        """Warn of the terms of ``p``'s 401(k) that nothing contributed, or no balance, makes useless."""

        def contributed(*buckets: str) -> bool:
            """Whether something goes into ``buckets``: by the account, a plan or an event to come."""
            if any(getattr(account, f"{bucket}_contrib_pct") for bucket in buckets):
                return True
            changes = [event for event in self.spec.events if isinstance(event, s.ChangeContributionEvent)]
            return account.id is not None and any(
                one.account == account.id and (one.bucket or "pretax") in buckets
                for one in (*(p.contribution_plans or ()), *changes)
            )

        found = []
        if account.match_tiers and not contributed("pretax", "roth"):
            fix = "give pretax_contrib_pct or roth_contrib_pct, or a contribution plan."
            found.append(("match_tiers", "nothing is contributed, so the employer matches nothing", fix))
        if account.match_vesting_years and not account.match_tiers:
            found.append(("match_vesting_years", "the plan has no match_tiers", "give match_tiers, or leave it out."))
        if account.in_plan_roth_conversion and not contributed("after_tax"):
            fix = "give after_tax_contrib_pct, or leave it out."
            found.append(("in_plan_roth_conversion", "nothing is contributed after tax", fix))
        for name in ("roth", "after_tax"):
            if getattr(account, f"{name}_basis") and not getattr(account, f"{name}_balance"):
                fix = f"give {name}_balance, or leave it out."
                found.append((f"{name}_basis", f"there is no {name}_balance that it is a part of", fix))
        for k, plan in enumerate(p.contribution_plans or ()):
            if account.id is not None and plan.account == account.id and plan.months not in (12, [*range(1, 13)]):
                self.warn(
                    f"people[{self.spec.people.index(p)}].contribution_plans[{k}].months",
                    "months is not used: a 401(k)'s contribution is a percent of every paycheck.",
                    "leave it out, or bound the plan with start and end.",
                    "unused_field",
                )
        for field, why, fix in found:
            self.warn(f"{path}.{field}", f"{field} is not used: {why}.", fix, "unused_field")

    def check_unused_economy(self) -> None:
        """Warn of a path or of the parameters of random draws in a run whose economy has another mode, and of constants
        beside ``mode: stochastic`` (``unused_economy``)."""
        economy = self.spec.economy
        if economy is None:
            return
        base, scenario = self.config.base.economy, self._scenario_economy()
        blocks: list[tuple[str, s.Economy | s.CurrencyEconomy, str]]
        blocks = [("economy", economy, economy.mode or scenario.get("mode") or base.mode)]
        overlays = scenario.get("currencies") or {}
        for code, block in (economy.currencies or {}).items():
            current = base.currencies.get(code) or CurrencyEconomyConfig()
            mode = block.mode or (overlays.get(code) or {}).get("mode") or current.mode
            blocks.append((f"economy.currencies.{code}", block, mode))
        for path, block, mode in blocks:
            if block.paths and mode != "path":
                self._unused_economy(f"{path}.paths", mode, "path")
            if mode != "stochastic":
                if block.stochastic is not None and block.stochastic.model_dump(exclude_none=True):
                    self._unused_economy(f"{path}.stochastic", mode, "stochastic")
            elif block.mode is not None:
                for name, mean in _MEANS.items():
                    if getattr(block, name) is not None:
                        self.warn(
                            f"{path}.{name}",
                            f"{name} is not used: with mode: stochastic the rate is drawn around {mean}.",
                            f"give stochastic: {{{mean}: {getattr(block, name):g}}}.",
                            "unused_economy",
                        )
        for key, pair in ((economy.fx.pairs or {}) if economy.fx is not None else {}).items():
            current = base.fx.pairs.get(key)
            mode = pair.mode or (current.mode if current is not None else "fixed")
            path = f"economy.fx.pairs[{key!r}]"
            if pair.paths and mode != "path":
                self._unused_economy(f"{path}.paths", mode, "path")
            for name in ("volatility_pct", "equity_correlation"):
                if getattr(pair, name) and mode != "stochastic":
                    self._unused_economy(f"{path}.{name}", mode, "stochastic")

    def _unused_economy(self, path: str, mode: str, needed: str) -> None:
        self.warn(
            path,
            f"{path.rsplit('.', 1)[-1]} is not used: the mode is {mode}.",
            f"set mode: {needed} beside it, or leave it out"
            + (" (a run with a scenario that draws the economy uses it)." if needed == "stochastic" else "."),
            "unused_economy",
        )

    def check_children(self) -> None:
        """Warn about every child-cost band a child gets by default (the parent's residence country's cost levels at
        the start; they come on top of the person's spending, which excludes modeled child costs), and about
        care_expenses_annual without a birth month."""
        from ..dependents.child import Child

        for p_index, person in enumerate(self.spec.people):
            country = self.first_country(person)
            dep = self.cost_part(country, "children") if person.children else None
            currency = get_country(country).currency.code if dep is not None else None
            bands = []
            if dep is not None:
                bands = [
                    ("childcare", 0, Child.CHILDCARE_END_AGE - 1, dep.childcare_annual_cost, "cost_override_annual"),
                    (
                        "school age",
                        Child.CHILDCARE_END_AGE,
                        dep.adult_age - 1,
                        dep.school_age_annual_cost,
                        "cost_override_annual",
                    ),
                    (
                        "college",
                        dep.college_start_age,
                        dep.college_start_age + dep.college_years - 1,
                        dep.college_annual_cost,
                        "college_cost_annual",
                    ),
                ]
            for c_index, child in enumerate(person.children):
                path = f"people[{p_index}].children[{c_index}]"
                if child.other_parent == person.id:
                    self.error(
                        f"{path}.other_parent", f"{person.name} is the child's parent already", code="same_person"
                    )
                elif child.other_parent is not None:
                    self.check_person_ref(child.other_parent, f"{path}.other_parent")
                parts = []
                for band, low, high, amount, override in bands:
                    if getattr(child, override) is not None or amount <= 0:
                        continue
                    first = max(self.start, child.birth_year + low)
                    last = min(self.end, child.birth_year + high)
                    if first > last:
                        continue
                    span = f"{first}" if first == last else f"{first}-{last}"
                    parts.append(f"{band} {format_money(amount, currency)}/yr (ages {low}-{high}, {span})")
                if parts:
                    self.warn(
                        path,
                        f"{child.name} gets the configured child costs by default, at start-year prices and on top "
                        f"of {person.name}'s spending (spending excludes modeled child costs): "
                        + "; ".join(parts)
                        + ".",
                        "if spending.amount_annual already includes the child, set cost_override_annual: 0 (or the "
                        "child's own yearly cost); set college_cost_annual to the planned yearly cost (0 for no "
                        "college); or keep the defaults on purpose (meta.accepted_warnings: [default_child_costs]).",
                        "default_child_costs",
                    )
                if child.care_expenses_annual > 0 and child.birth_month is None:
                    year = child.birth_year + Child.CARE_CREDIT_AGE
                    if self.start <= year <= self.end:
                        self.warn(
                            f"{path}.birth_month",
                            f"care_expenses_annual stops at {child.name}'s 13th birthday, in {year}; without "
                            "birth_month it is taken to be in January, so that year's care is dropped.",
                            f"set birth_month (1-12): care is then paid through the month before the birthday in {year}.",
                            "child_birth_month_assumed",
                        )

    # --- the first month and birth months ---

    def check_start(self) -> None:
        start = self.spec.meta.start
        if start is not None and int(start.split("-")[0]) != self.start:
            self.error(
                "meta.start",
                f"start {start} is not in start_year {self.start}.",
                f"use start: {self.start}-MM, or change start_year.",
                "start_mismatch",
            )
        if self.end < self.start:
            self.error(
                "meta.end_year",
                f"end_year {self.end} is before start_year {self.start}: the run has no months.",
                f"set end_year to {self.start} or later.",
                "end_before_start",
            )

    def check_births(self) -> None:
        import calendar

        for i, p in enumerate(self.spec.people):
            path = f"people[{i}]"
            if p.birth_day is not None:
                if p.birth is None:
                    self.error(f"{path}.birth_day", f"{p.name}'s birth_day needs the birth month (birth: YYYY-MM).")
                else:
                    year, month = (int(part) for part in p.birth.split("-"))
                    if p.birth_day > calendar.monthrange(year, month)[1]:
                        self.error(f"{path}.birth_day", f"{p.birth} has no day {p.birth_day}.")
            if p.birth is None:
                self.warn(
                    f"{path}.birth",
                    f"{p.name} has no birth month; January is assumed, so 59.5, the retirement month and other "
                    "exact-age thresholds fall in January-based months.",
                    f"set birth: YYYY-MM (age {p.age} in {self.start}-{self.start_month:02d}).",
                    "birth_assumed",
                )
                continue
            year, month = (int(part) for part in p.birth.split("-"))
            age = ((self.start * 12 + self.start_month) - (year * 12 + month)) // 12
            if age != p.age:
                self.error(
                    f"{path}.birth",
                    f"birth {p.birth} makes {p.name} {age} in {self.start}-{self.start_month:02d}, not {p.age}.",
                    "make age the completed years in the first simulated month.",
                    "birth_age_mismatch",
                )

    # --- ids and references ---

    def item_ids(self) -> dict[str, tuple[str, str, Any]]:
        """Every item id -> (person id, collection, item), including items added by events."""
        ids: dict[str, tuple[str, str, Any]] = {}
        for p in self.spec.people:
            for collection in ("jobs", "accounts", "debts", "housing", "insurance", "giving", "children"):
                for item in getattr(p, collection):
                    if item.id is not None:
                        ids.setdefault(item.id, (p.id, collection, item))
        for event in self.spec.events:
            for collection, item in event_items(event):
                if item.id is not None:
                    ids.setdefault(item.id, (event.person, collection, item))
        return ids

    def check_ids(self) -> None:
        seen: dict[str, str] = {}

        def claim(identifier: str | None, path: str) -> None:
            if identifier is None:
                return
            if identifier in seen:
                self.error(path, f"duplicate id {identifier!r} (also at {seen[identifier]})", code="duplicate_id")
            else:
                seen[identifier] = path

        for i, p in enumerate(self.spec.people):
            claim(p.id, f"people[{i}].id")
            for collection in ("jobs", "accounts", "debts", "housing", "insurance", "giving", "children", "dependents"):
                for j, item in enumerate(getattr(p, collection)):
                    claim(item.id, f"people[{i}].{collection}[{j}].id")
        for i, event in enumerate(self.spec.events):
            claim(event.id, f"events[{i}].id")
            for collection, item in event_items(event):
                claim(item.id, f"events[{i}].{collection}.id")

    def check_countries(self) -> None:
        meta = self.spec.meta
        if meta.default_country is not None:
            try:
                get_country(meta.default_country)
            except UnknownCountryError as exc:
                self.error(
                    "meta.default_country",
                    str(exc),
                    f"use one of {[c.code for c in known_countries()]} (ISO 3166-1 alpha-2), or leave it out for "
                    f"{default_country()}.",
                    "unknown_country",
                )
        if meta.reporting_currency is not None:
            try:
                get_currency(meta.reporting_currency)
            except UnknownCurrencyError as exc:
                self.error(
                    "meta.reporting_currency",
                    str(exc),
                    f"use one of {[c.code for c in known_currencies()]} (ISO 4217), or leave it out for the "
                    "default country's currency.",
                    "unknown_currency",
                )

    # --- residence and citizenship ---

    def first_country(self, p: s.Person) -> str:
        """The country ``p`` lives in in the first month."""
        return self.residences(p)[0].country

    def residences(self, p: s.Person) -> list[SpecResidence]:
        """Where ``p`` lives in the first month, then each move of their ``residency`` (move events are apart)."""
        return residences(p, self.spec.meta)

    def move_country(self, event: s.MoveEvent) -> str | None:
        """The country a move event moves to, or None when it names no residence."""
        regions = fragments.region_values(event)
        if event.country is None and not regions:
            return None
        return residence_country(event.country, regions, self.default_country)

    def check_place(self, country: str | None, regions: dict[str, str], path: str) -> str | None:
        """Check one residence (a country and its region field); returns its country, or None when invalid. Without
        ``country`` it is the household's default country, or the country of a region field in its legacy placement
        (:func:`~life_model.spec.residence.residence_country`).

        A U.S. state is checked against the state packs by the U.S. checks (``run:countries``), not here. A region
        field that both the household default and another country's legacy placement claim, given without ``country``,
        is ``ambiguous_region``.
        """
        clash = ambiguous_region(country, regions, self.default_country)
        if clash is not None:
            field = fragments.region_field(clash[0])
            named = " or ".join(f"{get_country(code).name} ({code})" for code in clash)
            self.error(
                f"{path}.{field}",
                f"{field}: {regions[field]!r} without a country could be in {named}: {clash[0]} is the household's "
                f"default country, and {clash[1]}'s spec keeps {field!r} for its residences",
                f"add country: {clash[1]} or country: {clash[0]}.",
                "ambiguous_region",
            )
            return None
        states = default_region_country()
        place = residence_country(country, regions, self.default_country)
        if country is None and place == states and set(regions) <= {fragments.region_field(place)}:
            return place
        try:
            parse_jurisdiction(place, **regions)
        except UnknownCountryError as exc:
            self.error(
                f"{path}.country",
                str(exc),
                f"use one of {[c.code for c in known_countries()]} (ISO 3166-1 alpha-2).",
                "unknown_country",
            )
            return None
        except RegionFieldError as exc:
            field = fragments.region_field(place)
            fix = f"give the region as '{field}'." if field else "leave the region out."
            self.error(path, str(exc), fix, "wrong_region_field")
            return None
        except UnknownRegionError as exc:
            if place != states:  # a U.S. state without a pack is check_states' unknown_state
                self.error(path, str(exc), None, "unknown_region")
                return None
        try:
            require_supported(place)
        except UnsupportedCountryError as exc:
            self.error(
                f"{path}.country",
                str(exc),
                "only United States residences can be simulated.",
                "unsupported_country",
            )
            return None
        return place

    def _situs_items(self):
        """``(path, item, the country it is in when it names none)`` for every item that takes ``country`` / ``currency``: the
        owner's first residence's, or that of an account of a country's own kind."""
        owners = {p.id: self.first_country(p) for p in self.spec.people}
        for i, p in enumerate(self.spec.people):
            for collection in ("jobs", "accounts", "debts", "housing", "insurance"):
                for k, item in enumerate(getattr(p, collection)):
                    if type(item).__name__ in s.SITUS_MODELS:
                        yield f"people[{i}].{collection}[{k}]", item, fragments.account_country(item) or owners[p.id]
        for i, event in enumerate(self.spec.events):
            for name in ("account", "home", "new_job", "rental"):
                item = getattr(event, name, None)
                if item is not None and type(item).__name__ in s.SITUS_MODELS:
                    first = owners.get(getattr(event, "person", None), self.default_country)
                    yield f"events[{i}].{name}", item, fragments.account_country(item) or first

    def check_situs(self) -> None:
        """An item's ``country`` must be a simulated country, its ``currency`` a known one, and a kind not marked
        ``foreign_currency_ok`` must use its country's currency. An item without ``country`` is checked
        against its owner's first residence country (one added later by an event follows the residence then)."""
        for path, item, owner_country in self._situs_items():
            country = owner_country
            if item.country is not None:
                country = self.check_place(item.country, {}, path)
                if country is None:
                    continue
                whose = fragments.account_country(item)
                if whose not in (None, country):
                    self.error(
                        f"{path}.country",
                        f"a {item.kind} is an account of {get_country(whose).name} ({whose}), not of "
                        f"{get_country(country).name} ({country}).",
                        f"leave country out, or use a kind of {country}'s (see Countries in docs/household-spec.md).",
                        "account_kind_country",
                    )
                    continue
            if item.currency is None:
                continue
            try:
                get_currency(item.currency)
            except UnknownCurrencyError as exc:
                self.error(
                    f"{path}.currency",
                    str(exc),
                    f"use one of {[c.code for c in known_currencies()]} (ISO 4217), or leave it out for the "
                    "country's currency.",
                    "unknown_currency",
                )
                continue
            used = get_country(country).currency.code
            if item.currency != used and not getattr(type(item), "FOREIGN_CURRENCY_OK", False):
                self.error(
                    f"{path}.currency",
                    f"{item.currency} is not the currency of {get_country(country).name} ({country}), which uses "
                    f"{used}; a {item.kind if hasattr(item, 'kind') else type(item).__name__} must be held in its "
                    "country's currency.",
                    f"use {used}, or leave currency out. Only bank, brokerage and fixed-income accounts may hold "
                    "another currency.",
                    "currency_mismatch",
                )

    def check_registered_accounts(self) -> None:
        """A registered account's ``kind`` must be one of its ``country``'s kinds, and its ``currency`` one the kind may
        hold. An unknown country is :meth:`check_situs`' ``unknown_country``."""
        from ..account.rules import UnknownAccountKindError, kind_for

        for path, item, _owner in self._situs_items():
            if not isinstance(item, s.RegisteredAccount):
                continue
            try:
                get_country(item.country)
            except UnknownCountryError:
                continue
            try:
                kind = kind_for(item.country, item.kind)
            except UnknownAccountKindError as exc:
                self.error(
                    f"{path}.kind",
                    str(exc),
                    "use a kind of the account's country (see Countries in docs/household-spec.md), or the country "
                    "whose kind it is.",
                    "unknown_account_kind",
                )
                continue
            allowed = kind.currencies()
            if item.currency is not None and item.currency not in allowed:
                self.error(
                    f"{path}.currency",
                    f"a {kind.code} account ({kind.country}) holds {', '.join(allowed)}, not {item.currency}.",
                    f"use {allowed[0]}, or leave currency out.",
                    "currency_not_allowed",
                )

    def check_opening_rooms(self) -> None:
        """A person's accounts that share a contribution room have one ``opening_room``, on any of those they start with. An
        account opened later finds the room there already."""
        from ..account.rules import shared_room

        opened: dict[tuple, str] = {}
        given: dict[tuple, float] = {}
        for path, owner, account, _ in sorted(self._accounts_entered(), key=lambda entry: entry[3]):
            room = shared_room(account.country, account.kind) if isinstance(account, s.RegisteredAccount) else None
            if room is None:
                continue
            key, figure = (owner, *room), account.opening_room
            later = path.startswith("events[")
            if figure is not None and later and key in opened:
                self.warn(
                    f"{path}.opening_room",
                    f"the room is shared with {opened[key]}, which is there first: this figure is not used.",
                    f"give the room of the first year on {opened[key]}, and leave it out here.",
                    "opening_room_not_used",
                )
            elif figure is not None and given.setdefault(key, figure) != figure:
                self.error(
                    f"{path}.opening_room",
                    f"{figure:,.0f} here and {given[key]:,.0f} on another account of the same owner, which share one room.",
                    "give the owner's whole room on one of the accounts.",
                    "opening_room_conflict",
                )
            opened.setdefault(key, path)

    def _taxing_countries(self, index: int) -> set[str]:
        """The countries whose tax systems may tax ``people[index]`` during the run: their residences (the start, dated
        entries and every move event, which moves a spouse along) and the citizenships whose country taxes citizens
        abroad."""
        p = self.spec.people[index]
        countries = {place.country for place in self.residences(p)}
        for event in self.spec.events:
            destination = self.move_country(event) if isinstance(event, s.MoveEvent) else None
            if destination is not None:
                countries.add(destination)
        for entry in p.citizenship or ():
            code = entry if isinstance(entry, str) else entry.country
            if _taxes_citizens_abroad(code):
                countries.add(code)
        return countries

    def check_foreign_accounts(self) -> None:
        """Warn ``foreign_account_default_treatment`` once per account kind and tax system when a system that may
        tax the owner treats the kind by its foreign-account default (no rule of its own and no treaty recognition:
        growth taxed each year, withdrawals free)."""
        from ..account.rules import UnknownAccountKindError, kind_for

        warned: set[tuple[str, str]] = set()
        taxing: dict[int, set[str]] = {}
        for path, item, _owner in self._situs_items():
            if not isinstance(item, s.RegisteredAccount):
                continue
            match = re.match(r"people\[(\d+)\]", path)
            if match is None:
                continue
            index = int(match.group(1))
            try:
                kind = kind_for(item.country, item.kind)
            except (UnknownAccountKindError, UnknownCountryError):
                continue
            if index not in taxing:
                taxing[index] = self._taxing_countries(index)
            for country in sorted(taxing[index]):
                if country == kind.country or (country, kind.code) in warned:
                    continue
                try:
                    system = get_country(country).tax_system
                except UnknownCountryError:
                    continue
                source = getattr(system, "treatment_source", None)
                if source is None or source(kind, None, self.start) != "default":
                    continue
                warned.add((country, kind.code))
                self.warn(
                    path,
                    f"{get_country(country).name} ({country}) has no rule for a {kind.code} account and no treaty "
                    f"recognizes it: its default taxes the account's growth every year and its withdrawals not at all.",
                    "check how that country taxes the account; a treaty election or the country's rule may defer it.",
                    "foreign_account_default_treatment",
                )

    def _economy_coverage(self) -> tuple[str | None, set[str], set[str]]:
        """``(reporting currency, currencies with economy series, configured FX pairs)``, from the config plus
        ``meta.scenario``'s economy block. The reporting currency is None when its code is invalid (reported
        by :meth:`check_countries`)."""
        meta = self.spec.meta
        try:
            if meta.reporting_currency is not None:
                reporting: str | None = get_currency(meta.reporting_currency).code
            else:
                reporting = get_country(meta.default_country or default_country()).currency.code
        except (UnknownCurrencyError, UnknownCountryError):
            reporting = None
        economy = self.config.base.economy
        currencies = set(economy.currencies)
        pairs = set(economy.fx.pairs)
        declared = self.spec.economy
        if declared is not None:
            currencies |= set(declared.currencies or {})
            pairs |= set((declared.fx.pairs or {}) if declared.fx is not None else {})
        if meta.scenario is not None:
            from ..config.scenarios import get_scenario

            try:
                block = (get_scenario(meta.scenario) or {}).get("economy") or {}
            except (KeyError, FileNotFoundError):
                block = {}
            currencies |= set(block.get("currencies") or {})
            pairs |= set((block.get("fx") or {}).get("pairs") or {})
        if reporting is not None:
            currencies.add(reporting)
        return reporting, currencies, pairs

    def check_economy_blocks(self) -> None:
        """``economy.currencies`` keys are known currencies other than the reporting one (whose series are the
        top-level ones), and ``economy.fx.pairs`` keys are ``BASE/QUOTE`` pairs of two known currencies, each
        listed once."""
        economy = self.spec.economy
        if economy is None:
            return
        reporting = self._economy_coverage()[0]
        for code in economy.currencies or {}:
            path = f"economy.currencies.{code}"
            try:
                get_currency(code)
            except UnknownCurrencyError as exc:
                self.error(
                    path,
                    str(exc),
                    f"use one of {[c.code for c in known_currencies()]} (ISO 4217).",
                    "unknown_currency",
                )
                continue
            if code == reporting:
                self.error(
                    path,
                    f"{code} is the reporting currency: its series are economy's top-level fields.",
                    "move these fields to the top of economy (inflation_pct, equity_return_pct, ...).",
                    "reporting_currency_block",
                )
        pairs = (economy.fx.pairs or {}) if economy.fx is not None else {}
        for key in pairs:
            path = f"economy.fx.pairs.{key}"
            parts = key.split("/")
            if len(parts) != 2:
                self.error(path, f"fx pair {key!r} is not 'BASE/QUOTE'.", "write it as 'USD/CAD'.", "invalid_fx_pair")
                continue
            unknown = []
            for code in parts:
                try:
                    get_currency(code)
                except UnknownCurrencyError:
                    unknown.append(code)
            if unknown:
                self.error(
                    path,
                    f"fx pair {key!r} names an unknown currency ({', '.join(unknown)}).",
                    f"use currencies from {[c.code for c in known_currencies()]} (ISO 4217).",
                    "unknown_currency",
                )
            elif parts[0] == parts[1]:
                self.error(
                    path,
                    f"fx pair {key!r} converts a currency to itself (that rate is always 1).",
                    "remove it.",
                    "invalid_fx_pair",
                )
            elif f"{parts[1]}/{parts[0]}" in pairs:
                self.error(
                    path,
                    f"fx pairs {key!r} and its inverse are both listed.",
                    "list one: the other is 1/rate.",
                    "invalid_fx_pair",
                )

    def check_correlations(self) -> None:
        """Each currency's equity, bond and inflation correlations must fit together (``impossible_correlations``, an
        error: the config refuses the set): the config's values, with the scenario's and then the spec's in their
        place. A set the scenario already makes impossible is reported at ``meta.scenario``."""
        base, scenario = self.config.base.economy, self._scenario_economy()
        blocks: list[tuple[CurrencyEconomyConfig, dict, s.Economy | s.CurrencyEconomy | None, str]]
        blocks = [(base, scenario, self.spec.economy, "economy")]
        overlays = scenario.get("currencies") or {}
        own = (self.spec.economy.currencies if self.spec.economy is not None else None) or {}
        for code in dict.fromkeys((*base.currencies, *overlays, *own)):
            current = base.currencies.get(code) or CurrencyEconomyConfig()
            blocks.append((current, overlays.get(code) or {}, own.get(code), f"economy.currencies.{code}"))
        for current, overlay, declared, path in blocks:
            values = {name: getattr(current.stochastic, name) for name in CORRELATION_NAMES}
            stated = declared.stochastic if declared is not None else None
            for where, changes in (
                ("meta.scenario", overlay.get("stochastic") or {}),
                (f"{path}.stochastic", stated.model_dump(exclude_none=True) if stated is not None else {}),
            ):
                changed = {name: changes[name] for name in CORRELATION_NAMES if name in changes}
                if not changed:
                    continue
                if not all(isinstance(value, (int, float)) and -1 <= value <= 1 for value in changed.values()):
                    break  # out of range in a scenario file: the config refuses it
                values.update(changed)
                problem = correlation_problem(
                    list(values.values()), packaged=StochasticEconomyConfig.packaged_correlations()
                )
                if problem is not None:
                    self.error(where, problem.message, problem.fix, "impossible_correlations")
                    break

    def _scenario_economy(self) -> dict[str, Any]:
        """The ``economy`` block of ``meta.scenario`` (empty without a scenario, or for an unknown one, which
        another check reports)."""
        if self.spec.meta.scenario is None:
            return {}
        from ..config.scenarios import get_scenario

        try:
            return (get_scenario(self.spec.meta.scenario) or {}).get("economy") or {}
        except (KeyError, FileNotFoundError):
            return {}

    def _held_currency(self, item: Any, owner_country: str) -> str | None:
        """The currency ``item`` holds its money in, or None for an unknown one (reported by :meth:`check_situs`)."""
        try:
            return get_currency(item.currency or get_country(item.country or owner_country).currency.code).code
        except (UnknownCurrencyError, UnknownCountryError):
            return None

    def _cash_yield(self, code: str) -> float | None:
        """The yearly cash yield (percent) the run configures for ``code``: the config's, with the scenario's and then
        the spec's in its place (``stochastic.cash_yield_mean`` in stochastic mode; a path's years are left out). None
        when the economy has no series for ``code``."""
        from .builder import economy_overrides

        reporting, currencies, _ = self._economy_coverage()
        layers = [self.config.base.economy.model_dump(), self._scenario_economy(), economy_overrides(self.spec.economy)]
        if reporting is not None and code != reporting:
            if code not in currencies:
                return None
            blocks = [(layer.get("currencies") or {}).get(code) or {} for layer in layers]
            layers = [CurrencyEconomyConfig().model_dump(), *blocks]
        mode = [layer["mode"] for layer in layers if "mode" in layer][-1]
        if mode == "stochastic":
            layers = [layer.get("stochastic") or {} for layer in layers]
        name = "cash_yield_mean" if mode == "stochastic" else "cash_yield"
        return float([layer[name] for layer in layers if name in layer][-1])

    def check_bank_yields(self) -> None:
        """Warn about a bank account that follows the economy in a currency the economy has no series for: it earns
        nothing (``missing_cash_yield``). An investment account in that position is an error, since its growth has no
        such neutral value."""
        for path, item, owner_country in self._situs_items():
            if not isinstance(item, s.BankAccount) or item.interest_pct != "economy":
                continue
            held = self._held_currency(item, owner_country)
            if held is None or self._cash_yield(held) is not None:
                continue
            self.warn(
                f"{path}.interest_pct",
                f"{item.company} {item.type} is in {held} and follows the economy's cash yield, but the economy has no "
                f"series for {held}, so the account earns nothing.",
                f"add economy.currencies.{held} with a cash_yield_pct, or give the account an interest_pct (0 for one "
                "that pays nothing).",
                "missing_cash_yield",
            )

    def check_fixed_income_series(self) -> None:
        """Warn about a bond fund or an I bond in a currency the economy has no series for: the fund earns no more than
        its distribution yield, the I bond no more than its fixed rate (``missing_fixed_income_series``)."""
        earns = {
            "bond_fund": ("bond return", "bond_return_pct", "its distribution yield"),
            "i_bond": ("inflation", "inflation_pct", "its fixed rate"),
        }
        for path, item, owner_country in self._situs_items():
            if not isinstance(item, s.FixedIncomeAccount) or item.instrument not in earns:
                continue
            held = self._held_currency(item, owner_country)
            if held is None or held in self._economy_coverage()[1]:
                continue
            series, field, alone = earns[item.instrument]
            self.warn(
                path,
                f"{item.name or item.instrument} is in {held} and follows the economy's {series}, but the economy has no "
                f"series for {held}, so it earns only {alone}.",
                f"add economy.currencies.{held} with {field}.",
                "missing_fixed_income_series",
            )

    def _accounts_entered(self) -> list[tuple[str, str, Any, tuple[int, int]]]:
        """Every account with its path, its owner's id and the month it enters the run in: the first simulated month, or that
        of its ``add_account`` event."""
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        entered: list[tuple[str, str, Any, tuple[int, int]]] = [
            (f"people[{i}].accounts[{k}]", p.id, account, (self.start, self.start_month))
            for i, p in enumerate(self.spec.people)
            for k, account in enumerate(p.accounts)
        ]
        for i, event in enumerate(self.spec.events):
            year = self.resolve(event.at, event.person, by_id) if isinstance(event, s.AddAccountEvent) else None
            if year is not None:
                first = self.start_month if year == self.start else 1
                month = self.event_month(event, by_id) or first
                added = cast(s.AddAccountEvent, event)
                entered.append((f"events[{i}].account", added.person, added.account, (year, month)))
        return entered

    def accounts_of(self, person: s.Person) -> list[tuple[str, Any, tuple[int, int]]]:
        """``person``'s accounts of :meth:`_accounts_entered`: the path, the account and the month it enters the run in."""
        return [(path, account, month) for path, pid, account, month in self._accounts_entered() if pid == person.id]

    def check_acquired(self) -> None:
        """What an account holds was acquired by the month the account enters the run in: the first simulated month, or
        its event's (``acquired_after_start``)."""
        from ..account.brokerage import acquisition_date
        from ..model import parse_year_month

        for path, _, account, now in self._accounts_entered():
            dates = []
            if isinstance(account, s.BrokerageAccount):
                for k, lot in enumerate(account.lots or ()):
                    if lot.acquired_year is not None or lot.acquired_month is not None:
                        acquired = acquisition_date(lot.acquired_year, lot.acquired_month, now)
                        dates.append((f"{path}.lots[{k}]", "the lot was acquired", acquired))
            elif isinstance(account, s.FixedIncomeAccount) and account.purchased is not None:
                year, month = parse_year_month(account.purchased)
                dates.append((f"{path}.purchased", "the holding was purchased", (year, month)))
            for where, what, acquired in dates:
                if acquired > now:
                    self.error(
                        where,
                        f"{what} in {acquired[0]}-{acquired[1]:02d}, after it enters the run in {now[0]}-{now[1]:02d}.",
                        "correct the date, or buy it later: a contribution plan, or an add_account event.",
                        "acquired_after_start",
                    )

    def check_markets(self) -> None:
        """An asset class that names a market (``equity:US``) needs a registered country; when the
        account follows the economy, that country's currency needs economy series and, when it is not the
        account's currency, an exchange rate to it."""
        coverage = None
        for path, item, owner_country in self._situs_items():
            keys = [(f"{path}.allocation_pct", key) for key in (getattr(item, "allocation_pct", None) or {})]
            if isinstance(item, s.Trust):
                keys.append((f"{path}.asset_class", item.asset_class))
            if not keys and (getattr(item, "allocation_pct", "") is None or isinstance(item, s.DonorAdvisedFund)):
                keys.append((f"{path}.growth_pct", "equity"))  # no allocation: the home market's equity return
            home_checked = False
            for key_path, key in keys:
                _, _, market = key.partition(":")
                if not market:
                    # A class alone is the home market of the account's currency, which then needs its series.
                    if home_checked or getattr(item, "growth_pct", "economy") != "economy":
                        continue
                    home_checked = True
                    try:
                        held = item.currency or get_country(item.country or owner_country).currency.code
                    except UnknownCountryError:
                        continue  # reported by check_situs
                    if coverage is None:
                        coverage = self._economy_coverage()
                    reporting, currencies, _ = coverage
                    if held not in currencies:
                        self.error(
                            key_path,
                            f"{key!r} is the home market of the account's currency, {held}, but the economy has no "
                            f"series for {held}.",
                            f"add economy.currencies.{held} (the top-level series are "
                            f"{reporting or 'the reporting currency'}'s), or name a market ('{key}:US').",
                            "missing_market_series",
                        )
                    continue
                try:
                    country = get_country(market)
                except UnknownCountryError as exc:
                    self.error(
                        key_path,
                        f"{key!r} names an unknown market: {exc}",
                        f"after the colon use one of {[c.code for c in known_countries()]} (ISO 3166-1 alpha-2), "
                        "or give the class alone for the home market of the account's currency.",
                        "unknown_market",
                    )
                    continue
                if getattr(item, "growth_pct", "economy") != "economy":
                    continue
                if coverage is None:
                    coverage = self._economy_coverage()
                reporting, currencies, pairs = coverage
                code = country.currency.code
                if code not in currencies:
                    self.error(
                        key_path,
                        f"{key!r} is {country.name}'s market, but the economy has no series for {code}.",
                        f"add economy.currencies.{code} to the config or scenario (the top-level series are "
                        f"{reporting or 'the reporting currency'}'s), or use another market.",
                        "missing_market_series",
                    )
                try:
                    held = item.currency or get_country(item.country or owner_country).currency.code
                except UnknownCountryError:
                    continue  # reported by check_situs
                missing = _unconverted(code, held, pairs, reporting)
                if missing:
                    self.missing_pairs.update(missing)
                    self.error(
                        key_path,
                        f"{key!r} is in {code}, the account in {held}, and no exchange rate converts the two, "
                        f"directly or through the reporting currency.",
                        f"add economy.fx.pairs['{held}/{code}'] to the config or scenario.",
                        "missing_fx_pair",
                    )

    def _currencies_in_use(self) -> "tuple[dict[str, str], dict[str, str]]":
        """``(currency -> first path, country -> first path)`` of what the household involves: each person's
        residences, move destinations and the citizenships whose country taxes citizens abroad, and each situs item's
        country and currency. Unknown codes are left out (other checks report them)."""
        currencies: dict[str, str] = {}
        countries: dict[str, str] = {}

        def add(country: str | None, path: str, currency: str | None = None) -> None:
            try:
                code = get_country(country or self.default_country).code
                held = get_currency(currency).code if currency is not None else get_country(code).currency.code
            except (UnknownCountryError, UnknownCurrencyError):
                return
            countries.setdefault(code, path)
            currencies.setdefault(held, path)

        for i, p in enumerate(self.spec.people):
            for place in self.residences(p):
                add(place.country, place.path(i))
            for k, entry in enumerate(p.citizenship or ()):
                # A citizenship involves its country only when that country taxes its citizens abroad.
                code = entry if isinstance(entry, str) else entry.country
                if _taxes_citizens_abroad(code):
                    add(code, f"people[{i}].citizenship[{k}]")
        for i, event in enumerate(self.spec.events):
            destination = self.move_country(event) if isinstance(event, s.MoveEvent) else None
            if destination is not None:
                add(destination, f"events[{i}]")
        for path, item, owner_country in self._situs_items():
            add(item.country or owner_country, path, item.currency)
        return currencies, countries

    def _projected_past(self, country: str) -> int | None:
        """The last published year of ``country``'s tax table when the run goes past it and the table is then
        projected by inflation (None when it is not, or the country has no config)."""
        from ..config.config_set import ConfigSet, MissingCountryConfigError

        try:
            config = ConfigSet(self.config).country(country)
        except MissingCountryConfigError:
            return None
        model = config.model if isinstance(config, FinancialConfig) else config
        published, indexes = model.published_years(), model.indexes_unpublished_years()
        if not indexes or not published or self.end <= published[-1]:
            return None
        return published[-1]

    def check_currency_coverage(self) -> None:
        """Every currency the household involves (:meth:`_currencies_in_use`) needs a direct exchange rate to the
        reporting currency (``missing_fx_pair``): the model converts every balance, flow and tax into it, and converts
        two other currencies with no pair of their own through it. A country whose tax table the run projects past its
        last published year needs its currency's economy series unless that is the reporting currency
        (``missing_currency_series``)."""
        reporting, series, pairs = self._economy_coverage()
        if reporting is None:
            return
        currencies, countries = self._currencies_in_use()
        for code, path in currencies.items():
            if code == reporting or frozenset((code, reporting)) in self.missing_pairs:
                continue
            if f"{code}/{reporting}" not in pairs and f"{reporting}/{code}" not in pairs:
                self.missing_pairs.add(frozenset((code, reporting)))
                self.error(
                    path,
                    f"the household involves {code} (first here), but no exchange rate converts {code} to the "
                    f"reporting currency, {reporting}: the model converts every balance, flow and tax into "
                    f"{reporting}, and converts other currencies to each other through it.",
                    f"add economy.fx.pairs['{code}/{reporting}'] to the spec, config or scenario, or set "
                    "meta.reporting_currency.",
                    "missing_fx_pair",
                )
        for country, path in countries.items():
            pack = get_country(country)
            code = pack.currency.code
            if code == reporting or code in series:
                continue
            last = self._projected_past(country)
            if last is None:
                continue
            self.error(
                path,
                f"the {pack.name} ({country}) tax table ends in {last}; the run projects it to {self.end} with {code} "
                f"inflation, but the economy has no series for {code}.",
                f"add economy.currencies.{code} to the spec, config or scenario (the top-level series are "
                f"{reporting}'s), or end the run in {last}.",
                "missing_currency_series",
            )
        for key, code, path in self._fx_equity_correlations():
            if code in series:
                continue
            self.error(
                path,
                f"the stochastic exchange rate {key} is correlated with {code} equity returns, but the economy has no "
                f"series for {code}.",
                f"add economy.currencies.{code} to the spec, config or scenario, or drop {code} from "
                "equity_correlation.",
                "missing_currency_series",
            )

    def _fx_pairs(self) -> "dict[str, tuple[str | None, dict[str, float], str]]":
        """Each FX pair the run configures, ``{key: (mode, equity_correlation, path)}``: the config's pairs, then the
        scenario's and the spec's (each replacing a pair of the same name). ``path`` is where it is set
        (``economy.fx``, ``meta.scenario`` or the spec's ``economy.fx.pairs['BASE/QUOTE']``)."""
        found: dict[str, tuple[str | None, dict[str, float], str]] = {}
        for key, pair in self.config.base.economy.fx.pairs.items():
            found[key] = (pair.mode, dict(pair.equity_correlation or {}), "economy.fx")
        meta = self.spec.meta
        if meta.scenario is not None:
            from ..config.scenarios import get_scenario

            try:
                block = (get_scenario(meta.scenario) or {}).get("economy") or {}
            except (KeyError, FileNotFoundError):
                block = {}
            for key, pair in ((block.get("fx") or {}).get("pairs") or {}).items():
                found[key] = (pair.get("mode"), dict(pair.get("equity_correlation") or {}), "meta.scenario")
        declared = self.spec.economy
        if declared is not None and declared.fx is not None:
            for key, pair in (declared.fx.pairs or {}).items():
                correlation = dict(getattr(pair, "equity_correlation", None) or {})
                found[key] = (getattr(pair, "mode", None), correlation, f"economy.fx.pairs[{key!r}]")
        return found

    def _fx_equity_correlations(self) -> "list[tuple[str, str, str]]":
        """``(pair, currency, path)`` for each currency a stochastic FX pair's ``equity_correlation`` names
        (:meth:`_fx_pairs`)."""
        return [
            (key, code, f"{path}.equity_correlation" if path.startswith("economy.fx.pairs") else path)
            for key, (mode, correlation, path) in self._fx_pairs().items()
            if mode == "stochastic"
            for code in correlation
        ]

    def check_fx_series(self) -> None:
        """A ``realized`` pair needs a packaged history (``missing_fx_history``, an error: the run would raise when it
        first reads the pair)."""
        from ..fx import realized_fx

        for key, (mode, _, path) in self._fx_pairs().items():
            parts = key.split("/")
            if mode != "realized" or len(parts) != 2 or parts[0] == parts[1]:
                continue  # a malformed key is reported by check_economy_blocks
            try:
                found = realized_fx(*parts)
            except ValueError as exc:
                self.error(path, str(exc), "keep the pair's history in one place.", "missing_fx_history")
                continue
            if found is None:
                self.error(
                    path,
                    f"fx pair {key} is in realized mode, but no packaged history has it (neither "
                    "config/data/realized_fx.yaml nor a country pack's realized_fx).",
                    "use mode 'fixed', 'path' or 'stochastic', or add the pair's history to a country pack's "
                    "realized_fx.",
                    "missing_fx_history",
                )

    def check_residence(self) -> None:
        countries: set[str] = set()
        for i, p in enumerate(self.spec.people):
            path = f"people[{i}]"
            for k, home in enumerate(p.residency or ()):  # (one that ends before the run is checked too)
                self.check_place(home.country, fragments.region_values(home), f"{path}.residency[{k}]")
            known = {country.code for country in known_countries()}
            countries |= {place.country for place in self.residences(p) if place.country in known}
            for k, entry in enumerate(p.citizenship or ()):
                code = entry if isinstance(entry, str) else entry.country
                try:
                    get_country(code)
                except UnknownCountryError as exc:
                    fix = f"use one of {[c.code for c in known_countries()]} (ISO 3166-1 alpha-2)."
                    self.error(f"{path}.citizenship[{k}]", str(exc), fix, "unknown_country")
                    continue
                countries.add(code)
        for i, event in enumerate(self.spec.events):
            if isinstance(event, s.MoveEvent):
                regions = fragments.region_values(event)
                if event.country is not None or regions:
                    countries.add(self.check_place(event.country, regions, f"events[{i}]") or self.default_country)
        if len(countries) > 1:
            for i, p in enumerate(self.spec.people):
                if p.citizenship is None:
                    first = self.first_country(p)
                    self.warn(
                        f"people[{i}].citizenship",
                        f"{p.name} has no citizenship: the household involves {', '.join(sorted(countries))}, so "
                        f"{p.name} is taken to be a citizen of {first} only.",
                        "list the person's citizenships (citizenship: [US], or {country, kind, from} entries).",
                        "citizenship_unspecified",
                    )
        self.check_spouse_countries()
        self.check_moves()

    def check_tax_elections(self) -> None:
        """Each election is a person's of the household, and a person makes one at most once for a tax year."""
        for i, made in enumerate(self.spec.tax_elections):
            path = f"tax_elections[{i}]"
            if made.person not in self.people:
                self.error(f"{path}.person", f"unknown person {made.person!r}", code="unknown_reference")
                continue
            for k, other in enumerate(self.spec.tax_elections[:i]):
                if (
                    (other.person, other.election) == (made.person, made.election)
                    and (other.until is None or made.from_ is None or made.from_ <= other.until)
                    and (made.until is None or other.from_ is None or other.from_ <= made.until)
                ):
                    self.error(
                        path,
                        f"{made.person} already makes the {made.election} election for some of these years "
                        f"(tax_elections[{k}]).",
                        "end the earlier one with 'until', or start this one after it.",
                        "duplicate_election",
                    )
                    break

    def check_moves(self) -> None:
        """A move between countries: warn ``spending_converted_on_move`` for each budget converted into
        the new currency, error when nothing converts it (``missing_fx_pair``) or grows it after the move
        (``missing_spending_series``), and error on ``new_spending`` given to a move that does not change the country
        (``new_spending_without_country_change``). A move into an unregistered country is ``check_place``'s
        ``unknown_country`` (``unsupported_country`` for a registered country the engine cannot simulate)."""
        known = {c.code for c in known_countries()}
        jobs = [(f"people[{i}].jobs[{k}]", job) for i, p in enumerate(self.spec.people) for k, job in p.wage_jobs]
        jobs += [
            (f"events[{i}].new_job", event.new_job)
            for i, event in enumerate(self.spec.events)
            if isinstance(event, s.ChangeJobEvent) and event.new_job is not None
        ]
        for path, job in jobs:
            for field in ("remote_from", "covered_by_agreement"):
                for k, code in enumerate(getattr(job, field) or ()):
                    if code not in known:
                        self.error(
                            f"{path}.{field}[{k}]",
                            f"unknown country {code!r} in {field}",
                            f"use one of {sorted(known)} (ISO 3166-1 alpha-2).",
                            "unknown_country",
                        )
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        people = {p.id: p for p in self.spec.people}
        # Each person's country, as moves and dated residency entries change it (an entry that changes the country
        # runs the move's steps for that person); and the spouse a move takes along (marriages from the
        # start, or marry events before it).
        country = {p.id: self.first_country(p) for p in self.spec.people}
        spouses: dict[str, str] = {}
        for marriage in self.spec.relationships.marriages:
            if marriage.year is None or marriage.year <= self.start:
                a, b = marriage.spouses
                spouses[a], spouses[b] = b, a
        dated = []
        for i, event in enumerate(self.spec.events):
            index = self._event_index(event, by_id)
            if index is not None and isinstance(event, (s.MoveEvent, s.MarryEvent)):
                dated.append((index, i, event))
        for i, p in enumerate(self.spec.people):
            for place in self.residences(p)[1:]:
                dated.append((place.month, -1, _ResidencyMove(p.id, place.country, place.path(i))))
        coverage = None
        for index, i, event in sorted(dated, key=lambda item: (item[0], item[1])):
            if isinstance(event, s.MarryEvent):
                spouses[event.person], spouses[event.spouse] = event.spouse, event.person
                continue
            if event.person not in people:
                continue
            entry = isinstance(event, _ResidencyMove)
            path = event.path if entry else f"events[{i}]"
            if entry:
                destination = event.country
            else:
                destination = self.move_country(event)
            old = country[event.person]
            if destination is None or destination == old or destination not in known or old not in known:
                if entry:
                    if destination in known:
                        country[event.person] = destination
                    continue
                if event.new_spending is not None and (destination is None or destination == old):
                    self.error(
                        f"events[{i}].new_spending",
                        "new_spending applies only to a move to another country: this move keeps the country, so "
                        "the budget would not change.",
                        "use a change_spending event for a new budget within a country.",
                        "new_spending_without_country_change",
                    )
                continue
            when = f"{index // 12}-{index % 12 + 1:02d}"
            gap = coverage_gap_months(old, destination)
            if gap:
                how = "residency entry" if entry else "move"
                self.warn(
                    path,
                    f"the {how} to {destination} in {when} leaves {gap} month(s) without public health coverage: "
                    f"{get_country(destination).name}'s health system has a waiting period and "
                    f"{get_country(old).name}'s does not cover a resident abroad.",
                    "budget the gap, or buy a bridge plan with the move (Person.move(bridge_coverage=)).",
                    "health_coverage_gap",
                )
            old_code, new_code = get_country(old).currency.code, get_country(destination).currency.code
            # A residency entry is the person's own (spouses apart are spouses_in_different_countries' error).
            movers = [event.person] + ([spouses[event.person]] if event.person in spouses and not entry else [])
            for pid in movers:
                if pid not in people:
                    continue
                country[pid] = destination
                spending = people[pid].spending
                if old_code == new_code or spending is None:
                    continue
                if coverage is None:
                    coverage = self._economy_coverage()
                reporting, currencies, pairs = coverage
                replaced = not entry and pid == event.person and event.new_spending is not None
                how = "residency entry" if entry else "move"
                if not replaced:
                    self.warn(
                        path,
                        f"{people[pid].name}'s spending budget is converted from {old_code} to {new_code} at the "
                        f"{when} exchange rate by the {how} to {destination}, and grows with {new_code} inflation after.",
                        "give the mover's budget in the new currency with a move event's new_spending, or accept the "
                        "conversion.",
                        "spending_converted_on_move",
                    )
                    missing = _unconverted(old_code, new_code, pairs, reporting)
                    if missing:
                        self.missing_pairs.add(frozenset((old_code, new_code)))
                        self.missing_pairs.update(missing)
                        self.error(
                            path,
                            f"the {how} to {destination} converts {people[pid].name}'s spending from {old_code} to "
                            f"{new_code}, but no exchange rate converts the two, directly or through the reporting "
                            "currency.",
                            f"add economy.fx.pairs['{old_code}/{new_code}'] to the config or scenario, or give "
                            "new_spending.",
                            "missing_fx_pair",
                        )
                follows = spending.growth_pct == "economy" or any(
                    line.growth_pct == "economy" for line in (spending.categories or {}).values()
                )
                if follows and new_code not in currencies:
                    self.error(
                        path,
                        f"{people[pid].name}'s spending follows inflation, which is {new_code}'s after the {how} to "
                        f"{destination}, but the economy has no series for {new_code}.",
                        f"add economy.currencies.{new_code} to the config or scenario (the top-level series are "
                        f"{reporting or 'the reporting currency'}'s), or give the spending a fixed growth_pct.",
                        "missing_spending_series",
                    )

    def _residence_countries(self) -> "dict[str, tuple[str, bool]]":
        """Each registered country someone lives in, in the order found: ``(first path, someone there has stochastic
        mortality)``."""
        found: dict[str, tuple[str, bool]] = {}
        known = {c.code for c in known_countries()}

        def add(country: str | None, path: str, stochastic: bool) -> None:
            code = country or self.default_country
            if code not in known:
                return
            first, any_stochastic = found.get(code, (path, False))
            found[code] = (first, any_stochastic or stochastic)

        stochastic = {p.id: p.mortality == "stochastic" for p in self.spec.people}
        for i, p in enumerate(self.spec.people):
            for place in self.residences(p):
                add(place.country, place.path(i), stochastic[p.id])
        for i, event in enumerate(self.spec.events):
            if isinstance(event, s.MoveEvent) and event.country is not None:
                add(event.country, f"events[{i}]", any(stochastic.values()))
        return found

    def check_country_hooks(self) -> None:
        """Warn once per country about a hook it does not define: a residence country with no public
        health model (``no_public_health_model``) or, where someone has stochastic mortality, no mortality table
        (``no_mortality_table``), and a home's country with no property rules (``no_property_rules``)."""
        for country, (path, stochastic) in self._residence_countries().items():
            pack = get_country(country)
            if pack.health_system is None:
                self.warn(
                    path,
                    f"{pack.name} ({country}) has no public health model: nobody living there is covered or charged a "
                    "public health premium, and its out-of-pocket costs and long-term-care program are none.",
                    "model health costs explicitly (healthcare.medical_costs_annual, a health insurance policy), or "
                    "accept the warning.",
                    "no_public_health_model",
                )
            if stochastic and pack.mortality_table is None:
                self.warn(
                    path,
                    f"{pack.name} ({country}) has no mortality table: stochastic mortality never dies while living "
                    "there.",
                    "use mortality: fixed_age with a death_age, or accept the warning.",
                    "no_mortality_table",
                )
        warned: set[str] = set()
        for path, item, owner_country in self._situs_items():
            if not isinstance(item, s.Home):
                continue
            country = item.country or owner_country
            if country in warned or country not in {c.code for c in known_countries()}:
                continue
            warned.add(country)
            pack = get_country(country)
            if pack.property_rules is None:
                self.warn(
                    path,
                    f"{pack.name} ({country}) has no property rules: no mortgage insurance, transfer tax or probate "
                    "is charged on a home there.",
                    "add the costs to the home's closing costs or expenses, or accept the warning.",
                    "no_property_rules",
                )

    def _month(self, year: int, month: int) -> int:
        return year * 12 + month - 1

    def event_date(self, event: s.EventBase) -> tuple[int, int] | None:
        """The year and month ``event`` fires in (None when its timing cannot be resolved)."""
        index = self.month_of(event)
        return None if index is None else (index // 12, index % 12 + 1)

    def _event_index(self, event: s.EventBase, by_id: Mapping[str, s.EventBase]) -> int | None:
        """The month index an event fires in (None when its timing cannot be resolved)."""
        year = self.resolve(event.at, event.person, by_id)
        if year is None:
            return None
        month = self.event_month(event, by_id)
        if month is None:
            month = self.start_month if year == self.start else 1
        return self._month(year, month)

    def check_spouse_countries(self) -> None:
        """Error on married spouses living in different countries in any month (a documented limitation)."""
        start = self._month(self.start, self.start_month)
        end = self._month(self.end, 12)
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        timelines = {p.id: {place.month: place.country for place in self.residences(p)} for p in self.spec.people}
        # Marriages: (path, spouses, first month, month it ends).
        marriages: list[tuple[str, tuple[str, str], int]] = []
        for i, marriage in enumerate(self.spec.relationships.marriages):
            begins = start if marriage.year is None or marriage.year <= self.start else self._month(marriage.year, 1)
            marriages.append((f"relationships.marriages[{i}]", marriage.spouses, begins))
        endings: list[tuple[int, set[str]]] = []
        moves: list[tuple[int, str, str]] = []
        for i, event in enumerate(self.spec.events):
            index = self._event_index(event, by_id)
            if index is None:
                continue
            if isinstance(event, s.MarryEvent):
                marriages.append((f"events[{i}]", (event.person, event.spouse), index))
            elif isinstance(event, s.DivorceEvent):
                endings.append((index, {event.person, event.spouse}))
            elif isinstance(event, s.DieEvent):
                endings.append((index, {event.person}))
            elif isinstance(event, s.MoveEvent):
                destination = self.move_country(event)
                if destination is not None:
                    moves.append((index, event.person, destination))
        spans = []
        for path, (a, b), begins in marriages:
            if a not in timelines or b not in timelines or a == b:
                continue
            ends = min([index for index, who in endings if index > begins and who & {a, b}], default=end + 1)
            spans.append((path, a, b, begins, ends))
        for index, mover, country in sorted(moves, key=lambda item: item[0]):
            if mover not in timelines:
                continue
            timelines[mover][index] = country
            for _, a, b, begins, ends in spans:  # a move takes the spouse along
                if begins <= index < ends and mover in (a, b):
                    timelines[b if mover == a else a][index] = country

        def country_at(pid: str, index: int) -> str:
            current = None
            for when, country in sorted(timelines[pid].items()):
                if when > index:
                    break
                current = country
            return current if current is not None else timelines[pid][min(timelines[pid])]

        for path, a, b, begins, ends in spans:
            for index in range(max(begins, start), min(ends, end + 1)):
                ca, cb = country_at(a, index), country_at(b, index)
                if ca != cb:
                    names = f"{self.people[a].name} and {self.people[b].name}"
                    self.error(
                        path,
                        f"{names} are married but live in different countries from {index // 12}-{index % 12 + 1:02d} "
                        f"({ca} and {cb}). Spouses in different countries are a known limitation of the model, not a "
                        "mistake in the spec: a household's payment and filing units cannot span countries.",
                        "keep married spouses in the same country in every month (a move event moves both "
                        "spouses), or model the spouses as separate households.",
                        "spouses_in_different_countries",
                    )
                    break

    # --- people ---

    def check_people(self) -> None:
        bank_added_later = {
            e.person for e in self.spec.events if isinstance(e, s.AddAccountEvent) and e.account.kind == "bank"
        }
        spouse_at_start = self.start_spouses()
        for i, p in enumerate(self.spec.people):
            path = f"people[{i}]"
            banks = [a for a in p.accounts if a.kind == "bank"]
            spouse = self.people.get(spouse_at_start.get(p.id, ""))
            joint_banks = [
                a
                for a in (spouse.accounts if spouse is not None else [])
                if a.kind == "bank" and a.joint and not a.reserve
            ]
            for where, account, _ in self.accounts_of(p):
                if getattr(account, "joint", False) and p.id not in spouse_at_start:
                    self.error(
                        f"{where}.joint",
                        f"a joint account needs {p.name}'s spouse: a marriage in relationships.marriages in effect at "
                        f"the start ({self.start} or earlier).",
                        "add the marriage, or remove joint and list the account under its owner.",
                        "joint_without_spouse",
                    )
            if joint_banks and any(a.primary for a in joint_banks) and any(a.primary for a in banks):
                self.error(
                    f"{path}.accounts",
                    f"{p.name} has a primary bank account and also shares a primary joint account with their spouse "
                    "(primary for both): income can go to only one.",
                    "mark only one of them primary.",
                )
            # Without banks of their own, a spouse's joint account receives this person's income and pays their bills.
            if not banks and not joint_banks:
                hint = (
                    " (an add_account event opens one later, but income before then is lost)"
                    if p.id in bank_added_later
                    else ""
                )
                self.error(
                    f"{path}.accounts",
                    f"{p.name} has no bank account{hint}; income would go to an untracked cash bucket.",
                    "add {kind: bank, balance: ...} (0 for an account the statements do not show), or, for a married "
                    "couple sharing a joint account, mark the spouse's account joint: true.",
                    "no_bank_account",
                )
            if banks and all(a.reserve for a in banks) and not joint_banks:
                self.error(
                    f"{path}.accounts",
                    f"{p.name}'s only bank accounts are emergency reserves; income needs a spending account.",
                    "add a bank account without reserve: true.",
                    "only_reserve_banks",
                )
            primaries = [a for a in banks if a.primary]
            if len(primaries) > 1:
                self.error(
                    f"{path}.accounts", f"{p.name} has {len(primaries)} primary bank accounts.", "mark only one."
                )
            elif len(banks) > 1 and not primaries:
                self.warn(
                    f"{path}.accounts",
                    f"{p.name} has {len(banks)} bank accounts and none is primary; income goes to the first in "
                    "canonical order.",
                    "set primary: true on the account that receives income.",
                    "no_primary_bank",
                )
            for j, bank in enumerate(p.accounts):
                if bank.kind == "bank" and (_BOND_LIKE.search(bank.company) or _BOND_LIKE.search(bank.type)):
                    self.warn(
                        f"{path}.accounts[{j}]",
                        f"bank account '{bank.company} {bank.type}' looks like a stand-in for bonds/CDs/Treasuries; "
                        "it is spent like checking, and its interest is taxed as ordinary bank interest "
                        "(no state exemption for Treasuries, no deferral for I bonds).",
                        "use kind: fixed_income (a CD, Treasury, I bond or bond fund), or reserve: true for an emergency "
                        "fund.",
                        "bonds_as_bank",
                    )
            if p.wage_jobs and p.retirement_age < p.age:
                self.error(
                    f"{path}.retirement_age",
                    f"retirement_age {p.retirement_age:g} is below age {p.age}; every job stops in the first year.",
                    "raise retirement_age, or remove the jobs of a person who is already retired.",
                    "retirement_before_age",
                )
            self.at("person:retirement_age", i, p, path)
            if p.spending is None:
                spouses = {
                    q for m in self.spec.relationships.marriages if p.id in m.spouses for q in m.spouses if q != p.id
                }
                if not any(q in self.people and self.people[q].spending is not None for q in spouses):
                    self.error(
                        f"{path}.spending",
                        f"{p.name} has no spending and no spouse whose spending holds the household budget.",
                        "add spending: {amount_annual: ..., growth_pct: economy} (the household's living spending; "
                        "a married couple may put the whole budget on one spouse).",
                        "missing_spending",
                    )
            elif p.spending.growth_pct == 0:
                self.warn(
                    f"{path}.spending.growth_pct",
                    "spending grows 0%/yr (the core default), so it shrinks in real terms.",
                    "set growth_pct: economy (follows inflation) or a percentage.",
                    "zero_growth",
                )
            for j, job in p.wage_jobs:
                if job.raise_pct == 0:
                    self.warn(
                        f"{path}.jobs[{j}].raise_pct",
                        f"salary at {job.company} never rises (0%/yr, the core default).",
                        "set raise_pct: economy (follows wage growth) or a percentage.",
                        "zero_growth",
                    )
            by_id = {e.id: e for e in self.spec.events if e.id is not None}
            new_jobs = [
                (f"events[{k}].new_job", e.new_job, self._event_index(e, by_id))
                for k, e in enumerate(self.spec.events)
                if isinstance(e, s.ChangeJobEvent) and e.person == p.id and e.new_job is not None
            ]
            opening = self._month(self.start, self.start_month)
            for where, job, entered in [
                *((f"{path}.jobs[{j}]", job, opening) for j, job in p.wage_jobs),
                *new_jobs,
            ]:
                self.check_order_of_dates(where, "end_year", job.start_year, job.end_year)
                if entered is not None and entered <= self._month(self.end, 12):
                    self.check_grants(job, where, entered)
                    self.check_stock_purchases(job, where, job.country or self.country_in(p, entered))
            job_ids = {job.id for job in (*p.jobs, *(new for _, new, _ in new_jobs)) if job.id is not None}
            child_ids = {c.id for c in p.children if c.id is not None}
            for where, account, entered in self.accounts_of(p):
                self.check_account_refs(account, where, job_ids, child_ids)
                self.check_account_rules(account, where, entered)
            self.check_policies(p, path)
            self.at("person:policies", i, p, path)
            for j, item in enumerate(p.housing):
                if isinstance(item, s.Home):
                    self.check_bought_before(item, f"{path}.housing[{j}]")
                if isinstance(item, s.Rental) and "rent_growth_pct" not in item.model_fields_set:
                    self.warn(
                        f"{path}.housing[{j}].rent_growth_pct",
                        "rent grows 5%/yr by default (the core default), well above typical inflation.",
                        "set rent_growth_pct explicitly (or 'economy').",
                        "default_rent_growth",
                    )
                if isinstance(item, s.Home) and item.mortgage is not None:
                    self.check_mortgage(
                        item.mortgage, f"{path}.housing[{j}].mortgage", currency=self.item_currency(item, p)
                    )
            home_ids = {h.id for h in p.housing if isinstance(h, s.Home) and h.id is not None}
            for j, debt in enumerate(p.debts):
                if isinstance(debt, s.CarLoan | s.StudentLoan):
                    self.check_loan(debt, f"{path}.debts[{j}]", currency=self.item_currency(debt, p))
                if (
                    isinstance(debt, s.StudentLoan)
                    and debt.repayment_plan == "repayment_assistance_plan"
                    and debt.loan_type in ("private", "unknown")
                ):
                    self.error(
                        f"{path}.debts[{j}].loan_type",
                        f"the Repayment Assistance Plan is for federal loans; loan_type is {debt.loan_type}.",
                        "set loan_type to the federal program on the statement (federal_subsidized, "
                        "federal_unsubsidized or plus), or use repayment_plan: standard.",
                        "rap_needs_federal_loan",
                    )
                country = getattr(debt, "country", None) or self.first_country(p)
                if (
                    isinstance(debt, s.StudentLoan)
                    and debt.repayment_plan == "repayment_assistance_plan"
                    and not _reports_adjusted_income(country)
                ):
                    self.error(
                        f"{path}.debts[{j}].repayment_plan",
                        f"the Repayment Assistance Plan takes a share of the borrower's adjusted income, and the loan is in {country}, whose "
                        "tax system reports none.",
                        "use repayment_plan: standard, or give the country of the lender if it is another.",
                        "rap_needs_adjusted_income",
                    )
                if isinstance(debt, s.HomeEquityLine | s.BridgeLine) and debt.home not in home_ids:
                    self.error(
                        f"{path}.debts[{j}].home",
                        f"unknown home {debt.home!r} (must be one of this person's homes with an id)",
                        code="unknown_reference",
                    )
                if (
                    isinstance(debt, s.BridgeLine)
                    and debt.accrued_through is not None
                    and debt.accrued_through > date(self.start, self.start_month, 1)
                ):
                    self.error(f"{path}.debts[{j}].accrued_through", "Opening accrual cannot extend past the start.")
                if (
                    isinstance(debt, s.BridgeLine)
                    and debt.maturity is not None
                    and debt.maturity < date(self.start, self.start_month, 1)
                ):
                    self.error(f"{path}.debts[{j}].maturity", "The bridge matures before the run starts.")
            for j, policy in enumerate(p.insurance):
                if isinstance(policy, s.LifeInsurance) and policy.beneficiary is not None:
                    self.check_person_ref(policy.beneficiary, f"{path}.insurance[{j}].beneficiary")
                if (
                    isinstance(policy, s.LifeInsurance)
                    and policy.policy == "term"
                    and (policy.cash_value or policy.loan_balance)
                ):
                    self.error(
                        f"{path}.insurance[{j}]",
                        "a term policy has no cash value or policy loan.",
                        "remove cash_value / loan_balance, or set policy: whole.",
                    )
                if (
                    isinstance(policy, s.LifeInsurance)
                    and policy.issue_year is not None
                    and policy.issue_year > self.start
                ):
                    self.error(
                        f"{path}.insurance[{j}].issue_year",
                        f"issue_year {policy.issue_year} is after the start year (a later policy belongs in an event).",
                    )
            self.check_annuities_pensions_and_benefits(i, p, path)

    def check_pension_start(self, pension: s.Pension, p: s.Person, path: str, entered: tuple[int, int]) -> None:
        """A pension's ``payout_start`` against the month the pension enters the run in, the person and the pension's
        other terms."""
        from ..account.pension import Pension
        from ..model import month_index, parse_year_month

        start = pension.payout_start or ""
        first = month_index(*parse_year_month(start))
        age = (first - month_index(*self._birth(p))) / 12
        service = pension.years_of_service
        if pension.lump_sum_option:
            self.error(
                f"{path}.payout_start",
                "payout_start is for a pension that pays monthly, not for a lump sum.",
                "Leave out a lump sum already paid, or use start_age for one to come.",
            )
        elif first > month_index(*entered):
            self.error(
                f"{path}.payout_start",
                f"payout_start {start} is after the start of the run.",
                "For payments that begin later leave payout_start out and use start_age.",
            )
        elif age < 0:
            self.error(f"{path}.payout_start", f"payout_start {start} is before {p.name} was born.")
        elif service is not None and service < pension.vesting_years:
            self.error(
                f"{path}.payout_start",
                "payout_start is for a pension already paying, which is vested.",
                "Set years_of_service to at least vesting_years, or leave payout_start out.",
            )
        elif not Pension.start_age_fits(pension.start_age, age):
            self.error(
                f"{path}.start_age",
                f"start_age {pension.start_age:g} does not fit payout_start {start}, when {p.name} was {int(age)}.",
                "Leave start_age out: payout_start dates the start.",
            )

    def spouse_since(self, p: s.Person) -> tuple | None:
        """When ``p`` first has a spouse in the run, as a :meth:`firing_order`: ``()`` for a marriage in effect at the
        start, None without a marriage. The run skips a wedding with somebody who has died."""
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        found: list[tuple] = []
        for order, _, spouses in self.weddings():
            if p.id in spouses:
                other = spouses[1] if spouses[0] == p.id else spouses[0]
                if not order or not self.dies_by(other, order[:2], by_id):
                    found.append(order)
        return min(found, default=None)

    def check_second_life(self, account: s.Annuity, p: s.Person, path: str, entered: tuple[int, int]) -> None:
        """A joint_and_survivor annuity without a ``joint_annuitant`` pays for the life of the owner's spouse too: the one
        they have when its payments begin or, already in payout, when it enters the run in the month ``entered``
        (``no_joint_annuitant``). A widowed person's contract that has not begun to pay, or that an event opens, then pays
        for one life."""
        if account.payout_type != "joint_and_survivor" or account.joint_annuitant is not None or entered[0] > self.end:
            return
        since = self.spouse_since(p)
        widowed = any(gone.person == p.id for gone in self.spec.relationships.widowed or ())
        begins: tuple[int, int] | None = entered
        opened = next((e for e in self.spec.events if getattr(e, "account", None) is account), None)
        if account.in_payout:
            order = () if opened is None else self.firing_order(opened)
            covered = since == () or (since is not None and order is not None and since < order)
            covered = covered or (widowed and opened is not None)
        elif widowed:
            return
        else:
            age = account.payout_start_age
            if age is None and account.annuity_type == "deferred":
                age = self.config.base.insurance.annuity.default_payout_start_age
            if age is not None:
                year, month = self._birth(p)
                begins = max(entered, (year + age, month))
            elif account.annuity_type != "immediate":
                begins = None  # it stays in accumulation
            covered = since is not None and (begins is None or begins[0] > self.end or since[:2] < begins)
            # (A month's payments come before its events, so an account that an event opens is paid from the next month.)
            covered = covered or (opened is not None and since is not None and since[:2] == begins == entered)
        if covered:
            return
        if since is not None and begins is not None:
            message = (
                f"{p.name} has no spouse yet when it {'enters the run in payout' if account.in_payout else 'starts to pay'}"
                f", in {begins[0]}-{begins[1]:02d}: the marriage is in {since[0]}-{since[1]:02d}."
            )
        elif widowed:
            message = f"{p.name}'s spouse has died: one already in payout then pays for one life."
        else:
            message = f"{p.name} never has a spouse."
        self.error(
            f"{path}.joint_annuitant",
            f"a joint_and_survivor annuity pays for two lives, and {message}",
            "name the joint_annuitant, or set payout_type: life_only.",
            "no_joint_annuitant",
        )

    def check_annuities_pensions_and_benefits(self, index: int, p: s.Person, path: str) -> None:
        """Cross-field checks of annuities in payout and pension rollovers, the country checks at
        ``person:pensions``, then disability."""
        from ..model import parse_year_month

        ira_ids = {pid for pid, a in self._person_accounts(p).items() if a.kind == "traditional_ira"}
        for apath, account, entered in self.accounts_of(p):
            if isinstance(account, s.Annuity):
                self.check_second_life(account, p, apath, entered)
            if isinstance(account, s.Annuity) and account.in_payout:
                if not account.payout_monthly:
                    self.error(f"{apath}.payout_monthly", "an annuity in payout needs its payout_monthly.")
                if account.balance:
                    self.error(f"{apath}.balance", "an annuity in payout has no accumulation balance (set it to 0).")
            if isinstance(account, s.Annuity):
                certain = account.in_payout and account.payout_type == "life_with_period_certain"
                if account.payments_left is not None and not (
                    certain or (account.in_payout and account.payout_type == "lump_sum")
                ):
                    self.error(
                        f"{apath}.payments_left",
                        "payments_left is for a life_with_period_certain or lump_sum annuity in payout.",
                    )
                if account.annuitant_deceased and not certain:
                    self.error(
                        f"{apath}.annuitant_deceased",
                        "annuitant_deceased is for a life_with_period_certain annuity in payout.",
                    )
            if isinstance(account, s.Annuity) and account.payout_start is not None:
                year, month = parse_year_month(account.payout_start)
                if not account.in_payout or account.annuitant_deceased:
                    self.error(
                        f"{apath}.payout_start",
                        "payout_start is for an annuity in payout whose annuitant is alive.",
                        "For payments that begin later use payout_start_age; for an heir, give the basis that is left.",
                    )
                elif (year, month) > entered:
                    self.error(
                        f"{apath}.payout_start",
                        f"payout_start {account.payout_start} is after the start of the run."
                        if entered == (self.start, self.start_month)
                        else f"payout_start {account.payout_start} is after the annuity enters the run.",
                        "For payments that begin later leave in_payout out and use payout_start_age.",
                    )
                elif (year, month) < self._birth(p):
                    self.error(
                        f"{apath}.payout_start",
                        f"payout_start {account.payout_start} is before {p.name} was born.",
                    )
                elif account.purchase_year is not None and account.purchase_year > year:
                    self.error(
                        f"{apath}.purchase_year",
                        f"purchase_year {account.purchase_year} is after payout_start {account.payout_start}.",
                    )
            if isinstance(account, s.Annuity) and account.qualified and account.basis:
                self.error(f"{apath}.basis", "a qualified annuity has no after-tax basis.")
            if isinstance(account, s.Pension) and account.payout_start is not None:
                self.check_pension_start(account, p, apath, entered)
            if isinstance(account, s.Pension) and account.rollover_account is not None:
                if account.rollover_account not in ira_ids:
                    self.error(
                        f"{apath}.rollover_account",
                        f"unknown traditional IRA {account.rollover_account!r} (must be one of this person's "
                        "traditional_ira ids)",
                        code="unknown_reference",
                    )
                if not account.lump_sum_option:
                    self.warn(
                        f"{apath}.rollover_account",
                        "rollover_account is only used with lump_sum_option.",
                        code="unused_field",
                    )
        self.at("person:pensions", index, p, path)
        if any(isinstance(e, s.DisabilityEvent) and e.person == p.id for e in self.spec.events) and not any(
            isinstance(policy, s.DisabilityInsurance) and policy.benefit_pct for policy in p.insurance
        ):
            self.warn(
                f"{path}.insurance",
                f"{p.name} has a disability event but no disability policy with benefit_pct: the jobs stop with "
                "no income replacement.",
                code="no_disability_policy",
            )

    def check_release_in_run(self, release: date, path: str) -> None:
        """Warn when earmarked cash is released after the run ends, so it stays locked to the end."""
        if release.year > self.end:
            self.warn(
                path,
                f"The release date {release.isoformat()} is after the run ends ({self.end}); "
                "the cash stays earmarked through the last simulated month.",
                "Release the cash within the run, or extend meta.end_year.",
                code="release_after_run",
            )

    def check_order_of_dates(self, path: str, field: str, start: Any, end: Any) -> None:
        """``end`` (the value of ``field``) is not before ``start``: each a year or ``YYYY-MM``, a first year from its
        January and a last one through its December."""
        if start is None or end is None:
            return
        first, last = str(start), str(end)
        if last < first[: len(last)]:
            self.error(
                f"{path}.{field}",
                f"{field.removesuffix('_year')} {end} is before the start, {start}.",
                f"set {field} to {start} or later, or leave it out.",
                "end_before_start",
            )

    def check_bought_before(self, home: s.Home, path: str) -> None:
        """A home owned at the start was bought by then (a year alone: by its January)."""
        first = f"{self.start}-{self.start_month:02d}"
        if home.purchase_year is not None and str(home.purchase_year) > first:
            self.error(
                f"{path}.purchase_year",
                f"a home owned at the start ({first}) cannot have been bought in {home.purchase_year}.",
                "correct purchase_year, or buy the home with a buy_home event.",
                "purchase_after_start",
            )

    def check_event_home(self, event: s.BuyHomeEvent, path: str) -> None:
        """The home of a ``buy_home`` event is bought, not inherited, and in the event's month."""
        given, when = event.home.purchase_year, self.event_date(event)
        if given is not None:
            month = None if when is None else f"{when[0]:04d}-{when[1]:02d}"
            where, code = f"{path}.home.purchase_year", "event_home_purchase_year"
            if month is None or str(given) in (month, month[:4]):
                self.warn(where, "the home is bought in the event's month anyway.", "leave purchase_year out.", code)
            else:
                self.error(
                    where,
                    f"the event buys the home in {month}, not in {given}.",
                    "leave purchase_year out, and correct the event's date if the home is bought in another month.",
                    code,
                )
        if event.home.inherited_from is not None:
            self.error(
                f"{path}.home.inherited_from",
                "a home that a buy_home event buys is not inherited.",
                "leave inherited_from out, or list a home inherited before the run in the person's housing.",
                "bought_and_inherited",
            )

    def check_stock_purchases(self, job: s.Job, path: str, country: str) -> None:
        """An employee stock purchase plan's discount is one that the law of the job's ``country`` allows
        (``TaxSystem.stock_purchase_limits``)."""
        try:
            system = get_country(country).tax_system
        except UnknownCountryError:
            return  # (reported by the situs checks)
        limits = None if system is None or job.espp is None else system.stock_purchase_limits(self.start)
        if limits is not None and job.espp.discount_pct > limits.discount_pct:
            self.error(
                f"{path}.espp.discount_pct",
                f"a discount of {job.espp.discount_pct:g}% is more than the {limits.discount_pct:g}% that the law of "
                f"{get_country(country).name} ({country}) lets a stock purchase plan give ({limits.source}).",
                f"correct it: the plan's document gives the discount, at most {limits.discount_pct:g}.",
                "stock_purchase_discount",
            )

    def check_grants(self, job: s.Job, path: str, entered: int) -> None:
        """An existing stock grant with an ``unvested_value`` has shares left to vest when the job enters the run, in the
        month ``entered`` (a month index), and a value they had."""
        plan = job.stock_plan
        now = (entered - 1) // 12  # the last year whose vest, in January, is past
        for k, grant in enumerate((plan.existing_grants if plan is not None else None) or ()):
            if grant.unvested_value is None:
                continue
            left = 100 - sum(grant.vesting_schedule_pct[: max(0, now - grant.grant_year)])
            field = "value" if not grant.value else "unvested_value"
            if not grant.value or not grant.unvested_value or left < 1e-4:
                self.error(
                    f"{path}.stock_plan.existing_grants[{k}].{field}",
                    "the grant has no value at grant to revalue."
                    if not grant.value
                    else "the shares left to vest are worth nothing."
                    if left >= 1e-4
                    else "the grant has vested in full before it enters the run.",
                    "enter the award's value at grant."
                    if not grant.value
                    else "enter what they are worth, or remove the grant when nothing is left to vest.",
                    "grant_without_value",
                )

    def check_account_rules(self, account, path: str, entered: tuple[int, int]) -> None:
        """Account rules: a standalone 401k takes no contributions or match; an allocation sums to 100 and
        needs growth to follow the economy; earmarked cash is released after it is there, in the month ``entered``."""
        if isinstance(account, s.CashReserveAccount):
            release = account.release_on
            if (release.year, release.month) < entered:
                first = entered == (self.start, self.start_month)
                self.error(
                    f"{path}.release_on",
                    "Release date precedes the first simulated month."
                    if first
                    else f"Release date precedes the month the cash is set aside, {entered[0]}-{entered[1]:02d}.",
                )
            self.check_release_in_run(release, f"{path}.release_on")
        if isinstance(account, s.Job401k) and account.job is None:
            if account.pretax_contrib_pct or account.roth_contrib_pct or account.after_tax_contrib_pct:
                self.error(
                    f"{path}.job",
                    "a 401k without a job (an old employer's plan) takes no contributions.",
                    "remove the contribution percentages, or name the job offering the plan.",
                    "standalone_401k_contributions",
                )
            if account.match_tiers:
                self.error(
                    f"{path}.match_tiers",
                    "a 401k without a job has no employer match.",
                    code="standalone_401k_contributions",
                )
        if isinstance(account, (s.InheritedPretaxAccount, s.InheritedRothAccount)):
            self.check_inherited_account(account, path)
        allocation = getattr(account, "allocation_pct", None)
        if allocation is not None:
            total = sum(allocation.values())
            if abs(total - 100) > 1e-6:
                self.error(
                    f"{path}.allocation_pct",
                    f"allocation must sum to 100 percent, got {total:g}.",
                    code="allocation_sum",
                )
            if getattr(account, "growth_pct", "economy") != "economy":
                self.warn(
                    f"{path}.allocation_pct",
                    "a numeric growth_pct overrides the allocation (and disconnects the account from stochastic runs).",
                    "set growth_pct: economy to grow at the allocation's blend of the economy's returns.",
                    "allocation_ignored",
                )

    def _person_accounts(self, p: s.Person) -> dict:
        accounts = {a.id: a for a in p.accounts if a.id is not None}
        for event in self.spec.events:
            if isinstance(event, s.AddAccountEvent) and event.person == p.id and event.account.id is not None:
                accounts[event.account.id] = event.account
        return accounts

    def check_policies(self, p: s.Person, path: str) -> None:
        """Contribution plans, the savings sweep and the Roth conversion name the person's own accounts of
        a kind they can use."""
        from ..account.rules import find_kind, has_room

        accounts = self._person_accounts(p)
        first: dict[tuple[str, str | None], int] = {}
        for k, plan in enumerate(p.contribution_plans or ()):
            ppath = f"{path}.contribution_plans[{k}]"
            account = accounts.get(plan.account)
            if account is None:
                self.error(
                    f"{ppath}.account",
                    f"unknown account {plan.account!r} (one of {p.name}'s account ids)",
                    code="unknown_reference",
                )
                continue
            kind = account.kind
            self.check_order_of_dates(ppath, "end", plan.start, plan.end)
            if plan.profit_pct is not None:
                if p.business is None:
                    self.error(
                        f"{ppath}.profit_pct",
                        f"{p.name} has no business of their own to contribute from (a job with kind: self_employed).",
                    )
                continue  # the plans a business can have are its country's: a pack's check
            into = (plan.account, (plan.bucket or "pretax") if kind == "401k" else None)
            if first.setdefault(into, k) != k:
                self.error(
                    ppath,
                    f"{p.name} already has a plan for {plan.account!r} (contribution_plans[{first[into]}]): an account has one, "
                    "and this one would replace it.",
                    "join the two, with a change_contribution event for an amount that changes later.",
                    "duplicate_contribution_plan",
                )
            if kind in ("pension", "annuity", "inherited_pretax", "inherited_roth", "trust", "daf", "cash_reserve"):
                self.error(f"{ppath}.account", f"recurring contributions to a {kind} account are not supported.")
            if kind == "401k":
                if plan.source != "payroll":
                    self.error(f"{ppath}.source", "401k contributions come from payroll (source: payroll).")
                if account.job is None:
                    self.error(f"{ppath}.account", "a 401k without a job takes no contributions.")
            elif plan.bucket is not None:
                self.error(f"{ppath}.bucket", "bucket is for 401k plans.")
            if plan.source == "payroll" and kind not in ("401k", "hsa"):
                self.error(f"{ppath}.source", "payroll contributions go to a 401k or an HSA; use source: bank.")
            if plan.source == "payroll" and kind == "hsa" and not p.wage_jobs:
                self.error(f"{ppath}.source", f"{p.name} has no W-2 job to deduct the HSA contribution from.")
            rules_kind = find_kind(kind)
            if plan.max_out and (rules_kind is None or not has_room(rules_kind)):
                self.error(f"{ppath}.max_out", f"a {kind} account has no annual limit to max out.")
            last = None
            if plan.until_age is not None:
                last = (self._year_at(p, plan.until_age), "until_age")
            elif plan.end is not None:
                last = (int(str(plan.end).split("-")[0]), "end")
            if last is not None and last[0] < self.start:
                self.warn(
                    f"{ppath}.{last[1]}",
                    f"the plan ends in {last[0]}, before the start year {self.start}: it never contributes.",
                    "remove the plan, or fix its end / until_age.",
                    "contribution_plan_never_runs",
                )
        policy = p.savings_policy
        if policy is not None:
            opening_accounts = {account.id: account for account in p.accounts if account.id is not None}
            account = opening_accounts.get(policy.sweep_to)
            if account is None:
                self.error(
                    f"{path}.savings_policy.sweep_to", f"unknown account {policy.sweep_to!r}", code="unknown_reference"
                )
            elif account.kind not in _SWEEP_KINDS and not _takes_cash(account.kind):
                self.error(f"{path}.savings_policy.sweep_to", f"cannot sweep cash into a {account.kind} account.")
            if policy.source_bank is not None:
                source = opening_accounts.get(policy.source_bank)
                if source is None:
                    self.error(
                        f"{path}.savings_policy.source_bank",
                        f"unknown opening account {policy.source_bank!r} for {p.name}",
                        code="unknown_reference",
                    )
                elif not isinstance(source, s.BankAccount) or source.reserve:
                    self.error(f"{path}.savings_policy.source_bank", "the source must be a non-reserve bank account.")

    def check_person_ref(self, pid: str, path: str) -> None:
        if pid not in self.people:
            self.error(path, f"unknown person {pid!r}", code="unknown_reference")

    def check_inherited_account(self, account, path: str) -> None:
        """An inherited account's years end in the run or after it, and its after-tax money is part of its balance."""
        if account.first_year is not None and account.first_year + account.years <= self.start:
            self.error(
                f"{path}.first_year",
                f"the {account.years} years from {account.first_year} ended before {self.start}, so the account is empty.",
                "remove the account, or correct first_year (the year after the death) or years.",
                "inherited_years_over",
            )
        basis = getattr(account, "basis", None) or 0.0
        if basis > account.balance:
            self.warn(
                f"{path}.basis",
                f"the after-tax money {basis:,.0f} is more than the balance {account.balance:,.0f}, so nothing paid out "
                "is taxed.",
                "check it against the owner's last Form 8606 (it is right only after a loss).",
                "inherited_basis_over_balance",
            )

    def check_account_refs(self, account, path: str, job_ids: set, child_ids: set) -> None:
        if isinstance(account, s.Job401k) and account.job is not None and account.job not in job_ids:
            self.error(
                f"{path}.job",
                f"unknown job {account.job!r} (must be one of this person's job ids)",
                code="unknown_reference",
            )
        if isinstance(account, s.Pension) and account.job is not None and account.job not in job_ids:
            self.error(
                f"{path}.job",
                f"unknown job {account.job!r} (must be one of this person's job ids)",
                "name the job that earns the pension, or leave job out for one that has ended.",
                code="unknown_reference",
            )
        if isinstance(account, s.Plan529) and account.beneficiary is not None and account.beneficiary not in child_ids:
            self.error(
                f"{path}.beneficiary",
                f"unknown child {account.beneficiary!r} (must be one of this person's child ids)",
                code="unknown_reference",
            )
        if isinstance(account, s.Trust):
            for k, pid in enumerate(account.beneficiaries):
                self.check_person_ref(pid, f"{path}.beneficiaries[{k}]")
        if isinstance(account, s.Annuity) and account.joint_annuitant is not None:
            self.check_person_ref(account.joint_annuitant, f"{path}.joint_annuitant")

    def item_currency(self, item: Any, p: s.Person) -> str | None:
        """The currency of person ``p``'s spec item ``item``: its ``currency``, else that of its ``country`` or of
        ``p``'s first residence; None for a currency or a country that is not registered (the situs checks report it)."""
        given = getattr(item, "currency", None)
        if given is not None:
            return given if any(given == unit.code for unit in known_currencies()) else None
        try:
            return get_country(getattr(item, "country", None) or self.first_country(p)).currency.code
        except UnknownCountryError:
            return None

    def check_loan(
        self,
        m,
        path: str,
        *,
        as_of: tuple[int, int] | None = None,
        currency: str | None = None,
    ) -> "LoanTerms | None":
        """Resolve a loan's statement inputs like the builder does; an inconsistency is an error naming the
        field, with its amounts in ``currency`` (the loan's). Returns the terms, or None after an error."""
        from ..debt.terms import LoanTermsError
        from .loans import loan_terms

        escrow = getattr(m, "escrow_monthly", None)
        if escrow is not None and m.payment_monthly is not None and escrow > m.payment_monthly:
            self.error(f"{path}.escrow_monthly", "escrow is larger than the payment it is part of.", code="loan_terms")
            return None
        try:
            return loan_terms(m, as_of or (self.start, self.start_month), currency=currency)
        except LoanTermsError as exc:
            field = exc.field
            message = str(exc).split(": ", 1)[-1]
            self.error(f"{path}.{field}", message, _loan_fix(field, message, m), "loan_terms")
            return None

    def check_mortgage(
        self, m: s.Mortgage, path: str, *, as_of: tuple[int, int] | None = None, currency: str | None = None
    ) -> "LoanTerms | None":
        """Check a mortgage's terms (:meth:`check_loan`, which this returns) and whether its payment and balance agree
        with them; amounts are written in ``currency`` (the mortgage's)."""
        from datetime import date

        from ..debt.terms import amortizing_payment, mortgage_rate_on_monthly_basis

        if m.prepayment_privilege is not None:
            from .builder import prepayment_privilege

            year, month = as_of or (self.start, self.start_month)
            try:
                prepayment_privilege(
                    m.prepayment_privilege, as_of=date(year, month, 1), default_basis=m.original_amount
                )
            except ValueError as error:
                self.error(f"{path}.prepayment_privilege", str(error))

        terms = self.check_loan(m, path, as_of=as_of, currency=currency)
        if terms is None or m.original_amount is None or m.term_years is None or m.origination is not None:
            return terms  # statement inputs: resolved (and checked) above
        rate_pct = mortgage_rate_on_monthly_basis(m.rate_pct, m.rate_compounding)
        # A new loan: its payment is the amortized one, unless the statement's includes escrow.
        payment = amortizing_payment(m.original_amount, rate_pct, m.term_years * 12)
        payment_off = m.payment_monthly is not None and payment > 0 and abs(m.payment_monthly - payment) / payment
        if m.escrow_monthly is None and payment_off and payment_off > MORTGAGE_PAYMENT_TOLERANCE:
            self.warn(
                f"{path}.payment_monthly",
                f"payment {format_amount(m.payment_monthly, currency)}/mo differs from the "
                f"{format_amount(payment, currency)}/mo principal+interest of "
                f"{m.original_amount:,.0f} at {m.rate_pct:g}% over {m.term_years}y (escrow included?).",
                "enter principal and interest only, give escrow_monthly, or leave payment_monthly unset.",
                "mortgage_inconsistent",
            )
        return terms

    def country_in(self, p: s.Person, month: int) -> str:
        """The country ``p`` lives in in ``month`` (``model.month_index``), after their dated ``residency`` entries and the
        ``move`` events of the two spouses. Before the run it is the first one."""
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        moves = [(place.month, place.country) for place in self.residences(p)]
        household = {p.id, self.start_spouses().get(p.id)}
        for event in self.spec.events:
            if isinstance(event, s.MoveEvent) and event.person in household:
                moved, country = self._event_index(event, by_id), self.move_country(event)
                if moved is not None and country is not None:
                    moves.append((moved, country))
        lived = [country for _, country in sorted((m for m in moves if m[0] <= month), key=lambda m: m[0])]
        return lived[-1] if lived else self.first_country(p)

    def check_purchase(self, event: s.BuyHomeEvent, path: str, as_of: tuple[int, int]) -> None:
        """The terms of the mortgage a home is bought with in the month ``as_of``, and that the mortgage and a stated down
        payment add up to the price (``purchase_price_not_covered``). A new loan can be larger by a fee that it pays
        (``PropertyRules.financed_fee_pct`` of the home's country), which is a warning (``financed_fee``). Bank cash
        (``cash_funding``) sizes the loan and the down payment itself."""
        from ..model import month_index
        from ..property_rules import adds_premium

        if event.cash_funding is not None:
            return
        person, price = self.people.get(event.person), event.home.purchase_price
        currency = None if person is None else self.item_currency(event.home, person)
        owed, new = 0.0, False
        if event.home.mortgage is not None:
            terms = self.check_mortgage(event.home.mortgage, f"{path}.home.mortgage", as_of=as_of, currency=currency)
            if terms is None:
                return
            owed = terms.current_balance
            new = owed > terms.original_amount - PURCHASE_PRICE_TOLERANCE  # (one taken over has been paid down)

        def money(amount: float) -> str:
            return format_amount(amount, currency)

        down = event.down_payment or 0.0
        gap = price - owed - down
        if abs(gap) <= PURCHASE_PRICE_TOLERANCE or (gap > 0 and event.down_payment is None):
            return
        try:
            place = event.home.country or (None if person is None else self.country_in(person, month_index(*as_of)))
            rules = None if place is None else get_country(place).property_rules
        except UnknownCountryError:
            return  # (reported by the situs checks)
        loan = f"{path}.home.mortgage"
        parts = f"the down payment of {money(down)} and the mortgage of {money(owed)} are" if down and owed else ""
        fee_pct = rules.financed_fee_pct if rules is not None and new else 0.0
        if 0 < -gap <= (price - down) * fee_pct / 100 + PURCHASE_PRICE_TOLERANCE:
            insured = (
                rules is not None
                and event.home.mortgage is not None
                and event.home.mortgage.upfront_insurance is None
                and rules.upfront_insurance_months(-gap, price - down, as_of) is not None
            )
            self.warn(
                loan,
                f"{parts or f'the mortgage of {money(owed)} is'} {money(-gap)} more than the price of {money(price)}: taken "
                "as a fee that the loan pays (an upfront insurance premium, a guarantee or funding fee).",
                "accept the warning if the loan has the fee; otherwise "
                + (
                    f"lower the mortgage to {money(price - down)}."
                    if owed >= price
                    else f"set down_payment to {money(price - owed)}, or lower the mortgage to {money(price - down)}."
                )
                + (
                    " A fee at the rate of a loan program (in the U.S. FHA, VA or USDA), as this one is, can be deducted as "
                    "mortgage insurance: give the mortgage upfront_insurance: 0 if it is a charge of the lender."
                    if insured
                    else ""
                ),
                "financed_fee",
            )
            return
        note = fix = ""
        if gap < 0 and owed:
            if adds_premium(rules):
                note = (
                    " The run adds the premium of the mortgage's insurance itself, so the loan is entered without it."
                )
                if price > down:
                    fix = f"enter the mortgage without the premium, {money(price - down)}. Otherwise "
            elif fee_pct:
                fix = f"a fee that the loan pays can be up to {fee_pct:g}% of the rest of the loan. Otherwise "
        if owed > price + PURCHASE_PRICE_TOLERANCE:
            self.error(
                loan,
                f"the mortgage of {money(owed)} is more than the price of the home, {money(price)}.{note}",
                f"{fix}lower the mortgage's original_amount (or balance), or correct purchase_price.",
                "purchase_price_not_covered",
            )
            return
        self.error(
            f"{path}.down_payment",
            f"{parts or f'the down payment of {money(down)} is'} {money(abs(gap))} {'less' if gap > 0 else 'more'} than "
            f"the price of {money(price)}{'' if owed else ', and the home has no mortgage'}.{note}",
            f"{fix}set down_payment to {money(price - owed)}, or leave it out: it is then the price less the mortgage"
            + (f". Or give the home a mortgage of {money(price - down)}." if down < price else "."),
            "purchase_price_not_covered",
        )

    def has_mortgage(self, home: s.Home) -> bool:
        """Whether ``home`` has a mortgage: its own, or the one that a ``buy_home`` event with ``cash_funding`` takes out for
        what the bank cash does not pay (which can be nothing, in a run with enough cash)."""
        return home.mortgage is not None or any(
            isinstance(event, s.BuyHomeEvent)
            and event.home is home
            and event.cash_funding is not None
            and event.cash_funding.mortgage_limit > 0
            and event.cash_funding.minimum_down_payment < home.purchase_price
            for event in self.spec.events
        )

    # --- marriages and events ---

    def start_spouses(self) -> dict[str, str]:
        """Person id -> spouse id for the marriages in effect at the start."""
        out: dict[str, str] = {}
        for marriage in self.spec.relationships.marriages:
            if marriage.year is None or marriage.year <= self.start:
                a, b = marriage.spouses
                out.setdefault(a, b)
                out.setdefault(b, a)
        return out

    def check_marriages(self) -> None:
        """Each wedding, of ``relationships.marriages`` and of the ``marry`` events, is of two people of the household who
        have no living spouse by then, and what ``relationships.widowed`` says."""
        for i, marriage in enumerate(self.spec.relationships.marriages):
            path = f"relationships.marriages[{i}]"
            for k, pid in enumerate(marriage.spouses):
                self.check_person_ref(pid, f"{path}.spouses[{k}]")
            self.check_marriage_month(marriage, f"{path}.month")
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        spouses: dict[str, tuple[str, str]] = {}  # each married person's spouse, and the path of the wedding
        for order, path, (a, b) in self.weddings():
            if a == b:
                self.error(path, "a person cannot marry themselves", "name the two spouses.", "marriage_to_self")
                continue
            if a not in self.people or b not in self.people or (order and order[0] > self.end):
                continue
            month = order[:2]
            if order and (dead := [pid for pid in (a, b) if self.dies_by(pid, month, by_id)]):
                self.warn(
                    path,
                    f"{self.people[dead[0]].name} has died by the wedding: it does not take place.",
                    "correct its date, or remove it.",
                    "marriage_after_death",
                )
                continue
            taken: list[tuple[str, str]] = []  # each of the two who has a spouse by then, in words, and the spouse
            for pid in (a, b):
                spouse, since = spouses.get(pid, (None, None))
                if spouse is not None and not (order and self.dies_by(spouse, month, by_id)):
                    taken.append((f"{pid!r} is already married (to {spouse!r}, at {since})", spouse))
            waits = [spouse for _, spouse in taken if order and self._may_die(spouse)]
            message = " and ".join(text for text, _ in taken)
            if len(waits) < len(taken):
                self.error(
                    path,
                    message,
                    "remove one of the two, or date the second after the first spouse's death.",
                    "married_twice",
                )
            elif taken:
                self.warn(
                    path,
                    f"{message}: the wedding takes place only in a run in which {' and '.join(map(repr, waits))} "
                    f"{'have' if len(waits) > 1 else 'has'} died by then.",
                    "remove it, or accept the warning to keep a second marriage that waits for the death.",
                    "marriage_while_married",
                )
            spouses[a], spouses[b] = (b, path), (a, path)
        for i, widowed in enumerate(self.spec.relationships.widowed or ()):
            path = f"relationships.widowed[{i}]"
            self.check_person_ref(widowed.person, f"{path}.person")
            # (One in the first year, whatever its month, is a statement of the household as the run starts.)
            if widowed.year > self.start:
                self.error(
                    f"{path}.year",
                    f"the spouse died in {widowed.year}, and the run starts in {self.start}: it takes the spouse as gone from "
                    "its first month, which a death after its first year is not.",
                    "correct the year; for a death to come list the spouse in people, with a die event.",
                    "widowed_after_start",
                )
            if any(other.person == widowed.person for other in (self.spec.relationships.widowed or ())[:i]):
                self.error(path, f"{widowed.person!r} has two widowed entries", "keep the latest.", "duplicate_entry")

    def weddings(self) -> list[tuple[tuple, str, tuple[str, str]]]:
        """Every wedding with a date that resolves, in the order they take place: when, as a :meth:`firing_order` (``()`` for
        a marriage in effect at the start), its path and the two."""
        found: list[tuple[tuple, str, tuple[str, str]]] = []
        for i, marriage in enumerate(self.spec.relationships.marriages):
            later = marriage.year is not None and marriage.year > self.start
            # (A later one is compiled as the first event of its year.)
            order = (cast(int, marriage.year), 1, 0) if later else ()
            found.append((order, f"relationships.marriages[{i}]", marriage.spouses))
        for i, event in enumerate(self.spec.events):
            if isinstance(event, s.MarryEvent) and (order := self.firing_order(event)) is not None:
                found.append((order, f"events[{i}]", (event.person, event.spouse)))
        return sorted(found, key=lambda wedding: wedding[0])

    def _may_die(self, person_id: str) -> bool:
        """Whether the person can die in some runs and not in others (stochastic mortality, and no ``die`` event)."""
        dies = any(isinstance(event, s.DieEvent) and event.person == person_id for event in self.spec.events)
        return self.people[person_id].mortality == "stochastic" and not dies

    def check_marriage_month(self, marriage: Any, path: str) -> None:
        """Error on the ``month`` of a marriage without a year, or after the run's first month."""
        if marriage.month is None:
            return
        if marriage.year is None:
            self.error(path, "the month of a wedding without its year", "give the year too.", "marriage_month")
        elif (marriage.year, marriage.month) > (self.start, self.start_month):
            self.error(
                path,
                f"the wedding ({marriage.year}-{marriage.month:02d}) is after the start of the run",
                "write it as a marry event with at: {year, month}.",
                "marriage_month_after_start",
            )

    def check_estimated_payments(self) -> None:
        """Each ``estimated_payments`` entry is a person's of the household, and a person has at most one."""
        paid = self.spec.estimated_payments or []
        for i, entry in enumerate(paid):
            self.check_person_ref(entry.person, f"estimated_payments[{i}].person")
            if any(other.person == entry.person for other in paid[:i]):
                self.error(
                    f"estimated_payments[{i}]",
                    f"{entry.person!r} has two estimated_payments entries",
                    "give one entry a person.",
                    "duplicate_entry",
                )

    def check_prior_residence(self) -> None:
        """The countries of ``people[].prior_residence`` are known, and the years fit the person's adult life."""
        known = {c.code for c in known_countries()}
        for i, p in enumerate(self.spec.people):
            entries = p.prior_residence or []
            for k, lived in enumerate(entries):
                if lived.country not in known:
                    self.error(
                        f"people[{i}].prior_residence[{k}].country",
                        f"unknown country {lived.country!r}",
                        f"use one of {sorted(known)} (ISO 3166-1 alpha-2).",
                        "unknown_country",
                    )
            total, adult = sum(lived.years for lived in entries), max(0, p.age + 1 - 18)
            if total > adult:
                self.warn(
                    f"people[{i}].prior_residence",
                    f"{total:g} years lived after age 18 is more than {p.name} has had at {p.age}.",
                    "count only the years after age 18 and before the run.",
                    "prior_residence_too_long",
                )

    def check_earlier_home(self) -> None:
        """``people[].last_lived_in_own_home`` is of a home sold before the run."""
        for i, p in enumerate(self.spec.people):
            if (p.last_lived_in_own_home or self.start) > self.start:
                self.error(
                    f"people[{i}].last_lived_in_own_home",
                    f"{p.name}'s last year in a home sold before the run is after the run's first year.",
                    "give the last year they lived in a home sold before the run; one sold in the run is known from its event.",
                    "last_lived_in_own_home_year",
                )

    def year_at_age(self, person: s.Person, age: int) -> int:
        """The year a person turns ``age``: the engine's ``Person.get_year_at_age`` identity (the birth
        year plus ``age``; without ``birth``, ``start_year + (age - constructor age)``)."""
        if person.birth is not None:
            return int(person.birth.split("-")[0]) + age
        return self.start + (age - person.age)

    def resolve(self, at: s.At, person_id: str, by_id: Mapping[str, s.EventBase]) -> int | None:
        """The year of ``at`` for an event or a date of ``person_id`` (None: it does not resolve)."""
        if at.relative is not None:
            anchor = by_id.get(at.relative.after)
            year = None if anchor is None else along(anchor, by_id, self._years, self._year_after)
            return None if year is None else year + at.relative.years
        if at.year is not None:
            return at.year
        person = self.people.get(at.person or person_id)
        return None if person is None else self.year_at_age(person, cast(int, at.age))

    def _year_after(self, event: s.EventBase, anchors_year: int | None) -> int | None:
        if event.at.relative is None:
            return self.resolve(event.at, event.person, {})
        return None if anchors_year is None else anchors_year + event.at.relative.years

    def event_month(self, event: s.EventBase, by_id: Mapping[str, s.EventBase]) -> int | None:
        """The month the compiler dates ``event`` in (None: the first simulated month of its year)."""
        from .events import is_build_time

        def month_after(each: s.EventBase, anchors_month: int | None) -> int | None:
            stated = each.at.relative is None or each.at.month is not None
            month = self._stated_month(each) if stated else anchors_month
            if month is None and is_build_time(each) and (person := self.people.get(each.person)) is not None:
                year, birth = self.resolve(each.at, each.person, by_id), self._birth(person)[1]
                if year is not None and (year, birth) > (self.start, self.start_month):
                    return birth
            return month

        return along(event, by_id, self._months, month_after)

    def _stated_month(self, event: s.EventBase) -> int | None:
        """``at.month``, or the birth month for an age."""
        at = event.at
        if at.month is not None or at.age is None:
            return at.month
        person = self.people.get(at.person or event.person)
        return None if person is None or person.birth is None else int(person.birth.split("-")[1])

    def claim_age(self, event: s.EventBase, year: int | None) -> float | None:
        """The exact age of the person of a claim ``event`` that resolves to ``year`` (whole without a month)."""
        from .events import exact_age

        person = self.people.get(event.person)
        if person is None or year is None:
            return None
        birth_year, birth_month = self._birth(person)
        month = self.event_month(event, {e.id: e for e in self.spec.events if e.id is not None})
        return year - birth_year if month is None else exact_age(year - birth_year, month, birth_month)

    @staticmethod
    def age_text(age: float) -> str:
        """An exact ``age`` in words: ``61`` or ``61 and 7 months``."""
        years, months = divmod(round(age * 12), 12)
        return f"{years}" if months == 0 else f"{years} and {months} month{'s' if months > 1 else ''}"

    def event_day(self, event: s.EventBase, by_id: Mapping[str, s.EventBase]) -> int | None:
        """An explicit day, or the day of a relative anchor in the same year and month."""

        def day_after(each: s.EventBase, anchors_day: int | None) -> int | None:
            if each.at.relative is None or each.at.day is not None or anchors_day is None:
                return each.at.day
            same = self.event_month(by_id[each.at.relative.after], by_id) == self.event_month(each, by_id)
            return anchors_day if same and each.at.relative.years == 0 else None

        return along(event, by_id, self._days, day_after)

    @functools.cached_property
    def positions(self) -> dict[int, int]:
        """The place of each event (by its ``id()``) in the builder's canonical order."""
        from .builder import _sorted

        return {id(event): i for i, event in enumerate(_sorted(self.spec.events))}

    @functools.cached_property
    def _firing(self) -> FiringOrder:
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        return FiringOrder(self.spec.events, lambda event: self._natural_order(event, by_id))

    def firing_order(self, event: s.EventBase, *_: Any) -> tuple | None:
        """A sort key matching the engine's firing order: the month an event is due, its stage, its day, then the
        compiled order (:class:`~life_model.spec.firing.FiringOrder`). None when the date does not resolve. (The events by
        id and the canonical position, which a caller may pass, are the checker's own.)"""
        return self._firing.key(event)

    def _natural_order(self, event: s.EventBase, by_id: Mapping[str, s.EventBase]) -> tuple[tuple, tuple] | None:
        """The month, stage and day of ``event``, and its key by these, then undated before dated, anchors before
        dependents, canonical position. An event applied to a running model comes after the others of its day."""
        from ..lifeevents import LIFE_EVENT_STAGES
        from .events import ACTION_STAGES

        year = self.resolve(event.at, event.person, by_id)
        if year is None:
            return None
        month, day = self.event_month(event, by_id), self.event_day(event, by_id) or 1
        if isinstance(event, s.ConvertToRothEvent) and event.fill_bracket_pct is not None and month != 12:
            month, day = 12, 1  # (it waits for the year's income)
        due = month if month is not None else (self.start_month if year == self.start else 1)
        depth = along(
            event, by_id, self._depths, lambda _, anchors_depth: 0 if anchors_depth is None else anchors_depth + 1
        )
        when = (year, due, LIFE_EVENT_STAGES.index(ACTION_STAGES.get(event.action, "events")), day)
        position = self.positions[id(event)]
        if id(event) in self.live:
            return when, (*when, 13, self.live[id(event)], position)
        return when, (*when, month or 0, depth, position)

    def check_bridges(self, by_id: Mapping[str, s.EventBase]) -> None:
        """A bridge is drawn before it matures, and one with no maturity is repaid after its last draw: by a repayment, or
        by the sale of the home securing it."""
        lines = [
            (f"people[{i}].debts[{j}]", debt)
            for i, person in enumerate(self.spec.people)
            for j, debt in enumerate(person.debts)
            if isinstance(debt, s.BridgeLine)
        ]
        if not lines:
            return
        dated = [(i, event, self.firing_order(event)) for i, event in enumerate(self.spec.events)]
        for path, debt in lines:
            due = debt.maturity
            # When each draw fires (an opening balance: before every event), and each event that pays the line off.
            draws: list[tuple] = [()] if debt.drawn_principal else []
            payoffs: list[tuple] = []
            for i, event, order in dated:
                if order is None:
                    continue
                if debt.id is not None and getattr(event, "bridge", None) == debt.id:
                    if isinstance(event, s.RepayBridgeEvent):
                        payoffs.append(order)
                        continue
                    draws.append(order)
                    if due is not None and (order[0], order[1], order[3]) > (due.year, due.month, due.day):
                        self.error(f"events[{i}].at", f"the bridge matures before this draw, on {due.isoformat()}.")
                elif isinstance(event, s.SellHomeEvent) and event.home == debt.home:
                    payoffs.append(order)
            if due is None and draws and max(payoffs, default=()) <= max(draws):
                self.warn(
                    path,
                    "the bridge is drawn and never repaid: its interest accrues to the end of the run.",
                    "give its maturity, or add a repay_bridge event (or the sale of the home securing it) after the last "
                    "draw.",
                    "bridge_without_repayment",
                )

    def dies_by(self, person_id: str, month: tuple, by_id: Mapping[str, s.EventBase]) -> bool:
        """Whether the person has died by the events of ``month`` (year, month), by a ``die`` event or, without one, at a
        fixed age."""
        deaths = [e for e in self.spec.events if isinstance(e, s.DieEvent) and e.person == person_id]
        if deaths:
            orders = [self.firing_order(event) for event in deaths]
            return any(order is not None and order[:2] <= month for order in orders)
        person = self.people.get(person_id)
        if person is None or person.mortality != "fixed_age" or person.death_age is None:
            return False
        born, birth_month = self._birth(person)
        return (born + person.death_age, birth_month) <= month

    def check_event_order(self, by_id: Mapping[str, s.EventBase]) -> None:
        """An event acting on a home, an account or a job that another event adds must fire after it, and what a person
        has from the start cannot name one. One dated after the run, or after its person has died (when they do nothing with
        an account or a job), has no order to keep."""
        added_by = {
            item.id: (event, ADDED[collection])
            for event in self.spec.events
            for collection, item in event_items(event)
            if item.id is not None
        }
        if not added_by:
            return
        for i, person in enumerate(self.spec.people):
            for path, target in _opening_targets(person):
                if target in added_by:
                    source, noun = added_by[target]
                    self.error(
                        f"people[{i}].{path}",
                        f"an event ('{source.action}') adds {target!r}, so the {noun} would not exist yet when the run "
                        "starts.",
                        "add the account with an add_account event after the job starts."
                        if noun == "job"
                        else "list the account in the person's accounts with a balance of 0, or start with an event "
                        "(change_contribution, convert_to_roth) after it opens.",
                        "event_order",
                    )
        for i, event in enumerate(self.spec.events):
            for field, target in event_targets(event):
                if target not in added_by:
                    continue
                source, noun = added_by[target]
                mine = self.firing_order(event)
                theirs = self.firing_order(source)
                if mine is None or theirs is None or mine > theirs or mine[0] > self.end:
                    continue
                if noun == "home" or not self.dies_by(event.person, mine[:2], by_id):
                    self.error(
                        f"events[{i}].{field}",
                        f"'{event.action}' fires before the '{source.action}' event that adds {target!r}, so the "
                        f"{noun} would not exist yet.",
                        "date it after that event, or time it relative to that event's id.",
                        "event_order",
                    )

    @staticmethod
    def _starts_on_leap_day(event: s.EventBase, by_id: Mapping[str, s.EventBase]) -> bool:
        """Find February 29 through same-year, same-month relative anchors."""
        at = event.at
        while at.relative is not None and at.relative.years == 0 and at.month in (None, 2):
            anchor = by_id.get(at.relative.after)
            if anchor is None:
                return False
            at = anchor.at
        return at.month == 2 and at.day == 29

    def check_events(self) -> None:
        by_id = {e.id: e for e in self.spec.events if e.id is not None}
        item_ids = self.item_ids()
        self.check_event_order(by_id)
        self.check_bridges(by_id)
        for i, event in enumerate(self.spec.events):
            path = f"events[{i}]"
            self.check_person_ref(event.person, f"{path}.person")
            if event.at.person is not None:
                self.check_person_ref(event.at.person, f"{path}.at.person")
            if event.at.day is not None and isinstance(
                event, s.ClaimSocialSecurityEvent | s.ClaimPublicPensionEvent | s.DieEvent
            ):
                self.error(
                    f"{path}.at.day",
                    f"'{event.action}' takes effect at the start of its month, so a day would have no effect.",
                    "remove at.day.",
                )
            rel = event.at.relative
            if rel is not None:
                if rel.after not in by_id:
                    self.error(f"{path}.at.relative.after", f"unknown event {rel.after!r}", code="unknown_reference")
                elif self._cycle(event, by_id):
                    self.error(f"{path}.at.relative", "relative event timing has a cycle", code="event_cycle")
                    continue
            year = self.resolve(event.at, event.person, by_id)
            if year == self.start and event.at.month is not None and event.at.month < self.start_month:
                self.error(
                    f"{path}.at.month",
                    f"'{event.action}' is dated {year}-{event.at.month:02d}, before the first simulated month "
                    f"{self.start}-{self.start_month:02d}; it would never fire.",
                    "move it to the first simulated month or later.",
                    "event_before_start",
                )
            if year is not None and year < self.start:
                self.error(
                    f"{path}.at",
                    f"'{event.action}' resolves to {year}, before start_year {self.start}; it would never fire.",
                    "move it to start_year or later, or express its effect in the starting state "
                    "(e.g. a marriage in relationships).",
                    "event_before_start",
                )
            elif year is not None and year > self.end:
                self.warn(
                    f"{path}.at",
                    f"'{event.action}' resolves to {year}, after end_year {self.end}; it never fires.",
                    "extend meta.end_year, correct the date, or remove the event.",
                    "event_after_end",
                )
            if isinstance(event, s.MarryEvent):
                self.check_person_ref(event.spouse, f"{path}.spouse")
            if isinstance(event, s.BuyHomeEvent):
                self.check_event_home(event, path)
            if isinstance(event, s.BuyHomeEvent) and year is not None:
                first = self.start_month if year == self.start else 1
                self.check_purchase(event, path, (year, self.event_month(event, by_id) or first))
            if isinstance(event, s.ChangeJobEvent):
                if event.job is not None and item_ids.get(event.job, (None, None))[1] != "jobs":
                    self.error(f"{path}.job", f"unknown job {event.job!r}", code="unknown_reference")
                elif event.job is not None and isinstance(item_ids[event.job][2], s.SelfEmployment):
                    self.error(
                        f"{path}.job",
                        f"{event.job!r} is a business of the person's own, which change_job cannot change.",
                        code="unknown_reference",
                    )
                if event.job is None and event.new_job is None:
                    self.error(path, "change_job needs 'job' (to change or stop) and/or 'new_job'")

            def is_kind(item_id, model_type) -> bool:
                return isinstance(item_ids.get(item_id, (None, None, None))[2], model_type)

            if isinstance(event, s.MoveEvent) and event.country is None and not fragments.region_values(event):
                self.error(
                    path,
                    "a move needs where to: a country or its region field.",
                    "give the new residence, or use sell_home, buy_home, start_rental or end_rental when only the home "
                    "changes.",
                    "move_without_destination",
                )
            if isinstance(event, s.EndRentalEvent) and not is_kind(event.rental, s.Rental):
                self.error(f"{path}.rental", f"unknown rental {event.rental!r}", code="unknown_reference")
            if isinstance(event, s.SellHomeEvent) and not is_kind(event.home, s.Home):
                self.error(f"{path}.home", f"unknown home {event.home!r}", code="unknown_reference")
            if isinstance(event, s.MortgageRenewalEvent | s.MortgageMaturityEvent | s.MortgagePrepaymentEvent):
                target = item_ids.get(event.home)
                if target is None or target[0] != event.person or not isinstance(target[2], s.Home):
                    self.error(f"{path}.home", "must be a home owned by the borrower", code="unknown_reference")
                elif not self.has_mortgage(target[2]):
                    if isinstance(event, s.MortgageRenewalEvent):
                        action = "renew"
                    elif isinstance(event, s.MortgagePrepaymentEvent):
                        action = "prepay"
                    else:
                        action = "pay off"
                    self.error(f"{path}.home", f"the home has no mortgage to {action}")
                elif (
                    isinstance(event, s.MortgageRenewalEvent)
                    and isinstance(event.prepayment_privilege, s.MortgagePrepaymentPrivilege)
                    and target[2].mortgage is not None
                    and target[2].mortgage.extra_principal_monthly
                ):
                    self.error(
                        f"{path}.prepayment_privilege",
                        "A lump-sum privilege cannot be combined with automatic extra principal",
                    )
            if isinstance(event, s.RefinanceEvent):
                target = item_ids.get(event.debt, (None, None, None))[2]
                if not isinstance(target, s.Home | s.CarLoan | s.StudentLoan):
                    self.error(
                        f"{path}.debt",
                        f"unknown home or loan {event.debt!r} (a home with a mortgage, or a car / student loan)",
                        code="unknown_reference",
                    )
                elif isinstance(target, s.Home) and not self.has_mortgage(target):
                    self.error(f"{path}.debt", f"home {event.debt!r} has no mortgage to refinance", code="invalid")
                elif not isinstance(target, s.Home) and event.rate_compounding != "monthly":
                    self.error(f"{path}.rate_compounding", "Only a mortgage refinance can use a semiannual quote.")
                elif not isinstance(target, s.Home) and event.pmi is not None:
                    self.error(f"{path}.pmi", "Only a mortgage carries private mortgage insurance.")
                elif not isinstance(target, s.Home) and event.upfront_insurance is not None:
                    self.error(f"{path}.upfront_insurance", "Only a mortgage carries mortgage insurance.")
                elif not isinstance(target, s.Home) and event.rate_pct is None:
                    self.error(
                        f"{path}.rate_pct",
                        "a car or student loan refinance needs its new rate (only a mortgage takes the economy's "
                        "market mortgage rate)",
                    )
            if isinstance(event, s.HelocDrawEvent) and not is_kind(event.heloc, s.HomeEquityLine):
                self.error(f"{path}.heloc", f"unknown home equity line {event.heloc!r}", code="unknown_reference")
            if isinstance(event, s.BridgeEvent | s.MortgageMaturityEvent) and event.bridge is not None:
                bridge = item_ids.get(event.bridge)
                if bridge is None or bridge[0] != event.person or not isinstance(bridge[2], s.BridgeLine):
                    self.error(f"{path}.bridge", "must be an approved bridge line owned by the borrower")
            if isinstance(event, s.ReserveCashEvent):
                target = item_ids.get(event.bank)
                if target is None or target[0] != event.person or not isinstance(target[2], s.BankAccount):
                    self.error(f"{path}.bank", "Funding bank must be owned by the person setting aside cash.")
                self.check_release_in_run(event.release_on, f"{path}.release_on")
            if isinstance(event, s.ContributeEvent):
                target = item_ids.get(event.account)
                if target is None or target[1] != "accounts":
                    self.error(f"{path}.account", f"unknown account {event.account!r}", code="unknown_reference")
                elif target[2].kind in (
                    "401k",
                    "pension",
                    "annuity",
                    "inherited_pretax",
                    "inherited_roth",
                    "trust",
                    "cash_reserve",
                ):
                    self.error(
                        f"{path}.account",
                        f"one-time contributions to a {target[2].kind} account are not supported.",
                        "use the 401k's contribution percentages, or a brokerage/IRA/HSA/529/bank account.",
                    )
            if isinstance(event, s.StopContributionEvent | s.ChangeContributionEvent):
                target = item_ids.get(event.account)
                if target is None or target[1] != "accounts" or target[0] != event.person:
                    self.error(
                        f"{path}.account",
                        f"unknown account {event.account!r} (one of the event person's account ids)",
                        code="unknown_reference",
                    )
                else:
                    kind = target[2].kind
                    if event.bucket is not None and kind != "401k":
                        self.error(f"{path}.bucket", "bucket is for 401k accounts.")
                    if kind in (
                        "pension",
                        "annuity",
                        "inherited_pretax",
                        "inherited_roth",
                        "trust",
                        "daf",
                        "cash_reserve",
                    ):
                        self.error(f"{path}.account", f"recurring contributions to a {kind} account are not supported.")
                    if kind == "401k" and target[2].job is None and isinstance(event, s.ChangeContributionEvent):
                        self.error(f"{path}.account", "a 401k without a job takes no contributions.")
                    source = getattr(event, "source", None)
                    if source == "bank" and kind == "401k":
                        self.error(f"{path}.source", "401k contributions come from payroll (source: payroll).")
                    if source == "payroll" and kind not in ("401k", "hsa"):
                        self.error(f"{path}.source", "payroll contributions go to a 401k or an HSA; use source: bank.")
                    if source == "payroll" and kind == "hsa" and not self.spec.person(event.person).wage_jobs:
                        self.error(
                            f"{path}.source",
                            f"{self.spec.person(event.person).name} has no W-2 job to deduct the HSA contribution "
                            "from.",
                        )
            if isinstance(event, s.RecurringExpenseEvent):
                last: int | None = self.end
                if event.until is not None:
                    if event.until.day is not None:
                        self.error(f"{path}.until.day", "'until' selects the last year of the recurring expense.")
                    last = self.resolve(event.until, event.person, by_id)
                    if year is not None and last is not None and last < year:
                        self.error(f"{path}.until", f"'until' ({last}) is before 'at' ({year}).")
                if (
                    year is not None
                    and last is not None
                    and min(last, self.end) > year
                    and self._starts_on_leap_day(event, by_id)
                ):
                    self.error(
                        f"{path}.at",
                        f"The recurring expense cannot repeat in {year + 1}: {year + 1} has no February 29.",
                        "Choose a day that occurs every year, or end the recurrence in the starting year.",
                        "invalid_recurrence_day",
                    )
            if isinstance(event, s.ClaimPublicPensionEvent) and not _claims_social_security(event):
                self.check_public_pension_claim(event, path, year)
            self.at("event", i, event, path, year)

    def check_public_pension_claim(self, event, path: str, year: int | None) -> None:
        """A ``claim_public_pension`` of a program other than Social Security, which gives the person a claim on it:
        the program must be registered (``Country.public_pensions``), and the person's age at the claim (``year``:
        the year it resolves to) within the program's claim ages (``PublicPension.claim_ages``, when the program
        can say them without a person). Its country's own checks (``SpecFragment.checks``) cover what else the
        claim needs, including a rule its pack has not filled in."""
        from ..countries import CountryRuleMissing
        from ..public_pension import UnknownPublicPensionError, get_public_pension

        try:
            program = get_public_pension(event.program)
        except UnknownPublicPensionError as exc:
            self.error(f"{path}.program", str(exc), "claim a registered program.", "unknown_public_pension")
            return
        try:
            ages = program.claim_ages(self.config)
        except CountryRuleMissing:
            return
        person = self.people.get(event.person)
        if ages is None or person is None:
            return
        age = self.claim_age(event, year)
        earliest, latest = ages
        if age is not None and not earliest <= age <= latest:
            self.error(
                f"{path}.at",
                f"{program.name} is claimed from age {earliest:g} to {latest:g}; {person.name} would be "
                f"{self.age_text(age)}.",
                f"claim between {earliest:g} and {latest:g}.",
                "claim_age_out_of_range",
            )

    def _cycle(self, event, by_id: dict) -> bool:
        seen = set()
        current = event
        while current is not None and current.at.relative is not None:
            key = id(current)
            if key in seen:
                return True
            seen.add(key)
            current = by_id.get(current.at.relative.after)
        return False

    def check_unmarried_adults(self) -> None:
        married_at_start: set[str] = set()
        for marriage in self.spec.relationships.marriages:
            if marriage.year is None or marriage.year <= self.start:
                married_at_start.update(marriage.spouses)
        single_adults = [p for p in self.spec.people if p.age >= ADULT_AGE and p.id not in married_at_start]
        if len(single_adults) >= 2:
            names = ", ".join(p.name for p in single_adults)
            self.warn(
                "relationships.marriages",
                f"{len(single_adults)} adults in one family are not married at the start ({names}); they file "
                "separate SINGLE returns.",
                "add a marriage to relationships if they are married.",
                "unmarried_adults",
            )

    def check_growth(self) -> None:
        investments = [
            (i, j, a)
            for i, p in enumerate(self.spec.people)
            for j, a in enumerate(p.accounts)
            if a.kind in _INVESTMENT_KINDS
        ]
        if investments and all(getattr(a, "growth_pct", None) != "economy" for _, _, a in investments):
            self.warn(
                "people[*].accounts[*].growth_pct",
                f"all {len(investments)} investment account(s) use a fixed growth_pct, so stochastic/Monte Carlo "
                "economies do not move them.",
                "use growth_pct: economy for accounts that should follow market returns.",
                "fixed_growth",
            )


def _loan_fix(field: str, message: str, loan) -> str:
    """The Fix of a loan_terms error: field combinations that validate."""
    escrow = " (a mortgage: the statement total with escrow_monthly)" if hasattr(loan, "escrow_monthly") else ""
    if field == "balance" and "above" in message:
        return (
            "if the statement's balance is right and the loan is behind its schedule (late payments, a deferral), "
            "add schedule: statement and keep balance and rate_pct: it pays the contract payment of original_amount "
            "over the term, or payment_monthly / remaining_months when given; or drop original_amount, term_* and "
            "origination and give balance + rate_pct + payment_monthly (or + remaining_months). Otherwise recheck "
            "original_amount, rate_pct, term_* and origination against the statement (a lower balance is a prepaid "
            "loan and validates as is)."
        )
    if field == "balance":
        return (
            "give original_amount + rate_pct + term_years (or term_months) + origination (or payments_made); or "
            "balance + rate_pct + remaining_months (or payment_monthly)."
        )
    if field == "payment_monthly" and "does not pay" in message:
        return (
            f"payment_monthly is principal and interest{escrow}; or drop remaining_months (the payment then sets the "
            "payoff date), or drop payment_monthly (computed from balance over remaining_months)."
        )
    if field == "payment_monthly" and "never pays" in message:
        return "recheck payment_monthly (principal and interest) and rate_pct, or give remaining_months instead."
    if field == "payment_monthly":
        return "give term_years / term_months (with original_amount), remaining_months, or payment_monthly."
    if field == "remaining_months":
        return (
            "drop remaining_months (it follows from the term and origination); or drop term_* and origination and "
            "keep balance + rate_pct + remaining_months; if the lender extended the loan (a deferral), add schedule: "
            "statement with balance + remaining_months."
        )
    if field == "payments_made":
        return "give origination or payments_made, not both."
    if field == "origination" and "after the as-of" in message:
        return "a loan taken out after the start belongs in an event (or start the spec later)."
    if "exceed" in message:
        return "the loan is paid off by the start: remove it, or recheck term_* and origination."
    return "recheck it against the statement (see docs/units-and-conventions.md, loans)."


def _opening_targets(person: s.Person) -> list[tuple[str, str]]:
    """The path under ``person`` and the id of each account and job that what they have from the start names."""
    found = [
        (f"accounts[{k}].{field}", target)
        for k, account in enumerate(person.accounts)
        for field, target in account_targets(account)
    ]
    found += [
        (f"contribution_plans[{k}].account", plan.account) for k, plan in enumerate(person.contribution_plans or ())
    ]
    conversion = person.roth_conversion
    if conversion is not None:
        found += [("roth_conversion.source", conversion.source), ("roth_conversion.target", conversion.target)]
    return [(path, target) for path, target in found if target is not None]


def _remaining_balance(principal: float, rate_pct: float, years: int, payments_made: int) -> float:
    """What ``payments_made`` payments leave of a new loan of ``years``."""
    from ..debt.terms import amortizing_payment, scheduled_balance

    if payments_made >= years * 12:
        return 0.0
    return scheduled_balance(principal, rate_pct, amortizing_payment(principal, rate_pct, years * 12), payments_made)


# --- Model validation ----------------------------------------------------------------------------


def validate_model(model) -> list[Finding]:
    """Run the household checks on an already-constructed :class:`~life_model.model.LifeModel`.

    The same rules as :func:`validate_spec`, read from agents instead of spec fields (only the
    rules that can be decided from agent state; ``not_yet_supported`` does not apply).
    """
    from ..base_classes import FinancialAccount, Investment, Loan
    from ..debt.base import Debt
    from ..housing.apartment import Apartment
    from ..lifeevents import LifeEvents
    from ..people.family import Family
    from ..people.person import Person
    from ..work.job import Job

    findings: list[Finding] = []
    agents = list(model.agents)
    people = [a for a in agents if isinstance(a, Person)]

    def ppath(person) -> str:
        return f"person[{person.name}]"

    def add(level, path, message, fix=None, code="invalid"):
        findings.append(Finding(level, path, message, fix, code))

    def at(point: str, agent, path: str) -> None:
        for check in fragments.check_point_functions(point):
            check(model, agent, path, add)

    for person in people:
        path = ppath(person)
        at("model_person:start", person, path)
        if not person.bank_accounts and not person.joint_bank_accounts:
            add(
                ERROR,
                f"{path}.bank_accounts",
                f"{person.name} has no bank account; income goes to an untracked cash bucket.",
                "create a BankAccount(owner=person, ...).",
                "no_bank_account",
            )
        if any(not job.retired for job in person.jobs) and person.retirement_age < person.age:
            add(
                ERROR,
                f"{path}.retirement_age",
                f"retirement_age {person.retirement_age:g} is below age {person.age}.",
                None,
                "retirement_before_age",
            )
        at("model_person:retirement_age", person, path)
        increase = person.spending._yearly_increase_override
        if increase == 0:
            add(
                WARNING,
                f"{path}.spending",
                "spending grows 0%/yr (the core default).",
                "pass Spending(growth_pct=None) to follow inflation, or a percentage.",
                "zero_growth",
            )
        elif increase is not None and 0 < increase < 1:
            findings.append(_fraction_finding(f"{path}.spending.yearly_increase", increase))
        banks = person.bank_accounts
        for bank in banks:
            if _BOND_LIKE.search(bank.company) or _BOND_LIKE.search(bank.type):
                add(
                    WARNING,
                    f"{path}.bank_accounts[{bank.company} {bank.type}]",
                    "this bank account looks like a stand-in for bonds/CDs/Treasuries; it is spent like checking.",
                    "use a FixedIncomeHolding (or BankAccount(reserve=True) for an emergency fund).",
                    "bonds_as_bank",
                )
        for home in person.homes:
            mortgage = home.mortgage
            if mortgage is None:
                continue
            elapsed = model.start_year - int(mortgage.start_date)
            if elapsed > 0 and mortgage.principal >= mortgage.loan_amount:
                add(
                    WARNING,
                    f"{path}.homes[{home.name}].mortgage",
                    f"the mortgage from {int(mortgage.start_date)} still has its original principal; enter the current "
                    "balance as principal=.",
                    None,
                    "mortgage_inconsistent",
                )
            elif elapsed > 0 and elapsed < mortgage.length_years:
                expected = _remaining_balance(
                    mortgage.loan_amount, mortgage.yearly_interest_rate, mortgage.length_years, elapsed * 12
                )
                if expected > 0 and abs(mortgage.principal - expected) / expected > MORTGAGE_BALANCE_TOLERANCE:
                    add(
                        WARNING,
                        f"{path}.homes[{home.name}].mortgage",
                        f"principal {format_amount(mortgage.principal, mortgage.currency)} is inconsistent with "
                        f"the amortized ~{format_amount(expected, mortgage.currency)}.",
                        None,
                        "mortgage_inconsistent",
                    )

    for agent in agents:
        if isinstance(agent, Job):
            override = agent.salary._yearly_increase_override
            path = f"{ppath(agent.owner)}.jobs[{agent.company}]"
            if override == 0:
                add(WARNING, f"{path}.salary", f"salary at {agent.company} never rises (0%/yr).", None, "zero_growth")
            elif override is not None and 0 < override < 1:
                findings.append(_fraction_finding(f"{path}.salary.yearly_increase", override))
            at("model_job:salary", agent, path)
        elif isinstance(agent, Apartment) and agent._yearly_increase_override == 5:
            add(
                WARNING,
                f"apartment[{agent.name}]",
                "rent grows 5%/yr (the core default).",
                "pass yearly_increase explicitly (None follows inflation).",
                "default_rent_growth",
            )
        elif isinstance(agent, Loan) and agent.principal < 0:
            add(
                ERROR,
                f"loan[{type(agent).__name__}]",
                f"negative principal {agent.principal:,.2f}.",
                None,
                "negative_balance",
            )
        elif isinstance(agent, Debt) and not isinstance(agent, Loan) and agent.principal < 0:
            add(
                ERROR,
                f"revolving_debt[{agent.name}]",
                f"negative balance {agent.principal:,.2f}.",
                None,
                "negative_balance",
            )
        if isinstance(agent, FinancialAccount) and agent.balance < 0:
            add(
                ERROR,
                f"account[{type(agent).__name__}]",
                f"negative balance {agent.balance:,.2f}.",
                None,
                "negative_balance",
            )
        if isinstance(agent, Investment):
            override = agent._growth_rate_override
            if override is not None and 0 < override < 1:
                findings.append(_fraction_finding(f"account[{type(agent).__name__}].growth_rate", override))
            if override is not None and agent.allocation is not None:
                add(
                    WARNING,
                    f"account[{type(agent).__name__}].allocation",
                    "an explicit growth rate overrides the allocation (and disconnects the account from stochastic "
                    "runs).",
                    "pass growth_pct=None to grow at the allocation's blend of the economy's returns.",
                    "allocation_ignored",
                )
        if isinstance(agent, LifeEvents):
            for life_event in agent.life_events:
                if life_event.year < model.start_year:
                    add(
                        ERROR,
                        f"life_events[{life_event.name}]",
                        f"dated {life_event.year}, before start_year {model.start_year}; it never fires.",
                        "date it at start_year or later, or apply its effect at construction.",
                        "event_before_start",
                    )
                elif life_event.year > model.end_year:
                    add(
                        WARNING,
                        f"life_events[{life_event.name}]",
                        f"dated {life_event.year}, after end_year {model.end_year}.",
                        None,
                        "event_after_end",
                    )

    investments = [a for a in agents if isinstance(a, Investment)]
    if investments and all(a._growth_rate_override is not None for a in investments):
        add(
            WARNING,
            "accounts",
            f"all {len(investments)} investment account(s) use a fixed growth rate, so stochastic "
            "economies do not move them.",
            "pass growth_rate=None to follow the economy.",
            "fixed_growth",
        )

    for family in (a for a in agents if isinstance(a, Family)):
        single_adults = [m for m in family.members if m.age >= ADULT_AGE and m.spouse is None and not m.is_deceased]
        if len(single_adults) >= 2:
            names = ", ".join(m.name for m in single_adults)
            add(
                WARNING,
                "family",
                f"{len(single_adults)} adults in one family are not married ({names}); they file "
                "separate SINGLE returns.",
                "call get_married at construction if they are married.",
                "unmarried_adults",
            )
    return findings
