# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian spec fragment.

Canada contributes:

* the region field ``province`` of a residence, of ``people[]`` and of the ``move`` event;
* the public pension entries ``ca_cpp`` (the CPP statement, record or pension in payment) and ``ca_oas`` (when it is
  claimed: it counts the person's residence, ``people[].prior_residence`` included), items of ``people[].public_pensions``;
* the tax elections ``pension_split``, ``rrif_spouse_age``, ``hbp_repayment`` and ``fhsa_deduction``, items of ``tax_elections``;
* the household's block (``canada``, ``CanadaHousehold``: the people's returns from before the run, which the benefits of the
  first months are figured on, and what the rules on homes need of those sold before it), recorded in each person's profile
  (:func:`build_earlier_returns`, :func:`build_home_history`) and written back from it (:func:`household_block`);
* the blocks on a home purchase (a ``buy_home`` event's ``canada``, ``CanadaHomePurchase``: the municipality and
  first-time buyer), on a job (``jobs[].canada``, ``CanadaJob``: the
  pension adjustment), on a registered account (``accounts[].canada``, ``CanadaAccount``: what the owner had under the
  first-home plans before the run, and a RRIF taken over from a spouse) and on a brokerage account (``CanadaBrokerage``: the
  adjusted cost base), delivered to the built home, its purchase, the job or the account. An account's is
  written back as it is now (:func:`~life_model.countries.ca.spec_extract.account_fields`), as are the CPP and OAS entries;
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


def build_child_benefit_recipients(build: Any) -> None:
    """Record whether the spec person is named as the one paid the child benefits, before a return from before the run sets them."""
    from .profile import ca_profile

    block = build.builder.spec.canada
    if block is not None and any(one.person == build.spec.id for one in block.child_benefit_recipients or ()):
        ca_profile(build.person).receives_child_benefits = True


def build_earlier_returns(build: Any) -> None:
    """Record the spec person's returns from before the run (the ``policies`` build stage, once the children are built)."""
    from .profile import ca_profile

    block = build.builder.spec.canada
    for one in block.earlier_returns if block is not None else ():
        if one.person == build.spec.id:
            ca_profile(build.person).add_earlier_return(
                one.year, one.net_income, rent=one.rent_annual, property_tax=one.property_tax_annual
            )


def build_home_history(build: Any) -> None:
    """Record the years the spec person designated homes sold before the run for, and when they last lived in one of theirs."""
    from .profile import ca_profile

    block = build.builder.spec.canada
    if block is None:
        return
    for one in block.designated_years or ():
        if one.person == build.spec.id:
            ca_profile(build.person).designated_before |= frozenset(one.years)
    for last in block.last_lived_in_own_home or ():
        if last.person == build.spec.id:
            ca_profile(build.person).last_lived_in_own_home = last.year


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
    build_child_benefit_recipients(build)
    build_earlier_returns(build)
    build_home_history(build)


def household_block(extract: Any) -> dict[str, Any]:
    """The household's ``canada`` block: what a run from this month needs from before it."""
    from .spec_extract import warn_of_what_is_lost
    from .spec_models import models

    warn_of_what_is_lost(extract)
    fields = {**earlier_returns(extract), **child_benefit_recipients(extract), **home_history(extract)}
    return {"canada": models().CanadaHousehold(**fields)} if fields else {}


def child_benefit_recipients(extract: Any) -> dict[str, Any]:
    """The living people named as the ones paid the child benefits."""
    from .spec_models import models

    one = models().ChildBenefitRecipient
    named = [
        one(person=extract.extractor.pid(person))
        for person in extract.people
        if "CA" in person.profiles and person.profile("CA").receives_child_benefits
    ]
    return {"child_benefit_recipients": named} if named else {}


def home_history(extract: Any) -> dict[str, Any]:
    """The years each person has designated a sold home for (their spouse's of the marriage too), and the year of the last sale
    of a home of theirs."""
    from .property import years_used
    from .spec_models import models

    m = models()
    residents = [person for person in extract.people if "CA" in person.profiles]
    years = [(extract.extractor.pid(person), sorted(years_used(person))) for person in residents]
    sold = [(extract.extractor.pid(person), max(until)) for person in residents if (until := _months_sold(person))]
    found = {
        "designated_years": [m.DesignatedYears(person=person, years=taken) for person, taken in years if taken],
        "last_lived_in_own_home": [m.LastOwnHome(person=person, year=month // 12) for person, month in sold],
    }
    return {name: items for name, items in found.items() if items}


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


def earlier_returns(extract: Any) -> dict[str, Any]:
    """The ``earlier_returns`` of the household's ``canada`` block: the returns that a run from this month needs from before
    it, as entered or as settled so far."""
    from .benefits import earlier_years
    from .spec_models import models

    m = models()
    model = extract.extractor.model
    found = []
    written: set[int] = set()
    for person in extract.people:
        profile = person.profiles.get("CA")
        for year in earlier_years(model.year, model.month) if profile is not None else ():
            income = profile.net_income(year)
            if income is None:
                continue
            # A couple's record of its homes is one that both hold: it is written once.
            paid = profile.housing_paid(year)
            housing = {}
            if paid is not None and id(paid) not in written:
                written.add(id(paid))
                housing = {"rent_annual": paid.rent, "property_tax_annual": paid.property_tax}
            whose = extract.extractor.pid(person)
            found.append(m.EarlierReturn(person=whose, year=year, net_income=income, **housing))
    return {"earlier_returns": found} if found else {}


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
            "HouseholdSpec": m.CanadaHousehold,
            "BuyHomeEvent": m.CanadaHomePurchase,
            "Job": m.CanadaJob,
            "RegisteredAccount": m.CanadaAccount,
            "BrokerageAccount": m.CanadaBrokerage,
        },
        person_builders={**PERSON_BUILDERS, "policies": _build_policies},
        extractors={
            "account": account_fields,
            "public_pensions": public_pensions,
            "household": household_block,
            "events": spent_events,
        },
        account_kinds=tuple(kind.code for kind in CA_ACCOUNT_KINDS),
        events=(m.ConvertRrspToRrifEvent, m.HbpWithdrawalEvent, m.FhsaWithdrawalEvent, m.FhsaTransferEvent),
        event_builders=EVENT_BUILDERS,
        event_accounts={action: tuple(fields) for action, fields in EVENT_ACCOUNTS.items()},
        elections=(m.PensionSplitElection, m.RrifSpouseAgeElection, m.HbpRepaymentElection, m.FhsaDeductionElection),
        public_pensions=(m.CanadaCPP, m.CanadaOAS),
        checks=(check_spec,),
        check_points={"run:countries": check_run},
        warning_codes=WARNING_CODES,
    )
