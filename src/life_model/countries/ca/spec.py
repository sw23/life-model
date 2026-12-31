# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian spec fragment.

Canada contributes:

* the region field ``province`` of a residence, of ``people[]`` and of the ``move`` event;
* the public pension entries ``ca_cpp`` (the CPP statement, record or pension in payment) and ``ca_oas`` (when it is
  claimed: it counts the person's residence, ``people[].prior_residence`` included), items of ``people[].public_pensions``;
* the tax elections ``pension_split``, ``rrif_spouse_age``, ``hbp_repayment``, ``fhsa_deduction`` and ``child_benefit_recipient``,
  items of ``tax_elections``;
* what a person's returns from before the run leave (``people[].tax_history.canada``, ``CanadaTaxHistory``: the returns, which
  the benefits of the first months are figured on, and the years that homes sold before it used), recorded in the
  person's profile (:func:`build_tax_history`) and written back from it (:func:`tax_history`);
* the blocks on a job (``jobs[].canada``, ``CanadaJob``: the pension adjustment), on a registered account
  (``accounts[].canada``, ``CanadaAccount``: what the owner had under the first-home plans before the run, and a RRIF taken over
  from a spouse) and on a brokerage account (``CanadaBrokerage``: the adjusted cost base), delivered to the built job or
  account. An account's is written back as it is now (:func:`~life_model.countries.ca.spec_extract.account_fields`), as are the CPP and OAS entries;
* the facts of the neutral models that its rules read and not every country's do (:func:`fields`);
* the registered account kinds ``rrsp``, ``spousal_rrsp``, ``rrif``, ``tfsa``, ``fhsa``, ``lira`` and ``rpp_dc``,
  written ``{kind: <code>, country: CA}``;
* the events ``convert_rrsp_to_rrif``, ``hbp_withdrawal``, ``fhsa_withdrawal`` and ``fhsa_transfer``, with their builders
  (:data:`~life_model.countries.ca.events.EVENT_BUILDERS`);
* the builder of a person's public pensions (:data:`~life_model.countries.ca.spec_builders.PERSON_BUILDERS`);
* its validator checks (:func:`~life_model.countries.ca.validate.check_spec`,
  :func:`~life_model.countries.ca.validate_first_home.check_first_home` and
  :func:`~life_model.countries.ca.validate_accounts.check_accounts`).

The schema calls :func:`fragment` while it is first imported, so the spec models are built then
(:func:`~life_model.countries.ca.spec_models.models`).
"""

from typing import Any

from .accounts import CA_ACCOUNT_KINDS

#: What to know about the codes of the region field, ``province``.
REGION_HELP = (
    "Any of the 13 province and territory codes validates, but a Canadian residence needs a province with a tax pack: "
    "Ontario (ON)."
)


def fields() -> tuple[Any, ...]:
    """The facts of the neutral models that Canada's rules read and not every country's do: the municipality of a home and whether
    its buyer is a first-time buyer, for the land transfer taxes
    (:meth:`~life_model.countries.ca.hooks.CAPropertyRules.transfer_tax`), and when somebody last lived in a home of theirs that was
    sold before the run, for the tests of a first-time buyer (:mod:`~life_model.countries.ca.first_home`)."""
    from ...spec.fragments import CountryField

    return (
        CountryField("people[].housing[].municipality", "item", own=False),
        CountryField("events[].first_time_buyer", "item", own=False),
        CountryField("people[].last_lived_in_own_home", "taxed", own=False),
    )


def build_tax_history(build: Any) -> None:
    """Record what the spec person's returns from before the run leave (``tax_history.canada``), once the children are built: their
    returns and the years designated for homes sold before it."""
    from .profile import ca_profile

    given = build.spec.tax_history
    history = None if given is None else given.canada
    if history is None:
        return
    profile = ca_profile(build.person)
    for one in history.returns or ():
        profile.add_earlier_return(one.year, one.net_income, rent=one.rent_annual, property_tax=one.property_tax_annual)
    profile.designated_before |= frozenset(history.designated_years or ())


def build_funds_taken_over(build: Any) -> None:
    """Give each RRIF the person took over from a spouse who died the age its minimum goes by, and make what it pays pension
    income at any age (``accounts[].canada.taken_over_birth_year``)."""
    from .. import item_block
    from .accounts import on_birth_year
    from .profile import ca_profile

    for account in build.person.model.registries.registered_accounts.get_items(build.person):
        block = item_block(account, "CA")
        if block is not None and block.taken_over_birth_year is not None and account.kind.code == "rrif":
            account.kind = on_birth_year(account.kind, block.taken_over_birth_year)
            ca_profile(build.person).funds_taken_over.append(account)


def _build_policies(build: Any) -> None:
    build_funds_taken_over(build)
    build_tax_history(build)


def household_fields(extract: Any) -> dict[str, Any]:
    """No field of the household is Canada's: this only warns of what a person's history has no account to be written on."""
    from .spec_extract import warn_of_what_is_lost

    warn_of_what_is_lost(extract)
    return {}


def tax_history(extract: Any) -> dict[str, Any]:
    """The person's ``tax_history.canada``: what a run from this month needs from before it."""
    from .property import years_used
    from .spec_models import models

    if "CA" not in extract.person.profiles:
        return {}
    fields = {
        "returns": earlier_returns(extract) or None,
        "designated_years": sorted(years_used(extract.person)) or None,  # (those of a spouse in the marriage too)
    }
    if all(value is None for value in fields.values()):
        return {}
    return {"canada": models().CanadaTaxHistory(**fields)}


def person_fields(extract: Any) -> dict[str, Any]:
    """When the person last lived in a home of theirs that is sold by now (``people[].last_lived_in_own_home``), with those sold in
    the run."""
    if "CA" not in extract.person.profiles:
        return {}
    sold = _months_sold(extract.person)
    return {"last_lived_in_own_home": max(sold) // 12 if sold else None}


def _months_sold(person: Any) -> list[int]:
    """The month (``first_home.month_number``) of each sale of a home of ``person``'s. Their record of a late spouse's homes
    ends at the death; a joint one they still have was not sold."""
    from .first_home import owned_homes

    homes = [home for home in owned_homes(person) if home.own]
    deaths = {died for died, _ in person.profile("CA").late_spouses_homes}
    kept = {home.since for home in homes if home.until is None}
    return [
        home.until for home in homes if home.until is not None and not (home.until in deaths and home.since in kept)
    ]


def earlier_returns(extract: Any) -> list[Any]:
    """The person's returns that a run from this month needs from before it, as entered or as settled so far. A couple's record
    of its homes is one that both hold: the first of the two has it."""
    from .benefits import earlier_years
    from .spec_models import models

    model, person = extract.extractor.model, extract.person
    found = []
    for year in earlier_years(model.year, model.month):
        income = person.profile("CA").net_income(year)
        if income is None:
            continue
        paid = person.profile("CA").housing_paid(year)
        housing = {}
        if paid is not None and _first_with(extract.extractor.people(), year, paid) is person:
            housing = {"rent_annual": paid.rent, "property_tax_annual": paid.property_tax}
        found.append(models().EarlierReturn(year=year, net_income=income, **housing))
    return found


def _first_with(people: "list[Any]", year: int, paid: Any) -> Any:
    """The first of ``people`` whose return for ``year`` is known and who holds the record ``paid`` of its homes."""
    profiles = [(one, one.profiles["CA"]) for one in people if "CA" in one.profiles]
    return next(
        one for one, profile in profiles if profile.net_income(year) is not None and profile.housing_paid(year) is paid
    )


def fragment() -> Any:
    """The Canadian :class:`~life_model.spec.fragments.SpecFragment`."""
    from ...spec.fragments import SpecFragment
    from .events import EVENT_BUILDERS
    from .spec_builders import PERSON_BUILDERS
    from .spec_extract import account_fields, public_pensions
    from .spec_models import models
    from .validate import EVENT_ACCOUNTS, WARNING_CODES, check_spec
    from .validate_accounts import check_accounts, spent_events
    from .validate_first_home import check_first_home

    def check_run(checker: Any) -> None:
        check_first_home(checker)
        check_accounts(checker)

    m = models()
    return SpecFragment(
        country="CA",
        region_help=REGION_HELP,
        block_field="canada",
        item_blocks={
            "TaxHistory": m.CanadaTaxHistory,
            "Job": m.CanadaJob,
            "RegisteredAccount": m.CanadaAccount,
            "BrokerageAccount": m.CanadaBrokerage,
        },
        person_builders={**PERSON_BUILDERS, "policies": _build_policies},
        extractors={
            "account": account_fields,
            "public_pensions": public_pensions,
            "tax_history": tax_history,
            "person": person_fields,
            "household": household_fields,
            "events": spent_events,
        },
        account_kinds=tuple(kind.code for kind in CA_ACCOUNT_KINDS),
        events=(m.ConvertRrspToRrifEvent, m.HbpWithdrawalEvent, m.FhsaWithdrawalEvent, m.FhsaTransferEvent),
        event_builders=EVENT_BUILDERS,
        event_accounts={action: tuple(fields) for action, fields in EVENT_ACCOUNTS.items()},
        elections=(
            m.PensionSplitElection,
            m.RrifSpouseAgeElection,
            m.HbpRepaymentElection,
            m.FhsaDeductionElection,
            m.ChildBenefitRecipientElection,
        ),
        public_pensions=(m.CanadaCPP, m.CanadaOAS),
        checks=(check_spec,),
        check_points={"run:countries": check_run},
        warning_codes=WARNING_CODES,
        fields=fields(),
    )
