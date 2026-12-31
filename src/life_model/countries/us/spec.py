# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The United States spec fragment.

The U.S. fields of the neutral models sit outside a country block (``people[].residency[].state``, ``estimated_payments``, ...;
:func:`fields`). It registers the U.S. account kinds (a 401(k), the IRAs, an HSA, a 529, an inherited pre-tax
account) and events (``convert_to_roth``, ``claim_social_security``, ``expatriate``), and places them among the core
fragment's where they have always been (:data:`AFTER`), so the assembled unions, the JSON Schema and
``docs/household-spec.md`` keep their order. Its public pension entry is Social Security (``program: social_security``)
and its elections (:func:`elections`) are separate returns for a married couple, the foreign earned income exclusion and
the treatment of a non-resident spouse as a resident, which the profile and
:func:`~life_model.countries.us.cross_border.us_election` read. Its blocks are a tax lot's (``accounts[].lots[].us``,
:func:`tax_lot_block`: the U.S. basis of a U.S. person's fund outside the U.S.) and what a person's earlier U.S. returns leave
(``people[].tax_history.us``, :func:`tax_history_block`).

Its builders are :mod:`~life_model.countries.us.spec_builders` and its extractors, which write the U.S. fields back
from a model, :mod:`~life_model.countries.us.spec_extract`.

The schema imports this lazily (``Country.spec_fragment``), after its models are defined.
"""

from functools import cache
from typing import Any, Literal

from pydantic import model_validator

#: Why an expatriation is refused.
EXPATRIATION_NOT_MODELED = (
    "giving up U.S. citizenship or long-term residence (expatriation) is not modeled: the IRC §877A exit tax on a "
    "covered expatriate (a deemed sale of everything at market value, the deferred-compensation and trust rules) and "
    "the §2801 tax on gifts and bequests from one are out of scope"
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

#: The code of the error for a U.S. term that would give a wrong result where the U.S. has no say.
TERM_ABROAD = "us_term_abroad"


def fields() -> tuple[Any, ...]:
    """The fields of the neutral models that U.S. rules read and not every country's do, each with for whom they read it: the terms of
    U.S. law outside a country block (the docs list them, and the validator goes by the same list), and the facts of any country
    whose U.S. meaning is mortgage insurance's or community property's. ``None``: another check of the pack holds it to the U.S.
    (``us_payroll_abroad``, ``no_us_account``, ``no_us_return``), or it is the residence's or its health system's."""
    from ...spec.fragments import CountryField

    def fact(path: str, read_for: str) -> Any:
        return CountryField(path, read_for, own=False)

    mortgage, funding = "people[].housing[].mortgage", "events[].cash_funding"
    return (
        CountryField("meta.default_state", "resident"),
        CountryField("people[].residency[].state", None),
        CountryField("people[].healthcare.medicare", None),
        CountryField("people[].healthcare.medicaid", None),
        CountryField("people[].roth_conversion", None),
        CountryField("people[].jobs[].payroll", None),
        CountryField("people[].jobs[].sstb", "tied"),
        CountryField(
            "people[].jobs[].stock_plan.options[].kind",
            "item",
            values=("iso",),
            otherwise="An incentive stock option (IRC §422) is not income when it is exercised, and only a U.S. return has the "
            "minimum tax on it.",
            fix="write it as kind: nso, whose gain is pay when it is exercised.",
            refused=TERM_ABROAD,
        ),
        CountryField("people[].accounts[].state_tax_exempt", "resident"),
        CountryField("people[].accounts[].tax_exempt", "taxed"),
        CountryField(
            "people[].accounts[].instrument",
            "tied",
            values=("i_bond",),
            otherwise="It is a U.S. savings bond, whose interest is not income until the bond is cashed.",
            fix="write a savings bond of another country as a cd, whose interest is income as it is credited, or give the holding "
            "country: US.",
            refused=TERM_ABROAD,
        ),
        fact("people[].accounts[].community_property", "taxed"),
        fact("people[].housing[].community_property", "taxed"),
        CountryField(f"{mortgage}.acquisition_debt", "taxed"),
        CountryField(f"{mortgage}.grandfathered_debt", "taxed"),
        *(fact(f"{mortgage}.{name}", "item") for name in ("pmi", "pmi_monthly", "upfront_insurance")),
        *(fact(f"{funding}.{name}", "item") for name in ("pmi", "pmi_monthly")),
        *(fact(f"events[].{name}", "item") for name in ("pmi", "upfront_insurance")),
        CountryField(
            "people[].insurance[].marketplace",
            "item",
            otherwise="There is no premium tax credit, and the premium is paid a month at a time.",
        ),
        CountryField("people[].debts[].qualifying_payments", "item"),
        CountryField(
            "people[].giving[].donation_type",
            "tied",
            values=("qcd",),
            otherwise="The gift is one of cash.",
            fix="write donation_type: cash.",
        ),
        CountryField("people[].tax_history.us", "tied"),
        CountryField("estimated_payments", None),
        CountryField("tax_elections[].election", "tied", values=tuple(_election_names())),
    )


def _election_names() -> list[str]:
    from ...spec.fragments import discriminator_values

    return [value for model in elections() for value in discriminator_values(model, "election")]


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
def tax_lot_half() -> Any:
    """The U.S. figures of one owner's part of a tax lot (built once, after the schema's models)."""
    from ...spec import schema as s

    class USTaxLotFigures(s.SpecModel):
        """The U.S. figures of the joint owner's half of a tax lot (accounts[].lots[].us.joint_owner)."""

        adjusted_basis: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The U.S. adjusted basis, whatever the account's currency: the cost with what U.S. returns have included in "
            "income of the lot, less what they have deducted. Unset: the lot's cost_basis, at the exchange rate of the month it was "
            "acquired or of the run's first month for one from before it, with included and gain_before_us_person.",
            unit="money",
        )
        included: s.NonNegativeMoney = s.spec_field(
            0,
            description="What U.S. returns before the run have included in the owner's income of the lot's rise, less what they have "
            "deducted (the unreversed inclusions, IRC §1296(d)): the most that a fall in value gives as a deduction.",
            unit="money",
        )
        gain_before_us_person: s.NonNegativeMoney = s.spec_field(
            0,
            description="What of the adjusted basis is the lot's rise from before the first day of the year in which the owner became a "
            "U.S. person (IRC §1296(l)): no income of the years since, and a capital gain when the lot is sold (26 CFR "
            "§1.1296-1(d)(5)(ii)). For a run that starts in a later year, or later in that one.",
            unit="money",
        )

    return USTaxLotFigures


@cache
def tax_lot_block() -> Any:
    """The U.S. block of a brokerage account's tax lot (built once, after the schema's models)."""
    from ...spec import schema as s

    class USTaxLot(tax_lot_half()):
        """U.S. figures of a tax lot (accounts[].lots[].us) in an account outside the U.S. that a U.S. person owns, whose change in
        value the U.S. taxes each year (IRC §1296, Form 8621). A household saved during a run has them. They are of the whole lot; of
        a joint account each owner who is a U.S. person has half."""

        joint_owner: tax_lot_half() | None = s.spec_field(
            None,
            description="The figures of the half of the owner a joint account is not titled to, when they differ (also of one who is no "
            "U.S. person: the cost), as if the whole lot had them; the others are then the titled owner's. Unset: both owners "
            "who are U.S. persons have the same, and any other the cost.",
        )

    return USTaxLot


@cache
def tax_history_block() -> Any:
    """The U.S. block of a person's ``tax_history`` (built once, after the schema's models)."""
    from ...spec import schema as s

    class PastReturn(s.SpecModel):
        """What later years read of a U.S. return a person filed before the start. A couple's joint return is a return of each:
        its figures are the whole return's, on either of the two or the same on both."""

        _OMIT_WHEN_NONE = ("tax", "agi")

        year: s.Year = s.spec_field(description="The tax year.", unit="year")
        tax: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="The year's tax for the next year's estimated tax (Form 2210 line 8), a joint return's for both spouses: "
            "the whole year's, also when the run starts mid-year. That of the year before the run is what a safe_harbor policy "
            "pays in the first year, and what the underpayment penalty of anybody who pays during the year goes by. Unset: a "
            "safe_harbor policy pays nothing in the first year, and no penalty is charged for it.",
            unit="money",
            core="EstimatedPayments.prior_year_tax",
        )
        agi: float | None = s.spec_field(
            None,
            description="Adjusted gross income (Form 1040 line 11) of the return the person was on, with a spouse's on a joint "
            "one: over $150,000 ($75,000 when this year's return is separate), a safe harbor is 110% of the tax. Unset: 100%.",
            unit="money",
            core="EstimatedPayments.prior_year_agi",
        )

        @model_validator(mode="after")
        def _has_a_figure(self) -> "PastReturn":
            if self.tax is None and self.agi is None:
                raise ValueError(f"the return of {self.year} has no figure: give its tax, its agi or both")
            return self

    class USTaxHistory(s.SpecModel):
        """What a person's earlier U.S. returns leave for later ones (people[].tax_history.us)."""

        _OMIT_WHEN_NONE = ("returns", "ira_deducted_after_70_half")

        returns: list[PastReturn] | None = s.spec_field(
            None,
            description="The person's returns from before the run. The one of the year before it sets the estimated tax of the first "
            "year; no rule reads an older one. Two people who marry in the first year each give their own, and so do spouses who "
            "file separately in it. Two who filed separately last year and file jointly in the first give one, with both taxes "
            "added up and the higher AGI. A household saved during a run has its last return.",
        )

        ira_deducted_after_70_half: s.NonNegativeMoney | None = s.spec_field(
            None,
            description="Contributions to the person's traditional IRAs deducted for years in which they were 70½ or older that "
            "have not reduced the exclusion of a qualified charitable distribution yet (line 1 of the QCD Adjustment Worksheet, "
            "IRS Pub. 590-B), for all their IRAs together: as much of their next ones is taxed.",
            unit="money",
            core="USProfile.deducted_after_70_half",
        )

    return USTaxHistory


@cache
def expatriate_event() -> Any:
    """The ``expatriate`` event model (built once, after the schema's models)."""
    from ...spec import schema as s

    class ExpatriateEvent(s.EventBase):
        """Give up U.S. citizenship or a green card. Not modeled (IRC §877A): the validator refuses a spec with this
        event."""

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
    from .reconcile.actuals import models as documents
    from .spec_builders import ACCOUNT_BUILDERS, EVENT_BUILDERS, PERSON_BUILDERS
    from .spec_extract import EXTRACTORS

    return SpecFragment(
        country="US",
        region_help=REGION_HELP,
        block_field="us",
        item_blocks={"TaxLot": tax_lot_block(), "TaxHistory": tax_history_block()},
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
        fields=fields(),
        elections=elections(),
        public_pensions=(s.SocialSecurity,),
        documents=tuple(documents()),
        checks=(_check_spec,),
        check_points=CHECK_POINTS,
        warning_codes=WARNING_CODES,
    )


def _check_spec(spec: Any, config: Any) -> Any:
    """The U.S. validator checks (:func:`~life_model.countries.us.validate.check_spec`)."""
    from .validate import check_spec

    return list(check_spec(spec, config))
