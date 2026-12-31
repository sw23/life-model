# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The web app's calls into life-model. Each takes and returns JSON text; the simulation stays in the package."""

import json
import re
import warnings
from pathlib import Path
from typing import Any

import yaml

import life_model
from life_model import api
from life_model.config.financial_config import FinancialConfig
from life_model.config.scenarios import get_scenario, list_scenarios
from life_model.countries import Country, known_countries
from life_model.countries.us.config import DEFAULT_STATE_KEY
from life_model.model import LifeModel
from life_model.spec import SpecValidationError, dumps, json_schema
from life_model.spec.io import to_data
from life_model.spec.migrate import MigrationError, migrate_data, outdated
from life_model.spec.text import DuplicateKeyError, NestedTooDeepError, read_text
from life_model.spec.validate import duplicate_key

#: The seed of a household that names none, so that an edit's effect is not mixed with a new random draw.
DEFAULT_SEED = 1

#: The growth rates the editor shows.
_RATES = ("equity_return", "inflation", "wage_growth", "home_appreciation", "cash_yield")

#: Messages of the package that the page has its own text for: the page's code, and the names that the text needs. A message
#: that has changed matches nothing, and is then shown as it is. ``_DETAILS`` has the codes whose names do not depend on it.
_CODES = {
    "years": r"end_year (?P<end>\d+) is before start_year (?P<start>\d+): the run has no months\.",
    "event_after_end": r"'\w+' resolves to (?P<year>\d+), after end_year (?P<end>\d+); it never fires\.",
    "event_before_start": r"'\w+' (?:resolves to|is dated) (?P<year>[\d-]+), before (?:start_year|the first simulated month) "
    r"(?P<start>[\d-]+); it would never fire\.",
    "event_until_before_at": r"'until' \((?P<until>\d+)\) is before 'at' \((?P<at>\d+)\)\.",
    "event_out_of_run": r"Life event .* is dated \d+, after the simulation's end year \d+; it will not fire\.",
    "spouses_in_different_regions": r"TaxUnit members declare .* taxed in the head's state '(?P<region>[^']*)'\. .*",
    "supplement_not_paid": r"(?P<names>.*)'s income is low enough in at least one year for (?P<benefit>.*), which the "
    r"model does not pay: .*",
    "retirement_before_age": r"retirement_age (?P<retires>\S+) is below age (?P<age>\d+); .*",
    "ss_claim_too_early": r"Social Security claim age (?P<age>.+) is below (?P<earliest>\d+) \(core raises\)\.",
    "loan_never_paid": r"(?P<payment>\S+) never pays the loan off \(below the interest\)",
    "unmatched_accepted_warning": r"['\"](?P<entry>.*)['\"] accepts no warning: it names .*",
    "no_mortgage": r"(?:home '.*'|the home) has no mortgage to (?:refinance|renew|prepay|pay off)",
    "no_bank_account": r"(?P<name>.*) has no bank account.*; income would go to an untracked cash bucket\.",
    "only_reserve_banks": r"(?P<name>.*)'s only bank accounts are emergency reserves; .*",
    "no_primary_bank": r"(?P<name>.*) has (?P<number>\d+) bank accounts and none is primary; .*",
    "joint_without_spouse": r"a joint account needs (?P<name>.*)'s spouse: .*",
    "unmarried_adults": r"\d+ adults in one family are not married at the start \((?P<names>.*)\); .*",
    "birth_assumed": r"(?P<name>.*) has no birth month; January is assumed, .*",
    "default_child_costs": r"(?P<child>.*) gets the configured child costs by default, at start-year prices and on top of "
    r"(?P<parent>.*)'s spending \(.*?\): (?P<costs>.*)\.",
    "child_cost_not_given": r"the Canadian pack has no cost for a child, and (?P<child>.*) is (?P<ages>.*) in the run\.",
    "no_health_coverage": r"(?P<name>.*) retires before Medicare and the spec has (?P<gaps>.*)\.",
    "ss_estimate_assumes_work": r"the SSA statement's estimate assumes (?P<name>.*) keeps working at .* full retirement age "
    r"\((?P<full>\S+)\), but they retire at (?P<retires>\S+): .*",
    "ira_without_compensation": r".* puts nothing in the IRA.*: an IRA takes no more than .*, and (?P<name>.*) has none in "
    r"those years\.",
    "financed_fee": r".* (?P<more>\S+) more than the price of (?P<price>\S+): taken as a fee that the loan pays .*",
    "country_data_partial": r"(?P<country>.*?)'s '\w+' feature \(.*?\) is only partly filled in: (?P<what>.*)\. Used by: .*",
    "country_data_incomplete": r"(?P<country>.*?)'s '\w+' feature \(.*?\) is not filled in yet, and this household needs it: "
    r"(?P<what>.*) \(.*\)\.",
    "earlier_returns_not_given": r".*, and some are not given \((?P<whose>.*)\): what they set is not paid\.",
    "opening_room_not_given": r"(?P<account>.*) has no opening_room, so (?P<known>.*) can be contributed in the first .*",
    "oas_residence_not_given": r"(?P<name>.*) has no prior_residence in Canada, so .*",
    "oas_residence_too_short": r"(?P<name>.*) does not reach the (?P<years>\S+) years in Canada .*",
    "prior_residence_too_long": r"(?P<years>\S+) years lived after age 18 is more than (?P<name>.*) has had at (?P<age>\d+)\.",
}


def _at(household: Any, path: str) -> Any:
    """What a household has at a finding's path, such as ``people[0].accounts[1].kind``; None when there is nothing."""
    value = household
    for name, position in re.findall(r"([^.\[\]]+)|\[(\d+)\]", path):
        try:
            value = value[int(position)] if position else value[name]
        except (KeyError, IndexError, TypeError):
            return None
    return value


def _of_percent(household: Any, path: str) -> dict[str, str]:
    """A percentage that may have been meant as a fraction or a multiple: the percent, and what it would be then."""
    found = _at(household, path)
    values = found.values() if isinstance(found, dict) else (found,)  # one, or one for each year
    value = max((each for each in values if isinstance(each, (int, float))), key=abs, default=None)
    if value is None:
        return {}
    return {"value": f"{value:g}", "meant": f"{value * 100:g}"}


def _of_order(household: Any, path: str) -> dict[str, str]:
    """An event about what a later one brings: the ``name`` or ``action`` of both."""
    match = re.match(r"events\[\d+\]", path)
    event, target = _at(household, match[0]) if match else None, _at(household, path)
    if not isinstance(event, dict) or not isinstance(target, str):
        return {}
    for other in household.get("events") or ():
        if any(isinstance(part, dict) and part.get("id") == target for part in other.values()):
            return {"event": event.get("name") or event["action"], "source": other.get("name") or other["action"]}
    return {}


def _of_plan(household: Any, path: str) -> dict[str, str]:
    """A contribution plan: whose it is, and the kind of account it is for."""
    match = re.match(r"(people\[\d+\])\.contribution_plans\[\d+\]", path)
    if match is None:
        return {}
    person, plan = _at(household, match[1]), _at(household, match[0])
    kinds = [item["kind"] for item in person.get("accounts") or () if item.get("id") == plan["account"]]
    return {"name": person["name"], "account_kind": kinds[0]} if kinds else {}


#: What the page's text for a code of the validator's names, from the household itself.
_DETAILS = {
    "fraction_percent": _of_percent,
    "event_order": _of_order,
    "contribution_plan_never_runs": _of_plan,
    "schema.extra_forbidden": lambda household, path: {"place": path},
}

_last_result: Any = None


def _coded(finding: dict[str, Any], household: Any = None) -> dict[str, Any]:
    """The finding with a code for the page to have its own text, and the ``details`` that the text names."""
    if details := _DETAILS.get(finding["code"]):
        return {**finding, "details": details(household, finding["path"])}
    for code, pattern in _CODES.items():
        if match := re.fullmatch(pattern, finding["message"], re.DOTALL):
            # Only its advice tells a fee at the rate of a loan program, which can lower taxes.
            if code == "financed_fee" and "upfront_insurance: 0" in (finding["fix"] or ""):
                code = "financed_fee_insurance"
            return {**finding, "code": code, "details": match.groupdict()}
    return finding


def _findings(household: Any) -> list[dict[str, Any]]:
    return [_coded(api.finding_dict(finding), household) for finding in api.validate(household)]


def _found_running(caught: list[warnings.WarningMessage]) -> list[dict[str, Any]]:
    """What the package warned of while it ran a household, but for what the findings have already: the validator's
    warnings, which have a class of their own, and an event outside the run.

    The simulator's checks of itself have classes of their own too. That money adds up is in ``conservation_failures``.
    The others (``InvariantWarning``) are left out: they also find differences of a few dollars, as in a new Canadian
    household, and there is nothing for a visitor to do about them."""
    package = str(Path(life_model.__file__).parent)
    ours = [item for item in caught if item.category is UserWarning and item.filename.startswith(package)]
    found = [
        _coded({"level": "warning", "path": "", "message": text, "fix": None, "code": "run"})
        for text in dict.fromkeys(str(item.message) for item in ours)
    ]
    for finding in found:
        if finding["code"] == "spouses_in_different_regions" and finding["details"]["region"] == DEFAULT_STATE_KEY:
            finding["details"]["region"] = "Other"  # as the form calls it
    return [finding for finding in found if finding["code"] != "event_out_of_run"]


def _summary(result: Any) -> dict[str, Any]:
    """The package's summary, with each year's ``Benefits``: its ``Income`` is only pay. They come from the ledger
    because the model frame has no column for some countries' pensions, and are left out for a household with more
    than one currency, whose ledger amounts cannot be added up.

    ``Taxes`` is a U.S. column. The frame of a household elsewhere has neutral ones, which together count the same."""
    summary = api.summarize(result)
    frame = result.model_frame
    if "Income Tax" in frame:
        taxes = dict(zip(frame["Year"], frame["Income Tax"] + frame["Payroll Contributions"]))
        for row in summary["yearly"]:
            row["Taxes"] = round(float(taxes[row["Year"]]), 2)
    ledger = result.ledger
    if "currency" in ledger:
        return summary
    benefits = ledger[ledger["kind"] == "benefit"].groupby("year")["amount"].sum()
    for row in summary["yearly"]:
        row["Benefits"] = round(float(benefits.get(row["Year"], 0)), 2)
    return summary


def _deaths(result: Any) -> list[dict[str, Any]]:
    events = result.events
    died = events[events["kind"] == "died"]
    return [{"year": int(year), "message": message} for year, message in zip(died["year"], died["message"])]


def _simulated_regions(country: Country, model: LifeModel) -> list[str]:
    """The states, provinces and the like of a country that a person can live in: those its pack does not refuse."""

    def accepted(region: str) -> bool:
        try:
            if country.check_region is not None:
                country.check_region(model, region)
        except ValueError:
            return False
        return region != DEFAULT_STATE_KEY  # stands for every state without a pack

    return sorted(filter(accepted, country.regions))


def _scenario_economy(name: str) -> dict[str, Any]:
    """The growth rates that a named scenario sets, as a household's ``economy`` block has them."""
    block = get_scenario(name).get("economy", {})
    rates = {f"{rate}_pct": block[rate] for rate in _RATES if rate in block}
    paths = {f"{rate}_pct": years for rate, years in block.get("paths", {}).items()}
    stochastic = {f"{field}_pct": value for field, value in block.get("stochastic", {}).items()}
    return {"mode": block.get("mode"), **rates, "paths": paths, "stochastic": stochastic}


def catalog() -> dict[str, Any]:
    """What the editor offers: the example households, the regions of each country, and the usual growth rates with those of
    each named scenario."""
    config = FinancialConfig()
    model = LifeModel(start_year=2026, end_year=2026)  # what a pack's check of a region takes
    regions = {country.code: _simulated_regions(country, model) for country in known_countries() if country.simulated}
    examples = [
        {key: row[key] for key in ("name", "title", "description")} for row in api.list_examples() if row["runnable"]
    ]
    # By country, the rate for a person whose region has no data, where the country has one.
    flat_rates = {"US": config.tax.state.packs[DEFAULT_STATE_KEY].flat_rate}
    rates: dict[str, Any] = {name: getattr(config.economy, name) for name in _RATES}
    rates["scenarios"] = {name: _scenario_economy(name) for name in list_scenarios()}
    return {"examples": examples, "regions": regions, "flatRates": flat_rates, "rates": rates}


def example(name: str) -> dict[str, Any]:
    return to_data(api.example_spec(name))


def upgrade(household: dict[str, Any]) -> dict[str, Any]:
    """The household in the current spec format: a browser or a file may hold one that an older version saved."""
    return migrate_data(household)[0] if outdated(household) else household


def parse(text: str) -> dict[str, Any]:
    """A household from YAML or JSON text; ``household`` is None when the text does not match the schema."""
    try:
        data = read_text(text, "yaml")
    except DuplicateKeyError as error:
        return {"household": None, "findings": [api.finding_dict(duplicate_key(error))]}
    except NestedTooDeepError as error:
        return {"household": None, "findings": [_text_finding(f"This text is {error}.")]}
    except yaml.YAMLError as error:
        return {"household": None, "findings": [_text_finding(f"This is not valid YAML: {error}")]}
    if not isinstance(data, dict):
        return {"household": None, "findings": [_text_finding("This is not a household file.")]}
    try:
        data = upgrade(data)
        return {"household": to_data(api.load_spec(data)), "findings": []}
    except MigrationError as error:
        return {"household": None, "findings": [_text_finding(str(error))]}
    except ValueError:
        return {"household": None, "findings": _findings(data)}


def _text_finding(message: str) -> dict[str, Any]:
    return {"level": "error", "path": "", "message": message, "fix": None, "code": "text"}


def to_yaml(household: dict[str, Any]) -> str:
    return dumps(api.load_spec(household))


def run(household: dict[str, Any], remember: bool = True) -> dict[str, Any]:
    """Validate and run a household. ``nominal`` and ``real`` (start-year money) are None when it has errors.
    :func:`explain` is about the last run to ``remember``."""
    global _last_result
    findings = _findings(household)
    if any(finding["level"] == "error" for finding in findings):
        return {"findings": findings, "nominal": None, "real": None, "deaths": []}
    seed = (household.get("meta") or {}).get("seed")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = api.run(household, seed=DEFAULT_SEED if seed is None else seed)
        summaries = {"nominal": _summary(result), "real": _summary(result.real_terms())}
    if remember:
        _last_result = result
    return {"findings": findings + _found_running(caught), **summaries, "deaths": _deaths(result)}


def explain(year: int) -> str:
    """A markdown account of a year of the last run."""
    if _last_result is None:
        raise api.InputError("Nothing has been simulated yet")
    return api.explain(_last_result, year)


def validate(household: dict[str, Any]) -> list[dict[str, Any]]:
    """Everything wrong with a household, and the assumptions worth checking."""
    return _findings(household)


def change(household: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """The household with a merge patch (:func:`life_model.api.merge_patch`) applied; ``household`` is None when the
    result does not match the schema."""
    try:
        return {"household": to_data(api.apply_change(household, patch)), "findings": []}
    except SpecValidationError as error:
        return {"household": None, "findings": [api.finding_dict(finding) for finding in error.findings]}
    except api.InputError as error:
        return {"household": None, "findings": [_text_finding(str(error))]}


def household_format(section: str | None = None) -> str:
    """The fields of a section of a household, such as ``CarLoan``, a line each; without one, those of a household and
    the names of all sections."""
    schema = json_schema()
    sections = schema["$defs"]
    if section is None:
        return "\n".join([*_field_lines(schema), "", f"Sections: {', '.join(sections)}"])
    if section not in sections:
        raise api.InputError(f"There is no section {section!r}. The sections are {', '.join(sections)}.")
    return "\n".join(_field_lines(sections[section]))


def _field_lines(schema: dict[str, Any]) -> list[str]:
    required = schema.get("required", [])
    lines = []
    for name, field in schema.get("properties", {}).items():
        need = ", required" if name in required else ""
        description = field.get("description", "")
        lines.append(f"{name} ({_type_name(field)}{need}): {description}".rstrip(": "))
    return lines


def _type_name(schema: dict[str, Any]) -> str:
    """A JSON Schema type in a few words, such as ``list of Home or Rental``."""
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " or ".join(json.dumps(value) for value in schema["enum"])
    for union in ("anyOf", "oneOf"):
        if union in schema:
            return " or ".join(dict.fromkeys(_type_name(item) for item in schema[union] if item.get("type") != "null"))
    if schema.get("type") == "array":
        return f"list of {_type_name(schema.get('items', {}))}"
    return schema.get("type", "any")


_METHODS = {
    "catalog": catalog,
    "example": example,
    "parse": parse,
    "upgrade": upgrade,
    "toYaml": to_yaml,
    "run": run,
    "explain": explain,
    "validate": validate,
    "change": change,
    "householdFormat": household_format,
}


def call(method: str, arguments: str) -> str:
    """Call ``method`` with a JSON array of arguments. Returns ``{"value": ...}`` or ``{"error": message}``."""
    try:
        return json.dumps({"value": _METHODS[method](*json.loads(arguments))}, allow_nan=False)
    except Exception as error:  # noqa: BLE001 - the page shows whatever went wrong
        return json.dumps({"error": f"{type(error).__name__}: {error}"})
