# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the household builder calls for a person's Canadian items (the CA fragment's ``person_builders``).

:func:`build_public_pensions` gives a person what their ``ca_cpp`` and ``ca_oas`` entries say and the claims on the two
programs, from a ``claim_public_pension`` event or the entry's ``claim_age``, and :func:`~life_model.countries.ca.year_so_far.resume`
what the household says of the months before the run.
"""

from typing import Any

from ...insurance.public_pension import PublicPensionClaim
from .pensions import CA_CPP, CA_OAS, add_spouse, spouse_paid_since_before
from .year_so_far import resume

__all__ = ["PERSON_BUILDERS", "build_public_pensions"]


def build_public_pensions(context: Any) -> None:
    """The person's claims on the Canadian programs (see the module docstring)."""
    _build_cpp(context)
    _build_oas(context)


def _claim(context: Any, program: Any, entry: Any) -> Any:
    """The person's claim on ``program``, at the build-time claim's age when there is one (taken from
    ``context.claims``), else at the entry's ``claim_age``; None for neither. The claim is registered as the entry's."""
    age = context.claims.pop((context.spec.id, program.program), getattr(entry, "claim_age", None))
    if age is None:
        return None
    claim = PublicPensionClaim(context.person, program.program, claim_age=age)
    if entry is not None:
        context.register("public_pensions", context.spec.public_pensions.index(entry), entry, claim)
    return claim


def _build_cpp(context: Any) -> None:
    entry = context.spec.public_pension(CA_CPP.program)
    person = context.person
    if entry is not None:
        standing = CA_CPP.standing(person)
        standing.statement_monthly = entry.statement_at_65_monthly
        if entry.pension_paid_monthly is not None:
            standing.post_retirement_paid_monthly = entry.post_retirement_paid_monthly or 0.0
            standing.paid_monthly = entry.pension_paid_monthly - standing.post_retirement_paid_monthly
        standing.children = tuple(_month_index(born) for born in entry.children_raised or ())
        record = CA_CPP.record_for(person)
        for year, amount in sorted((entry.earnings_history or {}).items()):
            record.add(amount, year)
    _claim(context, CA_CPP, entry)
    if entry is not None and entry.survivor_pension_monthly:
        add_spouse(person, spouse_paid_since_before(person, entry.survivor_pension_monthly))


def _build_oas(context: Any) -> None:
    entry = context.spec.public_pension(CA_OAS.program)
    if entry is not None:
        CA_OAS.standing(context.person).years_at_claim = entry.residence_years_at_claim
    _claim(context, CA_OAS, entry)


def _month_index(text: str) -> int:
    year, month = text.split("-")
    return int(year) * 12 + int(month) - 1


#: The Canadian person builders by build stage (``SpecFragment.person_builders``).
PERSON_BUILDERS = {"public_pensions": build_public_pensions, "household": resume}
