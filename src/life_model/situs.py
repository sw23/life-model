# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Where a money-holding agent sits: its jurisdiction and its currency.

Every agent that holds money or creates obligations (accounts, loans, jobs, homes, rentals, pensions,
annuities, insurance, spending) carries two plain attributes, set once at construction by
:func:`assign_situs` and never changed after (an account does not change currency when its owner moves):

* ``jurisdiction``: a :class:`~life_model.jurisdiction.Jurisdiction`, by default the owner's residence in
  the construction month (the model's first month for an agent built before the run);
* ``currency``: an ISO 4217 code, by default the jurisdiction country's currency.

The agent's arithmetic stays plain floats in its own currency; conversion happens only at boundaries (a
transfer between agents in different currencies, aggregation, tax). :func:`assign_situs` also records the
currency in ``model.currencies``, so the model knows when it holds more than one (the output-shape rule
and the FX postings key on that).
"""

from typing import TYPE_CHECKING, Any

from .countries import default_country, get_country, require_supported
from .currency import get_currency
from .jurisdiction import Jurisdiction

if TYPE_CHECKING:
    from .people.person import Person

__all__ = ["assign_situs", "resolve_situs"]


def resolve_situs(
    owner: "Person | None", *, jurisdiction: "Jurisdiction | str | None" = None, currency: str | None = None
) -> tuple[Jurisdiction, str]:
    """``(jurisdiction, currency)`` for an agent owned by ``owner``.

    ``jurisdiction`` may be a :class:`Jurisdiction` or a bare country code (the owner's residence when the owner
    lives in that country, else a country-level jurisdiction).
    Unset, it is the owner's residence this month. ``currency`` unset is the jurisdiction country's currency.
    A country named explicitly must be registered and simulated (:func:`~life_model.countries.require_supported`),
    and a currency must be registered (:func:`~life_model.currency.get_currency`).
    """
    explicit = jurisdiction is not None
    if isinstance(jurisdiction, str):
        # A bare country code: the owner's residence when they live there (keeping the region), else the country.
        residence = getattr(owner, "residence", None)
        if isinstance(residence, Jurisdiction) and residence.country == jurisdiction:
            jurisdiction = residence
        else:
            jurisdiction = Jurisdiction(jurisdiction)
    if jurisdiction is None:
        if owner is None:
            raise ValueError("an agent without an owner needs an explicit jurisdiction")
        jurisdiction = getattr(owner, "residence", None)
        if not isinstance(jurisdiction, Jurisdiction):
            # An owner without a residence timeline (a stand-in owner): its model's default country.
            code = getattr(getattr(owner, "model", None), "default_country", None)
            jurisdiction = Jurisdiction(code if isinstance(code, str) else default_country())
    elif not isinstance(jurisdiction, Jurisdiction):
        raise TypeError(f"jurisdiction must be a Jurisdiction or a country code, got {jurisdiction!r}")
    if explicit:
        require_supported(jurisdiction.country)
    if currency is None:
        currency = get_country(jurisdiction.country).currency.code
    else:
        currency = get_currency(currency).code
    return jurisdiction, currency


def assign_situs(
    agent: Any,
    owner: "Person | None",
    *,
    jurisdiction: "Jurisdiction | str | None" = None,
    currency: str | None = None,
    model: Any = None,
) -> None:
    """Set ``agent.jurisdiction`` and ``agent.currency`` (see :func:`resolve_situs`), record the currency on
    the model, and connect an explicitly named country to the owner (its ``CountryProfile``)."""
    place, code = resolve_situs(owner, jurisdiction=jurisdiction, currency=currency)
    agent.jurisdiction = place
    agent.currency = code
    if jurisdiction is not None and owner is not None:
        owner.connect_country(place.country)
    model = model if model is not None else agent.model
    model.register_currency(code, agent)
    model.register_country(place.country)
