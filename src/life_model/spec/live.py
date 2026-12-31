# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Apply a household-spec event to a running model, between two months.

A model built from a spec (:func:`~life_model.spec.build_model`) keeps its household (``model.household``, a
:class:`~life_model.spec.builder.BuiltHousehold`). :func:`schedule_event` takes one spec event (the data of one
``events[]`` entry, or a validated event), validates it as the spec would, and schedules it on the model's
``LifeEvents`` exactly as the builder compiles a dated spec event; :func:`apply_event` does the same for the month
about to be simulated. Called between months (before ``model.step()`` of month ``m``), an event dated month ``m``
(or later) gives the same run as the same event written in the spec with that date: same ledger, returns, events and
frames.

**Validation.** The event is checked by the spec schema (the ``Event`` union) and by the spec validator
(:func:`~life_model.spec.validate.validate_spec`) on the built spec with every event applied so far and this one
appended: an error the event adds raises :class:`~life_model.spec.builder.SpecValidationError`, a warning it adds is
emitted as a :class:`~life_model.spec.builder.SpecWarning`. An event is refused when it is dated before the month
about to be simulated, while a stage is running, after the run, and for the actions in :data:`NOT_LIVE`.

**Timing.** ``at`` is read as in the spec (:mod:`life_model.spec.events`): ``{year, month}``, ``{age}`` (the month the
person turns that age, or a fractional age's month), or ``relative`` to a spec event or to an event applied earlier.
An event without ``at`` is dated the month about to be simulated. Events due the same month and stage fire by day,
then in the order they were scheduled, so a live event fires after the spec's events of its month and day (in the spec
they would fire in canonical order instead).

**Claims.** A public pension claim (``claim_social_security``, ``claim_public_pension``) is not a scheduled event in
the spec: it sets the program's claiming age when the household is built (the exact age in the event's month). Live, it
sets that age on the person's claim of the program then (``claim(age)``), and is refused when the claim has already
started or would start before the month about to be simulated (the dated spec event would have changed the months
before). A claim dated by a year or an age alone starts in the person's birth month.

**Build context.** Events that build agents (a new job, a home, an account, a rental, a cash reserve) call the
household builder's construction methods. The builder is not kept after the build; it is rebuilt on demand around
``model.household`` (the same model, family and item map, with the spec's events plus those applied live), so the
model holds nothing new beyond ``model.household.live_events`` (the validated events applied, in order: spec models,
which pickle with the household). A new item an event builds is registered under its spec id in
``model.household.items`` as at build time.
"""

import warnings
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from pydantic import TypeAdapter, ValidationError

from . import events as ev
from . import schema as s
from .builder import SpecValidationError, SpecWarning, _Builder

if TYPE_CHECKING:
    from ..lifeevents import LifeEvent
    from ..model import LifeModel

__all__ = ["NOT_LIVE", "apply_event", "schedule_event"]

#: Actions that cannot be applied to a running model, and why.
NOT_LIVE: dict[str, str] = {
    "die": "a dated death replaces the mortality from the start of the run, so the months before it draw no "
    "mortality numbers; set live, the earlier months would already have drawn them",
    "divorce": "divorce is not modeled",
}


def schedule_event(model: "LifeModel", event: "dict | s.EventBase") -> "list[LifeEvent]":
    """Validate one spec event and schedule it on the running ``model`` at its ``at`` (the month about to be
    simulated when ``at`` is omitted). Returns the ``LifeEvent`` objects scheduled (none for a claim, which sets the
    claiming age at once). See the module docstring."""
    built = _household(model)
    return _schedule(model, built, _validated(model, built, event), this_month=False)


def apply_event(model: "LifeModel", event: "dict | s.EventBase") -> "list[LifeEvent]":
    """:func:`schedule_event` for the month about to be simulated: ``at`` may be omitted (it is set to this month) or
    must resolve to this month (a ``reserve_cash`` event gives its day this month)."""
    built = _household(model)
    return _schedule(model, built, _validated(model, built, event), this_month=True)


def _schedule(model: "LifeModel", built, event: s.EventBase, *, this_month: bool) -> "list[LifeEvent]":
    builder = _Builder.resume(built, _spec_with(built, event))
    timing = ev.EventTiming(builder)
    now = (model.year, model.month)
    if ev.is_claim(event):
        _claim(model, builder, timing, event)
        built.live_events.append(event)
        return []
    year, month, day = timing.year_of(event), timing.month_of(event), timing.day_of(event)
    due = month if month is not None else (model.start_month if year == model.start_year else 1)
    if this_month and (year, due) != now:
        raise ValueError(
            f"apply_event applies an event in the month about to be simulated ({now[0]}-{now[1]:02d}); this one is "
            f"dated {year}-{due:02d} (use schedule_event)"
        )
    if (year, due) < now:
        raise ValueError(
            f"event {event.action!r} is dated {year}-{due:02d}, before the month about to be simulated "
            f"({now[0]}-{now[1]:02d})"
        )
    life_events = ev._compile_one(builder, timing, event, year)
    for life_event in life_events:
        fixed_month = getattr(life_event, "fixed_month", None)
        life_event.set_date(fixed_month or month, day if fixed_month in (None, month) else None)
    if life_events:
        schedule = builder.event_schedule()
        for life_event in life_events:
            schedule.add(life_event)
    built.live_events.append(event)
    return life_events


# --- helpers -------------------------------------------------------------------------------------


def _household(model: "LifeModel"):
    built = getattr(model, "household", None)
    if built is None or not hasattr(built, "live_events"):
        raise TypeError("a live event needs a model built from a household spec (life_model.spec.build_model)")
    if getattr(model, "current_stage", None) is not None:
        raise RuntimeError(f"a live event is applied between months, not during the {model.current_stage} stage")
    if model.is_finished:
        raise RuntimeError("the run has finished")
    return built


def _spec_with(built, *events: s.EventBase) -> s.HouseholdSpec:
    """The built spec with the events applied live so far and ``events`` appended."""
    return built.spec.model_copy(update={"events": [*built.spec.events, *built.live_events, *events]})


def _validated(model: "LifeModel", built, event: "dict | s.EventBase") -> s.EventBase:
    """``event`` validated by the spec schema and the spec validator (see the module docstring), dated this month
    when it has no ``at``."""
    from .validate import ERROR, WARNING, _schema_findings, validate_spec

    index = len(built.spec.events) + len(built.live_events)
    if isinstance(event, s.EventBase):
        validated = event
    else:
        data = dict(event)
        if data.get("at") is None:
            data["at"] = {"year": model.year, "month": model.month}
        try:
            validated = TypeAdapter(s.Event).validate_python(data)
        except ValidationError as error:
            prefix = f"events[{index}]"
            findings = [
                replace(f, path=prefix if f.path == "(root)" else f"{prefix}.{f.path}") for f in _schema_findings(error)
            ]
            raise SpecValidationError(findings) from None
    if validated.action in NOT_LIVE:
        raise NotImplementedError(
            f"{validated.action!r} cannot be applied to a running model: {NOT_LIVE[validated.action]}"
        )
    config = model.financial_config
    live = len(built.live_events)
    before = {_key(f) for f in validate_spec(_spec_with(built), config=config, live_events=live)}
    now = validate_spec(_spec_with(built, validated), config=config, live_events=live + 1)
    added = [f for f in now if _key(f) not in before]
    errors = [f for f in added if f.level == ERROR]
    if errors:
        raise SpecValidationError(errors)
    for finding in added:
        if finding.level == WARNING:
            warnings.warn(f"{finding.path}: {finding.message}", SpecWarning, stacklevel=3)
    return validated


def _key(finding: Any) -> tuple:
    return (finding.level, finding.code, finding.path, finding.message)


def _claim(model: "LifeModel", builder: _Builder, timing: ev.EventTiming, event: s.EventBase) -> None:
    """Set the claiming age of the person's claim of the event's program, as the build does for a dated claim."""
    person = builder.person(event.person)
    program = event.claimed_program
    claim = person.public_pension_claims.get(program)
    if claim is None:
        raise NotImplementedError(
            f"{event.person} has no claim of {program!r} to set: a live claim sets the claiming age of a claim the "
            "household was built with"
        )
    now = (model.year, model.month)
    if claim.claim_period < now:
        started = claim.claim_period
        raise ValueError(
            f"{event.person}'s claim of {program!r} started {started[0]}-{started[1]:02d}: a dated claim would have "
            "set the claiming age before it"
        )
    age = timing.claim_age_of(event)
    starts = person.get_period_at_age(age)
    if starts < now:
        raise ValueError(
            f"a claim at age {age:g} starts {starts[0]}-{starts[1]:02d}, before the month about to be simulated "
            f"({model.year}-{model.month:02d}), when a claim dated this way would have started"
        )
    claim.claim(age)
