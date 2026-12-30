# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a household saved during a run (:func:`life_model.spec.spec_from_model`) says of its first-home plans: each
person's ``accounts[].canada`` block as it is now (the CA fragment's ``account`` extractor, :func:`first_home_block`).

A person's FHSA fields are on their first FHSA, or, once the accounts had to close, on an RRSP or a RRIF; those of the Home
Buyers' Plan are on an RRSP, or on a RRIF for somebody without one; and the last year they lived in a home they sold is on
any registered account. For a person with no such account they cannot be said: :func:`warn_of_what_is_lost` warns of it.

A save at a year's end loses nothing of them. One part-way through a year, like the rest of the household, starts that year
again: what was contributed so far is in the block (``contributed`` and ``undeducted``, or a lower ``hbp_balance``), but a
taxable withdrawal of the year from an FHSA gives no room back the next January.
"""

import warnings
from typing import Any

from .facts import year_law
from .fhsa import FHSAState, fhsa_accounts, fhsa_state, last_year, opening_refusal
from .first_home import HALF_CENT, owned_homes

__all__ = ["first_home_block", "warn_of_what_is_lost"]

CA = "CA"
_RRSPS = ("rrsp", "spousal_rrsp")


def first_home_block(extract: Any) -> dict[str, Any]:
    """The ``canada`` block of the registered account ``extract.item``, and an FHSA's ``opening_room``. Before the first
    month the account keeps the block it was built with."""
    from .spec_models import models

    account, person = extract.item, extract.person
    if account.kind.country != CA or CA not in person.profiles or not extract.extractor.stepped:
        return {}
    fields: dict[str, Any] = {}
    for holder, _, said in _parts(extract, person):
        if holder is account:
            fields |= said
    rooms = {"opening_room": fields.pop("opening_room", None)} if account.kind.code == "fhsa" else {}
    fields.pop("opening_room", None)
    return {"canada": models().CanadaAccount(**fields) if fields else None, **rooms}


def warn_of_what_is_lost(extract: Any) -> None:
    """Warn of each person whose first-home history no account of theirs can hold."""
    from ...spec.builder import SpecWarning

    if not extract.extractor.stepped:
        return
    for person in extract.people:
        for holder, what, _ in _parts(extract, person) if CA in person.profiles else ():
            if holder is None:
                warnings.warn(
                    f"{person.name} has no registered account that can hold {what}, so the saved household leaves it out.",
                    SpecWarning,
                    stacklevel=2,
                )


def _parts(extract: Any, person: Any) -> list[tuple[Any, str, dict[str, Any]]]:
    """``person``'s history by plan: the account that holds it (None: there is none), what it is, and its fields."""
    held = person.model.registries.registered_accounts.get_items(person)
    accounts = sorted((one for one in held if one.kind.country == CA), key=lambda one: extract.item_id(one) or "")

    def first(*kinds: str) -> Any:
        return next((one for one in accounts if one.kind.code in kinds), None)

    model = person.model
    parts: list[tuple[Any, str, dict[str, Any]]] = []
    state = fhsa_state(person, model.year)
    if state is not None and _is_open(state, person):
        law = year_law(person, model.year).accounts.fhsa
        fields = _fhsa_fields(state, law)
        holder = first("fhsa")
        if not fhsa_accounts(person) and model.year > last_year(state, person, law):
            holder = first(*_RRSPS) or first("rrif")
            # Nothing above the limits is deductible any more: what matters of it is the excess that is taxed.
            fields |= {"above_limits": state.over, "above_limits_transferred": 0.0, "above_limits_withdrawn": 0.0}
        parts.append((holder, "what their FHSAs had", fields))
    plan = person.profile(CA).hbp
    balance = plan.balance - plan.designated(model.year)
    if balance > HALF_CENT:
        said = {"hbp_first_withdrawal": plan.first_year, "hbp_balance": balance}
        # What was withdrawn in all sets the first share.
        if model.year <= plan.repayment_start(model.year) and abs(plan.withdrawn - balance) > HALF_CENT:
            said["hbp_withdrawn"] = plan.withdrawn
        parts.append((first(*_RRSPS) or first("rrif"), "the balance of their Home Buyers' Plan", said))
    sold = [home.until for home in owned_homes(person) if home.own and home.until is not None]
    if sold:
        holder = next((one for one, *_ in parts if one is not None), None) or next(iter(accounts), None)
        parts.append((holder, "when they last lived in a home they sold", {"last_lived_in_own_home": max(sold) // 12}))
    return parts


def _is_open(state: FHSAState, person: Any) -> bool:
    """Whether the FHSAs of ``state`` count as opened: money went in, or the person could open one."""
    if state.lifetime > 0 or state.used > 0 or state.first_qualifying is not None:
        return True
    return (opening_refusal(person, *state.opened) if state.refusal == "" else state.refusal) is None


def _fhsa_fields(state: FHSAState, law: Any) -> dict[str, Any]:
    """The fields that give ``state`` when they are read (``FHSARoom._read_history``)."""
    # What went in this year counts as from before, within the year's limit first (nothing at a year's end).
    limit = law.annual_limit + state.carry_forward
    moved = min(state.transferred, max(0.0, limit - state.transfers_waiting))
    left = max(0.0, limit - state.transfers_waiting - moved - state.waiting)
    given = min(state.fresh, left)
    transfers_above = state.transfers_waiting + state.transferred - moved
    above = state.waiting + state.fresh - given + transfers_above
    contributed = state.used + given + moved

    opening = state.available - state.contributed
    if opening < 0:
        opening = min(0.0, opening + state.withdrawn)
    restored = min(state.restored, max(0.0, opening))
    room = opening - restored
    fields: dict[str, Any] = {
        "opened": state.opened[0],
        "opening_room": opening,
        "contributed": contributed,
        "transferred_from_rrsp": state.transferred_before - state.transfers_waiting + moved,
        "undeducted": state.undeducted + given,
        "first_qualifying_withdrawal": state.first_qualifying,
        "restored_room": restored,
        "above_limits_transferred": transfers_above,
    }
    carried = max(0.0, left - given - law.annual_limit)
    if abs(carried - max(0.0, room - law.annual_limit)) > HALF_CENT:
        fields["carry_forward"] = carried
    lacking = min(above, max(0.0, min(law.annual_limit, max(0.0, law.lifetime_limit - contributed)) - room))
    fields["above_limits_withdrawn"] = max(0.0, above - lacking - state.refilled)
    if (
        abs(above - max(0.0, -room)) > HALF_CENT
        or transfers_above > HALF_CENT
        or fields["above_limits_withdrawn"] > HALF_CENT
    ):
        fields["above_limits"] = above
    kept = ("opening_room", "carry_forward", "above_limits")
    return {name: value for name, value in fields.items() if name in kept or (value is not None and value > HALF_CENT)}
