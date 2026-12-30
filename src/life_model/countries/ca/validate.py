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
* ``country_feature_not_modeled`` (a warning) for the GST/HST credit, which any resident household may receive but
  none has to (so it does not block a run);
* ``missing_region`` and ``unknown_region`` (errors) for a Canadian residence without a province, or in a province
  without a tax pack;
* ``country_year_not_published`` (an error) for a run that starts before the first year of the ``tax_years`` table;
* ``unknown_reference`` (an error) for a ``convert_rrsp_to_rrif`` or ``hbp_withdrawal`` event whose ``account`` is
  not an RRSP (``rrsp`` or ``spousal_rrsp``) of the event's person;
* ``opening_room_not_given`` (a warning) for an RRSP or a TFSA contributed to without its opening room, and
  ``spousal_contributor_not_modeled`` (a warning) for contributions to a spousal RRSP, which are the annuitant's;
* ``purchase_municipality_misplaced`` (an error), ``down_payment_below_minimum`` and
  ``municipal_tax_not_in_closing_cash`` (warnings) for a home purchase;
* ``claim_age_out_of_range`` (an error) for a public pension entry whose claim age the program does not allow, and
  ``pension_in_payment_mismatch`` (an error) for a CPP entry that says a pension is paid before it was claimed, or was claimed before the run without what it pays;
* ``cpp_statement_above_maximum``, ``cpp_record_not_given`` and ``cpp_child_credit_not_modeled`` (warnings) for a CPP
  pension that is too high, or that lacks something the pension is figured on;
* ``oas_residence_not_given`` and ``oas_residence_too_short`` (warnings) for an OAS claim without the years lived in Canada
  before the run, or with too few for a pension;
* ``public_pension_not_claimed`` (a warning) for someone who passes the last age it pays to wait for without claiming.

What needs which feature is :func:`needed_features`; each feature's ``needed_by`` text in ``features.py`` says the
same in words, and the two should change together. A spec with no Canadian residence, item or block gets no
finding and costs one pass over its people.
"""

from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from .accounts import KIND_FEATURES
from .features import DONE, GUIDE, MISSING, PARTIAL, feature
from .property import is_toronto, minimum_down_payment
from .provinces import PROVINCES

__all__ = ["check_spec", "needed_features"]

CA = "CA"
US = "US"
MONTHS = 12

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
#: Features that warn rather than block: a benefit a household may receive, but need not.
_WARN_ONLY = frozenset({"gst_credit"})
#: The Canadian events that name an RRSP (``account``), and the kinds it may be.
_RRSP_EVENTS = ("convert_rrsp_to_rrif", "hbp_withdrawal")
_RRSP_KINDS = ("rrsp", "spousal_rrsp")
#: The feature a claim on each Canadian public pension needs, by program.
_PENSION_FEATURES = {"ca_cpp": "cpp", "ca_oas": "oas"}
#: The feature each Canadian tax election belongs to.
_ELECTION_FEATURES = {"pension_split": "federal_tax", "rrif_spouse_age": "rrif"}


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


def _citizenships(person) -> list[tuple[int, str]]:
    """``(index, country)`` of each of ``person``'s ``citizenship`` entries (a code, or a ``Citizenship``)."""
    return [(k, entry if isinstance(entry, str) else entry.country) for k, entry in enumerate(person.citizenship or ())]


def _involves_canada(spec) -> bool:
    from ...spec.residence import residences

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
        if any(getattr(item, "canada", None) is not None for item in (*person.jobs, *person.housing)):
            return True
    if any(made.election in _ELECTION_FEATURES for made in spec.tax_elections):
        return True
    for event in spec.events:
        if getattr(event, "country", None) == CA or getattr(getattr(event, "account", None), "country", None) == CA:
            return True
        if any(getattr(item, "canada", None) is not None for item in (event, getattr(event, "home", None))):
            return True
        if _claimed_program(event) in _PENSION_FEATURES:
            return True
    return False


def needed_features(spec, config: Any = None) -> dict[str, list[tuple[str, str]]]:
    """Each feature ``spec`` needs, with ``(path, why)`` for every use, in the order found (``config``: the
    ``FinancialConfig`` it runs with, for the Canadian year table; the packaged one when None)."""
    from ...spec import schema as s

    needs: dict[str, list[tuple[str, str]]] = {}

    def need(code: str, path: str, why: str) -> None:
        needs.setdefault(code, []).append((path, why))

    _, last = _run_months(spec)
    residents = set()
    movers = {event.person for event in spec.events if isinstance(event, s.MoveEvent)}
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
        moves = person.id in movers or spouses.get(person.id) in movers
        if in_canada:
            residents.add(person.id)
        if in_canada and (countries != {CA} or moves):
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
            for collection in ("jobs", "housing"):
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
            need("cost_levels", f"{path}.children", "a child's cost bands")

    for i, made in enumerate(spec.tax_elections):
        if made.election in _ELECTION_FEATURES:
            path = f"tax_elections[{i}]"
            need(_ELECTION_FEATURES[made.election], path, f"a {made.election} election")
            if made.person not in residents:
                need("cross_border", path, f"a non-resident's {made.election} election")

    for i, event in enumerate(spec.events):
        path = f"events[{i}]"
        program = _claimed_program(event)
        if event.person not in residents:
            if isinstance(event, s.MoveEvent) and event.country == CA:
                need("cross_border", path, "a move to Canada")
            for item, where in ((event, path), (getattr(event, "home", None), f"{path}.home")):
                if getattr(item, "canada", None) is not None:
                    need("cross_border", f"{where}.canada", "Canadian fields of a non-resident")
            if program in _PENSION_FEATURES:
                need("cross_border", path, f"a non-resident's claim on {program}")
                need(_PENSION_FEATURES[program], path, f"a claim on {program}")
            continue
        action = event.action
        if action == "convert_rrsp_to_rrif":
            need("rrif", path, "a convert_rrsp_to_rrif event")
        elif action == "hbp_withdrawal":
            need("hbp", path, "an hbp_withdrawal event")
        elif action == "die":
            need("death", path, "a die event")
        elif action == "buy_home":
            need("housing", path, "a home purchase")
        elif program in _PENSION_FEATURES:
            need(_PENSION_FEATURES[program], path, f"a claim on {program}")
        account = getattr(event, "account", None)
        if account is not None and not isinstance(account, str):
            for code, why in _account_features(account):
                need(code, f"{path}.account", why)
    if residents:
        need("gst_credit", f"people[{next(i for i, p in enumerate(spec.people) if p.id in residents)}]", "a resident")
        published = _country_config(config).published_years()
        if published and last // 12 > published[-1]:
            need("indexation", "meta.end_year", f"years after {published[-1]}, the last in tax_years")
    return needs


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
    """The Canadian findings for ``spec`` (see the module docstring); none for a spec without a Canadian link."""
    references = list(_event_account_findings(spec))
    if not _involves_canada(spec):
        return references
    from ...spec.validate import ERROR, WARNING, Finding

    findings = [*_region_findings(spec), *_first_year_findings(spec, config), *_room_findings(spec)]
    findings += _purchase_findings(spec, config)
    findings += _cpp_findings(spec, config)
    findings += _oas_findings(spec, config)
    for code, uses in needed_features(spec, config).items():
        found = feature(code)
        if found.status == DONE:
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
        elif code in _WARN_ONLY:
            findings.append(
                Finding(
                    WARNING,
                    path,
                    f"Canada's {code!r} feature ({found.title}) is not filled in yet: a {found.title} this household "
                    "may receive is left out.",
                    f"Accept the warning, or fill the feature in (see {GUIDE}).",
                    "country_feature_not_modeled",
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

    groups = {"rrsp": "rrsp", "spousal_rrsp": "rrsp", "tfsa": "tfsa"}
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


def _purchase_findings(spec, config) -> Iterator:
    """What a home purchase in Canada gets wrong or leaves out: the municipality given where the tax does not read it, a down
    payment too small for a lender, and Toronto's tax with a down payment sized from bank cash."""
    from ...spec import schema as s
    from ...spec.validate import ERROR, WARNING, Finding

    table = _country_config(config).tax_years
    law = table[min(table)].housing if table else None
    residents = {person.id for person in spec.people if _residences(spec, person)[0][1][0] == CA}
    for i, event in enumerate(spec.events):
        if not isinstance(event, s.BuyHomeEvent) or event.person not in residents:
            continue
        path = f"events[{i}]"
        municipality = getattr(event.canada, "municipality", None)
        if municipality is None and getattr(event.home.canada, "municipality", None) is not None:
            yield Finding(
                ERROR,
                f"{path}.home.canada.municipality",
                "the land transfer tax on a purchase reads the municipality from the event's own canada block.",
                f"give it as {path}.canada.municipality.",
                "purchase_municipality_misplaced",
            )
        if event.cash_funding is not None:
            if is_toronto(municipality):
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
        if float(event.down_payment) < least - 1:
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
        if entry.earnings_history is not None and paid:
            yield Finding(
                ERROR,
                f"{path}.claim_age",
                f"{person.name} claimed CPP before the run: the record of earnings alone does not say what it pays now.",
                "give pension_paid_monthly, what is paid when the run starts, instead of earnings_history.",
                "pension_in_payment_mismatch",
            )
        if (entry.statement_at_65_monthly or 0) > law.cpp_maximum_monthly_at_65:
            yield Finding(
                WARNING,
                f"{path}.statement_at_65_monthly",
                f"{entry.statement_at_65_monthly:,.2f} a month is more than the most CPP pays a new pensioner at 65 in "
                f"{published[0]}, {law.cpp_maximum_monthly_at_65:,.2f}.",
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
    """A Canadian event's ``account`` must be an RRSP of the event's person (one of their accounts, or opened by an
    ``add_account`` event of theirs)."""
    if not any(event.action in _RRSP_EVENTS for event in spec.events):
        return
    from ...spec import schema as s
    from ...spec.validate import ERROR, Finding

    def is_rrsp(account: Any) -> bool:
        return isinstance(account, s.RegisteredAccount) and account.country == CA and account.kind in _RRSP_KINDS

    owners: dict[str, str] = {}
    for person in spec.people:
        for account in person.accounts:
            if is_rrsp(account) and account.id is not None:
                owners.setdefault(account.id, person.id)
    for event in spec.events:
        if isinstance(event, s.AddAccountEvent) and is_rrsp(event.account) and event.account.id is not None:
            owners.setdefault(event.account.id, event.person)
    for i, event in enumerate(spec.events):
        account = getattr(event, "account", None) if event.action in _RRSP_EVENTS else None
        if account is not None and owners.get(account) != event.person:
            yield Finding(
                ERROR,
                f"events[{i}].account",
                f"{account!r} is not an rrsp or spousal_rrsp account of {event.person}.",
                "name one of the person's RRSPs by its id.",
                "unknown_reference",
            )


def _region_findings(spec) -> Iterator:
    """A Canadian residence must name a province, and one the pack can tax."""
    from ...spec.validate import ERROR, Finding

    for person in spec.people:
        for path, (country, province) in _residences(spec, person):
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
