# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which employer or pension plan withholds with a person's personal amounts (Form TD1, "More than one employer or payer
at the same time"; Guide T4001, chapter 5).

Somebody claims the amounts on one payer's form and enters 0 on the others', whose tax is then figured with no claim
(T4127, factors TC and TCP): the credits for CPP and EI, the Canada employment credit and Ontario's reduction stay. When
all that the payers, CPP and OAS pay in a year is no more than the claim ("your total income from all sources"), nobody
withholds.

:func:`withholding_law` gives a payer the values to figure its tax with. The claim is taken to be with the payer that
pays the most a year. It is decided for a month at a time: a raise or a new job changes it from the next month, and the
payer that is left when another stops has it from then. The claim is what the payer would find from its own payments;
other income (the age amount falls with it) is not on the form, and what a RRIF or an investment pays is not counted.
"""

from typing import Any

from .config import CATaxYear
from .payroll import MONTHS
from .pensions import CA_CPP, CA_OAS
from .t1 import SINGLE, T1Facts, federal_return

__all__ = ["withholding_law", "without_a_claim"]

#: The amounts of Form TD1 and Form TD1ON that a return works out from age and income.
_FEDERAL = ("basic_personal_amount", "basic_personal_amount_minimum", "age_amount", "pension_income_amount")
_ONTARIO = ("basic_personal_amount", "age_amount", "pension_income_amount")


def without_a_claim(law: CATaxYear) -> CATaxYear:
    """``law`` for a payer whose Form TD1 claims nothing."""
    federal = law.federal.model_copy(update=dict.fromkeys(_FEDERAL, 0.0))
    ontario = law.ontario.model_copy(update=dict.fromkeys(_ONTARIO, 0.0))
    return law.model_copy(update={"federal": federal, "ontario": ontario})


def withholding_law(person: Any, payer: Any, law: CATaxYear) -> CATaxYear:
    """The values ``payer`` figures the income tax on a payment to ``person`` this month with: ``law``, or ``law``
    without a claim. ``payer`` is the record that an employer's jobs share (``Job.employer_pay``) or a pension."""
    profile, period = person.profile("CA"), person.model.period
    if profile.td1[0] != period:
        profile.td1 = (period, {})
    decided = profile.td1[1]
    if id(payer) not in decided:
        decided[id(payer)] = _claims(person, payer, decided, law)
    return law if decided[id(payer)] else without_a_claim(law)


def _claims(person: Any, payer: Any, decided: "dict[int, bool]", law: CATaxYear) -> bool:
    """Whether ``payer`` withholds with the claim, when the other payers of the month ``decided`` so."""
    payers = _payers(person)
    if len(payers) < 2 or not any(one is payer for one, _, _ in payers):
        return True
    main, most, is_pension = max(payers, key=lambda one: one[1])  # the first of equals
    pay = {"pension" if is_pension else "employment": most}
    lines = federal_return(T1Facts(age=person.age_in(person.model.year), **pay), SINGLE, law.federal).lines
    total = sum(one[1] for one in payers) + _cpp_and_oas(person)
    if total <= sum(lines.get(line, 0.0) for line in ("T1:30000", "T1:30100", "T1:31400")):
        return True
    return main is payer and not any(decided.get(id(one)) for one, _, _ in payers)


def _cpp_and_oas(person: Any) -> float:
    """What CPP, a survivor's pension with it, and OAS pay ``person`` a year at this month's amounts, in CAD."""
    monthly = CA_CPP.survivor_pension(person)[0]
    for program in (CA_CPP, CA_OAS):
        claim = person.public_pension(program.program)
        if claim is None or not claim.is_claiming:
            continue
        # A claim that has not paid yet this month, its first, has not asked.
        if claim.eligible or (claim.eligible is None and program.eligible(person, person.model.year)):
            monthly += claim.monthly_benefit()
    return monthly * MONTHS


def _payers(person: Any) -> "list[tuple[Any, float, bool]]":
    """Who in Canada pays ``person`` wages or a pension this month, going on after it: what they pay a year, in CAD, and
    whether it is a pension. A pension taken as a lump sum is not one of them: its rate has no claim in it."""

    def in_cad(amount: float, currency: str) -> float:
        return amount if currency == "CAD" else person.model.fx.convert(amount, currency, "CAD")

    employers: dict[int, tuple[Any, float, bool]] = {}
    for job in person.jobs:
        if job.self_employed or job.retired or not job.pays_this_month or job.jurisdiction.country != "CA":
            continue
        employer = job.employer_pay
        before = employers.get(id(employer), (employer, 0.0, False))[1]
        employers[id(employer)] = (employer, before + in_cad(job.salary.base, job.currency), False)
    pensions = [
        (pension, in_cad(pension.get_annual_benefit(), pension.currency), True)
        for pension in person.pensions
        if pension.jurisdiction.country == "CA" and not pension.lump_sum
    ]
    return [one for one in (*employers.values(), *pensions) if one[1] > 0]
