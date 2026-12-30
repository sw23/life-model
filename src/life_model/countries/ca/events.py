# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The builders of the Canadian spec events (the CA fragment's ``SpecFragment.event_builders``).

Each turns its event into the engine event that carries it out in the event's month, from a
:class:`~life_model.spec.events.FragmentEventContext`. What an event does needs Canadian law, so the action raises
:class:`~life_model.countries.ca.features.CountryFeatureMissing` when it fires until its feature is filled in:

* ``hbp_withdrawal``: the ``hbp`` feature.

``convert_rrsp_to_rrif`` is filled in.

The validator normally refuses a household with either event first (``country_data_incomplete``).
"""

from typing import Any

from .accounts import convert
from .features import missing

__all__ = ["EVENT_BUILDERS", "build_convert_rrsp_to_rrif", "build_hbp_withdrawal"]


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
    accounts = context.model.registries.registered_accounts.get_items(context.person)
    for account in [context.item(named)] if named is not None else list(accounts):
        if account.kind.country == "CA" and account.kind.code in _RRSP_KINDS:
            convert(account, "rrif")


def build_hbp_withdrawal(context: Any) -> list:
    """The ``hbp_withdrawal`` event: :func:`hbp_withdraw` in the event's month."""
    name = f"{context.person.name} withdraws from an RRSP under the Home Buyers' Plan"
    return [context.life_event(name, hbp_withdraw, context)]


def hbp_withdraw(context: Any) -> None:
    """Withdraw the event's ``amount`` from its RRSP ``account`` (``context.item``) under the Home Buyers' Plan.

    Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``hbp`` feature is filled in.
    """
    raise missing("hbp")


#: The builder of each Canadian event, by action.
EVENT_BUILDERS = {
    "convert_rrsp_to_rrif": build_convert_rrsp_to_rrif,
    "hbp_withdrawal": build_hbp_withdrawal,
}
