# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The United States spec fragment.

The U.S. fields of the neutral models sit outside a country block (``people[].residency[].state``, ``estimated_payments``, ...;
:data:`LEGACY_FIELDS`). It registers the U.S. account kinds (a 401(k), the IRAs, an HSA, a 529, an inherited pre-tax
account) and events (``convert_to_roth``, ``claim_social_security``, ``expatriate``), and places them among the core
fragment's where they have always been (:data:`AFTER`), so the assembled unions, the JSON Schema and
``docs/household-spec.md`` keep their order. Its public pension entry is Social Security (``program: social_security``)
and its elections (:func:`elections`) are separate returns for a married couple, the foreign earned income exclusion and
the treatment of a non-resident spouse as a resident, which the profile and
:func:`~life_model.countries.us.cross_border.us_election` read. Its blocks (``us``, :mod:`~life_model.countries.us.spec_models`) are on a
person's year under way (``people[].year_to_date.us``) and on a late spouse's entry (``relationships.widowed[].us``).

Its builders are :mod:`~life_model.countries.us.spec_builders` and its extractors, which write the U.S. fields back
from a model, :mod:`~life_model.countries.us.spec_extract`.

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

#: The U.S. fields placed outside a country block, by spec path (documentation and the docs section): at the top
#: level of the spec or the person, or on a neutral model (the healthcare block's Medicare and Medicaid switches, a
#: job's payroll).
LEGACY_FIELDS = (
    "meta.default_state",
    "people[].residency[].state",
    "people[].healthcare.medicare",
    "people[].healthcare.medicaid",
    "people[].roth_conversion",
    "people[].jobs[].payroll",
    "people[].jobs[].sstb",
    "people[].tax_history",
    "estimated_payments",
)

#: What to know about the codes of the region field, ``state``.
REGION_HELP = (
    "A state with a state tax pack, or 'DEFAULT'; unset is meta.default_state, and a state without a pack is an error."
)

#: Where the U.S. account kinds and events go among the core fragment's: ``{kind or action: what it follows}``.
AFTER = {
    "401k": "brokerage",
    "traditional_ira": "401k",
    "roth_ira": "traditional_ira",
    "hsa": "roth_ira",
    "529": "hsa",
    "inherited_pretax": "529",
    "inherited_roth": "inherited_pretax",
    "convert_to_roth": "change_contribution",
    "claim_social_security": "convert_to_roth",
}


@cache
def elections() -> tuple[Any, ...]:
    """The U.S. tax election models (built once, after the schema's models)."""
    from ...spec import schema as s

    class ForeignEarnedIncomeExclusion(s.ElectionBase):
        """Exclude foreign earned income from U.S. tax (Form 2555, IRC §911): foreign-source wages and
        self-employment income of the months abroad, up to the year's limit prorated by those months, are left out of
        taxable income and the rest is taxed at the rates it would bear on top of them. The foreign tax on the excluded
        part is not creditable. Without the election the foreign tax credit (Form 1116) applies."""

        election: Literal["foreign_earned_income_exclusion"]

    class NonresidentSpouseAsResident(s.ElectionBase):
        """Treat a non-resident alien spouse as a U.S. resident for the whole year (IRC §6013(g), or §6013(h) in the
        year of arrival), so the couple files a joint return on their worldwide income. Made by either spouse. Without
        it a U.S. person married to a non-resident alien files separately."""

        election: Literal["nonresident_spouse_as_resident"]

    class MarriedFilingSeparately(s.ElectionBase):
        """File separate returns while married. Made by either spouse, for the couple. Without it a married couple files
        jointly, which is itself an election (IRC §6013(a)) and usually the lower tax."""

        election: Literal["married_filing_separately"]

    return ForeignEarnedIncomeExclusion, NonresidentSpouseAsResident, MarriedFilingSeparately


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
    from .checks import CHECK_POINTS, WARNING_CODES
    from .employer_plans import US401kPlan
    from .payroll_deductions import USPayrollBenefits
    from .reconcile.actuals import models as documents
    from .spec_builders import ACCOUNT_BUILDERS, EVENT_BUILDERS, PERSON_BUILDERS
    from .spec_extract import EXTRACTORS
    from .spec_models import widowed_block, year_to_date_block

    return SpecFragment(
        country="US",
        region_help=REGION_HELP,
        block_field="us",
        item_blocks={"PersonYearToDate": year_to_date_block(), "Widowed": widowed_block()},
        accounts=(
            s.Job401k,
            s.TraditionalIRA,
            s.RothIRA,
            s.HealthSavingsAccount,
            s.Plan529,
            s.InheritedPretaxAccount,
            s.InheritedRothAccount,
        ),
        events=(s.ConvertToRothEvent, s.ClaimSocialSecurityEvent, expatriate_event()),
        event_builders={**EVENT_BUILDERS, "expatriate": _build_expatriate},
        event_accounts={"convert_to_roth": ("source", "target")},
        account_builders=ACCOUNT_BUILDERS,
        person_builders=PERSON_BUILDERS,
        extractors=EXTRACTORS,
        after=AFTER,
        legacy_fields=LEGACY_FIELDS,
        elections=elections(),
        public_pensions=(s.SocialSecurity,),
        documents=tuple(documents()),
        pay_items=(*US401kPlan.ITEMS, *USPayrollBenefits.ITEMS),
        employer_pay_items=("match", "hsa_employer"),
        checks=(_check_spec,),
        check_points=CHECK_POINTS,
        warning_codes=WARNING_CODES,
    )


def _check_spec(spec: Any, config: Any) -> Any:
    """The U.S. validator checks (:func:`~life_model.countries.us.validate.check_spec`)."""
    from .validate import check_spec

    return list(check_spec(spec, config))
