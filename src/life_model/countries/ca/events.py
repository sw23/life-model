# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The builders of the Canadian spec events (the CA fragment's ``SpecFragment.event_builders``).

Each turns its event into the engine event that carries it out in the event's month, from a
:class:`~life_model.spec.events.FragmentEventContext`:

* ``convert_rrsp_to_rrif`` (:func:`convert_to_rrif`);
* ``hbp_withdrawal`` (:func:`hbp_withdraw`) and ``fhsa_withdrawal`` (:func:`fhsa_withdraw`): the money for a first
  home. The validator refuses one that does not qualify; when the run finds that one does not (a home bought
  meanwhile), it is an ordinary taxable withdrawal and the event log says why;
* ``fhsa_transfer`` (:func:`fhsa_transfer`): an FHSA to an RRSP, a RRIF or another FHSA, or an RRSP to an FHSA.

The money of a withdrawal is in the bank when the event is over, so one that pays for a home comes before the
``buy_home`` event: in an earlier month, or on an earlier ``at.day`` (the order of the spec's list does not count).
"""

from typing import Any

from ...ledger import FlowKind
from ...model import Event
from .accounts import convert, taxable_withdrawal
from .facts import year_law
from .fhsa import FHSARoom, fhsa_state
from .first_home import cannot_be_for, owned_homes, owned_recently, purchase_in_time

__all__ = [
    "EVENT_BUILDERS",
    "build_convert_rrsp_to_rrif",
    "build_fhsa_transfer",
    "build_fhsa_withdrawal",
    "build_hbp_withdrawal",
]


_RRSP_KINDS = ("rrsp", "spousal_rrsp")


def build_convert_rrsp_to_rrif(context: Any) -> list:
    """The ``convert_rrsp_to_rrif`` event: :func:`convert_to_rrif` in the event's month."""
    name = f"{context.person.name} converts an RRSP to a RRIF"
    return [context.life_event(name, convert_to_rrif, context)]


def convert_to_rrif(context: Any) -> None:
    """Convert the RRSPs the event names to RRIFs: its ``account`` (``context.item``), else every ``rrsp`` and
    ``spousal_rrsp`` account of the person. The minimum withdrawals start the next year. An account already converted
    (at the conversion age) stays as it is."""
    named = context.event.account
    if named is None:
        accounts = list(context.model.registries.registered_accounts.get_items(context.person))
    else:
        accounts = [context.item(named)] if named in context.model.household.items else []
        if not accounts:
            _log(context, f"{context.event.action} skipped: {context.person.name} has not opened {named} yet")
    for account in accounts:
        if account.kind.country == "CA" and account.kind.code in _RRSP_KINDS:
            convert(account, "rrif")


def build_hbp_withdrawal(context: Any) -> list:
    """The ``hbp_withdrawal`` event: :func:`hbp_withdraw` in the event's month."""
    name = f"{context.person.name} withdraws from an RRSP under the Home Buyers' Plan"
    return [context.life_event(name, hbp_withdraw, context)]


def hbp_withdraw(context: Any) -> None:
    """Withdraw the event's ``amount`` from its RRSP ``account`` (``context.item``) under the Home Buyers' Plan
    (:class:`~life_model.countries.ca.hbp.HomeBuyersPlan`). What is above the person's limit, or does not qualify, is a
    taxable withdrawal."""
    person, account = context.person, _held(context, context.event.account)
    if account is None:
        return
    model = context.model
    plan = person.profile("CA").hbp
    law = year_law(person, model.year).accounts.hbp
    amount = min(context.event.amount, account.balance)
    reason = _not_first_home(context, law, own_only=False)
    if reason is None and account.kind.code not in _RRSP_KINDS:
        reason = f"a {account.kind.code} is not an RRSP"
    within = min(amount, plan.room(model.year, model.month)) if reason is None else 0.0
    if within > 0:
        plan.withdraw(account, within)
    if amount > within:
        _log(context, f"{amount - within:,.2f} is not a Home Buyers' Plan withdrawal: {reason or 'above the limit'}")
        taxable_withdrawal(account, amount - within)


def build_fhsa_withdrawal(context: Any) -> list:
    """The ``fhsa_withdrawal`` event: :func:`fhsa_withdraw` in the event's month."""
    return [context.life_event(f"{context.person.name} withdraws from an FHSA", fhsa_withdraw, context)]


def fhsa_withdraw(context: Any) -> None:
    """Withdraw the event's ``amount`` (all of it without one) from its FHSA: untaxed for the first home the event names, else
    income with tax withheld."""
    person, account = context.person, _held(context, context.event.account)
    if account is None or account.kind.code != "fhsa":
        return
    year = context.model.year
    asked = context.event.amount
    amount = account.balance if asked is None else min(asked, account.balance)
    if amount <= 0:
        return
    reason = "no home is named"
    if context.event.home is not None:
        reason = _not_first_home(context, year_law(person, year).accounts.fhsa, own_only=True)
        if reason is not None:
            _log(context, f"the FHSA withdrawal does not qualify, and is taxed: {reason}")
    if reason is not None:
        taxable_withdrawal(account, amount)
        return
    state = account.room_state()
    state.qualifying = True
    try:
        account.withdraw(amount)
    finally:
        state.qualifying = False
    if state.first_qualifying is None:
        state.first_qualifying = year
    person.receive_cash(amount, kind=FlowKind.WITHDRAWAL, from_account=account, cause="qualifying FHSA withdrawal")


def build_fhsa_transfer(context: Any) -> list:
    """The ``fhsa_transfer`` event: :func:`fhsa_transfer` in the event's month."""
    return [context.life_event(f"{context.person.name} transfers to or from an FHSA", fhsa_transfer, context)]


def fhsa_transfer(context: Any) -> None:
    """Move the event's ``amount`` (all of it without one) from its ``account`` straight to the account ``to``. An excess in
    an FHSA cannot leave it so, and an RRSP's money goes in only up to the FHSA room left."""
    source, target = _held(context, context.event.account), _held(context, context.event.to)
    if source is None or target is None:
        return
    amount = source.balance if context.event.amount is None else min(context.event.amount, source.balance)
    year = context.model.year
    if source.kind.code == "fhsa" and target.kind.code != "fhsa":
        state = fhsa_state(context.person, year)
        most = source.balance - FHSARoom().excess(state, context.person, year)
    elif source.kind.code != "fhsa":
        most = target.remaining_contribution_room()
    else:
        most = source.balance
    if amount > most:
        _log(context, f"only {max(0.0, most):,.2f} of {amount:,.2f} can be transferred")
    if min(amount, most) > 0:
        source.transfer_to(target, min(amount, most))


def _held(context: Any, key: str) -> Any:
    """The account ``key`` when the event's person is alive and holds it, else None (logged)."""
    try:
        account = context.item(key)
    except KeyError:  # an account no event has opened yet
        account = None
    if account is None or context.person.is_deceased or account.person is not context.person:
        _log(context, f"{context.event.action} skipped: {context.person.name} does not hold {key}")
        return None
    return account


def _not_first_home(context: Any, law: Any, *, own_only: bool) -> str | None:
    """Why a withdrawal now for the home the event names does not qualify (None: it does)."""
    model = context.model
    now = (model.year, model.month)
    if context.person.residence_at(*now).country != "CA":
        return "not resident in Canada"
    if owned_recently(owned_homes(context.person), *now, law, own_only=own_only, grace=True):
        return f"lived in an owned home this year or in the {law.first_home_years} years before"
    try:
        home = context.item(context.event.home)
    except KeyError:
        return _will_not_qualify(context)
    reason = cannot_be_for(home.jurisdiction.country, home.share_of(context.person) > 0)
    if reason is not None:
        return reason
    bought = home.purchase_period
    if bought is None or not purchase_in_time(now, bought, law):
        return "the home was bought too long before"
    return None


def _will_not_qualify(context: Any) -> str | None:
    """Why the home the event names, which is not bought yet, will not qualify (None: it will). The validator checked who buys
    it, and that they do in time."""
    model, household = context.model, context.model.household
    events = (*household.spec.events, *household.live_events)
    purchases = (one for one in events if one.action == "buy_home" and one.home.id == context.event.home)
    purchase = next(purchases, None)
    if purchase is None:
        return None
    country = purchase.home.country or context.person_of(purchase.person).residence_at(model.year, model.month).country
    return cannot_be_for(country, purchase.home.joint or purchase.person == context.event.person)


def _log(context: Any, message: str) -> None:
    context.model.event_log.add(Event(f"{context.person.name}: {message}"))


#: The builder of each Canadian event, by action.
EVENT_BUILDERS = {
    "convert_rrsp_to_rrif": build_convert_rrsp_to_rrif,
    "hbp_withdrawal": build_hbp_withdrawal,
    "fhsa_withdrawal": build_fhsa_withdrawal,
    "fhsa_transfer": build_fhsa_transfer,
}
