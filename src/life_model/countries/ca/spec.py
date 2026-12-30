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
  first months are figured on), recorded in each person's profile (:func:`build_earlier_returns`) and written back from it
  (:func:`earlier_returns`);
* the blocks on a home (``housing[].canada``, ``CanadaHome``: the municipality), on a home purchase (a ``buy_home``
  event's ``canada``, ``CanadaHomePurchase``: the municipality and first-time buyer), on a job (``jobs[].canada``, ``CanadaJob``: the
  pension adjustment) and on a registered account (``accounts[].canada``, ``CanadaAccount``: what the owner had under the
  first-home plans before the run), delivered to the built home, its purchase, the job or the account;
* the registered account kinds ``rrsp``, ``spousal_rrsp``, ``rrif``, ``tfsa``, ``fhsa``, ``lira`` and ``rpp_dc``,
  written ``{kind: <code>, country: CA}``;
* the events ``convert_rrsp_to_rrif``, ``hbp_withdrawal``, ``fhsa_withdrawal`` and ``fhsa_transfer``, with their builders
  (:data:`~life_model.countries.ca.events.EVENT_BUILDERS`);
* the builder of a person's public pensions (:data:`~life_model.countries.ca.spec_builders.PERSON_BUILDERS`);
* its validator checks (:func:`~life_model.countries.ca.validate.check_spec` and
  :func:`~life_model.countries.ca.validate_first_home.check_first_home`).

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


def build_earlier_returns(build: Any) -> None:
    """Record the spec person's returns from before the run (the ``policies`` build stage, once the children are built)."""
    from .profile import ca_profile

    block = build.builder.spec.canada
    for one in block.earlier_returns if block is not None else ():
        if one.person == build.spec.id:
            ca_profile(build.person).add_earlier_return(
                one.year, one.net_income, rent=one.rent_annual, property_tax=one.property_tax_annual
            )


def earlier_returns(extract: Any) -> dict[str, Any]:
    """The household's ``canada`` block: the returns that a run from this month needs from before it, as entered or as
    settled so far."""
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
    return {"canada": m.CanadaHousehold(earlier_returns=found)} if found else {}


def fragment() -> Any:
    """The Canadian :class:`~life_model.spec.fragments.SpecFragment`."""
    from ...spec.fragments import SpecFragment
    from .events import EVENT_BUILDERS
    from .spec_builders import PERSON_BUILDERS
    from .spec_models import models
    from .validate import check_spec
    from .validate_first_home import check_first_home

    m = models()
    return SpecFragment(
        country="CA",
        region_help=REGION_HELP,
        block_field="canada",
        item_blocks={
            "HouseholdSpec": m.CanadaHousehold,
            "Home": m.CanadaHome,
            "BuyHomeEvent": m.CanadaHomePurchase,
            "Job": m.CanadaJob,
            "RegisteredAccount": m.CanadaAccount,
        },
        person_builders={**PERSON_BUILDERS, "policies": build_earlier_returns},
        extractors={"household": earlier_returns},
        account_kinds=tuple(kind.code for kind in CA_ACCOUNT_KINDS),
        events=(m.ConvertRrspToRrifEvent, m.HbpWithdrawalEvent, m.FhsaWithdrawalEvent, m.FhsaTransferEvent),
        event_builders=EVENT_BUILDERS,
        elections=(m.PensionSplitElection, m.RrifSpouseAgeElection, m.HbpRepaymentElection, m.FhsaDeductionElection),
        public_pensions=(m.CanadaCPP, m.CanadaOAS),
        checks=(check_spec,),
        check_points={"run:countries": check_first_home},
    )
