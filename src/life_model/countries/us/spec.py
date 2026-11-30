# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The United States spec fragment.

The U.S. fragment uses the *legacy placement*: its fields sit at the top level (``people[].state``,
``social_security``, ``filing_status``, ...). It registers the U.S. account kinds (a 401(k), the IRAs, an HSA, a
529, an inherited pre-tax account) and events (``convert_to_roth``, ``claim_social_security``, ``expatriate``), and
places them among the core fragment's where they have always been (:data:`AFTER`), so the assembled unions, the
JSON Schema and ``docs/household-spec.md`` keep their order. Its residence entry is ``{from, country: US, state}``
(:func:`residence`). Its person block, ``people[].us`` (:func:`person_block`), holds the U.S. elections of a person
whose life crosses the border; the builder delivers it to the person's U.S. profile, where
:func:`~life_model.countries.us.cross_border.us_setting` reads it.

The schema imports this lazily (``Country.spec_fragment``), after its models are defined.
"""

from functools import cache
from typing import Any, Literal

#: Why an expatriation is refused.
EXPATRIATION_NOT_MODELED = (
    "giving up U.S. citizenship or long-term residence (expatriation) is not modeled: the IRC §877A exit tax on a "
    "covered expatriate (a deemed sale of everything at market value, the deferred-compensation and trust rules) and "
    "the §2801 tax on gifts and bequests from one are out of scope"
)

#: The U.S. fields placed outside a country block, by spec path (documentation and the docs section).
LEGACY_FIELDS = (
    "meta.default_state",
    "people[].state",
    "people[].residency",
    "people[].widowed_year",
    "people[].estimated_payments",
    "people[].social_security",
    "people[].healthcare",
    "people[].self_employment",
    "people[].roth_conversion",
    "people[].jobs[].payroll",
    "relationships.marriages[].filing_status",
    "actuals",
)

#: Where the U.S. account kinds and events go among the core fragment's: ``{kind or action: what it follows}``.
AFTER = {
    "401k": "brokerage",
    "traditional_ira": "401k",
    "roth_ira": "traditional_ira",
    "hsa": "roth_ira",
    "529": "hsa",
    "inherited_pretax": "529",
    "convert_to_roth": "change_contribution",
    "claim_social_security": "convert_to_roth",
}


@cache
def residence() -> Any:
    """The U.S. residence entry model, ``{from, country: US, state}`` (built once, after the schema's models)."""
    from ...spec import schema as s

    class USResidence(s.ResidenceEntry):
        """A residence in the United States: {from: YYYY-MM, country: US, state: XX}."""

        country: Literal["US"] = s.spec_field(description="The United States.")
        state: str | None = s.spec_field(
            None,
            description="Two-letter state with a state tax pack, or 'DEFAULT'; defaults to meta.default_state. A "
            "state without a pack is an error.",
        )

    return USResidence


@cache
def person_block() -> Any:
    """The ``people[].us`` block model (built once, after the schema's models)."""
    from ...spec import schema as s

    class USPerson(s.SpecModel):
        """U.S. elections of a person whose life crosses the U.S. border (people[].us)."""

        us_joint_election: bool = s.spec_field(
            False,
            description="The election to treat a non-resident alien spouse as a U.S. resident for the whole year "
            "(IRC §6013(g), or §6013(h) in the year of arrival), so the couple files a joint return on their "
            "worldwide income. Made by either spouse. Without it a U.S. person married to a non-resident alien "
            "files separately.",
        )
        feie: bool = s.spec_field(
            False,
            description="Elect the foreign earned income exclusion (Form 2555): foreign-source wages and "
            "self-employment income of the months abroad, up to the year's limit prorated by those months, are left "
            "out of U.S. taxable income and the rest is taxed at the rates it would bear on top of them; the foreign "
            "tax on the excluded part is not creditable. Without it the foreign tax credit (Form 1116) applies.",
        )
        section_3121l_affiliates: list[str] = s.spec_field(
            default_factory=list,
            description="Countries (ISO 3166-1 alpha-2) of the foreign employers, affiliates of an American "
            "employer, whose §3121(l) agreement brings this U.S. person's wages under FICA. Unset: FICA applies "
            "only to U.S. jobs.",
        )

    return USPerson


@cache
def expatriate_event() -> Any:
    """The ``expatriate`` event model (built once, after the schema's models)."""
    from ...spec import schema as s

    class ExpatriateEvent(s.EventBase):
        """Give up U.S. citizenship or a green card. Not modeled (IRC §877A): a spec with this event is refused when
        the household is built."""

        action: Literal["expatriate"]

    return ExpatriateEvent


def expatriate(person: Any = None) -> None:
    """Give up U.S. citizenship or long-term residence: refused (:data:`EXPATRIATION_NOT_MODELED`)."""
    raise NotImplementedError(EXPATRIATION_NOT_MODELED)


def _build_expatriate(context: Any) -> Any:
    raise NotImplementedError(EXPATRIATION_NOT_MODELED)


def fragment() -> Any:
    """The U.S. :class:`~life_model.spec.fragments.SpecFragment`."""
    from ...spec import schema as s
    from ...spec.fragments import SpecFragment

    return SpecFragment(
        country="US",
        residence=residence(),
        person_block=person_block(),
        block_field="us",
        accounts=(
            s.Job401k,
            s.TraditionalIRA,
            s.RothIRA,
            s.HealthSavingsAccount,
            s.Plan529,
            s.InheritedPretaxAccount,
        ),
        events=(s.ConvertToRothEvent, s.ClaimSocialSecurityEvent, expatriate_event()),
        event_builders={"expatriate": _build_expatriate},
        after=AFTER,
        legacy_fields=LEGACY_FIELDS,
        checks=(_check_spec,),
    )


def _check_spec(spec: Any, config: Any) -> Any:
    """The U.S. validator checks (:func:`~life_model.countries.us.validate.check_spec`)."""
    from .validate import check_spec

    return list(check_spec(spec, config))
