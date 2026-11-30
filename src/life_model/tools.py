# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which tools support a household's jurisdictions.

The simulator, ``explain``, ``compare``, Monte Carlo and the validator work for every registered country
(:data:`EVERY_COUNTRY_TOOLS`). The other tools are built on one country's law or data, and a country pack declares the
ones that support it (``Country.supported_tools``): the RL environment (``deepqlearning/``), the SLM adviser
(``slm/``), ``reconcile`` (a year against the filed forms), ``scripts/household_goldens.py`` and the dashboard
(``dashboard/``) are the U.S. pack's. A tool checks every jurisdiction the household involves (each residence,
citizenship and item's country), not the spec's default country, so a household with one item in a country the tool
does not support is refused too, with :class:`UnsupportedJurisdictionError` and a one-line reason.

:func:`supported_tools` lists the tools that support a model (or spec), :func:`require_tool` raises for one that does
not, and :func:`tool_countries` (also ``TOOL_COUNTRIES``) says which countries each tool supports (None: every
country).
"""

from typing import Any

__all__ = [
    "EVERY_COUNTRY_TOOLS",
    "TOOL_COUNTRIES",  # noqa: F822 (the module's __getattr__)
    "UnsupportedJurisdictionError",
    "jurisdictions",
    "require_tool",
    "supported_tools",
    "tool_countries",
]


class UnsupportedJurisdictionError(ValueError):
    """A tool was given a household in a jurisdiction it does not support (the message is one line)."""


#: The tools that support every registered country.
EVERY_COUNTRY_TOOLS = ("run", "explain", "compare", "montecarlo", "validate")

#: The tools a country pack may declare it supports (``Country.supported_tools``), and how each is named in a refusal.
#: A pack may also declare a tool of its own, named by its name.
_TOOL_NAMES = {
    "rl_env": "the RL environment",
    "slm": "the SLM adviser",
    "reconcile": "reconcile",
    "household_goldens": "the household goldens script",
    "dashboard": "the dashboard",
}


def tool_countries() -> dict[str, frozenset[str] | None]:
    """Each tool -> the registered countries that declare it (None: every country): :data:`EVERY_COUNTRY_TOOLS`, then
    the tools packs may declare, then any other tool a pack declares (sorted)."""
    from .countries import known_countries

    declared: dict[str, set[str]] = {}
    for country in known_countries():
        for tool in country.supported_tools or ():
            declared.setdefault(tool, set()).add(country.code)
    table: dict[str, frozenset[str] | None] = dict.fromkeys(EVERY_COUNTRY_TOOLS)
    for tool in [*_TOOL_NAMES, *sorted(set(declared) - set(_TOOL_NAMES) - set(EVERY_COUNTRY_TOOLS))]:
        table[tool] = frozenset(declared.get(tool, ()))
    return table


def __getattr__(name: str) -> Any:
    """``TOOL_COUNTRIES``: :func:`tool_countries` as the registry stands."""
    if name == "TOOL_COUNTRIES":
        return tool_countries()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def jurisdictions(target: Any) -> dict[str, str]:
    """The countries ``target`` (a ``LifeModel``, a built household with ``.model``, a ``HouseholdSpec`` or its dict)
    involves, each with where it was first found (``"Alex's residence"``), in the order found."""
    model = target if hasattr(target, "registries") else getattr(target, "model", None)
    if hasattr(model, "registries"):
        return _model_jurisdictions(model)
    if hasattr(target, "model_dump"):
        target = target.model_dump(mode="json")
    if isinstance(target, dict):
        return _spec_jurisdictions(target)
    raise TypeError(f"jurisdictions() takes a LifeModel or a household spec, got {type(target).__name__}")


def _model_jurisdictions(model: Any) -> dict[str, str]:
    from .people.person import Person

    found: dict[str, str] = {}
    for agent in model.agents:
        if isinstance(agent, Person):
            for _, place in agent._residency:
                found.setdefault(place.country, f"{agent.name}'s residence")
            for citizenship in agent.citizenships:
                found.setdefault(citizenship.country, f"{agent.name}'s citizenship")
    for agent in model.agents:
        place = getattr(agent, "jurisdiction", None)
        country = getattr(place, "country", None)
        if country is not None:
            found.setdefault(country, f"{type(agent).__name__} {getattr(agent, 'name', '') or ''}".strip())
    for code in getattr(model, "countries", {}):
        found.setdefault(code, "the model")
    return found


def _spec_jurisdictions(spec: dict) -> dict[str, str]:
    """A residence without ``country`` is in the spec's default country, or in the country of a region field in its
    legacy placement (:func:`~life_model.spec.residence.residence_country`); a bare residency pair is a U.S. state."""
    from .spec.residence import household_default, pair_country, residence_country

    default = household_default(spec.get("meta") or {})
    found: dict[str, str] = {}
    for person in spec.get("people") or []:
        name = person.get("name") or person.get("id") or "a person"
        found.setdefault(residence_country(person.get("country"), person, default), f"{name}'s residence")
        for entry in person.get("residency") or []:
            country = (entry.get("country") or default) if isinstance(entry, dict) else pair_country(default)
            found.setdefault(country, f"{name}'s residence")
        for entry in person.get("citizenship") or []:
            code = entry if isinstance(entry, str) else (entry or {}).get("country")
            if code:
                found.setdefault(code, f"{name}'s citizenship")
        for collection in ("jobs", "accounts", "debts", "housing", "insurance"):
            for item in person.get(collection) or []:
                if isinstance(item, dict) and item.get("country"):
                    found.setdefault(item["country"], f"{name}'s {item.get('kind') or collection}")
    for event in spec.get("events") or []:
        if isinstance(event, dict):
            for value in (event, event.get("account"), event.get("home")):
                if isinstance(value, dict) and value.get("country"):
                    found.setdefault(value["country"], f"a {event.get('action', 'event')} event")
    return found


def supported_tools(target: Any) -> frozenset[str]:
    """The tools (:func:`tool_countries` keys) that support every jurisdiction ``target`` involves."""
    countries = set(jurisdictions(target))
    return frozenset(tool for tool, allowed in tool_countries().items() if allowed is None or countries <= allowed)


def require_tool(tool: str, target: Any) -> None:
    """Raise :class:`UnsupportedJurisdictionError` when ``tool`` does not support a jurisdiction ``target``
    involves; return None otherwise."""
    table = tool_countries()
    if tool not in table:
        raise ValueError(f"unknown tool {tool!r} (known: {', '.join(table)})")
    allowed = table[tool]
    if allowed is None:
        return
    found = jurisdictions(target)
    outside = [(code, where) for code, where in found.items() if code not in allowed]
    if outside:
        what = ", ".join(f"{code} ({where})" for code, where in outside)
        supported = f"only {', '.join(sorted(allowed))}" if allowed else "no registered country's"
        raise UnsupportedJurisdictionError(
            f"{_TOOL_NAMES.get(tool, tool)} supports {supported} households; this one involves {what}"
        )
