# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a household saved during a run (:func:`life_model.spec.spec_from_model`) says of its CPP and OAS
(:func:`public_pensions`, the CA fragment's ``public_pensions`` extractor) and of its accounts: each one's
``accounts[].canada`` block as it is now (the CA fragment's ``account`` extractor, :func:`account_fields`). That is the first-home
plans' history, the birth year that the minimum of a RRIF taken over from a spouse goes by, and a brokerage account's adjusted cost
base.

A person's FHSA fields are on their first FHSA, or, once the accounts had to close, on an RRSP or a RRIF; those of the Home
Buyers' Plan are on an RRSP, or on a RRIF for somebody without one. For a person with no such account they cannot be said:
:func:`warn_of_what_is_lost` warns of it.

The blocks are as the year began, and what the year has used of a plan is in the person's ``year_to_date``
(:mod:`~life_model.countries.ca.year_so_far`).
"""

import warnings
from dataclasses import replace
from typing import Any

from .accounts import taken_over_birth_year
from .facts import year_law
from .fhsa import FHSAState, fhsa_accounts, fhsa_state, last_year, opening_refusal
from .first_home import HALF_CENT
from .pensions import CA_CPP, CA_OAS
from .year_so_far import recent_contributions, recent_trades, spouse_contributions

__all__ = ["account_fields", "public_pensions", "warn_of_what_is_lost"]

CA, CAD = "CA", "CAD"
_RRSPS = ("rrsp", "spousal_rrsp")


def public_pensions(extract: Any) -> list[Any]:
    """The person's ``ca_cpp`` and ``ca_oas`` entries: as given before the first month, and after it in the money of the year
    the saved household starts in, with the claims made since."""
    profile = extract.person.profiles.get(CA)
    if profile is None:
        return []
    given = profile.pension_inputs
    if not extract.extractor.stepped:
        return list(given.values())
    entries = (_cpp(extract.person, given.get(CA_CPP.program)), _oas(extract.person, given.get(CA_OAS.program)))
    return [entry for entry in entries if entry is not None]


def _cpp(person: Any, given: Any) -> Any:
    """The ``ca_cpp`` entry: what the pension pays now, once it has started, else the statement's estimate with the growth
    of the average maximum since or the record with the run's years, and any survivor's pension paid now."""
    from .spec_models import models

    standing, claim, year = CA_CPP.standing(person), person.public_pension(CA_CPP.program), person.model.year
    survivor = round(CA_CPP.survivor_pension(person)[0], 2) or None
    if given is None and claim is None and survivor is None and not CA_CPP.record_for(person).entries:
        return None
    fields: dict[str, Any] = {"claim_age": None if claim is None else claim.claim_age}
    if CA_CPP._started(person) is not None:
        fields["pension_paid_monthly"] = round(CA_CPP.benefit(claim), 2)
        fields["post_retirement_paid_monthly"] = round(CA_CPP.post_retirement_benefits(claim), 2) or None
    elif standing.statement_monthly is not None:
        grown = CA_CPP._average(person, year) / CA_CPP._average(person, person.model.start_year)
        fields["statement_at_65_monthly"] = round(standing.statement_monthly * grown, 2)
    elif (
        claim is not None or CA_CPP.record_for(person).entries
    ):  # (what somebody without an entry earned in the run too)
        fields["earnings_history"] = CA_CPP.record_for(person).by_year()
        fields["children_raised"] = None if given is None else given.children_raised
    return models().CanadaCPP(program=CA_CPP.program, survivor_pension_monthly=survivor, **fields)


def _oas(person: Any, given: Any) -> Any:
    """The ``ca_oas`` entry, with the age of the claim there is. Its amount is the law's, so it is not in it."""
    from .spec_models import models

    claim = person.public_pension(CA_OAS.program)
    if claim is None:
        return given
    years = None if given is None else given.residence_years_at_claim
    return models().CanadaOAS(program=CA_OAS.program, claim_age=claim.claim_age, residence_years_at_claim=years)


def account_fields(extract: Any) -> dict[str, Any]:
    """The ``canada`` block of the registered or brokerage account ``extract.item``, and an FHSA's ``opening_room``. Before the
    first month the account keeps the block it was built with."""
    from .spec_models import models

    account, person = extract.item, extract.person
    if CA not in person.profiles or not extract.extractor.stepped:
        return {}
    if hasattr(account, "lots"):
        cost, trades = _cost_to_keep(account, person), recent_trades(account, person.profile(CA))
        kept = models().CanadaBrokerage(adjusted_cost_base=cost, **trades) if trades or cost is not None else None
        return {"canada": kept}
    if account.kind.country != CA:
        return {}
    fields: dict[str, Any] = {}
    since = taken_over_birth_year(account.kind)
    if since is not None:
        fields["taken_over_birth_year"] = since
    if (given := spouse_contributions(account)) and extract.extractor.is_written(person.spouse):
        fields["spouse_contributions"] = given
    if account.kind.code in _RRSPS and extract.extractor.year_under_way:
        fields["recent_contributions"] = recent_contributions(account)
    for holder, _, said in _parts(extract, person):
        if holder is account:
            fields |= said
    rooms = {"opening_room": fields.pop("opening_room", None)} if account.kind.code == "fhsa" else {}
    fields.pop("opening_room", None)
    fields = {name: value for name, value in fields.items() if value is not None}
    return {"canada": models().CanadaAccount(**fields) if fields else None, **rooms}


def _cost_to_keep(account: Any, person: Any) -> float | None:
    """The adjusted cost base of the brokerage ``account``, in CAD; None when a run from now finds the same in its lots."""
    if account.balance <= 0:
        return None
    cost = person.profile(CA).acb_pools.cost(account)
    same = account.currency == CAD and abs(cost - account.cost_basis) < HALF_CENT
    return None if same else max(0.0, cost)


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
        # As the year began: what it has used is in the person's year_to_date.
        fields = _fhsa_fields(replace(state, fresh=0.0, transferred=0.0, contributed=0.0, withdrawn=0.0), law)
        holder = first("fhsa")
        if not fhsa_accounts(person) and model.year > last_year(state, person, law):
            holder = first(*_RRSPS) or first("rrif")
            # Nothing above the limits is deductible any more: what matters of it is the excess that is taxed.
            fields |= {"above_limits": state.over, "above_limits_transferred": 0.0, "above_limits_withdrawn": 0.0}
        parts.append((holder, "what their FHSAs had", fields))
    plan = person.profile(CA).hbp
    balance = plan.balance
    if balance > HALF_CENT:
        said = {"hbp_first_withdrawal": plan.first_year, "hbp_balance": balance}
        # What was withdrawn in all sets the first share.
        if model.year <= plan.repayment_start(model.year) and abs(plan.withdrawn - balance) > HALF_CENT:
            said["hbp_withdrawn"] = plan.withdrawn
        if balance > year_law(person, model.year).accounts.hbp.withdrawal_limit:
            said["hbp_from_spouse"] = min(balance, plan.taken_over_before + sum(plan.taken_over.values()))
        parts.append((first(*_RRSPS) or first("rrif"), "the balance of their Home Buyers' Plan", said))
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
