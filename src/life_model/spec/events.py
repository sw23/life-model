# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Compile spec ``events[]`` (data) into :class:`~life_model.lifeevents.LifeEvent` callables.

**Timing.** Every ``at`` resolves to a calendar year and month, with an optional day:

* ``{year: Y}`` is ``Y``;
* ``{age: A}`` is ``person.get_year_at_age(A)``, the engine's own age arithmetic (the year the
  person turns ``A``), in the month they turn ``A`` (their birth month; January when ``birth`` is
  not given);
* ``{relative: {after: E, years: n}}`` is the resolved year of event ``E`` plus ``n``, in ``E``'s
  month.

``at.month`` sets the month explicitly; otherwise a year-dated event fires in the first simulated
month of its year (January, or ``meta.start``'s month in the first year).
``at.day`` requires an explicit year and month. A relative event in its anchor's year and month
inherits its day, so it can follow an anchor that fires after day 1.

**Firing.** Compiled events are ordinary ``LifeEvent`` objects owned by one ``LifeEvents`` agent
(built last). They fire in the engine's ``events`` stage of their month, after the month's income
and before its bills are paid, so an event's cash, salary, state and marriage effects apply from
the month it is dated (and to that year's return). Events in the same month fire by day (default
day 1), then anchors before their dependents, then in canonical order, except that one which names an
account or a job that another event of the day adds fires after it
(:class:`~life_model.spec.firing.FiringOrder`; a country's own events too, by the fields that their fragment declares in
``SpecFragment.event_accounts``).
The builder never creates a past-dated ``LifeEvent`` (see
:mod:`life_model.spec.builder`).

The claims and ``die`` are compiled into constructor inputs instead of ``LifeEvent`` callables, because the
engine decides them inside ``pre_step`` by comparing the person's age with a threshold: a claim (an event with a
``claimed_program``: ``claim_public_pension``, or a country's own spelling such as the U.S.
``claim_social_security``) gives its program's claiming age to the builder, which passes it to the person builder
of the country that owns the program (the U.S. ``SocialSecurity.withdrawal_start_age``) or gives the person a
``PublicPensionClaim`` on it from that age; and ``die`` sets fixed-age mortality (``Person.death_age`` and
``Person.death_month``). ``at: {age: A}`` is that threshold directly; a ``year`` or ``relative`` time becomes the
person's age in that year (the inverse of ``get_year_at_age``), and a month makes a claim's age exact (67.5). Either
way the effect lands in the same month as an ordinary event with the same ``at``, except that without a month it is the
person's birth month, not the first of the year.

**Country events.** An event a country fragment declares is compiled by the builder the fragment registers for its
action (``SpecFragment.event_builders``), which gets a :class:`FragmentEventContext` and returns the event's
``LifeEvent`` objects (made with :meth:`FragmentEventContext.life_event`, then dated like any other event's), or none
when it applied the event at once; such an event is recorded with the build-time events for the extractor.

Every compiled ``LifeEvent`` carries ``spec_source`` (the event or marriage it came from), which
:func:`~life_model.spec.extract.spec_from_model` reads back.
"""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

from ..lifeevents import LifeEvent
from ..model import Event
from . import fragments
from . import schema as s
from .firing import FiringOrder, along
from .loans import down_payment
from .residence import household_default, residence_country, residences

if TYPE_CHECKING:
    from .builder import _Builder


def is_claim(event: s.EventBase) -> bool:
    """Whether ``event`` claims a public pension program (it names one: ``claimed_program``)."""
    return hasattr(event, "claimed_program")


def is_build_time(event: s.EventBase) -> bool:
    """Whether ``event`` is applied at build time (a constructor input) rather than as a ``LifeEvent``: a claim or
    ``die``."""
    return event.action == "die" or is_claim(event)


#: Actions compiled to a stage other than ``events`` (a prepayment waits for the month's bills).
ACTION_STAGES = {"prepay_mortgage": "post_step"}


def scheduled_date(event: s.EventBase, *, day_required: bool = True) -> date:
    """The calendar date of an event dated with an explicit year and month (day 1 when the day is optional).

    The validator guarantees these dates for the actions that call this; a ValueError reports a spec
    that bypassed it.
    """
    at = event.at
    if at.year is None or at.month is None or (day_required and at.day is None):
        needed = "a full calendar date" if day_required else "an explicit year and month"
        raise ValueError(f"'{event.action}' needs {needed}, got {at!r}")
    return date(at.year, at.month, at.day or 1)


class EventTiming:
    """Resolves ``At`` values to years (and ages) for one build."""

    def __init__(self, builder: "_Builder"):
        self.builder = builder
        self.by_id: dict[str, Any] = {e.id: e for e in builder.spec.events if e.id is not None}
        #: What the dates resolve to, by the event's ``id()`` (:func:`~life_model.spec.firing.along`).
        self._years: dict[int, int] = {}
        self._months: dict[int, int | None] = {}
        self._days: dict[int, int | None] = {}
        self._depths: dict[int, int] = {}

    def depth(self, event) -> int:
        """How many relative anchors precede ``event`` (anchors fire first within a year)."""
        return along(event, self.by_id, self._depths, lambda _, before: 0 if before is None else before + 1)

    def year_of(self, event) -> int:
        """The resolved year of a spec event."""

        def year_after(each, anchors_year: int | None) -> int:
            relative = each.at.relative
            if relative is None:
                return self.resolve(each.at, each.person)
            if relative.after not in self.by_id:
                raise ValueError(f"relative event anchor {relative.after!r} does not exist")
            if anchors_year is None:
                raise ValueError(f"relative event timing has a cycle through {relative.after!r}")
            return anchors_year + relative.years

        return along(event, self.by_id, self._years, year_after)

    def resolve(self, at: s.At, default_person: str | None) -> int:
        """The calendar year of ``at`` (see the module docstring for the age semantics)."""
        if at.relative is not None:
            anchor = self.by_id.get(at.relative.after)
            if anchor is None:
                raise ValueError(f"relative event anchor {at.relative.after!r} does not exist")
            return self.year_of(anchor) + at.relative.years
        if at.year is not None:
            return at.year
        person = self.builder.person(cast(str, at.person or default_person))
        return person.get_year_at_age(at.age)

    def month_of(self, event) -> int | None:
        """The month a spec event fires in (None: the first simulated month of its year): ``at.month``, else the birth month
        for ``age`` timing, else the anchor's month. A claim and ``die`` without one happen in the person's birth month, and
        an event timed relative to them follows."""

        def month_after(each, anchors_month: int | None) -> int | None:
            month = each.at.month if each.at.month is not None else anchors_month
            if month is None and each.at.relative is None and each.at.age is not None:
                month = self._birth_month(each)
            if month is None and is_build_time(each):
                model, birth = self.builder.model, self.builder.person(each.person).birth_month
                if (self.year_of(each), birth) > (model.start_year, model.start_month):
                    return birth
            return month

        return along(event, self.by_id, self._months, month_after)

    def _birth_month(self, event) -> int | None:
        """The month in which the person of an event at an ``age`` reaches it (None when it is only assumed)."""
        person = self.builder.person(cast(str, event.at.person or event.person))
        return None if getattr(person, "birth_month_assumed", True) else person.birth_month

    def day_of(self, event) -> int | None:
        """An explicit day or the day of a relative anchor in the same year and month."""

        def day_after(each, anchors_day: int | None) -> int | None:
            if each.at.relative is None or each.at.day is not None or anchors_day is None:
                return each.at.day
            same = self.month_of(self.by_id[each.at.relative.after]) == self.month_of(each)
            return anchors_day if same and each.at.relative.years == 0 else None

        return along(event, self.by_id, self._days, day_after)

    def age_of(self, at: s.At, person_id: str) -> int:
        """The age the person reaches in the year of ``at``: ``at.age`` itself, or the inverse of
        ``get_year_at_age``."""
        if at.age is not None and (at.person is None or at.person == person_id):
            return at.age
        year = self.resolve(at, person_id)
        person = self.builder.person(person_id)
        # get_year_at_age is linear with slope 1, so this inverts it.
        return person.age + (year - person.get_year_at_age(person.age))

    def claim_age_of(self, event) -> float:
        """The exact age of the person of a claim ``event`` in its month (a whole number without one)."""
        age = self.age_of(event.at, event.person)
        month = self.month_of(event)
        return age if month is None else exact_age(age, month, self.builder.person(event.person).birth_month)


def exact_age(age: int, month: int, birth_month: int) -> float:
    """The exact age in ``month`` of the year a person born in ``birth_month`` reaches ``age``."""
    return age + (month - birth_month) / 12 if month != birth_month else age


def apply_build_time_events(builder: "_Builder", timing: EventTiming) -> dict[tuple[str, str], float]:
    """Apply ``die`` (fixed-age mortality) and collect the claiming ages of the public pension claims (:func:`is_claim`).

    Returns the claiming age by ``(person id, program)``, in event order (a later claim of the same program replaces
    an earlier one): the person builder of the country owning a program takes its claim (the U.S. Social Security),
    and the builder gives the person a ``PublicPensionClaim`` on each program left. Each applied event is recorded in
    ``model.household_build_time_events`` with the values it replaced (for a claim: the claim age of the person's
    ``public_pensions`` entry for the program), so the extractor can reproduce the spec.
    """
    from ..people.types import MortalityMode

    records = []
    claims: dict[tuple[str, str], float] = {}
    for event in builder.spec.events:
        if not is_build_time(event):
            continue
        person = builder.person(event.person)
        if event.action == "die":
            records.append(
                {"event": event, "previous": {"mortality": person.mortality_mode, "death_age": person.death_age}}
            )
            person.mortality_mode = MortalityMode.FIXED_AGE
            person.death_age = timing.age_of(event.at, event.person)
            month = timing.month_of(event)
            person.death_month = None if month == person.birth_month else month
            person.accidental_death = bool(event.accidental)
        else:
            program = event.claimed_program
            entry = builder.spec.person(event.person).public_pension(program)
            records.append({"event": event, "previous": {"claim_age": getattr(entry, "claim_age", None)}})
            claims[(event.person, program)] = timing.claim_age_of(event)
    builder.model.household_build_time_events = records
    return claims


def _life_event(
    year: int,
    name: str,
    source: Any,
    fn,
    *args,
    month: int | None = None,
    stage: str = "events",
    before_year_start: bool = False,
) -> LifeEvent:
    life_event = LifeEvent(year, name, fn, *args, month=month, stage=stage, before_year_start=before_year_start)
    setattr(life_event, "spec_source", source)  # read back by spec_from_model  # noqa: B010
    return life_event


class FragmentEventContext:
    """One spec event a country fragment declares, as the fragment's builder for it gets it
    (``SpecFragment.event_builders``).

    ``event`` is the spec event, ``person`` the agent of its person, ``year`` its resolved year and ``model`` the
    model. :meth:`item` and :meth:`person_of` look agents up by spec id, when the household is built or later (an
    account an ``add_account`` event opens exists once that event has fired); :meth:`life_event` makes an engine
    event for the builder to return.
    """

    def __init__(self, builder: "_Builder", event: s.EventBase, year: int):
        self._builder = builder
        self.event = event
        self.year = year
        self.model = builder.model
        self.person = builder.person(event.person)

    def item(self, key: str) -> Any:
        """The agent built for the spec item ``key`` (its id; ``KeyError`` when there is none yet)."""
        return self._builder.built.item(key)

    def person_of(self, person_id: str) -> Any:
        """The agent of spec person ``person_id``."""
        return self._builder.person(person_id)

    def life_event(self, default_name: str, fn, *args, stage: str = "events") -> LifeEvent:
        """A ``LifeEvent`` that calls ``fn(*args)`` in the event's year, named ``event.name`` or ``default_name``;
        its month and day are the event's ``at`` (set when the events are compiled)."""
        return _life_event(self.year, _name(self.event, default_name), self.event, fn, *args, stage=stage)


def compile_events(builder: "_Builder", timing: EventTiming) -> list[LifeEvent]:
    """Compile future marriages and ``events[]`` into ``LifeEvent`` objects, in firing order."""
    spec = builder.spec
    compiled: list[tuple[tuple, LifeEvent]] = []
    start, first_month = builder.model.start_year, builder.model.start_month

    for index, marriage in enumerate(spec.relationships.marriages):
        if marriage.year is not None and marriage.year > start:
            head, spouse = (builder.person(pid) for pid in marriage.spouses)
            name = f"{head.name} and {spouse.name} marry"
            le = _life_event(marriage.year, name, marriage, _marry, builder, head, spouse, marriage)
            compiled.append(((marriage.year, 0, 1, 0, -1, index), le))

    natural: dict[int, tuple[tuple, tuple]] = {}  # by event: its day, and its place by date, depth and canonical order
    dated: list[tuple[Any, tuple[tuple, tuple], int, LifeEvent]] = []
    for index, event in enumerate(spec.events):
        if is_build_time(event):
            continue
        year = timing.year_of(event)
        month = timing.month_of(event)
        day = timing.day_of(event)
        depth = timing.depth(event)
        for offset, life_event in enumerate(_compile_one(builder, timing, event, year)):
            fixed_month = getattr(life_event, "fixed_month", None)
            life_event.set_date(fixed_month or month, day if fixed_month in (None, month) else None)
            on, of_month = life_event.year, life_event.day or 1
            due = life_event.month or (first_month if on == start else 1)
            stage = ACTION_STAGES.get(event.action, "events")
            place = (on, due, stage, of_month), (on, life_event.month or 0, of_month, depth, index)
            natural.setdefault(id(event), place)
            dated.append((event, place, offset, life_event))
    order = FiringOrder(spec.events, lambda event: natural.get(id(event)))
    for event, place, offset, life_event in dated:
        # (A recurring event's later years are not moved.)
        key = order.key(event) if place == natural[id(event)] else place[1]
        compiled.append(((*(key or ()), 0, offset), life_event))

    compiled.sort(key=lambda pair: pair[0])
    return [life_event for _, life_event in compiled]


def _name(event, default: str) -> str:
    return event.name if event.name is not None else default


def _compile_one(builder: "_Builder", timing: EventTiming, event, year: int) -> list[LifeEvent]:
    person = builder.person(event.person)
    action = event.action

    if action == "marry":
        spouse = builder.person(event.spouse)
        name = _name(event, f"{person.name} and {spouse.name} marry")
        return [_life_event(year, name, event, _marry, builder, person, spouse, event)]

    if action == "retire":
        return [_life_event(year, _name(event, f"{person.name} retires"), event, _retire, person)]

    if action == "change_job":
        return [
            _life_event(year, _name(event, f"{person.name} changes jobs"), event, _change_job, builder, person, event)
        ]

    if action == "move":
        place = builder.move_destination(event)
        name = _name(event, f"{person.name} moves")
        life_events = [_life_event(year, name, event, _move, builder, person, event, place)]
        if place is not None and _spec_involves_countries(builder.spec) > 1:
            # A move to another country takes effect from the start of its month, as a residency entry does: the
            # residence changes before the month's pay and mortality (in a month that opens a year, before the
            # year-start stage), and the move's steps run in the events stage.
            residence = _life_event(
                year,
                name,
                event,
                _move_residence,
                builder,
                person,
                event,
                place,
                stage="pre_step",
                before_year_start=True,
            )
            life_events.insert(0, residence)
        return life_events

    if action == "buy_home":
        name = _name(event, f"{person.name} buys {event.home.name}")
        return [_life_event(year, name, event, _buy_home, builder, person, event)]

    if action == "sell_home":
        name = _name(event, f"{person.name} sells a home")
        return [
            _life_event(
                year, name, event, _sell_home, builder, event.home, event.selling_cost_pct, timing.day_of(event)
            )
        ]

    if action == "start_rental":
        name = _name(event, f"{person.name} rents {event.rental.name}")
        return [_life_event(year, name, event, _start_rental, builder, person, event.rental)]

    if action == "end_rental":
        return [
            _life_event(
                year, _name(event, f"{person.name} ends a rental"), event, _end_rental, builder, person, event.rental
            )
        ]

    if action == "one_time_expense":
        name = _name(event, f"{person.name}: one-time expense {person.model.format_money(event.amount)}")
        return [_life_event(year, name, event, person.spending.add_expense, event.amount)]

    if action == "recurring_expense":
        last = builder.model.end_year if event.until is None else timing.resolve(event.until, event.person)
        name = _name(
            event,
            f"{person.name}: recurring expense {person.model.format_money(event.amount_annual)}/yr",
        )
        return [
            _life_event(y, name, event, person.spending.add_expense, event.amount_annual)
            for y in range(year, min(last, builder.model.end_year) + 1)
        ]

    if action == "change_spending":
        name = _name(event, f"{person.name} changes spending")
        return [_life_event(year, name, event, _change_spending, person, event.amount_annual, event.change_pct)]

    if action == "add_account":
        name = _name(event, f"{person.name} opens a {event.account.kind} account")
        return [_life_event(year, name, event, _add_account, builder, event)]

    if action == "reserve_cash":
        name = _name(event, "Earmarked cash")
        return [_life_event(year, name, event, _reserve_cash, builder, person, event, name)]

    if action == "contribute":
        name = _name(event, f"{person.name} contributes {person.model.format_money(event.amount)}")
        return [_life_event(year, name, event, _contribute, builder, person, event.account, event.amount)]

    if action == "stop_contribution":
        name = _name(event, f"{person.name} stops contributing to {event.account}")
        return [_life_event(year, name, event, _stop_contribution, builder, person, event)]

    if action == "change_contribution":
        name = _name(event, f"{person.name} changes the contribution to {event.account}")
        return [_life_event(year, name, event, _change_contribution, builder, person, event)]

    if action == "disability":
        name = _name(event, f"{person.name} becomes disabled")
        return [_life_event(year, name, event, _disability, person)]

    if action == "refinance":
        rate = "the market rate" if event.rate_pct is None else f"{event.rate_pct:g}%"
        name = _name(event, f"{person.name} refinances at {rate}")
        return [_life_event(year, name, event, _refinance, builder, event)]

    if action == "renew_mortgage":
        name = _name(event, f"{person.name} renews the mortgage at {event.rate_pct:g}%")
        return [_life_event(year, name, event, _renew_mortgage, builder, event)]

    if action == "pay_mortgage_at_maturity":
        name = _name(event, f"{person.name} pays off the mortgage at maturity")
        return [_life_event(year, name, event, _pay_mortgage_at_maturity, builder, event)]

    if action == "prepay_mortgage":
        name = _name(event, f"{person.name} prepays the mortgage")
        return [_life_event(year, name, event, _prepay_mortgage, builder, person, event, stage=ACTION_STAGES[action])]

    if action == "heloc_draw":
        name = _name(
            event,
            f"{person.name} draws {person.model.format_money(event.amount)} on a home equity line",
        )
        return [_life_event(year, name, event, _heloc_draw, builder, event)]

    if action in ("draw_bridge", "repay_bridge"):
        name = _name(event, f"{person.name}: {action.replace('_', ' ')}")
        return [_life_event(year, name, event, _bridge_transaction, builder, event)]

    build = fragments.event_builder(action)
    if build is not None:
        life_events = list(build(FragmentEventContext(builder, event, year)) or ())
        if not life_events:  # applied at once: kept for the extractor with the build-time events
            builder.model.household_build_time_events.append({"event": event, "previous": {}})
        return life_events

    raise NotImplementedError(
        f"event action {action!r} is not supported by the builder (a country fragment's event needs a builder in "
        "its SpecFragment.event_builders)"
    )


# --- Event effects (called when the LifeEvent fires) ---------------------------------------------


def _marry(builder: "_Builder", head, spouse, marriage: Any) -> None:
    """Marry two people, unless one has died before the date or still has a living spouse."""
    for person in (head, spouse):
        married = person.spouse is not None and not person.spouse.is_deceased
        if person.is_deceased or married:
            why = "died" if person.is_deceased else f"is married to {person.spouse.name}"
            builder.model.event_log.add(
                Event(f"marriage of {head.name} and {spouse.name} skipped: {person.name} {why}")
            )
            return
    builder.marry(head, spouse, marriage)


def _retire(person) -> None:
    person.retirement_age = min(person.retirement_age, person.age)
    for job in person.jobs:
        if not job.retired:
            job.retire()
    person.retirement_triggered = True


def _change_job(builder: "_Builder", person, event: s.ChangeJobEvent) -> None:
    if person.is_deceased:
        return  # their jobs ended with them; a job started now would pay wages nobody receives
    if event.job is not None:
        job = builder.built.items[event.job]
        if event.salary_annual is not None:
            job.salary.base = event.salary_annual
        if event.stop and not job.retired:
            # Leaving is retiring from the job: unvested match forfeited, the end of its income logged.
            job.retire(message=f"{person.name} left {job.company}")
            if event.severance > 0:
                # Severance is wages: income tax and FICA.
                person.income.add_wages(ordinary_amount=event.severance, fica_wages=event.severance, origin=job)
                person.receive_cash(event.severance, source="severance")
    if event.new_job is not None:
        agent = builder.build_job(person, event.new_job)
        builder.deliver_item_blocks(event.new_job, agent)
        if event.new_job.id is not None:
            builder.built.items[event.new_job.id] = agent
            agent.spec_id = event.new_job.id
        builder.build_stock_compensation(agent, event.new_job)


def _spec_involves_countries(spec) -> int:
    """How many countries the spec's people live in, at the start or by a residency entry or a move event."""
    default = household_default(spec.meta)
    countries = {place.country for person in spec.people for place in residences(person, spec.meta)}
    for event in spec.events:
        if getattr(event, "action", None) == "move":
            countries.add(residence_country(event.country, fragments.region_values(event), default))
    return len(countries)


def _move_residence(builder: "_Builder", person, event: s.MoveEvent, place) -> None:
    """The start-of-month part of a move to another country: the mover's and the spouse's residence change now (the
    mover's ``new_spending`` waits for the move's steps, which run in the events stage). A move within the country
    the mover lives in is left to :func:`_move`."""
    from ..people.person import _as_jurisdiction

    destination = _as_jurisdiction(place)
    if destination.country == person.residence.country:
        return
    budget = builder.spending_budget(event.new_spending) if event.new_spending is not None else None
    person.move_residence(destination, new_spending=budget)
    spouse = person.spouse
    if spouse is not None and not spouse.is_deceased:
        spouse.move_residence(destination)


def _move(builder: "_Builder", person, event: s.MoveEvent, place) -> None:
    # ``place`` is the new residence (``_Builder.move_destination``): a U.S. state code, a Jurisdiction, or None.
    # ``Person.move`` runs a move between countries' rules; within a country only the residence changes.
    if place is not None:
        spouse = person.spouse
        budget = builder.spending_budget(event.new_spending) if event.new_spending is not None else None
        person.move(place, new_spending=budget)
        if spouse is not None:
            spouse.move(place)  # new_spending is the mover's budget; the spouse's own is converted


def _start_rental(builder: "_Builder", person, item: s.Rental) -> None:
    """Rent the event's rental. One dated after the renter's death is skipped, whoever survives them."""
    if person.is_deceased:
        what = item.id or item.name
        builder.model.event_log.add(Event(f"rental skipped: {person.name} died before renting {what}"))
        return
    rental = builder.build_rental(person, item)
    if item.id is not None:
        builder.built.items[item.id] = rental
        rental.spec_id = item.id


def _end_rental(builder: "_Builder", person, rental_id: str) -> None:
    """End a rental, whoever pays it: after a death it can be the heir's. One that has ended (with the renter's death),
    or never started, is skipped."""
    rental = builder.built.items.get(rental_id)
    apartments = builder.model.registries.apartments
    if rental is None or not any(apartments.unregister(p, rental) for p in builder.built.people.values()):
        builder.model.event_log.add(Event(f"rental end skipped: nobody rents {rental_id}"))
        return
    rental.remove()


def _buy_home(builder: "_Builder", person, event: s.BuyHomeEvent) -> None:
    """Buy the event's home. With ``cash_funding`` the down payment is sized from bank cash; when the bank can't
    cover the terms, a ``closing_shortfall`` event records the gap and the purchase closes on the
    required down payment through the household waterfall, like a purchase without ``cash_funding``.
    A purchase dated after the buyer's death is skipped, and so are later events on that home."""
    from ..housing.home import HomePurchase

    home, cash_funding = event.home, event.cash_funding
    if person.is_deceased:
        builder.model.event_log.add(
            Event(f"home purchase skipped: {person.name} died before closing on {home.id or home.name or 'a home'}")
        )
        if home.id is not None:
            builder.built.skipped_homes.add(home.id)
        return
    # (None: the mortgage's terms are too few, which building it below refuses.)
    paid = 0.0 if cash_funding is not None else down_payment(event, (builder.model.year, builder.model.month)) or 0.0
    purchase = HomePurchase(
        down_payment=paid, closing_cost_pct=event.closing_cost_pct, first_time_buyer=event.first_time_buyer
    )
    builder.deliver_item_blocks(event, purchase)
    if cash_funding is not None:
        from ..housing.closing import ClosingShortfall, cash_funded_down_payment, closing_transfer_tax
        from ..model import EventKind

        price = Decimal(str(home.purchase_price))
        purchase.cash_only = True
        try:
            down = cash_funded_down_payment(
                person,
                price=price,
                closing_costs=cash_funding.closing_costs,
                transfer_tax=closing_transfer_tax(
                    person,
                    home.purchase_price,
                    jurisdiction=getattr(home, "country", None),
                    currency=getattr(home, "currency", None),
                    purchase=purchase,
                    municipality=home.municipality,
                ),
                cash_floor=cash_funding.cash_floor,
                minimum_down_payment=cash_funding.minimum_down_payment,
                mortgage_limit=cash_funding.mortgage_limit,
                down_payment_fraction=_share(cash_funding.cash_pct),
                extra_down_payment=cash_funding.extra_down_payment,
            )
        except ClosingShortfall as gap:
            if gap.required is None:
                raise
            builder.model.event_log.add(
                Event(
                    EventKind.CLOSING_SHORTFALL,
                    person=person,
                    amount=float(gap.amount),
                    cause=f"purchase of {home.name or home.id or 'home'}",
                    required=float(gap.required),
                    available=float(gap.available or 0),
                )
            )
            down, purchase.cash_only = gap.required, False
        principal = price - down
        mortgage = (
            s.Mortgage(
                original_amount=float(principal),
                rate_pct=cash_funding.rate_pct,
                rate_compounding=cash_funding.rate_compounding,
                term_years=cash_funding.term_years,
                pmi=cash_funding.pmi,
                pmi_monthly=cash_funding.pmi_monthly,
            )
            if principal
            else None
        )
        home = home.model_copy(update={"mortgage": mortgage})
        purchase.down_payment = float(down)
        purchase.closing_cost_pct = float(100 * Decimal(str(cash_funding.closing_costs)) / price)
    agent = builder.build_home(person, home, purchase=purchase)
    builder.deliver_item_blocks(home, agent)
    if home.id is not None:
        builder.built.items[home.id] = agent
        agent.spec_id = home.id


def _never_bought(builder: "_Builder", home_id: str | None, action: str) -> bool:
    """Whether ``home_id`` names a home whose purchase was skipped; logs the skipped ``action``."""
    if home_id is None or home_id not in builder.built.skipped_homes:
        return False
    builder.model.event_log.add(Event(f"{action} skipped: {home_id} was never bought"))
    return True


def _sell_home(builder: "_Builder", home_id: str, selling_cost_pct: float | None, day: int | None) -> None:
    """Sell ``home_id`` on the scheduled day. A home that passed to a surviving spouse sells for them; a home
    whose owner died with no one to inherit left the books with the dissolved estate, so its sale is skipped
    (like the other dated events on a home with no living owner)."""
    if _never_bought(builder, home_id, "home sale"):
        return
    home = builder.built.items[home_id]
    if home.person.is_deceased:
        builder.model.event_log.add(
            Event(f"home sale skipped: {home_id} left the books with {home.person.name}'s dissolved estate")
        )
        return
    when = date(builder.model.year, builder.model.month, day or 1)
    home.sell(selling_cost_pct, when=when)


def _change_spending(person, amount_annual: float | None, change_pct: float | None) -> None:
    passed_to = getattr(person.spending, "passed_to", None)
    if passed_to is not None:
        # The person died and part of the budget became the spouse's (spending.survivor_pct): the event belonged to
        # the deceased's budget, which nobody spends any more, and never changes the spouse's.
        from ..model import Event

        person.model.event_log.add(
            Event(
                f"change_spending skipped: {person.name} died and the budget's survivor share passed to "
                f"{passed_to.name}"
            )
        )
        return
    if amount_annual is not None:
        person.spending.base = amount_annual
    else:
        person.spending.base *= 1 + cast(float, change_pct) / 100


def _add_account(builder: "_Builder", event: s.AddAccountEvent) -> None:
    person = builder.person(event.person)
    if person.is_deceased:
        builder.model.event_log.add(Event(f"new {event.account.kind} account skipped: {person.name} has died"))
        return
    agent = builder.build_account(person, builder.spec.person(event.person), event.account)
    builder.deliver_item_blocks(event.account, agent)
    if event.account.id is not None:
        builder.built.items[event.account.id] = agent
        agent.spec_id = event.account.id


def _reserve_cash(builder: "_Builder", person, event: s.ReserveCashEvent, name: str) -> None:
    """Earmark up to the requested amount from the funding bank.

    After the person's death the bank's current owner (the surviving spouse) funds the earmark; a
    bank nobody alive owns skips it. The amount is capped at the bank's balance and at the owner's
    spendable cash after the year's unpaid tax, so an optional earmark never leaves that tax to
    forced sales.
    """
    from decimal import ROUND_DOWN

    from ..account.bank import BankAccount
    from ..account.cash_reserve import CashReserve
    from ..model import EventKind, snap_money
    from ..policies import available_cash_after_tax

    bank = builder.built.items.get(event.bank)
    owner = getattr(bank, "owner", None)
    if (
        not isinstance(bank, BankAccount)
        or owner is None
        or owner.is_deceased
        or (owner is not person and not person.is_deceased)
    ):
        builder.model.event_log.add(Event(f"cash reserve skipped: {event.bank} has no living owner"))
        return
    after_tax = available_cash_after_tax(owner, refresh_ledger=True)
    available = snap_money(max(0.0, min(bank.balance, after_tax)))
    amount = float(Decimal(str(min(event.amount, available))).quantize(Decimal("0.01"), rounding=ROUND_DOWN))
    year, month, day = event.at.year, event.at.month, event.at.day
    if year is None or month is None or day is None:
        raise ValueError("reserve_cash needs an explicit calendar day")
    funded_on = date(year, month, day)
    details = {
        "date": funded_on.isoformat(),
        "requested": event.amount,
        "available": available,
        "tax_holdback": snap_money(max(0.0, owner.usable_bank_balance - after_tax)),
        "release_on": event.release_on.isoformat(),
    }
    if amount <= 0:
        builder.model.event_log.add(Event(EventKind.CASH_RESERVED, person=owner, amount=0.0, cause=name, **details))
        return
    reserve = CashReserve(
        owner,
        name=name,
        amount=amount,
        bank=bank,
        schedule=builder.event_schedule(),
        release_on=event.release_on,
        interest_pct=event.interest_pct,
        funded_on=funded_on,
    )
    builder.model.event_log.add(
        Event(EventKind.CASH_RESERVED, person=owner, amount=amount, account=reserve, cause=name, **details)
    )
    if event.id is not None:
        builder.built.items[event.id] = reserve
        reserve.spec_id = event.id


def _contribute(builder: "_Builder", person, account_id: str, amount: float) -> None:
    from ..charity.daf import DonorAdvisedFund
    from ..policies import contribute_once

    account = builder.built.items.get(account_id)
    if account is None:  # an account of somebody who died before opening it
        builder.model.event_log.add(Event(f"contribution skipped: {account_id} was never opened"))
        return
    if isinstance(account, DonorAdvisedFund):
        model, banks = builder.model, person.usable_bank_accounts
        if model.multi_currency:  # the amount is in the fund's currency, and the fund takes the donor's
            cash = sum(model.fx.convert(bank.balance, bank.currency, account.currency) for bank in banks)
            available = model.fx.convert(min(amount, cash), account.currency, person.currency)
        else:
            available = min(amount, sum(bank.balance for bank in banks))
        if available > 0:
            account.contribute(available)  # debits the bank itself
        return
    # Every other target goes through the policies' move: a contribution within a tax-advantaged
    # account's or 529's room, a brokerage lot, a fixed-income purchase or a bank transfer, each part
    # posted as a move between the household's own accounts rather than new money from outside.
    contribute_once(person, account, amount, cause=f"contribution to {account_id}")


def _elective_payroll(account) -> Any:
    """The payroll contribution of ``account``'s kind when its plans set a deferral election (a 401(k)), else None."""
    from ..account.rules import KindedAccount

    if not isinstance(account, KindedAccount) or account.kind is None:
        return None
    payroll = account.kind.payroll
    return payroll if payroll is not None and payroll.elective else None


def _stop_contribution(builder: "_Builder", person, event: s.StopContributionEvent) -> None:
    if person.is_deceased:
        return  # their contributions ended with them
    account = builder.built.items[event.account]
    person.remove_contribution_plan(account, bucket=event.bucket)
    payroll = _elective_payroll(account)
    if payroll is not None:
        for bucket in (event.bucket,) if event.bucket is not None else payroll.buckets:
            account.set_election(bucket, 0.0)
    builder.model.event_log.add(Event(f"{person.name} stopped contributing to {event.account}"))


def _change_contribution(builder: "_Builder", person, event: s.ChangeContributionEvent) -> None:
    from ..policies import MAX, ContributionPlan

    if person.is_deceased:
        return  # the account is the heir's now, and nobody contributes for the deceased
    account = builder.built.items[event.account]
    payroll = _elective_payroll(account)
    elective = payroll is not None
    bucket = (event.bucket or payroll.buckets[0]) if payroll is not None else None
    amount = MAX if event.max_out else event.amount_annual
    source = getattr(event, "source", None)
    plan = next(
        (
            p
            for p in person.contribution_plans
            if p.account is account and (not elective or p.bucket == bucket) and (source is None or p.source == source)
        ),
        None,
    )
    if plan is None:
        plan = ContributionPlan(
            account,
            amount_annual=amount,
            pct_of_pay=event.pay_pct,
            source=source or ("payroll" if elective else "bank"),
            bucket=bucket,
        )
        person.add_contribution_plan(plan)
    elif event.pay_pct is not None:
        plan.set_rate(event.pay_pct)
    else:
        plan.set_amount(amount)
    builder.model.event_log.add(Event(f"{person.name} changed the contribution to {event.account}"))


def _refinance(builder: "_Builder", event: s.RefinanceEvent) -> None:
    from ..housing.home import Home

    if _never_bought(builder, event.debt, "refinance"):
        return
    target = builder.built.items[event.debt]
    loan = target.mortgage if isinstance(target, Home) else target
    if loan is None or loan.principal <= 0:
        builder.model.event_log.add(Event(f"refinance skipped: {event.debt} has no balance"))
        return
    kwargs: dict[str, Any] = {
        "term_months": event.term_months,
        "term_years": event.term_years,
        "costs": event.costs,
        "finance_costs": event.finance_costs,
        "cash_out": event.cash_out,
    }
    if isinstance(target, Home):
        kwargs["cash_out_for_improvements"] = event.cash_out_for_improvements
        kwargs["rate_compounding"] = event.rate_compounding
        kwargs["pmi"] = event.pmi
        kwargs["upfront_insurance"] = event.upfront_insurance
        kwargs["upfront_insurance_kind"] = event.upfront_insurance_kind
    rate_pct = event.rate_pct
    if rate_pct is None:
        # The validator allows no rate only for a mortgage: the market rate in force this month, as quoted.
        model = builder.model
        rate_pct = round(model.economy.mortgage_rate(model.year, model.month, currency=target.currency), 3)
    loan.refinance(rate_pct, **kwargs)


def _renew_mortgage(builder: "_Builder", event: s.MortgageRenewalEvent) -> None:
    if _never_bought(builder, event.home, "mortgage renewal"):
        return
    home = builder.built.items.get(event.home)
    if home is None:
        raise ValueError(f"Home {event.home!r} must exist before its mortgage can be renewed")
    if home.sold or home.mortgage is None or home.mortgage.principal <= 0:
        builder.model.event_log.add(Event(f"mortgage renewal skipped: {event.home} has no outstanding mortgage"))
        return
    from .builder import prepayment_privilege

    new_terms = event.prepayment_privilege
    privilege = (
        prepayment_privilege(
            new_terms, as_of=scheduled_date(event, day_required=False), default_basis=home.mortgage.principal
        )
        if isinstance(new_terms, s.MortgagePrepaymentPrivilege)
        else new_terms
    )
    home.mortgage.renew(
        rate_pct=event.rate_pct,
        rate_compounding=event.rate_compounding,
        amortization_months=event.amortization_months,
        prepayment_privilege=privilege,
    )


def _pay_mortgage_at_maturity(builder: "_Builder", event: s.MortgageMaturityEvent) -> None:
    from ..housing.home import Home

    home = builder.built.items.get(event.home)
    if not isinstance(home, Home) or home.sold or home.person.is_deceased or home.mortgage is None:
        builder.model.event_log.add(Event(f"mortgage payoff skipped: {event.home} has no active homeowner mortgage"))
        return
    when = scheduled_date(event)
    bridge = _owned_bridge(builder, home.person, event.bridge) if event.bridge is not None else None
    home.mortgage.pay_at_maturity(when, interest_due=event.interest_due, cash_floor=event.cash_floor, bridge=bridge)


def _share(percent: float) -> Decimal:
    """``percent`` as a part of one, in decimal: 33.3 is exactly 0.333."""
    return Decimal(str(percent)) / 100


def _prepay_mortgage(builder: "_Builder", person, event: s.MortgagePrepaymentEvent) -> None:
    """Prepay from the home's current living owner (the surviving spouse after the borrower's death),
    with that owner's cash and tax holdback; a sold home, a paid-off mortgage or a home nobody alive
    owns skips the prepayment."""
    from ..housing.home import Home

    if _never_bought(builder, event.home, "mortgage prepayment"):
        return
    home = builder.built.items.get(event.home)
    if not isinstance(home, Home) or home.sold or home.person.is_deceased or home.mortgage is None:
        builder.model.event_log.add(
            Event(f"mortgage prepayment skipped: {event.home} has no active homeowner mortgage")
        )
        return
    if home.person is not person and not person.is_deceased:
        raise ValueError("A mortgage prepayment needs an existing mortgage on the borrower's home")
    when = scheduled_date(event)
    home.mortgage.prepay_surplus(when, cash_fraction=float(_share(event.cash_pct)), cash_floor=event.cash_floor)


def _heloc_draw(builder: "_Builder", event: s.HelocDrawEvent) -> None:
    builder.built.items[event.heloc].draw(event.amount, for_improvements=event.for_improvements)


def _owned_bridge(builder: "_Builder", person, bridge_id: str):
    from ..debt.bridge import DatedBridgeLine

    line = builder.built.items.get(bridge_id)
    if not isinstance(line, DatedBridgeLine) or line.person is not person:
        raise ValueError("The borrower must own the approved bridge line")
    return line


def _bridge_transaction(builder: "_Builder", event: s.DrawBridgeEvent | s.RepayBridgeEvent) -> None:
    from ..debt.bridge import DatedBridgeLine

    line = builder.built.items.get(event.bridge)
    if not isinstance(line, DatedBridgeLine) or line.home.sold or line.person.is_deceased:
        builder.model.event_log.add(Event(f"bridge transaction skipped: {event.bridge} has no active borrower"))
        return
    when = scheduled_date(event)
    if isinstance(event, s.DrawBridgeEvent):
        line.draw(event.amount, when=when)
    else:
        line.repay(when, cash_floor=event.cash_floor)


def _disability(person) -> None:
    from ..insurance.coverage import DisabilityCoverage

    coverages = [policy.coverage for policy in person.model.registries.general_insurance_policies.get_items(person)]
    monthly_pay = sum(job.salary.base for job in person.jobs if not job.retired) / 12
    for coverage in coverages:
        if isinstance(coverage, DisabilityCoverage):
            coverage.open_claim(monthly_pay)
    for job in person.jobs:
        if not job.retired:
            job.retire()
    person.model.event_log.add(Event(f"{person.name} became disabled and stopped working"))
