# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The validator checks of the first-home plans (features ``fhsa`` and ``hbp``), which run
among the neutral checks (the CA fragment's ``SpecFragment.check_points``: :func:`check_first_home`):

* ``first_home_field_misplaced`` (an error): a field of ``accounts[].canada`` on an account it does not belong to, or, telling of
  the years before the run, on one opened in it;
* ``first_home_field_repeated`` (an error): one person's history under a plan on two accounts, of which one is read;
* ``fhsa_opened_before_plan``, ``hbp_balance_above_limit``, ``hbp_withdrawn_below_balance``,
  ``hbp_from_spouse_above_balance`` and ``last_lived_in_own_home_in_the_future`` (errors): a value of those fields that cannot be;
* ``fhsa_room_above_limit`` (an error): more ``opening_room``, or a larger ``carry_forward``, than the law can give an FHSA;
* ``fhsa_history_not_given`` (an error): an FHSA with a balance that does not say when it was opened;
* ``fhsa_contributed_above_limits`` (a warning): more ``contributed`` than the limits of the years since then allow;
* ``fhsa_cannot_open`` (an error): an FHSA opened in the run by somebody who may not open one;
* ``first_home_withdrawal_not_qualifying`` (an error): an ``hbp_withdrawal``, or an ``fhsa_withdrawal`` that names a
  home, by somebody who is not a first-time buyer, or for a home that is not bought in time, is not in Canada or is their
  spouse's alone;
* ``first_home_money_after_closing`` (a warning): one that comes after the purchase, whose cash cannot pay for it;
* ``hbp_limit_exceeded`` (a warning): more than the plan's limit, whose rest is a taxable withdrawal;
* ``first_time_buyer_not_given`` and ``first_time_buyer_contradicted`` (warnings): the land transfer tax refund, which
  the purchase has to ask for, beside a first-home withdrawal, or beside an earlier home.

The tests of a first-time buyer are the run's (:mod:`~life_model.countries.ca.first_home`), on the homes the spec
gives: those owned at the start, bought and sold by events, and ``last_lived_in_own_home``.
"""

from collections.abc import Iterator
from typing import Any

from .first_home import (
    HALF_CENT,
    Owned,
    cannot_be_for,
    cannot_open,
    from_the_marriage,
    month_number,
    owned_recently,
    purchase_in_time,
)

__all__ = ["check_first_home"]

CA = "CA"
_FHSA_FIELDS = (
    "opened",
    "contributed",
    "transferred_from_rrsp",
    "undeducted",
    "above_limits",
    "above_limits_transferred",
    "above_limits_withdrawn",
    "carry_forward",
    "restored_room",
    "first_qualifying_withdrawal",
)
_HBP_FIELDS = ("hbp_first_withdrawal", "hbp_balance", "hbp_withdrawn", "hbp_from_spouse")
_PLAN_EVENTS = ("hbp_withdrawal", "fhsa_withdrawal")


def _involved(spec) -> bool:
    from ...spec import schema as s

    accounts = [account for person in spec.people for account in person.accounts]
    accounts += [event.account for event in spec.events if isinstance(event, s.AddAccountEvent)]
    if any(getattr(one, "kind", None) == "fhsa" or getattr(one, "canada", None) is not None for one in accounts):
        return True
    return any(event.action in _PLAN_EVENTS or isinstance(event, s.BuyHomeEvent) for event in spec.events)


def check_first_home(checker: Any) -> None:
    """Record the findings on the first-home plans of the validator's ``checker``, by the first year's values."""
    from .validate import first_law

    if not _involved(checker.spec):
        return
    first = first_law(checker.config)
    law = None if first is None else first.accounts
    if law is not None and law.fhsa is not None and law.hbp is not None:
        checker.findings.extend(_Checks(checker, law).findings())


class _Checks:
    """The spec's homes, marriages and dated events, and the findings on them."""

    def __init__(self, checker: Any, law: Any):
        from ...spec import schema as s
        from ...spec.builder import _sorted

        spec = checker.spec
        self.spec, self.law, self.checker = spec, law, checker
        by_id = self.by_id = {event.id: event for event in spec.events if event.id is not None}
        sorted_events = {id(event): k for k, event in enumerate(_sorted(spec.events))}
        self.positions = [sorted_events[id(event)] for event in spec.events]
        #: The month each event fires in, by its index (None: unknown).
        self.months = [self._month(event, by_id) for event in spec.events]
        self.start = month_number(self.checker.start, self.checker.start_month)
        self.people = {person.id: person for person in spec.people}
        #: Each person's spouse and the month they married (None: before the run).
        self.spouses: dict[str, tuple[str, int | None]] = {}
        #: The same for each marriage a person has, in order, and the month each death event is in.
        self.marriages: dict[str, list[tuple[str, int | None]]] = {}
        self.died = {
            event.person: month
            for event, month in zip(spec.events, self.months, strict=True)
            if event.action == "die" and month is not None
        }
        for marriage in spec.relationships.marriages:
            since = None if marriage.year is None or marriage.year <= self.checker.start else marriage.year
            self._marry(*marriage.spouses, None if since is None else month_number(since, 1))
        for event, month in zip(spec.events, self.months, strict=True):
            if isinstance(event, s.MarryEvent):
                self._marry(event.person, event.spouse, month)
        #: ``home id -> (event index, month, buyer, home)`` of each purchase: by an event, or before the run (no index) for a
        #: home whose month is known.
        self.bought: dict[str, tuple[int | None, int | None, str, Any]] = {
            home.id: (None, since, person.id, home)
            for person in spec.people
            for home, since in self._held_at_the_start(person)
            if home.id is not None and since is not None
        }
        self.bought |= {
            event.home.id: (i, self.months[i], event.person, event.home)
            for i, event in enumerate(spec.events)
            if isinstance(event, s.BuyHomeEvent) and event.home.id is not None
        }

    def _month(self, event: Any, by_id: dict) -> int | None:
        year = self.checker.resolve(event.at, event.person, by_id)
        if year is None:
            return None
        month = self.checker.event_month(event, by_id)
        if month is None:
            month = self.checker.start_month if year == self.checker.start else 1
        return month_number(year, month)

    def _marry(self, one: str, other: str, since: int | None) -> None:
        self.spouses[one], self.spouses[other] = (other, since), (one, since)
        for who in (one, other):
            self.marriages.setdefault(who, []).append(self.spouses[who])

    def findings(self) -> Iterator:
        yield from self._accounts()
        for i, event in enumerate(self.spec.events):
            if event.action in _PLAN_EVENTS and event.home is not None:
                yield from self._withdrawal(i, event)
        yield from self._limits()
        yield from self._refunds()

    # --- the homes --------------------------------------------------------------------------------

    def _held_at_the_start(self, person: Any) -> Iterator[tuple[Any, int | None]]:
        """The homes in ``person``'s ``housing``, with the month each was bought in (None: not said)."""
        from ...spec import schema as s

        block = self.spec.canada
        bought = {one.home: one.month for one in (block.home_purchases or ())} if block is not None else {}
        for home in person.housing:
            if isinstance(home, s.Home):
                since = None if home.purchase_year is None else month_number(home.purchase_year, 1)
                if home.id in bought:
                    since = month_number(*map(int, bought[home.id].split("-")))
                yield home, since

    def _homes_of(self, owner: str, own: bool) -> Iterator[Owned]:
        from ...spec import schema as s

        homes = list(self._held_at_the_start(self.people[owner])) if owner in self.people else []
        homes += [
            (event.home, month)
            for event, month in zip(self.spec.events, self.months, strict=True)
            if isinstance(event, s.BuyHomeEvent) and event.person == owner and month is not None
        ]
        for home, since in homes:
            sales = [
                month
                for event, month in zip(self.spec.events, self.months, strict=True)
                if event.action == "sell_home" and home.id is not None and event.home == home.id
            ]
            yield Owned(since, sales[0] if sales else None, own or bool(getattr(home, "joint", False)))
        for account in self.people[owner].accounts if owner in self.people else ():
            last = getattr(getattr(account, "canada", None), "last_lived_in_own_home", None)
            if last is not None:
                yield Owned(None, month_number(last, 12), own)

    def homes(self, who: str, now: int | None = None) -> list[Owned]:
        """The homes ``who`` and their spouse have in the spec, as :func:`~life_model.countries.ca.first_home.owned_homes`
        has them in a run in the month ``now``: of a spouse who died before it, the joint ones and those that passed on, and
        of somebody they marry after it, none. Without ``now``, all those of the last spouse."""
        found = list(self._homes_of(who, True))
        marriages = self.marriages.get(who, [])
        for spouse, married in marriages if now is not None else marriages[-1:]:
            if now is not None and married is not None and married > now:
                continue
            died = self.died.get(spouse)
            late = now is not None and died is not None and died < now
            for home in from_the_marriage(self._homes_of(spouse, False), married):
                if not late or home.own or home.until is None or home.until > died:
                    found.append(home)
        return found

    # --- the checks -------------------------------------------------------------------------------

    def _accounts(self) -> Iterator:
        from ...spec import schema as s
        from ...spec.validate import ERROR, Finding

        def of_canada(account: Any) -> bool:
            return isinstance(account, s.RegisteredAccount) and account.country == CA

        places = [
            (f"people[{i}].accounts[{k}]", person, account, self.start)
            for i, person in enumerate(self.spec.people)
            for k, account in enumerate(person.accounts)
        ]
        places += [
            (f"events[{i}].account", self.people[event.person], event.account, self.months[i])
            for i, event in enumerate(self.spec.events)
            if isinstance(event, s.AddAccountEvent) and event.person in self.people
        ]
        opened: set[str] = {
            person.id
            for _, person, account, _ in places
            if of_canada(account) and account.canada is not None and account.canada.opened is not None
        }
        yield from self._repeated(places)
        yield from self._rooms([place for place in places if of_canada(place[2]) and place[2].kind == "fhsa"])
        for path, person, account, month in places:
            if not isinstance(account, s.RegisteredAccount):
                continue
            block = account.canada
            if block is not None:
                yield from self._misplaced(path, person, account, block)
                yield from self._cannot_be(path, person, block)
                yield from self._above_the_limits(path, person, block)
            if not of_canada(account) or account.kind != "fhsa" or person.id in opened:
                continue
            opened.add(person.id)
            if account.balance:
                yield Finding(
                    ERROR,
                    path,
                    f"{person.name}'s FHSA has a balance, but not when it was opened and what went into it: the limits, the "
                    "deduction and the closing year depend on them.",
                    f"give {path}.canada.opened, contributed and undeducted, and opening_room, from the CRA's My Account "
                    "(on the person's first fhsa account)."
                    if path.startswith("people[")
                    else "hold the account at the start of the run (people[].accounts), with canada.opened, contributed and "
                    "undeducted, and opening_room, from the CRA's My Account.",
                    "fhsa_history_not_given",
                )
            elif month is not None and (why := self._cannot_open(person, month)) is not None:
                yield Finding(
                    ERROR,
                    path,
                    f"{person.name} cannot open an FHSA: {why}.",
                    "remove the account, or hold it at the start with canada.opened when it was opened before the run.",
                    "fhsa_cannot_open",
                )

    def _cannot_open(self, person: Any, month: int) -> str | None:
        year, of_year = divmod(month, 12)
        born = person.birth
        birth = tuple(int(part) for part in born.split("-")[:2]) if born else (self.checker.start - person.age, 1)
        owned = owned_recently(
            self.homes(person.id, month), year, of_year + 1, self.law.fhsa, own_only=False, grace=False
        )
        # Living elsewhere is the cross_border feature's to refuse.
        return cannot_open((month - month_number(*birth)) // 12, year - birth[0], True, owned, self.law.fhsa)

    def _above_the_limits(self, path: str, person: Any, block: Any) -> Iterator:
        """A year's limit and what carries into the next make no more than the annual limit for each year since the opening."""
        from ...spec.validate import WARNING, Finding

        if block.opened is None:
            return
        last = self.checker.start - (self.checker.start_month == 1)
        most = self.law.fhsa.annual_limit * max(0, last - block.opened + 1)
        if block.contributed > most + HALF_CENT:
            yield Finding(
                WARNING,
                f"{path}.canada.contributed",
                f"{block.contributed:,.0f} is more than the limits from {block.opened} to {last} allow {person.name}'s FHSAs "
                f"({most:,.0f}): it is taken as deducted already, but for undeducted and the excess of a negative "
                "opening_room.",
                "give what was above the limits as canada.above_limits, not in contributed.",
                "fhsa_contributed_above_limits",
            )

    @staticmethod
    def _repeated(places: list) -> Iterator:
        """A person's history under each plan is read from one of their accounts."""
        from ...spec.validate import ERROR, Finding

        first: dict[tuple[str, str], str] = {}
        for path, person, account, _ in places:
            for name, plan in (("opened", "FHSAs"), ("hbp_first_withdrawal", "Home Buyers' Plan")):
                if getattr(getattr(account, "canada", None), name, None) is None:
                    continue
                before = first.setdefault((person.id, name), path)
                if before != path:
                    yield Finding(
                        ERROR,
                        f"{path}.canada",
                        f"what {person.name} had under the {plan} is on {before} too, and only one is read.",
                        f"give the whole of it once, on {before}: the fields are the person's, not the account's.",
                        "first_home_field_repeated",
                    )

    def _rooms(self, places: list) -> Iterator:
        """The participation room of the first year (s.146.6(1); CRA, "Participating in your FHSAs"): the annual limit and, after
        the year of the opening, what carried forward, at most ``carry_forward_max``; inside what ``contributed`` left of the
        lifetime limit; and what taxable withdrawals gave back. The carryforward of the deduction limit has the same maximum."""
        from ...spec.validate import ERROR, Finding

        law = self.law.fhsa
        histories = {person.id: block for _, person, account, _ in places if (block := account.canada) and block.opened}
        for path, person, account, month in places:
            block = histories.get(person.id)
            if path.startswith("events[") and block is not None:
                continue  # the room is there already (``opening_room_not_used``)
            year = self.checker.start if month is None else month // 12
            used, restored = (0.0, 0.0) if block is None else (block.contributed, block.restored_room)
            carried = law.carry_forward_max if block is not None and block.opened < year else 0.0
            most = max(0.0, min(law.annual_limit + carried, law.lifetime_limit - used)) + restored
            said = [] if account.opening_room is None else [("opening_room", account.opening_room, most, "FHSA room")]
            if account.canada is not None and account.canada.carry_forward is not None:
                said.append(("canada.carry_forward", account.canada.carry_forward, carried, "FHSA carryforward"))
            for name, figure, limit, what in said:
                if figure <= limit + HALF_CENT:
                    continue
                yield Finding(
                    ERROR,
                    f"{path}.{name}",
                    f"{person.name}'s {what} cannot be {figure:,.0f} in {year}: {limit:,.0f} is the most. The room is "
                    f"{law.annual_limit:,.0f} in the year the first FHSA is opened, and in a later one up to "
                    f"{law.carry_forward_max:,.0f} more that was not used before, inside the lifetime limit of "
                    f"{law.lifetime_limit:,.0f}.",
                    f"give the participation room for {year} (the notice of assessment, or the CRA's My Account), not the lifetime "
                    "limit. For an FHSA from before the run also give canada.opened and canada.contributed.",
                    "fhsa_room_above_limit",
                )

    def _cannot_be(self, path: str, person: Any, block: Any) -> Iterator:
        """The values of the first-home fields that no person can have."""
        from ...spec.validate import ERROR, Finding

        def refuse(name: str, message: str, fix: str, code: str) -> Any:
            return Finding(ERROR, f"{path}.canada.{name}", message, fix, code)

        name, most, first = person.name, self.law.hbp.withdrawal_limit, self.law.fhsa.first_opening_year
        owed, withdrawn, lived = block.hbp_balance, block.hbp_withdrawn, block.last_lived_in_own_home
        if block.opened is not None and block.opened < first:
            yield refuse(
                "opened",
                f"{name} cannot have opened an FHSA in {block.opened}: the first were opened in {first}.",
                "give the year the person opened their first FHSA.",
                "fhsa_opened_before_plan",
            )
        if owed - block.hbp_from_spouse > most + HALF_CENT:
            yield refuse(
                "hbp_balance",
                f"{name} cannot owe {owed:,.0f} to the Home Buyers' Plan: a person can withdraw {most:,.0f}.",
                "give what is still to be repaid, from the notice of assessment, and the part that a spouse who died left as "
                "hbp_from_spouse.",
                "hbp_balance_above_limit",
            )
        if block.hbp_from_spouse > owed + HALF_CENT:
            yield refuse(
                "hbp_from_spouse",
                f"{block.hbp_from_spouse:,.0f} left by a spouse is more than the {owed:,.0f} still to be repaid in all.",
                "give the part of hbp_balance that the spouse left, at most the whole of it.",
                "hbp_from_spouse_above_balance",
            )
        if withdrawn is not None and withdrawn < owed - HALF_CENT:
            yield refuse(
                "hbp_withdrawn",
                f"{withdrawn:,.0f} withdrawn under the Home Buyers' Plan is less than the {owed:,.0f} still to be repaid.",
                "give what was withdrawn in all, or leave hbp_withdrawn out when nothing was repaid early.",
                "hbp_withdrawn_below_balance",
            )
        if lived is not None and lived > self.checker.start:
            yield refuse(
                "last_lived_in_own_home",
                f"{name} cannot have last lived in a sold home in {lived}, after the run starts.",
                "give the last year they lived in a home sold before the run; one sold in the run is known from its event.",
                "last_lived_in_own_home_in_the_future",
            )

    def _closed(self, person: Any, block: Any) -> bool:
        """Whether the FHSAs that ``block`` tells of had to close before the run."""
        if block.opened is None:
            return False
        law, born = self.law.fhsa, person.birth
        birth_year = int(born.split("-")[0]) if born else self.checker.start - person.age
        ends = [block.opened + law.maximum_participation_years, birth_year + law.closing_age]
        if block.first_qualifying_withdrawal is not None:
            ends.append(block.first_qualifying_withdrawal + law.closing_years_after_withdrawal)
        return min(ends) < self.checker.start

    def _misplaced(self, path: str, person: Any, account: Any, block: Any) -> Iterator:
        from ...spec.validate import ERROR, Finding

        fields = (*_FHSA_FIELDS, *_HBP_FIELDS, "last_lived_in_own_home")
        if path.startswith("events["):
            if given := [name for name in fields if getattr(block, name)]:
                yield Finding(
                    ERROR,
                    f"{path}.canada",
                    f"the account is opened in the run, and its {', '.join(given)} would tell of the years before.",
                    f"give what {person.name} had before the run on an account held at the start (people[].accounts), which "
                    "can have a balance of 0.",
                    "first_home_field_misplaced",
                )
            return
        belongs = {"fhsa": _FHSA_FIELDS, "rrsp": _HBP_FIELDS, "spousal_rrsp": _HBP_FIELDS, "rrif": _HBP_FIELDS}
        mine = belongs.get(account.kind, ()) if account.country == CA else ()
        if mine is _HBP_FIELDS and self._closed(person, block):
            mine = (*_HBP_FIELDS, *_FHSA_FIELDS)
        wrong = [name for name in (*_FHSA_FIELDS, *_HBP_FIELDS) if getattr(block, name) and name not in mine]
        incomplete = []
        if not wrong and block.opened is None:
            incomplete += [f"{name} without opened" for name in _FHSA_FIELDS if getattr(block, name)]
        if not wrong and (block.hbp_first_withdrawal is None) != (not block.hbp_balance):
            incomplete.append("one of hbp_first_withdrawal and hbp_balance without the other")
        if block.transferred_from_rrsp + block.undeducted > block.contributed + HALF_CENT:
            incomplete.append("contributed that is less than transferred_from_rrsp and undeducted together")
        if max(block.above_limits_transferred, block.above_limits_withdrawn) > (block.above_limits or 0) + HALF_CENT:
            incomplete.append("above_limits that is less than the part of it transferred or withdrawn")
        start = self.checker.start
        incomplete += [
            f"a {name} that is not before the run"
            for name in ("opened", "first_qualifying_withdrawal", "hbp_first_withdrawal")
            if (year := getattr(block, name)) is not None and year > start
        ]
        for what in [f"{', '.join(wrong)} on a {account.kind} account"] if wrong else incomplete:
            yield Finding(
                ERROR,
                f"{path}.canada",
                f"the account's Canadian fields have {what}.",
                "the fhsa fields go together on an fhsa account (on the rrsp or rrif it became, once the FHSAs had to close), "
                "the hbp fields on an rrsp, spousal_rrsp or rrif account.",
                "first_home_field_misplaced",
            )

    def _withdrawal(self, i: int, event: Any) -> Iterator:
        from ...spec.validate import ERROR, WARNING, Finding

        month = self.months[i]
        if month is None or event.person not in self.people:
            return
        hbp = event.action == "hbp_withdrawal"
        law = self.law.hbp if hbp else self.law.fhsa
        year, of_year = divmod(month, 12)
        now = (year, of_year + 1)
        name = self.people[event.person].name
        reason = None
        if owned_recently(self.homes(event.person, month), *now, law, own_only=not hbp, grace=True):
            reason = f"{name} lived in an owned home this year or in the {law.first_home_years} years before"
        purchase = self.bought.get(event.home)
        if purchase is None or purchase[2] not in (event.person, self.spouses.get(event.person, (None, None))[0]):
            reason = f"no buy_home event of {name} or their spouse buys {event.home!r}"
        elif (why := self._cannot_be_for(event.person, purchase)) is not None:
            reason = why
        elif purchase[1] is not None:
            bought_year, bought_month = divmod(purchase[1], 12)
            if not purchase_in_time(now, (bought_year, bought_month + 1), law):
                reason = (
                    f"{event.home!r} is not bought in time: from {law.first_home_grace_days} days before the withdrawal to the "
                    f"end of September of the next year"
                )
        if reason is not None:
            yield Finding(
                ERROR,
                f"events[{i}]",
                f"the {event.action} does not qualify: {reason}.",
                "date the withdrawal and the purchase in time, or withdraw it as taxable income."
                if hbp
                else "date the withdrawal and the purchase in time, or leave out home (the withdrawal is then taxable).",
                "first_home_withdrawal_not_qualifying",
            )
        elif (
            purchase is not None
            and purchase[1] is not None
            and (purchase[0] is None or self._order(i) > self._order(purchase[0]))
        ):
            yield Finding(
                WARNING,
                f"events[{i}]",
                f"the {event.action} comes after the purchase of {event.home!r}, so its cash does not pay for the home.",
                "date it before the buy_home event: an earlier month, or an earlier at.day.",
                "first_home_money_after_closing",
            )

    def _cannot_be_for(self, who: str, purchase: tuple) -> str | None:
        """Why the home of ``purchase`` does not qualify for ``who``, wherever and whenever it is bought (None: it does)."""
        _, month, buyer, home = purchase
        places = self.checker.residences(self.people[buyer])
        lived = [place.country for place in places if month is None or place.month <= month]
        married = self.spouses.get(who, (None, None))[1]
        joint = home.joint and (married is None or month is None or married <= month)
        return cannot_be_for(home.country or (lived or [places[0].country])[-1], buyer == who or joint)

    def _order(self, i: int) -> tuple:
        """Where event ``i`` fires among the events, as the validator orders them (the spec's list order does not count)."""
        return self.checker.firing_order(self.spec.events[i], self.by_id, self.positions[i]) or ()

    def _limits(self) -> Iterator:
        from ...spec.validate import WARNING, Finding

        taken: dict[str, float] = {}
        for i, event in enumerate(self.spec.events):
            if event.action != "hbp_withdrawal":
                continue
            before = taken.get(event.person, 0.0)
            taken[event.person] = before + float(event.amount)
            if before <= self.law.hbp.withdrawal_limit < taken[event.person]:
                yield Finding(
                    WARNING,
                    f"events[{i}].amount",
                    f"a person can withdraw {self.law.hbp.withdrawal_limit:,.0f} under the Home Buyers' Plan; the rest is a "
                    "taxable withdrawal.",
                    "lower the amount. (A second participation, once the first is repaid, has a limit of its own.)",
                    "hbp_limit_exceeded",
                )

    def _refunds(self) -> Iterator:
        from ...spec import schema as s
        from ...spec.validate import WARNING, Finding

        plans = {event.home for event in self.spec.events if event.action in _PLAN_EVENTS and event.home is not None}
        for i, event in enumerate(self.spec.events):
            if not isinstance(event, s.BuyHomeEvent) or event.person not in self.people:
                continue
            said = getattr(event.canada, "first_time_buyer", None)
            path = f"events[{i}].canada.first_time_buyer"
            if said is None and event.home.id is not None and event.home.id in plans:
                yield Finding(
                    WARNING,
                    path,
                    "a first-home withdrawal pays for this home, but the purchase does not say whether the buyer gets the "
                    "land transfer tax refund, so none is taken. Its test is another: never to have owned a home anywhere.",
                    "give canada.first_time_buyer: true or false.",
                    "first_time_buyer_not_given",
                )
            month = self.months[i]
            before = [
                one
                for one in self.homes(event.person)
                if month is not None and (one.since is None or one.since < month)
            ]
            if said and before:
                yield Finding(
                    WARNING,
                    path,
                    "the purchase asks for the first-time buyer's land transfer tax refund, but the buyer or their spouse "
                    "owned a home before.",
                    "set canada.first_time_buyer to false: the refund is for somebody who never owned a home.",
                    "first_time_buyer_contradicted",
                )
