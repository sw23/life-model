# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian spec fragment.

Canada contributes:

* the region field ``province`` of a residence, of ``people[]`` and of the ``move`` event;
* the person block ``people[].canada`` (``CanadaPerson``): the CPP statement, OAS residence before the run, TFSA
  and RRSP room, the pension-split election;
* the blocks on a home (``housing[].canada``, ``CanadaHome``: the first-time buyer, the municipality) and on a job
  (``jobs[].canada``, ``CanadaJob``: the pension adjustment), delivered to the built home or job;
* the registered account kinds ``rrsp``, ``spousal_rrsp``, ``rrif``, ``tfsa``, ``fhsa``, ``lira`` and ``rpp_dc``,
  written ``{kind: <code>, country: CA}``;
* the events ``convert_rrsp_to_rrif`` and ``hbp_withdrawal``, with their builders
  (:data:`~life_model.countries.ca.events.EVENT_BUILDERS`);
* its validator checks (:func:`~life_model.countries.ca.validate.check_spec`).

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


def fragment() -> Any:
    """The Canadian :class:`~life_model.spec.fragments.SpecFragment`."""
    from ...spec.fragments import SpecFragment
    from .events import EVENT_BUILDERS
    from .spec_models import models
    from .validate import check_spec

    m = models()
    return SpecFragment(
        country="CA",
        region_help=REGION_HELP,
        person_block=m.CanadaPerson,
        block_field="canada",
        item_blocks={"Home": m.CanadaHome, "Job": m.CanadaJob},
        account_kinds=tuple(kind.code for kind in CA_ACCOUNT_KINDS),
        events=(m.ConvertRrspToRrifEvent, m.HbpWithdrawalEvent),
        event_builders=EVENT_BUILDERS,
        checks=(check_spec,),
    )
