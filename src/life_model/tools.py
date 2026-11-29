# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which tools support a household's jurisdictions (Plan 35 D16, Plan 38-D7).

The simulator, ``explain``, ``compare``, Monte Carlo and the validator work for every registered country. Some tools
are built on one country's law or data and refuse anything else: the RL environment (``deepqlearning/``) and the SLM
adviser (``slm/``) are trained on U.S. households, ``reconcile`` compares a year with U.S. forms (Form 1040, W-2,
1099), and ``scripts/household_goldens.py`` works the U.S. forms by hand. They check every jurisdiction the household
involves (each residence, citizenship and item's country), not the spec's default country, so a U.S. household with
another country's account is refused too, with :class:`UnsupportedJurisdictionError` and a one-line reason.

:func:`supported_tools` lists the tools that support a model (or spec), :func:`require_tool` raises for one that does
not, and :data:`TOOL_COUNTRIES` says what each tool supports (None: every country).
"""

from typing import Any

__all__ = [
    "TOOL_COUNTRIES",
    "UnsupportedJurisdictionError",
    "jurisdictions",
    "require_tool",
    "supported_tools",
]


class UnsupportedJurisdictionError(ValueError):
    """A tool was given a household in a jurisdiction it does not support (the message is one line)."""


#: Each tool -> the countries it supports (None: every registered country).
TOOL_COUNTRIES: dict[str, frozenset[str] | None] = {
    "run": None,
    "explain": None,
    "compare": None,
    "montecarlo": None,
    "validate": None,
    "rl_env": frozenset({"US"}),
    "slm": frozenset({"US"}),
    "reconcile": frozenset({"US"}),
    "household_goldens": frozenset({"US"}),
}

#: How each tool is named in a refusal.
_TOOL_NAMES = {
    "rl_env": "the RL environment",
    "slm": "the SLM adviser",
    "reconcile": "reconcile",
    "household_goldens": "the household goldens script",
}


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
    found: dict[str, str] = {}
    for person in spec.get("people") or []:
        name = person.get("name") or person.get("id") or "a person"
        found.setdefault(person.get("country") or "US", f"{name}'s residence")
        for entry in person.get("residency") or []:
            if isinstance(entry, dict):
                found.setdefault(entry.get("country") or "US", f"{name}'s residence")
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
    """The tools (:data:`TOOL_COUNTRIES` keys) that support every jurisdiction ``target`` involves."""
    countries = set(jurisdictions(target))
    return frozenset(tool for tool, allowed in TOOL_COUNTRIES.items() if allowed is None or countries <= allowed)


def require_tool(tool: str, target: Any) -> None:
    """Raise :class:`UnsupportedJurisdictionError` when ``tool`` does not support a jurisdiction ``target``
    involves; return None otherwise."""
    if tool not in TOOL_COUNTRIES:
        raise ValueError(f"unknown tool {tool!r} (known: {', '.join(TOOL_COUNTRIES)})")
    allowed = TOOL_COUNTRIES[tool]
    if allowed is None:
        return
    found = jurisdictions(target)
    outside = [(code, where) for code, where in found.items() if code not in allowed]
    if outside:
        what = ", ".join(f"{code} ({where})" for code, where in outside)
        supported = ", ".join(sorted(allowed))
        raise UnsupportedJurisdictionError(
            f"{_TOOL_NAMES.get(tool, tool)} supports only {supported} households; this one involves {what}"
        )
