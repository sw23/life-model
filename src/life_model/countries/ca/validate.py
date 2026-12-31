# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian validator checks (the CA fragment's ``SpecFragment.checks``).

:func:`check_spec` works out which features (:mod:`life_model.countries.ca.features`) a household spec uses and
reports each one that is not filled in:

* ``country_data_incomplete`` (an error) for a :data:`~life_model.countries.ca.features.MISSING` feature, naming
  the feature and what in the spec needs it;
* ``country_data_partial`` (a warning) for a :data:`~life_model.countries.ca.features.PARTIAL` one, with its note;
* ``child_cost_not_given`` (an error) for a child of a Canadian resident without a cost entered: Canada publishes none;
* ``earlier_returns_not_given`` (a warning) for a family with a child without the returns that set the benefits of the
  first months, and ``earlier_return_year`` (an error) for one of a year that sets none;
* ``missing_region`` and ``unknown_region`` (errors) for a Canadian residence without a province, or in a province
  without a tax pack;
* ``country_year_not_published`` (an error) for a run that starts before the first year of the ``tax_years`` table;
* ``unknown_reference`` (an error) for a Canadian event whose account is not one of the event's person of the right kind
  (:data:`EVENT_ACCOUNTS`);
* ``opening_room_not_given`` (a warning) for an RRSP, a TFSA or an FHSA opened before the run contributed to without its opening room, and
  ``spousal_contributor_not_modeled`` (a warning) for contributions to a spousal RRSP, which are the annuitant's;
* ``child_benefit_recipient`` (an error) for a person named twice as the one paid the child benefits, or with their spouse;
* ``designated_year`` and ``last_lived_in_own_home_year`` (errors) for what the household says of homes sold before the run:
  given twice for a person, or of a year after the run starts;
* ``down_payment_below_minimum`` and
  ``municipal_tax_not_in_closing_cash`` (warnings) for a home purchase;
* ``claim_age_out_of_range`` (an error) for a public pension entry whose claim age the program does not allow, and
  ``pension_in_payment_mismatch`` (an error) for a CPP entry that says a pension is paid before it was claimed, or was claimed before the run without what it pays;
* ``cpp_statement_above_maximum``, ``cpp_record_not_given`` and ``cpp_child_credit_not_modeled`` (warnings) for a CPP
  pension that is too high, or that lacks something the pension is figured on;
* ``cpp_record_year_out_of_range`` (an error) for earnings of a year before the plan or after the run's first, and
  ``cpp_record_counted_twice`` (a warning) for those of a first year the run simulates whole;
* ``oas_residence_not_given`` and ``oas_residence_too_short`` (warnings) for an OAS claim without the years lived in Canada
  before the run, or with too few for a pension;
* ``public_pension_not_claimed`` (a warning) for someone who passes the last age it pays to wait for without claiming;
* ``us_tax_without_credit`` (a warning) for a U.S. person who lives in Canada: the U.S. tax has no credit for Canada's.

The checks of the first-home plans are in :mod:`~life_model.countries.ca.validate_first_home`, and those of the owners' ages and
of RRSPs that have become RRIFs in :mod:`~life_model.countries.ca.validate_accounts`.

What needs which feature is :func:`needed_features`; each feature's ``needed_by`` text in ``features.py`` says the
same in words, and the two should change together. A spec with no Canadian residence, item or block gets no
finding and costs one pass over its people.
"""

import math
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from .accounts import KIND_FEATURES
from .benefits import earlier_years
from .calendar import benefit_year_months
from .children import missing_costs
from .features import DONE, GUIDE, MISSING, PARTIAL, feature
from .property import is_toronto, minimum_down_payment
from .provinces import PROVINCES

__all__ = ["EVENT_ACCOUNTS", "WARNING_CODES", "check_spec", "first_law", "needed_features"]

CA = "CA"
US = "US"
MONTHS = 12

#: The codes of the Canadian warnings, of this module and of the other ``validate_*`` ones (``SpecFragment.warning_codes``).
WARNING_CODES = (
    "country_data_partial",
    "cpp_child_credit_not_modeled",
    "cpp_record_counted_twice",
    "cpp_record_not_given",
    "cpp_statement_above_maximum",
    "down_payment_below_minimum",
    "earlier_returns_not_given",
    "fhsa_contributed_above_limits",
    "first_home_money_after_closing",
    "first_time_buyer_contradicted",
    "first_time_buyer_not_given",
    "hbp_limit_exceeded",
    "municipal_tax_not_in_closing_cash",
    "oas_residence_not_given",
    "oas_residence_too_short",
    "opening_room_not_given",
    "public_pension_not_claimed",
    "spousal_contributor_not_modeled",
    "us_tax_without_credit",
)

#: Spec account models of U.S. kinds (a Canadian resident holding one needs ``cross_border``).
_US_ACCOUNT_MODELS = (
    "Job401k",
    "TraditionalIRA",
    "RothIRA",
    "HealthSavingsAccount",
    "Plan529",
    "InheritedPretaxAccount",
    "InheritedRothAccount",
)
#: Why a child needs the cost levels: the part of the feature that is filled in.
_CHILD_COSTS = "a child's cost bands"
_RRSP_KINDS = ("rrsp", "spousal_rrsp")
#: The accounts each Canadian event names: its fields, and the kinds each may be.
EVENT_ACCOUNTS = {
    "convert_rrsp_to_rrif": {"account": _RRSP_KINDS},
    "hbp_withdrawal": {"account": _RRSP_KINDS},
    "fhsa_withdrawal": {"account": ("fhsa",)},
    "fhsa_transfer": {"account": ("fhsa", "rrsp"), "to": ("fhsa", "rrsp", "rrif")},
}
#: The feature a claim on each Canadian public pension needs, by program.
_PENSION_FEATURES = {"ca_cpp": "cpp", "ca_oas": "oas"}
#: The feature each Canadian tax election belongs to.
_ELECTION_FEATURES = {
    "pension_split": "federal_tax",
    "rrif_spouse_age": "rrif",
    "hbp_repayment": "hbp",
    "fhsa_deduction": "fhsa",
}
#: The feature each Canadian event belongs to.
_EVENT_FEATURES = {
    "convert_rrsp_to_rrif": "rrif",
    "hbp_withdrawal": "hbp",
    "fhsa_withdrawal": "fhsa",
    "fhsa_transfer": "fhsa",
}


def _claimed_program(event: Any) -> str | None:
    """The program a ``claim_public_pension`` event claims (None for another event)."""
    return getattr(event, "program", None) if getattr(event, "action", None) == "claim_public_pension" else None


@lru_cache(maxsize=1)
def _packaged_config():
    from .config import CAConfigModel

    return CAConfigModel.load_defaults()


def _country_config(config: Any):
    """The Canadian config the spec runs with: a scenario's patched one, else the packaged defaults."""
    patched = getattr(config, "country_models", {}).get(CA) if config is not None else None
    return patched if patched is not None else _packaged_config()


def _run_months(spec) -> tuple[int, int]:
    meta = spec.meta
    start_month = int(meta.start.split("-")[1]) if meta.start is not None else 1
    end = meta.end_year if meta.end_year is not None else meta.start_year + 50
    return meta.start_year * 12 + start_month - 1, end * 12 + 11


def _residences(spec, person) -> list[tuple[str, tuple[str, str | None]]]:
    """``(path, (country, province))`` of each residence ``person`` has during the run."""
    from ...spec.residence import residences

    _, last = _run_months(spec)
    index = next(i for i, p in enumerate(spec.people) if p is person)
    return [
        (place.path(index), (place.country, place.regions.get("province") if place.country == CA else None))
        for place in residences(person, spec.meta)
        if place.month <= last
    ]


def _moves(spec) -> list[tuple[str, Any, tuple[str, str | None]]]:
    """``(path, event, (country, province))`` of each ``move`` event that says where to."""
    from ...spec import schema as s
    from ...spec.fragments import region_values
    from ...spec.residence import household_default, residence_country

    found = []
    for i, event in enumerate(spec.events):
        regions = region_values(event) if isinstance(event, s.MoveEvent) else None
        if regions is None or (event.country is None and not regions):
            continue
        country = residence_country(event.country, regions, household_default(spec.meta))
        found.append((f"events[{i}]", event, (country, regions.get("province") if country == CA else None)))
    return found


def _citizenships(person) -> list[tuple[int, str]]:
    """``(index, country)`` of each of ``person``'s ``citizenship`` entries (a code, or a ``Citizenship``)."""
    return [(k, entry if isinstance(entry, str) else entry.country) for k, entry in enumerate(person.citizenship or ())]


def _involves_canada(spec) -> bool:
    from ...spec.firing import event_items as _event_items
    from ...spec.residence import residences

    if spec.canada is not None:
        return True
    for person in spec.people:
        if any(place.country == CA for place in residences(person, spec.meta)):
            return True
        if any(entry.program in _PENSION_FEATURES for entry in person.public_pensions):
            return True
        if any(country == CA for _, country in _citizenships(person)):
            return True
        for collection in ("jobs", "accounts", "debts", "housing", "insurance"):
            if any(getattr(item, "country", None) == CA for item in getattr(person, collection)):
                return True
        if any(getattr(item, "canada", None) is not None for item in (*person.jobs, *person.accounts)):
            return True
    if any(made.election in _ELECTION_FEATURES for made in spec.tax_elections):
        return True
    for event in spec.events:
        if any(getattr(item, "country", None) == CA for item in (event, *(item for _, item in _event_items(event)))):
            return True
        if any(
            getattr(item, "canada", None) is not None for item in (event, *(item for _, item in _event_items(event)))
        ):
            return True
        if _claimed_program(event) in _PENSION_FEATURES:
            return True
    return False


def needed_features(spec, config: Any = None) -> dict[str, list[tuple[str, str]]]:
    """Each feature ``spec`` needs, with ``(path, why)`` for every use, in the order found (``config``: the
    ``FinancialConfig`` it runs with, for the Canadian year table; the packaged one when None)."""
    from ...spec import schema as s
    from ...spec.firing import event_items as _event_items

    needs: dict[str, list[tuple[str, str]]] = {}

    def need(code: str, path: str, why: str) -> None:
        needs.setdefault(code, []).append((path, why))

    _, last = _run_months(spec)
    residents = set()
    moves = _moves(spec)
    movers = {event.person for _, event, (country, _) in moves if country != CA}
    spouses = {}
    for marriage in spec.relationships.marriages:
        a, b = marriage.spouses
        spouses[a], spouses[b] = b, a
    for event in spec.events:
        if isinstance(event, s.MarryEvent):
            spouses[event.person], spouses[event.spouse] = event.spouse, event.person

    for i, person in enumerate(spec.people):
        path = f"people[{i}]"
        places = _residences(spec, person)
        countries = {country for _, (country, _) in places}
        in_canada = CA in countries
        leaves = person.id in movers or spouses.get(person.id) in movers
        if in_canada:
            residents.add(person.id)
        if in_canada and (countries != {CA} or leaves):
            need("cross_border", path, "a Canadian residence for part of the run")
        if not in_canada:
            for collection in ("jobs", "accounts", "debts", "housing", "insurance"):
                for k, item in enumerate(getattr(person, collection)):
                    if getattr(item, "country", None) == CA:
                        need("cross_border", f"{path}.{collection}[{k}]", "a Canadian item of a non-resident")
            for k, entry in enumerate(person.public_pensions):
                if entry.program in _PENSION_FEATURES:
                    where = f"{path}.public_pensions[{k}]"
                    need("cross_border", where, f"a non-resident's {entry.program} entry")
                    need(_PENSION_FEATURES[entry.program], where, f"a {entry.program} entry")
            for k, country in _citizenships(person):
                if country == CA:
                    # Canada connects to its citizens wherever they live, so its non-resident rules are asked.
                    need("cross_border", f"{path}.citizenship[{k}]", "Canadian citizenship of a non-resident")
            for collection in ("jobs", "accounts"):
                for k, item in enumerate(getattr(person, collection)):
                    if getattr(item, "canada", None) is not None:
                        need("cross_border", f"{path}.{collection}[{k}].canada", "Canadian fields of a non-resident")
            continue

        need("federal_tax", path, "a Canadian resident")
        for place_path, (country, province) in places:
            if country == CA and province is not None and PROVINCES.get(province) is not None:
                tax_feature = PROVINCES[province].tax_feature
                if tax_feature is not None:
                    need(tax_feature, place_path, f"a resident of {PROVINCES[province].name}")
        if person.jobs:
            need("payroll", f"{path}.jobs", "work in Canada")
        for k, job in enumerate(person.jobs):
            block = getattr(job, "canada", None)
            if block is not None and block.pension_adjustment is not None:
                need("rrsp", f"{path}.jobs[{k}].canada.pension_adjustment", "a pension adjustment")
        for k, entry in enumerate(person.public_pensions):
            code = _PENSION_FEATURES.get(entry.program, "cross_border")
            need(code, f"{path}.public_pensions[{k}]", f"a {entry.program} entry")
        for k, account in enumerate(person.accounts):
            for code, why in _account_features(account):
                need(code, f"{path}.accounts[{k}]", why)
            if getattr(getattr(account, "canada", None), "hbp_first_withdrawal", None) is not None:
                need("hbp", f"{path}.accounts[{k}].canada", "a Home Buyers' Plan balance")
        for k, item in enumerate(person.housing):
            if isinstance(item, s.Home):
                need("housing", f"{path}.housing[{k}]", "a home")
        for collection in ("jobs", "debts", "housing", "insurance"):
            for k, item in enumerate(getattr(person, collection)):
                if getattr(item, "country", None) not in (None, CA):
                    need("cross_border", f"{path}.{collection}[{k}]", f"an item in {item.country}")
        healthcare = person.healthcare
        if healthcare is not None and (
            healthcare.medical_costs
            or healthcare.medical_costs_annual is not None
            or healthcare.medicare
            or healthcare.long_term_care
        ):
            need("health", f"{path}.healthcare", "health costs")
            why = "long-term care costs" if healthcare.long_term_care else "healthcare costs charged at a death"
            need("cost_levels", f"{path}.healthcare", why)
        if person.mortality == "stochastic":
            need("life_table", f"{path}.mortality", "stochastic mortality")
            need("death", f"{path}.mortality", "a death in the run (stochastic mortality)")
        elif person.mortality == "fixed_age" and person.death_age is not None:
            birth = int(person.birth.split("-")[0]) if person.birth is not None else spec.meta.start_year - person.age
            if (birth + person.death_age) * 12 <= last:
                need("death", f"{path}.death_age", "a death in the run")
        if person.children:
            need("ccb", f"{path}.children", "a child")
            need("cost_levels", f"{path}.children", _CHILD_COSTS)

    for i, made in enumerate(spec.tax_elections):
        if made.election in _ELECTION_FEATURES:
            path = f"tax_elections[{i}]"
            need(_ELECTION_FEATURES[made.election], path, f"a {made.election} election")
            if made.person not in residents:
                need("cross_border", path, f"a non-resident's {made.election} election")

    # Who lists each home that a couple would own together.
    joint_homes = {
        home.id: person.id for person in spec.people for home in person.housing if getattr(home, "joint", False)
    }
    joint_homes |= {e.home.id: e.person for e in spec.events if isinstance(e, s.BuyHomeEvent) and e.home.joint}
    for path, event, (country, _) in moves:
        if country == CA and event.person not in residents:
            need("cross_border", path, "a move to Canada")
    for i, event in enumerate(spec.events):
        path = f"events[{i}]"
        program = _claimed_program(event)
        for name, item in _items_by_field(event, _event_items(event)):
            where = getattr(item, "country", None)
            if event.person not in residents and where == CA:
                need("cross_border", f"{path}.{name}", "a Canadian item of a non-resident")
            elif event.person in residents and where not in (None, CA) and name != "account":
                need("cross_border", f"{path}.{name}", f"an item in {where}")
        if event.person not in residents:
            for item, where in (
                (event, path),
                *((item, f"{path}.{name}") for name, item in _items_by_field(event, _event_items(event))),
            ):
                if getattr(item, "canada", None) is not None:
                    need("cross_border", f"{where}.canada", "Canadian fields of a non-resident")
            if program in _PENSION_FEATURES:
                need("cross_border", path, f"a non-resident's claim on {program}")
                need(_PENSION_FEATURES[program], path, f"a claim on {program}")
            continue
        action = event.action
        if action in _EVENT_FEATURES:
            article = "an" if action[0] == "h" else "a"
            need(_EVENT_FEATURES[action], path, f"{article} {action} event")
        elif action == "die":
            need("death", path, "a die event")
        elif action == "buy_home":
            need("housing", path, "a home purchase")
        elif action == "sell_home":
            owner = joint_homes.get(event.home)
            if owner in spouses and not {owner, spouses[owner]} <= residents:
                need("cross_border", path, "the sale of a home owned with a spouse who lives outside Canada")
        elif program in _PENSION_FEATURES:
            need(_PENSION_FEATURES[program], path, f"a claim on {program}")
        account = getattr(event, "account", None)
        if account is not None and not isinstance(account, str):
            for code, why in _account_features(account):
                need(code, f"{path}.account", why)
    for k, one in enumerate(spec.canada.earlier_returns if spec.canada is not None else ()):
        if one.person not in residents and any(person.id == one.person for person in spec.people):
            need("cross_border", f"canada.earlier_returns[{k}]", "a non-resident's Canadian return")
    for k, one in enumerate((spec.canada.designated_years or ()) if spec.canada is not None else ()):
        if one.person not in residents and any(person.id == one.person for person in spec.people):
            need("cross_border", f"canada.designated_years[{k}]", "a non-resident's principal residence")
    for k, one in enumerate((spec.canada.last_lived_in_own_home or ()) if spec.canada is not None else ()):
        if one.person not in residents and any(person.id == one.person for person in spec.people):
            need("cross_border", f"canada.last_lived_in_own_home[{k}]", "a non-resident's earlier home")
    if "fhsa" in needs and "death" in needs:
        for i, person in enumerate(spec.people):
            if person.id not in residents:
                # What an heir receives from an FHSA is the heir's income, and Canada taxes a non-resident's.
                need("cross_border", f"people[{i}]", "a non-resident who may inherit an FHSA")
    if residents:
        where = f"people[{next(i for i, p in enumerate(spec.people) if p.id in residents)}]"
        need("gst_credit", where, "a resident")
        need("trillium", where, "a resident")
        published = _country_config(config).published_years()
        if published and last // 12 > published[-1]:
            need("indexation", "meta.end_year", f"years after {published[-1]}, the last in tax_years")
    return needs


def _items_by_field(event: Any, items: list) -> Iterator[tuple[str, Any]]:
    """``items``, what ``event`` opens, buys or starts, each with the event's field it is given in."""
    for name in type(event).model_fields:
        for _, item in items:
            if getattr(event, name) is item:
                yield name, item


def _account_features(account: Any) -> Iterator[tuple[str, str]]:
    """The features an account a Canadian resident holds needs."""
    from ...spec import schema as s

    name = type(account).__name__
    if isinstance(account, s.RegisteredAccount):
        if account.country != CA:
            yield "cross_border", f"a {account.kind} account of {account.country}"
            return
        code = KIND_FEATURES.get(account.kind)
        if code is not None:
            yield code, f"the {account.kind} account"
        if account.kind in ("rrsp", "spousal_rrsp"):
            yield "rrif", f"the {account.kind} account (an RRSP converts to a RRIF)"
    elif isinstance(account, s.BrokerageAccount):
        yield "non_registered_acb", "a brokerage account"
    elif name == "Pension" and getattr(account, "country", None) in (None, CA):
        yield "payroll", "a pension paid in Canada (the payer's withholding)"
    elif name in _US_ACCOUNT_MODELS:
        yield "cross_border", f"a U.S. {account.kind} account"
    if name == "Annuity":
        yield "life_table", "an annuity, priced on the life table"
    elif name == "Pension" and (
        (account.lump_sum_option and account.lump_sum_amount is None) or account.survivor_reduction_pct == "actuarial"
    ):
        yield "life_table", "a pension's lump sum or actuarial survivor reduction, priced on the life table"
    if getattr(account, "country", None) not in (None, CA) and not isinstance(account, s.RegisteredAccount):
        yield "cross_border", f"an account in {account.country}"


def check_spec(spec, config) -> list:
    """The Canadian findings for ``spec`` (see the module docstring); none for a spec without a Canadian link, or whose run
    has no months."""
    references = list(_event_account_findings(spec))
    first, last = _run_months(spec)
    if last < first or not _involves_canada(spec):
        return references
    from ...spec.validate import ERROR, WARNING, Finding

    findings = [*_region_findings(spec), *_first_year_findings(spec, config), *_room_findings(spec)]
    findings += [*_purchase_findings(spec, config), *_child_findings(spec, config), *_earlier_return_findings(spec)]
    findings += _child_benefit_recipient_findings(spec)
    findings += _home_history_findings(spec)
    findings += _cpp_findings(spec, config)
    findings += _oas_findings(spec, config)
    findings += _us_person_findings(spec)
    for code, uses in needed_features(spec, config).items():
        found = feature(code)
        if found.status == DONE:
            continue
        if code == "cost_levels" and found.status == PARTIAL:
            uses = [use for use in uses if use[1] != _CHILD_COSTS]
            if not uses:
                continue
        path = uses[0][0]
        reasons = "; ".join(dict.fromkeys(f"{why} ({where})" for where, why in uses))
        if found.status == PARTIAL:
            findings.append(
                Finding(
                    WARNING,
                    path,
                    f"Canada's {code!r} feature ({found.title}) is only partly filled in: {found.note} Used by: "
                    f"{reasons}.",
                    f"Check that the household does not reach what is left; see {GUIDE}.",
                    "country_data_partial",
                )
            )
        elif found.status == MISSING:
            findings.append(
                Finding(
                    ERROR,
                    path,
                    f"Canada's {code!r} feature ({found.title}) is not filled in yet, and this household needs it: "
                    f"{reasons}.",
                    f"Remove what needs it, or fill the feature in: see {GUIDE} (docs/countries.md lists each "
                    "feature's status).",
                    "country_data_incomplete",
                )
            )
    return findings + references


def _us_person_findings(spec) -> Iterator:
    """The Canadian returns do not say how much of their tax is on which income
    (:attr:`~life_model.tax_system.TaxResult.taxed_by_source`), so the U.S. credits a citizen in Canada with nothing."""
    from ...spec.validate import WARNING, Finding

    for i, person in enumerate(spec.people):
        if not any(country == CA for _, (country, _) in _residences(spec, person)):
            continue
        for k, country in _citizenships(person):
            if country == US:
                yield Finding(
                    WARNING,
                    f"people[{i}].citizenship[{k}]",
                    f"{person.name} is a U.S. person who lives in Canada, and the U.S. tax is figured without the foreign tax "
                    "credit for the Canadian tax: the same income is taxed by both countries.",
                    "expect the U.S. tax to be far too high (Canada's is usually the larger, which would leave little or none), or "
                    "leave the U.S. citizenship out to see the Canadian side alone.",
                    "us_tax_without_credit",
                )
                break


def first_law(config: Any) -> Any:
    """The first published year's values (None without a table)."""
    table = _country_config(config).tax_years
    return table[min(table)] if table else None


def _first_year_findings(spec, config) -> Iterator:
    """A Canadian resident's run must start in a year the table has (later years are projected, earlier ones are not)."""
    from ...spec.validate import ERROR, Finding

    published = _country_config(config).published_years()
    if not published or spec.meta.start_year >= published[0]:
        return
    if any(country == CA for person in spec.people for _, (country, _) in _residences(spec, person)):
        yield Finding(
            ERROR,
            "meta.start_year",
            f"Canada's tax rules start in {published[0]}, so a run cannot start in {spec.meta.start_year}.",
            f"start the run in {published[0]} or later.",
            "country_year_not_published",
        )


def _room_findings(spec) -> Iterator:
    """Warnings on what a run cannot know of a registered plan's contributions: the room earned before it, and who pays
    into a spousal RRSP."""
    from ...spec import schema as s
    from ...spec.validate import WARNING, Finding

    groups = {"rrsp": "rrsp", "spousal_rrsp": "rrsp", "tfsa": "tfsa", "fhsa": "fhsa"}
    for i, person in enumerate(spec.people):
        mine = {}
        for account in person.accounts:
            if isinstance(account, s.RegisteredAccount) and account.country == CA and account.kind in groups:
                mine[account.id] = account
        given = {groups[account.kind] for account in mine.values() if account.opening_room is not None}
        for k, plan in enumerate(person.contribution_plans or ()):
            account = mine.get(plan.account)
            if account is None:
                continue
            path = f"people[{i}].contribution_plans[{k}]"
            if account.kind == "spousal_rrsp":
                yield Finding(
                    WARNING,
                    path,
                    f"{person.name}'s contributions to their own spousal RRSP use {person.name}'s own room, not the "
                    "spouse's: a spec cannot say yet that the spouse contributes.",
                    "contribute to an rrsp instead, or call account.contribute(contributor=) from Python.",
                    "spousal_contributor_not_modeled",
                )
            group = groups[account.kind]
            if group == "fhsa" and (account.canada is None or account.canada.opened is None):
                continue  # opened in the run: the room starts then
            if group not in given:
                given.add(group)
                known = "nothing" if group == "rrsp" else "only that year's limit"
                yield Finding(
                    WARNING,
                    path,
                    f"{person.name}'s {group.upper()} has no opening_room, so {known} can be contributed in the first "
                    "simulated year: the run does not know the room earned before it.",
                    "give opening_room on the account: the room for the first year, from the CRA's My Account.",
                    "opening_room_not_given",
                )


def _child_findings(spec, config) -> Iterator:
    """A child in Canada needs the costs of the ages they reach in the run: the pack publishes none."""
    from ...spec.validate import ERROR, Finding

    bands = _country_config(config).cost_bands
    if bands is None:
        return
    first, last = _run_months(spec)
    for i, person in enumerate(spec.people):
        if not any(country == CA for _, (country, _) in _residences(spec, person)):
            continue
        for k, child in enumerate(person.children):
            lacks = missing_costs(
                child,
                bands,
                child.cost_override_annual,
                child.college_cost_annual,
                (first // 12, first % 12 + 1),
                (last // 12, last % 12 + 1),
            )
            college = f"{bands.college_start_age} to {bands.college_start_age + bands.college_years - 1}"
            for lack, name, ages in zip(
                lacks,
                ("cost_override_annual", "college_cost_annual"),
                (f"0 to {bands.adult_age - 1}", college),
                strict=False,
            ):
                if lack:
                    yield Finding(
                        ERROR,
                        f"people[{i}].children[{k}].{name}",
                        f"the Canadian pack has no cost for a child, and {child.name} is {ages} in the run.",
                        f"give {name}: what the child costs a year at the start year's prices, 0 when {person.name}'s "
                        "spending already includes it"
                        + (
                            " or there is no college."
                            if name == "college_cost_annual"
                            else ". Give child care that is deducted as care_expenses_annual, apart from it."
                        ),
                        "child_cost_not_given",
                    )


def _earlier_return_findings(spec) -> Iterator:
    """The returns from before the run: of a year that sets a benefit, once each, and given for both of a couple with a
    child (or for both when one has them)."""
    from ...spec.validate import ERROR, WARNING, Finding

    first, _ = _run_months(spec)
    start = (first // 12, first % 12 + 1)
    years = earlier_years(*start)
    end = benefit_year_months(years[-1])[-1]
    index = {person.id: i for i, person in enumerate(spec.people) if _residences(spec, person)[0][1][0] == CA}
    given: dict[str, set[int]] = {pid: set() for pid in index}
    known = {person.id for person in spec.people}
    for k, one in enumerate(spec.canada.earlier_returns if spec.canada is not None else ()):
        path = f"canada.earlier_returns[{k}]"
        if one.person not in known:
            yield Finding(
                ERROR,
                f"{path}.person",
                f"{one.person!r} is not a person of the household.",
                "name a person by their id.",
                "unknown_reference",
            )
        seen = given.setdefault(one.person, set())
        if one.year not in years or one.year in seen:
            wanted = " and ".join(str(year) for year in years)
            yield Finding(
                ERROR,
                f"{path}.year",
                f"{one.person}'s {one.year} return is given twice."
                if one.year in seen
                else f"the {one.year} return sets no benefit that the run needs from before it.",
                f"give one entry for each of {wanted}.",
                "earlier_return_year",
            )
        seen.add(one.year)
    couples = [tuple(m.spouses) for m in spec.relationships.marriages if m.year is None or m.year <= start[0]]
    married = {pid for couple in couples for pid in couple}
    families = couples + [(pid,) for pid in index if pid not in married]
    for family in families:
        members = [spec.people[index[pid]] for pid in family if pid in index]
        young = any(
            child.birth_year * 12 + (child.birth_month or 1) <= end[0] * 12 + end[1]
            and start[0] * 12 + start[1] <= (child.birth_year + _packaged_child_end()) * 12 + (child.birth_month or 1)
            for person in members
            for child in person.children
        )
        lacking = {person.name: [year for year in years if year not in given[person.id]] for person in members}
        lacking = {name: missed for name, missed in lacking.items() if missed}
        if not lacking or not (young or any(given[person.id] for person in members)):
            continue
        what = "; ".join(f"{name}'s for {' and '.join(map(str, missed))}" for name, missed in lacking.items())
        yield Finding(
            WARNING,
            "canada.earlier_returns",
            "the Canada Child Benefit, the GST/HST credit and the Ontario benefits of the run's first months are set by "
            f"returns from before it, and some are not given ({what}): what they set is not paid.",
            "give canada.earlier_returns: the person, the year and the net income of each (line 23600 of the notice of "
            "assessment).",
            "earlier_returns_not_given",
        )


def _child_benefit_recipient_findings(spec) -> Iterator:
    """Who is named as the one paid the child benefits: people of the spec, and one of a couple."""
    from ...spec.validate import ERROR, Finding

    known = {person.id for person in spec.people}
    seen: set[str] = set()
    for k, one in enumerate((spec.canada.child_benefit_recipients or ()) if spec.canada is not None else ()):
        path = f"canada.child_benefit_recipients[{k}].person"
        if one.person not in known:
            message, fix = f"{one.person!r} is not a person of the household.", "name a person by their id."
            yield Finding(ERROR, path, message, fix, "unknown_reference")
        couple = {
            pid
            for marriage in spec.relationships.marriages
            if one.person in marriage.spouses
            for pid in marriage.spouses
        }
        if seen & (couple | {one.person}):
            message = (
                f"{one.person} is named twice, or with their spouse: only one of a couple is paid the child benefits."
            )
            fix = "keep the one who is primarily responsible for the children."
            yield Finding(ERROR, path, message, fix, "child_benefit_recipient")
        seen.add(one.person)


def _home_history_findings(spec) -> Iterator:
    """What the household says of homes sold before the run: about a person of the spec, once each, and in a year that fits."""
    from ...spec.validate import ERROR, Finding

    if spec.canada is None:
        return
    first, _ = _run_months(spec)
    known = {person.id for person in spec.people}
    seen: set[str] = set()
    for k, one in enumerate(spec.canada.designated_years or ()):
        path = f"canada.designated_years[{k}]"
        if one.person not in known:
            message, fix = f"{one.person!r} is not a person of the household.", "name a person by their id."
            yield Finding(ERROR, f"{path}.person", message, fix, "unknown_reference")
        if one.person in seen or any(year > first // 12 for year in one.years):
            message = f"{one.person}'s years are given twice, or one is after the run's first year."
            fix = "give one entry for each person, with years up to the start."
            yield Finding(ERROR, f"{path}.years", message, fix, "designated_year")
        seen.add(one.person)
    lived: set[str] = set()
    for k, one in enumerate(spec.canada.last_lived_in_own_home or ()):
        path = f"canada.last_lived_in_own_home[{k}]"
        if one.person not in known:
            message, fix = f"{one.person!r} is not a person of the household.", "name a person by their id."
            yield Finding(ERROR, f"{path}.person", message, fix, "unknown_reference")
        if one.person in lived or one.year > first // 12:
            message = f"{one.person}'s last year in a home sold before the run is given twice, or is after the run's first year."
            fix = (
                "give one entry for each person, with the last year they lived in a home sold before the run; one sold in the "
                "run is known from its event."
            )
            yield Finding(ERROR, f"{path}.year", message, fix, "last_lived_in_own_home_year")
        lived.add(one.person)


def _packaged_child_end() -> int:
    """The age the Canada Child Benefit ends at."""
    table = _packaged_config().tax_years
    return table[min(table)].benefits.ccb_end_age


def _purchase_findings(spec, config) -> Iterator:
    """What a home purchase in Canada gets wrong: a down payment too small for a lender, and Toronto's tax with a down payment
    sized from bank cash."""
    from ...spec import schema as s
    from ...spec.loans import down_payment
    from ...spec.validate import WARNING, Finding, _SpecChecker

    first = first_law(config)
    law = None if first is None else first.housing
    residents = {person.id for person in spec.people if _residences(spec, person)[0][1][0] == CA}
    for i, event in enumerate(spec.events):
        if not isinstance(event, s.BuyHomeEvent) or event.person not in residents:
            continue
        path = f"events[{i}]"
        if event.cash_funding is not None:
            if is_toronto(getattr(event.canada, "municipality", None)):
                yield Finding(
                    WARNING,
                    f"{path}.cash_funding",
                    "the down payment is sized from bank cash before Toronto's land transfer tax, which is then taken "
                    "on as debt if the bank does not hold it.",
                    "raise cash_funding.cash_floor by the tax.",
                    "municipal_tax_not_in_closing_cash",
                )
            continue
        price = float(event.home.purchase_price)
        least = 0.0 if law is None else minimum_down_payment(price, law)
        down = down_payment(event, _SpecChecker(spec, config).event_date(event))
        if down is not None and down < least - 1:
            yield Finding(
                WARNING,
                f"{path}.down_payment",
                f"a lender in Canada needs a down payment of at least {least:,.0f} on a home of {price:,.0f}.",
                "raise the down payment.",
                "down_payment_below_minimum",
            )


def _claims(spec) -> "dict[tuple[str, str], Any]":
    """The claim event of each person on each Canadian program, by ``(person id, program)``."""
    return {(e.person, _claimed_program(e)): e for e in spec.events if _claimed_program(e) in _PENSION_FEATURES}


def _residents(spec) -> Iterator:
    """``(index, person)`` of the people who live in Canada at the start of the run."""
    for i, person in enumerate(spec.people):
        if _residences(spec, person)[0][1][0] == CA:
            yield i, person


def _birth_month(spec, person) -> int:
    """The person's birth month, counted from year 0 (January without a ``birth``)."""
    if person.birth is None:
        return (spec.meta.start_year - person.age) * MONTHS
    year, month = person.birth.split("-")
    return int(year) * MONTHS + int(month) - 1


def _cpp_findings(spec, config) -> Iterator:
    """What a CPP entry or claim gets wrong or leaves out (see the module docstring)."""
    from ...spec.validate import ERROR, WARNING, Finding

    canada = _country_config(config)
    published = canada.published_years()
    law = canada.tax_years[published[0]].pensions if published else None
    if law is None or law.cpp_latest_age is None:
        return
    first, last = _run_months(spec)
    # The start year's values, or the last ones published before it.
    current = max((year for year in published if year <= spec.meta.start_year), default=published[0])
    most = canada.tax_years[current].pensions.cpp_maximum_monthly_at_65
    claims = _claims(spec)
    for i, person in _residents(spec):
        entry = person.public_pension("ca_cpp")
        born, claimed = _birth_month(spec, person), claims.get((person.id, "ca_cpp"))
        path = f"people[{i}].public_pensions"
        if entry is None:
            if claimed is not None:
                yield Finding(
                    WARNING,
                    f"events[{spec.events.index(claimed)}]",
                    f"{person.name} has no ca_cpp entry, so the CPP pension counts the work of the run alone.",
                    "add a ca_cpp entry to public_pensions with the statement's pension at 65 or the earnings history.",
                    "cpp_record_not_given",
                )
            continue
        path = f"{path}[{person.public_pensions.index(entry)}]"
        ages = (law.cpp_earliest_age, law.cpp_latest_age)
        yield from _claim_age_findings(entry, path, "the Canada Pension Plan", ages)
        paid = entry.claim_age is not None and claimed is None and born + entry.claim_age * MONTHS < first
        if entry.pension_paid_monthly is not None and not paid:
            yield Finding(
                ERROR,
                f"{path}.pension_paid_monthly",
                f"{person.name}'s CPP pension is said to be paid when the run starts, but it is claimed later.",
                "give the age it was claimed at, or statement_at_65_monthly for a pension to come.",
                "pension_in_payment_mismatch",
            )
        # A record gives a pension whose first payment, the month after the claim age is reached, is in the run.
        if (
            entry.earnings_history is not None
            and paid
            and born + math.ceil(round(entry.claim_age * MONTHS, 9)) + 1 < first
        ):
            yield Finding(
                ERROR,
                f"{path}.claim_age",
                f"{person.name} claimed CPP before the run: the record of earnings alone does not say what it pays now.",
                "give pension_paid_monthly, what is paid when the run starts, instead of earnings_history.",
                "pension_in_payment_mismatch",
            )
        yield from _record_findings(spec, canada, person, entry, path)
        if (entry.statement_at_65_monthly or 0) > most:
            yield Finding(
                WARNING,
                f"{path}.statement_at_65_monthly",
                f"{entry.statement_at_65_monthly:,.2f} a month is more than the most CPP pays a new pensioner at 65 in "
                f"{current}, {most:,.2f}.",
                "give the retirement pension at 65 alone, a month, in the first year's money.",
                "cpp_statement_above_maximum",
            )
        additional = min(canada.cpp_history.first_additional_counted_pct, default=0) if canada.cpp_history else 0
        late = [
            b for b in entry.children_raised or () if int(b.split("-")[0]) + law.cpp_child_rearing_age >= additional
        ]
        if late:
            yield Finding(
                WARNING,
                f"{path}.children_raised",
                f"the earnings the plan credits from {additional} on for years raising a child ({', '.join(late)}) are "
                "not modeled, so the additional part of the pension may be a little low; the drop-out is.",
                "accept the warning.",
                "cpp_child_credit_not_modeled",
            )
        unclaimed = entry.claim_age is None and claimed is None
        sourced = entry.statement_at_65_monthly is not None or entry.earnings_history is not None
        if unclaimed and sourced and born + ages[1] * MONTHS <= last:
            yield _not_claimed(person, path, "the Canada Pension Plan", ages[1], "ca_cpp")


def _record_findings(spec, canada, person, entry, path: str) -> Iterator:
    """The years of ``earnings_history`` the plan or the run has no place for."""
    from ...spec.validate import ERROR, WARNING, Finding

    if not entry.earnings_history or canada.cpp_history is None:
        return
    start, plan = spec.meta.start_year, min(canada.cpp_history.ympe)
    outside = [str(year) for year in sorted(entry.earnings_history) if not plan <= year <= start]
    if outside:
        yield Finding(
            ERROR,
            f"{path}.earnings_history",
            f"{person.name}'s earnings of {', '.join(outside)} are not from {plan} (the plan's first year) to {start} (the "
            "run's).",
            "leave those years out: the run adds its own work.",
            "cpp_record_year_out_of_range",
        )
    if entry.earnings_history.get(start) and _run_months(spec)[0] == start * MONTHS:
        yield Finding(
            WARNING,
            f"{path}.earnings_history",
            f"{person.name}'s earnings of {start} are added to the work the run simulates from January of that year.",
            f"leave {start} out, unless it is work the run does not simulate.",
            "cpp_record_counted_twice",
        )


def _claim_age_findings(entry, path: str, name: str, ages: tuple[int, int]) -> Iterator:
    from ...spec.validate import ERROR, Finding

    if entry.claim_age is not None and not ages[0] <= entry.claim_age <= ages[1]:
        yield Finding(
            ERROR,
            f"{path}.claim_age",
            f"{name} is claimed from age {ages[0]} to {ages[1]}, not {entry.claim_age:g}.",
            f"give a claim_age from {ages[0]} to {ages[1]}.",
            "claim_age_out_of_range",
        )


def _oas_findings(spec, config) -> Iterator:
    """What an OAS entry or claim gets wrong or leaves out (see the module docstring)."""
    from ...spec.validate import WARNING, Finding

    table = _country_config(config).tax_years
    law = table[min(table)].pensions if table else None
    if law is None or law.oas_latest_age is None:
        return
    first, last = _run_months(spec)
    claims = _claims(spec)
    for i, person in _residents(spec):
        entry = person.public_pension("ca_oas")
        born, claimed = _birth_month(spec, person), claims.get((person.id, "ca_oas"))
        path = f"people[{i}]"
        if entry is not None:
            path = f"{path}.public_pensions[{person.public_pensions.index(entry)}]"
            yield from _claim_age_findings(entry, path, "Old Age Security", (law.oas_earliest_age, law.oas_latest_age))
        lived = [prior.years for prior in person.prior_residence or () if prior.country == CA]
        stated = None if entry is None else entry.residence_years_at_claim
        if claimed is None and (entry is None or entry.claim_age is None):
            waited = born + law.oas_latest_age * MONTHS
            too_few = lived and lived[0] + max(0, last - first) / MONTHS < law.oas_minimum_years
            if waited <= last and not too_few and not _dies_before(spec, person, waited):
                yield _not_claimed(person, path, "Old Age Security", law.oas_latest_age, "ca_oas")
            continue
        if claimed is not None:
            path = f"events[{spec.events.index(claimed)}]"
        if stated is None and not lived:
            yield Finding(
                WARNING,
                path,
                f"{person.name} has no prior_residence in Canada, so the OAS pension counts the years of the run alone.",
                "give prior_residence: the years lived in Canada after age 18 and before the run.",
                "oas_residence_not_given",
            )
        elif (stated if stated is not None else lived[0] + max(0, last - first) / MONTHS) < law.oas_minimum_years:
            yield Finding(
                WARNING,
                path,
                f"{person.name} does not reach the {law.oas_minimum_years} years in Canada an OAS pension needs, so none is "
                "paid.",
                "check the years lived in Canada after age 18, or remove the claim.",
                "oas_residence_too_short",
            )


def _dies_before(spec, person, month: int) -> bool:
    """Whether the spec sets a death of ``person`` before ``month``."""
    born = _birth_month(spec, person)
    if person.mortality == "fixed_age" and person.death_age is not None and born + person.death_age * MONTHS < month:
        return True
    for event in spec.events:
        if event.action == "die" and event.person == person.id:
            year = event.at.year if event.at.year is not None else None
            if year is None and event.at.age is not None:
                year = born // MONTHS + int(event.at.age)
            if year is not None and year * MONTHS < month:
                return True
    return False


def _not_claimed(person, path: str, name: str, age: int, program: str):
    from ...spec.validate import WARNING, Finding

    return Finding(
        WARNING,
        path,
        f"{person.name} reaches {age} in the run and never claims {name}, so none is paid.",
        f"give claim_age on a {program} entry, or a claim_public_pension event with program: {program}.",
        "public_pension_not_claimed",
    )


def _event_account_findings(spec) -> Iterator:
    """A Canadian event's accounts must be the event's person's, of a kind it takes (:data:`EVENT_ACCOUNTS`): one of their
    accounts, or one an ``add_account`` event of theirs opens."""
    if not any(event.action in EVENT_ACCOUNTS for event in spec.events):
        return
    from ...spec import schema as s
    from ...spec.validate import ERROR, Finding

    held: dict[str, tuple[str, str]] = {}
    opened = ((event.person, event.account) for event in spec.events if isinstance(event, s.AddAccountEvent))
    for owner, account in (*((person.id, one) for person in spec.people for one in person.accounts), *opened):
        if isinstance(account, s.RegisteredAccount) and account.country == CA and account.id is not None:
            held.setdefault(account.id, (owner, account.kind))
    for i, event in enumerate(spec.events):
        fields = EVENT_ACCOUNTS.get(event.action, {})
        for name, kinds in fields.items():
            key = getattr(event, name)
            if key is None:
                continue
            owner, kind = held.get(key, (None, None))
            if owner != event.person or kind not in kinds:
                yield Finding(
                    ERROR,
                    f"events[{i}].{name}",
                    f"{key!r} is not an {' or '.join(kinds)} account of {event.person}.",
                    f"name one of the person's {'RRSPs' if kinds is _RRSP_KINDS else 'accounts of that kind'} by its id.",
                    "unknown_reference",
                )
        if event.action == "fhsa_transfer":
            pair = [held.get(key, (None, None))[1] for key in (event.account, event.to)]
            if None not in pair and "fhsa" not in pair or event.account == event.to:
                yield Finding(
                    ERROR,
                    f"events[{i}].to",
                    "an fhsa_transfer moves money between an fhsa and another account.",
                    "name an fhsa at one end.",
                    "unknown_reference",
                )


def _region_findings(spec) -> Iterator:
    """A Canadian residence, that of a ``move`` event too, must name a province, and one the pack can tax."""
    from ...spec.validate import ERROR, Finding

    lived = {person.id: _residences(spec, person) for person in spec.people}
    # (A move from another country is refused for that, whatever the province.)
    residents = {who for who, places in lived.items() if any(country == CA for _, (country, _) in places)}
    moved = [(path, where) for path, event, where in _moves(spec) if event.person in residents]
    for path, (country, province) in (*(place for places in lived.values() for place in places), *moved):
        if country != CA:
            continue
        packed = ", ".join(f"{p.name} ({p.code})" for p in PROVINCES.values() if p.tax_feature)
        if province is None:
            yield Finding(
                ERROR,
                path,
                "a Canadian residence needs a province: the province's tax applies to the return.",
                f"give province: one of {packed}.",
                "missing_region",
            )
        elif province in PROVINCES and PROVINCES[province].tax_feature is None:
            yield Finding(
                ERROR,
                f"{path}.province",
                f"Canada has no tax pack for {PROVINCES[province].name} ({province}) yet, only for {packed}: a "
                "resident there cannot be simulated.",
                f"model the household in a province with a pack, or add the province's pack (see {GUIDE}).",
                "unknown_region",
            )
