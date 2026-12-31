# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Build a :class:`~life_model.model.LifeModel` from a :class:`~life_model.spec.schema.HouseholdSpec`.

The builder owns construction order. Mesa agents step in construction order within a
stage priority, and several results depend on it (``bank_accounts[0]`` receives income, the first
family member heads the tax unit, same-priority agents run in insertion order). So the builder does not
use the order the user wrote things in, with two exceptions: a person's homes, whose first is the main one, and their
``contribution_plans``, paid each month in the order listed while its cash and a yearly limit they share last. (Which of
two spouses is first does not count: :mod:`life_model.policies` divides their cash when it is short.) :func:`canonical` sorts
every other list into a fixed order and the builder then constructs, for all people at each step:

1. model (:func:`create_model`: seed, scenario, economy overrides) and the one ``Family`` (with the
   spec's household ``withdrawal_order`` and ``withdrawal_floors``);
2. people (``Spending`` then ``Person``), in :func:`people_order` (marriage heads first, in
   ``relationships`` order, each followed by their spouse; then everyone else by id), each ``public_pensions``
   entry and tax election of a person going to their profile for its country (``CountryProfile.pension_inputs``,
   ``CountryProfile.elect``);
3. bank accounts (the ``primary`` one first), then jobs (``Salary``, ``Job``), then 401ks, then
   stock plans;
4. other accounts in kind order: brokerage, traditional_ira, roth_ira, hsa, inherited_pretax, inherited_roth,
   pension, annuity, daf, trust;
5. debts (car, student, credit_card), housing (homes, then rentals), home equity lines (they need
   their home), insurance (life, then general policies);
6. children, then 529 plans (which reference children);
7. healthcare agents (medical costs, Medicare, long-term care), then Social Security, then the claims on other
   public pension programs (``claim_public_pension`` events, in event order);
8. giving; marriages already in effect at the start; events (a ``LifeEvents`` agent, last).

A country's own parts are built at fixed points of this order (``SpecFragment.person_builders``, by build stage:
:data:`~life_model.spec.fragments.BUILD_STAGES`), and its account kinds by their builders
(``SpecFragment.account_builders``): the U.S. payroll deductions with the job, the self-employment business after the
jobs, its SEP IRA after the insurance, Medicare between medical costs and long-term care, Social Security before the
other public pension claims, the standing Roth conversion after the savings policies, and the filing status with a
marriage.

Within one step, items are ordered by ``(id, canonical JSON)``, so two items without ids still have
a deterministic order. Shuffling any list in a spec but a person's homes and contribution plans therefore yields an
identical model.

Opening balances go through documented constructor arguments rather than adjustments after
construction: brokerage tax lots through ``BrokerageAccount(lots=)``, and a loan in progress through
the loans' statement inputs (origination, current balance, months remaining).

Standing savings policies (``contribution_plans``, ``savings_policy``, ``roth_conversion``) are attached
after every account exists (they reference accounts by id).

Past-dated events: the builder never creates a ``LifeEvent`` dated before ``start_year`` and never
passes ``LifeEvents(allow_past=True)``. A spec event that resolves before the start year is a
validator error (``event_before_start``); with ``check=False`` the core ``LifeEvents`` raises the
same problem as a ``ValueError``. Something that already happened belongs in the starting state
instead (a marriage in ``relationships``, a balance, an owned home).
"""

import json
import warnings
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, cast

from ..config.financial_config import FinancialConfig
from ..countries import default_country, get_country, parse_jurisdiction, require_supported
from ..currency import get_currency
from ..jurisdiction import Citizenship, Jurisdiction
from ..model import LifeModel, LifeModelAgent, month_index
from ..people.family import Family
from . import fragments
from . import schema as s
from .accepted import with_ids
from .residence import default_region_country, residence_country, residences, residences_since
from .year_to_date import blocks_of, contributed_by_plan

if TYPE_CHECKING:
    from ..housing.home import HomePurchase


class SpecValidationError(ValueError):
    """Raised by the builder when a spec has validation errors (``findings`` lists all of them)."""

    def __init__(self, findings: list):
        self.findings = findings
        lines = "\n".join(f"  {f.path}: {f.message}" for f in findings)
        super().__init__(f"Household spec has {len(findings)} error(s):\n{lines}")


class SpecWarning(UserWarning):
    """Warning category for validator warnings emitted while building a spec."""


@dataclass
class BuiltHousehold:
    """Handles to the agents a spec was built into.

    ``people`` maps person id to :class:`~life_model.people.person.Person`; ``items`` maps every
    item key (the item's ``id`` when given, else ``"<person>.<collection>[<n>]"`` in canonical
    order, e.g. ``"alex.accounts[0]"``) to the agent built for it.
    """

    model: LifeModel
    family: Family
    spec: s.HouseholdSpec
    people: dict[str, Any] = field(default_factory=dict)
    items: dict[str, Any] = field(default_factory=dict)
    life_events: Any = None
    #: Ids of homes whose purchase was skipped because the buyer had died; later events on them skip too.
    skipped_homes: set[str] = field(default_factory=set)
    #: The spec events applied to the running model (:mod:`life_model.spec.live`), validated and dated, in order.
    live_events: list[Any] = field(default_factory=list)

    def item(self, key: str) -> Any:
        """The agent built for ``key`` (``KeyError`` when absent)."""
        return self.items[key]


@dataclass
class PersonBuild:
    """What a fragment's person builder is called with (``SpecFragment.person_builders``), at one build stage
    (:data:`~life_model.spec.fragments.BUILD_STAGES`) for one person."""

    #: The household builder: its ``model``, ``spec``, ``built`` items, ``job_agent()`` and ``event_schedule()``.
    builder: "_Builder"
    #: The spec person.
    spec: Any
    #: The built ``Person`` (None at the ``person`` stage, before it is made).
    person: Any = None
    #: The stage's spec item: the job (``job``), the policy (``insurance``), the marriage (``marriage``: the
    #: ``relationships.marriages`` entry or the ``marry`` event); None at the other stages.
    item: Any = None
    #: The spouse (``marriage``).
    spouse: Any = None
    #: The build-time claim ages by ``(person id, program)`` (``public_pensions``); a builder removes the claims it
    #: builds.
    claims: "dict[tuple[str, str], float] | None" = None

    @property
    def model(self) -> LifeModel:
        return self.builder.model

    def register(self, collection: str, index: int, item: Any, agent: Any) -> None:
        """Record ``agent`` as built from the person's spec ``item`` (``<person>.<collection>[<index>]`` without an
        id), as the builder does for its own items."""
        self.builder._register(self.spec, collection, index, item, agent)

    @staticmethod
    def growth(value: float | str) -> float | None:
        """A spec growth rate as the core takes it (``"economy"``: None)."""
        return _growth(value)


@dataclass
class AccountBuild:
    """What a fragment's account builder is called with (``SpecFragment.account_builders``)."""

    #: The household builder (see :class:`PersonBuild`).
    builder: "_Builder"
    #: The spec person who owns the account.
    spec: Any
    #: Their built ``Person``.
    person: Any
    #: The spec account.
    account: Any
    #: The account's investment keyword arguments (``allocation``, ``expense_ratio_pct``), when the spec sets them.
    investment: dict[str, Any]

    @property
    def model(self) -> LifeModel:
        return self.builder.model

    @staticmethod
    def growth(value: float | str) -> float | None:
        """A spec growth rate as the core takes it (``"economy"``: None)."""
        return _growth(value)

    @staticmethod
    def situs(item: Any) -> dict[str, Any]:
        """The ``country=`` / ``currency=`` keyword arguments of a spec item that sets them."""
        return _situs(item)


# --- Canonical order -----------------------------------------------------------------------------

ACCOUNT_KIND_ORDER = (
    "bank",
    "cash_reserve",
    "fixed_income",
    "401k",
    "brokerage",
    "traditional_ira",
    "roth_ira",
    "hsa",
    "inherited_pretax",
    "inherited_roth",
    "pension",
    "annuity",
    "daf",
    "trust",
    "529",
)
DEBT_KIND_ORDER = ("car", "student", "credit_card", "heloc", "bridge_line", "unpaid_bills_debt")
INSURANCE_KIND_ORDER = (
    "life",
    "health",
    "disability",
    "ltc",
    "umbrella",
    "auto",
    "home",
    "renters",
    "flood",
    "earthquake",
)
#: Accounts built in step 4 (after banks, jobs and 401ks); 529s are built after children.
LATE_ACCOUNT_KINDS = ("529",)


def _content_key(item: s.SpecModel) -> str:
    return json.dumps(item.model_dump(mode="json", exclude_defaults=True), sort_keys=True)


def _kind_rank(item: s.SpecModel, order: tuple[str, ...]) -> int:
    kind = getattr(item, "kind", None)
    return order.index(kind) if kind in order else len(order)


def _sorted(items: Iterable[s.SpecModel], order: tuple[str, ...] = ()) -> list:
    def key(item):
        primary = 0 if getattr(item, "primary", False) else 1
        return (_kind_rank(item, order) if order else 0, primary, getattr(item, "id", None) or "", _content_key(item))

    return sorted(items, key=key)


def sorted_jobs(jobs: Iterable[Any]) -> list:
    """``jobs`` in canonical order: the W-2 jobs, then the person's business."""
    jobs = list(jobs)
    return _sorted(j for j in jobs if isinstance(j, s.Job)) + [j for j in jobs if not isinstance(j, s.Job)]


def sorted_housing(housing: Iterable[Any]) -> list:
    """``housing`` in canonical order: the homes as given, since the first is the main one, then the rentals."""
    housing = list(housing)
    return [h for h in housing if h.kind == "home"] + _sorted(h for h in housing if h.kind != "home")


def sorted_pensions(entries: Iterable[s.SpecModel]) -> list:
    """``public_pensions`` entries in canonical order: the countries' (fragment order), then by program."""
    order = [model for fragment in fragments.fragments() for model in fragment.public_pensions]
    return sorted(entries, key=lambda entry: (order.index(type(entry)), entry.program))


def sorted_elections(elections: Iterable[s.ElectionBase]) -> list:
    """``tax_elections`` in canonical order: by person, election and first year."""
    return sorted(elections, key=lambda made: (made.person, made.election, made.from_ or 0))


def people_order(spec: s.HouseholdSpec) -> list[str]:
    """Person ids in construction order: marriage heads (each followed by their spouse) in
    ``relationships`` order, then marry-event participants in event order, then the rest by id."""
    ordered: list[str] = []
    known = {p.id for p in spec.people}

    def add(pid: str) -> None:
        if pid in known and pid not in ordered:
            ordered.append(pid)

    for marriage in spec.relationships.marriages:
        add(marriage.spouses[0])
        add(marriage.spouses[1])
    for event in _sorted(spec.events):
        if isinstance(event, s.MarryEvent):
            add(event.person)
            add(event.spouse)
    for pid in sorted(known - set(ordered)):
        add(pid)
    return ordered


def canonical(spec: s.HouseholdSpec) -> s.HouseholdSpec:
    """A copy of ``spec`` with every list in the builder's canonical order.

    ``dump(canonical(spec))`` is what :func:`~life_model.spec.extract.spec_from_model` reproduces
    for a freshly built model, and two specs that differ only in list order canonicalize equally.
    Collections of entities are sorted; ordered values keep their order (vesting schedules, trust
    beneficiaries, marriage spouses, a person's contribution plans, whose order is the owner's priority, and their homes:
    :func:`sorted_housing`), except brokerage lots, which are sold
    FIFO and so are put in the order they were acquired in (year and month; lots of one month keep their order).
    An accepted warning of one place names it by ids (:func:`~life_model.spec.accepted.with_ids`).
    """
    from ..account.brokerage import acquisition_date
    from .residence import start_month

    by_id = {p.id: p for p in spec.people}
    start = (spec.meta.start_year, start_month(spec.meta) % 12 + 1)

    def lots_in_acquisition_order(account):
        # The order BrokerageAccount keeps them in, so that a built model extracts to the canonical spec.
        if not isinstance(account, s.BrokerageAccount) or not account.lots:
            return account
        lots = sorted(account.lots, key=lambda lot: acquisition_date(lot.acquired_year, lot.acquired_month, start))
        return account.model_copy(update={"lots": lots})

    people = []
    for pid in people_order(spec):
        p = by_id[pid]
        people.append(
            p.model_copy(
                update={
                    "jobs": sorted_jobs(p.jobs),
                    "accounts": _sorted([lots_in_acquisition_order(a) for a in p.accounts], ACCOUNT_KIND_ORDER),
                    "debts": _sorted(p.debts, DEBT_KIND_ORDER),
                    "housing": sorted_housing(p.housing),
                    "insurance": _sorted(p.insurance, INSURANCE_KIND_ORDER),
                    "giving": _sorted(p.giving),
                    "children": _sorted(p.children),
                    "dependents": _sorted(p.dependents),
                    "public_pensions": sorted_pensions(p.public_pensions),
                }
            )
        )
    ordered = spec.model_copy(
        update={
            "people": people,
            "tax_elections": sorted_elections(spec.tax_elections),
            "estimated_payments": sorted(spec.estimated_payments, key=lambda paid: paid.person)
            if spec.estimated_payments
            else None,
            "events": _sorted(spec.events),
        }
    )
    return with_ids(spec, ordered)


# --- Model creation ------------------------------------------------------------------------------

_ECONOMY_FIELDS = {
    "inflation_pct": "inflation",
    "wage_growth_pct": "wage_growth",
    "equity_return_pct": "equity_return",
    "bond_return_pct": "bond_return",
    "cash_yield_pct": "cash_yield",
    "home_appreciation_pct": "home_appreciation",
}


def economy_overrides(economy: s.Economy | None) -> dict[str, Any]:
    """Translate a spec ``economy`` block into config ``economy`` overrides (``_pct`` names dropped): the reporting
    currency's series, each ``currencies.<CODE>`` block's and the ``fx`` rates."""
    if economy is None:
        return {}
    out = _series_overrides(economy)
    if economy.cost_tables_year is not None:
        out["cost_tables_year"] = economy.cost_tables_year
    if economy.currencies:
        out["currencies"] = {code: _series_overrides(block) for code, block in economy.currencies.items()}
    if economy.fx is not None:
        fx: dict[str, Any] = {}
        if economy.fx.cost_pct is not None:
            fx["cost_pct"] = economy.fx.cost_pct
        if economy.fx.pairs:
            fx["pairs"] = {key: _fx_pair_overrides(pair) for key, pair in economy.fx.pairs.items()}
        if fx:
            out["fx"] = fx
    return out


def _fx_pair_overrides(pair: s.FxPair) -> dict[str, Any]:
    """A spec FX pair as config ``economy.fx.pairs`` entry (``volatility_pct`` is the config's ``volatility``)."""
    out: dict[str, Any] = {"rate": pair.rate}
    if pair.mode is not None:
        out["mode"] = pair.mode
    if pair.paths is not None:
        out["paths"] = dict(pair.paths)
    if pair.volatility_pct is not None:
        out["volatility"] = pair.volatility_pct
    if pair.equity_correlation is not None:
        out["equity_correlation"] = dict(pair.equity_correlation)
    return out


def _series_overrides(economy: "s.Economy | s.CurrencyEconomy") -> dict[str, Any]:
    """One currency's spec series as config overrides."""
    out: dict[str, Any] = {}
    if economy.mode is not None:
        out["mode"] = economy.mode
    for spec_name, config_name in _ECONOMY_FIELDS.items():
        value = getattr(economy, spec_name)
        if value is not None:
            out[config_name] = value
    if economy.paths is not None:
        out["paths"] = {_ECONOMY_FIELDS[name]: dict(years) for name, years in economy.paths.items()}
    if economy.earlier_years is not None:
        out["earlier_years"] = {_ECONOMY_FIELDS[name]: dict(years) for name, years in economy.earlier_years.items()}
    if economy.stochastic is not None:
        stochastic = {}
        for name, value in economy.stochastic.model_dump(exclude_none=True).items():
            stochastic[name.removesuffix("_pct")] = value
        if stochastic:
            out["stochastic"] = stochastic
    return out


def create_model(
    spec: s.HouseholdSpec,
    *,
    config: FinancialConfig | None = None,
    seed: int | None = None,
    collect_data: bool = True,
    apply_economy: bool = True,
    model_cls: type[LifeModel] = LifeModel,
    collect: str = "year",
    collect_positions: bool = False,
) -> LifeModel:
    """Create the (empty) :class:`LifeModel` for ``spec``: years, seed, scenario and economy.

    Args:
        spec: The household spec (only ``meta`` and ``economy`` are read here).
        config: Financial config to use (mutated when the spec sets a scenario or economy overrides
            and ``apply_economy`` is true). Defaults to a fresh copy of the packaged defaults.
        seed: Overrides ``meta.seed``.
        collect_data: Passed to ``LifeModel(collect_data=)``.
        apply_economy: When False, ``meta.scenario`` and ``economy`` are recorded but not applied:
            for callers that already applied them to ``config`` themselves (to overlay a
            scenario on a stochastic economy, say).
        model_cls: The ``LifeModel`` subclass to instantiate.
        collect: Passed to ``LifeModel(collect=)``: ``"month"`` also collects month-end rows
            (``RunResult.monthly_frame``).
        collect_positions: Record month-end balance-sheet positions for ``RunResult.monthly_positions``.
    """
    meta = spec.meta
    if config is None:
        config = FinancialConfig()
    if apply_economy:
        # Applied to the config *before* the model exists: the EconomyModel captures the config's
        # economy section (and caches the first year's rates) at construction.
        if meta.scenario is not None:
            from ..config.scenarios import get_scenario

            config.apply_scenario(meta.scenario, get_scenario(meta.scenario))
        overrides = economy_overrides(spec.economy)
        if overrides:
            # Keep the scenario name: the economy block refines the scenario rather than replacing it.
            config.apply_scenario(cast(str, config.scenario), {"economy": overrides})
    start_month = int(meta.start.split("-")[1]) if meta.start is not None else None
    model = model_cls(
        end_year=meta.end_year,
        start_year=meta.start_year,
        seed=meta.seed if seed is None else seed,
        config=config,
        collect_data=collect_data,
        start_month=start_month,
        collect=collect,
        reporting_currency=reporting_currency_of(meta),
        default_country=meta.default_country,
    )
    if collect_positions:
        model.collect_positions = True
    if start_month not in (None, 1) and blocks_of(spec):
        model.resume_year(meta.year_to_date_from or 1)
    return model


def reporting_currency_of(meta: s.Meta) -> str:
    """The ISO 4217 code ``meta`` reports in: ``meta.reporting_currency``, else the default country's currency.

    Raises :class:`~life_model.countries.UnknownCountryError` or
    :class:`~life_model.currency.UnknownCurrencyError` for an unknown code.
    """
    if meta.reporting_currency is not None:
        return get_currency(meta.reporting_currency).code
    return get_country(meta.default_country or default_country()).currency.code


def build_household(
    spec: s.HouseholdSpec,
    *,
    config: FinancialConfig | None = None,
    seed: int | None = None,
    collect_data: bool = True,
    check: bool = True,
    collect: str = "year",
    collect_positions: bool = False,
) -> BuiltHousehold:
    """:func:`create_model` + :func:`populate_model`, returning the agent handles."""
    _check(spec, config, check)
    model = create_model(
        spec, config=config, seed=seed, collect_data=collect_data, collect=collect, collect_positions=collect_positions
    )
    return _populate(model, spec)


def build_model(
    spec: s.HouseholdSpec,
    *,
    config: FinancialConfig | None = None,
    seed: int | None = None,
    collect_data: bool = True,
    check: bool = True,
    collect: str = "year",
    collect_positions: bool = False,
) -> LifeModel:
    """Build a ready-to-run :class:`LifeModel` from ``spec``.

    Args:
        spec: The household spec.
        config: Financial config (see :func:`create_model`).
        seed: Overrides ``meta.seed``.
        collect_data: Passed to ``LifeModel(collect_data=)``.
        check: Run the validator first: errors raise :class:`SpecValidationError`, warnings are
            emitted as :class:`SpecWarning`. When False only ``not_yet_supported`` fields are
            checked (they are always rejected, so the builder never silently drops one).
        collect: ``"year"`` (default) or ``"month"`` (also month-end rows; see :func:`create_model`).
        collect_positions: Record month-end balance-sheet positions for ``RunResult.monthly_positions``.

    Returns:
        The model; ``model.household`` holds the :class:`BuiltHousehold` handles.
    """
    return build_household(
        spec,
        config=config,
        seed=seed,
        collect_data=collect_data,
        check=check,
        collect=collect,
        collect_positions=collect_positions,
    ).model


def _check(spec: s.HouseholdSpec, config: FinancialConfig | None, check: bool) -> None:
    from .validate import ERROR, WARNING, not_yet_supported_findings, validate_spec

    if check:
        findings = validate_spec(spec, config=config)
    else:
        findings = not_yet_supported_findings(spec)
    errors = [f for f in findings if f.level == ERROR]
    if errors:
        raise SpecValidationError(errors)
    for finding in findings:
        if finding.level == WARNING:
            warnings.warn(f"{finding.path}: {finding.message}", SpecWarning, stacklevel=4)


# --- Population ----------------------------------------------------------------------------------


def _citizenships(entries: "list[str | s.Citizenship] | None") -> "list[Citizenship] | None":
    if entries is None:
        return None
    return [
        Citizenship(entry) if isinstance(entry, str) else Citizenship(entry.country, entry.from_, entry.kind)
        for entry in entries
    ]


def _opening_room(person: s.Person, account: s.RegisteredAccount) -> float | None:
    """The ``opening_room`` of ``account``, or the one given on another account that shares its room: the first account built
    opens the room for all of them."""
    from ..account.rules import shared_room

    if account.opening_room is not None:
        return account.opening_room
    room = shared_room(account.country, account.kind)
    others = (one for one in person.accounts if isinstance(one, s.RegisteredAccount) and one.opening_room is not None)
    return next((one.opening_room for one in others if room and shared_room(one.country, one.kind) == room), None)


def _situs(item: Any) -> dict[str, Any]:
    """The ``jurisdiction=`` / ``currency=`` keywords for an item's optional ``country`` / ``currency``:
    only those set, so an item without them constructs with the constructor's defaults."""
    out: dict[str, Any] = {}
    if getattr(item, "country", None) is not None:
        out["jurisdiction"] = item.country
    if getattr(item, "currency", None) is not None:
        out["currency"] = item.currency
    return out


def _shared(details: Mapping[str, Any], share: float) -> dict[str, Any]:
    """An income entry's ``details`` with ``share`` of each amount."""
    if share == 1.0:
        return dict(details)
    return {
        name: _shared(value, share)
        if isinstance(value, Mapping)
        else value
        if isinstance(value, str | bool)
        else value * share
        for name, value in details.items()
    }


def _growth(value: float | str) -> float | None:
    """Spec growth (percent or "economy") to the core convention (None follows the economy)."""
    return None if value == "economy" else float(value)


def _fractions(pcts: list[float] | None):
    from ..work.stock import VestingSchedule

    return None if pcts is None else VestingSchedule([p / 100 for p in pcts])


#: The terms only some kinds of policy have, each the spec field and the coverage class's argument of the same name.
COVERAGE_TERMS = (
    "oop_max_annual",
    "coinsurance_pct",
    "benefit_pct",
    "benefit_max_monthly",
    "elimination_months",
    "benefit_end_age",
    "premiums_pretax",
    "benefit_growth_pct",
    "lifetime_benefit_max",
    "waive_premium_in_claim",
)


class _Builder:
    """Stateful helper that builds one spec into one model (see the module docstring for the order)."""

    def __init__(self, model: LifeModel, spec: s.HouseholdSpec):
        self.model = model
        self.spec = spec
        model.registries.keep_order = True  # the canonical order, by id
        self.family = Family(
            model,
            withdrawal_order=None if spec.withdrawal_order is None else tuple(spec.withdrawal_order),
            withdrawal_floors=spec.withdrawal_floors,
        )
        self.built = BuiltHousehold(model=model, family=self.family, spec=spec)
        #: The country of a residence the spec gives without one: ``meta.default_country``, else the model's.
        self.default_country: str = spec.meta.default_country or model.default_country

    @classmethod
    def resume(cls, built: BuiltHousehold, spec: s.HouseholdSpec) -> "_Builder":
        """A builder around a household already built (``model.household``), for building an event's agents into
        the running model (:mod:`life_model.spec.live`): the same model, family and item map, reading ``spec`` (the
        built spec with the events applied since). Nothing is constructed."""
        builder = cls.__new__(cls)
        builder.model = built.model
        builder.spec = spec
        builder.family = built.family
        builder.built = built
        builder.default_country = spec.meta.default_country or built.model.default_country
        return builder

    # --- helpers ---

    def _register(self, person_spec: s.Person, collection: str, index: int, item: Any, agent: Any) -> None:
        key = getattr(item, "id", None) or f"{person_spec.id}.{collection}[{index}]"
        self.built.items[key] = agent
        self.deliver_item_blocks(item, agent)
        if getattr(item, "id", None) is not None:
            agent.spec_id = item.id
        if getattr(item, "primary", False):
            agent.spec_primary = True  # provenance for the extractor

    def person(self, pid: str):
        return self.built.people[pid]

    def build_stage(self, stage: str, p: s.Person, person: Any = None, **context: Any) -> dict[str, Any]:
        """Call every fragment's person builder for ``stage`` (``SpecFragment.person_builders``) with this person;
        returns the keyword arguments they give (the ``person``, ``job`` and ``insurance`` stages)."""
        arguments: dict[str, Any] = {}
        for build in fragments.person_builder_functions(stage):
            arguments.update(build(PersonBuild(self, p, person, **context)) or {})
        return arguments

    def build_stage_for_all(self, stage: str, **context: Any) -> None:
        """:meth:`build_stage` for every person, in people order."""
        for p in self.spec.people:
            self.build_stage(stage, p, self.person(p.id), **context)

    def start_spouse(self, person_spec: s.Person):
        """The person's spouse by a marriage in effect at the start (a joint account's co-owner), or None. The two are not
        married yet when the accounts they have at the start are built."""
        start = self.model.start_year
        for marriage in self.spec.relationships.marriages:
            if person_spec.id in marriage.spouses and (marriage.year is None or marriage.year <= start):
                other = next(pid for pid in marriage.spouses if pid != person_spec.id)
                return self.built.people[other]
        return None

    def job_agent(self, person_spec: s.Person, job_id: str | None):
        if job_id is None:
            return None
        for index, job in enumerate(person_spec.jobs):
            if job.id == job_id:
                return self.built.items[job.id or f"{person_spec.id}.jobs[{index}]"]
        agent = self.built.items.get(job_id) if job_id is not None else None
        if agent is None:
            raise ValueError(f"{person_spec.id}: unknown job {job_id!r}")
        return agent

    # --- people ---

    def build_person(self, p: s.Person):
        from ..people.person import Person, Spending
        from ..people.types import GenderAtBirth, MortalityMode

        if p.spending is None:
            # A spouse whose partner's spending holds the household budget spends nothing of their own.
            spending = Spending(model=self.model, base_annual=0.0, growth_pct=None)
            spending.spec_omitted = True  # provenance for the extractor
        else:
            spending = Spending(
                model=self.model,
                base_annual=p.spending.amount_annual,
                growth_pct=_growth(p.spending.growth_pct),
                categories=_spending_lines(p.spending.categories),
                schedule=[tuple(step) for step in p.spending.schedule] if p.spending.schedule else None,
                survivor_pct=p.spending.survivor_pct,
            )
        person = Person(
            family=self.family,
            name=p.name,
            age=p.age,
            retirement_age=p.retirement_age,
            spending=spending,
            gender=GenderAtBirth(p.gender),
            mortality_mode=MortalityMode(p.mortality),
            death_age=p.death_age,
            **self.residence(p),
            birth=p.birth,
            birth_day=p.birth_day,
            citizenships=_citizenships(p.citizenship),
            prior_residence={lived.country: lived.years for lived in p.prior_residence or ()},
            unpaid_bills_debt=sum((debt.balance for debt in p.debts if isinstance(debt, s.UnpaidBills)), 0.0),
        )
        person.spec_id = p.id
        self.built.people[p.id] = person
        widowed = [entry for entry in self.spec.relationships.widowed or () if entry.person == p.id]
        if widowed:
            last = max(widowed, key=lambda entry: (entry.year, entry.month or 1))
            person.spouse_death_year, person.spouse_death_month = last.year, last.month
        self.build_stage("person", p, person)
        self.deliver_pension_entries(person, p)
        self.make_elections(person, p)
        self.open_tax_balances(person, p)
        return person

    @staticmethod
    def open_tax_balances(person, p: s.Person) -> None:
        """Put the balance due or the refund of the person's last return on their balances for its country, to be settled
        in the month that system settles in."""
        from ..people.payment_unit import name_balance_labels, set_tax_balance

        for balance in p.tax_balances or ():
            system = get_country(balance.country).tax_system
            for label, amount in zip(name_balance_labels(system, person), (balance.due, balance.refund), strict=True):
                if amount:
                    set_tax_balance(person, label, amount)

    @staticmethod
    def deliver_pension_entries(person, p: s.Person) -> None:
        """Give each of the spec person's ``public_pensions`` entries to their profile for the program's country
        (``CountryProfile.pension_inputs``), connecting the country to them."""
        for entry in p.public_pensions:
            owner = fragments.owner_of(type(entry), "public_pensions")
            person.connect_country(owner.country).pension_inputs[entry.program] = entry

    def make_elections(self, person, p: s.Person) -> None:
        """Make each of the household's ``tax_elections`` the spec person makes on their profile for the election's
        country (``CountryProfile.elect``), connecting the country to them."""
        for made in self.spec.tax_elections:
            if made.person == p.id:
                owner = fragments.owner_of(type(made), "elections")
                profile = person.connect_country(owner.country)
                profile.elect(made.election, made.value, first_year=made.from_, last_year=made.until)

    @staticmethod
    def deliver_item_blocks(item: Any, agent: Any) -> None:
        """Give each country block the spec item sets (``SpecFragment.item_blocks``: ``jobs[].canada``) to the agent
        built from it, as ``agent.country_blocks[<country>]`` (:func:`life_model.countries.item_block`)."""
        for fragment in fragments.fragments():
            if not fragment.item_blocks or agent is None:
                continue
            block = getattr(item, fragment.block_field, None)
            if block is not None:
                agent.__dict__.setdefault("country_blocks", {})[fragment.country] = block

    # --- residence ---

    def residence(self, p: s.Person) -> dict[str, Any]:
        """``Person``'s residence keywords: where they live in the first month, and the ``residency`` of the moves
        after it."""
        first, *moves = residences(p, self.spec.meta)
        return {
            "jurisdiction": self.jurisdiction(first.country, first.regions),
            "residency": [
                (f"{move.month // 12}-{move.month % 12 + 1:02d}", self.jurisdiction(move.country, move.regions))
                for move in moves
            ],
        }

    def jurisdiction(self, country: str | None, regions: dict[str, str]) -> Jurisdiction:
        """The jurisdiction for ``country`` (unset: :func:`~life_model.spec.residence.residence_country`'s) and its
        region field (a residence without a region in the country whose fragment keeps ``meta.default_state`` is in
        that state). A real country the engine cannot simulate raises ``UnsupportedCountryError``."""
        country = residence_country(country, regions, self.default_country)
        field = fragments.region_field(country) if country == default_region_country() else None
        if field is not None and set(regions) <= {field}:  # the person's own check needs a state's tax pack
            return Jurisdiction(country, regions.get(field, self.spec.meta.default_state))
        place = parse_jurisdiction(country, **regions)
        require_supported(place.country)
        return place

    def move_destination(self, event: s.MoveEvent):
        """A move's new residence, or None when it names none."""
        regions = fragments.region_values(event)
        return self.jurisdiction(event.country, regions) if event.country is not None or regions else None

    def spending_budget(self, spending: s.Spending):
        """A spec spending block as the core ``SpendingBudget`` a move's ``new_spending`` replaces a budget with."""
        from ..people.person import SpendingBudget

        return SpendingBudget(
            base_annual=spending.amount_annual,
            growth_pct=_growth(spending.growth_pct),
            categories=_spending_lines(spending.categories),
            schedule=[tuple(step) for step in spending.schedule] if spending.schedule else None,
            # A new budget that does not give the percent keeps the current one.
            survivor_pct=spending.survivor_pct if "survivor_pct" in spending.model_fields_set else None,
        )

    # --- jobs ---

    def build_job(self, person, job: s.Job):
        from ..work.job import Bonus, Job, Salary

        structured = job.bonus_fixed_annual is not None or job.bonus_range_pct is not None or job.signon_bonus > 0
        salary = Salary(
            self.model,
            base_annual=job.salary_annual,
            raise_pct=_growth(job.raise_pct),
            bonus_pct=0.0 if structured else job.bonus_pct,
            bonus=Bonus(
                target_pct=job.bonus_pct,
                fixed_annual=job.bonus_fixed_annual or 0.0,
                range_pct=job.bonus_range_pct,
                signon=job.signon_bonus,
            )
            if structured
            else None,
            raises=job.raises,
        )
        built = Job(
            person,
            company=job.company,
            role=job.role,
            salary=salary,
            **self.build_stage("job", self.spec.person(person.spec_id), person, item=job),
            start_year=job.start_year,
            end_year=job.end_year,
            remote_from=job.remote_from,
            detached=bool(job.detached),
            covered_by_agreement=job.covered_by_agreement,
            **_situs(job),
        )
        built.years_of_service = job.years_of_service or 0
        if job.last_year_payroll_wages:
            built.note_payroll_wages(self.model.start_year - 1, job.last_year_payroll_wages)
        return built

    def build_stock_compensation(self, job_agent, job: s.Job) -> None:
        """The job's stock compensation: its ``stock_plan`` and its ``espp``, whose stock grows alike."""
        if job.stock_plan is not None:
            self.build_stock_plan(job_agent, job.stock_plan)
        espp = job.espp
        if espp is not None:
            from ..work.stock import ESPP

            ESPP(
                job_agent,
                contribution_pct=espp.contribution_pct,
                discount_pct=espp.discount_pct,
                purchase_months=espp.purchase_months,
                lookback=espp.lookback,
                disposition=espp.disposition,
                growth_pct=None if job.stock_plan is None else _growth(job.stock_plan.growth_pct),
            ).resume_offering(
                set_aside=espp.set_aside or 0.0,
                offering_price_pct=espp.offering_price_pct,
                bought_this_year=espp.bought_this_year or 0.0,
            )

    def build_stock_plan(self, job_agent, plan: s.StockPlan):
        from ..work.stock import StockGrant, StockOption, StockPlan

        return StockPlan(
            job_agent,
            options=[
                StockOption(
                    kind=o.kind,
                    exercise_year=o.exercise_year,
                    exercise_cost=o.exercise_cost,
                    value=o.value,
                    sell_at_exercise=o.sell_at_exercise,
                )
                for o in plan.options
            ],
            signon_value=plan.signon_value,
            refresher_value=plan.refresher_value,
            refresher_start_year=plan.refresher_start_year,
            refresher_growth_pct=plan.refresher_growth_pct,
            schedule=_fractions(plan.vesting_schedule_pct),
            signon_schedule=_fractions(plan.signon_vesting_schedule_pct),
            disposition=plan.disposition,
            growth_pct=_growth(plan.growth_pct),
            existing_grants=[
                StockGrant(
                    value_at_grant=g.value,
                    grant_year=g.grant_year,
                    schedule=_fractions(g.vesting_schedule_pct),
                    unvested_value=g.unvested_value,
                )
                for g in plan.existing_grants or ()
            ],
        )

    # --- accounts ---

    def event_schedule(self):
        """The shared schedule for spec events and account releases."""
        from ..lifeevents import LifeEvents

        if self.built.life_events is None:
            self.built.life_events = LifeEvents(self.model)
        return self.built.life_events

    def build_account(self, person, person_spec: s.Person, account: Any):
        kind = account.kind
        invest = {}
        if getattr(account, "allocation_pct", None) is not None:
            invest["allocation"] = dict(account.allocation_pct)
        if getattr(account, "expense_ratio_pct", None) is not None:
            invest["expense_ratio_pct"] = account.expense_ratio_pct
        joint_owner = self.start_spouse(person_spec) if getattr(account, "joint", False) else None
        if joint_owner is None and getattr(account, "joint", False):
            raise ValueError(f"{person_spec.id}: a joint account needs a marriage in effect at the start")
        if kind == "bank":
            from ..account.bank import BankAccount

            return BankAccount(
                person,
                company=account.company,
                type=account.type,
                balance=account.balance,
                interest_pct=_growth(account.interest_pct),
                compounding=account.compounding,
                reserve=account.reserve,
                joint_owner=joint_owner,
                joint_primary=account.primary and joint_owner is not None,
                **_situs(account),
            )
        if kind == "fixed_income":
            from ..account.fixed_income import FixedIncomeHolding

            return FixedIncomeHolding(
                person,
                kind=account.instrument,
                face=account.face,
                rate_pct=account.rate_pct,
                maturity=account.maturity,
                purchased=account.purchased,
                state_tax_exempt=account.state_tax_exempt,
                tax_exempt=account.tax_exempt,
                early_withdrawal_penalty_months=account.early_withdrawal_penalty_months,
                reserve=account.reserve,
                name=account.name,
                accrued_interest=account.accrued_interest,
                cost_basis=account.cost_basis,
                **_situs(account),
            )
        if kind == "cash_reserve":
            from ..account.cash_reserve import CashReserve

            return CashReserve(
                person,
                name=account.name,
                amount=account.balance,
                schedule=self.event_schedule(),
                release_on=account.release_on,
                interest_pct=account.interest_pct,
                **_situs(account),
            )
        if kind == "brokerage":
            from ..account.brokerage import BrokerageAccount, Lot, acquisition_date

            lots = None
            if account.lots is not None:
                now = (self.model.year, self.model.month)
                lots = []
                for lot in account.lots:
                    year, month = acquisition_date(lot.acquired_year, lot.acquired_month, now)
                    lots.append(Lot(lot.value, lot.cost_basis, f"{year:04d}-{month:02d}"))
            return BrokerageAccount(
                person,
                company=account.company,
                balance=account.balance or 0.0,
                lots=lots,
                growth_pct=_growth(account.growth_pct),
                dividend_yield_pct=account.dividend_yield_pct,
                reinvest_dividends=account.reinvest_dividends,
                joint_owner=joint_owner,
                security=account.security,
                community_property=account.community_property,
                **invest,
                **_situs(account),
            )
        if kind == "pension":
            from ..account.pension import Pension

            pension = Pension(
                owner=person,
                company=account.company,
                vesting_years=account.vesting_years,
                benefit_annual=account.benefit_annual,
                start_age=account.start_age,
                cola_pct=account.cola_pct,
                survivor_pct=account.survivor_pct,
                years_of_service=account.years_of_service,
                benefit_multiplier_pct=account.benefit_multiplier_pct,
                final_salary_annual=account.final_salary_annual,
                job=self.job_agent(person_spec, account.job) if account.job is not None else None,
                salary_history=account.salary_history_annual,
                final_average_years=account.final_average_years,
                normal_retirement_age=account.normal_retirement_age,
                early_reduction_pct_per_year=account.early_retirement_reduction_pct or 0.0,
                survivor_reduction=account.survivor_reduction_pct,
                employee_basis=account.employee_basis,
                lump_sum=account.lump_sum_option,
                lump_sum_amount=account.lump_sum_amount,
                lump_sum_rate_pct=account.lump_sum_rate_pct,
                rollover_account=self.built.items[account.rollover_account]
                if account.rollover_account is not None
                else None,
                payout_start=account.payout_start,
                **_situs(account),
            )
            pension.accrues_service = account.accrues_service
            return pension
        if kind == "annuity":
            from ..insurance.annuity import Annuity, AnnuityPayoutType, AnnuityType

            joint = self.person(account.joint_annuitant) if account.joint_annuitant is not None else None
            payout_type = AnnuityPayoutType[account.payout_type.upper()]
            if account.in_payout and payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR:
                widowed = person.spouse_death_year is not None
                joint = joint or person.spouse or self.start_spouse(person_spec)
                if joint.is_deceased if joint is not None else widowed:
                    # Nothing follows the owner's payments, which are the same for as long as they live.
                    payout_type, joint = AnnuityPayoutType.LIFE_ONLY, None
            return Annuity(
                owner=person,
                annuity_type=AnnuityType[account.annuity_type.upper()],
                balance=account.balance,
                rate_pct=account.interest_pct,
                payout_type=payout_type,
                payout_start_age=account.payout_start_age,
                payout_monthly=account.payout_monthly,
                period_certain_years=account.period_certain_years,
                surrender_charge_years=account.surrender_charge_years,
                surrender_charge_pct=account.surrender_charge_pct,
                joint_annuitant=joint,
                survivor_pct=account.survivor_pct,
                basis=account.basis,
                purchase_year=account.purchase_year,
                qualified=account.qualified,
                in_payout=account.in_payout,
                cola_pct=account.cola_pct,
                payments_left=account.payments_left,
                annuitant_deceased=account.annuitant_deceased,
                exclusion_pct=account.exclusion_pct,
                payout_start=account.payout_start,
                **_situs(account),
            )
        if kind == "daf":
            from ..charity.daf import DonorAdvisedFund

            return DonorAdvisedFund(
                person=person,
                fund_name=account.name,
                balance=account.balance,
                growth_rate=account.growth_pct,
                management_fee=account.management_fee_pct,
                distribution_rate=account.distribution_pct,
                **_situs(account),
            )
        if kind == "trust":
            from ..estate.trust import Trust, TrustType

            return Trust(
                grantor=person,
                trust_type=TrustType(account.trust_type),
                beneficiaries=[self.person(pid) for pid in account.beneficiaries],
                name=account.name,
                balance=account.balance,
                growth_rate=_growth(account.growth_pct),
                asset_class=account.asset_class,
                **_situs(account),
            )
        build = fragments.account_builder(kind)
        if build is not None:
            return build(AccountBuild(self, person_spec, person, account, invest))
        if isinstance(account, s.RegisteredAccount):
            from ..account.registered import RegisteredAccount

            return RegisteredAccount(
                person,
                kind=account.kind,
                country=account.country,
                balance=account.balance,
                basis=account.basis,
                growth_pct=_growth(account.growth_pct),
                opening_room=_opening_room(person_spec, account),
                **invest,
                **_situs(account),
            )
        raise NotImplementedError(f"account kind {kind!r} is not supported by the builder")

    # --- debts, housing, insurance ---

    @staticmethod
    def _loan_terms(loan: Any) -> dict[str, Any]:
        """The statement inputs every amortizing loan takes."""
        return {
            "original_amount": loan.original_amount,
            "term_years": loan.term_years,
            "rate_pct": loan.rate_pct,
            "current_balance": loan.balance,
            "payment_monthly": loan.payment_monthly,
            "term_months": loan.term_months,
            "origination": loan.origination,
            "payments_made": loan.payments_made,
            "remaining_months": loan.remaining_months,
            "extra_principal_monthly": loan.extra_principal_monthly,
            "schedule": loan.schedule,
        }

    @staticmethod
    def _remember_loan(agent, loan: Any):
        """Provenance for the extractor: the statement fields as entered."""
        agent.spec_loan_inputs = {name: getattr(loan, name) for name in s._LoanTerms.model_fields}
        return agent

    def build_debt(self, person, debt: Any):
        if debt.kind == "car":
            from ..debt.car_loan import CarLoan

            return self._remember_loan(
                CarLoan(owner=person, name=debt.name, **self._loan_terms(debt), **_situs(debt)), debt
            )
        if debt.kind == "student":
            from ..debt.student_loan import StudentLoan, StudentLoanRepaymentPlan, StudentLoanType

            loan = StudentLoan(
                owner=person,
                loan_type=StudentLoanType[debt.loan_type.upper()],
                school_name=debt.school,
                in_deferment=debt.in_deferment,
                repayment_plan=StudentLoanRepaymentPlan[debt.repayment_plan.upper()],
                deferment_until=debt.deferment_until,
                qualifying_payments=debt.qualifying_payments,
                **self._loan_terms(debt),
                **_situs(debt),
            )
            if debt.inherited:
                loan.borrower = None  # (somebody who has died)
            return self._remember_loan(loan, debt)
        if debt.kind == "credit_card":
            from ..debt.credit_card import CreditCard, CreditCardType, PaymentStrategy

            return CreditCard(
                owner=person,
                name=debt.name,
                credit_limit=debt.credit_limit,
                balance=debt.balance,
                rate_pct=debt.rate_pct,
                minimum_payment_pct=debt.minimum_payment_pct,
                card_type=CreditCardType[debt.card_type.upper()] if debt.card_type is not None else None,
                payment_strategy=PaymentStrategy(debt.payment_strategy),
                payment_monthly=debt.payment_monthly,
                spending_charge_pct=debt.spending_charged_pct,
                **_situs(debt),
            )
        if debt.kind == "heloc":
            from ..debt.credit_card import PaymentStrategy
            from ..debt.heloc import HomeEquityLine

            return HomeEquityLine(
                owner=person,
                home=self.built.items[debt.home],
                credit_limit=debt.credit_limit,
                balance=debt.balance,
                rate_pct=debt.rate_pct,
                improvement_balance=debt.improvement_balance,
                payment_strategy=PaymentStrategy(debt.payment_strategy),
                payment_monthly=debt.payment_monthly,
                name=debt.name,
            )
        if debt.kind == "bridge_line":
            from ..debt.bridge import DatedBridgeLine

            return DatedBridgeLine(
                owner=person,
                home=self.built.items[debt.home],
                credit_limit=debt.credit_limit,
                rate_pct=debt.rate_pct,
                name=debt.name,
                drawn_principal=debt.drawn_principal,
                accrued_interest=debt.accrued_interest,
                accrued_through=debt.accrued_through,
                interest_mode=debt.interest_mode,
                capitalized_interest=debt.capitalized_interest,
                maturity=debt.maturity,
            )
        raise NotImplementedError(f"debt kind {debt.kind!r} is not supported by the builder")

    def build_home(self, person, home: s.Home, *, purchase: "HomePurchase | None" = None):
        """The home, already owned, or bought now with a ``purchase``."""
        from ..housing.home import Home, HomeExpenses, Mortgage, OriginalSchedule

        mortgage = None
        if home.mortgage is not None:
            m = home.mortgage
            terms = self._loan_terms(m)
            original_schedule = m.original_schedule
            privilege = m.prepayment_privilege
            as_of = date(self.model.year, self.model.month, 1)
            mortgage = Mortgage(
                start_year=self.model.year,
                pmi=m.pmi,
                pmi_monthly=m.pmi_monthly,
                upfront_insurance=m.upfront_insurance,
                upfront_insurance_kind=m.upfront_insurance_kind,
                appraised_value=m.appraised_value,
                escrow_monthly=m.escrow_monthly,
                rate_compounding=m.rate_compounding,
                original_schedule=(
                    None if original_schedule is None else OriginalSchedule(**original_schedule.model_dump())
                ),
                acquisition_debt=m.acquisition_debt,
                grandfathered_debt=m.grandfathered_debt,
                prepayment_privilege=(
                    None
                    if privilege is None
                    else prepayment_privilege(privilege, as_of=as_of, default_basis=m.original_amount)
                ),
                **terms,
            )
            self._remember_loan(mortgage, m)
            mortgage.spec_prepayment_privilege = privilege
        e = home.expenses
        expenses = HomeExpenses(
            model=self.model,
            property_tax_pct=e.property_tax_pct,
            insurance_pct=e.insurance_pct,
            maintenance_annual=e.maintenance_annual,
            maintenance_growth_pct=_growth(e.maintenance_growth_pct),
            improvement_annual=e.improvement_annual,
            improvement_growth_pct=_growth(e.improvement_growth_pct),
            hoa_annual=e.hoa_monthly * 12,
            hoa_growth_pct=_growth(e.hoa_growth_pct),
            property_tax_annual=e.property_tax_annual,
            property_tax_growth_pct=_growth(e.property_tax_growth_pct),
            assessed_value=e.assessed_value,
            assessment_growth_cap_pct=e.assessment_growth_cap_pct,
            insurance_annual=e.insurance_annual,
            insurance_growth_pct=_growth(e.insurance_growth_pct),
        )
        return Home(
            owner=person,
            name=home.name,
            purchase_price=home.purchase_price,
            value_growth_pct=_growth(home.value_growth_pct),
            mortgage=mortgage,
            expenses=expenses,
            purchase=purchase,
            current_value=home.current_value,
            cost_basis=home.cost_basis,
            purchase_year=home.purchase_year,
            joint=home.joint,
            community_property=home.community_property,
            inherited_from=home.inherited_from,
            **_situs(home),
        )

    def build_rental(self, person, rental: s.Rental):
        from ..housing.apartment import Apartment

        return Apartment(
            owner=person,
            name=rental.name,
            rent_monthly=rental.rent_monthly,
            rent_growth_pct=_growth(rental.rent_growth_pct),
            kept_by_heir=rental.kept_by_heir,
            **_situs(rental),
        )

    def build_housing(self, person, item: Any):
        if item.kind == "home":
            return self.build_home(person, item)
        return self.build_rental(person, item)

    def build_insurance(self, person, policy: Any):
        if policy.kind == "life":
            from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType, PremiumIncreaseType

            if policy.premium_schedule == "level":
                increase: float | PremiumIncreaseType | None = PremiumIncreaseType.LEVEL
            elif policy.premium_schedule == "age_banded":
                increase = PremiumIncreaseType.AGE_BANDED
            else:
                increase = policy.premium_increase_pct
            return LifeInsurance(
                owner=person,
                policy_type=LifeInsuranceType[policy.policy.upper()],
                death_benefit=policy.death_benefit,
                premium_monthly=policy.premium_monthly,
                term_years=policy.term_years,
                premium_increase_rate=increase,
                cash_value_growth_pct=policy.cash_value_growth_pct,
                loan_interest_pct=policy.loan_interest_pct,
                max_missed_payments=policy.max_missed_payments,
                beneficiary=self.person(policy.beneficiary) if policy.beneficiary is not None else None,
                issue_year=policy.issue_year,
                issue_month=policy.issue_month,
                cash_value=policy.cash_value or 0.0,
                loan_balance=policy.loan_balance or 0.0,
                premiums_paid=policy.premiums_paid,
                **_situs(policy),
            )
        from ..insurance.coverage import InsuranceType, coverage_for
        from ..insurance.general_insurance import Insurance

        terms = {name: getattr(policy, name) for name in COVERAGE_TERMS if name in type(policy).model_fields}
        terms |= self.build_stage("insurance", self.spec.person(person.spec_id), person, item=policy)
        insurance_type = InsuranceType["LONG_TERM_CARE" if policy.kind == "ltc" else policy.kind.upper()]
        built = Insurance(
            owner=person,
            coverage=coverage_for(insurance_type, **terms),
            company=policy.company,
            premium_annual=policy.premium_annual,
            coverage_amount=policy.coverage_amount,
            deductible=policy.deductible,
            coverage_start_age=policy.coverage_start_age,
            coverage_end_age=policy.coverage_end_age,
            premium_increase_pct=policy.premium_increase_pct,
            max_claims_per_year=policy.max_claims_per_year,
            **_situs(policy),
        )
        if policy.began_in is not None:
            built.policy_start_year = policy.began_in
        built.stat_claims_paid_out = getattr(policy, "lifetime_benefit_paid", None) or 0.0
        claim = getattr(policy, "claim", None)
        if claim is not None:
            built.coverage.claim = (month_index(*_year_month(claim.paid_from)), claim.benefit_monthly)
        return built

    # --- SS, healthcare, giving ---

    @staticmethod
    def build_public_pension_claim(person, program: str, claim_age: float):
        """The person's claim on a registered public pension ``program`` other than Social Security (a
        ``claim_public_pension`` event), from ``claim_age``."""
        from ..insurance.public_pension import PublicPensionClaim

        return PublicPensionClaim(person, program, claim_age=claim_age)

    def build_donation(self, person, donation: s.Donation):
        from ..charity.donation import Donation, DonationType

        return Donation(
            person=person,
            charity_name=donation.charity,
            annual_amount=donation.amount_annual,
            donation_type=DonationType[donation.donation_type.upper()],
            qualified_charity=donation.qualified_charity,
            frequency_years=donation.frequency_years,
            start_year=donation.start_year,
            end_year=donation.end_year,
        )

    # --- standing savings policies ---

    def attach_policies(self, person, p: s.Person) -> None:
        """Attach the person's contribution plans and savings sweep, then each country's policies (the ``policies``
        build stage)."""
        from ..policies import MAX, ContributionPlan, SavingsPolicy

        for plan in p.contribution_plans or ():
            if plan.profit_pct is not None:
                continue  # the business's own contribution, which the "plans" stage attached to it
            account = self.built.items[plan.account]
            end = plan.end
            default_end = None
            if plan.until_age is not None:
                year, month = person.get_period_at_age(plan.until_age)
                end = (year, month - 1) if month > 1 else (year - 1, 12)
            elif end is None:
                default_end = _college_end(account)
                end = default_end
            core_plan = ContributionPlan(
                account,
                amount_annual=MAX if plan.max_out else plan.amount_annual,
                pct_of_pay=plan.pay_pct,
                source=plan.source,
                months=plan.months,
                bucket=plan.bucket,
                start=plan.start,
                end=end,
            )
            # Provenance for the extractor: the window as written (until_age, or no end for a 529's default).
            core_plan.spec_window = (plan.start, plan.end, plan.until_age)
            person.add_contribution_plan(core_plan)
        savings = p.savings_policy
        if savings is not None:
            person.savings_policy = SavingsPolicy(
                cash_floor=savings.cash_floor,
                sweep_to=self.built.items[savings.sweep_to],
                source_bank=self.built.items[savings.source_bank] if savings.source_bank is not None else None,
                start_year=savings.start_year,
                end_year=savings.end_year,
            )
        self.build_stage("policies", p, person)

    def arrange_accounts(self, p: s.Person) -> None:
        """Put the person's like accounts in the order ``account_order`` gives them."""
        wanted = [self.built.items[one] for one in p.account_order or ()]
        for alike in self.model.registries.like_accounts(self.person(p.id)) if wanted else ():
            named = [one for one in wanted if any(one is other for other in alike)]
            if len(named) == len(alike):
                self.model.registries.arrange(named)

    # --- a year under way ---

    def resume_year(self) -> None:
        """Give everyone and everything the first year's figures from before the run (the ``year_to_date`` blocks): the
        people's income first, which other figures go by."""

        def figures(item: Any) -> dict[str, Any]:
            block = getattr(item, "year_to_date", None)
            found = {} if block is None else block.figures()
            if "ended_insurance" in found:
                found["ended_insurance"] = [_ended_insurance(one) for one in found["ended_insurance"]]
            return found

        since = month_index(self.model.year, self.model.first_month_of_year)
        for p in self.spec.people:
            person = self.person(p.id)
            lived = [one for one in residences_since(p, self.spec.meta, since) if one.month < self.model.month_index]
            person.lived_before({one.month: self.jurisdiction(one.country, one.regions) for one in lived})
            for number, sold in enumerate(figures(p).get("homes_sold", ())):
                self._register(p, "sold", number, sold, self.build_sold_home(person, sold))
            self.resume_income(person, figures(p))
        for p in self.spec.people:
            for item, agent in self.agents_of(p, "jobs"):
                agent.resume_year(figures(item))
        for p in self.spec.people:
            person = self.person(p.id)
            for collection in ("accounts", "debts", "housing", "insurance", "children", "giving", "public_pensions"):
                for item, agent in self.agents_of(p, collection):
                    agent.resume_year(figures(item))
                    mortgage = getattr(agent, "mortgage", None)
                    if mortgage is not None:
                        mortgage.resume_year(figures(item.mortgage))
            self.resume_rooms(p, person)
            self.resume_healthcare(person, figures(p.healthcare))
            written = (plan for plan in p.contribution_plans or () if plan.profit_pct is None)
            for spec_plan, plan in zip(written, person.contribution_plans, strict=True):
                plan.resume_year(self.model.year, contributed_by_plan(p, spec_plan))
        self.build_stage_for_all("year_to_date")

    @staticmethod
    def resume_rooms(p: s.Person, person) -> None:
        """Count what the person's registered accounts took in this year against the room they share, where no block says what
        counts against it."""
        from ..account.rules import contributed_to_room

        said = set()
        accounts = [one for one in p.accounts if isinstance(one, s.RegisteredAccount) and one.year_to_date is not None]
        held = person.model.registries.registered_accounts.get_items(person)
        kinds = {one.kind.code: one.kind for one in held}
        for account in accounts:
            if account.year_to_date.room_contributed is not None:
                kind = kinds[account.kind]
                said.add((kind.country, kind.room_key()))
        for account in held:
            key, state = (account.kind.country, account.kind.room_key()), account.room_state()
            if state is not None and key not in said:
                said.add(key)
                state.contributed = contributed_to_room(person, account.kind)
                state.lifetime += state.contributed

    def build_sold_home(self, person, sold: Any):
        """A home sold in an earlier month of a year under way, for what the year's return reads of it: what was paid on it,
        its mortgage and its lines of credit until the sale."""
        from ..debt.heloc import HomeEquityLine

        def owed(loan: Any) -> float:
            return max((1.0, *(loan.balances or {}).values()))

        mortgage = None
        if (loan := sold.mortgage) is not None:
            terms = {"original_amount": owed(loan), "balance": owed(loan), "rate_pct": 0, "schedule": "statement"}
            terms |= {"term_months": loan.term_months or 360, "remaining_months": loan.term_months or 360}
            insurance = {name: getattr(loan, name) for name in ("upfront_insurance", "upfront_insurance_kind")}
            mortgage = s.Mortgage(
                **terms, origination=loan.taken_out, grandfathered_debt=loan.grandfathered_debt, **insurance
            )
        home = self.build_home(
            person,
            s.Home(
                kind="home",
                name=sold.name or "Home sold",
                purchase_price=1,
                purchase_year=sold.bought,
                joint=sold.joint,
                mortgage=mortgage,
                expenses=s.HomeExpenses(),
                country=sold.country,
                currency=sold.currency,
            ),
        )
        home.spec_id = sold.id
        if sold.main:
            home.rank = min(one.rank for one in person.homes) - 1
        home.resume_year({"property_tax_paid": sold.property_tax_paid or 0.0})
        lines = []
        for line in sold.lines or ():
            all_of_it = {"credit_limit": owed(line), "balance": owed(line), "improvement_balance": owed(line)}
            lines.append(HomeEquityLine(owner=person, home=home, rate_pct=0, **all_of_it))
        for loan, agent in [(sold.mortgage, home.mortgage), *zip(sold.lines or (), lines, strict=True)]:
            if agent is not None:
                paid = {"interest_paid": 0.0, "insurance_paid": 0.0, "balances": {}, **loan.figures()}
                ended = [_ended_insurance(one) for one in paid.get("ended_insurance", ())]
                names = ("interest_paid", "insurance_paid", "balances", "home_debt")
                figures = {name: paid[name] for name in names if name in paid}
                agent.resume_year({**figures, **({"ended_insurance": ended} if ended else {})})
        home.sold_before_the_run(sold.month, lines)
        return home

    def agents_of(self, p: s.Person, collection: str) -> "Iterator[tuple[Any, Any]]":
        """The items of a person's ``collection`` that have an agent, each with its."""
        for index, item in enumerate(getattr(p, collection)):
            agent = self.built.items.get(getattr(item, "id", None) or f"{p.id}.{collection}[{index}]")
            if agent is not None:
                yield item, agent

    def resume_income(self, person, figures: dict[str, Any]) -> None:
        """The person's income of the year before the run, with what else its return reads from their ledger. One without a
        month was paid evenly over all of them."""
        from ..tax.income import IncomeEntry, IncomeType
        from .year_to_date import DEFAULT_SOURCES

        income, year = person.income, self.model.year
        months = range(self.model.first_month_of_year, self.model.month)
        payments = [
            (paid, month)
            for paid in figures.get("income", ())
            for month in (months if paid.month is None else (paid.month,))
        ]
        for one, month in payments:
            share = 1.0 / len(months) if one.month is None else 1.0
            payer = None if one.item is None else self.built.items.get(one.item)  # (earmarked cash is built last)
            currency = one.currency or getattr(payer, "currency", None) or person.currency
            place = getattr(payer, "jurisdiction", None) or person.residence_at(year, month)
            kind = IncomeType(one.type)
            source = one.source or DEFAULT_SOURCES.get(kind)
            details = _shared(one.details or {}, share)
            if source == DEFAULT_SOURCES[IncomeType.WAGES] and payer is not None:
                details.setdefault("gross", (one.payroll_wages or one.amount or 0.0) * share)
            entry = IncomeEntry(
                kind,
                (one.amount or 0.0) * share,
                (one.payroll_wages or 0.0) * share,
                (one.received or 0.0) * share,
                source=source,
                month=month,
                currency=currency,
                source_country=one.country or place.country,
                year=None if currency == income.legacy_currency else year,
                attributes=details or None,
                origin=payer,
            )
            income.append(entry)
        income.penalties_by_source.update(figures.get("penalties", {}))
        income.memos.update(figures.get("other_amounts", {}))
        income.touch()

    def resume_healthcare(self, person, figures: dict[str, Any]) -> None:
        """What the person has paid for their health this year before the run."""
        from ..healthcare.public_coverage import PublicHealthCoverage

        names = {"medical_costs": "costs", "gross_medical_costs": "gross_costs", "costs_under_policy": "under_policy"}
        names["final_medical_costs"] = "final_costs"
        for care in person.medical_costs:
            care.resume_year({names[name]: value for name, value in figures.items() if name in names})
        for need in person.long_term_care:
            need.resume_year(
                {
                    "charged": figures.get("care_months", {}),
                    "costs": figures.get("care_costs", {}),
                    "program_paid": figures.get("care_paid_by_program", 0.0),
                }
            )
        for coverage in list(self.model.agents):
            if isinstance(coverage, PublicHealthCoverage) and coverage.person is person:
                coverage.resume_year({"costs": figures.get("public_premiums", {})})

    # --- marriages ---

    def marry(self, head, spouse, marriage: Any, *, log_event: bool = True) -> None:
        """Marry ``head`` and ``spouse``, then each country's part of the marriage (the ``marriage`` build stage, with
        the spec's marriage: its ``relationships.marriages`` entry or its ``marry`` event)."""
        head.get_married(spouse, log_event=log_event)
        self.build_stage("marriage", self.spec.person(head.spec_id), head, item=marriage, spouse=spouse)

    def set_main_homes(self) -> None:
        """Note since when a couple's or a person's main home is that, and when the one before it was sold."""
        for p in self.spec.people:
            person = self.person(p.id)
            if p.main_home_sold_in is not None:
                person.main_home_sold_in = _year_month(p.main_home_sold_in)
            for index, item in enumerate(p.housing):
                since = getattr(item, "main_since", None)
                home = self.built.items[getattr(item, "id", None) or f"{p.id}.housing[{index}]"]
                if since is not None and home is person.main_home:
                    for member in (person, person.spouse):
                        if member is not None:
                            member.main_homes = [(None, None), (_year_month(since), home)]

    def build_final_returns(self, finals: "list[s.FinalReturn]") -> None:
        """The people who died earlier in a first year under way: they are built like those of the household, with the year's
        figures, and leave it at once, in the order they died."""
        late = {}
        for final in finals:
            alone = {"people": [final.person], "relationships": s.Relationships(), "events": []}
            spec = self.spec.model_copy(update=alone)
            built = BuiltHousehold(model=self.model, family=self.family, spec=spec, items=self.built.items)
            person = late[final.person.id] = _Builder.resume(built, spec).run().people[final.person.id]
            person.settled_by = self.person(final.settled_by)
            person.settled_by.final_returns.append(person)
        for final in sorted(finals, key=lambda one: one.died):
            spouse = None if final.spouse is None else late.get(final.spouse) or self.person(final.spouse)
            late[final.person.id].died_before_the_run(_year_month(final.died), spouse)

    # --- driver ---

    def run(self) -> BuiltHousehold:
        from ..dependents.child import Child
        from ..healthcare import LongTermCare, MedicalCosts
        from . import events as ev

        spec = self.spec
        people = spec.people
        for p in people:
            self.build_person(p)

        def each(collection: str, select=lambda item: True):
            for p in people:
                for index, item in enumerate(getattr(p, collection)):
                    if select(item):
                        yield p, index, item

        for p, i, item in each("accounts", lambda a: a.kind == "bank"):
            self._register(p, "accounts", i, item, self.build_account(self.person(p.id), p, item))
        for p, i, job in each("jobs", lambda j: isinstance(j, s.Job)):
            self._register(p, "jobs", i, job, self.build_job(self.person(p.id), job))
        self.build_stage_for_all("work")
        for p, i, item in each("accounts", lambda a: a.kind == "401k"):
            self._register(p, "accounts", i, item, self.build_account(self.person(p.id), p, item))
        for p, i, job in each("jobs", lambda j: isinstance(j, s.Job) and bool(j.stock_plan or j.espp)):
            self.build_stock_compensation(self.built.items[job.id or f"{p.id}.jobs[{i}]"], job)
        late = ("bank", "401k", "cash_reserve", *LATE_ACCOUNT_KINDS)
        for p, i, item in each("accounts", lambda a: a.kind not in late):
            self._register(p, "accounts", i, item, self.build_account(self.person(p.id), p, item))
        secured_debts = ("heloc", "bridge_line")
        # Unpaid bills are the person's own debt (build_person), with no loan to build.
        for p, i, item in each("debts", lambda d: d.kind not in (*secured_debts, "unpaid_bills_debt")):
            self._register(p, "debts", i, item, self.build_debt(self.person(p.id), item))
        for p, i, item in each("housing"):
            self._register(p, "housing", i, item, self.build_housing(self.person(p.id), item))
        # Secured lines follow the homes they reference.
        for p, i, item in each("debts", lambda d: d.kind in secured_debts):
            self._register(p, "debts", i, item, self.build_debt(self.person(p.id), item))
        for p, i, item in each("insurance"):
            self._register(p, "insurance", i, item, self.build_insurance(self.person(p.id), item))
        self.build_stage_for_all("plans")
        for p, i, child in each("children"):
            self._register(
                p,
                "children",
                i,
                child,
                Child(
                    self.person(p.id),
                    child.name,
                    child.birth_year,
                    care_expenses_annual=child.care_expenses_annual,
                    interest_annual=child.interest_annual,
                    dividends_annual=child.dividends_annual,
                    cost_annual=child.cost_override_annual,
                    college_cost_annual=child.college_cost_annual,
                    birth_month=child.birth_month,
                ),
            )
        for p, i, dependent in each("dependents"):
            from ..dependents.dependent import Dependent

            self._register(
                p,
                "dependents",
                i,
                dependent,
                Dependent(
                    self.person(p.id),
                    dependent.name,
                    relationship=dependent.relationship,
                    birth_year=dependent.birth_year,
                    gross_income_annual=dependent.gross_income_annual,
                    support_annual=dependent.support_annual,
                    lives_with=dependent.lives_with,
                ),
            )
        for p, i, item in each("accounts", lambda a: a.kind in LATE_ACCOUNT_KINDS):
            self._register(p, "accounts", i, item, self.build_account(self.person(p.id), p, item))
        for p in people:
            person = self.person(p.id)
            care = p.healthcare
            if care is not None and (care.medical_costs or care.medical_costs_annual is not None):
                MedicalCosts(person, annual_cost=care.medical_costs_annual)
            self.build_stage("healthcare", p, person)
            if care is not None and care.long_term_care:
                need = LongTermCare(
                    person,
                    medicaid=care.medicaid,
                    facility_spending_offset_pct=care.facility_spending_offset_pct,
                )
                if care.care is not None:
                    need.resume_care(
                        care.care.setting,
                        months_left=care.care.months_left,
                        months_so_far=care.care.months_so_far,
                        program_records=care.care.program_records,
                    )

        # Build-time events (claiming age, fixed death age) adjust constructor inputs; resolve
        # them now that every Person exists (their ages anchor get_year_at_age).
        timing = ev.EventTiming(self)
        claim_ages = ev.apply_build_time_events(self, timing)
        # Each country builds its own programs' claims and takes them; a claim left is a PublicPensionClaim.
        self.build_stage_for_all("public_pensions", claims=claim_ages)
        for (pid, program), age in claim_ages.items():
            self.build_public_pension_claim(self.person(pid), program, age)
        for p, i, item in each("giving"):
            self._register(p, "giving", i, item, self.build_donation(self.person(p.id), item))
        for p in people:
            self.attach_policies(self.person(p.id), p)
            self.arrange_accounts(p)
        if self.model.year_in_progress:
            self.resume_year()

        for marriage in spec.relationships.marriages:
            if marriage.year is None or marriage.year <= self.model.start_year:
                head, spouse = (self.person(pid) for pid in marriage.spouses)
                # A marriage before the first simulated year (or undated), or in an earlier month of it, is starting
                # state, not an event of the run; another one of the start year is logged as that year's event.
                now = marriage.year == self.model.start_year and marriage.month in (None, self.model.start_month)
                self.marry(head, spouse, marriage, log_event=now)
        if self.model.year_in_progress:
            for account in self.model.registries.accounts_by_kind.get_all_items():
                if getattr(account, "minimum", None) is not None:
                    account.minimum.complete()  # (it can go by the spouse)
        self.set_main_homes()
        self.build_final_returns(spec.relationships.final_returns or [])
        self.build_stage_for_all("household")

        life_events = ev.compile_events(self, timing)
        if life_events:
            schedule = self.event_schedule()
            for life_event in life_events:
                schedule.add(life_event)
        for p, i, item in each("accounts", lambda a: a.kind == "cash_reserve"):
            self._register(p, "accounts", i, item, self.build_account(self.person(p.id), p, item))
        return self.built


def _ended_insurance(given: Any) -> Any:
    """The core record of a mortgage's insurance that ended this year."""
    from ..housing.home import UpfrontInsurance

    return UpfrontInsurance(
        given.amount,
        None if given.paid is None else _year_month(given.paid),
        1 if given.kind == "guarantee_fee" else None,
        _year_month(given.ended),
        given.term_months,
    )


def _year_month(text: str) -> tuple[int, int]:
    """``(year, month)`` of ``YYYY-MM``."""
    year, month = text.split("-")
    return int(year), int(month)


def _spending_lines(categories: "dict[str, s.SpendingCategory] | None"):
    """The core ``SpendingLine`` of each spec spending category."""
    if not categories:
        return None
    from ..people.person import SpendingLine

    lines = {}
    for name, category in categories.items():
        monthly = category.amount_monthly is not None
        lines[name] = SpendingLine(
            amount=float(category.amount_monthly if monthly else category.amount_annual),
            period="monthly" if monthly else "annual",
            growth_pct=_growth(category.growth_pct),
            start_year=category.start_year,
            end_year=category.end_year,
            essential=category.essential,
        )
    return lines


def _college_end(account) -> "tuple[int, int] | None":
    """The default last contribution month of an education plan (a kind of the ``education`` account class: the U.S.
    529) for a child beneficiary: the month before the child's college months start (``college_start_age`` birthday;
    January of that year without a birth month). None for other accounts."""
    from ..account.rules import KindedAccount
    from ..dependents.child import Child

    kind = account.kind if isinstance(account, KindedAccount) else None
    if getattr(kind, "account_class", None) != "education" or not isinstance(account.beneficiary, Child):
        return None
    child = account.beneficiary
    year = child.birth_year + child.bands.college_start_age
    month = child.birth_month or 1
    return (year, month - 1) if month > 1 else (year - 1, 12)


def populate_model(model: LifeModel, spec: s.HouseholdSpec, *, check: bool = True) -> BuiltHousehold:
    """Construct ``spec``'s household inside an existing (empty) ``model``.

    For callers that create the model themselves (a ``LifeModel`` subclass,
    or code that changes the economy between creating the model and adding agents). ``meta.start_year``/``end_year``/``seed``/``scenario`` and ``economy`` are *not*
    applied here (see :func:`create_model`).

    Returns:
        The agent handles; also stored as ``model.household``.
    """
    _check(spec, model.financial_config, check)
    return _populate(model, spec)


def _populate(model: LifeModel, spec: s.HouseholdSpec) -> BuiltHousehold:
    built = _Builder(model, canonical(spec)).run()
    model.household = built
    return built


def is_spec_agent(agent: LifeModelAgent) -> bool:
    """Whether ``agent`` was built from a spec entry that carried an explicit id."""
    return getattr(agent, "spec_id", None) is not None


def prepayment_privilege(terms: s.MortgagePrepaymentPrivilege, *, as_of: date, default_basis: float | None):
    """The core annual lump-sum cap for spec ``terms``, opened in the contract year containing ``as_of``.

    The basis is ``terms.basis_amount``, else ``default_basis`` (the original principal, or the balance
    at renewal). A ValueError reports a cap with neither.
    """
    from ..housing.prepayment import MortgagePrepaymentPrivilege

    basis = terms.basis_amount if terms.basis_amount is not None else default_basis
    if basis is None:
        raise ValueError("A prepayment cap needs a basis amount when the original principal is unknown")
    return MortgagePrepaymentPrivilege(
        anniversary=terms.anniversary,
        annual_limit_pct=terms.annual_limit_pct,
        basis_amount=basis,
        as_of=as_of,
        used=terms.used,
    )
