# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Best-effort reverse mapping: :func:`spec_from_model` reads a ``HouseholdSpec`` off a model.

Every field is read from agent state (balances, rates, overrides) as it is *now*, so extracting a
freshly built model reproduces its spec (``dumps(spec_from_model(build_model(x))) ==
dumps(canonical(x))`` for the shipped examples), and extracting after some steps gives the current
state as a fresh start: ``meta.start_year`` is the next year to simulate (ages and balances are the
current ones) and pending events are re-timed to their remaining years. Amounts are in the money of that year: one that
the model keeps in the money of the run's first year and indexes when it is used is written with the growth since
(:meth:`_Extractor.in_todays_money`). It also works on models constructed directly in Python, which is how existing code
migrates to specs.

What cannot be read from agents comes from small provenance records the builder leaves on the
model: ``model.household.spec.meta`` (name, description, as-of date, seed, default state), the
``spec_source`` of each pending ``LifeEvent``, and ``model.household_build_time_events`` (the
``die`` and claim events, a country event applied at once, and the values they replaced). Explicit item ids are
read from ``agent.spec_id``.

The parts of a household a country owns are written by its spec fragment's ``extractors``
(``SpecFragment.extractors``, by :data:`~life_model.spec.fragments.EXTRACT_STAGES`; the U.S. legacy-placement fields
are the U.S. fragment's), each called with a :class:`PersonExtract`.

Lossy cases (documented, not errors): a value equal to the core/config default extracts as
"unset"; an age-banded term policy with custom multipliers extracts as ``age_banded``; a home
bought with ``purchase: true`` extracts as already owned; a fired event is gone (its effect is in
the state); retired jobs are omitted. What the spec has no field for is listed in the spec reference ("Saving a household during
a run"); :meth:`_Extractor.warn_of_what_is_lost` warns of what a household has of it.
"""

import re
import warnings
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from typing import Any, Literal, cast

from ..account.bank import COMPOUNDING_PERIODS
from ..account.rules import contributed_to_room
from ..config.financial_config import FinancialConfig
from ..countries import default_country, get_country
from ..healthcare.inflation import medical_inflation_factor
from ..jurisdiction import Citizenship, Jurisdiction
from ..property_rules import is_community_property, property_rules_for
from ..tax.income import IncomeEntry, IncomeType, added, like, same
from . import fragments
from . import schema as s
from .accepted import with_ids
from .builder import (
    ACCOUNT_KIND_ORDER,
    COVERAGE_TERMS,
    DEBT_KIND_ORDER,
    INSURANCE_KIND_ORDER,
    SpecWarning,
    _sorted,
    sorted_elections,
    sorted_housing,
    sorted_pensions,
)
from .residence import ambiguous_region, default_region_country
from .year_to_date import DEFAULT_SOURCES, contributed_by_plan

#: The retirement age written for somebody who works after theirs, whose jobs end by their own terms.
WORKS_ON = 100

#: Less than any amount that is written.
_RESIDUE = 1e-6

#: The income that no rule reads by the month, for somebody who stays where they are.
_PASSIVE = {
    IncomeType.INTEREST,
    IncomeType.TREASURY_INTEREST,
    IncomeType.TAX_EXEMPT_INTEREST,
    IncomeType.QUALIFIED_DIVIDEND,
}


def _growth(override: float | None) -> float | Literal["economy"]:
    return "economy" if override is None else override


def _none_if(value: Any, default: Any) -> Any:
    return None if value == default else value


def _slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_").lower()
    return slug or "person"


def _pcts(schedule) -> list[float] | None:
    return None if schedule is None else [round(f * 100, 10) for f in schedule.fractions]


def _sold(person: s.Person) -> list[Any]:
    """The homes that ``person`` sold in the year so far."""
    block = person.year_to_date
    return (None if block is None else block.homes_sold) or []


@dataclass
class PersonExtract:
    """What a fragment's extractor (``SpecFragment.extractors``) is called with: the extractor and the person whose
    parts it writes (None at the ``meta`` stage), with the helpers the neutral extractor uses for its own fields."""

    #: The extractor: its ``model``, ``source_meta`` (the source spec's meta, or None), ``build_time`` (the build-time
    #: events and the values they replaced), ``stepped``, ``start`` and ``item_ids``.
    extractor: "_Extractor"
    #: The person, or None at the ``meta`` stage.
    person: Any = None
    #: The person's spec id.
    pid: str | None = None
    #: The stage's item: the job (``job``), the registered account (``account``), the policy (``insurance``), the spouse
    #: (``marriage``), or the neutral figures of the person's ``year_to_date``, from which a fragment takes out what its
    #: builder figures from the rest (``year_to_date``).
    item: Any = None
    #: The people written, at the ``household`` stage.
    people: tuple = ()
    #: The household written, at the ``events`` stage.
    household: "s.HouseholdSpec | None" = None
    #: The spec ids of the person's jobs, by the job's ``unique_id`` (the jobs written so far at the ``job`` stage).
    job_ids: dict[int, str] = field(default_factory=dict)

    def item_id(self, agent: Any) -> str | None:
        """The agent's spec id: its explicit one, else the one the extractor gave it for a reference."""
        return self.extractor.item_id(agent)

    def situs(self, agent: Any) -> dict[str, Any]:
        """An item's ``country`` / ``currency`` fields, where they differ from the builder's defaults, and its
        ``year_to_date``."""
        return self.extractor.situs(agent)

    def year_to_date(self, agent: Any) -> dict[str, Any]:
        """The ``year_to_date`` field of an item without a ``country``, when there is anything to say of its year."""
        return self.extractor.year_to_date(agent)

    @staticmethod
    def growth(override: float | None) -> "float | Literal['economy']":
        """A growth rate's spec value: ``"economy"`` for None."""
        return _growth(override)

    @staticmethod
    def invest(account: Any) -> dict[str, Any]:
        """An investment account's allocation and expense-ratio fields (omitted at their defaults)."""
        return _invest(account)


#: The spec model of a kind of policy that has terms of its own.
_POLICY_MODELS = {"health": s.HealthInsurance, "disability": s.DisabilityInsurance, "ltc": s.LongTermCareInsurance}


class _Extractor:
    def __init__(self, model):
        self.model = model
        #: The model's config: its scenario name.
        self.config = model.financial_config
        #: The neutral sections, read without loading a country's tree.
        self.base = model.base_config
        household = getattr(model, "household", None)
        self.source: s.HouseholdSpec | None = household.spec if household is not None else None
        self.source_meta: s.Meta | None = self.source.meta if self.source is not None else None
        # After the model has stepped, the spec describes the current state as a fresh start: the
        # start year is the next year to simulate, and the build-time events are already part of the
        # people's state (fixed death age, claiming age).
        self.stepped = bool(model.simulated_years)
        self.start = model.year
        self.build_time = [] if self.stepped else list(getattr(model, "household_build_time_events", []) or [])
        self.spec_built = household is not None
        #: Whether the household is saved part-way through a year whose earlier months it says (the ``year_to_date``
        #: blocks): one that has begun, or was given them.
        self.year_under_way = model.month > 1 and (self.stepped or model.year_in_progress)
        self.person_ids: dict[int, str] = {}
        #: Those of the people whose final returns are written, who are not among :attr:`person_ids`.
        self.late_ids: set[str] = set()
        self.item_ids: dict[int, str] = {}
        #: The spec ids of the jobs written.
        self.written_jobs: set[str] = set()

    # --- the fragments' extractors ---

    def fragment_fields(self, stage: str, person: Any = None, **context: Any) -> dict[str, Any]:
        """The fields every fragment's extractor at ``stage`` writes (``SpecFragment.extractors``), merged in
        fragment order."""
        out: dict[str, Any] = {}
        pid = self.person_ids.get(person.unique_id) if person is not None else None
        for extract in fragments.extractor_functions(stage):
            out.update(extract(PersonExtract(self, person, pid, **context)) or {})
        return out

    def fragment_items(self, stage: str, person: Any = None, **context: Any) -> list:
        """The items every fragment's extractor at ``stage`` lists (accounts, events), in fragment order."""
        out: list = []
        pid = self.person_ids.get(person.unique_id) if person is not None else None
        for extract in fragments.extractor_functions(stage):
            out.extend(extract(PersonExtract(self, person, pid, **context)) or ())
        return out

    # --- ids ---

    # --- amounts in the money of the saved household's first year ---

    def in_todays_money(self, amount: Any, *, medical: bool = False) -> Any:
        """``amount``, which the model keeps in the money of the run's first year and indexes when it is used, in the money
        of the year the saved household starts in: with the inflation since (medical inflation when ``medical``), the
        realized one of a stochastic run. An amount that the model itself grows at each year end already has it."""
        if not amount or not self.stepped:
            return amount
        if medical:
            factor = medical_inflation_factor(self.model, self.start)
        else:
            factor = self.model.economy.cumulative_inflation(self.start)
        return amount if factor == 1.0 else amount * factor

    def child(self, child, referenced_id: str | None) -> s.Child:
        """``child``, with the yearly costs that were entered in today's money."""
        return s.Child(
            id=self.item_id(child, referenced_id),
            name=child.name,
            birth_year=child.birth_year,
            birth_month=getattr(child, "birth_month", None),
            care_expenses_annual=self.in_todays_money(child.care_expenses_annual),
            interest_annual=child.interest_annual,
            dividends_annual=child.dividends_annual,
            cost_override_annual=self.in_todays_money(child.cost_annual),
            college_cost_annual=self.in_todays_money(child.college_cost_annual),
            **self.year_to_date(child),
        )

    def _first_period(self) -> tuple[int, int]:
        return self.start, self.model.month

    def residency(self, person, default_state: str | None) -> "list[s.Residence] | None":
        """The residence in the first month (left out where the household's defaults give it) and the moves after it; in a year
        under way, since the year began."""
        from ..model import month_index

        period = (self.start, self.model.first_month_of_year) if self.year_under_way else self._first_period()
        first = month_index(*period)
        place = person.residence_at(*period)
        places: list[s.Residence] = []
        given = default_state if place.country == default_region_country() else None
        if place.country != self.model.default_country or place.region not in (None, given):
            region = None if place.region == given else place.region
            places.append(self._residence(None, Jurisdiction(place.country, region)))
        for index, place in person._residency:
            if index > first:
                places.append(self._residence(f"{index // 12}-{index % 12 + 1:02d}", place))
        return places or None

    def _residence(self, when: str | None, place) -> s.Residence:
        """``place`` as a spec residence from ``when``, its ``country`` left out where it is the default one and the
        region says so."""
        if fragments.fragment_for(place.country) is None:
            raise ValueError(f"{place.country} has no part in the spec, so {place} cannot be written")
        default = self.model.default_country
        regions = {} if place.region is None else {fragments.region_field(place.country): place.region}
        clear = regions and place.country == default and ambiguous_region(None, regions, default) is None
        country = None if clear else place.country
        return s.Residence.model_validate({"from": when, "country": country, **regions})

    @staticmethod
    def citizenship(person, first: "tuple[int, int]") -> "list[str | s.Citizenship] | None":
        """The spec ``citizenship``: None for the default (a citizen of the first residence country only)."""
        held = list(person.citizenships)
        if held == [Citizenship(person.residence_at(*first).country)]:
            return None
        return [
            c.country
            if c.start is None and c.kind == "citizen"
            else s.Citizenship.model_validate({"country": c.country, "kind": c.kind, "from": c.start})
            for c in held
        ]

    @staticmethod
    def _ended_insurance(premium) -> dict[str, Any]:
        return {
            "amount": premium.amount,
            "paid": None if premium.paid is None else f"{premium.paid[0]}-{premium.paid[1]:02d}",
            "ended": f"{premium.ended[0]}-{premium.ended[1]:02d}",
            "kind": "guarantee_fee" if premium.months == 1 else None,
            "term_months": premium.term_months,
        }

    def year_to_date(self, agent) -> dict[str, Any]:
        """The ``year_to_date`` field of the item ``agent`` was built from: its year so far, when there is anything to say of
        it."""
        figures = self.paid_by_its_owner(agent).year_so_far() if self.year_under_way else {}
        if "ended_insurance" in figures:
            figures["ended_insurance"] = [self._ended_insurance(premium) for premium in figures["ended_insurance"]]
        return {"year_to_date": figures} if figures else {}

    @staticmethod
    def paid_by_its_owner(agent) -> Any:
        """A home or a debt with only what its owner has paid this year, for one that came to them from somebody who died in it
        and has a last return of their own (a couple's joint return has all of it)."""
        owner = getattr(agent, "person", None)
        partner = None if owner is None or owner.spouse is not None else owner.deceased_spouse_this_year
        paid = [one for one in getattr(agent, "paid_through", ()) if one.owner not in (partner, owner)]
        return agent.paid_since(paid[-1]) if paid else agent

    def situs(self, agent) -> dict[str, Any]:
        """The fields every kind of item can have: its ``year_to_date`` (:meth:`year_to_date`), and its ``country`` /
        ``currency``, written only when they differ from what the builder defaults to: the owner's first-residence country
        and that country's currency."""
        return {**self.year_to_date(agent), **self.place(agent)}

    def place(self, agent) -> dict[str, Any]:
        """An item's ``country`` and ``currency`` (:meth:`situs`)."""
        owner = getattr(agent, "person", None) or getattr(agent, "owner", None) or getattr(agent, "grantor", None)
        place, currency = getattr(agent, "jurisdiction", None), getattr(agent, "currency", None)
        if owner is None or place is None:
            return {}
        country = owner.residence_at(*self._first_period()).country
        out: dict[str, Any] = {}
        if place.country != country:
            out["country"] = place.country
        if currency != get_country(place.country).currency.code:
            out["currency"] = currency
        return out

    def community_property(self, asset, joint: bool) -> "bool | None":
        """A joint account's or home's ``community_property``: what it was given, or what it is when the builder, which
        puts it in the region its owner now lives in, would take it otherwise (the couple has moved)."""
        if not joint or asset.community_property is not None:
            return asset.community_property if joint else None
        rules = property_rules_for(asset.jurisdiction.country)
        if rules is None:
            return None
        held = is_community_property(asset)
        region = asset.person.region_at(asset.jurisdiction.country, *self._first_period())
        return None if held == rules.community_property(region) else held

    def registered_accounts(self, person) -> list:
        """The person's accounts of registered kinds, with the room as ``opening_room`` on the first
        account of each room when it differs from what the kind's rules figure, and each country's block."""
        out = []
        rooms_written: set[tuple[str, str]] = set()
        for agent in self.model.registries.registered_accounts.get_items(person):
            kind = agent.kind
            opening_room = None
            so_far = agent.year_so_far() if self.year_under_way else {}
            state = agent.room_state()
            key = (kind.country, kind.room_key())
            if state is not None and key not in rooms_written:
                rooms_written.add(key)
                default = kind.rules.room.open(person, state.year).available
                if abs(state.available - default) >= 0.005:
                    opening_room = state.available
                if self.year_under_way:
                    of_room = state.so_far(self.model.month)
                    if abs(state.contributed - contributed_to_room(person, kind)) < _RESIDUE:
                        of_room.pop("room_contributed", None)
                    elif not state.contributed:
                        of_room["room_contributed"] = 0.0
                    so_far |= of_room
            of_countries = {
                "opening_room": opening_room,
                "year_to_date": so_far or None,
                **self.item_blocks(agent, "RegisteredAccount"),
                **self.fragment_fields("account", person, item=agent),
            }
            out.append(
                s.RegisteredAccount(
                    kind=kind.code,
                    country=kind.country,
                    id=self.item_id(agent),
                    balance=agent.balance,
                    basis=None if abs(agent.contribution_basis - agent.balance) < 0.005 else agent.contribution_basis,
                    **of_countries,
                    growth_pct=_growth(agent._growth_rate_override),
                    **_invest(agent),
                    currency=None if agent.currency == get_country(kind.country).currency.code else agent.currency,
                )
            )
        return out

    def pid(self, person) -> str:
        return self.person_ids[person.unique_id]

    def is_written(self, person) -> bool:
        """Whether ``person`` is in the spec: somebody alive."""
        return person is not None and person.unique_id in self.person_ids

    def assign_person_ids(self, people) -> None:
        for person in people:
            self.name_person(person)

    def name_person(self, person) -> None:
        """Give ``person`` a spec id that nobody else has: the one they were built from, else their name's."""
        used = {*self.person_ids.values(), *self.late_ids}
        pid = getattr(person, "spec_id", None) or _slug(person.name)
        base, n = pid, 2
        while pid in used:
            pid, n = f"{base}_{n}", n + 1
        self.person_ids[person.unique_id] = pid

    def item_id(self, agent, generated: str | None = None) -> str | None:
        """The agent's explicit spec id, else ``generated`` (registered for references)."""
        explicit = getattr(agent, "spec_id", None)
        if explicit is not None:
            return explicit
        if generated is None:
            generated = self.item_ids.get(id(agent))
        if generated is not None:
            self.item_ids[id(agent)] = generated
        return generated

    # --- people ---

    def people(self):
        from ..people.family import Family
        from ..people.person import Person

        ordered = []
        for family in (a for a in self.model.agents if isinstance(a, Family)):
            for member in family.members:
                if member not in ordered and not member.is_deceased:
                    ordered.append(member)
        for agent in self.model.agents:
            if isinstance(agent, Person) and agent not in ordered and not agent.is_deceased:
                ordered.append(agent)
        return ordered

    def run(self) -> s.HouseholdSpec:
        people = self.people()
        if not people:
            raise ValueError("the model has no living people to extract")
        self.assign_person_ids(people)
        person_specs = [self.person(p) for p in people]
        household = s.HouseholdSpec(
            meta=self.meta(),
            economy=self.economy(),
            people=person_specs,
            relationships=self.relationships(people),
            withdrawal_order=self.withdrawal_order(),
            withdrawal_floors=self.withdrawal_floors(),
            tax_elections=self.tax_elections(people),
            **self.fragment_fields("household", people=tuple(people)),
            events=self.events(),
        )
        household = self.without_gone_payers(household)
        self.warn_of_what_is_lost(people)
        if self.stepped and household.events:
            spent = self.fragment_items("events", household=household)
            household = (
                household.model_copy(update={"events": _without(household.events, spent)}) if spent else household
            )
        return household if self.source is None else with_ids(self.source, household)

    def warn_of_what_is_lost(self, people) -> None:
        """Warn of what the household has that the spec has no field for (the list in docs/household-spec.md)."""
        for person in people:
            lost = []
            if person.estate_beneficiary is not None:
                lost.append(f"that {person.name}'s estate goes to {person.estate_beneficiary.name}")
            for account, beneficiary in person._designated_accounts():
                lost.append(f"that {beneficiary.name} is the beneficiary of {person.name}'s {type(account).__name__}")
            for profile in person.profiles.values():
                if any(profile.foreign_tax_carryovers.values()):
                    lost.append(f"{person.name}'s foreign tax credit carried to later years")
            for job in person.jobs if self.year_under_way else ():
                if job.retired and job.stock_plan is not None and job.stock_plan.stat_stock_unvested:
                    lost.append(
                        f"what the Stock Unvested column has for {self.start} of {person.name}'s job at {job.company}, which "
                        "has ended (nothing else goes by it)"
                    )
            for what in lost:
                warnings.warn(f"The saved household does not say {what}.", SpecWarning, stacklevel=4)

    def withdrawal_order(self) -> list | None:
        from ..people.family import Family
        from ..people.payment_unit import DEFAULT_WITHDRAWAL_ORDER, validate_withdrawal_order

        for family in (a for a in self.model.agents if isinstance(a, Family)):
            if family.members and validate_withdrawal_order(family.withdrawal_order) != DEFAULT_WITHDRAWAL_ORDER:
                return list(family.withdrawal_order)
        return None

    def withdrawal_floors(self) -> dict | None:
        from ..people.family import Family
        from ..people.payment_unit import validate_withdrawal_floors

        for family in (a for a in self.model.agents if isinstance(a, Family)):
            floors = validate_withdrawal_floors(getattr(family, "withdrawal_floors", None))
            if family.members and floors:
                return floors
        return None

    def meta(self) -> s.Meta:
        src = self.source_meta
        return s.Meta(
            name=src.name if src is not None else "household",
            description=src.description if src is not None else None,
            as_of=src.as_of if src is not None else None,
            start_year=self.start,
            start=f"{self.start}-{self.model.month:02d}" if self.model.month != 1 else None,
            year_to_date_from=_none_if(self.model.first_month_of_year, 1) if self.year_under_way else None,
            end_year=max(self.model.end_year, self.start),
            seed=src.seed if src is not None else None,
            scenario=self.config.scenario,
            default_country=self.default_country(),
            reporting_currency=self.reporting_currency(),
            accepted_warnings=src.accepted_warnings if src is not None else None,
            **self.fragment_fields("meta"),
        )

    def default_country(self) -> str | None:
        """``meta.default_country``: the source spec's, else the model's unless it is the registry's."""
        src = self.source_meta
        if src is not None:
            return src.default_country
        return None if self.model.default_country == default_country() else self.model.default_country

    def reporting_currency(self) -> str | None:
        """``meta.reporting_currency``: the model's, unless it is the default the meta would give anyway."""
        src = self.source_meta
        if src is not None and src.reporting_currency is not None:
            return self.model.reporting_currency
        implied = get_country(self.default_country() or default_country()).currency.code
        return None if self.model.reporting_currency == implied else self.model.reporting_currency

    def economy(self) -> s.Economy | None:
        current = self.base.economy
        baseline = FinancialConfig(scenario=self.config.scenario).base.economy
        values = self._series(current, baseline)
        if earlier := self.earlier_years(current, None):
            values["earlier_years"] = earlier
        tables = self.model.economy.cost_tables_year
        if tables < self.start:
            values["cost_tables_year"] = tables
        # Other currencies' series and the exchange rates, where they differ from the config's.
        currencies = {}
        for code, block in current.currencies.items():
            base = baseline.currencies.get(code)
            changed = self._series(block, type(block)() if base is None else base)
            if earlier := self.earlier_years(block, code):
                changed["earlier_years"] = earlier
            if base is None or changed:
                currencies[code] = s.CurrencyEconomy(**changed)
        if currencies:
            values["currencies"] = currencies
        fx: dict[str, Any] = {}
        if current.fx.cost_pct != baseline.fx.cost_pct:
            fx["cost_pct"] = current.fx.cost_pct
        pairs = {}
        for key, pair in current.fx.pairs.items():
            walks = self.stepped and pair.mode == "stochastic"
            if baseline.fx.pairs.get(key) == pair and not walks:
                continue
            pairs[key] = s.FxPair(
                rate=self.last_rate(key) if walks else pair.rate,
                mode=None if pair.mode == "fixed" else pair.mode,
                paths=dict(pair.paths) or None,
                volatility_pct=pair.volatility or None,
                equity_correlation=dict(pair.equity_correlation) or None,
            )
        if pairs:
            fx["pairs"] = pairs
        if fx:
            values["fx"] = s.Fx(**fx)
        return s.Economy(**values) if values else None

    def last_rate(self, pair: str) -> float:
        """Where the random walk of the exchange rate ``pair`` (``USD/CAD``) had come in the last month simulated."""
        base, quote = pair.split("/")
        return self.model.fx.rate(base, quote, *self._last_month())

    def _last_month(self) -> tuple[int, int]:
        """The last month simulated: the one before the saved household starts."""
        return (self.start, self.model.month - 1) if self.model.month > 1 else (self.start - 1, 12)

    def earlier_years(self, block, currency: str | None) -> dict[str, dict[int, float]]:
        """What prices and wages did in ``currency`` in the years before the save: those given with the run, and the run's
        own."""
        from .builder import _ECONOMY_FIELDS

        found: dict[str, dict[int, float]] = {}
        for spec_name in ("inflation_pct", "wage_growth_pct"):
            name = _ECONOMY_FIELDS[spec_name]
            years = dict(block.earlier_years.get(name, {}))
            for year in self.model.simulated_years:
                if year < self.start:
                    years[year] = round(self.model.economy.rate(name, year, currency=currency), 8)
            if years:
                found[spec_name] = years
        return found

    @staticmethod
    def _series(current, baseline) -> dict[str, Any]:
        """The spec fields of one currency's series that differ from ``baseline``'s."""
        from .builder import _ECONOMY_FIELDS

        values: dict[str, Any] = {}
        if current.mode != baseline.mode:
            values["mode"] = current.mode
        for spec_name, config_name in _ECONOMY_FIELDS.items():
            if getattr(current, config_name) != getattr(baseline, config_name):
                values[spec_name] = getattr(current, config_name)
        # Paths merge into the scenario's per year, so only the differing (rate, year) entries are emitted.
        names = {v: k for k, v in _ECONOMY_FIELDS.items()}
        paths: dict[str, dict[int, float]] = {}
        for rate, years in current.paths.items():
            base_years = baseline.paths.get(rate, {})
            changed = {year: value for year, value in years.items() if base_years.get(year) != value}
            if changed and rate in names:
                paths[names[rate]] = changed
        if paths:
            values["paths"] = paths
        stochastic = {}
        for name in type(current.stochastic).model_fields:
            if getattr(current.stochastic, name) != getattr(baseline.stochastic, name):
                key = name if name.endswith("correlation") else f"{name}_pct"
                stochastic[key] = getattr(current.stochastic, name)
        if stochastic:
            values["stochastic"] = s.StochasticEconomy(**stochastic)
        return values

    def person(self, person) -> s.Person:
        pid = self.pid(person)
        mortality, death_age = person.mortality_mode.value, person.death_age
        for record in self.build_time:
            event = record["event"]
            if event.action == "die" and event.person == pid:
                mortality = record["previous"]["mortality"].value
                death_age = record["previous"]["death_age"]
        if self.dated_death(person) is not None:
            mortality, death_age = "immortal", None  # events() gives the month
        default_state = self.source_meta.default_state if self.source_meta is not None else None
        self.name_policy_accounts(person, pid)
        self.name_payers(person, pid)
        self.name_like_accounts(person, pid)
        jobs, job_ids = self.jobs(person)
        referenced = {id(plan.beneficiary) for plan in person.plan_529s if plan.beneficiary is not None}
        children = [
            self.child(c, f"{pid}_child{i + 1}" if id(c) in referenced else None) for i, c in enumerate(person.children)
        ]
        housing = self.housing(person)  # before debts: a home equity line references its home's id
        written = s.Person(
            id=pid,
            name=person.name,
            age=person.age,
            birth=None
            if getattr(person, "birth_month_assumed", True)
            else f"{person.birth_year:04d}-{person.birth_month:02d}",
            birth_day=getattr(person, "birth_day", None),
            gender=person.gender.value,
            retirement_age=WORKS_ON if self.works_past_retirement(person) else person.retirement_age,
            residency=self.residency(person, default_state),
            prior_residence=self.prior_residence(person),
            citizenship=self.citizenship(person, self._first_period()),
            mortality=mortality,
            death_age=death_age,
            spending=self.spending(person.spending),
            jobs=jobs,
            accounts=_sorted(self.accounts(person, job_ids), ACCOUNT_KIND_ORDER),
            debts=_sorted(self.debts(person, housing), DEBT_KIND_ORDER),
            housing=sorted_housing(housing),
            insurance=_sorted(self.insurance(person), INSURANCE_KIND_ORDER),
            public_pensions=self.public_pensions(person),
            healthcare=self.healthcare(person),
            giving=_sorted(self.giving(person)),
            children=_sorted(children),
            dependents=_sorted(
                [
                    s.Dependent(
                        id=self.item_id(d),
                        name=d.name,
                        relationship=d.relationship,
                        birth_year=d.birth_year,
                        gross_income_annual=self.in_todays_money(d.gross_income_annual),
                        support_annual=self.in_todays_money(d.support_annual),
                        lives_with=d.lives_with,
                    )
                    for d in person.qualifying_relatives
                ]
            ),
            account_order=self.account_order(person, pid),
            main_home_sold_in=self.main_home_sold_in(person),
            tax_balances=self.tax_balances(person),
            **self.policies(person),
            **self.fragment_fields("person", person, job_ids=job_ids),
            **self.person_year_to_date(person),
        )
        return self.without_plans_of_accounts(written)

    def tax_balances(self, person) -> "list[s.TaxBalance] | None":
        """The balance due or the refund of the person's last return, in each country, not settled yet."""
        from ..people.payment_unit import tax_balance

        found = []
        for country in person.profiles:
            system = get_country(country).tax_system
            if system is None:
                continue
            due, refund = (tax_balance(person, label) for label in system.balance_labels(person))
            if due or refund:
                found.append(s.TaxBalance(country=country, due=due, refund=refund))
        return found or None

    def person_year_to_date(self, person) -> dict[str, Any]:
        """The person's ``year_to_date``: their income so far, and what each country adds to it. An empty block says that
        there was none."""
        if not self.year_under_way:
            return {}
        income = person.income
        currency = person.currency
        follows = {id(job) for job in person.jobs if not job.retired and job.income_follows()}
        entries = []
        for entry, month in self.income_so_far(person):
            payer = entry.origin
            if id(payer) in follows and entry.source == payer.pay.source:
                continue  # (the job's own year_to_date gives it)
            held = getattr(payer, "currency", None) or currency
            place = getattr(payer, "jurisdiction", None) or person.residence_at(
                self.start, month or self.model.first_month_of_year
            )
            entries.append(
                {
                    "type": entry.income_type.value,
                    "month": month,
                    "amount": entry.amount or None,
                    "payroll_wages": entry.fica_wages or None,
                    "received": entry.gross or None,
                    "source": _none_if(entry.source, DEFAULT_SOURCES.get(entry.income_type)),
                    "item": None if payer is None else self.item_ids.get(id(payer)) or getattr(payer, "spec_id", None),
                    "currency": _none_if(entry.currency, held),
                    "country": _none_if(entry.source_country, place.country),
                    "details": self.income_details(entry),
                }
            )
        figures = {
            "homes_sold": self.homes_sold(person),
            "income": entries,
            "penalties": dict(income.penalties_by_source),
            "other_amounts": {name: amount for name, amount in income.memos.items() if amount},
        }
        blocks = self.fragment_fields("year_to_date", person, item=figures)
        return {"year_to_date": {**{name: value or None for name, value in figures.items()}, **blocks}}

    def income_so_far(self, person) -> "list[tuple[IncomeEntry, int | None]]":
        """The person's income of the year: each payer's payments of a kind by month, or in one entry without a month where
        they were even, or where the month says nothing (interest and dividends of somebody who stays where they are)."""
        months = range(self.model.first_month_of_year, self.model.month)
        alike: dict[tuple, list[IncomeEntry]] = {}
        for entry in person.income.so_far():
            # (What was done between two months, in Python code, is before the month that the household starts in.)
            entry.month = min(entry.month or months[-1], months[-1])
            alike.setdefault(like(entry), []).append(entry)
        found: list[tuple[IncomeEntry, int | None]] = []
        for entries in alike.values():
            total = entries[0] if len(entries) == 1 else added(entries)
            even = [entry.month for entry in entries] == list(months) and all(
                same(entry, total, len(months)) for entry in entries
            )
            if even or (total.income_type in _PASSIVE and not self.moves_this_year()):
                found.append((total, None))
            else:
                found += [(entry, entry.month) for entry in entries]
        return found

    def moves_this_year(self) -> bool:
        """Whether where somebody lives, or an exchange rate, can tell one month of the year from another."""
        if self.model.multi_currency:
            return True
        months = range(self.model.first_month_of_year, 13)
        places = [{person.residence_at(self.start, month) for month in months} for person in self.people()]
        coming = (event for event in self.pending_sources() if isinstance(event, s.MoveEvent))
        return any(len(lived) > 1 for lived in places) or any(event.at.year == self.start for event in coming)

    @staticmethod
    def income_details(entry: IncomeEntry) -> dict[str, Any] | None:
        """What an income entry says of itself, without what is nothing or what the entry gives."""
        details = {name: value for name, value in (entry.attributes or {}).items() if value or isinstance(value, bool)}
        paycheck = entry.income_type is IncomeType.WAGES and entry.source == DEFAULT_SOURCES[IncomeType.WAGES]
        if paycheck and entry.origin is not None and not entry.origin.retired:
            wages = entry.fica_wages or entry.amount
            if abs(details.get("gross", 0.0) - wages) <= _RESIDUE:
                details.pop("gross", None)
        return details or None

    def name_payers(self, person, pid: str) -> None:
        """Give every job, account and policy that has paid the person this year an id, by which its income names it."""
        payers = {id(e.origin): e.origin for e in person.income.entries if e.origin is not None}
        unnamed = [p for key, p in payers.items() if key not in self.item_ids and getattr(p, "spec_id", None) is None]
        for n, payer in enumerate(unnamed if self.year_under_way else (), start=1):
            self.item_ids[id(payer)] = f"{pid}_payer{n}"

    def without_gone_payers(self, household: s.HouseholdSpec) -> s.HouseholdSpec:
        """``household`` with the ``item`` of the income only where it is written: a job that has ended is not."""
        written = {
            item.id
            for person in household.people
            for items in (person.jobs, person.accounts, person.insurance, person.housing, person.debts, _sold(person))
            for item in items
            if getattr(item, "id", None) is not None
        }
        late = [final.person for final in household.relationships.final_returns or ()]
        for person in (*household.people, *late):
            for entry in (person.year_to_date.income if person.year_to_date is not None else None) or ():
                if entry.item not in written:
                    entry.item = None
        return household

    @staticmethod
    def item_blocks(agent, model_name: str) -> dict[str, Any]:
        """Each country block on the item ``agent`` was built from (``agent.country_blocks``), by its spec field, for
        the fragments with a block on ``model_name``."""
        held = getattr(agent, "country_blocks", None)
        if not held:
            return {}
        return {
            fragment.block_field: held[fragment.country]
            for fragment in fragments.fragments()
            if model_name in fragment.item_blocks and fragment.country in held
        }

    def public_pensions(self, person) -> list:
        """The person's ``public_pensions`` entries: what each country's extractor writes (the ``public_pensions``
        stage), else the entries their profile for it holds (``CountryProfile.pension_inputs``)."""
        entries = self.fragment_items("public_pensions", person)
        for fragment in fragments.fragments():
            profile = person.profiles.get(fragment.country)
            if profile is not None and "public_pensions" not in fragment.extractors:
                entries += profile.pension_inputs.values()
        return sorted_pensions(entries)

    def tax_elections(self, people) -> list:
        """The household's ``tax_elections``: each election the people's profiles hold that the country's fragment
        has a model for."""
        found = []
        for fragment in fragments.fragments():
            models = {
                name: model
                for model in fragment.elections
                for name in fragments.discriminator_values(model, "election")
            }
            for person in people if models else ():
                profile = person.profiles.get(fragment.country)
                for term in profile.elections_in_effect() if profile is not None else ():
                    model = models.get(term.name)
                    if model is None or term.value is False:
                        continue
                    chosen = {} if model.VALUE_FIELD is None else {model.VALUE_FIELD: term.value}
                    found.append(
                        model.model_validate(
                            {
                                "election": term.name,
                                "person": self.pid(person),
                                "from": term.first_year,
                                "until": term.last_year,
                                **chosen,
                            }
                        )
                    )
        return sorted_elections(found)

    def spending(self, spending) -> s.Spending | None:
        if getattr(spending, "spec_omitted", False) and spending.base == 0 and not spending.categories:
            return None
        categories = None
        if spending.categories:
            categories = {
                name: s.SpendingCategory(
                    amount_annual=line.amount if line.period == "annual" else None,
                    amount_monthly=line.amount if line.period == "monthly" else None,
                    growth_pct=_growth(line.growth_pct),
                    essential=line.essential,
                    start_year=line.start_year,
                    end_year=line.end_year,
                )
                for name, line in spending.categories.items()
            }
        schedule = None
        if spending.schedule:
            applied = spending._schedule_applied or set()
            # Steps already applied are in today's amounts; only the steps to come remain.
            remaining = [step for k, step in enumerate(spending.schedule) if k not in applied or not self.stepped]
            schedule = [(int(a) if a == int(a) else a, p) for a, p in remaining] or None
        return s.Spending(
            amount_annual=spending.base,
            growth_pct=_growth(spending._yearly_increase_override),
            categories=categories,
            schedule=schedule,
            # Written only when set, so a spec without it extracts unchanged.
            **({"survivor_pct": spending.survivor_pct} if spending.survivor_pct else {}),
        )

    # --- standing policies ---

    def name_policy_accounts(self, person, pid: str) -> None:
        """Give every account a policy references an id (so the policy can name it)."""
        if person.is_deceased:
            return  # (their policies are over, and the accounts are the heir's)
        referenced = [plan.account for plan in person.contribution_plans]
        referenced += [account for account, _ in self.business_plans(person)]
        policy = person.savings_policy
        if policy is not None:
            referenced += [account for account in (policy.sweep_to, policy.source_bank) if account is not None]
        referenced += self.fragment_items("policy_accounts", person)
        for n, account in enumerate(referenced, start=1):
            if getattr(account, "spec_id", None) is None and id(account) not in self.item_ids:
                self.item_ids[id(account)] = f"{pid}_account{n}"

    @staticmethod
    def business_plans(person) -> list[tuple[Any, float]]:
        """The account and rate of the plan the person's business contributes to."""
        active = [job for job in person.jobs if job.self_employed and not job.retired]
        return [
            (account, job.pay.plan_contribution_percent)
            for job in active
            if job.pay.plan_contribution_percent
            and (account := job.retirement_account or job.pay.sep_account) is not None
        ]

    def policies(self, person) -> dict:
        from ..policies import MAX

        if person.is_deceased:
            return {}

        def window(plan) -> dict[str, Any]:
            written = getattr(plan, "spec_window", None)
            if written is not None:  # built from a spec: the window as written
                start, end, until_age = written
                return {"start": start, "end": end, "until_age": until_age}

            def text(period):
                return None if period is None else f"{period[0]:04d}-{period[1]:02d}"

            return {"start": text(plan.start), "end": text(plan.end)}

        plans = [
            s.ContributionPlan(
                account=cast(str, self.item_id(plan.account)),
                amount_annual=None if plan.amount_annual in (None, MAX) else float(plan.amount_annual),
                max_out=plan.amount_annual == MAX,
                pay_pct=plan.pct_of_pay,
                source=cast(Any, plan.source),
                bucket=cast(Any, plan.bucket),
                months=len(plan.months) if plan.months == tuple(range(1, len(plan.months) + 1)) else list(plan.months),
                **window(plan),
                **self.plan_year_to_date(plan),
            )
            for plan in person.contribution_plans
            if self.is_paid(person, plan)
        ]
        plans += [
            s.ContributionPlan(account=cast(str, self.item_id(account)), profit_pct=percent)
            for account, percent in self.business_plans(person)
        ]
        out: dict[str, Any] = {"contribution_plans": plans or None}
        policy = person.savings_policy
        if policy is not None and policy.sweep_to is not None:
            out["savings_policy"] = s.SavingsPolicy(
                cash_floor=policy.cash_floor,
                sweep_to=cast(str, self.item_id(policy.sweep_to)),
                source_bank=self.item_id(policy.source_bank) if policy.source_bank is not None else None,
                start_year=policy.start_year,
                end_year=policy.end_year,
            )
        return out

    def plan_year_to_date(self, plan) -> dict[str, Any]:
        """The ``year_to_date`` field of a contribution plan that has put something in this year, or has all of a yearly amount
        to come."""
        from ..policies import MAX

        contributed = plan.contributed_ytd(self.start) if self.year_under_way else 0.0
        yearly = self.year_under_way and plan.source == "bank" and plan.amount_annual not in (None, MAX)
        return {"year_to_date": {"contributed": contributed}} if contributed or yearly else {}

    def name_like_accounts(self, person, pid: str) -> None:
        """Give an id to each account that is drawn beside others of its kind, by which their order is told."""
        for alike in self.model.registries.like_accounts(person) if self.stepped else ():
            for n, account in enumerate(alike, start=1):
                kind = type(account).__name__.lower() if getattr(account, "kind", None) is None else account.kind.code
                self.item_id(account, f"{pid}_{kind}{n}")

    def account_order(self, person, pid: str) -> list[str] | None:
        """The ids of the person's like accounts whose order is not the builder's (by id, the primary bank account first)."""
        found: list[str] = []
        for alike in self.model.registries.like_accounts(person) if self.stepped else ():
            ids = [cast(str, self.item_id(account)) for account in alike]
            primary = [not getattr(account, "primary", False) for account in alike]
            if ids != [one for _, one in sorted(zip(primary, ids, strict=True))]:
                found += ids
        return found or None

    def works_past_retirement(self, person) -> bool:
        """Whether the person has reached their retirement age and has a job they took since, or takes one by an event to
        come: on loading, that age would end it."""
        if not person.retirement_triggered:
            return False
        pid = self.pid(person)
        return any(not job.retired for job in person.jobs) or any(
            isinstance(event, s.ChangeJobEvent) and event.person == pid and event.new_job is not None
            for event in self.pending_sources()
        )

    @staticmethod
    def without_plans_of_accounts(person: s.Person) -> s.Person:
        """``person`` without the ``year_to_date`` of the contribution plans that follows from their accounts'."""
        for plan in person.contribution_plans or ():
            given = plan.year_to_date
            if given is not None:
                plan.year_to_date = None
                follows = contributed_by_plan(person, plan)
                if abs(follows - given.contributed) > _RESIDUE or not follows:
                    plan.year_to_date = given
        return person

    def is_paid(self, person, plan) -> bool:
        """Whether a contribution plan still has something to pay it: one from payroll needs the job that offers the plan,
        or for another account a job with an employer, now or to come."""
        if plan.source != "payroll":
            return True
        jobs = [job for job in person.jobs if not job.retired]
        if plan.elects:
            return plan.account.job in jobs
        pid = self.pid(person)
        return any(not job.self_employed for job in jobs) or any(
            isinstance(event, s.ChangeJobEvent) and event.person == pid and event.new_job is not None
            for event in self.pending_sources()
        )

    # --- jobs ---

    def jobs(self, person) -> tuple[list[s.Job], dict[int, str]]:
        jobs, ids = [], {}
        active = [job for job in person.jobs if not job.retired]
        for index, job in enumerate(active):
            needs_id = job.retirement_account is not None or any(p.job is job for p in person.pensions)
            job_id = self.item_id(job, f"{self.pid(person)}_job{index + 1}" if needs_id else None)
            if job_id is not None:
                ids[job.unique_id] = job_id
            if job.self_employed:
                continue  # a fragment's "work" extractor writes it
            salary = job.salary
            bonus = salary.bonus_plan
            jobs.append(
                s.Job(
                    id=job_id,
                    company=job.company,
                    role=job.role,
                    salary_annual=salary.base,
                    raise_pct=_growth(salary._yearly_increase_override),
                    bonus_pct=bonus.target_pct if bonus is not None else salary.yearly_bonus,
                    bonus_fixed_annual=bonus.fixed_annual if bonus is not None and bonus.fixed_annual else None,
                    bonus_range_pct=bonus.range_pct if bonus is not None else None,
                    signon_bonus=bonus.signon if bonus is not None and not job._signon_paid else 0.0,
                    raises=sorted((y, p) for y, p in salary.raises.items() if y > self.start) or None,
                    start_year=self.job_start(job),
                    end_year=_year_or_month(job.end, first=False) if job.end is not None else None,
                    stock_plan=None if job.stock_plan is None else self.stock_plan(job.stock_plan),
                    years_of_service=self.years_of_service(job),
                    last_year_payroll_wages=self.last_years_wages(person, job),
                    espp=self.stock_purchase_plan(job.espp),
                    remote_from=list(job.remote_from) or None,
                    detached=True if job.detached else None,
                    covered_by_agreement=list(job.covered_by_agreement) or None,
                    **self.situs(job),
                    **self.item_blocks(job, "Job"),
                    **self.fragment_fields("job", person, item=job, job_ids=ids),
                )
            )
        self.written_jobs.update(ids.values())
        return _sorted(jobs) + self.fragment_items("work", person, job_ids=ids), ids

    def job_start(self, job) -> "int | str | None":
        """When the job starts, for one still to come or one that began in the course of a year under way (its pay so far is
        that of the months since)."""
        now = (self.start, self.model.month)
        if job.start is not None and job.start > now:
            return _year_or_month(job.start, first=True)
        if not self.year_under_way:
            return None
        first = job.first_month_paid
        return _ym((self.start, first)) if first > self.model.first_month_of_year else None

    def last_years_wages(self, person, job) -> float | None:
        """What the employer paid the person last year for a job with a plan, with what it paid for jobs there that have ended,
        which are not written."""
        if job.retirement_account is None:
            return None
        there = [one for one in person.jobs if one.employer_pay is job.employer_pay]
        ended = [one for one in there if one.retired and job is next(j for j in there if not j.retired)]
        return sum(one.payroll_wages_in(self.start - 1) for one in (job, *ended)) or None

    @staticmethod
    def years_of_service(job) -> int | None:
        """The years a job with a plan that vests its employer's money has paid so far."""
        match = getattr(job.retirement_account, "match", None)
        return job.years_of_service or None if match is not None and match.vesting_years else None

    def stock_purchase_plan(self, espp) -> s.EmployeeStockPurchasePlan | None:
        if espp is None:
            return None
        return s.EmployeeStockPurchasePlan(
            contribution_pct=espp.contribution_pct,
            discount_pct=espp.discount_pct,
            purchase_months=list(espp.purchase_months),
            lookback=espp.lookback,
            disposition=cast(Any, espp.disposition),
            set_aside=espp.set_aside or None,
            offering_price_pct=espp.offering_price_pct,
            bought_this_year=espp.bought_this_year or None,
        )

    def stock_plan(self, plan) -> s.StockPlan:
        from ..work.stock import VestingSchedule

        equity = self.base.equity_comp
        default = VestingSchedule.from_name(equity.default_schedule, equity.default_vesting_years)
        schedule = _none_if(_pcts(plan.schedule), _pcts(default))
        signon_schedule = _pcts(plan.signon_schedule)
        price = plan.price.now  # the saved household's price index is 1.0 this month
        # Whether this year's grants are made: in January, or with the plan.
        given = self.stepped and self.model.month > 1 and self.model.year >= plan.start_year
        signon = 0.0
        signon_grant = None
        if self.model.year <= plan.start_year and not given:
            # The sign-on grant: issued in the plan's first year (still to come for a job that starts later) and not yet
            # vesting (existing grants were given their pre-start vests).
            signon_grant = next(
                (g for g in reversed(plan.grants) if g.grant_year == plan.start_year and g.vested_through_year is None),
                None,
            )
            if signon_grant is not None:
                signon = signon_grant.value_at_grant
        existing = []
        for grant in plan.grants:
            if grant is signon_grant or grant.unvested_fraction <= 1e-12:
                continue
            existing.append(
                s.StockGrant(
                    grant_year=grant.grant_year,
                    value=grant.value_at_grant,
                    vesting_schedule_pct=cast(list[float], _pcts(grant.schedule)),
                    unvested_value=None
                    if abs(price - grant.price_index_at_grant) < 1e-12
                    else grant.value_at_grant * grant.unvested_fraction * price / grant.price_index_at_grant,
                )
            )
        # The refreshers still to come, counted from the start of the saved household.
        elapsed = max(0, self.model.year - plan.start_year)  # none yet for a job still to start
        first = max(plan.refresher_start_year, elapsed + given)
        growth = (1 + plan.refresher_growth_percent / 100) ** (first - plan.refresher_start_year)
        return s.StockPlan(
            signon_value=signon,
            refresher_value=plan.refresher_value * growth,
            refresher_start_year=first - elapsed,
            refresher_growth_pct=plan.refresher_growth_percent,
            vesting_schedule_pct=schedule,
            signon_vesting_schedule_pct=None if signon_schedule == _pcts(plan.schedule) else signon_schedule,
            disposition=plan.disposition,
            growth_pct=_growth(plan._growth_rate_override),
            options=[
                s.StockOption(
                    kind=o.kind,
                    exercise_year=o.exercise_year,
                    exercise_cost=o.exercise_cost,
                    value=o.value * price,
                    sell_at_exercise=o.sell_at_exercise,
                )
                for o in plan.options
                if not o.exercised and o.exercise_year >= self.model.year
            ],
            existing_grants=existing or None,
        )

    # --- accounts ---

    def accounts(self, person, job_ids: dict[int, str]) -> list:
        from ..account.cash_reserve import CashReserve

        out: list = []
        for bank in person.bank_accounts:
            out.append(
                s.BankAccount(
                    kind="bank",
                    id=self.item_id(bank),
                    company=bank.company,
                    type=bank.type,
                    balance=bank.balance,
                    interest_pct=_growth(bank._interest_rate_override),
                    compounding=None
                    if bank.compound_rate == self.base.accounts.bank.compound_rate
                    else cast(Any, {v: k for k, v in COMPOUNDING_PERIODS.items()}.get(bank.compound_rate)),
                    reserve=bank.reserve,
                    joint=getattr(bank, "joint_owner", None) is not None,
                    **self.situs(bank),
                )
            )
        self.mark_first_bank(person, out)
        for account in self.model.agents_by_type.get(CashReserve, ()):
            if account.owner is person and account.balance > 0:
                out.append(
                    s.CashReserveAccount(
                        kind="cash_reserve",
                        id=self.item_id(account),
                        name=account.name,
                        balance=account.balance,
                        release_on=account.release_on,
                        interest_pct=account.interest_pct,
                        **self.situs(account),
                    )
                )
        for holding in person.fixed_income_holdings:
            if holding.matured:
                continue
            out.append(
                s.FixedIncomeAccount(
                    kind="fixed_income",
                    id=self.item_id(holding),
                    instrument=holding.kind,
                    name=None if holding.name == _DEFAULT_FIXED_NAMES[holding.kind] else holding.name,
                    # A CD's face excludes its pre-start accrued interest (which is part of the balance).
                    face=holding.balance - (holding.accrued_interest if holding.kind == "cd" else 0.0),
                    rate_pct=holding.rate_pct,
                    maturity=_ym(holding.maturity)
                    if holding.maturity is not None and holding.kind != "i_bond"
                    else None,
                    purchased=None if holding.purchased == (self.start, self.model.month) else _ym(holding.purchased),
                    state_tax_exempt=None
                    if holding.state_tax_exempt == (holding.kind in ("treasury", "i_bond"))
                    else holding.state_tax_exempt,
                    tax_exempt=holding.tax_exempt,
                    early_withdrawal_penalty_months=holding.early_withdrawal_penalty_months,
                    reserve=holding.reserve,
                    accrued_interest=holding.accrued_interest,
                    cost_basis=None
                    if abs(holding.cost_basis - holding.balance) < 0.005
                    or (self.stepped and holding.kind in ("cd", "treasury"))  # (nothing reads theirs)
                    else holding.cost_basis,
                    **self.situs(holding),
                )
            )
        for account in person.brokerage_accounts:
            lots = account.lots
            if not lots:
                balance, spec_lots = None, None
            elif (
                len(lots) == 1
                and lots[0].value == lots[0].cost_basis
                and (lots[0].acquired_year, lots[0].acquired_month) == (self.start, self.model.month)
            ):
                balance, spec_lots = lots[0].value, None
            else:
                balance = None
                spec_lots = [
                    s.TaxLot(
                        value=lot.value,
                        cost_basis=lot.cost_basis,
                        acquired_year=lot.acquired_year,
                        acquired_month=self._lot_month(lot),
                    )
                    for lot in lots
                ]
            out.append(
                s.BrokerageAccount(
                    kind="brokerage",
                    id=self.item_id(account),
                    company=account.company,
                    balance=balance,
                    lots=spec_lots,
                    growth_pct=_growth(account._growth_rate_override),
                    dividend_yield_pct=account._dividend_yield_override,
                    reinvest_dividends=account.reinvest_dividends,
                    joint=getattr(account, "joint_owner", None) is not None,
                    security=account.security,
                    community_property=self.community_property(account, account.joint_owner is not None),
                    **{
                        **self.item_blocks(account, "BrokerageAccount"),
                        **self.fragment_fields("account", person, item=account),
                    },
                    **_invest(account),
                    **self.situs(account),
                )
            )
        out += self.fragment_items("accounts", person, job_ids=job_ids)
        out += self.registered_accounts(person)
        for pension in person.pensions:
            if pension.paid_out:
                continue  # its lump sum is in the bank or an IRA
            formula = pension.benefit_multiplier is not None
            history = dict(pension.salary_history) or None
            final_salary = pension.final_salary
            years, accrues = pension.years_of_service, pension.accrues_service
            sponsor = pension.sponsoring_job()
            if accrues and sponsor is not None and sponsor.retired:
                # The service ended with the job, which is not written. That of this year is still to be credited.
                accrues = False
                if sponsor.last_paid_year == self.start:
                    years += 1
                    history = {**(history or {}), self.start: sponsor.salary.base} if formula else history
                    final_salary = pension.final_salary_with(history, sponsor.salary.base) if formula else final_salary
            # The reductions are fixed when payments start: one that pays is written with what it pays, unless service
            # still changes the formula's benefit.
            job = pension.sponsoring_job() if pension.accrues_service else None
            fixed = pension.commencement_factor is not None and (not formula or job is None or job.retired)
            if fixed:
                formula, history, final_salary = False, None, None
            if history and final_salary == pension._final_average(history, pension.final_average_years):
                final_salary = None
            rollover = pension.rollover_account
            # The tax-free part of each payment is fixed when payments start: written with that month and the whole basis,
            # unless they would not give it. Then the rest of the basis is written, as for payments that begin now.
            start_age, payout_start, basis = pension.start_age, pension.payout_start, pension.employee_basis
            if self.stepped and basis:
                terms = pension.started_terms()
                if terms is not None and (fixed or terms[1] == start_age):
                    payout_start, start_age = terms
                else:
                    payout_start, basis = None, pension.remaining_basis
                    if pension.payout_start is not None and start_age is None:
                        start_age = pension.started_age
            out.append(
                s.Pension(
                    kind="pension",
                    id=self.item_id(pension),
                    company=pension.company,
                    vesting_years=pension.vesting_years,
                    benefit_annual=0.0 if formula else pension.benefit_amount * (pension.commencement_factor or 1.0),
                    start_age=start_age,
                    cola_pct=pension.cola_percent,
                    survivor_pct=pension.survivor_percent,
                    years_of_service=_none_if(years, pension.vesting_years),
                    benefit_multiplier_pct=None if fixed else pension.benefit_multiplier,
                    final_salary_annual=final_salary,
                    job=job_ids.get(pension.job.unique_id) if pension.job is not None else None,
                    accrues_service=accrues,
                    salary_history_annual=history,
                    final_average_years=None if fixed else pension.final_average_years,
                    normal_retirement_age=pension.normal_retirement_age,
                    early_retirement_reduction_pct=None if fixed else pension.early_reduction_pct_per_year or None,
                    survivor_reduction_pct=None if fixed else cast(Any, pension.survivor_reduction),
                    employee_basis=basis,
                    lump_sum_option=pension.lump_sum,
                    lump_sum_amount=pension.lump_sum_amount,
                    lump_sum_rate_pct=pension.lump_sum_rate_pct,
                    rollover_account=None
                    if rollover is None
                    else (getattr(rollover, "spec_id", None) or self.item_ids.get(id(rollover))),
                    payout_start=payout_start,
                    **self.situs(pension),
                )
            )
        out += self.annuities(person)
        for daf in person.donor_advised_funds:
            out.append(
                s.DonorAdvisedFund(
                    kind="daf",
                    id=self.item_id(daf),
                    name=daf.fund_name,
                    balance=daf.balance,
                    growth_pct=daf.growth_rate,
                    management_fee_pct=daf.management_fee,
                    distribution_pct=daf.distribution_rate,
                    **self.situs(daf),
                )
            )
        for trust in person.trusts:
            out.append(
                s.Trust(
                    kind="trust",
                    id=self.item_id(trust),
                    trust_type=trust.trust_type.value,
                    beneficiaries=[self.pid(b) for b in trust.beneficiaries if self.is_written(b)],
                    name=trust.name,
                    balance=trust.balance,
                    growth_pct=_growth(trust._growth_rate_override),
                    asset_class=trust.asset_class,
                    **self.situs(trust),
                )
            )
        return out

    def mark_first_bank(self, person, written: list) -> None:
        """Mark the first of the bank accounts ``written`` as ``primary``, the one the income goes to, when it was marked so
        in the source spec or when the builder would put another one first. A joint account that was not is left alone: as
        the primary one it would take the spouse's income too."""
        banks = person.bank_accounts
        if not banks:
            return
        marked = [getattr(bank, "spec_primary", False) for bank in banks]
        if self.spec_built:
            moved = any(marked) or _sorted(written)[0] is not written[0]
            first = marked[0] or (moved and banks[0].joint_owner is None)
        else:
            first = len(banks) > 1
        if first:
            written[0].primary = True

    def annuities(self, person) -> list[s.Annuity]:
        """The person's annuities in force. One annuitized in the run is written as already paying (``in_payout``, or
        its reserve as the balance of a ``lump_sum`` contract), and a joint contract with one life left as that
        person's own."""
        from ..insurance.annuity import AnnuityPayoutType, AnnuityType

        config = self.base.insurance.annuity
        out = []
        for annuity in self.model.registries.annuities.get_items(person):
            if not annuity.is_active:
                continue
            if annuity.annuity_type == AnnuityType.DEFERRED:
                default_start = config.default_payout_start_age
            elif annuity.annuity_type == AnnuityType.IMMEDIATE:
                default_start = person.age
            else:
                default_start = None  # FIXED / VARIABLE stay in accumulation
            balance = annuity.balance + annuity.annuitized_reserve
            payout_type, payout = annuity.payout_type, annuity.monthly_payout
            joint, survivor_pct = annuity.joint_annuitant, annuity.survivor_percent
            if payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR and (
                annuity.survivor_phase or annuity.second_life_ended
            ):
                if annuity.survivor_phase:
                    payout *= survivor_pct / 100
                payout_type, joint, survivor_pct = AnnuityPayoutType.LIFE_ONLY, None, 100.0
            if annuity.insurer_funded and not payout:
                continue  # nothing more to come (a joint contract with no survivor's share)
            payments_left, exclusion_pct = None, annuity.exclusion_pct
            if annuity.insurer_funded:
                payments_left = _none_if(annuity.remaining_period_certain_payments, annuity.default_payments_left())
            # As entered before the first month; after it, with the rest of the basis and the share fixed at the start.
            started = None if self.stepped else annuity.payout_start
            basis = annuity.payout_terms.basis if started else annuity.basis
            if annuity.is_annuitized and annuity.basis and exclusion_pct is None and not started:
                # The untaxed share is fixed when the payments begin: written unless the contract as written gives it.
                same_terms = payout_type == annuity.payout_type
                if not (same_terms and annuity.exclusion_ratio == annuity.computed_exclusion_ratio()):
                    exclusion_pct = annuity.exclusion_ratio * 100
            out.append(
                s.Annuity(
                    kind="annuity",
                    id=self.item_id(annuity),
                    annuity_type=annuity.annuity_type.name.lower(),
                    balance=balance,
                    interest_pct=_none_if(annuity.interest_rate, config.default_interest_rate),
                    payout_type=payout_type.name.lower(),
                    payout_start_age=_none_if(annuity.payout_start_age, default_start),
                    payout_monthly=payout,
                    period_certain_years=_none_if(annuity.period_certain_years, config.default_period_certain_years),
                    surrender_charge_years=_none_if(
                        annuity.surrender_charge_years, config.default_surrender_charge_years
                    ),
                    surrender_charge_pct=_none_if(annuity.surrender_charge_rate, config.default_surrender_charge_rate),
                    joint_annuitant=self.pid(joint) if joint is not None else None,
                    survivor_pct=survivor_pct,
                    basis=None if annuity.qualified else _none_if(basis, balance),
                    purchase_year=_none_if(annuity.purchase_year, int(started[:4]) if started else self.start),
                    qualified=annuity.qualified,
                    in_payout=annuity.insurer_funded,
                    cola_pct=annuity.cola_percent,
                    payments_left=payments_left,
                    annuitant_deceased=annuity.annuitant_deceased
                    and payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN,
                    exclusion_pct=exclusion_pct,
                    payout_start=started,
                    **self.situs(annuity),
                )
            )
        return out

    def _lot_month(self, lot) -> int | None:
        """A lot's acquisition month, or None when it is the builder's default for its year."""
        default = self.model.month if lot.acquired_year == self.start else 1
        return None if lot.acquired_month == default else lot.acquired_month

    # --- debts, housing, insurance ---

    def loan_terms(self, loan, *, on_schedule: bool = True) -> dict[str, Any]:
        """A loan's statement fields: as entered (builder provenance) before the run steps, else today's
        state (original amount and term, payments made so far, current balance).

        A loan behind its original schedule is written with ``schedule: statement``, which trusts its balance. Not
        ``on_schedule`` (in deferment, or on an income-driven plan), its payment says nothing about when it is repaid,
        so the months remaining are written in its place."""
        entered = getattr(loan, "spec_loan_inputs", None)
        if entered is not None and not self.stepped:
            return dict(entered)
        from ..debt.terms import amortizing_payment, balance_tolerance, scheduled_balance

        default_payment = amortizing_payment(loan.loan_amount, loan.yearly_interest_rate, loan.term_months)
        payment = loan.monthly_payment
        made = loan.payments_made
        if loan.origination is not None:
            from ..debt.terms import months_between

            made_from_origination = max(0, months_between(loan.origination, (self.model.year, self.model.month)) - 1)
        else:
            made_from_origination = None
        default_balance = scheduled_balance(loan.loan_amount, loan.yearly_interest_rate, payment, made)
        origination = loan.origination
        if origination == (self.model.year, self.model.month) and loan.payment_due:
            # Refinanced since the last month ran, with a payment due in the coming one: written as made at the end of
            # the last month, which is the same moment. (A loan made in the coming month pays the month after.)
            origination = (origination[0], origination[1] - 1) if origination[1] > 1 else (origination[0] - 1, 12)
        years = loan.term_months / 12
        whole = years == int(years)
        skipped = made_from_origination is not None and made < made_from_origination - 1
        above = loan.principal > default_balance + balance_tolerance(loan.loan_amount)
        behind = loan.schedule == "statement" or skipped or above
        resumes: dict[str, Any] = {}
        if behind and not on_schedule:
            resumes = {"payment_monthly": None, "remaining_months": loan.remaining_months}
        return {
            "original_amount": loan.loan_amount,
            "balance": (
                loan.principal if behind else _none_if(loan.principal, default_balance if made else loan.loan_amount)
            ),
            "rate_pct": loan.yearly_interest_rate,
            "term_years": int(years) if whole else None,
            "term_months": None if whole else loan.term_months,
            "payment_monthly": None if abs(payment - default_payment) < 1e-9 else payment,
            "origination": None if origination is None else f"{origination[0]}-{origination[1]:02d}",
            # The origination implies first payment the month after; a refinance pays in its own month.
            # A loan that has skipped every payment says so.
            "payments_made": None if (made == 0 and not skipped) or made == made_from_origination else made,
            "extra_principal_monthly": loan.extra_principal_monthly,
            "schedule": "statement" if behind else "contract",
            **resumes,
        }

    def debts(self, person, housing: list | None = None) -> list:
        from ..debt.student_loan import StudentLoanRepaymentPlan

        out: list = []
        for loan in person.car_loans:
            out.append(
                s.CarLoan(
                    kind="car", id=self.item_id(loan), name=loan.name, **self.loan_terms(loan), **self.situs(loan)
                )
            )
        for loan in person.student_loans:
            out.append(
                s.StudentLoan(
                    kind="student",
                    id=self.item_id(loan),
                    loan_type=loan.loan_type.name.lower(),
                    school=loan.school_name,
                    in_deferment=loan.in_deferment if loan.deferment_until is None else False,
                    repayment_plan=loan.repayment_plan.name.lower(),
                    deferment_until=loan.deferment_until
                    if loan.deferment_until is not None and loan.deferment_until >= self.start
                    else None,
                    qualifying_payments=loan.qualifying_payments,
                    inherited=None if loan.borrower is person else True,
                    **self.loan_terms(
                        loan,
                        on_schedule=not loan.in_deferment and loan.repayment_plan is StudentLoanRepaymentPlan.STANDARD,
                    ),
                    **self.situs(loan),
                )
            )
        debt_cfg = self.base.debt.credit_card
        for card in person.credit_cards:
            out.append(
                s.CreditCard(
                    kind="credit_card",
                    id=self.item_id(card),
                    name=getattr(card, "card_name", card.name),
                    credit_limit=card.credit_limit,
                    balance=card.balance,
                    rate_pct=_none_if(card.yearly_interest_rate, debt_cfg.default_interest_rate),
                    minimum_payment_pct=_none_if(
                        card.minimum_payment_percent, debt_cfg.default_minimum_payment_percent
                    ),
                    card_type=card.card_type.name.lower() if getattr(card, "card_type", None) is not None else None,
                    payment_strategy=card.payment_strategy.value,
                    payment_monthly=card.fixed_payment,
                    spending_charged_pct=card.spending_charge_pct,
                    **self.situs(card),
                )
            )
        for line in person.home_equity_lines:
            home_id = getattr(line.home, "spec_id", None) or self.item_ids.get(id(line.home))
            if not line.home.sold and home_id is not None:  # a sale paid it off
                out.append(self.home_line(line, home_id))
        if person.debt:
            out.append(s.UnpaidBills(kind="unpaid_bills_debt", balance=person.debt))
        return out

    def home_line(self, line, home_id: str) -> s.HomeEquityLine | s.BridgeLine:
        """A line of credit secured by the home ``home_id``."""
        from ..debt.bridge import DatedBridgeLine

        if isinstance(line, DatedBridgeLine):
            return s.BridgeLine(
                kind="bridge_line",
                id=self.item_id(line),
                home=home_id,
                name=_none_if(line.name, f"Bridge on {line.home.name}"),
                credit_limit=line.credit_limit,
                rate_pct=line.yearly_interest_rate,
                interest_mode=line.interest_mode,
                drawn_principal=float(line.drawn_principal),
                capitalized_interest=float(line.capitalized_interest),
                accrued_interest=float(line.accrued_interest),
                accrued_through=line.accrued_through,
                # A line past its maturity is closed (no credit, nothing owed).
                maturity=line.maturity
                if line.maturity is not None and line.maturity >= date(self.model.year, self.model.month, 1)
                else None,
                **self.year_to_date(line),
            )
        return s.HomeEquityLine(
            kind="heloc",
            id=self.item_id(line),
            home=home_id,
            name=_none_if(line.name, f"HELOC on {line.home.name}"),
            credit_limit=line.credit_limit,
            balance=line.balance,
            rate_pct=line.yearly_interest_rate,
            improvement_balance=line.improvement_balance,
            payment_strategy=cast(Any, line.payment_strategy.value),
            payment_monthly=line.fixed_payment,
            **self.year_to_date(line),
        )

    def _upfront_insurance(self, mortgage) -> dict:
        """The fields for what was paid at once for the insurance of ``mortgage``, while some of it may still count: not a
        guarantee fee of an earlier year."""
        premium = mortgage.upfront_insurance
        if premium is None or premium.ended is not None:
            return {}
        if premium.months != 1:
            return {"upfront_insurance": premium.amount}
        paid = premium.paid or mortgage.borrowed
        if paid is not None and paid[0] < self.model.year:
            return {}
        return {"upfront_insurance": premium.amount, "upfront_insurance_kind": "guarantee_fee"}

    def housing(self, person) -> list:
        out: list = [self.home(person, home, index) for index, home in enumerate(person.homes_in_order)]
        for apartment in person.apartments:
            out.append(
                s.Rental(
                    kind="rental",
                    id=self.item_id(apartment),
                    name=apartment.name,
                    rent_monthly=apartment.monthly_rent,
                    rent_growth_pct=_growth(apartment._yearly_increase_override),
                    kept_by_heir=apartment.kept_by_heir,
                    **self.situs(apartment),
                )
            )
        return out

    @staticmethod
    def main_since(person, home) -> str | None:
        """When ``home`` became the main one, for one that was not since its purchase."""
        if not person.main_homes or person.main_homes[-1][1] is not home:
            return None
        since = person.main_homes[-1][0]
        return None if since is None or since == home.purchase_period else f"{since[0]}-{since[1]:02d}"

    def main_home_sold_in(self, person) -> str | None:
        """When the person's last main home was sold, while a home they buy still takes its place."""
        from ..model import month_index
        from ..people.person import MOVING_MONTHS

        sold = person.main_home_sold_in
        if sold is None or month_index(self.start, self.model.month) - month_index(*sold) > MOVING_MONTHS:
            return None
        return f"{sold[0]}-{sold[1]:02d}"

    def sold_home_id(self, person, home) -> str | None:
        """The id given to the gain on ``home``, which the person sold this year."""
        origins = (entry.origin for entry in person.income.entries)
        found = next((one for one in origins if getattr(one, "unique_id", None) == home.unique_id), None)
        return None if found is None else self.item_id(found)

    def homes_sold(self, person) -> "list[dict[str, Any]]":
        """The homes the person sold this year, with what was paid on them until then, and those that somebody who died in it
        left to an heir, or to a spouse who has married again."""
        kept, out = person.paid_on_sold_homes, []
        survivor = person.spouse
        if person.is_deceased and (survivor is None or survivor.spouse is not None):
            left = person.paid_in_last_year
            kept = replace(
                kept,
                homes=[*kept.homes, *left.homes],
                home_equity_lines=[*kept.home_equity_lines, *left.home_equity_lines],
            )
        ranks = [home.rank for home in (*person.homes, *kept.homes)]
        for number, home in enumerate(kept.homes, start=1):
            sold = home in person.paid_on_sold_homes.homes  # (else it is the heir's, with its id)
            named = self.sold_home_id(person, home) or f"{self.pid(person)}_sold_{number}"
            home_id = self.item_id(home, named) if sold else None
            lines = [line for line in kept.home_equity_lines if line.home.unique_id == home.unique_id]
            bought = home.purchase_period
            out.append(
                {
                    "month": home.left_in,
                    "id": home_id,
                    "main": True if len(ranks) > 1 and home.rank == min(ranks) else None,
                    "joint": home.joint,
                    "bought": _ym(bought) if bought is not None and bought[0] == self.start else None,
                    "property_tax_paid": home.property_tax_paid_this_year or None,
                    "mortgage": None if home.mortgage is None else self.sold_home_loan(home.mortgage),
                    "lines": [self.sold_home_loan(line) for line in lines if line.lien.tracks_use] or None,
                    **self.place(home),
                }
            )
        return out

    def sold_home_loan(self, loan) -> dict[str, Any]:
        """What was paid this year on a mortgage or a line of credit until the sale of its home repaid it."""
        borrowed, insured = getattr(loan, "borrowed", None), {}
        figures = {"interest_paid": loan.interest_paid_this_year, "insurance_paid": loan.insurance_paid_this_year}
        balances = {start.month: start.balance for start in loan.lien.month_starts}
        home_debt = {start.month: start.home_debt for start in loan.lien.month_starts}
        if getattr(loan, "upfront_insurance", None) is not None:
            ended = loan.year_so_far().get("ended_insurance", ())
            insured = {**self._upfront_insurance(loan), "term_months": loan.term_months}
            insured["ended_insurance"] = [self._ended_insurance(premium) for premium in ended] or None
        return {
            **{name: amount or None for name, amount in figures.items()},
            "balances": balances or None,
            "home_debt": home_debt if home_debt != balances else None,
            "taken_out": None if borrowed is None else _ym(borrowed),
            "grandfathered_debt": getattr(loan.lien, "carried_grandfathered_debt", None),
            **insured,
        }

    def home(self, person, home, index: int) -> s.Home:
        """``home``, the ``index``-th of the person's."""
        mortgage = None
        if home.mortgage is not None:
            m = home.mortgage
            terms = self.loan_terms(m)
            if m.rate_compounding == "semiannual":
                terms["rate_pct"] = m.quoted_rate_pct
            original_schedule = m.original_schedule
            privilege = None
            if m.prepayment_privilege is not None:
                cap = m.prepayment_privilege
                as_of = date(self.model.year, self.model.month, 1)
                entered = getattr(m, "spec_prepayment_privilege", None) if not self.stepped else None
                privilege = entered or s.MortgagePrepaymentPrivilege(
                    anniversary=cap.anniversary,
                    annual_limit_pct=float(cap.annual_limit_pct),
                    basis_amount=float(cap.basis_amount),
                    used=float(cap.used_for(as_of)),
                )
            mortgage = s.Mortgage(
                pmi=m.pmi,
                pmi_monthly=m.pmi_monthly,
                **self._upfront_insurance(m),
                appraised_value=m.appraised_value,
                escrow_monthly=m.escrow_monthly if not self.stepped else None,
                rate_compounding=m.rate_compounding,
                original_schedule=(
                    None if original_schedule is None else s.OriginalSchedule(**asdict(original_schedule))
                ),
                acquisition_debt=m.acquisition_cap,
                grandfathered_debt=m.lien.carried_grandfathered_debt,
                prepayment_privilege=privilege,
                **self.year_to_date(m),
                **terms,
            )
        e = home.expenses
        basis = home.cost_basis + (home.total_improvements if self.stepped else 0.0)
        home_id = self.item_id(home)
        if home_id is None and any(line.home is home for line in person.home_equity_lines):
            home_id = self.item_id(home, f"{self.pid(person)}_home_{index}")
        return s.Home(
            kind="home",
            id=home_id,
            name=home.name,
            purchase_price=home.purchase_price,
            value_growth_pct=_growth(home._value_yearly_increase_override),
            mortgage=mortgage,
            expenses=s.HomeExpenses(
                property_tax_pct=e.property_tax_percent,
                insurance_pct=e.home_insurance_percent,
                property_tax_annual=e.property_tax_annual,
                property_tax_growth_pct=_growth(e.property_tax_growth_pct),
                assessed_value=e.assessed_value,
                assessment_growth_cap_pct=e.assessment_growth_cap_pct,
                insurance_annual=e.insurance_annual,
                insurance_growth_pct=_growth(e.insurance_growth_pct),
                maintenance_annual=e.maintenance_amount,
                maintenance_growth_pct=_growth(e._maintenance_increase),
                improvement_annual=e.improvement_amount,
                improvement_growth_pct=_growth(e._improvement_increase),
                hoa_monthly=e.hoa_amount / 12,
                hoa_growth_pct=_growth(e._hoa_increase),
            ),
            current_value=_none_if(home.home_value, home.purchase_price),
            cost_basis=_none_if(basis, home.purchase_price),
            purchase_year=None if home.purchase_period is None else _year_or_month(home.purchase_period, first=True),
            joint=home.joint,
            community_property=self.community_property(home, home.joint),
            inherited_from=home.inherited_from,
            main_since=self.main_since(person, home),
            **self.situs(home),
            **self.item_blocks(home, "Home"),
        )

    def insurance(self, person) -> list:
        from ..insurance.life_insurance import LifeInsuranceType, PremiumIncreaseType

        out: list = []
        life_cfg = self.base.insurance.life
        for policy in person.life_insurance_policies:
            if not policy.is_active:
                continue  # (it has lapsed or was cancelled)
            whole = policy.policy_type == LifeInsuranceType.WHOLE
            if policy.premium_increase_type == PremiumIncreaseType.YEARLY:
                schedule, increase = "yearly_increase", policy.yearly_increase_rate
            elif policy.premium_increase_type == PremiumIncreaseType.AGE_BANDED:
                schedule, increase = "age_banded", None
            else:
                schedule, increase = "level", None
            out.append(
                s.LifeInsurance(
                    kind="life",
                    id=self.item_id(policy),
                    policy="whole" if whole else "term",
                    death_benefit=policy.death_benefit,
                    # One that grows by a rate goes on from today's; one by age is figured from the base each year.
                    premium_monthly=policy.monthly_premium
                    if schedule == "yearly_increase"
                    else policy.base_monthly_premium,
                    term_years=policy.term_years,
                    premium_schedule=cast(Any, schedule),
                    premium_increase_pct=increase,
                    cash_value_growth_pct=_none_if(
                        policy.cash_value_growth_rate, life_cfg.default_cash_value_growth_rate
                    ),
                    loan_interest_pct=_none_if(policy.loan_interest_rate, life_cfg.default_loan_interest_rate),
                    max_missed_payments=_none_if(policy.max_missed_payments, life_cfg.default_max_missed_payments),
                    # One who has died is no beneficiary: the policy pays whom it would without one.
                    beneficiary=self.pid(policy.beneficiary) if self.is_written(policy.beneficiary) else None,
                    issue_year=_none_if(policy.policy_start_year, self.start),
                    issue_month=getattr(policy, "issue_month", None),
                    cash_value=policy.cash_value or None,
                    loan_balance=policy.outstanding_loan_balance or None,
                    premiums_paid=_none_if(policy.total_premiums_paid, policy.cash_value),
                    **self.situs(policy),
                )
            )
        general_cfg = self.base.insurance.general
        for policy in self.model.registries.general_insurance_policies.get_items(person):
            kind = "ltc" if policy.insurance_type.name == "LONG_TERM_CARE" else policy.insurance_type.name.lower()
            model: Any = _POLICY_MODELS.get(kind, s.GeneralInsurance)
            coverage = policy.coverage
            terms = {name: getattr(coverage, name) for name in COVERAGE_TERMS if name in model.model_fields}
            amount = policy.coverage_amount
            if self.stepped and kind == "ltc":  # with the inflation rider's growth so far
                amount *= coverage.benefit_growth_factor
                if coverage.lifetime_benefit_max is not None:
                    terms["lifetime_benefit_max"] = coverage.lifetime_benefit_max * coverage.benefit_growth_factor
            if kind == "ltc":
                terms["lifetime_benefit_paid"] = policy.stat_claims_paid_out or None
            if kind == "disability" and coverage.claim is not None:
                paid_from, benefit = coverage.claim
                terms["claim"] = {
                    "benefit_monthly": benefit,
                    "paid_from": f"{paid_from // 12}-{paid_from % 12 + 1:02d}",
                }
            out.append(
                model(
                    kind=cast(Any, kind),
                    id=self.item_id(policy),
                    company=policy.company,
                    premium_annual=policy.annual_premium,
                    coverage_amount=amount,
                    deductible=policy.deductible,
                    coverage_start_age=_none_if(policy.coverage_start_age, person.age),
                    coverage_end_age=policy.coverage_end_age,
                    premium_increase_pct=_none_if(
                        policy.premium_increase_rate, general_cfg.default_premium_increase_rate
                    ),
                    max_claims_per_year=_none_if(policy.max_claims_per_year, general_cfg.default_max_claims_per_year),
                    began_in=_none_if(policy.policy_start_year, self.start),
                    **terms,
                    **self.situs(policy),
                    **self.fragment_fields("insurance", person, item=policy),
                )
            )
        return out

    # --- healthcare, giving ---

    def healthcare(self, person) -> s.Healthcare | None:
        override = next((agent.annual_cost_override for agent in person.medical_costs), None)
        extra = self.fragment_fields("healthcare", person)
        flags = s.Healthcare(
            medical_costs=bool(person.medical_costs) and override is None,
            medical_costs_annual=self.in_todays_money(override, medical=True),
            long_term_care=bool(person.long_term_care),
            medicaid=any(care.medicaid for care in person.long_term_care),
            facility_spending_offset_pct=next(
                (
                    care.facility_spending_offset_pct
                    for care in person.long_term_care
                    if care.facility_spending_offset_pct is not None
                ),
                None,
            ),
            care=next((self.care_need(care) for care in person.long_term_care), None),
            **extra,
            **self.healthcare_year_to_date(person),
        )
        active = flags.medical_costs or flags.long_term_care or override is not None or any(extra.values())
        return flags if active else None

    @staticmethod
    def care_need(care) -> "s.CareNeed | None":
        """The long-term care the person is in or has had."""
        if not care.care_months_total:
            return None
        return s.CareNeed(
            setting=care.setting.name if care.in_care else None,
            months_left=care.care_months_remaining if care.in_care else 0,
            months_so_far=care.care_months_total,
            program_records=care.program_state or None,
        )

    def healthcare_year_to_date(self, person) -> dict[str, Any]:
        """The ``healthcare.year_to_date`` field: what the person's care has cost them this year."""
        from ..healthcare.public_coverage import PublicHealthCoverage

        if not self.year_under_way:
            return {}
        care = next((agent.year_so_far() for agent in person.medical_costs), {})
        need = next((agent.year_so_far() for agent in person.long_term_care), {})
        # (Somebody who died this year is no longer among the agents.)
        covered = [a for a in self.model.agents if isinstance(a, PublicHealthCoverage) and a.person is person]
        covered += [a for a in person.medicare if a not in covered]
        figures = {
            "medical_costs": care.get("costs"),
            "gross_medical_costs": care.get("gross_costs"),
            "costs_under_policy": care.get("under_policy"),
            "final_medical_costs": care.get("final_costs"),
            "care_months": need.get("charged"),
            "care_costs": need.get("costs"),
            "care_paid_by_program": need.get("program_paid"),
            "public_premiums": next((agent.year_so_far().get("costs") for agent in covered), None),
        }
        return {"year_to_date": figures} if any(figures.values()) else {}

    def giving(self, person) -> list:
        def keeps_years(d) -> bool:
            return d.start_year > self.start or d.frequency_years > 1

        # What somebody who died this year gave to a fund that another advises now is a gift on their last return.
        to_funds = [
            s.Donation(kind="donation", charity=fund.fund_name, amount_annual=0, year_to_date={"cash_given": given})
            for fund in (person.donor_advised_funds if person.is_deceased else ())
            if (given := fund.year_so_far().get("contributed"))
        ]
        return to_funds + [
            s.Donation(
                kind="donation",
                id=self.item_id(d),
                charity=d.charity_name,
                amount_annual=d.annual_amount,
                donation_type=d.donation_type.name.lower(),
                qualified_charity=d.qualified_charity,
                frequency_years=d.frequency_years,
                # A gift made every few years keeps its years.
                start_year=_none_if(d.start_year, self.start) if keeps_years(d) else None,
                end_year=_none_if(d.end_year, self.model.end_year),
                **self.year_to_date(d),
            )
            for d in person.donations
        ]

    # --- relationships and events ---

    def relationships(self, people) -> s.Relationships:
        marriages, seen = [], set()
        for person in people:
            spouse = person.spouse
            if (
                spouse is None
                or spouse.is_deceased
                or person.unique_id in seen
                or spouse.unique_id not in self.person_ids
            ):
                continue
            seen.update({person.unique_id, spouse.unique_id})
            marriages.append(
                s.Marriage(
                    spouses=(self.pid(person), self.pid(spouse)),
                    **self.fragment_fields("marriage", person, item=spouse),
                )
            )
        for source in self.pending_sources():
            if isinstance(source, s.Marriage):
                marriages.append(source)
        widowed = []
        for person in people:
            entries = self.fragment_items("widowed", person)
            died = (person.spouse_death_year, person.spouse_death_month)
            if died[0] is not None and person.spouse is None and all((e.year, e.month) != died for e in entries):
                entries.append(s.Widowed(person=self.pid(person), year=died[0], month=died[1]))
            widowed += sorted(entries, key=lambda entry: (entry.year, entry.month or 1))
        return s.Relationships(marriages=marriages, widowed=widowed or None, final_returns=self.final_returns(people))

    def final_returns(self, people) -> "list[s.FinalReturn] | None":
        """The people who died earlier in a year under way, whose last returns ``people`` settle."""
        if not self.year_under_way:
            return None
        gone = ("accounts", "jobs", "debts", "housing", "public_pensions", "children", "dependents")
        found, ids = [], {person.unique_id: self.pid(person) for person in people}
        settled = [(heir, person) for heir in people for person in heir.final_returns]
        for heir, person in settled:
            self.name_person(person)
            born = person.birth_year * 12 + person.birth_month
            nothing = {**{name: [] for name in gone}, "spending": None, "mortality": "immortal", "death_age": None}
            nothing["age"] = (self.start * 12 + self.model.month - born) // 12
            written = self.person(person)
            nothing["insurance"] = [policy for policy in written.insurance if policy.kind != "life"]  # their premiums
            written = written.model_copy(update=nothing)
            ids[person.unique_id] = self.person_ids.pop(person.unique_id)  # nothing else names them
            self.late_ids.add(written.id)
            died = person.death_period
            found.append(s.FinalReturn(died=f"{died[0]}-{died[1]:02d}", settled_by=self.pid(heir), person=written))
        for final, (_, person) in zip(found, settled, strict=True):
            survivors = (*people, *(other for _, other in settled))
            survivor = next((one for one in survivors if one.deceased_spouse_this_year is person), None)
            final.spouse = None if survivor is None else ids[survivor.unique_id]
        return found or None

    def prior_residence(self, person) -> "list[s.PriorResidence] | None":
        """Years lived in each country before the spec's start: the ones given, plus the years of the run so far."""
        through = self._last_month()
        return [
            s.PriorResidence(
                country=country,
                years=years + (person.residence_years(country, from_age=18, through=through) if self.stepped else 0.0),
            )
            for country, years in person.prior_residence.items()
        ] or None

    def pending_sources(self) -> list:
        """The spec entries behind the not-yet-fired ``LifeEvent`` objects.

        Before the first step they are returned as written. Afterwards an event is re-timed to its
        remaining dates (and ``until`` for a recurring expense), because its anchors or earlier years
        may already have fired. Keep a relative event tied to its anchor if both are first pending on
        the same date (year, month and day, dated or not), so they still fire in that order.
        """
        from ..lifeevents import LifeEvents

        dates: dict[int, list[tuple[int, int | None, int | None]]] = {}
        written: list = []
        for agent in self.model.agents:
            if isinstance(agent, LifeEvents):
                for life_event in agent.life_events:
                    source = getattr(life_event, "spec_source", None)
                    if source is None:
                        continue
                    if id(source) not in dates:
                        dates[id(source)] = []
                        written.append(source)
                    dates[id(source)].append((life_event.year, life_event.month, life_event.day))
        # What still happens after the deaths so far, each source under its own dates.
        sources = []
        for source, left in zip(written, self.after_deaths(written), strict=True):
            if left is not None:
                dates[id(left)] = dates[id(source)]
                sources.append(left)
        if not self.stepped:
            return sources
        first_pending = {
            key: min(pending, key=lambda when: (when[0], when[1] or 0, when[2] or 1)) for key, pending in dates.items()
        }
        by_spec_id = {source.id: source for source in sources if isinstance(source, s.EventBase) and source.id}
        retimed: list[s.Marriage | s.Event] = []
        for source in sources:
            first_year, first_month, first_day = first_pending[id(source)]
            if isinstance(source, s.Marriage):
                retimed.append(source.model_copy(update={"year": first_year}))
                continue
            at = s.At(year=first_year, month=first_month, day=first_day)
            relative = source.at.relative
            if relative is not None:
                anchor = by_spec_id.get(relative.after)
                if anchor is not None and first_pending[id(anchor)] == (first_year, first_month, first_day):
                    at = source.at
            update: dict[str, Any] = {"at": at}
            if isinstance(source, s.MarryEvent) and self.is_before(source.spouse, source.person):
                # The one made first heads the couple, and the builder makes the event's person first.
                update |= {"person": source.spouse, "spouse": source.person}
            if isinstance(source, s.RecurringExpenseEvent):
                update["until"] = s.At(year=max(when[0] for when in dates[id(source)]))
            retimed.append(source.model_copy(update=update))
        return retimed

    def is_before(self, one: str, other: str) -> bool:
        """Whether the person with the spec id ``one`` comes before ``other`` in the household."""
        order = list(self.person_ids.values())
        return one in order and other in order and order.index(one) < order.index(other)

    def deceased(self) -> set[str]:
        """The spec ids of the people of the source spec who have died."""
        built = getattr(self.model, "household", None)
        return set() if built is None else {pid for pid, person in built.people.items() if person.is_deceased}

    def after_deaths(self, sources: list) -> list:
        """Each of the pending ``sources`` as the rest of the run carries it out once somebody has died, None for one that
        then does nothing.

        What the deceased were to do themselves is left out (``EventBase.ACTS_ON``), and so is a marriage to them. An
        event on something they had (a home, a loan, a bank account) names whoever has it now. A move of the deceased
        takes the surviving spouse along, so it is theirs."""
        from .firing import event_items

        built = getattr(self.model, "household", None)
        gone = self.deceased()
        if built is None or not gone:
            return sources
        renters = {id(rental): person for person in self.people() for rental in person.apartments}
        # What the living are still to buy, open or rent is theirs; the same event of the deceased makes nothing.
        makers = {made.id: event.person for event in sources for _, made in event_items(event) if made.id is not None}

        def holder(item_id: str | None) -> str | None:
            item = built.items.get(item_id)
            if item is None:
                maker = makers.get(item_id)
                return None if maker in gone else maker
            owner = getattr(item, "person", None) or renters.get(id(item))
            if owner is None or owner.is_deceased or getattr(item, "sold", False):
                return None
            return self.pid(owner)

        def left(source):
            if isinstance(source, s.Marriage):
                return None if gone.intersection(source.spouses) else source
            if isinstance(source, s.MarryEvent) and source.spouse in gone:
                return None
            target = None if source.ACTS_ON is None else getattr(source, source.ACTS_ON)
            if source.person not in gone:
                if isinstance(source, s.ContributeEvent):
                    target = source.account
                return source if target is None or holder(target) is not None else None
            if isinstance(source, s.MoveEvent):
                spouse = built.people[source.person].spouse
                update = (
                    {"person": self.pid(spouse), "new_spending": None} if spouse and not spouse.is_deceased else None
                )
            else:
                owner = None if target is None else holder(target)
                update = None if owner is None else {"person": owner}
            return None if update is None else source.model_copy(update=update)

        return [left(source) for source in sources]

    def dated_death(self, person) -> "tuple[int, int] | None":
        """The year and month of a ``die`` event still to come in a model that has been stepped, None for a death in
        the birth month of ``death_age``."""
        if not self.stepped or person.death_month is None or person.mortality_mode.value != "fixed_age":
            return None
        return person.get_year_at_age(person.death_age), person.death_month

    def events(self) -> list:
        from ..debt.bridge import DatedBridgeLine

        lines = {self.item_id(line): line for line in self.model.agents if isinstance(line, DatedBridgeLine)}
        pending = self.pending_sources()
        # Who has each rental to end: the renter or their heir now, or whoever starts it later.
        renters = {e.rental.id: e.person for e in pending if isinstance(e, s.StartRentalEvent)}
        for person in self.people():
            renters.update((self.item_id(rental), self.pid(person)) for rental in person.apartments)
        started = {e.new_job.id for e in pending if isinstance(e, s.ChangeJobEvent) and e.new_job is not None}
        jobs = self.written_jobs | started
        ended: list[s.Event] = []
        events: list[s.Event] = []
        for source in pending:
            if isinstance(source, s.Marriage):
                continue
            if isinstance(source, s.EndRentalEvent):
                if source.rental not in renters:
                    continue  # one that has ended has no end to come
                source = source.model_copy(update={"person": renters[source.rental]})
            if isinstance(source, s.ChangeJobEvent) and source.job is not None and source.job not in jobs:
                if source.new_job is None:
                    ended.append(source)  # the job it was to change has ended
                    continue
                source = source.model_copy(update={"job": None, "salary_annual": None, "stop": False, "severance": 0.0})
            if isinstance(source, s.BridgeEvent) and (line := lines.get(source.bridge)) is not None:
                if line.home.sold or line.person.is_deceased:
                    continue
                source = source.model_copy(update={"person": self.pid(line.person)})
            if isinstance(source, s.MortgageMaturityEvent):
                bridge = lines.get(source.bridge)
                if bridge is not None and bridge.home.sold:
                    source = source.model_copy(update={"bridge": None})
            events.append(source)
        gone = self.deceased()
        events += [record["event"] for record in self.build_time if record["event"].person not in gone]
        for person in self.people():
            if (when := self.dated_death(person)) is not None:
                events.append(s.DieEvent(action="die", person=self.pid(person), at=s.At(year=when[0], month=when[1])))
        return _sorted(_without(events, ended) if ended else events)


_DEFAULT_FIXED_NAMES = {"cd": "CD", "treasury": "Treasury", "i_bond": "I bond", "bond_fund": "Bond fund"}


def _ym(month: "tuple[int, int]") -> str:
    return f"{month[0]:04d}-{month[1]:02d}"


def _year_or_month(month: "tuple[int, int]", *, first: bool) -> "int | str":
    """The month something starts (``first``) or ends as the spec writes it: a bare year for January / December."""
    if month[1] == (1 if first else 12):
        return month[0]
    return _ym(month)


def _without(events: list, spent: list) -> list:
    """``events`` without the ``spent`` ones. An event timed by one of those has its date instead (an event to come is timed by
    another only on the same date: :meth:`_Extractor.pending_sources`)."""
    left_out = {id(event) for event in spent}
    dates = {event.id: event.at for event in spent if event.id is not None}
    kept = []
    for event in events:
        if id(event) in left_out:
            continue
        at = event.at
        while at.relative is not None and at.relative.after in dates:
            at = dates[at.relative.after]
        kept.append(event if at is event.at else event.model_copy(update={"at": at}))
    return kept


def _invest(account) -> dict:
    """The allocation / expense-ratio spec fields of an investment account (omitted at their defaults)."""
    out: dict[str, Any] = {}
    if account.allocation is not None:
        out["allocation_pct"] = {k: round(v * 100, 10) for k, v in account.allocation.items()}
    if account.expense_ratio_pct:
        out["expense_ratio_pct"] = account.expense_ratio_pct
    return out


def spec_from_model(model) -> s.HouseholdSpec:
    """Read a :class:`~life_model.spec.schema.HouseholdSpec` off ``model`` (see the module docstring)."""
    return _Extractor(model).run()
